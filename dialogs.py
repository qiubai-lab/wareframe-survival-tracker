"""Desktop preferences and mobile publishing. Services belong to the dashboard."""
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog
import webbrowser

import cv2 as cv
from PIL import Image, ImageTk

from chart import trace
from quick_tunnel import TunnelOptions
from recording import QUALITY, Settings, duration, parse_interval
from ui import (AMBER, BG, DIM, MINT, MUTED, NAV, NUM, PANEL, TINT, WHITE,
                Button, Surface, Switch, dark_title)
from web_monitor import WebConfig


def address_qr(url, size):
    codes = cv.QRCodeEncoder_create().encode(url)
    codes = cv.copyMakeBorder(codes, 3, 3, 3, 3, cv.BORDER_CONSTANT, value=255)
    width = len(codes) * max(1, size // len(codes))
    return Image.fromarray(codes).resize((width, width), Image.Resampling.NEAREST)


class Dialog:
    def __init__(self, app, title, width, height=520):
        self.app = app
        root = app.root
        px = app.c.px
        win = self.win = tk.Toplevel(root, bg=BG)
        win.withdraw()
        win.title(f"WF Monitor  ·  {title}")
        win.transient(root)
        win.resizable(False, False)
        w, h = px(width), px(height)
        x = min(max(0, root.winfo_rootx() + (root.winfo_width()-w)//2), win.winfo_screenwidth()-w-12)
        y = min(max(0, root.winfo_rooty() + (root.winfo_height()-h)//2-26), win.winfo_screenheight()-h-84)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        dark_title(win)

    def show(self):
        self.win.deiconify()
        self.win.lift()
        self.win.focus_set()


class MobileAccess(Dialog):
    def __init__(self, app):
        super().__init__(app, "手机访问", 492, 406)
        self.panel = TunnelPanel(self)
        self.panel.pack(fill="both", expand=True)

    def close(self):
        self.app.mobile = None
        self.win.destroy()


class Preferences(Dialog):
    def __init__(self, app):
        super().__init__(app, "设置", 732)
        win, px = self.win, app.c.px
        menu = self.menu = Surface(win, app.c.scale, NAV)
        menu.place(x=0, y=0, width=px(176), relheight=1)
        menu.symbol(33, 41, "logo", MINT, 29)
        menu.label(57, 40, "WF Monitor", 18, WHITE, family=NUM)
        menu.label(24, 96, "监控", 12, DIM)
        menu.label(24, 235, "网页访问", 12, DIM)
        menu.line(20, 448, 156, 448)
        self.buttons, self.pages = {}, {}
        self.current = None
        for key, title, mark, top, page in (
                ("storage", "采样与存储", "settings", 113, StoragePage),
                ("diagnostics", "识别详情", "focus", 159, DiagnosticsPage),
                ("local", "本机看板", "display", 252, LocalPage),
                ("lan", "局域网共享", "lan", 298, LanPage)):
            self.buttons[key] = Button(menu, 11, top, 154, 42, title,
                                       lambda k=key: self.select(k), mark, "nav", 14)
            self.pages[key] = page(self)
        self.status = None

    def select(self, key):
        if self.current:
            self.pages[self.current].place_forget()
        self.current = key
        for name, button in self.buttons.items():
            button.style = "here" if name == key else "nav"
            button.paint()
        px = self.menu.px
        page = self.pages[key]
        page.place(x=px(176), y=0, width=px(556), height=px(520))
        self.tick()
        self.show()

    def tick(self):
        app, menu = self.app, self.menu
        status = (app.status, int(app.recording.elapsed()), app.web.local_server,
                  app.web.server, app.web.error)
        if self.status != status:
            self.status = status
            menu.delete("state")
            color = MINT if app.mode == "active" else AMBER if app.mode == "paused" else MUTED
            menu.label(23, 482, "●", 11, color, tags="state")
            menu.label(42, 482, app.status, 13, color, tags="state")
            menu.label(155, 482, duration(status[1]), 12, MUTED, "e", NUM, tags="state")
            for key, color in (
                    ("local", MINT if app.web.local_server else None),
                    ("lan", AMBER if app.web.error else MINT if app.web.server else None)):
                button = self.buttons[key]
                if button.indicator != color:
                    button.indicator = color
                    button.paint()
        self.pages[self.current].sync()

    def close(self):
        self.app.preferences = None
        self.win.destroy()


class Page(Surface):
    def __init__(self, dialog):
        super().__init__(dialog.win, dialog.app.c.scale)
        self.app = dialog.app
        self.web = self.app.web
        self.traces = []

    def watch(self, *variables):
        for var in variables:
            self.traces.append((var, var.trace_add("write", self.changed)))

    def destroy(self):
        # Release Tcl callbacks and widget references on the Tk thread. Cyclic
        # garbage can otherwise finalize Tk variables on the capture thread.
        for var, callback in self.traces:
            var.trace_remove("write", callback)
        self.traces.clear()
        super().destroy()

    def sync(self):
        pass

    def header(self, title, description):
        self.label(32, 37, title, 21, bold=True)
        self.label(32, 69, description, 13, MUTED)
        self.line(32, 92, 524, 92)

    def footer(self, hint, action, command, mark="", style="primary", *, left=32, right=524, y=448):
        self.line(left, y, right, y)
        self.hint = hint
        self.label(left, y+36, hint, 12, MUTED, tags="feedback", width=self.px(right-left-162))
        return Button(self, right-140, y+15, 142, 42, action, command, mark, style, 14)

    def feedback(self, message="", color=MUTED):
        msg = str(message).replace("\n", " ")
        if len(msg) > 48:
            msg = msg[:45] + "…"
        self.itemconfigure("feedback", text=msg or self.hint, fill=color)

    def copy(self, url):
        self.clipboard_clear()
        self.clipboard_append(url)
        self.feedback("链接已复制", MINT)

    def qr_code(self, url, x, y, size):
        self.box(x-size/2, y-size/2, size, size, "#ffffff", 11)
        self.qr = ImageTk.PhotoImage(address_qr(url, self.px(size-5)))
        self.create_image(self.px(x), self.px(y), image=self.qr)

    def clear(self):
        for child in self.winfo_children():
            child.destroy()
        self.delete("all")


class StoragePage(Page):
    def __init__(self, prefs):
        super().__init__(prefs)
        cfg = self.app.settings
        self.folder = tk.StringVar(self, str(cfg.directory))
        self.step = tk.StringVar(self, f"{cfg.interval:g}")
        self.photos = tk.BooleanVar(self, cfg.screenshots)
        self.quality = cfg.quality
        self.limit = tk.StringVar(self, str(cfg.limit_mb or ""))
        self.header("采样与存储", "每次监控单独保存一份记录。调整设置不会影响正在进行的任务。")
        self.label(32, 124, "采样间隔", 14, bold=True)
        self.label(32, 149, "最短 1 秒，支持 1.5 等小数", 13, MUTED)
        self.field(self.step, 390, 117, 94, True)
        self.label(524, 136, "秒", 14, MUTED, "e")
        self.label(32, 194, "记录目录", 14, bold=True)
        self.path = self.field(self.folder, 32, 214, 393)
        Button(self, 433, 213, 93, 40, "浏览", self.choose, "folder", "soft")
        self.line(32, 275, 524, 275)
        self.label(32, 305, "保存游戏截图", 14, bold=True)
        self.switch = Switch(self, 481, 290, self.photos, self.update_controls)
        self.label(32, 330, "", 13, MUTED, tags="quality")
        self.choices = {}
        for i, name in enumerate(QUALITY):
            self.choices[name] = Button(self, 31+125*i, 348, 119, 36, name,
                                        lambda n=name: self.update_controls(n), style="soft")
        self.label(32, 413, "单次截图上限", 14, tags="cap")
        self.label(140, 413, "留空或填 0 不限制", 12, MUTED)
        self.cap = self.field(self.limit, 374, 394, 110, True)
        self.label(524, 413, "MB", 14, MUTED, "e", NUM)
        self.footer("保存后，下次开始监控时生效", "保存设置", self.save)
        self.update_controls()
        self.feedback()
        self.watch(self.folder, self.step, self.limit)

    def destroy(self):
        self.path = self.switch = self.cap = None
        self.choices.clear()
        super().destroy()

    def changed(self, *_):
        self.feedback("更改尚未保存", AMBER)

    def choose(self):
        selected = filedialog.askdirectory(title="选择记录目录", parent=self.winfo_toplevel(),
                                            initialdir=self.folder.get())
        if selected:
            self.folder.set(selected)
            self.path.xview_moveto(1.)

    def update_controls(self, quality=None):
        if quality:
            self.quality = quality
        enabled = self.photos.get()
        for name, button in self.choices.items():
            button.style = "selected" if name == self.quality else "soft"
            button.enable(enabled)
        self.cap.configure(state="normal" if enabled else "disabled")
        self.itemconfigure("cap", fill=WHITE if enabled else DIM)
        notes = {"节省空间": "JPEG 60  ·  长边最多 1280 像素", "均衡": "JPEG 80  ·  长边最多 1920 像素",
                 "高清": "JPEG 93  ·  保留原始尺寸", "原图": "PNG 无损  ·  保留原始尺寸"}
        self.itemconfigure("quality", text=notes[self.quality] if enabled else "仅记录数值和到访信息，不保存游戏画面。")
        self.changed()

    def save(self):
        try:
            seconds = parse_interval(self.step.get())
            dest = Path(self.folder.get().strip()).expanduser()
            if not dest.is_absolute():
                raise ValueError("请选择完整的存储路径。")
            limit = self.limit.get().strip() or "0"
            if not limit.isdecimal():
                if self.photos.get():
                    raise ValueError("截图上限应为非负整数。")
                limit = str(self.app.settings.limit_mb)
                self.limit.set(limit if limit != "0" else "")
            settings = Settings(dest, self.photos.get(), self.quality, int(limit), seconds)
            dest.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=dest):
                pass
            settings.save()
        except (ValueError, OSError, RuntimeError) as exc:
            self.feedback(exc, AMBER)
            return
        self.app.settings = settings
        self.app.render()
        self.feedback("已保存，下次开始监控时生效", MINT)


class DiagnosticsPage(Page):
    def __init__(self, prefs):
        super().__init__(prefs)
        self.last = None

    def sync(self):
        current = self.app.last
        if self.last is current:
            return
        self.last = current
        self.clear()
        self.header("识别详情", "查看最近一次采样的识别区域。此预览仅在本机显示。")
        self.box(32, 119, 246, 131, NAV, 12)
        r = current.reading
        if r and r.patch is not None:
            patch = Image.fromarray(r.patch[:, :, ::-1]).resize((self.px(230), self.px(101)))
            self.preview = ImageTk.PhotoImage(patch)
            self.create_image(self.px(155), self.px(184), image=self.preview)
        else:
            self.symbol(155, 167, "focus", DIM, 30)
            self.label(155, 206, "暂无识别画面", 13, MUTED, "center")
        for idx,(key, val) in enumerate((
                ("识别标签", r.anchor.label if r and r.anchor else "—"),
                ("界面缩放", f"{r.anchor.scale:.2f} ×" if r and r.anchor else "—"),
                ("数字读数", f"{r.digits}%" if r and r.digits is not None else "—"),
                ("圆环读数", f"{r.ring:.1f}%" if r and r.ring is not None else "—"))):
            self.label(306, 131+idx*35, key, 13, MUTED)
            self.label(524, 131+idx*35, val, 14, WHITE, "e")
        self.label(32, 291, "最近 30 次采样", 14, bold=True)
        self.label(524, 291, current.status, 13, MINT if r and r.value is not None else MUTED, "e")
        self.box(32, 315, 492, 106, PANEL)
        trace(self, self.app.recording.points, self.app.recording.interval, 49, 329, 457, 79)
        self.footer("完整曲线和到访记录可在网页查看", "详细监控", self.app.open_board, "external", "board")
        if current.detail:
            self.feedback(current.detail, AMBER)


class LocalPage(Page):
    def __init__(self, prefs):
        super().__init__(prefs)
        self.running = None
        self.photos = tk.BooleanVar(self, self.web.local_feed.share_photos)

    def destroy(self):
        self.switch = None
        super().destroy()

    def sync(self):
        if self.running == bool(self.web.local_server):
            return
        self.running = bool(self.web.local_server)
        self.clear()
        self.header("本机看板", "在默认浏览器中查看完整监控和历史回放。只有这台电脑能访问。")
        self.label(32, 128, "看板服务", 14, bold=True)
        self.label(524, 128, "运行中" if self.running else "未启动",
                   13, MINT if self.running else MUTED, "e")
        if self.running:
            self.address = tk.StringVar(self, self.web.local_url)
            self.field(self.address, 32, 153, 363, readonly=True)
            Button(self, 403, 152, 123, 40, "复制链接",
                   lambda: self.copy(self.web.local_url), "copy", "soft")
        else:
            self.label(32, 170, "首次打开时自动分配本机端口，退出程序后关闭。", 13, MUTED)
        self.line(32, 215, 524, 215)
        self.label(32, 248, "显示本机截图", 14, bold=True)
        self.label(32, 275, "只显示已保存的游戏截图。局域网和外网权限单独设置。", 13, MUTED)
        self.switch = Switch(self, 481, 233, self.photos, self.toggle)
        self.box(32, 316, 492, 99, PANEL, 12)
        self.symbol(60, 349, "history", MINT, 20)
        self.label(83, 349, "查看历史回放", 14, bold=True)
        self.label(52, 383, "主窗口点击「历史记录」，选择一条记录即可在浏览器中查看。", 13, MUTED)
        self.footer("本机设置仅在本次运行中生效" if not self.running else "",
                    "详细监控", self.app.open_board, "external", "board")
        if self.running:
            Button(self, 30, 463, 118, 42, "停止服务", self.stop, "stop", "stop")

    def toggle(self):
        self.web.set_local_photos(self.photos.get())
        self.app.render()

    def stop(self):
        self.web.stop_local()
        self.app.render()
        self.sync()


class LanPage(Page):
    def __init__(self, prefs):
        super().__init__(prefs)
        cfg = self.web.config
        self.enabled = tk.BooleanVar(self, cfg.enabled)
        self.host = tk.StringVar(self, cfg.host)
        self.port = tk.StringVar(self, str(cfg.port))
        self.photos = tk.BooleanVar(self, cfg.share_photos)
        self.address = tk.StringVar(self)
        self.header("局域网共享", "同一网络中的设备可用浏览器查看，无需验证。请仅在可信网络开启。")
        self.label(32, 125, "启用局域网访问", 14, bold=True)
        self.switch = Switch(self, 481, 110, self.enabled, self.changed)
        self.label(32, 166, "监听地址", 13, MUTED)
        self.label(368, 166, "端口", 13, MUTED)
        self.field(self.host, 32, 183, 320)
        self.field(self.port, 368, 183, 156)
        self.label(32, 253, "允许查看游戏截图", 14)
        self.share = Switch(self, 481, 238, self.photos, self.changed)
        self.line(32, 283, 524, 283)
        self.footer("启用仅本次有效，重启后自动关闭", "应用设置", self.apply)
        self.links = Surface(self, self.scale)
        self.links.place(x=self.px(32), y=self.px(290), width=self.px(492), height=self.px(150))
        self.watch(self.host, self.port)
        self.show_links()
        if self.web.error:
            self.feedback(self.web.error, AMBER)

    def destroy(self):
        self.links = self.switch = self.share = None
        super().destroy()

    def changed(self, *_):
        self.feedback("更改尚未应用" if not self.photos.get() else "应用后，访客可看到截图中的昵称和聊天", AMBER)

    def show_links(self):
        area = self.links
        for child in area.winfo_children():
            child.destroy()
        area.delete("all")
        if not self.web.server:
            area.symbol(19, 51, "lan", DIM, 24)
            area.label(43, 51, "应用设置后，在这里扫码或复制链接", 14, WHITE)
            area.label(5, 94, "0.0.0.0 监听所有 IPv4 网卡，127.0.0.1 仅允许本机访问。", 13, MUTED)
            return
        self.urls = self.web.config.urls()
        self.index = 1 if len(self.urls) > 1 else 0
        area.label(1, 24, "当前访问地址", 13, MUTED)
        area.field(self.address, 1, 43, 326, readonly=True)
        Button(area, 0, 94, 112, 38, "复制地址", lambda: self.copy(self.address.get()), "copy", "soft")
        Button(area, 119, 94, 99, 38, "打开", self.open_link, "external", "soft")
        if len(self.urls) > 1:
            Button(area, 226, 94, 102, 38, "切换网卡", self.next_link, "next", "flat")
        self.show_address()

    def next_link(self):
        self.index = (self.index + 1) % len(self.urls)
        self.show_address()

    def show_address(self):
        url = self.urls[self.index]
        self.address.set(url)
        area = self.links
        area.delete("qr")
        if url.startswith("http://127."):
            area.label(418, 74, "仅本机访问", 13, MUTED, "center", tags="qr")
        else:
            area.box(350, 7, 136, 136, "#ffffff", tags="qr")
            self.qr = ImageTk.PhotoImage(address_qr(url, self.px(132)))
            area.create_image(self.px(418), self.px(75), image=self.qr, tags="qr")

    def open_link(self):
        if not webbrowser.open(self.address.get()):
            self.feedback("无法打开浏览器，请复制地址", AMBER)

    def apply(self):
        try:
            port = self.port.get().strip()
            if not port.isdecimal():
                raise ValueError("端口应为 1 到 65535 之间的整数")
            self.web.apply(WebConfig(self.enabled.get(), self.host.get().strip(), int(port), self.photos.get()))
        except (OSError, ValueError) as exc:
            self.feedback(exc, AMBER)
        else:
            self.feedback("局域网共享已开启，重启后自动关闭" if self.web.server else "局域网共享已关闭", MINT)
        self.app.render()
        self.show_links()


class TunnelPanel(Page):
    def __init__(self, dialog):
        super().__init__(dialog)
        previous = self.web.tunnel.options if self.web.tunnel else None
        self.email = tk.StringVar(self, previous.email if previous else "")
        self.hours, self.minutes = tk.StringVar(self), tk.StringVar(self)
        self.photos = tk.BooleanVar(self, False)
        self.set_minutes(previous.minutes if previous else 720)
        self.last = None
        self.sync()

    def set_minutes(self, minutes):
        self.hours.set(str(minutes // 60))
        self.minutes.set(f"{minutes % 60:02d}")

    def publish_footer(self, hint, action, command, mark, style="primary"):
        self.symbol(32, 316, "lan", AMBER, 17)
        self.label(47, 316, "各地网络环境不同，连接可能不稳定。", 13, AMBER, tags="network_hint")
        self.footer(hint, action, command, mark, style, left=24, right=468, y=337)

    def form(self, phase, message):
        self.box(24, 16, 42, 42, TINT, 13)
        self.symbol(45, 37, "phone", MINT, 24)
        self.label(80, 25, "手机访问", 19, bold=True)
        self.label(80, 51, "通过 Cloudflare Quick Tunnel 发布临时只读链接", 13, MUTED)
        self.line(24, 73, 468, 73)
        self.label(24, 95, "验证邮箱", 14, bold=True)
        self.label(468, 95, "手机扫码后，用此邮箱接收一次性验证码", 12, MUTED, "e")
        self.field(self.email, 24, 112, 444)
        self.label(24, 174, "有效时长", 14, bold=True)
        self.label(468, 174, "1 分钟至 24 小时", 12, MUTED, "e")
        self.field(self.hours, 24, 191, 48, True)
        self.label(80, 210, "小时", 13, MUTED)
        self.field(self.minutes, 116, 191, 48, True)
        self.label(172, 210, "分钟", 13, MUTED)
        for i, h in enumerate((1, 6, 12, 24)):
            Button(self, 215+i*64, 190, 62, 40, f"{h} 小时", lambda h=h: self.set_minutes(h*60), style="soft")
        self.label(24, 256, "本次允许手机查看游戏截图", 14, bold=True)
        Switch(self, 425, 241, self.photos, self.warning)
        self.label(24, 282, "", 13, MUTED, tags="privacy")
        self.warning()
        self.publish_footer("从点击发布时计时，到期或退出程序自动关闭", "发布监控", self.start, "publish")
        if message:
            self.feedback(message, AMBER)
        elif phase in ("expired", "stopped"):
            self.feedback("已到期，手机访问已自动关闭" if phase == "expired" else "已停止发布", MINT)

    def warning(self):
        share = self.photos.get()
        self.itemconfigure("privacy", text="验证通过的访客也能看到历史截图中的昵称和聊天。" if share else
                           "手机会同步显示当前监控或历史回放，流量经 Cloudflare 转发。", fill=AMBER if share else MUTED)

    def start(self):
        try:
            hours, minutes = self.hours.get().strip(), self.minutes.get().strip()
            if not (hours.isdecimal() and minutes.isdecimal() and len(hours) <= 2
                    and len(minutes) <= 2 and int(minutes) < 60):
                raise ValueError("请填写整数小时和分钟，分钟应在 0 到 59 之间。")
            options = TunnelOptions(self.email.get(), 60*int(hours)+int(minutes), self.photos.get())
            self.web.start_tunnel(options)
        except (OSError, RuntimeError, ValueError) as exc:
            self.feedback(exc, AMBER)
            return
        self.photos.set(False)
        self.app.render()
        self.sync()

    def stop(self):
        self.web.stop_tunnel()
        self.app.render()
        self.sync()

    def session(self, status):
        options = self.web.tunnel.options
        connected = status.phase == "connected"
        title = {"connected": "已发布，手机扫码访问", "starting": "正在发布监控", "reconnecting": "正在重新连接"}
        self.label(24, 27, title[status.phase], 19, bold=True)
        self.label(24, 54, "关闭此窗口后，Cloudflare 临时链接将继续有效。" if connected else
                   "正在连接 Cloudflare，关闭此窗口后仍会在后台继续。", 13, MUTED)
        self.label(367, 28, "剩余", 12, MUTED, "e")
        self.label(468, 26, "", 21, MINT if connected else AMBER, "e", NUM, tags="remaining")
        self.line(24, 74, 468, 74)
        if connected:
            self.qr_code(status.url, 106, 168, 164)
        else:
            self.box(24, 105, 164, 164, PANEL, 13)
            self.symbol(106, 169, "globe", MINT, 34)
            self.label(106, 213, "等待连接确认…", 13, MUTED, "center")
        y = 102 if connected else 121
        self.symbol(218, y, "phone", MINT, 18)
        self.label(236, y, "手机扫码打开链接" if connected else "等待安全连接", 14, bold=True)
        self.label(209, y+26, "使用移动网络或 Wi-Fi 均可。" if connected else "确认邮箱保护后显示二维码。", 13, MUTED)
        self.symbol(218, y+61, "shield", MINT, 18)
        self.label(236, y+61, "输入邮箱和验证码", 14, bold=True)
        email = options.email
        if len(email) > 28:
            email = email[:13] + "…" + email[-14:]
        self.label(209, y+87, email, 13, MUTED)
        self.line(209, y+109, 468, y+109)
        self.label(209, y+132, "游戏截图", 13, MUTED)
        self.label(468, y+132, "已允许" if options.share_photos else "未共享", 13,
                   AMBER if options.share_photos else WHITE, "e")
        if connected:
            self.address = tk.StringVar(self, status.url)
            self.field(self.address, 24, 262, 335, readonly=True).configure(font=("Segoe UI", -self.px(13)))
            Button(self, 366, 261, 103, 40, "复制链接", self.copy_link, "copy", "soft")
        self.publish_footer("到期或退出程序自动关闭，不随重启恢复",
                            "停止发布" if connected else "取消发布", self.stop, "stop", "stop")

    def copy_link(self):
        if self.web.tunnel.ready and self.last is self.web.tunnel.status:
            self.copy(self.last.url)

    def sync(self):
        tunnel = self.web.tunnel
        status = tunnel.status if tunnel else None
        if status is not self.last or not self.find_all():
            self.last = status
            self.clear()
            if tunnel and tunnel.active:
                self.session(status)
            else:
                self.form(self.web.tunnel_phase, status.message if status else "")
        if tunnel and tunnel.active:
            self.itemconfigure("remaining", text=duration(tunnel.remaining))
