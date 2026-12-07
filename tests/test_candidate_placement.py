"""Regression checks for width-induced candidate popup movement."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'candidate-ui'))
HAS_QT = importlib.util.find_spec('PySide6') is not None
HAS_GI = importlib.util.find_spec('gi') is not None
if HAS_QT and HAS_GI:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from appearance import read_candidate_width, read_scale, save_appearance, settings, read_move_delay
    from panel import PanelModel, PanelController, popup_position, CompositionOrigin


@unittest.skipUnless(HAS_QT and HAS_GI, 'Requires PySide6 and PyGObject')
class CandidatePlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(patch.dict(os.environ, {'XDG_CONFIG_HOME': self.temp.name}))
        self.model = PanelModel(Mock())

    def update(self, other, selected_note=''):
        self.model.update(['a', other], ['1', '2'], [selected_note, ''], 0,
                          False, False, 'reading', '', '', self.model.revision + 1)

    def positions(self):
        return [popup_position((x, 100, 1, 20), (round(self.model.width * self.model.scale), 200),
                               (0, 0, 1280, 800)) for x in (12, 1260)]

    def test_other_candidate_lengths_do_not_shift_same_caret_popup(self):
        self.update('short')
        initial = self.positions()
        for word in ['長い候補' * 80, 'x', 'medium candidate', '別候補' * 40]:
            self.update(word)
            self.assertFalse(self.model.hasDetails)
            self.assertEqual(self.model.width, 232)
            self.assertEqual(self.positions(), initial)

    def test_details_resize_is_bounded_and_hide_resets_for_new_caret(self):
        self.update('short')
        base = self.positions()
        self.update('short', '説明全文' * 80)
        self.assertTrue(self.model.hasDetails)
        self.assertEqual(self.model.width, 500)
        expanded = self.positions()
        self.assertEqual(expanded[0][0], base[0][0])
        self.assertGreaterEqual(expanded[1][0], 0)
        self.assertLessEqual(expanded[1][0] + round(self.model.width * self.model.scale), 1280)
        self.model.hide()
        self.assertFalse(self.model.hasDetails)
        self.assertEqual(self.model.width, 232)
        self.update('short')
        self.assertEqual(self.positions(), base)
        moved = popup_position((400, 200, 1, 20), (197, 200), (0, 0, 1280, 800))
        self.assertEqual(moved, (400, 224))  # A real caret/window move still follows.

    def test_popup_follows_same_row_caret_and_line_moves(self):
        bounds = (0, 0, 1280, 800)
        for x, y in [(150, 100), (500, 100), (180, 100), (180, 140), (700, 140)]:
            self.assertEqual(popup_position((x, y, 1, 20), (232, 200), bounds),
                             (x, y + 24))
        self.assertEqual(popup_position((1250, 100, 1, 20), (232, 200), bounds),
                         (1048, 124))
        self.assertEqual(popup_position((700, 780, 1, 20), (232, 200), bounds),
                         (700, 576))

    def test_composition_start_tracks_leftmost_caret_and_resets(self):
        origin = CompositionOrigin()
        for x, expected in [(350, 350), (500, 350), (250, 250), (650, 250)]:
            self.assertEqual(origin.position(x, 100), expected)
        self.assertEqual(origin.position(700, 120), 700)
        self.assertEqual(origin.position(400, 120), 400)
        origin.reset()
        self.assertEqual(origin.position(800, 120), 800)
        origin.reset()
        origin.position(150, 100, 20)
        origin.position(500, 120, 20)
        origin.position(150, 100, 20)
        rect = (150, origin.top, 1, origin.bottom - origin.top)
        self.assertEqual(popup_position(rect, (232, 200), (0, 0, 1280, 800)), (150, 144))
        origin.reset()
        origin.position(150, 700, 20)
        origin.position(500, 720, 20)
        origin.position(150, 700, 20)
        rect = (150, origin.top, 1, origin.bottom - origin.top)
        self.assertEqual(popup_position(rect, (232, 200), (0, 0, 1280, 800)), (150, 496))

    def test_no_selection_does_not_open_empty_details(self):
        for cursor in (-1, 10):
            self.model.update(['long' * 100], ['1'], ['explanation'], cursor,
                              False, False, '', '', '', 1)
            self.assertFalse(self.model.hasDetails)
            self.assertEqual(self.model.width, 232)

    def test_viewport_resize_restores_preferred_width(self):
        self.update('short', 'description')
        self.model.set_width_limit(300)
        self.assertEqual(self.model.width, 300)
        self.update('a much longer unselected candidate' * 10, 'description')
        self.assertEqual(self.model.width, 300)
        self.model.set_width_limit(1200)
        self.assertEqual(self.model.width, 500)

    def test_move_delay_settings_validation_and_preservation(self):
        self.assertEqual(read_move_delay(), 80)
        for delay in (0, 80, 200, 500):
            save_appearance(0.85, 232, move_delay=delay)
            self.assertEqual(read_move_delay(), delay)
            save_appearance(0.75, 250)
            self.assertEqual(read_move_delay(), delay)
        before = Path(settings().fileName()).read_bytes()
        for delay in (-1, 501, 80.5, float('nan'), '80'):
            with self.assertRaises(ValueError):
                save_appearance(0.85, 232, move_delay=delay)
            self.assertEqual(Path(settings().fileName()).read_bytes(), before)
        for raw, expected in [('bad', 80), (float('nan'), 80), (-10, 0), (1000, 500)]:
            config = settings()
            config.setValue('Appearance/MoveDelayMs', raw)
            config.sync()
            self.assertEqual(read_move_delay(), expected)

    def test_width_setting_preserves_scale_and_invalid_input_is_atomic(self):
        self.assertEqual(read_candidate_width(), 232)
        for scale, width in [(0.25, 160), (1.4, 400), (0.85, 232)]:
            save_appearance(scale, width)
            self.assertEqual((read_scale(), read_candidate_width()), (scale, width))
        for scale, width in [(0.2, 180), (0.85, 159), (0.85, 401), (float('nan'), 200)]:
            with self.assertRaises(ValueError):
                save_appearance(scale, width)
            self.assertEqual((read_scale(), read_candidate_width()), (0.85, 232))
        config = settings()
        config.setValue('Appearance/CandidateWidth', 'bad'); config.sync()
        self.assertEqual(read_candidate_width(), 232)
        config.setValue('Appearance/CandidateWidth', 999); config.sync()
        self.assertEqual(read_candidate_width(), 400)


class _FakeView:
    def __init__(self, width=200, height=160):
        self._x = self._y = 0
        self._w, self._h = width, height
        self._visible = False
    def x(self): return self._x
    def y(self): return self._y
    def width(self): return self._w
    def height(self): return self._h
    def isVisible(self): return self._visible
    def setPosition(self, x, y): self._x, self._y = x, y
    def show(self): self._visible = True
    def hide(self): self._visible = False


class _FakeNative:
    def __init__(self):
        self.enabled = False
        self.scheduled = 0
        self.pointers = []
    def schedule(self): self.scheduled += 1
    def pointer(self, *args): self.pointers.append(args)


@unittest.skipUnless(HAS_QT and HAS_GI, 'Requires PySide6 and PyGObject')
class PanelControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(patch.dict(os.environ, {'XDG_CONFIG_HOME': self.temp.name}))
        self.model = PanelModel(Mock())
        self.view = _FakeView()
        self.native = _FakeNative()
        self.bounds = (0, 0, 1280, 800)
        self.available = []
        self.controller = PanelController(
            self.model, self.view, self.native,
            screen_bounds=lambda *_: self.bounds,
            set_available=self.available.append,
            move_delay=50,
            on_anchor_ready=lambda: None,
        )
        self.controller.fcitx_owner = ':1.10'
        self.controller.kwin_owner = ':1.20'

    def _show(self, x=200, y=100, composing=False):
        self.controller.dispatch(':1.10', 'Composition', (composing,))
        self.controller.dispatch(':1.10', 'Spot', (x, y, 1, 20, False, 1.0))
        self.controller.dispatch(':1.10', 'Update', (['a', 'b'], ['1', '2'], ['', ''], 0, False, False, 'r', '', '', 1))

    def test_free_height_below_100_hides_composing_panel(self):
        self.bounds = (0, 0, 1280, 180)
        self._show(x=100, y=90, composing=True)
        self.assertFalse(self.view.isVisible())
        self.assertFalse(self.controller.move_timer.isActive())
        self.bounds = (0, 0, 1280, 400)
        self.controller.place()
        self.assertTrue(self.view.isVisible())

    def test_overlaps_preedit_moves_immediately(self):
        self._show(x=200, y=300, composing=True)
        self.assertTrue(self.view.isVisible())
        self.assertEqual(self.view.y(), 324)
        self.controller.dispatch(':1.10', 'Spot', (200, 340, 1, 20, False, 1.0))
        self.assertFalse(self.controller.move_timer.isActive())
        self.assertEqual(self.view.y(), 364)

    def test_move_timer_coalesces_and_reset_anchor_flushes(self):
        self._show(x=200, y=100, composing=False)
        self.assertEqual((self.view.x(), self.view.y()), (200, 124))
        self.controller.dispatch(':1.10', 'Spot', (350, 100, 1, 20, False, 1.0))
        self.assertTrue(self.controller.move_timer.isActive())
        self.assertEqual(self.view.x(), 200)
        self.controller.dispatch(':1.10', 'Spot', (420, 100, 1, 20, False, 1.0))
        self.assertEqual(self.controller.pending_position, (420, 124))
        self.assertEqual(self.view.x(), 200)
        QTest.qWait(90)
        self.assertEqual(self.view.x(), 420)
        self.controller.dispatch(':1.10', 'Spot', (500, 100, 1, 20, False, 1.0))
        self.assertTrue(self.controller.move_timer.isActive())
        self.assertEqual(self.view.x(), 420)
        self.controller.dispatch(':1.10', 'ResetAnchor', ())
        self.assertFalse(self.controller.move_timer.isActive())
        self.assertIsNone(self.controller.pending_position)
        self.assertEqual(self.view.x(), 500)

    def test_active_window_sender_and_json_validation(self):
        self._show(x=100, y=100, composing=False)
        for sender, method, args in [
            (':1.99', 'Update', ([], [], [], -1, False, False, '', '', '', 2)),
            (':1.10', 'ActiveWindow', ('null',)),
            (':1.20', 'Hide', ()),
        ]:
            with self.assertRaises(PermissionError):
                self.controller.dispatch(sender, method, args)
            self.assertTrue(self.view.isVisible())
        for bad in ('{invalid', '[1, 2]', '{"x": true, "y": 0, "width": 10, "height": 10}',
                    '{"x": 0, "y": 0, "width": 10}'):
            self._show(x=100, y=100, composing=False)
            with self.assertRaises(ValueError):
                self.controller.dispatch(':1.20', 'ActiveWindow', (bad,))
            self.assertFalse(self.model.shown)
            self.assertFalse(self.view.isVisible())
        self.controller.dispatch(':1.20', 'ActiveWindow', ('{"id": "w1", "x": 40, "y": 50, "width": 800, "height": 600}',))
        self.assertTrue(self.controller.anchor_ready)
        self.assertEqual(self.available, [True])
        self.controller.dispatch(':1.10', 'Spot', (10, 20, 1, 16, True, 1.0))
        self.controller.dispatch(':1.10', 'Update', (['a'], ['1'], [''], 0, False, False, 'r', '', '', 2))
        self.assertEqual((self.view.x(), self.view.y()), (50, 90))
        self.controller.dispatch(':1.10', 'Spot', (300, 20, 1, 16, True, 1.0))
        self.assertTrue(self.controller.move_timer.isActive())
        self.controller.dispatch(':1.20', 'ActiveWindow', ('{"id": "w2", "x": 40, "y": 50, "width": 800, "height": 600}',))
        self.assertFalse(self.controller.move_timer.isActive())
        self.assertEqual((self.view.x(), self.view.y()), (340, 90))

    def test_native_switching_and_bounds(self):
        self._show(x=100, y=100, composing=False)
        self.controller.dispatch(':1.20', 'ActiveWindow', ('{"id": "w1", "x": 10, "y": 10, "width": 600, "height": 500}',))
        self.assertTrue(self.view.isVisible())
        self.controller.dispatch(':1.10', 'Native', (True,))
        self.assertTrue(self.native.enabled)
        self.assertEqual(self.native.scheduled, 1)
        self.assertFalse(self.view.isVisible())
        self.assertEqual(self.model.height_limit, 776)
        self.controller.dispatch(':1.10', 'Native', (True,))
        self.assertEqual(self.native.scheduled, 1)
        self.controller.dispatch(':1.10', 'Native', (False,))
        self.assertFalse(self.native.enabled)
        self.assertTrue(self.view.isVisible())

    def test_out_of_bounds_resize_bypasses_move_timer(self):
        self._show(x=1050, y=100, composing=False)
        self.assertEqual((self.view.x(), self.view.y()), (1050, 124))
        self.assertFalse(self.controller.move_timer.isActive())
        self.view._w = 425
        self.controller.place()
        self.assertFalse(self.controller.move_timer.isActive())
        self.assertEqual(self.view.x(), 1280 - 425)
        self._show(x=200, y=600, composing=False)
        self.controller.dispatch(':1.10', 'ResetAnchor', ())
        self.controller.place()
        self.assertEqual(self.view.y(), 624)
        self.view._h = 260
        self.controller.place()
        self.assertFalse(self.controller.move_timer.isActive())
        self.assertLessEqual(self.view.y() + self.view.height(), 800)

    def test_native_bounds_uses_window_center_with_fallback(self):
        import math
        queries = []
        def screen_bounds(x, y):
            queries.append((x, y))
            return (1280, 0, 1920, 1080) if x >= 1280 else (0, 0, 1280, 800)
        self.controller.screen_bounds = screen_bounds
        self._show(x=100, y=100, composing=False)
        self.controller.dispatch(':1.10', 'Native', (True,))
        self.controller.dispatch(':1.20', 'ActiveWindow', ('{"id": "w1", "x": 1272, "y": 10, "width": 1000, "height": 800}',))
        self.assertIn((1772.0, 410.0), queries)
        self.assertEqual(self.model.height_limit, 1056)
        self.assertEqual(self.model.width_limit, math.floor((1920 - 24) / self.model.scale))

        queries.clear()
        def fallback_bounds(x, y):
            queries.append((x, y))
            return None if (x, y) == (510.0, 320.0) else (0, 0, 1000, 700)
        self.controller.screen_bounds = fallback_bounds
        self.controller.dispatch(':1.20', 'ActiveWindow', ('{"id": "w2", "x": 10, "y": 20, "width": 1000, "height": 600}',))
        self.assertEqual(queries, [(510.0, 320.0), (10, 20)])
        self.assertEqual(self.model.height_limit, 676)

    def test_panel_model_action_targets_fcitx_owner_and_handles_dbus_errors(self):
        from gi.repository import GLib
        bus = Mock()
        model = PanelModel(bus)
        controller = PanelController(model, _FakeView(), _FakeNative(), screen_bounds=lambda *_: self.bounds, on_anchor_ready=lambda: None)
        controller.fcitx_owner = ':1.77'
        model.update(['a', 'b'], ['1', '2'], ['', ''], 0, False, True, 'r', '', '', 5)
        model.choose(1)
        self.assertEqual(bus.emit_signal.call_args.args[0], ':1.77')
        bus.emit_signal.side_effect = GLib.Error('disconnected')
        model.page(1)


if __name__ == '__main__':
    unittest.main()
