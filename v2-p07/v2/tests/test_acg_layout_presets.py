"""Unit and offline Studio integration tests for the 4-layer ACG layout architecture,
CameraPresets, Entity visualSpec, AssetBinding assetPrompt/judgeNote, topology guard,
bypassOnAcgFaceSkip, and zero-code modular node switches.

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
    def test_layer1_and_layer2_strict_decontamination(self):
        # Layer 1 built-in presets must contain zero hardcoded character names, heights, or specific outfits
        for key, preset in acg_layout.CAMERA_PRESETS.items():
            for forbidden in ("桃子", "晴汐", "161cm", "155cm", "水手服", "斗篷", "百褶"):
                self.assertNotIn(forbidden, preset["drawPrompt"], f"{key} drawPrompt leaked {forbidden}")
                self.assertNotIn(forbidden, preset["judgePatch"], f"{key} judgePatch leaked {forbidden}")

        # Layer 2 character visualSpec seed presets must be strictly outfit-independent
        for actor_key in ("taozi", "qingxi"):
            spec = acg_layout.canonical_visual_spec(actor_key, "character")
            blob = f"{spec.get('bodyPrompt', '')} {spec.get('judgePrompt', '')}"
            for outfit_tok in ("水手服", "斗篷", "百褶", "短裙", "长裙", "乐福鞋", "搭扣鞋", "蝴蝶结", "发夹"):
                self.assertNotIn(outfit_tok, blob, f"Layer-2 {actor_key} leaked outfit token {outfit_tok}")

        # Layer 3 Qingxi summer asset preset preserves cropped sailor top & low-mid skirt waist anchor
        qx_summer = acg_layout.canonical_asset_prompt("qingxi_summer")
        self.assertIn("短款微露腰", qx_summer["assetPrompt"])
        self.assertIn("肚脐下方自然中低腰", qx_summer["assetPrompt"])
        self.assertNotIn("遮住高腰连接处", qx_summer["assetPrompt"])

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

    def test_dynamic_el_and_modular_escape_hatches(self):
        # Legacy zero-intrusion when everything is off
        self.assertIsNone(
            acg_layout.compile_acg_layout(
                request_text="任意普通镜头",
                camera_mode="off",
                project_visual_spec=False,
                project_asset_prompt=False,
                topology_guard="auto",
            )
        )

        # Dynamic EL adapts to tall cast [183, 161] without hardcoding 161/155
        tall_cast = [
            {"slot": "character:senpai", "entity": {"id": "e1", "kind": "character", "name": "学长",
                                                    "allowPublicDesc": True, "visualSpec": {"heightCm": 183}}},
            {"slot": "character:taozi", "entity": {"id": "e2", "kind": "character", "name": "桃子",
                                                   "allowPublicDesc": True, "visualSpec": {"heightCm": 161}}},
        ]
        res_tall = acg_layout.compile_acg_layout(
            request_text="图书馆过道交谈",
            camera_mode="auto",
            project_visual_spec=True,
            topology_guard="auto",
            visible_char_slots=tall_cast,
        )
        self.assertEqual(res_tall["preset"], "neutral_slice_of_life")
        self.assertAlmostEqual(res_tall["geometry"]["heightCm"], 184.0, places=1)
        joined = "\n".join(res_tall["drawLines"])
        self.assertIn("184cm", joined)
        self.assertIn("183cm", joined)
        self.assertIn("161cm", joined)
        self.assertIn("通用物理拓扑与连通铁律", joined)
        # Seat-1 rubric must forbid pixel-caliper required:fail rejection on normal indoor 70-85% framing
        self.assertIn("严禁拿像素卡尺", res_tall["seatRubricPatches"]["seat1"])

        # Surreal / custom flow can disable topologyGuard and inject cameraOverride with zero code edits
        res_surreal = acg_layout.compile_acg_layout(
            request_text="梦境悬浮书页与浮空岛",
            camera_mode="off",
            topology_guard="off",
            camera_override="自定义无重力梦境漂浮广角镜头，允许书页自由环绕悬浮。",
        )
        self.assertFalse(res_surreal["topologyGuard"])
        self.assertIn("自定义无重力梦境漂浮广角镜头", "\n".join(res_surreal["drawLines"]))
        self.assertNotIn("通用物理拓扑", "\n".join(res_surreal["drawLines"]))
        self.assertNotIn("seat1", res_surreal["seatRubricPatches"])
        # The template shares this instruction in both guard modes; it must not re-add a ban.
        self.assertNotIn("悬空飞页", acg_layout.DIRECTOR_SYSTEM_COPY)
        self.assertNotIn("纸页连续装订", acg_layout.DIRECTOR_SYSTEM_COPY)
        self.assertIn("遵守上游题面明确提供的物理拓扑约束", acg_layout.DIRECTOR_SYSTEM_COPY)

    def test_tilted_pinhole_geometry_places_el_above_petite_crowns(self):
        doc = scenelab.sample("roof")
        g_flat = scenelab.geometry(doc, "stand", "C", width=1536, height=1024)
        self.assertNotIn("pitch", g_flat["camera"])
        self.assertNotIn("horizonPx", g_flat["camera"])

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

        self.assertGreater(taozi["headPx"][1], horizon_y - 2.0)
        self.assertGreater(qingxi["headPx"][1], horizon_y + 15.0)
        taozi_occ = (taozi["footPx"][1] - taozi["headPx"][1]) / 1024.0
        self.assertTrue(0.50 <= taozi_occ <= 0.65, taozi_occ)
        self.assertGreater(taozi["headPx"][1] / 1024.0, 0.25)

        compiled = scenelab.compile_scene(tilted_doc, "lean", "C", width=1536, height=1024)
        self.assertIn("俯仰角", compiled["director"])

    def test_cli_asset_prompt_and_preset_resolution(self):
        from types import SimpleNamespace
        from atelier2 import semantic_cli

        parsed = semantic_cli._resolve_cli_asset_fields(
            SimpleNamespace(asset_preset="qingxi_summer", asset_prompt=None, asset_prompt_file=None, judge_note=None)
        )
        self.assertIn("短款微露腰", parsed["assetPrompt"])
        self.assertIn("judgeNote", parsed)

        overridden = semantic_cli._resolve_cli_asset_fields(
            SimpleNamespace(
                asset_preset="taozi_outing",
                asset_prompt="自定义覆盖剪裁说明",
                asset_prompt_file=None,
                judge_note="自定义评委核验",
            )
        )
        self.assertEqual(overridden["assetPrompt"], "自定义覆盖剪裁说明")
        self.assertEqual(overridden["judgeNote"], "自定义评委核验")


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

    def test_1_four_layer_isolation_outfit_switch_demotion_and_refine_bypass(self):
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

        # Layer 2: Register outfit-independent entity visualSpecs (Qingxi starts allowPublicDesc=False)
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

        # Layer 3: Bind distinct outfits with per-image assetPrompt & judgeNote
        mat_tz_out = app.providers.import_material(dict(
            label="桃子外出正面", purpose="body", data=base64.b64encode(_png_bytes("pink")).decode(),
        ))
        mat_tz_home = app.providers.import_material(dict(
            label="桃子居家正面", purpose="body", data=base64.b64encode(_png_bytes("gold")).decode(),
        ))
        mat_qx_sum = app.providers.import_material(dict(
            label="晴汐夏装正面", purpose="body", data=base64.b64encode(_png_bytes("navy")).decode(),
        ))
        b_tz_out = app.semantic.save_binding(dict(
            id="bind_tz_outing_1",
            entity_id=taozi["id"],
            material_id=mat_tz_out["id"],
            material_version=mat_tz_out["version"],
            purpose="body",
            status="default",
            variant="outing",
            **acg_layout.canonical_asset_prompt("taozi_outing"),
        ))
        app.semantic.save_binding(dict(
            id="bind_tz_home_1",
            entity_id=taozi["id"],
            material_id=mat_tz_home["id"],
            material_version=mat_tz_home["version"],
            purpose="body",
            status="adopted",
            variant="home",
            **acg_layout.canonical_asset_prompt("taozi_home"),
        ))
        app.semantic.save_binding(dict(
            id="bind_qx_summer_1",
            entity_id=qingxi["id"],
            material_id=mat_qx_sum["id"],
            material_version=mat_qx_sum["version"],
            purpose="body",
            status="default",
            variant="summer",
            **acg_layout.canonical_asset_prompt("qingxi_summer"),
        ))

        # Verify demotion preserves assetPrompt & judgeNote on previous default binding
        mat_tz_out2 = app.providers.import_material(dict(
            label="桃子外出新版", purpose="body", data=base64.b64encode(_png_bytes("plum")).decode(),
        ))
        app.semantic.save_binding(dict(
            id="bind_tz_outing_2",
            entity_id=taozi["id"],
            material_id=mat_tz_out2["id"],
            material_version=mat_tz_out2["version"],
            purpose="body",
            status="default",
            variant="outing",
            **acg_layout.canonical_asset_prompt("taozi_outing"),
        ))
        with app.db.tx(False) as tx:
            from atelier2 import semantics as sem_mod
            demoted = sem_mod.get_binding(app.db, tx, b_tz_out["id"])
        self.assertEqual(demoted["status"], "adopted")
        self.assertIn("齐肘深藏青短斗篷", demoted["assetPrompt"])
        self.assertIn("左耳侧黑色双垂带蝴蝶结", demoted["judgeNote"])

        # Build scene-reviewed-studio flow (auto camera + topologyGuard + visualSpec + assetPrompt + bypassOnAcgFaceSkip)
        flow = app.db.new(dict(name="ACG四层受审天台流", template="scene-reviewed-studio"))
        for node in flow["graph"]["nodes"]:
            if node["id"] == "compose":
                self.assertEqual(node["data"]["cameraPreset"], "auto")
                self.assertEqual(node["data"]["topologyGuard"], "auto")
                self.assertTrue(node["data"]["projectVisualSpec"])
                self.assertTrue(node["data"]["projectAssetPrompt"])
            elif node["id"] == "director":
                self.assertIn("双脚向内侧步道前移 25～35cm", node["data"]["instruction"])
                self.assertIn("严禁擅自更改上游既定的画幅横竖比例", node["data"]["instruction"])
                node["data"]["model"] = m_text_id
            elif node["id"] in {"draft_paint", "refine_paint", "fallback_draft", "fallback_refine"}:
                if node["id"] in {"refine_paint", "fallback_refine"}:
                    self.assertTrue(node["data"]["bypassOnAcgFaceSkip"])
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

        # 1. Privacy gate blocks BOTH Layer-2 visualSpec AND Layer-3 assetPrompt when allowPublicDesc=False
        est_blocked = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=rooftop_scene))
        res_b = est_blocked["resolution"]
        self.assertEqual(res_b["acgLayout"]["preset"], "neutral_slice_of_life")
        self.assertIn("【第2层 · 桃子固有体格与骨相】", res_b["shotText"])
        self.assertIn("齐肘深藏青短斗篷", res_b["shotText"])
        self.assertNotIn("【第2层 · 晴汐固有体格与骨相】", res_b["shotText"])
        self.assertNotIn("短款微露腰", res_b["shotText"])
        self.assertTrue(any(item["kind"] == "visualSpec_blocked" and item["entity_id"] == qingxi["id"]
                            for item in res_b["localOnly"]))
        self.assertTrue(any(item["kind"] == "assetPrompt_blocked" and item["entity_id"] == qingxi["id"]
                            for item in res_b["localOnly"]))

        # 2. Enable allowPublicDesc -> Layer 1 dynamic EL + topology + Layer 2 naked specs + Layer 3 hit bindings
        qingxi = app.semantic.save_entity(dict(id=qingxi["id"], rev=qingxi["rev"], allowPublicDesc=True))
        est_daily = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=rooftop_scene))
        res_d = est_daily["resolution"]
        self.assertIn("162cm", res_d["shotText"])
        self.assertIn("【第1层 · 通用物理拓扑与连通铁律】", res_d["shotText"])
        self.assertIn("【第2层 · 晴汐固有体格与骨相】", res_d["shotText"])
        self.assertIn("【第2层 · 教学楼天台空间与建筑硬模数】", res_d["shotText"])
        self.assertIn("【第3层 · 晴汐(summer)参考图造型锚定】", res_d["shotText"])
        self.assertIn("短款微露腰泡泡袖水手服原剪裁", res_d["shotText"])
        self.assertIn("肚脐下方自然中低腰", res_d["shotText"])
        self.assertIn("齐肘深藏青短斗篷", res_d["shotText"])
        self.assertNotIn("鹅黄色针织开衫", res_d["shotText"])

        # 3. Outfit switch ("图在词在，图换词换"): switching Taozi to 'home' replaces outing prompt with home prompt!
        home_scene = deepcopy(rooftop_scene)
        home_scene["characters"][0]["outfit"] = "home"
        est_home = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=home_scene))
        res_h = est_home["resolution"]
        self.assertIn("鹅黄色针织开衫", res_h["shotText"])
        self.assertNotIn("齐肘深藏青短斗篷", res_h["shotText"])
        self.assertIn("鹅黄针织开衫", res_h["acgLayout"]["seatRubricPatches"]["seat2"])
        self.assertNotIn("深藏青齐肘短斗篷", res_h["acgLayout"]["seatRubricPatches"]["seat2"])

        sent_requests: list[dict] = []

        def fake_submit(request, key, *, before_send, final_gate, **kw):
            before_send()
            with final_gate():
                sent_requests.append(deepcopy(request))
            if request["kind"] == "judge":
                verdict = {
                    "scores": {"A": 92},
                    "reasons": {"A": "视平线、物理拓扑、短款原剪裁与护栏尺度准确。"},
                    "rejectAll": False,
                    "checks": {"A": {"required": "pass", "optional": "pass"}},
                }
                return {"text": json.dumps(verdict, ensure_ascii=False)}
            if request["kind"] in ("text", "vision_text"):
                return {"text": "桃子双脚向步道内侧前移30cm呈10度自然斜倚护栏，躯干朝晴汐微转30度。"}
            raw = _png_bytes("skyblue")
            return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

        # Normal daily scene runs BOTH draft_paint and refine_paint (2 image calls) + 3 judge seats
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

        daily_img_calls = [r for r in sent_requests if r.get("kind") in ("image", "edit")]
        self.assertEqual(len(daily_img_calls), 2)
        judge_prompts = [r["prompt"] for r in sent_requests if r.get("kind") == "judge"]
        self.assertEqual(len(judge_prompts), 3)
        self.assertIn("【本幕机位核验 · 日常平视基准】", judge_prompts[0])
        self.assertIn("【永不豁免 · 通用物理拓扑红线】", judge_prompts[0])
        self.assertIn("【本幕参考图服设与防走样核验】", judge_prompts[1])
        self.assertIn("短款微露腰", judge_prompts[1])
        self.assertIn("【本幕角色固有体格核验】", judge_prompts[2])
        self.assertIn("【永不豁免 · 通用物理拓扑红线】", judge_prompts[2])

        # 4. Limb-insert close-up:
        #    - omits Layer-2 full-body ratio
        #    - KEEPS Layer-3 hit-binding cuffs/clothing anchors
        #    - KEEPS never-exempted Layer-1 topology redline (catches torn/floating pages!)
        #    - BYPASSES refine_paint at ZERO image cost (only 1 image call total!)
        limb_scene = deepcopy(rooftop_scene)
        limb_scene["request"] = "手部特写局部切镜，不露脸，只拍两人交接笔记本边缘与薄荷叶书签的指尖停顿。"
        sent_requests.clear()
        est_limb = app.estimate(dict(flow=doc["id"], rev=doc["rev"], sceneBody=limb_scene))
        self.assertEqual(est_limb["resolution"]["acgLayout"]["preset"], "limb_insert")
        self.assertTrue(est_limb["resolution"]["acgLayout"]["bypassFaceRefine"])
        self.assertIn("refine_paint", est_limb["skipped"])
        self.assertNotIn("【第2层 · 桃子固有体格与骨相】", est_limb["resolution"]["shotText"])
        self.assertIn("入镜局部造型锚定", est_limb["resolution"]["shotText"])
        self.assertIn("【第1层 · 通用物理拓扑与连通铁律】", est_limb["resolution"]["shotText"])
        self.assertIn("【永不豁免 · 通用物理拓扑红线】", est_limb["resolution"]["acgLayout"]["seatRubricPatches"]["rejudge"])

        with patch.object(transport, "submit", fake_submit):
            job2 = self._wait_job(app.preview(dict(
                flow=doc["id"],
                rev=doc["rev"],
                sceneBody=limb_scene,
                approval=est_limb["approval"],
                acceptCost="count",
                acceptOutput="variable",
            )))
            self.assertEqual(job2["state"], "delivered")

        limb_img_calls = [r for r in sent_requests if r.get("kind") in ("image", "edit")]
        self.assertEqual(len(limb_img_calls), 1, "refine_paint must be bypassed with zero extra draw call!")
        refine_trace = next(n for n in job2["trace"] if n["id"] == "refine_paint")
        self.assertTrue(refine_trace["detail"].get("bypassed"))
        self.assertEqual(refine_trace["detail"].get("reason"), "acg_bypass_face_refine")

        limb_judge_prompts = [r["prompt"] for r in sent_requests if r.get("kind") == "judge"]
        self.assertEqual(len(limb_judge_prompts), 3)
        for jp in limb_judge_prompts:
            self.assertIn("【本幕机位豁免 · 局部肢体特写】", jp)
        self.assertIn("【永不豁免 · 通用物理拓扑红线】", limb_judge_prompts[0])
        self.assertIn("【永不豁免 · 通用物理拓扑红线】", limb_judge_prompts[2])

        # 5. Modular VisionJudge switch: applyAcgPatches=False disables ACG rubric patches cleanly
        g_no_patch = deepcopy(doc["graph"])
        for node in g_no_patch["nodes"]:
            if node["id"] == "jury":
                node["data"]["applyAcgPatches"] = False
        doc2 = app.db.save(dict(flow=doc["id"], rev=doc["rev"], name=doc["name"], graph=g_no_patch))
        est_np = app.estimate(dict(flow=doc2["id"], rev=doc2["rev"], sceneBody=limb_scene))
        sent_requests.clear()
        with patch.object(transport, "submit", fake_submit):
            job3 = self._wait_job(app.preview(dict(
                flow=doc2["id"],
                rev=doc2["rev"],
                sceneBody=limb_scene,
                approval=est_np["approval"],
                acceptCost="count",
                acceptOutput="variable",
            )))
            self.assertEqual(job3["state"], "delivered")
        np_judges = [r["prompt"] for r in sent_requests if r.get("kind") == "judge"]
        for jp in np_judges:
            self.assertNotIn("【本幕机位豁免 · 局部肢体特写】", jp)
            self.assertNotIn("【永不豁免 · 通用物理拓扑红线】", jp)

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
        # Without adaptive slots, Taozi only has purpose='body' refs -> no ref hit -> Layer-3 outfit prompt stays absent!
        res_no_ref = self.app.resolve_preview(dict(
            body=snap_body,
            config={
                "missingActor": "describe",
                "missingPlace": "omit",
                "cameraPreset": "auto",
                "projectVisualSpec": True,
                "projectAssetPrompt": True,
            },
        ))
        self.assertIsNone(res_no_ref["blockingFault"])
        self.assertNotIn("齐肘深藏青短斗篷", res_no_ref["shotText"])

        # With adaptive slots, Taozi's outing body ref hits -> Layer-3 outing prompt projects alongside 184cm dynamic EL!
        res = self.app.resolve_preview(dict(
            body=snap_body,
            config={
                "characterSlots": "adaptive",
                "missingActor": "describe",
                "missingPlace": "omit",
                "cameraPreset": "auto",
                "projectVisualSpec": True,
                "projectAssetPrompt": True,
            },
        ))
        self.assertIsNone(res["blockingFault"])
        self.assertEqual(res["acgLayout"]["preset"], "neutral_slice_of_life")
        # Dynamic EL adapts to tallest present character (183cm emerged resident -> ~184cm camera!)
        self.assertAlmostEqual(res["acgLayout"]["geometry"]["heightCm"], 184.0, places=1)
        self.assertIn("【第2层 · 桃子固有体格与骨相】", res["shotText"])
        self.assertIn("【第2层 · 陆川即时外观与体格定标】", res["shotText"])
        self.assertIn("183cm 高挑清瘦男大学生宽平肩体态", res["shotText"])
        self.assertIn("齐肘深藏青短斗篷", res["shotText"])

    def test_3_publish_plan_tolerates_legacy_release_missing_new_catalog_fields(self):
        """Regression: /api/plan comparing against a pre-ACG release bundle must not KeyError on new node fields."""
        app = self.app
        # Create and publish an offline scene-local flow, then strip new catalog keys from the stored V1 bundle
        flow = app.db.new(dict(name="跨版本发布兼容流", template="scene-local"))
        for n in flow["graph"]["nodes"]:
            if n["id"] == "retrieve":
                n["data"]["characterSlots"] = "adaptive"
        doc = app.db.save(dict(flow=flow["id"], rev=flow["rev"], name=flow["name"], graph=flow["graph"]))
        p1 = app.plan(dict(flow=doc["id"], rev=doc["rev"]))
        app.publish(dict(flow=doc["id"], rev=doc["rev"], epoch=p1["epoch"], approval=p1["approval"]))

        # Simulate a legacy release bundle recorded before cameraPreset/topologyGuard/projectAssetPrompt existed
        orig_route = app.db.route
        route_info, old_rel = orig_route()
        legacy_rel = deepcopy(old_rel)
        for n in legacy_rel["bundle"]["graph"]["nodes"]:
            if n["id"] == "compose":
                for k in ("cameraPreset", "topologyGuard", "projectVisualSpec", "projectAssetPrompt", "cameraOverride"):
                    n["data"].pop(k, None)

        g2 = deepcopy(doc["graph"])
        for n in g2["nodes"]:
            if n["id"] == "compose":
                n["data"].update(cameraPreset="auto", topologyGuard="auto", projectVisualSpec=True, projectAssetPrompt=True)
        doc2 = app.db.save(dict(flow=doc["id"], rev=doc["rev"], name=doc["name"], graph=g2))

        with patch.object(app.db, "route", return_value=(route_info, legacy_rel)):
            plan2 = app.plan(dict(flow=doc2["id"], rev=doc2["rev"]))
        changed_keys = {p["key"] for p in plan2["parameters"] if p["id"] == "compose"}
        self.assertIn("cameraPreset", changed_keys)
        self.assertIn("projectAssetPrompt", changed_keys)


if __name__ == "__main__":
    unittest.main()
