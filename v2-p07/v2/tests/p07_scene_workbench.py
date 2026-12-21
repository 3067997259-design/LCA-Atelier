"""P07 browser continuity. Blank project, CLI exchange, canvas and revoked review.

Windows only. Uses the bundled local renderer with synthetic fixtures, a clean
temporary browser profile, and no live models, author ratings, or remote APIs.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_scene_crosscheck import call, check, provenance, ref, refusal
from p07_scene_patch_ui import browser_loopback
from p07_sequence_acceptance import PY, V, Server, digest, require, sha, visit, write
from p07_ui import browser, click, close, guide, submit


def manifest():
    return dict(provenance(), workbench=sha(Path(__file__).read_bytes()),
                focus=sha(Path(__file__).with_name("p07_scene_focus.py").read_bytes()),
                interface={p.name: sha(p.read_bytes()) for p in sorted((V/"web").iterdir())
                           if p.is_file() and p.suffix in (".js", ".css", ".html")})


def shot(page, out, name):
    if out:
        page.screenshot(type="jpeg", quality=75, path=str(out/(name+".jpg")), animations="disabled")


def blank_editor(app, page, root, out):
    page.locator("[data-tab=scenes]").click()
    click(page, "sample", "blank")
    page.locator('[data-path="shots.0.request"]').wait_for()
    key = page.locator("#sc-list .on").get_attribute("data-key")
    initial = app.post("get", dict(id=key))
    errors = app.post("validate", dict(doc=initial["doc"]))["issues"]
    check(app.report, "blank", initial["rev"] == 1 and not initial["doc"]["people"]
          and not initial["doc"]["objects"] and [x["code"] for x in errors] == ["request_empty"],
          issues=[x["code"] for x in errors])
    request = "冬日玻璃廊。\n林芷停下脚步，留意地面上的纸鸢。"
    title = "第 8 幕 · 冬日「玻璃廊」 & 纸鸢"
    page.locator('[data-path="shots.0.request"]').fill(request)
    page.locator("summary").filter(has_text="世界、分支与事件").click()
    page.locator('[data-path="title"]').fill(title)
    click(page, "group", "place")
    page.locator('[data-path="place.name"]').fill("北廊")
    for person, group, cmd, name, code in ((True, "people", "add-person", "林芷", "lin-zhi"),
                                            (False, "props", "add-object", "纸鸢", "kite")):
        click(page, "group", group)
        click(page, cmd)
        page.locator('#modal[open] [name=name]').fill(name)
        page.locator('#modal[open] [name=id]').fill(code)
        if person:
            page.locator('#modal[open] [name=height]').fill("163.25")
        else:
            page.locator('#modal[open] [name=kind]').select_option("prop")
        submit(page)
        page.locator("dialog[open]").wait_for(state="hidden")
    page.locator('[data-path="shots.0.props.0.location"]').fill("ground")
    click(page, "save")
    page.wait_for_selector('#sc-saved :text("r2")')
    guide(page)
    shot(page, out, "blank-to-kite")
    current = app.cli("scene", "show", key)
    doc = deepcopy(current["doc"])
    first = doc["shots"][0]
    ready = app.post("compile", dict(doc=doc, shot=first["id"]))
    check(app.report, "gui_to_cli", current["rev"] == 2 and doc["title"] == title and first["request"] == request
          and doc["people"][0]["height"] == 163.25 and first["props"][0]["location"] == "ground"
          and first["cast"][0]["id"] == "lin-zhi" and doc["objects"][0]["id"] == "kite" and ready["ready"],
          digest=digest(doc), ready=ready["ready"], height=doc["people"][0]["height"])
    # Add a non-participant and two restricted facts from the CLI. A portable copy
    # must retain the public material only. The original remains complete.
    private = "SYNTHETIC-HIDDEN"
    doc["people"].append(dict(id="opaque", name=private+"-profile", height=178.75, revision=1))
    first["cast"].append(dict(id="opaque", visible=False, outfit=private+"-clothing"))
    first["facts"] = [dict(id="clue-"+str(i), subject="kite", property="fact-"+str(i),
                           value=value, status="confirmed", use=use, **flags)
                      for i, (value, use, flags) in enumerate([
                          ("浅青纸鸢", "visible", {}), (private+"-note", "local_only", {}),
                          (private+"-seat", "nodes", dict(nodes=["judge"]))])]
    path = root/"interchange.json"
    write(path, doc)
    edited = app.cli("scene", "edit", key, "--expect", 2, "--file", path)
    expected = deepcopy(edited["doc"])
    expected["people"][-1] = dict(id="opaque", name="")
    expected["shots"][0]["cast"][-1] = dict(id="opaque", visible=False)
    expected["shots"][0]["facts"] = expected["shots"][0]["facts"][:1]
    app.cli("scene", "export", key, "--rev", 3, "--file", root/"desk-cli.json")
    cli = json.loads((root/"desk-cli.json").read_text("utf-8"))
    click(page, "refresh")
    page.locator("#sc-saved [data-sc=reload]").wait_for()
    click(page, "reload")
    page.wait_for_selector('#sc-saved :text("r3")')
    with page.expect_download(timeout=15000) as downloaded:
        click(page, "export")
    browser_path = root/"desk-gui.json"
    downloaded.value.save_as(browser_path)
    raw = browser_path.read_text("utf-8")
    gui = json.loads(raw)
    check(app.report, "portable_fields", gui == expected == cli and private not in raw,
          exported=digest(gui), expected=digest(expected), cli=digest(cli), bytes=browser_path.stat().st_size,
          hiddenMarkerAbsent=private not in raw)
    before = app.ledger()
    imported_cli = app.cli("scene", "import", "--file", browser_path, "--id", "from_gui")
    click(page, "import")
    page.locator('#modal[open] input[name=file]').set_input_files(root/"desk-cli.json")
    with page.expect_response(lambda r: r.url.endswith("/api/scene/import-text")) as reply:
        submit(page)
    imported_gui = reply.value.json()
    page.locator("dialog[open]").wait_for(state="hidden")
    page.locator('#sc-list [data-key="'+imported_gui["id"]+'"].on').wait_for()
    guide(page)
    distinct = len({key, imported_cli["id"], imported_gui["id"]}) == 3
    state = app.ledger()
    check(app.report, "gui_cli_roundtrip", imported_cli["doc"] == imported_gui["doc"] == expected
          and distinct and app.post("get", dict(id=key))["doc"] == edited["doc"]
          and state == dict(before, scene_projects=before["scene_projects"]+2,
                            scene_revisions=before["scene_revisions"]+2), source=edited["digest"],
          gui=imported_gui["digest"], cli=imported_cli["digest"], distinct=distinct,
          newRuns=state["runs"]-before["runs"])


CANVAS = """async () => {
  await document.fonts.ready;
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const card = el => {
    const r=el.getBoundingClientRect();
    return {id:el.dataset.node||el.id, x:r.x, y:r.y, w:r.width, h:r.height};
  };
  const nodes=[...document.querySelectorAll("#nodes article[data-node]")].map(card);
  const overlay=[...document.querySelectorAll("#rail,#promptBox,#zoomTools,#map,#inspector")]
    .map(card).filter(b=>b.w && b.h);
  const pairs=(a,b)=>[Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x),
                       Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)];
  const collisions=(left,right)=>left.flatMap((a,i)=>right.flatMap((b,j)=>{
    if(left===right && j<=i) return [];
    const [w,h]=pairs(a,b);
    return w>1 && h>1 ? [[a.id,b.id,+w.toFixed(2),+h.toFixed(2)]]:[];
  }));
  const bounds=card(document.querySelector("#surface"));
  return {nodes:nodes.length,ids:nodes.map(x=>x.id).sort(),width:innerWidth,height:innerHeight,
    cards:collisions(nodes,nodes), controls:collisions(overlay,overlay),covered:collisions(nodes,overlay),
    clipped:nodes.filter(n=>pairs(n,bounds).some((x,i)=>x+1<(i?n.h:n.w))).map(n=>n.id),
    scale:document.querySelector("#zoomTools .ratio").textContent};
}"""


def inspect_canvas(app, page, out):
    if not page.locator("#sc-flow").is_visible():
        page.locator("[data-tab=scenes]").click()
        click(page, "sample", "library")
    for flow in ("shot_card", "shot_relay", "shot_guided", "shot_audit"):
        initial = visit(app.home, "/api/flows/"+flow)
        listed = sorted(n["id"] for n in initial["graph"]["nodes"])
        page.locator("#sc-flow").select_option(flow)
        click(page, "canvas")
        page.locator("#canvas:not([hidden]) #nodes article[data-node]").first.wait_for()
        for w, h in ((1366, 768), (1920, 1080)):
            page.set_viewport_size(dict(width=w, height=h))
            page.locator('#zoomTools [data-act=fit]').click()
            facts = page.evaluate(CANVAS)
            bad = any(facts[k] for k in ("cards", "controls", "covered", "clipped"))
            name = flow+"_"+str(w)
            check(app.report, name, not bad and facts["ids"] == listed and
                  visit(app.home, "/api/flows/"+flow) == initial, **facts)
            if bad or (flow == "shot_audit" and w == 1366):
                shot(page, out, name)
        page.locator("[data-tab=scenes]").click()
        page.locator("#sc-flow").wait_for()
    page.set_viewport_size(dict(width=1366, height=768))


WIRES = """() => {
  const cards=[...document.querySelectorAll('#nodes article[data-node]')].map(el=>({
    id:el.dataset.node, rect:el.getBoundingClientRect()
  }));
  const wires=[...document.querySelectorAll('#lines g[data-edge]')];
  const behind=[];
  for(const wire of wires){
    const {edge,from,to}=wire.dataset;
    const path=wire.querySelector('path.stroke-main');
    const matrix=path.getScreenCTM(), length=path.getTotalLength();
    const hits=new Map();
    const candidates=cards.filter(n=>n.id!==from && n.id!==to);
    for(let t=0;t<=length;t+=3){
      const p=path.getPointAtLength(t).matrixTransform(matrix);
      for(const {id,rect:r} of candidates){
        if(p.x>r.left+1 && p.x<r.right-1 && p.y>r.top+1 && p.y<r.bottom-1)
          hits.set(id,(hits.get(id)||0)+1);
      }
    }
    if(hits.size)behind.push({edge,from,to,kind:wire.classList.item(1),
                             under:[...hits.entries()].map(([id,n])=>[id,n])});
  }
  return {cards:cards.length,wires:wires.length,behind};
}"""


def delivered_routes(app, flows=("shot_card", "shot_relay", "shot_guided", "shot_audit")):
    scene = app.post("new", dict(id="checked_canvas", sample="library"))
    jobs = {}
    for flow in flows:
        args = ["scene", "run", scene["id"], "--rev", 1, "--shot", "offer", "--flow", flow,
                "--variant", "D" if flow == "shot_guided" else "C"]
        if flow == "shot_audit":
            args += ["--outcome", "fallback"]
        result = app.cli(*args)
        run = app.cli("run", "show", result["id"], "--wait", 60)
        require(run["state"] == "delivered" and not run["actions"], "fixture not delivered locally")
        jobs[flow] = run["id"]
    return scene, jobs


def canvas_interactions(app, page, out, scene, jobs):
    """Measure the delivered graph and automatic layout in a throwaway home."""
    page.locator("[data-tab=scenes]").click()
    click(page, "open", scene["id"])
    original = app.post("get", dict(id=scene["id"]))
    graphs = {}
    ledger = app.ledger()
    for flow, job in jobs.items():
        old = visit(app.home, "/api/flows/"+flow)
        page.locator("#sc-flow").select_option(flow)
        click(page, "canvas")
        page.locator("#canvas:not([hidden]) #nodes article[data-node]").first.wait_for()
        image = page.locator('#nodes article.Output [data-job="'+job+'"] img')
        image.wait_for()
        image.evaluate("p => p.decode()")
        before = app.ledger()
        rows = []
        for state in ("delivered", "arranged"):
            if state == "arranged":
                page.locator('#rail [data-act=layout]').click()
                page.keyboard.press("Control+s")
                image.wait_for()
                image.evaluate("p => p.decode()")
            page.locator('#zoomTools [data-act=fit]').click()
            boxes = page.evaluate(CANVAS)
            wires = page.evaluate(WIRES)
            rows.append(dict(state=state, boxes=boxes, wires=wires, hasImage=bool(image.count())))
            if wires["behind"] and flow == "shot_audit":
                shot(page, out, "wires-"+state)
        page.locator("[data-tab=scenes]").click()
        page.locator("#sc-flow").wait_for()
        new = visit(app.home, "/api/flows/"+flow)
        graphs[flow] = (new["rev"], digest(new["graph"]))
        def without_positions(doc):
            graph = deepcopy(doc["graph"])
            for node in graph["nodes"]:
                node.get("ui_properties", {}).pop("position", None)
            return graph
        unchanged = without_positions(old) == without_positions(new)
        geometry_ok = all(not any(probe["boxes"][k] for k in ("cards", "controls", "covered", "clipped"))
                          and probe["wires"]["cards"] == len(old["graph"]["nodes"])
                          and probe["wires"]["wires"] == len(old["graph"]["edges"]) for probe in rows)
        clear = all(not p["wires"]["behind"] and p["hasImage"] for p in rows)
        check(app.report, flow+"_layout", unchanged and geometry_ok and clear and before == app.ledger(),
              rows=rows, oldRev=old["rev"], newRev=new["rev"], sameLogic=unchanged,
              geometryOK=geometry_ok, edgeOcclusions=[len(row["wires"]["behind"]) for row in rows])
    # Save is deliberately exercised in both directions. Any accidental change
    # to a stored node position, scene field or revision will invalidate this check.
    after_layout = app.post("get", dict(id=scene["id"]))
    edit = deepcopy(original["doc"])
    edit["shots"][0]["request"] += "轻轻抬手。"
    click(page, "shot", 0)
    page.locator('[data-path="shots.0.request"]').fill(edit["shots"][0]["request"])
    click(page, "save")
    page.wait_for_selector('#sc-saved :text("r2")')
    final = app.cli("scene", "show", scene["id"])
    reread = {}
    for flow in jobs:
        row = visit(app.home, "/api/flows/"+flow)
        reread[flow] = (row["rev"], digest(row["graph"]))
    expected_ledger = dict(ledger, scene_revisions=ledger["scene_revisions"] + 1)
    check(app.report, "layout_scene_independent", digest(original) == digest(after_layout) and
          final["rev"] == 2 and digest(final["doc"]) == digest(edit) and graphs == reread and
          all(rev == 2 for rev, _ in graphs.values()) and expected_ledger == app.ledger(),
          graphs=graphs, unchangedAfterSceneSave=graphs == reread,
          sceneUnchangedAfterLayout=digest(original) == digest(after_layout),
          expectedEdit=digest(edit), savedEdit=digest(final["doc"]), expectedLedger=expected_ledger)


HIT = """() => Array.from(document.querySelectorAll('#lines g[data-edge]'), g => {
  const path=g.querySelector('.stroke-main'), len=path.getTotalLength(), ctm=path.getScreenCTM();
  const at = d => {
    const p=path.getPointAtLength(d).matrixTransform(ctm);
    return [+p.x.toFixed(1),+p.y.toFixed(1)];
  };
  const mid=at(len/2), points=[];
  for(let j=0;j<100;j++){
    const t=.5+((j%2)?1:-1)*Math.ceil(j/2)/100;
    const [x,y]=at(len*t).map(Math.round);
    if(document.elementFromPoint(x,y)?.closest("g[data-edge]")===g)points.push([x,y]);
  }
  return {id:g.dataset.edge, mid, near:points[0]||null, n:points.length,
          length:+(len*ctm.a).toFixed(1), focus:Math.hypot(mid[0]-innerWidth/2,mid[1]-innerHeight/2),
          stroke:getComputedStyle(path).strokeWidth,
          fills:[getComputedStyle(path).fill,getComputedStyle(g.querySelector('.hit')).fill],
          hit:getComputedStyle(g.querySelector('.hit')).strokeWidth};
})"""


def inspect_wires(app, page, out, scene, jobs):
    """Exercise real pointer events at fit and fine zoom, including a wire round trip."""
    flow = "shot_audit"
    entry = "/api/flows/" + flow
    old = visit(app.home, entry)
    ledger = app.ledger()
    page.set_viewport_size(dict(width=1366, height=768))
    page.locator("[data-tab=scenes]").click()
    click(page, "open", scene["id"])
    page.locator("#sc-flow").select_option(flow)
    click(page, "canvas")
    image = page.locator('#nodes article.Output [data-job="'+jobs[flow]+'"] img')
    image.wait_for()
    image.evaluate("p => p.decode()")
    page.locator('#zoomTools [data-act=fit]').click()
    boxes = page.evaluate(CANVAS)
    shot(page, out, "audit-fit")
    edges = page.evaluate(HIT)
    active = [p for p in edges if p["near"]]
    report = app.report["wireInteraction"] = dict(fit=boxes["scale"], hits=edges)
    check(app.report, "pointer_fit", len(active) == len(edges) == len(old["graph"]["edges"]),
          edges=len(edges), accessible=len(active), missed=[p["id"] for p in edges if not p["near"]])
    opaque = [p["id"] for p in edges if any(x not in ("none", "rgba(0, 0, 0, 0)") for x in p["fills"])]
    check(app.report, "wire_unfilled", not opaque, opaque=opaque)
    long = max(active, key=lambda p: p["length"])
    page.mouse.click(*long["near"])
    bubble = page.locator("#wireBubble")
    bubble.wait_for()
    shot(page, out, "audit-selected")
    selected = page.locator("#lines g.chosen").get_attribute("data-edge")
    rect = bubble.bounding_box()
    error = [round(rect[x]+rect[w]/2 - long["mid"][j], 2) for j, (x, w) in
             enumerate([("x", "width"), ("y", "height")])]
    check(app.report, "bubble_midpoint", long["id"] == selected and all(abs(d) < 2 for d in error),
          selected=selected, pixelError=error, length=long["length"])
    page.keyboard.press("Escape")
    bubble.wait_for(state="hidden")
    compact = min((p for p in active if p["length"] < 130), key=lambda p: p["focus"])
    edge = next(e for e in old["graph"]["edges"] if e["id"] == compact["id"])
    def port(source):
        which = "source" if source else "target"
        side = "outputs" if source else "inputs"
        return page.locator(f'.port[data-which="{edge[which]}"][data-side="{side}"]'
                            f'[data-handle="{edge[which+"Handle"]}"]')
    report["portAtFit"] = port(True).bounding_box()
    page.mouse.move(*compact["near"])
    for _ in range(7):
        page.mouse.wheel(0, -160)
        page.evaluate(CANVAS)
    closeup = page.evaluate(CANVAS)
    focus = next(p for p in page.evaluate(HIT) if p["id"] == compact["id"])
    report.update(zoom=closeup["scale"], portClose=port(True).bounding_box(), picked=focus)
    shot(page, out, "audit-zoom")
    require(focus["near"], "wire cannot be selected after zoom")
    page.mouse.click(*focus["near"])
    page.locator("#wireBubble [data-act=remove]").click()
    page.locator('#lines g[data-edge="'+edge["id"]+'"]').wait_for(state="detached")
    def center(locator):
        r = locator.bounding_box()
        return (r["x"] + r["width"]/2, r["y"] + r["height"]/2)
    origin, end = center(port(True)), center(port(False))
    page.mouse.move(*origin)
    page.mouse.down()
    try:
        page.mouse.move((origin[0]+end[0])/2, (origin[1]+end[1])/2, steps=6)
        report.update(eligible=port(False).evaluate("p => p.classList.contains('eligible')"),
                      ghost=bool(page.locator("#pendingWire").count()))
        shot(page, out, "audit-drag")
        page.mouse.move(*end, steps=6)
    finally:
        page.mouse.up()
    page.wait_for_function("n => document.querySelectorAll('#lines g[data-edge]').length === n",
                           arg=len(edges), timeout=6000)
    page.keyboard.press("Control+s")
    page.locator("[data-tab=scenes]").click()
    page.locator("#sc-flow").wait_for()
    new = visit(app.home, entry)
    def links(row):
        return sorted(tuple(e[k] for k in ("source", "sourceHandle", "target", "targetHandle"))
                      for e in row["graph"]["edges"])
    check(app.report, "pointer_reconnect", report["eligible"] and report["ghost"] and
          links(old) == links(new) and old["graph"]["nodes"] == new["graph"]["nodes"] and
          ledger == app.ledger() and app.post("get", dict(id=scene["id"]))["digest"] == scene["digest"],
          zoom=report["zoom"], edges=len(links(new)), equal=links(old) == links(new))


def run_after_fork(app, req):
    trial = call(app, "fork", **req)
    done = app.cli("run", "show", trial["id"], "--wait", 65)
    require(done["state"] in ("rejected", "delivered") and done["parent"] == req["id"]
            and done["counts"]["draws"] == 0 and done["counts"]["judges"] > 0 and not done["actions"],
            "unexpected preliminary rereview")
    return done


def review_controls(app, page, out):
    project = app.post("new", dict(id="review_cases", sample="library"))
    doc = project["doc"]
    doc["shots"][2]["facts"] = [dict(id="private_reference", subject="copy-a", property="paper",
                                     value="synthetic", status="confirmed", use="visible")]
    row = app.post("save", dict(**ref(project), doc=doc))
    seed = app.cli("scene", "run", row["id"], "--rev", row["rev"], "--shot", "offer",
                   "--flow", "shot_audit", "--outcome", "fallback")
    original = app.cli("run", "show", seed["id"], "--wait", 65)
    require(original["state"] == "delivered" and len(original["reviewBatches"]) == 3,
            "expected fallback with three local panels")

    def request(record, batch, mode):
        return dict(id=record["id"], batchNode=batch["id"], batchId=batch["batchId"], mode=mode,
                    **(dict(profile="scenario") if mode == "review" else dict(threshold=99)))

    fork = run_after_fork(app, request(original, original["reviewBatches"][-1], "review"))
    plans = [request(record, batch, mode) for record in (original, fork) for batch in record["reviewBatches"]
             for mode in ("review", "aggregate")]
    for req in plans:
        plan = call(app, "fork/estimate", **req)
        require(plan["count"] == 0 and not plan["actions"], "unexpected non-local estimate")
    doc["shots"][2]["facts"][0]["use"] = "local_only"
    revoked = app.post("save", dict(**ref(row), doc=doc))
    before = app.ledger()
    reasons = [[req["mode"], path, refusal(lambda: call(app, path, **req))[0]]
               for req in plans for path in ("fork/estimate", "fork")]
    readable = [app.cli("run", "show", parent["id"]) for parent in (original, fork)]
    stable = all(digest(a["trace"]) == digest(b["trace"]) and a["reviewBatches"] == b["reviewBatches"]
                 for a, b in zip((original, fork), readable))
    check(app.report, "review_revoked", stable and len(plans) == 8
          and all(code == "scene_revoked" for _, _, code in reasons) and before == app.ledger(),
          sceneRev=revoked["rev"], beforeChecks=len(plans), after=reasons, originalTrace=digest(original["trace"]),
          childTrace=digest(fork["trace"]), unchanged=stable, before=before, ledger=app.ledger())
    page.locator("[data-tab=history]").click()
    page.locator('#runRows [data-job="'+original["id"]+'"]').click()
    batch = page.locator("#detail .proof-batch").nth(2)
    batch.wait_for()
    batch.locator('[data-act="proof-review"]').click()
    page.locator("#modal select[name=profile]").select_option("scenario")
    with page.expect_response(lambda res: res.url.endswith("/api/fork/estimate")) as response:
        submit(page)
    hint = page.locator("#modal[open] .modal-error")
    hint.wait_for()
    check(app.report, "review_gui", response.value.status == 403 and response.value.json()["code"] == "scene_revoked"
          and bool(hint.inner_text().strip()) and before == app.ledger(), status=response.value.status,
          visibleMessage=hint.inner_text()[:140], added=app.ledger()["runs"]-before["runs"])
    shot(page, out, "review-denied")
    close(page)


def numeric_roundtrip(app, page, root, out):
    """JS loses integer-valued floats on a JSON round trip. Other JSON types must stay distinct."""
    first = app.post("new", dict(id="numeric_base", sample="library"))["doc"]
    first["people"][1]["height"] = 155.0
    reach = first["shots"][0]
    reach["locked"] = True
    reach["cast"][1]["support"] = -0.0
    reach["camera"]["distance"] = 460.0
    reach["facts"] = [
        dict(id="flag", property="ended", subject="copy-a", status="confirmed", value=False),
        dict(id="unset", property="number", subject="copy-a", status="unknown", value=None),
        dict(id="depth", property="mark", subject="copy-a", status="confirmed", value=8.0),
    ]
    source = root/"author.json"
    write(source, first)
    row = app.cli("scene", "import", "--id", "numeric_locked", "--file", source)
    current = row["doc"]
    before = app.ledger()
    for key in ("false_as_number", "null_removed", "height_edited"):
        change = deepcopy(current)
        facts = change["shots"][0]["facts"]
        if key == "false_as_number":
            facts[0]["value"] = 0
        elif key == "null_removed":
            facts[1].pop("value")
        else:
            change["people"][1]["height"] += .025
        diff = app.post("diff", dict(**ref(row), doc=change))
        code, _ = refusal(lambda: app.post("save", dict(**ref(row), doc=change)))
        check(app.report, key, "reach" in diff["affected"] and code == "scene_locked" and app.ledger() == before,
              affected=diff["affected"], refusal=code)
    edited = deepcopy(current)
    edited["shots"][1]["request"] += "留意手腕。"
    backend = app.post("diff", dict(**ref(row), doc=edited))
    require(backend["affected"] == ["take"], "unexpected fixture delta")
    page.locator("[data-tab=scenes]").click()
    click(page, "open", row["id"])
    click(page, "shot", 1)
    page.locator('[data-path="shots.1.request"]').fill(edited["shots"][1]["request"])
    with page.expect_response(lambda res: res.url.endswith("/api/scene/diff")) as response:
        click(page, "diff")
    actual = response.value.json()
    page.locator("#modal[open] .sc-table").first.wait_for()
    shot(page, out, "numeric-diff")
    close(page)
    with page.expect_response(lambda res: res.url.endswith("/api/scene/save")) as response:
        click(page, "save")
    result = response.value.json()
    latest = app.post("get", dict(id=row["id"]))
    actual_doc = latest["doc"]
    check(app.report, "cross_language_diff", actual["affected"] == ["take"] and not actual["conflicts"],
          cliInputHeight="155.0", storedHeight=repr(current["people"][1]["height"]),
          baseline=backend["affected"], browser=actual["affected"], conflicts=actual["conflicts"])
    check(app.report, "cross_language_save", response.value.status == 200 and latest["rev"] == 2
          and actual_doc == edited and actual_doc["people"][1]["revision"] == current["people"][1]["revision"]
          and app.ledger() == dict(before, scene_revisions=before["scene_revisions"]+1), status=response.value.status,
          code=result.get("code"), revision=latest["rev"], prior=repr(current["people"][1]["height"]),
          after=repr(actual_doc["people"][1]["height"]), originalProfile=current["people"][1]["revision"],
          savedProfile=actual_doc["people"][1]["revision"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--part", choices=("all", "editor", "canvas", "review", "layout", "numeric", "wires", "focus"),
                        default="all", help="layout, wires, focus and numeric use separate fresh browser state")
    args = parser.parse_args()
    require(Path(sys.executable).resolve() == PY.resolve(), "use adjacent private Python")
    sys.addaudithook(browser_loopback)
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve(),
            "use a dedicated D: temporary directory")
    if args.out:
        args.out.mkdir(exist_ok=False)
    start = time.monotonic()
    report = dict(status="failed", source=manifest(), services=[], cli=[], http=[], cases={}, part=args.part,
                  limits="Synthetic GUI and author CLI. No external service or artwork decision.")
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as temp:
        folder = Path(temp).resolve()
        (folder/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
        app = Server(folder, "studio", report)
        try:
            app.start(19354)
            report["before"] = app.ledger()
            if args.part == "layout":
                scene, jobs = delivered_routes(app)
            if args.part in ("wires", "focus"):
                scene, jobs = delivered_routes(app, ("shot_audit",))
            with browser(app, folder/"editor", report, args.out) as page:
                if args.part in ("editor", "all"):
                    blank_editor(app, page, folder, args.out)
                if args.part in ("canvas", "all"):
                    inspect_canvas(app, page, args.out)
                if args.part in ("review", "all"):
                    review_controls(app, page, args.out)
                if args.part == "layout":
                    canvas_interactions(app, page, args.out, scene, jobs)
                if args.part == "wires":
                    inspect_wires(app, page, args.out, scene, jobs)
                if args.part == "focus":
                    from p07_scene_focus import inspect_focus
                    inspect_focus(app, page, args.out, scene, jobs, shot)
                if args.part == "numeric":
                    numeric_roundtrip(app, page, folder, args.out)
            report["after"] = app.ledger()
            require(report["after"]["external_actions"] == 0 and report["source"] == manifest(),
                    "outside action or changed implementation")
            require(all(c["ok"] for c in report["cases"].values()), "case failed, see report")
            report["status"] = "pass"
        except BaseException as err:
            report.update(error=type(err).__name__, code=getattr(err, "code", None))
            raise
        finally:
            try:
                app.stop()
            finally:
                report.update(seconds=round(time.monotonic()-start, 3),
                              stopped=all(s.get("stopped") for s in report["services"]))
                if args.out:
                    write(args.out/"records.json", report)
    print(json.dumps(dict(status=report["status"], seconds=report["seconds"],
                          cases=len(report["cases"]), stopped=report["stopped"])))


if __name__ == "__main__":
    main()
