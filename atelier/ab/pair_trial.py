"""Post-hoc, zero-sampling test of the strongest flat controls for the sealed kit.

No new images are written. The inputs are materialised from previously tested
named frames and submitted to a fresh process by value. This measures reuse
of a library once manufactured, never the cost of inventing the acting.
"""

import argparse
import ast
from collections import Counter
from datetime import datetime
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from ..common import verify
from .parts_player import Project, pixels
from .session import WORK, check, digest, save, read, seal, utc, scoped

HOME = WORK / "revision-test"
CONTRACT = HOME / "pair-contract"
KIT = WORK / "exports/kit-01"
EVIDENCE = WORK / "exports/proof-01"
TYPES = ("path", "tight", "room", "fallback")


def freeze():
    check(not CONTRACT.exists(), "Already frozen")
    verify(KIT)
    verify(EVIDENCE)
    CONTRACT.mkdir()
    shutil.copyfile(Path(__file__).with_name("pair_probe.py"), CONTRACT / "reader.py")
    save(
        CONTRACT / "protocol.json",
        dict(
            at=utc(),
            package=digest(KIT / "qingxi.zip"),
            printed=digest(EVIDENCE / "trial.json"),
            probe=digest(CONTRACT / "reader.py"),
            task="Compare reuse of already authored cues within one unchanging camera and parent. Post-hoc engineering test. Developer knows how the layers work.",
            inputs="Only a grid shape, width, height, numeric row-column codes and RGBA bytes for 9 or 12 named flat frames. First is the default. No ORA, coordinates, masks, semantics or other cameras enter the prediction process. New process for each parent.",
            scope="Nine fronts with default iris colour, and the tilted drawing as-is. Score every unprovided combination, then leave one named frame out in turn. Only return digests. No new artwork, no author intervention or weight changes.",
            benchmark="Compare the SHA256 of all RGBA bytes to the previously sealed complete table. Count withheld codes, not independent artworks. Record if a held code simply repeats known pixels. An absent factor must return unknown. Within-plate only.",
            routes=dict(
                path="Shortest alternating +/- chain from the eye row to the mouth column via known frames. Reject disconnected graph or arithmetic outside byte range.",
                tight="Use first supplied matching eye, swap only sites exposed by different mouths in supplied same-eye pairs. Unknown without evidence.",
                room="Use the same mouth region bounding box with ceil(25% of max box dimension) padding on four sides.",
                fallback="Take available alternating result, otherwise padded box. No access to correctness when selecting.",
            ),
            sizes="Count zlib level 1 data payloads for the given frames, then same codec for one base and its dense byte XORs. Index excluded. ORA files use their stored layers, previews and metadata, covering more states. Do not infer economic or compression superiority.",
            excluded="No quality, perceptual or efficiency claim. Flat inputs inherit exact alignment and existing layers' work. Within this kit only.",
        ),
    )
    seal(CONTRACT)
    print("registered", digest(CONTRACT / "SHA256.json"))


def config():
    verify(CONTRACT)
    rule = read(CONTRACT / "protocol.json")
    check(
        digest(KIT / "qingxi.zip") == rule["package"]
        and digest(EVIDENCE / "trial.json") == rule["printed"]
        and digest(CONTRACT / "reader.py") == rule["probe"],
        "Protocol drift",
    )
    return rule


def table(spec):
    eyes = list(spec["eyes"])
    mouths = list(spec["mouths"])
    cues = {(eyes.index(e), mouths.index(m)): name for name, (e, m) in spec["cues"].items()}
    check(len(cues) == len(spec["cues"]) and next(iter(cues.values())) == spec["start"], "Index ambiguity")
    return eyes, mouths, cues


def predict(z, key, spec, reader, temp):
    eyes, mouths, cues = table(spec)
    actor = z.read("plates/" + key + ".ora")
    item = Project(actor, spec)
    width, height = item.size
    header = dict(frame=[height, width], table=[len(eyes), len(mouths)], codes=list(cues))
    blobs = bytearray((json.dumps(header) + "\n").encode())
    given = []
    for pair, name in cues.items():
        frame = item.pose(name)
        given.append(dict(pair=list(pair), pixels=pixels(frame)))
        blobs.extend(frame.tobytes())
    task = [sys.executable, "-I", "-B", "-X", "utf8", str(reader)]
    call = subprocess.run(task, cwd=temp, input=blobs, capture_output=True, timeout=180)
    stop = time.time()
    check(call.returncode == 0, "Flat reader failed " + call.stderr[-520:].decode("utf8", "replace"))
    row = json.loads(call.stdout)
    check(row["guard"] == "blocked" and row["given"] == given, "Reader coverage")
    return dict(**row, exit=call.returncode, finished=stop, ora_bytes=len(actor), packet=header)


