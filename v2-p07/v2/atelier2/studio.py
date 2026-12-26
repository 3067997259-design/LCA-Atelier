"""Author workbench and stable public rendering boundary."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import sqlite3
import sys
import threading

from . import VERSION, engine, experiments, graph, media, modules, net_proxy, providers, scene_contract, semantics
from .catalog import PREFIX, TYPES
from .common import (ALIAS, HEX, IDEM, RUN_ID, Fault, check, check_request, digest, fail, fields, parse)
from .journal import Journal, _expect
from .provider_data import setting, verified
from .providers import Providers
from .common import is_demo
from .scene_service import SceneRoom, needs_scene
from .scene_patch import PatchLab
from .scene_compare import Comparison
from . import review_guard

EXAMPLE = "从桃子的视角看向两排书架之间，晴汐正踮起脚去够高处的一本书。"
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
        self.demo = is_demo(home)
        self.db = Journal(home, stamp)
        self.archive = media.Archive(home)
        self.queue = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AtelierJob")
        self.external = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AtelierProvider")
        self.publishing = threading.Lock()
        self._adopting_debut = threading.Lock()
        self.stopping = threading.Event()
        try:
            self.providers = self.archive.providers = Providers(home, self.db, self.archive, self.stopping)
            self.semantic = semantics.SemanticLibrary(self.db, self.archive, self.providers)
            self.scenes = SceneRoom(self)
            self.experiments = experiments.ExperimentLab(self.db, self.archive, self)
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
        try:
            return self._run_once(id)
        except Exception:
            return self.db.reconcile(id)

    def _run_once(self, id):
        item = self.db.start(id)
        try:
            sys.audit("atelier.dispatch", id, item["job"])
            parent = self.db.item(item["parent"], trace=True) if item["parent"] else None
            self.scenes.verify(item["bundle"])
            if parent and item["mode"] in ("review", "aggregate"):
                self.scenes.verify(parent["bundle"])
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

    def _schedule(self, item, *, gate=None):
        def limited_run():
            with gate:
                return self._perform(item["id"])
        try:
            pool = self.external if item["bundle"]["lock"].get("providers") else self.queue
            if gate is None:
                pool.submit(self._perform, item["id"])
            else:
                pool.submit(limited_run)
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
        body = row["body"]
        if scene_contract.is_structured_scene_request(body):
            out["schema"] = body["schema"]
            if "target" in body:
                out["target"] = body["target"]
        if state == "delivered":
            image = result["image"]
            out.update({k: image[k] for k in ("width", "height", "sha256", "bytes")})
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
                if state == "unknown":
                    out["code"] = "pending_review"
                    out["error"] = "该单待核对。"
                elif out.get("recordedState") == "delivered":
                    out["code"] = out.get("code") or "file_missing"
                    out["error"] = "历史原图当前不可用，请核对备份。"
                else:
                    out["code"] = "no_delivery"
                    out["error"] = "本单无可交付图片。"
            return out
        document = self.db.flow(row["flow"], row["rev"])
        out.update(mode=row["mode"], job=row["job"], flow=row["flow"], flowName=document["name"],
                   rev=row["rev"], parent=row["parent"],
                   hash=row["bundle"]["lock"]["hash"],
                   request=body.get("request") or (body.get("snapshot") or {}).get("request", ""),
                   context=body.get("context", {}), counts=result.get("receipt", {}).get("counts", {}))
        if scene_contract.is_structured_scene_request(body):
            out["sceneBody"] = body
        if details:
            if row["bundle"]["lock"].get("sourceSelections"):
                out["reviewSource"] = {k: row["bundle"]["lock"][k]
                                       for k in ("sourceNode", "batchId", "sourceSelections", "parentTickets")}
            if row["bundle"]["lock"].get("scene"):
                out["sceneBinding"] = row["bundle"]["lock"]["scene"]
            out.update(trace=row["trace"], graph=row["bundle"]["graph"], receipt=result.get("receipt"),
                       actions=self.providers.actions(id),
                       seal=row["bundle"]["seal"], assets=row["bundle"]["lock"]["assets"],
                       entry=row["bundle"]["lock"]["entry"], exit=row["bundle"]["lock"]["exit"],
                       errorNode=result.get("node"),
                       orderResolution=row.get("orderResolution"),
                       **engine.review_info(row["trace"], out["state"], row["bundle"]["graph"]))
        return out

    # ------------------------------------------------------------------
    # Public /v1/* M3.0 RC1 Endpoints
    # ------------------------------------------------------------------

    def capabilities(self):
        route, version = self.db.route()
        check(version is not None, "尚无已发布的公开入口。", "no_release", 409)
        bundle = version["bundle"]
        info = graph.describe_graph(bundle["graph"])
        # Conservative mode across ALL reachable branches; never inspect keys or test mode.
        mode = "external" if (info["hasExternalBranch"] or bool(bundle["lock"].get("providers"))) else "local"
        schemas = (
            ["legacy", scene_contract.SCENE_SCHEMA, scene_contract.SNAPSHOT_V2_SCHEMA]
            if info["supportsScene"]
            else ["legacy"]
        )
        return {
            "protocol": scene_contract.PROTOCOL_VERSION,
            "workflow": ALIAS,
            "schemas": schemas,
            "target": {
                "workspace_id": self.db.workspace_id,
                "release": version["id"],
                "epoch": route["epoch"],
                "mode": mode,
            },
        }

    def lookup(self, key, body):
        check(type(key) is str and IDEM.fullmatch(key), "请提供 1–96 位合法的 Idempotency-Key", "invalid_key")
        scene_contract.validate_public_body(body, require_target=True)
        row = self.db.lookup(key, body)
        return self._status(row, public=True)

    def render(self, key, body):
        check(not self.stopping.is_set(), "服务正在退出", "stopping", 503)
        check(type(key) is str and IDEM.fullmatch(key), "请提供 1–96 位合法的 Idempotency-Key", "invalid_key")
        scene_contract.validate_public_body(body, require_target=True)
        accepted, new = self.db.accept(key, body)
        if new:
            self._schedule(accepted)
        return (202 if new else 200), self._status(accepted, public=True)

    def adopt_debut(self, body, *, run_id=None):
        """User-confirmed adoption entrypoint solidifying a delivered debut portrait as world_adopted."""
        check(not self.stopping.is_set(), "服务正在退出", "stopping", 503)
        fields(
            body,
            [
                "run", "world_id", "branch_id", "external_id", "name",
                "candidate_id", "candidate_sha256", "adopted",
                "visualIdentityAnchor", "publicDesc", "purpose", "variant", "notes", "aliases", "tags",
            ],
            ["world_id", "branch_id", "external_id", "name", "candidate_id", "candidate_sha256", "adopted"],
            label="首图定妆采纳",
        )
        target_run_id = run_id or body.get("run")
        check(type(target_run_id) is str and bool(RUN_ID.fullmatch(target_run_id)),
              "运行号无效。", "not_found", 404)
        if run_id and body.get("run"):
            check(body["run"] == run_id, "请求路径与正文运行号不一致。", "candidate_mismatch", 409)
        check(
            body.get("adopted") is True
            and type(body.get("candidate_id")) is str
            and bool(body["candidate_id"].strip()),
            "只能固化已经由用户明确采纳的候选图。",
            "not_adopted",
            409,
        )
        row = self.db.item(target_run_id)
        check(
            row["state"] == "delivered" and row.get("result") and row["result"].get("image"),
            "运行结果未交付，无法固化为首图定妆参考卡。",
            "not_ready",
            409,
        )
        delivered_sha = row["result"]["image"]["sha256"]
        check(
            type(body.get("candidate_sha256")) is str and body["candidate_sha256"] == delivered_sha,
            "候选图摘要与该运行交付的原图不一致。",
            "candidate_mismatch",
            409,
        )

        # Verify world, branch, and visible character membership from the delivered run's scene payload
        run_body = row["body"]
        run_world = None
        run_branch = None
        visible_chars: set[str] | None = None
        if run_body.get("schema") == scene_contract.SNAPSHOT_V2_SCHEMA:
            proj = scene_contract.project_snapshot_v2_order(run_body)
            run_world = proj["world_id"]
            run_branch = proj["branch_id"]
            visible_chars = {c["id"] for c in proj["characters"] if c.get("visible") is True}
        elif run_body.get("schema") == scene_contract.SCENE_SCHEMA:
            sc = run_body["scene"]
            run_world = sc["world_id"]
            run_branch = sc["branch_id"]
            visible_chars = {c["id"] for c in run_body.get("characters", []) if c.get("visible") is True}
        else:
            snap = row["bundle"]["lock"].get("scene", {}).get("snapshot", {})
            if snap:
                run_world = snap.get("world")
                run_branch = snap.get("branch")

        check(
            run_world == body["world_id"] and run_branch == body["branch_id"],
            "定妆固化请求的世界或分支与原交付运行不匹配。",
            "scene_scope",
            409,
        )
        if visible_chars is not None:
            check(
                body["external_id"] in visible_chars,
                "目标角色并非原交付画面中的可见出场人物，禁止固化为定妆参考卡。",
                "scene_scope",
                409,
            )

        solidify_params = {
            "world_id": body["world_id"],
            "branch_id": body["branch_id"],
            "external_id": body["external_id"],
            "name": body["name"],
            "run": target_run_id,
            "status": "adopted",
            "purpose": body.get("purpose", "actor"),
            "variant": body.get("variant", ""),
            "notes": body.get("notes") or f"用户已采纳候选 {body['candidate_id']}（运行 {target_run_id}）",
        }
        for opt_k in ("visualIdentityAnchor", "publicDesc", "aliases", "tags"):
            if opt_k in body and body[opt_k] is not None:
                solidify_params[opt_k] = body[opt_k]
        # Public retries carry the same run, candidate and full adoption intent.
        # Serialize first writes and bind the intent to a durable binding ID.
        with self._adopting_debut:
            check(not self.stopping.is_set(), "服务正在退出", "stopping", 503)
            res = self.semantic.solidify_character_debut(
                solidify_params, candidate_id=body["candidate_id"], candidate_sha256=delivered_sha,
            )
        return {
            "ok": True,
            "run": target_run_id,
            "candidateId": body["candidate_id"],
            "worldId": body["world_id"],
            "branchId": body["branch_id"],
            "externalId": body["external_id"],
            "entityId": res["entity"]["id"],
            "bindingId": res["binding"]["id"],
            "materialId": res["material"]["id"],
            "materialVersion": res["material"]["version"],
            "sha256": res["material"]["image"]["sha256"],
            "scopeMode": res["scopeMode"],
        }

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
            return self.archive.data(record)
        check(row["state"] == "delivered", "本次尚无可交付原图。", "not_ready", 409)
        record = row["result"]["image"]
        try:
            return self.archive.data(record)
        except Fault as err:
            if public and err.code in ("file_missing", "file_mismatch", "bad_image"):
                fail("历史交付原件缺失或损坏，请核对记录与备份。", err.code, 410)
            raise

    def state(self):
        state = self.db.state()
        version = self.db.route(state["active"])[1]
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
        caps = None
        try:
            caps = self.capabilities()
        except Fault:
            pass
        state.update(version=VERSION, demo=self.demo, alias=ALIAS, catalogueHash=digest(TYPES), catalog=list(TYPES.values()),
                     example=EXAMPLE, assets=assets, assetIssue=asset_issue,
                     capabilities=caps,
                     outdated=version["bundle"]["lock"]["implementation"] != self.implementation if version else False,
                     storageBlocked=bool(self.db.unconfirmed))
        return state

    def _lookup_module(self, module_id: str, rev: int = 0) -> dict:
        with self.db.tx(False) as tx:
            if not rev:
                return setting(self.db, tx, "custom_module", module_id)
            raw = tx.execute(
                "SELECT * FROM provider_settings WHERE kind='custom_module' AND id=? AND rev=?",
                (module_id, int(rev)),
            ).fetchone()
            check(raw is not None, f"找不到自定义模块 {module_id}@r{rev}", "not_found", 404)
            entry = verified(self.db, "provider_settings", raw)
            payload = parse(entry["payload"])
            return {**payload, "id": entry["id"], "kind": "custom_module", "rev": entry["rev"], "created": entry["created"]}

    def _prepare(self, doc, *, stop=None, release_scope=None):
        expanded_raw, mod_locks = modules.expand_graph(doc["graph"], self._lookup_module)
        g = graph.normalize(expanded_raw, complete=True)
        if self.demo:
            check(not graph.describe_graph(g)["hasExternalBranch"],
                  "演示工作区不能使用模型。要配置模型，请单独打开常规工作区。", "offline", 403)
        snap = self.providers.snapshot(g, stop=stop)
        if release_scope is not None:
            snap["releaseScope"] = release_scope
        if mod_locks:
            snap["modules"] = mod_locks
            snap["sourceGraphHash"] = digest(graph.normalize(doc["graph"]))
        return media.prepare(g, startup=self.implementation, snapshot=snap)

    def _resolve_for_graph(self, doc_graph, body, *, scope=None, draft_mode=True, providers_lock=None):
        sem_cfg = semantics.extract_semantic_config(doc_graph)
        if not sem_cfg["hasScene"] and scope is None:
            return None
        if scope is None:
            with self.db.tx(False) as tx:
                scope = semantics.build_live_scope(self.db, tx)
        has_rs = any(n["type"] == PREFIX + "RefsSelect" for n in doc_graph.get("nodes", []))
        _, rec_conn, rec_name, max_refs = providers.semantic_consumers(
            providers_lock or {}, has_refs_select=has_rs
        )
        return semantics.resolve_scene(
            body, scope,
            identity_cfg=sem_cfg["identity"], retrieve_cfg=sem_cfg["retrieve"],
            compose_cfg=sem_cfg["compose"], draft_mode=draft_mode,
            max_model_refs=max_refs, recipient_name=rec_name, recipient_connection=rec_conn,
        )

    def encapsulate_module(self, params):
        """Encapsulate selected canvas nodes into a saved `custom_module` and return replaced graph."""
        fields(
            params,
            ["flow", "rev", "graph", "selectedIds", "moduleId", "nodeId", "name", "description", "params", "lockRev", "saveFlow"],
            ["selectedIds", "moduleId"],
        )
        if params.get("flow"):
            doc = self.db.current(params["flow"], params["rev"])
            src_graph = doc["graph"]
        else:
            check(type(params.get("graph")) is dict, "请提供 flow+rev 或 graph。")
            doc = None
            src_graph = params["graph"]
        enc = modules.encapsulate_selection(
            src_graph,
            params["selectedIds"],
            {
                "id": params["moduleId"],
                "nodeId": params.get("nodeId"),
                "name": params.get("name") or params["moduleId"],
                "description": params.get("description", ""),
                "params": params.get("params", []),
            },
        )
        saved_mod = self.providers.change(enc["module"])
        replaced = enc["replacedGraph"]
        if params.get("lockRev"):
            for n in replaced["nodes"]:
                if n["id"] == enc["moduleNodeId"]:
                    n["data"]["moduleRev"] = saved_mod["rev"]
        out = {
            "ok": True,
            "module": saved_mod,
            "moduleNodeId": enc["moduleNodeId"],
            "replacedGraph": graph.normalize(replaced),
        }
        if params.get("saveFlow") and doc is not None:
            out["flow"] = self.db.save({
                "flow": doc["id"],
                "rev": doc["rev"],
                "name": doc["name"],
                "graph": out["replacedGraph"],
            })
        return out

    def resolve_preview(self, params):
        """Local deterministic scene resolution preview (0 external calls)."""
        fields(params, ["body", "flow", "rev", "config"], ["body"])
        body = params["body"]
        if scene_contract.is_structured_scene_request(body):
            scene_contract.validate_public_body(body, require_target=False)
        else:
            check_request(body)
        id_cfg, ret_cfg, cmp_cfg = {}, {}, {}
        rec_conn, rec_name, max_refs = "", "本机合成预览", None
        if params.get("flow"):
            doc = self.db.flow(params["flow"], params.get("rev"))
            exp_g, _ = modules.expand_graph(doc["graph"], self._lookup_module)
            sem_cfg = semantics.extract_semantic_config(exp_g)
            id_cfg, ret_cfg, cmp_cfg = dict(sem_cfg["identity"]), dict(sem_cfg["retrieve"]), dict(sem_cfg["compose"])
            try:
                norm_exp = graph.normalize(exp_g, complete=True)
                snap = self.providers.snapshot(norm_exp)
                has_rs = any(n["type"] == PREFIX + "RefsSelect" for n in norm_exp["nodes"])
                _, rec_conn, rec_name, max_refs = providers.semantic_consumers(
                    snap.get("providers", {}), has_refs_select=has_rs
                )
            except Fault:
                pass
        cfg = params.get("config") or {}
        for k in ("worldId", "strictBranch", "allowAliases", "objectSlots", "styleSlot", "pinMap", "matchObjectsInText"):
            if k in cfg:
                id_cfg[k] = cfg[k]
        for k in ("includeCharacters", "includePlace", "includeObjects", "includeStyle",
                  "characterSlots", "maxExtraPerActor",
                  "missingActor", "missingClose", "missingPlace", "manualPins"):
            if k in cfg:
                ret_cfg[k] = cfg[k]
        for k in ("order", "maxRefs", "cameraPreset", "topologyGuard", "cameraOverride",
                  "projectVisualSpec", "projectAssetPrompt",
                  "projectRefOrder", "projectPublicDesc", "projectAction", "projectTime",
                  "projectObserverNote", "requireImageForEdit"):
            if k in cfg:
                cmp_cfg[k] = cfg[k]
        with self.db.tx(False) as tx:
            live = semantics.build_live_scope(self.db, tx)
        return semantics.resolve_scene(
            body, live,
            identity_cfg=id_cfg, retrieve_cfg=ret_cfg, compose_cfg=cmp_cfg,
            draft_mode=True, max_model_refs=max_refs,
            recipient_name=rec_name, recipient_connection=rec_conn,
        )

    def validate(self, params):
        fields(params, ["flow", "rev"], ["flow", "rev"])
        doc = self.db.current(params["flow"], params["rev"])
        bundle = self._prepare(doc)
        return dict(graph.describe_graph(bundle["graph"]), ok=True, seal=bundle["seal"])

    def _plan(self, params):
        fields(params, ["flow", "rev", "probeRun", "scopeApproval"], ["flow", "rev"])
        doc = self.db.current(params["flow"], params["rev"])
        base_bundle = self._prepare(doc)
        check(not needs_scene(base_bundle["graph"]),
              "这条路线需要本机的私有镜头修订，不能发布为公共入口。请用场景页试跑，或改用 RC1 受审模板。",
              "scene_private", 409)
        info = graph.describe_graph(base_bundle["graph"])
        external = bool(base_bundle["lock"].get("providers")) or info["hasExternalBranch"]
        probe = {"request": EXAMPLE}
        trial_resolution = None
        has_probe = False
        if params.get("probeRun"):
            _id(params["probeRun"])
            previous_check = self._check_probe(base_bundle, params["probeRun"], doc["id"], doc["rev"],
                                                mode="preview", planning=True)
            probe = previous_check["body"]
            trial_resolution = previous_check.get("orderResolution")
            has_probe = True

        # Build Release Scope Manifest for semantic workflows (supports dynamic world_adopted scope!)
        release_scope = None
        scope_diff = None
        sem_cfg = semantics.extract_semantic_config(base_bundle["graph"])
        if sem_cfg["hasScene"]:
            with self.db.tx(False) as tx:
                live = semantics.build_live_scope(self.db, tx)
                if trial_resolution is None:
                    trial_resolution = self._resolve_for_graph(
                        base_bundle["graph"], probe, scope=live, draft_mode=True,
                        providers_lock=base_bundle["lock"].get("providers"),
                    )
                has_rs = any(n["type"] == PREFIX + "RefsSelect" for n in base_bundle["graph"]["nodes"])
                conn_ids, _, _, _ = providers.semantic_consumers(
                    base_bundle["lock"].get("providers", {}), has_refs_select=has_rs
                )
                ext_conns = [setting(self.db, tx, "connection", cid) for cid in conn_ids]
                release_scope = semantics.build_release_scope(
                    self.db, tx,
                    scope_approval=params.get("scopeApproval"),
                    trial_resolution=trial_resolution,
                    external_connections=ext_conns,
                    default_world=sem_cfg["scene"].get("defaultWorld", "demo"),
                )
                scope_diff = semantics.diff_trial_vs_scope(trial_resolution, release_scope, live)
            bundle = self._prepare(doc, release_scope=release_scope)
        else:
            bundle = base_bundle

        route, old = self.db.route()
        before = old["bundle"]["graph"] if old else graph.template("blank")
        references = [dict(node=n["id"], **{k: n["data"][k] for k in ("use", "order", "exact")})
                      for n in doc["graph"]["nodes"] if "use" in n["data"]]
        payload = dict(
            flow=params["flow"], rev=params["rev"],
            **({"probeRun": params["probeRun"]} if params.get("probeRun") else {}),
            **({"scopeApproval": params["scopeApproval"]} if params.get("scopeApproval") is not None else {}),
            **route, **info, seal=bundle["seal"], name=doc["name"],
            references=references, probe=probe,
        )
        impact = self.providers.projection(bundle, probe, resolution=trial_resolution) if external else None
        # External publish MUST be backed by a successful same-revision trial probe (§4.3)
        # A local arm cannot qualify an untested provider behind a text switch.
        # Outcome-dependent repair and fallback nodes remain in the reservation
        # plan even if released at runtime. Only absent input branches are skipped.
        uncovered = (list(impact.get("skipped", [])) if has_probe else
                     ["请先完成当前修订的至少一次完整试跑，再发布到外发公开入口。"]) if external else []
        can_publish = not uncovered
        payload.update(
            external=external, mode="external" if external else "local",
            schemas=(["legacy", scene_contract.SCENE_SCHEMA, scene_contract.SNAPSHOT_V2_SCHEMA]
                     if info["supportsScene"] else ["legacy"]),
            outbound=impact, canPublish=can_publish, uncovered=uncovered,
            scopeDiff=scope_diff,
            releaseScopeHash=release_scope["manifestHash"] if release_scope else "",
        )
        previous = {node["id"]: node for node in before["nodes"]}
        parameters = []
        for node in doc["graph"]["nodes"]:
            was = previous.get(node["id"])
            if not was or was["type"] != node["type"]:
                continue
            spec = TYPES[node["type"]]
            for field in spec["fields"]:
                key = field["key"]
                default_val = field.get("default")
                before_val = was["data"].get(key, default_val)
                after_val = node["data"].get(key, default_val)
                if before_val != after_val:
                    parameters.append(dict(id=node["id"], type=node["type"], key=key,
                                           before=before_val, after=after_val))
        payload.update(approval=self.db.sign("approval", payload), change=graph.difference(before, doc["graph"]),
                       parameters=parameters, assets=list(bundle["lock"]["assets"].values()), network=False)
        return payload, doc, bundle

    def plan(self, params):
        return self._plan(params)[0]

    def publish(self, params):
        keys = ["flow", "rev", "epoch", "approval"]
        fields(params, [*keys, "probeRun", "grant", "scopeApproval"], keys)
        check(self.publishing.acquire(False), "另一个版本确认正在进行，请稍后查看。", "publishing", 409)
        try:
            plan_params = {k: params[k] for k in ("flow", "rev", "probeRun", "scopeApproval") if k in params}
            plan, doc, bundle = self._plan(plan_params)
            _expect(params["epoch"], plan["epoch"])
            check(plan["approval"] == params["approval"], "图、资产范围或依赖已变化，请重新预演。", "approval", 409)
            media.check_bundle(bundle, startup=self.implementation, readback=True)
            self.providers.check_frozen(bundle)
            if plan["external"]:
                check(plan["canPublish"] and params.get("probeRun"),
                      "外发发布必须基于同一实现与修订的成功试跑记录。", "probe", 409)
                return self.db.switch(plan["epoch"], flow=doc, bundle=bundle, probe=params["probeRun"],
                                      grant=params.get("grant"))
            check("grant" not in params, "离线工作流无需批准外发额度。")
            # Run synchronous local verification check on signed probe input
            check_res = self._resolve_for_graph(
                bundle["graph"], plan["probe"],
                scope=bundle["lock"].get("releaseScope"), draft_mode=False,
            )
            item = self.db.trial("check", doc, bundle, plan["probe"], resolution=check_res)
            result = self._perform(item["id"])
            check(result["state"] == "delivered",
                  "发布校验没有拿到交付原图，原版本保持不变。" + result.get("error", ""), "probe", 409,
                  run=item["id"])
            self._check_probe(bundle, item["id"], doc["id"], doc["rev"])
            media.check_bundle(bundle, startup=self.implementation)
            return self.db.switch(plan["epoch"], flow=doc, bundle=bundle, probe=item["id"])
        finally:
            self.publishing.release()

    def _check_probe(self, bundle, probe, flow, rev, *, mode="check", planning=False):
        stored = self.db.item(probe, trace=True)
        check("scene" not in stored["bundle"]["lock"],
              "私有镜头试跑不能作为公开发布凭据。请从画布用公开示例另做试跑。", "scene_private", 409)
        old_exec = stored["bundle"]["lock"].get("executionHash", stored["bundle"]["lock"]["hash"])
        new_exec = bundle["lock"].get("executionHash", bundle["lock"]["hash"])
        check(stored["state"] == "delivered" and stored["mode"] == mode
              and stored["flow"] == flow and stored["rev"] == rev and old_exec == new_exec
              and stored["bundle"]["lock"].get("providers") == bundle["lock"].get("providers")
              and stored["bundle"]["lock"].get("frozen") == bundle["lock"].get("frozen")
              and stored["bundle"]["lock"].get("modules") == bundle["lock"].get("modules")
              and stored["bundle"]["lock"]["implementation"] == bundle["lock"]["implementation"],
              "试跑记录与当前修订、实现或逻辑不匹配，请重新试跑。", "probe", 409)
        result = stored["result"]
        receipt = result["receipt"]
        outputs = [step["outputs"].get("png") for step in stored["trace"]
                   if step["id"] == bundle["lock"]["exit"] and step["status"] == "completed"]
        check(receipt["job"] == stored["job"] and receipt["exit"] == bundle["lock"]["exit"]
              and outputs == [result["image"]], "出口回执校验未通过。", "probe", 409)
        self.archive.get(result["image"])
        review_guard.verify_probe(stored, self.archive)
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

    def _trial(self, params, *, estimate=False, on_accept=None, gate=None):
        keys = ["flow", "rev", "request", "context", "sceneBody", "stopAt", "scene"]
        fields(params, keys if estimate else [*keys, "approval", "acceptCost", "acceptOutput", "quickRun"],
               ["flow", "rev"])
        if "scene" in params:
            check(not any(k in params for k in ("quickRun","stopAt")),
                  "私有镜头请先预演完整工作流，不支持快捷外发和中途单步跳转。", "scene_scope", 409)
            check(not any(k in params for k in ("request", "context", "sceneBody")),
                  "工作台镜头不能与其他请求混用。")
            body = None
        elif params.get("sceneBody") is not None:
            _, body = scene_contract.validate_public_body(params["sceneBody"], require_target=False)
        else:
            check("request" in params, "需要 request 或 sceneBody。")
            body = check_request({k: v for k, v in params.items() if k in ("request", "context")})
        doc = self.db.current(params["flow"], params["rev"])
        bundle = self._prepare(doc, stop=params.get("stopAt"))
        if "scene" in params:
            body = self.scenes.prepare(params["scene"], bundle)
            original = on_accept
            def on_accept(tx, item):
                self.scenes.verify(item["bundle"], tx)
                if original:
                    original(tx, item)
        else:
            check(not needs_scene(bundle["graph"]),
                  "此图需要镜头，请打开「场景」保存一幕，选中这条路线再预演。", "scene_required", 409)
        resolution = self._resolve_for_graph(
            bundle["graph"], body, draft_mode=True,
            providers_lock=bundle["lock"].get("providers"),
        )
        if estimate:
            info = self.scenes.estimate(bundle)
            if not bundle["lock"].get("providers"):
                return {
                    **info, "actions": [], "count": 0, "images": 0, "cost": "离线本机",
                    "resolution": resolution, "flow": doc["id"], "rev": doc["rev"], "seal": bundle["seal"],
                }
            return {**info, **self.providers.estimate(doc, bundle, body, params.get("stopAt"), resolution=resolution)}
        if resolution and resolution.get("blockingFault"):
            bf = resolution["blockingFault"]
            fail(bf["error"], bf["code"], 409)
        if not bundle["lock"].get("providers"):
            item = self.db.trial("preview", doc, bundle, body, resolution=resolution, on_accept=on_accept)
        else:
            mode = "step" if params.get("stopAt") is not None else "preview"
            item = self.db.trial(mode, doc, bundle, body, permit=params, resolution=resolution, on_accept=on_accept)
        self._schedule(item, gate=gate)
        return self._status(item)

    def preview(self, params, *, on_accept=None, gate=None):
        return self._trial(params, on_accept=on_accept, gate=gate)

    def estimate(self, params):
        return self._trial(params, estimate=True)

    def fork(self, params):
        return engine.fork(self, params)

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
                    workspaceId=self.db.workspace_id,
                    hash=version["bundle"]["lock"]["hash"], alias=ALIAS, unknown=unknown)

    def author_get(self, path, query=""):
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
        if path == "/api/semantic/overview":
            from urllib.parse import parse_qs
            qs = parse_qs(query) if query else {}
            return self.semantic.overview(
                world_id=(qs.get("world") or [None])[0],
                kind=(qs.get("kind") or [None])[0],
            )
        if m := re.fullmatch(r"/api/semantic/entity/([A-Za-z][A-Za-z0-9_-]{0,47})(/history)?", path):
            if m[2]:
                return self.semantic.entity_history(m[1])
            with self.db.tx(False) as tx:
                ent = semantics.get_entity(self.db, tx, m[1])
                binds = semantics.list_bindings(self.db, tx, entity_id=m[1])
                return {**ent, "bindings": binds}
        if m := re.fullmatch(r"/api/semantic/binding/([A-Za-z][A-Za-z0-9_-]{0,47})/history", path):
            return self.semantic.binding_history(m[1])
        if path == "/api/blind":
            return self.experiments.list_blind()
        if m := re.fullmatch(r"/api/blind/([0-9a-f]{32})(?:/seat/([A-Za-z][A-Za-z0-9_-]{0,47}))?", path):
            return self.experiments.get_blind(m[1], seat=m[2])
        if path == "/api/experiments":
            return self.experiments.list_experiments()
        if m := re.fullmatch(r"/api/experiments/([0-9a-f]{32})", path):
            return self.experiments.get_experiment(m[1])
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
        if self.demo:
            check(not path.startswith("/api/provider/") and not
                  (path.startswith("/api/fork") and body.get("models")),
                  "演示工作区禁用模型与密钥操作，请切换到常规工作区。", "offline", 403)
        handlers = {
            **self.scenes.handlers(),
            **PatchLab(self).handlers(),
            **Comparison(self).handlers(),
            "/api/fork/estimate": lambda p: engine.fork(self, p, estimate=True),
            "/api/estimate": self.estimate, "/api/provider/change": self.providers.change,
            "/api/provider/directory": self.providers.discover,
            "/api/provider/directory-cancel": self.providers.cancel_directory,
            "/api/provider/sync-models": self.providers.sync_models,
            "/api/provider/capability": self.providers.update_capability,
            "/api/provider/skill-history": self.providers.skill_history,
            "/api/provider/control": self.providers.control, "/api/material/import": self.providers.import_material,
            "/api/preferences": self.providers.set_preferences,
            "/api/semantic/entity": self.semantic.save_entity,
            "/api/semantic/binding": self.semantic.save_binding,
            "/api/semantic/import-pack": self.semantic.import_pack,
            "/api/semantic/register-run": self.semantic.register_run_candidate,
            "/api/semantic/adopt-debut": self.adopt_debut,
            "/api/semantic/resolve": self.resolve_preview,
            "/api/module/encapsulate": self.encapsulate_module,
            "/api/blind/create": self.experiments.create_blind,
            "/api/blind/vote": self.experiments.vote_blind,
            "/api/blind/unblind": self.experiments.unblind,
            "/api/experiments/create": self.experiments.create_ab,
            "/api/experiments/reaggregate": self.experiments.reaggregate_ab,
            "/api/experiments/batch": self.experiments.create_batch,
            "/api/experiments/cancel": self.experiments.cancel_batch,
            "/api/experiments/decide": self.experiments.decide_batch,
            "/api/new": self.db.new, "/api/save": self.db.save, "/api/edit": self.edit,
            "/api/inspect-file": graph.portable,
            "/api/archive": self.db.archive,
            "/api/validate": self.validate, "/api/preview": self.preview, "/api/plan": self.plan,
            "/api/publish": self.publish, "/api/activate": self.activate, "/api/fork": self.fork,
        }
        check(path in handlers, "未找到操作", "not_found", 404)
        return handlers[path](body)
