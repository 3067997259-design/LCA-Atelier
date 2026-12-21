"""Real Windows launcher, CLI, browser and author HTTP exercises on a new isolated copy only."""
from __future__ import annotations

import argparse
from pathlib import Path
import socket
import sys
import time

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_accept import Walk, sha  # noqa: E402


def audit(w):
    home = w.root / "data" / "atelier-v2"
    assert not home.exists() and w.product.is_relative_to(w.t)
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", w.port)) != 0
    sys.path.insert(0, str(w.product))
    try:
        from atelier2.control import Fault, visit
    finally:
        sys.path.pop(0)

    def http(path, params=None, error=None):
        try:
            result = visit(home, "/api/" + path, params)
        except Fault as e:
            assert error == (e.status, e.code), (path, e.status, e.code, error)
            w.event("denied", name=path, status=e.status, code=e.code, run=e.body.get("run"))
            return e.body
        assert not error, path
        return result

    w.start()
    title = "角色与场景 " + w.tag
    doc = w.cli("flow", "new", title, "--template", "jury", "--id", "palette")
    text = "以桃子的视角，看晴汐在图书馆书架间取书 " + w.tag
    base = dict(place="library", subject="晴汐", observer="桃子", encounter=2, outfit="q2")

    def attempt(name, ctx, *, expected=None, request=text):
        item = http("preview", dict(flow=doc["id"], rev=doc["rev"], request=request, context=ctx))
        for _ in range(200):
            item = http("runs/" + item["id"])
            if not item["pending"]:
                break
            time.sleep(.12)
        assert not item["pending"] and item["request"] == request
        w.write(name + ".run", item)
        ref = next(t for t in item["trace"] if t["id"] == "refs")
        if expected:
            assert item["state"] == "failed" and not item["ready"] and item["code"] == expected
            assert item["errorNode"] == "refs" and ref["status"] == "failed"
            assert ref["counts"] == dict(draws=0, judges=0, aggregations=0)
            assert not any(t["id"] == "paint" for t in item["trace"])
            w.event("blocked-before-paint", name=name, id=item["id"], code=item["code"], node="refs")
        else:
            assert item["ready"] and item["state"] == "delivered"
            assert item["counts"] == dict(draws=3, judges=3, aggregations=1)
            paint = next(t for t in item["trace"] if t["id"] == "paint")
            assert paint["detail"]["references"] == ref["detail"]["references"]
            actual = [a["id"] for a in ref["detail"]["references"]]
            assert not set(actual) - {"library-wide", "qingxi-q2"}
            w.event("painted", name=name, id=item["id"], refs=actual, sha256=item["sha256"])
        return item, ref["detail"]

    first, selected = attempt("accepted", base)
    assert [a["id"] for a in selected["references"]] == ["qingxi-q2", "library-wide"]
    assert "桃子只提供观察视角" in "".join(selected["notes"]) and "缺少图书馆架间近景" in "".join(selected["notes"])
    attempt("wrong-version", {**base, "outfit": "q1"}, expected="asset_version")
    attempt("observer", {**base, "observer": "晴汐"}, expected="asset_role")
    attempt("bookshop", {"subject": "晴汐"}, request="书店书架旁的晴汐", expected="asset_role")
    _, unused = attempt("other-place", {"place": "coast", "subject": "桃子"}, request="海边看日出 " + w.tag)
    assert unused["references"] == []
    doc = w.cli("node", "set", doc["id"], "refs", "use=both", "order=place-first", "exact=true",
                "--expect", doc["rev"])
    assert doc["rev"] == 2
    attempt("different-place", {**base, "place": "bookstore"}, expected="asset_role")
    attempt("wrong-person", {**base, "subject": "桃子"}, expected="asset_role")
    rejected, _ = attempt("no-aisle", base, expected="material_missing")
    args = {"flow": doc["id"], "rev": doc["rev"]}
    before = http("state")
    assert (before["active"], before["epoch"]) == ("V1", 1)
    default = http("plan", args)
    assert default["references"] == [{"node": "refs", "use": "both", "order": "place-first", "exact": True}]
    bad = http("publish", {**args, "epoch": 1, "approval": default["approval"]}, (409, "probe"))
    failed = w.detail(bad["run"], "default-probe")
    assert failed["code"] == "material_missing" and failed["errorNode"] == "refs" and failed["mode"] == "check"
    assert http("state")["active"] == "V1"
    for other in (first["id"], rejected["id"], before["releases"][0]["probe"]):
        http("plan", dict(args, probeRun=other), (409, "probe"))
    sentence = "图书馆全景，晴汐坐在窗前 " + w.tag
    with w.browser_page():
        w.load(doc["id"], title)
        w.click("context")
        for k, v in base.items():
            w.loc(f'#modalForm input[name="{k}"]').fill(str(v))
        w.accept()
        path = w.preview(sentence, "custom", True)
        original = w.history["custom"]
        run = original["id"]
        assert original["context"] == base and original["mode"] == "preview"
        expect(w.loc(".Output.stale")).to_have_count(0)
        chosen = http("plan", dict(args, probeRun=run))
        assert chosen["probe"] == {"request": sentence, "context": base}
        assert chosen["approval"] != default["approval"]
        for body in [dict(args, approval=default["approval"], probeRun=run), dict(args, approval=chosen["approval"])]:
            http("publish", dict(body, epoch=1), (409, "approval"))
        assert http("state")["epoch"] == 1
        w.click("publish")
        expect(w.loc("#modal .probe-input")).to_contain_text("内置书架请求")
        w.click("probe")
        expect(w.loc("#modal .probe-input")).to_contain_text(sentence)
        w.click("probe")
        expect(w.loc("#modal .probe-input")).to_contain_text("内置书架请求")
        w.click("probe")
        expect(w.loc("#modal .probe-input")).to_contain_text(sentence)
        w.loc("#modal .probe-input summary").click()
        expect(w.loc("#modal .probe-input")).to_contain_text("q2")
        w.screen("selected-probe")
        w.accept()
        expect(w.loc("#active")).to_contain_text("V2")
        after = http("state")
        check = w.detail(after["releases"][0]["probe"], "gui-probe")
        assert check["mode"] == "check" and check["id"] != run and check["job"] != original["job"]
        assert check["request"] == sentence and check["context"] == base and check["sha256"] == sha(path)
        assert [a["id"] for a in check["trace"][1]["detail"]["references"]] == ["library-wide", "qingxi-q2"]
        w.event("probe", name="GUI", preview=run, check=check["id"], active=after["active"], epoch=after["epoch"])
        w.activate("V1")
    _cli_and_bytes(w, run, first, sentence, original, http)


