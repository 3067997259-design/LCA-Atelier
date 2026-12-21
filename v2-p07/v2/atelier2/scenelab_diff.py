"""Revision comparisons and explicit, preview-only continuity edits."""
from __future__ import annotations

from copy import deepcopy

from .common import check, encode
from .scene_contract import _ext_id
from .scenelab_model import (by_id, has_previous, is_later, same_scene_value, scene_numbers,
                             select_shot, structure, validate, visible_ids)


def _changes(a, b, path=""):
    """JSON Pointer paths; a missing key, an explicit null, and its removal stay distinct."""
    if type(a) is dict and type(b) is dict:
        for key in sorted(set(a) | set(b)):
            location = f"{path}/{key}"
            if key not in a:
                yield dict(path=location, op="add", after=b[key])
            elif key not in b:
                yield dict(path=location, op="remove", before=a[key])
            else:
                yield from _changes(a[key], b[key], location)
    elif type(a) is list and type(b) is list:
        for idx in range(min(len(a), len(b))):
            yield from _changes(a[idx], b[idx], f"{path}/{idx}")
        for idx in range(len(a) - 1, len(b) - 1, -1):
            yield dict(path=f"{path}/{idx}", op="remove", before=a[idx])
        for idx in range(len(a), len(b)):
            yield dict(path=f"{path}/{idx}", op="add", after=b[idx])
    elif type(a) != type(b) or a != b:
        yield dict(path=path, op="replace", before=a, after=b)


def shot_basis(doc, shot):
    """Compare the selected shot's inputs, never other shots or the project's mutable display title."""
    ids = visible_ids(doc, shot)
    frame = {k: v for k, v in shot.items() if k not in ("title", "locked")}
    frame["cast"] = [a if a["visible"] else dict(id=a["id"], visible=False) for a in shot["cast"]]
    frame["props"] = [p for p in shot["props"] if p["visible"]]
    return dict(frame=frame, world=doc["world"], event=doc["event"], place=doc["place"],
                people=[p for p in doc["people"] if p["id"] in ids],
                objects=[o for o in doc["objects"] if o["id"] in ids], art=doc.get("art", {}),
                unit=doc["unit"], distribution=doc.get("distribution", "local_only"))


def diff(before, after):
    structure(before)
    issues = validate(after)["issues"]
    before, after = scene_numbers(before), scene_numbers(after)
    old, new = by_id(before["shots"]), by_id(after["shots"])
    affected, reused, removed = [], [], []
    conflicts = []
    nodes = {}
    for key, s in new.items():
        a = shot_basis(before, old[key]) if key in old else None
        b = shot_basis(after, s)
        if encode(a) == encode(b):
            reused.append(key)
            continue
        affected.append(key)
        nodes[key] = ["scene", "selection", "geometry", "director", "draw", "judge"]
        if old.get(key, {}).get("locked") and s.get("locked") is not False:
            conflicts.append(dict(shot=key, code="locked", message="本幕已手工锁定，需先明确解锁。"))
    for key in old:
        if key not in new:
            removed.append(key)
            if old[key].get("locked"):
                conflicts.append(dict(shot=key, code="locked", message="不能一并删除已锁定的镜头。"))
    for issue in issues:
        if issue["level"] == "error":
            conflicts.append({k: issue[k] for k in ("shot", "code", "message", "path")})
    changed_scope = (before["world"], before["branch"]) != (after["world"], after["branch"])
    return dict(changes=list(_changes(before, after)), affected=affected, reused=reused,
                removed=removed, conflicts=conflicts, nodes=nodes, recheckScope=changed_scope)


def _assert_locked_timeline(before, after):
    """A reorder or predecessor edit must not invalidate a protected historical cut."""
    def conflicts(doc):
        return {(i["shot"], i["code"]) for i in validate(doc)["issues"]
                if i["code"] in ("future_history", "future_reference")}

    protected = {s["id"] for s in after["shots"] if s.get("locked")}
    if not protected:
        return
    already = {s["id"] for s in before["shots"] if s.get("locked")}
    old = conflicts(before) if already else set()
    for key, code in sorted(conflicts(after)):
        if key in protected and (key not in already or (key, code) not in old):
            title = by_id(after["shots"])[key].get("title") or key
            check(False, f"「{title}」已锁定，不能引用后面的镜头或未来状态。请撤销改序、调整前序时点或先解锁。",
                  "scene_locked", 409, shot=key)


