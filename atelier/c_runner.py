"""Explicit, fixed back-end for the single-machine Atelier depth study."""

import argparse
import os
import shutil
import time
import re
from pathlib import Path

from .common import RUNS, ROOT, scoped, digest, read, save, seal, verify, new_run
from .recipes import MODELS
from .moss_run import (
    verify_weights,
    Sampler,
    backend,
    execute,
    accept_text,
    accept_image,
    check,
    free_system,
    inputs,
    MIB,
)
from .experiments_c import (
    register,
    encode_graph,
    check_caption,
    RECIPE,
    CODES,
    files_for,
    paint_graph,
    SEEDS,
)
from .prompting import text_graph


def certified(name, kind):
    if not isinstance(name, str) or not re.fullmatch(
        r"[0-9]{8}T[0-9]{6}Z-" + re.escape(kind) + r"-[0-9a-f]{10}", name
    ):
        raise ValueError("Expected a local sealed " + kind)
    p = scoped(RUNS, name)
    check(p.parent == RUNS, "Invalid folder")
    verify(p)
    return p


def frozen(cache, code):
    r = read(cache / f"{code}.result.json")
    g = read(cache / f"{code}.api.json")
    check(
        g == (text_graph(code) if code == "N" else encode_graph(code)),
        "Different encoding recipe",
    )
    check(
        r["filename"] == "cond_" + code + "_00001_.safetensors", "Unexpected filename"
    )
    p = scoped(cache / "output", r["filename"])
    check(
        digest(p) == r["sha256"] and p.stat().st_size == r["bytes"], "Damaged embedding"
    )
    if code in ("U", "V", "T"):
        check_caption(code, {"12": read(cache / f"{code}.native.json")})
    return p, r


def ready(cache):
    check(
        read(cache / "weights.json")["lock"] == read(ROOT / "tools/moss-lock.json"),
        "Wrong weights",
    )
    check(read(cache / "plan.json") == register(), "Unexpected cache plan")


def prepare(args):
    check(1 <= args.minutes <= 215 and 1.5 <= args.headroom <= 4.5, "Limits")
    cache = prior = guide = None
    inherited = {}
    if args.action == "encode":
        check(not args.jobs and not args.guides, "No image options while encoding")
        prev = certified(args.cache, "02-encode")
        inputs(prev, [])
        inherited["N"] = (prev, *frozen(prev, "N"))
        if args.inherit:
            prior = certified(args.inherit, "02c-encode")
            ready(prior)
            for code in CODES:
                if (prior / f"{code}.result.json").exists():
                    inherited[code] = (prior, *frozen(prior, code))
        jobs = [(code, encode_graph(code)) for code in CODES if code not in inherited]
    else:
        check(not args.inherit and args.jobs is not None, "Require explicit jobs")
        cache = certified(args.cache, "02c-encode")
        ready(cache)
        jobs = []
        frozen(cache, "N")
        if args.guides:
            guide = certified(args.guides, "02c-guides")
        for key in args.jobs:
            arm, seed = key.split("_")
            check(arm in RECIPE and seed in [str(x) for x in SEEDS], "Unknown job")
            frozen(cache, RECIPE[arm][1])
            for name in files_for(arm):
                check(guide and (guide / name).is_file(), "Missing guide")
            jobs.append((key, paint_graph(arm, int(seed))))
    check(
        0 < len(jobs) <= 45 and len(set(k for k, _ in jobs)) == len(jobs),
        "Missing or repeated job",
    )
    return jobs, cache, guide, inherited


