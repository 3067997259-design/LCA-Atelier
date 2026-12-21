"""Public HTTP, Render CLI and Mock acceptance from fresh local P07 workspaces."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p07_qa_lab import HOST, ROOT, Lab, guarded_network, options, require, sha, wire, write

import concurrent.futures
import ctypes as ct
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import secrets
import struct
import time
import zlib
from collections import Counter
from copy import deepcopy

FIXTURES = json.loads((ROOT / "docs/atelier-v2-lca-contract/fixtures.json").read_bytes())
PUBLIC = "/v1/renders"
SCOPE = ["--scope-worlds", "demo", "--scope-branches", "main", "--scope-entities", "eQ,eT,eL",
         "--scope-bindings", "bQ,bQS,bT,bL"]


def swatch(path, rgb):
    """Create a small original programmatic RGB marker."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    w, h = 128, 96
    rows = b"".join(b"\x00" + bytes(rgb if y < 80 else rgb[::-1]) * w for y in range(h))
    payload = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    with path.open("xb") as fp:
        fp.write(payload)
    return sha(payload)


def publish(lab, flow, rev, *opts):
    plan = lab.owner("flow", "plan", flow, "--expect", rev, *opts)
    require(plan["canPublish"] and plan["mode"] == "local" and not plan["external"] and not plan["outbound"],
            "Only offline graphs are permitted")
    lab.owner("release", "publish", flow, "--expect", rev, "--approval", plan["approval"],
              "--epoch", plan["epoch"], *opts)
    caps = lab.render("--capabilities")["capabilities"]
    require(caps["target"]["mode"] == "local" and caps["target"]["epoch"] > plan["epoch"], "Release")
    lab.log("published", flow=flow, rev=rev, target=caps["target"], schemas=caps["schemas"])
    return caps


def setup(lab):
    hashes = {}
    for suffix, label, mapping, kind, purpose, rgb in (
            ("Q", "晴汐", "qingxi", "character", "actor", (42, 151, 192)),
            ("T", "桃子", "taozi", "character", "actor", (207, 101, 56)),
            ("L", "图书馆", "library", "place", "wide", (128, 210, 106))):
        pic = lab.root / f"swatch-{suffix}.png"
        hashes[suffix] = swatch(pic, rgb)
        lab.owner("entity", "create", "--kind", kind, "--id", "e" + suffix, "--world", "demo",
                  "--name", label, "--map", mapping, "--private-notes", "local-only-7-marker")
        lab.owner("material", "import", "m" + suffix, "--file", pic, "--expect", 0,
                  "--label", "private-asset-" + suffix, "--purpose", purpose)
        lab.owner("binding", "create", "--id", "b" + suffix, "--entity", "e" + suffix,
                  "--material", "m" + suffix, "--version", 1, "--purpose", purpose, "--status", "default")
    for bind, variant, state in (("bQS", "summer", "adopted"), ("bQW", "winter", "candidate")):
        lab.owner("binding", "create", "--id", bind, "--entity", "eQ", "--material", "mQ",
                  "--version", 1, "--purpose", "actor", "--status", state, "--variant", variant)
    body = {k: v for k, v in FIXTURES["orders"]["aisle"].items() if k != "target"}
    preview = lab.owner("run", "preview", "scene_local", "--expect", 1, "--scene-stdin", "--wait", 30,
                        payload=wire(body))
    require(preview["state"] == "delivered", "Scene preview")
    lab.log("scene_preview", swatches=hashes, id=preview["id"], sha256=preview["sha256"],
            state=preview["state"], counts=preview.get("counts"))
    caps = publish(lab, "scene_local", 1, "--probe-run", preview["id"], *SCOPE)
    require(caps["protocol"] == "atelier.render/1" and "lca.scene/1" in caps["schemas"], "Missing RC1")
    return caps, preview["id"]


