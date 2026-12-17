"""Integrity checks and numeric summaries for 02C. Pure local reads, no model dependencies."""

import csv
import re
from statistics import median, mean
from collections import Counter
from pathlib import Path
from PIL import Image
import numpy as np

from .common import RUNS, ROOT, digest, read, verify
from .experiments_c import (
    RECIPE,
    SEEDS,
    CODES,
    encode_graph,
    check_caption,
    paint_graph,
    files_for,
    register,
    prompt,
    paper_scene,
)
from .prompting import text_graph, plan, image_graph
from .sight import book_bounds
from .stage import object_boxes


def need(ok, why):
    if not ok:
        raise ValueError(why)


def evidence(run, kind):
    need(
        isinstance(run, str)
        and re.fullmatch(
            r"[0-9]{8}T[0-9]{6}Z-" + re.escape(kind) + "-[0-9a-f]{10}", run
        ),
        "Use a sealed " + kind + " run",
    )
    root = (RUNS / run).resolve()
    need(root.parent == RUNS, "Not a direct run")
    verify(root)
    return root


def validate_file(folder, name, record):
    p = folder / "output" / name
    need(
        name == record["filename"]
        and p.stat().st_size == record["bytes"]
        and digest(p) == record["sha256"],
        "File or receipt mismatch",
    )
    return p


def validate_record(folder, key, graph, rec, legacy=False):
    path = folder / f"{key}.api.json"
    need(read(path) == graph, "Graph differs for " + key)
    intent = read(folder / f"{key}.intent.json")
    need(intent == dict(job=key, retries=0, sha256=digest(path)), "Broken intent")
    need(
        read(folder / f"{key}.accepted.json")["prompt_id"] == rec["job"],
        "Different prompt ID",
    )
    ev = read(folder / f"{key}.events.json")
    need(
        ev
        and any(e["event"] == "execution_success" for e in ev)
        and not any(
            e["event"] in ("execution_error", "execution_interrupted") for e in ev
        ),
        "Missing completion " + key,
    )
    need(
        rec["tag"] == key and read(folder / f"{key}.result.json") == rec,
        "Mismatched run summary",
    )
    return ev


def job_sources(folder):
    job = read(folder / "summary.json")
    for k, v in job["source"].items():
        need(
            k
            in [
                "atelier/experiments_c.py",
                "atelier/c_runner.py",
                "atelier/moss_run.py",
                "atelier/prompting.py",
                "atelier/recipes.py",
                "docs/02c-protocol.md",
            ],
            "Unknown module",
        )
        need(
            digest(folder / "sources" / Path(k).name) == v, "Unmatched execution source"
        )
    need(read(folder / "plan.json") == register(), "Unknown experimental plan")
    lock = read(ROOT / "tools/moss-lock.json")
    weights = read(folder / "weights.json")
    need(weights["lock"] == lock, "Wrong weights")
    prefix = "text_encoders/" if "-encode-" in folder.name else None
    required = [
        f["file"]
        for f in lock["files"]
        if f["file"].startswith("text_encoders/") == bool(prefix)
    ]
    need(
        sorted(weights["verified"]) == sorted(required), "Weight provenance incomplete"
    )
    return job


def checked_cache(name):
    folder = evidence(name, "02c-encode")
    job = job_sources(folder)
    need(job["status"] == "complete", "Incomplete cache")
    seen = set()
    for rec in job["results"]:
        key = rec["tag"]
        need(key in CODES and key not in seen, "Unexpected encoding")
        seen.add(key)
        validate_record(folder, key, encode_graph(key), rec)
        if key not in ("J", "W"):
            check_caption(key, {"12": read(folder / (key + ".native.json"))})
        validate_file(folder, "cond_" + key + "_00001_.safetensors", rec)
    inherited = job["inherited"]
    for key, source in inherited.items():
        need(key not in seen and key in ("N", *CODES), "Invalid inherited condition")
        seen.add(key)
        previous = evidence(source, "02-encode" if key == "N" else "02c-encode")
        rec = read(folder / f"{key}.result.json")
        old = read(previous / f"{key}.result.json")
        need(
            read(previous / f"{key}.api.json")
            == read(folder / f"{key}.api.json")
            == (text_graph(key) if key == "N" else encode_graph(key)),
            "Inherited graph differs",
        )
        need(
            rec["source_run"] == previous.name and old["sha256"] == rec["sha256"],
            "Inherited cache mismatch",
        )
        validate_file(folder, "cond_" + key + "_00001_.safetensors", rec)
    need(seen == {"N", *CODES}, "Missing conditions")
    return job


