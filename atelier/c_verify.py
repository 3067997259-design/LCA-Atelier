"""Offline, independent replay of the 02C evidence bundle. No UI or network calls."""

import argparse
from collections import Counter
from pathlib import Path
from time import perf_counter
import numpy as np

from .common import RUNS, ROOT, save, seal, new_run, digest, read, verify
from .canvas import read_ora, render
from .c_measure import need, evidence, picture
from .c_report import data_source, cost_summary
from .c_tools import load_png
from .sight import rgb
from .tracer import TEA


def compare(a, b, mask):
    a, b = rgb(a), rgb(b)
    allow = np.asarray(mask) > 0
    change = np.any(a != b, axis=2)
    return dict(
        changed=int(change.sum()),
        outside=int(change[~allow].sum()),
        allowed=int(allow.sum()),
    )


def replay(path, original, final, mask, project, review=False):
    a = load_png(original, "RGB")
    b = load_png(path / final, "RGB")
    area = load_png(path / mask, "L")
    counts = compare(a, b, area)
    need(counts["outside"] == 0, "Changed outside mask")
    if review:
        need(counts["changed"] == 0, "Review altered the image")
    wh, layers = read_ora(path / project)
    merged = render(wh, layers).convert("RGB")
    need(merged.tobytes() == b.tobytes(), "Layer replay differs")
    return dict(layers=len(layers), **counts)


def checked_sources(folder, preserved=None):
    data = read(folder / "analysis.json")
    for k, v in data.items():
        need(k == Path(k).name and k.endswith(".py"), "Unexpected source")
        if preserved is not None:
            need(digest(preserved / k) == v, "Wrong archived source")
        else:
            need(digest(ROOT / "atelier" / k) == v, "Incorrect source")
    return data


