"""Compact, opt-in desktop controller for WF Monitor."""
import os
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser

from chart import OxygenTrend, dial
from dialogs import MobileAccess, Preferences
from mission_time import clock_seconds
from monitor import Monitor, Update, WINDOW_LOST
from picker import VIEW_ONLY, WindowPicker
from recording import CONFIG, Recording, Settings, duration
from web_monitor import WebMonitor
from ui import (AMBER, BG, BLUE, DIM, MINT, MUTED, NUM, PANEL, TINT, WHITE, Button, Surface,
                dark_title, icon)
from windows import enable_dpi_awareness, resolve_window


MODES = {"idle": "待机", "paused": "已暂停", "active": "监控中", "finished": "已结束", "history": "历史回放"}


def display_scale(root):
    return min(root.winfo_fpixels("1i")/96, (root.winfo_screenheight()-96)/520,
               (root.winfo_screenwidth()-40)/732)


def configure_window(root):
    # Reapplying wm resizable on Windows can recreate the native frame.
    root.configure(bg=BG)
    root.resizable(False, False)
    scale = display_scale(root)
    w, h = round(560*scale), round(350*scale)
    x = (root.winfo_screenwidth()-w)//2
    y = (root.winfo_screenheight()-h)//2-30
    root.geometry(f"{w}x{h}+{max(0,x)}+{max(0,y)}")
    root.iconphoto(True, icon("logo", MINT, 64))
    dark_title(root)
    return scale


