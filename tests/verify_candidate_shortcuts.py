"""Exercise addon shortcut ownership on a private Fcitx bus with a recording renderer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'candidate-ui'))


def renderer():
    from gi.repository import Gio, GLib
    from panel import XML, SERVICE, PATH
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    state = {'revision': 0, 'scrolls': []}
    xml = XML.replace('<method name="Status">', '<method name="TestCapability"><arg type="b" direction="in"/><arg type="i" direction="in"/></method><method name="Status">')
    def method(connection, sender, path, interface, name, parameters, invocation):
        values = parameters.unpack()
        if name == 'Update':
            state['revision'] = values[-1]
        elif name == 'ScrollDescription':
            state['scrolls'].append(values)
        elif name == 'TestCapability':
            bus.emit_signal('org.fcitx.Fcitx5', PATH, SERVICE, 'DescriptionState',
                GLib.Variant('(bu)', (values[0], (state['revision'] + values[1]) % 2**32)))
            bus.flush_sync(None)
        elif name == 'Status':
            invocation.return_value(GLib.Variant('(s)', (json.dumps(state),)))
            return
        invocation.return_value(None)
    bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], method, None, None)
    Gio.bus_own_name_on_connection(bus, SERVICE, Gio.BusNameOwnerFlags.NONE, None, None)
    GLib.MainLoop().run()


def session():
    from gi.repository import Gio, GLib
    from panel import SERVICE, PATH
    from verify_quick_panel import stop
    assert str(ROOT / 'build') in os.environ['XDG_CONFIG_HOME']
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def call(destination, path, interface, method, signature=None, values=()):
        return bus.call_sync(destination, path, interface, method,
            GLib.Variant(signature, values) if signature else None, None,
            Gio.DBusCallFlags.NONE, 3000, None).unpack()
    def wait_owner(name):
        for _ in range(100):
            if call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner', '(s)', (name,))[0]:
                return
            time.sleep(.05)
        raise AssertionError('No owner: ' + name)
    with (ROOT / 'build/shortcut-fcitx.log').open('w') as log:
        fcitx = subprocess.Popen(['fcitx5', '--disable=all', '--enable=natsc,natscquick,classicui,xcb,dbus,dbusfrontend,keyboard', '--keep'], stdout=log, stderr=log)
        panel = None
        try:
            wait_owner('org.fcitx.Fcitx5')
            panel = subprocess.Popen([sys.executable, __file__, '--renderer'], stdout=log, stderr=log)
            wait_owner(SERVICE)
            context, _ = call('org.fcitx.Fcitx5', '/org/freedesktop/portal/inputmethod', 'org.fcitx.Fcitx.InputMethod1', 'CreateInputContext', '(a(ss))', ([('program', 'natsc-shortcut-test'), ('display', 'x11:' + os.environ['DISPLAY'])],))
            def client(method, signature=None, values=()):
                return call('org.fcitx.Fcitx5', context, 'org.fcitx.Fcitx.InputContext1', method, signature, values)
            def key(symbol, modifiers=0, release=False):
                result = client('ProcessKeyEvent', '(uuubu)', (symbol, 0, modifiers, release, 0))[0]
                time.sleep(.03)
                return result
            def status():
                return json.loads(call(SERVICE, PATH, SERVICE, 'Status')[0])
            def capability(enabled, offset=0):
                call(SERVICE, PATH, SERVICE, 'TestCapability', '(bi)', (enabled, offset))
                time.sleep(.05)
            client('SetCapability', '(t)', ((1 << 1) | (1 << 4) | (1 << 38),))
            client('FocusIn')
            subprocess.run(['fcitx5-remote', '-s', 'natsc'], check=True)
            subprocess.run(['fcitx5-remote', '-o'], check=True)
            for symbol in map(ord, 'koushou'): key(symbol)
            key(32); key(32)
            for _ in range(50):
                if status()['revision']: break
                time.sleep(.05)
            assert status()['revision'], 'No real candidate update'
            up, down, ctrl_alt, repeat = 0xff55, 0xff56, 4 | 8, 1 << 31
            def press(symbol, modifiers):
                result = key(symbol, modifiers)
                key(symbol, modifiers, True)
                return result
            # Mozc may itself accept these keys; assert no addon command instead of ProcessKeyEvent's aggregate result.
            capability(False)
            press(down, ctrl_alt)
            assert not status()['scrolls']
            capability(True, -1)
            press(down, ctrl_alt)
            assert not status()['scrolls'], 'Stale capability scrolled description'
            capability(True)
            for modifiers in (0, 4, 8, ctrl_alt | 1):
                press(down, modifiers)
            assert not status()['scrolls'], 'Normal IME keys scrolled description'
            # Candidate navigation above changes revision; advertise current capability again.
            capability(True)
            assert key(down, ctrl_alt)
            assert key(down, 0, True), 'Consumed press release leaked when modifiers released first'
            assert status()['scrolls'][-1] == [1, status()['revision']]
            assert press(up, ctrl_alt)
            assert status()['scrolls'][-1] == [-1, status()['revision']]
            # First press owns the whole held key, even if capability changes mid-repeat.
            capability(False)
            key(down, ctrl_alt)
            capability(True)
            before = len(status()['scrolls'])
            key(down, ctrl_alt | repeat)
            key(down, ctrl_alt, True)
            assert len(status()['scrolls']) == before
            assert key(down, ctrl_alt)
            capability(False)
            assert key(down, ctrl_alt | repeat), 'Consumed repeat leaked after capability cleared'
            assert key(down, ctrl_alt, True)
            assert len(status()['scrolls']) == before + 1
            capability(True)
            before = len(status()['scrolls'])
            key(down, ctrl_alt | repeat)
            key(down, ctrl_alt, True)
            assert len(status()['scrolls']) == before, 'Orphan repeat captured without press'
            capability(True)
            client('FocusOut')
            before = len(status()['scrolls'])
            press(down, ctrl_alt)
            assert len(status()['scrolls']) == before, 'Focus loss scrolled old candidate'
            client('DestroyIC')
            print('PASS addon shortcut gating, exact modifiers, stale revision, paired releases, held-key ownership, focus loss', flush=True)
        finally:
            if panel: stop(panel)
            stop(fcitx)


if __name__ == '__main__':
    if '--renderer' in sys.argv:
        renderer()
    else:
        from verify_quick_panel import capture
        capture(shortcuts=True)
