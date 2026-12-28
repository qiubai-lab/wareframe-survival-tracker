"""Read compact summaries without opening screenshots, and remove one verified session."""
import csv
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import math
from pathlib import Path
import stat
from uuid import uuid4

from mission_time import clock_seconds
from recording import LEGACY, PHOTO_NAME, history_db, history_rows


FILES = ("监控记录.sqlite3", "监控记录.csv")


@dataclass(frozen=True)
class Session:
    path: Path
    signature: tuple
    started: datetime
    mission: int | None
    elapsed: float
    average: float | None
    visits: int
    photos: int
    size: int


def signature(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def linked(path):
    # Windows directory junctions are reparse points, but not necessarily symlinks.
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def csv_summary(path):
    stamp = timer = ""
    elapsed = total = count = visits = photos = size = 0
    with history_rows(path) as (header, rows, _):
        for row in rows:
            if len(row) != len(header):
                raise ValueError("CSV 字段不完整")
            stamp = stamp or row[0]
            elapsed = float(row[1])
            if row[2]:
                total += int(row[2])
                count += 1
            visits += bool(row[3])
            if header != LEGACY:
                timer = row[7] or timer
                if row[9]:
                    photos += 1
                    size += int(row[10])
    return stamp, timer, elapsed, total/count if count else None, visits, photos, size


def summarize(path):
    return _summary(path, signature(path))


@lru_cache(maxsize=512)
def _summary(path, version):
    """Reopening the dialog should not scan unchanged sample tables again."""
    if path.suffix.lower() == ".csv":
        values = csv_summary(path)
    else:
        with history_db(path) as (db, _):
            # Use the last nonempty mission time rather than MAX. A new mission
            # can reset the HUD timer during a single recording.
            values = db.execute("""
                SELECT (SELECT stamp FROM samples ORDER BY id LIMIT 1),
                       (SELECT game_time FROM samples WHERE game_time != '' ORDER BY id DESC LIMIT 1),
                       COALESCE(MAX(seconds), 0), AVG(oxygen),
                       COUNT(NULLIF(visitor, '')), COUNT(NULLIF(photo, '')),
                       COALESCE(SUM(CASE WHEN photo != '' THEN photo_bytes ELSE 0 END), 0)
                FROM samples
            """).fetchone()
    stamp, timer, elapsed, average, visits, photos, size = values
    if (not isinstance(timer, (str, type(None))) or not math.isfinite(elapsed) or elapsed < 0 or size < 0
            or (average is not None and not 0 <= average <= 100)):
        raise ValueError("记录统计异常")
    try:
        started = datetime.strptime(stamp or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            started = datetime.strptime(path.parent.name[:18], "生存_%Y%m%d_%H%M%S")
        except ValueError:
            started = datetime.fromtimestamp(path.stat().st_mtime)
    return Session(path, version, started, clock_seconds(timer) if timer else None, elapsed,
                   average, visits, photos, size)


def scan(directory, exclude=None, cancelled=None):
    """Limit discovery to the selected root and its immediate session directories."""
    root = directory.resolve()
    if not root.exists():
        return [], 0
    current = exclude.resolve() if exclude else None
    sessions, skipped = [], 0
    folders = [root]
    for child in root.iterdir():
        if cancelled and cancelled():
            return [], 0
        try:
            if child.is_dir() and not linked(child) and child.name != "screenshots":
                folders.append(child)
        except OSError:
            skipped += 1
    for folder in folders:
        if cancelled and cancelled():
            break
        for name in FILES:
            path = folder/name
            if path == current:
                continue
            try:
                if path.is_file() and not linked(path):
                    sessions.append(summarize(path))
            except (OSError, ValueError, TypeError, OverflowError, csv.Error):
                skipped += 1
    sessions.sort(key=lambda row: (row.started, row.path.name, row.path.parent.name), reverse=True)
    return sessions, skipped


def photo_names(path):
    with history_rows(path) as (header, rows, _):
        if header == LEGACY:
            return set()
        names = set()
        for row in rows:
            if len(row) != len(header):
                raise ValueError("记录字段不完整，未删除")
            name = row[9]
            if name:
                if not isinstance(name, str) or not PHOTO_NAME.fullmatch(name):
                    raise ValueError("截图路径异常，未删除")
                names.add(name)
        return names


def remove_session(directory, entry, active=None):
    """Remove only the listed file and its own screenshot references, never a tree."""
    root = directory.resolve(strict=True)
    path, folder = entry.path, entry.path.parent
    if (path.name not in FILES or root not in (folder, folder.parent)
            or linked(folder) or linked(path) or path.resolve(strict=True) != path):
        raise ValueError("记录位置已变化，请刷新列表")
    if active and path.samefile(active):
        raise ValueError("无法删除正在监控或暂停中的记录")
    if signature(path) != entry.signature:
        raise ValueError("记录已更新，请刷新后重试")
    names = photo_names(path)
    for name in FILES:
        sibling = folder/name
        if sibling != path and sibling.exists():
            if linked(sibling):
                raise ValueError("同目录存在其他链接，未删除")
            names.difference_update(photo_names(sibling))
    pictures = folder/"screenshots"
    if names and pictures.exists():
        if linked(pictures) or not pictures.is_dir():
            raise ValueError("截图目录异常，未删除")
        for name in names:
            photo = folder/name
            if photo.exists() and (linked(photo) or not photo.is_file()):
                raise ValueError("截图文件异常，未删除")
    # On Windows this also fails before touching photos if another instance
    # still has the SQLite file open. Keep the manifest until cleanup succeeds.
    pending = folder/f".{path.name}.{uuid4().hex}.pending"
    path.rename(pending)
    try:
        if signature(pending) != entry.signature:
            raise ValueError("记录已更新，请刷新后重试")
        for name in names:
            (folder/name).unlink(missing_ok=True)
        pending.unlink()
    except Exception:
        pending.rename(path)
        raise
    for empty in (pictures if names else None, folder if folder != root else None):
        if empty:
            try:
                empty.rmdir()
            except OSError:
                pass  # A folder containing unrelated files must stay intact.
