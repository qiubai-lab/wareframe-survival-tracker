"""Use the bundled HUD glyphs to render long timers, without any player screenshots."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

from detector import Detector, Reading
from mission_time import MissionClock, clock_seconds
from monitor import Update, encode_image
from recording import FIELDS, Point, Recording, Settings
from web_monitor import WebFeed


def timed_frame(text):
    # Place the full line under the original oxygen HUD. Include space to the
    # right for digits that no longer fit under the oxygen label.
    frame = np.zeros((614, 908, 3), np.uint8)
    with np.load(Path(__file__).with_name("sample.npz")) as data:
        frame[145:217, 9:173] = data["hud"]
    with np.load(Path(__file__).parents[1] / "hud.npz") as data:
        sample, digits = data["timer"], data["digits"]
    row = np.full((70, 260), 45, np.uint8)
    row[8:26, 10:54] = sample[:18, :44]
    x = 12.
    for ch in text:
        if ch == ":":
            row[26:42, round(x):round(x)+7] = sample[18:34, 28:35]
            x += 7
        else:
            row[26:41, round(x):round(x)+11] = cv.resize(digits[int(ch)], (11, 15))
            x += 13.5
    frame[223:293, 14:274] = cv.cvtColor(row, cv.COLOR_GRAY2BGR)
    return frame


class LongTimerTests(unittest.TestCase):
    def test_live_estimates_preserve_format_and_do_not_replace_ocr(self):
        for value, interval, expected in (("1059:57", 3, ("1060:00", "1060:03")),
                                          ("9999:59", 1.5, ("10000:00", "10000:02")),
                                          ("09:59:59", 2.5, ("10:00:01", "10:00:04")),
                                          ("00:00", 1, ("00:01", "00:02"))):
            rec, feed = Recording(interval=interval), WebFeed()
            missing = Update("数字识别", reading=Reading(95))
            self.assertEqual(rec.live_timer(missing), ("", False))
            rec._add(Point(0, "", 95, "", "数字识别", value))
            for i, timer in enumerate(expected, 1):
                rec._add(Point(i*interval, "", 95, "", "数字识别"))
                self.assertEqual(rec.live_timer(missing), (timer, True))
                feed.publish("active", rec, missing, Settings())
                snapshot = feed.snapshot()
                self.assertEqual((snapshot["timer"], snapshot["timerEstimated"]), (timer, True))
                self.assertEqual(snapshot["samples"][-1][3], "")
                self.assertFalse(rec.points[-1].game_time or missing.game_time)
            measured = Update("数字识别", reading=Reading(95), game_time="02:59")
            rec._add(Point(3*interval, "", 95, "", measured.status, measured.game_time))
            self.assertEqual(rec.live_timer(measured), ("02:59", False))
            feed.publish("active", rec, measured, Settings())
            self.assertFalse(feed.snapshot()["timerEstimated"])

    def test_display_estimate_resets_after_break_and_sampling_gap(self):
        missed = Update("等待生存任务", reading=Reading())
        for status, seconds in (("采样结束", 3), ("窗口已最小化", 3), ("等待生存任务", 12)):
            rec = Recording()
            rec._add(Point(0, "", 90, "", "数字识别", "1059:57"))
            rec._add(Point(seconds, "", None, "", status))
            rec._add(Point(seconds+3, "", None, "", missed.status))
            self.assertEqual(rec.live_timer(missed), ("", False))

    def test_visible_separator_with_variable_minutes_and_hours(self):
        detector = Detector()
        for text in ("999:59", "1000:00", "1022:32", "12345:56", "100000:01",
                     "123456789:17", "1:00:02", "01:25:32"):
            for scale in (1., 1.5):
                with self.subTest(text=text, scale=scale):
                    frame = cv.resize(timed_frame(text), None, fx=scale, fy=scale)
                    result = detector.read(frame)
                    self.assertIsNotNone(result.anchor)
                    self.assertEqual(MissionClock().recognize(frame, result.anchor), text)

    def test_boundary_and_invalid_seconds(self):
        clock = MissionClock()
        self.assertEqual(clock.confirm("999:59", 0), "999:59")
        self.assertEqual(clock.confirm("1000:02", 3), "1000:02")
        self.assertEqual(clock_seconds("1000:02"), 60002)
        frame = timed_frame("1022:73")
        self.assertIsNone(clock.recognize(frame, Detector().read(frame).anchor))

    def test_sqlite_timer_and_visit_use_stored_values_without_opening_photos(self):
        with TemporaryDirectory() as tmp:
            rec = Recording(Path(tmp))
            rec._write(Point(0, "10:00:00", 95, "", "数字识别", "999:59"))
            for seconds, text in ((3, "1000:02"), (6, "1080:05"), (9, "1000:08")):
                point = Point(seconds, f"10:00:{seconds:02}", 93, "苦难" if seconds == 3 else "", "数字识别")
                rec._write(point, snapshot=encode_image(timed_frame(text), "原图"))
            # A known timer wins even when the image displays a different value.
            rec._write(Point(12, "10:00:12", 93, "", "数字识别", "1000:11"),
                       snapshot=encode_image(timed_frame("1000:12"), "原图"))
            rec._write(Point(15, "10:00:15", 92, "", "数字识别"))
            rec._write(Point(18, "10:00:18", 91, "", "数字识别"), snapshot=b"not an image")
            rec.close()
            before = rec.path.read_bytes()
            with (patch("numpy.fromfile", side_effect=AssertionError),
                  patch("cv2.imdecode", side_effect=AssertionError),
                  patch.object(MissionClock, "recognize", side_effect=AssertionError)):
                replay = Recording.load(rec.path)
            self.assertEqual([p.game_time for p in replay.points],
                             ["999:59", "", "", "", "1000:11", "", ""])
            self.assertEqual([p.value for p in replay.points], [95, 93, 93, 93, 93, 92, 91])
            self.assertEqual(replay.visits[0].game_time, "")
            self.assertEqual(replay.photos[0].status, "数字识别")
            self.assertEqual(replay.photo_bytes, rec.photo_bytes)
            self.assertEqual(rec.path.read_bytes(), before)
            feed = WebFeed(False)
            feed.publish("history", replay, Update("历史回放"), Settings())
            stats = feed.snapshot()
            self.assertEqual(stats["timer"], "1000:11")
            self.assertEqual(stats["samples"][1][3], "")
            self.assertFalse(stats["samples"][1][6])
            result = Recording.load(rec.path, cancelled=iter([False, True]).__next__)
            self.assertIsNone(result)

    def test_csv_unchanged_with_readable_and_missing_photos(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "监控记录.csv"
            photo = "screenshots/0000001_123456.png"
            (root / "screenshots").mkdir()
            (root / photo).write_bytes(encode_image(timed_frame("12345:56"), "原图"))
            with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(FIELDS)
                for i, (timer, status, path) in enumerate((
                        ("01:44", "数字识别", ""),
                        ("", "采样结束", ""),
                        ("", "双重校验通过", photo),
                        ("", "双重校验通过", "screenshots/0000002_123459.png"))):
                    writer.writerow(["", i*3, "" if i == 1 else 96, "", status, "", "", timer,
                                     "", path, 0, 3])
            before = csv_path.read_bytes()
            with patch("numpy.fromfile", side_effect=AssertionError):
                replay = Recording.load(csv_path)
            self.assertEqual([p.game_time for p in replay.points], ["01:44", "", "", ""])
            self.assertEqual(len(replay.photos), 2)
            self.assertEqual(csv_path.read_bytes(), before)