def mixed(lab, baseline=False):
    caps, _ = setup(lab)
    raw = deepcopy(FIXTURES["orders"]["aisle"])
    raw["target"] = caps["target"]
    checks = []
    bad = [
        ("instance", {"copy_id": "only-copy-a"}),
        ("policy", {"distribution": "local_only"}),
        ("future", {"schema": "lca.scene/2"}),
        ("stale", {"target": {**caps["target"], "epoch": caps["target"]["epoch"] + 5}}),
        ("workflow", {"workflow": "unknown-flow"}),
        ("snapshot", {"format": "visual-snapshot-draft/0"}),
    ]
    if not baseline:
        bad += [
            ("nested", {"scene": {**raw["scene"], "copy_id": "copy-a"}}),
            ("visible", {"characters": [{**raw["characters"][0], "visible": True}, raw["characters"][1]]}),
            ("target_number", {"target": {**raw["target"], "epoch": float(raw["target"]["epoch"])}}),
        ]
    for i, (name, patch) in enumerate(bad):
        body = {**raw, **patch}
        path = lab.root / ("mixed-" + name + ".json")
        write(path, body)
        q = lab.owner("run", "list")["total"]
        key = "input-" + name
        out = lab.mock_call("submit", "--scene-file", path, "--key", key, cli=bool(i % 2),
                            expected=(0, 1, 2), allow_empty=True)
        status = lab.last
        after = lab.owner("run", "list")["total"]
        attempts = [row for row in lab.mock_call("transport-log")["entries"] if row["op"] == "submit"
                    and row["idem_key"] == key]
        row = {"case": name, "inputDelta": patch, "transport": "cli" if i % 2 else "http",
               "exit": status["exit"], "http": out.get("http"), "code": out.get("code"),
               "submitted": len(attempts), "created": after - q,
               "safe": status["exit"] == 2 and out.get("ok") is False and not attempts and after == q}
        if out.get("id"):
            job = lab.owner("run", "show", out["id"], "--wait", 20)
            row.update(job=out["id"], state=job["state"],
                       effective_schema=job.get("sceneBody", {}).get("schema"),
                       effective_fields=sorted(job.get("sceneBody", {})))
        lab.log("mixed", **row)
        checks.append(row)
    if not baseline:
        before = lab.mock_call("state")
        require(not before["orders"] and before["world"]["generation"] == 1, "Invalid order changed Mock state")
        dupe = lab.root / "duplicate.json"
        dupe.write_bytes(b'{"schema":"lca.scene/2",' + wire(raw)[1:])
        for name, path, rule in [
                ("dupe", dupe, "bad_json"),
                ("w1", lab.prog / "world-kit" / "snapshots" / "03-offer.json", "unsupported_schema")]:
            out = lab.mock_call("submit", "--scene-file", path, "--key", name, expected=(2,))
            require(out["code"] == rule and not lab.mock_call("state")["orders"], "Bad template was accepted")
            lab.log("mixed_strict", case=name, localCode=rule, registered=0)
        for name, valid in [("complete", raw), ("short", {k: raw[k] for k in ("camera", "characters", "scene", "request")})]:
            path = lab.root / (name + ".json")
            write(path, valid)
            out = lab.mock_call("submit", "--scene-file", path, "--key", name, cli=name == "complete")
            require(out.get("ok") and out["http"] == 202, "Valid order blocked")
            job = lab.owner("run", "show", out["id"], "--wait", 20)
            require(job["sceneBody"] == raw and job["state"] == "delivered", "Valid order changed")
            lab.log("mixed_valid", case=name, http=out["http"], job=out["id"], equal=True, state=job["state"])
    result = {"mode": "before" if baseline else "after", "cases": checks, "allRejected": all(r["safe"] for r in checks)}
    write(lab.proof / "mixed.json", result)
    require(result["allRejected"] != baseline, "Mock template must not discard conditional fields")
    return result


