"""Loopback-only checks for the web dashboard and its incremental feed."""
from http.client import HTTPConnection
from dataclasses import replace
from pathlib import Path
import json
import socket
import tempfile
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np

from detector import Reading
from dialogs import address_qr
from monitor import Update
from recording import ABNORMAL_DROP, INTERPOLATED, Point, Recording, Settings
from web_monitor import WebConfig, WebFeed, WebMonitor


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WebTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"web.json"
        self.web = WebMonitor(self.path)
        self.addCleanup(self.web.stop)
        self.rec = Recording(interval=2)
        self.settings = Settings(interval=1.5)
        self.live = Update("双重校验通过", reading=Reading(73))
        self.config = WebConfig(True, "127.0.0.1", unused_port())

    def request(self, path, method="GET"):
        client = HTTPConnection("127.0.0.1", self.web.config.port, timeout=3)
        try:
            client.request(method, path)
            resp = client.getresponse()
            return resp.status, resp.read()
        finally:
            client.close()

    def test_web_config_and_qr(self):
        self.assertEqual(self.web.config, WebConfig(False,"0.0.0.0",3312))
        self.assertIsNone(self.web.server)
        for host, port in (("127.0.0.1",0),("127.0.0.1",65536),("all",3312),("::",3312),("224.0.0.1",1)):
            with self.assertRaises(ValueError):
                WebConfig(True,host,port)
        self.path.write_text('{"enabled":"false"}')
        self.assertFalse(WebConfig.load(self.path).enabled)
        self.path.write_text('{"enabled":true,"port":3312,"host":"0.0.0.0"}')
        self.assertEqual(WebConfig.load(self.path),WebConfig(False))
        with self.assertRaises(ValueError):
            WebConfig(True, share_photos="false")
        sample = "http://192.168.100.200:3312/"
        self.assertEqual(cv.QRCodeDetector().detectAndDecode(np.asarray(address_qr(sample,152)))[0],sample)

    def test_old_enabled_config_never_starts_lan_without_apply(self):
        old = {"enabled": True, "host": self.config.host, "port": self.config.port,
               "share_photos": True}
        self.path.write_text(json.dumps(old), encoding="utf-8")
        with patch("web_monitor.Server", side_effect=AssertionError):
            web = WebMonitor(self.path)
        self.addCleanup(web.stop)
        self.assertEqual(web.config, WebConfig(False, self.config.host, self.config.port, True))
        self.assertIsNone(web.server)
        web.start_local()
        web.publish("active", self.rec, self.live, self.settings)
        self.assertIsNone(web.server)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), old)
        web.apply(replace(web.config, enabled=True))
        self.assertTrue(web.config.enabled)
        self.assertEqual(web.server.server_port, old["port"])
        self.assertFalse(json.loads(self.path.read_text(encoding="utf-8"))["enabled"])
        web.stop()
        restarted = WebMonitor(self.path)
        self.addCleanup(restarted.stop)
        self.assertIsNone(restarted.server)
        self.assertFalse(restarted.config.enabled)
        self.assertEqual(restarted.config.port, old["port"])

    def test_local_dashboard_is_on_demand_and_independent(self):
        web = self.web
        self.assertEqual(web.local_url, "")
        web.start_local()
        self.assertFalse(self.path.exists())
        self.assertFalse(web.config.enabled)
        self.assertIsNone(web.server)
        self.assertIsNone(web.tunnel)
        port = web.local_server.server_port
        self.assertEqual(web.local_url, f"http://127.0.0.1:{port}/")
        self.assertEqual(web.local_server.server_address, ("127.0.0.1", port))
        web.start_local()
        self.assertEqual(web.local_server.server_port, port)

        def get(path, headers=None):
            conn = HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("GET", path, headers=headers or {})
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        rec = Recording(self.path.parent)
        self.addCleanup(rec.close)
        photo = cv.imencode(".jpg", np.full((35,65,3), 190, np.uint8))[1].tobytes()
        rec._write(Point(0, "10:00:00", 73, "", "数字识别"), snapshot=photo)
        web.apply(self.config)
        web.publish("active", rec, self.live, self.settings)
        self.assertEqual(get("/")[0], 200)
        self.assertEqual(get("/api/monitor", {"Host":"example.org"})[0], 403)
        snapshot = json.loads(get("/api/monitor")[1])
        url = "/api/photo/"+snapshot["session"]+"/0"
        self.assertEqual(get(url), (200, photo))
        self.assertEqual(snapshot["photoCount"], 1)
        self.assertTrue(snapshot["photoSize"])
        self.assertTrue(snapshot["photoRate"])
        self.assertEqual(self.request(url)[0], 404)
        self.assertFalse(web.feed.snapshot()["photoSize"])
        self.assertFalse(web.feed.snapshot()["sharePhotos"])
        web.local_feed.reset(False)
        web.publish("active", rec, self.live, self.settings)
        self.assertEqual(get(url)[0], 404)
        web.stop_local()
        self.assertEqual(web.local_url, "")
        self.assertIsNone(web.local_feed.snapshot())
        self.assertEqual(self.request("/api/monitor")[0], 200)
        web.start_local()
        self.assertFalse(web.local_feed.share_photos)
        web.stop()
        self.assertIsNone(web.local_server)

    def test_replays_have_separate_local_urls_and_revocable_photos(self):
        web = self.web
        web.apply(self.config)
        web.start_local()
        web.publish("active", self.rec, self.live, self.settings)
        def get(path):
            conn = HTTPConnection("127.0.0.1", web.local_server.server_port, timeout=3)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        records = []
        photo = cv.imencode(".jpg", np.full((35,65,3), 190, np.uint8))[1].tobytes()
        for value in (85, 96):
            rec = Recording(self.path.parent)
            rec._write(Point(0, "10:00:00", value, "", "数字识别"), snapshot=photo)
            rec.close()
            url = web.history_url(rec, Update("历史回放"), self.settings)
            records.append((rec, url[len(web.local_url)-1:]))
        (first, one), (_, two) = records
        self.assertNotEqual(one, two)
        self.assertEqual(get(one), get("/"))
        self.assertEqual(self.request(one+"api/monitor")[0], 404)
        self.assertEqual(web.feed.snapshot()["mode"], "active")
        self.assertEqual(json.loads(get("/api/monitor")[1])["current"], 73)
        data = json.loads(get(one+"api/monitor")[1])
        self.assertEqual((data["mode"], data["average"]), ("history", 85))
        self.assertEqual(json.loads(get(two+"api/monitor")[1])["average"], 96)
        image = "api/photo/"+data["session"]+"/0"
        self.assertEqual(get(one+image), (200, photo))
        self.assertEqual(get(two+image)[0], 404)
        web.set_local_photos(False)
        self.assertFalse(json.loads(get(one+"api/monitor")[1])["sharePhotos"])
        self.assertEqual(get(one+image)[0], 404)
        web.forget_history(first.path)
        self.assertEqual(get(one+"api/monitor")[0], 410)
        self.assertEqual(get(two+"api/monitor")[0], 200)
        web.stop_local()
        self.assertEqual(web.feed.snapshot()["mode"], "active")

    def test_routes_and_stop(self):
        self.web.apply(self.config)
        self.assertEqual(WebConfig.load(self.path),replace(self.config, enabled=False))
        self.web.feed.publish("idle",self.rec,Update("尚未开始"),self.settings)
        for url in ["/","/monitor.js","/style.css","/icon.svg"]:
            code, body = self.request(url)
            self.assertEqual(code,200)
            self.assertGreater(len(body),100)
        state = json.loads(self.request("/api/monitor")[1])
        self.assertEqual(state["mode"],"idle")
        self.assertEqual(state["interval"],1.5)
        self.assertIsNone(state["current"])
        self.assertEqual(self.request("/api/monitor?offset=abc")[0],400)
        self.assertEqual(self.request("/api/monitor","POST")[0],405)
        for url in ["/web.json","/settings.json","/screenshots/a.jpg","/../app.py"]:
            self.assertEqual(self.request(url)[0],404)
        self.web.apply(WebConfig())
        self.assertFalse(WebConfig.load(self.path).enabled)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1",self.config.port),timeout=.35)

    def test_conflict_and_reconfigure(self):
        self.web.apply(self.config)
        with socket.socket() as busy:
            busy.bind(("127.0.0.1",0))
            busy.listen()
            conflict = WebConfig(True,"127.0.0.1",busy.getsockname()[1])
            with self.assertRaises(OSError):
                self.web.apply(conflict)
            self.assertEqual(self.web.config, self.config)
            self.assertEqual(self.request("/")[0],200)
        self.web.apply(conflict)
        self.assertEqual(self.request("/")[0],200)
        self.web.stop()
        self.web = WebMonitor(self.path)
        self.addCleanup(self.web.stop)
        self.assertEqual(self.web.config, replace(conflict, enabled=False))
        self.assertIsNone(self.web.server)
        self.web.apply(conflict)
        self.assertEqual(self.request("/")[0],200)

    def test_opt_in_photo_by_session_and_sample(self):
        self.web.apply(self.config)
        rec = Recording(self.path.parent)
        self.addCleanup(rec.close)
        frame = np.full((32,48,3), 180, np.uint8)
        jpg, png = [cv.imencode(ext,frame)[1].tobytes() for ext in (".jpg",".png")]
        rec._write(Point(0, "12:00:00", 72, "", "数字识别"), snapshot=jpg)
        rec._write(Point(3, "12:00:03", None, "苦难", "暂时无法确认读数"), snapshot=png)
        feed = self.web.feed
        feed.publish("active",rec,self.live,self.settings)
        before = feed.snapshot()
        self.assertEqual(before["photoCount"], 0)
        self.assertFalse(before["samples"][0][6])
        self.assertEqual(self.request("/api/photo/"+before["session"]+"/0")[0],404)

        self.web.apply(replace(self.config, share_photos=True))
        self.assertTrue(WebConfig.load(self.path).share_photos)
        feed.publish("active",rec,self.live,self.settings)
        snap = json.loads(self.request("/api/monitor")[1])
        self.assertTrue(snap["sharePhotos"])
        self.assertNotIn("screenshots",json.dumps(snap))
        base = "/api/photo/"+snap["session"]+"/"
        self.assertEqual(self.request(base+"0"), (200,jpg))
        self.assertEqual(self.request(base+"1"), (200,png))
        self.assertEqual(self.request(base+"1","HEAD"), (200,b""))
        rec._write(Point(6, "12:00:06", 76, "", "数字识别"))
        feed.publish("active",rec,self.live,self.settings)
        delta = feed.snapshot(snap["session"],0,2)
        self.assertEqual(delta["offset"],1)
        self.assertEqual(delta["samples"][0][1],74)
        self.assertEqual([s[6] for s in delta["samples"]],[True,False])
        self.assertEqual(self.request(base+"1"), (200,png))
        for invalid in ("2","-1","99999999999999","../0","%2e%2e%2f0","screenshots/0000001_120000.jpg"):
            self.assertEqual(self.request(base+invalid)[0],404)
        rec.close()
        history = Recording.load(rec.path)
        feed.publish("history",history,self.live,self.settings)
        self.assertEqual(self.request(base+"1")[0],404)
        base = "/api/photo/"+feed.snapshot()["session"]+"/"
        self.assertEqual(self.request(base+"1"), (200,png))
        photo = rec.path.parent / rec.points[1].photo
        photo.write_bytes(b"unrelated file")
        self.assertEqual(self.request(base+"1")[0],404)
        photo.unlink()
        self.assertEqual(self.request(base+"1")[0],404)
        self.web.apply(self.config)
        self.assertEqual(self.request(base+"0")[0],404)
        self.assertFalse(WebConfig.load(self.path).share_photos)

    @patch("time.monotonic", return_value=100)
    def test_rejected_drop_cannot_become_web_minimum(self, now):
        rec = Recording(self.path.parent)
        self.addCleanup(rec.close)
        rec.start()
        feed = self.web.feed

        def sample(t, value):
            now.return_value = t
            status = "双重校验通过"
            update = Update(status, reading=Reading(value, status), timestamp=t)
            rec.record(update)
            feed.publish("active", rec, update, self.settings)

        sample(100, 98)
        sample(103, 9)
        snap = feed.snapshot()
        self.assertEqual((snap["current"], snap["status"], snap["low"]), (None, ABNORMAL_DROP, 98))
        self.assertEqual(snap["lastOxygen"], 98)
        self.assertIsNone(snap["samples"][1][1])
        sample(106, 94)
        delta = feed.snapshot(snap["session"], snap["revision"], 2)
        self.assertEqual((delta["offset"], delta["current"], delta["low"]), (1, 94, 94))
        self.assertEqual(delta["lastOxygen"], 94)
        self.assertEqual(delta["samples"][0][1:3], (96, INTERPOLATED))
        self.assertEqual(delta["average"], 96)
        self.assertEqual(delta["interpolated"], 1)
        now.return_value = 107
        rec.close()

    def test_delta_and_repair(self):
        feed = WebFeed()
        rec = self.rec
        rec._add(Point(0,"10:00:00",71,"","双重校验通过","03:10"))
        feed.publish("active",rec,self.live,self.settings)
        snap = feed.snapshot()
        session = snap["session"]
        self.assertEqual(snap["current"],73)
        self.assertEqual(snap["interval"],2)
        self.assertEqual(feed.snapshot(session,0,1)["samples"],[])
        rec._add(Point(2,"10:00:02",None,"焦虑","等待生存任务",photo="screenshots/private.jpg"))
        feed.publish("active",rec,Update("等待生存任务",detail="D:/private"),self.settings)
        delta = feed.snapshot(session,0,1)
        self.assertIsNone(delta["current"])
        self.assertEqual(delta["lastOxygen"],71)
        self.assertEqual(len(delta["samples"]),1)
        self.assertNotIn("private",json.dumps(delta))
        rec._add(Point(4,"10:00:04",75,"","双重校验通过","03:14"))
        feed.publish("paused",rec,Update("已暂停"),self.settings)
        repair=feed.snapshot(session,0,2)
        self.assertEqual(repair["offset"],1)
        self.assertEqual(repair["samples"][0][1],73)
        self.assertEqual(repair["samples"][0][5],"焦虑")
        self.assertEqual(repair["timer"],"03:14")
        self.assertEqual(repair["current"],75)
        feed.publish("history",Recording(),Update("历史回放"),self.settings)
        self.assertNotEqual(feed.snapshot()["session"],session)
        self.assertIsNone(feed.snapshot()["lastOxygen"])
        self.assertEqual(feed.snapshot(session,0,2)["samples"],[])
