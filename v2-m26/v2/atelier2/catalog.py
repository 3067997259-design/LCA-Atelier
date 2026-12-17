"""Declarative node and port catalogue shared by the UI, CLI and the runtime."""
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
    choice("use", "参考范围", ("auto", "随请求匹配"), ("both", "晴汐与图书馆"),
           ("actor", "只用晴汐 q2"), ("place", "只用图书馆全景"), ("none", "不使用参考")),
    choice("order", "参考顺序", ("actor-first", "人物在前"), ("place-first", "场景在前")),
    toggle("exact", "缺少架间近景时停止"),
)
PATTERN = text("pattern", "文本模板 · 保留 {text}", "{text}", 4096, multiline=True)
PALETTE = choice("palette", "配色", ("auto", "随场景"), ("dawn", "晨曦"),
                 ("twilight", "暮光"), ("mint", "薄荷"))
SCENE = choice("scene", "场景", ("auto", "从文字匹配"), ("library", "图书馆"),
               ("coast", "海岸灯塔"), ("sky", "山间天文台"))
COUNT = integer("count", "候选张数", 3, 2, 3)
PROFILE = choice("profile", "评分侧重", ("balanced", "综合"), ("color", "色彩"), ("light", "明暗"))
RULE = choice("rule", "计分方式", ("mean", "平均分"), ("median", "中位数"), ("floor", "最低分"))
THRESHOLD = integer("threshold", "通过分数", 50, 0, 100)

add("Request", "请求", "request", "输入与交付", "接收本次文字和可选上下文。", [], ["text"])
add("Output", "交付 PNG", "output", "输入与交付", "将接到的这一张图登记为唯一交付原图。",
    ["image"], ["png"])
PROFILE_REF = text("preset", "预设", "", 48, optional=True)
CONTEXT = text("contextKeys", "一并发送的上下文字段 · 用逗号分隔", "", 800, optional=True)
SKILL = text("skill", "绘图 Skill", "", 48, optional=True)
STRUCTURE = text("structure", "附加字段", "", 4096, optional=True, multiline=True)
FIELD = choice("field", "取用结果", ("text", "纯文字"), ("prompt", "JSON · prompt"),
               ("camera", "JSON · camera"), ("notes", "JSON · notes"),
               ("layout", "构图 · 提示词与画幅"), ("custom", "自定义结构"))
add("Generate", "图像生成", "spark", "模型与素材", "按已选预设生成一张图。先预演并确认外发。",
    ["text"], ["image"], PROFILE_REF, CONTEXT, SKILL,
    *(choice(key, label + "覆盖", ("", "跟随预设"), ("omit", "不发送"),
             *((("upstream", "上游枚举端口"),) if key == "aspect_ratio" else ()),
             *((v, {"auto": "由模型决定", "low": "低", "medium": "中", "high": "高"}.get(v, v))
               for v in values if v)) for key, (_, label, values) in OPTIONS.items()))
add("LLM", "LLM 改写", "text", "模型与素材", "按模板发给文字模型。可只运行到这里，再固定输出。",
    ["text"], ["text"], PROFILE_REF, CONTEXT, SKILL,
    text("instruction", "系统提示词", "把画面描述改写成具体的绘图提示词。只返回改写结果。", 4096,
         optional=True, multiline=True),
    text("pattern", "输入模板 · 保留 {text}", "{text}", 4096, multiline=True),
    toggle("readDownstream", "读取下游绘图能力"), FIELD, STRUCTURE)
add("FixedText", "固定文字", "stamp", "模型与素材", "只读取已存档的文字输出。校验原输入、来源和内容摘要。",
    ["text"], ["text"], text("source", "历史文字动作 ID", "", 32, optional=True),
    text("sourceHash", "原输出摘要", "", 64, optional=True), FIELD, STRUCTURE)
add("Detail", "结构细节", "text", "文字与参考", "把结构化字段作为带标签的文字接入提示词。",
    ["text", port("value", "enum", "字段")], ["text"],
    choice("valueType", "字段类型", ("enum", "枚举"), ("string", "文字"), ("bool", "布尔"), ("number", "数值")),
    text("caption", "标签", "补充", 40))
add("Materials", "版本参考图", "library", "模型与素材", "携带按顺序锁定的参考图。只有图片编辑预设可接收。",
    ["text"], ["text"], text("selection", "素材次序 · ID@版本:用途", "", 400, optional=True))