def delayed(lab, milliseconds):
    caps, _ = setup(lab)
    key = "hold-" + secrets.token_hex(12)
    count = lab.owner("run", "list")["total"]
    start = time.monotonic()
    seen_caps = lab.mock_call("capabilities")
    require(caps == seen_caps, "Caller target mismatch")
    lost = lab.mock_call("submit", "--event", "aisle", "--key", key, "--lost-receipt")
    submit_pid = lab.last["pid"]
    require(lost.get("server_http") == 202 and lost.get("receipt_lost"), "Expected lost receipt")
    lab.log("injected_receipt_loss", http=202, caller=submit_pid, submit_ms=lost["submit_ms"])
    before = lab.mock_call("state")
    require(len(before["orders"]) == 1 and before["orders"][0]["job_id"] is None, "Receipt was retained")
    world = lab.mock_call("advance", "--event", "evt-03", "--revision", 4)
    advance_pid = lab.last["pid"]
    require(world["revision"] == 4 and world["current_image"] is None, "World progress")
    lab.mock_call("unrelated", "第三步后登记其他事件")
    recovered = lab.mock_call("lookup", "--key", key)
    lookup_pid = lab.last["pid"]
    require(recovered.get("ok") and recovered["state"] in ("queued", "running")
            and recovered["target"] == caps["target"] and submit_pid != lookup_pid, "Restart lookup")
    lab.log("resumed", advancedEvent="evt-03", revision=4, advancePid=advance_pid, lookupPid=lookup_pid,
            job=recovered["id"], state=recovered["state"], delaySec=(time.monotonic() - start))
    pending = lab.mock_call("poll", "--key", key)
    require(pending["state"] in ("queued", "running") and not pending["ready"], "Job already finished")
    cli_status = lab.render("--status", recovered["id"])
    require(cli_status["state"] in ("queued", "running"), "CLI status")
    deadline = start + milliseconds / 1000 + 45
    while time.monotonic() < deadline:
        time.sleep(min(8, max(1, start + milliseconds / 1000 - time.monotonic())))
        answer = lab.mock_call("poll", "--key", key)
        if answer["state"] not in ("queued", "running"):
            break
    duration = time.monotonic() - start
    claim_pid = lab.last["pid"]
    require(duration * 1000 >= milliseconds and answer.get("disposition") == "archived_late", "Late image")
    snap = lab.mock_call("state")
    order = snap["orders"][0]
    require(snap["world"]["revision"] == 4 and snap["world"]["event_id"] == "evt-03"
            and snap["world"]["current_order"] is None and snap["world"]["current_image"] is None
            and order["revision"] == 3 and order["event_id"] == "evt-02"
            and order["job_id"] == recovered["id"] and order["submit_count"] == 1
            and order["adoption"] == "pending", "Late result changed live world")
    received = lab.mock_call("transport-log")["byTransport"]
    require(received["http"]["submit"] == 1 and received["http"]["lookup"] == 1 and
            received["http"]["image"] == 1 and received["http"]["status"] >= 2
            and not received["cli"], "Transport log")
    after = lab.owner("run", "list")["total"]
    require(after == count + 1, "Duplicate registration")
    job = lab.render("--status", recovered["id"])["job"]
    blob = Path(answer["path"])
    require(blob.parent == lab.mock / "cache" and sha(blob.read_bytes()) == job["sha256"] == answer["sha256"],
            "PNG differs from original")
    app_detail = lab.owner("run", "show", recovered["id"])
    require(app_detail["counts"]["draws"] == 1 and not app_detail["actions"], "Expected one local draw")
    lab.log("archived", durationSec=duration, claimPid=claim_pid, revision=3,
            currentRevision=4, disposition=answer["disposition"], transport=received)
    service_pid = lab.desc["pid"]
    lab.stop()
    lab.start_service()
    require(lab.desc["pid"] != service_pid and lab.render("--capabilities")["capabilities"] == caps,
            "Identity changed across restart")
    again = lab.mock_call("poll", "--key", key, cli=True)
    require(again["sha256"] == answer["sha256"] and again["disposition"] == "archived_late"
            and lab.owner("run", "list")["total"] == after, "Restart added a new order")
    result = {"ok": True, "trigger": "public ScenePreview ATELIER_TEST_SLOW_MS, isolated synthetic home",
              "delayMs": milliseconds, "actualSec": round(duration, 3), "receipt": "lost after HTTP 202 (injection)",
              "jobsAdded": after - count, "draws": app_detail["counts"]["draws"], "externalActions": 0,
              "job": recovered["id"], "restartedCaller": {"submit": submit_pid, "advance": advance_pid,
              "lookup": lookup_pid}, "stateAtLookup": recovered["state"], "disposition": again["disposition"],
              "revision": 3, "worldRevision": 4, "transport": lab.mock_call("transport-log")["byTransport"],
              "workspaceIdStable": True, "pidBefore": service_pid, "pidAfter": lab.desc["pid"],
              "sha256": again["sha256"]}
    write(lab.proof / "delayed.json", result)
    return result


def caller_key(lab):
    """Read the synthetic render-only principal created in this new workspace."""
    from p07_qa_lab import owned_paths
    require(lab.desc == lab.descriptor() and lab.home.parent == lab.root, "No verified test home")
    path = lab.home / "credentials" / "render.dpapi"
    owned_paths(path)
    require(0 < path.stat().st_size < 16384, "Missing test caller")
    protected = path.read_bytes()

    class Blob(ct.Structure):
        _fields_ = [("n", ct.c_uint32), ("p", ct.POINTER(ct.c_ubyte))]

    data = (ct.c_ubyte * len(protected)).from_buffer_copy(protected)
    crypt = ct.WinDLL("crypt32", use_last_error=True).CryptUnprotectData
    crypt.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                      ct.c_void_p, ct.c_uint32, ct.POINTER(Blob)]
    crypt.restype = ct.c_int
    release = ct.WinDLL("kernel32").LocalFree
    release.argtypes, release.restype = [ct.c_void_p], ct.c_void_p
    decoded = Blob()
    require(crypt(ct.byref(Blob(len(protected), data)), None, None, None, None, 1, ct.byref(decoded)),
            "Isolated caller unavailable")
    try:
        key = ct.string_at(decoded.p, decoded.n)
        require(re.fullmatch(rb"[-A-Za-z0-9_]{43}", key), "Malformed synthetic identity")
        return key
    finally:
        ct.memset(decoded.p, 0, decoded.n)
        release(decoded.p)


