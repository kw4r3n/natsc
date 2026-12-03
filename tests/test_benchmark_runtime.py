from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("benchmark_runtime", ROOT / "scripts/benchmark_runtime.py")
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class RuntimeBenchmarkTests(unittest.TestCase):
    def test_selection_is_shared_deterministic_and_contains_regressions(self):
        dataset = [{"index": str(i), "context_text": "文脈", "input": "カミ", "expected_output": ["紙"]}
                   for i in range(200)]
        cases = benchmark.selected_cases(dataset)
        self.assertEqual([row["id"] for row in cases[:50]], [str(i) for i in range(0, 200, 4)])
        self.assertEqual(len(cases), 58)
        self.assertEqual(cases[50]["id"], "synthetic-paper")
        self.assertEqual(cases[50]["expected"], ["紙を切る"])
        self.assertEqual(cases[-1]["reading"], "ｷｮｳﾊｲｲﾃﾝｷﾃﾞｽﾈ")
        with self.assertRaisesRegex(ValueError, "200-case"):
            benchmark.selected_cases(dataset[:199])

    def stub_run_configuration(self, seen):
        def fake(name, server, threads, gpu, cases):
            seen.append((name, server, threads, gpu))
            return {
                "summary": {},
                "rows": [
                    {"id": row["id"], "outputs": ["紙"], "elapsed_ms": [1.0, 2.0, 3.0], "expected": row["expected"]}
                    for row in cases
                ],
            }
        return fake

    def test_gpu_status_handles_missing_nvidia_smi(self):
        with patch.object(benchmark.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(benchmark.gpu_status(), {"returncode": None, "output": "nvidia-smi not found"})

    def test_cpu_only_main_skips_gpu_status(self):
        dataset = [{"index": str(i), "context_text": "文脈", "input": "カミ", "expected_output": ["紙"]}
                   for i in range(200)]
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_file = root / "eval.json"
            data_file.write_text(json.dumps(dataset))
            output = root / "results.json"
            with patch.object(benchmark, "DATA", data_file), \
                 patch.object(benchmark, "digest", side_effect=lambda p: benchmark.SHA256 if p == benchmark.MODEL else benchmark.DATA_SHA), \
                 patch.object(benchmark, "gpu_status", side_effect=AssertionError("gpu_status must not be called")), \
                 patch.object(benchmark, "run_configuration", side_effect=self.stub_run_configuration(seen)), \
                 patch.object(sys, "argv", ["benchmark_runtime.py", "--output", str(output)]), \
                 redirect_stdout(io.StringIO()):
                benchmark.main()
            written = json.loads(output.read_text())
            self.assertNotIn("gpu_before", written)
            self.assertNotIn("gpu_after", written)
            self.assertEqual([item[0] for item in seen], ["cpu-4", "cpu-2", "cpu-6", "cpu-8"])
            self.assertEqual(list(written["configurations"]), ["cpu-4", "cpu-2", "cpu-6", "cpu-8"])

    def test_vulkan_accepts_non_3080_vulkan0_and_rejects_missing_vulkan0(self):
        dataset = [{"index": str(i), "context_text": "文脈", "input": "カミ", "expected_output": ["紙"]}
                   for i in range(200)]
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_file = root / "eval.json"
            data_file.write_text(json.dumps(dataset))
            vulkan_server = root / "llama-server-vulkan"
            vulkan_server.write_text("#!/bin/sh\n")
            output = root / "results.json"
            devices = subprocess.CompletedProcess([str(vulkan_server), "--list-devices"], 0,
                                                  stdout="Available devices:\n  Vulkan0: AMD Radeon RX 7900 XTX\n", stderr="")
            with patch.object(benchmark, "DATA", data_file), \
                 patch.object(benchmark, "digest", side_effect=lambda p: benchmark.SHA256 if p == benchmark.MODEL else benchmark.DATA_SHA), \
                 patch.object(benchmark.subprocess, "run", return_value=devices), \
                 patch.object(benchmark, "gpu_status", return_value={"returncode": None, "output": "nvidia-smi not found"}), \
                 patch.object(benchmark, "run_configuration", side_effect=self.stub_run_configuration(seen)), \
                 patch.object(sys, "argv", ["benchmark_runtime.py", "--vulkan-server", str(vulkan_server), "--output", str(output)]), \
                 redirect_stdout(io.StringIO()):
                benchmark.main()
            written = json.loads(output.read_text())
            self.assertIn("vulkan-4", written["configurations"])
            self.assertIn("AMD Radeon", written["vulkan_devices"])
            self.assertEqual(seen[-1], ("vulkan-4", vulkan_server.resolve(), 4, True))
            self.assertEqual(written["gpu_before"], {"returncode": None, "output": "nvidia-smi not found"})
            self.assertEqual(written["gpu_after"], {"returncode": None, "output": "nvidia-smi not found"})

            no_vulkan = subprocess.CompletedProcess([str(vulkan_server), "--list-devices"], 0,
                                                    stdout="Available devices:\n  CPU\n", stderr="")
            with patch.object(benchmark, "DATA", data_file), \
                 patch.object(benchmark, "digest", side_effect=lambda p: benchmark.SHA256 if p == benchmark.MODEL else benchmark.DATA_SHA), \
                 patch.object(benchmark.subprocess, "run", return_value=no_vulkan), \
                 patch.object(benchmark, "gpu_status", return_value={"returncode": None, "output": "nvidia-smi not found"}), \
                 patch.object(sys, "argv", ["benchmark_runtime.py", "--vulkan-server", str(vulkan_server), "--output", str(output)]):
                with self.assertRaisesRegex(RuntimeError, "Vulkan0"):
                    benchmark.main()


if __name__ == "__main__":
    unittest.main()
