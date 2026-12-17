"""Attach independently remeasured, same-input codec controls to the offline gallery."""

import re
from pathlib import Path
from statistics import mean

from .common import RUNS, read, digest
from .c_tools import load_png
from .c_measure import need, evidence, validate_record
from .experiments_c import files_for
from .sight import rgb
from .c_codec import ARMS, graph_for, delta


def regroup(pairs):
    result = {}
    for family in sorted({row["family"] for row in pairs.values()}):
        group = [row for row in pairs.values() if row["family"] == family]
        obj = {"count": len(group)}
        for metric in ("codec_vs_input", "model_vs_input", "model_vs_codec"):
            obj[metric] = {
                k: round(mean(row[metric][k] for row in group), 6)
                for k in ("mae", "over16")
            }
        result[family] = obj
    return result


def add_pair(card, trial, baseline, condition, arm, rec, dest, decoded):
    key = card["key"]
    need(
        card["arm"] in {"lightM", "lightP", *ARMS}
        and files_for(card["arm"]) == [condition]
        and key == f"{card['arm']}_{card['seed']}"
        and trial["seed"] == card["seed"]
        and card["dn"] == trial["denoise"],
        "Different conditioning or sampler",
    )
    # Read the original by verified collection and id, never from an arbitrary URL.
    filename = f"c_{key}_00001_.png"
    need(
        key not in dest
        and card["raw"].endswith("/output/" + filename)
        and card["raw"].startswith("../")
        and card["raw"].count("/") == 3,
        "Wrong raw file",
    )
    folder = card["raw"].split("/")[1]
    need(
        re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-02c-paint-[a-f0-9]{10}", folder),
        "Wrong folder",
    )
    source = RUNS / folder / "output" / filename
    need(digest(source) == trial["raw_hash"], "Changed model output")
    image = rgb(load_png(source, "RGB"))
    direct = delta(image, decoded[0])
    added = delta(image, decoded[1])
    need(
        direct == trial["model_vs_input"] and added == trial["model_vs_vae"],
        "Measured deltas differ",
    )
    dest[key] = dict(
        arm=arm,
        family=card["arm"][:-1],
        source=condition,
        reconstruction=rec,
        codec_vs_input=baseline,
        model_vs_input=direct,
        model_vs_codec=added,
    )


def remeasure(data, calibration):
    info = read(evidence(calibration, "02c-calibration") / "results.json")
    need(
        all(info[name] == data[name] for name in ("paper", "cup"))
        and info["analysis_sha"] == digest(Path(__file__).with_name("c_codec.py")),
        "Recompute calibration for this analysis",
    )
    folder = evidence(info["codec"], "02c-codec")
    report = read(folder / "summary.json")
    cards = {c["key"]: c for c in data["cards"] if c["mode"] in {"flat", "line"}}
    pairs = {}
    seen = set()
    for job in report["results"]:
        arm = job["tag"]
        need(arm in ARMS and arm not in seen, "Duplicated or unknown codec input")
        seen.add(arm)
        graph = graph_for(arm)
        validate_record(folder, arm, graph, job)
        row = info["rows"][arm]
        name = graph["15"]["inputs"]["image"]
        rec = f"vaeOnly_{arm}_00001_.png"
        need(
            name == row["guide"] and rec == job["filename"] == row["reconstruction"],
            "Reference filename mismatch",
        )
        supplied = folder / "input" / name
        output = folder / "output" / rec
        need(
            digest(supplied) == job["source"] and digest(output) == job["sha256"],
            "Codec source mismatch",
        )
        x, y = rgb(load_png(supplied, "RGB")), rgb(load_png(output, "RGB"))
        base = delta(x, y)
        need(base == row["roundtrip"], "Codec round trip mismatch")
        for key, trial in row["peers"].items():
            need(key in cards, "Unrecognised original")
            card = cards[key]
            prefix = "../" + report[card["suite"]] + "/" + card["pose"] + "_"
            need(card["guide"] == prefix, "Unexpected input camera")
            add_pair(card, trial, base, name, arm, rec, pairs, (x, y))
    need(seen == set(info["rows"]) and set(cards) == set(pairs), "Unpaired controls")
    groups = regroup(pairs)
    need(groups == info["groups"], "Group average mismatch")
    return dict(
        name=calibration,
        run=folder.name,
        seconds=report["total_s"],
        controls=len(seen),
        groups=groups,
        pairs=pairs,
    )
