"""Produce evidence-backed scorecards and a completely local blinded notebook."""

import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
from statistics import mean, median
import re

from PIL import Image
from .common import ROOT, RUNS, read, save, verify, scoped, seal, new_run, digest
from .judging import LABEL, IDS, CORE, CRITERIA, ORDER, targets, summarize
from .prompting import plan, image_graph, check_preview, text_graph
from .baseline import difference
from .evidence import (
    check_original,
    weight_keys,
    conditioning_audit,
    study_graphs,
    template_audit,
)


def confirmed(run, work):
    folder = scoped(RUNS, run)
    if folder.parent != RUNS or not re.fullmatch(
        r"[0-9]{8}T[0-9]{6}Z-" + re.escape(work) + r"-[0-9a-f]{10}", folder.name
    ):
        raise ValueError("Use an Atelier run ID")
    verify(folder)
    return folder


def peak(samples, index):
    return max(float(s[index]) for s in samples)


def samples(folder):
    with (folder / "samples.csv").open(encoding="utf8") as stream:
        return list(csv.DictReader(stream))


def condensed(stream, limit=700):
    if not stream:
        return []
    stride = max(1, math.ceil(len(stream) / limit))
    pts = []
    for start in range(0, len(stream), stride):
        block = stream[start : start + stride]
        pts.append(
            [
                float(block[0]["elapsed_s"]),
                round(peak(block, "nvml_used_mib") - 148, 1),
                peak(block, "rss_mib"),
                peak(block, "private_mib"),
                min(float(t["available_mib"]) for t in block),
            ]
        )
    return pts


def verify_run(folder):
    data = read(folder / "summary.json")
    if read(folder / "plan.json") != plan():
        raise ValueError("Plan drift")
    if read(folder / "weights.json")["lock"] != read(ROOT / "tools/moss-lock.json"):
        raise ValueError("Different model")
    for r in data["results"]:
        tag = r["tag"]
        if r != read(folder / f"{tag}.result.json"):
            raise ValueError("Unmatched result")
        if r["job"] != read(folder / f"{tag}.accepted.json")["prompt_id"]:
            raise ValueError("Wrong job")
        if (
            digest(folder / f"{tag}.api.json")
            != read(folder / f"{tag}.intent.json")["sha256"]
        ):
            raise ValueError("Changed graph")
        if digest(scoped(folder / "output", r["filename"])) != r["sha256"]:
            raise ValueError("Output changed")
    return data


def extract_timing(folder, r, trace):
    tag = r["tag"]
    events = read(folder / f"{tag}.events.json")
    steps = [e for e in events if e["event"] == "progress" and e["node"] == "8"]
    if [e["value"] for e in steps] != list(range(1, 26)):
        raise ValueError("Missing sampling events")
    nodes = {e["node"]: e["s"] for e in events if e["event"] == "executing"}
    if (
        nodes.get("8") != r["pre_s"]
        or round(nodes["9"] - nodes["8"], 3) != r["sample_s"]
        or round(nodes["5"] - nodes["9"], 3) != r["vae_s"]
    ):
        raise ValueError("Inconsistent node timing")
    ts = [nodes["8"], *(e["s"] for e in steps)]
    step_time = [round(b - a, 3) for a, b in zip(ts, ts[1:])]
    if min(step_time) < 0 or ts[-1] > nodes["9"] + 0.01:
        raise ValueError("Out of order sampling steps")
    segment = [p for p in trace if p["job"] == tag]
    if not segment:
        raise ValueError("No memory samples")
    t0 = float(segment[0]["elapsed_s"])
    gpu = [
        int(p["gpu_pct"])
        for p in segment
        if r["pre_s"] <= float(p["elapsed_s"]) - t0 < r["pre_s"] + r["sample_s"]
    ]
    return dict(
        r,
        run=folder.name,
        median_gpu=median(gpu) if gpu else None,
        steps_s=step_time,
        native_cache=next(
            (e["cached"] for e in events if e["event"] == "execution_cached"), None
        ),
        per_step=round(r["sample_s"] / 25, 3),
        start=t0,
    )