def main():
    start = perf_counter()
    ap = argparse.ArgumentParser()
    for key in ("review", "calibration", "paper-source"):
        ap.add_argument("--" + key, required=True)
    ap.add_argument("--challenges", nargs="+", required=True)
    args = ap.parse_args()
    report = evidence(args.review, "02c-review")
    data = read(report / "results.json")
    cal = evidence(args.calibration, "02c-calibration")
    calibrated = read(cal / "results.json")
    need(all(calibrated[k] == data[k] for k in ("cup", "paper")), "Stale calibration")
    from .c_pairs import remeasure

    pairs = remeasure(data, cal.name)
    if "calibration" in data:
        need(pairs == data["calibration"], "Stale calibrated comparison")
    archive = evidence(args.paper_source, "02c-analysis-source")
    memo = {}
    for name, tag in [
        (data["studio"], "studio"),
        (data["parity"], "parity"),
        (data["tea"], "tea"),
        (data["stress"], "stress"),
        (data["placement"], "placement"),
        (data["opaque"], "opaque"),
        (calibrated["codec"], "codec"),
    ]:
        evidence(name, "02c-" + tag)
        memo[tag] = name
    papers = data_source(data["paper"], "paper")
    cups = data_source(data["cup"], "cup")
    memo.update(
        paper=data["paper"],
        cup=data["cup"],
        calibration=cal.name,
        review=report.name,
        archive=archive.name,
        paper_guides=papers["guide"],
        cup_guides=cups["guide"],
        cache=papers["cache"],
    )
    checked_sources(RUNS / data["paper"], archive)
    checked_sources(RUNS / data["cup"])
    redetected = 0
    if data.get("holes"):
        from .c_punch import record, compare as summarize_holes

        h = evidence(data["holes"], "02c-holes")
        memo["holes"] = h.name
        assess = read(h / "measurements.json")
        need(
            assess["paper"] == data["paper"]
            and assess["guide"] == papers["guide"]
            and assess["source"] == digest(ROOT / "atelier" / "c_punch.py"),
            "Unrelated hole study",
        )
        controls = evidence(assess["guide"], "02c-guides")
        for view in ("P", "M"):
            mask = np.asarray(load_png(controls / f"{view}_hole.png", "L")) == 255
            a = rgb(load_png(controls / f"{view}_regions.png", "RGB"))
            need(
                int(mask.sum()) == assess["full_hole_pixels"][view] > 0
                and np.all(a[mask] == [216, 151, 73]),
                "The aperture is absent from the control",
            )
        observed = [
            record(r, RUNS / data["paper"], controls, r["arm"][:-1])
            for r in papers["rows"].values()
            if r["arm"][:-1] in ("region", "flat", "light", "line")
        ]
        need(
            assess["rows"] == observed
            and assess["first"] == summarize_holes(observed, "original")
            and assess["after"] == summarize_holes(observed, "result"),
            "Changed secondary circle evidence",
        )
        redetected = len(observed)
    costs = cost_summary(papers, cups)
    need(data["stats"] == costs, "Cost mismatch")
    original = {**papers["rows"], **cups["rows"]}
    need(
        len(original) == len(data["cards"])
        and set(original) == {c["key"] for c in data["cards"]},
        "Lost or duplicate frame",
    )
    calls = 0
    for i, worker in enumerate(costs["workers"]):
        name = worker["run"]
        memo["paint" + str(i + 1)] = name
        p = RUNS / name
        calls += len(list(p.glob("*.accepted.json")))
        for x in worker["partial"]:
            need(
                not (p / "output" / ("c_" + x["key"] + "_00001_.png")).exists(),
                "Unresolved image",
            )
    need(
        calls == costs["new_pictures"] + len(costs["stopped"]) and calls <= 45,
        "Attempt budget",
    )
    print("Raw images / attempts", len(original), calls, flush=True)
    viewing = RUNS / data["opaque"]
    secondary = read(viewing / "results.json")
    need(
        secondary["cup"] == data["cup"]
        and secondary["version"] == digest(ROOT / "atelier" / "c_opaque.py"),
        "Wrong secondary evidence",
    )
    ref = RUNS / cups["guide"]
    liquid = {}
    for side in ("H", "L"):
        with np.load(ref / (side + "_geometry.npz"), allow_pickle=False) as arr:
            liquid[side] = arr["id"] == TEA
    logs = {}
    for key, row in original.items():
        suite = "paper" if row["pose"] in "UVPMER" else "cup"
        path = RUNS / data[suite] / "cards" / key
        raw = picture(row)
        need(
            rgb(load_png(raw, "RGB")).tobytes()
            == rgb(load_png(path / "original.png", "RGB")).tobytes(),
            "Unequal originals",
        )
        g = row["grade"]
        counts = replay(
            path,
            raw,
            "result.png",
            "area.png",
            "project.ora",
            g["decision"] != "corrected",
        )
        need(counts["changed"] == g["changed"], "Wrong edit count")
        logs["main/" + key] = counts
        if row["arm"] == "shared":
            other = path.parent / (key + "_other")
            record = read(other / "check.json")
            need(
                record["before"] == g["before"], "Detector changed with requested pose"
            )
            logs["reversed/" + key] = replay(
                other,
                raw,
                "result.png",
                "area.png",
                "project.ora",
                record["decision"] != "corrected",
            )
        if suite == "cup" and row["arm"] != "plate":
            p = viewing / key
            rec = secondary["rows"][key]
            need(
                not np.any(
                    np.asarray(load_png(p / "area.png", "L"))[~liquid[row["pose"]]]
                ),
                "Edited mug or spoon",
            )
            log = replay(
                p,
                raw,
                "result.png",
                "area.png",
                "project.ora",
                rec["decision"] != "candidate",
            )
            need(log["changed"] == rec["changed"], "Surface edit count")
            logs["surface/" + key] = log
    print("Replays", len(logs), flush=True)
    place = RUNS / data["placement"]
    need(
        read(place / "results.json")["paper"] == data["paper"],
        "Move based on different inputs",
    )
    for v in data["moves"]:
        key = v["key"]
        p = place / key
        raw = picture(original[key])
        merged = replay(p, raw, "result.png", "union.png", "combined.ora")
        need(merged["changed"] == v["local_changed"], "Displacement mismatch")
        logs["move/" + key] = merged
        logs["reproject/" + key] = replay(
            p, p / "source.png", "result.png", "area.png", "project.ora"
        )
    for entry in cups["extra"]["hybrid"]:
        side = entry["pose"]
        p = RUNS / data["cup"] / ("hybrid" + side)
        plate = picture(original[entry["plate"]])
        logs["composite/" + side] = replay(
            p, plate, "candidate.png", "area.png", "project.ora"
        )
        image = rgb(load_png(p / "candidate.png", "RGB"))
        flat = rgb(load_png(ref / (side + "_flat.png"), "RGB"))
        need(
            not np.any(image[liquid[side]] != flat[liquid[side]]),
            "Structure donor leaked into liquid",
        )
    challenges = []
    seeds = set()
    for i, name in enumerate(args.challenges):
        p = evidence(name, "02c-challenge")
        memo["challenge" + str(i + 1)] = name
        j = read(p / "summary.json")
        cases = read(p / "sheets.json")
        need(j["paper_seed"] not in seeds, "Challenge duplicate")
        seeds.add(j["paper_seed"])
        need(j["paper_passed"] == sum(c["passed"] for c in cases), "Case count")
        need(
            all(
                not c["outside"] and (not c["changed"] or c["decision"] == "corrected")
                for c in cases
            ),
            "Unintended edit",
        )
        challenges.extend(cases)
    native_suites = {"tea", "paper", "cup", "placement", "opaque"}
    if data.get("route"):
        from .c_route import master, position, track
        from .paper_fix import polygon, dilate

        series = evidence(data["route"], "02c-route")
        memo["route"] = series.name
        moving = read(series / "results.json")
        need(
            moving["paper"] == data["paper"]
            and moving["source"] == digest(ROOT / "atelier" / "c_route.py")
            and set(moving["rows"])
            == {key for key, row in original.items() if row["pose"] in ("U", "V")},
            "Bad master set",
        )
        if moving["native"]:
            native_suites.add("route")
        for key, m in moving["rows"].items():
            base = RUNS / data["paper"] / "cards" / key / "result.png"
            need(m["source_hash"] == digest(base), "Unverified route master")
            station = original[key]["pose"]
            parent = master(load_png(base, "RGB"), station)
            book = dilate(polygon(parent["ref"]["book"]), 9) > 0
            plan = track(station)
            need(set(m["edits"]) == {tag for tag, _ in plan}, "Missing edits")
            for tag, coords in plan:
                item = m["edits"][tag]
                root = series / key / tag
                log = replay(
                    root,
                    base,
                    "result.png",
                    "area.png",
                    "project.ora",
                    item["decision"] != "candidate",
                )
                need(
                    root.joinpath("check.json").is_file()
                    and read(root / "check.json") == item
                    and item["result_hash"] == digest(root / "result.png")
                    and item["target"] == list(coords)
                    and all(
                        log[k] == item[k]
                        for k in ("layers", "changed", "allowed", "outside")
                    ),
                    "Mismatch within route",
                )
                a = np.asarray(load_png(root / "area.png", "L"))
                need(not np.any(a[book]), "Editing inside the book")
                if tag == "return":
                    need(
                        item["decision"] == "original" and not log["allowed"],
                        "Master drift",
                    )
                if tag == m["replay_target"]:
                    confirmed = position(parent, *coords)
                    observed = load_png(root / "result.png", "RGB")
                    need(
                        confirmed[0].tobytes() == observed.tobytes(),
                        "Repeated transform drift",
                    )
                logs["route/" + key + "/" + tag] = log
    probes = []
    for k in sorted(native_suites):
        path = RUNS / data[k]
        for f in path.glob("*-native.json"):
            payload = read(f)
            dst = path / (f.name.removesuffix("-native.json") + ".kra")
            need(
                payload["file"] == digest(dst)
                and len(payload["changed"]) == payload["layers"] > 0
                and not any(payload["changed"])
                and payload["composite"] == 0,
                "Native drift",
            )
            probes.append(
                dict(
                    suite=k,
                    project=dst.name,
                    layers=payload["layers"],
                    merge=0,
                    content=0,
                )
            )
    need(
        {v["suite"] for v in probes} == native_suites,
        "Missing native verification suite",
    )
    need(sum(r["outside"] for r in logs.values()) == 0, "Scope mismatch")
    facts = {}
    for key, v in memo.items():
        p = RUNS / v
        facts[key] = dict(
            name=v, files=len(read(p / "SHA256.json")), digest=digest(p / "SHA256.json")
        )
    tally = dict(
        experiment_calls=calls,
        success=costs["new_pictures"],
        legacy=costs["old_pictures"],
        aborted=len(costs["stopped"]),
        projects=len(logs),
        measured_controls=pairs["controls"],
        remeasured_pairs=len(pairs["pairs"]),
        checked_circles=redetected,
        protected_changed=sum(r["outside"] for r in logs.values()),
        challenges=dict(
            count=len(challenges),
            matches=sum(x["passed"] for x in challenges),
            counts=dict(Counter(r["decision"] for r in challenges)),
        ),
        summaries=len(facts),
        referenced_files=sum(r["files"] for r in facts.values()),
        native=probes,
        elapsed_s=round(perf_counter() - start, 3),
        replay_source=digest(__file__),
    )
    out = new_run("02c-replay")
    save(out / "summary.json", tally)
    save(out / "parents.json", facts)
    save(out / "images.json", logs)
    seal(out)
    print("VERIFIED", out.name, verify(out), flush=True)


if __name__ == "__main__":
    main()
