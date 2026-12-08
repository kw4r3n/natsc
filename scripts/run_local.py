#!/usr/bin/env python3
"""Own the two local inference processes; never bind a public interface."""

import argparse
import http.client
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import tempfile
import time

from download_model import MODEL

ROOT = Path(__file__).resolve().parents[1]
STARTUP_TIMEOUT_SECONDS = 60.0


def _startup_timeout_seconds():
    raw = os.environ.get("NATSC_STARTUP_TIMEOUT")
    if not raw:
        return STARTUP_TIMEOUT_SECONDS
    value = float(raw)
    if value <= 0:
        raise ValueError("NATSC_STARTUP_TIMEOUT must be positive")
    return value


def check_health(port, api_key, timeout=0.5):
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        conn.request("GET", "/health", headers={"Authorization": f"Bearer {api_key}"})
        response = conn.getresponse()
        response.read()
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def server_command(backend, threads, port, key_file):
    if backend not in ("cpu", "vulkan") or not 1 <= threads <= 128:
        raise ValueError("Invalid backend or thread count")
    directory = "runtime" if backend == "cpu" else "runtime-vulkan"
    command = [
        str(ROOT / f"build/{directory}/bin/llama-server"), "--model", str(MODEL),
        "--host", "127.0.0.1", "--port", str(port), "--api-key-file", str(key_file),
        "--ctx-size", "1024", "--parallel", "1", "--threads", str(threads),
        "--threads-batch", str(threads), "--no-webui", "--log-disable",
        "--gpu-layers", "0" if backend == "cpu" else "all",
    ]
    if backend == "vulkan":
        command += ["--device", "Vulkan0"]
    return command


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("cpu", "vulkan"), default="cpu")
    parser.add_argument("--threads", type=int, default=min(6, os.cpu_count() or 1))
    args = parser.parse_args()
    if not 1 <= args.threads <= 128:
        parser.error("--threads must be between 1 and 128")
    directory = "runtime" if args.backend == "cpu" else "runtime-vulkan"
    llama = ROOT / f"build/{directory}/bin/llama-server"
    scorer = ROOT / "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer"
    for path in (llama, scorer, MODEL):
        if not path.is_file():
            raise RuntimeError(f"Missing {path}; run make build runtime model first.")
    runtime_env = os.environ.get("XDG_RUNTIME_DIR", "")
    runtime_dir = Path(runtime_env) if runtime_env.startswith("/") else None
    temp_dir = runtime_dir if runtime_dir and runtime_dir.is_dir() else ROOT / "build"
    children = []
    with tempfile.TemporaryDirectory(prefix="natsc-", dir=temp_dir) as private:
        key = secrets.token_hex(32)
        key_file = Path(private) / "api-key"
        key_file.write_text(key + "\n")
        key_file.chmod(0o600)
        signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
        original_handlers = {number: signal.getsignal(number) for number in signals}
        stopped = False

        def stop(_number, _frame):
            nonlocal stopped
            stopped = True

        for number in signals:
            signal.signal(number, stop)
        try:
            startup_timeout = _startup_timeout_seconds()
            ready = False
            timed_out = False
            port = None
            for _ in range(3):
                if stopped:
                    break
                with socket.socket() as reservation:
                    reservation.bind(("127.0.0.1", 0))
                    port = str(reservation.getsockname()[1])
                llama_process = subprocess.Popen(
                    server_command(args.backend, args.threads, port, key_file))
                children = [llama_process]
                deadline = time.monotonic() + startup_timeout
                while not stopped and llama_process.poll() is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    if check_health(port, key, timeout=min(0.5, max(0.05, remaining))):
                        ready = llama_process.poll() is None
                        break
                    if time.monotonic() >= deadline:
                        timed_out = True
                        break
                    time.sleep(0.05)
                if ready or stopped or timed_out:
                    break
                llama_process.wait()
                children.clear()
            if not stopped:
                if timed_out:
                    raise RuntimeError(f"llama-server did not become healthy within {startup_timeout:g}s.")
                if not ready:
                    raise RuntimeError("llama-server exited before listening.")
                children.append(subprocess.Popen([str(scorer), port],
                    env={**os.environ, "NATSC_LLAMA_API_KEY": key}))
                print("Natsc local inference starting. Ctrl+C stops both processes.", flush=True)
                while not stopped and all(child.poll() is None for child in children):
                    time.sleep(0.2)
                if not stopped:
                    raise RuntimeError("A local inference process exited; stopping the other process.")
        finally:
            for number in signals:
                signal.signal(number, signal.SIG_IGN)
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            for number, handler in original_handlers.items():
                signal.signal(number, handler)


if __name__ == "__main__":
    main()
