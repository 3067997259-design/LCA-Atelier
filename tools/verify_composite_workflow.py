"""End-to-end offline loopback verification for Atelier composite workflows:
- Built-in `scene-relay-jury` template:
    Director LLM (readDownstream across 2 stages)
    -> Stage 1 OpenAI `gpt-image-2.6` draft
    -> Stage 2 Google `gemini-nano-banana-3` refine (`useDraft=True`, `draft-first` + semantic refs)
    -> Elastic `Pair(count=1)` & `Pair(count=3)`
    -> `BlindAnonymize`
    -> Split-role 2-seat `VisionJudge` (`usePrompt=True`, `useRefs=True`, `refsSeats='seat2_plus'`, `maxSide=1024`,
       Seat 1 0-ref physics rubric + markdown-fenced JSON, Seat 2 downscaled ref identity rubric2)
    -> `VisionAggregate(rule='floor', threshold=70)`:
       * Pass case delivers full-resolution 2496x1664 original PNG (not 1024px judge thumbnail)
       * Short-board veto case (Seat 1=45, Seat 2=92 -> floor=45 < 70) cleanly transitions to `rejected`
- Cross-connection material revocation guard on `useDraft` / `VisionJudge(useRefs)`.
Zero internet access, zero real supplier calls.
"""
from __future__ import annotations

import base64
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK = ROOT / "runs/library-round2-reference/Library-Round2"
FIXTURE = ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
PEER_SCRIPT = ROOT / "runs/20261217T143514Z-atelier-v2-p06-m31a/tests/p06_peer.py"
sys.path.insert(0, str(PRODUCT))

from PIL import Image
from atelier2 import capabilities, common, graph, identity, studio
import render


def _host_python() -> str:
    cand = Path(r"C:\Users\86130\AppData\Local\Microsoft\WindowsApps\python.exe")
    return str(cand) if cand.is_file() else sys.executable


