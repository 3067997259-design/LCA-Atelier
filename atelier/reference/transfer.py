"""Join four references by their jobs. Reject missing slots and arbitrary source replacement."""

import argparse
import sqlite3
import json
import math
import numpy as np
from ..common import new_run, save, digest, seal, verify
from ..c_measure import need, evidence
from .catalog import connect, SOURCE
from .fetch import RAW
from .fk import unit, LENGTH, angle
from . import fk


def limb(a, target, pole, upper, lower):
    direction = target - a
    dist = np.linalg.norm(direction)
    need(abs(upper - lower) < dist < upper + lower, "Out of reach")
    along = direction / dist
    plane = pole - a - np.dot(pole - a, along) * along
    need(np.linalg.norm(plane) > 1e-3, "Degenerate elbow")
    projection = (upper * upper + dist * dist - lower * lower) / (2 * dist)
    return (
        a
        + along * projection
        + unit(plane) * math.sqrt(max(0, upper * upper - projection**2))
    )


def align(y, x):
    y = unit(np.array(y, float))
    x = np.array(x, float)
    x = unit(x - x.dot(y) * y)
    need(np.linalg.norm(x) > 0.999, "Ambiguous orientation")
    return np.stack([x, y, np.cross(x, y)], axis=1)


def grasp(row):
    hand = json.loads(row["joints"])
    data = np.array(list(hand.values()))
    index = list(hand).index("IndexTip")
    thumb = list(hand).index("ThumbTip")
    center = (data[index] + data[thumb]) / 2
    rot = (
        align([0.31, 0.875, -0.37], [0.72, 0, 0.98])
        @ align(center, data[index] - data[thumb]).T
    )
    out = data @ rot.T * 0.60
    difference = np.linalg.norm(out[index] - out[thumb])
    need(4 <= difference <= 9, "Incompatible pinch")
    return hand, out, (out[index] + out[thumb]) / 2, float(difference)


