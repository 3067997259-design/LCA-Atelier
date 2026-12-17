"""Unscored extension of the insertion. Release the hand without moving the paper.

Input is a previously authored stack, not a sample and not the historical
story. The grip motion is measured in the new scene from plate alpha only.
No new contact points are drawn or supplied by the caller. The paper, the
cover, the supporting hand, and the page remain frozen through the release.
"""

import time
import shutil
import argparse

from PIL import Image
import numpy as np
import cv2

from ..common import verify
from .session import WORK, read, save, seal, scoped, digest, utc, check
from .sequence import parts, strip
from .plates import changes, save_ora, pixel_sha
from .pigment import overlay, aplane, shadow
from .motion import smooth

BASE = WORK / "exploration/insert-01"
MOVABLE = {14, 15, 18, 19, 20}


def bound(a):
    y, x = np.where(a > 0.55)
    return int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1


def locate(f):
    """Find the visible thumbnail, overlap and the point where the thumb
    rejoins the palm toward the cuff. These are construction points only.
    """
    index = aplane(f[15])
    thumb = aplane(f[19])
    cuff = aplane(f[20])
    paper = aplane(f[16])
    tx, ty, tx2, ty2 = bound(thumb)
    edge = bound(cuff)[0]
    width = bound(paper)[2] - bound(paper)[0]
    rows, cols = np.nonzero(index * thumb * paper > 0.95)
    mid = [float(cols.mean()), float(rows.mean())]
    reach = edge - tx
    x0 = round(tx + reach * 0.871)
    web = np.flatnonzero(((thumb[:, x0] * index[:, x0]) > 0.92))
    check(len(web) > 24 and reach > width, "Missing grip or hinge")
    y0 = float(np.percentile(web, 54))
    pad = int(
        np.median((thumb[:, tx + round(reach * 0.077) : tx + round(reach * 0.212)] > 0.55).sum(axis=0))
    )
    return dict(
        start=tx,
        tip_width=pad,
        hinge=[x0, y0],
        thumb_box=[tx, ty, tx2, ty2],
        wrist=edge,
        jaw=len(rows),
        contact=mid,
        run=reach,
        card_width=width,
    )


def turn(thumb, hinge, reach, degrees):
    """Rotate the opposed thumb about its joint. Keep the connected palm
    patch fixed near the sleeve. Integrate backward in the small joint zone.
    """
    if not degrees:
        return thumb
    cx, cy = hinge
    x0, y0, x1, y1 = thumb.getbbox()
    left = max(0, round(x0 - reach * 0.32))
    top = max(0, round(y0 - reach * 0.29))
    end = min(thumb.height, round(y1 + reach * 0.72))
    yy, xx = np.mgrid[top:end, left : thumb.width].astype(np.float32)
    mx = xx - cx
    my = yy - cy
    radius = np.hypot(mx, my)
    # Ease by angle rather than by x. The derivative of an x gate at the
    # far canvas edge can otherwise reverse orientation, even in empty air.
    ax = -mx / np.maximum(radius, 1.0)
    strength = smooth((radius - 0.155 * reach) / (0.457 * reach)) * smooth((0.063 + ax) / 0.908)
    theta = np.radians(degrees) * strength
    s, c = np.sin(theta), np.cos(theta)
    mapx = cx + mx * c + my * s
    mapy = cy + my * c - mx * s
    # The joint must not double back over itself.
    xy, xxi = np.gradient(mapx)
    yyi, yx = np.gradient(mapy)
    determinant = xxi * yyi - xy * yx
    check(np.min(determinant) > 0.12, "Joint inversion")
    moved = cv2.remap(
        np.asarray(thumb.convert("RGBa")),
        np.float32(mapx),
        np.float32(mapy),
        cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
    )
    img = Image.new("RGBA", thumb.size)
    img.paste(Image.fromarray(moved, "RGBa").convert("RGBA"), (left, top))
    return img


def move(p, delta):
    result = Image.new("RGBA", p.size)
    result.paste(p, delta)
    return result


def finger_metrics(index, thumb, thickness):
    x0 = max(bound(index)[0], bound(thumb)[0])
    x1 = x0 + round(0.214 * thickness)
    a = index[:, x0:x1] > 0.60
    b = thumb[:, x0:x1] > 0.60
    hit = a.any(axis=0) & b.any(axis=0)
    near_top = b.argmax(axis=0)[hit]
    far_bottom = a.shape[0] - a[::-1].argmax(axis=0)[hit]
    gap = near_top - far_bottom
    return (
        None
        if not len(gap)
        else dict(
            x=[x0, x1], columns=len(gap), min=float(gap.min()), mean=float(gap.mean()), max=float(gap.max())
        )
    )