add("References", "合成参考", "library", "文字与参考", "按用途附加本地色卡。人物仅有晴汐 q2，场景仅有图书馆全景。",
    ["text"], ["text"], *REFERENCES)
add("Template", "镜头文本", "text", "文字与参考", "在 {text} 前后加入一段固定文字。只替换一次，不执行表达式。",
    ["text"], ["text"], PATTERN)
add("Card", "本机绘制", "pen", "绘制", "按文本与色卡绘制一张本机插画卡。可换场景、配色和构图。",
    ["text"], ["image"], SCENE, PALETTE, integer("variant", "构图", 1, 1, 3))
add("Paint", "多稿绘制", "stack", "绘制", "按相同文字绘制两至三张候选，保留原始顺序。",
    ["text"], ["batch"], SCENE, PALETTE, COUNT)
add("Agent", "绘图 Agent", "spark", "绘制", "程序模拟。一次完成查色卡、转写与多稿绘制，保留候选顺序。",
    ["text"], ["batch"], *REFERENCES, PATTERN, SCENE, PALETTE, COUNT, simulated=True)
add("Frame", "装裱", "frame", "图像处理", "在图像四周增加等宽外框。宽度为 0 时原样输出。",
    ["image"], ["image"], choice("color", "边框颜色", ("paper", "米白"), ("ink", "墨蓝"),
                                 ("coral", "珊瑚"), ("jade", "松绿")),
    integer("width", "边框宽度 · 像素", 24, 0, 64))
add("Tone", "调色", "tune", "图像处理", "对实际像素混合滤镜，强度为 0 时保持原图。",
    ["image"], ["image"], choice("effect", "滤镜", ("mono", "黑白"), ("rose", "玫瑰印刷"),
                                ("sea", "蓝晒"), ("sepia", "旧相片")), integer("strength", "强度 · %", 85, 0, 100))
add("Signature", "署名", "stamp", "图像处理", "将中文或短署名绘在指定位置，可在选片后添加。",
    ["image"], ["image"], text("name", "署名", "画室", 12),
    choice("corner", "位置", ("right", "右上角"), ("left", "左上角")))
add("Pair", "组成候选", "pair", "评审与选择", "把两张图按端口顺序组成一组候选，与执行先后无关。",
    [port("first", "image", "图一"), port("second", "image", "图二")], ["batch"],
    toggle("reverse", "交换两张的顺序"))
add("Judge", "程序盲审", "judge", "评审与选择", "三席模拟评委只看匿名像素，按亮度、对比与色彩打分，保留每票理由。",
    ["batch"], ["ballots"], PROFILE, simulated=True)
add("Select", "汇总选片", "select", "评审与选择", "按门槛选择排名第一的原图。全组不合格则不交图。",
    ["ballots"], ["image"], RULE, THRESHOLD)
add("Pick", "按序选片", "pick", "评审与选择", "直接选择指定序号。缺少这张图时停止。",
    ["batch"], ["image"], integer("index", "第几张", 1, 1, 3))
add("Switch", "文字分流", "split", "分支", "文字含关键词时走命中分支。未选分支传递跳过标记，不执行处理。",
    ["text"], [port("hit", "text", "命中"), port("miss", "text", "其他")], text("keyword", "关键词", "海", 16))
add("Merge", "分支汇合", "merge", "分支", "只接收互斥的两条图像路径。必须恰好有一条生效。",
    [port("hit", "image", "命中"), port("miss", "image", "其他")], ["image"])

KEYS = {v["key"].lower(): v for v in TYPES.values()}


def describe(key):
    check(type(key) is str, "未指定节点种类", "unknown_node")
    spec = TYPES.get(key) or KEYS.get(key.lower())
    check(spec is not None, "没有这种已批准的本地节点", "unknown_node")
    return spec


def interface(n, side):
    spec = TYPES[n["type"]]
    group = spec[side]
    if side == "outputs" and spec["key"] in ("LLM", "FixedText"):
        return [*group, *(port("f_" + r["id"], r["type"], r["name"]) for r in structure.schema(n["data"]))]
    if side == "inputs":
        if spec["key"] == "Detail":
            return [group[0], port("value", n["data"]["valueType"], "字段")]
        if spec["key"] == "Generate" and n["data"]["aspect_ratio"] == "upstream":
            return [*group, port("ratio", "enum", "画幅")]
    return group


def bindings(names, *, nodes=()):
    """Send only static handle names and locally validated instance overrides."""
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
