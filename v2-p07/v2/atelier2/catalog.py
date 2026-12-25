"""Declarative node and port catalogue shared by the UI, CLI and runtime."""
from __future__ import annotations

from .acg_layout import CAMERA_PRESET_CHOICES, TOPOLOGY_GUARD_CHOICES
from .common import check
from .capabilities import OPTIONS
from . import modules, structure

PREFIX = "atelier.local."
TYPES: dict[str, dict] = {}
PORT_NAMES = {
    "text": "文本",
    "image": "图像",
    "batch": "候选组",
    "ballots": "评票",
    "png": "原图",
    "scene": "场景包",
    "refs": "有序参考",
}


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
VISION_RULE = choice(
    "rule", "计分方式",
    ("mean", "等权平均分"),
    ("weighted", "按席位加权分"),
    ("median", "中位数"),
    ("floor", "最低分"),
)
THRESHOLD = integer("threshold", "通过分数", 50, 0, 100)

add("Request", "提示词输入", "request", "输入与交付", "工作流入口，接收画面描述与上下文。", [], ["text"])
add("SceneInput", "场景输入", "scene", "语义与场景",
    "接收结构化 lca.scene/1 或纯文本场景，输出场景包与镜头文字。",
    [], [port("scene", "scene", "场景"), port("text", "text", "镜头文字")],
    text("defaultWorld", "默认世界 ID", "demo", 96, optional=True),
    text("sampleScene", "草稿场景 JSON", "", 16384, optional=True, multiline=True))
add("Output", "交付 PNG", "output", "输入与交付",
    "直出按连线交付。开启受审后，所有可达分支都须在最后一次改图后通过完整评审。", ["image"], ["png"],
    toggle("reviewed", "受审交付（校验整条路线和最终原件）"))

add("IdentityResolve", "身份解析", "identity", "语义与场景",
    "按世界与分支解析观察者、入镜角色、场所及作者固定槽位，第一人称观察者不入镜。",
    ["scene"], [port("scene", "scene", "已解析身份")],
    text("worldId", "世界覆盖（留空随请求）", "", 96, optional=True),
    toggle("strictBranch", "拒绝未登记分支"),
    toggle("allowAliases", "允许纯文本别名匹配", True),
    text("objectSlots", "固定物件实体 ID（逗号分隔）", "", 400, optional=True),
    toggle("matchObjectsInText", "自动匹配题面中提及的物件实体"),
    text("styleSlot", "固定画风实体 ID", "", 64, optional=True),
    text("pinMap", "草稿别名消歧 JSON", "", 2048, optional=True, multiline=True))

add("AssetRetrieve", "资产检索", "library", "语义与场景",
    "按实体、用途、服装与镜头条件检索已批准资产版本（支持多槽位全身+角度/表情自适应组合）。",
    ["scene"], [port("refs", "refs", "候选参考"), port("scene", "scene", "检索记录")],
    toggle("includeCharacters", "检索入镜角色参考", True),
    choice("characterSlots", "角色选图策略",
           ("single", "单张主参考（兼容旧流）"),
           ("adaptive", "多槽位自适应（全身服设 + 动作匹配特写）")),
    integer("maxExtraPerActor", "每角色最多补充特写张数", 2, 0, 3),
    toggle("includePlace", "检索场所参考", True),
    toggle("includeObjects", "检索物件参考", True),
    toggle("includeStyle", "检索固定画风参考", True),
    text("closeupHints", "附加近景触发词（逗号分隔）", "", 240, optional=True),
    choice("missingActor", "缺角色参考策略", ("stop", "停止"), ("describe", "改用已批准文字"), ("omit", "省略")),
    choice("missingClose", "缺近景参考策略", ("fallback_wide", "声明仅作全景参考"), ("stop", "停止"),
           ("describe", "改用已批准文字"), ("omit", "省略")),
    choice("missingPlace", "缺场所参考策略", ("omit", "省略"), ("stop", "停止"), ("describe", "改用已批准文字")),
    text("manualPins", "草稿手动固定绑定 JSON", "", 2048, optional=True, multiline=True))