class Wire:
    """Independent RC1 HTTP audit. No renderer or workbench imports."""

    def __init__(self, lab):
        self.port, self.identity, self.auth = lab.port, lab.desc, caller_key(lab)
        self.events = []

    def request(self, path, *, key=None, body=None, expect=200, reason=None, auth=True, extra=None):
        conn = http.client.HTTPConnection(HOST, self.port, timeout=15)
        try:
            conn.connect()
            conn.auto_open = False
            sock = conn.sock
            require(sock.getpeername() == (HOST, self.port), "Unexpected peer")
            nonce = secrets.token_hex(24)
            conn.request("GET", "/health?challenge=" + nonce)
            resp = conn.getresponse()
            raw = resp.read(65537)
            require(resp.status == 200 and len(raw) <= 65536 and conn.sock is sock and
                    resp.headers.get_content_type() == "application/json", "Handshake")
            reply = json.loads(raw)
            require(reply.get("pid") == self.identity["pid"] and reply.get("instance") == self.identity["instance"]
                    and hmac.compare_digest(reply["proof"], hmac.new(
                        self.auth, ("atelier-v2:" + nonce).encode("ascii"), hashlib.sha256).hexdigest()),
                    "Wrong target")
            headers = {"Connection": "close"}
            if auth:
                headers["Authorization"] = b"Bearer " + self.auth
            if key:
                headers["Idempotency-Key"] = key
            if extra:
                headers.update(extra)
            if body is None:
                method, data = "GET", None
            else:
                method = "POST"
                data = body if isinstance(body, bytes) else wire(body)
                headers["Content-Type"] = "application/json"
            conn.request(method, path, data, headers)
            resp = conn.getresponse()
            mime = resp.headers.get_content_type()
            image = path.endswith("/image") and resp.status == 200
            limit = (16 * 1024 * 1024 if image else 262144)
            raw = resp.read(limit + 1)
            require(mime == ("image/png" if image else "application/json") and len(raw) <= limit
                    and str(len(raw)) == resp.headers["Content-Length"], "MIME or length")
            require(self.auth not in raw and not any(x in raw for x in (
                b"local-only-7-marker", b"private-asset-", b"atelier.sqlite", b"orderResolution",
                b"receipt_lost", b"ballots", b"trace\"", b"provider-vault", b"\\Users\\", b"D:\\",
                b"api/runs", b"credentials", b"asset_bindings", b"sceneBody", b"\"request\"")),
                "Nonpublic field in response")
            result = raw if image else json.loads(raw)
            allowed = (expect,) if isinstance(expect, int) else expect
            row = {"method": method, "path": path, "status": resp.status, "bytes": len(raw),
                   "sha256": sha(raw), "same_connection": True}
            if data is not None:
                row["body_bytes"], row["body_sha256"] = len(data), sha(data)
            if not image:
                row.update({k: result[k] for k in ("id", "code", "release", "state") if k in result})
                if resp.status >= 400:
                    require(set(result) == {"code", "error"}, "Non-public error")
            self.events.append(row)
            require(resp.status in allowed and (not reason or result.get("code") == reason),
                    ("HTTP mismatch", path, resp.status, row.get("code"), expect, reason))
            return result
        finally:
            conn.close()

    def poll(self, id_, target, timeout=45):
        deadline = time.monotonic() + timeout
        while True:
            job = self.request(PUBLIC + "/" + id_)
            receipt(job, target=target, id_=id_)
            if not job["pending"]:
                return job
            require(time.monotonic() < deadline, "Local order timeout")
            time.sleep(.4)


def receipt(job, *, target=None, id_=None):
    wanted = {"id", "release", "state", "ready", "pending", "can_retry", "status_url", "image_url",
              "created", "updated"}
    allowed = wanted | {"schema", "target", "step", "width", "height", "bytes", "sha256", "code",
                        "error", "recordedState"}
    require(wanted <= set(job) <= allowed and (not id_ or job["id"] == id_), "Receipt shape or identity")
    require(re.fullmatch("[0-9a-f]{32}", job["id"]) and re.fullmatch("V[1-9][0-9]{0,9}", job["release"])
            and job["state"] in ("queued", "running", "delivered", "failed", "rejected", "unknown")
            and job["pending"] is (job["state"] in ("queued", "running"))
            and job["ready"] is (job["state"] == "delivered") and job["can_retry"] is False,
            "State or release mismatch")
    require(job["status_url"] == PUBLIC + "/" + job["id"] and job["image_url"] == job["status_url"] + "/image",
            "Changed result location")
    if target is not None:
        require(job.get("schema") == "lca.scene/1" and job["target"] == target and job["release"] == target["release"],
                "Scene target changed")
    if job["ready"]:
        require(type(job["width"]) is int and 0 < job["width"] <= 3200 and
                type(job["height"]) is int and 0 < job["height"] <= 3200 and
                type(job["bytes"]) is int and 0 < job["bytes"] <= 16 * 1024 * 1024 and
                re.fullmatch("[a-f0-9]{64}", job["sha256"]), "Bad PNG declaration")
    return job["id"]


