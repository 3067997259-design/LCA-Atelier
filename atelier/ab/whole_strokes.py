"""Post-scoring, read-only check for small split lip marks in the two native crops.

The original operation cut a rectangular window, then filtered short connected
components. A long jawline passing through the corner can pass that test. Build
components first. A small detached dash may be retained with a supported neighbour.
This yields a proposed ownership mask, never an edited source image.
"""

import argparse
import json
import shutil
import time

import cv2
import numpy as np
from PIL import Image

from ..canvas import read_ora
from ..common import verify
from .session import WORK, check, read, save, scoped, digest, seal, source, utc
from .plates import ellipse, rgb
from .parts import features, labels_for, ranges
from .anchor_camera import crop, VIEWS


def ink_sheet(a, threshold):
    r, g, b = a.astype(np.float32).transpose(2, 0, 1)
    thin = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, ellipse(3))
    return (g < 221) & (r - g > 1) & (r - b < 62) & (thin > threshold)


def window(shape, geometry):
    y, x = ranges(shape)
    pts = np.asarray([v["pupil"] for v in geometry["eyes"]])
    c = pts.mean(axis=0)
    delta = pts[1] - pts[0]
    c = c + np.array([-delta[1], delta[0]]) * 0.73
    d = geometry["interocular"]
    return (np.abs(x - c[0]) < 0.255 * d) & (np.abs(y - c[1]) < 0.158 * d), d


def propose(ink, roi, d):
    check(
        ink.dtype == bool and roi.dtype == bool and ink.shape == roi.shape and ink.ndim == 2 and d > 0,
        "Bad inputs",
    )
    n, labels, bounds, mid = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    inside = np.bincount(labels[roi], minlength=n)
    primary = []
    small = []
    log = []
    for i in range(1, n):
        if inside[i] == 0:
            continue
        x, y, w, h, a = map(int, bounds[i])
        short = h < 0.09 * d and w < 0.27 * d and w >= 0.5 * h
        contained = bool(a == inside[i])
        if contained and short:
            if a > 3:
                primary.append(i)
            elif a >= 2:
                small.append(i)
        log.append(
            dict(
                id=i,
                full_pixels=a,
                within=int(inside[i]),
                box=[x, y, w, h],
                contained=contained,
                short=bool(short),
            )
        )
    original = np.isin(labels, primary)
    satellites = []
    for i in small:
        for k in primary:
            dx, dy = np.abs(mid[i] - mid[k])
            if 0.018 * d <= dx <= 0.165 * d and dy < 0.045 * d and dy <= 0.59 * dx:
                satellites.append(i)
                break
    extension = np.isin(labels, satellites)
    return original, extension, log


def points(m):
    return np.argwhere(m)[:, ::-1].tolist()


def bounds(m):
    x, y, w, h = cv2.boundingRect(m.astype(np.uint8))
    return [int(x), int(y), int(w), int(h)]


def measure(im, geo, threshold):
    a = rgb(im)
    ink = ink_sheet(a, threshold)
    allowed, d = window(ink.shape, geo)
    core, loose, notes = propose(ink, allowed, d)
    return core, loose, notes, allowed


def stored(view, root):
    px, py, _, _ = read(root / "parent.json")["roi"]
    _, layers = read_ora(root / "parts.ora")
    item = next(v for v in layers if v.name == "mouth")
    mask = np.zeros((300, 300), bool)
    w, h = item.image.size
    x, y = item.x - px, item.y - py
    mask[y : y + h, x : x + w] = np.asarray(item.image.getchannel("A")) > 0
    check(mask.any(), "Missing previous region")
    return mask


def view_report(view, prefix):
    root = WORK / "library" / view
    verify(root)
    region = stored(view, root)
    im = Image.open(source(view + "_crop")).convert("RGB")
    geom = features(im)
    check(json.loads(json.dumps(geom)) == read(root / "geometry.json"), "Geometry drift")
    expected = labels_for(im, geom)["mouth"]
    check(np.array_equal(region, expected), "Original mask not reproduced")
    core, tiny, records, window0 = measure(im, geom, 20)
    proposal = core | tiny
    span = region | proposal
    extent = bounds(span)
    amended = points(proposal & ~region)
    lost = points(region & ~proposal)
    accepted = points(region & proposal)
    sweep = {}
    for level in (12, 16, 20, 24, 28, 32):
        piece, satellite, _, _ = measure(im, geom, level)
        select = piece | satellite
        sweep[str(level)] = dict(
            core=int(piece.sum()),
            small=int(satellite.sum()),
            changed=int(np.sum(select != proposal)),
            returned_rejected=int((select & region & ~proposal).sum()),
        )
    transfer = {}
    for p in sorted((WORK / "composites").glob(prefix + "-*/edit.png")):
        picture = crop(p, view)
        motion = np.any(picture != rgb(im), axis=-1)
        recorded = Image.fromarray(picture)
        head, addition, _, _ = measure(recorded, geom, 20)
        item = dict(
            old_mask_moved=int(motion[region].sum()),
            proposed_moved=int(motion[proposal].sum()),
            stored_pose_xor=int(np.count_nonzero((head | addition) != proposal)),
            ask_again_xor=None,
        )
        try:
            g = features(recorded)
            a, b, _, _ = measure(recorded, g, 20)
            item["ask_again_xor"] = int(np.count_nonzero((a | b) != proposal))
            item["ask_again_size"] = int((a | b).sum())
        except (RuntimeError, ValueError, IndexError, cv2.error) as error:
            item["reason"] = str(error)
        transfer[p.parent.name] = item
    check(len(transfer) == 4, "Missing formal exposure")
    return dict(
        view=view,
        src=source(view + "_crop").relative_to(WORK).as_posix(),
        sha=digest(source(view + "_crop")),
        region=bounds(window0),
        extent=extent,
        whole_components=records,
        earlier=int(region.sum()),
        proposed=int(proposal.sum()),
        unchanged=accepted,
        reject=lost,
        recover=amended,
        stability=sweep,
        views=transfer,
    )


def run(name):
    start = time.monotonic()
    home = scoped(WORK / "revision-test", name)
    home.mkdir(exist_ok=False)
    results = {k: view_report(k, v) for k, v in VIEWS.items()}
    for k, q in results.items():
        print(k, q["earlier"], q["proposed"], q["reject"], q["recover"])
        print({e: (v["stored_pose_xor"], v["ask_again_xor"]) for e, v in q["views"].items()})
    save(
        home / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - start,
            views=results,
            convention="Within existing 300 by 300 approved camera crops. All point pairs [x, y], top left origin. Pixel centres are integer. Boxes [x,y,w,h].",
            scope="Diagnostic after inspection. Same green-channel threshold and same pupil-derived window. Full connected regions first, then admit a small adjacent dash. Counts estimate pigment ownership only. No changes to ORAs, history, scores or art. Two views are not a demonstration of generality.",
        ),
    )
    shutil.copyfile(__file__, home / "source.py")
    seal(home)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name")
    run(p.parse_args().name)