add("AssetCompose", "筛选与组合", "compose", "语义与场景",
    "按排序规则与上限组合有序参考图，并做最小字段文字投影（私有备注永不外发）。",
    ["scene", "refs"], [port("text", "text", "镜头说明"), port("refs", "refs", "有序参考")],
    choice("order", "参考排序", ("actor-first", "人物在前"), ("place-first", "场景在前"),
           ("face-first", "面部特写在前"), ("input-order", "按入镜顺序"), ("priority", "按优先级")),
    integer("maxRefs", "最大参考张数", 4, 1, 14),
    choice("cameraPreset", "ACG 演出机位预设", *CAMERA_PRESET_CHOICES),
    choice("topologyGuard", "物理拓扑红线（防断页/悬浮/穿模）", *TOPOLOGY_GUARD_CHOICES),
    toggle("projectVisualSpec", "投影实体固有体格与空间尺度", False),
    toggle("projectAssetPrompt", "投影命中参考图造型锚定词", False),
    text("cameraOverride", "自定义机位覆盖说明（可选，留空走内置预设）", "", 1024, optional=True, multiline=True),
    toggle("projectRefOrder", "投影参考图序号对应关系", True),
    toggle("projectPublicDesc", "投影已批准的外发描述", True),
    toggle("projectAction", "投影角色动作", True),
    toggle("projectTime", "投影时段", True),
    toggle("projectObserverNote", "投影视角说明", True),
    toggle("requireImageForEdit", "编辑缺图时停止"))

add("RefsSelect", "参考图分流", "library", "语义与场景",
    "按阶段精准筛选与重排参考图子集（如第一棒仅喂全身+场景定构图、第二棒喂面部特写锁脸），并自动重写图号说明。",
    ["refs"], [port("refs", "refs", "筛选后参考")],
    toggle("useText", "同步改写镜头说明中的参考图序号", True),
    text("includePurposes", "保留用途（逗号分隔，留空不限）", "actor,body,wide,close", 240, optional=True),
    text("excludePurposes", "排除用途（逗号分隔）", "", 240, optional=True),
    integer("maxRefs", "本阶段最大参考张数", 6, 1, 14),
    choice("order", "本阶段排位", ("keep", "保持上游顺序"), ("actor-first", "全身与人物在前"),
           ("face-first", "面部特写在前"), ("place-first", "场景环境在前")))

add("ScenePreview", "本机合成预览", "pen", "离线绘制",
    "零模型离线合成图，直观反映视角、入镜角色、服装、参考色卡与缺失声明。",
    ["text", "refs"], ["image"], PALETTE, integer("variant", "构图", 1, 1, 3))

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

add("Generate", "图像生成", "spark", "模型与素材",
    "调用生图模型出图；支持底图接力、局部遮罩、固定种子、内联角色标签与结果 📌 固定。",
    ["text"], ["image"], MODEL_REF, PROFILE_REF, CONTEXT, SKILL,
    toggle("useDraft", "接收上游底图接力精修"),
    toggle("bypassOnAcgFaceSkip", "无头特写/极远景自动跳过本步精修（直传底图）", False),
    choice("draftOrder", "底图排位", ("draft-first", "底图置首（图 1 为底图）"), ("refs-first", "参考图在前（底图置尾）")),
    toggle("useMask", "接收局部重绘遮罩 (mask)"),
    text("promptPrefix", "阶段附加指令（可选）", "", 1024, optional=True, multiline=True),
    text("negativePrompt", "负面排除约束（可选）", "", 1024, optional=True, multiline=True),
    choice("refMode", "参考图来源", ("auto", "沿文本连线/无参考"), ("port", "独立有序参考口")),
    toggle("requireRefs", "缺图时停止（不降级文生图）"),
    toggle("inlineRoleLabels", "内联标签附带角色与服装说明"),
    integer("seed", "随机种子 (-1 不固定)", -1, -1, 2147483647),
    *(choice(key, label, ("", "默认"), ("omit", "不发送"),
             *((("upstream", "由上游控制"),) if key == "aspect_ratio" else ()),
             *((v, {"auto": "自动", "low": "低", "medium": "中", "high": "高"}.get(v, v))
               for v in values if v)) for key, (_, label, values) in OPTIONS.items()),
    PIN_ACTION, PIN_HASH)

