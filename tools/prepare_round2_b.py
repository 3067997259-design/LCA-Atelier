"""Prepare, loopback-verify, and audit a Round 2 Stage B (external scene-edit) M3.1 workspace.

- --prepare <RUN>: creates a brand-new isolated r2b-* workspace with the 4 verified real
  references, 3 entities, 4 default bindings, and a pre-wired `scene_edit_r2` draft workflow
  (requireImageForEdit=True, requireRefs=True, missingActor/Close/Place='stop').
  Configures ZERO providers, ZERO API keys, ZERO outbound permissions, and ZERO external publish.
- --self-test: runs against M3.1's standalone loopback HTTPS peer (gemini_lab.Lab, 127.0.0.1 only,
  zero internet, zero real fees) for BOTH Google Native and OpenAI Compatible, verifying wire-level
  reference order/SHA-256, 0 images on LLM rewrite, asset_unavailable block on empty scene,
  and action budget cap=2 / parallel=1 enforcement.
- --audit <RUN>: post-shutdown read-only audit of an r2b-* workspace separating internal trials
  from public API orders and accounting every external_action (without ever reading/printing keys).
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK = ROOT / "runs/library-round2-reference/Library-Round2"
CHECK_JSON = ROOT / "docs/atelier-v2-lca-round2-check.json"
FIXTURE = ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
sys.path.insert(0, str(PRODUCT))
sys.path.insert(0, str(PRODUCT / "tests"))

from PIL import Image
from atelier2 import capabilities, common, gemini, identity, studio, wire_formats
import render

MANIFEST_SHA256 = "b56a66260f67be72150cda222dc70fc142f3b6039efa021a80923eaf41b7c0fb"
FIXTURE_SHA256 = "9db9b90dd02c95b39b314d44404850986fd89d23df8b8641e76f5719047b708a"

SLOTS = (
    ("taozi_v2", "taozi", "character", "actor", "", "桃子", "taozi-v2.webp"),
    ("qingxi_summer", "qingxi", "character", "actor", "summer", "晴汐", "qingxi-summer.png"),
    ("library_wide", "library", "place", "wide", "", "图书馆", "library-wide.png"),
    ("library_close", "library", "place", "close", "", "图书馆", "library-close.png"),
)
SLOT_MAP = {row[0]: row for row in SLOTS}

REWRITE_INSTRUCTION = (
    "将输入场景改写为简洁清晰的插画提示词，严格保留原始视角、观察者不入镜约束、人物身份与服装、"
    "左右站位与动作交接方向，以及图书馆午后左侧窗光与木地板树影。不要编造未提及的角色或额外道具，"
    "不要要求生成设定页、色卡、拼版或文字标签。直接输出改写后的提示词。"
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def load_baselines():
    manifest_raw = (PACK / "manifest.json").read_bytes()
    require(sha256(manifest_raw).hexdigest() == MANIFEST_SHA256,
            "Library-Round2 manifest changed. Review before updating baseline.")
    manifest = json.loads(manifest_raw)
    refs = manifest["refs"]
    require(len(refs) == 4 and {r["id"] for r in refs} == set(SLOT_MAP), "Unexpected ref set")

    with ZipFile(PACK.with_suffix(".zip")) as archive:
        files = {p.relative_to(PACK.parent).as_posix(): p for p in PACK.rglob("*") if p.is_file()}
        require(set(archive.namelist()) == set(files), "Archive members drifted")
        for name, path in files.items():
            require(archive.read(name) == path.read_bytes(), f"Archive differs at {name}")

    check_doc = json.loads(CHECK_JSON.read_text("utf8"))
    require(check_doc.get("passed") is True, "Round 2 preflight check JSON not passed")
    expected_assets = {a["id"]: a for a in check_doc["assets"]}
    require(set(expected_assets) == set(SLOT_MAP), "Unexpected assets in check JSON")

    for row in refs:
        key = row["id"]
        _, who, _, purpose, variant, _, filename = SLOT_MAP[key]
        require((row["externalId"], row["purpose"], row["variant"]) == (who, purpose, variant), key)
        require(row["file"] == "references/" + filename, key)
        path = PACK / row["file"]
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        require(digest == row["sha256"] == expected_assets[key]["original"], f"Original hash mismatch: {key}")
        with Image.open(path) as image:
            image.load()
            require(getattr(image, "n_frames", 1) == 1 and list(image.size) == row["dimensions"], key)

    fixture_raw = FIXTURE.read_bytes()
    require(sha256(fixture_raw).hexdigest() == FIXTURE_SHA256, "RC1 fixtures.json changed")
    orders = json.loads(fixture_raw)["orders"]
    return orders, expected_assets


def root_identities():
    py_path = INSTALL / ".local/atelier-v2/runtime/python/python.exe"
    render_path = PRODUCT / "render.py"
    py_sha = sha256(py_path.read_bytes()).hexdigest()
    render_sha = sha256(render_path.read_bytes()).hexdigest()
    resolved_root = str(INSTALL.resolve()).lower()
    fp_short = sha256(f"{resolved_root}\n{py_sha}\n{render_sha}".encode("utf8")).hexdigest()[:10]
    return dict(
        pythonSha256=py_sha,
        renderPySha256=render_sha,
        rootFingerprintShort=fp_short,
        rootPathLower=resolved_root,
    )


def compute_wire_payload_metrics(app, orders):
    """Compute exact encoded wire payload sizes for aisle (2 refs) and duo (3 refs)."""
    mat_bytes = {key: app.providers.fetch_material(key, 1) for key, *_ in SLOTS}
    scenes = (
        ("aisle", ("qingxi_summer", "library_close"), ("actor", "close"), orders["aisle"]["request"]),
        ("duo", ("taozi_v2", "qingxi_summer", "library_wide"), ("actor", "actor", "wide"), orders["duo"]["request"]),
    )
    metrics = {}
    for name, keys, purposes, prompt in scenes:
        raw_list = [mat_bytes[k] for k in keys]
        raw_total = sum(len(b) for b in raw_list)
        g_bytes = gemini.request_bytes(
            prompt, kind="edit", aspect_ratio="3:2", image_size="1K",
            lengths=[len(b) for b in raw_list], purposes=list(purposes),
        )
        o_obj = wire_formats.prepare_fields(
            "https://127.0.0.1/v1", "edit", "gpt-image-1", prompt, "1536x1024", "high", "", raw_list,
        )
        _, o_body = wire_formats.encode_body(o_obj)
        metrics[name] = dict(
            refIds=list(keys),
            refCount=len(keys),
            rawPngBytes=raw_total,
            largestRefBytes=max(len(b) for b in raw_list),
            googleInlineJsonBytes=g_bytes,
            googleAtelierLimitBytes=gemini.MAX_REQUEST_BYTES,
            googleNear20MbWarning=g_bytes >= 16_000_000,
            openaiMultipartBytes=len(o_body),
            openaiAtelierRefSumLimitBytes=2 * wire_formats.MAX_IMAGE,
        )
    return metrics


def import_assets_and_stage_flow(app, expected_assets):
    imported_assets = []
    entity_ids = []
    binding_ids = []
    created_entities = set()

    for key, who, kind, purpose, variant, label, filename in SLOTS:
        raw = (PACK / "references" / filename).read_bytes()
        mat = app.providers.import_material(dict(
            id=key,
            label=f"{label} {purpose}",
            purpose=purpose,
            data=base64.b64encode(raw).decode("ascii"),
        ))
        app.providers.check_material(mat)
        exp = expected_assets[key]
        require(mat["image"]["original"] == exp["original"], f"Original mismatch: {key}")
        require(mat["image"]["sha256"] == exp["png"], f"PNG sha256 mismatch: {key}")
        require(mat["image"]["bytes"] == exp["bytes"], f"PNG bytes mismatch: {key}")
        stored_png = app.providers.fetch_material(mat["id"], mat["version"])
        require(sha256(stored_png).hexdigest() == exp["png"] and len(stored_png) == exp["bytes"],
                f"Stored readback mismatch: {key}")
        imported_assets.append(dict(
            id=key, version=mat["version"], original=exp["original"], png=exp["png"], bytes=exp["bytes"],
        ))
        ent_id = "ent_" + who
        if ent_id not in created_entities:
            app.semantic.save_entity(dict(
                id=ent_id, kind=kind, name=label, world_id="demo",
                externalMappings=[dict(externalId=who, branchId="main")],
            ))
            created_entities.add(ent_id)
            entity_ids.append(ent_id)
        bind_id = "bind_" + key
        app.semantic.save_binding(dict(
            id=bind_id, entity_id=ent_id, material_id=mat["id"],
            material_version=mat["version"], purpose=purpose, variant=variant, status="default",
        ))
        binding_ids.append(bind_id)

    flow = app.db.new(dict(id="scene_edit_r2", name="第二轮图书馆参考编辑", template="scene-edit"))
    for node in flow["graph"]["nodes"]:
        nid = node["id"]
        if nid == "retrieve":
            node["data"].update(missingActor="stop", missingClose="stop", missingPlace="stop")
        elif nid == "compose":
            node["data"].update(
                order="actor-first", maxRefs=4,
                projectPublicDesc=True, projectAction=True, projectTime=True, projectObserverNote=True,
                requireImageForEdit=True,
            )
        elif nid == "rewrite":
            node["data"].update(instruction=REWRITE_INSTRUCTION)
        elif nid == "paint":
            node["data"].update(refMode="port", requireRefs=True)
    saved = app.db.save(dict(flow=flow["id"], rev=flow["rev"], graph=flow["graph"], name=flow["name"]))
    return imported_assets, entity_ids, binding_ids, saved


def wait_run(app, run_id, *, public=False, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = app.status(run_id, public=public)
        if not st["pending"]:
            return st
        time.sleep(0.05)
    raise RuntimeError(f"Timeout waiting for run {run_id}")


def wait_preview_and_publish(app, flow_doc, scope, aisle_no_target, grant):
    est = app.estimate(dict(flow=flow_doc["id"], rev=flow_doc["rev"], sceneBody=aisle_no_target))
    require(est["count"] == 2 and est["images"] == 1, f"Expected 2 actions (1 rewrite + 1 edit), got {est}")
    prev = app.preview(dict(
        flow=flow_doc["id"], rev=flow_doc["rev"], sceneBody=aisle_no_target,
        approval=est["approval"], acceptCost="count", acceptOutput="variable",
    ))
    prev_done = wait_run(app, prev["id"], public=False)
    require(prev_done["state"] == "delivered", f"External preview trial failed: {prev_done}")

    plan_args = dict(flow=flow_doc["id"], rev=flow_doc["rev"], probeRun=prev_done["id"], scopeApproval=scope)
    plan = app.plan(plan_args)
    require(plan["mode"] == "external" and plan["external"] is True and plan["canPublish"] is True,
            f"Expected publishable external plan: {plan}")
    require("lca.scene/1" in plan["schemas"], "lca.scene/1 missing from external plan")
    app.publish(dict(plan_args, epoch=plan["epoch"], approval=plan["approval"], grant=grant))
    return prev_done["id"]


def run_loopback_protocol_check(protocol_name, base_url, api_key, text_model, image_model,
                                ca_file, orders, expected_assets, lab):
    safe_proto = re.sub(r"[^a-z0-9]+", "-", protocol_name.lower()).strip("-")
    with tempfile.TemporaryDirectory(prefix=f"r2b-{safe_proto}-", dir=INSTALL / ".local") as folder:
        home = Path(folder) / "ws"
        home.mkdir()
        common.mark_edition(home)
        os.environ["ATELIER_V2_HOME"] = str(home)
        os.environ["ATELIER_TEST_CA"] = str(ca_file)
        os.environ.pop("ATELIER_TEST_SLOW_MS", None)
        try:
            with identity.Exclusive(home), closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
                _, entity_ids, binding_ids, flow_doc = import_assets_and_stage_flow(app, expected_assets)
                payloads = compute_wire_payload_metrics(app, orders)

                conn = app.providers.change(dict(
                    kind="connection", name=f"lab-{safe_proto}",
                    protocol=protocol_name, base=base_url, key=api_key, enabled=True,
                ))
                models = app.providers.sync_models(dict(
                    connection=conn["id"],
                    models=[{"modelId": text_model}, {"modelId": image_model}],
                ))["models"]
                txt_id = next(m["id"] for m in models if m["capability"] == "text")
                img_id = next(m["id"] for m in models if m["capability"] == "image")

                for key, *_ in SLOTS:
                    app.providers.change(dict(
                        kind="permission", connection=conn["id"], material=key, version=1, enabled=True,
                    ))

                g = flow_doc["graph"]
                for node in g["nodes"]:
                    if node["id"] == "rewrite":
                        node["data"]["model"] = txt_id
                    elif node["id"] == "paint":
                        node["data"]["model"] = img_id
                        if protocol_name == capabilities.GOOGLE:
                            node["data"].update(aspect_ratio="3:2", image_size="1K")
                        else:
                            node["data"].update(size="1536x1024", quality="high")
                flow_doc = app.db.save(dict(flow=flow_doc["id"], rev=flow_doc["rev"], graph=g, name=flow_doc["name"]))

                scope = dict(worlds=["demo"], branches=["main"], entityIds=entity_ids, bindingIds=binding_ids)
                aisle_no_target = {k: v for k, v in orders["aisle"].items() if k != "target"}

                # 1) Publish with cap=2 (1 scene = 1 rewrite + 1 edit), parallel=1, hours=1
                before_rows = len(lab.rows())
                wait_preview_and_publish(
                    app, flow_doc, scope, aisle_no_target,
                    dict(cap=2, parallel=1, hours=1, acceptCost="count", acceptOutput="variable"),
                )
                caps = app.capabilities()
                render.check_capabilities(caps)
                target = caps["target"]
                require(target["mode"] == "external" and "lca.scene/1" in caps["schemas"], "Expected external target")

                # 2) Empty scene (0 refs) MUST be blocked (asset_unavailable), 0 extra provider calls!
                rows_before_empty = len(lab.rows())
                try:
                    app.render("r2b-empty-must-block", dict(orders["empty"], target=target))
                    raise AssertionError("empty scene should have been blocked by requireImageForEdit/requireRefs")
                except common.Fault as err:
                    require(err.code == "asset_unavailable" and err.status == 409,
                            f"Expected 409 asset_unavailable on empty, got {err.status} {err.code}")
                require(len(lab.rows()) == rows_before_empty, "Blocked empty scene leaked a supplier call")

                # 3) Submit aisle (r3): consumes 2 actions (cap=2)
                rows_before_aisle = len(lab.rows())
                http, job_r3 = app.render("r2b-aisle-01", dict(orders["aisle"], target=target))
                require(http == 202, f"Expected 202 for aisle, got {http}")
                job_r3 = wait_run(app, job_r3["id"], public=True)
                require(job_r3["state"] == "delivered", f"aisle did not deliver: {job_r3}")
                png_r3 = app.image(job_r3["id"], public=True)
                render.verify_png(job_r3, png_r3)
                aisle_wire = lab.rows()[rows_before_aisle:]
                require(len(aisle_wire) == 2, f"Expected 2 wire calls for aisle, got {len(aisle_wire)}")
                require(not aisle_wire[0]["isImageReq"] and aisle_wire[0]["refSha256s"] == [],
                        f"LLM rewrite received unexpected images: {aisle_wire[0]}")
                require(aisle_wire[1]["isImageReq"] and aisle_wire[1]["refSha256s"] == [
                    expected_assets["qingxi_summer"]["png"],
                    expected_assets["library_close"]["png"],
                ], f"aisle wire refs mismatch: {aisle_wire[1]['refSha256s']}")

                # 4) Budget cap=2 exhausted -> submitting duo MUST fail with 429 budget and 0 extra wire calls!
                rows_before_cap = len(lab.rows())
                try:
                    app.render("r2b-duo-over-cap", dict(orders["duo"], target=target))
                    raise AssertionError("Expected 429 budget when cap=2 exhausted")
                except common.Fault as err:
                    require(err.code == "budget" and err.status == 429,
                            f"Expected 429 budget, got {err.status} {err.code}")
                require(len(lab.rows()) == rows_before_cap, "Budget-blocked duo leaked a supplier call")

                # 5) Re-publish with fresh 1-scene budget cap=2 for duo (r4) and verify 3 ordered wire refs!
                plan_args = dict(flow=flow_doc["id"], rev=flow_doc["rev"],
                                 probeRun=app.db.route()[1]["probe"], scopeApproval=scope)
                plan2 = app.plan(plan_args)
                app.publish(dict(
                    plan_args, epoch=plan2["epoch"], approval=plan2["approval"],
                    grant=dict(cap=2, parallel=1, hours=1, acceptCost="count", acceptOutput="variable"),
                ))
                target2 = app.capabilities()["target"]
                require(target2["epoch"] > target["epoch"] and target2["mode"] == "external", "Expected new epoch")
                rows_before_duo = len(lab.rows())
                http, job_r4 = app.render("r2b-duo-01", dict(orders["duo"], target=target2))
                require(http == 202, f"Expected 202 for duo, got {http}")
                job_r4 = wait_run(app, job_r4["id"], public=True)
                require(job_r4["state"] == "delivered", f"duo did not deliver: {job_r4}")
                png_r4 = app.image(job_r4["id"], public=True)
                render.verify_png(job_r4, png_r4)
                duo_wire = lab.rows()[rows_before_duo:]
                require(len(duo_wire) == 2, f"Expected 2 wire calls for duo, got {len(duo_wire)}")
                require(not duo_wire[0]["isImageReq"] and duo_wire[0]["refSha256s"] == [],
                        f"duo LLM rewrite received images: {duo_wire[0]}")
                require(duo_wire[1]["isImageReq"] and duo_wire[1]["refSha256s"] == [
                    expected_assets["taozi_v2"]["png"],
                    expected_assets["qingxi_summer"]["png"],
                    expected_assets["library_wide"]["png"],
                ], f"duo wire refs mismatch: {duo_wire[1]['refSha256s']}")
                total_wire = len(lab.rows()) - before_rows

            audited = audit(home, orders, expected_assets)
            require(audited["apiCount"] == 2 and audited["unsettledActions"] == 0, "Audit check failed")
            return dict(
                protocol=protocol_name,
                wireCallsTotal=total_wire,
                trialWireCalls=2,
                aisleWireRefs=aisle_wire[1]["refSha256s"],
                aisleWireBodyBytes=aisle_wire[1].get("bodyBytes"),
                duoWireRefs=duo_wire[1]["refSha256s"],
                duoWireBodyBytes=duo_wire[1].get("bodyBytes"),
                emptyBlocked="asset_unavailable",
                budgetCapBlocked="budget",
                payloads=payloads,
                passed=True,
            )
        finally:
            os.environ.pop("ATELIER_TEST_CA", None)


def audit(home, orders=None, expected_assets=None):
    if orders is None or expected_assets is None:
        orders, expected_assets = load_baselines()
    db = common.plain(home / "atelier.sqlite")
    require(db.is_file() and not (home / "instance.json").exists(), "Stop this test workspace first")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        action_rows = con.execute(
            """SELECT id, run, node, seq, kind, connection, created, updated, state, spec, receipt, fault
               FROM external_actions ORDER BY rowid"""
        ).fetchall()
        actions_by_run = {}
        unsettled = 0
        for aid, run_id, node, seq, kind, conn_id, created, updated, state, spec_raw, receipt_raw, fault_raw in action_rows:
            spec = json.loads(spec_raw) if spec_raw else {}
            receipt = json.loads(receipt_raw) if receipt_raw else {}
            fault = json.loads(fault_raw) if fault_raw else None
            if state in ("sending", "unknown", "pending_review"):
                unsettled += 1
            entry = dict(
                actionHash=sha256(aid.encode()).hexdigest()[:12],
                node=node,
                seq=seq,
                kind=kind,
                protocol=spec.get("protocol", "openai"),
                model=spec.get("model"),
                state=state,
                created=created,
                updated=updated,
                requestId=receipt.get("requestId"),
                usage=receipt.get("usage") or {},
                refSha256s=[r["image"]["sha256"] for r in spec.get("refs", []) if isinstance(r, dict) and r.get("image")],
                faultCode=fault.get("code") if isinstance(fault, dict) else None,
            )
            actions_by_run.setdefault(run_id, []).append(entry)

        internal_rows = con.execute(
            "SELECT id, mode, flow, rev, release, state, created, updated FROM runs WHERE mode != 'api' ORDER BY rowid"
        ).fetchall()
        internal_runs = [
            dict(
                runHash=sha256(rid.encode()).hexdigest()[:12],
                mode=mode, flow=flow, rev=rev, release=release, state=state,
                created=created, updated=updated,
                externalActionsCount=len(actions_by_run.get(rid, [])),
                externalActions=actions_by_run.get(rid, []),
            )
            for rid, mode, flow, rev, release, state, created, updated in internal_rows
        ]

        api_rows = con.execute(
            "SELECT id, release, flow, state, body, result, created, updated FROM runs WHERE mode='api' ORDER BY rowid"
        ).fetchall()
        api_orders = []
        public_action_count = 0
        for rid, release, flow, state, raw, result_raw, created, updated in api_rows:
            body = json.loads(raw)
            scene = body["scene"]
            target = body["target"]
            require(scene["world_id"] == "demo" and scene["branch_id"] == "main", "Unexpected world/branch")
            result = json.loads(result_raw) if result_raw else {}
            image = result.get("image") or {}
            digest = image.get("sha256")
            original_bytes_verified = False
            if digest:
                matches = [f for f in home.rglob(digest + ".png") if f.is_file()]
                original_bytes_verified = bool(matches) and all(
                    sha256(f.read_bytes()).hexdigest() == digest for f in matches
                )

            details = [
                json.loads(p)["detail"]
                for (p,) in con.execute(
                    "SELECT payload FROM events WHERE run=? AND event='step' ORDER BY seq", (rid,)
                )
            ]
            selections = [d for d in details if isinstance(d, dict) and "selectedRefs" in d]
            selection = selections[0] if selections else {}
            chosen = selection.get("selectedRefs", [])
            missing = [m["reason"] for m in selection.get("missing", [])]
            scene_meta = next((d.get("sceneMeta") for d in details if isinstance(d, dict) and d.get("sceneMeta")), {})
            scene_name = "aisle" if scene["revision"] == 3 else "duo" if scene["revision"] == 4 else "other"
            body_no_target = {k: v for k, v in body.items() if k != "target"}
            fixture_match = (
                scene_name in orders
                and body_no_target == {k: v for k, v in orders[scene_name].items() if k != "target"}
            )
            refs_summary = [
                dict(
                    materialId=r["material_id"], materialVersion=r["material_version"],
                    entityId=r.get("entity_id"), purpose=r.get("purpose"),
                    variant=r.get("variant", ""), sha256=r["sha256"], bytes=r["bytes"],
                )
                for r in chosen
            ]
            run_actions = actions_by_run.get(rid, [])
            public_action_count += len(run_actions)
            api_orders.append(dict(
                sceneName=scene_name,
                runHash=sha256(rid.encode()).hexdigest()[:12],
                eventId=scene["event_id"],
                sceneId=scene["id"],
                revision=scene["revision"],
                perspective=body["camera"]["perspective"],
                observer=body["camera"].get("observer"),
                characters=body["characters"],
                request=body["request"],
                fixtureExceptTarget=fixture_match,
                workspaceShort=target["workspace_id"][:8],
                release=release,
                epoch=target["epoch"],
                mode=target["mode"],
                flow=flow,
                state=state,
                created=created,
                updated=updated,
                sha256=digest,
                bytes=image.get("bytes"),
                width=image.get("width"),
                height=image.get("height"),
                originalBytesVerified=original_bytes_verified,
                assetRetrieve=dict(
                    selectedRefs=refs_summary,
                    missing=missing,
                    observerEntityId=scene_meta.get("observerEntityId"),
                    pngBytesTotal=sum(r["bytes"] for r in refs_summary),
                ),
                externalActions=run_actions,
            ))

    return dict(
        apiCount=len(api_orders),
        orders=api_orders,
        publicExternalActions=public_action_count,
        internalExternalActions=sum(r["externalActionsCount"] for r in internal_runs),
        totalExternalActions=len(action_rows),
        unsettledActions=unsettled,
        internalRuns=internal_runs,
    )


def prepare_workspace(home):
    orders, expected_assets = load_baselines()
    os.environ["ATELIER_V2_HOME"] = str(home)
    os.environ.pop("ATELIER_TEST_SLOW_MS", None)
    os.environ.pop("ATELIER_TEST_CA", None)
    require(common.home_path() == home, "Workspace path mismatch")
    home.mkdir(exist_ok=False)
    common.mark_edition(home)
    with identity.Exclusive(home):
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
            imported_assets, entity_ids, binding_ids, flow_doc = import_assets_and_stage_flow(app, expected_assets)
            payloads = compute_wire_payload_metrics(app, orders)
            caps_before = app.capabilities()
            # Keep default sample (local, no lca.scene/1) until author configures & publishes scene_edit_r2 in GUI.
            require(caps_before["target"]["mode"] == "local" and "lca.scene/1" not in caps_before["schemas"],
                    "Stage B workspace must start un-published for lca.scene/1 until GUI setup")
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as reopened:
            caps_after = reopened.capabilities()
            require(caps_after == caps_before, "Target drifted on cold reopen")
            doc = reopened.db.flow("scene_edit_r2")
            require(doc["rev"] == flow_doc["rev"], "Draft flow missing after reopen")
            cfg = reopened.providers.configuration()
            require(len(cfg["connections"]) == 0, "Stage B workspace must start with 0 connections/keys")

    audited = audit(home, orders, expected_assets)
    require(audited["apiCount"] == 0 and audited["totalExternalActions"] == 0, "Expected clean zero-action Stage B workspace")
    return dict(
        workspacePath=str(home),
        workspaceShort=caps_after["target"]["workspace_id"][:8],
        initialPublished=caps_after,
        stagedDraft=dict(flowId="scene_edit_r2", name="第二轮图书馆参考编辑", rev=flow_doc["rev"]),
        entities=entity_ids,
        bindings=binding_ids,
        assets=imported_assets,
        wirePayloads=payloads,
        installRoot=root_identities(),
        connectionsConfigured=0,
        apiCount=0,
        totalExternalActions=0,
        coldReopen=True,
        readyForAuthorGuiSetup=True,
    )


def _lab_python():
    candidates = [
        Path(r"C:\Users\86130\AppData\Local\Microsoft\WindowsApps\python.exe"),
        Path(sys.executable),
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return sys.executable


def self_test():
    import http.client
    import subprocess as _sp

    peer_script = ROOT / "runs/20261217T143514Z-atelier-v2-p06-m31a/tests/p06_peer.py"
    require(peer_script.is_file(), f"Missing p06_peer.py at {peer_script}")

    class PeerClient:
        def __init__(self, work: Path):
            self.work = work
            self.key = "lab-" + "11223344" * 4
            self._proc = None
            self.info = None

        def __enter__(self):
            pki = self.work / "pki"
            info_file = self.work / "info.json"
            self._proc = _sp.Popen(
                [_lab_python(), "-B", "-X", "utf8", str(peer_script), "--pki-dir", str(pki), "--info-file", str(info_file)],
                cwd=self.work, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if info_file.is_file():
                    self.info = json.loads(info_file.read_text("utf-8"))
                    break
                time.sleep(0.05)
            require(self.info is not None, "p06_peer failed to start")
            self.ca = Path(self.info["caPem"])
            self.base = f"https://127.0.0.1:{self.info['peerPort']}/v1beta"
            self.openai_base = f"https://127.0.0.1:{self.info['peerPort']}/v1"
            return self

        def rows(self):
            conn = http.client.HTTPConnection("127.0.0.1", self.info["ctrlPort"], timeout=5)
            try:
                conn.request("GET", "/")
                res = conn.getresponse()
                data = json.loads(res.read().decode("utf-8"))
                return data["records"]
            finally:
                conn.close()

        def __exit__(self, *_):
            if self.info:
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", self.info["ctrlPort"], timeout=3)
                    conn.request("POST", "/stop", body=b"{}", headers={"Content-Type": "application/json"})
                    conn.getresponse().read()
                    conn.close()
                except Exception:
                    pass
            if self._proc:
                try:
                    self._proc.wait(timeout=5)
                except Exception:
                    self._proc.kill()

    orders, expected_assets = load_baselines()
    with tempfile.TemporaryDirectory(prefix="r2b-peer-", dir=INSTALL / ".local") as lab_root:
        with PeerClient(Path(lab_root)) as lab:
            g_res = run_loopback_protocol_check(
                capabilities.GOOGLE, lab.base, lab.key,
                "gemini-3.5-flash", "gemini-3.1-flash-image",
                lab.ca, orders, expected_assets, lab,
            )
            o_res = run_loopback_protocol_check(
                capabilities.OPENAI, lab.openai_base, lab.key,
                "gpt-4o-mini", "gpt-image-1",
                lab.ca, orders, expected_assets, lab,
            )
    return dict(google=g_res, openai=o_res, realSupplierCalls=0, passed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--self-test", action="store_true")
    modes.add_argument("--prepare", metavar="RUN")
    modes.add_argument("--audit", metavar="RUN")
    args = parser.parse_args()
    if args.self_test:
        result = self_test()
    else:
        run = args.prepare or args.audit
        require(re.fullmatch(r"r2b-[a-z0-9_-]{2,20}", run), "Stage B run name must match r2b-[a-z0-9_-]{2,20}")
        home = INSTALL / "data" / ("wv04b-" + run)
        if args.audit:
            os.environ["ATELIER_V2_HOME"] = str(home)
            require(home.is_dir() and common.home_path() == home, "Missing Stage B workspace")
            with identity.Exclusive(home):
                result = audit(home)
        else:
            result = prepare_workspace(home)
    print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
