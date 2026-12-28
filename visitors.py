"""Identify Steel Path Acolyte names in the two Simplified Chinese HUD regions."""
from functools import lru_cache
import os
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont


NAMES = ("焦虑", "怨恨", "躁狂", "苦难", "折磨", "暴力")


@lru_cache
def glyphs():
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    faces = []
    for file in ("simhei.ttf", "msyh.ttc"):
        try:
            faces.append(ImageFont.truetype(str(fonts / file), 32))
        except OSError:
            continue
    if len(faces) == 1:
        # At small HUD sizes, hinted strokes differ from a downscaled 32 px glyph.
        faces.append(faces[0].font_variant(size=15))
    templates = []
    for font in faces:
        for name in NAMES:
            im = Image.new("L", (96, 64))
            ImageDraw.Draw(im).text((0, 0), name, font=font, fill=255)
            templates.append((name, np.asarray(im.crop(im.getbbox()))))
    return templates


@lru_cache
def templates(size):
    return [(n, cv.resize(t, (2*size, size), interpolation=cv.INTER_AREA)) for n, t in glyphs()]


def _match(region, side, scale):
    b, g, r = cv.split(region[:, :, :3].astype(np.float32))
    if side:
        signal = (r - np.maximum(g, b) - 70) / 70
    else:
        signal = (g - b - 10) / 55
        signal[(r < g-5) | (r-g > 60)] = 0
    mask = (255 * np.clip(signal, 0, 1)).astype(np.uint8)
    if cv.countNonZero(mask) < 32:
        return None
    # Normalize large HUDs before matching. The boss title can scale separately
    # from the life support readout, so search a band of possible font sizes.
    factor = max(1., scale / (.51 if side else .65))
    if factor > 1:
        mask = cv.resize(mask, None, fx=1/factor, fy=1/factor, interpolation=cv.INTER_AREA)
    scores = {name: 0. for name in NAMES}
    for size in (range(8, 19) if side else range(11, 28)):
        if mask.shape[0] < size or mask.shape[1] < 2*size:
            break
        for name, template in templates(size):
            _, score, _, (x, y) = cv.minMaxLoc(cv.matchTemplate(mask, template, cv.TM_CCOEFF_NORMED))
            if score <= max(.52, scores[name]):
                continue
            if not side and abs(x + size - mask.shape[1]/2) > size * .85:
                continue
            patch = mask[y:y+size, x:x+2*size]
            if min(patch[:, :size].std(), patch[:, size:].std()) < 26:
                continue
            scores[name] = score
    best, runner = sorted(scores, key=scores.get, reverse=True)[:2]
    if scores[best] >= (.65 if side else .62) and scores[best] - scores[runner] >= .09:
        return best
    return None


def identify(frame, anchor=None):
    h, w = frame.shape[:2]
    if h < 100 or w < 160:
        return None
    scale = anchor.scale if anchor else h / 1200
    title = frame[:int(h*.21), int(w*.42):int(w*.58)]
    comms = frame[int(h*.46):int(h*.80), int(w*.78):]
    return _match(title, False, scale) or _match(comms, True, scale)