add("LLM", "LLM 导演 / 改写", "text", "模型与素材",
    "支持纯文本或看图多模态（参考图/上游底图体检），可同时输出多阶段提示词与结构化字段，支持就地固定结果。",
    ["text"], ["text"], MODEL_REF, PROFILE_REF, CONTEXT, SKILL,
    toggle("useRefs", "接入有序参考图（多模态看图导演）"),
    toggle("useImage", "接入上游图像（看底图诊断缺陷）"),
    integer("visionMaxSide", "看图缩略长边 (px)", 1024, 512, 2048),
    text("temperature", "采样温度（留空默认，0.0-2.0）", "", 8, optional=True),
    text("instruction", "系统提示词", "将输入改写为画面感强、构图清晰的绘图提示词，直接返回结果。", 4096,
         optional=True, multiline=True),
    text("pattern", "输入模板（保留 {text}）", "{text}", 4096, multiline=True),
    toggle("readDownstream", "同步下游绘图能力"), FIELD, STRUCTURE, PIN_ACTION, PIN_HASH)

add("FixedText", "固定文字", "stamp", "模型与素材", "复用已存档的历史文字输出（旧版兼容节点）。",
    ["text"], ["text"], text("source", "历史动作 ID", "", 32, optional=True),
    text("sourceHash", "输出摘要", "", 64, optional=True), FIELD, STRUCTURE)

add("Detail", "字段拼接", "text", "文字与参考", "将结构化字段带标签并入提示词。",
    ["text", port("value", "enum", "字段")], ["text"],
    choice("valueType", "字段类型", ("enum", "枚举"), ("string", "文字"), ("text", "长文本"),
           ("bool", "布尔"), ("number", "数值")),
    text("caption", "标签", "补充", 40))

add("Materials", "参考图", "library", "模型与素材", "按顺序附带 1–14 张静态参考图（可选输出独立 refs 端口供分流或评审）。",
    ["text"], ["text"], text("selection", "参考图列表", "", 1200, optional=True),
    toggle("emitRefs", "同时输出有序参考端口 (refs)"))

add("References", "本地色卡", "library", "文字与参考", "附加内置本地色卡用于离线测试。",
    ["text"], ["text"], *REFERENCES)

add("Template", "文本模板", "text", "文字与参考", "在输入文本前后拼接固定模板文字。",
    ["text"], ["text"], PATTERN)

add("PromptFormat", "多路模板拼接", "text", "文字与参考",
    "将 1–4 路文本按命名槽位 {in1}..{in4} 自由组合（支持双花括号 {{ }} 输出 JSON 字面量）。",
    [port("in1", "text", "文本 1"), port("in2", "text", "文本 2")], ["text"],
    integer("slotCount", "输入路数 (1-4)", 2, 1, 4),
    text("template", "拼接模板（使用 {in1}..{in4}）", "{in1}\n\n{in2}", 8192, multiline=True))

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

add("ImageCrop", "局部裁切", "frame", "图像处理",
    "纯本地无损裁切指定区域（如截取上半身/头部特写送精修或审图），可选 LANCZOS 放大。",
    ["image"], ["image"],
    choice("presetBox", "裁切区域", ("custom", "自定义百分比"), ("upper_half", "上半幅 (50%)"),
           ("head_center", "头部居中区"), ("left_half", "左半幅"), ("right_half", "右半幅")),
    integer("xPct", "起点 X (%)", 0, 0, 95),
    integer("yPct", "起点 Y (%)", 0, 0, 95),
    integer("wPct", "宽度 (%)", 100, 5, 100),
    integer("hPct", "高度 (%)", 100, 5, 100),
    integer("upscaleTo", "放大长边至 (0 保持原尺寸)", 0, 0, 2048))

add("ImagePadResize", "画幅补边与缩放", "frame", "图像处理",
    "纯本地对齐 64 倍数补边（防模型压缩长宽变形）或等比入框缩放，支持透明 RGBA 底。",
    ["image"], ["image"],
    choice("mode", "处理模式", ("pad_multiple_64", "补边对齐 64 倍数"), ("contain_pad", "等比补边入目标框"),
           ("resize_max", "等比限制最大长边")),
    integer("targetWidth", "目标宽 / 最大边 (px)", 1536, 64, 4096),
    integer("targetHeight", "目标高 (px)", 1024, 64, 4096),
    choice("bgColor", "补边底色", ("white", "纯白"), ("transparent", "透明 RGBA"), ("edge", "边缘像素延展")))

