"""One opt-in, time-limited, email-protected Cloudflare Quick Tunnel per session."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
from urllib.request import urlopen


VERSION = "2026.12.2"
DOWNLOAD = (f"https://github.com/cloudflare/cloudflared/releases/download/{VERSION}/"
            "cloudflared-windows-amd64.exe")
SHA256 = "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"
START_TIMEOUT = 90
PUBLIC_URL = re.compile(r"https://[a-z0-9][a-z0-9-]{0,61}[a-z0-9]\.trycloudflare\.com/?")


@dataclass(frozen=True)
class TunnelOptions:
    email: str
    minutes: int
    share_photos: bool = False

    def __post_init__(self):
        # cloudflared also accepts wildcards and recipient lists. Only allow one mailbox.
        email = self.email.strip() if isinstance(self.email, str) else ""
        name, _, domain = email.partition("@")
        if (not 1 <= len(name) <= 64 or len(email) > 254
                or not re.fullmatch(r"[a-zA-Z0-9_+%-]+(?:\.[a-zA-Z0-9_+%-]+)*", name)
                or not re.fullmatch(r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}", domain)):
            raise ValueError("请填写一个可接收验证码的完整邮箱地址。")
        if type(self.minutes) is not int or not 1 <= self.minutes <= 24 * 60:
            raise ValueError("穿透时长最短 1 分钟，最长 24 小时。")
        if type(self.share_photos) is not bool:
            raise ValueError("无效的截图共享选项。")
        object.__setattr__(self, "email", email)


def check_binary(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise ValueError("cloudflared 文件校验失败，请重新获取客户端。")


def prepare_client():
    """Use the pinned executable, never an arbitrary cloudflared from PATH."""
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        path = root / "cloudflared.exe"
    else:
        path = root / "build" / "cloudflared.exe"
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                target = Path(folder) / path.name
                with urlopen(DOWNLOAD, timeout=20) as response, target.open("wb") as out:
                    for chunk in iter(lambda: response.read(1024 * 1024), b""):
                        out.write(chunk)
                check_binary(target)
                target.replace(path)
    check_binary(path)
    return path


# A private Windows job closes our connector even if the dashboard crashes.
class _JobLimits(ct.Structure):
    _fields_ = [("process_time", ct.c_int64), ("job_time", ct.c_int64),
                ("flags", wt.DWORD), ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t),
                ("active", wt.DWORD), ("affinity", ct.c_size_t), ("priority", wt.DWORD),
                ("scheduling", wt.DWORD), ("io_counters", ct.c_uint64 * 6),
                ("memory_limits", ct.c_size_t * 4)]


_kernel = ct.WinDLL("kernel32", use_last_error=True)
_kernel.CreateJobObjectW.argtypes = [ct.c_void_p, wt.LPCWSTR]
_kernel.CreateJobObjectW.restype = wt.HANDLE
_kernel.SetInformationJobObject.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD]
_kernel.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
_kernel.CloseHandle.argtypes = [wt.HANDLE]


@contextmanager
def connector(command, folder):
    job = _kernel.CreateJobObjectW(None, None)
    if not job:
        raise ct.WinError(ct.get_last_error())
    try:
        limits = _JobLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _kernel.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits)):
            raise ct.WinError(ct.get_last_error())
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("TUNNEL_", "CLOUDFLARED_"))}
        with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            try:
                if not _kernel.AssignProcessToJobObject(job, process._handle):
                    raise ct.WinError(ct.get_last_error())
                yield process
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=3)
    finally:
        _kernel.CloseHandle(job)


@dataclass(frozen=True)
class TunnelStatus:
    phase: str
    message: str = ""
    url: str = ""


class QuickTunnel:
    def __init__(self, options):
        self.options = options
        self.status = TunnelStatus("starting")
        self.started = time.monotonic()
        self.deadline = self.started + options.minutes * 60
        self.cancel = Event()
        self.worker = None

    @property
    def remaining(self):
        return max(0, math.ceil(self.deadline - time.monotonic()))

    @property
    def active(self):
        return self.status.phase in ("starting", "connected", "reconnecting") and not self.cancel.is_set()

    @property
    def ready(self):
        return self.status.phase == "connected" and not self.cancel.is_set() and self.remaining > 0

    def start(self, port, cleanup):
        self.worker = Thread(target=self._run, args=(port, cleanup), name="QuickTunnel", daemon=True)
        self.worker.start()

    def stop(self):
        self.cancel.set()
        self.status = TunnelStatus("stopped")
        if self.worker:
            self.worker.join(timeout=2)

    def _read(self, stream):
        # The pinned client's URL is printed before authentication and edge readiness
        # are confirmed. Never publish it on its own, or forward raw logs to the UI.
        url = ""
        protected = otp = False
        for line in stream:
            if self.cancel.is_set():
                return
            if "Your protected quick Tunnel has been created!" in line:
                protected = True
            elif "Your quick Tunnel has been created!" in line:
                self.status = TunnelStatus("error", "未启用邮箱验证，已停止穿透。")
                return
            elif "Authentication: One-Time PIN" in line:
                otp = True
            elif "trycloudflare.com" in line:
                for word in line.split():
                    if PUBLIC_URL.fullmatch(word):
                        url = word.rstrip("/") + "/"
            elif "Registered tunnel connection" in line:
                if not (url and protected and otp):
                    self.status = TunnelStatus("error", "未确认邮箱保护或临时地址，已停止穿透。")
                    return
                self.status = TunnelStatus("connected", url=url)
            elif self.status.phase == "connected" and any(text in line for text in
                    ("Unregistered tunnel connection", "Retrying connection", "Connection terminated")):
                self.status = TunnelStatus("reconnecting")

    def _run(self, port, cleanup):
        final = TunnelStatus("stopped")
        try:
            client = prepare_client()
            if self.cancel.is_set():
                return
            if not self.remaining:
                final = TunnelStatus("expired")
                return
            with tempfile.TemporaryDirectory(prefix="wf-quick-") as folder:
                # Ignore user-wide named-tunnel routes, credentials and logging settings.
                config = Path(folder) / "quick.yml"
                config.write_text("{}\n", encoding="utf-8")
                command = [str(client), "tunnel", "--config", str(config), "--no-autoupdate",
                           "--url", f"http://127.0.0.1:{port}", "--allowed-mail", self.options.email]
                with connector(command, folder) as process:
                    reader = Thread(target=self._read, args=(process.stdout,), daemon=True)
                    reader.start()
                    # This deadline is independent of Tk, blocking pipe reads and reconnects.
                    while not self.cancel.wait(min(.15, max(0., self.deadline-time.monotonic()))):
                        if not self.remaining:
                            final = TunnelStatus("expired")
                            break
                        if self.status.phase == "error":
                            final = self.status
                            break
                        if process.poll() is not None or not reader.is_alive():
                            final = TunnelStatus("error", "连接已中断，请检查网络后重新开启。")
                            break
                        if self.status.phase == "starting" and time.monotonic()-self.started >= START_TIMEOUT:
                            final = TunnelStatus("error", "连接超时，请检查网络能否访问 Cloudflare。")
                            break
                    self.cancel.set()
                reader.join(timeout=1)
        except ValueError as exc:
            final = TunnelStatus("error", str(exc))
        except (OSError, subprocess.SubprocessError):
            final = TunnelStatus("error", "无法启动 cloudflared，请检查网络、客户端文件及运行权限。")
        finally:
            self.cancel.set()
            self.status = final
            cleanup()
