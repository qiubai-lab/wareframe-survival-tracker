"""Exercise the real dashboard using local HUD fixtures, with no game access."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
import weakref

import numpy as np

from app import Dashboard
from detector import Reading
from monitor import Update
from quick_tunnel import TunnelStatus
from recording import Point, Recording, Settings
from ui import MUTED, WHITE
from windows import Window, enable_dpi_awareness
from tests.test_web import unused_port


def check():
    enable_dpi_awareness()
    root = tk.Tk()
    folder = Path(__file__).parent
    window = Window(42, "星际战甲", 906, 582, False)
    frame = np.zeros((614,908,3), np.uint8)
    frame[145:217, 9:173] = np.load(folder/"sample.npz")["hud"]
    frame[39:62,431:478] = np.load(folder/"visitor_sample.npz")["title"]
    frame[223:303,:140] = np.load(folder/"timer_samples.npz")["a"]

    def wait(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            root.update()
            time.sleep(.02)

    def click(key):
        root.update_idletasks()
        widget = dashboard.buttons[key][1]
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=12, y=14)
        wait(.2)

    def wait_for_samples(count):
        until = time.monotonic() + 6
        while dashboard.recording.count < count and time.monotonic() < until:
            wait(.05)
        assert dashboard.recording.count == count

    def wait_history():
        until = time.monotonic()+6
        while dashboard.archive.job and time.monotonic()<until:
            wait(.05)
        assert not dashboard.archive.job

    with (tempfile.TemporaryDirectory() as tmp,
          patch("app.CONFIG",Path(tmp)/"settings.json"),
          patch("app.webbrowser.open", return_value=True) as browser,
          patch("app.Settings.load", return_value=Settings(Path(tmp),True)),
          patch("windows.window_info", return_value=window) as info,
          patch("monitor.WindowCapture") as capture):
        capture.return_value.read.return_value = frame
        dashboard = Dashboard(root, window)
        try:
            wait(.4)
            info.assert_not_called()
            capture.assert_not_called()
            assert root.winfo_width() == dashboard.c.px(560)
            assert root.winfo_height() == dashboard.c.px(350)
            trend = dashboard.trend
            assert [trend.itemcget(k, "text") for k in trend.find_withtag("level")] == [
                "100%", "75%", "50%", "25%", "0%"]
            assert dashboard.buttons["phone"][1].mark == "phone"
            assert dashboard.c.itemcget("time", "text") == "00:00"
            assert dashboard.c.itemcget("low", "text") == dashboard.c.itemcget("average", "text") == "—"
            assert not dashboard.web.local_url
            click("board")
            browser.assert_called_once_with(dashboard.web.local_url)
            assert dashboard.web.server is None
            assert dashboard.web.local_feed.snapshot()["mode"] == "idle"
            assert not dashboard.web.path.exists()
            click("network")
            prefs = dashboard.preferences
            assert prefs.current == "local"
            local = prefs.pages["local"]
            local.switch.invoke()
            assert not dashboard.web.local_feed.snapshot()["sharePhotos"]
            prefs.select("storage")
            storage = prefs.pages["storage"]
            storage.step.set("2.5")
            prefs.buttons["lan"].invoke()
            lan = prefs.pages["lan"]
            assert not lan.enabled.get()
            lan.switch.invoke()
            lan.share.invoke()
            lan.host.set("127.0.0.1")
            lan.port.set("0")
            lan.apply()
            assert "端口" in lan.itemcget("feedback", "text")
            lan.port.set(str(unused_port()))
            lan.apply()
            assert dashboard.web.feed.snapshot()["mode"] == "idle"
            assert dashboard.web.feed.snapshot()["sharePhotos"]
            assert not dashboard.web.local_feed.snapshot()["sharePhotos"]
            assert lan.address.get() == dashboard.web.config.urls()[0]
            assert lan.address.get() != dashboard.web.local_url
            prefs.select("storage")
            assert storage.step.get() == "2.5"
            prefs.select("local")
            local.stop()
            assert dashboard.web.local_server is None
            assert dashboard.web.server is not None
            local.switch.invoke()
            assert "remote" not in prefs.pages
            assert dashboard.buttons["board"][1].caption == "详细监控"
            click("phone")
            remote = dashboard.mobile.panel
            assert remote.winfo_ismapped() and remote.winfo_toplevel() is not prefs.win
            assert remote.winfo_width() == remote.px(492) and remote.winfo_height() == remote.px(406)
            assert "连接可能不稳定" in remote.itemcget("network_hint", "text")
            assert dashboard.web.tunnel is None
            # Keep the real Tk controls and local listener. Never contact Cloudflare here.
            def connected(tunnel, port, cleanup):
                try:
                    tunnel.status = TunnelStatus("connected", url="https://sample.trycloudflare.com/")
                    tunnel.cancel.wait(10)
                finally:
                    tunnel.status = TunnelStatus("stopped")
                    cleanup()

            remote.start()
            assert "邮箱" in remote.itemcget("feedback", "text")
            remote.email.set("user@example.com")
            remote.hours.set("24")
            remote.minutes.set("01")
            remote.start()
            assert "最长" in remote.itemcget("feedback", "text")
            remote.minutes.set("00")
            click("phone")
            assert dashboard.mobile.panel is remote and remote.email.get() == "user@example.com"
            assert storage.step.get() == "2.5"
            with patch("quick_tunnel.QuickTunnel._run", connected), patch("ui.animations_enabled", return_value=True):
                next(w for w in remote.winfo_children()
                     if getattr(w,"caption","") == "发布监控").invoke()
                wait(.45)
            phone = dashboard.buttons["phone"][1]
            assert phone.mark == "stop" and phone.style == "published" and phone.pulse_job
            assert "连接可能不稳定" in remote.itemcget("network_hint", "text")
            glow = phone.glow
            wait(.25)
            if phone.glow is glow:
                wait(.35)
            assert phone.glow is not glow
            assert remote.address.get() == "https://sample.trycloudflare.com/"
            assert dashboard.web.tunnel.options.minutes == 1440
            assert not dashboard.web.remote_feed.snapshot()["sharePhotos"]
            published = dashboard.web.tunnel.status
            with patch("ui.animations_enabled", return_value=False):
                for phase in ("reconnecting", "starting"):
                    dashboard.web.tunnel.status = TunnelStatus(phase)
                    wait(.2)
                    pending = dashboard.buttons["phone"][1]
                    assert pending.style == "pending" and pending.mark == "stop"
                    assert pending.glow and pending.pulse_job is None
                    assert "连接可能不稳定" in remote.itemcget("network_hint", "text")
                assert phone.pulse_job is None
            dashboard.web.tunnel.status = published
            wait(.2)
            phone = dashboard.buttons["phone"][1]
            assert phone.style == "published" and phone.mark == "stop"
            dashboard.mobile.close()
            assert dashboard.mobile is None and dashboard.web.tunnel.ready
            assert dashboard.preferences is prefs
            prefs.close()
            click("phone")
            assert dashboard.mobile.panel.address.get() == "https://sample.trycloudflare.com/"
            assert dashboard.web.tunnel.ready
            dashboard.mobile.close()
            click("network")
            remote = dashboard.mobile.panel
            assert dashboard.preferences is None and remote.winfo_ismapped() and dashboard.web.tunnel.ready
            assert remote.address.get() == "https://sample.trycloudflare.com/"
            next(w for w in remote.winfo_children() if getattr(w,"caption","") == "停止发布").invoke()
            assert not dashboard.web.tunnel.active
            assert phone.pulse_job is None and dashboard.buttons["phone"][1].mark == "phone"
            assert dashboard.web.feed.snapshot()["sharePhotos"]
            dashboard.mobile.close()
            # No Tk variables should be left for a worker's cyclic GC to finalize.
            for _ in range(3):
                dashboard.phone()
                panel = weakref.ref(dashboard.mobile.panel)
                dashboard.mobile.close()
                assert panel() is None
                dashboard.configure("local")
                pages = [weakref.ref(page) for page in dashboard.preferences.pages.values()]
                dashboard.preferences.close()
                assert all(page() is None for page in pages)
            click("pin")
            assert dashboard.pinned
            click("pin")
            assert not dashboard.pinned
            # No reading yet, a valid zero, then a gap. A fresh recording clears it.
            dashboard.mode = "active"
            dashboard.last = Update("等待生存任务", reading=Reading())
            dashboard.render()
            assert dashboard.c.itemcget("oxygen", "text") == "—"
            dashboard.recording._add(Point(0,"12:00:00",0,"","数字识别","1059:57"))
            dashboard.recording._add(Point(3,"12:00:03",None,"","暂时无法确认读数"))
            dashboard.render()
            assert dashboard.c.itemcget("oxygen", "text") == "0"
            assert dashboard.c.itemcget("oxygen", "fill") == MUTED
            assert dashboard.c.itemcget("mission", "text") == "17:40:00"
            assert dashboard.c.itemcget("mission", "fill") == MUTED
            assert dashboard.c.itemcget("estimate", "text") == "估算"
            assert dashboard.c.itemcget("low", "text") == "0%"
            assert dashboard.c.itemcget("average", "text") == "0.0%"
            dashboard.last = Update("数字识别", reading=Reading(6), game_time="1060:04")
            dashboard.recording._add(Point(6,"12:00:06",6,"","数字识别","1060:04"))
            dashboard.render()
            assert dashboard.c.itemcget("mission", "text") == "17:40:04"
            assert dashboard.c.itemcget("mission", "fill") == WHITE
            assert not dashboard.c.find_withtag("estimate")
            assert dashboard.c.itemcget("average", "text") == "0.0%"
            # A minute can pass with no new capture or full repaint.
            dashboard.recording._elapsed = 66
            wait(.2)
            assert dashboard.c.itemcget("average", "text") == "3.0%"
            assert dashboard.c.itemcget("time", "text") == "01:06"
            dashboard.recording._elapsed = 3600
            wait(.2)
            assert dashboard.c.itemcget("time", "text") == "01:00:00"
            dashboard.recording = Recording()
            dashboard.last = Update("等待生存任务", reading=Reading())
            dashboard.render()
            assert dashboard.c.itemcget("oxygen", "text") == "—"
            assert dashboard.c.itemcget("mission", "text") == "—"
            assert dashboard.c.itemcget("average", "text") == "—"
            dashboard.mode = "idle"
            dashboard.last = Update("尚未开始")
            dashboard.render()
            click("start")
            assert dashboard.mode == "active"
            wait_for_samples(2)
            assert len(dashboard.recording.visits) == 1
            assert dashboard.web.feed.snapshot()["current"] == 81
            assert dashboard.web.feed.snapshot()["timer"] == "20:14"
            assert dashboard.c.itemcget("mission", "text") == "20:14"
            assert dashboard.web.feed.snapshot()["samples"][0][6]
            assert dashboard.buttons["start"][1].side == "left"
            assert dashboard.buttons["end"][1].side == "right"
            good = dashboard.last
            for missed in (Reading(), None):
                dashboard.last = Update("暂时无法确认读数", reading=missed)
                dashboard.render()
                assert dashboard.c.itemcget("oxygen_title", "text") == "上次氧气"
                assert dashboard.c.itemcget("oxygen", "text") == "81"
                assert dashboard.c.itemcget("oxygen", "fill") == MUTED
                assert dashboard.c.itemcget("detail", "text") == "暂时无法识别读数"
                assert dashboard.web.feed.snapshot()["current"] is None
                assert dashboard.recording.count == 2
            dashboard.last = good
            dashboard.render()
            assert dashboard.c.itemcget("oxygen_title", "text") == "当前氧气"
            assert dashboard.c.itemcget("oxygen", "fill") == WHITE
            assert dashboard.c.itemcget("detail", "text") == good.status
            click("start")
            assert dashboard.mode == "paused"
            assert dashboard.web.feed.snapshot()["mode"] == "paused"
            assert "details" not in dashboard.buttons and "folder" not in dashboard.buttons
            assert dashboard.buttons["history"][1].caption == "历史记录"
            click("history")
            wait_history()
            assert not dashboard.archive.entries  # the current paused recording is protected
            dashboard.archive.close()
            click("settings")
            prefs = dashboard.preferences
            prefs.select("diagnostics")
            assert prefs.current == "diagnostics"
            prefs.close()
            click("start")
            wait_for_samples(3)
            click("end")
            assert dashboard.mode == "finished" and dashboard.recording.count == 3
            path = dashboard.recording.path
            assert path.suffix == ".sqlite3"
            click("history")
            wait_history()
            history = dashboard.archive
            assert len(history.entries) == 1 and history.entries[0].photos == 3
            assert history.entries[0].average == 81 and history.entries[0].mission == 1214
            history.rows[0].event_generate("<ButtonRelease-1>", x=50, y=21)
            wait_history()
            assert browser.call_args.args[0].startswith(dashboard.web.local_url+"history/")
            assert dashboard.mode == "finished" and dashboard.web.feed.snapshot()["mode"] == "finished"
            history.mirror.set(True)
            with patch("history_dialog.filedialog.askopenfilename", return_value=str(path)):
                history.browse_file()
            wait_history()
            rec = dashboard.recording
            assert dashboard.mode == "history"
            assert dashboard.c.itemcget("low", "text") == "81%"
            assert dashboard.c.itemcget("average", "text") == "81.0%"
            assert dashboard.web.feed.snapshot()["mode"] == "history"
            assert dashboard.web.feed.snapshot()["photoCount"] == 3
            assert rec.count == 3 and rec.visits[0].visitor == "苦难"
            assert len(rec.visits) == 1 and rec.visits[0].value == 81
            assert rec.visits[0].game_time == "20:14"
            assert len(rec.photos) == 3 and (rec.path.parent / rec.photos[0].photo).exists()
            assert dashboard.web.local_feed.snapshot()["photoCount"] == 3
            history.close()
            click("settings")
            prefs = dashboard.preferences
            assert prefs.current == "storage"
            form = prefs.pages["storage"]
            form.step.set("0.5")
            form.save()
            assert "至少 1 秒" in form.itemcget("feedback","text")
            form.step.set("1.5")
            form.choices["高清"].invoke()
            form.switch.invoke()
            assert form.cap.cget("state") == "disabled"
            with patch("dialogs.Settings.save") as save:
                next(w for w in form.winfo_children() if getattr(w,"caption","") == "保存设置").invoke()
                save.assert_called_once()
            assert dashboard.settings.interval == 1.5 and not dashboard.settings.screenshots
            assert dashboard.settings.quality == "高清"
            prefs.close()
            click("start")
            click("history")
            wait_history()
            history = dashboard.archive
            assert len(history.entries) == 1 and history.entries[0].path == path
            history.open_record(path)
            wait_history()
            assert dashboard.mode == "active" and dashboard.web.feed.snapshot()["mode"] == "active"
            with patch("history_dialog.messagebox.askyesno", return_value=False):
                history.delete(history.entries[0])
            assert path.exists()
            with patch("history_dialog.messagebox.askyesno", return_value=True):
                history.rows[0].winfo_children()[0].invoke()
            wait_history()
            assert not path.exists() and not path.parent.exists()
            assert not history.entries and not dashboard.web.local_server.replays
            history.close()
            wait_for_samples(4)
            click("end")
            rec = dashboard.recording
            assert dashboard.web.feed.snapshot()["mode"] == "finished"
            assert dashboard.web.feed.snapshot()["photoCount"] == 0
            assert rec.count >= 4 and not rec.photos and rec.interval == 1.5
            assert not (rec.path.parent/"screenshots").exists()
            print("Dashboard, manual pause, Web sync, storage, history and sampling settings OK")
        finally:
            dashboard.close()


if __name__ == "__main__":
    check()
