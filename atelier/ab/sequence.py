"""Unscored three-panel test. Read a saved scene, never the sampled pictures.

The same grip and bookmark travel along the long axis. The top page must
occlude a growing share of the card. No release, D100 or withdrawal drawn.
"""

import time
import shutil
import sys

import cv2
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .book import split
from .pigment import overlay, shadow, aplane
from .plates import save_ora, changes, grow
from .session import WORK, read, save, digest, seal, utc, check, scoped
from .motion import smooth


def parts(path):
    size, stack = read_ora(path)
    layers = {}
    for k in stack[::-1]:
        canvas = Image.new("RGBA", size)
        canvas.paste(k.image, (k.x, k.y))
        layers[int(k.name.split()[0])] = (k.name, canvas)
    check(len(layers) == 21 and size == (1024, 1024), "Unexpected layer tree")
    return layers, render(size, stack)


def shift(p, dx, dy, edge=False):
    if edge and dx < 0:
        # The sleeve continued beyond the original cut. Retain the edge
        # column while relaxing horizontal sleeve displacement at the crop.
        y, x = np.mgrid[:1024, :1024].astype(np.float32)
        mx = x - dx * smooth((1023 - x) / 118.0)
        my = y - dy
        data = cv2.remap(np.asarray(p.convert("RGBa")), mx, my, cv2.INTER_LINEAR)
        return Image.fromarray(data, "RGBa").convert("RGBA")
    q = Image.new("RGBA", p.size)
    q.paste(p, (dx, dy))
    return q


def scene(frames, facts, dy):
    f = {i: p for i, (_, p) in frames.items()}
    t = np.array(facts["features"])
    slope = (t[1, 0] - t[0, 0]) / (t[1, 1] - t[0, 1])
    dx = round(float(dy * slope))
    card = shift(overlay(f[8], f[16]), dx, dy)
    hand, thumb, cuff = [shift(f[i], dx, dy, True) for i in (15, 19, 20)]
    bottom, upper = aplane(f[6]), aplane(f[10])
    visible, hidden = split(card, upper > 0.5)
    grip = aplane(thumb) * aplane(visible) * aplane(hand)
    edge = grow(upper > 0.5, 4) & (aplane(visible) > 0.5)
    hole = t[0] + [dx, dy]
    y, x = np.mgrid[:1024, :1024]
    inside = ((x - hole[0]) ** 2 + (y - hole[1]) ** 2) < 7**2
    check(inside.any() and not ((aplane(thumb) + aplane(card))[inside] > 0.14).any(), "Hole covered")
    film = aplane(visible)
    pressure = aplane(thumb) * aplane(card) * aplane(hand)
    held = grip > 0.95
    check(held.any(), "No grip")
    partial = int(((pressure > 0.95) & (upper > 0.5)).sum())
    f.update(
        {
            7: shadow(card, 9, 15, 8, 0.27, clip=bottom),
            8: hidden,
            9: overlay(
                shadow(f[10], 5, 10, 7, 0.23), shadow(f[10], 9, -12, 10, 0.19, clip=bottom + aplane(card))
            ),
            14: shadow(overlay(hand, thumb, cuff), 20, 40, 23, 0.27),
            15: hand,
            16: visible,
            17: shadow(f[10], 6, -8, 7, 0.21, clip=film),
            18: shadow(thumb, -3, 5, 4, 0.47, clip=film + aplane(hand)),
            19: thumb,
            20: cuff,
        }
    )
    data = dict(
        dx=dx,
        dy=dy,
        hole=hole.tolist(),
        edge_y=float(y[edge].mean()),
        pinch_y=float(y[held].mean()),
        pressure=int(held.sum()),
        contact_buried=partial,
        entry=int(edge.sum()),
        hidden=int((aplane(hidden) * bottom > 0.5).sum()),
        exposed=int(((film > 0.95) & (aplane(thumb) < 0.08)).sum()),
    )
    check(data["entry"] > 150 and data["exposed"] > 3800 and data["pressure"] > 300, "Missing area")
    check(data["hole"][1] < data["pinch_y"] < data["edge_y"], "Grip overlaps page")
    return [(frames[i][0], f[i]) for i in sorted(f)], data


def strip(pics, box, side):
    dx, dy = box[2] - box[0], box[3] - box[1]
    height = int(round(dy * side / dx))
    gap = round(side * 0.026)
    out = Image.new("RGB", (side * len(pics) + (len(pics) - 1) * gap, height), (245, 243, 235))
    for i, pic in enumerate(pics):
        out.paste(pic.crop(box).resize((side, height), Image.Resampling.LANCZOS), (i * (side + gap), 0))
    return out


def run(name, depth=56):
    t = time.monotonic()
    base = WORK / "scene"
    verify(base)
    verify(WORK / "decisions/insert")
    p = scoped(WORK / "exploration", name)
    p.mkdir()
    shutil.copyfile(__file__, p / "sequence.py")
    sample = read(base / "report.json")["frames"][1]
    layers, initial = parts(base / "proposal.ora")
    check(not changes(initial, Image.open(base / "proposal.png")).any(), "Scene reconstruction")
    rows = []
    images = []
    for i, dy in enumerate([-68, 0, depth]):
        stack, data = scene(layers, sample, dy)
        pic = overlay(*(a for _, a in stack))
        if i < 2:
            compare = Image.open(base / ("approach.png" if i == 0 else "proposal.png"))
            data["reference_diff"] = int(changes(compare, pic).sum())
        else:
            rebuilt = save_ora(p, "deeper", stack)
            check(not changes(pic, rebuilt).any(), "Edited layer mismatch")
        pic.save(p / ("frame-%d.png" % (i + 1)))
        images.append(pic)
        rows.append(data)
    strip(images, (0, 0, 1024, 1024), 510).save(p / "three.png")
    strip(images, (435, 0, 957, 413), 510).save(p / "grip.png")
    stable = all(q["pressure"] == sample["contact_pixels"] and q["contact_buried"] == 0 for q in rows)
    direction = all(
        rows[i]["hidden"] < rows[i + 1]["hidden"] and rows[i]["exposed"] > rows[i + 1]["exposed"]
        for i in (0, 1)
    )
    check(direction, "Inverted direction")
    save(
        p / "report.json",
        dict(
            at=utc(),
            base=digest(base / "proposal.ora"),
            use="After anonymous review of sampled frames. No further model calls. No change to main score.",
            pressure_stable=stable,
            insertion_direction=direction,
            frames=rows,
            elapsed=time.monotonic() - t,
        ),
    )
    seal(p)
    print(stable, direction, rows)


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 56)
