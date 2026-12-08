import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import install as unified_installer
import install_candidate_ui
import install_runtime
import prebuilt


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
        patch.object(unified_installer.download_model, "SHA256", hashlib.sha256(b"model").hexdigest()).start()
        patch.object(prebuilt, "detect_release_target", return_value=None).start()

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
            interactive=False,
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

        flags = parser.parse_args(
            ["-y", "--no-install-deps", "--no-fcitx-setup", "--refresh-build", "--from-source"]
        )
        self.assertTrue(flags.auto_yes)
        self.assertTrue(flags.no_install_deps)
        self.assertTrue(flags.no_fcitx_setup)
        self.assertTrue(flags.refresh_build)
        self.assertTrue(flags.from_source)

        pre_sub = parser.parse_args(["install", "--prebuilt", "--release-version", "v0.1.0"])
        self.assertTrue(pre_sub.prebuilt)
        self.assertEqual(pre_sub.release_version, "v0.1.0")

    def test_rejects_root_execution(self):
        with patch.object(unified_installer.os, "geteuid", return_value=0):
            with self.assertRaisesRegex(RuntimeError, "sudo"):
                unified_installer.install_all(
                    self.data, self.config, self.state, skip_build=True, enable_services=False
                )
            self.assertEqual(unified_installer.main(["--dry-run"]), 1)

    def test_auto_installs_missing_deps_when_confirmed_and_passes_bazelisk_and_refresh(self):
        missing_report = {
            "ok": False,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [{"name": "cmake"}],
            "missing_optional": [],
            "missing_groups": ["core"],
            "install_command": ["sudo", "apt", "install", "cmake"],
            "hints": {"debian": ["sudo apt install cmake"]},
        }
        ok_report = {
            "ok": True,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [],
            "missing_optional": [],
            "missing_groups": [],
            "install_command": None,
            "hints": {},
        }
        run_calls = []

        def fake_run(cmd, **kwargs):
            run_calls.append((cmd, kwargs.get("env")))
            return unified_installer.subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(
                unified_installer.doctor,
                "check_all",
                side_effect=[missing_report, missing_report, ok_report],
            ),
            patch.object(unified_installer.doctor, "format_report", return_value="missing cmake"),
            patch.object(unified_installer, "_system_has_pyside6", return_value=True),
            patch.object(unified_installer.ensure_bazelisk, "ensure_bazelisk", return_value="/tmp/bazelisk"),
            patch.object(unified_installer.prepare, "is_stale", return_value=True),
            patch("builtins.input", side_effect=["y", "y"]),
            patch.object(unified_installer.subprocess, "run", side_effect=fake_run),
        ):
            unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_candidate_ui=False,
                with_icons=False,
                enable_services=False,
                fcitx_setup=False,
                interactive=True,
            )

        self.assertEqual(run_calls[0][0], ["sudo", "apt", "update"])
        self.assertEqual(run_calls[1][0], ["sudo", "apt", "install", "cmake"])
        self.assertEqual(run_calls[2][0], ["make", "build", "runtime", "model"])
        self.assertEqual(run_calls[2][1]["BAZELISK"], "/tmp/bazelisk")
        self.assertEqual(run_calls[2][1]["NATSC_REFRESH_BUILD"], "1")

    def test_debian_apt_update_refreshes_doctor_report_before_install(self):
        stale_report = {
            "ok": False,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [{"name": "libQt6Widgets.so.6"}],
            "missing_optional": [],
            "missing_groups": ["core"],
            "install_command": ["sudo", "apt", "install", "-y", "libqt6widgets6"],
            "hints": {"debian": ["sudo apt install -y libqt6widgets6"]},
        }
        refreshed_report = {
            **stale_report,
            "install_command": ["sudo", "apt", "install", "-y", "libqt6widgets6t64"],
            "hints": {"debian": ["sudo apt install -y libqt6widgets6t64"]},
        }
        ok_report = {
            "ok": True,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [],
            "missing_optional": [],
            "missing_groups": [],
            "install_command": None,
            "hints": {},
        }
        run_cmds = []

        def fake_run(cmd, **kwargs):
            run_cmds.append(cmd)
            return unified_installer.subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(
                unified_installer.doctor,
                "check_all",
                side_effect=[stale_report, refreshed_report, ok_report],
            ) as check_mock,
            patch.object(unified_installer.doctor, "format_report", return_value="missing qt6"),
            patch.object(unified_installer, "_system_has_pyside6", return_value=True),
            patch.object(unified_installer.subprocess, "run", side_effect=fake_run),
        ):
            unified_installer._ensure_dependencies_and_gui_python(
                self.data,
                with_candidate_ui=False,
                with_latin=False,
                runtime_only=True,
                auto_install_deps=True,
                auto_yes=True,
                effective_interactive=False,
            )

        self.assertEqual(check_mock.call_count, 3)
        self.assertEqual(run_cmds[0], ["sudo", "apt", "update"])
        self.assertEqual(run_cmds[1], ["sudo", "apt", "install", "-y", "libqt6widgets6t64"])

    def test_declining_missing_deps_raises(self):
        missing_report = {
            "ok": False,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [{"name": "cmake"}],
            "missing_optional": [],
            "missing_groups": ["core"],
            "install_command": ["sudo", "apt", "install", "cmake"],
            "hints": {"debian": ["sudo apt install cmake"]},
        }
        with (
            patch.object(unified_installer.doctor, "check_all", return_value=missing_report),
            patch.object(unified_installer.doctor, "format_report", return_value="missing cmake"),
            patch("builtins.input", return_value="n"),
            patch.object(unified_installer.subprocess, "run") as run_mock,
        ):
            with self.assertRaisesRegex(RuntimeError, r"Missing required dependencies.*sudo apt install cmake.*--yes"):
                unified_installer.install_all(
                    self.data,
                    self.config,
                    self.state,
                    enable_services=False,
                    fcitx_setup=False,
                    interactive=True,
                )
        run_mock.assert_not_called()

    def test_auto_yes_adds_noninteractive_distro_flags_without_prompt(self):
        with (
            patch.object(unified_installer.subprocess, "run") as run_mock,
            patch("builtins.input", side_effect=AssertionError("input() should not be called")),
        ):
            unified_installer._install_distro_packages(
                "debian", ["sudo", "apt", "install", "cmake"], auto_yes=True
            )
            self.assertEqual(run_mock.call_args_list[0].args[0], ["sudo", "apt", "update"])
            self.assertEqual(run_mock.call_args_list[1].args[0], ["sudo", "apt", "install", "-y", "cmake"])
            self.assertEqual(run_mock.call_args_list[1].kwargs["env"]["DEBIAN_FRONTEND"], "noninteractive")

            run_mock.reset_mock()
            unified_installer._install_distro_packages(
                "arch", ["sudo", "pacman", "-S", "--needed", "cmake"], auto_yes=True
            )
            self.assertEqual(
                run_mock.call_args_list[0].args[0],
                ["sudo", "pacman", "-S", "--needed", "--noconfirm", "cmake"],
            )

            run_mock.reset_mock()
            unified_installer._install_distro_packages(
                "fedora", ["sudo", "dnf", "install", "cmake"], auto_yes=True
            )
            self.assertEqual(
                run_mock.call_args_list[0].args[0],
                ["sudo", "dnf", "install", "-y", "cmake"],
            )

            run_mock.reset_mock()
            unified_installer._install_distro_packages(
                "opensuse", ["sudo", "zypper", "install", "cmake"], auto_yes=True
            )
            self.assertEqual(
                run_mock.call_args_list[0].args[0],
                ["sudo", "zypper", "--non-interactive", "install", "cmake"],
            )

    def test_ensures_pyside6_venv_wires_launchers_and_cleans_up_on_uninstall(self):
        ok_report = {
            "ok": True,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [],
            "missing_optional": [],
            "missing_groups": [],
            "needs_pyside6_venv": True,
            "install_command": None,
            "hints": {},
        }
        venv_dir = self.data / "natsc/venv"
        venv_python = venv_dir / "bin/python3"
        venv_ready = False
        run_cmds = []

        def fake_run(cmd, **kwargs):
            nonlocal venv_ready
            run_cmds.append(cmd)
            if "-m" in cmd and "venv" in cmd:
                venv_python.parent.mkdir(parents=True, exist_ok=True)
                venv_python.symlink_to(sys.executable)
            elif "-m" in cmd and "pip" in cmd and unified_installer.PYSIDE6_SPEC in cmd:
                venv_ready = True
            return unified_installer.subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(unified_installer.doctor, "check_all", return_value=ok_report),
            patch.object(unified_installer, "_system_has_pyside6", return_value=False),
            patch.object(unified_installer.doctor, "_venv_python_module_exists", side_effect=lambda _p, _m: venv_ready),
            patch.object(unified_installer.ensure_bazelisk, "ensure_bazelisk", return_value="/tmp/bazelisk"),
            patch.object(unified_installer.prepare, "is_stale", return_value=False),
            patch.object(unified_installer.subprocess, "run", side_effect=fake_run),
        ):
            unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_candidate_ui=True,
                with_icons=False,
                enable_services=False,
                fcitx_setup=False,
                interactive=False,
            )
            # Re-running when venv/bin/python3 is a symlink must reuse it without failing.
            self.assertEqual(unified_installer._ensure_pyside6_venv(self.data), str(venv_python))

        self.assertTrue(any("--system-site-packages" in c for c in run_cmds))
        self.assertTrue(any(unified_installer.PYSIDE6_SPEC in c for c in run_cmds))
        self.assertIn(str(venv_python), (self.config / "systemd/user/natsc-candidate-ui.service").read_text())
        self.assertIn(str(venv_python), (self.data / "applications/natsc-candidate-ui.desktop").read_text())
        self.assertIn(str(venv_python), (self.data / "applications/natsc-dictionary.desktop").read_text())
        self.assertIn(sys.executable, (self.config / "systemd/user/natsc-inference.service").read_text())

        backup_unit = self.config / "systemd/user/natsc-inference.service.bak"
        backup_unit.write_text("legacy backup\n")
        unified_installer.uninstall_all(
            self.data, self.config, self.state, disable_services=False
        )
        self.assertFalse(venv_dir.exists())
        self.assertFalse(backup_unit.exists())

    def test_no_install_deps_gates_pyside6_venv_and_optional_skip(self):
        ok_report = {
            "ok": True,
            "distro": "debian",
            "groups": {"core": []},
            "missing_required": [],
            "missing_optional": [],
            "missing_groups": [],
            "needs_pyside6_venv": False,
            "install_command": None,
            "hints": {},
        }
        with (
            patch.object(unified_installer.doctor, "check_all", return_value=ok_report),
            patch.object(unified_installer, "_system_has_pyside6", return_value=False),
            patch.object(unified_installer.doctor, "_python_module_exists", return_value=True),
            patch.object(unified_installer.subprocess, "run") as run_mock,
        ):
            # When candidate_ui is disabled and needs_pyside6_venv is False, do not create venv.
            py = unified_installer._ensure_dependencies_and_gui_python(
                self.data,
                with_candidate_ui=False,
                with_latin=False,
                runtime_only=True,
                auto_install_deps=True,
                auto_yes=False,
                effective_interactive=False,
            )
            self.assertEqual(py, unified_installer._default_python_executable())
            run_mock.assert_not_called()

            # When candidate_ui requires PySide6 and auto_install_deps=False, raise instead of pip install.
            with self.assertRaisesRegex(RuntimeError, "--no-install-deps"):
                unified_installer._ensure_dependencies_and_gui_python(
                    self.data,
                    with_candidate_ui=True,
                    with_latin=False,
                    runtime_only=True,
                    auto_install_deps=False,
                    auto_yes=False,
                    effective_interactive=False,
                )
            run_mock.assert_not_called()

    def test_missing_candidate_ui_artifact_fails_before_mutating_data_home(self):
        (self.source / "build/candidate-ui/libnatscquick.so").unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing candidate-ui artifact"):
            unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_candidate_ui=True,
                with_icons=False,
                enable_services=False,
                skip_build=True,
                fcitx_setup=False,
                interactive=False,
            )
        self.assertFalse(self.data.exists())

    def test_offer_fcitx_setup_restarts_and_opens_settings_when_confirmed(self):
        def which_fcitx(name):
            if name in ("fcitx5", "fcitx5-configtool"):
                return f"/usr/bin/{name}"
            return None

        with (
            patch.dict("os.environ", {"WAYLAND_DISPLAY": "wayland-0"}, clear=False),
            patch.object(unified_installer.shutil, "which", side_effect=which_fcitx),
            patch.object(unified_installer.time, "sleep"),
            patch("builtins.input", return_value="y"),
            patch.object(unified_installer.subprocess, "run") as run_mock,
            patch.object(unified_installer.subprocess, "Popen") as popen_mock,
        ):
            handled = unified_installer._offer_fcitx_setup(with_latin=True, interactive=True)
        self.assertTrue(handled)
        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args.args[0], ["fcitx5", "-r", "-d"])
        popen_mock.assert_called_once()
        self.assertEqual(popen_mock.call_args.args[0], ["fcitx5-configtool"])

        with (
            patch.dict("os.environ", {"WAYLAND_DISPLAY": "wayland-0"}, clear=False),
            patch.object(unified_installer.shutil, "which", side_effect=which_fcitx),
            patch("builtins.input", return_value="n"),
            patch.object(unified_installer.subprocess, "run") as run_mock,
            patch.object(unified_installer.subprocess, "Popen") as popen_mock,
        ):
            handled_no = unified_installer._offer_fcitx_setup(with_latin=False, interactive=True)
        self.assertFalse(handled_no)
        run_mock.assert_not_called()
        popen_mock.assert_not_called()

    def test_prebuilt_file_install_and_auto_fallback_to_source(self):
        # Package a real bundle from fixture source tree (after writing minimal support files).
        for rel in (
            "install.sh",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "upstream.json",
            "scripts/install.py",
            "scripts/install_runtime.py",
            "scripts/install_candidate_ui.py",
            "scripts/doctor.py",
            "scripts/prepare.py",
            "scripts/ensure_bazelisk.py",
            "scripts/prebuilt.py",
        ):
            p = self.source / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# stub\n")
            p.chmod(0o755)
        bundle_file = self.root / "natsc-arch-x86_64.tar.gz"
        prebuilt.package_bundle(self.source, bundle_file, target="arch-x86_64", version="v0.1.0")

        ok_runtime_report = {
            "ok": True,
            "distro": "arch",
            "runtime_only": True,
            "groups": {"core": []},
            "missing_required": [],
            "missing_optional": [],
            "missing_groups": [],
            "install_command": None,
            "hints": {},
        }
        model_stage = self.root / "downloaded.gguf"
        model_stage.write_bytes(b"model")

        with (
            patch.object(unified_installer.doctor, "check_all", return_value=ok_runtime_report) as check_mock,
            patch.object(unified_installer, "_system_has_pyside6", return_value=True),
            patch.object(unified_installer.download_model, "download", return_value=model_stage),
            patch.object(unified_installer.subprocess, "run") as run_mock,
        ):
            res = unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                with_latin=True,
                with_themes=True,
                with_icons=False,
                enable_services=False,
                fcitx_setup=False,
                interactive=False,
                prebuilt_file=bundle_file,
            )
        self.assertEqual(res["mode"], "prebuilt")
        check_mock.assert_called_once_with(
            require_candidate_ui=True, require_latin=True, runtime_only=True, non_interactive=False
        )
        run_mock.assert_not_called()
        self.assertTrue((self.data / "natsc/runtime/lib/natsc.so").is_file())
        self.assertTrue((self.data / "natsc/latin/natsclatin.so").is_file())

        # Re-run in auto mode when download fails -> cleanly falls back to source build.
        ok_build_report = {**ok_runtime_report, "runtime_only": False}
        with (
            patch.object(prebuilt, "detect_release_target", return_value="arch-x86_64"),
            patch.object(prebuilt, "download_release_bundle", side_effect=RuntimeError("HTTP 404")),
            patch.object(unified_installer.doctor, "check_all", return_value=ok_build_report) as check_mock2,
            patch.object(unified_installer, "_system_has_pyside6", return_value=True),
            patch.object(unified_installer.ensure_bazelisk, "ensure_bazelisk", return_value="/tmp/bazelisk"),
            patch.object(unified_installer.prepare, "is_stale", return_value=False),
            patch.object(unified_installer.subprocess, "run") as run_mock2,
        ):
            res2 = unified_installer.install_all(
                self.data,
                self.config,
                self.state,
                enable_services=False,
                with_icons=False,
                fcitx_setup=False,
                interactive=False,
            )
        self.assertEqual(res2["mode"], "from-source")
        check_mock2.assert_called_once_with(
            require_candidate_ui=True, require_latin=False, runtime_only=False, non_interactive=False
        )
        self.assertEqual(run_mock2.call_args.args[0], ["make", "build", "runtime", "model", "candidate-ui"])

    def test_systemd_dir_and_update_preserve_options_across_symlinks(self):
        dotfiles_systemd = self.root / "dotfiles/config/systemd/user"
        config_systemd = self.config / "systemd/user"
        config_systemd.mkdir(parents=True, exist_ok=True)
        (config_systemd / "natsc-inference.service").symlink_to(dotfiles_systemd / "natsc-inference.service")
        (config_systemd / "natsc-candidate-ui.service").symlink_to(dotfiles_systemd / "natsc-candidate-ui.service")

        res = unified_installer.install_all(
            self.data,
            self.config,
            self.state,
            with_latin=True,
            with_themes=False,
            with_icons=False,
            enable_services=False,
            skip_build=True,
            fcitx_setup=False,
            interactive=False,
            systemd_dir=dotfiles_systemd,
        )
        self.assertEqual(res["systemd_dir"], dotfiles_systemd)
        self.assertTrue((dotfiles_systemd / "natsc-inference.service").is_file())
        self.assertTrue((dotfiles_systemd / "natsc-candidate-ui.service").is_file())
        self.assertTrue((config_systemd / "natsc-inference.service").is_symlink())

        state_file = self.data / unified_installer.INSTALL_STATE_NAME
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["systemd_dir"], str(dotfiles_systemd))
        self.assertTrue(saved["with_latin"])
        self.assertFalse(saved["with_themes"])
        self.assertFalse(saved["with_icons"])

        # Remove theme/latin marker artifacts isn't needed; update without flags keeps saved choices
        # and adding --with-themes updates the recorded options.
        env_patch = {
            "XDG_DATA_HOME": str(self.data),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_STATE_HOME": str(self.state),
        }
        with patch.dict(os.environ, env_patch):
            rc = unified_installer.main(
                ["update", "--skip-build", "--no-services", "--no-fcitx-setup", "--with-themes"]
            )
            self.assertEqual(rc, 0)
            updated = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(updated["systemd_dir"], str(dotfiles_systemd))
            self.assertTrue(updated["with_latin"])
            self.assertTrue(updated["with_themes"])
            self.assertFalse(updated["with_icons"])
            self.assertTrue((self.data / "fcitx5/themes/natsc-dark/theme.conf").is_file())

            rc_un = unified_installer.main(["uninstall", "--no-services"])
            self.assertEqual(rc_un, 0)
        self.assertFalse((dotfiles_systemd / "natsc-inference.service").exists())
        self.assertFalse((dotfiles_systemd / "natsc-candidate-ui.service").exists())
        self.assertFalse(state_file.exists())

    def test_update_infers_installed_options_when_state_file_missing(self):
        unified_installer.install_all(
            self.data,
            self.config,
            self.state,
            with_latin=True,
            with_themes=True,
            with_icons=False,
            enable_services=False,
            skip_build=True,
            fcitx_setup=False,
            interactive=False,
        )
        state_file = self.data / unified_installer.INSTALL_STATE_NAME
        state_file.unlink()
        env_patch = {
            "XDG_DATA_HOME": str(self.data),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_STATE_HOME": str(self.state),
        }
        with patch.dict(os.environ, env_patch):
            rc = unified_installer.main(["update", "--skip-build", "--no-services", "--no-fcitx-setup"])
            self.assertEqual(rc, 0)
        inferred_saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertTrue(inferred_saved["with_latin"])
        self.assertTrue(inferred_saved["with_themes"])
        self.assertFalse(inferred_saved["with_icons"])


class InstallShStandaloneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.standalone = self.root / "standalone/install.sh"
        self.standalone.parent.mkdir(parents=True)
        repo_install_sh = Path(__file__).resolve().parents[1] / "install.sh"
        self.standalone.write_bytes(repo_install_sh.read_bytes())
        self.standalone.chmod(0o755)

    def _run_sh(self, args, env=None):
        merged_env = {**os.environ, **(env or {})}
        return subprocess.run(
            ["sh", str(self.standalone), *args],
            capture_output=True,
            text=True,
            env=merged_env,
            timeout=15,
        )

    def test_standalone_flags_short_circuit_without_downloading(self):
        help_res = self._run_sh(["--help"])
        self.assertEqual(help_res.returncode, 0, help_res.stderr)
        self.assertIn("Usage: install.sh", help_res.stdout)
        self.assertIn("update", help_res.stdout)
        self.assertIn("--systemd-dir", help_res.stdout)

        dir_arg_res = self._run_sh(["--systemd-dir", "uninstall", "--help"])
        self.assertEqual(dir_arg_res.returncode, 0, dir_arg_res.stderr)
        self.assertIn("Usage: install.sh", dir_arg_res.stdout)

        src_res = self._run_sh(["--from-source", "--release-repo=example/natsc"])
        self.assertNotEqual(src_res.returncode, 0)
        self.assertIn("git clone https://github.com/example/natsc.git", src_res.stderr)

        uninst_res = self._run_sh(["uninstall", "--release-repo", "example/natsc"])
        self.assertNotEqual(uninst_res.returncode, 0)
        self.assertIn("git clone --depth=1 https://github.com/example/natsc.git", uninst_res.stderr)

    def test_standalone_fetches_verifies_and_executes_bundle_over_http(self):
        target = prebuilt.detect_release_target()
        if not target:
            self.skipTest("Host distro/arch has no release target mapping")

        filename = f"natsc-{target}.tar.gz"
        marker = self.root / "invoked-args.json"
        bundle_bytes_io = io.BytesIO()
        with tarfile.open(fileobj=bundle_bytes_io, mode="w:gz") as tf:
            script_body = (
                "import json, sys\nfrom pathlib import Path\n"
                f"Path({str(marker)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n"
            ).encode("utf-8")
            info = tarfile.TarInfo("scripts/install.py")
            info.size = len(script_body)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(script_body))
        bundle_bytes = bundle_bytes_io.getvalue()
        digest = hashlib.sha256(bundle_bytes).hexdigest()

        bad_fifo_io = io.BytesIO()
        with tarfile.open(fileobj=bad_fifo_io, mode="w:gz") as tf:
            fifo = tarfile.TarInfo("evil-fifo")
            fifo.type = tarfile.FIFOTYPE
            tf.addfile(fifo)
        bad_fifo_bytes = bad_fifo_io.getvalue()
        bad_fifo_digest = hashlib.sha256(bad_fifo_bytes).hexdigest()

        bad_special_io = io.BytesIO()
        with tarfile.open(fileobj=bad_special_io, mode="w:gz") as tf:
            special = tarfile.TarInfo("weird-vol")
            special.type = b"V"
            tf.addfile(special)
        bad_special_bytes = bad_special_io.getvalue()
        bad_special_digest = hashlib.sha256(bad_special_bytes).hexdigest()

        routes = {
            f"/releases/download/v1.2.3/SHA256SUMS.txt": f"{digest}  {filename}\n".encode("utf-8"),
            f"/releases/download/v1.2.3/{filename}": bundle_bytes,
            f"/releases/download/v-badhex/SHA256SUMS.txt": f"{'g' * 64}  {filename}\n".encode("utf-8"),
            f"/releases/download/v-fifo/SHA256SUMS.txt": f"{bad_fifo_digest}  {filename}\n".encode("utf-8"),
            f"/releases/download/v-fifo/{filename}": bad_fifo_bytes,
            f"/releases/download/v-special/SHA256SUMS.txt": f"{bad_special_digest}  {filename}\n".encode("utf-8"),
            f"/releases/download/v-special/{filename}": bad_special_bytes,
        }
        requested = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requested.append(self.path)
                payload = routes.get(self.path)
                if payload is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, _fmt, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        base_url = f"http://127.0.0.1:{port}/releases"
        ok_res = self._run_sh(
            ["--release-version", "v1.2.3", "--dry-run"],
            env={"NATSC_RELEASE_BASE_URL": base_url},
        )
        self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
        self.assertEqual(
            json.loads(marker.read_text(encoding="utf-8")),
            ["--release-version", "v1.2.3", "--dry-run"],
        )
        self.assertIn("/releases/download/v1.2.3/SHA256SUMS.txt", requested)
        self.assertIn(f"/releases/download/v1.2.3/{filename}", requested)

        bad_hex_res = self._run_sh(
            ["--release-version=v-badhex"],
            env={"NATSC_RELEASE_BASE_URL": base_url},
        )
        self.assertNotEqual(bad_hex_res.returncode, 0)
        self.assertIn("SHA256SUMS.txt", bad_hex_res.stderr)

        fifo_res = self._run_sh(
            ["--release-version=v-fifo"],
            env={"NATSC_RELEASE_BASE_URL": base_url},
        )
        self.assertNotEqual(fifo_res.returncode, 0)
        self.assertIn("Unsafe tar member", fifo_res.stderr)

        special_res = self._run_sh(
            ["--release-version=v-special"],
            env={"NATSC_RELEASE_BASE_URL": base_url},
        )
        self.assertNotEqual(special_res.returncode, 0)
        self.assertIn("Unsupported tar member", special_res.stderr)


if __name__ == "__main__":
    unittest.main()
