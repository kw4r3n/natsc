"""Compare downloaded models using public AJIMEE data and synthetic regressions."""

from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import secrets
import socket
import statistics
import subprocess
import tempfile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "build/benchmark/evaluation_items.json"
DATA_SHA = "e9eb668fd6aa14b1e26436f429b5550108af0a1dfd443b8cea0bcb3ab3028fca"
MODELS = [
    ("jinen-v2-small-Q5_K_M", "jinen"),
    ("jinen-v2-small-Q8_0", "jinen"),
    ("zenz-v2.5-medium-Q5_K_M", "zenz-v2"),
]
PASSES = 3
CONTEXT_LENGTHS = (24, 64)
REGRESSIONS = [
    ("paper", "折り紙の作り方です。", "カミヲキル", "紙を切る"),
    ("paper-making", "折り紙を作るので、", "カミヲキル", "紙を切る"),
    ("scissors", "ハサミを使って", "カミヲキル", "紙を切る"),
    ("hair", "美容院に行って", "カミヲキル", "髪を切る"),
    ("dentist", "歯が痛いので", "ハイシャ", "歯医者"),
    ("car", "車が壊れたので", "ハイシャ", "廃車"),
    ("weather", "", "キョウハイイテンキデスネ", "今日はいい天気ですね"),
    ("halfwidth", "", "ｷｮｳﾊｲｲﾃﾝｷﾃﾞｽﾈ", "今日はいい天気ですね"),
]


def prompt_for(style, context, reading, context_chars):
    context = context[-context_chars:]
    if style == "zenz-v2":
        return "\uee00" + reading + ("\uee02" + context if context else "") + "\uee01"
    assert style == "jinen", style
    prompt = ("\uee02" + context if context else "") + "\uee00" + reading + "\uee01"
    return unicodedata.normalize("NFKC", prompt)


def matches(output, expected, normalize=False):
    if normalize:
        output = unicodedata.normalize("NFKC", output)
        expected = [unicodedata.normalize("NFKC", value) for value in expected]
    return output in expected


def summarize(rows):
    latency = sorted(value for row in rows for value in row["elapsed_ms"])
    return {
        "count": len(rows),
        "exact_correct": sum(matches(row["outputs"][0], row["expected"]) for row in rows),
        "nfkc_correct": sum(matches(row["outputs"][0], row["expected"], True) for row in rows),
        "nondeterministic_cases": sum(len(set(row["outputs"])) != 1 for row in rows),
        "nfkc_correct_by_pass": [sum(matches(row["outputs"][i], row["expected"], True)
                                     for row in rows) for i in range(len(rows[0]["outputs"]))],
        "http_errors": sum(bool(error) for row in rows for error in row.get("errors", [])),
        "token_limit_requests": (sum(hit for row in rows for hit in row["hit_limit"])
                                 if all("hit_limit" in row for row in rows) else None),
        "p50_ms": round(statistics.median(latency), 2),
        "p90_ms": latency[math.ceil(len(latency) * .9) - 1],
        "p99_ms": latency[math.ceil(len(latency) * .99) - 1],
        "over_180ms": sum(value > 180 for value in latency),
        "requests": len(latency),
    }


