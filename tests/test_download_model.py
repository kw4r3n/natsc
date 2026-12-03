import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/download_model.py"
spec = importlib.util.spec_from_file_location("download_model", SCRIPT)
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        model.MODEL = Path(self.temp.name) / "model.gguf"
        self.payload = b"synthetic model bytes"
        model.SHA256 = hashlib.sha256(self.payload).hexdigest()
        model.SIZE = len(self.payload)

    def test_download_is_verified_and_atomic(self):
        with patch.object(model, "urlopen", return_value=io.BytesIO(self.payload)):
            model.download()
        self.assertEqual(model.MODEL.read_bytes(), self.payload)
        self.assertEqual(list(model.MODEL.parent.iterdir()), [model.MODEL])
        with patch.object(model, "urlopen", side_effect=AssertionError("unexpected network")):
            model.download()

    def test_existing_bad_file_is_preserved(self):
        model.MODEL.write_bytes(b"my file")
        with self.assertRaisesRegex(RuntimeError, "Preserving model"):
            model.download()
        self.assertEqual(model.MODEL.read_bytes(), b"my file")

    def test_mismatched_download_is_discarded(self):
        with patch.object(model, "urlopen", return_value=io.BytesIO(b"bad")):
            with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                model.download()
        self.assertEqual(list(model.MODEL.parent.iterdir()), [])

    def test_oversized_download_is_discarded(self):
        with patch.object(model, "urlopen", return_value=io.BytesIO(self.payload + b"x")):
            with self.assertRaisesRegex(RuntimeError, "exceeds expected size"):
                model.download()
        self.assertEqual(list(model.MODEL.parent.iterdir()), [])
