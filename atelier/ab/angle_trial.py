"""Post-hoc portability checks specific to the original angle colour project.

One fixture family, not a second identity. The child is a plain, fresh
Python interpreter. Its audit hook enumerates dataset reads during build.
This is a regression check, not a security boundary.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image

from ..canvas import read_ora, render
from ..common import verify
from .angle_parts import HOME, build, parse, find_speech
from .plates import save_ora, changes, pixel_sha
from .session import ROOT, WORK, scoped, save, seal, read, digest, utc, check

CASES = {
    "copy": ("matte-03", 1.0, (0, 0)),
    "padding": ("matte-03", 1.0, (57, 23)),
    "small": ("matte-03", 0.80, (11, 31)),
    "large": ("matte-03", 1.20, (43, 22)),
    "early": ("glaze-02", 1.0, (0, 0)),
}
MISSING = ("no-iris", "no-mouth", "bad-key")


def stage(folder, mode):
    name, scale, offset = CASES.get(mode, CASES["copy"])
    file = HOME / name / "wash.ora"
    orig, ls = read_ora(file)
    source = folder / (mode + ".ora")
    shape = tuple(round(v * scale) for v in orig)
    if mode in ("early", "copy"):
        shutil.copyfile(file, source)
        for ext in (".png", ".ora.json"):
            shutil.copyfile(file.with_suffix(ext), source.with_suffix(ext))
    else:
        size = tuple(v + 2 * d for v, d in zip(shape, offset))
        items = []
        for layer in ls[::-1]:
            buf = Image.new("RGBA", orig)
            buf.paste(layer.image, (layer.x, layer.y))
            if mode == "no-iris" and layer.name.startswith("04 "):
                alpha = np.array(buf.getchannel("A"))
                indices = np.nonzero(alpha > 0.6 * 255)
                seam = round(0.5 * (indices[1].min() + indices[1].max()))
                alpha[:, :seam] = 0
                buf.putalpha(Image.fromarray(alpha))
            if mode == "no-mouth" and layer.name.startswith("80 "):
                import cv2

                alpha = np.array(buf.getchannel("A"))
                # Drop every small independent ink mark, without a mouth point.
                _, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 5).astype(np.uint8))
                alpha[stats[:, 4][labels] < 180] = 0
                buf.putalpha(Image.fromarray(alpha))
            if mode == "bad-key" and layer.name.startswith("42 "):
                continue
            if shape != orig:
                buf = buf.resize(shape, Image.Resampling.LANCZOS)
            dst = Image.new("RGBA", size)
            dst.paste(buf, offset)
            items.append((layer.name, dst, layer.visible))
        save_ora(folder, mode, items)
    return dict(
        name=mode, original=digest(file), file=digest(source), offset=offset, source_size=orig, shape=shape
    )


def isolated(source, tag):
    destination = scoped(HOME, tag)
    dataset = WORK.resolve()
    allowed = source.resolve()
    seen = set()

    def before(event, args):
        if event != "open" or not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        p = Path(os.fsdecode(args[0])).resolve()
        if p.is_relative_to(destination):
            return
        if p.is_relative_to(dataset) or p.suffix.lower() in (
            ".jpg",
            ".webp",
            ".png",
            ".ora",
            ".safetensors",
            ".npz",
        ):
            check(p == allowed, "Unexpected data file " + str(p))
            seen.add(p.name)

    sys.addaudithook(before)
    t = time.monotonic()
    name = source.stem
    refused = None
    if name in MISSING:
        try:
            q = parse(source)
            find_speech(q)
        except (RuntimeError, ValueError) as err:
            refused = str(err)
        check(bool(refused), "Corrupt source should be refused")
    else:
        build(source, tag, "combine")
    check(seen == {source.name}, "Unexpected source set")
    print(
        json.dumps(
            dict(
                case=name,
                inputs=sorted(seen),
                rejected=refused,
                seconds=time.monotonic() - t,
                target=None if refused else tag,
            ),
            ensure_ascii=False,
        )
    )


def run_suite(group):
    root = scoped(HOME, group)
    root.mkdir()
    start = time.monotonic()
    fixtures = root / "fixtures"
    fixtures.mkdir()
    shutil.copyfile(__file__, root / "testing.py")
    shutil.copyfile(Path(__file__).with_name("angle_parts.py"), root / "parts.py")
    names = [*CASES, *MISSING]
    fixture = {k: stage(fixtures, k) for k in names}
    seal(fixtures)
    results = {}
    t0 = time.monotonic()
    for name in names:
        key = group + "-" + name
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "atelier.ab.angle_trial",
            key,
            "--child",
            str(fixtures / (name + ".ora")),
        ]
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf8",
            timeout=120,
        )
        (root / (name + ".txt")).write_text(proc.stdout + proc.stderr, encoding="utf8")
        check(proc.returncode == 0, "Fresh interpreter failed " + name + " " + proc.stderr[-530:])
        results[name] = json.loads(proc.stdout.strip().splitlines()[-1])
        print(name, results[name]["rejected"] or "rendered", flush=True)
    save(
        root / "receipt.json",
        dict(
            at=utc(),
            cases=fixture,
            results=results,
            child_wall_s=time.monotonic() - t0,
            elapsed_s=time.monotonic() - start,
            comparison_loaded=False,
            program=digest(root / "parts.py"),
        ),
    )
    seal(root)


def verify_suite(group, reference="tilt-08"):
    run = scoped(HOME, group)
    verify(run)
    d = scoped(HOME, group + "-proof")
    d.mkdir()
    parts = read(run / "receipt.json")
    prior = read(scoped(HOME, reference) / "run.json")
    before = prior["parameters"]
    source = HOME / "matte-03/wash.png"
    source_im = Image.open(source).convert("RGBA")
    result = {}
    for k, entry in parts["results"].items():
        if k in MISSING:
            check(entry["rejected"] and entry["target"] is None, "Wrong admission")
            continue
        home = scoped(HOME, entry["target"])
        verify(home)
        q = read(home / "run.json")
        info = q["parameters"]
        size, layers = read_ora(home / "performance.ora")
        base = layers[-1]
        check(base.name == "original", "Wrong parent")
        flat = render(size, [base])
        check(q["base"] == pixel_sha(flat), "Unexpected render")
        controls = {x.name: x for x in layers[:-1]}
        check(len(controls) == 5 and all(not x.visible for x in controls.values()), "Lost controls")
        shifts = parts["cases"][k]
        offset = np.float32(shifts["offset"])
        shape = np.array(shifts["shape"])
        scale = shape / np.array(shifts["source_size"])
        eyes = np.array([row["center"] for row in q["locations"]])
        mouth = np.array([info["mouth"]["cx"], info["mouth"]["cy"]])
        old_eyes = np.array([row["center"] for row in prior["locations"]])
        old_mouth = np.array([before["mouth"]["cx"], before["mouth"]["cy"]])

        def error(x, old):
            return float(np.linalg.norm((x - offset + 0.5) / scale - 0.5 - old, axis=-1).max())

        old = tuple(list(offset.astype(int)) + list((shape + offset).astype(int)))
        diff = {}
        proof = {}
        for action, row in info["cues"].items():
            names = row["controls"]
            enable = [layer for layer in layers if layer.name in names]
            for layer in enable:
                layer.visible = True
            picture = render(size, layers)
            for layer in enable:
                layer.visible = False
            check(pixel_sha(picture) == row["pixels"], "Invalid cue")
            check(
                not changes(picture, Image.open(home / ("cue-" + action + ".png"))).any(),
                "Saved output changed",
            )
            if k in ("copy", "padding"):
                prior_image = Image.open(scoped(HOME, reference) / ("cue-" + action + ".png"))
                diff[action] = int(changes(prior_image, picture.crop(old)).sum())
                check(not changes(source_im, flat.crop(old)).any(), "Invalid source frame")
            proof[action] = row["pixels"]
        check(not changes(render(size, layers), flat).any(), "Unable to undo action")
        result[k] = dict(
            replayed=len(proof),
            hashes=proof,
            exact_control=diff,
            eye_error=error(eyes, old_eyes),
            mouth_error=error(mouth, old_mouth),
            shape=size,
            source=q["reference"],
        )
        print(k, len(proof), round(result[k]["eye_error"], 3), round(result[k]["mouth_error"], 3), diff)
    save(
        d / "summary.json",
        dict(
            at=utc(),
            group=group,
            reference=reference,
            results=result,
            tested_replays=sum(q["replayed"] for q in result.values()),
            incompatible=sum(bool(q["rejected"]) for q in parts["results"].values()),
            new_identities=0,
        ),
    )
    seal(d)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--child", type=Path)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--reference", default="tilt-08")
    opt = ap.parse_args()
    if opt.child:
        isolated(opt.child, opt.name)
    elif opt.verify:
        verify_suite(opt.name, opt.reference)
    else:
        run_suite(opt.name)
