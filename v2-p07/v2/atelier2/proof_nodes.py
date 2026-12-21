"""Local shot operators. All actions use the signed revision attached by Studio.

The simulation tag is an explicit test oracle, never a judgement of visual quality.
No project lookup, provider choice or network operation takes place in the painter.
"""
from __future__ import annotations

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from .common import check, digest, MAX_PROMPT, text_value

TEMPLATES = {
    "shot-card": "镜头 · 直出构图",
    "shot-relay": "镜头 · 导演与精修",
    "shot-audit": "镜头 · 三席受审",
    "shot-guided": "镜头 · 引导图与三席受审",
}
OUTCOMES = {"main": "初审通过", "repair": "返修通过", "fallback": "兜底通过",
            "reject": "全部拒绝", "unknown": "关键项未知", "optional": "偏好未知"}


def template(key):
    from .graph import node, edge, normalize
    ns, wires = [], []

    def add(kind, name, col, row=0, **params):
        ns.append(node(kind, name, col*370, row*375, **params))
        return name

    def connect(source, target, plug="text", socket=None):
        wires.append((source, plug, target, socket or plug))

    def jury(stage, source, col, row, final=False):
        batch = add("Pair", stage+"_batch", col, row, count=1)
        blind = add("BlindAnonymize", stage+"_blind", col+1, row)
        panel = add("VisionJudge", stage+"_jury", col+2, row, judgeMode="local_sim",
                    localProfile="scenario", reviewStage=stage, minimumSeats=3,
                    usePrompt=True, requireAllSeats=True)
        connect(source, batch, "image", "first")
        connect(batch, blind, "batch")
        connect(blind, panel, "batch")
        connect("brief", panel, "checks", "text")
        if final:
            gate = add("VisionAggregate", stage+"_gate", col+3, row, threshold=70, rejectAllPolicy="any")
        else:
            gate = add("BoundedRepair", stage+"_gate", col+3, row, threshold=70,
                       enableRepair=False, emitFallbackText=True, useRefs=False)
            connect("brief", gate)
        connect(panel, gate, "ballots")
        return gate

    add("Request", "in", 0)
    add("ShotBrief", "brief", 1)
    connect("in", "brief")
    audit = key in ("shot-audit", "shot-guided")
    if key == "shot-card":
        last = add("ShotPaint", "card", 2)
        connect("brief", last)
        out_col = 3
    else:
        add("ShotDirector", "director", 2)
        connect("brief", "director", "direction", "text")
        if key == "shot-guided":
            add("ShotGuide", "guide", 2, 1)
            connect("brief", "guide")
            add("ShotGuided", "draft", 3, addBrief=True)
            connect("guide", "draft", "image")
        else:
            add("ShotPaint", "draft", 3, stage="draft", addBrief=True)
        connect("director", "draft")
        connect("brief", "draft", "text", "brief")
        last = add("ShotFinish", "main", 4)
        connect("draft", last, "image")
        connect("brief", last)
        out_col = 5
        if audit:
            main = jury("main", last, 5, 0)
            fix = add("ShotFinish", "repair", 9, 1, stage="repair", tone="cool")
            connect(main, fix, "fallbackText", "text")
            connect(last, fix, "image")
            repaired = jury("repair", fix, 10, 1)
            redraft = add("ShotPaint", "fallback_draft", 14, 2, stage="rebuild", tone="warm")
            connect(repaired, redraft, "fallbackText", "text")
            finish = add("ShotFinish", "fallback_refine", 15, 2, stage="fallback", tone="warm")
            # Only the pixels and a fresh, locked brief enter the final pass.
            connect(redraft, finish, "image")
            connect("brief", finish)
            end = jury("fallback", finish, 16, 2, final=True)
            back = add("FallbackImage", "secondary", 20, 1)
            connect(repaired, back, "image", "primary")
            connect(end, back, "image", "fallback")
            last = add("FallbackImage", "winner", 21)
            connect(main, last, "image", "primary")
            connect(back, last, "image", "fallback")
            out_col = 22
    add("Output", "out", out_col, reviewed=audit)
    connect(last, "out", "image")
    return normalize(dict(nodes=ns, edges=[edge("wire_"+str(i), *w) for i, w in enumerate(wires)]))


def _snapshot(ctx):
    scene = ctx.lock.get("scene")
    check(scene, "请打开「场景」选一幕，保存修订后再将它送往这条路线。", "scene_required", 409)
    return scene["snapshot"]


def _text(s):
    return {"kind": "text", "text": text_value(s, MAX_PROMPT, "镜头文字", lines=True),
            "notes": [], "refs": []}


