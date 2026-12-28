from pathlib import Path
import csv
import locale
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from chart import oxygen_y, recent_window, segments
from detector import Reading
from monitor import Update
from recording import (ABNORMAL_DROP, FIELDS, INTERPOLATED, LEGACY, WITH_PHOTOS,
                       Point, Recording, duration)
from visitors import NAMES, glyphs, identify, templates


class VisitTests(unittest.TestCase):
    def test_supplied_title_and_transmission_independently(self):
        self.check_supplied_regions()

    def test_supplied_regions_without_simhei(self):
        truetype = ImageFont.truetype

        def yahei_only(file, size):
            if Path(file).name != "msyh.ttc":
                raise OSError("Font not installed")
            return truetype(file, size)

        for cache in (glyphs, templates):
            cache.cache_clear()
            self.addCleanup(cache.cache_clear)
        with patch("visitors.ImageFont.truetype", side_effect=yahei_only):
            self.check_supplied_regions()

    def check_supplied_regions(self):
        with np.load(Path(__file__).with_name("visitor_sample.npz")) as sample:
            for label, x, y in (("title", 431, 39), ("side", 846, 383)):
                a = sample[label]
                frame = np.zeros((614,908,3), np.uint8)
                frame[y:y+a.shape[0],x:x+a.shape[1]] = a
                for scale in (1, 1.5, 2):
                    f = cv.resize(frame, None, fx=scale, fy=scale)
                    self.assertEqual(identify(f), "苦难", (label, scale))

    def test_all_six_names_and_unrelated_text(self):
        for name in (*NAMES, "目标", "击败"):
            text = Image.new("RGB", (640,360))
            ImageDraw.Draw(text).text((320,25), name, fill=(212,182,89), anchor="mm",
                                      font=ImageFont.truetype("msyh.ttc", 19))
            self.assertEqual(identify(np.asarray(text)[:,:,::-1]), name if name in NAMES else None)
        self.assertIsNone(identify(np.zeros((614,908,4), np.uint8)))


class SessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Recording(Path(folder.name))
        self.addCleanup(self.data.close)

    def send(self, second, oxygen, visitor=None):
        sample = Update("采样", reading=Reading(oxygen), visitor=visitor, timestamp=second)
        self.data.record(sample)

    def test_session_directory_with_ascii_locale(self):
        previous = locale.setlocale(locale.LC_CTYPE)
        self.addCleanup(locale.setlocale, locale.LC_CTYPE, previous)
        locale.setlocale(locale.LC_CTYPE, "C")
        self.data._write(Point(0, "10:00:00", 80, "", "数字识别"))
        self.assertRegex(self.data.path.parent.name, r"^生存_\d{8}_\d{6}_\d{6}$")
        self.assertEqual(Recording.load(self.data.path).count, 1)

    @patch("recording.time.monotonic")
    def test_dedup_gaps_and_sqlite(self, now):
        rec = self.data
        now.return_value = 100
        self.send(100, 82)
        self.assertFalse(rec.points)
        rec.start()
        self.send(100, 72, "苦难")
        self.send(103, 70, "苦难")
        self.send(106, None)
        self.send(109, 69, "苦难")
        self.send(112, 67, "暴力")
        self.send(148, 68, "苦难")
        self.send(196, None, "苦难")
        now.return_value = 198
        rec.pause()
        self.send(203, 90)
        self.assertEqual(rec.count, 6)
        self.assertEqual(rec.points[2].label, "≈70%")
        self.assertEqual([p.visitor for p in rec.visits], ["苦难","暴力","苦难"])
        self.assertIsNone(rec.visits[-1].value)
        self.assertEqual(rec.visits[0].value, 72)
        self.assertEqual(Recording.load(rec.path).count, 6)
        now.return_value = 312
        rec.start()
        self.send(313, 0)
        now.return_value = 315
        rec.close()
        history = Recording.load(rec.path)
        self.assertEqual(history.points, rec.points)
        self.assertEqual(history.elapsed(), 101)
        self.assertEqual((history.low,history.high), (0,72))
        self.assertEqual([len(s) for s in segments(rec.points)], [5,1,1])
        self.assertEqual(duration(3723), "01:02:03")

    @patch("recording.time.monotonic")
    def test_multiple_misses_update_sqlite_photos_and_visits(self, now):
        rec = self.data
        now.return_value = 10
        rec.start()
        self.send(10,None)
        self.send(13,70)
        rec.record(Update("暂时无法确认读数", reading=Reading(), visitor="暴力",
                          timestamp=15, snapshot=b"test"))
        self.send(19,None)
        self.assertIsNone(rec.photos[0].value)
        self.assertIsNone(Recording.load(rec.path).points[-1].value)
        self.send(22,88)
        self.assertEqual([p.value for p in rec.points],[None,70,74,82,88])
        self.assertEqual(rec.visits[0].value,74)
        self.assertEqual(rec.photos[0].status,INTERPOLATED)
        self.assertEqual((rec.count,rec.interpolated,rec.low,rec.high),(4,2,70,88))
        self.send(25,None)
        self.send(28,84)
        self.send(31,82)
        now.return_value = 32
        rec.close()
        self.assertEqual(rec.path.suffix, ".sqlite3")
        with closing(sqlite3.connect(rec.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(db.execute("SELECT id,oxygen FROM samples WHERE status=? ORDER BY id",
                                        (INTERPOLATED,)).fetchall(), [(3,74),(4,82),(6,86)])
            self.assertEqual(db.execute("SELECT photo FROM samples WHERE id=3").fetchone(),
                             (rec.photos[0].photo,))
        self.assertEqual(Recording.load(rec.path).points,rec.points)

    @patch("recording.time.monotonic", return_value=100)
    def test_abnormal_drops_wait_for_valid_endpoint_and_keep_raw_evidence(self, now):
        rec = self.data
        rec.start()
        self.send(100, 98)
        self.send(103, None)
        bad = Update("数字识别", reading=Reading(9, "数字识别", digits=9),
                     timestamp=106, visitor="苦难", snapshot=b"test")
        rec.record(bad)
        rec.record(Update("圆环估算", reading=Reading(79, "圆环估算", ring=79.2), timestamp=108))
        self.assertEqual((bad.status, bad.reading.value, bad.reading.digits), (ABNORMAL_DROP, None, 9))
        self.assertEqual((rec.count, rec.low, rec.total, rec.interpolated), (1, 98, 98, 0))
        self.assertEqual([p.value for p in Recording.load(rec.path).points], [98, None, None, None])
        self.send(112, 90)  # 8 points in 12 seconds, including the missing observations.
        self.assertEqual([p.value for p in rec.points], [98, 96, 94, 93, 90])
        self.assertEqual((rec.count, rec.low, rec.total, rec.interpolated), (5, 90, 471, 3))
        self.assertEqual(rec.visits[0].label, "≈94%")
        self.assertEqual(rec.photos[0].status, INTERPOLATED)
        self.assertEqual(rec.db.execute(
            "SELECT oxygen, status, digits, ring FROM samples WHERE id IN (3,4) ORDER BY id"
        ).fetchall(), [(94, INTERPOLATED, 9, None), (93, INTERPOLATED, None, 79.2)])
        now.return_value = 113
        rec.close()
        self.assertEqual(Recording.load(rec.path).points, rec.points)

    def test_drop_limit_tracks_actual_elapsed_time_and_allows_refills(self):
        for step, elapsed, allowed in ((1, 1, 2), (1.5, 1.5, 2), (3, 3, 3),
                                       (3, 4.7, 5), (15, 15, 11)):
            with self.subTest(step=step, elapsed=elapsed):
                rec = Recording(interval=step)
                for t, value in ((0, 50), (elapsed, 50-allowed), (elapsed+step, 100),
                                 (2*elapsed+step, 100-allowed-1)):
                    rec._add(Point(t, "", value, "", "双重校验通过"))
                self.assertEqual([p.value for p in rec.points], [50, 50-allowed, 100, None])
                self.assertEqual(rec.points[-1].status, ABNORMAL_DROP)
                self.assertEqual(rec.interpolated, 0)

    def test_replay_preserves_stored_drops_interpolations_and_gaps(self):
        # Even if a live reading would be rejected, a replay must match the saved record.
        samples = [(0, 98, "圆环估算"), (3.015, 54, INTERPOLATED), (6.031, 9, "数字识别"),
                   (9.047, 96, "双重校验通过"), (12.047, None, "等待生存任务"), (15.062, 91, "圆环估算")]
        path = self.data.directory / "监控记录.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(LEGACY)
            for t, v, status in samples:
                writer.writerow(["", t, v, "", status, "", ""])
        rec = self.data
        rec._write(Point(0, "", 98, "", "圆环估算"))
        with rec.db:
            for t, v, status in samples[1:]:
                rec.db.execute("INSERT INTO samples (stamp,seconds,oxygen,visitor,status,game_time,photo,photo_bytes) "
                               "VALUES ('', ?, ?, '', ?, '', '', 0)", (t, v, status))
        rec.close()
        for source in (path, rec.path):
            with self.subTest(source=source.suffix):
                before = source.read_bytes()
                history = Recording.load(source)
                self.assertEqual([(p.seconds, p.value, p.status) for p in history.points], samples)
                self.assertEqual((history.low, history.interpolated, history.count), (9, 1, 5))
                self.assertEqual(history.latest_oxygen.value, 91)
                self.assertEqual(source.read_bytes(), before)

    def test_legacy_csv_formats_remain_read_only(self):
        path = self.data.directory / "监控记录.csv"
        for header in (LEGACY, WITH_PHOTOS, FIELDS):
            with path.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerow(["10:11:12", 3, 0, "苦难", "数字识别", 0, "", "00:03", 3,
                                 "screenshots/0000001_101112.png", 222, 1.5][:len(header)])
            before = path.read_bytes()
            rec = Recording.load(path)
            self.assertEqual(rec.low, 0)
            self.assertEqual(rec.visits[0].visitor, "苦难")
            self.assertEqual(len(rec.photos), int(header != LEGACY))
            self.assertEqual(rec.interval, 1.5 if header == FIELDS else 3)
            self.assertEqual(path.read_bytes(), before)

    def test_unknown_database_does_not_create_or_alter_storage(self):
        path = self.data.directory / "old.sqlite3"
        with self.assertRaises(ValueError):
            Recording.load(path)
        self.assertFalse(path.exists())
        path.write_bytes(b"not a database")
        with self.assertRaises(ValueError):
            Recording.load(path)
        self.assertEqual(path.read_bytes(), b"not a database")

    @patch("recording.time.monotonic")
    def test_no_fill_across_pause_reset_or_disconnected_session(self, now):
        now.return_value = 10
        rec = self.data
        rec.start()
        self.send(10,52)
        self.send(13,None)
        now.return_value = 14
        rec.pause()
        rec.start()
        self.send(16,70)
        self.send(19,None)
        self.send(30,79)
        rec.record(Update("双重校验通过", reading=Reading(77), timestamp=33, game_time="45:08"))
        self.send(36,None)
        rec.record(Update("双重校验通过", reading=Reading(20), timestamp=39, game_time="00:02"))
        self.assertEqual(rec.interpolated,0)
        self.assertEqual(rec.count,5)
        self.assertEqual(rec.low,20)
        now.return_value = 40
        rec.close()

    def test_desktop_plot_fixed_scale_and_rolling_window(self):
        self.assertEqual([oxygen_y(v, 88) for v in (100, 75, 50, 25, 0)], [0, 22, 44, 66, 88])
        self.assertEqual(recent_window([], 0), (0, 0, []))
        points = [Point(t, "", 93, "", "") for t in (0, 5, 5.5, 8.5, 901, 905.5)]
        self.assertEqual(recent_window(points[:3], 6), (0, 6, points[:3]))
        start, end, tail = recent_window(points, 905.5)
        self.assertEqual((start, end, tail), (5.5, 905.5, points[2:]))
        self.assertEqual([len(s) for s in segments(tail)], [2, 2])
        self.assertEqual(recent_window(points, 1806)[2], [])

    def test_compact_duration_rollover(self):
        for seconds, result in ((0, "00:00"), (66, "01:06"), (3599.9, "59:59"),
                                (3600, "01:00:00"), (1070*60+10, "17:50:10"), (360000, "100:00:00")):
            self.assertEqual(duration(seconds, compact=True), result)
        self.assertEqual(duration(66), "00:01:06")

    def test_desktop_average_uses_cumulative_counts_once_a_minute(self):
        rec = self.data
        self.assertIsNone(rec.minute_average(0))
        rec._add(Point(1, "", 98, "", "数字识别"))
        self.assertEqual(rec.minute_average(1), 98)
        rec._add(Point(4, "", 9, "", "数字识别"))
        rec._add(Point(7, "", 94, "", "数字识别"))
        self.assertEqual((rec.low, rec.count, rec.interpolated), (94, 3, 1))
        self.assertEqual(rec.minute_average(59.99), 98)
        # No iteration or indexing of the history is needed for the snapshot.
        with patch.object(rec, "points", None):
            self.assertEqual(rec.minute_average(60), 96)
        self.assertEqual(rec.minute_average(120), 96)
        rec._add(Point(122, "", 80, "", "数字识别"))
        self.assertEqual(rec.low, 80)
        self.assertEqual(rec.minute_average(126), 96)
        self.assertEqual(rec.minute_average(126, final=True), 92)
        self.assertIsNone(Recording().minute_average(66))

    def test_storage_error_keeps_data(self):
        rec = self.data
        rec.directory = Path(__file__)
        rec.start()
        rec.record(Update("双重校验通过", reading=Reading(83)))
        self.assertTrue(rec.error)
        self.assertEqual(rec.points[0].value,83)
