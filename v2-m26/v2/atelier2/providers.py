"""Execution-time provider capabilities, auto-discovery, direct binding & durable ledger."""

from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import hmac
import re
import sys
import threading
import time

from . import capabilities, contracts, experiments, gemini, net_proxy, outbound, semantics, structure, transport
from .catalog import PREFIX
from .common import RUN_ID, Fault, check, encode, fail, fields, identifier, parse, plain, sha, text_value, uid, utc
from .provider_data import Registry, bounded, latest, material, setting, store, update, verified

EXTERNAL_TYPES = {PREFIX + "Generate", PREFIX + "LLM"}
RECORDS = ("spec", "request", "receipt", "image", "output", "fault")
UNSENT = ("reserved", "released")
ACTIVE = ("reserved", "sending")
LIMIT = 4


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
    """One signed reservation per possible wire request, including every judge."""
    if spec["kind"] != "judge":
        yield spec["node"], spec
        return
    for seat in spec["seats"]:
        # ':' cannot occur in graph node IDs. Keep the graph ID inside the signed spec.
        yield f"{spec['node']}:{seat['seat']}", {**spec, **seat, "seats": [seat]}


class Providers(Registry):
    def __init__(self, home, db, archive, stopping):
        super().__init__(home, db, archive)
        self.session = uid()
        self.directory_slot = threading.BoundedSemaphore(2)
        self.directory_job = None
        self.send_lock = threading.Lock()
        self.stopping = stopping
        with db.tx() as tx:
            self.settle(tx, None)
        db.providers = self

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
                for k in ("connection", "model", "preset", "permission", "judge_permission", "skill")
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
                key = spec["modelRef"]
                if action["fault"] is None and key not in evidence:
                    evidence[key] = dict(
                        modelRev=spec["modelRev"],
                        connectionRev=spec["connectionRev"],
                        test=spec["test"],
                        kind=spec["kind"],
                        run=action["run"],
                        time=action["updated"],
                        size=spec["size"],
                        quality=spec["quality"],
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
                        model=v["modelRef"],
                        skill=(v.get("skill") or {}).get("id"),
                        connection=v["connection"],
                        refs=v["refs"],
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
        fields(params, ("id", "rev", "ticket"), ("id",))
        with self.send_lock:
            active = self.directory_job
            if active and active[0] == params["id"]:
                active[1].set()
                return dict(ok=True, cancelled=True)
        return dict(ok=True, cancelled=False)

    def discover(self, params):
        """Fetch models from either a saved provider or an unsaved (protocol, base, key) probe."""
        fields(params, ("id", "rev", "pages", "confirm", "ticket",
                        "protocol", "base", "key", "proxyMode", "proxyPort", "proxyHost"))
        pages = bounded(params.get("pages", 2), 1, 3, "页数")
        cancelled = threading.Event()
        check(self.directory_slot.acquire(blocking=False), "正在拉取模型列表，请稍候。", "busy", 409)
        conn_id = params.get("id")
        try:
            if conn_id:
                identifier(conn_id, "服务商 ID")
                with self.db.tx(False) as tx:
                    c = setting(self.db, tx, "connection", conn_id)
                    check(not self.stopping.is_set() and self.configured(c),
                          "请先为该服务商填写 API Key。", "no_key", 409)
                    key = self.secret(tx, c)
                protocol, base = c["protocol"], c["base"]
                proxy_mode = net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
                proxy_port = c.get("proxyPort", 0)
                proxy_host = c.get("proxyHost", "127.0.0.1")
                timeout = min(25, c.get("timeout", 25))
            else:
                protocol = params.get("protocol", capabilities.OPENAI)
                base = params.get("base", "")
                key = params.get("key", "")
                proxy_mode = net_proxy.normalize_mode(params.get("proxyMode"), params.get("proxyPort", 0))
                proxy_port = params.get("proxyPort", 0) or 0
                proxy_host = params.get("proxyHost", "127.0.0.1")
                timeout = 25

            with self.send_lock:
                self.directory_job = (conn_id or "_probe", cancelled)

            result = transport.list_models(
                base, key, protocol=protocol, pages=pages, timeout=timeout, ca=self.ca,
                proxy_mode=proxy_mode, proxy_port=proxy_port, proxy_host=proxy_host,
            )
            enriched = []
            for row in result["models"]:
                inferred = capabilities.infer_model(protocol, row["modelId"], row, home=self.home)
                enriched.append({**row, "inferred": inferred})
            if conn_id:
                with self.db.tx() as tx:
                    self.audit(tx, conn_id, "directory_read", dict(pages=result["pages"], count=len(enriched)))
            return dict(models=enriched, pages=result["pages"], truncated=result["truncated"],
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
                    for opt_field in ("aspect_ratios", "image_sizes", "sizes", "qualities", "max_refs"):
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
        """Allow adding custom ratios/resolutions/max_refs for newly released models (e.g. Nano Banana 3)."""
        fields(params, ["model", "aspect_ratios", "image_sizes", "sizes", "qualities", "max_refs", "notes"], ["model"])
        key = identifier(params["model"], "模型 ID")
        with self.send_lock:
            with self.db.tx() as tx:
                old = setting(self.db, tx, "model", key)
                conn = setting(self.db, tx, "connection", old["connection"])
                data = dict(old)
                patch = {}
                for field in ("aspect_ratios", "image_sizes", "sizes", "qualities", "max_refs", "notes"):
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
            a["kind"] == "text"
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

    def _resolve_judge(self, tx, n):
        data = n["data"]
        model_keys = [data.get(k, "") for k in ("model", "model2", "model3") if data.get(k, "")]
        check(1 <= len(model_keys) <= 3, "多模态评委需配置 1–3 席模型。", "no_binding", 409)
        seats = []
        for idx, mk in enumerate(model_keys, 1):
            m = setting(self.db, tx, "model", mk)
            c = setting(self.db, tx, "connection", m["connection"])
            check(c["enabled"] and m["enabled"] and self.configured(c),
                  f"评委席位 {idx} 的服务商或模型未启用或缺少 API Key。", "disabled", 409)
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
            proxy_mode = net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
            seats.append(dict(
                seat=f"model_seat_{idx}",
                protocol=c["protocol"],
                connection=c["id"],
                connectionRev=c["rev"],
                connectionName=c["name"],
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
                proxyPort=c.get("proxyPort", 0),
                judgePermissionRev=jp["rev"],
            ))
        return dict(
            node=n["id"],
            kind="judge",
            test=bool(self.ca),
            protocol=seats[0]["protocol"],
            connection=seats[0]["connection"],
            connectionRev=seats[0]["connectionRev"],
            connectionName=seats[0]["connectionName"],
            target=seats[0]["target"],
            timeout=sum(s["timeout"] for s in seats),
            environment=seats[0]["environment"],
            modelRef=seats[0]["modelRef"],
            modelRev=seats[0]["modelRev"],
            model=seats[0]["model"],
            modelName=seats[0]["modelName"],
            rubric=data.get("rubric", ""),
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

    def _resolve(self, tx, n, refs):
        if n["type"] == PREFIX + "VisionJudge":
            return self._resolve_judge(tx, n)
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
        dynamic_refs = n["type"] == PREFIX + "Generate" and data.get("refMode") == "port"
        require_refs = bool(data.get("requireRefs", False)) if dynamic_refs else False
        kind = "text" if n["type"] == PREFIX + "LLM" else ("edit" if (refs or require_refs) else "image")
        if kind == "text":
            check(m["capability"] == "text", "LLM 改写节点需要选择文字模型。", "capability")
        else:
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
            check(len(refs) <= card["max_refs"],
                  f"该模型最多支持 {card['max_refs']} 张参考图。", "provider_refs")
        try:
            url = transport.target(c["base"], kind, m["modelId"], c["protocol"])
        except transport.TransportError as err:
            fail(err.message, err.code)
        proxy_mode = net_proxy.normalize_mode(c.get("proxyMode"), c.get("proxyPort", 0))
        spec = dict(
            node=n["id"],
            kind=kind,
            dynamicRefs=dynamic_refs,
            requireRefs=require_refs,
            test=bool(self.ca),
            protocol=c["protocol"],
            connection=c["id"],
            connectionRev=c["rev"],
            connectionName=c["name"],
            target=url,
            controls=card,
            parameterSources=sources,
            referenceLabels=(gemini.reference_labels([r["purpose"] for r in refs])
                             if c["protocol"] == capabilities.GOOGLE else []),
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
            proxyPort=c.get("proxyPort", 0),
            **params,
            prefix=p["prefix"],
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
            dest = "system" if kind == "text" else "prefix"
            spec[dest] = "\n\n".join(part for part in (spec[dest], item["content"]) if part)
        if kind == "text":
            spec.update(readDownstream=data["readDownstream"], schema=structure.schema(data))
        for ref in refs:
            perm = self._permission_for(tx, ref, c)
            ref["permissionRev"] = perm["rev"]
        return spec

    def _permission_for(self, tx, ref, conn, *, explicit_required=False):
        """Check material outbound permission. Revocation always wins; semantic/external requires explicit grant."""
        key = self.permission_id(conn["id"], ref["id"], ref["version"])
        permission = setting(self.db, tx, "permission", key, optional=True)
        if explicit_required:
            check(
                permission is not None and permission["enabled"]
                and permission["connectionRev"] == conn["rev"] and permission["vault"] == self.vault
                and permission["purpose"] == ref["purpose"]
                and permission["sha256"] == ref["image"]["sha256"],
                f"参考图「{ref['label']} v{ref['version']}」未获发往 {conn['name']} 的显式外发许可或已撤销。",
                "material_denied",
                409,
            )
            return {"rev": permission["rev"]}
        if permission and not permission["enabled"]:
            fail(f"参考图「{ref['label']} v{ref['version']}」已禁止发往 {conn['name']}。", "material_denied", 409)
        return {"rev": permission["rev"] if permission else 0}

    def snapshot(self, graph, *, stop=None):
        nodes = {n["id"]: n for n in graph["nodes"]}
        refs, frozen, providers = {}, {}, {}
        links = {(e["target"], e["targetHandle"]): e["source"] for e in graph["edges"]}
        stage = {}
        if stop is not None:
            check(isinstance(stop, str) and stop in nodes and nodes[stop]["type"] == PREFIX + "LLM",
                  "分步运行只能停在 LLM 改写节点。", "partial")
            path = [stop]
            while (path[-1], "text") in links:
                path.append(links[path[-1], "text"])
            pending = [k for k, n in nodes.items() if n["type"] in EXTERNAL_TYPES and k not in path]
            stage = dict(target=stop, path=list(reversed(path)), skipped=pending)
        scope = {k: n for k, n in nodes.items() if not stage or k in stage["path"]}
        wiring = {(e["target"], e["targetHandle"]): (e["source"], e["sourceHandle"]) for e in graph["edges"]}
        metadata = contracts.needs(nodes, scope, wiring)
        work = dict(scope)
        for dest in sorted(metadata):
            work[dest] = nodes[dest]
            src = links.get((dest, "text"))
            if src in nodes and nodes[src]["type"] == PREFIX + "Materials":
                work[src] = nodes[src]
        current = None
        try:
            with self.db.tx(False) as tx:
                for current, n in work.items():
                    if n["type"] == PREFIX + "Materials":
                        group = []
                        for key, version, purpose in outbound.selection(n["data"]["selection"]):
                            mat = material(self.db, tx, key, version)
                            self.check_material(mat)
                            group.append(dict(mat, purpose=purpose))
                        check(sum(m["image"]["bytes"] for m in group) <= 48 * 1024 * 1024,
                              "参考图合计体积超过 48 MiB。", "image_size")
                        check(
                            all(nodes[e["target"]]["type"] == PREFIX + "Generate"
                                for e in graph["edges"] if e["source"] == current),
                            "参考图节点请连接到图像生成节点。", "capability",
                        )
                        refs[current] = group
                    elif n["type"] == PREFIX + "FixedText":
                        frozen[current] = self._source(tx, n["data"]["source"], n["data"]["sourceHash"], n["data"])
                    elif (n["type"] == PREFIX + "LLM" and n["data"].get("pinnedAction")
                          and n["data"].get("pinnedHash")):
                        frozen[current] = self._source(
                            tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"], n["data"], strict_trace=False
                        )
                for current, n in work.items():
                    is_ext = n["type"] in EXTERNAL_TYPES or (
                        n["type"] == PREFIX + "VisionJudge" and n["data"].get("judgeMode") == "model"
                    )
                    if is_ext and current not in frozen:
                        group = [dict(r) for r in refs.get(links.get((current, "text")), [])]
                        providers[current] = self._resolve(tx, n, group)
                contracts.compile_contracts(nodes, wiring, providers, frozen)
                if metadata:
                    stage["read"] = {k: providers.pop(k) for k in sorted(metadata) if k in providers}
                    refs = {k: v for k, v in refs.items() if k in scope}
                check(len(providers) <= 8, "单次最多包含 8 个模型节点。", "limits")
        except Fault as error:
            location = error.body.setdefault("node", current)
            error.body["error"] = f"{location}：{error}"
            raise
        return {
            k: v
            for k, v in (("providers", providers), ("materials", refs), ("frozen", frozen), ("stage", stage))
            if v
        }

    def _still_valid(self, tx, spec, *, publishing=False):
        if spec.get("kind") == "judge":
            for s in spec.get("seats", []):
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
            return setting(self.db, tx, "connection", spec["connection"])
        if spec.get("skill"):
            selected = setting(self.db, tx, "skill", spec["skill"]["id"])
            check(selected["enabled"], "绑定的 Skill 已停用。", "skill_changed", 409)
        c = setting(self.db, tx, "connection", spec["connection"])
        m = setting(self.db, tx, "model", spec["modelRef"])
        if spec.get("preset"):
            p = setting(self.db, tx, "preset", spec["preset"])
            check(p["enabled"], "所选预设已停用。", "disabled", 409)
        check(
            c["enabled"] and m["enabled"] and self.configured(c)
            and c["id"] == m["connection"]
            and spec["model"] == m["modelId"]
            and spec["environment"] == self.environment
            and spec["protocol"] == c["protocol"]
            and c["rev"] == spec["connectionRev"] and m["rev"] == spec["modelRev"],
            "服务商或模型配置已变化，请重新检查。", "disabled", 409,
        )
        explicit_req = bool(spec.get("dynamicRefs"))
        for ref in spec["refs"]:
            self._permission_for(tx, ref, c, explicit_required=explicit_req)
        return c

    def check_frozen(self, bundle):
        for key, old in bundle["lock"].get("frozen", {}).items():
            n = next(n for n in bundle["graph"]["nodes"] if n["id"] == key)
            with self.db.tx(False) as tx:
                if n["type"] == PREFIX + "FixedText":
                    check(self._source(tx, n["data"]["source"], n["data"]["sourceHash"], n["data"]) == old,
                          "固定输出记录已变化。", "fixed_input", 409)
                else:
                    check(self._source(tx, n["data"]["pinnedAction"], n["data"]["pinnedHash"],
                                       n["data"], strict_trace=False) == old,
                          "节点固定输出已变化。", "fixed_input", 409)

    def preflight(self, item):
        stop = self.stop_at(item["id"]) if item["mode"] == "step" else None
        order_res = item.get("orderResolution")
        impact = self.projection(item["bundle"], item["body"], stop, resolution=order_res)
        external_conns = []
        for part in impact["actions"]:
            try:
                for ref in part.get("refs", []):
                    self.check_material(ref)
                with self.db.tx(False) as tx:
                    self._live(tx, item["id"])
                    conn = self._still_valid(tx, part)
                    if part.get("dynamicRefs"):
                        external_conns.append(conn)
                    self.secret(tx, conn)
            except Fault as err:
                err.body["node"] = part["node"]
                raise
        if order_res:
            with self.db.tx(False) as tx:
                semantics.check_live_revocations(self.db, tx, order_res, external_conns, archive=self.archive)

    @staticmethod
    def projection(bundle, body, stop=None, *, resolution=None):
        return outbound.project(bundle["graph"], bundle["lock"], body, stop, resolution=resolution)

    def estimate(self, doc, bundle, body, stop, *, resolution=None):
        impact = self.projection(bundle, body, stop, resolution=resolution)
        prefix = str(int(time.time()) + 600) + "." + uid()
        token = prefix + "." + self._sign(doc["id"], doc["rev"], bundle, body, prefix, stop, resolution)
        return dict(
            impact,
            approval=token,
            expires=int(prefix.split(".")[0]),
            test=bool(self.ca),
            flow=doc["id"],
            rev=doc["rev"],
            seal=bundle["seal"],
        )

    def _sign(self, flow, rev, bundle, body, prefix, stop, resolution=None):
        return self.db.sign(
            "single-use", [self.session, self.vault, prefix, flow, rev, bundle["seal"], body, stop, resolution]
        )

    def _manual(self, tx, item, permit, impact):
        p = permit or {}
        prefs = self.get_preferences(tx)
        sensitive = item.get("orderResolution") is not None or any(
            part["kind"] == "judge" or part.get("dynamicRefs") for part in impact["actions"]
        )
        if not sensitive and p.get("quickRun") is True and prefs["confirmMode"] == "smart" and impact["images"] <= 1:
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
            item["flow"], item["rev"], item["bundle"], item["body"], prefix, p.get("stopAt"),
            item.get("orderResolution")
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

    def _create(self, tx, key, scope, target, bundle, cap, parallel, expires, *, stop=None, variable=False):
        row = dict(
            id=key, scope=scope, target=target, created=utc(), expires=expires,
            cap=cap, parallel=parallel, vault=self.vault,
            binding=encode(dict(seal=bundle["seal"], stopAt=stop, cost="count",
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
        return dict(
            {k: v for k, v in row.items() if k not in ("binding", "vault", "status")},
            **summary,
            remaining=max(amount, 0) if status == "active" else 0,
            unused=max(amount, 0),
            variableOutput=parse(row["binding"]).get("output") == "variable",
            status=status,
        )

    def _grant(self, tx, key, seal):
        found = tx.execute("SELECT * FROM provider_grants WHERE id=?", (key,)).fetchone()
        check(found, "缺少调用许可。", "not_authorized", 409)
        g = verified(self.db, "provider_grants", found)
        check(
            g["status"] == "active" and g["vault"] == self.vault and g["expires"] > time.time()
            and parse(g["binding"])["seal"] == seal,
            "调用许可已停用或过期。", "not_authorized", 409,
        )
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
        g = self._grant(tx, found["id"], bundle["seal"])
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
            variable = any(q["protocol"] == capabilities.GOOGLE and q["kind"] in ("image", "edit")
                           for q in specs.values())
            check(not variable or grant.get("acceptOutput") == "variable",
                  "须确认 Google 生图实际输出不确定。", "output_unknown", 409)
            self._create(
                tx, uid(), "api", version["id"], bundle, cap, parallel, int(time.time()) + hours * 3600,
                variable=variable,
            )
        else:
            self._api_grant(tx, version["id"], bundle, len(specs), activate=True)

    def reserve(self, tx, item, *, permit=None, resolution=None):
        bundle = item["bundle"]
        self.assert_current(tx)
        stop = (permit or {}).get("stopAt")
        impact = self.projection(bundle, item["body"], stop, resolution=resolution)
        if item["mode"] == "api":
            grant = self._api_grant(tx, item["release"], bundle, impact["count"])
        else:
            grant = self._manual(tx, item, permit, impact)
        seq = 0
        for part in impact["actions"]:
            base_spec = dict(bundle["lock"]["providers"][part["node"]])
            if base_spec.get("dynamicRefs"):
                base_spec["refs"] = part["refs"]
                base_spec["kind"] = part["kind"]
                if base_spec["protocol"] == capabilities.GOOGLE:
                    base_spec["referenceLabels"] = part.get("referenceLabels", [])
                base_spec["target"] = transport.target(
                    setting(self.db, tx, "connection", base_spec["connection"])["base"],
                    base_spec["kind"], base_spec["model"], base_spec["protocol"]
                )
            self._still_valid(tx, base_spec, publishing=item["mode"] != "api")
            for node, action_spec in _action_specs(base_spec):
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
        self._grant(tx, action["grant_id"], ctx.item["bundle"]["seal"])
        self.assert_current(tx)
        conn = self._still_valid(tx, spec)
        return raw, conn

    def _finish_action(self, key, state, **changes):
        with self.db.tx() as tx:
            raw = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
            self._transition(tx, raw, state, **changes)

    def _image(self, key, answer, receipt):
        raw = answer["raw"]
        stored = self.archive.keep(raw)
        receipt.update(format=answer["format"], normalization="RGB PNG")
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
        image = self.archive.put(answer["image"])
        self._finish_action(key, "confirmed", image=encode(image))
        return image

    def invoke(self, ctx, brief, ratio=None, refs_port=None):
        base_spec = ctx.lock["providers"][ctx.current]
        with self.db.tx(False) as tx:
            raw_peek = tx.execute(
                "SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, ctx.current)
            ).fetchone()
            action_peek = read_action(self.db, raw_peek)
            spec = action_peek["spec"]
            if base_spec.get("dynamicRefs"):
                check(refs_port is not None and refs_port.get("kind") == "refs",
                      "参考图端口缺少有效数据。", "material_missing", 409)
                expected_hashes = [r["image"]["sha256"] for r in spec["refs"]]
                actual_hashes = [r["sha256"] for r in refs_port["items"]]
                check(expected_hashes == actual_hashes,
                      "执行时选中的参考图顺序或内容与接单快照不一致，已停止。", "asset_mismatch", 409)
            raw, cfg = self._authorized(tx, ctx, spec)
            key = raw["id"]
            credential = self.secret(tx, cfg)
        effective = contracts.actual_ratio(spec, ratio)
        text = brief["text"]
        prompt = outbound.assemble(spec, text, ctx.body)
        ctx.note.update(action=key, target=spec["target"], model=spec["model"], test=spec["test"])
        started = time.monotonic()
        try:
            refs = tuple(self.check_material(ref) for ref in spec["refs"])
            request = transport.prepare(
                cfg["base"], spec["kind"], spec["model"], prompt,
                size=spec["size"], quality=spec["quality"], protocol=spec["protocol"],
                aspect_ratio=effective, image_size=spec["image_size"],
                purposes=tuple(r["purpose"] for r in spec["refs"]),
                system=spec["system"], refs=refs, ca=self.ca,
            )
            safe = {k: v for k, v in request.items() if k != "refs"}
            safe["refs"] = [sha(blob) for blob in refs]

            def before_send():
                for ref in spec["refs"]:
                    self.check_material(ref)
                with self.db.tx() as tx:
                    row, conn = self._authorized(tx, ctx, spec)
                    if ctx.order_resolution:
                        semantics.check_live_revocations(self.db, tx, ctx.order_resolution,
                                                        [conn] if spec.get("dynamicRefs") else [], archive=self.archive)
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
                                semantics.check_live_revocations(self.db, tx, ctx.order_resolution,
                                                                [conn] if spec.get("dynamicRefs") else [], archive=self.archive)
                            check(hmac.compare_digest(credential, self.secret(tx, conn)),
                                  "API Key 已变化。", "no_key", 409)
                    except Fault as issue:
                        self._finish_action(key, "released", fault=encode(issue.body))
                        raise
                    ctx.count("external")
                    yield

            answer = transport.submit(
                request, credential, timeout=spec["timeout"],
                proxy_mode=spec.get("proxyMode", "direct"),
                proxy_port=spec.get("proxyPort", 0),
                proxy_host=spec.get("proxyHost", "127.0.0.1"),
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
            images=answer.get("images", int(spec["kind"] != "text")),
        )
        if answer.get("modelVersion"):
            receipt["modelVersion"] = answer["modelVersion"]
        sys.audit("atelier.external_reply", ctx.run, key)
        ctx.note["receipt"] = receipt
        if spec["kind"] == "text":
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
        # Auto-learn verified image options for upstream LLM awareness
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

    def invoke_vision_judge(self, ctx, batch, data, aliases, alias_to_idx):
        """E4 Replaceable Multimodal Vision Judge — sends stripped anonymous PNG bytes to 1–3 seats."""
        spec = ctx.lock["providers"][ctx.current]
        anon_items = batch.get("anonItems")
        if anon_items:
            cand_blobs = [self.archive.data(it["image"]) for it in anon_items]
        else:
            cand_blobs = [experiments._strip_png(self.archive.get(batch["items"][alias_to_idx[al]])) for al in aliases]
        purposes = tuple("candidate" for _ in cand_blobs)
        prompt = (
            f"请对以下匿名候选图（代号：{', '.join(aliases)}）独立评审。\n"
            f"评审准则：{spec.get('rubric', '从身份一致、构图与氛围综合打分。')}\n"
            f"请仅返回 JSON：{{\"scores\":{{{', '.join(f'\"{a}\":0' for a in aliases)}}},"
            f"\"reasons\":{{{', '.join(f'\"{a}\":\"...\"' for a in aliases)}}},\"rejectAll\":false}}"
        )
        seats_out = []
        for node, s_spec in _action_specs(spec):
            with self.db.tx(False) as tx:
                raw, c = self._authorized(tx, ctx, s_spec, node=node)
                key = raw["id"]
                cred = self.secret(tx, c)
            def authorize(tx, state):
                row, live = self._authorized(tx, ctx, s_spec, state=state, node=node)
                check(hmac.compare_digest(cred, self.secret(tx, live)), "评委凭据已变化。", "no_key", 409)
                return row

            def _before():
                with self.db.tx() as tx:
                    r_row = authorize(tx, "reserved")
                    self._transition(tx, r_row, "sending", digest=req["digest"],
                                     request=encode({"aliases": aliases, "candSha": [sha(b) for b in cand_blobs]}))
                    self.advance(tx)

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

            try:
                req = transport.prepare(
                    c["base"], "judge", s_spec["model"], prompt,
                    protocol=s_spec["protocol"], system="你是独立视觉评审，仅返回严格 JSON。",
                    refs=cand_blobs, purposes=purposes, ca=self.ca,
                )
                ans = transport.submit(
                    req, cred, timeout=s_spec["timeout"],
                    proxy_mode=s_spec.get("proxyMode", "direct"),
                    proxy_port=s_spec.get("proxyPort", 0),
                    proxy_host=s_spec.get("proxyHost", "127.0.0.1"),
                    ca=self.ca, before_send=_before, final_gate=_gate,
                )
                receipt = encode({"requestId": ans.get("requestId"), "usage": ans.get("usage", {}), "received": utc()})
                try:
                    verdict = experiments.parse_vision_verdict(ans["text"], aliases)
                except Fault as exc:
                    self._finish_action(key, "confirmed", fault=encode(exc.body), receipt=receipt)
                    seats_out.append({"seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                                      "status": "abstained", "code": exc.code, "error": str(exc)})
                    continue
                self._finish_action(key, "confirmed", output=encode(verdict), receipt=receipt)
                seats_out.append({
                    "seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                    "status": "ok", "requestId": ans.get("requestId"), **verdict,
                })
            except transport.TransportError as exc:
                state = "released" if exc.state == "unsent" else exc.state
                self._finish_action(key, state, fault=encode({"code": exc.code, "error": exc.message,
                                                              "http": exc.http, "requestId": exc.requestId}))
                if state == "unknown":
                    fail(exc.message, exc.code, 409, unsettled=True)
                seats_out.append({
                    "seat": s_spec["seat"], "kind": "model", "model": s_spec["model"],
                    "status": "abstained", "code": exc.code, "error": exc.message,
                })
            finally:
                cred = None
        ctx.note.update(judgeMode="model", simulated=False, seats=seats_out,
                        candidateHashes=[sha(b) for b in cand_blobs])
        return {
            "kind": "ballots", "vision": True, "judgeMode": "model",
            "aliases": aliases, "aliasToIndex": alias_to_idx,
            "batch": batch, "seats": seats_out,
        }

    def check_probe(self, run, *, planning=False):
        """Verify same-revision trial probe completed cleanly across all external actions."""
        bundle = run["bundle"]
        specs = bundle["lock"].get("providers", {})
        projection = self.projection(bundle, run["body"], resolution=run.get("orderResolution"))
        actions = self.actions(run["id"])
        trace = {e["id"]: e for e in run["trace"] if e["status"] == "completed"}
        expected = {node for part in projection["actions"] for node, _ in _action_specs(specs[part["node"]])}
        check(expected == {a["node"] for a in actions},
              "试跑记录与当前外部节点不匹配。", "probe", 409)
        for a in actions:
            step = trace.get(a["spec"]["node"])
            check(step and a["state"] == "confirmed" and not a["fault"], "试跑未完整成功。", "probe", 409)

    def stop_at(self, run):
        with self.db.tx(False) as tx:
            raw = tx.execute("SELECT * FROM provider_grants WHERE scope='preview' AND target=?", (run,)).fetchone()
            check(raw, "缺少分步运行记录。", "not_authorized", 409)
            return parse(verified(self.db, "provider_grants", raw)["binding"])["stopAt"]
