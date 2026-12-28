"""Shared, DPI-aware Windows controls for the monitor and its preferences."""
import ctypes as ct
from functools import lru_cache
from math import cos, tau
from time import monotonic
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

BG = "#111821"
PANEL = "#18222e"
NAV = "#0d131c"
EDGE = "#25313e"
FIELD = "#0e151f"
MUTED = "#a4b3c6"
DIM = "#8799ae"
WHITE = "#f0f5fa"
MINT = "#5ce6bf"
AMBER = "#ffc07c"
BLUE = "#8bb6ff"
TINT = "#173631"
FONT = "Microsoft YaHei UI"
NUM = "Segoe UI Semibold"


def dark_title(root):
    root.update_idletasks()
    hwnd = ct.c_void_p(int(root.frame(), 16))
    # Windows 11 supports explicit caption colors. Earlier versions ignore them.
    for attr, value in ((20, 1), (35, 0x211811), (36, 0xfaf5f0)):
        ct.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ct.byref(ct.c_int(value)), 4)


def icon_image(name, color, size):
    pic = Image.new("RGBA", (96, 96))
    d = ImageDraw.Draw(pic)

    def line(*points, width=7):
        d.line([round(p*4) for p in points], fill=color, width=width, joint="curve")

    def rect(x1, y1, x2, y2, radius=2):
        d.rounded_rectangle((x1*4, y1*4, x2*4, y2*4), radius*4, outline=color, width=7)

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
        d.arc((10,10,86,86), 205 if name == "history" else 0,
              520 if name == "history" else 360, fill=color, width=7)
        if name == "history":
            line(2, 4, 2, 10, 8, 10)
        line(12, 6, 12, 12, 16, 14)
    elif name == "watch":
        line(9, 2, 15, 2)
        line(12, 2, 12, 6)
        line(18, 8, 21, 5)
        d.ellipse((14,20,82,88), outline=color, width=7)
        line(12, 14, 15, 10)
    elif name == "window":
        rect(2, 4, 22, 20, 3)
        line(3, 9, 21, 9)
    elif name == "refresh":
        d.arc((11,11,85,85), 213, 508, fill=color, width=7)
        line(3, 3, 3, 10, 10, 10)
        line(21, 21, 21, 14, 14, 14)
    elif name == "check":
        line(4, 12, 10, 18, 21, 6, width=10)
    elif name == "search":
        d.ellipse((10,10,68,68), outline=color, width=7)
        line(15, 15, 22, 22)
    elif name == "minimum":
        line(12, 2, 12, 16)
        line(5, 10, 12, 17, 19, 10)
        line(4, 21, 20, 21)
    elif name == "average":
        line(5, 4, 19, 4)
        line(6, 9, 18, 21)
        line(18, 9, 6, 21)
    elif name == "folder":
        line(2, 19, 2, 5, 9, 5, 11, 8, 22, 8, 22, 19, 2, 19)
        line(2, 11, 22, 11)
    elif name == "trash":
        line(3, 6, 21, 6)
        line(9, 6, 9, 3, 15, 3, 15, 6)
        line(5, 6, 6, 21, 18, 21, 19, 6)
        line(10, 10, 10, 17)
        line(14, 10, 14, 17)
    elif name == "visit":
        line(12, 2, 22, 12, 12, 22, 2, 12, 12, 2)
        d.ellipse((36,36,60,60), fill=color)
    elif name == "settings":
        for y, x in ((5, 9), (12, 16), (19, 7)):
            line(2, y, x-2, y)
            line(x+2, y, 22, y)
            d.ellipse((x*4-11,y*4-11,x*4+11,y*4+11), outline=color, width=6)
    elif name == "pulse":
        line(1, 12, 6, 12, 10, 3, 14, 21, 18, 12, 23, 12)
    elif name == "focus":
        for x, y in ((3, 3), (21, 3), (3, 21), (21, 21)):
            line(x, y+(4 if y == 3 else -4), x, y, x+(4 if x == 3 else -4), y)
        d.ellipse((32,32,64,64), outline=color, width=7)
    elif name == "external":
        line(11, 4, 4, 4, 4, 20, 20, 20, 20, 13)
        line(14, 3, 21, 3, 21, 10)
        line(20, 4, 11, 13)
    elif name == "display":
        rect(2, 3, 22, 17, 3)
        line(12, 17, 12, 21)
        line(7, 21, 17, 21)
    elif name == "phone":
        rect(5, 1, 19, 23, 3)
        line(10, 19, 14, 19, width=6)
    elif name == "publish":
        line(6, 9, 12, 3, 18, 9)
        line(12, 3, 12, 16)
        line(3, 14, 3, 21, 21, 21, 21, 14)
    elif name == "lan":
        for r in (4, 9, 14):
            d.arc((48-4*r,76-4*r,48+4*r,76+4*r), 223, 317, fill=color, width=7)
        d.ellipse((42,72,54,84),fill=color)
    elif name == "globe":
        d.ellipse((9,9,87,87), outline=color, width=7)
        d.ellipse((30,9,66,87), outline=color, width=6)
        line(3, 12, 21, 12, width=6)
    elif name == "copy":
        rect(8, 8, 21, 21)
        line(5, 16, 3, 16, 3, 3, 16, 3, 16, 5)
    elif name == "shield":
        line(12, 2, 21, 6, 20, 15, 17, 19, 12, 22, 7, 19, 4, 15, 3, 6, 12, 2)
        line(8, 12, 11, 15, 16, 9)
    elif name == "next":
        line(9, 5, 16, 12, 9, 19)
    elif name == "down":
        line(5, 9, 12, 16, 19, 9)
    elif name == "up":
        line(5, 15, 12, 8, 19, 15)
    return pic.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=120)
