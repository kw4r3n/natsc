"""Process integration tests for the natsc_scorer binary."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer"
WIRE_MAGIC = 0x315A4E5A
WIRE_VERSION = 1
WIRE_KIND_REQUEST = 1
WIRE_KIND_RESPONSE = 2
WIRE_STATUS_OK = 0
WIRE_STATUS_ERROR = 1
REQUEST_HEADER = struct.Struct("=IHHIIII")
RESPONSE_HEADER = struct.Struct("=IHHIIIII")


def _recv_exact(sock, size):
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(size - len(chunks))
        if not chunk:
            raise EOFError(f"Expected {size} bytes, got {len(chunks)}")
        chunks.extend(chunk)
    return bytes(chunks)


def _send_wire_request(socket_path, prompt_bytes, generation=1, timeout_msec=3000, max_output_chars=64):
    header = REQUEST_HEADER.pack(
        WIRE_MAGIC,
        WIRE_VERSION,
        WIRE_KIND_REQUEST,
        generation,
        timeout_msec,
        max_output_chars,
        len(prompt_bytes),
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(5)
        client.connect(str(socket_path))
        client.sendall(header + prompt_bytes)
        magic, version, kind, resp_gen, status, _latency, value_size, debug_size = (
            RESPONSE_HEADER.unpack(_recv_exact(client, RESPONSE_HEADER.size))
        )
        value = _recv_exact(client, value_size) if value_size else b""
        debug = _recv_exact(client, debug_size) if debug_size else b""
    return magic, version, kind, resp_gen, status, value, debug


@unittest.skipUnless(BINARY.is_file(), "Requires make build")
class NatscScorerTests(unittest.TestCase):
    def test_invalid_arguments_and_api_keys_exit_with_code_2(self):
        base_env = {k: v for k, v in os.environ.items() if k != "NATSC_LLAMA_API_KEY"}
        for args in ([], ["0"], ["65536"], ["not-a-port"], ["1234", "extra"]):
            with self.subTest(args=args):
                result = subprocess.run(
                    [str(BINARY), *args],
                    env={**base_env, "NATSC_LLAMA_API_KEY": "valid-key"},
                    text=True,
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.strip())

        for key in (None, "", "bad key", "bad:key", "bad\\key", "x" * 257):
            with self.subTest(key=repr(key)):
                env = dict(base_env)
                if key is not None:
                    env["NATSC_LLAMA_API_KEY"] = key
                result = subprocess.run(
                    [str(BINARY), "12345"],
                    env=env,
                    text=True,
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.strip())

    def test_unix_socket_round_trip_invalid_prompt_and_sigterm(self):
        seen_requests = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                seen_requests.append((self.path, self.headers.get("Authorization"), body))
                payload = json.dumps({"content": "廃車"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        api_key = "natsc-test-key_123"
        with tempfile.TemporaryDirectory(prefix="natsc-scorer-") as runtime_dir:
            socket_path = Path(runtime_dir) / "natsc/scorer.sock"
            env = {
                **os.environ,
                "XDG_RUNTIME_DIR": runtime_dir,
                "NATSC_LLAMA_API_KEY": api_key,
            }
            proc = subprocess.Popen(
                [str(BINARY), str(httpd.server_port)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        _, stderr = proc.communicate(timeout=2)
                        self.fail(f"natsc_scorer exited early ({proc.returncode}): {stderr}")
                    if socket_path.exists():
                        break
                    time.sleep(0.02)
                else:
                    self.fail(f"Timed out waiting for {socket_path}")

                magic, version, kind, resp_gen, status, value, _debug = _send_wire_request(
                    socket_path, "\uee02車ｶﾞ\uee00はしゃ\uee01".encode("utf-8"), generation=7
                )
                self.assertEqual((magic, version, kind, resp_gen, status),
                                 (WIRE_MAGIC, WIRE_VERSION, WIRE_KIND_RESPONSE, 7, WIRE_STATUS_OK))
                self.assertEqual(value.decode("utf-8"), "廃車")
                self.assertEqual(len(seen_requests), 1)
                path, auth, body = seen_requests[0]
                self.assertEqual(path, "/completion")
                self.assertEqual(auth, f"Bearer {api_key}")
                self.assertEqual(body["prompt"], "\uee02車ガ\uee00はしゃ\uee01")

                magic, version, kind, resp_gen, status, value, debug = _send_wire_request(
                    socket_path, b"\xc0\xaf", generation=8
                )
                self.assertEqual((magic, version, kind, resp_gen, status),
                                 (WIRE_MAGIC, WIRE_VERSION, WIRE_KIND_RESPONSE, 8, WIRE_STATUS_ERROR))
                self.assertEqual(value, b"")
                self.assertEqual(debug, b"jinen_prompt_normalization_failed")

                proc.terminate()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertFalse(socket_path.exists())
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
