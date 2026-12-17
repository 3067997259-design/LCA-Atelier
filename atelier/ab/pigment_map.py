"""Draft pigment assignment for a portrait. The lighting stays in the existing pencil.

Development-only. No learned model, generator, retargeting of edges or
material masks from the donor. Unknown labels can leave the paper untouched.
"""

import argparse
from pathlib import Path
import shutil
import time
import cv2
import numpy as np
from PIL import Image

from .session import read, save, seal, utc, scoped, check
from .plates import rgb, quant, rgba, changes
from .tints import (
    ROOT,
    CAST,
    ORIGIN,
    distribution,
    exposure,
    eye_colour,
    panel,
    smooth,
    interpolate,
    lum,
    STOPS,
)


def field(a, r):
    """Relax competing assignments over neighbouring patches with similar
    colour. Confidence is local evidence, not a semantic segmentation."""
    h, w = a.shape[:2]
    scale = 4
    sh = (w // scale, h // scale)
    lite = cv2.resize(a, sh, interpolation=cv2.INTER_AREA).astype(np.float32)
    fit = r["measurements"]
    pts = fit["eyes"]
    cx, cy = (np.mean([eye[k] for eye in pts]) for k in ("x", "y"))
    d = fit["iris_sep"]
    chin = r["mouth"]["chin_after"][1]
    v, u = np.mgrid[: sh[1], : sh[0]].astype(np.float32)
    u = abs((u * scale + 0.5 * scale - cx) / d)
    v = (v * scale + 0.5 * scale - cy) / d
    y0 = (chin - cy) / d
    paper = np.median(np.concatenate([lite[:22, :20], lite[:22, -20:]], axis=1), axis=(0, 1))
    # Suppress thin pencil strokes for classification, keep the source
    # unfiltered in the output. Use colour relative to this page's paper.
    plane = cv2.GaussianBlur(lite, (0, 0), 1.35)
    red, green, blue = (plane[..., i] for i in range(3))
    warm = red - blue - (paper[0] - paper[2]) * 0.87
    cool = blue - red
    graphite = lum(paper) - lum(plane)
    # The mouth and cheek line locate the interior of the face. The lower
    # silhouette is only a veto and cannot influence the image geometry.
    side = (u - 0.65) * 0.88
    inside = smooth(
        (1.077 - (np.maximum(0.0, side + 0.682) ** 2 + np.maximum(0.0, v + 0.058) ** 2 * 0.758)) / 0.37
    )
    inside *= smooth((v + 0.523) / 0.293) * smooth((y0 + 0.06 - v) / 0.26)
    strand = smooth((warm - 0.7) / 14.0) * smooth((graphite + 3) / 11.0)
    # Veto warm hands and the neckline below the chin. Fine hair
    # past the shoulders is deliberately uncertain.
    position = smooth((u - 0.618 - 0.145 * smooth((0.636 - abs(v - 0.19)) / 0.501)) / 0.592)
    allowed = np.maximum(smooth((-v - 0.156) / 0.28), position)
    # Preserve long hair below the chin only where it still resembles
    # the gold at the crown and there is no ambiguous hand in the way.
    near_hand = smooth((v - y0 + 0.192) / 0.684) * smooth((1.04 - u) / 0.416)
    warmth_ratio = (green - blue) / (np.maximum(red - green, 0.0) + 3.0)
    continuity = smooth((warmth_ratio - 0.416) / 0.579) * smooth((green - 171.0) / 47.0)
    allowed *= np.maximum(
        smooth((y0 + 0.684 - v) / 0.925), smooth((y0 + 2.47 - v) / 1.37) * continuity * (1.0 - near_hand)
    )
    allowed *= 1.0 - inside
    hair = strand * allowed
    cool_area = smooth((cool - 2.0) / 14.0) * smooth((graphite - 3.0) / 13.0)
    cool_area *= 1.0 - inside
    ribbon = cool_area * smooth((y0 - 0.042 - v) / 0.568) * smooth((u - 0.225) / 0.541)
    ribbon *= smooth((red - 139.0) / 35.0)
    # Pale blue strips crossing the collar line belong to a different
    # object in some portraits. Do not infer the dark dye from location.
    collar = cool_area * smooth((v - y0 + 0.124) / 0.41) * smooth((144.0 - red) / 39.0)
    collar *= smooth((1.846 - u) / 0.608)
    paper_match = np.exp(-np.sum(np.square((plane - paper) / 8.0), axis=2))
    unknown = np.maximum.reduce((inside, paper_match, 1 - np.maximum(allowed, cool_area)))
    seeds = np.stack([hair, ribbon, collar, unknown], axis=2)
    seeds = seeds**1.63
    # Jacobi relaxation with fixed conductance along image edges.
    amount = seeds.sum(axis=2, keepdims=True)
    estimate = seeds / (amount + 0.00001)
    ddx = lite[:, 1:] - lite[:, :-1]
    ddy = lite[1:] - lite[:-1]

    def weight(delta):
        return 0.011 + np.exp(-np.square(delta / 22.0).mean(axis=2, keepdims=True))

    wx = weight(ddx)
    wy = weight(ddy)
    held = amount * 1.4 + 0.00001
    held[:, 1:] += wx
    held[:, :-1] += wx
    held[1:] += wy
    held[:-1] += wy
    for _ in range(19):
        prev = estimate
        estimate = 1.4 * seeds
        estimate[:, 1:] += wx * prev[:, :-1]
        estimate[:, :-1] += wx * prev[:, 1:]
        estimate[1:] += wy * prev[:-1]
        estimate[:-1] += wy * prev[1:]
        estimate /= held
    # A cream sleeve and the mirror image of a ribbon can be mistaken
    # for blond hair. Require a broad connected path back to the crown.
    # Occluded ends are left unpainted deliberately.
    role = cv2.resize(estimate[:, :, :3], (w, h), interpolation=cv2.INTER_LINEAR)
    rad = max(3, round(d * 0.081))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rad + 1, 2 * rad + 1))
    certainty = (role[:, :, 0] > 0.775).astype(np.uint8)
    crown = cv2.morphologyEx(certainty, cv2.MORPH_OPEN, kernel)
    count, groups = cv2.connectedComponents(crown)
    support = cv2.resize(
        ((u < 0.786) & (v < -0.474) & (v > -1.38)).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST
    )
    sizes = np.bincount(groups[support > 0], minlength=count)
    sizes[0] = 0
    if sizes.max() < 0.19 * d * d:
        role[:, :, 0] = 0.0
    else:
        from_group = (groups != sizes.argmax()).astype(np.uint8)
        distance = cv2.distanceTransform(from_group, cv2.DIST_L2, 5)
        role[:, :, 0] *= smooth((0.154 * d - distance) / (0.127 * d))
    return role