def submit(tag):
    started = time.monotonic()
    config()
    out = scoped(HOME, tag)
    out.mkdir()
    shutil.copyfile(__file__, out / "procedure.py")
    with ZipFile(KIT / "qingxi.zip") as z:
        check(
            ast.dump(ast.parse(z.read("play.py")))
            == ast.dump(ast.parse(Path(__file__).with_name("parts_player.py").read_bytes())),
            "Reader implementation changed",
        )
        all_specs = json.loads(z.read("sheet.json"))["plates"]
        rows = {}
        with tempfile.TemporaryDirectory(prefix="pair-packet-") as tmp:
            for key, spec in all_specs.items():
                rows[key] = predict(z, key, spec, CONTRACT / "reader.py", tmp)
                save(out / (key + ".json"), rows[key])
                print(key, len(rows[key]["held"]), len(rows[key]["removed"]), flush=True)
    save(
        out / "receipt.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - started,
            rule=digest(CONTRACT / "SHA256.json"),
            workers={k: {f: r[f] for f in ("pid", "guard", "exit", "finished")} for k, r in rows.items()},
        ),
    )
    seal(out)


def grade(target, evidence, given):
    flags = dict(evidence)
    flags["fallback"] = evidence["path"] or evidence["room"]
    states = {
        k: "unknown" if flags[k] is None else "exact" if flags[k] == target else "mismatch" for k in TYPES
    }
    return dict(
        pair=evidence["pair"],
        present=all(evidence["present"]),
        known_pixels=target in given,
        links=evidence["links"],
        target=target,
        results=states,
    )


def group(items):
    return dict(
        n=len(items),
        known_pixels=sum(r["known_pixels"] for r in items),
        missing_factor=sum(not r["present"] for r in items),
        connected=sum(bool(i["links"]) for i in items),
        results={k: dict(Counter(r["results"][k] for r in items)) for k in TYPES},
    )


def tally(tag, result):
    config()
    src = scoped(HOME, tag)
    verify(src)
    register = read(src / "receipt.json")
    check(register["rule"] == digest(CONTRACT / "SHA256.json"), "Rule changed")
    check(
        datetime.fromisoformat(register["at"])
        >= datetime.fromisoformat(read(CONTRACT / "protocol.json")["at"]),
        "Timing drift",
    )
    out = scoped(HOME, result)
    out.mkdir()
    specs = read(KIT / "sheet.json")["plates"]
    original = {r["key"]: r for r in read(EVIDENCE / "trial.json")["rows"]}
    check(specs.keys() == original.keys() == register["workers"].keys(), "Missing view")
    rows = {}
    sizes = Counter()
    for key, spec in specs.items():
        eyes, mouths, cues = table(spec)
        source = read(src / (key + ".json"))
        truth = original[key]
        given = {tuple(r["pair"]): r["pixels"] for r in source["given"]}
        target = {
            (i, j): truth["combinations"][e + "|" + m]
            for (i, e), (j, m) in itertools.product(enumerate(eyes), enumerate(mouths))
        }
        check(
            set(given) == set(cues)
            and all(
                given[k] == target[k] == truth["hashes"][name]["iris" if key != "S" else "source"]
                for k, name in cues.items()
            ),
            "Wrong packet or named cue",
        )
        check(len(target) == len(truth["combinations"]), "Unexpected target")
        held = {}
        for group_name, expected in (("held", set(target) - set(cues)), ("removed", set(cues))):
            entries = source[group_name]
            check(
                len(entries) == len(expected) and {tuple(r["pair"]) for r in entries} == expected,
                "Lost prediction",
            )
            tests = []
            for q in entries:
                code = tuple(q["pair"])
                comparison = grade(target[code], q, {v for k, v in given.items() if k != code})
                comparison.update(eye=eyes[code[0]], mouth=mouths[code[1]], name=cues.get(code))
                tests.append(comparison)
            held[group_name] = tests
        sizes.update(source["sizes"])
        sizes["ora_files"] += source["ora_bytes"]
        rows[key] = dict(
            **held, unique=len(set(target.values())), given=len(given), support=source["supports"]
        )
    counts = {}
    for label, selected in (("front", [k for k in rows if k != "S"]), ("tilt", ["S"]), ("all", list(rows))):
        counted = {}
        for part in ("held", "removed"):
            trials = [x for k in selected for x in rows[k][part]]
            counted[part] = group(trials)
            counted[part + "_known_factors"] = group([x for x in trials if x["present"]])
        counted["unique"] = sum(rows[k]["unique"] for k in selected)
        counts[label] = counted
    save(out / "details.json", rows)
    save(
        out / "report.json",
        dict(
            at=utc(),
            protocol=digest(CONTRACT / "SHA256.json"),
            predictions=digest(src / "SHA256.json"),
            counts=counts,
            sizes=dict(sizes),
            seconds_submit=register["seconds"],
            known=len([p for r in rows.values() for p in r["removed"]]),
            caveats=read(CONTRACT / "protocol.json")["excluded"],
        ),
    )
    shutil.copyfile(__file__, out / "procedure.py")
    seal(out)
    print(counts["all"], dict(sizes))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("freeze", "submit", "grade"))
    p.add_argument("tag", nargs="?", default="pair-raw-01")
    p.add_argument("--result", default="pair-check-01")
    q = p.parse_args()
    if q.action == "freeze":
        freeze()
    elif q.action == "submit":
        submit(q.tag)
    else:
        tally(q.tag, q.result)
