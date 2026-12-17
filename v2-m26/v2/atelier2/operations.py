"""Allowed local tools. These operators only see their actual port inputs and frozen parameters."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import drawing, review, structure
from .catalog import PREFIX
from .common import MAX_BRIEF, MAX_PROMPT, check, digest, fail, text_value, uid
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


@action("Request")
def request(ctx, data, values):
    return {"text": {"kind": "text", "text": ctx.body["request"], "refs": [], "notes": []}}


@action("Generate")
@action("LLM")
def model(ctx, data, values):
    if ctx.current in ctx.lock.get("frozen", {}):
        record = ctx.lock["frozen"][ctx.current]
        ctx.note.update(pinned=True, source=record["action"], hash=record["hash"], parent=record["run"])
        return structure.values(record, ctx.current)
    return ctx.providers.invoke(ctx, values["text"], values.get("ratio"))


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
    read(record, values["text"]["text"], ctx.body)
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
    return {"png": item}
