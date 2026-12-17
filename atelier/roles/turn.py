from PIL import Image, ImageDraw, ImageFont
import numpy as np
import argparse
from .design import VIEWS, inspect
from .pen import save_art
from .portrait import separate
from ..common import new_run, save, read, digest, seal, verify
from ..c_measure import need, evidence

from .pen import at
from .heads import (
    nape,
    sidehair,
    bowfront,
    frontface,
    frontcap,
    expression,
    bar,
    profile,
    profile_bow,
    back_hair,
    sidelock,
)
from .fabric import materials, pin
from .uniform import torso, skirt, leg, arm

BOX = (-240, -78, 480, 1260)


def turn(view, mood="still", reveal=False):
    side = view in ("profile", "left")
    back = view == "back"
    kind = "profile" if side else view
    skin, top, collar = torso(kind)
    lower = (
        at(leg(kind), -3, 610)
        if side
        else "".join(
            at(leg(kind), sign * 52, 610, -sign, 1, -sign * 1.8) for sign in (-1, 1)
        )
    )
    arms = (
        at(arm(), 0, 247, 0.88, 1, 1)
        if side
        else "".join(
            at(arm(), sign * 86, 247, -sign, 0.997, -sign * 10.38) for sign in (-1, 1)
        )
    )
    gear = skirt(0.77 if side else 1, kind)
    if side:
        layers = [
            ("drape", sidehair()),
            ("legs", lower),
            ("skin", skin),
            ("top", top),
            ("skirt", gear),
            ("arm", arms),
            ("collar", collar),
            ("profile", profile()),
            ("lock", at(sidelock(), 61, 4, 0.66, 0.978, -5)),
            ("bow", profile_bow()),
        ]
        if view == "profile":
            layers.append(("clip", at(pin(), 14, 46, 0.72, None, 18)))
        else:
            layers = [(k, at(b, 0, 0, -1, 1)) for k, b in layers]
        return layers
    layers = [
        ("legs", lower),
        ("skin", skin),
        ("top", top),
        ("skirt", gear),
        ("arm", arms),
        ("collar", collar),
    ]
    if back:
        if not reveal:
            layers += [("drape", nape()), ("bow", back_hair())]
        return layers
    return (
        [("bow", bowfront()), ("drape", nape())]
        + layers
        + [
            ("face", frontface()),
            ("expression", expression(mood)),
            ("locks", sidelock() + at(sidelock(), 0, 0, -1, 1)),
            ("cap", frontcap()),
            ("clip", bar()),
        ]
    )


def font(size, face="msyh"):
    return ImageFont.truetype(
        "C:/Windows/Fonts/" + face + (".ttc" if face.startswith("msyh") else ".ttf"),
        size,
    )


def measure(images, view, levels):
    a = {key: np.array(im.getchannel("A")) > 127 for key, im in images.items()}
    need(("clip" in images) == VIEWS[view]["clip"], "Barrette visibility")
    if "clip" in images:
        ys, xs = np.where(a["clip"])
        need(
            (xs.mean() < 240) == (view == "front")
            and ys.mean() < 170
            and len(ys) > 100,
            "Wrong temple",
        )
    shoulder = np.where(a["arm"])[0].min() - 78
    shoe = np.where(a["legs"])[0].max() - 78
    edge = np.where(a["skirt"])[0].max() - 78
    need(
        abs(shoulder - levels["shoulder"] + 17) < 7
        and abs(shoe - levels["toe"]) < 4
        and abs(edge - levels["skirt"]) < 3,
        "Profile height drift",
    )
    need(a["skirt"][78 + 592, 185:295].all(), "Open garment")
    combined = np.logical_or.reduce(list(a.values()))
    need(combined[78 + 520 : 78 + 634, 205:275].all(), "Coverage")
    need(
        not (
            combined[0].any()
            or combined[-1].any()
            or combined[:, 0].any()
            or combined[:, -1].any()
        ),
        "Clipped drawing",
    )
    eye = None
    if view != "back":
        key = "expression" if view == "front" else "profile"
        x = 240 + {"front": 36, "profile": 55, "left": -55}[view]
        z = np.array(images[key])[175:240, x - 16 : x + 17].astype(int)
        ys, xs = np.where((z[:, :, 1] - z[:, :, 0] > 18) & (z[:, :, 3] > 230))
        need(
            len(ys) > 27 and abs(float(ys.mean()) + 97 - levels["eye"]) < 10,
            "Wrong iris",
        )
        eye = round(float(ys.mean() + 97), 1)
    return dict(
        shoulder_cap_top=int(shoulder),
        iris_green_center=eye,
        skirt=int(edge),
        sole=int(shoe),
        clip="clip" in images,
    )


def board(folder, levels):
    sheet = Image.new("RGB", (3120, 2300), "#fffaf2")
    d = ImageDraw.Draw(sheet)
    d.text((128, 68), "晴汐   /   四向设定", font=font(66, "msyhbd"), fill="#323951")
    d.text(
        (130, 167),
        "01     •     CHARACTER STUDY      /      TURNAROUND                                     5.75 HEADS      +      1 HEAD = 200 u",
        font=font(27, "georgia"),
        fill="#7c6870",
    )
    for n, label in [
        ("crown", "头顶"),
        ("eye", "视线"),
        ("jaw", "下颌"),
        ("shoulder", "肩"),
        ("hem", "下摆"),
        ("band", "裙腰"),
        ("skirt", "裙边"),
        ("knee", "膝"),
        ("toe", "鞋底"),
    ]:
        y = 370 + int(levels.get(n, 0) * 1.44)
        d.line((108, y, 3000, y), "#c6bec2", 2)
        d.text((86, y - 24), label, font=font(20), fill="#8e7673")
        d.text(
            (2960, y - 28),
            str(int(levels.get(n, 0))),
            font=font(21, "georgia"),
            fill="#88747b",
        )
    for i, (k, label) in enumerate(
        zip(
            VIEWS,
            (
                "正 面    /    FRONT",
                "右 侧    /    RIGHT",
                "背 面    /    BACK",
                "左 侧    /    LEFT",
            ),
            strict=True,
        )
    ):
        a = (
            Image.open(folder / (k + ".png"))
            .convert("RGBA")
            .resize((691, 1814), Image.Resampling.LANCZOS)
        )
        x = 485 + i * 720
        sheet.paste(a, (x - 346, 258), a)
        d.text((x, 2130), label, anchor="mm", font=font(34, "msyhbd"), fill="#424269")
    sheet.save(folder / "views.png")


def build(portrait):
    d = evidence(portrait, "02d-portrait")
    w = evidence(read(d / "checks.json")["wardrobe"], "02d-wardrobe")
    spec = read(w / "design.json")
    need(all(inspect(spec).values()), "Invalid design")
    levels = spec["figure"]["levels"]
    records = {k: measure(separate(BOX, turn(k), 1), k, levels) for k in VIEWS}
    out = new_run("02d-views")
    for key in VIEWS:
        save_art(out, key, BOX, turn(key), materials(), 3)
    save_art(
        out,
        "seams",
        (-136, 213, 272, 245),
        [x for x in turn("back", reveal=True) if x[0] not in ("skin", "legs")],
        materials(),
        4,
    )
    board(out, levels)
    save(
        out / "views.json",
        dict(
            portrait=portrait,
            levels=levels,
            measurements=records,
            comment="Back construction proposed. Knee heights and nominal pupil line are guides. Green centroids vary with reflections.",
            script=digest(__file__),
        ),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--portrait", required=True)
    build(**vars(a.parse_args()))
