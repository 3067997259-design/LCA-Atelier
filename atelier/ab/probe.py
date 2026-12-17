"""Non-character displacement probe, CPU controls and angle sanity checks."""

import math
import shutil
import numpy as np
import cv2
from PIL import Image, ImageDraw
from .session import WORK, check, source, save, seal
from .graphs import graph_data, validate_fixed, manifest

R = WORK / "recipes"


def locate(im):
    """Find a light neutral strip against warm wood without either requested x."""
    arr = np.asarray(im.convert("RGB")).astype(np.float32)
    r, g, b = arr.transpose(2, 0, 1)
    bands = []
    for cut in [6, 15, 24, 35, 43]:
        z = ((r - b < cut) & (g - b < cut + 6) & (b > 102)).astype(np.uint8)
        z = cv2.morphologyEx(z, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        z = cv2.morphologyEx(z, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        n, _, boxes, centers = cv2.connectedComponentsWithStats(z)
        for i in range(1, n):
            x, y, w, h, a = (int(k) for k in boxes[i])
            if not (
                50 < w < 425
                and 200 < h < 910
                and 1.6 < h / w < 7.5
                and a / (w * h) > 0.5
                and x > 36
                and y > 20
                and x + w < 984
                and y + h < 1004
            ):
                continue
            score = a / (w * h) * min(h / 490.0, 1) * min(w / 108.0, 1)
            bands.append(
                dict(
                    x=float(centers[i, 0]),
                    y=float(centers[i, 1]),
                    bounds=[x, y, w, h],
                    score=score,
                    cut=cut,
                )
            )
    if not bands:
        return dict(found=False)
    best = max(bands, key=lambda q: q["score"])
    conflict = any(abs(k["x"] - best["x"]) > 170 and k["score"] > 0.70 * best["score"] for k in bands)
    return dict(found=not conflict, **best, conflict=bool(conflict), votes=len(bands))


def face_side(yaw_deg, roll_deg):
    y = math.radians(yaw_deg)
    r = math.radians(roll_deg)
    # x is positive to the viewer's right in the front view.
    x, height, z = 0.43, -0.64, 0.80

    def rot(a, u, v):
        return u * math.cos(a) - v * math.sin(a), u * math.sin(a) + v * math.cos(a)

    u, w = rot(y, x, z)
    u, v = rot(r, u, height)
    screen = (u, v)
    u, v = rot(-r, u, v)
    u, w = rot(-y, u, w)
    return dict(tilted=list(screen), front=[u, v], correct=u > 0 and abs(u - x) < 1e-6)


def prepare():
    R.mkdir()
    graphs = graph_data()
    for j in manifest()["jobs"]:
        validate_fixed(graphs["primary"][j["id"]], j)
    save(R / "locked.json", graphs)
    shutil.copyfile(source("clean"), R / "sketch.png")
    pad = Image.new("RGB", (1024, 1024), "white")
    im = Image.open(source("clean"))
    fit = (round(im.width * 1024 / im.height), 1024)
    offset = ((1024 - fit[0]) // 2, 0)
    pad.paste(im.resize(fit, Image.Resampling.LANCZOS), offset)
    (R / "A1").mkdir()
    pad.save(R / "A1/base.png")
    save(R / "A1/mapping.json", dict(original=im.size, fit=fit, offset=offset))

    y, x = np.mgrid[0:1024, 0:1024].astype(np.float32)
    lumin = np.sin(y * 0.1 + np.sin(x * 0.013) * 2.4) * 1.5 + 6 * np.cos((x + y) * 0.002)
    wood = np.array([235, 198, 150], np.float32) + lumin[..., None]
    wood = Image.fromarray(wood.astype(np.uint8))
    wide = Image.new("L", (1024, 1024))
    ImageDraw.Draw(wide).rectangle((80, 80, 943, 943), fill=255)
    audit = {"blank": locate(wood)}
    check(not audit["blank"]["found"], "False positive on blank")
    for a, c in (("left", 320), ("right", 704), ("neutral", 512)):
        shape = Image.new("L", wood.size)
        d = ImageDraw.Draw(shape)
        d.rectangle((c - 79, 210, c + 79, 813), fill=255)
        d.ellipse((c - 18, 246, c + 18, 282), fill=0)
        truth = wood.copy()
        truth.paste((206, 210, 216), (0, 0, *wood.size), shape)
        report = locate(truth)
        check(report["found"] and abs(report["x"] - c) < 2, "Detector localization")
        audit[a] = report
        if a == "neutral":
            ref = truth.resize((256, 256), Image.Resampling.LANCZOS)
            ref.save(R / "neutral.png")
            # Force a second LoadImage node on the same image bytes.
            shutil.copyfile(R / "neutral.png", R / "repeat.png")
            other = Image.new("RGB", (256, 256), (33, 114, 137))
            ImageDraw.Draw(other).regular_polygon((124, 116, 108), 3, fill=(223, 74, 59))
            other.save(R / "contrast.png")
            continue
        dest = R / a
        dest.mkdir()
        wood.save(dest / "base.png")
        wide.save(dest / "mask.png")
        for k, front, back in (
            ("regions", (220, 43, 105), (56, 158, 221)),
            ("depth", (227,) * 3, (59,) * 3),
        ):
            control = Image.new("RGB", wood.size, back)
            control.paste(front, (0, 0, *wood.size), shape)
            control.save(dest / (k + ".png"))
        truth.save(R / ("reference-" + a + ".png"))
    dummy = Image.new("RGB", wood.size, (0, 70, 228))
    for label, mask in [("black", Image.new("L", wood.size)), ("local", wide)]:
        out = Image.composite(dummy, wood, mask)
        pix = np.any(np.asarray(out) != np.asarray(wood), axis=2)
        check(np.array_equal(pix, np.asarray(mask) > 0), "Mask orientation " + label)
        audit["mask_" + label] = int(pix.sum())
    audit["sidedness"] = [face_side(y, -35) for y in (20, 30, 40)]
    check(all(x["correct"] for x in audit["sidedness"]), "Side test")
    save(R / "calibration.json", audit)
    for name in ["graphs", "probe", "session"]:
        shutil.copyfile(WORK.parent.parent / f"atelier/ab/{name}.py", R / (name + ".py"))
    seal(R)
    print("Frozen", R, audit)


if __name__ == "__main__":
    prepare()
