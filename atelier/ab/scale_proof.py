"""Does an expression edit occupy any signal after a reduction in display size?

Post-scoring diagnostic only. Use saved pairs and two conventional resamplers.
Never write a resized or edited picture. The numeric thresholds measure signal
in sRGB bytes; they do not model visual perception or artistic quality.
"""

from functools import lru_cache
import argparse
import time
import shutil

import numpy as np
import cv2
from PIL import Image

from ..common import verify
from .session import WORK, source, scoped, check, digest, utc, save, seal
from .blind import reveal
from .portrait_player import STATES

HEIGHTS = (96, 160, 256, 384, 512)
KERNELS = ("area", "lanczos")
TRACES = (
    ("first", "last"),
    ("air", "relief"),
    ("rest", "warm"),
    ("relief", "rest"),
    ("down", "reading_smile"),
    ("blink", "warm"),
)
MOTION = {
    "listen": "听着",
    "down": "垂眼",
    "first": "页首",
    "last": "页尾",
    "blink": "轻闭眼",
    "air": "换气",
    "relief": "松气",
    "rest": "闭眼浅笑",
    "warm": "笑弯眼",
    "reply": "应声",
    "reading_smile": "读着笑",
    "small_smile": "嘴角微扬",
    "watch": "垂眼",
    "quiet": "闭目",
    "look": "原来眼神",
    "read": "读出声",
    "think": "垂眼浅笑",
}


def palette(x):
    if x.mode == "RGBA" and x.getchannel("A").getextrema() != (255, 255):
        return Image.alpha_composite(Image.new("RGBA", x.size, "white"), x).convert("RGB")
    return x.convert("RGB")


def delta(a, b):
    check(a.shape == b.shape and a.dtype == b.dtype == np.uint8, "Mismatched input")
    x = np.max(np.abs(a.astype(np.int16) - b), axis=2)
    return dict(
        width=int(x.shape[1]),
        height=int(x.shape[0]),
        maximum=int(x.max()),
        touched=int(np.count_nonzero(x)),
        g8=int(np.sum(x >= 8)),
        g16=int(np.sum(x >= 16)),
        g32=int(np.sum(x >= 32)),
        total=int(x.sum()),
    )


@lru_cache(maxsize=4)
def texture(file):
    with Image.open(file) as im:
        return palette(im)


@lru_cache(maxsize=40)
def resize(p, h, kernel):
    im = texture(p)
    size = (int(round(im.width * h / im.height)), h)
    if kernel == "area":
        return cv2.resize(np.asarray(im), size, interpolation=cv2.INTER_AREA)
    check(kernel == "lanczos", "Unexpected kernel")
    return np.asarray(im.resize(size, Image.Resampling.LANCZOS))


def pairs():
    for key, src, role in [
        ("glance", "desk", "写字"),
        ("think", "front", "思考"),
        ("eyes", None, "垂眼"),
        ("relief", None, "松气"),
    ]:
        before = source(src) if src else WORK / "transfer/parent/parent.png"
        for k, v in sorted(reveal(key).items()):
            if k.startswith("control/"):
                continue
            dest = WORK / ("composites" if src else "transfer") / k / "edit.png"
            yield (
                "formal/" + v["label"],
                v["label"] + " · " + role + " " + ("平面" if "flat" in k else "分层"),
                before,
                dest,
            )
        if src:
            for level, abbr in [("low", "轻"), ("mid", "中"), ("high", "强")]:
                yield (
                    "study/" + key + "/" + level,
                    "桃子 · " + role + " " + abbr,
                    before,
                    WORK / "exploration/inlay-13" / (key + "-" + level + ".png"),
                )
    tilt = WORK / "exploration/tilt-12"
    for f in sorted(tilt.glob("cue-*.png")):
        name = f.stem[4:]
        if name != "look":
            yield "angle/" + name, "原角度 · " + MOTION[name], tilt / "cue-look.png", f
    for k, v in sorted(reveal("A2").items()):
        home = WORK / "exploration/cast-01" / k
        shot = v["label"]
        for left, right in [*(("listen", x) for x in STATES if x != "listen"), *TRACES]:
            label = shot + " · " + MOTION[left] + " → " + MOTION[right]
            yield f"revised/{shot}/{left}/{right}", label, home / (left + ".png"), home / (right + ".png")


def run(name):
    started = time.monotonic()
    out = scoped(WORK / "revision-test", name)
    out.mkdir(exist_ok=False)
    cv2.setNumThreads(1)
    for d in ("exploration/cast-01", "exploration/inlay-13", "exploration/tilt-12"):
        verify(WORK / d)
    traces = {}
    hashes = {}
    for code, desc, a, b in pairs():
        check(texture(a).size == texture(b).size and code not in traces, "Bad comparison")
        for name0 in (a, b):
            rel = name0.relative_to(WORK).as_posix()
            if rel not in hashes:
                hashes[rel] = digest(name0)
        row = dict(
            title=desc,
            a=a.relative_to(WORK).as_posix(),
            b=b.relative_to(WORK).as_posix(),
            native=delta(np.asarray(texture(a)), np.asarray(texture(b))),
        )
        for kernel in KERNELS:
            row[kernel] = {str(h): delta(resize(a, h, kernel), resize(b, h, kernel)) for h in HEIGHTS}
        traces[code] = row
    check(len(traces) == 179, "Missing trials")
    aggregated = {}
    for left, right in [
        ("listen", "small_smile"),
        ("listen", "down"),
        ("listen", "relief"),
        ("listen", "warm"),
        *TRACES,
    ]:
        group = [v for k, v in traces.items() if k.endswith("/" + left + "/" + right)]
        check(len(group) == 9, "Missing revisions")

        def summary(g):
            return dict(lo=min(g), median=float(np.median(g)), hi=max(g), zero=g.count(0))

        aggregated[left + "-" + right] = {
            k: {
                str(h): {
                    s: summary([q[k][str(h)][s] for q in group]) for s in ("g8", "g16", "g32", "maximum")
                }
                for h in HEIGHTS
            }
            for k in KERNELS
        }
    info = dict(
        at=utc(),
        seconds=time.monotonic() - started,
        sources=hashes,
        heights=HEIGHTS,
        groups=aggregated,
        n=len(traces),
        procedure="Use the whole submitted canvas, opaque RGB encoded byte values, transparent regions on white, preserve aspect ratio. Pixel count where any channel's absolute difference reaches threshold. Kernels OpenCV INTER_AREA and Pillow LANCZOS.",
        limits="Arbitrary output sizes, not measurements of the game's display or of human perception. Small changes may be expressive and large changes may be artefacts. Raw output frames are never passed off as masked composites.",
    )
    save(out / "rows.json", traces)
    save(out / "summary.json", info)
    shutil.copyfile(__file__, out / "procedure.py")
    seal(out)
    print(len(traces), "pairs", len(hashes), "files", round(info["seconds"], 1), "seconds")
    for k, q in aggregated.items():
        print(k, *(str([int(q[s][str(h)]["g16"]["median"]) for h in HEIGHTS]) for s in KERNELS))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name")
    run(p.parse_args().name)
