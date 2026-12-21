"""Reconstruct Round 3's edges as data only. Never import or run the old setup script.

The pre-fix probe was run from an isolated copy before the review code changed.
Run without --before for the current product. The local trial uses real NodeTool.
"""

from __future__ import annotations

import argparse
import ast
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time
from types import SimpleNamespace

from PIL import Image

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT))
from atelier2 import common, engine, graph, identity, operations, studio  # noqa: E402


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def historic_wires():
    path = PRODUCT.parent.parent / "tools" / "run_round3_stage3a.py"
    source = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(item for item in source.body if isinstance(item, ast.FunctionDef) and item.name == "wire_fallback_redraw")
    return [tuple(ast.literal_eval(arg) for arg in node.args) for node in ast.walk(fn)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_edge"]


def offline_vision():
    g = graph.template("jury")
    g["nodes"] = [n for n in g["nodes"] if n["id"] not in ("judge", "select")] + [
        graph.node("BlindAnonymize", "hide"), graph.node("VisionJudge", "judge"),
        graph.node("VisionAggregate", "select", threshold=0, tiePolicy="first")]
    next(e for e in g["edges"] if e["target"] == "judge")["target"] = "hide"
    g["edges"].append(graph.edge("anonymous", "hide", "batch", "judge", "batch"))
    return g


@contextmanager
def fresh_studio(home):
    assert home.is_absolute() and not home.exists() and not home.is_junction()
    os.environ["ATELIER_V2_HOME"] = str(home)
    assert common.home_path() == home
    home.mkdir()
    common.mark_edition(home)
    auth = identity.Identity(home)
    app = studio.Studio(home, auth.stamp)
    try:
        yield app
    finally:
        app.close()


def wait(app, run):
    limit = time.monotonic() + 60
    while True:
        item = app.status(run["id"])
        if not item["pending"]:
            return item
        assert time.monotonic() < limit, item["id"]
        time.sleep(0.05)


def probe_old_edges(app):
    template = graph.template("scene-adaptive-studio")
    wires = historic_wires()
    targets = {w[3] for w in wires if w[1:3] == ("repair_gate", "fallbackText")}
    assert targets == {"fb_draft_brief", "fb_refine_brief"}
    assert ("fallback_refine", "image", "fallback_join", "fallback") in {w[1:] for w in wires}
    assert ("fallback_join", "image", "out", "image") in {w[1:] for w in wires}
    # Call the product's real text combiner and merge with changing, synthetic opinions and pixels.
    rows = []
    for _ in range(2):
        marker = "reject-" + secrets.token_hex(6)
        ctx = SimpleNamespace(note={}, archive=app.archive)
        slots = {("repair_gate", "fallbackText"): {"kind": "text", "text": marker},
                 ("stage1_refs", "text"): {"kind": "text", "text": "合成全身参考"},
                 ("stage2_refs", "text"): {"kind": "text", "text": "合成锁脸参考"}}
        found = {}
        for target in targets:
            inputs = {dst: slots[(src, port)] for _, src, port, end, dst in wires if end == target}
            actual = operations.prompt_format(ctx, {"slotCount": 2, "template": "{in1}\n{in2}"}, inputs)
            found[target] = marker in actual["text"]["text"]
        pixels = Image.new("RGB", (81, 64), tuple(secrets.token_bytes(3)))
        record = app.archive.put(pixels)
        joined = operations.fallback_image(ctx, {}, {"primary": {"kind": "rejected"}, "fallback": record})
        assert all(found.values()) and joined["image"] == record
        rows.append(dict(opinionSha=common.sha(marker.encode()), textReached=found,
                         fallbackSha=record["sha256"], unjudgedMergeSha=joined["image"]["sha256"]))
    return {"builtin": {"nodes": len(template["nodes"]), "edges": len(template["edges"]),
                        "reviewInputs": [e for e in template["edges"] if e["target"] in {"repair_gate", "out"}]},
            "scriptSha": fingerprint(PRODUCT.parent.parent / "tools" / "run_round3_stage3a.py"),
            "scriptEdges": wires, "unitReplay": rows}


def main(args):
    assert not args.out.exists()
    output = {"probe": "isolated copy, local NodeTool, real graph functions, synthetic input",
              "files": {f: fingerprint(PRODUCT / "atelier2" / f) for f in
                        ("engine.py", "graph.py", "operations.py", "providers.py", "experiments.py")}}
    with fresh_studio(args.temp.resolve()) as app:
        output["edges"] = probe_old_edges(app)
        doc = app.db.new({"name": "三稿匿名复查", "graph": offline_vision()})
        job = wait(app, app.preview(dict(flow=doc["id"], rev=doc["rev"], request="合成图书馆")))
        assert job["state"] == "delivered", job.get("error")
        parent = app.db.item(job["id"], trace=True)
        tickets = next(s for s in parent["trace"] if s["id"] == "select")["inputs"]["ballots"]
        output["vision"] = {"id": job["id"], "state": job["state"], "counts": job["counts"],
                            "originals": [p["sha256"] for p in tickets["batch"]["items"]],
                            "aliasToIndex": tickets["aliasToIndex"], "ticketsHash": common.digest(tickets)}
        assert len(set(output["vision"]["originals"])) == 3
        for mode in ("review", "aggregate"):
            request = {"id": job["id"], "mode": mode}
            try:
                bundle = engine.review_plan(parent, request, app.archive, app.implementation)
            except common.Fault as e:
                assert args.before and e.code == "reuse"
                assert ("aggregate" if mode == "review" else "原候选与历史作业不符") in str(e)
                output["vision"][mode] = {"blocked": True, "code": e.code, "error": str(e)}
            else:
                assert not args.before or mode == "aggregate"
                child = wait(app, app.fork(request))
                assert child["state"] == "delivered" and child["counts"]["draws"] == 0
                output["vision"][mode] = {"id": child["id"], "state": child["state"], "counts": child["counts"],
                                          "nodes": [n["type"] for n in bundle["graph"]["nodes"]]}
        assert not app.providers.actions(job["id"])
        if args.before:
            # Isolate the second bug: "aggregate" succeeds only if the batch lacks the anonymizer's metadata.
            plain = offline_vision()
            plain["nodes"] = [n for n in plain["nodes"] if n["id"] != "hide"]
            plain["edges"] = [e for e in plain["edges"] if e["source"] != "hide"]
            next(e for e in plain["edges"] if e["target"] == "hide")["target"] = "judge"
            doc = app.db.new({"name": "单独验证匿名映射缺口", "graph": plain})
            original = wait(app, app.preview(dict(flow=doc["id"], rev=doc["rev"], request="合成图书馆")))
            reweighted = wait(app, app.fork({"id": original["id"], "mode": "aggregate"}))
            assert reweighted["state"] == "delivered" and reweighted["counts"]["draws"] == 0
            output["withoutAnonymizer"] = {"id": original["id"], "child": reweighted["id"],
                                             "state": reweighted["state"], "counts": reweighted["counts"]}
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(output, handle, ensure_ascii=False, indent=2)
    print(json.dumps(output["vision"], ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temp", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--before", action="store_true")
    main(p.parse_args())
