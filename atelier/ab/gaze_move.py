"""Post-trial gaze by occlusion. No new inference, no new landmarks.

A mobile iris and the upper lid have different travel. At the lower lid
the iris is cropped rather than stretching the entire eye out of its socket.
"""

from pathlib import Path
import time
import shutil
import sys

import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .focus import HOME, subjects, panel, matrix
from .session import check, read, utc, save, digest, seal, scoped
from .plates import rgb, rgba, changes, pixel_sha
from .gaze_fit import base_axes, extract, blur, gray, line1, soften, X0, Y0, S, X, Y, H, W, U, V


def remap(arr, mx, my):
    return cv2.remap(arr, np.float32(mx), np.float32(my), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT101)


def blend(a, b, t):
    return a + (b - a) * np.expand_dims(t, 2)


def frame(e):
    iris, lash = e["iris"], e["lash"]
    x = iris["x"]
    a, b = lash["medial"], lash["temporal"]
    lid = np.float32(lash["centre"])
    lip = np.float32(lash["bottom"])
    where = round(x)
    top = lid[where]
    floor = lip[where]
    gap = floor - top
    offset = X - x
    u = offset / np.where(offset < 0, float(x - a), float(b - x))
    c = lid.reshape(1, -1)
    w = np.float32(lash["width"])[None, :]
    return iris, x, u, c, w, lip[None, :], top, floor, gap


def faceskin(a, e):
    # Estimate the paper and flesh tone at the nose bridge on the very same
    # drawing. Paint has a little fine structure, so take high frequencies
    # from nearby clean skin instead of inventing noise or enlarging ink.
    r, g, b = a.transpose(2, 0, 1)
    left = (U < -0.218) & (V > -0.066) & (V < 0.439) & (r > 213) & (r - g > 5) & (g - b > 1)
    if left.sum() < 100:
        left = (U < -0.225) & (V > 0.0) & (V < 0.455) & (r > 218)
    pigment = np.percentile(a[left], 63, axis=0).astype(np.float32)
    h = a - blur(a, 1.2)
    if left.sum() >= 200:
        sigma = np.clip(np.std(h[left]), 0.27, 4.55)
    else:
        sigma = 0.9
    # Offset but do not reflect the source drawing. Only high-frequency
    # variation from the bridge of the nose is tiled, never outlines.
    yp, xp = Y.astype(np.int32), X.astype(np.int32)
    clean = h[left & (abs(h).max(axis=2) < max(2.0, 2.25 * sigma))]
    if len(clean) < 1:
        clean = h[left] * 0.0
    indices = ((yp * 8461) ^ (xp * 457) ^ (xp * yp * 21)) % len(clean)
    residue = clean[indices]
    residual = blur(residue, 0.68) * 1.30 + residue * 0.18
    return pigment + residual


def respect_strands(a, e):
    """Estimate strand continuation at the edge of the blink.
    Search oriented line ridges above the lash, not vertical strokes that
    begin at the new branch. The inferred final 2 to 9 pixels are tapered.
    """
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    gy = gray(a)
    bg = blur(gy, 4.45)
    marks = soften((bg - gy - 1.8) / 26.0)
    x0 = np.arange(W, dtype=np.float32)[None, :]
    # variable position for a strand a little above the lid. Constrain it
    # by two visible bands so a horizontal crease alone can't qualify.
    slopes = np.linspace(-1.0, 1.0, 41, dtype=np.float32)[:, None, None]
    t = np.arange(-27.0, -8.0, 1.0, dtype=np.float32)[None, :, None]
    h = slopes.shape[0] * t.shape[1]

    def probe(matrix, horizontal=0):
        xx = x0 + t * slopes + horizontal
        yy = np.broadcast_to(c - 5 + t, xx.shape)
        return remap(matrix, xx.reshape(h, W), yy.reshape(h, W)).reshape(xx.shape)

    op = probe(marks)
    side = 0.5 * (probe(marks, -3.5) + probe(marks, 3.5))
    darkness = probe(gy)
    # The central ridge must be darker than its neighbours.
    edge = 0.5 * (probe(gy, -3.5) + probe(gy, 3.5)) - darkness
    tone = op * 0.52 + soften((edge - 3.0) / 24.0) * 0.60 - side * 0.59
    score = 0.37 * tone.mean(axis=1) + 0.63 * np.minimum(tone[:, :9].mean(axis=1), tone[:, 9:].mean(axis=1))
    score -= 0.06 * np.abs(slopes[:, 0, :])
    ix = score.argmax(axis=0)
    value = score.max(axis=0)
    traces = (value > 0.39) & (cv2.dilate(value[None, :], np.ones((1, 6), np.uint8))[0] == value)
    amount = np.zeros((H, W), np.float32)
    pigment = np.zeros((H, W, 3), np.float32) + 255.0
    tracks = []
    for endpoint in np.where(traces)[0]:
        i = ix[endpoint]
        orientation = slopes[i, 0, 0]
        if endpoint > cx + iris["rx"] * 0.80 and orientation > 0.55:
            continue
        term = c[0, endpoint] - 5
        ydiff = Y - term
        dist = np.abs(X - endpoint - orientation * ydiff) / np.hypot(1, orientation)
        # A direct line through a dark band can be a lash. Reject traces
        # that do not arrive close to the band.
        yq = np.arange(-12.0, -6.0, 0.5, dtype=np.float32)[:, None]
        focus = remap(marks, endpoint + orientation * yq, term + yq)
        support = float(focus.mean())
        if support < 0.21:
            continue
        val = float(value[endpoint])
        tint = np.percentile(probe_col(a, endpoint, orientation, term), 43, axis=0)
        # Keep the visible line and supply a short tapered junction.
        edge = soften((1.65 - dist) / 1.22) * soften((4.0 - ydiff) / 8.0) * soften((ydiff + 17.0) / 5.0)
        edge *= min(0.94, val + 0.08)
        pigment[edge > amount] = tint
        amount = np.maximum(amount, edge)
        tracks.append([int(endpoint), float(term), float(orientation), val, support])
    return amount, pigment, tracks


