import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

spec = importlib.util.spec_from_file_location("compare_models", Path(__file__).with_name("compare_models.py"))
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class CompareModelsTests(unittest.TestCase):
    def test_prompt_order_and_model_normalization(self):
        self.assertEqual(benchmark.prompt_for("jinen", "前Ａ", "ｶﾞｽ", 1), "\uee02A\uee00ガス\uee01")
        self.assertEqual(benchmark.prompt_for("zenz-v2", "前Ａ", "ｶﾞｽ", 1), "\uee00ｶﾞｽ\uee02Ａ\uee01")
        self.assertEqual(benchmark.prompt_for("jinen", "", "キョウ", 64), "\uee00キョウ\uee01")
        self.assertEqual(benchmark.prompt_for("zenz-v2", "", "キョウ", 64), "\uee00キョウ\uee01")

    def test_alternatives_and_nfkc_do_not_hide_wrong_kanji(self):
        self.assertTrue(benchmark.matches("ＡＩ", ["AI", "人工知能"], True))
        self.assertFalse(benchmark.matches("ＡＩ", ["AI", "人工知能"]))
        self.assertFalse(benchmark.matches("髪を切る", ["紙を切る"], True))

    def test_summary_counts_unique_cases_and_all_timings(self):
        rows = [{"outputs": ["Ａ", "Ａ", "A"], "expected": ["A"], "elapsed_ms": [1, 2, 200],
                 "hit_limit": [False, False, True], "errors": ["", "", "HTTP 500"]}]
        summary = benchmark.summarize(rows)
        self.assertEqual((summary["exact_correct"], summary["nfkc_correct"]), (0, 1))
        self.assertEqual(summary["nondeterministic_cases"], 1)
        self.assertEqual(summary["nfkc_correct_by_pass"], [1, 1, 1])
        self.assertEqual((summary["http_errors"], summary["token_limit_requests"]), (1, 1))
        self.assertEqual((summary["p50_ms"], summary["p90_ms"], summary["over_180ms"]), (2, 200, 1))
        del rows[0]["hit_limit"]
        self.assertIsNone(benchmark.summarize(rows)["token_limit_requests"])

    def test_llama_server_health_retry_auth_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta_path = root / "meta.json"
            fake_server = root / "fake_server.py"
            fake_server.write_text(
                f"#!{sys.executable}\n"
                "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "port = int(sys.argv[sys.argv.index('--port') + 1])\n"
                "key_path = Path(sys.argv[sys.argv.index('--api-key-file') + 1])\n"
                "key = key_path.read_text().strip()\n"
                "meta = {'pid': os.getpid(), 'key_mode': key_path.stat().st_mode & 0o777, 'key_dir': str(key_path.parent), 'argv': sys.argv[1:]}\n"
                f"Path({str(meta_path)!r}).write_text(json.dumps(meta))\n"
                "health_calls = 0\n"
                "class Handler(BaseHTTPRequestHandler):\n"
                "    def log_message(self, *args): pass\n"
                "    def do_GET(self):\n"
                "        global health_calls\n"
                "        if self.headers.get('Authorization') != 'Bearer ' + key:\n"
                "            self.send_response(401); self.end_headers(); return\n"
                "        health_calls += 1\n"
                "        if health_calls == 1:\n"
                "            self.send_response(503); self.end_headers(); self.wfile.write(b'loading'); return\n"
                "        self.send_response(200); self.end_headers(); self.wfile.write(b'{\"status\":\"ok\"}')\n"
                "    def do_POST(self):\n"
                "        if self.path == '/fail':\n"
                "            self.send_response(500); self.end_headers(); self.wfile.write(b'boom'); return\n"
                "        length = int(self.headers.get('Content-Length', '0'))\n"
                "        payload = json.loads(self.rfile.read(length))\n"
                "        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({'echo': payload['prompt']}).encode())\n"
                "HTTPServer(('127.0.0.1', port), Handler).serve_forever()\n"
            )
            fake_server.chmod(0o700)
            model = root / "model.gguf"
            model.touch()
            with benchmark.llama_server(fake_server, model, threads=2, gpu=True, timeout=10, prefix="test-") as request:
                meta = json.loads(meta_path.read_text())
                self.assertEqual(meta["key_mode"], 0o600)
                self.assertIn("--device", meta["argv"])
                self.assertIn("Vulkan0", meta["argv"])
                self.assertIn("2", meta["argv"])
                self.assertEqual(request("/completion", {"prompt": "hello"}), {"echo": "hello"})
                with self.assertRaises(HTTPError) as ctx:
                    request("/fail", {"prompt": "x"})
                self.assertEqual(ctx.exception.code, 500)
                ctx.exception.close()
            with self.assertRaises(ProcessLookupError):
                os.kill(meta["pid"], 0)
            self.assertFalse(Path(meta["key_dir"]).exists())

    def test_llama_server_retries_timeout_and_escalates_kill(self):
        class FakeResponse(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.close()

        class FakeChild:
            def __init__(self, exit_code=None, timeout_on_wait=False):
                self.returncode = exit_code
                self.timeout_on_wait = timeout_on_wait
                self.terminated = False
                self.killed = False
                self.waits = []
            def poll(self):
                return self.returncode
            def terminate(self):
                self.terminated = True
            def wait(self, timeout=None):
                self.waits.append(timeout)
                if self.timeout_on_wait and timeout is not None:
                    raise subprocess.TimeoutExpired(["llama-server"], timeout)
                self.returncode = 0
                return 0
            def kill(self):
                self.killed = True

        child = FakeChild(timeout_on_wait=True)
        responses = [TimeoutError("timed out"), URLError("refused"), FakeResponse(b'{"status":"ok"}'), FakeResponse(b'{"ok":true}')]
        with patch.object(benchmark.subprocess, "Popen", return_value=child), \
             patch.object(benchmark, "urlopen", side_effect=responses), \
             patch.object(benchmark.time, "sleep"):
            with benchmark.llama_server("server", "model.gguf", timeout=5) as request:
                self.assertEqual(request("/completion", {"prompt": "x"}), {"ok": True})
        self.assertTrue(child.terminated)
        self.assertTrue(child.killed)
        self.assertEqual(child.waits, [5, None])

        timeout_child = FakeChild()
        with patch.object(benchmark.subprocess, "Popen", return_value=timeout_child), \
             patch.object(benchmark, "urlopen", side_effect=TimeoutError("stuck")), \
             patch.object(benchmark.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                with benchmark.llama_server("server", "model.gguf", timeout=0):
                    pass
        self.assertTrue(timeout_child.terminated)
        self.assertEqual(timeout_child.waits, [5])

        crashed_child = FakeChild(exit_code=2)
        with patch.object(benchmark.subprocess, "Popen", return_value=crashed_child):
            with self.assertRaisesRegex(RuntimeError, "exited with 2"):
                with benchmark.llama_server("server", "model.gguf", timeout=5):
                    pass
        self.assertTrue(crashed_child.terminated)


if __name__ == "__main__":
    unittest.main()