def main(args):
    limit = time.monotonic() + 60 * args.minutes
    jobs, cache, guide, inherited = prepare(args)
    print("QUEUE", [x for x, _ in jobs], flush=True)
    if not args.execute:
        return
    encode = args.action == "encode"
    # Work files, model cache, temporary files and outputs live on the project volume.
    # On a separate disk with precomputed embeddings, budget real RAM/commit as well.
    # Keep a larger live system reserve than the earlier single-volume 700 MiB guard.
    project_mib = shutil.disk_usage(ROOT).free / MIB
    split = ROOT.resolve().drive.lower() != Path(os.environ["SYSTEMROOT"]).drive.lower()
    isolated = split and not encode and args.headroom >= 4 and project_mib > 4096
    system_mib = free_system()
    check(system_mib > 1500 and project_mib > 1800, "Disk")
    control = None
    if any("18" in g for _, g in jobs):
        control = read(ROOT / "tools/control-lock.json")
        check(
            control["file"] == "loras/moss_image_color_depth_control.safetensors"
            and digest(scoped(MODELS, control["file"])) == control["sha256"],
            "Control hash",
        )
    out = new_run("02c-" + args.action)
    print("RUN", out, flush=True)
    save(out / "plan.json", register())
    sources = [
        "atelier/experiments_c.py",
        "atelier/c_runner.py",
        "atelier/moss_run.py",
        "atelier/prompting.py",
        "atelier/recipes.py",
        "docs/02c-protocol.md",
    ]
    source = out / "sources"
    source.mkdir()
    for name in sources:
        shutil.copyfile(ROOT / name, source / Path(name).name)
    save(out / "weights.json", verify_weights(encode))
    info = dict(
        status="incomplete",
        jobs=[k for k, _ in jobs],
        results=[],
        inherited={k: v[0].name for k, v in inherited.items()},
        cache=cache.name if cache else None,
        guides=guide.name if guide else None,
        control=control,
        budget_minutes=args.minutes,
        cost_usd=0,
        remote_requests=0,
        automatic_retries=0,
        source={k: digest(ROOT / k) for k in sources},
    )
    mon = Sampler(out, system_reserve=1280 if isolated else 700)
    try:
        time.sleep(0.9)
        info["pre"] = mon.stats()
        info["space"] = dict(
            split=split,
            project_mib=project_mib,
            system_mib=system_mib,
            reserve_mib=mon.system_reserve,
        )
        if isolated and free_system() < 1800:
            check(
                info["pre"]["commit_free_min_mib"] > 6900
                and info["pre"]["available_min_mib"] > 4600,
                "Insufficient slack",
            )
        if not encode:
            info["requested_headroom"] = args.headroom
            args.headroom = max(
                args.headroom,
                round(
                    min(
                        4.15,
                        1.85 + max(0, 6900 - info["pre"]["commit_free_min_mib"]) / 1024,
                    ),
                    2,
                ),
            )
        print("HEADROOM", args.headroom, info["pre"], flush=True)
        with backend(out, mon, info, args, cache, limit) as api:
            for code, (src, p, r) in inherited.items():
                shutil.copyfile(p, out / "output" / p.name)
                save(out / f"{code}.result.json", dict(r, source_run=src.name))
                for ext in ("api", "native"):
                    n = f"{code}.{ext}.json"
                    if (src / n).exists():
                        shutil.copyfile(src / n, out / n)
            if not encode:
                needed = {n for key, g in jobs for n in files_for(key.split("_")[0])}
                for n in sorted(needed):
                    shutil.copyfile(guide / n, out / "input" / n)
                classes = {n["class_type"] for _, g in jobs for n in g.values()}
                spec = {
                    k: api[0]("object_info/" + k)[k]["input"] for k in sorted(classes)
                }
                save(out / "native-ports.json", spec)
                for key, g in jobs:
                    for n in g.values():
                        check(
                            set(spec[n["class_type"]]["required"]) <= set(n["inputs"]),
                            "Missing node port " + n["class_type"],
                        )
            for key, g in jobs:
                if (out / "STOP").exists() or limit - time.monotonic() < (
                    90 if encode else 320
                ):
                    info["status"] = "stopped-before-next"
                    break
                mon.label = "gate_" + key
                threshold = (
                    (3850 if encode else 4650)
                    if not info["results"]
                    else (1600 if encode else 1820)
                )
                while mon.rows[-1][8] < threshold or mon.rows[-1][7] < 1280:
                    api[3]()
                    if (out / "STOP").exists() or limit - time.monotonic() < (
                        90 if encode else 320
                    ):
                        break
                    if mon.rows[-1][7] < 1280 and mon.rows[-1][5] > 2600:
                        mon.release_idle_pages()
                    time.sleep(1.5)
                if (out / "STOP").exists() or limit - time.monotonic() < (
                    90 if encode else 320
                ):
                    info["status"] = "stopped-before-next"
                    break
                outputs, r = execute(api, mon, out, key, g)
                if encode:
                    check_caption(key, outputs)
                    if key in ("U", "V", "T"):
                        save(out / f"{key}.native.json", outputs["12"])
                    accept_text(key, out, outputs, r)
                else:
                    accept_image(out, outputs, r)
                    check(
                        r["filename"] == "c_" + key + "_00001_.png",
                        "Unexpected output name",
                    )
                save(out / f"{key}.result.json", r)
                info["results"].append(r)
                print("OK", key, r["elapsed_s"], flush=True)
            else:
                info["status"] = "complete"
    except BaseException as e:
        info.update(status="failed", error=type(e).__name__ + " " + str(e)[:950])
        raise
    finally:
        mon.end()
        info.update(
            total_s=mon.elapsed(),
            end=mon.stats(),
            page_releases=mon.evictions,
            min_system_free_mib=round(mon.min_system_free, 1),
        )
        save(out / "summary.json", info)
        seal(out)
        print("CLOSED", info["status"], out, verify(out), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["encode", "paint"])
    p.add_argument("--cache", required=True)
    p.add_argument("--inherit")
    p.add_argument("--guides")
    p.add_argument("--jobs", nargs="+")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--headroom", type=float, default=1.85)
    p.add_argument("--minutes", type=float, default=30)
    main(p.parse_args())