def select(db, pose="hair", grip="Pinch", direction="soft", length=179, fall=0.09):
    db.row_factory = sqlite3.Row
    need(
        pose in ("hair", "chin", "cup", "stride", "lift", "wave", "desk", "seat"),
        "Unknown pose",
    )
    need(direction in ("soft", "warm", "hard"), "Unknown lighting")
    hand = db.execute("select * from hand where kind=?", (grip,)).fetchone()
    need(hand is not None, "No hand reference")
    # First pass keeps the target specific. Reject a different task until its contact point is defined.
    need(pose == "hair", "Hair-pin trial only; define a new contact target first")
    names, local, delta, gap = grasp(hand)
    target = np.array([-109.0, -30.0, 79.0])
    desired = target - delta
    candidates = []
    for row in db.execute(
        "select p.*,c.action,c.tags from pose p join clip c on p.clip=c.id where (' '||c.tags||' ') like ?",
        ("% " + pose + " %",),
    ):
        body = np.array(json.loads(row["xyz"]))
        distance = float(np.linalg.norm(body[14] - body[6] - desired))
        score = distance + max(0.0, row["elbowR"] - 125) * 0.5
        candidates.append((score, row, body))
    need(bool(candidates), "Missing arm sample")
    candidates.sort(key=lambda x: x[0])
    cost, source, joints = candidates[0]
    before = joints.copy()
    goal = joints[6] + target
    wrist = goal - delta
    joints[13] = limb(joints[12], wrist, joints[13], LENGTH[13], LENGTH[14])
    joints[14] = wrist
    handpts = local + wrist
    fingers = dict(zip(names, handpts.round(5).tolist(), strict=True))
    residual = np.linalg.norm(
        (np.array(fingers["ThumbTip"]) + fingers["IndexTip"]) / 2 - goal
    )
    old_error = float(np.linalg.norm(before[14] + delta - goal))
    lens = np.linalg.norm(joints[1:] - joints[fk.PARENT[1:]], axis=1)
    err = abs(lens - LENGTH[1:]).max()
    headclear = float(
        np.linalg.norm(
            (handpts - joints[6]) / np.array([96.0, 103.0, 87.0]), axis=1
        ).min()
    )
    need(err < 0.01 and residual < 0.001 and headclear > 1, "Pinch checks")
    span = LENGTH[14] / length
    need(0.64 <= span <= 0.94 and 0 <= fall <= 0.095, "Unsupported textile range")
    cloth = db.execute(
        "select * from cloth order by abs(span-?)+abs(drop_m-?)*2+abs(bend-.08)*.01 limit 1",
        (span, fall),
    ).fetchone()
    need(cloth is not None, "No textile")
    textile = np.array(json.loads(cloth["model"]))
    # The centerline gives a projected fold guide along the source arm. Fit each end separately.
    stripe = textile[len(textile) // 2]
    ab = stripe[-1] - stripe[0]
    along = (stripe - stripe[0]) @ ab / np.dot(ab, ab)
    depth = np.linalg.norm((stripe - stripe[0]) - along[:, None] * ab, axis=1)
    axis = unit(wrist - joints[13])
    gravity = np.array([0.0, -1.0, 0.0])
    normal = unit(gravity - gravity.dot(axis) * axis)
    cloth_curve = (
        joints[13]
        + along[:, None] * (wrist - joints[13])
        + normal * depth[:, None] * (length / 0.5)
    )
    need(
        np.max(np.abs(cloth_curve[[0, -1]] - joints[[13, 14]])) < 0.001, "Seam detached"
    )
    lights = {
        "soft": "abs(share-.18)+abs(r-b)*.5+abs(el-36)*.009",
        "warm": "abs(share-.27)+abs(r-b-.6)*.7+abs(el-14)*.009",
        "hard": "-share",
    }
    light = db.execute(
        "select * from light order by " + lights[direction] + " limit 1"
    ).fetchone()
    need(light is not None, "No light")
    energy = db.execute(
        "select hash from source where file=?", (light["file"],)
    ).fetchone()[0]
    need(digest(RAW / light["file"]) == energy, "Changed light")
    return dict(
        source=source["id"],
        action=source["action"],
        tags=source["tags"],
        seconds=source["seconds"],
        shortlist=[(a["id"], round(s, 1)) for s, a, _ in candidates[:5]],
        before=before.tolist(),
        after=joints.round(5).tolist(),
        hand_kind=grip,
        hand=fingers,
        goal=goal.round(5).tolist(),
        gap=round(gap, 3),
        checks=dict(
            wrist_delta=round(old_error, 4),
            pinch_residual=float(residual),
            min_hand_ellipsoid_ratio=headclear,
            bone_error=float(err),
            elbow_before_deg=source["elbowR"],
            elbow_after_deg=round(float(angle(*joints[12:15])), 2),
            elbow_delta=round(float(np.linalg.norm(before[13] - joints[13])), 2),
        ),
        cloth=cloth["id"],
        sag_mm=cloth["sag_mm"],
        length=length,
        curve=cloth_curve.round(5).tolist(),
        light=dict(light),
        light_hash=energy,
        identity=SOURCE,
        limitations="Numerical fingertip midpoint against a designated strand center, not friction or full self-collision. Curves are a guide, not a simulated sleeve. No training.",
    )


def build(library):
    src = evidence(library, "02d1-library")
    need(digest(RAW / "color.jpg") == SOURCE, "Original color reference changed")
    db = connect(src / "references.sqlite")
    baseline = select(db)
    warm = select(db, direction="warm")
    short = select(db, length=159)
    need(
        warm["light"] != baseline["light"]
        and warm["after"] == baseline["after"]
        and warm["hand"] == baseline["hand"]
        and warm["curve"] == baseline["curve"],
        "Light coupling",
    )
    need(
        short["cloth"] != baseline["cloth"]
        and short["after"] == baseline["after"]
        and short["light"] == baseline["light"]
        and short["curve"] != baseline["curve"],
        "Cloth coupling",
    )
    rejected = []
    for args in (
        dict(grip="Open"),
        dict(grip="Grab"),
        dict(grip="invented"),
        dict(pose="seat"),
        dict(length=120),
    ):
        try:
            select(db, **args)
        except ValueError as e:
            rejected.append([args, str(e)])
    need(len(rejected) == 5, "Missing rejection")
    db.close()
    out = new_run("02d1-transfer")
    save(
        out / "trial.json",
        dict(
            library=library,
            baseline=baseline,
            warm=warm,
            shorter=short,
            blocked=rejected,
            code=digest(__file__),
        ),
    )
    print(
        baseline["source"],
        baseline["cloth"],
        baseline["light"]["file"],
        warm["light"]["file"],
        baseline["checks"],
    )
    seal(out)
    print("TRANSFER", out.name, verify(out))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", required=True)
    build(**vars(ap.parse_args()))
