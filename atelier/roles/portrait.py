import re
import argparse
from PIL import Image, ImageChops
import numpy as np
from .pen import save_art, on_white
from .intake import PINS
from .design import PALETTE, inspect
from ..common import new_run, save, read, digest, seal, verify
from ..canvas import Layer, write_ora, read_ora, render
from ..c_measure import need, evidence

from .fabric import materials, pin
from .pen import at, svg, raster
from .face import head, features
from .locks import waterfall, tresses, cap, fringe, strands
from .torso import torso, blouse, collar, sleeves, palms, grasp
from .design import STACK

FRAME = (0, 0, 649, 765)


def portrait(mood="still"):
    pieces = [
        waterfall(),
        tresses(),
        torso(),
        blouse(),
        head(),
        features(mood),
        cap(),
        collar(),
        sleeves(),
        palms(),
        strands(),
        grasp(),
        fringe(),
        at(pin(), 239, 108, 1, 1, 36),
    ]
    return list(zip(STACK, pieces, strict=True))


def paint(mood="still", zoom=2):
    return raster(svg(FRAME, "".join(b for a, b in portrait(mood)), materials(), zoom))


def separate(frame, parts, scale=2):
    return {a: raster(svg(frame, b, materials(), scale)) for a, b in parts if b}


def project(folder, name, images):
    layers = []
    for key, im in reversed(list(images.items())):
        bbox = im.getbbox()
        need(bbox, key + " empty")
        layers.append(Layer(key, im.crop(bbox), *bbox[:2]))
    size = im.size
    merged = write_ora(folder / (name + ".ora"), size, layers)
    s2, l2 = read_ora(folder / (name + ".ora"))
    need(
        [a.name for a in layers] == [a.name for a in l2]
        and all(
            a.image.tobytes() == b.image.tobytes()
            for a, b in zip(layers, l2, strict=True)
        )
        and render(s2, l2).tobytes() == merged.tobytes(),
        "Roundtrip",
    )
    merged.save(folder / (name + ".png"), compress_level=4)
    return merged


def treatment(parts, ink):
    colors = dict(
        hairTop="hair",
        curl="hair",
        glaze="hair",
        hairShade="under",
        skinFace="skin",
        peach="skin",
        hand="skin",
        skinD="skin",
        bow="ribbon",
        bowL="ribbon",
        bowD="ribbon",
        cotton="jacket",
        shade="jacket",
        silk="jacket",
        navy="collar",
        tie="collar",
        night="collar",
        lash="ink",
        sclera="sock",
    )

    def replace(m):
        name = m[1]
        if name == "glaze" or name == "flush" or name == "glow" or name == "pearl":
            return "none"
        if name not in PALETTE and name not in colors:
            return m[0]

        return "#" + (
            "fffefa" if ink and name != "lash" else PALETTE[colors.get(name, name)]
        )

    def treatment_element(m):
        raw = m[0]
        if 'fill="' not in raw:
            return raw
        if 'stroke="' in raw or 'fill="none"' in raw or "@" in raw:
            return raw
        if "url(#" in raw and "url(#glaze)" not in raw:
            return raw
        if any(
            shade in raw
            for shade in [
                "234959",
                "243144",
                "fffef5",
                "fffcea",
                "fffbe1",
                "6b4753",
                "934e5a",
                "8d5057",
            ]
        ):
            return raw
        return ""

    return [
        (
            k,
            re.sub(
                r"url\(#(\w+)\)",
                replace,
                re.sub(r"<(?:path|ellipse)[^>]*/>", treatment_element, b),
            ),
        )
        for k, b in parts
    ]


REGIONS = {
    "crown": "cap",
    "chin": "face",
    "nose": "eye",
    "lips": "eye",
    "ear": "face",
    "barrette": "clip",
    "grip": "fingers",
    "lock": "locks",
    "sailor": "scarf",
    "hem": "blouse",
    "navel": "skin",
    "bow": "ribbon",
    "shoulder": "sleeves",
    "elbow": "sleeves",
}


