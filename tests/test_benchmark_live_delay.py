import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location("benchmark_live_delay", Path(__file__).with_name("benchmark_live_delay.py"))
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


class LiveDelayTests(unittest.TestCase):
    def test_protobuf_uint32_delay_field(self):
        self.assertEqual(benchmark.delay_config(200), b"\xe0\x3e\xc8\x01")
        self.assertEqual(benchmark.delay_config(700), b"\xe0\x3e\xbc\x05")
        self.assertEqual(benchmark.delay_config(0, 100), b"\xe0\x3e\x00\xb0\x04\x64")
        self.assertEqual(benchmark.delay_config(200, 228), b"\xe0\x3e\xc8\x01\xb0\x04\xe4\x01")
        for invalid in (-1, 3001, "200", True):
            with self.assertRaises(ValueError):
                benchmark.delay_config(invalid)
            with self.assertRaises(ValueError):
                benchmark.delay_config(0, invalid)

    def test_requires_one_real_update(self):
        self.assertEqual(benchmark.parse_elapsed("before AI: 歯医者\nAI correction elapsed_ms: 461.25\n"), 461.25)
        for invalid in ("live preedit: 廃車", "AI correction elapsed_ms: 1\nAI correction elapsed_ms: 2\n"):
            with self.assertRaises(ValueError):
                benchmark.parse_elapsed(invalid)


if __name__ == "__main__":
    unittest.main()
