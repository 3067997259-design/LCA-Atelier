"""Allowed local tools. These operators only see their actual port inputs and frozen parameters."""
from __future__ import annotations

import os
import random
import time

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import drawing, experiments, review, semantics, structure
from .catalog import PREFIX
from .common import MAX_BRIEF, MAX_PROMPT, ROOT, check, digest, fail, text_value, uid
from .media import material

COLORS = {"paper": "#F6EBD6", "ink": "#192337", "coral": "#E06A55", "jade": "#295952"}
DUOS = {"rose": ("#36223C", "#FFCFB6"), "sea": ("#10285B", "#DFEFEE"),
        "sepia": ("#462518", "#F8E7C6"), "mono": ("#000000", "#FFFFFF")}
TOOLS = {}


def action(key):
    def register(fn):
        TOOLS[PREFIX + key] = fn
        return fn
    return register


def _references(ctx, brief, params):
    policy = params["use"]
    text = brief["text"].lower()
    context = ctx.body.get("context", {})
    subject = str(context.get("subject", "")).lower()
    observer = str(context.get("observer", "")).lower()
    place = str(context.get("place", "")).lower()
    actor = policy in ("both", "actor") or (policy == "auto" and
            (subject in ("晴汐", "qingxi") or (not subject and ("晴汐" in text or "qingxi" in text))))
    room = policy in ("both", "place") or (policy == "auto" and
           (place in ("图书馆", "library") or (not place and any(t in text for t in ("图书馆", "library", "书架")))))
    notes, keys = [], []
    if observer in ("桃子", "taozi") or "桃子" in text:
        notes.append("桃子只提供观察视角，不使用肖像")
    if actor:
        check(observer not in ("晴汐", "qingxi") and subject in ("", "晴汐", "qingxi"),
              "晴汐是观察者或与指定主体不符，不能把 q2 当作主体参考", "asset_role")
        check(str(context.get("outfit", "q2")) == "q2", "指定服装无可用参考，只有晴汐 q2", "asset_version")
        keys.append("qingxi-q2")
    if room:
        check(place in ("", "图书馆", "library") and not (not place and ("书店" in text or "bookstore" in text)),
              "场所与图书馆全景不符，不能拿其他地点补图", "asset_role")
        keys.append("library-wide")
        if any(w in text for w in ("书架", "架间", "近景", "aisle", "shelf", "shelves")):
            check(not params["exact"], "缺少图书馆架间近景，已按精确要求停止", "material_missing")
            notes.append("缺少图书馆架间近景，局部为推测。仅用全景色卡，不以书店替代")
    if params["order"] == "place-first":
        keys.reverse()
    locked = ctx.lock["assets"]
    refs = []
    for key in keys:
        actual = material(key)[1]
        check(locked.get(key) == actual, "素材与冻结版不一致", "asset_mismatch", 409)
        refs.append(actual)
    if not keys:
        notes.append("本次未使用合成参考")
    ctx.note["references"] = refs
    ctx.note["notes"] = notes
    return dict(brief, refs=refs, notes=notes)


def _format(brief, params):
    text = params["pattern"].replace("{text}", brief["text"])
    text_value(text, MAX_PROMPT, "转写结果", lines=True)
    return dict(brief, text=text)


def _card(ctx, brief, params, variant):
    text_value(brief["text"], MAX_BRIEF, "本机卡片文案", lines=True)
    scene = params["scene"]
    if scene == "auto":
        setting = str(ctx.body.get("context", {}).get("place", "")).lower()
        scene = {"library": "library", "图书馆": "library", "海边": "coast", "coast": "coast",
                 "天文台": "sky", "sky": "sky"}.get(setting, "auto")
    refs = brief["refs"]
    for ref in refs:
        check(ctx.lock["assets"].get(ref["id"]) == material(ref["id"])[1] == ref,
              "绘制时参考素材已变化", "asset_mismatch", 409)
    ctx.note["text"] = brief["text"]
    ctx.note["references"] = refs
    ctx.count("draws")
    try:
        image = drawing.render_card(brief["text"], scene=scene, palette=params["palette"], variant=variant,
                                    references=tuple(a["id"] for a in refs), swatches=tuple(a["swatch"] for a in refs))
    except ValueError as exc:
        fail(str(exc), "drawing_error")
    return ctx.picture(image, variant)


def _batch(ctx, pictures):
    return {"kind": "batch", "items": pictures, "id": uid(), "run": ctx.run,
            "job": ctx.job, "node": ctx.current, "requestHash": digest(ctx.body)}


