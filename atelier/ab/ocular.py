"""An extra, no-sampling movement study. Interpret a pupil direction relative
to the *lid*, which must not move the same distance. Runs on previously
packaged originals, before any historic answer is available. Never enters B.
"""

import shutil
import time

import numpy as np
import cv2
from PIL import Image

from .archive import load
from .diagnostics import motion_estimate
from .motion import allowed, determinant, inverse, smooth
from .parts import ranges
from .plates import (
    changes,
    save_ora,
    grow,
    feather,
    rgba,
    soften_inner,
    rgb,
    diff_plate,
    pixel_sha,
    combine,
)
from .session import WORK, save, seal, check, utc, scoped
from .replay import reopen


def optical_window(a, b):
    m = np.sqrt(np.square(a) + np.square(b))
    return smooth((1.0 - m) / 0.48)


def split_field(face, mats, task, cap):
    up = task == "glance"
    d = face["interocular"]
    h, w = cap.shape
    y, x = ranges(cap.shape)
    vx = np.zeros_like(x)
    vy = np.zeros_like(y)
    for n, e in enumerate(face["eyes"]):
        p, q = e["pupil"]
        s = (x - e["cx"]) / e["width"]
        # Use a bounded upper-lid tangent. The visible length on the far side
        # may have been truncated by bangs.
        sign = 1.0 if n == 0 else -1.0
        tilt = np.clip(0.72 * e["coef"][1] / e["width"], -0.43, 0.36)
        lid = e["cy"] + tilt * np.clip(x - e["cx"], -0.29 * d, 0.29 * d)
        under = (y - lid) / d
        xx = (x - p) / d
        yy = (y - q) / d
        influence = optical_window(xx / 0.365, (yy - tilt * xx) / 0.251)
        lash = smooth((0.67 - abs(s)) / 0.274) * smooth((0.213 - abs(under + 0.017)) / 0.148)
        iris = influence * smooth((under + 0.018) / 0.122)
        if up:
            # Open the aperture by half the pupil excursion. The lower eyelid
            # stays closer to the cheek so both a lift and a gaze can read.
            dx = 0.083 if n else 0.035
            dy = -0.065 if n else -0.047
            lift = -0.041 if n else -0.025
            vx += iris * (d * dx)
            vy += d * (iris * dy + lash * (1.0 - iris) * lift)
        else:
            # Lower the iris towards the far corner. Preserve the calm mouth.
            vx += iris * (-0.104 * d)
            vy += d * (0.042 * iris + 0.013 * (1.0 - iris) * lash)
            # Counter-rotate the eyebrows about the outer corners.
            brow = mats["brow" + str(n)]
            if brow.sum() > 3:
                cen = np.median(x[brow])
                local = (x - cen) * sign / d
                tilt_amp = smooth((local + 0.27) / 0.53)
                g = feather(grow(brow, 0.046 * d), 0.025 * d) * smooth((-0.05 - under) / 0.102)
                vy += g * (tilt_amp - 0.217) * 0.081 * d
                vx += g * sign * 0.021 * d
    # Keep the original admissible window, including its occlusions.
    fade = soften_inner(cap, 0.103 * d)
    return tuple(cv2.GaussianBlur(a, (0, 0), 0.018 * d) * fade for a in (vx, vy))


def render_motion(crop, face, mats, task, cap, amplitude):
    vx, vy = split_field(face, mats, task, cap)
    dx, dy = vx * amplitude, vy * amplitude
    mx, my = inverse(dx, dy)
    jac = determinant(mx, my)
    # Abandon folded regions. Persist the numerical failure exactly.
    if jac.min() <= 0:
        return None, dict(status="rejected", min_jac=float(jac.min()), max_jac=float(jac.max()))
    painted = cv2.remap(rgb(crop), mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
    patch = combine(crop, Image.fromarray(painted), cap * 255).convert("RGB")
    delta = changes(crop, patch)
    check(not (delta & ~cap).any(), "Motion outside permissible area")
    check(not (delta & mats["mouth"]).any(), "Mouth moved")
    rx, ry = inverse(-dx, -dy)
    metadata = []
    for i, e in enumerate(face["eyes"]):
        x, y = np.rint(e["pupil"]).astype(int)
        lid = mats["lid" + str(i)]
        left = np.where(lid)
        yt, xt = left
        m = [float(np.median(rx[lid] - xt)), float(np.median(ry[lid] - yt))]
        p = [float(rx[y, x] - x), float(ry[y, x] - y)]
        metadata.append(dict(ink_lid=m, center=p, relative=[u - v for u, v in zip(p, m)]))
    return patch, dict(
        status="candidate",
        min_jac=float(jac.min()),
        max_jac=float(jac.max()),
        projection=metadata,
        geometry_extreme=int(((jac < 0.2) | (jac > 5.0)).sum()),
        estimate=motion_estimate(crop, patch, face, mats),
        edit_px=int(delta.sum()),
        outside_px=0,
        mouth=0,
    )


def test(save_as):
    d = scoped(WORK / "exploration", save_as)
    d.mkdir(parents=True)
    check(
        not (WORK / "held").exists(), "Extra movement study intended before access to historical references"
    )
    shutil.copyfile(__file__, d / "procedure.py")
    t = time.monotonic()
    report = {}
    for task, stem in [("glance", "desk"), ("think", "front")]:
        base, crop, parent, face, mats = load(stem)
        x, y, w, h = parent["roi"]
        cap = allowed(crop, face, mats, task)
        check(
            np.array_equal(
                cap, np.asarray(Image.open(WORK / "edits-v3" / (task + "-layers") / "cap.png")) > 0
            ),
            "Scope differs",
        )
        rows = {}
        for suffix, strength in [("soft", 0.67), ("normal", 1.0), ("strong", 1.27)]:
            tag = task + "-" + suffix
            done, stats = render_motion(crop, face, mats, task, cap, strength)
            if done:
                placed = Image.new("RGBA", base.size)
                placed.paste(rgba(rgb(done), cap * 255), (x, y))
                out = save_ora(d, tag, [("parent", base), ("requested edit", placed)])
                b, _, z = reopen(d / (tag + ".ora"))
                check(
                    pixel_sha(base) == pixel_sha(b) and pixel_sha(z) == pixel_sha(out),
                    "Alternate undo failed",
                )
                done.save(d / (tag + "-crop.png"))
                diff_plate(crop, done, 3.0).save(d / (tag + "-diff.png"))
            rows[tag] = dict(amplitude=strength, **stats)
        report[task] = rows
    save(
        d / "results.json",
        dict(
            at=utc(),
            posthoc=True,
            wall=time.monotonic() - t,
            model_calls=0,
            influence="base images plus calibrated detector and visible CPU guides",
            note="No method replacement. The flow is derived from the original aperture, not a new view.",
            rows=report,
        ),
    )
    seal(d)
    print(
        {
            k: (v["status"], v.get("edit_px"), v.get("geometry_extreme"))
            for row in report.values()
            for k, v in row.items()
        }
    )


if __name__ == "__main__":
    import sys

    test(sys.argv[1])