def verify_png(job, raw):
    from PIL import Image
    require(len(raw) == job["bytes"] and sha(raw) == job["sha256"], "Wrong delivery")
    require(raw[:8] == b"\x89PNG\r\n\x1a\n", "PNG magic")
    stream = io.BytesIO(raw[8:])
    chunks, packed = [], bytearray()
    while True:
        n, kind = struct.unpack(">I4s", stream.read(8))
        require(n <= 16 * 1024 * 1024 and kind in (b"IHDR", b"IDAT", b"IEND"), "Unexpected PNG chunk")
        payload = stream.read(n)
        require(len(payload) == n and zlib.crc32(kind + payload) == struct.unpack(">I", stream.read(4))[0],
                "Chunk CRC")
        chunks.append(kind)
        if kind == b"IHDR":
            w, h, depth, colour, comp, flt, interlace = struct.unpack(">IIBBBBB", payload)
            require((w, h) == (job["width"], job["height"]) and depth == 8 and colour in (2, 6)
                    and not (comp or flt or interlace), "Wrong PNG layout")
        elif kind == b"IDAT":
            packed.extend(payload)
        else:
            require(not n and not stream.read(1), "IEND or trailing data")
            break
    require(chunks[0] == b"IHDR" and chunks.count(b"IHDR") == 1 and b"IDAT" in chunks, "PNG shape")
    cap = h * (w * (3 if colour == 2 else 4) + 1)
    dec = zlib.decompressobj()
    require(len(dec.decompress(packed, cap + 1)) == cap and dec.eof and not dec.unused_data, "Inflate")
    with Image.open(io.BytesIO(raw)) as image:
        require(image.format == "PNG" and image.n_frames == 1 and image.size == (w, h), "Image decode")
        image.load()
        pixel_sha = sha(image.tobytes())
    return {"sha256": sha(raw), "pixel_sha256": pixel_sha, "bytes": len(raw), "width": w,
            "height": h, "chunks": len(chunks), "frames": 1, "mode": image.mode}


def keygen():
    return secrets.token_hex(16)


def public_http(lab, api, body, name, *, fanout=1):
    target, key = body.get("target"), keygen()
    before = lab.owner("run", "list")["total"]
    api.request(PUBLIC + "/lookup", body=body, key=key, expect=404, reason="order_not_found")
    require(lab.owner("run", "list")["total"] == before, "Lookup inserted a new intent")
    if fanout > 1:
        start = len(api.events)
        with concurrent.futures.ThreadPoolExecutor(max_workers=fanout) as pool:
            jobs = list(pool.map(lambda _: api.request(PUBLIC, key=key, body=body, expect=(200, 202)), range(fanout)))
        statuses = [entry["status"] for entry in api.events[start:]]
        require(len({r["id"] for r in jobs}) == 1 and statuses.count(202) == 1
                and statuses.count(200) == fanout - 1, "Duplicate acceptance")
        job = jobs[0]
    else:
        job = api.request(PUBLIC, key=key, body=body, expect=202)
    rid = receipt(job, target=target)
    matched = api.request(PUBLIC + "/lookup", key=key, body=body)
    receipt(matched, target=target, id_=rid)
    api.request(PUBLIC, key=key, body={**body, "request": "变更后的不同请求"}, expect=409, reason="key_conflict")
    api.request(PUBLIC + "/lookup", key=key, body={**body, "request": "不同题意"}, expect=409, reason="key_conflict")
    job = api.poll(rid, target)
    require(job["state"] == "delivered", ("No public delivery", job.get("code")))
    raw = api.request(PUBLIC + "/" + rid + "/image")
    report = verify_png(job, raw)
    require(raw == api.request(PUBLIC + "/" + rid + "/image"), "Reclaim changed PNG")
    require(lab.owner("run", "list")["total"] == before + 1, "Duplicate service job")
    private = lab.owner("run", "show", rid)
    require(private.get("counts", {}).get("draws") == 1 and not private["actions"], "Unexpected draws/actions")
    refs = [r.get("binding_id") for r in (private.get("orderResolution") or {}).get("selectedRefs", [])]
    if name == "aisle":
        require("bQS" in refs and "bT" not in refs, ("Observer or outfit mismatch", refs))
    if name == "empty":
        require("bQ" not in refs and "bT" not in refs and "bQS" not in refs, "People in empty scene")
    lab.log("http", case=name, release=job["release"], job=rid, concurrent=fanout, newOrders=1,
            draws=1, actions=0, refs=refs, receipt_fields=sorted(job), **report)
    if name in ("aisle", "empty"):
        (lab.proof / (name + ".png")).write_bytes(raw)
    return key, job


def with_target(body, target):
    return {**deepcopy(body), "target": target}