def _active_resolution(ctx, id_cfg=None, ret_cfg=None, cmp_cfg=None):
    """Return the frozen atomic order resolution snapshot, or resolve deterministically for draft runs."""
    if ctx.order_resolution is not None:
        return ctx.order_resolution
    scope = ctx.lock.get("releaseScope")
    if scope is None:
        with ctx.providers.db.tx(False) as tx:
            scope = semantics.build_live_scope(ctx.providers.db, tx)
    cfg = semantics.extract_semantic_config(ctx.graph)
    draft_mode = ctx.item["mode"] in ("preview", "step", "check") and ctx.lock.get("releaseScope") is None
    # Detect recipient connection if an external Generate node exists downstream
    rec_conn, rec_name, max_refs = "", "本机合成预览", None
    for spec in ctx.lock.get("providers", {}).values():
        if spec.get("dynamicRefs"):
            rec_conn = spec["connection"]
            rec_name = spec["connectionName"]
            max_refs = spec["controls"]["max_refs"]
            break
    resolved = semantics.resolve_scene(
        ctx.body,
        scope,
        identity_cfg=id_cfg or cfg["identity"],
        retrieve_cfg=ret_cfg or cfg["retrieve"],
        compose_cfg=cmp_cfg or cfg["compose"],
        draft_mode=draft_mode,
        max_model_refs=max_refs,
        recipient_name=rec_name,
        recipient_connection=rec_conn,
    )
    ctx.order_resolution = resolved
    return resolved


@action("Request")
def request(ctx, data, values):
    return {"text": {"kind": "text", "text": ctx.body["request"], "refs": [], "notes": []}}


@action("SceneInput")
def scene_input(ctx, data, values):
    ctx.note["world"] = (ctx.body.get("scene") or {}).get("world_id") or data.get("defaultWorld", "demo")
    ctx.note["structured"] = ctx.body.get("schema") == "lca.scene/1"
    return {
        "scene": {"kind": "scene", "body": ctx.body, "defaultWorld": data.get("defaultWorld", "demo")},
        "text": {"kind": "text", "text": ctx.body["request"], "refs": [], "notes": []},
    }


@action("IdentityResolve")
def identity_resolve(ctx, data, values):
    res = _active_resolution(ctx, id_cfg=data)
    ctx.note.update(
        ruleVersion=res["ruleVersion"],
        sceneMeta=res["sceneMeta"],
        resolvedEntities=res["resolvedEntities"],
        ambiguities=res["ambiguities"],
        localOnly=res["localOnly"],
    )
    return {"scene": {**values["scene"], "identity": res["sceneMeta"], "resolvedEntities": res["resolvedEntities"]}}


@action("AssetRetrieve")
def asset_retrieve(ctx, data, values):
    res = _active_resolution(ctx, ret_cfg=data)
    ctx.note.update(
        selectedRefs=[{k: v for k, v in r.items() if k != "image"} for r in res["selectedRefs"]],
        excluded=res["excluded"],
        missing=res["missing"],
    )
    return {
        "refs": {"kind": "refs", "items": res["selectedRefs"], "resolutionHash": res["resolutionHash"]},
        "scene": {**values["scene"], "resolution": res},
    }


@action("AssetCompose")
def asset_compose(ctx, data, values):
    res = _active_resolution(ctx, cmp_cfg=data)
    if res.get("blockingFault"):
        bf = res["blockingFault"]
        fail(bf["error"], bf["code"], 409)
    # Verify canonical PNG integrity for every selected ref
    for ref in res["selectedRefs"]:
        ctx.providers.check_material({"image": ref["image"]})
    ctx.note.update(
        shotText=res["shotText"],
        outboundManifest=res["outboundManifest"],
        localOnly=res["localOnly"],
        missing=res["missing"],
        excluded=res["excluded"],
        resolutionHash=res["resolutionHash"],
    )
    return {
        "text": {
            "kind": "text",
            "text": res["shotText"],
            "refs": res["selectedRefs"],
            "notes": res["notes"],
            "semanticHash": res["resolutionHash"],
        },
        "refs": {"kind": "refs", "items": res["selectedRefs"], "resolutionHash": res["resolutionHash"]},
    }