def probe_col(arr, x, slope, y):
    v = np.arange(-29.0, -8.0, 1.0, dtype=np.float32)[:, None]
    return remap(arr, x + v * slope, y + v)[:, 0, :]


def dermis(a, e, skin, relative, limit=1.0):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    stroke, pigment, tracks = respect_strands(a, e)
    # Keep eyelashes off the original locked hair wherever possible. Preserve
    # pre-existing ink from the exposed region through inverse compositing.
    exposed = soften((-relative - 6.0) / 4.0)
    prox = soften((relative + 17.0) / 4.0)
    base = blend(pigment, np.minimum(pigment, a), exposed)
    corrected = blend(skin, base, stroke * prox * limit)
    return corrected, tracks


def lower_edge(a, e, globe, lateral=0.0):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    # A few existing pencil specks under the lower lash are part of the
    # identity. Recover them inside the edge instead of bleaching them.
    span = abs((X - cx) / iris["rx"])
    end = floor - 1.6 - 5.5 * span**2 - 4.0 * span**6
    inside = soften((1.43 - span) / 0.39)
    cr = gray(a)
    ridge = np.minimum(1.0, np.maximum(0.0, (blur(cr, 1.65) - cr - 3.0) / 22.0))
    speck = ridge * soften((Y - end + 4.4) / 2.8)
    # A thin dampened contact, sampled from each parent's iris outline.
    darkness = gray(a)
    v = Y - floor
    test = (abs(v) < 7) & (abs(span) < 0.7)
    depth = np.clip((209 - np.percentile(darkness[test], 11)) / 78, 0.16, 0.72)
    lost = soften((Y - end + 2.0) / 2.0) * soften((end + 1.4 - Y) / 1.25) * inside
    tint = globe - np.float32([57, 58, 50])[None, None, :] * (lost * depth)[:, :, None]
    rendered = blend(tint, np.minimum(a, tint), speck)
    # Fade towards bare paper in the medial canthus instead of chopping
    # the iris straight through.
    outer = soften((line - Y + 1.3) / 2.9)
    foot = inside * soften((end - Y + 1.9) / 2.55) + (1.0 - inside) * outer
    if abs(lateral) > 0.0001:
        # Old circular rim must not survive behind a moving pupil. Keep
        # only lower hatching on the skin side of the opening.
        clearance = soften((1.265 - span) / 0.16)
        uv = np.abs((X - cx - lateral * S) / iris["rx"])
        old = soften((1.20 - span) / 0.16)
        drift = np.maximum(old, soften((1.12 - uv) / 0.23))
        border = floor - 2.4 - 4.2 * span**2 - 2.5 * span**4
        f = soften((border + 1.75 - Y) / 2.7)
        fade = soften((Y - border + 3.0) / 2.0)
        erase = soften((floor + 8.0 - Y) / 5.0) * clearance
        tissue = faceskin(a, e)
        restored = blend(tissue, a, soften((Y - floor - 1.5) / 5.0))
        contact = np.exp(-(((border - Y) / 1.33) ** 2)) * (0.5 + depth) * soften((1.2 - uv) / 0.48)
        iris = globe - np.float32([42.0, 52.0, 47.0]) * contact[:, :, None]
        under = blend(iris, restored, 1.0 - f)
        rendered = blend(rendered, under, drift)
        foot = np.maximum(foot, erase * fade)
    return rendered, foot


