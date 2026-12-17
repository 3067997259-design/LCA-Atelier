"""Post-trial A1 study, using original line planes and the archived landmarks.

No additional point annotations, no reference colour image, no neural model.
Not eligible for primary comparisons or promotion to the expression parent.
"""

from pathlib import Path
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from .session import WORK, source, save, digest, utc, scoped
from .plates import quant, shrink
from .flat import (
    marks,
    coord,
    curve_distance,
    RGB,
    PAPER,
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
    PIN,
    UNDONE,
)


def source_data():
    lab = np.array(Image.open(WORK / "flat/labels.png"))
    ink = np.array(Image.open(source("ink")).getchannel("A"), np.float32)
    blue = np.array(Image.open(source("blue")).getchannel("A"), np.float32)
    joins = np.array(Image.open(WORK / "flat/joins.png"), np.float32)
    return lab, ink, blue, joins


def unary(lab, ink, blue, joins, variant=1):
    p = marks()
    x, y, c, u, v, d, lx, ly = coord(lab.shape, p)
    right = np.array([d, 0], np.float32)
    down = np.array([0, d], np.float32)

    def bone(*pts):
        return curve_distance(x, y, *pts) / d

    s = 0.5 * (p["R_shoulder"] + p["L_shoulder"])
    ch = p["chin"]
    center = (p["L_grip"] + p["R_grip"]) * 0.5
    quiet = np.maximum(ink, blue) < 40
    # Small sketch gaps at the silhouette are genuine ambiguities. Use two
    # independent broad priors and exterior reachability instead of drawing lines.
    combined = np.maximum.reduce(
        [np.clip(ink / 99, 0, 1), np.clip(blue / 114, 0, 1) * 0.91, np.clip(joins / 142, 0, 1) * 0.63]
    )
    combined = np.clip(cv2.GaussianBlur(combined, (0, 0), 0.62) * 1.24, 0, 1)
    weights = np.zeros((*lab.shape, UNDONE), np.float32)

    def add(k, area, amount):
        weights[:, :, k] += area.astype(np.float32) * amount

    def wide(k, area, amount, inner=4):
        add(k, shrink(area, inner), amount)

    # Unary bias toward the old segmentation. Loosen groups that were
    # demonstrably merged with other materials, even if marked "certain".
    for k in range(UNDONE):
        add(k, (lab == k) & quiet, 0.0025 if k not in [PAPER, BOW] else 0.0065)
    # Keep the observed face, ear, eye, clip and top hair in the existing grid.
    low = y - ch[1]
    for k in (FACE, EAR, EYE, IRIS, PIN, BOW):
        wide(k, lab == k, 0.062, 2)
    wide(HAIR, (lab == HAIR) & (low < 0), 0.038)
    far_exterior = shrink(lab == PAPER, 10)
    add(PAPER, far_exterior, 0.34)
    # Locked volume above the crown. A paper polygon never substitutes for
    # the faint outline of the bow.
    head = ((x - 0.5 * (p["crown"][0] + ch[0])) / (d * 1.54)) ** 2 + (
        (y - 0.5 * (p["crown"][1] + ch[1])) / (d * 1.42)
    ) ** 2 < 1
    wide(HAIR, head & ~np.isin(lab, [FACE, IRIS, EYE, EAR, PIN]) & (lab != BOW), 0.015)
    wide(BOW, (lab == BOW) & (x > p["ear"][0]), 0.026)
    # The hair behind the far jaw is not white paper.
    jaw_hair = bone(p["R_cheek"] - 0.31 * right, p["R_shoulder"], p["R_grip"])
    add(HAIR, (jaw_hair < 0.30) & (ly > 0.48) & (y < p["R_grip"][1]), 0.028)
    # Sleeves follow the line between shoulder and elbow, not the locks.
    for key in ("R", "L"):
        grip = p[key + "_grip"]
        shoulder = p[key + "_shoulder"]
        tip = p[key + "_lock"]
        arm = p["L_elbow"] - grip if key == "L" else (p["R_lock"] - grip) - 0.27 * right
        unit = arm * (d / np.linalg.norm(arm))
        elbow = p["L_elbow"] if key == "L" else grip + 1.35 * unit
        hand = bone(grip - 0.16 * unit, grip + 0.49 * unit)
        fore = bone(grip + 0.89 * unit, elbow)
        cuff = bone(grip + 0.67 * unit, grip + 0.95 * unit)
        # On the far side the sleeve does not occupy the whole shoulder.
        if key == "L":
            upper = bone(shoulder + 0.10 * down, elbow)
            wide(TOP, (upper < 0.47) & (low > 0), 0.024)
        wide(TOP, fore < 0.425, 0.040)
        wide(TOP, cuff < 0.335, 0.030)
        wide(HAND, hand < 0.28, 0.068, 3)
        # Preserve the lead lock on the inner side of the grip as it crosses
        # the sleeved arm. All control locations derive from the archived grip.
        direction = 1 if key == "R" else -1
        axis = tip - grip
        mid = grip + axis * 0.46 + right * (0.20 * direction)
        edge = grip + 0.23 * direction * right
        trailing = bone(edge, mid, tip + 0.115 * direction * right)
        wide(HAIR, (trailing < 0.139) & (hand > 0.22), 0.081, 1)
        if key == "R":
            root = p["R_cheek"] - 0.62 * right
            side = grip - 0.63 * right
            left_mass = bone(root, side, tip - 1.04 * right, tip - 0.68 * right + 0.66 * down)
            add(HAIR, (left_mass < 0.41) & (lab != PAPER) & (fore > 0.48) & (hand > 0.33), 0.042)
        else:
            leading = bone(p["ear"] - 0.19 * right, shoulder - 0.27 * right, grip + 0.29 * right)
            wide(HAIR, (leading < 0.32) & (y > p["ear"][1]) & (hand > 0.34), 0.020)
    # A line-derived uniform proposal. Contact between the two visible locks
    # determines the collar notch, prior to any tonal rendering.
    centerline = bone(s, p["navel"])
    neck = bone(ch + 0.14 * down, center - 0.18 * down)
    opening = (y > ch[1]) & (y < center[1] - 0.10 * d) & (centerline < 0.61)
    add(NECK, (neck < 0.34) & opening, 0.042)
    stripes = bone(p["R_shoulder"] + 0.10 * right, center, p["L_shoulder"] - 0.12 * right)
    add(COLLAR, (stripes < 0.132) & (neck > 0.21) & (low > 0), 0.079)
    tie = bone(center, p["sailor"] - 0.22 * right, p["sailor"] + 0.22 * down)
    knot = np.hypot(x - center[0], y - center[1]) < 0.237 * d
    wide(TIE, (tie < 0.205) | knot, 0.043)
    body = (centerline < 1.16) & (y > center[1] + 0.23 * d) & (y < p["hem"][1] - 0.05 * d)
    wide(TOP, body & (tie > 0.29), 0.031)
    wide(NECK, (y > p["hem"][1] + 0.086 * d) & (centerline < 1.08) & (lab != PAPER), 0.047)
    # The interior of a stroke carries little independent colour evidence.
    weights *= np.clip((1.0 - combined) * 1.21, 0.018, 1)[:, :, None]
    return weights, combined


