"""Real Fcitx/Natsc integration in private Xvfb and D-Bus; synthetic typing only."""
import os
import configparser
import json
from pathlib import Path
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if not __debug__:
    raise RuntimeError('Integration assertions require Python without -O')


def stop(process):
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def session():
    if os.environ.get('NATSC_TEST_SHORTCUTS'):
        from verify_candidate_shortcuts import session as shortcut_session
        return shortcut_session()
    assert str(ROOT / 'build') in os.environ['XDG_CONFIG_HOME']
    from PySide6.QtWidgets import QApplication, QWidget, QLineEdit, QVBoxLayout, QLabel
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QImage
    from Xlib import X, XK, display
    from Xlib.ext import xtest
    from gi.repository import Gio, GLib
    out = ROOT / 'build/review/live-quick'
    out.mkdir(parents=True, exist_ok=True)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def owner(name):
        return bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'NameHasOwner', GLib.Variant('(s)', (name,)), None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
    sni_items = []
    sni_xml = """<node><interface name="org.kde.StatusNotifierWatcher">
      <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
      <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
      <property name="ProtocolVersion" type="i" access="read"/>
    </interface></node>"""
    def on_sni_call(_conn, sender, _path, _iface, method, params, invocation):
        if method == 'RegisterStatusNotifierItem':
            sni_items.append((sender, params.unpack()[0]))
        invocation.return_value(None)
    def on_sni_get(_conn, _sender, _path, _iface, prop):
        return GLib.Variant('b', True) if prop == 'IsStatusNotifierHostRegistered' else GLib.Variant('i', 0)
    sni_reg = bus.register_object('/StatusNotifierWatcher', Gio.DBusNodeInfo.new_for_xml(sni_xml).interfaces[0],
        on_sni_call, on_sni_get, None)
    assert bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
        'RequestName', GLib.Variant('(su)', ('org.kde.StatusNotifierWatcher', 4)),
        None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0] == 1
    x = display.Display()
    with (ROOT / 'build/quick-fcitx.log').open('w') as log, (ROOT / 'build/quick-panel.log').open('w') as panel_log:
        fcitx = subprocess.Popen(['fcitx5', '--disable=all',
            '--enable=natsc,natsclatin,spell,natscquick,classicui,notificationitem,xcb,dbus,dbusfrontend,keyboard', '--keep'], stdout=log, stderr=log)
        panel = None
        try:
            for _ in range(80):
                if owner('org.fcitx.Fcitx5'): break
                time.sleep(.1)
            else: raise RuntimeError('Fcitx did not start')
            panel = subprocess.Popen([sys.executable, str(ROOT / 'candidate-ui/panel.py')],
                env={**os.environ, 'QT_IM_MODULE':'none'}, stdout=panel_log, stderr=panel_log)
            app = QApplication([])
            for _ in range(60):
                QTest.qWait(100)
                if owner('org.natsc.CandidatePanel'): break
                if panel.poll() is not None: raise RuntimeError('Panel exited; see build/quick-panel.log')
            else: raise RuntimeError('Panel did not register')
            class Entry(QLineEdit):
                preedit = ''
                def inputMethodEvent(self, event):
                    self.preedit = event.preeditString()
                    super().inputMethodEvent(event)
            window = QWidget()
            window.setWindowTitle('Natsc Qt Quick · isolated real conversion test')
            layout = QVBoxLayout(window)
            layout.addWidget(QLabel('実際の Fcitx / Natsc 接続・合成入力による検証'))
            entry = Entry();entry.setMinimumWidth(600);entry.setMinimumHeight(48);layout.addWidget(entry)
            window.setGeometry(170, 180, 680, 160);window.show();entry.setFocus()
            QTest.qWait(500)
            client = x.create_resource_object('window', int(window.winId()))
            client.set_input_focus(X.RevertToParent, X.CurrentTime);x.sync();QTest.qWait(200)
            subprocess.run(['fcitx5-remote','-s','natsc'], check=True)
            subprocess.run(['fcitx5-remote','-o'], check=True)
            QTest.qWait(300)
            def key(name):
                code = x.keysym_to_keycode(XK.string_to_keysym(name));assert code
                xtest.fake_input(x, X.KeyPress, code);xtest.fake_input(x, X.KeyRelease, code)
                x.sync();QTest.qWait(90)
            def type_reading():
                entry.clear()
                for letter in 'koushou':key(letter)
                QTest.qWait(300)
                assert entry.preedit and not entry.text(), 'No actual Fcitx preedit'
                key('space');key('space');key('Down');QTest.qWait(400)
            def classic_windows():
                return [w for w in x.screen().root.query_tree().children
                        if w.get_attributes().map_state == X.IsViewable
                        and 'fcitx' in ((w.get_wm_name() or '') + ' '.join(w.get_wm_class() or ())).lower()
                        and w.get_geometry().height > 30]
            def setting(section, name, enabled, addon):
                target = Path(os.environ['XDG_CONFIG_HOME'])/'natsc/ui.ini'
                config = configparser.ConfigParser(interpolation=None)
                config.optionxform = str
                config.read(target)
                if not config.has_section(section):config.add_section(section)
                config.set(section, name, 'true' if enabled else 'false')
                with target.open('w') as stream:config.write(stream, space_around_delimiters=False)
                bus.call_sync('org.fcitx.Fcitx5', '/controller', 'org.fcitx.Fcitx.Controller1',
                    'ReloadAddonConfig', GLib.Variant('(s)', (addon,)), None,
                    Gio.DBusCallFlags.NONE, 1000, None)
                QTest.qWait(150)
            def assert_sni_alive():
                def live_items():
                    items = set()
                    for sender, arg in sni_items:
                        svc = sender if arg.startswith('/') else arg.split('/', 1)[0]
                        obj = arg if arg.startswith('/') else '/StatusNotifierItem'
                        if not owner(svc):
                            continue
                        try:
                            sni_id = bus.call_sync(svc, obj, 'org.freedesktop.DBus.Properties', 'Get',
                                GLib.Variant('(ss)', ('org.kde.StatusNotifierItem', 'Id')),
                                None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
                        except GLib.Error:
                            continue
                        if sni_id == 'Fcitx':
                            items.add(svc)
                    return items
                for _ in range(4):
                    while GLib.MainContext.default().pending():
                        GLib.MainContext.default().iteration(False)
                    QTest.qWait(50)
                live = set()
                for _ in range(40):
                    while GLib.MainContext.default().pending():
                        GLib.MainContext.default().iteration(False)
                    live = live_items()
                    if len(live) == 1:
                        break
                    QTest.qWait(50)
                assert len(live) == 1, f'Expected 1 live Fcitx SNI item, got {sorted(live)} (raw={sni_items})'
            assert_sni_alive()
            def panel_window(pid):
                atom=x.intern_atom('_NET_WM_PID')
                matches=[]
                for w in x.screen().root.query_tree().children:
                    prop=w.get_full_property(atom,X.AnyPropertyType)
                    if prop and prop.value[0]==pid and w.get_attributes().map_state==X.IsViewable:
                        matches.append(w)
                assert len(matches)==1, f'Expected one panel; got {len(matches)}'
                return matches[0]
            if os.environ.get('NATSC_TEST_CLIENT_PANEL'):
                client_path, _ = bus.call_sync('org.fcitx.Fcitx5', '/org/freedesktop/portal/inputmethod',
                    'org.fcitx.Fcitx.InputMethod1', 'CreateInputContext',
                    GLib.Variant('(a(ss))', ([('program', 'natsc-client-panel-test'), ('display', 'x11:' + os.environ['DISPLAY'])],)), None,
                    Gio.DBusCallFlags.NONE, 3000, None).unpack()
                updates = []
                subscription = bus.signal_subscribe('org.fcitx.Fcitx5', 'org.fcitx.Fcitx.InputContext1',
                    'UpdateClientSideUI', client_path, None, Gio.DBusSignalFlags.NONE,
                    lambda _c, _s, _p, _i, _n, parameters, _d: updates.append(parameters.unpack()), None)
                def client_call(method, signature=None, values=()):
                    return bus.call_sync('org.fcitx.Fcitx5', client_path, 'org.fcitx.Fcitx.InputContext1',
                        method, GLib.Variant(signature, values) if signature else None, None,
                        Gio.DBusCallFlags.NONE, 3000, None)
                try:
                    client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4) | (1 << 39),))
                    client_call('FocusIn')
                    subprocess.run(['fcitx5-remote', '-s', 'natsc'], check=True)
                    subprocess.run(['fcitx5-remote', '-o'], check=True)
                    for index, symbol in enumerate(list('koushou') + ['space', 'space']):
                        client_call('ProcessKeyEvent', '(uuubu)', (XK.string_to_keysym(symbol), 0, 0, False, 0))
                        client_call('SetCursorRect', '(iiii)', (300 + index, 300, 1, 24))
                        QTest.qWait(100)
                    for _ in range(30):
                        while GLib.MainContext.default().pending():GLib.MainContext.default().iteration(False)
                        if any(update[4] for update in updates):break
                        QTest.qWait(30)
                    assert any(update[4] for update in updates), 'Client did not receive its candidate list'
                    state = json.loads(bus.call_sync('org.natsc.CandidatePanel.Instance', '/org/natsc/CandidatePanel',
                        'org.natsc.CandidatePanel', 'Status', None, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0])
                    assert not state['visible'], 'Qt Quick duplicated the client-rendered candidate list'
                    client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4),))
                    client_call('ProcessKeyEvent', '(uuubu)', (XK.XK_space, 0, 0, False, 0))
                    client_call('SetCursorRect', '(iiii)', (350, 300, 1, 24))
                    QTest.qWait(150)
                    panel_window(panel.pid)
                    def panel_state():
                        return json.loads(bus.call_sync('org.natsc.CandidatePanel.Instance', '/org/natsc/CandidatePanel',
                            'org.natsc.CandidatePanel', 'Status', None, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0])
                    # A short excursion and return must not become visible.
                    initial = panel_state()
                    client_call('SetCursorRect', '(iiii)', (550, 300, 1, 24))
                    QTest.qWait(20)
                    assert panel_state()['x'] == initial['x'], 'Cursor motion was not delayed'
                    client_call('SetCursorRect', '(iiii)', (350, 300, 1, 24))
                    QTest.qWait(100)
                    assert panel_state()['x'] == initial['x'], 'Short cursor oscillation became visible'
                    # Preedit tail updates stay at the leftmost position; line moves re-anchor.
                    origin_x, origin_y = initial['x'], 300
                    for caret_x, caret_y in [(350, 300), (550, 300), (250, 300), (250, 320)]:
                        client_call('SetCursorRect', '(iiii)', (caret_x, caret_y, 1, 24))
                        QTest.qWait(150)
                        state = json.loads(bus.call_sync('org.natsc.CandidatePanel.Instance', '/org/natsc/CandidatePanel',
                            'org.natsc.CandidatePanel', 'Status', None, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0])
                        assert state['visible'], 'Cursor update hid the candidate popup'
                        origin_x = min(origin_x, caret_x) if caret_y == origin_y else caret_x
                        origin_y = caret_y
                        assert (state['x'], state['y']) == (origin_x, caret_y + 28), state
                    # The installed preference is picked up without restarting the renderer.
                    sys.path.insert(0, str(ROOT / 'candidate-ui'))
                    from appearance import save_appearance
                    save_appearance(0.85, 232, move_delay=300)
                    QTest.qWait(1200)
                    client_call('SetCursorRect', '(iiii)', (600, 300, 1, 24))
                    QTest.qWait(120)
                    assert panel_state()['x'] == 250, 'Configured delay was ignored'
                    QTest.qWait(250)
                    assert panel_state()['x'] == 600, 'Configured delay did not settle'
                    save_appearance(0.85, 232, move_delay=0)
                    QTest.qWait(1200)
                    client_call('SetCursorRect', '(iiii)', (300, 300, 1, 24))
                    QTest.qWait(30)
                    assert panel_state()['x'] == 300, 'Zero delay did not apply immediately'
                    # Returning to the start after wrapping must not cover any observed row.
                    for caret_y in (340, 300):
                        client_call('SetCursorRect', '(iiii)', (300, caret_y, 1, 24))
                        QTest.qWait(120)
                        state = panel_state()
                        assert state['visible'], state
                        assert state['y'] >= 368 or state['y'] + state['height'] <= 296, state
                    # Near the lower edge, shrink above the whole composition instead of clamping over it.
                    client_call('SetCursorRect', '(iiii)', (300, 700, 1, 24))
                    QTest.qWait(150)
                    state = panel_state()
                    assert state['visible'] and state['y'] + state['height'] <= 296, state
                    assert panel_state()['composition_anchor'], 'No preedit to test navigation release'
                    client_call('ProcessKeyEvent', '(uuubu)', (XK.XK_Left, 0, 0, False, 0))
                    client_call('SetCursorRect', '(iiii)', (650, 300, 1, 24))
                    QTest.qWait(150)
                    state = panel_state()
                    assert not state['composition_anchor'], 'Explicit navigation kept the anchor'
                    if state['visible']:
                        assert state['x'] == 650, state
                    client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4) | (1 << 39),))
                    client_call('SetCursorRect', '(iiii)', (360, 300, 1, 24))
                    QTest.qWait(150)
                    state = json.loads(bus.call_sync('org.natsc.CandidatePanel.Instance', '/org/natsc/CandidatePanel',
                        'org.natsc.CandidatePanel', 'Status', None, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0])
                    assert not state['visible'], 'Switching to client rendering left the Qt Quick window open'
                    def compose_with(flags, im='natsc'):
                        client_call('FocusOut')
                        client_call('SetCapability', '(t)', (flags,))
                        client_call('FocusIn')
                        subprocess.run(['fcitx5-remote', '-s', im], check=True)
                        subprocess.run(['fcitx5-remote', '-o'], check=True)
                        for symbol in list('koushou') + ['space', 'space']:
                            client_call('ProcessKeyEvent', '(uuubu)', (XK.string_to_keysym(symbol), 0, 0, False, 0))
                        client_call('SetCursorRect', '(iiii)', (360, 300, 1, 24))
                        QTest.qWait(150)
                    for label, flag in (('Password', 1 << 3), ('Sensitive', 1 << 36)):
                        compose_with((1 << 1) | (1 << 4) | flag)
                        assert not panel_state()['visible'], f'{label} capability showed Qt Quick panel'
                        assert not classic_windows(), f'{label} capability opened Classic UI'
                        compose_with((1 << 1) | (1 << 4))
                        assert panel_state()['visible'], f'Expected Qt Quick panel before mid-composition {label} toggle'
                        client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4) | flag,))
                        QTest.qWait(150)
                        assert not panel_state()['visible'], f'Mid-composition {label} left Qt Quick panel open'
                        assert not classic_windows(), f'Mid-composition {label} opened Classic UI'
                    client_call('FocusOut')
                    client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4),))
                    client_call('FocusIn')
                    subprocess.run(['fcitx5-remote', '-s', 'natsc-classic-test'], check=True)
                    for symbol in list('koushou') + ['space', 'space']:
                        client_call('ProcessKeyEvent', '(uuubu)', (XK.string_to_keysym(symbol), 0, 0, False, 0))
                    client_call('SetCursorRect', '(iiii)', (370, 300, 1, 24))
                    QTest.qWait(150)
                    assert classic_windows(), 'No standard fallback panel before focus/capability switch'
                    client_call('FocusOut')
                    QTest.qWait(150)
                    assert not classic_windows(), 'FocusOut left the standard fallback panel open'
                    client_call('FocusIn')
                    for symbol in list('koushou') + ['space', 'space']:
                        client_call('ProcessKeyEvent', '(uuubu)', (XK.string_to_keysym(symbol), 0, 0, False, 0))
                    client_call('SetCursorRect', '(iiii)', (370, 300, 1, 24))
                    QTest.qWait(150)
                    assert classic_windows(), 'No standard fallback panel before capability switch'
                    client_call('SetCapability', '(t)', ((1 << 1) | (1 << 4) | (1 << 39),))
                    client_call('SetCursorRect', '(iiii)', (380, 300, 1, 24))
                    QTest.qWait(150)
                    assert not classic_windows(), 'Switching to client rendering left the standard fallback open'
                finally:
                    client_call('FocusOut');client_call('DestroyIC')
                    bus.signal_unsubscribe(subscription)
                entry.setFocus();client.set_input_focus(X.RevertToParent, X.CurrentTime);x.sync();QTest.qWait(200)
                print('PASS client-rendered candidates do not also open a Qt Quick window', flush=True)
                return
            type_reading()
            popup=panel_window(panel.pid)
            shot=app.primaryScreen().grabWindow(popup.id)
            assert shot.save(str(out/'candidates.png'))
            image=shot.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            assert bytes(image.constBits()).count(bytes.fromhex('2f6fa6ff'))>100,'Qt Quick selection was not painted'
            assert window.grab().save(str(out/'preedit.png'))
            # Check the requested minimum and maximum against the actual native popup.
            sys.path.insert(0, str(ROOT / 'candidate-ui'))
            from appearance import save_scale
            for factor, label in [(0.25, '25'), (1.4, '140')]:
                save_scale(factor);QTest.qWait(1300)
                scaled=app.primaryScreen().grabWindow(popup.id)
                assert abs(scaled.width()-shot.width()/0.85*factor)<3, 'Live display scale did not apply'
                assert scaled.save(str(out/f'candidates-scale-{label}.png'))
            save_scale(0.85);QTest.qWait(1300)
            # Real page controls reach the engine, then return to the initial conversion.
            geo=popup.get_geometry()
            xtest.fake_input(x,X.MotionNotify,x=geo.x+geo.width-38,y=geo.y+geo.height-23)
            xtest.fake_input(x,X.ButtonPress,1);xtest.fake_input(x,X.ButtonRelease,1);x.sync();QTest.qWait(400)
            second=app.primaryScreen().grabWindow(popup.id)
            assert second.toImage()!=shot.toImage(), 'Page button did not change actual candidates'
            assert second.save(str(out/'candidates-page2.png'))
            key('Escape');key('Escape');type_reading()
            image=app.primaryScreen().grabWindow(popup.id).toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            # Click a different real row; the original input focus must remain intact.
            selected=entry.preedit
            pixels=[]
            for py in range(image.height()):
                if image.pixelColor(15,py).name()=='#2f6fa6':pixels.append(py)
            assert pixels, 'No selected row to click'
            before=x.get_input_focus().focus.id
            geo=popup.get_geometry()
            xtest.fake_input(x,X.MotionNotify,x=geo.x+70,y=geo.y+pixels[len(pixels)//2]-round(88*0.85));x.sync()
            xtest.fake_input(x,X.ButtonPress,1);xtest.fake_input(x,X.ButtonRelease,1);x.sync();QTest.qWait(500)
            assert x.get_input_focus().focus.id==before,'Panel stole keyboard focus'
            assert not entry.text() and entry.preedit and entry.preedit != selected, 'Mouse did not select a different candidate'
            selected = entry.preedit
            key('Return');QTest.qWait(100)
            assert entry.text()==selected, 'Selected candidate did not commit on Enter'
            assert popup.get_attributes().map_state!=X.IsViewable,'Popup remained after commit'
            print('PASS real candidate rendering, mouse selection/Enter commit and focus retention',flush=True)
            subprocess.run(['fcitx5-remote', '-s', 'natsc-classic-test'], check=True)
            type_reading()
            assert classic_windows(), 'No Classic UI for the fallback input method'
            key('Escape');key('Escape')
            subprocess.run(['fcitx5-remote', '-s', 'natsc'], check=True)
            type_reading();panel_window(panel.pid)
            assert not classic_windows(), 'Classic UI remained visible alongside Qt Quick'
            key('Escape');key('Escape')
            assert_sni_alive()
            print('PASS fallback-to-Qt transition displays only one candidate window', flush=True)
            # Latin uses the same real renderer; its candidates commit immediately.
            for language, prefix in [('en', 'hel'), ('fr', 'bon'), ('de', 'gut'), ('hu', 'sze')]:
                subprocess.run(['fcitx5-remote', '-s', 'natsc-latin-' + language], check=True)
                entry.clear()
                for letter in prefix:key(letter)
                QTest.qWait(250)
                popup = panel_window(panel.pid)
                assert entry.preedit == prefix and not entry.text(), 'Latin preedit missing: ' + language
                shot = app.primaryScreen().grabWindow(popup.id)
                assert shot.save(str(ROOT / 'build' / ('latin-quick-' + language + '.png')))
                image = shot.toImage()
                rows = [py for py in range(image.height()) if image.pixelColor(15, py).name() == '#2f6fa6']
                assert rows, 'No Latin candidate painted: ' + language
                before = x.get_input_focus().focus.id
                geo = popup.get_geometry()
                xtest.fake_input(x, X.MotionNotify, x=geo.x+70, y=geo.y+rows[len(rows)//2])
                xtest.fake_input(x, X.ButtonPress, 1);xtest.fake_input(x, X.ButtonRelease, 1)
                x.sync();QTest.qWait(250)
                assert x.get_input_focus().focus.id == before, 'Latin popup stole focus'
                assert entry.text().casefold().startswith(prefix) and entry.text().endswith(' '), 'Latin click did not commit: ' + language
                key('Escape');entry.clear()
                for letter in prefix:key(letter)
                key('Tab')
                assert entry.text().casefold().startswith(prefix) and entry.text().endswith(' '), 'Latin Tab did not commit: ' + language
                key('Escape');entry.clear()
                with sqlite3.connect('file:' + str(ROOT / 'build/lexical/share/fcitx5/natsc-latin' / (language + '.sqlite3')) + '?mode=ro', uri=True) as database:
                    context, expected = database.execute("SELECT n.context,w.display FROM ngrams n JOIN words w ON w.word=n.word WHERE n.context NOT LIKE '% %' AND n.context NOT GLOB '*[^a-z]*' AND length(n.context)>2 ORDER BY n.count DESC,n.word LIMIT 1").fetchone()
                for letter in context:key(letter)
                key('space');QTest.qWait(150)
                popup = panel_window(panel.pid)
                key('Tab')
                expected_text = context + ' ' + expected + ' '
                assert entry.text() == expected_text, f'Latin next-word prediction mismatch: {language}: {entry.text()!r}, expected {expected_text!r}'
                key('Escape');QTest.qWait(100)
                assert popup.get_attributes().map_state != X.IsViewable, 'Latin popup remained after Escape'
            print('PASS four Latin languages: Qt Quick rendering, click/Tab commit, next-word prediction and Escape', flush=True)
            subprocess.run(['fcitx5-remote', '-s', 'natsc-latin-en'], check=True)
            entry.clear()
            for letter in 'hel':key(letter)
            assert entry.preedit == 'hel'
            def completion(enabled):
                setting('Latin_en', 'Enabled', enabled, 'natsclatin')
            completion(False)
            assert entry.text() == 'hel' and not entry.preedit, 'Disabling lost the unfinished word'
            for letter in 'lo':key(letter)
            assert entry.text() == 'hello' and not entry.preedit, 'Disabled completion intercepted input'
            assert popup.get_attributes().map_state != X.IsViewable, 'Disabled completion kept its popup'
            completion(True)
            entry.clear()
            for letter in 'hel':key(letter)
            assert entry.preedit == 'hel' and not entry.text(), f'Enabling did not resume completion: {entry.preedit!r} / {entry.text()!r}'
            key('Escape')
            print('PASS live D-Bus completion toggle: flush, plain input, popup hide and resume', flush=True)
            subprocess.run(['fcitx5-remote', '-s', 'natsc'], check=True)
            for quick in (False, True):
                setting('Candidate', 'QtQuick', quick, 'natscquick')
                current = bus.call_sync('org.fcitx.Fcitx5', '/controller', 'org.fcitx.Fcitx.Controller1',
                    'CurrentUI', None, None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
                assert current == ('natscquick' if quick else 'classicui'), current
                key('Escape');key('Escape');type_reading()
                if quick:
                    panel_window(panel.pid)
                    assert not classic_windows(), 'Classic UI was not hidden after choosing Qt Quick'
                else:
                    assert classic_windows(), 'Classic UI did not show after choosing the standard design'
                    assert popup.get_attributes().map_state != X.IsViewable, 'Qt Quick stayed visible with Classic UI'
                key('Escape');key('Escape')
                assert_sni_alive()
            print('PASS candidate design switching: one window for each design', flush=True)
            type_reading();selected=entry.preedit;key('Return');QTest.qWait(100)
            assert entry.text()==selected,'Keyboard commit mismatch'
            stop(fcitx)
            fcitx=subprocess.Popen(['fcitx5','--disable=all','--enable=natsc,natsclatin,spell,natscquick,classicui,notificationitem,xcb,dbus,dbusfrontend,keyboard','--keep'],stdout=log,stderr=log)
            QTest.qWait(1800)
            subprocess.run(['fcitx5-remote','-s','natsc'],check=True)
            subprocess.run(['fcitx5-remote','-o'],check=True)
            type_reading();panel_window(panel.pid)
            assert_sni_alive()
            print('PASS Fcitx restart reconnects to the running renderer',flush=True)
            key('Escape');key('Escape');QTest.qWait(200)
            assert popup.get_attributes().map_state!=X.IsViewable,'Popup remained after cancellation'
            type_reading()
            other=QWidget();other.show();QTest.qWait(100)
            x.create_resource_object('window',int(other.winId())).set_input_focus(X.RevertToParent,X.CurrentTime)
            x.sync();QTest.qWait(300)
            assert popup.get_attributes().map_state!=X.IsViewable,'Popup remained on focus loss'
            other.close();client.set_input_focus(X.RevertToParent,X.CurrentTime);x.sync();QTest.qWait(200)
            key('Escape');key('Escape')
            stop(panel);panel=None;QTest.qWait(400)
            assert not owner('org.natsc.CandidatePanel')
            type_reading()
            found=[]
            for w in x.screen().root.query_tree().children:
                if w.get_attributes().map_state==X.IsViewable and 'fcitx' in ((w.get_wm_name() or '')+' '.join(w.get_wm_class() or ())).lower():
                    if w.get_geometry().height>30:found.append(w)
            assert found,'No Classic UI fallback after renderer stopped'
            assert app.primaryScreen().grabWindow(found[-1].id).save(str(out/'fallback-classicui.png'))
            assert_sni_alive()
            key('Return')
            print('PASS keyboard commit, cancel, focus-loss hide, renderer-exit Classic UI fallback',flush=True)
            from panel import XML, SERVICE, PATH, frame_message
            probe = {'revision': 0, 'statuses': []}
            def probe_method(_c, _s, _p, _i, name, parameters, invocation):
                if name == 'Update':
                    probe['revision'] = parameters.unpack()[-1]
                elif name == 'NativeStatus':
                    probe['statuses'].append(parameters.unpack()[0])
                elif name == 'Status':
                    invocation.return_value(GLib.Variant('(s)', ('{}',)))
                    return
                invocation.return_value(None)
            probe_reg = bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], probe_method, None, None)
            try:
                assert bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                    'RequestName', GLib.Variant('(su)', (SERVICE, 4)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0] == 1
                tiny = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                tiny.fill(0xff1c2530)
                def send_frame(rev):
                    before = len(probe['statuses'])
                    bus.send_message(frame_message('org.fcitx.Fcitx5', tiny, rev), Gio.DBusSendMessageFlags.NONE)
                    bus.flush_sync(None)
                    for _ in range(50):
                        while GLib.MainContext.default().pending():
                            GLib.MainContext.default().iteration(False)
                        if len(probe['statuses']) > before:
                            return probe['statuses'][-1]
                        QTest.qWait(20)
                    raise AssertionError('Timed out waiting for NativeStatus')
                QTest.qWait(150)
                assert send_frame(0) == 'no-focused-context'
                type_reading()
                for _ in range(50):
                    while GLib.MainContext.default().pending():
                        GLib.MainContext.default().iteration(False)
                    if probe['revision']:
                        break
                    QTest.qWait(20)
                assert probe['revision'] > 0
                stale = send_frame(probe['revision'] + 1)
                assert stale == f"stale-frame:{probe['revision'] + 1}/{probe['revision']}", stale
                assert send_frame(probe['revision']) == 'non-wayland-frontend'
                key('Escape');key('Escape')
                print('PASS Frame D-Bus error statuses (no-focused-context, stale-frame, non-wayland-frontend)', flush=True)
            finally:
                bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                    'ReleaseName', GLib.Variant('(s)', (SERVICE,)), None, Gio.DBusCallFlags.NONE, 3000, None)
                bus.unregister_object(probe_reg)
            window.close()
        finally:
            if panel:stop(panel)
            stop(fcitx)
            try:
                bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                    'ReleaseName', GLib.Variant('(s)', ('org.kde.StatusNotifierWatcher',)), None, Gio.DBusCallFlags.NONE, 1000, None)
                bus.unregister_object(sni_reg)
            except Exception:
                pass
            x.close()


def system_fcitx5_addon_dir():
    try:
        libdir = subprocess.check_output(['pkg-config', '--variable=libdir', 'Fcitx5Core'], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        libdir = ''
    return f'{libdir}/fcitx5' if libdir else '/usr/lib/fcitx5'


def capture(client_panel=False, shortcuts=False):
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='live-quick-',dir=ROOT/'build') as temp:
        p=Path(temp);(p/'runtime').mkdir(mode=0o700)
        config=p/'config/fcitx5';config.mkdir(parents=True)
        (p/'config/natsc').mkdir()
        (p/'config/natsc/ui.ini').write_text(''.join(f'[Latin_{code}]\nEnabled=true\n' for code in ('en','fr','de','hu')))
        (config/'profile').write_text('[Groups/0]\nName=Default\nDefault Layout=us\nDefaultIM=natsc\n\n[Groups/0/Items/0]\nName=keyboard-us\n\n[Groups/0/Items/1]\nName=natsc\n\n[GroupOrder]\n0=Default\n')
        with (config/'profile').open('a') as profile:
            for index, language in enumerate(('en', 'fr', 'de', 'hu'), 2):
                profile.write(f'\n[Groups/0/Items/{index}]\nName=natsc-latin-{language}\n')
            profile.write('\n[Groups/0/Items/6]\nName=natsc-classic-test\n')
        fallback = p/'data/fcitx5/inputmethod/natsc-classic-test.conf'
        fallback.parent.mkdir(parents=True)
        fallback.write_text('[InputMethod]\nName=Natsc fallback test\nLangCode=ja\nAddon=natsc\n')
        addon=p/'data/fcitx5/addon';addon.mkdir(parents=True)
        shutil.copyfile(ROOT/'candidate-ui/natscquick.conf',addon/'natscquick.conf')
        env={**os.environ,'XDG_CONFIG_HOME':str(p/'config'),'XDG_DATA_HOME':str(p/'data'),
             'XDG_CACHE_HOME':str(p/'cache'),'XDG_STATE_HOME':str(p/'state'),'XDG_RUNTIME_DIR':str(p/'runtime'),
             'XDG_DATA_DIRS':str(ROOT/'build/smoke/share')+':'+str(ROOT/'build/lexical/share')+':/usr/share',
             'FCITX_ADDON_DIRS':str(ROOT/'build/candidate-ui')+':'+str(ROOT/'build/smoke/addon')+':'+str(ROOT/'build/lexical/addon')+':'+system_fcitx5_addon_dir(),
             'QT_QPA_PLATFORM':'xcb','QT_QUICK_BACKEND':'software','QT_QPA_PLATFORMTHEME':'','QT_IM_MODULE':'fcitx',
             'XDG_SESSION_TYPE':'x11'}
        if shortcuts:
            env['NATSC_TEST_SHORTCUTS'] = '1'
        if client_panel:
            env.update(NATSC_TEST_CLIENT_PANEL='1', FCITX_X11_USE_CLIENT_SIDE_UI='1')
        for key in ('DISPLAY','WAYLAND_DISPLAY','WAYLAND_SOCKET'):env.pop(key,None)
        r,w=os.pipe()
        xvfb=shutil.which('Xvfb') or str(ROOT/'build/test-tools/usr/bin/Xvfb')
        server=subprocess.Popen([xvfb,'-displayfd',str(w),'-screen','0','1280x800x24','-nolisten','tcp','-ac'],pass_fds=(w,),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        os.close(w)
        try:
            assert select.select([r],[],[],5)[0],'Xvfb timeout'
            number=os.read(r,32).decode().strip();assert number.isdecimal(),'Xvfb failed'
            env['DISPLAY']=':'+number
            with (ROOT/'build/live-quick-test.log').open('w') as log:
                child=subprocess.Popen(['dbus-run-session','--',sys.executable,__file__,'--session'],env=env,stdout=log,stderr=log,start_new_session=True)
                try:
                    code=child.wait(timeout=90)
                    assert code==0,(ROOT/'build/live-quick-test.log').read_text()
                    assert 'NotificationItem::disable called without enable.' not in (ROOT/'build/quick-fcitx.log').read_text(), (ROOT/'build/quick-fcitx.log').read_text()
                finally:
                    try:os.killpg(child.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:os.killpg(child.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        child.wait()
            print('\n'.join(line for line in (ROOT/'build/live-quick-test.log').read_text().splitlines() if line.startswith('PASS')))
        finally:
            os.close(r);stop(server)


if __name__=='__main__':
    if '--session' in sys.argv:
        session()
    else:
        capture()
        capture(client_panel=True)
