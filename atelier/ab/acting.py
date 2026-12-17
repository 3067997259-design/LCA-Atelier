"""Guide a local change on a known expression surface, in normalised eye space.

No sampling or access to either the other arm or previous variants. Content
outside the mapped aperture stays the parent's. This is an explicit deformation
and tonal proposal for the model, saved separately from its actual result.
"""

from pathlib import Path
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from .session import WORK, save, seal, check, utc
from .facemap import STEP, scale_xy, register, provisional, face_parts, native
from .plates import quant, combine, changes, feather, grow, shrink, soften_inner, diff_plate


def blend(a, b, amount):
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    v = np.asarray(amount, dtype=np.float32)
    return a + (b - a) * np.clip(v, 0.0, 1.0)[:, :, None]


def well(t):
    a = np.clip(t, 0.0, 1.0)
    return a * a * (3.0 - 2.0 * a)


def estimate_skin(a, m):
    """Use the local cheek colour, suppressing dark ink and paper holes."""
    skin = m["skin"] & ~(m["window0"] | m["window1"])
    r, g, b = a.astype(np.int16).transpose(2, 0, 1)
    clean = skin & (r - g > 2) & (r > 160) & (g > 161) & (r - b < 90)
    check(clean.sum() > 32, "Skin colour unknown")
    w = feather(clean, 22)
    s = cv2.GaussianBlur(a.astype(np.float32) * clean[:, :, None], (0, 0), 22)
    tone = np.median(a[clean], axis=0)
    return blend(
        np.broadcast_to(tone, a.shape), s / np.maximum(w[:, :, None], 0.001), np.clip(w * 3.0, 0.0, 1.0)
    )


def limits(m, which):
    eyes = m["area0"] | m["area1"]
    if which == "eyes":
        allowed = eyes & ~m["mouth"]
    elif which == "relief":
        cheeks = m["cheek0"] | m["cheek1"]
        brow = grow(m["brow0"] | m["brow1"], 12) & ~m["rails"]
        allowed = m["erase0"] | m["erase1"] | brow | cheeks | m["mouth"]
    else:
        raise ValueError("Undefined action")
    return allowed & ~grow(m["gold"], 5)


def art_anchor(a, m, i):
    """Use actual pigment or a warm graphite under missing colour."""
    sample = a[grow(m["lid" + str(i)], 1)]
    if len(sample) < 25:
        return np.array([65, 53, 61], np.float32)
    return np.clip(np.percentile(sample, 16, axis=0), 30, 100).astype(np.float32)


def iris_wash(a, iris, eye, x, y, scale=1.0, offset=(0.0, 0.0)):
    """Provide a pupil only for flat pigment. Preserve existing contrast otherwise."""
    u = (x - eye["cx"]) / eye["rx"]
    v = (y - eye["cy"]) / eye["ry"]
    radius = np.hypot(u, v)
    interior = (radius < 0.63) & iris
    if interior.sum() < 50:
        return a, False
    original = cv2.cvtColor(quant(a), cv2.COLOR_RGB2GRAY)[interior]
    contrast = np.percentile(original, 95) - np.percentile(original, 7)
    if contrast > 27:
        return a, False
    support = soften_inner(iris, 4)
    fade = well((v + 0.02) / 1.1)
    shade = np.clip(0.36 - 0.36 * v + 0.17 * well((radius - 0.72) / 0.22), 0, 1)
    out = blend(a, [55, 75, 75], shade * support * 0.9 * scale)
    out = blend(out, [213, 216, 147], fade * support * 0.71 * scale)
    u = u - offset[0]
    v = v - offset[1]
    pupil = well((0.395 - np.hypot(u * 1.044, (v + 0.04) * 0.92)) / 0.153)
    out = blend(out, [35, 48, 51], pupil * 0.73 * support * scale)
    dot = well((0.138 - np.hypot(u + 0.38, (v + 0.36) * 1.12)) / 0.06)
    dot += 0.8 * well((0.088 - np.hypot(u - 0.36, (v - 0.35) * 1.2)) / 0.05)
    out = blend(out, [255, 255, 247], dot * support * 0.92 * scale)
    return out, True


