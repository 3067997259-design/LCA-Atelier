"""Offline, disposable M3.1 import and selection check. Does not publish or order."""
import base64
import json
import os
import sys
import tempfile
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "runs/library-round2-reference/Library-Round2"
FIXTURE = Path("docs/atelier-v2-lca-contract/fixtures.json")
LCA = Path(sys.argv[1]) if len(sys.argv) == 2 else Path("D:/lca-wv04a")
sys.path.insert(0, str(ROOT / "v2-m31/v2"))
from atelier2 import common, identity, semantics, studio, transport
from PIL import Image

# Names and purposes are fixed independently of the package to catch mislabelling.
SLOTS = {
    "qingxi_summer": ("qingxi", "actor", "summer", "晴汐", "qingxi-summer.png"),
    "taozi_v2": ("taozi", "actor", "", "桃子", "taozi-v2.webp"),
    "library_wide": ("library", "wide", "", "图书馆", "library-wide.png"),
    "library_close": ("library", "close", "", "图书馆", "library-close.png"),
}


def check(ok, context):
    if not ok:
        raise ValueError(context)


def inspect_pack():
    manifest = (PACK / "manifest.json").read_bytes()
    check(sha256(manifest).hexdigest() == "b56a66260f67be72150cda222dc70fc142f3b6039efa021a80923eaf41b7c0fb",
          "Changed package. Review the new version before updating this baseline.")
    refs = json.loads(manifest)["refs"]
    check(len(refs) == 4 and {r["id"] for r in refs} == set(SLOTS), "Unexpected reference set")
    with ZipFile(PACK.with_suffix(".zip")) as archive:
        files = {p.relative_to(PACK.parent).as_posix(): p for p in PACK.rglob("*") if p.is_file()}
        check(len(archive.namelist()) == len(files) and set(archive.namelist()) == set(files), "Archive members")
        for name, path in files.items():
            check(archive.read(name) == path.read_bytes(), f"Archive differs at {name}")
    for row in refs:
        key = row["id"]
        who, role, variant, _, filename = SLOTS[key]
        check((row["externalId"], row["purpose"], row["variant"]) == (who, role, variant), key)
        check(row["file"] == "references/" + filename, key)
        path = PACK / row["file"]
        check(sha256(path.read_bytes()).hexdigest() == row["sha256"], key)
        with Image.open(path) as image:
            image.load()
            check(image.n_frames == 1 and list(image.size) == row["dimensions"], key)
        if who == "library":
            check(sha256((PACK / row["source"]).read_bytes()).hexdigest() == row["sourceSha256"], key)
    check((PACK / "references/qingxi-summer.png").read_bytes() ==
          (ROOT / "runs/qingxi-round2-review/Qingxi-v02/01-actor/qingxi-summer.png").read_bytes(), "Qingxi v02")
    check((PACK / "references/taozi-v2.webp").read_bytes() ==
          (LCA / "art/design-sheet/design-sheet-v2.webp").read_bytes(), "Taozi v2")
    raw = (ROOT / FIXTURE).read_bytes()
    check(sha256(raw).hexdigest() == "9db9b90dd02c95b39b314d44404850986fd89d23df8b8641e76f5719047b708a"
          and raw == (LCA / "scripts/fixtures/atelier-rc1/fixtures.json").read_bytes(), "RC1 drift")
    orders = json.loads(raw)["orders"]
    orders["library_empty"] = deepcopy(orders["empty"])
    orders["library_empty"]["scene"].update(place="library", time="午后", event_id="evt-library-light")
    return orders, len(files)


def bind(app, key):
    who, role, variant, label, filename = SLOTS[key]
    raw = (PACK / "references" / filename).read_bytes()
    mat = app.providers.import_material(dict(id=key, label=label + " " + role, purpose=role,
                                            data=base64.b64encode(raw).decode("ascii")))
    app.providers.check_material(mat)
    if role != "close":
        app.semantic.save_entity(dict(id="ent_" + who, kind="character" if role == "actor" else "place",
                                      name=label, world_id="demo", externalMappings=[dict(externalId=who, branchId="main")]))
    app.semantic.save_binding(dict(id="bind_" + key, entity_id="ent_" + who, material_id=key,
                                   material_version=mat["version"], purpose=role, variant=variant, status="default"))
    return dict(id=key, original=mat["image"]["original"], png=mat["image"]["sha256"], bytes=mat["image"]["bytes"])


