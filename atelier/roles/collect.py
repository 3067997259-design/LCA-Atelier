"""Collect only verified assets. Never adopt this study into the live character catalog."""

from pathlib import Path
from hashlib import sha256
from copy import deepcopy
from io import BytesIO
import json
import shutil
import argparse
from zipfile import ZipFile, ZIP_DEFLATED
from PIL import Image, ImageChops
from ..common import new_run, read, save, seal, verify, digest
from ..c_measure import evidence, need
from ..canvas import read_ora, render
from .pen import raster
from .face import EMOTIONS
from .intake import HASH
from .design import inspect
from .turn import BOX, turn, measure
from .sheet import swatches
from .portrait import separate
from .motion_test import protect, drift
from .body import rig
from .design import STACK

CORE = (
    "sheet",
    "portrait",
    "parts",
    "scene",
    "front",
    "profile",
    "left",
    "back",
    "study",
    "seams",
    "key",
    "letter",
    "journal",
    "seated",
    "pivot",
    "line",
    "flat",
    "clean",
    "registration",
    "faces",
    "mutable",
    "first",
    "views",
    "vector-key",
)
STACKS = {"parts": 14, "scene": 17, "sheet": 7}
REQUIRED = (
    {name + ".png" for name in CORE}
    | {"face-" + e + ".png" for e in EMOTIONS}
    | {name + ".ora" for name in STACKS}
    | {
        name + ext
        for name in ("sheet", "portrait", "scene")
        for ext in (".kra", ".psd")
    }
    | {
        "manifest.json",
        "spec.json",
        "index.html",
        "review.json",
        "overview.jpg",
        "letter-preview.jpg",
    }
)


def identity(spec):
    return (
        all(inspect(spec).values())
        and spec["figure"] == rig(5.75)
        and spec["slot"] == "study-01"
        and spec["adopted"] is False
        and spec["source_hash"] == HASH
        and spec["order"] == STACK
    )


def rescue(frames, mutable, budget=1):
    need(set(frames) == set(EMOTIONS), "Missing expression")
    need(type(budget) is int and 0 <= budget <= 1, "Repair bound")
    base = frames["still"]
    allowed = protect(base.size, 3)
    need(
        mutable.mode == "L"
        and mutable.size == allowed.size
        and mutable.tobytes() == allowed.tobytes(),
        "Mask replaced",
    )
    repairs = []
    signatures = set()
    for k in EMOTIONS:
        im = frames[k]
        count, bad = drift(base, im, allowed)
        if bad:
            need(len(repairs) < budget, "Outside budget")
            need(bad < base.width * base.height * 0.02, "Global drift")
            frames[k] = im = Image.composite(im, base, allowed)
            repairs.append(dict(mood=k, cleared=bad))
            count, bad = drift(base, im, allowed)
        need(not bad and (k == "still" or count > 2499), "Broken expression")
        tag = sha256(im.tobytes()).hexdigest()
        need(tag not in signatures, "Duplicate expression")
        signatures.add(tag)
    return repairs


def exercise(spec, frames, mask):
    result = {}

    def reject(key, fn):
        try:
            fn()
        except ValueError as err:
            result[key] = dict(rejected=True, reason=str(err))
            return
        raise ValueError("Undetected fault: " + key)

    for key in [
        "wrong-temple",
        "stack-inversion",
        "missing-part",
        "wrong-proportions",
        "adoption",
        "moved-grip",
    ]:
        data = deepcopy(spec)
        if key == "wrong-temple":
            data["clip_side"] = "L"
        if key == "stack-inversion":
            row = data["order"]
            i, j = row.index("locks"), row.index("fingers")
            row[i], row[j] = row[j], row[i]
        if key == "missing-part":
            data["details"].pop()
        if key == "wrong-proportions":
            data["figure"]["joints"]["R_knee"][1] += 119
        if key == "adoption":
            data["adopted"] = True
        if key == "moved-grip":
            data["grip"][0]["hair"][0] += 80
        reject(key, lambda: need(identity(data), "Mismatched " + key))
    for k in ("front", "left"):
        ims = separate(BOX, turn(k), 1)
        if k == "front":
            ims["clip"] = ImageChops.offset(ims["clip"], 150, 0)
        else:
            ims["clip"] = ims["profile"]
        reject("rendered-pin-" + k, lambda: measure(ims, k, spec["figure"]["levels"]))
    reject(
        "lost-face",
        lambda: rescue({k: v for k, v in frames.items() if k != "shy"}, mask),
    )
    reject("duplicate", lambda: rescue({**frames, "puff": frames["breeze"]}, mask))
    reject("bad-mask", lambda: rescue(frames, Image.new("L", mask.size, 255)))
    altered = frames["shy"].copy()
    altered.paste((21, 12, 3, 255), (0, 0, 24, 24))
    mixed = {**frames, "shy": altered}
    reject("no-retry", lambda: rescue(mixed.copy(), mask, 0))
    reject(
        "full-redraw",
        lambda: rescue(
            {**frames, "mist": ImageChops.offset(frames["mist"], 108, 0)}, mask
        ),
    )
    log = rescue(mixed, mask)
    need(
        log == [{"mood": "shy", "cleared": 576}]
        and mixed["shy"].tobytes() == frames["shy"].tobytes(),
        "Failed local recovery",
    )
    result["local-recovery"] = log
    return result


