"""Local, opt-in oxygen monitoring dashboard for Windows."""
import os
from queue import Empty, Queue
from functools import partial
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageTk

from chart import Plot
from dialogs import Gallery, storage_dialog, web_dialog
from monitor import Monitor, Update
from recording import CONFIG, Recording, Settings, duration, storage_size
from web_monitor import WebMonitor
from ui import (AMBER, BG, BLUE, DIM, EDGE, FONT, MINT, MUTED, NUM, PANEL, WHITE,
                Button, Surface, dark_title, icon)
from windows import enable_dpi_awareness


class Dashboard:
    def __init__(self, root):
        self.root = root
        root.title("WF Monitor  ·  氧气监控  v6")
        root.configure(bg=BG)
        scale = min(root.winfo_fpixels("1i")/96, (root.winfo_screenheight()-92)/680,
                    (root.winfo_screenwidth()-40)/880)
        self.c = Surface(root, scale)
        self.c.pack(fill="both", expand=True)
        px = self.c.px
        root.geometry(f"{px(880)}x{px(680)}")
        root.minsize(px(760), px(650))
        root.iconphoto(True, icon("logo", MINT, 64))
        dark_title(root)
        self.plot = Plot(self.c, self.gallery)
        self.settings = Settings.load()
        self.mode = "idle"
        self.period = 300
        self.period_actions = {s: partial(self.set_period, s) for s in (60,300,900,0)}
        self.pinned = False
        self.recording = Recording()
        self.last = Update("尚未开始")
        self.monitor = self.worker = None
        self.updates = Queue()
        self.loading = None
        self.web = WebMonitor(CONFIG.with_name("web.json"))
        self.buttons = {}
        self.redraw = None
        self.c.bind("<Configure>", self.schedule_render)
        self.render()
        self.root.after(100, self.poll)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def schedule_render(self, _):
        if self.redraw:
            self.root.after_cancel(self.redraw)
        self.redraw = self.root.after(60, self.render)

    def start(self):
        self.cancel_history()
        if self.mode == "paused":
            self.recording.start()
            self.monitor.paused.clear()
        else:
            self.recording = Recording(self.settings.directory, self.settings.limit_mb, self.settings.interval)
            self.updates = Queue()
            self.monitor = Monitor(self.updates.put, self.settings.quality if self.settings.screenshots else None,
                                   self.settings.interval)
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

    def finish(self):
        if self.monitor:
            self.monitor.stop.set()
            self.worker.join()
            self.drain()
            self.monitor = self.worker = None
        self.recording.close()
        self.mode = "finished"
        self.last = Update("监控已结束")
        self.render()

    def close(self):
        self.cancel_history()
        self.web.stop()
        self.root.withdraw()
        if self.monitor:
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
                self.recording.record(update)
                update.snapshot = None
                if self.recording.capped:
                    self.monitor.quality = None
                changed = True

    def poll(self):
        if self.drain() or self.web_phase != self.web.tunnel_phase:
            self.render()
        if self.mode == "active":
            self.c.itemconfigure("time", text=duration(self.recording.elapsed()))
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

        def load():
            try:
                result.put(Recording.load(name, cancelled.is_set))
            except Exception as exc:
                result.put(exc)

        def complete():
            if cancelled.is_set():
                return
            try:
                recording = result.get_nowait()
            except Empty:
                self.root.after(50, complete)
                return
            self.loading = None
            if isinstance(recording, Exception):
                self.render()
                messagebox.showerror("无法读取记录", str(recording), parent=self.root)
            else:
                self.show_history(recording)

        Thread(target=load, name="History", daemon=True).start()
        self.render()
        self.root.after(50, complete)

    def show_history(self, recording):
        self.recording = recording
        self.mode = "history"
        self.period = 0
        count = self.recording.reviewed + self.recording.interpolated
        self.last = Update(f"历史回放 · 补全 {count} 点" if count else "历史回放")
        self.render()

    def configure_storage(self):
        def apply(settings):
            self.settings = settings
            self.render()
        storage_dialog(self.popup("监控设置"), self.c.scale, self.settings, apply)

    def configure_web(self):
        web_dialog(self.popup("Web 监控"), self.c.scale, self.web, self.render)

    def gallery(self, point=None):
        if self.recording.photos:
            Gallery(self.popup("游戏截图"), self.c.scale, self.recording, point)

    def popup(self, title):
        popup = tk.Toplevel(self.root, bg=BG)
        popup.title(title)
        popup.transient(self.root)
        popup.bind("<Escape>", lambda _: popup.destroy())
        dark_title(popup)
        return popup

    def visits(self):
        popup = self.popup("追随者到访记录")
        px = self.c.px
        area = tk.Text(popup, width=65, height=14, bg=PANEL, fg=WHITE, bd=0,
                       highlightthickness=0, padx=px(18), pady=px(14), spacing3=px(10),
                       font=(FONT, -px(14)), tabs=[px(i) for i in (90, 186, 282, 370, 436)])
        scroll = tk.Scrollbar(popup, command=area.yview)
        area.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        area.pack(fill="both", expand=True)
        area.tag_configure("head", foreground=MUTED)
        area.insert("end", "追随者\t挂机时长\t监控时长\t本地时间\t氧气\t截图\n", "head")
        for i,p in enumerate(reversed(self.recording.visits)):
            value = p.label
            area.insert("end", f"{p.visitor}\t{p.game_time or '—'}\t{duration(p.seconds)}\t{p.stamp[-8:]}\t{value}\t")
            if p.photo:
                link = f"photo{i}"
                area.insert("end", "查看", link)
                area.tag_configure(link, foreground=MINT, underline=True)
                area.tag_bind(link, "<Button-1>", lambda _, point=p: self.gallery(point))
            else:
                area.insert("end", "—")
            area.insert("end", "\n")
        area.configure(state="disabled")

    def details(self):
        popup = self.popup("采样详情")
        px = self.c.px
        r = self.last.reading
        if r and r.patch is not None:
            thumb = Image.fromarray(r.patch[:, :, ::-1]).resize((px(328), px(144)))
            popup.preview = ImageTk.PhotoImage(thumb)
            tk.Label(popup, image=popup.preview, bg=BG).pack(padx=px(20), pady=px(16))
            num = f"{r.digits}%" if r.digits is not None else "—"
            ring = f"{r.ring:.1f}%" if r.ring is not None else "—"
            text = f"{r.anchor.label}   ·   HUD  {r.anchor.scale:.2f}×\n数字  {num}      圆环  {ring}"
        else:
            text = self.last.detail or self.last.status
        tk.Label(popup, text=text, fg=WHITE, bg=BG, font=(FONT, -px(14)),
                 wraplength=px(340)).pack(padx=px(22), pady=px(18))

    def button(self, key, *args, **kw):
        # Reuse controls on each sample so focus and held clicks survive a refresh.
        self.active_buttons.add(key)
        spec = (args, kw)
        if key in self.buttons:
            old, obj = self.buttons[key]
            if old == spec:
                return
            obj.destroy()
        self.buttons[key] = (spec, Button(self.c, *args, **kw))

    def set_period(self, seconds):
        self.period = seconds
        self.render()

    def ring(self, x, y, value):
        image = Image.new("RGBA", (424,424))
        draw = ImageDraw.Draw(image)
        draw.ellipse((16,16,408,408), outline="#2c3542", width=25)
        color = AMBER if value is not None and value <= 30 else MINT
        if value:
            draw.arc((16,16,408,408), -90, -90+3.6*value, fill=color, width=25)
        c = self.c
        self.gauge = ImageTk.PhotoImage(image.resize((c.px(106),)*2, Image.Resampling.LANCZOS))
        c.create_image(c.px(x), c.px(y), image=self.gauge)
        c.label(x,y-1, "—" if value is None else f"{value}%", 27,
                color if value is not None else DIM, "center", NUM)

    def render(self):
        self.redraw = None
        c, rec = self.c, self.recording
        self.web.publish(self.mode, rec, self.last, self.settings)
        self.web_phase = self.web.tunnel_phase
        w, h = round(c.winfo_width()/c.scale), round(c.winfo_height()/c.scale)
        if w < 400:
            return
        c.delete("all")
        self.active_buttons = set()
        live = self.mode == "active"
        finished = self.mode in ("finished", "history")
        c.symbol(41, 37, "logo", MINT, 34)
        c.label(69, 35, "WF Monitor", 22, WHITE, family=NUM)
        if w >= 860:
            c.line(203, 26, 203, 48, "#343d4c")
            c.label(221, 37, "氧气监控", 15, MUTED)
        web_label = {"starting": "外网连接中", "connected": "外网已开启", "reconnecting": "外网重连中",
                     "error": "外网异常"}.get(self.web_phase)
        web_style = ("stop" if self.web.error or self.web_phase == "error" else
                     "selected" if self.web.server or web_label else "flat")
        self.button("web", w-556, 17, 92, 40, web_label or ("Web 异常" if self.web.error else "Web 监控"),
                    self.configure_web, style=web_style)
        self.button("settings", w-462, 17, 93, 40, "监控设置", self.configure_storage)
        self.button("pin", w-366, 17, 84, 40, "已置顶" if self.pinned else "置顶", self.pin,
                    "pin", "selected" if self.pinned else "flat")
        if live or self.mode == "paused":
            self.button("end", w-271, 17, 105, 40, "结束监控", self.finish, "stop", "stop")
        elif self.loading is not None:
            self.button("history", w-271, 17, 105, 40, "取消加载", self.history, "stop", "stop")
        else:
            self.button("history", w-271, 17, 105, 40, "历史记录", self.history, "history", "soft")
        self.button("start", w-155, 17, 132, 40, "暂停监控" if live else
                    ("继续监控" if self.mode == "paused" else "开始监控"),
                    self.pause if live else self.start, "pause" if live else "play", "primary")

        c.box(24, 76, w-48, h-211, PANEL, 17)
        value = self.last.reading.value if self.last.reading else None
        game_time = self.last.game_time
        if finished or self.mode == "paused":
            value = next((p.value for p in reversed(rec.points) if p.value is not None), None)
            game_time = next((p.game_time for p in reversed(rec.points) if p.game_time), "")
        self.ring(102, 151, value)
        c.label(174, 136, "最近氧气" if finished or self.mode == "paused" else "当前氧气",
                16, WHITE, bold=True)
        status = "正在复核历史截图…" if self.loading is not None else self.last.status
        c.label(174, 163, status, 12, MINT if live and value is not None else MUTED)
        start = 308
        c.line(start-14, 119, start-14, 183)
        stats = [
            ("平均氧气", f"{rec.total/rec.count:.1f}%" if rec.count else "—", "mean", BLUE),
            ("最低氧气", f"{rec.low}%" if rec.count else "—", "down", AMBER),
            ("最高氧气", f"{rec.high}%" if rec.count else "—", "up", MINT),
            ("挂机时长", game_time or "—", "time", MUTED),
        ]
        for i,(name, text, mark, color) in enumerate(stats):
            x = start+(w-start-32)*(i+.5)/4
            c.symbol(x-32, 132, mark, color, 16)
            c.label(x+10,132,name,13,MUTED,"center")
            c.label(x,165,text,23 if i==3 else 25,WHITE,"center",NUM)
        c.line(50, 223, w-50, 223)
        chart_y = 258
        c.label(51, chart_y, "氧气变化", 16, WHITE, bold=True)
        c.symbol(153, chart_y, "visit", AMBER, 14)
        c.label(168, chart_y, "追随者到访", 12, MUTED)
        for i,(sec, label) in enumerate(((60,"1 分钟"),(300,"5 分钟"),(900,"15 分钟"),(0,"全程"))):
            self.button(("period", sec), w-321+69*i, chart_y-17, 67, 34, label,
                        self.period_actions[sec], style="selected" if self.period==sec else "flat", bg=PANEL)
        self.plot.plot((101, chart_y+42, w-70, h-187), rec, self.period, self.mode=="idle")
        c.box(24,h-121,w-48,64,PANEL,14)
        c.symbol(53, h-89, "visit", AMBER, 21)
        c.label(74,h-89,"追随者到访",14,WHITE,bold=True)
        c.label(164,h-89,f"{len(rec.visits)} 次",14,AMBER)
        c.line(223,h-100,223,h-78)
        if rec.visits:
            p = rec.visits[-1]
            oxygen = f"氧气 {p.label}" if p.value is not None else "无氧气读数"
            c.label(246,h-89,f"最近    {p.visitor}     ·     任务 {p.game_time or '—'}     ·     {oxygen}",13,MUTED)
            self.button("events",w-148,h-107,107,36,"全部到访  ›",self.visits,bg=PANEL)
        else:
            c.label(246,h-89,"暂无到访记录",13,DIM)
        status = {"idle":"等待开始", "paused":"已暂停", "active":"监控中",
                  "finished":"已结束", "history":"历史记录"}[self.mode]
        warning = rec.error or rec.capped or rec.photo_error or self.last.detail=="截图编码失败"
        if warning:
            status = ("记录写入失败" if rec.error else "截图已达上限" if rec.capped else "截图保存失败")
        c.create_oval(c.px(29), c.px(h-32), c.px(37), c.px(h-24), outline="",
                      fill=AMBER if warning else MINT if live else DIM)
        c.label(46,h-28,status,12,AMBER if warning else MUTED)
        c.label(129,h-28,duration(rec.elapsed()),13,WHITE,family=NUM,tags="time")
        if rec.photos:
            usage = storage_size(rec.photo_bytes)
            estimate = storage_size(rec.photo_bytes/len(rec.photos)*3600/rec.interval)
            hint = f"{usage}   ·   约 {estimate}/小时"
            if w >= 840 or not live:
                hint = f"{rec.count} 个读数   ·   " + hint
            if w >= 880:
                hint = f"{rec.interval:g} 秒   ·   " + hint
        else:
            step = self.settings.interval if self.mode == "idle" else rec.interval
            if self.monitor:
                save = self.monitor.quality or "关闭"
            else:
                save = self.settings.quality if self.settings.screenshots else "关闭"
            hint = f"每 {step:g} 秒采样    ·    " + (f"{rec.count} 个读数" if finished else f"截图 {save}")
        c.label(202,h-28,hint,12,MUTED)
        if live:
            self.button("details",w-318,h-46,82,36,"采样详情",self.details)
        if rec.photos:
            self.button("photos",w-234,h-46,96,36,f"截图 {len(rec.photos)}",self.gallery)
        self.button("folder", w-139,h-46,117,36,"记录目录",self.folder,"folder")
        for key in self.buttons.keys()-self.active_buttons:
            self.buttons.pop(key)[1].destroy()


if __name__ == "__main__":
    enable_dpi_awareness()
    root = tk.Tk()
    Dashboard(root)
    root.mainloop()
