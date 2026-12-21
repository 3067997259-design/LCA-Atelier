"""Read-only verification of final G01/G14/G15 evidence. Standard library only.

Run with the shipped Python in isolated mode: -I -S -B -X utf8 legacy_check.py.
No application imports, database or network access, credential reads, or process starts.
"""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import stat
import struct

CORE = {
    "isolation", "old", "upgrade", "browser", "multimodal", "native", "backup", "external", "gbackup",
    "base", "boundary", "disable", "gbase", "gboundary", "gdisable", "races", "faults", "public",
    "bridge", "topology", "drawing", "commit", "intake", "panel",
    "client", "cli", "modelgui", "recovery", "steps", "policy", "restore", "models", "pending",
    "layout", "lifecycle", "assets", "files", "semantics", "mark",
}
# (additional HTTPS submissions, final order, final action, original, normalized image)
BASE = {
    "dispatch_exit": (0, "unknown", "released", False, False),
    "sending_exit": (0, "unknown", "unknown", False, False),
    "reply_exit": (1, "unknown", "unknown", False, False),
    "raw_full": (1, "unknown", "unknown", False, False),
    "raw_sql": (1, "unknown", "unknown", False, False),
    "png_full": (1, "unknown", "unknown", True, False),
    "image_exit": (1, "unknown", "confirmed", True, True),
    "frame_failure": (1, "failed", "confirmed", True, True),
    "receipt_rollback": (1, "unknown", "confirmed", True, True),
    "receipt_ack_lost": (1, "delivered", "confirmed", True, True),
    "storage_down": (1, "unknown", "confirmed", True, True),
}
BOUNDARY = {key: (0, "failed", "released", False, False) for key in (
    "cancel_reserved", "cancel_sending", "stop_sending", "expiry_sending", "revoke_sending")}
BOUNDARY["cancel_reply"] = (1, "failed", "confirmed", True, True)
DISABLE = {"disable_sending": (0, "failed", "released", False, False)}
FAULTS = {"base": BASE, "boundary": BOUNDARY, "disable": DISABLE}
HEX = re.compile("[0-9a-f]{64}")


def load(path):
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def lines(path):
    return [json.loads(line) for line in path.read_bytes().decode("utf-8-sig").splitlines() if line]


def one(path, name):
    result, = path.rglob(name)
    return result


def match(items, field, expected):
    result, = [v for v in items if v.get(field) == expected]
    return result


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def checked(path):
    assert not path.is_symlink() and not getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return path


