"""Offline author operations for continuous shots and local visual assets."""
from __future__ import annotations

import base64
import json
import time

from .common import check, sha
from .control import call
from .proof_nodes import OUTCOMES
from .scene_cli import _export
from .scene_patch import PARTS, STATES

GROUPS = {
    "compare": "冻结同一镜头，匿名比较本机路线",
    "strip": "按选择的镜头预演、启动、查询和续跑",
    "patch": "从合成画面截取局部，建立或撤回视觉版本",
}


def register(command, number):
    for op,label in (("plan","预演独立离线对照"),("new","按原预演建题并试跑各路线")):
        p=command("compare "+op,label)
        p.add_argument("id",help="场景项目 ID")
        p.add_argument("--rev",type=number,required=True)
        p.add_argument("--shot",required=True)
        p.add_argument("--variant",default="C",choices=list("ABCD"))
        p.add_argument("--route",action="append",required=True,metavar="FLOW@REV[/OUTCOME]",
                       help="可重复两到三次，如 shot_audit@1/fallback")
        if op=="new":
            p.add_argument("--round",required=True,help="预演返回的对照编号")
            p.add_argument("--approval",required=True)
    for op,label in (("show","只看原题状态和匿名序号"),("image","保存去标记的匿名 PNG"),
                     ("vote","独立记录选择并揭示路线"),("report","查看或导出已揭示的路线报告")):
        p=command("compare "+op,label,wait=op=="show")
        p.add_argument("id",help="匿名对照编号")
        if op=="vote":
            p.add_argument("--expect",required=True,type=number)
            p.add_argument("--choice",required=True,choices=("A","B","C","reject_all","abstain"))
            p.add_argument("--source",required=True,choices=("author","simulated"))
            p.add_argument("--note",default="")
        if op=="image":
            p.add_argument("--alias",required=True,choices=("A","B","C"))
            p.add_argument("--file",required=True)
        if op=="report":
            p.add_argument("--file")
    for op,label in (("list","列出匿名对照"),("summary","分开统计已评分、全部不选、弃权和未作答")):
        p=command("compare "+op,label)
        p.add_argument("--project")
    p = command("strip list", "查看指定项目或本库近期连续试跑")
    p.add_argument("--project")
    for op, label in (("plan", "校验镜头与画布，生成预演摘要"),
                      ("create", "按预演摘要建清单，不启动试跑")):
        p = command("strip "+op, label)
        p.add_argument("id", help="场景 ID")
        p.add_argument("--rev", required=True, type=number)
        p.add_argument("--shot", dest="shots", action="append", required=True, help="可重复，按场景顺序执行")
        p.add_argument("--flow", default="shot_card")
        p.add_argument("--flow-rev", type=number)
        p.add_argument("--variant", default="C", choices=list("ABCD"))
        p.add_argument("--outcome", default="main", choices=OUTCOMES)
        p.add_argument("--case", action="append", default=[], help="单幕模拟条件，如 take=reject")
        if op == "create":
            p.add_argument("--approval", required=True)
    for op, label in (("show","查询清单，不推进游标"), ("next","启动下一幕，不自动重试")):
        p = command("strip "+op, label, wait=True)
        p.add_argument("id",help="清单编号")
        if op == "next":
            p.add_argument("--expect", type=number, required=True)
            p.add_argument("--index", type=int, required=True, help="清单 next 字段，从 0 开始")
    p = command("strip export", "按指定场景修订保存脱机镜头表（含可导入副本）")
    p.add_argument("id", help="场景 ID")
    p.add_argument("--rev", type=number, required=True)
    p.add_argument("--file", required=True, help="新的 .html 文件")
    p = command("patch list", "查看局部版本列表")
    p.add_argument("--project")
    p = command("patch new", "从本机合成原件框选局部")
    p.add_argument("run")
    p.add_argument("--name", required=True)
    p.add_argument("--box", metavar=("X","Y","W","H"), type=int, nargs=4, required=True)
    p.add_argument("--note", default="")
    p.add_argument("--target", help="已入选的物件或地点 ID")
    for op, label in (("show","查看版本与变更范围"), ("image","保存原图、原框、局部或合成 PNG"),
                      ("revise","调色或替换为另一局部资产"), ("revoke","撤回复用，历史仍可读"),
                      ("switch","按指定历史版本建立新修订"), ("proposal","保存未提交的只读候选提案")):
        p = command("patch "+op,label)
        p.add_argument("id", help="资产 ID")
        if op in ("show","image"):
            p.add_argument("--rev",type=number)
        else:
            p.add_argument("--expect",type=number,required=True)
        if op == "revise":
            choice=p.add_mutually_exclusive_group(required=True)
            choice.add_argument("--colour", help="如 '#A04830'")
            choice.add_argument("--replacement", help="同一目标可用的资产 ID")
            p.add_argument("--strength", type=float)
            p.add_argument("--source-rev",type=number)
            p.add_argument("--note",default="")
        elif op == "switch":
            p.add_argument("--target-rev",type=number,required=True)
        elif op == "image":
            p.add_argument("--part",choices=PARTS, default="result")
            p.add_argument("--file",required=True)
        elif op == "proposal":
            p.add_argument("--description",required=True)
            p.add_argument("--file",required=True)
    for op,label in (("adoption","查看整张图的采用记录"), ("adopt","另记整张图的采用决定，不改视觉版本")):
        p=command("patch "+op,label)
        p.add_argument("run")
        if op == "adopt":
            p.add_argument("--expect",type=int,required=True,help="首次填 0")
            p.add_argument("--state",required=True,choices=STATES)
            p.add_argument("--source",choices=("author","simulated"),required=True)
            p.add_argument("--note",default="")