def breakdown(folder, job):
    with (folder / "samples.csv").open(encoding="utf8") as f:
        trace = list(csv.DictReader(f))

    def stat(field, fn=max):
        return fn(float(r[field]) for r in trace)

    done = {x["tag"] for x in job["results"]}
    attempted = []
    for key in job["jobs"]:
        if key in done:
            continue
        ev = folder / (key + ".events.json")
        if ev.exists():
            events = read(ev)
            need(
                not any(e["event"] == "execution_success" for e in events),
                "Unresolved successful image",
            )
            steps = [
                e["value"]
                for e in events
                if e["event"] == "progress" and e["node"] == "8"
            ]
            attempted.append(
                dict(
                    key=key,
                    steps=max(steps, default=0),
                    receipt=(folder / (key + ".accepted.json")).exists(),
                )
            )
    return dict(
        run=folder.name,
        status=job["status"],
        wall_s=job["total_s"],
        n=len(done),
        partial=attempted,
        error=job.get("error"),
        samples=len(trace),
        peak_gpu=round(stat("nvml_used_mib") - 148, 1),
        peak_rss=stat("rss_mib"),
        peak_private=stat("private_mib"),
        min_commit=stat("commit_free_mib", min),
        min_available=stat("available_mib", min),
        headroom=job["settings"][job["settings"].index("--vram-headroom") + 1],
    )


def collection(names, kind):
    need(
        kind in ("paper", "cup") and names and len(names) == len(set(names)),
        "Invalid run set",
    )
    jobs = {}
    costs = []
    cache = None
    guides = None
    for n in names:
        p = evidence(n, "02c-paint")
        j = job_sources(p)
        if cache is None:
            cache = j["cache"]
            guides = j["guides"]
            checked_cache(cache)
            ref = evidence(guides, "02c-guides")
            need(
                read(ref / "study.json")["plan"] == register(), "Guide plan discrepancy"
            )
        need(j["cache"] == cache and j["guides"] == guides, "Changed cache or guide")
        costs.append(breakdown(p, j))
        need(len(j["jobs"]) == len(set(j["jobs"])), "Job duplicate")
        for r in j["results"]:
            key = r["tag"]
            need(
                key in j["jobs"] and key not in jobs, "Extra result or repeated sample"
            )
            arm, sd = key.split("_")
            seed = int(sd)
            pose, cond, mode, dn, end = RECIPE[arm]
            need(seed in SEEDS and ((pose in "HL") == (kind == "cup")), "Wrong suite")
            graph = paint_graph(arm, seed)
            ev = validate_record(p, key, graph, r)
            steps = [
                e["value"] for e in ev if e["event"] == "progress" and e["node"] == "8"
            ]
            need(steps == list(range(1, 26)), "25 updates required")
            if "18" in graph:
                need(
                    j["control"] == read(ROOT / "tools/control-lock.json"),
                    "Unidentified control",
                )
            for f in files_for(arm):
                need(digest(ref / f) == digest(p / "input" / f), "Actual guide differs")
            path = validate_file(p, "c_" + key + "_00001_.png", r)
            with Image.open(path) as im:
                need(im.size == (1024, 1024) and im.format == "PNG", "Shape")
                im.verify()
            jobs[key] = dict(
                key=key,
                arm=arm,
                seed=seed,
                pose=pose,
                condition=cond,
                mode=mode,
                denoise=dn,
                end=end,
                receipt=r,
                run=n,
                guide=guides,
                legacy=False,
            )
    need(jobs, "No completed jobs")
    return jobs, costs, cache, guides


