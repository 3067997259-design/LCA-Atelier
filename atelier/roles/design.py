"""Draft contract for the first character, including explicit sources and overlap rules."""

import argparse
from ..common import new_run, read, save, seal, verify, digest
from ..c_measure import evidence, need
from .body import CHOICE, verify_rig
from .intake import HASH
from .pen import svg, raster, p, e, l, c, rect

PALETTE = {
    "hair": "f4dbbb",
    "under": "c89891",
    "skin": "ffe5d8",
    "iris": "49988b",
    "ribbon": "a4acd9",
    "jacket": "fff4e5",
    "collar": "515883",
    "ink": "664958",
    "gold": "f4c76b",
    "shoe": "835754",
    "skirt": "565884",
    "sock": "fff9ed",
}
DETAILS = [
    ("bang", "source", "slant toward the visible ear, open over the eyes"),
    ("clip", "source+brief", "one pale gold bar on anatomical right"),
    ("ribbon", "source+proposal", "half-up knot behind crown, two loops and two tails"),
    (
        "collar",
        "source+proposal",
        "sailor V in front, square flap on back, single ivory inset stripe",
    ),
    ("cuff", "source+proposal", "gathered wrist and soft long sleeves"),
    ("front-tie", "source+proposal", "sailor scarf with a restrained gold pin"),
    ("hem", "source", "floating gathered edge, binding under bodice"),
    ("skirt", "proposal", "soft ink-blue pleats with two unequal lines"),
    ("socks", "proposal", "cream, ribbed ankle, slight gather"),
    ("shoe", "proposal", "round toe, single strap and brass buckle"),
    (
        "iris",
        "proposal",
        "sea glass green, dark pupil, copper light at base, two lights",
    ),
]
VIEWS = {
    "front": dict(yaw=0, clip=True, face=True),
    "profile": dict(yaw=90, clip=True, face=True),
    "back": dict(yaw=180, clip=False, face=False),
    "left": dict(yaw=-90, clip=False, face=True),
}
# Space in the reference image. Two - and only two - selected hair segments pass underneath fingers.
CONTACTS = [
    dict(
        side="R",
        palm=[153, 496],
        width=76,
        skin=[161, 489],
        hair=[165, 489],
        fiber_width=22,
        wrist=[134, 540],
        cuff=[132, 552],
    ),
    dict(
        side="L",
        palm=[304, 443],
        width=66,
        skin=[304, 450],
        hair=[303, 452],
        fiber_width=24,
        wrist=[321, 479],
        cuff=[324, 488],
    ),
]
STACK = [
    "ribbon",
    "rear-hair",
    "skin",
    "blouse",
    "face",
    "eye",
    "cap",
    "scarf",
    "sleeves",
    "palm",
    "locks",
    "fingers",
    "fringe",
    "clip",
]
RULES = [
    ("ribbon", "rear-hair"),
    ("rear-hair", "face"),
    ("face", "eye"),
    ("palm", "locks"),
    ("locks", "fingers"),
    ("eye", "fringe"),
    ("sleeves", "fingers"),
    ("skin", "blouse"),
    ("blouse", "scarf"),
    ("fringe", "clip"),
]


def inspect(spec):
    flags = {}
    rig = spec["figure"]
    flags["figure"] = all(verify_rig(rig).values()) and rig["heads"] == CHOICE
    flags["source"] = spec["source_hash"] == HASH
    flags["parts"] = len(spec["details"]) == len(DETAILS) and set(
        x[0] for x in DETAILS
    ) == set(x[0] for x in spec["details"])
    flags["layers"] = (
        len(set(spec["order"])) == len(spec["order"])
        and set(spec["order"]) == set(STACK)
        and all(spec["order"].index(a) < spec["order"].index(b) for a, b in RULES)
    )
    flags["clip"] = spec["clip_side"] == "R" and spec["views"] == VIEWS
    flags["contacts"] = len(spec["grip"]) == 2 and {
        a["side"] for a in spec["grip"]
    } == {"L", "R"}
    from math import dist

    for a in spec["grip"]:
        key = a["side"]
        flags["hold_" + key] = (
            dist(a["palm"], a["hair"]) < 0.4 * a["width"]
            and dist(a["skin"], a["hair"]) < a["fiber_width"] * 0.5
            and dist(a["wrist"], a["cuff"]) <= 15
        )
    flags["shape"] = (
        spec["tie_point"] == "crown-back"
        and spec["loop_count"] == spec["tail_count"] == 2
    )
    flags["priority"] = spec["adopted"] is False
    return flags


