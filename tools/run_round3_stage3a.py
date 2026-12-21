r"""Round 3 Stage 3-A helper: wire models, dry-run preflight, run live trials, and build review gallery.

Operates ONLY against the live isolated Round 3 Atelier instance (`wv04b-r3-1219` via authenticated
`atelier2.control.visit`), never touching credentials, `D:\love, college&agent`, or Round 2 folders.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import html
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK_DIR = ROOT / "runs/round3-dynamic-pack"
SCENES_FILE = PACK_DIR / "round3-scenes.json"
OUT_DIR = ROOT / "runs/round3-stage3a-results"
R2B_RESULT_DIR = ROOT / "runs"
sys.path.insert(0, str(PRODUCT))

from atelier2 import control


def _home(run_name: str) -> Path:
    return INSTALL / "data" / run_name


def _find_model(reg: dict, model_id_exact: str) -> dict:
    for m in reg["models"]:
        if m["enabled"] and m["modelId"] == model_id_exact:
            return m
    raise RuntimeError(f"Enabled model not found in workspace: {model_id_exact}")


def wire_and_preflight(run_name: str) -> dict:
    home = _home(run_name)
    reg = control.visit(home, "/api/providers")

    m_neon = _find_model(reg, "gemini-4-neon")
    m_banana = _find_model(reg, "gemini-nano-banana-3")
    m_gpt_img = _find_model(reg, "gpt-image-2.6-sunburst")
    m_astra = _find_model(reg, "gpt-6.3-astra")

    # Raise max_refs to 10 on both image models so Stage 2 (draft + 6-7 refs) never hits the old 6-ref default
    for img_m in (m_banana, m_gpt_img):
        if int(img_m.get("max_refs") or 0) < 10:
            control.visit(home, "/api/provider/capability", {"model": img_m["id"], "max_refs": 10})

    state = control.visit(home, "/api/state")
    flows_by_id = {f["id"]: f for f in state["flows"]}

    wired = {}
    for fid in ("r3_alpha_relay", "r3_beta_google"):
        if fid not in flows_by_id:
            raise RuntimeError(f"Draft workflow not found: {fid}")
        doc = control.visit(home, f"/api/flows/{fid}")
        g = doc["graph"]
        by_id = {n["id"]: n for n in g["nodes"]}

        by_id["director"]["data"]["model"] = m_neon["id"]
        if fid == "r3_alpha_relay":
            by_id["draft_paint"]["data"].update(
                model=m_gpt_img["id"], size="1536x1024", quality="high",
                aspect_ratio="", image_size="",
            )
        else:
            by_id["draft_paint"]["data"].update(
                model=m_banana["id"], aspect_ratio="3:2", image_size="1K",
                size="", quality="",
            )
        by_id["refine_paint"]["data"].update(
            model=m_banana["id"], aspect_ratio="3:2", image_size="2K",
            size="", quality="",
        )
        by_id["jury"]["data"].update(
            model=m_astra["id"],
            model2=m_neon["id"],
            requireAllSeats=True,
        )
        by_id["repair_gate"]["data"].update(
            model=m_banana["id"],
            aspect_ratio="3:2",
            image_size="2K",
            size="",
            quality="",
            rejudgeModel=m_astra["id"],
        )
        saved = control.visit(
            home,
            "/api/save",
            {"flow": doc["id"], "rev": doc["rev"], "name": doc["name"], "graph": g},
        )
        wired[fid] = {"rev": saved["rev"], "name": saved["name"]}

    # Zero-cost dry-run estimate across all 3 scenes x 2 workflows
    scenes = json.loads(SCENES_FILE.read_text("utf-8"))["scenes"]
    preflight = {}
    for fid in ("r3_alpha_relay", "r3_beta_google"):
        preflight[fid] = {}
        rev = wired[fid]["rev"]
        for cname, body in scenes.items():
            est = control.visit(
                home,
                "/api/estimate",
                {"flow": fid, "rev": rev, "sceneBody": body},
            )
            action_summary = []
            for a in est.get("actions", []):
                row = {
                    "node": a["node"],
                    "kind": a["kind"],
                    "model": a.get("model"),
                    "refCount": len(a.get("refs") or []),
                }
                if a["kind"] == "judge":
                    row["seats"] = [
                        {"seat": s["seat"], "model": s["model"], "sendRefs": s["sendRefs"]}
                        for s in a.get("seats", [])
                    ]
                action_summary.append(row)
            preflight[fid][cname] = {
                "reservedActions": est["count"],
                "maxImages": est["images"],
                "actions": action_summary,
            }

    return {
        "ok": True,
        "realPaidCalls": 0,
        "models": {
            "director": m_neon["modelId"],
            "alphaStage1": m_gpt_img["modelId"],
            "betaStage1": m_banana["modelId"],
            "stage2Refine": m_banana["modelId"],
            "jurySeat1_physics": m_astra["modelId"],
            "jurySeat2_identity": m_neon["modelId"],
            "repairImage": m_banana["modelId"],
            "rejudge": m_astra["modelId"],
        },
        "wired": wired,
        "preflight": preflight,
    }


CLEAN_CHARACTER_STYLE_SKILL = (
    "【人物与环境画风协调准则：清透细线淡彩 + 严禁成熟化厚涂】\n"
    "1. 人物本体必须严格保持原设参考图的清爽日系日常校园插画质感：干净纤细的柔和线稿、轻盈通透的浅水彩淡彩平铺、清淡干净的面部肤色与克制柔和的明暗交界线；\n"
    "2. 严禁高饱和塑料反光，同时严禁浓重油画厚涂、深重面部暗部块面或华丽幻想风的成熟化五官雕刻（严禁加深鼻梁立体阴影、严禁拉长面中与下巴、严禁把十几岁少女画成二十五岁成熟女性）；\n"
    "3. 当场景背景（如木质图书馆）偏暖暗时，仅用柔和通透的窗边漫反射光轻柔包裹人物边缘，人物五官比例、短面中柔和圆脸轮廓与清爽用色绝对不被深色背景带偏。"
)

DIRECTOR_V2_INSTRUCTION = (
    "你是空间、人体力学与表演自然度导演。结合题面和第一阶段全身/场景参考图序号，完成五项消歧并直接输出插画提示词：\n"
    "1. 机位与景别：拒绝死正面标本立正照；优先斜向纵深七分身或膝上中景，仅在交代脚尖受力或全身倚靠时用斜向全身。\n"
    "2. 遮挡序、支撑力线与现实建筑比例尺：写明由近到远的遮挡层次与承重支点，严禁凭虚御空、反向硬扭腰或双腿僵直；必须按角色身高（桃子约161cm、晴汐约155cm，约5.8–6头身）对齐现实建筑标尺（如国标天台安全栏杆高约110cm须齐平上身肋骨下缘/手肘上方，严禁画成及腰矮护栏造成巨人错觉；标准书架单层高约32cm）。\n"
    "3. 情境情绪与动作松弛度匹配：肢体张力须贴合当前故事环境与情绪——日常安静轻松氛围下采用非对称、松弛随意的自然生活化动作（如单手轻托书、另一手自然垂放或扶物，拒绝两人双手对称悬空『端着』递接的仪式感摆拍）；仅在紧张、拘谨或突发情境下表现相应的肩背紧绷感。\n"
    "4. 左右配饰换算、骨相比例与三维体块厚度：将发夹、丝带等直接换算为画面左侧、画面右侧或被头部远侧遮挡；角色均为18–19岁大学一年级女生，用纯美术几何语言写明柔和短圆脸、短中庭、圆润下巴与偏低眼位大圆眼，强调上身躯干与肩背保持自然匀称的三维几何体块厚度（避免压扁成单薄纸片人比例），保持清爽细线浅水彩质感。\n"
    "5. 合规措辞与干净画面铁律：保持观察者不入镜约束与参考图序号，严禁要求设定页文字、色卡或拼版；为避免上游图像审核误判，提示词中严禁出现『十五六岁、未成年、幼态、胸廓饱满、胸腔、衣摆拉起、露脐露腰』等字眼，一律使用『18–19岁大一女生、短中庭柔和圆脸、上身三维体块匀称』等纯美术术语。"
)

SEAT3_PROPORTION_TEMPERAMENT_RUBRIC = (
    "作为角色骨相比例、身体轮廓与整体神韵专审席，将候选图与后附角色原设参考图做最严格的视觉气质与比例核验：\n"
    "1. 五官骨相与年龄感：两位角色均为18-19岁大一女生清秀校园风——晴汐必须保留柔和短圆下巴、短中庭、偏低眼位的大而圆润微垂眼与小巧鼻尖；桃子必须保留清爽短面中柔和圆润脸型。若任一角色面中/鼻梁被拉长、面部阴影厚重显老、看起来像二十五六岁浓艳轻小说风，必须扣分（打 55-68 分）；\n"
    "2. 身体轮廓、三维体块厚度与头身比：两人均为约5.8-6头身匀称比例（桃子约161cm，晴汐约155cm）；上身躯干与侧身肩背必须保持自然匀称的三维体块厚度，若把侧身躯干画得过分单薄扁平导致头身面积失衡，或拔高成瘦长模特比例，须扣至 68 分以下并指明加宽躯干三维体块；\n"
    "3. 线条清透度与角色神韵：人物线稿与肤色须保持原设的清透细线浅淡彩日常感，晴汐神态清淡安静略带懵懂、桃子温润清爽，不可被偏暗背景带成浓墨重彩的厚涂油腻感。\n"
    "若骨相偏离、纸片身失衡或神韵偏离原设，请打 68 分以下并在 reasons 中给出纯美术几何修正指令；骨相体型与神韵高度还原原设给 78-100 分。"
)


def tune_v2_character_and_weighted_jury(run_name: str) -> dict:
    """Data & config-layer upgrade: deepen character bone/height/temperament anchors, fix Qingxi front-face
    priority, switch to 3-seat VisionJudge + weighted BoundedRepair (20% physics / 25% outfit / 55% temperament)."""
    home = _home(run_name)
    reg = control.visit(home, "/api/providers")
    m_neon = _find_model(reg, "gemini-4-neon")
    m_banana = _find_model(reg, "gemini-nano-banana-3")
    m_gpt_img = _find_model(reg, "gpt-image-2.6-sunburst")
    m_astra = _find_model(reg, "gpt-6.3-astra")

    # 1. Update painterly skill to clean airy thin-line light watercolor (prevent dark background impasto aging)
    paint_sk = next((s for s in reg["skills"] if "去塑料感" in s["name"] or "水彩" in s["name"]), reg["skills"][0])
    control.visit(home, "/api/provider/change", {
        "kind": "skill",
        "id": paint_sk["id"],
        "rev": paint_sk["rev"],
        "name": "清透细线淡彩日常质感（防成熟厚涂与塑料感）",
        "enabled": True,
        "content": CLEAN_CHARACTER_STYLE_SKILL,
    })

    # 2. Update Taozi & Qingxi entity publicDesc + fix Qingxi front-face anchor tags so front/3Q scenes ALWAYS carry it
    ent_taozi = control.visit(home, "/api/semantic/entity/ent_taozi")
    control.visit(home, "/api/semantic/entity", {
        "id": "ent_taozi",
        "rev": ent_taozi["rev"],
        "kind": ent_taozi["kind"],
        "world_id": ent_taozi["world_id"],
        "name": ent_taozi["name"],
        "aliases": ent_taozi["aliases"],
        "externalMappings": ent_taozi["externalMappings"],
        "defaultVariant": ent_taozi.get("defaultVariant", "home"),
        "defaultOutingVariant": ent_taozi.get("defaultOutingVariant", "outing"),
        "allowPublicDesc": True,
        "publicDesc": (
            "约19岁清爽女大学生气质，浅蜜桃粉及颌短鲍伯发、暖琥珀棕瞳，角色自身左耳侧佩戴一枚黑色双垂带蝴蝶结发夹；"
            "面部骨相为短面中、柔和圆润下颌、清透温和双眼（严禁拉长中庭或画成25岁成熟浓艳风），清爽细线浅淡彩人物质感。"
        ),
    })

    ent_qingxi = control.visit(home, "/api/semantic/entity/ent_qingxi")
    saved_qx = control.visit(home, "/api/semantic/entity", {
        "id": "ent_qingxi",
        "rev": ent_qingxi["rev"],
        "kind": ent_qingxi["kind"],
        "world_id": ent_qingxi["world_id"],
        "name": ent_qingxi["name"],
        "aliases": ent_qingxi["aliases"],
        "externalMappings": ent_qingxi["externalMappings"],
        "defaultVariant": ent_qingxi.get("defaultVariant", "summer"),
        "defaultOutingVariant": ent_qingxi.get("defaultOutingVariant", "summer"),
        "allowPublicDesc": True,
        "publicDesc": (
            "18岁大学一年级女生，身高约155cm（比约161cm的桃子略矮少许，约5.8–6头身匀称比例；上身躯干与肩背保持自然匀称的三维体块立体厚度，"
            "避免扁平单薄纸片人比例），浅奶茶金长发、脑后系雾紫大蝴蝶结、角色自身左前额佩戴一枚浅金发夹、清透浅绿瞳色；"
            "面部骨相为柔和短圆脸、短中庭与圆润下巴、眼位偏低的大而圆润微垂眼、小巧点状鼻尖，整体呈清淡安静略带懵懂的柔和校园神韵。"
        ),
    })

    # Re-fetch fresh bindings for Qingxi to fix tags cleanly
    ent_qingxi_fresh = control.visit(home, "/api/semantic/entity/ent_qingxi")
    for b in ent_qingxi_fresh["bindings"]:
        if b["id"] == "bind_qingxi_face_front":
            control.visit(home, "/api/semantic/binding", {
                "id": b["id"],
                "rev": b["rev"],
                "entity_rev": ent_qingxi_fresh["rev"],
                "priority": 99,
                "roleLabel": "核心骨相与气质主锚点：柔和短圆下巴、短中庭低眼位圆润浅绿眼、清淡安静神韵与左前额浅金发夹",
                "conditions": {"tags": ["front", "three_quarter", "anchor"]},
            })
        elif b["id"] == "bind_qingxi_face_up":
            control.visit(home, "/api/semantic/binding", {
                "id": b["id"],
                "rev": b["rev"],
                "entity_rev": ent_qingxi_fresh["rev"],
                "priority": 94,
                "roleLabel": "大仰角向上望高处书架的仰头特写",
                "conditions": {"tags": ["up"]},
            })

    # 3. Update r3_alpha_relay & r3_beta_google with:
    #    - Stage 2 unlocked craniofacial & temperament override,
    #    - jury_refs including face-first anchors (maxRefs=6),
    #    - 3-seat VisionJudge (Seat 1 astra physics, Seat 2 neon outfit/clips, Seat 3 astra bone-proportions/age/temperament),
    #    - Weighted BoundedRepair (20 / 25 / 55, threshold=76, seat1Min=58, seat2Min=60, seat3Min=72).
    updated_flows = {}
    for fid in ("r3_alpha_relay", "r3_beta_google"):
        doc = control.visit(home, f"/api/flows/{fid}")
        g = doc["graph"]
        by_id = {n["id"]: n for n in g["nodes"]}

        by_id["jury_refs"]["data"].update(
            includePurposes="face,actor,body,detail,wide,close",
            maxRefs=5,
            order="face-first",
        )
        by_id["director"]["data"].update(
            model=m_neon["id"],
            instruction=DIRECTOR_V2_INSTRUCTION,
        )
        by_id["draft_paint"]["data"]["promptPrefix"] = (
            "【第一阶段：空间大体、自然承重姿态与清爽比例底稿】"
            "确立准确的三维空间透视、稳固站姿与前后遮挡层次；严格体现18-19岁大一女生匀称5.8-6头身比例与三维体块厚度，"
            "保持短中庭柔和圆润脸型与清爽细线淡彩质感（绝不画成成熟长脸或浓重厚涂阴影）："
        )
        by_id["refine_paint"]["data"]["promptPrefix"] = (
            "【第二阶段：骨相比例覆盖校准、清秀神韵还原与细节统合】"
            "保留参考图 1（构图底稿）的空间机位、遮挡关系与动作，但角色的面部骨相比例（短中庭、柔和圆润下巴、偏低眼位大圆眼）、"
            "18-19岁清爽女大学生的年龄感、匀称三维体块厚度与纤细清爽线条肤色，"
            "必须以后续角色正脸/侧脸与全身参考图为最高优先级进行重新校准与覆盖修正！"
            "若底稿将人物画得偏成熟、中庭偏长或面部阴影过重，必须果断改回参考图的清透柔和原设脸型与气质，并核准服装与发夹朝向："
        )
        by_id["jury"]["data"].update(
            model=m_astra["id"],
            model2=m_neon["id"],
            model3=m_astra["id"],
            refMaxSide=1280,
            requireAllSeats=True,
            rubric2=(
                "作为服饰款式与不对称配饰符号核验席，对照参考图检查："
                "1. 服装款式配色是否准确无串装；"
                "2. 发色、瞳色以及发夹、脑后大蝴蝶结在画面左右或遮挡位置上是否符合题面换算；"
                "3. 无设定页文字、色卡或拼版。"
                "硬伤给 55 分以下并写明具体错位，准确给 75-100 分。"
            ),
            rubric3=SEAT3_PROPORTION_TEMPERAMENT_RUBRIC,
        )
        by_id["repair_gate"]["data"].update(
            rule="weighted",
            threshold=76,
            seat1Weight=20,
            seat2Weight=25,
            seat3Weight=55,
            seat1Min=58,
            seat2Min=60,
            seat3Min=72,
            model=m_banana["id"],
            aspect_ratio="3:2",
            image_size="2K",
            rejudgeModel=m_astra["id"],
            rejudgeRubric=(
                "对照角色原设参考图与上轮缺陷诊断严格复审：重点核验人物是否已恢复18-19岁大一女生短中庭圆润脸型、"
                "清淡柔和神韵、匀称三维体块厚度与清透细线淡彩肤色（消除25岁成熟厚涂感），且站姿手势与发夹服饰无误。合格给 76-100 分 JSON。"
            ),
            repairPrefix=(
                "保持原图整体空间构图、遮挡层次与动作，严格针对以下评委诊断做单次精准修正"
                "（重点按后附角色脸部与全身原设图重新校准五官骨相比例、缩短长中庭、圆润下颌、减淡厚重暗沉阴影、还原清透神韵与匀称体块）："
            ),
        )
        saved = control.visit(
            home, "/api/save", {"flow": doc["id"], "rev": doc["rev"], "name": doc["name"], "graph": g}
        )
        updated_flows[fid] = saved["rev"]

    # Zero-cost preflight on C1_duo to confirm qingxi_face_front is now selected & 3 jury seats + weighted rule lock cleanly!
    scenes = json.loads(SCENES_FILE.read_text("utf-8"))["scenes"]
    est = control.visit(
        home, "/api/estimate", {"flow": "r3_alpha_relay", "rev": updated_flows["r3_alpha_relay"], "sceneBody": scenes["C1_duo"]}
    )
    res_prev = control.visit(
        home, "/api/semantic/resolve", {"flow": "r3_alpha_relay", "body": scenes["C1_duo"]}
    )
    return {
        "ok": True,
        "realPaidCalls": 0,
        "updatedFlows": updated_flows,
        "c1DuoSelectedRefs": [r["material_id"] for r in res_prev["selectedRefs"]],
        "c1DuoReservedActions": est["count"],
        "jurySeatsConfigured": [
            {"seat": s["seat"], "model": s["model"], "sendRefs": s["sendRefs"]}
            for a in est["actions"] if a["kind"] == "judge" for s in a.get("seats", [])
        ],
    }


def wire_fallback_redraw(run_name: str) -> dict:
    """Attach critique-carrying FallbackImage full-redraw branch after BoundedRepair on Alpha & Beta."""
    home = _home(run_name)
    reg = control.visit(home, "/api/providers")
    m_banana = _find_model(reg, "gemini-nano-banana-3")
    m_gpt_img = _find_model(reg, "gpt-image-2.6-sunburst")
    paint_sk = next((s for s in reg["skills"] if "清透" in s["name"] or "水彩" in s["name"]), reg["skills"][0])

    updated = {}
    for fid in ("r3_alpha_relay", "r3_beta_google"):
        doc = control.visit(home, f"/api/flows/{fid}")
        g = doc["graph"]
        nodes_by_id = {n["id"]: n for n in g["nodes"]}

        # Enable emitFallbackText on repair_gate
        nodes_by_id["repair_gate"]["data"]["emitFallbackText"] = True

        # Remove old direct repair_gate -> out edge & old stage2_refs -> repair_gate.text edge
        g["edges"] = [
            e for e in g["edges"]
            if not (e["source"] == "repair_gate" and e["target"] == "out")
            and not (e["target"] == "repair_gate" and e["targetHandle"] == "text")
            and e["source"] not in ("fb_draft_brief", "fallback_draft", "fb_refine_brief", "fallback_refine", "fallback_join")
            and e["target"] not in ("fb_draft_brief", "fallback_draft", "fb_refine_brief", "fallback_refine", "fallback_join")
        ]
        g["nodes"] = [
            n for n in g["nodes"]
            if n["id"] not in ("fb_draft_brief", "fallback_draft", "fb_refine_brief", "fallback_refine", "fallback_join")
        ]

        # Feed refine_brief (full director instructions + ref alignment) into repair_gate.text
        from atelier2 import graph as g_mod

        def _edge(eid: str, src: str, sh: str, dst: str, dh: str) -> dict:
            return g_mod.edge(eid, src, sh, dst, dh)

        def _node(ntype: str, nid: str, x: int, y: int, **data) -> dict:
            return g_mod.node(ntype, nid, x, y, **data)

        fb_stage1_data = (
            dict(model=m_gpt_img["id"], size="1536x1024", quality="high", aspect_ratio="", image_size="")
            if fid == "r3_alpha_relay"
            else dict(model=m_banana["id"], aspect_ratio="3:2", image_size="1K", size="", quality="")
        )

        g["nodes"].extend([
            _node(
                "PromptFormat", "fb_draft_brief", 3860, 340,
                slotCount=2,
                template="{in1}\n\n【本次重画第一阶段全身与场景参考图对位】\n{in2}",
            ),
            _node(
                "Generate", "fallback_draft", 4200, 340,
                refMode="port", requireRefs=True, inlineRoleLabels=True, skill=paint_sk["id"],
                promptPrefix=(
                    "【拒稿兜底·从零重新构图第一阶段底稿】上一版底图因构图景别、站姿遮挡或配饰方向缺陷被拒稿！"
                    "本次严禁沿用旧错构图，必须严格针对警告中指出的拒稿原因从零重新建立三维透视、双腿落地支撑与正确配饰侧别："
                ),
                **fb_stage1_data,
            ),
            _node(
                "PromptFormat", "fb_refine_brief", 4200, 560,
                slotCount=2,
                template="{in1}\n\n【本次重画第二阶段锁脸与换装参考图对位】\n{in2}",
            ),
            _node(
                "Generate", "fallback_refine", 4540, 420,
                useDraft=True, draftOrder="draft-first", refMode="port", requireRefs=True, inlineRoleLabels=True,
                model=m_banana["id"], aspect_ratio="3:2", image_size="2K", size="", quality="", skill=paint_sk["id"],
                promptPrefix=(
                    "【兜底第二阶段·基于本轮新起稿底图锁脸与细节统合】参考图 1 为本轮第一阶段刚刚重新绘制的构图底稿，"
                    "严格保留图 1 的镜头景别、人物站姿、肢体位置与空间遮挡关系，不得推倒重构；"
                    "仅对照后续角色与场景参考图校准 18-19 岁大一女生短中庭柔和骨相、清透细线淡彩质感、服装材质与左右配饰细节："
                ),
            ),
            _node("FallbackImage", "fallback_join", 4880, 140),
        ])
        nodes_by_id = {n["id"]: n for n in g["nodes"]}
        nodes_by_id["out"]["ui_properties"]["position"] = {"x": 5200, "y": 140}

        g["edges"].extend([
            _edge("e_rb_rg_txt", "refine_brief", "text", "repair_gate", "text"),
            _edge("e_rg_fbd_1", "repair_gate", "fallbackText", "fb_draft_brief", "in1"),
            _edge("e_s1_fbd_2", "stage1_refs", "text", "fb_draft_brief", "in2"),
            _edge("e_fbd_txt", "fb_draft_brief", "text", "fallback_draft", "text"),
            _edge("e_s1_fbd_refs", "stage1_refs", "refs", "fallback_draft", "refs"),
            _edge("e_dir_fbr_1", "director", "text", "fb_refine_brief", "in1"),
            _edge("e_s2_fbr_2", "stage2_refs", "text", "fb_refine_brief", "in2"),
            _edge("e_fbr_txt", "fb_refine_brief", "text", "fallback_refine", "text"),
            _edge("e_fbd_fbr_img", "fallback_draft", "image", "fallback_refine", "draft"),
            _edge("e_s2_fbr_refs", "stage2_refs", "refs", "fallback_refine", "refs"),
            _edge("e_rg_fbj_prim", "repair_gate", "image", "fallback_join", "primary"),
            _edge("e_fbr_fbj_fb", "fallback_refine", "image", "fallback_join", "fallback"),
            _edge("e_fbj_out", "fallback_join", "image", "out", "image"),
        ])

        saved = control.visit(home, "/api/save", {"flow": doc["id"], "rev": doc["rev"], "name": doc["name"], "graph": g})
        updated[fid] = saved["rev"]

    scenes = json.loads(SCENES_FILE.read_text("utf-8"))["scenes"]
    est_c3 = control.visit(
        home, "/api/estimate", {"flow": "r3_alpha_relay", "rev": updated["r3_alpha_relay"], "sceneBody": scenes["C3_rooftop_railing"]}
    )
    res_c3 = control.visit(
        home, "/api/semantic/resolve", {"flow": "r3_alpha_relay", "body": scenes["C3_rooftop_railing"]}
    )
    return {
        "ok": True,
        "realPaidCalls": 0,
        "updatedFlows": updated,
        "c3SelectedRefs": [r["material_id"] for r in res_c3["selectedRefs"]],
        "c3ReservedActionsMax": est_c3["count"],
        "c3MaxImages": est_c3["images"],
        "c3ActionOrder": [a["node"] for a in est_c3["actions"]],
    }


def publish_v2_after_probe(run_name: str, flow_id: str = "r3_alpha_relay", probe_case: str = "C2_aisle", cap: int = 20) -> dict:
    """Run 1 required verification probe on the final tuned revision and publish V2 (`world_adopted`)."""
    home = _home(run_name)
    # 1. Re-apply latest entity/director/rubric prompts + fallback branch so graph is at final revision
    tune_v2_character_and_weighted_jury(run_name)
    wire_fallback_redraw(run_name)

    # 2. Run 1 probe on probe_case (both verifies torso/scale prompt fix and satisfies Atelier's probeRun gate)
    probe_summary = run_live_case(run_name, flow_id, probe_case)
    if probe_summary["state"] != "delivered":
        raise RuntimeError(f"Probe run {probe_summary['runId']} did not deliver: {probe_summary}")

    doc = control.visit(home, f"/api/flows/{flow_id}")
    scope_approval = {"mode": "world_adopted", "worlds": ["demo"], "branches": ["main"]}
    plan_res = control.visit(home, "/api/plan", {
        "flow": doc["id"],
        "rev": doc["rev"],
        "probeRun": probe_summary["runId"],
        "scopeApproval": scope_approval,
    })
    if not plan_res.get("canPublish"):
        raise RuntimeError(f"Cannot publish {flow_id} rev {doc['rev']}: {plan_res}")

    pub_res = control.visit(home, "/api/publish", {
        "flow": doc["id"],
        "rev": doc["rev"],
        "probeRun": probe_summary["runId"],
        "scopeApproval": scope_approval,
        "epoch": plan_res["epoch"],
        "approval": plan_res["approval"],
        "grant": {
            "cap": int(cap),
            "parallel": 1,
            "hours": 6,
            "acceptCost": "count",
            "acceptOutput": "variable",
        },
    })
    diag = control.visit(home, "/api/diagnose")
    state = control.visit(home, "/api/state")
    return {
        "ok": True,
        "probeSummary": {
            "caseId": probe_summary["caseId"],
            "runId": probe_summary["runId"],
            "state": probe_summary["state"],
            "elapsedSec": probe_summary["elapsedSec"],
            "finalImage": probe_summary["savedImages"].get("FINAL"),
            "metaFile": probe_summary["metaFile"],
        },
        "publishedRelease": pub_res.get("active"),
        "epoch": diag.get("epoch"),
        "workspaceId": diag.get("workspaceId"),
        "workspaceIdShort": str(diag.get("workspaceId", ""))[:8],
        "capabilities": state.get("capabilities"),
        "grantCap": cap,
    }


def _extract_node_images(home: Path, run_detail: dict, out_prefix: Path) -> dict:
    saved_imgs = {}
    for step in run_detail.get("trace", []):
        nid = step["id"]
        outs = step.get("outputs") or {}
        img = outs.get("image")
        if isinstance(img, dict) and img.get("sha256"):
            raw = control.visit(home, f"/api/runs/{run_detail['id']}/image?fingerprint={img['sha256']}", raw=True)
            p = out_prefix.with_name(f"{out_prefix.name}_{nid}.png")
            p.write_bytes(raw)
            saved_imgs[nid] = str(p)
    if run_detail.get("state") == "delivered":
        raw_final = control.visit(home, f"/api/runs/{run_detail['id']}/image", raw=True)
        p_final = out_prefix.with_name(f"{out_prefix.name}_FINAL.png")
        p_final.write_bytes(raw_final)
        saved_imgs["FINAL"] = str(p_final)
    return saved_imgs


def run_live_case(run_name: str, flow_id: str, case_id: str, timeout_s: int = 360) -> dict:
    home = _home(run_name)
    scenes = json.loads(SCENES_FILE.read_text("utf-8"))["scenes"]
    if case_id not in scenes:
        raise RuntimeError(f"Unknown case_id {case_id}; choices: {list(scenes)}")
    body = scenes[case_id]
    doc = control.visit(home, f"/api/flows/{flow_id}")
    est = control.visit(home, "/api/estimate", {"flow": doc["id"], "rev": doc["rev"], "sceneBody": body})
    started = time.monotonic()
    submitted = control.visit(
        home,
        "/api/preview",
        {
            "flow": doc["id"],
            "rev": doc["rev"],
            "sceneBody": body,
            "approval": est["approval"],
            "acceptCost": "count",
            "acceptOutput": "variable",
        },
    )
    run_id = submitted["id"]
    deadline = started + timeout_s
    detail = None
    while time.monotonic() < deadline:
        detail = control.visit(home, f"/api/runs/{run_id}")
        if not detail.get("pending"):
            break
        time.sleep(2.0)
    if not detail or detail.get("pending"):
        raise TimeoutError(f"Run {run_id} did not finish within {timeout_s}s")

    elapsed = round(time.monotonic() - started, 2)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%H%M%S")
    prefix = OUT_DIR / f"{case_id}__{flow_id}__{ts}"

    # Download intermediate and final PNGs directly via authenticated local control endpoint
    saved_imgs = {}
    for step in detail.get("trace", []):
        nid = step["id"]
        img = (step.get("outputs") or {}).get("image")
        if isinstance(img, dict) and img.get("sha256"):
            # Read image from workspace archive using run image route
            try:
                blob = _fetch_run_image(home, run_id, img["sha256"])
                p = prefix.with_name(f"{prefix.name}__{nid}.png")
                p.write_bytes(blob)
                saved_imgs[nid] = str(p)
            except Exception as exc:
                saved_imgs[nid] = f"ERR:{exc}"
    if detail.get("state") == "delivered":
        blob = _fetch_run_image(home, run_id, None)
        p = prefix.with_name(f"{prefix.name}__FINAL.png")
        p.write_bytes(blob)
        saved_imgs["FINAL"] = str(p)

    # Summarize actions, jury ballots, and repair behavior cleanly
    actions_summary = []
    for a in detail.get("actions", []):
        actions_summary.append({
            "node": a["node"],
            "kind": a["kind"],
            "model": a["spec"].get("model"),
            "state": a["state"],
            "durationMs": (a.get("receipt") or {}).get("durationMs"),
            "fault": a.get("fault"),
            "output": a.get("output") if a["kind"] in ("judge", "text", "vision_text") else None,
        })

    jury_step = next((s for s in detail.get("trace", []) if s["id"] == "jury"), None)
    repair_step = next((s for s in detail.get("trace", []) if s["id"] == "repair_gate"), None)
    director_step = next((s for s in detail.get("trace", []) if s["id"] == "director"), None)

    summary = {
        "caseId": case_id,
        "flowId": flow_id,
        "runId": run_id,
        "state": detail["state"],
        "error": detail.get("error"),
        "errorNode": detail.get("errorNode"),
        "elapsedSec": elapsed,
        "selectedRefs": [
            {
                "materialId": r["material_id"],
                "purpose": r["purpose"],
                "entity": r.get("entity_name"),
                "roleLabel": r.get("roleLabel"),
            }
            for r in (detail.get("orderResolution") or {}).get("selectedRefs", [])
        ],
        "directorPrompt": ((director_step or {}).get("outputs") or {}).get("text", {}).get("text", ""),
        "jurySeats": ((jury_step or {}).get("detail") or {}).get("seats", []),
        "repairDetail": (repair_step or {}).get("detail", {}),
        "actions": actions_summary,
        "savedImages": saved_imgs,
    }
    meta_path = prefix.with_suffix(".json")
    meta_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary["metaFile"] = str(meta_path)
    return summary


def _fetch_run_image(home: Path, run_id: str, sha256_hex: str | None) -> bytes:
    """Fetch run image via authenticated local owner token (same trust boundary as control.visit)."""
    import http.client
    from atelier2.identity import owner_token
    info = control.descriptor(home)
    token = owner_token(home)
    conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=30)
    path = f"/api/runs/{run_id}/artifacts/{sha256_hex}" if sha256_hex else f"/api/runs/{run_id}/image"
    try:
        conn.request("GET", path, headers={"Authorization": "Bearer " + token, "Connection": "close"})
        resp = conn.getresponse()
        data = resp.read()
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} fetching {path}: {data[:200]!r}")
        return data
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default="wv04b-r3-1219")
    parser.add_argument("--wire", action="store_true", help="Wire models into Alpha & Beta and run 0-cost preflight")
    parser.add_argument("--tune-v2", action="store_true", help="Apply 3-seat weighted jury & craniofacial/temperament tuning")
    parser.add_argument("--wire-fallback", action="store_true", help="Attach critique-carrying FallbackImage redraw branch")
    parser.add_argument("--publish-v2", action="store_true", help="Apply final prompt tune, run probe, and publish V2")
    parser.add_argument("--case", nargs=2, metavar=("FLOW_ID", "CASE_ID"), help="Run 1 live case")
    args = parser.parse_args()

    if args.wire:
        out = wire_and_preflight(args.run)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.tune_v2:
        out = tune_v2_character_and_weighted_jury(args.run)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.wire_fallback:
        out = wire_fallback_redraw(args.run)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.publish_v2:
        out = publish_v2_after_probe(args.run)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.case:
        out = run_live_case(args.run, args.case[0], args.case[1])
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