@action("ScenePreview")
def scene_preview(ctx, data, values):
    # Isolated test-only real wall-clock slow job support (for C04 >=120s async test).
    # NEVER triggers in the default daily workspace or during synchronous publish checks!
    slow_raw = os.environ.get("ATELIER_TEST_SLOW_MS", "").strip()
    if slow_raw.isdigit() and int(slow_raw) > 0 and ctx.item.get("mode") == "api":
        if ctx.providers.home.resolve() != (ROOT / "data" / "atelier-v2").resolve():
            end = time.monotonic() + min(int(slow_raw), 600_000) / 1000.0
            while time.monotonic() < end:
                if ctx.providers.stopping.is_set():
                    fail("服务正在关闭，等待已中断。", "runner_interrupted", 503)
                time.sleep(min(0.25, max(0.0, end - time.monotonic())))

    res = ctx.order_resolution or _active_resolution(ctx)
    refs_pack = values["refs"]["items"]
    ref_images = {}
    for ref in refs_pack:
        im = ctx.archive.get(ref["image"])
        ref_images[ref["sha256"]] = im
    ctx.count("draws")
    ctx.note.update(
        synthetic=True,
        sceneMeta=res["sceneMeta"],
        selectedCount=len(refs_pack),
        resolutionHash=res["resolutionHash"],
    )
    img = drawing.render_scene_preview(
        values["text"]["text"],
        res["sceneMeta"],
        refs_pack,
        ref_images,
        res["missing"],
        palette=data["palette"],
        variant=data["variant"] - 1,
    )
    return {"image": ctx.picture(img, data["variant"] - 1)}


@action("Generate")
@action("LLM")
def model(ctx, data, values):
    if ctx.current in ctx.lock.get("frozen", {}):
        from .outbound import fixed as read
        record = ctx.lock["frozen"][ctx.current]
        sem_hash = values["text"].get("semanticHash", "")
        read(record, values["text"]["text"], ctx.body, semantic_hash=sem_hash)
        ctx.note.update(pinned=True, source=record["action"], hash=record["hash"], parent=record["run"])
        return structure.values(record, ctx.current)
    return ctx.providers.invoke(ctx, values["text"], values.get("ratio"), values.get("refs"))


@action("Materials")
def materials(ctx, data, values):
    group = ctx.lock["materials"][ctx.current]
    for mat in group:
        ctx.providers.check_material(mat)
    ctx.note["materials"] = group
    return {"text": dict(values["text"], materials=group)}


@action("FixedText")
def fixed(ctx, data, values):
    from .outbound import fixed as read
    record = ctx.lock["frozen"][ctx.current]
    read(record, values["text"]["text"], ctx.body, semantic_hash=values["text"].get("semanticHash", ""))
    ctx.note.update(source=record["action"], hash=record["hash"], parent=record["run"])
    return structure.values(record, ctx.current)


@action("Detail")
def detail(ctx, data, values):
    value = structure.detail(values["text"]["text"], values["value"], data)
    return {"text": dict(values["text"], text=value)}


@action("References")
def references(ctx, data, values):
    return {"text": _references(ctx, values["text"], data)}


@action("Template")
def shot(ctx, data, values):
    return {"text": _format(values["text"], data)}


@action("Card")
def card(ctx, data, values):
    return {"image": _card(ctx, values["text"], data, data["variant"] - 1)}


@action("Paint")
def paint(ctx, data, values):
    batch = [_card(ctx, values["text"], data, i) for i in range(data["count"])]
    return {"batch": _batch(ctx, batch)}


@action("Agent")
def agent(ctx, data, values):
    ctx.note["simulation"] = "本地规则查色卡、转写、多稿绘制。未连接模型"
    brief = _format(_references(ctx, values["text"], data), data)
    return paint(ctx, data, {"text": brief})


@action("Frame")
def frame(ctx, data, values):
    im = ctx.archive.get(values["image"])
    width = data["width"]
    result = ImageOps.expand(im, border=width, fill=COLORS[data["color"]])
    ctx.note.update(width=width, color=COLORS[data["color"]])
    return {"image": ctx.picture(result)}


@action("Tone")
def tone(ctx, data, values):
    im = ctx.archive.get(values["image"])
    dark, bright = DUOS[data["effect"]]
    tinted = ImageOps.colorize(im.convert("L"), dark, bright)
    return {"image": ctx.picture(Image.blend(im, tinted, data["strength"] / 100))}


@action("Signature")
def signature(ctx, data, values):
    im = ctx.archive.get(values["image"])
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(drawing.font_paths()[0]), 22)
    name = data["name"]
    width = round(draw.textlength(name, font=font)) + 38
    x = 30 if data["corner"] == "left" else im.width - 30 - width
    draw.rounded_rectangle((x, 29, x + width, 81), 7, fill="#A43B30", outline="#FFE9D7", width=2)
    draw.text((x + width / 2, 54), name, font=font, anchor="mm", fill="#FFF7DE")
    return {"image": ctx.picture(im)}


@action("Pair")
def pair(ctx, data, values):
    items = [values["first"], values["second"]]
    if data["reverse"]:
        items.reverse()
    return {"batch": _batch(ctx, items)}


