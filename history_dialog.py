"""Desktop history browser. All filesystem work stays off the Tk event loop."""
from dataclasses import replace
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import os
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser

from dialogs import Dialog
from history import remove_session, scan
from mission_time import clock_seconds
from recording import Recording, duration, storage_size
from ui import (AMBER, BG, BLUE, DIM, EDGE, MINT, MUTED, NUM, PANEL, TINT, WHITE,
                Button, Surface, Switch)


def run_job(kind, args, cancelled, results):
    """Keep Tk objects out of worker closures, including during shutdown."""
    try:
        if kind == "scan":
            value = scan(*args, cancelled=cancelled.is_set)
        elif kind == "delete":
            value = remove_session(*args)
        else:
            percent = -1

            def progress(done, total):
                nonlocal percent
                current = done*100//total
                if current != percent:
                    percent = current
                    results.put(("progress", current))

            value = Recording.load(*args, cancelled=cancelled.is_set, progress=progress)
    except Exception as exc:
        results.put(("error", str(exc)))
    else:
        results.put(("done", value))


def size_label(size):
    if not size:
        return "0 KB"
    return f"{max(1, round(size/1024)):,} KB" if size < 1024**2 else storage_size(size)


class HistoryDialog(Dialog):
    PAGE_SIZE = 6

    def __init__(self, app):
        super().__init__(app, "历史记录", 732, 512)
        self.entries = []
        self.page = self.skipped = 0
        self.job = self.poll_id = None
        self.directory = app.settings.directory
        self.mirror = tk.BooleanVar(self.win, False)
        self.win.bind("<MouseWheel>", lambda e: self.turn(-1 if e.delta > 0 else 1))
        self.win.bind("<Next>", lambda _: self.turn(1))
        self.win.bind("<Prior>", lambda _: self.turn(-1))
        self.win.bind("<F5>", lambda _: self.refresh())
        self.win.bind("<Escape>", lambda _: self.cancel() if self.job == "load" else self.close())
        self.c = c = Surface(self.win, app.c.scale)
        c.pack(fill="both", expand=True)
        c.box(22, 18, 44, 44, TINT, 13)
        c.symbol(44, 40, "history", MINT, 25)
        c.label(80, 28, "历史记录", 20, bold=True)
        c.label(80, 55, "", 12, MUTED, tags="summary")
        Button(c, 398, 20, 107, 38, "记录目录", self.folder, "folder")
        self.browse = Button(c, 512, 20, 106, 38, "打开文件", self.browse_file, "external", "soft")
        self.reload = Button(c, 626, 20, 85, 38, "刷新", self.refresh, "refresh", "soft")
        c.box(21, 80, 690, 34, PANEL, 8)
        c.label(37, 97, "开始时间", 12, MUTED)
        c.symbol(101, 97, "down", DIM, 13)
        for x, title in ((196, "挂机时长"), (296, "监控时长"), (387, "平均氧气"),
                         (465, "追随者"), (553, "截图 / 占用"), (666, "操作")):
            c.label(x, 97, title, 12, MUTED, "center")
        c.line(22, 444, 710, 444)
        self.footer = Surface(c, c.scale)
        self.footer.place(x=c.px(21), y=c.px(449), width=c.px(690), height=c.px(58))
        self.rows = []
        self.refresh()

    def close(self):
        if self.job == "delete":
            return
        if self.job:
            self.cancelled.set()
        if self.poll_id:
            self.win.after_cancel(self.poll_id)
        self.app.archive = None
        self.rows.clear()
        self.browse = self.reload = self.footer = None
        self.win.destroy()

    def cancel(self):
        if self.job == "load":
            self.cancelled.set()

    def folder(self):
        try:
            self.directory.mkdir(exist_ok=True, parents=True)
            os.startfile(self.directory)
        except OSError as exc:
            messagebox.showerror("无法打开记录目录", str(exc), parent=self.win)

    def browse_file(self):
        if self.job:
            return
        path = filedialog.askopenfilename(
            parent=self.win, title="打开监控记录", initialdir=self.directory,
            filetypes=[("监控记录", ("*.sqlite3", "*.csv")), ("SQLite 数据库", "*.sqlite3"),
                       ("旧版 CSV 记录", "*.csv")])
        if path:
            self.open_record(Path(path).resolve())

    def refresh(self):
        if not self.job:
            self.directory = self.app.settings.directory
            self.context = self.current_context()
            self.start_job("scan", self.directory, self.app.active_path)

    def current_context(self):
        return self.app.settings.directory, self.app.mode in ("active", "paused"), self.app.active_path

    def sync(self):
        if self.context != self.current_context() and not self.job:
            self.mirror.set(False)
            self.page = 0
            self.refresh()

    def open_record(self, path):
        if self.job:
            return
        if self.app.active_path and path == self.app.active_path.resolve():
            self.app.open_board()
            return
        self.sync_requested = self.mirror.get() and self.app.mode not in ("active", "paused")
        self.start_job("load", path)

    def delete(self, entry):
        if self.job:
            return
        when = entry.started.strftime("%Y-%m-%d %H:%M:%S")
        size = size_label(entry.size)
        detail = (f"将永久删除 {when} 的监控记录及相关截图（{entry.photos:,} 张，{size}）。"
                  f"\n\n{entry.path}\n\n此操作无法撤销。")
        if messagebox.askyesno("删除监控记录", detail, icon="warning", default="no", parent=self.win):
            self.start_job("delete", self.directory, entry, self.app.active_path)

    def start_job(self, kind, *args):
        self.job, self.args = kind, args
        self.cancelled, self.results = Event(), Queue()
        self.browse.enable(False)
        self.reload.enable(False)
        self.draw_footer()
        Thread(target=run_job, args=(kind, args, self.cancelled, self.results),
               name="History", daemon=kind!="delete").start()
        self.poll_id = self.win.after(40, self.poll)

    def poll(self):
        self.poll_id = None
        while True:
            try:
                event, value = self.results.get_nowait()
            except Empty:
                self.poll_id = self.win.after(60, self.poll)
                return
            if event != "progress":
                break
            self.footer.itemconfigure("task", text=f"正在复核截图   {value}%")
        job, self.job = self.job, None
        self.browse.enable(True)
        self.reload.enable(True)
        if self.cancelled.is_set():
            self.draw_footer()
            return
        if event == "error":
            self.draw_footer()
            title = {"scan": "无法读取目录", "load": "无法打开记录", "delete": "未能完成删除"}[job]
            messagebox.showerror(title, value, parent=self.win)
            if job != "scan":
                self.refresh()
            return
        if job == "scan":
            self.entries, self.skipped = value
        elif job == "delete":
            entry = self.args[1]
            self.app.history_removed(entry.path)
            self.entries.remove(entry)
        else:
            self.open_replay(value)
        self.draw()

    def open_replay(self, rec):
        for i, entry in enumerate(self.entries):
            if entry.path == rec.path:
                last = next((p.game_time for p in reversed(rec.points) if p.game_time), "")
                self.entries[i] = replace(entry, mission=clock_seconds(last) if last else None,
                                          average=rec.total/rec.count if rec.count else None)
                break
        try:
            url = self.app.web.history_url(rec, self.app.replay_status(rec), self.app.settings)
            if self.sync_requested and self.app.mode not in ("active", "paused"):
                self.app.show_history(rec)
            else:
                self.app.render()
            if not webbrowser.open(url):
                self.win.clipboard_clear()
                self.win.clipboard_append(url)
                messagebox.showinfo("未能启动浏览器", "已复制本次回放链接，请粘贴到本机浏览器打开。", parent=self.win)
        except (OSError, RuntimeError, webbrowser.Error) as exc:
            messagebox.showerror("无法打开本机看板", str(exc), parent=self.win)

    @property
    def pages(self):
        return max(1, (len(self.entries)+self.PAGE_SIZE-1)//self.PAGE_SIZE)

    def turn(self, delta):
        if not self.job and 0 <= self.page + delta < self.pages:
            self.page += delta
            self.draw()

    def draw(self):
        self.page = min(self.page, self.pages-1)
        for row in self.rows:
            row.destroy()
        self.rows.clear()
        c = self.c
        c.delete("empty")
        count = len(self.entries)
        total = sum(e.size for e in self.entries)
        photos = sum(e.photos for e in self.entries)
        summary = f"{count:,} 条记录   ·   {photos:,} 张截图   ·   {size_label(total)}"
        if self.skipped:
            summary += f"   ·   {self.skipped} 条无法读取"
        c.itemconfigure("summary", text=summary)
        if not count:
            c.symbol(366, 235, "history", DIM, 36, tags="empty")
            c.label(366, 284, "暂无历史记录" if not self.skipped else "暂无可读取的记录",
                    16, WHITE, "center", bold=True, tags="empty")
            c.label(366, 313, "结束监控后，记录会出现在这里。也可以打开已有的记录文件。",
                    13, MUTED, "center", tags="empty")
        first = self.page*self.PAGE_SIZE
        for i, entry in enumerate(self.entries[first:first+self.PAGE_SIZE]):
            self.draw_row(i, entry)
        self.draw_footer()

    def draw_row(self, i, entry):
        row = Surface(self.c, self.c.scale, cursor="hand2", takefocus=True)
        self.rows.append(row)
        row.place(x=row.px(21), y=row.px(117+54*i), width=row.px(690), height=row.px(54))
        if i:
            row.line(12, 0, 678, 0, EDGE)
        row.label(16, 17, entry.started.strftime("%Y-%m-%d"), 14, WHITE, family=NUM)
        row.label(16, 37, entry.started.strftime("%H:%M:%S"), 12, MUTED, family=NUM)
        if entry.path.suffix.lower() == ".csv":
            row.label(75, 37, "CSV", 11, DIM)
        for x, seconds in ((175, entry.mission), (275, entry.elapsed)):
            text = duration(seconds, compact=True) if seconds is not None else "—"
            row.label(x, 26, text, 15 if len(text)<=9 else 12, WHITE if seconds is not None else DIM,
                      "center", NUM)
        avg = entry.average
        color = DIM if avg is None else AMBER if avg <= 30 else MINT
        row.label(366, 26, f"{avg:.1f}%" if avg is not None else "—", 15, color, "center", NUM)
        row.label(444, 26, f"{entry.visits:,} 次", 13, WHITE if entry.visits else DIM, "center")
        if entry.photos:
            row.label(532, 17, f"{entry.photos:,} 张", 13, WHITE, "center")
            row.label(532, 37, size_label(entry.size), 12, MUTED, "center", NUM)
        else:
            row.label(532, 26, "0 张", 13, DIM, "center")
        row.symbol(603, 26, "external", BLUE, 15)
        row.label(630, 26, "详情", 13, BLUE, "center")
        Button(row, 650, 9, 36, 36, "", lambda: self.delete(entry), "trash", "trash", 14)
        row.bind("<Enter>", lambda _: row.configure(bg=PANEL))
        row.bind("<Leave>", lambda _: row.configure(bg=BG))
        row.bind("<FocusIn>", lambda _: row.configure(bg=PANEL))
        row.bind("<FocusOut>", lambda _: row.configure(bg=BG))
        for event in ("<ButtonRelease-1>", "<Return>", "<space>"):
            row.bind(event, lambda _: self.open_record(entry.path))
        row.bind("<Delete>", lambda _: self.delete(entry))

    def draw_footer(self):
        f = self.footer
        for widget in f.winfo_children():
            widget.destroy()
        f.delete("all")
        if self.job:
            hint = {"scan": "正在读取记录…", "load": "正在加载回放…", "delete": "正在清理记录与截图…"}
            f.label(8, 28, hint[self.job], 13, MINT, tags="task")
            if self.job == "load":
                Button(f, 586, 9, 104, 38, "取消加载", self.cancel, style="soft")
            return
        if self.app.mode in ("active", "paused"):
            self.mirror.set(False)
            f.symbol(16, 28, "shield", MINT, 16)
            f.label(32, 28, "仅在本机回放，当前监控不受影响", 13, MUTED)
        else:
            Switch(f, 0, 13, self.mirror)
            f.label(55, 28, "同步到主面板和已共享的网页", 13, MUTED)
        if self.pages > 1:
            prev = Button(f, 455, 10, 81, 36, "上一页", lambda: self.turn(-1), style="soft")
            prev.enable(self.page > 0)
            f.label(572, 28, f"{self.page+1} / {self.pages}", 13, MUTED, "center", NUM)
            nxt = Button(f, 609, 10, 81, 36, "下一页", lambda: self.turn(1), style="soft")
            nxt.enable(self.page+1 < self.pages)
        else:
            f.label(682, 28, "点击记录，在浏览器中查看详情", 12, DIM, "e")
