"""Read-only desktop, LAN and temporary remote dashboards with independent permissions."""
from dataclasses import dataclass, asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import shutil
import socket
from threading import BoundedSemaphore, Lock, Thread
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from quick_tunnel import QuickTunnel
from recording import PHOTO_NAME, storage_size


@dataclass(frozen=True)
class WebConfig:
    enabled: bool = False
    host: str = "0.0.0.0"
    port: int = 3312
    share_photos: bool = False

    def __post_init__(self):
        if type(self.enabled) is not bool or type(self.share_photos) is not bool or not isinstance(self.host, str):
            raise ValueError("无效的 Web 监控配置")
        try:
            host = IPv4Address("127.0.0.1" if self.host == "localhost" else self.host)
        except ValueError:
            raise ValueError("请输入本机 IPv4 地址，例如 0.0.0.0 或 127.0.0.1") from None
        if host.is_multicast or int(host) == 0xffffffff:
            raise ValueError("不能监听组播或广播地址")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("端口应为 1 到 65535 之间的整数")
        object.__setattr__(self, "host", str(host))

    @classmethod
    def load(cls, path):
        try:
            # Older versions persisted the on/off switch. Listening is now opt-in per launch.
            saved = cls(**json.loads(path.read_text(encoding="utf-8")))
            return replace(saved, enabled=False)
        except (TypeError, ValueError, OSError):
            return cls()

    def save(self, path):
        path.parent.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(replace(self, enabled=False))), encoding="utf-8")
        temp.replace(path)

    def urls(self):
        hosts = [self.host]
        if self.host == "0.0.0.0":
            hosts = ["127.0.0.1"]
            try:
                for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM):
                    address = info[4][0]
                    if address not in hosts and not IPv4Address(address).is_loopback:
                        hosts.append(address)
            except OSError:
                pass
        return [f"http://{ip}:{self.port}/" for ip in hosts]


class WebFeed:
    """Publish immutable point data on the UI thread. Clients request only new rows."""
    def __init__(self, share_photos=False):
        self.lock = Lock()
        self.reset(share_photos)

    def reset(self, share_photos=False):
        with self.lock:
            self.share_photos = share_photos
            self.source = self.state = None
            self.rows = []
            self.photos = {}

    def photo(self, session, index):
        with self.lock:
            if self.state and session == self.session and self.share_photos:
                return self.photos.get(index)

    def publish(self, mode, rec, last, settings):
        now = time.monotonic()
        with self.lock:
            if rec is not self.source:
                self.source = rec
                self.session = uuid4().hex
                self.rows = []
                self.photos = {}
                self.revision = 0
                self.last_revision = None
                self.changed_at = 0
                self.timer = None
                self.stamp = ""
            # Interpolation corrects previously published nulls. Invalidate
            # clients' old cursor and reconstruct just the changed tail.
            if self.revision != rec.interpolated:
                self.last_revision = self.revision
                self.revision = rec.interpolated
                while self.rows and self.rows[-1][1] is None:
                    self.rows.pop()
                    self.photos.pop(len(self.rows), None)
                self.changed_at = len(self.rows)
            directory = rec.path.parent if self.share_photos and rec.path else None
            for p in rec.points[len(self.rows):]:
                has_photo = bool(directory and p.photo and PHOTO_NAME.fullmatch(p.photo))
                if has_photo:
                    self.photos[len(self.rows)] = (directory, p.photo)
                self.rows.append((round(p.seconds, 3), p.value, p.status, p.game_time, p.stamp,
                                  p.visitor, has_photo))
                if p.game_time:
                    self.timer = p.game_time
                if p.status != "采样结束":
                    self.stamp = p.stamp
            latest = rec.latest_oxygen
            current = last_oxygen = latest.value if latest else None
            timer, timer_estimated = self.timer, False
            if mode == "active":
                current = last.reading.value if last.reading else None
                timer, timer_estimated = rec.live_timer(last)
            self.published = now
            self.state = dict(
                session=self.session, revision=self.revision, mode=mode, status=last.status,
                elapsed=rec.elapsed(now), interval=settings.interval if mode == "idle" else rec.interval,
                current=current, lastOxygen=last_oxygen, estimated=bool(latest and "估算" in latest.status),
                timer=timer, timerEstimated=timer_estimated, stamp=self.stamp, count=rec.count,
                average=rec.total / rec.count if rec.count else None, low=rec.low, high=rec.high,
                interpolated=rec.interpolated,
                sharePhotos=self.share_photos, photoCount=len(self.photos),
                photoSize=storage_size(rec.photo_bytes) if self.photos else "",
                photoRate=storage_size(rec.photo_bytes * 3600 / len(self.photos) / rec.interval)
                if self.photos else "",
                photoWarning=("已达截图上限" if rec.capped else
                              "截图保存失败" if rec.photo_error or last.detail == "截图编码失败" else "")
                if self.share_photos else "",
                storageError=bool(rec.error))

    def snapshot(self, session="", revision=-1, offset=0):
        with self.lock:
            if self.state is None:
                return None
            result = self.state.copy()
            if result["mode"] == "active":
                result["elapsed"] += time.monotonic()-self.published
            result["elapsed"] = round(result["elapsed"], 3)
            if session != self.session or not 0 <= offset <= len(self.rows):
                offset = 0
            elif revision != self.revision:
                offset = min(offset, self.changed_at) if revision == self.last_revision else 0
            result.update(offset=offset, samples=self.rows[offset:])
            return result


ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"),
          "/monitor.js": ("monitor.js", "text/javascript; charset=utf-8"),
          "/icon.svg": ("icon.svg", "image/svg+xml")}