def reopen(folder):
    need(REQUIRED.issubset({f.name for f in folder.iterdir()}), "Missing packaged file")
    hashes = read(folder / "manifest.json")
    need(REQUIRED - {"manifest.json"} <= set(hashes), "Incomplete manifest")
    for k, val in hashes.items():
        need(
            Path(k).name == k
            and k not in ("", ".", "..")
            and digest(folder / k) == val,
            "Manifest mismatch",
        )
    spec = read(folder / "spec.json")
    need(identity(spec), "Invalid design")
    need(
        swatches(Image.open(folder / "front.png")) == spec["sampled"], "Swatch mismatch"
    )
    frames = {
        k: Image.open(folder / ("face-" + k + ".png")).convert("RGBA") for k in EMOTIONS
    }
    with Image.open(folder / "mutable.png") as mask:
        need(not rescue(frames, mask, 0), "Stored assets must require no repair")
    for key, n in STACKS.items():
        size, layers = read_ora(folder / (key + ".ora"))
        im = Image.open(folder / (key + ".png")).convert("RGBA")
        need(
            len(layers) == n
            and size == im.size
            and render(size, layers).tobytes() == im.tobytes(),
            "ORA != PNG " + key,
        )
    return hashes


def check_zip(path, known):
    with ZipFile(path) as z:
        need(
            set(z.namelist()) == set(known) | {"manifest.json"}
            and len(z.namelist()) == len(known) + 1,
            "Bundle members",
        )
        need(json.loads(z.read("manifest.json")) == known, "Untrusted content list")
        for k, d in known.items():
            need(sha256(z.read(k)).hexdigest() == d, "Bundle corruption")
        for k, n in STACKS.items():
            size, layers = read_ora(BytesIO(z.read(k + ".ora")))
            pic = Image.open(BytesIO(z.read(k + ".png"))).convert("RGBA")
            need(
                pic.size == size
                and len(layers) == n
                and pic.tobytes() == render(size, layers).tobytes(),
                "Zip reconstruction",
            )
        return len(known) + 1


