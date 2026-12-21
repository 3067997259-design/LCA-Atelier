"""Owner CLI for external actions. Only the authenticated local service can spend."""

from __future__ import annotations

import base64
from datetime import datetime
import getpass
import os
from pathlib import Path
import re
import stat
import sys
import warnings

from .common import MAX_REQUEST, RUN_ID, Fault, atomic, check, encode, fail, identifier, plain, sha
from .control import call
from .provider_data import PURPOSES
from . import capabilities as caps


GROUPS = {
    "connection": "供应商地址、隐藏录入密钥、轮换、停用与评审和常驻素材许可",
    "model": "按连接手动声明模型和能力",
    "preset": "图像或文字预设，可在节点上选择",
    "material": "本机素材和逐版外发许可",
    "skill": "纯文字写作资料、修订、复制和回滚",
    "action": "外发记录、原件、额度、撤权与人工核对",
}
PROTOCOLS = {"google": caps.GOOGLE, "openai": caps.OPENAI, caps.GOOGLE: caps.GOOGLE, caps.OPENAI: caps.OPENAI}
RATIOS = ("default", *caps.RATIOS[1:])
RESOLUTIONS = ("default", *caps.RESOLUTIONS[1:])
CONFIG = {"connection": "连接", "model": "模型", "preset": "预设", "skill": "绘图 Skill"}
SIZES = ("default", *caps.SIZES[1:])
QUALITIES = ("default", *caps.QUALITIES[1:])
IMAGES = {"image/png": (".png",), "image/jpeg": (".jpg", ".jpeg"), "image/webp": (".webp",)}
UNIQUE_OPTIONS = (
    "--ask-key", "--key-stdin", "--forget", "--enable", "--disable", "--base", "--timeout",
    "--proxy-port", "--direct",
    "--connection", "--model-id", "--capability", "--sizes", "--qualities", "--model", "--purpose",
    "--prefix", "--size", "--quality", "--allow", "--deny", "--version", "--run", "--stop-at",
    "--connection-rev", "--confirm-receiver", "--ticket", "--cancel", "--skills", "--before", "--from-rev", "--content", "--protocol", "--builtin", "--manual", "--aspect-ratios", "--image-sizes", "--max-refs",
    "--aspect-ratio", "--image-size", "--pages", "--confirm", "--accept-output",
    "--accept-cost", "--cap", "--parallel", "--hours", "--request-file",
    "--candidates", "--with-references", "--with-judge", "--entity", "--world", "--all-worlds",
)


def _rev(raw):
    check(re.fullmatch("0|[1-9][0-9]{0,9}", raw) and int(raw) <= 2_147_483_646,
          "请提供当前修订号。新素材或首次许可填写 0。", "revision_required")
    return int(raw)


