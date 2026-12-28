"""Storage preferences and on-demand screenshot browsing."""
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser

import cv2 as cv
from PIL import Image, ImageTk

from quick_tunnel import TunnelOptions
from recording import QUALITY, Settings, duration, parse_interval, storage_size
from ui import AMBER, BG, EDGE, FONT, MINT, MUTED, NUM, PANEL, WHITE, Button, Surface
from web_monitor import WebConfig


def address_qr(url, size):
    codes = cv.QRCodeEncoder_create().encode(url)
    codes = cv.copyMakeBorder(codes, 3, 3, 3, 3, cv.BORDER_CONSTANT, value=255)
    width = len(codes) * max(1, size // len(codes))
    return Image.fromarray(codes).resize((width, width), Image.Resampling.NEAREST)


def web_dialog(popup, scale, web, refresh):
    c = Surface(popup, scale)
    px = c.px
    c.configure(width=px(532), height=px(600))
    tabs = Surface(popup, scale, width=px(532), height=px(62))
    tabs.pack()
    tabs.line(26, 61, 506, 61)
    remote = TunnelPanel(popup, scale, web, refresh)
    panels = (c, remote)

    def select(index):
        panels[1-index].pack_forget()
        panels[index].pack()
        for i, tab in enumerate(choices):
            tab.style = "selected" if i == index else "flat"
            tab.paint()

    choices = [Button(tabs, 24+245*i, 12, 239, 38, title, lambda i=i: select(i))
               for i, title in enumerate(("本机与局域网", "临时外网"))]
    select(1 if web.tunnel_phase not in ("idle", "stopped") else 0)
    popup.resizable(False, False)
    popup.grab_set()
    enabled = tk.BooleanVar(value=web.config.enabled)
    share = tk.BooleanVar(value=web.config.share_photos)
    host = tk.StringVar(value=web.config.host)
    port = tk.StringVar(value=str(web.config.port))
    address = tk.StringVar()
    check = tk.Checkbutton(c, text="启用本机与局域网访问", variable=enabled,
                           font=(FONT,-px(16),"bold"), bg=BG, fg=WHITE, selectcolor=EDGE,
                           activebackground=BG, activeforeground=MINT, cursor="hand2")
    check.place(x=px(20), y=px(16), height=px(36))
    c.label(26, 73, "网页只读，显示当前监控或历史回放。无需登录，请仅在可信网络开启。", 13, MUTED)
    for x, width, label, var in ((26, 310, "监听地址", host), (352,154,"端口",port)):
        c.label(x,114,label,13)
        entry = tk.Entry(c, textvariable=var, font=("Segoe UI",-px(15)), bg=PANEL, fg=WHITE,
                         insertbackground=MINT, relief="flat", highlightbackground=EDGE,
                         highlightcolor=MINT, highlightthickness=1)
        entry.place(x=px(x),y=px(131),width=px(width),height=px(37))
    c.label(26,192,"0.0.0.0 监听所有 IPv4 网卡。仅限本机访问可填 127.0.0.1。",13,MUTED)
    c.line(26,216,506,216)
    c.label(26,245,"浏览器访问地址",14,bold=True)
    links = tk.Menubutton(c, textvariable=address, font=("Segoe UI",-px(14)), anchor="w",
                          padx=px(10), bg=PANEL, fg=WHITE, relief="flat", cursor="hand2",
                          activebackground=EDGE,activeforeground=MINT, disabledforeground=MUTED,
                          indicatoron=True, highlightthickness=1,highlightbackground=EDGE)
    menu = tk.Menu(links, tearoff=False, bg=PANEL, fg=WHITE, activebackground=EDGE,
                   activeforeground=MINT, font=("Segoe UI",-px(14)))
    links.configure(menu=menu)
    links.place(x=px(26),y=px(263),width=px(299),height=px(37))

    def choose(url):
        address.set(url)
        c.delete("qr")
        if url.startswith("http://127."):
            c.label(425,315,"仅本机访问",13,MUTED,"center",tags="qr")
            hint = "手机访问需选择电脑的局域网地址。"
        else:
            c.qr = ImageTk.PhotoImage(address_qr(url, px(152)))
            c.create_image(px(425),px(316),image=c.qr,tags="qr")
            hint = "手机扫码打开，请连接相同网络。"
        c.itemconfigure("feedback",text=hint,fill=MUTED)

    def copy():
        popup.clipboard_clear()
        popup.clipboard_append(address.get())
        c.itemconfigure("feedback",text="已复制访问地址",fill=MINT)

    buttons = []
    def status(message=""):
        c.delete("state")
        c.delete("qr")
        for btn in buttons:
            btn.destroy()
        buttons.clear()
        running = web.server is not None
        text = "运行中" if running else "启动失败" if web.error else "未开启"
        c.label(506,34,text,14,MINT if running else AMBER if web.error else MUTED,"e",tags="state")
        links.configure(state="disabled")
        menu.delete(0,"end")
        address.set("开启并应用后显示访问地址")
        c.label(26,373,"开启后可复制地址或用手机扫码查看。",12,MUTED,tags=("state","feedback"),width=px(299))
        if running:
            urls = web.config.urls()
            links.configure(state="normal")
            for url in urls:
                menu.add_command(label=url,command=lambda u=url:choose(u))
            choose(urls[1 if len(urls)>1 else 0])
            buttons.append(Button(c,26,310,143,38,"复制地址",copy,style="soft"))
            buttons.append(Button(c,181,310,144,38,"本机打开",lambda:webbrowser.open(urls[0]),style="soft"))
        else:
            c.label(26,333,"使用局域网时，手机与电脑需连接同一网络。",13,MUTED,tags="state")
        if message or web.error:
            c.itemconfigure("feedback",text=web.error or message,fill=AMBER if web.error else MINT)

    def apply():
        try:
            if not port.get().strip().isdecimal():
                raise ValueError("端口应为 1 到 65535 之间的整数")
            config = WebConfig(enabled.get(), host.get().strip(), int(port.get()), share.get())
            web.apply(config)
        except (OSError, ValueError) as exc:
            refresh()
            status()
            messagebox.showerror("无法应用 Web 监控设置",str(exc),parent=popup)
            return
        refresh()
        status("已保存。请选择当前网络的地址。" if config.enabled else "已关闭本机与局域网访问。")

    status()
    c.line(26,409,506,409)
    photos = tk.Checkbutton(c, text="允许本机与局域网查看游戏截图", variable=share,
                            font=(FONT,-px(15),"bold"), bg=BG, fg=WHITE, selectcolor=EDGE,
                            activebackground=BG, activeforeground=MINT, cursor="hand2")
    photos.place(x=px(20), y=px(420), height=px(34))
    c.label(26,472,"新截图需在「监控设置」中开启保存。回放时可查看已有截图。",13,MUTED)
    c.label(26,500,"开启后，能访问网页的设备也能看到截图中的昵称和聊天内容。",13,AMBER)
    c.label(26,556,"应用后立即生效，重启程序保留设置",12,MUTED)
    Button(c,377,535,129,42,"应用设置",apply,style="primary")


class TunnelPanel(Surface):
    """The dialog observes a session owned by WebMonitor. Closing it never extends the timer."""
    def __init__(self, popup, scale, web, refresh):
        super().__init__(popup, scale)
        self.configure(width=self.px(532), height=self.px(600))
        self.web, self.refresh = web, refresh
        previous = web.tunnel.options if web.tunnel else None
        self.email = tk.StringVar(self, previous.email if previous else "")
        self.hours = tk.StringVar(self)
        self.minutes = tk.StringVar(self)
        self.photos = tk.BooleanVar(self, False)
        self.set_minutes(previous.minutes if previous else 720)
        self.last = None
        self.bind("<Destroy>", lambda _: self.after_cancel(self.timer))
        self.poll()

    def set_minutes(self, minutes):
        self.hours.set(str(minutes // 60))
        self.minutes.set(f"{minutes % 60:02d}")

    def entry(self, variable, x, y, width, center=False):
        px = self.px
        field = tk.Entry(self, textvariable=variable, font=("Segoe UI", -px(15)),
                         bg=PANEL, fg=WHITE, highlightbackground=EDGE, highlightcolor=MINT,
                         highlightthickness=1, insertbackground=MINT, relief="flat",
                         justify="center" if center else "left")
        field.place(x=px(x), y=px(y), width=px(width), height=px(38))
        return field

    def form(self, phase, message):
        self.label(26, 34, "临时外网访问", 17, bold=True)
        self.label(506, 34, "Cloudflare Quick Tunnel", 13, MUTED, "e", NUM)
        self.label(26, 69, "手机可用移动网络扫码访问，无需启用局域网或安装客户端。", 13, MUTED)
        self.label(26, 112, "验证邮箱", 14, bold=True)
        self.entry(self.email, 26, 132, 480)
        self.label(26, 192, "仅此邮箱可以访问。扫码后，在手机浏览器中输入邮件验证码。", 13, MUTED)
        self.line(26, 218, 506, 218)
        self.label(26, 247, "有效时长", 14, bold=True)
        self.label(506, 247, "1 分钟至 24 小时", 13, MUTED, "e")
        self.entry(self.hours, 26, 268, 57, True)
        self.label(92, 287, "小时", 13, MUTED)
        self.entry(self.minutes, 133, 268, 57, True)
        self.label(199, 287, "分钟", 13, MUTED)
        for i, h in enumerate((1, 6, 12, 24)):
            Button(self, 249+65*i, 268, 62, 38, f"{h} 小时",
                   lambda h=h: self.set_minutes(h*60), style="soft")
        self.line(26, 330, 506, 330)
        check = tk.Checkbutton(self, text="本次允许外网查看游戏截图", variable=self.photos,
                               font=(FONT, -self.px(14), "bold"), bg=BG, fg=WHITE, selectcolor=EDGE,
                               activebackground=BG, activeforeground=MINT, cursor="hand2")
        check.place(x=self.px(20), y=self.px(344), height=self.px(34))
        self.label(26, 399, "开启后，验证通过的访客可查看截图，包含昵称和聊天内容。", 13, AMBER)
        self.box(26, 429, 480, 76, PANEL, 12)
        self.label(41, 451, "外网跟随面板切换监控和历史回放，流量经 Cloudflare 转发。", 13, WHITE)
        self.label(41, 480, "从点击开启时计时，到期或退出程序自动关闭，不随重启恢复。", 13, MUTED)
        note = {"expired": "时长已到，外网访问已自动关闭。", "stopped": "外网访问已关闭。"}.get(phase)
        self.label(26, 556, message or note or "每次开启都会生成新的临时网址。", 13,
                   AMBER if message else MUTED, tags="feedback", width=self.px(308))
        Button(self, 353, 534, 153, 44, "开启临时穿透", self.start, style="primary")

    def start(self):
        try:
            hours, minutes = self.hours.get().strip(), self.minutes.get().strip()
            if not (hours.isdecimal() and minutes.isdecimal()
                    and len(hours) <= 2 and len(minutes) <= 2 and int(minutes) < 60):
                raise ValueError("请填写整数小时和分钟，分钟应在 0 到 59 之间。")
            options = TunnelOptions(self.email.get(), 60*int(hours)+int(minutes), self.photos.get())
            self.web.start_tunnel(options)
        except (OSError, RuntimeError, ValueError) as exc:
            self.itemconfigure("feedback", text=str(exc), fill=AMBER)
            return
        self.photos.set(False)
        self.refresh()
        self.sync()

    def stop(self):
        self.web.stop_tunnel()
        self.refresh()
        self.sync()

    def session(self, status):
        options = self.web.tunnel.options
        connected = status.phase == "connected"
        title = {"connected": "外网已开启", "starting": "正在建立连接",
                 "reconnecting": "正在重新连接"}[status.phase]
        self.label(26, 34, title, 17, MINT if connected else AMBER, bold=True)
        self.label(397, 34, "剩余", 13, MUTED, "e")
        self.label(506, 33, "", 21, WHITE, "e", NUM, tags="remaining")
        self.line(26, 65, 506, 65)
        if connected:
            self.box(156, 86, 220, 220, "#ffffff", 14)
            self.qr = ImageTk.PhotoImage(address_qr(status.url, self.px(216)))
            self.create_image(self.px(266), self.px(196), image=self.qr)
            self.label(266, 332, "手机扫码后，输入指定邮箱收到的验证码", 14, WHITE, "center")
            self.address = tk.StringVar(self, status.url)
            link = self.entry(self.address, 26, 360, 373)
            link.configure(state="readonly", readonlybackground=PANEL, font=("Segoe UI", -self.px(13)))
            Button(self, 407, 360, 99, 38, "复制链接", self.copy, style="soft")
        else:
            self.symbol(266, 184, "logo", MINT, 55)
            self.label(266, 254, "正在连接 Cloudflare…", 16, WHITE, "center")
            self.label(266, 292, "确认邮箱保护和连接就绪后，将在这里显示二维码。", 13, MUTED, "center")
        self.line(26, 422, 506, 422)
        self.label(26, 453, "验证邮箱", 13, MUTED)
        email = options.email
        if len(email) > 40:
            email = email[:22] + "…" + email[-17:]
        self.label(115, 453, email, 14, WHITE, width=self.px(390))
        self.label(26, 489, "外网截图", 13, MUTED)
        self.label(115, 489, "已允许" if options.share_photos else "未共享", 14,
                   AMBER if options.share_photos else WHITE)
        self.label(26, 556, "关闭此窗口后，穿透仍将运行至到期。", 13, MUTED, tags="feedback")
        Button(self, 360, 534, 146, 44, "关闭穿透" if connected else "取消连接",
               self.stop, style="stop")

    def copy(self):
        if self.web.tunnel.ready and self.last is self.web.tunnel.status:
            self.clipboard_clear()
            self.clipboard_append(self.last.url)
            self.itemconfigure("feedback", text="临时链接已复制", fill=MINT)

    def sync(self):
        tunnel = self.web.tunnel
        status = tunnel.status if tunnel else None
        if status is not self.last or not self.find_all():
            self.last = status
            self.delete("all")
            for child in self.winfo_children():
                child.destroy()
            if tunnel and tunnel.active:
                self.session(status)
            else:
                self.form(self.web.tunnel_phase, status.message if status else "")
        if tunnel and tunnel.active:
            self.itemconfigure("remaining", text=duration(tunnel.remaining))

    def poll(self):
        self.sync()
        self.timer = self.after(300, self.poll)


def storage_dialog(popup, scale, current, apply):
    surface = Surface(popup, scale)
    px = surface.px
    surface.configure(width=px(540), height=px(508))
    surface.pack()
    popup.resizable(False, False)
    popup.grab_set()
    folder = tk.StringVar(value=str(current.directory))
    enabled = tk.BooleanVar(value=current.screenshots)
    quality = tk.StringVar(value=current.quality)
    limit = tk.StringVar(value=str(current.limit_mb or ""))
    step = tk.StringVar(value=f"{current.interval:g}")

    def entry(var, x, y, width):
        widget = tk.Entry(surface, textvariable=var, font=(FONT, -px(13)),
                          bg=PANEL, fg=WHITE, insertbackground=MINT, relief="flat",
                          highlightbackground=EDGE, highlightcolor=MINT, highlightthickness=1)
        widget.place(x=px(x), y=px(y), width=px(width), height=px(35))
        return widget

    def choose():
        selected = filedialog.askdirectory(title="选择数据目录", parent=popup, initialdir=folder.get())
        if selected:
            folder.set(selected)
            field.xview_moveto(1.0)

    def save():
        try:
            seconds = parse_interval(step.get())
            dest = Path(folder.get().strip()).expanduser()
            if not dest.is_absolute():
                raise ValueError("请选择完整的存储路径。")
            mb = int(limit.get().strip() or "0")
            if mb < 0:
                raise ValueError("容量上限应为非负整数。")
            dest.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=dest):
                pass
            settings = Settings(dest, enabled.get(), quality.get(), mb, seconds)
            settings.save()
        except (ValueError, OSError) as exc:
            messagebox.showerror("无法保存设置", str(exc), parent=popup)
            return
        apply(settings)
        popup.destroy()

    surface.label(26, 30, "数据存储目录", 15, bold=True)
    field = entry(folder, 26, 54, 392)
    Button(surface, 427, 53, 88, 37, "浏览…", choose, style="soft")
    surface.label(26, 112, "每次监控使用独立文件夹，自动保存到 SQLite 数据库。", 13, MUTED)
    surface.line(26, 139, 514, 139)
    surface.label(26, 173, "记录步长", 14)
    entry(step, 112, 155, 95)
    surface.label(221, 173, "秒    默认 3 秒，可输入 1.5 等小数", 13, MUTED)
    surface.line(26, 206, 514, 206)
    check = tk.Checkbutton(surface, variable=enabled, text="同步保存游戏截图",
                           font=(FONT, -px(14), "bold"), bg=BG, fg=WHITE, selectcolor=EDGE,
                           activebackground=BG, activeforeground=MINT, cursor="hand2")
    check.place(x=px(20), y=px(216), height=px(34))
    options = []
    for i, name in enumerate(QUALITY):
        choice = tk.Radiobutton(surface, text=name, value=name, variable=quality, indicatoron=False,
                                bg=PANEL, fg=WHITE, selectcolor="#236153", relief="flat", bd=0,
                                activebackground=EDGE, activeforeground=MINT,
                                font=(FONT,-px(13)), cursor="hand2")
        choice.place(x=px(26+124*i), y=px(259), width=px(116), height=px(35))
        options.append(choice)
    notes = {"节省空间":"JPEG 60  ·  长边最多 1280 像素，适合长时间监控",
             "均衡":"JPEG 80  ·  长边最多 1920 像素，兼顾画质和空间",
             "高清":"JPEG 93  ·  保留原始尺寸，方便查看细节",
             "原图":"PNG 无损  ·  保留原始尺寸，文件较大"}

    def update_note(*_):
        surface.delete("note")
        for control in options:
            control.configure(state="normal" if enabled.get() else "disabled")
        surface.label(26, 317, notes[quality.get()] if enabled.get() else "仅在内存中识别游戏画面，不保存截图文件。",
                      13, MINT, tags="note")
    surface.label(26, 361, "单次截图总量上限", 14)
    cap = entry(limit, 168, 343, 115)
    cap.configure(disabledbackground=PANEL,disabledforeground=MUTED)
    options.append(cap)
    update_note()
    for var in (quality, enabled):
        var.trace_add("write", update_note)
    surface.label(296, 361, "MB    留空或填 0 不限制", 13, MUTED)
    surface.label(26, 403, "达到上限后继续记录数值，不再写入截图。", 13, MUTED)
    surface.line(26, 427, 514, 427)
    surface.label(26, 467, "保存后，下次开始监控时生效", 13, MUTED)
    Button(surface, 392, 446, 122, 42, "保存设置", save, style="primary")


class Gallery:
    def __init__(self, popup, scale, recording, selected):
        self.root, self.recording = popup, recording
        self.index = recording.photos.index(selected) if selected else len(recording.photos)-1
        self.canvas = Surface(popup, scale)
        self.canvas.pack(fill="both", expand=True)
        px = self.canvas.px
        popup.geometry(f"{px(860)}x{px(570)}")
        popup.minsize(px(700),px(360))
        self.prev = Button(self.canvas,0,0,82,36,"上一张",lambda:self.move(-1),style="soft")
        self.next = Button(self.canvas,0,0,82,36,"下一张",lambda:self.move(1),style="soft")
        self.original = None
        self.pending = None
        popup.bind("<Left>", lambda _: self.move(-1))
        popup.bind("<Right>", lambda _: self.move(1))
        popup.bind("<Destroy>", self.cancel)
        self.canvas.bind("<Configure>", self.resize)
        self.move(0)

    def cancel(self, event):
        if self.pending and event.widget is self.root:
            self.root.after_cancel(self.pending)

    def resize(self, _):
        if self.pending:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after(65, self.render)

    def move(self, delta):
        photos = self.recording.photos
        self.index = (self.index+delta) % len(photos)
        p = photos[self.index]
        self.root.title(f"游戏截图   ·   {self.index+1} / {len(photos)}")
        self.original = None
        try:
            base = self.recording.path.parent.resolve()
            path = (base / p.photo).resolve()
            if path.is_relative_to(base):
                with Image.open(path, formats=["JPEG","PNG"]) as image:
                    self.original = image.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
        self.render()

    def render(self):
        self.pending = None
        c = self.canvas
        w,h = c.winfo_width(),c.winfo_height()
        if min(w,h) < c.px(100):
            return
        c.delete("all")
        p = self.recording.photos[self.index]
        space = h-c.px(62)
        if self.original:
            image = self.original
            k = min(w/image.width, space/image.height)
            fit = image.resize((max(1,round(k*image.width)), max(1,round(k*image.height))),
                               Image.Resampling.LANCZOS)
            self.photo = ImageTk.PhotoImage(fit)
            c.create_image(w/2, space/2, image=self.photo)
        else:
            c.label(w/2/c.scale, space/2/c.scale, "截图已移动或无法读取", 16, MUTED, "center")
        value = p.label
        if "估算" in p.status:
            value += f" ({p.status})"
        info = f"{p.stamp[-8:]}    ·    任务 {p.game_time or '—'}    ·    氧气 {value}    ·    {storage_size(p.size)}"
        if p.visitor:
            info += "    ·    " + p.visitor
        c.label(18, h/c.scale-31, info, 13)
        self.prev.place_configure(x=w-c.px(186),y=h-c.px(49))
        self.next.place_configure(x=w-c.px(98),y=h-c.px(49))
