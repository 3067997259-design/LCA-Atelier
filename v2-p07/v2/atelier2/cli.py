"""Chinese author CLI. Only the local author API can write a graph or launch a run."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

from . import provider_cli, semantic_cli, scene_cli, bench_cli
from .catalog import interface
from .common import (Fault, RUN_ID, atomic, check, encode, fail, identifier,
                     parse, plain, sha)
from .control import call
from .graph import NAMES, difference, normalize, portable


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        for flag in ("--expect", "--epoch"):
            if flag in message:
                fail(f"请提供 {flag} 和当前编号。先查看 flow list 或 release list。",
                     "revision_required" if flag == "--expect" else "epoch_required")
        fail(f"参数不正确。请查看 {self.prog} --help。", "args")


def number(raw):
    check(re.fullmatch("[1-9][0-9]{0,9}", raw) and int(raw) <= 2_147_483_647,
          "编号或等待秒数必须是有效正整数。", "number")
    return int(raw)


def parser():
    root = Parser(prog="atelier.cmd", description="画室 · 本机作者命令。任意命令后加 --json 可获得结构化回执。")
    groups = root.add_subparsers(title="操作", required=True)
    menus = {}
    for name, help_text in [
        ("flow", "草稿、修订、换段、校验与预演"), ("node", "查询节点和编辑参数"),
        ("edge", "按端口接线或断线"), ("run", "试跑、历史、重评与汇总"), ("release", "发布记录与回切"),
        *provider_cli.GROUPS.items(),
        *semantic_cli.GROUPS.items(),
        *bench_cli.GROUPS.items(),
    ]:
        sub = groups.add_parser(name, help=help_text, description=help_text)
        menus[name] = sub.add_subparsers(title="命令", required=True)

    def command(key, description, *, flow=False, edit=False, epoch=False, wait=False):
        group, verb = key.split()
        cmd = menus[group].add_parser(verb, help=description, description=description)
        cmd.set_defaults(key=key)
        if flow or edit:
            cmd.add_argument("flow", help="草稿 ID")
        if edit:
            cmd.add_argument("--expect", type=number, required=True, help="已读的草稿修订号，必填")
        if epoch:
            cmd.add_argument("--epoch", type=number, required=True, help="发布入口当前切换编号，必填")
        if wait:
            cmd.add_argument("--wait", type=number, nargs="?", const=60, default=0,
                             help="轮询至终态，单独写 --wait 默认等 60 秒")
        return cmd

    command("flow list", "列出草稿、修订及当前发布版")
    p = command("flow new", "从空白、模板或指定草稿修订创建新图")
    p.add_argument("name", help="新草稿中文名称")
    p.add_argument("--id", help="新草稿 ID，省略则自动生成")
    init = p.add_mutually_exclusive_group()
    init.add_argument("--template", choices=NAMES, help="预置模板，默认 blank")
    init.add_argument("--source", help="复制已有草稿 ID，需要 --expect")
    p.add_argument("--expect", type=number, help="指定来源草稿的当前修订号")
    p = command("flow show", "查看草稿和完整连线，可导出本机 JSON", flow=True)
    p.add_argument("--rev", type=number, help="读取历史修订，省略为当前草稿")
    p.add_argument("--out", help="导出到新 .json 文件，不覆盖旧文件")
    command("flow diff", "比对指定修订与当前草稿", flow=True).add_argument("--rev", type=number, required=True)
    command("flow rename", "改名并保存", edit=True).add_argument("name")
    command("flow archive", "收起列表中的当前草稿，保留原件、版本及调用", edit=True)
    command("flow unarchive", "重新显示已收起的草稿", edit=True)
    command("flow restore", "将历史草稿保存为新修订", edit=True).add_argument("--rev", type=number, required=True)
    command("flow inspect", "只预审 JSON 文件并与草稿比较", flow=True).add_argument("--file", required=True)
    p = command("flow save", "把本机 JSON 中的图保存为新修订，保留画室中的名称", edit=True)
    p.add_argument("--file", required=True)
    p.add_argument("--sha256", help="可钉住 inspect 显示的文件摘要")
    p = command("flow replace", "整段换成新节点，或用 --with bypass 旁路", edit=True)
    p.add_argument("ids", nargs="+", help="待替换节点 ID")
    p.add_argument("--with", dest="type", required=True, help="如 Agent、Card 或 bypass")
    p.add_argument("--id", help="新节点 ID")
    p.add_argument("--param", action="append", default=[], help="显式指定字段=值，可重复")
    command("flow validate", "检查能否执行", flow=True).add_argument("--expect", type=number)
    p = command("flow plan", "预演发布影响，不改变入口", flow=True)
    p.add_argument("--expect", type=number)
    p.add_argument("--probe-run", help="使用同修订成功试跑的输入作为发布校验样例")
    p.add_argument("--scope-file", help="发布允许范围 JSON 文件")
    p.add_argument("--scope-entities", help="逗号分隔的允许实体 ID 列表")
    p.add_argument("--scope-bindings", help="逗号分隔的允许绑定 ID 列表")
    p.add_argument("--scope-worlds", help="逗号分隔的允许世界 ID 列表")
    p.add_argument("--scope-branches", help="逗号分隔的允许分支 ID 列表")

    command("node list", "查看节点目录。指定草稿 ID 查看图上节点").add_argument("flow", nargs="?")
    command("node describe", "查看一种节点的端口和参数").add_argument("type")
    p = command("node add", "加入节点并保存", edit=True)
    p.add_argument("type", help="如 Request、Card、Frame 或 Output")
    p.add_argument("--id")
    p.add_argument("--x", type=int)
    p.add_argument("--y", type=int)
    p.add_argument("--param", action="append", default=[], help="如 --param width=28，可重复")
    p = command("node set", "修改一个节点的一项或多项参数并保存", edit=True)
    p.add_argument("id")
    p.add_argument("param", nargs="+", help="如 color=ink width=36")
    p = command("node move", "设置节点在画布中的位置", edit=True)
    p.add_argument("id")
    p.add_argument("x", type=int)
    p.add_argument("y", type=int)
    command("node remove", "删除节点与关联线", edit=True).add_argument("ids", nargs="+")
    command("edge list", "查看当前草稿连线", flow=True)
    p = command("edge connect", "从输出端口连接到输入端口", edit=True)
    p.add_argument("source", help="如 start.text")
    p.add_argument("target", help="如 paint.text")
    p.add_argument("--id", help="连线 ID")
    command("edge disconnect", "按连线 ID 断开", edit=True).add_argument("id")
    p = command("edge insert", "在现有连线上插入同类型输入输出的节点，自动接好两端", edit=True)
    p.add_argument("wire", help="原连线 ID")
    p.add_argument("type", help="如 Signature、Frame、Tone 或 Template")
    p.add_argument("--id", help="新节点 ID")
    p.add_argument("--param", action="append", default=[], help="如 name=画室，可重复")

    command("release list", "列出发布历史与当前切换编号")
    p = command("release publish", "预演指定修订并发布到固定入口", edit=True, epoch=True)
    p.add_argument("--approval", help="可钉住 flow plan 返回的预演摘要")
    p.add_argument("--probe-run", help="外部图复用同修订完整试跑回执，本机图复用输入执行校验")
    p.add_argument("--scope-file", help="发布允许范围 JSON 文件")
    p.add_argument("--scope-entities", help="逗号分隔的允许实体 ID 列表")
    p.add_argument("--scope-bindings", help="逗号分隔的允许绑定 ID 列表")
    p.add_argument("--scope-worlds", help="逗号分隔的允许世界 ID 列表")
    p.add_argument("--scope-branches", help="逗号分隔的允许分支 ID 列表")
    p.add_argument("--accept-cost", choices=("count",), help="明确接受金额未知，仅限制次数和张数")
    p.add_argument("--accept-output", choices=("variable",), help="Google 生图实际输出张数未知，须单独接受")
    p.add_argument("--cap", type=number, help="公开新单外发动作总上限，1 至 100000")
    p.add_argument("--parallel", type=number, choices=(1, 2, 3, 4), help="公开新单并发上限")
    p.add_argument("--hours", type=number, help="公开授权有效小时数，1 至 8760")
    command("release rollback", "切回已发布的版本，只影响新单", epoch=True).add_argument("release", help="如 V1")
    command("run list", "查看最近运行").add_argument(
        "--offset", type=int, default=0, help="跳过前 N 笔，每次最多 40 笔")
    command("run show", "查看运行详情及节点输入输出", wait=True).add_argument("id")
    for name, title in (("estimate", "预演外发动作和文字，不调用供应商"),
                        ("preview", "新开试跑，外部图须先用 run estimate 预演并明确授权")):
        p = command("run " + name, title, flow=True, wait=name == "preview")
        source = p.add_mutually_exclusive_group(required=True)
        source.add_argument("request", nargs="?", help="绘制请求")
        source.add_argument("--from", dest="parent", help="使用旧运行的完整场景或文本及上下文，按当前草稿重新解析")
        source.add_argument("--request-file", help="读取本机 UTF-8 .txt 文件内容，适合多行长提示")
        source.add_argument("--scene-file", help="读取本机 UTF-8 lca.scene/1 JSON 场景文件")
        source.add_argument("--scene-stdin", action="store_true", help="从标准输入读取 lca.scene/1 JSON")
        p.add_argument("--context", action="append", help="附加上下文，例 place=library，可重复")
        p.add_argument("--expect", type=number)
        p.add_argument("--stop-at", help="只执行到指定 LLM 节点，跳过后续生图")
        if name == "preview":
            p.add_argument("--approval", help="run estimate 返回的当次预演凭据")
            p.add_argument("--accept-cost", choices=("count",), help="明确接受金额未知，仅按次数和张数限制")
            p.add_argument("--accept-output", choices=("variable",), help="Google 生图实际输出张数未知，须单独接受")
    for verb, title in (("rereview", "用原候选重新评审，不重画"), ("aggregate", "用旧票重新汇总，不重评")):
        p = command("run " + verb, title, wait=True)
        p.add_argument("id", help="原运行号")
        if verb == "rereview":
            p.add_argument("--profile", choices=("balanced", "light", "color", "scenario"))
            p.add_argument("--model", action="append", help="替换评委配置 ID，允许重复提供最多三席")
            p.add_argument("--candidate", action="append", help="同批原图的候选 ID，可重复")
            p.add_argument("--approval")
            p.add_argument("--accept-cost", choices=("count",))
        p.add_argument("--estimate", action="store_true", help="只预演，不产生新运行")
        p.add_argument("--batch-node", help="选定汇总或返修节点，多阶段必选")
        p.add_argument("--batch-id", help="额外钉住历史批次")
        p.add_argument("--rule", choices=("mean", "median", "floor", "weighted"))
        for i in (1, 2, 3):
            p.add_argument(f"--seat{i}-weight", type=int)
            p.add_argument(f"--seat{i}-min", type=int)
        p.add_argument("--threshold", type=int)
    provider_cli.register(command, number)
    semantic_cli.register(command, number)
    scene_cli.register(command, number)
    bench_cli.register(command, number)
    return root


def flow(flow_id, *, rev=None, expect=None):
    path = "/api/flows/" + identifier(flow_id, "草稿 ID")
    result = call(path if rev is None else path + f"/revisions/{rev}")
    if expect is not None:
        check(result["rev"] == expect, f"草稿已到修订 {result['rev']}，请读回后再操作。",
              "conflict", 409, current=result["rev"])
    return result


def spec_for(kind):
    for entry in call("/api/state")["catalog"]:
        if kind == entry["type"] or kind.lower() == entry["key"].lower():
            return entry
    fail("未知节点种类。请用 node list 查看目录。", "unknown_node")


def parameters(kind, pairs):
    """Convert CLI values by declared field type. Text such as '0012' stays text."""
    choices = {f["key"]: f for f in spec_for(kind)["fields"]}
    values = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        check(sep and key in choices and key not in values,
              "请按 字段=值 指定参数。检查字段名及重复项，详情见 node describe。", "field")
        field = choices[key]
        if field["kind"] == "int":
            check(re.fullmatch("-?[0-9]{1,9}", raw), f"{field['label']}需要整数", "field")
            values[key] = int(raw)
        elif field["kind"] == "bool":
            check(raw.lower() in ("true", "false"), f"{key} 需要 true 或 false", "field")
            values[key] = raw.lower() == "true"
        else:
            values[key] = raw
    return values


def optional(args, names):
    return {k: getattr(args, k) for k in names if getattr(args, k, None) is not None}


def operation(args, graph):
    if args.key == "node schema":
        return provider_cli.schema(args, graph)
    if args.key == "node freeze":
        return provider_cli.freeze(args, graph)
    op = args.key.split()[1]
    data = {"op": op, **optional(args, ("id", "type", "x", "y", "ids", "wire"))}
    if op == "connect":
        for field in ("source", "target"):
            name, sep, handle = getattr(args, field).partition(".")
            check(sep and name and handle, "请用 节点ID.端口名 连接，例如 start.text paint.text。", "port")
            data[field], data[field + "Handle"] = identifier(name), identifier(handle)
    if getattr(args, "param", None):
        if op == "set":
            target = next((n for n in graph["nodes"] if n["id"] == args.id), None)
            check(target, "找不到待修改的节点。请用 node list 查看。", "node_missing")
            kind = target["type"]
        else:
            kind = args.type
        data["data"] = parameters(kind, args.param)
    return data


def json_path(value):
    path = Path(os.path.abspath(value))
    check(re.fullmatch("[A-Za-z]:", path.drive) and path.suffix.lower() == ".json"
          and not os.path.isreserved(path), "请指定本机的 .json 文件。", "file")
    for directory in reversed(path.parents):
        plain(directory)
    return plain(path)


def export_graph(document, filename):
    path = json_path(filename)
    check(path.parent.is_dir() and not path.exists(), "请选择现有目录中的新文件名。", "file")
    payload = {k: document[k] for k in ("id", "name", "rev", "graph")}
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic(path, raw)
    return {**document, "path": str(path), "file_sha256": sha(raw)}


def inspect_graph(document, args):
    path = json_path(args.file)
    check(path.is_file(), "找不到指定文件。", "file")
    with path.open("rb") as fp:
        raw = fp.read(1_048_577)
    check(len(raw) <= 1_048_576, "只接受不超过 1 MiB 的工作流 JSON。", "file")
    digest = sha(raw)
    if getattr(args, "sha256", None) is not None:
        check(args.sha256.lower() == digest, "导入前文件发生变化，请重新预审。", "file_changed", 409)
    data = parse(raw.removeprefix(b"\xef\xbb\xbf"))
    if type(data) is dict and "graph" in data:
        data = portable(data)
        if args.key == "flow save" and data["id"] == document["id"]:
            check(type(data["rev"]) is int and data["rev"] == document["rev"],
                  "同一草稿的导出修订已过期。请重新导出，恢复历史请使用 flow restore。", "conflict", 409)
        graph = data["graph"]
    else:
        graph = normalize(data)
    return {"graph": graph, "change": difference(document["graph"], graph), "file_sha256": digest,
            **provider_cli.bindings(graph)}


def update(document, args):
    body = {"flow": document["id"], "rev": args.expect, "name": document["name"]}
    graph = document["graph"]
    if args.key == "flow rename":
        body["name"] = args.name
        edit = {"graph": graph}
    elif args.key == "flow restore":
        source = flow(args.flow, rev=args.rev)
        body["name"] = source["name"]
        edit = {"graph": source["graph"], "change": difference(graph, source["graph"])}
    elif args.key == "flow save":
        edit = inspect_graph(document, args)
    else:
        edit = call("/api/edit", {"graph": graph, "op": operation(args, graph)})
    # The same explicit revision guards the server write even if another editor just saved.
    body["graph"] = edit["graph"]
    written = call("/api/save", body)
    return {**written, **{k: edit[k] for k in ("change", "file_sha256", "bindingWarnings") if k in edit}}


def read_run(run_id):
    check(RUN_ID.fullmatch(run_id), "请提供 32 位小写十六进制运行号。", "run_id")
    return call("/api/runs/" + run_id)


def run(args):
    if args.key == "run list":
        check(0 <= args.offset <= 99_999_999, "偏移量应为 0 至 99999999 的整数。", "offset")
        return call(f"/api/runs/page/{args.offset}" if args.offset else "/api/runs")
    if args.key == "run show":
        result = read_run(args.id)
    elif args.key in ("run estimate", "run preview"):
        document = flow(args.flow, expect=args.expect)
        body = {"flow": args.flow, "rev": document["rev"]}
        if args.scene_file is not None or getattr(args, "scene_stdin", False):
            sc_obj = semantic_cli._read_json_input(args.scene_file, bool(getattr(args, "scene_stdin", False)))
            body["sceneBody"] = sc_obj
        else:
            body["request"] = args.request
        if args.request_file is not None:
            body["request"] = provider_cli.request_file(args.request_file)
        if args.parent is not None:
            parent = read_run(args.parent)
            check(not parent.get("sceneBinding"), "该运行使用冻结镜头，请用 scene estimate 或 scene run 并指定 --from-run。",
                  "scene_required", 409)
            if parent.get("sceneBody") is not None:
                body.pop("request", None)
                body["sceneBody"] = parent["sceneBody"]
            else:
                body["request"] = parent["request"]
                if parent.get("context"):
                    body["context"] = parent["context"]
        if args.context:
            check("sceneBody" not in body, "结构化场景不能同时指定 --context。", "context")
            check(args.parent is None, "使用 --from 时沿用原上下文，不能同时指定 --context。", "context")
            context = {}
            for item in args.context:
                name, sep, value = item.partition("=")
                check(sep and name not in context, "上下文请用 字段=值，每个字段只填一次。", "context")
                identifier(name, "上下文字段")
                context[name] = int(value) if name == "encounter" and re.fullmatch(r"[0-9]{1,12}", value) else value
            body["context"] = context
        if args.stop_at is not None:
            body["stopAt"] = identifier(args.stop_at, "文字节点 ID")
        if args.key == "run estimate":
            return call("/api/estimate", body)
        if args.approval is not None or args.accept_cost is not None or args.accept_output is not None:
            check(args.approval and args.accept_cost,
                  "请先核对 run estimate，再显式提供 --approval 和 --accept-cost count。", "approval", 409)
            body.update(approval=args.approval, acceptCost=args.accept_cost)
            if args.accept_output:
                body.update(acceptOutput=args.accept_output)
        result = call("/api/preview", body)
    else:
        check(RUN_ID.fullmatch(args.id), "请提供原运行号。", "run_id")
        mode = "review" if args.key == "run rereview" else "aggregate"
        options = {"id": args.id, "mode": mode, **optional(args, ("profile", "rule", "threshold", "approval"))}
        for attr, field in [("batch_node", "batchNode"), ("batch_id", "batchId"), ("model", "models"),
                            ("candidate", "candidateIds"), ("accept_cost", "acceptCost")] + [
                                (f"seat{i}_{k}", f"seat{i}{k.title()}") for i in (1, 2, 3) for k in ("weight", "min")]:
            if getattr(args, attr, None) is not None:
                options[field] = getattr(args, attr)
        if args.estimate:
            return call("/api/fork/estimate", options)
        result = call("/api/fork", options)
    return wait_run(args, result)


def wait_run(args, result):
    if not args.wait:
        return result
    deadline = time.monotonic() + args.wait
    while result["state"] in ("queued", "running"):
        left = deadline - time.monotonic()
        check(left > 0, f"停止等待。请用 run show {result['id']} 查询原单，不要重复提交。",
              "timeout", 408, id=result["id"], state=result["state"])
        time.sleep(min(0.25, left))
        try:
            result = read_run(result["id"])
        except Fault as cause:
            raise Fault(cause.status, cause.code,
                        f"{cause}　请用 run show {result['id']} 查询原单。", id=result["id"]) from cause
    if args.key != "run show" and result["state"] not in ("delivered", "partial"):
        fail(f"{result.get('error') or '未交图'}　请查看 run show {result['id']}",
             "run_" + result["state"], 409, state=result["state"], id=result["id"])
    return result


def execute(args):
    key = args.key
    if key.split()[0] in bench_cli.GROUPS:
        return bench_cli.execute(args)
    if key.startswith("scene ") and key != "scene resolve":
        return scene_cli.execute(args)
    if key.split()[0] in provider_cli.GROUPS:
        return provider_cli.execute(args)
    if key.split()[0] in semantic_cli.GROUPS:
        return semantic_cli.execute(args)
    if key in ("flow list", "release list"):
        state = call("/api/state")
        table = "flows" if key == "flow list" else "releases"
        return {k: state[k] for k in (table, "active", "epoch")}
    if key == "node list" and args.flow is None:
        return {"catalog": call("/api/state")["catalog"]}
    if key == "node describe":
        return spec_for(args.type)
    if key.startswith("run "):
        return run(args)
    if key == "flow new":
        body = {"name": args.name, **optional(args, ("id",))}
        if args.source is not None:
            check(args.expect is not None, "复制草稿需要 --expect 和原修订号。", "revision_required")
            body.update(source=identifier(args.source), rev=args.expect)
        else:
            check(args.expect is None, "只在 --source 复制时指定 --expect。", "args")
            body["template"] = args.template or "blank"
        return call("/api/new", body)
    if key == "release rollback":
        check(re.fullmatch("V[1-9][0-9]*", args.release), "请提供发布号，例如 V1。", "release")
        return call("/api/activate", {"release": args.release, "epoch": args.epoch})
    if key == "flow diff":
        return call(f"/api/flows/{identifier(args.flow)}/diff/{args.rev}")
    if key == "flow show":
        document = flow(args.flow, rev=args.rev)
        return export_graph(document, args.out) if args.out is not None else document
    document = flow(args.flow, expect=getattr(args, "expect", None))
    meta = {"flow": args.flow, "rev": document["rev"]}
    if key in ("flow archive", "flow unarchive"):
        return call("/api/archive", {**meta, "archived": key == "flow archive"})
    if key in ("node list", "edge list"):
        table = "nodes" if key == "node list" else "edges"
        if table == "nodes":
            return {**meta, table: document["graph"][table],
                    "ports": {n["id"]: {side: interface(n, side) for side in ("inputs", "outputs")}
                              for n in document["graph"]["nodes"]}}
        return {**meta, table: document["graph"][table]}
    if key == "flow inspect":
        return {**meta, **inspect_graph(document, args)}
    if key == "flow validate":
        return {**meta, **call("/api/validate", meta)}
    if key in ("flow plan", "release publish"):
        if args.probe_run is not None:
            meta["probeRun"] = args.probe_run
        scope_approval = None
        if getattr(args, "scope_file", None):
            scope_approval = semantic_cli._read_json_input(args.scope_file, False)
        elif any(getattr(args, f, None) is not None for f in ("scope_entities", "scope_bindings", "scope_worlds", "scope_branches")):
            scope_approval = {}
            if args.scope_entities is not None:
                scope_approval["entityIds"] = [x.strip() for x in args.scope_entities.split(",") if x.strip()]
            if args.scope_bindings is not None:
                scope_approval["bindingIds"] = [x.strip() for x in args.scope_bindings.split(",") if x.strip()]
            if args.scope_worlds is not None:
                scope_approval["worlds"] = [x.strip() for x in args.scope_worlds.split(",") if x.strip()]
            if args.scope_branches is not None:
                scope_approval["branches"] = [x.strip() for x in args.scope_branches.split(",") if x.strip()]
        if scope_approval is not None:
            meta["scopeApproval"] = scope_approval
        plan = call("/api/plan", meta)
        if key == "flow plan":
            return plan
        check(args.epoch == plan["epoch"], "发布入口已切换，请重新查看 release list。", "conflict", 409,
              current=plan["epoch"])
        if args.approval is not None:
            check(args.approval == plan["approval"], "预演已变化，请核对新版计划。", "approval", 409)
        return call("/api/publish", {**meta, "epoch": args.epoch, "approval": plan["approval"],
                                     **provider_cli.grant(args, plan)})
    return update(document, args)


def ports(items):
    return "、".join(f"{x['key']} ({x['kind']})" for x in items) or "—"


def describe(entry, detail=False):
    suffix = " · 程序模拟" if entry.get("simulated") else ""
    print(f"{entry['key']}  {entry['label']}{suffix}　{ports(entry['inputs'])} → {ports(entry['outputs'])}")
    if detail:
        print(entry["description"])
        for f in entry["fields"]:
            if f["kind"] == "choice":
                constraint = "、".join(f"{v}（{label}）" for v, label in f["options"])
            elif f["kind"] == "bool":
                constraint = "true / false"
            elif f["kind"] == "int":
                constraint = f"{f['min']} 至 {f['max']}"
            else:
                constraint = f"最多 {f['max']} 字"
            print(f"  {f['key']}　{f['label']}　{constraint}　默认 {encode(f['default'])}")


def changes(value):
    titles = {"added": "新增", "removed": "删除", "changed": "修改", "moved": "移动",
              "wiresAdded": "接线", "wiresRemoved": "断线", "rewired": "改接"}
    lines = [f"{title}　{'、'.join(value[key])}" for key, title in titles.items() if value.get(key)]
    print("\n".join(lines) or "节点与连线无差异")


def run_line(row):
    state = {"queued": "排队", "running": "运行中", "delivered": "已交付", "partial": "已停在文字步骤",
             "failed": "失败", "unknown": "待核对", "rejected": "全拒"}.get(row["state"], row["state"])
    source = row.get("release") or f"{row.get('flow', '')} · r{row.get('rev', '')}"
    mode = {"api": "正式调用", "preview": "草稿试跑", "review": "重评",
            "aggregate": "重汇总"}.get(row.get("mode"), row.get("mode", ""))
    line = row.get("request", "").replace("\n", " ↩ ")
    print(f"{row['id']}　{state}　{source}　{mode}　{line}")


def port_value(value):
    """Summarize repeated, nested evidence in human mode. --json keeps the original objects."""
    if type(value) is not dict:
        return encode(value)
    kind = value.get("kind")
    if kind == "text":
        refs = " → ".join(r.get("material_id") or r["id"] for r in value.get("refs", []))
        return encode(value["text"]) + (f"　参考顺序 {refs}" if refs else "")
    if kind == "refs":
        return "参考图　" + (" → ".join(provider_cli.reference_summary(r) for r in value["items"]) or "无")
    if kind == "image":
        return f"{value['width']} × {value['height']}　{value['sha256'][:12]}…"
    if kind == "batch":
        return "候选　" + "、".join(f"{i}. {r['sha256'][:12]}…" for i, r in enumerate(value["items"], 1))
    if kind == "ballots":
        if value.get("vision"):
            label = "模型" if value.get("judgeMode") == "model" else "本机模拟"
            return f"{len(value['seats'])} 席{label}评审　批次 {value['batch']['id']}　{value.get('reviewStage', '')}"
        return f"{len(value['panel'])} 席程序评审　{value['profile']}　票据 {value['id'][:12]}…"
    if kind in ("rejected", "skipped"):
        return value.get("reason") or "跳过"
    return encode(value)


def show_trace(trace, batches=(), counts=None):
    for step in trace:
        print(f"{step['id']}　{step.get('type', '')}　{step.get('status', '')}")
        for label, key in (("输入", "inputs"), ("输出", "outputs")):
            for name, value in step.get(key, {}).items():
                print(f"  {label} {name}　{port_value(value)}")
        detail = step.get("detail", {})
        for note in detail.get("notes", []):
            print("  " + note)
        for item in detail.get("decision", {}).get("results", []):
            print(f"  候选 {item['index']}　{item['score']} 分　{item['decision']}")
    for batch in batches:
        print(f"批次 {batch['stage']}　--batch-node {batch['id']} --batch-id {batch['batchId']}")
        for entry in batch["mapping"]:
            source = batch["candidates"][entry["index"]-1]
            key = source.get("selectionId", entry["candidateId"])
            print(f"  候选 {entry['alias']}　--candidate {key}　原稿 {entry['sha256']}　送审 {entry['sentSha']}")
        for row in batch["decision"].get("candidateResults", []):
            label = "入选" if row["selected"] else {"pass": "合格未入选", "fail": "不合格", "unknown": "无法判断"}[row["verdict"]]
            print(f"  候选 {row['alias']}　{label}　{row['reason']}")
            for i, opinion in enumerate(row["opinions"], 1):
                print(f"    第 {i} 席　{encode(opinion) if opinion else '未留评语'}")
    if counts is None and trace:
        counts = trace[-1].get("counts")
    if counts is not None:
        print(f"本单绘制 {counts.get('draws', 0)} 张　评审 {counts.get('judges', 0)} 席　汇总 {counts.get('aggregations', 0)} 次")


def show(key, result):
    if key.split()[0] in bench_cli.GROUPS:
        return scene_cli.show(key, result)
    if key.startswith("scene ") and key != "scene resolve":
        return scene_cli.show(key, result)
    if key in ("run aggregate", "run rereview") and "state" not in result:
        print(f"来源 {result['parent']}　绘制 0 次，不触发返修或兜底。")
        if result.get("batchId"):
            print(f"批次　--batch-node {result['batchNode']} --batch-id {result['batchId']}")
        for i, sha256 in enumerate(result.get("candidates", []), 1):
            slot = result["sourceSelections"][i-1]
            print(f"候选 {i}　--candidate {slot}　原稿 {sha256}")
        if result.get("seatCount"):
            print(f"本次席数 {result['seatCount']}（{'复用原票' if key == 'run aggregate' else '重新评审'}）")
        if result["count"]:
            provider_cli.show_impact(result)
        else:
            print("0 外发，评审 0 次，只用原票重算。" if key == "run aggregate" else "0 外发，仅本机程序复评。")
        return
    if semantic_cli.show(key, result):
        return
    if key == "run estimate" or key.split()[0] in provider_cli.GROUPS:
        provider_cli.show(key, result)
        return
    for note in result.get("bindingWarnings", []):
        print("导入提醒　" + note)
    if key == "node describe":
        describe(result, True)
        return
    if "catalog" in result:
        for item in result["catalog"]:
            describe(item)
        return
    if key == "run list":
        for row in result["runs"]:
            run_line(row)
        if not result["runs"]:
            print("尚未运行。")
        next_offset = result.get("offset", 0) + len(result["runs"])
        if next_offset < result.get("total", 0):
            print(f"共 {result['total']} 笔。更多记录　atelier.cmd run list --offset {next_offset}")
        return
    if key.startswith("run "):
        run_line(result)
        provider_cli.show_actions(result.get("actions", []))
        if result.get("error"):
            print(result["error"])
        if result.get("sha256"):
            print(f"{result.get('width')} × {result.get('height')} px　SHA-256 {result['sha256']}")
        if key == "run show":
            if result.get("context"):
                print("上下文　" + encode(result["context"]))
            show_trace(result.get("trace", []), result.get("reviewBatches", []), result.get("counts"))
        else:
            print(f"查询详情　atelier.cmd run show {result['id']}")
        return
    if "epoch" in result:
        print(f"当前发布版 {result['active']}　切换编号 --epoch {result['epoch']}")
    if key in ("flow list", "release list"):
        for row in result.get("flows", []):
            print(f"{row['id']}　{row['name']}　--expect {row['rev']}" + ("　已收起" if row["archived"] else ""))
        for row in result.get("releases", []):
            print(f"{row['id']}　{row['name']}　{row['flow']} · r{row['rev']}　{row['created']}")
        return
    if key.startswith("release "):
        return
    if key in ("flow archive", "flow unarchive"):
        print(("已收起 " if result["archived"] else "已重新显示 ") + result["name"] + "。草稿和发布版都未改变。")
        return
    if key == "flow diff":
        print(f"草稿修订 {result['from']} → {result['to']}")
        if result.get("renamed"):
            print("工作流已改名")
    elif key == "flow inspect":
        print(f"仅预审 · 未保存　{result['flow']}　--expect {result['rev']}")
    elif "rev" in result:
        print(f"{result.get('id') or result.get('flow')}　{result.get('name', '')}　修订 --expect {result['rev']}")
    if "change" in result and result["change"] is not None:
        changes(result["change"])
    if key in ("flow validate", "flow plan"):
        print(f"入口 {result['entry']} → 出口 {result['exit']}　图摘要 {result['hash']}")
        if key == "flow plan":
            print(f"仅预演 · 未发布　{result['nodes']} 个节点　最多绘制 {result['draws']} 张")
            for param in result.get("parameters", []):
                print(f"{param['id']}.{param['key']}　{encode(param['before'])} → {encode(param['after'])}")
            print("节点清单　" + "、".join(result["actions"]))
            if result.get("assets"):
                print("可能使用的素材　" + "、".join(a["id"] for a in result["assets"]))
            for ref in result["references"]:
                print(f"参考节点 {ref['node']}　范围 {ref['use']}　顺序 {ref['order']}　严格 {ref['exact']}")
            print("发布校验输入　" + encode(result["probe"]))
            if result.get("external"):
                print("完整试跑回执已匹配" if result.get("canPublish") else "当前缺少可用的完整试跑回执")
                if result.get("outbound"):
                    provider_cli.show_impact(result["outbound"])
                if result.get("uncovered"):
                    print("尚未覆盖　" + encode(result["uncovered"]))
            print(f"预演摘要　{result['approval']}")
        return
    if "path" in result:
        print("已导出　" + result["path"])
    if "file_sha256" in result:
        print("文件 SHA-256　" + result["file_sha256"])
    if key in ("flow show", "flow inspect", "node list", "edge list"):
        graph = result.get("graph", result)
        for node in graph.get("nodes", []):
            point = node["ui_properties"]["position"]
            print(f"{node['id']}　{node['type'].split('.')[-1]}　({point['x']}, {point['y']})　{encode(node['data'])}")
            if key == "node list":
                local = result["ports"][node["id"]]
                print(f"  {ports(local['inputs'])} → {ports(local['outputs'])}")
        for edge in graph.get("edges", []):
            print(f"{edge['id']}　{edge['source']}.{edge['sourceHandle']} → {edge['target']}.{edge['targetHandle']}")


def print_json(value):
    # ASCII escapes preserve Chinese when cmd or PowerShell pipes use a legacy code page.
    print(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False))


def main(argv: list[str]) -> int:
    # Allow --json before or after subcommands. Leave literal text after -- alone.
    cut = argv.index("--") if "--" in argv else len(argv)
    as_json = "--json" in argv[:cut]
    args = [word for word in argv[:cut] if word != "--json"] + argv[cut:]
    menu = parser()
    if not args and not as_json:
        menu.print_help()
        return 0
    try:
        flags = [word.partition("=")[0] for word in argv[:cut] if word.startswith("--")]
        for flag in ("--expect", "--epoch", "--approval", "--sha256", "--probe-run", "--rev",
                     "--batch-node", "--batch-id", "--flow-rev", "--from-run", "--variant", "--outcome",
                     *provider_cli.UNIQUE_OPTIONS, *semantic_cli.UNIQUE_OPTIONS):
            if args[:2] == ["run", "rereview"] and flag in ("--model", "--candidate"):
                continue
            check(flags.count(flag) <= 1, f"{flag} 只能提供一次。", "duplicate_option")
        parsed = menu.parse_args(args)
        result = execute(parsed)
        if as_json:
            print_json({**result, "ok": True})
        else:
            show(parsed.key, result)
        return 0
    except Fault as exc:
        problem = exc
    except OSError:
        problem = Fault(500, "file", "本机文件操作失败。请检查权限、目标文件名和磁盘空间。")
    except KeyboardInterrupt:
        problem = Fault(408, "interrupted", "已停止等待。请先查看运行记录或当前修订，不要重复提交。")
    if as_json:
        print_json({**problem.body, "ok": False, "status": problem.status})
    else:
        print(f"{problem.code}　{problem}", file=sys.stderr)
    return 3 if problem.status >= 500 else 2
