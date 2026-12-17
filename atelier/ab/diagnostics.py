"""Small independent diagnostics for what the original pixels can establish.

Ink agreement is certified from a layer. In flattened images a near dark edge
is only a proxy and cannot prove that the same pencil stroke was retained.
"""

import time
import shutil
import argparse

import numpy as np
from PIL import Image
import cv2

from ..canvas import read_ora
from ..common import verify
from .session import WORK, check, save, read, seal, utc, source
from .plates import rgba, rgb, pixel_sha, changes, grow
from .flat import marks, axis, curve_distance, IRIS, HAIR, TOP, FACE, BOW
from .parts import ranges


def exact_graphite(path):
    if path is None:
        return None
    size, layers = read_ora(path)
    line = next(x for x in layers if "original graphite" in x.name)
    sheet = Image.new("RGBA", size)
    sheet.paste(line.image, (line.x, line.y))
    orig = Image.open(source("ink")).convert("RGBA")
    same = pixel_sha(sheet) == pixel_sha(orig)
    # Transparent RGB outside the saved bbox is irrelevant to rendering but
    # must not silently pass as preserved bytes.
    transparent = (np.asarray(sheet)[:, :, 3] == 0) & (np.asarray(orig)[:, :, 3] == 0)
    return dict(
        exact=same,
        rgba_diff_px=int(changes(sheet, orig).sum()),
        sha256=pixel_sha(sheet),
        outside_transparent_pixels=int((transparent & changes(sheet, orig)).sum()),
        visible_diff_px=int((~transparent & changes(sheet, orig)).sum()),
    )


def line_evidence(image):
    p = marks()
    origin = Image.open(source("ink"))
    check(image.size == origin.size, "Wrong evaluation grid")
    core = np.asarray(origin.getchannel("A")) > 96
    y, x = ranges(core.shape)
    c, u, v, d = axis(p)
    j = p["chin"]
    spans = {
        "jaw": curve_distance(x, y, p["R_cheek"], j, p["L_cheek"] + 0.5 * v) < 0.22 * d,
        "eyes": (np.abs((x - c[0]) * v[0] + (y - c[1]) * v[1]) < 0.34 * d * d)
        & (np.abs((x - c[0]) * u[0] + (y - c[1]) * u[1]) < 0.87 * d * d),
        "mouth": np.hypot(x - p["lips"][0], y - p["lips"][1]) < 0.14 * d,
        "clip": curve_distance(x, y, p["barrette_top"], p["barrette_end"]) < 0.113 * d,
        "fringe": np.hypot(x - c[0], y - c[1] + 0.94 * d) < 1.3 * d,
        "all": np.ones_like(core),
    }
    luma = cv2.cvtColor(rgb(image), cv2.COLOR_RGB2GRAY)
    dark = cv2.morphologyEx(
        luma, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    )
    trace = (dark > 17) & (luma < 215)
    distance = cv2.distanceTransform((~trace).astype(np.uint8), cv2.DIST_L2, 5)
    data = {}
    for k, zone in spans.items():
        z = zone & core
        if z.any():
            val = distance[z]
            data[k] = dict(
                pixels=int(z.sum()),
                within_2px=float((val <= 2).mean()),
                p90=float(np.percentile(val, 90)),
                mean=float(np.mean(val)),
            )
    paper = Image.new("RGBA", image.size, (255, 253, 249, 255))
    paper.alpha_composite(rgba((37, 93, 173), trace * 169))
    paper.alpha_composite(rgba((22, 133, 91), (core & (distance <= 2)) * 190))
    paper.alpha_composite(rgba((216, 55, 36), (core & (distance > 2)) * 228))
    areas = np.array(Image.open(WORK / "flat/labels.png"))
    pigment = {}
    for region, name in ((HAIR, "hair"), (TOP, "top"), (FACE, "cheek"), (BOW, "bow"), (IRIS, "iris")):
        pick = (areas == region) & ~grow(core, 1)
        samples = rgb(image)[pick].astype(float)
        if samples.size:
            pigment[name] = dict(
                median=np.median(samples, axis=0).round(1).tolist(),
                contrast=float(np.median(np.ptp(samples, axis=1))),
                color_support=int(len(samples)),
            )
    return data, pigment, paper


