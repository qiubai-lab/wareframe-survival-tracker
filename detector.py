"""Localized Chinese Survival HUD detection. All coordinates below the locator
are in a normalized 164 x 72 patch, never desktop coordinates.
"""
from dataclasses import dataclass
from pathlib import Path

import cv2 as cv
import numpy as np


@dataclass(frozen=True)
class Anchor:
    x: float
    y: float
    scale: float
    score: float
    template: str = "label"

    @property
    def label(self):
        return "生存能力" if self.template == "label" else "维生系统"


@dataclass
class Reading:
    value: int | None = None
    status: str = "等待生存任务"
    digits: int | None = None
    ring: float | None = None
    anchor: Anchor | None = None
    patch: np.ndarray | None = None
    arc_confirmed: bool = False


def highpass(gray):
    pixels = gray.astype(np.float32)
    edges = pixels - cv.GaussianBlur(pixels, (0, 0), 2.0)
    # Tiny rounding noise in otherwise flat title bars breaks normalized NCC.
    return np.clip(edges + 128.5, 0, 255).astype(np.uint8)


def match(area, template):
    result = cv.matchTemplate(area, template, cv.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv.minMaxLoc(result)
    return score, x, y


def stroke_map(gray):
    # White text has a dark drop-shadow, even over bright scenery.
    local = cv.GaussianBlur(gray.astype(np.float32), (0, 0), 1.6)
    return np.clip((gray - local + 10) / 65, 0, 1).astype(np.float32)


class Detector:
    def __init__(self):
        with np.load(Path(__file__).with_name("hud.npz")) as data:
            self.labels = {name: data[name] for name in ("label", "system", "compact")}
            self.percent = highpass(data["percent"])
            self.digits = [stroke_map(d) for d in data["digits"]]
        self.last = None
        # 360 rays, 9 samples across each stroke. Slight perspective in the HUD.
        a = np.deg2rad(np.arange(360, dtype=np.float32))[:, None]
        r = np.arange(-4, 5, dtype=np.float32)
        self.map_x = 40.5 + (27 + r) * np.sin(a)
        self.map_y = 35.5 - (26 + r) * np.cos(a)

    def _locate(self, gray):
        def scan(area, left, top, scales, names, factor=1):
            hp = highpass(area)
            best = Anchor(0, 0, 1, 0)
            for name in names:
                for s in scales:
                    if name == "compact" and factor*s > .57:
                        continue
                    template = cv.resize(self.labels[name], None, fx=s, fy=s)
                    th, tw = template.shape
                    if th > area.shape[0] or tw > area.shape[1]:
                        continue
                    score, x, y = match(hp, highpass(template))
                    if score > best.score:
                        best = Anchor(left + x + tw/2, top + y + th/2, float(s), score, name)
            return best

        def refine(a):
            dx, dy = int(54 * a.scale + 10), int(17 * a.scale + 10)
            x, y = max(0, int(a.x) - dx), max(0, int(a.y) - dy)
            return scan(gray[y:y+2*dy, x:x+2*dx], x, y,
                        a.scale * np.linspace(.95, 1.05, 21), (a.template,))

        if self.last is not None:
            near = refine(self.last)
            if near.score >= .68:
                return near
        # Search across HUD scales independently of the window's aspect ratio.
        top = int(gray.shape[0] * .08)
        area = gray[top:]
        coarse = Anchor(0, 0, 1, 0)
        for factor in (1, 2, 4):
            if factor > 1:
                area = cv.resize(area, None, fx=.5, fy=.5, interpolation=cv.INTER_AREA)
            scales = np.geomspace(.47, 1.05, 18)
            if factor == 1 and gray.shape[0] < 480:
                scales = np.r_[.39, .41, .43, .45, scales]
            a = scan(area, 0, 0, scales, self.labels, factor)
            if a.score > coarse.score:
                coarse = Anchor(a.x*factor, top+a.y*factor, a.scale*factor, a.score, a.template)
            if coarse.score > .75:
                break
        if coarse.score < .39:
            return None
        anchor = refine(coarse)
        return anchor if anchor.score >= .54 else None

    def _read_digits(self, patch):
        # The percent sign shifts horizontally for 1, 2 and 3 digits.
        score, x, y = match(highpass(patch)[35:61, 85:141], self.percent)
        if score < .46:
            return None
        x, y = x + 85, y + 35
        count = round((x - 79) / 11.5)
        if count not in (1, 2, 3) or abs(x - 79 - count * 11.5) > 4:
            return None
        strokes = stroke_map(patch)
        value = 0
        for i in range(count):
            left = round(x - (count - i) * 11.5 + 1)
            cell = strokes[y-1:y+18, left-2:left+12]
            scores = [match(cell, d)[0] for d in self.digits]
            order = np.argsort(scores)
            digit = int(order[-1])
            if scores[digit] < .46 or scores[digit] - scores[order[-2]] < .025:
                return None
            if i == 0 and count > 1 and digit == 0:
                return None
            value = 10 * value + digit
        return value if value <= 100 else None

    def _ring_evidence(self, patch):
        samples = cv.remap(patch, self.map_x, self.map_y, cv.INTER_LINEAR)
        b, g, r = cv.split(samples.astype(np.float32))
        # Bright neutral/blue strokes plus a branch for a red low-oxygen HUD.
        intensity = (b + g + r) / 3
        bright = (intensity >= 221) | ((r >= 210) & (g < 135) & (b < 135))
        lit = bright.sum(axis=1) >= 2
        # Fit a contiguous clockwise arc starting at twelve o'clock. Isolated
        # effects outside it and gaps inside it count against the fit.
        errors = np.r_[0, np.cumsum(1 - 2 * lit)] + lit.sum()
        end = int(errors.argmin())
        if errors[end] > 24:
            return None, False
        # To accept a weak label we need a thin, continuous stroke with a
        # distinctly darker unlit sector. A bright wall alone is insufficient.
        strong = False
        if 14 <= end <= 346 and errors[end] <= 7:
            peak = intensity.max(axis=1)
            edges = intensity[:, [0, -1]].mean(axis=1)
            strong = bool(lit[:end].mean() >= .95 and lit[end:].mean() <= .12
                          and np.median(peak[:end])-np.median(peak[end:]) >= 24
                          and np.median((peak-edges)[:end]) >= 26)
        return round(end / 3.6, 1), strong

    def _read_ring(self, patch):
        return self._ring_evidence(patch)[0]

    def _verify_percent(self, patch, ring):
        score, x, y = match(highpass(patch)[35:61, 85:141], self.percent)
        expected = 102 if ring >= 10 else 90
        return score >= .48 and abs(x+85-expected) <= 4 and abs(y-4) <= 4

    @staticmethod
    def _patch(frame, a, scale):
        # Pixel centers are half a pixel in from the label's bounding box.
        matrix = np.float32([[scale, 0, a.x - 115*scale - .5], [0, scale, a.y - 28*scale - .5]])
        return cv.warpAffine(frame, matrix, (164, 72),
                             flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)[:, :, :3]

    def _compact_digits(self, frame, a, digits):
        # A subpixel change in the tiny HUD can move a whole digit stroke.
        # Require agreement across nearby scales when the arc is obscured.
        votes = [] if digits is None else [digits]
        for factor in (.98, .99, .995, 1.005, 1.01, 1.02):
            patch = self._patch(frame, a, a.scale*factor)
            value = self._read_digits(cv.cvtColor(patch, cv.COLOR_BGR2GRAY))
            if value is not None:
                votes.append(value)
        if len(votes) >= 3 and len(set(votes)) == 1:
            return votes[0]
        return None

    def read(self, frame):
        """Read a BGR/BGRA window frame, retaining only a small HUD preview."""
        h, w = frame.shape[:2]
        if h < 100 or w < 160:
            return Reading(status="窗口过小")
        region = frame[:round(h * .70), :max(180, round(w * .32))]
        gray = cv.cvtColor(region, cv.COLOR_BGR2GRAY)
        if self.last and (self.last.x >= gray.shape[1] or self.last.y >= gray.shape[0]):
            self.last = None
        self.last = a = self._locate(gray)
        if a is None:
            return Reading()
        patch = self._patch(frame, a, a.scale)
        gray_patch = cv.cvtColor(patch, cv.COLOR_BGR2GRAY)
        digits = self._read_digits(gray_patch)
        ring, strong = self._ring_evidence(patch)
        verified = strong and self._verify_percent(gray_patch, ring)
        out = Reading(None, "暂时无法确认读数", digits, ring, a, patch, verified)
        if digits is not None and ring is not None:
            if abs(digits - ring) <= 3:
                out.value, out.status = digits, "双重校验通过"
            elif verified and self._read_digits(patch.min(axis=2)) is None:
                # The conflicting glyphs do not survive color suppression.
                out.value, out.status = int(ring), "圆环复核估算"
            else:
                out.status = "读数冲突，等待复核"
                self.last = None
        elif ring is not None and 0 < ring < 100 and (a.score >= .63 or verified):
            out.value, out.status = int(ring), "圆环估算"
        elif digits is not None and ring is None and a.score >= .68:
            out.value, out.status = digits, "数字识别"
        elif ring is None and a.template == "compact":
            stable = self._compact_digits(frame, a, digits)
            if stable is not None:
                out.digits = out.value = stable
                out.status = "数字识别"
        return out
