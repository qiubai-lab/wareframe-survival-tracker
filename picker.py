"""In-place startup view. Only enumerate window metadata before confirmation."""
import tkinter as tk
from tkinter import font

from ui import (AMBER, BG, DIM, EDGE, FIELD, FONT, MINT, MUTED, NUM, PANEL, TINT,
                WHITE, Button, Surface)
from windows import Window, resolve_window, selectable_windows


VIEW_ONLY = Window(0, "仅查看记录与设置", 0, 0, False)


class WindowPicker:
    ROWS = 5
    STEP = 38

    def __init__(self, root, scale, finish, current=None, *, startup=False):
        self.finish = finish
        self.selected = current
        self.opened = False
        self.drag = None
        c = self.c = Surface(root, scale)
        c.pack(fill="both", expand=True)
        c.box(22, 19, 45, 45, TINT, 14)
        c.symbol(44, 41, "focus", MINT, 25)
        c.label(82, 29, "选择抓取窗口", 20, bold=True)
        c.label(82, 56, "确认后进入面板，点击「开始监控」才会采集。" if startup else
                "确认后返回面板，监控不会自动开始。", 13, MUTED)
        Button(c, 445, 22, 94, 38, "刷新", self.refresh, "refresh", "soft")
        self.combo = Surface(c, scale, cursor="hand2", takefocus=True)
        self.combo.place(x=c.px(20), y=c.px(83), width=c.px(520), height=c.px(52))
        self.combo.bind("<Button-1>", lambda _: self.toggle())
        self.combo.bind("<Return>", lambda _: self.toggle())
        self.combo.bind("<space>", lambda _: self.toggle())
        self.combo.bind("<Down>", lambda _: self.toggle())
        self.combo.bind("<Up>", lambda _: self.toggle())
        self.combo.bind("<FocusIn>", lambda _: self.paint_combo())
        self.combo.bind("<FocusOut>", lambda _: self.paint_combo())

        c.box(21, 151, 518, 75, PANEL, 12)
        for x in (187, 379):
            c.line(x, 166, x, 211)
        for x, label in ((104, "抓取方式"), (283, "窗口尺寸"), (459, "进程 ID")):
            c.label(x, 172, label, 13, MUTED, "center")
        c.label(104, 199, "WGC", 17, WHITE, "center", NUM)
        c.label(283, 199, "", 17, WHITE, "center", NUM, tags="size")
        c.label(459, 199, "", 17, WHITE, "center", NUM, tags="pid")
        c.symbol(31, 251, "shield", DIM, 17)
        c.label(48, 251, "", 13, MUTED, tags="hint")
        c.line(21, 277, 539, 277)
        if startup:
            Button(c, 12, 292, 154, 42, "仅查看记录与设置", lambda: self.choose(VIEW_ONLY), "history")
        Button(c, 307, 292, 84, 42, "退出" if startup else "返回", self.cancel, style="soft")
        self.accept = Button(c, 400, 292, 140, 42, "确认进入" if startup else "确认选择",
                             self.confirm, "check", "primary", 14)
        self.title_font = font.Font(root, family=FONT, size=-c.px(14), weight="bold")

        # Keep the list inside the Tk root, including the editable search field.
        self.query = tk.StringVar(root)
        self.search = tk.Entry(self.combo, textvariable=self.query, bg=FIELD, fg=WHITE,
                               insertbackground=MINT, selectbackground=TINT, relief="flat",
                               bd=0, highlightthickness=0, font=(FONT, -c.px(14)))
        self.trace = self.query.trace_add("write", self.filter)
        self.rows = Surface(c, scale, cursor="hand2")
        self.rows.bind("<Button-1>", self.pick_row)
        self.rows.bind("<B1-Motion>", self.drag_scroll)
        self.rows.bind("<ButtonRelease-1>", self.release)
        self.rows.bind("<Motion>", self.hover)
        for widget in (self.search, self.rows, self.combo):
            widget.bind("<MouseWheel>", self.wheel)
        self.search.bind("<Return>", self.pick_focused)
        self.search.bind("<Down>", lambda _: self.move(1))
        self.search.bind("<Up>", lambda _: self.move(-1))
        self.search.bind("<Next>", lambda _: self.move(self.ROWS))
        self.search.bind("<Prior>", lambda _: self.move(-self.ROWS))
        self.search.bind("<Tab>", lambda _: self.hide())
        c.bind("<Button-1>", lambda _: self.hide())
        self.escape = root.bind("<Escape>", lambda _: self.hide() if self.opened else self.cancel())
        self.refresh_key = root.bind("<F5>", lambda _: self.refresh())
        c.bind("<Destroy>", self.cleanup)
        self.refresh()
        self.combo.focus_set()

    def cleanup(self, _):
        self.query.trace_remove("write", self.trace)
        self.c.master.unbind("<Escape>", self.escape)
        self.c.master.unbind("<F5>", self.refresh_key)

    def refresh(self):
        self.hide()
        self.windows = selectable_windows()
        old = self.selected
        if old and old is not VIEW_ONLY:
            self.selected = next((w for w in self.windows if w.identity == old.identity), None)
        elif not old:
            self.selected = next((w for w in self.windows if w.rank), None)
        self.paint_selection()
        if old and not self.selected:
            self.notice("原窗口已关闭，请重新选择。", AMBER)

    def notice(self, text, color=MUTED):
        self.c.itemconfigure("hint", text=text, fill=color)

    def shorten(self, text, width):
        text = " ".join(text.split())
        if self.title_font.measure(text) <= self.c.px(width):
            return text
        low, high = 0, len(text)
        while low+1 < high:
            mid = (low+high)//2
            if self.title_font.measure(text[:mid]+"…") <= self.c.px(width):
                low = mid
            else:
                high = mid
        return text[:low]+"…"

    def paint_combo(self):
        box, item = self.combo, self.selected
        box.delete("all")
        focus = self.opened or box.focus_get() is box
        box.box(1, 1, 518, 50, FIELD, 11, outline=MINT if focus else EDGE)
        box.symbol(493, 26, "up" if self.opened else "down", MINT if focus else MUTED, 18)
        if self.opened:
            box.symbol(25, 26, "search", MINT, 18)
            box.label(458, 26, "搜索标题或进程 ID", 12, DIM, "e")
        elif item:
            box.symbol(26, 26, "history" if item is VIEW_ONLY else "window", MINT, 20)
            box.label(48, 26, self.shorten(item.title, 318 if item.rank else 405), 14, bold=True)
            if item.rank:
                box.box(396, 14, 66, 24, TINT, 7)
                box.label(429, 26, "已识别", 12, MINT, "center")
        else:
            box.symbol(26, 26, "window", MUTED, 20)
            box.label(48, 26, "点击选择窗口", 14, MUTED)

    def paint_selection(self):
        self.paint_combo()
        item = self.selected
        valid = item and item is not VIEW_ONLY
        size = ("已最小化" if item.minimized else f"{item.width} × {item.height}") if valid else "—"
        self.c.itemconfigure("size", text=size)
        self.c.itemconfigure("pid", text=str(item.pid) if valid else "—")
        self.accept.enable(item is not None)
        if not item:
            self.notice("未检测到星际战甲，可手动选择窗口或启动游戏后刷新。")
        elif item is VIEW_ONLY:
            self.notice("以待机状态进入，可随时选择抓取窗口。")
        elif item.minimized:
            self.notice("请先还原窗口，最小化时无法采集。", AMBER)
        elif not item.rank:
            self.notice("请核对窗口。开启截图保存后，此窗口的内容也会写入监控记录。")
        else:
            self.notice("仅抓取选中的窗口。窗口关闭后监控会自动暂停。")

    def toggle(self):
        if self.opened:
            self.hide()
            return
        self.opened = True
        self.paint_combo()
        px = self.c.px
        self.search.place(x=px(47), y=px(11), width=px(294), height=px(30))
        self.search.focus_set()
        self.query.set("")

    def hide(self):
        if self.opened:
            self.opened = False
            self.drag = None
            self.rows.place_forget()
            self.search.place_forget()
            self.combo.focus_set()
            self.paint_combo()

    def filter(self, *_):
        query = self.query.get().strip().casefold()
        self.items = [w for w in self.windows if query in w.title.casefold() or query in str(w.pid)]
        self.focused = self.items.index(self.selected) if self.selected in self.items else 0
        self.offset = min(self.focused, max(0, len(self.items)-self.ROWS))
        self.draw()

    def draw(self):
        rows = self.rows
        rows.delete("all")
        self.visible = self.items[self.offset:self.offset+self.ROWS]
        # Keep the previous selection's metadata and confirm button covered while filtering.
        height = self.ROWS*self.STEP
        rows.place(x=rows.px(20), y=rows.px(138), width=rows.px(520), height=rows.px(height+10))
        rows.box(1, 1, 518, height+8, PANEL, 10, outline=EDGE)
        if not self.visible:
            rows.label(260, 80, "没有匹配的窗口，请检查搜索内容或刷新。", 13, MUTED, "center")
        for i, item in enumerate(self.visible):
            y = 5+i*self.STEP
            active = self.offset+i == self.focused
            chosen = item == self.selected
            rows.box(6, y, 502, self.STEP, TINT if active else PANEL, 7)
            rows.symbol(26, y+19, "window", MINT if chosen or item.rank else DIM, 16)
            rows.label(45, y+19, self.shorten(item.title, 236), 13, MINT if chosen else WHITE)
            size = "已最小化" if item.minimized else f"{item.width} × {item.height}"
            rows.label(382, y+19, size, 12, AMBER if item.minimized else MUTED, "e")
            rows.label(462, y+19, f"ID {item.pid}", 12, MUTED, "e")
            if chosen:
                rows.symbol(485, y+19, "check", MINT, 16)
        if len(self.items)<self.ROWS:
            rows.line(16, height-29, 503, height-29)
            rows.label(19, height-11, f"{len(self.items)} 个窗口", 12, MUTED)
            rows.label(500, height-11, "↑ ↓ 切换    Enter 选中    Esc 收起", 12, MUTED, "e")
        elif len(self.items)>self.ROWS:
            self.thumb = max(24, height*self.ROWS/len(self.items))
            self.top = self.offset*(height-self.thumb)/(len(self.items)-self.ROWS)
            rows.box(510, 5, 4, height, EDGE, 2)
            rows.box(509, self.top+5, 6, self.thumb, DIM, 3)

    def scroll(self, offset):
        self.offset = min(max(0, offset), max(0, len(self.items)-self.ROWS))
        self.focused = min(max(self.focused, self.offset), self.offset+self.ROWS-1)
        self.draw()

    def wheel(self, event):
        if self.opened:
            self.scroll(self.offset+(-1 if event.delta>0 else 1))

    def move(self, delta):
        self.focused = max(0, min(self.focused+delta, len(self.items)-1))
        self.scroll(min(self.focused, max(self.offset, self.focused-self.ROWS+1)))
        return "break"

    def index(self, event):
        row = int((event.y/self.rows.scale-5)//self.STEP)
        if event.x < self.rows.px(504) and 0 <= row < len(self.visible):
            return self.offset+row

    def hover(self, event):
        index = self.index(event)
        if index is not None and index != self.focused:
            self.focused = index
            self.draw()

    def pick_row(self, event):
        index = self.index(event)
        if index is not None:
            self.choose(self.items[index])
        elif len(self.items)>self.ROWS and event.x >= self.rows.px(504):
            y = event.y/self.rows.scale-5
            self.drag = y-self.top if self.top <= y <= self.top+self.thumb else self.thumb/2
            self.drag_scroll(event)
        elif event.y > self.rows.px(5+len(self.visible)*self.STEP):
            self.hide()

    def drag_scroll(self, event):
        if self.drag is not None:
            y = event.y/self.rows.scale-5-self.drag
            self.scroll(round(y*(len(self.items)-self.ROWS)/(self.ROWS*self.STEP-self.thumb)))

    def release(self, _):
        self.drag = None

    def pick_focused(self, _):
        if self.items:
            self.choose(self.items[self.focused])
        return "break"

    def choose(self, item):
        self.selected = item
        self.hide()
        self.paint_selection()

    def cancel(self):
        self.c.destroy()
        self.finish(None)

    def confirm(self):
        if self.opened:
            self.hide()
            return
        if self.selected is None:
            return
        if self.selected is VIEW_ONLY:
            current = VIEW_ONLY
        else:
            current = resolve_window(self.selected)
            if not current or current.title != self.selected.title:
                self.refresh()
                self.notice("窗口已关闭或更名，请核对后重新确认。", AMBER)
                return
        self.c.destroy()
        return self.finish(current)
