"""Offline remeasurement of a previously authorized LCA experiment. Never submits requests."""

from pathlib import Path

import numpy as np
from PIL import Image

from .baseline import difference
from .canvas import protected_edit
from .common import digest, new_run, read, save, scoped, seal

PROBE = "art/retouch/2026-11-09-image26-probe"


def archive(args):
    root = scoped(args.lca, PROBE)
    source = root / "inputs/near-desk-writing.png"
    with Image.open(source) as im:
        base = im.convert("RGB")
    with Image.open(root / "inputs/mask-mug.png") as mask:
        allowed = np.asarray(mask.getchannel("A")) < 255
    if not allowed.any() or allowed.all() or allowed.shape != base.size[::-1]:
        raise ValueError("Unexpected target mask")
    cases = []
    for rec in sorted((root / "outputs").glob("*-record.json")):
        raw = read(rec)
        case = dict(
            case=rec.name.removesuffix("-record.json"),
            status=raw["status"],
            model=raw["model"],
            record=digest(rec),
            historical_usd=raw.get("costUsd"),
            seconds=raw.get("seconds"),
            input_hashes=[],
            params={k: raw["params"].get(k) for k in ("quality", "size", "complexity")},
        )
        for item in raw["inputs"]:
            sha = digest(scoped(root / "inputs", Path(item["file"]).name))
            if sha != item["sha256"].lower():
                raise ValueError("Historical input bytes changed")
            case["input_hashes"].append(sha)
        if raw.get("file"):
            file = scoped(root / "outputs", Path(raw["file"]).name)
            case["output"] = digest(file)
            if case["output"] != raw["sha256"].lower():
                raise ValueError("Historical candidate bytes changed")
            if case["case"] in ("d1-mask-vase", "d2-markup-vase"):
                if case["input_hashes"][0] != digest(source):
                    raise ValueError("Different reference")
                with Image.open(file) as image:
                    candidate = image.convert("RGB")
                case["outside_d1_mask"] = difference(base, candidate, allowed)
                case["inside_d1_mask"] = difference(base, candidate, ~allowed)
                # A fixed binary evaluation mask is for containment testing only.
                # It is deliberately not promoted to a final production selection.
                mask = Image.fromarray(allowed.astype(np.uint8) * 255)
                _, _, metrics = protected_edit(base, candidate, mask)
                case["protected_replay"] = metrics
        cases.append(case)
    data = {x["case"]: x for x in cases}
    a, b = (data[key] for key in ("s2-bookstore-refs", "s4-bookstore-refs-flare"))
    if not a["input_hashes"] or a["input_hashes"] != b["input_hashes"]:
        raise ValueError("Unpaired reference lists")
    folder = new_run("archive")
    report = dict(
        protocol="historical replay only; D1 and D2 differ in guide and settings",
        new_model_calls=0,
        paired_inputs=[a["case"], b["case"]],
        records=len(cases),
        candidates=sum("output" in r for r in cases),
        cases=cases,
    )
    save(folder / "archive.json", report)
    seal(folder)
    print(
        folder,
        len(cases),
        report["candidates"],
        [(r["case"], r["outside_d1_mask"]) for r in cases if "outside_d1_mask" in r],
    )
    return folder
