"""No-network scene project audit using genuine local Journal transactions, signatures and cold reopen."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2.common import Fault, mark_edition
from atelier2.identity import Identity
from atelier2.journal import Journal
from atelier2.scenelab import (
    SceneLab, compile_scene, convert_units, diff, render_frozen, render_scene, sample, validate, verify_scenes,
)


def require(ok, note):
    if not ok:
        raise AssertionError(note)


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def fingerprint(value):
    return sha256(canon(value)).hexdigest()


def pixels(image):
    with image:
        return sha256(image.tobytes()).hexdigest()


def refuse(fn, *codes):
    try:
        fn()
    except Fault as exc:
        require(exc.code in codes, f"expected {codes}, got {exc.code}: {exc}")
        return exc.code
    raise AssertionError("operation should have been refused: " + ", ".join(codes))


def check_source():
    return {p.name: sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT/"atelier2").glob("scenelab*.py"))}


@contextmanager
def open_lab(home):
    home.mkdir(exist_ok=True)
    mark_edition(home)
    identity = Identity(home)
    journal = Journal(home, identity.stamp)
    try:
        yield SceneLab(journal)
    finally:
        journal.close()


def check_snapshots(lab):
    info = dict(accepted=[], refused=[])
    docs = {}
    directory = ROOT / "world-kit"
    for path in sorted((directory/"snapshots").glob("*.json")):
        raw = json.loads(path.read_bytes())
        row = lab.import_doc(dict(doc=raw))
        d = row["doc"]
        docs[path.stem] = row
        require(d["distribution"] == "local_only", "import grant")
        denied = refuse(lambda: lab.freeze(dict(id=row["id"], rev=1), external=True), "scene_restricted")
        freeze = lab.freeze(dict(id=row["id"], rev=1))
        require(lab.check_frozen(freeze), "frozen record not valid")
        c = freeze["compiled"]
        bindings = [item["id"] for item in c["selection"]]
        require(c["request"] == raw["request"] and c["ready"], "request drift")
        require(all(e["id"] not in bindings for e in raw["entities"] if e.get("visible") is False),
                "hidden observer entered selection")
        for fact in raw["facts"]:
            if fact.get("use") == "local_only":
                marker = fact["value"]
                require(marker not in str(freeze) and marker not in str(lab.export(dict(id=row["id"]))),
                        "local-only W1 fact escaped")
        info["accepted"].append(dict(file=path.name, project=fingerprint(d), compiled=fingerprint(c),
                                     external=denied, selected=bindings, issues=[i["code"] for i in c["issues"]]))
    for path in sorted((directory/"invalid").glob("*.json")):
        try:
            data = json.loads(path.read_bytes())
        except json.JSONDecodeError:
            info["refused"].append(dict(file=path.name, code="invalid_json"))
            continue
        try:
            lab.import_doc(dict(doc=data))
        except Fault as exc:
            info["refused"].append(dict(file=path.name, code=exc.code, path=exc.body.get("path", "")))
        else:
            raise AssertionError("accepted invalid W1 sample " + path.name)
    require(len(info["accepted"]) >= 9 and len(info["refused"]) >= 4, "missing W1 fixtures")
    raw = docs["03-offer"]
    d = raw["doc"]
    s = d["shots"][0]
    require(s["props"][0]["holder"] == "qingxi" and d["objects"][0]["owner"] == "library-a", "offer custody")
    require(s["props"][0]["identity"] == "same" and s["view"] == "third_person", "offer interpretation")
    require(d["w1"]["historyRevision"] == 27 and d["w1"]["previous"] == "snapshot-take-1", "offer basis")
    # Independent hand-entry equivalent to section 5. Name labels are explicitly local placeholders.
    manual = dict(format="atelier.scene/1", title="手录的递出", world="example", branch="main", event="visit-02",
                  unit="cm", distribution="local_only",
                  people=[dict(id=key, name="人物"+str(i+1), height=h, measurement="自然直立，不含鞋底",
                               revision=r, status="confirmed", source=source)
                          for i, (key, h, r, source) in enumerate((
                              ("taozi", 161, 3, "profile-t-3"), ("qingxi", 155, 6, "profile-q-6")))],
                  place=dict(id="library-a", name="现场", kind="generic", revision=2, status="confirmed"),
                  objects=[dict(id="copy-a", name="藏书1", kind="book", version=2, owner="library-a")],
                  shots=[dict(id="aisle-handoff", title="递出", day=13, step=3, time="16:04", view="third_person",
                              request="晴汐从右侧把书递向左侧的桃子。桃子伸手，还没有接住。",
                              cast=[dict(id="taozi", visible=True, x=-44), dict(id="qingxi", visible=True, x=44)],
                              props=[dict(id="copy-a", visible=True, holder="qingxi", version=2, identity="same")],
                              mustShow=["taozi", "qingxi", "copy-a"], forbid=["桃子已经独自拿稳这本书", "同一册同时出现在书架上"],
                              performance=["两人还不太熟，晴汐递出时略有停顿"], suggestions=["镜头距离", "临时封面配色"],
                              facts=[dict(id="f3", subject="copy-a", property="held_by", value="qingxi", status="confirmed"),
                                     dict(id="f4", subject="copy-a", property="owner", value="library-a", status="confirmed"),
                                     dict(id="f5", subject="copy-a", property="cover_color", status="unknown")])])
    manual["shots"].insert(0, dict(id="take", title="取下", day=13, step=2, view="third_person", cast=[], props=[],
                                   request="前序图缺失，仅用于已知的同册关系。"))
    manual["shots"][1]["previous"] = "take"
    compare = ("selection", "checks", "director", "draw", "judge", "geometry", "ready", "externalAllowed")
    first, second = compile_scene(manual, "aisle-handoff"), compile_scene(d)
    for field in compare:
        require(canon(first[field]) == canon(second[field]), "manual W1 mismatch: "+field)
    info["manualAndImportedSame"] = {k: fingerprint(first[k]) for k in compare}
    detached = deepcopy(d)
    del detached["w1"]
    refuse(lambda: lab.save(dict(id=raw["id"], rev=1, doc=detached)), "scene_restricted")
    refuse(lambda: lab.copy(dict(id=raw["id"], rev=1, doc=detached)), "scene_restricted")
    return info


def check_privacy(lab):
    doc = sample("library")
    observer = doc["shots"][0]["cast"][0]
    local_marker = "PRIVATE_" + os.urandom(12).hex()
    observer["outfit"] = "OBSERVER_ONLY_" + os.urandom(8).hex()
    doc["people"][0].update(appearance="PRIVATE_PROFILE", slot=dict(entity="private_face", rev=2))
    doc["people"][1]["slot"] = dict(entity="figure_revision", rev=4)
    doc["objects"][0]["slot"] = dict(entity="volume_revision", rev=1)
    doc["objects"].append(dict(id="hidden-book", name="UNSEEN_OBJECT", kind="book", appearance="UNSEEN_COVER"))
    doc["people"].append(dict(id="hidden-person", name="UNSEEN_NAME", appearance="UNSEEN_PROFILE"))
    doc["shots"][0]["cast"].append(dict(id="hidden-person", visible=False, outfit="UNSEEN_CLOTHING"))
    doc["shots"][0]["props"].append(dict(id="hidden-book", visible=False, cover="UNSEEN_COLOUR"))
    doc["place"]["slot"] = dict(entity="venue_revision", rev=3)
    s = doc["shots"][0]
    s["facts"] = [dict(id="secret", subject="copy-a", property="内页信息", value=local_marker,
                       status="confirmed", source="秘密标记", use="local_only"),
                  dict(id="node", subject="qingxi", property="运动", value="DIRECTOR_ONLY",
                       status="confirmed", use="nodes", nodes=["director"])]
    d = lab.new(dict(doc=doc))
    r = lab.freeze(dict(id=d["id"], rev=1, shot="reach"))
    c = r["compiled"]
    for marker in (local_marker, observer["outfit"], "private_face", "PRIVATE_PROFILE", "秘密标记"):
        require(marker not in str(r), "private fact or observer was included in frozen payload")
    require("DIRECTOR_ONLY" in c["director"] and "DIRECTOR_ONLY" not in c["draw"]+c["judge"], "scoped text")
    require(not c["externalAllowed"], "scoped content was eligible for outbound replay")
    clean = deepcopy(doc)
    clean["shots"][0]["facts"] = []
    require(pixels(render_scene(clean, "reach")) == pixels(render_frozen(r)), "private marker changed guide image")
    shared = lab.export(dict(id=d["id"]))
    require(local_marker not in str(shared) and "DIRECTOR_ONLY" not in str(shared) and
            "UNSEEN_" not in str(shared) and observer["outfit"] not in str(shared) and
            all("slot" not in obj for obj in [shared["place"], *shared["people"], *shared["objects"]]),
            "export contains unauthorized material")
    single = lab.export(dict(id=d["id"], shot="reach"))
    require(len(single["shots"]) == 1 and observer["outfit"] not in str(single) and
            "PRIVATE_PROFILE" not in str(single), "single frame leaked observer detail")
    clean["shots"][0]["cast"][0]["visible"] = True
    invalid = compile_scene(clean, "reach")
    require(not invalid["ready"] and "private_face" not in str(invalid), "invalid observer preview leak")
    clean["shots"][0]["cast"][0]["visible"] = False
    clean["distribution"] = "reviewed"
    imported = lab.import_doc(dict(doc=clean))
    require(imported["doc"]["distribution"] == "local_only" and "slot" not in str(imported["doc"]), "import authority")
    role = lab.new(dict(doc=clean))
    # This check only asks the local compiler about eligibility. It creates no provider or action.
    eligible = lab.freeze(dict(id=role["id"], rev=1, shot="offer"), external=True)
    require(lab.check_frozen(eligible, external=True), "positive local eligibility")
    change = deepcopy(clean)
    change["distribution"] = "local_only"
    lab.save(dict(id=role["id"], rev=1, doc=change))
    revoked = refuse(lambda: lab.check_frozen(eligible, external=True), "scene_revoked")
    copied = lab.copy(dict(id=role["id"], rev=1, branch="reviewed-copy"))
    refuse(lambda: lab.freeze(dict(id=copied["id"], rev=1), external=True), "scene_restricted")
    tampered = deepcopy(eligible)
    tampered["compiled"]["judge"] += "fake"
    bad = refuse(lambda: lab.check_frozen(tampered), "archive_mismatch")
    return dict(localOnlyMarkerAbsent=True, observerHidden=True, recipientIsolation=True, slotsFiltered=True,
                oldEligibilityRevoked=revoked, forgedRecord=bad, outboundActions=0)


def check_branch(lab):
    parent = lab.new(dict(sample="library", id="books"))
    base = parent["doc"]
    edit = deepcopy(base)
    edit["shots"][1]["props"][0]["cover"] = "#BC4529"
    edit["shots"][1]["cast"][1].update(outfit="月白外套", outfitId="ivory")
    preview = lab.propagate(dict(id="books", rev=1, branch="ivory", doc=edit, fromShot="take"))
    require(preview["affected"] == ["take", "offer", "catch"] and preview["reused"] == ["reach"],
            "branch impact mismatch")
    require(len(lab.list(dict(q="ivory"))["scenes"]) == 0, "propagation unexpectedly committed")
    fork = lab.copy(dict(id="books", rev=1, doc=preview["doc"], fromShot="take", newId="ivory_branch"))
    require(fork["parent"]["id"] == "books" and fork["parent"]["digest"] == fingerprint(base), "broken source link")
    original = lab.get(dict(id="books", rev=1))
    require(canon(base) == canon(original["doc"]), "original project overwritten")
    for frame in fork["doc"]["shots"][1:]:
        require(frame["props"][0]["cover"] == "#BC4529" and
                frame["cast"][1]["outfitId"] == "ivory" and frame["cast"][1]["outfit"] == "月白外套",
                "identity-bound override missed")
    invalid = deepcopy(preview["doc"])
    invalid["people"][1]["height"] = 162
    refuse(lambda: lab.copy(dict(id="books", rev=1, doc=invalid, fromShot="take")), "scene_prefix")
    pinned = deepcopy(base)
    pinned["shots"][2]["locked"] = True
    lab.save(dict(id="books", rev=1, doc=pinned))
    moved = deepcopy(pinned)
    moved["shots"][1]["props"][0]["cover"] = "#225544"
    blocked = lab.propagate(dict(id="books", rev=2, branch="keep", doc=moved, fromShot="take"))
    require(blocked["affected"] == ["take"] and blocked["choices"][0]["code"] == "locked", "locked override")
    moved["shots"][2]["title"] = "changed"
    refuse(lambda: lab.copy(dict(id="books", rev=2, doc=moved, fromShot="take", branch="invalid")), "scene_locked")
    swapped = deepcopy(base)
    a, b = swapped["shots"][2]["cast"]
    a["outfit"], b["outfit"] = b["outfit"], a["outfit"]
    slots = compile_scene(swapped, "offer")["selection"]
    require([(i["id"], i["outfit"]) for i in slots if i["kind"] == "person"] ==
            [(a["id"], a["outfit"]), (b["id"], b["outfit"])], "outfit swap assigned to wrong actor")
    future = deepcopy(base)
    future["shots"][0]["previous"] = "catch"
    require(not compile_scene(future, "reach")["ready"], "later picture leaked backwards")
    changed_scope = deepcopy(base)
    changed_scope["world"] = "another-world"
    changed_scope["people"][1].update(name=changed_scope["people"][0]["name"], height=172)
    other = lab.import_doc(dict(doc=changed_scope))
    again = lab.import_doc(dict(doc=changed_scope))
    require(other["id"] != again["id"] and other["id"] != "books" and
            lab.get(dict(id="books", rev=1))["doc"]["people"][1]["height"] == 155,
            "import merged distinct entities")
    return dict(affected=preview["affected"], reused=preview["reused"], locked=blocked["choices"],
                source=fingerprint(base), branch=fingerprint(fork["doc"]), wardrobeSwap=True,
                differentWorld=True, uniqueImportedProjects=True, futureRejected=True)


def check_serialization(lab):
    doc = sample("roof")
    doc["title"] = "晴汐  · 晴溪"
    doc["people"][1]["height"] = 155.125
    doc["people"][0]["name"] = "晴溪"
    doc["shots"][0]["overrides"].update(railBase="curb", rail=70.25)
    doc["shots"][1]["cast"][1]["heightOverride"] = 165.75
    doc["shots"][2]["cast"][1]["emotion"] = None
    expected = fingerprint(doc)
    hashes = []
    for _ in range(5):
        row = lab.import_doc(dict(doc=json.loads(canon(doc))))
        doc = json.loads(canon(lab.export(dict(id=row["id"]))))
        hashes.append(fingerprint(doc))
    require(set(hashes) == {expected}, "round trip drift")
    require(len(lab.list(dict(q="晴溪"))["scenes"]) >= 5, "lookup or same-name merge")
    ref = compile_scene(doc, "stand")["geometry"]
    for unit in ("mm", "cm", "m", "mm", "cm"):
        doc = convert_units(doc, unit)
        require(compile_scene(doc, "stand")["geometry"] == ref, "unit conversion drift")
    shot = doc["shots"][1]
    old = deepcopy(doc)
    shot["cast"][1]["heightOverride"] = None
    first = diff(old, doc)["changes"]
    omitted = deepcopy(doc)
    del omitted["shots"][1]["cast"][1]["heightOverride"]
    second = diff(doc, omitted)["changes"]
    require(first[0]["op"] == "replace" and first[0]["after"] is None and second[0]["op"] == "remove" and
            "after" not in second[0], "field states collapsed")
    require(len(compile_scene(doc, "lean")["geometry"]["people"]) == 1 and
            len(compile_scene(omitted, "lean")["geometry"]["people"]) == 2, "optional override not restored")
    return dict(roundTrips=hashes, changes=first+second, unitParity=True)


def check_scope_and_time(lab):
    d = sample("library")
    d["shots"][1]["facts"] = [dict(id="f1", subject="copy-a", property="压花", value="PAST_COLOUR",
                                    status="confirmed", use="visible")]
    old = lab.new(dict(id="now_restricted", doc=d))
    assert_old = dict(id=old["id"], shot="take", rev=1)
    frozen = lab.freeze(assert_old)
    require("PAST_COLOUR" in frozen["compiled"]["draw"], "positive sharing control")
    d["shots"][1]["facts"][0]["use"] = "local_only"
    lab.save(dict(id=old["id"], rev=1, doc=d))
    refuse(lambda: lab.check_frozen(frozen), "scene_revoked")
    refuse(lambda: lab.export(assert_old), "scene_revoked")
    refuse(lambda: lab.copy(dict(id=old["id"], rev=1)), "scene_revoked")
    require("PAST_COLOUR" in str(lab.get(dict(id=old["id"], rev=1))["doc"]), "history mutated")
    require("PAST_COLOUR" not in str(lab.export(dict(id=old["id"]))), "redaction missed new export")
    require(lab.export(dict(id=old["id"], rev=1, shot="reach"))["shots"][0]["id"] == "reach",
            "unrelated frame blocked")
    locked = sample("library")
    locked["shots"][0]["locked"] = True
    lab.new(dict(id="locked", doc=locked))
    for op in ("drop", "empty_lock", "edit", "profile"):
        changed = deepcopy(locked)
        if op == "drop":
            del changed["shots"][0]
        elif op == "empty_lock":
            del changed["shots"][0]["locked"]
        elif op == "edit":
            changed["shots"][0]["request"] = "请改变手势"
        else:
            changed["people"][1]["height"] = 164
        refuse(lambda: lab.save(dict(id="locked", rev=1, doc=changed)), "scene_locked")
    locked["title"] = "旁注"
    locked["shots"][0]["title"] = "已定稿"
    locked["shots"][1]["cast"][1]["outfit"] = "临时换装"
    locked["people"][0]["height"] = 163
    allowed = lab.save(dict(id="locked", rev=1, doc=locked))
    require(allowed["rev"] == 2, "unrelated title/hidden profile blocked")
    changed = deepcopy(allowed["doc"])
    changed["shots"][0]["locked"] = False
    changed["people"][1]["height"] = 164
    require(lab.save(dict(id="locked", rev=2, doc=changed))["rev"] == 3, "failed to unlock")
    backward = sample("library")
    backward["shots"][1]["time"] = "15:01"
    require(not compile_scene(backward, "take")["ready"], "late input used by earlier clock time")
    timeline = sample("bookmark")
    timeline["shots"][1]["asOfDay"] = None
    require(compile_scene(timeline, "day64")["asOfDay"] == 64, "missing effective date")
    source = lab.new(dict(id="timeflow", doc=timeline))
    after = deepcopy(timeline)
    after["shots"][1]["props"][0]["cover"] = "#98634D"
    fork = lab.propagate(dict(id=source["id"], rev=1, doc=after, fromShot="day64"))
    require(fork["affected"] == ["day64", "today"] and fork["reused"] == ["day13", "lookback"],
            "sibling recollection changed or descendant skipped")
    return dict(scopes="read-only history, unrelated frame unaffected", lockedRefusals=4, manualUnlock=True,
                clockReverseBlocked=True, timeFlow=fork["affected"], timePreserved=fork["reused"])


def run(work, out):
    source = check_source()
    start = time.monotonic()
    report = dict(source=source, cases={})
    cases = report["cases"]
    with open_lab(work/"scene-a") as lab:
        scene = lab.new(dict(sample="roof", id="terrace"))
        old_snapshot = lab.freeze(dict(id=scene["id"], rev=1, shot="stand"))
        old_png = pixels(render_frozen(old_snapshot))
        changed = deepcopy(scene["doc"])
        changed["people"][1]["height"] = 165
        edited = lab.save(dict(id="terrace", rev=1, doc=changed))
        require(edited["rev"] == 2 and edited["doc"]["people"][1]["revision"] == 2, "profile revision")
        refuse(lambda: lab.save(dict(id="terrace", rev=1, doc=changed)), "conflict")
        refuse(lambda: lab.save(dict(id="terrace", rev=True, doc=changed)), "revision_required")
        refuse(lambda: lab.get(dict(id="terrace", rev=99)), "scene_not_found")
        refuse(lambda: lab.new(dict(id="terrace", sample="blank")), "duplicate")
        invalid = lab.new(dict(sample="blank"))
        refuse(lambda: lab.freeze(dict(id=invalid["id"], rev=1)), "request_empty")
        require(lab.check_frozen(old_snapshot) and pixels(render_frozen(old_snapshot)) == old_png, "frozen input moved")
        cases["serialization"] = check_serialization(lab)
        cases["privacy"] = check_privacy(lab)
        cases["branch"] = check_branch(lab)
        cases["scopeAndTime"] = check_scope_and_time(lab)
        cases["w1"] = check_snapshots(lab)
        def race(i):
            d = deepcopy(edited["doc"])
            d["title"] += "·"+str(i)
            try:
                return lab.save(dict(id="terrace", rev=2, doc=d))["rev"]
            except Fault as ex:
                return ex.code
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(race, range(12)))
        require(results.count(3) == 1 and results.count("conflict") == 11, "optimistic revision collision")
        cases["concurrency"] = dict(callers=12, accepted=1, conflicts=11)
        counts = verify_scenes(lab.db.db, lab.db)
        active = lab.get(dict(id="terrace"))
        home_identity = lab.db.workspace_id
        require(lab.db.db.execute("SELECT count(*) FROM external_actions").fetchone()[0] == 0, "unexpected charges")
    with open_lab(work/"scene-a") as lab:
        require(lab.db.workspace_id == home_identity and lab.get(dict(id="terrace")) == active, "cold reopen drift")
        require(lab.check_frozen(old_snapshot) and pixels(render_frozen(old_snapshot)) == old_png, "historic replay changed")
        require(fingerprint(lab.get(dict(id="ivory_branch"))["doc"]) == cases["branch"]["branch"], "branch changed")
        require(verify_scenes(lab.db.db, lab.db) == counts, "inventory drift")
        cases["reopen"] = dict(sameWorkspace=True, counts=counts, frozenRGB=old_png, oldNominal=155, newNominal=165)
        # Rollback-only corruption probes target this fresh throwaway Journal exclusively.
        try:
            with lab.db.tx() as tx:
                tx.execute("DELETE FROM scene_revisions WHERE project='terrace' AND rev=1")
                cases["missing"] = refuse(lambda: lab.check_frozen(old_snapshot, tx=tx), "archive_mismatch")
                raise InterruptedError
        except InterruptedError:
            pass
        try:
            with lab.db.tx() as tx:
                tx.execute("UPDATE scene_revisions SET proof='wrong' WHERE project='terrace' AND rev=2")
                cases["tampered"] = refuse(lambda: verify_scenes(tx, lab.db), "archive_mismatch")
                raise InterruptedError
        except InterruptedError:
            pass
        require(verify_scenes(lab.db.db, lab.db) == counts, "rollback failed")
        local_export = lab.export(dict(id="terrace", rev=3))
    with open_lab(work/"scene-b") as restored:
        cases["otherWorkspace"] = refuse(lambda: restored.check_frozen(old_snapshot), "scene_workspace")
        row = restored.import_doc(dict(doc=local_export))
        require(fingerprint(local_export) == fingerprint(row["doc"]), "new workspace import drift")
        cases["newLibrary"] = fingerprint(local_export)
    require(source == check_source(), "scene implementation changed during audit, repeat")
    report.update(status="pass", seconds=round(time.monotonic()-start, 3), providers=0, remoteActions=0,
                  limitations="Local Journal and compiler only. No browser, real provider, LCA or artistic scoring.")
    if out:
        out.mkdir(exist_ok=False)
        (out/"records.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    def network_off(event, _):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("Network calls are not part of this audit")
    sys.addaudithook(network_off)
    with tempfile.TemporaryDirectory(prefix="p07-scene-data-", dir=os.environ["TEMP"]) as folder:
        report = run(Path(folder), args.out)
    print(json.dumps(dict(status=report["status"], seconds=report["seconds"], cases=len(report["cases"]))))
