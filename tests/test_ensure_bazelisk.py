import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ensure_bazelisk


class _MockResponse:
    def __init__(self, payload):
        self._stream = io.BytesIO(payload)

    def read(self, size=-1):
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class EnsureBazeliskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_arch_spec_mapping(self):
        self.assertEqual(ensure_bazelisk.arch_spec("x86_64")["asset"], "bazelisk-linux-amd64")
        self.assertEqual(ensure_bazelisk.arch_spec("amd64")["asset"], "bazelisk-linux-amd64")
        self.assertEqual(ensure_bazelisk.arch_spec("aarch64")["asset"], "bazelisk-linux-arm64")
        self.assertEqual(ensure_bazelisk.arch_spec("arm64")["asset"], "bazelisk-linux-arm64")
        self.assertIsNone(ensure_bazelisk.arch_spec("riscv64"))

    def test_find_bazelisk_precedence(self):
        local_bin = Path.home() / ".local/bin/bazelisk"
        tool_bin = self.root / "build/tools/bazelisk"

        # 1. Explicit BAZELISK override
        def which_override(name):
            return "/custom/bazelisk" if name == "custom-baz" else "/usr/bin/bazelisk"

        path, is_override = ensure_bazelisk.find_bazelisk(
            root=self.root, environ={"BAZELISK": "custom-baz"}, which_fn=which_override
        )
        self.assertEqual((path, is_override), ("/custom/bazelisk", True))

        # 2. PATH bazelisk
        path, is_override = ensure_bazelisk.find_bazelisk(
            root=self.root,
            environ={},
            which_fn=lambda name: "/usr/bin/bazelisk" if name == "bazelisk" else None,
        )
        self.assertEqual((path, is_override), ("/usr/bin/bazelisk", False))

        # 3. ~/.local/bin/bazelisk
        path, is_override = ensure_bazelisk.find_bazelisk(
            root=self.root,
            environ={},
            which_fn=lambda name: str(local_bin) if name == str(local_bin) else None,
        )
        self.assertEqual((path, is_override), (str(local_bin), False))

        # 4. build/tools/bazelisk
        path, is_override = ensure_bazelisk.find_bazelisk(
            root=self.root,
            environ={},
            which_fn=lambda name: str(tool_bin) if name == str(tool_bin) else None,
        )
        self.assertEqual((path, is_override), (str(tool_bin), False))

    def test_ensure_bazelisk_downloads_verifies_and_reuses(self):
        payload = b"#!/bin/sh\necho bazelisk\n"
        digest = hashlib.sha256(payload).hexdigest()
        spec = {"asset": "bazelisk-linux-amd64", "sha256": digest, "size": len(payload)}

        def which_only_local(name):
            dest = self.root / "build/tools/bazelisk"
            if name == str(dest) and dest.is_file():
                return str(dest)
            return None

        with (
            patch.object(ensure_bazelisk, "arch_spec", return_value=spec),
            patch.object(ensure_bazelisk, "urlopen", return_value=_MockResponse(payload)) as open_mock,
        ):
            resolved = ensure_bazelisk.ensure_bazelisk(
                root=self.root, environ={}, which_fn=which_only_local
            )
            self.assertEqual(resolved, str(self.root / "build/tools/bazelisk"))
            self.assertEqual(Path(resolved).read_bytes(), payload)
            self.assertEqual(Path(resolved).stat().st_mode & 0o777, 0o755)
            open_mock.assert_called_once()

            # Second call reuses existing verified binary without re-downloading.
            resolved_again = ensure_bazelisk.ensure_bazelisk(
                root=self.root, environ={}, which_fn=which_only_local
            )
            self.assertEqual(resolved_again, resolved)
            open_mock.assert_called_once()

    def test_ensure_bazelisk_rejects_bad_checksum_symlink_and_oversize(self):
        payload = b"valid-payload"
        spec = {
            "asset": "bazelisk-linux-amd64",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "size": len(payload),
        }
        dest = self.root / "build/tools/bazelisk"

        # Tampered existing file
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"tampered")
        with (
            patch.object(ensure_bazelisk, "arch_spec", return_value=spec),
            self.assertRaisesRegex(RuntimeError, "unexpected checksum"),
        ):
            ensure_bazelisk.ensure_bazelisk(root=self.root, environ={}, which_fn=lambda _n: None)
        dest.unlink()

        # Symlink at destination
        outside = self.root / "outside"
        outside.write_text("keep")
        dest.symlink_to(outside)
        with (
            patch.object(ensure_bazelisk, "arch_spec", return_value=spec),
            self.assertRaisesRegex(RuntimeError, "symlink"),
        ):
            ensure_bazelisk.ensure_bazelisk(root=self.root, environ={}, which_fn=lambda _n: None)
        dest.unlink()

        # Checksum mismatch on download
        with (
            patch.object(ensure_bazelisk, "arch_spec", return_value=spec),
            patch.object(ensure_bazelisk, "urlopen", return_value=_MockResponse(b"wrong")),
            self.assertRaisesRegex(RuntimeError, "checksum mismatch"),
        ):
            ensure_bazelisk.ensure_bazelisk(root=self.root, environ={}, which_fn=lambda _n: None)
        self.assertFalse(dest.exists())

        # Oversized download
        with (
            patch.object(ensure_bazelisk, "arch_spec", return_value=spec),
            patch.object(ensure_bazelisk, "urlopen", return_value=_MockResponse(b"x" * (len(payload) + 1))),
            self.assertRaisesRegex(RuntimeError, "exceeds expected size"),
        ):
            ensure_bazelisk.ensure_bazelisk(root=self.root, environ={}, which_fn=lambda _n: None)
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