def invalid_requests(lab, api, aisle, owner_job):
    before = lab.owner("run", "list")["total"]
    expected = FIXTURES["invalidRequests"] + [
        {"pointer": "/scene/world_id", "value": "elsewhere", "http": 409, "code": "asset_unavailable"},
        {"pointer": "/scene/branch_id", "value": "fork", "http": 409, "code": "asset_unavailable"},
        {"pointer": "/characters/1/outfit", "value": "winter", "http": 409, "code": "asset_unavailable"},
        {"pointer": "/target/workspace_id", "value": "0"*32, "http": 409, "code": "target_changed"},
        {"pointer": "/scene/revision", "value": True, "http": 422, "code": "bad_scene"},
        {"pointer": "/scene/revision", "value": 3.01, "http": 422, "code": "bad_scene"},
        {"pointer": "/scene/copy_id", "value": "book-19", "http": 422, "code": "bad_scene"},
        {"pointer": "/facts", "value": [], "http": 422, "code": "extra_field"},
    ]
    for i, vector in enumerate(expected):
        body = deepcopy(aisle)
        obj = body
        *parts, last = vector["pointer"].strip("/").split("/")
        for part in parts:
            obj = obj[int(part) if part.isdigit() else part]
        obj[last] = vector["value"]
        api.request(PUBLIC, key=keygen(), body=body, expect=vector["http"], reason=vector["code"])
        lab.log("rc1_negative", source="RC1" if i < len(FIXTURES["invalidRequests"]) else "P07",
                n=i + 1, **vector)
    for raw in (b"\xef\xbb\xbf" + wire(aisle), b'{"schema":"lca.scene/2",' + wire(aisle)[1:],
                wire(aisle).replace(b'"revision":3', b'"revision":NaN'), b"{", b'{"request":"\xff"}'):
        api.request(PUBLIC, key=keygen(), body=raw, expect=422, reason="bad_json")
    api.request("/v1/capabilities", auth=False, expect=401, reason="unauthorized")
    api.request("/v1/capabilities", extra={"Origin": "null"}, expect=403, reason="origin")
    api.request("/api/state", expect=403, reason="forbidden")
    api.request("/api/runs/" + owner_job, expect=403, reason="forbidden")
    for suffix in ("", "/image", "/artifacts"):
        api.request(PUBLIC + "/" + owner_job + suffix, expect=404)
    require(lab.owner("run", "list")["total"] == before, "Negative case added orders")
    lab.log("boundaries", originalVectors=len(FIXTURES["invalidRequests"]),
            extraVectors=len(expected) - len(FIXTURES["invalidRequests"]), malformed=5,
            access=7, newOrders=0)


def cli_order(lab, api, body):
    key, target = keygen(), body["target"]
    before = lab.owner("run", "list")["total"]
    raw = wire(body)
    base = ["--body-stdin", "--key", key]
    submitted = lab.render(*base, "--submit-only", payload=raw)
    require(submitted["http"] == 202, "Render did not submit")
    rid = receipt(submitted["job"], target=target)
    found = lab.render(*base, "--lookup", payload=raw)
    require(found["http"] == 200, "CLI lookup failed")
    receipt(found["job"], target=target, id_=rid)
    receipt(api.request(PUBLIC + "/lookup", key=key, body=body), target=target, id_=rid)
    conflict = lab.render(*base, "--submit-only", payload=wire({**body, "request": "第二个不同的镜头"}), expected=(4,))
    require(conflict["http"] == 409 and conflict["cause"] == "key_conflict", "Render conflict")
    for _ in range(15):
        status = lab.render("--status", rid)["job"]
        receipt(status, target=target, id_=rid)
        if not status["pending"]:
            break
        time.sleep(1)
    require(status["ready"], "CLI delivery")
    destination = lab.root / "递书 原件.png"
    claim = lab.render("--id", rid, "--out", destination)
    require(claim["id"] == rid and claim["job"] == status and claim["sha256"] == status["sha256"], "Render order")
    raw = destination.read_bytes()
    report = verify_png(status, raw)
    require(api.request(PUBLIC + "/" + rid + "/image") == raw, "Different HTTP and CLI results")
    (lab.proof / "duo.png").write_bytes(raw)
    lab.render("--id", rid, "--out", destination, expected=(2,))
    require(destination.read_bytes() == raw, "Overwrote existing original")
    bad = lab.render("--body-stdin", "--submit-only", "--key", keygen(),
                     payload=(lab.prog / "world-kit" / "snapshots" / "03-offer.json").read_bytes(), expected=(2,))
    require(bad["code"] == "body" and lab.owner("run", "list")["total"] == before + 1, "Render W1 refusal")
    private = lab.owner("run", "show", rid)
    refs = [r.get("binding_id") for r in private["orderResolution"]["selectedRefs"]]
    require("bQ" in refs and "bT" in refs and private["counts"]["draws"] == 1 and not private["actions"],
            ("Duo actors or draw count", refs))
    lab.log("render_cli", case="duo", job=rid, http=202, newOrders=1, draws=1, actions=0, refs=refs,
            keyConflict=409, protectedOutput=True, rawW1Refused=True, crossTransportEqual=True, **report)
    return status


