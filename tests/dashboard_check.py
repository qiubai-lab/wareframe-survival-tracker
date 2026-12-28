"""Exercise the real dashboard using local HUD fixtures, with no game access."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

import numpy as np

from app import Dashboard
from dialogs import TunnelPanel
from quick_tunnel import TunnelStatus
from recording import Settings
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
        widget = dashboard.buttons[key][1]
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=12, y=14)
        wait(.2)

    with (tempfile.TemporaryDirectory() as tmp,
          patch("app.CONFIG",Path(tmp)/"settings.json"),
          patch("app.Settings.load", return_value=Settings(Path(tmp),True)),
          patch("monitor.find_game", return_value=window) as find,
          patch("monitor.window_info", return_value=window),
          patch("monitor.WindowCapture") as capture):
        capture.return_value.read.return_value = frame
        dashboard = Dashboard(root)
        try:
            wait(.4)
            find.assert_not_called()
            capture.assert_not_called()
            click("web")
            web = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            form = web.winfo_children()[0]
            entries = [w for w in form.winfo_children() if isinstance(w,tk.Entry)]
            assert [e.get() for e in entries] == ["0.0.0.0", "3312"]
            for entry, value in zip(entries, ("127.0.0.1",str(unused_port()))):
                entry.delete(0,"end")
                entry.insert(0,value)
            enable, share = [w for w in form.winfo_children() if isinstance(w,tk.Checkbutton)]
            enable.invoke()
            share.invoke()
            next(w for w in form.winfo_children() if getattr(w,"caption","") == "应用设置").command()
            assert dashboard.web.feed.snapshot()["mode"] == "idle"
            assert dashboard.web.feed.snapshot()["sharePhotos"]

            # Keep the real Tk controls and local listener. Never contact Cloudflare here.
            def connected(tunnel, port, cleanup):
                try:
                    tunnel.status = TunnelStatus("connected", url="https://sample.trycloudflare.com/")
                    tunnel.cancel.wait(10)
                finally:
                    tunnel.status = TunnelStatus("stopped")
                    cleanup()

            tabs = web.winfo_children()[1]
            next(btn for btn in tabs.winfo_children() if btn.caption == "临时外网").command()
            remote = next(w for w in web.winfo_children() if isinstance(w, TunnelPanel))
            remote.start()
            assert "邮箱" in remote.itemcget("feedback", "text")
            remote.email.set("user@example.com")
            remote.hours.set("24")
            remote.minutes.set("01")
            remote.start()
            assert "最长" in remote.itemcget("feedback", "text")
            remote.minutes.set("00")
            with patch("quick_tunnel.QuickTunnel._run", connected):
                next(w for w in remote.winfo_children()
                     if getattr(w,"caption","") == "开启临时穿透").command()
                wait(.45)
            assert remote.address.get() == "https://sample.trycloudflare.com/"
            assert dashboard.web.tunnel.options.minutes == 1440
            assert not dashboard.web.remote_feed.snapshot()["sharePhotos"]
            web.destroy()
            click("web")
            web = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            remote = next(w for w in web.winfo_children() if isinstance(w, TunnelPanel))
            assert remote.winfo_ismapped() and dashboard.web.tunnel.ready
            next(w for w in remote.winfo_children() if getattr(w,"caption","") == "关闭穿透").command()
            assert not dashboard.web.tunnel.active
            assert dashboard.web.feed.snapshot()["sharePhotos"]
            web.destroy()
            click("start")
            wait(3.7)
            assert dashboard.recording.count == 2
            assert len(dashboard.recording.visits) == 1
            assert dashboard.web.feed.snapshot()["current"] == 81
            assert dashboard.web.feed.snapshot()["timer"] == "20:14"
            assert dashboard.web.feed.snapshot()["samples"][0][6]
            click("start")
            assert dashboard.mode == "paused"
            assert dashboard.web.feed.snapshot()["mode"] == "paused"
            click(("period",60))
            assert dashboard.period == 60
            click("events")
            for child in root.winfo_children():
                if isinstance(child, tk.Toplevel):
                    child.destroy()
            click("start")
            wait(2.6)
            click("end")
            assert dashboard.mode == "finished" and dashboard.recording.count == 3
            path = dashboard.recording.path
            assert path.suffix == ".sqlite3"
            with patch("app.filedialog.askopenfilename", return_value=str(path)):
                click("history")
            rec = dashboard.recording
            assert dashboard.mode == "history"
            assert dashboard.web.feed.snapshot()["mode"] == "history"
            assert dashboard.web.feed.snapshot()["photoCount"] == 3
            assert rec.count == 3 and rec.visits[0].visitor == "苦难"
            assert len(rec.visits) == 1 and rec.visits[0].value == 81
            assert rec.visits[0].game_time == "20:14"
            assert len(rec.photos) == 3 and (rec.path.parent / rec.photos[0].photo).exists()
            click("photos")
            wait(.3)
            gallery = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            assert "3 / 3" in gallery.title()
            gallery.destroy()
            click("settings")
            settings = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            assert settings.title() == "监控设置"
            form = settings.winfo_children()[0]
            entries = [w for w in form.winfo_children() if isinstance(w,tk.Entry)]
            step = entries[1]
            step.delete(0,"end")
            step.insert(0,"1.5")
            next(w for w in form.winfo_children() if isinstance(w,tk.Checkbutton)).invoke()
            assert entries[-1].cget("state") == "disabled"
            with patch("dialogs.Settings.save") as save:
                next(w for w in form.winfo_children() if getattr(w,"caption","") == "保存设置").command()
                save.assert_called_once()
            assert dashboard.settings.interval == 1.5 and not dashboard.settings.screenshots
            click("start")
            wait(5.1)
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