def audit(images, spec):
    need(
        list(images) == STACK and all(inspect(spec).values()),
        "Wrong part order or design",
    )
    alpha = {k: np.asarray(im.getchannel("A")) > 135 for k, im in images.items()}
    counts = {}
    for pt in spec["grip"]:
        x, y = pt["hair"]
        slab = np.s_[y - 28 : y + 28, x - 34 : x + 34]
        hand = alpha["fingers"][slab]
        lock = alpha["locks"][slab]
        knuckle = alpha["palm"][slab]
        common = int((hand & lock & knuckle).sum())
        light = int((lock & ~hand).sum())
        counts[pt["side"]] = [common, light]
        need(common > 100 and light > 50, "Lost grip")
    distances = {}
    for label, (x, y) in PINS.items():
        component = next(
            (v for pattern, v in REGIONS.items() if pattern in label.split("_")), "eye"
        )
        ys, xs = np.where(
            alpha[component][max(0, y - 45) : y + 46, max(0, x - 45) : x + 46]
        )
        dx = xs - min(x, 45)
        dy = ys - min(y, 45)
        distances[label] = round(float(np.hypot(dx, dy).min(initial=100)), 2)
    need(max(distances.values()) <= 24, "Out of register " + str(distances))
    im = np.asarray(images["eye"])
    lights = {}
    for pt in ("R_iris", "L_iris"):
        x, y = PINS[pt]
        q = im[y - 18 : y + 18, x - 18 : x + 18, :3].astype(int)
        lights[pt] = [
            int(v.sum())
            for v in (q.max(2) < 80, (q[:, :, 1] - q[:, :, 0]) > 24, q.min(2) > 236)
        ]
        need(min(lights[pt]) >= 10, "Iris extinction")
    return dict(
        hand_overlap_and_uncovered_hair=counts,
        eye_dark_green_white=lights,
        anchor_to_nearest_unoccluded_layer_ink_or_fill_px=distances,
        metric_limit="Part support only, before compositing. Does not detect all visible contour or anatomy errors.",
    )


def build(wardrobe, first):
    src = evidence(wardrobe, "02d-wardrobe")
    spec = read(src / "design.json")
    need(
        read(evidence(first, "02d-first") / "study.json")["wardrobe"] == wardrobe,
        "First mismatch",
    )
    source = evidence(spec["intake"], "02d-intake")
    pieces = portrait()
    checks = audit(separate(FRAME, pieces, 1), spec)
    out = new_run("02d-portrait")
    high = save_art(out, "portrait", FRAME, pieces, materials(), 4)
    im = on_white(high.resize(FRAME[2:], Image.Resampling.LANCZOS))
    clean = Image.open(source / "clean.png").convert("RGB")
    ImageChops.multiply(
        Image.blend(im, Image.new("RGB", im.size, "white"), 0.36), clean
    ).save(out / "registration.png")
    for ink in (True, False):
        proof = save_art(
            out, "line" if ink else "flat", FRAME, treatment(pieces, ink), scale=3
        )
        for key in ["L_iris", "R_iris"]:
            x, y = PINS[key]
            crop = np.array(
                proof.crop(((x - 9) * 3, (y - 9) * 3, (x + 9) * 3, (y + 9) * 3))
            )
            need(
                int((crop[:, :, :3].max(2) < 89).sum()) >= 80,
                "Eye lost in line or flat",
            )
    before = project(out, "parts", separate(FRAME, pieces))
    check = paint()
    delta = np.abs(
        np.asarray(on_white(check)).astype(int) - np.asarray(on_white(before))
    )
    checks.update(
        ora_layers=len(pieces),
        ora_exact=True,
        svg_vs_layered_mean_rgb=float(delta.mean()),
        svg_vs_layered_max=int(delta.max()),
    )
    need(delta.mean() < 0.2, "Assembly mismatch")
    save(
        out / "checks.json",
        dict(
            **checks,
            first=first,
            wardrobe=wardrobe,
            script=digest(__file__),
            status="candidate",
            changes=[
                "closed collar and wrist gaps",
                "cheek marks re-spaced",
                "restored ear and upper lid",
            ],
        ),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wardrobe", required=True)
    parser.add_argument("--first", required=True)
    build(**vars(parser.parse_args()))
