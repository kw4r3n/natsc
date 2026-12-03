import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import install as unified_installer
import install_candidate_ui
import install_runtime


class UnifiedInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.data = self.root / "data"
        self.config = self.root / "config"
        self.state = self.root / "state"
        self.addons = self.root / "lib-fcitx5"
        self.addCleanup(patch.stopall)

        patch.object(unified_installer, "ROOT", self.source).start()
        patch.object(install_runtime, "ROOT", self.source).start()
        patch.object(install_candidate_ui, "ROOT", self.source).start()
        patch.object(install_runtime, "SHA256", hashlib.sha256(b"model").hexdigest()).start()

        # Populate runtime source fixtures
        for rel in install_runtime.FILES:
            dest = self.source / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if rel == str(install_runtime.MODEL_PATH):
                dest.write_bytes(b"model")
            else:
                dest.write_bytes(f"fixture:{rel}".encode())
                if rel.startswith(("build/", "scripts/")):
                    dest.chmod(0o755)

        # Populate Fcitx addon/im templates, icons, themes
        for rel in (
            "data/natsc-addon.conf",
            "data/natsc-inputmethod.conf",
            "latin/data/natsclatin.conf",
            *(f"latin/data/natsc-latin-{lang}.conf" for lang in unified_installer.LATIN_LANGS),
        ):
            src = Path(__file__).resolve().parents[1] / rel
            dest = self.source / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())

        for name in unified_installer.ICON_NAMES:
            for size in unified_installer.ICON_SIZES:
                dest = self.source / f"data/icons/{name}-{size}.png"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(f"png:{name}:{size}".encode())
            svg = self.source / f"data/icons/{name}.svg"
            svg.write_bytes(f"svg:{name}".encode())

        for theme in ("natsc-light", "natsc-dark"):
            theme_file = self.source / f"data/themes/{theme}/theme.conf"
            theme_file.parent.mkdir(parents=True, exist_ok=True)
            theme_file.write_text(f"[Metadata]\nName={theme}\n")

        # Populate candidate-ui fixtures
        shutil.copytree(Path(__file__).resolve().parents[1] / "candidate-ui", self.source / "candidate-ui")
        quick_so = self.source / "build/candidate-ui/libnatscquick.so"
        quick_so.parent.mkdir(parents=True, exist_ok=True)
        quick_so.write_bytes(b"quick-so")

        # Populate latin build fixtures
        latin_so = self.source / "build/lexical/addon/natsclatin.so"
        latin_so.parent.mkdir(parents=True, exist_ok=True)
        latin_so.write_bytes(b"latin-so")
        latin_data = self.source / "build/lexical/share/fcitx5/natsc-latin"
        latin_data.mkdir(parents=True, exist_ok=True)
        (latin_data / "en.sqlite3").write_bytes(b"en-db")
        (latin_data / "SOURCES.json").write_text("{}\n")

    def test_install_and_uninstall_preserve_personal_data(self):
        result = unified_installer.install_all(
            self.data,
            self.config,
            self.state,
            with_latin=True,
            with_themes=True,
            with_candidate_ui=True,
            with_icons=True,
            enable_services=False,
            skip_build=True,
        )
        self.assertFalse(result["dry_run"])

        # Fcitx natsc & latin confs rewrite Library= to user-local paths
        natsc_conf = (self.data / "fcitx5/addon/natsc.conf").read_text()
        self.assertIn(f"Library={self.data / 'natsc/runtime/lib/natsc'}", natsc_conf)
        self.assertTrue((self.data / "fcitx5/inputmethod/natsc.conf").is_file())
        self.assertTrue((self.data / "fcitx5/addon/natscquick.conf").is_file())
        self.assertIn(
            f"Library={self.data / 'natsc/latin/natsclatin'}",
            (self.data / "fcitx5/addon/natsclatin.conf").read_text(),
        )
        self.assertEqual((self.data / "natsc/latin/natsclatin.so").stat().st_mode & 0o777, 0o755)
        self.assertTrue((self.data / "fcitx5/natsc-latin/en.sqlite3").is_file())
        self.assertTrue((self.data / "fcitx5/themes/natsc-light/theme.conf").is_file())
        self.assertTrue((self.data / "icons/hicolor/scalable/apps/natsc.svg").is_file())
        self.assertTrue((self.config / "systemd/user/natsc-inference.service").is_file())
        self.assertTrue((self.config / "systemd/user/natsc-candidate-ui.service").is_file())
        self.assertTrue((result["backup"] / "manifest.json").is_file())

        # Create personal data and unrelated files that uninstall must NOT remove.
        personal_files = [
            self.config / "natsc/config1.db",
            self.config / "natsc/user_dictionary.db",
            self.config / "natsc/mixed_learning.tsv",
            self.state / "natsc/latin-selections.sqlite3",
            self.data / "fcitx5/addon/other.conf",
            self.data / "icons/hicolor/scalable/apps/other.svg",
        ]
        for path in personal_files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("keep")

        # Dry-run uninstall touches nothing
        dry = unified_installer.uninstall_all(
            self.data, self.config, self.state, disable_services=False, dry_run=True
        )
        self.assertTrue(dry["dry_run"])
        self.assertTrue((self.data / "fcitx5/addon/natsc.conf").is_file())

        # Real uninstall removes managed files & dirs, keeps personal data & backups
        unified_installer.uninstall_all(
            self.data, self.config, self.state, disable_services=False
        )
        self.assertFalse((self.data / "natsc").exists())
        self.assertFalse((self.data / "fcitx5/addon/natsc.conf").exists())
        self.assertFalse((self.data / "fcitx5/addon/natscquick.conf").exists())
        self.assertFalse((self.data / "fcitx5/addon/natsclatin.conf").exists())
        self.assertFalse((self.data / "fcitx5/natsc-latin").exists())
        self.assertFalse((self.data / "fcitx5/themes/natsc-light").exists())
        self.assertFalse((self.config / "systemd/user/natsc-inference.service").exists())
        self.assertFalse((self.config / "systemd/user/natsc-candidate-ui.service").exists())
        for path in personal_files:
            self.assertTrue(path.is_file(), f"Personal/unrelated file removed: {path}")
        self.assertTrue((result["backup"] / "manifest.json").is_file())

    def test_rejects_relative_or_newline_xdg_paths(self):
        for bad in (Path("relative"), self.root / "bad\nline"):
            with self.assertRaises(ValueError):
                unified_installer.install_all(
                    bad, self.config, self.state, skip_build=True, enable_services=False
                )
            with self.assertRaises(ValueError):
                unified_installer.uninstall_all(
                    bad, self.config, self.state, disable_services=False
                )

    def test_rejects_symlinks_on_install_and_uninstall(self):
        outside = self.root / "outside"
        outside.write_text("untouched")
        addon_conf = self.data / "fcitx5/addon/natsc.conf"
        addon_conf.parent.mkdir(parents=True, exist_ok=True)
        addon_conf.symlink_to(outside)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_candidate_ui=False,
                with_icons=False,
                enable_services=False,
                skip_build=True,
            )
        self.assertEqual(outside.read_text(), "untouched")
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            unified_installer.uninstall_all(
                self.data, self.config, self.state, disable_services=False
            )
        self.assertEqual(outside.read_text(), "untouched")

    def test_publish_files_rolls_back_on_failure(self):
        target1 = self.data / "fcitx5/addon/natsc.conf"
        target2 = self.data / "fcitx5/inputmethod/natsc.conf"
        target1.parent.mkdir(parents=True, exist_ok=True)
        target2.parent.mkdir(parents=True, exist_ok=True)
        target1.write_text("old1")
        target2.write_text("old2")
        files = {target1: (b"new1", 0o644), target2: (b"new2", 0o644)}

        real_replace = Path.replace

        def fail_second(path, dst):
            if dst == target2:
                raise OSError("disk full")
            return real_replace(path, dst)

        with patch.object(Path, "replace", fail_second):
            with self.assertRaisesRegex(OSError, "disk full"):
                unified_installer.publish_files(files, self.state)

        self.assertEqual(target1.read_text(), "old1")
        self.assertEqual(target2.read_text(), "old2")

    def test_uninstall_classicui_checks_ownership(self):
        self.addons.mkdir(parents=True)
        loader = self.addons / "libclassicui.so"
        classic = self.addons / "libnatsc-classicui.so"
        loader.write_bytes(b"loader")
        classic.write_bytes(b"classic")
        record = self.addons / ".natsc-classicui-installed.json"
        record.write_text(
            json.dumps(
                {
                    str(loader): hashlib.sha256(b"loader").hexdigest(),
                    str(classic): hashlib.sha256(b"classic").hexdigest(),
                }
            )
        )

        # Tampered binary must be preserved
        classic.write_bytes(b"modified")
        with self.assertRaisesRegex(RuntimeError, "unowned"):
            unified_installer.uninstall_all(
                self.data,
                self.config,
                self.state,
                disable_services=False,
                with_classicui=True,
                addon_home=self.addons,
            )
        self.assertTrue(loader.exists())

        # Matching hashes are cleanly removed
        classic.write_bytes(b"classic")
        unified_installer.uninstall_all(
            self.data,
            self.config,
            self.state,
            disable_services=False,
            with_classicui=True,
            addon_home=self.addons,
        )
        self.assertFalse(loader.exists())
        self.assertFalse(classic.exists())
        self.assertFalse(record.exists())

    def test_dry_run_install_does_not_invoke_make_or_write_files(self):
        with patch.object(unified_installer.subprocess, "run") as run_mock:
            result = unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_latin=True,
                dry_run=True,
            )
        self.assertTrue(result["dry_run"])
        run_mock.assert_not_called()
        self.assertFalse(self.data.exists())

    def test_cli_subcommand_and_flag_order(self):
        parser = unified_installer.build_parser()
        a1 = parser.parse_args(["--with-latin", "--skip-build"])
        a2 = parser.parse_args(["install", "--with-latin", "--skip-build"])
        a3 = parser.parse_args(["--with-latin", "install", "--skip-build"])
        for parsed in (a1, a2, a3):
            self.assertTrue(parsed.with_latin)
            self.assertTrue(parsed.skip_build)
            self.assertFalse(parsed.with_themes)
        u = parser.parse_args(["uninstall", "--with-classicui", "--dry-run"])
        self.assertEqual(u.command, "uninstall")
        self.assertTrue(u.with_classicui)
        self.assertTrue(u.dry_run)


if __name__ == "__main__":
    unittest.main()
