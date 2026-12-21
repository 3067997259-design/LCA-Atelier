"""Independent Mock LCA Caller (P07 RC1).

Zero imports from atelier2. Talks ONLY through Atelier's public loopback API
via EITHER:
  - Full 5-operation render.py subprocess path (--use-cli: capabilities/submit/lookup/status/image)
  - Direct §6 HTTP handshake + HMAC-SHA256 path (default HTTP mode)

Maintains its own persistent SQLite queue, per-slot world progression state,
and transport path audit log. Enforces default local-only guard and strict
same-origin + CSRF protection on its local web console (port 19249).
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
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
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
RENDER_PY = Path(__file__).resolve().parent / "render.py"
SCENE_SCHEMA = "lca.scene/1"
EDITION_FILE = "edition.p07"
EDITION_MARK = b"atelier-p07-v1\n"
MAX_PNG = 16 * 1024 * 1024
MAX_SIDE = 3200
LEGACY_PORTS = (18740, 18840, 18940, 18950, 19040, 19140, 19149)
FOREIGN = ("edition.m24", "edition.m25", "edition.m26", "edition.m31")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
MAX_BODY = 512 * 1024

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
# Path Isolation & Independent §6 Public HTTP Client (Zero atelier2 imports!)
# ----------------------------------------------------------------------

def _check_plain_path(path: Path) -> Path:
    for entry in [*reversed(path.parents), path]:
        try:
            info = entry.lstat()
            if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                    (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
                raise RuntimeError(f"Refused symlink or junction: {entry}")
        except FileNotFoundError:
            break
    return path


def _is_legacy_home(path: Path) -> bool:
    return path.is_relative_to(ROOT.parent / "data") or any(path.is_relative_to(ROOT.parent / name)
                         for name in ("v2", "v2-m2", "v2-m24", "v2-m25", "v2-m26", "v2-m31"))


def _nested_space(path):
    marks = (*FOREIGN,"atelier.sqlite", "mock_lca.sqlite", "edition.mock07", EDITION_FILE)
    return (path.is_relative_to(ROOT / ".local") or path.is_relative_to(Path(__file__).resolve().parent)
            or path.name.casefold().startswith(".partial-") or
            any(any((p / k).exists() for k in marks) or
                ((p / "manifest.json").is_file() and (p / "atelier-v2").is_dir()) or
                p.name.casefold().startswith(".partial-") for p in path.parents))


class SceneInputError(ValueError):
    """A local refusal, before creating an intent or contacting the submit endpoint."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _read_scene_file(path: Path) -> dict:
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate")
        return obj

    def invalid(_value):
        raise ValueError("non-finite")

    try:
        path = path.absolute()
        if (not re.fullmatch(r"[A-Za-z]:", path.drive) or os.path.isreserved(path)
                or ".." in path.parts or _is_legacy_home(path) or not _check_plain_path(path).is_file()):
            raise ValueError("path")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise ValueError("length")
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except (OSError, ValueError, RuntimeError, RecursionError):
        raise SceneInputError("bad_json", "请选择本机普通文件，限 512 KiB、UTF-8 无 BOM、无重复键。") from None


def _valid_target(target):
    return (type(target) is dict and set(target) == {"workspace_id", "release", "epoch", "mode"}
            and type(target["workspace_id"]) is str and re.fullmatch("[0-9a-f]{32}", target["workspace_id"])
            and type(target["release"]) is str and re.fullmatch("V[1-9][0-9]{0,9}", target["release"])
            and type(target["epoch"]) is int and 1 <= target["epoch"] <= 2_147_483_647
            and target["mode"] in ("local", "external"))


def _validate_template(scene):
    # A four-field local template may omit the RC1 envelope. Never strip an
    # unsupported requirement or replace an explicitly asserted protocol/target.
    keys = {"request", "scene", "camera", "characters"}
    if type(scene) is not dict:
        raise SceneInputError("bad_scene", "需要场景对象。")
    if "format" in scene or scene.get("schema", SCENE_SCHEMA) != SCENE_SCHEMA:
        raise SceneInputError("unsupported_schema", "仅接受 lca.scene/1。离线快照和其他版本请留在本地。")
    if scene.keys() - keys - {"schema", "workflow", "target"}:
        raise SceneInputError("extra_field", "RC1 无法保留额外字段、物品实例或授权要求。请留在本地。")
    if scene.get("workflow", "lca-scene") != "lca-scene":
        raise SceneInputError("forbidden", "公开入口须为 lca-scene，未创建订单。")
    if "target" in scene and not _valid_target(scene["target"]):
        raise SceneInputError("bad_scene", "目标条件格式不完整，未创建订单。")
    if not keys <= scene.keys():
        raise SceneInputError("bad_scene", "需要 request、scene、camera、characters 四项。")
    info, cam, chars = scene["scene"], scene["camera"], scene["characters"]
    required = {"world_id", "branch_id", "event_id", "id", "revision"}
    if (type(info) is not dict or not required <= info.keys()
            or info.keys() - required - {"time", "encounter", "place"}
            or type(cam) is not dict or cam.keys() - {"perspective", "observer"}
            or type(chars) is not list or len(chars) > 8
            or any(type(c) is not dict or c.keys() - {"id", "visible", "action", "outfit"} for c in chars)):
        raise SceneInputError("bad_scene", "场景、镜头或人物含无法保留的字段。请核对 RC1。")

    def valid_id(value):
        return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", value)

    def text(value, limit, multiline=False):
        return (type(value) is str and value.strip() and len(value) <= limit
                and (value.count("\n") <= 127 if multiline else "\n" not in value)
                and not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]", value))

    if not text(scene["request"], 8192, True):
        raise SceneInputError("bad_text", "请核对请求文字及行数，未创建订单。")
    if (not all(valid_id(info[k]) for k in ("world_id", "branch_id", "event_id", "id"))
            or type(info["revision"]) is not int or not 1 <= info["revision"] <= 2_147_483_647
            or "place" in info and not valid_id(info["place"])
            or "time" in info and not text(info["time"], 64)
            or "encounter" in info and (type(info["encounter"]) is not int or not 1 <= info["encounter"] <= 9999)):
        raise SceneInputError("bad_scene", "请核对场景标识、修订号与时点，未创建订单。")
    visible = {}
    for c in chars:
        if (not valid_id(c.get("id")) or c["id"] in visible or type(c.get("visible")) is not bool
                or "action" in c and not text(c["action"], 240)
                or "outfit" in c and not valid_id(c["outfit"])):
            raise SceneInputError("bad_scene", "请核对人物身份、可见性与服装，未创建订单。")
        visible[c["id"]] = c["visible"]
    first = cam.get("perspective") == "first_person"
    if ((first and (not valid_id(cam.get("observer")) or visible.get(cam["observer"]) is not False))
            or (not first and (cam.get("perspective") != "third_person" or "observer" in cam))):
        raise SceneInputError("bad_scene", "第一人称观察者须登记且不入镜，第三人称不带观察者。")


