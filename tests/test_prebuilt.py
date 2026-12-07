import hashlib
import io
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import prebuilt


class _FakeResponse:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class PrebuiltTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_detect_release_target_variants(self):
        self.assertEqual(
            prebuilt.detect_release_target(
                'ID=ubuntu\nVERSION_ID="24.04"\nVERSION_CODENAME=noble\n', "x86_64"
            ),
            "ubuntu-24.04-x86_64",
        )
        self.assertEqual(
            prebuilt.detect_release_target(
                'ID=kubuntu\nID_LIKE=ubuntu debian\nUBUNTU_CODENAME=noble\n', "x86_64"
            ),
            "ubuntu-24.04-x86_64",
        )
        self.assertEqual(
            prebuilt.detect_release_target(
                'ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n', "x86_64"
            ),
            "debian-13-x86_64",
        )
        self.assertEqual(
            prebuilt.detect_release_target('ID=fedora\nVERSION_ID=43\n', "x86_64"),
            "fedora-x86_64",
        )
        self.assertEqual(
            prebuilt.detect_release_target('ID=cachyos\nID_LIKE=arch\n', "x86_64"),
            "arch-x86_64",
        )
        self.assertEqual(
            prebuilt.detect_release_target('ID="opensuse-tumbleweed"\n', "x86_64"),
            "opensuse-tumbleweed-x86_64",
        )
        self.assertIsNone(
            prebuilt.detect_release_target('ID=ubuntu\nVERSION_ID="24.04"\n', "aarch64")
        )
        self.assertIsNone(
            prebuilt.detect_release_target('ID=alpine\nVERSION_ID="3.21"\n', "x86_64")
        )

    def test_parse_sha256sums_and_release_urls(self):
        digest_a = "a" * 64
        digest_b = "b" * 64
        parsed = prebuilt.parse_sha256sums(
            f"# comment\n{digest_a}  natsc-arch-x86_64.tar.gz\n{digest_b} *natsc-fedora-x86_64.tar.gz\n"
        )
        self.assertEqual(
            parsed,
            {
                "natsc-arch-x86_64.tar.gz": digest_a,
                "natsc-fedora-x86_64.tar.gz": digest_b,
            },
        )
        self.assertEqual(
            prebuilt.release_urls("arch-x86_64", repo="kw4r3n/natsc", version="latest"),
            (
                "https://github.com/kw4r3n/natsc/releases/latest/download/natsc-arch-x86_64.tar.gz",
                "https://github.com/kw4r3n/natsc/releases/latest/download/SHA256SUMS.txt",
            ),
        )
        self.assertEqual(
            prebuilt.release_urls("fedora-x86_64", repo="kw4r3n/natsc", version="v0.1.0"),
            (
                "https://github.com/kw4r3n/natsc/releases/download/v0.1.0/natsc-fedora-x86_64.tar.gz",
                "https://github.com/kw4r3n/natsc/releases/download/v0.1.0/SHA256SUMS.txt",
            ),
        )

    def _populate_source_tree(self, src_root: Path):
        for rel, mode in (*prebuilt.CORE_ARTIFACTS, *prebuilt.SUPPORT_FILES, *prebuilt.CANDIDATE_UI_ARTIFACTS):
            dest = src_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(f"data:{rel}".encode())
            dest.chmod(mode)
        for rel in ("data/icons/natsc-16.png", "data/icons/natsc.svg", "data/themes/natsc-light/theme.conf"):
            dest = src_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"asset")
        latin_so = src_root / "build/lexical/addon/natsclatin.so"
        latin_so.parent.mkdir(parents=True, exist_ok=True)
        latin_so.write_bytes(b"latin-so")
        latin_share = src_root / "build/lexical/share/fcitx5/natsc-latin"
        latin_share.mkdir(parents=True, exist_ok=True)
        (latin_share / "en.sqlite3").write_bytes(b"en-db")
        for rel in prebuilt.LATIN_DATA_FILES:
            dest = src_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("[Addon]\nLibrary=natsclatin\n")

    def test_package_extract_and_download_verify(self):
        src_root = self.root / "src"
        self._populate_source_tree(src_root)
        archive_path = self.root / "out/natsc-arch-x86_64.tar.gz"
        out, digest = prebuilt.package_bundle(
            src_root, archive_path, target="arch-x86_64", version="v1.0.0", git_sha="deadbeef"
        )
        self.assertEqual(out, archive_path.resolve())
        self.assertEqual(out.stat().st_mode & 0o777, 0o644)
        self.assertEqual(digest, prebuilt.sha256_file(out))

        extracted, meta = prebuilt.extract_local_bundle(out, self.root / "local-extract")
        self.assertEqual(meta["target"], "arch-x86_64")
        self.assertEqual(meta["version"], "v1.0.0")
        self.assertIn("latin", meta["components"])
        self.assertTrue((extracted / "build/runtime/bin/llama-server").is_file())
        self.assertTrue((extracted / "LICENSE").is_file())
        self.assertTrue((extracted / "THIRD_PARTY_NOTICES.md").is_file())
        self.assertEqual((extracted / "install.sh").stat().st_mode & 0o777, 0o755)

        archive_bytes = out.read_bytes()
        sums_bytes = f"{digest}  natsc-arch-x86_64.tar.gz\n".encode("utf-8")

        def fake_urlopen(req, timeout=30):
            url = req.full_url if hasattr(req, "full_url") else req
            if url.endswith("SHA256SUMS.txt"):
                return _FakeResponse(sums_bytes)
            if url.endswith("natsc-arch-x86_64.tar.gz"):
                return _FakeResponse(archive_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(prebuilt, "urlopen", side_effect=fake_urlopen):
            dl_root, dl_meta = prebuilt.download_release_bundle(
                "arch-x86_64", self.root / "dl-ok", version="v1.0.0"
            )
        self.assertEqual(dl_meta["git_sha"], "deadbeef")
        self.assertTrue((dl_root / "scripts/install.py").is_file())

        bad_sums = f"{'0' * 64}  natsc-arch-x86_64.tar.gz\n".encode("utf-8")

        def fake_urlopen_bad(req, timeout=30):
            url = req.full_url if hasattr(req, "full_url") else req
            if url.endswith("SHA256SUMS.txt"):
                return _FakeResponse(bad_sums)
            return _FakeResponse(archive_bytes)

        with patch.object(prebuilt, "urlopen", side_effect=fake_urlopen_bad):
            with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                prebuilt.download_release_bundle(
                    "arch-x86_64", self.root / "dl-bad", version="v1.0.0"
                )
        self.assertFalse((self.root / "dl-bad/bundle").exists())

    def test_safe_extract_tar_rejects_traversal_and_symlinks(self):
        bad_tar = self.root / "traversal.tar.gz"
        with tarfile.open(bad_tar, "w:gz") as tf:
            info = tarfile.TarInfo("../escape")
            data = b"pwn"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        with self.assertRaisesRegex(RuntimeError, "Unsafe archive path"):
            prebuilt.safe_extract_tar(bad_tar, self.root / "extract1")

        sym_tar = self.root / "symlink.tar.gz"
        with tarfile.open(sym_tar, "w:gz") as tf:
            info = tarfile.TarInfo("link")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        with self.assertRaisesRegex(RuntimeError, "Unsupported archive entry"):
            prebuilt.safe_extract_tar(sym_tar, self.root / "extract2")

    def test_package_bundle_requires_latin_artifacts_when_enabled(self):
        src_root = self.root / "src-latin"
        self._populate_source_tree(src_root)
        archive_path = self.root / "out/natsc-arch-x86_64.tar.gz"

        (src_root / "build/lexical/addon/natsclatin.so").unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing latin build artifact"):
            prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64", include_latin=True)

        (src_root / "build/lexical/addon/natsclatin.so").write_bytes(b"latin-so")
        (src_root / "build/lexical/share/fcitx5/natsc-latin/en.sqlite3").unlink()
        with self.assertRaisesRegex(RuntimeError, "No latin data files"):
            prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64", include_latin=True)

        shutil.rmtree(src_root / "build/lexical/share/fcitx5/natsc-latin")
        with self.assertRaisesRegex(RuntimeError, "Missing latin data directory"):
            prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64", include_latin=True)

    def test_package_bundle_guards_ggml_native_cmake_cache(self):
        src_root = self.root / "src-native"
        self._populate_source_tree(src_root)
        cmake_cache = src_root / "build/runtime/CMakeCache.txt"
        cmake_cache.write_text("CMAKE_BUILD_TYPE:STRING=Release\nGGML_NATIVE:BOOL=ON\n", encoding="utf-8")
        archive_path = self.root / "out/natsc-arch-x86_64.tar.gz"

        with self.assertRaisesRegex(RuntimeError, "GGML_NATIVE:BOOL=OFF"):
            prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64")

        out, _ = prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64", allow_native=True)
        self.assertTrue(out.is_file())

        cmake_cache.write_text("CMAKE_BUILD_TYPE:STRING=Release\nGGML_NATIVE:BOOL=OFF\n", encoding="utf-8")
        out2, _ = prebuilt.package_bundle(src_root, archive_path, target="arch-x86_64")
        self.assertTrue(out2.is_file())


if __name__ == "__main__":
    unittest.main()
