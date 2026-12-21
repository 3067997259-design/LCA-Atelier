"""Measure the visible P07 rooftop controls, table and exported PNGs on 127.0.0.1:19282.

Run private Python with -I -B -X utf8, TEMP = TMP = <repo>/.local/<run>/e1/tmp.
--run <run> --tag <new-label> [--pictures | --lean-picture | --calibrate]. All edits use the GUI.
The optional calibration pass records two frames for choosing pixel classifiers.
No geometry helper or internal application state is used as a measurement oracle.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import time

from PIL import Image

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from p07_support import App, PY, V, fingerprint, version
from p07_ui import browser, click, close, guide
from p07_revision import field, open_scene, save
from p07_qa_lab import instance_start, owned_paths, port_free, require

PORT = 19282
BASE = {
    "people.0.height": 161, "people.1.height": 155,
    "place.floor": 0, "place.curb": 20, "place.rail": 110, "place.railDepth": 24,
    "shots.0.camera.mode": "ortho", "shots.0.camera.height": 98, "shots.0.camera.distance": 460,
    "shots.0.camera.fov": 32, "shots.0.camera.reverse": False,
    "shots.0.cast.0.x": -46, "shots.0.cast.1.x": 46,
}
for k in range(2):
    for key, value in dict(depth=0, support=0, shoe=0, pose="stand", lean=0).items():
        BASE[f"shots.0.cast.{k}.{key}"] = value

STEPS = [
    ("level", "", {}),
    ("move", "people", {"shots.0.cast.1.x": 69}),
    ("raise", "people", {"shots.0.cast.1.support": 12.5}),
    ("lens", "place", {"shots.0.camera.mode": "perspective", "shots.0.camera.fov": 36,
                       "shots.0.camera.height": 104, "shots.0.camera.distance": 475}),
    ("near", "people", {"shots.0.cast.1.depth": -54.25}),
    ("foreground", "place", {"place.railDepth": -130}),
    ("rail", "place", {"place.rail": 119}),
    ("taller", "people", {"people.1.height": 162}),
    ("lean", "people", {"shots.0.cast.1.pose": "lean", "shots.0.cast.1.lean": 24}),
    ("back", "people", {"shots.0.cast.1.pose": "stand", "shots.0.cast.1.lean": 0}),
    ("fractional", "people", {"shots.0.cast.1.pose": "lean", "shots.0.cast.1.lean": 16.5}),
    ("restore", "people", {"shots.0.cast.1.pose": "stand", "shots.0.cast.1.lean": 0}),
]


def at(obj, path):
    for part in path.split("."):
        obj = obj[int(part)] if part.isdigit() else obj[part]
    return obj


def table(page):
    metrics = page.locator("#sc-metrics span").all_inner_texts()
    click(page, "ruler")
    sheet = page.locator("#modal .sc-sheet")
    sheet.wait_for()
    details = sheet.locator("details")
    require(details.count() == 2, "visible joint disclosures")
    for i in range(2):
        details.nth(i).locator("summary").click()
        details.nth(i).locator("tbody").wait_for()
    rows = sheet.locator("table").evaluate_all(
        "tables=>tables.map(t=>Array.from(t.rows,r=>Array.from(r.cells,c=>c.innerText)))")
    text = sheet.locator("p").all_inner_texts()
    close(page)
    require(len(rows) == 3 and len(rows[0]) == 3, "two visible projection rows")
    return dict(summary=metrics, explanation=text, columns=rows[0][0], people=rows[0][1:],
                joints=[{k:[a, b] for k, a, b in t[1:]} for t in rows[1:]])


def compare_png(page, app, key, rev, folder, label):
    click(page, "guide" if label == "guide" else "ruler-image")
    guide(page)
    src = page.locator("#sc-paper img").get_attribute("src")
    require(src.startswith("data:image/png;base64,"), "visible PNG")
    preview = hashlib.sha256(base64.b64decode(src.split(",")[1], validate=True)).hexdigest()
    gui, cli = (folder / f"r{rev}-{label}-{service}.png" for service in ("gui", "cli"))
    with page.expect_download() as download:
        click(page, "export-guide")
    download.value.save_as(gui)
    app.cli("scene", "guide", key, "--shot", "stand", "--rev", rev, "--file", cli,
            *(["--ruler"] if label == "ruler" else []))
    hashes = dict(preview=preview, download=fingerprint(gui), cli=fingerprint(cli))
    require(len(set(hashes.values())) == 1, f"r{rev} {label} preview/download/CLI mismatch")
    with Image.open(gui) as image:
        require(image.format == "PNG" and image.size == (1200, 800) and image.n_frames == 1, "PNG size")
        image.load()
    return gui, hashes


def pair(value):
    return [float(n) for n in value.split(",")]


def pixel_calibration(guide_path, ruler_path):
    """Search broad non-overlapping regions without referring to calculated or GUI coordinates."""
    with Image.open(guide_path) as ink, Image.open(ruler_path) as annotated:
        canvas, overlay = ink.convert("RGB"), annotated.convert("RGB")
    g, a = canvas.load(), overlay.load()

    def like(rgb, ink, tolerance):
        return max(abs(x-y) for x,y in zip(rgb, ink)) <= tolerance

    def red(rgb):
        return like(rgb, (197, 81, 55), 27)

    def outline(rgb):
        return rgb[0] < 63 and rgb[1] < 75 and rgb[2] < 92

    def band(l, h, color, tolerance):
        hits = []
        for y in range(l, h):
            count = sum(like(g[x, y], color, tolerance) for x in range(5, 1200, 10))
            if count >= 77:
                hits.append(y)
        require(len(hits) >= 4, f"missing band {color}")
        dots = [y for y in range(l, h) for x in range(969, 981) if red(a[x, y])]
        require(len(dots) >= 15, f"missing label point {color}")
        return dict(rows=hits, start=hits[0], dot=round(sum(dots)/len(dots)+0.5, 3))

    rail = band(300, 430, (48, 85, 105), 16)
    curb = band(550, 735, (219, 223, 204), 3)
    measurements = dict(rail=rail, curb=curb, people=[])
    for lx, rx in ((328, 562), (630, 900)):
        detected = {}
        for key, lo, hi in (("head", 135, 315), ("foot", 560, 730)):
            stripes, edges = [], []
            for y in range(lo, hi):
                xs = [x for x in range(lx, rx) if red(a[x, y])]
                if len(xs) >= 35:
                    stripes.append([y, min(xs), max(xs)])
                xs = [x for x in range(lx, rx) if outline(g[x, y])]
                if len(xs) >= 5:
                    edges.append([y, min(xs), max(xs)])
            require(stripes and edges and len(stripes) < 5, f"{key} edge or annotated line not resolved")
            line = [(min(s[1] for s in stripes)+max(s[2] for s in stripes)+1)/2,
                    (stripes[0][0]+stripes[-1][0]+1)/2]
            edge = edges[0] if key == "head" else edges[-1]
            detected[key] = dict(guideEdge=edge, guideY=edge[0]+int(key=="foot"), rulerCenter=line)
        head, foot = detected["head"], detected["foot"]
        detected["guideHeadX"] = (sum(head["guideEdge"][1:])+1)/2
        detected["guideHeight"] = foot["guideY"]-head["guideY"]
        detected["guideRailPercent"] = round(100*(foot["guideY"]-rail["start"])/detected["guideHeight"], 4)
        cx = round((head["rulerCenter"][0] + foot["rulerCenter"][0])/2)
        detected["barOverCoat"] = sum(
            like(g[x, y], (48, 85, 105), 8) for y in range(rail["start"]+2, rail["start"]+6)
            for x in range(cx-10, cx+11)
        )
        measurements["people"].append(detected)
    return measurements, overlay


def compare_joints(table, overlay, scale, altitude, failures):
    # Their table reports world and image coordinates to two decimals. Reproject
    # all pairs. Match gold ink only for the 12 bilateral joints drawn as points.
    pix = overlay.load()
    reprojection = []
    anchors = {}
    for key, (world, screen) in table.items():
        x, y = pair(world)
        u, v = pair(screen)
        reprojection.append(max(abs(600+scale*x-u), abs(400+scale*(altitude-y)-v)))
        if key[:-1] not in {"ankle", "knee", "hip", "elbow", "hand", "shoulder"}:
            continue
        dots = [(i+0.5, j+0.5) for i in range(round(u)-6, round(u)+7)
                for j in range(round(v)-6, round(v)+7)
                if max(abs(a-b) for a,b in zip(pix[i, j], (255, 193, 80))) <= 13]
        if not dots:
            failures.append("missing gold joint " + key)
            continue
        center = [round(sum(pt)/len(dots), 3) for pt in zip(*dots)]
        anchors[key] = [*center, round(math.dist(center, (u,v)), 3)]
    if len(anchors) != 12 or max(p[2] for p in anchors.values()) > 2.5 or max(reprojection) > 0.025:
        failures.append("joint coordinates")
    return dict(reprojected=len(reprojection), maxAxisPx=round(max(reprojection), 5), goldXYError=anchors)


def measure(rev, row, expected, report, paths):
    raw, overlay = pixel_calibration(paths["guide"], paths["ruler"])
    row["pixels"] = raw
    checks = row["failures"] = []
    c = {k.split(".")[-1]:v for k,v in expected.items() if k.startswith("shots.0.camera.")}
    h = c["height"]
    perspective = c["mode"] == "perspective"
    focal = 400/math.tan(math.radians(c["fov"])/2)

    def scale(z):
        return focal/(c["distance"]+z) if perspective else 800/260

    table = row["table"]
    assumptions = " ".join(table["explanation"])
    for text in ["世界尺寸 cm", "屏幕坐标原点", "世界坐标", "水平针孔镜头" if perspective else "垂直视野固定 260 cm",
                 f"护栏顶距站立面 {expected['place.rail']} cm", "挡台顶距站立面 20 cm", "站立面高程 0 cm"]:
        if text not in assumptions:
            checks.append("missing visible assumption " + text)
    def close_to(label, observed, target, tolerance):
        if abs(observed-target) > tolerance:
            checks.append([label, observed, target, tolerance])
    rail_y = 400+(h-expected["place.rail"])*scale(expected["place.railDepth"])
    curb_y = 400+(h-expected["place.curb"])*scale(expected["place.railDepth"])
    prediction = row["prediction"] = dict(rail=round(rail_y, 4), curb=round(curb_y, 4), actors=[])
    for key, y in [("rail", rail_y), ("curb", curb_y)]:
        close_to(key+" edge", raw[key]["start"], y, 2)
        close_to(key+" marker", raw[key]["dot"], y, 1.1)
    summary = [s.splitlines() for s in table["summary"]]
    require(len(summary) == 4 and all(len(line) == 2 for line in summary), "metric cards")
    close_to("card rail", float(summary[0][1].split()[0]), expected["place.rail"], 0.05)
    close_to("card height difference", float(summary[1][1].split()[0]),
             abs(expected["people.0.height"]-expected["people.1.height"]), 0.05)
    for i in range(2):
        actor = {k.split(".")[-1]:v for k,v in expected.items() if k.startswith(f"shots.0.cast.{i}.")}
        nominal = expected[f"people.{i}.height"]
        s = scale(actor["depth"])
        foot = [600+actor["x"]*s, 400+(h-actor["support"])*s]
        x_shift = y_drop = 0
        if actor["pose"] == "lean":
            # The visible upright hip-to-face length is the radius of the arc.
            # Keep the offset above the face vertical, with feet planted. After
            # calibration at 24 degrees the second angle tests this convention.
            prior = report["frames"][rev-2]["table"]["joints"][i]
            trunk_cm = pair(prior["face"][0])[1]-pair(prior["hip"][0])[1]
            angle = math.radians(actor["lean"])
            x_shift = -math.sin(angle)*trunk_cm
            y_drop = (1-math.cos(angle))*trunk_cm
            prediction["hipFaceFromPreviousCm"] = round(trunk_cm, 4)
        top = actor["support"]+nominal-y_drop
        head = [foot[0]+s*x_shift, 400+(h-top)*s]
        ratio = 100*(foot[1]-rail_y)/(foot[1]-head[1])
        above = top-expected["place.rail"]
        front = expected["place.railDepth"] < actor["depth"]
        prediction["actors"].append(dict(
            scale=round(s, 5), head=[round(u,4) for u in head], foot=[round(u,4) for u in foot],
            above=round(above,4), percent=round(ratio,4), front=front))
        name, stated, sole, crown, elevation, gap, card = table["people"][i]
        close_to(name+" nominal", float(stated), nominal, 0.05)
        close_to(name+" elevation", float(elevation), top, 0.06)
        close_to(name+" clearance", float(gap), above, 0.06)
        close_to(name+" ratio", float(card.rstrip("%")), ratio, 0.06)
        require(summary[i+2] == [name, f"{gap} cm · {card}"], "headline vs table")
        info = raw["people"][i]
        for key, pair_input, calc in [("foot", sole, foot), ("head", crown, head)]:
            for axis, val in enumerate(pair(pair_input)):
                close_to(f"{name} {key} axis{axis} GUI", val, calc[axis], 0.08)
                close_to(f"{name} {key} axis{axis} ruler", info[key]["rulerCenter"][axis], calc[axis], 1.25)
            close_to(name+" "+key+" guide Y", info[key]["guideY"], calc[1], 2.5)
        close_to(name+" guide X", info["guideHeadX"], head[0], 4.5)
        close_to(name+" guide ratio", info["guideRailPercent"], ratio, 0.75)
        close_to(name+" rail foreground", info["barOverCoat"], 84 if front else 0, 12)
        info["joints"] = compare_joints(table["joints"][i], overlay, s, h, checks)
    if checks:
        print("mismatch", checks, flush=True)


def run_gui(page, app, folder, report, args):
    require(not app.cli("scene", "list")["scenes"], "test home already populated")
    page.locator("[data-tab=scenes]").click()
    page.locator("[data-poster=roof] img").wait_for()
    click(page, "sample", "roof")
    guide(page)
    key = page.locator("#sc-list .sc-project.on").get_attribute("data-key")
    expected = dict(BASE)
    for rev, (case, group, edits) in enumerate(STEPS, 1):
        print(f"r{rev} {case}", flush=True)
        expected.update(edits)
        row = {"revision": rev, "case": case, "edits": edits}
        report["frames"].append(row)
        if edits:
            click(page, "group", group)
            for path, value in edits.items():
                control = field(page, path)
                if isinstance(value, str):
                    control.select_option(value)
                else:
                    control.fill(str(value))
            guide(page)
            save(page, rev)
        doc = app.cli("scene", "show", key, "--rev", rev)["doc"]
        require(doc["unit"] == "cm" and doc["shots"][0]["id"] == "stand", "fixture")
        actual = {path: at(doc, path) for path in expected}
        row["fieldDiff"] = {k:[expected[k], v] for k,v in actual.items() if expected[k] != v}
        if row["fieldDiff"]:
            print("field differences", row["fieldDiff"], flush=True)
        require(not row["fieldDiff"], "saved revision differs from GUI inputs")
        row["table"] = table(page)
        row["sampleWarning"] = "内置色卡不可用" in page.locator("body").inner_text()
        require(not row["sampleWarning"], "sample color cards unavailable")
        paths = {}
        for name in ("guide", "ruler"):
            paths[name], row[name] = compare_png(page, app, key, rev, folder, name)
        require(row["guide"]["download"] != row["ruler"]["download"], "annotation toggle")
        if args.lean_picture and rev == 9:
            path = folder / f"r{rev}-gui.jpg"
            field(page, "shots.0.cast.1.lean").scroll_into_view_if_needed()
            page.screenshot(path=path, type="jpeg", quality=52, animations="disabled")
            report["pictures"].extend([paths["ruler"].name, path.name])
        if args.calibrate and rev in (1, 6):
            for path in paths.values():
                report["pictures"].append(path.name)
        if args.pictures and rev in (1, 3, 4, 5, 6, 9):
            if rev in (5, 9):
                report["pictures"].extend(path.name for path in paths.values())
            if edits:
                field(page, next(reversed(edits))).scroll_into_view_if_needed()
            path = folder / f"r{rev}-gui.jpg"
            page.screenshot(path=path, type="jpeg", quality=73, animations="disabled")
            report["pictures"].append(path.name)
        if args.calibrate:
            if rev == 6:
                break
        else:
            measure(rev, row, expected, report, paths)
    page.reload(wait_until="domcontentloaded")
    page.locator("#studio").wait_for()
    page.locator("[data-tab=scenes]").click()
    open_scene(page, key)
    require(table(page) == row["table"], "reopened scene differs")
    report["reopened"] = rev
    if not args.calibrate:
        finish(report)


def finish(report):
    rows = report["frames"]
    def actor(rev, i=1):
        return rows[rev-1]["pixels"]["people"][i]
    displacement = [actor(2)["guideHeadX"]-actor(1)["guideHeadX"],
                    actor(2)["foot"]["guideY"]-actor(3)["foot"]["guideY"]]
    standing = rows[7]["table"]["joints"][1]
    def length(table, a, b):
        return math.dist(pair(table[a][0]), pair(table[b][0]))
    # Check the torso, head, leg lengths and both arms. Keep the arm lengths
    # separate because an earlier version shortened one forearm while leaning.
    stable = [("hip", "neck"), ("hip", "face"), ("face", "head"), ("shoulderL","shoulderR")]
    stable += [(a+k,b+k) for k in "LR" for a,b in [("hip","knee"),("knee","ankle")]]
    arms = [(a+k,b+k) for k in "LR" for a,b in [("shoulder","elbow"),("elbow","hand")]]
    poses = report["poseLengthChangeCm"] = {}
    for rev in (9,11):
        leaning = rows[rev-1]["table"]["joints"][1]
        poses[rev] = {
            label: {"-".join(ab):round(length(leaning,*ab)-length(standing,*ab), 4) for ab in links}
            for label, links in [("fixedSpans", stable), ("armsObserved", arms)]
        }
    report["checks"] = {
        "editsChangedBoth": all(len({row[kind]["download"] for row in rows}) == 10
                                 for kind in ("guide", "ruler")),
        "relocated": 67 <= displacement[0] <= 75,
        "raisedUnscaled": 36 <= displacement[1] <= 41 and
            abs(actor(3)["guideHeight"]-actor(2)["guideHeight"]) <= 2,
        "sameDepth": all(actor(rev,0)["guideHeight"] > actor(rev)["guideHeight"] for rev in [1,2,3,4]),
        "perspectiveInversion": actor(5,0)["guideHeight"] < actor(5)["guideHeight"] and
            actor(5,0)["guideHeight"] == actor(4,0)["guideHeight"],
        "occlusion": all(actor(5,i)["barOverCoat"] <= 12 and actor(6,i)["barOverCoat"] >= 72
                         for i in (0,1)),
        "leanWithoutScaling": all(max(map(abs, p["fixedSpans"].values())) <= 0.04 for p in poses.values())
            and actor(9)["guideHeight"] < actor(11)["guideHeight"] < actor(8)["guideHeight"]
            and actor(9)["foot"]["guideY"] == actor(11)["foot"]["guideY"] == actor(8)["foot"]["guideY"],
        "armsFixed": all(max(map(abs, p["armsObserved"].values())) <= 0.04 for p in poses.values()),
        "restored": all(rows[7][k] == rows[9][k] == rows[11][k] for k in ("guide", "ruler", "table")),
    }
    print("checks", report["checks"], "pose", poses, flush=True)
    require(all(report["checks"].values()) and not any(row["failures"] for row in rows),
            "see per-frame differences")


def test(folder, report, args):
    app = App(folder, PORT)
    launch = app.start()
    pid, born = app.pid, instance_start(app.pid)
    report["process"] = dict(pid=pid, created=born, port=app.port)
    try:
        require(not launch["reused"] and launch["url"] == f"http://127.0.0.1:{PORT}"
                and app.port == PORT and born and app.home.parent == folder, "private test service")
        with browser(app, folder / "browser", report, None, 1600, 960) as page:
            run_gui(page, app, folder, report, args)
        require(not report["sessions"][0]["http"], "browser request failed")
    finally:
        require(app.home.resolve() == app.home and app.home.parent == folder and app.pid == pid and
                instance_start(pid) == born and born and app.port == PORT, "stop ownership")
        app.stop()
        deadline = time.monotonic() + 12
        while instance_start(pid) == born and time.monotonic() < deadline:
            time.sleep(0.12)
        require(instance_start(pid) != born, "server still alive")
        port_free(PORT)
        report["process"].update(exited=True, portReleased=True)
        report["commands"] = Counter(c["command"] for c in app.calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--tag", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pictures", action="store_true")
    mode.add_argument("--lean-picture", action="store_true")
    mode.add_argument("--calibrate", action="store_true")
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", args.run)
            and re.fullmatch(r"[a-z][a-z0-9-]{0,36}", args.tag), "scoped labels")
    root = V.parents[1]
    require(V.parent.name == "v2-p07" and V.name in ("v2", ".check-scale-ui")
            and Path(sys.executable).resolve() == PY.resolve()
            and sys.flags.isolated and sys.dont_write_bytecode and sys.flags.utf8_mode and __debug__,
            "private interpreter and isolated flags")
    temp = root / ".local" / args.run / "e1" / "tmp"
    out = root / "runs" / args.run / "independent" / "scale-ui"
    for path in (temp, out):
        owned_paths(path)
    require(temp.is_dir() and temp.drive.upper() == "D:" and args.tag != "tmp" and
            all(Path(os.environ[key]).resolve() == temp for key in ("TEMP", "TMP")), "dedicated temporary path")
    port_free(PORT)
    folder = temp.parent / args.tag
    dest = out / args.tag
    require(not dest.exists() and not folder.exists(), "fresh output and temporary paths only")
    dest.mkdir(parents=True)
    folder.mkdir()
    marker = secrets.token_hex(12)
    (folder / "owner").write_text(marker, encoding="ascii")
    start = time.monotonic()
    report = dict(scope="Private Windows home, Chromium GUI and public CLI. No model, provider, external service "
                       "or author evaluation. Only synthetic geometry.", tag=args.tag,
                  calibration=args.calibrate, started=datetime.now(timezone.utc).isoformat(),
                  version=version(), script=fingerprint(HERE), initial=BASE, frames=[], pictures=[], passed=False,
                  source=V.name, geometryDigest=fingerprint(V/"atelier2"/"scenelab_geometry.py"),
                  examples={p.name:fingerprint(p) for p in (V/"examples").glob("*") if p.is_file()})
    require("assets.json" in report["examples"], "missing bundled examples")
    try:
        test(folder, report, args)
        report["endVersion"] = version()
        require(report["endVersion"] == report["version"], "source changed")
        report["passed"] = not args.calibrate
    except Exception as exc:
        report["failure"] = type(exc).__name__
        raise
    finally:
        remaining = 3*1024**2 - sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
        for name in report["pictures"]:
            src = folder / name
            if src.stat().st_size < remaining - 155000:
                shutil.copyfile(src, dest / name)
                remaining -= src.stat().st_size
            else:
                report.setdefault("omitted", []).append(name)
        if report.get("process", {}).get("exited"):
            owned_paths(folder)
            require(folder.parent == temp.parent and folder.resolve() == folder and
                    (folder / "owner").read_text("ascii") == marker, "temporary directory ownership")
            shutil.rmtree(folder)
            report["temporaryRemoved"] = not folder.exists()
        report["elapsedSec"] = round(time.monotonic() - start, 3)
        encoded = json.dumps(report, ensure_ascii=False, separators=(",",":"), allow_nan=False).encode("utf-8")
        require(len(encoded) < remaining, "evidence exceeds cap")
        with (dest / "frames.json").open("xb") as handle:
            handle.write(encoded)
        print(json.dumps({k:report.get(k) for k in ("tag", "passed", "calibration", "process",
                                                   "temporaryRemoved", "elapsedSec", "failure")}), flush=True)


if __name__ == "__main__":
    main()
