"""Author-side gesture & layout checks in an isolated copy with an entirely new data directory.

Windows host Python 3.13 + Pillow + Playwright + installed Chrome. The companion Walk builds
a fresh copy, captures controls through a local one-time page and closes its service on exit.
Only clicks, mouse movement, wheel events and keys edit the workflow. CLI reads provide independent
oracles. No Playwright evaluation, scripted graph creation, no direct database access.
"""

from __future__ import annotations

import argparse
import re
import hashlib
import shutil
import sys
from pathlib import Path

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_accept import Walk, json_sha  # noqa: E402


def center(w, selector):
    r = w.loc(selector).bounding_box()
    assert r, selector
    return (r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)


def drag(w, begin, end):
    mouse = w.p.mouse
    mouse.move(*begin)
    mouse.down()
    mouse.move(*end, steps=19)
    mouse.up()


def shift(w, selector, dx, dy):
    x, y = center(w, selector)
    drag(w, (x, y), (x + dx, y + dy))


def boxes(w, phase, controls):
    positions = {}
    outside = []
    overlaps = []
    width, height = w.p.viewport_size.values()
    for selector in controls:
        loc = w.loc(selector)
        if not loc.is_visible():
            continue
        rect = loc.bounding_box()
        r = [rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"]]
        if min(r[:2]) < -0.1 or r[2] > width + 0.1 or r[3] > height + 0.1:
            outside.append(selector)
        for prior, other in positions.items():
            if (
                min(r[2], other[2]) - max(r[0], other[0]) > 1
                and min(r[3], other[3]) - max(r[1], other[1]) > 1
            ):
                overlaps.append([prior, selector])
        positions[selector] = [round(x, 1) for x in r]
    w.event(
        "bounds",
        name=phase,
        viewport=[width, height],
        positions=positions,
        outside=outside,
        overlaps=overlaps,
    )
    w.screen(phase)
    return outside, overlaps


def positions(w, names):
    return {k: center(w, ".node." + k) for k in names}


def build(w):
    title = "晴汐 · 这一页〈书签簿〉 & 夜航 '图' " + w.tag
    flow = w.new(title, "blank")
    assert w.graph(flow)["graph"] == {"nodes": [], "edges": []}
    w.p.mouse.click(225, 304, button="right")
    expect(w.loc("#popover #find")).to_be_visible()
    w.loc("#find").fill("请求")
    w.screen("01-add-at-pointer")
    w.loc("#find").press("Enter")
    w.loc(".node.Request").wait_for()
    expect(w.loc(".node")).to_have_count(1)
    expect(w.loc("#popover")).to_be_hidden()
    drag(w, center(w, ".Request .port.outputs"), (506, 304))
    expect(w.loc("#popover .menu-title")).to_contain_text("连接文本")
    expect(w.loc("#options [data-kind=Output]")).to_have_count(0)
    expect(w.loc("#options [data-kind=Card]")).to_have_count(1)
    w.screen("02-typed-menu")
    w.loc("#options [data-kind=Card]").click()
    expect(w.loc(".wire")).to_have_count(1)
    w.p.mouse.dblclick(790, 304)
    w.loc("#options [data-kind=Frame]").click()
    w.loc(".node.Frame").wait_for()
    w.p.mouse.click(1065, 304, button="right")
    w.loc("#options [data-kind=Output]").click()
    w.loc(".node.Output").wait_for()
    w.click("fit")
    w.screen("03-before-connect")
    w.loc(".Card .port.outputs").click()
    expect(w.loc(".Frame .port.inputs")).to_have_class(re.compile(r"\beligible\b"))
    w.loc(".Frame .port.inputs").click()
    expect(w.loc(".wire")).to_have_count(2)
    drag(w, center(w, ".Output .port.inputs"), center(w, ".Frame .port.outputs"))
    expect(w.loc(".wire")).to_have_count(3)
    w.click("layout")
    w.click("save")
    w.wait_saved(1)
    doc = w.graph(flow, "wired")
    modes = [n["type"].split(".")[-1] for n in doc["graph"]["nodes"]]
    assert modes == ["Request", "Card", "Frame", "Output"]
    nodes = doc["graph"]["nodes"]
    expected = [
        (a["id"], port, b["id"], port) for a, b, port in zip(nodes, nodes[1:], ["text", "image", "image"])
    ]
    seen = [(x["source"], x["sourceHandle"], x["target"], x["targetHandle"]) for x in doc["graph"]["edges"]]
    assert expected == seen
    w.event("wired", name=title, flow=flow, rev=doc["rev"], edges=seen, hash=json_sha(doc["graph"]))
    return flow, doc


def move(w, flow, doc):
    kinds = ["Request", "Card", "Frame", "Output"]
    initial = positions(w, kinds)
    w.screen("04-fit")
    original_zoom = w.act("actual").inner_text()
    w.click("zoomOut")
    assert float(w.act("actual").inner_text()[:-1]) < float(original_zoom[:-1])
    w.click("zoomIn")
    expect(w.act("actual")).to_have_text(original_zoom)
    w.click("actual")
    expect(w.act("actual")).to_have_text("100%")
    w.p.mouse.move(560, 315)
    w.p.mouse.wheel(0, -115)
    w.p.wait_for_timeout(150)
    assert float(w.act("actual").inner_text()[:-1]) > 100
    w.click("pan")
    old = positions(w, kinds)
    drag(w, (752, 161), (821, 222))
    new = positions(w, kinds)
    for name in kinds:
        assert abs(new[name][0] - old[name][0] - 69) < 1 and abs(new[name][1] - old[name][1] - 61) < 1
    expect(w.act("save")).to_be_disabled()
    w.screen("05-pan")
    w.loc("#map").click(position={"x": 24, "y": 23})
    assert abs(center(w, ".Card")[0] - new["Card"][0]) > 10
    w.click("pointer")
    w.p.keyboard.press("f")
    assert positions(w, kinds) == initial
    w.event("viewport", name="wheel + pan + map + keyboard fit", scale=original_zoom, dirty=False)
    w.click("lasso")
    a, b = w.loc(".Card").bounding_box(), w.loc(".Frame").bounding_box()
    drag(w, (a["x"] - 13, a["y"] - 12), (b["x"] + b["width"] + 13, b["y"] + b["height"] + 12))
    expect(w.loc(".node.chosen")).to_have_count(2)
    w.screen("06-multi")
    shift(w, ".Card .node-head strong", 14, 42)
    after = positions(w, kinds)
    for name in kinds:
        if name in ("Frame", "Card"):
            assert (
                abs(after[name][0] - initial[name][0] - 14) < 1
                and abs(after[name][1] - initial[name][1] - 42) < 1
            )
        else:
            assert initial[name] == after[name]
    w.click("save")
    w.wait_saved(2)
    moved = w.graph(flow, "multi-moved")
    assert doc["graph"]["edges"] == moved["graph"]["edges"]
    for i in [0, 3]:
        assert doc["graph"]["nodes"][i] == moved["graph"]["nodes"][i]
    w.click("undo")
    assert positions(w, kinds) == initial
    w.click("redo")
    expect(w.loc("#save")).to_be_disabled()
    w.click("layout")
    assert positions(w, kinds) == initial
    w.click("save")
    w.wait_saved(3)
    restored = w.graph(flow, "restored")
    assert restored["graph"] == doc["graph"]
    w.event("moved", name="lasso + drag two nodes", rev=restored["rev"], original=initial, moved=after)


def edit(w, flow, doc):
    wire = doc["graph"]["edges"][0]["id"]
    w.p.mouse.click(*center(w, f'.wire[data-edge="{wire}"] .hit'))
    w.loc('#selection [data-act="insert"]').click()
    expect(w.loc("#modalForm input[value=Frame]")).to_have_count(0)
    w.loc("#modalForm label:has(input[value=Template]) span").click()
    w.accept()
    w.loc("#p-pattern").wait_for()
    expect(w.loc(".wire")).to_have_count(4)
    initial = w.cli("run", "list")["total"]
    before = len(w.receipts)
    w.loc("#p-pattern").fill("这个模板缺变量")
    w.click("try")
    expect(w.loc("#toast")).to_contain_text("{text}")
    w.screen("07-template-invalid")
    for kind in ("Card", "Output"):
        expect(w.loc(".node." + kind)).not_to_contain_text("运行失败")
    assert w.cli("run", "list")["total"] == initial
    assert not [e for e in w.receipts[before:] if e.get("path") == "/api/preview"]
    assert w.graph(flow)["graph"] == doc["graph"]
    w.loc("#p-pattern").fill("夜航 / {text}")
    w.loc("#nodeForm button[type=submit]").click()
    expect(w.loc("#inspector")).to_be_hidden()
    w.click("save")
    w.wait_saved(4)
    inserted = w.graph(flow, "inserted")
    assert len(inserted["graph"]["nodes"]) == 5 and len(inserted["graph"]["edges"]) == 4
    for _ in range(4):
        if not w.loc(".node.Template").count():
            break
        w.p.keyboard.press("Control+z")
    expect(w.loc(".node.Template")).to_have_count(0)
    expect(w.loc(".wire")).to_have_count(3)
    for _ in range(4):
        if w.loc("#save").is_disabled():
            break
        w.p.keyboard.press("Control+y")
    expect(w.loc("#save")).to_be_disabled()
    w.p.reload(wait_until="domcontentloaded")
    w.loc(".node.Template").wait_for()
    assert w.graph(flow) == inserted
    w.event(
        "validation", name="failed template did not submit", rev=inserted["rev"], preview=0, repaired=True
    )
    text = "灯塔 & 海岸　<海鸥>「听」 '弦' " + w.tag + "\n次行：风停了？"
    w.preview(text, "night", True)
    result = w.history["night"]
    assert result["graph"] == inserted["graph"]
    step = next(t for t in result["trace"] if t["type"].endswith(".Template"))
    assert step["outputs"]["text"]["text"] == "夜航 / " + text
    w.event("text", name=text, rendered=step["outputs"]["text"]["text"], job=result["job"])


def responsive(w):
    controls = [
        "#flowsBtn",
        "#draft",
        "#tabs",
        "#active",
        "#save",
        "#publish",
        "#rail",
        "#zoomTools",
        "#promptBox",
        "#inspector",
        "#statusTop",
        "#map",
        "#offline",
    ]
    for width, height in [(1280, 720), (1024, 650), (960, 604), (1536, 864)]:
        w.p.set_viewport_size({"width": width, "height": height})
        w.click("fit")
        title = f"width-{width}"
        boxes(w, title + "-closed", controls)
        w.loc(".Frame .node-head strong").click(button="right")
        w.loc("#nodeForm").wait_for()
        boxes(w, title + "-inspect", controls)
        w.loc("#inspector [data-act=clear]").click()
        expect(w.loc("#inspector")).to_be_hidden()
        w.click("help" if w.act("help").count() else "guide")
        w.loc("#modal").wait_for()
        boxes(w, title + "-help", ["#modal"])
        w.p.keyboard.press("Escape")
        expect(w.loc("#modal")).to_be_hidden()


def invalid_width(w, flow):
    previous = w.history["night"]["id"]
    total = w.cli("run", "list")["total"]
    before = len(w.receipts)
    w.loc(".Frame .node-head strong").click()
    width = w.loc("#p-width")
    old = width.input_value()
    width.fill("")
    width.press_sequentially("123")
    assert width.input_value() == "123"
    w.click("try")
    expect(w.loc("#toast")).to_contain_text("请先修正")
    w.screen("08-invalid-width")
    assert width.input_value() == "123"
    expect(w.loc("#fieldNotice")).to_contain_text("保留原值「" + old + "」")
    for kind in ("Card", "Output"):
        expect(w.loc(".node." + kind)).not_to_contain_text("运行失败")
        expect(w.loc(".node." + kind + " .thumbnail")).to_have_attribute("data-job", previous)
    expect(w.loc("#last [data-job]")).to_have_attribute("data-job", previous)
    assert w.cli("run", "list")["total"] == total
    assert not [e for e in w.receipts[before:] if e.get("path") == "/api/preview"]
    w.event("kept_delivery", name="invalid width did not replace previous images", run=previous, preview=0)
    w.loc("#inspector [data-act=clear]").click()
    expect(w.loc("#inspector")).to_be_hidden()
    w.loc(".Frame .node-head strong").click()
    observed = width.input_value()
    w.screen("09-after-close")
    w.event(
        "invalid_number",
        name="Frame.width",
        before=old,
        typed=123,
        reopened=observed,
        save_enabled=w.loc("#save").is_enabled(),
    )
    width.fill("43")
    w.loc("#nodeForm button[type=submit]").click()
    expect(w.loc("#inspector")).to_be_hidden()
    w.click("save")
    w.wait_saved(5)
    after = w.graph(flow, "corrected-width")
    frame = next(n for n in after["graph"]["nodes"] if n["type"].endswith(".Frame"))
    assert frame["data"]["width"] == 43
    w.preview("灯塔旁的白浪 " + w.tag, "repair")
    assert w.history["repair"]["width"] == 1286 and w.history["repair"]["height"] == 854


def extra(w):
    w.p.set_viewport_size({"width": 1536, "height": 864})
    title = "回到画布后重复修改 · " + w.tag
    flow = w.new(title, "sample")
    doc = w.graph(flow, "base-edit")
    initial = w.cli("run", "list")["total"]
    original = doc["graph"]["nodes"][2]["data"]["width"]
    for value in ("31", "51"):
        w.loc(".Frame .node-head strong").click()
        w.loc("#p-width").fill(value)
        w.loc("#nodeForm button[type=submit]").click()
        expect(w.loc("#inspector")).to_be_hidden()
        expect(w.loc(".Frame .node-foot")).to_contain_text(value + " px")
    w.screen("10-applied-twice")
    w.click("undo")
    w.loc(".Frame .node-head strong").click()
    actual = w.loc("#p-width").input_value()
    w.screen("11-undo-once")
    w.event("undo_group", name="two applications", before=original, first=31, second=51, undo=int(actual))
    w.loc("#inspector [data-act=clear]").click()
    if w.loc("#save").is_enabled():
        w.click("undo")
    expect(w.loc("#save")).to_be_disabled()
    w.p.keyboard.press("Escape")
    old = center(w, ".Card .node-head strong")
    w.p.mouse.move(*old)
    w.p.mouse.down()
    w.p.mouse.move(old[0] + 17, old[1] + 65, steps=13)
    w.screen("12-drag")
    w.p.keyboard.press("Control+s")
    w.p.wait_for_timeout(380)
    w.p.keyboard.press("Escape")
    w.p.mouse.up()
    w.p.wait_for_timeout(160)
    current = w.graph(flow, "cancelled-drag")
    w.screen("13-after-drag-cancel")
    w.event(
        "drag_cancel",
        name="Ctrl+S while dragging, then Escape",
        before=doc["rev"],
        after=current["rev"],
        db_unchanged=current == doc,
        start_center=old,
        after_center=center(w, ".Card .node-head strong"),
        dirty=w.loc("#save").is_enabled(),
        indicator=w.loc("#changes").inner_text(),
    )
    if w.loc("#save").is_enabled():
        w.click("reload")
        w.accept()
    w.click("layout")
    if w.loc("#save").is_enabled():
        w.click("save")
        w.wait_saved(current["rev"])
    expect(w.loc("#save")).to_be_disabled()
    w.click("fit")
    w.loc(".Card .node-head strong").click()
    w.click("copy-node")
    expect(w.loc(".Card")).to_have_count(2)
    expect(w.loc(".wire")).to_have_count(3)
    w.p.keyboard.press("Delete")
    expect(w.loc(".Card")).to_have_count(1)
    expect(w.loc("#save")).to_be_disabled()
    headers = {key: center(w, f".{key} .node-head strong") for key in ("Request", "Card", "Frame", "Output")}
    w.screen("13b-delete-copy")
    bar = w.loc("#header").bounding_box()
    top = bar["y"] + bar["height"]
    w.event("clone_delete", name="copy, Delete, no change", headers=headers, header_bottom=top)
    assert all(0 < x < 1536 and top < y < 864 for x, y in headers.values())
    # Replacing two nodes in the authoring view should keep the floating toolbar visible.
    w.loc(".Card .node-head strong").click(modifiers=["Shift"])
    w.loc(".Frame .node-head strong").click(modifiers=["Shift"])
    w.loc("#selection [data-act=replace]").wait_for()
    boxes(w, "14-selection-toolbar", ["#selection", "#toast", "#statusTop"])
    w.p.keyboard.press("Escape")
    w.click("fit")
    # Attempt to connect a new node to a port already in use.
    drag(w, center(w, ".Output .port.inputs"), (620, 174))
    w.loc("#options [data-kind=Frame]").click()
    expect(w.loc("#toast")).to_contain_text("已有输入")
    w.screen("15-busy-input")
    expect(w.loc(".node")).to_have_count(4)
    expect(w.loc(".wire")).to_have_count(3)
    expect(w.loc("#save")).to_be_disabled()
    assert w.cli("run", "list")["total"] == initial
    w.event("no_orphan", name="no partial node when input is busy")


def assess(w):
    findings = []
    for item in w.receipts:
        check = item["event"]
        if check == "bounds" and (item["overlaps"] or item["outside"]):
            findings.append((item["name"], "overlap or clipped", item["overlaps"], item["outside"]))
        if check == "invalid_number" and (item["before"] != item["reopened"] or item["save_enabled"]):
            findings.append((item["name"], "partial numeric field accepted", item["reopened"]))
        if check == "undo_group" and item["undo"] != item["first"]:
            findings.append((item["name"], "separate changes grouped", item["undo"]))
        if check == "drag_cancel" and (
            not item["db_unchanged"] or item["dirty"] or item["start_center"] != item["after_center"]
        ):
            findings.append((item["name"], "unfinished gesture changed draft"))
    w.write(
        "findings",
        {
            "issues": findings,
            "count": len(findings),
            "source_sha": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        },
    )
    print("Independent checks:", len(findings), "finding(s)")
    return not findings


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--temp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--port", type=int, default=18762)
    p.add_argument("--extra-only", action="store_true")
    p.set_defaults(width=1280, height=720, cases="gestures")
    settings = p.parse_args()
    assert sys.platform == "win32" and sys.flags.optimize == 0
    assert shutil.disk_usage("D:\\").free > 4.7 * (1024**3)
    w = Walk(settings)
    ok = False
    try:
        with w.browser_page():
            if not settings.extra_only:
                f, doc = build(w)
                move(w, f, doc)
                edit(w, f, doc)
                responsive(w)
                invalid_width(w, f)
            extra(w)
            ok = assess(w)
    finally:
        w.finish(ok)
    assert ok, "See findings.json"


if __name__ == "__main__":
    main()
