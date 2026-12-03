"""Synthetic candidate state shared by both experimental renderers."""
from PySide6.QtCore import QObject, Property, Signal, Slot

WORDS = ['交渉', '公証', '考証', '公称', '校章', '鉱床', '高尚', '工廠', '口承']


class Candidates(QObject):
    changed = Signal()
    resultChanged = Signal(str)
    PAGE_SIZE = 5

    def __init__(self):
        super().__init__()
        self.index = 2
        self.open = True

    @property
    def start(self):
        return self.index // self.PAGE_SIZE * self.PAGE_SIZE

    @Property('QStringList', notify=changed)
    def entries(self):
        return WORDS[self.start:self.start + self.PAGE_SIZE]

    @Property(int, notify=changed)
    def selected(self):
        return self.index - self.start

    @Property(bool, notify=changed)
    def hasPrevious(self):
        return self.start > 0

    @Property(bool, notify=changed)
    def hasNext(self):
        return self.start + self.PAGE_SIZE < len(WORDS)

    @Property(str, notify=changed)
    def position(self):
        return f'{self.index + 1} / {len(WORDS)}'

    @Property(bool, notify=changed)
    def isOpen(self):
        return self.open

    @Slot(int)
    def move(self, delta):
        if self.open:
            self.index = max(0, min(len(WORDS) - 1, self.index + delta))
            self.changed.emit()

    @Slot(int)
    def page(self, delta):
        if (delta < 0 and self.hasPrevious) or (delta > 0 and self.hasNext):
            self.move(delta * self.PAGE_SIZE)

    @Slot(int)
    def choose(self, local_index):
        if self.open and 0 <= local_index < len(self.entries):
            self.index = self.start + local_index
            self.commit()

    @Slot()
    def commit(self):
        if self.open:
            self.open = False
            self.resultChanged.emit(f'確定プレビュー: {WORDS[self.index]}')
            self.changed.emit()

    @Slot()
    def cancel(self):
        self.open = False
        self.resultChanged.emit('キャンセルしました')
        self.changed.emit()

    @Slot()
    def reopen(self):
        self.open = True
        self.resultChanged.emit('サンプルの読み: こうしょう')
        self.changed.emit()
