"""Unit tests for open-world `visual-snapshot/2` import without disturbing frozen W1/RC1."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import graph, media, scene_contract
from atelier2.common import Fault
from atelier2.identity import Identity
from atelier2.journal import Journal
from atelier2.providers import Providers
from atelier2.scenelab_compile import compile_scene
from atelier2.scenelab_exchange import (
    import_project,
    import_snapshot,
    import_snapshot_v2,
    prompt_appearance,
    resolve_snapshot_v2_distribution,
)
from atelier2.scenelab_model import validate as validate_scene_doc
from atelier2.scenelab_samples import SAMPLES, sample as load_sample_scene
from atelier2.semantics import SemanticLibrary, build_release_scope, resolve_scene
from atelier2.studio import Studio


def _hanaikada_qingxi_v2():
    return {
        "format": "visual-snapshot/2",
        "snapshot_id": "snap_hanaikada_1312_qingxi",
        "scope": {"world": "river-bend-town", "branch": "main", "epoch": 1},
        "moment": {
            "event": "hanaikada_spring",
            "step": 12,
            "day": 13,
            "local_time": "13:12",
            "history_revision": 4,
        },
        "scene": {
            "id": "west_bank_1312",
            "revision": 1,
            "place": "west-bank",
            "weather": "breeze",
            "daypart": "day",
        },
        "view": {
            "mode": "first_person",
            "observer": "qingxi",
            "intent": "event",
        },
        "request": "晴汐从河湾西岸望见回水弯聚集起一片樱花花筏。",
        "entities": [
            {
                "id": "west-bank",
                "role": "place",
                "archetype": "river_bank",
                "state": 1,
                "name": "河湾西岸",
                "visible": True,
                "surfaces": {"railingHeightCm": 105},
            },
            {
                "id": "qingxi",
                "role": "person",
                "archetype": "resident",
                "state": 1,
                "name": "晴汐",
                "visible": True,
                "standingHeightCm": 155,
                "reachCm": 189,
            },
            {
                "id": "paper-bag",
                "role": "prop",
                "archetype": "paper_bag",
                "state": 1,
                "name": "牛皮纸袋",
                "visible": True,
                "holder": "qingxi",
                "owner": "qingxi",
                "opacity": "opaque",
                "continuity": "same",
                "visualTraits": ["厚牛皮纸"],
            },
            {
                "id": "petal_raft_slow_bend",
                "role": "phenomenon",
                "archetype": "petal_raft",
                "state": 2,
                "name": "回水弯花筏",
                "visible": True,
                "visualTraits": ["浅粉樱花带贴水缓旋"],
            },
        ],
        "facts": [],
        "shot": {
            "must_show": ["qingxi", "paper-bag"],
            "must_not_show": ["现代化高楼"],
            "may_occlude": ["岸边柳影"],
            "performance": ["安静写生"],
            "artistic_freedom": ["保留春风碎光"],
        },
        "distribution": "atelier_rc1_eligible",
    }


class TestSnapshotV2Import(unittest.TestCase):
    def test_explicit_visibility_and_forbidden_items_are_never_silently_discarded(self):
        src = _hanaikada_qingxi_v2()
        src["shot"]["must_not_show"] = [f"禁止标记{i:02d}" for i in range(32)]
        compiled = compile_scene(import_snapshot_v2(src))
        self.assertTrue(compiled["ready"])
        for stage in ("director", "draw", "judge"):
            self.assertIn("禁止标记31", compiled[stage])
        for case in ("too_many", "contradictory", "unknown", "malformed"):
            changed = deepcopy(src)
            with self.subTest(case=case), self.assertRaises(Fault):
                if case == "too_many":
                    changed["shot"]["must_not_show"].append("禁止标记32")
                elif case == "contradictory":
                    changed["shot"]["must_not_show"] = ["paper-bag"]
                elif case == "unknown":
                    changed["shot"]["must_show"].append("not_declared")
                else:
                    changed["shot"]["must_not_show"] = "逐字符拆开就错了"
                import_snapshot_v2(changed)

    def test_imports_hanaikada_first_person_and_hides_observer(self):
        doc = import_project(_hanaikada_qingxi_v2())
        self.assertEqual(doc["distribution"], "local_only")
        self.assertEqual(doc["place"]["id"], "west-bank")
        self.assertEqual(doc["place"]["rail"], 105)
        shot = doc["shots"][0]
        self.assertEqual(shot["view"], "first_person")
        self.assertEqual(shot["observer"], "qingxi")
        cast_map = {a["id"]: a for a in shot["cast"]}
        self.assertFalse(cast_map["qingxi"]["visible"])
        self.assertNotIn("qingxi", shot["mustShow"])
        self.assertIn("paper-bag", shot["mustShow"])
        self.assertTrue(any("花筏" in item for item in shot["must"]))
        bag = next(o for o in doc["objects"] if o["id"] == "paper-bag")
        self.assertEqual(bag["model"], "paper_bag")
        self.assertIn("不透明容器", bag["appearance"])

    def test_imports_open_world_archetypes_without_enum_changes(self):
        src = _hanaikada_qingxi_v2()
        src["view"] = {"mode": "third_person", "intent": "event"}
        src["entities"].extend([
            {
                "id": "stray_cat_1",
                "role": "prop",
                "archetype": "stray_cat",
                "state": 1,
                "name": "书店门口的三花猫",
                "visible": True,
                "location": "west-bank",
            },
            {
                "id": "lighthouse_1",
                "role": "prop",
                "archetype": "lighthouse",
                "state": 1,
                "name": "石砌灯塔",
                "visible": True,
                "onSupport": "cliff",
            },
        ])
        doc = import_snapshot_v2(src)
        models = {o["id"]: o.get("model") for o in doc["objects"]}
        self.assertEqual(models["stray_cat_1"], "stray_cat")
        self.assertEqual(models["lighthouse_1"], "lighthouse")

    def test_rejects_bad_role_and_missing_observer(self):
        bad_role = deepcopy(_hanaikada_qingxi_v2())
        bad_role["entities"][2]["role"] = "unknown_role"
        with self.assertRaises(Fault) as ctx:
            import_snapshot_v2(bad_role)
        self.assertEqual(ctx.exception.code, "snapshot_role")

        bad_view = deepcopy(_hanaikada_qingxi_v2())
        bad_view["view"] = {"mode": "first_person", "intent": "event"}
        with self.assertRaises(Fault) as ctx2:
            import_snapshot_v2(bad_view)
        self.assertEqual(ctx2.exception.code, "snapshot_view")

    def test_only_complete_actor_fields_can_replace_the_summary_in_prompts(self):
        actor = {
            "name": "甲", "source": "V2:fixture",
            "appearance": "独立标记；骨相：窄、平；发型：短；体态：直；衣着：外/中/下；明度：亮",
        }
        rules = [
            "甲骨相与五官：窄；平；细节：无", "甲功能发型：短（bob）",
            "甲体格与体态（165cm / 姿态原语A1）：直；重心：正；手部动作：放松",
            "甲衣着廓形与明度块：外层：外；内层：中",
            "甲衣着廓形与明度块：下装鞋履：下；明度对比：亮",
        ]
        self.assertEqual(prompt_appearance(actor, rules), "独立标记")
        for i, original, replacement in [
            (0, "窄", "不窄"), (1, "短", "不短"), (2, "直", "不直"), (3, "：中", "：中灰"), (4, "亮", "暗亮"),
        ]:
            changed = list(rules)
            changed[i] = changed[i].replace(original, replacement)
            self.assertEqual(prompt_appearance(actor, changed), actor["appearance"])

    def test_visual_identity_anchor_compiles_into_director_draw_judge_and_grounded_cosplay(self):
        src = _hanaikada_qingxi_v2()
        src["view"] = {"mode": "third_person", "intent": "event"}
        src["entities"].append({
            "id": "cosplay_student_1",
            "role": "person",
            "archetype": "anime_club_cosplay_student",
            "state": 1,
            "name": "动漫社外拍女大学生",
            "visible": True,
            "visualIdentityAnchor": {
                "facialBoneAndFeatures": {
                    "jawContour": "narrow_long_face",
                    "jawDescription": "灵巧窄下颌与略尖下巴",
                    "browEyeSlope": "upturned_narrow_eyes",
                    "browEyeDescription": "眼尾微挑贴舞台细假睫毛",
                    "skinAndLocalMark": "右手指腹贴一枚缝衣创可贴",
                    "hairStyleCategory": "braided_practical",
                    "hairFunctionalReason": "银白假发两侧编实用小辫防海风吹散",
                },
                "somaticAndPose": {
                    "standingHeightCm": 156,
                    "heightBucket": "petite_150_158",
                    "buildArchetype": "compact_sturdy",
                    "buildDescription": "娇小轻快体型，背鼓囊校园双肩包",
                    "staticWeightBias": "重心落在右脚微侧身挡风，左手按住布质大三角帽檐",
                    "handHabit": "风吹乱裙摆时摸安全别针补固定",
                    "recommendedPoseArchetype": "D1",
                },
                "layeredAttireAndValueBlock": {
                    "silhouetteGeometry": "grounded_cosplay_craft",
                    "outerLayer": "手缝明线深炭蓝斜纹布披风与布质大三角帽",
                    "midOrBaseLayer": "高明度米白衬衣领叠浅灰马甲",
                    "footwearAndLower": "深色短靴配现代防风棉袜",
                    "weatheredMarks": ["帽檐别着金属夹防风", "内衬留粉笔印"],
                    "luminancePattern": "high_value_linen_dark_belt",
                    "luminanceDescription": "高明度银白发与米白内衬对比重深色手缝披风",
                    "groundedCostumeNote": "现代大学动漫社周末漫展外拍试妆，布料手缝，赶周一早八的普通大学生",
                },
                "antiClicheForbid": ["真魔法光效", "悬浮法阵", "通用白衬衫百褶裙模板"],
                "modernSliceOfLifeTag": "modern_coastal_university_town",
            },
        })
        src["shot"]["must_show"] = ["cosplay_student_1", "paper-bag"]
        src["shot"]["must_constraints"] = ["保留海堤防波堤与现代大学城远景"]

        doc = import_snapshot_v2(src)
        compiled = compile_scene(doc)
        # Director, draw, AND judge all receive bone/posture/attire/grounded-cosplay hard rules
        for node in ("director", "draw", "judge"):
            text = compiled[node]
            self.assertEqual(text.count("灵巧窄下颌与略尖下巴"), 1)
            self.assertIn("灵巧窄下颌", text)
            self.assertIn("手缝明线深炭蓝斜纹布披风", text)
            self.assertIn("现代大学动漫社周末漫展外拍试妆", text)
            self.assertIn("真魔法光效", text)
            self.assertIn("保留海堤防波堤", text)
            # H08 opaque paper bag secret content never appears
            self.assertNotIn("捞起的樱花瓣", text)
        self.assertTrue(
            any(c["required"] and "灵巧窄下颌" in c["text"] for c in compiled["checks"])
        )

        explicit_bone = "动漫社外拍女大学生骨相五官：保留镜头指定的窄下颌"
        src["shot"]["must_constraints"].append(explicit_bone)
        partial = compile_scene(import_snapshot_v2(src))
        required_text = [c["text"] for c in partial["checks"] if c["required"]]
        self.assertTrue(any(explicit_bone in rule for rule in required_text))
        self.assertFalse(any("灵巧窄下颌" in rule for rule in required_text))
        for missing_category in ("体格重心", "衣着与明度", "现代日常番自洽语境"):
            self.assertTrue(any(missing_category in rule for rule in required_text), missing_category)

        # The engine exports separate face/hair clauses, a height in the pose
        # heading, and potentially several clauses under the same attire heading.
        name = src["entities"][-1]["name"]
        explicit = [
            f"{name}骨相与五官：灵巧窄下颌与略尖下巴",
            f"{name}功能发型：银白假发两侧编实用小辫防海风吹散",
            f"{name}体格与体态（156cm / 姿态原语D1）：娇小轻快体型",
            f"{name}衣着廓形与明度块：外层：手缝明线深炭蓝斜纹布披风与布质大三角帽",
            f"{name}衣着廓形与明度块：内层：高明度米白衬衣领叠浅灰马甲",
            f"{name}现代日常番自洽语境：现代大学动漫社周末漫展外拍试妆",
        ]
        src["shot"]["must_constraints"] = explicit
        imported = import_snapshot_v2(src)["shots"][0]["must"]
        self.assertEqual([rule for rule in imported if rule.startswith(name)], explicit)

        # One manual override must not drop adjacent features. A similarly
        # named person's rules aren't substitutes for this person's rules.
        for own, kept, removed in (
            (f"{name}骨相与五官：指定下颌", "银白假发两侧", "灵巧窄下颌"),
            (f"{name}功能发型：指定短发", "灵巧窄下颌", "银白假发两侧"),
        ):
            src["shot"]["must_constraints"] = [own, f"{name}乙体格与体态：另一个人"]
            merged = "；".join(import_snapshot_v2(src)["shots"][0]["must"])
            self.assertIn(own, merged)
            self.assertIn(kept, merged)
            self.assertNotIn(removed, merged)
            self.assertIn(f"{name}体格重心", merged)

        full = deepcopy(src)
        full["shot"]["must_constraints"] = []
        full["entities"][-1]["visualTraits"] = ["保留单独的绣线提示"]
        overlap = deepcopy(full)
        overlap["entities"][-1]["visualIdentityAnchor"]["antiClicheForbid"] = ["猫"]
        prefix = f"{name}禁套俗套或越界特征："
        overlap["shot"]["must_not_show"] = [prefix + "黑猫"]
        forbidden = import_snapshot_v2(overlap)["shots"][0]["forbid"]
        self.assertIn(prefix + "黑猫", forbidden)
        self.assertIn(prefix + "猫", forbidden)
        full["entities"][-1]["visualIdentityAnchor"]["antiClicheForbid"] = [
            "禁止甲" * 52, "禁止乙" * 52, "禁止丙" * 52,
        ]
        compiled = compile_scene(import_snapshot_v2(full))
        for stage in ("director", "draw", "judge"):
            self.assertIn("保留单独的绣线提示", compiled[stage])
            self.assertIn("禁止丙" * 52, compiled[stage])
        full["shot"]["must_not_show"] = [f"禁止标记{i:02d}" for i in range(32)]
        capped_doc = import_snapshot_v2(full)
        self.assertEqual(capped_doc["shots"][0]["forbid"], [f"禁止标记{i:02d}" for i in range(32)])
        full["shot"]["must_not_show"].append("禁止标记32")
        with self.assertRaises(Fault) as over_hard:
            import_snapshot_v2(full)
        self.assertEqual(over_hard.exception.code, "forbid_capacity")

    def test_solidify_character_debut_binds_world_adopted_reference_for_next_scenes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ident = Identity(root)
            db = Journal(root, ident.stamp)
            archive = media.Archive(root)
            providers = Providers(root, db, archive, threading.Event())
            archive.providers = providers
            semantic = SemanticLibrary(db, archive, providers)
            try:
                buf = BytesIO()
                Image.new("RGB", (64, 64), (72, 96, 128)).save(buf, format="PNG")
                img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

                res = semantic.solidify_character_debut({
                    "world_id": "coastal-uni-book",
                    "external_id": "resident_bakery_1",
                    "branch_id": "main",
                    "name": "夜班烘焙学徒",
                    "image_data": img_b64,
                    "visualIdentityAnchor": {
                        "facialBoneAndFeatures": {
                            "jawDescription": "饱满方圆下颌",
                            "browEyeDescription": "下垂困倦眼尾带夜班青黑",
                            "skinAndLocalMark": "右侧颧骨晒出浅雀斑",
                            "hairFunctionalReason": "齐颈碎短发用黑一字夹别在太阳穴侧",
                        },
                        "somaticAndPose": {
                            "standingHeightCm": 154,
                            "buildDescription": "娇小敦实低重心",
                            "staticWeightBias": "重心稳落左髋，右手插围裙前袋",
                        },
                        "layeredAttireAndValueBlock": {
                            "outerLayer": "灰白粗棉长围裙",
                            "midOrBaseLayer": "深靛蓝七分袖粗布套头衫",
                            "footwearAndLower": "宽松深褐工装裤配防滑胶鞋",
                            "luminanceDescription": "中深靛蓝内衫叠高明度粉白围裙",
                        },
                    },
                })
                self.assertEqual(res["scopeMode"], "world_adopted")
                self.assertEqual(res["binding"]["status"], "adopted")
                self.assertEqual(res["entity"]["world_id"], "coastal-uni-book")
                self.assertIn("饱满方圆下颌", res["entity"]["publicDesc"])

                with db.tx(False) as tx:
                    scope = build_release_scope(
                        db,
                        tx,
                        scope_approval={"scopeMode": "world_adopted", "worlds": ["coastal-uni-book"]},
                        trial_resolution=None,
                        external_connections=[],
                        default_world="coastal-uni-book",
                    )
                self.assertIn(res["entity"]["id"], scope["entities"])
                self.assertIn(res["binding"]["id"], scope["bindings"])

                # Verify a subsequent scene in the same world resolves to the adopted debut card
                scene_body = {
                    "schema": "lca.scene/1",
                    "workflow": "lca-scene",
                    "target": {"workspace_id": "0" * 32, "release": "V1", "epoch": 1, "mode": "local"},
                    "request": "清早海堤边偶遇夜班烘焙学徒拎着纸袋吹风。",
                    "scene": {
                        "world_id": "coastal-uni-book",
                        "branch_id": "main",
                        "event_id": "ev_reunion_02",
                        "id": "seawall_reunion",
                        "revision": 1,
                        "place": "coast",
                    },
                    "camera": {"perspective": "third_person"},
                    "characters": [{"id": "resident_bakery_1", "visible": True}],
                }
                resolved = resolve_scene(scene_body, scope)
                self.assertTrue(
                    any(
                        item.get("entity_id") == res["entity"]["id"]
                        for item in resolved["resolvedEntities"]
                    )
                )
                self.assertTrue(
                    any(
                        ref.get("binding_id") == res["binding"]["id"]
                        and ref.get("material_id") == res["material"]["id"]
                        for ref in resolved["selectedRefs"]
                    )
                )
            finally:
                db.close()

    def test_issue_17_visible_phenomenon_in_must_show_passes_and_survives_32_item_anchor_cap(self):
        src = _hanaikada_qingxi_v2()
        src["view"] = {"mode": "third_person", "intent": "event"}
        # Add 6 visible people with anchors so >32 candidate `must` lines would be generated
        for idx in range(6):
            src["entities"].append({
                "id": f"crowd_person_{idx}",
                "role": "person",
                "archetype": "student",
                "state": 1,
                "name": f"路人同学{idx}",
                "visible": True,
                "visualIdentityAnchor": {
                    "facialBoneAndFeatures": {
                        "jawDescription": f"下颌形态{idx}",
                        "browEyeDescription": f"眉眼比例{idx}",
                        "skinAndLocalMark": f"皮肤特征{idx}",
                        "hairFunctionalReason": f"发型理由{idx}",
                    },
                    "somaticAndPose": {
                        "standingHeightCm": 160 + idx,
                        "buildDescription": f"身形{idx}",
                        "staticWeightBias": f"重心姿态{idx}",
                        "handHabit": f"手部动作{idx}",
                    },
                    "layeredAttireAndValueBlock": {
                        "outerLayer": f"外套{idx}",
                        "midOrBaseLayer": f"内搭{idx}",
                        "footwearAndLower": f"下装鞋袜{idx}",
                        "luminanceDescription": f"明度块{idx}",
                    },
                    "antiClicheForbid": [f"禁词{idx}"],
                },
            })
        src["shot"]["must_show"] = ["petal_raft_slow_bend", "paper-bag"]
        src["shot"]["must_constraints"] = [f"额外约束{i}" for i in range(12)]

        doc = import_snapshot_v2(src)
        self.assertTrue(validate_scene_doc(doc)["valid"])
        shot = doc["shots"][0]
        # Phenomenon must NOT remain in structured mustShow (which only checks cast/props)
        self.assertNotIn("petal_raft_slow_bend", shot["mustShow"])
        self.assertIn("paper-bag", shot["mustShow"])
        # Phenomenon MUST survive at the front of `must` even under 32-item cap
        self.assertTrue(shot["must"][0].startswith("回水弯花筏"))
        compiled = compile_scene(doc)
        for node in ("director", "draw", "judge"):
            self.assertIn("回水弯花筏", compiled[node])

        # Hidden phenomenon explicitly listed in must_show MUST still be rejected!
        hidden_src = deepcopy(_hanaikada_qingxi_v2())
        hidden_src["entities"][3]["visible"] = False
        hidden_src["shot"]["must_show"] = ["petal_raft_slow_bend"]
        with self.assertRaises(Fault) as ctx:
            import_snapshot_v2(hidden_src)
        self.assertEqual(ctx.exception.code, "must_hidden")

    def test_explicit_constraints_are_retained_or_rejected_not_truncated(self):
        src = _hanaikada_qingxi_v2()
        src["shot"]["must_show"] = ["petal_raft_slow_bend"]
        explicit = [f"必画衣着约束{i}" for i in range(31)]
        src["shot"]["must_constraints"] = explicit
        result = compile_scene(import_snapshot_v2(src))
        self.assertTrue(result["ready"], result["issues"])
        for rule in explicit:
            self.assertTrue(all(rule in result[k] for k in ("draw", "director", "judge")), rule)
        self.assertIn(explicit[-1], [c["text"] for c in result["checks"] if c["required"]])
        src["shot"]["must_constraints"].append("不可被静默丢弃的最后一条")
        with self.assertRaises(Fault) as ctx:
            import_snapshot_v2(src)
        self.assertEqual(ctx.exception.code, "must_capacity")

    def test_required_phenomenon_retains_all_traits(self):
        src = _hanaikada_qingxi_v2()
        src["shot"]["must_show"] = ["petal_raft_slow_bend"]
        phenomenon = next(e for e in src["entities"] if e["id"] == "petal_raft_slow_bend")
        traits = [str(i) + chr(0x4e00 + i) * 115 for i in range(4)]
        phenomenon["visualTraits"] = traits
        result = compile_scene(import_snapshot_v2(src))
        self.assertTrue(result["ready"], result["issues"])
        self.assertTrue(all(trait in result["draw"] for trait in traits))

    def test_issue_20_solidify_debut_scopes_default_entity_id_across_worlds_branches_and_long_prefixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ident = Identity(root)
            db = Journal(root, ident.stamp)
            archive = media.Archive(root)
            providers = Providers(root, db, archive, threading.Event())
            archive.providers = providers
            semantic = SemanticLibrary(db, archive, providers)
            try:
                def _png_b64(rgb):
                    buf = BytesIO()
                    Image.new("RGB", (64, 64), rgb).save(buf, format="PNG")
                    return base64.b64encode(buf.getvalue()).decode("ascii")

                r_w1 = semantic.solidify_character_debut({
                    "world_id": "world_alpha",
                    "branch_id": "main",
                    "external_id": "emerged_resident_01",
                    "name": "海堤花店员",
                    "image_data": _png_b64((20, 90, 140)),
                })
                r_w2 = semantic.solidify_character_debut({
                    "world_id": "world_beta",
                    "branch_id": "main",
                    "external_id": "emerged_resident_01",
                    "name": "海堤花店员",
                    "image_data": _png_b64((140, 60, 40)),
                })
                r_w1_alt = semantic.solidify_character_debut({
                    "world_id": "world_alpha",
                    "branch_id": "branch_b",
                    "external_id": "emerged_resident_01",
                    "name": "海堤花店员（支线）",
                    "image_data": _png_b64((40, 140, 80)),
                })
                # Distinct long IDs sharing a 32-char prefix in the same world & branch
                r_long1 = semantic.solidify_character_debut({
                    "world_id": "world_alpha",
                    "branch_id": "main",
                    "external_id": "emerged_coastal_resident_longprefix_001",
                    "name": "长名居民甲",
                    "image_data": _png_b64((10, 10, 200)),
                })
                r_long2 = semantic.solidify_character_debut({
                    "world_id": "world_alpha",
                    "branch_id": "main",
                    "external_id": "emerged_coastal_resident_longprefix_002",
                    "name": "长名居民乙",
                    "image_data": _png_b64((200, 10, 10)),
                })

                ids = {
                    r_w1["entity"]["id"],
                    r_w2["entity"]["id"],
                    r_w1_alt["entity"]["id"],
                    r_long1["entity"]["id"],
                    r_long2["entity"]["id"],
                }
                self.assertEqual(len(ids), 5)

                # Idempotent re-adoption in the same (world_id, branch_id, external_id) reuses existing entity
                r_w1_retry = semantic.solidify_character_debut({
                    "world_id": "world_alpha",
                    "branch_id": "main",
                    "external_id": "emerged_resident_01",
                    "name": "海堤花店员",
                    "image_data": _png_b64((20, 90, 140)),
                })
                self.assertEqual(r_w1_retry["entity"]["id"], r_w1["entity"]["id"])
            finally:
                db.close()

    def test_issue_19_and_107_public_snapshot_v2_order_and_user_confirmed_adopt_debut_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ident = Identity(root)
            app = Studio(root, ident.stamp)
            try:
                # Build & publish a local SceneInput -> IdentityResolve -> AssetRetrieve -> AssetCompose -> ScenePreview -> Output workflow
                scene_graph = {
                    "nodes": [
                        graph.node("SceneInput", "in_scene", 0, 0, defaultWorld="coastal-live"),
                        graph.node("IdentityResolve", "id_res", 160, 0),
                        graph.node("AssetRetrieve", "asset_ret", 320, 0, missingActor="describe", missingPlace="omit"),
                        graph.node("AssetCompose", "asset_cmp", 480, 0),
                        graph.node("ScenePreview", "preview", 640, 0),
                        graph.node("Output", "out", 800, 0),
                    ],
                    "edges": [
                        graph.edge("e1", "in_scene", "scene", "id_res", "scene"),
                        graph.edge("e2", "id_res", "scene", "asset_ret", "scene"),
                        graph.edge("e3", "asset_ret", "scene", "asset_cmp", "scene"),
                        graph.edge("e4", "asset_ret", "refs", "asset_cmp", "refs"),
                        graph.edge("e5", "asset_cmp", "text", "preview", "text"),
                        graph.edge("e6", "asset_cmp", "refs", "preview", "refs"),
                        graph.edge("e7", "preview", "image", "out", "image"),
                    ],
                }
                created = app.db.new({"id": "scene_v2_flow", "name": "V2场景预览", "graph": scene_graph})
                probe_snap = _hanaikada_qingxi_v2()
                probe_snap["scope"] = {"world": "coastal-live", "branch": "main", "epoch": 1}
                probe_snap["view"] = {"mode": "third_person", "intent": "event"}
                probe_snap["entities"].append({
                    "id": "debut_baker_1",
                    "role": "person",
                    "archetype": "bakery_apprentice",
                    "state": 1,
                    "name": "晨光烘焙学徒",
                    "visible": True,
                    "visualIdentityAnchor": {
                        "facialBoneAndFeatures": {
                            "jawDescription": "利落方下颌",
                            "browEyeDescription": "平直浓眉与清亮圆眼",
                            "skinAndLocalMark": "鼻梁右侧有颗小晒斑",
                            "hairFunctionalReason": "深棕短马尾用麻绳扎紧防沾面粉",
                        },
                        "somaticAndPose": {
                            "standingHeightCm": 158,
                            "buildDescription": "结实轻快体型",
                            "staticWeightBias": "重心偏左脚，双手抱纸袋",
                            "handHabit": "习惯用左手扶纸袋提绳",
                        },
                        "layeredAttireAndValueBlock": {
                            "outerLayer": "浅米白粗布围裙",
                            "midOrBaseLayer": "深藏青棉布衬衫",
                            "footwearAndLower": "深灰工装长裤配胶底鞋",
                            "luminanceDescription": "高明度米白围裙与深藏青衬衫形成强对比",
                        },
                        "antiClicheForbid": ["浮空法阵"],
                    },
                })
                probe_snap["shot"]["must_show"] = ["debut_baker_1", "petal_raft_slow_bend"]
                probe_snap["shot"]["must_constraints"] = ["保留海堤防波堤与清晨薄雾"]

                probe_res = app.preview({
                    "flow": created["id"],
                    "rev": created["rev"],
                    "sceneBody": {"schema": "visual-snapshot/2", "snapshot": probe_snap},
                })
                # Wait for local probe run to finish
                import time
                for _ in range(80):
                    st = app.status(probe_res["id"])
                    if st["state"] == "delivered":
                        break
                    time.sleep(0.05)
                self.assertEqual(app.status(probe_res["id"])["state"], "delivered")

                scope_approval = {"scopeMode": "world_adopted", "worlds": ["coastal-live"]}
                plan = app.plan({
                    "flow": created["id"],
                    "rev": created["rev"],
                    "probeRun": probe_res["id"],
                    "scopeApproval": scope_approval,
                })
                app.publish({
                    "flow": created["id"],
                    "rev": created["rev"],
                    "epoch": plan["epoch"],
                    "approval": plan["approval"],
                    "probeRun": probe_res["id"],
                    "scopeApproval": scope_approval,
                })

                # 1. Capabilities now advertise BOTH lca.scene/1 and visual-snapshot/2
                caps = app.capabilities()
                self.assertIn("lca.scene/1", caps["schemas"])
                self.assertIn("visual-snapshot/2", caps["schemas"])

                # 2. Submit a real public visual-snapshot/2 order through Studio.render
                order_body = {
                    "schema": "visual-snapshot/2",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "snapshot": probe_snap,
                }
                http_code, job = app.render("idem_debut_v2_001", order_body)
                self.assertEqual(http_code, 202)
                self.assertEqual(job["schema"], "visual-snapshot/2")
                for _ in range(80):
                    pub = app.status(job["id"], public=True)
                    if pub["state"] == "delivered":
                        break
                    time.sleep(0.05)
                full = app.status(job["id"])
                self.assertEqual(full["state"], "delivered")
                compiled_v2 = full["orderResolution"]["compiledSnapshotV2"]
                for role in ("director", "draw", "judge"):
                    self.assertIn("利落方下颌", compiled_v2[role])
                    self.assertIn("保留海堤防波堤与清晨薄雾", compiled_v2[role])
                    self.assertIn("回水弯花筏", compiled_v2[role])

                delivered_sha = full["sha256"]

                # 3. Un-adopted candidate MUST be rejected by Studio.adopt_debut
                with self.assertRaises(Fault) as not_adopted_err:
                    app.adopt_debut({
                        "world_id": "coastal-live",
                        "branch_id": "main",
                        "external_id": "debut_baker_1",
                        "name": "晨光烘焙学徒",
                        "candidate_id": "cand_001",
                        "candidate_sha256": delivered_sha,
                        "adopted": False,
                    }, run_id=job["id"])
                self.assertEqual(not_adopted_err.exception.code, "not_adopted")

                # Wrong sha256 or wrong world MUST be rejected
                with self.assertRaises(Fault) as bad_sha:
                    app.adopt_debut({
                        "world_id": "coastal-live",
                        "branch_id": "main",
                        "external_id": "debut_baker_1",
                        "name": "晨光烘焙学徒",
                        "candidate_id": "cand_001",
                        "candidate_sha256": "0" * 64,
                        "adopted": True,
                    }, run_id=job["id"])
                self.assertEqual(bad_sha.exception.code, "candidate_mismatch")

                with self.assertRaises(Fault) as bad_scope:
                    app.adopt_debut({
                        "world_id": "other-world",
                        "branch_id": "main",
                        "external_id": "debut_baker_1",
                        "name": "晨光烘焙学徒",
                        "candidate_id": "cand_001",
                        "candidate_sha256": delivered_sha,
                        "adopted": True,
                    }, run_id=job["id"])
                self.assertEqual(bad_scope.exception.code, "scene_scope")

                # 4. User-confirmed adoption succeeds and NEXT scene order resolves that debut portrait!
                adoption = {
                    "world_id": "coastal-live",
                    "branch_id": "main",
                    "external_id": "debut_baker_1",
                    "name": "晨光烘焙学徒",
                    "candidate_id": "cand_001",
                    "candidate_sha256": delivered_sha,
                    "adopted": True,
                    "visualIdentityAnchor": probe_snap["entities"][-1]["visualIdentityAnchor"],
                }
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first, duplicate = [pool.submit(app.adopt_debut, adoption, run_id=job["id"]) for _ in range(2)]
                    adopted = first.result()
                    self.assertEqual(duplicate.result(), adopted)
                self.assertTrue(adopted["ok"])
                self.assertEqual(adopted["scopeMode"], "world_adopted")
                self.assertEqual(app.adopt_debut(adoption, run_id=job["id"]), adopted)
                for change in ({"candidate_id": "cand_other"}, {"name": "另一名居民"}, {"notes": "不同的定妆意图"}):
                    with self.subTest(change=list(change)), self.assertRaises(Fault) as rejected:
                        app.adopt_debut({**adoption, **change}, run_id=job["id"])
                    self.assertEqual(rejected.exception.code, "candidate_mismatch")
                app.close()
                app = Studio(root, ident.stamp)
                self.assertEqual(app.adopt_debut(adoption, run_id=job["id"]), adopted)
                with app.db.tx(False) as tx:
                    for table, column, value in (
                        ("semantic_entities", "id", adopted["entityId"]),
                        ("materials", "id", adopted["materialId"]),
                        ("asset_bindings", "entity_id", adopted["entityId"]),
                    ):
                        count = tx.execute(f"SELECT count(*) FROM {table} WHERE {column}=?", (value,)).fetchone()[0]
                        self.assertEqual(count, 1, table)

                next_snap = deepcopy(probe_snap)
                next_snap["snapshot_id"] = "snap_reunion_002"
                next_snap["scene"]["id"] = "west_bank_reunion"
                next_snap["scene"]["revision"] = 2
                next_body = {
                    "schema": "visual-snapshot/2",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "snapshot": next_snap,
                }
                http_code2, job2 = app.render("idem_reunion_v2_002", next_body)
                self.assertEqual(http_code2, 202)
                for _ in range(80):
                    if app.status(job2["id"], public=True)["state"] == "delivered":
                        break
                    time.sleep(0.05)
                full2 = app.status(job2["id"])
                self.assertEqual(full2["state"], "delivered")
                refs2 = full2["orderResolution"]["selectedRefs"]
                self.assertTrue(
                    any(
                        r["binding_id"] == adopted["bindingId"]
                        and r["material_id"] == adopted["materialId"]
                        for r in refs2
                    ),
                    f"Next scene must automatically resolve adopted debut card, got refs={refs2}",
                )
                disabled = app.semantic.save_binding({"id": adopted["bindingId"], "rev": 1, "status": "disabled"})
                with self.assertRaises(Fault) as revoked:
                    app.adopt_debut(adoption, run_id=job["id"])
                self.assertEqual(revoked.exception.code, "candidate_mismatch")
                self.assertEqual(app.semantic.binding_history(adopted["bindingId"])["versions"][0], disabled)
            finally:
                app.close()

    def test_render_cli_adopt_debut_with_body_stdin_subprocess(self):
        """Regression for Stage 3A: render.py must accept --adopt-debut <runId> --body-stdin --json without mutually-exclusive deadlock."""
        import importlib.util
        import io
        import json
        import os
        from unittest.mock import patch
        from atelier2 import common

        render_path = Path(__file__).resolve().parents[1] / "render.py"
        spec = importlib.util.spec_from_file_location("render_cli_s3", render_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        fake_run_id = "0123456789abcdef0123456789abcdef"
        fake_payload = {
            "adopted": True,
            "candidate_id": "cand_s3_01",
            "candidate_sha256": "a" * 64,
            "world_id": "local",
            "branch_id": "main",
            "external_id": "resident_9",
            "name": "海堤潮位观测员",
        }

        class FakeClient:
            def __init__(self, home, deadline):
                self.home = home

            def get_or_submit(self, path, *, body=None, key=None, image=False, expect_statuses=None):
                assert path == f"/v1/renders/{fake_run_id}/adopt-debut"
                assert expect_statuses == (200,)
                decoded = json.loads(body.decode("utf-8"))
                assert decoded["external_id"] == "resident_9"
                return 200, {
                    "ok": True,
                    "run": fake_run_id,
                    "entityId": "char_resident_9_abc123",
                    "materialId": "debut_abc123_01234567",
                    "bindingId": "bind_abc123",
                    "scopeMode": "world_adopted",
                }

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "studio"
            home.mkdir()
            common.mark_edition(home)

            raw_bytes = json.dumps(fake_payload, ensure_ascii=False).encode("utf-8")
            fake_stdin = type("FakeStdin", (), {"buffer": io.BytesIO(raw_bytes), "isatty": lambda self: False})()
            out_buf = io.StringIO()
            with (
                patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}),
                patch.object(mod, "Client", FakeClient),
                patch.object(sys, "stdin", fake_stdin),
                patch.object(sys, "stdout", out_buf),
            ):
                rc = mod.main(["--adopt-debut", fake_run_id, "--body-stdin", "--timeout", "8", "--json"])
            self.assertEqual(rc, 0)
            receipt = json.loads(out_buf.getvalue().strip())
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["http"], 200)
            self.assertEqual(receipt["adoption"]["materialId"], "debut_abc123_01234567")

            # Mixing --adopt-debut with --capabilities or missing --body-stdin must still fail with exit code 2
            out_err = io.StringIO()
            with (
                patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}),
                patch.object(sys, "stdout", out_err),
            ):
                rc_bad = mod.main(["--adopt-debut", fake_run_id, "--json"])
            self.assertEqual(rc_bad, 2)

    def test_four_anchored_characters_soft_forbid_folding_preserves_all_hard_forbids(self):
        src = _hanaikada_qingxi_v2()
        src["view"] = {"mode": "third_person", "intent": "event"}
        src["entities"] = [e for e in src["entities"] if e["id"] != "qingxi"]
        hard_rules = [f"物理与交接硬禁画_{i:02d}_不得违背" for i in range(22)]
        four_cast = [
            ("resident_tide", "海堤潮位观测员", 174, "宽方下颌与分明折角", "航海奇幻披风"),
            ("resident_baker", "夜班烘焙学徒", 154, "饱满方圆下颌", "发光魔法擀面杖"),
            ("resident_coser", "动漫社外拍女大学生", 156, "灵巧窄下颌与略尖下巴", "真实浮空魔法阵"),
            ("resident_binder", "旧书店修书学徒", 168, "清癯颧骨与收紧下颌线", "中世纪炼金卷轴特效"),
        ]
        for cid, cname, height_cm, jaw_desc, unique_anti in four_cast:
            # Give each character 6 long anti-cliche items so uncompressed per-actor forbid lines
            # exceed 1 line each (total raw hard + soft > 32 lines)
            anti_items = [
                "超自然真魔法光效与异世界天空异象",
                "千篇一律的大众鹅蛋脸或通用白衬衫百褶裙模板",
                unique_anti,
                f"{cname}禁出现与现代沿海大学城违和的赛博霓虹装甲_" + ("甲" * 70),
                f"{cname}禁出现脱离重力的悬浮道具或发光羽翼_" + ("乙" * 70),
                f"{cname}禁磨平个人骨相与工装旧化痕迹_" + ("丙" * 70),
            ]
            src["entities"].append({
                "id": cid,
                "role": "person",
                "archetype": "resident",
                "state": 1,
                "name": cname,
                "visible": True,
                "visualIdentityAnchor": {
                    "facialBoneAndFeatures": {
                        "jawDescription": jaw_desc,
                        "browEyeDescription": f"{cname}清晰眉眼结构",
                        "skinAndLocalMark": f"{cname}日常工作局部印记",
                        "hairFunctionalReason": f"{cname}防风实用束发",
                    },
                    "somaticAndPose": {
                        "standingHeightCm": height_cm,
                        "buildDescription": f"{cname}扎实日常体态",
                        "staticWeightBias": f"{cname}自然站立重心",
                        "handHabit": f"{cname}手部职业习惯动作",
                        "recommendedPoseArchetype": "A1",
                    },
                    "layeredAttireAndValueBlock": {
                        "outerLayer": f"{cname}外层耐磨日常外衣",
                        "midOrBaseLayer": f"{cname}内层棉质衬衣",
                        "footwearAndLower": f"{cname}下装长裤与步履",
                        "luminanceDescription": f"{cname}明度对比层次分明",
                    },
                    "antiClicheForbid": anti_items,
                },
            })
        src["shot"]["must_show"] = [c[0] for c in four_cast] + ["paper-bag", "petal_raft_slow_bend"]
        src["shot"]["must_not_show"] = list(hard_rules)

        # Raw uncompressed forbids would be 22 hard + 12 soft = 34 (> 32), which crashed in 785d926.
        doc = import_snapshot_v2(src)
        self.assertTrue(validate_scene_doc(doc)["valid"])
        shot = doc["shots"][0]
        self.assertLessEqual(len(shot["forbid"]), 32)
        self.assertTrue(all(1 <= len(line) <= 320 for line in shot["forbid"]))
        # Every single explicit hard forbid MUST occupy the front slots with zero loss!
        self.assertEqual(shot["forbid"][: len(hard_rules)], hard_rules)
        compiled = compile_scene(doc)
        self.assertTrue(compiled["ready"], compiled["issues"])
        for stage in ("director", "draw", "judge"):
            text = compiled[stage]
            for hr in hard_rules:
                self.assertIn(hr, text)
            for _, cname, _, jaw_desc, unique_anti in four_cast:
                self.assertEqual(text.count(jaw_desc), 1, f"{cname} bone rule must deduplicate 3->1 in {stage}")
                self.assertIn(unique_anti, text)
            self.assertIn("超自然真魔法光效与异世界天空异象", text)

        # Also verify when upstream pre-populated per-actor soft anti-cliche lines in shot["must_not_show"] (>32 raw items)
        pre_expanded = deepcopy(src)
        for _, cname, _, _, unique_anti in four_cast:
            for k in range(4):
                pre_expanded["shot"]["must_not_show"].append(
                    f"{cname}禁套俗套或越界特征：{unique_anti}_扩展子句{k}"
                )
        self.assertGreater(len(pre_expanded["shot"]["must_not_show"]), 32)
        doc2 = import_snapshot_v2(pre_expanded)
        self.assertLessEqual(len(doc2["shots"][0]["forbid"]), 32)
        self.assertEqual(doc2["shots"][0]["forbid"][: len(hard_rules)], hard_rules)
        self.assertTrue(compile_scene(doc2)["ready"])

    def test_hard_forbids_exceeding_32_or_320_chars_strictly_rejected(self):
        src = _hanaikada_qingxi_v2()
        src["shot"]["must_not_show"] = [f"硬禁画条目_{i:02d}" for i in range(33)]
        with self.assertRaises(Fault) as over_count:
            import_snapshot_v2(src)
        self.assertEqual(over_count.exception.code, "forbid_capacity")

        over_len_src = _hanaikada_qingxi_v2()
        over_len_src["shot"]["must_not_show"] = ["硬" * 321]
        with self.assertRaises(Fault) as over_len:
            import_snapshot_v2(over_len_src)
        self.assertEqual(over_len.exception.code, "forbid_capacity")

    def test_decoupled_distribution_policy_and_rc1_compat_public_order_gates(self):
        import json
        import os
        import time
        from unittest.mock import patch
        from atelier2 import capabilities, common, transport

        # 1. Pure unit verification of resolve_snapshot_v2_distribution & compile_scene externalAllowed
        lossy_ext = _hanaikada_qingxi_v2()
        lossy_ext["distribution"] = "local_only"  # Legacy RC1-ineligible field
        lossy_ext["rc1Compat"] = "lossy_v2_only"
        lossy_ext["distributionPolicy"] = "external_allowed"
        self.assertEqual(resolve_snapshot_v2_distribution(lossy_ext), ("external_allowed", "lossy_v2_only"))
        comp_ext = compile_scene(import_snapshot_v2(lossy_ext))
        self.assertTrue(comp_ext["ready"])
        self.assertTrue(comp_ext["externalAllowed"])

        priv_local = deepcopy(lossy_ext)
        priv_local["distribution"] = "atelier_rc1_eligible"
        priv_local["rc1Compat"] = "eligible"
        priv_local["distributionPolicy"] = "local_only"
        self.assertEqual(resolve_snapshot_v2_distribution(priv_local), ("local_only", "eligible"))
        comp_local = compile_scene(import_snapshot_v2(priv_local))
        self.assertTrue(comp_local["ready"])
        self.assertFalse(comp_local["externalAllowed"])

        fact_priv = deepcopy(lossy_ext)
        fact_priv["facts"] = [{
            "id": "priv_fact_1",
            "subject": "paper-bag",
            "property": "hidden_note",
            "status": "confirmed",
            "basis": "private-diary",
            "value": "不可外发的私人字条",
            "use": "local_only",
        }]
        self.assertEqual(resolve_snapshot_v2_distribution(fact_priv), ("local_only", "lossy_v2_only"))
        comp_fact_priv = compile_scene(import_snapshot_v2(fact_priv))
        self.assertFalse(comp_fact_priv["externalAllowed"])
        for stage in ("director", "draw", "judge"):
            self.assertNotIn("不可外发的私人字条", comp_fact_priv[stage])

        # 2. Public Studio order gate verification on external vs local scene_local workflows
        sent_calls = []

        def fake_submit(req, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                sent_calls.append(req.get("kind"))
            if req.get("kind") in ("text", "vision_text", "judge"):
                return {"text": json.dumps({"scores": {"A": 90}, "reasons": {"A": "ok"}, "rejectAll": False})}
            buf = BytesIO()
            Image.new("RGB", (96, 96), (90, 130, 170)).save(buf, format="PNG")
            raw = buf.getvalue()
            return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

        with tempfile.TemporaryDirectory(prefix="p07-dist-gate-") as tmp:
            home = Path(tmp) / "studio"
            home.mkdir()
            common.mark_edition(home)
            with patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}), patch.object(transport, "submit", fake_submit):
                ident = Identity(home)
                app = Studio(home, ident.stamp)
                try:
                    # A) Publish local `scene_local` workflow -> local_only snapshot IS allowed offline
                    local_flow = app.db.new({
                        "id": "v2_local_gate_flow",
                        "name": "本机离线预览门禁测试",
                        "graph": {
                            "nodes": [
                                graph.node("SceneInput", "in_s", 0, 0, defaultWorld="river-bend-town"),
                                graph.node("IdentityResolve", "id_r", 180, 0),
                                graph.node("AssetRetrieve", "ret", 360, 0, missingActor="describe", missingPlace="omit"),
                                graph.node("AssetCompose", "cmp", 540, 0),
                                graph.node("ScenePreview", "prev", 720, 0),
                                graph.node("Output", "out", 900, 0),
                            ],
                            "edges": [
                                graph.edge("e1", "in_s", "scene", "id_r", "scene"),
                                graph.edge("e2", "id_r", "scene", "ret", "scene"),
                                graph.edge("e3", "ret", "scene", "cmp", "scene"),
                                graph.edge("e4", "ret", "refs", "cmp", "refs"),
                                graph.edge("e5", "cmp", "text", "prev", "text"),
                                graph.edge("e6", "cmp", "refs", "prev", "refs"),
                                graph.edge("e7", "prev", "image", "out", "image"),
                            ],
                        },
                    })
                    scope_app = {"scopeMode": "world_adopted", "worlds": ["river-bend-town"]}
                    p_loc = app.plan({"flow": local_flow["id"], "rev": local_flow["rev"], "scopeApproval": scope_app})
                    app.publish({
                        "flow": local_flow["id"], "rev": local_flow["rev"],
                        "epoch": p_loc["epoch"], "approval": p_loc["approval"], "scopeApproval": scope_app,
                    })
                    caps_local = app.capabilities()
                    self.assertEqual(caps_local["target"]["mode"], "local")
                    code_loc, job_loc = app.render("idem_local_only_ok", {
                        "schema": "visual-snapshot/2",
                        "workflow": "lca-scene",
                        "target": caps_local["target"],
                        "snapshot": priv_local,
                    })
                    self.assertEqual(code_loc, 202)
                    for _ in range(80):
                        if app.status(job_loc["id"], public=True)["state"] == "delivered":
                            break
                        time.sleep(0.03)
                    self.assertEqual(app.status(job_loc["id"], public=True)["state"], "delivered")
                    self.assertEqual(len(sent_calls), 0)

                    # B) Publish external V2 workflow -> local_only MUST be blocked (403 scene_restricted),
                    #    while lossy_v2_only + external_allowed MUST succeed (202 -> delivered)!
                    conn = app.providers.change({
                        "kind": "connection",
                        "name": "Offline Fake Gate Provider",
                        "protocol": capabilities.GOOGLE,
                        "base": "https://generativelanguage.googleapis.com/v1beta",
                        "key": "fake-test-only-key",
                        "enabled": True,
                    })
                    models = app.providers.sync_models({
                        "connection": conn["id"],
                        "models": [{"modelId": "nano-banana-3"}],
                    })["models"]
                    img_model = models[0]["id"]
                    app.providers.change({
                        "kind": "world_permission",
                        "connection": conn["id"],
                        "scopeType": "world",
                        "scopeTarget": "river-bend-town",
                        "enabled": True,
                        "allowJudge": True,
                    })
                    ext_flow = app.db.new({
                        "id": "v2_ext_gate_flow",
                        "name": "外发门禁测试流",
                        "graph": {
                            "nodes": [
                                graph.node("SceneInput", "in_s", 0, 0, defaultWorld="river-bend-town"),
                                graph.node("IdentityResolve", "id_r", 180, 0),
                                graph.node("AssetRetrieve", "ret", 360, 0, missingActor="describe", missingPlace="omit"),
                                graph.node("AssetCompose", "cmp", 540, 0, requireImageForEdit=False),
                                graph.node("Generate", "paint", 720, 0, model=img_model, refMode="port", requireRefs=False),
                                graph.node("Output", "out", 900, 0),
                            ],
                            "edges": [
                                graph.edge("e1", "in_s", "scene", "id_r", "scene"),
                                graph.edge("e2", "id_r", "scene", "ret", "scene"),
                                graph.edge("e3", "ret", "scene", "cmp", "scene"),
                                graph.edge("e4", "ret", "refs", "cmp", "refs"),
                                graph.edge("e5", "cmp", "text", "paint", "text"),
                                graph.edge("e6", "cmp", "refs", "paint", "refs"),
                                graph.edge("e7", "paint", "image", "out", "image"),
                            ],
                        },
                    })
                    est = app.estimate({
                        "flow": ext_flow["id"], "rev": ext_flow["rev"],
                        "sceneBody": {"schema": "visual-snapshot/2", "snapshot": lossy_ext},
                    })
                    probe_job = app.preview({
                        "flow": ext_flow["id"], "rev": ext_flow["rev"],
                        "sceneBody": {"schema": "visual-snapshot/2", "snapshot": lossy_ext},
                        "approval": est["approval"], "acceptCost": "count", "acceptOutput": "variable",
                    })
                    for _ in range(80):
                        if app.status(probe_job["id"])["state"] == "delivered":
                            break
                        time.sleep(0.03)
                    self.assertEqual(app.status(probe_job["id"])["state"], "delivered")
                    p_ext = app.plan({
                        "flow": ext_flow["id"], "rev": ext_flow["rev"],
                        "probeRun": probe_job["id"], "scopeApproval": scope_app,
                    })
                    app.publish({
                        "flow": ext_flow["id"], "rev": ext_flow["rev"],
                        "epoch": p_ext["epoch"], "approval": p_ext["approval"],
                        "probeRun": probe_job["id"], "scopeApproval": scope_app,
                        "grant": {
                            "cap": 10,
                            "parallel": 2,
                            "hours": 1,
                            "acceptCost": "count",
                            "acceptOutput": "variable",
                        },
                    })
                    caps_ext = app.capabilities()
                    self.assertEqual(caps_ext["target"]["mode"], "external")

                    legacy_local = _hanaikada_qingxi_v2()
                    legacy_local["distribution"] = "local_only"
                    calls_before_block = len(sent_calls)
                    for blocked_case, bad_snap in (
                        ("explicit_local_only", priv_local),
                        ("private_fact_local_only", fact_priv),
                        ("legacy_local_only", legacy_local),
                    ):
                        with self.subTest(blocked_case=blocked_case), self.assertRaises(Fault) as blocked_err:
                            app.render(f"idem_block_{blocked_case}", {
                                "schema": "visual-snapshot/2",
                                "workflow": "lca-scene",
                                "target": caps_ext["target"],
                                "snapshot": bad_snap,
                            })
                        self.assertEqual(blocked_err.exception.status, 403)
                        self.assertEqual(blocked_err.exception.code, "scene_restricted")
                    self.assertEqual(len(sent_calls), calls_before_block, "Blocked local_only order must emit 0 external calls")

                    code_ext, job_ext = app.render("idem_lossy_v2_ext_ok", {
                        "schema": "visual-snapshot/2",
                        "workflow": "lca-scene",
                        "target": caps_ext["target"],
                        "snapshot": lossy_ext,
                    })
                    self.assertEqual(code_ext, 202)
                    for _ in range(80):
                        if app.status(job_ext["id"], public=True)["state"] == "delivered":
                            break
                        time.sleep(0.03)
                    self.assertEqual(app.status(job_ext["id"], public=True)["state"], "delivered")
                    self.assertEqual(len(sent_calls), calls_before_block + 1)
                finally:
                    app.close()

    def test_27_historical_shots_x_4_projections_regression(self):
        """Regression across all 27 historical shots (18 SceneLab sample frames + 9 W1 snapshots) x 4 variants (A/B/C/D)."""
        import json

        v2_root = Path(__file__).resolve().parents[1]
        historical_shots = []
        for sample_key in SAMPLES:
            doc = load_sample_scene(sample_key)
            for s in doc["shots"]:
                historical_shots.append((f"sample:{sample_key}:{s['id']}", doc, s["id"], sample_key == "blank"))
        for snap_path in sorted((v2_root / "world-kit" / "snapshots").glob("*.json")):
            raw = json.loads(snap_path.read_text(encoding="utf-8"))
            doc = import_snapshot(raw)
            for s in doc["shots"]:
                historical_shots.append((f"w1:{snap_path.stem}:{s['id']}", doc, s["id"], False))

        self.assertEqual(len(historical_shots), 27)
        projection_count = 0
        for label, doc, shot_id, is_blank in historical_shots:
            by_variant = {}
            for variant in ("A", "B", "C", "D"):
                compiled = compile_scene(doc, shot_id, variant)
                projection_count += 1
                by_variant[variant] = compiled
                self.assertNotIn("distributionPolicy", compiled, label)
                self.assertNotIn("rc1Compat", compiled, label)
                if is_blank:
                    self.assertFalse(compiled["ready"], label)
                    self.assertIn("request_empty", {i["code"] for i in compiled["issues"]})
                else:
                    self.assertTrue(compiled["ready"], f"{label}@{variant} failed: {compiled['issues']}")
                if label.startswith("w1:"):
                    self.assertFalse(compiled["externalAllowed"], label)
            # Judge basis is invariant across A/B/C/D, and C/D share layout draw text
            self.assertEqual(len({by_variant[v]["judge"] for v in ("A", "B", "C", "D")}), 1, label)
            self.assertEqual(by_variant["C"]["draw"], by_variant["D"]["draw"], label)
        self.assertEqual(projection_count, 27 * 4)


if __name__ == "__main__":
    unittest.main()
