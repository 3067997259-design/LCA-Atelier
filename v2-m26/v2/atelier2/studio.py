"""Author workbench and stable public rendering boundary."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import sqlite3
import sys
import threading

from . import VERSION, engine, graph, media, net_proxy
from .catalog import TYPES
from .common import (ALIAS, HEX, IDEM, RUN_ID, Fault, check, check_request, digest, fail, fields)
from .journal import Journal, _expect
from .providers import Providers

EXAMPLE = "桃子的视角，图书馆书架间，晴汐踮起脚尖去够一本高处的书。"
LIVE = ("queued", "running")


def _images(obj):
    if isinstance(obj, dict):
        if obj.get("kind") == "image" and type(obj.get("sha256")) is str:
            yield obj
        else:
            for value in obj.values():
                yield from _images(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _images(value)


def _id(value):
    check(type(value) is str and RUN_ID.fullmatch(value), "运行号无效")


class Studio:
    def __init__(self, home: Path, stamp: str):
        self.db = Journal(home, stamp)
        self.archive = media.Archive(home)
        self.queue = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AtelierJob")
        self.external = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AtelierProvider")
        self.publishing = threading.Lock()
        self.stopping = threading.Event()
        try:
            self.providers = self.archive.providers = Providers(home, self.db, self.archive, self.stopping)
            self.implementation = media.implementation()
            current, old = self.db.route()
            if old is None:
                approval = self.plan({"flow": "sample", "rev": 1})
                self.publish({k: approval[k] for k in ("flow", "rev", "epoch", "approval")})
        except BaseException:
            self.close()
            raise

    def close(self):
        if hasattr(self, "providers"):
            self.providers.stop()
        else:
            self.stopping.set()
        self.external.shutdown(wait=True)
        self.queue.shutdown(wait=True)
        self.db.close()

    def _perform(self, id):
        # Covers failures before dispatch and after a potentially successful commit,
        # for synchronous publication checks as well as background submissions.
        try:
            return self._run_once(id)
        except Exception:
            return self.db.reconcile(id)

    def _run_once(self, id):
        item = self.db.start(id)
        try:
            sys.audit("atelier.dispatch", id, item["job"])
            parent = self.db.item(item["parent"], trace=True) if item["parent"] else None
            result = engine.execute(item, self.archive, self.implementation,
                                    lambda kind, step: self.db.event(id, kind, step), parent=parent)
        except Fault as err:
            state = "unknown" if err.body.get("unsettled") or err.code in (
                "runner_interrupted", "receipt", "settled") else "failed"
            result = {"state": state, **err.body}
        except (OSError, sqlite3.Error):
            result = {"state": "unknown", "code": "write", "error": "写入未完成，请确认磁盘空间和工作区后核对原单。"}
        except Exception:
            result = {"state": "unknown", "code": "internal", "error": "执行异常，未确认完整回执。请先核对原单。"}
        self.db.finish(id, result)
        return result

    def _schedule(self, item):
        try:
            pool = self.external if item["bundle"]["lock"].get("providers") else self.queue
            pool.submit(self._perform, item["id"])
        except RuntimeError:
            self.db.reconcile(item["id"])
            fail("服务正在关闭，请重开后核对原单。", "stopping", 503)

    def _status(self, row, *, public=False, details=False):
        id = row["id"]
        state = row["state"]
        result = row["result"] or {}
        prefix = ("/v1/renders/" if public else "/api/runs/") + id
        out = dict(id=id, release=row["release"], state=state, status_url=prefix, image_url=prefix + "/image",
                   ready=state == "delivered", pending=state in LIVE, step=row["step"],
                   created=row["created"], updated=row["updated"], can_retry=False)
        if state == "delivered":
            image = result["image"]
            out.update({k:image[k] for k in ("width", "height", "sha256", "bytes")})
            # A historical success is not an assertion that the original is still available.
            # The list, detail view and public receipt must agree, even on a same-size swap.
            try:
                self.archive.data(image)
            except Fault as error:
                out.update(ready=False, error=str(error), code=error.code, recordedState="delivered", state="failed")
        elif result.get("error"):
            out.update(error=result["error"], code=result.get("code", state))
        if public:
            if row["bundle"]["lock"].get("providers"):
                out["step"] = None
                if out.get("error"):
                    out["code"] = "pending_review" if state == "unknown" else "no_delivery"
            if out.get("error"):
                out["error"] = ("该单待核对。请保留原键与运行号，不要另投。" if state == "unknown"
                                else "此单没有可用成品，请联系画室作者检查原单。")
            return out
        document = self.db.flow(row["flow"], row["rev"])
        out.update(mode=row["mode"], job=row["job"], flow=row["flow"], flowName=document["name"],
                   rev=row["rev"], parent=row["parent"],
                   hash=row["bundle"]["lock"]["hash"], request=row["body"]["request"],
                   context=row["body"].get("context", {}), counts=result.get("receipt", {}).get("counts", {}))
        if details:
            out.update(trace=row["trace"], graph=row["bundle"]["graph"], receipt=result.get("receipt"),
                       actions=self.providers.actions(id),
                       seal=row["bundle"]["seal"], assets=row["bundle"]["lock"]["assets"],
                       entry=row["bundle"]["lock"]["entry"], exit=row["bundle"]["lock"]["exit"],
                       errorNode=result.get("node"),
                       **engine.review_info(row["trace"], out["state"], row["bundle"]["graph"]))
        return out

    def render(self, key, body):
        check(not self.stopping.is_set(), "服务正在退出", "stopping", 503)
        check(type(key) is str and IDEM.fullmatch(key), "请提供 1–96 位合法的 Idempotency-Key", "invalid_key")
        check_request(body)
        accepted, new = self.db.accept(key, body)
        if new:
            self._schedule(accepted)
        return (202 if new else 200), self._status(accepted, public=True)

    def status(self, id, *, public=False):
        _id(id)
        return self._status(self.db.item(id, public=public, trace=not public), public=public, details=True)

    def runs(self, offset=0):
        rows, total = self.db.listing(40, offset)
        return {"total": total, "offset": offset, "runs": [self._status(item) for item in rows]}

    def image(self, id, *, public=False, fingerprint=None):
        _id(id)
        row = self.db.item(id, public=public, trace=bool(fingerprint))
        if fingerprint:
            check(not public and HEX.fullmatch(fingerprint), "没有访问中间件的权限", "forbidden", 403)
            record = next((r for r in _images(row["trace"]) if r["sha256"] == fingerprint), None)
            check(record is not None, "该图不属于此运行。", "missing_image", 404)
        else:
            check(row["state"] == "delivered", "本次尚无可交付原图。", "not_ready", 409)
            record = row["result"]["image"]
        return self.archive.data(record)

    def state(self):
        state = self.db.state()
        version = self.db.route(state["active"])[1]
        # An unavailable reference must not hide unrelated workflows or old PNGs.
        assets = []
        asset_issue = ""
        try:
            for key in media.catalogue():
                try:
                    assets.append(media.material(key)[1])
                except Fault as err:
                    asset_issue = str(err)
        except Fault as err:
            asset_issue = str(err)
        state.update(version=VERSION, alias=ALIAS, catalogueHash=digest(TYPES), catalog=list(TYPES.values()),
                     example=EXAMPLE, assets=assets, assetIssue=asset_issue,
                     outdated=version["bundle"]["lock"]["implementation"] != self.implementation,
                     storageBlocked=bool(self.db.unconfirmed))
        return state

    def _prepare(self, doc, *, stop=None):
        g = graph.normalize(doc["graph"], complete=True)
        return media.prepare(g, startup=self.implementation, snapshot=self.providers.snapshot(g, stop=stop))

    def validate(self, params):
        fields(params, ["flow", "rev"], ["flow", "rev"])
        doc = self.db.current(params["flow"], params["rev"])
        bundle = self._prepare(doc)
        return dict(graph.describe_graph(doc["graph"]), ok=True, seal=bundle["seal"])

    def _plan(self, params):
        fields(params, ["flow", "rev", "probeRun"], ["flow", "rev"])
        doc = self.db.current(params["flow"], params["rev"])
        bundle = self._prepare(doc)
        probe = {"request": EXAMPLE}
        if "probeRun" in params:
            _id(params["probeRun"])
            previous_check = self._check_probe(bundle, params["probeRun"], doc["id"], doc["rev"],
                                                mode="preview", planning=True)
            probe = previous_check["body"]
        route, old = self.db.route()
        before = old["bundle"]["graph"] if old else graph.template("blank")
        info = graph.describe_graph(doc["graph"])
        references = [dict(node=n["id"], **{k: n["data"][k] for k in ("use", "order", "exact")})
                      for n in doc["graph"]["nodes"] if "use" in n["data"]]
        payload = dict(**params, **route, **info, seal=bundle["seal"], name=doc["name"],
                       references=references, probe=probe)
        external = bool(bundle["lock"].get("providers"))
        impact = self.providers.projection(bundle, probe) if external else None
        payload.update(external=external, outbound=impact, canPublish=True, uncovered=[])
        previous = {node["id"]: node for node in before["nodes"]}
        parameters = []
        for node in doc["graph"]["nodes"]:
            was = previous.get(node["id"])
            if not was or was["type"] != node["type"]:
                continue
            spec = TYPES[node["type"]]
            for field in spec["fields"]:
                key = field["key"]
                if was["data"][key] != node["data"][key]:
                    parameters.append(dict(id=node["id"], type=node["type"], key=key,
                                           before=was["data"][key], after=node["data"][key]))
        payload.update(approval=self.db.sign("approval", payload), change=graph.difference(before, doc["graph"]),
                       parameters=parameters, assets=list(bundle["lock"]["assets"].values()), network=False)
        return payload, doc, bundle

    def plan(self, params):
        return self._plan(params)[0]

    def publish(self, params):
        keys = ["flow", "rev", "epoch", "approval"]
        fields(params, [*keys, "probeRun", "grant"], keys)
        check(self.publishing.acquire(False), "另一个版本确认正在进行，请稍后查看。", "publishing", 409)
        try:
            plan, doc, bundle = self._plan({k: params[k] for k in ("flow", "rev", "probeRun") if k in params})
            _expect(params["epoch"], plan["epoch"])
            check(plan["approval"] == params["approval"], "图或依赖已变化，请重新预演。", "approval", 409)
            media.check_bundle(bundle, startup=self.implementation, readback=True)
            self.providers.check_frozen(bundle)
            if plan["external"]:
                probe = params.get("probeRun", "")
                return self.db.switch(plan["epoch"], flow=doc, bundle=bundle, probe=probe,
                                      grant=params.get("grant"))
            check("grant" not in params, "离线工作流无需批准外发额度。")
            # Reuse only the signed input, never the preview execution or its output.
            item = self.db.trial("check", doc, bundle, plan["probe"])
            result = self._perform(item["id"])
            check(result["state"] == "delivered",
                  "发布校验没有拿到交付原图，原版本保持不变。" + result.get("error", ""), "probe", 409,
                  run=item["id"])
            self._check_probe(bundle, item["id"], doc["id"], doc["rev"])
            # Do not use any newer draft or late-swapped asset. Version pointer moves last.
            media.check_bundle(bundle, startup=self.implementation)
            return self.db.switch(plan["epoch"], flow=doc, bundle=bundle, probe=item["id"])
        finally:
            self.publishing.release()

    def _check_probe(self, bundle, probe, flow, rev, *, mode="check", planning=False):
        stored = self.db.item(probe, trace=True)
        old_exec = stored["bundle"]["lock"].get("executionHash", stored["bundle"]["lock"]["hash"])
        new_exec = bundle["lock"].get("executionHash", bundle["lock"]["hash"])
        check(stored["state"] == "delivered" and stored["mode"] == mode
              and stored["flow"] == flow and old_exec == new_exec,
              "试跑记录与当前工作流逻辑不匹配。", "probe", 409)
        result = stored["result"]
        receipt = result["receipt"]
        outputs = [step["outputs"].get("png") for step in stored["trace"]
                   if step["id"] == bundle["lock"]["exit"] and step["status"] == "completed"]
        check(receipt["job"] == stored["job"] and receipt["exit"] == bundle["lock"]["exit"]
              and outputs == [result["image"]], "出口回执校验未通过。", "probe", 409)
        self.archive.get(result["image"])
        if bundle["lock"].get("providers"):
            self.providers.check_probe(stored, planning=planning)
        return stored

    def _check_version(self, version):
        media.check_bundle(version["bundle"], startup=self.implementation, readback=True)
        self.providers.check_frozen(version["bundle"])
        if version["probe"]:
            mode = "preview" if version["bundle"]["lock"].get("providers") else "check"
            self._check_probe(version["bundle"], version["probe"], version["flow"], version["rev"], mode=mode)

    def activate(self, params):
        fields(params, ["release", "epoch"], ["release", "epoch"])
        check(type(params["release"]) is str and re.fullmatch("V[1-9][0-9]{0,9}", params["release"]),
              "需要确切的已发布版本号")
        check(self.publishing.acquire(False), "正在切换版本，请稍后查看。", "publishing", 409)
        try:
            route, version = self.db.route(params["release"])
            _expect(params["epoch"], route["epoch"])
            check(route["active"] != version["id"], "该版本已是当前发布", "no_change", 409)
            self._check_version(version)
            return self.db.switch(params["epoch"], version=version)
        finally:
            self.publishing.release()

    def _trial(self, params, *, estimate=False):
        keys = ["flow", "rev", "request", "context", "stopAt"]
        fields(params, keys if estimate else [*keys, "approval", "acceptCost", "acceptOutput", "quickRun"],
               ["flow", "rev", "request"])
        body = check_request({k: v for k, v in params.items() if k in ("request", "context")})
        doc = self.db.current(params["flow"], params["rev"])
        bundle = self._prepare(doc, stop=params.get("stopAt"))
        if estimate:
            return self.providers.estimate(doc, bundle, body, params.get("stopAt"))
        if not bundle["lock"].get("providers"):
            item = self.db.trial("preview", doc, bundle, body)
        else:
            mode = "step" if params.get("stopAt") is not None else "preview"
            item = self.db.trial(mode, doc, bundle, body, permit=params)
        self._schedule(item)
        return self._status(item)

    def preview(self, params):
        return self._trial(params)

    def estimate(self, params):
        return self._trial(params, estimate=True)

    def fork(self, params):
        fields(params, ["id", "mode", "profile", "rule", "threshold"], ["id", "mode"])
        _id(params["id"])
        parent = self.db.item(params["id"], trace=True)
        bundle = engine.review_plan(parent, params, self.archive, self.implementation)
        meta = {"id": parent["flow"], "rev": parent["rev"]}
        item = self.db.trial(params["mode"], meta, bundle, parent["body"], parent=parent["id"])
        self._schedule(item)
        return self._status(item)

    def edit(self, params):
        fields(params, ["graph", "op"], ["graph", "op"])
        return graph.edit(params["graph"], params["op"])

    def diagnostics(self):
        self.db.writable()
        route, version = self.db.route()
        self._check_version(version)
        for key in media.catalogue():
            media.material(key)
        with self.db.tx(False) as tx:
            ok = tx.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            unknown = tx.execute("SELECT count(*) FROM runs WHERE state='unknown'").fetchone()[0]
        check(ok, "数据库自检未通过，请恢复备份。", "database", 409)
        return dict(route, ok=True, version=VERSION, runtime=self.implementation["node"],
                    hash=version["bundle"]["lock"]["hash"], alias=ALIAS, unknown=unknown)

    def author_get(self, path):
        if path == "/api/providers":
            return self.providers.configuration()
        if path == "/api/proxy/detect":
            return net_proxy.detect_system_proxy()
        if path == "/api/preferences":
            return self.providers.get_preferences()
        if path == "/api/actions":
            return self.providers.history()
        if path == "/api/state":
            return self.state()
        if path == "/api/diagnose":
            return self.diagnostics()
        if m := re.fullmatch(r"/api/runs(?:/page/([0-9]{1,8}))?", path):
            return self.runs(int(m[1] or 0))
        if m := re.fullmatch(r"/api/runs/([0-9a-f]{32})", path):
            return self.status(m[1])
        if m := re.fullmatch(r"/api/flows/([A-Za-z][A-Za-z0-9_-]{0,47})(?:/(diff|revisions)/([1-9][0-9]{0,8}))?", path):
            if m[2] == "diff":
                return self.db.diff(m[1], int(m[3]))
            return self.db.flow(m[1], int(m[3]) if m[3] else None)
        if m := re.fullmatch(r"/api/releases/(V[1-9][0-9]{0,8})", path):
            return self.db.route(m[1])[1]
        fail("未找到资源", "not_found", 404)

    def author_post(self, path, body):
        check(not self.stopping.is_set(), "服务正在停止。", "stopping", 503)
        handlers = {
            "/api/estimate": self.estimate, "/api/provider/change": self.providers.change,
            "/api/provider/directory": self.providers.discover,
            "/api/provider/directory-cancel": self.providers.cancel_directory,
            "/api/provider/sync-models": self.providers.sync_models,
            "/api/provider/capability": self.providers.update_capability,
            "/api/provider/skill-history": self.providers.skill_history,
            "/api/provider/control": self.providers.control, "/api/material/import": self.providers.import_material,
            "/api/preferences": self.providers.set_preferences,
            "/api/new": self.db.new, "/api/save": self.db.save, "/api/edit": self.edit,
            "/api/inspect-file": graph.portable,
            "/api/archive": self.db.archive,
            "/api/validate": self.validate, "/api/preview": self.preview, "/api/plan": self.plan,
            "/api/publish": self.publish, "/api/activate": self.activate, "/api/fork": self.fork,
        }
        check(path in handlers, "未找到操作", "not_found", 404)
        return handlers[path](body)
