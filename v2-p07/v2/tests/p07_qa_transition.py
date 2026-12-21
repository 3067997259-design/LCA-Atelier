"""M25 to P07 contract checks, using an isolated synthetic HTTPS receiver."""
from __future__ import annotations

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import require, sha, wire
from p07_qa_scope import area, scoped
from gemini_fixture import options, rig
from model_fixture import Fault


def exercise(s):
    s.start()
    require(s.lab.base.startswith("https://127.0.0.1:") and s.api("providers")["test"], "Test peer only")
    s.enroll(aspect_ratio="1:1", image_size="1K")
    s.change("preset", "byarea", model="ink", image_size="1K")
    s.create("square", "model", paint=dict(preset="normal"))
    s.create("onlysize", "model", paint=dict(preset="byarea"))
    dimensions = []
    for flow, mode, actual, expected_note in (("square", "wrong_size", (320, 240), True),
                                              ("square", "wrong_area", (512, 512), False),
                                              ("onlysize", "wrong_size", (320, 240), False)):
        s.lab.set(mode)
        before = s.n
        run = s.preview(dict(flow=flow, rev=1, request="纸船 · 离线规格"))
        require(s.n == before + 1, "Unexpected extra receipt")
        s.claim(run, flow + "-" + mode)
        action, = run["actions"]
        note = action["receipt"].get("dimensionNote")
        raw_ratio = s.lab.rows()[-1]["aspect_ratio"]
        require(action["state"] == "confirmed" and (run["width"], run["height"]) == actual and
                bool(note) == expected_note and bool(raw_ratio) == (flow == "square"), "Dimension drift")
        if note:
            require("1:1" in note and "320×240" in note, "Dimension note is not actionable")
        dimensions.append(dict(flow=flow, mode=mode, requestedRatio=raw_ratio, requestedSize="1K",
                               actual=actual, note=note, png=run["sha256"], original=action["original"]))
    s.record("actual pixel sizes, ratio mismatch noted only when an explicit ratio was requested")

    s.lab.set()
    trial = s.preview(dict(flow="square", rev=1, request="本机合成样例"))
    s.publish(trial, cap=1, parallel=1)
    before = s.n
    key, line = "one-spent-order", "本机额度压力"
    status, first = s.send(key, line)
    require(status == 202, "Positive order failed")
    result = s.wait(first)
    s.claim(result, "known", public=True)
    require(s.n == before + 1, "Expected exactly one billed simulated action")
    at = s.n
    s.stop()
    s.start()
    s.activate("V1")
    try:
        s.activate("V2")
        switched = True
    except Fault as error:
        require(error.code == "budget", "Unrelated activation failure")
        switched = False
    active = s.api("state")["active"]
    require(s.n == at and active == ("V2" if switched else "V1"), "Switch spent a credit")
    denied = None
    if switched:
        denied, _ = s.send("already-spent-order", "不应再消耗额度")
        require(denied == 429 and s.n == at, "A switch restored spent credit")
    lookup = s.cmd("Render.cmd", "--body-stdin", "--key", key, "--lookup", input=wire({"request": line}))
    require(lookup["id"] == first["id"] and lookup["ready"], "Missing prior order")
    recovered = s.cmd("Render.cmd", "--id", first["id"], "--out", str(s.temp / "known.png"))
    require(recovered["sha256"] == result["sha256"] == sha((s.temp / "known.png").read_bytes()) and
            s.n == at, "Read-only retrieval changed the ledger or PNG")
    old = next(item for item in s.api("providers")["grants"] if item["target"] == "V2")
    grant = {k: old[k] for k in ("confirmed", "reserved", "unknown", "remaining")}
    require(grant == dict(confirmed=1, reserved=0, unknown=0, remaining=0), "Unexpected release ledger")
    s.record("restart and rollback did not restore budget, lookup and original bytes unchanged")
    s.write("transition.json", {"ok": True, "dimensions": dimensions, "activatedExhausted": switched,
                                "release": active, "newOrderAfterSwitch": denied, "lookup": lookup["http"],
                                "grant": grant, "original": result["sha256"], "totalLoopback": s.n,
                                "requestsAfterExhaustion": s.n - at})


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    with rig(args) as studio:
        exercise(studio)
