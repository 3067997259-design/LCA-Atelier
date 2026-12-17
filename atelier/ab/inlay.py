"""Unscored B ablation after seeing the first reads.

Rigid iris colour cut-outs over an extrapolated white, with a separate
motion field for opening a lid. Detect and register visible parts in each
existing 300-pixel drawing; never read historical corrections or a sampled
image. All coordinates come from measured lids and pupils.
"""

import shutil
import time
import sys

import cv2
import numpy as np
from PIL import Image

from .archive import load
from .motion import allowed, inverse, determinant, smooth
from .plates import (
    quant,
    rgba,
    rgb,
    changes,
    grow,
    shrink,
    soften_inner,
    feather,
    save_ora,
    diff_plate,
    pixel_sha,
    combine,
)
from .parts import ranges, eye_projection
from .replay import reopen
from .session import WORK, check, save, seal, scoped, utc


def move(a, x, y, order=cv2.INTER_CUBIC):
    return cv2.remap(a, x.astype(np.float32), y.astype(np.float32), order, borderMode=cv2.BORDER_REFLECT101)


def mix(a, b, v):
    a = np.asarray(a, np.float32)
    return a + (np.asarray(b, np.float32) - a) * np.clip(v, 0, 1)[:, :, None]


def biggest(k, x, y, r):
    """Select the component supported by a pupil neighbourhood, not remote ink."""
    n, cc, boxes, c = cv2.connectedComponentsWithStats(k.astype(np.uint8))
    scores = []
    for i in range(1, n):
        if boxes[i, 4] < 2:
            continue
        d = (c[i][0] - x) ** 2 + (c[i][1] - y) ** 2
        scores.append((boxes[i, 4] / (1.0 + d / (r * r)), i))
    check(scores, "No on-image colour support")
    return cc == max(scores)[1]


def windowed(shape, e):
    y, x = ranges(shape)
    s, t, _limit = eye_projection(x, y, e)
    px, py = e["pupil"]
    return x, y, x - px, y - py, s, t


def soften(z, a, b):
    return smooth((z - a) / (b - a))


def surface(arr, face, masks, i):
    e = face["eyes"][i]
    d = face["interocular"]
    x, y, dx, dy, s, t = windowed(arr.shape[:2], e)
    r, g, b = arr.astype(np.float32).transpose(2, 0, 1)
    px, py = e["pupil"]
    # The source appears in perspective. The two inclinations are different.
    mass = masks[f"iris{i}"]
    lid = masks[f"lid{i}"]
    white = masks[f"white{i}"]
    side = bool(i == 0)
    far = (d / e["width"] < 1.60) and side
    colors = ((g < 211) | ((b < 208) & (r - b > 25))) & (g - b >= -9)
    cand = mass & colors & ~lid
    core = biggest(grow(cand, 1), px, py, 0.17 * d)
    cov = np.cov(np.vstack([dx[core], dy[core]]))
    skew = np.clip(cov[0, 1] / cov[1, 1], -0.6, 0.78)
    ax = dx - skew * dy
    u = ax - core_val(ax, cand & core)
    # Radii from the observable width and the lid/pupil separation.
    halfwidth = max(0.086 * d, 0.5 * np.diff(np.percentile(u[cand & core], [2, 98]))[0])
    halfheight = max(0.095 * d, 0.5 * np.diff(np.percentile(dy[cand & core], [2, 98]))[0])
    return dict(
        center=(px, py),
        skew=skew,
        u=u,
        dx=dx,
        dy=dy,
        s=s,
        t=t,
        x=x,
        y=y,
        mass=mass,
        core=core,
        lid=lid,
        white=white,
        width=halfwidth,
        height=halfheight,
        far=far,
    )


def core_val(f, z):
    return float(np.median(f[z]))


