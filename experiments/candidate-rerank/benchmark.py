"""Offline experiment: real Mozc full-reading candidates, jinen sequence scores."""

import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
PASSES = 3
DATA_SHA = "e9eb668fd6aa14b1e26436f429b5550108af0a1dfd443b8cea0bcb3ab3028fca"
MODEL_SHA = "80482707513d6b67dafc31774371cf95d765542abf8d74eebf5f32f92d788bd3"
SYNTHETIC = [
    ("paper", "折り紙の作り方です。", "カミヲキル", "紙を切る"),
    ("paper-making", "折り紙を作るので、", "カミヲキル", "紙を切る"),
    ("scissors", "ハサミを使って", "カミヲキル", "紙を切る"),
    ("hair", "美容院に行って", "カミヲキル", "髪を切る"),
    ("dentist", "歯が痛いので", "ハイシャ", "歯医者"),
    ("car", "車が壊れたので", "ハイシャ", "廃車"),
]


def normalized(value):
    return unicodedata.normalize("NFKC", value)


def hiragana(value):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in normalized(value))


def prompt_for(context, reading):
    return normalized(("\uee02" + context[-24:] if context else "") + "\uee00" + reading + "\uee01")


def parse_candidates(output, rows):
    by_id = {row["id"]: row for row in rows}
    result = {key: [] for key in by_id}
    for line in output.splitlines():
        fields = line.split("\t")
        if len(fields) != 6:
            raise ValueError("malformed extractor output")
        id_, kind, key, value, cost, elapsed = fields
        if id_ not in by_id or kind not in ("baseline", "candidate"):
            raise ValueError("unexpected candidate identity")
        if key != hiragana(by_id[id_]["reading"]) or not value:
            raise ValueError("candidate does not cover the full reading")
        if (kind == "baseline") != (len(result[id_]) == 0):
            raise ValueError("baseline must appear exactly once and first")
        timing = float(elapsed)
        if not math.isfinite(timing) or timing < 0:
            raise ValueError("invalid extraction time")
        if normalized(value) not in {item["normalized"] for item in result[id_]}:
            result[id_].append({"value": value, "normalized": normalized(value), "key": key,
                               "cost": None if kind == "baseline" else int(cost),
                               "extraction_ms": timing})
    if any(not values or len(values) > 8 for values in result.values()):
        raise ValueError("missing or excessive candidate set")
    return result


def select_candidate(candidates, scores):
    if len(candidates) != len(scores) or not scores or not all(math.isfinite(s) for s in scores):
        raise ValueError("invalid scores")
    return candidates[max(range(len(scores)), key=scores.__getitem__)]["value"]


def correct(output, expected):
    return normalized(output) in {normalized(value) for value in expected}


def with_greedy(candidates, greedy):
    if normalized(greedy) in {c["normalized"] for c in candidates}:
        return candidates
    return candidates + [{"value": greedy, "normalized": normalized(greedy), "key": None,
                          "cost": None, "extraction_ms": 0, "source": "reference_greedy"}]


def latency(values):
    values = sorted(values)
    return {"p50_ms": round(statistics.median(values), 3),
            "p90_ms": round(values[math.ceil(len(values) * .9) - 1], 3),
            "p99_ms": round(values[math.ceil(len(values) * .99) - 1], 3)}


def summarize(rows):
    return {
        "cases": len(rows),
        "mozc_top1_correct": sum(correct(r["candidates"][0]["value"], r["expected"]) for r in rows),
        "candidate_oracle": sum(any(correct(c["value"], r["expected"]) for c in r["candidates"]) for r in rows),
        "greedy_correct_by_pass": [sum(correct(r["greedy"][i], r["expected"]) for r in rows) for i in range(PASSES)],
        "rerank_correct_by_pass": [sum(correct(r["reranked"][i], r["expected"]) for r in rows) for i in range(PASSES)],
        "greedy_latency": latency([ms for r in rows for ms in r["greedy_ms"]]),
        "rerank_model_latency": latency([ms for r in rows for ms in r["rerank_ms"]]),
        "rerank_plus_extraction_latency": latency([ms + r["candidates"][0]["extraction_ms"] for r in rows for ms in r["rerank_ms"]]),
        "greedy_plus_rerank_latency": latency([g + s for r in rows for g, s in zip(r["greedy_ms"], r["rerank_ms"])]),
        "greedy_plus_rerank_plus_extraction_latency": latency([g + s + r["candidates"][0]["extraction_ms"] for r in rows for g, s in zip(r["greedy_ms"], r["rerank_ms"])]),
        "rerank_model_over_180ms": sum(ms > 180 for r in rows for ms in r["rerank_ms"]),
    }


