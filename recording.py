"""Per-session SQLite storage, legacy CSV replay and the in-memory plot model."""
from contextlib import closing, contextmanager
import csv
from dataclasses import dataclass, replace
from datetime import datetime
import math
import json
import re
import os
import sqlite3
from pathlib import Path
import time

import cv2 as cv
import numpy as np
from detector import Detector
from capture import INTERVAL
from visitors import NAMES
from mission_time import MissionClock, clock_seconds


LEGACY = ("本地时间", "监控秒数", "氧气百分比", "追随者到访", "识别状态", "数字", "圆环")
WITH_PHOTOS = LEGACY + ("游戏时长", "游戏秒数", "截图", "截图字节")
FIELDS = WITH_PHOTOS + ("采样间隔秒",)
PHOTO_NAME = re.compile(r"screenshots/[0-9]+_[0-9]{6}\.(jpg|png)")
SCHEMA = """
    PRAGMA user_version = 1;
    CREATE TABLE session (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        interval_seconds REAL NOT NULL CHECK (interval_seconds >= 1)
    );
    CREATE TABLE samples (
        id INTEGER PRIMARY KEY,
        stamp TEXT NOT NULL, seconds REAL NOT NULL CHECK (seconds >= 0),
        oxygen INTEGER CHECK (oxygen BETWEEN 0 AND 100),
        visitor TEXT NOT NULL, status TEXT NOT NULL, digits INTEGER, ring REAL,
        game_time TEXT NOT NULL, game_seconds INTEGER,
        photo TEXT NOT NULL, photo_bytes INTEGER NOT NULL
    );
"""
QUALITY = {"节省空间": (1280, 60), "均衡": (1920, 80), "高清": (0, 93), "原图": (0, None)}
HISTORY = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "WFMonitor" / "records"
CONFIG = HISTORY.parent / "settings.json"


def parse_interval(value):
    try:
        interval = float(value)
    except (TypeError, ValueError, OverflowError):
        interval = 0.
    if not math.isfinite(interval) or interval < 1:
        raise ValueError("请输入至少 1 秒的记录步长，例如 3 或 1.5。")
    return interval


def gap_limit(interval):
    return interval + max(2., interval * .5)


@dataclass
class Settings:
    directory: Path = HISTORY
    screenshots: bool = False
    quality: str = "均衡"
    limit_mb: int = 0
    interval: float = INTERVAL

    @classmethod
    def load(cls, path=CONFIG):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            folder = Path(data["directory"])
            quality, limit = data.get("quality", "均衡"), int(data.get("limit_mb", 0))
            if (folder.is_absolute() and isinstance(data["screenshots"], bool)
                    and quality in QUALITY and limit >= 0):
                # Old releases defaulted to true. Require an explicit opt-in
                # under the new defaults without discarding folder or quality.
                enabled = "interval" in data and data["screenshots"]
                return cls(folder, enabled, quality, limit, parse_interval(data.get("interval", INTERVAL)))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return cls()

    def save(self, path=CONFIG):
        self.directory.mkdir(parents=True, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"directory": str(self.directory), "quality": self.quality,
                                    "limit_mb": self.limit_mb, "interval": parse_interval(self.interval),
                                    "screenshots": self.screenshots}, ensure_ascii=False),
                        encoding="utf-8")
        temp.replace(path)


def duration(seconds, *, compact=False):
    minutes, sec = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if compact and not hours:
        return f"{minutes:02}:{sec:02}"
    return f"{hours:02}:{minutes:02}:{sec:02}"


def storage_size(size):
    if size < 1024**2:
        return f"{size/1024:.0f} KB"
    if size < 1024**3:
        return f"{size/1024**2:.1f} MB"
    return f"{size/1024**3:.2f} GB"


INTERPOLATED = "前后插值估算"
REVIEWED = "截图复核估算"
OXYGEN_REVIEW = {"暂时无法确认读数", "读数冲突，等待复核", "等待生存任务"}
ABNORMAL_DROP = "下降异常，待插值"
SECONDS_PER_PERCENT = 1.5  # Survival life support drains 40 percentage points per minute.
BREAKS = {"采样结束", "窗口已最小化", "等待游戏启动", "正在定位界面",
          "游戏窗口过小", "窗口过小", "监控已暂停"}


