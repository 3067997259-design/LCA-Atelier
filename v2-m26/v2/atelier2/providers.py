"""Execution-time provider capabilities, author permits and durable per-action receipts."""

from __future__ import annotations

from contextlib import contextmanager
import hmac
import re
import sys
import threading
import time

from . import capabilities, contracts, gemini, outbound, structure, transport
from .catalog import PREFIX
from .common import RUN_ID, Fault, check, encode, fail, fields, parse, plain, sha, text_value, uid, utc
from .provider_data import Registry, bounded, latest, material, setting, store, update, verified

EXTERNAL_TYPES = {PREFIX + "Generate", PREFIX + "LLM"}
RECORDS = ("spec", "request", "receipt", "image", "output", "fault")
UNSENT = ("reserved", "released")
ACTIVE = ("reserved", "sending")
LIMIT = 4


def read_action(db, raw):
    check(raw, "未找到对应动作。", "action_missing", 404)
    row = verified(db, "external_actions", raw)
    for k in RECORDS:
        if row[k] is not None:
            row[k] = parse(row[k])
    return row


def counter(rows):
    counts = dict(reserved=0, confirmed=0, unknown=0, released=0)
    for state, count in rows:
        bucket = (
            "reserved"
            if state in ACTIVE
            else "released"
            if state == "released"
            else "unknown"
            if state == "unknown"
            else "confirmed"
        )
        counts[bucket] += count
    return counts


def usage(tx, grant=None):
    base = "SELECT state, count(*) FROM external_actions"
    cond = " WHERE grant_id=?" if grant else ""
    return counter(tx.execute(base + cond + " GROUP BY state", (grant,) if grant else ()))


def _charge(params, actions):
    check(
        params.get("acceptCost") == "count",
        "金额未知，无法承诺货币上限。请明确接受按请求次数限制。",
        "cost_unknown",
        409,
    )

    if any(s["protocol"] == capabilities.GOOGLE and s["kind"] != "text" for s in actions):
        check(params.get("acceptOutput") == "variable",
              "Google 实际输出张数和费用未知。请核对后明确接受此风险，或取消。",
              "output_unknown", 409)