def draw_gaze(a, e, amount=1.0, lateral=0.0):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    toned = faceskin(a, e)
    # Close from above. Preserve temporal anchors and let the short medial
    # line end cleanly. A single smooth arch avoids stretching the crease.
    z = e["lash"]
    i, j = z["medial"], z["temporal"]
    advance = gap * 0.383 * amount
    travel = gap * np.clip(0.797 - float((e["pupil"]["y"] - top) / gap), 0.225, 0.371) * amount
    bottom = c[0, j]
    ht = float(top + advance)
    v = (X - cx) / float(j - cx)
    # Let the tail touch its original corner. The tip itself stays thin.
    goal = ht + (0.033 * gap) * v + (bottom - ht - 0.033 * gap) * v * v
    moved = 0.24 * c + 0.76 * goal
    moved = np.float32(line1(moved[0], 3.3))[None, :] + np.zeros_like(X)
    outer = soften((1.02 - u) / 0.41)
    closure = (moved - c) * outer * min(1.0, amount**0.5)
    moved = c + closure
    threshold = Y - moved
    support = soften((X - i + 10) / 9.0) * soften((j + 2 - X) / 7.0)
    yrest = Y - c
    # A diffuse contact shadow sits over the mobile lid.
    cast = np.exp(-(((threshold + 5.0) / 12.0) ** 2))
    tint = np.exp(-(((yrest + 3.0) / 10.0) ** 2))
    skin = (
        toned
        - cast[:, :, None] * np.float32([7.0, 12.0, 11.0])
        - tint[:, :, None] * np.float32([3.0, 7.0, 6.0])
    )
    horizontal = soften((1.0 - u) / 0.355)
    shift = travel * horizontal
    # Project the sight shift in front of the lower lid. Compress the axis
    # heading away from the viewer, and keep the eye corners separate.
    strength = soften((1.76 - np.abs((X - cx) / iris["rx"])) / 0.6) * horizontal
    pupil = e["pupil"]
    qx = X + 1.52 * horizontal + 0.067 * (X - cx) * strength
    qy = Y - shift + 0.084 * (Y - shift - pupil["y"]) * strength
    # Avoid wrapping a dark seam from above the source lash.
    # Fit a continuous vertical map that grazes the eyelid at its top.
    # Free pixels may still move relative to the lid farther down.
    linear = Y - closure
    ease = soften((threshold - 1.0) / (0.32 * gap))
    lower = linear + (qy - linear) * ease * soften((0.85 - abs(u)) / 0.49)
    iris_t = remap(a, qx, lower)
    # Keep the far side of the eye open as the upper eyelid falls.
    overhang = soften((cx - X - iris["rx"] + 1.0) / 5.0)
    eye_white = toned + np.float32([1, 5, 8])
    iris_t = blend(iris_t, eye_white, overhang * soften((threshold - 3.0) / 4.0))
    if abs(lateral) > 0.0001:
        # At a reading distance both pupils slide the same way in image
        # coordinates. Isolate the iris so the lid and lashes remain fixed.
        glance = S * lateral
        relx = qx - glance
        # Reproject the iris rigidly. Compress its vertical radius slightly
        # for downward tilt but keep the glints and the pupil together.
        pupil_y = float(pupil["y"])
        target_y = pupil_y + travel
        projected = (Y - target_y) * 1.022 + pupil_y
        dy = projected - iris["y"]
        t = (relx - cx - iris["lean"] * dy) / iris["rx"]
        r = np.hypot(t, dy / iris["ry"])
        loc = remap(a, relx, projected)
        cover = soften((1.114 - r) / 0.135)
        sclera = eye_white - np.float32([21, 24, 26]) * np.exp(-(((threshold - 2) / 12.0) ** 2))[:, :, None]
        replace = blend(sclera, loc, cover)
        source = np.abs((qx - cx - iris["lean"] * dy) / iris["rx"])
        patch = soften((1.51 - np.minimum(source, np.abs(t))) / 0.34)
        matching = soften((threshold - 1.25) / 5.5)
        iris_t = blend(iris_t, replace, patch * matching)
        occlusion = np.exp(-(((threshold - 4.0) / (gap * 0.127)) ** 2))
        iris_t -= np.float32([33.0, 27.0, 24.0]) * (occlusion * soften((0.96 - abs(u)) / 0.23))[:, :, None]
    # Do not feed any original bangs through the sclera.
    ysrc = Y - closure + 0.16 * threshold
    piece = remap(a, X, ysrc)
    cover = soften((threshold + 1.43 * w + 2.0) / 3.8) * soften((w + 1.0 - threshold) / 2.7)
    cover *= soften((X - i + 2.0) / 13.0)
    gy = gray(a)
    # The old lash and shallow crease can touch. When there is a clear
    # paper gap, use its lightest point as the start of the edit.
    pts = np.arange(6, 19, dtype=np.float32)[:, None]
    sample = remap(gy, np.broadcast_to(X[0], (len(pts), W)), c - pts)
    best = (sample - 1.2 * abs(pts - 13)).argmax(axis=0)
    extra = line1(pts[best, 0], 1.75)[None, :]
    fringe = soften((yrest + extra + 1.1) / 3.1)
    # Leave the original corners alone when the estimated displacement
    # is too small to alter the penwork.
    support *= soften((j + 2 - X) / 13.0)
    skin, tracks = dermis(a, e, skin, yrest)
    iris_t, foot = lower_edge(a, e, iris_t, lateral)
    globe = blend(skin, iris_t, soften((threshold - 1.0) / 3.0) * soften((X - i + 2) / 13.0))
    lashed = blend(globe, piece, cover)
    cap = fringe * foot * support
    return (
        lashed,
        cap,
        dict(
            aperture=float(gap),
            lid=float(advance),
            lateral=float(lateral),
            strands=tracks,
            pupil=float(travel),
            centre_x=float(cx),
            position=e["pupil"],
        ),
    )


