"""A self-contained eyes × mouth viewer rebuilt from the archived ORA layers.

A checked binary cutout is exported for each group of effects. No full actor
frame is read as a substitute for composition. The original before correction
is recovered from its own proportion stack. Ten copies of the same parent
are deliberately unnecessary.
"""

import argparse
from base64 import b64encode
from io import BytesIO
import json
from pathlib import Path
import time
from collections import OrderedDict

import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .blind import reveal
from .focus import HOME, subjects
from .portrait_player import SPOKEN, STATES, unroll, reconstruct, signature
from .session import WORK, check, digest, read, save, seal, utc, scoped

GAZE = OrderedDict(
    [
        ("listen", "看向前方"),
        ("first", "左下"),
        ("down", "垂眼"),
        ("last", "右下"),
        ("blink", "轻闭"),
        ("air", "闭眼放松"),
        ("relief", "缓眉闭眼"),
        ("warm", "笑弯眼"),
    ]
)
LIPS = OrderedDict(
    [
        ("", "原嘴型"),
        ("lip air", "微张"),
        ("lip sigh", "吐气"),
        ("lip smile", "浅笑"),
        ("lip speak", "说话"),
    ]
)
ACTIONS = OrderedDict(
    [
        ("listen", "听着"),
        ("first", "看向页首"),
        ("down", "垂眼读字"),
        ("last", "看到页尾"),
        ("blink", "一眨眼"),
        ("air", "换气"),
        ("relief", "松一口气"),
        ("rest", "安心"),
        ("warm", "笑起来"),
        ("small_smile", "抿嘴笑"),
        ("reply", "答话"),
        ("reading_smile", "读着笑了"),
    ]
)
# When coverage of the layers is identical, the two commands ought to
# produce the same pixels. Do not advertise permutations as unique drawings.
EYES = [tuple(n for n in STATES[e] if n not in SPOKEN) for e in GAZE]
MOUTHS = [(n,) if n else () for n in LIPS]
WEB = Path(__file__).with_name("web")


def actions():
    result = {}
    for k, title in ACTIONS.items():
        e = EYES.index(tuple(n for n in STATES[k] if n not in SPOKEN))
        m = MOUTHS.index(tuple(n for n in STATES[k] if n in SPOKEN))
        result[k] = [e, m, title]
    check(len({(e, m) for e, m, _ in result.values()}) == len(STATES), "Duplicate cues")
    return result


def data_image(im):
    im.info.clear()
    fp = BytesIO()
    im.save(fp, format="PNG")
    return "data:image/png;base64," + b64encode(fp.getvalue()).decode("ascii")


def flatten(img):
    check(img.getextrema()[-1] == (255, 255), "Only opaque originals supported")
    return img.convert("RGB")


def mask_plate(base, result):
    """All values are opaque. Retain the exact shape without interpolation."""
    flatten(result)
    diff = np.any(np.asarray(result) != np.asarray(base), axis=2)
    mask = Image.fromarray(diff.astype("uint8") * 255)
    box = mask.getbbox()
    if box is None:
        return None, diff
    source = result.crop(box)
    source.putalpha(mask.crop(box))
    packed = Image.new("RGBA", source.size)
    packed.paste(source, (0, 0), source.getchannel("A"))
    return (packed, box[:2]), diff


def pack(layer):
    if layer is None:
        return None
    im, xy = layer
    return [*xy, data_image(im)]


def join(base, parts):
    actual = base.copy()
    for layer in parts:
        if layer is not None:
            actual.alpha_composite(*layer)
    return actual


def make_group(project, groups):
    base = project[0]
    combined = np.zeros(base.size[::-1], bool)
    plates = []
    for names in groups:
        layer, diff = mask_plate(base, reconstruct(project, names))
        check(bool(names) == (layer is not None), "Empty acting component")
        plates.append(layer)
        combined |= diff
    return plates, combined