def _cli_and_bytes(w, run, first, sentence, original, http):
    meta = ("--expect", "2", "--probe-run", run)
    plan = w.cli("flow", "plan", "palette", *meta)
    assert plan["probe"]["request"] == sentence and plan["active"] == "V1"
    assert plan["epoch"] == 3
    fixed = ("--epoch", plan["epoch"], "--approval", plan["approval"])
    # Hold the signed plan fixed, replace a single byte outside the formal install.
    for name in ("qingxi-q2.png", "assets.json"):
        file = w.product / "examples" / name
        assert file.resolve().is_relative_to(w.t)
        data = file.read_bytes()
        try:
            file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            state = http("state")
            assert state["assetIssue"] and all(a["id"] != "qingxi-q2" for a in state["assets"])
            assert w.cmd("Diagnose", ok=False)["code"] == "file_mismatch"
            error = w.cli("release", "publish", "palette", *meta, *fixed, ok=False)
            assert (error["status"], error["code"]) == (409, "file_mismatch")
            assert http("state")["epoch"] == 3
            historical = http("runs/" + first["id"])
            assert historical["ready"] and historical["sha256"] == first["sha256"]
            w.external(sentence, name.split(".")[0] + "-v1-intact", "V1")
            w.event("same-size", name=name, bytes=len(data), blocked=True, unaffected_current=True, historical=True)
        finally:
            file.write_bytes(data)
    release = w.cli("release", "publish", "palette", *meta, *fixed)
    assert release["active"] == "V3" and release["epoch"] == 4
    probe = w.detail(release["probe"], "cli-probe")
    assert probe["sha256"] == original["sha256"] and probe["job"] != original["job"]
    assert probe["context"] == original["context"] and probe["request"] == sentence
    w.external(sentence, "served", "V3")
    assert w.history["served"]["sha256"] == original["sha256"]
    w.event("probe", name="CLI", preview=run, check=probe["id"], active="V3", epoch=4)
    w.cli("release", "rollback", "V1", "--epoch", 4)
    path = w.product / "examples" / "library-wide.png"
    assert path.resolve().is_relative_to(w.t)
    original_data = path.read_bytes()
    try:
        path.write_bytes(original_data[::-1])
        refused = w.cli("release", "rollback", "V3", "--epoch", 5, ok=False)
        assert refused["status"] == 409 and refused["code"] == "file_mismatch"
        assert http("state")["epoch"] == 5
        w.event("rollback-denied", name=path.name, stays="V1")
    finally:
        path.write_bytes(original_data)
    assert w.cli("release", "rollback", "V3", "--epoch", 5)["active"] == "V3"
    w.stop()
    w.start()
    assert w.cmd("Diagnose")["active"] == "V3"
    w.external(sentence, "restored-v3", "V3", w.history["served"]["id"])
    assert sha(w.out / "restored-v3.png") == sha(w.out / "served.png")
    w.event("reopened", name="V3", original=original["sha256"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--temp", required=True)
    p.add_argument("--port", type=int, default=18764)
    args = p.parse_args()
    args.width, args.height, args.cases = 1366, 768, "assets"
    w = Walk(args)
    success = False
    try:
        audit(w)
        success = True
    finally:
        w.finish(success)


if __name__ == "__main__":
    main()