def project(before, stats, fit, fn, amount):
    from .edge_lock import outer_line, pos

    base = rgb(before)
    h, w = base.shape[:2]
    patch = np.zeros_like(base, dtype=np.float32)
    alpha = np.zeros((h, w), np.float32)
    reports = []
    for i, eye in enumerate(fit):
        a = extract(before, stats, i)
        out, m, q = fn(a, dict(eye, image_direction=-1 if i == 0 else 1), amount)
        cx, cy, side, scale = base_axes(stats, i)
        rx = round(0.47 * stats["distance"])
        x0 = max(0, int(cx - rx))
        x1 = min(w, int(cx + rx + 1))
        y0 = max(0, int(cy - rx))
        y1 = min(h, int(cy + rx + 1.4 * rx))
        yp, xp = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        xx = (xp - cx) * side / scale + X0
        yy = (yp - cy) / scale + Y0

        def sample(arr):
            return cv2.remap(arr, xx, yy, cv2.INTER_CUBIC)

        sl = np.s_[y0:y1, x0:x1]
        cap = np.clip(sample(m), 0, 1)
        # Cubic interpolation of a partially transparent patch can otherwise
        # leak a dark row from just outside the patch edges.
        cap *= soften((np.minimum(xx, W - 1 - xx) - 2.0) / 4.0) * soften(
            (np.minimum(yy, H - 1 - yy) - 2.0) / 4.0
        )
        wall = outer_line(a, eye)
        q["wall"] = wall
        if wall["present"]:
            gap = pos(wall, yy) - xx
            cap *= soften((gap - 1.15) / 1.22)
            check(not ((cap > 0) & (gap < 1.15)).any(), "Eye crosses the face edge")
        check(not np.any((cap > 0.01) & (alpha[sl] > 0.01)), "Eyes overlap")
        patch[sl] = np.where((cap > 0.0)[:, :, None], sample(out), patch[sl])
        alpha[sl] = np.maximum(cap, alpha[sl])
        reports.append(dict(side=i, scale=float(scale), evidence=q))
    layer = rgba(patch, alpha * 255)
    out = Image.alpha_composite(before.convert("RGBA"), layer)
    return out, layer, reports


def prepare(fit_version="act-fit-02"):
    measures = HOME / fit_version
    verify(measures)
    rows = read(measures / "data.json")["rows"]
    for k, path, stats in subjects():
        check(rows[k]["digest"] == digest(path), "Eye references drifted")
        yield k, Image.open(path).convert("RGBA"), stats, rows[k]["fit"]


def archive_source(root, *files):
    for file in files:
        p = Path(file)
        if not p.is_absolute():
            p = Path(__file__).with_name(file)
        shutil.copyfile(p, root / p.name)


def test(tag, amount=1.0, move=draw_gaze, offset=0.0):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    archive_source(out, __file__, "gaze_fit.py", "focus.py", "edge_lock.py", "reading.py")
    tiles = {}
    results = {}
    for k, im, s, fit in prepare():
        edit, layer, data = project(im, s, fit, move, amount)
        changed = changes(edit, im)
        results[k] = dict(
            data=data, changed=int(changed.sum()), initial=pixel_sha(im), edited=pixel_sha(edit)
        )
        tiles[k] = panel(edit, s)
        layer.crop(layer.getbbox()).save(out / (k + "-patch.png"))
        results[k]["bounds"] = layer.getbbox()
    matrix(tiles).save(out / "board.png")
    save(
        out / "result.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=results,
            amount=amount,
            note="exploration after scoring, unscored, no additional sampling",
            offset=offset,
        ),
    )
    seal(out)


if __name__ == "__main__":
    test(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
