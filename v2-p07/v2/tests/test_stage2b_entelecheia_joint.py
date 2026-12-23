"""Stage 2B Cross-Repo Joint Verification: LCA-Entelecheia (visual-snapshot/2) x Atelier v3.3 (v2-p07).

Zero external LLM spend ($0.00) and zero external image spend ($0.00):
- Exports REAL `visual-snapshot/2` JSON payloads from sibling `LCA-Entelecheia` via Node.
- Runs REAL `Atelier v3.3 (v2-p07)` SceneLab (`import_project` + `compile_scene`), Studio semantic
  resolution (`SceneInput -> IdentityResolve -> AssetRetrieve -> AssetCompose`), full multi-model
  wire capture (`LLM` Director -> `Generate` Paint -> `BlindAnonymize` -> 3-seat `VisionJudge(model)` ->
  `VisionAggregate` -> `Output`) via `transport.submit` interception, classic 7-field `lca.scene/1`
  backward compatibility, and Layer-4 `adopt_debut` debut solidification.
"""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

V2 = Path(__file__).resolve().parents[1]
REPO_ROOT = V2.parents[1]
ENTELECHEIA_ROOT = REPO_ROOT.parent / "LCA-Entelecheia"
sys.path[:0] = [str(V2 / "tests"), str(V2)]

from atelier2 import capabilities, common, graph, identity, studio, transport  # noqa: E402
from atelier2.common import Fault  # noqa: E402
from atelier2.scenelab_compile import compile_scene  # noqa: E402
from atelier2.scenelab_exchange import import_project  # noqa: E402


def _png_bytes(rgb: tuple[int, int, int]) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (96, 96), rgb).save(buf, format="PNG")
    return buf.getvalue()


def _png_b64(rgb: tuple[int, int, int]) -> str:
    return base64.b64encode(_png_bytes(rgb)).decode("ascii")


