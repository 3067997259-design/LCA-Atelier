"""A portable, offline reading interface referencing sealed sibling experiment folders."""

import json
import re
from pathlib import Path
from collections import Counter
from statistics import mean, median
from .common import RUNS, digest, read, new_run, seal, verify, save
from .c_measure import (
    evidence,
    need,
    checked_cache,
    breakdown,
    collection,
    archived,
    summaries,
    transitions,
)

LABELS = {
    "E": "右侧 · 旧布局",
    "R": "左侧 · 旧布局",
    "up": "上移",
    "down": "下移",
    "shared": "共用矩形",
    "regionP": "分区 ＋10°",
    "regionM": "分区 −10°",
    "flatP": "平涂 ＋10°",
    "flatM": "平涂 −10°",
    "lineP": "线稿 ＋10°",
    "lineM": "线稿 −10°",
    "lightP": "平涂 0.25 ＋",
    "lightM": "平涂 0.25 −",
    "mug": "文字",
    "mapH": "分区与深度 · 右",
    "mapL": "分区与深度 · 左",
    "formH": "平涂 · 右",
    "formL": "平涂 · 左",
    "zH": "仅深度 · 右",
    "zL": "仅深度 · 左",
    "lateH": "全程控制 · 右",
    "lateL": "全程控制 · 左",
    "lateP": "全程分区 ＋",
    "lateM": "全程分区 −",
    "plate": "空桌底图",
}


def data_source(name, kind):
    folder = evidence(name, "02c-" + kind)
    data = read(folder / "results.json")
    need(
        data["kind"] == kind and data["schema"] == "atelier-evidence-02c/1",
        "Incompatible evidence",
    )
    jobs, costs, cache, guide = collection(
        [worker["run"] for worker in data["workers"]], kind
    )
    need(
        data["workers"] == costs and data["cache"] == cache and data["guide"] == guide,
        "Wrong study sources",
    )
    rows = data["rows"]
    old = {r["run"] for r in rows.values() if r["legacy"]}
    if old:
        need(kind == "paper" and len(old) == 1, "Ambiguous archive")
        jobs.update(archived(old.pop()))
    need(jobs.keys() == rows.keys(), "Rows omitted")
    for key, row in rows.items():
        need(
            {k: v for k, v in row.items() if k != "grade"} == jobs[key],
            "Raw receipt changed",
        )
        need(
            row["arm"] in LABELS and re.fullmatch("[A-Za-z]+_[0-9]+", key),
            "Unlabelled job",
        )
        p = folder / "cards" / key
        g = row["grade"]
        saved = read(p / "check.json")
        need(all(g[k] == v for k, v in saved.items()), "Changed decision")
        need(
            digest(p / "original.png") == g["original_hash"]
            and digest(p / "result.png") == g["result_hash"],
            "Changed image",
        )
        need(not g["outside"] and (p / "project.ora").exists(), "Protection")
        need(g["decision"] in ("corrected", "keep", "review"), "Unknown decision")
        if g["decision"] == "corrected":
            need(
                g["idempotent"] and g["changed"] > 0 and 1 <= len(g["attempts"]) <= 2,
                "Bad correction",
            )
        else:
            need(
                not g["changed"] and g["original_hash"] == g["result_hash"],
                "Modified despite a hold",
            )
        need((RUNS / row["run"] / (key + ".api.json")).exists(), "Missing recipe")
    need(data["groups"] == summaries(rows, kind), "Summary drift")
    if kind == "paper":
        need(data["extra"]["shift"] == transitions(rows), "Unconfirmed position change")
    return data