def actor(key, alias, stats):
    root = HOME / "cast-01" / key
    meta = read(root / "cast.json")
    project = unroll(root / "acting.ora", meta["archive"], meta["parent"])
    size, parts = read_ora(root / "proportion.ora")
    check(parts[-1].name == "unadjusted", "Invalid original")
    old = render(size, parts[-1:]).convert("RGBA")
    check(signature(old) == meta["source"], "Pre-revision source mismatch")
    base = project[0]
    previous, move = mask_plate(base, old)
    check(previous and signature(join(base, [previous])) == meta["source"], "Bad source revision")
    eyes, eye_mask = make_group(project, EYES)
    lips, lip_mask = make_group(project, MOUTHS)
    check(not (eye_mask & lip_mask).any(), "Different regions required")
    hashes = {}
    tests = actions()
    for i, n in enumerate(EYES):
        for j, m in enumerate(MOUTHS):
            canvas = join(base, [eyes[i], lips[j]])
            check(canvas.tobytes() == reconstruct(project, n + m).tobytes(), "Composition mismatch")
            hashes[f"{i}.{j}"] = signature(canvas)
    for state, (i, j, _) in tests.items():
        check(hashes[f"{i}.{j}"] == meta["steps"][state]["rendered"], "Wrong step map")
    cx, cy = stats["mid"]
    span = round(stats["distance"] * 2.85)
    x = max(0, min(round(cx - span * 0.5), 1024 - span))
    y = max(0, min(round(cy - span * 0.44), 1024 - span))
    crop = [x, y, span]
    thumb = flatten(base).crop((x, y, x + span, y + span)).resize((112, 112), Image.Resampling.LANCZOS)
    data = dict(
        key=key,
        label=alias,
        base=data_image(flatten(base)),
        prev=pack(previous),
        eye=[pack(x) for x in eyes],
        lip=[pack(x) for x in lips],
        face=crop,
        thumb=data_image(thumb),
    )
    stats = dict(
        key=key,
        alias=alias,
        archive=meta["archive"],
        prior=meta["source"],
        base=meta["parent"],
        revisions=int(move.sum()),
        eye_pixels=int(eye_mask.sum()),
        lip_pixels=int(lip_mask.sum()),
        overlap=0,
        choices=hashes,
        unique=len(set(hashes.values())),
        preset_hash_matches=len(tests),
    )
    return data, stats


def make(tag):
    t0 = time.perf_counter()
    target = scoped(WORK / "rehearsal", tag)
    target.mkdir(parents=True, exist_ok=False)
    verify(HOME / "cast-01")
    verify(HOME / "cast-01-proof")
    selection = reveal("A2")
    actors = []
    rows = {}
    for key, _, stats in subjects():
        d, r = actor(key, selection[key]["label"], stats)
        actors.append(d)
        rows[key] = r
        print(key, r["unique"], flush=True)
    body = dict(
        gazes=list(GAZE.values()),
        lips=list(LIPS.values()),
        cues=actions(),
        actors=actors,
        first="A2-Q1-2718",
        formal="A2-Q0-2718",
    )
    buf = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    web = (WEB / "rehearsal.html").read_text("utf8")
    for tagname, src in [("STYLE", "rehearsal.css"), ("MAIN", "rehearsal.js")]:
        web = web.replace("<!--" + tagname + "-->", (WEB / src).read_text("utf8"))
    check("<!--PAYLOAD-->" in web, "Bad template")
    out = target / "rehearsal.html"
    out.write_text(web.replace("<!--PAYLOAD-->", buf), "utf8")
    save(
        target / "export.json",
        dict(
            at=utc(),
            seconds=time.perf_counter() - t0,
            source="cast-01",
            rows=rows,
            html=digest(out),
            n_bytes=out.stat().st_size,
            actor_states=actions(),
            n=sum(len(r["choices"]) for r in rows.values()),
            note="permutations, not independent drawings",
        ),
    )
    seal(target)
    print(out.stat().st_size, time.perf_counter() - t0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    make(ap.parse_args().tag)
