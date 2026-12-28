"""Desktop oxygen dial, time-based trend and capture diagnostics."""
from bisect import bisect_left
from functools import lru_cache
from math import cos, radians, sin
from operator import attrgetter

from PIL import Image, ImageDraw, ImageOps, ImageTk

from recording import duration, gap_limit, INTERPOLATED
from ui import AMBER, BG, BLUE, DIM, EDGE, MINT, MUTED, NUM, Surface


def oxygen_y(value, height):
    """Keep the same absolute 100–0% scale across desktop plots."""
    return height*(100-value)/100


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


def recent_window(points, elapsed):
    """Use elapsed monitoring seconds, independent of the sampling interval."""
    end = max(elapsed, points[-1].seconds if points else 0)
    start = max(0, end - 15*60)
    first = bisect_left(points, start, key=attrgetter("seconds"))
    return start, end, points[first:]


def plot_image(groups, start, end, width, height, pad):
    # Supersample the thin line and its translucent fill, keeping breaks empty.
    scale = 3
    size = ((width+2*pad)*scale, (height+2*pad)*scale)
    image = Image.new("RGB", size, BG)
    draw = ImageDraw.Draw(image)
    mask = Image.new("L", size)
    fill = ImageDraw.Draw(mask)
    edge = pad*scale
    bottom = edge+height*scale
    unit = max(1, edge/6)
    for j in range(5):
        y = round(edge+j*height*scale/4)
        for x in range(edge, edge+width*scale, round(7*unit)):
            draw.line((x, y, x+3*unit, y), EDGE, round(unit))
    paths = []
    for group in groups:
        coords = [(round(edge+width*scale*(p.seconds-start)/max(1, end-start)),
                   round(edge+oxygen_y(p.value, height*scale))) for p in group]
        if len(group)>1:
            fill.polygon([(coords[0][0], bottom), *coords, (coords[-1][0], bottom)], 255)
        paths.append(coords)
    if paths:
        gradient = ImageOps.flip(Image.linear_gradient("L")).resize((1, size[1]))
        gradient = gradient.point(lambda n: n*.28).resize(size)
        gradient.paste(0, (0, 0, *size), ImageOps.invert(mask))
        image.paste(MINT, (0, 0, *size), gradient)
    for group, coords in zip(groups, paths):
        for i in range(1, len(group)):
            estimated = group[i-1].status == INTERPOLATED or group[i].status == INTERPOLATED
            draw.line([coords[i-1], coords[i]], BLUE if estimated else MINT, round(1.8*unit))
        for i, (x, y) in enumerate(coords):
            if len(group)==1 or (group is groups[-1] and i==len(group)-1):
                r = unit*(4 if group is groups[-1] else 2)
                draw.ellipse((x-r,y-r,x+r,y+r), MINT, BG, round(1.4*unit))
            if group[i].visitor:
                r = round(4.5*unit)
                draw.polygon([(x-r,y),(x,y-r),(x+r,y),(x,y+r)], AMBER, BG, round(unit))
    return image.resize((width+2*pad, height+2*pad), Image.Resampling.LANCZOS)


class OxygenTrend(Surface):
    """A rolling 15-minute view, separate from the full browser chart."""
    def __init__(self, parent):
        super().__init__(parent, parent.scale)
        self.place(x=self.px(216), y=self.px(50), width=self.px(324), height=self.px(164))
        self.symbol(10, 15, "pulse", MINT, 18)
        self.label(27, 15, "氧气波动", 14, bold=True)
        self.label(320, 15, "最近 15 分钟", 12, MUTED, "e")
        for j in range(5):
            self.label(34, 45+j*22, f"{100-j*25}%", 11, DIM, "e", NUM, tags="level")
        self.tick = None

    def show(self, rec, elapsed):
        self.tick = int(elapsed)
        start, end, tail = recent_window(rec.points, elapsed)
        groups = list(segments(tail, rec.interval))
        self.delete("plot")
        self.image = ImageTk.PhotoImage(plot_image(groups, start, end,
                                                   self.px(273), self.px(88), self.px(6)))
        self.create_image(self.px(38), self.px(39), image=self.image, anchor="nw", tags="plot")
        if not groups:
            self.box(111, 74, 139, 30, BG, tags="plot")
            self.label(180, 89, "等待有效读数" if not rec.points else "该时段暂无读数",
                       13, MUTED, "center", tags="plot")
        if end >= 1:
            ticks = 3 if end >= 3 else 1
            for j in range(ticks+1):
                t = duration(start+(end-start)*j/ticks)
                self.label(44+273*j/ticks, 152, t[3:] if end<3600 else t,
                           11, DIM, "w" if j==0 else "e" if j==ticks else "center", NUM, tags="plot")


@lru_cache(maxsize=24)
def dial(value, size, stale=False):
    # Same sweep and markings as the full browser instrument.
    image = Image.new("RGBA", (760, 760))
    draw = ImageDraw.Draw(image)

    def polar(percent, radius):
        a = radians(137 + 2.66*percent)
        return (round(380+4*radius*cos(a)), round(380+4*radius*sin(a)))

    def disc(at, radius, color):
        x, y = polar(at, 76)
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=color)

    warn = value is not None and value <= 30
    start, end = ((222,111,69), (255,192,124)) if warn else ((41,160,188), (92,230,191))
    if stale:
        start, end = (89, 101, 115), (156, 168, 181)
    for i in range(0, 101, 2):
        draw.line([polar(i, 85), polar(i, 89 if i%10 else 93)],
                  fill="#394857" if i%10 else "#627489", width=4 if i%10 else 6)
    track = "#253440"
    draw.arc((60,60,700,700), 137, 403, fill=track, width=32)
    disc(0, 16, track)
    disc(100, 16, track)
    if value is not None:
        for i in range(value*8+1):
            t = i/max(1, value*8)
            rgb = tuple(round(a+(b-a)*t) for a,b in zip(start, end))
            disc(i/8, 16, rgb)
        disc(value, 21, end)
        disc(value, 11, BG)
    return ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS))


def trace(canvas, points, interval, x, y, w, h):
    """Show at most 30 samples to help spot recognition gaps."""
    tail = points[-30:]
    groups = list(segments(tail, interval))
    if not groups:
        canvas.label(x+w/2, y+h/2, "等待有效读数", 13, DIM, "center")
        return
    span = max(interval*29, tail[-1].seconds-tail[0].seconds)
    for group in groups:
        prev = None
        for p in group:
            cx = x + w*(1-(tail[-1].seconds-p.seconds)/span)
            cy = y + oxygen_y(p.value, h)
            color = BLUE if p.status == INTERPOLATED else MINT
            if prev:
                canvas.line(*prev, cx, cy, color)
            canvas.dot(cx, cy, color, 2)
            prev = cx, cy