class Handler(BaseHTTPRequestHandler):
    server_version = "WFMonitor"
    sys_version = ""

    def log_message(self, *_):
        pass  # The windowed executable has no console.

    def headers_for(self, status, mime, length):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.send_header("Connection", "close")
        self.end_headers()

    def reply(self, status, content=b"", mime="text/plain; charset=utf-8"):
        self.headers_for(status, mime, len(content))
        if self.command != "HEAD":
            self.wfile.write(content)

    def send_photo(self, feed, session, index):
        # No filesystem path is accepted from the browser. Resolve on request so
        # history files moved or replaced since publication cannot escape the folder.
        entry = feed.photo(session, index)
        if not entry:
            return self.reply(404)
        directory, name = entry
        try:
            path = directory.resolve(strict=True) / name
            if path.resolve(strict=True) != path or not path.is_file():
                return self.reply(404)
            stream = path.open("rb")
        except (OSError, RuntimeError):
            return self.reply(404)
        with stream:
            png = path.suffix == ".png"
            magic = b"\x89PNG\r\n\x1a\n" if png else b"\xff\xd8\xff"
            if stream.read(len(magic)) != magic or feed.photo(session, index) != entry:
                return self.reply(404)
            self.headers_for(200, "image/png" if png else "image/jpeg", os.fstat(stream.fileno()).st_size)
            if self.command != "HEAD":
                stream.seek(0)
                shutil.copyfileobj(stream, self.wfile)

    def do_GET(self):
        try:
            if self.server.local_only and self.headers.get("Host") != self.server.local_host:
                return self.reply(403)
            # Fail closed while starting, reconnecting or shutting down, including
            # the time between reaching the deadline and terminating cloudflared.
            if self.server.tunnel is not None and not self.server.tunnel.ready:
                return self.reply(503)
            url = urlsplit(self.path)
            route, feed = url.path, self.server.feed
            replay = re.fullmatch(r"/history/([0-9a-f]{32})(/.*)", route)
            if replay and self.server.local_only:
                feed = self.server.replays.get(replay[1])
                if feed is None:
                    return self.reply(410, "该次回放已关闭，请在桌面端的历史记录中重新打开。".encode())
                route = replay[2]
            if route in self.server.assets:
                return self.reply(200, *self.server.assets[route])
            photo = re.fullmatch(r"/api/photo/([0-9a-f]{32})/([0-9]{1,10})", route)
            if photo:
                return self.send_photo(feed, photo[1], int(photo[2]))
            if route != "/api/monitor":
                return self.reply(404)
            query = parse_qs(url.query, max_num_fields=5)
            state = feed.snapshot(query.get("session", [""])[0],
                                  int(query.get("revision", ["-1"])[0]),
                                  int(query.get("offset", ["0"])[0]))
            if state is None:
                return self.reply(503)
            body = json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
            self.reply(200, body, "application/json; charset=utf-8")
        except ValueError:
            self.reply(400)
        except (ConnectionError, TimeoutError):
            pass

    do_HEAD = do_GET

    def do_POST(self):
        self.reply(405)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, config, feed, *, tunnel=None, local_only=False):
        self.feed = feed
        self.tunnel = tunnel
        self.local_only = local_only
        self.replays = {}
        self.slots = BoundedSemaphore(16)
        folder = Path(__file__).with_name("web")
        self.assets = {url: ((folder / name).read_bytes(), mime)
                       for url, (name, mime) in ASSETS.items()}
        address = ("127.0.0.1", 0) if tunnel or local_only else (config.host, config.port)
        super().__init__(address, Handler)
        self.local_host = f"127.0.0.1:{self.server_port}"

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Skip HTTPServer's reverse DNS on the Tk thread.
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address

    def process_request(self, request, client_address):
        request.settimeout(5)
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()