def brief(ctx, data, values):
    snap = _snapshot(ctx)
    c = snap["compiled"]
    ctx.note.update(scene=snap["id"], revision=snap["rev"], shot=snap["shot"],
                    version=snap["digest"], variant=snap["variant"], selected=c["selection"],
                    checks=c["checks"], compiled=c["digest"], source=digest(values["text"]))
    return {"text": _text(c["draw"]), "direction": _text(c["director"]), "checks": _text(c["judge"])}


def director(ctx, data, values):
    ctx.count("directors")
    ctx.note.update(simulated=True, input=digest(values["text"]), treatment=data["treatment"])
    advice = "导演建议（可选） " + data["treatment"]
    if data.get("adviceOnly"):
        # A deterministic local director may release only its own treatment. The
        # artist receives facts through its separate scoped drawing brief.
        return {"text": _text(advice)}
    return {"text": _text(values["text"]["text"] + "\n" + advice)}


def guide(ctx, data, values):
    from .scenelab import render_frozen
    snap = _snapshot(ctx)
    img = render_frozen(snap, annotated=False)
    ctx.note.update(geometry=digest(snap["compiled"]["geometry"]), input=digest(values["text"]),
                    purpose="构图引导 · 无字", variant=snap["variant"])
    ctx.count("guides")
    result = ctx.picture(img)
    permit = ctx.lock["scene"].get("attachment")
    if permit is not None:
        check(all(result[k] == permit[k] for k in ("width", "height", "bytes", "sha256")),
              "引导图与外发预演不一致。已停止，请重新核对。", "guide_changed", 409)
    return {"image": result}


def _paint_style(image, tone, stage):
    im = image.convert("RGB")
    if stage in ("draft", "rebuild"):
        # A pale registration proof, with the plate still visible under the ink.
        line = im.convert("L").filter(ImageFilter.CONTOUR)
        im = ImageOps.colorize(line, "#385873" if stage == "draft" else "#734e3a", "#fbf5e8")
        im = Image.blend(image.convert("RGB"), im, 0.48)
    elif stage != "card":
        im = ImageEnhance.Contrast(im).enhance(1.12)
        im = ImageEnhance.Color(im).enhance(1.25)
    if tone != "paper":
        cast = Image.new("RGB", im.size, "#ffca79" if tone == "warm" else "#609acd")
        im = Image.blend(im, cast, 0.12)
    return im


def _oracle(stage, outcome):
    if outcome == "unknown":
        return dict(verdict="unknown", stage=stage, reason="模拟遮挡使必要的接触点无法确认，不能据此放行。")
    passed = outcome in ("main", "optional") or stage == outcome or (stage == "fallback" and outcome == "repair")
    reason = ("合成检查条件满足，可保留当前布局。" if passed else {
        "main": "合成缺陷一，主体轮廓与参照线相接，请拉开轮廓。",
        "repair": "合成缺陷二，修正后仍遮挡关键支点，请重新排开人物。",
        "fallback": "合成缺陷三，末稿关键物件仍不可见，本次留白。",
    }[stage])
    return dict(stage=stage, verdict="pass" if passed else "fail", reason=reason,
                optionalVerdict="unknown" if outcome == "optional" else "pass")


def paint(ctx, data, values):
    from .scenelab import render_frozen
    snap = _snapshot(ctx)
    source = values.get("image")
    stage = data.get("stage", "draft")
    if source:
        image = ctx.archive.get(source)
        ctx.note.update(inputImage=source["sha256"], inputSize=list(image.size))
    else:
        image = render_frozen(snap, annotated=False)
    image = _paint_style(image, data["tone"], stage)
    result = ctx.picture(image)
    prompt = values["text"]["text"]
    if data.get("addBrief"):
        prompt = text_value(values["brief"]["text"] + "\n" + prompt, MAX_PROMPT, "镜头与建议", lines=True)
        ctx.note.update(brief=digest(values["brief"]), advice=digest(values["text"]))
    ctx.note.update(simulated=True, stage=stage, prompt=digest(prompt),
                    variant=snap["variant"], output=result["sha256"], geometry=digest(snap["compiled"]["geometry"]))
    if stage in ("main", "repair", "fallback"):
        result["simulation"] = _oracle(stage, ctx.lock["scene"]["outcome"])
        ctx.note["oracle"] = "人为设定的模拟条件，不能证明美术质量或真实模型效果"
    ctx.count("draws")
    return {"image": result}


OPERATORS = {"ShotBrief": brief, "ShotDirector": director, "ShotGuide": guide,
             "ShotPaint": paint, "ShotGuided": paint, "ShotFinish": paint}