def report_ink():
    root = WORK / "ink-review"
    root.mkdir()
    t = time.monotonic()
    entries = {}
    for name in ("flat", "A1-color-1729", "A1-color-2718"):
        if name == "flat":
            p = WORK / name
            verify(p)
            choices = [("flat", p / "flat.png", p / "flat.ora")]
        else:
            p = WORK / "value" / name
            if not p.is_dir():
                continue
            verify(p)
            choices = [
                (name + "-direct", p / "raw-crop.png", None),
                (name + "-value", p / "value.png", p / "value.ora"),
            ]
        for k, im_path, ora_path in choices:
            data, pigment, sheet = line_evidence(Image.open(im_path))
            sheet.save(root / (k + ".png"))
            entries[k] = dict(exact=exact_graphite(ora_path), dark_ridges=data, color_proxies=pigment)
    save(
        root / "measurements.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            items=entries,
            legend="Green = proximity <=2px, red = no nearby dark ridge, blue = detected ridge. Proxies only. Region labels may be wrong.",
        ),
    )
    shutil.copyfile(__file__, root / "source.py")
    seal(root)
    print(
        [
            (k, round(v["dark_ridges"]["all"]["within_2px"], 3), v["exact"] and v["exact"]["exact"])
            for k, v in entries.items()
        ]
    )


def flow(original, changed, points, d):
    a, b = (cv2.cvtColor(rgb(im), cv2.COLOR_RGB2GRAY) for im in (original, changed))
    win = int(np.clip(round(0.107 * d), 7, 16)) | 1
    params = dict(
        winSize=(win, win),
        maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 28, 0.005),
    )
    p = np.ascontiguousarray(points, np.float32).reshape(-1, 1, 2)
    q, s1, e1 = cv2.calcOpticalFlowPyrLK(a, b, p, None, **params)
    r, s2, e2 = cv2.calcOpticalFlowPyrLK(b, a, q, None, **params)
    err = np.linalg.norm(r - p, axis=2).ravel()
    error = e1.ravel()
    ok = (s1.ravel() > 0) & (s2.ravel() > 0) & (err < 1.3) & (error < 17)
    return (q - p).reshape(-1, 2), ok, err


def motion_estimate(a, b, geo, masks):
    """Forward/backward feature motion. Never infer a gaze from a carried eyelid."""
    out = []
    d = geo["interocular"]
    yy, xx = ranges(rgb(a).shape[:2])
    g = rgb(a)[:, :, 1]
    for i, eye in enumerate(geo["eyes"]):
        x, y = eye["pupil"]
        areas = dict(
            pupil=(np.hypot(xx - x, yy - y) < 0.079 * d) & (g < 153),
            lid=masks[f"lid{i}"] & (g < 152) & (np.hypot(xx - x, yy - y) > 0.111 * d),
            brow=masks[f"brow{i}"] & (g < 211),
        )
        entry = {}
        for key, region in areas.items():
            points = np.column_stack((xx[region], yy[region]))
            step = max(1, int(len(points) / 180))
            points = points[::step]
            if len(points) < 4:
                entry[key] = None
                continue
            dv, valid, err = flow(a, b, points, d)
            count = int(valid.sum())
            if count < max(4, 0.39 * len(valid)):
                entry[key] = None
                continue
            v = np.median(dv[valid], axis=0)
            spread = np.median(np.linalg.norm(dv[valid] - v, axis=1))
            entry[key] = dict(
                x=float(v[0]),
                y=float(v[1]),
                good=count,
                used=len(valid),
                residual=float(np.median(err[valid])),
                mad=float(spread),
            )
        entry["iris_minus_lid"] = None
        if entry["pupil"] and entry["lid"]:
            entry["iris_minus_lid"] = [entry["pupil"][k] - entry["lid"][k] for k in ("x", "y")]
        out.append(entry)
    return out


def gaze_report():
    from .archive import load
    from .ledger import finished

    t = time.monotonic()
    root = WORK / "eye-review"
    root.mkdir()
    all_motion = {}
    for action, parent in [("glance", "desk"), ("think", "front")]:
        _, original, desc, geo, mats = load(parent)
        alternatives = {"noop": original}
        for arm in ("flat", "layers"):
            d = WORK / "edits-v3" / (action + "-" + arm)
            verify(d)
            check(desc["rgba"] == read(d / "report.json")["parent"], "Parent changed")
            alternatives[arm + "-draft"] = Image.open(d / "draft.png")
            for seed in (1729, 2718):
                key = f"{action}-{arm}-{seed}"
                if key not in finished():
                    continue
                p = WORK / "composites" / key
                verify(p)
                alternatives[key] = Image.open(p / "crop.png")
                alternatives[key + "-tone"] = Image.open(p / "tone-only.png")
        res = {}
        for k, image in alternatives.items():
            z = motion_estimate(original, image, geo, mats)
            changed = changes(original, image)
            res[k] = dict(eyes=z, changed=int(changed.sum()), mouth=int((changed & mats["mouth"]).sum()))
        all_motion[action] = res
    save(
        root / "motion.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            items=all_motion,
            caveat="Optical flow on the initial dark marks, not gaze. Motion relative to a moving lid differs. Null if uncertain.",
        ),
    )
    shutil.copyfile(__file__, root / "source.py")
    seal(root)
    print("Motion estimates saved from the same two parent geometries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=["ink", "gaze"])
    args = parser.parse_args()
    (report_ink if args.task == "ink" else gaze_report)()