class WebMonitor:
    def __init__(self, path):
        self.path = path
        self.feed = WebFeed()
        self.local_feed = WebFeed(True)
        self.local_server = None
        self.tunnel = self.remote_feed = None
        self.server = None
        self.error = ""
        self.config = WebConfig.load(path)

    def _start(self, config):
        if config.enabled:
            self.feed.reset(config.share_photos)
            server = Server(config, self.feed)
            Thread(target=server.serve_forever, args=(.1,), name="WebMonitor", daemon=True).start()
            self.server = server

    def publish(self, mode, recording, last, settings):
        if self.local_server:
            self.local_feed.publish(mode, recording, last, settings)
        if self.server:
            self.feed.publish(mode, recording, last, settings)
        if self.tunnel and self.tunnel.active:
            self.remote_feed.publish(mode, recording, last, settings)

    @property
    def local_url(self):
        return f"http://{self.local_server.local_host}/" if self.local_server else ""

    def start_local(self):
        """An on-demand view of the desktop data. Never enable LAN or write a config."""
        if self.local_server:
            return
        server = Server(None, self.local_feed, local_only=True)
        try:
            Thread(target=server.serve_forever, args=(.1,), name="LocalWeb", daemon=True).start()
        except RuntimeError:
            server.server_close()
            raise
        self.local_server = server

    def stop_local(self):
        if self.local_server:
            self.forget_history()
            self.local_feed.reset(self.local_feed.share_photos)
            self.local_server.shutdown()
            self.local_server.server_close()
            self.local_server = None

    def history_url(self, recording, last, settings):
        """Give each local replay its own feed, leaving the dashboard and remote feeds live."""
        self.start_local()
        replays = self.local_server.replays
        key = next((k for k, f in replays.items() if f.source.path == recording.path), None)
        feed = WebFeed(self.local_feed.share_photos)
        feed.publish("history", recording, last, settings)
        if key is None and len(replays) >= 8:
            # Closed browser tabs don't notify us. Bound retained full-session data.
            replays.pop(next(iter(replays))).reset()
        key = key or uuid4().hex
        old = replays.get(key)
        replays[key] = feed
        if old:
            old.reset()
        return f"{self.local_url}history/{key}/"

    def forget_history(self, path=None):
        if self.local_server:
            feeds = self.local_server.replays
            for key, feed in list(feeds.items()):
                if path is None or feed.source.path == path:
                    feeds.pop(key).reset()

    def set_local_photos(self, enabled):
        self.local_feed.reset(enabled)
        if self.local_server:
            from monitor import Update
            for feed in self.local_server.replays.values():
                rec, status = feed.source, feed.state["status"]
                feed.reset(enabled)
                feed.publish("history", rec, Update(status), None)

    @property
    def tunnel_phase(self):
        return self.tunnel.status.phase if self.tunnel else "idle"

    def start_tunnel(self, options):
        if self.tunnel and self.tunnel.active:
            raise ValueError("已有临时外网连接，请先关闭。")
        # Use a distinct local-only listener even if LAN sharing is disabled.
        # Never expose another program on a configured or subsequently reused port.
        tunnel = QuickTunnel(options)
        feed = WebFeed(options.share_photos)
        server = Server(None, feed, tunnel=tunnel)

        def cleanup():
            feed.reset()
            server.shutdown()
            server.server_close()

        try:
            Thread(target=server.serve_forever, args=(.1,), name="RemoteWeb", daemon=True).start()
        except RuntimeError:
            server.server_close()
            raise
        try:
            tunnel.start(server.server_port, cleanup)
        except RuntimeError:
            cleanup()
            raise
        self.tunnel, self.remote_feed = tunnel, feed

    def stop_tunnel(self):
        if self.tunnel:
            self.tunnel.stop()
            self.remote_feed.reset()

    def stop(self):
        self.stop_tunnel()
        self.stop_local()
        self._stop_lan()

    def _stop_lan(self):
        if self.server:
            self.feed.reset()
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.feed = WebFeed()

    def apply(self, config):
        if config == self.config and not self.error:
            return
        previous = self.config
        was_running = self.server is not None
        if was_running and config.enabled and (previous.host, previous.port) == (config.host, config.port):
            # Rotate the session and revoke old image URLs without rebinding the TCP port.
            config.save(self.path)
            self.feed.reset(config.share_photos)
            self.config = config
            return
        self._stop_lan()
        try:
            self._start(config)
            config.save(self.path)
        except OSError:
            self._stop_lan()
            if was_running:
                try:
                    self._start(previous)
                except OSError as exc:
                    self.error = str(exc)
            raise
        self.config, self.error = config, ""
