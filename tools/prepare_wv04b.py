"""Prepare a NEW M3.1 synthetic workspace offline. No server, LCA, or supplier.

Run with v2-m31's bundled Python (-I -B -X utf8). The self-test uses a
disposable workspace. --prepare never puts a public order in the new book.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "v2-m31"
PRODUCT = INSTALL / "v2"
FIXTURE = ROOT / "docs/atelier-v2-lca-contract/fixtures.json"
sys.path.insert(0, str(PRODUCT))

from PIL import Image
from atelier2 import common, identity, studio, transport
import render


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fixtures():
    raw = FIXTURE.read_bytes()
    require(sha256(raw).hexdigest() == "9db9b90dd02c95b39b314d44404850986fd89d23df8b8641e76f5719047b708a",
            "RC1 fixture changed. Review before proceeding.")
    return json.loads(raw)["orders"]


def bootstrap(app):
    # G09 synthetic colour fixtures, with no original character art or private files.
    entries = [
        ("taozi", "桃子", "actor", "", (70, 155, 225)),
        ("qingxi", "晴汐", "actor", "summer", (245, 145, 75)),
        ("library", "图书馆", "wide", "", (60, 145, 95)),
    ]
    scope = dict(worlds=["demo"], branches=["main"], entityIds=[], bindingIds=[])
    for key, name, purpose, outfit, color in entries:
        data = BytesIO()
        Image.new("RGB", (128, 128), color).save(data, "PNG")
        mat = app.providers.import_material(dict(
            id="test_" + key, label=name, purpose=purpose,
            data=base64.b64encode(data.getvalue()).decode("ascii")))
        entity = app.semantic.save_entity(dict(
            id="ent_" + key, kind="place" if purpose == "wide" else "character",
            name=name, world_id="demo", externalMappings=[dict(externalId=key, branchId="main")]))
        binding = app.semantic.save_binding(dict(
            id="bind_" + key, entity_id=entity["id"], material_id=mat["id"],
            material_version=mat["version"], purpose=purpose, variant=outfit, status="default"))
        scope["entityIds"].append(entity["id"])
        scope["bindingIds"].append(binding["id"])
    args = dict(flow="scene_local", rev=1, scopeApproval=scope)
    plan = app.plan(args)
    require(plan["mode"] == "local" and not plan["external"] and "lca.scene/1" in plan["schemas"],
            "Expected a local scene workflow")
    app.publish(dict(args, epoch=plan["epoch"], approval=plan["approval"]))


def verify_release(app, samples):
    caps = app.capabilities()
    render.check_capabilities(caps)
    target = caps["target"]
    require(target["mode"] == "local" and "lca.scene/1" in caps["schemas"], "Not local RC1")
    _, release = app.db.route()
    bundle = release["bundle"]
    require(release["flow"] == "scene_local" and not bundle["lock"].get("providers"), "Unexpected flow")
    scope = bundle["lock"]["releaseScope"]
    require(scope["allowedWorlds"] == ["demo"] and scope["allowedBranches"] == ["main"], "Wrong scope")
    expected = {"empty": [], "aisle": ["test_qingxi", "test_library"],
                "duo": ["test_taozi", "test_qingxi", "test_library"]}
    for name, materials in expected.items():
        body = dict(samples[name], target=target)
        res = app._resolve_for_graph(bundle["graph"], body, scope=scope, draft_mode=False)
        require(not res["blockingFault"], f"{name} blocked: {res['blockingFault']}")
        require([r["material_id"] for r in res["selectedRefs"]] == materials, f"{name} wrong references")
        if name == "aisle":
            require(res["sceneMeta"]["observerEntityId"] == "ent_taozi"
                    and res["selectedRefs"][0]["variant"] == "summer"
                    and any(m["reason"] == "close_missing_fallback_wide" for m in res["missing"]),
                    "POV, summer outfit or close-up fallback mismatch")
    return target


def exercise(app, samples, target):
    images = {}
    for name in ("empty", "aisle", "duo"):
        key = "self-test-" + name
        body = dict(samples[name], target=target)
        http, job = app.render(key, body)
        require(http == 202, "Expected a new order")
        receipt = {}
        render.check_job(job, receipt, expected_scene=True, expected_target=target)
        deadline = time.monotonic() + 30
        while job["pending"] and time.monotonic() < deadline:
            time.sleep(0.05)
            job = app.status(job["id"], public=True)
        render.check_job(job, receipt, expected_scene=True, expected_target=target)
        require(job["state"] == "delivered", f"{name} failed")
        require(app.lookup(key, body)["id"] == job["id"], "lookup mismatch")
        require(app.render(key, body)[0] == 200, "same key replay created another order")
        png = app.image(job["id"], public=True)
        images[name] = render.verify_png(job, png)["sha256"]
    require(len(set(images.values())) == 3, "Expected distinct scene cards")
    return images


def audit(home):
    # Only the new synthetic database, only while stopped. No authentication material.
    db = common.plain(home / "atelier.sqlite")
    require(db.is_file() and not (home / "instance.json").exists(), "Stop this test workspace first")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        actions = con.execute("SELECT count(*) FROM external_actions").fetchone()[0]
        rows = con.execute("""SELECT id,release,state,body,result FROM runs
                               WHERE mode='api' ORDER BY rowid""").fetchall()
        orders = []
        for rid, release, state, raw, result in rows:
            body = json.loads(raw)
            scene = body["scene"]
            target = body["target"]
            require(target["mode"] == "local" and scene["world_id"] == "demo"
                    and scene["branch_id"] == "main", "Unexpected API scope")
            image = (json.loads(result) if result else {}).get("image") or {}
            orders.append(dict(runHash=sha256(rid.encode()).hexdigest()[:12], revision=scene["revision"],
                               workspaceShort=target["workspace_id"][:8], epoch=target["epoch"],
                               release=release, state=state, sha256=image.get("sha256")))
    require(actions == 0, "Unexpected external action recorded")
    return dict(apiCount=len(orders), orders=orders, externalActions=actions)


def create(home, test=False):
    samples = fixtures()
    os.environ["ATELIER_V2_HOME"] = str(home)
    os.environ.pop("ATELIER_TEST_SLOW_MS", None)
    require(common.home_path() == home, "Workspace path mismatch")
    home.mkdir(exist_ok=False)
    common.mark_edition(home)
    with identity.Exclusive(home), patch.object(transport, "submit", side_effect=RuntimeError("External transport forbidden")) as send:
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
            bootstrap(app)
            target = verify_release(app, samples)
            images = exercise(app, samples, target) if test else {}
        with closing(studio.Studio(home, identity.Identity(home).stamp)) as reopened:
            require(verify_release(reopened, samples) == target, "Target drifted on cold reopen")
            for name, digest in images.items():
                original = reopened.lookup("self-test-" + name, dict(samples[name], target=target))
                require(sha256(reopened.image(original["id"], public=True)).hexdigest() == digest, "Reclaim mismatch")
        send.assert_not_called()
    result = audit(home)
    require(result["apiCount"] == (3 if test else 0), "Unexpected public order count")
    return dict(result, workspaceShort=target["workspace_id"][:8], mode=target["mode"],
                release=target["release"], epoch=target["epoch"], coldReopen=True,
                scenes=["empty", "aisle", "duo"], supplierTransportCalls=send.call_count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--self-test", action="store_true")
    modes.add_argument("--prepare", metavar="RUN")
    modes.add_argument("--audit", metavar="RUN")
    args = parser.parse_args()
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix="wv04b-", dir=INSTALL / ".local") as folder:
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
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
