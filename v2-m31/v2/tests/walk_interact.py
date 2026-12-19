"""Black-box interaction details. Real HTTP only, one request is briefly held to test typing during a save."""

from __future__ import annotations

import hashlib
import sys
import time
from playwright.sync_api import expect


def _bad_save(w, doc):
    # In this section only, use the author's normal authenticated HTTP transport
    # to submit payloads a well-behaved CLI correctly refuses to send.
    sys.path.insert(0, str(w.product))
    try:
        from atelier2.control import Fault, visit
    finally:
        sys.path.pop(0)
    home = w.root / "data" / "atelier-v2"
    for label, value in (
        ("omitted", None),
        ("null", None),
        ("empty", ""),
        ("true", True),
        ("zero", 0),
        ("list", []),
        ("object", {}),
        ("float", float(doc["rev"])),
        ("stale", 1),
    ):
        body = dict(name="不可保存", flow=doc["id"], graph=doc["graph"])
        if label != "omitted":
            body["rev"] = value
        try:
            visit(home, "/api/save", body)
        except Fault as err:
            assert err.status == (409 if label == "stale" else 422)
            assert err.code == ("conflict" if label == "stale" else "revision_required")
            assert w.graph(doc["id"]) == doc
            w.event("reject_save", name=label, status=err.status, code=err.code, unchanged=doc["rev"])
        else:
            raise AssertionError("unconditional write succeeded: " + label)


def _insert(w, connection, key, label):
    selector = f'.wire[data-to="{connection}"] .hit'
    pos = w.loc(selector).bounding_box()
    w.p.mouse.click(pos["x"] + pos["width"] / 2, pos["y"] + pos["height"] / 2)
    w.loc('#selection [data-act="insert"]').click()
    w.loc(f'#modalForm input[value="{key}"] + span').click()
    w.screen(label + "-insert")
    w.accept()
    w.loc(".node." + key).wait_for()
    w.loc("#nodeForm").wait_for()


def _watch(w, text, name):
    before = w.cli("run", "list")["total"]
    start = len(w.receipts)
    w.loc("#request").fill(text)
    with w.p.expect_response(lambda r: r.url == w.origin + "/api/preview") as response:
        w.click("try")
    job = response.value.json()
    assert response.value.status == 202 and job["pending"]
    w.p.wait_for_timeout(100)
    w.p.reload(wait_until="domcontentloaded")
    w.loc(".node.Judge").wait_for()
    recorded = w.cli("run", "show", job["id"])
    w.loc('#last button[data-job="' + job["id"] + '"]').wait_for(timeout=30000)
    expect(w.loc(".Output img[src]")).to_be_visible()
    w.loc(".Judge .score-cells").wait_for()
    assert w.cli("run", "list")["total"] == before + 1
    events = [r for r in w.receipts[start:] if r.get("path") == "/api/preview"]
    assert len(events) == 1
    r = w.detail(job["id"], name)
    assert r["state"] == "delivered" and r["request"] == text
    expect(w.loc(".References")).to_contain_text("缺少架间近景")
    w.event("resume", name=name, mode=recorded["state"], job=job["id"], delta=1, POSTs=len(events))
    w.screen(name + "-resumed")
    return r


