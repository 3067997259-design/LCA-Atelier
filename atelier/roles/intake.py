"""Separate cool underdrawing and neutral line evidence without erasing mixed marks."""

import argparse
import math
import numpy as np
from PIL import Image, ImageDraw

from ..common import new_run, save, seal, verify, digest
from ..canvas import Layer, write_ora, read_ora, render
from ..c_measure import evidence, need
from ..c_tools import native_stack
from pathlib import Path

HASH = "17df9c83e2eba9b2c9f6d8a0660dc1b40a6d779ae0d796d1d92134c2a89a3a99"
SOURCE = "20261214T142636Z-02d-origin-c19b75569a"
# Named annotations by the drafter. They guide the reconstruction, not human-independent predictions.
PINS = {
    "crown": (271, 87),
    "chin": (293, 373),
    "nose": (246, 318),
    "lips": (275, 330),
    "R_lash": (219, 277),
    "R_inner": (243, 301),
    "R_iris": (230, 299),
    "L_lash": (301, 218),
    "L_outer": (342, 231),
    "L_iris": (306, 244),
    "ear": (379, 232),
    "barrette_top": (236, 112),
    "barrette_end": (277, 143),
    "R_cheek": (232, 330),
    "L_cheek": (310, 275),
    "R_grip": (165, 489),
    "L_grip": (303, 452),
    "R_lock": (157, 640),
    "L_lock": (365, 610),
    "sailor": (280, 555),
    "hem": (278, 648),
    "navel": (235, 716),
    "bow_tip": (376, 16),
    "bow_outer": (548, 270),
    "bow_tail": (491, 378),
    "R_shoulder": (180, 459),
    "L_shoulder": (397, 383),
    "L_elbow": (448, 676),
}
CREATIVE = {
    "R_iris",
    "L_iris",
    "sailor",
    "hem",
    "bow_tip",
    "bow_outer",
    "bow_tail",
    "R_shoulder",
    "L_shoulder",
}
PARTS = [
    (
        "face",
        "confirmed",
        "cheek contour, head roll, eye span, tiny mouth, three blush strokes",
    ),
    ("locks", "confirmed", "two held front sections, uneven hand heights, long drape"),
    (
        "hands",
        "partial",
        "grasp and wrist direction. individual occluded fingers require construction",
    ),
    ("clip", "confirmed", "single tapered bar on the wearer's right"),
    (
        "ribbon",
        "partial",
        "large cool construction lines behind the head. attachment is a proposal",
    ),
    ("top", "partial", "sailor collar, pale guides for cuff, loop, bow and ruffle"),
    ("rear", "designed", "half-up tie, back of collar and overlap"),
    ("lower", "designed", "pleat count, footwear, leg proportions"),
    ("palette", "brief", "post-sketch comparison notes inform palette family"),
    (
        "irises",
        "designed",
        "direction from sketch. layered pigment and reflections are new",
    ),
]


def separate(rgb):
    a = np.asarray(rgb, dtype=np.float32)
    if a.shape != (765, 671, 3):
        raise ValueError("Expected unscaled scan")
    # Quantile over rows prevents a local dark mark from being read as the UI.
    columns = np.quantile(a.mean(axis=2), 0.85, axis=0)
    cut = 671
    while cut > 0 and columns[cut - 1] < 182:
        cut -= 1
    need(642 <= cut <= 654, "Missing or changed border")
    a = a[:, :cut, :]
    r, g, b = a.transpose(2, 0, 1)
    spread = np.maximum(0, b - r)
    blue = np.clip((spread - 2) / 51, 0, 1)
    graphite = np.clip((255 - b - 0.19 * spread - 2) / 230, 0, 1)
    mixed = (spread > 6) & (graphite > 0.09)

    # Indeterminate pixels are legitimate overlaps, never an excuse to delete a stroke.
    def alpha(arr):
        return np.uint8(np.clip(arr * 255 + 0.5, 0, 255))

    return cut, alpha(graphite), alpha(blue), alpha(mixed.astype(np.float32))


def tint(a, col):
    im = Image.new("RGBA", (a.shape[1], a.shape[0]), col)
    im.putalpha(Image.fromarray(a))
    return im