def png(path, expected):
    assert sha(path) == expected
    with path.open("rb") as src:
        head = src.read(24)
    assert head[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    return struct.unpack(">II", head[16:24])


def peer(folder, counts, native=False):
    rows = load(folder / "requests.json")
    totals = load(folder / "counts.json")
    meta = load(folder / "peer.json")
    assert meta["pid"] > 0 and meta["started_utc"] <= meta["stopped_utc"]
    assert counts == tuple(totals[k] for k in ("chat", "generations", "edits"))
    assert totals["received"] == sum(counts) == len(rows)
    assert totals["accepted"] == sum(bool(r["accepted"]) for r in rows)
    assert totals["downloads"] == totals["unknown"] == totals["queries"] == 0
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
    for row in rows:
        assert row["auth"] and row["method"] == "POST"
        assert row["target"] == meta["base"] and row["target"].startswith("https://127.0.0.1:191")
        if native:
            assert row["auth_type"] == "x-goog-api-key"
            assert row["path"] == "/lab/v1beta/models/" + row["model"] + ":generateContent"
        else:
            routes = {"chat": "/chat/completions", "generations": "/images/generations", "edits": "/images/edits"}
            assert row["path"] == "/lab/v1" + routes[row["action"]]
        if row.get("image"):
            name = row["image"]
            assert Path(name).name == name and name.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
            file = checked(folder / name)
            assert sha(file) == row["image_sha256"] and file.stat().st_size == row["image_bytes"]
    return rows


def actions(folder, spec, native):
    base = one(folder, "cases.json").parent
    records, events = load(base / "cases.json"), load(base / "checks.json")
    checks = [r for r in events if r["test"] == "verified after cold start"]
    assert len(records) == len(checks) == len(spec)
    assert {r["case"] for r in records} == set(spec)
    assert len({r["run"] for r in records}) == len({r["action"] for r in records}) == len(records)
    assert load(base / "canary.json")["found"] == 0
    shots = peer(base / "peer", (0, 1 + sum(v[0] for v in spec.values()), 0), native)
    assert shots[0]["prompt"] == "合成校验单"
    used = Counter()
    prev = 1
    for r, observed in zip(records, checks, strict=True):
        code = r["case"]
        assert all(observed.get(k) == v for k, v in r.items())
        assert (r["addedRequests"], r["order"], r["providerState"], bool(r["raw"]), bool(r["png"])) == spec[code]
        assert r["replayAdded"] == 0
        if r["addedRequests"]:
            submitted = shots[prev]
            assert submitted["accepted"] and submitted["prompt"] == "合成故障验证 " + code
            assert r["peerSha"] == submitted["image_sha256"]
            assert r["peerId"] == ("gem_" + submitted["marker"] if native else submitted["request_id"])
            if r["raw"]:
                assert r["raw"] == r["peerSha"] and r["receiptId"] == r["peerId"]
            if r["png"]:
                assert HEX.fullmatch(r["png"])
            prev += 1
        else:
            assert not r["peerId"] and not r["peerSha"]
        assert observed["received"] == prev
        used[r["providerState"]] += 1
        usage = r["usage"]
        assert not usage["reserved"] and all(usage[k] == used[k] for k in ("unknown", "confirmed", "released"))
        assert usage["unused"] == usage["cap"] - used["confirmed"] - used["unknown"]
        state = {"revoke_sending": "revoked", "disable_sending": "blocked"}.get(code, "active")
        assert usage["status"] == state and usage["remaining"] == (usage["unused"] if state == "active" else 0)
    assert prev == len(shots)
    closed = match(events, "test", "closed backup")
    assert closed["noRetry"] and closed["noUnregisteredOriginals"] and closed["received"] == prev
    if "reply_exit" in spec:
        assert len([r for r in events if r["test"] == "forced exit"]) == 4
        fix = match(events, "test", "manual reconciliation")
        assert fix["noImageClaimed"] and fix["after"]["remaining"] == fix["earlier"]["remaining"]
        assert fix["after"]["unknown"] + 1 == fix["earlier"]["unknown"]
        assert fix["after"]["confirmed"] == fix["earlier"]["confirmed"] + 1
        assert match(events, "test", "new submissions suspended until restart")["http"] == 503
    return dict(cases=len(records), shots=len(shots), extraReplay=0)


def walk(folder):
    result = load(folder / "results.json")
    events = lines(folder / "events.jsonl")
    assert result["ok"] and not result["blocked_hosts"] and not result["page_errors"]
    assert result["checks"] == [e for e in events if e["event"] not in ("cmd", "screen", "response")]
    downloads = [e for e in events if e["event"] == "download"]
    for d in downloads:
        assert re.fullmatch("[a-zA-Z0-9_-]+", d["name"])
        assert list(png(folder / (d["name"] + ".png"), d["sha256"])) == d["dimensions"]
    return events, downloads


def browser(folder):
    events, downloads = walk(folder)
    assert sha(folder / "A.png") == sha(folder / "A-again.png") != sha(folder / "B.png")
    rounds = load(folder / "edit-rounds.json")
    assert len(rounds) == 10 and len({r["delivery"]["sha256"] for r in rounds}) == 10
    assert len({r["edge_hash"] for r in rounds}) == 1
    for i, row in enumerate(rounds, 1):
        tag = f"edit-r{i:02d}"
        gui, cli, back, run = [load(folder / (tag + suffix + ".json"))
                               for suffix in ("-gui", "-cli", "-readback", ".run")]
        assert row["step"] == i and row["revisions"] == list(range(4*i-3, 4*i+2))
        assert [gui["rev"], cli["rev"], back["rev"]] == [4*i-2, 4*i, 4*i+1]
        assert row["flow"] == run["flow"] == back["id"] == gui["id"] == cli["id"]
        assert run["graph"] == back["graph"] and run["rev"] == back["rev"] and run["id"] == row["delivery"]["id"]
        assert digest(run["graph"]) == row["graph_hash"] and digest(run["graph"]["edges"]) == row["edge_hash"]
        assert run["sha256"] == sha(folder / (tag + ".png")) == row["delivery"]["sha256"]
        assert run["counts"] == {"draws": 3, "judges": 3, "aggregations": 1}
        trace = {entry["id"]: entry for entry in run["trace"]}
        assert trace["shot"]["inputs"] == trace["refs"]["outputs"]
        assert trace["shot"]["outputs"] == trace["paint"]["inputs"]
        order = ["library-wide", "qingxi-q2"] if i % 2 else ["qingxi-q2", "library-wide"]
        assert trace["paint"]["inputs"]["text"]["refs"] == [run["assets"][k] for k in order]
        assert trace["paint"]["inputs"]["text"]["text"] == row["delivery"]["prompt_after_template"]
    replacements = [e for e in events if e["event"] == "replace"]
    assert len(replacements) == 2 and all(r["undo_redo"] and len(r["from_nodes"]) == 3 for r in replacements)
    assert match(events, "event", "M1-1")["revision_conflicts"]
    assert match(events, "event", "M1-compose")["no_extra_drawing"] == [0, 0, 0, 0]
    assert match(events, "event", "cache")["new_jobs"] == 0
    assert match(events, "event", "M0-ui")["version_unchanged"]
    return dict(rounds=10, downloads=len(downloads), replacements=2)


def functionality(folder, suite):
    events, downloads = walk(folder)
    if suite == "layout":
        bounds = [e for e in events if e["event"] == "bounds"]
        assert {e["viewport"][0] for e in bounds} == {960, 1024, 1280, 1536}
        assert len(bounds) == 13 and all(not e["outside"] and not e["overlaps"] for e in bounds)
        assert not load(folder / "findings.json")["issues"]
        assert not match(events, "event", "invalid_number")["save_enabled"]
        assert match(events, "event", "validation")["repaired"]
        assert match(events, "event", "drag_cancel")["db_unchanged"]
        assert len(downloads) == 2
        return dict(views=len(bounds), responsive=4, savedDuringDrag=False)
    if suite == "lifecycle":
        start = match(events, "event", "cold_start")
        restarted = match(events, "event", "new_server")
        assert start["daemons"] == 1 and start["launches"] == start["grants"] == 4
        assert restarted["pid"] != start["first"] and restarted["elapsed"] < 90
        recovered = {e["name"]: e for e in events if e["event"] == "recovered"}
        accepted = {e["name"]: e for e in events if e["event"] == "accept"}
        pressure = match(events, "event", "pressure")
        final = match(events, "event", "pressure_recovered")
        assert len(accepted) == len(recovered) == pressure["accepted"] == final["restored"]
        assert 16 <= len(accepted) < 24 and len(accepted) + pressure["busy"] == 24
        assert not final["unknown"] and final["call_after_busy"] == 202 and not final["previous_reposts_executed"]
        assert all(e["run"] == accepted[k]["run"] for k, e in recovered.items())
        assert len({r["sha256"] for r in recovered.values()}) == len(accepted)
        for i in (min(map(int, accepted)), max(map(int, accepted))):
            png(folder / f"item-{i:02d}.png", recovered[str(i)]["sha256"])
        return dict(cold=4, daemon=1, restored=len(accepted), busy=pressure["busy"], retries=0)
    if suite == "assets":
        rejected = [e for e in events if e["event"] == "blocked-before-paint"]
        assert Counter(r["code"] for r in rejected) == {"asset_version": 1, "asset_role": 4, "material_missing": 1}
        assert all(r["node"] == "refs" for r in rejected)
        probes = [e for e in events if e["event"] == "probe"]
        assert [(e["name"], e["active"]) for e in probes] == [("GUI", "V2"), ("CLI", "V3")]
        assert probes[0]["preview"] == probes[1]["preview"]
        modified = [e for e in events if e["event"] == "same-size"]
        assert len(modified) == 2 and all(e["blocked"] and e["historical"] and e["unaffected_current"] for e in modified)
        assert match(events, "event", "rollback-denied")["stays"] == "V1"
        assert match(events, "event", "reopened")["name"] == "V3"
        return dict(blockedBeforePaint=len(rejected), sameSizeCorruption=2, downloads=len(downloads))
    if suite == "files":
        offline = match(events, "event", "offline-json")
        forward = match(events, "event", "GUI-to-CLI")
        reverse = match(events, "event", "CLI-to-GUI")
        assert sha(folder / "before-restart.json") == offline["sha256"] == forward["source"]
        assert sha(folder / "from-cli.json") == forward["result"] == reverse["source"]
        assert forward["hash"] == reverse["hash"] and reverse["image"] == sha(folder / "imported.png")
        assert match(events, "event", "stdin")["image"] == sha(folder / "noarg.png")
        assert {e["name"] for e in events if e["event"] == "non-import"} == {
            "unknown", "duplicate-field", "extra-scope", "large"}
        return dict(roundTrip=True, rejected=4, stdin=True)
    assert suite == "semantics"
    records = [e for e in events if e["event"] == "semantics"]
    assert {"context", "dual"} <= {r["name"] for r in records} and len(records) >= 4
    assert all(r["ok"] and r["checks"] and all(r["checks"].values()) for r in records)
    return dict(cases=len(records), checks=sum(len(r["checks"]) for r in records), downloads=len(downloads))


def isolation(folder):
    events = load(folder / "checks.json")
    assert {r["port"] for r in events if r["case"] == "offline-reserved-port"
            and r["blocked"] == 3 and not r["sockets"]} == {18740, 18840}
    assert [r["stateHttp"] for r in events if r["case"] == "tab"] == [200, 401, 401]
    commands = [r for r in events if r["case"] == "cmd"]
    assert sum(c["code"] == "legacy_home" for c in commands) == 16
    assert Counter(c["code"] for c in commands if c["cmd"] == "migrate") == {"restore_exists": 2, "restore_path": 2}
    assert {"not_running", "foreign", "server"} <= {c["code"] for c in commands}
    assert len([r for r in events if r["case"] == "started" and r["alternate"]]) == 1
    assert match(events, "case", "restore-blocked")["protectedSentinelUnchanged"]
    outputs = [r for r in events if r["case"] == "delivery"]
    assert len({r["sha256"] for r in outputs}) == len({r["id"] for r in outputs}) == 2
    for product in ("v2-m2", "v2-m24"):
        a, b = [r for r in outputs if r["product"] == product]
        assert (a["http"], b["http"]) == (202, 200) and a["id"] == b["id"]
        assert a["sha256"] == b["sha256"] == sha(folder / (product + ".png"))
    return dict(stale=[401, 401], refusedOverrides=16, protectedRestore=4, occupiedFallback=1)


def old(folder):
    events = load(folder / "checks.json")
    rows = peer(folder / "peer", (0, 3, 0))
    assert rows[-1]["mode"] == "drop"
    for name in ("free", "sea"):
        item = match(events, "source", name)
        graph = folder / (name + ".json")
        assert item["digest"] == sha(graph) and item["received"] == 3
        assert set(load(graph)) == {"id", "name", "graph", "rev"}
    assert any("painted" in v for v in match(events, "source", "sea")["warnings"])
    observed = [r for r in events if r["case"] == "ledger-and-history"]
    assert [x["grant"] for x in observed] == ["revoked", "unbound", "unbound", "revoked"]
    assert all(r["received"] == 3 and r["rawOriginals"] == 2 and r["remaining"] == 0 and
               r["unknown"] == 1 and r["oldKeyHttp"] == 200 and r["denied"] == 409 for r in observed)
    assert match(events, "case", "rollback-original")["oldBackupUnchanged"]
    assert sum(e.get("code") == "legacy_home" for e in events) >= 8
    return dict(imports=2, shots=3, migrationAdded=0, unknown=1)


def upgrade(folder):
    events = lines(one(folder, "events.jsonl"))
    fixture = match(events, "kind", "fixture")
    interrupted = match(events, "kind", "migration_crash")
    done = match(events, "kind", "upgraded")
    assert fixture["schema"] == 1 and fixture["unknown"] == 1 and fixture["shelved"] == 1
    assert interrupted["rc"] == 87 and interrupted["rolledBackSchema"] == 1 and interrupted["noDestination"]
    assert fixture["logical"] == interrupted["logical"] == done["logical"] and done["schema"] == 2
    assert done["allRows"] and done["allImages"] and done["sameIdentity"]
    assert match(events, "kind", "rollback")["savedBackupPristine"]
    assert match(events, "kind", "edition_mismatch")["refusedBoth"]
    assert match(events, "kind", "republished")["previousKeysPreserved"]
    assert match(events, "kind", "restored")["legacyPristine"]
    return dict(schema=2, interrupted=87, unknown=1)


def native(folder):
    events = load(folder / "checks.json")
    writer = peer(folder / "writer", (2, 0, 0), True)
    painter = peer(folder / "painter", (0, 3, 0), True)
    prompt = json.loads(writer[-1]["text"])["prompt"]
    assert prompt == painter[1]["prompt"] == painter[2]["prompt"] and painter[1]["mode"] == "drop"
    run = load(folder / "new-approval.json")
    assert run["state"] == "delivered" and len(run["actions"]) == 1
    assert run["actions"][0]["original"] == painter[-1]["image_sha256"] == sha(one(folder, "new-approval-raw.*"))
    png(folder / "new-approval.png", run["sha256"])
    interrupted = match(events, "test", "interruption")
    assert interrupted["run"] != run["id"] and interrupted["unknown"] == 1 and interrupted["remaining"] == 2
    after = match(events, "test", "disabled after restart")
    assert after["unknown"] == 1 and not after["remaining"] and after["counts"] == [2, 3]
    assert after["oldKey"] == 200 and after["otherKey"] == 409
    return dict(writer=2, painter=3, afterExplicitApproval=[0, 1], unknown=1)


def multimodal(folder):
    events = load(folder / "multimodal.json")
    writer = peer(folder / "writer", (16, 0, 0))
    painter = peer(folder / "painter", (0, 8, 4))
    for field in ("camera", "prompt", "notes"):
        e = match(events, "case", "selected " + field)
        s = writer[e["received"]["text"] - 1]
        d = painter[e["received"]["image"] - 1]
        assert s["marker"] in d["prompt"] == json.loads(s["text"])[field] == e["selected"]
        assert e["original"] == d["image_sha256"]
        png(folder / (field + ".png"), e["delivery"])
    forward = match(events, "case", "published two ordered refs")
    reverse = match(events, "case", "ordered refs reversed")
    assert len(forward["refs"]) == 2 and forward["refs"] == reverse["refs"][::-1]
    for case in (forward, reverse, match(events, "case", "combined live trial")):
        assert case["refs"] == painter[case["received"]["image"] - 1]["refs"]
    assert all(not e["image_receipts"] for e in events if e["case"].startswith("invalid text "))
    assert load(folder / "canary.json")["found"] == 0
    return dict(text=16, generations=8, edits=4)


def backup(folder, external=False, google=False):
    root = one(folder, "summary.json").parent
    data = load(root / "summary.json")
    assert data["ok"] and data["external"] == external
    cases = data["cases"]
    assert not [r for r in cases if r["kind"] == "unverified"]
    assert match(cases, "kind", "restore")["exact_copy"]
    verified = match(cases, "kind", "verified")
    if external:
        rows = peer(root / "peer", (0, 6, 0), google)
        original = match(cases, "kind", "snapshot")
        assert rows[2]["mode"] == "drop" and original["grant"]["unknown"] == 1
        assert all(r["image_sha256"] in original["originals"] for r in rows[:2])
        assert match(cases, "kind", "stale_ledger")["missingNewerOrderBlocked"]
        history = match(cases, "kind", "history")
        assert history["grant"]["status"] == "unbound" and history["grant"]["remaining"] == 0
        assert history["grant"]["unknown"] == 1 and history["originalPublicDenied"]
        denied = [(r["http"], r["counts"]["received"]) for r in cases if r["kind"] == "refused"]
        assert denied == [(409, 3), (429, 4), (409, 4), (409, 4), (429, 6)]
        assert verified["oldBackupUnchanged"] and verified["historicalReadableAfterForget"]
        return dict(shots=6, unknown=1, rejected=len(denied))
    assert verified["backup_unchanged"]
    assert match(cases, "kind", "restored")["rereview"] == {"draws": 0, "judges": 3, "aggregations": 1}
    rejected = [r for r in cases if r["kind"] == "rejected"]
    assert len(rejected) >= 8 and any(r.get("code") == "unsafe_path" for r in rejected)
    return dict(rejected=len(rejected), extraDraws=0)


def faults(folder):
    root = one(folder, "results.json").parent
    summary = load(root / "results.json")
    events = lines(root / "events.jsonl")
    assertions = [e for e in events if e["event"] == "assert"]
    assert summary["ok"] and not summary["failed"] and not summary["error"]
    assert len(assertions) == summary["count"] >= 270 and all(e["ok"] for e in assertions)
    assert sum(e["event"] == "case" for e in events) == 12
    assert Counter(e["event"] for e in events)["fault"] == Counter(e["event"] for e in events)["restore"] == 8
    before = match(events, "event", "in-flight")
    interrupted = match(events, "event", "interrupt")
    assert before["body"]["state"] == "running" and before["observedNodePids"]
    assert interrupted["instanceMatches"] and interrupted["createdFileTime"] and interrupted["pid"] > 0
    assert not match(events, "event", "end")["fatal"]
    http = [r for r in events if r["event"] == "http"]
    returned = {r["body"].get("sha256") for r in http if r["status"] == 200 and type(r["body"]) is dict}
    assert sha(root / "original.png") in returned
    assert sha(root / "after-restart.png") == http[-1]["body"]["sha256"] != sha(root / "original.png")
    old_id = before["body"]["id"]
    assert any(r["pathOnly"] == "/v1/renders/" + old_id and r["body"].get("state") == "unknown"
               and not r["body"].get("can_retry") for r in http)
    return dict(assertions=len(assertions), processInterrupted=True, fileFaults=8)


def races(folder):
    root = one(folder, "receipts.json").parent
    result = load(root / "summary.json")
    docs = load(root / "receipts.json")
    wire = lines(root / "wire.jsonl")
    assert not docs["service_exit"] and docs["descriptor_gone"]
    group = [docs["http"][f"race-{i:02d}"] for i in range(20)]
    assert Counter(r["http"] for r in group) == {202: 1, 200: 19}
    assert len({r["reply"]["id"] for r in group}) == 1 and len({r["key"] for r in group}) == 1
    assert len({r["input_sha256"] for r in group}) == 1 and docs["http"]["changed"]["http"] == 409
    assert max(r["prefix_sent"] for r in group) < min(r["last_byte"] for r in group)
    claim = result["parallel"]
    assert claim["actual_starts"] == 1 and not claim["fresh_starts_after_reclaim"]
    assert len([r for r in wire if r["event"] == "dispatch" and r["job"] == claim["job"]]) == 1
    for label, record in result["pixels"]["files"].items():
        assert re.fullmatch("[a-zA-Z0-9_-]+", label)
        png(root / (label + ".png"), record["sha256"])
    assert sha(root / "A.png") == sha(root / "A-on-B.png") == sha(root / "A-original.png")
    assert sha(root / "A.png") != sha(root / "B.png") == sha(root / "B-on-A.png")
    assert sha(root / "race.png") == sha(root / "race-by-id.png") == sha(root / "race-after.png")
    return dict(connections=20, accepted=1, repeated=19, actualStarts=1)


def public(folder):
    root = folder / "public"
    result = load(root / "probe.json")
    race = [row for row in result["requests"] if row["case"].startswith("race-")]
    assert result["ok"] and Counter(r["http"] for r in race) == {200: 19, 202: 1}
    assert len({r["id"] for r in race}) == 1 and all(r["release"] == "V1" for r in race)
    assert sha(root / "original.png") == sha(root / "reclaim.png") == result["image"]["original"]["sha256"]
    cli = load(folder / "cli/cli.json")
    assert cli["ok"] and len(cli["calls"]) > 40 and cli["starting_release"] == cli["ending_release"] == "V1"
    return dict(publicSingleOrder=True, cliCalls=len(cli["calls"]), release="V1")


UNIT = {"bridge": 5, "topology": 5, "drawing": 9, "commit": 2, "intake": 2, "panel": 3}


def commits(folder, suite):
    events = lines(one(folder, "events.jsonl"))
    assert events[0]["event"] == "begin" and events[-1]["event"] == "closed"
    restarts = [e for e in events if e["event"] == "reopened"]
    assert all(not e["counter"]["dispatch"] for e in restarts)
    if suite == "commit":
        blocked = [e for e in events if e["event"] == "activation"]
        assert len(blocked) == 2 and all(e["outcome"]["status"] == 409 and not e["dispatch"] and
                                         e["before"] == e["after"] for e in blocked)
        injected = [e for e in events if e["event"] == "injected"]
        assert len(injected) == len(restarts) == 6
        assert {(e["point"], e["mode"]) for e in injected} == {
            (p, m) for p in ("start", "finish") for m in ("once", "persistent", "ack")}
        for i, r in zip(injected, restarts, strict=True):
            point, mode = i["point"], i["mode"]
            assert (point, mode) == (r["point"], r["mode"])
            state = "delivered" if (point, mode) == ("finish", "ack") else "unknown"
            assert i["accepted"]["state"] == "queued" and i["conflict"]["status"] == 409
            assert all(i[k]["state"] == state for k in ("public", "listed", "owner", "worker"))
            assert len(i["counter"]["dispatch"]) == int(point == "finish")
            assert r["recovered"]["state"] == state and r["recovered"]["id"] == i["accepted"]["id"]
            assert r["newOrder"]["state"] == "delivered" and r["newOrder"]["id"] != r["recovered"]["id"]
    else:
        injected = [e for e in events if e["event"] == "fault"]
        assert len(injected) == len(restarts) == 8
        assert {(e["kind"], e["mode"]) for e in injected} == {
            (p, m) for p in ("api", "preview", "check") for m in ("ack", "rollback")
        } | {("api", "unreadable"), ("api", "unwritable")}
        for i, r in zip(injected, restarts, strict=True):
            assert (i["kind"], i["mode"]) == (r["kind"], r["mode"])
            assert i["reply"]["status"] == 503 and i["submitted"] == r["submitted"] == 0
            assert not i["counter"]["dispatch"]
            if i["mode"] == "rollback":
                assert i["seen"]["status"] == r["seen"]["status"] == 404
            else:
                assert i["seen"]["state"] == r["seen"]["state"] == "unknown"
        assert match(events, "event", "retry")["replay"]["state"] == "delivered"
        overlaps = [e for e in events if e["event"] == "overlap"]
        assert {e["stage"] for e in overlaps} == {"queued", "running"}
        for row in overlaps:
            assert row["submitted"] == len(row["counter"]["dispatch"]) == 1
            assert row["reply"]["status"] == 503 and row["final"]["state"] == "delivered"
            assert row["final"]["sha256"] == row["image"]["sha256"]
    return dict(restarts=len(restarts), recoveryDispatches=0)


def panel(folder):
    records = load(one(folder, "observations.json"))["records"]
    blind = match(records, "kind", "blind")
    assert blind["seats"] == 72 and blind["scoring"] == 216 and blind["orders"] == {"2": 6, "3": 18}
    assert blind["aliases"] == 198 and set(blind["expected"]) == {"balanced", "light", "color"}
    assert [seat["seat"] for seat in blind["sample"]] == [1, 2, 3]
    assert len({row["alias"] for seat in blind["sample"] for row in seat["shown"]}) == 9
    assert len({row["rgb"] for seat in blind["sample"] for row in seat["shown"]}) == 3
    for seat in blind["sample"]:
        assert len({row["alias"] for row in seat["shown"]}) == 3
        assert all(set(row) == {"alias", "rgb"} for row in seat["shown"])
    denied = [r for r in records if r["kind"] == "denied"]
    assert len(denied) == 14 and all(r["unchanged"] and 400 <= r["status"] < 500 for r in denied)
    assert match(records, "kind", "cross_job")["status"] == 409
    assert match(records, "kind", "reopen")["original_preserved"]
    assert {r["case"] for r in records if r["kind"] == "read_injection"} == {"reorder", "missing", "rewrite"}
    tie = match(records, "kind", "tie")
    assert tie["answer"]["winner"] == tie["cutoff"]["winner"] == 1 and tie["rejected_above_cutoff"]
    assert all(r["decision"] and r["reason"] and r["concern"] for r in tie["answer"]["results"])
    runs = [r for r in records if r["kind"] == "run"]
    assert Counter(r["mode"] for r in runs) == {"preview": 2, "review": 2, "aggregate": 3}
    for row in runs:
        assert row["observed"] == {"preview": [3, 3, 1], "review": [0, 3, 1], "aggregate": [0, 0, 1]}[row["mode"]]
    assert {r["png"] for r in runs if r["state"] == "delivered"} <= {
        sha(one(folder, f"original-{n}.png")) for n in range(1, 4)}
    return dict(seats=72, scoring=216, denied=14, rereviewDraws=0)


def clean_gui(folder):
    view = load(folder / "browser.json")
    assert not view["errors"] and not view["blocked"] and view["version"]
    assert load(folder / "canary.json")["found"] == 0
    events = load(folder / "checks.json")
    assert sum(e["test"] == "Chrome ready" for e in events) >= 2
    assert sum(e["test"] == "no key in browser storage or forms" for e in events) >= 2
    return events


def recovery(folder):
    before = clean_gui(folder / "offline")
    after = clean_gui(folder / "recovery")
    assert match(before, "test", "PASS offline")["received"] == 0
    assert not peer(folder / "offline/peer", (0, 0, 0))
    resumed = peer(folder / "recovery/peer", (0, 2, 0))
    assert resumed[-1]["mode"] == "drop"
    assert match(after, "test", "reconciled without resending or inventing a delivery")["received"] == 2
    assert match(after, "test", "PASS recovery")["received"] == 2
    return dict(offlineCalls=0, recovery=2, replay=0)


def modelgui(folder):
    events = clean_gui(folder)
    received = peer(folder / "peer", (0, 2, 0))
    assert match(events, "test", "GUI from blank, CLI changed size, local preview and cancel")["received"] == 0
    assert match(events, "test", "reopen, download, read usage and authorize API")["received"] == 1
    assert match(events, "test", "new order after closing browser")["received"] == 2
    for i, (run, raw, image) in enumerate((("05-first.run", "06-original", "06-delivered"),
                                           ("08-order", "08-order-raw", "08-order"))):
        record = load(folder / (run + ".json"))
        assert record["state"] == "delivered"
        assert sha(folder / (raw + ".png")) == received[i]["image_sha256"] == record["actions"][0]["original"]
        png(folder / (image + ".png"), record["sha256"])
    return dict(cancel=0, first=1, public=1)


def steps(folder):
    events = clean_gui(folder)
    rows = peer(folder / "peer", (2, 3, 2))
    assert match(events, "test", "created 4 presets without provider discovery")["received"] == 0
    assert match(events, "test", "fresh profile reopened partial, drew twice from one text")["received"] == 5
    labels = ("11-full", "12-step", "14-held", "15-alternate", "23-edit", "24-reorder")
    for label, receipt in zip(labels, (2, 3, 4, 5, 6, 7), strict=True):
        run = load(folder / (label + ".run.json"))
        assert all(a["state"] == "confirmed" for a in run["actions"])
        if label == "12-step":
            assert run["state"] == "partial" and [a["kind"] for a in run["actions"]] == ["text"]
        else:
            assert run["state"] == "delivered" and run["actions"][-1]["original"] == rows[receipt - 1]["image_sha256"]
    assert rows[2]["marker"] in rows[3]["prompt"] and rows[2]["marker"] in rows[4]["prompt"]
    assert len(rows[5]["refs"]) == 2 and rows[5]["refs"] == rows[6]["refs"][::-1]
    return dict(chat=2, generations=3, edits=2, reversed=True)


def cli(folder):
    report = load(folder / "author.json")
    assert report["ok"] and not report["production_calls"]
    commands = report["commands"]
    assert len(commands) >= 100 and all(e["expected_delta"] == e["received_delta"] for e in commands)
    rows = peer(folder / "peer", (1, 5, 2))
    assert sum(e["received_delta"] for e in commands) == len(rows)
    points = report["results"]
    assert points["hidden_input"]["configured"] and not points["hidden_input"]["echoed"]
    assert points["blank"]["approval_replay"] == "blocked"
    assert sha(folder / "original.png") == points["blank"]["original"] == rows[0]["image_sha256"]
    assert sha(folder / "published.png") == points["publication"]["sha256"]
    assert points["fixed"]["text_calls"] == 1 and points["fixed"]["image_seq"] == [4, 5]
    assert rows[5]["refs"] == rows[6]["refs"][::-1] and points["materials"]["reversed"]
    assert rows[-1]["mode"] == "drop" and points["manual_review"]["before"]["unknown"] == 1
    assert points["manual_review"]["after"]["unknown"] == 0
    return dict(commands=len(commands), generations=5, edits=2, chat=1)


def models(folder):
    events = load(folder / "checks.json")
    rows = peer(folder / "peer", (0, 7, 0))
    assert load(folder / "canary.json")["found"] == 0
    assert load(folder / "usage.json")["usage"] == {"confirmed": 7, "reserved": 0, "unknown": 0, "released": 0}
    race = match(events, "test", "twenty same-key posts; conflict 409")
    assert Counter(race["statuses"]) == {200: 19, 202: 1}
    assert match(events, "test", "A completed on its snapshot")["actualPeerSeconds"] >= 93
    limited = match(events, "test", "12-way final allowance race")
    assert Counter(limited["statuses"]) == {202: 1, 429: 11}
    assert limited["grant"]["remaining"] == 0 and limited["grant"]["confirmed"] == limited["grant"]["cap"] == 4
    labels = ("preview-A", "preview-B", "order-slow-A", "order-B", "order-A2")
    for i, (label, release) in enumerate(zip(labels, (None, None, "V2", "V3", "V2"), strict=True)):
        run = load(folder / (label + ".json"))
        assert run["release"] == release and run["state"] == "delivered"
        assert run["actions"][0]["original"] == rows[i]["image_sha256"] == sha(folder / (label + "-raw.png"))
        png(folder / (label + ".png"), run["sha256"])
        if label == "order-A2":
            assert run["id"] == race["run"] and run["job"] == race["job"]
    return dict(shots=7, sameKey=20, lastCreditRace=12, firstSnapshotSeconds=93)


def pending(folder):
    events = clean_gui(folder)
    writer, painter = peer(folder / "peer", (1, 1, 0))
    changed = match(events, "test", "canvas edited and saved, grant reviewed during provider wait")
    done = match(events, "test", "PASS isolated old revision delivered, never overwrote new draft")
    assert changed["seconds"] < 93 <= done["provider_seconds"] and changed["saved_rev"] == changed["trial_rev"] + 1
    assert done["actual_quality"] == painter["quality"] == "medium" and done["now_selected"] == "high"
    partial = load(folder / "01-text-only.run.json")
    assert partial["state"] == "partial" and partial["actions"][0]["output"]["text"] == writer["text"]
    assert painter["prompt"] == "薄荷色与木纹\n" + writer["text"]
    run = load(folder / "slow.json")
    assert run["id"] == changed["trial"] and run["rev"] == changed["trial_rev"] and run["state"] == "delivered"
    assert run["actions"][0]["original"] == painter["image_sha256"] == sha(folder / "slow-raw.png")
    assert run["sha256"] == done["delivered"] == sha(folder / "slow.png") == sha(folder / "history.png")
    return dict(chat=1, generations=1, pendingSeconds=done["provider_seconds"], staleDelivery=True)


def other(batch, suite):
    folder = batch / "evidence"
    log = (batch / "console.log").read_text(encoding="utf-8-sig").strip()
    if suite in ("layout", "assets", "files", "lifecycle", "semantics"):
        return functionality(folder, suite)
    if suite in UNIT:
        count = UNIT[suite]
        assert re.search(rf"Ran {count} tests in [0-9.]+s\s+OK$", log)
        detail = {}
        if suite in ("commit", "intake"):
            detail = commits(folder, suite)
        if suite == "panel":
            detail = panel(folder)
        return dict(tests=count, **detail)
    if suite == "restore":
        assert re.fullmatch("NodeTool 本机执行环境校验通过。 [a-f0-9]{64}", log)
        return dict(runtime=log.split()[-1])
    if suite == "mark":
        events = load(folder / "checks.json")
        assert not match(events, "case", "paused")["markerPresent"]
        record = match(events, "case", "concurrent")
        assert record["results"] == ["ok", "ok"] and record["partials"] == 0
        assert record["sha256"] == hashlib.sha256(b"atelier-m24-v1\n").hexdigest()
        rejected = {e["name"]: e["code"] for e in events if e["case"] == "negative" and e["unchanged"]}
        assert rejected == {"unrelated.txt": "occupied", ".edition.m24.short.part": "occupied",
                            "edition.m24": "legacy_home", "atelier.sqlite": "legacy_home"}
        return dict(concurrent=2, protected=4)
    if suite == "client":
        items = lines(folder / "client.jsonl")
        assert json.loads(log) == {"ok": True, "service": False, "offline_checks": 22}
        assert Counter(e["code"] for e in items) == {"body": 11, "offline": 6, "save": 1, "id": 2, "args": 2}
        assert all(not r["ok"] and r["exit"] != 0 for r in items)
        return dict(offline=len(items), rejected=16)
    if suite in ("cli", "modelgui", "recovery", "steps", "models", "pending"):
        return globals()[suite](folder)
    if suite == "policy":
        rows = peer(folder / "peer", (3, 9, 0))
        events = load(folder / "checks.json")
        assert match(events, "test", "six confirmations share a one-use approval")["received"] == 8
        assert match(events, "test", "wrong trust root rejected before HTTP")["received"] == len(rows)
        assert match(events, "test", "PASS policy checks")["received"] == 12
        assert load(folder / "canary.json")["found"] == 0
        return dict(generations=9, chat=3, untrustedPeerDelta=0)
    raise ValueError(suite)


def program_members(files):
    """Only executable inputs. The outer manifest also pins test and documentation files."""
    assert all(name.startswith(("v2/", ".local/atelier-v2/runtime/")) and ".." not in Path(name).parts
               and HEX.fullmatch(value) for name, value in files.items())
    return {name: h for name, h in files.items() if not name.startswith(("v2/tests/", "v2/guide/"))
            and not (name.startswith("v2/") and name.endswith(".md"))}


def product_tree(product):
    program = Path(product).resolve()
    if program.name != "v2":
        program = program / "v2"
    result = {}
    for root in (checked(program), checked(program.parent / ".local/atelier-v2/runtime")):
        for path in root.rglob("*"):
            checked(path)
            if path.is_file() and path.suffix != ".pyc" and "__pycache__" not in path.parts:
                result[path.relative_to(program.parent).as_posix()] = sha(path)
    return program_members(result)


def check_processes(batch, info, original):
    accounting = info["job"]
    ids = {tuple(t) for t in accounting["sampledIdentities"]}
    assert accounting["active"] == accounting["terminatedByLimit"] == 0
    assert accounting["total"] >= len(ids) >= 1
    assert all(pid > 0 and ticks > 0 for pid, ticks in ids)
    assert all((int(pid), ticks) in ids for pid, ticks in info["membersCreatedFileTime"].items())
    pids = {pid for pid, _ in ids}
    modified, changes = load(batch / "harness-modified.json"), load(batch / "harness-changes.json")
    assert {c["test"] for c in changes} == modified.keys()
    assert all(c["count"] >= 1 and "v2/tests/" + c["test"] in original for c in changes)
    script = "v2/" + info["script"]
    assert info["modifiedTestSha"] == modified.get(Path(script).name, original[script])
    folder = batch / "evidence"
    for f in folder.rglob("peer.json"):
        row = load(f)
        assert row["pid"] in pids and row["started_utc"] <= row["stopped_utc"]
        if row["protocol"] == "local-gemini-openai-https":
            assert row["source_sha256"] == original["v2/tests/gemini_lab.py"]
            assert row["shared_sha256"] == modified["provider_lab.py"]
        else:
            assert row["protocol"] == "local-synthetic-https"
            assert row["source_sha256"] == modified["provider_lab.py"]
    for f in folder.rglob("checks.json"):
        for row in load(f):
            if row.get("test") == "start" and "server" in row:
                for name in ("server_process", "peer_process"):
                    item = row[name]
                    assert item["alive"] and (item["pid"], item["ticks"]) in ids
            elif row.get("test") == "stop" and row.get("pid"):
                assert row["exited"] and (row["pid"], row["ticks"]) in ids
            elif row.get("test") == "forced exit":
                assert row["pid"] in pids and row["exitCode"] != 0
            elif row.get("case") in ("started", "stopped"):
                assert row["pid"] in pids
    if info["suite"] in ("browser", "layout", "assets", "files", "lifecycle", "semantics"):
        events = lines(folder / "events.jsonl")
        services = {e["output"]["pid"] for e in events if e["event"] == "cmd" and e.get("output", {}).get("pid")}
        assert services and services <= pids


def check_batch(root, suite, trial, expected=None):
    assert re.fullmatch("[a-z][a-z0-9-]{0,15}", trial)
    batch = checked(root / trial)
    for path in batch.rglob("*"):
        checked(path)
        assert path.suffix.lower() not in (".pem", ".key", ".sqlite", ".db", ".dpapi", ".vault")
    info = load(batch / "batch.json")
    assert info["tag"] == trial and info["suite"] == suite and info["ok"] and info["exit"] == 0
    assert info["jobEmpty"] and not info["activeAtClose"] and info["sourceMatches"] and not info.get("baseline")
    assert info["started"] <= info["ended"] and info["membersCreatedFileTime"].get(str(info["pid"]), 0) > 0
    assert set(info["portsReleased"]) == set(range(19100, 19119))
    assert 0 < info["peakBytes"] <= info["totalLimit"] and info["minFree"] >= info["reserve"]
    assert info["peakBytes"] + info.get("priorEvidence", 0) <= 600 * 1024 * 1024
    original = load(batch / "copy.json")
    assert original["v2/tests/legacy_run.py"] == info["runner"]
    check_processes(batch, info, original)
    copy = program_members(original)
    if expected is not None:
        assert copy == expected, (suite, "shipped runtime/application differs from this batch")
    folder = batch / "evidence"
    name = suite.removeprefix("g")
    if name in FAULTS:
        detail = actions(folder, FAULTS[name], suite.startswith("g"))
    elif suite in ("external", "gbackup"):
        detail = backup(folder, True, suite == "gbackup")
    elif suite in ("browser", "backup", "old", "isolation", "multimodal", "upgrade", "native", "races", "faults", "public"):
        detail = globals()[suite](folder)
    else:
        detail = other(batch, suite)
    return detail, copy


def verify(case_root, product=None):
    """Recompute the list of covered cases and underlying event, receipt and artifact checks."""
    if not __debug__:
        raise RuntimeError("verification requires Python without -O")
    root = checked(Path(case_root).resolve())
    manifest = load(root / "index.json")
    cases = manifest["cases"]
    assert manifest["format"] == "legacy-proof/1" and CORE == cases.keys()
    assert len(cases) == len(set(cases.values()))
    expected = product_tree(product) if product else None
    result = {}
    for suite, trial in sorted(cases.items()):
        try:
            detail, expected = check_batch(root, suite, trial, expected)
        except Exception as exc:
            raise ValueError("legacy verification failed in " + suite + "/" + trial) from exc
        result[suite] = detail
    return dict(groups=len(result), implementation=digest(expected), cases=result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--product", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.product), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
