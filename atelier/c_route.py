"""Explicit same-master edits. No generative model, interpolation of time or silent acceptance."""

import argparse
import math
from collections import Counter
from pathlib import Path
from time import perf_counter

import cv2 as cv
import numpy as np
from PIL import Image

from .canvas import Layer, write_ora, render, read_ora
from .common import digest, read, save, new_run, seal, verify
from .c_measure import evidence, need
from .c_tools import native_stack, load_png
from .experiments_c import paper_scene
from .geometry import audit
from .paper_fix import (
    paper_reference,
    compare_paper,
    blend,
    polygon,
    dilate,
    reconstruct_wood,
    SIZE,
)
from .sight import observe, rgb


def goal(station, x, y, angle):
    if station not in ("U", "V"):
        raise ValueError("Use the registered overhead master U or V")
    for v in (x, y, angle):
        if type(v) not in (int, float) or not math.isfinite(v):
            raise ValueError("Expected finite millimetres and degrees")
    s = paper_scene(station)
    s["bookmark"].update(cx=x, cy=y, angle=angle)
    return s


def patch(name, base, where):
    visible = np.asarray(where) > 0
    target = np.zeros((1024, 1024, 4), np.uint8)
    target[visible, :3] = base[visible]
    target[visible, 3] = 255
    return Layer(name, Image.fromarray(target))


def master(image, station):
    need(image.size == SIZE and image.mode == "RGB", "Use an opaque RGB master")
    need(station in ("U", "V"), "Unknown station")
    ref = paper_reference(paper_scene(station))
    observed = observe(image, ref["side"])
    score = compare_paper(observed, ref)
    need(score["pass"] and observed.get("quality", 0) >= 0.79, "Unregistered master")
    # The texture transform and plate always start from this same input.
    pixels = rgb(image)
    q = np.float32(observed["corners"])
    hole = observed["holes"][0]
    hole_area = np.zeros(SIZE, np.uint8)
    cv.circle(
        hole_area,
        tuple(np.rint(hole["xy"]).astype(int)),
        int(math.ceil(1.35 * hole["radius"])) + 4,
        255,
        -1,
    )
    texture = cv.inpaint(pixels, hole_area, 4, cv.INPAINT_TELEA)
    core = q.mean(axis=0) + (q - q.mean(axis=0)) * np.float32([0.92, 0.974])
    erase = dilate(polygon(q), 15)
    exposure = cv.GaussianBlur(erase, (9, 9), 1.25)
    plate = blend(pixels, reconstruct_wood(pixels, erase), exposure)
    return dict(
        station=station,
        image=image.copy(),
        ref=ref,
        detected=observed,
        score=score,
        texture=texture,
        anchors=core.astype(np.float32),
        plate=plate,
        exposure=exposure,
        original=pixels,
    )


def ink(m, ref, strong=False):
    # Straight alpha artwork is rendered into binary local edit layers for
    # a pixel-exact Krita round trip. The original remains the bottom layer.
    quad = np.float32(ref["corners"])
    projection = cv.getPerspectiveTransform(m["anchors"], quad)
    material = cv.warpPerspective(m["texture"], projection, SIZE, flags=cv.INTER_CUBIC)
    shape = cv.subtract(polygon(quad, True), polygon(ref["ring"], True))
    translated = cv.warpAffine(shape, np.float32([[1, 0, 1.7], [0, 1, 2.6]]), SIZE)
    shade = np.uint8(cv.GaussianBlur(translated, (13, 13), 1.9) * 0.24)
    surface = blend(m["plate"], [92, 59, 38], shade)
    strip = blend(surface, material, shape)
    edge = np.zeros(SIZE, np.uint8)
    for vertices in (quad, ref["ring"]):
        seq = np.rint(np.array(vertices) * 16).astype(np.int32)
        cv.polylines(
            edge, [seq], True, 246 if strong else 194, 2 if strong else 1, cv.LINE_AA, 4
        )
    strip = blend(strip, [91, 75, 65] if strong else [117, 93, 76], edge)
    return strip, surface, (shape | edge), shade