@contextmanager
def llama_server(server, model, *, threads=4, gpu=False, timeout=60, prefix="llama-",
                 log=None, ready_errors=(URLError, TimeoutError)):
    parent = ROOT / "build/benchmark"
    with tempfile.TemporaryDirectory(prefix=prefix, dir=parent if parent.is_dir() else None) as private:
        key = secrets.token_hex(32)
        key_file = Path(private) / "api-key"
        key_file.write_text(key)
        key_file.chmod(0o600)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        address = f"http://127.0.0.1:{port}"

        def request(path, payload=None):
            body = None if payload is None else json.dumps(payload).encode()
            req = Request(address + path, data=body, headers={
                "Authorization": "Bearer " + key, "Content-Type": "application/json"})
            with urlopen(req, timeout=30) as response:
                return json.load(response)

        command = [
            str(server), "--model", str(model), "--host", "127.0.0.1", "--port", str(port),
            "--api-key-file", str(key_file), "--ctx-size", "1024", "--parallel", "1",
            "--threads", str(threads), "--threads-batch", str(threads),
            "--no-webui", "--log-disable", "--gpu-layers", "all" if gpu else "0",
        ]
        if gpu:
            command += ["--device", "Vulkan0"]
        stream = subprocess.DEVNULL if log is None else log
        child = subprocess.Popen(command, stdout=stream, stderr=stream)
        try:
            deadline = time.monotonic() + timeout
            while True:
                if child.poll() is not None:
                    raise RuntimeError(f"{Path(model).name} server exited with {child.returncode}")
                try:
                    request("/health")
                    break
                except ready_errors as error:
                    if isinstance(error, HTTPError):
                        error.close()
                    if child.poll() is not None:
                        raise RuntimeError(f"{Path(model).name} server exited with {child.returncode}")
                    if time.monotonic() >= deadline:
                        raise RuntimeError("server readiness timed out")
                    time.sleep(.1)
            yield request
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    assert hashlib.sha256(DATA.read_bytes()).hexdigest() == DATA_SHA
    dataset = json.loads(DATA.read_text())
    assert len(dataset) == 200
    results = {"dataset_sha256": DATA_SHA, "threads": 4, "ctx_size": 1024,
               "passes": PASSES, "context_chars": list(CONTEXT_LENGTHS), "models": {}}
    output = ROOT / "build/benchmark/results.json"
    for name, style in MODELS:
        model = ROOT / f"build/models/{name}.gguf"
        with model.open("rb") as stream:
            model_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        with (ROOT / f"build/benchmark/{name}-server.log").open("w") as log, \
             llama_server(ROOT / "build/runtime/bin/llama-server", model, prefix="compare-", log=log) as request:
            token_checks = 0
            if style == "zenz-v2":
                from transformers import AutoTokenizer
                tokenizer = AutoTokenizer.from_pretrained(
                    ROOT / "build/benchmark/zenz-v2.5-medium-hf", local_files_only=True)
                texts = [prompt_for(style, row["context_text"], row["input"], 64)
                         for row in dataset]
                texts += ["\n\t AI １２３ ①㍍ ｶﾞｽ 🚀😶‍🌫️\uee00\uee01", " I've been told."]
                for text in texts:
                    actual = request("/tokenize", {"content": text, "add_special": False,
                                                    "parse_special": True})["tokens"]
                    assert actual == tokenizer.encode(text, add_special_tokens=False), text
                    token_checks += 1

            def complete(prompt):
                started = time.perf_counter()
                try:
                    response = request("/completion", {
                        "prompt": prompt, "n_predict": 64, "temperature": 0, "top_k": 1,
                        "top_p": 1, "stream": False, "cache_prompt": True,
                        "stop": [chr(0xee00 + i) for i in range(16)] + ["\n", "\r"],
                    })
                except HTTPError as error:
                    return "", round((time.perf_counter() - started) * 1000, 2), False, f"HTTP {error.code}: {error.read().decode()}"
                elapsed = round((time.perf_counter() - started) * 1000, 2)
                return response["content"], elapsed, response.get("stop_type") == "limit", ""

            complete(prompt_for(style, "", "キョウハイイテンキデスネ", 64))
            record = {"sha256": model_sha, "size_bytes": model.stat().st_size,
                      "tokenizer_checks": token_checks, "style": style, "runs": {}}
            for context_chars in CONTEXT_LENGTHS:
                rows = [{"id": row["index"], "context": row["context_text"],
                         "reading": row["input"], "expected": row["expected_output"],
                         "outputs": [], "elapsed_ms": [], "hit_limit": [], "errors": []} for row in dataset]
                regressions = [{"id": id_, "context": context, "reading": reading,
                                "expected": [expected], "outputs": [], "elapsed_ms": [],
                                "hit_limit": [], "errors": []}
                               for id_, context, reading, expected in REGRESSIONS]
                for pass_ in range(PASSES):
                    for row in rows + regressions:
                        prompt = prompt_for(style, row["context"], row["reading"], context_chars)
                        try:
                            value, elapsed, limit, error = complete(prompt)
                        except Exception:
                            print("failed case", name, context_chars, pass_, row["id"],
                                  repr(prompt), flush=True)
                            raise
                        row["outputs"].append(value)
                        row["elapsed_ms"].append(elapsed)
                        row["hit_limit"].append(limit)
                        row["errors"].append(error)
                    print(name, "context", context_chars, "pass", pass_ + 1, flush=True)
                summary = summarize(rows)
                record["runs"][str(context_chars)] = {
                    "summary": summary, "rows": rows, "regressions": regressions}
                print(name, context_chars, summary, flush=True)
                results["models"][name] = record
                output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    print(output)


if __name__ == "__main__":
    main()
