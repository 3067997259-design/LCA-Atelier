"""Unit and offline Studio integration tests for ACG layout, CameraPresets, and visualSpec.

Run under the private Python interpreter with -I -B -X utf8. Zero external network calls.
"""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2 import acg_layout, capabilities, common, identity, scenelab, studio, transport  # noqa: E402


def _png_bytes(color: str) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (128, 128), color).save(buf, "PNG")
    return buf.getvalue()


class AcgLayoutUnitTests(unittest.TestCase):
    def test_camera_preset_triggers_and_default_lock(self):
        self.assertEqual(
            acg_layout.select_camera_preset("晴朗午后教学楼天台内侧，桃子背靠栏杆捧笔记本，晴汐倾身看书"),
            "neutral_slice_of_life",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("地面斜向上贴地仰拍，突发紧张对峙瞬间"),
            "low_angle_aori",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("晴汐踮脚够顶层书架高处的诗集"),
            "low_angle_aori",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("高处俯拍空旷阅览室里孤立无援缩在桌边的身影"),
            "high_angle_fukan",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("透过书架缝隙前景遮挡悄悄看正在翻书的晴汐"),
            "occluded_peek",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("听到意外消息心理剧烈动摇，采用倾斜视平线构图"),
            "dutch_tilt",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("手部特写局部切镜，指尖捏着薄荷叶书签迟疑停顿"),
            "limb_insert",
        )
        self.assertEqual(
            acg_layout.select_camera_preset("黄昏极远景环境大留白，两人在天台尽头看晚霞"),
            "super_long",
        )
        self.assertEqual(acg_layout.select_camera_preset("任意日常输入", override="off"), "")
        self.assertEqual(
            acg_layout.select_camera_preset("任意日常输入", override="dutch_tilt"),
            "dutch_tilt",
        )

    def test_tilted_pinhole_geometry_places_el_above_petite_crowns(self):
        doc = scenelab.sample("roof")
        # Baseline pitch=0 backward compatibility: no 'pitch' or 'horizonPx' added
        g_flat = scenelab.geometry(doc, "stand", "C", width=1536, height=1024)
        self.assertNotIn("pitch", g_flat["camera"])
        self.assertNotIn("horizonPx", g_flat["camera"])

        # Solve neutral EL camera for [161, 155] cm heroines
        solved = acg_layout.solve_neutral_el_camera([161, 155], target_occupancy=0.58, fov_deg=25.0, top_headroom=0.30)
        self.assertGreaterEqual(solved["heightCm"], 162.0)
        self.assertLess(solved["pitchDeg"], -4.0)
        self.assertTrue(22.0 <= solved["horizonYPct"] <= 36.0, solved)

        tilted_doc = deepcopy(doc)
        shot = next(s for s in tilted_doc["shots"] if s["id"] == "lean")
        shot["camera"].update(
            mode="perspective",
            height=solved["heightCm"],
            distance=solved["distanceCm"],
            fov=solved["fovDeg"],
            pitch=solved["pitchDeg"],
        )
        g_tilt = scenelab.geometry(tilted_doc, "lean", "C", width=1536, height=1024)
        horizon_y = g_tilt["camera"]["horizonPx"]
        by_name = {p["name"]: p for p in g_tilt["people"]}
        taozi = by_name["桃子"]
        qingxi = by_name["晴汐"]

        # Both crowns must sit at/below the horizon EL (screen Y increases downward)
        self.assertGreater(taozi["headPx"][1], horizon_y - 2.0)
        self.assertGreater(qingxi["headPx"][1], horizon_y + 15.0)
        # Generous top sky headroom (>25%) and non-stuffed vertical occupancy (<66%)
        taozi_occ = (taozi["footPx"][1] - taozi["headPx"][1]) / 1024.0
        self.assertTrue(0.50 <= taozi_occ <= 0.65, taozi_occ)
        self.assertGreater(taozi["headPx"][1] / 1024.0, 0.25)

        compiled = scenelab.compile_scene(tilted_doc, "lean", "C", width=1536, height=1024)
        self.assertIn("俯仰角", compiled["director"])


class AcgLayoutStudioIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="p07-acg-layout-")
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name) / "studio"
        cls.home.mkdir(parents=True)
        common.mark_edition(cls.home)
        env = patch.dict(os.environ, {"ATELIER_V2_HOME": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.auth = identity.Identity(cls.home)
        cls.app = studio.Studio(cls.home, cls.auth.stamp)
        cls.addClassCleanup(cls.app.close)
        blocked = patch.object(transport, "submit", side_effect=AssertionError("Unexpected network call"))
        blocked.start()
        cls.addClassCleanup(blocked.stop)

    def _wait_job(self, job, expected="delivered"):
        deadline = time.monotonic() + 20
        while job["pending"] and time.monotonic() < deadline:
            time.sleep(0.04)
            job = self.app.status(job["id"])
        self.assertEqual(job["state"], expected, job.get("error"))
        return self.app.status(job["id"])

    def test_1_visual_spec_persistence_consent_gate_and_end_to_end_rubric_injection(self):
        app = self.app
        conn = app.providers.change(dict(
            kind="connection",
            name="offline-google",
            protocol=capabilities.GOOGLE,
            base="https://generativelanguage.googleapis.com/v1beta",
            key="fake-local-test-key",
            enabled=True,
        ))
        models = app.providers.sync_models(dict(
            connection=conn["id"],
            models=[{"modelId": "gemini-3.5-flash"}, {"modelId": "nano-banana-3"}],
        ))["models"]
        m_text_id = next(m["id"] for m in models if m["capability"] == "text")
        m_img_id = next(m["id"] for m in models if m["capability"] == "image")

        app.providers.change(dict(
            kind="world_permission",
            connection=conn["id"],
            scopeType="world",
            scopeTarget="demo",
            enabled=True,
            allowJudge=True,
        ))
        app.providers.change(dict(
            kind="judge_permission",
            connection=conn["id"],
            enabled=True,
            allowCandidates=True,
            allowReferences=True,
        ))

        # Register Taozi (outbound allowed) and Qingxi (initially outbound blocked to verify privacy gate)
        taozi = app.semantic.save_entity(dict(
            id="ent_taozi_acg",
            kind="character",
            world_id="demo",
            name="桃子",
            allowPublicDesc=True,
            publicDesc="浅蜜桃粉短鲍伯发、暖琥珀棕瞳。",
            externalMappings=[dict(externalId="taozi")],
            visualSpec=acg_layout.canonical_visual_spec("taozi", "character"),
        ))
        qingxi = app.semantic.save_entity(dict(
            id="ent_qingxi_acg",
            kind="character",
            world_id="demo",
            name="晴汐",
            allowPublicDesc=False,
            publicDesc="浅奶茶金长发。",
            externalMappings=[dict(externalId="qingxi")],
            visualSpec=acg_layout.canonical_visual_spec("qingxi", "character"),
        ))
        rooftop = app.semantic.save_entity(dict(
            id="ent_rooftop_acg",
            kind="place",
            world_id="demo",
            name="教学楼天台",
            allowPublicDesc=True,
            externalMappings=[dict(externalId="rooftop")],
            visualSpec=acg_layout.canonical_visual_spec("rooftop", "place"),
        ))
        self.assertEqual(taozi["visualSpec"]["heightCm"], 161)
        self.assertEqual(rooftop["visualSpec"]["railTopCm"], 115)

        for owner, color, variant in ((taozi, "pink", "outing"), (qingxi, "navy", "summer")):
            mat = app.providers.import_material(dict(
                label=owner["name"],
                purpose="body",
                data=base64.b64encode(_png_bytes(color)).decode(),
            ))
            app.semantic.save_binding(dict(
                entity_id=owner["id"],
                material_id=mat["id"],
                material_version=mat["version"],
                purpose="body",
                status="default",
                variant=variant,
            ))

        # Build scene-reviewed-studio flow (which defaults to cameraPreset='auto', projectVisualSpec=True)
        flow = app.db.new(dict(name="ACG受审天台流", template="scene-reviewed-studio"))
        for node in flow["graph"]["nodes"]:
            if node["id"] == "director":
                self.assertIn("双脚向内侧步道前移 25～35cm", node["data"]["instruction"])
                node["data"]["model"] = m_text_id
            elif node["id"] in {"draft_paint", "refine_paint", "fallback_draft", "fallback_refine"}:
                node["data"]["model"] = m_img_id
            elif node["id"] in {"jury", "fb_jury"}:
                node["data"]["model"] = m_text_id
                node["data"]["model2"] = m_text_id
                node["data"]["model3"] = m_text_id
            elif node["id"] == "repair_gate":
                node["data"]["model"] = m_img_id
                node["data"]["rejudgeModel"] = m_text_id
        doc = app.db.save(dict(flow=flow["id"], rev=flow["rev"], name=flow["name"], graph=flow["graph"]))

        rooftop_scene = {
            "schema": "lca.scene/1",
            "request": "午后教学楼天台内侧，桃子背靠金属安全栏杆双手捧一本摊开的笔记本，晴汐站在旁边微微倾身看书。",
            "scene": {
                "world_id": "demo",
                "branch_id": "main",
                "event_id": "evt-rooftop-acg",
                "id": "shot-rooftop-1",
                "revision": 1,
                "place": "rooftop",
                "time": "午后",
            },
            "camera": {"perspective": "third_person"},
            "characters": [
                {"id": "taozi", "visible": True, "action": "背靠栏杆低头捧笔记本", "outfit": "outing"},
                {"id": "qingxi", "visible": True, "action": "微微倾身看笔记本", "outfit": "summer"},
            ],
        }

        # 1. Verify privacy gate: Qingxi's visualSpec is blocked while allowPublicDesc=False
        est_blocked = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=rooftop_scene))
        res_b = est_blocked["resolution"]
        self.assertEqual(res_b["acgLayout"]["preset"], "neutral_slice_of_life")
        self.assertIn("【桃子体态与骨相定标】", res_b["shotText"])
        self.assertNotIn("【晴汐体态与骨相定标】", res_b["shotText"])
        self.assertTrue(any(item["kind"] == "visualSpec_blocked" and item["entity_id"] == qingxi["id"]
                            for item in res_b["localOnly"]))

        # 2. Enable allowPublicDesc on Qingxi -> both character specs + rooftop + notebook specs project cleanly
        qingxi = app.semantic.save_entity(dict(id=qingxi["id"], rev=qingxi["rev"], allowPublicDesc=True))
        est_daily = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=rooftop_scene))
        res_d = est_daily["resolution"]
        self.assertIn("【晴汐体态与骨相定标】", res_d["shotText"])
        self.assertIn("【天台建筑硬模数反衬】", res_d["shotText"])
        self.assertIn("【手持书本相对体量】", res_d["shotText"])

        sent_requests: list[dict] = []

        def fake_submit(request, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                sent_requests.append(deepcopy(request))
            if request["kind"] == "judge":
                verdict = {
                    "scores": {"A": 92},
                    "reasons": {"A": "视平线与天台护栏尺度准确，松弛斜倚自然。"},
                    "rejectAll": False,
                    "checks": {"A": {"required": "pass", "optional": "pass"}},
                }
                return {"text": json.dumps(verdict, ensure_ascii=False)}
            if request["kind"] in ("text", "vision_text"):
                return {"text": "桃子双脚向步道内侧前移30cm呈10度自然斜倚护栏，躯干朝晴汐微转30度。"}
            raw = _png_bytes("skyblue")
            return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

        with patch.object(transport, "submit", fake_submit):
            job = self._wait_job(app.preview(dict(
                flow=doc["id"],
                rev=doc["rev"],
                sceneBody=rooftop_scene,
                approval=est_daily["approval"],
                acceptCost="count",
                acceptOutput="variable",
            )))
            self.assertEqual(job["state"], "delivered")

        judge_prompts = [r["prompt"] for r in sent_requests if r.get("kind") == "judge"]
        self.assertEqual(len(judge_prompts), 3)
        # Seat 1 gets daily EL & architectural check; Seat 3 gets per-character proportion check
        self.assertIn("【本幕机位核验 · 日常平视基准】", judge_prompts[0])
        self.assertNotIn("【本幕机位核验 · 日常平视基准】", judge_prompts[1])
        self.assertIn("【本幕角色体态核验】", judge_prompts[2])

        # 3. Limb-insert close-up scene -> auto-switches to limb_insert and injects full-panel face/ratio exemption!
        limb_scene = deepcopy(rooftop_scene)
        limb_scene["request"] = "手部特写局部切镜，不露脸，只拍两人交接笔记本边缘与薄荷叶书签的指尖停顿。"
        sent_requests.clear()
        with patch.object(transport, "submit", fake_submit):
            est_limb = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=limb_scene))
            self.assertEqual(est_limb["resolution"]["acgLayout"]["preset"], "limb_insert")
            self.assertNotIn("【桃子体态与骨相定标】", est_limb["resolution"]["shotText"])
            job2 = self._wait_job(app.preview(dict(
                flow=doc["id"],
                rev=doc["rev"],
                sceneBody=limb_scene,
                approval=est_limb["approval"],
                acceptCost="count",
                acceptOutput="variable",
            )))
            self.assertEqual(job2["state"], "delivered")

        limb_judge_prompts = [r["prompt"] for r in sent_requests if r.get("kind") == "judge"]
        self.assertEqual(len(limb_judge_prompts), 3)
        for jp in limb_judge_prompts:
            self.assertIn("【本幕机位豁免 · 局部肢体特写】", jp)

    def test_2_snapshot_v2_emerged_resident_fallback_spec(self):
        snap_body = {
            "schema": "visual-snapshot/2",
            "workflow": "lca-scene",
            "snapshot": {
                "format": "visual-snapshot/2",
                "snapshot_id": "snap_acg_emerged_01",
                "distribution": "atelier_rc1_eligible",
                "scope": {"world": "demo", "branch": "main", "epoch": 1},
                "moment": {
                    "event": "evt_meet",
                    "step": 1,
                    "day": 5,
                    "local_time": "15:20",
                    "history_revision": 1,
                },
                "scene": {"id": "sc_lib", "revision": 1, "place": "library", "daypart": "day"},
                "view": {"mode": "third_person", "intent": "event"},
                "request": "图书馆高书架过道边，桃子与新认识的高个子学长陆川讨论借阅目录。",
                "entities": [
                    {"id": "library", "role": "place", "archetype": "library", "name": "图书馆", "state": 1, "visible": True},
                    {"id": "taozi", "role": "person", "archetype": "student", "name": "桃子", "state": 1, "visible": True},
                    {
                        "id": "resident_9",
                        "role": "person",
                        "archetype": "student",
                        "name": "陆川",
                        "state": 1,
                        "visible": True,
                        "standingHeightCm": 183,
                        "visualIdentityAnchor": {
                            "facialBoneAndFeatures": {
                                "jawDescription": "干净利落的长方微圆青年下颌线",
                                "browEyeDescription": "平直温和深棕眉眼",
                                "skinAndLocalMark": "清爽白净肤色",
                                "hairFunctionalReason": "利落微蓬黑色短碎发",
                            },
                            "somaticAndPose": {
                                "standingHeightCm": 183,
                                "buildDescription": "183cm 高挑清瘦男大学生宽平肩体态",
                                "staticWeightBias": "重心沉稳落在左脚",
                                "handHabit": "单手自然扶书脊",
                            },
                            "layeredAttireAndValueBlock": {
                                "outerLayer": "浅灰宽松针织开衫",
                                "midOrBaseLayer": "纯白棉质圆领T恤",
                                "footwearAndLower": "深炭灰直筒长裤与白帆布鞋",
                                "luminanceDescription": "中高明度灰白清爽层次",
                            },
                        },
                    },
                ],
                "facts": [],
                "shot": {
                    "must_show": ["taozi", "resident_9"],
                    "must_not_show": [],
                    "may_occlude": [],
                    "performance": [],
                    "artistic_freedom": [],
                },
            },
        }
        res = self.app.resolve_preview(dict(
            body=snap_body,
            config={
                "missingActor": "describe",
                "missingPlace": "omit",
                "cameraPreset": "auto",
                "projectVisualSpec": True,
            },
        ))
        self.assertIsNone(res["blockingFault"])
        self.assertEqual(res["acgLayout"]["preset"], "neutral_slice_of_life")
        self.assertIn("【桃子体态与骨相定标】", res["shotText"])
        self.assertIn("【陆川体态与外观定标】", res["shotText"])
        self.assertIn("183cm 高挑清瘦男大学生宽平肩体态", res["shotText"])


if __name__ == "__main__":
    unittest.main()
