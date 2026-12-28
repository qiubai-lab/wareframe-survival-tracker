"""Window lifecycle and a monotonic sampling clock, independent of the UI."""
from dataclasses import dataclass
from datetime import datetime
from threading import Event
import time

import cv2 as cv
from winrt.runtime import ApartmentType, init_apartment, uninit_apartment

from capture import INTERVAL, WindowCapture
from detector import Detector, Reading
from mission_time import MissionClock
from recording import QUALITY
from visitors import identify
from windows import Window, resolve_window


WINDOW_LOST = "抓取窗口已关闭"


@dataclass
class Update:
    status: str
    window: Window | None = None
    reading: Reading | None = None
    sampled_at: str = ""
    detail: str = ""
    visitor: str | None = None
    timestamp: float = 0.
    game_time: str = ""
    snapshot: bytes | None = None


def encode_image(frame, quality):
    limit, jpeg = QUALITY[quality]
    pixels = frame[:, :, :3]
    ratio = limit / max(frame.shape[:2])
    if 0 < ratio < 1:
        pixels = cv.resize(pixels, None, fx=ratio, fy=ratio, interpolation=cv.INTER_AREA)
    if jpeg is None:
        ok, encoded = cv.imencode(".png", pixels, [cv.IMWRITE_PNG_COMPRESSION, 3])
    else:
        ok, encoded = cv.imencode(".jpg", pixels, [cv.IMWRITE_JPEG_QUALITY, jpeg])
    return encoded.tobytes() if ok else None


class Monitor:
    def __init__(self, publish, quality=None, interval=INTERVAL, *, target):
        self.publish = publish
        self.target = target
        self.interval = interval
        self.quality = quality
        self.clock = MissionClock()
        self.paused = Event()
        self.stop = Event()
        self.capture = None
        self.window = None
        self.detector = Detector()
        self.next_sample = 0.0
        self.state = ""

    def _release(self):
        if self.capture is not None:
            self.capture.close()
            self.capture = None
        self.detector.last = None

    def _waiting(self, status, detail=""):
        self._release()
        if self.state != status:
            self.publish(Update(status, self.window, detail=detail,
                                timestamp=time.monotonic()))
            self.state = status

    def _lost(self):
        self.window = None
        self.paused.set()
        self._waiting(WINDOW_LOST, "请重新选择抓取窗口")

    def step(self, now):
        if self.paused.is_set():
            self._waiting("监控已暂停")
            return

        previous = self.window
        current = resolve_window(self.target)
        self.window = current
        if current is None:
            self._lost()
            return
        if current.minimized:
            self._waiting("窗口已最小化")
            return
        if current.width < 160 or current.height < 100:
            self._waiting("游戏窗口过小")
            return
        if (previous is None or (previous.width, previous.height) != (current.width, current.height)
                or self.state == "监控已暂停"):
            self._waiting("正在定位界面")

        if now < self.next_sample:
            return
        self.next_sample = now + self.interval
        if self.capture is None:
            self.capture = WindowCapture(current.hwnd, self.interval)
        frame = self.capture.read()
        if frame is None:
            self._waiting("等待游戏画面", "请保持游戏窗口处于非最小化状态")
            return

        timestamp = time.monotonic()
        sampled = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        result = self.detector.read(frame)
        visitor = identify(frame, result.anchor)
        timer = self.clock.recognize(frame, result.anchor, timestamp) if result.anchor or visitor else None
        quality = self.quality
        image = None
        if quality:
            try:
                image = encode_image(frame, quality)
            except cv.error:
                pass  # A failed encoding must not drop the oxygen reading.
        if self.paused.is_set() or self.stop.is_set():
            return
        latest = resolve_window(current)
        if latest is None:
            self._lost()
            return
        if latest.minimized or (latest.width, latest.height) != (current.width, current.height):
            self._waiting("正在定位界面")
            return
        self.state = result.status
        self.publish(Update(result.status, current, result, sampled,
                            visitor=visitor, timestamp=timestamp, snapshot=image,
                            detail="截图编码失败" if quality and not image else "",
                            game_time=self.clock.confirm(timer, timestamp) or ""))

    def run(self):
        init_apartment(ApartmentType.MULTI_THREADED)
        try:
            while not self.stop.is_set():
                try:
                    self.step(time.monotonic())
                except Exception as exc:
                    # Closing the game or switching display modes can invalidate
                    # a live D3D resource. Report the gap to the dashboard.
                    self._waiting("捕获失败，自动重试", str(exc)[:120])
                delay = self.next_sample - time.monotonic()
                self.stop.wait(min(.3, delay) if delay > 0 else .3)
        finally:
            self._release()
            uninit_apartment()
