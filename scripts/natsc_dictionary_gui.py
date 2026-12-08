#!/usr/bin/env python3
"""Edit the Natsc dictionary through its validated, atomic CLI."""

import os
import sys
from pathlib import Path

from PySide6.QtCore import QLocale, QProcess, QSettings, QTimer, Qt, QTranslator, QLibraryInfo
from PySide6.QtDBus import QDBusConnection, QDBusInterface
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]


def contrast(foreground, background):
    def luminance(channels):
        linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in channels]
        return sum(weight * value for weight, value in zip((.2126, .7152, .0722), linear))
    back = background.getRgbF()[:3]
    alpha = foreground.alphaF()
    front = [value * alpha + base * (1 - alpha) for value, base in zip(foreground.getRgbF()[:3], back)]
    first, second = luminance(front), luminance(back)
    return (max(first, second) + .05) / (min(first, second) + .05)


def readable_palette(original):
    palette = QPalette(original)
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        highlight = palette.color(group, QPalette.ColorRole.Highlight)
        if contrast(palette.color(group, QPalette.ColorRole.HighlightedText), highlight) < 4.5:
            foreground = QColor('black') if contrast(QColor('black'), highlight) >= 4.5 else QColor('white')
            palette.setColor(group, QPalette.ColorRole.HighlightedText, foreground)
        base = palette.color(group, QPalette.ColorRole.Base)
        text = palette.color(group, QPalette.ColorRole.Text)
        if contrast(palette.color(group, QPalette.ColorRole.PlaceholderText), base) < 4.5:
            muted = QColor.fromRgbF(*(.6 * value + .4 * background for value, background in zip(text.getRgbF()[:3], base.getRgbF()[:3])))
            palette.setColor(group, QPalette.ColorRole.PlaceholderText, muted if contrast(muted, base) >= 4.5 else text)
    return palette


POS_LABELS = {
    "NOUN": ("名詞", "Noun"), "ABBREVIATION": ("短縮よみ", "Abbreviation"),
    "SUGGESTION_ONLY": ("サジェストのみ", "Suggestion only"),
    "PROPER_NOUN": ("固有名詞", "Proper noun"), "PERSONAL_NAME": ("人名", "Personal name"),
    "FAMILY_NAME": ("姓", "Family name"), "FIRST_NAME": ("名", "Given name"),
    "PLACE_NAME": ("地名", "Place name"), "ORGANIZATION_NAME": ("組織名", "Organization name"),
    "SA_IRREGULAR_CONJUGATION_NOUN": ("名詞サ変", "Verbal noun (suru)"),
    "ADJECTIVE_VERBAL_NOUN": ("名詞形動", "Adjectival noun"),
    "NUMBER": ("数", "Number"), "ALPHABET": ("アルファベット", "Alphabet"),
    "SYMBOL": ("記号", "Symbol"), "EMOTICON": ("顔文字", "Emoticon"),
    "ADVERB": ("副詞", "Adverb"), "PRENOUN_ADJECTIVAL": ("連体詞", "Prenominal adjective"),
    "CONJUNCTION": ("接続詞", "Conjunction"), "INTERJECTION": ("感動詞", "Interjection"),
    "PREFIX": ("接頭語", "Prefix"), "COUNTER_SUFFIX": ("助数詞", "Counter suffix"),
    "GENERIC_SUFFIX": ("接尾一般", "General suffix"), "PERSON_NAME_SUFFIX": ("接尾人名", "Personal name suffix"),
    "PLACE_NAME_SUFFIX": ("接尾地名", "Place name suffix"),
    **{f"{roman}_GROUP1_VERB": (f"動詞{kana}行五段", f"Godan verb ({roman.lower()})")
       for roman, kana in [("WA", "ワ"), ("KA", "カ"), ("SA", "サ"), ("TA", "タ"), ("NA", "ナ"),
                           ("MA", "マ"), ("RA", "ラ"), ("GA", "ガ"), ("BA", "バ"), ("HA", "ハ")]},
    "GROUP2_VERB": ("動詞一段", "Ichidan verb"), "KURU_GROUP3_VERB": ("動詞カ変", "Irregular verb (kuru)"),
    "SURU_GROUP3_VERB": ("動詞サ変", "Irregular verb (suru)"), "ZURU_GROUP3_VERB": ("動詞ザ変", "Irregular verb (zuru)"),
    "RU_GROUP3_VERB": ("動詞ラ変", "Irregular verb (ru)"), "ADJECTIVE": ("形容詞", "Adjective"),
    "SENTENCE_ENDING_PARTICLE": ("終助詞", "Sentence-ending particle"),
    "PUNCTUATION": ("句読点", "Punctuation"), "FREE_STANDING_WORD": ("独立語", "Independent word"),
    "SUPPRESSION_WORD": ("抑制単語", "Suppression word"),
}


