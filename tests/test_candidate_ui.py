import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'candidate-ui'))
sys.path.insert(0, str(ROOT / 'scripts'))
HAS_QT = importlib.util.find_spec('PySide6') is not None
HAS_GI = importlib.util.find_spec('gi') is not None
if HAS_QT and HAS_GI:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from panel import PanelModel, popup_position, frame_message
    from appearance import read_scale, save_scale
    from offscreen_scene import OffscreenScene
import install_candidate_ui as installer


@unittest.skipUnless(HAS_QT and HAS_GI, 'Requires PySide6 and PyGObject')
class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(patch.dict(os.environ, {'XDG_CONFIG_HOME': self.temp.name}))
    def test_real_data_actions_and_clear(self):
        bus = Mock()
        model = PanelModel(bus)
        model.update(['交渉', '<長い候補>'], ['1.', '2.'], ['', '注釈'], 1, False, True, '読み', '補足', '', 17)
        model.choose(5);model.page(-1)
        bus.emit_signal.assert_not_called()
        model.choose(1)
        self.assertEqual(bus.emit_signal.call_args.args[-1].unpack(), (1, 17))
        model.page(1)
        self.assertEqual(bus.emit_signal.call_args.args[3], 'Page')
        model.hide();model.choose(0)
        self.assertFalse(model.shown)
        self.assertEqual(model.entries, [])
        self.assertEqual(model.reading, '')

    def test_array_validation_and_no_selection(self):
        model = PanelModel(Mock())
        with self.assertRaises(ValueError):model.update(['a'], [], [], 0, False, False, '', '', '', 1)
        model.update(['a'], [''], [''], 8, False, False, '', '', '', 2)
        self.assertEqual(model.selected, -1)

    def test_scale_preferences(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'XDG_CONFIG_HOME':temp}):
            self.assertEqual(read_scale(), 0.85)
            save_scale(0.25)
            self.assertEqual(read_scale(), 0.25)
            save_scale(1.4)
            self.assertEqual(read_scale(), 1.4)
            with self.assertRaises(ValueError):save_scale(float('nan'))
            with self.assertRaises(ValueError):save_scale(1.5)
            with self.assertRaises(ValueError):save_scale(0.2)

    def test_native_scene_pixels_pointer_and_scale(self):
        bus = Mock()
        model = PanelModel(bus)
        model.scale = 0.85
        model.update(['交渉', '公証'], ['1.', '2.'], ['', ''], 0, False, False, 'こうしょう', '', '', 9)
        frames = []
        scene = OffscreenScene(model, lambda image, revision: frames.append((image.copy(), revision)))
        try:
            scene.enabled = True
            scene.render()
            self.assertEqual(frames[-1][1], 9)
            self.assertEqual(frames[-1][0].pixelColor(180, 56).name(), '#2f6fa6')
            first_frame = frames[-1][0]
            scene.render()
            self.assertEqual(frames[-1][0], first_frame, 'An unchanged second frame must retain its pixels')
            scene.pointer(1, 65, 70, 8)
            scene.pointer(2, 65, 70, 8)
            bus.emit_signal.assert_not_called()
            for kind in (0, 1, 2):scene.pointer(kind, 65, 70, 9)
            self.assertEqual(bus.emit_signal.call_args.args[-1].unpack(), (0, 9))
            scene.pointer(1, 65, 70, 9)
            self.assertTrue(scene.pressed)
            scene.pointer(3, 0, 0, 9)
            self.assertFalse(scene.pressed)
            scene.render()
            scene.timer.stop()
            scene.pointer(0, 1, 1, 9)
            self.assertFalse(scene.timer.isActive())
            scene.pointer(0, 65, 105, 9)
            self.assertTrue(scene.timer.isActive())
            scene.timer.stop()
            model.scale = 0.25
            model.changed.emit()
            scene.render()
            self.assertEqual(frames[-1][0].width(), round(model.property('candidateWidth') * 0.25))
        finally:
            scene.close()

    def test_full_description_wraps_scrolls_and_resets_on_selection(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtQuick import QQuickItem
        from PySide6.QtTest import QTest
        title = '切る\n1. くっついているものを離す。\n2. 鋭いもので切断する。'
        comment = ('長い説明。' * 30 + '\n') * 15 + 'X' * 300 + '\n説明の最終行。'
        model = PanelModel(Mock())
        model.update([title, '次の候補'], ['1.', '2.'], [comment, '別の説明'], 0,
                     False, True, 'きる', '', '', 13)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            for scale, height_limit in ((0.25, 600), (0.85, 600), (1.4, 600), (1.4, 300), (1.4, 100)):
                model.set_height_limit(height_limit)
                model.scale = scale
                model.changed.emit()
                scene.render()
                details = scene.root.findChild(QQuickItem, 'descriptionText')
                scroll = scene.root.findChild(QQuickItem, 'descriptionScroll')
                self.assertEqual(details.property('text'), title + '\n\n' + comment)
                self.assertFalse(details.property('truncated'))
                self.assertGreater(details.property('lineCount'), 15)
                self.assertLessEqual(details.property('contentWidth'), details.width() + 1)
                self.assertLessEqual(scene.root.height(), model.height_limit + 1)
                self.assertGreater(scroll.property('contentHeight'), scroll.height())
                candidate_scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
                self.assertGreaterEqual(candidate_scroll.height(), 40)
                description_left = scroll.mapToScene(QPointF(0, 0)).x()
                candidate_right = candidate_scroll.mapToScene(QPointF(candidate_scroll.width(), 0)).x()
                self.assertGreater(description_left, candidate_right)
                candidate_top = candidate_scroll.mapToScene(QPointF(0, 0)).y()
                self.assertGreaterEqual(candidate_top, 0)
                self.assertLessEqual(candidate_top + candidate_scroll.height() * scale, scene.root.height() + 1)
                point = scroll.mapToScene(QPointF(10, 10))
                scene.pointer(0, point.x(), point.y(), 13)
                scene.pointer(4, 0, 120, 13)
                QTest.qWait(150)
                for _ in range(4): self.app.processEvents(); scene.render()
                self.assertGreater(scroll.property('contentY'), 0)
                # Scrolling reaches the complete final paragraph, not an elided copy.
                scene.pointer(4, 0, 100000, 13)
                scene.render()
                self.assertAlmostEqual(scroll.property('contentY') + scroll.height(), details.height(), delta=1)
                model.cursor = 1
                model.changed.emit()
                scene.render()
                self.assertEqual(details.property('text'), '次の候補\n\n別の説明')
                self.assertEqual(scroll.property('contentY'), 0)
                model.cursor = 0
                model.changed.emit()
                scene.render()
        finally:
            scene.close()

    def test_description_width_setting_changes_rendered_pane(self):
        from PySide6.QtQuick import QQuickItem
        from appearance import save_appearance, read_description_width
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'XDG_CONFIG_HOME': directory}):
            for width in (160, 400, 640):
                save_appearance(0.85, 232, width)
                model = PanelModel(Mock())
                self.assertEqual(read_description_width(), width)
                model.update(['候補'], ['1'], ['説明文。' * 100], 0, False, False, '', '', '', 1)
                scene = OffscreenScene(model, lambda *_: None)
                try:
                    scene.enabled = True
                    scene.render()
                    details = scene.root.findChild(QQuickItem, 'descriptionScroll')
                    candidates = scene.root.findChild(QQuickItem, 'candidateScroll')
                    self.assertAlmostEqual(details.parentItem().width(), width, delta=1)
                    self.assertAlmostEqual(candidates.width(), 208, delta=1)
                    self.assertEqual(model.width, 232 + width + 8)
                    model.set_width_limit(300)
                    scene.render()
                    self.assertLessEqual(scene.root.width(), 300 * 0.85 + 1)
                finally:
                    scene.close()
            with self.assertRaises(ValueError):
                save_appearance(0.85, 232, 641)
            self.assertEqual(read_description_width(), 640)
            save_scale(0.75)
            self.assertEqual(read_description_width(), 640)

    def test_identical_refresh_keeps_manually_scrolled_candidate_list(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.update([f'候補{i}' for i in range(30)], [''] * 30, [''] * 30,
                     0, False, False, '', '', '', 13)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            self.app.processEvents()
            scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
            point = scroll.mapToScene(QPointF(10, 10))
            scene.pointer(0, point.x(), point.y(), 13)
            scene.pointer(4, 0, 50, 13)
            scene.render()
            before = scroll.property('contentY')
            self.assertGreater(before, 0)
            model.changed.emit()
            self.app.processEvents()
            scene.render()
            self.assertEqual(scroll.property('contentY'), before)
            model.cursor = 29
            model.changed.emit()
            self.app.processEvents()
            scene.render()
            self.assertGreater(scroll.property('contentY'), before)
        finally:
            scene.close()

    def test_paging_with_same_selected_index_resets_scroll_and_clamps(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.set_height_limit(200)
        model.update([f'候補1-{i}' for i in range(9)], [''] * 9, [''] * 9,
                     0, False, True, '', '', '1 / 3', 1)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            self.app.processEvents()
            scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
            point = scroll.mapToScene(QPointF(10, 10))
            scene.pointer(0, point.x(), point.y(), 1)
            scene.pointer(4, 0, 200, 1)
            scene.render()
            scrolled = scroll.property('contentY')
            self.assertGreater(scrolled, 0)
            model.changed.emit()
            self.app.processEvents()
            scene.render()
            self.assertEqual(scroll.property('contentY'), scrolled)
            model.update([f'候補2-{i}' for i in range(9)], [''] * 9, [''] * 9,
                         0, True, True, '', '', '2 / 3', 2)
            self.app.processEvents()
            scene.render()
            self.assertEqual(scroll.property('contentY'), 0)
        finally:
            scene.close()

    def test_right_details_resize_without_changing_candidate_column(self):
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.scale = 0.85
        model.update(['切る', '次の候補'], ['1.', '2.'], ['', ''], 0,
                     True, True, 'きる', '', '2 / 3', 20)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            column = scene.root.findChild(QQuickItem, 'candidateScroll')
            details = scene.root.findChild(QQuickItem, 'candidateDetails')
            paging = scene.root.findChild(QQuickItem, 'candidatePaging')
            positions = [(item.x(), item.width()) for item in paging.childItems()]
            base_width, column_width = scene.root.width(), column.width()
            self.assertFalse(details.isVisible())
            model.update(['切る', '次の候補'], ['1.', '2.'], ['長い説明。' * 100, ''], 0,
                         True, True, 'きる', '', '2 / 3', 21)
            scene.render()
            self.assertTrue(details.isVisible())
            self.assertGreater(scene.root.width(), base_width)
            self.assertAlmostEqual(column.width(), column_width, delta=1)
            self.assertEqual(paging.width(), column.width())
            self.assertEqual([(item.x(), item.width()) for item in paging.childItems()], positions)
            self.assertGreater(details.x(), column.x() + column.width())
            model.update(['短い', '次の候補'], ['1.', '2.'], ['', ''], 0,
                         True, True, 'きる', '', '2 / 3', 22)
            scene.render()
            self.assertFalse(details.isVisible())
            self.assertEqual(scene.root.width(), base_width)
            self.assertEqual(column.width(), column_width)
            self.assertEqual([(item.x(), item.width()) for item in paging.childItems()], positions)
        finally:
            scene.close()

    def test_minimum_width_paging_controls_fit(self):
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.candidate_width = 160
        model.update(['切る'], ['1.'], [''], 0, True, True, 'きる', '', '1 / 100', 23)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            for width_limit in (160, 100):
                model.set_width_limit(width_limit)
                model.changed.emit()
                scene.render()
                paging = scene.root.findChild(QQuickItem, 'candidatePaging')
                self.assertTrue(paging.isVisible())
                controls = [item for item in paging.childItems() if item.isVisible()]
                self.assertEqual(len(controls), 3)
                for control in controls:
                    self.assertGreaterEqual(control.width(), 0)
                    self.assertGreaterEqual(control.x(), 0)
                    self.assertLessEqual(control.x() + control.width(), paging.width() + 1)
        finally:
            scene.close()

    def test_description_keyboard_scroll_rejects_stale_and_hidden_commands(self):
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        emissions = []
        model.scrollDescriptionRequested.connect(emissions.append)
        model.update(['候補'], ['1'], ['説明文。' * 1000], 0, False, False, '', '', '', 51)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            scroll = scene.root.findChild(QQuickItem, 'descriptionScroll')
            self.assertTrue(scene.root.property('descriptionScrollable'))
            model.scroll_description(1, 50)
            model.scroll_description(2, 51)
            self.assertEqual(emissions, [])
            self.assertEqual(scroll.property('contentY'), 0)
            model.scroll_description(1, 51)
            self.assertAlmostEqual(scroll.property('contentY'), scroll.height())
            for _ in range(300): model.scroll_description(1, 51)
            self.assertAlmostEqual(scroll.property('contentY') + scroll.height(), scroll.property('contentHeight'))
            model.scroll_description(-1, 51)
            self.assertLess(scroll.property('contentY') + scroll.height(), scroll.property('contentHeight'))
            model.hide()
            emissions.clear()
            model.scroll_description(1, 51)
            self.assertEqual(emissions, [])
            self.assertEqual(scroll.property('contentY'), 0)
            model.update(['短い候補'], ['1'], [''], 0, False, False, '', '', '', 52)
            scene.render()
            self.assertFalse(scene.root.property('descriptionScrollable'))
            model.scroll_description(1, 52)
            self.assertEqual(scroll.property('contentY'), 0)
        finally:
            scene.close()

    def test_compact_pager_and_selected_row_remain_visible(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.update(['候補' + str(i) for i in range(9)], ['1'] * 9, ['説明。' * 200] * 9,
                     0, True, True, '読み', '補足', '2 / 3', 61)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            for scale, limit in ((0.85, 210), (1.4, 100), (0.25, 100)):
                model.scale = scale
                model.set_height_limit(limit)
                model.changed.emit()
                scene.render()
                paging = scene.root.findChild(QQuickItem, 'candidatePaging')
                scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
                self.assertTrue(paging.isVisible())
                self.assertGreaterEqual(scroll.height(), 40)
                bottom = paging.mapToScene(QPointF(paging.width(), paging.height())).y()
                self.assertLessEqual(bottom, scene.root.height() + 1)
                for item in paging.childItems():
                    if item.property('text') == model.page_text:
                        self.assertTrue(item.isVisible())
        finally:
            scene.close()

    def test_shared_ui_language_and_translated_native_settings(self):
        from PySide6.QtCore import QLocale
        from PySide6.QtWidgets import QDialogButtonBox, QLabel, QSpinBox
        from appearance import japanese_ui
        from settings import create_dialog
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'XDG_CONFIG_HOME': temp}):
            target = Path(temp) / 'natsc/ui.ini'
            target.parent.mkdir()
            for language, japanese in (('ja', True), ('en', False), ('system', True), ('invalid', True)):
                target.write_text('[UI]\nLanguage=' + language + '\n')
                with patch('appearance.QLocale.system', return_value=QLocale('ja_JP')):
                    self.assertEqual(japanese_ui(), japanese)
                    model = PanelModel(Mock())
                    self.assertEqual(model.japaneseUi, japanese)
                    dialog = create_dialog()
                try:
                    buttons = dialog.findChild(QDialogButtonBox)
                    self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Apply).text(), '適用' if japanese else 'Apply')
                    self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).text(), '既定に戻す' if japanese else 'Restore Defaults')
                    self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Close).text(), '閉じる' if japanese else 'Close')
                    dialog.findChildren(QSpinBox)[0].setValue(95)
                    buttons.button(QDialogButtonBox.StandardButton.Apply).click()
                    labels = [label.text() for label in dialog.findChildren(QLabel)]
                    self.assertIn('候補表示の設定を保存しました。' if japanese else 'Candidate display settings saved.', labels)
                finally:
                    dialog.close()
            target.write_text('[UI]\nLanguage=system\n')
            with patch('appearance.QLocale.system', return_value=QLocale('en_US')):
                self.assertFalse(japanese_ui())

    def test_candidate_elision_keeps_distinct_suffixes(self):
        from PySide6.QtCore import Qt, QPointF
        from PySide6.QtGui import QFontMetrics
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        words = ['同じ長い文章の先頭部分が続く' * 8 + ending for ending in ('甲案', '乙案')]
        model.update(words, ['1', '2'], ['', ''], 0, False, False, '', '', '', 71)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            def words(item):
                return ([item] if item.objectName() == 'candidateWord' else []) + [word for child in item.childItems() for word in words(child)]
            items = words(scene.root)
            self.assertEqual(len(items), 2)
            rendered = []
            for item in items:
                from PySide6.QtQml import QQmlExpression
                self.assertEqual(QQmlExpression(scene.engine.rootContext(), item, 'elide').evaluate()[0], Qt.TextElideMode.ElideMiddle.value)
                self.assertEqual(QQmlExpression(scene.engine.rootContext(), item, 'wrapMode').evaluate()[0], 0)
                metrics = QFontMetrics(item.property('font'))
                rendered.append(metrics.elidedText(item.property('text'), Qt.TextElideMode.ElideMiddle, round(item.width())))
            self.assertNotEqual(rendered[0], rendered[1])
            self.assertTrue(rendered[0].endswith('甲案'))
            self.assertTrue(rendered[1].endswith('乙案'))
            def render_pair(pair):
                pair_crops = []
                for word in pair:
                    model.update([word], ['1'], [''], 0, False, False, '', '', '', 72)
                    scene.render()
                    scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
                    point = scroll.mapToScene(QPointF(scroll.width() - 70, 0))
                    pair_crops.append(
                        scene.image.copy(
                            round(point.x()), round(point.y()), round(60 * model.scale), round(40 * model.scale)
                        )
                    )
                return pair_crops

            crops = render_pair(model.words.copy())
            if crops[0] == crops[1]:
                # Minimal containers without CJK fonts render identical missing-glyph boxes for Japanese suffixes.
                ascii_crops = render_pair(['prefix_segment_' * 6 + 'AAA', 'prefix_segment_' * 6 + 'BBB'])
                self.assertNotEqual(
                    ascii_crops[0], ascii_crops[1], 'Rendered fallback suffixes must differ, regardless of full detail text'
                )
            else:
                self.assertNotEqual(crops[0], crops[1], 'Rendered row suffixes must differ, regardless of full detail text')
        finally:
            scene.close()

    def test_height_limit_persists_across_model_changes(self):
        model = PanelModel(Mock())
        changes = []
        model.changed.connect(lambda: changes.append(model.height_limit))
        model.set_height_limit(600)
        self.assertEqual(changes, [])
        model.set_height_limit(240)
        self.assertEqual(changes, [240])
        model.set_height_limit(240)
        self.assertEqual(changes, [240])
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            model.update(['候補' + str(i) for i in range(10)], ['1'] * 10, [''] * 10,
                         0, False, False, '読み', '', '', 1)
            scene.render()
            self.assertEqual(scene.root.property('heightLimit'), 240)
            self.assertLessEqual(scene.root.height(), 240)
            model.changed.emit()
            scene.render()
            self.assertEqual(scene.root.property('heightLimit'), 240)
            model.update(['別の候補'], ['1'], [''], 0, False, False, 'よみ', '', '', 2)
            scene.render()
            self.assertEqual(scene.root.property('heightLimit'), 240)
            model.set_height_limit(180)
            scene.render()
            self.assertEqual(scene.root.property('heightLimit'), 180)
            self.assertLessEqual(scene.root.height(), 180)
        finally:
            scene.close()

    def test_relative_xdg_config_home_falls_back_to_home_config(self):
        from PySide6.QtCore import QLocale
        from appearance import _config_root, japanese_ui, settings
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {'HOME': home, 'XDG_CONFIG_HOME': 'relative/config'}):
            expected_root = Path(home) / '.config'
            self.assertEqual(_config_root(), expected_root)
            self.assertEqual(Path(settings().fileName()), expected_root / 'natsc/candidate-ui.ini')
            ui_ini = expected_root / 'natsc/ui.ini'
            ui_ini.parent.mkdir(parents=True)
            ui_ini.write_text('[UI]\nLanguage=ja\n')
            with patch('appearance.QLocale.system', return_value=QLocale('en_US')):
                self.assertTrue(japanese_ui())

    def test_native_wire_pixels(self):
        image = QImage(10, 4, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0xff1c2530)
        msg = frame_message(':1.42', image, 41)
        self.assertEqual(msg.get_member(), 'Frame')
        self.assertEqual(msg.get_destination(), ':1.42')
        body = msg.get_body()
        self.assertEqual(body.get_type_string(), '(iiiuh)')
        w, h, stride, revision, fd_index = body.unpack()
        self.assertEqual((w, h, stride, revision), (10, 4, 40, 41))
        fd = msg.get_unix_fd_list().get(fd_index)
        try:
            self.assertEqual(os.lseek(fd, 0, os.SEEK_CUR), 0)
            self.assertEqual(os.pread(fd, stride * h + 1, 0), bytes(image.constBits()))
        finally:
            os.close(fd)

    def test_native_wire_pixels_partial_write_without_copy(self):
        image = QImage(10, 4, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0xff1c2530)
        real_write = os.write
        seen_types = []
        def chunked_write(fd, buf):
            seen_types.append(type(buf))
            return real_write(fd, buf[:17])
        with patch('panel.os.write', side_effect=chunked_write):
            msg = frame_message(':1.42', image, 42)
        self.assertGreater(len(seen_types), 1)
        self.assertTrue(all(t is memoryview for t in seen_types))
        fd = msg.get_unix_fd_list().get(msg.get_body().unpack()[-1])
        try:
            self.assertEqual(os.pread(fd, 161, 0), bytes(image.constBits()))
        finally:
            os.close(fd)

    def test_zero_binding_loops_and_zero_null_type_errors_on_render_and_close(self):
        import gc
        from PySide6.QtCore import qInstallMessageHandler
        messages = []
        previous = qInstallMessageHandler(lambda _mode, _ctx, msg: messages.append(msg))
        try:
            model = PanelModel(Mock())
            model.update(['候補1', '候補2'], ['1.', '2.'], ['説明文。' * 120, ''], 0,
                         True, True, 'こうほ', '補足', '1 / 2', 81)
            scene = OffscreenScene(model, lambda *_: None)
            scene.enabled = True
            for scale, limit in ((0.85, 600), (1.4, 140), (0.85, 220)):
                model.scale = scale
                model.set_height_limit(limit)
                model.changed.emit()
                scene.render()
            scene.close()
            del model
            gc.collect()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual([m for m in messages if 'Binding loop' in m], [])
        self.assertEqual([m for m in messages if 'TypeError:' in m], [])

    def test_multiline_auxiliary_does_not_collapse_candidate_scroll(self):
        from PySide6.QtQuick import QQuickItem
        model = PanelModel(Mock())
        model.scale = 0.85
        model.set_height_limit(320)
        long_aux = '\n'.join(f'補足行{i} ' + '長文' * 20 for i in range(30))
        model.update(['候補1', '候補2', '候補3'], ['1.', '2.', '3.'], ['', '', ''], 0,
                     False, False, '読み', long_aux, '', 82)
        scene = OffscreenScene(model, lambda *_: None)
        try:
            scene.enabled = True
            scene.render()
            scroll = scene.root.findChild(QQuickItem, 'candidateScroll')
            self.assertGreaterEqual(scroll.height(), 40)
        finally:
            scene.close()

    def test_wayland_wheel_uses_zero_pixel_delta(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent
        model = PanelModel(Mock())
        model.update(['候補1'], ['1.'], ['説明。' * 100], 0, False, False, '', '', '', 83)
        scene = OffscreenScene(model, lambda *_: None)
        captured = []
        try:
            scene.enabled = True
            scene.render()
            with patch('offscreen_scene.QCoreApplication.sendEvent',
                       side_effect=lambda _obj, event: captured.append((type(event), event.pixelDelta(), event.angleDelta()))):
                scene.pointer(4, 0, 15, 83)
                scene.pointer(4, 10, 0, 83)
            self.assertEqual(len(captured), 2)
            self.assertIs(captured[0][0], QWheelEvent)
            self.assertEqual(captured[0][1], QPoint(0, 0))
            self.assertEqual(captured[0][2], QPoint(0, -180))
            self.assertEqual(captured[1][1], QPoint(0, 0))
            self.assertEqual(captured[1][2], QPoint(-120, 0))
        finally:
            scene.close()

    def test_popup_edges(self):
        self.assertEqual(popup_position((20, 30, 1, 20), (272, 300), (0, 0, 1280, 800)), (20, 54))
        self.assertEqual(popup_position((1270, 780, 1, 20), (272, 300), (0, 0, 1280, 800)), (1008, 476))
        self.assertEqual(popup_position((-900, -80, 0, 0), (272, 300), (-800, -100, 800, 600)), (-800, -76))

    def sources(self, root):
        (root / 'candidate-ui').mkdir()
        for name in ('panel.py', 'CandidatePanel.qml', 'anchor.js', 'appearance.py', 'settings.py', 'offscreen_scene.py', 'natscquick.conf'):
            (root / 'candidate-ui' / name).write_bytes((ROOT / 'candidate-ui' / name).read_bytes())
        (root / 'build/candidate-ui').mkdir(parents=True)
        (root / 'build/candidate-ui/libnatscquick.so').write_bytes(b'fake test binary')

    def test_install_backup_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.sources(root)
            data,config,state=(root/name for name in ('data','config','state'))
            with patch.object(installer,'ROOT',root):
                runtime,unit,backup=installer.install(data,config,state)
                self.assertIn('QT_QPA_PLATFORM=xcb',unit.read_text())
                self.assertIn(str(runtime / 'libnatscquick'),(data/'fcitx5/addon/natscquick.conf').read_text())
                self.assertTrue((backup/'manifest.json').exists())
                original=unit.read_bytes()
                original_panel=(runtime/'panel.py').read_bytes()
                (root/'candidate-ui/panel.py').write_text('new')
                real_write=installer.atomic_write
                def fail(path,contents):
                    if path==unit:raise OSError('test publication failure')
                    real_write(path,contents)
                with patch.object(installer,'atomic_write',side_effect=fail):
                    with self.assertRaises(OSError):installer.install(data,config,state)
                self.assertEqual((runtime/'panel.py').read_bytes(),original_panel)
                self.assertEqual(unit.read_bytes(),original)
                unit.unlink();unit.symlink_to(root/'custom.service')
                with self.assertRaisesRegex(RuntimeError,'symlink'):installer.install(data,config,state)

    def test_install_respects_explicit_systemd_dir_despite_config_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.sources(root)
            data, config, state = (root / name for name in ('data', 'config', 'state'))
            custom_dir = root / 'dotfiles/systemd/user'
            config_unit_dir = config / 'systemd/user'
            config_unit_dir.mkdir(parents=True, exist_ok=True)
            (config_unit_dir / 'natsc-candidate-ui.service').symlink_to(custom_dir / 'natsc-candidate-ui.service')
            with patch.object(installer, 'ROOT', root):
                _, unit, _ = installer.install(data, config, state, systemd_dir=custom_dir)
            self.assertEqual(unit, custom_dir / 'natsc-candidate-ui.service')
            self.assertTrue(unit.is_file() and not unit.is_symlink())
            self.assertTrue((config_unit_dir / 'natsc-candidate-ui.service').is_symlink())


if __name__=='__main__':unittest.main()
