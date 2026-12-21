"""Isolated Windows server, TLS peer and an independent authenticated RC1 client."""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

from PIL import Image, ImageDraw

PRODUCT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PRODUCT), str(PRODUCT / "tests")]
from atelier2 import common, control, identity  # noqa: E402
from model_fixture import process_record  # noqa: E402
from p07_review_server import check_ports, restrict  # noqa: E402

GOOGLE = "gemini-v1beta/1"
OPENAI = "openai-v1-inline/1"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def packed(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def snapshot(save):
    def files(pattern):
        return {p.relative_to(PRODUCT).as_posix():digest(p.read_bytes())
                for p in sorted(PRODUCT.glob(pattern)) if p.is_file()}
    backend, client, tests = files("atelier2/**/*.py"), files("web/**/*"), files("tests/p07_review*")
    save("sources.json",backend)
    save("candidate.json",dict(backend=digest(packed(backend)),client=digest(packed(client)),
         harness=digest(packed(tests)),web=client,scripts=tests,python=sys.version.split()[0]))
    return backend


def raster(color):
    im = Image.new("RGB", (193, 142), color)
    ImageDraw.Draw(im).ellipse((42, 14, 151, 116), fill=(245, 222, 186))
    buf = BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def isolated(args):
    """Deny inherited proxy settings before any subprocess exists."""
    assert sys.flags.isolated and not sys.flags.optimize
    for key in list(os.environ):
        if key.casefold().endswith("_proxy") or key.startswith("ATELIER_"):
            del os.environ[key]
    port = args.port
    check_ports(port)
    root = PRODUCT.parent.parent
    assert PRODUCT.parent.name == "v2-p07" and root.drive.casefold() == "d:"
    assert Path(sys.executable).resolve().is_relative_to(PRODUCT.parent / ".local/atelier-v2/runtime")
    for base, path in ((".local", args.temp), ("runs", args.out)):
        assert path.is_absolute() and path.resolve() == path and not path.exists() and path.parent.is_dir()
        assert path.parent.name == "review" and path.parents[2] == root / base
        assert re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]+", path.parents[1].name)
        assert re.fullmatch(r"[A-Za-z0-9_-]+", path.name)
    assert args.temp.parents[1].name == args.out.parents[1].name
    args.temp.mkdir()
    args.out.mkdir()
    os.environ["TEMP"] = os.environ["TMP"] = str(args.temp)
    return restrict(connect=(port,), gui_loop=getattr(args,"mode",None) == "gui")


