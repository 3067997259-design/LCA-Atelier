"""P07. Negative and positive recipient, reference and generated-original checks on fresh data."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import re
import secrets

from p07_review_assert import artifact, digest, fingerprint, reconcile, resized
from p07_review_baseline import graph
from p07_review_faults import clone, data, judge, permit
from p07_review_history import old_history, originals
from p07_review_lab import raster


@contextmanager
def withhold(lab, action):
    """One received synthetic original is temporarily unavailable. Restore it before continuing."""
    sha = action["original"]
    assert re.fullmatch(r"[0-9a-f]{64}", sha)
    source = lab.home / "originals" / sha[:2] / (sha+".bin")
    held = lab.temp / ("missing-"+secrets.token_hex(8)+".bin")
    assert source.resolve() == source and source.is_relative_to(lab.temp) and source.is_file()
    assert held.resolve() == held and not held.exists()
    assert digest(source.read_bytes()) == sha
    source.rename(held)
    try:
        yield
    finally:
        assert not source.exists()
        held.rename(source)
        assert digest(source.read_bytes()) == sha


def input_graph(lab, *, fixed=None):
    node = graph.node
    nodes = [node("Request", "request")]
    if fixed:
        nodes += [node("Generate","paint", pinnedAction=fixed["id"], pinnedHash=fixed["image"]["sha256"])]
        wires = [("request","text","paint","text"), ("paint","image","one","first")]
    else:
        mats = [lab.materials[k] for k in ("qing-actor","qing-face")]
        sel = ",".join(f"{m['id']}@{m['version']}:{m['purpose']}" for m in mats)
        nodes += [node("Materials", "source", selection=sel, emitRefs=True),
                  node("ImageGrid", "board", sourceMode="refs",cellMaxSide=256),
                  node("Tone", "blueprint", effect="sea"), node("ImageCrop", "detail",presetBox="upper_half")]
        wires = [("request","text","source","text"), ("source","refs","board","refs"),
                 ("board","image","blueprint","image"), ("blueprint","image","detail","image"),
                 ("detail","image","one","first")]
    nodes += [node("Pair","one", count=1), node("BlindAnonymize","opaque"),
              node("VisionJudge","proof", judgeMode="model",requireAllSeats=True,model="blueText",
                   model2="greenText",minimumSeats=2,usePrompt=False,useRefs=False),
              node("VisionAggregate","choice", threshold=70),node("Output","out",reviewed=True)]
    wires += [("one","batch","opaque","batch"), ("opaque","batch","proof","batch"),
              ("proof","ballots","choice","ballots"), ("choice","image","out","image")]
    return dict(nodes=nodes,edges=[graph.edge("e"+str(i),*line) for i,line in enumerate(wires)])


def install(lab, graph_doc, name):
    doc = lab.api("new", dict(name=name, id=name, graph=graph_doc))
    return dict(flow=doc["id"],rev=doc["rev"],request="匿名核对 "+secrets.token_hex(5))


def reevaluate(run, *models):
    batch = run["reviewBatches"][-1]
    return dict(id=run["id"], mode="review",batchNode=batch["id"],batchId=batch["batchId"],models=list(models))


def seats(lab):
    lab.case("G1-models","main")
    rejected = {}
    for i,(n,field,model) in enumerate((("jury","model2","greenEdit"),("repair_gate","rejudgeModel","blueEdit"),
                                         ("fb_jury","model","blueEdit"))):
        g = deepcopy(lab.doc["graph"])
        data(g,n)[field] = model
        bad = clone(lab,"cap"+str(i),g)
        rejected[n] = [lab.deny("estimate",bad,"capability"),
                       lab.deny("plan",dict(flow=bad["flow"],rev=bad["rev"]),"capability")]
    assert not lab.rows()
    lab.event("G1-models",denied=rejected,receipts=0)


def fixed_input(lab, trial):
    lab.case("G1-originals","main")
    first, last = [a for a in trial["actions"] if a["kind"] == "edit"][::4]
    params = install(lab,input_graph(lab,fixed=first),"pinned")
    publish = dict(flow=trial["flow"],rev=trial["rev"],scopeApproval=lab.scope,probeRun=trial["id"])
    checks = {}
    with withhold(lab,first):
        checks["pinnedEstimate"] = lab.deny("estimate",params,"file_missing")
        checks["nonFinalOriginalPlan"] = lab.deny("plan",publish,"file_missing")
    with withhold(lab,last):
        fresh = reevaluate(trial,"blueText")
        checks["finalOriginalReview"] = lab.deny("fork/estimate",fresh,"file_missing")
        checks["finalOriginalPlan"] = lab.deny("plan",publish,"file_missing")
    assert not lab.rows() and lab.api("plan",publish)["canPublish"]
    lab.event("G1-originals",denied=checks,receipts=0,restored=True,
              missingRaw=[first["original"],last["original"]])
    estimate,positive = lab.preview(params)
    assert positive["state"]=="delivered", positive.get("error")
    assert positive["sha256"] == first["image"]["sha256"]
    assert estimate["count"] == len(lab.rows()) == 2 and estimate["images"] == positive["counts"]["draws"] == 0
    pinned = next(s["outputs"]["image"] for s in positive["trace"] if s["id"] == "paint")
    assert pinned["original"] == first["original"] and pinned["raw_size"] == first["raw_size"]
    proof = reconcile(lab,positive,"G1-pinned",planned=estimate)
    lab.save("G1-pinned.json", dict(proof,raw=pinned["original"],restored=True))
    lab.event("G1-pinned",receipts=2,draws=0,original=pinned["original"],candidate=positive["sha256"])


def old_permissions(lab,trial):
    lab.case("G1-revocation","main")
    fresh = reevaluate(trial,"blueText","greenText")
    publish = dict(flow=trial["flow"],rev=trial["rev"],scopeApproval=lab.scope,probeRun=trial["id"])
    checks = {}
    checks["wrongModel"] = lab.deny("fork/estimate",dict(fresh,models=["blueEdit"]),"capability")
    preview = lab.api("fork/estimate",fresh)
    approved = dict(fresh,approval=preview["approval"],acceptCost="count")
    permit(lab,False)
    checks["secondaryMaterial"] = lab.deny("fork/estimate",fresh,"material_denied")
    checks["secondaryAfterApproval"] = lab.deny("fork",approved,"approval","material_denied")
    permit(lab,True)
    checks["secondaryRegranted"] = lab.deny("fork",approved,"approval")
    checks["trialRevokedAndRegranted"] = lab.deny("plan",publish,"probe")
    approved["approval"] = lab.api("fork/estimate",fresh)["approval"]
    judge(lab,False,conn="green")
    checks["referenceComparison"] = lab.deny("fork/estimate",fresh,"judge_denied")
    checks["afterComparisonRevoked"] = lab.deny("fork",approved,"judge_denied")
    judge(lab,True,conn="green")
    checks["afterComparisonRegranted"] = lab.deny("fork",approved,"approval")
    alternative = dict(fresh,models=["blueText"])
    assert lab.api("fork/estimate",alternative)["count"]==1
    old_history(lab,trial)
    assert not lab.rows()
    lab.event("G1-revocation",receipts=0,denied=checks,oldHash=fingerprint(originals(trial)))


def embedded(lab):
    lab.case("G1-board","main")
    args = install(lab,input_graph(lab),"pixels")
    est = lab.api("estimate",args)
    assert est["count"] == 2 and est["images"] == 0
    action = est["actions"][0]
    supplied = [r["image"]["sha256"] for r in action["pixelSources"]]
    assert supplied == [lab.materials[k]["image"]["sha256"] for k in ("qing-actor","qing-face")]
    assert not action["useRefs"]
    checks = {}
    approved = dict(args, approval=est["approval"],acceptCost="count")
    judge(lab,False,conn="green")
    checks["recipientRefusal"] = lab.deny("estimate",args,"judge_denied")
    judge(lab,True,conn="green")
    checks["changedRecipient"] = lab.deny("preview",approved,"approval")
    approved["approval"] = lab.api("estimate",args)["approval"]
    permit(lab,False)
    checks["materialDenied"] = lab.deny("estimate",args,"material_denied")
    checks["revokedAfterEstimate"] = lab.deny("preview",approved,"approval","material_denied")
    permit(lab,True)
    checks["regrantedAfterEstimate"] = lab.deny("preview",approved,"approval")
    assert not lab.rows()
    lab.event("G1-board-denied",receipts=0,denied=checks,embeddedMaterials=supplied)
    est,run = lab.preview(args)
    assert run["state"] == "delivered", run.get("error")
    proof = reconcile(lab,run,"G1-board",planned=est)
    candidate = run["sha256"]
    pixels = digest(resized(artifact(lab,run,candidate),1024))
    assert len(lab.rows())==2 and all([img["sha256"] for img in r["images"]]==[pixels] for r in lab.rows())
    assert all(a["request"]["refCount"]==0 for a in run["actions"])
    lab.save("G1-board.json",dict(proof,embeddedMaterials=supplied,candidate=candidate,submitted=pixels))
    lab.event("G1-board",receipts=2,embeddedMaterials=supplied,candidate=candidate,submitted=pixels)
    lab.case("G1-board-history","main")
    fork = reevaluate(run,"greenText")
    preflight = lab.api("fork/estimate",fork)
    assert [v["image"]["sha256"] for v in preflight["actions"][0]["pixelSources"]]==supplied
    permit(lab,False)
    blocked = lab.deny("fork/estimate",fork,"material_denied")
    permit(lab,True)
    assert not lab.rows()
    fresh = lab.api("fork/estimate",fork)
    child = lab.wait(lab.api("fork",dict(fork,acceptCost="count",approval=fresh["approval"])),"delivered")
    evidence = reconcile(lab,child,"G1-board-history",planned=fresh)
    assert len(lab.rows())==1 and child["sha256"] == candidate and child["counts"]["draws"]==0
    assert [im["sha256"] for im in lab.rows()[0]["images"]] == [pixels]
    old_history(lab,run)
    lab.save("G1-board-history.json",dict(evidence,embeddedMaterials=supplied,blocked=blocked))
    lab.event("G1-board-history",receipts=1,draws=0,blocked=blocked,submitted=pixels)


def valve(lab):
    lab.case("A06-lower","main")
    est = lab.api("estimate",lab.args)
    assert est["count"]==11
    original = lab.api("preferences")["safetyValve"]["maxRunActions"]
    assert original >= est["count"]
    n = est["count"]-1
    after = lab.api("preferences",dict(safetyValve=dict(maxRunActions=n)))
    assert after["safetyValve"]["maxRunActions"] == n
    reason = lab.deny("preview",dict(lab.args,approval=est["approval"],acceptCost="count",
                                      acceptOutput="variable"),"limits")
    assert not lab.rows()
    lab.event("A06-lower",required=est["count"],before=original,loweredTo=n,refusal=reason,receipts=0)


def permissions(lab,baseline):
    seats(lab)
    _, trial = baseline(lab)
    fixed_input(lab,trial)
    old_permissions(lab,trial)
    embedded(lab)
    valve(lab)


def boxed(lab):
    """Save an editable end-to-end version, wrap the real external final check, exercise route changes."""
    lab.case("A1-import","fallback")
    clean = graph.template("scene-reviewed-studio")
    assert not any(n["data"].get(k) for n in clean["nodes"] for k in
                   ("model","model2","model3","preset","rejudgeModel","pinnedAction","pinnedHash"))
    imported = clone(lab,"imported",clean)
    denied = lab.deny("estimate",imported,"review_path","no_binding")
    assert not lab.rows()
    configured = deepcopy(lab.doc["graph"])
    cfg = data(configured,"fb_refine_brief")
    marker = secrets.token_hex(7)
    cfg["template"] += "\n本轮锁定 "+marker
    doc = lab.api("save",dict(flow=imported["flow"],rev=imported["rev"],name="受审路线 · 从空白导入",
                              graph=configured))
    params = dict(flow=doc["id"],rev=doc["rev"])
    selected = ["fb_draft_brief","fallback_draft","fb_refine_brief","fallback_refine",
                "fb_candidates","fb_anonymize","fb_jury","fb_verdict"]
    before = lab.api("estimate",dict(params,sceneBody=lab.body))
    wrapped = lab.api("module/encapsulate",dict(params,moduleId="publishedReview",nodeId="finish",
                      name="兜底精修与末审",selectedIds=selected,lockRev=True,saveFlow=True))
    updated = wrapped["flow"]
    revised = dict(flow=updated["id"],rev=updated["rev"],sceneBody=lab.body)
    assert updated["rev"] == doc["rev"]+1
    assert data(updated["graph"],"finish")["moduleRev"] == wrapped["module"]["rev"]
    reason = lab.deny("preview",dict(revised,approval=before["approval"],acceptCost="count",
                                     acceptOutput="variable"),"approval")
    assert not lab.rows()
    lab.event("A1-import",unbound=denied,stale=reason,receipts=0,revision=updated["rev"],
              wrapped=selected,module=wrapped["module"]["id"],oldCount=before["count"])
    est, run = lab.preview(revised)
    assert run["state"]=="delivered", (run.get("error"),run.get("errorNode"))
    proof = reconcile(lab,run,"A1-wrapped",planned=est)
    assert len(lab.rows()) == before["count"] == est["count"] == 11 and est["images"] == 5
    assert [a["conditional"] for a in est["reservations"]] == [False]*6+[True]*5
    assert [b["stage"] for b in run["reviewBatches"]] == ["main","repair","fallback"]
    last = run["reviewBatches"][-1]
    assert last["accepted"] and last["candidates"][0]["sha256"] == run["sha256"]
    sent = lab.rows()
    assert sent[-3]["hasCritique"] and not sent[-2]["hasCritique"] and not sent[-1]["hasCritique"]
    assert marker in run["actions"][-2]["request"]["prompt"]
    assert sent[-1]["kind"]=="judge" and sent[-1]["images"][0]["sha256"] == last["mapping"][0]["sentSha"]
    lab.save("A1-wrapped.json",dict(proof,reviewed=last["id"],revision=updated["rev"],preflight=est["reservations"]))
    lab.event("A1-wrapped",receipts=len(sent),revision=updated["rev"],reviewed=last["id"],
              approved=run["sha256"],ledger=proof["actionStates"])
    published = lab.publish(run,cap=11)
    previous = published["target"]
    lab.api("activate",dict(release="V1",epoch=previous["epoch"]))
    local = lab.http("/v1/capabilities")[1]["target"]
    assert local["mode"]=="local"
    lab.api("activate",dict(release=previous["release"],epoch=local["epoch"]))
    now = lab.http("/v1/capabilities")[1]["target"]
    assert now["mode"]=="external" and previous["release"]==now["release"] and now["epoch"]>previous["epoch"]
    assert lab.rows()==sent
    lab.case("A1-restored-module","main")
    code,public = lab.http("/v1/renders",dict(published,target=now),secrets.token_hex(16))
    assert code==202, (code,public)
    job = lab.wait(public,"delivered")
    proof = reconcile(lab,job,"A1-restored-module",planned=est)
    assert len(lab.rows())==6 and proof["actionStates"]==dict(confirmed=6,released=5)
    assert job["reviewBatches"][0]["accepted"] and len(job["reviewBatches"])==1
    status,png = lab.http("/v1/renders/"+job["id"]+"/image")
    assert status==200 and digest(png)==job["sha256"]
    lab.save("A1-restored-module.json",dict(proof,earlier=previous,local=local,active=now))
    lab.event("A1-restored-module",published=previous,local=local,back=now,receipts=6,
              sha256=job["sha256"],ledger=proof["actionStates"])


def skill_revision(lab, args, trial, est, public, change, grant, send, first, second):
    """A Skill revision ends the release's authority to send its old verbatim content."""
    lab.case("G1-preset-snapshot","main")
    key = secrets.token_hex(16)
    status, job = send(key)
    assert status==202, (status, job.get("code"))
    initial = lab.wait(job, "delivered")
    original = initial["actions"][1]
    assert first in original["request"]["prompt"] and second not in original["request"]["prompt"]
    assert original["spec"]["skill"]["rev"]==1 and len(lab.rows())==6
    assert grant()["remaining"]==11 and grant()["status"]=="active"
    image_status, image = lab.http("/v1/renders/"+initial["id"]+"/image")
    assert image_status==200 and digest(image)==initial["sha256"]
    lab.save("G1-preset-snapshot.json",reconcile(lab,initial,"G1-preset-snapshot",planned=est))
    lab.event("G1-preset-snapshot",option="skill",rev=1,receipts=6,oldPinned=True,
              release=public["target"]["release"],remaining=11,sha256=initial["sha256"])
    once = lab.api("estimate", args)
    approved = dict(args,approval=once["approval"],acceptCost="count",acceptOutput="variable")
    probe = dict(flow=trial["flow"],rev=trial["rev"],scopeApproval=lab.scope,probeRun=trial["id"])
    old = lab.api("plan",probe)
    stale_publish = dict(probe, approval=old["approval"], epoch=old["epoch"],
                         grant=dict(cap=11,parallel=1,hours=1,acceptCost="count",acceptOutput="variable"))
    lab.case("G1-preset-regrant", "main")
    results = []
    for revision, fields, label in ((2,dict(content=second),"edited"), (3,dict(content=first),"restored"),
                                     (4,dict(enabled=False),"disabled"), (5,dict(enabled=True),"enabled")):
        new = change(revision-1, **fields)
        assert new["rev"]==revision and new["enabled"]==(revision!=4)
        stale = lab.deny("preview",approved,"approval","skill_disabled","skill_changed")
        plan_code = lab.deny("plan",probe,"probe","skill_disabled","skill_changed")
        publish_code = lab.deny("publish",stale_publish,"probe","skill_disabled","skill_changed")
        replay, done = send(key)
        assert replay==200 and done["id"]==initial["id"] and done["sha256"]==initial["sha256"]
        code, png = lab.http("/v1/renders/"+done["id"]+"/image")
        assert code==200 and png==image and not lab.rows()
        history = lab.api("runs/"+done["id"])["actions"][1]
        assert history["request"]==original["request"] and history["spec"]["skill"]==original["spec"]["skill"]
        denied, message = send(secrets.token_hex(16))
        if denied==202:
            attempt = lab.wait(message)
            lab.save("G1-unexpected.json",reconcile(lab,attempt,"G1-unexpected",planned=est))
        observed = grant()
        check = dict(change=label,rev=revision,oldPreview=stale,oldPlan=plan_code,oldPublish=publish_code,
                     newKey=denied,reason=message.get("code"),oldKey=replay,sha256=digest(png),historyPinned=True,
                     grant=observed["status"],remaining=observed["remaining"],unused=observed["unused"],
                     receipts=len(lab.rows()))
        results.append(check)
        lab.save("skill-changes.json", results)
        assert denied==409 and not lab.rows(), (label, denied, message.get("code"))
        assert observed["status"]=="blocked" and observed["remaining"]==0 and observed["unused"]==11
    lab.event("G1-preset-regrant",option="skill",initial=results[2]["newKey"],afterRegrant=results[3]["newKey"],
              replay=200,grant="blocked",remaining=0,unused=11,receipts=0,cases=results)
    assert change(5,content=second)["rev"]==6
    lab.case("G1-preset-fresh","main")
    fresh_plan, fresh = lab.preview(args)
    assert fresh["state"]=="delivered" and len(lab.rows())==6
    assert second in fresh["actions"][1]["request"]["prompt"] and first not in fresh["actions"][1]["request"]["prompt"]
    lab.save("G1-preset-fresh.json",reconcile(lab,fresh,"G1-preset-fresh",planned=fresh_plan))
    updated = lab.publish(fresh,11)
    assert updated["target"]["release"]!=public["target"]["release"] and grant()["status"]=="blocked"
    lab.event("G1-preset-fresh",option="skill",receipts=6,release=updated["target"]["release"],prior="blocked")
    lab.case("G1-skill-current", "main")
    status, job = lab.http("/v1/renders",updated,secrets.token_hex(16))
    assert status==202, (status,job.get("code"))
    current = lab.wait(job,"delivered")
    assert len(lab.rows())==6 and current["actions"][1]["spec"]["skill"]["rev"]==6
    prompt = current["actions"][1]["request"]["prompt"]
    assert second in prompt and first not in prompt
    lab.save("G1-skill-current.json",reconcile(lab,current,"G1-skill-current",planned=fresh_plan))
    status, done = send(key)
    assert status==200 and done["id"]==initial["id"] and done["sha256"]==initial["sha256"]
    status, png = lab.http("/v1/renders/"+done["id"]+"/image")
    assert status==200 and png==image and len(lab.rows())==6
    lab.event("G1-skill-current",option="skill",rev=6,receipts=6,id=current["id"],
              history=initial["id"],oldKeyStillReadable=True)


