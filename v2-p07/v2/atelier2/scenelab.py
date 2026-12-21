"""Local Atelier scene projects. No world writes, provider lookups or network I/O."""
from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy

from .common import (check, digest, encode, fail, fields, identifier, parse, text_value,
                     uid, utc)
from .scenelab_compile import compile_scene
from .scenelab_diff import assert_branch, assert_locked, diff, propagate
from .scenelab_exchange import export_project, import_project, import_snapshot
from .scenelab_geometry import DEFAULT_HEIGHT, DEFAULT_WIDTH, geometry
from .scenelab_model import (by_id, convert_units, same_scene_value, scene_numbers, select_shot,
                             structure, validate, visible_ids)
from .scenelab_samples import FORMAT, SAMPLES, sample

# Journal applies these statements in the same transaction as the rest of its schema.
TABLES_SCENE = (
    """CREATE TABLE IF NOT EXISTS scene_projects(
         id TEXT PRIMARY KEY, rev INTEGER NOT NULL, proof TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS scene_revisions(
         project TEXT NOT NULL REFERENCES scene_projects(id), rev INTEGER NOT NULL,
         updated TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL,
         PRIMARY KEY(project,rev))""",
)


def _read_revision(tx, reader, project, rev):
    raw = tx.execute("SELECT updated,payload,proof FROM scene_revisions WHERE project=? AND rev=?",
                     (project, rev)).fetchone()
    check(raw, "找不到指定的场景修订。请核对版本或恢复原库。", "scene_not_found", 404)
    row = dict(id=project, rev=rev, updated=raw[0], **parse(raw[1]))
    reader._verify("scene-revision", row, raw[2])
    check(row["digest"] == digest(row["doc"]), "场景与原始摘要不符。", "archive_mismatch", 409)
    return row


def _tip(tx, reader, project):
    raw = tx.execute("SELECT rev,proof FROM scene_projects WHERE id=?", (project,)).fetchone()
    check(raw, "没有找到这个场景，请查阅本库的场景列表。", "scene_not_found", 404)
    reader._verify("scene-project", [project, raw[0]], raw[1])
    latest = tx.execute("SELECT MIN(rev),MAX(rev),COUNT(*) FROM scene_revisions WHERE project=?",
                        (project,)).fetchone()
    check(tuple(latest) == (1, raw[0], raw[0]), "场景修订历史不连续。", "archive_mismatch", 409)
    return raw[0]


def verify_scenes(db, reader):
    """Offline backup inspection. Verify links and all revisions, never copy out private text."""
    projects = revisions = 0
    for (project,) in db.execute("SELECT id FROM scene_projects"):
        projects += 1
        tip = _tip(db, reader, project)
        for rev in range(1, tip + 1):
            row = _read_revision(db, reader, project, rev)
            parent = row.get("parent")
            if parent:
                original = _read_revision(db, reader, parent["id"], parent["rev"])
                check(original["digest"] == parent["digest"], "场景分支来源不符。", "archive_mismatch", 409)
            revisions += 1
    check(db.execute("SELECT COUNT(*) FROM scene_revisions").fetchone()[0] == revisions,
          "存在未绑定场景的修订。", "archive_mismatch", 409)
    return dict(scene_projects=projects, scene_revisions=revisions)


def render_scene(doc, shot=None, *, annotated=False, width=1200, height=800, variant="C"):
    from .scenelab_draw import render
    # The painter uses a 1200 × 800 reference plane, transformed once by _Stage.
    return render(compile_scene(doc, shot, variant), annotated=annotated, width=width, height=height)


def render_frozen(frozen, *, annotated=False, width=1200, height=800):
    from .scenelab_draw import render
    return render(frozen["compiled"], annotated=annotated, width=width, height=height)


