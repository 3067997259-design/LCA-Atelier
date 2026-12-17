"""Compare the locked tilted draft to a held image without providing any generation inputs."""

import shutil
import argparse
import time
import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, digest, read, save, scoped, seal, source, utc
from .plates import rgb, rgba
from .flat import marks, axis
from .diagnostics import line_evidence, exact_graphite
from .lock_art import HELD, REGISTER


def trace(a):
    luma = cv2.cvtColor(rgb(a), cv2.COLOR_RGB2GRAY)
    black = cv2.morphologyEx(
        luma, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    )
    return (black > 17) & (luma < 215)


def compare(a, base):
    """Asymmetric proximity proxies. A coloured shadow may also be a ridge."""
    p = marks()
    c, u, v, d = axis(p)
    height, width = base.shape
    y, x = np.mgrid[:height, :width]
    face = np.hypot(x - c[0], y - c[1]) < 1.42 * d
    hands = np.minimum(*(np.hypot(x - p[k][0], y - p[k][1]) for k in ("R_grip", "L_grip"))) < 1.09 * d
    areas = {"face": face, "two_grips": hands, "all": np.ones_like(base, bool)}
    seen = trace(a)

    def dist(binary):
        return cv2.distanceTransform((~binary).astype(np.uint8), cv2.DIST_L2, 5)

    old = dist(base)
    now = dist(seen)
    scores = {}
    for name, region in areas.items():
        n = int((region & base).sum())
        m = int((region & seen).sum())
        check(m and n, "Empty brush evidence")
        scores[name] = {
            "ink": n,
            "trace": m,
            "matched_2": float(np.mean(now[region & base] <= 2.0)),
            "away_2": float(np.mean(old[region & seen] > 2.0)),
            "away_4": float(np.mean(old[region & seen] > 4.0)),
        }
    clue = Image.new("RGBA", (width, height), "#fffefa")
    clue.alpha_composite(rgba((148, 143, 136), base * 163))
    clue.alpha_composite(rgba((25, 126, 121), (seen & (old <= 4.0)) * 216))
    clue.alpha_composite(rgba((201, 78, 46), (seen & (old > 4.0)) * 216))
    return scores, clue


def crops(images, box):
    w = box[2] - box[0]
    h = box[3] - box[1]
    foil = Image.new("RGB", (3 * w + 32, h + 16), "#eee9df")
    for i, im in enumerate(images):
        foil.paste(im.convert("RGB").crop(box), (8 + i * (w + 8), 8))
    return foil


def review(tag):
    start = time.monotonic()
    verify(HELD)
    check(read(HELD / "admission.json")["frozen"] == digest(REGISTER), "Reference was not gated")
    out = scoped(WORK / "review", tag)
    out.mkdir()
    shutil.copyfile(__file__, out / "review.py")
    historical = Image.open(HELD / "painted.jpg").convert("RGB")
    studies = WORK / "exploration/matte-03"
    chosen = Image.open(studies / "wash.png").convert("RGB")
    original = Image.open(source("clean")).convert("RGB")
    core = np.asarray(Image.open(source("ink")).getchannel("A")) > 96
    check(chosen.size == original.size, "Wrong frame")
    w, h = original.size
    bar = np.mean(np.asarray(historical.convert("L")) < 141, axis=0) > 0.795
    indices = np.flatnonzero(bar)
    check(len(indices) > 8 and indices.min() > 0.91 * historical.width, "Unfamiliar screenshot")
    width = int(indices.min())
    other = round(w * historical.height / h)
    check(abs(width - other) < 0.008 * width, "Crop differs")
    record = {}
    for k, img in (
        ("new", chosen),
        (
            "old",
            historical.crop((0, 0, width, historical.height)).resize(
                original.size, Image.Resampling.LANCZOS
            ),
        ),
        (
            "old_isotropic",
            historical.crop((0, 0, other, historical.height)).resize(
                original.size, Image.Resampling.LANCZOS
            ),
        ),
    ):
        if k == "old":
            reference = img
        scores, diag = compare(img, core)
        evidence, _, overlap = line_evidence(img)
        record[k] = dict(regions=scores, nearby=evidence)
        if k != "old_isotropic":
            diag.save(out / (k + "-trace.png"))
            overlap.save(out / (k + "-overlap.png"))
        if k == "old":
            img.save(out / "old-aligned.png")
    record["new"]["exact"] = exact_graphite(studies / "wash.ora")
    check(record["new"]["exact"]["exact"], "Graphite loss")
    m = marks()
    c, _, _, d = axis(m)
    sets = {
        "hands": np.array([m[k] for k in ("R_grip", "L_grip", "R_lock", "L_lock", "sailor")]),
        "face": np.array([m[k] for k in ("barrette_top", "R_lash", "L_lash", "chin", "ear")]),
    }
    boxes = {}
    for k, pts in sets.items():
        a, b = np.maximum(0, pts.min(axis=0) - d * 0.82).astype(int)
        e, f = np.minimum([w, h], pts.max(axis=0) + d * 0.82).astype(int)
        box = [int(x) for x in [a, b, e, f]]
        boxes[k] = box
        crops([original, chosen, reference], box).save(out / (k + ".png"))
    save(
        out / "evidence.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - start,
            reference=digest(HELD / "painted.jpg"),
            source=historical.size,
            area=[width, historical.height],
            second_width=other,
            target=original.size,
            crops=boxes,
            results=record,
            caution="Only tests whether local dark ridges are near the old ink. Blur, grain and shading count too. Neither a stroke identity test nor a quality score.",
        ),
    )
    seal(out)
    print([(k, v["regions"]["two_grips"]) for k, v in record.items()])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    review(ap.parse_args().name)