def preset(lab, option="preset"):
    """Carry over the policy test from probe_policy.verify_changes using the reviewed HTTPS route."""
    lab.case("G1-preset-trial","fallback")
    name = "ink"
    assert option in ("preset","skill")
    def change(version, **values):
        return lab.api("provider/change",dict(kind=option,id=name,rev=version,**values))
    first, second = "原印记 "+secrets.token_hex(6), "新印记 "+secrets.token_hex(6)
    initial = dict(model="blueEdit",prefix=first) if option=="preset" else dict(content=first)
    assert change(0,**initial)["rev"]==1
    g = deepcopy(lab.doc["graph"])
    data(g,"draft_paint").update(**(dict(preset=name,model="") if option=="preset" else dict(skill=name)))
    args = clone(lab,"preset",g)
    est, trial = lab.preview(args)
    assert trial["state"]=="delivered", trial.get("error")
    lab.save("G1-preset-trial.json",reconcile(lab,trial,"G1-preset-trial",planned=est))
    public = lab.publish(trial,17)
    def grant():
        return next(row for row in lab.api("providers")["grants"] if row["scope"]=="api"
                    and row["target"]==public["target"]["release"])
    def send(key):
        return lab.http("/v1/renders",public,key)
    if option=="skill":
        return skill_revision(lab,args,trial,est,public,change,grant,send,first,second)
    lab.case("G1-preset-snapshot","main")
    once = lab.api("estimate",args)
    assert change(1,prefix=second)["rev"]==2
    blocked = lab.deny("preview",dict(args,approval=once["approval"],acceptCost="count",acceptOutput="variable"),
                       "approval")
    stale = lab.deny("plan",dict(flow=trial["flow"],rev=trial["rev"],scopeApproval=lab.scope,probeRun=trial["id"]),
                     "probe")
    assert not lab.rows()
    key = secrets.token_hex(16)
    status, job = send(key)
    assert status==202,(status,job)
    snapshot = lab.wait(job,"delivered")
    prompt = snapshot["actions"][1]["request"]["prompt"]
    assert first in prompt and second not in prompt and len(lab.rows()) == 6
    proof = reconcile(lab,snapshot,"G1-preset-snapshot",planned=est)
    lab.save("G1-preset-snapshot.json",proof)
    lab.event("G1-preset-snapshot",option=option,receipts=6,oldPinned=True,stalePreview=blocked,stalePlan=stale,
              release=public["target"]["release"],remaining=grant()["remaining"])
    lab.case("G1-preset-regrant","main")
    assert not change(2,enabled=False)["enabled"]
    disabled, rejected = send(secrets.token_hex(16))
    assert disabled==409 and not lab.rows()
    assert change(3,enabled=True)["enabled"]
    result, message = send(secrets.token_hex(16))
    if result==202:
        attempt = lab.wait(message)
        lab.save("G1-unexpected.json",reconcile(lab,attempt,"G1-unexpected",planned=est))
    observed = grant()
    code, original = send(key)
    assert code==200 and original["id"]==snapshot["id"]
    lab.event("G1-preset-regrant",option=option,initial=disabled,afterRegrant=result,reason=message.get("code"),
              replay=code,grant=observed["status"],remaining=observed["remaining"],unused=observed["unused"],
              receipts=len(lab.rows()),expected=dict(afterRegrant=409,grant="blocked",unused=11,receipts=0))
    assert result==409 and observed["remaining"]==0 and observed["unused"]==11
    assert observed["status"]=="blocked" and not lab.rows()
    fresh_plan, fresh = lab.preview(args)
    assert fresh["state"]=="delivered" and second in fresh["actions"][1]["request"]["prompt"]
    lab.save("G1-preset-fresh.json",reconcile(lab,fresh,"G1-preset-fresh",planned=fresh_plan))
    updated = lab.publish(fresh,11)
    assert updated["target"]["release"] != public["target"]["release"] and grant()["status"]=="blocked"
    lab.event("G1-preset-fresh",option=option,receipts=len(lab.rows()),release=updated["target"]["release"],prior="blocked")


