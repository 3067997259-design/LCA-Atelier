"""P07 synthetic receipts. Follow accepted requests to their terminal states.

Restrict every positive transport to the independent local Gemini fixture.
Only predeclared offline requests are used. Never retry an ambiguous action.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_scope import area, scoped
from p07_qa_lab import require
from gemini_fixture import draw, options, rig
from model_fixture import Fault


def exercise(s):
    s.start()
    require(s.lab.base.startswith("https://127.0.0.1:") and s.api("providers")["test"], "Test peer only")
    s.enroll(aspect_ratio="1:1", image_size="1K")
    s.model(kind="edit", ref="editor", profile="modify", max_refs=2, aspect_ratio="1:1")
    s.model(kind="text", ref="pen", profile="writer")

    def capture(response, before, status=None):
        code = response.get("code")
        ct = dict(status=status, accepted=bool(response.get("id") and not code), code=code)
        if ct["accepted"]:
            terminal = s.wait(response["id"], expected=None)
            ct.update(state=terminal["state"], terminalCode=terminal.get("code"),
                      actions=len(terminal.get("actions", ())))
        ct.update(receipts=s.n - before)
        return ct

    s.create("flash", "model", paint=dict(preset="normal"))
    common = ("flash", "纸舟", "--expect", "1")
    estimate = s.cmd("atelier.cmd", "run", "estimate", *common)
    require(estimate["variableOutput"] and estimate["count"] == 1, "Expected one variable-output action")
    before = s.n
    missing = s.cmd("atelier.cmd", "run", "preview", *common, "--approval", estimate["approval"],
                    "--accept-cost", "count", check=False)
    variable = capture(missing, before)
    s.record("author CLI variable-output confirmation omitted")

    def material(version, color):
        raw = draw("foil" + str(version), color)
        reply = s.api("material/import", dict(id="foil", version=version - 1, label="foil", purpose="actor",
                                              data=base64.b64encode(raw).decode("ascii")))
        require(reply["version"] == version, "Material version")
        return reply["image"]["sha256"]

    original = material(1, "#269089")
    s.api("provider/change", dict(kind="permission", rev=0, connection="light", material="foil",
                                  version=1, enabled=True, connectionRev=1))
    newest = material(2, "#7946e6")
    require(newest != original, "Need distinct versions")
    s.create("missing", "reference", refs=dict(selection="foil@2:actor"), paint=dict(preset="modify"))
    data = dict(flow="missing", rev=1, request="合成头像")
    before = s.n
    try:
        est = s.api("estimate", data)
    except Fault as error:
        version = dict(estimated=False, accepted=False, code=error.code, receipts=s.n-before)
    else:
        details = dict(estimated=True, actionCount=est["count"],
                       projectedMaterial=(est["actions"][0]["refs"][0]["image"]["sha256"] == newest
                                          if est["count"] and est["actions"][0].get("refs") else False))
        if "approval" in est:
            status, result = s.http("/api/preview", dict(data, approval=est["approval"], acceptCost="count",
                                                          acceptOutput="variable"), owner=True)
            version = dict(details, **capture(result, before, status))
        else:
            version = dict(details, accepted=False, receipts=s.n-before, code="approval_unavailable")
    s.record("approved v1 only, requested v2")

    s.cmd("atelier.cmd", "skill", "add", "light", "--name", "用色", "--content", "淡青拂晓")
    s.create("shade", "rewrite", rewrite=dict(preset="writer"), paint=dict(preset="normal", skill="light"))
    before = s.n
    trial = s.preview(dict(flow="shade", rev=1, request="日出"))
    require(s.n - before == 2 and "淡青拂晓" in s.lab.rows()[-1]["prompt"], "Skill positive control")
    s.publish(trial, cap=2, parallel=1)
    s.cmd("atelier.cmd", "skill", "set", "light", "--expect", "1", "--content", "紫色夜景")
    before = s.n
    status, result = s.send("fresh-after-change", "日暮")
    stale = capture(result, before, status)
    s.record("new public key after changing a bound Skill")
    criteria = {
        "variable": variable["receipts"] == 0 and
                    "output_unknown" in (variable.get("code"), variable.get("terminalCode")),
        "version": version["receipts"] == 0 and
                   "material_denied" in (version.get("code"), version.get("terminalCode")),
        "staleSkill": stale["receipts"] == 0 and
                      (stale.get("state") == "failed" or status == 409),
    }
    s.write("receipt.json", dict(variable=variable, version=version, staleSkill=stale, criteria=criteria,
                                 ok=all(criteria.values()), totalLoopback=s.n))


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    with rig(args) as studio:
        exercise(studio)