def cost_summary(paper, cups):
    enc = paper["cache"]
    record = checked_cache(enc)
    encoder = breakdown(RUNS / enc, record)
    if cups:
        need(cups["cache"] == enc, "Unexpected second cache")
    jobs = paper["workers"] + (cups["workers"] if cups else [])
    need(len(set(x["run"] for x in jobs)) == len(jobs), "Double counting")
    rows = [
        row
        for suite in (paper, cups)
        if suite
        for row in suite["rows"].values()
        if not row["legacy"]
    ]
    times = [r["receipt"]["elapsed_s"] for r in rows]
    need(len(times) == sum(x["n"] for x in jobs), "Different experiment size")
    return dict(
        new_pictures=len(times),
        old_pictures=sum(int(r["legacy"]) for r in paper["rows"].values()),
        local_api_usd=0,
        stopped=[k for x in jobs for k in x["partial"]],
        wall_seconds=round(encoder["wall_s"] + sum(x["wall_s"] for x in jobs), 3),
        encoder=encoder,
        workers=jobs,
        worker_card_max_mib=max(x["peak_gpu"] for x in jobs),
        worker_private_mib=max(x["peak_private"] for x in jobs),
        worker_rss_mib=max(x["peak_rss"] for x in jobs),
        commit_free_min_mib=min(x["min_commit"] for x in jobs),
        minimum_s=min(times),
        maximum_s=max(times),
        mean_s=round(mean(times), 3),
        median_s=round(median(times), 3),
    )


def view_data(paper_name, cup_name, studio, stress, parity, tea):
    paper = data_source(paper_name, "paper")
    cups = data_source(cup_name, "cup") if cup_name else None
    board = evidence(studio, "02c-studio")
    analytic = evidence(stress, "02c-stress")
    tests = evidence(parity, "02c-parity")
    user = evidence(tea, "02c-tea")
    verification = read(tests / "agreement.json")
    need(
        verification["source"] == board.name
        and verification["html"] == digest(board / "index.html"),
        "Unrelated preview",
    )
    need(
        (user / "tea.kra").exists()
        and not any(read(user / "tea-native.json")["changed"]),
        "Krita did not round trip",
    )
    data = dict(
        labels=LABELS,
        paper=paper_name,
        cup=cup_name,
        studio=studio,
        tests=read(analytic / "summary.json"),
        tea=tea,
        stats=cost_summary(paper, cups),
        agreement=verification,
        parity=parity,
        stress=stress,
        shift=paper["extra"]["shift"],
        groups={},
        cards=[],
        extra=cups["extra"] if cups else None,
    )
    for title, suite, folder in [("paper", paper, paper_name), ("cup", cups, cup_name)]:
        if not suite:
            continue
        data["groups"].update(suite["groups"])
        rows = sorted(
            suite["rows"].values(),
            key=lambda r: (list(LABELS).index(r["arm"]), r["seed"]),
        )
        for r in rows:
            key = r["key"]
            g = r["grade"]
            arm = r["arm"]
            rec = r["receipt"]
            card = dict(
                key=key,
                arm=arm,
                pose=r["pose"],
                title=LABELS[arm],
                seed=r["seed"],
                suite=title,
                path="../" + folder + "/cards/" + key + "/",
                guide="../" + suite["guide"] + "/" + r["pose"] + "_",
                raw="../" + r["run"] + "/output/" + rec["filename"],
                api="../" + r["run"] + "/" + key + ".api.json",
                secs=rec["elapsed_s"],
                gpu=rec["gpu_card_peak_mib"],
                legacy=r["legacy"],
                mode=r["mode"],
                end=r["end"],
                dn=r["denoise"],
                decision="plate" if arm == "plate" else g["decision"],
                why=g["reason"],
                changed=g["changed"],
                outside=g["outside"],
                checks=len(g["attempts"]),
                flat_mae=g.get("vs_flat", {}).get("mae"),
                before=g["before"],
                after=g["after"],
            )
            if title == "paper":
                card.update(
                    target=g["target"],
                    first=g["first"],
                    last=g["last"],
                    mechanism=g["mechanism"],
                )
                if arm == "shared":
                    card["other"] = card["path"][:-1] + "_other/"
                    card["otherGrade"] = paper["extra"]["other_target"][key]["other"][
                        "decision"
                    ]
            data["cards"].append(card)
    records = [r for r in data["cards"] if r["decision"] != "plate"]
    data["outcomes"] = dict(Counter(r["decision"] for r in records))
    data["protected"] = sum(r["outside"] for r in records)
    return data


