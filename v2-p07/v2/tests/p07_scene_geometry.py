"""Offline numerical and pixel audit of the scene painter.

Run under the product's pinned Python with -I -B -X utf8. The calculator below
does not import its constants, equations or private helpers from the renderer.
Use --out NEW_FOLDER for inspectable synthetic PNGs and a machine-readable report.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageChops
from atelier2.scenelab import compile_scene, geometry, render_scene, sample


def require(ok, note):
    if not ok:
        raise AssertionError(note)


def near(actual, expected, note, tolerance=1e-7):
    require(abs(actual-expected) <= tolerance, f"{note}: {actual} vs {expected}")


def png(im):
    out = BytesIO()
    im.save(out, format="PNG", compress_level=5)
    return out.getvalue()


def digest(im):
    return sha256(png(im)).hexdigest()


def measure(im, *, crown_x, head_y, foot_x, foot_y, sole_control=None):
    """Read actual ink from text-free exported plates. No markers are taken from the geometry result."""
    w, h = im.size
    rgb = im.load()
    xs = [int(w/2 + offset*h/800) for offset in (-338, -318, -294, -277, 287, 304, 321, 338)]
    rail = [y for y in range(h) if sum(
        abs(rgb[x, y][0]-48)+abs(rgb[x, y][1]-85)+abs(rgb[x, y][2]-105) < 52 for x in xs
        if 0 <= x < w) >= 5]
    require(rail, "missing rail ink")
    crown = [y for y in range(round(head_y)-20, round(head_y)+21)
             if any(max(rgb[x, y]) < 148 for x in range(round(crown_x)-4, round(crown_x)+5))]
    require(crown, "missing dark hair at the computed crown")
    soles = rgb if sole_control is None else sole_control.load()
    feet = [y for y in range(round(foot_y)-15, round(foot_y)+16)
            if any(max(soles[x, y]) < 120 for x in range(round(foot_x-.058*h), round(foot_x+.058*h)))]
    require(feet, "missing dark soles")
    return dict(rail=min(rail), head=min(crown), foot=max(feet), ratio=(max(feet)-min(rail))/(max(feet)-min(crown)))


def expected(doc, width, height, rank=1):
    """Independent pinhole/orthographic calculation on a centimetre fixture."""
    p = doc["people"][rank]
    shot = doc["shots"][0]
    state = shot["cast"][rank]
    reference = doc["place"]
    rail_top = reference["rail"] + (reference["curb"] if reference["railBase"] == "curb" else 0)
    cam = shot["camera"]
    sign = -1 if cam["reverse"] else 1
    if cam["mode"] == "perspective":
        focal = .5*height/math.tan(cam["fov"]*math.pi/360)
        actor_scale = focal/(cam["distance"]+sign*state["depth"])
        rail_scale = focal/(cam["distance"]+sign*reference["railDepth"])
    else:
        actor_scale = rail_scale = height/260
    floor = reference["floor"]
    foot = state["support"]+floor
    stature = state.get("heightOverride", p["height"])
    hinge_to_face = stature*(1-.535-1/(2*doc["art"]["heads"]))
    tilt = math.radians(state["lean"]*(-1 if state["x"] > 0 else 1))
    down = (1-math.cos(tilt))*hinge_to_face
    head = foot+stature+state["shoe"]-down
    projected_foot_y = height/2-(foot-cam["height"])*actor_scale
    projected_head_y = height/2-(head-cam["height"])*actor_scale
    projected_rail_y = height/2-(floor+rail_top-cam["height"])*rail_scale
    ratio = (projected_foot_y-projected_rail_y)/(projected_foot_y-projected_head_y)
    return dict(rail=projected_rail_y, head=projected_head_y, foot=projected_foot_y, ratio=ratio,
                head_x=width/2+sign*(state["x"]+math.sin(tilt)*hinge_to_face)*actor_scale,
                foot_x=width/2+sign*state["x"]*actor_scale, above=head-floor-rail_top, height=stature)


def fixture(unit, before):
    doc = deepcopy(before)
    doc["unit"] = unit
    scale = {"m": .01, "mm": 10, "cm": 1}[unit]
    attrs = [(doc["place"], "floor curb rail railDepth")]
    attrs.extend((p, "height reach") for p in doc["people"])
    for shot in doc["shots"]:
        attrs.append((shot["camera"], "distance height"))
        attrs.extend((a, "x support depth shoe") for a in shot["cast"])
    for item, keys in attrs:
        for k in keys.split():
            if k in item:
                item[k] = round(item[k]*scale, 10)
    return doc


def count_colour(im, x1, y1, x2, y2, colour, distance=18):
    data = im.load()
    return sum(sum(abs(a-b) for a, b in zip(data[x, y], colour)) < distance
               for x in range(x1, x2) for y in range(y1, y2))


def run(out=None):
    start = time.monotonic()
    records = {}
    files = {}
    if out is not None:
        out.mkdir(parents=False, exist_ok=False)

    def plate(name, doc, shot=None, *, variant="C", width=1200, height=800, annotated=False, save=True):
        im = render_scene(doc, shot, variant=variant, width=width, height=height, annotated=annotated)
        require(im.mode == "RGB" and im.size == (width, height), "unexpected plate dimensions")
        if save:
            raw = png(im)
            files[name] = dict(sha256=sha256(raw).hexdigest(), width=width, height=height, annotated=annotated)
            if out:
                (out / (name+".png")).write_bytes(raw)
        return im

    def calibration(name, doc, *, width=1200, height=800, sole_control=None):
        geo = geometry(doc, width=width, height=height)
        img = plate(name, doc, width=width, height=height)
        pairs = []
        for rank, observed in enumerate(geo["people"]):
            oracle = expected(doc, width, height, rank)
            near(geo["rail"]["topPx"], oracle["rail"], name+" rail")
            near(observed["headPx"][0], oracle["head_x"], name+" crown X")
            near(observed["headPx"][1], oracle["head"], name+" crown Y")
            near(observed["footPx"][1], oracle["foot"], name+" feet Y")
            near(observed["aboveRailCm"], oracle["above"], name+" clearance")
            near(observed["railRatio"], oracle["ratio"], name+" ratio")
            pixel = measure(img, crown_x=oracle["head_x"], head_y=oracle["head"],
                            foot_x=oracle["foot_x"], foot_y=oracle["foot"], sole_control=sole_control)
            for component in ("rail", "head", "foot", "ratio"):
                near(pixel[component], oracle[component], name+" raster "+component,
                     .012 if component == "ratio" else 2.5)
            pairs.append(dict(expected=oracle, measured=pixel,
                              soleSource="roof-depth-reverse-clear" if sole_control is not None else name))
        records[name] = pairs
        return geo, img

    doc = sample("roof")
    initial, base = calibration("roof-110", doc)
    near(initial["heightDifferenceCm"], 6, "difference")
    for rank, (distance, ratio) in enumerate(((51, 110/161), (45, 110/155))):
        near(initial["people"][rank]["aboveRailCm"], distance, "initial distance")
        near(initial["people"][rank]["railRatio"], ratio, "initial ratio")
    plate("roof-ruler", doc, annotated=True)
    for w, h in ((834, 556), (1366, 768), (1600, 1000)):
        calibration("resolution-"+str(w), doc, width=w, height=h)
    for unit in ("mm", "m"):
        other = fixture(unit, doc)
        g = geometry(other)
        require(g == initial, "unit geometry drift")
        require(digest(plate("unit-"+unit, other, save=False)) == files["roof-110"]["sha256"], "unit raster drift")
    records["unitParity"] = ["cm", "mm", "m"]
    alt = deepcopy(doc)
    alt["place"].update(rail=90, railBase="curb")
    require(digest(plate("curb-plus-90", alt, save=False)) == digest(base), "double-counted curb")
    alt["place"].update(railBase="floor")
    low, _ = calibration("roof-90", alt)
    near(low["rail"]["topPx"] - initial["rail"]["topPx"], 20*800/260, "rail motion")
    require(initial["people"][1]["joints"] == low["people"][1]["joints"], "rail changed a body")
    tall = deepcopy(doc)
    tall["people"][1]["height"] = 165
    taller, _ = calibration("roof-165", tall)
    near(initial["people"][1]["headPx"][1] - taller["people"][1]["headPx"][1], 10*800/260, "head motion")
    require(initial["people"][0] == taller["people"][0], "height changed another actor")
    lean = deepcopy(doc)
    lean["shots"] = [doc["shots"][1]]
    lean["shots"][0].update(previous=None, step=1)
    bent, _ = calibration("roof-lean", lean)
    require(bent["people"][1]["nominalCm"] == 155 and bent["people"][1]["headCm"] < 155, "tilt changed profile")
    plate("roof-lean-ruler", lean, annotated=True)
    staggered = sample("roof")
    staggered["shots"][0]["camera"].update(mode="perspective", fov=35.5, distance=482.5, height=91.5)
    staggered["shots"][0]["cast"][1].update(depth=-50.5, support=12.5, shoe=2.5, pose="lean", lean=29.5)
    staggered["people"][1]["height"] = 164.75
    projected, _ = calibration("roof-depth", staggered)
    require(abs(projected["people"][1]["railRatio"] - 110/155) > .025, "fixed ratio after projection")
    staggered["shots"][0]["camera"]["reverse"] = True
    # The reverse camera puts the original rail between the lens and both people.
    # Measure soles in a matched control with only that rail moved behind them.
    # Preserve the original shot too and prove the curb actually occludes shoes.
    clear_doc = deepcopy(staggered)
    clear_doc["place"]["railDepth"] = -74
    clear_geo, clear = calibration("roof-depth-reverse-clear", clear_doc)
    reverse_geo, foreground = calibration("roof-depth-reverse", staggered, sole_control=clear)
    require([p["joints"] for p in clear_geo["people"]] == [p["joints"] for p in reverse_geo["people"]],
            "moving the rail moved an actor")
    empty = deepcopy(staggered)
    empty["shots"][0]["cast"] = []
    mask = plate("roof-depth-reverse-empty", empty, save=False)
    coverage = []
    for rank in range(2):
        ref = expected(staggered, 1200, 800, rank)
        x, y = round(ref["foot_x"]), round(ref["foot"])
        soles = [(i, j) for i in range(x-35, x+36) for j in range(y-6, y+3)
                 if max(clear.getpixel((i, j))) < 120]
        behind = sum(foreground.getpixel(p) == mask.getpixel(p) for p in soles)
        require(len(soles) > 80, "missing soles in the unobstructed control")
        if rank == 0:
            require(behind == len(soles), "curb did not cover the first actor's soles")
        else:
            require(0 < behind < len(soles), "second actor should be partly visible above the curb")
        coverage.append(dict(darkSolePixels=len(soles), coveredByRail=behind))
    records["reverseCoverage"] = coverage

    # Variants change one family of inputs at a time.
    model = sample("roof")
    alt = deepcopy(model)
    alt["people"][1]["height"] = 176
    alt["place"]["rail"] = 86
    layout = deepcopy(model)
    layout["shots"][0]["cast"][1].update(x=57, support=12)
    variants = {}
    for k in "ABCD":
        c = compile_scene(model, variant=k)
        variants[k] = {label: sha256(c[label].encode()).hexdigest() for label in ("director", "draw", "judge")}
        variants[k]["png"] = digest(plate("variant-"+k, model, variant=k, save=k in "AB"))
        if k == "A":
            require("155" not in c["draw"] and "110" not in c["draw"], "A introduced exact measurements")
            require(variants[k]["png"] == digest(render_scene(alt, variant=k)), "A read hidden dimensions")
        if k in "AB":
            require(variants[k]["png"] == digest(render_scene(layout, variant=k)), "A or B read layout")
        else:
            require(variants[k]["png"] != digest(render_scene(layout, variant=k)), "C or D ignored layout")
    require(len({v["judge"] for v in variants.values()}) == 1, "auditing basis drifted between variants")
    require(len({v["draw"] for v in variants.values()}) == 3 and variants["C"] == variants["D"], "C/D differ")
    require(len({v["png"] for v in variants.values()}) == 3, "layout variants missing")
    records["variants"] = variants

    library = sample("library")
    seq = []
    for shot in library["shots"]:
        g = geometry(library, shot["id"])
        im = plate("library-"+shot["id"], library, shot["id"])
        prop = g["props"][0]
        x, y = map(round, prop["centrePx"])
        ink = count_colour(im, x-18, y-17, x+18, y+17, (63, 131, 130))
        require(ink > 120, "missing cover pigment around projected holder")
        seq.append(dict(shot=shot["id"], id=prop["id"], holder=prop["holder"], location=prop["location"],
                        centre=prop["centrePx"], ink=ink))
    require([f["holder"] for f in seq] == [None, "qingxi", "qingxi", "taozi"], "four-step custody")
    require(len({f["id"] for f in seq}) == 1 and seq[0]["location"] == "shelf", "wrong copy")
    records["library"] = seq
    reach = geometry(library, "reach")["people"][0]["reach"]
    require(reach["attempted"] and not reach["held"] and reach["status"] == "short", "reach not isolated")
    near(reach["gapCm"], 5, "target - standing reach - tiptoe")
    library["place"]["shelf"] = 188
    close = geometry(library, "reach")["people"][0]["reach"]
    require(close["status"] == "within" and not close["held"], "reachable is not taken")
    alternate = deepcopy(library)
    alternate["place"]["shelf"] = 211
    alternate["shots"][0]["cast"][1]["unassisted"] = True
    alternate["shots"][0]["props"][0].update(holder="qingxi", location="hand")
    blocked = compile_scene(alternate, "reach")
    require(not blocked["ready"] and any(i["code"] == "reach_conflict" for i in blocked["issues"]), "impossible reach")
    records["reach"] = {"attempt": reach, "within": close, "impossible": "reach_conflict"}
    other = sample("other")
    alt_plate = plate("same-model-other-copy", other, "offer")
    require(digest(alt_plate) != files["library-offer"]["sha256"], "different copy failed to change visible positions")
    records["copyComparison"] = [p["id"] for p in geometry(other, "offer")["props"]]

    reverse = sample("reverse")
    windows = []
    for shot, side, sun in (("front", "left", 223), ("back", "right", 1075)):
        g = geometry(reverse, shot)
        im = plate("reverse-"+shot, reverse, shot)
        area = count_colour(im, sun-17, 132, sun+17, 161, (255, 241, 193))
        require(g["window"]["wall"] == "west" and g["window"]["screen"] == side and area > 850,
                "west light missing in reverse")
        windows.append(dict(shot=shot, westWall=side, sampledSunPixels=area))
    records["reverse"] = windows
    mark = sample("bookmark")
    images = {s["id"]: plate("bookmark-"+s["id"], mark, s["id"], save=s["id"] in ("day13", "day64"))
              for s in mark["shots"]}
    require(digest(images["day13"]) == digest(images["lookback"]), "day 100 recall leaked a later crease")
    require(digest(images["day64"]) == digest(images["today"]), "current crease not retained")
    delta = ImageChops.difference(images["day13"], images["day64"]).getbbox()
    require(delta and delta[0] >= 560 and delta[2] <= 665 and delta[1] >= 130 and delta[3] < 247,
            "crease changed unrelated pixels")
    records["bookmark"] = dict(creaseBounds=delta, hashes={k: digest(v) for k, v in images.items()})
    probe = sample("roof")
    del probe["people"][1]["height"]
    probe["place"]["rail"] = None
    missing = compile_scene(probe)
    require(len(missing["geometry"]["people"]) == 1 and missing["geometry"]["rail"]["topPx"] is None and
            "155 cm" not in missing["draw"], "fabricated authoritative dimensions")
    records["missing"] = sorted(item["code"] for item in missing["issues"])
    report = dict(status="pass", records=records, files=files, seconds=round(time.monotonic()-start, 3),
                  scope="synthetic scene math, isolated raster checks and local compiler only",
                  tolerances=dict(floatingPoint=1e-7, plateEdgesPx=2.5, rasterFraction=.012))
    if out:
        (out/"measurements.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    result = run(parser.parse_args().out)
    print(json.dumps(dict(status=result["status"], seconds=result["seconds"], cases=len(result["records"]),
                          images=len(result["files"]))))
