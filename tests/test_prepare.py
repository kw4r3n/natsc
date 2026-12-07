from contextlib import redirect_stderr
import importlib.util
import io
import json
import os
from pathlib import Path
from unittest.mock import patch
import subprocess
import shutil
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/prepare.py"
spec = importlib.util.spec_from_file_location("prepare", SCRIPT)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


def has_lrelease():
    try:
        return bool(prepare.find_lrelease())
    except RuntimeError:
        return False


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        prepare.ROOT = self.root
        (self.root / "scripts").mkdir()
        (self.root / "scripts/prepare.py").write_bytes(SCRIPT.read_bytes())
        (self.root / "patches").mkdir()
        (self.root / "runtime").mkdir()
        (self.root / "overlay/src").mkdir(parents=True)
        (self.root / "overlay/src/local.txt").write_text("local\n")
        lock = {}
        for name in ["mozkey", "fcitx-mozc", "llama.cpp"]:
            repo = self.root / "build" / name
            repo.mkdir(parents=True)
            prepare.run("git", "init", "-q", str(repo))
            (repo / "base.txt").write_text("base\n")
            if name == "fcitx-mozc":
                (repo / "src/unix/fcitx5").mkdir(parents=True)
                (repo / "src/unix/fcitx5/client.cc").write_text("frontend\n")
            prepare.run("git", "add", ".", cwd=repo)
            prepare.run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture", cwd=repo)
            lock[name] = {"url": str(repo), "commit": prepare.run("git", "rev-parse", "HEAD", cwd=repo)}
        (self.root / "upstream.json").write_text(json.dumps(lock))

    def test_assembles_and_repeats_without_overwriting_edits(self):
        prepare.prepare()
        target = self.root / "build/mozkey"
        self.assertEqual((target / "src/unix/fcitx5/client.cc").read_text(), "frontend\n")
        (target / "src/local.txt").write_text("my edit\n")
        prepare.prepare()
        self.assertEqual((target / "src/local.txt").read_text(), "my edit\n")

    @unittest.skipUnless(has_lrelease(), "Requires Qt Linguist tools")
    def test_compiles_translation_catalogs(self):
        directory = self.root / "overlay/src/gui/config_dialog"
        directory.mkdir(parents=True)
        (directory / "config_dialog_en.qtts").write_text('<TS version="2.1" language="en"><context><name>ConfigDialog</name><message><source>即時</source><translation>Immediately</translation></message></context></TS>')
        prepare.prepare()
        output = self.root / "build/mozkey/src/gui/config_dialog/config_dialog_en.qm"
        self.assertGreater(output.stat().st_size, 16)

    @unittest.skipUnless(has_lrelease(), "Requires Qt Linguist tools")
    def test_bad_translation_does_not_mark_prepared(self):
        directory = self.root / "overlay/src/gui/config_dialog"
        directory.mkdir(parents=True)
        (directory / "config_dialog_en.qtts").write_text("not XML")
        with self.assertRaises(subprocess.CalledProcessError):
            prepare.prepare()
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build/mozkey"), "")
        (directory / "config_dialog_en.qtts").write_text('<TS version="2.1" language="en"></TS>')
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_refuses_dirty_upstream(self):
        (self.root / "build/mozkey/base.txt").write_text("my edit\n")
        with self.assertRaisesRegex(RuntimeError, "Preserving modified"):
            prepare.prepare()
        self.assertEqual((self.root / "build/mozkey/base.txt").read_text(), "my edit\n")

    def test_detects_renamed_overlay(self):
        prepare.prepare()
        (self.root / "overlay/src/local.txt").rename(self.root / "overlay/src/renamed.txt")
        with self.assertRaisesRegex(RuntimeError, "inputs changed"):
            prepare.prepare()

    def test_invalid_patch_never_marks_prepared(self):
        (self.root / "patches/bad.patch").write_text("not a patch\n")
        with self.assertRaises(subprocess.CalledProcessError):
            prepare.prepare()
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        (self.root / "patches/bad.patch").unlink()
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_applies_runtime_patch_to_llama_cpp(self):
        (self.root / "runtime/test.patch").write_text(
            "--- a/base.txt\n+++ b/base.txt\n@@ -1 +1 @@\n-base\n+patched\n"
        )
        prepare.prepare()
        self.assertEqual((self.root / "build/llama.cpp/base.txt").read_text(), "patched\n")
        self.assertEqual((self.root / "build/mozkey/base.txt").read_text(), "base\n")
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_invalid_runtime_patch_never_marks_prepared(self):
        (self.root / "runtime/bad.patch").write_text("not a patch\n")
        with self.assertRaises(subprocess.CalledProcessError):
            prepare.prepare()
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build/llama.cpp"), "")
        (self.root / "runtime/bad.patch").unlink()
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_failed_fetch_can_be_retried(self):
        lock = json.loads((self.root / "upstream.json").read_text())
        upstream = self.root / "upstream-mozkey"
        (self.root / "build/mozkey").rename(upstream)
        lock["mozkey"]["url"] = str(upstream)
        (self.root / "upstream.json").write_text(json.dumps(lock))
        original = prepare.run

        def fail_fetch(*args, **kwargs):
            if "fetch" in args:
                raise subprocess.CalledProcessError(1, args)
            return original(*args, **kwargs)

        with patch.object(prepare, "run", side_effect=fail_fetch):
            with self.assertRaises(subprocess.CalledProcessError):
                prepare.prepare()
        self.assertFalse((self.root / "build/mozkey").exists())
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_publication_failure_restores_original_trees(self):
        original = Path.rename
        failed = False

        def fail_second_tree(path, destination):
            nonlocal failed
            if Path(destination) == self.root / "build/fcitx-mozc" and not failed:
                failed = True
                raise OSError("publication failed")
            return original(path, destination)

        with patch.object(Path, "rename", fail_second_tree):
            with self.assertRaisesRegex(OSError, "publication failed"):
                prepare.prepare()
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        for name in ("mozkey", "fcitx-mozc"):
            self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build" / name), "")
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def test_stamp_publication_failure_can_be_retried(self):
        original = Path.replace

        def fail_after_replace(path, destination):
            result = original(path, destination)
            if Path(destination) == self.root / "build/prepared.sha256":
                raise OSError("stamp publication failed")
            return result

        with patch.object(Path, "replace", fail_after_replace):
            with self.assertRaisesRegex(OSError, "stamp publication failed"):
                prepare.prepare()
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build/mozkey"), "")
        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

    def check_failed_rollback(self, failed_source):
        original = Path.rename

        def fail_publish_and_restore(path, destination):
            if Path(destination) == self.root / "build/fcitx-mozc" and path.name == "fcitx-mozc":
                raise OSError("publication failed")
            if path.name == failed_source + ".previous":
                raise OSError("rollback failed")
            return original(path, destination)

        with patch.object(Path, "rename", fail_publish_and_restore):
            with self.assertRaisesRegex(ExceptionGroup, "rollback failed"):
                prepare.prepare()
        backups = list((self.root / "build").glob(f".natsc-prepare-*/{failed_source}.previous/base.txt"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "base\n")
        self.assertFalse((self.root / "build/prepared.sha256").exists())
        restored = "fcitx-mozc" if failed_source == "mozkey" else "mozkey"
        self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build" / restored), "")

    def test_failed_rollback_keeps_original_sources(self):
        self.check_failed_rollback("mozkey")

    def test_rollback_continues_after_restore_failure(self):
        self.check_failed_rollback("fcitx-mozc")

    def test_edit_during_preparation_is_not_replaced(self):
        original = prepare.run
        directory = self.root / "overlay/src/gui/config_dialog"
        directory.mkdir(parents=True)
        (directory / "config_dialog_en.qtts").write_text("mocked compiler input")
        edited = self.root / "build/mozkey/base.txt"

        def edit_source(*args, **kwargs):
            if args[0] == "lrelease-mock":
                edited.write_text("edit made during preparation\n")
                return ""
            return original(*args, **kwargs)

        with patch.object(prepare, "find_lrelease", return_value="lrelease-mock"), \
             patch.object(prepare, "run", side_effect=edit_source):
            with self.assertRaisesRegex(RuntimeError, "Preserving modified"):
                prepare.prepare()
        self.assertEqual(edited.read_text(), "edit made during preparation\n")
        self.assertFalse((self.root / "build/prepared.sha256").exists())

    def test_ignored_file_edit_survives_in_source_backup(self):
        original = prepare.run
        directory = self.root / "overlay/src/gui/config_dialog"
        directory.mkdir(parents=True)
        (directory / "config_dialog_en.qtts").write_text("mocked compiler input")
        source = self.root / "build/mozkey"
        (source / ".git/info/exclude").write_text("local-notes\n")
        (source / "local-notes").write_text("original notes\n")

        def edit_notes(*args, **kwargs):
            if args[0] == "lrelease-mock":
                (source / "local-notes").write_text("notes edited during preparation\n")
                return ""
            return original(*args, **kwargs)

        with patch.object(prepare, "find_lrelease", return_value="lrelease-mock"), \
             patch.object(prepare, "run", side_effect=edit_notes):
            prepare.prepare()
        backups = list((self.root / "build").glob(".natsc-prepare-*/mozkey.previous/local-notes"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "notes edited during preparation\n")

    def test_find_lrelease_override_and_fallbacks(self):
        custom = self.root / "custom-lrelease"
        custom.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\nPath(sys.argv[sys.argv.index('-qm') + 1]).write_bytes(b'QM!')\n")
        custom.chmod(0o700)
        directory = self.root / "overlay/src/gui/config_dialog"
        directory.mkdir(parents=True)
        (directory / "config_dialog_en.qtts").write_text('<TS version="2.1" language="en"></TS>')
        with patch.dict(os.environ, {"LRELEASE": str(custom)}):
            self.assertEqual(prepare.find_lrelease(), str(custom))
            prepare.prepare()
        self.assertEqual((self.root / "build/mozkey/src/gui/config_dialog/config_dialog_en.qm").read_bytes(), b"QM!")

        with patch.dict(os.environ, {"LRELEASE": str(self.root / "missing-lrelease")}):
            with self.assertRaisesRegex(RuntimeError, "Configured LRELEASE"):
                prepare.find_lrelease()

        with patch.dict(os.environ, {}, clear=True), \
             patch.object(prepare.shutil, "which", side_effect=lambda name: "/usr/bin/lrelease-qt6" if name == "lrelease-qt6" else None):
            self.assertEqual(prepare.find_lrelease(), "/usr/bin/lrelease-qt6")

        with patch.dict(os.environ, {}, clear=True), \
             patch.object(prepare.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Missing Qt Linguist"):
                prepare.find_lrelease()

        def pkg_config_which(name):
            if name == "pkg-config":
                return "/usr/bin/pkg-config"
            if name == "/opt/qt6/bin/lrelease":
                return "/opt/qt6/bin/lrelease"
            return None

        mock_proc = subprocess.CompletedProcess(
            args=["pkg-config"], returncode=0, stdout="/opt/qt6/bin\n", stderr=""
        )
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(prepare.shutil, "which", side_effect=pkg_config_which), \
             patch.object(prepare.subprocess, "run", return_value=mock_proc):
            self.assertEqual(prepare.find_lrelease(), "/opt/qt6/bin/lrelease")

        with patch.dict(os.environ, {}, clear=True), \
             patch.object(
                 prepare.shutil,
                 "which",
                 side_effect=lambda name: "/usr/lib/qt6/bin/lrelease" if name == "/usr/lib/qt6/bin/lrelease" else None,
             ):
            self.assertEqual(prepare.find_lrelease(), "/usr/lib/qt6/bin/lrelease")

    def test_is_stale_and_refresh_archives_old_sources_and_keeps_models(self):
        lock = json.loads((self.root / "upstream.json").read_text())
        for name in ("mozkey", "fcitx-mozc", "llama.cpp"):
            upstream = self.root / f"upstream-{name}"
            shutil.copytree(self.root / "build" / name, upstream)
            lock[name]["url"] = str(upstream)
        (self.root / "upstream.json").write_text(json.dumps(lock))

        self.assertFalse(prepare.is_stale(self.root))
        prepare.prepare()
        self.assertFalse(prepare.is_stale(self.root))
        models_dir = self.root / "build/models"
        models_dir.mkdir(parents=True)
        (models_dir / "keep.gguf").write_bytes(b"gguf")

        (self.root / "overlay/src/local.txt").write_text("updated\n")
        self.assertTrue(prepare.is_stale(self.root))

        prepare.prepare(refresh=True)
        self.assertFalse(prepare.is_stale(self.root))
        self.assertEqual((self.root / "build/mozkey/src/local.txt").read_text(), "updated\n")
        self.assertEqual((models_dir / "keep.gguf").read_bytes(), b"gguf")
        archived = list((self.root / "build").glob(".natsc-previous-*/mozkey"))
        self.assertEqual(len(archived), 1)

    def test_run_reports_stderr_on_failure(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError):
            prepare.run(sys.executable, "-c", "import sys; sys.stderr.write('prepare failure detail\\n'); sys.exit(2)")
        self.assertIn("prepare failure detail", stderr.getvalue())

    def test_missing_build_dir_despite_matching_stamp_reprepares(self):
        lock = json.loads((self.root / "upstream.json").read_text(encoding="utf-8"))
        for name in ("mozkey", "fcitx-mozc", "llama.cpp"):
            upstream = self.root / f"upstream-{name}"
            shutil.copytree(self.root / "build" / name, upstream)
            lock[name]["url"] = str(upstream)
        (self.root / "upstream.json").write_text(json.dumps(lock), encoding="utf-8")

        prepare.prepare()
        self.assertTrue((self.root / "build/prepared.sha256").is_file())
        for name in ("mozkey", "fcitx-mozc", "llama.cpp"):
            shutil.rmtree(self.root / "build" / name)
        self.assertTrue((self.root / "build/prepared.sha256").is_file())

        prepare.prepare()
        for name in ("mozkey", "fcitx-mozc", "llama.cpp"):
            self.assertTrue((self.root / "build" / name).is_dir())
        self.assertEqual((self.root / "build/mozkey/src/local.txt").read_text(encoding="utf-8"), "local\n")

    def test_rollback_restores_tree_if_interrupted_right_after_backup_rename(self):
        original = Path.rename

        def interrupt_after_backup_rename(path, destination):
            result = original(path, destination)
            if Path(destination).name == "mozkey.previous":
                raise KeyboardInterrupt("interrupted right after backup rename")
            return result

        with patch.object(Path, "rename", interrupt_after_backup_rename):
            with self.assertRaises(KeyboardInterrupt):
                prepare.prepare()
        self.assertTrue((self.root / "build/mozkey").is_dir())
        self.assertEqual(prepare.run("git", "status", "--porcelain", cwd=self.root / "build/mozkey"), "")


if __name__ == "__main__":
    unittest.main()
