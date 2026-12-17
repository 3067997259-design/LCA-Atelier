"""Declarative node and port catalogue shared by the UI, CLI and runtime."""
from __future__ import annotations

from .common import check
from .capabilities import OPTIONS
from . import structure

PREFIX = "atelier.local."
TYPES: dict[str, dict] = {}
PORT_NAMES = {"text": "文本", "image": "图像", "batch": "候选组", "ballots": "评票", "png": "原图"}


def port(key, kind=None, label=None):
    return dict(key=key, kind=kind or key, label=label or PORT_NAMES[key])


def choice(key, label, *pairs):
    return dict(key=key, kind="choice", label=label, default=pairs[0][0], options=list(pairs))


def integer(key, label, start, low, high):
    return dict(key=key, kind="int", label=label, default=start, min=low, max=high)


def text(key, label, start, limit, **options):
    return dict(key=key, kind="text", label=label, default=start, max=limit, **options)


def toggle(key, label, start=False):
    return dict(key=key, kind="bool", label=label, default=start)


def add(key, label, icon, group, description, inputs, outputs, *fields, simulated=False):
    def ports(values):
        return [port(v) if type(v) is str else v for v in values]
    name = PREFIX + key
    TYPES[name] = dict(type=name, key=key, label=label, description=description, icon=icon,
                       group=group, inputs=ports(inputs), outputs=ports(outputs),
                       fields=list(fields), simulated=simulated)


REFERENCES = (
    choice("use", "参考范围", ("auto", "自动匹配"), ("both", "晴汐与图书馆"),
           ("actor", "仅晴汐"), ("place", "仅图书馆"), ("none", "不使用")),
    choice("order", "参考顺序", ("actor-first", "人物在前"), ("place-first", "场景在前")),
    toggle("exact", "缺少近景时停止"),
)
PATTERN = text("pattern", "文本模板（保留 {text}）", "{text}", 4096, multiline=True)
PALETTE = choice("palette", "配色", ("auto", "随场景"), ("dawn", "晨曦"),
                 ("twilight", "暮光"), ("mint", "薄荷"))
SCENE = choice("scene", "场景", ("auto", "自动匹配"), ("library", "图书馆"),
               ("coast", "海岸灯塔"), ("sky", "山间天文台"))
COUNT = integer("count", "候选张数", 3, 2, 3)
PROFILE = choice("profile", "评分侧重", ("balanced", "综合"), ("color", "色彩"), ("light", "明暗"))
RULE = choice("rule", "计分方式", ("mean", "平均分"), ("median", "中位数"), ("floor", "最低分"))
THRESHOLD = integer("threshold", "通过分数", 50, 0, 100)

add("Request", "提示词输入", "request", "输入与交付", "工作流入口，接收画面描述与上下文。", [], ["text"])
add("Output", "交付 PNG", "output", "输入与交付", "将最终图像作为工作流交付结果输出。", ["image"], ["png"])

MODEL_REF = text("model", "模型", "", 48, optional=True)
PROFILE_REF = text("preset", "预设（可选）", "", 48, optional=True)
CONTEXT = text("contextKeys", "附带上下文字段", "", 800, optional=True)
SKILL = text("skill", "绘图 Skill", "", 48, optional=True)
STRUCTURE = text("structure", "附加字段", "", 4096, optional=True, multiline=True)
PIN_ACTION = text("pinnedAction", "固定输出动作", "", 32, optional=True)
PIN_HASH = text("pinnedHash", "固定输出摘要", "", 64, optional=True)
FIELD = choice("field", "输出格式", ("text", "纯文本"), ("prompt", "JSON · prompt"),
               ("camera", "JSON · camera"), ("notes", "JSON · notes"),
               ("layout", "提示词 + 画幅"), ("custom", "自定义字段"))

add("Generate", "图像生成", "spark", "模型与素材", "调用生图模型出图；接入参考图时自动切换编辑模式。",
    ["text"], ["image"], MODEL_REF, PROFILE_REF, CONTEXT, SKILL,
    *(choice(key, label, ("", "默认"), ("omit", "不发送"),
             *((("upstream", "由上游控制"),) if key == "aspect_ratio" else ()),
             *((v, {"auto": "自动", "low": "低", "medium": "中", "high": "高"}.get(v, v))
               for v in values if v)) for key, (_, label, values) in OPTIONS.items()))

add("LLM", "LLM 改写", "text", "模型与素材", "润色提示词或输出结构化构图字段，支持就地固定结果。",
    ["text"], ["text"], MODEL_REF, PROFILE_REF, CONTEXT, SKILL,
    text("instruction", "系统提示词", "将输入改写为画面感强、构图清晰的绘图提示词，直接返回结果。", 4096,
         optional=True, multiline=True),
    text("pattern", "输入模板（保留 {text}）", "{text}", 4096, multiline=True),
    toggle("readDownstream", "同步下游绘图能力"), FIELD, STRUCTURE, PIN_ACTION, PIN_HASH)

add("FixedText", "固定文字", "stamp", "模型与素材", "复用已存档的历史文字输出（旧版兼容节点）。",
    ["text"], ["text"], text("source", "历史动作 ID", "", 32, optional=True),
    text("sourceHash", "输出摘要", "", 64, optional=True), FIELD, STRUCTURE)

