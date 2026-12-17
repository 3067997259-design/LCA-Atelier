"""Matte treatment for the blue-assisted strata. All new paint below the graphite.

Closely related lighting effects share ORA layers. Raw plates are retained. No learned components and
no reference colour transfers. The small contact shadows are hypotheses.
"""

import sys
import time

import numpy as np
import cv2
from PIL import Image

from ..common import verify
from .session import source, scoped, save, seal, check, utc, digest, read
from .focus import HOME
from .gaze_move import archive_source
from .glaze import plate, iris_tone, depth, blurred, smooth, spread
from .diagnostics import exact_graphite
from .plates import rgba, quant, thumbnail, save_ora, grow
from .materials import source_data
from .flat import HAIR, TOP, TIE, COLLAR, BOW, PIN, EAR, EYE, NECK, FACE, HAND, IRIS, marks, coord


def support(field, ink, blue, p):
    x, y, c, u, v, d, a, b = coord(ink.shape, p)
    held = field[:, :, IRIS] + field[:, :, EYE] + field[:, :, FACE] + field[:, :, EAR]
    labels = field.argmax(2)
    # Prefer evidence shared between a construction stroke and an
    # interface. A diagonal through an otherwise solid region is uncertain.
    barriers = cv2.dilate(labels.astype(np.uint8), np.ones((5, 5), np.uint8)) != cv2.erode(
        labels.astype(np.uint8), np.ones((5, 5), np.uint8)
    )
    near = blurred(grow(barriers, 2), 2.03)
    sx = cv2.Sobel(blue, -1, 1, 0)
    sy = cv2.Sobel(blue, -1, 0, 1)
    ridge = blurred(np.abs(sx) + np.abs(sy), 1.92)
    # Keep only the middle of a broad construction stroke in the
    # contact layer. The measured blue pixels are the entire support.
    from .flat import thin

    cursor = thin(blurred(blue, 0.819) > 31).astype(np.float32)
    centre = blurred(cursor, 1.059) * 2.85
    fading = blurred(cursor, 1.93) * 2.54
    soft_edge = blurred(smooth((blue - 22.0) / 78.0), 0.64)
    pencil = soft_edge * (0.05 + 0.91 * smooth(centre) + 0.17 * fading)
    weak = pencil * smooth((ridge - 3.0) / 33.0)
    off = 1.0 - blurred(grow(ink > 61, 1), 1.82)
    distance = (y - p["chin"][1]) / d
    bow = field[:, :, BOW]
    cloth = field[:, :, TOP] + field[:, :, TIE] + field[:, :, COLLAR]
    shadow = (0.159 * cloth + 0.352 * bow + 0.081 * field[:, :, HAIR]) * (0.66 + 0.34 * near)
    shadow *= 1.0 - held
    # The strongest blue separators can carry a soft edge in the hair
    # ribbon and the skirt-facing hem, without retracing the visible ink.
    low = 1.0 - smooth((a + 1.25) / 1.27) * smooth((-0.11 - b) / 0.92) * (1.0 - bow)
    lift = shadow * off * weak * low
    lift = blurred(lift, 0.48)
    # Suppress double contours around the face and the iris.
    frame = blurred(grow(held > 0.4, 4), 1.17)
    mask = near * weak * off * (1.0 - frame) * (0.44 + 0.224 * smooth((distance + 0.36) / 0.792))
    mask = blurred(mask, 0.47)
    build = blue * (0.033 + 0.038 * smooth(distance / 0.671)) * (1.0 - 0.776 * smooth((ink - 2.0) / 74.0))
    erase = field[:, :, NECK] * smooth((y - p["hem"][1] + 6) / 11.0)
    return [
        ("53 · original studies in blue", rgba((121, 127, 158), build * (1.0 - 0.7 * erase))),
        ("54 · secondary pencil", rgba((127, 115, 141), lift * 255 * (1.0 - erase))),
        ("56 · contact at blue boundaries", rgba((94, 82, 104), mask * 255 * (1.0 - erase))),
    ]


