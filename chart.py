"""Time-based oxygen plot. Missing observations end a line segment."""
from bisect import bisect_left
from math import ceil

from PIL import Image, ImageDraw, ImageTk

from recording import INTERPOLATED, REVIEWED, duration, gap_limit
from ui import AMBER, BG, BLUE, DIM, MINT, MUTED, NUM, WHITE


def bounds(values):
    if not values:
        return 0, 100
    low, high = min(values), max(values)
    step = min(25, max(5, ceil((high-low+10)/20)*5))
    bottom = min(100-step*4, max(0, int(((high+low)/2 - 2*step)/5)*5))
    return bottom, bottom+4*step


def segments(points, interval=3):
    line = []
    for p in points:
        if line and (p.value is None or p.seconds-line[-1].seconds > gap_limit(interval)):
            yield line
            line = []
        if p.value is not None:
            line.append(p)
    if line:
        yield line


class Plot:
    def __init__(self, canvas, on_photo):
        self.c = canvas
        self.hits = []
        self.on_photo = on_photo
        self.target = None
        canvas.bind("<Motion>", self.hover)
        canvas.bind("<ButtonRelease-1>", self.click)
        canvas.bind("<Leave>", lambda _: self.clear())

    def clear(self):
        self.target = None
        self.c.delete("tooltip")
        self.c.configure(cursor="")

    def click(self, event):
        self.hover(event)
        if self.target:
            self.on_photo(self.target)

    def plot(self, rect, recording, period, idle):
        c = self.c
        self.clear()
        x, y, right, bottom = self.rect = rect
        width, height = right-x, bottom-y
        end = (period or 300) if idle else max(recording.elapsed(), 15)
        start = max(0, end-period) if period else 0
        first = bisect_left(recording.points, start, key=lambda p: p.seconds)
        points = recording.points[first:]
        values = [p.value for p in points if p.value is not None]
        lo, hi = bounds(values)

        def xpos(p):
            return x+width*(p.seconds-start)/(end-start)

        def ypos(p):
            return y+height*(hi-p.value)/(hi-lo)

        for i in range(5):
            cy = y + i*height/4
            val = hi - i*(hi-lo)//4
            c.label(x-14, cy, f"{val}%", 12, DIM, "e", NUM)
            c.line(x, cy, right, cy, "#2b3542", dash=(3, 5) if i != 4 else ())
        for i in range(6):
            tick = duration(start+i*(end-start)/5)
            c.label(x+i*width/5, bottom+22, tick if end >= 3600 else tick[3:],
                    12, DIM, "center", NUM)
        if not values:
            c.label((x+right)/2, y+height*.35, "开始监控后将在这里绘制氧气曲线" if idle
                    else "这段时间没有有效的氧气读数", 14, MUTED, "center")

        self.hits = []
        if values:
            factor = max(2, round(c.scale*2))
            w, h = round(width*factor)+1, round(height*factor)+1
            line = Image.new("RGBA", (w,h))
            stroke = ImageDraw.Draw(line)
            mask = Image.new("L", (w,h))
            fill = ImageDraw.Draw(mask)
            last = None
            dashed = []
            for segment in segments(points,recording.interval):
                path = [(round((xpos(p)-x)*factor), round((ypos(p)-y)*factor)) for p in segment]
                last = segment[-1]
                if len(path) == 1:
                    a,b = path[0]
                    r = 2*factor
                    stroke.ellipse((a-r,b-r,a+r,b+r), fill=MINT)
                else:
                    fill.polygon([(path[0][0],h), *path, (path[-1][0],h)], fill=255)
                    start_index = 0
                    for i in range(1,len(path)):
                        if INTERPOLATED in (segment[i-1].status,segment[i].status):
                            if i-start_index > 1:
                                stroke.line(path[start_index:i], fill=MINT, width=2*factor, joint="curve")
                            dashed.append((segment[i-1], segment[i]))
                            start_index = i
                    if len(path)-start_index > 1:
                        stroke.line(path[start_index:], fill=MINT, width=2*factor, joint="curve")
            fade = Image.new("L", (1,h))
            fade.putdata([round(75*(1-i/h)**1.4) for i in range(h)])
            shade = Image.new("RGBA", (w,h), MINT)
            shade.putalpha(fade.resize((w,h)))
            shade = Image.composite(shade, Image.new("RGBA", (w,h)), mask)
            pic = Image.alpha_composite(shade, line)
            self.photo = ImageTk.PhotoImage(pic.resize((c.px(width)+1,c.px(height)+1),
                                                       Image.Resampling.LANCZOS))
            c.create_image(c.px(x), c.px(y), anchor="nw", image=self.photo)
            for a,b in dashed:
                c.line(xpos(a), ypos(a), xpos(b), ypos(b), BLUE, width=c.px(2), dash=(5,4))
            if dashed:
                c.line(257,y-42,280,y-42,BLUE,width=c.px(2),dash=(4,3))
                c.label(288,y-42,"前后插值",12,MUTED)
            if points[-1].value is not None:
                self.dot(xpos(last), ypos(last), MINT)

        for p in points:
            if p.value is None and not p.visitor and not p.photo:
                continue
            xx = xpos(p)
            yy = ypos(p) if p.value is not None else y
            self.hits.append((xx, yy, p))
            if p.status in (INTERPOLATED, REVIEWED) and p.value is not None:
                self.dot(xx, yy, BLUE, radius=3.5)
            if p.visitor:
                c.line(xx, y, xx, bottom, "#b88659", dash=(3,4))
                xx, yy, r = c.px(xx), c.px(yy), c.px(6)
                c.create_polygon(xx-r,yy, xx,yy-r, xx+r,yy, xx,yy+r,
                                 fill=AMBER, outline=BG, width=1)

    def dot(self, x, y, color, tags=(), radius=4.5):
        px = self.c.px
        self.c.create_oval(px(x-radius), px(y-radius), px(x+radius), px(y+radius),
                           fill=color, outline=BG, width=2, tags=tags)

    def hover(self, event):
        c = self.c
        self.clear()
        x,y = event.x/c.scale, event.y/c.scale
        if not self.hits:
            return
        left,top,right,bottom = self.rect
        if not (left-4 <= x <= right+4 and top-5 <= y <= bottom+4):
            return
        i = bisect_left(self.hits, x, key=lambda hit: hit[0])
        xx, yy, p = min(self.hits[max(0,i-1):i+1], key=lambda hit: abs(hit[0]-x))
        if abs(xx-x) > 24:
            return
        if p.photo:
            self.target = p
            c.configure(cursor="hand2")
        tag = "tooltip"
        c.line(xx, top, xx, bottom, DIM, tags=tag)
        self.dot(xx, yy, AMBER if p.visitor else MINT, tag)
        bx = xx+12 if xx < (left+right)/2 else xx-202
        by = max(top+4, min(yy-47, bottom-102))
        c.box(bx, by, 190, 96, "#0b1017", 10, outline="#465260", tags=tag)
        c.label(bx+13, by+20, duration(p.seconds), 14, WHITE, family=NUM, tags=tag)
        c.label(bx+177, by+20, p.label, 16, BLUE if "估算" in p.status else MINT, "e", NUM, tags=tag)
        c.label(bx+13, by+47, p.stamp[-8:], 12, MUTED, family=NUM, tags=tag)
        c.label(bx+177, by+47, p.visitor+" 到访" if p.visitor else p.status,
                12, AMBER if p.visitor else MUTED, "e", tags=tag)
        c.label(bx+13, by+73, "任务 " + (p.game_time or "—"), 12, WHITE, tags=tag)
        if p.photo:
            c.label(bx+177, by+73, "点击看图", 12, MINT, "e", tags=tag)
