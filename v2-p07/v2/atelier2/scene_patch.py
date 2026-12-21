"""Local, signed crops of synthetic scene runs. This module cannot publish, send or write world facts."""
from __future__ import annotations

import base64
import re

from PIL import Image, ImageChops

from . import scene_records as records
from .catalog import PREFIX
from .common import RUN_ID, Fault, check, fields, identifier, text_value, uid
from .scenelab_model import integer

CATEGORY = "patch"
DECISIONS = "illustration-choice"
PARTS = ("source", "crop", "image", "result")
MAKERS = {PREFIX + op for op in ("ShotPaint", "ShotGuided", "ShotFinish", "ShotGuide")}
STATES = ("viewed", "adopted", "declined", "withdrawn")


def _run_id(value):
    check(type(value) is str and RUN_ID.fullmatch(value), "请指定完整的本机合成运行号。", "patch_run")
    return value


def _box(box, width, height):
    check(type(box) is list and len(box) == 4 and all(type(n) is int for n in box),
          "选区使用四个整数，分别为左、上、宽、高。", "patch_box")
    x, y, w, h = box
    check(x >= 0 and y >= 0 and w > 0 and h > 0 and x+w <= width and y+h <= height
          and w*h < width*height, "请在原图内选择一个非空局部，至少保留一处保护区。", "patch_box")
    return (x, y, x+w, y+h)


def _ref(ref):
    return {k: ref[k] for k in ("kind", "sha256", "width", "height", "bytes")}


def _source(db, tx, run):
    records.ensure_visible(db,tx,run)
    item = db._item(tx, _run_id(run), trace=True)
    bundle = item["bundle"]
    lock = bundle["lock"]
    snap = lock.get("scene", {}).get("snapshot")
    check(item["state"] == "delivered" and item["mode"] == "preview" and not lock.get("providers")
          and snap is not None, "请选择工作台已交付的本机合成镜头。真实模型、外部订单或普通画布图不能作为局部来源。",
          "patch_source", 409)
    ref = item["result"]["image"]
    check(ref.get("kind") == "image" and ref.get("run") == item["id"] and ref.get("job") == item["job"]
          and any(step.get("status") == "completed" and step["type"] in MAKERS and step["id"] == ref.get("node")
                  and step.get("outputs", {}).get("image", {}).get("sha256") == ref["sha256"]
                  and step["outputs"]["image"].get("id") == ref.get("id") for step in item["trace"]),
          "未找到与最终原件相符的本机构图记录。", "patch_source", 409)
    return item, snap, _ref(ref)


def adoption(db, tx, run):
    """Local decision lookup for blind comparisons. Reading or voting never records an adoption."""
    run = _run_id(run)
    tip = records.read(db, tx, DECISIONS, run, optional=True)
    if not tip:
        return dict(run=run, rev=0, state="unrated", adopted=None, source=None, seen=False, history=[])
    history = []
    for rev in range(tip["rev"], 0, -1):
        row = tip if rev == tip["rev"] else records.read(db, tx, DECISIONS, run, rev)
        history.append(dict(rev=rev, created=row["created"], **row["data"]))
    state = tip["data"]["state"]
    return dict(run=run, rev=tip["rev"], state=state, source=tip["data"]["source"], seen=True,
                adopted={"adopted": True, "declined": False}.get(state), history=history)


def _scope(d):
    return tuple(d[k] for k in ("project", "world", "branch", "event", "place", "target"))


def _difference(source, result, box):
    check(source.size == result.size and source.mode == result.mode, "局部编辑不能更改整图规格。", "patch_protected", 409)
    changed = ImageChops.difference(source, result)
    bands = changed.split()
    union = bands[0]
    for channel in bands[1:]:
        union = ImageChops.lighter(union, channel)
    rect = union.getbbox()
    if rect:
        x0, y0, x1, y1 = rect
        check(box[0] <= x0 < x1 <= box[2] and box[1] <= y0 < y1 <= box[3],
              "检测到保护区变化。已停止保存，原件保持不变。", "patch_protected", 409)
    return source.width*source.height - union.histogram()[0]