def render_pose(layers, record, q, command):
    d, h, rotation = command
    f = {i: im for i, (_, im) in layers.items()}
    clean = f.copy()
    card = aplane(f[16])
    index, thumb, cuff = f[15], f[19], f[20]
    original = overlay(*(clean[i] for i in sorted(clean)))
    dt = q["tip_width"]
    if d is None:
        for k in MOVABLE:
            f[k] = Image.new("RGBA", original.size)
        delta = None
        gap = None
    else:
        delta = (round(d * dt), round(-h * dt))
        # The short edge seen under the card was designed for a bent
        # finger. Split the opening between the two sides of the pinch.
        thumb = turn(thumb, q["hinge"], q["run"], rotation * 0.625)
        index = turn(index, q["hinge"], q["run"], -rotation * 0.375)
        f[15], f[19], f[20] = [move(p, delta) for p in (index, thumb, cuff)]
        gap = finger_metrics(aplane(f[15]), aplane(f[19]), dt)
        if any(command):
            place = overlay(f[15], f[19], f[20])
            lift = min(1, d * 0.62)
            f[14] = shadow(
                place,
                round(20 + lift * 7),
                round(40 + lift * 19),
                round(23 + lift * 8),
                0.27 - 0.083 * lift,
            )
            f[18] = shadow(
                f[19],
                -3,
                round(5 + lift * 7),
                round(4 + lift * 4),
                0.47 - 0.201 * lift,
                clip=card + aplane(f[15]),
            )
    visible = overlay(*(f[i] for i in sorted(f)))
    change = changes(visible, original)
    cap = np.zeros_like(change, bool)
    for k in MOVABLE:
        cap |= (aplane(f[k]) + aplane(clean[k])) > 0
    # Book and desk must have the same hashed layer bytes. Their appearance
    # may change locally due to a moved shadow and removal of occlusion.
    frozen = {k: pixel_sha(f[k]) for k in [3, 4, 6, 8, 10, 12, 16, 17]}
    check(all(f[k] is clean[k] for k in set(f) - MOVABLE), "Paper layer changed")
    grip = aplane(f[15]) * aplane(f[19]) * card
    hand = aplane(f[15]) + aplane(f[19]) + aplane(f[20])
    yy, xx = np.mgrid[: hand.shape[0], : hand.shape[1]]
    hx, hy = record["hole"]
    inside = (xx - hx) ** 2 + (yy - hy) ** 2 < 7**2
    count = int(((hand > 0.071) & (card > 0.5)).sum())
    covering = aplane(f[19]) + aplane(f[20])
    mask = Image.fromarray((cap * 255).astype(np.uint8))
    info = dict(
        translation=delta,
        angle=rotation,
        finger_gap=gap,
        grip=int((grip > 0.95).sum()),
        contact_buried=int(((grip > 0.95) & (aplane(f[10]) > 0.5)).sum()),
        overlapping=count,
        occluded=int(((covering > 0.5) & (card > 0.95)).sum()),
        exposed=int(((card > 0.95) & (covering < 0.08)).sum()),
        hole_changed=int(change[inside].sum()),
        hole_over_hand=int(((hand > 0.1) & inside).sum()),
        diff=int(change.sum()),
        outside=int((change & ~cap).sum()),
        box=mask.getbbox(),
        fixed=frozen,
        rendered=pixel_sha(visible),
    )
    return [(layers[i][0], f[i]) for i in sorted(f)], visible, info, mask