def soft_volume(field, ink, blue, p, src):
    x, y, c, u, v, d, a, b = coord(ink.shape, p)
    hair = field[:, :, HAIR]
    skin = field[:, :, FACE] + field[:, :, NECK] + field[:, :, HAND]
    tie = field[:, :, TIE]
    neck = field[:, :, COLLAR]
    cloth = field[:, :, TOP]
    hand = field[:, :, HAND]
    bow = field[:, :, BOW]
    lead = smooth((ink - 8.0) / 99.0)
    draft = smooth((blue - 13.0) / 61.0)
    contour = lead + 0.23 * draft * (1.0 - lead)
    # The darkening near a contour is wider at a root and below a cuff.
    rim = spread(contour, 3.2, 4.9, 2.73)
    diff = spread(contour, 8.4, 9.0, 10.55)
    lock = spread(hair, 5.0, 8.0, 4.7) * np.maximum(0.0, 1.0 - hair)
    touch = spread(hand, 6.0, 9.0, 4.8) * (1.0 - hand)
    chin = spread(field[:, :, FACE], 5.0, 8.55, 4.01) * field[:, :, NECK]
    trim = spread(tie + neck, 4.0, 5.0, 3.85) * cloth
    # Fold faces are estimated locally by shading one side of a visible
    # pencil mark. Sensitivity near ambiguous areas is reduced.
    indent = np.maximum(spread(contour, 2.6, 5.2, 4.68) - spread(contour, -1.0, -3.0, 3.75), 0.0)
    shadow = cloth * (0.86 * lock + 0.69 * touch + 0.64 * trim + 0.52 * rim + 0.37 * diff + 0.34 * indent)
    front = blurred(np.asarray(Image.open(src / "front.png"), np.float32) / 255, 1.23)
    hair_shade = hair * (0.36 * rim + 0.39 * diff + 0.35 * touch + 0.36 * indent)
    hair_shade += hair * spread(front, 7.0, 7.0, 3.16) * (1.0 - front) * 0.47
    # The neck in contact with the hair remains warmer than the uniform.
    contact = (0.47 * lock + 0.36 * rim + 0.29 * indent) * skin + 0.87 * chin + 0.17 * hand * diff
    # Vary the light across the fibres of the bow, then let the original
    # separators provide a second direction at each knot.
    cx, cy = p["crown"]
    rx = (x - cx) / d
    ry = (y - cy) / d
    dist = np.hypot(rx, ry)
    f = bow * (
        0.356 * rim
        + 0.376 * diff
        + 0.28 * spread(hair, 9.0, 7.0, 4.0)
        + 0.452 * indent
        + 0.22 * smooth(1.27 - dist)
    )
    navy = (tie + neck) * (0.48 * rim + 0.22 * diff + 0.486 * lock + 0.51 * touch + 0.36 * indent)
    gleam = (tie + neck) * np.maximum(0, spread(contour, -2.0, -4.0, 3.5) - rim)
    # Broad broken reflections over the crown. They are cut by the
    # original strokes, never by hand-placed new lines.
    crossing = np.exp(-(((np.hypot((a + 0.12) / 1.49, (b - 0.05) / 1.84) - 0.694) / 0.052) ** 2))
    fade = smooth((-0.25 - b) / 0.54) * smooth((1.26 - abs(a)) / 0.57)
    gleam_hair = (
        hair * (0.49 * crossing * fade + 0.43 * spread(lead, -3.0, -5.0, 4.46)) * (1.0 - 0.88 * lead)
    )
    warmth = hair * (0.093 + 0.178 * smooth((1.135 - b) / 2.187)) * (1.0 - rim)
    gold = field[:, :, PIN]
    bar = gold * spread(lead, -1.2, -1.6, 1.1)
    alpha = np.array(Image.open(src / "stripe.png"), np.float32) / 255.0
    return [
        ("20 · sunlit ground", rgba((255, 247, 211), warmth * 134)),
        ("21 · hair overlap", rgba((172, 134, 143), hair_shade * 127)),
        ("22 · blouse and cuffs", rgba((147, 121, 142), shadow * 92)),
        ("23 · face, fingers, neck", rgba((210, 125, 115), contact * 93)),
        ("24 · blue bow", rgba((104, 99, 145), f * 177)),
        ("25 · neckwear folds", rgba((57, 59, 98), navy * 193)),
        ("26 · soft reflected light", rgba((209, 205, 226), gleam * 123)),
        ("27 · collar trim", rgba((250, 246, 235), alpha * 212)),
        ("28 · hair light", rgba((255, 255, 240), gleam_hair * 175)),
        ("29 · pin", rgba((255, 244, 176), bar * 223)),
    ]