def position(m, x, y, angle, protect=None, budget=2):
    if type(budget) is not int or not 0 <= budget <= 2:
        raise ValueError("At most two attempts")
    if protect is not None and (protect.mode != "L" or protect.size != SIZE):
        raise ValueError("Protect with a single-channel mask of the same size")
    s = goal(m["station"], x, y, angle)
    log = dict(
        target=[x, y, angle],
        decision="review",
        attempts=[],
        outside=0,
        changed=0,
        allowed=0,
        source=m["station"],
        reason=None,
    )
    bottom = Layer("已校准原图", m["image"].convert("RGBA"))

    def unchanged(reason, status="review"):
        log.update(reason=reason, decision=status)
        return m["image"].copy(), Image.new("L", SIZE), [bottom], log

    if abs(angle) > 10 or not (0 <= x <= 480 and 0 <= y <= 390):
        return unchanged("outside-design-range")
    if not audit(s)["ok"]:
        return unchanged("invalid-geometry")
    req = paper_reference(s)
    if m["ref"] == req:
        return unchanged("master-recalled", "original")
    if not budget:
        return unchanged("no-budget")
    protected_book = dilate(polygon(req["book"]), 9)
    authority = (m["exposure"] > 0) | (dilate(polygon(req["corners"]), 11) > 0)
    rows, cols = np.where(authority)
    if (
        cols.min() < 676
        or cols.max() >= 1011
        or rows.min() < 12
        or rows.max() > 1011
        or authority.mean() > 0.095
        or np.any(authority & (protected_book > 0))
    ):
        return unchanged("unsafe-scope")
    if protect is not None and np.any(authority & (np.asarray(protect) > 0)):
        return unchanged("protected")
    for trial in range(budget):
        new, shade, paper_alpha, shadow_alpha = ink(m, req, trial == 1)
        changed = np.any(new != m["original"], axis=2)
        need(not np.any(changed & ~authority), "Unrequested edit")
        out = Image.fromarray(new)
        seen = observe(out, "right")
        check = compare_paper(seen, req)
        log["attempts"].append(check)
        if not check["pass"] or seen.get("quality", 0) < 0.79:
            continue
        layers = [
            patch("纸签和孔边", new, paper_alpha),
            patch("局部接触投影", shade, shadow_alpha),
            patch("推测补全的木纹", m["plate"], m["exposure"]),
            bottom,
        ]
        need(
            render(SIZE, layers).convert("RGB").tobytes() == out.tobytes(),
            "Layer mismatch",
        )
        t = np.array(req["corners"]).mean(axis=0)
        center = np.array(seen["corners"]).mean(axis=0)
        delta = center - np.array(m["detected"]["corners"]).mean(axis=0)
        log.update(
            decision="candidate",
            reason="optical-check",
            measured=check,
            shift=delta.round(3).tolist(),
            center_error=round(float(np.linalg.norm(center - t)), 3),
            changed=int(changed.sum()),
            allowed=int(authority.sum()),
        )
        return out, Image.fromarray(np.uint8(authority) * 255), layers, log
    return unchanged("failed-postcheck")


def track(station):
    y = 119 if station == "U" else 271
    other = 271 if station == "U" else 119
    return [
        ("across", (430, y, 0)),
        ("angle", (392, y, 10)),
        ("middle", (386, 215, -10)),
        ("far", (427, other, 6)),
        ("return", (392, y, 0)),
    ]


def export(dest, result):
    dest.mkdir()
    image, scope, layers, log = result
    image.save(dest / "result.png")
    scope.save(dest / "area.png")
    ora = dest / "project.ora"
    write_ora(ora, SIZE, layers)
    size, restored = read_ora(ora)
    need(
        render(size, restored).convert("RGB").tobytes() == image.tobytes(),
        "Archive mismatch",
    )
    need(
        restored[-1].image.convert("RGB").tobytes()
        == layers[-1].image.convert("RGB").tobytes(),
        "Master lost",
    )
    log.update(layers=len(layers), result_hash=digest(dest / "result.png"))
    save(dest / "check.json", log)
    return log


