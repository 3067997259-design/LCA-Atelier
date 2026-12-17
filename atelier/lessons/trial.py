"""Paired exercise, renderer-level ablations and independent raster observations."""

import sys
import numpy as np
from . import action, portrait, costume, seat, catalog
from .chain import trace, finish
from ..common import new_run, read, digest
from ..c_measure import need
from ..roles.pen import svg, raster
from ..reference.fetch import RAW
from ..reference.catalog import SOURCE

TAGS = ("hair", "turn", "seat")
DROPS = {
    "hair": {
        "grip": ["K29"],
        "strands": ["D21"],
        "cuff": ["K32"],
        "sleeve": ["C06"],
        "tension": ["C16"],
        "posture": ["P012-2", "P067-3", "P030-2"],
    },
    "turn": {"eye": ["K05"], "chin": ["K08"], "lid": ["D20"], "clip": ["K13"]},
    "seat": {
        "floor": ["K26"],
        "lean": ["K21"],
        "fold": ["C10"],
        "posture": ["P065-3", "P063-3"],
    },
}


def panel(mask):
    yy, xx = np.nonzero(mask)
    need(len(xx) > 25, "Empty region")
    return int(xx.max() - xx.min() + 1)


def observations(r, pic):
    a = np.asarray(pic, dtype=np.int16)
    if r["task"] == "hair":
        layers = action.hand(r, True)
        thumb, lock, fingers = [
            np.asarray(raster(svg((-100, -40, 180, 200), v, portrait.materials(), 3)))[
                :, :, 3
            ]
            > 127
            for v in layers
        ]
        need(
            (thumb & lock & fingers).any() and (thumb & ~(lock | fingers)).any(),
            "No contact overlap",
        )
        return dict(
            contact_px=int((thumb & lock & fingers).sum()),
            visible_thumb=int((thumb & ~(lock | fingers)).sum()),
            note="3x contact-mask overlap measures projected coverage only",
        )
    if r["task"] == "turn":
        vis = a[622:804]
        key = (
            (vis[:, :, 1] > vis[:, :, 0] + 4)
            & (vis[:, :, 1] > vis[:, :, 2] + 4)
            & (vis[:, :, 3] > 120)
        )
        far, near = panel(key[:, :750]), panel(key[:, 750:])
        return dict(far=far, near=near, ratio=round(far / near, 3), chin=r["chin"])
    bottom = a[1840:2010]
    dark = (bottom[:, :, 0] < 123) & (bottom[:, :, 3] > 120)
    soles = [
        int(np.nonzero(k)[0].max() + 1710) for k in (dark[:, 185:450], dark[:, 503:713])
    ]
    # Check that skirt colour immediately above the bench adjoins wood, via the flattened raster.
    band = a[seat.BOARD + 130 - 5 : seat.BOARD + 130 + 7, 795:930, :3]
    skirt = (band[:4, :, 2] - band[:4, :, 0] > 10).any(axis=0)
    wood = (band[-4:, :, 0] - band[-4:, :, 2] > 20).any(axis=0)
    need((wood & skirt).sum() > 85, "No board contact")
    return dict(
        soles=soles,
        delta=abs(soles[0] - soles[1]),
        lean=r["lean"],
        board_columns=int((wood & skirt).sum()),
    )


def choose(data, registry):
    return [
        registry[h["id"]]
        for g in data["groups"]
        for h in g["hits"]
        if g["title"] != "反例诊断"
    ]


def exercise(out, tag, request, registry):
    cards = choose(request, registry)
    need(cards and not any(c.get("negative") for c in cards), "Invalid study evidence")
    results = {}
    images = []
    for label, refs in [("base", []), ("study", cards)]:
        r = action.solve(tag, refs)
        drawing = action.render(r)
        pic = raster(drawing)
        key = tag + "-" + label
        (out / (key + ".svg")).write_text(drawing, encoding="utf-8")
        pic.save(out / (key + ".png"), compress_level=6)
        a = np.array(pic)
        images.append(a)
        results[label] = dict(
            state=r, observations=observations(r, pic), file=key + ".png"
        )
    delta = (images[0] != images[1]).any(axis=2)
    need(delta.sum() > 200, "No paired change")
    changed = {}
    for label, drop in DROPS[tag].items():
        partial = action.solve(tag, [c for c in cards if c["id"] not in drop])
        var = [k for k, v in partial.items() if v != r[k]]
        need(bool(var), "Inactive mapping " + label)
        tmp = raster(action.render(partial))
        diff = int((np.array(tmp) != images[1]).any(axis=2).sum())
        need(diff > 50, "Invisible change " + label)
        changed[label] = dict(removed=drop, controls=var, changed_px=diff)
    # Only lesson content associated with this drawing may activate its constraint.
    mismatch = [c for c in registry.values() if c["id"] == "D19"]
    need(
        action.render(action.solve(tag, mismatch))
        == action.render(action.solve(tag, [])),
        "Unrelated intervention",
    )
    b, t = results["base"]["observations"], results["study"]["observations"]
    if tag == "turn":
        need(
            0.60 < t["ratio"] < 0.92 and t["near"] == b["near"] and t["far"] < b["far"],
            "Iris projection",
        )
    if tag == "seat":
        need(
            t["delta"] <= 2 and b["delta"] > t["delta"] and 5 < t["lean"] < 24,
            "Grounding",
        )
    if tag == "hair":
        need(t["contact_px"] > 0 and t["visible_thumb"] > 0, "Pinch")
    return dict(
        task=tag,
        request=request["input"],
        paired=results,
        delta=int(delta.sum()),
        ablations=changed,
        evidence=[c["id"] for c in cards],
        unrelated_unchanged=True,
    )


def build(parent):
    steps = trace(parent, 6)
    folder, meta = steps[6]
    need(digest(folder / "lookup.js") == meta["engine"], "Wrong selector")
    rows = catalog.get_cards(folder / "pilot.sqlite")
    requests = catalog.query(rows, catalog.TASKS, folder / "lookup.js")
    need(requests == read(folder / "queries.json")[:3], "Query drift")
    need(digest(RAW / "color.jpg") == SOURCE, "Identity source")
    out = new_run("02dr7")
    registry = {row["id"]: row for row in rows}
    cases = []
    for tag, request in zip(TAGS, requests, strict=True):
        x = exercise(out, tag, request, registry)
        cases.append(x)
        print(
            tag,
            [p["observations"] for p in x["paired"].values()],
            x["delta"],
            flush=True,
        )
    return finish(
        7,
        folder,
        dict(
            tasks=cases,
            identity=SOURCE,
            quality=steps[1][1]["quality"],
            counts=dict(
                pairs=len(cases),
                ablations=sum(len(x["ablations"]) for x in cases),
                negative_control=3,
            ),
            scope="Hand-authored rig. Selected concepts activate hand-coded constraints. No image transfer or learned interpretation. Style pending.",
        ),
        [__file__, action.__file__, portrait.__file__, costume.__file__, seat.__file__],
        out,
    )


if __name__ == "__main__":
    build(sys.argv[1])