def mattes(source, roles, protected, palette):
    # The local paper grain is reintroduced exactly into the target wash.
    # This operation cannot reposition the eyelids, chin, hair or costume.
    a = rgb(source)
    smooth_l = cv2.GaussianBlur(a.astype(np.float32), (0, 0), 2.87)
    density = lum(smooth_l)
    texture = a - smooth_l
    keep = ~protected
    masks = {}
    report = {}
    labels = np.zeros(a.shape, dtype=np.uint8)
    for i, (k, strongness) in enumerate((("hair", 0.546), ("bow", 0.646), ("collar", 0.316))):
        field = roles[:, :, i]
        high = (field > 0.755) & keep
        if high.sum() < 512:
            report[k] = {"skipped": True, "strong": int(high.sum())}
            continue
        # Do not colour the remaining pencil in a mostly white region.
        coverage = smooth((field - 0.392) / 0.448) * keep
        if k == "hair":
            coverage *= smooth((a[:, :, 0].astype(np.float32) - a[:, :, 2] + 6.0) / 15.5)
        else:
            coverage *= smooth((a[:, :, 2].astype(np.float32) - a[:, :, 0] + 3.0) / 16.0)
        rank = np.quantile(density[high], STOPS)
        # An adaptive luminance ranking is only appropriate when the region
        # spans a useful range of values. Protect both extremes.
        low, up = rank[1], rank[-2]
        if up - low < 6:
            report[k] = {"skipped": True, "reason": "low contrast"}
            continue
        idx = np.interp(density, rank, STOPS).astype(np.float32)
        new = interpolate(palette["materials"][k]["stops"], idx)
        # Fade a few pixels before the uncertain border, without relying
        # on a rectangular scope as a segmentation.
        rim = cv2.GaussianBlur(coverage.astype(np.float32), (0, 0), 5.6)
        opacity = (
            strongness
            * coverage
            * smooth((density - low + 40.0) / 40.0)
            * smooth((up + 16.0 - density) / 16.0)
        )
        opacity *= smooth((rim - 0.16) / 0.546)
        if k == "collar":
            opacity *= smooth((154.0 - density) / 21.0)
        tint = new + texture
        layer = rgba(tint, opacity * 255.0)
        labels[..., i] = quant(coverage * 255)
        masks[k] = layer
        group = opacity > 0.12
        report[k] = dict(
            strong=int(high.sum()),
            active=int(group.sum()),
            original=rank.round(2).tolist(),
            opacity_max=float(opacity.max()),
        )
    return masks, Image.fromarray(labels), report


def project(path, palette):
    r, book, eyes, pins = exposure(path)
    parent = book[0]
    exclusion = pins | eyes
    # Freeze colours on the background, without bleeding into a motion.
    for im, (x, y) in book[1].values():
        exclusion[y : y + im.height, x : x + im.width] |= np.array(im.getchannel("A")) > 0
    roles = field(rgb(parent), r)
    paints, areas, stats = mattes(parent, roles, exclusion, palette)
    updated = parent.copy()
    for layer in paints.values():
        updated.alpha_composite(layer)
    diff = changes(updated, parent)
    check(not (diff & exclusion).any(), "Palette overlaps eye motion")
    return r, book, eyes, paints, areas, stats, updated


def draft(tag, all_images):
    started = time.monotonic()
    dest = scoped(ROOT, tag)
    dest.mkdir()
    for file in (__file__, Path(__file__).with_name("tints.py")):
        shutil.copyfile(file, dest / Path(file).name)
    palette = distribution(ORIGIN)
    save(dest / "palette.json", palette)
    summary = {}
    for name in read(CAST / "project.json")["rows"]:
        if not all_images and not name.endswith("2718"):
            continue
        r, book, eyes, paints, areas, stats, updated = project(CAST / name, palette)
        plate, info = eye_colour(r, eyes, book[0], [], palette, book)
        tinted = Image.alpha_composite(updated, plate)
        panel([book[0], areas, tinted], step=436).save(dest / (name + ".png"))
        tinted.save(dest / (name + "-full.png"))
        summary[name] = dict(roles=stats, iris=info)
        print(name, len(paints), round(time.monotonic() - started, 3), flush=True)
    save(dest / "results.json", dict(at=utc(), seconds=time.monotonic() - started, summary=summary))
    seal(dest)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    draft(a.name, a.all)