def verify(app, orders, close):
    with app.db.tx(False) as tx:
        scope = semantics.build_live_scope(app.db, tx)
    expected = dict(empty=[], library_empty=["library_wide"],
                    aisle=["qingxi_summer", "library_close" if close else "library_wide"],
                    duo=["taozi_v2", "qingxi_summer", "library_wide"])
    rows = []
    for name, ids in expected.items():
        out = semantics.resolve_scene(orders[name], scope, draft_mode=True)
        selected = out["selectedRefs"]
        reasons = [m["reason"] for m in out["missing"]]
        check(not out["blockingFault"] and not out["ambiguities"], name)
        actual = [r["material_id"] for r in selected]
        check(actual == ids, name)
        check(reasons == (["close_missing_fallback_wide"] if name == "aisle" and not close else []), name)
        for ref in selected:
            check(ref["variant"] == SLOTS[ref["material_id"]][2], "Wrong outfit")
            data = app.providers.fetch_material(ref["material_id"], ref["material_version"])
            check(sha256(data).hexdigest() == ref["sha256"] and len(data) == ref["bytes"], "Stored PNG drift")
        if name == "aisle":
            check(out["sceneMeta"]["observerEntityId"] == "ent_taozi", "Observer drift")
        rows.append(dict(case=name, closeAvailable=close, selected=actual, missing=reasons,
                         pngBytes=sum(r["bytes"] for r in selected)))
    return rows, scope


def main():
    orders, members = inspect_pack()
    with tempfile.TemporaryDirectory(prefix="lcarm2-") as tmp:
        home = Path(tmp).resolve() / "local"
        os.environ["ATELIER_V2_HOME"] = str(home)
        check(common.home_path() == home, "Wrong workspace")
        home.mkdir()
        common.mark_edition(home)
        with identity.Exclusive(home), patch.object(transport, "submit", side_effect=RuntimeError("offline")) as send:
            with closing(studio.Studio(home, identity.Identity(home).stamp)) as app:
                assets = [bind(app, k) for k in ("qingxi_summer", "taozi_v2", "library_wide")]
                rows, _ = verify(app, orders, False)
                assets.append(bind(app, "library_close"))
            with closing(studio.Studio(home, identity.Identity(home).stamp)) as reopened:
                extra, scope = verify(reopened, orders, True)
                rows.extend(extra)
                wrong = deepcopy(orders["aisle"])
                next(c for c in wrong["characters"] if c["id"] == "qingxi")["outfit"] = "winter"
                failures = {}
                for name, body, cap, code in (("unsupportedOutfit", wrong, 3, "asset_unavailable"),
                                              ("onlyTwoReferences", orders["duo"], 2, "provider_refs")):
                    fault = semantics.resolve_scene(body, scope, draft_mode=True, max_model_refs=cap)["blockingFault"]
                    check(fault and fault["code"] == code, name)
                    failures[name] = code
                with reopened.db.tx(False) as tx:
                    check(tx.execute("SELECT COUNT(*) FROM runs WHERE mode='api'").fetchone()[0] == 0, "Unexpected API job")
                    check(tx.execute("SELECT COUNT(*) FROM external_actions").fetchone()[0] == 0, "Unexpected action")
            send.assert_not_called()
    print(json.dumps(dict(scope="M3.1 temporary draft only", archiveMembers=members,
                          zipSha256=sha256(PACK.with_suffix(".zip").read_bytes()).hexdigest(), assets=assets, cases=rows,
                          blockedAsExpected=failures, apiJobs=0, externalActions=0, passed=True), indent=2))


if __name__ == "__main__":
    main()
