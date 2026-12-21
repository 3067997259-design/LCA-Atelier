"""Adversarial sequences on a fresh synthetic loopback instance, using real program entrypoints."""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from secrets import token_hex

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, options, rig  # noqa: E402
from model_fixture import graph, encode  # noqa: E402
from probe_compose import run  # noqa: E402
from probe_native_policy import insert  # noqa: E402


def arrival(s, expected, max_seconds=8):
    limit = time.monotonic() + max_seconds
    while s.n < expected and time.monotonic() < limit:
        time.sleep(0.03)
    assert s.n == expected


def expiry(s):
    s.create(paint=dict(preset="normal"))
    body = dict(flow="demo", rev=1, request="灯与纸船 " + HEX())
    trial = s.preview(body)
    assert s.n == 1
    fresh = s.api("estimate", body)
    then = time.monotonic()
    left = fresh["expires"] - time.time()
    assert 595 < left <= 601
    s.record("ticket initialized after a successful image", run=trial["id"], validSeconds=left)
    time.sleep(left + 1.5)
    elapsed = time.monotonic() - then
    rejection = s.deny("preview", dict(body, approval=fresh["approval"],
                                       acceptCost="count", acceptOutput="variable"), "approval")
    assert s.n == 1 and s.api("flows/demo")["rev"] == 1
    s.record("expired without changing the input or clock", elapsed=elapsed, reason=rejection["code"], delta=0)


def directory(s):
    common = ["connection", "directory", "light", "--expect", "1"]
    handle = token_hex(16)
    cmd = [*common, "--pages", "3", "--ticket", handle]
    run(s, *cmd)
    assert s.n == 0
    s.lab.set("dir_many", delay=3)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(run, s, *cmd, "--confirm", expect=["directory_cancelled"])
        arrival(s, 1)
        run(s, *common, "--cancel", "--ticket", token_hex(16), expect=["directory_stale"])
        assert not pending.done()
        assert run(s, *cmd, "--cancel")["cancelled"]
        assert pending.result()["code"] == "directory_cancelled"
    assert s.n == 1 and s.lab.rows()[0]["page"] == 1
    run(s, *cmd, "--confirm", expect=["directory_used"])
    run(s, *cmd, "--cancel", expect=["directory_stale"])
    assert s.http("/api/provider/directory-cancel", {})[0] == 403
    assert s.n == 1
    s.record("cancelled after the first directory page; wrong id and replay rejected", pages=1, approved=3)
    s.lab.set()


def ambiguity(s):
    g = graph.template("branch")
    for i, name in enumerate(["coast", "sky"]):
        g["nodes"][i + 2] = graph.node("Generate", name, 516, i * 250, preset="normal")
    g = insert(s, g, "e1", "pen", "LLM", preset="author", readDownstream=True)
    s.api("new", dict(id="two", name="两条生图路线共用一个改写", graph=g))
    body = dict(flow="two", rev=1, request="天光")
    start = s.n
    error = s.deny("estimate", body, "downstream")
    assert error.get("node") == "pen" and s.n == start
    s.record("refused ambiguous downstream before contacting either model", result=error)


def revoke(s):
    secret_hint = "未选择的资料" + HEX()
    run(s, "skill", "add", "guide", "--content", secret_hint)
    choice = run(s, "model", "set", "ink", "--expect", 1, "--skills", "guide")
    assert choice["skills"] == ["guide"]
    s.create("plan", "layout", paint=dict(preset="normal"), rewrite=dict(preset="author"))
    data = dict(flow="plan", rev=1, request="纸帆与蓝色小灯" + HEX())
    assert secret_hint not in encode(s.api("estimate", data))
    before = s.n
    s.lab.set("ratio_landscape")
    good = s.preview(data)
    assert s.n == before + 2 and secret_hint not in encode(s.lab.rows()[-2:])
    s.record("model recommendation is not permission", run=good["id"], recommended=True, sent=False)
    s.lab.set("ratio_portrait", delay=3)
    item = s.api("preview", s.approved(data))
    arrival(s, before + 3)
    changed = run(s, "preset", "set", "normal", "--expect", 1, "--disable")
    assert not changed["enabled"]
    result = s.wait(item, expected=None)
    states = [r["state"] for r in result["actions"]]
    assert states == ["confirmed", "released"], states
    assert s.n == before + 3 and not result.get("sha256")
    s.write("interrupted.json", result)
    s.record("image preset disabled after text receipt and before drawing", actions=states,
             run=result["id"], state=result["state"], code=result["code"], text=1, images=0)
    run(s, "model", "set", "ink", "--expect", 2, "--skills", "-")
    s.stop()
    s.start()
    assert s.n == before + 3
    assert [r["state"] for r in s.api("runs/" + result["id"])["actions"]] == states
    s.record("cold receipt preserved", actions=states)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=["expiry", "boundary"], default="boundary")
    args = options(parser)
    with rig(args) as s:
        s.start().enroll(image_size="1K", aspect_ratio="3:4")
        if args.case == "expiry":
            expiry(s)
        else:
            s.model(kind="text", ref="pen", profile="author")
            directory(s)
            ambiguity(s)
            revoke(s)


if __name__ == "__main__":
    main()
