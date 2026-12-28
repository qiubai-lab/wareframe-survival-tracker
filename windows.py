"""Enumerate visible window metadata and validate a confirmed capture target."""
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import re
import os


user32 = ct.WinDLL("user32", use_last_error=True)
EnumProc = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [EnumProc, wt.LPARAM]
user32.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
user32.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
dwm = ct.WinDLL("dwmapi")
dwm.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
for fn in (user32.IsWindowVisible, user32.IsIconic, user32.IsWindow):
    fn.argtypes = [wt.HWND]
for fn in (user32.GetWindowTextW, user32.GetClassNameW):
    fn.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    width: int
    height: int
    minimized: bool
    pid: int = 0
    class_name: str = ""

    @property
    def identity(self):
        return self.hwnd, self.pid, self.class_name

    @property
    def rank(self):
        return game_rank(self.title, self.class_name)


def enable_dpi_awareness():
    # Use physical pixels when crossing monitors with different display scales.
    user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4))


def window_info(hwnd):
    pid = wt.DWORD()
    if not user32.GetWindowThreadProcessId(hwnd, ct.byref(pid)):
        return None
    rect = wt.RECT()
    if not user32.IsWindowVisible(hwnd) or not user32.GetClientRect(hwnd, ct.byref(rect)):
        return None
    text = ct.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, text, len(text))
    name = ct.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, name, len(name))
    return Window(hwnd, text.value.strip(), rect.right, rect.bottom, bool(user32.IsIconic(hwnd)),
                  pid.value, name.value)


def resolve_window(target):
    """Follow title/size changes, never a different owner reusing an HWND."""
    if target is None:
        return None
    current = window_info(target.hwnd)
    return current if current and current.identity == target.identity else None


def game_rank(title, class_name):
    title = title.removesuffix("®").strip().casefold()
    if class_name.casefold() == "evolutionengine" and title.startswith(("星际战甲", "warframe")):
        return 3
    if title in ("星际战甲", "warframe"):
        return 2
    if re.fullmatch(r"(?:星际战甲|warframe)\s*\[[^\]]+\]", title):
        return 1
    return 0


def selectable_windows():
    candidates = []

    @EnumProc
    def inspect(hwnd, _):
        # Avoid cross-thread WM_GETTEXT to our own Tk window during shutdown.
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value == os.getpid():
            return True
        window = window_info(hwnd)
        if not window or not window.title or window.class_name in (
                "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return True
        if not window.minimized and (window.width < 160 or window.height < 100):
            return True
        # Ignore tool palettes and windows hidden by the desktop compositor.
        if not window.rank and user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return True
        cloaked = wt.DWORD()
        if not dwm.DwmGetWindowAttribute(hwnd, 14, ct.byref(cloaked), ct.sizeof(cloaked)) and cloaked.value:
            return True
        candidates.append(window)
        return True

    user32.EnumWindows(inspect, 0)
    # Preserve the desktop's ordering for other applications.
    return sorted(candidates, key=lambda w: (w.rank, not w.minimized, w.width*w.height if w.rank else 0),
                  reverse=True)
