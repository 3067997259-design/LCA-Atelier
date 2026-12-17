"""Geometric hypothesis for Q1/Q2: register only the visible, stable patches.
No generated artwork or earlier frontal studies are used to construct this guide.
"""

import math
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from .flat import marks, axis
from .session import WORK, check, source, save, seal, manifest
from .plates import quant, rgba, feather, grow, get_guide

# Coordinates relative to midpoint of pupils. +x anatomical left, +y down.
# Template features are only registration priors; the measured positions
# are mixed back in, and the profile provides no template raster to copy.
MODEL = {
    "R_iris": (-0.50, 0.0, 0.0),
    "L_iris": (0.50, 0.0, 0.0),
    "R_lash": (-0.50, -0.23, 0.0),
    "R_inner": (-0.27, 0.07, 0.18),
    "L_lash": (0.54, -0.23, -0.04),
    "L_outer": (0.79, 0.065, -0.16),
    "ear": (1.05, 0.18, -0.38),
    "lips": (0.0, 0.51, 0.47),
    "chin": (0.0, 0.93, 0.55),
    "L_cheek": (0.45, 0.265, 0.12),
    "R_cheek": (-0.51, 0.26, 0.20),
    "crown": (0.56, -1.55, -0.74),
    "barrette_top": (0.62, -1.19, -0.25),
    "barrette_end": (0.9, -0.88, 0.04),
}
ANCHOR = (512, 501)
STEP = 173
SIZE = 1024


def fit(p):
    mid, u, v, d = axis(p)
    names = list(MODEL)
    measured = (np.array([p[k] for k in names]) - mid) @ np.stack((u, v)).T / (d * d)
    ref = np.array(list(MODEL.values()))
    # Weak perspective. The iris axis fixes in-plane roll, pitch is held at
    # zero because the source cannot identify it independently.
    records = []
    for yaw in (20, 30, 40):
        r = math.radians(yaw)
        ideal = np.stack((ref[:, 0] - np.tan(r) * ref[:, 2], ref[:, 1] / np.cos(r)), axis=1)
        correction = (measured - ideal) * [1, np.cos(r)]
        delta = np.linalg.norm(ideal - measured, axis=1)
        target = ref[:, :2] + correction * 0.34
        # The midline and the clip stay on the declared parts of the face.
        for idx, label in enumerate(names):
            if label in ("lips", "chin"):
                target[idx, 0] = 0.0
            if label.startswith("barrette"):
                target[idx, 0] = ref[idx, 0]
        residual = float(np.mean(np.minimum(delta[:11], 0.4)))
        scale = np.linalg.norm(np.diff(target[:11], axis=0), axis=1) / np.linalg.norm(
            np.diff(measured[:11], axis=0), axis=1
        )
        strain = float(np.mean(np.abs(np.log(scale))))
        records.append(
            dict(
                yaw=yaw,
                error=residual,
                strain=strain,
                loss=residual + 0.09 * strain,
                by_landmark={k: float(m) for k, m in zip(names, delta, strict=True)},
                frontal={k: xy.tolist() for k, xy in zip(names, target, strict=True)},
            )
        )
    choice = min(records, key=lambda q: (q["loss"], q["yaw"]))
    roll = float(np.rad2deg(np.arctan2(u[1], u[0])))
    return choice, dict(
        hypotheses=records,
        selected_yaw=choice["yaw"],
        pitch=0,
        pitch_identified=False,
        roll=roll,
        interocular_px=d,
    )


def mesh(p, solution):
    """Map affine patches in normalized coordinates and reject extrapolation."""
    keys = list(MODEL)
    mid, u, v, d = axis(p)
    src = np.array([p[k] for k in keys], np.float32)
    dst = np.array([solution["frontal"][k] for k in keys], np.float32) * STEP + ANCHOR
    tri = cv2.Subdiv2D((0, 0, SIZE, SIZE))
    for x, y in dst:
        tri.insert((float(x), float(y)))
    H, W = SIZE, SIZE
    src_ink = np.array(Image.open(source("ink")).getchannel("A"))
    drawn = np.zeros((H, W), np.uint8)
    reliability = np.zeros((H, W), np.uint8)
    outline = np.full((H, W, 3), 249, np.uint8)
    patch_log = []
    for i, t in enumerate(tri.getTriangleList().reshape(-1, 3, 2)):
        idx = [int(np.argmin(np.linalg.norm(dst - q, axis=1))) for q in t]
        orig = src[idx]
        mapping = cv2.getAffineTransform(orig, t)
        det = np.linalg.det(mapping[:, :2])
        s = np.linalg.svd(mapping[:, :2] * d / STEP, compute_uv=False)
        labels = [keys[k] for k in idx]
        far = "R_iris" in labels or "R_lash" in labels
        accept = bool(0.62 <= s.min() and s.max() <= 1.53 and det > 0 and not far)
        patch_log.append(
            dict(
                landmarks=labels,
                accepted=accept,
                min=float(s.min()),
                max=float(s.max()),
                flipped=bool(det <= 0),
                far_eye=far,
            )
        )
        points = np.rint(t).astype(np.int32)
        cv2.polylines(outline, [points], True, (64, 135, 125) if accept else (204, 129, 99), 2, cv2.LINE_AA)
        if not accept:
            continue
        x, y, w, h = cv2.boundingRect(t)
        st = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(st, points - [x, y], 1)
        mapping[:, 2] -= [x, y]
        raster = cv2.warpAffine(src_ink, mapping, (w, h), flags=cv2.INTER_LINEAR)
        drawn[y : y + h, x : x + w] = np.maximum(drawn[y : y + h, x : x + w], raster * st)
        reliability[y : y + h, x : x + w] = np.maximum(reliability[y : y + h, x : x + w], st * 255)
    for x, y in dst:
        cv2.circle(outline, (round(x), round(y)), 5, (56, 50, 58), -1, cv2.LINE_AA)
    return drawn, reliability, outline, patch_log


