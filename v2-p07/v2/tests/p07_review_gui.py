"""B2. Chromium interactions over a fresh loopback account with a synthetic HTTPS judge panel."""
from __future__ import annotations

from pathlib import Path
import time

from model_fixture import process_record
from p07_review_assert import artifact, digest, fingerprint, reconcile, resized
from p07_review_history import history, isolate, old_history, originals
from p07_ui import browser, close, snap, submit, version


def verify_canvas(page,lab):
    """Use actual card and port rectangles, then zoom around the two-stage author brief."""
    page.locator("[data-tab=canvas]").first.click()
    page.locator("#nodes [data-node]").first.wait_for()
    if not page.locator('#nodes [data-node=draft_brief]').count():
        page.locator("#flowsBtn").click()
        page.locator('[data-act=switch][data-id="'+lab.doc["id"]+'"]').click()
    card=page.locator('#nodes [data-node=draft_brief]')
    card.wait_for()
    page.wait_for_function("document.querySelectorAll('#nodes article[data-node]').length===26")
    page.wait_for_timeout(280)
    overview=page.evaluate("""()=>{
      const cards=[...document.querySelectorAll('#nodes article[data-node]')];
      const overlap=[],blocked=[],offscreen=[];
      let ports=0;
      for(const [i,c] of cards.entries()){
        const box=c.getBoundingClientRect();
        for(const q of cards.slice(i+1)){
          const b=q.getBoundingClientRect();
          if(Math.min(b.right,box.right)>Math.max(b.left,box.left)
             &&Math.min(b.bottom,box.bottom)>Math.max(b.top,box.top)) overlap.push([c.dataset.node,q.dataset.node]);
        }
        for(const p of c.querySelectorAll('button.port')){
          const r=p.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
          const id=c.dataset.node+'.'+p.dataset.handle;
          ports++;
          if(x<0||x>=innerWidth||y<0||y>=innerHeight)offscreen.push(id);
          else{
            const hit=document.elementFromPoint(x,y);
            if(hit?.closest('button.port')!==p)blocked.push([id,hit?.tagName,hit?.closest('[data-node]')?.dataset.node]);
          }
        }
      }
      return {cards:cards.length,ports,overlap,blocked,offscreen};
    }""")
    point=card.bounding_box()
    page.mouse.move(point["x"]+point["width"]/2,point["y"]+point["height"]/2)
    for _ in range(6):
        page.mouse.wheel(0,-150)
        page.wait_for_timeout(50)
    page.wait_for_timeout(160)
    overview["zoomedPorts"]=card.locator("button.port").evaluate_all("""ports=>ports.map(p=>{
        const b=p.getBoundingClientRect(), el=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        return {key:p.dataset.handle,hit:el?.closest('button.port')===p};
      })""")
    rendered=card.locator(".quotation").inner_text()
    overview["brief"]={"completed":"已完成" in card.locator(".node-foot").inner_text(),
                       "author":lab.body["request"] in rendered,"director":"合成导演布局" in rendered,
                       "valueHash":digest(rendered.encode())}
    snap(page,lab.out,"A1-author-brief")
    lab.event("A1-layout",**overview)
    assert not (overview["overlap"] or overview["blocked"] or overview["offscreen"]),overview
    assert {p["key"] for p in overview["zoomedPorts"] if p["hit"]}=={"in1","in2","text"}
    assert all(overview["brief"].values())
    assert not lab.rows()
    return overview


