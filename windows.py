"""Find the game independently of keyboard focus or desktop coordinates."""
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


def enable_dpi_awareness():
    # Use physical pixels when crossing monitors with different display scales.
    user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4))


def window_info(hwnd):
    rect = wt.RECT()
    if not user32.IsWindowVisible(hwnd) or not user32.GetClientRect(hwnd, ct.byref(rect)):
        return None
    text = ct.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, text, len(text))
    return Window(hwnd, text.value.strip(), rect.right, rect.bottom, bool(user32.IsIconic(hwnd)))


def game_rank(title, class_name):
    title = title.removesuffix("®").strip().casefold()
    if class_name.casefold() == "evolutionengine" and title.startswith(("星际战甲", "warframe")):
        return 3
    if title in ("星际战甲", "warframe"):
        return 2
    if re.fullmatch(r"(?:星际战甲|warframe)\s*\[[^\]]+\]", title):
        return 1
    return 0


def find_game():
    candidates = []

    @EnumProc
    def inspect(hwnd, _):
        # Avoid cross-thread WM_GETTEXT to our own Tk window during shutdown.
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value == os.getpid():
            return True
        window = window_info(hwnd)
        if window and window.title:
            name = ct.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, name, len(name))
            rank = game_rank(window.title, name.value)
            if rank:
                candidates.append((rank, not window.minimized, window.width * window.height, window))
        return True

    user32.EnumWindows(inspect, 0)
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[:3])[3]