class Lab:
    def __init__(self, args):
        self.guard = isolated(args)
        self.temp, self.out, self.port = args.temp, args.out, args.port
        self.home = self.temp / "workspace"
        self.entry = self.home / "instance.json"
        self.key = "lab-" + secrets.token_hex(16)
        self.secret = "NEVER-EXPOSE-" + secrets.token_hex(5)
        self.env = {k: os.environ[k] for k in (
            "SystemRoot", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE", "TEMP", "TMP", "P07_PWSH") if k in os.environ}
        self.env.update(ATELIER_V2_HOME=str(self.home), ATELIER_V2_PORT=str(self.port),
                        ATELIER_TEST_CA=str(self.temp / "peer.pem"))
        self.peer = self.server = None
        self.processes, self.epochs, self.events = [], [], []
        self.started = time.monotonic()
        self.source = snapshot(self.save)

    def save(self, name, item):
        raw = item if isinstance(item, bytes) else json.dumps(item, ensure_ascii=False, indent=2).encode()
        assert self.key.encode() not in raw and self.secret.encode() not in raw
        assert Path(name).name == name and not set(name).intersection('<>:"/\\|?*')
        (self.out / name).write_bytes(raw)

    def event(self, label, **values):
        row = {"item": label, "elapsed": round(time.monotonic()-self.started, 3), **values}
        self.events.append(row)
        self.save("progress.json", self.events)
        print(label, row["elapsed"], flush=True)

    def start_process(self, role):
        p = subprocess.Popen(
            [sys.executable, "-I", "-B", "-X", "utf8", str(PRODUCT / "tests" / ("p07_review_" + role + ".py"))],
            env={**self.env, "P07_LAB_CHILD": "review-" + ("service" if role == "server" else "peer")},
            cwd=self.temp, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW)
        pid_record = process_record(p.pid)
        assert pid_record
        self.processes.append((p, pid_record, role))
        return p

    def check_owner(self, process):
        _, original, role = next(x for x in self.processes if x[0] is process)
        current = process_record(process.pid)
        assert current and current["alive"] and current["ticks"] == original["ticks"]
        assert Path(process.args[-1]).resolve() == PRODUCT / "tests" / f"p07_review_{role}.py"
        assert self.home.resolve().parent == self.temp and self.temp.parent.name == "review"

    def rpc(self, **msg):
        self.peer.stdin.write(packed(msg) + b"\n")
        self.peer.stdin.flush()
        line = self.peer.stdout.readline()
        if not line:
            raise RuntimeError("Peer process exited", self.peer.returncode)
        result = json.loads(line)
        assert not result.get("errors"), result.get("errors")
        return result

    def __enter__(self):
        try:
            self.peer = self.start_process("peer")
            ready = self.rpc(key=self.key)
            assert ready["ready"] and ready["port"] == self.port+1 and ready["pid"] == self.peer.pid
            self.start()
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *args):
        self.close()

    def start(self):
        assert self.server is None and not self.entry.exists()
        self.server = self.start_process("server")
        limit = time.monotonic() + 70
        while not self.entry.exists() and self.server.poll() is None:
            assert time.monotonic() < limit, "server startup timed out"
            time.sleep(0.08)
        assert self.entry.exists(), "server did not start"
        self.check_owner(self.server)
        info = control.visit(self.home)
        assert info["port"] == self.port and info["pid"] == self.server.pid
        safety = json.loads((self.temp / "guard.json").read_text(encoding="utf-8"))
        assert safety["pid"] == self.server.pid and safety["simulatedDenyChecks"] == 2
        assert safety["proxy"] == "direct" and safety["connect"] == ["127.0.0.1", self.port+1]
        assert self.api("providers")["test"]
        self.event("guarded_start", guard=safety, workspace=self.api("diagnose")["workspaceId"])

    def stop(self):
        self.check_owner(self.server)
        assert control.visit(self.home)["pid"] == self.server.pid
        self.api("stop", {})
        assert self.server.wait(90) == 0 and not self.entry.exists()
        record = json.loads((self.temp / "guard-end.json").read_text(encoding="utf-8"))
        assert not record["actual"].get("blocked")
        self.epochs.append(record)
        self.event("guarded_stop", **record)
        self.server = None

    def close(self):
        if self.peer and self.peer.poll() is None:
            try:
                self.rpc(op="release")
            except (RuntimeError, AssertionError, OSError):
                pass
        if self.server and self.server.poll() is None and self.entry.exists():
            try:
                self.stop()
            except Exception:
                self.event("normal_stop_failed")
        if self.peer and self.peer.poll() is None:
            try:
                self.rpc(op="stop")
            except (RuntimeError, AssertionError, OSError):
                pass
        exits = []
        for process, before, role in reversed(self.processes):
            forced = False
            try:
                process.wait(6)
            except subprocess.TimeoutExpired:
                self.check_owner(process)
                process.terminate()
                process.wait(10)
                forced = True
            after = process_record(process.pid)
            assert not after or after["ticks"] != before["ticks"] or not after["alive"]
            exits.append(dict(role=role, pid=process.pid, ticks=before["ticks"], start=before["started_utc"],
                              exited=True, forced=forced, returnCode=process.returncode))
            err = process.stderr.read()
            if process.returncode and self.key.encode() not in err and self.secret.encode() not in err:
                print(role, err.decode("utf-8", "replace")[-1500:], flush=True)
        (self.temp / "peer.pem").unlink(missing_ok=True)
        (self.temp / "one-use.pem").unlink(missing_ok=True)
        scanned = 0
        for base in (self.out, self.temp):
            for path in base.rglob("*"):
                if not path.is_file() or path.is_symlink():
                    continue
                raw = path.read_bytes()
                assert all(self.key.encode(charset) not in raw for charset in ("ascii", "utf-16-le", "utf-16-be"))
                scanned += 1
        self.save("exit.json", {"processes": exits, "epochs": self.epochs, "clientAudit": self.guard,
                                "secretCanaryFiles": scanned, "secretCanaryMatches": 0, "temporaryTrustRemoved": True})

    def api(self, path, payload=None):
        response = control.visit(self.home, "/api/" + path, payload)
        assert self.key.encode() not in packed(response)
        return response

    def deny(self, path, payload, *codes):
        try:
            self.api(path, payload)
        except common.Fault as problem:
            assert problem.code in codes, (problem.code, str(problem))
            return problem.code
        raise AssertionError((path, "unexpected acceptance"))

    def http(self, path, body=None, key=None, *, owner=False):
        """RC1 challenge and request on one TCP connection, with no retry or redirect."""
        assert path.startswith("/api/" if owner else "/v1/")
        token = identity._load(self.home, "owner" if owner else "render")
        nonce = secrets.token_hex(24)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.connect()
            conn.auto_open = False
            conn.request("GET", "/health?challenge=" + nonce)
            answer = conn.getresponse()
            info = json.loads(answer.read())
            prefix, field = ("atelier-owner:", "owner_proof") if owner else ("atelier-v2:", "proof")
            expected = hmac.new(token.encode("ascii"), (prefix+nonce).encode("ascii"), hashlib.sha256).hexdigest()
            assert answer.status == 200 and conn.sock and hmac.compare_digest(info[field], expected)
            headers = {"Authorization": "Bearer " + token, "Connection": "close"}
            if key:
                headers["Idempotency-Key"] = key
            if body:
                headers["Content-Type"] = "application/json"
            conn.request("POST" if body else "GET", path, packed(body) if body else None, headers)
            response = conn.getresponse()
            raw = response.read()
            assert self.key.encode() not in raw and token.encode() not in raw and self.secret.encode() not in raw
            if response.getheader("Content-Type", "").startswith("image/png"):
                assert response.getheader("Content-Length") == str(len(raw))
                return response.status, raw
            if not owner:
                assert all(term not in raw for term in (b"reviewBatches", b"raw_size", b"orderResolution",
                                                       b"candidates", b"originals", b"provider-vault", b"judgeData"))
            return response.status, json.loads(raw)
        finally:
            conn.close()

    def cli(self, name, *args, body=None, check=True):
        assert name in ("atelier.py", "render.py")
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(PRODUCT/name), *args, "--json"],
                           env=self.env, cwd=self.temp, timeout=100, input=packed(body) if body else b"",
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        assert self.key.encode() not in p.stdout+p.stderr and self.secret.encode() not in p.stdout+p.stderr
        data = json.loads(p.stdout)
        if check:
            assert p.returncode == 0, (p.returncode, data.get("code"), data.get("error"))
        return data

    def case(self, case, outcome, **flags):
        self.active = {"id": case, "outcome": outcome, "seed": secrets.token_hex(12),
                       "critique": "flaw-" + secrets.token_hex(5), "director": "scene-" + secrets.token_hex(5),
                       "blockedFields": ["privateNote", "observerName", "filename", "seed"],
                       "requestMark": "镜头约束", "blocked": [self.secret, "HIDDEN-OBS", ".png", "seed=826"], **flags}
        self.rpc(op="start", case=self.active)

    def rows(self):
        rows = self.rpc(op="status")["rows"]
        if any(item["privacyLeak"] for item in rows):
            self.save("unexpected-receipts.json", rows)
            raise AssertionError([(item["index"], item["leakedFields"]) for item in rows if item["privacyLeak"]])
        return rows

    def wait(self, item, expected=None):
        key = item["id"] if type(item) is dict else item
        limit = time.monotonic()+120
        while True:
            current = self.api("runs/" + key)
            if not current["pending"]:
                break
            assert time.monotonic() < limit
            time.sleep(0.12)
        if expected:
            assert current["state"] == expected, (current["state"], current.get("code"), current.get("error"),
                                                  current.get("errorNode"), len(self.rows()))
        return current

    def setup(self):
        self.entities, self.bindings, self.materials = [], [], {}
        for name, protocol, sub in (("blue", OPENAI, "/v1"), ("green", GOOGLE, "/v1beta")):
            cfg = self.api("provider/change", dict(kind="connection", id=name, protocol=protocol, enabled=True,
                           base=f"https://127.0.0.1:{self.port+1}"+sub, key=self.key, proxyMode="direct", timeout=45))
            assert cfg["id"] == name
            self.api("provider/change", dict(kind="judge_permission", connection=name, enabled=True,
                                             allowCandidates=True, allowReferences=True))
        for mid, conn, model, cap, extras in (
            ("blueText", "blue", "plain-critic", "text", {}),
            ("greenText", "green", "gemini-3.5-flash", "text", {}),
            ("blueEdit", "blue", "pixel-editor", "edit", {"sizes": [""], "qualities": [""], "max_refs": 10}),
            ("greenEdit", "green", "gemini-3.1-flash-image", "edit",
             {"aspect_ratios": ["", "3:2"], "image_sizes": ["", "1K", "2K"], "max_refs": 10}),
        ):
            self.api("provider/change", dict(kind="model", id=mid, connection=conn, modelId=model,
                                             capability=cap, builtin=False, **extras))
        for eid, kind, role, name, refs in (
            ("qing", "character", "qingxi", "晴汐", (("actor", "#448866"), ("face", "#c5649a"))),
            ("room", "place", "library", "图书馆", (("wide", "#d9b16e"),)),
            ("tao", "character", "taozi", "HIDDEN-OBS", (("actor", "#461145"),)),
        ):
            e = self.api("semantic/entity", dict(id=eid, kind=kind, name=name, world_id="demo",
                         externalMappings=[dict(externalId=role)], privateNotes=self.secret))
            if eid != "tao":
                self.entities.append(e["id"])
            for purpose, color in refs:
                mat = self.api("material/import", dict(label=purpose+"-synthetic", purpose=purpose, data=raster(color)))
                self.materials[eid+"-"+purpose] = mat
                if eid != "tao":
                    for conn in ("blue", "green"):
                        self.api("provider/change", dict(kind="permission", connection=conn, material=mat["id"],
                                                        version=mat["version"], enabled=True))
                b = self.api("semantic/binding", dict(entity_id=e["id"], material_id=mat["id"],
                             material_version=mat["version"], variant="summer" if kind == "character" else "",
                             status="default", roleLabel=name))
                if eid != "tao":
                    self.bindings.append(b["id"])
        self.scope = dict(entityIds=self.entities, bindingIds=self.bindings)
        self.body = dict(schema="lca.scene/1", workflow="lca-scene", request="镜头约束，晴汐踮脚够高处的书。",
                         scene=dict(world_id="demo", branch_id="main", event_id="evt", id="aisle", revision=1,
                                    place="library", time="午后"),
                         camera=dict(perspective="first_person", observer="taozi"),
                         characters=[dict(id="taozi", visible=False),
                                     dict(id="qingxi", visible=True, action="踮脚伸手", outfit="summer")])
        doc = self.api("new", {"template": "scene-reviewed-studio", "name": "零外发合成题", "id": "p07review"})
        nodes = {n["id"]: n["data"] for n in doc["graph"]["nodes"]}
        nodes["director"].update(model="greenText")
        for name, role, model in (("draft_paint", "draft", "blueEdit"), ("refine_paint", "main", "greenEdit"),
                                  ("fallback_draft", "rebuild", "blueEdit"), ("fallback_refine", "fallback", "greenEdit")):
            nodes[name].update(model=model, promptPrefix="[" + role + "] " + nodes[name]["promptPrefix"])
        nodes["jury"].update(model="blueText", model2="greenText", model3="blueText")
        nodes["repair_gate"].update(model="greenEdit", rejudgeModel="blueText",
                                    repairPrefix="[repair] " + nodes["repair_gate"]["repairPrefix"])
        nodes["fb_jury"].update(model="greenText")
        self.doc = self.api("save", dict(flow=doc["id"], rev=doc["rev"], name=doc["name"], graph=doc["graph"]))
        self.args = dict(flow=self.doc["id"], rev=self.doc["rev"], sceneBody=self.body)
        self.event("wired", flow=self.doc["id"], revision=self.doc["rev"], sha=digest(packed(self.doc["graph"])))

    def preview(self, data=None):
        args = data or self.args
        estimate = self.api("estimate", args)
        call = self.api("preview", dict(args, approval=estimate["approval"], acceptCost="count", acceptOutput="variable"))
        return estimate, self.wait(call)

    def publish(self, trial, cap):
        args = dict(flow=trial["flow"], rev=trial["rev"], probeRun=trial["id"], scopeApproval=self.scope)
        plan = self.api("plan", args)
        assert plan["canPublish"]
        self.api("publish", dict(args, approval=plan["approval"], epoch=plan["epoch"],
                                 grant=dict(cap=cap, parallel=2, hours=2, acceptCost="count", acceptOutput="variable")))
        status, caps = self.http("/v1/capabilities")
        assert status == 200 and caps["target"]["mode"] == "external"
        return dict(self.body, target=caps["target"])
