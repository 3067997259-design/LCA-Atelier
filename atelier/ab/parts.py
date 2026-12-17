"""Automatic face-part extraction for two approved offline Taozi images.

This module never reads an edit command or an earlier expression. It is calibrated
to a face crop rather than a generic character detector.
"""

import math

import numpy as np
import cv2

from .session import check
from .plates import rgb, quant, grow, shrink, ellipse, feather


def component_boxes(binary):
    n, ii, b, c = cv2.connectedComponentsWithStats(binary.astype(np.uint8))
    return [(ii == k, b[k], c[k]) for k in range(1, n) if b[k, 4] > 3]


def ranges(shape):
    yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]].astype(np.float32)
    return yy, xx


def features(im):
    ch = rgb(im).astype(np.float32)
    h, w = ch.shape[:2]
    y, x = ranges((h, w))
    r, g, b = ch.transpose(2, 0, 1)
    brown = (r - g >= -3) & (r - g < 45) & (b - g < 10) & (g - b < 35)
    dark = brown & (g < 138)
    central = (y > 0.145 * h) & (y < 0.53 * h) & (x > 0.105 * w) & (x < 0.812 * w)
    # Eyelids are the two densest dark warm lines, not the largest
    # connected component (hair and jaw often touch them).
    density = cv2.GaussianBlur((dark & central).astype(np.float32), (0, 0), w * 0.031, h * 0.022)
    maximum = cv2.dilate(density, ellipse(w * 0.049))
    py, px = np.where((density == maximum) & (density > 0.055))
    candidates = sorted([(float(density[b, a]), int(a), int(b)) for b, a in zip(py, px)], reverse=True)
    pairs = []
    for sa, xa, ya in candidates:
        for sb, xb, yb in candidates:
            d = math.hypot(xa - xb, ya - yb)
            if not (0.216 * w < xb - xa < 0.54 * w and abs(ya - yb) < 0.64 * d):
                continue
            grade = math.sqrt(sa * sb) * math.exp(-(((d / w - 0.35) / 0.24) ** 2))
            pairs.append((grade, xa, ya, xb, yb, d))
    check(pairs, "No plausible eye pair")
    confidence, xa, ya, xb, yb, d = max(pairs)
    # Work in camera coordinates. Face tilt is recorded but not imposed on
    # each eyelid; one eye may be foreshortened by the head angle.
    eyes = []
    for side, (cx, cy) in enumerate(((xa, ya), (xb, yb))):
        near = (np.abs(x - cx) < 0.39 * d) & (np.abs(y - cy) < 0.18 * d)
        candidate = cv2.morphologyEx(
            (near & dark).astype(np.uint8), cv2.MORPH_CLOSE, ellipse(max(d * 0.027, 1))
        )
        comps = component_boxes(candidate)
        count = max(comps, key=lambda a: a[1][-1] / (1.0 + np.linalg.norm(a[2] - [cx, cy]) / d * 5.0))
        ids = count[0]
        # If the far iris meets the lashes, the longest dark run supplies
        # the lid while the isolated compact depth peak below supplies the pupil.
        xx = np.nonzero(ids)[1]
        xl, xr = np.percentile(xx, [0.5, 99.5])
        orig_width = xr - xl + 1
        if orig_width < 0.38 * d:
            z = near & dark & (np.abs(y - cy) < 0.113 * d)
            xl, xr = np.percentile(x[z], [0.5, 99.5])
            ids = z
        w0 = float(np.clip(xr - xl + 1, 0.32 * d, 0.76 * d))
        mid = float((xl + xr) / 2)
        # Follow the dense ridge. Use upper quantiles, as a connected pupil
        # should not pull the fitted line down to the middle of the iris.
        samples = []
        for col in np.unique(x[ids]).astype(int):
            rows = np.where(ids[:, col])[0]
            if len(rows) > 1:
                samples.append([float(col), float(np.percentile(rows, 30)), min(9, len(rows))])
        check(len(samples) >= 5, "No robust eyelash ridge")
        ab = np.array(samples)
        t = (ab[:, 0] - mid) / w0
        coef = np.polyfit(t, ab[:, 1], 2, w=np.sqrt(ab[:, 2]))
        err = ab[:, 1] - np.polyval(coef, t)
        keep = (err < d * 0.045) & (err > -d * 0.057)
        if keep.sum() >= 6:
            coef = np.polyfit(t[keep], ab[keep, 1], 2, w=np.sqrt(ab[keep, 2]))
        coef[0] = np.clip(coef[0], -0.20 * w0, 1.45 * w0)
        coef[1] = np.clip(coef[1], -0.66 * w0, 0.66 * w0)
        ridge = np.polyval(coef, (x - mid) / w0)
        down = y - ridge
        # Detect free pupils before slicing the image by the eyelid window.
        # Otherwise a cut-through cheek contour can masquerade as a pupil.
        free = (g < 128) & (r - g >= -2) & (b - g < 11) & (r - b < 55)
        core = dark & (np.abs(x - mid) < w0 * 0.38) & (down > d * 0.050) & (down < d * 0.21)
        pupils = []
        for global_pass, selector in ((True, free), (False, core)):
            for region, box, mean in component_boxes(selector):
                if box[4] < 8 or box[3] < 3:
                    continue
                if global_pass:
                    if (
                        abs(mean[0] - mid) > 0.45 * w0
                        or not 0.042 * d < float(down[region].mean()) < 0.205 * d
                        or max(box[2:4]) > 0.135 * d
                        or box[2] * box[3] > box[4] * 2.1
                    ):
                        continue
                strength = box[4] / (
                    1
                    + ((mean[0] - mid) / (0.26 * w0)) ** 2
                    + ((down[region].mean() - 0.12 * d) / (0.085 * d)) ** 2
                )
                pupils.append((strength, float(mean[0]), float(mean[1]), int(box[4])))
            if pupils:
                break
        if pupils:
            score, px0, py0, amount = max(pupils)
        else:
            px0 = mid
            py0 = coef[2] + d * 0.106
            amount = 0
        eyes.append(
            dict(
                side=side,
                cx=mid,
                cy=float(coef[2]),
                width=w0,
                coef=coef.tolist(),
                pupil=[px0, py0],
                pupil_px=amount,
                peak=[cx, cy],
                peak_span=float(orig_width),
            )
        )
    pupild = float(np.linalg.norm(np.array(eyes[1]["pupil"]) - eyes[0]["pupil"]))
    return dict(
        inter_peak=d,
        interocular=pupild,
        confidence=confidence,
        eyes=eyes,
        shape=[h, w],
        tilt_deg=math.degrees(math.atan2(yb - ya, xb - xa)),
    )