def build(sheet, study):
    s = evidence(sheet, "02d-sheet")
    sheet_info = read(s / "sheet.json")
    f = evidence(sheet_info["motion"], "02d-motion")
    motion = read(f / "motion.json")
    e = evidence(motion["views"], "02d-views")
    h = evidence(study, "02d-holdout")
    need(read(h / "study.json")["views"] == e.name, "Mixed revisions")
    d = evidence(read(e / "views.json")["portrait"], "02d-portrait")
    checks = read(d / "checks.json")
    c = evidence(checks["wardrobe"], "02d-wardrobe")
    first = evidence(checks["first"], "02d-first")
    spec = read(c / "design.json")
    a = evidence(spec["intake"], "02d-intake")
    b = evidence(spec["body"], "02d-body")
    origin = evidence(spec["source"], "02d-origin")
    need(identity(spec) and digest(origin / "drawing.jpg") == HASH, "Wrong input")
    frames = {
        k: Image.open(f / ("face-" + k + ".png")).convert("RGBA") for k in EMOTIONS
    }
    with Image.open(f / "mutable.png") as allowed:
        need(not rescue(frames, allowed, 0), "Unrepaired expressions")
        faults = exercise(spec, frames, allowed)
    print("Injected", len(faults), flush=True)
    out = new_run("02d-package")
    print("Collecting", out.name, flush=True)

    def collect(folder, items):
        for name in items:
            dest = out / name
            need(not dest.exists(), "Duplicate member")
            shutil.copyfile(folder / name, dest)

    collect(s, ("sheet.png", "sheet.ora", "sheet.kra", "sheet.psd", "overview.jpg"))
    collect(
        f,
        (
            "scene.png",
            "scene.ora",
            "scene.kra",
            "scene.psd",
            "portrait.kra",
            "portrait.psd",
            "faces.png",
            "mutable.png",
            "key.png",
            "letter.png",
            "letter-preview.jpg",
        ),
    )
    for src, keys in [
        (d, ["portrait", "flat", "line"]),
        (h, ["study"]),
        (e, ["front", "profile", "back", "left", "seams"]),
        (
            f,
            ["vector-key", "journal", "seated", "pivot"]
            + ["face-" + k for k in EMOTIONS],
        ),
    ]:
        for key in keys:
            collect(src, [key + ext for ext in (".svg", ".png")])
    collect(d, ("parts.ora", "parts.png", "registration.png"))
    collect(e, ("views.png",))
    collect(a, ("clean.png",))
    collect(first, ("first.png",))
    here = Path(__file__).parent
    shutil.copyfile(here / "review.html", out / "index.html")
    spec.update(
        sampled=sheet_info["palette"],
        source_note="User artwork, local draft only. No adoption, upload or model training.",
        proposal="A Letter on the Wind",
        model="Procedure with authored vector paths. 02D invokes no diffusion model.",
        editable={
            "sheet": "4320 x 2700 / 7 layers",
            "portrait": "1298 x 1530 / 14 layers",
            "scene": "1050 x 1430 / 17 layers",
            "letter": "3150 x 4290 / print",
            "key": "3150 x 4290 / transparent character",
        },
        history=[p.name for p in (origin, a, b, c, first, d, e, f, h, s)],
        recipes={p.name: digest(p) for p in sorted(here.glob("*.py"))},
    )
    save(out / "spec.json", spec)
    rebuilt = []
    for path in sorted(out.glob("*.svg")):
        im = raster(path.read_text(encoding="utf8"))
        with Image.open(path.with_suffix(".png")) as original:
            need(
                im.size == original.size
                and im.tobytes() == original.convert("RGBA").tobytes(),
                "Vector replay failed " + path.name,
            )
        rebuilt.append(path.name)
    print("Replayed", len(rebuilt), flush=True)
    save(
        out / "review.json",
        dict(
            stage="candidate-frozen",
            competitor=None,
            verdict=None,
            not_adopted=True,
            faults=faults,
            svg_replayed=rebuilt,
            portrait=checks,
            views=read(e / "views.json"),
            motion=motion,
            sheet=sheet_info["native"],
            holdout=read(h / "study.json"),
            interventions=[
                "Manual interpretation and path drafting",
                "Fit contact and jaw",
                "Restore eye clipping",
                "Close skirt paths and move temple strand",
                "Repair leg cut and bend",
                "Constrain expanding blush",
                "Change reflected iris sample",
            ],
            limits="Source-specific prototype. No skeletal physics simulation or unseen-character generalization claim.",
        ),
    )
    save(out / "manifest.json", {p.name: digest(p) for p in sorted(out.iterdir())})
    manifest = reopen(out)
    print("Reopened", len(manifest), flush=True)
    archive = out / "Qingxi.zip"
    with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=3) as z:
        for name in sorted([*manifest, "manifest.json"]):
            z.write(out / name, name)
    n = check_zip(archive, manifest)
    save(
        out / "receipt.json",
        dict(
            members=n,
            zip=digest(archive),
            sheet=manifest["sheet.png"],
            letter=manifest["letter.png"],
            layers=STACKS,
            svg_identical=len(rebuilt),
            reopened=True,
        ),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--sheet", required=True)
    a.add_argument("--study", required=True)
    build(**vars(a.parse_args()))
