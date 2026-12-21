"""Regression for projected generic props. Includes a real three-seat local run with --live."""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

from PIL import ImageChops

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from atelier2.scenelab import compile_scene, render_scene, sample
from p07_sequence_acceptance import Server, PY, digest, local_network, require, rgb, sha, source, visit, write

MARKS = {k: "P07_PROP_SCOPE_" + k.upper() for k in ("director", "draw", "judge", "local")}


def shelves():
    doc = sample("library")
    doc["shots"] = [doc["shots"][0]]
    doc.update(title="蓝色资料夹 · 两件", event="storage-visit", world="harbour")
    doc["place"].update(name="海岸档案室", shelf=191.5)
    doc["people"][1].update(name="晨", height=157.5, reach=188.75, appearance="短发")
    frame = doc["shots"][0]
    frame.update(request="看晨踮脚伸手去够高处一个资料夹，两只蓝夹都留在架上。",
                 title="档案室上架", must=[], forbid=[], occlude=[], suggestions=[], camera=dict(mode="ortho", height=98))
    frame["cast"][1].update(x=30, action="伸手去够", emotion="专注", outfit="浅绿色开衫")
    doc["objects"] = [dict(id="case-"+key, kind="prop", name="资料夹"+str(i+1),
                           model="同款资料夹", status="confirmed", version=1) for i, key in enumerate("xy")]
    frame["props"] = [dict(id=e["id"], visible=True, cover="#3366AA", location="shelf", holder=None)
                      for e in doc["objects"]]
    return doc


def pigment(im, pos, *, blue=False):
    x,y = map(round, pos)
    with im.crop((x-14, y-22, x+14, y+22)) as area:
        pixels = area.getcolors(maxcolors=area.width*area.height)
        if blue:
            return sum(n for n,(r,g,b) in pixels if b-g > 24 and g-r > 14)
        return sum(n for n,colour in pixels if colour == (51, 102, 170))


def centres(doc):
    c = compile_scene(doc)
    return [p["centrePx"] for p in c["geometry"]["props"]]


def offline(doc, out):
    result = {}
    c = compile_scene(doc)
    require(c["ready"] and "同款资料夹" in c["draw"] and all(id in c["draw"] for id in ("资料夹1", "资料夹2")),
            "both objects must be described")
    require(any("4 cm" in a for a in c["geometry"]["assumptions"]), "default lift must be disclosed")
    require(c["geometry"]["people"][0]["reach"]["maxCm"] == 192.75, "reaching height drift")
    positions = centres(doc)
    with render_scene(doc) as visible:
        counts = [pigment(visible, p) for p in positions]
        require(min(counts) > 280, "missing pair of generic shelf props")
        result["visible"] = dict(centres=positions, correctColourCounts=counts)
        if out:
            visible.save(out/"shelf.png")
        hidden = deepcopy(doc)
        for prop in hidden["shots"][0]["props"]:
            prop.update(visible=False)
        with render_scene(hidden) as control:
            background = [pigment(control, p) for p in positions]
            require(not any(background), "hidden item still drawn")
            delta = ImageChops.difference(visible, control).getbbox()
            require(delta and delta[0] > 560 and delta[2] < 746 and delta[3] < 125, "unrelated shelving changed")
            result["hidden"] = dict(correctColourCounts=background, differenceBounds=delta)
            if out:
                control.save(out/"hidden.png")
    for step in ("reverse", "perspective", "held", "ground", "bookmark", "unplaced"):
        case = deepcopy(doc)
        scene = case["shots"][0]
        actor = scene["cast"][1]
        item = scene["props"][0]
        if step == "reverse":
            scene["camera"]["reverse"] = True
        if step == "perspective":
            scene["camera"].update(mode="perspective", fov=38, distance=490, height=110)
            actor["depth"] = -47
        if step == "held":
            actor.update(pose="hold")
            item.update(holder="qingxi", location="hand")
        if step == "ground":
            item.update(location="ground")
        if step == "bookmark":
            case["objects"][0]["kind"] = "bookmark"
            item["hole"] = True
        if step == "unplaced":
            item.pop("location")
        plan = compile_scene(case)
        props = plan["geometry"]["props"]
        with render_scene(case) as im:
            if step == "unplaced":
                require(props[0]["centrePx"] is None and any(
                    w["code"] == "prop_position_unknown" for w in plan["issues"]), "undeclared missing pose")
                result[step] = "prop_position_unknown"
                continue
            values = [pigment(im, p["centrePx"]) for p in props]
            require(min(values) > 70, f"{step} prop ink missing {values}")
            result[step] = dict(counts=values, points=[p["centrePx"] for p in props])
            if out and step in ("held", "ground", "perspective"):
                im.save(out/(step+".png"))
    feet = deepcopy(doc)
    feet["shots"][0]["cast"][1]["toeLift"] = 0
    require(compile_scene(feet)["geometry"]["people"][0]["reach"]["maxCm"] == 188.75, "explicit zero dropped")
    result["maxReach"] = dict(nominal=188.75, explicitZero=188.75, defaultRise=4, schematic=192.75)
    return result