def ui_settings():
    configured = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    root = configured if configured.is_absolute() else Path.home() / ".config"
    return QSettings(str(root / "natsc/ui.ini"), QSettings.Format.IniFormat)



def dictionary_command():
    installed = ROOT / "bin/natsc_dictionary"
    return installed if installed.is_file() else ROOT / "build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary"


class DictionaryWindow(QWidget):
    def __init__(self, command=None):
        super().__init__()
        app = QApplication.instance()
        app.setPalette(readable_palette(app.palette()))
        font = self.font()
        font.setPointSizeF(font.pointSizeF() + 1)
        self.setFont(font)
        self.setObjectName("natscDictionary")
        self.setStyleSheet((ROOT / "overlay/src/natsc_settings/appearance.qss").read_text(encoding="utf-8"))
        self.command = str(command or dictionary_command())
        self.ui_language = ui_settings().value("UI/Language", "system")
        if self.ui_language not in ("system", "ja", "en"):
            self.ui_language = "system"
        self.japanese = self.ui_language == "ja" or (self.ui_language == "system" and QLocale.system().language() == QLocale.Language.Japanese)
        self.qt_translator = QTranslator(self)
        self.selected = None
        self.entries = []
        self.setWindowTitle(self.text('Natsc ユーザー辞書', 'Natsc User Dictionary'))
        self.resize(820, 680)
        self.setMinimumSize(600, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        self.title = title = QLabel(self.text('ユーザー辞書', 'User Dictionary'))
        font = title.font()
        font.setPointSizeF(font.pointSizeF() + 6)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        self.description = description = QLabel(self.text('よく使う名前や用語を登録します。変更は次の日本語入力から反映されます。', 'Add names and terms you use often. Changes apply the next time you type Japanese.'))
        description.setWordWrap(True)
        layout.addWidget(description)
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.text('読み・単語で検索', 'Search readings and words'))
        self.search.setAccessibleName(self.text('辞書を検索', 'Search dictionary'))
        self.search.textChanged.connect(self.filter_rows)
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 3)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setHorizontalHeaderLabels([self.text('読み', 'Reading'), self.text('単語', 'Word'), self.text('品詞', 'Part of speech')])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName(self.text('登録した単語', 'Registered words'))
        self.table.itemSelectionChanged.connect(self.select_entry)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.form = form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.reading = QLineEdit()
        self.word = QLineEdit()
        self.pos = QComboBox()
        form.addRow(self.text('読み（ひらがな）(&R)', '&Reading (hiragana)'), self.reading)
        form.addRow(self.text('単語(&W)', '&Word'), self.word)
        form.addRow(self.text('品詞(&P)', '&Part of speech'), self.pos)
        layout.addLayout(form)
        language_row = QHBoxLayout()
        language_row.addWidget(QLabel("表示言語 / Language"))
        self.language = QComboBox()
        self.language.setAccessibleName("表示言語 / Language")
        self.language.addItem("システムに従う / System default", "system")
        self.language.addItem("日本語", "ja")
        self.language.addItem("English", "en")
        self.language.setCurrentIndex(self.language.findData(self.ui_language))
        language_row.addWidget(self.language)
        language_row.addStretch()
        layout.addLayout(language_row)
        self.language.currentIndexChanged.connect(self.change_language)
        buttons = QHBoxLayout()
        self.new = QPushButton(self.text('新規登録', 'New entry'))
        self.refresh = QPushButton(self.text('再読み込み', 'Reload'))
        self.delete = QPushButton(self.text('削除', 'Delete'))
        self.save = QPushButton(self.text('登録', 'Add'))
        self.save.setDefault(True)
        for button in (self.new, self.refresh, self.delete):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.new.clicked.connect(self.new_entry)
        self.refresh.clicked.connect(self.reload)
        self.delete.clicked.connect(self.delete_entry)
        self.save.clicked.connect(self.save_entry)
        self.reading.textChanged.connect(self.update_buttons)
        self.word.textChanged.connect(self.update_buttons)
        self.reading.returnPressed.connect(self.save.click)
        self.word.returnPressed.connect(self.save.click)
        self.process = QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.setInterval(15000)
        self.timeout.timeout.connect(self.timed_out)
        self.pending = None
        self.retranslate_ui()
        self.update_buttons()
        self.run(["pos"], "pos")

    def text(self, japanese, english):
        return japanese if self.japanese else english

    def pos_label(self, code):
        labels = POS_LABELS.get(code)
        return self.text(*labels) if labels else code

    def retranslate_ui(self):
        app = QApplication.instance()
        app.removeTranslator(self.qt_translator)
        if self.japanese and self.qt_translator.load("qt_ja", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(self.qt_translator)
        self.setWindowTitle(self.text("Natsc ユーザー辞書", "Natsc User Dictionary"))
        self.title.setText(self.text("ユーザー辞書", "User Dictionary"))
        self.description.setText(self.text("よく使う名前や用語を登録します。変更は次の日本語入力から反映されます。", "Add names and terms you use often. Changes apply the next time you type Japanese."))
        self.search.setPlaceholderText(self.text("読み・単語で検索", "Search readings and words"))
        self.search.setAccessibleName(self.text("辞書を検索", "Search dictionary"))
        self.table.setAccessibleName(self.text("登録した単語", "Registered words"))
        self.table.setHorizontalHeaderLabels([self.text("読み", "Reading"), self.text("単語", "Word"), self.text("品詞", "Part of speech")])
        for field, ja, en in ((self.reading, "読み（ひらがな）(&R)", "&Reading (hiragana)"), (self.word, "単語(&W)", "&Word"), (self.pos, "品詞(&P)", "&Part of speech")):
            self.form.labelForField(field).setText(self.text(ja, en))
        for button, ja, en in ((self.new, "新規登録", "New entry"), (self.refresh, "再読み込み", "Reload"), (self.delete, "削除", "Delete")):
            button.setText(self.text(ja, en))
        self.save.setText(self.text("変更を保存", "Save changes") if self.selected else self.text("登録", "Add"))
        for index in range(self.pos.count()):
            self.pos.setItemText(index, self.pos_label(self.pos.itemData(index)))
        for row, entry in enumerate(self.entries):
            self.table.item(row, 2).setText(self.pos_label(entry[2]))
        self.filter_rows()

    def change_language(self):
        choice = self.language.currentData()
        settings = ui_settings()
        settings.setValue("UI/Language", choice)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            self.language.blockSignals(True)
            self.language.setCurrentIndex(self.language.findData(self.ui_language))
            self.language.blockSignals(False)
            self.status.setText(self.text("表示言語を保存できませんでした。", "Could not save the display language."))
            return
        self.ui_language = choice
        self.japanese = choice == "ja" or (choice == "system" and QLocale.system().language() == QLocale.Language.Japanese)
        self.retranslate_ui()
        controller = QDBusInterface("org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1", QDBusConnection.sessionBus())
        controller.setTimeout(1000)
        controller.call("ReloadAddonConfig", "natsc")

    def run(self, arguments, action):
        if self.pending is not None:
            return
        self.pending = action
        self.did_time_out = False
        self.status.setText(self.text('読み込み中…', 'Loading…') if action in ("pos", "list") else self.text('保存中…', 'Saving…'))
        self.update_buttons()
        self.process.setProgram(self.command)
        self.process.setArguments(arguments)
        self.process.start()
        self.timeout.start()

    def update_buttons(self):
        busy = getattr(self, "pending", None) is not None
        for control in (self.table, self.reading, self.word, self.pos, self.new, self.refresh, self.language):
            control.setEnabled(not busy)
        self.delete.setEnabled(not busy and self.selected is not None)
        self.save.setEnabled(not busy and self.pos.count() > 0 and bool(self.reading.text().strip() and self.word.text().strip()))

    def finished(self, code, exit_status):
        if self.pending is None:
            return
        self.timeout.stop()
        action, self.pending = self.pending, None
        output = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        error = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        self.update_buttons()
        if self.did_time_out:
            self.status.setText(self.text('辞書の処理が時間内に終了しませんでした。再読み込みして状態を確認してください。', 'The dictionary operation timed out. Reload to check its status.'))
            return
        if code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.status.setText(self.text('操作できませんでした。入力を確認し、再試行してください。\n', 'The operation failed. Check your input and try again.\n') + error)
            return
        if action == "pos":
            for pos in output.splitlines():
                self.pos.addItem(self.pos_label(pos), pos)
            self.pos.setCurrentIndex(max(0, self.pos.findData("NOUN")))
            self.reload()
        elif action == "list":
            self.entries = [tuple(line.split("\t")) for line in output.split("\n") if line]
            if any(len(entry) != 3 for entry in self.entries):
                self.entries = []
                self.table.setRowCount(0)
                self.selected = None
                self.save.setText(self.text('登録', 'Add'))
                self.update_buttons()
                self.status.setText(self.text('辞書の一覧を読み取れませんでした。再読み込みしてください。', 'Could not read the dictionary list. Please reload.'))
                return
            self.table.setRowCount(0)
            for row, entry in enumerate(self.entries):
                self.table.insertRow(row)
                for column, value in enumerate(entry):
                    self.table.setItem(row, column, QTableWidgetItem(self.pos_label(value) if column == 2 else value))
            self.new_entry()
            self.filter_rows()
        else:
            self.reload()

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timeout.stop()
            self.pending = None
            self.status.setText(self.text('辞書コマンドを起動できません。make dictionary または make install-runtime を実行してください。', 'Could not start the dictionary command. Run make dictionary or make install-runtime.'))
            self.update_buttons()

    def timed_out(self):
        self.did_time_out = True
        self.process.kill()

    def reload(self):
        action = "list" if self.pos.count() else "pos"
        self.run([action], action)

    def filter_rows(self):
        needle = self.search.text().casefold()
        visible = 0
        for row, entry in enumerate(self.entries):
            hidden = needle not in " ".join((entry[0], entry[1], self.pos_label(entry[2]))).casefold()
            self.table.setRowHidden(row, hidden)
            visible += not hidden
        if getattr(self, "pending", None) is None:
            self.status.setText(self.text("{visible} / {total} 件", "{visible} / {total} entries").format(visible=visible, total=len(self.entries)) if self.entries else self.text('まだ単語がありません。下の欄から登録できます。', 'No words yet. Use the fields below to add one.'))

    def select_entry(self):
        row = self.table.currentRow()
        self.selected = self.entries[row] if self.table.selectedItems() and 0 <= row < len(self.entries) else None
        if self.selected:
            reading, word, pos = self.selected
            self.reading.setText(reading)
            self.word.setText(word)
            index = self.pos.findData(pos)
            if index >= 0:
                self.pos.setCurrentIndex(index)
        self.save.setText(self.text('変更を保存', 'Save changes') if self.selected else self.text('登録', 'Add'))
        self.update_buttons()

    def new_entry(self):
        self.table.clearSelection()
        self.selected = None
        self.reading.clear()
        self.word.clear()
        self.pos.setCurrentIndex(max(0, self.pos.findData("NOUN")))
        self.save.setText(self.text('登録', 'Add'))
        self.update_buttons()
        self.reading.setFocus()

    def save_entry(self):
        entry = [self.reading.text(), self.word.text(), self.pos.currentData()]
        if self.selected:
            self.run(["update", *self.selected, *entry], "update")
        else:
            self.run(["add", *entry], "add")

    def delete_entry(self):
        if self.selected is None:
            return
        reading, word, pos = self.selected
        if QMessageBox.question(self, self.text('単語の削除', 'Delete word'), self.text("「{word}」（{reading}）を削除しますか？", 'Delete “{word}” ({reading})?').format(word=word, reading=reading), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.run(["remove", reading, word, pos], "remove")

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText(self.text('処理中です。完了してから閉じてください。', 'An operation is in progress. Wait for it to finish before closing.'))
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Natsc User Dictionary")
    window = DictionaryWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