def register(command, number):
    for group, title in CONFIG.items():
        command(f"{group} list", "查看" + title + "及当前修订号")
        for verb in ("add", "set"):
            new = verb == "add"
            p = command(f"{group} {verb}", ("新建" if new else "更新") + title + "，不联系供应商")
            p.add_argument("id", help=title + "的本机 ID")
            p.add_argument("--name", help="显示名称")
            if not new:
                p.add_argument("--expect", type=number, required=True, help=title + "当前修订号")
            state = p.add_mutually_exclusive_group()
            state.add_argument("--enable", dest="enabled", action="store_true", default=None, help="启用")
            state.add_argument("--disable", dest="enabled", action="store_false", help="停用")
            if group == "skill":
                source = p.add_mutually_exclusive_group(required=new)
                source.add_argument("--content", help="1 到 4096 字纯文本。请勿包含链接、路径或凭据")
                source.add_argument("--file", help="本机 UTF-8 .txt 资料文件")
            elif group == "connection":
                p.add_argument("--protocol", choices=list(PROTOCOLS), help="Google 原生或 OpenAI 兼容，修改时须重绑或停用")
                p.add_argument("--base", help="HTTPS 基址，可带前缀。新建时明确协议可省略以使用官方地址")
                p.add_argument("--timeout", type=number, help="传输总秒数，5 至 600")
                route = p.add_mutually_exclusive_group()
                route.add_argument("--proxy-port", dest="proxyPort", type=number,
                                   help="Google 原生及 OpenAI 兼容连接均可指定本机 127.0.0.1 的 HTTP 代理端口")
                route.add_argument("--direct", dest="proxyPort", action="store_const", const=0,
                                   help="取消该连接的代理设置，使用直连")
                secret = p.add_mutually_exclusive_group()
                secret.add_argument("--ask-key", action="store_true", help="在本机终端无回显输入或轮换 Key")
                secret.add_argument("--key-stdin", action="store_true", help="从明确提供的私有管道读取一行 Key")
                if not new:
                    secret.add_argument("--forget", action="store_true", help="撤销密钥并停用")
            elif group == "model":
                p.add_argument("--connection", required=new, help="本机连接 ID")
                p.add_argument("--connection-rev", dest="connectionRev", type=number,
                               help="核对收件方后指定当前连接修订，重绑时必填")
                if not new:
                    p.add_argument("--confirm-receiver", action="store_true",
                                   help="重新核对并授权修改模型收件方，不含密钥或外发权限")
                p.add_argument("--model-id", dest="modelId", required=new, help="供应商要求的模型 ID")
                p.add_argument("--capability", required=new, choices=("image", "text", "edit"),
                               help="分别用于纯文字生成图、文字推理、参考图编辑")
                source = p.add_mutually_exclusive_group()
                source.add_argument("--builtin", action="store_true", default=None, help="采用内置档案，可进一步缩小范围")
                source.add_argument("--manual", dest="builtin", action="store_false", help="手动声明可用选项")
                p.add_argument("--skills", help="推荐的本机 Skill ID，英文逗号分隔。用 - 清空。不会自动选用")
                p.add_argument("--max-refs", type=_rev, help="可外发参考图数，限档案范围内")
                p.add_argument("--aspect-ratios", help="原生协议允许的画幅，英文逗号分隔，可选 " + ",".join(RATIOS))
                p.add_argument("--image-sizes", help="原生协议允许的分辨率，可选 " + ",".join(RESOLUTIONS))
                p.add_argument("--sizes", help="声明可用尺寸，新建时默认只允许 default。英文逗号分隔，可选 " + ",".join(SIZES))
                p.add_argument("--qualities", help="声明可用品质，新建时默认只允许 default。英文逗号分隔，可选 " + ",".join(QUALITIES))
            else:
                p.add_argument("--model", required=new, help="本机模型 ID")
                p.add_argument("--aspect-ratio", choices=RATIOS, help="Google 画幅，default 时省略")
                p.add_argument("--image-size", choices=RESOLUTIONS, help="Google 分辨率，default 时省略")
                p.add_argument("--size", choices=SIZES, help="default 表示由供应商采用默认值")
                p.add_argument("--quality", choices=QUALITIES, help="default 时省略")
                p.add_argument("--prefix", help="追加在请求之前的固定文字")
                p.add_argument("--purpose", help="预设用途")
    p = command("skill history", "逐版查看原文与摘要")
    p.add_argument("id")
    p.add_argument("--before", type=number, help="只查此修订之前的记录")
    p = command("skill copy", "将指定版本复制成独立的新资料")
    p.add_argument("source")
    p.add_argument("--from-rev", type=number, required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--name")
    p = command("skill rollback", "把原文恢复成新修订，保留当前启用状态")
    p.add_argument("id")
    p.add_argument("--from-rev", type=number, required=True)
    p.add_argument("--expect", type=number, required=True)
    p = command("node schema", "为改写节点声明 prompt 以外的输出字段", edit=True)
    p.add_argument("id", help="LLM 节点 ID")
    p.add_argument("--field", action="append", required=True, metavar="ID=NAME:TYPE",
                   help="每项一个。类型 string、number、bool 或 enum。例 ratio=aspect_ratio:enum:3:4,16:9 和 light=bright:bool?。末尾问号表示可选。")
    command("model profiles", "显示本机内置档案，不联系供应商")
    p = command("connection directory", "先看目标。仅加 --confirm 会读取 Google 原生或 OpenAI 兼容模型目录，不改本机模型")
    p.add_argument("id", help="本机连接 ID")
    p.add_argument("--expect", type=number, required=True, help="连接修订")
    p.add_argument("--pages", type=number, choices=(1, 2, 3), default=1, help="Google 最多请求页数。OpenAI 兼容只读一页")
    p.add_argument("--ticket", help="可选的本次读取编号，32 位小写十六进制。用同编号停止后续页")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--confirm", action="store_true", help="明确批准上限内的 GET 请求。已设置密钥时将发送该连接的 Key")
    mode.add_argument("--cancel", action="store_true", help="只取消对应 --ticket 的后续页")
    p = command("connection permissions", "核对连接地址和修订、视觉评审、常驻范围及逐版许可，不联系供应商")
    p.add_argument("id", help="本机连接 ID")
    for verb, label in (("judge", "视觉评审"), ("world", "已采用或默认语义素材的常驻")):
        p = command("connection " + verb, "设置指定连接的" + label + "许可。只改本机配置，不外发。")
        p.add_argument("id", help="本机连接 ID")
        p.add_argument("--connection-rev", type=number, required=True, help="已核对接收地址的连接修订号")
        p.add_argument("--expect", type=_rev, required=True, help="此项许可当前修订号。首次为 0，见 connection permissions")
        if verb == "world":
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument("--entity", help="仅该实体 ID")
            target.add_argument("--world", help="仅该世界 ID")
            target.add_argument("--all-worlds", action="store_true", help="所有世界，含以后新采用的语义素材")
        mode = p.add_mutually_exclusive_group(required=True)
        mode.add_argument("--deny", action="store_true", help="关闭这一项许可，不改变其他范围或逐版许可")
        if verb == "judge":
            mode.add_argument("--candidates", action="store_true", help="评审仅可接收匿名候选图")
            mode.add_argument("--with-references", action="store_true", help="评审可接收匿名候选及另获许可的对照图")
        else:
            mode.add_argument("--allow", action="store_true", help="允许此范围的常驻素材用于绘制，不包括评审")
            mode.add_argument("--with-judge", action="store_true", help="同时允许评审对照，仍须单独设置视觉评审许可")
    command("material list", "查看素材版本、用途和授权")
    p = command("material import", "导入本机单帧图片，生成独立新版本，默认禁止外发")
    p.add_argument("id")
    p.add_argument("--file", required=True, help="PNG、JPEG 或 WebP 文件")
    p.add_argument("--expect", type=_rev, required=True, help="上一版号，首次为 0")
    p.add_argument("--label", required=True, help="素材名称")
    p.add_argument("--purpose", choices=PURPOSES, required=True, help="素材用途，例如 actor 人物、face 面部特写、wide 全景")
    p = command("material permission", "仅许可或禁止指定连接使用指定版本，不会发图")
    p.add_argument("id")
    p.add_argument("--version", type=number, required=True)
    p.add_argument("--connection", required=True)
    p.add_argument("--connection-rev", type=number, required=True, help="核对地址后填写接收方连接的当前修订号")
    p.add_argument("--expect", type=_rev, required=True, help="该许可的当前修订号，首次为 0")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow", dest="allowed", action="store_true")
    mode.add_argument("--deny", dest="allowed", action="store_false")
    p = command("material export", "保存指定版本的规范化 PNG，不覆盖文件")
    p.add_argument("id")
    p.add_argument("--version", type=number, required=True)
    p.add_argument("--out", required=True, help="新文件名，省略扩展名时补 .png")
    command("action list", "最近 100 次动作和审计事件").add_argument("--run", help="仅查看指定运行")
    p = command("action show", "查看外发文字、参数、状态和脱敏回执")
    p.add_argument("id", help="外部动作 ID")
    p.add_argument("--run", help="较早的记录请同时提供运行号")
    command("action grants", "查看外发授权、次数余额、待核对占用和到期时间")
    p = command("action original", "保存供应商图像原件，不转换、不覆盖、不重新调用")
    p.add_argument("id", help="图像动作 ID")
    p.add_argument("--out", required=True, help="新文件名，可省略后缀，按原件格式补齐")
    command("action revoke", "撤销授权，阻止尚未提交的动作").add_argument("id", help="授权 ID")
    command("action cancel", "停止这一单的未发动作，已发部分可能计费").add_argument("id", help="运行号")
    p = command("action ack", "人工标记已核对，不补充额度、不重新发送")
    p.add_argument("id", help="待核对的动作 ID")
    p.add_argument("--note", required=True, help="本机留存核对说明，请勿写入凭据")
    p = command("node freeze", "把 LLM 节点换成指定运行中该节点的已确认输出", edit=True)
    p.add_argument("node", help="原文字节点 ID")
    p.add_argument("--run", required=True, help="含该文字动作的运行号")
    p.add_argument("--id", help="固定文字节点的新 ID")


def _secret(ask):
    if ask:
        check(sys.stdin is sys.__stdin__ and sys.stdin.isatty(),
              "请在交互式终端使用 --ask-key。自动化仅可明确选择 --key-stdin 和私有管道。", "key_input")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                return getpass.getpass("供应商 API Key（输入不显示，按回车提交）　")
        except (getpass.GetPassWarning, EOFError, OSError):
            fail("无法安全地隐藏输入，已中止。", "key_input")
    check(not sys.stdin.isatty() and stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode),
          "--key-stdin 只接受私有管道，终端请用 --ask-key。", "key_input")
    raw = sys.stdin.buffer.read(4099)
    raw = raw.removesuffix(b"\n").removesuffix(b"\r")
    check(0 < len(raw) <= 4096 and raw.isascii() and b"\n" not in raw and b"\r" not in raw,
          "密钥输入应为单行 ASCII，最多 4096 个字符。", "key_input")
    return raw.decode("ascii")


