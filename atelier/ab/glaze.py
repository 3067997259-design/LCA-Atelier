"""Matte wash on existing paper, no visible lines redrawn.

Unscored follow-up, calibrated with the source sketch plus its earlier
automated flat. Does not change the registered A1 or B inputs.
"""

import shutil
import sys
import time

import cv2
import numpy as np
from PIL import Image

from .diagnostics import exact_graphite
from .session import WORK, source, read, save, seal, utc, digest, check, scoped
from .flat import (
    coord,
    axis,
    marks,
    NAMES,
    HAIR,
    FACE,
    EYE,
    IRIS,
    EAR,
    HAND,
    NECK,
    TOP,
    COLLAR,
    BOW,
    TIE,
    UNDONE,
)
from .materials import source_data
from .plates import rgba, quant, grow, shrink, ellipse, soften_inner, thumbnail, save_ora

# Muted local palette. The shadows are separate plates, never part of the
# source colour selection. No fitted examples.
COLOURS = np.float32(
    [
        [255, 254, 251],
        [246, 227, 205],
        [255, 238, 227],
        [255, 253, 249],
        [122, 161, 133],
        [252, 219, 205],
        [255, 235, 222],
        [255, 232, 220],
        [251, 245, 234],
        [99, 108, 147],
        [194, 194, 228],
        [105, 115, 150],
        [247, 210, 121],
    ]
)


def smooth(t):
    z = np.clip(t, 0.0, 1.0)
    return z * z * (3.0 - 2.0 * z)


def blurred(x, r):
    return cv2.GaussianBlur(x.astype(np.float32), (0, 0), r)


def prematte(mask, r):
    w = blurred(mask, r)
    return np.clip(w, 0, 1)


def softmax(prob, temperature):
    field = np.power(np.maximum(prob, 0.0), 1.0 / temperature)
    return field / np.maximum(1.0e-9, field.sum(axis=2, keepdims=True))


def fields(folder, lab, ink, blue):
    check(digest(folder / "field.npz") == read(folder / "solver.json")["data"], "Material field mismatch")
    with np.load(folder / "field.npz", allow_pickle=False) as data:
        odds = data["data"].astype(np.float32)
    # An edge acts on the neighbouring colour discontinuity, it does not
    # generate a stroke. Use the original ink and a weak blue barrier.
    h, w = lab.shape
    prob = np.stack(
        [cv2.resize(f, (w, h), interpolation=cv2.INTER_LINEAR) for f in odds.transpose(2, 0, 1)], 2
    )
    barrier = smooth(np.maximum(ink / 112, blue / 192))
    f = prob.copy()
    # Two one-dimensional relaxations on the full resolution grid. A broad
    # aperture in places without a contour avoids staircase-shaped guesses.
    fac = 1.0 - barrier
    for k in range(f.shape[2]):
        a = f[:, :, k].copy()
        a = 0.35 * a + 0.65 * blurred(a, 1.4)
        b = blurred(a, 3.6)
        f[:, :, k] = a + (0.44 * (fac**2)) * (b - a)
    f = softmax(f, 0.50)
    return f


def pupils(shape, lab, blue, p):
    """Estimate the intended gaze from pale blue pencil marks inside the iris.
    Fall back to the original archived centre if construction is absent."""
    x, y, c, u, v, d, a, b = coord(shape, p)
    rows = []
    for k in ("R", "L"):
        m = p[k + "_iris"]
        left = k == "R"
        region = (lab == IRIS) & ((a < 0) if left else (a > 0))
        r2 = ((x - m[0]) ** 2 + (y - m[1]) ** 2) / (d * d)
        wt = blue * region * np.exp(-r2 / 0.0068)
        total = wt.sum()
        centre = np.array([(wt * x).sum(), (wt * y).sum()]) / total if total > 50 else m
        check(float(np.linalg.norm(centre - m)) < 0.115 * d, "No reliable construction centre")
        size = np.quantile(a[region], [0.05, 0.95])
        vsize = np.quantile(b[region], [0.05, 0.95])
        rx, ry = (size[1] - size[0]) * 0.64, (vsize[1] - vsize[0]) * 0.609
        rows.append(
            dict(
                key=k,
                prior=m.tolist(),
                blue=centre.tolist(),
                mass=float(total),
                owner="construction" if total > 50 else "archived",
                rx=float(rx),
                ry=float(ry),
            )
        )
    return rows


