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
        self.assertEqual(doctor.detect_distro('ID=fedora\n'), "fedora")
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

    def test_missing_core_dependency_fails_and_suggests_distro_hint(self):
        def which(name):
            return None if name == "bazelisk" else f"/usr/bin/{name}"

        with (
            patch.object(doctor, "detect_distro", return_value="arch"),
            patch.object(doctor.shutil, "which", side_effect=which),
            patch.object(doctor, "_pkg_config_exists", return_value=True),
            patch.object(doctor, "_python_module_exists", return_value=True),
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = doctor.main([])
        self.assertEqual(code, 1)
        output = stdout.getvalue()
        self.assertIn("bazelisk", output)
        self.assertIn("pacman -S --needed", output)

    def test_optional_hunspell_and_candidate_ui_flags(self):
        def pkg_exists(name):
            return name not in ("hunspell", "wayland-client")

        with (
            patch.object(doctor, "detect_distro", return_value="debian"),
            patch.object(doctor.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"),
            patch.object(doctor, "_pkg_config_exists", side_effect=pkg_exists),
            patch.object(doctor, "_python_module_exists", return_value=True),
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


if __name__ == "__main__":
    unittest.main()