def batch(parent, folder):
    src = evidence(parent, "02c-paper")
    rows = read(src / "results.json")["rows"]
    results = {}
    for tag, station in (("up", "U"), ("down", "V")):
        for seed in (1729, 2718, 3141):
            key = f"{tag}_{seed}"
            if key not in rows:
                continue
            row = rows[key]
            asset = src / "cards" / key / "result.png"
            need(
                row["pose"] == station and digest(asset) == row["grade"]["result_hash"],
                "Master mismatch",
            )
            base = load_png(asset, "RGB")
            obj = master(base, station)
            dest = folder / key
            dest.mkdir()
            edits = {}
            for name, params in track(station):
                edits[name] = export(dest / name, position(obj, *params))
            # Check a repeated target after all the others from a newly read master.
            replica = master(load_png(asset, "RGB"), station)
            name, coords = track(station)[2]
            fresh, _, _, again = position(replica, *coords)
            prior = load_png(dest / name / "result.png", "RGB")
            need(
                fresh.tobytes() == prior.tobytes()
                and again["decision"] == edits[name]["decision"],
                "Temporal drift",
            )
            back = load_png(dest / "return" / "result.png", "RGB")
            need(
                back.tobytes() == base.tobytes()
                and edits["return"]["decision"] == "original",
                "Return drift",
            )
            results[key] = dict(
                source_hash=digest(asset),
                station=station,
                edits=edits,
                replay_target=name,
                repeat_change=0,
                return_change=0,
            )
            print(key, [r["decision"] for r in edits.values()], flush=True)
    need(results, "No registered overhead master")
    return results


def main():
    t = perf_counter()
    parser = argparse.ArgumentParser()
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--paper")
    g.add_argument("--base", type=Path)
    parser.add_argument("--from-pose", choices=["U", "V"])
    parser.add_argument(
        "--destination", type=float, nargs=3, metavar=("X_MM", "Y_MM", "DEGREES")
    )
    parser.add_argument("--protect", type=Path)
    parser.add_argument("--budget", type=int, choices=(0, 1, 2))
    parser.add_argument("--native", action="store_true")
    parser.add_argument(
        "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
    )
    args = parser.parse_args()
    if args.paper:
        if any(
            v is not None
            for v in (args.protect, args.from_pose, args.destination, args.budget)
        ):
            parser.error("Batch is fixed. Select --base for custom settings")
        folder = new_run("02c-route")
        rows = batch(args.paper, folder)
        exemplar = next(iter(rows)) + "/middle/project.ora"
        checks = [r for row in rows.values() for r in row["edits"].values()]
    else:
        if not args.from_pose or not args.destination:
            parser.error("Choose --from-pose and --destination")
        ref = master(load_png(args.base, "RGB"), args.from_pose)
        protect = load_png(args.protect, "L") if args.protect else None
        trial = position(
            ref,
            *args.destination,
            protect=protect,
            budget=2 if args.budget is None else args.budget,
        )
        folder = new_run("02c-route")
        rec = export(folder / "edit", trial)
        checks = [rec]
        rows = dict(edit=rec)
        ref["image"].save(folder / "master.png")
        if protect:
            protect.save(folder / "protect.png")
        exemplar = "edit/project.ora"
    if args.native:
        native_stack(args.krita, folder, exemplar, "route")
    tally = dict(Counter(r["decision"] for r in checks))
    meta = dict(
        paper=args.paper,
        native=args.native,
        rows=rows,
        counts=tally,
        source=digest(__file__),
        seconds=round(perf_counter() - t, 3),
        outside=sum(r["outside"] for r in checks),
    )
    save(folder / "results.json", meta)
    if args.paper:
        import json

        code = Path(__file__).with_name("route.html").read_text(encoding="utf8")
        payload = json.dumps(meta, ensure_ascii=False, allow_nan=False).replace(
            "<", "\\u003c"
        )
        (folder / "index.html").write_text(
            code.replace("__SUMMARY__", payload), encoding="utf8"
        )
    seal(folder)
    print("VERIFIED", folder.name, verify(folder), tally, flush=True)
    if tally.get("review"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
