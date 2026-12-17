"""Does the same 1024 frontal-portrait measurement survive a different character and view?
All inputs are already in the sealed packages. Only numeric measurements and receipts leave memory.
"""

import argparse
import hashlib
import json
import shutil
import cv2
import numpy as np
from PIL import Image

from ..common import verify
from ..canvas import read_ora
from .session import WORK, check, save, read, scoped, digest, source, seal, utc
from .anchor_trial import HOME, WORKER, run, measure

RULE = HOME / "camera-contract"
VIEWS = {"desk": "glance", "front": "think"}


def crop(p, camera):
    r = read(WORK / "library" / camera / "parent.json")["roi"]
    with Image.open(p) as im:
        check(im.size == (1254, 1254), "Unknown canvas")
        return np.array(im.convert("RGB"))[r[1] : r[1] + 300, r[0] : r[0] + 300]


def normal(item):
    path, camera, size = item
    plane = crop(path, camera)
    scaled = cv2.resize(plane, (size, size), interpolation=cv2.INTER_LINEAR)
    pad = (1024 - size) // 2
    return cv2.copyMakeBorder(
        scaled, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    ).tobytes()


def native(coords, size):
    if coords is None:
        return None
    return [(float(z) - (1024 - size) / 2 + 0.5) * 300 / size - 0.5 for z in coords]


def packets():
    verify(RULE)
    check(digest(WORKER) == read(RULE / "protocol.json")["detector"], "Detector changed")
    ids = {}
    for camera, job in VIEWS.items():
        originals = source(camera)
        check(
            np.array_equal(
                crop(originals, camera), np.array(Image.open(source(camera + "_crop")).convert("RGB"))
            ),
            "ROI drift",
        )
        paths = [originals, *sorted((WORK / "composites").glob(job + "-*/edit.png"))]
        check(len(paths) == 5, "Incomplete group")
        for p in paths:
            for size in (300, 450, 1024):
                item = (p, camera, size)
                sha = hashlib.sha256(normal(item)).hexdigest()
                check(sha not in ids, "Identical packets")
                ids[sha] = (camera, "base" if p == originals else p.parent.name, item)
    return ids


def reference(view):
    root = WORK / "library" / view
    verify(root)
    offset = np.array(read(root / "parent.json")["roi"][:2])
    layer = next(v for v in read_ora(root / "parts.ora")[1] if v.name == "mouth")
    x, y = np.array([layer.x, layer.y]) - offset
    a = np.asarray(layer.image.getchannel("A"))
    n, _, stats, centers = cv2.connectedComponentsWithStats(a)
    coords = np.argwhere(a > 0)[:, ::-1] + [x, y]
    check(n > 1 and coords.max() < 300 and coords.min() >= 0, "Incomplete mouth")
    return dict(
        point=np.average(coords, axis=0, weights=a[a > 0]).tolist(),
        islands=[
            dict(x=float(u + x), y=float(v + y), area=int(s[4]))
            for s, (u, v) in zip(stats[1:], centers[1:], strict=True)
        ],
    ), coords


def score(rawdir, d):
    verify(rawdir)
    ids = packets()
    check(digest(rawdir / WORKER.name) == digest(WORKER), "Different worker")
    preds = [json.loads(s) for s in (rawdir / "predictions.jsonl").read_text(encoding="utf8").splitlines()]
    check([p["sha256"] for p in preds] == sorted(ids), "Group mismatch")
    d.mkdir(exist_ok=False)
    rows = []
    refs = {v: reference(v) for v in VIEWS}
    for v in preds:
        view, role, (path, _, size) = ids[v["sha256"]]
        r, pts = refs[view]
        y, x = pts[:, 1], pts[:, 0]
        check(np.array_equal(crop(path, view)[y, x], crop(source(view), view)[y, x]), "Changed target")
        predicted = {m: native(v[m], size) for m in ("original", "bracket")}
        errors = {
            m: None if p is None else float(np.linalg.norm(np.subtract(p, r["point"])))
            for m, p in predicted.items()
        }
        rows.append(
            dict(head=view, pose=role, size=size, packet=v["sha256"], found=predicted, errors=errors)
        )
    results = {}
    for view in VIEWS:
        for size in (300, 450, 1024):
            selected = [r for r in rows if r["head"] == view and r["size"] == size]
            base = next(r for r in selected if r["pose"] == "base")
            q = {m: measure(selected, m) for m in ["original", "bracket"]}
            results[view + str(size)] = dict(errors=base["errors"], summary=q)
            print(
                view,
                size,
                base["errors"],
                [(m, r["within_4"], r["over_8"], r["missed"]) for m, r in q.items()],
            )
    report = dict(
        at=utc(),
        rules=digest(RULE / "SHA256.json"),
        run=digest(rawdir / "SHA256.json"),
        counts=results,
        reference={k: q[0] for k, q in refs.items()},
        worker=read(rawdir / "proof.json"),
        mouth_diff=0,
        caution="Different styles, angles and scales. 30 readings of two parent paintings. All measurements in 300-square pixels. Region centroid may itself be wrong, especially on the desk view. Not a test of drawing quality.",
    )
    save(d / "rows.json", rows)
    save(d / "report.json", report)
    shutil.copyfile(__file__, d / "analysis.py")
    seal(d)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("trial")
    p.add_argument("score", nargs="?")
    args = p.parse_args()
    root = scoped(HOME, args.trial)
    if args.score:
        score(root, scoped(HOME, args.score))
    else:
        run(root, packets(), RULE, __file__, normal)
