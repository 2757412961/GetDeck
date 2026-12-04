import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import Qt, QPointF, QTimer, QEventLoop
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication

from automation.config import load_profile
from automation.control import SessionControl, SessionCancelled
from automation.desktop import ConsoleWindow, configure_application
from automation.desktop_model import CalibrationModel


def ready_profile():
    profile = load_profile()
    profile["referenceSize"] = [1000, 600]
    profile["layout"] = {"items": {k: {"source": "manual"} for k in ("extraDeck", "phaseButton", "selfMonster", "selfSpell")}}
    from automation.tests.test_automation import placement_rows
    profile["slots"] = placement_rows(profile)
    profile["layout"]["items"]["activationCard"] = {"source": "manual"}
    profile["calibrated"] = True
    return profile


class ControlTests(unittest.TestCase):
    def test_pause_at_boundary_can_resume_but_pause_during_action_aborts(self):
        control = SessionControl()
        self.assertTrue(control.pause())
        self.assertFalse(control.begin_action())
        control.resume(); self.assertTrue(control.begin_action())
        self.assertFalse(control.pause())
        control.resume()
        with self.assertRaises(SessionCancelled): control.check()

    def test_stop_wakes_a_paused_worker_and_no_stale_action_can_start(self):
        control = SessionControl(); control.pause()
        entered = threading.Event(); stopped = threading.Event()
        def worker():
            try: control.wait_if_paused(lambda event: entered.set())
            except SessionCancelled: stopped.set()
        thread = threading.Thread(target=worker); thread.start()
        self.assertTrue(entered.wait(1))
        control.stop(); thread.join(1)
        self.assertFalse(thread.is_alive()); self.assertTrue(stopped.is_set())
        with self.assertRaises(SessionCancelled): control.begin_action()

    def test_runtime_delivers_frames_and_stop_callback_prevents_further_decisions(self):
        from automation.runtime import run
        control = SessionControl()
        window = Mock(); window.title = "test"; window.is_foreground.return_value = True; window.stop_requested.return_value = False
        window.capture.return_value = np.zeros((600, 1000, 3), dtype=np.uint8)
        vision = Mock(); vision.analyze.return_value = {"cards": [], "hud": {}, "stable": True}
        events, frames = [], []
        def frame(image, result):
            frames.append(image); control.stop("test stop")
        with tempfile.TemporaryDirectory() as directory, patch("automation.runtime.GameWindow", return_value=window), \
             patch("automation.runtime.Vision", return_value=vision), patch("automation.runtime.NodeBridge", side_effect=AssertionError("observe started strategy")), \
             patch("automation.runtime.write_report"), patch("builtins.print"):
            run(load_profile(), "test", directory, control=control, on_frame=frame, on_event=events.append, startup_delay=0)
        self.assertEqual(len(frames), 1)
        self.assertTrue(any(e.get("event") == "stopped" for e in events))
        vision.close.assert_called_once()

    def test_observation_keeps_partial_frames_when_hud_is_unreadable(self):
        from automation.runtime import run
        window = Mock(); window.title = "test"; window.capture.return_value = np.zeros((600, 1000, 3), dtype=np.uint8)
        vision = Mock(); vision.analyze.return_value = {"cards": [], "hud": {}, "stable": True}
        events, frames = [], []
        with tempfile.TemporaryDirectory() as directory, patch("automation.runtime.GameWindow", return_value=window), \
             patch("automation.runtime.Vision", return_value=vision), patch("automation.runtime.NodeBridge", side_effect=AssertionError("observe started strategy")), \
             patch("automation.runtime.write_report"), patch("automation.runtime.time.sleep"), patch("builtins.print"):
            run(load_profile(), "test", directory, max_frames=2, on_event=events.append,
                on_frame=lambda image, result: frames.append(image), startup_delay=0)
        self.assertEqual(len(frames), 2)
        self.assertEqual(sum(e.get("status") == "wait" for e in events), 2)


