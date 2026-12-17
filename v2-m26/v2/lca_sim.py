"""Independent Mock LCA Caller (M3.0 RC1).

Zero imports from atelier2. Talks ONLY through Atelier's public loopback API
(via render.py subprocess OR direct §6 HTTP handshake + HMAC-SHA256).
Maintains its own persistent SQLite queue and world progression state, proving
non-blocking async submission, client close/restart recovery, late-arrival
archiving, and strict target/mode protection.
"""
from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import hmac
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import struct
import subprocess
import sys
import threading
from contextlib import contextmanager
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
RENDER_PY = Path(__file__).resolve().parent / "render.py"
SCENE_SCHEMA = "lca.scene/1"
MAX_PNG = 16 * 1024 * 1024
MAX_SIDE = 3200
LEGACY_PORTS = (18740, 18840, 18940, 18950)

SAMPLE_EVENTS = {
    "aisle": {
        "request": "从桃子的视角看向两排书架之间，晴汐正踮起脚去够高处的一本书。",
        "scene": {"world_id": "demo", "branch_id": "main", "event_id": "evt-02", "id": "library-aisle",
                  "revision": 3, "place": "library", "time": "午后", "encounter": 2},
        "camera": {"perspective": "first_person", "observer": "taozi"},
        "characters": [
            {"id": "taozi", "visible": False},
            {"id": "qingxi", "visible": True, "action": "踮脚伸手够书", "outfit": "summer"},
        ],
    },
    "duo": {
        "request": "桃子站在左边，晴汐从右边把一本书递给她。",
        "scene": {"world_id": "demo", "branch_id": "main", "event_id": "evt-03", "id": "library-aisle",
                  "revision": 4, "place": "library", "time": "午后", "encounter": 2},
        "camera": {"perspective": "third_person"},
        "characters": [
            {"id": "taozi", "visible": True, "action": "在左侧接书"},
            {"id": "qingxi", "visible": True, "action": "从右侧递书"},
        ],
    },
    "empty": {
        "request": "午后空无一人的图书馆。",
        "scene": {"world_id": "demo", "branch_id": "main", "event_id": "evt-04", "id": "library",
                  "revision": 1, "place": "library"},
        "camera": {"perspective": "third_person"},
        "characters": [],
    },
}


# ----------------------------------------------------------------------
# Independent §6 Public HTTP Client (Zero atelier2 imports!)
# ----------------------------------------------------------------------

