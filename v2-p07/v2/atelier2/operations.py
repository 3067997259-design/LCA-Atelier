"""Allowed local tools. These operators only see their actual port inputs and frozen parameters."""
from __future__ import annotations

from io import BytesIO
import os
import random
import time

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import drawing, experiments, outbound, review, review_guard, semantics, structure
from .catalog import PREFIX
from .common import MAX_BRIEF, MAX_PROMPT, MAX_SIDE, ROOT, check, digest, fail, text_value, uid
from .media import material
from .proof_nodes import OPERATORS

COLORS = {"paper": "#F6EBD6", "ink": "#192337", "coral": "#E06A55", "jade": "#295952"}
DUOS = {"rose": ("#36223C", "#FFCFB6"), "sea": ("#10285B", "#DFEFEE"),
        "sepia": ("#462518", "#F8E7C6"), "mono": ("#000000", "#FFFFFF")}
TOOLS = {PREFIX + key: fn for key, fn in OPERATORS.items()}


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
    has_rs = any(n["type"] == PREFIX + "RefsSelect" for n in ctx.graph["nodes"])
    from . import providers as prov_mod
    _, rec_conn, rec_name, max_refs = prov_mod.semantic_consumers(
        ctx.lock.get("providers", {}), has_refs_select=has_rs
    )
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
    if ctx.body.get("schema") == "visual-snapshot/2":
        from .scene_contract import project_snapshot_v2_order
        projected = project_snapshot_v2_order(ctx.body)
        ctx.note["world"] = projected["world_id"]
        ctx.note["structured"] = True
        ctx.note["schema"] = "visual-snapshot/2"
        return {
            "scene": {"kind": "scene", "body": ctx.body, "defaultWorld": data.get("defaultWorld", "demo")},
            "text": {
                "kind": "text",
                "text": projected["compiled"]["director"],
                "refs": [],
                "notes": [],
            },
        }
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
    for ref in res["selectedRefs"]:
        ctx.providers.check_material(ref)
    # Keep author text separate from the local catalog's order, which is not a wire order.
    shot, project_order = semantics.shot_for_attachment(res)
    acg_info = res.get("acgLayout")
    ctx.note.update(
        shotText=res["shotText"],
        outboundManifest=res["outboundManifest"],
        localOnly=res["localOnly"],
        missing=res["missing"],
        excluded=res["excluded"],
        resolutionHash=res["resolutionHash"],
        **({"acgLayout": acg_info} if acg_info is not None else {}),
    )
    return {
        "text": {
            "kind": "text",
            "text": shot,
            "projectRefOrder": project_order,
            "refs": res["selectedRefs"],
            "notes": res["notes"],
            "semanticHash": res["resolutionHash"],
            **({"acgLayout": acg_info} if acg_info is not None else {}),
        },
        "refs": {"kind": "refs", "items": res["selectedRefs"], "resolutionHash": res["resolutionHash"]},
    }


@action("RefsSelect")
def refs_select(ctx, data, values):
    in_items = values["refs"]["items"]
    in_text = values["text"]["text"] if "text" in values else ""
    filtered, new_text = semantics.filter_refs_subset(
        in_items,
        shot_text=in_text,
        include_purposes=data.get("includePurposes", ""),
        exclude_purposes=data.get("excludePurposes", ""),
        max_refs=int(data.get("maxRefs", 6)),
        order=data.get("order", "keep"),
        rewrite_ref_order=False,
    )
    norm_items = []
    for r in filtered:
        img = r["image"]
        norm_items.append({
            **r,
            "sha256": r.get("sha256") or img["sha256"],
        })
    ctx.note.update(
        selectedCount=len(norm_items),
        purposes=[r["purpose"] for r in norm_items],
        labels=[r.get("role_label") or r.get("label") or r.get("material_id", "") for r in norm_items],
    )
    out = {
        "refs": {
            "kind": "refs",
            "items": norm_items,
            "resolutionHash": values["refs"].get("resolutionHash", ""),
        }
    }
    if data.get("useText", True):
        base_t = values.get("text") or {"kind": "text", "notes": []}
        if base_t.get("projectRefOrder"):
            ctx.note["referenceOrder"] = semantics.format_ref_order_line(norm_items)
        out["text"] = {
            **base_t,
            "kind": "text",
            "text": new_text,
            "refs": norm_items,
        }
    return out