def mock_cli(lab, api, caps):
    before = lab.owner("run", "list")["total"]
    key = keygen()
    require(lab.mock_call("capabilities", cli=True) == caps, "Mock CLI capabilities")
    lost = lab.mock_call("submit", "--event", "aisle", "--key", key, "--lost-receipt", cli=True)
    require(lost.get("receipt_lost") and lost["server_http"] == 202, "Mock CLI receipt loss")
    resumed = lab.mock_call("lookup", "--key", key, cli=True)
    require(resumed.get("ok") and resumed["target"] == caps["target"], "Mock CLI lookup")
    rid = resumed["id"]
    for _ in range(12):
        found = lab.mock_call("poll", "--key", key, cli=True)
        if found["ready"]:
            break
        time.sleep(1)
    require(found["disposition"] == "current_candidate" and found["adoption"] == "pending",
            "Unreviewed external candidate")
    job = api.request(PUBLIC + "/" + rid)
    receipt(job, target=caps["target"], id_=rid)
    path = Path(found["path"])
    require(path.parent == lab.mock / "cache", "Cache path")
    report = verify_png(job, path.read_bytes())
    lab.mock_call("adopt", "--key", key, "--state", "rejected", cli=True)
    reread = lab.mock_call("poll", "--key", key, cli=True)
    require(reread["disposition"] == "rejected_by_author" and reread["adoption"] == "rejected"
            and reread["sha256"] == job["sha256"] and lab.mock_call("state")["world"]["current_image"] is None,
            "Candidate revived")
    transport = lab.mock_call("transport-log")["byTransport"]
    require(not transport["http"] and transport["cli"]["submit"] == 1 and transport["cli"]["lookup"] == 1
            and transport["cli"]["image"] == 2 and transport["cli"]["status"] >= 2 and
            transport["cli"]["capabilities"] >= 1 and lab.owner("run", "list")["total"] == before + 1,
            ("Mock CLI five operations", transport))
    lab.log("mock_cli", job=rid, transport=transport, original202=True, newOrders=1,
            disposition=reread["disposition"], adoption=reread["adoption"], **report)


def missing(lab, api, job):
    from p07_qa_lab import instance_start, owned_paths
    sha256, rid = job["sha256"], job["id"]
    require(lab.home.parent == lab.root and lab.descriptor() == lab.desc and
            instance_start(lab.desc["pid"]) == lab.created, "Only isolated test workspace may be changed")
    obj = lab.home / "objects" / sha256[:2] / (sha256 + ".png")
    held = lab.root / "injected-absent.png"
    owned_paths(obj)
    owned_paths(held)
    before = lab.owner("run", "list")["total"]
    require(obj.is_relative_to(lab.home / "objects") and obj.is_file() and not held.exists()
            and sha(obj.read_bytes()) == sha256, "No isolated original to test")
    path = PUBLIC + "/" + rid
    obj.rename(held)
    try:
        failed = api.request(path)
        receipt(failed, id_=rid, target=job.get("target"))
        require(failed.get("recordedState") == "delivered" and failed.get("code") == "file_missing"
                and failed["state"] == "failed", "Missing file diagnosis")
        api.request(path + "/image", expect=410, reason="file_missing")
        cli = lab.render("--id", rid, "--out", lab.root / "must-not-exist.png", expected=(5,))
        require(cli.get("code") == "failed" and cli.get("recordedState") == "delivered"
                and not (lab.root / "must-not-exist.png").exists(), "Render failed to protect absent original")
    finally:
        require(held.is_file() and sha(held.read_bytes()) == sha256 and not obj.exists(), "Restore conflict")
        held.rename(obj)
    restored = api.request(path)
    require(restored == job and sha(api.request(path + "/image")) == sha256
            and lab.owner("run", "list")["total"] == before, "Original changed")
    lab.log("missing", injection="moved same-test object and restored exact bytes", job=rid, status="failed",
            recordedState="delivered", http=410, code="file_missing", cliExit=5, sha256=sha256, newOrders=0)