def _profile_revisions(before, doc):
    # Numbers are scoped to this project, world, branch and stable ID. Names are never lookup keys.
    old = by_id(before["people"] + before["objects"] + [before["place"]])
    for item in doc["people"] + doc["objects"] + [doc["place"]]:
        prior = old.get(item["id"])
        if prior is None:
            item.setdefault("revision", 1)
            continue
        previous = {k: v for k, v in prior.items() if k != "revision"}
        current = {k: v for k, v in item.items() if k != "revision"}
        if not same_scene_value(current, previous):
            item["revision"] = prior.get("revision", 1) + 1
        elif "revision" in prior:
            item["revision"] = prior["revision"]
        else:
            item.pop("revision", None)


def _protect_source(original, doc):
    check(original.get("w1") == doc.get("w1"), "不能移除或替换 W1 样例的原始依据。",
          "scene_restricted", 403)
    if "w1" in original:
        check(doc.get("distribution") == "local_only",
              "W1 原始材料只能在本机使用。", "scene_restricted", 403)


def _expect_revision(value):
    check(type(value) is int and 1 <= value <= 2147483647,
          "请提供当前场景修订号。", "revision_required")
    return value


class SceneLab:
    """Studio-owned project methods, using Journal's transaction and signature boundary."""

    def __init__(self, db):
        self.db = db

    def _row(self, tx, project, rev=None, *, expected=None, history=False):
        project = identifier(project, "场景项目 ID")
        tip = _tip(tx, self.db, project)
        if expected is not None:
            check(tip == _expect_revision(expected), f"其他窗口已更新至 r{tip}，请刷新或保存副本。",
                  "conflict", 409, current=tip)
        if rev is not None:
            _expect_revision(rev)
        row = _read_revision(tx, self.db, project, rev if rev is not None else tip)
        row["current"] = tip
        if history:
            row["history"] = []
            for n in range(tip, 0, -1):
                item = row if row["rev"] == n else _read_revision(tx, self.db, project, n)
                row["history"].append({k: item[k] for k in ("rev", "digest", "updated", "title")})
        return row

    def _write(self, tx, project, rev, doc, *, parent, origin):
        project = identifier(project, "场景项目 ID")
        structure(doc)
        # Validate sizes and integer-only fields before normalizing new writes.
        # Earlier versions keep their exact signed payload and digest.
        doc = scene_numbers(doc)
        fingerprint = digest(doc)
        payload = dict(doc=doc, title=doc["title"], digest=fingerprint, parent=parent, origin=origin)
        row = dict(id=project, rev=rev, updated=utc(), **payload)
        proof = self.db.sign("scene-project", [project, rev])
        if rev == 1:
            check(not tx.execute("SELECT 1 FROM scene_projects WHERE id=?", (project,)).fetchone(),
                  "场景项目 ID 已存在。请更换 ID，不会合并同名项目。", "duplicate", 409)
            tx.execute("INSERT INTO scene_projects VALUES(?,?,?)", (project, 1, proof))
        else:
            change = tx.execute("UPDATE scene_projects SET rev=?,proof=? WHERE id=? AND rev=?",
                                (rev, proof, project, rev-1))
            check(change.rowcount == 1, "其他窗口已更新此场景。", "conflict", 409)
        tx.execute("INSERT INTO scene_revisions VALUES(?,?,?,?,?)",
                   (project, rev, row["updated"], encode(payload), self.db.sign("scene-revision", row)))
        return self._row(tx, project, history=True)

    def list(self, params=None):
        if params is None:
            params = {}
        fields(params, ("q",))
        query = text_value(params.get("q", ""), 96, "查找场景", empty=True).strip().casefold()
        scenes = []
        with self.db.tx(False) as tx:
            for (project,) in tx.execute("SELECT id FROM scene_projects"):
                row = self._row(tx, project)
                doc = row["doc"]
                scope = {k: doc[k] for k in ("world", "branch", "event")}
                search = [project, row["title"], *scope.values(), doc["place"]["name"],
                          *(p["name"] for p in doc["people"] + doc["objects"]),
                          *(s["title"] for s in doc["shots"])]
                if not query or any(query in text.casefold() for text in search):
                    scenes.append(dict(id=project, rev=row["rev"], title=row["title"],
                                       updated=row["updated"], count=len(doc["shots"]), **scope))
        scenes.sort(key=lambda item: (item["updated"], item["id"]), reverse=True)
        return dict(scenes=scenes, samples=[dict(id=k, title=v) for k, v in SAMPLES.items()])

    def get(self, params):
        fields(params, ("id", "rev"), ("id",))
        with self.db.tx(False) as tx:
            return self._row(tx, params["id"], params.get("rev"), history=True)

    def new(self, params):
        fields(params, ("id", "sample", "doc", "title"))
        check("sample" not in params or "doc" not in params, "不能同时指定样例和场景内容。")
        if "doc" in params:
            doc = deepcopy(params["doc"])
            structure(doc)
        else:
            doc = sample(params.get("sample", "blank"))
        if "title" in params:
            doc["title"] = params["title"]
        project = params.get("id", "sc_" + uid()[:16])
        with self.db.tx() as tx:
            return self._write(tx, project, 1, doc, parent=None,
                               origin="w1" if "w1" in doc else "authored")

    def save(self, params):
        fields(params, ("id", "rev", "doc"), ("id", "doc"))
        rev = _expect_revision(params.get("rev"))
        doc = deepcopy(structure(params["doc"]))
        # The final send gate keeps this lock through the first request bytes.
        # Serialize the only operation that advances an existing project's permission.
        providers = getattr(self.db, "providers", None)
        with (providers.send_lock if providers else nullcontext()), self.db.tx() as tx:
            current = self._row(tx, params["id"], expected=rev)
            old = current["doc"]
            _protect_source(old, doc)
            _profile_revisions(old, doc)
            assert_locked(old, doc)
            if same_scene_value(doc, old):
                return self._row(tx, params["id"], history=True)
            return self._write(tx, params["id"], rev+1, doc, parent=current["parent"], origin=current["origin"])

    def copy(self, params):
        fields(params, ("id", "rev", "branch", "title", "doc", "fromShot", "newId"), ("id",))
        rev = _expect_revision(params.get("rev"))
        with self.db.tx() as tx:
            old = self._row(tx, params["id"], rev)
            self._transfer_access(tx, old)
            doc = deepcopy(structure(params.get("doc", old["doc"])))
            _protect_source(old["doc"], doc)
            _profile_revisions(old["doc"], doc)
            doc["title"] = params.get("title", doc["title"][:90] + " · 副本")
            if "branch" in params:
                doc["branch"] = params["branch"]
            parent = {k: old[k] for k in ("id", "rev", "digest")}
            if params.get("fromShot") is not None:
                check(old["doc"]["branch"] != doc["branch"],
                      "从中间分叉需要不同的分支 ID。", "scene_branch", 409)
                assert_branch(old["doc"], doc, params["fromShot"])
                parent["fromShot"] = params["fromShot"]
            else:
                assert_locked(old["doc"], doc)
            # Copying a once-reviewed historical revision cannot re-enable a revoked use.
            # The new project must review its own recipients, even within the same world.
            if doc.get("distribution") == "reviewed":
                doc["distribution"] = "local_only"
            project = params.get("newId", "sc_" + uid()[:16])
            return self._write(tx, project, 1, doc, parent=parent, origin=old["origin"])

    def import_doc(self, params):
        fields(params, ("id", "doc", "title"), ("doc",))
        doc = import_project(params["doc"])
        if "title" in params:
            doc["title"] = params["title"]
        with self.db.tx() as tx:
            return self._write(tx, params.get("id", "sc_" + uid()[:16]), 1, doc, parent=None,
                               origin="w1" if "w1" in doc else "imported")

    def export(self, params):
        fields(params, ("id", "rev", "shot"), ("id",))
        with self.db.tx(False) as tx:
            row = self._row(tx, params["id"], params.get("rev"))
            self._transfer_access(tx, row, params.get("shot"))
        return export_project(row["doc"], params.get("shot"))

    def _transfer_access(self, tx, row, shot=None):
        """History stays readable. An older sharing scope cannot silently become a new project."""
        if row["rev"] == row["current"]:
            return
        original = row["doc"]
        shots = [select_shot(original, shot)] if shot is not None else original["shots"]
        visible = {s["id"]: visible_ids(original, s) for s in shots}

        def identities(doc):
            return {doc["place"]["id"]: "place",
                    **{a["id"]: "actor" for a in doc["people"]},
                    **{o["id"]: "object:" + o.get("kind", "prop") for o in doc["objects"]}}

        entities = identities(original)
        # Only old-content reuse needs this walk. Compare the signed chain, not
        # just its two ends. A removed ID can be reintroduced for a new subject.
        for revision in range(row["current"], row["rev"], -1):
            current = _read_revision(tx, self.db, row["id"], revision)["doc"]
            check(all(current[k] == original[k] for k in ("world", "branch", "event")),
                  "世界、分支或事件已改变。可以查看历史，重新使用时请选择当前修订。", "scene_scope", 409)
            live, kinds = by_id(current["shots"]), identities(current)
            for old in shots:
                now = live.get(old["id"])
                required = visible[old["id"]]
                check(now and required <= visible_ids(current, now),
                      f"r{revision} 曾删除该幕或缩小可见范围。可查看原记录，请从当前修订重新操作。",
                      "scene_revoked", 403)
                check(all(k in entities and entities[k] == kinds.get(k) for k in required),
                      f"r{revision} 的人物、地点或道具身份已改变。请从当前修订重新核对。", "scene_scope", 409)
                self._compare_scope(old, now)

    @staticmethod
    def _compare_scope(old, now):
        facts = by_id(now.get("facts", []))
        for fact in old.get("facts", []):
            if fact.get("use") == "local_only":
                continue
            approved = facts.get(fact["id"])
            check(approved is not None and approved["subject"] == fact["subject"] and
                  approved["property"] == fact["property"] and
                  approved.get("use", "visible") == fact.get("use", "visible") and
                  set(approved.get("nodes", [])) == set(fact.get("nodes", [])),
                  "本幕依据的使用范围已变化，请在当前修订重新预演。", "scene_revoked", 403)

    def diff(self, params):
        fields(params, ("id", "rev", "otherRev", "doc"), ("id", "rev"))
        check(("doc" in params) != ("otherRev" in params), "请指定要比较的新内容或另一个修订号。")
        with self.db.tx(False) as tx:
            a = self._row(tx, params["id"], _expect_revision(params["rev"]))["doc"]
            b = params["doc"] if "doc" in params else self._row(tx, params["id"], _expect_revision(params["otherRev"]))["doc"]
        return diff(a, b)

    def propagate(self, params):
        fields(params, ("id", "rev", "doc", "fromShot", "branch"), ("id", "rev", "doc", "fromShot"))
        with self.db.tx(False) as tx:
            a = self._row(tx, params["id"], _expect_revision(params["rev"]))["doc"]
        return propagate(a, params["doc"], params["fromShot"], params.get("branch"))

    @staticmethod
    def convert(params):
        fields(params, ("doc", "unit"), ("doc", "unit"))
        return convert_units(params["doc"], params["unit"])

    @staticmethod
    def validate(params):
        fields(params, ("doc",), ("doc",))
        return validate(params["doc"])

    def preview(self, params):
        fields(params, ("doc", "id", "rev", "shot", "variant", "width", "height"))
        if "doc" in params:
            check("id" not in params and "rev" not in params, "草稿预览不同时读取其他修订。")
            doc = params["doc"]
        else:
            check("id" in params, "请填写场景项目 ID。")
            with self.db.tx(False) as tx:
                doc = self._row(tx, params["id"], params.get("rev"))["doc"]
        return compile_scene(doc, params.get("shot"), params.get("variant", "C"),
                             width=params.get("width", DEFAULT_WIDTH), height=params.get("height", DEFAULT_HEIGHT))

    def _live_access(self, tx, row, compiled, external):
        """A signed historic snapshot authenticates content, never a future outbound permission."""
        if external:
            check(compiled["externalAllowed"] and row["origin"] != "w1",
                  "此镜头仅可在本机使用。对手建项目请先审核允许进入节点的材料，再单独确认外发。",
                  "scene_restricted", 403)
        if row["current"] == row["rev"]:
            return
        # Read-only inspection stays available, but deleted shots and narrowed
        # visibility must invalidate reuse even for a local derivative or proposal.
        self._transfer_access(tx, row, compiled["shot"])
        if external:
            current = self._row(tx, row["id"])["doc"]
            check(current.get("distribution") == "reviewed" and "w1" not in current,
                  "当前项目已撤回外发范围，请重新核对。", "scene_revoked", 403)
            current_inputs = compile_scene(current, compiled["shot"], compiled["variant"])
            check(current_inputs["externalAllowed"], "当前镜头不再允许外发。", "scene_revoked", 403)
            selected = by_id(current_inputs["selection"])
            for item in compiled["selection"]:
                target = selected.get(item["id"])
                check(target is not None and target["kind"] == item["kind"] and
                      (not item.get("slot") or item.get("slot") == target.get("slot")),
                      "当前修订已收回或更换该材料，请改用新修订并重新预演。", "scene_revoked", 403)

    def freeze(self, params, external=False, tx=None):
        fields(params, ("id", "rev", "shot", "variant"), ("id",))
        rev = _expect_revision(params.get("rev"))
        if tx is None:
            with self.db.tx(False) as view:
                return self.freeze(params, external=external, tx=view)
        row = self._row(tx, params["id"], rev)
        doc = row["doc"]
        compiled = compile_scene(doc, params.get("shot"), params.get("variant", "C"))
        if not compiled["ready"]:
            first = next(i for i in compiled["issues"] if i["level"] == "error")
            fail(first["message"], first["code"], path=first["path"], shot=compiled["shot"])
        self._live_access(tx, row, compiled, external)
        shot = select_shot(doc, compiled["shot"])
        snapshot = dict(id=row["id"], rev=rev, digest=row["digest"], workspace=self.db.workspace_id,
                        title=row["title"], world=doc["world"], branch=doc["branch"], event=doc["event"],
                        shot=compiled["shot"], variant=compiled["variant"], step=shot["step"],
                        day=shot.get("day"), time=shot.get("time"), asOfDay=shot.get("asOfDay") or shot.get("day"),
                        previous=shot.get("previous"), compiled=compiled)
        if external:
            # The approval binds both the requested historic content and the current
            # permission generation. Switching off and on cannot resurrect a permit.
            snapshot["permissionRev"] = row["current"]
        return dict(snapshot, proof=self.db.sign("scene-freeze", snapshot))

    def check_frozen(self, frozen, external=False, tx=None):
        if tx is None:
            with self.db.tx(False) as view:
                return self.check_frozen(frozen, external=external, tx=view)
        check(type(frozen) is dict and frozen.get("workspace") == self.db.workspace_id,
              "镜头快照属于其他工作区。恢复后请在本库选择修订并重新预演。", "scene_workspace", 409)
        snapshot = dict(frozen)
        proof = snapshot.pop("proof", None)
        self.db._verify("scene-freeze", snapshot, proof)
        row = self._row(tx, snapshot["id"], snapshot["rev"])
        check(row["digest"] == snapshot["digest"], "场景原始修订与冻结快照不一致。", "archive_mismatch", 409)
        self._live_access(tx, row, snapshot["compiled"], external)
        if external:
            check(snapshot.get("permissionRev") == row["current"],
                  "场景已修订，原外发许可已失效。请重新预演并确认。", "scene_revoked", 403)
        return True