@action("ScenePreview")
def scene_preview(ctx, data, values):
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
        ref_images[ref.get("sha256") or ref["image"]["sha256"]] = im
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
    image = ctx.picture(img, data["variant"] - 1)
    if refs_pack:
        image["provenance"] = [dict(ref) for ref in refs_pack]
    return {"image": image}


@action("Generate")
@action("LLM")
def model(ctx, data, values):
    if ctx.current in ctx.lock.get("frozen", {}):
        record = ctx.lock["frozen"][ctx.current]
        if record.get("kind") == "pinned_image":
            image = record["image"]
            ctx.archive.original(image["original"], image["raw_size"])
            ctx.archive.get(image)
            ctx.note.update(pinned=True, source=record["action"], hash=record["hash"], parent=record["run"])
            return {"image": dict(image, id=uid(), run=ctx.run, job=ctx.job, node=ctx.current, slot=0)}
        sem_hash = values["text"].get("semanticHash", "")
        outbound.fixed(record, values["text"]["text"], ctx.body, semantic_hash=sem_hash)
        ctx.note.update(pinned=True, source=record["action"], hash=record["hash"], parent=record["run"])
        return structure.values(record, ctx.current)
    if data.get("useDraft") and data.get("bypassOnAcgFaceSkip"):
        acg_info = values["text"].get("acgLayout") or (ctx.order_resolution or {}).get("acgLayout") or {}
        if acg_info.get("bypassFaceRefine"):
            draft = values.get("draft")
            check(draft is not None and draft.get("kind") == "image",
                  "跳过精修时上游底图端口缺少有效图像。", "material_missing", 409)
            ctx.archive.get(draft)
            ctx.note.update(
                bypassed=True,
                reason="acg_bypass_face_refine",
                preset=acg_info.get("preset", ""),
            )
            return {"image": dict(draft, id=uid(), run=ctx.run, job=ctx.job, node=ctx.current, slot=0)}
    return ctx.providers.invoke(
        ctx,
        values["text"],
        values.get("ratio"),
        values.get("refs"),
        values.get("draft"),
        mask_port=values.get("mask"),
        image_port=values.get("image"),
    )


@action("Materials")
def materials(ctx, data, values):
    group = ctx.lock["materials"][ctx.current]
    for mat in group:
        ctx.providers.check_material(mat)
    ctx.note["materials"] = group
    out = {"text": dict(values["text"], materials=group)}
    if data.get("emitRefs"):
        items = [
            {
                "id": m["id"],
                "material_id": m["id"],
                "version": m["version"],
                "material_version": m["version"],
                "label": m["label"],
                "purpose": m["purpose"],
                "image": m["image"],
                "sha256": m["image"]["sha256"],
                "sourceSha256": m["image"]["sha256"],
            }
            for m in group
        ]
        out["refs"] = {"kind": "refs", "items": items, "resolutionHash": ""}
    return out


@action("FixedText")
def fixed(ctx, data, values):
    record = ctx.lock["frozen"][ctx.current]
    outbound.fixed(record, values["text"]["text"], ctx.body, semantic_hash=values["text"].get("semanticHash", ""))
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