add("ImageMask", "遮罩生成", "sliders", "图像处理",
    "纯本地生成带软羽化过渡的矩形/椭圆灰度遮罩，用于局部重绘或零漂移保护合成。",
    ["image"], [port("image", "image", "遮罩图")],
    choice("shape", "形状", ("rect", "矩形"), ("ellipse", "椭圆")),
    integer("xPct", "起点 X (%)", 25, 0, 95),
    integer("yPct", "起点 Y (%)", 10, 0, 95),
    integer("wPct", "宽度 (%)", 50, 5, 100),
    integer("hPct", "高度 (%)", 50, 5, 100),
    integer("featherPx", "羽化半径 (px)", 16, 0, 128),
    toggle("invert", "反转黑白"))

add("ImageComposite", "遮罩保护合成", "grid", "图像处理",
    "将局部精修图按遮罩贴回原底图，遮罩黑色保护区严格保证 0 像素漂移，支持 RGBA 透明图层叠加。",
    [port("base", "image", "保护底图"), port("overlay", "image", "重绘/叠加层")], ["image"],
    toggle("useMask", "接入独立灰度遮罩（关闭则直接用叠加层 Alpha 通道）", True),
    integer("xPct", "叠加起点 X (%)", 0, 0, 95),
    integer("yPct", "叠加起点 Y (%)", 0, 0, 95))

add("ImageGrid", "干净多图拼板", "grid", "图像处理",
    "将 2–4 路图像或有序参考图无字并排拼成双锚点干净参考板（自动继承全部源素材外发血缘）。",
    [port("first", "image", "图一"), port("second", "image", "图二")], ["image"],
    choice("sourceMode", "输入来源", ("images", "多路图像端口"), ("refs", "有序参考口 (refs)")),
    integer("count", "图像路数 (2-4)", 2, 2, 4),
    integer("cellMaxSide", "单格最大边长 (px)", 1024, 256, 2048),
    integer("gapPx", "格间留白 (px)", 16, 0, 64),
    choice("bgColor", "底板颜色", ("white", "纯白"), ("transparent", "透明 RGBA")))

add("Pair", "合并候选", "pair", "评审与选择", "将 1–4 张图像打包为候选组送入盲审（单张可用于物理与身份守门）。",
    [port("first", "image", "图一"), port("second", "image", "图二")], ["batch"],
    integer("count", "候选路数 (1-4)", 2, 1, 4),
    toggle("reverse", "交换顺序"))

add("BlindAnonymize", "匿名化", "blind", "评审与选择",
    "剥离元数据并按匿名代号打乱候选顺序，防止评委看到来源信息。",
    ["batch"], ["batch"], integer("shuffleSeed", "洗牌种子", 1, 0, 9999))

