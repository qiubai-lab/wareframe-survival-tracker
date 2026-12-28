from pathlib import Path
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

from detector import Detector, Reading
from monitor import Monitor, WINDOW_LOST
from windows import Window, game_rank, resolve_window


class RecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hud = np.load(Path(__file__).with_name("sample.npz"))["hud"]

    def setUp(self):
        self.detector = Detector()

    def test_geometry_changes(self):
        for w, h, x, y, scale in [
            (906, 582, 8, 153, .49),
            (1280, 720, 19, 193, .68),
            (1920, 1080, 20, 269, 1),
            (1920, 1080, 100, 345, 1.5),
            (2560, 1440, 38, 389, 1.37),
            (3440, 1440, 350, 295, 1.25),
            (800, 600, 10, 180, .8)
        ]:
            with self.subTest(width=w, height=h, scale=scale):
                frame = np.full((h, w, 4), 49, np.uint8)
                frame[:31] = 240
                hud = cv.resize(self.hud, None, fx=scale, fy=scale)
                frame[y:y+len(hud), x:x+hud.shape[1], :3] = hud
                result = self.detector.read(frame)
                self.assertIsNotNone(result.value)
                self.assertLessEqual(abs(81 - result.value), 1)
                self.assertAlmostEqual(result.anchor.scale, scale, delta=.05)

    def test_reference_and_missing_hud(self):
        frame = np.zeros((600, 900, 3), np.uint8)
        frame[150:222, 10:174] = self.hud
        for _ in range(2):
            result = self.detector.read(frame)
            self.assertEqual(result.digits, 81)
            self.assertAlmostEqual(result.ring, 81, delta=1)
            self.assertEqual(result.value, 81)
        frame.fill(0)
        self.assertIsNone(self.detector.read(frame).value)
        self.assertIsNone(self.detector.read(frame[:20, :20]).value)

    def test_digit_layout(self):
        # Exercising the parser with ideal glyphs is separate from OCR accuracy.
        with np.load(Path(__file__).parents[1] / "hud.npz") as data:
            digits, percent = data["digits"], data["percent"]
        for n in range(101):
            hud = np.full((72, 164), 42, np.uint8)
            x = 79
            for ch in str(n):
                hud[40:54, x+1:x+11] = digits[int(ch)]
                x += 11
            hud[39:56, x:x+20] = percent
            self.assertEqual(self.detector._read_digits(hud), n)

    def test_conflict_never_reports_a_number(self):
        frame = np.zeros((600, 900, 3), np.uint8)
        frame[150:222, 10:174] = self.hud
        with patch.object(self.detector, "_read_digits", return_value=18):
            self.assertIsNone(self.detector.read(frame).value)
            self.assertIsNone(self.detector.last)

    def test_variable_arc(self):
        y, x = np.indices((72, 164))
        dx, dy = (x-40.5)/27, (y-35.5)/26
        arc = np.arctan2(dx, -dy) % (2*np.pi)
        for n in (0, 1, 7, 28, 50, 63, 90, 99, 100):
            patch_image = np.zeros((72, 164, 3), np.uint8)
            lit = (np.abs(np.hypot(dx, dy)-1) < .1) & (arc < n*np.pi/50)
            patch_image[lit] = 245
            self.assertAlmostEqual(self.detector._read_ring(patch_image), n, delta=1)


class MonitorTests(unittest.TestCase):
    @patch("windows.window_info")
    def test_confirmed_identity_survives_resize_but_not_reuse(self, info):
        target = Window(1, "游戏窗口", 800, 600, False, 123, "Game")
        resized = Window(1, "新的标题", 1280, 720, False, 123, "Game")
        info.return_value = resized
        self.assertEqual(resolve_window(target), resized)
        for other in (Window(2, target.title, 800, 600, False, 123, "Game"),
                      Window(1, target.title, 800, 600, False, 456, "Game"),
                      Window(1, target.title, 800, 600, False, 123, "Other"), None):
            info.return_value = other
            self.assertIsNone(resolve_window(target))

    @patch("monitor.WindowCapture")
    @patch("windows.window_info")
    def test_no_capture_of_other_window_when_target_closes(self, info, capture):
        events = []
        target = Window(37, "星际战甲", 1280, 720, False, 1)
        monitor = Monitor(events.append, target=target)
        info.return_value = Window(37, target.title, 1280, 720, False, 2)
        monitor.step(1)
        self.assertEqual(events[-1].status, WINDOW_LOST)
        info.return_value = target
        monitor.step(4)
        capture.assert_not_called()

    @patch("monitor.encode_image")
    @patch("monitor.WindowCapture")
    @patch("windows.window_info")
    def test_custom_step_no_screenshots(self, info, capture, encode):
        events = []
        info.return_value = Window(32,"星际战甲",900,600,False)
        monitor = Monitor(events.append,interval=1.5,target=info.return_value)
        capture.return_value.read.return_value = np.zeros((120,200,4),np.uint8)
        for t in (0, .8, 1.49, 1.5, 2.99, 3, 4.5):
            monitor.step(t)
        capture.assert_called_once_with(32,1.5)
        self.assertEqual(capture.return_value.read.call_count,4)
        encode.assert_not_called()
        self.assertTrue(all(u.snapshot is None for u in events))

    def test_detection_names(self):
        self.assertGreater(game_rank("星际战甲", ""), 0)
        self.assertGreater(game_rank("Warframe", ""), 0)
        self.assertGreater(game_rank("Warframe [64-bit]", "EvolutionEngine"), 0)
        self.assertFalse(game_rank("Warframe - Chrome", "Chrome_WidgetWin_1"))
        self.assertFalse(game_rank("Warframe Launcher", "Launcher"))

    @patch("monitor.WindowCapture")
    @patch("windows.window_info")
    def test_period_and_lifecycle(self, info, capture):
        events = []
        original = Window(37, "星际战甲", 1280, 720, False)
        monitor = Monitor(events.append, target=original)
        info.return_value = original
        capture.return_value.read.return_value = np.zeros((120, 200, 4), np.uint8)
        with patch.object(monitor.detector, "read", return_value=Reading(67, "双重校验通过")):
            for t in (0, .3, .6, 2.999, 3, 3.2, 4.5, 5.99, 6):
                monitor.step(t)
            self.assertEqual(capture.return_value.read.call_count, 3)
            self.assertEqual(events[-1].reading.value, 67)
            info.return_value = Window(37, original.title, 0, 0, True)
            monitor.step(6.3)
            capture.return_value.close.assert_called_once()
            self.assertIsNone(events[-1].reading)
            info.return_value = Window(37, original.title, 1920, 1080, False)
            monitor.step(7)
            monitor.step(9)
            self.assertEqual(capture.call_count, 2)
            monitor.paused.set()
            monitor.step(12)
            self.assertIsNone(events[-1].reading)
            monitor.paused.clear()
            monitor.step(13)
            self.assertEqual(events[-1].reading.value, 67)
            info.return_value = None
            monitor.step(13.2)
            self.assertIsNone(events[-1].reading)
            self.assertTrue(monitor.paused.is_set())
            info.return_value = Window(42, original.title, 960, 540, False)
            monitor.step(16)
            self.assertEqual(capture.call_args.args[0], 37)
            monitor = Monitor(events.append, target=info.return_value)
            monitor.step(16)
            capture.assert_called_with(42, 3)
            capture.return_value.read.return_value = None
            monitor.step(19)
            self.assertIsNone(events[-1].reading)
