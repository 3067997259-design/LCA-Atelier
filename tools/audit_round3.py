"""Read-only reconciliation of frozen Round 3 evidence. Never start Studio or open a credential."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
ATELIER_HOME = ROOT / "v2-m31/data/wv04b-r3-1219"
LCA_DATA_ROOT = Path(r"D:\.lca-cache\data")
OUT_DIR = ROOT / "runs/round3-stage3b-results"
# Byte identity of the stopped V04-R snapshot. No owner token or live journal migration.
SNAPSHOT = "8738330a797518738d49a39feb3b00878527b79425a93c3204b93282291134ef"
BOOKS = {"V2": "wv04b-r2b-r3-1219", "V3": "wv04b-r2b-r3b-1219"}
NODES = (
    "director", "draft_paint", "refine_paint", "jury:model_seat_1", "jury:model_seat_2",
    "jury:model_seat_3", "repair_gate:repair", "repair_gate:rejudge", "fallback_draft", "fallback_refine",
)


class AuditError(Exception):
    """Stable error code only. Never echo database or journal contents."""


def require(ok, code):
    if not ok:
        raise AuditError(code)


def digest(data):
    return sha256(data).hexdigest()


def _digest_js(obj):
    encoded = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return digest(encoded.encode("utf-8"))


def data(path):
    require(path.is_file() and path.resolve() == path.absolute(), "missing_or_linked_file")
    return path.read_bytes()


def unique(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, "duplicate_key")
        out[key] = value
    return out


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def chain(folder, name):
    expected = parse(data(folder / f"{name}-identity.json"))["id"]
    raw = data(folder / f"{name}.jsonl")
    require(raw.endswith(b"\n"), "torn_log")
    head, *rows = map(parse, raw.splitlines())
    require(head.get("version") == 1 and head.get("id") == expected, "wrong_log_head")
    prev = _digest_js(head)
    out = []
    for index, row in enumerate(rows, 1):
        calculated = _digest_js(dict(seq=index, previous=prev, data=row["data"]))
        require(row["seq"] == index and row["previous"] == prev and row["hash"] == calculated, "broken_chain")
        prev = calculated
        out.append(row["data"])
    return out


def read_book(root, release):
    book = root / BOOKS[release]
    require(data(book / "visual-04b-mode.txt").strip() == b"external-once", "wrong_book_mode")
    folders = list((book / "developer").glob("*/world-scenes/*/atelier-orders.jsonl"))
    require(len(folders) == 1, "ambiguous_scope")
    folder = folders[0].parent
    require(re.fullmatch("[0-9a-f]{64}", folder.name), "scope")
    rows = chain(folder, "atelier-orders")
    controls = [x for x in rows if x["kind"] == "control"]
    orders = [x for x in rows if x["kind"] == "order"]
    require(controls and len(rows) == len(controls) + len(orders), "control_missing")
    enabled = controls[-1]["enabled"]
    require(type(enabled) is bool and (release == "V2" or not enabled), "final_control_enabled")
    album_files = (folder / "illustrations.jsonl", folder / "illustrations-identity.json")
    album = chain(folder, "illustrations") if any(x.exists() for x in album_files) else []
    candidates = [x["plate"] for x in album if x["kind"] == "candidate"]
    decisions = [x for x in album if x["kind"] == "decision"]
    require(len(candidates) == len(album) == (2 if release == "V3" else 0), "unexpected_album")
    finals = {}
    starts = Counter()
    for row in orders:
        key = row["orderId"]
        old = finals.get(key)
        if old:
            for field in ("taskId", "bodySha256", "target", "intent", "orderKey"):
                require(row[field] == old[field], "order_changed")
            require(not old["runId"] or row["runId"] == old["runId"], "run_changed")
        if row["state"] == "submitting":
            starts[key] += 1
        finals[key] = row
    require(len(finals) == (2 if release == "V3" else 1)
            and all(starts[key] == 1 for key in finals), "submit_count")
    by_run = {row["runId"]: row for row in finals.values()}
    plates = {p["id"]: p for p in candidates}
    require(len(by_run) == len(finals) and len(plates) == len(candidates), "duplicate_identity")
    return dict(folder=folder, orders=by_run, plates=plates, enabled=enabled,
                decisions=len(decisions), submits=sum(starts.values()))


def snapshot(home, expected_sha):
    path = home / "atelier.sqlite"
    require(not (home / "instance.json").exists() and not any(
        p.exists() and p.stat().st_size for p in (home / "atelier.sqlite-wal", home / "atelier.sqlite-journal")
    ), "not_cold")
    fingerprint = digest(data(path))
    require(fingerprint == expected_sha, "snapshot_changed")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "database_damaged")
        db.row_factory = sqlite3.Row
        runs = [dict(x) for x in db.execute("SELECT id,release,state,body,result FROM runs WHERE mode='api'")]
        actions = [dict(x) for x in db.execute("SELECT run,node,state,fault FROM external_actions")]
        modes = dict(db.execute("SELECT id,mode FROM runs"))
    require(digest(data(path)) == fingerprint, "changed_during_audit")
    return runs, actions, modes


def verify_delivery(home, gallery, book, row, image, scene_name):
    job, intent = row["job"], row["intent"]
    plate = book["plates"][row["stagedPlateId"]]
    a = plate["attribution"]
    require(row["state"] == "ready" and job["state"] == "delivered" and job["ready"] is True
            and row["placement"] == a["placement"] == "current-candidate", "delivery_state")
    require(row["taskId"] == plate["id"] and plate["source"] == "atelier-external"
            and plate["release"] == job["release"] and plate["intentHash"] == row["bodySha256"]
            and plate["scene"]["occurrenceId"] == intent["eventId"]
            and a["sceneId"] == intent["sceneId"] and a["sceneRevision"] == intent["revision"]
            and a["slotId"] == intent["slotId"] and a["branchId"] == intent["branchId"]
            and a["intentGen"] == intent["intentGen"] and a["perspective"] == row["perspective"], "plate_identity")
    sha = image["sha256"]
    require(re.fullmatch("[0-9a-f]{64}", sha) and sha == job["sha256"] == plate["originalHash"] == plate["sha256"],
            "image_digest")
    folder = book["folder"]
    original = data(home / "objects" / sha[:2] / (sha + ".png"))
    blob = data(folder.parents[1] / "managed-artifacts" / folder.name / "blobs" / (sha + ".blob"))
    exported = data(gallery / f"r{intent['revision']}-{scene_name}-v3-delivered.png")
    require(digest(original) == digest(blob) == digest(exported) == sha, "byte_mismatch")
    require(original.startswith(b"\x89PNG\r\n\x1a\n") and len(original) == image["bytes"] == plate["bytes"] == job["bytes"],
            "image_bytes")
    width, height = struct.unpack(">II", original[16:24])
    require(width == plate["width"] == image["width"] == job["width"]
            and height == plate["height"] == image["height"] == job["height"], "image_dimensions")
    return dict(sha256=sha, bytes=len(blob), dimensions=[width, height], lcaPlacement=a["placement"],
                lcaOrderState=row["state"], lcaPlateSource=plate["source"])


def reconcile(home, root, gallery, expected_sha):
    runs, actions, modes = snapshot(home, expected_sha)
    space = parse(data(home / "workspace.json"))["workspace_id"]
    require(re.fullmatch("[0-9a-f]{32}", space), "workspace")
    books = {release: read_book(root, release) for release in BOOKS}
    totals = Counter(x["state"] for x in actions)
    pending = sum(n for state, n in totals.items() if state not in {"released", "acknowledged", "confirmed"})
    require(pending == 0 and all(x["run"] in modes for x in actions), "unsettled_or_orphan_action")
    expected = {(release, key) for release, book in books.items() for key in book["orders"]}
    actual = {(run["release"], run["id"]) for run in runs}
    require(len(runs) == len(actual) and actual == expected, "run_set")
    delivered = []
    archived = None
    for run in runs:
        key, version = run["id"], run["release"]
        book = books[version]
        row = book["orders"][key]
        job, intent = row["job"], row["intent"]
        body = parse(run["body"])
        body_hash = row["bodySha256"]
        require(re.fullmatch("[0-9a-f]{64}", body_hash) and row["bodyFile"] == body_hash + ".json", "body_name")
        raw = data(book["folder"] / "rc1-bodies" / row["bodyFile"])
        require(digest(raw) == body_hash and _digest_js(parse(raw)) == _digest_js(body), "body_changed")
        target = body["target"]
        require(job["id"] == key and job["release"] == version and target == row["target"] == job["target"]
                and target == dict(workspace_id=space, release=version, mode="external", epoch=int(version[1:]))
                and body["schema"] == job["schema"] == "lca.scene/1" and body["workflow"] == "lca-scene", "target")
        scene = body["scene"]
        require(scene["world_id"] == intent["worldId"] == "demo" and scene["branch_id"] == intent["branchId"] == "main"
                and scene["id"] == intent["sceneId"] == "library-aisle"
                and scene["event_id"] == intent["eventId"] == row["scene"]["occurrenceId"]
                and scene["revision"] == intent["revision"] and row["perspective"] == body["camera"]["perspective"],
                "scene_identity")
        pair = (scene["event_id"], scene["revision"])
        name = {("evt-02", 3): "aisle", ("evt-03", 4): "duo"}.get(pair)
        require(name and (name == "aisle" or version == "V3"), "scene")
        require(row["perspective"] == ("first_person" if name == "aisle" else "third_person"), "camera")
        entries = [x for x in actions if x["run"] == key]
        require(Counter(x["node"] for x in entries) == Counter(NODES), "node_set")
        states = {x["node"]: x["state"] for x in entries}
        counts = Counter(states.values())
        result = parse(run["result"])
        require(result["state"] == run["state"] == job["state"], "run_state")
        alias = digest(key.encode())[:12]
        if version == "V2":
            require(row["state"] == run["state"] == "unknown" and not row["stagedPlateId"]
                    and not row["placement"] and not job["ready"], "archived_state")
            ack = states["refine_paint"] == "acknowledged"
            released = sum(states[node] == "released" for node in NODES[3:])
            require(ack and released == len(NODES[3:]) and all(states[n] == "confirmed" for n in NODES[:2]),
                    "archived_settlement")
            for action in entries:
                if action["state"] != "confirmed":
                    expected_code = "provider_blocked" if action["state"] == "acknowledged" else "unsent"
                    require(parse(action["fault"])["code"] == expected_code, "archived_fault")
            archived = dict(runHash12=alias, acknowledged=ack, downstreamReleased=released,
                            runState=run["state"], lcaOrderState=row["state"], lastRecordedEnabled=book["enabled"])
        else:
            required = NODES if name == "aisle" else NODES[:6]
            require(all(states[n] == ("confirmed" if n in required else "released") for n in NODES), "v3_actions")
            image = verify_delivery(home, gallery, book, row, result["image"], name)
            delivered.append(dict(scene=name, revision=scene["revision"], release=version, runHash12=alias,
                                  actionsConfirmed=counts["confirmed"], actionsReleased=counts["released"], **image))
    require(archived and {x["scene"] for x in delivered} == {"aisle", "duo"}, "coverage")
    final = books["V3"]
    require({x["stagedPlateId"] for x in final["orders"].values()} == set(final["plates"]), "plate_set")
    return dict(ledgerMatch=(actual == expected and len(delivered) == len(final["plates"]) and pending == 0),
                snapshotSHA256=expected_sha, unsettledActions=pending, allExternalActionsByState=dict(totals),
                stage3APreviewRunsCount=sum(v == "preview" for v in modes.values()),
                finalControlEnabled=final["enabled"], albumCandidates=len(final["plates"]),
                albumAutoDecisions=final["decisions"], v3SubmitsRecorded=final["submits"],
                v3DeliveredCount=len(delivered), v2ArchivedSafetyBlockRun=archived,
                v3Orders=sorted(delivered, key=lambda x: x["revision"]))


def export_report(result, output):
    """Opt-in new sibling of the original gallery. Never overwrite a previous receipt."""
    output.mkdir(exist_ok=False)
    v2 = result["v2ArchivedSafetyBlockRun"]
    lines = [
        "# 第三轮离线复核",
        "",
        f"V3 双边核对 {result['ledgerMatch']}，交付 {result['v3DeliveredCount']} 幅，未决动作 {result['unsettledActions']}。",
        f"V2 原单 {v2['runState']}，动作核销 {v2['acknowledged']}，释放 {v2['downstreamReleased']} 项。",
        f"末次开关记录为 V2 {v2['lastRecordedEnabled']}、V3 {result['finalControlEnabled']}。",
        "这里只核实归档时的状态，不能证明启动后用户做过哪些操作。",
        "",
    ]
    cards = []
    for row in result["v3Orders"]:
        title = "书架够书" if row["scene"] == "aisle" else "过道递书"
        fn = f"r{row['revision']}-{row['scene']}-v3-delivered.png"
        src = f"../round3-stage3b-results/{fn}"
        summary = f"{title} · 已确认 {row['actionsConfirmed']} 项，释放 {row['actionsReleased']} 项"
        lines.extend([f"[{summary}]({src})", ""])
        cards.append(f'<figure><img width="640" alt="{title}" src="{src}"><figcaption>{summary}</figcaption></figure>')
    page = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>第三轮离线复核</title>'
            '<style>body{font:18px/1.6 sans-serif}section{display:flex;flex-wrap:wrap}img{max-width:100%}</style>'
            '<h1>第三轮离线复核</h1>' + "".join(f"<p>{x}</p>" for x in lines[2:6]) +
            "<section>" + "".join(cards) + "</section></html>")
    (output / "index.html").write_text(page, encoding="utf-8")
    (output / "result.md").write_text("\n".join(lines), encoding="utf-8")
    (output / "audit-round3-combined.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", help="new folder name under runs, e.g. round3-review-01")
    args = parser.parse_args()
    try:
        result = reconcile(ATELIER_HOME, LCA_DATA_ROOT, OUT_DIR, SNAPSHOT)
        if args.export is not None:
            require(re.fullmatch(r"round3-review-[a-zA-Z0-9_-]{1,40}", args.export), "export_name")
            export_report(result, ROOT / "runs" / args.export)
    except (AuditError, OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, struct.error) as exc:
        code = str(exc) if isinstance(exc, AuditError) else "incomplete_evidence"
        print(json.dumps({"ledgerMatch": False, "error": code}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