def iris_tone(lab, blue, ink, field, p):
    x, y, c, u, v, d, a, b = coord(lab.shape, p)
    swatch = np.zeros((*lab.shape, 3), np.float32)
    mask = np.zeros(lab.shape, np.float32)
    shine = np.zeros_like(mask)
    rows = pupils(lab.shape, lab, blue, p)
    chalk = np.zeros_like(mask)
    for q in rows:
        sign = -1 if q["key"] == "R" else 1
        dx = x - float(q["blue"][0])
        dy = y - float(q["blue"][1])
        i = ((dx * u[0] + dy * u[1]) / (d * d)) / q["rx"]
        j = ((dx * v[0] + dy * v[1]) / (d * d)) / q["ry"]
        baseline = (a - sign * 0.5) / q["rx"]
        vertical = b / q["ry"]
        core = (lab == IRIS) & (sign * a > 0)
        support = cv2.morphologyEx(core.astype(np.uint8), cv2.MORPH_CLOSE, ellipse(1)) > 0
        inside = prematte(shrink(support, 1), 0.72)
        protected = prematte(grow(support, 1), 0.75)
        r = np.hypot(baseline, vertical)
        cap = smooth((vertical + 1.19) / 0.26) * smooth((1.05 - vertical) / 0.22)
        gate = protected * cap * smooth((1.32 - r) / 0.22)
        edge = 1.0 - soften_inner(core, 4.25)
        # Light comes from the paper's upper left. The pupil follows the blue
        # sketch. No shape is pasted over the original iris rim or upper lid.
        tone = np.zeros_like(swatch) + np.float32([103, 146, 128])

        def tint(col, g):
            tone[:] += (np.float32(col) - tone) * np.clip(g, 0, 1)[:, :, None]

        low = smooth((vertical + 0.24) / 1.12)
        tint([202, 214, 157], low * 0.925)
        tint([49, 68, 73], smooth((0.27 - vertical) / 1.04) * 0.98)
        tint([59, 76, 77], edge * 0.83)
        tint([35, 49, 53], 0.95 * smooth((0.426 - np.hypot(1.237 * i, (j + 0.03) * 0.93)) / 0.114))
        foot = np.hypot(i / 0.71, (j - 0.677) / 0.466)
        tint([245, 233, 173], 0.59 * smooth((1.08 - foot) / 0.78))
        # Two soft reflections. Their geometry scales from the observed iris.
        drop = np.hypot((i + 0.232) / 0.204, (j + 0.524) / 0.187)
        fleck = np.hypot((i - 0.424) / 0.094, (j - 0.126) / 0.093)
        chalk += inside * (smooth((1.12 - drop) / 0.46) * 0.941 + smooth((1.3 - fleck) / 0.715) * 0.94)
        soft = np.exp(-3.9 * ((i + 0.44) ** 2 + (j - 0.35) ** 2))
        tint([200, 233, 201], 0.39 * soft)
        mask = np.maximum(mask, gate)
        swatch[gate > 0.001] = tone[gate > 0.001]
        shine += 0.19 * gate * soft
    return rgba(swatch, mask * 255), rgba((255, 255, 247), np.maximum(chalk, shine) * 255), rows


def spread(q, dx, dy, blur):
    h, w = q.shape
    return blurred(cv2.warpAffine(q.astype(np.float32), np.float32([[1, 0, dx], [0, 1, dy]]), (w, h)), blur)


