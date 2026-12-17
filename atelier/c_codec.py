"""Isolate VAE round trips from denoising changes. Never execute a workflow here."""

import argparse
from .experiments_c import paint_graph

ARMS = ("flatP", "flatM", "lineP", "lineM", "formH", "formL")


def graph_for(arm):
    if arm not in ARMS:
        raise ValueError("Use the frozen camera controls")
    g = paint_graph(arm, 1729)
    g = {k: g[k] for k in ("3", "4", "5", "9", "15")}
    g["9"]["inputs"]["samples"] = ["4", 0]
    g["5"]["inputs"]["filename_prefix"] = "vaeOnly_" + arm
    return g


def delta(x, y):
    import numpy as np

    if x.shape != y.shape or x.ndim != 3 or x.shape[2] != 3:
        raise ValueError("Incomparable pictures")
    d = np.abs(x.astype(np.int16) - y.astype(np.int16))
    return dict(
        mae=round(float(d.mean()), 5),
        over16=round(float((d.max(axis=2) > 16).mean()), 6),
        unchanged=int((d.max(axis=2) == 0).sum()),
    )


def main():
    from .common import new_run, read, digest, save, seal, verify, ROOT
    from .c_tools import load_png
    from .sight import rgb
    from .c_measure import need, evidence, validate_record, picture, breakdown
    from .c_report import data_source
    from .experiments_c import files_for
    from statistics import mean

    parser = argparse.ArgumentParser()
    for name in ("codec", "paper", "cup"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    folder = evidence(args.codec, "02c-codec")
    report = read(folder / "summary.json")
    lock = read(ROOT / "tools/moss-lock.json")
    need(
        report["vae"] in lock["files"] and report["vae"]["file"].startswith("vae/"),
        "Unmatched codec",
    )
    papers = data_source(args.paper, "paper")
    cups = data_source(args.cup, "cup")
    need(
        report["paper"] == papers["guide"] and report["cup"] == cups["guide"],
        "Guide mismatch",
    )
    corpus = {**papers["rows"], **cups["rows"]}
    guides = {k: evidence(report[k], "02c-guides") for k in ("cup", "paper")}
    rows = {}
    for job in report["results"]:
        arm = job["tag"]
        g = graph_for(arm)
        need(arm not in rows and arm in report["jobs"], "Missing camera selection")
        validate_record(folder, arm, g, job)
        name = g["15"]["inputs"]["image"]
        supplied = guides["cup" if arm.startswith("form") else "paper"] / name
        need(
            digest(folder / "input" / name) == digest(supplied) == job["source"],
            "Source changed",
        )
        next_name = f"vaeOnly_{arm}_00001_.png"
        path = folder / "output" / next_name
        need(
            job["filename"] == next_name and digest(path) == job["sha256"],
            "Reconstruction changed",
        )
        x = rgb(load_png(supplied, "RGB"))
        y = rgb(load_png(path, "RGB"))
        peers = {}
        for key, r in corpus.items():
            if r["mode"] not in ("flat", "line") or files_for(r["arm"]) != [name]:
                continue
            z = rgb(load_png(picture(r), "RGB"))
            peers[key] = dict(
                model_vs_input=delta(z, x),
                model_vs_vae=delta(z, y),
                denoise=r["denoise"],
                seed=r["seed"],
                raw_hash=r["receipt"]["sha256"],
            )
        rows[arm] = dict(
            guide=name, reconstruction=next_name, roundtrip=delta(x, y), peers=peers
        )
    need(
        rows
        and len({k for r in rows.values() for k in r["peers"]})
        == sum(len(r["peers"]) for r in rows.values()),
        "Incorrect pairs",
    )
    groups = {}
    for key, r in rows.items():
        for tag, p in r["peers"].items():
            groups.setdefault(tag.split("_")[0][:-1], []).append(
                (r["roundtrip"], p["model_vs_input"], p["model_vs_vae"])
            )
    averages = {}
    for k, vals in groups.items():
        item = {"count": len(vals)}
        for i, field in enumerate(
            ("codec_vs_input", "model_vs_input", "model_vs_codec")
        ):
            item[field] = {
                m: round(mean(v[i][m] for v in vals), 6) for m in ("mae", "over16")
            }
        averages[k] = item
    dest = new_run("02c-calibration")
    save(
        dest / "results.json",
        dict(
            codec=folder.name,
            paper=args.paper,
            cup=args.cup,
            codec_stats=breakdown(folder, report),
            groups=averages,
            rows=rows,
            analysis_sha=digest(__file__),
        ),
    )
    seal(dest)
    print("VERIFIED", dest.name, verify(dest), len(rows))


if __name__ == "__main__":
    main()
