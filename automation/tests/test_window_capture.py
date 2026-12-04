import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from automation.config import load_profile
from automation.control import SessionControl
from automation.runtime import run
from automation.wgc import WgcFrameTimeout
from automation.window import GameWindow


class WindowCaptureTests(unittest.TestCase):
    def test_window_frame_is_cropped_to_calibrated_viewport_without_focus(self):
        window = GameWindow.__new__(GameWindow)
        window.hwnd = 42
        window.profile = {"viewport": [0.25, 0.25, 0.75, 0.75]}
        window.client_geometry = lambda: (101, 130, 600, 400)
        window.frame_geometry = lambda: (100, 100, 602, 431)
        window.user = SimpleNamespace(
            GetAsyncKeyState=lambda key: 0,
            GetForegroundWindow=lambda: 99,
        )
        source = np.zeros((431, 602, 3), dtype=np.uint8)
        source[130, 151] = (10, 20, 30)
        with patch("automation.window.WgcCapture") as backend:
            backend.return_value.__enter__.return_value.grab.return_value = source
            with window.wgc() as grab:
                image = grab()
        self.assertEqual(image.shape, (200, 300, 3))
        self.assertEqual(tuple(image[0, 0]), (10, 20, 30))
        self.assertTrue(image.flags.c_contiguous)
        with self.assertRaises(InterruptedError):
            window.guard()

    def test_unexpected_frame_size_is_rejected(self):
        window = GameWindow.__new__(GameWindow)
        window.hwnd = 42
        window.profile = {"viewport": [0, 0, 1, 1]}
        window.client_geometry = lambda: (10, 15, 600, 400)
        window.frame_geometry = lambda: (9, 0, 602, 416)
        window.user = SimpleNamespace(GetAsyncKeyState=lambda key: 0)
        with patch("automation.window.WgcCapture") as backend:
            backend.return_value.__enter__.return_value.grab.return_value = np.ones((390, 599, 3), dtype=np.uint8)
            with window.wgc() as grab, self.assertRaisesRegex(RuntimeError, "尺寸"):
                grab()

    def test_observer_uses_wgc_without_waiting_for_focus_or_starting_input(self):
        window = Mock(title="test")
        window.stop_requested.return_value = False
        window.is_foreground.side_effect = AssertionError("WGC observation checked focus")
        source = np.full((400, 600, 3), 42, dtype=np.uint8)
        session = MagicMock()
        session.__enter__.return_value = Mock(side_effect=[source, WgcFrameTimeout("no update"), source])
        window.wgc.return_value = session
        vision = Mock()
        vision.analyze.return_value = {"cards": [], "hud": {}}
        frames, events = [], []
        with (tempfile.TemporaryDirectory() as output,
              patch("automation.runtime.GameWindow", return_value=window),
              patch("automation.runtime.Vision", return_value=vision),
              patch("automation.runtime.Executor", side_effect=AssertionError("observation enabled input")),
              patch("automation.runtime.write_report"), patch("builtins.print")):
            run(load_profile(), "test", output, max_frames=2, capture_backend="wgc", control=SessionControl(),
                on_frame=lambda image, _result: frames.append(image), on_event=events.append)
        self.assertEqual(len(frames), 2)
        np.testing.assert_array_equal(frames[0], source)
        capture_events = [event["event"] for event in events if "event" in event]
        self.assertLess(capture_events.index("waiting-frame"), capture_events.index("frame-received"))
        session.__exit__.assert_called_once()

    def test_execution_rejects_wgc(self):
        with self.assertRaisesRegex(ValueError, "mss"):
            run(load_profile(), "test", "unused", execute=True, capture_backend="wgc")
