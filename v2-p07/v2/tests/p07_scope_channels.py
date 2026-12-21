"""C3. Two private scenes on the same revision, actual node channels and public isolation.

Use a disposable sibling copy of v2 or v2 itself, private Python -I -B -X utf8.
Set TEMP and TMP to <repo>/.local/<run>/channel/tmp. Pass --run <run> --tag <fresh name>.
No model configuration. Do not print payloads, session material, or marker values.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import sys
import time
from contextlib import closing

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from p07_support import App, PY, V, fingerprint, hash_value, version
from p07_qa_lab import instance_start, owned_paths, port_free, require, sha, wire

sys.path.insert(0, str(V))
from atelier2.control import descriptor, visit
from atelier2.common import EDITION_MARK
import render

HOST, PORT = "127.0.0.1", 19282
PROJECT = "channel_checks"
STAGES = ("main", "repair", "fallback")
CH = ("director", "draw", "judge")
MARKS = ("local", "director", "draw", "judge", "visible", "face", "privateClothes",
         "visibleClothes", "actorClothes", "reachMood", "offerMood", "receiverMood",
         "reachCue", "offerCue", "reachNote", "offerNote")
KEYS = ("reach", "offer")


def network(event, args):
    if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto"):
        target = args[:2] if event == "socket.getaddrinfo" else args[-1]
        if target != (HOST, PORT):
            raise PermissionError("Only the assigned local loopback is permitted")
    if event in ("socket.gethostbyname", "socket.gethostbyaddr"):
        raise PermissionError("No name resolution")


def match(value, marks):
    raw = value if isinstance(value, bytes) else wire(value)
    return sorted(k for k, v in marks.items() if v.encode() in raw)


def expected(key, role):
    names = {"actorClothes", "visible", role}
    if key == "offer":
        names.update(("face", "visibleClothes"))
    if role != "judge":
        names.update((key + "Mood", key + "Cue"))
        if key == "offer":
            names.add("receiverMood")
    if role == "director":
        names.add(key + "Note")
    return names


def source(app, folder, marks):
    doc = app.cli("scene", "new", "--sample", "library", "--id", PROJECT)["doc"]
    require(doc["distribution"] == "local_only", "sample scope")
    doc["people"][0]["appearance"] = "可辨认发夹 " + marks["face"]
    for key, index in (("reach", 0), ("offer", 2)):
        frame = doc["shots"][index]
        require(frame["id"] == key, "sample shot order")
        receiver, actor = frame["cast"]
        if key == "reach":
            receiver.update(outfit=marks["privateClothes"])
            actor.update(x=18.5, depth=3.25)
        else:
            receiver.update(x=-44.25, depth=9.25, outfit="袖套 " + marks["visibleClothes"],
                            emotion="停顿 " + marks["receiverMood"])
            actor.update(x=40.5, depth=-6.75)
        actor.update(outfit="青外套 " + marks["actorClothes"], emotion="专注 " + marks[key + "Mood"])
        frame["performance"] = ["手部放松 " + marks[key + "Cue"]]
        frame["suggestions"] = ["机位建议 " + marks[key + "Note"]]
        frame["facts"] = [
            dict(id="note-" + role, subject="copy-a", property="线索-" + role, status="confirmed",
                 value=marks[role], use="nodes" if role in CH else "local_only" if role == "local" else "visible",
                 **({"nodes": [role]} if role in CH else {}))
            for role in ("visible", "local", *CH)]
    path = folder / "两幕.json"
    path.write_bytes(wire(doc))
    saved = app.cli("scene", "edit", PROJECT, "--expect", 1, "--file", path)
    actual = app.cli("scene", "show", PROJECT, "--rev", 2)
    require(saved["rev"] == 2 and saved["doc"] == actual["doc"] and
            match(actual["doc"], marks) == sorted(marks), "marker controls in private project")
    for i in (0, 2):
        require(actual["doc"]["shots"][i]["facts"] == doc["shots"][i]["facts"],
                "facts changed by save")
    return saved


def check_exports(app, folder, marks, report):
    for key in (*KEYS, "all"):
        path = folder / (key + ".json")
        args = ["--shot", key] if key in KEYS else []
        app.cli("scene", "export", PROJECT, "--rev", 2, *args, "--file", path)
        doc = json.loads(path.read_bytes())
        want = set().union(*(expected(k, "director") for k in (KEYS if key == "all" else [key])))
        want.discard("director")
        actual = match(doc, marks)
        report["exports"][key] = dict(sha256=fingerprint(path), observed=actual, expected=sorted(want),
                                      scope=doc["distribution"], frames=[s["id"] for s in doc["shots"]])
        require(actual == sorted(want) and doc["distribution"] == "local_only", "portable content " + key)
        for shot in doc["shots"]:
            if shot["id"] == "reach":
                require(shot["cast"][0] == {"id": "taozi", "visible": False}, "hidden clothing")
            if shot["id"] in KEYS:
                require(match(shot["facts"], marks) == ["visible"], "portable fact clipping")


def location(c, key, info):
    pos = [(p["id"], p["xCm"], p["depthCm"]) for p in c["geometry"]["people"]]
    expected_pos = ([("qingxi", 18.5, 3.25)] if key == "reach" else
                    [("taozi", -44.25, 9.25), ("qingxi", 40.5, -6.75)])
    prop = next(obj for obj in c["geometry"]["props"] if obj["id"] == "copy-a")
    selected = [i["id"] for i in c["selection"]]
    info.update(positionCm=pos, expectedPositionCm=expected_pos, selected=selected,
                book={k: prop.get(k) for k in ("holder", "location", "version")})
    require(pos == expected_pos and selected == [p[0] for p in pos] + ["library-a", "copy-a"],
            "actors or selection " + key)
    require((prop["holder"], prop["location"], prop["version"]) ==
            ((None, "shelf", 1) if key == "reach" else ("qingxi", "hand", 2)), "holder " + key)
    statement = "甲册当前无人持有" if key == "reach" else "甲册当前由晴汐持有"
    sight = "第一人称" if key == "reach" else "第三人称"
    for role in CH:
        text = c[role]
        require(statement in text and sight in text and ("桃子" in text) == (key == "offer"),
                "perspective and holder " + role)
        for who, x, z in pos:
            name = "桃子" if who == "taozi" else "晴汐"
            require((f"{name}站在 X={x} cm、Z={z} cm" in text) == (role != "judge"),
                    "layout " + role)


def observe(app, folder, saved, key, marks, report):
    args = [PROJECT, "--rev", 2, "--shot", key, "--flow", "shot_guided", "--flow-rev", 1,
            "--variant", "D", "--outcome", "fallback"]
    plan = app.cli("scene", "estimate", *args)
    require(plan["count"] == 0 and not plan["actions"], "local route only")
    require(not {"local", "privateClothes"}.intersection(match(plan, marks)), "plan disclosure")
    job = app.cli("scene", "run", *args)
    row = app.cli("run", "show", job["id"], "--wait", 55)
    info = report["frames"][key] = dict(run=row["id"], state=row["state"], nodes={}, batches=[],
                                       actions=len(row["actions"]), counts=row["counts"])
    require(row["state"] == "delivered" and row["seal"] == plan["seal"] and not row["actions"],
            "local execution " + key)
    snap = row["sceneBinding"]["snapshot"]
    c = snap["compiled"]
    require(snap["id"] == PROJECT and snap["rev"] == 2 and snap["digest"] == saved["digest"]
            and snap["shot"] == key and c == plan["scenePlan"]["compiled"] and not c["externalAllowed"],
            "bound snapshot " + key)
    location(c, key, info)
    info.update(sha256=row["sha256"], project=snap["digest"], compiled=c["digest"],
                trace=hash_value(row["trace"]), wholeRecordMarkers=match(row, marks))
    require(not {"local", "privateClothes"}.intersection(match(row, marks)), "private note in result")
    if key == "reach":
        require(not {"face", "visibleClothes"}.intersection(match(row, marks)), "observer in row")
    steps = {x["id"]: x for x in row["trace"] if x["status"] == "completed"}
    brief = steps["brief"]
    require(brief["detail"]["selected"] == c["selection"], "node reference selection")
    for role, plug in zip(CH, ("direction", "text", "checks")):
        require(brief["outputs"][plug]["text"] == c[role] and
                set(match(c[role], marks)) == expected(key, role), "brief role " + role)
    roles = {"director": "director", "guide": "draw", "draft": "draw", "main": "draw",
             "main_gate": "draw", "repair": "draw", "repair_gate": "draw",
             "fallback_draft": "draw", "fallback_refine": "draw",
             **{stage + "_jury": "judge" for stage in STAGES}}
    for node, role in roles.items():
        ports = {name: item["text"] for name, item in steps[node]["inputs"].items()
                 if isinstance(item, dict) and isinstance(item.get("text"), str)}
        require(ports, "node must receive text " + node)
        received = set(match(ports, marks))
        want = expected(key, role)
        # The draft may carry the optional camera cue through its director's treatment.
        if node == "draft" and key + "Note" in received:
            want.add(key + "Note")
        item = info["nodes"][node] = dict(role=role, ports={name: dict(sha256=sha(value.encode()), markers=match(value, marks))
                                                          for name, value in ports.items()}, expected=sorted(want),
                                         observed=sorted(received), extra=sorted(received-want),
                                         missing=sorted(want-received))
        if node not in ("draft", "repair", "fallback_draft"):
            require(ports.get("text") == c[role], "actual " + node + " prompt differs from channel")
        if node in ("draft", "main", "repair", "fallback_draft", "fallback_refine"):
            text = ports["text"]
            if node == "draft" and "brief" in ports:
                require(ports["brief"] == c["draw"] and not match(text, marks),
                        "separate drawing brief and director advice")
                text = ports["brief"] + "\n" + text
            actual_hash = steps[node]["detail"]["prompt"]
            require(hash_value(text) == actual_hash, "effective drawing prompt " + node)
            item.update(effectivePrompt=actual_hash, matchesEffectiveInput=True)
        if received != want:
            report["differences"].append(dict(shot=key, node=node, extra=item["extra"], missing=item["missing"]))
    require(steps["director"]["outputs"]["text"] == steps["draft"]["inputs"]["text"],
            "director output to draft")
    for gate, child in (("main_gate", "repair"), ("repair_gate", "fallback_draft")):
        require(steps[gate]["outputs"]["fallbackText"]["text"] == steps[child]["inputs"]["text"]["text"],
                "rejection feedback")
    guide_path = folder / (key + "-guide.png")
    app.cli("scene", "guide", PROJECT, "--rev", 2, "--shot", key, "--variant", "D", "--file", guide_path)
    guide = steps["guide"]["outputs"]["image"]
    require(guide == steps["draft"]["inputs"]["image"] and guide["sha256"] == fingerprint(guide_path)
            and not match(guide_path.read_bytes(), marks), "guide attachment")
    info["guide"] = guide["sha256"]
    groups = row["reviewBatches"]
    require([g["stage"] for g in groups] == list(STAGES) and [g["accepted"] for g in groups] ==
            [False, False, True], "three actual local review stages")
    for stage, producer, group in zip(STAGES, ("main", "repair", "fallback_refine"), groups):
        candidate = group["candidates"][0]["sha256"]
        require(candidate == steps[producer]["outputs"]["image"]["sha256"] and group["seatCount"] == 3,
                "candidate stage " + stage)
        info["batches"].append(dict(stage=stage, sha256=candidate, accepted=group["accepted"],
                                    seats=group["seatCount"], votes=group["ticketsHash"]))
    image, mime = visit(app.home, "/api/runs/" + job["id"] + "/image")
    require(mime == "image/png" and sha(image) == row["sha256"] == info["batches"][-1]["sha256"]
            and not match(image, marks), "owner image and approved candidate")
    return job["id"]


def check_redacted_twin(app, folder, saved, marks, report):
    """Change only local facts and the invisible observer clothing, then compare actual guide bytes."""
    doc = deepcopy(saved["doc"])
    for index in (0, 2):
        frame = doc["shots"][index]
        frame["facts"] = [f for f in frame["facts"] if f["use"] != "local_only"]
    del doc["shots"][0]["cast"][0]["outfit"]
    require(set(match(doc, marks)) == set(marks) - {"privateClothes", "local"}, "redacted control")
    path = folder / "对照.json"
    path.write_bytes(wire(doc))
    twin = app.cli("scene", "edit", PROJECT, "--expect", 2, "--file", path)
    require(twin["rev"] == 3 and twin["digest"] != saved["digest"], "distinct comparison revision")
    for key in KEYS:
        dest = folder / (key + "-filtered.png")
        app.cli("scene", "guide", PROJECT, "--rev", 3, "--shot", key, "--variant", "D", "--file", dest)
        digest = fingerprint(dest)
        require(digest == report["frames"][key]["guide"], "private fields changed image")
        report["frames"][key].update(controlGuide=digest, privateControlsSameBytes=True)
    require(app.cli("scene", "show", PROJECT, "--rev", 2)["doc"] == saved["doc"], "source revision drift")


def check_public(app, private_ids, marks, report):
    client = render.Client(app.home, time.monotonic() + 35)
    require(client.port == PORT, "unexpected public service")
    responses = report["public"] = []
    blocked_fields = {"trace", "snapshot", "path", "reviewBatches", "request", "sceneBinding",
                      "sceneBody", "orderResolution", "ticket", "votes", "critique", "model", "actions"}

    def check(label, endpoint, statuses=(200,), **kw):
        status, result = client.get_or_submit(endpoint, expect_statuses=statuses, **kw)
        binary = isinstance(result, bytes)
        raw = result if binary else wire(result)
        require(not match(raw, marks) and not any(rid.encode() in raw for rid in private_ids),
                "private evidence visible on public response")
        if not binary:
            require(not (set(result) & blocked_fields), "public fields")
            if status == 404:
                require(set(result) == {"code", "error"}, "private error shape")
        responses.append(dict(check=label, status=status, bytes=len(raw), digest=sha(raw),
                              fields=sorted(result) if not binary else [], markerCount=0))
        return result

    caps = check("capabilities", render.CAPS)
    require(caps["target"]["mode"] == "local" and "legacy" in caps["schemas"], "local default only")
    for key, rid in zip(KEYS, private_ids):
        for path in ("", "/image", "/artifacts"):
            check(key + (" status" if not path else path), render.RENDER + "/" + rid + path, (404,))
    body = wire(dict(request="合成对照，浅色墙面一盏小灯。"))
    params = dict(key="channel-" + secrets.token_hex(10), body=body)
    public = check("independent legacy control", render.RENDER, (202,), **params)
    rid = public["id"]
    require(rid not in private_ids, "private/public collision")
    same = check("lookup", render.LOOKUP, **params)
    require(rid == same["id"], "lookup changed order")
    number = 0
    while True:
        number += 1
        public = check("public status", render.RENDER + "/" + rid)
        if public["state"] not in ("queued", "running"):
            break
        require(number < 80, "public control timed out")
        time.sleep(0.2)
    require(public["state"] == "delivered", "legacy control did not deliver")
    public_image = check("public image", render.RENDER + "/" + rid + "/image", image=True)
    render.verify_png(public, public_image)
    require(sha(public_image) == public["sha256"] and
            all(public["sha256"] != frame["sha256"] for frame in report["frames"].values()),
            "control PNG reused a private output")
    require(not app.cli("run", "show", rid)["actions"], "control had model activity")


def counts(app):
    path = app.home / "atelier.sqlite"
    require(path.is_file() and path.stat().st_nlink == 1 and path.resolve() == path, "synthetic ledger")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return {key: db.execute("SELECT count(*) FROM " + key).fetchone()[0]
                for key in ("runs", "scene_projects", "scene_revisions", "external_actions")}


def test(folder, report):
    app = App(folder, PORT)
    require(app.home.parent == folder and not app.home.exists(), "fresh home")
    report["cli"] = app.calls
    launch = app.start()
    pid, born, identity = app.pid, instance_start(app.pid), descriptor(app.home)
    report["process"] = dict(pid=pid, created=born, port=app.port)
    try:
        require(not launch["reused"] and launch["url"] == f"http://{HOST}:{PORT}" and app.port == PORT
                and identity["pid"] == pid and born and visit(app.home) == identity, "private instance")
        require((app.home / "edition.p07").read_bytes() == EDITION_MARK, "edition marker")
        report["workspaceDigest"] = sha(visit(app.home, "/api/state")["workspaceId"].encode())
        before = report["before"] = counts(app)
        require(not any(before[k] for k in ("scene_projects", "scene_revisions", "external_actions")), "nonempty")
        marks = {key: "ZY" + secrets.token_hex(7) for key in MARKS}
        report["sourceMarkers"] = {k: sha(v.encode()) for k, v in marks.items()}
        saved = source(app, folder, marks)
        check_exports(app, folder, marks, report)
        private = [observe(app, folder, saved, key, marks, report) for key in KEYS]
        require(report["frames"]["reach"]["guide"] != report["frames"]["offer"]["guide"],
                "different spatial setups gave identical guides")
        report["privateLedger"] = counts(app)
        require(report["privateLedger"] == dict(before, scene_projects=1, scene_revisions=2, runs=before["runs"]+2),
                "private ledger mismatch")
        check_redacted_twin(app, folder, saved, marks, report)
        check_public(app, private, marks, report)
        report["after"] = counts(app)
        require(report["after"] == dict(report["privateLedger"], scene_revisions=3, runs=before["runs"]+3),
                "public ledger mismatch")
        for key, rid in zip(KEYS, private):
            old = app.cli("run", "show", rid)
            require(report["frames"][key]["trace"] == hash_value(old["trace"]), "historical trace changed")
        report["consistentHistory"] = True
        report["passed"] = not report["differences"]
    finally:
        require(descriptor(app.home) == identity and instance_start(pid) == born and born
                and app.home.parent == folder and app.home.resolve() == app.home, "stop ownership")
        app.stop()
        deadline = time.monotonic() + 12
        while instance_start(pid) == born and time.monotonic() < deadline:
            time.sleep(0.12)
        require(instance_start(pid) != born, "server still alive")
        port_free(PORT)
        report["process"].update(exited=True, portReleased=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", args.run)
            and re.fullmatch(r"[a-z][a-z0-9-]{0,36}", args.tag), "scoped labels")
    root = V.parents[1]
    require(V.parent.name == "v2-p07" and V.name in ("v2", ".check-channels")
            and Path(sys.executable).resolve() == PY.resolve() and sys.flags.isolated and sys.dont_write_bytecode
            and sys.flags.utf8_mode and __debug__, "private interpreter and isolated flags")
    temp = root / ".local" / args.run / "channel" / "tmp"
    out = root / "runs" / args.run / "independent" / "channels"
    for path in (temp, out):
        owned_paths(path)
    require(temp.is_dir() and temp.drive.upper() == "D:" and
            all(Path(os.environ[key]).resolve() == temp for key in ("TEMP", "TMP")), "dedicated temporary path")
    sys.addaudithook(network)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind((HOST, PORT))
        server.listen(1)
        with socket.create_connection((HOST, PORT), 3) as probe, server.accept()[0] as accepted:
            require(accepted.getpeername()[0] == HOST and probe.getpeername() == (HOST, PORT), "loopback check")
    out.mkdir(exist_ok=True)
    file = out / (args.tag + ".json")
    folder = temp.parent / args.tag
    require(not file.exists() and not folder.exists(), "fresh output and temporary paths only")
    folder.mkdir()
    marker = secrets.token_hex(12)
    (folder / "owner").write_text(marker, encoding="ascii")
    began = time.monotonic()
    report = dict(scope="Single Windows synthetic home, actual CLI, local NodeTool, simulated judgements, "
                      "public Render readback plus one unrelated local control. No external services or author.",
                  started=datetime.now(timezone.utc).isoformat(), version=version(), script=fingerprint(HERE),
                  sources={name:fingerprint(V/name) for name in ("atelier2/proof_nodes.py", "atelier2/scene_service.py",
                           "atelier2/scenelab_compile.py", "atelier2/scenelab_exchange.py", "render.py")},
                  tag=args.tag, frames={}, exports={}, differences=[], passed=False)
    try:
        test(folder, report)
        require(version() == report["version"], "code changed while testing")
    except Exception as exc:
        report["passed"] = False
        report["failure"] = type(exc).__name__
        raise
    finally:
        import shutil
        if report.get("process", {}).get("exited"):
            owned_paths(folder)
            require(folder.parent == temp.parent and folder.resolve() == folder and
                    (folder / "owner").read_text("ascii") == marker, "temporary directory ownership")
            shutil.rmtree(folder)
            report["temporaryRemoved"] = not folder.exists()
        report["elapsedSec"] = round(time.monotonic() - began, 3)
        encoded = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        require(len(encoded) + sum(f.stat().st_size for f in out.glob("*") if f.is_file()) < 1024*1024,
                "evidence exceeds cap")
        with file.open("xb") as handle:
            handle.write(encoded)
        print(json.dumps({k:report.get(k) for k in ("tag", "passed", "differences", "process",
                                                     "temporaryRemoved", "elapsedSec")}), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
