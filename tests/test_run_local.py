import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("run_local", ROOT / "scripts/run_local.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunLocalTests(unittest.TestCase):
    def write_fake_workers(self, root, llama_body, scorer_body=None):
        llama = root / "build/runtime/bin/llama-server"
        scorer = root / "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer"
        for path in (llama, scorer):
            path.parent.mkdir(parents=True, exist_ok=True)
        llama.write_text(f"#!{sys.executable}\n{llama_body}")
        if scorer_body is None:
            scorer_body = (
                "import os, time\nfrom pathlib import Path\n"
                f"Path({str(root)!r}, 'natsc_scorer.pid').write_text(str(os.getpid()))\n"
                "while True: time.sleep(.1)\n"
            )
        scorer.write_text(f"#!{sys.executable}\n{scorer_body}")
        llama.chmod(0o700)
        scorer.chmod(0o700)
        (root / "model.gguf").touch()

    def run_runner(self, root, env=None):
        code = (
            f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import run_local as r\n"
            f"r.ROOT=r.Path({str(root)!r}); r.MODEL=r.ROOT/'model.gguf'; sys.argv=['run_local']; r.main()\n"
        )
        return subprocess.Popen(
            [sys.executable, "-c", code],
            start_new_session=True,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )

    def test_sigterm_stops_and_reaps_both_children(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_fake_workers(root, (
                "import os, socket, sys, time\nfrom pathlib import Path\n"
                "port = int(sys.argv[sys.argv.index('--port') + 1])\n"
                "server = socket.socket()\n"
                "server.bind(('127.0.0.1', port))\n"
                "server.listen(1)\n"
                f"Path({temp!r}, 'llama-server.pid').write_text(str(os.getpid()))\n"
                "while True: time.sleep(.1)\n"
            ))
            process = self.run_runner(root)
            try:
                deadline = time.monotonic() + 5
                markers = [root / (name + ".pid") for name in ("llama-server", "natsc_scorer")]
                while not all(path.exists() for path in markers):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        self.fail("fake inference workers did not start")
                    time.sleep(.02)
                pids = [int(path.read_text()) for path in markers]
                process.send_signal(signal.SIGTERM)
                _, error = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, error)
                for pid in pids:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()

    def test_scorer_not_launched_if_llama_server_exits_before_binding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            attempts = root / "attempts.log"
            self.write_fake_workers(root, (
                "import sys\nfrom pathlib import Path\n"
                "port = sys.argv[sys.argv.index('--port') + 1]\n"
                f"with Path({str(attempts)!r}).open('a') as f: f.write(port + '\\n')\n"
                "sys.exit(1)\n"
            ))
            process = self.run_runner(root)
            try:
                _, error = process.communicate(timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("exited before listening", error)
                self.assertFalse((root / "natsc_scorer.pid").exists())
                ports = attempts.read_text().splitlines()
                self.assertEqual(len(ports), 3)
                self.assertEqual(len(set(ports)), 3)
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()

    def test_retries_fresh_port_uses_xdg_runtime_dir_and_umask(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xdg_runtime = root / "xdg-runtime"
            xdg_runtime.mkdir(mode=0o700)
            attempts = root / "attempts.log"
            key_info = root / "key-info.txt"
            self.write_fake_workers(root, (
                "import os, socket, sys, time\nfrom pathlib import Path\n"
                "port = sys.argv[sys.argv.index('--port') + 1]\n"
                f"attempts = Path({str(attempts)!r})\n"
                "seen = attempts.read_text().splitlines() if attempts.exists() else []\n"
                "with attempts.open('a') as f: f.write(port + '\\n')\n"
                "if not seen:\n"
                "    sys.exit(1)\n"
                "key_path = Path(sys.argv[sys.argv.index('--api-key-file') + 1])\n"
                f"Path({str(key_info)!r}).write_text(f'{{key_path}}\\n{{key_path.stat().st_mode & 0o777}}\\n{{key_path.parent.stat().st_mode & 0o777}}\\n')\n"
                "server = socket.socket()\n"
                "server.bind(('127.0.0.1', int(port)))\n"
                "server.listen(1)\n"
                f"Path({temp!r}, 'llama-server.pid').write_text(str(os.getpid()))\n"
                "while True: time.sleep(.1)\n"
            ))
            env = {**os.environ, "XDG_RUNTIME_DIR": str(xdg_runtime)}
            process = self.run_runner(root, env=env)
            try:
                deadline = time.monotonic() + 5
                markers = [root / (name + ".pid") for name in ("llama-server", "natsc_scorer")]
                while not all(path.exists() for path in markers):
                    if process.poll() is not None or time.monotonic() >= deadline:
                        self.fail("fake inference workers did not start after port retry")
                    time.sleep(.02)
                recorded_key, file_mode, dir_mode = key_info.read_text().splitlines()
                self.assertEqual(Path(recorded_key).parents[1], xdg_runtime)
                self.assertEqual(int(file_mode), 0o600)
                self.assertEqual(int(dir_mode), 0o700)
                self.assertEqual(len(attempts.read_text().splitlines()), 2)
                process.send_signal(signal.SIGTERM)
                _, error = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, error)
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()

    def test_backend_selection_keeps_private_endpoint_and_explicit_offload(self):
        for backend, binary, layers in [("cpu", "runtime", "0"), ("vulkan", "runtime-vulkan", "all")]:
            args = runner.server_command(backend, 6, 43123, Path("private-key-file"))
            value = lambda flag: args[args.index(flag) + 1]
            self.assertEqual(args[0], str(ROOT / f"build/{binary}/bin/llama-server"))
            self.assertEqual(value("--host"), "127.0.0.1")
            self.assertEqual(value("--port"), "43123")
            self.assertEqual(value("--api-key-file"), "private-key-file")
            self.assertEqual(value("--threads-batch"), "6")
            self.assertEqual(value("--gpu-layers"), layers)
            self.assertIn("--log-disable", args)
            self.assertIn("--no-webui", args)
            self.assertEqual("--device" in args, backend == "vulkan")
        for backend, threads in [("cuda", 4), ("cpu", 0), ("cpu", 129)]:
            with self.assertRaises(ValueError):
                runner.server_command(backend, threads, 43123, Path("key"))

    def test_scorer_nonzero_exit_terminates_surviving_llama_server(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_fake_workers(
                root,
                (
                    "import os, socket, sys, time\nfrom pathlib import Path\n"
                    "port = int(sys.argv[sys.argv.index('--port') + 1])\n"
                    f"Path({temp!r}, 'llama-server.pid').write_text(str(os.getpid()))\n"
                    "server = socket.socket()\n"
                    "server.bind(('127.0.0.1', port))\n"
                    "server.listen(1)\n"
                    "while True: time.sleep(.1)\n"
                ),
                (
                    "import os, sys, time\nfrom pathlib import Path\n"
                    f"Path({temp!r}, 'natsc_scorer.pid').write_text(str(os.getpid()))\n"
                    "time.sleep(.05)\n"
                    "sys.exit(2)\n"
                ),
            )
            process = self.run_runner(root)
            try:
                _, error = process.communicate(timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("exited", error)
                llama_pid = int((root / "llama-server.pid").read_text())
                scorer_pid = int((root / "natsc_scorer.pid").read_text())
                for pid in (llama_pid, scorer_pid):
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()


if __name__ == "__main__":
    unittest.main()