def inventory(paint, cache):
    enc = confirmed(cache, "02-encode")
    summary = verify_run(enc)
    conditions = conditioning_audit(enc)
    codes = {}
    for code in ["N", *plan()["arms"]]:
        f = enc / f"{code}.result.json"
        if not f.exists():
            continue
        r = read(f)
        if r["tag"] != code or read(enc / f"{code}.api.json") != text_graph(code):
            raise ValueError("Prompt mismatch")
        if code in ("E", "R"):
            check_preview(code, {"12": read(enc / f"{code}.native.json")})
        if (
            r["filename"] != f"cond_{code}_00001_.safetensors"
            or digest(enc / "output" / r["filename"]) != r["sha256"]
        ):
            raise ValueError("Stale text")
        if "source_run" in r:
            src = confirmed(r["source_run"], "02-encode")
            source = verify_run(src)
            if not any(
                i["job"] == r["job"] and i["sha256"] == r["sha256"]
                for i in source["results"]
            ):
                raise ValueError("Previous completion missing")
        elif r not in summary["results"]:
            raise ValueError("No matching text job")
        codes[code] = dict(r, tokens=r["shape"]["conditioning"][1])
    filenames = {k: r["filename"] for k, r in codes.items()}
    pics = {}
    jobs = []
    for name in paint:
        folder = confirmed(name, "02-paint")
        detail = verify_run(folder)
        if detail["cache"] != enc.name:
            raise ValueError("Mixed caches")
        trace = samples(folder)
        for r in detail["results"]:
            tag = r["tag"]
            if tag not in IDS or tag in pics or tag not in detail["jobs"]:
                raise ValueError("Duplicate, unexpected or cherry-picked sample")
            arm, seed = tag.split("_")
            if read(folder / f"{tag}.api.json") != image_graph(
                arm, int(seed), filenames
            ):
                raise ValueError("Sampler or conditioning changed")
            if r["filename"] != f"paper_{tag}_00001_.png":
                raise ValueError("Wrong image")
            with Image.open(folder / "output" / r["filename"]) as im:
                if im.format != "PNG" or im.size != (1024, 1024):
                    raise ValueError("Unexpected file")
                im.verify()
            pics[tag] = extract_timing(folder, r, trace)
        jobs.append(
            dict(
                run=folder.name,
                status=detail["status"],
                gpu=detail["gpu"],
                torch=detail["torch"],
                comfy=detail["comfy"],
                startup_s=detail["startup_s"],
                settings=detail["settings"],
                requested_headroom=detail.get("requested_headroom"),
                loader=detail.get("loader_probe"),
                total_s=detail["total_s"],
                samples=condensed(trace),
                end=detail["end"],
            )
        )
    if not pics:
        raise ValueError("No evidence")
    return dict(
        jobs=jobs,
        pictures=pics,
        encodings=codes,
        condition_audit=conditions,
        cache=enc.name,
        encoding_s=summary["total_s"],
        encoder=dict(
            total_s=summary["total_s"],
            startup_s=summary["startup_s"],
            samples=condensed(samples(enc)),
            settings=summary["settings"],
        ),
    )