add("VisionJudge", "多模态评委", "judge", "评审与选择",
    "可替换的一至三席分职视觉评委（支持题面空间约束、按席发送参考对照与必过守门检查）。",
    ["batch"], ["ballots"],
    choice("judgeMode", "评委模式", ("local_sim", "本机模拟评委"), ("model", "多模态模型评委")),
    choice("localProfile", "本机模拟依据", ("balanced", "综合像素统计"), ("light", "明暗统计"),
           ("color", "色彩统计"), ("scenario", "离线场景的合成判词")),
    choice("reviewStage", "评审批次", ("main", "主线初审"), ("repair", "返修复核"),
           ("fallback", "兜底末审"), ("final", "交付前复核")),
    integer("minimumSeats", "至少需要的席数", 1, 1, 3),
    choice("optionalUnknown", "偏好无法判断时", ("allow", "标注未知并依有效票选片"),
           ("reject", "标注未知并停止选中")),
    toggle("usePrompt", "接入题面与空间约束文字"),
    toggle("applyAcgPatches", "自动叠加本幕机位豁免与物理拓扑评委补丁", True),
    toggle("useRefs", "接入角色与场景参考图对照"),
    choice("refsSeats", "参考图发送范围",
           ("seat2_plus", "仅席位 2–3（席 1 纯查物理骨架）"),
           ("all", "全部评委席"),
           ("seat1_only", "仅席位 1"),
           ("seat2_only", "仅席位 2"),
           ("seat3_only", "仅席位 3")),
    integer("maxSide", "候选图缩略长边上限 (px)", 1024, 512, 2048),
    integer("refMaxSide", "参考图缩略长边上限 (px)", 1024, 512, 2048),
    toggle("requireAllSeats", "必过守门（任一席报错或弃权即拦截）"),
    text("model", "席位 1 模型", "", 48, optional=True),
    text("model2", "席位 2 模型", "", 48, optional=True),
    text("model3", "席位 3 模型（可选）", "", 48, optional=True),
    text("rubric", "席位 1 评分准则", "从身份一致、镜头构图、氛围三项打 0-100 分并返回 JSON。", 1024, optional=True, multiline=True),
    text("rubric2", "席位 2 独立准则（留空同席位 1）", "", 1024, optional=True, multiline=True),
    text("rubric3", "席位 3 独立准则（留空同席位 1）", "", 1024, optional=True, multiline=True),
    toggle("allowHumanArbitration", "平票或异常时允许人工仲裁", True))

add("VisionAggregate", "评委汇总", "select", "评审与选择",
    "汇总多席视觉评委票据。仅加权模式使用权重，总和需大于零。独立最低分和一票否决单独生效。",
    ["ballots"], ["image"], VISION_RULE, THRESHOLD,
    toggle("requireAllSeats", "缺席视为未通过（不降低上游要求）"),
    integer("seat1Weight", "席位 1 权重", 25, 0, 100),
    integer("seat2Weight", "席位 2 权重", 25, 0, 100),
    integer("seat3Weight", "席位 3 权重", 50, 0, 100),
    choice("rejectAllPolicy", "全拒票决策略",
           ("majority", "过半数全拒拦截（兼容默认）"),
           ("any", "任一席判定全拒即一票否决")),
    integer("seat1Min", "席位 1 独立最低分", 0, 0, 100),
    integer("seat2Min", "席位 2 独立最低分", 0, 0, 100),
    integer("seat3Min", "席位 3 独立最低分", 0, 0, 100),
    choice("tiePolicy", "平票策略", ("reject", "平票不交付"), ("first", "按匿名首位")))

add("BoundedRepair", "有界守门返修", "spark", "评审与选择",
    "初审过关则立即交付并自动退回预留返修额度；初审未过则携带评委缺陷诊断自动定向返修最多 1 次，仍不过则诚实留白。",
    ["ballots", port("text", "text", "原镜头说明")], ["image"],
    VISION_RULE, THRESHOLD,
    integer("seat1Weight", "席位 1 权重", 25, 0, 100),
    integer("seat2Weight", "席位 2 权重", 25, 0, 100),
    integer("seat3Weight", "席位 3 权重", 50, 0, 100),
    choice("rejectAllPolicy", "全拒触发策略", ("any", "任一席全拒触发返修"), ("majority", "过半数全拒触发返修")),
    integer("seat1Min", "席位 1 独立最低分", 0, 0, 100),
    integer("seat2Min", "席位 2 独立最低分", 0, 0, 100),
    integer("seat3Min", "席位 3 独立最低分", 0, 0, 100),
    toggle("requireAllSeats", "缺席视为未通过", True),
    toggle("enableRepair", "未通过时启用单次自动定向返修", True),
    toggle("emitFallbackText", "拒稿时输出重画提示端口 (fallbackText)", False),
    toggle("useRefs", "返修附带锁脸与服装参考图", True),
    MODEL_REF, PROFILE_REF,
    text("repairPrefix", "返修指导前缀",
         "保持原底图整体构图与光影，严格针对以下评审缺陷做单次精准修正（修正站姿承重、遮挡顺序、服装或配饰侧别）：",
         1024, optional=True, multiline=True),
    text("rejudgeModel", "复审评委模型（受审路线返修后必填）", "", 48, optional=True),
    text("rejudgeRubric", "复审评分准则", "核对上轮指出的硬伤是否已消除且人物身份服装一致，返回 0-100 分 JSON。",
         1024, optional=True, multiline=True),
    *(choice(key, label, ("", "默认"), ("omit", "不发送"),
             *((v, {"auto": "自动", "low": "低", "medium": "中", "high": "高"}.get(v, v))
               for v in values if v)) for key, (_, label, values) in OPTIONS.items()))

