"""Rebuild the small, language-specific recognition data from the reference HUD."""
from pathlib import Path
import sys

import cv2 as cv
import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def life_support_labels():
    # The alternate Chinese label is rendered with different pixel hinting at
    # small window sizes. Keep only its text, never the percentage underneath.
    with np.load(ROOT / "tests" / "life_support.npz") as samples:
        def label(crop):
            gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
            return cv.resize(gray, (77, 21), interpolation=cv.INTER_CUBIC)
        return dict(system=label(samples["hud"][27:40, 55:102]),
                    compact=label(samples["small"][15:25, 42:80]))


def extract(path):
    image = cv.imdecode(np.fromfile(path, np.uint8), cv.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1078, 1880):
        raise ValueError("Expected the original 1880 x 1078 Chinese HUD sample.")
    gray = cv.cvtColor(image, cv.COLOR_BGR2GRAY)
    # Bounds of the digits in the supplied timer, buff counters and pickup text.
    boxes = [
        (1254, 125, 1264, 138), (1563, 105, 1573, 119),
        (1591, 103, 1602, 117), (1369, 118, 1379, 131),
        (76, 386, 88, 401), (1394, 116, 1404, 130),
        (1244, 126, 1254, 139), (932, 910, 941, 924),
        (1319, 121, 1329, 135), (1573, 105, 1584, 119)
    ]
    digits = [cv.resize(gray[y:b, x:r], (10, 14)) for x, y, r, b in boxes]
    timer = image[367:405, 29:93].min(axis=2)
    np.savez_compressed(ROOT / 'hud.npz', label=gray[287:308, 97:174],
                        percent=gray[308:325, 122:142], digits=digits, timer=timer,
                        **life_support_labels())
    # Keep just the tiny HUD region for offline regression tests.
    np.savez_compressed(ROOT / 'tests' / 'sample.npz', hud=image[269:341, 20:184])


if __name__ == '__main__':
    extract(sys.argv[1])
