"""Short SQLite transactions. The database records who owns a run before the runner starts."""
from __future__ import annotations

from contextlib import contextmanager
import hmac
from pathlib import Path
import secrets
import sqlite3
import threading

from . import graph, migration, semantics, scene_records
from .common import (Fault, atomic, check, digest, encode, fail, fields, identifier, parse, plain,
                     text_value, uid, utc)
from .identity import archive_token
from .provider_data import setting, store, update, verified
from .scene_contract import SCENE_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, rev INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS revisions(
    flow TEXT NOT NULL, rev INTEGER NOT NULL, name TEXT NOT NULL, updated TEXT NOT NULL,
    graph TEXT NOT NULL, proof TEXT NOT NULL, PRIMARY KEY(flow,rev));
CREATE TABLE IF NOT EXISTS releases(
    id TEXT PRIMARY KEY, seq INTEGER UNIQUE NOT NULL, flow TEXT NOT NULL, rev INTEGER NOT NULL,
    name TEXT NOT NULL, created TEXT NOT NULL, bundle TEXT NOT NULL, probe TEXT NOT NULL,
    proof TEXT NOT NULL, FOREIGN KEY(flow,rev) REFERENCES revisions(flow,rev));
CREATE TABLE IF NOT EXISTS routes(
    epoch INTEGER PRIMARY KEY, release TEXT NOT NULL REFERENCES releases(id), previous TEXT,
    created TEXT NOT NULL, action TEXT NOT NULL, proof TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, job TEXT NOT NULL UNIQUE, mode TEXT NOT NULL, flow TEXT NOT NULL,
    rev INTEGER NOT NULL, release TEXT REFERENCES releases(id), parent TEXT REFERENCES runs(id),
    idem TEXT UNIQUE, created TEXT NOT NULL, body TEXT NOT NULL, bundle TEXT NOT NULL,
    binding TEXT NOT NULL, state TEXT NOT NULL, updated TEXT NOT NULL, step TEXT,
    result TEXT, proof TEXT, FOREIGN KEY(flow,rev) REFERENCES revisions(flow,rev));
CREATE TABLE IF NOT EXISTS events(
    seq INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id), event TEXT NOT NULL,
    time TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS run_events ON events(run,seq);
