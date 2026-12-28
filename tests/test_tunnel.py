"""Exercise the Windows connector lifecycle with a local child process, never a public tunnel."""
from contextlib import contextmanager, ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import cv2 as cv
import numpy as np

from dialogs import address_qr
from monitor import Update
from quick_tunnel import QuickTunnel, TunnelOptions, check_binary, connector
from recording import Point, Recording, Settings
from tests.test_web import unused_port
from web_monitor import WebConfig, WebMonitor


URL = "https://temporary-dashboard-example.trycloudflare.com/"
OPTIONS = TunnelOptions("tenno+monitor@example.com", 60)
PROTECTED = f"""INF | Your protected quick Tunnel has been created!
INF |  {URL.rstrip('/')}  |
INF | Authentication: One-Time PIN (using Cloudflare Access)
INF | Allowed recipients: 1 address
INF Registered tunnel connection connIndex=0"""


class OptionsTests(unittest.TestCase):
    def test_one_mailbox_and_at_most_a_day(self):
        for email in ("", "*@example.com", "a@b", "a@example.com,b@example.com",
                      "a@example.com\nb@example.com", "a @test.com", "a@-test.org"):
            with self.subTest(email=email), self.assertRaises(ValueError):
                TunnelOptions(email, 1)
        for minutes in (0, -1, 1441, 1.5, True, "12"):
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                TunnelOptions(OPTIONS.email, minutes)
        self.assertEqual(TunnelOptions(" user@test.co.uk ", 1).email, "user@test.co.uk")
        self.assertEqual(TunnelOptions(OPTIONS.email, 1440).minutes, 1440)
        self.assertFalse(OPTIONS.share_photos)

    def test_no_qr_or_access_without_pin_confirmation_and_real_hostname(self):
        for log in (PROTECTED.replace("One-Time PIN", "missing"),
                    PROTECTED.replace("protected ", ""),
                    PROTECTED.replace(".com", ".com.example.net"),
                    PROTECTED.replace("https://", "http://"),
                    PROTECTED.split("Registered")[0]):
            with self.subTest(log=log):
                tunnel = QuickTunnel(OPTIONS)
                tunnel._read(log.splitlines())
                self.assertFalse(tunnel.ready)
                self.assertFalse(tunnel.status.url)
        tunnel = QuickTunnel(OPTIONS)
        tunnel._read(PROTECTED.splitlines())
        self.assertTrue(tunnel.ready)
        self.assertEqual(tunnel.status.url, URL)
        qr = np.asarray(address_qr(tunnel.status.url, 216))
        self.assertEqual(cv.QRCodeDetector().detectAndDecode(qr)[0], URL)

    def test_tampered_client_is_rejected_before_execution(self):
        with self.assertRaises(ValueError):
            check_binary(Path(__file__))

    def test_reconnection_keeps_the_original_deadline(self):
        tunnel = QuickTunnel(OPTIONS)
        deadline = tunnel.deadline

        def connection_log():
            yield from PROTECTED.splitlines()
            self.assertTrue(tunnel.ready)
            yield "INF Retrying connection in up to 1s"
            self.assertFalse(tunnel.ready)
            self.assertTrue(tunnel.active)
            self.assertEqual(tunnel.status.phase, "reconnecting")
            self.assertFalse(tunnel.status.url)
            yield "INF Registered tunnel connection connIndex=0"

        tunnel._read(connection_log())
        self.assertTrue(tunnel.ready)
        self.assertEqual(tunnel.status.url, URL)
        self.assertEqual(tunnel.deadline, deadline)


class TunnelTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        self.web = WebMonitor(Path(folder) / "web.json")
        self.log = PROTECTED
        self.child = None
        self.recording = Recording()
        self.recording.path = Path(folder) / "record.sqlite3"
        self.recording._add(Point(0, "", 97, "", "数字识别", photo="screenshots/0001_120000.jpg"))
        stack.enter_context(patch("quick_tunnel.prepare_client", return_value=Path("verified.exe")))
        stack.enter_context(patch("quick_tunnel.connector", self.local_connector))
        stack.callback(self.web.stop)

    @contextmanager
    def local_connector(self, command, folder):
        self.command = command
        origin = urlsplit(command[command.index("--url")+1])
        self.port = origin.port
        self.host = origin.hostname
        code = f"import time;print({self.log!r},flush=True);time.sleep(15)"
        with connector([sys.executable, "-u", "-c", code], folder) as child:
            self.child = child
            yield child

    def start(self, options=OPTIONS):
        self.web.start_tunnel(options)
        self.web.publish("history", self.recording, Update("历史回放"), Settings())
        tunnel = self.web.tunnel
        end = time.monotonic()+4
        while self.child is None or (self.log and tunnel.active and not tunnel.ready):
            self.assertLess(time.monotonic(), end, tunnel.status)
            time.sleep(.02)
        return tunnel

    def request(self):
        client = HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            client.request("GET", "/api/monitor")
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def assert_closed(self, tunnel, phase):
        tunnel.worker.join(3)
        self.assertFalse(tunnel.worker.is_alive())
        self.assertIsNotNone(self.child.poll())
        self.assertFalse(tunnel.ready)
        self.assertFalse(tunnel.status.url)
        self.assertEqual(tunnel.status.phase, phase)
        self.assertIsNone(self.web.remote_feed.snapshot())
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.port), timeout=.25)

    def test_expiry_without_dialog_and_lan_independence(self):
        self.web.apply(WebConfig(True, "127.0.0.1", unused_port(), True))
        tunnel = self.start()
        self.assertTrue(tunnel.ready)
        self.assertEqual(self.host, "127.0.0.1")
        self.assertNotEqual(self.port, self.web.config.port)
        self.assertEqual(self.command[self.command.index("--allowed-mail")+1], OPTIONS.email)
        self.assertTrue(self.web.feed.snapshot()["sharePhotos"])
        code, body = self.request()
        self.assertEqual(code, 200)
        self.assertNotIn(OPTIONS.email.encode(), body)
        self.assertNotIn(URL.encode(), body)
        self.assertFalse(json.loads(body)["sharePhotos"])
        self.assertEqual(json.loads(body)["photoCount"], 0)
        with self.assertRaises(ValueError):
            self.web.start_tunnel(OPTIONS)
        tunnel.deadline = time.monotonic() - .1
        self.assertFalse(tunnel.ready)
        self.assert_closed(tunnel, "expired")
        self.assertIsNotNone(self.web.server)
        self.assertEqual(self.web.feed.snapshot()["current"], 97)

    def test_shutdown_without_enabling_lan(self):
        tunnel = self.start(TunnelOptions(OPTIONS.email, 1440, True))
        self.assertIsNone(self.web.server)
        self.assertEqual(json.loads(self.request()[1])["photoCount"], 1)
        self.web.stop()
        self.assert_closed(tunnel, "stopped")
        self.assertFalse(self.web.path.exists())

    def test_cancel_while_waiting_for_url(self):
        self.log = ""
        tunnel = self.start()
        self.assertEqual(self.request()[0], 503)
        self.web.stop_tunnel()
        self.assert_closed(tunnel, "stopped")

    def test_unprotected_connector_is_closed(self):
        self.log = PROTECTED.replace("protected ", "")
        self.assert_closed(self.start(), "error")

    def test_unexpected_exit_revokes_address(self):
        tunnel = self.start()
        self.child.terminate()
        self.assert_closed(tunnel, "error")

    def test_start_timeout(self):
        self.log = ""
        with patch("quick_tunnel.START_TIMEOUT", 0):
            self.assert_closed(self.start(), "error")