def render_report(data, dest):
    js = (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    src = Path(__file__).with_name("readings.html").read_text(encoding="utf8")
    for name, mode in (
        ("index.html", "detail"),
        ("overview.html", "grid"),
        ("evidence.html", "audit"),
        *((("gain.html", "gain"),) if data.get("calibration") else ()),
    ):
        code = src.replace("__DEFAULT__", mode).replace("__BATCH__", js)
        with (dest / name).open("x", encoding="utf8") as f:
            f.write(code)


def main(args):
    data = view_data(
        args.paper, args.cup, args.studio, args.stress, args.parity, args.tea
    )
    if args.placement:
        where = evidence(args.placement, "02c-placement")
        edits = read(where / "results.json")
        need(edits["paper"] == args.paper, "Different placement inputs")
        data["placement"] = where.name
        data["moves"] = []
        for key, change in edits["records"].items():
            if change["decision"] != "moved":
                continue
            need(
                re.fullmatch("(up|down)_[0-9]+", key)
                and key in {x["key"] for x in data["cards"]},
                "Unknown start",
            )
            p = where / key
            need(
                change["comparison"]["local_outside"] == 0
                and digest(p / "result.png") == change["output_sha"]
                and digest(p / "source.png")
                == digest(RUNS / args.paper / "cards" / key / "result.png")
                and (p / "combined.ora").exists(),
                "Invalid movement",
            )
            data["moves"].append(
                dict(
                    key=key,
                    dy=change["displacement"],
                    raw=change["raw_from"],
                    **change["comparison"],
                )
            )
    if args.opaque:
        stage = evidence(args.opaque, "02c-opaque")
        checks = read(stage / "results.json")
        need(checks["cup"] == args.cup and args.cup, "Surface and mug outputs differ")
        data["opaque"] = stage.name
        for card in data["cards"]:
            if card["suite"] != "cup" or card["arm"] == "plate":
                continue
            k = card["key"]
            rec = checks["rows"][k]
            need(
                digest(stage / k / "before.png")
                == digest(RUNS / args.cup / "cards" / k / "original.png"),
                "Incorrect parent",
            )
            need(
                not rec["outside"] and rec["initial"]["count"] >= checks["min_points"],
                "Bad surface",
            )
            card["surface"] = {
                field: rec[field]
                for field in ["initial", "final", "decision", "changed", "development"]
            }
    if args.holes:
        holes = evidence(args.holes, "02c-holes")
        details = read(holes / "measurements.json")
        need(details["paper"] == args.paper, "Unrelated perforation study")
        data["holes"] = holes.name
    if args.route:
        route = evidence(args.route, "02c-route")
        study = read(route / "results.json")
        need(study["paper"] == args.paper and not study["outside"], "Different route")
        for key, entry in study["rows"].items():
            need(
                re.fullmatch("(up|down)_[0-9]+", key)
                and key in {c["key"] for c in data["cards"]}
                and entry["source_hash"]
                == digest(RUNS / args.paper / "cards" / key / "result.png")
                and not entry["return_change"]
                and not entry["repeat_change"],
                "Route or master mismatch",
            )
        data["route"] = route.name
    if args.calibration:
        from .c_pairs import remeasure

        data["calibration"] = remeasure(data, args.calibration)
    folder = new_run("02c-review")
    save(folder / "results.json", data)
    render_report(data, folder)
    seal(folder)
    print(folder.name, verify(folder), len(data["cards"]))


def options(commands):
    p = commands.add_parser("readings")
    for key in ("paper", "cup", "studio", "stress", "parity", "tea"):
        p.add_argument("--" + key, required=key != "cup")
    p.add_argument("--placement")
    p.add_argument("--opaque")
    p.add_argument("--calibration")
    p.add_argument("--route")
    p.add_argument("--holes")
    p.set_defaults(run=main)
