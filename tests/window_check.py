"""Interactive Windows integration check. Uses two disposable test windows only."""
from pathlib import Path
from threading import Thread
import time
import tkinter as tk
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageTk

from monitor import Monitor
from windows import enable_dpi_awareness, window_info


def check():
    enable_dpi_awareness()
    sample = np.load(Path(__file__).with_name("sample.npz"))["hud"]
    support = np.load(Path(__file__).with_name("life_support.npz"))["hud"]
    root = tk.Tk()
    root.title("WF Monitor · 采集测试")
    canvas = tk.Canvas(root, bg="#313131", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    cover = tk.Toplevel(root)
    cover.title("WF Monitor · 遮挡测试")
    cover.geometry("832x476+24+24")
    tk.Label(cover, text="正在验证遮挡和缩放，完成后自动关闭").pack(expand=True)

    def resize(w, h, s, hud=sample):
        root.geometry(f"{w}x{h}+32+32")
        canvas.delete("all")
        image = Image.fromarray(hud[:, :, ::-1]).resize((round(hud.shape[1]*s), round(hud.shape[0]*s)))
        canvas.hud = ImageTk.PhotoImage(image)
        canvas.create_image(10, int(h*.23), anchor="nw", image=canvas.hud)
        root.update()
        cover.lift()
        root.update()

    def wait(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            root.update()
            time.sleep(.02)

    events = []

    def record(e):
        print(e.window, e.status, e.reading.value if e.reading else None, flush=True)
        events.append(e)

    resize(640, 360, .75)
    wait(.6)  # let DWM present the test fixture before starting capture
    hwnd = int(root.frame(), 16)
    assert window_info(hwnd).title == root.title()
    monitor = Monitor(record)
    thread = Thread(target=monitor.run)
    with patch("monitor.find_game", side_effect=lambda: window_info(hwnd)):
        thread.start()
        try:
            wait(2)
            assert events[-1].reading and events[-1].reading.value == 81
            resize(800, 450, 1.30)
            wait(2.8)
            assert events[-1].window.width == 800
            assert events[-1].reading and events[-1].reading.value == 81
            root.iconify()
            wait(.8)
            assert events[-1].status == "窗口已最小化" and events[-1].reading is None
            root.deiconify()
            cover.lift()
            wait(2.6)
            assert events[-1].reading and events[-1].reading.value == 81
            resize(800, 450, 1, support)
            wait(3.3)
            assert events[-1].reading and events[-1].reading.value == 97
            assert events[-1].game_time == "03:30"
        finally:
            # Destroy the capture target first, as when the game closes.
            root.withdraw()
            wait(.65)
            monitor.stop.set()
            while thread.is_alive():
                root.update()
                thread.join(.02)
            canvas.delete("all")
            canvas.hud = None
            root.destroy()
    print("Window capture, occlusion, resize and resume: OK", flush=True)


if __name__ == "__main__":
    check()