def check_ports(steps, compiled):
    director, draft = steps["director"], steps["draft"]
    advice, brief = draft["inputs"]["text"], draft["inputs"]["brief"]
    ports = {"director.text": director["inputs"]["text"], "draft.text": advice, "draft.brief": brief,
             "main.text": steps["main"]["inputs"]["text"], "main_jury.text": steps["main_jury"]["inputs"]["text"]}
    actual = {k: [scope for scope, mark in MARKS.items() if mark in port["text"]] for k, port in ports.items()}
    require(actual == {"director.text": ["director"], "draft.text": [], "draft.brief": ["draw"],
                       "main.text": ["draw"], "main_jury.text": ["judge"]}, "scoped text escaped its port")
    require(ports["director.text"]["text"] == compiled["director"] and advice == director["outputs"]["text"]
            and brief == steps["brief"]["outputs"]["text"] == ports["main.text"]
            and brief["text"] == compiled["draw"] and "同款资料夹" in brief["text"]
            and ports["main_jury.text"]["text"] == compiled["judge"]
            and "资料夹2" in ports["main_jury.text"]["text"], "prop missing or wrong downstream text")
    note = draft["detail"]
    require(note["prompt"] == digest(brief["text"] + "\n" + advice["text"])
            and note["brief"] == digest(brief) and note["advice"] == digest(advice),
            "effective draft text does not match brief and advice")
    return dict(markers=actual, prompt=note["prompt"], brief=note["brief"], advice=note["advice"])


def live(root, out, doc, report):
    (root/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
    app = Server(root, "studio", report)
    try:
        app.start(19349)
        for scope, marker in MARKS.items():
            doc["shots"][0]["facts"].append(dict(
                id="scope-" + scope, subject="case-x", property="lane-" + scope,
                status="confirmed", value=marker, use="local_only" if scope == "local" else "nodes",
                **({} if scope == "local" else {"nodes": [scope]})))
        fixture = root/"synthetic.json"
        write(fixture, doc)
        app.cli("scene", "import", "--file", fixture, "--id", "store")
        saved = app.cli("scene", "show", "store")["doc"]
        require(saved["shots"][0]["facts"] == doc["shots"][0]["facts"], "marker controls changed")
        report["customPreview"] = []
        for w, h in ((824, 512), (609, 923), (1800, 1200)):
            frame = app.post("compile", dict(doc=doc, shot="reach", width=w, height=h, image="guide"))
            raw = base64.b64decode(frame["image"]["png"], validate=True)
            g = frame["geometry"]
            expected = [(w/2+(x-600)*h/800, y*h/800) for x,y in centres(doc)]
            actual = [p["centrePx"] for p in g["props"]]
            with rgb(raw) as plate:
                require(plate.size == (w, h) and sha(raw) == frame["image"]["sha256"], "preview PNG drift")
                counts = [pigment(plate, p) for p in actual]
            report["customPreview"].append(dict(output=[w,h], geometry=[g["width"],g["height"]],
                                                expected=expected, observed=actual, pigment=counts, image=sha(raw)))
            require((w,h) == (g["width"],g["height"]) and min(counts) > 70 and all(
                abs(x-a)+abs(y-b) < 1e-7 for (x,y),(a,b) in zip(expected,actual)), "preview coordinates mismatch")
        for w, h in ((599, 480), (720, True), (720, 1441), (1921, 1200)):
            app.post("compile", dict(doc=doc, shot="reach", width=w, height=h, image="guide"), refused="invalid")
        plan = app.cli("scene", "estimate", "store", "--rev", 1, "--shot", "reach", "--flow", "shot_audit")
        require(not plan["actions"] and plan["count"] == 0, "not a local route")
        run = app.cli("scene", "run", "store", "--rev", 1, "--shot", "reach", "--flow", "shot_audit")
        row = app.cli("run", "show", run["id"], "--wait", 80)
        require(row["state"] == "delivered" and not row["actions"] and
                row["reviewBatches"][0]["seatCount"] == 3, "did not complete local audit")
        positions = centres(doc)
        c = row["sceneBinding"]["snapshot"]["compiled"]
        require([p["centrePx"] for p in c["geometry"]["props"]] == positions, "projection drift")
        steps = {t["id"]: t for t in row["trace"] if t["status"] == "completed"}
        report["portCheck"] = check_ports(steps, c)
        frames = []
        for node in ("draft", "main"):
            digest = steps[node]["outputs"]["image"]["sha256"]
            data, mime = visit(app.home, "/api/runs/"+run["id"]+"/artifacts/"+digest)
            require(sha(data) == digest and mime == "image/png", "wrong archive PNG")
            with rgb(data) as plate:
                counts = [pigment(plate, pos, blue=True) for pos in positions]
            require(min(counts) > 240, f"lost blue marker after {node}: {counts}")
            if out:
                (out/(node+".png")).write_bytes(data)
            frames.append(dict(node=node, image=digest, blueCounts=counts))
        require(frames[-1]["image"] == row["sha256"], "wrong reviewed image")
        report["actualWorkflow"] = dict(flow=row["flow"], record=run["id"], delivered=True, frames=frames,
                                        counts=row["counts"], ledger=app.ledger())
    finally:
        app.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--live", action="store_true", help="also exercise the real CLI and approved local server")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(exist_ok=False)
    sys.addaudithook(local_network)
    doc = shelves()
    report = {"source":source(), "test":sha(Path(__file__).read_bytes()), "cli":[], "http":[], "services":[]}
    start = time.monotonic()
    try:
        report["cases"] = offline(doc, args.out)
        if args.live:
            scratch = Path(os.environ["TEMP"]).resolve()
            require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve() and
                    PY.resolve() == Path(sys.executable).resolve(), "use dedicated D: TEMP and TMP")
            with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as directory:
                live(Path(directory).resolve(), args.out, doc, report)
        report.update(status="pass")
    except BaseException as exc:
        report.update(status="failed", code=type(exc).__name__)
        raise
    finally:
        report.update(seconds=round(time.monotonic()-start, 3))
        if args.out:
            write(args.out/"project.json", doc)
            write(args.out/"records.json", report)
    print(report["status"], report["seconds"], "live" if args.live else "offline")
