#!/usr/bin/env python3
"""Compare CPU thread counts and an optional Vulkan build with public inputs."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from urllib.error import HTTPError

from download_model import MODEL, SHA256, digest

ROOT = Path(__file__).resolve().parents[1]
# This is an experiment; share its fixtures and scoring with the model benchmark.
sys.path.insert(0, str(ROOT / "tests"))
from compare_models import DATA, DATA_SHA, REGRESSIONS, llama_server, matches, prompt_for, summarize


def selected_cases(dataset):
    if len(dataset) != 200:
        raise ValueError("Expected the pinned 200-case AJIMEE dataset")
    rows = [{"id": row["index"], "context": row["context_text"],
             "reading": row["input"], "expected": row["expected_output"]}
            for row in dataset[::4]]
    rows.extend({"id": "synthetic-" + id_, "context": context, "reading": reading,
                 "expected": [expected]} for id_, context, reading, expected in REGRESSIONS)
    return rows


def gpu_status():
    try:
        completed = subprocess.run([
            "nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu,driver_version",
            "--format=csv,noheader"], capture_output=True, text=True)
    except FileNotFoundError:
        return {"returncode": None, "output": "nvidia-smi not found"}
    return {"returncode": completed.returncode,
            "output": (completed.stdout + completed.stderr).strip()}


def run_configuration(name, server, threads, gpu, cases):
    rows = [{**row, "outputs": [], "elapsed_ms": [], "errors": [], "hit_limit": []}
            for row in cases]
    start = time.perf_counter()
    with llama_server(server, MODEL, threads=threads, gpu=gpu, timeout=90, prefix="runtime-") as request:
        ready_ms = round((time.perf_counter() - start) * 1000, 2)

        def complete(context, reading):
            started = time.perf_counter()
            try:
                result = request("/completion", {
                    "prompt": prompt_for("jinen", context, reading, 24), "n_predict": 64,
                    "temperature": 0, "top_k": 1, "top_p": 1, "stream": False,
                    "cache_prompt": True,
                    "stop": [chr(0xee00 + i) for i in range(16)] + ["\n", "\r"],
                })
                return result["content"], round((time.perf_counter() - started) * 1000, 2), "", result.get("stop_type") == "limit"
            except HTTPError as error:
                return "", round((time.perf_counter() - started) * 1000, 2), error.read().decode(), False

        first_output, first_ms, first_error, _ = complete("", "キョウハイイテンキデスネ")
        if first_error or first_output != "今日はいい天気ですね":
            raise RuntimeError(f"{name} initial inference failed: {first_error or first_output}")
        for pass_ in range(3):
            for row in rows:
                value, elapsed, error, limit = complete(row["context"], row["reading"])
                row["outputs"].append(value)
                row["elapsed_ms"].append(elapsed)
                row["errors"].append(error)
                row["hit_limit"].append(limit)
            print(name, "pass", pass_ + 1, flush=True)
        return {"server": str(server), "server_sha256": digest(server), "threads": threads,
                "backend": "vulkan" if gpu else "cpu", "gpu_layers": "all" if gpu else 0,
                "ready_ms": ready_ms, "first_inference_ms": first_ms,
                "summary": summarize(rows), "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vulkan-server", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/benchmarks/runtime-results-2026-10-28.json")
    args = parser.parse_args()
    if digest(MODEL) != SHA256 or digest(DATA) != DATA_SHA:
        raise RuntimeError("Model or benchmark data does not match its pinned SHA-256")
    cases = selected_cases(json.loads(DATA.read_text()))
    configurations = [(f"cpu-{threads}", ROOT / "build/runtime/bin/llama-server", threads, False)
                      for threads in (4, 2, 6, 8)]
    results = {"started_utc": datetime.now(timezone.utc).isoformat(),
               "model_sha256": SHA256, "dataset_sha256": DATA_SHA, "selection": "AJIMEE[::4] + 8 synthetic",
               "ctx_size": 1024, "context_chars": 24, "n_predict": 64, "passes": 3,
               "configurations": {}}
    if args.vulkan_server:
        results["gpu_before"] = gpu_status()
        gpu_server = args.vulkan_server.resolve(strict=True)
        devices = subprocess.run([str(gpu_server), "--list-devices"], capture_output=True, text=True, check=True)
        results["vulkan_devices"] = (devices.stdout + devices.stderr).strip()
        if "Vulkan0" not in results["vulkan_devices"]:
            raise RuntimeError("Expected Vulkan0 in --list-devices output")
        configurations.append(("vulkan-4", gpu_server, 4, True))
    for name, server, threads, gpu in configurations:
        results["configurations"][name] = run_configuration(name, server, threads, gpu, cases)
        if args.vulkan_server:
            results["gpu_after"] = gpu_status()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
        print(name, results["configurations"][name]["summary"], flush=True)
    baseline = results["configurations"]["cpu-4"]["rows"]
    for config in results["configurations"].values():
        config["output_differences_from_cpu4"] = sum(
            reference["outputs"][0] != row["outputs"][0] for reference, row in zip(baseline, config["rows"]))
        config["p50_ms_by_pass"] = [round(statistics.median(row["elapsed_ms"][i] for row in config["rows"]), 2)
                                     for i in range(3)]
        config["over180_by_pass"] = [sum(row["elapsed_ms"][i] > 180 for row in config["rows"])
                                     for i in range(3)]
        config["nfkc_gains_from_cpu4"] = [row["id"] for old, row in zip(baseline, config["rows"])
            if matches(row["outputs"][0], row["expected"], True) and
            not matches(old["outputs"][0], old["expected"], True)]
        config["nfkc_losses_from_cpu4"] = [row["id"] for old, row in zip(baseline, config["rows"])
            if not matches(row["outputs"][0], row["expected"], True) and
            matches(old["outputs"][0], old["expected"], True)]
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    print(args.output, flush=True)


if __name__ == "__main__":
    main()