def _setting(args, group):
    names = {"connection": ("base", "timeout", "proxyPort"),
             "model": ("modelId", "connection", "capability", "builtin", "max_refs"),
             "preset": ("model", "prefix", "purpose"), "skill": ("content",)}
    patch = {name: getattr(args, name) for name in ("enabled", "name", *names[group])
             if getattr(args, name) is not None}
    if group == "skill" and args.file:
        patch["content"] = request_file(args.file)
    if group == "connection":
        if args.proxyPort is not None:
            patch["proxyMode"] = "manual" if args.proxyPort else "direct"
            if args.proxyPort:
                patch["proxyHost"] = "127.0.0.1"
        if args.protocol:
            patch["protocol"] = PROTOCOLS[args.protocol]
            if not hasattr(args, "expect"):
                patch.setdefault("base", caps.LIMITS[patch["protocol"]]["base"])
        check(hasattr(args, "expect") or "base" in patch, "请声明 --protocol 或明确提供 --base。", "args")
    if group == "connection" and getattr(args, "forget", False):
        check(not args.enabled, "撤销密钥时不能同时启用。", "args")
        patch["forget"] = True
    if group == "model":
        if args.connectionRev is not None:
            patch["connectionRev"] = args.connectionRev
        if getattr(args, "confirm_receiver", False):
            patch["confirmReceiver"] = True
        if args.skills is not None:
            patch["skills"] = [] if args.skills == "-" else args.skills.split(",")
        for name, options in (("sizes", SIZES), ("qualities", QUALITIES),
                              ("aspect_ratios", RATIOS), ("image_sizes", RESOLUTIONS)):
            raw = getattr(args, name)
            if raw is not None:
                values = raw.split(",")
                check(all(v in options for v in values) and len(set(values)) == len(values),
                      "请按帮助提供不重复的英文逗号分隔选项。", "args")
                patch[name] = ["" if v == "default" else v for v in values]
    if group == "preset":
        for name in caps.OPTIONS:
            v = getattr(args, name)
            if v is not None:
                patch[name] = "" if v == "default" else v
    obj = dict(kind=group, id=identifier(args.id), rev=getattr(args, "expect", 0), **patch)
    if group == "connection" and (args.ask_key or args.key_stdin):
        obj["key"] = _secret(args.ask_key)
    check(len(obj) > 3, "请至少指定一项要修改的配置。", "args")
    try:
        return call("/api/provider/change", obj)
    finally:
        obj.pop("key", None)


