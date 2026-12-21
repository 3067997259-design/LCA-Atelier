"""Offline contrasts for source attribution, time, indivisible edits and occlusion."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_scene_data import ROOT, check_source, compile_scene, convert_units, fingerprint, require, sample
from atelier2.scenelab_diff import propagate
from atelier2.scenelab_draw import render
from atelier2.scenelab_exchange import import_snapshot
from atelier2.scenelab_model import is_later


def snapshot(name):
    return import_snapshot(json.loads((ROOT / "world-kit" / "snapshots" / (name + ".json")).read_bytes()))


def conflict(c, code):
    conflicts = [x for x in c["issues"] if x["code"] == code and x["level"] == "error"]
    require(not c["ready"] and not c["externalAllowed"] and conflicts, code)
    return [x["path"] for x in conflicts]


def sources():
    data = {}
    roof = convert_units(snapshot("roof"), "mm")
    roof["place"].update(rail=900, railBase="curb", curb=200)
    active = compile_scene(roof)
    require(active["ready"] and active["geometry"]["rail"]["topCm"] == 110, "curb plus rail")
    roof["shots"][0]["overrides"]["rail"] = 950
    active = compile_scene(roof)
    routes = {r["path"]: r["to"] for r in active["sources"]}
    require(active["ready"] and active["geometry"]["rail"]["topCm"] == 115 and
            "115 cm" in active["draw"] and routes["/place/rail"] == ["local"] and
            routes["/shots/0/overrides/rail"] == ["geometry", "director", "draw"], "override provenance")
    data["overrideMm"] = routes
    rail = next(f for f in roof["shots"][0]["facts"] if f["property"] == "rail_top_cm")
    rail["value"] = 90
    data["rail"] = conflict(compile_scene(roof), "rail_conflict")
    roof = sample("roof")
    roof["place"]["status"] = "absent"
    roof["shots"][0]["overrides"] = dict(rail=85, railBase="floor")
    c = compile_scene(roof)
    data["absent"] = conflict(c, "place_absent")
    require(c["geometry"]["place"] == "generic" and c["geometry"]["rail"] is None and
            all(x["kind"] != "place" for x in c["selection"]) and
            all(roof["place"]["name"] not in c[k] for k in ("director", "draw", "judge")), "absent asserted")

    doc = snapshot("02-take")
    frame = doc["shots"][0]
    require(compile_scene(doc)["ready"] and frame["props"][0]["holder"] != doc["objects"][0]["owner"],
            "owner and current holder need not match")
    frame["props"][0]["location"] = "taozi"
    data["stateLocation"] = conflict(compile_scene(doc), "location_conflict")
    # The contradiction must survive deletion of both optional state fields
    # and permutation of the two source facts.
    for key in ("holder", "location"):
        frame["props"][0].pop(key)
    location = next(f for f in frame["facts"] if f["property"] == "location")
    location["value"] = "taozi"
    data["factLocation"] = conflict(compile_scene(doc), "location_conflict")
    frame["facts"].reverse()
    data["inverted"] = conflict(compile_scene(doc), "location_conflict")
    location["use"] = "local_only"
    require(compile_scene(doc)["ready"], "private location changed public justification")

    doc = sample("roof")
    doc["people"][1].pop("height")
    doc["shots"][0]["facts"] = [
        dict(id="measure", subject="qingxi", property="standing_height_cm", status="confirmed", value=155),
        dict(id="estimate", subject="qingxi", property="colour", status="estimated", value="COLOUR_GUESS"),
        dict(id="audit", subject="qingxi", property="check", status="confirmed", value="ONLY_JUDGE",
             use="nodes", nodes=["judge"]),
    ]
    c = compile_scene(doc)
    routes = [x["to"] for x in c["sources"] if "/facts/" in x["path"]]
    require(routes == [[], ["director", "draw"], ["judge"]] and not c["externalAllowed"] and
            any(i["code"] == "measurement_unbound" for i in c["issues"]), "false delivery")
    for i, mark in enumerate(("155", "COLOUR_GUESS", "ONLY_JUDGE")):
        require([node for node in ("director", "draw", "judge") if mark in c[node]] == routes[i],
                "mislabelled destination")
    data["recipients"] = routes
    return data


def continuity():
    doc = sample("blank")
    doc["objects"] = [dict(id="tide", name="潮汐牌", kind="prop", version=7)]
    first = doc["shots"][0]
    first.update(request="潮汐牌留在地上。", props=[
        dict(id="tide", visible=True, version=7, location="ground", identity="unknown")])
    c = compile_scene(doc)
    require(c["ready"] and "同册" not in str(c) and "同一物件" not in str(c) and
            all(i["code"] != "unknown_instance" for i in c["issues"]), "orphan relation")
    second = deepcopy(first)
    second.update(id="later", step=first["step"]+1, previous=first["id"])
    doc["shots"].append(second)
    c = compile_scene(doc, "later")
    require("同一物件" in c["director"] and "同册" not in str(c) and
            any(i["code"] == "unknown_instance" for i in c["issues"]), "wrong category")
    dates = []
    for day, seen, next_day, next_seen, expected in (
        (13, 13, 100, 13, True), (100, 12, 100, 13, True), (13, 12, 100, 13, False)):
        source = dict(step=1, day=day, asOfDay=seen, time="19:57")
        target = dict(step=2, day=next_day, asOfDay=next_seen, time="16:03")
        require(is_later(source, target) == expected, "actual date or observation date")
        source["time"] = "16:02"
        require(not is_later(source, target), "valid predecessor")
        dates.append([day, seen, next_day, next_seen, expected])
    doc = sample("library")
    for shot in doc["shots"][1:]:
        shot["cast"][1]["outfitId"] = "blue"
    outcomes = {}
    for role in ("prior-id", "prior-name", "later-edit", "delete-id", "pair"):
        old = deepcopy(doc)
        if role == "prior-id":
            old["shots"][2]["cast"][1]["outfitId"] = "blue-alt"
        if role == "prior-name":
            old["shots"][2]["cast"][1]["outfit"] = "另一件蓝衫"
        work = deepcopy(old)
        edited = work["shots"][1]["cast"][1]
        if role != "prior-name":
            edited["outfit"] = "红衣"
        if role == "delete-id":
            edited.pop("outfitId")
        elif role != "prior-id":
            edited["outfitId"] = "red"
        if role == "later-edit":
            work["shots"][2]["cast"][1]["outfitId"] = "draft-version"
        before = fingerprint(work)
        result = propagate(old, work, "take", "branch")
        require(before == fingerprint(work), "preview mutated draft")
        if role in ("pair", "delete-id"):
            for frame in result["doc"]["shots"][2:]:
                row = frame["cast"][1]
                require(row["outfit"] == "红衣" and row.get("outfitId") == edited.get("outfitId") and
                        ("outfitId" in row) == ("outfitId" in edited), "partial pair")
        else:
            require(result["doc"]["shots"][2:] == work["shots"][2:] and result["choices"] and
                    not result["applied"], "mixed garment identity")
        outcomes[role] = dict(applied=result["applied"], choices=result["choices"])
    return dict(firstWarning=False, laterNonBook=True, timeContrasts=dates, outfit=outcomes)


def projection(out):
    roof = sample("roof")
    frame = roof["shots"][0]
    frame["cast"][0]["depth"] = -24
    frame["cast"][1]["depth"] = 24
    roof["place"].update(railDepth=0, floor=25)
    probes = {}
    for reverse in (False, True):
        frame["camera"]["reverse"] = reverse
        c = compile_scene(roof)
        g = c["geometry"]
        name = "reverse" if reverse else "front"
        with render(c) as im:
            y = round(g["rail"]["topPx"] + 4)
            edge = im.getpixel((10, y))
            samples = [im.getpixel((round(p["footPx"][0]), y)) for p in g["people"]]
            masked = [sum(abs(a-b) for a, b in zip(pixel, edge)) <= 15 for pixel in samples]
            require(masked == [reverse, not reverse], "rail must separate two actors")
            if out:
                im.save(out / (name + ".png"))
            probes[name] = dict(y=y, reference=edge, samples=samples, masked=masked)
    doc = sample("other")
    doc["objects"].reverse()
    seen = []
    for shift, shot in enumerate(doc["shots"]):
        shot["cast"][1]["x"] += shift * 12
        shot["camera"]["reverse"] = bool(shift % 2)
        g = compile_scene(doc, shot["id"])["geometry"]
        x, y = next(x["centrePx"] for x in g["props"] if x["id"] == "copy-a")
        seen.append([round(1200-x if shift % 2 else x, 4), round(y, 4)])
    require(len({tuple(item) for item in seen}) == 1, "shelf followed actor or changed hands")
    probes["mirrorCorrected"] = seen
    return probes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    def deny(event, _):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("Offline test")

    sys.addaudithook(deny)
    start = time.monotonic()
    if args.out:
        args.out.mkdir(exist_ok=False)
    source = check_source()
    cases = dict(sources=sources(), continuity=continuity(), projection=projection(args.out))
    require(source == check_source(), "source changed during check")
    result = dict(status="pass", modules=source, cases=cases, seconds=round(time.monotonic()-start, 3))
    if args.out:
        (args.out / "records.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(status=result["status"], seconds=result["seconds"])))
