"""Local, serial Krita round-trip on five *copies* of existing trial ORAs.

All editor I/O uses the trial's own workspace and a separate temporary
profile. The editor is never invoked against an existing window. The returned
archives are diagnostic interchange files, not replacements for the SHA-bound
project inputs. This module is run with the local psutil environment.
"""

import argparse
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import time
from zipfile import ZipFile, ZIP_STORED

import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .session import WORK, LOCAL, MIB, check, read, save, seal, digest, scoped, utc, gates, line

EXECUTABLE = Path("D:/Krita (x64)/bin/krita.exe")
PAINTINGS = {
    "03-acting": "cast-01/A2-Q1-2718/acting.ora",
    "01-wash": "matte-03/wash.ora",
    "02-front": "colours-01/A2-Q1-2718/colours.ora",
    "04-think": "inlay-13/think-mid.ora",
    "05-release": "grip-04/unpinch.ora",
}


def fingerprint(img):
    return hashlib.sha256(img.convert("RGBA").tobytes()).hexdigest()


def divergence(first, second):
    check(first.size == second.size, "Different dimensions")
    a = np.asarray(first.convert("RGBA"))
    b = np.asarray(second.convert("RGBA"))
    diff = np.abs(a.astype(np.int16) - b).max(axis=2)
    invisible = (a[:, :, 3] == 0) & (b[:, :, 3] == 0)
    return dict(
        changed=int((diff > 0).sum()),
        peak=int(diff.max()),
        over_2=int((diff > 2).sum()),
        over_8=int((diff > 8).sum()),
        hidden=int(((diff > 0) & invisible).sum()),
    )


def placed(size, layer):
    out = Image.new("RGBA", size)
    out.paste(layer.image, (layer.x, layer.y))
    return out


def exposures(name, origin, stack):
    keys = {x.name for x in stack}
    if name == "03-acting":
        plans = read(origin.parent / "cast.json")["steps"]
        for cue, row in plans.items():
            yield cue, {"parent", *row["layers"]}, row["rendered"]
    elif name == "02-front":
        info = read(origin.parent / "project.json")
        for cue, row in info["selections"].items():
            used = {"parent", *row["gesture"]}
            if row["pigment"]:
                used.add(row["pigment"])
            yield cue, used, info["named"][cue]["iris"]
    elif name == "05-release":
        info = read(origin.parent / "report.json")["exposures"]
        for state in ("push", "loose", "open", "free"):
            used = {n for n in keys if info["states"].get(n, state) == state}
            with Image.open(origin.with_name(state + ".png")) as img:
                expected = fingerprint(img)
            yield state, used, expected


def hidden_frames(name, origin, size, old, new):
    rows = {}
    for label, active, expected in exposures(name, origin, old):
        check(active <= {x.name for x in old}, "Unrecognized exposure")

        def switch(layers):
            return render(size, [replace(u, visible=u.name in active) for u in layers])

        a = switch(old)
        b = switch(new)
        check(fingerprint(a) == expected, "Source replay failed " + name + " " + label)
        rows[label] = dict(reference=expected, reloaded=fingerprint(b), **divergence(a, b))
    return rows


def env_for(home):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMDATA",
            "COMSPEC",
            "PATHEXT",
            "NUMBER_OF_PROCESSORS",
        }
    }
    for k in (
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "TMP",
        "TEMP",
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
    ):
        p = home / k
        p.mkdir(parents=True, exist_ok=True)
        env[k] = str(p)
    env.update(QT_QPA_PLATFORM="windows", QT_OPENGL="software", OMP_NUM_THREADS="1")
    return env


def export(origin, dest, profile, out):
    import psutil

    check(not dest.exists() and origin.is_file(), "Output must be new")
    check(not (WORK / "END").exists() and not (WORK / "STOP").exists(), "Closed session")
    check(
        not any(p.info["name"] == "krita.exe" for p in psutil.process_iter(["name"])),
        "Editor already running",
    )
    b = gates()
    # Only lightweight single-document format conversion. No inference or GPU.
    check(min(b["commit_KiB"], b["ram_KiB"]) >= 2048 * 1024 and b["D_MiB"] > 2048, "No room for read-back")
    cmd = [str(EXECUTABLE), str(origin), "--nosplash", "--export", "--export-filename", str(dest)]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    log = out / (dest.name + ".log")
    t = time.monotonic()
    peak = 0
    minimum = b["commit_KiB"]
    with log.open("xb") as f:
        pr = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=subprocess.STDOUT,
            cwd=profile,
            env=env_for(profile),
            startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        line(
            out / "cli.jsonl",
            dict(event="start", input=origin.name, output=dest.name, pid=pr.pid, before=b),
        )
        try:
            proc = psutil.Process(pr.pid)
            while pr.poll() is None:
                a = gates()
                minimum = min(minimum, a["commit_KiB"])
                try:
                    peak = max(peak, proc.memory_info().rss)
                except psutil.NoSuchProcess:
                    break
                check(min(a["commit_KiB"], a["ram_KiB"]) > 1100 * 1024, "Low memory during export")
                check(
                    not (WORK / "STOP").exists() and time.monotonic() - t < 150,
                    "Stopped or exceeded CLI limit",
                )
                time.sleep(0.2)
        finally:
            if pr.poll() is None:
                pr.terminate()
            code = pr.wait(timeout=10)
            result = line(
                out / "cli.jsonl",
                dict(
                    event="exit",
                    output=dest.name,
                    pid=pr.pid,
                    exit=code,
                    peak_rss_mib=peak / MIB,
                    minimum_commit_KiB=minimum,
                    elapsed=time.monotonic() - t,
                ),
            )
    check(code == 0 and dest.is_file(), "Native export failed: " + dest.name)
    return result


