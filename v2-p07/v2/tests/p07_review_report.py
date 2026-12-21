"""Build review evidence from the captured loopback results. Never opens an application workspace."""
from __future__ import annotations

import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys


GROUPS = {
    "matrix":"matrix03","faults":"faults04","module":"module03","inject":"inject02",
    "history":"history05","gui":"gui05","permissions":"permissions02","preset":"preset03",
    "skill":"skill02","reopenbasic":"reopenbasic02","reopenworld":"reopenworld03","wardrobe":"wardrobe02",
    "scope":"scope02","fixed":"fixed02","egui":"egui03",
    "static":"static06","tour":"tour01","access":"access03","owner":"owner03",
    "text":"text04","directory":"directory02","order":"order04",
}
STAGE = {"main":"主线","repair":"返修","fallback":"兜底","final":"末审"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest(data):
    return digest(json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_injections(records):
    end = records[-1]
    rows = {x["case"]:x["audit"] for x in records[:-1]}
    assert len(rows)==len(records)-1==end["checks"]==25 and end["actualRequests"]==0
    old = rows["baseline"]["current"]
    assert old["state"]=="delivered" and len(old["candidates"])==3
    assert old["sha256"]==old["candidates"][1]["sha256"]
    assert len({v["workspace"]["initialOrder"]["id"] for v in rows.values()})==2
    for label,row in rows.items():
        current,origin = row["current"],row["source"]
        a,b,d = row["before"],row["after"],row["change"]
        assert d=={k:b[k]-v for k,v in a.items()}
        assert row["expectedNode"]==row["observedNode"]
        assert not row["requests"] and not any(d[k] for k in (
            "grants","authorized","actions","requests","receipts","providerEvents","sends","replies","sockets"))
        if current["run"]:
            assert d["orders"]==d["dispatches"]==1 and d["delivered"]==int(current["delivery"])
            if d["failed"]:
                assert not current["delivery"] and current["imageCheck"]=="not_ready"
        else:
            assert not any(d.values())
        if origin and origin.get("run"):
            assert origin["run"]==old["run"]!=current["run"] and origin["batch"]==old["batch"]
            assert origin["deliveredSha256"]==old["sha256"]
        if label.startswith("missing-"):
            assert origin["restoredAndVerified"]
            pos=2 if label.startswith("missing-other-") else 1
            assert origin["targetCandidate"]==old["candidates"][pos]["id"]
    assert sum(x["change"]["delivered"] for x in rows.values())==3
    assert sum(x["change"]["failed"] for x in rows.values())==5
    assert sum(x["current"]["delivery"] is None for x in rows.values())==5


def main(args):
    root = args.root.resolve()
    assert root.name=="review" and root.parents[1].name=="runs" and root.is_dir()
    assert re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-p07-[a-f0-9]+",root.parent.name)
    folders = dict(GROUPS)
    for opt in args.select:
        group, value = opt.split("=",1)
        assert group in folders and re.fullmatch("[A-Za-z0-9_-]+",value)
        folders[group] = value
    # Development snapshots are deliberately separate. A fresh full run supplies all checks itself.
    if folders["gui"] == GROUPS["gui"]:
        folders["layout"]="guiCheck02"
    if folders["faults"] == GROUPS["faults"]:
        folders["routing"]="faults05"
    if folders["inject"] == GROUPS["inject"]:
        folders["injection"]="inject04"
    layout_group="layout" if "layout" in folders else "gui"
    routing_group="routing" if "routing" in folders else "faults"
    injection_group="injection" if "injection" in folders else "inject"
    builds, totals = {}, {}
    def get(group,name="progress"):
        return read(root/folders[group]/(name+".json"))
    def event(group, label):
        return next(x for x in get(group) if x["item"]==label)
    for k,folder in folders.items():
        assert (root/folder).resolve().parent==root
        backend = manifest(get(k,"sources"))
        if (root/folder/"candidate.json").is_file():
            build = get(k,"candidate")
            assert backend==build["backend"] and build["client"]==manifest(build["web"])
        else:
            build = {"backend":backend}
        builds[k] = {x:v for x,v in build.items() if x not in ("web","scripts")}
        if k in ("inject","injection"):
            records = get(k,"checks")
            assert {x["case"] for x in records} >= {"baseline","swap-final","old-approved-ticket","controlled-scale"}
            assert all(x["case"]=="baseline" or x.get("result")=="通过" for x in records)
            assert records[-1]["closed"] and not records[-1]["socketAudit"]
            if k==injection_group:
                check_injections(records)
            totals[k] = dict(records=len(records),sockets=0)
            continue
        end = get(k,"exit")
        assert not end["secretCanaryMatches"] and end["temporaryTrustRemoved"]
        assert all(p["exited"] and not p["forced"] and p["returnCode"]==0 for p in end["processes"])
        assert all(not p["nonLoopbackAccepted"] and not p["inheritedProxies"] and p["proxy"]=="direct"
                   and p["connect"][0]=="127.0.0.1" for p in end["epochs"])
        totals[k] = dict(sockets=sum(p["actual"].get("socket.connect",0) for p in end["epochs"]),
                         elapsedSeconds=get(k)[-1]["elapsed"], processes=len(end["processes"]))
    primary = get("matrix","A03")
    assert all(builds[k]["backend"]==builds["matrix"]["backend"] for k in ("faults","inject","history","gui"))
    before,after = get("faults","A1-original"),get("faults","A1-fixed")
    assert before["receiptCount"]==10 and not before["selected"] and after["receiptCount"]==11
    assert before["frames"][-1]["critique"] and not after["frames"][-1]["critique"]
    assert get("module","A1-wrapped")["receiptCount"]==11 and get("module","A1-restored-module")["receiptCount"]==6
    assert event("matrix","matrix")["todayApiCount"]==48
    assert get("matrix","A03-CLI")["receiptCount"]==11
    assert event("matrix","A06-race")["replies"].count(202)==1
    assert event("matrix","A07-cold")["lookup"]=={"HTTP":"unknown","CLI":"unknown"}
    assert event("permissions","A06-lower")["receipts"]==0
    assert all(x["passed"] for k in ("reopenbasic","reopenworld") for x in get(k,"reopen"))
    assert all(event(k,"G1-preset-regrant")["receipts"]==0 for k in ("preset","skill"))
    skill = get("skill","skill-changes")
    assert [x["change"] for x in skill]==["edited","restored","disabled","enabled"]
    assert all(not x["receipts"] and x["oldKey"]==200 and x["newKey"]==409 and x["historyPinned"] and
               x["grant"]=="blocked" and x["remaining"]==0 and x["unused"]==11 for x in skill)
    assert len({x["sha256"] for x in skill})==1 and event("skill","G1-skill-current")["receipts"]==6
    assert event("wardrobe","wardrobe-dynamic")["version"]==2 and event("wardrobe","wardrobe-frozen")["version"]==1
    assert event("wardrobe","wardrobe-unaffected")["version"]==1
    static = {r["case"]:r for r in get("static","static")}
    assert len(static)==19 and all(r["passed"] for r in static.values())
    assert all(static[label]["stage"]=="estimate" and not static[label]["count"] for label in
               ("directBlocked","portBlocked","wrongPurpose","compositionBlocked","unboundVersion","visionDirector"))
    assert static["composition"]["sources"]==static["composition"]["outputSources"]
    assert static["missingSource"]["code"]=="file_missing" and not static["missingSource"]["count"]
    assert static["recoveredSource"]["count"]==1 and static["recoveredSource"]["draws"]==0
    for label in ("textOnlyRecipient","excludedMaterial"):
        assert static[label]["http"]==202 and static[label]["count"]==2
    for label in ("actualRecipient","restoredGrant"):
        assert static[label]["http"]==409 and static[label]["count"]==0
    tour = event("tour","tour_pass")
    assert tour["originalUnchanged"] and not tour["receivedRequests"] and tour["independentRuns"]==6 and tour["children"]==3
    for label,expected in (("main",(2,3,1)),("repair",(3,6,2)),("fallback",(5,9,3)),("reject",(5,9,3)),
                           ("unknown",(5,9,3)),("optional",(2,3,1)),("rereview",(0,3,1)),
                           ("aggregate",(0,0,1)),("threshold",(0,0,1))):
        item=event("tour",label)
        assert item["state"]==("rejected" if label in ("reject","unknown","threshold") else "delivered")
        assert tuple(item["counts"][k] for k in ("draws","judges","aggregations"))==expected
    access = event("access","pass")
    cfg=get("access","permissions")
    assert access["operations"]==len(cfg) and access["refused"]==sum(not x["ok"] for x in cfg)
    assert access["staleReceiverDenied"] and not access["callsByConfiguration"]
    assert access["callsByExplicitApproval"]==len(get("access","fresh-receipts"))==6
    supplied = event("access","fresh")
    assert [supplied["sentSha"] in [p["sha256"] for p in a["images"]]
            for a in get("access","fresh-receipts") if a["kind"]=="judge"]==[False,True,True]
    owner = event("owner","pass")
    calls=get("owner","calls")
    assert owner["cliCalls"]==len(calls) and not owner["privateProductCallsByDriver"]
    assert [c["code"] for c in calls if not c["ok"]]==["judge_denied"]
    assert not event("owner","estimate")["receipts"] and not event("owner","published")["extraReceipts"]
    assert owner["receipts"]==[len(get("owner",n+"-receipts")) for n in ("trial","published")]==[11,6]
    assert all(r["authOk"] and not r["privacyLeak"] for n in ("trial","published") for r in get("owner",n+"-receipts"))
    assert digest((root/folders["owner"]/"published.png").read_bytes())==owner["image"]
    assert owner["candidateOnly"] and owner["confirmed"]==6 and owner["remaining"]==owner["released"]==5
    console=get("text","checks")
    assert len(console)==12 and all(item["pass"] and not item["code"] for item in console)
    assert event("text","console")["readReceipts"]==0
    crop=event("text","crop")
    assert len({crop["original"],crop["part"],crop["judge"]})==3 and crop["cleared"]
    assert crop["visible"]==[a["index"] for a in get("text","crop-receipts") if a["kind"]=="judge"
                             and any(i["sha256"]==crop["judge"] for i in a["images"])]==[5,6,8,11]
    assert all(event("directory",kind)["confirmed"]==pages for kind,pages in (("openai",1),("google",2)))
    assert event("directory","pass")["modelsUnchanged"] and not event("directory","pass")["modelRequests"]
    assert all(r["method"]=="GET" and not r["bodyBytes"] and r["authOk"] for r in get("directory","directory-receipts"))
    scope = {x["case"]:x for x in get("scope","scope")}
    assert len(scope)==9 and all(x["passed"] for x in scope.values())
    assert scope["localHistory"]["fork"]==["scene_local","scene_local"]
    assert scope["withdraw"]["code"]=="scene_revoked"
    assert all(scope[k]["code"] in ("approval","approval_used","scene_revoked") for k in ("stale","spent"))
    for name,check in scope.items():
        receipts = int(name in ("fresh","restored","afterGate"))
        assert check["receipts"] == receipts
        if receipts:
            only, = get("scope",name+"-receipts")
            assert only["authOk"] and only["hasRequest"] and not only["privacyLeak"]
            assert len(only["images"])==1 and only["images"][0]["size"]==[1200,800]
    for name in ("beforeFinalGate","regrantBeforeFinalGate"):
        assert scope[name]["actions"]==[{"kind":"edit","state":"released"}]
        assert scope[name]["code"]=="scene_revoked" and scope[name]["state"]=="failed"
    fixed = get("fixed","fixed")["observations"]
    assert [x["case"] for x in fixed]==["beforeWithdraw","afterWithdraw"]
    assert all(x["code"]=="scene_private" and x["receipts"]==0 for x in fixed)
    ordinary = get("fixed","positive")
    assert ordinary["canPublish"] and not ordinary["published"] and not ordinary["uncovered"] and not ordinary["skipped"]
    assert ordinary["stages"]=={"confirmed":6,"released":5} and ordinary["planned"]==11
    assert ordinary["ordinaryPinned"]["receipts"]==2 and ordinary["ordinaryPinned"]["images"]==0
    assert ordinary["ordinaryPinned"]["image"]==get("fixed","ordinaryMain")["image"]["sha256"]
    egui = get("egui","browser")
    received = get("egui","receipt")
    assert egui["browserExited"] and all(not any(s[k] for k in ("errors","denied","http")) for s in egui["sessions"])
    assert egui["cancelledWithoutSend"] and egui["totalReceipts"]==egui["afterApproval"]==1 and egui["beforeApproval"]==0
    assert all(egui["disclosure"].values()) and egui["state"]=="delivered" and egui["withdrawRevision"]>egui["scopeRevision"]
    assert not received["privacyLeak"] and received["authOk"] and received["hasRequest"] and len(received["images"])==1
    assert egui["guide"] == egui["disclosure"]["decodedPreviewHash"] == received["images"][0]["sha256"]
    assert egui["matchesPrompt"] and egui["disclosure"]["shownPromptHash"] == received["promptHash"]
    assert received["images"][0]["size"]==[1200,800]
    assert {x["case"] for x in read(root/"scope01/scope.json") if not x["passed"]}=={"stale","beforeFinalGate"}
    assert sum(x["receipts"] for x in read(root/"fixed01/fixed.json")["observations"] if x.get("sameCandidate"))==4
    fixture=get("order","order")
    old_orders=read(root/"order02/order.json")
    assert sum(bool(v["errors"]) for k in ("one","two") for v in old_orders[k][2:])==18
    assert set(fixture)=={"one","two","subset"}
    assert event("order","pass")["requests"]==sum(map(len,fixture.values()))==23
    assert event("order","pass")["attachments"]==sum(len(a["expected"]) for group in fixture.values() for a in group)==85
    assert event("order","length")["receipts"]==0 and event("order","length")["refused"]=="bad_text"
    selected=event("order","subset")
    assert selected["client"]=="cli" and selected["duplicateIdRefused"] and selected["reviews"]==1 and not selected["draws"]
    assert len(set(selected["selectionIds"]))==2 and selected["selected"]==selected["selectionIds"][1]
    for k,actions in fixture.items():
        for row,proof in zip(get("order",k+"-receipts"),actions,strict=True):
            assert not row["privacyLeak"] and row["authOk"] and not proof["errors"] and proof["senderAndReceiverAgree"]
            assert proof["bodySha"]==row["bodyHash"] and proof["promptSha"]==row["promptHash"]
            assert proof["orderedImageSha"]==[im["sha256"] for im in row["images"]]
            actual=row["order"]
            assert all(actual["preserved"])
            assert actual["inlines"]==(actual["labels"] if row["protocol"]=="google" else [])
            assert [{k:v for k,v in slot.items() if k!="digest"} for slot in actual["labels"]]==proof["expected"]
    author_gui=get(layout_group,"gui")
    layout=author_gui["layout"]
    assert author_gui["passed"] and author_gui["browserExited"] and author_gui["unusedSeatDisabled"]
    assert author_gui["rubricReceiptsMatch"] and len(set(r["rubricHash"] for r in author_gui["confirmedSeats"]))==2
    assert [r["rubricHash"] for r in author_gui["confirmedSeats"]]==[r["rubricHash"] for r in get(layout_group,"B2-two-receipts")]
    assert [x["occupied"] for x in author_gui["gaps"]]==[[2],[1,3]]
    assert not any(x["preflights"] or x["receipts"] for x in author_gui["gaps"])
    assert layout["cards"]==26 and layout["ports"]==75 and all(layout["brief"].values())
    assert not (layout["overlap"] or layout["blocked"] or layout["offscreen"])
    assert {p["key"] for p in layout["zoomedPorts"] if p["hit"]}=={"in1","in2","text"}
    wired=get(routing_group,"A1-wiring")["comparison"]["A1-fixed"]
    assert len(wired["graph"]["nodeTypes"])==26 and len(wired["graph"]["edges"])==44 and wired["receipts"]==11
    assert not wired["critiqueInRefine"] and wired["critiqueInRebuild"]
    assert event("owner","estimate")["nodes"]==26
    rows = []
    def row(id_,group,expected,observed,method,names,*,limit="仅本轮程序合成材料与隔离回环，未测试真实模型。",**extra):
        refs = [folders[v[0]]+"/"+v[1] if isinstance(v,tuple) else folders[group]+"/"+v for v in names]
        for s in refs:
            assert (root/s).is_file(),s
        rows.append(dict(id=id_,status="通过",expected=expected,observed=observed,method=method,
                         build=builds[group]["backend"],evidence=refs,replay=group,limit=limit,**extra))
    row("A1",routing_group,"复现旧拒稿重复与未审兜底，检查新路线可编排及切换",
        "旧脚本等价图为 21 节点、37 条边、10 次收件，拒稿标记到达两棒。新版为 26 节点、44 条边、11 次收件，标记只进重画。"
        "另将兜底八节点封装后试跑、发布、回退并切回，旧预演失效。",
        "旧脚本静态解析、合成图库、双协议实收",["A1-wiring.json",("module","progress.json")],
        limit="旧脚本只读。合成案例不能证明第三轮场景变化的唯一原因。")
    row("A1–A3 图序","order","每个动作各自按实际附件重编图序，评委按席独立计入匿名候选",
        "单人、双人两次走完兜底，再用 CLI 只选第二个同源槽位复评。23 条实收、85 个附件逐一核对角色、图序与图像摘要。"
        "Google 的逐图内联标签与题面图号相同。首席没有旧对照图序。保留作者自定义同名前缀，超长拼接在预演零收件。",
        "真实双协议回环、独立解析、源图与送审转码核对",
        ["order.json","progress.json","one-receipts.json","two-receipts.json","subset-receipts.json"],
        limit="按已知合成素材及标签格式核对。未测真实导演是否会在自由文本中擅自引用图号。")
    rows[-1]["evidence"]+=["order02/order.json","order02/one-receipts.json","order02/two-receipts.json"]
    row("A1 / B2 席位",layout_group,"作者拼接和投票界面如实显示，禁止漏填席位错位",
        "1366×768 下 26 个节点、75 个端口无重叠或遮挡。起稿拼接预览含原题、导演输出和完成状态。"
        "只填席 2 或只填席 1、3 时均未发起预演。改为连续双席后，预演准则与实际实收逐席一致。两席原票不能改第三席权重。",
        "专用 Chromium、预演响应及独立收件器摘要",
        ["gui.json","A1-author-brief.png","B2-two-estimate.png","B2-two-receipts.json","B2-weights-result.png"])
    row("A2","matrix","交付可还原至实际通过的候选与规则",
        "末审保存原件、匿名稿、规则、逐席意见和交付摘要。3360×2205 原图按 RC1 转为 3200×2100，独立重采样与成品逐字节相符。",
        "原始回执、登记像素、独立重采样及定点注入",["A03.json","A03-source.png","A03.png",(injection_group,"checks.json")])
    row("A3","matrix","按最坏情形预留并用独立收件核对",
        "预留 11 次，其中绘制 5 次。HTTP 和 Render CLI 分别领取兜底成品。该测试库公开用量为 48 次，"
        "另有 11 次作者试跑。每日安全阀保持 50。", "两个独立进程的 HTTP 与 HTTPS、CLI、PNG 解码",
        ["preflight.json","A03-CLI.json","A03-CLI-receipts.json","progress.json"])
    row("A4","matrix","A01–A08 均保留正反例及状态、收件和归属检查",
        "主线、返修、兜底和无稿四单完整经过回环。另行核验伪票、临界额度、撤权、丢失回执与硬条件未知。",
        "独立回环与定点故障注入分列",["progress.json",("faults","progress.json"),(injection_group,"checks.json")])
    for key,count,stage in (("A01",6,"main"),("A02",8,"repair"),("A03",11,"fallback"),("A04",11,None)):
        data = get("matrix",key)
        assert data["receiptCount"]==count and (data["selected"] or {}).get("stage")==stage
        assert data["actionStates"]["confirmed"]==count and data["actionStates"].get("released",0)==11-count
        evidence = [key+".json",key+"-receipts.json"]
        if not stage:
            assert data["state"]==get("faults","A04-malformed")["state"]=="rejected"
            evidence += [("faults","A04-malformed.json"),("faults","progress.json")]
        outcome = STAGE[stage]+"通过" if stage else "无合格稿"
        row(key,"matrix",f"{outcome}，预期 {count} 次请求",f"{outcome}。确认 {count}，释放 {11-count}，未知 0。"+
            ("同键重取仍为原图。" if stage else "缺席和非法末审均不交付。"),"独立收件与账本逐项核对",evidence,
            ledger=data["actionStates"],requestKinds=data["receiptByKind"],candidate=data["selected"],
            expectedNodes=data["expected"]["nodes"],observedNodes=[a["node"] for a in data["actions"] if a["state"]!="released"])
    row("A05",injection_group,"防止末审后换图与旧判词冒用",
        "25 条本机检查中，3 次对照交付，5 次注入后试跑失败且无图可领，12 次在新单建立前拒绝。"
        "另有 5 次纯函数或档案校验，含受控缩放。各行发送及账本动作增量均为零。",
        "真实本机图执行，对候选、票据和文件定点注入",["checks.json"],limit="离线注入，不计作传输测试。")
    row("A06","matrix","临界额度和撤权在后续发送前生效",
        "总量少 1 次时零发送。8 单争用 11 次额度仅 1 单获准。收件到第 7 和第 4 次后撤权，后续均释放。",
        "并发客户端、独立暂停收件与权限更改",["progress.json",("faults","A06-mid.json"),("faults","A06-mid-restore.json"),
                                            ("permissions","progress.json")])
    row("A07","matrix","丢失回执仍保留未知用量，只查询原意图",
        "独立收件器收 1 次后断开。未知 1、释放 10。冷启后 HTTP 和 CLI 都查回原单，余额不足的新单返回 429。",
        "真实断开与隔离进程重启",["A07.json","A07-receipts.json","progress.json","exit.json"])
    row("A08","faults","高总分不能掩盖硬条件失败或无法判断",
        "同一原图的 99 分在普通够书时通过，指定第六层时拒绝。硬条件未知停选，非必要未知按选定策略分流。",
        "受控判词与同像素正反例",["A08-ordinary.json","A08-sixth.json","A08-required.json","A08-optional.json","A08-optional-stop.json"])
    changes = [x for x in get("history") if x["item"].startswith("B1-") and x.get("child")]
    assert len(changes)==12 and sum(x["receipts"] for x in changes)==8
    assert sum(x["receipts"]==0 for x in changes)==5 and all(x["counts"]["draws"]==0 for x in changes)
    row("B1","history","按原单及批次选择原图，只改变评委或汇总",
        "普通三稿、主线、返修、兜底均核对旧票。7 个复评分支共 8 份新判词，5 个汇总分支共 0 次外发。所有分支零绘制。",
        "CLI、历史 API、原件哈希与独立收件",["progress.json","three.json","B1-ordinary.json","B1-subset.json",
                                            "B1-referee-fallback.json","B1-still-rejected.json"])
    gui = get("gui","gui")
    assert gui["passed"] and gui["browserExited"] and gui["pinnedReference"]["decoded"]
    assert [c.get("receipts",c.get("requests")) for c in gui["cases"]]==[0,2,0,1,1]
    row("B2","gui","换版重启后仍能查看原稿、复评、汇总并保留全拒证据",
        "主线与兜底并排放大，原参考图可解码。取消、双席、只改汇总、单席全拒、手动新开评审分别收到 0、2、0、1、1 次。"
        "拒绝的原单保持无成品。","专用 Chromium 自动化、CLI 交叉核验和两种 HTTPS 协议",
        ["gui.json","B2-pair.png","B2-two-estimate.png","B2-two-result.png","B2-weights-result.png",
         "B2-all-reject-result.png","B2-new-review-result.png"],limit="浏览器操作由代理完成。视觉质量与作者是否采用均未测。")
    row("G1 子集","permissions","撤权后重启不得复活旧许可，合成素材仍可按原范围合法更新",
        "用途不符、关键底稿或原件缺失被拦截。拼板调色后仍追溯原素材。预设、绘图 Skill 和 8 类授权停用后重授，"
        "旧许可均阻止新单。Skill 改正文或改回后旧授权同样失效，原订单仍可领取原图。"
        "修改预设保留已发布快照。更新合成素材时，动态范围使用版本 2，冻结范围仍使用版本 1。",
        "独立回环、文件临时移出、撤权后冷启",
        ["progress.json",("preset","progress.json"),("skill","progress.json"),("reopenbasic","reopen.json"),
         ("reopenworld","reopen.json"),("wardrobe","progress.json"),("skill","skill-changes.json"),
         ("skill","G1-skill-current.json"),("skill","G1-skill-current-receipts.json")],
        limit="仅含本组权限与复评检查。备份、模拟调用方和全部兼容项另见总验收。")
    row("C3 / C4 子集","scope","保留本机复评边界。撤回后旧预演失效，正在发送前需再核对授权。",
        "本机三席交付后，换成外部评委在预演、提交时均被拒绝。撤回再开启，旧许可无论用过与否均失效。"
        "发包前撤回、撤回再开启，两次都释放预留且无收件。三次当前授权各收一件。",
        "隔离 HTTPS。两个时序用例通过测试进程的审计点停顿，不替换产品函数。",
        ["scope.json","progress.json","fresh-receipts.json","restored-receipts.json","afterGate-receipts.json"],
        cases=list(scope.values()),limit="仅检查已提交但未发送的任务。已发出的请求不能追回。")
    row("C4 / G1 子集","fixed","不得把私有场景原件固定到普通图。普通授权不受误伤。",
        "私有原件在撤回前后均被普通画布拒绝。普通主线 6 收件、5 释放，发布计划允许。"
        "普通固定原件两席复核，0 次重画、2 收件。",
        "普通工作流、私有工作流与同一隔离接收器",
        ["fixed.json","positive.json","ordinaryMain.json","ordinaryMain-receipts.json","ordinaryPinned-receipts.json"],
        limit="本项只读发布计划。实际发布另见 A 组。")
    row("C3 / E3 子集","egui","工作台预演引导图与实际附件一致，取消无外发，仅在明确确认后发送。",
        "范围核对默认不勾选。浏览器实际解码 1200×800 无字构图，摘要与弹窗文字、编译及实收一致。显示的提示词与实收摘要一致。"
        "取消 0 次，重新预演并确认后 1 次。收回后总数保持 1 次。",
        "无头 Chromium、同源作者接口、独立 HTTPS 收件器",
        ["browser.json","receipt.json","01-review.png","02-estimate.png","03-recipient.png","04-history.png","05-withdrawn.png"],
        limit="预先通过作者接口配置了一条单次带图路线与合成模型。无真实 LCA、模型或作者评价。")
    row("G1 静态素材","static","只核准实际发送的接收方、版本、用途。检查拼接与遮罩来源。",
        "19 项通过。6 项早期拒绝。仅接收文字的服务商、被筛掉的素材均不误拦。撤回实际接收方后重授仍拒绝旧单的新请求。"
        "历史上游原件丢失时复评零收件，恢复原件后新开评审只收 1 次。","多种静态端口、合成图和公开订单",
        ["static.json","composition-receipts.json","textOnlyRecipient-receipts.json",
         "excludedMaterial-receipts.json","recoveredSource-receipts.json"])
    row("A / B 操作示例","tour","用同一幕跑六种结果，原批次另作复评或改汇总",
        "6 次完整本机试跑，3 次零绘制历史分支。无模型收件，原单未改。","作者 CLI，独立测试库",
        ["progress.json","fallback.json","rereview.json","aggregate.json","threshold.json"],
        limit="模拟条件由用例指定，席次数与模型模板的外发计数分开。未使用日用库或演示库。")
    row("G1 许可命令","access","评审、常驻范围与逐版许可分开，过期或含糊的指令不得生效。",
        f"{len(cfg)} 条 CLI 操作，{access['refused']} 条预期拒绝。配置本身零收件，单独批准后的主线收件 6 次。"
        "面部参考仅进第二和第三席。","接收方和许可修订冲突，独立参考图转码比对",
        ["permissions.json","progress.json","fresh-receipts.json"])
    row("A1 / G1 作者流程","owner","空测试库从配置、试跑到公开领取，全程使用 CLI",
        f"{len(calls)} 条命令配置 2 个连接、4 个模型、4 个已采用的素材绑定。评审许可缺失时预演停止。"
        "配置后兜底试跑 11 次，发布新增 0 次，公开主线 6 次。领图后只登记为候选。",
        "命令行子进程，驱动禁用业务私有接口，独立 HTTPS 收件器",
        ["calls.json","progress.json","trial-receipts.json","published-receipts.json","published.png"],
        limit="独立实验库的启停与身份检查由测试夹具完成。仅通过 CLI 完成业务操作，未代替用户确认真实模型。")
    row("B / G1 命令行显示","text","可直接阅读批次、各席收件人、裁切图和末审计划",
        "未用 JSON 输出的 12 项命令均成功。核对绑定 r2、原图、裁片与送审 RGB 缩略图。"
        "裁片与源图对应像素相同，附件在第 5、6、8、11 个动作实际送给评委。","CLI、独立像素读取与 HTTPS 收件",
        ["checks.json","progress.json","crop-receipts.json"])
    row("G1 模型目录","directory","双协议只在明确确认后读取，模型配置不变",
        "预演、过时修订及重复编号没有新请求。确认后 OpenAI 兼容收 1 个 GET，Google 原生收 2 页。"
        "没有绘制或评审动作。","CLI 与隔离目录接收器",["progress.json","directory-receipts.json"])
    for data,folder in ((primary,"matrix"),(before,"faults"),(after,"faults")):
        for f in data["frames"]:
            assert re.fullmatch(r"[A-Za-z0-9_-]+\.png",f["file"])
            assert digest((root/folders[folder]/f["file"]).read_bytes())==f["sha256"]
    keys = {row["id"]:row for row in rows}
    for label, names in {"A01":["A01"], "A02":["A02"],"A03":["A03","A03-CLI"],
                         "A04":["A04","A04-malformed"], "A06":["A06-mid","A06-mid-restore"],
                         "A07":["A07"], "A08":["A08-ordinary","A08-sixth","A08-required",
                                              "A08-optional","A08-optional-stop"]}.items():
        record = keys[label]
        record["exercises"] = []
        for name in names:
            group = "matrix" if name in ("A01","A02","A03","A04","A07","A03-CLI") else "faults"
            run = get(group,name)
            sends = get(group,name+"-receipts")
            outgoing = [a for a in run["actions"] if a["state"]!="released"]
            assert run["expected"]["state"] == run["state"]
            assert run["expected"]["nodes"] == [a["node"] for a in outgoing]
            assert len(sends)==run["expected"]["sends"]==len(outgoing)==len(run["receiptChecks"])
            assert len(run["actions"])==run["reservations"]==11
            assert all(r["authOk"] and not r["privacyLeak"] and not r["leakedFields"] for r in sends)
            for row,proof,action in zip(sends,run["receiptChecks"],outgoing,strict=True):
                assert row["bodyBytes"]==proof["bytes"] and row["promptHash"]==proof["promptHash"]
                assert proof["imageHashes"]==[x["sha256"] for x in row["images"]]
                assert proof["hashesMatch"] and proof["node"]==action["node"]
                assert row["kind"]==action["kind"]
            if run["state"]=="delivered":
                assert digest((root/folders[group]/(name+".png")).read_bytes()) == run["selected"]["delivery"]["sha256"]
                assert run["selected"]["stage"]==run["expected"]["stage"]
            else:
                assert not run["selected"]
            for suffix in (".json","-receipts.json"):
                path = folders[group]+"/"+name+suffix
                if path not in record["evidence"]:
                    record["evidence"].append(path)
            record["exercises"].append(dict(id=name,expected=run["expected"],state=run["state"],
                nodes=[a["node"] for a in outgoing],candidate=run["selected"],requests=len(sends),
                ledger=run["actionStates"],requestKinds=run["receiptByKind"],resultCode=run["errorCode"]))
    keys["A06"]["limitChecks"]={k:event("matrix",k) for k in ("A06-short","A06-race")}
    keys["A05"]["inject"] = get(injection_group,"checks")
    legacy=read(root/"before.json")
    assert legacy["vision"]["review"]["blocked"] and legacy["vision"]["aggregate"]["blocked"]
    keys["B1"]["evidence"].append("before.json")
    keys["B1"]["children"]=changes
    keys["B2"]["cases"]=gui["cases"]
    key = builds["matrix"]["backend"]
    data = dict(kind=args.label,backend=key,groups=folders,builds=builds,totals=totals,checks=rows,
                mechanism="收件器按脚本送出指定分数与故障。实际模型、真实 LCA、作者审美均未测。")
    (root/"results.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    write_notes(root,data)
    write_index(root,data,primary)
    print("Offline review report",len(rows),"checks",key[:12])


def write_notes(root,data):
    ref = data["groups"]
    lines = [
        "# 受审路线与历史复评 · "+data["kind"],
        "",
        "从 [离线图文索引](index.html) 看逐阶段的图、判词与请求计数。[结构化记录](results.json) 保留各组实现摘要和范围。"
        "本组使用新库、假凭据、独立 HTTPS 收件器和专用测试浏览器。实际服务、真实 LCA 与作者审美均未测。",
        "",
        "主矩阵的后端摘要为 "+data["backend"]+"。各组的 sources.json 保留逐文件 SHA-256。"
        "早期补测使用的不同快照见 results.json 中的 builds。最终交付版本以前一级目录的总验收为准。",
        "",
        "| 项目 | 实测结果 | 证据 |",
        "|---|---|---|",
    ]
    for c in data["checks"]:
        links = " · ".join(f"[{i}]({url})" for i,url in enumerate(c["evidence"],1))
        lines.append(f"| {c['id']} | {c['observed']} | {links} |")
    lines += ["","## A05 注入记录","",
        "[逐项展开旧单、本次结果和账本变化](index.html#inject)。每个新库自带一笔 sample 发布预检。"
        "source 保存此前交付的基线单与候选，current 记录本次是否新建订单及能否领取。"
        "before、after、change 逐项核对新单、交付、失败、授权、账本动作和收发次数。"
        "发送、接收、调度与套接字按进程计数，其余取当前库。纯函数或档案检查没有新订单，外围计数也保持不变。",
        "","## 复测入口","",
        "以下命令从新版程序目录 v2-p07\\v2 执行。仅限本轮指定的独立研发目录和专用空闲端口。"
        "每次使用新的子目录，临时库与证据不可重名复用。GUI 组需要已安装的专用 Playwright 和 Chromium。"
        "独立回环测试需要允许 Windows 连接本机，不能改为外部服务。",
        "","~~~powershell",
        "$repo = (Resolve-Path -LiteralPath ..\\..).Path",
        "$run = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-atelier-v2-p07-' + [Guid]::NewGuid().ToString('N').Substring(0,8)",
        '$tempBase = Join-Path $repo ".local\\$run\\review"',
        '$proofBase = Join-Path $repo "runs\\$run\\review"',
        'New-Item -ItemType Directory -Path $tempBase,$proofBase -ErrorAction Stop | Out-Null',
        "$env:TEMP = $env:TMP = $tempBase",
        "$env:P07_PWSH = (Get-Command pwsh -ErrorAction Stop).Source",
        "$py = '..\\.local\\atelier-v2\\runtime\\python\\python.exe'",
        "$mode = 'matrix'",
        '$trial = $mode + "-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '& $py -I -B -X utf8 tests\\p07_review_accept.py --mode $mode --port 19300 --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        "~~~","","主体测试可将 $mode 换成下表对应项目。离线注入、镜头检查、静态素材和命令行专项使用下面的命令。","",
        "~~~powershell",'$trial = "inject-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '& $py -I -B -X utf8 tests\\p07_review_inject.py --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        '$trial = "scope-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '& $py -I -B -X utf8 tests\\p07_review_scope.py --port 19320 --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        '$trial = "fixed-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '& $py -I -B -X utf8 tests\\p07_review_fixed.py --port 19328 --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        '$trial = "egui-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '& $py -I -B -X utf8 tests\\p07_review_scene_gui.py --port 19326 --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        'foreach ($test in "static","tour","access","owner","text","directory","order") {',
        '    $trial = $test + "-" + [Guid]::NewGuid().ToString("N").Substring(0,10)',
        '    & $py -I -B -X utf8 "tests\\p07_review_$test.py" --port 19308 --temp "$tempBase\\$trial" --out "$proofBase\\$trial"',
        '    if ($LASTEXITCODE -ne 0) { throw $test }',
        '}',
        "~~~","","| 模式 | 本次目录 | 用途 |","|---|---|---|"]
    descriptions = ["A01 至 A04、预算竞争、丢回执、CLI","旧接法、非法末审、硬条件与运行中撤权",
                    "八节点模块与回退","离线注入","历史分支与原票","专用 GUI 复评","素材链与固定原件",
                    "修改和停用预设","修改、恢复、停用及重启用绘图 Skill","连接、模块、模型和副席许可","世界和评审对照许可","冻结与动态素材版本",
                    "私有镜头撤回与发送时序","跨工作流固定原件与发布正例","工作台确认和取消、引导图指纹",
                    "静态素材许可及来源传递","演示的六种结果与三次新决定","逐项外发许可","从空白库试跑并发布",
                    "终端可读的批次与裁切","双协议模型目录","重新编排图序、双人双候选与 selectionId"]
    if "layout" in ref:
        descriptions.append("新增起稿拼接及评委席位复测，复测用 gui 模式")
    if "routing" in ref:
        descriptions.append("26 节点历史接线与新模板复测，复测用 faults 模式")
    if "injection" in ref:
        descriptions.append("逐行核对原单、请求和账本差额，复测用离线注入命令")
    for (mode,folder),brief in zip(ref.items(),descriptions,strict=True):
        name = "checks" if mode in ("inject","injection") else "progress"
        lines.append(f"| {mode} | [{folder}]({folder}/{name}.json) | {brief} |")
    lines += ["","## 开发期反例","",
              "[原模板收件](order02/order.json) 中，单人和双人题的第 3 至 11 棒均未满足编号要求。"
              "底稿偏移、席位无对照仍带图序，以及重画引用旧面部图序均可通过脱敏后的图号、角色和图像摘要复核。"
              "早期 order01 的检查器按来源 ID 合并了两个同源槽位，改按批次位置交叉核对。"
              "复评用原批次 candidates 的 selectionId，重复来源请勿用原件 id 代替。",
              "",
              "保留了修复前的 [旧接口限制](before.json)、[自动写入观察者身份](smoke02/unexpected-receipts.json)、"
              "[返修未继承必要策略](faults01/A08-optional-stop.json)、[预设停用后旧许可复活](preset01/progress.json) 和"
              "[世界许可丢失后重授](reopenworld01/reopen.json)。这些是旧快照的失败证据，已从上表的通过结果中分开。",
              "",
              "私有镜头新增三组交叉复核。修复前 [撤回再开启与发送前撤回](scope01/scope.json) 的两份旧任务各送达一次。"
              "[跨画布固定私有原件](fixed01/fixed.json) 在撤回后仍可通过另行批准普通画布复评，"
              "两次两席共收四件，发布计划显示可发布，未执行发布。"
              "[原外发预演](egui01/browser.json) 未显示附件和金额提示。修复后复核见上表。"
              "合成观察者标记可以出现在作者自己的编辑区，发送材料与接收器检查单独核对。",
              "",
              "[静态素材早期对照](static04/static.json) 有四例预演通过后试跑才拒绝，另两例错误拒绝与素材无关的接收方或用途。"
              "许可专项的 access01 校验把原图摘要与 RGB 缩略图直接相比，测试中途停下。后续按独立转码结果与实收图比较。",
              "",
              "[命令行原版显示](text01/checks.json) 有 5 条非 JSON 命令因视觉票和旧预设字段不兼容而中断。"
              "目录专项 directory01 的模拟器漏判第二页保留的 pageSize，修正测试响应后双协议都已收件。"
              "连接在手动代理和直连之间的切换由独立 QA 组另测，见上级证据目录 qa/model-proxy-route3/proxy.json。",
              "",
              "matrix02 与 faults03 的返修节点名包含冒号，早期 Windows 导出产生了附加流。已逐件核对 SHA-256，"
              "转存为普通 PNG，文件名中的冒号改为连字符，JSON 原始记录保留。上表使用重新完整运行的批次。",
              "",
              "环境在 history03 与 gui04 执行中中断。前者未完成，后者在并排看图后异常退出。"
              "history04 为回环受限的沙箱尝试，客户端错误 10013，未开始任何业务发送，进程核验后结束。"
              "history05 和 gui05 在重新核对相同后端及界面文件摘要后，用两份不同空库重做。"
              "正式计数只取上表所列完整组。具体复核版本见 [results.json](results.json)。"]
    (root/"INDEX.md").write_text("\n".join(lines)+"\n",encoding="utf-8")



def write_index(root,data,primary):
    """Unicode HTML, no fetch or script. Every linked specimen is rechecked locally."""
    groups = data["groups"]
    def local(path):
        assert re.fullmatch(r"[A-Za-z0-9_./-]+",path) and ".." not in path
        assert (root/path).resolve().is_relative_to(root) and (root/path).is_file(),path
        return path
    def link(path,name):
        return f'<a href="{local(path)}">{escape(name)}</a>'
    def png(folder,name,caption,expected=None):
        src=local(folder+"/"+name)
        if expected:
            assert digest((root/src).read_bytes())==expected
        return f'<a class="png" href="{src}"><img alt="{escape(caption)}" src="{src}"></a>'
    def item(folder,name):
        return read(root/groups[folder]/(name+".json"))
    def h(value):
        return f'<code title="{escape(value)}">{escape(value[:12])}</code>'
    def shorten(text):
        return escape(re.sub(r" flaw-[a-f0-9]+-[a-z]+-[A-Z]$","",text))
    def table(head,rows):
        return '<div class="table"><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in head)+'</tr></thead><tbody>'+''.join(
             '<tr>'+''.join('<td>'+str(col)+'</td>' for col in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    def start(section,id_,title,lead):
        return f'<section id="{id_}"><small>{section}</small><h2>{title}</h2><p>{lead}</p>'
    title="受审路线与历史复评"
    css="""
:root{--page:#f5f3ec;--ink:#152d30;--quiet:#506262;--warm:#a54229;--sea:#06635a;--rule:#d2d8d1;--white:#fffefa}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.65 "Microsoft YaHei",system-ui,sans-serif}
main,header>div{max-width:1180px;margin:auto;padding:0 32px}header{color:var(--white);background:#143336;border-top:7px solid #efa873;padding:40px 0 32px}
header p{color:#dfece3;max-width:57em}nav{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}
nav a{display:inline-block;color:white;text-decoration:none;border:1px solid #678680;padding:6px 15px;border-radius:2em;font-size:14px}
nav a:hover,nav a:focus{background:#325855}a{color:var(--sea);text-underline-offset:3px;overflow-wrap:anywhere}
a:hover{color:var(--warm)}nav a:hover{color:white}h1,h2,h3,p,figure{margin:0}h1{font-size:clamp(27px,4vw,46px);letter-spacing:.03em}h2{font-size:clamp(21px,2.5vw,28px)}h3{font-size:18px;margin-bottom:5px}
section{padding:36px 0;border-bottom:1px solid var(--rule)}section>p{max-width:60em;color:var(--quiet);margin:7px 0 19px}
small{color:var(--warm);font-size:13px;letter-spacing:.1em;font-weight:700}header small{color:#f8bc8b}
.grid,.pair,.trio,.metrics{display:grid;gap:12px;grid-template-columns:repeat(5,minmax(0,1fr))}
.pair{grid-template-columns:1fr 1fr}.trio{grid-template-columns:repeat(3,minmax(0,1fr))}.metrics{grid-template-columns:repeat(4,minmax(0,1fr));margin-top:22px}
figure,.box,.metrics div{background:var(--white);border:1px solid var(--rule);border-radius:12px;padding:12px;min-width:0;overflow-wrap:anywhere}
figure{font-size:14px}figcaption{padding:9px 2px 2px}figcaption p,.muted{color:var(--quiet)}.metrics div{padding:15px 20px 17px;font-size:14px}.metrics b{font-size:24px;display:block;color:var(--sea)}
.png{display:block}img{display:block;width:100%;height:auto;border-radius:6px;background:#f3ece3}
code{font:13px/1.4 Consolas,monospace;word-break:break-all}.ok{color:var(--sea)}.no{color:var(--warm)}
.table{overflow:auto;margin:12px 0 16px;border:1px solid var(--rule);border-radius:9px;background:var(--white)}
table{width:100%;border-collapse:collapse;font-size:14px;min-width:620px;text-align:left}th,td{padding:10px 13px;border-bottom:1px solid #e3e6dd;vertical-align:top}th{background:#e2ebe5;color:#25534d;white-space:nowrap}tr:last-child td{border:0}
details{margin-top:12px;padding:11px 16px 12px;border:1px solid var(--rule);border-radius:9px;background:var(--white)}summary{cursor:pointer;color:#224f4b;font-weight:700}summary+p,summary+.grid,summary+.pair{margin-top:12px}
details p,.box p{font-size:14px}details>p+p{margin-top:4px}footer{padding:24px 0 50px}.note{font-size:14px;color:var(--quiet);margin:15px 0 0}
@media(max-width:900px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}.metrics{grid-template-columns:1fr 1fr}}
@media(max-width:600px){main,header>div{padding:0 16px}.grid,.trio,.pair{grid-template-columns:1fr}.metrics div{padding:10px}.metrics b{font-size:19px}section{padding:22px 0}header{padding:24px 0}}
@media print{header{background:white;color:black}header p{color:var(--quiet)}nav,footer{display:none}figure,tr,details{break-inside:avoid}section{padding:15px 0}.table{overflow:visible}}
"""
    parts=['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">""",
           '<title>'+title+' · Atelier</title><style>'+css+'</style></head><body id="top"><header><div>',
           '<small>ATELIER　/　P07　　　'+escape(data["kind"])+'　　　后端摘要 '+h(data["backend"])+'</small>',
           '<h1>'+title+'</h1>',
           '<p>一张图会经过哪些检查，评委拒绝后发生什么？每张图来自本机合成程序，判词由收件器按场景返回。点击图片看原件，展开各节比对收件与裁决。</p>',
           '<nav><a href="#stages">五张原稿</a><a href="#compare">修复前后</a><a href="#order">附件图序</a><a href="#ledger">收件与预算</a><a href="#inject">定点注入</a><a href="#unknown">无法判断</a><a href="#history">只换评委</a><a href="#scope">镜头授权</a><a href="#owner">空库发布</a><a href="#checks">完整证据</a></nav></div></header><main>',
           '<div class="metrics"><div><b>6 / 8 / 11</b>主线 / 返修 / 兜底收件</div><div><b>5 / 3 / 0</b>对应未用预留</div><div><b>0 次绘制</b>12 条 CLI 与 API 历史分支</div><div><b>0 次真实调用</b>真实费用和画质未测</div></div>']
    def gallery(folder,trial):
        result=item(folder,trial)
        names={"draft":"起稿","main":"主线精修","repair":"返修","rebuild":"兜底起稿","fallback":"兜底精修"}
        batches={b["stage"]:b for b in result["batches"]}
        parts.append('<div class="grid">')
        for i,frame in enumerate(result["frames"],1):
            label=names[frame["role"]]
            batch=batches.get(frame["role"])
            panel=png(groups[folder],frame["file"],label,frame["sha256"])
            parts.append(f'<figure>{panel}<figcaption><b>0{i}　{label}</b>')
            if batch:
                candidate=batch["decision"]["candidateResults"][0]
                assert batch["candidates"][0]["sha256"]==frame["sha256"]
                parts.append('<p class="'+('ok' if batch["accepted"] else 'no')+'">'+escape(candidate["reason"])+'</p>')
                parts.append('<p>'+shorten(candidate["opinions"][0])+'</p>')
            else:
                first="原镜头、导演建议和两张参考图。" if "routing" not in groups else "导演建议和两张参考图。"
                parts.append('<p>'+(first if i==1 else '读取原镜头与缺陷，重排底稿。')+'</p>')
            parts.append(f'<p>书脊横坐标 {frame["firstSpineX"]}　</p>'+h(frame["sha256"])+'</figcaption></figure>')
        parts.append('</div>')
        rows=[]
        for b in result["batches"]:
            for i,seat in enumerate(b["seats"],1):
                verdict=seat["checks"]["A"]["required"]
                rows.append((STAGE[b["stage"]]+" "+str(i),seat.get("scores",{}).get("A","全拒"),
                        {"pass":"通过","fail":"不合格","unknown":"未知"}[verdict],
                        shorten(seat["reasons"]["A"]),h(seat["input"]["candSha"][0]),h(b["ticketsHash"])))
        parts.append('<details><summary>逐席意见、匿名图与票据摘要</summary>')
        parts.append(table(("阶段与席位","分数","必要项","合成判词","匿名图","同批票据"),rows))
        parts.append('<p>表格省略了故障追踪随机码。'+link(groups[folder]+"/"+trial+".json","完整记录含随机码和匿名映射")+'</p></details>')
    parts.append(start("01　·　A03 / A04","stages","从主线拒绝到兜底入选",
            "先看五张角色情景标记图。图中首条书脊从起稿的 32 移到主线精修的 43，再回到 32。横坐标按 640 像素宽折算，变化由测试刻意制造。"))
    gallery("matrix","A03")
    parts.append('<p class="note">末审看到 1024 × 672 匿名稿，选中的是 '+link(groups["matrix"]+"/A03-source.png","3360 × 2205 原图")+'。RC1 只交付 '+link(groups["matrix"]+"/A03.png","3200 × 2100 PNG")+'。独立缩放重算通过。</p>')
    parts.append('<details><summary>A04 反例　末席全拒，保留中间图，公共订单没有交付</summary>')
    gallery("matrix","A04")
    parts.append('</details></section>')
    parts.append(start("02　·　A1","compare","拒稿意见在哪一棒消失",
            "把同一段合成镜头分别送往旧接法和新路线。旧接法由历史脚本的连线重建。两次都经过真实的隔离传输，参考图和文字都是合成材料。"))
    parts.append('<div class="pair">')
    routing="routing" if "routing" in groups else "faults"
    layout="layout" if "layout" in groups else "gui"
    for label,title in [("A1-original","旧接法　10 次收件"),("A1-fixed","受审路线　11 次收件")]:
        record=item(routing,label)
        frame=record["frames"][-1]
        fig=png(groups[routing],frame["file"],title,frame["sha256"])
        desc=("重画和精修都收到原拒稿。精修后直接交付，缺少对应末审。" if frame["critique"] else
              "重画收到拒稿。精修保留底稿、镜头和局部目标，最终候选再经末审。")
        parts.append(f'<figure>{fig}<figcaption><h3>{title}</h3><p>{desc}</p>'+link(groups[routing]+"/"+label+"-receipts.json","查看逐次收件")+'</figcaption></figure>')
    parts.append('</div><p class="note">这些标记只能说明传输路径和检查是否存在，无法单独解释历史联调中真实画面的变化。'
                 +link(groups[routing]+"/A1-wiring.json","对照连线与节点")+'</p></section>')
    parts.append(start("02B　·　A1 / B2","order","图号是否真的指向那张图",
        "26 节点模板在起稿与精修两棒保留原镜头。收件器直接解析 OpenAI 兼容协议的表单或多模态消息、Google 原生的图文分段，"
        "再按合成素材的印记和图像摘要核对。23 次实收、85 张附件逐项相符。若上面的原稿证据属于开发早期版本，请以这里的图序专测为准。"))
    names=["文字导演","主线起稿","主线精修","初审第 1 席","初审第 2 席","初审第 3 席","定向返修","返修复审","兜底起稿","兜底精修","兜底末审"]
    def slot(value):
        purpose={"candidate":"候选","draft":"底稿","wide":"场景","actor":"人物","face":"脸部"}[value["role"]]
        who="".join({"one":"甲","two":"乙","room":""}[token] for token in value["identities"])
        return str(value["number"])+" "+who+purpose+escape(value["alias"])
    for case,title in (("one","单人 · 底稿在前，人物、脸部与场景分棒使用"),
                       ("two","双人 · 底稿在后，初审两张候选，评委不收场景对照")):
        rows=[]
        for name,receipt in zip(names,item("order",case+"-receipts"),strict=True):
            order=receipt["order"]
            fields="　".join(slot(x) for x in order["labels"]) or "无图片"
            who="Google" if receipt["protocol"]=="google" else "OpenAI 兼容"
            inline="逐图一致" if order["inlines"] else "—"
            rows.append((receipt["index"],name,who,fields,inline,h(receipt["promptHash"])))
        parts.append('<details><summary>'+title+'</summary>'+table(("次序","步骤","协议","实际编号与身份","内联标签","文字摘要"),rows))
        parts.append('<p>'+link(groups["order"]+"/"+case+"-receipts.json","修复后收件与图像摘要")+"　"+
                     link("order02/"+case+"-receipts.json","修复前收件")+"　"+
                     link(groups["order"]+"/order.json","逐项比对报告")+'</p></details>')
    parts.append('<p class="note">旧路线曾把精修的第一张写成面部图和底稿，也曾给不收对照的初审席发送旧图序。'
                 '现在只按每次实际附件生成一套编号。双人题的两张候选故意复用同一原稿。命令行从当前批次选择第二个 '
                 '<code>selectionId</code>，复评实际只收到一张匿名候选和四张对照，新增绘制为零。'+
                 link(groups["order"]+"/progress.json","查看复评选择与超长输入拦截")+'</p>')
    parts.append('<div class="pair">')
    for filename,title in (("A1-author-brief.png","起稿预览显示原题、导演建议和已完成状态"),
                           ("B2-two-estimate.png","模型席连续填写，准则逐席核对")):
        parts.append('<figure>'+png(groups[layout],filename,title)+'<figcaption>'+title+'</figcaption></figure>')
    parts.append('</div><p class="note">两种漏填席位的操作均未发起预演或发送。连续填写后，两份不同的准则与实际收件摘要相同。'
                 +link(groups[layout]+"/gui.json","查看端口和席位核验")+'</p></section>')
    parts.append(start("03　·　A3 / A4","ledger","最坏预留与实际收件",
            "每轮先按最坏路径预留 11 次动作。已送出但未知的 1 次仍占额度。下表各行是独立订单，HTTP 和 CLI 分别验证过兜底。"))
    rows=[]
    for group,case,title in [("matrix","A01","主线通过"),("matrix","A02","返修通过"),("matrix","A03","兜底通过"),
                             ("matrix","A03-CLI","命令行领取"),("matrix","A04","末席全拒"),
                             ("faults","A04-malformed","末审输出非法"),("faults","A06-mid","撤销评审"),
                             ("faults","A06-mid-restore","撤销素材再重授"),("matrix","A07","丢失回执")]:
        record=item(group,case)
        ledger=record["actionStates"]
        rows.append((link(groups[group]+"/"+case+".json",case),title,record["receiptCount"],ledger.get("confirmed",0),
                     ledger.get("released",0),ledger.get("unknown",0),record["state"],link(groups[group]+"/"+case+"-receipts.json","收件")))
    parts.append(table(("实测","场景","收件","确认","释放","未知","终态","详情"),rows))
    parts.append('<p>仅余 10 次时直接拒单，零收件。8 单争抢 11 次额度时，1 单受理，7 单返回 429。A07 重启后只核对原单，HTTP 与 CLI 都返回 unknown。'
                 +link(groups["matrix"]+"/progress.json","查看竞争、重启和账本快照")+'</p>')
    parts.append('<details><summary>A03 的 11 次 HTTPS 请求与图片顺序</summary>')
    rows=[]
    for r,c in zip(item("matrix","A03-receipts"),primary["receiptChecks"],strict=True):
        roles=[{"face":"面部","actor":"人物","wide":"全景","main":"精修","draft":"起稿","repair":"返修",
                "rebuild":"重画","fallback":"兜底"}[x["role"]] for x in r["images"]]
        rows.append((r["index"],escape(c["node"]),r["protocol"]," → ".join(roles) or "无图",
                     "含" if r["hasCritique"] else "无",f'{r["bodyBytes"]:,}',h(r["bodyHash"])))
    parts.append(table(("序","节点","协议","按接收顺序","拒稿","字节","正文摘要"),rows))
    parts.append('<p>Google 原生与 OpenAI 兼容格式均由本机 HTTPS 程序接收。只保存摘要、图像顺序和关键标记。</p></details></section>')
    injection="injection" if "injection" in groups else "inject"
    injections=item(injection,"checks")[:-1]
    baseline=next(x["audit"]["current"] for x in injections if x["case"]=="baseline")
    parts.append(start("03B　·　A05","inject","换图、沿用旧票或缺少原件时，还能领图吗？",
        "5 次故障试跑都在预期节点停止，领取接口均拒绝。另有 12 次在创建新订单前拒绝。"
        "这组只用本机程序，未发出网络请求。新库自带的 sample 预检与 3 次成功对照单分开统计。"))
    parts.append('<p>基线单 '+h(baseline["run"])+' 交付第 2 稿 '+h(baseline["sha256"])+
                 '。暂时移走其原始文件、规范化图片或未选中的第 3 稿，分别做预检与历史复用校验。'
                 '6 次均拒绝，恢复原件后都能重新核验。</p>')
    parts.append('<details><summary>逐项检查 25 条本机结果、原单与本次增量</summary>'
                 '<p>有原单时，第一行显示原运行，第二行显示被检查的候选。未创建订单的检查显示入口。'
                 '纯函数和档案校验的交付、请求与账本不适用，外围计数保持不变。</p>')
    rows=[]
    for record in injections:
        audit=record["audit"]
        origin=audit["source"] or {}
        current=audit["current"]
        change=audit["change"]
        old=(h(origin["run"])+"<br>"+h(origin["targetCandidate"]) if origin.get("run") else
             ("档案<br>"+h(origin["sha256"]) if origin else "—"))
        received=(h(current["run"]) if current["run"] else "未建单" if audit["scope"]=="检查" else "不适用")
        if current["delivery"] is None:
            delivered=cost="不适用"
        else:
            delivered="已领" if current["delivery"] else "无"
            cost=f'{change["sends"]} / {change["actions"]}'
        place=escape(audit["observedNode"] or audit["check"])
        result=escape(record.get("observed",current["state"]))
        rows.append((escape(record["case"]),old,received,place,result,delivered,cost))
    parts.append(table(("用例","原单 / 候选","本次运行","节点或检查入口","实测结果","新交付","发送 / 动作增量"),rows))
    parts.append('<p>'+link(groups[injection]+"/checks.json","查看前后计数、候选与复测入口")+'</p></details></section>')
    parts.append(start("04　·　A08","unknown","同一主线原图，99 分也可能不合格",
            "在普通够书题与指定第六层的题里，主线候选原件逐字节相同。收件器按要求返回不同的必要项判定。即使两次都是 99 分，后者仍须转入返修并最终拒绝。"))
    rows=[]
    for tag,title in [("ordinary","仅够书"),("sixth","指定第六层"),("required","必要项未知"),("optional","偏好未知可继续"),("optional-stop","偏好未知须暂停")]:
        name="A08-"+tag
        d=item("faults",name)
        batch=d["batches"][0]
        row=batch["decision"]["candidateResults"][0]
        rows.append((link(groups["faults"]+"/"+name+".json",title),h(batch["candidates"][0]["sha256"]),
                     row["score"],escape(row["reason"]),d["state"]))
    parts.append(table(("限制","主线原件","分数","主线裁决","终态"),rows))
    parts.append('</section>')
    parts.append(start("05　·　B1 / B2","history","只看旧稿、重算或更换评委",
           "下面三张为同批原件。换参考图、移动画布节点、切换发布版本并重启工作区后，重新指定原单和批次。汇总只读原票，换评委只发送新评审。"))
    parts.append('<div class="trio">')
    for i,row in enumerate(item("history","three")["originals"][0]["candidates"],1):
        fig=png(groups["history"],"three-"+str(i)+".png","旧批次原件 "+str(i),row["sha256"])
        parts.append(f'<figure>{fig}<figcaption>原件 {i}　{h(row["sha256"])}</figcaption></figure>')
    parts.append('</div>')
    rows=[]
    for entry in item("history","progress"):
        if not entry["item"].startswith("B1-") or not entry.get("child"):
            continue
        label=entry["item"]
        rows.append((link(groups["history"]+"/"+label+".json",label),entry["batch"],entry["counts"]["draws"],
                     entry["counts"]["judges"],entry["receipts"],entry["state"]))
    parts.append('<details><summary>12 条历史分支　7 次换评委，5 次只改汇总</summary>')
    parts.append(table(("分支","原批次节点","绘制","评审","收件","结果"),rows))
    parts.append('<p>每个分支的原图哈希与票据可追溯至旧单。'+link(groups["history"]+"/progress.json","查看版本变动与零收件反例")+'</p></details>')
    parts.append('<h3 style="margin-top:20px">浏览器里的操作</h3><div class="pair">')
    for tag,title in [("pair","主线与兜底放大对照"),("two-estimate","双席复评前的预演"),
                     ("weights-result","加权汇总，零绘制和零评审"),("all-reject-result","全拒后原记录仍保留")]:
        fig=png(groups["gui"],"B2-"+tag+".png",title)
        parts.append(f'<figure>{fig}<figcaption>{title}</figcaption></figure>')
    parts.append('</div><p class="note">'+link(groups["gui"]+"/gui.json","独立浏览器自动化记录")+
                 '。这是代理实际点击的证据，真实作者未参与评价。</p></section>')
    scope = {r["case"]:r for r in item("scope","scope")}
    egui = item("egui","browser")
    parts.append(start("06　·　镜头授权","scope","从本机工作台到收件器",
                 "先核对项目使用范围，再逐次核对实际发送的文字、图像、收件地址和次数。"
                 "本次只在全新浏览器和合成工作区中操作，图像由回环收件器返回。"))
    parts.append('<div class="pair">')
    for tag,title in [("01-review","使用范围需要主动勾选并保存"),("02-estimate","提示金额未知、目标、尺寸与附件指纹"),
                      ("03-recipient","提示词用摘要核对，截图已遮蔽正文"),("04-history","确认后只有一笔回执")]:
        fig=png(groups["egui"],tag+".png",title)
        parts.append(f'<figure>{fig}<figcaption>{title}</figcaption></figure>')
    parts.append('</div><p class="note">取消预演时为 0 次。再次核对并确认后共 1 次。'
                 '浏览器预览图为 1200 × 800，'+str(egui["disclosure"]["previewBytes"])+' 字节，摘要 '+
                 h(egui["guide"])+'。浏览器提示词摘要 '+h(egui["disclosure"]["shownPromptHash"])+'。两者均与 '+
                 link(groups["egui"]+"/receipt.json","实际收件记录")+' 相同。'+
                 link(groups["egui"]+"/05-withdrawn.png","查看收回后的编辑区")+'。</p>')
    rows=[]
    for case,title in [("localHistory","本机三席交付后尝试外发复评"),("fresh","确认本次绘制"),
                       ("withdraw","收回后使用旧预演"),("stale","恢复后使用未消费的旧预演"),
                       ("spent","恢复后使用已消费的旧预演"),("restored","重新预演并授权"),
                       ("beforeFinalGate","接单后、首字节发送前收回"),("regrantBeforeFinalGate","发送前收回并立即恢复"),
                       ("afterGate","再做一次当前修订的新预演")]:
        info=scope[case]
        verdict="scene_local" if case=="localHistory" else info.get("code") or info["state"]
        observed=info["receipts"]
        ref=groups["scope"]+"/"+(case+"-receipts.json" if observed else "scope.json")
        rows.append((escape(title),escape(verdict),str(observed),link(ref,"记录")))
    parts.append('<details><summary>授权变化前后，检查九种操作</summary>')
    parts.append(table(("操作","结果","收件","证据"),rows))
    parts.append('<p>两项发送时序试验使用测试进程的审计事件暂停，确认新修订保存成功后继续。'
                 '两次都在发送前释放预留。已经发送的内容无法追回。</p></details>')
    parts.append('<p class="note">修复前的反例供对照 · '+link("scope01/scope.json","旧许可再次生效")+
                 ' · '+link("fixed01/fixed.json","普通画布固定私有原件")+
                 ' · '+link(groups["fixed"]+"/fixed.json","修复后固定被阻止")+
                 ' · '+link(groups["fixed"]+"/positive.json","普通原件复评与主线发布计划")+'</p></section>')
    parts.append(start("07　·　作者命令","owner","从空库接通到领图",
            "测试库没有任何服务商或素材。通过作者 CLI 录入两个合成连接、四个模型和四份已采用的素材，"
            "再编辑 26 个节点的受审模板。只在实验室的 HTTPS 接收器内演练授权、发布和领取。"))
    proof=next(x for x in item("owner","progress") if x["item"]=="pass")
    parts.append('<div class="pair"><figure>'+png(groups["owner"],"published.png","公开领取的合成 PNG")+
                 '<figcaption>主线交付 · 合成测试图　'+h(proof["image"])+'</figcaption></figure><div class="box">'+
                 '<h3>哪些操作真正发了请求</h3><p>缺少评审许可时预演停止。明确许可后，试跑走完兜底，收件 11 次。'
                 '发布不增加动作。用 Render CLI 下新单，主线收到 6 次请求，释放 5 次。复查原单不重复发送，'
                 '最后只登记为候选。</p><p>'+link(groups["owner"]+"/calls.json",str(proof["cliCalls"])+" 次命令记录")+
                 '　'+link(groups["owner"]+"/trial-receipts.json","试跑收件")+
                 '　'+link(groups["owner"]+"/published-receipts.json","公开单收件")+'</p></div></div>')
    tours=[]
    for label,cn in [("main","初审通过"),("repair","返修通过"),("fallback","兜底通过"),("reject","全部拒绝"),
                     ("unknown","关键项未知"),("optional","偏好未知"),("rereview","本机复评"),
                     ("aggregate","重算权重"),("threshold","门槛调至 99")]:
        run=item("tour",label)
        count=run["counts"]
        tours.append((link(groups["tour"]+"/"+label+".json",cn),count["draws"],count["judges"],count["aggregations"],
                      "已交付" if run["state"]=="delivered" else "无合格稿"))
    parts.append('<details><summary>另看工作台的六种模拟与三次只读原稿复跑 · 全部零收件</summary>'
        '<p>以下为独立测试库中的本机评委与程序绘制，席次不消耗模型额度。模型协议演练的请求数见上方。</p>'+
        table(("本机条件","绘制","席次","汇总","结果"),tours)+'</details></section>')
    parts.append(start("08　·　核查","checks","完整证据与复测办法",
           "主组快照与早期补测的版本摘要分开保存。点击证据序号打开当时的记录，最终交付状态以总验收为准。"))
    rows=[]
    for c in data["checks"]:
        links="　".join(link(path,str(i)) for i,path in enumerate(c["evidence"],1))
        rows.append((escape(c["id"]),escape(c["observed"]),links))
    parts.append(table(("项目","观察","证据"),rows))
    parts.append('<p>'+link("INDEX.md","复测说明与已修复反例")+'　'+link("results.json","逐项结果与实现摘要")+'</p></section>')
    parts.append('<footer><a href="#top">回到页首</a>　·　只读离线材料　·　真实模型、真实 LCA、艺术采用均未测</footer></main></body></html>')
    (root/"index.html").write_text("\n".join(parts)+"\n",encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--select",action="append",default=[],metavar="GROUP=FOLDER")
    parser.add_argument("--label",default="隔离开发复测")
    opts=parser.parse_args()
    assert not sys.flags.optimize
    main(opts)

