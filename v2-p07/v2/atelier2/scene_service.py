"""Author-only adapter from versioned scene projects to the existing run journal."""
from __future__ import annotations

import base64

from . import graph, media, proof_nodes, semantics, scene_records, scene_impact
from .catalog import PREFIX
from .common import RUN_ID, check, check_request, digest, fields, identifier, parse, sha
from .provider_data import material
from .scenelab import SceneLab, sample


def needs_scene(g):
    return any(n["type"] in {PREFIX+k for k in proof_nodes.OPERATORS if k != "ShotDirector"}
               for n in g["nodes"])


def _guided(g):
    return any(n["type"] == PREFIX+"ShotGuide" for n in g["nodes"])


def _check_recipients(g, compiled):
    """Follow each restricted text channel through the actual expanded graph.

    Routing and local text formatting carry the restriction. Neither a switch,
    a fallback nor an extra template grants a new reader. The only director
    output that drops its input is the deterministic treatment-only mode.
    """
    rights = compiled.get("restrictedTo")
    if not rights:
        return
    from collections import defaultdict
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = defaultdict(list)
    for line in g["edges"]:
        edges[line["source"]].append((line["sourceHandle"], line["target"]))
    pending = []
    roles = {"text":"draw", "direction":"director", "checks":"judge"}
    has_brief = any(n["type"] == PREFIX+"ShotBrief" for n in nodes.values())
    for key, node in nodes.items():
        if node["type"] == PREFIX+"ShotBrief":
            pending.extend((target, roles[port]) for port, target in edges[key])
        elif node["type"] == PREFIX+"Request" and not has_brief:
            pending.extend((target, "draw") for _, target in edges[key])
    seen = set()
    while pending:
        key, role = pending.pop()
        if (key, role) in seen:
            continue
        seen.add((key, role))
        node = nodes[key]
        kind = node["type"][len(PREFIX):]
        if kind in ("Template", "PromptFormat", "Switch", "SceneRoute", "References"):
            pending.extend((target, role) for _, target in edges[key])
            continue
        receiver = ("director" if kind == "ShotDirector" else "judge" if kind == "VisionJudge" else
                    "draw" if kind in ("ShotPaint", "ShotGuided", "ShotGuide", "ShotFinish",
                                       "Card", "Paint", "BoundedRepair") else None)
        check(receiver in rights[role],
              f"节点 {key} 收到了用途受限的文字。请把导演、绘制和评审分别接到对应端口，"
              "离线导演请开启「只输出镜头建议」。", "scene_scope", 409, node=key)
        if kind == "ShotDirector" and not node["data"].get("adviceOnly"):
            pending.extend((target, role) for _, target in edges[key])
        if kind == "BoundedRepair":
            pending.extend((target, role) for port, target in edges[key] if port == "fallbackText")


def _delivery(g):
    info = graph.describe_graph(g)
    return "reviewed" if info.get("reviewed") else "direct"


def _encode_image(im):
    raw = media.png_bytes(im)
    return dict(png=base64.b64encode(raw).decode("ascii"), width=im.width, height=im.height, sha256=sha(raw))


