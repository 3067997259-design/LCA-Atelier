"""Bounded X3 longevity exercise using two sets of invented names, dimensions and story days.

All persistent mutations use the author CLI or authenticated loopback endpoints. The
ledger check is read-only. Dates are story data. No system clock is changed.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from copy import deepcopy
import json
from math import ceil
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
from statistics import median
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_sequence_acceptance import (Server, PY, canonical, digest, local_network, montage, require, sha,
                                     source, visit, write)
from p07_scene_routes import perform

MIB = 1024**2
MAX_TEMP = 100 * MIB
WORK = (
    ("tide", "岩潮", "鹭洲测潮资料室", ("姜季", "易琳"), (163.75, 176.25), 184.75, "west"),
    ("nova", "微光", "九栎天象资料室", ("俞清秋", "何栾"), (178.125, 158.625), 192.375, "east"),
)
COUNTS = (24, 24, 24, 24, 4)
PRIVATE = "SIMULATED-LOCAL-"


def elapsed(start):
    return round(1000 * (time.perf_counter()-start), 3)


def sizes(path):
    """Logical file lengths only. Ignore files removed by a checkpoint during enumeration."""
    total = 0
    for base, folders, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                total += os.stat(os.path.join(base, name), follow_symlinks=False).st_size
            except FileNotFoundError:
                pass
    return total


class Disk:
    def __init__(self, root):
        self.root = root
        self.samples = self.peak = 0
        self.minimum = shutil.disk_usage(root).free
        self.log = []
        self.error = None
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.monitor, daemon=True)

    def monitor(self):
        while not self.done.wait(.2):
            try:
                self.check()
            except Exception as exc:
                self.error = type(exc).__name__
                return

    def check(self):
        free, usage = shutil.disk_usage(self.root).free, sizes(self.root)
        self.samples += 1
        self.peak, self.minimum = max(usage, self.peak), min(free, self.minimum)
        require(not self.error and self.peak <= MAX_TEMP and self.minimum >= 3072*MIB,
                "temporary budget reached or monitor error")
        return free, usage

    def phase(self, name, app):
        free, usage = self.check()
        self.log.append(dict(phase=name, freeBytes=free, tempBytes=usage, homeBytes=sizes(app.home)))

    def close(self):
        self.done.set()
        self.thread.join(5)
        return dict(stepMs=200, sampledPeakBytes=self.peak, samples=self.samples, minFreeBytes=self.minimum,
                    maxTempBytes=MAX_TEMP, phases=self.log, error=self.error, stopped=not self.thread.is_alive())


def project(cohort, part, count):
    """Build independent JSON directly, without product sample helpers or IDs."""
    world, title, room, pair, heights, shelf, wall = WORK[cohort]
    people = [dict(id=f"member-{i}", name=name, height=h, reach=h+35.5, appearance="黑色短发" if i else "栗色马尾",
                   status="confirmed", measurement="直立，不含鞋底", revision=1)
              for i, (h,name) in enumerate(zip(heights, pair))]
    place = dict(id="desk", kind="library", name=room, windowWall=wall, floor=0, shelf=shelf,
                 status="confirmed", revision=1)
    obj = dict(id="case", kind="prop", name=title+"档案匣", version=1, revision=1, model="小型标本匣",
               status="confirmed")
    doc = dict(format="atelier.scene/1", title=title+"观测日志", world=world, branch="ordinary",
               event=f"logbook-{part+1}", unit="cm", distribution="local_only", place=place,
               people=people, objects=[obj], shots=[])
    for offset in range(count):
        day = 1+24*part+offset
        owner = day % 2
        cast = [dict(id=p["id"], x=(-45.75 if i == 0 else 47.5)+day%7, depth=0, visible=True,
                     pose="hold" if i == owner else "stand", support=0, shoe=1.25, lean=0,
                     action="捧起小匣" if i == owner else "注视小匣", outfit=("墨蓝风衣", "蜂蜜黄开衫")[i])
                for i, p in enumerate(people)]
        props = [dict(id="case", visible=True, location="hand", holder=people[owner]["id"],
                      cover=("#7B3F83", "#159385", "#C46F22")[day%3])]
        if offset:
            props[0]["identity"] = "same"
        marker = f"DAY-{world}-{day:03d}!"
        facts = [dict(id="stamp", subject="case", property="日签", value=marker, status="confirmed", use="visible"),
                 dict(id="memo", subject="case", property="本地编号", value=PRIVATE+marker,
                      status="confirmed", use="local_only")]
        doc["shots"].append(dict(id=f"plate-{day:03d}", title=f"第 {day} 日轮值", day=day, step=offset+1,
                                 time="15:20", view="third_person", camera=dict(mode="ortho", reverse=day%3==1),
                                 request=f"记录{pair[owner]}捧起{title}档案匣时两位值班员的站位。",
                                 previous=f"plate-{day-1:03d}" if offset else None, cast=cast, props=props,
                                 facts=facts, locked=False))
    return doc


def inspect_frame(app, row, index):
    doc, shot = row["doc"], row["doc"]["shots"][index]
    key = shot["id"]
    result = app.post("compile", dict(doc=doc, shot=key))
    require(result["ready"] and result["shot"] == key and not result["externalAllowed"], "not local/ready")
    require(result["asOfDay"] == shot["day"], "wrong day")
    marker = shot["facts"][0]["value"]
    for name in ("director","draw","judge"):
        require(marker in result[name] and result[name].count("DAY-") == 1, "day fact crossed a boundary")
    require(PRIVATE.encode() not in canonical(result), "local note reached compilation")
    g = result["geometry"]
    frame = shot["props"][0]
    require([q["id"] for q in result["selection"]] == ["member-0", "member-1", "desk", "case"],
            "asset selection mismatch")
    require(g["shelfCm"] == doc["place"]["shelf"] and g["window"]["wall"] == doc["place"]["windowWall"],
            "venue drift")
    require(len(g["props"]) == 1 and g["props"][0]["holder"] == frame["holder"] and
            g["props"][0]["cover"] == frame["cover"] and g["props"][0]["centrePx"], "lost holder or cover")
    for p, a, profile in zip(g["people"], shot["cast"], doc["people"]):
        projected_x = 600 + a["x"]*(800/260)*(-1 if shot["camera"]["reverse"] else 1)
        require(p["name"] == profile["name"] and p["heightCm"] == profile["height"] and
                p["outfit"] == a["outfit"] and abs(p["footPx"][0]-projected_x) < 1e-7, "cast/layout drift")
    return dict(project=row["id"], id=key, day=shot["day"], holder=frame["holder"], cover=frame["cover"],
                compiled=result["digest"], selected=[s["name"] for s in result["selection"]], layout=digest(g))


def create(app, cohort, part, count, label):
    doc = project(cohort, part, count)
    key = "notebook-"+str(part+1)
    began = time.perf_counter()
    new = app.post("new", dict(id=key, doc=doc))
    require(new["doc"] == doc and new["rev"] == 1 and new["digest"] == digest(doc), "create mismatch")
    app.report["create"].append(dict(group=label, id=key, days=[row["day"] for row in doc["shots"]],
                                     bytes=len(canonical(doc)), ms=elapsed(began), digest=new["digest"]))
    return new


def save(app, row, edited, mode):
    began = time.perf_counter()
    fresh = app.post("save", dict(id=row["id"], rev=row["rev"], doc=edited))
    unchanged = row["doc"] == edited
    require(fresh["rev"] == row["rev"]+(0 if unchanged else 1) and fresh["doc"] == edited and
            fresh["digest"] == digest(edited) and fresh["current"] == fresh["rev"], "content/revision mismatch")
    require(fresh["history"][0]["rev"] == fresh["rev"] and len(fresh["history"]) == fresh["rev"] and
            fresh["history"][0 if unchanged else 1:] == row["history"], "historical summary changed")
    app.report["edits"].append(dict(project=row["id"], world=edited["world"], action=mode, ms=elapsed(began),
                                    saved=fresh["rev"], digest=fresh["digest"], collapsed=unchanged))
    return fresh


def restore(app, current, source_rev):
    started = time.perf_counter()
    past = app.post("get", dict(id=current["id"], rev=source_rev))
    require(past["current"] == current["rev"] and past["digest"] == digest(past["doc"]), "read old revision")
    read_ms = elapsed(started)
    fresh = save(app, current, past["doc"], "restore")
    require(fresh["digest"] == past["digest"] and fresh["rev"] > current["rev"], "recovery changed content")
    app.report["recoveries"].append(dict(world=past["doc"]["world"], oldRev=source_rev, newRev=fresh["rev"],
                                         digest=fresh["digest"], readMs=read_ms, totalMs=elapsed(started)))
    return fresh


def frequent(app, first, count):
    row = first
    population = app.ledger()
    for cycle in range(count):
        index = 1+((cycle*7+5) % (len(first["doc"]["shots"])-1))
        edit = deepcopy(row["doc"])
        frame = edit["shots"][index]
        frame["cast"][0]["outfit"] = f"第 {cycle+1} 套松绿背心"
        frame["props"][0]["cover"] = f"#{(0xA8525A+cycle*0x023D71):06X}"
        if cycle == 0:
            delta = app.post("diff", dict(id=row["id"], rev=row["rev"], doc=edit))
            require(delta["affected"] == [frame["id"]] and len(delta["reused"]) == 23, "unexpected propagation")
        prior, row = row, save(app, row, edit, "edit")
        if cycle == 0:
            conflict = dict(id=row["id"], rev=prior["rev"], doc=edit)
            app.post("save", conflict, refused="conflict")
        before = app.ledger()
        row = save(app, row, deepcopy(row["doc"]), "repeat")
        require(before == app.ledger(), "identical save created history")
        if cycle % 3 == 2:
            row = restore(app, row, 1 if cycle % 2 else 2)
            require(inspect_frame(app, row, 0) == inspect_frame(app, first, 0), "restore altered day 1")
    # Hard lock and explicit unlock. The change is rejected before it can touch the scene head.
    locked = deepcopy(row["doc"])
    locked["shots"][0]["locked"] = True
    row = save(app, row, locked, "lock")
    accidental = deepcopy(locked)
    accidental["shots"][0]["cast"][0]["outfit"] = "误点玫红衬衫"
    before = app.ledger()
    app.post("save", dict(id=row["id"], rev=row["rev"], doc=accidental), refused="scene_locked")
    require(before == app.ledger(), "lock conflict persisted")
    unlocked = deepcopy(locked)
    unlocked["shots"][0]["locked"] = False
    row = save(app, row, unlocked, "unlock")
    accidental["shots"][0]["locked"] = False
    row = save(app, row, accidental, "mistake")
    require(inspect_frame(app, row, 0) != inspect_frame(app, first, 0), "accidental edit ineffective")
    recovered = restore(app, row, 1)
    require(inspect_frame(app, recovered, 0) == inspect_frame(app, first, 0), "day 1 failed to recover")
    require(app.ledger()["scene_revisions"] == population["scene_revisions"]+recovered["rev"]-1,
            "missing or surplus revisions")
    return recovered


def fork(app, row):
    before = row["doc"]
    altered = deepcopy(before)
    altered["shots"][12]["cast"][1]["outfit"] = "靛青棉袄"
    altered["shots"][12]["props"][0]["cover"] = "#8A2691"
    key = before["shots"][12]["id"]
    args = dict(id=row["id"], newId="divergent", rev=row["rev"], branch="alternative", fromShot=key, doc=altered)
    wrong = deepcopy(altered)
    wrong["shots"][11]["props"][0]["cover"] = "#889900"
    ledger = app.ledger()
    app.post("copy", dict(args, doc=wrong), refused="scene_prefix")
    require(ledger == app.ledger(), "branch prefix conflict created history")
    branch = app.post("copy", args)
    require(branch["parent"] == dict(id=row["id"], rev=row["rev"], digest=row["digest"], fromShot=key),
            "branch lost source reference")
    require(branch["doc"]["branch"] == "alternative" and branch["doc"]["shots"] == altered["shots"],
            "branch changed unselected content")
    saved = app.post("get", dict(id=row["id"]))
    require(saved["doc"] == before, "branch changed original")
    for i in (0,11,12,13,23):
        a, b = inspect_frame(app, row, i), inspect_frame(app, branch, i)
        require((a["layout"] != b["layout"]) == (i==12), "cross-branch layout contamination")
    app.report["branches"].append(dict(world=before["world"], source=branch["parent"], id=branch["id"],
                                        digest=branch["digest"], changed=[key], sampledDays=[1,12,13,14,24]))
    return branch


def exact_size(n):
    doc = project(0, 0, 48)
    for shot in doc["shots"]:
        shot["facts"] = shot["facts"][:1]  # Public-only fixture gives a byte-exact CLI round trip.
    remaining = n-len(canonical(doc))
    for shot in doc["shots"]:
        for_pad = min(remaining, 3999*3)
        shot["request"] += "图"*(for_pad//3)+"x"*(for_pad%3)
        remaining -= for_pad
        if not remaining:
            break
    require(remaining == 0 and len(canonical(doc)) == n, "failed to construct boundary input")
    return doc


def boundaries(app, base):
    info = app.report["boundaries"]
    start = app.ledger()
    args = dict(id=base["id"], rev=base["rev"])
    shots = [s["id"] for s in base["doc"]["shots"]]
    for count in (0,13):
        app.post("strip/plan", dict(args, shots=shots[:count], flow="shot_card", flowRev=1), refused="invalid")
    app.post("new", dict(id="too-many", doc=project(0, 0, 49)), refused="scene_items")
    app.post("new", dict(id=base["id"], doc=base["doc"]), refused="duplicate")
    app.post("save", dict(id=base["id"], doc=base["doc"]), refused="revision_required")
    require(start == app.ledger(), "rejected requests produced persistent changes")
    info.update(rejected=[0,13], rejectedFrames=49, rejectedDuplicate=True, missingRev=True, unchanged=True)
    ok = app.post("validate", dict(doc=project(0, 0, 48)))
    require(ok["valid"], "valid 48-frame document rejected")
    info["allowedFrames"] = 48
    # The project limit is on canonical document bytes. The transport must also allow the JSON envelope.
    length = 512*1024
    compact = exact_size(length)
    info.update(canonicalBytes=len(canonical(compact)), envelopeBytes=len(canonical(dict(doc=compact))))
    near = exact_size(length-256)
    require(app.post("validate", dict(doc=near))["valid"], "near-limit document failed")
    info.update(nearBytes=len(canonical(near)))
    require(app.post("validate", dict(doc=compact))["valid"], "exact-size document failed")
    info.update(limitAccepted=True)
    app.post("new", dict(id="over-limit", doc=exact_size(length+1)), refused="scene_length")
    require(start == app.ledger(), "oversize request persisted")
    info.update(overLimitRejected=True)


def boundary_transfer(app):
    """No extra test projects remain when running the 100-day scenario."""
    info = app.report["boundaries"]
    size = 512*1024
    edge = exact_size(size)
    source_file, exported = app.folder/"edge-in.json", app.folder/"edge-out.json"
    source_file.write_bytes(canonical(edge))
    first = app.cli("scene", "import", "--file", source_file, "--id", "edge-doc")
    require(first["doc"] == edge and first["rev"] == 1, "exact-limit CLI import")
    details = app.cli("scene", "export", "edge-doc", "--rev", 1, "--file", exported)
    data = exported.read_bytes()
    require(sha(data) == details["file_sha256"] and len(data) == size and json.loads(data) == edge,
            "round-trip size or content drift")
    again = app.cli("scene", "import", "--file", exported, "--id", "edge-again")
    require(again["digest"] == first["digest"], "CLI could not read its own exported project")
    text = data.decode("utf-8")
    posted = app.post("import-text", dict(text=text))
    require(posted["digest"] == first["digest"], "escaped text envelope changed the document")
    before = app.ledger()
    app.post("save", dict(id="edge-doc", rev=1, doc=exact_size(size+1)), refused="scene_length")
    require(app.ledger() == before, "over-limit save created a revision")
    info.update(cliInputBytes=source_file.stat().st_size, cliOutputBytes=len(data), cliDigest=details["file_sha256"],
                textEnvelopeBytes=len(canonical(dict(text=text))), importDigest=posted["digest"],
                overLimitSaveRejected=True, ledger=before)


def summarize(rows):
    ordered = sorted(rows)
    return dict(n=len(rows), medianMs=round(median(rows), 3), p95Ms=ordered[ceil(len(rows)*.95)-1],
                maximumMs=max(rows))


def clean_ledger(app):
    """The install check creates its own sample. Exclude it explicitly from author use."""
    counts = app.ledger()
    uri = (app.home/"atelier.sqlite").as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        profiles = list(db.execute("SELECT mode,flow,state,COUNT(*) FROM runs GROUP BY mode,flow,state"))
    require(not app.post("list", {})["scenes"] and counts["scene_revisions"] == counts["scene_records"] ==
            counts["scene_projects"] == counts["external_actions"] == 0 and
            profiles == [("check","sample","delivered",1)], "fresh library has unexpected history")
    app.report["cases"].setdefault("startupBaseline", {})[app.home.name] = dict(counts=counts, runs=profiles)


def deliver(app, row, i):
    key = row["doc"]["shots"][i]["id"]
    result, _, compiled, run, png = perform(app, row["id"], row["rev"], key)
    require(PRIVATE.encode() not in canonical(run["sceneBinding"]), "private notes in actual local binding")
    require(compiled["shot"] == key and compiled["asOfDay"] == row["doc"]["shots"][i]["day"],
            "workflow saw wrong story day")
    return dict(project=row["id"], revision=row["rev"], shot=key, run=result["run"],
                image=sha(png), day=compiled["asOfDay"], trace=result["trace"])


def historical(app, rows, recovered, branch, runs):
    before = app.ledger()
    for row in rows+[branch,recovered]:
        back = app.post("get", dict(id=row["id"], rev=row["rev"]))
        require(back["doc"] == row["doc"] and back["digest"] == row["digest"] and
                back["parent"] == row["parent"], "restart changed scene or branch data")
    for item in runs:
        record = visit(app.home, "/api/runs/"+item["run"])
        blob, mime = visit(app.home, "/api/runs/"+item["run"]+"/image")
        require(mime == "image/png" and record["sha256"] == item["image"] == sha(blob) and
                digest(record["trace"]) == item["trace"], "restart changed actual history")
    require(before == app.ledger(), "history check caused writes")


def exercise(main, other, disk, first, root, report):
    rows = [first]
    for part, count in enumerate(COUNTS[1:],1):
        rows.append(create(main, 0, part, count, "primary"))
    before = main.ledger()
    for row in rows:
        for idx in range(len(row["doc"]["shots"])):
            report["frames"].append(inspect_frame(main, row, idx))
        disk.phase("inspect-"+row["id"], main)
    frames = report["frames"]
    require([r["day"] for r in frames] == list(range(1,101)) and
            len({r["compiled"] for r in frames}) == 100, "not 100 independently dated frames")
    search = main.post("list", dict(q=WORK[0][3][0]))
    require(sorted(r["id"] for r in search["scenes"]) == sorted(r["id"] for r in rows),
            "project title collision or person lookup drift")
    require(before == main.ledger(), "preview persisted a change")
    print("100 ordered dates compiled and measured", flush=True)
    runs = [deliver(main, first, 12)]
    disk.phase("first-run", main)
    recovered = frequent(main, first, 15)
    branch = fork(main, recovered)
    disk.phase("frequent-edits", main)
    runs.extend([deliver(main, branch, 12), deliver(main, rows[-1], -1)])
    require(runs[0]["image"] != runs[1]["image"], "branch did not change pixels")
    future = deepcopy(rows[-1]["doc"])
    future["shots"][0]["previous"] = future["shots"][-1]["id"]
    case = main.post("compile", dict(doc=future, shot=future["shots"][0]["id"]))
    require(not case["ready"] and "future_reference" in [x["code"] for x in case["issues"]], "future leak")
    report["cases"]["timeline"] = dict(days=100, projects=list(COUNTS), futureRejected=True, runs=runs)
    public = []
    for row in [recovered, *rows[1:], branch]:
        ref = dict(id=row["id"], rev=row["rev"])
        doc = main.post("export", ref)
        require(PRIVATE.encode() not in canonical(doc) and doc["distribution"] == "local_only",
                "portable project contains private notes")
        public.append(doc)
        if row == recovered:
            offline, parsed = montage(main, row, root)
            require(offline == doc and len(parsed.plates) == 24, "offline export drift")
            disk.phase("24-plate-report", main)
    report["cases"]["primaryBeforeRestart"] = main.ledger()
    main.stop()
    disk.phase("primary-stopped", main)
    main.start(19351)
    then = time.perf_counter()
    historical(main, rows, recovered, branch, runs)
    after = restore(main, recovered, 2)
    require(after["digest"] == recovered["history"][-2]["digest"], "post-restart restore did not select r2")
    final = restore(main, after, 1)
    require(final["digest"] == first["digest"], "post-restart original digest drift")
    historical(main, rows, recovered, branch, runs)
    report["cases"]["historyAndRecoveryMs"] = elapsed(then)
    replay = deliver(main, final, 12)
    require(replay["image"] == runs[0]["image"], "recovered shot changed")
    report["cases"]["restartReplay"] = replay
    disk.phase("restored", main)
    report["cases"]["primaryClosed"] = main.ledger()
    require(main.ledger()["external_actions"] == 0, "unexpected provider call")
    main.stop()
    disk.phase("primary-complete", main)
    print("restarts, repeated recoveries and branch invariants checked", flush=True)

    other.start(19352)
    disk.phase("secondary-start", other)
    clean_ledger(other)
    different = create(other, 1, 0, 24, "secondary")
    # Reuse the exact same project and entity identifiers under different names and world.
    probe = [inspect_frame(other, different, i) for i in range(24)]
    require(all(a["id"] == b["id"] and a["selected"] != b["selected"] and a["layout"] != b["layout"]
                for a,b in zip(probe, frames)), "alternate profiles were ignored")
    secondary = frequent(other, different, 6)
    alt = fork(other, secondary)
    second_run = deliver(other, alt, 12)
    require(second_run["image"] not in [x["image"] for x in runs], "alternate group reused prior image")
    report["cases"]["alternateNames"] = dict(frames=probe, replay=second_run, world=WORK[1][0])
    disk.phase("alternate-complete", other)
    before = other.ledger()
    other.post("import", dict(id=different["id"], doc=public[0]), refused="duplicate")
    require(before == other.ledger(), "same-key import replaced other workspace")
    imported, count = [], 0
    for n, doc in enumerate(public):
        start = time.perf_counter()
        name = "transfer-"+str(n)
        new = other.post("import", dict(id=name, doc=doc))
        require(new["digest"] == digest(doc) and new["doc"] == doc and new["rev"] == 1 and not new["parent"] and
                new["origin"] == "imported", "new workspace content or history wrong")
        report["imports"].append(dict(id=name, source=doc["world"], count=len(doc["shots"]),
                                      digest=new["digest"], ms=elapsed(start)))
        imported.append(new)
        if n < len(rows):
            for idx in range(len(doc["shots"])):
                check = inspect_frame(other, new, idx)
                require(dict(check, project=frames[count]["project"]) == frames[count], "day transfer drift")
                count += 1
    require(count == 100 and other.ledger()["runs"] == before["runs"], "inconsistent transfer")
    report["cases"]["transferredDates"] = count
    for book, pos, ref in ((imported[0],12,runs[0]), (imported[-1],12,runs[1]), (imported[-2],-1,runs[2])):
        current = deliver(other, book, pos)
        require(current["image"] == ref["image"], "fresh workspace PNG drift")
        report["cases"].setdefault("replays", []).append(current)
    disk.phase("transfer-and-3-reruns", other)
    other.stop()
    other.start(19353)
    require(other.post("get", dict(id=secondary["id"]))["doc"] == secondary["doc"] and
            other.post("get", dict(id=alt["id"]))["doc"] == alt["doc"], "post-import secondary drift")
    for row in imported:
        replay = other.post("get", dict(id=row["id"]))
        require(replay["doc"] == row["doc"] and replay["rev"] == 1, "post-transfer restart drift")
    report["cases"]["secondaryClosed"] = other.ledger()
    require(other.ledger()["external_actions"] == 0, "unexpected provider call")
    other.stop()
    disk.phase("secondary-complete", other)
    phases = {r["phase"]:r["homeBytes"] for r in disk.log}
    report["net"] = dict(primary=phases["primary-complete"]-phases["primary-start"],
                         secondary=phases["secondary-complete"]-phases["secondary-start"],
                         hotEditing=phases["frequent-edits"]-phases["first-run"],
                         primaryFinal=phases["primary-complete"], secondaryFinal=phases["secondary-complete"])
    report["timing"] = dict(startup=summarize([s["startupMs"] for s in report["services"]]),
                            save=summarize([e["ms"] for e in report["edits"] if not e["collapsed"]]),
                            folded=summarize([e["ms"] for e in report["edits"] if e["collapsed"]]),
                            recover=summarize([r["totalMs"] for r in report["recoveries"]]),
                            transfer=summarize([r["ms"] for r in report["imports"]]),
                            compile=summarize([h["ms"] for h in report["http"] if h["route"]=="compile"]))


def run(root, out, only_bounds):
    (root/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
    report = dict(source=source(), tests={n:sha(Path(__file__).with_name(n).read_bytes()) for n in
                  ("p07_scene_longevity.py", "p07_sequence_acceptance.py", "p07_scene_routes.py")},
                  type="Simulated story dates on one Windows host, fresh synthetic local libraries",
                  boundsOnly=only_bounds, boundaries={}, cli=[], http=[], services=[], create=[], frames=[],
                  edits=[], recoveries=[], branches=[], runs=[], montages=[], imports=[], cases={})
    main, other = Server(root, "primary", report), Server(root, "secondary", report)
    clock, disk = time.perf_counter(), Disk(root)
    disk.thread.start()
    try:
        disk.phase("empty", main)
        main.start(19350)
        disk.phase("primary-start", main)
        clean_ledger(main)
        first = create(main, 0, 0, COUNTS[0], "primary")
        boundaries(main, first)
        if only_bounds:
            boundary_transfer(main)
        disk.phase("bounds", main)
        if not only_bounds:
            exercise(main, other, disk, first, root, report)
        require(report["source"] == source(), "implementation changed during execution")
        report["status"] = "pass"
    except BaseException as exc:
        report.update(status="failed", code=getattr(exc, "code", type(exc).__name__))
        raise
    finally:
        try:
            main.stop()
            other.stop()
            disk.phase("end", main)
        finally:
            report["temp"] = disk.close()
            report["stopped"] = all(s.get("stopped") for s in report["services"])
            report["seconds"] = round(elapsed(clock)/1000, 3)
            if not report["stopped"] or report["temp"]["error"]:
                report["status"] = "failed"
            if out:
                write(out/"records.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--bounds-only", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(local_network)
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve() and
            PY.resolve() == Path(sys.executable).resolve(), "use the separate D: test space and local interpreter")
    if args.out:
        args.out.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as directory:
        result = run(Path(directory).resolve(), args.out, args.bounds_only)
    require(result["status"] == "pass" and not Path(directory).exists(), "cleanup did not complete")
    print(json.dumps(dict(status=result["status"], frames=len(result["frames"]), runs=len(result["runs"]),
                          peakBytes=result["temp"]["sampledPeakBytes"], seconds=result["seconds"])))
