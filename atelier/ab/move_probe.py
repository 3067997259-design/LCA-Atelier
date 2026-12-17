"""Coordinates from two flat neutral pictures and an earlier exposure only.

Return coordinates and support sizes. No edited image or revision label is
an input or an output. The scorer can replay this fixed decision later.
"""

import hashlib
import json
import os
import sys
import time

import cv2
import numpy as np


def difference(a, b):
    if a.shape != b.shape or a.dtype != np.uint8 or b.dtype != np.uint8 or a.ndim != 3 or a.shape[-1] != 4:
        raise ValueError("Different frames")
    return np.any(a != b, axis=-1)


def digest(a):
    return hashlib.sha256(a).hexdigest()


def masks(diff):
    # One small gap may be paper between two strokes of the same feature.
    step = max(1, int(round(min(diff.shape) / 100)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * step + 1, 2 * step + 1))
    grouped = cv2.dilate(diff.astype(np.uint8), kernel)
    total, labels = cv2.connectedComponents(grouped)
    for idx in range(1, total):
        y, x = np.nonzero((labels == idx) & diff)
        if len(x):
            yield y, x


def propose(a, b, c):
    # c is the visible gesture on the earlier a. b is the new neutral.
    diff = difference(a, c)
    before = cv2.cvtColor(a, cv2.COLOR_RGBA2GRAY)
    after = cv2.cvtColor(b, cv2.COLOR_RGBA2GRAY)
    h, w = diff.shape
    context = max(2, round(0.008 * min(w, h)))
    search = max(2, round(0.1 * min(w, h)))
    rows = []
    for y, x in masks(diff):
        x0, x1 = max(0, int(x.min()) - context), min(w, int(x.max()) + context + 1)
        y0, y1 = max(0, int(y.min()) - context), min(h, int(y.max()) + context + 1)
        left, right = max(0, x0 - search), min(w, x1 + search)
        top, bottom = max(0, y0 - search), min(h, y1 + search)
        patch = before[y0:y1, x0:x1]
        nearby = after[top:bottom, left:right]
        raw_x = raw_y = dx = dy = 0
        peak = base = 0.0
        if patch.std() >= 2:
            score = cv2.matchTemplate(nearby, patch, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (cx, cy) = cv2.minMaxLoc(score)
            raw_x = cx + left - x0
            raw_y = cy + top - y0
            base = float(score[y0 - top, x0 - left])
            if peak >= 0.40 and peak - base > 0.02:
                dx, dy = raw_x, raw_y
        rows.append(
            dict(
                n=len(x), box=[x0, y0, x1, y1], raw=[raw_x, raw_y], offset=[dx, dy], at_zero=base, peak=peak
            )
        )
    return dict(source=digest(a), next=digest(b), action=digest(c), pixels=int(diff.sum()), parts=rows)


def guard(event, args):
    if event in ("open", "os.listdir", "os.scandir", "socket.__new__", "subprocess.Popen"):
        raise PermissionError("Flat packets only")


def main():
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    example = np.zeros((50, 50, 4), np.uint8)
    change = example.copy()
    change[22:27, 30:35, :] = 255
    propose(change, change, example)
    sys.addaudithook(guard)
    try:
        open("unavailable.ora", "rb")
    except PermissionError:
        pass
    else:
        raise ValueError("Missing read guard")
    stream = sys.stdin.buffer
    n, h, w = json.loads(stream.readline())
    if not (3 <= n <= 24 and 1 <= h <= 2048 and 1 <= w <= 2048):
        raise ValueError("Frame limits")

    def take():
        return np.frombuffer(stream.read(h * w * 4), np.uint8).reshape(h, w, 4)

    before, after = take(), take()
    start = time.monotonic()
    rows = [propose(before, after, take()) for _ in range(n - 2)]
    if stream.read(1):
        raise ValueError("Unexpected data")
    print(
        json.dumps(
            dict(pid=os.getpid(), guard="blocked", seconds=time.monotonic() - start, rows=rows),
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