CREATE INDEX IF NOT EXISTS run_time ON runs(created DESC);
PRAGMA user_version=1;
"""

STARTERS = (("sample", "书架间的相遇", "sample"),
            ("scene_local", "语义场景 · 本机预览", "scene-local"),
            ("jury", "三稿与盲审", "jury"),
            ("branch", "海岸或星空", "branch"),
            ("shot_card", "镜头 · 直出构图", "shot-card"),
            ("shot_relay", "镜头 · 导演与精修", "shot-relay"),
            ("shot_audit", "镜头 · 三席受审", "shot-audit"),
            ("shot_guided", "镜头 · 引导图与三席受审", "shot-guided"))
FROZEN = ("id", "job", "mode", "flow", "rev", "release", "parent", "idem", "created", "body", "bundle")


def _integer(v):
    return type(v) is int and 1 <= v <= 2_147_483_647


def _name(name):
    return text_value(name, 40, "工作流名称").strip()


def _same(current, expected):
    check(_integer(expected), "请提供上次读取的确切修订号。", "revision_required")
    check(expected == current, f"草稿已由其他窗口改到 r{current}。请刷新或另存副本。", "conflict", 409,
          current=current)


def _expect(value, epoch):
    check(type(value) is int and value >= 0, "需要当前入口序号 epoch。", "epoch_required")
    check(value == epoch, "入口已切换，请重新查看发布记录。", "conflict", 409, epoch=epoch)


class Journal:
    def __init__(self, home: Path, stamp: str):
        self.guard = threading.RLock()
        self.providers = None
        self.unconfirmed = {}
        self.signing = hmac.digest(archive_token(home).encode(), b"atelier-archive-v1", "sha256")
        path = plain(home / "atelier.sqlite")
        marker = plain(home / "workspace.json")
        has_database = path.is_file()
        for suffix in ("-wal", "-shm", "-journal"):
            plain(home / (path.name + suffix))
        check(not marker.exists() or has_database, "原工作区缺少主数据库，已停止。请恢复整套备份。", "missing_db", 409)
        self.db = db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            check(version not in (1, 2, 3), "旧工作区须用原版本打开，请在本版建立新工作区。", "legacy_home", 409)
            check(version == migration.VERSION or (version == 0 and not marker.exists() and not
                  db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()),
                  "无法识别工作区版本，未执行迁移。请恢复配套版本。", "schema", 409)
            check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok",
                  "工作区校验失败，请先恢复备份。", "database", 409)
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            if not version:
                db.executescript("BEGIN IMMEDIATE;" + SCHEMA)
                migration.upgrade(db)
                db.execute("COMMIT")
            with self.tx() as tx:
                identity = tx.execute("SELECT value FROM meta WHERE k='identity'").fetchone()
                if not identity:
                    check(not marker.exists() and not tx.execute("SELECT 1 FROM drafts LIMIT 1").fetchone(),
                          "工作区身份缺失，请恢复整套备份。", "identity", 409)
                    tx.execute("INSERT INTO meta VALUES('identity',?)", (stamp,))
                    tx.execute("INSERT INTO meta VALUES('space',?)", (uid(),))
                    tx.execute("INSERT INTO meta VALUES('workspace_id',?)", (uid(),))
                    for flow, name, kind in STARTERS:
                        self._revision(tx, flow, name, 1, graph.template(kind))
                else:
                    check(identity[0] == stamp, "调用凭据与已有工作区不匹配，请恢复同一份备份。", "identity", 409)
                self.space = tx.execute("SELECT value FROM meta WHERE k='space'").fetchone()[0]
                wid_row = tx.execute("SELECT value FROM meta WHERE k='workspace_id'").fetchone()
                check(wid_row is not None, "缺少工作区公开标识，请核对备份。", "identity", 409)
                self.workspace_id = wid_row[0]
                seal_data = [self.space, self.workspace_id, stamp]
                if not identity:
                    tx.execute("INSERT INTO meta VALUES('workspace_seal',?)", (self.sign("workspace",seal_data),))
                else:
                    seal = tx.execute("SELECT value FROM meta WHERE k='workspace_seal'").fetchone()
                    check(seal is not None, "缺少工作区身份校验信息。", "identity",409)
                    self._verify("workspace",seal_data,seal[0])
                expected = {"application": "atelier-v2", "space": self.space, "workspace_id": self.workspace_id}
                if marker.exists():
                    check(parse(marker.read_bytes()) == expected, "工作区标记不符", "identity", 409)
                migration.upgrade(tx)
            if not marker.exists():
                atomic(marker, encode(expected).encode())
            self.recover()
        except BaseException:
            db.close()
            raise

    def close(self):
        with self.guard:
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                self.db.close()

    def writable(self):
        with self.guard:
            check(not self.unconfirmed,
                  "回执写入中断，已暂停接单。请检查磁盘空间并停机重开，按原请求键核对，切勿另投。",
                  "storage", 503, pending=len(self.unconfirmed))

    @contextmanager
    def tx(self, write=True):
        with self.guard:
            if write:
                self.writable()
            self.db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise

    def sign(self, kind, data):
        return hmac.digest(self.signing, (kind + "\n" + encode(data)).encode(), "sha256").hex()

    def _verify(self, kind, data, seal):
        check(type(seal) is str and seal.isascii() and secrets.compare_digest(self.sign(kind, data), seal),
              "历史记录与原签名不一致，请检查备份。", "archive_mismatch", 409)

    def _revision(self, tx, id, name, rev, document):
        row = dict(id=id, name=name, rev=rev, updated=utc(), graph=document)
        tx.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?)",
                   (id, rev, name, row["updated"], encode(document), self.sign("revision", row)))
        if rev == 1:
            tx.execute("INSERT INTO drafts VALUES(?,1)", (id,))
        else:
            check(tx.execute("UPDATE drafts SET rev=? WHERE id=? AND rev=?", (rev, id, rev-1)).rowcount == 1,
                  "修订冲突", "conflict", 409)
        return row

    def _flow(self, tx, id, rev=None, *, expect=None):
        identifier(id, "工作流 ID")
        current = tx.execute("SELECT d.rev, (SELECT MAX(r.rev) FROM revisions r WHERE r.flow=d.id) "
                             "FROM drafts d WHERE d.id=?", (id,)).fetchone()
        check(current, "未找到工作流", "missing_flow", 404)
        check(current[0] == current[1], "草稿指向与修订历史不符，请核对备份。", "archive_mismatch", 409)
        if expect is not None:
            _same(current[0], expect)
        if rev is None:
            rev = current[0]
        check(_integer(rev), "修订号无效")
        raw = tx.execute("SELECT * FROM revisions WHERE flow=? AND rev=?", (id, rev)).fetchone()
        check(raw, "没有这份草稿修订", "not_found", 404)
        row = dict(id=id, rev=rev, name=raw["name"], updated=raw["updated"], graph=parse(raw["graph"]))
        self._verify("revision", row, raw["proof"])
        return row

    def flow(self, id, rev=None):
        with self.tx(False) as tx:
            return self._flow(tx, id, rev)

    def current(self, id, expected):
        check(_integer(expected), "需要上次读取的修订号", "revision_required")
        with self.tx(False) as tx:
            return self._flow(tx, id, expect=expected)

    def new(self, params):
        fields(params, ["id", "name", "source", "template", "rev", "graph"], ["name"])
        id = identifier(params.get("id", "flow_" + uid()[:10]), "工作流 ID")
        name = _name(params["name"])
        with self.tx() as tx:
            check(not tx.execute("SELECT 1 FROM drafts WHERE id=?", (id,)).fetchone(), "此工作流 ID 已存在", "duplicate", 409)
            if "graph" in params:
                check(not {"source", "template", "rev"}.intersection(params), "另存新图不能同时指定模板")
                doc = graph.normalize(params["graph"])
            elif "source" in params:
                check("template" not in params and _integer(params.get("rev")), "复制时需要指定源草稿修订号")
                doc = self._flow(tx, params["source"], expect=params["rev"])["graph"]
            else:
                check("rev" not in params, "新建模板不接受修订号")
                doc = graph.template(params.get("template", "blank"))
            return self._revision(tx, id, name, 1, doc)

    def save(self, params):
        fields(params, ["flow", "name", "rev", "graph"], ["flow", "name", "graph"])
        check(_integer(params.get("rev")), "保存前请提供上次读取的修订号", "revision_required")
        with self.tx() as tx:
            current = self._flow(tx, params["flow"], expect=params["rev"])
            doc = graph.normalize(params["graph"])
            name = _name(params["name"])
            if current["name"] == name and current["graph"] == doc:
                return current
            return self._revision(tx, current["id"], name, current["rev"] + 1, doc)

    def diff(self, id, rev):
        with self.tx(False) as tx:
            new = self._flow(tx, id)
            old = self._flow(tx, id, rev)
            return {"from": rev, "to": new["rev"], "change": graph.difference(old["graph"], new["graph"]),
                    "renamed": old["name"] != new["name"]}

    def archive(self, params):
        """A reversible view preference tied to the revision the author saw. Never delete work."""
        fields(params, ["flow", "rev", "archived"], ["flow", "rev", "archived"])
        check(type(params["archived"]) is bool and _integer(params["rev"]), "需要明确修订号及收起状态。")
        with self.tx() as tx:
            doc = self._flow(tx, params["flow"], expect=params["rev"])
            check(doc["id"] not in {f[0] for f in STARTERS}, "内置示例始终保留在列表中。", "starter", 409)
            key = "archive:" + doc["id"]
            if params["archived"]:
                marker = self.sign("shelf", [doc["id"], doc["rev"]])
                tx.execute("INSERT OR REPLACE INTO meta(k,value) VALUES (?,?)", (key, marker))
            else:
                tx.execute("DELETE FROM meta WHERE k=?", (key,))
            return dict(params, name=doc["name"])

    def _route(self, tx):
        current = tx.execute("SELECT * FROM routes ORDER BY epoch DESC LIMIT 1").fetchone()
        if current is None:
            check(not tx.execute("SELECT 1 FROM releases LIMIT 1").fetchone(), "缺少入口指向", "archive_mismatch", 409)
            return {"active": None, "epoch": 0}
        row = dict(current)
        self._verify("route", row, row.pop("proof"))
        return {"active": row["release"], "epoch": row["epoch"]}

    def _version(self, tx, id):
        check(type(id) is str, "发布号无效")
        found = tx.execute("SELECT * FROM releases WHERE id=?", (id,)).fetchone()
        check(found, "指定发布不存在", "not_found", 404)
        row = dict(found)
        row["bundle"] = parse(row["bundle"])
        self._verify("release", row, row.pop("proof"))
        return row

    def route(self, version=None):
        with self.tx(False) as tx:
            route = self._route(tx)
            target = version if version is not None else route["active"]
            return route, self._version(tx, target) if target else None

    def state(self):
        with self.tx(False) as tx:
            route = self._route(tx)
            flows = []
            marks = dict(tx.execute("SELECT k,value FROM meta WHERE k LIKE 'archive:%'"))
            for flow in tx.execute("SELECT d.id FROM drafts d LEFT JOIN revisions r "
                                   "ON d.id=r.flow AND d.rev=r.rev ORDER BY r.updated DESC, r.rowid DESC"):
                verified = self._flow(tx, flow["id"])
                # Expose only control capabilities. Copies and rewired drafts may
                # legitimately behave differently from the original template.
                nodes = verified.pop("graph")["nodes"]
                verified["sceneTraits"] = graph.scene_traits(nodes)
                verified["archived"] = (marks.get("archive:" + verified["id"]) ==
                                        self.sign("shelf", [verified["id"], verified["rev"]]))
                flows.append(verified)
            releases = []
            for r in tx.execute("SELECT id FROM releases ORDER BY seq DESC"):
                row = self._version(tx, r[0])
                bundle = row.pop("bundle")
                releases.append(dict(row, hash=bundle["lock"]["hash"], seal=bundle["seal"],
                                     external=bool(bundle["lock"].get("providers")),
                                     legacy=bundle["lock"].get("format", 1) == 1))
            routes = []
            expected, active = route["epoch"], route["active"]
            for event in tx.execute("SELECT * FROM routes ORDER BY epoch DESC LIMIT 100"):
                step = dict(event)
                self._verify("route", step, step.pop("proof"))
                check((step["epoch"], step["release"]) == (expected, active),
                      "切换历史不连续，已停止读取。", "archive_mismatch", 409)
                expected, active = expected - 1, step["previous"]
                routes.append(step)
            check(len(routes) == min(100, route["epoch"]), "切换记录缺失，请核对备份。", "archive_mismatch", 409)
            # This is a pointer only. Loading the run still checks its full
            # signed record and bytes. API orders and publication probes must
            # not displace what the author last tried, even on a new port.
            previews = dict(tx.execute("SELECT flow,id FROM runs WHERE rowid IN "
                                       "(SELECT MAX(rowid) FROM runs WHERE mode IN ('preview','step') "
                                       "AND id NOT IN (SELECT value FROM json_each(?)) GROUP BY flow)",
                                       (encode(scene_records.hidden(self,tx)),)))
            return dict(route, flows=flows, releases=releases, routes=routes, space=self.space,
                        workspaceId=self.workspace_id, latestPreviews=previews)

    def switch(self, epoch, *, version=None, flow=None, bundle=None, probe=None, grant=None):
        with self.tx() as tx:
            before = self._route(tx)
            _expect(epoch, before["epoch"])
            if version is None:
                doc = self._flow(tx, flow["id"], expect=flow["rev"])
                src_hash = bundle["lock"].get("sourceGraphHash")
                graph_ok = (digest(doc["graph"]) == src_hash) if src_hash else (bundle["graph"] == doc["graph"])
                check(doc == flow and graph_ok, "草稿已更新，请重新发布。", "conflict", 409)
                probe = probe or ""
                if probe:
                    tested = self._item(tx, probe)
                    mode = "preview" if bundle["lock"].get("providers") else "check"
                    old_exec = tested["bundle"]["lock"].get("executionHash", tested["bundle"]["lock"]["hash"])
                    new_exec = bundle["lock"].get("executionHash", bundle["lock"]["hash"])
                    check(tested["state"] == "delivered" and tested["mode"] == mode
                          and tested["flow"] == doc["id"] and old_exec == new_exec,
                          "试跑记录与当前工作流逻辑不匹配。", "probe", 409)
                else:
                    fail("发布必须绑定同修订的成功试跑记录。", "probe", 409)
                seq = tx.execute("SELECT COALESCE(MAX(seq),0) + 1 FROM releases").fetchone()[0]
                row = dict(id="V" + str(seq), seq=seq, flow=doc["id"], rev=doc["rev"], name=doc["name"],
                           created=utc(), bundle=bundle, probe=probe)
                tx.execute("INSERT INTO releases VALUES(:id,:seq,:flow,:rev,:name,:created,:bundle,:probe,:proof)",
                           dict(row, bundle=encode(bundle), proof=self.sign("release", row)))
                version = self._version(tx, row["id"])
                check(version == row, "版本读回不符", "readback", 409)
                action = "publish"
            else:
                check(version == self._version(tx, version["id"]), "历史版本已变化", "conflict", 409)
                action = "activate"
            if version["bundle"]["lock"].get("providers"):
                self.providers.switch(tx, version, action, grant)
            row = dict(epoch=epoch + 1, release=version["id"], previous=before["active"], created=utc(), action=action)
            tx.execute("INSERT INTO routes VALUES(:epoch,:release,:previous,:created,:action,:proof)",
                       dict(row, proof=self.sign("route", row)))
            return dict(self._route(tx), previous=before["active"], probe=version["probe"])

    def _record(self, tx, id, kind, data):
        event = dict(run=id, event=kind, time=utc(), payload=data)
        tx.execute("INSERT INTO events(run,event,time,payload,proof) VALUES (?,?,?,?,?)",
                   (id, kind, event["time"], encode(data), self.sign("event", event)))

    def _add(self, tx, mode, flow, rev, bundle, body, *, version=None, idem=None, parent=None):
        self.writable()
        pending = tx.execute("SELECT COUNT(*) FROM runs WHERE state IN ('queued','running')").fetchone()[0]
        check(pending < 16, "本机待处理队列已满，请稍后再试。", "busy", 429)
        bind = dict(id=uid(), job=uid(), mode=mode, flow=flow, rev=rev, bundle=bundle,
                    body=body, release=version, parent=parent, created=utc(), idem=idem)
        tx.execute("INSERT INTO runs(id,job,mode,flow,rev,release,parent,idem,created,body,bundle,binding,state,updated) "
                   "VALUES(:id,:job,:mode,:flow,:rev,:release,:parent,:idem,:created,:body,:bundle,:binding,'queued',:created)",
                   dict(bind, body=encode(body), bundle=encode(bundle), binding=self.sign("bind", bind)))
        self._record(tx, bind["id"], "accepted", {"job": bind["job"], "release":version, "seal":bundle["seal"]})
        return self._item(tx, bind["id"])

    @contextmanager
    def _intake(self, *, lookup=False):
        """Only this transaction's own INSERT can have an unclaimed job.

        A lost COMMIT acknowledgement must not leave a durable queued row with
        no worker. A lookup of another caller's job must never settle it.
        """
        with self.guard:
            staged = []
            try:
                with self.tx(not (lookup and self.unconfirmed)) as tx:
                    def insert(*args, **kw):
                        staged.append(self._add(tx, *args, **kw))
                        return staged[-1]
                    yield tx, insert
            except (OSError, sqlite3.Error):
                if staged:
                    run = staged[0]["id"]
                    try:
                        self._receipt_item(run)
                    except Fault as error:
                        if error.code == "not_found":
                            fail("没有登记本次运行，请检查存储后再用原请求核对。", "intake", 503)
                        raise
                    except (OSError, sqlite3.Error):
                        pass  # reconcile will retry the read and pause writes if needed
                    for row in staged:
                        self.reconcile(row["id"])
                    if len(staged)>1:
                        fail("成组受理回执未确认，请重开原对照查看状态，不要另投。", "intake", 503)
                    fail("受理回执未确认。请用原请求键或运行号核对，不要另投。", "intake", 503, run=run)
                fail("本机无法确认接单状态。请检查存储并用原请求核对。", "intake", 503)

    def _save_snapshot(self, tx, run_id, release_id, release_seal, request_hash, resolved):
        row = dict(
            run=run_id, release=release_id, release_seal=release_seal,
            rule_version=resolved["ruleVersion"], request_hash=request_hash,
            resolved=encode(resolved), created=utc(),
        )
        store(self, tx, "order_snapshots", row)

    def _load_snapshot(self, tx, run_id):
        raw = tx.execute("SELECT * FROM order_snapshots WHERE run=?", (run_id,)).fetchone()
        if raw is None:
            return None
        row = verified(self, "order_snapshots", raw)
        return parse(row["resolved"])

    def lookup(self, key, body):
        """Strictly read-only lookup by idempotency key + exact canonical body. Never inserts."""
        with self.tx(False) as tx:
            old = tx.execute("SELECT id FROM runs WHERE idem=?", (key,)).fetchone()
            check(old is not None, "未找到原单。", "order_not_found", 404)
            item = self._item(tx, old[0])
            check(encode(item["body"]) == encode(body) and item["mode"] == "api",
                  "同一个请求键已用于其他正文。", "key_conflict", 409)
            return item

    def accept(self, key, body):
        """Read-before-assign under the same write lease. Never replay an unknown, failed or old run."""
        with self._intake(lookup=True) as (tx, insert):
            old = tx.execute("SELECT id FROM runs WHERE idem=?", (key,)).fetchone()
            if old:
                item = self._item(tx, old[0])
                check(encode(item["body"]) == encode(body) and item["mode"] == "api",
                      "同一个请求键已用于其他正文。请复领取旧单或使用新键。", "key_conflict", 409)
                return item, False
            route = self._route(tx)
            release = route["active"]
            check(release, "尚无已批准的版本", "no_release", 409)
            selected = self._version(tx, release)
            bundle = selected["bundle"]
            check(bundle["lock"].get("format") == 2,
                  "保留了旧版本记录。新请求需要先在新版重新校验并发布。", "legacy_release", 409)
            info = graph.describe_graph(bundle["graph"])
            live_mode = "external" if (info["hasExternalBranch"] or bool(bundle["lock"].get("providers"))) else "local"
            if body.get("schema") in (SCENE_SCHEMA, "visual-snapshot/2"):
                check(info["supportsScene"], "已发布版本不支持结构化场景请求。", "schema_unavailable", 409)
                expected_target = {
                    "workspace_id": self.workspace_id,
                    "release": release,
                    "epoch": route["epoch"],
                    "mode": live_mode,
                }
                check(body["target"] == expected_target, "入口已改变。", "target_changed", 409)

            resolved = None
            sem_cfg = semantics.extract_semantic_config(bundle["graph"])
            if sem_cfg["hasScene"] or bundle["lock"].get("releaseScope"):
                raw_scope = bundle["lock"].get("releaseScope")
                check(raw_scope is not None, "发布版本缺少语义允许范围清单。", "asset_unavailable", 409)
                from . import catalog, providers as prov_mod
                has_rs = any(n["type"] == catalog.PREFIX + "RefsSelect" for n in bundle["graph"]["nodes"])
                conn_ids, rec_conn, rec_name, max_refs = prov_mod.semantic_consumers(
                    bundle["lock"].get("providers", {}), has_refs_select=has_rs
                )
                external_conns = [setting(self, tx, "connection", cid) for cid in conn_ids]
                scope = semantics.effective_release_scope(self, tx, raw_scope, external_conns)
                resolved = semantics.resolve_scene(
                    body, scope,
                    identity_cfg=sem_cfg["identity"], retrieve_cfg=sem_cfg["retrieve"],
                    compose_cfg=sem_cfg["compose"], draft_mode=False,
                    max_model_refs=max_refs, recipient_name=rec_name, recipient_connection=rec_conn,
                )
                if resolved.get("blockingFault"):
                    bf = resolved["blockingFault"]
                    code = bf["code"]
                    if code in ("ambiguous_identity", "provider_refs", "file_mismatch", "material_missing"):
                        code = "asset_unavailable"
                    fail(bf["error"], code, 409)
                semantics.check_live_revocations(
                    self, tx, resolved, external_conns,
                    archive=self.providers.archive if self.providers else None,
                )

            item = insert("api", selected["flow"], selected["rev"], bundle,
                          body, version=release, idem=key)
            if resolved is not None:
                self._save_snapshot(tx, item["id"], release, bundle["seal"], digest(body), resolved)
                item["orderResolution"] = resolved
            if bundle["lock"].get("providers"):
                self.providers.reserve(tx, item, resolution=resolved)
            return item, True

    def trial(self, mode, doc, bundle, body, parent=None, *, permit=None, resolution=None, on_accept=None):
        with self._intake() as (tx, insert):
            if parent is None:
                check(self._flow(tx, doc["id"], expect=doc["rev"]) == doc, "草稿已变化", "conflict", 409)
            item = insert(mode, doc["id"], doc["rev"], bundle, body, parent=parent)
            if resolution is not None:
                self._save_snapshot(tx, item["id"], None, bundle["seal"], digest(body), resolution)
                item["orderResolution"] = resolution
            if bundle["lock"].get("providers"):
                self.providers.reserve(tx, item, permit=permit, resolution=resolution)
            if on_accept is not None:
                on_accept(tx, item)
            return item

    def _item(self, tx, id, *, public=False, trace=False):
        raw = tx.execute("SELECT * FROM runs WHERE id=?", (id,)).fetchone()
        check(raw and (not public or raw["mode"] == "api"), "未找到这笔运行", "not_found", 404)
        item = dict(raw)
        for k in ("body", "bundle", "result"):
            if item[k] is not None:
                item[k] = parse(item[k])
        self._verify("bind", {k: item[k] for k in FROZEN}, item.pop("binding"))
        if item["state"] not in ("queued", "running"):
            self._verify("result", [id, item["state"], item["result"]], item.pop("proof"))
        elif id in self.unconfirmed:
            item.update(state="unknown", result=self.unconfirmed[id])
        if trace:
            item["trace"] = []
            for event in tx.execute("SELECT * FROM events WHERE run=? AND event='step' ORDER BY seq", (id,)):
                e = dict(event)
                e.pop("seq")
                e["payload"] = parse(e["payload"])
                self._verify("event", e, e.pop("proof"))
                item["trace"].append(e["payload"])
            if item["state"] in ("delivered", "rejected", "partial"):
                check(item["result"]["receipt"]["traceHash"] == digest(item["trace"]),
                      "执行步骤与历史回执不符", "trace_mismatch", 409)
        snap = self._load_snapshot(tx, id)
        if snap is not None:
            item["orderResolution"] = snap
        return item

    def item(self, id, *, public=False, trace=False):
        """A run read for an author action. This includes all indirect reuses."""
        with self.tx(False) as tx:
            if not public:
                scene_records.ensure_visible(self,tx,id)
            return self._item(tx, id, public=public, trace=trace)

    def _receipt_item(self, id):
        """Durability checks also have to work on an unrevealed blind submission."""
        with self.tx(False) as tx:
            return self._item(tx, id)

    def listing(self, limit=80, offset=0):
        with self.tx(False) as tx:
            mask = encode(scene_records.hidden(self, tx))
            visible = " FROM runs WHERE id NOT IN (SELECT value FROM json_each(?))"
            ids = tx.execute("SELECT id"+visible+" ORDER BY rowid DESC LIMIT ? OFFSET ?", (mask, limit, offset)).fetchall()
            return [self._item(tx, r["id"]) for r in ids], tx.execute("SELECT COUNT(*)"+visible, (mask,)).fetchone()[0]

    def start(self, id):
        with self.tx() as tx:
            item = self._item(tx, id)
            check(item["state"] == "queued", "该单已发起过，不可重复执行。", "duplicate_run", 409)
            tx.execute("UPDATE runs SET state='running',updated=? WHERE id=?", (utc(), id))
            self._record(tx, id, "dispatch", {"job":item["job"], "graph":item["bundle"]["lock"]["hash"]})
            return item

    def event(self, id, kind, detail):
        with self.tx() as tx:
            check(tx.execute("UPDATE runs SET step=?,updated=? WHERE id=? AND state='running'",
                             (detail["id"], utc(), id)).rowcount == 1, "运行已结束", "settled", 409)
            self._record(tx, id, kind, detail)

    def _finish(self, tx, id, result):
        state = result["state"]
        check(state in ("unknown", "delivered", "rejected", "failed", "partial"), "不可登记的状态")
        if self.providers:
            self.providers.settle(tx, id)
            if state != "unknown" and tx.execute(
                "SELECT 1 FROM external_actions WHERE run=? AND state='unknown'", (id,)
            ).fetchone():
                state = "unknown"
                result.update(state=state, unsettled=True,
                              error="存在已尝试发送但缺少完整回执的动作。请核对原单，勿重发。")
        check(tx.execute("UPDATE runs SET state=?, updated=?, result=?, proof=? WHERE id=? AND state IN ('running','queued')",
                         (state, utc(), encode(result), self.sign("result", [id, state, result]), id)).rowcount == 1,
              "此运行已登记终态", "settled", 409)
        self._record(tx, id, state, {"resultHash": digest(result)})

    def finish(self, id, result):
        with self.tx() as tx:
            self._finish(tx, id, result)

    def reconcile(self, id):
        """Recover only a receipt. The underlying operation must never be repeated."""
        result = {"state": "unknown", "code": "commit",
                  "error": "运行的写入未确认，请按原单核对。此单不会自动重投。"}
        with self.guard:
            try:
                existing = self._receipt_item(id)
                if existing["state"] not in ("queued", "running"):
                    return existing["result"]
                self.finish(id, result)
            except Exception:
                # If the commit actually succeeded, a sealed final row always takes
                # precedence. If it didn't, report unknown until startup recovery.
                try:
                    existing = self._receipt_item(id)
                    if existing["state"] not in ("queued", "running"):
                        return existing["result"]
                except Exception:
                    pass
                self.unconfirmed[id] = result = {
                    "state": "unknown", "code": "storage",
                    "error": "回执无法写入，已暂停接单。请检查空间并停机重开，按原单核对。"}
        return result

    def recover(self):
        with self.tx() as tx:
            for raw in tx.execute("SELECT * FROM experiments WHERE kind='batch' AND status='submitting'").fetchall():
                row = verified(self, "experiments", raw)
                payload = parse(row["payload"])
                children = payload["childRuns"]
                status = "running"
                if len(children) < payload["count"]:
                    status = "partial" if children else "failed"
                    payload["submissionError"] = {"slot": len(children) + 1, "code": "interrupted",
                                                  "error": "批排受理中断，未受理的子单不会自动补投。"}
                update(self, tx, "experiments", row, updated=utc(), status=status, payload=encode(payload))
            unfinished = tx.execute("SELECT id FROM runs WHERE state IN ('running','queued')").fetchall()
            for row in unfinished:
                self._finish(tx, row[0], {"state": "unknown", "code": "interrupted",
                                         "error": "服务中断，未取得完整交付回执。此单待核对，不会自动重投。"})