def render_page(folder, template, entry, content):
    template = Path(__file__).with_name(template).read_text(encoding="utf8")
    packed = json.dumps(
        content, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    with (folder / entry).open("x", encoding="utf8") as h:
        h.write(template.replace("/*PAYLOAD*/", packed))


def paper_path(r):
    return scoped(RUNS / r["run"] / "output", r["filename"])


def build_cards(folder, meas):
    base = folder / "cards"
    base.mkdir()
    items = []
    for tag in ORDER:
        if tag not in meas["pictures"]:
            continue
        r = meas["pictures"][tag]
        code = IDS[tag]
        target = base / (code + ".png")
        shutil.copyfile(paper_path(r), target)
        if digest(target) != r["sha256"]:
            raise ValueError("Image failed blind copy verification")
        items.append(dict(code=code, sha256=r["sha256"]))
    render_page(
        folder,
        "blind.html",
        "blind.html",
        dict(items=items, fields=CRITERIA, core=CORE),
    )
    return items


def validate_notes(items, notes, allow_partial=False):
    known = {entry["code"]: entry["sha256"] for entry in items}
    if set(notes) - set(known) or (not allow_partial and set(known) != set(notes)):
        raise ValueError("Wrong review set")
    checked = {}
    for code, note in notes.items():
        if note.get("sha256") != known[code]:
            raise ValueError("Note assigned to wrong file")
        checked[code] = {k: v for k, v in note.items() if k != "sha256"}
    return summarize(checked)


def compare_original(info, archive):
    folder = confirmed(archive, "moss-6gb")
    out = {}
    if weight_keys(read(folder / "weights.json")) != weight_keys(
        read(ROOT / "tools/moss-lock.json")
    ):
        raise ValueError("Different archive weights")
    if read(folder / "summary.json")["status"] != "complete":
        raise ValueError("Incomplete initial run")
    for seed in plan()["seeds"]:
        tag = f"A_{seed}"
        if tag not in info["pictures"]:
            continue
        orig = read(folder / f"{seed}.result.json")
        check_original(read(folder / f"{seed}.api.json"), seed)
        path = scoped(folder / "output", orig["filename"])
        if digest(path) != orig["sha256"]:
            raise ValueError("Previous checksum invalid")
        with Image.open(path) as a, Image.open(paper_path(info["pictures"][tag])) as b:
            delta = difference(a.convert("RGB"), b.convert("RGB"))
        ev = read(folder / f"{seed}.events.json")
        start = {e["node"]: e["s"] for e in ev if e["event"] == "executing"}
        out[tag] = dict(
            seed=seed,
            raw=delta,
            same_bytes=orig["sha256"] == info["pictures"][tag]["sha256"],
            old_total_s=orig["elapsed_s"],
            old_sample_s=round(start["9"] - start["8"], 3),
            old_file=f"../{folder.name}/output/{path.name}",
        )
    return out


def compute(info, score):
    pictures = info["pictures"]
    results = {}
    for arm in LABEL:
        rows = [r for tag, r in pictures.items() if tag.startswith(arm + "_")]
        if not rows:
            continue
        results[arm] = dict(
            n=len(rows),
            positive_s=info["encodings"][arm]["elapsed_s"],
            mean_sample_s=round(mean(r["sample_s"] for r in rows), 3),
            mean_ready_s=round(mean(r["elapsed_s"] for r in rows), 3),
            peak_gpu_mib=max(r["gpu_card_peak_mib"] for r in rows),
            peak_rss_mib=max(r["rss_peak_mib"] for r in rows),
        )
        results[arm].update(score["group"].get(arm, {}))
    return results


def evaluate(args):
    measurements = inventory(args.paint, args.cache)
    folder = new_run("02-review")
    items = build_cards(folder, measurements)
    print(folder, flush=True)
    if args.notes:
        if args.notes.stat().st_size > 256000:
            raise ValueError("Rating file too large")
        notes = read(args.notes)
        save(folder / "ratings.json", notes)
        scores = validate_notes(items, notes)
    else:
        scores = summarize({})
    groups = compute(measurements, scores)
    report = dict(
        measurements=measurements,
        experiment=study_graphs(),
        templates=template_audit(),
        groups=groups,
        scores=scores,
        labels=LABEL,
        plan=plan(),
        created=datetime.now(timezone.utc).isoformat(),
        expected={k: targets(k) for k in LABEL},
        original=compare_original(measurements, args.archive) if args.archive else {},
    )
    if args.desk:
        desk = confirmed(args.desk, "02-desk")
        if not (desk / "index.html").exists():
            raise ValueError("Not a completed draft")
        if read(desk / "layout.json") != plan()["prompts"]["E"]:
            raise ValueError("Expected the original right-hand layout")
        report["desk"] = desk.name
        report["desk_native"] = (desk / "desk.kra").exists()
    if args.mirror_desk:
        other = confirmed(args.mirror_desk, "02-desk")
        if read(other / "layout.json") != plan()["prompts"]["R"]:
            raise ValueError("Expected the reflected left-hand layout")
        report["mirror_desk"] = other.name
        report["mirror_native"] = (other / "desk.kra").exists()
    if getattr(args, "signal", None):
        signal = confirmed(args.signal, "02-signal")
        if not (signal / "index.html").is_file():
            raise ValueError("Missing transfer viewer")
        report["signal"] = signal.name
    if args.trials:
        history = []
        if len(set(args.trials)) != len(args.trials) or set(args.trials) & {
            args.cache,
            *args.paint,
        }:
            raise ValueError("Do not count runs twice")
        for trial in args.trials:
            folder0 = confirmed(
                trial, "02-paint" if "-02-paint-" in trial else "02-encode"
            )
            summary = read(folder0 / "summary.json")
            trace = samples(folder0)
            history.append(
                dict(
                    name=folder0.name,
                    min_available_mib=min(float(p["available_mib"]) for p in trace),
                    min_commit_free_mib=min(float(p["commit_free_mib"]) for p in trace),
                    status=summary["status"],
                    wall_s=summary["total_s"],
                    finished=[r["tag"] for r in summary["results"]],
                    reason=summary.get("error"),
                )
            )
        report["history"] = history
    if args.probe:
        probes = []
        probe_seconds = 0
        if len(set(args.probe)) != len(args.probe) or set(args.probe) & set(args.paint):
            raise ValueError("Do not count probes twice")
        for name in args.probe:
            probe = inventory([name], args.cache)
            probe_seconds += probe["jobs"][0]["total_s"]
            for tag, r in probe["pictures"].items():
                ref = measurements["pictures"][tag]
                with Image.open(paper_path(r)) as a, Image.open(paper_path(ref)) as b:
                    drift = difference(a.convert("RGB"), b.convert("RGB"))
                probes.append(
                    dict(
                        tag=tag,
                        detail=r,
                        headroom=probe["jobs"][0]["settings"][
                            probe["jobs"][0]["settings"].index("--vram-headroom") + 1
                        ],
                        difference=drift,
                    )
                )
        if len(probes) > 3:
            raise ValueError("More than three extra controls")
        report["probes"] = probes
        report["probe_seconds"] = round(probe_seconds, 3)
    from .statistics02 import outcomes, resources, write_tables

    if args.boards:
        from .boards import boards

        report["boards"] = boards(folder, report)
    report["pairs"] = outcomes(scores)
    report["costs"] = resources(report)
    write_tables(folder, report)
    save(folder / "metrics.json", report)
    render_page(
        folder,
        "overview.html",
        "overview.html",
        dict(
            labels=LABEL,
            seeds=plan()["seeds"],
            pics={
                t: f"../{r['run']}/output/{r['filename']}"
                for t, r in measurements["pictures"].items()
            },
        ),
    )
    render_page(folder, "comparison.html", "index.html", report)
    seal(folder)
    print("Verified", verify(folder), "files")
    return folder


def options(commands):
    parser = commands.add_parser("compare")
    parser.add_argument("--paint", nargs="+", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--desk")
    parser.add_argument("--signal")
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--mirror-desk")
    parser.add_argument("--boards", action="store_true")
    parser.add_argument("--archive")
    parser.add_argument("--trials", nargs="+")
    parser.add_argument("--probe", nargs="+")
    parser.set_defaults(run=evaluate)