def prepare(name):
    d = scoped(WORK / "exploration", name)
    d.mkdir(parents=True)
    t = time.monotonic()
    lab, ink, blue, j = source_data()
    weights, h = unary(lab, ink, blue, j)
    if name != "wash-01":
        from .hairfield import revise

        weights, info, hair, hands = revise(weights, lab, ink, blue, marks())
        save(d / "locks.json", info)
        Image.fromarray(np.uint8(hair) * 255).save(d / "hair.png")
        Image.fromarray(np.uint8(hands) * 255).save(d / "hands.png")
        shutil.copyfile(Path(__file__).with_name("hairfield.py"), d / "hairfield.py")
        if name != "wash-02":
            from .seams import adjust

            weights, head, front, sleeve = adjust(weights, lab, ink, blue, hair, marks())
            for label, area in (("bow", head), ("palm", front), ("forearm", sleeve)):
                Image.fromarray(np.uint8(area) * 255).save(d / (label + ".png"))
            shutil.copyfile(Path(__file__).with_name("seams.py"), d / "seams.py")
            if name != "wash-03":
                from .fabric import tailoring

                weights = tailoring(weights, lab, ink, blue, hair, hands, marks())
                shutil.copyfile(Path(__file__).with_name("fabric.py"), d / "fabric.py")
    w, hp = (weights.shape[1] // 2, weights.shape[0] // 2)
    scores = np.stack(
        [cv2.resize(f, (w, hp), interpolation=cv2.INTER_AREA) for f in weights.transpose(2, 0, 1)], 2
    )
    edge = cv2.resize(h, (w, hp), interpolation=cv2.INTER_AREA)
    np.savez_compressed(d / "unaries.npz", seeds=scores * 3, barriers=edge)
    Image.fromarray(quant(h * 255)).save(d / "conductance-barrier.png")
    Image.fromarray(np.where((weights.max(2) > 0)[:, :, None], RGB[weights.argmax(2)], np.uint8(255))).save(
        d / "influence.png"
    )
    save(
        d / "origin.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            strength=8.1,
            weights=digest(d / "unaries.npz"),
            input=f"frozen graphite, blue construction, {len(marks())} legacy positions, old flat, no painted reference",
            calibration="post-test investigation of the A1 errors",
            tier="unscored CPU study",
            extra_samples=0,
        ),
    )
    shutil.copyfile(__file__, d / "prepare.py")
    print(name, w, hp, round(time.monotonic() - t, 2))
