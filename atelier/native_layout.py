"""Check ComfyUI's real box conversion on CPU. Never load a checkpoint or enqueue a sampler."""

import ctypes
import json
from pathlib import Path
import time

from .common import LOCAL, new_run, save, seal, verify, digest
from .geometry import audit
from .stress import bases, SEED
from .baseline import server
from .stage import sample
from .prompting import layout_nodes, expected_layout


def windows_free():
    data = (ctypes.c_uint64 * 8)()
    data[0] = 64
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
        raise RuntimeError("Memory check failed")
    return int(data[2] // 2**20), int(data[4] // 2**20)


def preview(call, folder, k, s):
    if not audit(s)["ok"]:
        raise ValueError("Fixture cannot be drawn")
    graph = layout_nodes(s)
    if [n["class_type"] for n in graph.values()] != [
        "CreateBoundingBoxes",
        "MOSSImageLayoutPrompt",
        "PreviewAny",
    ]:
        raise ValueError("Only layout and preview nodes permitted")
    start = time.monotonic()
    prefix = f"layout_{k:03d}"
    save(folder / (prefix + ".intent.json"), dict(graph=graph, retries=0))
    result = call("prompt", {"prompt": graph})
    job = result["prompt_id"]
    save(folder / (prefix + ".accepted.json"), dict(job=job))
    while time.monotonic() - start < 15:
        detail = call("history/" + job).get(job)
        if detail:
            if not detail["status"]["completed"]:
                raise RuntimeError("Rejected layout " + prefix)
            native = json.loads(detail["outputs"]["12"]["text"][0])
            expected = expected_layout(s)
            save(
                folder / (prefix + ".result.json"),
                dict(job=job, native=native, expected=expected),
            )
            return dict(
                index=k,
                job=job,
                canvas=s["canvas"],
                side=s["side"],
                matched=native == expected,
                labels=[item["label"] for item in native["items"]],
                s=round(time.monotonic() - start, 3),
            )
        time.sleep(0.05)
    raise TimeoutError("Unknown result; inspect accepted ID before any new run")


def check(args):
    if not args.execute:
        print("Prepared 130 preview-only requests. No backend started.")
        return
    if min(windows_free()) < 3400:
        raise RuntimeError("Insufficient room for an independent CPU worker")
    folder = new_run("02-native-layout")
    print(folder, flush=True)
    (folder / "input").mkdir()
    start = time.monotonic()
    jobs = []
    summary = dict(
        status="incomplete",
        generated_pictures=0,
        external_requests=0,
        seed=SEED,
        jobs=jobs,
        source_sha256=digest(Path(__file__)),
        native_sources={
            name: digest(LOCAL / "comfy/comfy_extras" / name)
            for name in (
                "nodes_bounding_boxes.py",
                "nodes_moss_image.py",
                "nodes_cond.py",
            )
        },
    )
    try:
        with server(folder) as (call, sys):
            summary.update(
                comfy=sys["comfyui_version"],
                startup_s=round(time.monotonic() - start, 3),
            )
            loader = call("object_info/ConditioningLoader")["ConditioningLoader"][
                "input"
            ]["required"]["conditioning_name"]
            summary["loader_format"] = (
                "legacy" if isinstance(loader[0], list) else str(loader[0])
            )
            for k, s in enumerate([sample(), sample("left"), *bases()]):
                if (
                    min(windows_free()) < 1400
                    or time.monotonic() - start > 165
                    or (folder / "STOP").exists()
                ):
                    raise RuntimeError("CPU memory, stop token or time limit")
                jobs.append(preview(call, folder, k, s))
                if (k + 1) % 32 == 0:
                    print("Verified", k + 1, "previews", flush=True)
        summary["correct"] = sum(j["matched"] for j in jobs)
        if summary["correct"] != 130 or any(
            j["labels"] != ["object", "object"] for j in jobs
        ):
            raise ValueError("Native layout differs from prediction")
        summary["status"] = "complete"
    except BaseException as e:
        summary.update(status="failed", error=str(e)[:400])
        raise
    finally:
        summary["total_s"] = round(time.monotonic() - start, 3)
        save(folder / "summary.json", summary)
        seal(folder)
        verify(folder)
    print(summary["correct"], "matched; no MOSS sampling", summary["total_s"])


def options(commands):
    p = commands.add_parser("check-layout-nodes")
    p.add_argument("--execute", action="store_true")
    p.set_defaults(run=check)