def assert_branch(before, after, from_shot):
    """A middle fork may keep earlier history, never replace or mutate its inputs."""
    structure(before)
    structure(after)
    check(before["world"] == after["world"] and before["event"] == after["event"],
          "沿用分叉前历史时，世界与事件必须保持一致。", "scene_scope", 409)
    start = before["shots"].index(select_shot(before, from_shot))
    check(same_scene_value(after["shots"][:start], before["shots"][:start]) and len(after["shots"]) > start and
          after["shots"][start]["id"] == from_shot, "分叉点之前的镜头和顺序必须保留。", "scene_prefix", 409)
    indexed = by_id(after["shots"])
    _assert_locked_timeline(before, after)
    for i, old in enumerate(before["shots"]):
        if i < start or old.get("locked"):
            new = indexed.get(old["id"])
            check(same_scene_value(new, old) and same_scene_value(shot_basis(before, old), shot_basis(after, new)),
                  "修改涉及已锁定的镜头或分叉点之前的内容。请先另建修订，或调整临时覆盖。",
                  "scene_locked" if old.get("locked") else "scene_prefix", 409, shot=old["id"])


def assert_locked(before, after):
    """A checked lock preserves the shot and its active profiles, but does not freeze other shots."""
    frames = by_id(after["shots"])
    _assert_locked_timeline(before, after)
    for old in before["shots"]:
        if not old.get("locked"):
            continue
        new = frames.get(old["id"])
        if new and new.get("locked") is False:
            continue
        check(new and new.get("locked"), "本幕已锁定，修改或删除前请先明确解锁。",
              "scene_locked", 409, shot=old["id"])
        a, b = shot_basis(before, old), shot_basis(after, new)
        # A user can always withdraw distribution rights, even from a locked drawing.
        a.pop("distribution")
        b.pop("distribution")
        check(same_scene_value(a, b), "档案改动影响已锁定的镜头。请先解锁或在其他镜头临时覆盖。",
              "scene_locked", 409, shot=old["id"])


def _same_field(a, b, field):
    return (field in a) == (field in b) and a.get(field) == b.get(field)


def propagate(before, after, from_shot, branch=None):
    """Only copy changed clothing and covers along explicit same-instance continuations."""
    assert_branch(before, after, from_shot)
    doc = deepcopy(after)
    if branch is not None:
        doc["branch"] = _ext_id(branch, "新分支")
    source = select_shot(before, from_shot)
    edited = select_shot(doc, from_shot)
    start = doc["shots"].index(edited)
    choices, applied = [], []
    old_frames = by_id(before["shots"])
    frames = by_id(doc["shots"])
    for members, fields in (("cast", ("outfit", "outfitId")), ("props", ("cover",))):
        origin = by_id(source[members])
        for change in edited[members]:
            key = change["id"]
            if key not in origin:
                continue
            changed = [f for f in fields if not _same_field(change, origin[key], f)]
            if not changed:
                continue
            field = changed[0]
            if members == "props" and change.get("identity") == "unknown" and has_previous(doc, edited):
                choices.append(dict(shot=from_shot, id=key, field=field, code="unknown_instance",
                                    message="物件身份未定，只修改当前一幕。"))
                continue
            # A later replacement or explicit edit starts its own sequence.
            # Parallel views may share a predecessor without inheriting edits made to their siblings.
            linked = {from_shot}
            for s in doc["shots"][start+1:]:
                row = by_id(s[members]).get(key)
                if row is None:
                    continue
                if s.get("previous") not in linked:
                    if not s.get("previous"):
                        choices.append(dict(shot=s["id"], id=key, field=field, code="unlinked",
                                            message="后续镜头未指定前序，请手动确认是否继承。"))
                    continue
                prior = by_id(old_frames.get(s["id"], {}).get(members, [])).get(key)
                reason = None
                if s.get("locked"):
                    reason = ("locked", "保留已锁定的镜头，后续请手动选择。")
                elif members == "props" and row.get("identity") != "same":
                    reason = ("identity", "不能确定仍为同一物件。")
                elif is_later(edited, s) or is_later(frames[s["previous"]], s):
                    reason = ("lookback", "回看较早的时点，不继承之后的改动。")
                # A garment's display text and bound version form one choice.
                # Check both even when the source edit changed only one field.
                elif prior is None or not all(_same_field(prior, origin[key], f) for f in fields):
                    reason = ("changed", "后续存在单独修改，已保留原值。")
                elif not all(_same_field(prior, row, f) for f in fields):
                    if all(_same_field(row, change, f) for f in fields):
                        linked.add(s["id"])
                        continue
                    reason = ("edited", "草稿里有其他编辑，请选择保留哪个值。")
                if reason:
                    choices.append(dict(shot=s["id"], id=key, field=field, code=reason[0], message=reason[1]))
                    continue
                for f in changed:
                    if f in change:
                        row[f] = change[f]
                    else:
                        row.pop(f, None)
                    applied.append(dict(shot=s["id"], id=key, field=f))
                linked.add(s["id"])
    report = diff(before, doc)
    report["conflicts"].extend(choices)
    return dict(doc=doc, choices=choices, applied=applied, **report)
