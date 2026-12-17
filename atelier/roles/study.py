"""A held-out yaw. Near ear and clip on the same side. New contours, no inverted portrait."""

import argparse
from .pen import p, l, at, star, save_art, strokes
from .fabric import (
    HAIR,
    INK,
    SKIN,
    NAVY,
    CLOTH,
    materials,
    pin,
    ribbon,
    trailing,
    scarf,
)
from .heads import fly, nape, sidelock
from .face import eye, ear, lips
from ..common import new_run, save, digest, seal, verify
from ..c_measure import evidence, need
from .portrait import separate

VIEW = (-246, -74, 462, 531)


def draft():
    hair = (
        at(nape(), -16, 12, 1.1, 1, 7)
        + p(
            "M-148 278Q-139 164 -103 69L-68 63Q-119 214 -117 238L-115 206L-137 277Z",
            "@hair",
        )
        + p(
            "M64 78Q95 75 101 132Q92 120 89 126Q103 174 85 232L71 271L55 266Q74 196 62 118Z",
            "@under",
            HAIR,
            1.6,
        )
        + l("M-101 97Q-136 167 -135 256M-100 130Q-101 177 -111 201", HAIR, 1.18)
    )
    bow = (
        at(trailing(), -71, 45, 0.96, 1.19, 3)
        + at(trailing(), -92, 72, 0.7, 1.19, -6)
        + at(ribbon(), -56, 41, 0.84, 1, -10)
    )
    neck = p(
        "M-21 157L22 174L29 214Q32 232 69 242L59 299L-52 232Q-17 221 -21 157Z",
        "@peach",
        SKIN,
        1.64,
    ) + p("M-17 177L23 180L27 216Q-7 203 -18 204Z", "@skinD")
    clothes = p(
        "M-100 264Q-91 236 -28 224Q23 247 59 256L85 239Q107 241 116 273L149 460H-141Z",
        "@silk",
        CLOTH,
        1.85,
    )
    clothes += p(
        "M-105 253Q-118 263 -118 304L-140 455H-39Q-34 357 -44 277Z",
        "@cotton",
        CLOTH,
        1.85,
    ) + p(
        "M-81 279L-58 284Q-43 353 -16 380L-29 364Q33 409 123 370Q92 395 -8 406L9 418L-25 419L-39 460L-61 449L-49 390Q-66 424 -120 442Q-72 411 -64 375L-89 391Q-63 342 -81 279",
        "@shade",
    )
    clothes += p(
        "M-113 265Q-90 231 -23 215L55 282Q81 216 101 242L115 276Q97 254 56 309Q-41 256 -113 295Z",
        "@navy",
        NAVY,
        1.95,
    ) + l("M-105 284Q-48 259 55 298Q99 246 111 264", "fff1dd", 3)
    clothes += at(scarf(), 54, 296, 0.62, 0.72, 5) + strokes(
        [
            (
                "M-88 298Q-54 324 -60 352M-41 310Q-35 343 -52 372M-86 338L-73 320M-101 408L-73 387M16 378Q52 396 91 379M-9 392Q58 414 126 390",
                CLOTH,
                1.2,
            )
        ]
    )
    cheek = p(
        "M-54 105Q-42 34 33 32Q79 37 87 92L83 129Q97 158 69 179L43 197Q35 202 24 198Q-23 184 -51 151Z",
        "@skinFace",
        INK,
        1.97,
    )
    cheek += p(
        "M-50 152Q-43 107 -9 98Q22 114 45 118Q24 93 27 83L54 107Q68 112 81 106L88 74L-24 40Z",
        "@skinD",
    )
    cheek += at(eye("close", "breeze", -1), -3, 129, -0.734, 0.785, 4) + at(
        eye("distant", "breeze"), 63, 127, 0.553, 0.667, -6
    )
    cheek += (
        p("M42 156L46 151L47 155Z", "c07162")
        + at(lips("breeze"), 37, 171, 0.73, 1, -3)
        + at(ear(), -58, 139, -0.636, 0.674, -4)
    )
    bangs = p(
        "M-101 178C-126 58 -86 1 -12 0Q95 -5 100 129L87 110L72 79Q77 96 86 109Q50 104 21 65Q27 91 45 110Q19 108 -10 81Q-26 100 -25 152Q-39 136 -32 96L-44 133Q-50 102 -70 125Q-75 140 -70 167L-84 149L-92 211Z",
        "@hairTop",
        HAIR,
        1.9,
    )
    bangs += p(
        "M-87 83Q-75 124 -78 148Q-67 97 -45 114Q-32 94 -27 68Q-43 103 -50 97L-49 87L-70 102L-66 96Q-76 99 -87 83M-1 59Q0 88 39 107Q16 101 -11 81L-18 92L-12 67M9 31Q30 89 73 97L50 70L55 84Q21 66 9 31",
        "@hairShade",
        o=0.58,
    )
    bangs += p(
        "M-64 41L-39 32L-41 37L-20 32L-17 39L-5 35L-3 46L-14 43L-11 49L-34 43L-59 58ZM6 40L19 37L22 40L41 38L53 45L63 42L74 56L59 54L49 46L53 52L32 48L29 51L18 46L11 51Z",
        "@glaze",
    )
    bangs += strokes(
        [
            (
                "M-81 98Q-22 69 -17 36M-33 45Q-32 56 -70 72M0 32Q12 93 50 105M24 41Q57 91 70 89M48 29Q83 52 87 97M-28 48Q-11 39 -10 83M-85 62Q-99 121 -88 158",
                HAIR,
                1.07,
            ),
            (
                "M-73 34Q-32 -4 26 10M-12 38L-14 46M14 29L25 49M63 40Q76 49 83 70",
                "fff7d0",
                2.6,
            ),
        ]
    )
    return [
        ("bow", bow),
        ("hair", hair),
        ("neck", neck),
        ("shoulder", clothes),
        ("lock-far", at(sidelock(), 26, -12, -0.87, 1.05, -2)),
        ("face", cheek),
        (
            "lock-near",
            at(sidelock(), 29, -28, 1.05, 1.17, -3)
            + p("M-46 112Q-45 100 -36 91Q-35 108 -43 140L-49 140Z", "@hairTop"),
        ),
        ("bangs", bangs + fly()),
        ("clip", at(pin(), -66, 62, 0.83, 1, -16) + star(-54, 61, 3.3, "ffffed")),
    ]


def build(views):
    src = evidence(views, "02d-views")
    layers = draft()
    colors = separate(VIEW, layers, 1)
    box = colors["clip"].getbbox()
    need(box[2] < 246 and box[3] < 188, "Pin changed side")
    out = new_run("02d-holdout")
    save_art(out, "study", VIEW, layers, materials(), 5)
    save(
        out / "study.json",
        dict(
            views=views,
            source=digest(src / "views.json"),
            script=digest(__file__),
            yaw="toward viewer right, showing anatomical right",
            construction="New quarter-turn cheek and hair, repeated eye/ear/clothing parts, drawn after views. Qualitative extrapolation, not a geometry reconstruction.",
            clip=box,
        ),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--views", required=True)
    build(**vars(a.parse_args()))