def _unseal_render_token(home: Path) -> tuple[int, bytes]:
    if not home.is_dir():
        raise RuntimeError(f"Workspace not found: {home}")
    marker = home / "edition.m26"
    if not marker.is_file() or marker.read_bytes() != b"atelier-m26-v1\n":
        raise RuntimeError("Target workspace is not a valid Atelier v2.6 workspace (edition.m26 missing)")
    inst = json.loads((home / "instance.json").read_bytes().decode("utf-8"))
    port = inst["port"]
    if type(port) is not int or not 1024 <= port <= 65535 or port in LEGACY_PORTS:
        raise RuntimeError(f"Refused unsafe/legacy port: {port}")

    class Blob(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

    raw = (home / "credentials" / "render.dpapi").read_bytes()
    buf = ct.create_string_buffer(raw)
    src, dst = Blob(len(raw), ct.addressof(buf)), Blob()
    unseal = ct.WinDLL("crypt32").CryptUnprotectData
    unseal.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                       ct.c_void_p, ct.c_uint32, ct.POINTER(Blob)]
    unseal.restype = ct.c_int
    free = ct.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ct.c_void_p], ct.c_void_p
    if not unseal(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise RuntimeError("DPAPI unprotect failed")
    try:
        tok = ct.string_at(dst.data, dst.size)
        if not re.fullmatch(rb"[A-Za-z0-9_-]{43}", tok):
            raise RuntimeError("Invalid render token format")
        return port, tok
    finally:
        ct.memset(dst.data, 0, dst.size)
        free(dst.data)


def _public_request(home: Path, method: str, path: str, *, body: bytes | None = None,
                    idem_key: str | None = None, timeout: float = 8.0, expect_image: bool = False) -> tuple[int, str, bytes]:
    port, token = _unseal_render_token(home)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.connect()
        conn.auto_open = False
        nonce = secrets.token_hex(24)
        expected = hmac.digest(token, b"atelier-v2:" + nonce.encode("ascii"), "sha256").hex()
        conn.request("GET", "/health?challenge=" + nonce)
        h_resp = conn.getresponse()
        h_raw = h_resp.read(65536)
        if h_resp.status != 200 or conn.sock is None:
            raise RuntimeError("Handshake failed before sending token")
        h_obj = json.loads(h_raw.decode("utf-8"))
        if not hmac.compare_digest(str(h_obj.get("proof", "")), expected):
            raise RuntimeError("Proof mismatch — refusing to send render token")

        headers = {"Authorization": b"Bearer " + token, "Connection": "close"}
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
            if idem_key:
                headers["Idempotency-Key"] = idem_key
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        limit = MAX_PNG if expect_image else 262144
        data = resp.read(limit + 1)
        if len(data) > limit:
            raise RuntimeError("Response exceeded RC1 size limit")
        return resp.status, resp.headers.get_content_type(), data
    finally:
        conn.close()


def _check_receipt(job, target, expected_id=None):
    rid = job.get("id") if isinstance(job, dict) else None
    if (not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{32}", rid)
            or (expected_id is not None and rid != expected_id)
            or job.get("schema") != SCENE_SCHEMA or job.get("target") != target
            or job.get("release") != target["release"] or job.get("can_retry") is not False
            or job.get("status_url") != f"/v1/renders/{rid}"
            or job.get("image_url") != f"/v1/renders/{rid}/image"
            or job.get("state") not in ("queued", "running", "delivered", "failed", "unknown", "rejected")
            or job.get("pending") is not (job["state"] in ("queued", "running"))
            or job.get("ready") is not (job["state"] == "delivered")):
        raise RuntimeError("Job receipt correlation mismatch")


def _verify_png_strict(job: dict, raw: bytes) -> dict:
    w, h = job.get("width"), job.get("height")
    sha_hex = hashlib.sha256(raw).hexdigest()
    if (type(w) is not int or type(h) is not int or not 0 < w <= MAX_SIDE or not 0 < h <= MAX_SIDE
            or len(raw) > MAX_PNG or len(raw) != job.get("bytes") or sha_hex != job.get("sha256")
            or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[8:16] != b"\x00\x00\x00\rIHDR"
            or raw[16:24] != struct.pack(">II", w, h)
            or raw[24:29] not in (b"\x08\x02\0\0\0", b"\x08\x06\0\0\0")):
        raise RuntimeError("PNG integrity check failed")
    pos, packed = 8, bytearray()
    while pos + 12 <= len(raw):
        sz = int.from_bytes(raw[pos:pos + 4], "big")
        kind = raw[pos + 4:pos + 8]
        end = pos + 8 + sz
        if end + 4 > len(raw) or zlib.crc32(raw[pos + 4:end]) != int.from_bytes(raw[end:end + 4], "big"):
            raise RuntimeError("PNG CRC mismatch")
        if kind == b"IDAT":
            packed.extend(raw[pos + 8:end])
        if kind == b"IEND":
            if sz != 0 or end + 4 != len(raw):
                raise RuntimeError("PNG trailing bytes")
            break
        pos = end + 4
    else:
        raise RuntimeError("PNG missing IEND")
    stride = 1 + w * (3 if raw[25] == 2 else 4)
    dec = zlib.decompressobj()
    px = dec.decompress(packed, h * stride + 1)
    if len(px) != h * stride or not dec.eof or dec.unused_data or any(x > 4 for x in px[::stride]):
        raise RuntimeError("PNG pixel stream invalid")
    return {"width": w, "height": h, "bytes": len(raw), "sha256": sha_hex}


# ----------------------------------------------------------------------
# Persistent Independent Mock LCA Store
# ----------------------------------------------------------------------

class MockLCA:
    def __init__(self, state_dir: Path, atelier_home: Path, *, allow_external_lab: bool = False, use_cli: bool = False):
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = self.state_dir / "cache"
        self.cache_dir.mkdir(exist_ok=True)
        self.atelier_home = atelier_home
        self.allow_external_lab = allow_external_lab
        self.use_cli = use_cli
        self.db_path = self.state_dir / "mock_lca.sqlite"
        self._init_db()

    @contextmanager
    def _conn(self):
        c = sqlite3.connect(self.db_path, timeout=8)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def _init_db(self) -> None:
        with self._conn() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS world_state(
                id INTEGER PRIMARY KEY CHECK(id=1),
                world_id TEXT NOT NULL, branch_id TEXT NOT NULL, event_id TEXT NOT NULL,
                scene_id TEXT NOT NULL, revision INTEGER NOT NULL, slot TEXT NOT NULL,
                generation INTEGER NOT NULL, paused INTEGER NOT NULL DEFAULT 0,
                current_image TEXT, current_order TEXT);
            CREATE TABLE IF NOT EXISTS orders(
                idem_key TEXT PRIMARY KEY,
                slot TEXT NOT NULL, world_id TEXT NOT NULL, branch_id TEXT NOT NULL,
                event_id TEXT NOT NULL, scene_id TEXT NOT NULL, revision INTEGER NOT NULL,
                generation INTEGER NOT NULL, target_json TEXT NOT NULL, body_raw TEXT NOT NULL,
                job_id TEXT, release TEXT, state TEXT NOT NULL, disposition TEXT NOT NULL,
                adoption TEXT NOT NULL DEFAULT 'pending',
                image_path TEXT, sha256 TEXT, submit_ms INTEGER, ready_ms INTEGER,
                last_error TEXT, submit_count INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL, updated_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS timeline(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                at REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
            """)
            if not db.execute("SELECT 1 FROM world_state WHERE id=1").fetchone():
                db.execute(
                    "INSERT INTO world_state VALUES(1,'demo','main','evt-02','library-aisle',3,'slot-main',1,0,NULL,NULL)"
                )

    def _log(self, db, kind: str, detail: dict) -> None:
        db.execute("INSERT INTO timeline(at,kind,detail) VALUES(?,?,?)", (time.time(), kind, json.dumps(detail, ensure_ascii=False)))

    def _run_render_cli(self, args: list[str], stdin_bytes: bytes | None = None) -> tuple[int, dict]:
        env = dict(os.environ)
        env["ATELIER_V2_HOME"] = str(self.atelier_home)
        py = str(PYTHON) if PYTHON.is_file() else sys.executable
        proc = subprocess.run(
            [py, "-I", "-B", "-X", "utf8", str(RENDER_PY), *args, "--json"],
            input=stdin_bytes, capture_output=True, env=env, timeout=45,
        )
        line = proc.stdout.decode("utf-8", errors="replace").strip().splitlines()
        obj = json.loads(line[-1]) if line else {"ok": False, "code": "empty"}
        return proc.returncode, obj

    def capabilities(self) -> dict:
        if self.use_cli:
            rc, obj = self._run_render_cli(["--capabilities", "--timeout", "5"])
            if rc != 0 or not obj.get("ok"):
                raise RuntimeError(obj.get("error", f"capabilities failed ({rc})"))
            return obj["capabilities"]
        st, _, data = _public_request(self.atelier_home, "GET", "/v1/capabilities", timeout=5.0)
        obj = json.loads(data.decode("utf-8"))
        if st != 200:
            raise RuntimeError(f"HTTP {st}: {obj.get('code')} {obj.get('error')}")
        return obj

    def submit_scene(
        self,
        scene_template: dict,
        *,
        slot: str = "slot-main",
        idem_key: str | None = None,
        simulate_lost_receipt: bool = False,
        timeout: float = 8.0,
    ) -> dict:
        caps = self.capabilities()
        if caps.get("protocol") != "atelier.render/1" or SCENE_SCHEMA not in caps.get("schemas", []):
            raise RuntimeError("Atelier release does not support lca.scene/1 — refusing silent fallback")
        target = caps["target"]
        if target["mode"] != "local" and not self.allow_external_lab:
            raise RuntimeError("Target mode is external — blocked by Mock LCA default local-only guard")
        key = idem_key if idem_key is not None else secrets.token_hex(16)
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", key):
            raise ValueError("Invalid idempotency key")

        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            gen = ws["generation"] + 1
            sc = dict(scene_template["scene"])
            db.execute(
                "UPDATE world_state SET world_id=?,branch_id=?,event_id=?,scene_id=?,revision=?,slot=?,generation=?,current_image=NULL,current_order=NULL WHERE id=1",
                (sc["world_id"], sc["branch_id"], sc["event_id"], sc["id"], sc["revision"], slot, gen),
            )
            db.execute("UPDATE orders SET disposition='archived_late' WHERE disposition='current_candidate'")
            body = {
                "schema": SCENE_SCHEMA,
                "workflow": "lca-scene",
                "target": target,
                "request": scene_template["request"],
                "scene": sc,
                "camera": scene_template["camera"],
                "characters": scene_template["characters"],
            }
            body_raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            now = time.time()
            # Persist intent BEFORE network submit (§4.2)
            db.execute(
                "INSERT INTO orders(idem_key,slot,world_id,branch_id,event_id,scene_id,revision,generation,"
                "target_json,body_raw,state,disposition,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, slot, sc["world_id"], sc["branch_id"], sc["event_id"], sc["id"], sc["revision"], gen,
                 json.dumps(target, separators=(",", ":")), body_raw, "submitting", "pending", now, now),
            )
            self._log(db, "intent_persisted", {"key": key, "event": sc["event_id"], "rev": sc["revision"], "slot": slot})

        t0 = time.monotonic()
        raw_bytes = body_raw.encode("utf-8")
        http_status = 0
        try:
            if self.use_cli:
                rc, resp = self._run_render_cli(["--body-stdin", "--key", key, "--submit-only", "--timeout", str(int(timeout))], raw_bytes)
                http_status = resp.get("http", 0)
                job = resp.get("job") or resp
                if rc and http_status in (200, 202):
                    raise RuntimeError("CLI rejected receipt")
            else:
                http_status, _, data = _public_request(
                    self.atelier_home, "POST", "/v1/renders", body=raw_bytes, idem_key=key, timeout=timeout
                )
                job = json.loads(data.decode("utf-8"))
            if http_status in (200, 202):
                _check_receipt(job, target)
            elif not 400 <= http_status < 500 or not isinstance(job, dict):
                raise RuntimeError("No definitive receipt")
        except (OSError, ValueError, RuntimeError, http.client.HTTPException, subprocess.SubprocessError):
            with self._conn() as db:
                db.execute("UPDATE orders SET state='receipt_lost', submit_count=1, updated_at=? "
                           "WHERE idem_key=? AND job_id IS NULL", (time.time(), key))
                self._log(db, "receipt_unconfirmed", {"key": key, "server_http": http_status})
            return {"ok": False, "key": key, "receipt_lost": True, "code": "lookup_required", "http": http_status}
        elapsed_ms = round((time.monotonic() - t0) * 1000)

        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM orders WHERE idem_key=?", (key,)).fetchone()
            if existing["job_id"]:
                _check_receipt(job, target, existing["job_id"])
                return {"ok": True, "key": key, "id": existing["job_id"], "state": existing["state"],
                        "release": existing["release"], "http": http_status, "submit_ms": elapsed_ms}
            if simulate_lost_receipt:
                # Client crashes / loses receipt right after server accepted — job_id stays NULL!
                db.execute(
                    "UPDATE orders SET state='receipt_lost', submit_ms=?, submit_count=submit_count+1, updated_at=? WHERE idem_key=?",
                    (elapsed_ms, time.time(), key),
                )
                self._log(db, "receipt_lost_simulated", {"key": key, "server_http": http_status, "submit_ms": elapsed_ms})
                return {"ok": True, "key": key, "receipt_lost": True, "submit_ms": elapsed_ms, "server_http": http_status}
            if http_status not in (200, 202):
                err = f"HTTP {http_status}: {job.get('code')} {job.get('error')}"
                db.execute("UPDATE orders SET state='submit_rejected', last_error=?, updated_at=? WHERE idem_key=?",
                           (err, time.time(), key))
                return {"ok": False, "key": key, "http": http_status, "error": err, "code": job.get("code")}
            db.execute(
                "UPDATE orders SET job_id=?, release=?, state=?, submit_ms=?, submit_count=submit_count+1, updated_at=? WHERE idem_key=?",
                (job["id"], job["release"], job["state"], elapsed_ms, time.time(), key),
            )
            self._log(db, "submitted", {"key": key, "job_id": job["id"], "http": http_status, "submit_ms": elapsed_ms})
        return {"ok": True, "key": key, "id": job["id"], "release": job["release"], "state": job["state"],
                "http": http_status, "submit_ms": elapsed_ms}

    def lookup_lost(self, idem_key: str) -> dict:
        """Read-only lookup for an order whose receipt was lost. NEVER submits a new order."""
        with self._conn() as db:
            row = db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone()
            if not row:
                raise RuntimeError("Unknown idem_key in local queue")
            raw_bytes = row["body_raw"].encode("utf-8")
            orig_target = json.loads(row["target_json"])

        if self.use_cli:
            rc, resp = self._run_render_cli(["--lookup", "--body-stdin", "--key", idem_key, "--timeout", "5"], raw_bytes)
            if rc != 0:
                return {"ok": False, "code": resp.get("cause") or resp.get("code"), "http": resp.get("http")}
            job = resp.get("job") or resp
            http_status = resp.get("http", 200)
        else:
            http_status, _, data = _public_request(
                self.atelier_home, "POST", "/v1/renders/lookup", body=raw_bytes, idem_key=idem_key, timeout=5.0
            )
            job = json.loads(data.decode("utf-8"))
        if http_status != 200:
            return {"ok": False, "http": http_status, "code": job.get("code"), "error": job.get("error")}
        _check_receipt(job, orig_target, row["job_id"])
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT job_id FROM orders WHERE idem_key=?", (idem_key,)).fetchone()
            _check_receipt(job, orig_target, current["job_id"])
            if not current["job_id"]:
                db.execute(
                    "UPDATE orders SET job_id=?, release=?, state=?, updated_at=? WHERE idem_key=?",
                    (job["id"], job["release"], job["state"], time.time(), idem_key),
                )
            self._log(db, "recovered_via_lookup", {"key": idem_key, "job_id": job["id"], "state": job["state"]})
        return {"ok": True, "key": idem_key, "id": job["id"], "state": job["state"], "target": job["target"]}

    def advance_world(self, *, revision: int | None = None, branch_id: str | None = None,
                      event_id: str | None = None, note: str = "") -> dict:
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            new_rev = revision if revision is not None else ws["revision"] + 1
            new_br = branch_id or ws["branch_id"]
            new_ev = event_id or ws["event_id"]
            new_gen = ws["generation"] + 1
            db.execute("UPDATE orders SET disposition='archived_late' WHERE disposition='current_candidate'")
            db.execute(
                "UPDATE world_state SET branch_id=?, event_id=?, revision=?, generation=?, current_image=NULL, current_order=NULL WHERE id=1",
                (new_br, new_ev, new_rev, new_gen),
            )
            self._log(db, "world_advanced", {"branch": new_br, "event": new_ev, "revision": new_rev, "gen": new_gen, "note": note})
            return dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())

    def record_unrelated_event(self, title: str) -> dict:
        with self._conn() as db:
            self._log(db, "unrelated_event", {"title": title})
            return {"ok": True, "title": title}

    def poll_and_claim(self, idem_key: str) -> dict:
        with self._conn() as db:
            order = dict(db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone())
        if not order["job_id"]:
            return self.lookup_lost(idem_key)

        orig_target = json.loads(order["target_json"])
        st, _, data = _public_request(self.atelier_home, "GET", f"/v1/renders/{order['job_id']}", timeout=8.0)
        job = json.loads(data.decode("utf-8"))
        if st != 200:
            return {"ok": False, "http": st, "code": job.get("code")}
        # Strict correlation checks (§5)
        _check_receipt(job, orig_target, order["job_id"])
        if job["release"] != order["release"] or (order["sha256"] and job.get("sha256") != order["sha256"]):
            raise RuntimeError("Job receipt correlation mismatch!")

        if job["state"] in ("queued", "running"):
            with self._conn() as db:
                db.execute("UPDATE orders SET state=?, updated_at=? WHERE idem_key=? AND state IN ('queued','running')",
                           (job["state"], time.time(), idem_key))
            return {"ok": True, "state": job["state"], "ready": False}

        if job["state"] != "delivered":
            with self._conn() as db:
                db.execute("UPDATE orders SET state=?, disposition=?, last_error=?, updated_at=? WHERE idem_key=?",
                           (job["state"], job["state"], job.get("error", ""), time.time(), idem_key))
                self._log(db, "terminal_no_image", {"key": idem_key, "state": job["state"], "code": job.get("code")})
            return {"ok": True, "state": job["state"], "ready": False, "disposition": job["state"]}

        # Claim image via GET /v1/renders/{id}/image (never submits a new order!)
        ist, imime, raw = _public_request(
            self.atelier_home, "GET", f"/v1/renders/{order['job_id']}/image", timeout=30.0, expect_image=True
        )
        if ist != 200 or imime != "image/png":
            return {"ok": False, "http": ist, "code": "image_unavailable"}
        verified_img = _verify_png_strict(job, raw)
        out_path = self.cache_dir / f"{verified_img['sha256']}.png"
        if not out_path.is_file() or out_path.read_bytes() != raw:
            tmp = self.cache_dir / f".{secrets.token_hex(8)}.part"
            tmp.write_bytes(raw)
            os.replace(tmp, out_path)

        # Re-compare against LIVE world state AFTER download & BEFORE display (§4.6)
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            order = dict(db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone())
            if order["job_id"] != job["id"] or (order["sha256"] and order["sha256"] != verified_img["sha256"]):
                raise RuntimeError("Changed job or delivery hash")
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            still_current = (
                ws["world_id"] == order["world_id"]
                and ws["branch_id"] == order["branch_id"]
                and ws["event_id"] == order["event_id"]
                and ws["scene_id"] == order["scene_id"]
                and ws["revision"] == order["revision"]
                and ws["slot"] == order["slot"]
                and ws["generation"] == order["generation"]
            )
            disposition = "current_candidate" if still_current else "archived_late"
            ready_ms = order["ready_ms"] if order["ready_ms"] is not None else round((time.time() - order["created_at"]) * 1000)
            db.execute(
                "UPDATE orders SET state='delivered', disposition=?, image_path=?, sha256=?, ready_ms=?, updated_at=? WHERE idem_key=?",
                (disposition, str(out_path), verified_img["sha256"], ready_ms, time.time(), idem_key),
            )
            if still_current:
                db.execute("UPDATE world_state SET current_image=?, current_order=? WHERE id=1",
                           (str(out_path), idem_key))
            self._log(db, "claimed", {
                "key": idem_key, "job_id": order["job_id"], "disposition": disposition,
                "order_rev": order["revision"], "world_rev": ws["revision"],
                "sha256": verified_img["sha256"], "ready_ms": ready_ms,
            })
        return {
            "ok": True, "state": "delivered", "ready": True, "disposition": disposition,
            "path": str(out_path), "sha256": verified_img["sha256"],
            "width": verified_img["width"], "height": verified_img["height"],
            "adoption": order["adoption"],
        }

    def set_adoption(self, idem_key: str, adoption: str) -> dict:
        if adoption not in ("adopted", "rejected", "pending"):
            raise ValueError("Invalid adoption state")
        with self._conn() as db:
            db.execute("UPDATE orders SET adoption=?, updated_at=? WHERE idem_key=?", (adoption, time.time(), idem_key))
            self._log(db, "adoption_updated", {"key": idem_key, "adoption": adoption})
        return {"ok": True, "key": idem_key, "adoption": adoption}

    def snapshot(self) -> dict:
        with self._conn() as db:
            db.execute("BEGIN")
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            orders = [dict(r) for r in db.execute("SELECT * FROM orders ORDER BY created_at DESC")]
            events = [dict(r) for r in db.execute("SELECT * FROM timeline ORDER BY seq DESC LIMIT 50")]
        for e in events:
            e["detail"] = json.loads(e["detail"])
        return {"world": ws, "orders": orders, "timeline": events, "atelierHome": str(self.atelier_home)}


# ----------------------------------------------------------------------
# Local Double-Clickable Web Console (zero CDN, offline loopback only)
# ----------------------------------------------------------------------

CONSOLE_HTML = """<!doctype html><html lang="zh-Hans"><head><meta charset="utf-8"><title>Mock LCA 独立模拟调用方</title>
<style>
:root{--bg:#0d0e11;--card:#191c24;--stroke:#2e3342;--ink:#eef1f7;--muted:#8e95a8;--cta:#f4b35a;--ok:#6ee7b7;--cyan:#58c7f3}
body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.5 "Segoe UI","Microsoft YaHei UI",sans-serif;padding:18px}
.wrap{max-width:1080px;margin:0 auto;display:grid;gap:14px}
.card{background:var(--card);border:1px solid var(--stroke);border-radius:11px;padding:14px 16px}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button{cursor:pointer;border:1px solid var(--stroke);background:#242834;color:var(--ink);padding:6px 12px;border-radius:8px;font:inherit}
button.cta{background:var(--cta);color:#181208;border-color:var(--cta);font-weight:600}
.tag{display:inline-block;padding:2px 8px;border-radius:6px;background:#101218;border:1px solid var(--stroke);font-size:12px}
.tag.ok{color:var(--ok)} .tag.cyan{color:var(--cyan)}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--stroke)}
img.art{max-width:340px;border-radius:8px;border:1px solid var(--stroke)}
</style></head><body><div class="wrap">
<div class="card"><div class="row" style="justify-content:space-between">
<div><strong>Mock LCA · 独立模拟调用方 (RC1)</strong><br><small style="color:var(--muted)">独立进程 · 仅通过公开接口访问画室 · 默认仅允许 local 目标</small></div>
<div class="row"><button onclick="api('/sim/caps')">检查能力</button><button class="cta" onclick="sub('aisle')">提交：第一人称·书架间</button><button onclick="sub('duo')">提交：第三人称·双人</button><button onclick="sub('empty')">提交：空镜</button><button onclick="api('/sim/advance')">推进世界修订 (+1)</button><button onclick="refresh()">刷新</button></div>
</div><div id="msg" style="margin-top:8px;color:var(--cyan)"></div></div>
<div class="card"><strong>当前世界状态</strong><div id="world" style="margin-top:8px"></div></div>
<div class="card"><strong>持久化订单队列（关重开仍保留）</strong><div id="orders" style="margin-top:8px"></div></div>
</div><script>
async function api(p,b){const r=await fetch(p,{method:b?'POST':'GET',headers:b?{'Content-Type':'application/json'}:{},body:b?JSON.stringify(b):undefined});const j=await r.json();document.getElementById('msg').textContent=JSON.stringify(j);refresh();return j;}
function sub(k){api('/sim/submit',{event:k});}
async function refresh(){
  const s=await (await fetch('/sim/state')).json();
  const w=s.world;
  document.getElementById('world').innerHTML=`<span class="tag cyan">${w.world_id}/${w.branch_id}</span> <span class="tag">${w.event_id} · ${w.scene_id} · rev ${w.revision}</span> <span class="tag">gen ${w.generation}</span>`+(w.current_image?`<div style="margin-top:10px"><img class="art" src="/sim/img/${w.current_order}"></div>`:'<p style="color:var(--muted)">当前槽位尚无匹配候选图</p>');
  document.getElementById('orders').innerHTML='<table><tr><th>键</th><th>事件/修订</th><th>状态</th><th>归属</th><th>操作</th></tr>'+s.orders.map(o=>`<tr><td><code>${o.idem_key.slice(0,10)}</code></td><td>${o.event_id} r${o.revision}</td><td>${o.state}</td><td><span class="tag ${o.disposition==='current_candidate'?'ok':''}">${o.disposition}</span></td><td><button onclick="api('/sim/poll',{key:'${o.idem_key}'})">查/领图</button>${o.state==='receipt_lost'?`<button onclick="api('/sim/lookup',{key:'${o.idem_key}'})">只读找原单</button>`:''}</td></tr>`).join('')+'</table>';
}
refresh();setInterval(refresh,3000);
</script></body></html>"""


def serve_console(sim: MockLCA, port: int) -> None:
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, code, payload, mime="application/json; charset=utf-8"):
            raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            try:
                if self.path == "/":
                    return self._send(200, CONSOLE_HTML.encode("utf-8"), "text/html; charset=utf-8")
                if self.path == "/sim/state":
                    return self._send(200, sim.snapshot())
                if self.path == "/sim/caps":
                    return self._send(200, sim.capabilities())
                if self.path == "/sim/advance":
                    return self._send(200, sim.advance_world(note="manual_console"))
                if self.path.startswith("/sim/img/"):
                    key = self.path.split("/")[-1]
                    st = sim.snapshot()
                    o = next((x for x in st["orders"] if x["idem_key"] == key and x["image_path"]), None)
                    if not o:
                        return self._send(404, {"error": "not found"})
                    if not re.fullmatch("[0-9a-f]{64}", o["sha256"] or ""):
                        raise RuntimeError("Invalid cached image hash")
                    raw = (sim.cache_dir / (o["sha256"] + ".png")).read_bytes()
                    if hashlib.sha256(raw).hexdigest() != o["sha256"]:
                        raise RuntimeError("Cached image corrupt: claim original order again")
                    return self._send(200, raw, "image/png")
                self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(409, {"ok": False, "error": str(exc)})
        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
                if self.path == "/sim/submit":
                    ev = SAMPLE_EVENTS[body.get("event", "aisle")]
                    return self._send(200, sim.submit_scene(ev))
                if self.path == "/sim/poll":
                    return self._send(200, sim.poll_and_claim(body["key"]))
                if self.path == "/sim/lookup":
                    return self._send(200, sim.lookup_lost(body["key"]))
                self._send(404, {"error": "not found"})
            except Exception as exc:
                self._send(409, {"ok": False, "error": str(exc)})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"Mock LCA Console running at http://127.0.0.1:{srv.server_port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="独立模拟 LCA 调用方 (M3.0 RC1)")
    p.add_argument("--state", type=Path, default=ROOT / "data" / "mock-lca", help="模拟器独立持久队列目录")
    p.add_argument("--atelier-home", type=Path, default=Path(os.getenv("ATELIER_V2_HOME", ROOT / "data" / "atelier-v2")))
    p.add_argument("--allow-external-lab", action="store_true", help="仅隔离回环测试时允许 external 目标")
    p.add_argument("--use-cli", action="store_true", help="通过 render.py 子进程调用")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("capabilities")
    s_sub = sub.add_parser("submit")
    s_sub.add_argument("--event", choices=tuple(SAMPLE_EVENTS), default="aisle")
    s_sub.add_argument("--scene-file", type=Path)
    s_sub.add_argument("--key")
    s_sub.add_argument("--slot", default="slot-main")
    s_sub.add_argument("--lost-receipt", action="store_true")
    s_adv = sub.add_parser("advance")
    s_adv.add_argument("--revision", type=int)
    s_adv.add_argument("--branch")
    s_adv.add_argument("--event")
    s_adv.add_argument("--note", default="")
    s_unrel = sub.add_parser("unrelated")
    s_unrel.add_argument("title")
    s_lk = sub.add_parser("lookup")
    s_lk.add_argument("--key", required=True)
    s_pl = sub.add_parser("poll")
    s_pl.add_argument("--key", required=True)
    sub.add_parser("state")
    s_srv = sub.add_parser("serve")
    s_srv.add_argument("--port", type=int, default=19049)

    args = p.parse_args(argv)
    sim = MockLCA(args.state, args.atelier_home, allow_external_lab=args.allow_external_lab, use_cli=args.use_cli)
    if args.cmd == "serve":
        serve_console(sim, args.port)
        return 0
    if args.cmd == "capabilities":
        out = sim.capabilities()
    elif args.cmd == "submit":
        ev = json.loads(args.scene_file.read_text("utf-8")) if args.scene_file else SAMPLE_EVENTS[args.event]
        out = sim.submit_scene(ev, slot=args.slot, idem_key=args.key, simulate_lost_receipt=args.lost_receipt)
    elif args.cmd == "advance":
        out = sim.advance_world(revision=args.revision, branch_id=args.branch, event_id=args.event, note=args.note)
    elif args.cmd == "unrelated":
        out = sim.record_unrelated_event(args.title)
    elif args.cmd == "lookup":
        out = sim.lookup_lost(args.key)
    elif args.cmd == "poll":
        out = sim.poll_and_claim(args.key)
    else:
        out = sim.snapshot()
    print(json.dumps(out, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