class SceneRoom:
    def __init__(self, studio):
        self.studio = studio
        self.db = studio.db
        self.lab = SceneLab(studio.db)

    def handlers(self):
        from . import scene_montage
        from .scene_sequence import Strip
        lab = self.lab
        methods = {
            "sample": self.sample,
            "montage": lambda p: scene_montage.build(lab, p),
            "import-text": self.import_text,
            "list": lab.list, "get": lab.get, "new": lab.new, "save": lab.save,
            "copy": lab.copy, "import": lab.import_doc, "export": lab.export, "diff": lab.diff,
            "validate": lab.validate, "convert": lab.convert, "propagate": lab.propagate,
            "compile": self.compile, "runs": self.runs, "palette": self.palette,
        }
        return {"/api/scene/"+k: fn for k, fn in methods.items()} | Strip(self.studio).handlers()

    def import_text(self, params):
        fields(params, ("text",), ("text",))
        check(type(params["text"]) is str, "请提供场景 JSON 文本。")
        check(len(params["text"].encode("utf-8")) <= 524288, "场景文件超过 512 KiB。", "scene_length")
        return self.lab.import_doc({"doc": parse(params["text"])})

    @staticmethod
    def sample(params):
        from .scenelab import render_scene
        fields(params, ("id",), ("id",))
        key = params["id"]
        doc = sample(key)
        frame = {"library": "reach", "other": "offer", "reverse": "back"}.get(key)
        return _encode_image(render_scene(doc, frame, annotated=False, width=600, height=400))

    def compile(self, params):
        """Partial sheet preview never writes a project or grants permission."""
        from .scenelab import render_scene
        fields(params, ("doc", "shot", "variant", "image", "width", "height"), ("doc",))
        args = {k: params[k] for k in ("doc", "shot", "variant", "width", "height") if k in params}
        variant = args.get("variant", "C")
        w, h = args.get("width", 1200), args.get("height", 800)
        check(type(w) is int and type(h) is int and 600 <= w <= 1920 and 400 <= h <= 1440,
              "核对图宽 600 至 1920，高 400 至 1440。")
        out = self.lab.preview(args)
        if params.get("image") is not None:
            others = self.lab.validate({"doc": params["doc"]})["issues"]
            out = dict(out, otherTimeline=[it for it in others if it["shot"] != out["shot"]
                       and it["code"] in ("future_history", "future_reference")])
            check(params["image"] in ("guide", "ruler"), "核对图选项无效。")
            im = render_scene(params["doc"], params.get("shot"), annotated=params["image"] == "ruler",
                              width=w, height=h, variant=variant)
            out = dict(out, image=_encode_image(im))
        return out

    def palette(self, params):
        fields(params, ("world",), ("world",))
        check(type(params["world"]) is str, "请先选择世界。")
        with self.db.tx(False) as tx:
            rows = semantics.list_entities(self.db, tx, world_id=params["world"])
            return {"entities": [{k: e[k] for k in ("id", "name", "kind", "rev")}
                                 for e in rows if e.get("enabled") and e["world_id"] == params["world"]]}

    def _slots(self, tx, snap):
        """Explicitly pinned local references. Never infer equivalents by display name."""
        selected = [s for s in snap["compiled"]["selection"] if s.get("slot")]
        if not selected:
            return []
        row = self.lab._row(tx, snap["id"], snap["rev"])
        d = row["doc"]
        shot = next(s for s in d["shots"] if s["id"] == snap["shot"])
        assets = []
        for s in selected:
            slot = s["slot"]
            ent = semantics.get_entity(self.db, tx, slot["entity"], slot["rev"])
            now = semantics.get_entity(self.db, tx, slot["entity"])
            expected = {"person": "character", "character": "character", "place": "place"}.get(s["kind"], "object")
            check(ent["world_id"] == d["world"] == now["world_id"] and ent["kind"] == expected,
                  "固定的艺术实体属于其他世界或类别，不能按同名代替。", "scene_scope", 409)
            check(ent["enabled"] and now["enabled"], "艺术实体已停用，不能沿用。", "asset_unavailable", 409)
            for e in (ent, now):
                if e.get("strictBranch"):
                    check(any(m["branchId"] == d["branch"] and m["externalId"] == s["id"]
                              for m in e.get("externalMappings", [])),
                          "该艺术实体没有当前分支和人物的明确对应。", "scene_scope", 409)
            accepted = []
            for b in semantics.list_bindings(self.db, tx, entity_id=ent["id"]):
                if b["status"] not in ("adopted", "default") or b["entity_rev"] != ent["rev"]:
                    continue
                c = b.get("conditions", {})
                if c.get("branchId") and c["branchId"] != d["branch"]:
                    continue
                if c.get("perspective", "any") not in ("any", shot["view"]):
                    continue
                if c.get("shot", "any") != "any" or c.get("tags") or c.get("time"):
                    continue
                if b.get("variant") and b["variant"] != (s.get("outfitId") or s.get("outfit")):
                    continue
                accepted.append(b)
            check(accepted, f"实体 {ent['id']} 没有与分支、服装和修订相符的已采用素材。请重新选定或解除固定。",
                  "asset_unavailable", 409)
            accepted.sort(key=lambda b: (-int(bool(b.get("variant"))), -semantics.STATUS_RANK[b["status"]],
                                         -b["priority"], b["id"]))
            b = accepted[0]
            mat = material(self.db, tx, b["material_id"], b["material_version"])
            self.studio.providers.check_material(mat)
            check(b["materialSha256"] == mat["image"]["sha256"], "固定素材摘要不符。", "asset_unavailable", 409)
            assets.append(dict(subject=s["id"], entity=ent["id"], rev=ent["rev"],
                               binding=b["id"], bindingRev=b["rev"], material=b["material_id"],
                               version=b["material_version"], sha256=mat["image"]["sha256"],
                               purpose=b["purpose"], role="本机选材依据，未上传"))
        return assets

    def prepare(self, spec, bundle):
        fields(spec, ("id", "rev", "shot", "variant", "outcome", "fromRun"), ("id", "rev", "shot"))
        g = bundle["graph"]
        external = bool(bundle["lock"].get("providers")) or graph.describe_graph(g)["hasExternalBranch"]
        variant, outcome = spec.get("variant", "C"), spec.get("outcome", "main")
        check(type(outcome) is str and outcome in proof_nodes.OUTCOMES, "未知离线模拟条件。")
        check((variant == "D") == _guided(g),
              "D 组需要连接「无字引导图」。其他组请选无引导图的路线，避免误报比较结果。", "guide_required", 409)
        snap = self.lab.freeze(dict(id=spec["id"], rev=spec["rev"], shot=spec["shot"], variant=variant),
                               external=external)
        compiled = snap["compiled"]
        _check_recipients(g, compiled)
        kinds = {n["type"][len(PREFIX):] for n in g["nodes"]}
        check("SceneInput" not in kinds and "References" not in kinds and "Agent" not in kinds,
              "这条路线会另行匹配素材。请用镜头路线，或用纯文字入口接入已核对的简报；RC1 场景请在原画布试跑。",
              "scene_scope", 409)
        if external:
            check(not self.studio.demo, "演示工作区不允许外发。", "offline", 403)
            check(outcome == "main", "请先关闭离线故障演练，再核对模型路线。", "simulation", 409)
            # Only the filtered DRAW channel plus the optional unlabelled plate may leave.
            # Other permissions, especially author-only notes and local reference slots, never travel.
            check(graph.accepts_workbench_model(kinds, g["nodes"]),
                  "工作台外发仅支持已核对的单次生图（可带无字引导图）。多模型流程请用原画布单独选材和授权。",
                  "scene_scope", 409)
            check(not any(s.get("slot") for s in compiled["selection"]),
                  "固定的本机选材不能自动进入模型路线，请先单独核对外发范围。", "scene_scope", 409)
        with self.db.tx(False) as tx:
            assets = self._slots(tx, snap)
        scene = dict(snapshot=snap, outcome=outcome, assets=assets)
        if external and _guided(g):
            from .scenelab import render_frozen
            guide_ids = {n["id"] for n in g["nodes"] if n["type"] == PREFIX+"ShotGuide"}
            draw = next(n for n in g["nodes"] if n["type"] == PREFIX+"Generate")
            check(len(guide_ids) == 1 and draw["data"].get("useDraft") and
                  any(w["source"] in guide_ids and w["target"] == draw["id"] and
                      w["targetHandle"] == "draft" for w in g["edges"]),
                  "请把唯一的无字引导图连接到生图节点的底稿入口。", "guide_required", 409)
            plate = render_frozen(snap)
            data = media.png_bytes(plate)
            scene["attachment"] = dict(width=plate.width, height=plate.height, bytes=len(data), sha256=sha(data))
        if spec.get("fromRun") is not None:
            parent = spec["fromRun"]
            check(type(parent) is str and RUN_ID.fullmatch(parent), "来源运行编号错误。")
            old = self.db.item(parent)["bundle"]["lock"].get("scene", {}).get("snapshot", {})
            check(all(old.get(k) == snap[k] for k in ("id", "shot", "world", "branch", "event")),
                  "原单的项目、世界、分支、事件或镜头与本次不符，请从当前镜头独立试跑。", "scene_scope", 409)
            with self.db.tx(False) as tx:
                self.lab._transfer_access(tx, self.lab._row(tx, old["id"], old["rev"]), old["shot"])
            scene.update(fromRun=parent, previousDigest=old["digest"])
        bundle["lock"]["scene"] = scene
        bundle["seal"] = digest(bundle["lock"])
        # The original request stays in the private record. The text route receives the
        # role-specific excerpt. A ShotBrief graph reads the other ports under the same seal.
        return check_request({"request": compiled["request"] if "ShotBrief" in kinds else compiled["draw"]})

    def verify(self, bundle, tx=None):
        scene = bundle["lock"].get("scene")
        if not scene:
            return
        if tx is None:
            with self.db.tx(False) as cur:
                return self.verify(bundle, cur)
        snap = scene["snapshot"]
        self.lab.check_frozen(snap, external=bool(bundle["lock"].get("providers")), tx=tx)
        check(self._slots(tx, snap) == scene["assets"], "素材绑定已更改，请重新核对版本。", "asset_unavailable", 409)

    def estimate(self, bundle):
        scene = bundle["lock"].get("scene")
        if not scene:
            return {}
        g, snap = bundle["graph"], scene["snapshot"]
        planning = dict(id=snap["id"], rev=snap["rev"], shot=snap["shot"], digest=snap["digest"],
                        variant=snap["variant"], outcome=scene["outcome"], delivery=_delivery(g),
                        assets=scene["assets"], guided=_guided(g), compiled=snap["compiled"],
                        route=graph.describe_graph(g)["actions"])
        if scene.get("attachment"):
            planning["attachment"] = scene["attachment"]
        if scene.get("fromRun"):
            old = self.db.item(scene["fromRun"])["bundle"]
            planning["branch"] = scene_impact.branch(old, bundle)
        return {"scenePlan": planning}

    def runs(self, params):
        fields(params, ("id", "rev", "shot", "limit"), ("id",))
        project = identifier(params["id"])
        limit = params.get("limit", 100)
        check(type(limit) is int and 1 <= limit <= 500, "历史条数须为 1–500。")
        found = []
        titles = {}
        with self.db.tx(False) as tx:
            self.lab._row(tx, project, params.get("rev"))
            hidden = set(scene_records.hidden(self.db, tx))
            # JSON matching is only a prefilter. Verify signatures on each returned row.
            for (key,) in tx.execute("SELECT id FROM runs WHERE json_extract(bundle,'$.lock.scene.snapshot.id')=? "
                                     "ORDER BY rowid DESC", (project,)):
                if key in hidden:
                    continue
                item = self.db._item(tx, key)
                meta = item["bundle"]["lock"]["scene"]
                snap = meta["snapshot"]
                if snap["id"] != project or any(k in params and params[k] != snap[k] for k in ("shot", "rev")):
                    continue
                if snap["rev"] not in titles:
                    row = self.lab._row(tx, project, snap["rev"])
                    titles[snap["rev"]] = {s["id"]: s["title"] for s in row["doc"]["shots"]}
                found.append(dict(id=key, shot=snap["shot"], rev=snap["rev"], variant=snap["variant"],
                                  shotTitle=titles[snap["rev"]].get(snap["shot"], snap["shot"]),
                                  flow=item["flow"], flowRev=item["rev"], state=item["state"],
                                  mode=item["mode"], created=item["created"], outcome=meta["outcome"],
                                  sha256=(item.get("result") or {}).get("image", {}).get("sha256")))
                if len(found) >= limit:
                    break
        return {"runs": found}
