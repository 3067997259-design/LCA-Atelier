"""Independent negative controls for administrative CLI and route coverage.

Use tests/p07_qa_models.py --case limits. Uses only a temporary HTTPS peer.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_scope import area, scoped
from p07_qa_lab import require
from gemini_fixture import MODEL, OLD_MODEL, options, rig
from model_fixture import graph, Fault


def exercise(s):
    s.start()
    s.enroll(aspect_ratio="16:9", image_size="1K")
    branch = graph.template("branch")
    branch["nodes"][2] = graph.node("Generate", "coast", 516, 0, preset="normal")
    s.api("new", dict(id="one", name="沿海分支", graph=branch))
    request = dict(flow="one", rev=1, request="湖边")
    estimate = s.api("estimate", request)
    trial = s.preview(request)
    require(estimate["count"] == 0 and estimate["skipped"] == ["coast"] and not trial["actions"]
            and not s.n, "Expected the local arm alone")
    plan = s.api("plan", dict(flow="one", rev=1, probeRun=trial["id"]))
    route = dict(canPublish=plan["canPublish"], uncovered=plan["uncovered"], skipped=estimate["skipped"],
                 externalActions=len(trial["actions"]), releaseBefore=s.api("state")["active"])
    try:
        s.publish(trial, cap=3, parallel=1)
    except Fault as err:
        route.update(published=False, code=err.code)
    else:
        route.update(published=True, code=None)
    route.update(releaseAfter=s.api("state")["active"])
    s.record("local-only trial, model arm unvisited")

    def cli(*args):
        return s.cmd("atelier.cmd", *args, check=False)

    data = cli("model", "add", "paint", "--connection", "light", "--model-id", "models/" + MODEL,
               "--capability", "image", "--manual", "--aspect-ratios", "default,1:1",
               "--image-sizes", "default,1K")
    require(data["ok"], "Malformed model control")
    declaration = {k: data[k] for k in
                   ("modelId", "declared", "builtin", "aspect_ratios", "image_sizes", "max_refs")}
    small = cli("model", "add", "small", "--connection", "light", "--model-id", OLD_MODEL,
                "--capability", "image", "--builtin")
    require(small["ok"], "Builtin model control")
    requested = {}
    for name, model, key, value in [
        ("valid", "paint", "--aspect-ratio", "1:1"),
        ("manualratio", "paint", "--aspect-ratio", "16:9"),
        ("manualsize", "paint", "--image-size", "2K"),
        ("builtin", "small", "--image-size", "1K"),
    ]:
        result = cli("preset", "add", name, "--model", model, key, value)
        requested[name] = {"accepted": result["ok"], "code": result.get("code"), "value": value}
    require(requested["valid"]["accepted"], "Positive control failed")
    for args in [
        ("flow", "new", "手工声明约束", "--id", "probe", "--template", "blank"),
        ("node", "add", "probe", "Request", "--id", "start", "--expect", "1"),
        ("node", "add", "probe", "Generate", "--id", "paint", "--param", "preset=valid",
         "--param", "aspect_ratio=16:9", "--expect", "2"),
        ("node", "add", "probe", "Output", "--id", "out", "--expect", "3"),
        ("edge", "connect", "probe", "start.text", "paint.text", "--id", "a", "--expect", "4"),
        ("edge", "connect", "probe", "paint.image", "out.image", "--id", "b", "--expect", "5"),
        ("run", "estimate", "probe", "测试图", "--expect", "6"),
    ]:
        result = cli(*args)
        if not result["ok"]:
            break
    override = dict(accepted=result["ok"], step=list(args[:2]), code=result.get("code"),
                    plannedRatios=[a["aspect_ratio"] for a in result.get("actions", [])])
    require(s.n == 0, "No peer traffic expected")
    checks = {
        "prohibitedPublish": not route["canPublish"] and not route["published"]
                             and route["releaseAfter"] == route["releaseBefore"],
        "uncoveredArm": route["uncovered"] == ["coast"],
        "declaredManual": declaration["declared"] == "manual" and declaration["modelId"] == MODEL,
        "declaredLimits": not requested["manualratio"]["accepted"] and not requested["manualsize"]["accepted"],
        "builtinLimits": not requested["builtin"]["accepted"],
        "nodeOverride": not override["accepted"] and override["code"] == "capability",
    }
    s.write("limits.json", dict(route=route, declaration=declaration, presets=requested, override=override,
                                received=s.n, criteria=checks, ok=all(checks.values())))
    s.record("CLI declarations, model presets and node-level override")


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    with rig(args) as studio:
        exercise(studio)
