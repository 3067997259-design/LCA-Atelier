"""Compare the actual tiled VAE-only path against the same inputs sent to a sampler.
No denoiser, text encoder, LoRA, downloaded media or arbitrary workflow.
"""

import argparse
from time import monotonic, sleep
from PIL import Image
from .common import ROOT, new_run, read, save, seal, verify, digest
from .recipes import MODELS
from .c_codec import ARMS, graph_for
from .c_runner import certified as evidence
from .moss_run import check as need
from .moss_run import Sampler, backend, execute, free_system
import shutil


def run(args):
    need(
        len(args.arms) == len(set(args.arms)) and set(args.arms) <= set(ARMS),
        "Invalid selection",
    )
    need(2 <= args.minutes <= 12 and args.headroom == 4.05, "Calibration bounds")
    plans = {k: graph_for(k) for k in args.arms}
    if not args.execute:
        print("Prepared. No diffusion or VAE jobs launched.", list(plans))
        return
    stop = monotonic() + args.minutes * 60
    paper = evidence(args.paper, "02c-guides")
    cup = evidence(args.cup, "02c-guides")
    need(free_system() > 1400, "Not enough system space")
    lock = read(ROOT / "tools/moss-lock.json")
    v = next(f for f in lock["files"] if f["file"].startswith("vae/"))
    need(digest(MODELS / v["file"]) == v["sha256"], "Unverified VAE")
    p = new_run("02c-codec")
    print("BEGIN", p, flush=True)
    meta = {
        "results": [],
        "jobs": list(plans),
        "vae": v,
        "status": "incomplete",
        "paper": paper.name,
        "code_sha": digest(__file__),
        "graph_sha": digest(ROOT / "atelier" / "c_codec.py"),
        "cup": cup.name,
    }
    mon = Sampler(p)
    try:
        sleep(1.0)
        while mon.rows[-1][8] < 4260 or mon.rows[-1][7] < 2300:
            need(
                mon.thread.is_alive()
                and not mon.panic.is_set()
                and monotonic() + 110 < stop,
                "No spare commit to run the VAE",
            )
            sleep(2.0)
        with backend(p, mon, meta, args, None, stop) as api:
            for arm, g in plans.items():
                if stop - monotonic() < 40 or (p / "STOP").exists():
                    break
                filename = g["15"]["inputs"]["image"]
                source = (cup if arm.startswith("form") else paper) / filename
                shutil.copyfile(source, p / "input" / filename)
                outputs, row = execute(api, mon, p, arm, g)
                name = outputs["5"]["images"][0]["filename"]
                need(name == "vaeOnly_" + arm + "_00001_.png", "Wrong output")
                target = p / "output" / name
                with Image.open(target) as im:
                    need(
                        im.size == (1024, 1024) and im.format == "PNG",
                        "Wrong dimensions",
                    )
                    im.verify()
                row.update(sha256=digest(target), filename=name, source=digest(source))
                save(p / (arm + ".result.json"), row)
                meta["results"].append(row)
                print("OK", arm, row["elapsed_s"], flush=True)
            else:
                meta["status"] = "complete"
    except Exception as e:
        meta.update(status="failed", error=type(e).__name__ + " " + str(e)[:400])
        raise
    finally:
        mon.end()
        meta["total_s"] = mon.elapsed()
        save(p / "summary.json", meta)
        seal(p)
        print(p.name, verify(p), meta["status"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--paper", required=True)
    parser.add_argument("--cup", required=True)
    parser.add_argument("--minutes", type=float, default=6.0)
    parser.add_argument("--headroom", type=float, default=4.05)
    parser.add_argument("--arms", nargs="+", default=list(ARMS))
    parser.add_argument("--execute", action="store_true")
    run(parser.parse_args())
