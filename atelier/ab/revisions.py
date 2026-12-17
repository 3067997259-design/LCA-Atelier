"""Do saved directions bring the old face back after an asset revision?

Post-trial evaluation on three sealed editions. Only the named frames that
already existed in each edition are recomposed. No drawing or interpolation.
A stale layer recipe is diagnosed symbolically and never displayed as a result.
"""

import argparse
from collections import Counter
from dataclasses import dataclass, replace
import shutil
import time

import numpy as np

from ..canvas import read_ora, render
from ..common import verify
from .plates import pixel_sha
from .session import WORK, utc, read, save, seal, digest, scoped, check

PLAN = WORK / "revision-test/contract"
DATA = WORK / "exploration"
PUBLISHED = WORK / "exports/kit-01"
TOKEN = "9ce024f4c3071ed36a535b5c241315f1af4448a5217047dae7170a09d9d490d9"


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Edition:
    actor: str
    label: str
    version: str
    archive: str
    parent: str
    recipes: dict
    rendered: dict


@dataclass(frozen=True)
class Saved:
    actor: str
    label: str
    archive: str
    parent: str
    cue: str
    enabled: tuple


def record(book, cue):
    require(cue in book.recipes, "This action was not published in the source edition")
    return Saved(book.actor, book.label, book.archive, book.parent, cue, book.recipes[cue])


def rebind(ticket, source, target, chain):
    """The caller supplies a checked, actor-specific chain, never a label lookup."""
    require(
        source == chain.get(source.version) and target == chain.get(target.version),
        "Not registered in the same revision chain",
    )
    require(
        ticket.actor == source.actor == target.actor and bool(ticket.actor), "Different candidate or view"
    )
    require(ticket.label == source.label == target.label, "Stale display number")
    require(ticket.archive == source.archive and ticket.parent == source.parent, "Stale parent or archive")
    require(ticket.cue in source.recipes, "Missing source cue")
    require(
        len(set(ticket.enabled)) == len(ticket.enabled) and ticket.enabled == source.recipes[ticket.cue],
        "Stored instruction no longer matches its source",
    )
    require(ticket.cue in target.recipes, "No equivalent preset in this version")
    return record(target, ticket.cue)


def chain_for(k, label):
    old = read(DATA / "second-take" / k / "cast.json")
    changed = read(DATA / "cast-01" / k / "cast.json")
    tinted = read(DATA / "colours-01" / k / "project.json")
    spec = read(PUBLISHED / "sheet.json")["plates"][label]
    require(old["id"] == changed["key"] == tinted["key"] == k, "Different candidates")
    require(old["parent"] == changed["source"] and changed["parent"] == tinted["parent"], "Wrong lineage")
    require(changed["archive"] == tinted["original"], "Not the published shape revision")
    require(old["parent"] != changed["parent"], "Missing revision")
    result = {}
    for name, case, key in (("second-take", old, "enabled"), ("cast-01", changed, "layers")):
        steps = case["steps"]
        result[name] = Edition(
            k,
            label,
            name,
            case["archive"],
            case["parent"],
            {s: tuple(row[key]) for s, row in steps.items()},
            {s: row["rendered"] for s, row in steps.items()},
        )
    options = {}
    for cue, (eyes, mouth) in spec["cues"].items():
        under = spec["eyes"][eyes] + spec["mouths"][mouth]
        require(tuple(under) == result["cast-01"].recipes[cue], "Different expression recipe")
        options[cue] = tuple(under + spec["pigments"]["iris"][eyes])
    result["colours-01"] = Edition(
        k,
        label,
        "colours-01",
        spec["sha256"],
        tinted["parent"],
        options,
        {cue: row["iris"] for cue, row in tinted["named"].items()},
    )
    return result


class Reader:
    def __init__(self, book):
        self.book = book
        path = (
            DATA
            / book.version
            / book.actor
            / ("colours.ora" if book.version == "colours-01" else "acting.ora")
        )
        require(digest(path) == book.archive, "Archive mismatch")
        size, stack = read_ora(path)
        self.size = size
        self.stack = stack
        self.layers = {layer.name: layer for layer in stack}
        require(len(stack) == len(self.layers) and stack[-1].name == "parent", "Invalid layer stack")
        require(
            size == (1024, 1024) and pixel_sha(stack[-1].image) == book.parent, "Different parent pixels"
        )

    def resolve(self, ticket):
        require(record(self.book, ticket.cue) == ticket, "Mismatched revision or layers")
        selected = set(ticket.enabled)
        require(
            selected <= set(self.layers) and len(selected) == len(ticket.enabled),
            "Missing or duplicated layer",
        )
        selected.add("parent")
        stack = [replace(layer, visible=layer.name in selected) for layer in self.stack]
        image = render(self.size, stack)
        require(pixel_sha(image) == self.book.rendered[ticket.cue], "Not the archived image")
        return image


def witness(reader, missing, retained, target):
    """Lower bound, without rendering a wrong face.

    At positions untouched by all retained overlays, the parent must be seen.
    Count only positions where the saved target differs from that known parent.
    """
    if not missing:
        return 0
    base = reader.layers["parent"].image
    uncovered = np.ones((base.height, base.width), dtype=bool)
    for name in retained:
        patch = reader.layers[name]
        x, y = patch.x, patch.y
        uncovered[y : y + patch.image.height, x : x + patch.image.width] &= (
            np.asarray(patch.image)[:, :, 3] == 0
        )
    pixel_change = np.any(np.asarray(base) != np.asarray(target), axis=2)
    return int(np.count_nonzero(uncovered & pixel_change))


