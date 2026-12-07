import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import doctor


class DoctorTests(unittest.TestCase):
    def test_detect_distro_variants(self):
        self.assertEqual(doctor.detect_distro('ID=cachyos\nID_LIKE=arch\n'), "arch")
        self.assertEqual(doctor.detect_distro('ID=arch\n'), "arch")
        self.assertEqual(doctor.detect_distro('ID=ubuntu\nID_LIKE=debian\n'), "debian")
        self.assertEqual(doctor.detect_distro('ID=kubuntu\n'), "debian")
        self.assertEqual(doctor.detect_distro('ID=fedora\n'), "fedora")
        self.assertEqual(doctor.detect_distro('ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"\n'), "opensuse")
        self.assertEqual(doctor.detect_distro('ID=opensuse-leap\nID_LIKE="suse opensuse"\n'), "opensuse")
        self.assertEqual(doctor.detect_distro('ID=alpine\n'), "unknown")

    def test_check_all_passes_when_all_dependencies_present(self):
        with (
            patch.object(doctor, "detect_distro", return_value="arch"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_python_module_exists", return_value=True),
        ):
            report = doctor.check_all(require_candidate_ui=True, require_latin=True)
        self.assertTrue(report["ok"])
        self.assertEqual(report["missing_required"], [])
        self.assertEqual(report["missing_optional"], [])
        self.assertEqual(report["hints"], {})
        self.assertIsNone(report["install_command"])

    def test_bazelisk_missing_uses_auto_download_on_supported_arch(self):
        def which(name):
            return None if "bazelisk" in name else f"/usr/bin/{name}"

        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=which),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_python_module_exists", return_value=True),
            patch.object(doctor, "_apt_has_package", return_value=True),
            patch.object(doctor.ensure_bazelisk, "arch_spec", return_value={"asset": "bazelisk-linux-amd64"}),
        ):
            report = doctor.check_all()
        self.assertTrue(report["ok"])
        bazel_item = next(item for item in report["groups"]["core"] if item["name"] == "bazelisk")
        self.assertTrue(bazel_item["ok"])
        self.assertIn("auto-download", bazel_item["detail"])

    def test_lrelease_detected_in_usr_lib_qt6_bin(self):
        def which(name):
            if name in ("lrelease6", "lrelease-qt6", "lrelease"):
                return None
            if name == "/usr/lib/qt6/bin/lrelease":
                return name
            return f"/usr/bin/{name}"

        pkg_miss = doctor.subprocess.CompletedProcess(
            args=["pkg-config"], returncode=1, stdout="", stderr=""
        )
        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=which),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_python_module_exists", return_value=True),
            patch.object(doctor.prepare.subprocess, "run", return_value=pkg_miss),
        ):
            report = doctor.check_all()
        self.assertTrue(report["ok"])
        lrelease_item = next(item for item in report["groups"]["core"] if item["name"] == "lrelease")
        self.assertEqual(lrelease_item["detail"], "/usr/lib/qt6/bin/lrelease")

    def test_missing_core_dependency_fails_and_suggests_single_merged_command(self):
        def which(name):
            return None if name == "cmake" else f"/usr/bin/{name}"

        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=which),
            patch.object(doctor, "_pkg_config_exists", return_value=False),
            patch.object(doctor, "_python_module_exists", return_value=False),
            patch.object(doctor, "_apt_has_package", return_value=True),
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = doctor.main(["--latin"])
            report = doctor.check_all(require_candidate_ui=True, require_latin=True)
        self.assertEqual(code, 1)
        output = stdout.getvalue()
        self.assertIn("cmake", output)
        self.assertIn("sudo apt install", output)
        self.assertEqual(len(report["hints"]["debian"]), 1)
        merged = report["hints"]["debian"][0]
        self.assertIn("libwayland-bin", merged)
        self.assertIn("fcitx5-modules-dev", merged)
        self.assertIn("python3-pyside6.qtwidgets", merged)
        self.assertIn("python3-pyside6.qtdbus", merged)
        self.assertNotIn("wayland-scanner", merged)
        self.assertEqual(merged.count("python3-pyside6.qtwidgets"), 1)
        self.assertEqual(report["install_command"][:3], ["sudo", "apt", "install"])

    def test_debian_without_apt_pyside6_uses_python3_venv_fallback(self):
        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_apt_has_package", return_value=False),
            patch.object(doctor, "_python_module_exists", side_effect=lambda mod: mod == "gi"),
            patch.object(doctor, "_venv_python_module_exists", return_value=False),
        ):
            report = doctor.check_all(require_candidate_ui=True, require_latin=False)
        self.assertFalse(report["ok"])
        self.assertTrue(report["needs_pyside6_venv"])
        self.assertEqual([item["name"] for item in report["missing_required"]], ["python3-venv"])
        merged = report["hints"]["debian"][0]
        self.assertIn("python3-venv", merged)
        self.assertNotIn("python3-pyside6.", merged)

    def test_opensuse_generates_single_zypper_command(self):
        with (
            patch.object(doctor, "detect_distro", return_value="opensuse"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: None if name == "cmake" else f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", return_value=False),
            patch.object(doctor, "_python_module_exists", return_value=False),
        ):
            report = doctor.check_all(require_candidate_ui=True, require_latin=True)
        self.assertFalse(report["ok"])
        self.assertEqual(report["install_command"][:3], ["sudo", "zypper", "install"])
        merged = report["hints"]["opensuse"][0]
        for pkg in ("fcitx5-devel", "qt6-tools-linguist", "wayland-devel", "gtk3-tools", "hunspell-devel"):
            self.assertIn(pkg, merged)
        self.assertEqual(merged.count("python3-pyside6"), 1)

    def test_arch_packages_use_libutf8proc(self):
        self.assertIn("libutf8proc", doctor.DISTRO_PACKAGES["arch"]["core"])
        self.assertNotIn("utf8proc", doctor.DISTRO_PACKAGES["arch"]["core"])

    def test_optional_hunspell_and_candidate_ui_flags(self):
        def pkg_exists(name):
            return name not in ("hunspell", "wayland-client")

        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", side_effect=pkg_exists),
            patch.object(doctor, "_python_module_exists", return_value=True),
            patch.object(doctor, "_apt_has_package", return_value=True),
        ):
            # wayland-client is required by default.
            self.assertFalse(doctor.check_all()["ok"])
            # With --no-candidate-ui, missing wayland-client and optional hunspell still pass.
            self.assertTrue(doctor.check_all(require_candidate_ui=False, require_latin=False)["ok"])
            # With --latin, missing hunspell fails.
            report_latin = doctor.check_all(require_candidate_ui=False, require_latin=True)
            self.assertFalse(report_latin["ok"])
            self.assertEqual([item["name"] for item in report_latin["missing_required"]], ["hunspell"])
            self.assertIn("debian", report_latin["hints"])

    def test_json_output(self):
        with (
            patch.object(doctor, "detect_distro", return_value="fedora"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_python_module_exists", return_value=True),
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = doctor.main(["--latin", "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(stdout.getvalue())
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["distro"], "fedora")
        self.assertIn("core", parsed["groups"])

    def test_runtime_only_mode_avoids_compilers_and_dev_headers(self):
        fake_libs = {
            "libFcitx5Core.so.7",
            "libFcitx5Config.so.6",
            "libFcitx5Utils.so.2",
            "libutf8proc.so.3",
            "libsqlite3.so.0",
            "libQt6Core.so.6",
            "libQt6Gui.so.6",
            "libQt6Widgets.so.6",
            "libQt6DBus.so.6",
            "libgomp.so.1",
            "libwayland-client.so.0",
            "libhunspell-1.7.so.0",
        }
        with (
            patch.object(doctor, "detect_distro", return_value="fedora"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name in ("fcitx5", "systemctl", "gtk-launch") else None),
            patch.object(doctor, "_list_shared_libraries", return_value=fake_libs),
            patch.object(doctor, "_python_module_exists", return_value=True),
        ):
            report = doctor.check_all(require_candidate_ui=True, require_latin=True, runtime_only=True)
        self.assertTrue(report["ok"])
        self.assertTrue(report["runtime_only"])

        with (
            patch.object(doctor, "detect_distro", return_value="arch"),
            patch.object(doctor.shutil, "which", return_value=None),
            patch.object(doctor, "_list_shared_libraries", return_value=set()),
            patch.object(doctor, "_python_module_exists", return_value=False),
        ):
            missing = doctor.check_all(require_candidate_ui=True, require_latin=True, runtime_only=True)
        self.assertFalse(missing["ok"])
        cmd = " ".join(missing["install_command"])
        self.assertIn("libutf8proc", cmd)
        self.assertNotIn("base-devel", cmd)
        self.assertNotIn("cmake", cmd)

        # Debian 13 (trixie) uses libqt6widgets6 / libqt6dbus6; Ubuntu 24.04 uses *t64.
        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", return_value=None),
            patch.object(doctor, "_list_shared_libraries", return_value=set()),
            patch.object(doctor, "_python_module_exists", return_value=False),
            patch.object(doctor, "_apt_has_package", side_effect=lambda p: p in ("libqt6widgets6", "python3-pyside6.qtquick")),
        ):
            deb_rep = doctor.check_all(require_candidate_ui=True, runtime_only=True)
        deb_cmd = " ".join(deb_rep["install_command"])
        self.assertIn("libqt6widgets6", deb_cmd)
        self.assertNotIn("libqt6widgets6t64", deb_cmd)

        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", return_value=None),
            patch.object(doctor, "_list_shared_libraries", return_value=set()),
            patch.object(doctor, "_python_module_exists", return_value=False),
            patch.object(doctor, "_apt_has_package", side_effect=lambda p: p == "libqt6widgets6t64"),
        ):
            ubu_rep = doctor.check_all(require_candidate_ui=True, runtime_only=True)
        ubu_cmd = " ".join(ubu_rep["install_command"])
        self.assertIn("libqt6widgets6t64", ubu_cmd)
        self.assertIn("python3-venv", ubu_cmd)

    def test_debian_candidate_ui_includes_qtdbus(self):
        self.assertIn("python3-pyside6.qtdbus", doctor.DISTRO_PACKAGES["debian"]["candidate_ui"])
        self.assertIn("python3-pyside6.qtdbus", doctor.DISTRO_RUNTIME_PACKAGES["debian"]["candidate_ui"])

    def test_non_interactive_build_install_command_and_cli_flag(self):
        self.assertEqual(
            doctor.build_install_command("debian", ["latin"], non_interactive=True),
            ["sudo", "apt", "install", "-y", "libhunspell-dev"],
        )
        self.assertEqual(
            doctor.build_install_command("arch", ["latin"], non_interactive=True),
            ["sudo", "pacman", "-S", "--needed", "--noconfirm", "hunspell"],
        )
        self.assertEqual(
            doctor.build_install_command("fedora", ["latin"], non_interactive=True),
            ["sudo", "dnf", "install", "-y", "hunspell-devel"],
        )
        self.assertEqual(
            doctor.build_install_command("opensuse", ["latin"], non_interactive=True),
            ["sudo", "zypper", "--non-interactive", "install", "hunspell-devel"],
        )

        with (
            patch.object(doctor, "detect_distro", return_value="opensuse"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", side_effect=lambda name: name != "hunspell"),
            patch.object(doctor, "_python_module_exists", return_value=True),
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = doctor.main(["--latin", "--non-interactive", "--json"])
        self.assertEqual(code, 1)
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(
            parsed["install_command"],
            ["sudo", "zypper", "--non-interactive", "install", "hunspell-devel"],
        )
        self.assertEqual(
            parsed["hints"]["opensuse"],
            ["sudo zypper --non-interactive install hunspell-devel"],
        )


if __name__ == "__main__":
    unittest.main()
