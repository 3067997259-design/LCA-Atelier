"""Execution-time provider capabilities, auto-discovery, direct binding & durable ledger."""

from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import hmac
import re
import sys
import threading
import time

from PIL import Image

from . import capabilities, contracts, experiments, gemini, net_proxy, outbound, review_guard, semantics, structure, transport
from .catalog import PREFIX
from .common import RUN_ID, Fault, check, encode, fail, fields, identifier, parse, plain, sha, text_value, uid, utc
from .provider_data import Registry, bounded, latest, material, setting, store, update, verified

EXTERNAL_TYPES = {PREFIX + "Generate", PREFIX + "LLM"}
RECORDS = ("spec", "request", "receipt", "image", "output", "fault")
UNSENT = ("reserved", "released")
ACTIVE = ("reserved", "sending")
LIMIT = 4


def _is_external_node(n: dict) -> bool:
    t = n["type"]
    if t in EXTERNAL_TYPES:
        return True
    if t == PREFIX + "VisionJudge":
        return n["data"].get("judgeMode") == "model"
    if t == PREFIX + "BoundedRepair":
        return bool(n["data"].get("enableRepair", True))
    return False


def _seat_sends_refs(mode: str, idx: int) -> bool:
    if mode == "all":
        return True
    if mode == "seat1_only":
        return idx == 1
    if mode == "seat2_only":
        return idx == 2
    if mode == "seat3_only":
        return idx == 3
    return idx >= 2


def read_action(db, raw):
    check(raw, "未找到对应的外部动作记录。", "action_missing", 404)
    row = verified(db, "external_actions", raw)
    for k in RECORDS:
        if row[k] is not None:
            row[k] = parse(row[k])
    return row


def counter(rows):
    counts = dict(reserved=0, confirmed=0, unknown=0, released=0)
    for state, count in rows:
        bucket = (
            "reserved" if state in ACTIVE
            else "released" if state == "released"
            else "unknown" if state == "unknown"
            else "confirmed"
        )
        counts[bucket] += count
    return counts


def usage(tx, grant=None):
    base = "SELECT state, count(*) FROM external_actions"
    cond = " WHERE grant_id=?" if grant else ""
    return counter(tx.execute(base + cond + " GROUP BY state", (grant,) if grant else ()))


def today_api_count(tx):
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return tx.execute(
        "SELECT count(*) FROM external_actions a JOIN provider_grants g ON a.grant_id=g.id "
        "WHERE g.scope='api' AND a.state!='released' "
        "AND substr(a.created,1,10)=?",
        (day,),
    ).fetchone()[0]


def _action_specs(spec):
    """One signed reservation per possible wire request, including every judge and conditional repair."""
    if spec["kind"] == "judge":
        for seat in spec["seats"]:
            yield f"{spec['node']}:{seat['seat']}", {**spec, **seat, "seats": [seat]}
        return
    if spec["kind"] == "repair":
        yield f"{spec['node']}:repair", dict(spec["repairSpec"], node=spec["node"], subkind="repair", conditional=True)
        if spec.get("rejudgeSpec"):
            yield f"{spec['node']}:rejudge", dict(
                spec["rejudgeSpec"], node=spec["node"], subkind="rejudge", conditional=True
            )
        return
    yield spec["node"], spec


def _downscale_png_bytes(im: Image.Image, max_side: int) -> bytes:
    """Downscale image in-memory to max_side RGB PNG without metadata for fast multimodal review."""
    return review_guard.thumbnail(im, max_side)


def semantic_consumers(specs: dict, *, has_refs_select: bool = False) -> tuple[list[str], str, str, int | None]:
    """Return (ordered_unique_conn_ids, primary_conn_id, primary_conn_name, min_semantic_max_refs)."""
    conn_ids: list[str] = []
    primary_conn, primary_name = "", "本机合成预览"
    min_refs: int | None = None
    any_dyn = any(
        s.get("dynamicRefs") or s.get("useRefs")
        for s in (specs or {}).values()
    )

    def _add_conn(cid: str, cname: str = "") -> None:
        nonlocal primary_conn, primary_name
        if not cid:
            return
        if not primary_conn:
            primary_conn = cid
            if cname:
                primary_name = cname
        if cid not in conn_ids:
            conn_ids.append(cid)

    for s in (specs or {}).values():
        if s.get("kind") == "judge":
            if s.get("useRefs"):
                for seat in s.get("seats", []):
                    if seat.get("sendRefs"):
                        _add_conn(seat["connection"], seat.get("connectionName", ""))
                if not has_refs_select:
                    min_refs = 5 if min_refs is None else min(min_refs, 5)
            continue
        if s.get("kind") == "repair":
            if s.get("useRefs"):
                rep = s["repairSpec"]
                _add_conn(rep["connection"], rep.get("connectionName", ""))
                if s.get("rejudgeSpec"):
                    _add_conn(s["rejudgeSpec"]["connection"], s["rejudgeSpec"].get("connectionName", ""))
                if not has_refs_select:
                    avail = max(0, int(rep["controls"]["max_refs"]) - 1)
                    min_refs = avail if min_refs is None else min(min_refs, avail)
            continue
        if s.get("kind") in ("text", "vision_text"):
            if s.get("useRefs"):
                _add_conn(s["connection"], s.get("connectionName", ""))
            continue
        if s.get("dynamicRefs"):
            _add_conn(s["connection"], s.get("connectionName", ""))
            if not has_refs_select:
                avail = max(0, int(s["controls"]["max_refs"]) - (1 if s.get("useDraft") else 0))
                min_refs = avail if min_refs is None else min(min_refs, avail)
        elif s.get("useDraft") and any_dyn:
            _add_conn(s["connection"], s.get("connectionName", ""))
    return conn_ids, primary_conn, primary_name, min_refs


