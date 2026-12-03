"""Capture real Natsc preedit/candidates on private Xvfb and D-Bus sessions.

Requires make smoke, PySide6, python-xlib, and Xvfb. All typing is synthetic;
user profiles and the running desktop are not accessed.
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import select
import signal

if not __debug__:
    raise RuntimeError(
        "Candidate checks require Python assertions; remove -O/PYTHONOPTIMIZE"
    )


def session():
    import os
    from pathlib import Path
    import subprocess
    import time
    from Xlib import X, XK, display
    from Xlib.ext import xtest
    from Xlib.error import XError

    os.environ["QT_QPA_PLATFORM"] = "xcb"
    os.environ["QT_IM_MODULE"] = "fcitx"
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget

    ROOT = Path(__file__).resolve().parents[1]
    assert str(ROOT / "build") in os.environ["XDG_CONFIG_HOME"]
    connection = display.Display()
    log = ROOT / "build/candidate-fcitx.log"
    with log.open("w") as stream:
        fcitx = subprocess.Popen(
            [
                "fcitx5",
                "--disable=all",
                "--enable=natsc,classicui,xcb,dbus,dbusfrontend,keyboard",
                "--keep",
            ],
            stdout=stream,
            stderr=stream,
        )
        try:
            for _ in range(50):
                p = subprocess.run(
                    [
                        "gdbus",
                        "call",
                        "--session",
                        "--dest",
                        "org.freedesktop.DBus",
                        "--object-path",
                        "/org/freedesktop/DBus",
                        "--method",
                        "org.freedesktop.DBus.NameHasOwner",
                        "org.fcitx.Fcitx5",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if "true" in p.stdout:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError(log.read_text())
            app = QApplication([])

            class Entry(QLineEdit):
                preedit = ""

                def inputMethodEvent(self, event):
                    self.preedit = event.preeditString()
                    super().inputMethodEvent(event)

            window = QWidget()
            window.setWindowTitle("Natsc — synthetic input preview")
            layout = QVBoxLayout(window)
            layout.setContentsMargins(24, 24, 24, 24)
            layout.addWidget(QLabel("Natsc · 入力表示の検証（合成入力）"))
            entry = Entry()
            entry.setMinimumWidth(600)
            entry.setMinimumHeight(48)
            layout.addWidget(entry)
            window.resize(680, 160)
            window.show()
            entry.setFocus()
            window.activateWindow()
            QTest.qWait(600)
            connection.create_resource_object(
                "window", int(window.winId())
            ).set_input_focus(X.RevertToParent, X.CurrentTime)
            connection.sync()
            subprocess.run(["fcitx5-remote", "-s", "natsc"], check=True)
            subprocess.run(["fcitx5-remote", "-o"], check=True)
            QTest.qWait(400)

            def key(name):
                code = connection.keysym_to_keycode(XK.string_to_keysym(name))
                assert code, name
                xtest.fake_input(connection, X.KeyPress, code)
                xtest.fake_input(connection, X.KeyRelease, code)
                connection.sync()
                QTest.qWait(80)

            for letter in "koushou":
                key(letter)
            QTest.qWait(500)
            assert entry.preedit and not entry.text(), (
                "Fcitx preedit did not reach the client"
            )
            output = ROOT / "build/review/classicui"
            output.mkdir(parents=True, exist_ok=True)
            theme = os.environ["NATSC_PREVIEW_THEME"]
            assert window.grab().save(str(output / f"preedit-{theme}.png"))
            key("space")
            key("space")
            key("Down")
            QTest.qWait(400)
            found = []

            def visit(parent):
                for child in parent.query_tree().children:
                    try:
                        attr = child.get_attributes()
                        geo = child.get_geometry()
                        name = child.get_wm_name() or ""
                        cls = child.get_wm_class() or ()
                        if attr.map_state == X.IsViewable:
                            if (
                                "fcitx" in (name + " ".join(cls)).lower()
                                and geo.width > 50
                                and geo.height > 30
                            ):
                                found.append(child.id)
                        visit(child)
                    except XError:
                        pass

            visit(connection.screen().root)
            assert found, "No rendered Fcitx candidate popup found"
            screenshot = app.primaryScreen().grabWindow(found[-1])
            assert not screenshot.isNull()
            assert screenshot.save(str(output / f"candidates-{theme}.png"))
            image = screenshot.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            accent = bytes.fromhex("245f9dff" if theme == "natsc-light" else "2f6fa6ff")
            assert bytes(image.constBits()).count(accent) > 100, (
                "The requested theme was not rendered"
            )
            print("CAPTURED", theme, screenshot.size(), flush=True)
            selected = entry.preedit
            key("Return")
            QTest.qWait(100)
            assert entry.text() == selected, (
                "Enter did not commit the displayed candidate"
            )
            window.close()
            connection.close()
        finally:
            fcitx.terminate()
            try:
                fcitx.wait(timeout=3)
            except subprocess.TimeoutExpired:
                fcitx.kill()
                fcitx.wait()


def system_addon_dir():
    try:
        libdir = subprocess.check_output(
            ["pkg-config", "--variable=libdir", "Fcitx5Core"], text=True
        ).strip()
        if libdir:
            return str(Path(libdir) / "fcitx5")
    except (OSError, subprocess.CalledProcessError):
        pass
    return "/usr/lib/fcitx5"


def capture():
    root = Path(__file__).resolve().parents[1]
    server_binary = shutil.which("Xvfb") or str(root / "build/test-tools/usr/bin/Xvfb")
    if not Path(server_binary).is_file():
        raise RuntimeError("Candidate preview requires Xvfb (test dependency)")
    for theme in ["natsc-light", "natsc-dark"]:
        with tempfile.TemporaryDirectory(
            prefix="candidate-preview-", dir=root / "build"
        ) as temporary:
            p = Path(temporary)
            (p / "runtime").mkdir(mode=0o700)
            config = p / "config/fcitx5"
            config.mkdir(parents=True)
            (config / "profile").write_text(
                "[Groups/0]\nName=Default\nDefault Layout=us\nDefaultIM=natsc\n\n[Groups/0/Items/0]\nName=keyboard-us\nLayout=\n\n[Groups/0/Items/1]\nName=natsc\nLayout=\n\n[GroupOrder]\n0=Default\n"
            )
            (config / "conf").mkdir()
            (config / "conf/classicui.conf").write_text(
                f"Theme={theme}\nUseDarkTheme=False\nUseAccentColor=False\nFont=Sans 12\nVertical Candidate List=True\n"
            )
            shutil.copytree(root / "data/themes", p / "data/fcitx5/themes")
            env = {
                **os.environ,
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QPA_PLATFORMTHEME": "",
                "XDG_CONFIG_HOME": str(p / "config"),
                "XDG_DATA_HOME": str(p / "data"),
                "XDG_CACHE_HOME": str(p / "cache"),
                "XDG_RUNTIME_DIR": str(p / "runtime"),
                "XDG_DATA_DIRS": str(root / "build/smoke/share") + ":/usr/share",
                "FCITX_ADDON_DIRS": f"{root / 'build/smoke/addon'}:{system_addon_dir()}",
                "NATSC_PREVIEW_THEME": theme,
            }
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET"):
                env.pop(key, None)
            read_fd, write_fd = os.pipe()
            server = subprocess.Popen(
                [
                    server_binary,
                    "-displayfd",
                    str(write_fd),
                    "-screen",
                    "0",
                    "1280x800x24",
                    "-nolisten",
                    "tcp",
                    "-ac",
                ],
                pass_fds=(write_fd,),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            os.close(write_fd)
            try:
                assert select.select([read_fd], [], [], 5)[0], "Xvfb did not start"
                number = os.read(read_fd, 32).decode().strip()
                assert number, "Xvfb exited before publishing a display"
                env["DISPLAY"] = ":" + number
                with subprocess.Popen(
                    ["dbus-run-session", "--", sys.executable, __file__, "--session"],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                ) as child:
                    try:
                        stdout, stderr = child.communicate(timeout=25)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.communicate()
                        raise
                    assert child.returncode == 0, stdout + stderr
                    print(stdout.strip())
            finally:
                os.close(read_fd)
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    session() if "--session" in sys.argv else capture()
