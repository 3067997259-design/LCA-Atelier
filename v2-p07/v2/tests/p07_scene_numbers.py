"""Scene number semantics, branch prefixes, strict validation and signed reopen."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p07_scene_data import (canon, check_source, diff, fingerprint, open_lab, refuse, require,
                            sample, validate, verify_scenes)
from p07_scene_longevity import exact_size
from p07_sequence_acceptance import source, write


def fixture():
    doc = sample("library")
    doc["people"][1]["height"] = 155.0
    frame = doc["shots"][0]
    frame["locked"] = True
    frame["cast"][1]["support"] = -0.0
    frame["camera"]["distance"] = 460.0
    frame["facts"] = [
        dict(id="flag", property="ended", subject="copy-a", status="confirmed", value=False),
        dict(id="unset", property="number", subject="copy-a", status="unknown", value=None),
        dict(id="depth", property="mark", subject="copy-a", status="confirmed", value=8.0),
    ]
    return doc


def row_hash(lab):
    with lab.db.tx(False) as tx:
        row = tx.execute("SELECT updated,payload,proof FROM scene_revisions "
                         "WHERE project='historic' AND rev=1").fetchone()
    return fingerprint(tuple(row))


def prepare(work):
    # This also runs under an earlier build to prepare a private disposable
    # fixture for a genuine cross-build reopen. Never export the signed record.
    with open_lab(work / "store") as lab:
        row = lab.new(dict(id="historic", doc=fixture()))
        snapshot = lab.freeze(dict(id="historic", rev=1, shot="reach"))
        write(work / "before.json", dict(source=source()["all"], rowHash=row_hash(lab),
                                         digest=row["digest"], frozen=snapshot))


def strict_cases(lab):
    cases = {}
    for name, mutate, code in [
        ("step", lambda d: d["shots"][0].update(step=1.0), "scene_integer"),
        ("day", lambda d: d["shots"][0].update(day=13.0), "scene_integer"),
        ("locked", lambda d: d["shots"][0].update(locked=1), "scene_bool"),
        ("height", lambda d: d["people"][1].update(height=True), "scene_number"),
        ("excess", lambda d: d["people"][1].update(height=1e11), "scene_number"),
        ("nan", lambda d: d["people"][1].update(height=float("nan")), "scene_json"),
        ("fact", lambda d: d["shots"][0]["facts"][2].update(value=1e11), "scene_value"),
    ]:
        doc = fixture()
        mutate(doc)
        cases[name] = refuse(lambda: lab.new(dict(doc=doc)), code)
    edge = exact_size(512 * 1024)
    edge["place"]["floor"] = 0.0
    require(len(canon(edge)) == 512 * 1024 + 2, "invalid size fixture")
    cases["bytes"] = refuse(lambda: lab.new(dict(doc=edge)), "scene_length")
    # Numeric equality applies to facts, but 0 must never shadow False.
    doc = fixture()
    facts = doc["shots"][0]["facts"]
    facts.append(dict(facts[2], id="also-eight", value=8))
    require(not validate(doc)["issues"], "8.0 and 8 should agree")
    facts.append(dict(facts[0], id="numeric-zero", value=0))
    codes = [item["code"] for item in validate(doc)["issues"]]
    require(codes == ["fact_conflict"], "False and 0 must conflict")
    cases["facts"] = codes
    doc = fixture()
    doc["shots"][0]["locked"] = False
    lab.new(dict(id="unlocked", doc=doc))
    doc["people"][1]["height"] = 155.125
    saved = lab.save(dict(id="unlocked", rev=1, doc=doc))
    who = saved["doc"]["people"][1]
    require(who["height"] == 155.125 and who["revision"] == 2, "fractional edit lost")
    cases["heightEdit"] = [who["height"], who["revision"]]
    return cases


def exercise(work, out, *, legacy=False):
    start = time.monotonic()
    initial = check_source()
    before = json.loads((work / "before.json").read_bytes())
    report = dict(mode="cross-build" if legacy else "current", writer=before["source"],
                  reader=source()["all"], oldDigest=before["digest"], signedRow=before["rowHash"],
                  modules=initial)
    original = dict(id="historic", rev=1)
    with open_lab(work / "store") as lab:
        row = lab.get(original)
        doc = row["doc"]
        expected = float if legacy else int
        require(type(doc["people"][1]["height"]) is expected and
                type(doc["shots"][0]["cast"][1]["support"]) is expected, "wrong writer")
        require(row["digest"] == before["digest"] and row_hash(lab) == before["rowHash"] and
                lab.check_frozen(before["frozen"]), "pre-edit signed read failed")
        edit = deepcopy(doc)
        edit["people"][1]["height"] = 155
        frame = edit["shots"][0]
        frame["cast"][1]["support"] = 0
        frame["camera"]["distance"] = 460
        frame["facts"][2]["value"] = 8
        for candidate in (fixture(), edit):
            delta = diff(doc, candidate)
            require(not (delta["changes"] or delta["affected"] or delta["conflicts"]), "phantom diff")
            require(lab.save(dict(**original, doc=candidate)) == row, "numeric no-op wrote a revision")
        report["noOpRev"] = row["rev"]
        modified = deepcopy(edit)
        modified["shots"][0]["facts"][0]["value"] = 0
        report["boolEdit"] = refuse(lambda: lab.save(dict(**original, doc=modified)), "scene_locked")
        report["boolBranch"] = refuse(lambda: lab.copy(dict(**original, branch="other", fromShot="take",
                                                            doc=modified)), "scene_prefix")
        edit["shots"][1]["request"] += "!"
        delta = diff(doc, edit)
        require(delta["affected"] == ["take"] and not delta["conflicts"] and len(delta["changes"]) == 1,
                "editing the second shot invalidated other frames")
        fork = lab.copy(dict(**original, newId="branch", fromShot="take", branch="other", doc=edit))
        require(fork["parent"]["digest"] == row["digest"] and fork["parent"]["fromShot"] == "take" and
                canon(fork["doc"]["shots"][0]) == canon(frame), "branch prefix drift")
        saved = lab.save(dict(**original, doc=edit))
        require(saved["rev"] == 2 and canon(saved["doc"]) == canon(edit) and
                saved["doc"]["people"][1]["revision"] == 1, "unexpected profile revision")
        report.update(affected=delta["affected"], revisedDigest=saved["digest"], profileRevision=1,
                      branch=fork["digest"], strict=strict_cases(lab))
    with open_lab(work / "store") as lab:
        report["inventory"] = verify_scenes(lab.db.db, lab.db)
        require(report["inventory"] == dict(scene_projects=3, scene_revisions=5), "unexpected write")
        require(lab.get(original)["digest"] == before["digest"] and row_hash(lab) == before["rowHash"] and
                lab.check_frozen(before["frozen"]), "original signature or frozen record changed")
        require(lab.get(dict(id="historic")) == saved and lab.get(dict(id="branch")) == fork,
                "reopen drift")
        require(lab.db.db.execute("SELECT COUNT(*) FROM external_actions").fetchone()[0] == 0, "charges")
    require(initial == check_source(), "source changed during test")
    report.update(status="pass", oldRowUnmodified=True, oldFrozenValid=True, remoteActions=0,
                  seconds=round(time.monotonic() - start, 3))
    if out:
        out.mkdir(exist_ok=False)
        write(out / "records.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    def network_off(event, _):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("Offline test")

    sys.addaudithook(network_off)
    with tempfile.TemporaryDirectory(prefix="p07-scene-numbers-", dir=os.environ["TEMP"]) as temp:
        prepare(Path(temp))
        result = exercise(Path(temp), args.out)
    print(json.dumps({k: result[k] for k in ("status", "seconds", "affected", "inventory")}))
