#!/usr/bin/env python3
"""Adjust the installed candidate panel without restarting the input method."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QLabel, QFormLayout, QSpinBox, QDialogButtonBox
from appearance import read_scale, read_candidate_width, save_appearance, DEFAULT_SCALE, DEFAULT_CANDIDATE_WIDTH, MIN_CANDIDATE_WIDTH, MAX_CANDIDATE_WIDTH, read_description_width, DEFAULT_DESCRIPTION_WIDTH, MIN_DESCRIPTION_WIDTH, MAX_DESCRIPTION_WIDTH, japanese_ui, read_move_delay, DEFAULT_MOVE_DELAY, MIN_MOVE_DELAY, MAX_MOVE_DELAY


def create_dialog():
    japanese = japanese_ui()
    def tr(ja, en):
        return ja if japanese else en
    dialog = QDialog()
    dialog.setWindowTitle(tr('Natsc · 候補表示の設定', 'Natsc · Candidate display settings'))
    dialog.setMinimumWidth(420)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(16)
    layout.addWidget(QLabel(tr('候補ウィンドウの表示と追従', 'Candidate display and cursor tracking')))
    form = QFormLayout()
    scale = QSpinBox()
    scale.setRange(25, 140)
    scale.setSingleStep(5)
    scale.setSuffix(' %')
    scale.setValue(round(read_scale() * 100))
    form.addRow(tr('表示サイズ', 'Display size'), scale)
    width = QSpinBox()
    width.setRange(MIN_CANDIDATE_WIDTH, MAX_CANDIDATE_WIDTH)
    width.setSingleStep(8)
    width.setSuffix(' px')
    width.setValue(read_candidate_width())
    form.addRow(tr('候補一覧の幅（100%時）', 'Candidate list width (at 100%)'), width)
    description_width = QSpinBox()
    description_width.setRange(MIN_DESCRIPTION_WIDTH, MAX_DESCRIPTION_WIDTH)
    description_width.setSingleStep(8)
    description_width.setSuffix(' px')
    description_width.setValue(read_description_width())
    form.addRow(tr('説明欄の幅（100%時）', 'Description width (at 100%)'), description_width)
    move_delay = QSpinBox()
    move_delay.setRange(MIN_MOVE_DELAY, MAX_MOVE_DELAY)
    move_delay.setSingleStep(10)
    move_delay.setSuffix(' ms')
    move_delay.setValue(read_move_delay())
    form.addRow(tr('カーソル追従の待ち時間', 'Cursor tracking delay'), move_delay)
    layout.addLayout(form)
    help_text = QLabel(tr('表示サイズは既定 85%。一覧の幅は既定 232 px、説明欄は既定 260 px です。\n説明がある候補では右に説明欄が開きます。\n追従の待ち時間はX11 / XWayland用です。既定 80 ms。0 msで即時に追従します。\n長くすると往復のちらつきを抑えますが、追従が遅くなります。\n適用すると約1秒以内に反映されます。', 'Default size: 85%. Candidate width: 232 px; description width: 260 px.\nThe description opens on the right when needed.\nCursor tracking delay applies to X11 / XWayland. Default: 80 ms; 0 ms tracks immediately.\nA longer delay reduces flicker but follows the cursor later.\nChanges appear within about one second after applying.'))
    help_text.setWordWrap(True)
    layout.addWidget(help_text)
    result = QLabel('')
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setWordWrap(True)
    layout.addWidget(result)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.RestoreDefaults | QDialogButtonBox.StandardButton.Close)
    for button, ja, en in (
            (QDialogButtonBox.StandardButton.Apply, '適用', 'Apply'),
            (QDialogButtonBox.StandardButton.RestoreDefaults, '既定に戻す', 'Restore Defaults'),
            (QDialogButtonBox.StandardButton.Close, '閉じる', 'Close')):
        buttons.button(button).setText(tr(ja, en))
    def apply():
        try:
            save_appearance(scale.value() / 100, width.value(), description_width.value(), move_delay.value())
            result.setText(tr('候補表示の設定を保存しました。', 'Candidate display settings saved.'))
        except (OSError, ValueError) as error:
            result.setText(tr('保存できませんでした: ', 'Could not save: ') + str(error))
    buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(apply)
    def restore_defaults():
        scale.setValue(round(DEFAULT_SCALE * 100))
        width.setValue(DEFAULT_CANDIDATE_WIDTH)
        description_width.setValue(DEFAULT_DESCRIPTION_WIDTH)
        move_delay.setValue(DEFAULT_MOVE_DELAY)
    buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(restore_defaults)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog


def main():
    app = QApplication.instance() or QApplication([])
    dialog = create_dialog()
    dialog.show()
    app.exec()


if __name__ == '__main__':
    main()