def paper_draft(sol):
    """Approximate masses, no procedural eye outlines. Only the visible
    eye, jaw and locks may get registered line fragments from mesh()."""
    y, x = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    x = (x - ANCHOR[0]) / STEP
    y = (y - ANCHOR[1]) / STEP
    frontal = sol["frontal"]
    h = frontal["chin"][1]
    # Each mass is a control region. Explicit ordering: background, loose
    # ribbon, back hair, body, face, side locks, bangs, ornament.
    reg = np.zeros(x.shape, np.uint8)
    distance = np.full(x.shape, 22, np.float32)

    def block(mask, idx, z):
        reg[mask] = idx
        distance[mask] = np.broadcast_to(z, x.shape)[mask]

    def oval(cx, cy, rx, ry, ang=0):
        u = x - cx
        v = y - cy
        cs, sn = math.cos(ang), math.sin(ang)
        return ((cs * u + sn * v) / rx) ** 2 + ((cs * v - sn * u) / ry) ** 2

    for sign in (-1, 1):
        side = x * sign
        block(
            (y > -1.74) & (y < 1.39) & (side > 1.14) & (side < 1.84 + 0.12 * np.cos(y * 3.3)),
            1,
            71 - 7 * np.sin(6 * side),
        )
        ear = oval(sign * 0.59, -1.85, 0.73, 0.39, -0.36 * sign)
        block(ear < 1, 1, 132 - 23 * ear)
    block(oval(0.015, -1.91, 0.18, 0.17) < 1, 1, 143)
    dome = oval(0.0, -0.55, 1.37, 1.38)
    mantle = (np.abs(x) < 1.47 + 0.09 * np.sin(y * 2.6)) & (y > -0.64)
    block((dome < 1) | mantle, 2, 125 - 22 * x * x)
    shoulder = 1.31 + np.maximum(np.abs(x) - 0.47, 0) * 0.27 + 1.1 * np.maximum(np.abs(x) - 1.42, 0) ** 2
    block((y > shoulder) & (np.abs(x) < 1.77 + 0.15 * (y - 1.9)), 3, 148 - 7 * np.abs(x))
    block((y > h - 0.35) & (y < 1.47) & (np.abs(x) < 0.29 + 0.12 * (y - h)), 4, 154)
    block((y > 1.36) & (y < 1.98) & (np.abs(x) < 0.57 - 0.87 * (y - 1.36)), 4, 162)
    block(
        (y > shoulder) & (y > 1.8 - 0.79 * np.abs(x)) & (y < 2.22 - 0.53 * np.abs(x)) & (np.abs(x) < 1.33),
        5,
        177,
    )
    for sign in (-1, 1):
        block(oval(sign * 1.04, 0.15, 0.146, 0.25, sign * 0.14) < 1, 4, 155)
    # Smooth rounded cheeks and a compact chin constrain the mass only.
    jaw = h - (0.55 * x * x + 0.17 * np.abs(x) + 0.13 * x**6)
    face = (y < jaw) & (oval(0, -0.37, 1.08, 1.57) < 1)
    block(face, 4, 227 - 54 * x * x - 18 * (y + 0.02) ** 2)
    for sign in (-1, 1):
        block(
            (np.abs(x * sign - (1.056 + 0.074 * np.sin(3.3 * y))) < (0.153 + 0.084 * np.cos(y * 2.4)))
            & (y > -0.99)
            & (y < 2.63),
            6,
            208 - 8 * y,
        )
    fringe = np.minimum(
        0.04, -0.33 - 0.56 * np.abs(x + 0.05) ** 1.7 + 0.095 * np.cos(10.0 * x) - 0.08 * np.sin(5.5 * x)
    )
    caps = (dome < 1) & (y < fringe)
    fr = oval(-0.06, -0.85, 0.23, 0.81, -0.19) < 1
    block(caps | fr, 6, 235 - 34 * (x * x + 0.54 * (y + 0.53) ** 2))
    a, b = [np.array(frontal[k]) for k in ("barrette_top", "barrette_end")]
    t = np.clip(((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / np.sum((b - a) ** 2), 0, 1)
    dist = (x - a[0] - t * (b[0] - a[0])) ** 2 + (y - a[1] - t * (b[1] - a[1])) ** 2
    pin = dist < 0.052**2
    block(pin, 7, 249)
    rgb = np.array(
        [
            [255, 253, 249],
            [183, 186, 221],
            [217, 195, 180],
            [247, 240, 224],
            [255, 234, 221],
            [92, 102, 137],
            [241, 222, 197],
            [247, 211, 128],
        ],
        np.float32,
    )[reg]
    # Keep the far-eye window blank. The edge of the visible eye comes only
    # from the source mesh, and the reference guides the actual rendering.
    visible = oval(*frontal["L_iris"], 0.162, 0.216)
    rgb[(visible < 1) & (reg == 4)] = [134, 163, 138]
    rgb = cv2.GaussianBlur(rgb, (0, 0), 2.8)
    return reg, rgb, distance, x, y, pin


def register():
    t0 = time.monotonic()
    p = marks()
    candidate, fit_log = fit(p)
    ink, trust, outline, triangles = mesh(p, candidate)
    reg, base, distance, x, y, pin = paper_draft(candidate)
    # Remove extrapolated strokes at the far eye and the new silhouette.
    allowed = (x > -0.25) & (x < 0.97) & (y > -0.50) & (y < 0.39)
    allowed |= (np.abs(x) < 0.19) & (np.abs(y - candidate["frontal"]["lips"][1]) < 0.082)
    allowed |= (x > 0.07) & (x < 0.46) & (y > -0.92) & (y < -0.35)
    allowed &= (reg > 0) & (trust > 0)
    survived = feather(allowed, 3) * ink / 255.0
    layer = rgba((53, 45, 58), survived * 195)
    proposal = Image.alpha_composite(Image.fromarray(quant(base)).convert("RGBA"), layer).convert("RGB")
    color = np.array(
        [
            [45, 88, 129],
            [195, 116, 7],
            [152, 32, 87],
            [54, 155, 101],
            [220, 208, 55],
            [70, 45, 196],
            [253, 106, 152],
            [32, 192, 190],
        ],
        np.uint8,
    )[reg]
    # The generated interior may be resolved as a whole. Keep stable pigment
    # as suggestions in the starting latent, with a broad unknown window.
    wide = feather(grow(reg > 0, 76), 18)
    protect = feather(grow(survived > 0.29, 6), 5)
    # Keep both eyelids in one editable group. Let the model solve them jointly.
    protect[(np.abs(x) < 0.96) & (np.abs(y) < 0.34)] = 0
    mask = quant(np.clip(wide - 0.18 * protect, 0, 1) * 255)
    patch_count = sum(q["accepted"] for q in triangles)
    metrics = dict(
        method="calibrated partial registration, both eyes editable",
        fit=fit_log,
        anchor_points=list(MODEL),
        template=MODEL,
        origin=ANCHOR,
        pixels_per_unit=STEP,
        triangles=triangles,
        admitted=patch_count,
        surviving_px=int((survived > 0.20).sum()),
        writable_fraction=float(np.mean(mask > 0)),
        t=time.monotonic() - t0,
    )
    folder = WORK / "registration"
    folder.mkdir()
    shutil.copyfile(__file__, folder / "source.py")
    Image.fromarray(outline).save(folder / "triangles.png")
    Image.fromarray(trust).save(folder / "transferable.png")
    layer.save(folder / "fragments.png")
    Image.fromarray(reg).save(folder / "region-id.png")
    save(folder / "report.json", metrics)
    seal(folder)
    check(
        patch_count >= 3 and metrics["surviving_px"] > 100 and np.nonzero(pin)[1].mean() > 512,
        "Unreliable guide",
    )
    files = dict(
        base=proposal,
        mask=Image.fromarray(mask),
        regions=Image.fromarray(color),
        depth=Image.fromarray(quant(distance)).convert("RGB"),
    )
    jobs = [q["id"] for q in manifest()["jobs"] if q["arm"] in ("Q1", "Q2")]
    get_guide(jobs, "partial", files, metrics)
    print(
        fit_log["selected_yaw"],
        fit_log["roll"],
        patch_count,
        metrics["surviving_px"],
        metrics["writable_fraction"],
    )


if __name__ == "__main__":
    register()
