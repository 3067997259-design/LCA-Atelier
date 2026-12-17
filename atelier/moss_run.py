"""Authorized offline MOSS bookmark jobs on Windows. No arbitrary workflow loading."""

import argparse
import csv
import ctypes as ct
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from urllib import request
from urllib.error import HTTPError

import psutil
import websocket
from PIL import Image

from .baseline import NoRedirect
from .common import ROOT, LOCAL, RUNS, digest, new_run, read, save, scoped, seal, verify
from .prompting import ARMS, SEEDS, plan, text_graph, image_graph, check_preview
from .recipes import MODELS, compile_profile

MIB = 1024**2


def check(value, reason):
    if not value:
        raise RuntimeError(reason)


def free_system():
    return shutil.disk_usage(os.environ["SYSTEMROOT"]).free / MIB


def verify_weights(encoding):
    lock = read(ROOT / "tools/moss-lock.json")
    _, info = compile_profile("moss", SEEDS[0])
    check(
        sorted(i["file"] for i in info["weights"])
        == sorted(i["file"] for i in lock["files"]),
        "Unexpected model set",
    )
    verified = []
    for f in lock["files"]:
        path = scoped(MODELS, f["file"])
        check(path.stat().st_size == f["bytes"], "Model size mismatch")
        if f["file"].startswith("text_encoders/") == encoding:
            check(digest(path) == f["sha256"], "Wrong model hash")
            verified.append(f["file"])
    return dict(lock=lock, verified=verified, template=info["template_sha"])


class Sampler:
    def __init__(self, out, *, system_reserve=700):
        self.out = out
        self.system_reserve = max(700, system_reserve)
        self.min_system_free = free_system()
        self.dev = ct.c_void_p()
        self.nv = ct.WinDLL("nvml.dll")
        check(
            self.nv.nvmlInit_v2() == 0
            and self.nv.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(self.dev)) == 0,
            "NVML startup",
        )
        self.stop = threading.Event()
        self.panic = threading.Event()
        self.rows = []
        self.proc = None
        self.label = "pre"
        self.t = time.perf_counter()
        self.thread = threading.Thread(target=self.measure, daemon=True)
        self.thread.start()

    def elapsed(self):
        return round(time.perf_counter() - self.t, 3)

    def workers(self):
        if self.proc is None or self.proc.poll() is not None:
            return []
        try:
            parent = psutil.Process(self.proc.pid)
            return [parent, *parent.children(recursive=True)]
        except psutil.Error:
            return []

    def release_idle_pages(self):
        """Request eviction of pageable mappings for our own isolated backend only."""
        kernel = ct.windll.kernel32
        kernel.OpenProcess.restype = ct.c_void_p
        for child in self.workers():
            try:
                if child.memory_info().rss < 2100 * MIB:
                    continue
                handle = kernel.OpenProcess(0x0100 | 0x0400, False, child.pid)
                if handle:
                    try:
                        if child.is_running() and ct.windll.psapi.EmptyWorkingSet(
                            ct.c_void_p(handle)
                        ):
                            self.evictions.append((self.label, self.elapsed()))
                    finally:
                        kernel.CloseHandle(ct.c_void_p(handle))
            except psutil.Error:
                pass

    def measure(self):
        last_trim = -30
        self.evictions = []
        mem = (ct.c_ulonglong * 3)()
        util = (ct.c_uint * 2)()
        with (self.out / "samples.csv").open("x", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                "elapsed_s job nvml_used_mib nvml_free_mib gpu_pct rss_mib private_mib available_mib commit_free_mib".split()
            )
            while not self.stop.is_set():
                rss = private = 0
                for p in self.workers():
                    try:
                        m = p.memory_info()
                        rss += m.rss
                        private += m.private
                    except psutil.Error:
                        pass
                ms = (ct.c_uint64 * 8)()
                ms[0] = 64
                check(
                    ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(ms)),
                    "Windows memory",
                )
                check(
                    self.nv.nvmlDeviceGetMemoryInfo(self.dev, ct.byref(mem)) == 0,
                    "GPU memory",
                )
                check(
                    self.nv.nvmlDeviceGetUtilizationRates(self.dev, ct.byref(util))
                    == 0,
                    "GPU usage",
                )

                def mb(x):
                    return round(x / MIB, 1)

                row = [
                    self.elapsed(),
                    self.label,
                    mb(mem[2]),
                    mb(mem[1]),
                    util[0],
                    mb(rss),
                    mb(private),
                    mb(ms[2]),
                    mb(ms[4]),
                ]
                self.rows.append(row)
                writer.writerow(row)
                f.flush()
                # One Qwen layer may transiently allocate and release a few hundred MiB.
                # Critical pressure stops at once. Moderate pressure must persist ~2s.
                sustained = len(self.rows) >= 7 and all(
                    r[8] < 650 or r[7] < 300 for r in self.rows[-7:]
                )
                self.min_system_free = min(self.min_system_free, free_system())
                if (
                    row[8] < 220
                    or row[7] < 185
                    or sustained
                    or self.min_system_free < self.system_reserve
                ):
                    self.panic.set()
                if row[7] < 1100 and row[5] > 2500 and row[0] - last_trim > 15:
                    last_trim = row[0]
                    self.release_idle_pages()
                self.stop.wait(0.28)

    def stats(self):
        r = [a for a in self.rows if a[1] == self.label]
        if not r:
            return {}
        return dict(
            samples=len(r),
            nvml_peak_mib=max(a[2] for a in r),
            gpu_card_peak_mib=round(max(a[2] for a in r) - 148, 1),
            rss_peak_mib=max(a[5] for a in r),
            private_peak_mib=max(a[6] for a in r),
            available_min_mib=min(a[7] for a in r),
            commit_free_min_mib=min(a[8] for a in r),
        )

    def end(self):
        self.label = "exit"
        workers = self.workers()
        for p in reversed(workers):
            try:
                p.terminate()
            except psutil.Error:
                pass
        _, left = psutil.wait_procs(workers, timeout=6)
        if self.proc:
            self.proc.wait(timeout=8)
        time.sleep(0.7)
        self.stop.set()
        self.thread.join(4)
        self.nv.nvmlShutdown()
        check(not left and not self.thread.is_alive(), "Worker still present")


