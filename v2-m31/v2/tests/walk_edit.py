"""M1-1. Browser + real atelier.cmd round trips against one fresh workbench.

Driven by browser_accept.py. Read only rendered DOM, normal UI actions and CLI output.
Never evaluate JS, write a database, change a product source or inspect session secrets.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import re

from playwright.sync_api import expect


def _sha(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _node(graph, key):
    return next(n for n in graph["nodes"] if n["id"] == key)


def _position(w, key):
    # Take the element's CSS box in graph coordinates. Ignore pan and zoom.
    style = w.loc('.node[data-node="' + key + '"]').get_attribute("style")
    box = {k: int(v) for k, v in re.findall(r"(left|top|height):\s*(-?\d+)px", style)}
    assert box["height"] % 2 == 0
    return {"x": box["left"], "y": box["top"] + box["height"] // 2}


def _inspect(w, key):
    w.loc(f'.node[data-node="{key}"] .node-head strong').click()
    w.loc(f'#nodeForm[data-key="{key}"]').wait_for()


def _apply(w):
    w.loc("#nodeForm button[type=submit]").click()
    expect(w.loc("#inspector")).to_be_hidden()


def _drag(w, i):
    old = _position(w, "refs")
    rect = w.loc('[data-node="refs"] .node-head strong').bounding_box()
    x, y = (rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    direction = 1 if i % 2 else -1
    m = w.p.mouse
    m.move(x, y)
    m.down()
    m.move(x + 7 * direction, y + 36 * direction, steps=11)
    m.up()
    moved = _position(w, "refs")
    assert (moved["x"] - old["x"]) * direction > 0 and (moved["y"] - old["y"]) * direction > 0
    return moved


def _match(w, document):
    g = document["graph"]
    expect(w.loc("#draft")).to_have_text("草稿 r" + str(document["rev"]))
    expect(w.loc("#flowName")).to_have_text(document["name"])
    expect(w.loc("#nodes .node")).to_have_count(len(g["nodes"]))
    expect(w.loc("#lines .wire")).to_have_count(len(g["edges"]))
    for n in g["nodes"]:
        assert _position(w, n["id"]) == n["ui_properties"]["position"], n
    for e in g["edges"]:
        wire = w.loc(f'.wire[data-edge="{e["id"]}"][data-from="{e["source"]}"][data-to="{e["target"]}"]')
        title = f'{e["source"]}.{e["sourceHandle"]} → {e["target"]}.{e["targetHandle"]}'
        assert wire.locator("title").text_content().startswith(title + " ")
        for left, right, side in [("source", "sourceHandle", "outputs"), ("target", "targetHandle", "inputs")]:
            selector = f'.port.connected.{side}[data-which="{e[left]}"][data-handle="{e[right]}"]'
            assert w.loc(selector).count() == 1
    _inspect(w, "shot")
    expect(w.loc("#p-pattern")).to_have_value(_node(g, "shot")["data"]["pattern"])
    w.click("clear")
    _inspect(w, "refs")
    expected = _node(g, "refs")["data"]
    expect(w.loc("#p-order")).to_have_value(expected["order"])
    expect(w.loc("#p-use")).to_have_value(expected["use"])
    assert w.loc("#p-exact").is_checked() == expected["exact"]
    w.click("clear")


def _check_output(w, document, i):
    # Identical request, each new shot prefix and reference order must reach real downstream inputs.
    label = f"edit-r{i:02d}"
    prompt = f"桃子从图书馆书架间望见晴汐 {w.tag}"
    w.preview(prompt, label, screen=i in (1, 10))
    receipt = w.history[label]
    assert (receipt["flow"], receipt["rev"], receipt["graph"]) == (
        document["id"], document["rev"], document["graph"])
    steps = {s["id"]: s for s in receipt["trace"]}
    assert receipt["counts"] == {"draws": 3, "judges": 3, "aggregations": 1}
    ref, shot, paint = steps["refs"], steps["shot"], steps["paint"]
    assert ref["inputs"] == steps["start"]["outputs"]
    assert shot["inputs"] == ref["outputs"] and paint["inputs"] == shot["outputs"]
    order = ["library-wide", "qingxi-q2"] if i % 2 else ["qingxi-q2", "library-wide"]
    refs = [receipt["assets"][k] for k in order]
    assert ref["detail"]["references"] == ref["outputs"]["text"]["refs"] == paint["inputs"]["text"]["refs"] == refs
    assert all(len(x["sha256"]) == 64 for x in refs)
    assert all(s in "".join(ref["detail"]["notes"]) for s in ["桃子只提供观察视角", "缺少图书馆架间近景"])
    text = _node(document["graph"], "shot")["data"]["pattern"].replace("{text}", prompt)
    assert paint["inputs"]["text"]["text"] == text
    candidates = paint["outputs"]["batch"]
    assert len(candidates["items"]) == 3 and steps["judge"]["inputs"]["batch"] == candidates
    assert steps["select"]["inputs"] == steps["judge"]["outputs"]
    assert steps["out"]["inputs"]["image"]["sha256"] == receipt["sha256"]
    return {"id": receipt["id"], "rev": receipt["rev"], "refs": order, "prompt_after_template": text,
            "sha256": receipt["sha256"], "counts": receipt["counts"]}


def _round(w, doc, i):
    flow = doc["id"]
    g = deepcopy(doc["graph"])
    moved = _drag(w, i)
    refs = _node(g, "refs")
    refs["ui_properties"]["position"] = moved
    order = "place-first" if i % 2 else "actor-first"
    refs["data"].update(use="both", order=order)
    _inspect(w, "refs")
    w.loc("#p-use").select_option("both")
    w.loc("#p-order").select_option(order)
    if i in (1, 10):
        w.screen(f"edit-r{i:02d}-gui")
    _apply(w)
    w.click("save")
    w.wait_saved(doc["rev"])
    gui = w.graph(flow, f"edit-r{i:02d}-gui")
    assert gui["rev"] == doc["rev"] + 1 and gui["graph"] == g
    # CLI also changes layout so the next GUI write is tested in both directions.
    pattern = f"第{i:02d}镜 · " + "{text}"
    shot = w.cli("node", "set", flow, "shot", "pattern=" + pattern, "--expect", gui["rev"])
    _node(g, "shot")["data"]["pattern"] = pattern
    assert shot["rev"] == gui["rev"] + 1 and shot["graph"] == g
    assert shot["change"]["changed"] == ["shot"]
    new_pos = {"x": 1032 + i, "y": (-1 if i % 2 else 1) * (32 + i)}
    moved_doc = w.cli("node", "move", flow, "judge", new_pos["x"], new_pos["y"], "--expect", shot["rev"])
    _node(g, "judge")["ui_properties"]["position"] = new_pos
    assert moved_doc["rev"] == shot["rev"] + 1 and moved_doc["graph"] == g
    assert moved_doc["change"]["moved"] == ["judge"]
    cli = w.graph(flow, f"edit-r{i:02d}-cli")
    assert cli["graph"] == g and cli["rev"] == moved_doc["rev"]
    delta = w.cli("flow", "diff", flow, "--rev", gui["rev"])
    assert delta["change"] == dict(changed=["shot"], moved=["judge"], added=[], removed=[],
                                   wiresAdded=[], wiresRemoved=[], rewired=[])
    w.loc("#edits [data-act=reload]").click()
    _match(w, cli)
    if i in (1, 10):
        _inspect(w, "shot")
        w.screen(f"edit-r{i:02d}-readback")
        w.click("clear")
    # Explicit second GUI write after CLI. Do not merely compare the CLI with itself.
    _inspect(w, "judge")
    profile = "color" if i % 2 else "light"
    w.loc("#p-profile").select_option(profile)
    _apply(w)
    w.p.keyboard.press("Control+s")
    w.wait_saved(cli["rev"])
    _node(g, "judge")["data"]["profile"] = profile
    readback = w.graph(flow, f"edit-r{i:02d}-readback")
    assert readback["graph"] == g and readback["rev"] == cli["rev"] + 1
    result = _check_output(w, readback, i)
    check = dict(name=f"{i}/10", step=i, flow=flow, revisions=[doc["rev"], gui["rev"], shot["rev"],
                 cli["rev"], readback["rev"]], gui_position=moved, cli_position=new_pos, order=order,
                 profile=profile, edge_hash=_sha(g["edges"]), graph_hash=_sha(g), delivery=result)
    w.event("edit_round", **check)
    return readback, check


def _reject_old(w, doc):
    attempts = {}
    for label, args, codes, status in [
        ("late", ["--expect", doc["rev"] - 1], {"conflict"}, 409),
        ("omitted", [], {"revision_required"}, 422),
        ("empty", ["--expect", ""], {"number", "revision_required"}, 422),
        ("empty-equals", ["--expect="], {"number", "revision_required"}, 422),
        ("duplicate", ["--expect", doc["rev"] - 1, "--expect", doc["rev"]], {"duplicate_option"}, 422),
    ]:
        error = w.cli("node", "set", doc["id"], "shot", "pattern=作废{text}", *args, ok=False)
        assert error["code"] in codes and error["status"] == status, error
        assert w.receipts[-1]["status"] == 2
        assert w.graph(doc["id"]) == doc
        attempts[label] = error
    w.write("edit-rejected", attempts)
    w.event("edit_conflicts", name="stale / omitted / empty / duplicate", before=doc["rev"],
            after=doc["rev"], errors={k: v["code"] for k, v in attempts.items()})


@contextmanager
def _another_window(w):
    main = w.p
    entry = w.start()
    new_page = main.context.new_page()
    new_page.set_default_timeout(12000)
    new_page.on("pageerror", lambda e: w.errors.append(str(e)[:100]))
    new_page.on("response", w.response)
    # The Walk guard only allows its first one-use grant. Allow exactly a
    # second one-use local entry on this page; keep all network guards intact.
    new_page.route("**/*", lambda route: route.continue_() if
                   route.request.url == entry.as_uri() else route.fallback())
    w.p = new_page
    try:
        try:
            new_page.goto(entry.as_uri(), wait_until="commit")
        except Exception:
            if entry.exists():
                raise
        expect(w.loc("#splash")).to_be_hidden()
        w.loc("#canvas .node").first.wait_for()
        assert not entry.exists()
        yield
    finally:
        w.p = main
        new_page.close()


def _split_conflict(w, doc):
    flow = doc["id"]
    unsaved = deepcopy(doc["graph"])
    local = "本地待保留 · {text}"
    _node(unsaved, "shot")["data"]["pattern"] = local
    _inspect(w, "shot")
    w.loc("#p-pattern").fill(local)
    _apply(w)
    expect(w.loc("#save")).to_be_enabled()
    with _another_window(w):
        _match(w, doc)
        _inspect(w, "shot")
        remote = "第二窗口 · {text}"
        w.loc("#p-pattern").fill(remote)
        _apply(w)
        w.click("save")
        w.wait_saved(doc["rev"])
        winner = w.graph(flow, "edit-remote")
        expected = deepcopy(doc["graph"])
        _node(expected, "shot")["data"]["pattern"] = remote
        assert winner["rev"] == doc["rev"] + 1 and winner["graph"] == expected
        w.screen("edit-second-window")
    w.p.bring_to_front()
    before = len(w.receipts)
    w.click("save")
    expect(w.loc("#changes .warn")).to_contain_text(f'r{winner["rev"]}')
    expect(w.loc("#save")).to_be_enabled()
    expect(w.loc("#toast.bad")).to_be_visible()
    w.screen("edit-conflict")
    deny = [e["status"] for e in w.receipts[before:] if e.get("path") == "/api/save"]
    assert deny in ([], [409])
    assert w.graph(flow) == winner
    w.loc("#edits [data-act=reload]").click()
    expect(w.loc("#modal")).to_be_visible()
    w.loc("#modal footer [data-act=dismiss]").click()
    expect(w.loc("#modal")).to_be_hidden()
    _inspect(w, "shot")
    expect(w.loc("#p-pattern")).to_have_value(local)
    w.click("clear")
    dup = w.new("冲突副本 · " + w.tag)
    copy = w.graph(dup, "edit-unsaved-copy")
    assert dup != flow and copy["rev"] == 1 and copy["graph"] == unsaved
    _match(w, copy)
    assert w.graph(flow) == winner
    w.load(flow, winner["name"])
    _match(w, winner)
    w.event("edit_split", name="two windows", active=flow, remote_revision=winner["rev"], copy=dup,
            conflict=409 if deny else "warned_before_http", original_sha256=_sha(winner["graph"]),
            copy_sha256=_sha(copy["graph"]))
    return winner, copy


def _cli_race(w, before):
    """Race a real, separate CLI writer against a dirty GUI with no artificial latency."""
    flow = before["id"]
    jobs = w.cli("run", "list")
    _inspect(w, "shot")
    w.loc("#p-pattern").fill("保留在画布 · {text}")
    _apply(w)
    expect(w.loc("#save")).to_be_enabled()
    written = w.cli("node", "set", flow, "shot", "pattern=终端先保存 · {text}", "--expect", before["rev"])
    assert written["rev"] == before["rev"] + 1
    first = len(w.receipts)
    w.click("save")
    expect(w.loc("#changes .warn")).to_contain_text(f'r{written["rev"]}')
    expect(w.loc("#toast.bad")).to_be_visible()
    rejected = [r["status"] for r in w.receipts[first:] if r.get("path") == "/api/save"]
    # Both are legitimate: a visible conflict based on a newer poll, or rejection by the server.
    assert rejected in ([], [409])
    w.screen("edit-cli-conflict")
    w.click("try")
    w.loc("#last [data-act=last-error]").wait_for()
    assert not any(r.get("path") == "/api/preview" for r in w.receipts[first:])
    expect(w.loc("#save")).to_be_enabled()
    _inspect(w, "shot")
    expect(w.loc("#p-pattern")).to_have_value("保留在画布 · {text}")
    w.click("clear")
    active = w.graph(flow, "edit-cli-winner")
    assert active["graph"] == written["graph"] and active["rev"] == written["rev"]
    assert w.cli("run", "list") == jobs
    w.loc("#edits [data-act=reload]").click()
    w.accept()
    _match(w, active)
    w.event("edit_cli_race", name="CLI vs dirty GUI", flow=flow,
            conflict=409 if rejected else "warned_before_http", before=before["rev"], after=active["rev"],
            trial_sent=False, winner_sha256=_sha(active["graph"]))


def run_edit(w):
    """Ten full GUI→CLI→GUI→CLI cycles, conflict checks and an independent cold reopen."""
    rounds = []
    with w.browser_page():
        releases = w.cli("release", "list")
        flow = w.new("交替编辑 · " + w.tag, "jury")
        doc = w.graph(flow, "edit-start")
        assert doc["rev"] == 1
        _match(w, doc)
        for i in range(1, 11):
            doc, check = _round(w, doc, i)
            rounds.append(check)
            w.write("edit-rounds", rounds)
        assert doc["rev"] == 41 and len({r["edge_hash"] for r in rounds}) == 1
        assert len({r["delivery"]["sha256"] for r in rounds}) == 10
        _reject_old(w, doc)
        winner, copy = _split_conflict(w, doc)
        assert w.cli("release", "list") == releases
    w.stop()
    with w.browser_page():
        for record in (winner, copy):
            w.load(record["id"], record["name"])
            _match(w, record)
            assert w.graph(record["id"]) == record
        assert releases == w.cli("release", "list")
        w.screen("edit-reopened")
        # Only use a throwaway copy for the stale-save challenge. Keep both recovered drafts intact.
        race = w.new("终端冲突试验 · " + w.tag)
        _cli_race(w, w.graph(race, "edit-cli-start"))
        assert w.graph(winner["id"]) == winner and w.graph(copy["id"]) == copy
        assert releases == w.cli("release", "list")
    w.event("M1-1", name="10 GUI→CLI→GUI→CLI", flow=flow, final=winner["rev"], copy=copy["id"],
            revision_conflicts=True, unmodified_release=releases["active"])
