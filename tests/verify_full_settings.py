"""Run the native GUI against an isolated Fcitx instance and private session bus."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/mozkey/src/bazel-bin/natsc_settings/settings_gui_test"
SETTINGS_BINARY = ROOT / "build/mozkey/src/bazel-bin/natsc_settings/natsc_settings"


def system_addon_dir():
    try:
        libdir = subprocess.check_output(["pkg-config", "--variable=libdir", "Fcitx5Core"], text=True).strip()
        if libdir:
            return str(Path(libdir) / "fcitx5")
    except (OSError, subprocess.CalledProcessError):
        pass
    return "/usr/lib/fcitx5"


def run(temporary):
    profile = Path(temporary)
    runtime = profile / "runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    env = {**os.environ, "XDG_CONFIG_HOME": str(profile / "config"), "XDG_DATA_HOME": str(profile / "data"),
           "XDG_CACHE_HOME": str(profile / "cache"), "XDG_RUNTIME_DIR": str(runtime),
           "XDG_DATA_DIRS": str(ROOT / "build/smoke/share") + ":/usr/share",
           "FCITX_ADDON_DIRS": str(ROOT / "build/smoke/addon") + ":" + system_addon_dir(),
           "QT_QPA_PLATFORM": "offscreen", "NATSC_SETTINGS_SCREENSHOTS": str(ROOT / "build/full-settings-screenshots")}
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
        env.pop(name, None)
    assert SETTINGS_BINARY.is_file(), f"Missing {SETTINGS_BINARY}"
    symlink_root = profile / "symlink-profile-check"
    symlink_target = symlink_root / "target"
    symlink_config = symlink_root / "config"
    symlink_config.mkdir(parents=True, exist_ok=True)
    (symlink_config / "natsc").symlink_to(symlink_target)
    symlink_check = subprocess.run(
        [str(SETTINGS_BINARY)],
        env={**env, "XDG_CONFIG_HOME": str(symlink_config)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert symlink_check.returncode != 0, "natsc_settings must refuse a symlink profile directory"
    assert not symlink_target.exists(), "natsc_settings followed symlink profile directory"
    log = ROOT / "build/full-settings-fcitx-test.log"
    for restart in (False, True):
        if restart:
            mirror = profile / "config/fcitx5/conf/natsc.conf"
            mirror.parent.mkdir(parents=True, exist_ok=True)
            mirror.write_text("LiveConversion=False\nAICorrection=True\n")
        with log.open("a") as stream:
            fcitx = subprocess.Popen(["fcitx5", "--disable=all", "--enable=natsc,dbus,keyboard", "--keep"], env=env, stdout=stream, stderr=stream)
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    owned = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus",
                        "--method", "org.freedesktop.DBus.NameHasOwner", "org.fcitx.Fcitx5"], env=env, capture_output=True, timeout=3)
                    if b"true" not in owned.stdout:
                        time.sleep(.1)
                        continue
                    result = subprocess.run(["gdbus", "call", "--session", "--dest", "org.fcitx.Fcitx5", "--object-path", "/controller",
                        "--method", "org.fcitx.Fcitx.Controller1.GetConfig", "fcitx://config/addon/natsc/Mozc"], env=env, capture_output=True, timeout=3)
                    if result.returncode == 0:
                        break
                    if fcitx.poll() is not None:
                        raise RuntimeError(log.read_text())
                    time.sleep(.1)
                else:
                    raise RuntimeError("Isolated Fcitx configuration bridge did not start: " + log.read_text())
                for language in ("ja", "en"):
                    localized = {**env, "NATSC_TEST_UI_LANGUAGE": language, "LANG": "en_US.UTF-8" if language == "ja" else "ja_JP.UTF-8",
                                 "LANGUAGE": "en" if language == "ja" else "ja",
                                 "NATSC_SETTINGS_SCREENSHOTS": str(ROOT / "build/full-settings-screenshots" / ("dark" if os.environ.get("NATSC_TEST_DARK") else "light") / language)}
                    subprocess.run([str(BINARY)] + (["--restart"] if restart else []), env=localized, check=True, timeout=40)
                    if not restart:
                        subprocess.run([str(BINARY), "--language-selector"], env=localized, check=True, timeout=15)
                        descriptions = subprocess.check_output(["gdbus", "call", "--session", "--dest", "org.fcitx.Fcitx5", "--object-path", "/controller",
                            "--method", "org.fcitx.Fcitx.Controller1.GetConfig", "fcitx://config/addon/natsc"], env=env, text=True, timeout=5)
                        expected = "Open Natsc settings" if language == "ja" else "Natsc の設定を開く"
                        assert expected in descriptions, descriptions
            finally:
                fcitx.terminate()
                fcitx.wait(timeout=10)
if __name__ == "__main__":
    if "--session" in sys.argv:
        run(sys.argv[-1])
    else:
        with tempfile.TemporaryDirectory(prefix="full-settings-", dir=ROOT / "build") as temporary:
            profile = Path(temporary)
            runtime = profile / "runtime"
            runtime.mkdir(mode=0o700, exist_ok=True)
            env = {**os.environ, "XDG_CONFIG_HOME": str(profile / "config"), "XDG_DATA_HOME": str(profile / "data"),
                   "XDG_CACHE_HOME": str(profile / "cache"), "XDG_RUNTIME_DIR": str(runtime), "QT_QPA_PLATFORMTHEME": ""}
            subprocess.run(["dbus-run-session", "--", sys.executable, __file__, "--session", temporary], env=env, check=True)
