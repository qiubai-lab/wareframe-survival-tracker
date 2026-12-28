"""Regression cases for the 维生系统 and 生存能力 layouts."""
from pathlib import Path
import tempfile
import unittest

import cv2 as cv
import numpy as np

from detector import Detector, Reading
from mission_time import MissionClock
from monitor import Update, encode_image
from recording import Recording


class LifeSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parent
        cls.frame = np.zeros((706, 1148, 3), np.uint8)
        cls.small = np.zeros((570, 906, 3), np.uint8)
        cls.old = np.zeros_like(cls.frame)
        with np.load(root / "life_support.npz") as data:
            cls.frame[157:262, :114] = data["hud"]
            cls.small[135:218, :92] = data["small"]
        with np.load(root / "sample.npz") as data:
            cls.old[150:222, 10:174] = data["hud"]

    def test_label_switch_and_clock(self):
        detector = Detector()
        clock = MissionClock()
        for image, name, value, timer in (
                (self.old, "生存能力", 81, None),
                (self.frame, "维生系统", 97, "03:30"),
                (self.small, "维生系统", 92, "02:27"),
                (self.frame, "维生系统", 97, "03:30"),
                (self.old, "生存能力", 81, None)):
            result = detector.read(cv.cvtColor(image, cv.COLOR_BGR2BGRA))
            self.assertEqual(result.value, value)
            self.assertEqual(result.anchor.label, name)
            self.assertEqual(result.status, "双重校验通过")
            if timer:
                self.assertEqual(clock.recognize(image, result.anchor), timer)

    def test_scaling_and_missing_readout(self):
        detector = Detector()
        for s in (.75, 1, 1.25, 1.5, 2):
            frame = cv.resize(self.frame, None, fx=s, fy=s)
            reading = detector.read(frame)
            self.assertEqual(reading.value, 97, (s, reading.status, reading.ring))
        only_label = np.zeros_like(self.frame)
        only_label[184:197,55:102] = self.frame[184:197,55:102]
        self.assertIsNone(detector.read(only_label).value)
        self.assertIsNone(detector.read(np.zeros_like(self.frame)).anchor)

    def test_unrecognized_samples_remain_missing_even_with_readable_photos(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = Recording(Path(tmp))
            rec.start()
            try:
                rec.record(Update("等待生存任务", reading=Reading(),
                                  snapshot=encode_image(self.frame, "均衡")))
                rec.record(Update("等待生存任务", reading=Reading(),
                                  snapshot=encode_image(np.zeros_like(self.frame), "均衡")))
            finally:
                rec.close()
            original = rec.path.read_bytes()
            self.assertIsNone(Recording.load(rec.path, cancelled=lambda: True))
            replay = Recording.load(rec.path)
            self.assertEqual(replay.points, rec.points)
            self.assertEqual(replay.photos[0].status, "等待生存任务")
            self.assertIsNone(replay.photos[0].value)
            self.assertEqual(replay.photos[0].game_time, "")
            self.assertIsNone(replay.photos[1].value)
            self.assertEqual(rec.path.read_bytes(), original)