def permissions_reopen(lab, part="all"):
    """Revoke settings on distinct frozen versions, including a non-primary connection and a standing grant."""
    summary = []

    def option(kind, enabled, **values):
        return lab.api("provider/change",dict(kind=kind,enabled=enabled,**values))

    def standing(enabled,allow=True):
        return option("world_permission",enabled,connection="green",scopeType="world",scopeTarget="demo",
                      allowJudge=allow)

    def exercise(label, disable, enable, *, args=None, start=False):
        params = args or lab.args
        lab.case("G1-"+label+"-trial","main")
        est,trial = lab.preview(params)
        assert trial["state"]=="delivered", (label,trial.get("error"))
        assert len(lab.rows())==6
        lab.save(label+"-trial.json",reconcile(lab,trial,label+"-trial",planned=est))
        order = lab.publish(trial,11)
        def use():
            status,response = lab.http("/v1/renders",order,secrets.token_hex(16))
            if status==202:
                job = lab.wait(response)
                lab.save(lab.active["id"]+".json",reconcile(lab,job,lab.active["id"],planned=est))
                return status,job["state"]
            return status,response.get("code")
        def observe():
            return next(g for g in lab.api("providers")["grants"] if g["scope"]=="api"
                        and g["target"]==order["target"]["release"])
        before = observe()
        assert before["status"]=="active" and before["remaining"]==11
        lab.case(label+"-disabled","main")
        off = disable()
        attempt1 = use()
        calls1 = len(lab.rows())
        interim = observe()
        lab.case(label+"-regrant","main")
        on = enable()
        if start:
            lab.stop()
            lab.start()
        attempt2 = use()
        after = observe()
        calls2 = len(lab.rows())
        ok = all(a[0]==409 for a in (attempt1,attempt2)) and calls1==calls2==0 and \
            after["status"]=="blocked" and after["remaining"]==0 and after["unused"]==11
        result = dict(option=label,release=order["target"]["release"],disabled=attempt1,regranted=attempt2,
                      status=[before["status"],interim["status"],after["status"]],remaining=after["remaining"],
                      unused=after["unused"],receipts=[calls1,calls2],revisions=[off["rev"],on["rev"]],
                      coldRestart=start,expected="HTTP 409 两次，许可 blocked，无新增收件",passed=ok)
        summary.append(result)
        lab.event("G1-"+label,**result)
        lab.save("reopen.json",summary)

    if part in ("all","basic"):
        exercise("secondary",lambda:permit(lab,False),lambda:permit(lab,True),start=True)
        def seats(enabled):
            return option("judge_permission",enabled,connection="blue",allowCandidates=True,allowReferences=True)
        exercise("judgeConsent",lambda:seats(False),lambda:seats(True))
        exercise("model",lambda:option("model",False,id="greenText"),lambda:option("model",True,id="greenText"))
        wrapped = lab.api("module/encapsulate",dict(graph=lab.doc["graph"],selectedIds=["fb_jury","fb_verdict"],
                          moduleId="fixedBox",nodeId="box",lockRev=True))
        args = clone(lab,"wrapped",wrapped["replacedGraph"])
        exercise("module",lambda:option("custom_module",False,id="fixedBox"),
                 lambda:option("custom_module",True,id="fixedBox"),args=args)
    if part in ("all","world"):
        old = lab.materials["qing-face"]
        other = lab.api("material/import",dict(id=old["id"],version=old["version"],purpose="face",
                       label="standing-window",data=raster("#c5649a")))
        lab.materials["qing-face"] = other
        lab.api("semantic/binding",dict(id=lab.bindings[1],rev=1,material_version=other["version"]))
        permit(lab,True,conn="blue")
        standing(True)
        exercise("world",lambda:standing(False),lambda:standing(True))
        exercise("worldJudge",lambda:standing(True,False),lambda:standing(True))
        lab.scope = dict(scopeMode="world_adopted",worlds=["demo"],branches=["main"])
        exercise("dynamicWorld",lambda:standing(False),lambda:standing(True))
    if part in ("all","basic"):
        exercise("connection",lambda:option("connection",False,id="blue"),
                 lambda:option("connection",True,id="blue"))
    assert summary and all(case["passed"] for case in summary), [v["option"] for v in summary if not v["passed"]]


