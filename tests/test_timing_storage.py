from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

from detector import Reading
from mission_time import MissionClock, clock_seconds
from monitor import Update, encode_image
from recording import QUALITY, Recording, Settings
from chart import segments
from detector import Detector


class ClockTests(unittest.TestCase):
    def test_supplied_timers(self):
        clock = MissionClock()
        with np.load(Path(__file__).with_name("timer_samples.npz")) as data:
            for key, expected in (("a","20:14"),("b","47:13"),("c","56:23")):
                for scale in (1,1.5,2):
                    im = cv.resize(data[key],None,fx=scale,fy=scale)
                    self.assertEqual(clock.recognize(im), expected, (key,scale))
        self.assertIsNone(clock.recognize(np.zeros((100,120,3),np.uint8)))

    def test_formats_and_rollover(self):
        self.assertEqual(clock_seconds("56:23"),3383)
        self.assertEqual(clock_seconds("100:08"),6008)
        self.assertEqual(clock_seconds("01:25:32"),5132)
        with self.assertRaises(ValueError):
            clock_seconds("56:62")
        clock = MissionClock()
        self.assertEqual(clock.confirm("59:59",5),"59:59")
        self.assertEqual(clock.confirm("1:00:02",8),"1:00:02")
        self.assertIsNone(clock.confirm("1:30:05",11))
        self.assertEqual(clock.confirm("1:00:08",14),"1:00:08")
        self.assertIsNone(clock.confirm(None,17))
        self.assertIsNone(clock.confirm("00:01",20))
        self.assertEqual(clock.confirm("00:04",23),"00:04")


class StorageTests(unittest.TestCase):
    def test_defaults_migration_and_explicit_opt_in(self):
        with TemporaryDirectory() as tmp:
            cfg = Path(tmp)/"settings.json"
            self.assertFalse(Settings.load(cfg).screenshots)
            self.assertEqual(Settings.load(cfg).interval,3)
            cfg.write_text(json.dumps(dict(directory=tmp,screenshots=True,quality="高清",limit_mb=50)))
            s = Settings.load(cfg)
            self.assertEqual(s,Settings(Path(tmp),False,"高清",50,3))
            s.screenshots, s.interval = True, 1.5
            s.save(cfg)
            self.assertEqual(Settings.load(cfg),s)
            for step in (0,-1,"text",float("inf")):
                s.interval = step
                with self.assertRaises(ValueError):
                    s.save(cfg)

    def test_bright_frame_live_only_and_configurable_step(self):
        bright = np.load(Path(__file__).with_name("bright_hud.npz"))["hud"]
        f = np.zeros((821,1232,3), np.uint8)
        f[177:313,:136] = bright
        detector = Detector()
        result = detector.read(f)
        self.assertTrue(result.arc_confirmed)
        self.assertEqual(result.value,79)
        self.assertEqual(MissionClock().recognize(f,result.anchor),"68:47")
        with TemporaryDirectory() as tmp:
            rec = Recording(Path(tmp),interval=10)
            rec.start()
            t = rec._started
            rec.record(Update("双重校验通过",reading=Reading(71),timestamp=t))
            rec.record(Update("暂时无法确认读数",reading=Reading(ring=79.4),timestamp=t+10,
                              game_time="68:47",snapshot=encode_image(f,"原图")))
            rec._started -= 11
            rec.pause()
            rec.close()
            raw=rec.path.read_bytes()
            with patch("cv2.imdecode", side_effect=AssertionError):
                replay = Recording.load(rec.path)
            self.assertEqual(replay.interval,10)
            self.assertEqual(replay.photos[0].label,"—")
            self.assertEqual(replay.photos[0].game_time,"68:47")
            self.assertEqual(rec.path.read_bytes(),raw)
            self.assertEqual(len(list(segments(replay.points,replay.interval))),1)

    def test_encoding_options(self):
        frame = np.random.default_rng(7).integers(0,256,(200,2200,4),dtype=np.uint8)
        for quality, (limit,jpeg) in QUALITY.items():
            data = encode_image(frame, quality)
            result = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR)
            self.assertEqual(result.shape[1],limit or 2200)
            if jpeg is None:
                self.assertTrue(np.array_equal(frame[:,:,:3],result))

    @patch("recording.time.monotonic", return_value=100)
    def test_quota_and_settings(self, now):
        with TemporaryDirectory() as tmp:
            config = Path(tmp)/"config.json"
            s = Settings(Path(tmp)/"监控目录",True,"高清",1)
            s.save(config)
            self.assertEqual(Settings.load(config),s)
            rec = Recording(s.directory,s.limit_mb)
            rec.start()
            frame = np.random.default_rng(7).integers(0,256,(500,500,3),dtype=np.uint8)
            image = encode_image(frame,"原图")
            try:
                for v in (72,70,68):
                    rec.record(Update("双重校验通过",reading=Reading(v),
                                      game_time="56:23",snapshot=image))
                    now.return_value += s.interval
            finally:
                rec.close()
            self.assertTrue(rec.capped)
            self.assertEqual(rec.photo_bytes,len(image))
            saved = Recording.load(rec.path)
            self.assertEqual(saved.count,3)
            self.assertEqual(len(saved.photos),1)
            self.assertEqual(saved.points[2].game_time,"56:23")
            self.assertEqual((saved.path.parent / saved.photos[0].photo).read_bytes(),image)
