"""Measure synthetic Fcitx AI updates with isolated per-run Mozc settings."""

import json
import os
from pathlib import Path
import re
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time

from smoke_model import REQUEST, RESPONSE, read_exact, scorer_socket

ROOT = Path(__file__).resolve().parents[1]


def delay_config(delay, live_delay=None):
    result = bytearray()
    fields = [(1004, delay)]
    if live_delay is not None:
        fields.append((70, live_delay))
    for field, delay in fields:
        if not isinstance(delay, int) or isinstance(delay, bool) or not 0 <= delay <= 3000:
            raise ValueError("delay must be an integer between 0 and 3000 ms")
        for value in (field << 3, delay):
            while value > 127:
                result.append((value & 127) | 128)
                value >>= 7
            result.append(value)
    return bytes(result)


def parse_elapsed(output):
    values = re.findall(r"^AI correction elapsed_ms: ([0-9]+(?:\.[0-9]+)?)$", output, re.MULTILINE)
    if len(values) != 1:
        raise ValueError("expected one successful AI update timestamp")
    return float(values[0])


def ready(path):
    prompt = "\uee00キョウハイイテンキデスネ\uee01".encode()
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(2)
        connection.connect(str(path))
        connection.sendall(REQUEST.pack(0x315A4E5A, 1, 1, 1, 1000, 64, len(prompt)) + prompt)
        magic, version, kind, generation, status, _, size, debug_size = RESPONSE.unpack(
            read_exact(connection, RESPONSE.size))
        assert (magic, version, kind, generation) == (0x315A4E5A, 1, 2, 1)
        assert size <= 4096 and debug_size <= 4096
        value = read_exact(connection, size).decode()
        read_exact(connection, debug_size)
        return status == 0 and value == "今日はいい天気ですね"


def main():
    path = scorer_socket()
    if path.exists():
        raise RuntimeError("An inference socket already exists; preserving the running scorer")
    directory = ROOT / "build/benchmark"
    directory.mkdir(parents=True, exist_ok=True)
    results = {"model": "jinen-v2-small-Q5_K_M", "backend": "CPU", "threads": 4,
               "input": "haisha", "context": "車が壊れたので", "expected": "廃車",
               "timing": "last key delivery to AI preedit update, excluding engine startup", "runs": {}}
    log_path = directory / "live-delay.log"
    with log_path.open("w") as log, tempfile.TemporaryDirectory(dir=directory) as private:
        runner = subprocess.Popen([sys.executable, "scripts/run_local.py", "--threads", "4"], cwd=ROOT,
                                  stdout=log, stderr=log, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while True:
                if runner.poll() is not None:
                    raise RuntimeError(f"inference exited; see {log_path}")
                try:
                    if ready(path):
                        break
                except (OSError, AssertionError):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("inference readiness timed out")
                time.sleep(.1)
            cases = [(228, delay, "--ai") for delay in (700, 300, 200, 100)]
            cases += [(100, 0, "--ai"), (100, 0, "--ai-paced")]
            for live_delay, delay, mode in cases:
                config = Path(private) / "config.pb"
                config.write_bytes(delay_config(delay, live_delay))
                label = f"{live_delay}+{delay}" + ("-paced" if mode == "--ai-paced" else "")
                elapsed = []
                for _ in range(3):
                    process = subprocess.run([
                        str(ROOT / "build/smoke_fcitx"), "build/smoke", mode], cwd=ROOT,
                        env={**os.environ, "NATSC_SMOKE_CONFIG": str(config)},
                        text=True, capture_output=True, timeout=20)
                    log.write(process.stdout + process.stderr)
                    log.flush()
                    if process.returncode:
                        raise RuntimeError(f"Fcitx smoke failed for {label} ms; see {log_path}")
                    elapsed.append(parse_elapsed(process.stdout))
                results["runs"][label] = {
                    "elapsed_ms": elapsed, "median_ms": round(statistics.median(elapsed), 2)}
                print(label, results["runs"][label], flush=True)
            (directory / "live-delay.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
        finally:
            if runner.poll() is None:
                runner.send_signal(signal.SIGINT)
            try:
                runner.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(runner.pid, signal.SIGKILL)
                runner.wait()


if __name__ == "__main__":
    main()
