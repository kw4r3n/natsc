#!/usr/bin/env python3
"""Focus-free Qt Quick frontend for the natscquick Fcitx UI addon."""
import json
import math
import os
from pathlib import Path
import signal
import tempfile

from gi.repository import Gio, GLib
from appearance import (
    config_stamp, read_appearance, read_scale, read_candidate_width,
    read_description_width, read_move_delay, japanese_ui,
)
from offscreen_scene import OffscreenScene
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QUrl, Qt, QPoint
from PySide6.QtGui import QGuiApplication, QFontMetrics
from PySide6.QtQuick import QQuickView, QQuickWindow, QSGRendererInterface

SERVICE = 'org.natsc.CandidatePanel'
PATH = '/org/natsc/CandidatePanel'
XML = '''<node><interface name="org.natsc.CandidatePanel">
<method name="Spot"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="in"/><arg type="d" direction="in"/></method>
<method name="Update"><arg type="as" direction="in"/><arg type="as" direction="in"/><arg type="as" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="in"/></method>
<method name="ScrollDescription"><arg type="i" direction="in"/><arg type="u" direction="in"/></method>
<method name="Hide"/>
<method name="ResetAnchor"/>
<method name="Composition"><arg type="b" direction="in"/></method>
<method name="NativeStatus"><arg type="s" direction="in"/></method>
<method name="Native"><arg type="b" direction="in"/></method>
<method name="Pointer"><arg type="i" direction="in"/><arg type="d" direction="in"/><arg type="d" direction="in"/><arg type="u" direction="in"/></method>
<method name="Status"><arg type="s" direction="out"/></method>
<method name="ActiveWindow"><arg type="s" direction="in"/></method>
<signal name="DescriptionState"><arg type="b"/><arg type="u"/></signal>
<signal name="Choose"><arg type="i"/><arg type="u"/></signal>
<signal name="Page"><arg type="i"/><arg type="u"/></signal>
</interface></node>'''


def popup_position(rect, size, bounds):
    """Keep the whole popup in the work area, preferring below the caret."""
    x, y, width, height = rect
    panel_width, panel_height = size
    left, top, available_width, available_height = bounds
    x = max(left, min(x, left + available_width - panel_width))
    below = y + max(height, 0) + 4
    if below + panel_height > top + available_height:
        below = y - panel_height - 4
    return round(x), round(max(top, min(below, top + available_height - panel_height)))


