"""Prepare and audit a NEW M3.1 Round 2 Stage A workspace using the 4 real references.

Offline only during --prepare / --audit / --self-test. Never modifies preflight-1218,
daily workspaces, or external providers. Must run with v2-m31 bundled Python (-I -B -X utf8).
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
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
PACK = ROOT / "runs/library-round2-reference/Library-Round2"
CHECK_JSON = ROOT / "docs/atelier-v2-lca-round2-check.json"
FIXTURE = ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
sys.path.insert(0, str(PRODUCT))

from PIL import Image
from atelier2 import common, identity, studio, transport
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


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def load_baselines():
    manifest_raw = (PACK / "manifest.json").read_bytes()
    require(sha256(manifest_raw).hexdigest() == MANIFEST_SHA256,
            "Library-Round2 manifest changed. Re-review before running.")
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


def wait_run(app, run_id, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = app.status(run_id, public=False)
        if not st["pending"]:
            return st
        time.sleep(0.05)
    raise RuntimeError(f"Timeout waiting for internal run {run_id}")


def bootstrap(app, orders, expected_assets):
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
        require(mat["image"]["original"] == exp["original"], f"Imported original mismatch: {key}")
        require(mat["image"]["sha256"] == exp["png"], f"Normalized PNG sha256 mismatch: {key}")
        require(mat["image"]["bytes"] == exp["bytes"], f"Normalized PNG bytes mismatch: {key}")
        # Read back normalized PNG bytes from provider store and verify sha256
        stored_png = app.providers.fetch_material(mat["id"], mat["version"])
        require(sha256(stored_png).hexdigest() == exp["png"] and len(stored_png) == exp["bytes"],
                f"Stored material readback mismatch: {key}")
        imported_assets.append(dict(
            id=key,
            version=mat["version"],
            original=mat["image"]["original"],
            png=mat["image"]["sha256"],
            bytes=mat["image"]["bytes"],
        ))
        ent_id = "ent_" + who
        if ent_id not in created_entities:
            app.semantic.save_entity(dict(
                id=ent_id,
                kind=kind,
                name=label,
                world_id="demo",
                externalMappings=[dict(externalId=who, branchId="main")],
            ))
            created_entities.add(ent_id)
            entity_ids.append(ent_id)
        bind_id = "bind_" + key
        app.semantic.save_binding(dict(
            id=bind_id,
            entity_id=ent_id,
            material_id=mat["id"],
            material_version=mat["version"],
            purpose=purpose,
            variant=variant,
            status="default",
        ))
        binding_ids.append(bind_id)

    require(len(entity_ids) == 3 and len(binding_ids) == 4, "Expected 3 entities and 4 bindings")

    # Run a local preview trial on scene_local with the aisle scene (no target) before publishing.
    aisle_trial = {k: v for k, v in orders["aisle"].items() if k != "target"}
    preview = app.preview(dict(flow="scene_local", rev=1, sceneBody=aisle_trial))
    preview_done = wait_run(app, preview["id"])
    require(preview_done["state"] == "delivered", f"scene_local preview failed: {preview_done}")
    preview_res = preview_done.get("orderResolution") or {}
    require([r["material_id"] for r in preview_res.get("selectedRefs", [])] == ["qingxi_summer", "library_close"],
            "Preview selectedRefs mismatch")
    require(not preview_res.get("missing"), "Preview had unexpected missing refs")

    scope = dict(worlds=["demo"], branches=["main"], entityIds=entity_ids, bindingIds=binding_ids)
    args = dict(flow="scene_local", rev=1, probeRun=preview_done["id"], scopeApproval=scope)
    plan = app.plan(args)
    require(plan["mode"] == "local" and not plan["external"] and "lca.scene/1" in plan["schemas"],
            "Expected local scene_local release plan")
    require(plan["canPublish"] is True, "Plan not publishable")
    app.publish(dict(args, epoch=plan["epoch"], approval=plan["approval"]))
    return imported_assets, preview_done["id"]


def verify_release(app, orders, expected_assets):
    caps = app.capabilities()
    render.check_capabilities(caps)
    target = caps["target"]
    require(caps["protocol"] == "atelier.render/1" and caps["workflow"] == "lca-scene", "Bad protocol/workflow")
    require(target["mode"] == "local" and "lca.scene/1" in caps["schemas"], "Not local RC1")
    _, release = app.db.route()
    bundle = release["bundle"]
    require(release["flow"] == "scene_local" and not bundle["lock"].get("providers"), "Unexpected release flow")
    scope = bundle["lock"]["releaseScope"]
    require(scope["allowedWorlds"] == ["demo"] and scope["allowedBranches"] == ["main"], "Wrong world/branch scope")
    require(sorted(scope["entities"].keys()) == ["ent_library", "ent_qingxi", "ent_taozi"], "Wrong entity scope")
    require(sorted(scope["bindings"].keys()) == [
        "bind_library_close", "bind_library_wide", "bind_qingxi_summer", "bind_taozi_v2"
    ], "Wrong binding scope")

    expected = {
        "empty": ([], 0),
        "aisle": (["qingxi_summer", "library_close"], 1892947),
        "duo": (["taozi_v2", "qingxi_summer", "library_wide"], 13497895),
    }
    for name, (mat_ids, total_bytes) in expected.items():
        body = dict(orders[name], target=target)
        res = app._resolve_for_graph(bundle["graph"], body, scope=scope, draft_mode=False)
        require(not res["blockingFault"] and not res["ambiguities"], f"{name} blocked: {res}")
        refs = res["selectedRefs"]
        require([r["material_id"] for r in refs] == mat_ids, f"{name} wrong refs: {refs}")
        require(res["missing"] == [], f"{name} unexpected missing: {res['missing']}")
        require(sum(r["bytes"] for r in refs) == total_bytes, f"{name} bytes mismatch")
        for ref in refs:
            exp = expected_assets[ref["material_id"]]
            require(ref["sha256"] == exp["png"] and ref["bytes"] == exp["bytes"], f"{name} ref digest drift")
        if name == "aisle":
            require(res["sceneMeta"]["observerEntityId"] == "ent_taozi", "Observer mismatch")
            require(refs[0]["variant"] == "summer" and refs[1]["purpose"] == "close", "aisle slot mismatch")
        if name == "duo":
            require(refs[0]["purpose"] == "actor" and refs[1]["variant"] == "summer" and refs[2]["purpose"] == "wide",
                    "duo slot mismatch")
    return target


def exercise_two(app, orders, target):
    images = {}
    for name in ("aisle", "duo"):
        key = "self-test-r2-" + name
        body = dict(orders[name], target=target)
        http, job = app.render(key, body)
        require(http == 202, f"Expected 202 for {name}")
        receipt = {}
        render.check_job(job, receipt, expected_scene=True, expected_target=target)
        deadline = time.monotonic() + 30
        while job["pending"] and time.monotonic() < deadline:
            time.sleep(0.05)
            job = app.status(job["id"], public=True)
        render.check_job(job, receipt, expected_scene=True, expected_target=target)
        require(job["state"] == "delivered", f"{name} did not deliver")
        require(app.lookup(key, body)["id"] == job["id"], "lookup mismatch")
        require(app.render(key, body)[0] == 200, "replay created new order")
        png = app.image(job["id"], public=True)
        images[name] = render.verify_png(job, png)["sha256"]
    require(len(set(images.values())) == 2, "Expected distinct previews")
    return images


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


def audit(home, orders=None, expected_assets=None):
    if orders is None or expected_assets is None:
        orders, expected_assets = load_baselines()
    db = common.plain(home / "atelier.sqlite")
    require(db.is_file() and not (home / "instance.json").exists(), "Stop this test workspace first")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        actions = con.execute("SELECT count(*) FROM external_actions").fetchone()[0]
        require(actions == 0, "Unexpected external action recorded")

        internal_rows = con.execute(
            "SELECT id, mode, flow, rev, release, state, created, updated FROM runs WHERE mode != 'api' ORDER BY rowid"
        ).fetchall()
        internal_runs = [
            dict(runHash=sha256(rid.encode()).hexdigest()[:12], mode=mode, flow=flow, rev=rev,
                 release=release, state=state, created=created, updated=updated)
            for rid, mode, flow, rev, release, state, created, updated in internal_rows
        ]

        api_rows = con.execute(
            "SELECT id, release, flow, state, body, result, created, updated FROM runs WHERE mode='api' ORDER BY rowid"
        ).fetchall()
        api_orders = []
        for rid, release, flow, state, raw, result_raw, created, updated in api_rows:
            body = json.loads(raw)
            scene = body["scene"]
            target = body["target"]
            require(target["mode"] == "local" and scene["world_id"] == "demo" and scene["branch_id"] == "main",
                    "Unexpected API scope")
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
            require(len(selections) == 1, f"Expected single AssetRetrieve record for {rid}")
            selection = selections[0]
            chosen = selection["selectedRefs"]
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
                    materialId=r["material_id"],
                    materialVersion=r["material_version"],
                    entityId=r.get("entity_id"),
                    purpose=r.get("purpose"),
                    variant=r.get("variant", ""),
                    sha256=r["sha256"],
                    bytes=r["bytes"],
                )
                for r in chosen
            ]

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
            ))

    return dict(
        apiCount=len(api_orders),
        orders=api_orders,
        internalRuns=internal_runs,
        externalActions=actions,
    )


def create(home, test=False):
    orders, expected_assets = load_baselines()
    os.environ["ATELIER_V2_HOME"] = str(home)
    os.environ.pop("ATELIER_TEST_SLOW_MS", None)
    require(common.home_path() == home, "Workspace path mismatch")
    home.mkdir(exist_ok=False)
    common.mark_edition(home)
    with identity.Exclusive(home), patch.object(
        transport, "submit", side_effect=RuntimeError("External transport forbidden")
    ) as send:
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
            imported_assets, preview_run_id = bootstrap(app, orders, expected_assets)
            target = verify_release(app, orders, expected_assets)
            images = exercise_two(app, orders, target) if test else {}
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as reopened:
            require(verify_release(reopened, orders, expected_assets) == target, "Target drifted on cold reopen")
            for name, digest in images.items():
                original = reopened.lookup("self-test-r2-" + name, dict(orders[name], target=target))
                require(sha256(reopened.image(original["id"], public=True)).hexdigest() == digest, "Reclaim mismatch")
        send.assert_not_called()

    result = audit(home, orders, expected_assets)
    require(result["apiCount"] == (2 if test else 0), "Unexpected public order count")
    return dict(
        result,
        workspaceShort=target["workspace_id"][:8],
        mode=target["mode"],
        release=target["release"],
        epoch=target["epoch"],
        protocol="atelier.render/1",
        workflow="lca-scene",
        schema="lca.scene/1",
        coldReopen=True,
        previewTrialRunHash=sha256(preview_run_id.encode()).hexdigest()[:12],
        assets=imported_assets,
        installRoot=root_identities(),
        supplierTransportCalls=send.call_count,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--self-test", action="store_true")
    modes.add_argument("--prepare", metavar="RUN")
    modes.add_argument("--audit", metavar="RUN")
    args = parser.parse_args()
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix="r2a-", dir=INSTALL / ".local") as folder:
            result = create(Path(folder) / "isolated", test=True)
    else:
        run = args.prepare or args.audit
        require(re.fullmatch(r"[a-z0-9_-]{3,24}", run), "Invalid run name")
        home = INSTALL / "data" / ("wv04b-" + run)
        if args.audit:
            os.environ["ATELIER_V2_HOME"] = str(home)
            require(home.is_dir() and common.home_path() == home, "Missing test workspace")
            with identity.Exclusive(home):
                result = audit(home)
        else:
            result = create(home)
    print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