def _export_from_entelecheia(anchors_file: str | None = None) -> dict:
    """Run real LCA-Entelecheia TypeScript exporter via Node to produce authentic visual-snapshot/2 payloads."""
    node_exe = shutil.which("node")
    if not node_exe or not (ENTELECHEIA_ROOT / "src" / "index.ts").exists():
        raise unittest.SkipTest("Sibling LCA-Entelecheia checkout or Node runtime unavailable")

    entry_uri = (ENTELECHEIA_ROOT / "src" / "index.ts").resolve().as_uri()
    js = r"""
import { readFileSync } from "node:fs";
import {
  createRiverBendHanaikadaWorld,
  createMinimalWorkbenchSession,
  exportVisualSnapshotV2,
  HANAIKADA_DAY13_1300,
  LIFE_ANCHOR_CATALOG,
} from "__ENTRY_URI__";

// --- 2B-1: Single Hanaikada world ledger across 13:10 -> 13:12 -> 13:14 (H08 scoop) -> 13:20 (ferry) -> 13:25 ---
const h = createRiverBendHanaikadaWorld();
await h.world.advance(HANAIKADA_DAY13_1300 + 10); // 13:10 raft forms
await h.world.advance(HANAIKADA_DAY13_1300 + 12); // 13:12 Qingxi observes intact raft at slow-bend
h.world.mutate("move-qingxi-slow-bend-1312", (d) => {
  d.unlink("at", "qingxi", null);
  d.link("at", "qingxi", "slow-bend");
});
const tick1312 = h.world.now;

await h.world.advance(HANAIKADA_DAY13_1300 + 14); // 13:14 Qingxi scoops 1 petal into opaque paper-bag (H08)
const scoop = h.scoopPetalIntoBag("qingxi");
if (!scoop.ok || !scoop.petalId) throw new Error("SCOOP_FAILED");
const tick1314 = h.world.now;

await h.world.advance(HANAIKADA_DAY13_1300 + 20); // 13:20 ferry wake disperses raft to wood-bridge
const wake = h.runFerryPassage();
if (!wake.passed || wake.raftFormedAfter !== false || wake.downstreamScattered <= 0) {
  throw new Error("FERRY_WAKE_FAILED");
}

await h.world.advance(HANAIKADA_DAY13_1300 + 25); // 13:25 Taozi arrives at wood-bridge
h.world.mutate("move-taozi-wood-bridge-1325", (d) => {
  d.unlink("at", "taozi", null);
  d.link("at", "taozi", "wood-bridge");
});
const tick1325 = h.world.now;

// Export ALL moments from the SAME world ledger (h.tables) at the same wall-clock instant via MVCC resolveTablesAtTick
const snap1312QingxiFp = exportVisualSnapshotV2(h.tables, {
  scope: h.scope,
  at: tick1312,
  placeId: "slow-bend",
  viewMode: "first_person",
  observer: "qingxi",
  intent: "event",
  event: "hanaikada_spring",
  step: 1,
  request: "晴汐在缓流回水弯驻足观察，水面聚起一片浅粉樱花花筏。",
});
const snap1314QingxiPostScoopFp = exportVisualSnapshotV2(h.tables, {
  scope: h.scope,
  at: tick1314,
  placeId: "slow-bend",
  viewMode: "first_person",
  observer: "qingxi",
  intent: "event",
  event: "hanaikada_spring",
  step: 2,
  request: "晴汐提着牛皮纸袋在缓流回水弯继续看着花筏，纸袋合拢不透明。",
});
const snap1314QingxiPostScoopTp = exportVisualSnapshotV2(h.tables, {
  scope: h.scope,
  at: tick1314,
  placeId: "slow-bend",
  viewMode: "third_person",
  intent: "event",
  event: "hanaikada_spring",
  step: 3,
  request: "第三人称侧景：晴汐手持牛皮纸袋站在缓流回水弯边看着聚拢的樱花花筏。",
});
const snap1314TaoziSameTick = exportVisualSnapshotV2(h.tables, {
  scope: h.scope,
  at: tick1314,
  placeId: "tea-room",
  viewMode: "first_person",
  observer: "taozi",
  intent: "event",
  event: "hanaikada_spring",
  step: 4,
  request: "同一时刻，桃子在临河茶室临窗温茶，尚未走到河边。",
});
const snap1325TaoziBridgeFp = exportVisualSnapshotV2(h.tables, {
  scope: h.scope,
  at: tick1325,
  placeId: "wood-bridge",
  viewMode: "first_person",
  observer: "taozi",
  intent: "event",
  event: "hanaikada_spring",
  step: 5,
  request: "桃子来到下游木桥靠栏俯望河面，只见几片顺流飘散的零星樱花瓣。",
});

// --- 2B-2: Stage 1D emerged residents (or catalog fallback) in Minimal Coastal Genesis ---
const anchorsFile = process.env.STAGE2B_ANCHORS_FILE || "";
let picked;
if (anchorsFile) {
  const all = JSON.parse(readFileSync(anchorsFile, "utf8"));
  const wanted = ["resident_9", "resident_16", "resident_32"];
  picked = wanted.map((id) => {
    const found = all.find((r) => r.entityId === id);
    if (!found) throw new Error(`ANCHOR_NOT_FOUND:${id}`);
    return found;
  });
} else {
  const wantedLivelihoods = [
    ["resident_9", "seawall_tide_observer"],
    ["resident_16", "night_bakery_apprentice"],
    ["resident_32", "anime_club_cosplay_student"],
  ];
  picked = wantedLivelihoods.map(([entityId, lid]) => {
    const anchor = LIFE_ANCHOR_CATALOG.find((a) => a.livelihoodId === lid);
    if (!anchor) throw new Error(`CATALOG_ANCHOR_MISSING:${lid}`);
    return { entityId, label: anchor.livelihoodLabel, identityAnchor: anchor, visualIdentityAnchor: anchor.visual };
  });
}

const emergedSnaps = {};
for (const r of picked) {
  const g = createMinimalWorkbenchSession({ seed: `stage2b-${r.entityId}` });
  g.world.mutate(`spawn-${r.entityId}`, (d) => {
    d.unlink("at", "taozi", null);
    d.link("at", "taozi", "coast");
    d.spawnEntity({
      id: r.entityId,
      label: r.label,
      kind: "resident",
      caps: ["person"],
      precision: "P2",
      v: { activity: r.identityAnchor.appearanceReason.slice(0, 28), stateRevision: 1 },
      profile: {
        standingHeightCm: r.visualIdentityAnchor.somaticAndPose.standingHeightCm,
        heightBasis: "character-profile",
        referencePlane: "floor_0",
      },
      identityAnchor: r.identityAnchor,
    });
    d.link("at", r.entityId, "coast");
  });
  emergedSnaps[r.entityId] = exportVisualSnapshotV2(g.tables, {
    scope: g.scope,
    at: g.world.now,
    placeId: "coast",
    viewMode: "first_person",
    observer: "taozi",
    focusEntities: [r.entityId],
    request: `桃子在海堤边偶遇${r.label}（${r.identityAnchor.appearanceReason}）。`,
    intent: "event",
    event: `meet_${r.entityId}`,
    step: 1,
  });
}

// Two-shot third-person scene: Taozi + resident_9 together at coast (tests scoped forbid & selective asset attachment)
const gTwo = createMinimalWorkbenchSession({ seed: "stage2b-twoshot" });
const r9 = picked[0];
gTwo.world.mutate("spawn-twoshot-r9", (d) => {
  d.unlink("at", "taozi", null);
  d.link("at", "taozi", "coast");
  d.spawnEntity({
    id: r9.entityId,
    label: r9.label,
    kind: "resident",
    caps: ["person"],
    precision: "P2",
    v: { activity: "核对防波堤水尺刻度", stateRevision: 1 },
    profile: {
      standingHeightCm: r9.visualIdentityAnchor.somaticAndPose.standingHeightCm,
      heightBasis: "character-profile",
      referencePlane: "floor_0",
    },
    identityAnchor: r9.identityAnchor,
  });
  d.link("at", r9.entityId, "coast");
});
emergedSnaps["twoshot_taozi_r9"] = exportVisualSnapshotV2(gTwo.tables, {
  scope: gTwo.scope,
  at: gTwo.world.now,
  placeId: "coast",
  viewMode: "third_person",
  focusEntities: ["taozi", r9.entityId],
  request: "第三人称中景：桃子与海堤潮位观测员在海堤石阶旁简短交谈。",
  intent: "event",
  event: "meet_twoshot_taozi_r9",
  step: 2,
});

console.log(JSON.stringify({
  petalId: scoop.petalId,
  hanaikadaWorldId: h.scope.world,
  minimalWorldId: emergedSnaps["resident_9"].scope.world,
  hanaikada: {
    snap1312QingxiFp,
    snap1314QingxiPostScoopFp,
    snap1314QingxiPostScoopTp,
    snap1314TaoziSameTick,
    snap1325TaoziBridgeFp,
  },
  emerged: emergedSnaps,
  pickedMeta: picked.map((r) => ({
    entityId: r.entityId,
    label: r.label,
    standingHeightCm: r.visualIdentityAnchor.somaticAndPose.standingHeightCm,
    poseArchetype: r.visualIdentityAnchor.somaticAndPose.recommendedPoseArchetype,
    jawDescription: r.visualIdentityAnchor.facialBoneAndFeatures.jawDescription,
    hairFunctionalReason: r.visualIdentityAnchor.facialBoneAndFeatures.hairFunctionalReason,
    outerLayer: r.visualIdentityAnchor.layeredAttireAndValueBlock.outerLayer,
    luminanceDescription: r.visualIdentityAnchor.layeredAttireAndValueBlock.luminanceDescription,
    groundedCostumeNote: r.visualIdentityAnchor.layeredAttireAndValueBlock.groundedCostumeNote,
    visualIdentityAnchor: r.visualIdentityAnchor,
  })),
}));
""".replace("__ENTRY_URI__", entry_uri)

    env = dict(os.environ)
    if anchors_file:
        env["STAGE2B_ANCHORS_FILE"] = anchors_file
    proc = subprocess.run(
        [node_exe, "--experimental-strip-types", "-e", js],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env=env,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Entelecheia snapshot export failed ({proc.returncode}): {proc.stderr[-1200:]}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


def _wait_run(app: studio.Studio, run_id: str, expected: str = "delivered", timeout: float = 40.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = app.status(run_id)
        if not st["pending"]:
            if expected:
                assert st["state"] == expected, f"run {run_id} expected {expected}, got {st['state']}: {st.get('error')}"
            return st
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} timed out")


def _setup_multimodel_flow(app: studio.Studio, world_id: str, flow_id: str) -> dict:
    """Create a real multi-model Studio flow: Director(LLM) -> Paint(Generate) -> BlindAnonymize -> 3-Seat VisionJudge(model)."""
    conn = app.providers.change(dict(
        kind="connection",
        name="Stage2B Offline Wire Harness",
        protocol=capabilities.GOOGLE,
        base="https://generativelanguage.googleapis.com/v1beta",
        key="fake-stage2b-offline-test-key",
        enabled=True,
    ))
    synced = app.providers.sync_models(dict(
        connection=conn["id"],
        models=[{"modelId": "gemini-3.5-flash"}, {"modelId": "nano-banana-3"}],
    ))["models"]
    text_model = next(m["id"] for m in synced if m["capability"] == "text")
    img_model = next(m["id"] for m in synced if m["capability"] in ("image", "edit"))
    app.providers.change(dict(
        kind="world_permission",
        connection=conn["id"],
        scopeType="world",
        scopeTarget=world_id,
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
    g = {
        "nodes": [
            graph.node("SceneInput", "scene_in", 0, 80, defaultWorld=world_id),
            graph.node("IdentityResolve", "identity", 260, 80),
            graph.node("AssetRetrieve", "retrieve", 520, 80, missingActor="describe", missingPlace="omit"),
            graph.node("AssetCompose", "compose", 780, 80, order="actor-first", maxRefs=6, projectRefOrder=True, requireImageForEdit=False),
            graph.node(
                "LLM",
                "director",
                1040,
                0,
                model=text_model,
                instruction=(
                    "你是空间与人体力学导演。严格保留原镜头的人物骨相、发型、体格重心、衣着明度与现代日常番语境，"
                    "保留观察者不入镜和现象必画项，不编造纸袋内部隐藏物。"
                ),
            ),
            graph.node("Generate", "paint", 1320, 80, model=img_model, refMode="port", requireRefs=False),
            graph.node("Pair", "candidates", 1580, 80, count=1),
            graph.node("BlindAnonymize", "anonymize", 1840, 80),
            graph.node(
                "VisionJudge",
                "jury",
                2100,
                80,
                judgeMode="model",
                model=text_model,
                model2=text_model,
                model3=text_model,
                minimumSeats=3,
                usePrompt=True,
                useRefs=True,
                refsSeats="all",
                requireAllSeats=True,
            ),
            graph.node("VisionAggregate", "verdict", 2360, 80, rule="mean", threshold=70, rejectAllPolicy="any"),
            graph.node("Output", "out", 2620, 80),
        ],
        "edges": [
            graph.edge("e1", "scene_in", "scene", "identity", "scene"),
            graph.edge("e2", "identity", "scene", "retrieve", "scene"),
            graph.edge("e3", "retrieve", "scene", "compose", "scene"),
            graph.edge("e4", "retrieve", "refs", "compose", "refs"),
            graph.edge("e5", "compose", "text", "director", "text"),
            graph.edge("e6", "director", "text", "paint", "text"),
            graph.edge("e7", "compose", "refs", "paint", "refs"),
            graph.edge("e8", "paint", "image", "candidates", "first"),
            graph.edge("e9", "candidates", "batch", "anonymize", "batch"),
            graph.edge("e10", "anonymize", "batch", "jury", "batch"),
            graph.edge("e11", "compose", "text", "jury", "text"),
            graph.edge("e12", "compose", "refs", "jury", "refs"),
            graph.edge("e13", "jury", "ballots", "verdict", "ballots"),
            graph.edge("e14", "verdict", "image", "out", "image"),
        ],
    }
    return app.db.new({"id": flow_id, "name": f"Stage2B MultiModel ({flow_id})", "graph": g})


def _setup_local_preview_flow(app: studio.Studio, world_id: str, flow_id: str) -> dict:
    g = {
        "nodes": [
            graph.node("SceneInput", "scene_in", 0, 0, defaultWorld=world_id),
            graph.node("IdentityResolve", "identity", 220, 0),
            graph.node("AssetRetrieve", "retrieve", 440, 0, missingActor="describe", missingPlace="omit"),
            graph.node("AssetCompose", "compose", 660, 0, order="actor-first", maxRefs=6, requireImageForEdit=False),
            graph.node("ScenePreview", "preview", 880, 0),
            graph.node("Output", "out", 1100, 0),
        ],
        "edges": [
            graph.edge("e1", "scene_in", "scene", "identity", "scene"),
            graph.edge("e2", "identity", "scene", "retrieve", "scene"),
            graph.edge("e3", "retrieve", "scene", "compose", "scene"),
            graph.edge("e4", "retrieve", "refs", "compose", "refs"),
            graph.edge("e5", "compose", "text", "preview", "text"),
            graph.edge("e6", "compose", "refs", "preview", "refs"),
            graph.edge("e7", "preview", "image", "out", "image"),
        ],
    }
    return app.db.new({"id": flow_id, "name": f"Stage2B Local ({flow_id})", "graph": g})


def _make_wire_interceptor():
    captured: list[dict] = []

    def submit(req, key, *, before_send, final_gate, **kw):
        before_send()
        ref_hashes = [common.sha(b) for b in (req.get("refs") or [])]
        record = {
            "kind": req.get("kind"),
            "model": req.get("model"),
            "prompt": req.get("prompt", ""),
            "system": req.get("system", ""),
            "refCount": len(ref_hashes),
            "refHashes": ref_hashes,
            "referenceLabels": list(req.get("referenceLabels") or []),
        }
        with final_gate():
            captured.append(record)
        if req.get("kind") == "text":
            # Deterministic Director rewrite echoing input constraints cleanly
            return {"text": "【导演构图转译】\n" + req.get("prompt", "")}
        if req.get("kind") in ("vision_text", "judge") or "scores" in (req.get("system") or "") or "JSON" in (req.get("prompt") or ""):
            return {
                "text": json.dumps(
                    {
                        "scores": {"A": 86},
                        "reasons": {"A": "空间关系、现象与人物骨相明度约束均满足"},
                        "checks": {"A": {"required": "pass", "optional": "pass"}},
                        "rejectAll": False,
                    },
                    ensure_ascii=False,
                )
            }
        raw = _png_bytes((112, 148, 176))
        return {"image": Image.open(BytesIO(raw)), "format": "PNG", "raw": raw}

    return captured, submit


def run_stage2b_evaluation(anchors_file: str | None = None) -> dict:
    """Execute full Stage 2B evaluation and return structured JSON receipt."""
    exported = _export_from_entelecheia(anchors_file=anchors_file)
    petal_id = exported["petalId"]
    hana_world = exported["hanaikadaWorldId"]
    min_world = exported["minimalWorldId"]

    results: dict = {
        "ok": False,
        "externalApiSpendUsd": 0.0,
        "imageSpendUsd": 0.0,
        "mode": "real-entelecheia-exporter + real-atelier-v2-p07 + multimodel-wire-intercept(Director+Generate+3SeatVisionJudge)",
        "suites": {},
    }

    # =========================================================================
    # SUITE 2B-1: Dual-POV Hanaikada (13:12/13:14 Qingxi vs 13:25 Taozi) + H08/H10 + lca.scene/1
    # =========================================================================
    with tempfile.TemporaryDirectory(prefix="stage2b-1-") as tmp:
        home = Path(tmp) / "studio"
        home.mkdir()
        common.mark_edition(home)
        captured, submit_fn = _make_wire_interceptor()
        with patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}), patch.object(transport, "submit", submit_fn):
            auth = identity.Identity(home)
            app = studio.Studio(home, auth.stamp)
            try:
                app.semantic.import_pack({
                    "world_id": hana_world,
                    "materials": [
                        {"id": "mat_taozi", "label": "桃子基准立绘", "purpose": "actor", "data": _png_b64((235, 190, 175))},
                        {"id": "mat_qingxi", "label": "晴汐基准立绘", "purpose": "actor", "data": _png_b64((175, 205, 235))},
                        {"id": "mat_slow_bend", "label": "缓流回水弯空底图", "purpose": "wide", "data": _png_b64((195, 220, 210))},
                        {"id": "mat_wood_bridge", "label": "下游木桥空底图", "purpose": "wide", "data": _png_b64((210, 205, 185))},
                    ],
                    "entities": [
                        {
                            "id": "ent_taozi", "kind": "character", "name": "桃子",
                            "externalMappings": [{"externalId": "taozi", "branchId": ""}],
                            "bindings": [{"id": "bind_taozi", "material_id": "mat_taozi", "purpose": "actor", "status": "default"}],
                        },
                        {
                            "id": "ent_qingxi", "kind": "character", "name": "晴汐",
                            "externalMappings": [{"externalId": "qingxi", "branchId": ""}],
                            "bindings": [{"id": "bind_qingxi", "material_id": "mat_qingxi", "purpose": "actor", "status": "default"}],
                        },
                        {
                            "id": "ent_slow_bend", "kind": "place", "name": "缓流回水弯",
                            "externalMappings": [{"externalId": "slow-bend", "branchId": ""}],
                            "bindings": [{"id": "bind_slow_bend", "material_id": "mat_slow_bend", "purpose": "wide", "status": "default"}],
                        },
                        {
                            "id": "ent_wood_bridge", "kind": "place", "name": "下游木桥",
                            "externalMappings": [{"externalId": "wood-bridge", "branchId": ""}],
                            "bindings": [{"id": "bind_wood_bridge", "material_id": "mat_wood_bridge", "purpose": "wide", "status": "default"}],
                        },
                    ],
                })

                compiled_map = {}
                for key, snap in exported["hanaikada"].items():
                    doc = import_project(snap)
                    comp = compile_scene(doc)
                    assert comp["ready"] is True, f"{key} compile not ready: {comp['issues']}"
                    compiled_map[key] = (doc, comp)

                mm_flow = _setup_multimodel_flow(app, hana_world, "s2b1_multimodel")
                wire_runs = {}
                for key in ("snap1312QingxiFp", "snap1314QingxiPostScoopFp", "snap1314QingxiPostScoopTp", "snap1314TaoziSameTick", "snap1325TaoziBridgeFp"):
                    before_n = len(captured)
                    scene_body = {"schema": "visual-snapshot/2", "snapshot": exported["hanaikada"][key]}
                    est = app.estimate({"flow": mm_flow["id"], "rev": mm_flow["rev"], "sceneBody": scene_body})
                    pr = app.preview({
                        "flow": mm_flow["id"],
                        "rev": mm_flow["rev"],
                        "sceneBody": scene_body,
                        "approval": est["approval"],
                        "acceptCost": "count",
                        "acceptOutput": "variable",
                    })
                    st = _wait_run(app, pr["id"])
                    run_calls = captured[before_n:]
                    jury_step = next(s for s in st["trace"] if s["id"] == "jury")
                    judge_text = jury_step["detail"].get("snapshotV2JudgeText", "")
                    res = st["orderResolution"]
                    # Note: 5 wire calls per run = 1 Director + 1 Paint + 3 VisionJudge seats!
                    assert len(run_calls) == 5, f"{key} expected 5 wire calls (Director+Paint+3 Judge seats), got {len(run_calls)}"
                    all_text = "\n".join([
                        res["shotText"],
                        res["compiledSnapshotV2"]["director"],
                        res["compiledSnapshotV2"]["draw"],
                        res["compiledSnapshotV2"]["judge"],
                        judge_text,
                        json.dumps(res["outboundManifest"], ensure_ascii=False),
                        json.dumps(run_calls, ensure_ascii=False),
                    ])
                    wire_runs[key] = {
                        "state": st["state"],
                        "selectedRefs": [r["material_id"] for r in res["selectedRefs"]],
                        "wireKinds": [c["kind"] for c in run_calls],
                        "directorWirePrompt": run_calls[0]["prompt"],
                        "paintWirePrompt": run_calls[1]["prompt"],
                        "paintWireRefCount": run_calls[1]["refCount"],
                        "judgeSeatWireCount": len(run_calls[2:]),
                        "judgeWirePromptsContainSnapshotV2": all(
                            (res["compiledSnapshotV2"]["judge"][:40] in c["prompt"]) for c in run_calls[2:]
                        ),
                        "snapshotV2JudgeText": judge_text,
                        "must": compiled_map[key][0]["shots"][0]["must"],
                        "objects": [
                            {"id": o["id"], "kind": o["kind"], "model": o.get("model"), "appearance": o.get("appearance", "")}
                            for o in compiled_map[key][0]["objects"]
                        ],
                        "placeRail": compiled_map[key][0]["place"].get("rail"),
                        "leaks": {
                            "petalId": petal_id in all_text,
                            "scoopedPetalLabel": "捞起的樱花瓣" in all_text,
                            "paperBagInText": ("paper-bag" in all_text) or ("牛皮纸袋" in all_text),
                            "qingxiInText": ("qingxi" in all_text) or ("晴汐" in all_text),
                            "raftInText": ("花筏" in all_text) or ("petal_raft" in all_text),
                        },
                    }

                # A. 13:12 & 13:14 Qingxi POVs: petal_raft in must[0], paper-bag opaque, ZERO petalId / 捞起的樱花瓣 across all 5 wire calls!
                for qkey in ("snap1312QingxiFp", "snap1314QingxiPostScoopFp", "snap1314QingxiPostScoopTp"):
                    wr = wire_runs[qkey]
                    assert wr["must"] and wr["must"][0].startswith("缓流回水弯花筏"), f"{qkey} missing petal_raft must[0]: {wr['must']}"
                    bag = next((o for o in wr["objects"] if o["id"] == "paper-bag"), None)
                    assert bag and bag["kind"] == "prop" and bag["model"] == "paper_bag" and "不透明容器" in bag["appearance"], f"{qkey} bad paper-bag: {bag}"
                    assert wr["leaks"]["petalId"] is False, f"H08/H10 leak petalId in {qkey}"
                    assert wr["leaks"]["scoopedPetalLabel"] is False, f"H08/H10 leak label in {qkey}"
                    assert wr["judgeSeatWireCount"] == 3
                    assert wr["judgeWirePromptsContainSnapshotV2"] is True
                    assert "缓流回水弯花筏" in wr["snapshotV2JudgeText"]
                assert "mat_qingxi" not in wire_runs["snap1312QingxiFp"]["selectedRefs"]
                assert "mat_slow_bend" in wire_runs["snap1312QingxiFp"]["selectedRefs"]
                assert "mat_qingxi" not in wire_runs["snap1314QingxiPostScoopFp"]["selectedRefs"]
                assert "mat_qingxi" in wire_runs["snap1314QingxiPostScoopTp"]["selectedRefs"]
                assert "mat_slow_bend" in wire_runs["snap1314QingxiPostScoopTp"]["selectedRefs"]

                # B. 13:25 Taozi wood-bridge: scattered_petals in must[0], rail=105, ZERO raft, ZERO H08 paper-bag/petal/qingxi!
                t25 = wire_runs["snap1325TaoziBridgeFp"]
                assert t25["must"] and t25["must"][0].startswith("下游木桥水面散花"), f"13:25 missing scattered_petals: {t25['must']}"
                assert t25["placeRail"] == 105, f"13:25 rail mismatch: {t25['placeRail']}"
                assert t25["leaks"]["raftInText"] is False, "13:25 Taozi must NOT see intact petal_raft"
                assert t25["leaks"]["petalId"] is False
                assert t25["leaks"]["scoopedPetalLabel"] is False
                assert t25["leaks"]["paperBagInText"] is False, "13:25 Taozi must NOT see Qingxi paper-bag"
                assert t25["leaks"]["qingxiInText"] is False, "13:25 Taozi must NOT leak Qingxi"
                assert "mat_taozi" not in t25["selectedRefs"] and "mat_qingxi" not in t25["selectedRefs"]
                assert "mat_wood_bridge" in t25["selectedRefs"]

                # C. 13:14 same-tick Taozi control at tea-room: ZERO petal/bag/raft/qingxi
                t14 = wire_runs["snap1314TaoziSameTick"]
                assert all(v is False for v in t14["leaks"].values()), f"13:14 Taozi same-tick leak: {t14['leaks']}"

                # D. Classic 7-field lca.scene/1 backward compatibility on the same published Studio flow
                loc_flow = _setup_local_preview_flow(app, hana_world, "s2b1_public_compat")
                probe = _wait_run(app, app.preview({
                    "flow": loc_flow["id"],
                    "rev": loc_flow["rev"],
                    "sceneBody": {"schema": "visual-snapshot/2", "snapshot": exported["hanaikada"]["snap1325TaoziBridgeFp"]},
                })["id"])
                scope_app = {"scopeMode": "world_adopted", "worlds": [hana_world]}
                plan = app.plan({"flow": loc_flow["id"], "rev": loc_flow["rev"], "probeRun": probe["id"], "scopeApproval": scope_app})
                app.publish({
                    "flow": loc_flow["id"], "rev": loc_flow["rev"],
                    "epoch": plan["epoch"], "approval": plan["approval"],
                    "probeRun": probe["id"], "scopeApproval": scope_app,
                })
                caps = app.capabilities()
                assert "lca.scene/1" in caps["schemas"] and "visual-snapshot/2" in caps["schemas"]
                rc1_code, rc1_job = app.render("idem_s2b1_rc1_001", {
                    "schema": "lca.scene/1",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "request": "桃子站在下游木桥上看河面散落的樱花瓣。",
                    "scene": {
                        "world_id": hana_world,
                        "branch_id": "main",
                        "event_id": "hanaikada_spring",
                        "id": "wood_bridge_rc1",
                        "revision": 1,
                        "place": "wood-bridge",
                        "time": "day",
                    },
                    "camera": {"perspective": "first_person", "observer": "taozi"},
                    "characters": [{"id": "taozi", "visible": False}],
                })
                assert rc1_code == 202
                rc1_done = _wait_run(app, rc1_job["id"])

                results["suites"]["2B-1"] = {
                    "passed": True,
                    "petalId": petal_id,
                    "interceptedWireCalls": len(captured),
                    "wireRuns": wire_runs,
                    "rc1Compat": {
                        "schemasAdvertised": caps["schemas"],
                        "httpStatus": rc1_code,
                        "state": rc1_done["state"],
                        "selectedRefs": [r["material_id"] for r in rc1_done["orderResolution"]["selectedRefs"]],
                    },
                }
            finally:
                app.close()

    # =========================================================================
    # SUITE 2B-2: Stage 1D Emerged Residents VisualIdentityAnchor Translation + Anti-Borrow + Adopt Debut
    # =========================================================================
    with tempfile.TemporaryDirectory(prefix="stage2b-2-") as tmp:
        home = Path(tmp) / "studio"
        home.mkdir()
        common.mark_edition(home)
        captured, submit_fn = _make_wire_interceptor()
        with patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}), patch.object(transport, "submit", submit_fn):
            auth = identity.Identity(home)
            app = studio.Studio(home, auth.stamp)
            try:
                # Pre-seed familiar cast (taozi & qingxi) to prove emerged residents NEVER borrow familiar portraits
                app.semantic.import_pack({
                    "world_id": min_world,
                    "materials": [
                        {"id": "mat_taozi_actor", "label": "桃子立绘", "purpose": "actor", "data": _png_b64((240, 185, 175))},
                        {"id": "mat_qingxi_actor", "label": "晴汐立绘", "purpose": "actor", "data": _png_b64((175, 210, 240))},
                    ],
                    "entities": [
                        {
                            "id": "ent_taozi", "kind": "character", "name": "桃子",
                            "externalMappings": [{"externalId": "taozi", "branchId": ""}],
                            "bindings": [{"id": "bind_taozi", "material_id": "mat_taozi_actor", "purpose": "actor", "status": "default"}],
                        },
                        {
                            "id": "ent_qingxi", "kind": "character", "name": "晴汐",
                            "externalMappings": [{"externalId": "qingxi", "branchId": ""}],
                            "bindings": [{"id": "bind_qingxi", "material_id": "mat_qingxi_actor", "purpose": "actor", "status": "default"}],
                        },
                    ],
                })

                mm_flow = _setup_multimodel_flow(app, min_world, "s2b2_multimodel")
                emerged_reports = {}
                meta_by_id = {m["entityId"]: m for m in exported["pickedMeta"]}

                for key, snap in exported["emerged"].items():
                    doc = import_project(snap)
                    comp = compile_scene(doc)
                    assert comp["ready"] is True, f"{key} compile not ready: {comp['issues']}"

                    before_n = len(captured)
                    scene_body = {"schema": "visual-snapshot/2", "snapshot": snap}
                    est = app.estimate({"flow": mm_flow["id"], "rev": mm_flow["rev"], "sceneBody": scene_body})
                    pr = app.preview({
                        "flow": mm_flow["id"],
                        "rev": mm_flow["rev"],
                        "sceneBody": scene_body,
                        "approval": est["approval"],
                        "acceptCost": "count",
                        "acceptOutput": "variable",
                    })
                    st = _wait_run(app, pr["id"])
                    run_calls = captured[before_n:]
                    assert len(run_calls) == 5, f"{key} expected 5 wire calls, got {len(run_calls)}"
                    res = st["orderResolution"]
                    jury_step = next(s for s in st["trace"] if s["id"] == "jury")
                    judge_text = jury_step["detail"].get("snapshotV2JudgeText", "")
                    director_wire = run_calls[0]["prompt"]
                    paint_wire = run_calls[1]["prompt"]
                    judge_wires = [c["prompt"] for c in run_calls[2:]]
                    shot = doc["shots"][0]
                    selected_ids = [r["material_id"] for r in res["selectedRefs"]]

                    # Zero unexpanded frontier_anchor spoilers anywhere!
                    for blob_name, blob in (("director", comp["director"]), ("draw", comp["draw"]), ("judge", comp["judge"]), ("wireDirector", director_wire), ("wireJudge0", judge_wires[0])):
                        assert "frontier_anchor" not in blob, f"frontier_anchor leaked into {key}.{blob_name}"
                        assert "discoveryThreshold" not in blob, f"discoveryThreshold leaked into {key}.{blob_name}"
                        assert "北海堤灯塔岬角" not in blob, f"unexpanded spoiler leaked into {key}.{blob_name}"

                    if key in meta_by_id:
                        m = meta_by_id[key]
                        # 1. Zero familiar-character portrait borrowing (0 refs -> text-to-image `kind == "image"`)
                        assert selected_ids == [], f"Solo debut {key} must borrow 0 familiar portraits, got {selected_ids}"
                        assert run_calls[1]["kind"] == "image" and run_calls[1]["refCount"] == 0
                        # 2. Zero duplication: jawDescription appears ONCE in `shot["must"]`
                        jaw_hits = sum(1 for line in shot["must"] if m["jawDescription"] in line)
                        assert jaw_hits == 1, f"{key} jawDescription duplicated in must ({jaw_hits}): {shot['must']}"
                        # 3. Character-scoped forbid (not bare un-scoped global strings)
                        scoped_forbids = [fb for fb in shot["forbid"] if fb.startswith(f"{m['label']}禁")]
                        assert len(scoped_forbids) == 1, f"{key} must have exactly 1 character-scoped forbid, got {shot['forbid']}"
                        assert "白衬衫" not in shot["forbid"] and "披肩长发" not in shot["forbid"], f"bare un-scoped forbid found: {shot['forbid']}"
                        # 4. Distinctive features survive into Director, Draw, Judge, AND all wire prompts!
                        for token in (m["jawDescription"], m["hairFunctionalReason"], m["outerLayer"], m["luminanceDescription"], f"姿态原语{m['poseArchetype']}"):
                            assert token in comp["director"], f"{key} missing {token} in director"
                            assert token in comp["judge"], f"{key} missing {token} in judge"
                            assert token in director_wire, f"{key} missing {token} in wire Director prompt"
                            assert token in paint_wire, f"{key} missing {token} in wire Paint prompt"
                            assert all(token in jw for jw in judge_wires), f"{key} missing {token} in 3-seat Judge wire prompts"
                            assert token in judge_text, f"{key} missing {token} in VisionJudge text"
                        if m.get("groundedCostumeNote"):
                            assert m["groundedCostumeNote"] in director_wire
                            assert "真魔法光效" in scoped_forbids[0]
                    else:
                        # Two-shot Taozi + resident_9: attaches ONLY mat_taozi_actor, zero qingxi, resident_9 described & scoped-forbid!
                        assert selected_ids == ["mat_taozi_actor"], f"Two-shot must attach only mat_taozi_actor, got {selected_ids}"
                        assert run_calls[1]["kind"] == "edit" and run_calls[1]["refCount"] == 1
                        assert any(x["slot"] == "character:resident_9" and x["policy"] == "describe" for x in res["missing"])
                        assert "披肩长发" not in shot["forbid"] and "针织开衫" not in shot["forbid"]
                        assert any(fb.startswith("海堤潮位观测员禁") for fb in shot["forbid"])

                    emerged_reports[key] = {
                        "state": st["state"],
                        "selectedRefs": selected_ids,
                        "paintKind": run_calls[1]["kind"],
                        "paintRefCount": run_calls[1]["refCount"],
                        "missing": [f"{x['slot']}:{x['policy']}" for x in res["missing"]],
                        "mustCount": len(shot["must"]),
                        "must": shot["must"],
                        "forbid": shot["forbid"],
                        "directorExcerpt": comp["director"],
                        "wireDirectorPrompt": director_wire,
                        "judgeSeatWireCount": len(judge_wires),
                    }

                # Layer-4 Debut Solidification (`adopt_debut` -> `world_adopted` -> reunion auto-resolve + branch isolation)
                loc_flow = _setup_local_preview_flow(app, min_world, "s2b2_debut_public")
                r16_snap = exported["emerged"]["resident_16"]
                probe = _wait_run(app, app.preview({
                    "flow": loc_flow["id"], "rev": loc_flow["rev"],
                    "sceneBody": {"schema": "visual-snapshot/2", "snapshot": r16_snap},
                })["id"])
                scope_app = {"scopeMode": "world_adopted", "worlds": [min_world]}
                plan = app.plan({"flow": loc_flow["id"], "rev": loc_flow["rev"], "probeRun": probe["id"], "scopeApproval": scope_app})
                app.publish({
                    "flow": loc_flow["id"], "rev": loc_flow["rev"],
                    "epoch": plan["epoch"], "approval": plan["approval"],
                    "probeRun": probe["id"], "scopeApproval": scope_app,
                })
                caps = app.capabilities()
                code1, debut_job = app.render("idem_s2b2_r16_debut", {
                    "schema": "visual-snapshot/2",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "snapshot": r16_snap,
                })
                assert code1 == 202
                debut_done = _wait_run(app, debut_job["id"])
                assert debut_done["orderResolution"]["selectedRefs"] == []

                # Un-adopted must be rejected (`not_adopted`)
                rejected_unadopted = False
                try:
                    app.adopt_debut({
                        "world_id": min_world,
                        "branch_id": "main",
                        "external_id": "resident_16",
                        "name": "夜班烘焙学徒",
                        "candidate_id": "cand_r16_01",
                        "candidate_sha256": debut_done["sha256"],
                        "adopted": False,
                    }, run_id=debut_job["id"])
                except Fault as err:
                    rejected_unadopted = err.code == "not_adopted"
                assert rejected_unadopted is True

                # Confirmed adoption succeeds
                adopted = app.adopt_debut({
                    "world_id": min_world,
                    "branch_id": "main",
                    "external_id": "resident_16",
                    "name": "夜班烘焙学徒",
                    "candidate_id": "cand_r16_01",
                    "candidate_sha256": debut_done["sha256"],
                    "adopted": True,
                    "visualIdentityAnchor": meta_by_id["resident_16"]["visualIdentityAnchor"],
                }, run_id=debut_job["id"])
                assert adopted["ok"] is True and adopted["scopeMode"] == "world_adopted"

                # Reunion in same world & branch automatically resolves resident_16's adopted debut card!
                reunion_snap = deepcopy(r16_snap)
                reunion_snap["snapshot_id"] = "snap_r16_reunion_002"
                reunion_snap["scene"]["id"] = "coast_r16_reunion"
                reunion_snap["scene"]["revision"] = 2
                code2, reunion_job = app.render("idem_s2b2_r16_reunion", {
                    "schema": "visual-snapshot/2",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "snapshot": reunion_snap,
                })
                assert code2 == 202
                reunion_done = _wait_run(app, reunion_job["id"])
                reunion_refs = reunion_done["orderResolution"]["selectedRefs"]
                assert any(
                    r["binding_id"] == adopted["bindingId"] and r["material_id"] == adopted["materialId"]
                    for r in reunion_refs
                ), f"Reunion failed to attach adopted debut ref: {reunion_refs}"

                # Different branch stays isolated (does NOT leak main-branch debut portrait!)
                other_branch_snap = deepcopy(reunion_snap)
                other_branch_snap["snapshot_id"] = "snap_r16_other_branch_003"
                other_branch_snap["scope"]["branch"] = "branch_alt"
                other_branch_snap["scene"]["id"] = "coast_r16_branch_alt"
                code3, branch_job = app.render("idem_s2b2_r16_branch_alt", {
                    "schema": "visual-snapshot/2",
                    "workflow": "lca-scene",
                    "target": caps["target"],
                    "snapshot": other_branch_snap,
                })
                assert code3 == 202
                branch_done = _wait_run(app, branch_job["id"])
                assert branch_done["orderResolution"]["selectedRefs"] == [], (
                    f"Alternate branch leaked main debut ref: {branch_done['orderResolution']['selectedRefs']}"
                )

                results["suites"]["2B-2"] = {
                    "passed": True,
                    "interceptedWireCalls": len(captured),
                    "emergedReports": emerged_reports,
                    "debutSolidification": {
                        "rejectedUnadoptedCode": "not_adopted",
                        "adoptedEntityId": adopted["entityId"],
                        "adoptedBindingId": adopted["bindingId"],
                        "adoptedMaterialId": adopted["materialId"],
                        "scopeMode": adopted["scopeMode"],
                        "reunionResolvedRefIds": [r["material_id"] for r in reunion_refs],
                        "altBranchIsolatedEmptyRefs": branch_done["orderResolution"]["selectedRefs"] == [],
                    },
                }
            finally:
                app.close()

    results["ok"] = True
    return results


class TestStage2BEntelecheiaJoint(unittest.TestCase):
    def test_stage2b_full_cross_repo_joint_evaluation(self):
        anchors_file = os.environ.get("STAGE2B_ANCHORS_FILE") or None
        receipt = run_stage2b_evaluation(anchors_file=anchors_file)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["externalApiSpendUsd"], 0.0)
        self.assertEqual(receipt["imageSpendUsd"], 0.0)
        self.assertTrue(receipt["suites"]["2B-1"]["passed"])
        self.assertTrue(receipt["suites"]["2B-2"]["passed"])


if __name__ == "__main__":
    if "--emit-json" in sys.argv:
        idx = sys.argv.index("--emit-json")
        out_path = Path(sys.argv[idx + 1])
        anchors = os.environ.get("STAGE2B_ANCHORS_FILE") or None
        res = run_stage2b_evaluation(anchors_file=anchors)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"STAGE2B_JSON_OK:{out_path}")
    else:
        unittest.main()
