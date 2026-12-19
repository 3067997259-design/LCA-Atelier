"""New topologies constructed with real pointer, keyboard and editor controls."""

from __future__ import annotations

import hashlib
from playwright.sync_api import expect


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add(w, key, x, y):
    w.click("palette")
    source = w.loc(".palette-item[data-kind=" + key + "]")
    source.scroll_into_view_if_needed()
    pos = source.bounding_box()
    mouse = w.p.mouse
    mouse.move(pos["x"] + 24, pos["y"] + 18)
    mouse.down()
    mouse.move(x, y, steps=17)
    mouse.up()
    w.loc(".node[data-type=" + key + "]").first.wait_for()
    w.event("dragged", name=key, to=[x, y])


def wire(w, a, b, count, invalid=False):
    w.loc(".node." + a + " .port.outputs").drag_to(w.loc(".node." + b + " .port.inputs"))
    if invalid:
        expect(w.loc("#toast")).to_contain_text("端口不兼容")
    expect(w.loc(".wire")).to_have_count(count)
    w.event("connected", name=a + " → " + b, wires=count, rejected=invalid)


def references(run):
    step = next(t for t in run["trace"] if t["type"].split(".")[-1] in {"Agent", "References"})
    detail = step["detail"]
    assert [r["id"] for r in detail["references"]] == ["library-wide", "qingxi-q2"]
    assert any("近景" in n and "缺少" in n for n in detail["notes"])
    assert any("不使用肖像" in n for n in detail["notes"])


def decision(run):
    select = next(t for t in run["trace"] if t["type"].endswith(".Select"))
    decision = select["detail"]["decision"]
    votes = select["inputs"]["ballots"]
    assert len(votes["panel"]) == 3
    names = set()
    for seat in votes["panel"]:
        rows = seat["rows"]
        assert len(rows) == 3 and sorted(seat["assignments"].values()) == [0, 1, 2]
        for vote in rows:
            assert vote["reason"] and vote["concern"] and vote["alias"] not in names
            names.add(vote["alias"])
    assert all(r["reason"] and r["concern"] and r["decision"] for r in decision["results"])
    assert (decision["winner"] is not None) == run["ready"]
    return votes


def fork(w, parent, mode, name, field, value, reject=False):
    w.loc('#detail button[data-act="' + mode + '"][data-job="' + parent["id"] + '"]').click()
    if field == "threshold":
        w.loc("#fork-" + field).fill(value)
    else:
        w.loc("#fork-" + field).select_option(value)
    with w.p.expect_response(lambda r: r.url == w.origin + "/api/fork") as sent:
        w.accept()
    assert sent.value.status == 202
    job = sent.value.json()["id"]
    w.loc('#detail [data-act=aggregate][data-job="' + job + '"]').wait_for(timeout=29000)
    r = w.detail(job, name)
    assert r["parent"] == parent["id"] and r["mode"] == mode and r["request"] == parent["request"]
    assert r["counts"] == dict(draws=0, judges=3 if mode == "review" else 0, aggregations=1)
    assert (r["state"] == "rejected") == reject and r["ready"] != reject
    assert not any(t["type"].split(".")[-1] in {"Paint", "Agent", "Card"} for t in r["trace"])
    if reject:
        expect(w.loc("#detail [data-act=download]")).to_have_count(0)
        expect(w.loc("#detail .history-art")).to_have_count(0)
        expect(w.loc("#detail .tag.warn").first).to_have_text("全组未通过")
        assert "sha256" not in r
    else:
        w.loc("#detail .history-art img[src]").wait_for()
        with w.p.expect_download() as info:
            w.loc("#detail [data-act=download]").click()
        path = w.out / (name + ".png")
        info.value.save_as(path)
        w.check_png(r, path, name)
    w.screen(name + "-result")
    w.event("fork", name=name, id=job, parent=parent["id"], counts=r["counts"], delivered=r["ready"])
    return r


def swap(w, flow, before, ids, new_type, label):
    g = before["graph"]
    kept = [n for n in g["nodes"] if n["id"] not in ids]
    for node_id in ids:
        w.loc('[data-node="' + node_id + '"] .node-head strong').click(modifiers=["Shift"])
    expect(w.loc(".node.chosen")).to_have_count(len(ids))
    w.screen(label + "-before")
    w.click("replace")
    w.loc("#modalForm select[name=type]").select_option(new_type)
    w.screen(label + "-operation")
    w.accept()
    expect(w.loc(".node." + new_type)).to_have_count(1)
    w.click("undo")
    for i in ids:
        w.loc('[data-node="' + i + '"]').wait_for()
    expect(w.loc("#save")).to_be_disabled()
    w.click("redo")
    w.loc(".node." + new_type).wait_for()
    w.click("save")
    w.wait_saved(before["rev"])
    after = w.graph(flow, label + "-document")
    w.p.reload(wait_until="domcontentloaded")
    w.loc(".node." + new_type).wait_for()
    expect(w.loc("#draft")).to_have_text("草稿 r" + str(after["rev"]))
    assert after == w.graph(flow)
    created = next(n for n in after["graph"]["nodes"] if n["type"].endswith("." + new_type))
    assert [n for n in after["graph"]["nodes"] if n != created] == kept
    ports = {"Agent": "batch", "Card": "image"}
    expected = []
    for line in g["edges"]:
        if line["source"] in ids and line["target"] in ids:
            continue
        wire = dict(line)
        if line["source"] in ids:
            wire.update(source=created["id"], sourceHandle=ports[new_type])
        if line["target"] in ids:
            wire.update(target=created["id"], targetHandle="text")
        expected.append(wire)
    assert after["graph"]["edges"] == expected
    for n in g["nodes"]:
        if n["id"] in ids:
            for k, v in n["data"].items():
                if k in created["data"]:
                    assert created["data"][k] == v
    w.event(
        "replace",
        name=label,
        from_nodes=ids,
        target=created["id"],
        kept=[n["id"] for n in kept],
        undo_redo=True,
        saved_and_reopened=after["rev"],
    )
    return after, created