def archived(name):
    folder = evidence(name, "02-paint")
    job = read(folder / "summary.json")
    need(
        read(folder / "plan.json") == plan() and job["status"] == "complete",
        "Wrong archive",
    )
    entries = {}
    for r in job["results"]:
        key = r["tag"]
        a, t = key.split("_")
        if a not in ("E", "R"):
            continue
        g = image_graph(
            a, int(t), {v: "cond_" + v + "_00001_.safetensors" for v in [a, "N"]}
        )
        validate_record(folder, key, g, r, True)
        validate_file(folder, "paper_" + key + "_00001_.png", r)
        entries[key] = dict(
            key=key,
            arm=a,
            seed=int(t),
            pose=a,
            condition=a,
            mode="txt",
            denoise=1,
            end=0,
            receipt=r,
            run=name,
            guide=None,
            legacy=True,
        )
    need(len(entries) == 6, "Expected six archived originals")
    return entries


def picture(row):
    return RUNS / row["run"] / "output" / row["receipt"]["filename"]


def describe(row, base, metrics):
    pose = row["pose"]
    if pose in "UVRE":
        metrics["visible_book"] = book_bounds(base, paper_scene(pose)["side"])
    if pose in "UVREPM":
        metrics["book_target"] = object_boxes(paper_scene(pose))["book"]
        box = prompt(pose)["items"][1]["bbox"]
        metrics["requested_center"] = [
            (box[1] + box[3]) / 2 + 512,
            (box[0] + box[2]) / 2 + 512,
        ]
    if (
        row["guide"] is not None
        and (RUNS / row["guide"] / (pose + "_flat.png")).exists()
    ):
        with Image.open(RUNS / row["guide"] / (pose + "_flat.png")) as guide:
            diff = abs(
                np.asarray(base, dtype="int16") - np.asarray(guide.convert("RGB"))
            )
            metrics["vs_flat"] = dict(
                mae=round(float(diff.mean()), 3),
                over16=round(float((diff.max(axis=2) > 16).mean()), 5),
            )
    return metrics


def transitions(entries):
    records = []
    for a, b, axis in [("R", "E", 0), ("up", "down", 1)]:
        for sd in SEEDS:
            pair = [entries.get(f"{k}_{sd}") for k in (a, b)]
            if not all(pair):
                continue
            x, y = (r["grade"] for r in pair)
            target = y["requested_center"][axis] - x["requested_center"][axis]
            a0 = [r["before"].get("center") for r in (x, y)]
            observed = round(a0[1][axis] - a0[0][axis], 2) if all(a0) else None

            def book(c):
                return np.array([(c[0] + c[2]) * 0.5, (c[1] + c[3]) * 0.5])

            book_dx = None
            if x.get("visible_book") and y.get("visible_book"):
                book_dx = np.round(
                    book(y["visible_book"]) - book(x["visible_book"]), 2
                ).tolist()
            ok = observed is not None and 0.75 <= observed / target <= 1.25
            if axis == 1:
                ok = ok and book_dx is not None and np.linalg.norm(book_dx) <= 24
            records.append(
                dict(
                    source=a,
                    goal=b,
                    seed=sd,
                    axis="xy"[axis],
                    requested=target,
                    observed=observed,
                    book_delta=book_dx,
                    passed=bool(ok),
                )
            )
    return records


def summaries(entries, kind):
    groups = {}
    for arm in dict.fromkeys(r["arm"] for r in entries.values()):
        rows = [r for r in entries.values() if r["arm"] == arm]
        grade = [r["grade"] for r in rows]
        decisions = Counter(row["decision"] for row in grade)
        stats = dict(
            n=len(grade),
            keep=decisions["keep"],
            repaired=decisions["corrected"],
            review=decisions["review"],
            seconds=round(mean(row["receipt"]["elapsed_s"] for row in rows), 2),
            protected_changes=sum(g["outside"] for g in grade),
        )
        if kind == "paper":
            for key in ("corner", "hole", "radius"):
                values = [g["first"][key] for g in grade if key in g["first"]]
                stats[key + "_n"] = len(values)
                stats[key + "_median"] = round(median(values), 2) if values else None
                stats[key + "_ok"] = sum(
                    g["first"].get(key, 1e6) <= g["limits"][key] for g in grade
                )
            stats["hole_only"] = sum(
                g["mechanism"] == "hole-only" and g["decision"] == "corrected"
                for g in grade
            )
        else:
            stats["edge_ok"] = {
                k: sum(k not in r["before"]["bad"] for r in grade)
                for k in grade[0]["before"]["scores"]
            }
        groups[arm] = stats
    return groups