@action("BlindAnonymize")
def blind_anonymize(ctx, data, values):
    batch = values["batch"]
    items = batch["items"]
    indices = list(range(len(items)))
    rng = random.Random(int(data.get("shuffleSeed", 1)) + int(ctx.run[:6], 16))
    rng.shuffle(indices)
    aliases = [chr(65 + i) for i in range(len(items))]
    anon_items = []
    alias_to_idx = {}
    for al, orig_i in zip(aliases, indices):
        im = ctx.archive.get(items[orig_i])
        stripped = experiments._strip_png(im)
        clean_rec = ctx.archive.put(Image.open(__import__("io").BytesIO(stripped)))
        anon_items.append({"alias": al, "image": clean_rec})
        alias_to_idx[al] = orig_i
    ctx.note.update(anonymized=True, aliases=aliases, metadataStripped=True)
    return {
        "batch": {
            **batch,
            "anonymized": True,
            "aliases": aliases,
            "aliasToIndex": alias_to_idx,
            "anonItems": anon_items,
        }
    }


@action("VisionJudge")
def vision_judge(ctx, data, values):
    batch = values["batch"]
    aliases = batch.get("aliases") or [chr(65 + i) for i in range(len(batch["items"]))]
    alias_to_idx = batch.get("aliasToIndex") or {al: i for i, al in enumerate(aliases)}
    if data.get("judgeMode") == "model":
        return {"ballots": ctx.providers.invoke_vision_judge(ctx, batch, data, aliases, alias_to_idx)}
    # Local simulated judge mode (clearly labeled simulated; never claims real multimodal model)
    ctx.count("judges", 2)
    local_res = review.judge(ctx.archive, batch, "balanced", ctx.run, ctx.job, ctx.current)
    seats = []
    for s_idx, seat_row in enumerate(local_res["panel"][:2], 1):
        # Each local seat randomizes its own aliases. Join through the original batch index.
        indexed = {seat_row["assignments"][vote["alias"]]: vote["score"] for vote in seat_row["rows"]}
        scores = {al: indexed[alias_to_idx[al]] for al in aliases}
        seats.append({
            "seat": f"local_sim_{s_idx}", "kind": "local_sim", "status": "ok",
            "scores": scores, "reasons": {al: "程序亮度与饱和度统计（非视觉模型）" for al in aliases},
            "rejectAll": False,
        })
    ctx.note.update(judgeMode="local_sim", simulated=True, seatCount=len(seats))
    return {
        "ballots": {
            "kind": "ballots", "vision": True, "judgeMode": "local_sim",
            "aliases": aliases, "aliasToIndex": alias_to_idx,
            "batch": batch, "seats": seats,
        }
    }


@action("VisionAggregate")
def vision_aggregate(ctx, data, values):
    ctx.count("aggregations")
    ballots = values["ballots"]
    decision = experiments.aggregate_vision_ballots(
        ballots, data["rule"], data["threshold"], data.get("tiePolicy", "reject")
    )
    ctx.note["decision"] = decision
    if decision["winner"] is None:
        return {"image": {"kind": "rejected", "reason": decision["reason"]}}
    result = ballots["batch"]["items"][decision["winner"] - 1]
    ctx.archive.get(result)
    return {"image": result}


@action("Judge")
def judge(ctx, data, values):
    ctx.count("judges", 3)
    return {"ballots": review.judge(ctx.archive, values["batch"], data["profile"], ctx.run, ctx.job, ctx.current)}


@action("Select")
def select(ctx, data, values):
    ctx.count("aggregations")
    tickets = values["ballots"]
    decision = review.aggregate(tickets, data["rule"], data["threshold"])
    ctx.note["decision"] = decision
    if decision["winner"] is None:
        return {"image": {"kind": "rejected", "reason": "候选均未通过评分门槛，本次没有交付图。"}}
    result = tickets["batch"]["items"][decision["winner"] - 1]
    ctx.archive.get(result)
    return {"image": result}


@action("Pick")
def pick(ctx, data, values):
    index = data["index"]
    check(index <= len(values["batch"]["items"]), f"这批候选没有第 {index} 张", "candidate_missing")
    return {"image": values["batch"]["items"][index - 1]}


@action("Switch")
def switch(ctx, data, values):
    hit = data["keyword"] in values["text"]["text"]
    which = "hit" if hit else "miss"
    ctx.note["selected"] = which
    return {key: values["text"] if key == which else
            {"kind": "skipped", "branch": ctx.current, "selected": which}
            for key in ("hit", "miss")}


@action("Merge")
def merge(ctx, data, values):
    selected = [k for k, v in values.items() if v["kind"] != "skipped"]
    check(len(selected) == 1, "分支汇合需要且只能有一个生效输入", "branch_shape")
    ctx.note["selected"] = selected[0]
    return {"image": values[selected[0]]}


@action("Output")
def output(ctx, data, values):
    item = values["image"]
    ctx.archive.get(item)
    if ctx.item["mode"] == "api":
        item = ctx.archive.put_public_delivery(item)
    return {"png": item}