@action("PromptFormat")
def prompt_format(ctx, data, values):
    slot_count = int(data.get("slotCount", 2))
    slot_vals = {}
    sem_hash = ""
    acg_layout_info = None
    for idx in range(1, slot_count + 1):
        port_key = f"in{idx}"
        slot_vals[port_key] = values[port_key]["text"]
        if not sem_hash and values[port_key].get("semanticHash"):
            sem_hash = values[port_key]["semanticHash"]
        if acg_layout_info is None and values[port_key].get("acgLayout"):
            acg_layout_info = values[port_key]["acgLayout"]
    rendered = outbound.format_prompt_template(data["template"], slot_vals)
    ctx.note["slotCount"] = slot_count
    out = {"kind": "text", "text": rendered, "refs": [], "notes": []}
    if sem_hash:
        out["semanticHash"] = sem_hash
    if acg_layout_info is not None:
        out["acgLayout"] = acg_layout_info
    return {"text": out}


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
    base_rgb = im.convert("RGB") if im.mode != "RGB" else im
    blended = Image.blend(base_rgb, tinted, data["strength"] / 100)
    if im.mode == "RGBA":
        blended = blended.convert("RGBA")
        blended.putalpha(im.getchannel("A"))
    return {"image": ctx.picture(blended)}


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


def _pct_box(w: int, h: int, xp: int, yp: int, wp: int, hp: int) -> tuple[int, int, int, int]:
    x0 = max(0, min(w - 1, round(w * xp / 100)))
    y0 = max(0, min(h - 1, round(h * yp / 100)))
    x1 = max(x0 + 1, min(w, round(w * (xp + wp) / 100)))
    y1 = max(y0 + 1, min(h, round(h * (yp + hp) / 100)))
    return x0, y0, x1, y1


@action("ImageCrop")
def image_crop(ctx, data, values):
    im = ctx.archive.get(values["image"])
    w, h = im.size
    preset = data.get("presetBox", "custom")
    presets = {
        "upper_half": (0, 0, 100, 50),
        "head_center": (20, 4, 60, 48),
        "left_half": (0, 0, 50, 100),
        "right_half": (50, 0, 50, 100),
    }
    xp, yp, wp, hp = presets.get(
        preset, (int(data.get("xPct", 0)), int(data.get("yPct", 0)), int(data.get("wPct", 100)), int(data.get("hPct", 100)))
    )
    x0, y0, x1, y1 = _pct_box(w, h, xp, yp, wp, hp)
    cropped = im.crop((x0, y0, x1, y1))
    upscale_to = int(data.get("upscaleTo", 0))
    if upscale_to > 0 and max(cropped.size) < upscale_to:
        scale = upscale_to / max(cropped.size)
        nw = min(MAX_SIDE, max(1, round(cropped.width * scale)))
        nh = min(MAX_SIDE, max(1, round(cropped.height * scale)))
        cropped = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
    ctx.note.update(cropBox=[x0, y0, x1 - x0, y1 - y0], outputSize=list(cropped.size))
    pic = ctx.picture(cropped)
    if values["image"].get("provenance"):
        pic["provenance"] = values["image"]["provenance"]
    return {"image": pic}