def strip(a,op):
    from .cli import flow
    def do(key, params):
        return call("/api/scene/strip/"+key,params)
    if op == "list":
        return do(op,{"id":a.project} if a.project else {})
    if op == "export":
        data=call("/api/scene/montage",dict(id=a.id,rev=a.rev))
        return dict(_export(a.file, ".html", data["html"].encode("utf-8")),
                    count=data["count"],digest=data["digest"])
    if op in ("plan", "create"):
        cases={}
        for entry in a.case:
            name,sep,value=entry.partition("=")
            check(sep and name in a.shots and name not in cases and value in OUTCOMES,
                  "请对已选镜头使用一条 镜头ID=模拟条件。","case")
            cases[name]=value
        revision=flow(a.flow,expect=a.flow_rev)["rev"]
        args=dict(id=a.id,rev=a.rev,shots=a.shots,flow=a.flow,flowRev=revision,
                  variant=a.variant,outcome=a.outcome,cases=cases)
        return do(op, args if op=="plan" else dict(plan=args,approval=a.approval))
    params={"id":a.id}
    end=time.monotonic()+a.wait
    row=do(op,params if op=="show" else dict(params,rev=a.expect,index=a.index))
    while row["state"] in ("queued","running","accepted","pending") and time.monotonic()<end:
        time.sleep(.3)
        row=do("show",params)
    return row


def patch(a,op):
    def do(key, data):
        return call("/api/patch/"+key,data)
    if op=="list":
        return do(op,dict(project=a.project) if a.project else {})
    if op=="new":
        data=dict(run=a.run,name=a.name,box=a.box,note=a.note)
        if a.target is not None:
            data["target"]=a.target
        return do(op,data)
    if op=="adoption":
        return do(op,dict(run=a.run))
    if op=="adopt":
        return do(op,dict(run=a.run,rev=a.expect,state=a.state,source=a.source,note=a.note))
    ref={"id":a.id}
    if op in ("show","image"):
        if a.rev is not None:
            ref["rev"]=a.rev
        if op=="show":
            return do("get",ref)
        image=do(op,dict(ref,part=a.part))
        raw=base64.b64decode(image["png"],validate=True)
        check(sha(raw)==image["sha256"],"图像摘要不符。","file")
        return dict(_export(a.file,".png",raw), width=image["width"],height=image["height"])
    ref["rev"]=a.expect
    if op=="switch":
        ref["targetRev"]=a.target_rev
    elif op=="revise":
        ref["note"]=a.note
        if a.replacement:
            check(a.source_rev and a.strength is None,"替换请仅指定来源 ID 与 --source-rev。")
            ref["replacement"]=dict(id=a.replacement,rev=a.source_rev)
        else:
            check(a.source_rev is None,"调色时请移除 --source-rev。")
            ref["colour"]=a.colour
            if a.strength is not None:
                ref["strength"]=a.strength
    elif op=="proposal":
        data=do(op,dict(ref,description=a.description))
        raw=(json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode("utf-8")
        return dict(_export(a.file,".json",raw),submitted=False,worldWrite=False)
    return do(op,ref)


def compare(a,op):
    from .cli import number
    def do(body):
        return call("/api/compare/"+op,body)
    if op in ("list","summary"):
        return do(dict(project=a.project) if a.project else {})
    if op in ("plan","new"):
        routes=[]
        for text in a.route:
            stem,_,outcome=text.partition("/")
            flow,sep,rev=stem.partition("@")
            check(sep and (outcome or "main") in OUTCOMES,"路线请使用 草稿@修订 或 草稿@修订/模拟条件。")
            routes.append(dict(flow=flow,rev=number(rev),outcome=outcome or "main"))
        plan=dict(id=a.id,rev=a.rev,shot=a.shot,variant=a.variant,routes=routes)
        return do(plan if op=="plan" else dict(id=a.round,approval=a.approval,plan=plan))
    if op=="show":
        end=time.monotonic()+a.wait
        reply=do(dict(id=a.id))
        while reply["state"]=="pending" and time.monotonic()<end:
            time.sleep(.4)
            reply=do(dict(id=a.id))
        return reply
    if op=="image":
        p=do(dict(id=a.id,alias=a.alias))
        return _export(a.file,".png",base64.b64decode(p["png"],validate=True))
    if op=="vote":
        return do(dict(id=a.id,rev=a.expect,source=a.source,choice=a.choice,note=a.note))
    result=do(dict(id=a.id))
    if a.file:
        return _export(a.file,".json",(json.dumps(result,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
    return result


def execute(a):
    group,op=a.key.split()
    return {"patch": patch, "strip": strip, "compare":compare}[group](a,op)
