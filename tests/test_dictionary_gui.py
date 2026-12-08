import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary"
HAS_QT = (
    importlib.util.find_spec("PySide6") is not None
    and importlib.util.find_spec("PySide6.QtTest") is not None
)
if HAS_QT:
    from PySide6.QtCore import QProcess
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication, QMessageBox
    sys.path.insert(0, str(ROOT / "scripts"))
    from natsc_dictionary_gui import DictionaryWindow, POS_LABELS, ui_settings


@unittest.skipUnless(HAS_QT and BINARY.is_file(), "Requires PySide6 and make dictionary")
class DictionaryGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name)
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.profile)})
        self.env.start()
        self.addCleanup(self.env.stop)
        settings = ui_settings()
        settings.setValue("UI/Language", "ja")
        settings.sync()
        self.window = DictionaryWindow(BINARY)
        self.window.show()
        self.wait()
        self.addCleanup(self.window.close)

    def wait(self):
        deadline = time.monotonic() + 10
        while self.window.pending is not None:
            if time.monotonic() >= deadline:
                self.fail("GUI command did not finish")
            QTest.qWait(10)
        QTest.qWait(10)

    def test_register_edit_filter_and_delete(self):
        w = self.window
        self.assertIn("まだ単語がありません", w.status.text())
        self.assertFalse(w.save.isEnabled())
        w.reading.setText("ナツスク")
        w.word.setText("検証用Natsc")
        w.save.click()
        self.wait()
        self.assertEqual(w.entries, [("なつすく", "検証用Natsc", "NOUN")])
        w.table.selectRow(0)
        self.assertEqual(w.save.text(), "変更を保存")
        w.word.setText("変更した単語")
        w.save.click()
        self.wait()
        self.assertEqual(w.entries[0][1], "変更した単語")
        w.search.setText("みつからない")
        self.assertTrue(w.table.isRowHidden(0))
        w.search.clear()
        w.table.selectRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            w.delete.click()
        self.assertEqual(len(w.entries), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            w.delete.click()
        self.wait()
        self.assertEqual(w.entries, [])

    def test_unicode_line_separators_survive_list_edit_and_delete(self):
        w = self.window
        word = "before\u2028middle\u0085after\x1cend"
        w.reading.setText("よみ")
        w.word.setText(word)
        w.save.click()
        self.wait()
        self.assertEqual(w.entries, [("よみ", word, "NOUN")])
        self.assertEqual(w.table.item(0, 1).text(), word)
        w.table.selectRow(0)
        w.word.setText(word + "edited")
        w.save.click()
        self.wait()
        self.assertEqual(w.entries, [("よみ", word + "edited", "NOUN")])
        w.table.selectRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            w.delete.click()
        self.wait()
        self.assertEqual(w.entries, [])

    def test_low_contrast_palette_keeps_accent_and_readable_foregrounds(self):
        previous = self.app.palette()
        self.addCleanup(self.app.setPalette, previous)
        palette = QPalette(previous)
        palette.setColor(QPalette.ColorRole.Highlight, QColor('#102030'))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor('black'))
        palette.setColor(QPalette.ColorRole.Base, QColor('white'))
        palette.setColor(QPalette.ColorRole.Text, QColor('black'))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(0, 0, 0, 20))
        self.app.setPalette(palette)
        other = DictionaryWindow(BINARY)
        self.addCleanup(other.close)
        colors = self.app.palette()
        self.assertEqual(colors.color(QPalette.ColorRole.Highlight), QColor('#102030'))
        self.assertEqual(colors.color(QPalette.ColorRole.HighlightedText), QColor('white'))
        self.assertEqual(colors.color(QPalette.ColorRole.PlaceholderText), QColor('#666666'))
        deadline = time.monotonic() + 10
        while other.pending is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(other.pending)
        other.search.ensurePolished()
        field = other.search.palette()
        self.assertEqual(field.color(QPalette.ColorRole.HighlightedText), QColor('white'))
        self.assertEqual(field.color(QPalette.ColorRole.PlaceholderText), QColor('#666666'))
        other.search.setEnabled(False)
        self.assertEqual(other.search.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text),
                         palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))

    def test_language_switch_preserves_edits_and_dictionary(self):
        w = self.window
        w.reading.setText("よみ")
        w.word.setText("単語")
        w.save.click()
        self.wait()
        w.table.selectRow(0)
        w.word.setText("編集中")
        before = (self.profile / "natsc/user_dictionary.db").read_bytes()
        w.language.setCurrentIndex(w.language.findData("en"))
        self.assertEqual(w.windowTitle(), "Natsc User Dictionary")
        self.assertEqual(w.table.horizontalHeaderItem(0).text(), "Reading")
        self.assertEqual(w.save.text(), "Save changes")
        self.assertEqual(w.word.text(), "編集中")
        self.assertEqual(w.pos.currentData(), "NOUN")
        self.assertEqual(w.table.item(0, 2).text(), "Noun")
        self.assertEqual((self.profile / "natsc/user_dictionary.db").read_bytes(), before)
        self.assertEqual(ui_settings().value("UI/Language"), "en")
        other = DictionaryWindow(BINARY)
        self.addCleanup(other.close)
        deadline = time.monotonic() + 10
        while other.pending is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(other.pending)
        self.assertEqual(other.windowTitle(), "Natsc User Dictionary")
        self.assertEqual(set(POS_LABELS), set(w.pos.itemData(i) for i in range(w.pos.count())))
        w.language.setCurrentIndex(w.language.findData("ja"))
        self.assertEqual(w.windowTitle(), "Natsc ユーザー辞書")
        self.assertEqual(w.word.text(), "編集中")
        self.assertEqual(w.table.item(0, 2).text(), "名詞")

    def test_language_save_failure_keeps_current_display(self):
        w = self.window
        path = self.profile / "natsc/ui.ini"
        path.unlink()
        path.mkdir()
        w.language.setCurrentIndex(w.language.findData("en"))
        self.assertEqual(w.language.currentData(), "ja")
        self.assertEqual(w.windowTitle(), "Natsc ユーザー辞書")
        self.assertIn("保存できません", w.status.text())
        self.assertTrue(path.is_dir())

    def test_invalid_language_falls_back_to_system(self):
        settings = ui_settings()
        settings.setValue("UI/Language", "invalid")
        settings.sync()
        other = DictionaryWindow(BINARY)
        self.addCleanup(other.close)
        deadline = time.monotonic() + 10
        while other.pending is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(other.ui_language, "system")
        self.assertEqual(other.language.currentData(), "system")

    def test_invalid_edit_keeps_dictionary_and_form(self):
        w = self.window
        w.reading.setText("よみ")
        w.word.setText("単語")
        w.save.click()
        self.wait()
        filename = self.profile / "natsc/user_dictionary.db"
        before = filename.read_bytes()
        w.table.selectRow(0)
        w.reading.setText("漢字")
        w.save.click()
        self.wait()
        self.assertIn("操作できませんでした", w.status.text())
        self.assertEqual(w.reading.text(), "漢字")
        self.assertEqual(filename.read_bytes(), before)
        w.reload()
        self.wait()
        self.assertEqual(w.entries, [("よみ", "単語", "NOUN")])

    def test_initial_command_failure_recovers_with_reload(self):
        self.window.close()
        self.window = DictionaryWindow(self.profile / "not-built-yet")
        self.window.show()
        self.wait()
        self.addCleanup(self.window.close)
        self.assertEqual(self.window.pos.count(), 0)
        self.window.command = str(BINARY)
        self.window.refresh.click()
        self.wait()
        self.assertGreater(self.window.pos.count(), 0)
        self.window.reading.setText("よみ")
        self.window.word.setText("単語")
        self.assertTrue(self.window.save.isEnabled())

    def test_missing_command_has_retryable_error(self):
        self.window.command = str(self.profile / "missing-command")
        self.window.reload()
        self.wait()
        self.assertIn("起動できません", self.window.status.text())
        self.assertTrue(self.window.refresh.isEnabled())