class Providers(Registry):
    def __init__(self, home, db, archive, stopping):
        super().__init__(home, db, archive)
        self.session = uid()
        self.directory_slot = threading.BoundedSemaphore(1)
        self.directory_job = None
        self.send_lock = threading.Lock()
        self.stopping = stopping
        with db.tx() as tx:
            self.settle(tx, None)
        db.providers = self

    def set_preferences(self, params):
        with self.send_lock:
            return super().set_preferences(params)

    def binding_crop(self, binding, rev, fingerprint):
        """Serve only the registered crop of this signed author binding revision."""
        with self.db.tx(False) as tx:
            row = semantics.get_binding(self.db, tx, binding, rev)
            crop = row.get("croppedImage")
            check(crop and crop["sha256"] == fingerprint, "没有对应的裁片版本。", "crop_missing", 404)
            parent = material(self.db, tx, row["material_id"], row["material_version"])
            check(row["materialSha256"] == parent["image"]["sha256"],
                  "裁片的原件与绑定记录不符。", "file_mismatch", 409)
        self.check_material(parent)
        return self.archive.data(crop)

    def check_material(self, mat):
        if mat["image"].get("original"):
            return super().check_material(mat)
        # A registered crop is itself a normalized object, with separate source-file integrity.
        source = mat.get("sourceSha256") or mat.get("sourceMaterialSha256")
        check(mat.get("binding_id") and source and mat.get("material_id") and mat.get("material_version"),
              "本机裁片缺少素材原件信息，请重新选材。", "material_missing", 409)
        with self.db.tx(False) as tx:
            original = material(self.db, tx, mat["material_id"], mat["material_version"])
        check(original["image"]["sha256"] == source, "素材裁片对应的原件已变更。", "file_mismatch", 409)
        super().check_material(original)
        return self.archive.data(mat["image"])

    @staticmethod
    def _check_pixel_sources(spec, *images):
        def identity(ref):
            return (ref.get("material_id") or ref["id"], ref.get("material_version") or ref["version"],
                    ref["image"]["sha256"])

        actual = {identity(ref) for pic in images if pic for ref in pic.get("provenance", ())}
        approved = {identity(ref) for ref in spec.get("pixelSources", ())}
        check(actual <= approved, "候选或底稿内的本机素材超出预演清单。", "asset_mismatch", 409)

    def _action(self, tx, action_id):
        check(type(action_id) is str and RUN_ID.fullmatch(action_id), "动作 ID 无效。")
        return read_action(
            self.db, tx.execute("SELECT * FROM external_actions WHERE id=?", (action_id,)).fetchone()
        )

    def actions(self, run):
        with self.db.tx(False) as tx:
            return [
                read_action(self.db, r)
                for r in tx.execute("SELECT * FROM external_actions WHERE run=? ORDER BY seq", (run,))
            ]

    def history(self):
        with self.db.tx(False) as tx:
            events = [
                verified(self.db, "provider_events", r)
                for r in tx.execute("SELECT * FROM provider_events ORDER BY seq DESC LIMIT 100")
            ]
            for event in events:
                event["details"] = parse(event["details"])
            actions = [
                read_action(self.db, r)
                for r in tx.execute("SELECT * FROM external_actions ORDER BY rowid DESC LIMIT 100")
            ]
            return dict(actions=actions, events=events)

    def original(self, action_id):
        with self.db.tx(False) as tx:
            action = self._action(tx, action_id)
        check(action["original"] and action["receipt"], "没有对应的原始文件。", "file_missing", 404)
        mime = {"PNG": "image/png", "WEBP": "image/webp", "JPEG": "image/jpeg"}[action["receipt"]["format"]]
        return self.archive.original(action["original"], action["raw_size"]), mime

    def configuration(self):
        with self.db.tx(False) as tx:
            items = {
                k + "s": [self.public(entry) for entry in latest(self.db, tx, k)]
                for k in (
                    "connection", "model", "preset", "permission", "judge_permission",
                    "world_permission", "skill", "custom_module",
                )
            }
            materials = [
                material(self.db, tx, *r)
                for r in tx.execute("SELECT id,version FROM materials ORDER BY rowid DESC")
            ]
            grants = [
                self._status(tx, verified(self.db, "provider_grants", r))
                for r in tx.execute(
                    "SELECT * FROM provider_grants WHERE scope='api' OR rowid IN ("
                    "SELECT rowid FROM provider_grants WHERE scope='preview' ORDER BY rowid DESC LIMIT 100"
                    ") ORDER BY rowid DESC"
                )
            ]
            evidence = {}
            for raw in tx.execute("SELECT * FROM external_actions WHERE state='confirmed' ORDER BY rowid DESC"):
                action = read_action(self.db, raw)
                spec = action["spec"]
                key = spec.get("modelRef")
                if key and action["fault"] is None and key not in evidence:
                    evidence[key] = dict(
                        modelRev=spec["modelRev"],
                        connectionRev=spec["connectionRev"],
                        test=spec.get("test", False),
                        kind=spec["kind"],
                        run=action["run"],
                        time=action["updated"],
                        size=spec.get("size", ""),
                        quality=spec.get("quality", ""),
                        aspect_ratio=(action.get("request") or {}).get("aspect_ratio", ""),
                        image_size=spec.get("image_size", ""),
                    )
            recipients = {c["id"]: capabilities.receiver(c) for c in items["connections"]}
            for m in items["models"]:
                m["evidence"] = evidence.get(m["id"])
                m["receiverChanged"] = (m["connection"] not in recipients or
                                        m.get("endpointHash") != recipients[m["connection"]])
            refs = []
            for r in tx.execute("SELECT id FROM drafts"):
                doc = self.db._flow(tx, r[0])
                refs.extend(
                    dict(
                        flow=doc["id"],
                        rev=doc["rev"],
                        node=n["id"],
                        model=n["data"].get("model"),
                        preset=n["data"].get("preset"),
                        selection=n["data"].get("selection"),
                        skill=n["data"].get("skill"),
                    )
                    for n in doc["graph"]["nodes"]
                    if "preset" in n["data"] or "model" in n["data"] or "selection" in n["data"]
                )
            for r in tx.execute("SELECT id FROM releases"):
                locked = self.db._version(tx, r[0])["bundle"]["lock"]
                refs.extend(
                    dict(
                        release=r[0],
                        node=k,
                        preset=v.get("preset", ""),
                        model=v.get("modelRef", ""),
                        skill=(v.get("skill") or {}).get("id"),
                        connection=v.get("connection", ""),
                        refs=v.get("refs", []),
                    )
                    for k, v in locked.get("providers", {}).items()
                )
            today_count = today_api_count(tx)
            prefs = self.get_preferences(tx)
            return dict(
                items,
                test=bool(self.ca),
                materials=materials,
                grants=grants,
                usage=usage(tx),
                todayApiCount=today_count,
                references=refs,
                parallel=prefs["safetyValve"]["maxParallel"],
                preferences=prefs,
                proxy=net_proxy.detect_system_proxy(),
                definitions=capabilities.LIMITS,
                profiles=capabilities.PROFILES,
                catalog=capabilities.load_catalog(self.home)["catalog"],
            )

    def cancel_directory(self, params):
        keys = ("id", "rev", "ticket")
        fields(params, keys, keys)
        check(type(params["rev"]) is int, "目录修订无效。", "directory_stale", 409)
        with self.send_lock:
            active = self.directory_job
            check(active and active[:3] == tuple(params[k] for k in keys) and not active[3].is_set(),
                  "没有与接收方、修订和编号完全一致的目录读取。", "directory_stale", 409)
            active[3].set()
            return dict(ok=True, cancelled=True)

    def discover(self, params):
        """Fetch models from either a saved provider or an unsaved (protocol, base, key) probe."""
        common = ("pages", "confirm", "ticket", "includeHints")
        if "id" in params:
            fields(params, (*common, "id", "rev"), ("id", "rev"))
            identifier(params["id"], "服务商 ID")
            check(type(params["rev"]) is int, "请核对当前连接修订。", "conflict", 409)
        else:
            fields(params, (*common, "protocol", "base", "key", "proxyMode", "proxyPort",
                            "proxyHost", "localEndpoint"), ("base", "protocol"))
            check(type(params.get("localEndpoint", False)) is bool, "本机端点标记无效。")
        check(params.get("confirm") is True, "请明确确认读取模型列表。", "approval", 409)
        ticket = params.get("ticket", uid())
        check(type(ticket) is str and RUN_ID.fullmatch(ticket), "目录读取编号应为 32 位小写十六进制。")
        pages = bounded(params.get("pages", 2), 1, 3, "页数")
        cancelled = threading.Event()
        check(self.directory_slot.acquire(blocking=False), "正在拉取模型列表，请稍候。", "busy", 409)
        conn_id = params.get("id")
        try:
            if conn_id:
                identifier(conn_id, "服务商 ID")
                with self.db.tx(False) as tx:
                    c = setting(self.db, tx, "connection", conn_id)
                    check(c["enabled"] and c["rev"] == params["rev"],
                          "连接已变化或停用，请重新核对。", "disabled", 409)
                    check(not self.stopping.is_set() and self.configured(c),
                          "请先为该服务商填写 API Key。", "no_key", 409)
                    key = self.secret(tx, c)
                protocol, base = c["protocol"], c["base"]
                local_ep = bool(c.get("localEndpoint"))
                proxy_mode = "direct" if local_ep else net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
                proxy_port = 0 if local_ep else c.get("proxyPort", 0)
                proxy_host = c.get("proxyHost", "127.0.0.1")
                timeout = min(25, c.get("timeout", 25))
            else:
                protocol = params.get("protocol", capabilities.OPENAI)
                base = params.get("base", "")
                key = params.get("key", "")
                local_ep = bool(params.get("localEndpoint", False))
                proxy_mode = "direct" if local_ep else net_proxy.normalize_mode(params.get("proxyMode"), params.get("proxyPort", 0))
                proxy_port = 0 if local_ep else (params.get("proxyPort", 0) or 0)
                proxy_host = params.get("proxyHost", "127.0.0.1")
                timeout = 25

            with self.send_lock:
                with self.db.tx() as tx:
                    self.assert_current(tx)
                    fingerprint = sha(ticket.encode("ascii"))
                    check(not tx.execute("SELECT 1 FROM provider_events WHERE event='directory_start' AND target=?",
                                         (fingerprint,)).fetchone(), "目录读取编号已使用，请查阅原操作。",
                          "directory_used", 409)
                    self.audit(tx, fingerprint, "directory_start", dict(pages=pages, revision=params.get("rev")))
                self.directory_job = (conn_id, params.get("rev"), ticket, cancelled)

            @contextmanager
            def gate():
                # Hold the same lock as connection edits through the authenticated GET.
                with self.send_lock:
                    check(not cancelled.is_set() and not self.stopping.is_set(),
                          "后续目录读取已取消。", "directory_cancelled", 409)
                    with self.db.tx(False) as tx:
                        self.assert_current(tx)
                        check(not self.get_preferences(tx)["safetyValve"]["paused"],
                              "外发已暂停，尚未读取下一页。", "paused", 409)
                        if conn_id:
                            live = setting(self.db, tx, "connection", conn_id)
                            check(live["enabled"] and live["rev"] == params["rev"] and self.configured(live)
                                  and hmac.compare_digest(key, self.secret(tx, live)),
                                  "接收方已变化，停止后续读取。", "disabled", 409)
                    yield

            result = transport.list_models(
                base, key, protocol=protocol, pages=pages, timeout=timeout, ca=self.ca,
                proxy_mode=proxy_mode, proxy_port=proxy_port, proxy_host=proxy_host,
                local_endpoint=local_ep, final_gate=gate,
            )
            check(not cancelled.is_set(), "目录读取已取消。", "directory_cancelled", 409)
            enriched = []
            for row in result["models"]:
                if params.get("includeHints") is True:
                    row = dict(row, inferred=capabilities.infer_model(protocol, row["modelId"], row, home=self.home))
                enriched.append(row)
            if conn_id:
                with self.db.tx() as tx:
                    self.audit(tx, conn_id, "directory_read", dict(pages=result["pages"], count=len(enriched)))
            return dict(models=enriched, pages=result["pages"], truncated=result["truncated"], source="directory",
                        connection=conn_id, connectionRev=params.get("rev"),
                        proxy=result["proxy"], protocol=protocol, time=utc())
        except transport.TransportError as issue:
            fail(issue.message, issue.code, 409, detail=issue.detail, http=issue.http, requestId=issue.requestId)
        finally:
            key = None
            with self.send_lock:
                self.directory_job = None
            self.directory_slot.release()

    def sync_models(self, params):
        """Batch enable/create models for a provider in one call (CC-Switch style)."""
        fields(params, ["connection", "models", "prune"], ["connection", "models"])
        conn_id = identifier(params["connection"], "服务商 ID")
        items = params["models"]
        check(isinstance(items, list) and len(items) <= 200, "模型批量列表最多 200 项。")
        prune = bool(params.get("prune", False))
        with self.send_lock:
            with self.db.tx() as tx:
                conn = setting(self.db, tx, "connection", conn_id)
                existing = {m["modelId"]: m for m in latest(self.db, tx, "model") if m["connection"] == conn_id}
                kept_ids = set()
                saved = []
                for entry in items:
                    check(isinstance(entry, dict) and isinstance(entry.get("modelId"), str), "模型条目格式无效。")
                    mid = transport.normalize_model(entry["modelId"], conn["protocol"])
                    kept_ids.add(mid)
                    old = existing.get(mid)
                    inferred = capabilities.infer_model(conn["protocol"], mid, entry, home=self.home)
                    key = old["id"] if old else f"model_{uid()[:8]}"
                    rev = old["rev"] if old else 0
                    data = {
                        **(old or {}),
                        "id": key,
                        "kind": "model",
                        "rev": rev,
                        "name": (entry.get("name") or inferred["name"])[:64],
                        "enabled": bool(entry.get("enabled", True)),
                        "connection": conn_id,
                        "modelId": mid,
                        "capability": entry.get("capability") or (old["capability"] if old else inferred["capability"]),
                        "builtin": bool(entry.get("builtin", False)),
                        "context": entry.get("context") or inferred.get("context"),
                        "notes": entry.get("notes") or inferred.get("notes", ""),
                    }
                    for opt_field in ("aspect_ratios", "image_sizes", "sizes", "qualities", "max_refs", "send_b64_format"):
                        if opt_field in entry:
                            data[opt_field] = entry[opt_field]
                        elif opt_field not in data and opt_field in inferred:
                            data[opt_field] = inferred[opt_field]
                    self._model(tx, data, entry, old)
                    payload = {k: v for k, v in data.items() if k not in ("id", "kind", "rev", "created")}
                    store(self.db, tx, "provider_settings",
                          dict(kind="model", id=key, rev=rev + 1, created=utc(), payload=encode(payload)))
                    saved.append(self.public(setting(self.db, tx, "model", key)))
                if prune:
                    for mid, old in existing.items():
                        if mid not in kept_ids and old.get("enabled"):
                            payload = {k: v for k, v in old.items() if k not in ("id", "kind", "rev", "created")}
                            payload["enabled"] = False
                            store(self.db, tx, "provider_settings",
                                  dict(kind="model", id=old["id"], rev=old["rev"] + 1, created=utc(),
                                       payload=encode(payload)))
                return dict(ok=True, count=len(saved), models=saved)

    def update_capability(self, params):
        """Allow adding custom ratios/resolutions/max_refs or fixing capability classification for new models."""
        fields(
            params,
            ["model", "capability", "aspect_ratios", "image_sizes", "sizes", "qualities",
             "max_refs", "send_b64_format", "notes"],
            ["model"],
        )
        key = identifier(params["model"], "模型 ID")
        with self.send_lock:
            with self.db.tx() as tx:
                old = setting(self.db, tx, "model", key)
                conn = setting(self.db, tx, "connection", old["connection"])
                data = dict(old)
                patch = {}
                if "capability" in params:
                    cap = params["capability"]
                    check(cap in ("text", "image"), "模型用途须为 text 或 image。", "capability")
                    data["capability"] = cap
                    patch["capability"] = cap
                    if cap == "text":
                        data["max_refs"] = 0
                        data["aspect_ratios"] = [""]
                        data["image_sizes"] = [""]
                        data["sizes"] = [""]
                        data["qualities"] = [""]
                for field in ("aspect_ratios", "image_sizes", "sizes", "qualities", "max_refs", "send_b64_format", "notes"):
                    if field in params:
                        data[field] = params[field]
                        patch[field] = params[field]
                self._model(tx, data, params, old)
                payload = {k: v for k, v in data.items() if k not in ("id", "kind", "rev", "created")}
                store(self.db, tx, "provider_settings",
                      dict(kind="model", id=key, rev=old["rev"] + 1, created=utc(), payload=encode(payload)))
                updated = self.public(setting(self.db, tx, "model", key))
            capabilities.save_override(self.home, conn["protocol"], old["modelId"], patch, verified=False)
            return updated

    def _source(self, tx, action_id, expected_hash, data, *, strict_trace=True):
        a = self._action(tx, action_id)
        check(
            a["kind"] in ("text", "vision_text")
            and a["state"] == "confirmed"
            and a["output"]
            and a["output"].get("hash") == expected_hash,
            "固定输出记录不可用，请取消固定后重新运行。",
            "fixed_input",
            409,
        )
        output = a["output"]
        check(data["field"] == output["field"] and structure.schema(data) == output.get("schema", []),
              "输出字段结构已变更，请取消固定后重新运行。", "fixed_input", 409)
        if strict_trace:
            run = self.db._item(tx, a["run"], trace=True)
            check(
                any(
                    e["id"] == a["node"]
                    and e["status"] == "completed"
                    and e["outputs"] == structure.values(output, a["node"])
                    and e["detail"].get("action") == a["id"]
                    for e in run["trace"]
                ),
                "找不到对应的历史文字输出。",
                "fixed_input",
                409,
            )
        return dict(output, action=a["id"], run=a["run"], node=a["node"], port="text")

    def _source_image(self, tx, action_id, expected_hash):
        a = self._action(tx, action_id)
        source = self.db._item(tx, a["run"])
        check("scene" not in source["bundle"]["lock"],
              "私有镜头原件只能在原场景内核对。请取消固定，不能将它转为普通画布或公开路线的输入。",
              "scene_private", 409)
        check(
            a["kind"] in ("image", "edit")
            and a["state"] == "confirmed"
            and a["image"]
            and a["image"].get("sha256") == expected_hash,
            "固定图像记录不可用，请取消固定后重新运行。",
            "fixed_input",
            409,
        )
        self._check_image_receipt(a)
        return dict(
            kind="pinned_image",
            image=a["image"],
            hash=expected_hash,
            action=a["id"],
            run=a["run"],
            node=a["node"],
            port="image",
        )

    def _check_image_receipt(self, action):
        image = action["image"]
        check(image and action["original"] and action["raw_size"]
              and image.get("original") == action["original"] and image.get("raw_size") == action["raw_size"],
              "固定或试跑图像缺少对应的原件记录，请从完整备份恢复。", "file_missing", 409)
        self.archive.original(action["original"], action["raw_size"])
        self.archive.get(image)

    @staticmethod
    def _check_judge_model(model, connection):
        check(model["capability"] == "text" and model.get("protocol", capabilities.OPENAI) == connection["protocol"],
              "视觉评委需要与服务商协议一致、可接收图片的文字模型，请重新选择。", "capability", 409)

    def _resolve_judge(self, tx, n):
        data = n["data"]
        model_keys = [data.get(k, "") for k in ("model", "model2", "model3") if data.get(k, "")]
        check(data.get("minimumSeats", 1) <= len(model_keys) <= 3 and
              [data.get(k, "") for k in ("model", "model2", "model3")][:len(model_keys)] == model_keys,
              "多模态评委请自席位一开始连续配置，满足所需席数。", "no_binding", 409)
        use_prompt = bool(data.get("usePrompt", False))
        use_refs = bool(data.get("useRefs", False))
        refs_seats = data.get("refsSeats", "seat2_plus")
        max_side = int(data.get("maxSide", 1024))
        ref_max_side = int(data.get("refMaxSide", 1024))
        require_all_seats = bool(data.get("requireAllSeats", False))
        rubric1 = data.get("rubric", "")
        rubrics_raw = (
            rubric1,
            (data.get("rubric2") or "").strip() or rubric1,
            (data.get("rubric3") or "").strip() or rubric1,
        )
        seats = []
        for idx, mk in enumerate(model_keys, 1):
            m = setting(self.db, tx, "model", mk)
            c = setting(self.db, tx, "connection", m["connection"])
            check(c["enabled"] and m["enabled"] and self.configured(c),
                  f"评委席位 {idx} 的服务商或模型未启用或缺少 API Key。", "disabled", 409)
            self._check_judge_model(m, c)
            jp_id = self.judge_permission_id(c["id"])
            jp = setting(self.db, tx, "judge_permission", jp_id, optional=True)
            check(
                jp is not None and jp["enabled"] and jp.get("allowCandidates", False)
                and jp["connectionRev"] == c["rev"] and jp["vault"] == self.vault,
                f"服务商「{c['name']}」缺少独立的视觉评审许可（生图素材许可不自动扩展为评审许可）。",
                "judge_denied",
                409,
            )
            url = transport.target(c["base"], "judge", m["modelId"], c["protocol"])
            local_ep = bool(c.get("localEndpoint"))
            proxy_mode = "direct" if local_ep else net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
            send_refs = use_refs and _seat_sends_refs(refs_seats, idx)
            check(not send_refs or jp.get("allowReferences"),
                  f"评委席位 {idx} 未获参考图对照许可。", "judge_denied", 409)
            seats.append(dict(
                seat=f"model_seat_{idx}",
                seatIndex=idx,
                protocol=c["protocol"],
                connection=c["id"],
                connectionRev=c["rev"],
                connectionName=c["name"],
                localEndpoint=local_ep,
                target=url,
                timeout=c["timeout"],
                environment=c["environment"],
                keyRef=c["credential"][:8],
                modelRef=m["id"],
                modelRev=m["rev"],
                model=m["modelId"],
                modelName=m["name"],
                proxyMode=proxy_mode,
                proxyHost=c.get("proxyHost", "127.0.0.1"),
                proxyPort=0 if local_ep else c.get("proxyPort", 0),
                judgePermissionRev=jp["rev"],
                rubric=rubrics_raw[idx - 1],
                sendRefs=send_refs,
            ))
        return dict(
            node=n["id"],
            kind="judge",
            reviewStage=data.get("reviewStage", "main"),
            test=bool(self.ca),
            protocol=seats[0]["protocol"],
            connection=seats[0]["connection"],
            connectionRev=seats[0]["connectionRev"],
            connectionName=seats[0]["connectionName"],
            localEndpoint=seats[0]["localEndpoint"],
            target=seats[0]["target"],
            timeout=sum(s["timeout"] for s in seats),
            environment=seats[0]["environment"],
            modelRef=seats[0]["modelRef"],
            modelRev=seats[0]["modelRev"],
            model=seats[0]["model"],
            modelName=seats[0]["modelName"],
            rubric=rubric1,
            usePrompt=use_prompt,
            applyAcgPatches=bool(data.get("applyAcgPatches", True)),
            useRefs=use_refs,
            refsSeats=refs_seats,
            maxSide=max_side,
            refMaxSide=ref_max_side,
            requireAllSeats=require_all_seats,
            judgeDynamicRefs=use_refs,
            seats=seats,
            refs=[],
            size="",
            quality="",
            aspect_ratio="",
            image_size="",
            prefix="",
            pattern="{text}",
            field="text",
            system="",
            contextKeys=[],
        )

    def _resolve_repair(self, tx, n):
        data = n["data"]
        preset_key = data.get("preset", "")
        model_key = data.get("model", "")
        if preset_key:
            p = setting(self.db, tx, "preset", preset_key)
            check(p["enabled"], "返修所选预设已停用。", "disabled", 409)
            m = setting(self.db, tx, "model", model_key or p["model"])
        elif model_key:
            p = dict(id="", rev=0, name="", prefix="", purpose="", enabled=True)
            m = setting(self.db, tx, "model", model_key)
        else:
            fail("开启有界返修时，请先选择一个图像编辑模型。", "no_binding", 409)
        c = setting(self.db, tx, "connection", m["connection"])
        check(c["enabled"] and m["enabled"] and self.configured(c),
              "返修服务商或模型未启用，或尚未填写 API Key。", "disabled", 409)
        check(m["capability"] in ("image", "edit"), "有界返修需要选择支持参考图编辑的生图模型。", "capability")
        check(m.get("protocol", capabilities.OPENAI) == c["protocol"],
              "服务商协议已变化，请重新选择模型。", "capability", 409)
        params, sources = capabilities.resolve(m, p, data)
        card = capabilities.describe(m)
        check(card["max_refs"] >= 1, "返修模型至少需要支持 1 张底图输入。", "provider_refs")
        url = transport.target(c["base"], "edit", m["modelId"], c["protocol"])
        local_ep = bool(c.get("localEndpoint"))
        proxy_mode = "direct" if local_ep else net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
        use_refs = bool(data.get("useRefs", True))
        rep_prefix = "\n\n".join(x for x in (p["prefix"], (data.get("repairPrefix") or "").strip()) if x)
        repair_spec = dict(
            node=n["id"],
            subkind="repair",
            conditional=True,
            kind="edit",
            dynamicRefs=use_refs,
            useDraft=True,
            draftOrder="draft-first",
            test=bool(self.ca),
            protocol=c["protocol"],
            connection=c["id"],
            connectionRev=c["rev"],
            connectionName=c["name"],
            localEndpoint=local_ep,
            send_b64_format=bool(m.get("send_b64_format", False)),
            target=url,
            controls=card,
            parameterSources=sources,
            referenceLabels=[],
            timeout=c["timeout"],
            environment=c["environment"],
            keyRef=c["credential"][:8],
            modelRef=m["id"],
            modelRev=m["rev"],
            model=m["modelId"],
            modelName=m["name"],
            preset=preset_key,
            presetRev=p["rev"],
            presetName=p["name"] or m["name"],
            purpose=p["purpose"],
            proxyMode=proxy_mode,
            proxyHost=c.get("proxyHost", "127.0.0.1"),
            proxyPort=0 if local_ep else c.get("proxyPort", 0),
            **params,
            prefix=rep_prefix,
            pattern="{text}",
            field="text",
            system="",
            contextKeys=[],
            refs=[],
        )

        rejudge_spec = None
        rej_model_key = (data.get("rejudgeModel") or "").strip()
        if rej_model_key:
            rm = setting(self.db, tx, "model", rej_model_key)
            rc = setting(self.db, tx, "connection", rm["connection"])
            check(rc["enabled"] and rm["enabled"] and self.configured(rc),
                  "返修复审评委的服务商或模型未启用。", "disabled", 409)
            self._check_judge_model(rm, rc)
            jp = setting(self.db, tx, "judge_permission", self.judge_permission_id(rc["id"]), optional=True)
            check(
                jp is not None and jp["enabled"] and jp.get("allowCandidates", False)
                and jp["connectionRev"] == rc["rev"] and jp["vault"] == self.vault,
                f"复审服务商「{rc['name']}」缺少独立的视觉评审许可。",
                "judge_denied",
                409,
            )
            r_local = bool(rc.get("localEndpoint"))
            check(not use_refs or jp.get("allowReferences"), "返修复审未获参考图对照许可。", "judge_denied", 409)
            r_proxy = "direct" if r_local else net_proxy.normalize_mode(rc.get("proxyMode"), rc.get("proxyPort", 0))
            rejudge_spec = dict(
                node=n["id"],
                subkind="rejudge",
                conditional=True,
                kind="judge",
                seat="rejudge_seat_1",
                seatIndex=1,
                test=bool(self.ca),
                protocol=rc["protocol"],
                connection=rc["id"],
                connectionRev=rc["rev"],
                connectionName=rc["name"],
                localEndpoint=r_local,
                target=transport.target(rc["base"], "judge", rm["modelId"], rc["protocol"]),
                timeout=rc["timeout"],
                environment=rc["environment"],
                keyRef=rc["credential"][:8],
                modelRef=rm["id"],
                modelRev=rm["rev"],
                model=rm["modelId"],
                modelName=rm["name"],
                proxyMode=r_proxy,
                proxyHost=rc.get("proxyHost", "127.0.0.1"),
                proxyPort=0 if r_local else rc.get("proxyPort", 0),
                judgePermissionRev=jp["rev"],
                rubric=(data.get("rejudgeRubric") or "").strip() or "核对返修缺陷是否已消除，返回 0-100 分 JSON。",
                sendRefs=use_refs,
                refs=[],
            )

        return dict(
            node=n["id"],
            kind="repair",
            useRefs=use_refs,
            test=bool(self.ca),
            protocol=repair_spec["protocol"],
            connection=repair_spec["connection"],
            connectionRev=repair_spec["connectionRev"],
            connectionName=repair_spec["connectionName"],
            localEndpoint=repair_spec["localEndpoint"],
            target=repair_spec["target"],
            timeout=repair_spec["timeout"] + (rejudge_spec["timeout"] if rejudge_spec else 0),
            environment=repair_spec["environment"],
            modelRef=repair_spec["modelRef"],
            modelRev=repair_spec["modelRev"],
            model=repair_spec["model"],
            modelName=repair_spec["modelName"],
            preset=preset_key,
            repairSpec=repair_spec,
            rejudgeSpec=rejudge_spec,
            refs=[],
            size=repair_spec.get("size", ""),
            quality=repair_spec.get("quality", ""),
            aspect_ratio=repair_spec.get("aspect_ratio", ""),
            image_size=repair_spec.get("image_size", ""),
            prefix="",
            pattern="{text}",
            field="text",
            system="",
            contextKeys=[],
        )

    def _resolve(self, tx, n, refs):
        if n["type"] == PREFIX + "VisionJudge":
            return self._resolve_judge(tx, n)
        if n["type"] == PREFIX + "BoundedRepair":
            return self._resolve_repair(tx, n)
        data = n["data"]
        preset_key = data.get("preset", "")
        model_key = data.get("model", "")
        if preset_key:
            p = setting(self.db, tx, "preset", preset_key)
            check(p["enabled"], "所选预设已停用。", "disabled", 409)
            m = setting(self.db, tx, "model", model_key or p["model"])
        elif model_key:
            p = dict(id="", rev=0, name="", prefix="", purpose="", enabled=True)
            m = setting(self.db, tx, "model", model_key)
        else:
            fail("请先为该节点选择一个模型。", "no_binding", 409)
        c = setting(self.db, tx, "connection", m["connection"])
        check(c["enabled"] and m["enabled"] and self.configured(c),
              "所选服务商或模型未启用，或尚未填写 API Key。", "disabled", 409)
        is_llm = n["type"] == PREFIX + "LLM"
        llm_use_refs = is_llm and bool(data.get("useRefs", False))
        llm_use_image = is_llm and bool(data.get("useImage", False))
        dynamic_refs = (n["type"] == PREFIX + "Generate" and data.get("refMode") == "port") or llm_use_refs
        require_refs = bool(data.get("requireRefs", False)) if (n["type"] == PREFIX + "Generate" and dynamic_refs) else False
        use_draft = n["type"] == PREFIX + "Generate" and bool(data.get("useDraft", False))
        bypass_on_acg_face_skip = use_draft and bool(data.get("bypassOnAcgFaceSkip", False))
        use_mask = n["type"] == PREFIX + "Generate" and bool(data.get("useMask", False))
        draft_order = data.get("draftOrder", "draft-first") if use_draft else "draft-first"
        inline_role_labels = n["type"] == PREFIX + "Generate" and bool(data.get("inlineRoleLabels", False))
        seed_val = int(data.get("seed", -1)) if n["type"] == PREFIX + "Generate" else -1
        negative_prompt = (data.get("negativePrompt") or "").strip() if n["type"] == PREFIX + "Generate" else ""

        temperature = None
        if is_llm:
            t_raw = str(data.get("temperature", "")).strip()
            if t_raw != "":
                try:
                    temperature = float(t_raw)
                except ValueError:
                    fail("采样温度须为 0.0–2.0 之间的数字。", "bad_number")
                check(0.0 <= temperature <= 2.0, "采样温度须在 0.0–2.0 范围内。", "bad_number")

        if is_llm:
            kind = "vision_text" if (llm_use_refs or llm_use_image) else "text"
            check(m["capability"] == "text", "LLM 改写节点需要选择文字/多模态模型。", "capability")
        else:
            kind = "edit" if (refs or require_refs or use_draft or use_mask) else "image"
            check(m["capability"] in ("image", "edit"), "图像生成节点需要选择生图模型。", "capability")
        check(m.get("protocol", capabilities.OPENAI) == c["protocol"],
              "服务商协议已变化，请重新选择模型。", "capability", 409)
        dynamic = data.get("aspect_ratio") == "upstream"
        check(not dynamic or c["protocol"] == capabilities.GOOGLE,
              "动态画幅绑定当前仅支持 Gemini 原生图像模型。", "capability")
        overrides = dict(data, aspect_ratio="") if dynamic else data
        if dynamic:
            overrides["aspect_ratio"] = next((r for r in m.get("aspect_ratios", [""]) if r), "1:1")
        params, sources = capabilities.resolve(m, p, overrides)
        card = capabilities.describe(m)
        if kind == "edit" and not dynamic_refs:
            static_total = len(refs) + (1 if use_draft else 0) + (1 if (use_mask and c["protocol"] == capabilities.GOOGLE) else 0)
            check(static_total <= card["max_refs"],
                  f"该模型最多支持 {card['max_refs']} 张参考图（含上游底图）。", "provider_refs")
        try:
            url = transport.target(c["base"], kind, m["modelId"], c["protocol"])
        except transport.TransportError as err:
            fail(err.message, err.code)
        local_ep = bool(c.get("localEndpoint"))
        proxy_mode = "direct" if local_ep else net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
        static_purposes = (
            (["draft", *(r["purpose"] for r in refs)] if draft_order == "draft-first"
             else [*(r["purpose"] for r in refs), "draft"])
            if use_draft else [r["purpose"] for r in refs]
        )
        prompt_prefix = (data.get("promptPrefix") or "").strip() if n["type"] == PREFIX + "Generate" else ""
        combined_prefix = "\n\n".join(part for part in (p["prefix"], prompt_prefix) if part)
        spec = dict(
            node=n["id"],
            kind=kind,
            dynamicRefs=dynamic_refs,
            requireRefs=require_refs,
            useDraft=use_draft,
            bypassOnAcgFaceSkip=bypass_on_acg_face_skip,
            draftOrder=draft_order,
            useMask=use_mask,
            inlineRoleLabels=inline_role_labels,
            seed=seed_val,
            negativePrompt=negative_prompt,
            useRefs=llm_use_refs,
            useImage=llm_use_image,
            visionMaxSide=int(data.get("visionMaxSide", 1024)) if is_llm else 1024,
            temperature=temperature,
            localEndpoint=local_ep,
            send_b64_format=bool(m.get("send_b64_format", False)),
            test=bool(self.ca),
            protocol=c["protocol"],
            connection=c["id"],
            connectionRev=c["rev"],
            connectionName=c["name"],
            target=url,
            controls=card,
            parameterSources=sources,
            referenceLabels=(gemini.reference_labels(static_purposes)
                             if c["protocol"] == capabilities.GOOGLE and static_purposes else []),
            timeout=c["timeout"],
            environment=c["environment"],
            keyRef=c["credential"][:8],
            modelRef=m["id"],
            modelRev=m["rev"],
            model=m["modelId"],
            modelName=m["name"],
            preset=preset_key,
            presetRev=p["rev"],
            presetName=p["name"] or m["name"],
            purpose=p["purpose"],
            proxyMode=proxy_mode,
            proxyHost=c.get("proxyHost", "127.0.0.1"),
            proxyPort=0 if local_ep else c.get("proxyPort", 0),
            **params,
            prefix=combined_prefix,
            pattern=data.get("pattern", "{text}"),
            field=data.get("field", "text"),
            system=data.get("instruction", ""),
            contextKeys=outbound.context_keys(data),
            refs=refs,
        )
        if data.get("skill"):
            item = setting(self.db, tx, "skill", data["skill"])
            check(item["enabled"], "所选 Skill 已停用。", "skill_disabled", 409)
            spec["skill"] = item
            dest = "system" if kind in ("text", "vision_text") else "prefix"
            spec[dest] = "\n\n".join(part for part in (spec[dest], item["content"]) if part)
        if kind in ("text", "vision_text"):
            spec.update(readDownstream=data["readDownstream"], schema=structure.schema(data))
        for ref in refs:
            perm = self._permission_for(tx, ref, c, explicit_required=True)
            ref["permissionRev"] = perm["rev"]
        return spec

    def _permission_for(self, tx, ref, conn, *, explicit_required=True, for_judge=False):
        """Check material outbound permission.

        Order of precedence:
        1. If derived image carries `provenance`, EVERY source material must be authorized.
        2. Explicit per-material revocation (`enabled=False`) ALWAYS denies immediately.
        3. Explicit per-material grant (`enabled=True`, matching connectionRev & vault & sha256) authorizes.
        4. Standing `world_permission` (`scopeType: "entity"|"world"`) authorizes ONLY `default`/`adopted`
           semantic bindings (NEVER `candidate` or `retired`), and respects `allowJudge` when `for_judge=True`.
        """
        if ref.get("provenance"):
            revs = [
                self._permission_for(tx, src, conn, explicit_required=explicit_required, for_judge=for_judge)["rev"]
                for src in ref["provenance"]
            ]
            return {"rev": max(revs, default=0)}

        mid = ref.get("id") or ref.get("material_id")
        mver = ref.get("version") or ref.get("material_version")
        label = ref.get("label", mid)
        key = self.permission_id(conn["id"], mid, mver)
        permission = setting(self.db, tx, "permission", key, optional=True)
        if permission is not None and not permission["enabled"]:
            fail(f"参考图「{label} v{mver}」已显式禁止发往 {conn['name']}。", "material_denied", 409)

        img_sha = ref["image"]["sha256"]
        src_sha = ref.get("sourceSha256") or img_sha
        if (
            permission is not None
            and permission["enabled"]
            and permission["connectionRev"] == conn["rev"]
            and permission["vault"] == self.vault
            and permission["sha256"] in (img_sha, src_sha)
            and (permission["purpose"] == ref["purpose"] or bool(ref.get("binding_id")))
        ):
            return {"rev": permission["rev"]}

        if explicit_required:
            # Check standing entity/world consent for adopted/default semantic bindings
            bind_id = ref.get("binding_id")
            if bind_id:
                b = semantics.get_binding(self.db, tx, bind_id, optional=True)
                if b is not None and b["status"] in ("default", "adopted"):
                    ent = semantics.get_entity(self.db, tx, b["entity_id"], optional=True)
                    if ent is not None and ent.get("enabled", True):
                        for wp in latest(self.db, tx, "world_permission"):
                            if not (
                                wp.get("enabled")
                                and wp.get("connection") == conn["id"]
                                and wp.get("connectionRev") == conn["rev"]
                                and wp.get("vault") == self.vault
                            ):
                                continue
                            if for_judge and not wp.get("allowJudge", True):
                                continue
                            st, tgt = wp.get("scopeType"), wp.get("scopeTarget")
                            if (st == "entity" and tgt == ent["id"]) or (
                                st == "world" and tgt in (ent["world_id"], "*")
                            ):
                                return {"rev": wp["rev"]}
            fail(
                f"参考图「{label} v{mver}」没有发往 {conn['name']} 的有效许可。请到模型与设置 → 素材与 Skill → 外发范围核对这一版与接收方。",
                "material_denied",
                409,
            )
        return {"rev": permission["rev"] if permission else 0}

    def snapshot(self, graph, *, stop=None):
        nodes = {n["id"]: n for n in graph["nodes"]}
        refs, frozen, providers = {}, {}, {}
        links = {(e["target"], e["targetHandle"]): e["source"] for e in graph["edges"]}
        stage = {}
        if stop is not None:
            check(
                isinstance(stop, str)
                and stop in nodes
                and nodes[stop]["type"] in (PREFIX + "LLM", PREFIX + "Generate"),
                "分步运行只能停在 LLM 或图像生成节点。",
                "partial",
            )
            parents_of: dict[str, list[str]] = {}
            for e in graph["edges"]:
                parents_of.setdefault(e["target"], []).append(e["source"])
            seen = {stop}
            stack = [stop]
            while stack:
                cur = stack.pop()
                for src in parents_of.get(cur, ()):
                    if src not in seen:
                        seen.add(src)
                        stack.append(src)
            path = [n["id"] for n in graph["nodes"] if n["id"] in seen]
            pending = [k for k, n in nodes.items() if _is_external_node(n) and k not in seen]
            stage = dict(target=stop, path=path, skipped=pending)
        scope = {k: n for k, n in nodes.items() if not stage or k in stage["path"]}
        wiring = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"]) for e in graph["edges"]}
        metadata = contracts.needs(nodes, scope, wiring)
        work = dict(scope)
        for dest in sorted(metadata):
            work[dest] = nodes[dest]
            for port_name in ("text", "refs"):
                src = links.get((dest, port_name))
                if src in nodes and nodes[src]["type"] == PREFIX + "Materials":
                    work[src] = nodes[src]
        current = None
        limits = None
        try:
            with self.db.tx(False) as tx:
                prefs = self.get_preferences(tx)
                valve = prefs["safetyValve"]
                max_model_nodes = int(valve.get("maxModelNodes", 12))
                for current, n in work.items():
                    if n["type"] == PREFIX + "Materials":
                        group = []
                        for key, version, purpose in outbound.selection(n["data"]["selection"]):
                            mat = material(self.db, tx, key, version)
                            self.check_material(mat)
                            group.append(dict(mat, purpose=purpose))
                        check(sum(m["image"]["bytes"] for m in group) <= 64 * 1024 * 1024,
                              "参考图合计体积超过 64 MiB。", "image_size")
                        for e in graph["edges"]:
                            if e["source"] != current:
                                continue
                            if e["sourceHandle"] == "text":
                                check(
                                    nodes[e["target"]]["type"] == PREFIX + "Generate",
                                    "参考图节点的文本输出请连接到图像生成节点（分流请启用有序参考端口 refs）。",
                                    "capability",
                                )
                        refs[current] = group
                    elif n["type"] == PREFIX + "FixedText":
                        frozen[current] = self._source(tx, n["data"]["source"], n["data"]["sourceHash"], n["data"])
                    elif (n["type"] == PREFIX + "LLM" and n["data"].get("pinnedAction")
                          and n["data"].get("pinnedHash")):
                        frozen[current] = self._source(
                            tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"], n["data"], strict_trace=False
                        )
                    elif (n["type"] == PREFIX + "Generate" and n["data"].get("pinnedAction")
                          and n["data"].get("pinnedHash")):
                        frozen[current] = self._source_image(
                            tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"]
                        )
                for current, n in work.items():
                    if _is_external_node(n) and current not in frozen:
                        group = [dict(r) for r in refs.get(links.get((current, "text")), [])]
                        providers[current] = self._resolve(tx, n, group)
                contracts.compile_contracts(nodes, wiring, providers, frozen)
                if metadata:
                    stage["read"] = {k: providers.pop(k) for k in sorted(metadata) if k in providers}
                    refs = {k: v for k, v in refs.items() if k in scope}
                check(
                    len(providers) <= max_model_nodes,
                    f"单次最多包含 {max_model_nodes} 个模型节点（可在安全阀调高上限）。",
                    "limits",
                )
                if providers:
                    limits = {
                        "maxRunImages": int(valve.get("maxRunImages", 6)),
                        "maxRunActions": int(valve.get("maxRunActions", 16)),
                        "maxModelNodes": max_model_nodes,
                    }
        except Fault as error:
            location = error.body.setdefault("node", current)
            error.body["error"] = f"{location}：{error}"
            raise
        return {
            k: v
            for k, v in (
                ("providers", providers),
                ("materials", refs),
                ("frozen", frozen),
                ("stage", stage),
                ("limits", limits),
            )
            if v
        }

    def _option_enabled(self, tx, kind, key, revision, *, publishing):
        """A frozen release keeps its settings, but re-enabling a disabled preset cannot revive its grant."""
        current = setting(self.db, tx, kind, key)
        if not current["enabled"] or current["rev"] < revision:
            return False
        if current["rev"] == revision:
            return True
        if publishing:
            return False
        expected = revision
        for raw in tx.execute(
            "SELECT * FROM provider_settings WHERE kind=? AND id=? AND rev>=? AND rev<? ORDER BY rev",
            (kind, key, revision, current["rev"]),
        ):
            option = verified(self.db, "provider_settings", raw)
            if option["rev"] != expected or not parse(option["payload"]).get("enabled"):
                return False
            expected += 1
        return expected == current["rev"]

    def _still_valid(self, tx, spec, *, publishing=False):
        if spec.get("kind") == "repair":
            conn = self._still_valid(tx, spec["repairSpec"], publishing=publishing)
            if spec.get("rejudgeSpec"):
                rj = spec["rejudgeSpec"]
                rc = setting(self.db, tx, "connection", rj["connection"])
                rm = setting(self.db, tx, "model", rj["modelRef"])
                check(
                    rc["enabled"] and rm["enabled"] and self.configured(rc)
                    and rc["id"] == rm["connection"] and rj["model"] == rm["modelId"]
                    and rc["rev"] == rj["connectionRev"] and rm["rev"] == rj["modelRev"]
                    and rj["environment"] == self.environment and rj["protocol"] == rc["protocol"],
                    "返修复审评委的服务商或模型已变化，请重新核对。", "disabled", 409,
                )
                jp = setting(self.db, tx, "judge_permission", self.judge_permission_id(rc["id"]), optional=True)
                check(
                    jp is not None and jp["enabled"] and jp.get("allowCandidates", False)
                    and jp["connectionRev"] == rc["rev"] and jp["vault"] == self.vault
                    and jp["rev"] == rj["judgePermissionRev"],
                    f"服务商「{rc['name']}」的视觉评审许可已撤销。", "judge_denied", 409,
                )
                if rj.get("sendRefs"):
                    check(jp.get("allowReferences"), "返修复审的参考图对照许可已撤销。", "judge_denied", 409)
                    for ref in rj.get("refs", []):
                        self._permission_for(tx, ref, rc, explicit_required=True, for_judge=True)
            return conn
        if spec.get("kind") == "judge":
            seats = [spec] if spec.get("subkind") == "rejudge" else spec.get("seats", [])
            check(bool(seats), "评委席位不能为空。", "judge_denied", 409)
            for s in seats:
                c = setting(self.db, tx, "connection", s["connection"])
                m = setting(self.db, tx, "model", s["modelRef"])
                check(
                    c["enabled"] and m["enabled"] and self.configured(c)
                    and c["id"] == m["connection"] and s["model"] == m["modelId"]
                    and c["rev"] == s["connectionRev"] and m["rev"] == s["modelRev"]
                    and s["environment"] == self.environment and s["protocol"] == c["protocol"],
                    "视觉评委的服务商或模型已变化，请重新核对。", "disabled", 409,
                )
                jp = setting(self.db, tx, "judge_permission", self.judge_permission_id(c["id"]), optional=True)
                check(jp is not None and jp["enabled"] and jp.get("allowCandidates", False)
                      and jp["connectionRev"] == c["rev"] and jp["vault"] == self.vault
                      and jp["rev"] == s["judgePermissionRev"],
                      f"服务商「{c['name']}」的视觉评审许可已撤销。", "judge_denied", 409)
                if s.get("sendRefs"):
                    check(jp.get("allowReferences"), "视觉评委的参考图对照许可已撤销。", "judge_denied", 409)
                    for ref in spec.get("refs", []):
                        self._permission_for(tx, ref, c, explicit_required=True, for_judge=True)
                if spec.get("pixelSources"):
                    check(jp.get("allowReferences"), "候选包含本机素材，请核对该席的对照许可。", "judge_denied", 409)
                    for ref in spec["pixelSources"]:
                        self._permission_for(tx, ref, c, explicit_required=True, for_judge=True)
            return setting(self.db, tx, "connection", spec["connection"])
        if spec.get("skill"):
            # This is authored text sent verbatim. Its consent ends with the
            # exact revision, even when the previous release remains readable.
            check(self._option_enabled(tx, "skill", spec["skill"]["id"], spec["skill"]["rev"],
                                       publishing=True),
                  "绑定的 Skill 已变化或曾停用，请重新试跑并授权。", "skill_changed", 409)
        c = setting(self.db, tx, "connection", spec["connection"])
        m = setting(self.db, tx, "model", spec["modelRef"])
        if spec.get("preset"):
            check(self._option_enabled(tx, "preset", spec["preset"], spec["presetRev"], publishing=publishing),
                  "所选预设已变化或曾停用，请重新试跑并授权。", "disabled", 409)
        check(
            c["enabled"] and m["enabled"] and self.configured(c)
            and c["id"] == m["connection"]
            and spec["model"] == m["modelId"]
            and spec["environment"] == self.environment
            and spec["protocol"] == c["protocol"]
            and c["rev"] == spec["connectionRev"] and m["rev"] == spec["modelRev"],
            "服务商或模型配置已变化，请重新检查。", "disabled", 409,
        )
        for ref in spec.get("refs", []):
            self._permission_for(tx, ref, c, explicit_required=True)
        for ref in spec.get("pixelSources", []):
            self._permission_for(tx, ref, c, explicit_required=True)
        return c

    def check_frozen(self, bundle):
        for key, old in bundle["lock"].get("frozen", {}).items():
            n = next(n for n in bundle["graph"]["nodes"] if n["id"] == key)
            with self.db.tx(False) as tx:
                if n["type"] == PREFIX + "FixedText":
                    check(self._source(tx, n["data"]["source"], n["data"]["sourceHash"], n["data"]) == old,
                          "固定输出记录已变化。", "fixed_input", 409)
                elif n["type"] == PREFIX + "Generate":
                    check(self._source_image(tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"]) == old,
                          "节点固定图像已变化。", "fixed_input", 409)
                else:
                    check(self._source(tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"],
                                       n["data"], strict_trace=False) == old,
                          "节点固定输出已变化。", "fixed_input", 409)

    def preflight(self, item):
        stop = self.stop_at(item["id"]) if item["mode"] == "step" else None
        order_res = item.get("orderResolution")
        impact = self.projection(item["bundle"], item["body"], stop, resolution=order_res)
        for part in impact["actions"]:
            try:
                for ref in (*part.get("refs", []), *part.get("pixelSources", [])):
                    self.check_material(ref)
                with self.db.tx(False) as tx:
                    self._live(tx, item["id"])
                    conn = self._still_valid(tx, part)
                    self.secret(tx, conn)
                    if part.get("kind") == "judge":
                        for seat in part["seats"]:
                            self.secret(tx, setting(self.db, tx, "connection", seat["connection"]))
                    if part.get("kind") == "repair" and part.get("rejudgeSpec"):
                        rc = setting(self.db, tx, "connection", part["rejudgeSpec"]["connection"])
                        self.secret(tx, rc)
            except Fault as err:
                err.body["node"] = part["node"]
                raise
        if order_res:
            has_rs = any(n["type"] == PREFIX + "RefsSelect" for n in item["bundle"]["graph"]["nodes"])
            conn_ids, _, _, _ = semantic_consumers(
                item["bundle"]["lock"].get("providers", {}), has_refs_select=has_rs
            )
            with self.db.tx(False) as tx:
                all_conns = [setting(self.db, tx, "connection", cid) for cid in conn_ids]
                semantics.check_live_revocations(self.db, tx, order_res, all_conns, archive=self.archive)

    @staticmethod
    def projection(bundle, body, stop=None, *, resolution=None):
        return outbound.project(bundle["graph"], bundle["lock"], body, stop, resolution=resolution)

    def estimate(self, doc, bundle, body, stop, *, resolution=None):
        impact = self.projection(bundle, body, stop, resolution=resolution)
        prefix = str(int(time.time()) + 600) + "." + uid()
        # Crop validation reads its signed parent using a separate read transaction.
        # Include inputs from history, selector ports and locally composited pixels.
        for action in impact["actions"]:
            try:
                for ref in (*action.get("refs", []), *action.get("pixelSources", [])):
                    self.check_material(ref)
            except Fault as problem:
                problem.body.setdefault("node", action["node"])
                raise
        with self.db.tx(False) as tx:
            for action in impact["actions"]:
                if action["kind"] in ("judge", "repair") or action.get("pixelSources") or action.get("refs"):
                    try:
                        self._still_valid(tx, action, publishing=True)
                    except Fault as problem:
                        problem.body.setdefault("node", action["node"])
                        raise
            token = prefix + "." + self._sign(tx, doc["id"], doc["rev"], bundle, body, prefix, stop,
                                               resolution, impact)
        return dict(
            impact,
            approval=token,
            expires=int(prefix.split(".")[0]),
            test=bool(self.ca),
            flow=doc["id"],
            rev=doc["rev"],
            seal=bundle["seal"],
        )

    def _consents(self, tx, spec):
        """Pin every receiving connection, including seats other than the primary recipient."""
        stamps = {}

        def pin(kind, key):
            version = setting(self.db, tx, kind, key, optional=True)
            stamps[kind + ":" + key] = version["rev"] if version else 0

        def material_grant(ref):
            sources = ref.get("provenance")
            if sources:
                for child in sources:
                    material_grant(child)
                return
            conn = spec["connection"]
            mid = ref.get("id") or ref.get("material_id")
            mver = ref.get("version") or ref.get("material_version")
            pin("permission", self.permission_id(conn, mid, mver))
            if ref.get("binding_id"):
                binding = semantics.get_binding(self.db, tx, ref["binding_id"], optional=True)
                if binding:
                    entity = semantics.get_entity(self.db, tx, binding["entity_id"], optional=True)
                    if entity:
                        for mode, target in (("entity", entity["id"]), ("world", entity["world_id"]), ("world", "*")):
                            pin("world_permission", self.world_permission_id(conn, mode, target))

        if spec["kind"] != "judge" or spec.get("sendRefs"):
            for ref in spec.get("refs", []):
                material_grant(ref)
        for ref in spec.get("pixelSources", []):
            material_grant(ref)
        return stamps

    def _live_modules(self, tx, lock):
        revisions = {}
        pending = list(lock.get("modules", {}).values())
        while pending:
            record = pending.pop()
            key = record["id"]
            current = setting(self.db, tx, "custom_module", key)
            check(current["enabled"], "绑定的子工作流已停用，请核对后重新试跑。", "module_disabled", 409)
            revisions[key] = current["rev"]
            pending.extend(record.get("nested", {}).values())
        return revisions

    def _continuity(self, tx, grant, lock):
        """A later re-grant must not silently reactivate a previously withdrawn public consent."""
        modules = self._live_modules(tx, lock)
        scope = lock.get("releaseScope") or {}
        static = lock.get("materials") or {}
        binding = parse(grant["binding"])
        exact = binding.get("materialPermissions")
        public_materials = grant["scope"] == "api" and (static or scope or exact)
        if not (modules or public_materials):
            return
        boundary = binding.get("authorizationEvent")
        check(type(boundary) is int, "缺少授权时的修订记录，请重新试跑并授权。", "not_authorized", 409)
        changes = tx.execute(
            "SELECT * FROM provider_events WHERE seq>? AND event IN ('permission','world_permission','custom_module')",
            (boundary,),
        ).fetchall()
        if not changes:
            return
        recipients = {action["connection"] for spec in lock["providers"].values()
                      for _, action in _action_specs(spec)}
        judges = {act["connection"] for spec in lock["providers"].values() for _, act in _action_specs(spec)
                  if act["kind"] == "judge"}
        fixed = {(r["id"], r["version"]) for group in static.values() for r in group}
        dynamic = scope.get("scopeMode") == "world_adopted"
        for change in changes:
            event = verified(self.db, "provider_events", change)
            what, key, edit = event["event"], event["target"], parse(event["details"])
            if what == "custom_module":
                check(edit["enabled"] or key not in modules,
                      "已授权的子工作流曾被停用，请重新试跑并授权。", "module_disabled", 409)
                continue
            if not public_materials or (what == "permission" and edit["enabled"]):
                continue
            raw = tx.execute("SELECT * FROM provider_settings WHERE kind=? AND id=? AND rev=?",
                             (what, key, edit["rev"])).fetchone()
            check(raw, "素材授权履历缺失，请重新授权。", "material_denied", 409)
            rec = parse(verified(self.db, "provider_settings", raw)["payload"])
            conn = rec["connection"]
            if conn not in recipients:
                continue
            if what == "permission":
                mid, version = rec["material"], rec["version"]
                # Retain the conservative check for previously signed records.
                # A filtered-out input or a text-only recipient isn't a static image grant.
                affected = (key in exact if exact is not None else (mid, version) in fixed)
                affected = affected or f"{mid}@{version}" in scope.get("materials", {})
                if dynamic and not affected:
                    # A standing wardrobe can acquire new approved versions after publication.
                    live = semantics.build_live_scope(self.db, tx)
                    affected = any(b["material_id"] == mid and b["material_version"] == version
                                   and live["entities"].get(b["entity_id"], {}).get("world_id") in scope["allowedWorlds"]
                                   for b in live["bindings"].values())
            else:
                if rec["enabled"] and (rec.get("allowJudge", True) or conn not in judges):
                    continue
                group, target = rec["scopeType"], rec["scopeTarget"]
                affected = any(k.startswith(conn+":") and v.get("via") == f"standing:{group}:{target}"
                               for k, v in scope.get("consents", {}).items())
                if dynamic:
                    if group == "world":
                        affected = target == "*" or target in scope["allowedWorlds"]
                    else:
                        entity = semantics.build_live_scope(self.db, tx)["entities"].get(target)
                        affected = bool(entity and entity["world_id"] in scope["allowedWorlds"])
            check(not affected, "发布范围内的素材外发许可曾被撤回，请重新试跑并授权。", "material_denied", 409)

    def _sign(self, tx, flow, rev, bundle, body, prefix, stop, resolution, impact):
        versions = {node: self._consents(tx, spec)
                    for part in impact["actions"] for node, spec in _action_specs(part)}
        return self.db.sign(
            "single-use", [self.session, self.vault, prefix, flow, rev, bundle["seal"], body, stop, resolution,
                           versions, self._live_modules(tx, bundle["lock"])]
        )

    def _manual(self, tx, item, permit, impact):
        p = permit or {}
        guarded = item["mode"] == "review" or any(
            n["type"] == PREFIX + "Output" and n["data"].get("reviewed") for n in item["bundle"]["graph"]["nodes"])
        if guarded or p.get("approval"):
            check(p.get("acceptCost") == "count", "请明确确认本次外发次数，金额未知。", "cost_unknown", 409)
            check(not impact["variableOutput"] or p.get("acceptOutput") == "variable",
                  "请确认 Google 生图实际输出不确定。", "output_unknown", 409)
        prefs = self.get_preferences(tx)
        sensitive = item.get("orderResolution") is not None or any(
            part["kind"] in ("judge", "repair") or part.get("dynamicRefs") or part.get("useRefs")
            or part.get("refs") or part.get("pixelSources")
            for part in impact["actions"]
        )
        if (not guarded and not sensitive and "approval" not in p and p.get("quickRun") is True
                and prefs["confirmMode"] == "smart" and impact["count"] == 1 and impact["images"] <= 1):
            nonce = uid()
            return self._create(
                tx, nonce, "preview", item["id"], item["bundle"],
                max(impact["count"], 1), 1, int(time.time()) + 3600,
                stop=impact["stopAt"], variable=impact["variableOutput"],
            )
        token = p.get("approval")
        check(
            type(token) is str and re.fullmatch(r"[0-9]{10}\.[0-9a-f]{32}\.[0-9a-f]{64}", token),
            "请先预演或开启智能直跑模式。", "approval", 409,
        )
        prefix, mac = token.rsplit(".", 1)
        expires, nonce = prefix.split(".")
        expected = self._sign(
            tx, item["flow"], item["rev"], item["bundle"], item["body"], prefix, p.get("stopAt"),
            item.get("orderResolution"), impact
        )
        check(
            hmac.compare_digest(expected, mac) and time.time() < int(expires),
            "预演已过期，或画布、场景、参考图或授权已变更，请重新预演。", "approval", 409,
        )
        old = tx.execute("SELECT target FROM provider_grants WHERE id=?", (nonce,)).fetchone()
        if old:
            fail("该次试跑已提交，请在运行记录查看。", "approval_used", 409, run=old[0])
        return self._create(
            tx, nonce, "preview", item["id"], item["bundle"],
            max(impact["count"], 1), 1, int(time.time()) + 3600,
            stop=impact["stopAt"], variable=impact["variableOutput"],
        )

    def _probe_permissions(self, tx, version):
        """Freeze the actual material/recipient pairs inside the publication transaction."""
        providers = version["bundle"]["lock"]["providers"]
        expected = {name for part in providers.values() for name, _ in _action_specs(part)}
        keys = set()
        rows = tx.execute("SELECT * FROM external_actions WHERE run=?", (version["probe"],)).fetchall()
        for raw in rows:
            action = read_action(self.db, raw)
            check(action["node"] in expected, "试跑动作与发布路线不符。", "probe", 409)
            expected.remove(action["node"])
            spec = action["spec"]
            stamps = self._consents(tx, spec)
            check(stamps == spec.get("pinnedConsents", {}),
                  "试跑后接收方或素材授权已变化，请核对并重新试跑。", "probe", 409)
            keys.update(k.removeprefix("permission:") for k in stamps if k.startswith("permission:"))
        check(not expected, "外发动作未全部预演，请重新试跑。", "probe", 409)
        return sorted(keys)

    def _create(self, tx, key, scope, target, bundle, cap, parallel, expires, *, stop=None, variable=False,
                material_permissions=None):
        self._live_modules(tx, bundle["lock"])
        boundary = tx.execute("SELECT coalesce(max(seq),0) FROM provider_events").fetchone()[0]
        row = dict(
            id=key, scope=scope, target=target, created=utc(), expires=expires,
            cap=cap, parallel=parallel, vault=self.vault,
            binding=encode(dict(seal=bundle["seal"], stopAt=stop, cost="count", authorizationEvent=boundary,
                                materialPermissions=material_permissions,
                                output="variable" if variable else "single")),
            status="active",
        )
        store(self.db, tx, "provider_grants", row)
        self.audit(tx, key, "grant", dict(scope=scope, target=target, cap=cap, parallel=parallel, expires=expires))
        return row

    def _status(self, tx, row):
        summary = usage(tx, row["id"])
        amount = row["cap"] - sum(summary[k] for k in ("reserved", "confirmed", "unknown"))
        status = row["status"]
        if row["vault"] != self.vault:
            status = "unbound"
        elif status == "active" and row["expires"] <= time.time():
            status = "expired"
        elif status == "active" and row["scope"] == "preview":
            status = "single"
        elif status == "active" and row["scope"] == "api":
            locked = self.db._version(tx, row["target"])["bundle"]["lock"]
            try:
                self._continuity(tx, row, locked)
                for spec in locked.get("providers", {}).values():
                    self._still_valid(tx, spec)
            except Fault as err:
                if err.code not in ("disabled", "skill_changed", "judge_denied", "material_denied",
                                    "module_disabled", "not_authorized"):
                    raise
                status = "blocked"
        return dict(
            {k: v for k, v in row.items() if k not in ("binding", "vault", "status")},
            **summary,
            remaining=max(amount, 0) if status == "active" else 0,
            unused=max(amount, 0),
            variableOutput=parse(row["binding"]).get("output") == "variable",
            status=status,
        )

    def _grant(self, tx, key, bundle):
        found = tx.execute("SELECT * FROM provider_grants WHERE id=?", (key,)).fetchone()
        check(found, "缺少调用许可。", "not_authorized", 409)
        g = verified(self.db, "provider_grants", found)
        check(
            g["status"] == "active" and g["vault"] == self.vault and g["expires"] > time.time()
            and parse(g["binding"])["seal"] == bundle["seal"],
            "调用许可已停用或过期。", "not_authorized", 409,
        )
        self._continuity(tx, g, bundle["lock"])
        return g

    def _api_grant(self, tx, version, bundle, required, *, activate=False):
        valve = self.get_preferences(tx)["safetyValve"]
        check(not valve["paused"] or activate, "外部调用已暂停，可在「用量与安全阀」恢复。", "budget", 429)
        if not activate:
            used_today = today_api_count(tx)
            check(used_today + required <= valve["dailyLimit"],
                  f"已达今日调用上限（{valve['dailyLimit']} 次）。", "budget", 429)
        found = tx.execute("SELECT id FROM provider_grants WHERE scope='api' AND target=? ORDER BY rowid DESC LIMIT 1",
                           (version,)).fetchone()
        check(found, "该版本缺少公开调用许可，请重新核对后发布。", "not_authorized", 409)
        g = self._grant(tx, found["id"], bundle)
        active = tx.execute(
            "SELECT count(DISTINCT run) FROM external_actions WHERE grant_id=? AND state IN ('reserved','sending')",
            (g["id"],),
        ).fetchone()[0]
        if not activate:
            g_usage = usage(tx, g["id"])
            used_grant = sum(g_usage[k] for k in ("reserved", "confirmed", "unknown"))
            check(used_grant + required <= g["cap"], "该发布版本的授权额度已用尽。", "budget", 429)
            check(active < min(valve["maxParallel"], g["parallel"]), "当前并发已满，请稍后重试。", "concurrency", 429)
        return g

    def switch(self, tx, version, action, grant):
        bundle = version["bundle"]
        specs = bundle["lock"]["providers"]
        self.assert_current(tx)
        for spec in specs.values():
            self._still_valid(tx, spec, publishing=action == "publish")
        if action == "publish":
            check(type(grant) is dict, "外发发布需要明确批准总次数、并发和有效期。", "not_authorized", 409)
            fields(grant, ["cap", "parallel", "hours", "acceptCost", "acceptOutput"], ["cap", "parallel", "hours"])
            cap = bounded(grant["cap"], 1, 100_000, "调用上限")
            parallel = bounded(grant["parallel"], 1, 4, "并发上限")
            hours = bounded(grant["hours"], 1, 24 * 365, "有效小时数")
            check(grant.get("acceptCost") == "count", "须接受按次数限制，实际费用未知。", "cost_unknown", 409)
            variable = any(
                q["protocol"] == capabilities.GOOGLE and q["kind"] in ("image", "edit", "repair")
                for q in specs.values()
            )
            check(not variable or grant.get("acceptOutput") == "variable",
                  "须确认 Google 生图实际输出不确定。", "output_unknown", 409)
            self._create(
                tx, uid(), "api", version["id"], bundle, cap, parallel, int(time.time()) + hours * 3600,
                variable=variable, material_permissions=self._probe_permissions(tx, version),
            )
        else:
            self._api_grant(tx, version["id"], bundle, len(specs), activate=True)

    def reserve(self, tx, item, *, permit=None, resolution=None):
        bundle = item["bundle"]
        self.assert_current(tx)
        stop = (permit or {}).get("stopAt")
        impact = self.projection(bundle, item["body"], stop, resolution=resolution)
        valve = self.get_preferences(tx)["safetyValve"]
        if item["mode"] != "api":
            check(not valve["paused"], "外发已暂停。请在「用量与安全阀」核对设置。", "paused", 409)
        check(impact["count"] <= valve["maxRunActions"] and impact["images"] <= valve["maxRunImages"]
              and len(bundle["lock"]["providers"]) <= valve["maxModelNodes"],
              "本单最坏动作、绘制或模型节点数已超过当前安全阀。", "limits", 409)
        if item["mode"] == "api":
            grant = self._api_grant(tx, item["release"], bundle, impact["count"])
        else:
            grant = self._manual(tx, item, permit, impact)
        seq = 0
        for part in impact["actions"]:
            base_spec = dict(bundle["lock"]["providers"][part["node"]])
            if part.get("attachmentLabels"):
                base_spec["attachmentLabels"] = part["attachmentLabels"]
            if part.get("pixelSources"):
                base_spec["pixelSources"] = part["pixelSources"]
            if base_spec["kind"] == "repair":
                base_spec["refs"] = part.get("refs", [])
                base_spec["semanticRefs"] = part.get("semanticRefs", False)
                base_spec["repairSpec"] = dict(part["repairSpec"])
                if part.get("rejudgeSpec"):
                    base_spec["rejudgeSpec"] = dict(part["rejudgeSpec"])
            elif base_spec["kind"] == "judge":
                base_spec["refs"] = part.get("refs", [])
                base_spec["semanticRefs"] = part.get("semanticRefs", False)
            elif base_spec["kind"] in ("text", "vision_text"):
                if base_spec.get("useRefs"):
                    base_spec["refs"] = part.get("refs", [])
                    base_spec["semanticRefs"] = part.get("semanticRefs", False)
            elif base_spec.get("dynamicRefs") or base_spec.get("useDraft") or base_spec.get("useMask"):
                base_spec["refs"] = part.get("refs", base_spec.get("refs", []))
                base_spec["semanticRefs"] = part.get("semanticRefs", base_spec.get("dynamicRefs", False))
                base_spec["kind"] = part["kind"]
                if base_spec["protocol"] == capabilities.GOOGLE:
                    base_spec["referenceLabels"] = part.get("referenceLabels", [])
                base_spec["target"] = transport.target(
                    setting(self.db, tx, "connection", base_spec["connection"])["base"],
                    base_spec["kind"], base_spec["model"], base_spec["protocol"]
                )
            elif base_spec["protocol"] == capabilities.GOOGLE and part.get("referenceLabels"):
                base_spec["referenceLabels"] = part["referenceLabels"]

            self._still_valid(tx, base_spec, publishing=item["mode"] != "api")
            for node, action_spec in _action_specs(base_spec):
                action_spec = dict(action_spec, pinnedConsents=self._consents(tx, action_spec))
                seq += 1
                row = dict(
                    id=uid(), run=item["id"], node=node, seq=seq, grant_id=grant["id"],
                    kind=action_spec["kind"], connection=action_spec["connection"], created=utc(), updated=utc(),
                    state="reserved", spec=encode(action_spec), digest=None, request=None, receipt=None,
                    original=None, raw_size=None, image=None, output=None, fault=None,
                )
                store(self.db, tx, "external_actions", row)
                self.audit(tx, row["id"], "reserved", dict(run=item["id"], node=node, grant=grant["id"]))
        check(seq == impact["count"], "外发动作数与授权预演不一致。", "approval", 409)

    def _transition(self, tx, raw, state, **change):
        row = verified(self.db, "external_actions", raw)
        before = row["state"]
        check(
            state in {
                "reserved": {"sending", "released"},
                "sending": {"confirmed", "unknown", "rejected", "released"},
                "unknown": {"acknowledged"},
            }.get(before, ()),
            "该动作已结束。", "settled", 409,
        )
        update(self.db, tx, "external_actions", row, state=state, updated=utc(), **change)
        self.audit(tx, row["id"], state, dict(previous=before, run=row["run"]))

    def release_unused_actions(self, run_id: str, action_nodes: list[str], *, reason: str = "attempt1_passed") -> int:
        """Immediately release reserved conditional actions (e.g. BoundedRepair when Attempt 1 passes)."""
        released_count = 0
        with self.db.tx() as tx:
            for node_name in action_nodes:
                raw = tx.execute(
                    "SELECT * FROM external_actions WHERE run=? AND node=? AND state='reserved'",
                    (run_id, node_name),
                ).fetchone()
                if raw is not None:
                    self._transition(tx, raw, "released", fault=encode({"code": reason}))
                    released_count += 1
        return released_count

    def release_node_actions(self, run_id: str, node_id: str, *, reason: str = "branch_skipped") -> int:
        """Release all reserved actions belonging to a skipped branch node (`node_id` or `node_id:*`)."""
        released_count = 0
        with self.db.tx() as tx:
            rows = tx.execute(
                "SELECT * FROM external_actions WHERE run=? AND (node=? OR substr(node,1,?)=?) AND state='reserved'",
                (run_id, node_id, len(node_id) + 1, node_id + ":"),
            ).fetchall()
            for raw in rows:
                self._transition(tx, raw, "released", fault=encode({"code": reason}))
                released_count += 1
        return released_count

    def settle(self, tx, run):
        query = "SELECT * FROM external_actions WHERE state IN ('reserved','sending')"
        if run:
            query += " AND run=?"
        for raw in tx.execute(query, (run,) if run else ()).fetchall():
            state = "released" if raw["state"] == "reserved" else "unknown"
            self._transition(tx, raw, state,
                             fault=encode({"code": "interrupted" if state == "unknown" else "unsent"}))

    def change(self, params):
        with self.send_lock:
            return super().change(params)

    def stop(self):
        with self.send_lock:
            self.stopping.set()

    def control(self, params):
        with self.send_lock:
            return self._control(params)

    def _control(self, params):
        fields(params, ["op", "id", "note"], ["op", "id"])
        key, op = params["id"], params["op"]
        check(type(key) is str and RUN_ID.fullmatch(key), "ID 无效。")
        with self.db.tx() as tx:
            if op == "revoke":
                raw = tx.execute("SELECT * FROM provider_grants WHERE id=?", (key,)).fetchone()
                check(raw, "记录不存在。", "not_found", 404)
                g = verified(self.db, "provider_grants", raw)
                update(self.db, tx, "provider_grants", g, status="revoked")
                self.advance(tx)
                pending = tx.execute(
                    "SELECT * FROM external_actions WHERE grant_id=? AND state='reserved'", (key,)
                ).fetchall()
            elif op == "cancel":
                run = self.db._item(tx, key)
                check(run["state"] in ("queued", "running") and run["bundle"]["lock"].get("providers"),
                      "该任务已无法取消。", "settled", 409)
                pending = tx.execute(
                    "SELECT * FROM external_actions WHERE run=? AND state='reserved'", (key,)
                ).fetchall()
            elif op == "ack":
                text_value(params.get("note"), 240, "备注")
                raw = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
                check(raw and raw["state"] == "unknown", "只能核销待核对动作。", "settled", 409)
                self._transition(tx, raw, "acknowledged")
                pending = []
            else:
                fail("未知操作。")
            for raw in pending:
                self._transition(tx, raw, "released", fault=encode({"code": op}))
            self.audit(tx, key, op, {"note": params.get("note", "")})
            return dict(id=key, op=op, released=len(pending), ok=True)

    def _live(self, tx, run):
        check(not self.stopping.is_set(), "服务正在停止。", "stopping", 503)
        check(not tx.execute("SELECT 1 FROM provider_events WHERE target=? AND event='cancel'", (run,)).fetchone(),
              "已取消后续步骤。", "cancelled", 409)

    def live(self, run):
        with self.db.tx(False) as tx:
            self._live(tx, run)

    def _authorized(self, tx, ctx, spec, *, state="reserved", node=None):
        self._live(tx, ctx.run)
        raw = tx.execute("SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, node or ctx.current)).fetchone()
        action = read_action(self.db, raw)
        check(action["state"] == state and action["spec"] == spec and action["kind"] == spec["kind"],
              "该动作未就绪或已执行。", "not_authorized", 409)
        self._grant(tx, action["grant_id"], ctx.item["bundle"])
        scene = ctx.item["bundle"]["lock"].get("scene")
        if scene is not None:
            # Recheck at reservation, before send and under the last-byte gate.
            # Scene routes forbid any external source other than this sealed snapshot.
            from .scenelab import SceneLab
            SceneLab(self.db).check_frozen(scene["snapshot"], external=True, tx=tx)
        self.assert_current(tx)
        conn = self._still_valid(tx, spec)
        check(self._consents(tx, spec) == spec.get("pinnedConsents", {}),
              "该动作的参考图外发授权已变更，请重新预演。", "material_denied", 409)
        if ctx.item.get("orderResolution"):
            semantics.check_live_revocations(
                self.db, tx, ctx.item["orderResolution"], [], archive=self.archive)
        return raw, conn

    def _finish_action(self, key, state, **changes):
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
            self._transition(tx, raw, state, **changes)

    def _image(self, key, answer, receipt):
        raw = answer["raw"]
        stored = self.archive.keep(raw)
        receipt.update(format=answer["format"], normalization="PNG")
        if answer.get("dimensionNote"):
            receipt["dimensionNote"] = answer["dimensionNote"]
        if answer.get("sizeNote"):
            receipt["sizeNote"] = answer["sizeNote"]
        with self.db.tx() as tx:
            a = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
            row = verified(self.db, "external_actions", a)
            check(row["state"] == "sending", "动作已结束。", "settled", 409)
            update(self.db, tx, "external_actions", row, original=stored, raw_size=len(raw),
                   receipt=encode(receipt), updated=utc())
            self.audit(tx, key, "received", dict(original=stored))
        image = dict(self.archive.put(answer["image"]), original=stored, raw_size=len(raw))
        self._finish_action(key, "confirmed", image=encode(image))
        return image

    def invoke(self, ctx, brief, ratio=None, refs_port=None, draft_port=None, *, mask_port=None, image_port=None):
        base_spec = ctx.lock["providers"][ctx.current]
        with self.db.tx(False) as tx:
            raw_peek = tx.execute(
                "SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, ctx.current)
            ).fetchone()
            action_peek = read_action(self.db, raw_peek)
            spec = action_peek["spec"]
            self._check_pixel_sources(spec, draft_port, mask_port, image_port)
            if base_spec.get("dynamicRefs") or base_spec.get("useRefs"):
                check(refs_port is not None and refs_port.get("kind") == "refs",
                      "参考图端口缺少有效数据。", "material_missing", 409)
                expected_hashes = [r["image"]["sha256"] for r in spec["refs"]]
                actual_hashes = [(r.get("sha256") or r["image"]["sha256"]) for r in refs_port["items"]]
                check(expected_hashes == actual_hashes,
                      "执行时选中的参考图顺序或内容与接单快照不一致，已停止。", "asset_mismatch", 409)
            raw, cfg = self._authorized(tx, ctx, spec)
            key = raw["id"]
            credential = self.secret(tx, cfg)

        if base_spec.get("useDraft"):
            check(draft_port is not None and draft_port.get("kind") == "image",
                  "上游底图端口缺少有效图像。", "material_missing", 409)
            draft_blob = self.archive.data(draft_port)
        else:
            draft_blob = None

        if base_spec.get("useMask"):
            check(mask_port is not None and mask_port.get("kind") == "image",
                  "重绘遮罩端口缺少有效图像。", "material_missing", 409)
            mask_blob = self.archive.data(mask_port)
        else:
            mask_blob = None

        effective = contracts.actual_ratio(spec, ratio) if spec["kind"] not in ("text", "vision_text") else ""
        text = brief["text"]
        prompt = outbound.assemble(spec, text, ctx.body)
        ctx.note.update(action=key, target=spec["target"], model=spec["model"], test=spec["test"])
        started = time.monotonic()
        local_ep = bool(cfg.get("localEndpoint"))
        try:
            if spec["kind"] == "vision_text":
                v_max = int(spec.get("visionMaxSide", 1024))
                v_blobs = []
                v_purposes = []
                if spec.get("useImage"):
                    check(image_port is not None and image_port.get("kind") == "image",
                          "看图导演输入图像端口缺少有效图像。", "material_missing", 409)
                    v_blobs.append(_downscale_png_bytes(self.archive.get(image_port), v_max))
                    v_purposes.append("draft")
                for ref in spec.get("refs", []):
                    self.check_material(ref)
                    v_blobs.append(_downscale_png_bytes(self.archive.get(ref["image"]), v_max))
                    v_purposes.append(ref["purpose"])
                refs = tuple(v_blobs)
                purposes = tuple(v_purposes)
                max_refs_cap = 14
                openai_mask = None
            else:
                mat_blobs = tuple(self.check_material(ref) for ref in spec["refs"])
                mat_purposes = tuple(r["purpose"] for r in spec["refs"])
                max_refs_cap = int(spec["controls"]["max_refs"])
                if draft_blob is not None:
                    if spec.get("draftOrder", "draft-first") == "draft-first":
                        refs = (draft_blob, *mat_blobs)
                        purposes = ("draft", *mat_purposes)
                    else:
                        refs = (*mat_blobs, draft_blob)
                        purposes = (*mat_purposes, "draft")
                else:
                    refs = mat_blobs
                    purposes = mat_purposes
                openai_mask = None
                if mask_blob is not None:
                    if spec["protocol"] == capabilities.GOOGLE:
                        refs = (*refs, mask_blob)
                        purposes = (*purposes, "mask")
                    else:
                        openai_mask = mask_blob
                if refs:
                    check(len(refs) <= max_refs_cap,
                          f"本阶段输入图共 {len(refs)} 张，超过模型上限 {max_refs_cap} 张。",
                          "provider_refs", 409)

            inline_labels = (
                spec.get("referenceLabels")
                if (spec["protocol"] == capabilities.GOOGLE and spec.get("inlineRoleLabels"))
                else None
            )
            seed_arg = spec.get("seed") if (spec.get("seed") is not None and int(spec["seed"]) >= 0) else None

            request = transport.prepare(
                cfg["base"], spec["kind"], spec["model"], prompt,
                size=spec["size"], quality=spec["quality"], protocol=spec["protocol"],
                aspect_ratio=effective, image_size=spec["image_size"],
                purposes=purposes,
                inline_labels=inline_labels,
                max_refs=max_refs_cap,
                mask=openai_mask,
                seed=seed_arg,
                temperature=spec.get("temperature"),
                send_b64_format=bool(spec.get("send_b64_format", False)),
                local_endpoint=local_ep,
                system=spec["system"], refs=refs, ca=self.ca,
            )
            safe = {k: v for k, v in request.items() if k not in ("refs", "mask")}
            safe["refs"] = [sha(blob) for blob in refs]
            if openai_mask is not None:
                safe["mask"] = sha(openai_mask)

            def before_send():
                for ref in spec["refs"]:
                    self.check_material(ref)
                with self.db.tx() as tx:
                    row, conn = self._authorized(tx, ctx, spec)
                    if ctx.order_resolution:
                        semantics.check_live_revocations(
                            self.db, tx, ctx.order_resolution,
                            [conn] if spec.get("semanticRefs", spec.get("dynamicRefs")) else [],
                            archive=self.archive,
                        )
                    check(hmac.compare_digest(credential, self.secret(tx, conn)), "API Key 已变化。", "no_key", 409)
                    self._transition(tx, row, "sending", digest=request["digest"], request=encode(safe))
                    self.advance(tx)
                sys.audit("atelier.external_send", ctx.run, key)

            @contextmanager
            def final_gate():
                with self.send_lock:
                    try:
                        with self.db.tx(False) as tx:
                            _, conn = self._authorized(tx, ctx, spec, state="sending")
                            if ctx.order_resolution:
                                semantics.check_live_revocations(
                                    self.db, tx, ctx.order_resolution,
                                    [conn] if spec.get("semanticRefs", spec.get("dynamicRefs")) else [],
                                    archive=self.archive,
                                )
                            check(hmac.compare_digest(credential, self.secret(tx, conn)),
                                  "API Key 已变化。", "no_key", 409)
                    except Fault as issue:
                        self._finish_action(key, "released", fault=encode(issue.body))
                        raise
                    ctx.count("external")
                    yield

            answer = transport.submit(
                request, credential, timeout=spec["timeout"],
                proxy_mode="direct" if local_ep else spec.get("proxyMode", "direct"),
                proxy_port=0 if local_ep else spec.get("proxyPort", 0),
                proxy_host=spec.get("proxyHost", "127.0.0.1"),
                local_endpoint=local_ep,
                ca=self.ca, before_send=before_send, final_gate=final_gate,
            )
        except transport.TransportError as problem:
            state = "released" if problem.state == "unsent" else problem.state
            fault = dict(code=problem.code, error=problem.message, http=problem.http,
                         requestId=problem.requestId, detail=problem.detail)
            if spec["protocol"] == capabilities.GOOGLE:
                fault.update(images=problem.images, usage=problem.usage)
            self._finish_action(key, state, fault=encode(fault))
            fail(problem.message, problem.code, 409, unsettled=state == "unknown",
                 http=problem.http, requestId=problem.requestId, detail=problem.detail)
        finally:
            credential = None

        receipt = dict(
            requestId=answer.get("requestId"),
            usage=answer.get("usage", {}),
            durationMs=round((time.monotonic() - started) * 1000),
            received=utc(),
            images=answer.get("images", int(spec["kind"] not in ("text", "vision_text"))),
        )
        if answer.get("modelVersion"):
            receipt["modelVersion"] = answer["modelVersion"]
        sys.audit("atelier.external_reply", ctx.run, key)
        ctx.note["receipt"] = receipt
        if spec["kind"] in ("text", "vision_text"):
            try:
                output = outbound.selected_text(
                    answer, spec, ctx.body, text, semantic_hash=brief.get("semanticHash", "")
                )
            except Fault as problem:
                self._finish_action(key, "confirmed", receipt=encode(receipt),
                                    output=encode({"response": answer["text"]}), fault=encode(problem.body))
                raise
            self._finish_action(key, "confirmed", output=encode(output), receipt=encode(receipt))
            ctx.note.update(hash=output["hash"], field=spec["field"])
            return structure.values(output, ctx.current)

        image = self._image(key, answer, receipt)
        learned = {}
        if effective:
            learned["aspect_ratios"] = [effective]
        if spec.get("image_size"):
            learned["image_sizes"] = [spec["image_size"]]
        if spec.get("size"):
            learned["sizes"] = [spec["size"]]
        if spec.get("quality"):
            learned["qualities"] = [spec["quality"]]
        if learned:
            try:
                capabilities.save_override(self.home, spec["protocol"], spec["model"], learned, verified=True)
            except Exception:
                pass
        ctx.count("draws")
        return {"image": dict(image, id=uid(), run=ctx.run, job=ctx.job, node=ctx.current, slot=0, action=key)}

    def invoke_bounded_repair(self, ctx, draft_record, brief, critique: str, *, refs_port=None, threshold: int = 75,
                              optional_unknown="allow"):
        """Execute at most 1 critique-driven repair + optional 1 rejudge. Zero retry on transport unknown."""
        rep_node = f"{ctx.current}:repair"
        rej_node = f"{ctx.current}:rejudge"
        with self.db.tx(False) as tx:
            raw_rep = tx.execute(
                "SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, rep_node)
            ).fetchone()
            rep_spec = read_action(self.db, raw_rep)["spec"]
            self._check_pixel_sources(rep_spec, draft_record)
            if rep_spec.get("dynamicRefs"):
                check(refs_port is not None and refs_port.get("kind") == "refs",
                      "有界返修参考图端口缺少有效数据。", "material_missing", 409)
                expected_hashes = [r["image"]["sha256"] for r in rep_spec["refs"]]
                actual_hashes = [(r.get("sha256") or r["image"]["sha256"]) for r in refs_port["items"]]
                check(expected_hashes == actual_hashes,
                      "返修参考图顺序或内容与接单快照不一致，已停止。", "asset_mismatch", 409)
            raw_row, cfg = self._authorized(tx, ctx, rep_spec, node=rep_node)
            rep_key = raw_row["id"]
            cred = self.secret(tx, cfg)

        draft_blob = self.archive.data(draft_record)
        mat_blobs = tuple(self.check_material(ref) for ref in rep_spec["refs"])
        refs = (draft_blob, *mat_blobs)
        purposes = ("draft", *(r["purpose"] for r in rep_spec["refs"]))
        repair_body_text = f"【评审未通过的具体缺陷诊断】\n{critique}\n\n【原镜头说明】\n{brief['text']}"
        prompt = outbound.assemble(rep_spec, repair_body_text, ctx.body)
        local_ep = bool(cfg.get("localEndpoint"))
        started = time.monotonic()

        try:
            req = transport.prepare(
                cfg["base"], "edit", rep_spec["model"], prompt,
                size=rep_spec["size"], quality=rep_spec["quality"], protocol=rep_spec["protocol"],
                aspect_ratio=rep_spec["aspect_ratio"], image_size=rep_spec["image_size"],
                purposes=purposes,
                inline_labels=rep_spec.get("referenceLabels") or None,
                max_refs=int(rep_spec["controls"]["max_refs"]),
                send_b64_format=bool(rep_spec.get("send_b64_format", False)),
                local_endpoint=local_ep,
                system=rep_spec["system"], refs=refs, ca=self.ca,
            )
            safe = {k: v for k, v in req.items() if k != "refs"}
            safe["refs"] = [sha(b) for b in refs]

            def _rep_before():
                for ref in rep_spec["refs"]:
                    self.check_material(ref)
                with self.db.tx() as tx:
                    r_row, conn = self._authorized(tx, ctx, rep_spec, node=rep_node)
                    check(hmac.compare_digest(cred, self.secret(tx, conn)), "API Key 已变化。", "no_key", 409)
                    self._transition(tx, r_row, "sending", digest=req["digest"], request=encode(safe))
                    self.advance(tx)
                sys.audit("atelier.external_send", ctx.run, rep_key)

            @contextmanager
            def _rep_gate():
                with self.send_lock:
                    try:
                        with self.db.tx(False) as tx:
                            _, conn = self._authorized(tx, ctx, rep_spec, state="sending", node=rep_node)
                            check(hmac.compare_digest(cred, self.secret(tx, conn)), "API Key 已变化。", "no_key", 409)
                    except Fault as issue:
                        self._finish_action(rep_key, "released", fault=encode(issue.body))
                        raise
                    ctx.count("external")
                    yield

            ans = transport.submit(
                req, cred, timeout=rep_spec["timeout"],
                proxy_mode="direct" if local_ep else rep_spec.get("proxyMode", "direct"),
                proxy_port=0 if local_ep else rep_spec.get("proxyPort", 0),
                proxy_host=rep_spec.get("proxyHost", "127.0.0.1"),
                local_endpoint=local_ep,
                ca=self.ca, before_send=_rep_before, final_gate=_rep_gate,
            )
        except transport.TransportError as problem:
            state = "released" if problem.state == "unsent" else problem.state
            fault = dict(code=problem.code, error=problem.message, http=problem.http,
                         requestId=problem.requestId, detail=problem.detail)
            self._finish_action(rep_key, state, fault=encode(fault))
            # Release unused rejudge action if repair failed before completing
            self.release_unused_actions(ctx.run, [rej_node], reason="repair_aborted")
            fail(problem.message, problem.code, 409, unsettled=state == "unknown",
                 http=problem.http, requestId=problem.requestId, detail=problem.detail)
        finally:
            cred = None

        receipt = dict(
            requestId=ans.get("requestId"),
            usage=ans.get("usage", {}),
            durationMs=round((time.monotonic() - started) * 1000),
            received=utc(),
            images=ans.get("images", 1),
        )
        repaired_img = self._image(rep_key, ans, receipt)
        ctx.count("draws")
        repaired_rec = dict(repaired_img, id=uid(), run=ctx.run, job=ctx.job, node=ctx.current, slot=0, action=rep_key)
        ctx.note.update(repairAction=rep_key, repaired=True, critiqueUsed=critique)

        # Use the same independent, anonymous wire protocol as any other seat.
        parent_spec = ctx.lock["providers"][ctx.current]
        ctx.note["repairOriginal"] = repaired_rec
        if not parent_spec.get("rejudgeSpec"):
            check(not ctx.reviewed, "受审交付缺少返修复核模型。", "review_path", 409)
            return repaired_rec
        spec = parent_spec["rejudgeSpec"]
        result = self.invoke_vision_judge(
            ctx, {"items": [repaired_rec]}, {}, ["A"], {"A": 0},
            prompt_port=brief, refs_port=refs_port, rejudge=True,
        )
        seat = result["seats"][0]
        ctx.note["rejudgeVerdict"] = seat
        return review_guard.repair_vote(ctx, repaired_rec, brief, refs_port, spec["rubric"], seat, threshold,
                                        optional_unknown)

    def invoke_vision_judge(self, ctx, batch, data, aliases, alias_to_idx, *, prompt_port=None,
                            refs_port=None, rejudge=False):
        """Send only anonymous candidates, an independent brief and explicitly allowed references."""
        spec = ctx.lock["providers"][ctx.current]
        if rejudge:
            seat = spec["rejudgeSpec"]
            actions = [(ctx.current + ":rejudge", seat)]
            spec = dict(seat, usePrompt=True, useRefs=seat["sendRefs"], requireAllSeats=True)
        else:
            actions = list(_action_specs(spec))
        strict = ctx.reviewed or ctx.lock.get("requireChecks", False)
        max_side = int(spec.get("maxSide", 1024))
        ref_max_side = int(spec.get("refMaxSide", 1280))
        anon_items = batch.get("anonItems")
        if anon_items:
            cand_ims = [self.archive.get(it["image"]) for it in anon_items]
        else:
            cand_ims = [self.archive.get(batch["items"][alias_to_idx[al]]) for al in aliases]
        cand_blobs = [_downscale_png_bytes(im, max_side) for im in cand_ims]

        prompt_context = ""
        acg_patches: dict[str, str] = {}
        if spec.get("usePrompt"):
            check(prompt_port is not None and type(prompt_port.get("text")) is str,
                  "评委题面约束端口缺少有效文字输入。", "bad_text", 409)
            prompt_context = prompt_port["text"].strip()
            if rejudge or spec.get("applyAcgPatches", True):
                acg_src = prompt_port.get("acgLayout") or (ctx.order_resolution or {}).get("acgLayout") or {}
                acg_patches = acg_src.get("seatRubricPatches") or {}

        seats_out = []
        ref_thumbs_cache = None
        for seat_idx, (node, s_spec) in enumerate(actions, 1):
            with self.db.tx(False) as tx:
                raw_peek = tx.execute(
                    "SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, node)
                ).fetchone()
                row_spec = read_action(self.db, raw_peek)["spec"]
                self._check_pixel_sources(row_spec, *batch["items"])
                if spec.get("useRefs") and ref_thumbs_cache is None:
                    check(refs_port is not None and refs_port.get("kind") == "refs",
                          "评委参考对照端口缺少有效数据。", "material_missing", 409)
                    expected_hashes = [r["image"]["sha256"] for r in row_spec.get("refs", [])]
                    actual_hashes = [(r.get("sha256") or r["image"]["sha256"]) for r in refs_port["items"]]
                    check(expected_hashes == actual_hashes,
                          "评委参考图与接单快照不一致，已停止。", "asset_mismatch", 409)
                    ref_thumbs_cache = [
                        (_downscale_png_bytes(self.archive.get(r["image"]), ref_max_side), r)
                        for r in row_spec.get("refs", [])
                    ]
                raw, c = self._authorized(tx, ctx, row_spec, node=node)
                seat_refs = (ref_thumbs_cache or []) if s_spec.get("sendRefs") else []
                for _, r_meta in seat_refs:
                    self._permission_for(tx, r_meta, c, explicit_required=True, for_judge=True)
                key = raw["id"]
                cred = self.secret(tx, c)

            check(len(cand_blobs) + len(seat_refs) <= 10,
                  "候选图与评委参考图合计超过 10 张上限。", "provider_refs", 409)
            seat_blobs = [*cand_blobs, *(blob for blob, _ in seat_refs)]
            seat_purposes = (*("candidate" for _ in cand_blobs), *(r["purpose"] for _, r in seat_refs))
            labels = outbound.rich_inline_labels([r for _, r in seat_refs], aliases=aliases, include_variant=False)

            seat_rubric = s_spec.get("rubric") or spec.get("rubric", "从身份一致、构图与氛围综合打分。")
            s_patch = (
                (acg_patches.get("rejudge") or acg_patches.get("seat1", ""))
                if rejudge else acg_patches.get(f"seat{seat_idx}", "")
            )
            if s_patch and s_patch not in seat_rubric:
                seat_rubric = f"{seat_rubric}\n{s_patch}"
            prompt_lines = [
                f"请对以下匿名候选图（代号：{', '.join(aliases)}，依次对应前 {len(cand_blobs)} 张附图）独立严格评审。"
            ]
            if prompt_context:
                prompt_lines.append(f"【原镜头与核验依据】\n{prompt_context}")
            prompt_lines.append(outbound.attachment_order(labels))
            prompt_lines.append(f"【本席评审准则】\n{seat_rubric}")
            example = {"scores": {a: 0 for a in aliases}, "reasons": {a: "具体依据" for a in aliases},
                       "rejectAll": False}
            if strict:
                prompt_lines.append(
                    "逐张独立核验。确认事实仅作核验依据，作者必画和禁止项为 required。"
                    "导演构图建议和审美偏好归 optional。没有指定层号时不得按具体层号拒稿。"
                    "两类判断各取 pass（合格）、fail（明确不合格）、unknown（证据不足）。"
                    "必画项缺证据应写 unknown。逐张说明理由，不能以总分抵消必要项。")
                example["checks"] = {a: {"required": "unknown", "optional": "unknown"} for a in aliases}
            prompt_lines.append("请仅返回严格 JSON，不加 Markdown 代码块。\n" + encode(example))
            seat_prompt = "\n\n".join(prompt_lines)
            manifest = {"aliases": aliases, "candSha": [sha(b) for b in cand_blobs],
                        "candBytes": [len(b) for b in cand_blobs],
                        "refCount": len(seat_blobs) - len(cand_blobs),
                        "refSha": [sha(b) for b in seat_blobs[len(cand_blobs):]],
                        "refBytes": [len(b) for b in seat_blobs[len(cand_blobs):]],
                        "promptSha": sha(seat_prompt.encode("utf-8")), "hasPrompt": bool(prompt_context)}
            s_local = bool(c.get("localEndpoint"))

            def authorize(tx, state):
                row, live = self._authorized(tx, ctx, row_spec, state=state, node=node)
                check(hmac.compare_digest(cred, self.secret(tx, live)), "评委凭据已变化。", "no_key", 409)
                for _, r_meta in seat_refs:
                    self._permission_for(tx, r_meta, live, explicit_required=True, for_judge=True)
                return row

            def _before():
                with self.db.tx() as tx:
                    r_row = authorize(tx, "reserved")
                    self._transition(tx, r_row, "sending", digest=req["digest"],
                                     request=encode(manifest))
                    self.advance(tx)
                sys.audit("atelier.external_send", ctx.run, key)

            @contextmanager
            def _gate():
                with self.send_lock:
                    try:
                        with self.db.tx(False) as tx:
                            authorize(tx, "sending")
                    except Fault as exc:
                        self._finish_action(key, "released", fault=encode(exc.body))
                        raise
                    ctx.count("external")
                    ctx.count("judges")
                    yield

            started = time.monotonic()
            try:
                req = transport.prepare(
                    c["base"], "judge", s_spec["model"], seat_prompt,
                    protocol=s_spec["protocol"], system="你是独立视觉评审，仅返回严格 JSON。",
                    refs=seat_blobs, purposes=seat_purposes, max_refs=14,
                    inline_labels=labels if s_spec["protocol"] == capabilities.GOOGLE else (),
                    local_endpoint=s_local, ca=self.ca,
                )
                if "bodyBytes" in req:
                    manifest["bodyBytes"] = req["bodyBytes"]
                ans = transport.submit(
                    req, cred, timeout=s_spec["timeout"],
                    proxy_mode="direct" if s_local else s_spec.get("proxyMode", "direct"),
                    proxy_port=0 if s_local else s_spec.get("proxyPort", 0),
                    proxy_host=s_spec.get("proxyHost", "127.0.0.1"),
                    local_endpoint=s_local,
                    ca=self.ca, before_send=_before, final_gate=_gate,
                )
                receipt = encode({"requestId": ans.get("requestId"), "usage": ans.get("usage", {}), "received": utc(),
                                  "durationMs": round((time.monotonic() - started) * 1000)})
                try:
                    verdict = experiments.parse_vision_verdict(ans["text"], aliases, require_checks=strict)
                except Fault as exc:
                    self._finish_action(key, "confirmed", fault=encode(exc.body), receipt=receipt)
                    seats_out.append({"seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                                      "status": "abstained", "input": manifest, "code": exc.code, "error": str(exc)})
                    continue
                self._finish_action(key, "confirmed", output=encode(verdict), receipt=receipt)
                seats_out.append({
                    "seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                    "status": "ok", "input": manifest, "requestId": ans.get("requestId"), **verdict,
                })
            except transport.TransportError as exc:
                state = "released" if exc.state == "unsent" else exc.state
                self._finish_action(key, state, fault=encode({"code": exc.code, "error": exc.message,
                                                              "http": exc.http, "requestId": exc.requestId}))
                if state == "unknown":
                    fail(exc.message, exc.code, 409, unsettled=True)
                seats_out.append({
                    "seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                    "status": "abstained", "input": manifest, "code": exc.code, "error": exc.message,
                })
            finally:
                cred = None
        ctx.note.update(judgeMode="model", simulated=False, seats=seats_out,
                        candidateHashes=[sha(b) for b in cand_blobs])
        return {
            "kind": "ballots", "vision": True, "judgeMode": "model",
            "aliases": aliases, "aliasToIndex": alias_to_idx,
            "requireAllSeats": bool(spec.get("requireAllSeats", False)),
            "batch": batch, "seats": seats_out,
        }

    def check_probe(self, run, *, planning=False):
        """Verify same-revision trial probe completed cleanly across all external actions."""
        bundle = run["bundle"]
        specs = bundle["lock"].get("providers", {})
        projection = self.projection(bundle, run["body"], resolution=run.get("orderResolution"))
        actions = self.actions(run["id"])
        trace_all = {e["id"]: e for e in run["trace"]}
        expected = {node for part in projection["actions"] for node, _ in _action_specs(specs[part["node"]])}
        check(expected == {a["node"] for a in actions},
              "试跑记录与当前外部节点不匹配。", "probe", 409)
        if planning and bundle["lock"].get("modules"):
            with self.db.tx(False) as tx:
                raw = tx.execute("SELECT * FROM provider_grants WHERE scope='preview' AND target=?",
                                 (run["id"],)).fetchone()
                check(raw, "缺少子工作流试跑的授权记录。", "probe", 409)
                self._continuity(tx, verified(self.db, "provider_grants", raw), bundle["lock"])
        for a in actions:
            if a["state"] == "confirmed" and a["kind"] in ("image", "edit"):
                self._check_image_receipt(a)
            if planning:
                # Read-only diagnostics validate the old evidence even after authorization is withdrawn.
                with self.db.tx(False) as tx:
                    check(self._consents(tx, a["spec"]) == a["spec"].get("pinnedConsents", {}),
                          "试跑后的素材授权已变化，请核对接收方与素材并重新试跑。", "probe", 409)
            step = trace_all.get(a["spec"]["node"])
            fault_code = (a.get("fault") or {}).get("code")
            is_cond_unused = (
                bool(a["spec"].get("conditional"))
                and a["state"] == "released"
                and fault_code == "attempt1_passed"
            )
            is_branch_skipped = (
                step is not None
                and step.get("status") == "skipped"
                and a["state"] == "released"
                and fault_code in ("branch_skipped", "unsent")
            )
            check(
                (step is not None and step.get("status") == "completed"
                 and ((a["state"] == "confirmed" and not a["fault"]) or is_cond_unused))
                or is_branch_skipped,
                "试跑未完整成功。",
                "probe",
                409,
            )

    def stop_at(self, run):
        with self.db.tx(False) as tx:
            raw = tx.execute("SELECT * FROM provider_grants WHERE scope='preview' AND target=?", (run,)).fetchone()
            check(raw, "缺少分步运行记录。", "not_authorized", 409)
            return parse(verified(self.db, "provider_grants", raw)["binding"])["stopAt"]
