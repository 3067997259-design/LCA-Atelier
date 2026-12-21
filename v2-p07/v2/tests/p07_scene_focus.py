"""Physical mouse and keyboard cases for p07_scene_workbench.py --part focus."""
import time

from p07_scene_crosscheck import check
from p07_sequence_acceptance import digest, require, sha, visit
from p07_ui import click, close


STATE = """async () => {
 await document.fonts.ready;
 await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
 const find=s=>document.querySelector(s), box=el=>el.getBoundingClientRect();
 const active=s=>!!find(s)?.getClientRects().length;
 const rects=s=>Array.from(document.querySelectorAll(s)).filter(el=>box(el).width);
 const blocks=rects('#rail,#map,#inspector,#zoomTools,#promptBox,#zoomHint');
 const shown=box(find('#surface'));
 const used=n=>blocks.filter(el=>{
   const b=box(el);
   return Math.min(n.right,b.right)-Math.max(n.left,b.left)>1 &&
     Math.min(n.bottom,b.bottom)-Math.max(n.top,b.top)>1;
 }).map(el=>el.id);
 const visible=n=>n.left+1>=shown.left && n.top+1>=shown.top &&
             n.right<=shown.right+1 && n.bottom<=shown.bottom+1 && !used(n).length;
 const cards=rects('#nodes article[data-node]');
 const controls=blocks.flatMap((el,i)=>used(box(el)).filter(id=>blocks.findIndex(b=>b.id===id)>i)
    .map(id=>[el.id,id]));
 const fit=find('#zoomTools [data-act=fit]'), button=box(fit);
 const hit=document.elementFromPoint(button.x+button.width/2,button.y+button.height/2);
 const selected=find('#nodes article.chosen');
 const b=selected && box(selected);
 const x=shown.left+74, y=shown.top+36;
 const right=shown.right-32-(active('#inspector')?find('#inspector').offsetWidth+16:0);
 const bottom=shown.bottom-(find('#promptBox')?.offsetHeight||56)-34;
 return {scale:parseInt(find('#zoomTools .ratio').textContent), hint:active('#zoomHint'),
         inspector:active('#inspector'), palette:active('#popover .palette'),
         viewer:active('#modal[open] .full-art'), input:document.activeElement?.id,
         count:cards.length, fullyVisible:cards.filter(el=>visible(box(el))).length,
         controls, fitClickable:hit?.closest('[data-act=fit]')===fit,
         failed:cards.filter(el=>!visible(box(el))).map(el=>[el.dataset.node,used(box(el))]),
         chosen:selected?.dataset.node||null,
         centerError:b?[+(b.x+b.width/2-(x+right)/2).toFixed(1),
                        +(b.y+b.height/2-(y+bottom)/2).toFixed(1)]:null,
         chosenVisible:!!b&&visible(b),
         eligible:document.querySelectorAll('#nodes .port.eligible').length};
}"""


TEXT_COVERAGE = """() => {
 const visible=e=>{const s=getComputedStyle(e);return s.display!=='none' &&
       s.visibility==='visible' && Number(s.opacity)>.2 && e.getClientRects().length>0};
 const result=[];
 for(const node of document.querySelectorAll('#nodes article[data-node]')){
   const body=node.querySelector('.node-body');
   if(!body) continue;
   const frame=body.getBoundingClientRect();
   for(const tag of node.querySelectorAll('.port-tag')){
     if(!visible(tag)||!visible(tag.parentElement))continue;
     const box=tag.getBoundingClientRect(), rects=[];
     const walker=document.createTreeWalker(body,NodeFilter.SHOW_TEXT);
     const range=document.createRange();
     while(walker.nextNode()){
       const t=walker.currentNode;
       if(!t.data.trim()||!visible(t.parentElement))continue;
       const parent=t.parentElement.getBoundingClientRect();
       for(let j=0;j<t.length;j++){
         if(!t.data[j].trim())continue;
         range.setStart(t,j);range.setEnd(t,j+1);
         const b=range.getBoundingClientRect();
         const w=Math.min(b.right,box.right,parent.right,frame.right)-
              Math.max(b.left,box.left,parent.left,frame.left);
         const h=Math.min(b.bottom,box.bottom,parent.bottom,frame.bottom)-
              Math.max(b.top,box.top,parent.top,frame.top);
         if(w>b.width*.2 && h>b.height*.25)rects.push([w,h]);
       }
     }
     if(rects.length)result.push({id:node.dataset.node,kind:node.dataset.type,
       label:tag.textContent.trim(),glyphs:rects.length});
   }
 }
 return result;
}"""


