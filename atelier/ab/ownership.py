"""Do the blue and graphite contours agree at the two grips?

Only measure alternative underpainting situations where a compact pocket
in the construction drawing already overlaps an assigned hand or sleeve.
No eye, outline, fingers, hair curves or anchor points are drawn.
"""

import sys
import time
import shutil

import cv2
import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .session import read, save, check, utc, digest, seal, scoped
from .focus import HOME
from .flat import HAND, TOP, HAIR, IRIS, NAMES
from .plates import ellipse, rgba, save_ora, changes, pixel_sha
from .glaze import blurred, smooth, COLOURS, spread


def vote(blue, prior, d):
    weights = {k: np.zeros_like(blue) for k in (HAND, TOP)}
    tested = []
    for t in [14, 22, 34, 48, 64]:
        for r in [0.019, 0.041, 0.067, 0.092]:
            radius = round(r * d)
            lines = cv2.morphologyEx((blue >= t).astype(np.uint8), cv2.MORPH_CLOSE, ellipse(radius))
            n, labels, st, c = cv2.connectedComponentsWithStats(1 - lines, connectivity=4)
            eligible = {k: [] for k in weights}
            for i in range(1, n):
                area = st[i, 4]
                if not 0.041 * d * d < area < 2.841 * d * d:
                    continue
                if st[i, 0] == 0 or st[i, 1] == 0:
                    continue
                owned = prior[labels == i].mean(axis=0)
                best = int(owned.argmax())
                if best not in weights:
                    continue
                if best == TOP and (area < 0.56 * d * d or owned[best] < 0.726):
                    continue
                if best == HAND and owned[best] < 0.348:
                    continue
                eligible[best].append(i)
            matched = {}
            for k, items in eligible.items():
                matched[NAMES[k]] = [dict(point=c[j].tolist(), area=int(st[j, 4])) for j in items]
                owners = np.isin(labels, items).astype("uint8")
                weights[k] += cv2.dilate(owners, ellipse(round(0.032 * d)))
            tested.append(dict(threshold=t, radius=radius, regions=matched))
    return {k: v / len(tested) for k, v in weights.items()}, tested


def panel(images, box):
    w, h = box[2] - box[0], box[3] - box[1]
    out = Image.new("RGB", (2 * w + 30, 2 * h + 30), "#ede9df")
    for i, im in enumerate(images):
        out.paste(im.convert("RGB").crop(box), (10 + (w + 10) * (i % 2), 10 + (h + 10) * (i // 2)))
    return out


def experiment(tag):
    started = time.perf_counter()
    d = scoped(HOME, tag)
    d.mkdir()
    shutil.copyfile(__file__, d / "source.py")
    keep = HOME / "matte-03"
    verify(keep)
    src = HOME / read(keep / "wash.json")["study"]
    verify(src)
    size, layers = read_ora(keep / "wash.ora")
    paper = render(size, layers)
    guide, graphite = layers[:2]
    check(guide.name.startswith("90 ") and graphite.name.startswith("80 "), "Unexpected pencil order")
    ground = render(size, layers[2:])
    ink = graphite.image
    blue = np.float32(guide.image.getchannel("A"))
    check(pixel_sha(Image.alpha_composite(ground, ink)) == pixel_sha(paper), "Pencil isolation")
    with np.load(src / "field.npz", allow_pickle=False) as a:
        probs = a["data"].astype("float32")
    labels = probs.argmax(axis=2)
    n, ids, stats, means = cv2.connectedComponentsWithStats((labels == IRIS).astype(np.uint8))
    order = 1 + np.argsort(stats[1:, 4])[-2:]
    scale = np.linalg.norm(means[order[0]] - means[order[1]])
    fields, records = vote(blue, probs, scale)
    hand = fields[HAND]
    sleeve = fields[TOP]
    lock = np.asarray(Image.open(src / "front.png"), np.float32) / 255.0
    modes = {"pencil": ground.copy()}
    foreground = blurred(lock, 1.03)
    result = {}
    layers = [("underpainting", ground)]
    upper = blurred(smooth((hand - 0.28) / 0.46), 1.21)
    lower = blurred(smooth((sleeve - 0.28) / 0.49), 1.18)
    lower *= 1.0 - upper
    candidates = upper + lower
    check(candidates.max() <= 1.0001, "Conflicting materials")
    contact = spread(upper, 1.8, 4.1, 2.14) * (1 - upper)
    for k, restore in [("construction", 0.0), ("tress", 1.0)]:
        mask = 1.0 - restore * foreground
        skin = np.zeros((*hand.shape, 3), np.float32) + COLOURS[HAND]
        skin += np.float32([-6, -11, -13]) * (0.4 + 0.6 * foreground[:, :, None])
        blouse = np.zeros_like(skin) + COLOURS[TOP]
        blouse += np.float32([-34, -42, -36]) * contact[:, :, None]
        amount = (upper + lower) * mask
        mixed = (skin * upper[:, :, None] + blouse * lower[:, :, None]) / np.maximum(
            candidates[:, :, None], 1.0e-6
        )
        # A compositional hypothesis. Do not let construction lines
        # replace a completed part of the head or the eyes.
        pigment = rgba(mixed, amount * 222.0)
        modes[k] = Image.alpha_composite(ground, pigment)
        layers.append((k, pigment, False))
        changed = changes(ground, modes[k])
        check(not (changed & (labels == IRIS)).any(), "Touching eyes")
        check(np.argwhere(changed)[:, 0].min() > means[order, 1].max(), "Hand leaked to head")
        result[k] = dict(changes=int(changed.sum()), different_hair=int((changed & (labels == HAIR)).sum()))
    layers.extend([("graphite", ink), ("construction in blue", guide.image, False)])
    base = save_ora(d, "alternatives", layers, full_extent=("graphite", "construction in blue"))
    check(not changes(paper, base).any(), "Saved default differs from chosen pose")
    for k, plate in modes.items():
        modes[k] = Image.alpha_composite(plate, ink)
        modes[k].save(d / (k + ".png"))
    blue_view = Image.new("RGBA", size, "white")
    blue_view.alpha_composite(rgba((68, 111, 164), blue * 2.1))
    blue_view.save(d / "blue.png")
    status = Image.alpha_composite(paper, rgba((185, 66, 60), upper * 145))
    status.alpha_composite(rgba((23, 155, 141), foreground * upper * 222))
    status.save(d / "risk.png")
    yy, xx = np.where(candidates > 0.24)
    cut = (
        max(0, int(xx.min() - scale * 0.3)),
        max(0, int(yy.min() - scale * 0.52)),
        min(size[0], int(xx.max() + scale * 0.3)),
        min(size[1], int(yy.max() + scale * 0.34)),
    )
    panel([blue_view, paper, modes["construction"], modes["tress"]], cut).save(d / "comparison.png")
    layers_overlap = int(((hand > 0.50) & (lock > 0.50)).sum())
    save(
        d / "report.json",
        dict(
            at=utc(),
            seconds=time.perf_counter() - started,
            attempts=records,
            original=digest(keep / "wash.ora"),
            default_identical=True,
            outcomes=result,
            potential_conflict=layers_overlap,
            method="closed blue pockets at five thresholds and four radii vs existing material ownership. Not ground truth.",
            caution="alternative underpaintings only; the original drawing has no new contours. Not sampled or selected.",
        ),
    )
    seal(d)
    print(layers_overlap, result)


if __name__ == "__main__":
    experiment(sys.argv[1])
