"""Transfer-only, automatic registration of low-saturation pencil portraits.

Activated after sealed Q3 skips. On new *frontal* flat or ORA bases use the
pre-existing paired-lid detector of B, at its original relative scale. No
points, mirroring, loads of other sessions or edit intentions. This variant
cannot turn a skipped Q3 into a pass or supply an author decision.
"""

import cv2
import numpy as np
from PIL import Image
from .frontcheck import pin, structure
from .parts import features
from .plates import ellipse
from .session import check


def propose(im):
    check(im.size == (1024, 1024), "Expected the registered portrait frame")
    q = features(im.convert("RGB").resize((300, 300), Image.Resampling.LANCZOS))
    scale = im.width / 300
    eyes = []
    for eye in q["eyes"]:
        w = eye["width"] * scale
        x = (eye["cx"] + 0.5) * scale - 0.5
        y = (eye["cy"] + 0.5) * scale - 0.5
        eyes.append(
            dict(
                x=x,
                y=y + w * 0.31,
                lid_y=y,
                sz=w,
                w=w,
                h=w * 0.69,
                box=[int(x - w / 2), int(y - w * 0.05), int(w), int(0.82 * w)],
            )
        )
    a, b = eyes
    s = b["x"] - a["x"]
    mid = [0.5 * (a[k] + b[k]) for k in ("x", "y")]
    tilt = abs(a["y"] - b["y"]) / s
    scale_agreement = min(a["sz"], b["sz"]) / max(a["sz"], b["sz"])
    check(
        95 < s < 391
        and abs(mid[0] - 512) < 154
        and 199 < mid[1] < 728
        and scale_agreement > 0.56
        and tilt < 0.25
        and all(0.265 < c["sz"] / s < 0.764 for c in eyes),
        "Uncertain binocular pair",
    )
    frame = dict(mid=mid, sep=s, tilt=tilt, scale=scale_agreement, eyes=eyes)
    return dict(
        frame=frame,
        candidates=eyes,
        detected=pin(im, frame),
        body=structure(im, frame),
        strength=q["confidence"],
    )


def pigment_field(a, step, origin):
    """Constrain the non-colour fallback to a compact pair of ridges.

    A graphite iris is darker and less red than the lid-adjacent skin.
    Locate the broad column run below the lash, then shrink to chroma and
    luminance support. An empty or off-centre aperture remains a failure.
    """
    yy, xx = np.mgrid[: a.shape[0], : a.shape[1]].astype(np.float32)
    t = (yy - origin[1]) / step
    z = (xx - origin[0]) / step
    luma = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32)
    r, g, b = a.astype(np.int16).transpose(2, 0, 1)
    neutral = (r - g < 16) & (g - b < 28) & (b - r < 14)
    grain = cv2.GaussianBlur(luma, (0, 0), 0.011 * step)
    response = neutral & (luma < 227) & (grain < 224)
    accepted = np.zeros(luma.shape, np.uint8)
    for cx in (-0.5, 0.5):
        local = (np.abs(z - cx) < 0.266) & (t > -0.29) & (t < 0.37)
        # The darkest broad horizontal ridge in the upper part of the eye.
        light = np.clip((166 - luma) / 87, 0, 1)
        profile = (light * local).sum(axis=1)
        profile[np.abs(t[:, 0] + 0.138) > 0.145] = 0
        peak = int(np.argmax(profile))
        check(profile[peak] > 0.06 * step, "Missing eyelid")
        under = local & (yy > peak + step * 0.047) & (yy < peak + step * 0.47)
        support = under & response
        cleaned = cv2.morphologyEx(support.astype(np.uint8), cv2.MORPH_CLOSE, ellipse(0.018 * step))
        vert = np.sum(cleaned, axis=0)
        cols = np.flatnonzero(vert > step * 0.09)
        check(len(cols) > 0.092 * step, "No neutral iris supported")
        px = float(np.average(cols, weights=vert[cols] ** 2))
        use = cleaned.astype(bool) & (np.abs(xx - px) < 0.185 * step)
        count, lab, stats, c = cv2.connectedComponentsWithStats(use.astype(np.uint8))
        check(count > 1, "No supported patch")
        idx = 1 + int(np.argmax(stats[1:, 4]))
        x, y, w, h, k = stats[idx]
        check(
            0.08 < w / step < 0.36
            and 0.109 < h / step < 0.409
            and k > step**2 * 0.02
            and abs((c[idx, 0] - origin[0]) / step - cx) < 0.147,
            "Ambiguous iris shape",
        )
        hull = cv2.convexHull(np.column_stack(np.where(lab == idx)[::-1]).astype(np.int32))
        cv2.fillConvexPoly(accepted, hull, 1)
    return cv2.dilate(accepted, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 3))) > 0


def trace_brow(luma, step, origin, center, rails, forbid):
    """Only trace faint horizontal arcs supported across multiple spans."""
    # Downweight the steeply sloping texture of falling hair, emphasize
    # thin, low-contrast pencil streaks running along the forehead.
    blur = cv2.GaussianBlur(luma.astype(np.float32), (0, 0), 1.12)
    hi = np.maximum(cv2.GaussianBlur(blur, (1, 25), 0, 4.3) - blur, 0.0)
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1)
    mask = abs(gy) > abs(gx) * 1.3
    target = np.minimum(hi / 13.0, 1.0) * (0.22 + 0.78 * mask) * ~rails * ~forbid
    z = cv2.GaussianBlur(target, (7, 5), 1.55)
    ox, oy = origin + np.array(center) * step
    u = np.linspace(-0.25, 0.25, 93)
    direction = -1.0 if center[0] < 0 else 1.0
    # A three parameter curve in normalised head units, fitted to the
    # strongest supported segments rather than to any named subject.
    bx = np.rint(ox + step * u).astype(int)
    h, d, k = np.meshgrid(
        np.linspace(0.31, 0.62, 35), np.linspace(-0.265, 0.25, 19), np.linspace(0.0, 1.38, 9)
    )
    by = oy + step * (-h.reshape(-1, 1) + d.reshape(-1, 1) * u * direction + k.reshape(-1, 1) * u * u)
    by = np.rint(by).astype(int)
    score = z[by, bx]
    grade = score.mean(axis=1) + 0.34 * np.minimum(score[:, :42].mean(axis=1), score[:, 49:].mean(axis=1))
    j = grade.argmax()
    path = by[j]
    support = score[j] > 0.152
    keep = np.zeros_like(luma)
    if support.sum() > 24 and grade[j] > 0.107:
        keep[path[support], bx[support]] = 1
        keep = cv2.dilate(keep, ellipse(0.025 * step))
    return (keep > 0) & ~rails & ~forbid
