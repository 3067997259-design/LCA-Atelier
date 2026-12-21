"""Offline E2E of local scene runs, cropped assets and simulated adoption decisions.

The oracle compares every protected row directly with the original archive PNG.
This test deliberately never submits a proposal, records an author vote, or opens a network connection.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2.backup import backup
from atelier2.common import Fault, mark_edition
from atelier2.identity import Identity
from atelier2.migration import restore
from atelier2.scene_patch import PatchLab, adoption
from atelier2.studio import Studio


def require(value, message):
    if not value:
        raise AssertionError(message)


def rejected(call, code):
    try:
        call()
    except Fault as error:
        require(error.code == code, f"expected {code}, got {error.code} ({error})")
        return error.code
    raise AssertionError("unexpected success, expected " + code)


def fingerprint(blob):
    return sha256(blob).hexdigest()


def source_hashes():
    paths = [Path(__file__), *(ROOT/"atelier2"/name for name in
             ("scene_patch.py", "scene_records.py", "scene_service.py", "proof_nodes.py", "scenelab.py",
              "scenelab_model.py", "scenelab_draw.py", "scenelab_compile.py", "scenelab_geometry.py"))]
    return {p.name: fingerprint(p.read_bytes()) for p in paths}


@contextmanager
def workspace(home):
    if not home.exists():
        home.mkdir()
        mark_edition(home)
    studio = Studio(home, Identity(home).stamp)
    try:
        yield studio, PatchLab(studio)
    finally:
        studio.close()


def draw(studio, project, shot):
    start = time.monotonic()
    spec = dict(flow="shot_card", rev=1, scene=dict(id=project, rev=1, shot=shot, variant="C"))
    plan = studio.estimate(spec)
    require(not plan["actions"] and plan["count"] == 0, "not a local scene")
    item = studio.preview(spec)
    while item["state"] in ("running", "queued") and time.monotonic()-start < 75:
        time.sleep(.08)
        item = studio.status(item["id"])
    require(item["state"] == "delivered", f"run {shot}: {item.get('code')} {item.get('error')}")
    record = studio.db.item(item["id"], trace=True)
    require(not record["bundle"]["lock"].get("providers") and not studio.providers.actions(item["id"]),
            "found provider calls")
    nodes = [(step["id"], step["type"]) for step in record["trace"] if step["status"] == "completed"]
    require(any(k.endswith(".ShotPaint") for _, k in nodes), "no local drawing")
    return dict(run=item["id"], project=project, shot=shot, sha256=item["sha256"],
                seconds=round(time.monotonic()-start, 4), completed=nodes,
                workflow=record["flow"], flowRev=record["rev"], sceneDigest=plan["scenePlan"]["digest"])


def rgb(data):
    with Image.open(BytesIO(data)) as png:
        require(png.format == "PNG", "unexpected image format")
        return png.convert("RGBA")


def ref(row):
    return dict(id=row["id"], rev=row["rev"])


def raw(api, row, part="result"):
    entry = api.image(dict(**ref(row), part=part))
    png = base64.b64decode(entry["png"], validate=True)
    require(fingerprint(png) == entry["sha256"] == row[part]["sha256"], "asset hash mismatch")
    return png


def compare(original, api, row):
    x, y, w, h = row["box"]
    with rgb(original) as src, rgb(raw(api, row)) as dst, rgb(raw(api, row, "crop")) as crop, \
            rgb(raw(api, row, "image")) as edit:
        require(src.size == dst.size and crop.size == edit.size == (w, h), "wrong dimensions")
        width, height = src.size
        before, after, patch, changed = src.tobytes(), dst.tobytes(), crop.tobytes(), edit.tobytes()
        frozen, altered = sha256(), 0
        for r in range(height):
            a, b = r*width*4, (r+1)*width*4
            left, right = a+4*x, a+4*(x+w)
            if y <= r < y+h:
                slot = (r-y)*w*4
                require(before[left:right] == patch[slot:slot+w*4], f"crop drift at row {r}")
                require(after[left:right] == changed[slot:slot+w*4], f"paste drift at row {r}")
                altered += sum(before[i:i+4] != after[i:i+4] for i in range(left, right, 4))
                protected = ((a, left), (right, b))
            else:
                protected = ((a, b),)
            for start, end in protected:
                require(before[start:end] == after[start:end], f"protected row changed at {r}")
                frozen.update(after[start:end])
        require(altered == row["changedPixels"] and row["protectedPixels"] == width*height-w*h,
                "server pixel count disagrees")
        return dict(rev=row["rev"], operation=row["op"], box=row["box"], result=row["result"]["sha256"],
                    editedPixels=altered, protectedPixels=width*height-w*h, protectedDifferences=0,
                    protectedRGBA=frozen.hexdigest(), crop=row["crop"]["sha256"], edited=row["image"]["sha256"])


def decide(api, run):
    state0 = api.adoption(dict(run=run))
    require(not state0["seen"] and state0["state"] == "unrated" and state0["adopted"] is None,
            "merely inspecting a patch wrote a decision")
    rejected(lambda: api.adopt(dict(run=run, rev=0, source="simulated", state="withdrawn")), "adoption_choice")
    rejected(lambda: api.adopt(dict(run=run, rev=0, source="anonymous", state="viewed")), "adoption_source")
    states = ["viewed", "declined", "withdrawn", "adopted", "withdrawn", "declined"]
    for rev, state in enumerate(states):
        data = dict(run=run, rev=rev, source="simulated", state=state, note="合成验收")
        row = api.adopt(data)
        require(row["rev"] == rev+1 and row["source"] == "simulated" and row["seen"], "bad choice")
        require(row["adopted"] is {"declined": False, "adopted": True}.get(state), "wrong tri-state")
        require([e["state"] for e in row["history"]] == states[:rev+1][::-1], "wrong history")
        rejected(lambda: api.adopt(data), "conflict")
        if state in ("adopted", "declined"):
            rejected(lambda: api.adopt(dict(data, rev=rev+1, state="viewed")), "adoption_choice")
    with api.db.tx(False) as tx:
        require(adoption(api.db, tx, run) == row, "comparison lookup differs from author API")
    return row


def no_actions(db):
    with db.tx(False) as tx:
        return tx.execute("SELECT count(*) FROM external_actions").fetchone()[0] == 0


def run(folder, out):
    start = time.monotonic()
    sources = source_hashes()
    evidence = {}
    cases = {}
    report = dict(sources=sources, cases=cases, type="fresh author-only local Studio, actual NodeTool")
    home = folder/"studio"
    with workspace(home) as (studio, api):
        require(set(api.handlers()) == {"/api/patch/"+m for m in (
            "new", "list", "get", "image", "revise", "switch", "revoke", "proposal", "adopt", "adoption")},
            "unexpected handler inventory")
        lab = studio.scenes.lab
        library = lab.new(dict(id="books", sample="library"))
        lab.copy(dict(id="books", rev=1, newId="other_books", branch="other-world"))
        prev = draw(studio, "books", "take")
        current = draw(studio, "books", "offer")
        other = draw(studio, "other_books", "offer")
        report["runs"] = [prev, current, other]
        cases["sourceRoute"] = dict(runs=3, providerActions=0)
        run_id = current["run"]
        src = studio.db.item(run_id, trace=True)
        original = studio.archive.data(src["result"]["image"])
        require(fingerprint(original) == current["sha256"], "original SHA mismatch")
        params = dict(run=run_id, name="甲册 · 青瓷封面", box=[565, 390, 68, 47],
                      target="copy-a", note="按第三镜绘图记录框选，保留蜂蜜色袖口。")
        cases["rejections"] = {}
        errors = cases["rejections"]
        ordinary = studio.db.route()[1]["probe"]
        errors["nonScene"] = rejected(lambda: api.new(dict(params, run=ordinary)), "patch_source")
        for ix, box in enumerate(([0, 0, 1200, 800], [0, 0, 0, 1], [-1, 20, 30, 5],
                                  [1200, 0, 1, 1], [30, 30, 2.0, 5], [0, 0, True, 1], [0, 0, 1])):
            errors["box"+str(ix)] = rejected(lambda: api.new(dict(params, box=box)), "patch_box")
        for ix, bad in enumerate(("qingxi", "copy-b", False)):
            errors["target"+str(ix)] = rejected(lambda: api.new(dict(params, target=bad)), "patch_target")
        asset = api.new(params)
        require(asset["reusable"] and asset["origin"] == "synthetic" and not asset["worldWrite"], "bad asset grants")
        require(asset["distribution"] == "local_only" and asset["result"] == asset["source"], "bad initial image")
        require(raw(api, asset, "source") == original == raw(api, asset), "original modified by crop")
        cases["pixels"] = [compare(original, api, asset)]
        tinted = api.revise(dict(**ref(asset), colour="#C89F4A", strength=.60, note="局部黄釉色预览"))
        cases["pixels"].append(compare(original, api, tinted))
        require(tinted["changedPixels"] > 0, "no tint")
        errors["stale"] = rejected(lambda: api.revise(dict(**ref(asset), colour="#EE4466")), "conflict")
        errors["strength"] = rejected(lambda: api.revise(dict(**ref(tinted), colour="#FFFFFF", strength=True)),
                                      "patch_strength")
        errors["invalidColour"] = rejected(lambda: api.revise(dict(**ref(tinted), colour="red")), "patch_colour")
        errors["cycle"] = rejected(lambda: api.revise(dict(**ref(tinted), replacement=ref(tinted))), "patch_cycle")
        foreign = api.new(dict(params, run=other["run"]))
        errors["crossBranch"] = rejected(lambda: api.revise(dict(**ref(tinted), replacement=ref(foreign))),
                                         "patch_scope")
        geometry = studio.db.item(prev["run"])["bundle"]["lock"]["scene"]["snapshot"]["compiled"]["geometry"]
        book = next(p for p in geometry["props"] if p["id"] == params["target"])
        cx, cy = [round(n) for n in book["centrePx"]]
        donor = api.new(dict(params, run=prev["run"], box=[cx-28, cy-19, 56, 38], name="上一幕的甲册"))
        errors["future"] = rejected(lambda: api.revise(dict(**ref(donor), replacement=ref(tinted))), "patch_time")
        replaced = api.revise(dict(**ref(tinted), replacement=ref(donor)))
        cases["pixels"].append(compare(original, api, replaced))
        require(replaced["parents"] == [dict(**ref(donor), sha256=donor["image"]["sha256"])], "missing lineage")
        with rgb(raw(api, donor, "image")) as earlier, rgb(raw(api, replaced, "image")) as edited:
            with earlier.convert("RGB").resize(edited.size, Image.Resampling.LANCZOS) as expected:
                require(expected.tobytes() == edited.convert("RGB").tobytes(), "wrong replacement pixels")
        before_proposal = studio.db.db.total_changes
        proposal = api.proposal(dict(**ref(replaced), description="甲册书封局部候选，待本人确认。"))
        require(studio.db.db.total_changes == before_proposal, "proposal performed database writes")
        require(proposal["state"] == "unsubmitted" and not proposal["submitted"] and
                not proposal["worldWrite"] and proposal["scope"]["target"] == "copy-a", "bad proposal")
        cases["proposal"] = dict(state=proposal["state"], writes=0, submitted=False, worldWrite=False)
        evidence["proposal.json"] = json.dumps(proposal, ensure_ascii=False, indent=2).encode()
        decisions = decide(api, run_id)
        require(api.get(dict(id=asset["id"])) == replaced, "decision altered patch history")
        require(api.adoption(dict(run=prev["run"]))["state"] == "unrated", "other run judged implicitly")
        require(api.proposal(dict(**ref(replaced), description=proposal["proposal"])) == proposal,
                "adoption altered proposal")
        cases["decisions"] = dict(source="simulated", states=["unrated"]+[e["state"] for e in decisions["history"][::-1]],
                                   authorDecisions=0, otherRun="unrated")
        inactive = api.revoke(ref(donor))
        require(not inactive["enabled"] and not api.get(ref(replaced))["reusable"], "donor withdrawal ignored")
        errors["withdrawnDonor"] = rejected(lambda: api.proposal(dict(**ref(replaced), description="测试")),
                                             "patch_revoked")
        restored = api.switch(dict(**ref(replaced), targetRev=2))
        require(restored["image"] == tinted["image"] and restored["reusable"], "switch did not restore tint")
        disabled = api.revoke(ref(restored))
        require(not disabled["reusable"] and raw(api, disabled) == raw(api, tinted), "withdrawal erased history")
        errors["withdrawnAsset"] = rejected(lambda: api.revise(dict(**ref(disabled), colour="#AABBCC")), "patch_revoked")
        reverted = api.switch(dict(**ref(disabled), targetRev=1))
        require(reverted["image"] == asset["image"] and raw(api, reverted) == original, "old source not restored")
        cases["pixels"].append(compare(original, api, reverted))
        require([e["rev"] for e in reverted["history"]] == [6, 5, 4, 3, 2, 1], "destructive switch")
        require(not any(item["project"] != "books" for item in api.list(dict(project="books"))["patches"]),
                "list escaped project")
        require(lab.get(dict(id="books")) == library and studio.db.item(run_id, trace=True) == src,
                "scene or original run altered")
        require(no_actions(studio.db), "provider ledger is not empty")
        cases["versions"] = dict(rev=reverted["rev"], history=[e["op"] for e in reverted["history"][::-1]],
                                  restoredOriginal=True)
        evidence.update({"offer-original.png": original, "cover-crop.png": raw(api, asset, "crop"),
                         "cover-tint.png": raw(api, tinted, "image"), "offer-tint.png": raw(api, tinted),
                         "take-crop.png": raw(api, donor, "crop"), "offer-replaced.png": raw(api, replaced)})
        identity = studio.db.workspace_id
    with workspace(home) as (studio, api):
        require(studio.db.workspace_id == identity and api.get(ref(reverted)) == reverted, "cold reopen changed patch")
        require(api.adoption(dict(run=run_id)) == decisions and raw(api, reverted) == original, "restart drift")
        require(raw(api, replaced) == evidence["offer-replaced.png"], "lost earlier replacement")
        require(no_actions(studio.db), "new provider actions after reopen")
        cases["reopened"] = dict(history=len(reverted["history"]), version=reverted["rev"], original=True)
        # Deliberate rollback-only corruption, confined to this fresh throwaway workspace.
        try:
            with studio.db.tx() as tx:
                tx.execute("UPDATE scene_records SET proof='tampered' WHERE category='patch' AND id=? AND rev=1",
                           (asset["id"],))
                errors["tamper"] = rejected(lambda: api._row(tx, asset["id"], 1), "archive_mismatch")
                raise InterruptedError
        except InterruptedError:
            pass
        require(api.get(ref(reverted)) == reverted, "probe rollback failed")
    info = backup(home)
    restored_home = folder/"cold-restore"
    transfer = restore(Path(info["path"]), restored_home, apply=True, fingerprint=info["manifestSha256"])
    require(transfer["restoredWorkspaceId"] != identity, "restore reused workspace ID")
    with workspace(restored_home) as (studio, api):
        check = api.get(ref(reverted))
        require(check["history"] == reverted["history"] and not check["reusable"], "restored permission drift")
        require(raw(api, replaced) == evidence["offer-replaced.png"] and raw(api, reverted) == original,
                "restored image drift")
        require(api.adoption(dict(run=run_id)) == decisions, "restore lost decisions")
        errors["restoredScope"] = rejected(lambda: api.proposal(dict(**ref(reverted), description="测试")),
                                            "scene_workspace")
        require(no_actions(studio.db), "new provider actions after restore")
        cases["backup"] = dict(files=info["files"], bytes=info["bytes"], records=info["scene_records"],
                                schema=transfer["schema"], freshWorkspace=True, restoredHistory=True, reusable=False)
    require(source_hashes() == sources, "candidate files changed during test, repeat")
    report.update(status="pass", seconds=round(time.monotonic()-start, 3), externalActions=0,
                  limits="Windows local synthetic Studio only. No author, world integration, visual model or network.")
    if out:
        out.mkdir(exist_ok=False)
        for name, blob in evidence.items():
            (out/name).write_bytes(blob)
        (out/"records.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    def network_off(event, _):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("This test is offline")
    sys.addaudithook(network_off)
    with tempfile.TemporaryDirectory(prefix="p07-scene-patch-", dir=os.environ["TEMP"]) as temp:
        record = run(Path(temp), args.out)
    print(json.dumps(dict(status=record["status"], seconds=record["seconds"], cases=len(record["cases"]))))