def preview(spec, under):
    marks = read(under / "observations.json")["marks"]
    from PIL import Image

    im = Image.open(under / "clean.png").convert("RGBA")
    src = rect(0, 0, 649, 765, "fffaf5", o=0.69)
    for k in (
        "crown",
        "chin",
        "R_iris",
        "L_iris",
        "ear",
        "barrette_top",
        "barrette_end",
    ):
        x, y = marks[k]["drawn"]
        src += c(x, y, 4, "54547f")
    src += l("M230 299L306 244 M236 112L277 143", "71668c", 2)
    src += p(
        "M296 106Q341 20 376 16Q475 146 548 270Q540 305 493 344L491 378L373 356L291 136Z",
        "b5add8",
        "766f9d",
        1.5,
        0.53,
    )
    src += p(
        "M157 480L266 593L375 410L338 389L258 503L178 447Z",
        "616985",
        "434a72",
        1.6,
        0.55,
    )
    src += l("M180 459L83 625L134 540 M397 383L448 676L321 479", "b56241", 4)
    for a in spec["grip"]:
        x, y = a["palm"]
        src += e(x, y, 36, 39, "e9bd9e", "855a56", 1)
        x, y = a["hair"]
        src += l(
            f"M{x - 8} {y - 55} Q{x - 12} {y + 48} {x + 13} {y + 79}",
            "ebc46a",
            a["fiber_width"],
        )
        x, y = a["skin"]
        for z in range(-1, 3):
            src += l(f"M{x - 16} {y + z * 10}l30 -4", "b46756", 7)
        src += c(*a["wrist"], 5, "fffef7", "8e413b", 2)
    im.alpha_composite(raster(svg((0, 0, 649, 765), src)))
    return im


def build(parent):
    root = evidence(parent, "02d-body")
    chart = read(root / "body.json")
    prior = evidence(chart["parent"], "02d-intake")
    source = read(prior / "observations.json")
    selected = next(
        x["figure"]
        for x in chart["choices"]
        if x["figure"]["heads"] == chart["selected"]
    )
    spec = dict(
        schema="atelier.person/1",
        slot="study-01",
        title="晴汐",
        title_status="working title only",
        adopted=False,
        source_hash=source["source_hash"],
        source=source["source"],
        intake=prior.name,
        body=root.name,
        color=PALETTE,
        figure=selected,
        clip_side="R",
        tie_point="crown-back",
        loop_count=2,
        tail_count=2,
        order=STACK,
        details=DETAILS,
        grip=CONTACTS,
        views=VIEWS,
        policy=dict(
            fixed=[
                "face outline",
                "hairpin side",
                "number of ribbons",
                "garment seams",
                "head ratio",
            ],
            redesign=["palette if explicitly requested", "optional accessories"],
            variable=[
                "expression",
                "iris lighting",
                "wind",
                "gravity folds",
                "view projection",
            ],
        ),
        provenance=dict(
            study="Hand-authored geometric character rig, assisted sketch registration",
            raw="Only the user supplied black and blue sketch",
            brief="Comparison palette and shape notes follow the user's later text",
            reconstructed="New proposals are not established character facts",
        ),
        script=digest(__file__),
    )
    checks = inspect(spec)
    need(all(checks.values()), "Inconsistent part hierarchy")
    out = new_run("02d-wardrobe")
    save(out / "design.json", spec)
    save(out / "checks.json", checks)
    preview(spec, prior).save(out / "contacts.png")
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--body", required=True)
    build(a.parse_args().body)