def run_interact(w):
    text = "图书馆书架边，桃子看到晴汐 " + w.tag
    other = "海岸的灯塔 " + w.tag
    with w.browser_page():
        title = "改图回溯 · " + w.tag
        f = w.new(title, "sample")
        path = w.preview(text, "fresh")
        run = w.history["fresh"]
        initial = w.cli("run", "list")["total"]
        w.loc("#request").fill(" ")
        w.click("try")
        expect(w.loc("#toast")).to_contain_text("请填写")
        w.loc("#request").fill(other)
        expect(w.loc("#last")).to_contain_text("改动前")
        w.loc(".node.Output.stale .thumbnail").click()
        expect(w.loc("#modal h2")).to_contain_text("改动前")
        expect(w.loc("#modal figcaption")).to_contain_text(text)
        expect(w.loc("#modal button[data-act=download]")).to_have_text("下载改动前的图")
        w.screen("changed-request")
        w.click("dismiss")
        assert w.cli("run", "list")["total"] == initial
        w.loc("#request").fill(text)
        w.loc(".swatch[data-color=ink]").click()
        w.click("plan")
        expect(w.loc("#modal .param-delta")).to_contain_text("米白")
        expect(w.loc("#modal .param-delta")).to_contain_text("墨蓝")
        expect(w.loc("#modal .route-line")).to_contain_text(title)
        w.screen("color-difference")
        w.click("dismiss")
        assert w.cli("run", "list")["total"] == initial
        _bad_save(w, w.graph(f, "saved-before-insert"))
        _insert(w, "out", "Signature", "sign")
        w.loc("#p-name").fill("初稿")
        w.loc("#p-corner").select_option("left")
        w.click("clear")
        w.click("undo")  # corner
        w.click("undo")  # name
        w.click("undo")  # insertion and both wires
        expect(w.loc(".node.Signature")).to_have_count(0)
        expect(w.loc(".wire")).to_have_count(3)
        w.click("redo")
        w.click("redo")
        w.click("redo")
        w.loc(".Signature .node-head strong").click()
        expect(w.loc("#p-corner")).to_have_value("left")
        expect(w.loc("#p-name")).to_have_value("初稿")

        # A real user keeps typing while the first edit travels to the server.
        # Hold the original request, let the second edit occur, then pass it through unchanged.
        held = []
        w.p.route(w.origin + "/api/save", lambda route: held.append(route), times=1)
        w.loc("#p-name").press("Control+s")
        limit = time.monotonic() + 4
        while not held and time.monotonic() < limit:
            w.p.wait_for_timeout(20)
        assert len(held) == 1
        w.loc("#p-name").press("End")
        w.p.keyboard.insert_text("续")
        held[0].continue_()
        expect(w.loc("#draft")).to_have_text("草稿 r3")
        expect(w.loc("#save")).to_be_enabled()
        expect(w.loc("#p-name")).to_have_value("初稿续")
        interim = w.graph(f, "saved-during-typing")
        assert (
            next(n for n in interim["graph"]["nodes"] if n["type"].endswith(".Signature"))["data"]["name"]
            == "初稿"
        )
        w.screen("continued-typing")
        w.click("save")
        w.wait_saved(3)
        after = w.graph(f, "saved-after-typing")
        assert (
            next(n for n in after["graph"]["nodes"] if n["type"].endswith(".Signature"))["data"]["name"]
            == "初稿续"
        )
        w.click("clear")
        final = w.preview(text, "signature-from-edge", True)
        assert hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(final.read_bytes()).digest()
        assert w.history["signature-from-edge"]["graph"] == after["graph"]
        w.event("insert_and_type", name="Signature", revisions=[interim["rev"], after["rev"]], retained=True)

        jury = w.new("断开页面后续查 · " + w.tag, "jury")
        w.loc(".References .node-head strong").click()
        w.loc("#p-order").select_option("place-first")
        expect(w.loc("#allowedRefs .ref-list div").first).to_contain_text("图书馆")
        w.loc("#p-use").select_option("actor")
        expect(w.loc("#allowedRefs .ref-list div")).to_have_count(1)
        w.loc("#p-use").select_option("both")
        w.click("clear")
        w.click("context")
        for k, v in {
            "place": "library",
            "observer": "桃子",
            "subject": "晴汐",
            "encounter": "2",
            "outfit": "q2",
        }.items():
            w.loc(f'#modalForm input[name="{k}"]').fill(v)
        w.accept()
        r = _watch(w, text, "resumed")
        assert r["context"]["encounter"] == 2 and r["flow"] == jury
        w.loc('#last button[data-job="' + r["id"] + '"]').click()
        expect(w.loc("#detail .ref-notes")).to_contain_text("缺少图书馆架间近景")
        expect(w.loc("#detail .ref-notes")).to_contain_text("桃子只提供观察视角")
        w.screen("reference-notes")
        w.loc('.run-item[data-job="' + run["id"] + '"]').click()
        w.loc('#detail [data-act=branch-copy][data-job="' + run["id"] + '"]').click()
        w.loc("#modalForm input[name=name]").fill("回到旧稿 · " + w.tag)
        w.accept()
        expect(w.loc("#flowName")).to_have_text("回到旧稿 · " + w.tag)
        w.loc(".Frame .swatch[data-color=paper].chosen").wait_for()
        expect(w.loc(".Signature")).to_have_count(0)
        expect(w.loc("#request")).to_have_value(text)
        doc = next(d for d in w.cli("flow", "list")["flows"] if d["name"] == "回到旧稿 · " + w.tag)
        graph = w.graph(doc["id"], "copy-of-r1")["graph"]
        assert graph == run["graph"] and w.graph(f) == after
        assert w.cli("run", "list")["total"] == initial + 2
        w.event("reuse_old_graph", name=f, rev=1, current=after["rev"], copy=doc["id"], auto_runs=0)
        w.screen("copied-original")
        w.tab("versions")
        w.loc(".versions-table [data-act=branch-copy]").first.click()
        w.loc("#modalForm input[name=name]").fill("已发布副本 · " + w.tag)
        w.accept()
        expect(w.loc("#flowName")).to_have_text("已发布副本 · " + w.tag)
        expect(w.loc("#draft")).to_have_text("草稿 r1")
        assert w.cli("run", "list")["total"] == initial + 2
        w.event("interaction", name="stale input, preflight, insertion, in-flight resume, old copy", ok=True)

        w.click("flows")
        w.loc(f'.flow-row [data-act=shelf][data-id="{f}"]').click()
        w.accept()
        record = next(d for d in w.cli("flow", "list")["flows"] if d["id"] == f)
        assert record["archived"] and record["rev"] == 4
        w.click("flows")
        w.loc(".shelf summary").click()
        expect(w.loc(f'.shelf .flow-option[data-id="{f}"]')).to_be_visible()
        w.screen("archive-menu")
        w.loc(f'.shelf [data-act=shelf][data-id="{f}"]').click()
        expect(w.loc("#toast")).to_contain_text("重新显示")
        assert not next(d for d in w.cli("flow", "list")["flows"] if d["id"] == f)["archived"]
        assert w.cli("flow", "archive", f, "--expect", "1", ok=False)["code"] == "conflict"
        assert w.cli("flow", "archive", "jury", "--expect", "1", ok=False)["code"] == "starter"
        assert w.cli("flow", "archive", f, "--expect", "4")["archived"]
        assert not w.cli("flow", "unarchive", f, "--expect", "4")["archived"]
        assert w.graph(f) == after
        w.event("visibility", name="archive", rev=4, unchanged=True)

        # Same-size, in-place damage in this isolated product copy only.
        # Cached thumbnails must not turn into downloadable originals.
        w.load(f, title)
        fresh = w.history["signature-from-edge"]
        w.loc(".Output img[src]").wait_for()
        original = (
            w.root / "data" / "atelier-v2" / "objects" / fresh["sha256"][:2] / (fresh["sha256"] + ".png")
        )
        assert original.is_relative_to(w.t)
        raw = original.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == fresh["sha256"]
        before = w.cli("run", "list")["total"]
        try:
            original.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            w.loc(".Output .thumbnail").click()
            expect(w.loc("#last")).to_contain_text("失败")
            expect(w.loc(".Output .thumbnail")).to_have_count(0)
            expect(w.loc(".Output [data-act=download]")).to_have_count(0)
            expect(w.loc("#modal")).to_be_hidden()
            w.screen("cache-corruption")
            r = w.detail(fresh["id"], "cache-corruption")
            assert r["code"] == "file_mismatch" and not r["ready"]
        finally:
            original.write_bytes(raw)
        w.p.reload(wait_until="domcontentloaded")
        w.loc(".Output img[src]").wait_for()
        r = w.detail(fresh["id"], "original-recovered")
        assert r["ready"] and r["sha256"] == fresh["sha256"]
        assert w.cli("run", "list")["total"] == before
        w.event("cache", name="corrupt → unavailable → restored", new_jobs=0)

        w.stop()
        w.click("try")
        expect(w.loc("#last")).to_contain_text("没有回复")
        expect(w.loc(".Output.stale")).to_contain_text("上次成功")
        expect(w.loc(".Output [data-act=download]")).to_have_count(0)
        w.screen("offline-same-request")
        w.click("flows")
        expect(w.loc("#serviceNotice")).to_contain_text("没有回复")
        w.screen("server-stopped")
        w.start()
        w.click("flows")
        expect(w.loc("#serviceNotice")).to_contain_text("凭据")
        w.screen("session-expired")
        w.event("lifecycle", name="Unauthenticated after stop/restart", old_grant=False)
    with w.browser_page():
        w.load(f, title)
        assert w.graph(f) == after
        w.loc(".Signature").wait_for()
        expect(w.loc("#serviceNotice")).to_be_hidden()
        w.event("reopened", name="credential renewal by one-use local launch")