add("Judge", "程序盲审", "judge", "评审与选择", "模拟三席评委对候选组匿名打分。",
    ["batch"], ["ballots"], PROFILE, simulated=True)

add("Select", "汇总选片", "select", "评审与选择", "按门槛选出得分最高的候选图。",
    ["ballots"], ["image"], RULE, THRESHOLD)

add("Pick", "按序选片", "pick", "评审与选择", "从候选组中取指定序号的图。",
    ["batch"], ["image"], integer("index", "第几张", 1, 1, 4))

add("Switch", "条件分流", "split", "分支", "按关键词将文本分流到两条路径。",
    ["text"], [port("hit", "text", "命中"), port("miss", "text", "其他")], text("keyword", "关键词", "海", 16))

add("SceneRoute", "场景条件路由", "split", "分支",
    "按结构化场景人数、视角、地点或多关键词（| 分隔）静态路由到不同画法分支，未命中侧零外发请求。",
    ["text"], [port("hit", "text", "命中"), port("miss", "text", "其他")],
    choice("condition", "路由条件",
           ("char_count_gte", "可见人数 ≥ 目标值"),
           ("char_count_eq", "可见人数 = 目标值"),
           ("perspective_is", "视角等于 (first_person / third_person)"),
           ("place_is", "地点 ID 等于"),
           ("any_keyword", "题面包含任一词（用 | 分隔）")),
    text("targetValue", "目标值", "2", 120))

add("Merge", "分支汇合", "merge", "分支", "汇合互斥的两条图像分支。",
    [port("hit", "image", "命中"), port("miss", "image", "其他")], ["image"])

add("FallbackImage", "拒稿兜底汇合", "merge", "分支",
    "主路线通过时交付主图；主路线被评委拒稿 (rejected) 时自动切换交付保守兜底分支图像。",
    [port("primary", "image", "主路线图像"), port("fallback", "image", "兜底图像")], ["image"])

add("Module", "自定义子图模块", "canvas", "自定义模块",
    "引用工作区保存的可复用声明式子图积木（改动模块无需修改源码或重启服务，预演时静态展开核算完整账本）。",
    [], [],
    text("moduleId", "模块 ID", "", 48, optional=True),
    integer("moduleRev", "锁定版本 (0=跟随最新)", 0, 0, 999999),
    text("interfaceJson", "端口声明快照 JSON", "", 8192, optional=True, multiline=True),
    text("overridesJson", "参数覆盖 JSON", "", 4096, optional=True, multiline=True))

PLATE = choice("tone", "色调", ("paper", "原色"), ("warm", "暖光"), ("cool", "冷光"))
add("ShotBrief", "镜头编译", "scene", "场景工作台",
    "按当前镜头的冻结修订分别输出绘制简报、导演依据与评审检查。请在场景页启动。",
    ["text"], [port("text", "text", "绘制简报"), port("direction", "text", "导演依据"),
               port("checks", "text", "评审依据")])
add("ShotDirector", "离线导演", "spark", "场景工作台",
    "只输出可供绘制使用的建议。若关闭此项，完整转述受用途限制的依据时会被拦截。", ["text"], ["text"],
    toggle("adviceOnly", "只输出镜头建议，不转发导演输入", True),
    text("treatment", "镜头建议", "让主体轮廓与背景留出间隙，保留动作所需空间。", 800), simulated=True)
add("ShotGuide", "无字引导图", "image", "场景工作台",
    "按镜头的几何投影绘制无字构图，输出图像。", ["text"], ["image"])
add("ShotPaint", "本机构图", "image", "场景工作台",
    "从锁定镜头与当前简报绘制示意图。", ["text"], ["image"],
    toggle("addBrief", "另接绘制简报，主文字口接导演建议"),
    choice("stage", "用途", ("card", "构图直出"), ("draft", "底稿"), ("rebuild", "重新起稿")), PLATE, simulated=True)