@action("ImagePadResize")
def image_pad_resize(ctx, data, values):
    im = ctx.archive.get(values["image"])
    w, h = im.size
    mode = data.get("mode", "pad_multiple_64")
    tw = int(data.get("targetWidth", 1536))
    th = int(data.get("targetHeight", 1024))
    bg = data.get("bgColor", "white")

    if mode == "resize_max":
        max_side = min(MAX_SIDE, tw)
        if max(w, h) != max_side:
            scale = max_side / max(w, h)
            res = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
        else:
            res = im
    else:
        if mode == "pad_multiple_64":
            out_w = min(MAX_SIDE, ((w + 63) // 64) * 64)
            out_h = min(MAX_SIDE, ((h + 63) // 64) * 64)
            inner = im
        else:
            out_w, out_h = min(MAX_SIDE, tw), min(MAX_SIDE, th)
            scale = min(out_w / w, out_h / h)
            nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
            inner = im.resize((nw, nh), Image.Resampling.LANCZOS) if (nw, nh) != (w, h) else im

        ox = (out_w - inner.width) // 2
        oy = (out_h - inner.height) // 2
        if bg == "transparent":
            canvas = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            canvas.paste(inner.convert("RGBA"), (ox, oy))
            res = canvas
        elif bg == "edge":
            base_mode = "RGBA" if inner.mode == "RGBA" else "RGB"
            src = inner.convert(base_mode)
            canvas = Image.new(base_mode, (out_w, out_h))
            canvas.paste(src, (ox, oy))
            if oy > 0:
                top = src.crop((0, 0, src.width, 1)).resize((src.width, oy), Image.Resampling.NEAREST)
                canvas.paste(top, (ox, 0))
            bot_h = out_h - (oy + src.height)
            if bot_h > 0:
                bot = src.crop((0, src.height - 1, src.width, src.height)).resize((src.width, bot_h), Image.Resampling.NEAREST)
                canvas.paste(bot, (ox, oy + src.height))
            if ox > 0:
                left = canvas.crop((ox, 0, ox + 1, out_h)).resize((ox, out_h), Image.Resampling.NEAREST)
                canvas.paste(left, (0, 0))
            right_w = out_w - (ox + src.width)
            if right_w > 0:
                right = canvas.crop((ox + src.width - 1, 0, ox + src.width, out_h)).resize((right_w, out_h), Image.Resampling.NEAREST)
                canvas.paste(right, (ox + src.width, 0))
            res = canvas
        else:
            base_mode = "RGBA" if inner.mode == "RGBA" else "RGB"
            fill = (255, 255, 255, 255) if base_mode == "RGBA" else (255, 255, 255)
            canvas = Image.new(base_mode, (out_w, out_h), fill)
            canvas.paste(inner, (ox, oy))
            res = canvas

    ctx.note.update(mode=mode, outputSize=list(res.size))
    return {"image": ctx.picture(res)}


@action("ImageMask")
def image_mask(ctx, data, values):
    im = ctx.archive.get(values["image"])
    w, h = im.size
    mask_l = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask_l)
    x0, y0, x1, y1 = _pct_box(
        w, h,
        int(data.get("xPct", 25)), int(data.get("yPct", 10)),
        int(data.get("wPct", 50)), int(data.get("hPct", 50)),
    )
    if data.get("shape") == "ellipse":
        draw.ellipse((x0, y0, x1, y1), fill=255)
    else:
        draw.rectangle((x0, y0, x1, y1), fill=255)
    if data.get("invert"):
        mask_l = ImageOps.invert(mask_l)
    feather = int(data.get("featherPx", 16))
    if feather > 0:
        mask_l = mask_l.filter(ImageFilter.GaussianBlur(radius=feather))
        # Clamp tiny sub-1/255 blur tails to strict 0 so unmasked regions retain exact 0-pixel drift
        mask_l = mask_l.point(lambda p: 0 if p <= 1 else (255 if p >= 254 else p))
    ctx.note.update(shape=data.get("shape", "rect"), maskBox=[x0, y0, x1 - x0, y1 - y0], featherPx=feather)
    return {"image": ctx.picture(mask_l.convert("RGB"))}


@action("ImageComposite")
def image_composite(ctx, data, values):
    base = ctx.archive.get(values["base"])
    overlay = ctx.archive.get(values["overlay"])
    bw, bh = base.size
    ox = round(bw * int(data.get("xPct", 0)) / 100)
    oy = round(bh * int(data.get("yPct", 0)) / 100)

    if data.get("useMask", True):
        mask_l = ctx.archive.get(values["mask"]).convert("L")
        if mask_l.size != (bw, bh):
            mask_l = mask_l.resize((bw, bh), Image.Resampling.NEAREST)
        if (ox, oy) == (0, 0) and overlay.size != (bw, bh):
            over_layer = overlay.convert(base.mode).resize((bw, bh), Image.Resampling.LANCZOS)
        else:
            over_layer = base.copy()
            over_layer.paste(overlay.convert(base.mode), (ox, oy))
        result = Image.composite(over_layer, base, mask_l)
    else:
        canvas = base.convert("RGBA").copy()
        canvas.alpha_composite(overlay.convert("RGBA"), dest=(ox, oy))
        result = canvas if base.mode == "RGBA" else canvas.convert("RGB")

    ctx.note.update(useMask=bool(data.get("useMask", True)), outputSize=list(result.size))
    return {"image": ctx.picture(result)}


@action("ImageGrid")
def image_grid(ctx, data, values):
    cell_max = int(data.get("cellMaxSide", 1024))
    gap = int(data.get("gapPx", 16))
    bg = data.get("bgColor", "white")
    provenance = []

    if data.get("sourceMode") == "refs":
        ref_items = values["refs"]["items"][:4]
        check(len(ref_items) >= 1, "干净多图拼板至少需要 1 张参考图。", "material_missing")
        raw_ims = [ctx.archive.get(r["image"]) for r in ref_items]
        provenance = [dict(r) for r in ref_items]
    else:
        slots = ("first", "second", "third", "fourth")[:int(data.get("count", 2))]
        raw_ims = [ctx.archive.get(values[s]) for s in slots]
        for s in slots:
            if values[s].get("provenance"):
                provenance.extend(values[s]["provenance"])

    scaled = []
    for im in raw_ims:
        w, h = im.size
        if max(w, h) > cell_max:
            sc = cell_max / max(w, h)
            im = im.resize((max(1, round(w * sc)), max(1, round(h * sc))), Image.Resampling.LANCZOS)
        scaled.append(im)

    n_imgs = len(scaled)
    cols = 2 if n_imgs == 4 else n_imgs
    rows = 2 if n_imgs == 4 else 1
    col_ws = [max(scaled[r * cols + c].width for r in range(rows) if r * cols + c < n_imgs) for c in range(cols)]
    row_hs = [max(scaled[r * cols + c].height for c in range(cols) if r * cols + c < n_imgs) for r in range(rows)]
    total_w = min(MAX_SIDE, sum(col_ws) + gap * (cols + 1))
    total_h = min(MAX_SIDE, sum(row_hs) + gap * (rows + 1))

    mode = "RGBA" if bg == "transparent" else "RGB"
    fill = (0, 0, 0, 0) if mode == "RGBA" else (255, 255, 255)
    board = Image.new(mode, (total_w, total_h), fill)

    y_cur = gap
    idx = 0
    for r in range(rows):
        x_cur = gap
        for c in range(cols):
            if idx < n_imgs:
                tile = scaled[idx].convert(mode)
                dx = x_cur + (col_ws[c] - tile.width) // 2
                dy = y_cur + (row_hs[r] - tile.height) // 2
                if mode == "RGBA":
                    board.alpha_composite(tile, dest=(dx, dy))
                else:
                    board.paste(tile, (dx, dy))
                idx += 1
            x_cur += col_ws[c] + gap
        y_cur += row_hs[r] + gap

    ctx.note.update(tileCount=n_imgs, outputSize=list(board.size), provenanceCount=len(provenance))
    pic = ctx.picture(board)
    if provenance:
        pic["provenance"] = provenance
    return {"image": pic}


@action("Pair")
def pair(ctx, data, values):
    slots = ("first", "second", "third", "fourth")[:int(data.get("count", 2))]
    items = [values[s] for s in slots]
    if data["reverse"] and len(items) > 1:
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
        clean_rec = ctx.archive.put(Image.open(BytesIO(stripped)))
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
    aliases, alias_to_idx = review_guard.verify_batch(batch, ctx.archive, ctx.body)
    prompt_port = values.get("text")
    if ctx.body.get("schema") == "visual-snapshot/2":
        res = ctx.order_resolution or {}
        compiled_v2 = res.get("compiledSnapshotV2")
        if compiled_v2 is None:
            from .scene_contract import project_snapshot_v2_order
            compiled_v2 = project_snapshot_v2_order(ctx.body)["compiled"]
        judge_text = compiled_v2["judge"]
        ctx.note["snapshotV2JudgeText"] = judge_text
        if prompt_port is None:
            prompt_port = {"kind": "text", "text": judge_text, "refs": [], "notes": []}
        elif judge_text not in (prompt_port.get("text") or ""):
            prompt_port = {**prompt_port, "text": (prompt_port.get("text") or "") + "\n\n" + judge_text}
    if data.get("judgeMode") == "model":
        votes = ctx.providers.invoke_vision_judge(
            ctx, batch, data, aliases, alias_to_idx,
            prompt_port=prompt_port, refs_port=values.get("refs"),
        )
    else:
        profile = data.get("localProfile", "balanced")
        count = max(data.get("minimumSeats", 1), 3 if profile == "scenario" else 2)
        ctx.count("judges", count)
        panel = review.judge(ctx.archive, batch, profile, ctx.run, ctx.job, ctx.current)["panel"]
        seats = []
        for num, seat in enumerate(panel[:count], 1):
            original = {seat["assignments"][r["alias"]]: r for r in seat["rows"]}
            scores, reasons, checks = {}, {}, {}
            for al in aliases:
                index = alias_to_idx[al]
                assessment = batch["items"][index].get("simulation", {})
                row = original[index]
                required = assessment.get("verdict", "unknown")
                optional = assessment.get("optionalVerdict", "unknown")
                check(required in ("pass", "fail", "unknown") and optional in ("pass", "fail", "unknown"),
                      "合成样例的判断标记无效。", "bad_votes", 409)
                if profile == "scenario":
                    scores[al] = (90, 87, 92)[num - 1] if required != "fail" else (38, 51, 45)[num - 1]
                    reasons[al] = assessment.get("reason") or "缺少本机场景判据，无法判断。"
                else:
                    scores[al] = row["score"]
                    reasons[al] = "本机像素统计 · " + row["reason"] + "。" + row["concern"]
                if assessment or profile == "scenario" or ctx.reviewed or ctx.lock.get("requireChecks"):
                    checks[al] = {"required": required, "optional": optional}
            seats.append(dict(seat=f"local_sim_{num}", kind="local_sim", status="ok", scores=scores,
                              reasons=reasons, checks=checks, rejectAll=False))
        ctx.note.update(judgeMode="local_sim", simulated=True, localProfile=profile, seatCount=count)
        votes = dict(kind="ballots", vision=True, judgeMode="local_sim", aliases=aliases,
                     aliasToIndex=alias_to_idx, requireAllSeats=bool(data.get("requireAllSeats", False)),
                     batch=batch, seats=seats)
    return {"ballots": review_guard.seal_votes(ctx, data, votes, values)}


@action("VisionAggregate")
def vision_aggregate(ctx, data, values):
    ctx.count("aggregations")
    ballots = values["ballots"]
    decision = review_guard.decide(ballots, data)
    ctx.note["decision"] = decision
    if decision["winner"] is None:
        return {"image": {"kind": "rejected", "reason": decision["reason"]}}
    result = ballots["batch"]["items"][decision["winner"] - 1]
    ctx.archive.get(result)
    return {"image": result}


@action("BoundedRepair")
def bounded_repair(ctx, data, values):
    ctx.count("aggregations")
    ballots = values["ballots"]
    decision = review_guard.decide(ballots, data, repair=True)
    ctx.note["decision"] = decision
    has_provider = ctx.current in ctx.lock.get("providers", {})
    emit_fb = bool(data.get("emitFallbackText", False))

    def _pack(img_val: dict, fb_prompt: str | None = None) -> dict:
        if not emit_fb:
            return {"image": img_val}
        if fb_prompt is None:
            return {
                "image": img_val,
                "fallbackText": {"kind": "skipped", "branch": ctx.current, "selected": "primary_passed"},
            }
        return {"image": img_val, "fallbackText": {"kind": "text", "text": fb_prompt}}

    def _build_fallback_prompt(repaired_reason: str = "") -> str:
        parts = []
        if decision.get("critique"):
            parts.append("【上一版初审三席缺陷诊断】\n" + decision["critique"])
        elif decision.get("reason"):
            parts.append("【上一版初审拦截原因】\n" + decision["reason"])
        if repaired_reason and repaired_reason != decision.get("reason"):
            parts.append("【上一版局部返修后仍未消除的硬伤】\n" + repaired_reason)
        joined = "\n\n".join(parts) or "上一版底图空间遮挡、景别站姿或角色配饰未通过审核"
        return (
            "【重要警告：上一版底图已被评审团拒稿！本次必须从零重新构图起稿，优先彻底规避以下历史缺陷】\n"
            f"{joined}\n\n"
            "【原镜头与空间导演要求】\n"
            f"{values['text']['text']}"
        )

    if decision["winner"] is not None:
        released = 0
        if has_provider:
            released = ctx.providers.release_unused_actions(
                ctx.run, [f"{ctx.current}:repair", f"{ctx.current}:rejudge"], reason="attempt1_passed"
            )
        ctx.note.update(repaired=False, releasedActions=released)
        result = ballots["batch"]["items"][decision["winner"] - 1]
        ctx.archive.get(result)
        return _pack(result, None)

    if not data.get("enableRepair", True) or not has_provider:
        ctx.note["repaired"] = False
        rej = {"kind": "rejected", "reason": decision["reason"]}
        return _pack(rej, _build_fallback_prompt())

    best_idx = (int(decision["bestRejectedIndex"]) + 1) if "bestRejectedIndex" in decision else 1
    draft_img = ballots["batch"]["items"][best_idx - 1]
    critique = decision.get("critique") or decision.get("reason") or "画面姿态、遮挡或角色特征未达标"
    repaired_out = ctx.providers.invoke_bounded_repair(
        ctx,
        draft_img,
        values["text"],
        critique,
        refs_port=values.get("refs"),
        threshold=int(data["threshold"]),
        optional_unknown=ballots.get("optionalUnknown", "allow"),
    )
    if repaired_out.get("kind") == "image":
        ctx.archive.get(repaired_out)
        return _pack(repaired_out, None)
    return _pack(repaired_out, _build_fallback_prompt(repaired_out.get("reason", "")))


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


@action("SceneRoute")
def scene_route(ctx, data, values):
    hit = outbound.evaluate_scene_route(ctx.body, values["text"]["text"], data)
    which = "hit" if hit else "miss"
    ctx.note.update(selected=which, condition=data.get("condition"), targetValue=data.get("targetValue"))
    return {
        key: values["text"] if key == which else {"kind": "skipped", "branch": ctx.current, "selected": which}
        for key in ("hit", "miss")
    }


@action("Merge")
def merge(ctx, data, values):
    selected = [k for k, v in values.items() if v["kind"] != "skipped"]
    check(len(selected) == 1, "分支汇合需要且只能有一个生效输入", "branch_shape")
    ctx.note["selected"] = selected[0]
    return {"image": values[selected[0]]}


@action("FallbackImage")
def fallback_image(ctx, data, values):
    prim = values["primary"]
    fb = values["fallback"]
    if prim["kind"] == "image":
        ctx.note["selected"] = "primary"
        return {"image": prim}
    ctx.note.update(selected="fallback", primaryRejectedReason=prim.get("reason", ""))
    return {"image": fb}


@action("Output")
def output(ctx, data, values):
    item = values["image"]
    ctx.archive.get(item)
    if ctx.item["mode"] == "api":
        item = ctx.archive.put_public_delivery(item)
    return {"png": item}