@dataclass
class Point:
    seconds: float
    stamp: str
    value: int | None
    visitor: str
    status: str
    game_time: str = ""
    photo: str = ""
    size: int = 0
    timer_reviewed: bool = False

    @property
    def label(self):
        if self.value is None:
            return "—"
        return ("≈" if "估算" in self.status else "") + f"{self.value}%"


@contextmanager
def history_db(path):
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("无法识别此监控数据库的版本")
            session = db.execute("SELECT interval_seconds FROM session WHERE id=1").fetchone()
            if session is None:
                raise ValueError("此数据库缺少监控设置")
            yield db, parse_interval(session[0])
    except sqlite3.Error as exc:
        raise ValueError(f"无法读取监控数据库，{exc}") from exc


@contextmanager
def history_rows(path):
    """Read either format without migrating or writing to the selected recording."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.reader(stream)
            header = tuple(next(rows, []))
            if header not in (FIELDS, WITH_PHOTOS, LEGACY):
                raise ValueError("请选择 WF Monitor 保存的 CSV 记录")
            yield header, rows, INTERVAL
        return
    with history_db(path) as (db, interval):
        rows = db.execute("""SELECT stamp, seconds, oxygen, visitor, status, digits, ring,
                                    game_time, game_seconds, photo, photo_bytes
                             FROM samples ORDER BY id""")
        yield WITH_PHOTOS, rows, interval


def review_frame(directory, point, original_ring, detector, clock):
    """Read a saved frame once. Timer and oxygen recovery are independent."""
    try:
        path = (directory/point.photo).resolve()
        if not path.is_relative_to(directory.resolve()) or not path.is_file():
            return
        frame = cv.imdecode(np.fromfile(path, np.uint8), cv.IMREAD_COLOR)
        if frame is None:
            return
        result = detector.read(frame)
        if not point.game_time:
            timer = clock.recognize(frame, result.anchor, point.seconds)
            point.game_time = clock.confirm(timer, point.seconds) or ""
            point.timer_reviewed = bool(point.game_time)
        if point.value is not None or point.status not in OXYGEN_REVIEW:
            return
        if point.status == "等待生存任务":
            # v3.1 and earlier never looked for the alternate Survival label.
            if result.anchor is None or result.anchor.template == "label":
                return
            if result.value is not None:
                point.value, point.status = result.value, REVIEWED
            return
        if result.value is None:
            return
        if original_ring:
            original = float(original_ring)
            if not (0 < original < 100 and result.arc_confirmed
                    and abs(original-result.ring) <= 2):
                return
            point.value = int(original)
        elif result.status == "双重校验通过":
            point.value = result.value
        else:
            return
        point.status = REVIEWED
    except (OSError, ValueError, RuntimeError, cv.error):
        return


class Recording:
    def __init__(self, directory=HISTORY, limit_mb=0, interval=INTERVAL):
        self.directory = directory
        self.interval = parse_interval(interval)
        self.points = []
        self.latest_oxygen = None
        self.visits = []
        self.photos = []
        self.photo_error = ""
        self.limit = limit_mb * 1024**2
        self.capped = False
        self.photo_bytes = 0
        self.count = self.total = 0
        self.low = self.high = None
        self._average_minute = None
        self._average_count = 0
        self._average = None
        self.db = self.path = None
        self.error = ""
        self._started = None
        self._elapsed = 0.
        self._seen = {}
        self._left = None
        self._last_game_seconds = None
        self._timer_index = None
        self._pending = []
        self.interpolated = self.reviewed = self.timers_reviewed = 0

    def elapsed(self, now=None):
        if self._started is None:
            return self._elapsed
        return self._elapsed + max(0., (time.monotonic() if now is None else now) - self._started)

    def start(self):
        if self._started is None:
            self._started = time.monotonic()

    def minute_average(self, elapsed, *, final=False):
        """Snapshot the cumulative average without scanning samples or SQLite."""
        minute = int(elapsed // 60)
        if self.count and (final or minute != self._average_minute):
            if self.count != self._average_count:
                self._average = self.total / self.count
                self._average_count = self.count
            self._average_minute = minute
        return self._average

    def live_timer(self, update):
        """Advance missing HUD times by sample steps for display only."""
        if update.game_time or update.reading is None or self._timer_index is None:
            return update.game_time, False
        anchor = self.points[self._timer_index]
        missed = len(self.points)-1-self._timer_index
        if not missed:
            return anchor.game_time, False
        # Accumulate fractional intervals before rounding to whole HUD seconds.
        total = self._last_game_seconds + int(round(missed*self.interval, 9))
        first, _, rest = anchor.game_time.partition(":")
        if ":" in rest:
            hours, rem = divmod(total, 3600)
            return f"{hours:0{len(first)}d}:{rem//60:02d}:{rem%60:02d}", True
        return f"{total//60:0{len(first)}d}:{total%60:02d}", True

    def _count(self, p):
        self.count += 1
        self.interpolated += int(p.status == INTERPOLATED)
        self.reviewed += int(p.status == REVIEWED)
        self.total += p.value
        self.low = min(self.low, p.value) if self.low is not None else p.value
        self.high = max(self.high, p.value) if self.high is not None else p.value

    def _add(self, p):
        # Pending points are shared by the graph, screenshots and visit list.
        # No extrapolation at either end of the session.
        game_seconds = clock_seconds(p.game_time) if p.game_time else None
        if (p.status in BREAKS
                or (self.points and p.seconds-self.points[-1].seconds > gap_limit(self.interval))
                or (game_seconds is not None and self._last_game_seconds is not None
                    and game_seconds < self._last_game_seconds-2)):
            self._left = None
            self._last_game_seconds = None
            self._timer_index = None
            self._pending.clear()
        if game_seconds is not None:
            self._last_game_seconds = game_seconds
            self._timer_index = len(self.points)

        left = self._left
        if left is not None and p.value is not None and p.value < left.value:
            # Measure from the last accepted endpoint, including any missed samples.
            # Round up for the phase of the game's ticks and allow one point of HUD error.
            elapsed = max(0., p.seconds-left.seconds)
            if left.value-p.value > math.ceil(elapsed / SECONDS_PER_PERCENT) + 1:
                p.value, p.status = None, ABNORMAL_DROP

        self.points.append(p)
        self.timers_reviewed += int(p.timer_reviewed)
        if p.photo:
            self.photos.append(p)
            self.photo_bytes += p.size
        if p.visitor:
            self.visits.append(p)
        if p.value is None:
            if self._left is not None:
                self._pending.append((len(self.points), p))
            return []
        # Keep the last accepted reading for display across capture gaps.
        # Only _left is eligible for interpolation and resets at a break.
        self.latest_oxygen = self._left = p
        self._count(p)
        pending, self._pending = self._pending, []
        if not pending or p.seconds <= left.seconds:
            return []
        for _, sample in pending:
            ratio = (sample.seconds-left.seconds)/(p.seconds-left.seconds)
            sample.value = int(left.value + ratio*(p.value-left.value) + .5)
            sample.status = INTERPOLATED
            self._count(sample)
        return pending

    def _write(self, p, digits=None, ring=None, snapshot=None):
        if self.error:
            self._add(p)
            return
        try:
            if self.db is None:
                folder = self.directory / datetime.now().strftime("生存_%Y%m%d_%H%M%S_%f")
                folder.mkdir(parents=True)
                self.path = folder / "监控记录.sqlite3"
                self.db = sqlite3.connect(self.path, timeout=.5)
                with self.db:
                    self.db.executescript(SCHEMA)
                    self.db.execute("INSERT INTO session VALUES (1, ?)", (self.interval,))
            if snapshot and self.limit and self.photo_bytes + len(snapshot) > self.limit:
                self.capped = True
            if snapshot and not self.capped:
                try:
                    ext = "png" if snapshot.startswith(b"\x89PNG") else "jpg"
                    name = f"screenshots/{len(self.points)+1:07d}_{p.stamp[-8:].replace(':','')}.{ext}"
                    target = self.path.parent / name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(snapshot)
                    p.photo, p.size = name, len(snapshot)
                    self.photo_error = ""
                except OSError as exc:
                    self.photo_error = str(exc)
        except (OSError, sqlite3.Error) as exc:
            self.error = str(exc)
        filled = self._add(p)
        if self.error:
            return
        try:
            # A new endpoint and its interpolated predecessors become visible together.
            with self.db:
                self.db.execute("""INSERT INTO samples
                    (id, stamp, seconds, oxygen, visitor, status, digits, ring, game_time,
                     game_seconds, photo, photo_bytes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (len(self.points), p.stamp, p.seconds, p.value, p.visitor, p.status, digits,
                     ring, p.game_time, clock_seconds(p.game_time) if p.game_time else None,
                     p.photo, p.size))
                if filled:
                    self.db.executemany("UPDATE samples SET oxygen=?, status=? WHERE id=?",
                                        ((s.value, s.status, i) for i, s in filled))
        except sqlite3.Error as exc:
            self.error = str(exc)

    def record(self, update):
        if self._started is None or (update.timestamp and update.timestamp < self._started):
            return
        r = update.reading
        if r is None:
            # Window lifecycle notifications are not timed HUD samples.
            self._timer_index = None
        if r is None and (not self.points or self.points[-1].status in BREAKS):
            return
        t = self.elapsed(update.timestamp or None)
        # Keep the last *sighting*, not the first alert. A long fight, a brief
        # obscured name or two simultaneous HUD labels produce just one visit.
        visitor = ""
        if update.visitor:
            if t - self._seen.get(update.visitor, -math.inf) >= 45:
                visitor = update.visitor
            self._seen[update.visitor] = t
        stamp = update.sampled_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        p = Point(t, stamp, r.value if r else None, visitor, update.status, update.game_time)
        self._write(p, r.digits if r else None, r.ring if r else None, update.snapshot)
        if r is not None and p.status == ABNORMAL_DROP:
            # Both live gauges consume the same update after recording.
            # Retain the raw digits, ring and HUD patch for diagnostics.
            update.status = p.status
            update.reading = replace(r, value=None, status=p.status)

    def pause(self):
        if self._started is not None:
            self._elapsed = self.elapsed()
            self._started = None
            if self.points:
                self._write(Point(self._elapsed, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                  None, "", "采样结束"))

    def close(self):
        self.pause()
        if self.db:
            try:
                self.db.close()
            except sqlite3.Error as exc:
                self.error = str(exc)
            self.db = None

    @classmethod
    def load(cls, path, cancelled=None, progress=None):
        obj = cls()
        obj.path = Path(path)
        # Release the database read lock before potentially lengthy screenshot OCR.
        samples = []
        total = 0
        with history_rows(obj.path) as (header, rows, interval):
            obj.interval = interval
            for row in rows:
                if cancelled and cancelled():
                    return None
                if header == LEGACY:
                    row.extend(["", "", "", "0"])
                if header == FIELDS:
                    obj.interval = parse_interval(row.pop())
                stamp, seconds, oxygen, name, status, _, ring, game_time, _, photo, size = row
                if game_time:
                    clock_seconds(game_time)
                if not isinstance(photo, str) or (photo and not PHOTO_NAME.fullmatch(photo)):
                    raise ValueError("无效的截图文件名")
                t = float(seconds)
                v = int(oxygen) if oxygen not in ("", None) else None
                if (not all(isinstance(s, str) for s in (stamp, name, status, game_time))
                        or not math.isfinite(t) or t < obj._elapsed or
                        (v is not None and not 0 <= v <= 100) or (name and name not in NAMES)):
                    raise ValueError("记录中的时间、读数或名称无效")
                obj._elapsed = t
                point = Point(t, stamp, v, name, status, game_time, photo, int(size))
                if status == INTERPOLATED:
                    # An old interpolation may itself have used a misread endpoint.
                    # Rebuild it from accepted observations, never use it as evidence.
                    point.value, point.status = None, "待插值"
                review = bool(photo and (not game_time or (v is None and status in OXYGEN_REVIEW)))
                samples.append((point, ring, review, obj.interval))
                total += int(review)

        detector = Detector() if total else None
        clock = MissionClock() if total else None
        done = 0
        for point, ring, review, interval in samples:
            if cancelled and cancelled():
                return None
            obj.interval = interval
            if clock:
                # Trust recorded timestamps, but do not carry a previous mission's
                # clock across pauses or disconnected stretches.
                if (point.status in BREAKS or
                        (obj.points and point.seconds-obj.points[-1].seconds > gap_limit(obj.interval))):
                    clock.last = clock.pending = None
                if point.game_time:
                    clock.last = clock_seconds(point.game_time), point.seconds
                    clock.pending = None
            if review:
                if progress:
                    progress(done, total)
                review_frame(obj.path.parent, point, ring, detector, clock)
                done += 1
            obj._add(point)
        if progress and total:
            progress(done, total)
        return obj
