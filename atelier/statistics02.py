"""Small matched studies. Only descriptive counts; no claims about unseen scenes."""

import csv
from itertools import product
from statistics import median

from .judging import CRITERIA, center, iou, targets
from .prompting import SEEDS

# Diagnostic comparisons, not extra criteria or an optimization target.
CONTRASTS = (("A", "C"), ("B", "D"), ("C", "D"), ("C", "E"), ("C", "R"), ("E", "R"))


def perturbations(box, target, pixels=8):
    """Sensitivity for the 16 +/- edge changes; not a probability interval."""
    if box is None:
        return None
    values = [iou(box, target)]
    for vector in product((-pixels, pixels), repeat=4):
        edited = [min(1024, max(0, v + diff)) for v, diff in zip(box, vector)]
        if edited[0] < edited[2] and edited[1] < edited[3]:
            values.append(iou(edited, target))
    return [min(values), max(values)]


def outcomes(scores):
    history = scores["results"]
    pairs = {}
    for start, end in CONTRASTS:
        changes = {}
        for seed in SEEDS:
            first = history.get(f"{start}_{seed}")
            second = history.get(f"{end}_{seed}")
            if not first or not second:
                continue
            flips = {k: first["criteria"][k] + second["criteria"][k] for k in CRITERIA}
            changes[str(seed)] = dict(
                start_pass=first["passed"],
                end_pass=second["passed"],
                fields=flips,
                gains=[k for k, v in flips.items() if v == "NY"],
                losses=[k for k, v in flips.items() if v == "YN"],
                uncertain=[k for k, v in flips.items() if "?" in v],
            )
        pairs[start + "_" + end] = changes
    layouts = {}
    for key, row in history.items():
        if "layout" not in row:
            continue
        info = row["layout"]
        layouts[key] = dict(
            iou_if_edges_move_8px=[
                perturbations(x, y) for x, y in zip(row["boxes"], info["expected"])
            ],
            center_delta_xy=[
                [round(o - t, 2) for o, t in zip(center(box), center(t))]
                if box is not None
                else None
                for box, t in zip(row["boxes"], info["expected"])
            ],
            width_scale=[
                round((box[2] - box[0]) / (t[2] - t[0]), 3) if box else None
                for box, t in zip(row["boxes"], info["expected"])
            ],
            height_scale=[
                round((box[3] - box[1]) / (t[3] - t[1]), 3) if box else None
                for box, t in zip(row["boxes"], info["expected"])
            ],
        )
    mirrors = {}

    def delta_x(right, left):
        return [
            center(a)[0] - center(b)[0] if a and b else None
            for a, b in zip(right, left)
        ]

    expected = delta_x(targets("E"), targets("R"))
    for seed, both in scores["pairs"].items():
        right = history["E_" + seed]
        left = history["R_" + seed]
        response = delta_x(right["boxes"], left["boxes"])
        mirrors[seed] = dict(
            both_correct=both,
            target_dx=expected,
            observed_dx=response,
            normalized=[
                round(v / w, 3) if v is not None else None
                for v, w in zip(response, expected)
            ],
        )
    return dict(contrasts=pairs, layout=layouts, mirror=mirrors)


def resources(report):
    m = report["measurements"]
    jobs = m["jobs"]
    pics = list(m["pictures"].values())
    codes = list(m["encodings"].values())
    attempts = report.get("history", [])
    paint_wall = sum(j["total_s"] for j in jobs)
    prior_wall = sum(h["wall_s"] for h in attempts)
    recorded = paint_wall + prior_wall + m["encoding_s"]
    positive_wall = sum(r["elapsed_s"] for r in codes if r["tag"] != "N")
    negative_wall = m["encodings"]["N"]["elapsed_s"]
    costs = {
        "measured_images": len(pics),
        "unique_cached_conditions": len(codes),
        "references_to_condition_files": 2 * len(pics),
        "successful_encoding_seconds": round(positive_wall + negative_wall, 3),
        "encoding_process_seconds": m["encoding_s"],
        "prior_attempt_seconds": round(prior_wall, 3),
        "paint_process_seconds": round(paint_wall, 3),
        "process_seconds_including_recorded_trials": round(recorded, 3),
        "optional_probe_seconds": report.get("probe_seconds", 0),
        "total_seconds_with_probe": round(recorded + report.get("probe_seconds", 0), 3),
        "wall_scope": "Sum of worker sessions only. Does not include gaps between sessions, prior archive, programming, review or test harness time.",
        "remote_requests": 0,
        "api_fees_usd": 0,
        "average_seconds_per_basic_pass": None,
        "peak_encoding_gpu_mib": max(r["gpu_card_peak_mib"] for r in codes),
        "peak_encoding_rss_mib": max(r["rss_peak_mib"] for r in codes),
        "peak_encoding_private_mib": max(r["private_peak_mib"] for r in codes),
        "peak_paint_gpu_mib": max(r["gpu_card_peak_mib"] for r in pics),
        "peak_paint_rss_mib": max(r["rss_peak_mib"] for r in pics),
        "peak_paint_private_mib": max(r["private_peak_mib"] for r in pics),
        "low_system_free_mib_during_paint": min(r["available_min_mib"] for r in pics),
        "low_commit_free_mib_during_paint": min(r["commit_free_min_mib"] for r in pics),
    }
    passed = sum(r["passed"] for r in report["scores"]["results"].values())
    if passed and len(report["scores"]["results"]) == len(pics):
        costs["average_seconds_per_basic_pass"] = round(recorded / passed, 3)
    for key in ("elapsed_s", "sample_s", "vae_s", "pre_s", "per_step"):
        data = [r[key] for r in pics]
        costs[key] = dict(
            median=round(median(data), 3),
            mean=round(sum(data) / len(data), 3),
            minimum=min(data),
            maximum=max(data),
            total=round(sum(data), 3),
        )
    return costs


def write_tables(folder, report):
    # Only known labels, numeric values, Y/N/? and IDs in CSV. Free notes stay in JSON.
    pics = report["measurements"]["pictures"]
    scores = report["scores"]
    with (folder / "quality.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "tag",
                "id",
                "passed",
                "all_pass",
                *CRITERIA,
                "side",
                "side_hit",
                "book_iou",
                "paper_iou",
                "book_offset_px",
                "paper_offset_px",
                "sha256",
            ]
        )
        for tag, r in pics.items():
            v = scores["results"].get(tag, {})
            layout = v.get("layout", {})
            writer.writerow(
                [
                    tag,
                    scores["ids"][tag],
                    v.get("passed"),
                    v.get("all_pass"),
                    *[v.get("criteria", {}).get(k) for k in CRITERIA],
                    v.get("side"),
                    layout.get("side_matched"),
                    *layout.get("iou", [None, None]),
                    *layout.get("offset_px", [None, None]),
                    r["sha256"],
                ]
            )
    with (folder / "runtime.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        cols = [
            "pre_s",
            "sample_s",
            "vae_s",
            "elapsed_s",
            "median_gpu",
            "nvml_peak_mib",
            "gpu_card_peak_mib",
            "rss_peak_mib",
            "private_peak_mib",
            "available_min_mib",
            "commit_free_min_mib",
            "samples",
        ]
        writer.writerow(["tag", *cols, *[f"step_{i:02d}_s" for i in range(1, 26)]])
        for t, r in pics.items():
            writer.writerow([t, *[r[k] for k in cols], *r["steps_s"]])