@unittest.skipUnless(HAS_QT, "Requires PySide6")
class DictionaryGuiUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name)
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.profile)})
        self.env.start()
        self.addCleanup(self.env.stop)
        settings = ui_settings()
        settings.setValue("UI/Language", "ja")
        settings.sync()
        self.mode_file = self.profile / "list_output.txt"
        self.mode_file.write_text("よみ\t単語\tNOUN\nなつすく\tNatsc\tPROPER_NOUN\n")
        self.sleep_flag = self.profile / "sleep"
        self.cli = self.profile / "fake_cli.py"
        self.cli.write_text(
            f"#!{sys.executable}\nimport sys, time\nfrom pathlib import Path\n"
            "cmd = sys.argv[1]\n"
            f"if Path({str(self.sleep_flag)!r}).exists():\n"
            "    time.sleep(10)\n"
            "if cmd == 'pos':\n"
            "    print('NOUN\\nPROPER_NOUN')\n"
            "elif cmd == 'list':\n"
            f"    sys.stdout.write(Path({str(self.mode_file)!r}).read_text())\n"
        )
        self.cli.chmod(0o700)
        self.window = DictionaryWindow(self.cli)
        self.window.show()
        self.wait()
        self.addCleanup(self.window.close)

    def wait(self):
        deadline = time.monotonic() + 10
        while self.window.pending is not None:
            if time.monotonic() >= deadline:
                self.fail("GUI command did not finish")
            QTest.qWait(10)
        QTest.qWait(10)

    def test_malformed_list_clears_table_selection_and_disables_delete(self):
        w = self.window
        w.table.selectRow(0)
        self.assertEqual(w.selected, ("よみ", "単語", "NOUN"))
        self.assertTrue(w.delete.isEnabled())
        self.mode_file.write_text("malformed-line-without-tabs\n")
        w.reload()
        self.wait()
        self.assertEqual(w.entries, [])
        self.assertEqual(w.table.rowCount(), 0)
        self.assertIsNone(w.selected)
        self.assertFalse(w.delete.isEnabled())
        self.assertIn("読み取れませんでした", w.status.text())

    def test_filter_rows_matches_localized_pos_labels_not_raw_enum(self):
        w = self.window
        w.search.setText("固有名詞")
        self.assertTrue(w.table.isRowHidden(0))
        self.assertFalse(w.table.isRowHidden(1))
        self.assertEqual(w.status.text(), "1 / 2 件")
        w.search.setText("PROPER_NOUN")
        self.assertTrue(w.table.isRowHidden(0))
        self.assertTrue(w.table.isRowHidden(1))
        self.assertEqual(w.status.text(), "0 / 2 件")
        with patch("natsc_dictionary_gui.QDBusInterface"):
            w.language.setCurrentIndex(w.language.findData("en"))
        w.search.setText("Proper noun")
        self.assertTrue(w.table.isRowHidden(0))
        self.assertFalse(w.table.isRowHidden(1))
        self.assertEqual(w.status.text(), "1 / 2 entries")
        w.search.setText("PROPER_NOUN")
        self.assertTrue(w.table.isRowHidden(0))
        self.assertTrue(w.table.isRowHidden(1))

    def test_language_switch_recovers_after_permission_error(self):
        if os.geteuid() == 0:
            self.skipTest("Requires non-root to enforce chmod 0444")
        w = self.window
        ini = self.profile / "natsc/ui.ini"
        self.addCleanup(lambda: ini.exists() and ini.chmod(0o644))
        ini.chmod(0o444)
        with patch("natsc_dictionary_gui.QDBusInterface"):
            w.language.setCurrentIndex(w.language.findData("en"))
            self.assertEqual(w.language.currentData(), "ja")
            self.assertEqual(w.windowTitle(), "Natsc ユーザー辞書")
            self.assertIn("保存できません", w.status.text())
            ini.chmod(0o644)
            w.language.setCurrentIndex(w.language.findData("en"))
        self.assertEqual(w.language.currentData(), "en")
        self.assertEqual(w.windowTitle(), "Natsc User Dictionary")
        self.assertEqual(w.status.text(), "2 / 2 entries")
        self.assertEqual(ui_settings().value("UI/Language"), "en")

    def test_close_ignored_while_process_running(self):
        w = self.window
        self.sleep_flag.touch()
        w.reload()
        self.assertTrue(w.process.waitForStarted(2000))
        self.addCleanup(lambda: (w.process.kill(), w.process.waitForFinished(2000)))
        self.assertFalse(w.close())
        self.assertIn("処理中です", w.status.text())
        self.assertFalse(w.refresh.isEnabled())
        w.process.kill()
        self.wait()
        self.assertTrue(w.close())

    def test_timeout_kills_child_clears_pending_and_reenables_buttons(self):
        w = self.window
        w.table.selectRow(0)
        w.reading.setText("よみ")
        w.word.setText("単語")
        self.assertTrue(w.save.isEnabled())
        self.assertTrue(w.delete.isEnabled())
        self.sleep_flag.touch()
        w.timeout.setInterval(50)
        w.reload()
        pid = w.process.processId()
        self.assertGreater(pid, 0)
        self.assertEqual(w.pending, "list")
        self.assertFalse(w.refresh.isEnabled())
        self.assertFalse(w.save.isEnabled())
        self.assertFalse(w.delete.isEnabled())
        self.wait()
        self.assertIsNone(w.pending)
        self.assertTrue(w.did_time_out)
        self.assertEqual(w.process.state(), QProcess.ProcessState.NotRunning)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertIn("終了しませんでした", w.status.text())
        for control in (w.new, w.refresh, w.delete, w.save, w.language):
            self.assertTrue(control.isEnabled())

    def test_selecting_unknown_pos_keeps_valid_combobox_index(self):
        w = self.window
        self.mode_file.write_text("よみ\t単語\tUNKNOWN_POS\n", encoding="utf-8")
        w.reload()
        self.wait()
        before_index = w.pos.currentIndex()
        self.assertGreaterEqual(before_index, 0)
        w.table.selectRow(0)
        self.assertEqual(w.pos.currentIndex(), before_index)
        self.assertIsNotNone(w.pos.currentData())


if __name__ == "__main__":
    unittest.main()