add("Detail", "字段拼接", "text", "文字与参考", "将结构化字段带标签并入提示词。",
    ["text", port("value", "enum", "字段")], ["text"],
    choice("valueType", "字段类型", ("enum", "枚举"), ("string", "文字"), ("bool", "布尔"), ("number", "数值")),
    text("caption", "标签", "补充", 40))

add("Materials", "参考图", "library", "模型与素材", "按顺序向图像生成节点附带 1–8 张参考图。",
    ["text"], ["text"], text("selection", "参考图列表", "", 800, optional=True))

add("References", "本地色卡", "library", "文字与参考", "附加内置本地色卡用于离线测试。",
    ["text"], ["text"], *REFERENCES)

add("Template", "文本模板", "text", "文字与参考", "在输入文本前后拼接固定模板文字。",
    ["text"], ["text"], PATTERN)

add("Card", "本地插画卡", "pen", "离线绘制", "离线生成程序插画卡片，不调用外部模型。",
    ["text"], ["image"], SCENE, PALETTE, integer("variant", "构图", 1, 1, 3))

add("Paint", "多稿绘制", "stack", "离线绘制", "离线生成 2–3 张候选卡片。",
    ["text"], ["batch"], SCENE, PALETTE, COUNT)

add("Agent", "模拟 Agent", "spark", "离线绘制", "离线模拟参考匹配与多稿绘制流程。",
    ["text"], ["batch"], *REFERENCES, PATTERN, SCENE, PALETTE, COUNT, simulated=True)

add("Frame", "装裱", "frame", "图像处理", "在画面四周添加等宽装裱外框。",
    ["image"], ["image"], choice("color", "边框颜色", ("paper", "米白"), ("ink", "墨蓝"),
                                 ("coral", "珊瑚"), ("jade", "松绿")),
    integer("width", "边框宽度 (px)", 24, 0, 64))

add("Tone", "调色", "tune", "图像处理", "叠加双色调滤镜效果。",
    ["image"], ["image"], choice("effect", "滤镜", ("mono", "黑白"), ("rose", "玫瑰印刷"),
                                ("sea", "蓝晒"), ("sepia", "旧相片")), integer("strength", "强度 (%)", 85, 0, 100))

add("Signature", "署名", "stamp", "图像处理", "在画面角落添加署名水印。",
    ["image"], ["image"], text("name", "署名", "画室", 12),
    choice("corner", "位置", ("right", "右上角"), ("left", "左上角")))

add("Pair", "合并候选", "pair", "评审与选择", "将两张图像合并为有序候选组。",
    [port("first", "image", "图一"), port("second", "image", "图二")], ["batch"],
    toggle("reverse", "交换顺序"))

add("Judge", "程序盲审", "judge", "评审与选择", "模拟三席评委对候选组匿名打分。",
    ["batch"], ["ballots"], PROFILE, simulated=True)

add("Select", "汇总选片", "select", "评审与选择", "按门槛选出得分最高的候选图。",
    ["ballots"], ["image"], RULE, THRESHOLD)

add("Pick", "按序选片", "pick", "评审与选择", "从候选组中取指定序号的图。",
    ["batch"], ["image"], integer("index", "第几张", 1, 1, 3))

add("Switch", "条件分流", "split", "分支", "按关键词将文本分流到两条路径。",
    ["text"], [port("hit", "text", "命中"), port("miss", "text", "其他")], text("keyword", "关键词", "海", 16))

add("Merge", "分支汇合", "merge", "分支", "汇合互斥的两条图像分支。",
    [port("hit", "image", "命中"), port("miss", "image", "其他")], ["image"])

KEYS = {v["key"].lower(): v for v in TYPES.values()}


def describe(key):
    check(type(key) is str, "未指定节点类型", "unknown_node")
    spec = TYPES.get(key) or KEYS.get(key.lower())
    check(spec is not None, "不支持的节点类型", "unknown_node")
    return spec


def interface(n, side):
    spec = TYPES[n["type"]]
    group = spec[side]
    if side == "outputs" and spec["key"] in ("LLM", "FixedText"):
        return [*group, *(port("f_" + r["id"], r["type"], r["name"]) for r in structure.schema(n["data"]))]
    if side == "inputs":
        if spec["key"] == "Detail":
            return [group[0], port("value", n["data"]["valueType"], "字段")]
        if spec["key"] == "Generate" and n["data"].get("aspect_ratio") == "upstream":
            return [*group, port("ratio", "enum", "画幅")]
    return group


def bindings(names, *, nodes=()):
    registry = {k: {side: [p["key"] for p in TYPES[k][side]] for side in ("inputs", "outputs")}
                for k in sorted(set(names))}
    for n in nodes:
        if n["type"] not in registry:
            continue
        group = registry[n["type"]]
        local = {side: [p["key"] for p in interface(n, side)] for side in ("inputs", "outputs")}
        if any(group[side] != keys for side, keys in local.items()):
            group.setdefault("instances", {})[n["id"]] = local
    return registry