class CompositionOrigin:
    """Estimate the preedit start from the leftmost caret on the current row."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.origin = self.row = self.top = self.bottom = None

    def position(self, x, y, height=0):
        # shortcut: caret positions approximate the start; use client-provided start geometry when available.
        if self.origin is None or y != self.row:
            self.origin = x
        else:
            self.origin = min(self.origin, x)
        self.row = y
        self.top = y if self.top is None else min(self.top, y)
        self.bottom = y + height if self.bottom is None else max(self.bottom, y + height)
        return self.origin


def frame_message(destination, image, revision):
    view = memoryview(image.constBits())
    fd = os.memfd_create('natsc-candidate-frame', os.MFD_CLOEXEC)
    try:
        written = 0
        while written < len(view):
            count = os.write(fd, view[written:])
            if count <= 0:
                raise OSError('Failed to write candidate frame to memfd')
            written += count
        os.lseek(fd, 0, os.SEEK_SET)
        fd_list = Gio.UnixFDList.new()
        idx = fd_list.append(fd)
    finally:
        os.close(fd)
    msg = Gio.DBusMessage.new_signal(PATH, SERVICE, 'Frame')
    if destination:
        msg.set_destination(destination)
    msg.set_unix_fd_list(fd_list)
    msg.set_body(GLib.Variant('(iiiuh)', (image.width(), image.height(), image.bytesPerLine(), revision, idx)))
    return msg


class PanelModel(QObject):
    changed = Signal()
    updated = Signal()
    scrollDescriptionRequested = Signal(int)

    def __init__(self, bus, destination=None):
        super().__init__()
        self.bus = bus
        self.destination = destination
        self.japanese = japanese_ui()
        self.words, self.numbers, self.notes = [], [], []
        self.cursor = -1
        self.previous = self.next = False
        self.header = self.footer = self.page_text = ''
        self.revision = 0
        self.shown = False
        self.scale = read_scale()
        self.candidate_width = read_candidate_width()
        self.description_width = read_description_width()
        self.width = self.candidate_width
        self.width_limit = 2048
        self.has_details = False
        self.height_limit = 600

    japaneseUi = Property(bool, lambda s: s.japanese, notify=changed)
    uiScale = Property(float, lambda s: s.scale, notify=changed)
    entries = Property('QStringList', lambda s: s.words, notify=changed)
    labels = Property('QStringList', lambda s: s.numbers, notify=changed)
    comments = Property('QStringList', lambda s: s.notes, notify=changed)
    selected = Property(int, lambda s: s.cursor, notify=changed)
    hasPrevious = Property(bool, lambda s: s.previous, notify=changed)
    hasNext = Property(bool, lambda s: s.next, notify=changed)
    reading = Property(str, lambda s: s.header, notify=changed)
    auxiliary = Property(str, lambda s: s.footer, notify=changed)
    pageText = Property(str, lambda s: s.page_text, notify=changed)
    candidateWidth = Property(int, lambda s: s.candidate_width, notify=changed)
    descriptionWidth = Property(int, lambda s: s.description_width, notify=changed)
    hasDetails = Property(bool, lambda s: s.has_details, notify=changed)
    panelWidth = Property(int, lambda s: s.width, notify=changed)
    heightLimit = Property(int, lambda s: s.height_limit, notify=changed)

    def update(self, words, labels, comments, cursor, previous, next_page, header, footer, page, revision):
        if len(words) != len(labels) or len(words) != len(comments):
            raise ValueError('Candidate arrays have different lengths')
        self.words, self.numbers, self.notes = words, labels, comments
        self.cursor = cursor if 0 <= cursor < len(words) else -1
        self.previous, self.next = previous, next_page
        self.header, self.footer, self.page_text = header, footer, page
        self.revision = revision
        self.shown = bool(words or header or footer)
        self.update_dimensions()
        self.changed.emit()
        self.updated.emit()

    def update_dimensions(self):
        index = self.cursor
        word = self.words[index] if index >= 0 else ''
        note = self.notes[index] if index >= 0 else ''
        font = QGuiApplication.font()
        font.setPointSizeF(font.pointSizeF() + 3)
        available = max(1, min(self.candidate_width, self.width_limit) - 80)
        self.has_details = bool(note or any(c in word for c in '\n\r\u2028\u2029')
                                or QFontMetrics(font).horizontalAdvance(word) > available)
        self.width = min(self.width_limit, self.candidate_width + (self.description_width + 8 if self.has_details else 0))

    def set_width_limit(self, width):
        if width != self.width_limit:
            self.width_limit = width
            self.update_dimensions()
            self.changed.emit()

    def set_height_limit(self, height):
        if height != self.height_limit:
            self.height_limit = height
            self.changed.emit()

    def action(self, name, value):
        if self.shown:
            dest = self.destination() if callable(self.destination) else self.destination
            try:
                self.bus.emit_signal(dest or None, PATH, SERVICE, name, GLib.Variant('(iu)', (value, self.revision)))
                self.bus.flush_sync(None)
            except (GLib.Error, OSError):
                pass

    @Slot(int)
    def choose(self, index):
        if 0 <= index < len(self.words):
            self.action('Choose', index)

    @Slot(int)
    def page(self, delta):
        if (delta == -1 and self.previous) or (delta == 1 and self.next):
            self.action('Page', delta)

    def scroll_description(self, delta, revision):
        if self.shown and revision == self.revision and delta in (-1, 1):
            self.scrollDescriptionRequested.emit(delta)

    def hide(self):
        self.shown = False
        # Do not keep another application's text around after focus loss.
        self.words, self.numbers, self.notes = [], [], []
        self.header = self.footer = self.page_text = ''
        self.cursor = -1
        self.update_dimensions()
        self.changed.emit()


def _default_screen_bounds(x, y):
    screen = QGuiApplication.screenAt(QPoint(round(x), round(y))) or QGuiApplication.primaryScreen()
    if screen is None:
        return None
    bounds = screen.availableGeometry()
    return (bounds.x(), bounds.y(), bounds.width(), bounds.height())


class PanelController:
    """Placement, anchor coalescing, and D-Bus dispatch state for the candidate panel."""
    def __init__(self, model, view, native, *, screen_bounds=None, set_available=lambda _ready: None,
                 move_delay=None, on_anchor_ready=lambda: print('KWin cursor anchor ready', flush=True)):
        self.model = model
        if getattr(self.model, 'destination', None) is None:
            self.model.destination = lambda: self.fcitx_owner or None
        self.view = view
        self.native = native
        self.screen_bounds = screen_bounds or _default_screen_bounds
        self.set_available = set_available
        self.on_anchor_ready = on_anchor_ready
        self.spot = (0, 0, 0, 0)
        self.relative = False
        self.geometry = None
        self.anchor_ready = False
        self.composing = False
        self.composition_origin = CompositionOrigin()
        self.pending_position = None
        self.fcitx_owner = ''
        self.kwin_owner = ''
        self.native_frames_sent = 0
        self.native_status = 'no-frame'
        self.native_status_counts = {}
        self.move_timer = QTimer()
        self.move_timer.setSingleShot(True)
        self.move_timer.setInterval(read_move_delay() if move_delay is None else move_delay)
        self.move_timer.timeout.connect(self._apply_pending_position)

    def _apply_pending_position(self):
        if self.pending_position is not None:
            self.view.setPosition(*self.pending_position)

    def reset_anchor(self):
        self.move_timer.stop()
        self.pending_position = None
        self.composition_origin.reset()

    def set_move_delay(self, delay):
        if delay != self.move_timer.interval():
            if self.move_timer.isActive():
                self._apply_pending_position()
            self.move_timer.stop()
            self.move_timer.setInterval(delay)

    def place(self):
        if self.native.enabled:
            self.move_timer.stop()
            self.view.hide()
            if self.geometry:
                gx, gy = self.geometry['x'], self.geometry['y']
                gw, gh = self.geometry['width'], self.geometry['height']
                area = self.screen_bounds(gx + gw / 2, gy + gh / 2)
                if area is None:
                    area = self.screen_bounds(gx, gy)
                if area is not None:
                    _, _, bw, bh = area
                    self.model.set_height_limit(min(2048, max(100, bh - 24)))
                    width_limit = min(2048, max(100, bw - 24))
                    self.model.set_width_limit(math.floor(width_limit / self.model.scale))
            return
        if not self.model.shown or (self.relative and self.geometry is None):
            self.view.hide()
            self.reset_anchor()
            return
        x, y, width, height = self.spot
        if self.relative:
            x += self.geometry['x']
            y += self.geometry['y']
        if self.composing:
            x = self.composition_origin.position(x, y, height)
            y, height = self.composition_origin.top, self.composition_origin.bottom - self.composition_origin.top
        area = self.screen_bounds(x, y)
        if area is None:
            self.move_timer.stop()
            self.view.hide()
            return
        bx, by, bw, bh = area
        height_limit = max(100, bh - 24)
        if self.composing:
            free_height = max(y - by - 4, by + bh - y - height - 4)
            if free_height < 100:
                self.move_timer.stop()
                self.view.hide()
                return
            height_limit = min(height_limit, math.floor(free_height))
        width_limit = max(100, math.floor((bw - 24) / self.model.scale))
        self.model.set_height_limit(height_limit)
        self.model.set_width_limit(width_limit)
        px, py = popup_position((x, y, width, height), (self.view.width(), self.view.height()), area)
        initial_position = self.pending_position is None
        self.pending_position = (px, py)
        overlaps_preedit = self.composing and self.view.y() < y + height + 4 and self.view.y() + self.view.height() > y - 4
        out_of_bounds = (
            self.view.x() < bx
            or self.view.y() < by
            or self.view.x() + self.view.width() > bx + bw
            or self.view.y() + self.view.height() > by + bh
        )
        if initial_position or not self.view.isVisible() or self.move_timer.interval() == 0 or overlaps_preedit or out_of_bounds:
            self.move_timer.stop()
            self.view.setPosition(px, py)
        elif (px, py) == (self.view.x(), self.view.y()):
            self.move_timer.stop()
        elif not self.move_timer.isActive():
            # Keep the deadline while coalescing newer caret positions.
            self.move_timer.start()
        self.view.show()

    def status(self):
        return {
            'visible': self.view.isVisible(),
            'x': self.view.x(),
            'y': self.view.y(),
            'width': self.view.width(),
            'height': self.view.height(),
            'relative': self.relative,
            'anchor_ready': self.anchor_ready,
            'composition_anchor': self.composing,
            'scale': self.model.scale,
            'native': self.native.enabled,
            'native_frames_sent': self.native_frames_sent,
            'native_frame_status': self.native_status,
            'native_status_counts': self.native_status_counts,
        }

    def dispatch(self, sender, name, values):
        expected = self.kwin_owner if name == 'ActiveWindow' else self.fcitx_owner
        if not expected or sender != expected:
            raise PermissionError('Unexpected sender')
        try:
            if name == 'Composition':
                if self.composing != values[0]:
                    self.reset_anchor()
                self.composing = values[0]
                return
            if name == 'ResetAnchor':
                if self.move_timer.isActive() and self.view.isVisible():
                    self._apply_pending_position()
                self.reset_anchor()
                return
            if name == 'NativeStatus':
                self.native_status = values[0]
                key = self.native_status.split(':')[0]
                self.native_status_counts[key] = self.native_status_counts.get(key, 0) + 1
                return
            if name == 'Native':
                if self.native.enabled == values[0]:
                    return
                self.reset_anchor()
                self.native.enabled = values[0]
                if self.native.enabled:
                    self.native.schedule()
            elif name == 'Pointer':
                self.native.pointer(*values)
            elif name == 'Spot':
                x, y, width, height, relative, scale = values
                if not math.isfinite(scale) or scale <= 0:
                    raise ValueError('Invalid cursor scale')
                self.relative = relative
                self.spot = (x / scale, y / scale, width / scale, height / scale)
            elif name == 'ScrollDescription':
                self.model.scroll_description(*values)
            elif name == 'Update':
                self.model.update(*values)
            elif name == 'Hide':
                self.reset_anchor()
                self.model.hide()
            elif name == 'ActiveWindow':
                new_geometry = json.loads(values[0])
                if not self.anchor_ready:
                    self.anchor_ready = True
                    self.on_anchor_ready()
                if new_geometry is not None and (not isinstance(new_geometry, dict) or not all(
                        type(new_geometry.get(k)) in (int, float) and math.isfinite(new_geometry[k])
                        for k in ('x', 'y', 'width', 'height'))):
                    raise ValueError('Invalid window geometry')
                if self.geometry != new_geometry:
                    self.composition_origin.reset()
                    if self.geometry is None or new_geometry is None or self.geometry.get('id') != new_geometry.get('id'):
                        self.reset_anchor()
                self.geometry = new_geometry
                self.set_available(True)
            else:
                raise ValueError(f'Unknown method: {name}')
            self.place()
        except (RuntimeError, GLib.Error, ValueError, TypeError, KeyError, OverflowError):
            self.model.hide()
            self.view.hide()
            raise


def main():
    if os.environ.get('QT_QPA_PLATFORM') != 'xcb':
        raise RuntimeError('Run with QT_QPA_PLATFORM=xcb (X11 or KDE XWayland)')
    QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    app = QGuiApplication([])
    app.setApplicationName('Natsc candidate panel')
    app.setQuitOnLastWindowClosed(False)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(destination, path, interface, method, signature, args):
        return bus.call_sync(destination, path, interface, method, GLib.Variant(signature, args),
                             None, Gio.DBusCallFlags.NONE, 3000, None)

    def owner(name):
        try:
            return call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                        'GetNameOwner', '(s)', (name,)).unpack()[0]
        except GLib.Error:
            return ''

    last_ui_stamp, last_cand_stamp = config_stamp()
    model = PanelModel(bus)
    view = QQuickView()
    view.setTitle('Natsc candidate panel')
    view.setFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                  | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.X11BypassWindowManagerHint)
    view.setColor(Qt.GlobalColor.transparent)
    view.rootContext().setContextProperty('candidates', model)
    view.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name('CandidatePanel.qml'))))
    if view.status() == QQuickView.Status.Error:
        raise RuntimeError('\n'.join(error.toString() for error in view.errors()))
    active_name = False
    wayland = bool(os.environ.get('WAYLAND_DISPLAY') or os.environ.get('XDG_SESSION_TYPE') == 'wayland')

    def set_available(ready):
        nonlocal active_name
        if ready != active_name:
            method = 'RequestName' if ready else 'ReleaseName'
            signature, values = ('(su)', (SERVICE, 4)) if ready else ('(s)', (SERVICE,))
            result = call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', method, signature, values).unpack()[0]
            if ready and result != 1:
                raise RuntimeError('Candidate panel service is already owned')
            active_name = ready
            if not ready:
                model.hide()
                view.hide()

    def present_native(image, revision):
        if not controller.fcitx_owner:
            return
        try:
            bus.send_message(frame_message(controller.fcitx_owner, image, revision), Gio.DBusSendMessageFlags.NONE)
            bus.flush_sync(None)
        except (GLib.Error, OSError):
            return
        controller.native_frames_sent += 1

    native = OffscreenScene(model, present_native)
    script_name = 'natsc-candidate-panel'
    temporary = None
    anchor_attempts = 0
    anchor_timer = QTimer()
    anchor_timer.setSingleShot(True)

    def on_anchor_ready():
        anchor_timer.stop()
        print('KWin cursor anchor ready', flush=True)

    controller = PanelController(model, view, native, set_available=set_available, on_anchor_ready=on_anchor_ready)

    def load_kwin_anchor():
        nonlocal temporary, anchor_attempts
        if not wayland or not controller.kwin_owner or controller.anchor_ready:
            return
        anchor_attempts += 1
        try:
            if temporary is None:
                temporary = tempfile.TemporaryDirectory(prefix='natsc-anchor-')
            script = Path(temporary.name) / 'anchor.js'
            script.write_text(Path(__file__).with_name('anchor.js').read_text().replace('__DESTINATION__', bus.get_unique_name()))
            try:
                call('org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting', 'unloadScript', '(s)', (script_name,))
            except GLib.Error:
                pass
            script_id = call('org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting', 'loadScript',
                             '(ss)', (str(script), script_name)).unpack()[0]
            if script_id < 0:
                raise RuntimeError('Could not load KWin cursor anchor')
            call('org.kde.KWin', f'/Scripting/Script{script_id}', 'org.kde.kwin.Script', 'run', '()', ())
        except (GLib.Error, OSError, RuntimeError):
            if anchor_attempts < 5 and controller.kwin_owner and not controller.anchor_ready:
                anchor_timer.start(1000)
            return
        if anchor_attempts < 3 and controller.kwin_owner and not controller.anchor_ready:
            anchor_timer.start(3000)

    anchor_timer.timeout.connect(load_kwin_anchor)

    def name_changed(connection, sender, path, interface, name, parameters, data):
        nonlocal anchor_attempts
        service, old, new = parameters.unpack()
        if service == 'org.fcitx.Fcitx5':
            controller.fcitx_owner = new
            controller.reset_anchor()
            model.hide()
            view.hide()
        elif service == 'org.kde.KWin':
            controller.kwin_owner = new
            if wayland:
                anchor_timer.stop()
                controller.anchor_ready = False
                controller.geometry = None
                controller.reset_anchor()
                try:
                    set_available(False)
                except (GLib.Error, OSError):
                    pass
                model.hide()
                view.hide()
                if new:
                    anchor_attempts = 0
                    anchor_timer.start(0)

    bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
                         '/org/freedesktop/DBus', None, Gio.DBusSignalFlags.NONE, name_changed, None)
    controller.fcitx_owner = owner('org.fcitx.Fcitx5')
    controller.kwin_owner = owner('org.kde.KWin')

    def report_description_state():
        root = native.root if native.enabled else view.rootObject()
        visible = model.shown and (native.enabled or view.isVisible())
        scrollable = bool(visible and root is not None and root.property('descriptionScrollable'))
        if controller.fcitx_owner:
            try:
                bus.emit_signal(controller.fcitx_owner, PATH, SERVICE, 'DescriptionState',
                                GLib.Variant('(bu)', (scrollable, model.revision)))
            except (GLib.Error, OSError):
                pass

    # Both scenes exist; only the currently displayed scene advertises capability.
    for root in (native.root, view.rootObject()):
        root.descriptionScrollableChanged.connect(lambda: QTimer.singleShot(0, report_description_state))
    model.changed.connect(lambda: QTimer.singleShot(0, report_description_state))
    view.visibleChanged.connect(lambda: QTimer.singleShot(0, report_description_state))

    def method(connection, sender, object_path, interface, name, parameters, invocation):
        if name == 'Status':
            invocation.return_value(GLib.Variant('(s)', (json.dumps(controller.status()),)))
            return
        try:
            controller.dispatch(sender, name, parameters.unpack())
            invocation.return_value(None)
        except PermissionError as error:
            invocation.return_dbus_error(SERVICE + '.Unauthorized', str(error))
        except (RuntimeError, GLib.Error) as error:
            invocation.return_dbus_error(SERVICE + '.Unavailable', str(error))
            app.exit(1)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            invocation.return_dbus_error(SERVICE + '.InvalidData', str(error))

    view.widthChanged.connect(controller.place)
    view.heightChanged.connect(controller.place)
    registration = bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], method, None, None)
    try:
        # One owner; never replace an existing instance or another panel.
        result = call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                      'RequestName', '(su)', (SERVICE + '.Instance', 4)).unpack()[0]
        if result != 1:
            raise RuntimeError('Natsc candidate panel is already running')
        if wayland:
            if controller.kwin_owner:
                load_kwin_anchor()
        else:
            set_available(True)
        timer = QTimer()
        def dispatch():
            context = GLib.MainContext.default()
            for _ in range(64):
                if not context.pending():
                    break
                context.iteration(False)
        timer.timeout.connect(dispatch)
        timer.start(5)
        appearance_timer = QTimer()
        def refresh_appearance():
            nonlocal last_ui_stamp, last_cand_stamp
            ui_stamp, cand_stamp = config_stamp()
            if ui_stamp != last_ui_stamp:
                last_ui_stamp = ui_stamp
                japanese = japanese_ui()
                if japanese != model.japanese:
                    model.japanese = japanese
                    model.changed.emit()
            if cand_stamp != last_cand_stamp:
                last_cand_stamp = cand_stamp
                scale, candidate_width, description_width, move_delay = read_appearance()
                controller.set_move_delay(move_delay)
                if scale != model.scale or candidate_width != model.candidate_width or description_width != model.description_width:
                    model.scale = scale
                    model.candidate_width = candidate_width
                    model.description_width = description_width
                    model.update_dimensions()
                    model.changed.emit()
                    controller.pending_position = None
                    controller.place()
        appearance_timer.timeout.connect(refresh_appearance)
        appearance_timer.start(1000)
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: app.quit())
        print('Natsc Qt Quick panel ready', flush=True)
        if app.exec():
            raise RuntimeError('KWin cursor anchor unavailable; Classic UI remains available')
    finally:
        anchor_timer.stop()
        controller.reset_anchor()
        native.close()
        view.hide()
        model.hide()
        if temporary:
            try:
                call('org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting', 'unloadScript', '(s)', (script_name,))
            except (GLib.Error, OSError):
                pass
            temporary.cleanup()
        try:
            set_available(False)
        except (GLib.Error, OSError):
            pass
        try:
            call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ReleaseName', '(s)', (SERVICE + '.Instance',))
        except (GLib.Error, OSError):
            pass
        try:
            bus.unregister_object(registration)
        except (GLib.Error, OSError):
            pass
        view.setSource(QUrl())


if __name__ == '__main__':
    main()
