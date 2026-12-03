#!/usr/bin/env python3
"""Compare real Plasma Kimpanel and Qt Quick without touching the user's IME."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def stop_process(process):
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def launch(args):
    output = Path(args.capture).resolve() if args.capture else ROOT / 'build/candidate-ui-preview'
    output.mkdir(parents=True, exist_ok=True)
    (ROOT / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='candidate-ui-', dir=ROOT / 'build') as temp, ExitStack() as cleanup:
        profile = Path(temp)
        env = dict(os.environ, QT_IM_MODULE='none', QT_QUICK_BACKEND='software', QT_QPA_PLATFORMTHEME='')
        env['NATSC_CANDIDATE_PRIVATE_SESSION'] = '1'
        for key, folder in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'),
                            ('XDG_CACHE_HOME', 'cache'), ('XDG_STATE_HOME', 'state')]:
            env[key] = str(profile / folder)
        (profile / 'config').mkdir()
        (profile / 'config/plasmarc').write_text('[Theme]\nname=breeze-dark\n')
        server = None
        if args.capture:
            runtime = profile / 'runtime'
            runtime.mkdir(mode=0o700)
            env.update(XDG_RUNTIME_DIR=str(runtime), QT_QPA_PLATFORM='xcb')
            env.pop('WAYLAND_DISPLAY', None)
            env.pop('WAYLAND_SOCKET', None)
            xvfb = ROOT / 'build/test-tools/usr/bin/Xvfb'
            if not xvfb.exists():
                xvfb = shutil.which('Xvfb')
            if not xvfb:
                raise RuntimeError('Capture requires Xvfb (or build/test-tools/usr/bin/Xvfb)')
            read_fd, write_fd = os.pipe()
            try:
                server = subprocess.Popen([str(xvfb), '-displayfd', str(write_fd), '-screen', '0',
                                           '1280x800x24', '-nolisten', 'tcp', '-ac'],
                                          pass_fds=(write_fd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                cleanup.callback(stop_process, server)
                os.close(write_fd)
                if not select.select([read_fd], [], [], 5)[0]:
                    raise RuntimeError('Xvfb did not start')
                number = os.read(read_fd, 32).decode().strip()
                if not number.isdecimal() or server.poll() is not None:
                    raise RuntimeError('Xvfb exited without reporting a valid display')
                env['DISPLAY'] = ':' + number
            finally:
                os.close(read_fd)
        else:
            # Use XWayland for the real applet and custom window on the same screen.
            env['QT_QPA_PLATFORM'] = 'xcb'
            if not env.get('DISPLAY'):
                raise RuntimeError('Run from a desktop terminal with DISPLAY set')
        command = ['dbus-run-session', '--', sys.executable, str(__file__), '--session',
                   '--variant', args.variant, '--output', str(output)]
        if args.capture:
            command += ['--capture-session']
        with (output / 'session.log').open('w') as log:
            child = subprocess.Popen(command, env=env, stdout=log, stderr=log, start_new_session=True)
            try:
                code = child.wait(timeout=40 if args.capture else None)
                if code:
                    raise RuntimeError((output / 'session.log').read_text())
            finally:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
    print(output)


def session(args):
    from gi.repository import Gio, GLib
    from PySide6.QtCore import QTimer, Qt, QUrl
    from PySide6.QtGui import QShortcut, QKeySequence
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QPushButton, QHBoxLayout
    from model import Candidates

    app = QApplication([])
    app.setApplicationName('Natsc candidate comparison')
    output = Path(args.output)
    model = Candidates()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(destination, interface, method, signature, values, path='/org/kde/impanel'):
        return bus.call_sync(destination, path, interface, method, GLib.Variant(signature, values),
                             None, Gio.DBusCallFlags.NONE, 3000, None)

    def emit(name, signature, values):
        bus.emit_signal(None, '/kimpanel', 'org.kde.kimpanel.inputmethod', name,
                        GLib.Variant(signature, values))

    plasma = None
    plasma_log = (output / 'kimpanel.log').open('w')
    if args.variant in ('both', 'kimpanel'):
        call('org.freedesktop.DBus', 'org.freedesktop.DBus', 'RequestName', '(su)',
             ('org.kde.kimpanel.inputmethod', 0), '/org/freedesktop/DBus')
        plasma = subprocess.Popen(['plasmawindowed', 'org.kde.plasma.kimpanel'],
                                  stdout=plasma_log, stderr=plasma_log)
    view = None
    try:
        if plasma:
            for _ in range(60):
                QTest.qWait(100)
                if plasma.poll() is not None:
                    raise RuntimeError('Kimpanel exited; see kimpanel.log')
                if call('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameHasOwner', '(s)',
                        ('org.kde.impanel',), '/org/freedesktop/DBus').unpack()[0]:
                    break
            else:
                raise RuntimeError('Kimpanel service did not start')
            emit('RegisterProperties', '(as)', (['/Natsc:Natsc::Candidate UI sample'],))
            call('org.kde.impanel', 'org.kde.impanel2', 'SetSpotRect', '(iiii)', (180, 150, 4, 28))
            emit('Enable', '(b)', (True,))
            emit('UpdatePreeditText', '(ss)', ('こうしょう', ''))

        if args.variant in ('both', 'custom'):
            view = QQuickView()
            view.setTitle('Natsc · Qt Quick candidate preview')
            view.setFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            view.setColor(Qt.GlobalColor.transparent)
            view.rootContext().setContextProperty('candidates', model)
            view.setSource(QUrl.fromLocalFile(str(HERE / 'CustomCandidate.qml')))
            if view.status() == QQuickView.Status.Error:
                raise RuntimeError('\n'.join(error.toString() for error in view.errors()))
            view.setPosition(600, 178)

        def update():
            if plasma:
                call('org.kde.impanel', 'org.kde.impanel2', 'SetLookupTable', '(asasasbbii)',
                     ([f'{i+1}.' for i in range(len(model.entries))], model.entries,
                      [''] * len(model.entries), model.hasPrevious, model.hasNext, model.selected, 1))
                emit('ShowPreedit', '(b)', (model.open,))
                emit('ShowLookupTable', '(b)', (model.open,))
                bus.flush_sync(None)
            if view:
                view.setVisible(model.open)

        # Kimpanel's candidate clicks and paging feed the same synthetic state.
        def on_panel_signal(connection, sender, path, interface, name, parameters, data):
            if name == 'SelectCandidate':
                model.choose(parameters.unpack()[0])
            elif name == 'LookupTablePageUp':
                model.page(-1)
            elif name == 'LookupTablePageDown':
                model.page(1)

        if plasma:
            bus.signal_subscribe(None, 'org.kde.impanel', None, '/org/kde/impanel', None,
                                 Gio.DBusSignalFlags.NONE, on_panel_signal, None)
        timer = QTimer()
        timer.timeout.connect(lambda: GLib.MainContext.default().iteration(False))
        timer.start(10)
        model.changed.connect(update)

        controls = QWidget()
        controls.setWindowTitle('Natsc · 候補 UI 比較（サンプル）')
        layout = QVBoxLayout(controls)
        title = QLabel('KDE Kimpanel                      Qt Quick / Natsc')
        title.setStyleSheet('font-weight: 600; font-size: 16px')
        layout.addWidget(title)
        layout.addWidget(QLabel('同じサンプル候補を同期表示。実際のアプリには入力しません。'))
        result = QLabel('サンプルの読み: こうしょう')
        layout.addWidget(result)
        model.resultChanged.connect(result.setText)
        row = QHBoxLayout()
        buttons = []
        for label, action in [('前の候補', lambda: model.move(-1)), ('次の候補', lambda: model.move(1)),
                              ('前ページ', lambda: model.page(-1)), ('次ページ', lambda: model.page(1)),
                              ('確定', model.commit), ('キャンセル', model.cancel), ('再表示', model.reopen)]:
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
            buttons.append(button)
        layout.addLayout(row)
        layout.addWidget(QLabel('↑↓: 選択  /  PageUp・PageDown: ページ  /  Enter: 確定  /  Esc: 閉じる\n右の候補は 1–5 またはクリックでも確定できます。比較を終えるにはこのウィンドウを閉じます。'))
        shortcuts = []
        for key, action in [('Up', lambda: model.move(-1)), ('Down', lambda: model.move(1)),
                            ('PgUp', lambda: model.page(-1)), ('PgDown', lambda: model.page(1)),
                            ('Return', model.commit), ('Escape', model.cancel)]:
            shortcut = QShortcut(QKeySequence(key), controls)
            shortcut.activated.connect(action)
            shortcuts.append(shortcut)
        controls.setGeometry(140, 580, 880, 175)
        # The custom popup is a second top-level window; closing the controller ends both.
        controls.destroyed.connect(app.quit)
        controls.closeEvent = lambda event: app.quit()
        controls.show()
        update()

        if args.capture_session:
            from Xlib import X, display
            import hashlib
            x = display.Display()
            x.screen().root.warp_pointer(1100, 760)
            x.sync()

            def capture(name):
                QTest.qWait(600)
                if view:
                    if not view.grabWindow().save(str(output / f'custom-{name}.png')):
                        raise RuntimeError('Custom capture failed')
                if plasma:
                    matches = []
                    for window in x.screen().root.query_tree().children:
                        geometry = window.get_geometry()
                        if (window.get_attributes().map_state == X.IsViewable
                                and window.id not in (int(controls.winId()), int(view.winId()) if view else 0)
                                and not window.get_wm_name() and geometry.width > 30 and geometry.height > 60):
                            matches.append(window)
                    if len(matches) != 1:
                        raise RuntimeError(f'Expected one Kimpanel popup; got {len(matches)}')
                    if not app.primaryScreen().grabWindow(matches[0].id).save(str(output / f'kimpanel-{name}.png')):
                        raise RuntimeError('Kimpanel capture failed')

            capture('page1')
            if not controls.grab().save(str(output / 'controls.png')):
                raise RuntimeError('Controller capture failed')
            model.page(1)
            capture('page2')
            model.choose(3)
            if model.open or model.index != 8:
                raise RuntimeError('Synthetic last-page commit failed')
            model.reopen()
            model.cancel()
            model.reopen()
            model.move(-6)
            update()
            if view:
                view.requestActivate()
                view.rootObject().forceActiveFocus()
                QTest.qWait(100)
                QTest.keyClick(view, Qt.Key.Key_Down)
                QTest.keyClick(view, Qt.Key.Key_Return)
                if model.open or model.index != 3:
                    raise RuntimeError(f'Qt Quick keyboard commit failed: open={model.open}, index={model.index}')
                model.reopen()
            metadata = {'data': 'Synthetic reading and nine fixture candidates only',
                        'rendering': 'Private Xvfb and D-Bus; real installed Kimpanel and original QML',
                        'variant': args.variant, 'kde_theme': 'Breeze Dark (isolated profile)',
                        'checks': 'page1/page2 capture, last-page commit, cancel/reopen' + (', Qt Quick keyboard commit' if view else '')}
            plugin = Path('/usr/lib/qt6/plugins/plasma/applets/org.kde.plasma.kimpanel.so')
            if plasma:
                metadata['kimpanel_sha256'] = hashlib.sha256(plugin.read_bytes()).hexdigest() if plugin.exists() else 'Plugin path unknown on this distribution'
                metadata['kimpanel_package'] = subprocess.check_output(['pacman', '-Q', 'plasma-desktop'], text=True).strip() if shutil.which('pacman') else 'Package version unknown on this distribution'
            (output / 'provenance.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n')
            return
        app.exec()
    finally:
        if view:
            view.close()
            view.setSource(QUrl())
        if plasma:
            stop_process(plasma)
        plasma_log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=('both', 'kimpanel', 'custom'), default='both')
    parser.add_argument('--capture', metavar='DIRECTORY', help='Capture synthetic samples in private Xvfb')
    parser.add_argument('--session', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--capture-session', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--output', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.session:
        if (not args.output or not os.environ.get('DBUS_SESSION_BUS_ADDRESS')
                or os.environ.get('NATSC_CANDIDATE_PRIVATE_SESSION') != '1'):
            parser.error('Internal session requires private D-Bus and output directory')
        session(args)
    else:
        launch(args)


if __name__ == '__main__':
    main()
