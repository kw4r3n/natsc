"""Exercise real local jinen inference with synthetic input only."""

import os
from pathlib import Path
import socket
import struct
import time

REQUEST = struct.Struct("=IHHIIII")
RESPONSE = struct.Struct("=IHHIIIII")


def scorer_socket():
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    directory = Path(runtime) / "natsc" if runtime.startswith("/") else Path(f"/tmp/natsc_zenz_{os.geteuid()}")
    return directory / "scorer.sock"


def read_exact(connection, size):
    result = b""
    while len(result) < size:
        chunk = connection.recv(size - len(result))
        assert chunk, "truncated response"
        result += chunk
    return result


def main():
    path = str(scorer_socket())
    cases = [
        ("", "キョウハイイテンキデスネ", "今日はいい天気ですね"),
        ("", "ｷｮｳﾊｲｲﾃﾝｷﾃﾞｽﾈ", "今日はいい天気ですね"),
        ("歯が痛いので", "ハイシャ", "歯医者"),
        ("車が壊れたので", "ハイシャ", "廃車"),
    ]
    for generation, (context, reading, expected) in enumerate(cases, 1):
        prompt = (("\uee02" + context if context else "") + "\uee00" + reading + "\uee01").encode()
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(3)
            connection.connect(path)
            started = time.perf_counter()
            connection.sendall(REQUEST.pack(0x315A4E5A, 1, 1, generation, 1000, 64, len(prompt)) + prompt)
            magic, version, kind, returned, status, latency, value_size, debug_size = RESPONSE.unpack(read_exact(connection, RESPONSE.size))
            assert (magic, version, kind, returned) == (0x315A4E5A, 1, 2, generation)
            assert value_size <= 4096 and debug_size <= 4096
            value = read_exact(connection, value_size).decode()
            debug = read_exact(connection, debug_size).decode()
            elapsed = round((time.perf_counter() - started) * 1000, 1)
            print({"reading": reading, "output": value, "status": status, "elapsed_ms": elapsed, "debug": debug})
            assert status == 0 and value == expected


if __name__ == "__main__":
    main()
