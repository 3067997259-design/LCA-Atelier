"""Real local author routes for C3/C4/E3. Native CLI and signed API records only, no provider calls."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_sequence_acceptance import (Server, V, PY, canonical, digest, local_network, require, rgb, sha,
                                      source, visit, write)


def perform(app, key, rev, shot, variant="C", *, flow="shot_card", flow_rev=1):
    args = (key, "--rev", rev, "--shot", shot, "--variant", variant, "--flow", flow, "--flow-rev", flow_rev)
    began = time.monotonic()
    plan = app.cli("scene", "estimate", *args)
    require(plan["count"] == 0 and not plan["actions"], "route would contact an external service")
    result = app.cli("scene", "run", *args)
    record = app.cli("run", "show", result["id"], "--wait", 85)
    require(record["state"] == "delivered" and not record["actions"], "unexpected state/actions")
    require(record["seal"] == plan["seal"] and record["sceneBinding"]["assets"] == plan["scenePlan"]["assets"],
            "actual run differs from preview")
    snap = record["sceneBinding"]["snapshot"]
    require((snap["id"], snap["rev"], snap["shot"], snap["variant"]) == (key, rev, shot, variant),
            "snapshot mismatch")
    steps = {t["id"]: t for t in record["trace"] if t["status"] == "completed"}
    c = snap["compiled"]
    brief = steps["brief"]
    for slot, channel in (("text", "draw"), ("direction", "director"), ("checks", "judge")):
        require(brief["outputs"][slot]["text"] == c[channel], f"brief outlet {slot} differs")
    require(brief["detail"]["selected"] == c["selection"] and c["digest"] == brief["detail"]["compiled"] and
            c["request"] == brief["inputs"]["text"]["text"], "scene brief mismatch")
    png, mime = visit(app.home, "/api/runs/"+record["id"]+"/image")
    require(mime == "image/png" and sha(png) == record["sha256"], "final image drift")
    row = dict(scene=key, rev=rev, shot=shot, variant=variant, flow=flow, flowRev=flow_rev,
               seconds=round(time.monotonic()-began, 3), run=result["id"], sceneDigest=snap["digest"],
               previewSeal=plan["seal"], graph=record["hash"], status=record["state"], providerActions=0,
               trace=digest(record["trace"]), counts=record["counts"], nodes=list(steps), image=sha(png),
               selection=[s["id"] for s in c["selection"]], identities=record["sceneBinding"]["assets"],
               channels={k:sha(c[k].encode()) for k in ("request","director","draw","judge")})
    app.report["runs"].append(row)
    print("local", flow, flow_rev, key, rev, shot, variant, record["state"], flush=True)
    return row, steps, c, record, png


def channels(app, version, variant, filename):
    result = perform(app, "scale", 1, "stand", variant, flow="routing", flow_rev=version)
    row, steps, c, record, png = result
    has_guide = variant == "D"
    require(("guide" in steps) == has_guide, "unexpected guide activity")
    require(steps["director"]["inputs"]["text"]["text"] == c["director"] and
            steps["draft"]["inputs"]["text"] == steps["director"]["outputs"]["text"] and
            steps["main"]["inputs"]["text"]["text"] == c["draw"] and
            steps["main_jury"]["inputs"]["text"]["text"] == c["judge"], "wrong downstream channel")
    require(steps["main"]["inputs"]["image"]["sha256"] == steps["draft"]["outputs"]["image"]["sha256"],
            "final pass skipped its draft image")
    require(len(record["reviewBatches"]) == 1 and record["reviewBatches"][0]["seatCount"] == 3 and
            record["reviewBatches"][0]["candidates"][0]["sha256"] == row["image"], "wrong review candidate")
    require(row["counts"].get("guides", 0) == int(has_guide) and row["counts"]["draws"] == 2,
            "local action counts differ from graph")
    if has_guide:
        guide = steps["guide"]["outputs"]["image"]
        require(guide == steps["draft"]["inputs"]["image"] and guide["sha256"] == sha(filename.read_bytes()) and
                steps["draft"]["detail"]["inputSize"] == [1200, 800], "draft did not receive exported guide")
        row["guide"] = dict(node=guide["node"], sha256=guide["sha256"], width=guide["width"], height=guide["height"],
                            bytes=guide["bytes"], recipient="draft.image")
    else:
        require("image" not in steps["draft"]["inputs"], "guide reached text-only draft")
    body = c["draw"]
    require(("155 cm" in body and "110 cm" in body) == (variant != "A") and
            ("X=46 cm" in body) == (variant in "CD"), "wrong numerical/layout variant")
    require(all("UNPUBLISHED_SCALE_NOTE" not in str(part) for part in
                (record["trace"], record["sceneBinding"], record["request"])), "private note leak")
    return row, png, body


def variants(app, folder, out):
    cli = app.cli
    sample = cli("scene", "new", "--id", "scale_fixture", "--sample", "roof")["doc"]
    sample["shots"][0]["facts"].append(dict(id="private", subject="qingxi", property="保密标记",
                                            status="confirmed", use="local_only", value="UNPUBLISHED_SCALE_NOTE"))
    original = app.post("new", dict(id="scale", doc=sample))
    require("UNPUBLISHED_SCALE_NOTE" in str(original["doc"]), "positive private marker control")
    require(original["rev"] == 1, "unexpected initial revision")
    ctrl = ("scale", "--rev", 1, "--shot", "stand")
    paths = {}
    for item in ("guide", "ruler"):
        file = folder/(item+".png")
        params = ("--ruler",) if item == "ruler" else ()
        receipt = cli("scene", "guide", *ctrl, "--file", file, "--variant", "D", *params)
        require(receipt["file_sha256"] == sha(file.read_bytes()) and receipt["width"] == 1200 and
                receipt["height"] == 800, "wrong exported picture")
        if out:
            (out/file.name).write_bytes(file.read_bytes())
        paths[item] = file
    require(paths["guide"].read_bytes() != paths["ruler"].read_bytes(), "annotations indistinguishable")
    cli("flow", "new", "构图引导 · 旁路试验", "--id", "routing", "--source", "shot_guided", "--expect", 1)
    initial = cli("flow", "show", "routing")
    graph = initial["graph"]
    guide_node = next(n for n in graph["nodes"] if n["id"] == "guide")
    require(guide_node["type"].endswith(".ShotGuide") and
            any(e["source"] == "guide" and e["target"] == "draft" and e["targetHandle"] == "image"
                for e in graph["edges"]), "unconnected chosen guide")
    cli("scene", "estimate", *ctrl, "--flow", "routing", "--variant", "C", refused="guide_required")
    rows, images, prompts = {}, {}, {}
    rows["D"], images["D"], prompts["D"] = channels(app, 1, "D", paths["guide"])
    # Removing a text-to-image producer means the following draft must accept text without that image.
    # Keep the same draft ID, outlet and all subsequent links. Only the two related input edges are removed.
    bypass = deepcopy(graph)
    bypass["nodes"] = [n for n in bypass["nodes"] if n["id"] != "guide"]
    draft = next(n for n in bypass["nodes"] if n["id"] == "draft")
    require(draft["type"].endswith(".ShotGuided"), "unexpected draft node")
    prior_type = draft["type"]
    draft["type"] = prior_type.removesuffix("ShotGuided")+"ShotPaint"
    draft["data"]["stage"] = "draft"
    bypass["edges"] = [e for e in bypass["edges"] if "guide" not in (e["source"], e["target"])]
    file = folder/"bypass.json"
    write(file, bypass)
    inspected = cli("flow", "inspect", "routing", "--file", file)
    wrote = cli("flow", "save", "routing", "--expect", 1, "--file", file, "--sha256", inspected["file_sha256"])
    require(wrote["rev"] == 2, "bypass not saved")
    cli("scene", "estimate", *ctrl, "--flow", "routing", "--variant", "D", refused="guide_required")
    for v in "ABC":
        rows[v], images[v], prompts[v] = channels(app, 2, v, paths["guide"])
    cli("flow", "restore", "routing", "--expect", 2, "--rev", 1)
    back = cli("flow", "show", "routing")
    require(back["rev"] == 3 and digest(back["graph"]) == digest(initial["graph"]), "failed to undo bypass")
    rows["undo"], images["undo"], prompts["undo"] = channels(app, 3, "D", paths["guide"])
    require(len({r["sceneDigest"] for r in rows.values()}) == 1, "used a different scene")
    require(len({r["channels"]["judge"] for r in rows.values()}) == 1, "auditing basis varied")
    require(len(set(prompts.values())) == 3 and prompts["C"] == prompts["D"] == prompts["undo"],
            "variant text inputs not controlled")
    require(len(set(images.values())) == 3 and images["C"] == images["D"] == images["undo"],
            "C and D should reproduce the exact same deterministic plate")
    if out:
        for v in "ABCD":
            (out/("route-"+v+".png")).write_bytes(images[v])
        write(out/"route-graphs.json", dict(connected=graph, bypass=bypass, restored=back["graph"]))
        write(out/"draw-inputs.json", prompts)
    app.report["cases"]["comparison"] = dict(revisions=[1, 2, 3], connected=digest(graph), bypass=digest(bypass),
        restored=digest(back["graph"]), guide=sha(paths["guide"].read_bytes()), ruler=sha(paths["ruler"].read_bytes()),
        soleGuideRecipient="draft.image", sameScene=True, sameJudge=True, uniqueInputs=3, uniqueFinalPNGs=3,
        incompatibleRejected="guide_required", localActionsOnly=True,
        limitation="C and D share an identical deterministic composition. Real provider input, quality and cost unmeasured.")
    require(cli("scene", "show", "scale")["digest"] == original["digest"], "graph edits changed a project")


def swatch(file, code, colour):
    """Synthetic calibration rectangles. They have no author or world provenance."""
    with Image.new("RGB", (160, 200), "#FFE7AA") as image:
        d = ImageDraw.Draw(image)
        d.rounded_rectangle((8, 8, 151, 189), radius=18, fill=colour)
        d.polygon([(17, 106), (76, 23), (142, 106)], fill="#1B4055")
        d.rectangle((38, 72, 111, 124), fill=colour)
        d.text((31, 142), code, fill="#19243A")
        image.save(file, "PNG")


def by_subject(entries):
    return {e["subject"]: e["binding"] for e in entries}


def garment(data):
    with rgb(data) as image:
        result = []
        # Read the two halves independently without trusting projected skeleton coordinates.
        for start, end in ((250, 565), (635, 950)):
            with image.crop((start, 275, end, 512)) as region:
                colours = {colour:n for n, colour in region.getcolors(maxcolors=region.width*region.height)}
                result.append(dict(amber=colours.get((231, 171, 70), 0), ocean=colours.get((81, 135, 163), 0)))
        return result


def bindings(app, folder, out):
    cli = app.cli
    cases = app.report["cases"]
    prototype = cli("scene", "new", "--id", "room", "--sample", "library")
    doc = deepcopy(prototype["doc"])
    people, place, book = doc["people"], doc["place"], doc["objects"][0]
    rows = (
        (people[0], "T", "character", "actor", {"amber":"#E7AB46", "ocean":"#5187A3"}),
        (people[1], "Q", "character", "actor", {"ocean":"#5187A3", "amber":"#E7AB46"}),
        (place, "Hall", "place", "wide", {"":"#9ACCAB"}),
        (book, "Book", "object", "object", {"":"#3F8382"}),
    )
    private_note = "AUTHOR_PRIVATE_ASSET_NOTE"
    material_hashes = {}
    for profile, code, kind, purpose, colours in rows:
        entity = "e"+code
        cli("entity", "create", "--id", entity, "--kind", kind, "--world", doc["world"],
            "--name", profile["name"], "--map", profile["id"]+"@main", "--strict-branch",
            "--private-notes", private_note, "--source", "synthetic-test")
        profile["slot"] = dict(entity=entity, rev=1)
        for variant, colour in colours.items():
            label = code+variant
            mat, bind = "m"+label, "b"+label
            filename = folder/(mat+".png")
            swatch(filename, label, colour)
            cli("material", "import", mat, "--file", filename, "--expect", 0,
                "--label", label, "--purpose", purpose)
            png, mime = visit(app.home, "/api/materials/"+mat+"/1")
            require(mime == "image/png", "bad registered material")
            material_hashes[bind] = sha(png)
            args = ("--variant", variant) if variant else ()
            cli("binding", "create", "--id", bind, "--entity", entity, "--material", mat, "--version", 1,
                "--purpose", purpose, "--status", "adopted", "--branch", "main", *args)
    require(len(set(material_hashes.values())) == 6, "synthetic swatches must be distinct")
    for frame in doc["shots"]:
        for actor in frame["cast"]:
            if actor["visible"]:
                actor["outfitId"] = "amber" if actor["id"] == "taozi" else "ocean"
    frame = doc["shots"][0]
    frame["cast"][0].update(outfit="HIDDEN_OBSERVER_OUTFIT", outfitId="no_such_option")
    frame["facts"].append(dict(id="secret", subject="copy-a", property="内页备注", value="HIDDEN_INSIDE_NOTE",
                               status="confirmed", use="local_only"))
    saved = app.post("save", dict(id="room", rev=1, doc=doc))
    require(saved["rev"] == 2, "binding scene not persisted")
    first, _, c, data, _ = perform(app, "room", 2, "reach")
    active = {"qingxi":"bQocean", "library-a":"bHall", "copy-a":"bBook"}
    require(by_subject(first["identities"]) == active and first["selection"] == list(active),
            "hidden observer or wrong library material selected")
    for private in ("HIDDEN_OBSERVER_OUTFIT", "HIDDEN_INSIDE_NOTE", private_note, "no_such_option"):
        require(private not in str(data), "hidden text entered workflow")
    first_export = app.post("export", dict(id="room", rev=2, shot="reach"))
    require("slot" not in str(first_export) and "HIDDEN_" not in str(first_export), "hidden material leaked")
    before, _, first_offer, record, left = perform(app, "room", 2, "offer")
    expected = {"taozi":"bTamber", **active}
    require(by_subject(before["identities"]) == expected and before["selection"] == list(expected),
            "third-person selections incomplete")
    for asset in before["identities"]:
        require(asset["sha256"] == material_hashes[asset["binding"]] and asset["version"] == 1 and
                asset["bindingRev"] == 1 and asset["rev"] == 1, "not pinned to exact asset version")
    changed = deepcopy(saved["doc"])
    costumes = changed["shots"][2]["cast"]
    for field in ("outfit", "outfitId"):
        costumes[0][field], costumes[1][field] = costumes[1][field], costumes[0][field]
    saved2 = app.post("save", dict(id="room", rev=2, doc=changed))
    after, _, second_offer, _, right = perform(app, "room", 3, "offer")
    swapped = dict(expected, taozi="bTocean", qingxi="bQamber")
    require(by_subject(after["identities"]) == swapped, "wrong owner after wardrobe change")
    require(before["image"] != after["image"] and first_offer["draw"] != second_offer["draw"], "wardrobe ignored")
    counts_before, counts_after = garment(left), garment(right)
    require(counts_before[0]["amber"] > 500 and counts_before[1]["ocean"] > 500 and
            counts_after[0]["ocean"] > 500 and counts_after[1]["amber"] > 500, "left/right pigment swap missing")
    people_before = first_offer["geometry"]["people"]
    people_after = second_offer["geometry"]["people"]
    for a,b in zip(people_before, people_after):
        require(all(a[k] == b[k] for k in ("id", "joints", "headPx", "footPx", "appearance")),
                "wardrobe changed identity, pose or body")
    if out:
        (out/"before-swap.png").write_bytes(left)
        (out/"after-swap.png").write_bytes(right)
    cases["selection"] = dict(before=expected, firstPerson=active, after=swapped, materialHashes=material_hashes,
                              dominantPixels=[counts_before, counts_after], graphReceivedNoHiddenText=True,
                              note="Colours are drawn by the local outfit text. Bindings are verified selection evidence, not images used by the local painter.")
    print("wardrobe, place, book and observer checks", flush=True)
    # Every refusal below is checked before running anything that could alter a ledger.
    errors = {}
    base = saved2["doc"]
    cli("entity", "create", "--id", "outside", "--kind", "character", "--world", "another_place",
        "--name", people[0]["name"], "--map", "taozi@main", "--strict-branch")
    for key, error in (("wrong_world", "scene_scope"), ("wrong_branch", "scene_scope"),
                       ("wrong_identity", "scene_scope"), ("wrong_kind", "scene_scope"),
                       ("wrong_outfit", "asset_unavailable")):
        bad = deepcopy(base)
        if key == "wrong_world":
            bad["people"][0]["slot"]["entity"] = "outside"
        elif key == "wrong_branch":
            bad["branch"] = "alternate"
        elif key == "wrong_identity":
            bad["people"][0]["slot"]["entity"] = "eQ"
        elif key == "wrong_kind":
            bad["place"]["slot"]["entity"] = "eT"
        else:
            bad["shots"][2]["cast"][0]["outfitId"] = "never-adopted"
        app.post("new", dict(id=key, doc=bad))
        errors[key] = cli("scene", "estimate", key, "--shot", "offer", "--rev", 1, refused=error)["code"]
    where = next(s for s in before["identities"] if s["subject"] == "library-a")
    # A real missing registered file, moved only in this brand-new test library and restored in finally.
    app.verify_owner()
    sha256 = where["sha256"]
    registered = app.home/"objects"/sha256[:2]/(sha256+".png")
    held = folder/"held-local-reference.png"
    require(registered.is_file() and registered.resolve() == registered and
            registered.is_relative_to(app.home) and sha(registered.read_bytes()) == sha256 and
            not held.exists(), "fixture ownership mismatch")
    registered.rename(held)
    try:
        errors["missing_original"] = cli("scene", "estimate", "room", "--rev", 2, "--shot", "offer",
                                         refused="file_missing")["code"]
    finally:
        app.verify_owner()
        require(not registered.exists() and sha(held.read_bytes()) == sha256, "reference changed")
        held.rename(registered)
    require(sha(registered.read_bytes()) == sha256, "failed to restore synthetic reference")
    cli("binding", "update", "bTamber", "--expect", 1, "--status", "disabled")
    errors["revoked"] = cli("scene", "estimate", "room", "--rev", 2, "--shot", "offer",
                            refused="asset_unavailable")["code"]
    recovered = cli("scene", "estimate", "room", "--rev", 3, "--shot", "offer")
    require(by_subject(recovered["scenePlan"]["assets"]) == swapped, "unrelated binding disabled")
    old = cli("run", "show", record["id"])
    require(old["sceneBinding"] == record["sceneBinding"] and old["trace"] == record["trace"] and
            old["sha256"] == record["sha256"], "historical selections or images changed")
    require(len(cli("scene", "runs", "room")["runs"]) == 3, "unexpected retry after refusal")
    cases["scope"] = dict(rejected=errors, unchangedRun=old["id"], unchangedTrace=digest(old["trace"]),
                           unaffectedBinding="bTocean", restoredFile=sha256)
    print("asset scope, removed material and live revocation", flush=True)


def run(root, out, parts):
    (root/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
    report = dict(type="Local CLI and author traces, synthetic selected assets", source=source(), cli=[], http=[],
                  services=[], cases={}, runs=[], probe=sha(Path(__file__).read_bytes()), groups=parts)
    app = Server(root, "studio", report)
    start = time.monotonic()
    try:
        app.start(19348)
        if parts in ("variants", "all"):
            variants(app, root, out)
        if parts in ("bindings", "all"):
            bindings(app, root, out)
        require(app.ledger()["external_actions"] == 0, "unexpected provider ledger activity")
        require(report["source"] == source(), "product files changed, repeat test against stable candidate")
        report.update(status="pass", ledger=app.ledger(), limits="No real provider, private account or artistic adoption.")
    except BaseException as exc:
        report.update(status="failed", code=type(exc).__name__)
        raise
    finally:
        app.stop()
        report.update(seconds=round(time.monotonic()-start, 3), stopped=all(s.get("stopped") for s in report["services"]))
        if out:
            write(out/"records.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--parts", choices=("variants", "bindings", "all"), default="all")
    args = parser.parse_args()
    sys.addaudithook(local_network)
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve() and
            PY.resolve() == Path(sys.executable).resolve(), "use the separate D: test space and local interpreter")
    if args.out:
        args.out.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as tmp:
        result = run(Path(tmp).resolve(), args.out, args.parts)
    print(json.dumps(dict(status=result["status"], runs=len(result["runs"]), seconds=result["seconds"])))