def gui(lab, baseline):
    primary, ordinary = history(lab, baseline, setup_only=True)
    checkpoint = fingerprint(originals(ordinary))
    main = primary["reviewBatches"][0]["candidates"][0]
    fallback = primary["reviewBatches"][2]["candidates"][0]
    assert not lab.rows()
    report = {"version":version(), "testedBy":"本轮自动化代理", "oldRun":ordinary["id"],
              "historySnapshot":checkpoint, "cases":[], "browserExited":False}
    lab.url = f"http://127.0.0.1:{lab.port}"
    entry = lab.home/"launch"/lab.api("launch",{})["entry"]
    lab.info = {"entry":str(entry)}
    assert entry.is_file() and entry.parent.resolve() == lab.home/"launch"
    pid = None
    def save():
        lab.save("gui.json",report)

    def capture(page,label):
        if not lab.out.name.startswith("guiCheck") or label in {"B2-two-estimate","B2-weights-result"}:
            snap(page,lab.out,label)

    try:
        with browser(lab,lab.temp/"author-profile",report,lab.out,1366,768) as p:
            p.set_default_timeout(45000)
            cdp = p.context.browser.new_browser_cdp_session()
            processes = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
            cdp.detach()
            pid = next(r["id"] for r in processes if r["type"] == "browser")
            opened = process_record(pid)
            assert opened["alive"]
            report["browserProcess"] = opened
            save()
            report["layout"]=verify_canvas(p,lab)
            save()
            p.locator("[data-tab=history]").click()
            p.locator("#runRows .selected").first.wait_for()

            def select(run):
                row = p.locator('#runRows [data-job="'+run["id"]+'"]')
                if "selected" not in (row.get_attribute("class") or "").split():
                    row.click()
                p.locator('#runRows .selected[data-job="'+run["id"]+'"]').wait_for()
                b = run["reviewBatches"][0]
                p.locator('#detail .proof-batch code[title="'+b["batchId"]+'"]').first.wait_for()
                assert len(run["reviewBatches"]) == p.locator("#detail .proof-batch").count()
                assert "NaNs" not in p.locator("#detail").inner_text()

            def decoded(scope, count):
                p.wait_for_function("""({scope,count})=>{
                    const images = Array.from(document.querySelectorAll(scope));
                    return images.length===count && images.every(img =>
                      img.complete && img.naturalWidth>0 && img.naturalHeight>0);
                }""", arg=dict(scope=scope,count=count))

            select(primary)
            film = p.locator("#detail .proof-film img")
            assert film.count() == 5
            decoded("#detail .proof-film img", 5)
            old_face = lab.materials["qing-face"]["image"]["sha256"]
            expected_path = "/api/runs/"+primary["id"]+"/artifacts/"+old_face
            ref_tag = '#detail .ref-list img[data-src="'+expected_path+'"]'
            old_refs = p.locator(ref_tag)
            old_refs.first.wait_for(state="attached")
            decoded(ref_tag, old_refs.count())
            report["pinnedReference"] = dict(path=expected_path, decoded=True, count=old_refs.count())
            p.locator("[data-act=proof-compare]").click()
            side = p.locator(".proof-choose")
            report["defaultPair"] = [side.nth(i).input_value() for i in range(2)]
            for i, (index, cand) in enumerate((("1",main),("4",fallback))):
                side.nth(i).select_option(index)
                decoded(".proof-lens img",2)
                assert cand["sha256"][:18] in p.locator(".proof-pair").inner_text()
            p.locator("#proof-scale").focus()
            p.keyboard.press("ArrowRight")
            assert p.locator("#proof-scale-label").inner_text() == "125%"
            capture(p,"B2-pair")
            report["compared"] = [main["sha256"],fallback["sha256"]]
            close(p)
            assert not lab.rows()
            lab.event("B2-pair",images=film.count(),left=main["sha256"],right=fallback["sha256"],receipts=0)

            def evaluate(source, label, *, models=(), reject=False, cancel=False):
                select(source)
                isolate(lab,label,"reject" if reject else "three")
                b = source["reviewBatches"][0]
                c = b["candidates"]
                assert len(c)==3
                mode = "review" if models else "aggregate"
                button = p.locator("#detail .proof-batch").first.locator("[data-act=proof-"+mode+"]")
                button.wait_for(state="visible")
                if label == "B2-two":
                    button.evaluate("el=>el.scrollIntoView({block:'center'})")
                    capture(p,"B2-origins")
                button.click()
                if models:
                    pick = p.locator("#modal input[name=candidate]")
                    assert pick.count()==len(c)
                    assert all(pick.nth(i).is_checked() and pick.nth(i).input_value()==v.get("selectionId",v["id"])
                               for i,v in enumerate(c))
                    p.locator("#modal select[name=profile]").select_option("external")
                    seats = p.locator("#proof-models select[name=seats]")
                    assert seats.count()==3
                    if label=="B2-two":
                        estimates=[]
                        def count_request(req):
                            if req.url.endswith("/api/fork/estimate"):
                                estimates.append(1)
                        p.on("request",count_request)
                        errors=p.locator("#modal .modal-error")
                        report["gaps"]=[]
                        for values in (("",models[1],""),(models[0],"",models[1])):
                            for index, model in enumerate(values):
                                seats.nth(index).select_option(model)
                            assert "连续" in p.locator("#proof-active").inner_text()
                            submit(p)
                            errors.wait_for()
                            assert "连续" in errors.inner_text()
                            assert not estimates and not lab.rows()
                            report["gaps"].append(dict(occupied=[i+1 for i,v in enumerate(values) if v],
                                                       preflights=0,receipts=0))
                        p.remove_listener("request",count_request)
                        seats.nth(2).select_option("")
                        save()
                    for index, model in enumerate(models):
                        seats.nth(index).select_option(model)
                    if label == "B2-two":
                        capture(p,"B2-seats")
                else:
                    p.locator("#recount-rule").select_option("weighted")
                    assert b["seatCount"]==2
                    assert p.locator("#recount-seat3Weight").is_disabled()
                    assert p.locator("#recount-seat3Min").is_disabled()
                    report["unusedSeatDisabled"]=True
                    for n, weight in enumerate((55,30),1):
                        p.locator("#recount-seat"+str(n)+"Weight").fill(str(weight))
                    p.locator("#recount-threshold").fill("100" if reject else "0")
                with p.expect_response(lambda r:r.url.endswith("/api/fork/estimate")) as pending:
                    submit(p)
                plan=pending.value.json()
                p.locator('dialog[open] :text("绘制 0 次")').first.wait_for()
                text = p.locator("dialog[open]").inner_text()
                assert all(v["sha256"][:12] in text for v in c)
                assert not lab.rows()
                if models:
                    assert str(len(models))+" 次外发评审" in text
                    if len(models)==2:
                        assert "plain-critic" in text and "gemini-3.5-flash" in text
                        roles=next(q["seats"] for q in plan["actions"] if q["kind"]=="judge")
                        rules=p.locator("#modal blockquote").all_text_contents()
                        assert len(roles)==len(models) and len(rules)>=len(models)
                        assert len(set(rules[:2]))==2
                        for i,role in enumerate(roles):
                            assert f"席位 {i+1} · {role['model']}" in text
                            assert role["modelRef"]==models[i] and not role["sendRefs"]
                            assert rules[i]==(role["rubric"] or "本席使用默认评分准则")
                        report["confirmedSeats"]=[dict(seat=r["seat"],rubricHash=digest(rules[k].encode()),
                                                       references=r["sendRefs"],model=r["model"]) for k,r in enumerate(roles)]
                else:
                    assert "0 外发" in text and "评审 0 次" in text
                capture(p,label+"-estimate")
                if cancel:
                    close(p)
                    assert not lab.rows()
                    report["cases"].append(dict(case=label,method="取消确认",requests=0,childCreated=False))
                    save()
                    return
                submit(p)
                p.locator("dialog[open]").wait_for(state="hidden")
                p.locator('#detail [data-act=history-open][data-job="'+source["id"]+'"]').first.wait_for(timeout=60000)
                p.locator("#detail .proof-batch").first.wait_for(timeout=60000)
                cid = p.locator("#runRows .selected").get_attribute("data-job")
                assert cid and cid != source["id"]
                run = lab.cli("atelier.py","run","show",cid)
                assert run["parent"] == source["id"] and run["mode"] == mode and run["counts"]["draws"] == 0
                assert run["state"] == ("rejected" if reject else "delivered"), run.get("error")
                new = run["reviewBatches"][0]
                assert new["candidates"] == c
                assert new["accepted"] != reject
                assert (new["ticketsHash"] == b["ticketsHash"]) == (not models)
                evidence = reconcile(lab,run,label)
                rows = lab.rows()
                assert len(rows) == len(run["actions"]) == run["counts"]["judges"] == len(models)
                if label=="B2-two":
                    assert [r["rubricHash"] for r in rows]==[r["rubricHash"] for r in report["confirmedSeats"]]
                    report["rubricReceiptsMatch"]=True
                if models:
                    for row in rows:
                        assert row["kind"]=="judge" and not row["hasCritique"] and not row["hasRequest"]
                        expected = [digest(resized(artifact(lab,ordinary,m["sha256"]),1024)) for m in new["mapping"]]
                        assert expected == [im["sha256"] for im in row["images"]]
                else:
                    assert new["rule"] == "weighted" and new["settings"]["seat1Weight"] == 55
                assert p.locator("#detail .proof-item").count()==3
                assert "NaNs" not in p.locator("#detail").inner_text()
                if reject:
                    assert not p.locator(".history-art").count()
                p.locator("#detail .proof-item").first.evaluate("el=>el.scrollIntoView({block:'center'})")
                capture(p,label+"-result")
                old_history(lab,ordinary)
                assert checkpoint == fingerprint(originals(lab.api("runs/"+ordinary["id"])))
                lab.save(label+".json",dict(evidence,result="通过",method="GUI",sourceDigest=checkpoint))
                report["cases"].append(dict(case=label,source=source["id"],child=cid,
                                          candidateHashes=[x["sha256"] for x in c],
                                          receipts=len(rows),counts=run["counts"],state=run["state"]))
                lab.event(label, run=cid, stage=mode, receipts=len(rows), state=run["state"])
                save()
                return lab.api("runs/"+cid)

            count = lab.api("runs")["total"]
            evaluate(ordinary,"B2-cancel",models=["blueText","greenText"],cancel=True)
            assert count == lab.api("runs")["total"]
            voted = evaluate(ordinary,"B2-two",models=["blueText","greenText"])
            rejected = evaluate(voted,"B2-weights",reject=True)
            refused = evaluate(ordinary,"B2-all-reject",models=["blueText"],reject=True)
            evaluate(refused,"B2-new-review",models=["greenText"])
            old_history(lab,rejected)
            old_history(lab,refused)
            assert not report["sessions"][-1]["http"]
            report["passed"] = True
            save()
    finally:
        if pid is not None:
            until = time.monotonic()+10
            while True:
                after = process_record(pid)
                if not after or after["ticks"] != opened["ticks"] or not after["alive"]:
                    report["browserExited"] = True
                    break
                if time.monotonic() > until:
                    break
                time.sleep(0.15)
        save()
    assert report["browserExited"] and report.get("passed")
