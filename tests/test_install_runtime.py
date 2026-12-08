import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("install_runtime", ROOT / "scripts/install_runtime.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.cache = self.root / "old-bazel-output"
        self.data = self.root / 'data space "quote" %n $HOME'
        self.config = self.root / "config"
        self.addCleanup(patch.stopall)
        patch.object(installer, "ROOT", self.source).start()
        patch.object(installer, "SHA256", hashlib.sha256(b"model").hexdigest()).start()
        for name in installer.FILES:
            destination = self.source / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if name.startswith(("scripts/", "overlay/")):
                shutil.copy2(ROOT / name, destination)
            elif name == str(installer.MODEL_PATH):
                destination.write_bytes(b"model")
            else:
                destination.write_text(
                    f"#!{sys.executable}\nimport http.server, os, sys, threading, time\nfrom pathlib import Path\n"
                    "if '--port' in sys.argv:\n"
                    "    port = int(sys.argv[sys.argv.index('--port') + 1])\n"
                    "    key = Path(sys.argv[sys.argv.index('--api-key-file') + 1]).read_text().strip()\n"
                    "    class H(http.server.BaseHTTPRequestHandler):\n"
                    "        def do_GET(self):\n"
                    "            if self.path == '/health' and self.headers.get('Authorization') == f'Bearer {key}':\n"
                    "                self.send_response(200); self.end_headers(); self.wfile.write(b'{\"status\":\"ok\"}')\n"
                    "            else:\n"
                    "                self.send_response(401); self.end_headers()\n"
                    "        def log_message(self, *a): pass\n"
                    "    srv = http.server.HTTPServer(('127.0.0.1', port), H)\n"
                    "    threading.Thread(target=srv.serve_forever, daemon=True).start()\n"
                    "Path(os.environ['NATSC_TEST_PIDS'], Path(__file__).name+'.pid').write_text(str(os.getpid()))\n"
                    "while True: time.sleep(.1)\n")
                destination.chmod(0o700)
        scorer = self.source / "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer"
        self.cache.mkdir()
        scorer.rename(self.cache / "scorer")
        scorer.symlink_to(self.cache / "scorer")

    def test_runs_without_source_or_bazel_links_and_stops_both_workers(self):
        runtime, unit = installer.install(self.data, self.config)
        self.assertNotIn(str(self.source), unit.read_text())
        self.assertNotIn("WorkingDirectory", unit.read_text())
        self.assertIn(sys.executable, unit.read_text())
        self.assertIn('\\"quote\\" %%n $$HOME', unit.read_text())
        for name in installer.FILES.values():
            self.assertTrue((runtime / name).is_file())
            self.assertFalse((runtime / name).is_symlink())
        if shutil.which("systemd-analyze"):
            runtime_directory = self.root / "xdg-runtime"
            runtime_directory.mkdir(mode=0o700)
            result = subprocess.run(["systemd-analyze", "--user", "verify", str(unit)],
                                    env={**os.environ, "XDG_RUNTIME_DIR": str(runtime_directory)},
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
        shutil.rmtree(self.source)
        shutil.rmtree(self.cache)
        markers = self.root / "markers"
        markers.mkdir()
        process = subprocess.Popen([sys.executable, str(runtime / "scripts/run_local.py")],
            cwd=self.root, env={**os.environ, "NATSC_TEST_PIDS": str(markers)},
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            deadline = time.monotonic() + 5
            files = [markers / (name + ".pid") for name in ("llama-server", "natsc_scorer")]
            while not all(path.exists() and path.read_text().strip() for path in files):
                if process.poll() is not None or time.monotonic() >= deadline:
                    self.fail("installed workers did not start after source removal")
                time.sleep(.02)
            pids = [int(path.read_text().strip()) for path in files]
            process.send_signal(signal.SIGTERM)
            _, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            for pid in pids:
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            process.stderr.close()

    @unittest.skipUnless(shutil.which("gio"), "Requires gio to validate desktop launch escaping")
    def test_dictionary_launcher_handles_special_paths(self):
        self.data = self.root / 'data space "quote" %n $HOME `echo nope` \\slash'
        marker = self.root / "gui-launched"
        (self.source / "scripts/natsc_dictionary_gui.py").write_text(
            "from pathlib import Path\n" + f"Path({str(marker)!r}).write_text('launched')\n")
        settings_marker = self.root / "settings-launched"
        executable = self.source / "build/mozkey/src/bazel-bin/natsc_settings/natsc_settings"
        executable.write_text("#!/usr/bin/python3\nfrom pathlib import Path\n" + f"Path({str(settings_marker)!r}).write_text('launched')\n")
        executable.chmod(0o755)
        runtime, _ = installer.install(self.data, self.config)
        settings_desktop = self.data / "applications/natsc-settings.desktop"
        subprocess.run(["gio", "launch", str(settings_desktop)], check=True, capture_output=True, timeout=5)
        deadline = time.monotonic() + 5
        while not settings_marker.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(settings_marker.exists(), settings_desktop.read_text())
        desktop = self.data / "applications/natsc-dictionary.desktop"
        subprocess.run(["gio", "launch", str(desktop)], check=True, capture_output=True, timeout=5)
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(marker.exists(), desktop.read_text())
        self.assertTrue((runtime / "scripts/natsc_dictionary_gui.py").is_file())

    @unittest.skipUnless(shutil.which("gio"), "Requires gio to validate desktop launch escaping")
    def test_settings_launcher_handles_equals_and_special_paths(self):
        self.data = self.root / 'data=eq space "quote" %n $HOME `echo nope` \\slash'
        settings_marker = self.root / "settings-eq-launched"
        executable = self.source / "build/mozkey/src/bazel-bin/natsc_settings/natsc_settings"
        executable.write_text("#!/usr/bin/python3\nfrom pathlib import Path\n" + f"Path({str(settings_marker)!r}).write_text('launched')\n")
        executable.chmod(0o755)
        installer.install(self.data, self.config)
        settings_desktop = self.data / "applications/natsc-settings.desktop"
        subprocess.run(["gio", "launch", str(settings_desktop)], check=True, capture_output=True, timeout=5)
        deadline = time.monotonic() + 5
        while not settings_marker.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(settings_marker.exists(), settings_desktop.read_text())

    def test_rejects_symlinks_on_metadata_and_backup_paths(self):
        unit_path = self.config / "systemd/user/natsc-inference.service"
        backup_path = unit_path.with_suffix(".service.bak")
        desktop_path = self.data / "applications/natsc-dictionary.desktop"
        settings_path = self.data / "applications/natsc-settings.desktop"
        target = self.root / "outside-target"
        target.write_text("keep")

        for path in (unit_path, desktop_path, settings_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(target)
            with self.assertRaisesRegex(RuntimeError, "symlink"):
                installer.install(self.data, self.config)
            self.assertTrue(path.is_symlink())
            self.assertEqual(target.read_text(), "keep")
            path.unlink()

        # Dangling .service.bak symlink must be rejected even during a legacy unit upgrade.
        dangling_target = self.root / "nonexistent-backup-target"
        runtime, unit = installer.install(self.data, self.config)
        generated = unit.read_text()
        command = next(line for line in generated.splitlines() if line.startswith("ExecStart="))
        legacy = generated.replace(command,
            f"WorkingDirectory={self.source}\nExecStart=/usr/bin/python3 {self.source / 'scripts/run_local.py'}")
        unit.write_text(legacy)
        backup_path.symlink_to(dangling_target)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            installer.install(self.data, self.config)
        self.assertTrue(backup_path.is_symlink())
        self.assertFalse(dangling_target.exists())
        self.assertEqual(unit.read_text(), legacy)

    @unittest.skipUnless(
        importlib.util.find_spec("PySide6") and importlib.util.find_spec("PySide6.QtTest"),
        "Requires PySide6 and PySide6.QtTest",
    )
    def test_dictionary_appearance_survives_source_removal(self):
        runtime, _ = installer.install(self.data, self.config)
        shutil.rmtree(self.source)
        result = subprocess.run([sys.executable, "-c", """
import runpy, sys
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
app = QApplication([])
module = runpy.run_path(sys.argv[1])
window = module['DictionaryWindow'](command='/nonexistent/natsc_dictionary')
window.show()
QTest.qWait(50)
assert window.styleSheet()
assert window.isVisible() and window.search.isEnabled()
assert not window.save.isEnabled()
window.close()
""", str(runtime / "scripts/natsc_dictionary_gui.py")],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QPA_PLATFORMTHEME": "",
                 "XDG_CONFIG_HOME": str(self.config)}, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_copy_or_invalid_model_preserves_installed_files(self):
        runtime, unit = installer.install(self.data, self.config)
        before = {name: (runtime / name).read_bytes() for name in installer.FILES.values()}
        old_unit = unit.read_bytes()
        with patch.object(installer.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                installer.install(self.data, self.config)
        (self.source / installer.MODEL_PATH).write_bytes(b"corrupt")
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            installer.install(self.data, self.config)
        (self.source / installer.MODEL_PATH).unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            installer.install(self.data, self.config)
        self.assertEqual(before, {name: (runtime / name).read_bytes() for name in before})
        self.assertEqual(old_unit, unit.read_bytes())

    def test_rejects_relative_xdg_or_newline_paths(self):
        for data, config in ((Path("relative"), self.config), (self.data, Path("relative")),
                             (self.root / "newline\npath", self.config),
                             (self.root / "non-utf8-\udcff", self.config)):
            with self.assertRaises(ValueError):
                installer.install(data, config)
        self.assertFalse(self.data.exists())

    def test_preserves_custom_service_and_backs_up_legacy_service(self):
        runtime, unit = installer.install(self.data, self.config)
        generated = unit.read_text()
        unit.write_text(generated.replace("RestartSec=3", "RestartSec=7"))
        with self.assertRaisesRegex(RuntimeError, "customized service"):
            installer.install(self.data, self.config)
        self.assertIn("RestartSec=7", unit.read_text())
        command = next(line for line in generated.splitlines() if line.startswith("ExecStart="))
        legacy = generated.replace(command,
            f"WorkingDirectory={self.source}\nExecStart=/usr/bin/python3 {self.source / 'scripts/run_local.py'}")
        unit.write_text(legacy)
        installer.install(self.data, self.config)
        self.assertEqual(unit.with_suffix(".service.bak").read_text(), legacy)
        self.assertEqual(unit.read_text(), generated)

    def test_upgrades_unmodified_managed_unit_when_template_changes(self):
        runtime, unit = installer.install(self.data, self.config)
        old_unit = unit.read_text().replace("RestartSec=3", "RestartSec=5")
        unit.write_text(old_unit)
        (runtime / "unit.sha256").write_text(hashlib.sha256(old_unit.encode()).hexdigest() + "\n")
        installer.install(self.data, self.config)
        self.assertIn("RestartSec=3", unit.read_text())
        self.assertFalse(unit.with_suffix(".service.bak").exists())
        self.assertEqual(
            (runtime / "unit.sha256").read_text().strip(),
            hashlib.sha256(unit.read_bytes()).hexdigest(),
        )

    def test_installs_unit_into_explicit_systemd_dir_despite_symlink_in_config(self):
        custom_dir = self.root / "dotfiles/systemd/user"
        config_unit_dir = self.config / "systemd/user"
        config_unit_dir.mkdir(parents=True, exist_ok=True)
        config_unit = config_unit_dir / "natsc-inference.service"
        config_unit.symlink_to(custom_dir / "natsc-inference.service")
        _, unit = installer.install(self.data, self.config, systemd_dir=custom_dir)
        self.assertEqual(unit, custom_dir / "natsc-inference.service")
        self.assertTrue(unit.is_file() and not unit.is_symlink())
        self.assertTrue(config_unit.is_symlink())

    def test_publication_failure_rolls_back_previous_replacements(self):
        runtime, unit = installer.install(self.data, self.config)
        (runtime / "scripts/download_model.py").unlink()
        before = {name: (runtime / name).read_bytes() if (runtime / name).exists() else None
                  for name in installer.FILES.values()}
        old_unit = unit.read_bytes()
        old_desktops = {path: path.read_bytes() for path in (self.data / "applications").glob("*.desktop")}
        for name in installer.FILES:
            source = self.source / name
            source.write_bytes(source.read_bytes() + b"\nnew release\n")
        patch.object(installer, "SHA256", hashlib.sha256(
            (self.source / installer.MODEL_PATH).read_bytes()).hexdigest()).start()
        replace = Path.replace
        for failing_target, failure in ((runtime / "build/runtime/bin/llama-server", OSError),
                                        (unit, OSError), (unit, KeyboardInterrupt),
                                        (self.data / "applications/natsc-dictionary.desktop", OSError),
                                        (self.data / "applications/natsc-settings.desktop", OSError)):
            def fail_once(path, target):
                if target == failing_target:
                    raise failure("publication failed")
                return replace(path, target)
            with patch.object(Path, "replace", fail_once):
                with self.assertRaisesRegex(failure, "publication failed"):
                    installer.install(self.data, self.config)
            self.assertEqual(before, {name: (runtime / name).read_bytes() if (runtime / name).exists() else None
                                      for name in before})
            self.assertEqual(old_unit, unit.read_bytes())
            self.assertEqual(old_desktops, {path: path.read_bytes() for path in old_desktops})

    def test_metadata_files_have_0644_mode_and_atomic_rollback(self):
        _, unit = installer.install(self.data, self.config)
        metadata = (
            unit,
            self.data / "applications/natsc-dictionary.desktop",
            self.data / "applications/natsc-settings.desktop",
        )
        for path in metadata:
            self.assertEqual(path.stat().st_mode & 0o777, 0o644, path)
        previous = {path: path.read_bytes() for path in metadata}
        unit.chmod(0o600)
        for name in installer.FILES:
            source = self.source / name
            source.write_bytes(source.read_bytes() + b"\nnext release\n")
        patch.object(installer, "SHA256", hashlib.sha256(
            (self.source / installer.MODEL_PATH).read_bytes()).hexdigest()).start()
        replace = Path.replace

        def fail_last_metadata(path, target):
            if target == metadata[-1]:
                raise OSError("metadata publish failed")
            return replace(path, target)

        with patch.object(Path, "replace", fail_last_metadata), \
             patch.object(Path, "write_bytes", side_effect=AssertionError("non-atomic metadata rollback")):
            with self.assertRaisesRegex(OSError, "metadata publish failed"):
                installer.install(self.data, self.config)
        for path in metadata:
            self.assertEqual(path.read_bytes(), previous[path])
            self.assertEqual(path.stat().st_mode & 0o777, 0o644, path)
        self.assertEqual(list(unit.parent.iterdir()), [unit])
        self.assertEqual(set((self.data / "applications").iterdir()), set(metadata[1:]))


if __name__ == "__main__":
    unittest.main()