def _unseal_render_token(home: Path, *, with_instance=False):
    _check_plain_path(home)
    if (_is_legacy_home(home) or _nested_space(home.resolve()) or _is_legacy_home(home.resolve())
            or any((home / k).exists() for k in (*FOREIGN,"edition.mock07","mock_lca.sqlite"))):
        raise RuntimeError(f"Refused legacy Atelier workspace: {home}")
    if not home.is_dir():
        raise RuntimeError(f"Workspace not found: {home}")
    marker = _check_plain_path(home / EDITION_FILE)
    if not marker.is_file() or marker.read_bytes() != EDITION_MARK:
        raise RuntimeError(f"Target workspace is not a valid Atelier P07 workspace ({EDITION_FILE} missing)")
    inst = json.loads(_check_plain_path(home / "instance.json").read_bytes().decode("utf-8"))
    port = inst["port"]
    if (type(port) is not int or not 1024 <= port <= 65535 or port in LEGACY_PORTS
            or type(inst.get("pid")) is not int or type(inst.get("instance")) is not str
            or not re.fullmatch(r"[0-9a-f]{32}",inst["instance"])):
        raise RuntimeError(f"Refused unsafe/legacy port: {port}")

    class Blob(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

    raw = _check_plain_path(home / "credentials" / "render.dpapi").read_bytes()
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
        return (port, tok, inst) if with_instance else (port, tok)
    finally:
        ct.memset(dst.data, 0, dst.size)
        free(dst.data)


def _public_request(home: Path, method: str, path: str, *, body: bytes | None = None,
                    idem_key: str | None = None, timeout: float = 8.0, expect_image: bool = False) -> tuple[int, str, bytes]:
    port, token, inst = _unseal_render_token(home, with_instance=True)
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
        if (h_obj.get("service")!="atelier-v2" or any(h_obj.get(k)!=inst[k] for k in ("pid","instance"))
                or not hmac.compare_digest(str(h_obj.get("proof", "")), expected)):
            raise RuntimeError("Proof mismatch — refusing to send render token")

        headers: dict[str, bytes | str] = {"Authorization": b"Bearer " + token, "Connection": "close"}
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
    state = job.get("state") if isinstance(job, dict) else None
    if (not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{32}", rid)
            or (expected_id is not None and rid != expected_id)
            or job.get("schema") != SCENE_SCHEMA or job.get("target") != target
            or job.get("release") != target["release"] or job.get("can_retry") is not False
            or job.get("status_url") != f"/v1/renders/{rid}"
            or job.get("image_url") != f"/v1/renders/{rid}/image"
            or state not in ("queued", "running", "delivered", "failed", "unknown", "rejected")
            or type(job.get("pending")) is not bool or job.get("pending") is not (state in ("queued", "running"))
            or type(job.get("ready")) is not bool or job.get("ready") is not (state == "delivered")
            or not isinstance(job.get("created"), str) or not job["created"]
            or not isinstance(job.get("updated"), str) or not job["updated"]):
        raise RuntimeError("Job receipt correlation mismatch")
    if "recordedState" in job and (job["recordedState"] != "delivered" or state != "failed"):
        raise RuntimeError("Job receipt invalid recordedState")
    if state == "delivered":
        w, h, nbytes, digest = job.get("width"), job.get("height"), job.get("bytes"), job.get("sha256")
        if not (type(w) is int and 1 <= w <= MAX_SIDE
                and type(h) is int and 1 <= h <= MAX_SIDE
                and type(nbytes) is int and 1 <= nbytes <= MAX_PNG
                and isinstance(digest, str) and SHA256_RE.fullmatch(digest)):
            raise RuntimeError("Delivered job receipt missing valid dimensions, bytes, or sha256")


def _verify_png_strict(job: dict, raw: bytes) -> dict:
    w, h, expected_bytes = job.get("width"), job.get("height"), job.get("bytes")
    sha_hex = hashlib.sha256(raw).hexdigest()
    if (type(w) is not int or type(h) is not int or not 0 < w <= MAX_SIDE or not 0 < h <= MAX_SIDE
            or type(expected_bytes) is not int or not 0 < expected_bytes <= MAX_PNG
            or len(raw) > MAX_PNG or len(raw) != expected_bytes or sha_hex != job.get("sha256")
            or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[8:16] != b"\x00\x00\x00\rIHDR"
            or raw[16:24] != struct.pack(">II", w, h)
            or raw[24:29] not in (b"\x08\x02\0\0\0", b"\x08\x06\0\0\0")):
        raise RuntimeError("PNG integrity check failed")
    pos, packed, ended = 8, bytearray(), False
    while pos + 12 <= len(raw):
        sz = int.from_bytes(raw[pos:pos + 4], "big")
        kind = raw[pos + 4:pos + 8]
        end = pos + 8 + sz
        if (end + 4 > len(raw)
                or zlib.crc32(raw[pos + 4:end]) != int.from_bytes(raw[end:end + 4], "big")
                or (kind == b"IHDR" and pos != 8)
                or kind in (b"acTL", b"fcTL", b"fdAT")
                or not re.fullmatch(rb"[A-Za-z]{4}", kind)
                or (kind[0] < 97 and kind not in (b"IHDR", b"IDAT", b"IEND"))):
            raise RuntimeError("PNG chunk structure or CRC mismatch")
        if kind == b"IDAT":
            if ended:
                raise RuntimeError("Non-contiguous IDAT chunk")
            packed.extend(raw[pos + 8:end])
        elif packed:
            ended = True
        if kind == b"IEND":
            if sz != 0 or end + 4 != len(raw):
                raise RuntimeError("PNG trailing bytes")
            break
        pos = end + 4
    else:
        raise RuntimeError("PNG missing IEND")
    stride = 1 + w * (3 if raw[25] == 2 else 4)
    dec = zlib.decompressobj()
    try:
        px = dec.decompress(packed, h * stride + 1)
    except zlib.error:
        raise RuntimeError("PNG zlib stream corrupt") from None
    if len(px) != h * stride or not dec.eof or dec.unused_data or max(px[::stride]) > 4:
        raise RuntimeError("PNG pixel stream invalid")
    return {"width": w, "height": h, "bytes": len(raw), "sha256": sha_hex}


# ----------------------------------------------------------------------
# Persistent Independent Mock LCA Store (Multi-Slot + Full CLI/HTTP Audit)
# ----------------------------------------------------------------------

class MockLCA:
    def __init__(self, state_dir: Path, atelier_home: Path, *, allow_external_lab: bool = False, use_cli: bool = False):
        for path in (state_dir, atelier_home):
            if (not path.is_absolute() or path.drive.startswith("\\") or ".." in path.parts or
                    len(path.parts) < 3 or os.path.isreserved(path) or _is_legacy_home(path)):
                raise RuntimeError("模拟器仅接受本机独立的绝对路径。")
        _check_plain_path(state_dir)
        _check_plain_path(atelier_home)
        src, dest = atelier_home.resolve(), state_dir.resolve()
        if (_is_legacy_home(src) or _is_legacy_home(dest) or _nested_space(src) or _nested_space(dest)
                or dest.is_relative_to(src) or src.is_relative_to(dest)
                or any((state_dir/k).exists() for k in (*FOREIGN, EDITION_FILE,"atelier.sqlite"))
                or any((atelier_home / k).exists() for k in (*FOREIGN, "edition.mock07","mock_lca.sqlite"))):
            raise RuntimeError("请将模拟器队列与新旧画室工作区分开。")
        if atelier_home.exists() and any(atelier_home.iterdir()):
            edition = _check_plain_path(atelier_home / EDITION_FILE)
            if not edition.is_file() or edition.read_bytes() != EDITION_MARK:
                raise RuntimeError("请选择配套 P07 画室的工作区。")
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        marker = _check_plain_path(state_dir / "edition.mock07")
        if marker.exists():
            if marker.read_bytes() != b"atelier-mock-p07\n":
                raise RuntimeError("模拟器队列版本不匹配。")
        elif any(state_dir.iterdir()):
            raise RuntimeError("请为模拟器选择新的空目录。")
        else:
            with marker.open("xb") as stream:
                stream.write(b"atelier-mock-p07\n")
        self.cache_dir = _check_plain_path(self.state_dir / "cache")
        self.cache_dir.mkdir(exist_ok=True)
        self.atelier_home = atelier_home
        self.allow_external_lab = allow_external_lab
        self.use_cli = use_cli
        self.db_path = _check_plain_path(self.state_dir / "mock_lca.sqlite")
        for suffix in ("-wal", "-shm", "-journal"):
            _check_plain_path(self.state_dir / (self.db_path.name + suffix))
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
            CREATE TABLE IF NOT EXISTS slots(
                slot TEXT PRIMARY KEY,
                world_id TEXT NOT NULL, branch_id TEXT NOT NULL, event_id TEXT NOT NULL,
                scene_id TEXT NOT NULL, revision INTEGER NOT NULL, generation INTEGER NOT NULL,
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
            CREATE TABLE IF NOT EXISTS transport_log(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                at REAL NOT NULL, op TEXT NOT NULL, transport TEXT NOT NULL,
                idem_key TEXT, job_id TEXT, ok INTEGER NOT NULL);
            """)
            if not db.execute("SELECT 1 FROM world_state WHERE id=1").fetchone():
                db.execute(
                    "INSERT INTO world_state VALUES(1,'demo','main','evt-02','library-aisle',3,'slot-main',1,0,NULL,NULL)"
                )
            if not db.execute("SELECT 1 FROM slots WHERE slot='slot-main'").fetchone():
                ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
                db.execute(
                    "INSERT INTO slots VALUES(?,?,?,?,?,?,?,?,?)",
                    ("slot-main", ws["world_id"], ws["branch_id"], ws["event_id"], ws["scene_id"],
                     ws["revision"], ws["generation"], ws["current_image"], ws["current_order"]),
                )

    def _log(self, db, kind: str, detail: dict) -> None:
        db.execute("INSERT INTO timeline(at,kind,detail) VALUES(?,?,?)",
                   (time.time(), kind, json.dumps(detail, ensure_ascii=False)))

    def _record_transport(self, op: str, ok: bool, *, key: str | None = None, job_id: str | None = None) -> None:
        transport = "cli" if self.use_cli else "http"
        with self._conn() as db:
            db.execute(
                "INSERT INTO transport_log(at,op,transport,idem_key,job_id,ok) VALUES(?,?,?,?,?,?)",
                (time.time(), op, transport, key, job_id, 1 if ok else 0),
            )

    def _sync_main_world(self, db, slot: str) -> None:
        if slot != "slot-main":
            return
        sl = db.execute("SELECT * FROM slots WHERE slot='slot-main'").fetchone()
        if sl:
            db.execute(
                "UPDATE world_state SET world_id=?,branch_id=?,event_id=?,scene_id=?,revision=?,slot=?,generation=?,current_image=?,current_order=? WHERE id=1",
                (sl["world_id"], sl["branch_id"], sl["event_id"], sl["scene_id"], sl["revision"],
                 "slot-main", sl["generation"], sl["current_image"], sl["current_order"]),
            )

    def _run_render_cli(self, args: list[str], stdin_bytes: bytes | None = None, *, timeout: float = 45.0) -> tuple[int, dict]:
        env = dict(os.environ)
        env["ATELIER_V2_HOME"] = str(self.atelier_home)
        py = str(PYTHON) if PYTHON.is_file() else sys.executable
        proc = subprocess.run(
            [py, "-I", "-B", "-X", "utf8", str(RENDER_PY), *args, "--json"],
            input=stdin_bytes, capture_output=True, env=env, timeout=timeout, shell=False,
        )
        lines = [ln.strip() for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        obj = json.loads(lines[-1]) if lines else {"ok": False, "code": "empty"}
        return proc.returncode, obj

    def set_paused(self, paused: bool) -> dict:
        with self._conn() as db:
            db.execute("UPDATE world_state SET paused=? WHERE id=1", (1 if paused else 0,))
            self._log(db, "paused_changed", {"paused": bool(paused)})
        return {"ok": True, "paused": bool(paused)}

    def capabilities(self) -> dict:
        try:
            if self.use_cli:
                rc, obj = self._run_render_cli(["--capabilities", "--timeout", "5"])
                if rc != 0 or not obj.get("ok"):
                    raise RuntimeError(obj.get("error", f"capabilities failed ({rc})"))
                caps = obj["capabilities"]
            else:
                st, _, data = _public_request(self.atelier_home, "GET", "/v1/capabilities", timeout=5.0)
                caps = json.loads(data.decode("utf-8"))
                if st != 200:
                    raise RuntimeError(f"HTTP {st}: {caps.get('code')} {caps.get('error')}")
            self._record_transport("capabilities", True)
            return caps
        except Exception:
            self._record_transport("capabilities", False)
            raise

    def submit_scene(
        self,
        scene_template: dict,
        *,
        slot: str = "slot-main",
        idem_key: str | None = None,
        simulate_lost_receipt: bool = False,
        timeout: float = 8.0,
    ) -> dict:
        _validate_template(scene_template)
        with self._conn() as db:
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            if ws["paused"]:
                raise RuntimeError("Mock LCA submissions are paused; resume before submitting")
        caps = self.capabilities()
        if (type(caps) is not dict or caps.get("protocol") != "atelier.render/1"
                or caps.get("workflow") != "lca-scene" or type(caps.get("schemas")) is not list
                or SCENE_SCHEMA not in caps["schemas"] or not _valid_target(caps.get("target"))):
            raise SceneInputError("schema_unavailable", "当前入口不支持该场景格式或目标不完整。未创建订单。")
        target = caps["target"]
        if "target" in scene_template and scene_template["target"] != target:
            raise SceneInputError("target_changed", "指定工作区或发布目标已改变。未替换目标，未创建订单。")
        if target["mode"] != "local" and not self.allow_external_lab:
            raise RuntimeError("Target mode is external — blocked by Mock LCA default local-only guard")
        body = {"schema": SCENE_SCHEMA, "workflow": "lca-scene", "target": target, **scene_template}
        try:
            body_raw = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            raw_bytes = body_raw.encode("utf-8")
            if len(raw_bytes) > MAX_BODY:
                raise ValueError("oversize")
        except (ValueError, RecursionError):
            raise SceneInputError("bad_json", "请求 JSON 无效或超出 512 KiB，未创建订单。") from None
        key = idem_key if idem_key is not None else secrets.token_hex(16)
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", key):
            raise ValueError("Invalid idempotency key")

        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            sl_row = db.execute("SELECT * FROM slots WHERE slot=?", (slot,)).fetchone()
            gen = (sl_row["generation"] + 1) if sl_row else 1
            sc = dict(scene_template["scene"])
            db.execute(
                "INSERT INTO slots(slot,world_id,branch_id,event_id,scene_id,revision,generation,current_image,current_order) "
                "VALUES(?,?,?,?,?,?,?,NULL,NULL) "
                "ON CONFLICT(slot) DO UPDATE SET world_id=excluded.world_id,branch_id=excluded.branch_id,"
                "event_id=excluded.event_id,scene_id=excluded.scene_id,revision=excluded.revision,"
                "generation=excluded.generation,current_image=NULL,current_order=NULL",
                (slot, sc["world_id"], sc["branch_id"], sc["event_id"], sc["id"], sc["revision"], gen),
            )
            self._sync_main_world(db, slot)
            db.execute("UPDATE orders SET disposition='archived_late' WHERE slot=? AND disposition='current_candidate'", (slot,))
            now = time.time()
            # Persist intent BEFORE network submit
            db.execute(
                "INSERT INTO orders(idem_key,slot,world_id,branch_id,event_id,scene_id,revision,generation,"
                "target_json,body_raw,state,disposition,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, slot, sc["world_id"], sc["branch_id"], sc["event_id"], sc["id"], sc["revision"], gen,
                 json.dumps(target, separators=(",", ":")), body_raw, "submitting", "pending", now, now),
            )
            self._log(db, "intent_persisted", {
                "key": key, "event": sc["event_id"], "rev": sc["revision"], "slot": slot,
                "gen": gen, "transport": "cli" if self.use_cli else "http",
            })

        t0 = time.monotonic()
        http_status = 0
        try:
            if self.use_cli:
                rc, resp = self._run_render_cli(
                    ["--body-stdin", "--key", key, "--submit-only", "--timeout", str(max(1, int(timeout)))],
                    raw_bytes, timeout=max(15.0, timeout + 10.0),
                )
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
            self._record_transport("submit", http_status in (200, 202), key=key,
                                   job_id=job.get("id") if http_status in (200, 202) else None)
        except (OSError, ValueError, RuntimeError, http.client.HTTPException, subprocess.SubprocessError):
            self._record_transport("submit", False, key=key)
            with self._conn() as db:
                db.execute("UPDATE orders SET state='receipt_lost', submit_count=1, updated_at=? "
                           "WHERE idem_key=? AND job_id IS NULL", (time.time(), key))
                self._log(db, "receipt_unconfirmed", {"key": key, "server_http": http_status,
                                                      "transport": "cli" if self.use_cli else "http"})
            return {"ok": False, "key": key, "receipt_lost": True, "code": "lookup_required",
                    "http": http_status, "transport": "cli" if self.use_cli else "http"}
        elapsed_ms = round((time.monotonic() - t0) * 1000)

        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM orders WHERE idem_key=?", (key,)).fetchone()
            if existing["job_id"]:
                _check_receipt(job, target, existing["job_id"])
                return {"ok": True, "key": key, "id": existing["job_id"], "state": existing["state"],
                        "release": existing["release"], "http": http_status, "submit_ms": elapsed_ms,
                        "transport": "cli" if self.use_cli else "http"}
            if simulate_lost_receipt:
                db.execute(
                    "UPDATE orders SET state='receipt_lost', submit_ms=?, submit_count=submit_count+1, updated_at=? WHERE idem_key=?",
                    (elapsed_ms, time.time(), key),
                )
                self._log(db, "receipt_lost_simulated", {"key": key, "server_http": http_status, "submit_ms": elapsed_ms})
                return {"ok": True, "key": key, "receipt_lost": True, "submit_ms": elapsed_ms,
                        "server_http": http_status, "transport": "cli" if self.use_cli else "http"}
            if http_status not in (200, 202):
                err = f"HTTP {http_status}: {job.get('code')} {job.get('error')}"
                db.execute("UPDATE orders SET state='submit_rejected', last_error=?, updated_at=? WHERE idem_key=?",
                           (err, time.time(), key))
                return {"ok": False, "key": key, "http": http_status, "error": err, "code": job.get("code"),
                        "transport": "cli" if self.use_cli else "http"}
            db.execute(
                "UPDATE orders SET job_id=?, release=?, state=?, submit_ms=?, submit_count=submit_count+1, updated_at=? WHERE idem_key=?",
                (job["id"], job["release"], job["state"], elapsed_ms, time.time(), key),
            )
            self._log(db, "submitted", {
                "key": key, "job_id": job["id"], "http": http_status, "submit_ms": elapsed_ms,
                "transport": "cli" if self.use_cli else "http",
            })
        return {"ok": True, "key": key, "id": job["id"], "release": job["release"], "state": job["state"],
                "http": http_status, "submit_ms": elapsed_ms, "transport": "cli" if self.use_cli else "http"}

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
            http_status = resp.get("http", 200 if rc == 0 else 0)
            job = resp.get("job")
            if rc != 0 and (rc != 5 or not isinstance(job, dict)):
                self._record_transport("lookup", False, key=idem_key)
                return {"ok": False, "code": resp.get("cause") or resp.get("code"), "http": resp.get("http"), "transport": "cli"}
        else:
            http_status, _, data = _public_request(
                self.atelier_home, "POST", "/v1/renders/lookup", body=raw_bytes, idem_key=idem_key, timeout=5.0
            )
            job = json.loads(data.decode("utf-8"))
        if http_status != 200:
            self._record_transport("lookup", False, key=idem_key)
            return {"ok": False, "http": http_status, "code": job.get("code"), "error": job.get("error"),
                    "transport": "cli" if self.use_cli else "http"}
        _check_receipt(job, orig_target, row["job_id"])
        self._record_transport("lookup", True, key=idem_key, job_id=job["id"])
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT job_id FROM orders WHERE idem_key=?", (idem_key,)).fetchone()
            _check_receipt(job, orig_target, current["job_id"])
            if not current["job_id"]:
                db.execute(
                    "UPDATE orders SET job_id=?, release=?, state=?, updated_at=? WHERE idem_key=?",
                    (job["id"], job["release"], job["state"], time.time(), idem_key),
                )
            self._log(db, "recovered_via_lookup", {
                "key": idem_key, "job_id": job["id"], "state": job["state"],
                "transport": "cli" if self.use_cli else "http",
            })
        return {"ok": True, "key": idem_key, "id": job["id"], "state": job["state"],
                "target": job["target"], "transport": "cli" if self.use_cli else "http"}

    def advance_world(self, *, revision: int | None = None, branch_id: str | None = None,
                      event_id: str | None = None, world_id: str | None = None,
                      scene_id: str | None = None, slot: str = "slot-main", note: str = "") -> dict:
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            sl_row = db.execute("SELECT * FROM slots WHERE slot=?", (slot,)).fetchone()
            ws = dict(sl_row) if sl_row else dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            new_w = world_id or ws["world_id"]
            new_br = branch_id or ws["branch_id"]
            new_ev = event_id or ws["event_id"]
            new_sc = scene_id or ws["scene_id"]
            new_rev = revision if revision is not None else ws["revision"] + 1
            new_gen = ws["generation"] + 1
            db.execute("UPDATE orders SET disposition='archived_late' WHERE slot=? AND disposition='current_candidate'", (slot,))
            db.execute(
                "INSERT INTO slots(slot,world_id,branch_id,event_id,scene_id,revision,generation,current_image,current_order) "
                "VALUES(?,?,?,?,?,?,?,NULL,NULL) "
                "ON CONFLICT(slot) DO UPDATE SET world_id=excluded.world_id,branch_id=excluded.branch_id,"
                "event_id=excluded.event_id,scene_id=excluded.scene_id,revision=excluded.revision,"
                "generation=excluded.generation,current_image=NULL,current_order=NULL",
                (slot, new_w, new_br, new_ev, new_sc, new_rev, new_gen),
            )
            self._sync_main_world(db, slot)
            self._log(db, "world_advanced", {
                "slot": slot, "world": new_w, "branch": new_br, "event": new_ev,
                "scene": new_sc, "revision": new_rev, "gen": new_gen, "note": note,
            })
            return dict(db.execute("SELECT * FROM slots WHERE slot=?", (slot,)).fetchone())

    def record_unrelated_event(self, title: str) -> dict:
        with self._conn() as db:
            self._log(db, "unrelated_event", {"title": title})
            return {"ok": True, "title": title}

    def _fetch_status(self, job_id: str, key: str) -> tuple[int, dict]:
        if self.use_cli:
            rc, resp = self._run_render_cli(["--status", job_id, "--timeout", "8"])
            job = resp.get("job")
            if isinstance(job, dict) and rc in (0, 5):
                self._record_transport("status", True, key=key, job_id=job_id)
                return int(resp.get("http", 200)), job
            self._record_transport("status", False, key=key, job_id=job_id)
            return int(resp.get("http", 0)), resp
        st, _, data = _public_request(self.atelier_home, "GET", f"/v1/renders/{job_id}", timeout=8.0)
        obj = json.loads(data.decode("utf-8"))
        self._record_transport("status", st == 200, key=key, job_id=job_id)
        return st, obj

    def _fetch_image(self, job_id: str, key: str) -> tuple[int, str, bytes]:
        if self.use_cli:
            tmp_out = self.cache_dir / f".cli-{secrets.token_hex(8)}.png"
            try:
                rc, resp = self._run_render_cli(["--id", job_id, "--out", str(tmp_out), "--timeout", "30"], timeout=45.0)
                if rc != 0 or not resp.get("ok") or not tmp_out.is_file():
                    self._record_transport("image", False, key=key, job_id=job_id)
                    return int(resp.get("http", 409)), "application/json", json.dumps(resp).encode("utf-8")
                raw = tmp_out.read_bytes()
                self._record_transport("image", True, key=key, job_id=job_id)
                return 200, "image/png", raw
            finally:
                tmp_out.unlink(missing_ok=True)
        ist, imime, raw = _public_request(
            self.atelier_home, "GET", f"/v1/renders/{job_id}/image", timeout=30.0, expect_image=True
        )
        self._record_transport("image", ist == 200 and imime == "image/png", key=key, job_id=job_id)
        return ist, imime, raw

    def poll_and_claim(self, idem_key: str) -> dict:
        with self._conn() as db:
            order = dict(db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone())
        if not order["job_id"]:
            return self.lookup_lost(idem_key)

        orig_target = json.loads(order["target_json"])
        st, job = self._fetch_status(order["job_id"], idem_key)
        if st != 200:
            return {"ok": False, "http": st, "code": job.get("code"), "transport": "cli" if self.use_cli else "http"}
        _check_receipt(job, orig_target, order["job_id"])
        if job["release"] != order["release"] or (order["sha256"] and job.get("sha256") != order["sha256"]):
            raise RuntimeError("Job receipt correlation mismatch!")

        if job["state"] in ("queued", "running"):
            with self._conn() as db:
                db.execute("UPDATE orders SET state=?, updated_at=? WHERE idem_key=? AND state IN ('queued','running','submitting','receipt_lost')",
                           (job["state"], time.time(), idem_key))
            return {"ok": True, "state": job["state"], "ready": False, "transport": "cli" if self.use_cli else "http"}

        if job["state"] != "delivered":
            with self._conn() as db:
                db.execute("UPDATE orders SET state=?, disposition=?, last_error=?, updated_at=? WHERE idem_key=?",
                           (job["state"], job["state"], job.get("error", ""), time.time(), idem_key))
                self._log(db, "terminal_no_image", {"key": idem_key, "state": job["state"], "code": job.get("code"),
                                                    "transport": "cli" if self.use_cli else "http"})
            return {"ok": True, "state": job["state"], "ready": False, "disposition": job["state"],
                    "transport": "cli" if self.use_cli else "http"}

        # Claim image via GET (or render.py --id --out in CLI mode) — NEVER submits a new order!
        ist, imime, raw = self._fetch_image(order["job_id"], idem_key)
        if ist != 200 or imime != "image/png":
            return {"ok": False, "http": ist, "code": "image_unavailable", "transport": "cli" if self.use_cli else "http"}
        verified_img = _verify_png_strict(job, raw)
        out_path = self.cache_dir / f"{verified_img['sha256']}.png"
        if not out_path.is_file() or out_path.read_bytes() != raw:
            tmp = self.cache_dir / f".{secrets.token_hex(8)}.part"
            tmp.write_bytes(raw)
            os.replace(tmp, out_path)

        # Re-compare against LIVE slot state AFTER download & BEFORE display!
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            order = dict(db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone())
            if order["job_id"] != job["id"] or (order["sha256"] and order["sha256"] != verified_img["sha256"]):
                raise RuntimeError("Changed job or delivery hash")
            sl_row = db.execute("SELECT * FROM slots WHERE slot=?", (order["slot"],)).fetchone()
            ws = dict(sl_row) if sl_row else dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            still_current = (
                ws["world_id"] == order["world_id"]
                and ws["branch_id"] == order["branch_id"]
                and ws["event_id"] == order["event_id"]
                and ws["scene_id"] == order["scene_id"]
                and ws["revision"] == order["revision"]
                and ws["generation"] == order["generation"]
            )
            # Author-rejected candidate MUST NEVER resurrect to current_candidate or pending on re-download!
            if order["adoption"] == "rejected":
                disposition = "rejected_by_author"
                promote_display = False
            else:
                disposition = "current_candidate" if still_current else "archived_late"
                promote_display = still_current
            ready_ms = order["ready_ms"] if order["ready_ms"] is not None else round((time.time() - order["created_at"]) * 1000)
            db.execute(
                "UPDATE orders SET state='delivered', disposition=?, image_path=?, sha256=?, ready_ms=?, updated_at=? WHERE idem_key=?",
                (disposition, str(out_path), verified_img["sha256"], ready_ms, time.time(), idem_key),
            )
            if promote_display:
                db.execute("UPDATE slots SET current_image=?, current_order=? WHERE slot=?",
                           (str(out_path), idem_key, order["slot"]))
                self._sync_main_world(db, order["slot"])
            self._log(db, "claimed", {
                "key": idem_key, "job_id": order["job_id"], "slot": order["slot"], "disposition": disposition,
                "order_rev": order["revision"], "world_rev": ws["revision"],
                "sha256": verified_img["sha256"], "ready_ms": ready_ms,
                "adoption": order["adoption"], "transport": "cli" if self.use_cli else "http",
            })
        return {
            "ok": True, "state": "delivered", "ready": True, "disposition": disposition,
            "path": str(out_path), "sha256": verified_img["sha256"],
            "width": verified_img["width"], "height": verified_img["height"],
            "adoption": order["adoption"], "transport": "cli" if self.use_cli else "http",
        }

    def set_adoption(self, idem_key: str, adoption: str) -> dict:
        if adoption not in ("adopted", "rejected", "pending"):
            raise ValueError("Invalid adoption state")
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            order = db.execute("SELECT * FROM orders WHERE idem_key=?", (idem_key,)).fetchone()
            if not order:
                raise RuntimeError("Order not found")
            if adoption == "rejected":
                db.execute("UPDATE orders SET adoption='rejected', disposition='rejected_by_author', updated_at=? WHERE idem_key=?",
                           (time.time(), idem_key))
                db.execute("UPDATE slots SET current_image=NULL, current_order=NULL WHERE slot=? AND current_order=?",
                           (order["slot"], idem_key))
                self._sync_main_world(db, order["slot"])
            else:
                db.execute("UPDATE orders SET adoption=?, updated_at=? WHERE idem_key=?", (adoption, time.time(), idem_key))
            self._log(db, "adoption_updated", {"key": idem_key, "adoption": adoption})
        return {"ok": True, "key": idem_key, "adoption": adoption}

    def transport_summary(self) -> dict:
        with self._conn() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM transport_log ORDER BY seq ASC")]
        by_mode: dict[str, dict[str, int]] = {"cli": {}, "http": {}}
        for r in rows:
            bucket = by_mode.setdefault(r["transport"], {})
            bucket[r["op"]] = bucket.get(r["op"], 0) + 1
        return {"total": len(rows), "byTransport": by_mode, "entries": rows}

    def snapshot(self) -> dict:
        with self._conn() as db:
            db.execute("BEGIN")
            ws = dict(db.execute("SELECT * FROM world_state WHERE id=1").fetchone())
            slots = [dict(r) for r in db.execute("SELECT * FROM slots ORDER BY slot")]
            orders = [dict(r) for r in db.execute("SELECT * FROM orders ORDER BY created_at DESC")]
            events = [dict(r) for r in db.execute("SELECT * FROM timeline ORDER BY seq DESC LIMIT 60")]
            t_rows = [dict(r) for r in db.execute("SELECT op, transport, count(*) AS n FROM transport_log GROUP BY op, transport")]
        for e in events:
            e["detail"] = json.loads(e["detail"])
        return {
            "world": ws, "slots": slots, "orders": orders, "timeline": events,
            "transportCounts": t_rows, "atelierHome": str(self.atelier_home),
        }


# ----------------------------------------------------------------------
# Local Double-Clickable Web Console (zero CDN, strict same-origin + CSRF)
# ----------------------------------------------------------------------

CONSOLE_HTML = """<!doctype html><html lang="zh-Hans"><head><meta charset="utf-8"><title>Mock LCA 独立模拟调用方 (P07)</title>
<style>
:root{--bg:#0d0e11;--card:#191c24;--stroke:#2e3342;--ink:#eef1f7;--muted:#8e95a8;--cta:#f4b35a;--ok:#6ee7b7;--cyan:#58c7f3;--warn:#fbbf24;--bad:#fda4af}
body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.5 "Segoe UI","Microsoft YaHei UI",sans-serif;padding:18px}
.wrap{max-width:1100px;margin:0 auto;display:grid;gap:14px}
.card{background:var(--card);border:1px solid var(--stroke);border-radius:11px;padding:14px 16px}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button{cursor:pointer;border:1px solid var(--stroke);background:#242834;color:var(--ink);padding:6px 12px;border-radius:8px;font:inherit}
button.cta{background:var(--cta);color:#181208;border-color:var(--cta);font-weight:600}
.tag{display:inline-block;padding:2px 8px;border-radius:6px;background:#101218;border:1px solid var(--stroke);font-size:12px}
.tag.ok{color:var(--ok)} .tag.cyan{color:var(--cyan)} .tag.warn{color:var(--warn)} .tag.bad{color:var(--bad)}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--stroke)}
img.art{max-width:340px;border-radius:8px;border:1px solid var(--stroke)}
</style></head><body><div class="wrap">
<div class="card"><div class="row" style="justify-content:space-between">
<div><strong>Mock LCA · 独立模拟调用方 (P07 RC1)</strong><br><small style="color:var(--muted)">独立进程 · 仅通过公开接口访问画室 · 默认拦截 external 目标 · 本机同源防跨站</small></div>
<div class="row">
  <button onclick="api('/sim/caps')">检查能力</button>
  <button class="cta" onclick="sub('aisle')">提交：第一人称·书架间</button>
  <button onclick="sub('duo')">提交：第三人称·双人</button>
  <button onclick="sub('empty')">提交：空镜</button>
  <button onclick="api('/sim/advance',{})">推进世界 (+1)</button>
  <button id="pauseBtn" onclick="togglePause()">暂停新单</button>
  <button onclick="refresh()">刷新</button>
</div>
</div><div id="msg" style="margin-top:8px;color:var(--cyan)"></div></div>
<div class="card"><strong>当前世界状态</strong><div id="world" style="margin-top:8px"></div></div>
<div class="card"><strong>持久化订单队列（关重开仍保留）</strong><div id="orders" style="margin-top:8px"></div></div>
</div><script>
const CSRF = "{{CSRF}}";
let curPaused = false;
async function api(p,b){
  const headers = {'X-Mock-LCA-Token': CSRF};
  if(b!==undefined) headers['Content-Type']='application/json';
  const r=await fetch(p,{method:b!==undefined?'POST':'GET',headers,body:b!==undefined?JSON.stringify(b):undefined});
  const j=await r.json();document.getElementById('msg').textContent=JSON.stringify(j);refresh();return j;
}
function sub(k){api('/sim/submit',{event:k});}
function togglePause(){api('/sim/pause',{paused:!curPaused});}
function statusLabel(o){
  if(o.state==='queued'||o.state==='running'||o.state==='submitting') return '<span class="tag cyan">◐ 正在等待</span>';
  if(o.state==='unknown'||o.state==='receipt_lost') return '<span class="tag warn">▲ 待核对</span>';
  if(o.adoption==='rejected'||o.disposition==='rejected_by_author') return '<span class="tag bad">✕ 已拒绝</span>';
  if(o.disposition==='current_candidate') return '<span class="tag ok">✓ 当前候选</span>';
  if(o.disposition==='archived_late') return '<span class="tag warn">◷ 迟到归档</span>';
  return '<span class="tag">'+o.disposition+'</span>';
}
async function refresh(){
  const s=await (await fetch('/sim/state')).json();
  const w=s.world; curPaused = !!w.paused;
  document.getElementById('pauseBtn').textContent = curPaused ? '恢复新单' : '暂停新单';
  document.getElementById('world').innerHTML=`<span class="tag cyan">${w.world_id}/${w.branch_id}</span> <span class="tag">${w.event_id} · ${w.scene_id} · rev ${w.revision}</span> <span class="tag">gen ${w.generation}</span> `+(curPaused?'<span class="tag warn">⏸ 已暂停新单</span>':'<span class="tag ok">● 正常运行</span>')+(w.current_image?`<div style="margin-top:10px"><img class="art" src="/sim/img/${w.current_order}"></div>`:'<p style="color:var(--muted)">当前槽位尚无匹配候选图</p>');
  document.getElementById('orders').innerHTML='<table><tr><th>键</th><th>槽位/事件</th><th>状态</th><th>归属</th><th>操作</th></tr>'+s.orders.map(o=>`<tr><td><code>${o.idem_key.slice(0,10)}</code></td><td>${o.slot} · ${o.event_id} r${o.revision}</td><td>${o.state}</td><td>${statusLabel(o)}</td><td><button onclick="api('/sim/poll',{key:'${o.idem_key}'})">查/领图</button>${o.state==='receipt_lost'?`<button onclick="api('/sim/lookup',{key:'${o.idem_key}'})">只读找原单</button>`:''}${o.state==='delivered'&&o.adoption!=='rejected'?`<button onclick="api('/sim/adopt',{key:'${o.idem_key}',adoption:'rejected'})">拒绝</button>`:''}</td></tr>`).join('')+'</table>';
}
refresh();setInterval(refresh,3000);
</script></body></html>"""


def serve_console(sim: MockLCA, port: int) -> None:
    csrf = secrets.token_urlsafe(24)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code, payload, mime="application/json; charset=utf-8"):
            raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store, private")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def _check_origin(self, *, write: bool) -> bool:
            expected_host = f"127.0.0.1:{self.server.server_port}"
            expected_origin = f"http://{expected_host}"
            if self.headers.get("Host") != expected_host:
                self._send(403, {"ok": False, "code": "origin", "error": "仅允许本机回环 Host 访问"})
                return False
            origin = self.headers.get("Origin")
            sfs = self.headers.get("Sec-Fetch-Site", "")
            if origin not in (None, expected_origin) or sfs not in ("", "same-origin", "none"):
                self._send(403, {"ok": False, "code": "origin", "error": "拒绝跨站访问 Mock 控制台"})
                return False
            if write:
                if origin != expected_origin or not hmac.compare_digest(self.headers.get("X-Mock-LCA-Token", ""), csrf):
                    self._send(403, {"ok": False, "code": "csrf", "error": "缺少有效的控制台来源凭据"})
                    return False
            return True

        def do_GET(self):
            if not self._check_origin(write=False):
                return
            try:
                if self.path == "/":
                    return self._send(200, CONSOLE_HTML.replace("{{CSRF}}", csrf).encode("utf-8"), "text/html; charset=utf-8")
                if self.path == "/sim/state":
                    return self._send(200, sim.snapshot())
                if self.path == "/sim/caps":
                    return self._send(200, sim.capabilities())
                if self.path == "/sim/advance":
                    return self._send(405, {"ok": False, "code": "method_not_allowed", "error": "请使用 POST 推进世界"})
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
            if not self._check_origin(write=True):
                return
            try:
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
                if self.path == "/sim/submit":
                    ev = SAMPLE_EVENTS[body.get("event", "aisle")]
                    return self._send(200, sim.submit_scene(ev, slot=body.get("slot", "slot-main")))
                if self.path == "/sim/advance":
                    return self._send(200, sim.advance_world(slot=body.get("slot", "slot-main"), note="manual_console"))
                if self.path == "/sim/pause":
                    return self._send(200, sim.set_paused(bool(body.get("paused", True))))
                if self.path == "/sim/adopt":
                    return self._send(200, sim.set_adoption(body["key"], body["adoption"]))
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
    p = argparse.ArgumentParser(description="独立模拟 LCA 调用方 (P07 RC1)")
    p.add_argument("--state", type=Path, default=ROOT / "data" / "mock-lca", help="模拟器独立持久队列目录")
    p.add_argument("--atelier-home", type=Path, default=Path(os.getenv("ATELIER_V2_HOME", ROOT / "data" / "atelier-v2")))
    p.add_argument("--allow-external-lab", action="store_true", help="仅隔离回环测试时允许 external 目标")
    p.add_argument("--use-cli", action="store_true", help="全部 5 步操作通过 render.py 子进程调用")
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
    s_adv.add_argument("--world")
    s_adv.add_argument("--scene")
    s_adv.add_argument("--slot", default="slot-main")
    s_adv.add_argument("--note", default="")
    s_unrel = sub.add_parser("unrelated")
    s_unrel.add_argument("title")
    s_lk = sub.add_parser("lookup")
    s_lk.add_argument("--key", required=True)
    s_pl = sub.add_parser("poll")
    s_pl.add_argument("--key", required=True)
    s_ad = sub.add_parser("adopt")
    s_ad.add_argument("--key", required=True)
    s_ad.add_argument("--state", dest="adoption", choices=("adopted", "rejected", "pending"), required=True)
    sub.add_parser("pause")
    sub.add_parser("resume")
    sub.add_parser("transport-log")
    sub.add_parser("state")
    s_srv = sub.add_parser("serve")
    s_srv.add_argument("--port", type=int, default=19249)

    args = p.parse_args(argv)
    sim = MockLCA(args.state, args.atelier_home, allow_external_lab=args.allow_external_lab, use_cli=args.use_cli)
    if args.cmd == "serve":
        serve_console(sim, args.port)
        return 0
    if args.cmd == "capabilities":
        out = sim.capabilities()
    elif args.cmd == "submit":
        try:
            ev = _read_scene_file(args.scene_file) if args.scene_file else SAMPLE_EVENTS[args.event]
            out = sim.submit_scene(ev, slot=args.slot, idem_key=args.key, simulate_lost_receipt=args.lost_receipt)
        except SceneInputError as error:
            print(json.dumps({"ok": False, "code": error.code, "error": str(error)}, ensure_ascii=True))
            return 2
    elif args.cmd == "advance":
        out = sim.advance_world(revision=args.revision, branch_id=args.branch, event_id=args.event,
                                world_id=args.world, scene_id=args.scene, slot=args.slot, note=args.note)
    elif args.cmd == "unrelated":
        out = sim.record_unrelated_event(args.title)
    elif args.cmd == "lookup":
        out = sim.lookup_lost(args.key)
    elif args.cmd == "poll":
        out = sim.poll_and_claim(args.key)
    elif args.cmd == "adopt":
        out = sim.set_adoption(args.key, args.adoption)
    elif args.cmd == "pause":
        out = sim.set_paused(True)
    elif args.cmd == "resume":
        out = sim.set_paused(False)
    elif args.cmd == "transport-log":
        out = sim.transport_summary()
    else:
        out = sim.snapshot()
    print(json.dumps(out, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