class PatchLab:
    """A visual asset version is an immutable region and an optional, strictly bounded composite."""

    def __init__(self, studio):
        self.studio = studio
        self.db = studio.db
        self.archive = studio.archive

    def handlers(self):
        return {"/api/patch/" + method: getattr(self, method)
                for method in ("list", "new", "get", "image", "revise", "switch", "revoke", "proposal",
                               "adopt", "adoption")}

    def _row(self, tx, key, rev=None):
        if rev is not None:
            integer(rev, "视觉资产修订号")
        return records.read(self.db, tx, CATEGORY, identifier(key, "局部资产 ID"), rev)

    def _current(self, tx, params, *, enabled=True):
        row = self._row(tx, params["id"])
        check(row["rev"] == integer(params["rev"], "视觉资产修订号"),
              "局部资产已被其他窗口更新，请重新打开。", "conflict", 409, current=row["rev"])
        if enabled:
            check(row["data"]["enabled"], "此版视觉资产已撤回。请选择可用的历史版本恢复。", "patch_revoked", 409)
        return row

    def _validate_source(self, tx, data):
        item, snap, ref = _source(self.db, tx, data["run"])
        check(ref == data["source"] and snap["id"] == data["project"] and snap["rev"] == data["sceneRev"]
              and snap["digest"] == data["sceneDigest"] and snap["shot"] == data["shot"],
              "来源运行或场景版本不一致。", "patch_source", 409)
        self.studio.scenes.verify(item["bundle"], tx)
        self.archive.data(ref)

    def _parents(self, tx, data):
        for link in data["parents"]:
            current = self._row(tx, link["id"])
            ref = current["data"]
            if not (current["rev"] == link["rev"] and ref["enabled"] and ref["image"]["sha256"] == link["sha256"]):
                return False
            self._validate_source(tx, ref)
            self.archive.data(ref["image"])
        return True

    def _check_reuse(self, tx, data):
        check(data["enabled"] and self._parents(tx, data),
              "此局部或引用的来源已撤回或换版，请重新选用。", "patch_revoked", 409)
        self._validate_source(tx, data)
        for part in ("crop", "image", "result"):
            self.archive.data(data[part])

    def _describe(self, tx, row, *, detailed=True):
        key = row["id"]
        tip = self._row(tx, key)
        data = row["data"]
        info = {k: data[k] for k in ("name", "run", "project", "sceneRev", "shot", "world", "branch", "target",
                                      "op", "enabled", "box", "changedPixels", "protectedPixels")}
        reusable = row["rev"] == tip["rev"] and data["enabled"]
        if reusable:
            try:
                self._check_reuse(tx, data)
            except Fault as err:
                # The visual history remains inspectable after a scope change or workspace restore.
                reusable = False
                info.update(blockedBy=err.code, blockedReason=str(err))
        info.update(id=key, rev=row["rev"], current=tip["rev"], created=row["created"],
                    reusable=reusable, distribution="local_only", worldWrite=False)
        if detailed:
            info.update(data)
            history = []
            for rev in range(tip["rev"], 0, -1):
                old = tip if rev == tip["rev"] else self._row(tx, key, rev)
                earlier = old["data"]
                check(earlier["run"] == data["run"] and earlier["source"] == data["source"] and
                      earlier["box"] == data["box"], "局部修订历史与原图或选区不一致。", "archive_mismatch", 409)
                history.append(dict(rev=rev, created=old["created"], op=earlier["op"], enabled=earlier["enabled"],
                                    sha256=earlier["image"]["sha256"]))
            info["history"] = history
        return info

    def _append(self, tx, key, data, rev):
        row = records.append(self.db, tx, CATEGORY, key, data, expected=rev)
        return self._describe(tx, row)

    def list(self, params):
        fields(params, ("project",))
        project = identifier(params["project"]) if "project" in params else None
        with self.db.tx(False) as tx:
            rows = records.latest(self.db, tx, CATEGORY)
            return dict(patches=[self._describe(tx, row, detailed=False) for row in rows
                                 if not project or row["data"]["project"] == project])

    def get(self, params):
        fields(params, ("id", "rev"), ("id",))
        with self.db.tx(False) as tx:
            return self._describe(tx, self._row(tx, params["id"], params.get("rev")))

    def image(self, params):
        """Registered historical PNGs may be inspected, even after the visual reuse grant is withdrawn."""
        fields(params, ("id", "rev", "part"), ("id",))
        part = params.get("part", "image")
        check(part in PARTS, "请选择原图、原选区、局部版本或合成结果。", "patch_part")
        with self.db.tx(False) as tx:
            row = self._row(tx, params["id"], params.get("rev"))
            ref = row["data"][part]
        raw = self.archive.data(ref)
        return dict(png=base64.b64encode(raw).decode("ascii"), width=ref["width"], height=ref["height"],
                    sha256=ref["sha256"], id=row["id"], rev=row["rev"], part=part)

    def new(self, params):
        fields(params, ("run", "name", "box", "note", "target"), ("run", "name", "box"))
        name = text_value(params["name"], 80, "视觉资产名称").strip()
        note = text_value(params.get("note", ""), 512, "选区说明", empty=True, lines=True)
        with self.db.tx() as tx:
            item, snap, ref = _source(self.db, tx, params["run"])
            self.studio.scenes.verify(item["bundle"], tx)
            target = params.get("target")
            if target == "":
                target = None
            selection = snap["compiled"]["selection"]
            if target is not None:
                check(type(target) is str and any(s["id"] == target and s["kind"] != "person" for s in selection),
                      "仅能标注本镜头中已选用的地点或物件。", "patch_target", 409)
            place = self.studio.scenes.lab._row(tx, snap["id"], snap["rev"])["doc"]["place"]["id"]
            box = _box(params["box"], ref["width"], ref["height"])
            with self.archive.get(ref) as original, original.crop(box) as region:
                crop = self.archive.put(region)
            protected = ref["width"] * ref["height"] - crop["width"]*crop["height"]
            data = dict(name=name, run=item["id"], project=snap["id"], sceneRev=snap["rev"],
                        sceneDigest=snap["digest"], world=snap["world"], branch=snap["branch"],
                        event=snap["event"], shot=snap["shot"], step=snap["step"],
                        asOfDay=snap["asOfDay"], sceneDay=snap["day"], place=place, target=target, sceneTime=snap["time"],
                        workflow=item["flow"], flowRev=item["rev"], box=params["box"], note=note,
                        source=ref, crop=crop, image=crop, result=ref, op="crop", enabled=True,
                        parents=[], changedPixels=0, protectedPixels=protected, protectedUnchanged=True,
                        transform={"type": "crop"}, origin="synthetic", distribution="local_only")
            return self._append(tx, "patch_"+uid()[:18], data, 0)

    def _replacement(self, tx, key, current, replacement):
        fields(replacement, ("id", "rev"), ("id", "rev"))
        other = self._current(tx, replacement)
        old, src = current["data"], other["data"]
        check(other["id"] != key and all(link["id"] != key for link in src["parents"]),
              "局部资产不能直接或间接引用自身。", "patch_cycle", 409)
        check(_scope(old) == _scope(src), "替换来源必须属于同一项目、世界、分支、事件、地点和目标。", "patch_scope", 409)
        src_day, dest_day = src["asOfDay"], old["asOfDay"]
        src_time, dest_time = src.get("sceneTime"), old.get("sceneTime")
        src_date, dest_date = src.get("sceneDay",src_day), old.get("sceneDay",dest_day)
        check(src["step"] <= old["step"] and src["sceneRev"] <= old["sceneRev"] and
              ((src_date is None and dest_date is None) or
               (src_date is not None and dest_date is not None and src_date <= dest_date)) and
              ((src_day is None and dest_day is None) or
               (src_day is not None and dest_day is not None and src_day <= dest_day)) and
              ((src_day != dest_day and src_date != dest_date) or not (src_time and dest_time) or src_time <= dest_time),
              "不能用后来的镜头改写早先的画面。", "patch_time", 409)
        self._check_reuse(tx, src)
        parent = dict(id=other["id"], rev=other["rev"], sha256=src["image"]["sha256"])
        check(len(src["parents"]) < 12, "局部来源链已达上限，请从原图重新裁切。", "patch_depth")
        with self.archive.get(src["image"]) as im:
            fitted = im.resize(tuple(old["box"][2:]), Image.Resampling.LANCZOS)
        return fitted, dict(type="replace", resize="lanczos", reference=parent), [parent, *src["parents"]]

    def revise(self, params):
        fields(params, ("id", "rev", "colour", "strength", "replacement", "note"), ("id", "rev"))
        replace = "replacement" in params
        check(replace != ("colour" in params) and not (replace and "strength" in params),
              "每次只选择一种局部修改，调色或替换。", "patch_edit")
        note = text_value(params.get("note", ""), 512, "修订说明", empty=True, lines=True)
        with self.db.tx() as tx:
            row = self._current(tx, params)
            old = row["data"]
            self._check_reuse(tx, old)
            if replace:
                result, transform, parents = self._replacement(tx, row["id"], row, params["replacement"])
            else:
                colour = params["colour"]
                strength = params.get("strength", .6)
                check(type(colour) is str and re.fullmatch("#[a-fA-F0-9]{6}", colour),
                      "请选择六位十六进制颜色，例如 #8C4C37。", "patch_colour")
                check(type(strength) in (int, float) and 0 < strength <= 1,
                      "调色强度应大于 0，最大为 1。", "patch_strength")
                with self.archive.get(old["image"]) as im:
                    result = Image.blend(im, Image.new(im.mode, im.size, colour), strength)
                transform = dict(type="tint", colour=colour.upper(), strength=strength)
                parents = old["parents"]
            with result, self.archive.get(old["source"]) as original, original.copy() as composite:
                box = _box(old["box"], *original.size)
                composite.paste(result, box)
                changed = _difference(original, composite, box)
                image = self.archive.put(result)
                check(image != old["image"], "这次修改没有改变选区像素。", "no_change", 409)
                combined = self.archive.put(composite)
            data = dict(old, note=note, op=transform["type"], transform=transform, parents=parents,
                        image=image, result=combined, changedPixels=changed, fromRev=row["rev"])
            data.pop("restoredRev", None)
            return self._append(tx, row["id"], data, row["rev"])

    def revoke(self, params):
        fields(params, ("id", "rev"), ("id", "rev"))
        with self.db.tx() as tx:
            row = self._current(tx, params)
            data = dict(row["data"], op="revoke", enabled=False, fromRev=row["rev"])
            data.pop("restoredRev", None)
            return self._append(tx, row["id"], data, row["rev"])

    def switch(self, params):
        fields(params, ("id", "rev", "targetRev"), ("id", "rev", "targetRev"))
        with self.db.tx() as tx:
            current = self._current(tx, params, enabled=False)
            target = self._row(tx, current["id"], integer(params["targetRev"], "要恢复的版本"))
            check(target["rev"] != current["rev"], "当前已是这一版。", "no_change", 409)
            self._check_reuse(tx, target["data"])
            data = dict(target["data"], op="switch", fromRev=current["rev"], restoredRev=target["rev"])
            return self._append(tx, current["id"], data, current["rev"])

    def proposal(self, params):
        fields(params, ("id", "rev", "description"), ("id", "rev", "description"))
        text = text_value(params["description"], 512, "候选提案", lines=True)
        with self.db.tx(False) as tx:
            row = self._current(tx, params)
            data = row["data"]
            self._check_reuse(tx, data)
            scope = {k: data[k] for k in ("world", "branch", "event", "place", "target", "shot", "step", "asOfDay")}
            return dict(format="atelier.visual-proposal/1", state="unsubmitted", submitted=False,
                        distribution="local_only", worldWrite=False, origin="synthetic", scope=scope,
                        proposal=text, basis=dict(project=data["project"], sceneRev=data["sceneRev"],
                                                  sceneDigest=data["sceneDigest"], original=data["source"]["sha256"],
                                                  box=data["box"], patch=row["id"], version=row["rev"],
                                                  image=data["image"]["sha256"]))

    def adoption(self, params):
        fields(params, ("run",), ("run",))
        with self.db.tx(False) as tx:
            _source(self.db, tx, params["run"])
            return adoption(self.db, tx, params["run"])

    def adopt(self, params):
        fields(params, ("run", "rev", "state", "source", "note"), ("run", "rev", "state", "source"))
        state = params["state"]
        check(state in STATES, "请选择看过、采用、不采用或撤回。", "adoption_choice")
        check(params["source"] in ("author", "simulated"), "请选择本人或模拟操作。", "adoption_source")
        check(not self.studio.demo or params["source"]=="simulated","演示库仅记录模拟选择。","demo_scope",409)
        note = text_value(params.get("note", ""), 320, "采用记录", empty=True, lines=True)
        with self.db.tx() as tx:
            item, _, ref = _source(self.db, tx, params["run"])
            previous = adoption(self.db, tx, item["id"])
            check(type(params["rev"]) is int and params["rev"] == previous["rev"],
                  "选图记录已更新，请刷新后核对。", "conflict", 409)
            if state == "withdrawn":
                check(previous["state"] in ("adopted", "declined"), "尚无可以撤回的决定。", "adoption_choice", 409)
            if state == "viewed":
                check(previous["state"] not in ("adopted", "declined"),
                      "请先明确撤回原决定，看过不能覆盖已记录的选择。", "adoption_choice", 409)
            if state == "adopted":
                self.archive.data(ref)
            records.append(self.db, tx, DECISIONS, item["id"],
                           dict(state=state, source=params["source"], note=note, sha256=ref["sha256"]),
                           expected=params["rev"])
            return adoption(self.db, tx, item["id"])