def pack(out, layers, sets, records):
    from ..canvas import read_ora, render

    # Interleave stationary sheets with three movable right-hand exposures.
    # This keeps the far fingers behind the card and the thumb in front.
    all_parts = []
    lookup = {}
    for n, (title, layer) in sorted(layers.items()):
        if n in MOVABLE:
            for pose, materials in sets.items():
                key = pose + " / " + title
                lookup[key] = pose
                all_parts.append((key, materials[n], pose == "open"))
        else:
            all_parts.append((title, layer, True))
    upright = save_ora(out, "unpinch", all_parts)
    check(pixel_sha(upright) == records["open"]["rendered"], "Incorrect default")
    size, stock = read_ora(out / "unpinch.ora")
    check(len(stock) == 31, "Unexpected exposure")
    proof = []
    for step in ("push", "loose", "open", "free", "open", "push"):
        for plate in stock:
            plate.visible = plate.name not in lookup or lookup[plate.name] == step
        image = render(size, stock)
        delta = int(changes(image, Image.open(out / (step + ".png"))).sum())
        check(not delta and pixel_sha(image) == records[step]["rendered"], "Pose drift")
        proof.append(dict(state=step, difference=delta))
    return dict(states=lookup, active="open", checks=proof, layers=len(stock))


def main(tag, chosen=False):
    t = time.monotonic()
    verify(BASE)
    out = scoped(WORK / "exploration", tag)
    out.mkdir()
    shutil.copyfile(__file__, out / "release.py")
    src = BASE / "deeper.ora"
    layers, initial = parts(src)
    ref = read(BASE / "report.json")["frames"][-1]
    q = locate({i: a for i, (_, a) in layers.items()})
    print(q, flush=True)
    program = {
        "push": (0.0, 0.0, 0.0),
        "loose": (0.568, 0.348, -6.0),
        "open": (1.512, 0.879, -18.0),
        "free": (None, None, None),
    }
    rows = {}
    sets = {}
    poses = []
    for k, cmd in program.items():
        stack, pose, data, mask = render_pose(layers, ref, q, cmd)
        if k == "push":
            check(not changes(pose, initial).any() and data["grip"] == ref["pressure"], "Incorrect start")
        if chosen:
            if k != "free":
                sets[k] = {i: stack[i - 1][1] for i in MOVABLE}
            mask.save(out / (k + "-region.png"))
        pose.save(out / (k + ".png"))
        rows[k] = data
        poses.append(pose)
        print(
            k,
            data["grip"],
            data["occluded"],
            data["overlapping"],
            data["hole_changed"],
            data["finger_gap"],
            flush=True,
        )
    strip(poses, (529, 35, 1024, 430), 434).save(out / "detail.png")
    strip(poses, (0, 0, 1024, 1024), 390).save(out / "sheet.png")
    check(all(v["fixed"] == rows["push"]["fixed"] and v["outside"] == 0 for v in rows.values()), "Drift")
    trial = None
    if chosen:
        check(
            rows["open"]["overlapping"] == 0 and rows["open"]["finger_gap"]["min"] > 0,
            "Hand did not let go",
        )
        check(all(v["hole_over_hand"] == 0 for v in rows.values()), "Hole obscured")
        check(
            rows["free"]["exposed"] == rows["open"]["exposed"]
            and rows["open"]["exposed"] > rows["loose"]["exposed"] > rows["push"]["exposed"],
            "Inconsistent release",
        )
        trial = pack(out, layers, sets, rows)
        strip(
            [Image.open(BASE / "frame-1.png"), poses[0], poses[2], poses[3]], (0, 0, 1024, 1024), 407
        ).save(out / "story.png")
        # A shadow sliding away can change the desk inside the hole. The
        # aperture itself must not move. Compare with right-hand shadows off.
        hx, hy = ref["hole"]
        yy, xx = np.mgrid[:1024, :1024]
        hole = (xx - hx) ** 2 + (yy - hy) ** 2 < 7**2
        unmoved = poses[-1]
        for k in program:
            extra = sets.get(k, {})
            clean = overlay(
                *(
                    extra.get(n, plate)
                    for n, (_, plate) in sorted(layers.items())
                    if n not in MOVABLE or n in extra and n not in (14, 18)
                )
            )
            delta = changes(unmoved, clean)
            rows[k]["unshadowed_hole_delta"] = int(delta[hole].sum())
        check(all(v["unshadowed_hole_delta"] == 0 for v in rows.values()), "Hole shifted")
    save(
        out / "report.json",
        dict(
            at=utc(),
            insertion=digest(src),
            points=q,
            states=rows,
            exposures=trial,
            seconds=time.monotonic() - t,
            delivery=chosen,
            model=0,
            note="Post-trial, original self-authored book only. No D100 turning or removal. 2D overlap checks only.",
        ),
    )
    seal(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    p.add_argument("--delivery", action="store_true")
    opt = p.parse_args()
    main(opt.tag, opt.delivery)