class Providers(Registry):
    def __init__(self, home, db, archive, stopping):
        super().__init__(home, db, archive)
        self.session = uid()
        self.directory_slot = threading.BoundedSemaphore(1)
        self.directory_job = None
        self.recent_reads = []
        self.send_lock = threading.Lock()
        self.stopping = stopping
        # No resumption, including after a crash between final request bytes and a receipt.
        with db.tx() as tx:
            self.settle(tx, None)
        db.providers = self

    def _action(self, tx, action_id):
        check(type(action_id) is str and RUN_ID.fullmatch(action_id), "外部动作 ID 无效")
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
        check(action["original"] and action["receipt"], "该动作没有可核验的原件。", "file_missing", 404)
        mime = {"PNG": "image/png", "WEBP": "image/webp", "JPEG": "image/jpeg"}[action["receipt"]["format"]]
        return self.archive.original(action["original"], action["raw_size"]), mime

    def configuration(self):
        with self.db.tx(False) as tx:
            items = {
                k + "s": [self.public(entry) for entry in latest(self.db, tx, k)]
                for k in ("connection", "model", "preset", "permission", "skill")
            }
            materials = [
                material(self.db, tx, *r)
                for r in tx.execute("SELECT id,version FROM materials ORDER BY rowid DESC")
            ]
            # No amount of later private trials can hide a still usable public grant.
            grants = [
                self._status(tx, verified(self.db, "provider_grants", r))
                for r in tx.execute(
                    "SELECT * FROM provider_grants WHERE scope='api' OR rowid IN ("
                    "SELECT rowid FROM provider_grants WHERE scope='preview' ORDER BY rowid DESC LIMIT 100"
                    ") ORDER BY rowid DESC"
                )
            ]
            public = {g["target"]: g for g in grants if g["scope"] == "api" and g["status"] == "active"}
            evidence = {}
            for raw in tx.execute(
                "SELECT * FROM external_actions WHERE state='confirmed' ORDER BY rowid DESC"
            ):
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
                        preset=n["data"].get("preset"),
                        selection=n["data"].get("selection"),
                        skill=n["data"].get("skill"),
                    )
                    for n in doc["graph"]["nodes"]
                    if "preset" in n["data"] or "selection" in n["data"]
                )
            for r in tx.execute("SELECT id FROM releases"):
                locked = self.db._version(tx, r[0])["bundle"]["lock"]
                if r[0] in public:
                    grant = public[r[0]]
                    try:
                        self.assert_current(tx)
                        for spec in locked["providers"].values():
                            self._still_valid(tx, spec)
                    except (Fault, OSError):
                        grant.update(status="blocked", remaining=0)
                refs.extend(
                    dict(
                        release=r[0],
                        node=k,
                        preset=v["preset"],
                        model=v["modelRef"],
                        skill=(v.get("skill") or {}).get("id"),
                        connection=v["connection"],
                        refs=v["refs"],
                    )
                    for k, v in locked.get("providers", {}).items()
                )
            return dict(
                items,
                test=bool(self.ca),
                materials=materials,
                grants=grants,
                usage=usage(tx),
                references=refs,
                parallel=2,
                definitions=capabilities.LIMITS,
                profiles=capabilities.PROFILES,
            )

    def cancel_directory(self, params):
        fields(params, ("id", "rev", "ticket"), ("id", "rev", "ticket"))
        self._directory_fields(params)
        with self.send_lock:
            active = self.directory_job
            check(active and active[:3] == (params["id"], params["rev"], params["ticket"]),
                  "本次目录读取已结束或已更换。", "directory_stale", 409)
            active[3].set()
            with self.db.tx() as tx:
                self.audit(tx, params["id"], "directory_cancelled", dict(rev=params["rev"]))
        return dict(ok=True, cancelled=True)

    @staticmethod
    def _directory_fields(params):
        from .common import identifier
        identifier(params["id"])
        bounded(params["rev"], 1, 2147483646, "连接修订")
        if "ticket" in params:
            ticket = params["ticket"]
            check(type(ticket) is str and RUN_ID.fullmatch(ticket), "请核对目录读取编号。", "directory_ticket")

    def discover(self, params):
        """A separately confirmed, read-only catalogue fetch. Never mutate model records."""
        keys = ("id", "rev", "pages", "confirm")
        fields(params, (*keys, "ticket"), keys)
        self._directory_fields(params)
        check(params["confirm"] is True, "请先确认本次读取目录的目标和页数。", "consent", 409)
        pages = bounded(params["pages"], 1, 3, "页数")
        rev, conn_id, ticket = params["rev"], params["id"], params.get("ticket", uid())
        cancelled = threading.Event()
        check(self.directory_slot.acquire(blocking=False), "正在读取目录，请等待该次操作结束。", "busy", 409)
        try:
            with self.send_lock:
                check(ticket not in self.recent_reads, "这次目录读取已处理，请重新确认。", "directory_used", 409)
                self.recent_reads = [*self.recent_reads[-127:], ticket]
                self.directory_job = (conn_id, rev, ticket, cancelled)

            def current(tx):
                check(not cancelled.is_set(), "已停止读取目录，不再请求下一页。已发出的请求仍可能占用配额。",
                      "directory_cancelled", 409)
                c = setting(self.db, tx, "connection", conn_id)
                check(not self.stopping.is_set() and c["enabled"] and c["rev"] == rev
                      and c["protocol"] == capabilities.GOOGLE and self.configured(c),
                      "仅已启用且修订一致的 Google 原生连接可读取目录。", "disabled", 409)
                if self.ca:
                    check("lab-" + sha(plain(self.ca).read_bytes()) == self.environment,
                          "测试证书已更改。", "test_only", 409)
                return c

            with self.db.tx() as tx:
                c = current(tx)
                key = self.secret(tx, c)
                self.audit(tx, conn_id, "directory_approved", dict(rev=rev, pages=pages))

            @contextmanager
            def gate():
                with self.send_lock:
                    with self.db.tx(False) as tx:
                        check(hmac.compare_digest(key, self.secret(tx, current(tx))),
                              "连接密钥已变化。", "disabled", 409)
                    yield

            result = transport.list_models(c["base"], key, protocol=c["protocol"], pages=pages,
                                           proxy_port=c.get("proxyPort", 0),
                                           timeout=min(20, c["timeout"]), ca=self.ca, final_gate=gate)
            with self.db.tx() as tx:
                current(tx)
                self.audit(tx, conn_id, "directory_read", dict(rev=rev, pages=result["pages"],
                                                              count=len(result["models"])))
            return dict(result, source="directory", connection=conn_id, connectionRev=rev, time=utc())
        except transport.TransportError as issue:
            with self.db.tx() as tx:
                self.audit(tx, conn_id, "directory_error", dict(rev=rev, code=issue.code))
            fail(issue.message, issue.code, 409)
        finally:
            key = None
            with self.send_lock:
                self.directory_job = None
            self.directory_slot.release()

    def _source(self, tx, data):
        a = self._action(tx, data["source"])
        check(
            a["kind"] == "text"
            and a["state"] == "confirmed"
            and a["output"]
            and a["output"].get("hash") == data["sourceHash"],
            "固定文字不完整，须重新选用原记录。",
            "fixed_input",
            409,
        )
        run = self.db._item(tx, a["run"], trace=True)
        output = a["output"]
        check(data["field"] == output["field"] and structure.schema(data) == output.get("schema", []),
              "固定字段或输出结构与原存档不一致。请回到原修订选择对应结果。", "fixed_input", 409)
        check(
            any(
                e["id"] == a["node"]
                and e["status"] == "completed"
                and e["outputs"] == structure.values(output, a["node"])
                and e["detail"]["action"] == a["id"]
                for e in run["trace"]
            ),
            "原运行缺少相符的文字端口。",
            "fixed_input",
            409,
        )
        return dict(output, action=a["id"], run=a["run"], node=a["node"], port="text")

    def _resolve(self, tx, n, refs):
        data = n["data"]
        key = data["preset"]
        check(key, "请在节点上选择已保存的预设。", "no_binding", 409)
        p = setting(self.db, tx, "preset", key)
        m = setting(self.db, tx, "model", p["model"])
        c = setting(self.db, tx, "connection", m["connection"])
        check(
            c["enabled"] and m["enabled"] and p["enabled"] and self.configured(c),
            "所选连接、模型或预设停用，或尚未重绑密钥。",
            "disabled",
            409,
        )
        kind = "text" if n["type"] == PREFIX + "LLM" else "edit" if refs else "image"
        check(
            m["capability"] == kind,
            {
                "text": "请选择文字预设。",
                "edit": "参考图必须连接到图片编辑预设。",
                "image": "纯文字请选图像生成预设。图片编辑需要先接版本参考图。",
            }[kind],
            "capability",
        )
        check(m.get("protocol", capabilities.OPENAI) == c["protocol"],
              "连接协议已变化，请重新声明模型并核对预设。", "capability", 409)
        check(m.get("endpointHash") == capabilities.receiver(c),
              "连接收件方已经改变。请在模型管理重新核对并保存此连接上的模型声明。", "capability", 409)
        dynamic = data.get("aspect_ratio") == "upstream"
        check(not dynamic or c["protocol"] == capabilities.GOOGLE,
              "仅 Google 原生图像模型支持上游画幅，切换前请断开画幅线并更改参数来源。", "capability")
        overrides = dict(data, aspect_ratio="") if dynamic else data
        if dynamic:
            # A preset's ratio is not the chosen value. Keep its own model checks
            # but never let an overridden default invalidate a different legal pair.
            capabilities.resolve(m, p, {})
            level = overrides.get("image_size") or p["image_size"]
            overrides["aspect_ratio"] = next((r for r in m["aspect_ratios"] if r and
                                               capabilities.supported_frame(r, level, kind)), "")
            check(overrides["aspect_ratio"], "模型没有可绑定的画幅。请检查分辨率与工作流。", "capability")
        params, sources = capabilities.resolve(m, p, overrides)
        check(capabilities.supported_frame(params["aspect_ratio"], params["image_size"], kind),
              "2K 编辑需指定画幅或使用上游画幅。跟随参考图可能超出本机 3200 像素上限。", "capability")
        card = capabilities.describe(m)
        check(len(refs) <= card["max_refs"], "参考图数量超过所选模型声明的上限。", "provider_refs")
        try:
            url = transport.target(c["base"], kind, m["modelId"], c["protocol"])
        except transport.TransportError as err:
            fail(err.message, err.code)
        spec = dict(
            node=n["id"],
            kind=kind,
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
            preset=key,
            presetRev=p["rev"],
            presetName=p["name"],
            purpose=p["purpose"],
            **params,
            prefix=p["prefix"],
            pattern=data.get("pattern", "{text}"),
            field=data.get("field", "text"),
            system=data.get("instruction", ""),
            contextKeys=outbound.context_keys(data),
            refs=refs,
        )
        if c.get("proxyPort"):
            spec["proxyPort"] = c["proxyPort"]
        if data.get("skill"):
            item = setting(self.db, tx, "skill", data["skill"])
            check(item["enabled"], "所选 Skill 已停用，需移除绑定或明确启用后重新预演。", "skill_disabled", 409)
            spec["skill"] = item
            # The content is an inert string, never a format string or a path.
            dest = "system" if kind == "text" else "prefix"
            spec[dest] = "\n\n".join(part for part in (spec[dest], item["content"]) if part)
        if kind == "text":
            spec.update(readDownstream=data["readDownstream"], schema=structure.schema(data))
        for ref in refs:
            perm = self._permission_for(tx, ref, c)
            ref["permissionRev"] = perm["rev"]
        return spec

    def _permission_for(self, tx, ref, conn):
        key = self.permission_id(conn["id"], ref["id"], ref["version"])
        permission = setting(self.db, tx, "permission", key, optional=True)
        check(
            permission
            and permission["enabled"]
            and permission["connectionRev"] == conn["rev"]
            and permission["vault"] == self.vault
            and permission["sha256"] == ref["image"]["sha256"]
            and permission["purpose"] == ref["purpose"],
            f"{ref['label']} v{ref['version']} 仅限本机，或目标已更改。请在素材库明确许可此连接。",
            "material_denied",
            409,
        )
        return permission

    def snapshot(self, graph, *, stop=None):
        """Pin mutable references at estimate/preview time. Releases keep these values."""
        nodes = {n["id"]: n for n in graph["nodes"]}
        refs, frozen, providers = {}, {}, {}
        links = {(e["target"], e["targetHandle"]): e["source"] for e in graph["edges"]}
        stage = {}
        if stop is not None:
            check(
                isinstance(stop, str) and stop in nodes and nodes[stop]["type"] == PREFIX + "LLM",
                "只可运行到指定的文字模型。",
                "partial",
            )
            # Every admitted producer upstream of an LLM has exactly one text
            # input, except Request. Do not require a key, asset or permission
            # for any downstream drawing to preview the rewrite on its own.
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
                            check(
                                mat["purpose"] == purpose,
                                "素材用途不匹配，不会拿全景代替近景。",
                                "material_role",
                            )
                            self.check_material(mat)
                            group.append(mat)
                        check(
                            sum(m["image"]["bytes"] for m in group) <= 32 * 1024 * 1024,
                            "参考图合计超过 32 MiB。",
                            "image_size",
                        )
                        check(
                            all(
                                nodes[e["target"]]["type"] == PREFIX + "Generate"
                                for e in graph["edges"]
                                if e["source"] == current
                            ),
                            "版本参考图请直接接图像生成，不可暗中丢弃。",
                            "capability",
                        )
                        refs[current] = group
                    elif n["type"] == PREFIX + "FixedText":
                        frozen[current] = self._source(tx, n["data"])
                for current, n in work.items():
                    if n["type"] in EXTERNAL_TYPES:
                        group = [dict(r) for r in refs.get(links.get((current, "text")), [])]
                        providers[current] = self._resolve(tx, n, group)
                contracts.compile_contracts(nodes, wiring, providers, frozen)
                if metadata:
                    # Lock the exact dependencies on this side only. Do not give
                    # the drawing step an action, a grant or a place in the stage.
                    stage["read"] = {k: providers.pop(k) for k in sorted(metadata)}
                    refs = {k: v for k, v in refs.items() if k in scope}
                check(len(providers) <= 8, "单图最多配置 8 个外部节点。", "limits")
        except Fault as error:
            location = error.body.setdefault("node", current)
            error.body["error"] = f"节点 {location} · {error}"
            raise
        return {
            k: v
            for k, v in (("providers", providers), ("materials", refs), ("frozen", frozen), ("stage", stage))
            if v
        }

    def _still_valid(self, tx, spec, *, publishing=False):
        if spec.get("skill"):
            selected = setting(self.db, tx, "skill", spec["skill"]["id"])
            check(selected["enabled"] and selected == spec["skill"],
                  "绑定的 Skill 已变更或停用，请审阅新版并重新授权。", "skill_changed", 409)
        c = setting(self.db, tx, "connection", spec["connection"])
        m = setting(self.db, tx, "model", spec["modelRef"])
        p = setting(self.db, tx, "preset", spec["preset"])
        check(
            c["enabled"]
            and m["enabled"]
            and p["enabled"]
            and self.configured(c)
            and c["rev"] == spec["connectionRev"]
            and c.get("proxyPort", 0) == spec.get("proxyPort", 0)
            and m["rev"] == spec["modelRev"]
            and c["id"] == m["connection"]
            and spec["model"] == m["modelId"]
            and spec["environment"] == self.environment
            and spec["protocol"] == c["protocol"]
            and spec["target"] == transport.target(c["base"], spec["kind"], spec["model"], c["protocol"])
            and spec.get("controls") == capabilities.describe(m)
            and (not publishing or p["rev"] == spec["presetRev"]),
            "连接、模型或授权已变化。请重新预演和授权。",
            "disabled",
            409,
        )
        # Editing a shared preset cannot rewrite a published release. A disable
        # cuts old authorizations even after re-enabling the same preset.
        for row in tx.execute(
            "SELECT * FROM provider_settings WHERE kind='preset' AND id=? AND rev>?",
            (spec["preset"], spec["presetRev"]),
        ):
            check(
                parse(verified(self.db, "provider_settings", row)["payload"])["enabled"],
                "原预设已撤权。请重新试跑。",
                "disabled",
                409,
            )
        if self.ca:
            check(
                "lab-" + sha(plain(self.ca).read_bytes()) == self.environment,
                "测试证书已更改。",
                "test_only",
                409,
            )
        for ref in spec["refs"]:
            perm = self._permission_for(tx, ref, c)
            current = material(self.db, tx, ref["id"], ref["version"])
            check(
                dict(current, permissionRev=perm["rev"]) == ref,
                "参考版本或外发许可已变。",
                "material_denied",
                409,
            )
        return c

    def check_frozen(self, bundle):
        for key, old in bundle["lock"].get("frozen", {}).items():
            n = next(n for n in bundle["graph"]["nodes"] if n["id"] == key)
            with self.db.tx(False) as tx:
                check(self._source(tx, n["data"]) == old, "历史输出已改变。", "fixed_input", 409)

    def preflight(self, item):
        """Check every selected downstream dependency before paying the first model.

        Old releases use a pinned snapshot. Disk contents, available credentials
        and permissions can change between publication, admission and execution.
        The send path still checks the specific action again at the socket.
        """
        stop = self.stop_at(item["id"]) if item["mode"] == "step" else None
        impact = self.projection(item["bundle"], item["body"], stop)
        reads = item["bundle"]["lock"].get("stage", {}).get("read", {})
        for target in reads.values():
            with self.db.tx(False) as tx:
                self._still_valid(tx, target, publishing=True)
        for part in impact["actions"]:
            spec = item["bundle"]["lock"]["providers"][part["node"]]
            try:
                for ref in spec["refs"]:
                    self.check_material(ref)
                with self.db.tx(False) as tx:
                    self._live(tx, item["id"])
                    self.secret(tx, self._still_valid(tx, spec))
            except Fault as err:
                err.body["node"] = part["node"]
                raise

    @staticmethod
    def projection(bundle, body, stop=None):
        return outbound.project(bundle["graph"], bundle["lock"], body, stop)

    def estimate(self, doc, bundle, body, stop):
        impact = self.projection(bundle, body, stop)
        # No network. Include a random, one-use permit tied to the exact body and snapshot.
        prefix = str(int(time.time()) + 600) + "." + uid()
        token = prefix + "." + self._sign(doc["id"], doc["rev"], bundle, body, prefix, stop)
        return dict(
            impact,
            approval=token,
            expires=int(prefix.split(".")[0]),
            test=bool(self.ca),
            flow=doc["id"],
            rev=doc["rev"],
            seal=bundle["seal"],
        )

    def _sign(self, flow, rev, bundle, body, prefix, stop):
        return self.db.sign(
            "single-use", [self.session, self.vault, prefix, flow, rev, bundle["seal"], body, stop]
        )

    def _manual(self, tx, item, permit, impact):
        p = permit or {}
        token = p.get("approval")
        check(
            type(token) is str and re.fullmatch(r"[0-9]{10}\.[0-9a-f]{32}\.[0-9a-f]{64}", token),
            "外部操作需先预演，再批准仅本次试跑。",
            "approval",
            409,
        )
        _charge(p, impact["actions"])
        prefix, mac = token.rsplit(".", 1)
        expires, nonce = prefix.split(".")
        expected = self._sign(
            item["flow"], item["rev"], item["bundle"], item["body"], prefix, p.get("stopAt")
        )
        check(
            hmac.compare_digest(expected, mac) and time.time() < int(expires),
            "预演已过期，或图、配置、输入有变化。请重新预演。",
            "approval",
            409,
        )
        old = tx.execute("SELECT target FROM provider_grants WHERE id=?", (nonce,)).fetchone()
        if old:
            fail("本次授权已经使用，请直接查看原记录。", "approval_used", 409, run=old[0])
        return self._create(
            tx,
            nonce,
            "preview",
            item["id"],
            item["bundle"],
            impact["count"],
            1,
            int(time.time()) + 3600,
            stop=impact["stopAt"], variable=impact["variableOutput"],
        )

    def _create(self, tx, key, scope, target, bundle, cap, parallel, expires, *, stop=None, variable=False):
        row = dict(
            id=key,
            scope=scope,
            target=target,
            created=utc(),
            expires=expires,
            cap=cap,
            parallel=parallel,
            vault=self.vault,
            binding=encode(dict(seal=bundle["seal"], stopAt=stop, cost="count", output="variable" if variable else "single")),
            status="active",
        )
        store(self.db, tx, "provider_grants", row)
        self.audit(
            tx,
            key,
            "grant",
            dict(scope=scope, target=target, cap=cap, parallel=parallel, expires=expires, cost="count",
                 output="variable" if variable else "single"),
        )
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
        check(found, "缺少外发授权。", "not_authorized", 409)
        g = verified(self.db, "provider_grants", found)
        check(
            g["status"] == "active"
            and g["vault"] == self.vault
            and g["expires"] > time.time()
            and parse(g["binding"])["seal"] == seal,
            "授权已撤销、到期或来自其他工作区。",
            "not_authorized",
            409,
        )
        return g

    def _api_grant(self, tx, version, bundle, required, *, activate=False):
        found = tx.execute(
            "SELECT id FROM provider_grants WHERE scope='api' AND target=?", (version,)
        ).fetchone()
        check(found, "当前版本尚未取得外部授权。", "not_authorized", 409)
        g = self._grant(tx, found["id"], bundle["seal"])
        state = self._status(tx, g)
        check(0 <= required <= state["remaining"], "发布版可用调用次数不足，请核对用量。", "budget", 429)
        active = tx.execute(
            "SELECT count(DISTINCT run) FROM external_actions WHERE grant_id=? AND "
            "state IN ('reserved','sending')",
            (g["id"],),
        ).fetchone()[0]
        check(activate or active < g["parallel"], "该版本已达并发上限。", "concurrency", 429)
        return g

    def switch(self, tx, version, action, grant):
        bundle = version["bundle"]
        specs = bundle["lock"]["providers"]
        self.assert_current(tx)
        for spec in specs.values():
            self._still_valid(tx, spec, publishing=action == "publish")
        if action == "publish":
            check(grant is not None, "请另行批准公开新单的外发额度。", "not_authorized", 409)
            fields(grant, ["cap", "parallel", "hours", "acceptCost", "acceptOutput"], ["cap", "parallel", "hours"])
            _charge(grant, specs.values())
            cap = bounded(grant["cap"], 1, 1000, "公开外发次数上限")
            check(cap >= len(specs), "次数上限不足以完成一单。", "budget", 409)
            parallel = bounded(grant["parallel"], 1, 2, "并发上限")
            hours = bounded(grant["hours"], 1, 720, "有效小时数")
            self._create(
                tx, uid(), "api", version["id"], bundle, cap, parallel, int(time.time()) + hours * 3600,
                variable=any(q["protocol"] == capabilities.GOOGLE and q["kind"] != "text" for q in specs.values())
            )
        else:
            self._api_grant(tx, version["id"], bundle, len(specs), activate=True)

    def reserve(self, tx, item, *, permit=None):
        """Same DB transaction as insertion of the order or trial. No sockets here."""
        bundle = item["bundle"]
        self.assert_current(tx)
        stop = (permit or {}).get("stopAt")
        impact = self.projection(bundle, item["body"], stop)
        if item["mode"] == "api":
            # Published trials already covered every external node. A new input
            # may explicitly select the local arm and spend zero actions.
            for key in impact["skipped"]:
                self._still_valid(tx, bundle["lock"]["providers"][key])
            grant = self._api_grant(tx, item["release"], bundle, impact["count"])
        else:
            grant = self._manual(tx, item, permit, impact)
        for seq, part in enumerate(impact["actions"], 1):
            spec = bundle["lock"]["providers"][part["node"]]
            self._still_valid(tx, spec, publishing=item["mode"] != "api")
            row = dict(
                id=uid(),
                run=item["id"],
                node=spec["node"],
                seq=seq,
                grant_id=grant["id"],
                kind=spec["kind"],
                connection=spec["connection"],
                created=utc(),
                updated=utc(),
                state="reserved",
                spec=encode(spec),
                digest=None,
                request=None,
                receipt=None,
                original=None,
                raw_size=None,
                image=None,
                output=None,
                fault=None,
            )
            store(self.db, tx, "external_actions", row)
            self.audit(tx, row["id"], "reserved", dict(run=item["id"], node=spec["node"], grant=grant["id"]))

    def _transition(self, tx, raw, state, **change):
        row = verified(self.db, "external_actions", raw)
        before = row["state"]
        check(
            state
            in {
                "reserved": {"sending", "released"},
                "sending": {"confirmed", "unknown", "rejected", "released"},
                "unknown": {"acknowledged"},
            }.get(before, ()),
            "该动作已登记，不能再次执行。",
            "settled",
            409,
        )
        update(self.db, tx, "external_actions", row, state=state, updated=utc(), **change)
        self.audit(tx, row["id"], state, dict(previous=before, run=row["run"]))

    def settle(self, tx, run):
        query = "SELECT * FROM external_actions WHERE state IN ('reserved','sending')"
        if run:
            query += " AND run=?"
        for raw in tx.execute(query, (run,) if run else ()).fetchall():
            state = "released" if raw["state"] == "reserved" else "unknown"
            self._transition(
                tx, raw, state, fault=encode({"code": "interrupted" if state == "unknown" else "unsent"})
            )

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
        check(type(key) is str and RUN_ID.fullmatch(key), "需要完整 ID。")
        with self.db.tx() as tx:
            if op == "revoke":
                raw = tx.execute("SELECT * FROM provider_grants WHERE id=?", (key,)).fetchone()
                check(raw, "授权不存在。", "not_found", 404)
                g = verified(self.db, "provider_grants", raw)
                update(self.db, tx, "provider_grants", g, status="revoked")
                self.advance(tx)
                pending = tx.execute(
                    "SELECT * FROM external_actions WHERE grant_id=? AND state='reserved'", (key,)
                ).fetchall()
            elif op == "cancel":
                run = self.db._item(tx, key)
                check(
                    run["state"] in ("queued", "running") and run["bundle"]["lock"].get("providers"),
                    "无法取消本次运行。已发送的操作需按原单核对。",
                    "settled",
                    409,
                )
                pending = tx.execute(
                    "SELECT * FROM external_actions WHERE run=? AND state='reserved'", (key,)
                ).fetchall()
            elif op == "ack":
                text_value(params.get("note"), 240, "核对说明")
                raw = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
                check(raw and raw["state"] == "unknown", "请选待核对的动作。", "settled", 409)
                self._transition(tx, raw, "acknowledged")
                pending = []
            else:
                fail("未识别的授权操作。")
            for raw in pending:
                self._transition(tx, raw, "released", fault=encode({"code": op}))
            self.audit(tx, key, op, {"note": params.get("note", "")})
            return dict(id=key, op=op, released=len(pending), ok=True)

    def _live(self, tx, run):
        check(not self.stopping.is_set(), "画室正在停机，不再发起新动作。", "stopping", 503)
        check(
            not tx.execute(
                "SELECT 1 FROM provider_events WHERE target=? AND event='cancel'", (run,)
            ).fetchone(),
            "已停止后续动作。已发出的上游请求可能计费，请查看外部记录。",
            "cancelled",
            409,
        )

    def live(self, run):
        with self.db.tx(False) as tx:
            self._live(tx, run)

    def _authorized(self, tx, ctx, spec, *, state="reserved"):
        self._live(tx, ctx.run)
        for target in ctx.lock.get("stage", {}).get("read", {}).values():
            self._still_valid(tx, target, publishing=True)
        raw = tx.execute(
            "SELECT * FROM external_actions WHERE run=? AND node=?", (ctx.run, ctx.current)
        ).fetchone()
        action = read_action(self.db, raw)
        check(
            action["state"] == state and action["spec"] == spec and action["kind"] == spec["kind"],
            "此动作未获授权，已撤销或已发送。",
            "not_authorized",
            409,
        )
        grant = self._grant(tx, action["grant_id"], ctx.item["bundle"]["seal"])
        if spec["protocol"] == capabilities.GOOGLE and spec["kind"] != "text":
            check(parse(grant["binding"]).get("output") == "variable",
                  "原授权未接受实际出图数量未知的风险。请重新预演。", "output_unknown", 409)
        scope = "api" if ctx.item["mode"] == "api" else "preview"
        check(
            grant["scope"] == scope and grant["target"] == (ctx.item["release"] or ctx.run),
            "外发授权与运行不一致。",
            "not_authorized",
            409,
        )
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
        receipt.update(format=answer["format"], normalization="白底 RGB PNG，去除文件元数据")
        # Commit the raw artifact independently. A conversion failure cannot erase
        # the original, usage, provider id, or permission already consumed.
        with self.db.tx() as tx:
            a = tx.execute("SELECT * FROM external_actions WHERE id=?", (key,)).fetchone()
            row = verified(self.db, "external_actions", a)
            check(row["state"] == "sending", "动作已结束。", "settled", 409)
            update(
                self.db,
                tx,
                "external_actions",
                row,
                original=stored,
                raw_size=len(raw),
                receipt=encode(receipt),
                updated=utc(),
            )
            self.audit(tx, key, "received", dict(original=stored))
        image = self.archive.put(answer["image"])
        self._finish_action(key, "confirmed", image=encode(image))
        return image

    def invoke(self, ctx, brief, ratio=None):
        spec = ctx.lock["providers"][ctx.current]
        check(
            not brief.get("refs")
            and brief.get("materials", [])
            == [{k: v for k, v in ref.items() if k != "permissionRev"} for ref in spec["refs"]],
            "实际输入参考与批准内容不一致。",
            "material_mismatch",
            409,
        )
        effective = contracts.actual_ratio(spec, ratio)
        text = brief["text"]
        projection = self.projection(ctx.item["bundle"], ctx.body, ctx.stop)
        item = next((i for i in projection["actions"] if i["node"] == ctx.current), None)
        prompt = outbound.assemble(spec, text, ctx.body)
        check(
            item and (item["pending"] or item["prompt"] == prompt),
            "实际输入与授权的外发内容不一致。",
            "not_authorized",
            409,
        )
        with self.db.tx(False) as tx:
            raw, cfg = self._authorized(tx, ctx, spec)
            key = raw["id"]
            credential = self.secret(tx, cfg)
        ctx.note.update(action=key, target=spec["target"], model=spec["model"], test=spec["test"])
        started = time.monotonic()
        try:
            refs = tuple(self.check_material(ref) for ref in spec["refs"])
            request = transport.prepare(
                cfg["base"],
                spec["kind"],
                spec["model"],
                prompt,
                size=spec["size"],
                quality=spec["quality"],
                protocol=spec["protocol"],
                aspect_ratio=effective,
                image_size=spec["image_size"],
                purposes=tuple(r["purpose"] for r in spec["refs"]),
                system=spec["system"],
                refs=refs,
                ca=self.ca,
            )
            check(request["url"] == spec["target"], "实际目标与授权不一致。", "not_authorized", 409)
            safe = {k: v for k, v in request.items() if k != "refs"}
            safe["refs"] = [sha(blob) for blob in refs]

            def before_send():
                # Revalidate after TLS (including revocation during a slow handshake).
                for ref in spec["refs"]:
                    self.check_material(ref)
                with self.db.tx() as tx:
                    row, conn = self._authorized(tx, ctx, spec)
                    check(
                        hmac.compare_digest(credential, self.secret(tx, conn)),
                        "凭据已发生变化。",
                        "no_key",
                        409,
                    )
                    self._transition(tx, row, "sending", digest=request["digest"], request=encode(safe))
                    self.advance(tx)
                sys.audit("atelier.external_send", ctx.run, key)

            @contextmanager
            def final_gate():
                with self.send_lock:
                    try:
                        with self.db.tx(False) as tx:
                            _, conn = self._authorized(tx, ctx, spec, state="sending")
                            check(
                                hmac.compare_digest(credential, self.secret(tx, conn)),
                                "凭据已发生变化。",
                                "no_key",
                                409,
                            )
                    except Fault as issue:
                        # We have proof that no HTTP bytes have been handed to the socket yet.
                        self._finish_action(key, "released", fault=encode(issue.body))
                        raise
                    ctx.count("external")
                    yield

            answer = transport.submit(
                request,
                credential,
                timeout=spec["timeout"],
                proxy_port=spec.get("proxyPort", 0),
                ca=self.ca,
                before_send=before_send,
                final_gate=final_gate,
            )
        except transport.TransportError as problem:
            state = "released" if problem.state == "unsent" else problem.state
            fault = dict(
                code=problem.code, error=problem.message, http=problem.http, requestId=problem.requestId
            )
            if spec["protocol"] == capabilities.GOOGLE:
                fault.update(images=problem.images, usage=problem.usage)
            self._finish_action(key, state, fault=encode(fault))
            fail(problem.message, problem.code, 409, unsettled=state == "unknown")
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
                output = outbound.selected_text(answer, spec, ctx.body, text)
            except Fault as problem:
                self._finish_action(
                    key,
                    "confirmed",
                    receipt=encode(receipt),
                    output=encode({"response": answer["text"]}),
                    fault=encode(problem.body),
                )
                raise
            self._finish_action(key, "confirmed", output=encode(output), receipt=encode(receipt))
            ctx.note.update(hash=output["hash"], field=spec["field"])
            return structure.values(output, ctx.current)
        image = self._image(key, answer, receipt)
        ctx.count("draws")
        return {
            "image": dict(image, id=uid(), run=ctx.run, job=ctx.job, node=ctx.current, slot=0, action=key)
        }

    def check_probe(self, run, *, planning=False):
        bundle = run["bundle"]
        specs = bundle["lock"]["providers"]
        projection = self.projection(bundle, run["body"])
        check(
            planning or not projection["skipped"],
            "试跑未覆盖外部节点 " + "、".join(projection["skipped"]),
            "coverage",
            409,
        )
        actions = self.actions(run["id"])
        trace = {e["id"]: e for e in run["trace"] if e["status"] == "completed"}
        check(
            set(specs) - set(projection["skipped"]) == {a["node"] for a in actions},
            "缺少外部动作回执。",
            "probe",
            409,
        )
        self.check_frozen(bundle)
        for a in actions:
            spec = specs[a["node"]]
            step = trace.get(a["node"])
            check(
                step
                and a["state"] == "confirmed"
                and spec == a["spec"]
                and not a["fault"]
                and a["receipt"]
                and step["detail"].get("action") == a["id"],
                "外部回执无法核对。",
                "probe",
                409,
            )
            with self.db.tx(False) as tx:
                cfg = self._still_valid(tx, spec)
                self.secret(tx, cfg)
            incoming = step["inputs"]["text"]["text"]
            effective = contracts.actual_ratio(spec, step["inputs"].get("ratio"))
            if "ratioBinding" in spec:
                link = spec["ratioBinding"]
                check(trace[link["node"]]["outputs"][link["port"]] == step["inputs"]["ratio"],
                      "上游枚举值与图像请求不一致。", "probe", 409)
            prompt = outbound.assemble(spec, incoming, run["body"])
            request = transport.prepare(
                cfg["base"],
                spec["kind"],
                spec["model"],
                prompt,
                size=spec["size"],
                quality=spec["quality"],
                protocol=spec["protocol"],
                aspect_ratio=effective,
                image_size=spec["image_size"],
                purposes=tuple(r["purpose"] for r in spec["refs"]),
                system=spec["system"],
                ca=self.ca,
                refs=tuple(self.check_material(ref) for ref in spec["refs"]),
            )
            check(
                request["digest"] == a["request"]["digest"] == a["digest"]
                and step["detail"]["receipt"] == a["receipt"],
                "外发输入摘要不匹配。",
                "probe",
                409,
            )
            if a["kind"] == "text":
                check(
                    a["output"]
                    == outbound.selected_text({"text": a["output"]["response"]}, spec, run["body"], incoming)
                    and step["outputs"] == structure.values(a["output"], a["node"]),
                    "文字原件或输入不一致。",
                    "probe",
                    409,
                )
            else:
                self.archive.original(a["original"], a["raw_size"])
                self.archive.get(a["image"])
                pic = step["outputs"]["image"]
                check(
                    pic["action"] == a["id"] and all(pic[k] == v for k, v in a["image"].items()),
                    "图片原件无法核对。",
                    "probe",
                    409,
                )

    def stop_at(self, run):
        with self.db.tx(False) as tx:
            raw = tx.execute(
                "SELECT * FROM provider_grants WHERE scope='preview' AND target=?", (run,)
            ).fetchone()
            check(raw, "没有分段授权。", "not_authorized", 409)
            return parse(verified(self.db, "provider_grants", raw)["binding"])["stopAt"]