def run_build(w):
    text = "长夜里的星空，独自走向山上的天文台 " + w.tag
    scene = "以桃子的视角，图书馆书架间，晴汐踮起脚尖够书 " + w.tag
    title = "选择镜头 · " + w.tag
    with w.browser_page():
        flow = w.new("空白起稿 · " + w.tag, "blank")
        assert w.graph(flow)["graph"] == {"nodes": [], "edges": []}
        w.screen("blank")
        width, height = w.settings.width, w.settings.height
        for name, x in [("Request", 0.26), ("Card", 0.417), ("Tone", 0.59), ("Output", 0.825)]:
            add(w, name, int(x * width), int(height * 0.417))
        w.click("layout")
        w.screen("dragged")
        wire(w, "Request", "Tone", 0, True)
        w.screen("bad-port")
        wire(w, "Request", "Card", 1)
        wire(w, "Card", "Tone", 2)
        wire(w, "Tone", "Output", 3)
        w.loc(".node.Output .node-head strong").click()
        w.loc("#inspector button[data-act=disconnect]").click()
        expect(w.loc(".wire")).to_have_count(2)
        w.click("clear")
        wire(w, "Tone", "Output", 3)
        w.click("layout")
        png = w.preview(text, "blank-tone", True)
        doc = w.graph(flow, "blank-graph")
        assert [t["type"].split(".")[-1] for t in w.history["blank-tone"]["trace"]] == [
            "Request",
            "Card",
            "Tone",
            "Output",
        ]
        assert w.history["blank-tone"]["graph"] == doc["graph"]
        release = w.publish("blank")
        assert sha(w.external(text, "from-blank", release)) == sha(png)

        flow = w.new(title, "jury")
        w.loc(".References .node-head strong").click()
        w.loc("#p-order").select_option("place-first")
        w.loc("#p-use").select_option("both")
        w.click("clear")
        w.loc(".Template .node-head strong").click()
        w.loc("#p-pattern").fill("侧向低机位 / {text}")
        w.click("clear")
        w.click("save")
        w.wait_saved(1)
        before = w.graph(flow, "jury-document")
        base = w.preview(scene, "jury", True)
        original = w.history["jury"]
        references(original)
        assert original["counts"] == dict(draws=3, judges=3, aggregations=1)
        ballots = decision(original)
        jury = w.publish("jury")
        assert sha(w.external(scene, "from-jury", jury)) == sha(base)
        w.loc('#last button[data-job="' + original["id"] + '"]').click()
        w.loc("#detail [data-act=review]").wait_for()
        w.loc("#detail .history-art img[src]").wait_for()
        w.screen("jury-archive")
        reviewed = fork(w, original, "review", "reviewed", "profile", "color")
        second = decision(reviewed)
        assert second["batch"] == ballots["batch"] and second["id"] != ballots["id"]
        rejected = fork(w, reviewed, "aggregate", "all-rejected", "threshold", "100", True)
        assert decision(rejected) == second
        accepted = fork(w, rejected, "aggregate", "passed-again", "threshold", "0")
        assert decision(accepted) == second and accepted["sha256"] == reviewed["sha256"]
        w.tab("canvas")
        after, agent = swap(w, flow, before, ["refs", "shot", "paint"], "Agent", "agent")
        assert agent["data"]["order"] == "place-first" and agent["data"]["pattern"] == "侧向低机位 / {text}"
        a = w.preview(scene, "simulated-agent", True)
        references(w.history["simulated-agent"])
        assert sha(a) == sha(base)
        assert w.history["simulated-agent"]["counts"] == original["counts"]
        assert decision(w.history["simulated-agent"])["batch"]["job"] != ballots["batch"]["job"]
        route = w.publish("agent")
        assert sha(w.external(scene, "from-agent", route)) == sha(a)
        final, single = swap(w, flow, after, [agent["id"], "judge", "select"], "Card", "direct")
        assert len(final["graph"]["nodes"]) == 3
        b = w.preview(scene, "direct", True)
        assert sha(b) != sha(base) and w.history["direct"]["counts"] == dict(
            draws=1, judges=0, aggregations=0
        )
        direct = w.publish("direct")
        assert sha(w.external(scene, "from-direct", direct)) == sha(b)
        w.activate(jury)
        assert sha(w.external(scene, "restore-jury", jury)) == sha(base)
        w.activate("V1")
        w.event(
            "M1-build",
            name=title,
            flow=flow,
            releases=[release, jury, route, direct],
            actual_ids=[original["id"], w.history["simulated-agent"]["id"], w.history["direct"]["id"]],
        )