def _make_rgb_png(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    im = Image.new("RGB", size, color)
    for x in range(min(32, size[0])):
        for y in range(min(32, size[1])):
            im.putpixel((x, y), ((color[0] + x * 3) % 256, (color[1] + y * 5) % 256, color[2]))
    buf = BytesIO()
    im.save(buf, "PNG", compress_level=4)
    return buf.getvalue()


class LoopbackPeer:
    def __init__(self, work: Path):
        self.work = work
        self.key = "lab-" + "22334455" * 4
        self._proc = None
        self.info = None

    def __enter__(self):
        self.work.mkdir(parents=True, exist_ok=True)
        pki = self.work / "pki"
        info_file = self.work / "info.json"
        self._proc = subprocess.Popen(
            [_host_python(), "-B", "-X", "utf8", str(PEER_SCRIPT), "--pki-dir", str(pki), "--info-file", str(info_file)],
            cwd=self.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if info_file.is_file():
                try:
                    self.info = json.loads(info_file.read_text("utf8"))
                    break
                except Exception:
                    pass
            time.sleep(0.1)
        if not self.info:
            raise RuntimeError("p06_peer.py failed to start")
        return self

    def __exit__(self, *exc):
        try:
            if self.info:
                self._ctl("POST", "/stop", {})
        except Exception:
            pass
        if self._proc:
            try:
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()

    def _ctl(self, method: str, path: str, body: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.info["ctrlPort"], timeout=5)
        try:
            raw = json.dumps(body).encode("utf8") if body is not None else None
            hdrs = {"Content-Type": "application/json"} if raw is not None else {}
            conn.request(method, path, body=raw, headers=hdrs)
            resp = conn.getresponse()
            return json.loads(resp.read().decode("utf8"))
        finally:
            conn.close()

    def rows(self) -> list[dict]:
        return self._ctl("GET", "/")["records"]

    def push_scripts(self, items: list[dict]) -> None:
        self._ctl("POST", "/script", {"responses": items})


def wait_run(app, run_id: str, *, public: bool = False, timeout: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = app.status(run_id, public=public)
        if not st["pending"]:
            return st
        time.sleep(0.05)
    raise RuntimeError(f"Timeout waiting for run {run_id}")


def gemini_image_reply(png_bytes: bytes, req_id: str) -> dict:
    return {
        "status": 200,
        "body": {
            "responseId": req_id,
            "candidates": [{
                "finishReason": "STOP",
                "content": {"role": "model", "parts": [
                    {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_bytes).decode("ascii")}}
                ]},
            }],
            "usageMetadata": {"totalTokenCount": 512},
        },
    }


def openai_image_reply(png_bytes: bytes) -> dict:
    return {
        "status": 200,
        "body": {
            "created": 1767580000,
            "data": [{"b64_json": base64.b64encode(png_bytes).decode("ascii")}],
        },
    }


def gemini_text_reply(text_out: str, req_id: str) -> dict:
    return {
        "status": 200,
        "body": {
            "responseId": req_id,
            "candidates": [{
                "finishReason": "STOP",
                "content": {"role": "model", "parts": [{"text": text_out}]},
            }],
            "usageMetadata": {"totalTokenCount": 95},
        },
    }


def main() -> None:
    orders = json.loads(FIXTURE.read_text("utf8"))["orders"]
    aisle_no_target = {k: v for k, v in orders["aisle"].items() if k != "target"}

    with tempfile.TemporaryDirectory(prefix="r3-composite-", dir=INSTALL / ".local") as tmp_raw:
        tmp = Path(tmp_raw)
        with LoopbackPeer(tmp / "peer") as peer:
            base_g = f"https://127.0.0.1:{peer.info['peerPort']}/v1beta"
            base_o = f"https://127.0.0.1:{peer.info['peerPort']}/v1"
            ca_file = Path(peer.info["caPem"])

            home = tmp / "ws"
            home.mkdir()
            common.mark_edition(home)
            os.environ["ATELIER_V2_HOME"] = str(home)
            os.environ["ATELIER_TEST_CA"] = str(ca_file)
            os.environ.pop("ATELIER_TEST_SLOW_MS", None)

            try:
                with identity.Exclusive(home), closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
                    # 1. Import Qingxi & Library Close + Taozi
                    mats = {}
                    for key, who, kind, purpose, variant, label, fname in (
                        ("qingxi_summer", "qingxi", "character", "actor", "summer", "晴汐", "qingxi-summer.png"),
                        ("library_close", "library", "place", "close", "", "图书馆", "library-close.png"),
                        ("taozi_v2", "taozi", "character", "actor", "", "桃子", "taozi-v2.webp"),
                    ):
                        raw = (PACK / "references" / fname).read_bytes()
                        m = app.providers.import_material({
                            "id": key, "label": f"private_{fname}", "purpose": purpose,
                            "data": base64.b64encode(raw).decode("ascii"),
                        })
                        mats[key] = m
                        eid = f"ent_{who}"
                        if who != "library" or eid not in {e["id"] for e in app.semantic.overview()["entities"]}:
                            app.semantic.save_entity({
                                "id": eid, "kind": kind, "name": label, "world_id": "demo",
                                "publicDesc": f"{label}固定外观约束", "allowPublicDesc": True,
                                "externalMappings": [{"externalId": who, "branchId": "main"}],
                            })
                        app.semantic.save_binding({
                            "id": f"bind_{key}", "entity_id": eid, "material_id": m["id"],
                            "material_version": m["version"], "purpose": purpose, "variant": variant, "status": "default",
                        })

                    # 2. Configure heterogeneous Google + OpenAI connections, models, permissions & judge_permission
                    conn_g = app.providers.change({
                        "kind": "connection", "name": "GoogleLoop", "protocol": capabilities.GOOGLE,
                        "base": base_g, "key": peer.key, "enabled": True,
                    })
                    conn_o = app.providers.change({
                        "kind": "connection", "name": "OpenAILoop", "protocol": capabilities.OPENAI,
                        "base": base_o, "key": peer.key, "enabled": True,
                    })
                    g_sync = app.providers.sync_models({
                        "connection": conn_g["id"],
                        "models": [
                            {"modelId": "gemini-4-neon", "name": "Neon", "capability": "text"},
                            {"modelId": "gemini-4-carbon", "name": "Carbon", "capability": "text"},
                            {"modelId": "gemini-nano-banana-3", "name": "Nano3", "capability": "image", "max_refs": 6},
                        ],
                    })["models"]
                    o_sync = app.providers.sync_models({
                        "connection": conn_o["id"],
                        "models": [
                            {"modelId": "gpt-image-2.6-sunburst", "name": "Sunburst", "capability": "image", "max_refs": 6},
                        ],
                    })["models"]
                    m_neon = next(m for m in g_sync if m["modelId"] == "gemini-4-neon")
                    m_carbon = next(m for m in g_sync if m["modelId"] == "gemini-4-carbon")
                    m_nano = next(m for m in g_sync if m["modelId"] == "gemini-nano-banana-3")
                    m_gpt_img = next(m for m in o_sync if m["modelId"] == "gpt-image-2.6-sunburst")

                    for cid in (conn_g["id"], conn_o["id"]):
                        for key, m in mats.items():
                            app.providers.change({
                                "kind": "permission", "connection": cid,
                                "material": key, "version": m["version"], "enabled": True,
                            })
                    app.providers.change({
                        "kind": "judge_permission", "connection": conn_g["id"],
                        "enabled": True, "allowCandidates": True, "allowReferences": True,
                    })

                    # 3. Create workflow from built-in `scene-relay-jury` template!
                    flow = app.db.new({"id": "relay_jury_01", "name": "异构接力与双席分审", "template": "scene-relay-jury"})
                    g = flow["graph"]
                    for n in g["nodes"]:
                        if n["id"] == "director":
                            n["data"].update(model=m_neon["id"], readDownstream=True)
                        elif n["id"] == "draft_paint":
                            n["data"].update(model=m_gpt_img["id"], quality="high")
                        elif n["id"] == "refine_paint":
                            n["data"].update(model=m_nano["id"], aspect_ratio="3:2", image_size="2K")
                        elif n["id"] == "jury":
                            n["data"].update(model=m_neon["id"], model2=m_carbon["id"])
                    flow = app.db.save({"flow": flow["id"], "rev": flow["rev"], "graph": g, "name": flow["name"]})

                    # 4. Estimate preflight (0 wire calls!)
                    est = app.estimate({"flow": flow["id"], "rev": flow["rev"], "sceneBody": aisle_no_target})
                    assert est["count"] == 5 and est["images"] == 2, f"Expected 5 actions & 2 images, got {est}"
                    refine_act = next(a for a in est["actions"] if a["node"] == "refine_paint")
                    assert refine_act["referenceLabels"] == [
                        "参考图 1（构图底稿）", "参考图 2（人物）", "参考图 3（局部）"
                    ], f"Unexpected refine labels: {refine_act['referenceLabels']}"
                    assert len(peer.rows()) == 0

                    # 5. Script trial run (Pass case: 2048x1365 draft -> 2496x1664 refine -> Seat 1=86 fenced JSON, Seat 2=91)
                    draft_raw_png = _make_rgb_png((2048, 1365), (70, 95, 130))
                    refine_raw_png = _make_rgb_png((2496, 1664), (185, 145, 95))
                    director_text = (
                        "斜向走廊视角，镜头位于书架过道内侧地面，晴汐双脚前脚掌实踩木地板踮起，左前额浅金发夹在远侧被遮挡；"
                        "参考图 2 对应晴汐，参考图 3 对应图书馆局部。"
                    )
                    peer.push_scripts([
                        gemini_text_reply(director_text, "dir-1"),
                        openai_image_reply(draft_raw_png),
                        gemini_image_reply(refine_raw_png, "ref-1"),
                        gemini_text_reply('```json\n{"scores":{"A":86},"reasons":{"A":"骨架与遮挡合格"},"rejectAll":false}\n```', "j1-1"),
                        gemini_text_reply('{"scores":{"A":91},"reasons":{"A":"五官与水手服一致"},"rejectAll":false}', "j2-1"),
                    ])

                    prev = app.preview({
                        "flow": flow["id"], "rev": flow["rev"], "sceneBody": aisle_no_target,
                        "approval": est["approval"], "acceptCost": "count", "acceptOutput": "variable",
                    })
                    prev_done = wait_run(app, prev["id"], public=False)
                    assert prev_done["state"] == "delivered", f"Trial failed: {prev_done}"
                    delivered_bytes = app.image(prev_done["id"], public=False)
                    with Image.open(BytesIO(delivered_bytes)) as out_im:
                        assert out_im.size == (2496, 1664), f"Expected full 2496x1664 delivery, got {out_im.size}"

                    wire = peer.rows()
                    assert len(wire) == 5, f"Expected 5 wire calls, got {len(wire)}"
                    # Wire 0: Director LLM (0 images, has ref order in prompt, has multi-stage downstream contract in system)
                    assert wire[0]["refSha256s"] == []
                    assert "参考图顺序：参考图 1（人物）= 晴汐；参考图 2（局部）= 图书馆" in wire[0]["prompt"]
                    assert "private_" not in wire[0]["prompt"]
                    assert "gpt-image-2.6-sunburst" in wire[0]["system"] and "gemini-nano-banana-3" in wire[0]["system"]
                    # Wire 1: Stage 1 OpenAI multipart edit (2 semantic refs)
                    assert wire[1]["protocolKind"] == "openai_multipart_edit"
                    assert wire[1]["refSha256s"] == [
                        mats["qingxi_summer"]["image"]["sha256"],
                        mats["library_close"]["image"]["sha256"],
                    ]
                    assert "【第一阶段：空间大体与自然肌理底稿】" in wire[1]["prompt"]
                    # Wire 2: Stage 2 Google Nano Banana edit (3 refs: Stage 1 normalized draft + 2 semantic refs!)
                    assert wire[2]["protocolKind"] == "gemini_generate_content" and wire[2]["isImageReq"]
                    assert len(wire[2]["refSha256s"]) == 3
                    assert wire[2]["refSha256s"][1:] == [
                        mats["qingxi_summer"]["image"]["sha256"],
                        mats["library_close"]["image"]["sha256"],
                    ]
                    assert wire[2]["refSha256s"][0] not in wire[2]["refSha256s"][1:]
                    assert "参考图 1（构图底稿）" in wire[2]["prompt"]
                    assert "【第二阶段：忠实锁脸与色彩统合精修】" in wire[2]["prompt"]
                    # Wire 3: Judge Seat 1 (Physics Gate — ONLY 1 downscaled candidate image, 0 reference images!)
                    assert wire[3]["isJudgeReq"] and len(wire[3]["refSha256s"]) == 1
                    assert "作为物理与空间骨架安检席" in wire[3]["prompt"]
                    assert "【本单画面与空间硬约束】" in wire[3]["prompt"] and director_text in wire[3]["prompt"]
                    assert "【对照参考图说明" not in wire[3]["prompt"]
                    assert wire[3]["bodyBytes"] < 600_000, f"Expected downscaled <=1024px judge payload, got {wire[3]['bodyBytes']}"
                    # Wire 4: Judge Seat 2 (Identity Seat — 1 downscaled candidate + 2 downscaled refs = 3 images!)
                    assert wire[4]["isJudgeReq"] and len(wire[4]["refSha256s"]) == 3
                    assert "作为角色身份与细节主审席" in wire[4]["prompt"]
                    assert "附图 2（人物）= 晴汐；附图 3（局部）= 图书馆" in wire[4]["prompt"]
                    assert "private_" not in wire[4]["prompt"]
                    assert wire[4]["bodyBytes"] < 2_000_000, f"Expected downscaled Seat 2 payload, got {wire[4]['bodyBytes']}"

                    # 6. Publish external release (cap=10 for 2 public orders) & test Short-Board Veto (`floor` rejection)!
                    scope = {
                        "worlds": ["demo"], "branches": ["main"],
                        "entityIds": ["ent_taozi", "ent_qingxi", "ent_library"],
                        "bindingIds": ["bind_taozi_v2", "bind_qingxi_summer", "bind_library_close"],
                    }
                    plan_args = {"flow": flow["id"], "rev": flow["rev"], "probeRun": prev_done["id"], "scopeApproval": scope}
                    plan = app.plan(plan_args)
                    assert plan["canPublish"] is True and plan["mode"] == "external"
                    app.publish({
                        **plan_args, "epoch": plan["epoch"], "approval": plan["approval"],
                        "grant": {"cap": 10, "parallel": 1, "hours": 1, "acceptCost": "count", "acceptOutput": "variable"},
                    })
                    target = app.capabilities()["target"]

                    # Public Order 1: Seat 1 gives 45 (floating outside railing!), Seat 2 gives 93 (pretty face) -> floor=45 < 70 -> REJECTED!
                    peer.push_scripts([
                        gemini_text_reply(director_text, "dir-2"),
                        openai_image_reply(draft_raw_png),
                        gemini_image_reply(refine_raw_png, "ref-2"),
                        gemini_text_reply('{"scores":{"A":45},"reasons":{"A":"人物悬空于栏杆外侧"},"rejectAll":false}', "j1-veto"),
                        gemini_text_reply('{"scores":{"A":93},"reasons":{"A":"面部还原很好"},"rejectAll":false}', "j2-high"),
                    ])
                    code, job_veto = app.render("r3-veto-order-01", dict(orders["aisle"], target=target))
                    assert code == 202
                    veto_done = wait_run(app, job_veto["id"], public=True)
                    assert veto_done["state"] == "rejected" and not veto_done["ready"], f"Expected floor veto rejection, got {veto_done}"

                    # Public Order 2: Both seats pass (84, 89 -> floor=84 >= 70) -> DELIVERED (public delivery <=3200px)!
                    peer.push_scripts([
                        gemini_text_reply(director_text, "dir-3"),
                        openai_image_reply(draft_raw_png),
                        gemini_image_reply(refine_raw_png, "ref-3"),
                        gemini_text_reply('{"scores":{"A":84},"reasons":{"A":"双脚实踩地板，透视自然"},"rejectAll":false}', "j1-ok"),
                        gemini_text_reply('{"scores":{"A":89},"reasons":{"A":"五官与水手服准确"},"rejectAll":false}', "j2-ok"),
                    ])
                    code, job_ok = app.render("r3-ok-order-02", dict(orders["aisle"], target=target))
                    assert code == 202
                    ok_done = wait_run(app, job_ok["id"], public=True)
                    assert ok_done["state"] == "delivered" and ok_done["ready"] is True
                    pub_png = app.image(job_ok["id"], public=True)
                    render.verify_png(ok_done, pub_png)
                    assert ok_done["width"] == 2496 and ok_done["height"] == 1664

                    # 7. Elastic 3-candidate Pair(count=3) graph normalization & execution check (offline cards + local_sim judge)
                    g3 = graph.normalize({
                        "nodes": [
                            graph.node("Request", "req", 0, 0),
                            graph.node("Card", "c1", 300, 0, variant=1),
                            graph.node("Card", "c2", 300, 180, variant=2),
                            graph.node("Card", "c3", 300, 360, variant=3),
                            graph.node("Pair", "pack3", 620, 180, count=3),
                            graph.node("BlindAnonymize", "anon", 920, 180),
                            graph.node("VisionJudge", "vj", 1220, 180, judgeMode="local_sim"),
                            graph.node("VisionAggregate", "agg", 1520, 180, rule="floor", threshold=10),
                            graph.node("Output", "out", 1820, 180),
                        ],
                        "edges": [
                            graph.edge("e1", "req", "text", "c1", "text"),
                            graph.edge("e2", "req", "text", "c2", "text"),
                            graph.edge("e3", "req", "text", "c3", "text"),
                            graph.edge("e4", "c1", "image", "pack3", "first"),
                            graph.edge("e5", "c2", "image", "pack3", "second"),
                            graph.edge("e6", "c3", "image", "pack3", "third"),
                            graph.edge("e7", "pack3", "batch", "anon", "batch"),
                            graph.edge("e8", "anon", "batch", "vj", "batch"),
                            graph.edge("e9", "vj", "ballots", "agg", "ballots"),
                            graph.edge("e10", "agg", "image", "out", "image"),
                        ],
                    }, complete=True)
                    f3 = app.db.new({"name": "三路弹性打包自检", "graph": g3})
                    r3_local = wait_run(app, app.preview({"flow": f3["id"], "rev": f3["rev"], "request": "三路自检"})["id"])
                    assert r3_local["state"] == "delivered"

                    # 8. Cross-provider material revocation must block immediately with 0 extra wire calls!
                    before_rev_wire = len(peer.rows())
                    app.providers.change({
                        "kind": "permission", "connection": conn_g["id"],
                        "material": "qingxi_summer", "version": mats["qingxi_summer"]["version"], "enabled": False,
                    })
                    try:
                        app.render("r3-revoked-must-block", dict(orders["aisle"], target=target))
                        raise AssertionError("Revoked material permission should have blocked submission")
                    except common.Fault as err:
                        assert err.code == "material_denied" and err.status == 409, f"Unexpected fault: {err.status} {err.code}"
                    assert len(peer.rows()) == before_rev_wire, "Blocked order leaked wire calls!"
            finally:
                os.environ.pop("ATELIER_TEST_CA", None)

    print(json.dumps({
        "passed": True,
        "templateVerified": "scene-relay-jury",
        "stagesVerified": [
            "Director LLM (multi-target readDownstream + ordered ref index)",
            "Stage 1 OpenAI gpt-image-2.6 multipart edit draft",
            "Stage 2 Google gemini-nano-banana-3 draft-first + semantic refs refine",
            "Elastic Pair(count=1) & Pair(count=3) + BlindAnonymize",
            "Split-role 2-seat VisionJudge (Seat 1 0-ref physics + fenced JSON, Seat 2 downscaled ref identity)",
            "VisionAggregate floor short-board veto (45 vs 93 -> rejected) & full-res 2496x1664 delivery (84 vs 89 -> delivered)",
            "Cross-connection live revocation 409 material_denied block (0 wire leak)",
        ],
        "realSupplierCalls": 0,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