def main():
    hybrid = len(sys.argv) == 2 and sys.argv[1] == "--hybrid"
    if len(sys.argv) != 1 and not hybrid:
        raise RuntimeError("usage: benchmark.py [--hybrid]")
    data_path = ROOT / "build/benchmark/evaluation_items.json"
    if hashlib.sha256(data_path.read_bytes()).hexdigest() != DATA_SHA:
        raise RuntimeError("unexpected evaluation data")
    model = ROOT / "build/models/jinen-v2-small-Q5_K_M.gguf"
    with model.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA:
            raise RuntimeError("unexpected model")
    source = json.loads(data_path.read_text())
    if len(source) != 200:
        raise RuntimeError("unexpected dataset size")
    rows = [{"id": "ajimee-" + r["index"], "group": "public",
             "context": r["context_text"], "reading": r["input"], "expected": r["expected_output"]}
            for r in source[::5]]
    rows += [{"id": id_, "group": "synthetic", "context": context, "reading": reading,
              "expected": [expected]} for id_, context, reading, expected in SYNTHETIC]
    extractor = ROOT / "build/benchmark/rerank-mozc-candidates"
    scorer = ROOT / "build/benchmark/rerank-scorer"
    for path in (extractor, scorer):
        if not path.is_file():
            raise RuntimeError(f"Missing {path}; see experiments/candidate-rerank/README.md")
    with tempfile.TemporaryDirectory(prefix="rerank-profile-", dir=ROOT / "build/benchmark") as profile:
        extracted = subprocess.run([str(extractor), str(ROOT / "build/mozkey/src/bazel-bin/data_manager/oss/mozc.data"), profile],
            input="".join(r["id"] + "\t" + hiragana(r["reading"]) + "\n" for r in rows),
            text=True, capture_output=True, check=True, timeout=180)
    candidates = parse_candidates(extracted.stdout, rows)
    if hybrid:
        reference = json.loads((ROOT / "docs/benchmarks/rerank-results-2026-10-28.json").read_text())
        if reference["model_sha256"] != MODEL_SHA or reference["dataset_sha256"] != DATA_SHA:
            raise RuntimeError("hybrid reference mismatch")
        by_id = {r["id"]: r for r in reference["rows"]}
        for row in rows:
            previous = by_id[row["id"]]
            if len(set(previous["greedy"])) != 1:
                raise RuntimeError("reference greedy output varied")
            current = [(c["key"], c["value"]) for c in candidates[row["id"]]]
            old = [(c["key"], c["value"]) for c in previous["candidates"]]
            if current != old:
                raise RuntimeError("Mozc candidate pool changed")
            candidates[row["id"]] = with_greedy(candidates[row["id"]], previous["greedy"][0])
    inputs = []
    for row in rows:
        row["candidates"] = candidates[row["id"]]
        row["prompt"] = prompt_for(row["context"], row["reading"])
        row.update(greedy=[], reranked=[], greedy_ms=[], rerank_ms=[], scores=[], scored_tokens=[], greedy_stop=[])
    # Warm up all inference kernels with a synthetic case, outside measured rows.
    warmup = rows[-1]
    inputs.append("__warmup__\t" + warmup["prompt"].encode().hex() + "\t" + warmup["candidates"][0]["normalized"].encode().hex())
    for pass_ in range(PASSES):
        for row in rows:
            inputs.append("\t".join([str(pass_) + ":" + row["id"], row["prompt"].encode().hex()] +
                                    [c["normalized"].encode().hex() for c in row["candidates"]]))
    measured = subprocess.run([str(scorer), str(model)], input="\n".join(inputs) + "\n",
        text=True, capture_output=True, timeout=1200)
    (ROOT / "build/benchmark/rerank-raw-output.tsv").write_text(measured.stdout)
    if measured.returncode:
        raise RuntimeError(f"scorer exited {measured.returncode}: {measured.stderr}")
    by_id = {r["id"]: r for r in rows}
    for line in measured.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) != 7:
            raise RuntimeError("malformed model response")
        id_, greedy_hex, greedy_ms, rerank_ms, stop, score_text, token_text = fields
        if id_ == "__warmup__":
            continue
        pass_text, case_id = id_.split(":", 1)
        row = by_id[case_id]
        if int(pass_text) != len(row["greedy"]):
            raise RuntimeError("model result order changed")
        scores = [float(s) for s in score_text.split(",")]
        counts = [int(s) for s in token_text.split(",")]
        if len(counts) != len(scores) or any(n <= 0 for n in counts):
            raise RuntimeError("invalid scored token counts")
        row["greedy"].append(bytes.fromhex(greedy_hex).decode("utf-8"))
        row["greedy_stop"].append(stop)
        row["reranked"].append(select_candidate(row["candidates"], scores))
        row["scores"].append(scores)
        row["scored_tokens"].append(counts)
        row["greedy_ms"].append(float(greedy_ms))
        row["rerank_ms"].append(float(rerank_ms))
    if any(len(r["greedy"]) != PASSES for r in rows):
        raise RuntimeError("missing model results")
    result = {"dataset_sha256": DATA_SHA, "model_sha256": MODEL_SHA,
              "threads": 4, "context_chars": 24, "passes": PASSES, "candidate_limit": 9 if hybrid else 8,
              "mode": "Mozc plus previous paired CAPI greedy" if hybrid else "Mozc candidates only",
              "score": "sum log p(candidate tokens plus EOS | NFKC prompt), no length normalization",
              "cache": "prompt prefix reused between candidates; cleared before each greedy/rerank run",
              "summary_public": summarize([r for r in rows if r["group"] == "public"]),
              "summary_synthetic": summarize([r for r in rows if r["group"] == "synthetic"]),
              "rows": rows}
    output = ROOT / ("docs/benchmarks/rerank-hybrid-results-2026-10-28.json" if hybrid else "docs/benchmarks/rerank-results-2026-10-28.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k.startswith("summary")}, ensure_ascii=False, indent=2))
    print(output)


if __name__ == "__main__":
    main()