def analyze(raw):
    cut, k, b, u = separate(raw)
    h, w = k.shape
    pts = {}
    for name, (x, y) in PINS.items():
        ys, xs = np.mgrid[max(0, y - 10) : y + 11, max(0, x - 10) : x + 11]
        dist = np.hypot(xs - x, ys - y)
        weight = (k if name not in CREATIVE else np.maximum(k, b))[ys, xs] / 255
        idx = np.unravel_index(np.argmax(weight * np.exp(-(dist**2) / 45)), dist.shape)
        pts[name] = dict(
            drawn=[x, y],
            nearby_ink=[int(xs[idx]), int(ys[idx])],
            ink_strength=round(float(weight[idx]), 3),
            offset=round(float(dist[idx]), 2),
            kind="interpretation" if name in CREATIVE else "source landmark",
        )
    roll = math.degrees(
        math.atan2(
            PINS["L_iris"][1] - PINS["R_iris"][1], PINS["L_iris"][0] - PINS["R_iris"][0]
        )
    )
    summary = dict(
        crop=[0, 0, cut, h],
        removed_ui=671 - cut,
        axis="original image pixels, right and down",
        anatomical="R is wearer's right",
        marks=pts,
        iris_axis_deg=round(roll, 3),
        neutral_pixels=int((k > 20).sum()),
        blue_pixels=int((b > 20).sum()),
        mixed_pixels=int((u > 0).sum()),
        annotations="manually located in first sketch, nearest-ink search reports support only",
        parts=[dict(part=p, status=s, criterion=c) for p, s, c in PARTS],
    )
    need(
        summary["neutral_pixels"] > 5000
        and summary["blue_pixels"] > 5000
        and summary["mixed_pixels"] > 80,
        "Insufficient line evidence",
    )
    return summary, k, b, u


def build(source, native=False):
    parent = evidence(source, "02d-origin")
    p = parent / "drawing.jpg"
    need(digest(p) == HASH, "Unknown reference. Supply its own calibration.")
    with Image.open(p) as im:
        im.load()
        raw = im.convert("RGB")
    summary, k, b, u = analyze(raw)
    out = new_run("02d-intake")
    crop = raw.crop(tuple(summary["crop"]))
    crop.save(out / "clean.png")
    k_layer = tint(k, "#251e32")
    b_layer = tint(b, "#72ace5")
    mix = tint(u, "#e36b3d")
    for name, layer in [
        ("graphite", k_layer),
        ("construction", b_layer),
        ("overlap", mix),
    ]:
        layer.save(out / (name + ".png"))
    pads = [
        Layer("混线证据", mix, visible=False),
        Layer("深色笔迹", k_layer),
        Layer("蓝色探索线", b_layer),
        Layer("纸张", Image.new("RGBA", crop.size, "white")),
        Layer("原始裁切", crop.convert("RGBA")),
    ]
    before = write_ora(out / "split.ora", crop.size, pads)
    shape, decoded = read_ora(out / "split.ora")
    need(
        render(shape, decoded).tobytes() == before.tobytes(),
        "Layers cannot be replayed",
    )
    before.save(out / "both.png")
    overlay = crop.copy()
    d = ImageDraw.Draw(overlay)
    for name, point in summary["marks"].items():
        x, y = point["drawn"]
        color = "#19868b" if name not in CREATIVE else "#d7893c"
        d.ellipse((x - 5, y - 5, x + 5, y + 5), outline=color, width=2)
    overlay.save(out / "anchors.png")
    if native:
        native_stack(Path("D:/Krita (x64)/bin/krita.exe"), out, "split.ora", "split")
    summary.update(source=source, source_hash=HASH, script=digest(__file__))
    save(out / "observations.json", summary)
    seal(out)
    print(
        "VERIFIED",
        out.name,
        verify(out),
        summary["crop"],
        summary["iris_axis_deg"],
        [summary[key] for key in ("neutral_pixels", "blue_pixels", "mixed_pixels")],
    )
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", default=SOURCE)
    p.add_argument("--native", action="store_true")
    args = p.parse_args()
    build(args.source, args.native)
