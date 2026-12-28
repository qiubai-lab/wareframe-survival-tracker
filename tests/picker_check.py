"""Exercise the real startup and target switching UI using only simulated capture."""
from dataclasses import replace
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

import numpy as np

from app import launch
from picker import VIEW_ONLY
from recording import Point, Settings
from visitors import NAMES
from windows import Window, enable_dpi_awareness


def check():
    enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    game = Window(30, "星际战甲", 1920, 1080, False, 200, "EvolutionEngine")
    other = Window(40, "自选窗口", 908, 614, False, 201, "Test")
    twin = replace(other, hwnd=41, pid=202)
    windows = [other, twin]
    errors = []
    root.report_callback_exception = lambda _, error, tb: errors.append(error)

    def wait_for(condition):
        deadline = time.monotonic()+5
        while not condition() and time.monotonic() < deadline:
            root.update()
            time.sleep(.02)
        assert condition(), errors

    with (tempfile.TemporaryDirectory() as tmp,
          patch("app.CONFIG", Path(tmp)/"settings.json"),
          patch("app.Settings.load", return_value=Settings(Path(tmp), interval=1)),
          patch("picker.selectable_windows", side_effect=lambda: windows.copy()),
          patch("windows.window_info", side_effect=lambda hwnd: next(
              (w for w in windows if w.hwnd==hwnd), None)),
          patch("monitor.WindowCapture") as capture):
        frame = np.zeros((614,908,3), np.uint8)
        frame[145:217, 9:173] = np.load(Path(__file__).with_name("sample.npz"))["hud"]
        capture.return_value.read.return_value = frame
        with patch("app.WebMonitor") as web:
            picker = launch(root)
            root.update()
            frame_id = root.frame()
            assert root.winfo_viewable() and not any(isinstance(w, tk.Toplevel) for w in root.winfo_children())
            assert picker.selected is None and picker.accept.disabled
            picker.confirm()
            assert picker.c.winfo_exists()
            picker.choose(VIEW_ONLY)
            assert picker.selected is VIEW_ONLY and not picker.accept.disabled
            windows.insert(0,game)
            windows.extend(replace(other,hwnd=i,pid=i) for i in range(100,108))
            picker.toggle()
            root.update()
            picker.scroll(4)
            picker.choose(other)
            picker.refresh()
            assert picker.selected is other
            windows.remove(other)
            picker.confirm()
            assert picker.c.winfo_exists() and picker.accept.disabled
            picker.refresh()
            assert picker.selected is game and not picker.accept.disabled
            picker.combo.event_generate("<Button-1>",x=30,y=15)
            root.update()
            assert picker.opened and picker.rows.winfo_ismapped()
            picker.move(6)
            assert picker.offset > 0
            picker.query.set("没有这个标题")
            root.update()
            assert not picker.visible
            picker.pick_focused(None)
            assert picker.opened and picker.selected is game
            picker.query.set("202")
            root.update()
            assert picker.visible == [twin]
            assert picker.rows.winfo_y()+picker.rows.winfo_height() >= (
                picker.accept.winfo_y()+picker.accept.winfo_height())
            picker.rows.event_generate("<Button-1>", x=picker.c.px(80), y=picker.c.px(24))
            root.update()
            assert picker.selected == twin and not picker.opened
            assert picker.c.itemcget("pid", "text") == "202"
            web.assert_not_called()
            capture.assert_not_called()
        # Upgrading with LAN enabled in web.json must still enter a local-only dashboard.
        (Path(tmp)/"web.json").write_text(
            '{"enabled":true,"host":"127.0.0.1","port":3313,"share_photos":true}', encoding="utf-8")
        app = picker.confirm()
        root.update()
        assert not errors, errors
        assert app.target is twin and app.mode == "idle"
        assert root.frame() == frame_id
        assert app.c.winfo_ismapped() and not picker.c.winfo_exists()
        capture.assert_not_called()
        try:
            assert not app.web.server and not app.web.error
            app.configure("lan")
            lan = app.preferences.pages["lan"]
            assert not lan.enabled.get() and lan.port.get() == "3313" and lan.photos.get()
            app.preferences.close()
            for name in NAMES:
                app.recording.visits = [Point(0, "", 90, name, "")]*999
                app.render()
                x1, _, x2, _ = app.c.bbox("visits")
                assert app.c.px(412)<x1<x2<app.c.px(540)
                assert app.c.itemcget("visits", "text") == f"{name} · 共 999 次"
            edit = app.select_target()
            root.update()
            assert edit.c.winfo_ismapped() and not app.c.winfo_ismapped()
            edit.choose(game)
            edit.cancel()
            root.update()
            assert app.target == twin and app.c.winfo_ismapped()
            assert root.frame() == frame_id
            app.start()
            wait_for(lambda: app.recording.count == 1)
            capture.assert_called_once_with(twin.hwnd, 1)
            rec = app.recording
            # A settings edit applies to the next recording, even if the current
            # one has to recreate its capture worker for a different window.
            app.settings = replace(app.settings, screenshots=True, interval=2)
            windows.remove(twin)
            wait_for(lambda: app.mode == "paused")
            assert app.target is None and rec._started is None
            assert app.buttons["start"][1].caption == "重选"
            capture.return_value.close.assert_called_once()
            edit = app.start()
            root.update()
            assert edit.selected == game
            edit.confirm()
            assert app.target == game and app.mode == "paused"
            capture.assert_called_once()
            app.start()
            wait_for(lambda: app.recording.count == 2)
            assert app.recording is rec
            capture.assert_called_with(game.hwnd, 1)
            assert app.monitor.quality is None and not rec.photos
            app.finish()
            app.show_history(rec)
            assert "target" in app.buttons
            assert app.c.itemcget("detail", "text") == "2 个读数"
            app.start()
            wait_for(lambda: app.recording.count == 1)
            assert app.recording is not rec and app.recording.interval == 2
            assert app.monitor.quality == app.settings.quality and app.recording.photos
            app.pause()
            app.recording.capped = True
            app.render()
            assert "target" in app.buttons
            assert app.c.itemcget("detail", "text") == "截图已达上限"
            windows.append(other)
            edit = app.select_target()
            edit.choose(other)
            edit.confirm()
            assert app.target is other
            app.start()
            assert app.monitor.quality is None
            assert not errors, errors
        finally:
            app.close()
    print("Startup confirmation, dropdown, 999 visits, target changes, recording settings and cap OK")


if __name__ == "__main__":
    check()