def names_only(ticket, reader, correct):
    needed = set(reader.book.recipes[ticket.cue])
    original = set(ticket.enabled)
    absent = sorted(original - set(reader.layers))
    omitted = sorted(needed - original)
    extra = sorted(original - needed)
    same = not (absent or omitted or extra)
    # A missing name would stop the load. The other branch would silently
    # display a recipe quite different from the new exposure.
    return dict(
        category="unknown" if absent else ("exact" if same else "incomplete"),
        unavailable=absent,
        omitted=omitted,
        extra=extra,
        witness_px=None if absent else witness(reader, omitted, original, correct),
    )


def faults(old, new, colour, chain, other, contract):
    t = record(old, "down")
    wrong = chain_for(other, contract["label"][other])
    cases = [
        ("other face", t, old, wrong[new.version]),
        ("duplicate", replace(t, enabled=t.enabled * 2), old, new),
        ("parent", replace(t, parent=new.parent), old, new),
        ("archive", replace(t, archive=colour.archive), old, new),
        ("missing", replace(t, cue="not-drawn"), old, new),
        ("label only", replace(t, actor=""), old, new),
        ("other view", replace(t, actor="S"), old, new),
        ("number", replace(t, label=contract["label"][other]), old, new),
        ("wrong colour", replace(record(colour, "down"), enabled=colour.recipes["first"]), colour, new),
    ]
    for key in contract["later"]:
        cases.append(("new-to-old " + key, record(new, key), new, old))
    rejections = {}
    for fault, request, src, dst in cases:
        try:
            rebind(request, src, dst, chain)
        except ValueError as e:
            rejections[fault] = str(e)
        else:
            raise RuntimeError("Accepted " + fault)
    return rejections


def run_candidate(k, other, plan):
    code = plan["label"][k]
    chain = chain_for(k, code)
    a, b, c = [chain[name] for name in plan["from_to"]]
    check(set(a.recipes) == set(plan["scenes"]), "Unexpected source inventory")
    check(
        set(b.recipes) == set(c.recipes) == set(plan["scenes"] + plan["later"]),
        "Unexpected transfer inventory",
    )
    logs = [record(a, cue) for cue in plan["scenes"]]
    ab = [rebind(t, a, b, chain) for t in logs]
    bc = [rebind(t, b, c, chain) for t in ab]
    back = [rebind(t, c, a, chain) for t in bc]
    check(logs == back, "Failed to return")
    results = {}
    for state, tickets, book in [
        ("start", logs, a),
        ("shape", ab, b),
        ("colour", bc, c),
        ("back", back, a),
    ]:
        player = Reader(book)
        for t, old in zip(tickets, logs, strict=True):
            output = player.resolve(t)
            row = results.setdefault(t.cue, {})
            row[state] = dict(used=list(t.enabled), rgba=pixel_sha(output))
            if state == "shape":
                row["cached_ok"] = row["start"]["rgba"] == row["shape"]["rgba"]
                row["names"] = names_only(old, player, output)
            if state == "colour":
                row["colour_changed"] = row["shape"]["rgba"] != row["colour"]["rgba"]
            if state == "back":
                check(row["back"] == row["start"], "Round trip changed")
        del player
    return dict(
        key=k,
        label=code,
        versions=[dict(name=v.version, artifact=v.archive, parent=v.parent) for v in (a, b, c)],
        cues=results,
        blocked=faults(a, b, c, chain, other, plan),
    )


def run(tag):
    out = scoped(WORK / "revision-test", tag)
    out.mkdir(exist_ok=False)
    start = time.perf_counter()
    verify(PLAN)
    check(digest(PLAN / "protocol.json") == TOKEN, "Protocol mismatch")
    plan = read(PLAN / "protocol.json")
    for name, stored in plan["fixed"].items():
        folder = scoped(WORK, name)
        check(digest(folder / "SHA256.json") == stored, "Source register drift")
        verify(folder)
    rows = {}
    keys = sorted(plan["label"])
    for i, k in enumerate(keys):
        r = run_candidate(k, keys[(i + 1) % len(keys)], plan)
        rows[r["label"]] = r
        print(r["label"], len(r["cues"]), len(r["blocked"]), flush=True)
    turns = [v for r in rows.values() for v in r["cues"].values()]
    counts = dict(
        candidates=len(rows),
        common=len(turns),
        cached=sum(t["cached_ok"] for t in turns),
        names=dict(Counter(t["names"]["category"] for t in turns)),
        witnesses=sum(bool(t["names"]["witness_px"]) for t in turns),
        min_changed=min((t["names"]["witness_px"] for t in turns if t["names"]["witness_px"]), default=0),
        sublayers=sum(bool(t["colour_changed"]) for t in turns),
        triplets=len(turns),
        checks=4 * len(turns),
        rollbacks=len(turns),
        rejections=sum(len(v["blocked"]) for v in rows.values()),
        backwards=sum(
            sum(reason.startswith("new-to-old") for reason in v["blocked"]) for v in rows.values()
        ),
    )
    save(out / "details.json", rows)
    save(
        out / "summary.json",
        dict(
            at=utc(),
            contract=TOKEN,
            counts=counts,
            elapsed_s=time.perf_counter() - start,
            scope="Known shared presets, eligible chains only. No new artistic judgement or asset.",
        ),
    )
    shutil.copyfile(__file__, out / "verification.py")
    seal(out)
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    run(p.parse_args().tag)
