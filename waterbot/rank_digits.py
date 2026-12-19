"""Read the merit number (4.30M, 568.38K, 0) by matching the game's own digit glyphs.

The game draws these numbers in one fixed font: 0-9 . K M, light fill with a dark
outline. rank_digits_data.py holds one mean template per glyph, learned from the iPad
recordings by forced alignment against hand-checked values. Measured there:
1528/1528 test crops right, also after resizing the crop 0.6x-1.5x; general OCR
misread 3 as 8 (332.85K -> 832.85K), which no format check catches. So callers
accept a value only when this reader and OCR agree.

Glyph outlines touch, so the text is not cut into characters: a dynamic program
places templates along the columns, constrained to the merit grammar
digits{1,3}, digits{1,3}[KM] or digits{1,3}.dd[KM].
"""
import base64
import io

import cv2
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

H0 = 24             # normalised glyph height (+2 px margin)
MAX_COST = 0.07     # right reads cost <= .048 even blurred; non-numbers >= .127
SKIP = 0.6          # cost of leaving a column unexplained (plus its ink)
JITTER = (-2, -1, 0, 1, 2)

from rank_digits_data import GLYPHS
TEMPLATES = {c: np.load(io.BytesIO(base64.b64decode(b))).astype(np.float32) for c, b in GLYPHS.items()}


def _grammar():
    digits = '0123456789'
    step = {('S', d): 'A1' for d in digits}
    for a, b in (('A1', 'A2'), ('A2', 'A3')):
        step.update({(a, d): b for d in digits})
    for a in ('A1', 'A2', 'A3'):
        step[(a, '.')] = 'P'
        step[(a, 'K')] = step[(a, 'M')] = 'E'      # "1M": the game drops a .00 fraction
    step.update({('P', d): 'F1' for d in digits})
    step.update({('F1', d): 'F2' for d in digits})
    step[('F2', 'K')] = step[('F2', 'M')] = 'E'
    return step, {'A1', 'A2', 'A3', 'E'}


STEP, FINAL = _grammar()
STATES = ('S', 'A1', 'A2', 'A3', 'P', 'F1', 'F2', 'E')


def _red(crop):
    return crop[:, :, 2] if crop.ndim == 3 else crop


def _separator_rows(r):
    """Rows crossed by the thin line between list rows: dark even in the empty right margin."""
    m = max(6, r.shape[1] // 9)
    return np.median(r[:, -m:].astype(np.float32), 1) < np.median(r) - 12


def bbox(crop, threshold=150):
    r = _red(crop)
    ink = (r < threshold).astype(np.uint8)
    ink[_separator_rows(r)] = 0
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    keep = [s for s in stats[1:] if s[4] >= 4 and not (s[0] == 0 and s[2] <= 6)]   # icon sliver at the left edge
    if not keep:
        return None
    keep = np.array(keep)
    keep = keep[keep[:, 3] >= .5 * keep[:, 3].max()]
    return keep[:, 0].min(), keep[:, 1].min(), (keep[:, 0] + keep[:, 2]).max(), (keep[:, 1] + keep[:, 3]).max()


def text_height(crops):
    """One height for the whole scan: per-crop heights swing 16-22 px because thin
    top strokes fall under the threshold, the upper quantile is stable."""
    heights = [b[3] - b[1] for b in map(bbox, crops) if b is not None]
    return float(np.percentile(heights, 90)) if heights else 0.0


def _center(crop, h, box):
    r = _red(crop).astype(np.float32)
    background = np.median(r[:, -8:]) if r.shape[1] > box[2] + 8 else 224
    profile = np.clip(background - r[:, box[0]:box[2]], 0, None).mean(1)
    profile[_separator_rows(r)] = 0
    size = int(round(h))
    return int(np.argmax(np.convolve(profile, np.ones(size), 'valid'))) + size / 2


def _normalise(crop, h, center, box):
    x0, x1 = box[0], box[2]
    r = _red(crop).astype(np.float32)
    s = H0 / h
    width = max(4, int(round((x1 - x0 + 2) * s)))
    m = np.array([[1 / s, 0, x0 - 1], [0, 1 / s, center - h / 2 - 1 / s]], np.float32)
    out = cv2.warpAffine(r, m, (width, H0 + 2), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_REPLICATE)
    lo, hi = np.percentile(out, 2), np.percentile(out, 85)
    return np.clip((hi - out) / max(hi - lo, 1), 0, 1)       # outline 1, fill and background 0


def _decode(image):
    height, width = image.shape
    cost = {}
    for c, t in TEMPLATES.items():
        w = t.shape[1]
        cost[c] = (((sliding_window_view(image, (height, w))[0] - t) ** 2).sum(axis=(1, 2))
                   if w <= width else np.full(1, np.inf))
    energy = (image ** 2).sum(0)
    best = {(0, 'S'): (0.0, None)}
    for x in range(width + 1):
        for state in STATES:
            here = best.get((x, state))
            if here is None:
                continue
            value = here[0]
            if x < width:
                key, new = (x + 1, state), value + energy[x] + SKIP
                if new < best.get(key, (np.inf,))[0]:
                    best[key] = (new, (x, state, None))
            for c, t in TEMPLATES.items():
                nxt = STEP.get((state, c))
                if nxt is None:
                    continue
                w = t.shape[1]
                for j in ((0,) if x == 0 else JITTER):
                    start = x + j
                    if start < 0 or start + w > width or start + w <= x:
                        continue
                    key = (start + w, nxt)
                    new = value + cost[c][start] + .5 * abs(j)
                    if new < best.get(key, (np.inf,))[0]:
                        best[key] = (new, (x, state, c))
    ends = [(best[(width, s)][0], s) for s in FINAL if (width, s) in best]
    if not ends:
        return None, np.inf
    value, state = min(ends)
    x, text = width, []
    while best[(x, state)][1] is not None:
        x, state, glyph = best[(x, state)][1]
        if glyph:
            text.append(glyph)
    return ''.join(reversed(text)), value / image.size


def read(crop, h):
    """(text, cost) of one merit crop; text is None when nothing fits well enough."""
    box = bbox(crop)
    if box is None or h <= 0:
        return None, np.inf
    center = _center(crop, h, box)
    best = (None, np.inf)
    for dy in (-1, -.5, 0, .5, 1):
        text, cost = _decode(_normalise(crop, h, center + dy * h / H0, box))
        if cost < best[1]:
            best = (text, cost)
    return best if best[1] <= MAX_COST else (None, best[1])