def inspect_focus(app, page, out, scene, jobs, shot):
    flow = "shot_audit"
    old = visit(app.home, "/api/flows/" + flow)
    ledger = app.ledger()
    job = jobs[flow]
    blob, _ = visit(app.home, "/api/runs/" + job + "/image")
    page.set_viewport_size(dict(width=1366, height=768))
    page.locator("[data-tab=scenes]").click()
    click(page, "open", scene["id"])
    page.locator("#sc-flow").select_option(flow)
    click(page, "canvas")
    output = page.locator("#nodes article.Output")
    photo = output.locator('[data-act=view][data-job="'+job+'"] img')
    photo.wait_for()
    photo.evaluate("p => p.decode()")

    def state(*, settled=False):
        if settled:
            # The dock and minimap each slide for 180 ms following inspector changes.
            page.wait_for_timeout(230)
        return page.evaluate(STATE)

    def reset():
        if page.locator("dialog[open]").count():
            close(page)
        for _ in range(2):
            page.keyboard.press("Escape")
        page.locator('#zoomTools [data-act=fit]').click()
        return state(settled=True)

    def point(target, expected):
        # Use viewport coordinates, never simulated clicks on detached DOM nodes.
        rect = target.bounding_box()
        x, y = round(rect["x"]+rect["width"]/2), round(rect["y"]+rect["height"]/2)
        require(page.evaluate("([x,y,s])=>!!document.elementFromPoint(x,y)?.closest(s)",
                              [x, y, expected]), f"unreachable {expected}")
        return x, y

    def focused(after, node):
        return (after["scale"] >= 85 and not after["hint"] and after["inspector"]
                and not after["palette"] and after["chosen"] == node and after["chosenVisible"]
                and max(map(abs, after["centerError"])) < 3)

    def overview(after):
        return after["hint"] and after["scale"] < 60 and after["count"] == after["fullyVisible"]

    first = reset()
    shot(page, out, "focus-fit")
    check(app.report, "focus_fit", overview(first), state=first)
    report = app.report["cardReadability"] = dict(overview=page.evaluate(TEXT_COVERAGE))
    cards = page.locator("#nodes article[data-node]").evaluate_all(
        """items=>items.map(n=>({
          id:n.dataset.node,kind:n.dataset.type,x:n.getBoundingClientRect().left
        })).sort((a,b)=>a.x-b.x)""")
    center = next(n for n in cards if n["kind"] == "BlindAnonymize")
    right = page.locator('#nodes article[data-node="'+cards[-1]["id"]+'"] header strong')
    for role, target in (("left", cards[0]), ("middle", center), ("right", cards[-1])):
        reset()
        node = target["id"]
        parent = page.locator('#nodes article[data-node="'+node+'"]')
        x, y = point(parent.locator("header strong"), ".node-head")
        page.mouse.dblclick(x, y, delay=60 if role == "right" else 0)
        after = state(settled=True)
        if role in ("middle", "right") or not focused(after, node):
            shot(page, out, "focus-"+role)
        check(app.report, "focus_"+role, focused(after, node), expected=node, before=[x, y], state=after)
        page.keyboard.press("f")
        returned = state(settled=True)
        if role == "middle":
            shot(page, out, "focus-return")
        check(app.report, "focus_return_"+role, overview(returned), state=returned)
    reset()
    card = page.locator('#nodes article[data-node="'+center["id"]+'"]')
    page.mouse.click(*point(card.locator("header strong"), ".node-head"))
    page.locator("#inspector").wait_for(timeout=1800)
    single = state()
    check(app.report, "single_select", single["inspector"] and single["scale"] == first["scale"]
          and single["chosen"] == center["id"], state=single)
    page.locator("#inspector [data-act=focus-card]").click()
    zoom = state(settled=True)
    check(app.report, "panel_focus", focused(zoom, center["id"]), state=zoom)
    page.mouse.move(460, 175)
    report["focused"] = page.evaluate(TEXT_COVERAGE)
    check(app.report, "text_readable", not report["focused"] and not report["overview"],
          collisions=report["focused"])
    target = page.locator("#nodes article.VisionJudge .port.inputs").first
    tag = target.locator(".port-tag")
    hidden = not tag.is_visible()
    page.mouse.move(*point(target, ".port"))
    shown = tag.is_visible()
    page.mouse.move(460, 175)
    check(app.report, "hover_label", hidden and shown and not tag.is_visible(), text=tag.text_content())
    page.keyboard.press("f")
    back = state(settled=True)
    check(app.report, "panel_return", overview(back), state=back)
    reset()
    started = time.perf_counter()
    page.mouse.click(*point(right, ".node-head"))
    early = state()
    page.locator("#inspector").wait_for(timeout=1800)
    elapsed = round((time.perf_counter()-started)*1000)
    late = state()
    check(app.report, "right_single", not early["inspector"] and late["inspector"] and
          late["chosen"] == cards[-1]["id"] and late["scale"] == first["scale"]
          and late["chosenVisible"], ms=elapsed, state=late)
    reset()
    page.mouse.click(*point(right, ".node-head"))
    page.keyboard.press("Escape")
    # Wait beyond the one-shot inspector timer to rule out a stale delayed opening.
    page.wait_for_timeout(430)
    cancelled = state()
    check(app.report, "right_escape", not cancelled["inspector"] and cancelled["chosen"] is None,
          state=cancelled)

    # Navigate using the Tab key and inspect an actual keyboard focus ring.
    reset()
    page.mouse.click(*point(card.locator("header strong"), ".node-head"))
    page.locator("#inspector").wait_for(timeout=1800)
    page.locator("#inspector [data-act=focus-card]").click()
    page.mouse.move(460, 175)
    keyboard = None
    for i in range(24):
        page.keyboard.press("Tab")
        label = page.locator("#nodes .port:focus-visible .port-tag")
        if label.count():
            state()
            def observed():
                return label.evaluate("""el => {
                  const b=el.getBoundingClientRect(), s=document.querySelector('#surface');
                  const space=s.getBoundingClientRect(), panel=document.querySelector('#inspector');
                  const limit=panel.hidden?space.right:panel.getBoundingClientRect().left;
                  return {x:b.x, y:b.y, scroll:[s.scrollLeft,s.scrollTop],
                          onScreen:b.left>=space.left&&b.right<=limit&&b.top>=space.top&&
                                   b.bottom<=space.bottom&&getComputedStyle(el).visibility==='visible'};
                }""")
            keyboard = dict(text=label.text_content(), visible=label.is_visible(), presses=i+1,
                            atZoom=observed())
            page.keyboard.press("f")
            state()
            keyboard["atFit"] = observed()
            break
    check(app.report, "keyboard_label", keyboard and keyboard["visible"] and
          keyboard["atZoom"]["onScreen"] and keyboard["atFit"]["onScreen"], observed=keyboard)

    # A port is not card chrome. A fast double press should only start a wire.
    reset()
    page.mouse.dblclick(*point(card.locator(".port.outputs").first, ".port"))
    port = state()
    options = page.locator("#nodes .port.eligible .port-tag")
    shown = [str(n.text_content()) for n in options.all() if n.is_visible()]
    check(app.report, "port_isolated", port["eligible"] > 0 and len(shown) > 0 and not port["inspector"]
          and not port["palette"] and port["scale"] == first["scale"], state=port, shown=shown)
    reset()
    page.mouse.dblclick(*point(card.locator("[data-act=inspect]"), "[data-act=inspect]"))
    inspect = state()
    check(app.report, "button_isolated", inspect["inspector"] and inspect["scale"] == first["scale"]
          and not inspect["palette"] and inspect["chosen"] == center["id"], state=inspect)
    reset()
    page.mouse.dblclick(*point(photo, "[data-act=view]"))
    page.locator("#modal[open] .full-art img").wait_for()
    preview = state()
    check(app.report, "photo_isolated", preview["viewer"] and preview["scale"] == first["scale"]
          and not preview["inspector"] and not preview["palette"], state=preview)
    close(page)
    reset()
    downloads = []
    page.on("download", lambda item: downloads.append(item))
    button = output.locator("[data-act=download]")
    with page.expect_download() as dl:
        page.mouse.dblclick(*point(button, "[data-act=download]"))
    saved = dl.value.path().read_bytes()
    retrieved = state()
    check(app.report, "download_isolated", sha(saved) == sha(blob) and not retrieved["viewer"]
          and retrieved["scale"] == first["scale"] and not retrieved["inspector"]
          and not retrieved["palette"], state=retrieved, expected=sha(blob), actual=sha(saved))
    reset()
    x, y = 185, 156
    unused = page.evaluate("([x,y]) => !document.elementFromPoint(x,y)?.closest('button,[data-node],[data-edge]')",
                           [x, y])
    require(unused, "unexpected item in blank area")
    page.mouse.dblclick(x, y)
    page.locator("#popover .palette #find").wait_for()
    page.keyboard.press("f")
    blank = state()
    check(app.report, "blank_isolated", blank["palette"] and blank["scale"] == first["scale"]
          and not blank["inspector"] and page.locator("#find").input_value() == "f", state=blank)
    page.keyboard.press("Escape")
    windows = {}
    for width, height in ((1920, 1080), (1280, 720), (1152, 720), (1024, 768)):
        page.set_viewport_size(dict(width=width, height=height))
        expanded = reset()
        page.mouse.dblclick(*point(right, ".node-head"))
        focused_out = state(settled=True)
        if not focused_out["fitClickable"]:
            shot(page, out, "focus-button-"+str(width))
        page.keyboard.press("f")
        returned = state(settled=True)
        windows[str(width)] = dict(full=overview(expanded), focused=focused(focused_out, cards[-1]["id"]),
                                   returned=overview(returned), openScale=expanded["scale"],
                                   returnScale=returned["scale"], clipped=returned["failed"],
                                   focusControls=focused_out["controls"], returnControls=returned["controls"],
                                   focusFit=focused_out["fitClickable"], returnFit=returned["fitClickable"])
        if width == 1024 or not overview(returned):
            shot(page, out, "focus-return-"+str(width))
    report["windows"] = windows
    check(app.report, "desktop_focus", all(windows[str(width)][which] for width in (1920, 1280)
                                          for which in ("full", "focused", "returned")), windows=windows)
    check(app.report, "narrow_focus", all(windows[str(width)][which] for width in (1152, 1024)
                                         for which in ("full", "focused", "returned")), windows=windows)
    check(app.report, "fit_accessible", all(
        row["focusFit"] and row["returnFit"] and not row["focusControls"] and not row["returnControls"]
        for row in windows.values()))
    final = visit(app.home, "/api/flows/" + flow)
    check(app.report, "download_once", len(downloads) == 1, count=len(downloads))
    check(app.report, "focus_no_writes", ledger == app.ledger() and digest(old) == digest(final)
          and app.post("get", dict(id=scene["id"]))["digest"] == scene["digest"],
          doubleClickDownloads=len(downloads))
