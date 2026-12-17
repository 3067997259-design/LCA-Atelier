"""Single offline appearance study. Fixed local text only. No character input, training, or adoption."""

import argparse
import time
import shutil
from types import SimpleNamespace
from ..common import new_run, save, seal, verify, digest, ROOT, read
from ..moss_run import (
    verify_weights,
    Sampler,
    backend,
    execute,
    accept_image,
    accept_text,
    check,
    free_system,
    MIB,
)
from ..prompting import text_graph, image_graph

PROMPTS = {
    "A": (
        "One close-up anime drawing study of a young adult woman gently pinching a single fine lock of her own pale beige blonde hair between the thumb and index finger of one raised hand. The other three fingers curl loosely. Only the hand, flowing lock and sleeve cuff are in frame. Long loose ivory cotton bishop sleeve, a narrow gathered frill around the wrist, the cloth bunches under gravity, soft pale lavender shadows. Soft diffuse daylight from the upper left. Delicate warm grey pencil lines with tapered ends, sparse linework, translucent low saturation watercolor and flat cel colors on warm white paper. Japanese illustration. A single detail study."
    ),
    "N": "text, title, watermark, multiple views, diagram, jewelry, extra fingers, extra hands, photorealistic, hard black contour, neon colors",
}


def condition(tag):
    g = text_graph(tag)
    g["6"]["inputs"]["text"] = PROMPTS[tag]
    return g


def job(mode, cache):
    check(mode in ["encode", "paint"], "Unknown stage")
    encode = mode == "encode"
    check(free_system() > 1536 and shutil.disk_usage(ROOT).free > 4096 * MIB, "Disk")
    key = "02d1-" + mode
    if encode:
        jobs = [(t, condition(t)) for t in ("A", "N")]
    else:
        verify(cache)
        check(
            read(cache / "weights.json")["lock"] == read(ROOT / "tools/moss-lock.json"),
            "Weights changed",
        )
        files = {}
        for t in ("A", "N"):
            r = read(cache / (t + ".result.json"))
            check(read(cache / (t + ".api.json")) == condition(t), "Encoding changed")
            filename = f"cond_{t}_00001_.safetensors"
            check(
                r["filename"] == filename
                and digest(cache / "output" / filename) == r["sha256"],
                "Conditioning invalid",
            )
            files[t] = filename
        graph = image_graph("A", 1729, files)
        graph["5"]["inputs"]["filename_prefix"] = "cloth_pin_1729"
        jobs = [("cloth_1729", graph)]
    out = new_run(key)
    print("TRIAL", out.name, flush=True)
    save(out / "weights.json", verify_weights(encode))
    info = dict(
        status="incomplete",
        remote_requests=0,
        automatic_retries=0,
        results=[],
        study="Only a textile and gesture suggestion. Do not register as identity.",
        script=digest(__file__),
        input=cache.name if cache else None,
    )
    mon = Sampler(out)
    try:
        time.sleep(1)
        info["pre"] = mon.stats()
        print("Margin", info["pre"], flush=True)
        check(
            info["pre"]["commit_free_min_mib"] > 6850
            and info["pre"]["available_min_mib"] > 5100
            and info["pre"]["nvml_peak_mib"] < 1200,
            "Other load",
        )
        with backend(
            out, mon, info, SimpleNamespace(headroom=4.5), cache, time.monotonic() + 860
        ) as api:
            for tag, g in jobs:
                check(not (out / "STOP").exists(), "Stopped")
                check(
                    mon.rows[-1][8] > (1400 if info["results"] else 3040)
                    and mon.rows[-1][7] > 1340,
                    "Not enough headroom",
                )
                outputs, r = execute(api, mon, out, tag, g)
                if encode:
                    accept_text(tag, out, outputs, r)
                else:
                    accept_image(out, outputs, r)
                save(out / (tag + ".result.json"), r)
                info["results"].append(r)
                print("OK", tag, r["elapsed_s"], flush=True)
            info["status"] = "complete"
    except BaseException as e:
        info.update(status="failed", error=type(e).__name__ + " " + str(e)[:450])
        raise
    finally:
        mon.end()
        info.update(total_s=mon.elapsed(), page_releases=mon.evictions)
        save(out / "summary.json", info)
        seal(out)
        verify(out)
        print("CLOSED", out.name, info["status"], flush=True)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    if ap.parse_args().execute:
        enc = job("encode", None)
        time.sleep(4)
        job("paint", enc)
    else:
        print(PROMPTS)