def depth(lab, ink, field, p):
    x, y, c, u, v, d, a, b = coord(lab.shape, p)
    hair = field[:, :, HAIR]
    skin = sum(field[:, :, k] for k in (FACE, HAND, NECK, EAR))
    cloth = field[:, :, TOP]
    trim = field[:, :, TIE] + field[:, :, COLLAR]
    bow = field[:, :, BOW]
    # Use the existing line layer as soft occlusion evidence. Do not invent
    # bands of crisp shadow along a guessed bottom edge.
    lead = smooth((ink - 21) / 129)
    darkness = spread(lead, 2, 3, 4) * 0.76 + spread(lead, 3, 7, 14) * 0.92
    volume = spread(hair, 3, 7, 4)
    cuff = spread(field[:, :, HAND], 3, 6, 4)
    chin = spread(field[:, :, FACE], 6, 12, 5.4)
    allskin = skin * (0.31 * darkness + 0.38 * volume + 0.50 * chin * field[:, :, NECK] + 0.04)
    allskin += field[:, :, EAR] * 0.19
    allskin += field[:, :, NECK] * (0.26 * smooth((0.94 - b) / 0.28) + 0.07)
    allskin += field[:, :, FACE] * smooth((0.148 - b) / 0.32) * 0.131
    face = field[:, :, FACE] + 0.58 * field[:, :, EAR]
    rouge = np.zeros(lab.shape, np.float32)
    for k in ["R_cheek", "L_cheek"]:
        xx = (x - p[k][0]) / d
        yy = (y - p[k][1]) / d
        t = (xx * u[0] + yy * u[1]) / d
        r = (xx * v[0] + yy * v[1]) / d
        rouge += np.exp(-((t / 0.319) ** 2 + (r / 0.156) ** 2))
    rouge *= face
    garment = cloth * (0.043 + 0.46 * darkness + 0.25 * volume + 0.28 * cuff + 0.13 * spread(trim, 1, 8, 5))
    accent = (0.38 * darkness + 0.25 * volume + 0.31 * cuff + 0.065) * (trim + bow)
    eye_dust = field[:, :, EYE] * (0.54 * darkness + 0.395 * smooth((0.042 - b) / 0.212))
    # A diffuse halo over the crown and irregular breaking highlights on
    # selected hair surfaces. Darkness/lead was measured from the original.
    crown = p["crown"]
    h = (x - crown[0]) / d
    k = (y - crown[1]) / d
    radius = np.hypot((h + 0.05) / 1.67, (k - 1.57) / 1.69)
    center = (0.53 + 0.37 * smooth((-0.215 - a) / 0.66)) * (1.0 - smooth((b - 0.04) / 0.77))
    lift = 0.61 * np.exp(-(((radius - 0.777) / 0.237) ** 2)) * center
    lift += 0.18 * np.exp(-(((a - 0.72) / 0.64) ** 2) - ((b + 1.118) / 0.68) ** 2)
    lift += 0.13 * np.exp(-(((a + 1.142) / 0.185) ** 2) - ((b - 0.224) / 0.882) ** 2)
    hair_dark = hair * (
        0.48 * darkness + 0.19 * cuff + 0.089 + 0.231 * smooth((b + 0.18) / 2.34)
    ) + hair * 0.17 * spread(field[:, :, FACE], -0.4, 8, 7)
    hair_dark += 0.122 * hair * smooth((h - 0.53) / 1.51)
    shadow = np.clip(hair_dark, 0, 0.61)
    lift *= hair * (1.0 - 0.74 * darkness) * 1.37
    highlights = 0.077 * bow * (1.0 + np.cos(3.86 * a + 1.91 * b)) * (1.0 - darkness)
    return [
        ("31 · hair / soft depth", rgba((174, 132, 140), shadow * 178)),
        ("32 · cloth / depth", rgba((157, 133, 143), garment * 174)),
        ("33 · ribbon / depth", rgba((70, 69, 115), accent * 205)),
        ("34 · skin / soft contact", rgba((222, 139, 127), allskin * 160)),
        ("35 · skin / blush", rgba((254, 148, 135), rouge * 89)),
        ("36 · eye / lid", rgba((153, 139, 159), eye_dust * 170)),
        ("37 · diffuse light", rgba((255, 252, 235), (lift + highlights) * 226)),
    ]