def downward(a, m, details, geo):
    """Warp the aperture slightly, the pigment farther. Keep head and jaw fixed."""
    x, y = scale_xy()
    yy, xx = np.mgrid[:1024, :1024].astype(np.float32)
    out = a.copy()
    rows = []
    direction = np.array(geo["to_crop"])[:, :2] @ np.float64([0.0, 1.0])
    direction /= np.linalg.norm(direction)
    for i, e in enumerate(details["eyes"]):
        area = m["area" + str(i)]
        radius = e["ry"]
        rx = e["rx"]
        iris = m["iris" + str(i)]
        y0 = e["cy"]
        v = y - y0
        d = min(0.113, radius * 0.48)
        horizontal = np.clip(direction[0] * d, -rx * 0.29, rx * 0.25)
        vertical = max(0.74, direction[1]) * d
        vertical = max(0.084, vertical)
        shaded, created = iris_wash(a, iris, e, x, y, offset=(-0.096 if geo["slant"] else 0.0, 0.36))
        # Integrate a tapered velocity field. The central iris carries the
        # new vector while skin and corner strokes outside the lid stay fixed.
        edge = soften_inner(area, 0.105 * STEP)
        core = feather(grow(iris, 3), 5.8)
        lid = feather(m["lid" + str(i)], 5.4)
        motion = radius * np.clip((x - e["x"]) / e["w"], -0.4, 0.4)
        shutter = well((-0.025 - v) / (0.125 + radius * 0.35))
        weight = (0.21 + 0.79 * core) * (1 - 0.52 * lid)
        vx = horizontal * weight * edge * STEP
        vy = (vertical * weight + 0.047 * shutter * (1 - core * 0.52) + motion * 0.02) * edge * STEP
        for _ in range(3):
            vx = cv2.GaussianBlur(vx, (0, 0), 2.45)
            vy = cv2.GaussianBlur(vy, (0, 0), 2.45)
        from .motion import inverse, determinant

        # Analytic reparameterisation in the contiguous interior.
        for amp in (1.0, 0.86, 0.72, 0.57, 0.4):
            tx, ty = inverse(vx * amp, vy * amp, steps=18)
            j = determinant(tx, ty)
            if float(j.min()) > 0.135 and float(j.max()) < 6.0:
                break
        check(float(j.min()) > 0, "Inverted pupil warp")
        move = cv2.remap(quant(shaded), tx, ty, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
        out = blend(out, move, soften_inner(area, 4))
        rows.append(
            dict(
                dx=float(horizontal * amp),
                dy=float(vertical * amp),
                amp=amp,
                min_jac=float(j.min()),
                max_jac=float(j.max()),
                filled_pupil=created,
            )
        )
    return quant(out), dict(iris=rows)


def relief(a, m, details, geo):
    """Close the eyelids without compressing the cheek. This changes visible
    surfaces, so re-expose local skin, not a scaled photograph of the iris."""
    x, y = scale_xy()
    skin = estimate_skin(a, m)
    out = a.astype(np.float32)
    yy, xx = np.mgrid[:1024, :1024].astype(np.float32)
    details_out = []
    for i, e in enumerate(details["eyes"]):
        eye = m["erase" + str(i)]
        ink = art_anchor(a, m, i)
        width = e["w"]
        brow = m["brow" + str(i)]
        active = soften_inner(eye, 7.0)
        # The re-exposed area uses local pigment only. The upper fold is
        # fainter and shorter than the lid, and the corners taper.
        u = (x - e["x"]) / (0.419 * width)
        dy = y - e["cy"]
        slope = 0.015 * (-1 if i == 0 else 1)
        arch = 0.048 + 0.07 * u * u + slope * u + 0.013 * u * (u * u - 0.43)
        h = np.abs(dy - arch)
        mass = np.sqrt(np.clip(1 - u * u, 0.0, 1.0))
        arc = well((1.0 - np.abs(u)) / 0.14)
        w = 0.002 + 0.015 * mass + 0.004 * mass * u * (1 if i else -1)
        cover = well((w + 0.005 - h) / 0.011) * arc
        fold = well((0.014 - np.abs(dy - arch + 0.068)) / 0.008) * well((0.73 - np.abs(u)) / 0.29)
        # Avoid replacing shaded hair with skin beyond the aperture.
        foreground = shrink(m["hair"], 5) & ~grow(m["window" + str(i)] | m["lid" + str(i)], 6)
        protect = feather(foreground, 6)
        fill = blend(skin, a, protect * 0.50)
        if e["join"]:
            rail = e["rail"]
            side = 1 if i == 1 else -1
            edge = side * (x - e["cx"]) - rail["distance"] - dy * rail["slope"] + 0.24 * dy * dy
            if i == 1:
                # Match local pigment from the existing fringe; the edge
                # emerges from a supported lock behind the open lash.
                r, g, b = a.astype(np.float32).transpose(2, 0, 1)
                sample = (edge > 0.13) & (edge < 0.33) & (np.abs(dy) < 0.4) & (g > 145) & (r - b > 21)
                if sample.any():
                    color = np.median(a[sample], axis=0)
                    fill = blend(fill, color, well((edge + 0.009) / 0.021))
                tip = (
                    (cv2.cvtColor(a, cv2.COLOR_RGB2GRAY) < 145)
                    & (edge > 0.047)
                    & (edge < 0.173)
                    & (np.abs(dy) < 0.18)
                )
                keep = np.maximum(well((0.105 - edge) / 0.045), feather(grow(tip, 4), 1.4))
                fill = blend(a, fill, keep)
                line = well((0.025 - np.abs(edge)) / 0.018) * 0.61
                fill = blend(fill, ink, line)
                if rail["secondary"]:
                    sibling = rail["secondary"]
                    side_edge = edge - sibling["delta"] - sibling["slope"] * dy
                    fill = blend(fill, ink, 0.51 * well((0.025 - np.abs(side_edge)) / 0.019))
            else:
                keep = well((0.024 - edge) / 0.046)
                fill = blend(a, fill, keep)
                fill = blend(fill, ink, well((0.020 - np.abs(edge)) / 0.018) * 0.33)
            keep_top = well((-dy - e["ry"] - 0.047) / 0.094)
            fill = blend(fill, a, keep_top)
            active *= 1.0 - well((dy - e["ry"] + 0.012) / 0.063)
        fill = blend(fill, [225, 151, 136], 0.16 * np.exp(-(((dy - arch + 0.058) / 0.088) ** 2)) * arc)
        fill = blend(fill, ink, cover * 0.91 + 0.19 * fold)
        out = blend(out, fill, active)
        cheek = m["cheek" + str(i)]
        gloss = soften_inner(cheek, 17) * np.exp(-(((x - e["cx"]) / 0.178) ** 2))
        out = blend(out, [253, 131, 116], 0.228 * gloss)
        if np.any(brow):
            bx = float(x[brow].mean())
            tint = feather(grow(brow, 4), 3.15) * ~m["rails"]
            raised = np.clip(0.03 - 0.08 * (x - bx) * (-1 if i == 0 else 1), -0.047, 0.063)
            new = cv2.remap(
                a, xx, yy + raised * tint * STEP, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101
            )
            out = blend(out, new, tint * 0.86)
        details_out.append(dict(width=width, origin=[e["x"], e["cy"]], lifted_brow_px=int(brow.sum())))
    mx, my = details["mouth"]
    px = x - mx
    py = y - my
    # Slight smile, with an asymmetry when we are working on the original
    # foreshortened head. Keep corners inside the original face.
    k = px / (0.095 if geo["slant"] else 0.14)
    cur = 0.006 - 0.025 * (k**2) + (0.014 * k if geo["slant"] else 0.0)
    brush = well((0.014 - np.abs(py - cur)) / 0.009) * well((1.0 - np.abs(k)) / 0.28)
    paint = blend(skin, [116, 74, 75], brush * 0.84)
    out = blend(out, paint, soften_inner(m["mouth"], 7.0))
    return quant(out), dict(closure=details_out, smile=details["mouth"])


def pose(a, m, details, geo, task):
    cap = limits(m, task)
    changed, info = (downward if task == "eyes" else relief)(a, m, details, geo)
    computed = np.where(cap[:, :, None], changed, a)
    check(np.count_nonzero(computed != a) > 170, "Ineffective proposal")
    return computed, info


def test_flat(version):
    """Development calibration on the *unselected* single flat only."""
    t = time.monotonic()
    original = Image.open(WORK / "flat/flat.png").convert("RGB")
    geo = register(original, True)
    a = provisional(original, geo)
    details, m = face_parts(a, geo)
    d = WORK / "development" / ("acting-" + version)
    d.mkdir()
    for module in ("acting", "facemap", "motion"):
        shutil.copyfile(Path(__file__).with_name(module + ".py"), d / (module + ".py"))
    info = {}
    for task in ("eyes", "relief"):
        b, stats = pose(a, m, details, geo, task)
        cap = limits(m, task)
        thumb = Image.fromarray(b).crop((210, 258, 812, 714))
        thumb.save(d / (task + "-upright.png"))
        alpha = native(quant(cap * 255), geo, original.size, True)
        layer = native(b, geo, original.size)
        test = combine(original, Image.fromarray(layer), alpha).convert("RGB")
        test.save(d / (task + "-test.png"))
        diff_plate(original, test, 3.0).save(d / (task + "-changes.png"))
        stats["changed_parent_px"] = int(changes(original, test).sum())
        info[task] = stats
    Image.fromarray(a).crop((210, 258, 812, 714)).save(d / "start.png")
    save(
        d / "calibration.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            development="single flat before method reveal, no model inputs",
            geo=geo,
            shape=details,
            proposals=info,
        ),
    )
    seal(d)
    print(info)


if __name__ == "__main__":
    import sys

    test_flat(sys.argv[1])