def icon(name, color, size):
    return ImageTk.PhotoImage(icon_image(name, color, size))


@lru_cache(maxsize=96)
def plate(width, height, radius, fill, outline, thumb=None, side=None):
    """Cache antialiased button faces at the current monitor scale."""
    image = Image.new("RGBA", (4*width, 4*height))
    draw = ImageDraw.Draw(image)
    left, right = side != "right", side != "left"
    draw.rounded_rectangle((0, 0, 4*width-1, 4*height-1), radius*4,
                           fill=fill, outline=outline or None, width=4, corners=(left, right, right, left))
    if thumb:
        on, pressed = thumb
        x = 4*width-2*height if on else 2*height
        y = 2*height
        r = round(height*(1.28 if pressed else 1.48))
        draw.ellipse((x-r, y-r, x+r, y+r), fill=BG if on else WHITE)
    return ImageTk.PhotoImage(image.resize((width, height), Image.Resampling.LANCZOS))


def animations_enabled():
    enabled = ct.c_int(1)
    ct.windll.user32.SystemParametersInfoW(0x1042, 0, ct.byref(enabled), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(enabled.value)


@lru_cache(maxsize=64)
def halo(width, height, pad, color, level):
    """A soft outer glow and crisp rim. Cache just one cycle per status color."""
    mask = Image.new("L", (4*width, 4*height))
    draw = ImageDraw.Draw(mask)
    for inset in range(4*pad):
        falloff = (inset/(4*pad))**2
        opacity = round((15+3*level)*falloff)
        if inset >= 3*pad:
            opacity = 68+6*level
        draw.rounded_rectangle((inset, inset, mask.width-1-inset, mask.height-1-inset),
                               10*pad-inset, fill=opacity)
    glow = Image.new("RGBA", (width, height), color)
    glow.putalpha(mask.resize(glow.size, Image.Resampling.LANCZOS))
    return ImageTk.PhotoImage(glow)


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

    def symbol(self, x, y, name, color, size=16, **kwargs):
        return self.create_image(self.px(x), self.px(y), image=icon(name, color, self.px(size)), **kwargs)

    def line(self, x, y, right, bottom, color=EDGE):
        self.create_line(self.px(x), self.px(y), self.px(right), self.px(bottom), fill=color)

    def dot(self, x, y, color, radius=4):
        self.create_oval(self.px(x-radius), self.px(y-radius), self.px(x+radius),
                         self.px(y+radius), fill=color, outline="")

    def box(self, x, y, w, h, color, radius=10, **kwargs):
        r = min(radius, w/2, h/2)
        coords = [x+r,y, x+w-r,y, x+w,y, x+w,y+r, x+w,y+h-r, x+w,y+h,
                  x+w-r,y+h, x+r,y+h, x,y+h, x,y+h-r, x,y+r, x,y]
        return self.create_polygon(*map(self.px, coords), fill=color, smooth=True,
                                   splinesteps=24, **kwargs)

    def field(self, variable, x, y, width, center=False, readonly=False):
        px = self.px
        border = self.box(x, y, width, 38, FIELD, 8, outline=EDGE)
        entry = tk.Entry(self, textvariable=variable, font=(FONT, -px(14)), relief="flat",
                         bg=FIELD, fg=WHITE, readonlybackground=FIELD, disabledbackground=FIELD,
                         disabledforeground=DIM, highlightthickness=0, insertbackground=MINT,
                         selectbackground=TINT, selectforeground=MINT, bd=0,
                         justify="center" if center else "left", state="readonly" if readonly else "normal")
        entry.place(x=px(x+10), y=px(y+6), width=px(width-20), height=px(26))
        entry.bind("<FocusIn>", lambda _: self.itemconfigure(border, outline=MINT))
        entry.bind("<FocusOut>", lambda _: self.itemconfigure(border, outline=EDGE))
        click = self.tag_bind(border, "<Button-1>", lambda _: entry.focus_set())
        entry.bind("<Destroy>", lambda _: self.tag_unbind(border, "<Button-1>", click))
        return entry


class Button(Surface):
    def __init__(self, parent, x, y, width, height, label, command, symbol="", style="flat", size=13, side=None):
        super().__init__(parent, parent.scale, parent["bg"], cursor="hand2", takefocus=True)
        self.pulse_color = {"published": MINT, "pending": AMBER}.get(style)
        self.pulse_job = None
        self.padding = 4 if self.pulse_color else 0
        if self.pulse_color:
            x, y = x-self.padding, y-self.padding
            width, height = width+2*self.padding, height+2*self.padding
            self.animate = animations_enabled()
            self.bind("<Map>", self.breathe)
            self.bind("<Unmap>", self.stop_pulse)
        # Round the shared edge only once at fractional display scales.
        self.pixel_width = self.px(x+width)-self.px(x) if side else self.px(width)
        self.place(x=self.px(x), y=self.px(y), width=self.pixel_width, height=self.px(height))
        self.hover = self.down = self.disabled = False
        self.indicator = None
        self.w, self.h, self.size = width, height, size
        self.caption, self.command, self.mark, self.style = label, command, symbol, style
        self.side = side
        self.bind("<Enter>", lambda _: self.state(True, False))
        self.bind("<Leave>", lambda _: self.state(False, False))
        self.bind("<ButtonPress-1>", lambda _: self.state(True, True))
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Return>", lambda _: self.invoke())
        self.bind("<space>", lambda _: self.invoke())
        for key in ("<FocusIn>", "<FocusOut>"):
            self.bind(key, lambda _: self.paint())
        self.paint()

    def destroy(self):
        # Bound commands (including Switch.toggle) can keep a closed dialog alive.
        self.stop_pulse()
        self.command = None
        super().destroy()

    def stop_pulse(self, event=None):
        if self.pulse_job is not None:
            self.after_cancel(self.pulse_job)
            self.pulse_job = None

    def breathe(self, event=None):
        # Only change the glow layer. Keep text, icon, focus and hit area steady.
        level = round(15*(1-cos(tau*monotonic()/2.6))) if self.animate else 22
        self.glow = halo(self.pixel_width, self.px(self.h), self.px(self.padding+1), self.pulse_color, level)
        self.itemconfigure("halo", image=self.glow)
        if self.animate:
            self.pulse_job = self.after(40, self.breathe)

    def enable(self, enabled):
        self.disabled = not enabled
        self.configure(cursor="hand2" if enabled else "", takefocus=enabled)
        self.paint()

    def invoke(self):
        if not self.disabled:
            self.command()

    def state(self, hover, down):
        self.hover, self.down = hover, down
        self.paint()

    def release(self, event):
        click = self.down and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.state(click, False)
        if click:
            self.invoke()

    def paint(self):
        self.delete("all")
        fill, fg = {
            "primary": (MINT, "#062c27"), "soft": (EDGE, WHITE),
            "published": (TINT, MINT), "pending": ("#382e23", AMBER),
            "board": ("#80baff", "#0b2544"), "end": (EDGE, "#ffabb5"),
            "resume": (EDGE, MINT),
            "trash": (self["bg"], DIM),
            "flat": (self["bg"], MUTED), "selected": (TINT, MINT),
            "stop": ("#37252d", "#ffabb5"), "nav": (NAV, MUTED),
            "here": (TINT, MINT), "link": (self["bg"], MINT),
            "warn": (self["bg"], AMBER),
        }[self.style]
        if self.disabled:
            fill, fg = PANEL, DIM
        elif self.hover:
            fill = {"primary": "#80f1d2", "board": "#a1ceff", "stop": "#52313c",
                    "published": "#20493f", "pending": "#493928",
                    "end": "#482f39", "selected": "#20493f",
                    "here": "#20493f"}.get(self.style, "#293847")
            if fg == MUTED:
                fg = WHITE
            if self.style == "trash":
                fill, fg = "#382e35", "#ffabb5"
        edge = MINT if self.focus_get() is self else ""
        if self.pulse_color:
            self.create_image(0, 0, image=getattr(self, "glow", ""), anchor="nw", tags="halo")
        inset = 2 if self.down and not self.disabled else 1
        border = self.padding+inset
        left = 0 if self.side == "right" else border
        right = 0 if self.side == "left" else border
        self.face = plate(self.pixel_width-self.px(left)-self.px(right), self.px(self.h-2*border),
                          self.px(8), fill, edge, side=self.side)
        self.create_image(self.px(left), self.px(border), image=self.face, anchor="nw")
        if self.side == "right":
            self.line(0, 12, 0, self.h-12, "#465568")
        mid = self.h/2 + inset-1
        if self.style in ("nav", "here"):
            self.symbol(21, mid, self.mark, fg, 18)
            self.label(41, mid, self.caption, self.size, fg, bold=self.style=="here")
            if self.indicator:
                self.dot(self.w-16, mid, self.indicator, 3)
        elif self.mark and not self.caption:
            self.symbol(self.w/2, mid, self.mark, fg, self.size+3)
        else:
            tx = self.w/2 + (12 if self.mark else 0)
            tid = self.label(tx, mid, self.caption, self.size, fg, "center",
                             bold=self.style in ("primary", "board"))
            if self.mark:
                self.symbol(self.bbox(tid)[0]/self.scale - 14, mid, self.mark, fg, self.size+3)


class Switch(Button):
    def __init__(self, parent, x, y, value, change=None):
        self.value, self.change = value, change
        super().__init__(parent, x, y, 46, 30, "", self.toggle)

    def toggle(self):
        self.value.set(not self.value.get())
        self.paint()
        if self.change:
            self.change()

    def paint(self):
        self.delete("all")
        on = self.value.get()
        track = ("#84f2d5" if self.hover else MINT) if on else ("#485b6e" if self.hover else "#354456")
        self.face = plate(self.px(40), self.px(22), self.px(11), track,
                          WHITE if self.focus_get() is self else "", (on, self.down))
        self.create_image(self.px(23), self.px(15), image=self.face)