def wardrobe(lab):
    """Dynamic and frozen public releases share the same trial, but not the same future wardrobe."""
    lab.case("wardrobe-trial","main")
    _, trial = lab.preview()
    assert trial["state"]=="delivered"
    frozen = lab.publish(trial,17)
    lab.scope = dict(scopeMode="world_adopted",worlds=["demo"],branches=["main"])
    dynamic = lab.publish(trial,17)
    old = lab.materials["qing-face"]
    nxt = lab.api("material/import",dict(id=old["id"],version=old["version"],purpose="face",
                  label="season-two",data=raster("#2688ba")))
    assert old["image"]["sha256"] != nxt["image"]["sha256"]
    lab.materials["qing-face"] = nxt
    for conn in ("blue","green"):
        permit(lab,True,conn=conn)
    lab.api("semantic/binding",dict(id=lab.bindings[1],rev=1,material_version=nxt["version"]))
    # A different world and unrelated standalone material must not affect either published version.
    third = lab.api("material/import",dict(label="outside",purpose="face",data=raster("#ae994e")))
    for enabled in (True,False,True):
        lab.api("provider/change",dict(kind="permission",enabled=enabled,connection="green",
                                        material=third["id"],version=third["version"]))
        lab.api("provider/change",dict(kind="world_permission",enabled=enabled,connection="green",
                                       scopeType="world",scopeTarget="elsewhere",allowJudge=True))
    def assert_sent(body, label, expected, excluded):
        lab.case(label,"main")
        status,submitted = lab.http("/v1/renders",body,secrets.token_hex(16))
        assert status==202,(status,submitted)
        run = lab.wait(submitted,"delivered")
        info = reconcile(lab,run,label)
        assert len(lab.rows())==6
        selected = run["orderResolution"]["selectedRefs"]
        face = next(r for r in selected if r["material_id"]==old["id"])
        assert face["material_version"]==expected["version"] and face["sha256"]==expected["image"]["sha256"]
        edits = [im["sha256"] for r in lab.rows() if r["kind"]=="edit" for im in r["images"]]
        assert expected["image"]["sha256"] in edits and excluded["image"]["sha256"] not in edits
        assert third["image"]["sha256"] not in edits
        lab.save(label+".json",dict(info,version=face["material_version"],material=face["sha256"]))
        lab.event(label,receipts=6,release=body["target"]["release"],version=face["material_version"],
                  material=face["sha256"],excluded=excluded["image"]["sha256"])
    assert_sent(dynamic,"wardrobe-dynamic",nxt,old)
    lab.api("activate",dict(release=frozen["target"]["release"],epoch=dynamic["target"]["epoch"]))
    restored = lab.http("/v1/capabilities")[1]["target"]
    assert restored["release"]==frozen["target"]["release"]
    assert_sent(dict(lab.body,target=restored),"wardrobe-frozen",old,nxt)
    permit(lab,False)
    permit(lab,True)
    lab.case("wardrobe-blocked","main")
    reason = lab.deny("activate",dict(release=dynamic["target"]["release"],epoch=restored["epoch"]),
                      "material_denied","not_authorized")
    assert not lab.rows() and lab.http("/v1/capabilities")[1]["target"]==restored
    lab.event("wardrobe-blocked",reason=reason,receipts=0)
    assert_sent(dict(lab.body,target=restored),"wardrobe-unaffected",old,nxt)