def switch(lab, api, body, key, job, legacy, oldkey, oldjob):
    target = body["target"]
    lab.owner("flow", "new", "七号直出", "--id", "wireDirect", "--template", "direct")
    direct = publish(lab, "wireDirect", 1)
    require(direct["schemas"] == ["legacy"], "Unexpected direct schemas")
    before = lab.owner("run", "list")["total"]
    for old, k, frozen in ((body, key, job), (legacy, oldkey, oldjob)):
        require(api.request(PUBLIC, key=k, body=old) == frozen and
                api.request(PUBLIC + "/lookup", key=k, body=old) == frozen, "Replayed order changed release")
    api.request(PUBLIC, key=keygen(), body=with_target(body, direct["target"]),
                expect=409, reason="schema_unavailable")
    require(lab.owner("run", "list")["total"] == before, "Switch created duplicate orders")
    sentence = "夜色里的旧港，橘黄色路灯"
    output = lab.root / "direct.png"
    ordinary = lab.render(sentence, "--out", output)
    require(ordinary["release"] == direct["target"]["release"] and ordinary["job"]["ready"], "Plain text")
    data = verify_png(ordinary["job"], output.read_bytes())
    lab.log("direct", source="Render positional text", release=ordinary["release"], job=ordinary["id"], **data)
    lab.owner("release", "rollback", target["release"], "--epoch", direct["target"]["epoch"])
    rolled = api.request("/v1/capabilities")
    current = rolled["target"]
    require(rolled == lab.render("--capabilities")["capabilities"] and current["epoch"] > direct["target"]["epoch"]
            and {**current, "epoch": target["epoch"]} == target, "Rollback lost identity")
    api.request(PUBLIC, key=keygen(), body=body, expect=409, reason="target_changed")
    require(api.request(PUBLIC + "/lookup", key=key, body=body) == job and
            lab.owner("run", "list")["total"] == before + 1, "Rollback created duplicate orders")
    freshkey, fresh = public_http(lab, api, with_target(body, current), "rollback")
    require(freshkey != key and fresh["id"] != job["id"], "New request pooled with old order")
    lab.log("switch", oldTarget=target, directTarget=direct["target"], rolledTarget=current, staleHttp=409,
            oldJob=job["id"], freshJob=fresh["id"], legacyJob=oldjob["id"], preexistingLookupPreserved=True)
    return rolled


def public(lab):
    api = Wire(lab)
    try:
        baseline = lab.owner("run", "list")
        base_modes = Counter(row["mode"] for row in baseline["runs"])
        require(base_modes == {"check": 1} and baseline["total"] == 1, ("V1 publication", base_modes))
        lab.log("factory", modes=dict(base_modes), total=baseline["total"])
        initial = api.request("/v1/capabilities")
        require(initial == lab.render("--capabilities")["capabilities"] and initial["schemas"] == ["legacy"]
                and initial["target"]["mode"] == "local", "Legacy default")
        legacy = deepcopy(FIXTURES["legacy"])
        oldkey, oldjob = public_http(lab, api, legacy, "legacy")
        caps, author_id = setup(lab)
        require(caps == api.request("/v1/capabilities") and
                caps["target"]["workspace_id"] == initial["target"]["workspace_id"], "Wrong RC1 workspace")
        orders = {k: with_target(v, caps["target"]) for k, v in FIXTURES["orders"].items()}
        invalid_requests(lab, api, orders["aisle"], author_id)
        key, job = public_http(lab, api, orders["aisle"], "aisle", fanout=20)
        api.request(PUBLIC + "/" + job["id"] + "/artifacts/" + job["sha256"], expect=404)
        api.request("/api/runs/" + job["id"] + "/artifacts/" + job["sha256"], expect=403, reason="forbidden")
        public_http(lab, api, orders["empty"], "empty")
        duo = cli_order(lab, api, orders["duo"])
        mock_cli(lab, api, caps)
        rolled = switch(lab, api, orders["aisle"], key, job, legacy, oldkey, oldjob)
        missing(lab, api, duo)
        history = lab.owner("run", "list")
        modes = Counter(row["mode"] for row in history["runs"])
        registered = {row["id"] for row in history["runs"] if row["mode"] == "api"}
        expected = {event["job"] for event in lab.history
                    if event["event"] in ("http", "render_cli", "mock_cli", "direct")}
        lab.log("ledger", modes=dict(modes), total=history["total"], orders=sorted(registered),
                expected=sorted(expected))
        result = {"ok": True, "origin": "fresh isolated P07 local loopback", "rc1": caps,
                  "legacy": initial, "rolled": rolled, "total": history["total"], "modes": dict(modes),
                  "httpCalls": len(api.events), "aisleId": job["id"], "duoId": duo["id"]}
        require(result["total"] == 11 and modes == {"api": 7, "preview": 1, "check": 3} and
                registered == expected and len(registered) == 7, ("Unexpected orders", modes))
        write(lab.proof / "public.json", result)
        return result
    finally:
        write(lab.proof / "wire.json", api.events)



def main():
    parser = options()
    parser.add_argument("--case", choices=["mixed-before", "mixed-after", "delayed", "public"], required=True)
    args = parser.parse_args()
    guarded_network()
    lab = Lab(args)
    try:
        lab.preflight()
        lab.start_service(121_000 if args.case == "delayed" else None)
        if args.case.startswith("mixed"):
            summary = mixed(lab, args.case == "mixed-before")
        elif args.case == "delayed":
            summary = delayed(lab, 121_000)
        elif args.case == "public":
            summary = public(lab)
    finally:
        lab.finish()
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