class CalibrationTests(unittest.TestCase):
    def test_small_or_invalid_crop_does_not_destroy_existing_calibration(self):
        model = CalibrationModel(ready_profile()); model.set_source(np.zeros((600, 1000, 3), dtype=np.uint8), True)
        previous = copy.deepcopy(model.profile)
        with self.assertRaises(ValueError): model.set_viewport([0.1, 0.1, 0.2, 0.2])
        self.assertEqual(model.profile, previous)

    def test_viewport_and_point_edits_use_normalized_coordinates_and_invalidate_saved_state(self):
        model = CalibrationModel(ready_profile()); model.set_source(np.zeros((600, 1000, 3), dtype=np.uint8), True)
        model.set_viewport([0.1, 0.1, 0.9, 0.9])
        self.assertEqual(model.image.shape[:2], (480, 800))
        self.assertFalse(model.profile["calibrated"])
        model.set_point("extraDeck", [0.17, 0.9])
        self.assertEqual(model.profile["layout"]["items"]["extraDeck"]["source"], "manual")

    def test_review_cannot_promote_unknown_targets_but_manual_profile_roundtrips(self):
        model = CalibrationModel()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            self.assertFalse(model.save(path, True))
            self.assertFalse(json.loads(path.read_text(encoding="utf-8"))["calibrated"])
            model.profile = ready_profile()
            self.assertTrue(model.save(path, True))
            self.assertTrue(load_profile(path)["calibrated"])
            self.assertFalse(model.save(path, False))

    def test_slot_edit_updates_geometry_and_rejects_out_of_frame_move(self):
        model = CalibrationModel(ready_profile())
        model.profile["slots"] = {"selfMonster": [{"index": 1, "polygon": [[0.3, 0.4], [0.4, 0.4], [0.4, 0.5], [0.3, 0.5]], "center": [0.35, 0.45], "source": "grid-fit"}]}
        model.move_slot({"region": "selfMonster", "index": 1, "polygon": [[0.32, 0.4], [0.42, 0.4], [0.42, 0.5], [0.32, 0.5]]})
        self.assertAlmostEqual(model.profile["slots"]["selfMonster"][0]["center"][0], 0.37)
        previous = copy.deepcopy(model.profile)
        with self.assertRaises(ValueError): model.move_slot({"region": "selfMonster", "index": 1, "polygon": [[-0.1, 0.4], [0.4, 0.4], [0.4, 0.5], [-0.1, 0.5]]})
        self.assertEqual(model.profile, previous)


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        configure_application(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.window = ConsoleWindow()
        self.window.show(); self.app.processEvents()

    def tearDown(self):
        self.window.close()
        end = time.monotonic() + 3
        while self.window._threads and time.monotonic() < end:
            QTest.qWait(10)
        self.app.processEvents()
        self.assertFalse(self.window._threads)

    def image(self):
        image = np.zeros((600, 1000, 3), dtype=np.uint8)
        self.window.model.set_source(image)
        self.window.current_image = image
        self.window.view.set_frame(image, self.window.model.profile, {})
        self.window._refresh_calibration(); self.app.processEvents()
        return image

    def wait_until(self, predicate, timeout=2000):
        if predicate(): return
        loop = QEventLoop(); timer = QTimer(); timer.setInterval(10)
        timer.timeout.connect(lambda: loop.quit() if predicate() else None)
        QTimer.singleShot(timeout, loop.quit); timer.start(); loop.exec(); timer.stop()
        self.assertTrue(predicate(), "Qt worker did not reach the expected state")

    def test_execution_is_disabled_without_window_and_verified_saved_profile(self):
        self.assertFalse(self.window.observe_button.isEnabled())
        self.assertFalse(self.window.execute_button.isEnabled())
        self.window.windows.addItem("fake", {"hwnd": 1, "title": "fake"}); self.window.windows.setCurrentIndex(1)
        self.assertTrue(self.window.observe_button.isEnabled())
        self.window.reviewed.setChecked(True)
        self.assertFalse(self.window.execute_button.isEnabled())
        self.window.model.profile = ready_profile(); self.window._refresh_calibration()
        self.assertTrue(self.window.execute_button.isEnabled())
        self.window.reviewed.setChecked(False)
        self.assertFalse(self.window.execute_button.isEnabled())

    def test_real_frame_updates_side_tables_and_unknown_identity_stays_unknown(self):
        image = self.image()
        cards = [{"box": [100, 100, 160, 180], "region": "selfMonster", "controller": "self", "cardId": 9575, "name": "霍普"},
                 {"box": [200, 100, 260, 180], "region": "opponentSpell", "controller": "opponent", "cardId": None},
                 {"box": [300, 100, 360, 180], "region": "extraMonsterLeft", "controller": None, "cardId": None}]
        self.window.on_frame(image, {"cards": cards, "hud": {"selfLp": 8000, "opponentLp": 6500, "phase": "main1", "turnNumber": 2}})
        self.assertEqual([t.rowCount() for t in self.window.tables], [1, 1, 1])
        self.assertEqual(self.window.tables[1].item(0, 1).text(), "身份未知")
        self.assertIn("6500", self.window.hud.text())

    def test_point_selection_tracks_scene_coordinates_after_zoom(self):
        self.image(); view = self.window.view
        view.set_mode("point", "extraDeck"); view.scale(1.5, 1.5)
        point = view.viewport().rect().center()
        expected = view.mapToScene(point)
        spy = QSignalSpy(view.point_selected)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        self.assertEqual(spy.count(), 1)
        self.assertAlmostEqual(spy.at(0)[1][0], expected.x() / 1000, places=3)
        self.assertAlmostEqual(self.window.model.profile["points"]["extraDeck"][0], expected.x() / 1000, places=3)

    def test_viewport_gesture_reports_correct_normalized_rectangle(self):
        self.image(); view = self.window.view; view.set_mode("viewport")
        spy = QSignalSpy(view.rectangle_selected)
        # Disconnect production processing so this gesture test never initializes inference models.
        view.rectangle_selected.disconnect(self.window.on_rectangle)
        start, end = view.mapFromScene(QPointF(100, 60)), view.mapFromScene(QPointF(800, 540))
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(view.viewport(), end)
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        self.assertEqual(spy.count(), 1)
        np.testing.assert_allclose(spy.at(0)[1], [0.1, 0.1, 0.8, 0.9], atol=0.003)

    def test_background_task_keeps_qt_event_loop_responsive(self):
        release = threading.Event(); ticks = []
        self.window._task("windows", lambda: release.wait(1) and [])
        QTimer.singleShot(0, lambda: ticks.append(True))
        QTest.qWait(30)
        self.assertTrue(ticks)
        self.assertTrue(self.window._threads)
        release.set()
        end = time.monotonic() + 2
        while self.window._threads and time.monotonic() < end: QTest.qWait(10)
        self.assertFalse(self.window._threads)

    def test_only_confirmed_steps_are_marked_complete(self):
        self.window.on_event({"decision": {"status": "action", "ruleId": "utopia-ftk:sage"}, "step": "sage"})
        self.assertNotIn("✓", self.window.steps.item(0).text())
        self.window.on_event({"decision": {"status": "confirmed", "ruleId": "utopia-ftk:sage"}, "step": "normal"})
        self.assertIn("✓", self.window.steps.item(0).text())
        self.assertNotIn("✓", self.window.steps.item(1).text())

    def test_recalibration_restores_point_edit_mode_even_if_combo_value_did_not_change(self):
        self.image()
        self.window.mode.setCurrentIndex(self.window.mode.findData("point"))
        self.window.select_viewport()
        self.assertEqual(self.window.view.mode, "viewport")
        profile = load_profile(); profile["referenceSize"] = [1000, 600]
        self.window.task_result("layout", profile)
        self.assertEqual(self.window.view.mode, "point")
        self.assertEqual(self.window.view.target, "extraDeck")

    def test_session_buttons_pause_resume_stop_without_touching_real_windows(self):
        original = copy.deepcopy(self.window.model.profile)
        self.window.windows.addItem("fake", {"hwnd": 1, "title": "fake"}); self.window.windows.setCurrentIndex(1)
        def fake_runtime(profile, title, output, execute=False, **options):
            control, emit = options["control"], options["on_event"]
            profile["regions"]["hand"][0] = 0.01  # Runtime receives an isolated copy.
            emit({"event": "ready", "mode": "observe-only"})
            try:
                while True:
                    control.check(); control.wait_if_paused(emit); control.sleep(0.01)
            except SessionCancelled:
                emit({"event": "stopped", "reason": control.reason})
        with patch("automation.runtime.run", side_effect=fake_runtime):
            QTest.mouseClick(self.window.observe_button, Qt.MouseButton.LeftButton)
            self.wait_until(lambda: self.window.status.text() == "仅观察中")
            self.assertFalse(self.window.open_button.isEnabled())
            QTest.mouseClick(self.window.pause_button, Qt.MouseButton.LeftButton)
            self.wait_until(lambda: self.window.status.text() == "已暂停")
            self.assertEqual(self.window.pause_button.text(), "继续")
            QTest.mouseClick(self.window.pause_button, Qt.MouseButton.LeftButton)
            self.wait_until(lambda: self.window.status.text() == "仅观察中")
            QTest.mouseClick(self.window.stop_button, Qt.MouseButton.LeftButton)
            self.wait_until(lambda: self.window.session is None)
        self.assertTrue(self.window.open_button.isEnabled())
        self.assertEqual(self.window.model.profile, original)


if __name__ == "__main__":
    unittest.main()