def plate(field, lab, ink, blue, p):
    # Save separate material plates, with alpha accounting for later layers.
    # Composite on opaque paper is exactly the continuous mixture, save for
    # 8-bit rounding. The material plates remain independently editable.
    base = Image.new("RGB", lab.shape[::-1], tuple(COLOURS[0].astype(int)))
    stack = [("00 · warm paper", base)]
    denom = np.cumsum(field, axis=2)
    for tag in range(1, UNDONE):
        alpha = field[:, :, tag] / np.maximum(denom[:, :, tag], 1.0e-7)
        # A tiny posterior should not create a completely hidden hard island.
        alpha[denom[:, :, tag] < 0.0016] = 0
        stack.append((f"{tag:02d} · " + NAMES[tag], rgba(COLOURS[tag].astype(int), alpha * 255)))
    return stack


def finish(src, name):
    t = time.monotonic()
    lab, ink, blue, joins = source_data()
    raw = scoped(WORK / "exploration", src)
    out = scoped(WORK / "exploration", name)
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out / "glaze.py")
    p = marks()
    field = fields(raw, lab, ink, blue)
    low = np.clip(1 - field.max(2), 0, 1)
    Image.fromarray(quant(2 * low * 255)).save(out / "ambiguity.png")
    Image.fromarray(field.argmax(axis=2).astype(np.uint8)).save(out / "labels.png")
    stack = plate(field, lab, ink, blue, p)
    under = Image.new("RGBA", lab.shape[::-1])
    for entry in stack:
        under.alpha_composite(entry[1].convert("RGBA"))
    original = Image.open(source("ink")).convert("RGBA")
    guide = Image.open(source("blue")).convert("RGBA")
    under.save(out / "material.png")
    under.alpha_composite(original)
    under.save(out / "no-light.png")
    stack += depth(lab, ink, field, p)
    depth_only = Image.new("RGBA", lab.shape[::-1])
    for entry in stack:
        depth_only.alpha_composite(entry[1].convert("RGBA"))
    depth_only.alpha_composite(original)
    depth_only.save(out / "no-pupil.png")
    iris, gleam, eyes = iris_tone(lab, blue, ink, field, p)
    # Display the construction more sparsely over the face where it could
    # otherwise read as a second contour. Full source blue is selectable.
    y, x = np.mgrid[: ink.shape[0], : ink.shape[1]].astype(np.float32)
    _, _, _, d = axis(p)
    ghost = 0.09 + 0.13 * smooth((y - p["chin"][1]) / (0.69 * d))
    ghost *= 1.0 - smooth(ink / 109) * 0.69
    blueprint = rgba((113, 112, 147), blue * ghost)
    stack.extend(
        [
            ("41 · iris / construction centres", iris),
            ("42 · paper reflections", gleam),
            ("55 · muted blue", blueprint),
            ("80 · original graphite", original),
            ("90 · construction (off)", guide, False),
        ]
    )
    comp = save_ora(out, "wash", stack, full_extent=("80 · original graphite", "90 · construction (off)"))
    original_diff = exact_graphite(out / "wash.ora")
    check(original_diff["exact"], "Ink layer differs")
    thumbnail(comp).save(out / "thumbnail.png")
    save(
        out / "wash.json",
        dict(
            at=utc(),
            study=src,
            scored=False,
            model_calls=0,
            input=[digest(raw / "field.npz"), digest(source("ink")), digest(source("blue"))],
            manual_positions=len(p),
            new_positions=0,
            eyes=eyes,
            ink=original_diff,
            uncertain_under_65=int((field.max(2) < 0.65).sum()),
            elapsed=time.monotonic() - t,
            layers=len(stack),
            palette=COLOURS.tolist(),
        ),
    )
    seal(out)
    print(name, len(stack), round(time.monotonic() - t, 2), original_diff["rgba_diff_px"])


if __name__ == "__main__":
    finish(sys.argv[1], sys.argv[2])
