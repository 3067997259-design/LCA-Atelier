"""CLI subcommands for M2.6 semantic assets, scene resolution, and M2.7 blind review & experiments."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

from .common import check, encode, fail, identifier, parse, plain
from .control import call
from .provider_data import PURPOSES

GROUPS = {
    "entity": "语义实体管理（角色、场所、物件、风格）",
    "binding": "语义实体与素材版本绑定",
    "scene": "独立场景、镜头、构图、修订、试跑和 RC1 解析",
    "blind": "M2.7 既有图盲评（先投票后揭盲）",
    "exp": "M2.7 对照实验与受控多候选批次",
}

UNIQUE_OPTIONS = ("--scene-file", "--scope-file", "--reason", "--crop", "--clear-crop")


def _crop(value: str) -> list[int]:
    check(re.fullmatch(r"[0-9]{1,8}(?:,[0-9]{1,8}){3}", value),
          "请用 --crop x,y,宽,高 指定四个非负像素数，中间用英文逗号分隔。", "bad_crop")
    return [int(n) for n in value.split(",")]


def _read_json_input(file_path: str | None, use_stdin: bool) -> dict:
    if use_stdin:
        raw = sys.stdin.buffer.read(524289)
        check(len(raw) <= 524288, "JSON 输入超过 512 KiB。", "file")
    else:
        check(bool(file_path), "请提供 --file 或 --stdin")
        p = plain(Path(os.path.abspath(file_path)))
        check(p.is_file() and p.stat().st_size <= 524288, "JSON 文件不存在或超过 512 KiB", "file")
        raw = p.read_bytes()
    obj = parse(raw)
    check(type(obj) is dict, "输入须为 JSON 对象", "bad_json")
    return obj


def _parse_mappings(items: list[str]) -> list[dict]:
    out = []
    for raw in items:
        if "@" in raw:
            ext_id, branch = raw.split("@", 1)
        else:
            ext_id, branch = raw, ""
        out.append({"externalId": ext_id.strip(), "branchId": branch.strip()})
    return out


def _resolve_cli_visual_spec(args, *, kind: str | None = None) -> dict | None:
    if getattr(args, "visual_preset", None):
        from .acg_layout import canonical_visual_spec
        return canonical_visual_spec(args.visual_preset, kind=kind)
    if getattr(args, "visual_spec_file", None):
        return _read_json_input(args.visual_spec_file, False)
    if getattr(args, "visual_spec", None) is not None:
        obj = parse(args.visual_spec.encode("utf-8"))
        check(type(obj) is dict, "--visual-spec 须为 JSON 对象", "bad_json")
        return obj
    return None


def _read_text_file(file_path: str) -> str:
    p = plain(Path(os.path.abspath(file_path)))
    check(p.is_file() and p.stat().st_size <= 65536, "文本文件不存在或超过 64 KiB", "file")
    return p.read_text(encoding="utf-8").strip()


def _resolve_cli_asset_fields(args) -> dict[str, str]:
    out: dict[str, str] = {}
    if getattr(args, "asset_preset", None):
        from .acg_layout import canonical_asset_prompt
        out.update(canonical_asset_prompt(args.asset_preset))
    if getattr(args, "asset_prompt_file", None):
        out["assetPrompt"] = _read_text_file(args.asset_prompt_file)
    elif getattr(args, "asset_prompt", None) is not None:
        out["assetPrompt"] = args.asset_prompt.strip()
    if getattr(args, "judge_note", None) is not None:
        out["judgeNote"] = args.judge_note.strip()
    return out


def register(command, number):
    # --- entity ---
    p = command("entity list", "列出语义实体与绑定")
    p.add_argument("--world", help="按世界 ID 过滤")
    p.add_argument("--kind", choices=("character", "place", "object", "style"), help="按类型过滤")

    p = command("entity show", "查看单个语义实体及修订历史")
    p.add_argument("id", help="实体 ID")

    p = command("entity create", "创建语义实体（角色/场所/物件/风格）")
    p.add_argument("--id", help="实体 ID（省略自动生成）")
    p.add_argument("--kind", required=True, choices=("character", "place", "object", "style"))
    p.add_argument("--world", required=True, help="世界 ID，如 demo")
    p.add_argument("--name", required=True, help="显示名称")
    p.add_argument("--alias", action="append", default=[], help="别名，可重复")
    p.add_argument("--tag", action="append", default=[], help="标签，可重复")
    p.add_argument("--public-desc", default="", help="可选外发描述")
    p.add_argument("--allow-public-desc", action="store_true", help="允许外发描述文字")
    p.add_argument("--private-notes", default="", help="仅留本机的私有备注")
    p.add_argument("--map", dest="mappings", action="append", default=[], help="外部 ID 映射，如 qingxi 或 qingxi@alt")
    p.add_argument("--strict-branch", action="store_true", help="拒绝未显式登记分支的外部映射")
    p.add_argument("--source", default="author", help="来源标注")
    vs_c = p.add_mutually_exclusive_group()
    vs_c.add_argument("--visual-spec", help="实体体态/模数规格 JSON 字符串")
    vs_c.add_argument("--visual-spec-file", help="实体体态/模数规格 JSON 文件路径")
    vs_c.add_argument("--visual-preset", choices=("taozi", "qingxi", "rooftop", "library", "notebook", "book"),
                      help="套用内置 ACG 体态或建筑/书本相对尺预设")

    p = command("entity update", "按期望修订更新语义实体")
    p.add_argument("id", help="实体 ID")
    p.add_argument("--expect", type=number, required=True, help="当前实体修订号")
    p.add_argument("--name", help="新显示名")
    p.add_argument("--alias", action="append", help="覆盖别名列表（可重复）")
    p.add_argument("--tag", action="append", help="覆盖标签列表（可重复）")
    p.add_argument("--public-desc", help="外发描述")
    p.add_argument("--allow-public-desc", choices=("true", "false"), help="是否允许外发描述")
    p.add_argument("--private-notes", help="私有备注")
    p.add_argument("--map", dest="mappings", action="append", help="覆盖外部 ID 映射（如 ext 或 ext@branch）")
    p.add_argument("--strict-branch", choices=("true", "false"))
    p.add_argument("--enabled", choices=("true", "false"))
    vs_u = p.add_mutually_exclusive_group()
    vs_u.add_argument("--visual-spec", help="更新实体体态/模数规格 JSON 字符串（传 {} 清空）")
    vs_u.add_argument("--visual-spec-file", help="更新实体体态/模数规格 JSON 文件路径")
    vs_u.add_argument("--visual-preset", choices=("taozi", "qingxi", "rooftop", "library", "notebook", "book"),
                      help="套用内置 ACG 体态或建筑/书本相对尺预设")

    p = command("entity history", "查看语义实体所有历史修订")
    p.add_argument("id")

    # --- binding ---
    p = command("binding list", "列出资产绑定")
    p.add_argument("--entity", help="按实体 ID 过滤")

    p = command("binding create", "将素材精确版本绑定到语义实体")
    p.add_argument("--id", help="绑定 ID（省略自动生成）")
    p.add_argument("--entity", required=True, help="实体 ID")
    p.add_argument("--material", required=True, help="素材 ID")
    p.add_argument("--version", type=number, required=True, help="素材精确版本号")
    p.add_argument("--purpose", required=True, choices=PURPOSES)
    p.add_argument("--crop", type=_crop, metavar="X,Y,W,H", help="原图左上角起算的像素框，宽高至少 16。不改原图")
    p.add_argument("--variant", default="", help="服装或变体标识，如 summer")
    p.add_argument("--status", default="adopted", choices=("candidate", "adopted", "default", "disabled"))
    p.add_argument("--priority", type=int, default=50, help="优先级 0–1000")
    p.add_argument("--branch", help="限定分支条件")
    p.add_argument("--perspective", choices=("first_person", "third_person", "any"))
    p.add_argument("--role-label", default="", help="外发图号角标，如 晴汐夏装全身正面")
    ap_c = p.add_mutually_exclusive_group()
    ap_c.add_argument("--asset-prompt", help="随图外发的造型剪裁与防走样锚定词")
    ap_c.add_argument("--asset-prompt-file", help="随图造型锚定词文本文件路径")
    ap_c.add_argument("--asset-preset", choices=("taozi_outing", "taozi_home", "qingxi_summer"),
                      help="套用内置造型绑定锚定预设（含 assetPrompt 与 judgeNote）")
    p.add_argument("--judge-note", help="发往服设评委席的该图防走样要点（可选）")
    p.add_argument("--notes", default="", help="私有备注")

    p = command("binding update", "按期望修订更新绑定（状态/版本/服装/优先级/随图锚定词）")
    p.add_argument("id", help="绑定 ID")
    p.add_argument("--expect", type=number, required=True, help="当前绑定修订号")
    p.add_argument("--material", help="素材 ID")
    p.add_argument("--version", type=number, help="素材版本号")
    p.add_argument("--purpose", choices=PURPOSES)
    box = p.add_mutually_exclusive_group()
    box.add_argument("--crop", type=_crop, metavar="X,Y,W,H", help="修改裁切区域。不传保留原框，换版时需重新检查")
    box.add_argument("--clear-crop", action="store_true", help="移除裁切框，下次使用完整原图")
    p.add_argument("--variant", help="服装或变体")
    p.add_argument("--status", choices=("candidate", "adopted", "default", "disabled"))
    p.add_argument("--priority", type=int)
    p.add_argument("--role-label", help="外发图号角标")
    ap_u = p.add_mutually_exclusive_group()
    ap_u.add_argument("--asset-prompt", help="更新随图造型锚定词（传空字符串清空）")
    ap_u.add_argument("--asset-prompt-file", help="从文本文件更新随图造型锚定词")
    ap_u.add_argument("--asset-preset", choices=("taozi_outing", "taozi_home", "qingxi_summer"),
                      help="套用内置造型绑定锚定预设（含 assetPrompt 与 judgeNote）")
    p.add_argument("--judge-note", help="更新该图评委防走样要点（传空字符串清空）")
    p.add_argument("--notes")

    p = command("binding register-run", "将已交付运行显式登记为候选素材绑定（不自动设为默认）")
    p.add_argument("--run", required=True, help="已交付运行号")
    p.add_argument("--entity", required=True, help="实体 ID")
    p.add_argument("--purpose", required=True, choices=PURPOSES)
    p.add_argument("--variant", default="")
    p.add_argument("--label", default="")

    p = command("binding history", "查看绑定历史修订")
    p.add_argument("id")

    # --- scene ---
    p = command("scene resolve", "本机确定性解析场景输入并展示选图、排除与缺失解释（零模型请求）")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="场景 JSON 文件")
    src.add_argument("--stdin", action="store_true", help="从标准输入读取场景 JSON")
    src.add_argument("--text", help="纯文本镜头请求")
    p.add_argument("--flow", help="按指定草稿中的语义节点规则解析")
    p.add_argument("--world", help="纯文本模式下的世界 ID")
    p.add_argument("--order", choices=("actor-first", "place-first", "input-order", "priority"))
    p.add_argument("--missing-close", choices=("fallback_wide", "stop", "omit", "describe"))
    p.add_argument("--missing-actor", choices=("stop", "omit", "describe"))

    # --- blind (M2.7 E1) ---
    command("blind list", "列出既有图盲评会话")
    p = command("blind create", "基于 2–3 笔已交付运行建立盲评对照组（零新增绘制）")
    p.add_argument("--question", required=True, help="评审问题/镜头目标")
    p.add_argument("--runs", required=True, nargs="+", help="2–3 个已交付运行号")
    p.add_argument("--seats", nargs="+", default=["seat_a", "seat_b"], help="独立评审席位名称")
    p.add_argument("--rubric", nargs="+", default=["身份一致", "镜头构图", "氛围表现"], help="评分维度")

    p = command("blind show", "查看盲评（未揭盲前不泄露模型/路线/他席评语）")
    p.add_argument("id", help="盲评 ID")
    p.add_argument("--seat", help="以指定席位视角读取")

    p = command("blind vote", "提交某一评审席位的匿名打分与理由")
    p.add_argument("id", help="盲评 ID")
    p.add_argument("--seat", required=True, help="席位名")
    p.add_argument("--file", help="评分 JSON 文件")
    p.add_argument("--stdin", action="store_true", help="从标准输入读取评分 JSON")

    p = command("blind unblind", "揭盲并输出完整映射与统计结果")
    p.add_argument("id", help="盲评 ID")

    # --- exp (M2.7 E2/E3) ---
    command("exp list", "列出对照实验与受控多候选批次")
    p = command("exp create", "创建同题对照实验 (E2)")
    p.add_argument("--file", help="实验定义 JSON 文件")
    p.add_argument("--stdin", action="store_true", help="从 stdin 读取实验定义")

    p = command("exp show", "查看实验详情与统计指标")
    p.add_argument("id")

    p = command("exp reaggregate", "更换汇总规则/门槛重算已有结果（零新增生图）")
    p.add_argument("id")
    p.add_argument("--rule", required=True, choices=("mean", "median", "floor"))
    p.add_argument("--threshold", type=int, required=True)

    p = command("exp batch", "创建受控多候选子单批排 (E3)")
    p.add_argument("--file", help="批排定义 JSON 文件")
    p.add_argument("--stdin", action="store_true")

    p = command("exp cancel", "取消批次中尚未发送的子单 (E3)")
    p.add_argument("id")

    p = command("exp decide", "记录批次决定，采用已交付子单或全拒 (E3)")
    p.add_argument("id", help="批次 ID")
    p.add_argument("decision", help="子单运行号或 reject_all")
    p.add_argument("--reason", default="", help="决定理由")


def execute(args):
    k = args.key
    if k == "entity list":
        q = []
        if args.world:
            q.append("world=" + args.world)
        if args.kind:
            q.append("kind=" + args.kind)
        return call("/api/semantic/overview" + ("?" + "&".join(q) if q else ""))
    if k == "entity show":
        return call("/api/semantic/entity/" + identifier(args.id, "实体 ID"))
    if k == "entity history":
        return call("/api/semantic/entity/" + identifier(args.id, "实体 ID") + "/history")
    if k == "entity create":
        payload = {
            "kind": args.kind, "world_id": args.world, "name": args.name,
            "aliases": args.alias, "tags": args.tag, "publicDesc": args.public_desc,
            "allowPublicDesc": bool(args.allow_public_desc), "privateNotes": args.private_notes,
            "externalMappings": _parse_mappings(args.mappings), "strictBranch": bool(args.strict_branch),
            "source": args.source,
        }
        if args.id:
            payload["id"] = args.id
        vspec = _resolve_cli_visual_spec(args, kind=args.kind)
        if vspec is not None:
            payload["visualSpec"] = vspec
        return call("/api/semantic/entity", payload)
    if k == "entity update":
        payload = {"id": args.id, "rev": args.expect}
        if args.name is not None:
            payload["name"] = args.name
        if args.alias is not None:
            payload["aliases"] = args.alias
        if args.tag is not None:
            payload["tags"] = args.tag
        if args.public_desc is not None:
            payload["publicDesc"] = args.public_desc
        if args.allow_public_desc is not None:
            payload["allowPublicDesc"] = args.allow_public_desc == "true"
        if args.private_notes is not None:
            payload["privateNotes"] = args.private_notes
        if args.mappings is not None:
            payload["externalMappings"] = _parse_mappings(args.mappings)
        if args.strict_branch is not None:
            payload["strictBranch"] = args.strict_branch == "true"
        if args.enabled is not None:
            payload["enabled"] = args.enabled == "true"
        vspec = _resolve_cli_visual_spec(args)
        if vspec is not None:
            payload["visualSpec"] = vspec
        return call("/api/semantic/entity", payload)

    if k == "binding list":
        ov = call("/api/semantic/overview")
        if args.entity:
            return {"bindings": [b for b in ov["bindings"] if b["entity_id"] == args.entity]}
        return {"bindings": ov["bindings"]}
    if k == "binding history":
        return call("/api/semantic/binding/" + identifier(args.id, "绑定 ID") + "/history")
    if k == "binding create":
        cond = {}
        if args.branch:
            cond["branchId"] = args.branch
        if args.perspective:
            cond["perspective"] = args.perspective
        payload = {
            "entity_id": args.entity, "material_id": args.material, "material_version": args.version,
            "purpose": args.purpose, "variant": args.variant, "status": args.status,
            "priority": args.priority, "conditions": cond, "notes": args.notes,
        }
        if args.role_label:
            payload["roleLabel"] = args.role_label
        payload.update(_resolve_cli_asset_fields(args))
        if args.crop is not None:
            payload["cropBox"] = args.crop
        if args.id:
            payload["id"] = args.id
        return call("/api/semantic/binding", payload)
    if k == "binding update":
        payload = {"id": args.id, "rev": args.expect}
        if args.crop is not None or args.clear_crop:
            payload["cropBox"] = args.crop
        for attr, key in (("material", "material_id"), ("version", "material_version"),
                          ("purpose", "purpose"), ("variant", "variant"), ("status", "status"),
                          ("priority", "priority"), ("role_label", "roleLabel"), ("notes", "notes")):
            v = getattr(args, attr)
            if v is not None:
                payload[key] = v
        payload.update(_resolve_cli_asset_fields(args))
        return call("/api/semantic/binding", payload)
    if k == "binding register-run":
        payload = {"run": args.run, "entity_id": args.entity, "purpose": args.purpose, "variant": args.variant}
        if args.label:
            payload["label"] = args.label
        return call("/api/semantic/register-run", payload)

    if k == "scene resolve":
        body = {"request": args.text} if args.text else _read_json_input(args.file, args.stdin)
        payload: dict = {"body": body}
        if args.flow:
            payload["flow"] = args.flow
        cfg = {}
        if args.world:
            cfg["worldId"] = args.world
        if args.order:
            cfg["order"] = args.order
        if args.missing_close:
            cfg["missingClose"] = args.missing_close
        if args.missing_actor:
            cfg["missingActor"] = args.missing_actor
        if cfg:
            payload["config"] = cfg
        return call("/api/semantic/resolve", payload)

    if k == "blind list":
        return call("/api/blind")
    if k == "blind create":
        return call("/api/blind/create", {
            "question": args.question, "runs": args.runs, "seats": args.seats, "rubric": args.rubric,
        })
    if k == "blind show":
        path = f"/api/blind/{args.id}" + (f"/seat/{args.seat}" if args.seat else "")
        return call(path)
    if k == "blind vote":
        data = _read_json_input(args.file, args.stdin)
        data["review_id"] = args.id
        data["seat"] = args.seat
        return call("/api/blind/vote", data)
    if k == "blind unblind":
        return call("/api/blind/unblind", {"id": args.id})

    if k == "exp list":
        return call("/api/experiments")
    if k == "exp create":
        return call("/api/experiments/create", _read_json_input(args.file, args.stdin))
    if k == "exp show":
        return call(f"/api/experiments/{args.id}")
    if k == "exp reaggregate":
        return call("/api/experiments/reaggregate", {
            "id": args.id, "rule": args.rule, "threshold": args.threshold,
        })
    if k == "exp batch":
        return call("/api/experiments/batch", _read_json_input(args.file, args.stdin))
    if k == "exp cancel":
        return call("/api/experiments/cancel", {"id": args.id})
    if k == "exp decide":
        return call("/api/experiments/decide", {"id": args.id, "decision": args.decision, "reason": args.reason})
    return None


def show(key: str, result: dict) -> bool:
    if not key.startswith(("entity ", "binding ", "scene ", "blind ", "exp ")):
        return False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return True
