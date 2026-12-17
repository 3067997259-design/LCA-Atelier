"""Run two real VAEs against a shared 512 px input using our own CPU-only ComfyUI."""

import json
import os
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import numpy as np
from PIL import Image

from .common import LOCAL, ROOT, TAOZI, digest, new_run, read, save, scoped, seal

SERVER = LOCAL / "comfy"
MODELS = ("taesd", "taesdxl")


def difference(base, other, allowed=None):
    if base.mode != other.mode or base.size != other.size:
        raise ValueError("Incompatible rasters")
    diff = np.abs(np.asarray(base, dtype=np.int16) - np.asarray(other, dtype=np.int16))
    if allowed is not None:
        diff = diff[~allowed]
    if not diff.size:
        raise ValueError("Empty comparison")
    delta = diff.max(axis=-1)
    return dict(
        pixels=delta.size,
        changed=int((delta != 0).sum()),
        max=int(delta.max()),
        mae=round(float(diff.mean()), 6),
        above_10=int((delta > 10).sum()),
    )


def graph(model):
    if model not in MODELS:
        raise ValueError("Unapproved model")
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": "source.png"}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": model}},
        "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["1", 0], "vae": ["2", 0]}},
        "4": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["2", 0]}},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": model}},
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("Expected a local response")


@contextmanager
def server(folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = build_opener(ProxyHandler({}), NoRedirect())

    def call(path, body=None):
        req = Request(
            f"http://127.0.0.1:{port}/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with client.open(req, timeout=12) as response:
            return json.loads(response.read(8_000_000))

    session = LOCAL / "sessions" / folder.name
    session.mkdir(parents=True)
    (session / "user").mkdir()
    (session / "worktmp").mkdir()
    (folder / "output").mkdir()
    cmd = [
        str(LOCAL / "comfy-env/Scripts/python.exe"),
        "-B",
        "-s",
        "-X",
        "utf8",
        "main.py",
        "--listen",
        "127.0.0.1",
        "--port",
        str(port),
        "--disable-auto-launch",
        "--cpu",
        "--offline",
        "--disable-all-custom-nodes",
        "--disable-metadata",
        "--disable-assets",
        "--input-directory",
        str(folder / "input"),
        "--output-directory",
        str(folder / "output"),
        "--temp-directory",
        str(session / "temp"),
        "--user-directory",
        str(session / "user"),
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in (
            "SYSTEMROOT",
            "WINDIR",
            "PATH",
            "USERPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "COMSPEC",
            "NUMBER_OF_PROCESSORS",
            "PROGRAMDATA",
            "LOCALAPPDATA",
            "APPDATA",
            "TEMP",
            "TMP",
            "PATHEXT",
        )
    }
    env.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HOME=str(session / "hf"),
        TEMP=str(session / "worktmp"),
        TMP=str(session / "worktmp"),
        OMP_NUM_THREADS="2",
        MKL_NUM_THREADS="2",
        PYTHONDONTWRITEBYTECODE="1",
    )
    logfile = session / "backend.log"
    with logfile.open("xb") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=SERVER,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            end = time.monotonic() + 120
            while True:
                if proc.poll() is not None or time.monotonic() > end:
                    raise RuntimeError("Backend did not start. See " + str(logfile))
                try:
                    stats = call("system_stats")["system"]
                    if (
                        Path(stats["argv"][stats["argv"].index("--input-directory") + 1])
                        != folder / "input"
                    ):
                        raise RuntimeError("Wrong backend")
                    break
                except OSError:
                    time.sleep(0.4)
            yield call, stats
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)


def execute(folder, model, call, timeout=180):
    workflow = graph(model)
    save(folder / (model + ".api.json"), workflow)
    start = time.monotonic()
    # Durable intent before submission. A network failure cannot authorize another POST.
    save(folder / (model + ".intent.json"), {"model": model, "auto_retries": 0})
    receipt = call("prompt", {"prompt": workflow})
    job = receipt["prompt_id"]
    save(folder / (model + ".accepted.json"), {"prompt_id": job})
    while time.monotonic() - start < timeout:
        info = call("history/" + job).get(job)
        if info:
            if not info["status"]["completed"]:
                raise RuntimeError("Execution rejected: " + model)
            result = info["outputs"]["5"]["images"][0]
            if result.get("type") != "output" or result.get("subfolder"):
                raise ValueError("Unrecognized output path")
            file = scoped(folder / "output", result["filename"])
            if not file.is_file():
                raise ValueError("Missing output bytes")
            return file, job, round(time.monotonic() - start, 3)
        time.sleep(0.25)
    raise TimeoutError("Unknown status. Do not resubmit.")


def baseline(args):
    lock = read(ROOT / "tools/source-lock.json")
    for name, h in lock.items():
        if name != "archive" and digest(SERVER / "models/vae_approx" / name) != h:
            raise ValueError("Encoder weights changed")
    folder = new_run("comfy")
    (folder / "input").mkdir()
    file = scoped(args.lca / TAOZI, "approved/desk-writing_calm.png")
    claim = next(
        a
        for a in read(args.lca / "art/retouch-round2-adopted.json")["assets"]
        if a["runtime"] == TAOZI + "/approved/" + file.name
    )
    if digest(file) != claim["sha256"].lower():
        raise ValueError("Unapproved image")
    with Image.open(file) as image:
        ref = image.convert("RGB").resize((512, 512), Image.Resampling.LANCZOS)
    ref.save(folder / "input/source.png")
    report = {
        "test": "encoder reconstruction only",
        "width": 512,
        "height": 512,
        "device": "cpu",
        "lca_source": digest(file),
        "input": digest(folder / "input/source.png"),
        "weights": lock,
        "cost_usd": 0,
        "remote_requests": 0,
        "peak_vram": None,
        "seed": None,
        "models": [],
    }
    with server(folder) as (call, stats):
        report["versions"] = {
            k: stats.get(k) for k in ("comfyui_version", "python_version", "pytorch_version")
        }
        from .recipes import PROFILES, compile_profile

        capabilities = {}
        for profile in PROFILES:
            workflow, _ = compile_profile(profile, 1729)
            for node in workflow.values():
                typ = node["class_type"]
                if typ not in capabilities:
                    capabilities[typ] = call("object_info/" + typ)[typ]["input"]["required"]
                required = capabilities[typ]
                missing = required.keys() - node["inputs"].keys()
                if missing:
                    raise RuntimeError("Missing ports for " + typ + ": " + str(missing))
                for key in ("type", "sampler_name", "scheduler", "weight_dtype"):
                    if key in node["inputs"] and key in required:
                        choices = required[key][0]
                        if isinstance(choices, list) and node["inputs"][key] not in choices:
                            raise ValueError("Unsupported node selection: " + key)
        report["checked_ports"] = {name: sorted(inputs) for name, inputs in capabilities.items()}
        for model in MODELS:
            output, job, seconds = execute(folder, model, call)
            with Image.open(output) as result:
                score = difference(ref, result.convert("RGB"))
            report["models"].append(
                dict(
                    model=model,
                    job=job,
                    seconds=seconds,
                    sha256=digest(output),
                    output=output.name,
                    difference=score,
                )
            )
    save(folder / "report.json", report)
    seal(folder)
    print(folder, report["models"])
    return folder
