"""How far can correcting *only roll* take the blind failures?

No other candidate donates pixels. No attempt to synthesize the invisible
cheek or fix a clip by reflecting a head. A roll-corrected head with yaw is
still a bad frontal. Operate on every eligible frame in the same fashion.
"""

import math
import shutil
import sys
import time
import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, utc, save, seal, read, digest, scoped
from .plates import rgb, rgba, changes, pixel_sha, diff_plate, save_ora
from .motion import smooth, determinant
from .sight import pair_lids, proof
from .blind import board


def estimate_joint(im, est):
    """Look for the upslope of the lower jaw, in the tilted frame.
    Exclude lips near the centre. Return only a plane for the transition.
    """
    c0, c1 = est["mid"]
    d = est["distance"]
    roll = math.radians(est["tilt"])
    luma = cv2.cvtColor(rgb(im), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(luma, 42, 101)
    edge = cv2.GaussianBlur(edges.astype(np.float32) / 255, (0, 0), 2.7)
    x = np.linspace(-0.423, 0.423, 95)
    ht = np.linspace(0.82, 1.36, 80)
    u, v = np.meshgrid(ht, np.linspace(0.21, 0.61, 12))
    y = u.reshape(-1, 1) - np.abs(x) * v.reshape(-1, 1)
    cc = math.cos(roll)
    ss = math.sin(roll)
    X = c0 + d * (x * cc - y * ss)
    Y = c1 + d * (y * cc + x * ss)
    rays = cv2.remap(edge, X.astype(np.float32), Y.astype(np.float32), cv2.INTER_LINEAR)
    score = rays.mean(axis=1) + 0.62 * np.minimum(rays[:, :47].mean(axis=1), rays[:, 48:].mean(axis=1))
    idx = score.argmax()
    return dict(
        x=float(c0 - d * ss * u.ravel()[idx]),
        y=float(c1 + d * cc * u.ravel()[idx]),
        jaw=float(u.ravel()[idx]),
        strength=float(score[idx]),
    )


def displacement(shape, estimate, weld, level=1.0):
    # Rotation maps the target back into a single source exposure. Body
    # and canvas boundaries meet it through a smooth transition outside the jaw.
    h, w = shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    cx, cy = weld["x"], weld["y"]
    d = estimate["distance"]
    roll = math.radians(estimate["tilt"])
    dx = xx - cx
    dy = yy - cy
    shoulder = 1.0 - smooth((dy / d - 0.082 + 0.12 * np.abs(dx / d)) / 0.833)
    left = np.minimum(xx, w - 1 - xx)
    vert = np.minimum(yy, h - 1 - yy)
    margin = smooth(left / max(0.040 * w, 1.74 * abs(roll) * cy)) * smooth(
        vert / max(0.065 * h, 1.31 * abs(roll) * w * 0.5)
    )
    step = shoulder * margin * level * roll
    c = np.cos(step)
    s = np.sin(step)
    mx = xx + dx * (c - 1) - dy * s
    my = yy + dy * (c - 1) + dx * s
    j = determinant(mx, my)
    top = (yy < cy + 0.002 * d) & (np.abs(dx) < 0.83 * d) & (yy > cy - 1.87 * d)
    well = (shoulder > 0.999) & (margin > 0.999)
    centre = (np.abs(dx) < 0.67 * d) & (np.abs(yy - estimate["mid"][1]) < 0.74 * d)
    return (
        mx,
        my,
        dict(
            min_j=float(j.min()),
            max_j=float(j.max()),
            saturated=float(well[top].mean()),
            core_rigid=float(well[centre].mean()),
            outside=int(((mx < -0.001) | (my < -0.001) | (mx > w - 0.999) | (my > h - 0.999)).sum()),
        ),
    )


def compensate(base, obs):
    jaw = estimate_joint(base, obs)
    entry = dict(jaw=jaw, initial=obs["tilt"], confidence=obs["grade"])
    if abs(obs["tilt"]) < 2:
        return base, dict(**entry, corrected=False, reason="within two degrees")
    if abs(obs["tilt"]) > 13 or jaw["strength"] < 0.046:
        return base, dict(**entry, corrected=False, reason="weak joint or large roll")
    for amplitude in (1.0, 0.85, 0.7, 0.55):
        x, y, v = displacement(base.size[::-1], obs, jaw, amplitude)
        if v["min_j"] > 0.22 and v["max_j"] < 4 and v["outside"] == 0:
            break
    else:
        return base, dict(**entry, corrected=False, reason="extreme geometry", transform=v)
    pixels = rgb(base)
    proposed = cv2.remap(pixels, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LANCZOS4)
    result = Image.fromarray(proposed).convert("RGBA")
    total = changes(base, result)
    after = pair_lids(result)
    return result, dict(
        **entry,
        corrected=True,
        actual_change=int(total.sum()),
        final=after["tilt"],
        remeasure=after,
        transform=v,
        amplitude=amplitude,
    )


def run(name, from_lids="sight-01"):
    t = time.monotonic()
    home = scoped(WORK / "exploration", name)
    source = WORK / "exploration" / from_lids
    verify(source)
    home.mkdir()
    rows = read(source / "check.json")["rows"]
    data = {}
    images = {}
    labels = {}
    for key, item in sorted(rows.items()):
        q = WORK / "portraits" / key
        verify(q)
        base = Image.open(q / "portrait.png").convert("RGBA")
        after, stats = compensate(base, item["contour"])
        data[key] = stats
        tag = key + "-base"
        images[tag] = base
        labels[tag] = key + "   %.1f" % stats["initial"]
        images[key] = after
        labels[key] = "unchanged"
        if stats["corrected"]:
            labels[key] = "roll only   %.1f" % stats["final"]
            delta = changes(base, after)
            patch = rgba(rgb(after), 255 * delta)
            replay = save_ora(home, key, [("parent", base), ("in-plane only", patch)])
            check(pixel_sha(replay) == pixel_sha(after), "Recovery drift")
            proof(after, stats["remeasure"]).save(home / (key + "-check.png"))
            diff_plate(base, after).save(home / (key + "-change.png"))
        print(labels[tag], labels[key])
    board(home / "board.png", images, 6, 271, labels)
    shutil.copyfile(__file__, home / "source.py")
    save(
        home / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            inputs=digest(source / "SHA256.json"),
            note="After main scoring. Only roll, no recognition of pitch, yaw or face identity. No sampling or inherited acceptance.",
            rows=data,
        ),
    )
    seal(home)


if __name__ == "__main__":
    run(sys.argv[1])