def _local_path(value):
    path = Path(os.path.abspath(value))
    check(re.fullmatch("[A-Za-z]:", path.drive) and not os.path.isreserved(path),
          "请选择本机的普通文件。", "file")
    for folder in reversed(path.parents):
        plain(folder)
    return plain(path)


def _read_file(value, extensions, limit):
    path = _local_path(value)
    check(path.is_file() and path.suffix.lower() in extensions, "请检查本机文件和扩展名。", "file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    check(0 < len(raw) <= limit, "文件为空或超出大小限制。", "file")
    return raw


def request_file(value):
    raw = _read_file(value, (".txt",), 4 * MAX_REQUEST + 3)
    try:
        return raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        fail("请求文件需要 UTF-8 文字。", "file")


def _export(url, filename, original):
    path = _local_path(filename)
    data, mime = call(url)
    formats = IMAGES[mime]
    if not path.suffix:
        path = plain(path.with_suffix(formats[0]))
    check(path.suffix.lower() in formats, f"请使用原始扩展名 {formats[0]} 或省略后缀。", "format")
    check(path.parent.is_dir() and not path.exists(), "请选择已有目录下的新文件名。", "file")
    atomic(path, data)
    return dict(path=str(path), sha256=sha(data), mime=mime, bytes=len(data), original=original)


def _actions(args):
    if getattr(args, "run", None):
        check(RUN_ID.fullmatch(args.run), "请检查运行号。", "run_id")
        return {"actions": call("/api/runs/" + args.run)["actions"]}
    return call("/api/actions")


def _route(spec):
    if spec.get("localEndpoint"):
        return "本机直连"
    if spec.get("proxyMode") == "auto":
        return "根据当前系统代理设置选择"
    if spec.get("proxyPort"):
        return f"{spec.get('proxyHost', '127.0.0.1')}:{spec['proxyPort']} · CONNECT"
    return "直连"


def _permissions(args):
    conn = identifier(args.id, "连接 ID")
    if args.key == "connection permissions":
        cfg = call("/api/providers")
        item = next((c for c in cfg["connections"] if c["id"] == conn), None)
        check(item, "未找到此连接。请查看 connection list。", "connection_missing", 404)
        receiver = {k: item[k] for k in ("id", "rev", "name", "protocol", "base", "enabled", "configured")}
        receiver["route"] = _route(item)
        result = dict(test=cfg["test"], connection=receiver)
        for key in ("judge_permissions", "world_permissions", "permissions"):
            result[key] = [p for p in cfg[key] if p["connection"] == conn]
        return result
    change = dict(connection=conn, connectionRev=args.connection_rev, rev=args.expect, enabled=not args.deny)
    if args.key == "connection judge":
        change.update(kind="judge_permission", allowCandidates=args.candidates or args.with_references,
                      allowReferences=args.with_references)
    else:
        target = args.entity if args.entity is not None else args.world
        # Never infer the wildcard from missing data or accept it through a single-world option.
        if not args.all_worlds:
            check(target and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", target),
                  "请填写单个世界或实体 ID。授权全部世界须明确使用 --all-worlds。", "args")
        change.update(kind="world_permission", scopeType="entity" if args.entity is not None else "world",
                      scopeTarget="*" if args.all_worlds else target, allowJudge=args.with_judge)
    return call("/api/provider/change", change)


def execute(args):
    group, verb = args.key.split()
    if args.key == "skill history":
        body = {"id": identifier(args.id)}
        if args.before is not None:
            body["before"] = args.before
        return call("/api/provider/skill-history", body)
    if args.key in ("skill copy", "skill rollback"):
        body = dict(kind="skill", id=identifier(args.id), rev=getattr(args, "expect", 0),
                    source=identifier(getattr(args, "source", args.id)), sourceRev=args.from_rev)
        if getattr(args, "name", None):
            body["name"] = args.name
        return call("/api/provider/change", body)
    if args.key == "model profiles":
        cfg = call("/api/providers")
        return dict(profiles=cfg["profiles"], definitions=cfg["definitions"])
    if args.key in ("connection permissions", "connection judge", "connection world"):
        return _permissions(args)
    if args.key == "connection directory":
        conn = next((c for c in call("/api/providers")["connections"] if c["id"] == args.id), None)
        check(conn and conn["rev"] == args.expect and conn["protocol"] in (caps.GOOGLE, caps.OPENAI),
              "连接不存在、修订或协议不符。请检查 connection list。", "conflict", 409)
        if args.cancel:
            check(args.ticket, "请提供待停止的目录读取编号 --ticket。", "args")
            return call("/api/provider/directory-cancel", dict(id=args.id, rev=args.expect, ticket=args.ticket))
        pages = args.pages if conn["protocol"] == caps.GOOGLE else 1
        if not args.confirm:
            return dict(target=conn["base"] + "/models", protocol=conn["protocol"], method="GET",
                        pages=pages, sent=False, route=_route(conn),
                        warning="已设置密钥时将发送该连接密钥。请确认目标和页数后再加 --confirm。")
        request = dict(id=args.id, rev=args.expect, pages=pages, confirm=True)
        if args.ticket:
            request.update(ticket=args.ticket)
        return call("/api/provider/directory", request)
    if group in CONFIG:
        if verb != "list":
            return _setting(args, group)
        cfg = call("/api/providers")
        return {"test": cfg["test"], group + "s": cfg[group + "s"], "references": cfg["references"]}
    if group == "material":
        if verb == "list":
            cfg = call("/api/providers")
            return {k: cfg[k] for k in ("materials", "permissions", "references", "test")}
        key = identifier(args.id)
        if verb == "permission":
            return call("/api/provider/change", dict(kind="permission", rev=args.expect, material=key,
                        connectionRev=args.connection_rev,
                        version=args.version, connection=identifier(args.connection), enabled=args.allowed))
        if verb == "export":
            return _export(f"/api/materials/{key}/{args.version}", args.out, False)
        data = _read_file(args.file, (".png", ".jpeg", ".jpg", ".webp"), 16 * 1024 * 1024)
        return call("/api/material/import", dict(id=key, version=args.expect, label=args.label,
                    purpose=args.purpose, data=base64.b64encode(data).decode("ascii")))
    if verb == "grants":
        cfg = call("/api/providers")
        return {k: cfg[k] for k in ("grants", "usage", "test", "parallel")}
    if verb == "list":
        return _actions(args)
    check(RUN_ID.fullmatch(args.id), "请提供完整的 32 位 ID。", "action_id")
    if verb == "original":
        return _export("/api/originals/" + args.id, args.out, True)
    if verb == "show":
        matches = [item for item in _actions(args)["actions"] if item["id"] == args.id]
        check(matches, "未找到动作。较早的记录请加 --run 和原运行号。", "action_missing", 404)
        return matches[0]
    return call("/api/provider/control", dict(id=args.id, op=verb, **({"note": args.note} if verb == "ack" else {})))


def schema(args, graph):
    target = next((n for n in graph["nodes"] if n["id"] == args.id), None)
    check(target and target["type"].endswith(".LLM"), "请选择当前图的 LLM 节点。", "structure")
    rows = []
    for decl in args.field:
        key, assignment, desc = decl.removesuffix("?").partition("=")
        name, colon, desc = desc.partition(":")
        kind, options, choices = desc.partition(":")
        check(assignment and colon and bool(options) == (kind == "enum"),
              "请按 稳定ID=名称:类型 声明字段。枚举需另附 :选项1,选项2。", "structure")
        row = dict(id=key, name=name, type=kind, required=not decl.endswith("?"))
        if options:
            row.update(options=choices.split(","))
        rows.append(row)
    return dict(op="set", id=target["id"], data=dict(field="custom", structure=encode(rows)))


def freeze(args, graph):
    target = next((n for n in graph["nodes"] if n["id"] == args.node), None)
    check(target and target["type"].endswith(".LLM"), "请选择当前图的 LLM 节点。", "fixed_input")
    check(RUN_ID.fullmatch(args.run), "请检查运行号。", "run_id")
    original = call("/api/runs/" + args.run)
    check(original["flow"] == args.flow and original["rev"] == args.expect,
          "请使用当前工作流同一修订的文字结果，或回到原工作流复核。", "fixed_input", 409)
    matches = [a for a in original["actions"] if a["node"] == args.node and a["kind"] == "text"
               and a["state"] == "confirmed" and a.get("output") and a["output"].get("hash")]
    check(len(matches) == 1, "该运行没有此节点的唯一完整文字结果。", "fixed_input", 409)
    item = matches[0]
    value = item["output"]
    check(target["data"]["field"] == value["field"],
          "该文字输出的字段与节点选择不符。请回到原修订核对。", "fixed_input", 409)
    op = dict(op="replace", type="FixedText", ids=[args.node],
              data={"source": item["id"], "sourceHash": value["hash"], "field": value["field"],
                    "structure": encode(value["schema"]) if value["field"] == "custom" else ""})
    if args.id:
        op["id"] = identifier(args.id)
    return op


def bindings(graph):
    """Advisory import notes only. The service rechecks the signed dependencies."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    kinds = {key: n["type"].split(".")[-1] for key, n in nodes.items()}
    if not set(kinds.values()) & {"LLM", "Generate", "FixedText", "Materials"}:
        return {}
    from .outbound import selection

    cfg = call("/api/providers")
    connections, models, presets = ({v["id"]: v for v in cfg[k]} for k in ("connections", "models", "presets"))
    incoming = {e["target"]: e["source"] for e in graph["edges"] if e["targetHandle"] == "text"}
    notes = ["图文件只含引用。预设、历史文字、素材、密钥和外发许可均须在本机核对。"]
    for key, kind in kinds.items():
        data = nodes[key]["data"]
        if kind in ("LLM", "Generate"):
            p = presets.get(data["preset"])
            m = models.get(p["model"]) if p else None
            c = connections.get(m["connection"]) if m else None
            expected = "text" if kind == "LLM" else "edit" if kinds.get(incoming.get(key)) == "Materials" else "image"
            if not c or not c["configured"] or not all(v["enabled"] for v in (p, m, c)):
                notes.append(f"{key} 缺少可用预设、模型或连接。请检查 {data['preset'] or '未绑定的预设'}。")
            elif m.get("receiverChanged"):
                notes.append(f"{key} 的模型收件方已变化，请重新声明模型并核对预设。")
            elif m["capability"] != expected:
                notes.append(f"{key} 需要 {expected} 能力，请重新绑定。")
            else:
                notes.append(f"{key} 将使用本机 {p['id']}、{m['modelId']} 和 {c['base']}，请核对目标。")
        if data.get("skill"):
            key_id = data["skill"]
            skill = next((v for v in cfg["skills"] if v["id"] == key_id and v["enabled"]), None)
            notes.append(f"{key} 引用本机 Skill {key_id}，请检查正文和收件方。" if skill else
                         f"{key} 引用了不存在或已停用的 Skill {key_id}。")
        if kind == "Materials":
            try:
                for k, version, purpose in selection(data["selection"]):
                    if not any(v["id"] == k and v["version"] == version and v["purpose"] == purpose
                               for v in cfg["materials"]):
                        notes.append(f"{key} 缺少 {k}@{version}:{purpose}。")
            except Fault:
                notes.append(f"{key} 请重新选择具体的素材版本和用途。")
        if kind == "FixedText":
            notes.append(f"{key} 请用原输入预演，检查历史文字和摘要。")
    return {"bindingWarnings": notes}


def grant(args, plan):
    supplied = (args.accept_cost, args.cap, args.parallel, args.hours)
    if not plan.get("external"):
        check(not any(supplied) and not args.accept_output, "本机工作流无需外发授权，请移除额度选项。", "args")
        return {}
    check(args.probe_run and args.approval and plan.get("canPublish"),
          "需先完整试跑，再用 flow plan --probe-run 核对同一修订及预演摘要。", "approval", 409)
    check(all(supplied), "发布需要另行授权。请明确指定 --accept-cost count、--cap、--parallel 和 --hours。",
          "not_authorized", 409)
    grant = dict(acceptCost=args.accept_cost, cap=args.cap, parallel=args.parallel, hours=args.hours)
    if args.accept_output:
        grant.update(acceptOutput=args.accept_output)
    return {"grant": grant}


def _expires(epoch):
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


def reference_summary(ref):
    image = ref.get("image") or {}
    mid = ref.get("material_id") or ref.get("id", "")
    version = ref.get("material_version") or ref.get("version", "")
    label = f"{mid}@{version}:{ref.get('purpose', '')}"
    if ref.get("binding_id"):
        label += f"　绑定 {ref['binding_id']} r{ref.get('binding_rev') or '?'}"
    fingerprint = image.get("sha256") or ref.get("sha256", "")
    if ref.get("cropBox"):
        crop = ",".join(map(str, ref["cropBox"]))
        source = ref.get("sourceSha256") or ref.get("sourceMaterialSha256", "")
        return f"{label}　裁切 x,y,宽,高={crop}　裁片 {fingerprint}　原图 {source}"
    return label + ("　规范化 PNG　" + fingerprint if fingerprint else "")


def _receiver(name, spec):
    print(f"{name}　{spec['connection']} r{spec['connectionRev']}　{spec['target']}　"
          f"模型 {spec['model']}　协议 {spec['protocol']}")
    print("  连接方式　" + _route(spec))
    if spec.get("preset"):
        print(f"  预设 {spec['preset']} r{spec['presetRev']}")
    if spec.get("kind") in ("image", "edit"):
        for key in (("aspect_ratio", "image_size") if spec["protocol"] == caps.GOOGLE else ("size", "quality")):
            pending = key == "aspect_ratio" and (spec.get("ratioBinding") or {}).get("pending")
            actual = "待生成" if pending else spec.get(key) or "不发送"
            print(f"  {caps.OPTIONS[key][1]}　{actual}　来源 {spec.get('parameterSources', {}).get(key, 'default')}")


def show_impact(value):
    scope = "隔离测试" if value.get("test") or any(a.get("test") for a in value["actions"]) else "正式连接"
    print(f"{scope}　预计 {value['count']} 次外发，目标 {value['images']} 张图　{value['cost']}")
    if value["count"]:
        print("按最坏路径核对次数，金额未知。尚未发送。")
    if value.get("variableOutput"):
        print("Google 实际输出张数及费用未知。只交付单张有效图。接受此风险需另加 --accept-output variable。")
    if value.get("fixedInput"):
        print("含固定文字的路径只接受原请求、原上下文和原上游文字。新键仍会调用绘图模型。")
    if value.get("skipped"):
        print("本次跳过　" + "、".join(value["skipped"]))
    for a in value["actions"]:
        label = f"{a['node']}　{a['kind']}" + ("　条件触发" if a.get("conditional") else "")
        if a["kind"] == "judge":
            for i, seat in enumerate(a["seats"], 1):
                refs = len(a["refs"]) if seat.get("sendRefs") else 0
                _receiver(f"{label}　第 {i} 席　对照图 {refs} 张", seat)
        elif a["kind"] == "repair":
            _receiver(label + "　返修", a["repairSpec"])
            if a.get("rejudgeSpec"):
                _receiver(label + "　返修复审", a["rejudgeSpec"])
        else:
            _receiver(label, a)
        if a.get("skill"):
            skill = a["skill"]
            print(f"  Skill {skill['id']} r{skill['rev']}　{skill['sha256']}　正文已包含在下方内容中")
        if a.get("ratioBinding"):
            link = a["ratioBinding"]
            print(f"  画幅来自 {link['node']}.{link['port']}　" + ("待生成" if link["pending"] else "已固定") +
                  "　允许 " + "、".join(link["allowed"]))
        if a.get("system"):
            print("  系统提示　" + encode(a["system"]))
        if a["kind"] in ("judge", "repair"):
            print("  送审或返修说明　" + encode(a["previewText"]))
        elif a["pending"]:
            print("  外发文字尚待上游生成。可先用 --stop-at 运行到文字步骤。")
            print("  待生成位置、固定文字与上下文　" + encode(a["previewText"]))
        else:
            print("  外发文字　" + encode(a["prompt"]))
        print("  允许的上下文字段　" + ("、".join(a["contextKeys"]) or "无"))
        for i, ref in enumerate(a["refs"], 1):
            print(f"  参考 {i}　{reference_summary(ref)}")
        for i, ref in enumerate(a.get("pixelSources", []), 1):
            print(f"  合成图来源 {i}　{reference_summary(ref)}")
    if value.get("approval"):
        print(f"预演有效至 {_expires(value['expires'])}　仅限本次输入和修订，未发送。")
        print(f"--approval {value['approval']}")


def show_actions(actions):
    for a in actions:
        print(f"{a['id']}　{a['state']}　{a['node']} · {a['kind']}　运行 {a['run']}")
        if a.get("original"):
            print(f"  供应商原件 {a['receipt']['format']}　{a['original']}")
        if a.get("fault"):
            print("  " + encode(a["fault"]))


def show(key, result):
    if key == "run estimate":
        print(f"{result['flow']}　修订 --expect {result['rev']}")
        show_impact(result)
    elif key == "connection permissions":
        print("隔离测试连接" if result["test"] else "正式模式 · 仅查看本机配置")
        receiver = result["connection"]
        print(f"{receiver['id']}　{receiver['base']}　{receiver['route']}　--connection-rev {receiver['rev']}")
        for field, label in (("judge_permissions", "评审许可"), ("world_permissions", "常驻范围"), ("permissions", "逐版素材")):
            for row in result[field]:
                hint = "（连接已变更，须重新核对）" if row["connectionRev"] != receiver["rev"] else ""
                print(f"{label}　--expect {row['rev']}　{encode(row)}{hint}")
        print("未设许可的项目用 --expect 0。常驻范围可以重叠，逐版显式禁止优先。")
    elif key in ("material export", "action original"):
        print(("供应商原件" if result["original"] else "素材 PNG") + "　" + result["path"])
        print(f"{result['bytes']} 字节　SHA-256 {result['sha256']}")
    elif key == "action list":
        show_actions(result["actions"])
        if not result["actions"]:
            print("暂无外部动作。")
    elif key == "action grants":
        print("累计占用　" + encode(result["usage"]))
        for grant in result["grants"]:
            print(f"{grant['id']}　{grant['scope']}　{grant['target']}　{grant['status']}　"
                  f"剩余 {grant['remaining']}/{grant['cap']}　未决 {grant['unknown']}　"
                  f"到期 {_expires(grant['expires'])}")
    elif key.endswith(" list"):
        print("隔离测试连接" if result["test"] else "正式模式 · 仅查看本机配置")
        rows = result[key.split()[0] + "s"]
        for row in rows:
            print(encode(row))
        for permission in result.get("permissions", []):
            print("素材许可　" + encode(permission))
        if not rows:
            print("尚无记录。")
    else:
        print(encode(result))
