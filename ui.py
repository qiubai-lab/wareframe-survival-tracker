"""Small, DPI-aware Tk drawing primitives shared by the dashboard and dialogs."""
import ctypes as ct
import tkinter as tk
from functools import lru_cache

from PIL import Image, ImageDraw, ImageTk

BG = "#0e1219"
PANEL = "#171d27"
EDGE = "#282f3b"
WHITE = "#f1f5fa"
MUTED = "#a1afc2"
MINT = "#57e2bf"
AMBER = "#ffb77a"
BLUE = "#93b6ff"
DIM = "#8291a6"
FONT = "Microsoft YaHei UI"
NUM = "Segoe UI Semibold"


def dark_title(root):
    root.update_idletasks()
    hwnd = ct.c_void_p(int(root.frame(), 16))
    ct.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ct.byref(ct.c_int(1)), 4)


def icon_image(name, color, size):
    pic = Image.new("RGBA", (96, 96))
    d = ImageDraw.Draw(pic)

    def line(*points, width=7):
        d.line([round(p*4) for p in points], fill=color, width=width, joint="curve")

    if name == "logo":
        d.rounded_rectangle((1, 1, 94, 94), 26, fill=MINT)
        color = BG
        line(3, 12, 7, 12, 10, 5, 14, 19, 17, 12, 21, 12, width=8)
    elif name == "play":
        d.polygon((24, 12, 83, 48, 24, 84), fill=color)
    elif name == "stop":
        d.rounded_rectangle((17, 17, 79, 79), 9, fill=color)
    elif name == "pause":
        for x in (20, 56):
            d.rounded_rectangle((x, 14, x+18, 82), 5, fill=color)
    elif name == "pin":
        line(10, 3, 21, 14)
        line(12, 5, 7, 10, 3, 10, 14, 21, 14, 17, 19, 12)
        line(9, 15, 3, 21)
    elif name in ("history", "time"):
        d.arc((10, 10, 86, 86), 205 if name == "history" else 0, 520 if name == "history" else 360,
              fill=color, width=7)
        if name == "history":
            line(2, 4, 2, 10, 8, 10)
        line(12, 6, 12, 12, 16, 14)
    elif name == "folder":
        line(2, 19, 2, 5, 9, 5, 11, 8, 22, 8, 22, 19, 2, 19)
        line(2, 11, 22, 11)
    elif name == "mean":
        for y in (9, 15):
            line(4, y, 20, y)
    elif name in ("up", "down"):
        line(4, 20, 20, 4)
        line(7, 4, 20, 4, 20, 17)
        if name == "down":
            pic = pic.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    elif name == "visit":
        line(12, 2, 22, 12, 12, 22, 2, 12, 12, 2)
        d.ellipse((36, 36, 60, 60), fill=color)
    elif name == "next":
        line(9, 5, 16, 12, 9, 19)
    elif name == "chart":
        line(2, 17, 8, 11, 12, 15, 22, 5)
    return pic.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=80)
def icon(name, color, size):
    return ImageTk.PhotoImage(icon_image(name, color, size))


class Surface(tk.Canvas):
    def __init__(self, parent, scale, bg=BG, **kwargs):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, **kwargs)
        self.scale = scale

    def px(self, v):
        return round(v*self.scale)

    def label(self, x, y, value, size=13, color=WHITE, anchor="w", family=FONT, bold=False, **kwargs):
        return self.create_text(self.px(x), self.px(y), text=value, anchor=anchor,
                                font=(family, -self.px(size), "bold" if bold else "normal"),
                                fill=color, **kwargs)

    def symbol(self, x, y, name, color, size=16):
        self.create_image(self.px(x), self.px(y), image=icon(name, color, self.px(size)))

    def line(self, x, y, right, bottom, color=EDGE, **kwargs):
        self.create_line(self.px(x), self.px(y), self.px(right), self.px(bottom), fill=color, **kwargs)

    def box(self, x, y, w, h, color, radius=12, **kwargs):
        r = min(radius, w/2, h/2)
        coords = [x+r,y, x+w-r,y, x+w,y, x+w,y+r, x+w,y+h-r, x+w,y+h,
                  x+w-r,y+h, x+r,y+h, x,y+h, x,y+h-r, x,y+r, x,y]
        self.create_polygon(*map(self.px, coords), fill=color, smooth=True, splinesteps=24, **kwargs)


class Button(Surface):
    def __init__(self, parent, x, y, width, height, label, command, symbol="", style="flat", bg=BG):
        super().__init__(parent, parent.scale, bg, cursor="hand2", takefocus=True)
        self.place(x=self.px(x), y=self.px(y), width=self.px(width), height=self.px(height))
        self.hover = self.down = False
        self.w, self.h = width, height
        self.caption, self.command, self.mark, self.style = label, command, symbol, style
        self.bind("<Enter>", lambda _: self.state(True, False))
        self.bind("<Leave>", lambda _: self.state(False, False))
        self.bind("<ButtonPress-1>", lambda _: self.state(True, True))
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Return>", lambda _: self.command())
        self.bind("<space>", lambda _: self.command())
        for key in ("<FocusIn>", "<FocusOut>"):
            self.bind(key, lambda _: self.paint())
        self.paint()

    def state(self, hover, down):
        self.hover, self.down = hover, down
        self.paint()

    def release(self, event):
        click = self.down and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.state(click, False)
        if click:
            self.command()

    def paint(self):
        self.delete("all")
        fill, fg = {
            "primary": (MINT, "#092d28"), "soft": (EDGE, WHITE),
            "flat": (self["bg"], MUTED), "selected": ("#233b3d", MINT),
            "stop": ("#35242b", "#ffabad")
        }[self.style]
        if self.hover:
            fill = {"primary": "#84f2d5", "stop": "#52313c"}.get(self.style, "#303d4d")
        edge = MINT if self.focus_get() is self else ""
        inset = 2 if self.down else 1
        self.box(inset, inset, self.w-2*inset, self.h-2*inset, fill, 9, outline=edge)
        mid = self.h/2 + int(self.down)
        tx = self.w/2 + (12 if self.mark else 0)
        tid = self.label(tx, mid, self.caption, 13, fg, "center", bold=self.style=="primary")
        if self.mark:
            self.symbol(self.bbox(tid)[0]/self.scale - 14, mid, self.mark, fg, 16)
