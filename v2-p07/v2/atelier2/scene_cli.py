"""Versioned shot CLI. Uses the same authenticated adapter as the browser."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re

from .common import atomic, check, fail, parse, plain, sha
from .control import call
from .proof_nodes import OUTCOMES
from .scenelab_samples import SAMPLES
from .semantic_cli import _read_json_input


def register(command, number):
    p = command("scene list", "在本地场景中按名称、世界、地点或 ID 查找")
    p.add_argument("--q")
    p = command("scene new", "从空白或内置样例新建本地场景")
    p.add_argument("--id")
    p.add_argument("--title")
    p.add_argument("--sample", choices=tuple(SAMPLES), default="blank")
    p = command("scene import", "只导入场景资料，不提供任何外发授权")
    p.add_argument("--id")
    p.add_argument("--title")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--file")
    source.add_argument("--stdin", action="store_true")
    for op, label in (("show", "查看历史修订或当前版本"), ("edit", "按指定修订更新字段或替换整份场景"),
                      ("copy", "复制指定版本，保留来源"), ("validate", "检查结构与各幕依据"),
                      ("diff", "对比场景的两个修订"), ("export", "导出可移植场景，过滤受限内容"),
                      ("compile", "核对选材、量纲、依据与各节点输入"), ("guide", "保存本机构图或带标注的核对图"),
                      ("estimate", "预演一幕，核实版本、外发和成本"),
                      ("run", "启动所选一幕，外发前必须先预演并确认"), ("runs", "列出场景各幕的历史")):
        p = command("scene "+op, label, wait=op == "run")
        p.add_argument("id", help="本库内的场景项目 ID")
        if op in ("edit", "copy"):
            p.add_argument("--expect", type=number, required=True, help="已读的场景修订号")
        else:
            p.add_argument("--rev", type=number, required=op in ("run", "estimate", "diff"), help="指定场景修订号")
        if op in ("guide", "compile", "run", "estimate", "runs", "export"):
            p.add_argument("--shot", required=op in ("run", "estimate"), help="镜头 ID")
        if op in ("guide", "compile", "run", "estimate"):
            p.add_argument("--variant", choices=list("ABCD"), default="C")
        if op in ("export", "guide"):
            p.add_argument("--file", required=True, help="未被占用的新文件名")
        if op == "guide":
            p.add_argument("--ruler", action="store_true", help="显示标尺与辅助线")
            p.add_argument("--width", type=number, default=1200)
            p.add_argument("--height", type=number, default=800)
        if op == "copy":
            p.add_argument("--title")
            p.add_argument("--branch")
            p.add_argument("--new-id")
            p.add_argument("--from-shot")
        if op == "diff":
            p.add_argument("--other", type=number, required=True)
        if op == "edit":
            p.add_argument("--file", help="整份本机场景 JSON，或 scene show 的回执")
            p.add_argument("--set", action="append", default=[], metavar="PATH=VALUE",
                           help="如 people.1.height=165 或 shots.0.title=新镜头，可重复")
            p.add_argument("--unset", action="append", default=[], metavar="PATH", help="删除选填字段或条目")
            p.add_argument("--unit", choices=("cm", "mm", "m"), help="先按比例换算全部尺寸再修改")
            p.add_argument("--dry-run", action="store_true", help="只预览改动，不写库")
        if op in ("run", "estimate"):
            p.add_argument("--flow", default="shot_card", help="画布草稿 ID")
            p.add_argument("--flow-rev", type=number, help="核对工作流修订号")
            p.add_argument("--outcome", choices=tuple(OUTCOMES), default="main")
            p.add_argument("--from-run", help="从该镜头的原运行另开一次试跑")
        if op == "run":
            p.add_argument("--approval")
            p.add_argument("--accept-cost", choices=("count",))
            p.add_argument("--accept-output", choices=("variable",))


def _parent(doc, path):
    parts = path.split(".")
    check(1 <= len(parts) <= 12 and all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", p) for p in parts),
          "请使用以点号分隔的场景字段路径。", "field")
    value = doc
    for i, token in enumerate(parts):
        if type(value) is list:
            check(token.isdigit() and len(token) <= 4 and int(token) < len(value),
                  f"字段 {path} 指定的序号不存在。", "field")
            key = int(token)
        else:
            check(type(value) is dict, f"无法继续进入字段 {path}。", "field")
            key = token
        if i == len(parts)-1:
            return value, key
        check(type(value) is list or key in value, f"没有父字段 {token}。", "field")
        value = value[key]


def _assign(doc, expression, delete=False):
    path, sep, raw = expression.partition("=")
    check(bool(sep) != delete, "修改请用 路径=值，删除只写路径。", "field")
    obj, key = _parent(doc, path)
    if delete:
        check(type(obj) is list or key in obj, "不能删除不存在的字段。", "field")
        del obj[key]
    else:
        check(path != "unit", "请使用 --unit 同步换算尺寸。", "field")
        is_json = raw in ("true", "false", "null") or re.fullmatch(
            r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", raw) or raw.startswith(('"', "[", "{"))
        obj[key] = parse(raw) if is_json else raw


def _export(filename, ext, raw):
    path = Path(os.path.abspath(filename))
    check(re.fullmatch("[A-Za-z]:", path.drive) and path.suffix.lower() == ext and not os.path.isreserved(path),
          "请使用本机 "+ext+" 文件名。", "file")
    for directory in reversed(path.parents):
        plain(directory)
    check(plain(path).parent.is_dir() and not path.exists(), "请选择现有目录中的新文件名。", "file")
    atomic(path, raw)
    return dict(path=str(path), file_sha256=sha(raw), bytes=len(raw))


def execute(a):
    from .cli import flow, optional, wait_run
    op = a.key.split()[1]
    def do(method, body):
        return call("/api/scene/"+method, body)
    if op == "list":
        return do(op, optional(a, ("q",)))
    if op in ("import", "new"):
        body = optional(a, ("id", "title", "sample"))
        if op == "import":
            body["doc"] = _read_json_input(a.file, a.stdin)
        return do(op, body)
    ids = optional(a, ("id", "rev"))
    if op == "show":
        return do("get", ids)
    if op == "copy":
        body = dict(ids, rev=a.expect, **optional(a, ("title", "branch")))
        if a.new_id:
            body["newId"] = a.new_id
        if a.from_shot:
            body["fromShot"] = a.from_shot
        return do(op, body)
    if op == "diff":
        return do(op, dict(ids, otherRev=a.other))
    if op in ("export", "runs"):
        reply = do(op, dict(ids, **optional(a, ("shot",))))
        if op == "runs":
            return reply
        raw = (json.dumps(reply,ensure_ascii=False,indent=2)+"\n").encode()
        if len(raw)>524288:
            raw = json.dumps(reply,ensure_ascii=False,separators=(",",":")).encode()
        check(len(raw)<=524288, "场景超出 512 KiB，未导出。", "scene_length")
        return _export(a.file, ".json", raw)
    if op in ("estimate", "run"):
        spec = dict(ids, shot=a.shot, variant=a.variant, outcome=a.outcome)
        if a.from_run:
            spec["fromRun"] = a.from_run
        draft = flow(a.flow, expect=a.flow_rev)
        body = dict(flow=draft["id"], rev=draft["rev"], scene=spec)
        if op == "estimate":
            return call("/api/estimate", body)
        for k, key in (("approval", "approval"), ("accept_cost", "acceptCost"), ("accept_output", "acceptOutput")):
            if getattr(a, k):
                body[key] = getattr(a, k)
        return wait_run(a, call("/api/preview", body))
    if op == "edit":
        check(a.unit or a.file or a.set or a.unset, "请选择 --file、--unit、--set 或 --unset。")
        ids["rev"] = a.expect
    current = do("get", ids)
    doc = current["doc"]
    if op == "edit":
        if a.file:
            data = _read_json_input(a.file, False)
            doc = data.get("doc", data)
        if a.unit:
            doc = do("convert", dict(doc=doc, unit=a.unit))
        for expr in a.set:
            _assign(doc, expr)
        for path in a.unset:
            _assign(doc, path, delete=True)
        return do("diff" if a.dry_run else "save", dict(ids, doc=doc))
    if op == "validate":
        info = do(op, dict(doc=doc))
        if not info["valid"]:
            fail("请按镜头与字段修正场景。", "scene_invalid", 422, **info)
        return info
    body = dict(doc=doc, **optional(a, ("shot", "variant")))
    if op == "guide":
        body.update(image="ruler" if a.ruler else "guide", width=a.width, height=a.height)
        reply = do("compile", body)
        image = reply.pop("image")
        raw = base64.b64decode(image["png"], validate=True)
        check(sha(raw) == image["sha256"], "图像摘要不符。", "file")
        return dict(_export(a.file, ".png", raw), width=image["width"], height=image["height"])
    return do("compile", body)


def show(key, result):
    if "path" in result:
        print("已保存　"+result["path"]+"\nSHA-256　"+result["file_sha256"])
    elif key == "scene list":
        for s in result["scenes"]:
            print(f"{s['id']}  r{s['rev']}　{s['title']}　{s['world']}/{s['branch']}　{s['count']} 幕")
        if not result["scenes"]:
            print("本库尚无匹配项。用 scene new --sample roof 创建一幕。")
    elif key == "scene run":
        print(f"{result['id']}　{result['state']}　{result.get('sha256', '')}")
    elif "doc" in result and key != "scene show":
        print(f"{result['id']}　r{result['rev']}　{result['title']}　{result['digest']}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