def envelope(a, face, m, i, surf):
    """Estimate the aperture occupied by the visible sclera or iris, never
    the whole eye silhouette. Exclude the upper lid; preserve its overlap."""
    r, g, b = a.astype(np.float32).transpose(2, 0, 1)
    d = face["interocular"]
    x, y, dx, dy, u, s, t, core, lid, white = [
        surf[k] for k in ("x", "y", "dx", "dy", "u", "s", "t", "core", "lid", "white")
    ]
    px, py = surf["center"]
    far = surf["far"]
    h, w = g.shape
    rx = surf["width"]
    ry = surf["height"]
    # Differences in skin chroma give more separation than a single
    # threshold on the light side of the iris.
    paper = (r - b < 18.5) & (r - g < 16.0) & (g > 205.0)
    inside = ((g < 218.0) | (r - b > 37.0) | ((g < 226.0) & (r - g > 24))) & ((g - b) > -7)
    bounds = (abs(s) < 0.538) & (t < d * 0.38) & (t > 0.016 * d)
    iris_gate = np.hypot(u / (rx * 1.37), dy / (ry * 1.42)) < 1.18
    support = core & iris_gate & inside & bounds & ~lid
    support = biggest(shrink(grow(support, 2), 2), px, py, rx)
    clean = grow(m["hair"], 1) & ~grow(core, 4)
    corner = white & paper & bounds & ~clean
    if far:
        # At very oblique angles the visible eye is considerably narrower,
        # and the neighbouring hair is darker than the pupil.
        support &= np.hypot((dx - 0.64 * dy) / (rx * 1.13), dy / (ry * 1.35)) < 1.11
        corner &= (dx > -0.158 * d) & (dx < 0.18 * d)
    ocular = grow(white | core, 2) & ~clean & paper & bounds
    aperture = biggest(shrink(grow(corner | support | ocular, 2), 2), px, py, rx)
    # A one-pixel draft line is not a lower lid. Fit the visible bottom
    # from the actual run of sclera and iris colours in each column.
    filled = aperture & ~lid
    if far:
        filled &= (dx > -0.167 * d) & (dx < 0.179 * d)
        filled &= (dy - dx * 0.55 > -0.091 * d) & (dy - dx * 0.54 < 0.143 * d)
    xx = np.arange(w)

    def column(mask):
        has = mask.any(axis=0)
        left = np.argmax(mask, axis=0)
        right = h - np.argmax(mask[::-1], axis=0) - 1
        return left, right, has

    def smooth_curve(good, v, sigma):
        enough = good.sum()
        check(enough > 3, "Weak aperture evidence")
        interp = np.interp(xx, xx[good], v[good]).astype(np.float32)
        return cv2.GaussianBlur(interp[None, :], (0, 0), sigma)[0]

    top0, bot0, in0 = column(filled)
    top = smooth_curve(in0, top0, 0.89)
    bottom = smooth_curve(in0, bot0, 1.68)
    valid = (xx >= xx[in0][0]) & (xx <= xx[in0][-1])
    if not far:
        _, last, present = column(lid)
        reliable = present & in0 & (last < bottom - 1) & (last > top - 0.154 * d)
        # The warm half-shade on the sclera may escape the "paper"
        # threshold. Use the underside of the eyelash in those columns.
        ridge = smooth_curve(reliable, last, 1.36)
        interior = (xx > xx[in0][0] + d * 0.04) & (xx < xx[in0][-1] - d * 0.076)
        top = np.where(interior, np.minimum(ridge + 0.85, top), top)
    upper = soften(y - top[None, :], -0.94, 0.48)
    lower = 1.0 - soften(y - bottom[None, :], -0.95, 0.83)
    clip = soften(np.minimum(x - xx[valid][0], xx[valid][-1] - x), -0.31, 1.1)
    eye = upper * lower * clip * (~lid) * valid[None, :]
    # Cool, pale half-tone under the upper eyelid can land in the
    # hair class. Let the continuous lid span override it only inside
    # the aperture. Hair silhouettes still obey the global safety cap.
    shaded = (
        (g > 168)
        & (r - g < 17)
        & (np.abs(r - b) < 24)
        & (y - top[None, :] < 0.116 * d)
        & (np.abs(s) < 0.447)
    )
    editable = eye * (~clean | shaded)
    # Sub-pixel trim at exposed boundaries. Only a thin transition is needed.
    eye = feather(editable, 0.445)
    zone = support & ~lid & valid[None, :]
    acc = np.uint8(zone) * 255
    regions, _ = cv2.findContours(acc, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = np.zeros_like(acc)
    for contour in regions:
        cv2.drawContours(out, [cv2.convexHull(contour)], 0, 255, cv2.FILLED)
    tint_mask = (out > 0) & ~lid
    tint_mask &= np.hypot((u) / (1.33 * rx), (dy) / (1.38 * ry)) < 1.1
    if far:
        tint_mask &= np.abs(dx - 0.64 * dy) < 1.02 * rx
    iris = feather(tint_mask, 0.52)
    # Ignore clipped bottom strokes when replacing the coloured iris.
    paint = iris * (1.0 - smooth((g - 231.0) / 23.0) * paper * 0.7)
    return eye, paint, top[None, :], bottom[None, :], zone


def motion(a, face, masks, action, i, cap, surf, amp):
    x, y, dx, dy, s, t, far = [surf[k] for k in ("x", "y", "dx", "dy", "s", "t", "far")]
    d = face["interocular"]
    glance = action == "glance"
    u, v = s * 1.0, t / d
    # Lift the upper lid as a single arc. Taper into the skin only near
    # the existing mouth, cheek and bangs. Don't translate it with the pupil.
    extent = 0.74 if not far else 0.39
    focus = np.abs(u if not far else dx / d)
    travel = soften(extent - focus, 0.0, 0.294)
    if far:
        travel *= 0.66
    height = soften(v, -0.21, -0.06) * (1 - soften(v, 0.054, 0.29))
    signed = (-0.067 if glance else 0.021) * d * amp
    y_lid = height * travel * signed
    y_lid *= soften_inner(cap, d * 0.112)
    # A brow is often behind a lock. Transfer only in the central region
    # of the allowed brow where it is continuously visible.
    x_brow = np.zeros_like(x)
    y_brow = np.zeros_like(y)
    if not glance:
        brow = masks["brow" + str(i)]
        dist = cv2.distanceTransform(cap.astype(np.uint8), cv2.DIST_L2, 5)
        if brow.sum() > 8:
            ys, xs = np.where(brow)
            # Positive motion lowers the inner end for both sides.
            sign = 1 if i == 0 else -1
            across = (x - xs.mean()) * sign
            plane = np.exp(-(((across - 0.115 * d) / (0.149 * d)) ** 2))
            outboard = np.exp(-(((across + 0.081 * d) / (0.15 * d)) ** 2))
            activation = feather(grow(brow, round(0.087 * d)), 0.038 * d) * smooth(dist / (0.096 * d))
            activation *= soften(-v, 0.085, 0.22)
            # A tapered arc with fixed ends. Estimate actual visible width,
            # so a tiny piece of brow behind bangs cannot bend the fringe.
            span = np.clip((xs.max() - xs.min()) / (0.287 * d), 0.12, 1.0)
            y_brow = activation * d * (0.018 * plane - 0.006 * outboard) * amp * span
            x_brow = activation * d * 0.005 * sign * amp * span * plane
    return x_brow, y_brow + y_lid


def reconstruct(a, eye, iris, surf, top, bottom, zone, glance, amp, i, d):
    x, y, dx, dy, s, t, rx, ry, far = [
        surf[k] for k in ("x", "y", "dx", "dy", "s", "t", "width", "height", "far")
    ]
    # Lateral translation is measured in iris-width units so the two eyes
    # can converge in perspective. Movement in depth is under the top lid.
    run = (0.535 if glance else -0.616) * rx * amp
    lift = (-0.322 if glance else 0.438) * ry * amp
    if far:
        run = 0.248 * rx * amp
        lift = -0.081 * ry * amp
    # Reconstruct the sliver of newly visible sclera as the luminance of
    # that same eye. Upper-edge occlusion and the cheek remain in place.
    blue_shadow = np.float32([218, 214, 223])
    alabaster = np.float32([255, 254, 251])
    alpha = soften(y - top, 0.55, 0.068 * d)
    white = mix(blue_shadow, alabaster, alpha)
    white = mix(white, [251, 245, 238], soften(y - bottom, -0.058 * d, 0.0) * 0.47)
    white_area = grow(iris > 0.36, 3)
    erase = white_area.astype(np.float32) * eye
    under = mix(a, white, erase)
    # The iris is clipped by the physical lower lid. Opening it may reveal
    # a small white sliver, while looking down clips the lower iris further.
    from .iris_paint import iris_chip

    patch, target, desc = iris_chip(a, surf, zone, run, lift)
    target *= eye
    out = mix(under, patch, target)
    if far:
        # In the shadow of overlapping hair, retain all of the old iris
        # silhouette. Only its interior admits evidence for a gaze change.
        inner = soften_inner(iris > 0.4, rx * 0.32)
        cut = np.zeros_like(eye)
        keep = iris > 0.32
        cut[keep] = inner[keep]
        tone = move(a, x - run, y - lift)
        original = mix(a, tone, cut * eye)
        # Preserve the hair-edge contour, allow the iris interior and
        # bottom light to move as the pupil climbs behind that contour.
        visible = soften_inner(eye > 0.37, 0.16 * rx)
        out = mix(original, out, visible * 0.86)
    return out, under, target, dict(dx=float(run), dy=float(lift), profile=desc)


def compose(crop, g, mats, action, cap, amp):
    a = rgb(crop)
    d = g["interocular"]
    y, x = ranges(a.shape[:2])
    whole = a.astype(np.float32)
    cover = Image.fromarray(a).convert("RGBA")
    before = a.copy()
    covered = np.zeros_like(cap)
    vx, vy = np.zeros_like(x), np.zeros_like(y)
    data = []
    for i in [0, 1]:
        surf = surface(a, g, mats, i)
        eye, iris, high, low, zone = envelope(a, g, mats, i, surf)
        eye *= cap
        check(not ((eye > 0.1) & covered).any(), "Dependence between eyes")
        covered |= eye > 0.1
        paint, sclera, transfer, measures = reconstruct(
            a, eye, iris, surf, high, low, zone, action == "glance", amp, i, d
        )
        moved = eye > 0.0001
        whole[moved] = paint[moved]
        before[moved] = quant(sclera)[moved]
        cover.alpha_composite(rgba((60, 179, 169), 164 * eye))
        cover.alpha_composite(rgba((171, 29, 69), 138 * iris))
        cover.alpha_composite(rgba((252, 228, 84), 133 * transfer))
        dx, dy = motion(a, g, mats, action, i, cap, surf, amp)
        vx += dx
        vy += dy
        data.append(
            dict(
                visible=int(moved.sum()),
                iris_support=int((iris > 0.5).sum()),
                shift=measures,
                halfwidth=float(surf["width"]),
                halfheight=float(surf["height"]),
                angle=float(surf["skew"]),
            )
        )
    mx, my = inverse(vx, vy)
    j = determinant(mx, my)
    # Keep the CPU controls including failed alternatives, but do not export
    # folded or highly stretched solutions as complete actions.
    raster = quant(whole)
    res = move(raster, mx, my)
    delta = combine(crop, Image.fromarray(res), cap * 255)
    changed = changes(crop, delta)
    check(not (changed & ~cap).any() and not (changed & mats["mouth"]).any(), "Escaped scope")
    meta = dict(
        eyes=data,
        amp=amp,
        min_j=float(j.min()),
        max_j=float(j.max()),
        extreme=int(((j < 0.20) | (j > 5.0)).sum()),
        changed=int(changed.sum()),
        outside=0,
        mouth=0,
    )
    return (
        delta,
        {
            "areas": cover,
            "exposed": Image.fromarray(before),
            "iris": Image.fromarray(raster),
            "map": Image.fromarray(quant(128 + 66 * np.clip(np.log(j), -2, 2))),
        },
        meta,
    )


def run(name, thorough=False):
    d = scoped(WORK / "exploration", name)
    d.mkdir(parents=True)
    t = time.monotonic()
    check(not (WORK / "held").exists(), "Write study before looking at held-out references")
    shutil.copyfile(__file__, d / "source.py")
    from pathlib import Path

    shutil.copyfile(Path(__file__).with_name("iris_paint.py"), d / "iris_paint.py")
    rows = {}
    for action, stem in [("glance", "desk"), ("think", "front")]:
        base, crop, parent, g, mats = load(stem)
        x, y, w, h = parent["roi"]
        cap = allowed(crop, g, mats, action)
        scope = WORK / "edits-v3" / (action + "-layers") / "cap.png"
        check(np.array_equal(cap, np.asarray(Image.open(scope)) > 0), "Changed edit allowance")
        for key, amp in [("low", 0.75), ("mid", 1.0), ("high", 1.23)] if thorough else [("mid", 1.0)]:
            tag = action + "-" + key
            delta, bundle, info = compose(crop, g, mats, action, cap, amp)
            for label, im in bundle.items():
                im.save(d / (tag + "-" + label + ".png"))
            delta.save(d / (tag + "-crop.png"))
            diff_plate(crop, delta, 3.0).save(d / (tag + "-delta.png"))
            if thorough:
                overlay = Image.new("RGBA", base.size)
                overlay.paste(rgba(rgb(delta), cap * 255), (x, y))
                out = save_ora(d, tag, [("parent", base), ("requested edit", overlay)])
                a, _, z = reopen(d / (tag + ".ora"))
                check(pixel_sha(base) == pixel_sha(a) and pixel_sha(out) == pixel_sha(z), "Undo mismatch")
            rows[tag] = info
    save(
        d / "report.json",
        dict(
            at=utc(),
            posthoc=True,
            model_calls=0,
            source="parent package, local field operations",
            eligibility="calibration only, never substitute in primary scores",
            elapsed=time.monotonic() - t,
            replays=thorough,
            rows=rows,
        ),
    )
    seal(d)
    print(name, [(k, r["changed"], r["extreme"]) for k, r in rows.items()])


if __name__ == "__main__":
    run(sys.argv[1], "full" in sys.argv[2:])
