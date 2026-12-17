"""Author correction. Translate a whole eye instead of stretching the socket."""

import sys
import time

import numpy as np
from PIL import Image

from .gaze_fit import X, Y, W, gray, soften, line1
from .gaze_move import project, frame, faceskin, remap, dermis, blend, prepare, archive_source
from .plates import rgb, quant, changes, pixel_sha
from .session import WORK, digest, check, save, utc, seal, scoped
from .focus import HOME, matrix
from .spacing import registered, facts, guard


def clean_plate(a, e, amount):
    iris, cx, u, c, w, line, top, floor, gap = frame(e)
    z = e["lash"]
    i, j = z["medial"], z["temporal"]
    rel = Y - c
    gy = gray(a)
    pts = np.arange(6, 19, dtype=np.float32)[:, None]
    sample = remap(gy, np.broadcast_to(X[0], (len(pts), W)), c - pts)
    best = (sample - 1.05 * abs(pts - 12.0)).argmax(axis=0)
    pad = line1(pts[best, 0], 1.63)[None, :]
    fringe = soften((rel + pad + 1.8) / 3.7)
    support = soften((X - i + 8.0) / 8.0) * soften((j + 8.0 - X) / 6.0)
    low = np.maximum(line + 9.0, c + 12.0 + soften((X - cx - iris["rx"] * 0.42) / 24.0) * 19)
    lower = soften((low - Y) / 7.0)
    r = np.hypot((X - cx - iris["lean"] * (Y - iris["y"])) / iris["rx"], (Y - iris["y"]) / iris["ry"])
    outline = soften((1.19 - r) / 0.113)
    cap = fringe * np.maximum(support * lower, outline)
    skin = faceskin(a, e)
    skin, trace = dermis(a, e, skin, rel)
    upper = np.exp(-(((rel + 5.0) / 19.0) ** 2))
    skin = skin - np.float32([3.0, 6.0, 4.0]) * upper[:, :, None]
    # Gently pick up the nearby cheek colour on the lower boundary.
    blush = np.exp(-(((Y - floor - 35.0) / 32.0) ** 2) - ((X - cx - 7.0) / 51.0) ** 2)
    skin = blend(skin, np.float32([255, 172, 148]), blush * 0.32)
    return skin, cap, dict(tracks=trace)


def mean_height(a):
    v, u = np.where(a)
    return float(np.median(v)), float(np.median(u))


def isolate(base, s, fit, geo):
    blank, patch, tracks = project(base, s, fit, clean_plate, 1.0)
    x0, y0 = s["mid"]
    mask = np.asarray(patch.getchannel("A"))
    pin = guard(base, s)
    mask = np.where(pin, 0, mask)
    blank = Image.composite(base, blank, Image.fromarray((pin * 255).astype(np.uint8)))
    return blank, mask, tracks, pin


def put_eyes(original, paper, alpha, pin, s, metrics, amount):
    src = rgb(original)
    target = rgb(paper).copy()
    y, x = np.mgrid[: original.height, : original.width]
    mid = s["mid"][0]
    touch = np.zeros(alpha.shape, bool)
    eyes = []
    for i, eye in enumerate(metrics["eyes"]):
        direction = 1 if i == 0 else -1
        xx = x - direction * amount
        use = ((mid - xx) * direction > 0) & (xx >= 0) & (xx < original.width)
        sh = np.clip(xx, 0, original.width - 1)
        m = (alpha[y, sh] / 255.0) * use
        m[pin] = 0.0
        patch = src[y, sh]
        check(not (touch & (m > 0)).any(), "Contact between translated patches")
        touch |= m > 0
        target = quant(target.astype(np.float32) + (patch.astype(np.float32) - target) * m[:, :, None])
        box = ((xx - eye["x"]) / eye["rx"]) ** 2 + ((y - eye["y"]) / eye["ry"]) ** 2
        keep = use & (box < 0.68)
        altered = keep & (patch != target).any(axis=2)
        eyes.append(dict(core=int(keep.sum()), different=int(altered.sum())))
    output = Image.fromarray(target).convert("RGBA")
    changed = changes(output, original)
    check(not (changed & pin).any(), "Pin displacement")
    return output, dict(eyes=eyes, inside=int(changed.sum()), pin=int((changed & pin).sum()))


def travel(m, ratio):
    return int(round(np.clip(0.5 * (m["space"] - ratio * m["eye_width"]), 0.0, 0.137 * m["iris_sep"])))


def test(tag, ratios):
    out = scoped(HOME, tag)
    out.mkdir()
    t = time.monotonic()
    paints = {}
    rows = {}
    archive_source(out, __file__, "gaze_move.py", "spacing.py")
    for k, im, s, fit in prepare():
        geo = facts(im, s, fit)
        blank, mask, traces, pin = isolate(im, s, fit, geo)
        item = dict(source=pixel_sha(im), bounds=geo, tracks=traces, variants={})
        Image.fromarray(mask).save(out / (k + "-mask.png"))
        blank.save(out / (k + "-under.png"))
        paints[k + "  IN"] = registered(im, s, 136)
        for ratio in ratios:
            px = travel(geo, ratio)
            shot, summary = put_eyes(im, blank, mask, pin, s, geo, px)
            label = k + "-" + str(round(100 * ratio))
            shot.save(out / (label + ".png"))
            paints[label + "  " + str(px) + "px"] = registered(shot, s, 136)
            item["variants"][str(ratio)] = dict(
                offset=px,
                actual=(geo["space"] - px * 2) / geo["eye_width"],
                checks=summary,
                sha=pixel_sha(shot),
            )
        rows[k] = item
        print(k, [z["offset"] for z in item["variants"].values()])
    for group in ("Q0", "Q1", "Q2"):
        matrix({k: v for k, v in paints.items() if group in k}, len(ratios) + 1).save(
            out / (group + ".png")
        )
    save(
        out / "report.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t,
            rows=rows,
            feedback=digest(WORK / "feedback-01.json"),
            posthoc=True,
            parent_arm="original and fixed roll/pin only",
        ),
    )
    seal(out)


if __name__ == "__main__":
    test(sys.argv[1], list(map(float, sys.argv[2:])))
