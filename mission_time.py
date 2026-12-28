"""Read the in-game timer below 时间, independently of the PC/session clock."""
from pathlib import Path

import cv2 as cv
import numpy as np

from detector import highpass, match, stroke_map


def clock_seconds(text):
    fields = text.split(":")
    if (len(fields) not in (2,3) or not all(f.isdecimal() for f in fields)
            or not all(len(f) == 2 and int(f) < 60 for f in fields[1:])):
        raise ValueError("无效的任务计时")
    total = 0
    for field in fields:
        total = total*60 + int(field)
    return total


class MissionClock:
    def __init__(self):
        with np.load(Path(__file__).with_name("hud.npz")) as data:
            timer = data["timer"]
            self.label = timer[:18, :44]
            self.colon = stroke_map(timer[18:34, 28:35])
            self.glyphs = [(i, stroke_map(cv.resize(g, (11,15))))
                           for i,g in enumerate(data["digits"])]
            for n, x in ((2,2), (0,16), (1,36), (4,47)):
                self.glyphs.append((n, stroke_map(timer[18:33,x:x+11])))
        self.last = self.pending = None

    def _locate(self, gray, scale):
        h, w = gray.shape
        edges = highpass(gray)
        def scan(sizes):
            best = (0., 0, 0, 0.)
            for s in sizes:
                if 44*s > w or 18*s > h:
                    continue
                t = cv.resize(self.label, None, fx=s, fy=s)
                score, x, y = match(edges, highpass(t))
                if score > best[0]:
                    best = score, x, y, float(s)
            return best
        scores = scale*np.linspace(.84,1.12,13) if scale else np.geomspace(.37,3.8,49)
        score, x, y, s = scan(scores)
        if score < .42:
            return None
        score, x, y, s = scan(s*np.linspace(.96,1.04,17))
        return (x,y,s) if score >= .53 else None

    def _parse(self, gray, x, y, s):
        matrix = np.float32([[s, 0, x-2.5*s-.5], [0, s, y+15.5*s-.5]])
        patch = cv.warpAffine(gray, matrix, (124,23), flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
        strokes = stroke_map(patch)

        def colon(cx):
            return match(strokes[1:22,cx-7:cx+7], self.colon)[0]

        # Digits have a fixed advance in this font. Colons use half that width.
        colon_score, first = max((colon(cx), n) for n,cx in ((1,20),(2,34),(3,47)))
        if colon_score < .59:
            return None
        groups = [first, 2]
        if colon((0,54,68,81)[first]) >= .60:
            groups.append(2)
        cursor = 10.
        fields = []
        scores = [colon_score]
        for count in groups:
            field = ""
            for _ in range(count):
                cx = round(cursor)
                cell = strokes[1:22, cx-8:cx+8]
                ranks = [0.]*10
                for n, ref in self.glyphs:
                    ranks[n] = max(ranks[n], match(cell, ref)[0])
                digit = max(range(10), key=ranks.__getitem__)
                best, runner = sorted(ranks, reverse=True)[:2]
                if best < .49 or best-runner < .018:
                    return None
                scores.append(best)
                field += str(digit)
                cursor += 13.5
            fields.append(field)
            cursor += 7
        text = ":".join(fields)
        try:
            clock_seconds(text)
        except ValueError:
            return None
        return sum(scores)/len(scores), text

    def recognize(self, frame, anchor=None, now=None):
        h, w = frame.shape[:2]
        if anchor:
            s = anchor.scale
            top = max(0, int(anchor.y+36*s))
            bottom = min(h, int(anchor.y+158*s))
            left = max(0, int(anchor.x-147*s))
            frame = frame[top:bottom, left:int(anchor.x+54*s)]
        elif w >= 600:
            frame = frame[:, :max(200, round(w*.25))]
        if min(frame.shape[:2]) < 12:
            return None
        # Bright colored effects can wash out individual strokes. Prefer the
        # cleanest matching scale/channel and use elapsed time only to rank
        # actually recognized candidates, never to synthesize a timestamp.
        candidates = []
        for gray in (frame[:,:,:3].min(axis=2), cv.cvtColor(frame,cv.COLOR_BGR2GRAY)):
            loc = self._locate(gray, anchor.scale if anchor else None)
            if not loc:
                continue
            x, y, s = loc
            for factor in (1.,1.025,.98,1.05,.96,.99,1.01,1.04,1.06):
                read = self._parse(gray, x, y, s*factor)
                if read:
                    score, text = read
                    if self.last and now is not None:
                        seconds, observed = self.last
                        error = abs(clock_seconds(text)-seconds-(now-observed))
                        score -= min(.22, max(0,error-1)*.045)
                    candidates.append((score,text))
            if candidates and max(candidates)[0] > .82:
                break
        return max(candidates)[1] if candidates else None

    def confirm(self, text, now):
        if not text:
            return None
        seconds = clock_seconds(text)
        def consistent(previous):
            old, observed = previous
            return 0 <= seconds-old <= now-observed+2

        if self.last and not consistent(self.last):
            # A reset or large jump needs a second, coherent OCR observation.
            if not self.pending or not consistent(self.pending):
                self.pending = seconds, now
                return None
        self.last, self.pending = (seconds, now), None
        return text
