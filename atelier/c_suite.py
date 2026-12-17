"""Evaluate first outputs without overwriting runs or adopting any assets."""

import csv
from time import perf_counter
from pathlib import Path
from PIL import Image

from .common import new_run, seal, verify, save, ROOT, digest
from .c_measure import (
    evidence,
    collection,
    archived,
    picture,
    describe,
    summaries,
    transitions,
    need,
)
from .paper_fix import export_repair
from .experiments_c import paper_scene
from .teaware import export_cup, injected, combine, reversible
from .c_tools import native_stack, load_png


def custody(target):
    paths = [
        "c_suite.py",
        "c_measure.py",
        "sight.py",
        "paper_fix.py",
        "teaware.py",
        "vessel.py",
        "tracer.py",
        "draw3.py",
        "experiments_c.py",
        "c_tools.py",
        "stage.py",
        "geometry.py",
        "guides_c.py",
    ]
    save(target / "analysis.json", {p: digest(ROOT / "atelier" / p) for p in paths})


def table(path, entries, kind):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        extra = (
            [
                "corner_px",
                "hole_px",
                "radius_px",
                "post_corner_px",
                "post_hole_px",
                "post_radius_px",
                "displacement_px",
                "algorithm",
            ]
            if kind == "paper"
            else [
                "failed_edges",
                "after_failed_edges",
                "body",
                "handle",
                "rim",
                "spoon",
                "liquid",
                "forbidden",
            ]
        )
        w.writerow(
            [
                "tag",
                "source",
                "output_sha256",
                "model_seconds",
                "gpu_card_mib",
                "private_mib",
                "denoise",
                "status",
                "changed",
                "outside",
                "missing_evidence_or_reason",
                "guide_mae",
                "guide_over16",
                *extra,
            ]
        )
        for key, row in entries.items():
            g = row["grade"]
            rec = row["receipt"]
            if kind == "paper":
                extra = [
                    g[k].get(field)
                    for k in ("first", "last")
                    for field in ("corner", "hole", "radius")
                ]
                extra += [g["first"].get("dx"), g["mechanism"]]
            else:
                extra = [" ".join(g[k]["bad"]) for k in ("before", "after")]
                extra += [
                    g["before"]["scores"][k]["fraction"]
                    for k in (
                        "silhouette",
                        "handle",
                        "rim",
                        "spoon",
                        "liquid",
                        "buried",
                    )
                ]
            w.writerow(
                [
                    key,
                    row["run"],
                    rec["sha256"],
                    rec["elapsed_s"],
                    rec["gpu_card_peak_mib"],
                    rec["private_peak_mib"],
                    row["denoise"],
                    g["decision"],
                    g["changed"],
                    g["outside"],
                    g["reason"],
                    g.get("vs_flat", {}).get("mae"),
                    g.get("vs_flat", {}).get("over16"),
                    *extra,
                ]
            )


def transfer_test(ref, root, pics):
    rows, preview = injected(ref)
    need(all(r["passed"] for r in rows), "Unexpected injected fault")
    save(root / "injected.json", rows)
    for key, src, out, mask in preview:
        p = root / key
        p.mkdir()
        src.save(p / "original.png")
        out.save(p / "result.png")
        mask.save(p / "area.png")
        reversible(p / "project.ora", src, mask, out)
    hybrids = []
    # A single predefined donor per side, only with a distinct, actual background.
    if "plate_1729" in pics:
        with Image.open(picture(pics["plate_1729"])) as im:
            plate = im.convert("RGB")
        for pose in "HL":
            donor = "map" + pose + "_1729"
            if donor not in pics:
                continue
            with Image.open(picture(pics[donor])) as im:
                info = combine(
                    root / ("hybrid" + pose), plate, im.convert("RGB"), ref, pose
                )
                hybrids.append(dict(plate="plate_1729", donor=donor, **info))
    return dict(
        synthetic=len(rows), correct=sum(r["passed"] for r in rows), hybrid=hybrids
    )


def analyze(args):
    t = perf_counter()
    kind = args.kind
    jobs, workers, cache, guides = collection(args.paint, kind)
    guide = evidence(guides, "02c-guides")
    if args.archive:
        need(kind == "paper", "Only the paper trial has a prior archive")
        jobs = {**archived(args.archive), **jobs}
    folder = new_run("02c-" + kind)
    print("BEGIN", folder, flush=True)
    custody(folder)
    gallery = folder / "cards"
    gallery.mkdir()
    paired = {}
    for key, r in jobs.items():
        p = gallery / key
        with Image.open(picture(r)) as image:
            base = image.convert("RGB")
        start = perf_counter()
        if kind == "paper":
            rec = export_repair(p, base, paper_scene(r["pose"]))
        else:
            rec = export_cup(p, base, guide, r["pose"])
        rec["seconds"] = round(perf_counter() - start, 4)
        r["grade"] = describe(r, base, rec)
        print(key, rec["decision"], rec["reason"], rec["seconds"], flush=True)
        if r["arm"] == "shared":
            # One unchanged original for both mutually incompatible targets. No extra samples.
            also = export_repair(gallery / (key + "_other"), base, paper_scene("M"))
            need(also["before"] == rec["before"], "Target leaked into detection")
            paired[key] = dict(same_detector=True, other=also)
    if kind == "cup":
        extra = transfer_test(guide, folder, jobs)
    else:
        extra = dict(other_target=paired, shift=transitions(jobs))
    table(folder / "results.csv", jobs, kind)
    records = dict(
        schema="atelier-evidence-02c/1",
        cache=cache,
        guide=guides,
        kind=kind,
        rows=jobs,
        groups=summaries(jobs, kind),
        workers=workers,
        extra=extra,
        seconds=round(perf_counter() - t, 3),
    )
    if args.native:
        sample = "E_1729" if args.archive else next(iter(jobs))
        native_stack(
            args.krita, folder, "cards/" + sample + "/project.ora", "editable-" + sample
        )
        if kind == "cup" and extra["hybrid"]:
            native_stack(args.krita, folder, "hybridH/project.ora", "composite")
    save(folder / "results.json", records)
    seal(folder)
    print("VERIFIED", folder.name, verify(folder), flush=True)


def fill_cup(args):
    ref = evidence(args.guides, "02c-guides")
    source = load_png(args.base, "RGB")
    protect = load_png(args.protect, "L") if args.protect else None
    out = new_run("02c-cupfix")
    if protect:
        protect.save(out / "protect.png")
    rec = export_cup(out / "cup", source, ref, args.pose, protect)
    if args.native:
        native_stack(args.krita, out, "cup/project.ora", "cup")
    save(out / "reference.json", dict(source=ref.name, pose=args.pose))
    seal(out)
    print(out.name, verify(out), rec["decision"], rec["reason"])
    if rec["decision"] == "review":
        raise SystemExit(2)


def options(commands):
    p = commands.add_parser("audit-images")
    p.add_argument("--kind", required=True, choices=["paper", "cup"])
    p.add_argument("--paint", required=True, nargs="+")
    p.add_argument("--archive")
    p.set_defaults(run=analyze)
    q = commands.add_parser("fix-cup")
    q.add_argument("--guides", required=True)
    q.add_argument("--pose", required=True, choices=["H", "L"])
    q.add_argument("--base", type=Path, required=True)
    q.add_argument("--protect", type=Path)
    q.set_defaults(run=fill_cup)
    for parser in (p, q):
        parser.add_argument("--native", action="store_true")
        parser.add_argument(
            "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
        )