@contextmanager
def backend(out, mon, info, args, cache, limit):
    sess = LOCAL / "sessions" / out.name
    for d in (sess / "user", sess / "worktmp", out / "input", out / "output"):
        d.mkdir(parents=True, exist_ok=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    host = "127.0.0.1:" + port
    client = request.build_opener(request.ProxyHandler({}), NoRedirect())

    def call(path, data=None):
        req = request.Request(
            "http://" + host + "/" + path,
            headers={"Content-Type": "application/json"},
            data=json.dumps(data).encode() if data is not None else None,
        )
        try:
            with client.open(req, timeout=12) as r:
                return json.loads(r.read(8_000_000))
        except HTTPError as err:
            raise RuntimeError(
                "Comfy HTTP %s " % err.code + err.read(1024).decode(errors="replace")
            ) from err

    opts = [
        "--fast-disk",
        "--vram-headroom",
        str(args.headroom),
        "--disable-cuda-graphs",
        "--disable-pinned-memory",
        "--async-offload",
        "1",
        "--use-pytorch-cross-attention",
        "--cache-classic",
    ]
    info["settings"] = opts.copy()
    if cache:
        config = sess / "paths.yaml"
        save(
            config,
            {
                "atelier": {
                    "embeddings": (cache / "output").as_posix(),
                    "is_default": True,
                }
            },
        )
        opts.extend(["--extra-model-paths-config", str(config)])
    cmd = [
        sys.executable,
        "-s",
        "-B",
        "-u",
        "-X",
        "utf8",
        "main.py",
        "--listen",
        "127.0.0.1",
        "--port",
        port,
        "--disable-auto-launch",
        "--offline",
        "--disable-all-custom-nodes",
        "--disable-metadata",
        "--disable-assets",
        "--input-directory",
        str(out / "input"),
        "--output-directory",
        str(out / "output"),
        "--temp-directory",
        str(sess / "temp"),
        "--user-directory",
        str(sess / "user"),
    ] + opts
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in "SYSTEMROOT WINDIR PATH USERPROFILE HOMEDRIVE HOMEPATH COMSPEC NUMBER_OF_PROCESSORS PROGRAMDATA LOCALAPPDATA APPDATA PATHEXT".split()
    }
    env.update(
        TEMP=str(sess / "worktmp"),
        TMP=str(sess / "worktmp"),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HOME=str(sess / "hf"),
        OMP_NUM_THREADS="4",
        MKL_NUM_THREADS="4",
        PYTHONDONTWRITEBYTECODE="1",
        TORCHINDUCTOR_CACHE_DIR=str(sess / "inductor"),
        CUDA_CACHE_PATH=str(sess / "cuda"),
    )

    def alive():
        check(
            mon.thread.is_alive() and not mon.panic.is_set(),
            "Memory guard or monitor failure",
        )
        check(mon.proc.poll() is None, "Local worker exited")
        check(time.monotonic() < limit, "Wall time limit")

    with (sess / "backend.log").open("xb") as log:
        mon.label = "startup"
        start = mon.elapsed()
        mon.proc = subprocess.Popen(
            cmd,
            cwd=LOCAL / "comfy",
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        while True:
            alive()
            check(mon.elapsed() - start < 420, "Startup timeout")
            try:
                data = call("system_stats")
                check(
                    str(out / "input") in data["system"]["argv"]
                    and data["devices"][0]["type"] == "cuda",
                    "Wrong backend",
                )
                break
            except OSError:
                time.sleep(0.3)
        info.update(
            startup_s=round(mon.elapsed() - start, 3),
            startup=mon.stats(),
            gpu=data["devices"][0]["name"],
            torch=data["system"]["pytorch_version"],
            comfy=data["system"]["comfyui_version"],
        )
        print("READY", info["startup_s"], info["gpu"], flush=True)
        cid = uuid.uuid4().hex
        ws = websocket.create_connection(
            "ws://" + host + "/ws?clientId=" + cid,
            timeout=2,
            suppress_origin=True,
            http_no_proxy=["127.0.0.1"],
        )
        try:
            yield call, ws, cid, alive
        finally:
            try:
                ws.close(timeout=1)
            except OSError:
                pass


def execute(api, mon, out, tag, graph):
    call, ws, cid, alive = api
    alive()
    mon.label = tag
    path = out / f"{tag}.api.json"
    save(path, graph)
    save(out / f"{tag}.intent.json", dict(job=tag, sha256=digest(path), retries=0))
    start = mon.elapsed()
    print("START", tag, start, flush=True)
    answer = call("prompt", dict(prompt=graph, client_id=cid))
    job = answer["prompt_id"]
    save(out / f"{tag}.accepted.json", answer)
    events = []
    try:
        while True:
            alive()
            check(mon.elapsed() - start < 1800, "Job timeout")
            try:
                msg = ws.recv()
                if not isinstance(msg, str):
                    continue
                event = json.loads(msg)
                typ = event["type"]
                v = event["data"]
                if v.get("prompt_id") != job:
                    continue
                if typ in (
                    "progress",
                    "executing",
                    "execution_cached",
                    "execution_start",
                    "execution_success",
                    "execution_error",
                    "execution_interrupted",
                ):
                    item = dict(
                        s=round(mon.elapsed() - start, 3),
                        event=typ,
                        node=v.get("node"),
                        value=v.get("value"),
                        cached=v.get("nodes"),
                    )
                    events.append(item)
                    if typ != "progress" or v["value"] % 5 == 0:
                        print(
                            tag, item["s"], typ, item["node"], item["value"], flush=True
                        )
                if typ in (
                    "execution_error",
                    "execution_interrupted",
                    "execution_success",
                ) or (typ == "executing" and v["node"] is None):
                    break
            except websocket.WebSocketTimeoutException:
                if call("history/" + job).get(job):
                    break
        for _ in range(60):
            rec = call("history/" + job).get(job)
            if rec:
                break
            time.sleep(0.1)
        duration = round(mon.elapsed() - start, 3)
        check(rec and rec["status"]["completed"], "Backend error or unknown result")
    finally:
        save(out / f"{tag}.events.json", events)
    return rec["outputs"], dict(tag=tag, job=job, elapsed_s=duration, **mon.stats())


def accept_text(arm, out, outputs, info):
    from safetensors import safe_open

    if arm in ("E", "R"):
        save(out / f"{arm}.native.json", outputs["12"])
        check_preview(arm, outputs)
    path = out / "output" / f"cond_{arm}_00001_.safetensors"
    with safe_open(path, framework="numpy") as f:
        data = {k: list(f.get_slice(k).get_shape()) for k in f.keys()}
        check(
            "conditioning" in data and len(data["conditioning"]) == 3,
            "Malformed conditioning",
        )
        info.update(shape=data)
    info.update(filename=path.name, sha256=digest(path), bytes=path.stat().st_size)


def accept_image(out, outputs, info):
    result = outputs["5"]["images"]
    check(
        len(result) == 1
        and result[0]["type"] == "output"
        and not result[0].get("subfolder"),
        "Unexpected image set",
    )
    path = scoped(out / "output", result[0]["filename"])
    with Image.open(path) as im:
        im.load()
        check(im.format == "PNG" and im.size == (1024, 1024), "Wrong image dimensions")
        info.update(extrema=im.getextrema())
    events = read(out / (info["tag"] + ".events.json"))
    nodes = {i["node"]: i["s"] for i in events if i["event"] == "executing"}
    steps = [
        i["value"] for i in events if i["node"] == "8" and i["event"] == "progress"
    ]
    check(steps == list(range(1, 26)), "Incomplete sampling trace")
    info.update(
        filename=path.name,
        sha256=digest(path),
        bytes=path.stat().st_size,
        pre_s=nodes["8"],
        sample_s=round(nodes["9"] - nodes["8"], 3),
        vae_s=round(nodes["5"] - nodes["9"], 3),
    )


def inputs(cache, arms):
    check(cache.parent == RUNS and "-02-encode-" in cache.name, "Not a local text run")
    verify(cache)
    check(read(cache / "plan.json") == plan(), "Cache plan differs")
    check(
        read(cache / "weights.json")["lock"] == read(ROOT / "tools/moss-lock.json"),
        "Weight version mismatch",
    )
    files = {}
    for code in ["N", *arms]:
        entry = read(cache / f"{code}.result.json")
        check(
            read(cache / f"{code}.api.json") == text_graph(code),
            "Condition graph changed",
        )
        path = scoped(cache / "output", entry["filename"])
        check(
            path.name == f"cond_{code}_00001_.safetensors"
            and digest(path) == entry["sha256"],
            "Cache file mismatch",
        )
        files[code] = path.name
    return files


def run(args):
    limit = time.monotonic() + args.minutes * 60
    check(1 <= args.minutes <= 120 and 0.6 <= args.headroom <= 4.5, "Invalid limits")
    check(
        free_system() > 1024 and shutil.disk_usage(ROOT).free > 512 * MIB,
        "Insufficient disk",
    )
    encode = args.command == "encode"
    check(
        len(set(args.arms)) == len(args.arms)
        and args.arms
        and all(a in ARMS for a in args.arms),
        "Invalid arm list",
    )
    if encode:
        check(not args.cache, "Encoding does not consume a cache")
        cache = None
        jobs = [(a, text_graph(a)) for a in ("N", *args.arms)]
        prior = {}
        if args.inherit:
            old = scoped(RUNS, args.inherit)
            check(
                old.parent == RUNS and "-02-encode-" in old.name,
                "Wrong prior encoding run",
            )
            verify(old)
            check(read(old / "plan.json") == plan(), "Prior plan mismatch")
            check(
                read(old / "weights.json")["lock"]
                == read(ROOT / "tools/moss-lock.json"),
                "Weights changed",
            )
            for tag, g in jobs:
                if (old / f"{tag}.result.json").is_file():
                    entry = read(old / f"{tag}.result.json")
                    oldpath = scoped(old / "output", entry["filename"])
                    check(
                        read(old / f"{tag}.api.json") == g
                        and oldpath.name == f"cond_{tag}_00001_.safetensors"
                        and digest(oldpath) == entry["sha256"],
                        "Incompatible prior cache",
                    )
                    prior[tag] = (oldpath, entry)
            jobs = [j for j in jobs if j[0] not in prior]
    else:
        check(args.cache, "Missing local encoding run")
        cache = scoped(RUNS, args.cache)
        files = inputs(cache, args.arms)
        seeds = [args.seed] if args.seed else SEEDS
        jobs = [
            (f"{a}_{seed}", image_graph(a, seed, files))
            for a in args.arms
            for seed in seeds
        ]
    if not args.execute:
        print([j[0] for j in jobs], "prepared, no backend")
        return
    out = new_run("02-" + args.command)
    print("RUN", out, flush=True)
    save(out / "plan.json", plan())
    save(out / "weights.json", verify_weights(encode))
    info = dict(
        status="incomplete",
        jobs=[j[0] for j in jobs],
        results=[],
        cache=cache.name if cache else None,
        budget_minutes=args.minutes,
        cost_usd=0,
        remote_requests=0,
        automatic_retries=0,
        source={
            p: digest(ROOT / p)
            for p in (
                "atelier/moss_run.py",
                "atelier/stage.py",
                "atelier/prompting.py",
                "docs/02-protocol.md",
            )
        },
    )
    mon = Sampler(out)
    try:
        time.sleep(0.7)
        info["pre"] = mon.stats()
        if not encode:
            # Keep one fixed setting per paint session. A busy Windows system can
            # commit system memory when the graphics driver allocates VRAM.
            info["requested_headroom"] = args.headroom
            spare = info["pre"]["commit_free_min_mib"]
            floor = round(min(4.05, 1.8 + max(0, 6350 - spare) / 1024), 2)
            args.headroom = max(args.headroom, floor)
            print("HEADROOM", args.headroom, "START_COMMIT_FREE", spare, flush=True)
        with backend(out, mon, info, args, cache, limit) as api:
            if encode and prior:
                info["inherited"] = dict(run=old.name, entries=list(prior))
                for tag, (path, entry) in prior.items():
                    shutil.copyfile(path, out / "output" / path.name)
                    save(out / f"{tag}.result.json", {**entry, "source_run": old.name})
                    save(out / f"{tag}.api.json", text_graph(tag))
                    if tag in ("E", "R"):
                        save(
                            out / f"{tag}.native.json", read(old / f"{tag}.native.json")
                        )
            call = api[0]
            if not encode:
                spec = call("object_info/ConditioningLoader")["ConditioningLoader"][
                    "input"
                ]["required"]["conditioning_name"]
                available = (
                    spec[0]
                    if isinstance(spec[0], list)
                    else spec[1].get("options", [])
                    if len(spec) > 1 and isinstance(spec[1], dict)
                    else []
                )
                info["loader_probe"] = dict(
                    type="legacy" if isinstance(spec[0], list) else str(spec[0]),
                    count=len(available),
                    listed=all(f in available for f in files.values()),
                )
                # Inputs have already been verified by hash. Comfy validates the actual graph.
                print("loader", info["loader_probe"], flush=True)
            for tag, graph in jobs:
                if (out / "STOP").exists() or limit - time.monotonic() < (
                    15 if encode else 295
                ):
                    info["status"] = "stopped-before-next"
                    break
                # Check spare memory before the first allocation instead of racing a busy desktop.
                mon.label = "gate_" + tag
                required = (
                    (3040 if not info["results"] else 1250)
                    if encode
                    else (
                        2700 + max(0, 3.5 - args.headroom) * 1024
                        if not info["results"]
                        else 1750
                    )
                )
                while mon.rows[-1][8] < required or mon.rows[-1][7] < 1340:
                    api[3]()
                    if mon.rows[-1][7] < 1340 and mon.rows[-1][5] > 2600:
                        mon.release_idle_pages()
                    if (out / "STOP").exists():
                        break
                    time.sleep(2)
                if (out / "STOP").exists() or limit - time.monotonic() < (
                    15 if encode else 295
                ):
                    info["status"] = "stopped-before-next"
                    break
                outputs, r = execute(api, mon, out, tag, graph)
                if encode:
                    accept_text(tag, out, outputs, r)
                else:
                    accept_image(out, outputs, r)
                save(out / f"{tag}.result.json", r)
                info["results"].append(r)
                print("OK", tag, r["elapsed_s"], r.get("sample_s"), flush=True)
            else:
                info["status"] = "complete"
    except BaseException as e:
        info.update(status="failed", error=type(e).__name__ + " " + str(e)[:1200])
        raise
    finally:
        mon.end()
        info["end"] = mon.stats()
        info["page_releases"] = mon.evictions
        info["total_s"] = mon.elapsed()
        save(out / "summary.json", info)
        seal(out)
        verify(out)
        print("CLOSED", info["status"], out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["encode", "paint"])
    p.add_argument("--execute", action="store_true")
    p.add_argument("--cache", help="Name of an existing local encoding run")
    p.add_argument(
        "--inherit", help="Copy validated completed encodings from a prior attempt"
    )
    p.add_argument("--arms", default="".join(ARMS))
    p.add_argument("--seed", type=int, choices=SEEDS)
    p.add_argument("--headroom", type=float, default=1.65)
    p.add_argument("--minutes", type=float, default=30)
    run(p.parse_args())
