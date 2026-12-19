"""Prepare a clean Round 3 isolated M3.1 Atelier workspace (zero API keys, zero paid calls).

Imports the 22-asset clean multi-angle pack (`runs/round3-dynamic-pack`), creates two reusable
painterly/biomechanical Skills, seeds two ready-to-wire composite workflow drafts (`r3_alpha_relay`
and `r3_beta_google`), and writes the 3 Round 3 Stage 3-A scene fixtures (`C1 duo`, `C2 aisle`,
`C3 rooftop_railing`) to `runs/round3-dynamic-pack/round3-scenes.json`.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK_DIR = ROOT / "runs/round3-dynamic-pack"
FIXTURE_PATH = ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
sys.path.insert(0, str(PRODUCT))

from atelier2 import common, identity, studio


PAINTERLY_SKILL_CONTENT = (
    "【画风与肌理约束：去塑料与赛璐珞平涂感】\n"
    "1. 采用日系现代轻小说厚涂与半透明水彩融合质感，可见细腻自然的线稿收锋、微妙纸面颗粒与柔和环境光反射；\n"
    "2. 严禁高饱和塑料反光、生硬纯黑描边、过度平滑的塑料皮肤或死板向量平涂；\n"
    "3. 光影随真实光源方向产生清晰冷暖过渡（亮部偏暖日照，暗部透出环境微冷灰蓝），衣褶与发丝按真实重力垂落并有透气层次。"
)

BIOMECH_SKILL_CONTENT = (
    "【空间遮挡与人体力学硬规则】\n"
    "1. 显式给出镜头由近到远的深度层：例如「镜头在天台内侧地面 → 人物双脚实踩内侧水泥地面 → 身体背部或手肘倚靠在金属栏杆内侧 → 栏杆位于人物身后 → 栏杆外侧是高空远景」，严禁人物浮空或站在栏杆外侧；\n"
    "2. 明确承重脚与重心投影落点，采用自然重心偏置站姿与连续斜向力线，禁止军姿僵直并脚、膝盖反弯、橡胶扭腰或拧脖子回头；\n"
    "3. 结合人物朝向直接换算不对称配饰到「画面左侧 / 画面右侧 / 头部远侧不可见」，不留解剖学左右歧义。"
)


def _build_import_payload(manifest_dir: Path) -> dict:
    manifest = json.loads((manifest_dir / "pack-manifest.json").read_text("utf-8"))
    materials = []
    entities = []
    seen = set()
    for ent in manifest["entities"]:
        e_copy = {k: v for k, v in ent.items() if k != "bindings"}
        binds_out = []
        for b in ent.get("bindings", []):
            mid = b["materialId"]
            if mid not in seen:
                seen.add(mid)
                img_bytes = (manifest_dir / b["file"]).read_bytes()
                materials.append({
                    "id": mid,
                    "label": b["label"],
                    "purpose": b["purpose"],
                    "data": base64.b64encode(img_bytes).decode("ascii"),
                })
            binds_out.append({
                "id": b["id"],
                "material_id": mid,
                "purpose": b["purpose"],
                "variant": b["variant"],
                "roleLabel": b["roleLabel"],
                "status": b["status"],
                "priority": b["priority"],
                "conditions": b["conditions"],
            })
        e_copy["bindings"] = binds_out
        entities.append(e_copy)
    return {"world_id": manifest["worldId"], "materials": materials, "entities": entities}


def _write_round3_scenes() -> Path:
    fixtures = json.loads(FIXTURE_PATH.read_text("utf-8"))
    aisle = {k: v for k, v in fixtures["orders"]["aisle"].items() if k != "target"}
    duo = {k: v for k, v in fixtures["orders"]["duo"].items() if k != "target"}

    rooftop_railing = {
        "schema": "lca.scene/1",
        "workflow": "lca-scene",
        "request": (
            "斜向纵深膝上七分身中景，晴朗午后教学楼天台内侧的暖色阳光与微风。"
            "镜头位于天台内侧地面：桃子（穿外出深色斗篷）在画面左侧自然侧身背靠金属安全栏杆内侧，"
            "双脚稳稳踩在天台水泥地面上，重心偏置在右腿，低头微笑着双手捧一本摊开的笔记本；"
            "晴汐站在画面右侧天台内侧地面上，微微倾身凑近看桃子手里的笔记本，"
            "金属安全栏杆清晰位于两位角色身后，栏杆外侧是开阔的校园树梢与淡蓝晴空。"
        ),
        "scene": {
            "world_id": "demo",
            "branch_id": "main",
            "event_id": "evt-r3-rooftop",
            "id": "rooftop-railing",
            "revision": 1,
            "place": "rooftop",
            "time": "午后",
            "encounter": 1,
        },
        "camera": {
            "perspective": "third_person",
        },
        "characters": [
            {"id": "taozi", "visible": True, "action": "在天台内侧背靠栏杆低头捧书"},
            {"id": "qingxi", "visible": True, "action": "站在内侧地面微微倾身看书", "outfit": "summer"},
        ],
    }

    out_path = PACK_DIR / "round3-scenes.json"
    out_path.write_text(
        json.dumps(
            {
                "version": "round3-stage-3a-v1",
                "scenes": {
                    "C1_duo": duo,
                    "C2_aisle": aisle,
                    "C3_rooftop_railing": rooftop_railing,
                },
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    return out_path


def prepare(run_name: str) -> dict:
    home = INSTALL / "data" / run_name
    if (home / "atelier.sqlite").exists():
        raise RuntimeError(f"Workspace already exists: {home}. Refusing to overwrite.")
    home.mkdir(parents=True, exist_ok=True)
    common.mark_edition(home)
    os.environ["ATELIER_V2_HOME"] = str(home)
    os.environ.pop("ATELIER_TEST_CA", None)

    scenes_path = _write_round3_scenes()

    with identity.Exclusive(home), closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
        pack_payload = _build_import_payload(PACK_DIR)
        imp = app.author_post("/api/semantic/import-pack", pack_payload)

        sk_paint = app.providers.change({
            "kind": "skill",
            "name": "自然厚涂水彩笔触（去塑料感）",
            "enabled": True,
            "content": PAINTERLY_SKILL_CONTENT,
        })
        sk_bio = app.providers.change({
            "kind": "skill",
            "name": "天台栏杆与空间力学导演增强",
            "enabled": True,
            "content": BIOMECH_SKILL_CONTENT,
        })

        # Draft 1: Workflow Alpha (Cross-Provider Relay: GPT-Image-2.6 -> Nano-Banana-3 -> Cross-Model Judge)
        alpha = app.db.new({
            "id": "r3_alpha_relay",
            "name": "R3-α 跨厂双棒接力（GPT→Banana）",
            "template": "scene-adaptive-studio",
        })
        ga = alpha["graph"]
        na = {n["id"]: n for n in ga["nodes"]}
        na["director"]["data"]["skill"] = sk_bio["id"]
        na["draft_paint"]["data"].update(
            size="1536x1024",
            quality="high",
            skill=sk_paint["id"],
            promptPrefix=(
                "【第一阶段：空间大体、自然承重姿态与非塑料笔触底稿】"
                "优先确立准确的三维透视、人物稳固站立支点、清晰前后遮挡层次与自然厚涂水彩肌理："
            ),
        )
        na["refine_paint"]["data"].update(
            aspect_ratio="3:2",
            image_size="2K",
            skill=sk_paint["id"],
            promptPrefix=(
                "【第二阶段：忠实锁脸与细节精修】"
                "严格忠实沿用参考图 1（第一阶段底稿）的机位透视、人物骨架站位、前后遮挡与自然画风笔触，"
                "仅对照后续角度匹配的五官、表情、发夹细节与服装参考图精修人脸与衣饰，绝不退回塑料赛璐珞平涂感："
            ),
        )
        na["repair_gate"]["data"].update(aspect_ratio="3:2", image_size="2K")
        alpha = app.db.save({"flow": alpha["id"], "rev": alpha["rev"], "name": alpha["name"], "graph": ga})

        # Draft 2: Workflow Beta (Pure Google Two-Stage Baseline for A/B comparison)
        beta = app.db.new({
            "id": "r3_beta_google",
            "name": "R3-β 纯Google双棒对照（Banana×2）",
            "template": "scene-adaptive-studio",
        })
        gb = beta["graph"]
        nb = {n["id"]: n for n in gb["nodes"]}
        nb["director"]["data"]["skill"] = sk_bio["id"]
        nb["draft_paint"]["data"].update(
            aspect_ratio="3:2",
            image_size="1K",
            skill=sk_paint["id"],
            promptPrefix=(
                "【第一阶段：草图构图、自然承重姿态与非塑料笔触底稿】"
                "以柔和铅笔线稿与半透明水彩厚涂铺色起稿，优先确立准确的三维透视、人物承重支点与前后遮挡层次："
            ),
        )
        nb["refine_paint"]["data"].update(
            aspect_ratio="3:2",
            image_size="2K",
            skill=sk_paint["id"],
            promptPrefix=(
                "【第二阶段：忠实锁脸与细节精修】"
                "严格忠实沿用参考图 1（第一阶段底稿）的机位透视、人物骨架站位、前后遮挡与自然画风笔触，"
                "对照后续角度匹配的五官、表情、发夹细节与服装参考图精修人脸与衣饰，彻底消除塑料赛璐珞感："
            ),
        )
        nb["repair_gate"]["data"].update(aspect_ratio="3:2", image_size="2K")
        beta = app.db.save({"flow": beta["id"], "rev": beta["rev"], "name": beta["name"], "graph": gb})

    return {
        "ok": True,
        "workspace": str(home),
        "importedMaterials": imp["importedMaterials"],
        "savedEntities": imp["savedEntities"],
        "savedBindings": imp["savedBindings"],
        "skills": [sk_paint["id"], sk_bio["id"]],
        "flows": [alpha["id"], beta["id"]],
        "scenesFile": str(scenes_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default="wv04b-r3-1219", help="Isolated workspace directory name under v2-m31/data/")
    args = parser.parse_args()
    result = prepare(args.run)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