def eye_projection(xx, yy, eye):
    s = (xx - eye["cx"]) / eye["width"]
    lid = np.polyval(eye["coef"], s)
    return s, yy - lid, lid


def labels_for(im, face):
    arr = rgb(im).astype(np.float32)
    h, w = arr.shape[:2]
    r, g, b = arr.transpose(2, 0, 1)
    y, x = ranges((h, w))
    d = face["interocular"]
    line = (g < 174) & (r - g >= -4) & (b - g < 15) & (r - g < 61)
    # Colour evidence close to the face. Hair is warmer than skin. Lock
    # strands in front of the brow; navy bow and ear stay outside the window.
    hair = ((r - g > 27) & (g > 133)) | ((b - g > 1) & (r - g > 13)) | ((b - r > 4) & (b > g))
    hair = shrink(grow(hair, 1), 1)
    mats = {}
    whole = np.zeros((h, w), bool)
    for i, e in enumerate(face["eyes"]):
        s, v, ridge = eye_projection(x, y, e)
        extent = (np.abs(s) < 0.58) & (v > -0.085 * d) & (v < d * 0.377)
        xa, ya = e["pupil"]
        radx = float(np.clip(e["width"] * 0.287, d * 0.11, d * 0.191))
        rady = d * 0.153
        iris_r = ((x - xa) / radx) ** 2 + ((y - ya) / rady) ** 2
        iris = (iris_r < 1.1) & (v > 0.032 * d) & (v < 0.334 * d) & ~hair
        compact = (np.abs(s) < 0.53) & (np.abs(v) < d * 0.105)
        lids = compact & line & ~iris
        high_white = ((r - b) < 17) & (g > 214)
        whites = (high_white | line | iris) & extent & (np.abs(s) < 0.5) & (v >= 0.018 * d) & (v < d * 0.31)
        whites = grow(shrink(grow(whites, 1), 1), 1)
        edge = extent & (v < 0.071 * d) & line
        brow = (v < -d * 0.174) & (v > -d * 0.51) & (np.abs(s) < 0.71)
        # Recover a thin, mainly horizontal brow above the detected lash.
        bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, ellipse(3))
        gx = cv2.Sobel(g, -1, 1, 0)
        gy = cv2.Sobel(g, -1, 0, 1)
        horizontal = feather(np.abs(gx) < np.abs(gy) * 0.82, 1.2) > 0.53
        brow_cand = brow & (bh > 13) & (g < 213) & (r - b < 70) & (r > b) & horizontal
        slopes = np.linspace(-0.57, 0.12, 21)
        scores = []
        for slope in slopes:
            yc = y - slope * (x - e["cx"])
            sums = np.bincount(np.clip(quant(yc[brow_cand]), 0, 255), weights=bh[brow_cand], minlength=256)
            sums = np.convolve(sums, np.ones(5), "same")
            scores.append((sums.max(), slope, sums.argmax()))
        score, slope, row = max(scores)
        arc = np.abs(y - slope * (x - e["cx"]) - row) < 0.067 * d
        brow_cand = grow(arc & brow_cand, 1) & (bh > 10) & (g < 221) & (np.abs(s) < 0.55)
        # Keep short interruptions where a darker strand crosses the eyebrow.
        brow_cand &= feather(horizontal, 0.92) > 0.31
        idx = str(i)
        mats["iris" + idx] = iris
        mats["lid" + idx] = (lids | edge) & ~iris
        mats["white" + idx] = whites & ~iris & ~(lids | edge) & ~hair
        mats["brow" + idx] = arc & brow_cand
        whole |= grow(whites | iris | lids | edge, 3)
    centers = np.array([e["pupil"] for e in face["eyes"]])
    c = centers.mean(axis=0)
    dv = centers[1] - centers[0]
    c += np.array([-dv[1], dv[0]]) * 0.73
    mouth = (
        (np.abs(x - c[0]) < d * 0.255)
        & (np.abs(y - c[1]) < d * 0.158)
        & (g < 221)
        & (r - g > 1)
        & (r - b < 62)
        & (bh > 20)
    )
    allowed = np.zeros_like(mouth)
    for region, box, mean in component_boxes(mouth):
        if box[3] < 0.09 * d and box[2] < 0.27 * d and box[2] >= box[3] * 0.5:
            allowed |= region
    mouth = allowed
    mats["mouth"] = mouth
    mats["hair"] = hair
    mats["edit_eye"] = whole & ~(hair & ~grow(mats["lid0"] | mats["lid1"], 1))
    mats["edit_brow"] = grow(mats["brow0"] | mats["brow1"], 5) & ~whole
    return mats
