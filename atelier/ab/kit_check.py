"""Export regression. Run the distributed script with only its ZIP contents in a fresh directory."""

from __future__ import annotations

from pathlib import Path
import time
import argparse
import tempfile
import shutil
import subprocess
import sys
import json
from zipfile import ZipFile
import hashlib
from PIL import Image

from ..common import verify
from .session import WORK, check, digest, read, save, seal, utc, scoped
from .kit import COLOURS, TILT, SHELF
from .blind import reveal
from .parts_player import pixels

VISITOR = r"""
import hashlib
import json
from pathlib import Path
import runpy
import sys
import time

root=Path.cwd().resolve()
loaded=runpy.run_path(str(root/"play.py"))
catalog=loaded["catalog"]
load=loaded["load"]
pixels=loaded["pixels"]
Project=loaded["Project"]
library=catalog(root)
attempts=[]
touched=set()
def audit(event,args):
    if event!="open":return
    if isinstance(args[0],int):return
    p=Path(args[0]).resolve()
    if p.suffix.lower() not in {".png",".ora",".json",".jpg",".webp",".npz"}:return
    if not p.is_relative_to(root):
        raise RuntimeError("External input")
    touched.add(p.relative_to(root).as_posix())
sys.addaudithook(audit)
def reject(test):
    try:test()
    except (ValueError,KeyError):
        return True
    raise AssertionError("Unexpected acceptance")
for key,spec in library.items():
    t=time.monotonic()
    part=load(root,key)
    initial=pixels(part.pose())
    is_front=key!="S"
    rows={}
    for cue in spec["cues"]:
        modes={"source":"none"}
        if is_front:modes.update(iris="iris",complete="iris,hair,bow,collar")
        rows[cue]={label:pixels(part.pose(cue,wash=mode)) for label,mode in modes.items()}
    combos={}
    for eye in spec["eyes"]:
        for lip in spec["mouths"]:
            result=part.pose(eyes=eye,mouth=lip)
            combos[eye+"|"+lip]=pixels(result)
    if pixels(part.pose())!=initial:raise AssertionError("Parent changed")
    sibling="S" if is_front else "AH03"
    rejections={
        "other_file":reject(lambda:Project((root/"plates"/(sibling+".ora")).read_bytes(),spec)),
        "unknown":reject(lambda:part.pose("new_view")),
        "two_mouths":reject(lambda:part.pose(mouth="smile,speak")),
        "mixed":reject(lambda:part.pose(spec["start"],eyes=spec["start"])),
        "bad_colour":reject(lambda:part.pose(wash="unknown")),
        "duplicate":reject(lambda:part.compose(part.default+part.default))}
    if is_front:
        rejections["tint_twice"]=reject(lambda:part.pose(wash="iris,iris"))
    attempts.append(dict(key=key,hashes=rows,combinations=combos,negative=rejections,
                         restored=initial,elapsed=time.monotonic()-t))
print(json.dumps(dict(rows=attempts,files=sorted(touched))))
"""


def child(package):
    """The test extracts its own newly written and checksummed kit only."""
    with tempfile.TemporaryDirectory(prefix="qx-ora-") as name:
        work = Path(name).resolve()
        box = work / "plate kit"
        box.mkdir()
        with ZipFile(package) as z:
            for name in z.namelist():
                target = (box / name).resolve()
                check(target.is_relative_to(box) and not target.exists(), "Different path")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))
        command = [sys.executable, "-I", "-B", "-X", "utf8"]
        proc = subprocess.run(command + ["-c", VISITOR], cwd=box, timeout=480, capture_output=True)
        check(proc.returncode == 0, proc.stderr.decode("utf8", "replace")[-1200:])
        output = json.loads(proc.stdout.decode("utf8"))

        def cli(args):
            return subprocess.run(command + ["play.py", *args], cwd=box, timeout=30, capture_output=True)

        key = "AH09"
        ok = cli([key, "--list"])
        check(ok.returncode == 0 and b"reading_smile" in ok.stdout, "Listing failed")
        export = [key, "warm", "--out", "../export.png"]
        ok = cli(export)
        check(ok.returncode == 0, "CLI could not render")
        with Image.open(work / "export.png") as im:
            first = pixels(im)
        duplicate = cli(export)
        check(duplicate.returncode and b"FileExistsError" in duplicate.stderr, "Overwriting file")
        with Image.open(work / "export.png") as im:
            check(first == pixels(im), "Export changed")
        bad = cli([key, "--out", "local.png"])
        check(bad.returncode and not (box / "local.png").exists(), "Wrote inside distribution")
        output["export"] = first
        output["cli"] = ["list", "render", "reject existing", "reject package output"]
        return output


def run(name, which):
    t = time.monotonic()
    folder = scoped(SHELF, which)
    verify(folder)
    dest = scoped(SHELF, name)
    dest.mkdir()
    shutil.copyfile(__file__, dest / "verify.py")
    package = folder / "qingxi.zip"
    script = Path(__file__).with_name("parts_player.py")
    meta = read(folder / "build.json")
    check(meta["package"] == digest(package), "Wrong kit")
    with ZipFile(package) as z:
        reader_hash = hashlib.sha256(z.read("play.py")).hexdigest()
        check(reader_hash == meta["player"], "Changed kit")
        if digest(script) != reader_hash:
            verify(WORK / "source-as-run")
            check(
                digest(WORK / "source-as-run/atelier/ab/parts_player.py") == reader_hash, "Changed reader"
            )
    data = child(package)
    save(dest / "trial.json", data)
    actors = {v["label"]: k for k, v in reveal("A2").items()}
    states = read(folder / "sheet.json")["plates"]
    check(set(states) == set(actors) | {"S"} == {x["key"] for x in data["rows"]}, "Missing view")
    check(set(data["files"]) == {"sheet.json"} | {f"plates/{k}.ora" for k in states}, "Unexpected reads")
    expected = read(TILT / "run.json")["parameters"]["cues"]
    nposes = ncompared = nnegative = nrestored = 0
    for row in data["rows"]:
        k = row["key"]
        spec = states[k]
        check(row["restored"] == spec["default_rgba"], "Restore drift")
        nrestored += 1
        if k != "S":
            expected_values = read(COLOURS / actors[k] / "project.json")["named"]
        else:
            expected_values = {c: {"source": entry["pixels"]} for c, entry in expected.items()}
        check(row["hashes"] == expected_values, "Replayed states differ for " + k)
        if k == "AH09":
            check(data["export"] == expected_values["warm"]["iris"], "Export mismatch")
        for name, pair in spec["cues"].items():
            outcome = row["combinations"]["|".join(pair)]
            check(outcome == row["hashes"][name]["source" if k == "S" else "iris"], "Parts differ")
        nposes += len(row["combinations"])
        ncompared += sum(len(v) for v in row["hashes"].values())
        nnegative += len(row["negative"])
    report = dict(
        at=utc(),
        group=which,
        source=digest(package),
        seconds=time.monotonic() - t,
        checked=ncompared,
        reassembled=nposes,
        rejected=nnegative,
        restored=nrestored,
        note="Named states checked against independent original hashes. Extra combinations only exercised.",
    )
    save(dest / "summary.json", report)
    seal(dest)
    print(report)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--kit", default="kit-01")
    a = ap.parse_args()
    run(a.name, a.kit)