def combine(stack, size):
    built = Image.new("RGBA", size)
    for entry in stack:
        if len(entry) == 2 or entry[2]:
            built.alpha_composite(entry[1].convert("RGBA"))
    return built


def run(tag, material):
    t = time.monotonic()
    src = scoped(HOME, material)
    verify(src)
    lab, ink, blue, j = source_data()
    p = marks()
    reference = read(src / "paths.json")
    check(digest(src / "field.npz") == reference["result"], "Material changed")
    with np.load(src / "field.npz", allow_pickle=False) as z:
        field = z["data"].astype(np.float32)
    field /= np.maximum(field.sum(2, keepdims=True), 1e-6)
    out = scoped(HOME, tag)
    out.mkdir()
    archive_source(out, __file__, "glaze.py", "strata.py")
    graphite = Image.open(source("ink")).convert("RGBA")
    guide = Image.open(source("blue")).convert("RGBA")
    stack = plate(field, lab, ink, blue, p)
    base = combine(stack, graphite.size)
    base.save(out / "material.png")
    base.alpha_composite(graphite)
    base.save(out / "no-light.png")
    marks_stack = [("80 · original graphite", graphite), ("90 · construction (off)", guide, False)]
    # Keep the compact stack readable by the existing 32-layer reader.
    # Lighting families can be switched off. Preserve the source plates
    # separately so the grouping does not cost any editing information.
    plate_dir = out / "effects"
    plate_dir.mkdir()
    energy = soft_volume(field, ink, blue, p, src)
    for label, im in energy:
        im.save(plate_dir / (label[:2] + ".png"))
    clusters = [
        ("21 · hair and sunlight", (0, 1)),
        ("23 · cloth and skin contacts", (2, 3)),
        ("25 · ribbon and neckwear", (4, 5, 6)),
        ("27 · collar trim", (7,)),
        ("29 · hair and clip light", (8, 9)),
    ]
    for label, ids in clusters:
        stack.append((label, combine([energy[i] for i in ids], graphite.size)))
    stack += depth(lab, ink, field, p)
    iris, reflection, centres = iris_tone(lab, blue, ink, field, p)
    under = support(field, ink, blue, p)
    combine(stack + under + marks_stack, graphite.size).save(out / "no-pupil.png")
    stack += [("41 · iris / construction centres", iris), ("42 · paper reflections", reflection)]
    combine(stack + marks_stack, graphite.size).save(out / "no-blue.png")
    stack += under + marks_stack
    picture = save_ora(
        out, "wash", stack, full_extent=("80 · original graphite", "90 · construction (off)")
    )
    remain = 1.0 - field.max(axis=2)
    caution = np.asarray(Image.open(src / "risk.png"), np.float32) / 255
    score = np.maximum(2.0 * remain, caution)
    Image.fromarray(quant(score * 255.0)).save(out / "ambiguity.png")
    layer = rgba((212, 77, 79), smooth(score) * 155)
    Image.alpha_composite(picture.convert("RGBA"), layer).save(out / "flagged.png")
    thumbnail(picture).save(out / "thumbnail.png")
    proof = exact_graphite(out / "wash.ora")
    check(proof["exact"], "Graphite layer changed")
    save(
        out / "wash.json",
        dict(
            at=utc(),
            study=material,
            layers=len(stack),
            duration_s=time.monotonic() - t,
            calls=0,
            posthoc=True,
            source=digest(src / "field.npz"),
            ink=proof,
            eyes=centres,
            uncertain=int((score > 0.72).sum()),
            legacy_landmarks=len(p),
            new_landmarks=0,
            effect_groups=clusters,
            source_plates=[label for label, _ in energy],
            comment="Pose-specific boundary and value test. Same calibration sketch. No reference import.",
        ),
    )
    seal(out)
    print(tag, len(stack), proof["rgba_diff_px"], flush=True)


if __name__ == "__main__":
    run(*sys.argv[1:])