add("ShotGuided", "引导图起稿", "image", "场景工作台",
    "使用图像端口的实际像素作为底稿，与无图起稿对照。", ["text", "image"], ["image"],
    toggle("addBrief", "另接绘制简报，主文字口接导演建议"), PLATE, simulated=True)
add("ShotFinish", "本机精修", "image", "场景工作台",
    "在已选底稿调色，附加可控模拟条件供离线评审。", ["text", "image"], ["image"],
    choice("stage", "阶段", ("main", "主线"), ("repair", "返修"), ("fallback", "兜底")), PLATE, simulated=True)


KEYS = {v["key"].lower(): v for v in TYPES.values()}


def describe(key):
    check(type(key) is str, "未指定节点类型", "unknown_node")
    spec = TYPES.get(key) or KEYS.get(key.lower())
    check(spec is not None, "不支持的节点类型", "unknown_node")
    return spec


def interface(n, side):
    spec = TYPES[n["type"]]
    key = spec["key"]
    data = n.get("data") or {}
    if key == "Module":
        parsed = modules.parse_interface_spec(data.get("interfaceJson", ""))
        return [port(p["key"], p["kind"], p["label"]) for p in parsed[side]]
    group = list(spec[side])
    if side == "outputs":
        if key in ("LLM", "FixedText"):
            return [*group, *(port("f_" + r["id"], r["type"], r["name"]) for r in structure.schema(data))]
        if key == "Materials" and data.get("emitRefs"):
            return [*group, port("refs", "refs", "有序参考")]
        if key == "RefsSelect" and data.get("useText", True):
            return [*group, port("text", "text", "同步镜头说明")]
        if key == "BoundedRepair" and data.get("emitFallbackText"):
            return [*group, port("fallbackText", "text", "拒稿重画提示")]
        return group
    if side == "inputs":
        if key in ("ShotPaint", "ShotGuided") and data.get("addBrief"):
            return [*group, port("brief", "text", "绘制简报")]
        if key == "Detail":
            return [group[0], port("value", data["valueType"], "字段")]
        if key == "RefsSelect":
            if data.get("useText", True):
                group.append(port("text", "text", "原镜头说明"))
            return group
        if key == "PromptFormat":
            slots = [port(f"in{i}", "text", f"文本 {i}") for i in range(1, 5)]
            return slots[:int(data.get("slotCount", 2))]
        if key == "Generate":
            if data.get("useDraft"):
                group.append(port("draft", "image", "上游底图"))
            if data.get("useMask"):
                group.append(port("mask", "image", "重绘遮罩"))
            if data.get("refMode") == "port":
                group.append(port("refs", "refs", "有序参考"))
            if data.get("aspect_ratio") == "upstream":
                group.append(port("ratio", "enum", "画幅"))
            return group
        if key == "LLM":
            if data.get("useRefs"):
                group.append(port("refs", "refs", "参考图"))
            if data.get("useImage"):
                group.append(port("image", "image", "输入图像"))
            return group
        if key == "ImageComposite":
            if data.get("useMask", True):
                group.append(port("mask", "image", "保护遮罩"))
            return group
        if key == "ImageGrid":
            if data.get("sourceMode") == "refs":
                return [port("refs", "refs", "有序参考")]
            all_ports = [
                port("first", "image", "图一"),
                port("second", "image", "图二"),
                port("third", "image", "图三"),
                port("fourth", "image", "图四"),
            ]
            return all_ports[:int(data.get("count", 2))]
        if key == "Pair":
            all_ports = [
                port("first", "image", "图一"),
                port("second", "image", "图二"),
                port("third", "image", "图三"),
                port("fourth", "image", "图四"),
            ]
            return all_ports[:int(data.get("count", 2))]
        if key == "VisionJudge":
            if data.get("usePrompt"):
                group.append(port("text", "text", "题面约束"))
            if data.get("useRefs"):
                group.append(port("refs", "refs", "参考对照"))
            return group
        if key == "BoundedRepair":
            if data.get("useRefs", True):
                group.append(port("refs", "refs", "参考对照"))
            return group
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
