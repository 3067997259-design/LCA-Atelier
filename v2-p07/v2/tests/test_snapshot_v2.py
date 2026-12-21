"""Unit tests for open-world `visual-snapshot/2` import without disturbing frozen W1/RC1."""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import media
from atelier2.common import Fault
from atelier2.identity import Identity
from atelier2.journal import Journal
from atelier2.providers import Providers
from atelier2.scenelab_compile import compile_scene
from atelier2.scenelab_exchange import import_project, import_snapshot_v2
from atelier2.semantics import SemanticLibrary, build_release_scope, resolve_scene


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


if __name__ == "__main__":
    unittest.main()
