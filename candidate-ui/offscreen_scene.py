"""Render the same QML into ARGB pixels for a compositor-owned Wayland popup."""
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, QUrl, QPointF, QPoint, QEvent, Qt, QCoreApplication
from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent
from PySide6.QtQml import QQmlEngine, QQmlComponent
from PySide6.QtQuick import QQuickRenderControl, QQuickRenderTarget, QQuickWindow


class OffscreenScene(QObject):
    def __init__(self, model, present):
        super().__init__()
        self.model, self.present = model, present
        self.enabled = False
        self.image = None
        self.control = QQuickRenderControl(self)
        self.window = QQuickWindow(self.control)
        self.window.setColor(Qt.GlobalColor.transparent)
        self.engine = QQmlEngine(self)
        self.engine.rootContext().setContextProperty('candidates', model)
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(Path(__file__).with_name('CandidatePanel.qml'))))
        self.root = self.component.create()
        if self.root is None:
            raise RuntimeError('\n'.join(error.toString() for error in self.component.errors()))
        self.root.setParentItem(self.window.contentItem())
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.render)
        model.changed.connect(self.schedule)
        self.control.renderRequested.connect(self.schedule)
        self.control.sceneChanged.connect(self.schedule)
        self.root.widthChanged.connect(self.schedule)
        self.root.heightChanged.connect(self.schedule)
        self.pressed = False
        self.pointer_position = QPointF(-1, -1)
        self.input_revision = model.revision

    def schedule(self):
        if self.pressed and (not self.model.shown or self.input_revision != self.model.revision):
            # Cancel an interrupted press inside Qt's delivery agent as well.
            event = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(-1, -1), QPointF(-1, -1),
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            self.pressed = False
            QCoreApplication.sendEvent(self.window, event)
        self.input_revision = self.model.revision
        if self.enabled and self.model.shown and not self.timer.isActive():
            self.timer.start()

    def render(self):
        if not self.enabled or not self.model.shown:
            return
        self.control.polishItems()
        width, height = max(1, round(self.root.width())), max(1, round(self.root.height()))
        if self.image is None or self.image.width() != width or self.image.height() != height:
            self.window.setGeometry(0, 0, width, height)
            self.window.contentItem().setSize(self.root.size())
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            self.window.setRenderTarget(QQuickRenderTarget.fromPaintDevice(image))
            self.image = image
        # The software scenegraph paints dirty regions only. Preserve the
        # unchanged pixels; clearing here makes the second frame transparent.
        self.control.sync()
        self.control.render()
        self.present(self.image, self.model.revision)

    def pointer(self, kind, x, y, revision):
        if not self.enabled or not self.model.shown or revision != self.model.revision:
            return
        if kind == 4:
            event = QWheelEvent(self.pointer_position, self.pointer_position,
                QPoint(0, 0), QPoint(round(-x * 12), round(-y * 12)),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            QCoreApplication.sendEvent(self.window, event)
            return
        if kind == 3:
            x, y = -1, -1
            if self.pressed:
                event = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(x, y), QPointF(x, y),
                    Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
                self.pressed = False
                QCoreApplication.sendEvent(self.window, event)
        event_type = {0: QEvent.Type.MouseMove, 1: QEvent.Type.MouseButtonPress,
                      2: QEvent.Type.MouseButtonRelease, 3: QEvent.Type.MouseMove}.get(kind)
        if event_type is None:
            return
        self.pointer_position = QPointF(x, y)
        if kind in (1, 2):
            self.pressed = kind == 1
        button = Qt.MouseButton.LeftButton if kind in (1, 2) else Qt.MouseButton.NoButton
        buttons = Qt.MouseButton.LeftButton if self.pressed else Qt.MouseButton.NoButton
        event = QMouseEvent(event_type, QPointF(x, y), QPointF(x, y), button, buttons, Qt.KeyboardModifier.NoModifier)
        QCoreApplication.sendEvent(self.window, event)

    def close(self):
        self.enabled = False
        self.timer.stop()
        for signal in (self.model.changed, self.control.renderRequested, self.control.sceneChanged):
            try:
                signal.disconnect(self.schedule)
            except RuntimeError:
                pass
        if self.root is not None:
            for signal in (self.root.widthChanged, self.root.heightChanged):
                try:
                    signal.disconnect(self.schedule)
                except RuntimeError:
                    pass
            self.root.setParentItem(None)
            self.root.deleteLater()
            self.root = None
        self.control.invalidate()
        if self.window is not None:
            self.window.setRenderTarget(QQuickRenderTarget())
            self.window.deleteLater()
            self.window = None
        if self.component is not None:
            self.component.deleteLater()
            self.component = None
        if self.engine is not None:
            self.engine.deleteLater()
            self.engine = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