class Dashboard:
    def __init__(self, root, target=None, *, scale=None):
        self.root = root
        self.target = target
        self.update_title()
        self.c = Surface(root, configure_window(root) if scale is None else scale)
        self.c.pack(fill="both", expand=True)
        self.settings = Settings.load()
        self.mode = "idle"
        self.pinned = False
        self.recording = Recording()
        self.session_quality = None
        self.last = Update("尚未开始")
        self.monitor = self.worker = None
        self.updates = Queue()
        self.loading = self.preferences = self.mobile = None
        self.web = WebMonitor(CONFIG.with_name("web.json"))
        self.buttons = {}
        self.trend = OxygenTrend(self.c)
        self.render()
        self.root.after(100, self.poll)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def update_title(self):
        title = "WF Monitor  ·  氧气监控  v7.5"
        if self.target:
            name = " ".join(self.target.title.split())
            title += "  ·  " + (name[:23]+"…" if len(name)>24 else name)
        self.root.title(title)

    def select_target(self):
        if self.mode == "active":
            return
        self.c.pack_forget()
        self.root.title("WF Monitor  ·  选择抓取窗口")
        return WindowPicker(self.root, self.c.scale, self.apply_target, self.target)

    def apply_target(self, selected):
        if selected is not None:
            if self.monitor and (not self.target or self.target.identity != selected.identity):
                self.stop_worker()
            self.target = selected
        self.c.pack(fill="both", expand=True)
        self.update_title()
        self.render()

    def start(self):
        current = resolve_window(self.target)
        if not current:
            self.target = None
            self.update_title()
            self.render()
            return self.select_target()
        self.target = current
        self.update_title()
        self.cancel_history()
        if self.mode != "paused":
            self.recording = Recording(self.settings.directory, self.settings.limit_mb, self.settings.interval)
            # Replacing a capture window must not opt this recording into new screenshot settings.
            self.session_quality = self.settings.quality if self.settings.screenshots else None
        if self.monitor:
            self.recording.start()
            self.monitor.paused.clear()
        else:
            self.updates = Queue()
            quality = None if self.recording.capped else self.session_quality
            self.monitor = Monitor(self.updates.put, quality, self.recording.interval, target=self.target)
            self.worker = Thread(target=self.monitor.run, name="WGC")
            self.recording.start()
            self.worker.start()
        self.mode = "active"
        self.last = Update("正在连接游戏")
        self.render()

    def pause(self):
        self.monitor.paused.set()
        self.drain()
        self.recording.pause()
        self.mode = "paused"
        self.last = Update("已暂停", self.last.window)
        self.render()

    def stop_worker(self):
        if self.monitor:
            self.monitor.stop.set()
            self.worker.join()
            self.drain()
            self.monitor = self.worker = None

    def finish(self):
        self.stop_worker()
        self.recording.close()
        self.mode = "finished"
        self.last = Update("监控已结束")
        self.render()

    def close(self):
        self.cancel_history()
        if self.preferences:
            self.preferences.close()
        if self.mobile:
            self.mobile.close()
        self.web.stop()
        self.root.withdraw()
        if self.mode in ("active", "paused"):
            self.finish()
        self.root.destroy()

    def drain(self):
        changed = False
        while True:
            try:
                update = self.updates.get_nowait()
            except Empty:
                return changed
            if self.mode == "active" and update.status != "监控已暂停":
                self.last = update
                if update.status == WINDOW_LOST:
                    self.recording.pause()
                    self.mode = "paused"
                    self.target = None
                    self.update_title()
                    changed = True
                    continue
                self.recording.record(update)
                update.snapshot = None
                if self.recording.capped:
                    self.monitor.quality = None
                changed = True

    def poll(self):
        if self.drain() or self.web_phase != self.web.tunnel_phase:
            self.render()
        if self.mode == "active":
            elapsed = self.recording.elapsed()
            if int(elapsed) != self.trend.tick:
                self.c.itemconfigure("time", text=duration(elapsed, compact=True))
                if int(elapsed // 60) != self.trend.tick // 60:
                    self.c.itemconfigure("average", text=self.average_text(elapsed))
                self.trend.show(self.recording, elapsed)
        if self.preferences:
            self.preferences.tick()
        if self.mobile:
            self.mobile.panel.sync()
        self.root.after(100, self.poll)

    def pin(self):
        self.pinned = not self.pinned
        self.root.attributes("-topmost", self.pinned)
        self.render()

    def folder(self):
        try:
            folder = self.recording.path.parent if self.recording.path else self.settings.directory
            folder.mkdir(exist_ok=True, parents=True)
            os.startfile(folder)
        except OSError as exc:
            messagebox.showerror("无法打开记录目录", str(exc), parent=self.root)

    def cancel_history(self):
        if self.loading is not None:
            self.loading.set()
            self.loading = None

    def history(self):
        if self.loading is not None:
            self.cancel_history()
            self.render()
            return
        try:
            self.settings.directory.mkdir(exist_ok=True, parents=True)
            name = filedialog.askopenfilename(
                parent=self.root, title="选择监控记录", initialdir=self.settings.directory,
                filetypes=[("监控记录", ("*.sqlite3", "*.csv")), ("SQLite 数据库", "*.sqlite3"),
                           ("旧版 CSV 记录", "*.csv")])
            if not name:
                return
        except OSError as exc:
            messagebox.showerror("无法读取记录", str(exc), parent=self.root)
            return
        # A previously unsupported map can have hundreds of unrecognized
        # screenshots. Keep review off Tk's event loop and out of live updates.
        cancelled = self.loading = Event()
        result = Queue()
        progress = None

        def track(done, total):
            nonlocal progress
            progress = f"复核截图 {done*100//total}%"

        def load():
            try:
                result.put(Recording.load(name, cancelled.is_set, track))
            except Exception as exc:
                result.put(exc)

        def complete():
            if cancelled.is_set():
                return
            try:
                recording = result.get_nowait()
            except Empty:
                if progress:
                    self.c.itemconfigure("detail", text=progress)
                self.root.after(50, complete)
                return
            self.loading = None
            if isinstance(recording, Exception):
                self.render()
                messagebox.showerror("无法读取记录", str(recording), parent=self.root)
            else:
                self.show_history(recording)
                self.open_board()

        Thread(target=load, name="History", daemon=True).start()
        self.render()
        self.root.after(50, complete)

    def show_history(self, recording):
        self.recording = recording
        self.mode = "history"
        count = recording.reviewed + recording.interpolated
        status = "历史回放"
        if count:
            status += f" · 氧气补全 {count} 点"
        if recording.timers_reviewed:
            status += f" · 恢复 {recording.timers_reviewed} 处计时"
        self.last = Update(status)
        self.render()

    def configure(self, page="storage"):
        if self.preferences is None:
            self.preferences = Preferences(self)
        self.preferences.select(page)

    def open_board(self):
        try:
            self.web.start_local()
            self.render()
            if not webbrowser.open(self.web.local_url):
                self.configure("local")
        except (OSError, RuntimeError, webbrowser.Error) as exc:
            messagebox.showerror("无法打开本机看板", str(exc), parent=self.root)

    def network(self):
        if self.web_phase in ("starting", "connected", "reconnecting", "error"):
            self.phone()
        else:
            self.configure("lan" if self.web.server or self.web.error else "local")

    def phone(self):
        if self.mobile is None:
            self.mobile = MobileAccess(self)
        self.mobile.show()

    def diagnostics(self):
        self.configure("diagnostics")

    def button(self, key, *args):
        # Preserve focus and held clicks across monitor snapshots.
        self.active_buttons.add(key)
        if key in self.buttons:
            old, obj = self.buttons[key]
            if old == args:
                return
            obj.destroy()
        self.buttons[key] = (args, Button(self.c, *args))

    @property
    def status(self):
        return "正在加载" if self.loading else MODES[self.mode]

    def average_text(self, elapsed):
        average = self.recording.minute_average(elapsed, final=self.mode != "active")
        return f"{average:.1f}%" if average is not None else "—"

    def summary(self, elapsed, game_time, estimated):
        c, rec = self.c, self.recording
        c.box(20, 220, 520, 65, PANEL, 12)
        for x in (128, 236, 324, 412):
            c.line(x, 233, x, 272)
        for x, mark, label in ((74, "watch", "挂机时长"), (182, "time", "监控时长"),
                               (280, "minimum", "最低氧气"), (368, "average", "平均氧气"),
                               (476, "visit", "追随者到访")):
            if mark == "watch" and estimated:
                c.label(x-14, 238, label, 12, MUTED, "center")
                c.label(x+26, 238, "估算", 11, DIM, "center", tags="estimate")
            else:
                c.symbol(x-len(label)*6-3, 238, mark, AMBER if mark=="visit" and rec.visits else DIM, 15)
                c.label(x+10, 238, label, 12, MUTED, "center")
        mission = duration(clock_seconds(game_time), compact=True) if game_time else "—"
        c.label(74, 263, mission, 18 if len(mission)<=9 else 15 if len(mission)<=11 else 12,
                MUTED if estimated else WHITE, "center", NUM, tags="mission")
        c.label(182, 263, duration(elapsed, compact=True), 18, WHITE, "center", NUM, tags="time")
        low = f"{rec.low}%" if rec.low is not None else "—"
        c.label(280, 263, low, 18, AMBER if rec.count else DIM, "center", NUM, tags="low")
        c.label(368, 263, self.average_text(elapsed), 18, MINT if rec.count else DIM, "center", NUM,
                tags="average")
        visits = f"{rec.visits[-1].visitor} · 共 {len(rec.visits)} 次" if rec.visits else "0 次"
        c.label(476, 263, visits, 15 if len(rec.visits)<100 else 13, WHITE, "center", tags="visits")

    def render(self):
        c, rec = self.c, self.recording
        self.web.publish(self.mode, rec, self.last, self.settings)
        self.web_phase = self.web.tunnel_phase
        c.delete("all")
        self.active_buttons = set()
        live = self.mode == "active"
        paused = self.mode == "paused"
        idle = self.mode == "idle"
        status_color = MINT if live else AMBER if paused else BLUE if self.mode == "history" else MUTED
        step = self.settings.interval if idle else rec.interval
        warning = ("记录写入失败" if rec.error else "截图已达上限" if rec.capped else
                   "截图保存失败" if rec.photo_error or self.last.detail == "截图编码失败" else "")
        c.dot(28, 28, TINT if live else "#25303e", 8)
        c.dot(28, 28, status_color, 4)
        tid = c.label(44, 28, self.status, 14, status_color, bold=True)
        pos = c.bbox(tid)[2]/c.scale + 14
        c.line(pos, 21, pos, 35)
        note = f"已恢复 {rec.timers_reviewed} 处计时" if rec.timers_reviewed else f"每 {step:g} 秒采样"
        can_switch = self.target is not None and not live and not self.loading
        if can_switch:
            self.button("target", pos+5, 10, 104, 36, "切换窗口", self.select_target, "window")
        else:
            if not self.target and not self.loading and self.mode != "history":
                note = "请重新选择窗口" if paused else "未选择抓取窗口"
            c.label(pos+15, 28, warning or note, 13, AMBER if warning else MUTED)
        self.button("pin", 384, 10, 82, 36, "已置顶" if self.pinned else "置顶", self.pin,
                    "pin", "selected" if self.pinned else "flat")
        self.button("settings", 470, 10, 76, 36, "设置", self.configure, "settings")

        value = self.last.reading.value if live and self.last.reading else None
        game_time, estimated = rec.live_timer(self.last) if live else ("", False)
        # Only the dial falls back. Leave the missing observation and all stats
        # untouched, and never borrow a reading from a different recording.
        missing = live and value is None
        if not idle and value is None and rec.latest_oxygen is not None:
            value = rec.latest_oxygen.value
        stale = missing and value is not None
        if not live and not idle:
            game_time = next((p.game_time for p in reversed(rec.points) if p.game_time), "")
        self.gauge = dial(value, c.px(186), stale)
        c.create_image(c.px(110), c.px(141), image=self.gauge)
        title = "上次氧气" if stale else "当前氧气" if live or idle else "最近氧气"
        c.label(110, 105, title, 13, MUTED, "center", tags="oxygen_title")
        accent = MUTED if stale else AMBER if value is not None and value <= 30 else MINT
        if value is None:
            c.label(110, 141, "—", 42, DIM, "center", NUM, tags="oxygen")
        else:
            c.label(99, 140, str(value), 47, MUTED if stale else WHITE, "center", NUM, tags="oxygen")
            c.label(101+len(str(value))*13, 149, "%", 19, accent, family=NUM)
        detail = {"下降异常，待插值": "等待插值", "捕获失败，自动重试": "正在重试"}.get(
            self.last.status, self.last.status)
        detail_color = accent if live and value is not None else MUTED
        if self.loading:
            detail = "正在加载…"
        elif paused and not self.target:
            detail = "抓取窗口已关闭"
        elif stale:
            detail = "暂时无法识别读数"
        elif can_switch and (warning or rec.timers_reviewed):
            detail = warning or note
            detail_color = AMBER if warning else MUTED
        elif not live:
            detail = "等待采样" if idle else f"{rec.count:,} 个读数"
        c.label(110, 182, detail, 12, detail_color, "center", tags="detail")
        elapsed = rec.elapsed()
        self.trend.show(rec, elapsed)
        self.summary(elapsed, game_time, estimated)

        if live or paused:
            self.button("start", 20, 297, 70, 38, "暂停" if live else "继续" if self.target else "重选",
                        self.pause if live else self.start, "pause" if live else "play" if self.target else "window",
                        "soft" if live else "resume", 13, "left")
            self.button("end", 90, 297, 70, 38, "结束", self.finish, "stop", "end", 13, "right")
        else:
            self.button("start", 20, 297, 140, 38, "开始监控" if self.target else "选择窗口",
                        self.start, "play" if self.target else "window", "primary", 13)
        self.button("board", 168, 297, 109, 38, "详细监控", self.open_board, "external", "board", 13)
        publishing = self.web_phase in ("starting", "connected", "reconnecting")
        self.button("phone", 285, 297, 107, 38, "手机访问", self.phone, "stop" if publishing else "phone",
                    "published" if self.web_phase == "connected" else "pending" if publishing else "soft", 13)

        if live or paused:
            self.button("details", 403, 297, 68, 38, "识别详情", self.diagnostics)
        else:
            self.button("history", 403, 297, 68, 38, "取消加载" if self.loading else "历史回放", self.history)
        c.line(474, 309, 474, 323)
        self.button("folder", 477, 297, 68, 38, "记录目录", self.folder)
        net = {"starting": "正在发布", "connected": "已发布", "reconnecting": "正在重连",
               "error": "发布异常"}.get(self.web_phase)
        sharing = net or ("局域网异常" if self.web.error else "局域网已开启" if self.web.server else
                          "仅本机访问" if self.web.local_server else "网页访问")
        style = "warn" if "异常" in sharing or self.web_phase in ("starting", "reconnecting") else (
            "link" if net or self.web.server else "flat")
        self.button("network", 253, 10, 131, 36, sharing, self.network,
                    "globe" if net else "lan" if self.web.server else "display", style)
        for key in self.buttons.keys()-self.active_buttons:
            self.buttons.pop(key)[1].destroy()


def launch(root):
    root.withdraw()
    root.title("WF Monitor  ·  选择抓取窗口")
    scale = configure_window(root)

    def enter(target):
        if target is None:
            root.destroy()
            return
        return Dashboard(root, None if target is VIEW_ONLY else target, scale=scale)

    picker = WindowPicker(root, scale, enter, startup=True)
    root.deiconify()
    root.lift()
    return picker


if __name__ == "__main__":
    enable_dpi_awareness()
    root = tk.Tk()
    launch(root)
    root.mainloop()