def metrics(name, origin, kra, ora, png):
    size, old = read_ora(origin)
    actual, new = read_ora(ora)
    check(size == actual and len(old) == len(new), "Native stack size mismatch")
    source = render(size, old)
    restored = render(size, new)
    with Image.open(png) as via_krita:
        native = divergence(source, via_krita)
    with ZipFile(kra) as z:
        check(z.testzip() is None and z.read("mimetype") == b"application/x-krita", "Bad KRA")
        with z.open("mergedimage.png") as stream, Image.open(stream) as preview:
            embedded = divergence(source, preview)
    detail = []
    for a, b in zip(old, new, strict=True):
        before = placed(size, a)
        after = placed(size, b)
        result = divergence(before, after)
        detail.append(
            dict(
                name=a.name,
                new=b.name,
                visible=a.visible,
                metadata=(a.name, a.opacity, a.visible) == (b.name, b.opacity, b.visible),
                prior=[a.x, a.y, *a.image.size],
                after=[b.x, b.y, *b.image.size],
                **result,
            )
        )
    return dict(
        at=utc(),
        origin=origin.relative_to(WORK).as_posix(),
        files=dict(source=digest(origin), kra=digest(kra), ora=digest(ora), png=digest(png)),
        dimensions=size,
        application=native,
        embedded=embedded,
        recomposed=divergence(source, restored),
        layers=detail,
        exposures=hidden_frames(name, origin, size, old, new),
    )


def run(group, key):
    t0 = time.monotonic()
    folder = scoped(WORK / "native", group)
    home = scoped(LOCAL / "krita", WORK.name + "-" + group)
    folder.mkdir(exist_ok=True, parents=True)
    home.mkdir(exist_ok=True, parents=True)
    out = scoped(folder, key)
    out.mkdir()
    profile = scoped(home, key)
    profile.mkdir()
    src = scoped(WORK / "exploration", PAINTINGS[key])
    info = read(src.with_suffix(".ora.json"))
    check(digest(src) == info["file_sha256"], "Not original source")
    own = profile / (key + "-input.ora")
    shutil.copyfile(src, own)
    kra = out / (key + ".kra")
    test = profile / (key + "-return.ora")
    preview = profile / (key + ".png")
    for a, b in [(own, kra), (kra, test), (kra, preview)]:
        # Keep the first disposable profile for this run; Krita expands its
        # own resource bundle there on first use. Other inputs stay separate.
        common = home / "03-acting"
        export(a, b, common if common.is_dir() else profile, out)
    check(digest(src) == digest(own) == info["file_sha256"], "Input changed")
    with ZipFile(out / "readback.zip", "x", compression=ZIP_STORED) as z:
        for p in (test, preview):
            z.write(p, p.name)
    result = metrics(key, src, kra, test, preview)
    result["seconds"] = time.monotonic() - t0
    save(out / "result.json", result)
    seal(out)
    print(
        key,
        "layers",
        len(result["layers"]),
        "visible layer changes",
        sum(p["changed"] - p["hidden"] for p in result["layers"]),
        "native",
        result["application"],
        "reloaded",
        result["recomposed"],
        "exposures",
        len(result["exposures"]),
        flush=True,
    )


def receipt(group):
    import json
    from .closeout import disposition

    folder = scoped(WORK / "native", group)
    home = scoped(LOCAL / "krita", WORK.name + "-" + group)
    data = {}
    workers = []
    for key in PAINTINGS:
        p = folder / key
        verify(p)
        item = read(p / "result.json")
        check(digest(WORK / item["origin"]) == item["files"]["source"], "Input changed")
        check(digest(p / (key + ".kra")) == item["files"]["kra"], "Native file changed")
        log = [json.loads(row) for row in (p / "cli.jsonl").read_text(encoding="utf8").splitlines()]
        check(len(log) == 6, "Incomplete export log")
        for a, b in zip(log[::2], log[1::2], strict=True):
            check(
                a["event"] == "start"
                and b["event"] == "exit"
                and a["pid"] == b["pid"]
                and a["output"] == b["output"]
                and b["exit"] == 0,
                "Missing receipt",
            )
            workers.append(dict(job=key, **b, proof=disposition(b["pid"], b["stamp"])))
        layers = item["layers"]
        data[key] = dict(
            layers=len(layers),
            metadata_fail=sum(not row["metadata"] for row in layers),
            hidden=sum(row["hidden"] for row in layers),
            nontransparent=sum(row["changed"] - row["hidden"] for row in layers),
            application=item["application"],
            recomposed=item["recomposed"],
            embedded=item["embedded"],
            trials=len(item["exposures"]),
            changed=sum(row["changed"] for row in item["exposures"].values()),
        )
    totals = {
        k: sum(row[k] for row in data.values())
        for k in ("layers", "metadata_fail", "hidden", "nontransparent", "trials", "changed")
    }
    totals["scratch_bytes"] = sum(p.stat().st_size for p in home.rglob("*") if p.is_file())
    totals["peak_mib"] = max(row["peak_rss_mib"] for row in workers)
    save(
        folder / "verified.json",
        dict(at=utc(), application=digest(EXECUTABLE), cli=workers, totals=totals, items=data),
    )
    shutil.copyfile(__file__, folder / "procedure.py")
    seal(folder)
    print(totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("group")
    p.add_argument("items", nargs="+", choices=[*PAINTINGS, "finish"])
    options = p.parse_args()
    for key in options.items:
        if key == "finish":
            receipt(options.group)
        else:
            run(options.group, key)
