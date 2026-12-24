"""Deterministic ACG layout grammar, CameraPreset state machine, and SemanticLibrary visualSpec compiler.

Separates fixed optical framing & body-relative architectural scale (locked upstream by
CameraPreset + visualSpec) from relaxed acting & weight-transfer mechanics (handled by
Director), while synchronizing seat-specific VisionJudge rubrics and exemptions.
"""
from __future__ import annotations

from math import atan, degrees, isfinite, radians, tan
from typing import Any

from .common import check, fields, text_value

DIRECTOR_SYSTEM_COPY = (
    "你是日系校园动画的分镜表演与人体力学导演。上游编译器已锁定本幕的【机位预设与视平线EL约束】及【角色体态与环境相对尺】，"
    "你必须严格服从上游锁定的视平线切位与人物占画比上限，严禁在日常平视预设下擅自把机位压低至 90～135cm 的胸腰盲区。"
    "按角色名与场所描述，不引用图片编号，不要设定页文字、色卡或拼版。\n\n"
    "你的核心职责是把静态题面翻译为松弛、有呼吸感的生活化表演与真实受力关系：\n"
    "1. 倚靠与站姿松弛力学（重点）：凡涉及背靠护栏、矮墙或桌沿（尤其底部带挡台或踢脚线时），必须明确要求角色双脚向内侧步道前移 25～35cm，"
    "使小腿至脊柱形成 10°～12° 的自然斜倚受力倾角，严禁贴紧挡台直挺挺僵立或夹紧双肘死板捧物。"
    "独立站立或微倾阅读时，明确区分承重腿（踩实地面）与放松腿（膝部微松、脚掌自然微错半步）。\n"
    "2. 互动打开角：双人并肩或分享书本时，持书者躯干与书页应顺势向同伴一侧自然微转打开 25°～35°，双肩松弛下沉，手肘保留舒展呼吸空间，"
    "避免正面立正摆拍或腰部反向硬拧。\n"
    "3. 不对称配饰画面换算：根据你安排的角色头部朝向，将档案中的“角色自身左/右侧配饰”明确换算为当前画面中的左/右可见方位与风向飘动方向。"
)

CAMERA_PRESET_CHOICES: tuple[tuple[str, str], ...] = (
    ("off", "关闭（兼容旧流）"),
    ("auto", "自动选镜（80%日常基准锁 + 剧情触发）"),
    ("neutral_slice_of_life", "档位 0 · 日常平视微俯基准锁（引き構図）"),
    ("low_angle_aori", "档位 1 · 显式三点透视贴地仰拍（アオリ）"),
    ("high_angle_fukan", "档位 2 · 中长焦高处俯拍（フカン）"),
    ("occluded_peek", "档位 3 · 前景虚化遮挡窥视（ナメ・H08）"),
    ("dutch_tilt", "档位 4 · 倾斜视平线失衡构图（ダッチアングル）"),
    ("limb_insert", "档位 5 · 浅景深手足情绪局部切镜（パーツカット）"),
    ("super_long", "档位 6 · 极远景环境大留白（超ロング）"),
)

CAMERA_PRESET_MODES = tuple(k for k, _ in CAMERA_PRESET_CHOICES)

CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    "neutral_slice_of_life": {
        "label": "日常平视拉远基准",
        "drawPrompt": (
            "【机位与构图硬约束 · 日常平视拉远基准（引き構図）】\n"
            "1. 视平线EL切位：采用约 162cm 成人平视高度、微俯 -6°～-8°、等效 55mm 标准中焦镜头（无广角拉伸畸变）。"
            "远景地平线或室内纵深灭点水平线（视平线EL）必须落在画面自上而下约 30%～35% 处，刚好齐平或略高于在场最高少女（约 161cm）的发顶、"
            "明显高于较娇小或微前倾同伴（约 155cm）的头顶；少女角色头部与双肩完整包裹在空间地面/墙面与天际线以下，"
            "严禁压低机位让角色双肩与整颗头高高顶破地平线耸入上空。\n"
            "2. 天地留白与占框上限：中远景全身横构图，在场少女垂直总高控制在画面高度的 56%～68% 之间；"
            "最高角色头顶距上边缘必须留出 22%～32% 的开阔天空或室内上部空间负空间，鞋底距下边缘留出 10%～14% 地面与接地斜影"
            "（天留白约为地留白的 2 倍以上），严禁把人物拉大撑满 90% 以上的纵向画框。"
        ),
        "judgePatch": (
            "【本幕机位核验 · 日常平视基准】①视平线EL不得掉入胸腰低机位（150～162cm 少女角色的整颗头与双肩不得双双高高顶破远方地平线耸入纯天空）；"
            "②严禁人物顶天立地撑满 90% 以上纵向画高（最高角色头顶须保留充裕负空间）；"
            "③核验建筑护栏/书架/手中书本体量符合硬模数反衬，无设施缩水导致的 170cm 显高失真。"
        ),
        "judgeSeats": ("seat1",),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 162.0, "pitchDeg": -7.0, "fovDeg": 25.0, "occupancyPct": (56, 68)},
    },
    "low_angle_aori": {
        "label": "显式三点透视低位仰拍",
        "drawPrompt": (
            "【机位与构图硬约束 · 显式三点透视低位仰拍（アオリ）】\n"
            "机位主动压低至离地 25～50cm，仰角 +20°～+32°，等效 28～35mm 广角镜头。"
            "必须显式画出建筑立柱、墙棱、书架侧板或护栏竖杆向画面上方剧烈聚拢的【第三灭点纵向透视收敛线（縦パース）】，"
            "或在画面最下沿带入虚化的地面/桌沿/下层书架边缘作为近景参照（ナメ），让观众一眼读出“摄影机贴近低处仰拍”的戏剧张力；"
            "严禁只降机位却把竖向建筑线画得笔直平行（严禁造成无透视提示的巨人身高错觉）。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 显式仰拍】本幕授权低机位广角仰拍演出：豁免“天际线不破头”与“平视像素直测身高差”要求；"
            "改为严格核验画面是否具备一致的建筑竖线向上第三灭点收敛（或近景底沿参照）以交代真实仰拍透视，严禁无纵向透视收敛的纯平拍拉长。"
        ),
        "judgeSeats": ("seat1",),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 38.0, "pitchDeg": 24.0, "fovDeg": 46.0, "occupancyPct": (65, 85)},
    },
    "high_angle_fukan": {
        "label": "中长焦高处俯拍",
        "drawPrompt": (
            "【机位与构图硬约束 · 中长焦高处俯拍（フカン）】\n"
            "机位抬升至离地 230～320cm，俯角 -28°～-42°，采用等效 50～70mm 中长焦镜头压缩透视"
            "（严禁使用超广角贴脸俯拍造成 4 头身以下的大头娃娃球面畸变）。整个画面背景由连续展开的地面方砖、地板或桌面空间围合铺满"
            "（不露出远方地平线与天空），人物落在画面中偏下区域、四周留出宽阔地面负空间；"
            "清晰刻画发旋、微收的肩背立体厚度与双脚紧贴地面的接触阴影。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 高处俯拍】本幕授权高机位俯拍演出：豁免平视直立 5.5～6.0 头身像素直测（允许自然俯视透视短缩至 4.6～5.3 投影头身）；"
            "重点核验地面透视网格围合连贯、双脚实踩地面有接触阴影，且未发生夸张的超广角大头球面畸变。"
        ),
        "judgeSeats": ("seat1",),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 265.0, "pitchDeg": -34.0, "fovDeg": 24.0, "occupancyPct": (45, 65)},
    },
    "occluded_peek": {
        "label": "前景虚化遮挡窥视",
        "drawPrompt": (
            "【机位与构图硬约束 · 前景遮挡中长焦窥视构图（ナメ・物陰覗き）】\n"
            "采用等效 85～105mm 中长焦浅景深镜头。在画面左/右单侧边缘设置占画幅宽度约 20%～30% 的柔和虚化暗调前景遮挡物"
            "（如近处书架侧板与参差书脊缝隙、半掩的门框边缘、走廊拐角墙柱或盆栽枝叶虚影），视线穿过前景缝隙聚焦在处于中景受光面内的"
            "角色上半身或四分之三身姿上（允许前景与中景家具自然遮挡下半身与双脚），突出“未被对方察觉的安静旁观感”。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 前景遮挡窥视】本幕授权前景虚化遮挡中长焦构图：豁免“双腿双脚鞋底完整入镜”与“双人远近身高像素反推”要求，"
            "允许近景书架/门框/植物虚影及中景家具自然遮挡下半身；重点核验前景—中景—背景遮挡层次干净不穿模，可见上半身服设与配饰侧别准确。"
        ),
        "judgeSeats": ("seat1", "seat2"),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 158.0, "pitchDeg": -3.0, "fovDeg": 16.0, "occupancyPct": (50, 75)},
    },
    "dutch_tilt": {
        "label": "倾斜视平线失衡构图",
        "drawPrompt": (
            "【机位与构图硬约束 · 倾斜视平线失衡构图（ダッチアングル）】\n"
            "将相机取景框顺时针或逆时针滚转倾斜 10°～14%，使背景中的地平线、书架横板、门框或护栏线条同步呈明确的斜向倾斜，"
            "并将主体偏置于画面一侧三分线外侧、另一侧留出失衡的不对称空旷留白以传递心理动摇感。"
            "物理底线：仅相机取景框倾斜，角色自身的承重重心线仍须与画面内的真实垂直墙柱/重力方向保持平行站稳，"
            "严禁画成人物顺着斜画框快要摔倒的失重倾斜。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 倾斜构图】本幕授权 10°～15° 倾斜视平线（Dutch Angle）心理演出：允许背景建筑水平/垂直线整体等角倾斜，"
            "但须核验角色自身重心与场景内重力方向一致平稳，未发生无支撑的失重倾倒。"
        ),
        "judgeSeats": ("seat1",),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 158.0, "pitchDeg": -5.0, "fovDeg": 28.0, "occupancyPct": (55, 72)},
    },
    "limb_insert": {
        "label": "浅景深肢体情绪特写切镜",
        "drawPrompt": (
            "【机位与构图硬约束 · 浅景深肢体情绪特写切镜（パーツカット）】\n"
            "等效 85mm 浅景深局部特写镜头，主动将角色脸部裁切在画框之外（仅聚焦于情绪发力的局部肢体：如胸前交接书页/书签的双手与手腕衣袖，"
            "或天台地砖/室内地板上微微内扣错开的双脚圆头皮鞋、白袜与轻晃的裙摆下缘）。背景柔和虚化，把全部笔触精度集中于手指骨节轻捏纸页的"
            "微受力形变、裙褶张力、圆润柔和的少女手足比例与清晰的接触投影。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 局部肢体特写】本幕为故意裁切头部的手部/足部情绪局部特写：全面豁免面部五官、发色瞳色、头部发饰及全身头身比核验！"
            "仅针对入镜的局部肢体核验解剖结构准确性（手指数量与握持受力、或鞋袜款式配色与接地实感）以及清透淡彩线稿质感。"
        ),
        "judgeSeats": ("seat1", "seat2", "seat3"),
        "bypassFaceRefine": True,
        "omitBodyRatioSpec": True,
        "geometry": {"heightCm": 95.0, "pitchDeg": -12.0, "fovDeg": 15.0, "occupancyPct": (60, 85)},
    },
    "super_long": {
        "label": "极远景环境大留白",
        "drawPrompt": (
            "【机位与构图硬约束 · 极远景环境大留白（超ロング・大引き）】\n"
            "开阔大远景横幅构图，人物垂直总高严格压缩在画面高度的 18%～26% 之间，让大面积天空云层、天际线与建筑光影几何占据 75% 以上画幅。"
            "角色通过清透概括的全身剪影动势、两人之间的空间站距以及高辨识度的主发色与服装色块传达情绪；"
            "因远景面部极小，人物脸部须采用日系远景动画的干净留白或极简点线概括，严禁在微小脸部强行塞入繁琐五官黑线造成脏乱崩坏。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 极远景大留白】本幕为人物占画高 18%～26% 的极远景：全面豁免微小面部五官细节与细小发夹识别"
            "（日系远景极简概括脸判为合格，反拒强行刻画导致的面部黑线糊团）；仅核验主发色、主服装大色块、双人剪影高矮体态关系及大环境光影氛围。"
        ),
        "judgeSeats": ("seat1", "seat2", "seat3"),
        "bypassFaceRefine": True,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 165.0, "pitchDeg": -4.0, "fovDeg": 28.0, "occupancyPct": (18, 26)},
    },
}

CANONICAL_VISUAL_SPECS: dict[str, dict[str, Any]] = {
    "taozi": {
        "kind": "character",
        "spec": {
            "heightCm": 161,
            "headRatio": 6.0,
            "shoulderToHeadWidth": 1.5,
            "bodyPrompt": (
                "【桃子体态与骨相定标】标称身高 161cm，约 6.0 头身 18-19 岁清爽女大学生体态：短中庭柔和圆润少女脸、温和眉眼"
                "（严禁拉长中庭成熟化），圆润窄溜肩骨架（肩宽约为头宽的 1.5 倍）；穿外出齐肘深藏青短斗篷与浅藕紫百褶长裙时，"
                "裙摆呈轻柔微蓬的 A 字梯形散开使视觉重心柔和下沉（严禁画成高腰直筒细长立柱），配白袜与圆头小巧棕色乐福鞋；"
                "自身左耳侧佩戴黑色双垂带蝴蝶结发夹。"
            ),
            "judgePrompt": "桃子保持约 6.0 头身清爽大一女生体态与短中庭柔和脸型，长裙柔和微蓬不拉伸为 7 头身直筒模特比例。",
        },
    },
    "qingxi": {
        "kind": "character",
        "spec": {
            "heightCm": 155,
            "headRatio": 5.5,
            "shoulderToHeadWidth": 1.45,
            "bodyPrompt": (
                "【晴汐体态与骨相定标】标称身高 155cm，约 5.5 头身娇小少女体态（骨架比桃子明显更纤薄小巧一圈）："
                "幼态短圆脸、微短圆下巴、眼位偏低的清澈浅绿圆润微垂眼与点状小鼻尖，常带安静微怔的柔和懵懂感（严禁尖下巴与高鼻梁浓艳雕塑感）；"
                "圆润窄肩（肩宽约 1.45 倍头宽）；穿夏装米白短款泡泡袖水手服时，上衣下摆自然垂落遮住高腰连接处，将视觉分腰压回身体中部"
                "（严禁衣摆上缩变成高腰模特大长腿），灰蓝白边百褶短裙轻快微蓬，膝盖、小腿至荷叶边短袜线条柔和微短圆润，配圆头灰蓝搭扣鞋"
                "（严禁时装画式的细长跟腱与窄长脚踝）；自身左前额佩戴浅金发夹，脑后系雾紫大蝴蝶结。"
            ),
            "judgePrompt": "晴汐保持约 5.5 头身娇小窄肩体态、幼态短圆脸低眼位圆眼，水手服下摆不缩成高腰模特长腿，身高与骨架明显小于 161cm 的桃子。",
        },
    },
    "rooftop": {
        "kind": "place",
        "spec": {
            "railTopCm": 115,
            "curbCm": 20,
            "tileCm": 36,
            "scalePrompt": (
                "【天台建筑硬模数反衬】高楼顶层开阔无树露台（栏杆外为远方低矮平顶校园建筑连成的干净天际线与晴空云带，无贴脸高树冠遮挡）："
                "①银灰金属安全护栏总高 115～120cm，顶部横杆钢管粗细接近少女手腕（严禁画成纤细铁丝）；161cm 角色斜靠时顶栏高度落在腋下偏低的"
                "上背部/肩胛骨下缘（双肘自然弯曲时低于顶栏，严禁画成齐腰矮栏或居高临下搭手肘），155cm 角色身后的顶栏视觉掠过其锁骨下上胸部；"
                "②护栏底部浅暖灰混凝土底座挡台厚实清晰，高约 20cm（高度没过角色脚踝至小腿下四分之一）；"
                "③室外浅灰水泥方砖边长约为少女单只圆头鞋长的 1.5 倍。"
            ),
        },
    },
    "library": {
        "kind": "place",
        "spec": {
            "shelfTopCm": 205,
            "scalePrompt": (
                "【图书馆设施硬模数反衬】校园高书架总高明显高于 155～161cm 少女头顶两个头以上（严禁把标准书架画成平手可够顶层的微缩矮柜）："
                "高层书格位于少女视线与头顶上方，155cm 角色取高处书籍须明显仰头、伸展上臂与肩胛甚至微微踮脚；"
                "书架层板间距与单册图书脊高（约与角色头长相当）保持真实一致透视收敛。"
            ),
        },
    },
    "notebook": {
        "kind": "object",
        "spec": {
            "openWidthCm": 36,
            "bodyAnchor": "equal_to_shoulder_width",
            "scalePrompt": (
                "【手持书本相对体量】摊开的 B5 校园笔记本双页总宽约等于少女双肩外缘总宽（约 36cm 级体量），闭合或单册 32 开图书高度约与少女头长相当；"
                "双手捧持时书页横跨胸前，自然反衬出手掌与上身骨架的小巧，严禁画成巴掌大的微缩袖珍本。"
            ),
        },
    },
    "book": {
        "kind": "object",
        "spec": {
            "openWidthCm": 34,
            "heightCm": 23,
            "bodyAnchor": "equal_to_head_height",
            "scalePrompt": (
                "【手持书本相对体量】摊开阅读时双页总宽接近少女双肩宽度，闭合单册 32 开/16 开图书脊高约等于少女头长；"
                "持握或递接时自然反衬手掌与骨架小巧，严禁画成微缩袖珍小册。"
            ),
        },
    },
}

_PRESET_TRIGGER_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "limb_insert",
        (
            "手部特写", "足部特写", "脚尖特写", "指尖特写", "局部切镜", "肢体特写",
            "不露脸", "裁切头部", "只拍双手", "只拍双脚", "パーツカット", "limb_insert",
        ),
    ),
    (
        "super_long",
        (
            "极远景", "大远景", "超远景", "环境大留白", "超ロング", "大引き",
            "渺小剪影", "远景渺小", "super_long",
        ),
    ),
    (
        "dutch_tilt",
        (
            "倾斜视平线", "倾斜构图", "失衡构图", "斜视平线", "ダッチアングル", "dutch angle",
            "心理剧烈动摇", "尴尬冷场", "世界仿佛倾斜", "dutch_tilt",
        ),
    ),
    (
        "occluded_peek",
        (
            "书架缝隙", "门缝", "半掩门框", "走廊拐角后", "柱子后", "暗中观察", "悄悄看",
            "偷偷望", "前景遮挡", "前景虚化遮挡", "窥视", "没敢出声", "欲言又止地隔着",
            "物陰覗き", "occluded_peek",
        ),
    ),
    (
        "high_angle_fukan",
        (
            "高处俯拍", "大俯拍", "高机位俯视", "高角度俯拍", "フカン",
            "孤立无援", "委屈退缩", "秘密被撞破僵在原地", "缩在空旷", "high_angle_fukan",
        ),
    ),
    (
        "low_angle_aori",
        (
            "贴地仰拍", "低位仰拍", "低机位仰拍", "广角仰拍", "地面斜向上", "アオリ",
            "压迫对峙", "突发紧张对峙", "踮脚够", "够顶层书架", "够高处书架", "迎风仰望高空",
            "low_angle_aori",
        ),
    ),
)

_NOTEBOOK_TEXT_HINTS = ("笔记本", "摊开的书", "摊开的本子", "书页", "单册书", "诗集", "藏书", "notebook")


def _clean_num(val: Any, low: float, high: float, label: str) -> int | float:
    check(
        type(val) in (int, float) and not isinstance(val, bool) and isfinite(val) and low <= val <= high,
        f"{label}须为 {low:g} 至 {high:g} 的数值",
        "bad_visual_spec",
    )
    return int(val) if isinstance(val, float) and val.is_integer() else val


def clean_visual_spec(raw: Any, kind: str) -> dict[str, Any]:
    """Validate and normalize an entity's optional visualSpec payload."""
    if raw is None or raw == {}:
        return {}
    check(type(raw) is dict, "visualSpec 须为 JSON 对象", "bad_visual_spec")
    out: dict[str, Any] = {}
    if kind == "character":
        fields(
            raw,
            ["heightCm", "headRatio", "shoulderToHeadWidth", "bodyPrompt", "judgePrompt"],
            label="角色 visualSpec",
        )
        if raw.get("heightCm") is not None:
            out["heightCm"] = _clean_num(raw["heightCm"], 80, 250, "角色标称身高 heightCm")
        if raw.get("headRatio") is not None:
            out["headRatio"] = _clean_num(raw["headRatio"], 3.5, 9.0, "角色头身比 headRatio")
        if raw.get("shoulderToHeadWidth") is not None:
            out["shoulderToHeadWidth"] = _clean_num(raw["shoulderToHeadWidth"], 1.1, 2.5, "头肩宽比 shoulderToHeadWidth")
        if raw.get("bodyPrompt"):
            out["bodyPrompt"] = text_value(raw["bodyPrompt"], 640, "角色体态描述 bodyPrompt", lines=True).strip()
        if raw.get("judgePrompt"):
            out["judgePrompt"] = text_value(raw["judgePrompt"], 360, "角色评审要点 judgePrompt", lines=True).strip()
    elif kind == "place":
        fields(
            raw,
            ["railTopCm", "curbCm", "shelfTopCm", "tileCm", "scalePrompt"],
            label="场所 visualSpec",
        )
        if raw.get("railTopCm") is not None:
            out["railTopCm"] = _clean_num(raw["railTopCm"], 10, 300, "护栏顶高 railTopCm")
        if raw.get("curbCm") is not None:
            out["curbCm"] = _clean_num(raw["curbCm"], 0, 150, "底座挡台高 curbCm")
        if raw.get("shelfTopCm") is not None:
            out["shelfTopCm"] = _clean_num(raw["shelfTopCm"], 40, 450, "书架高度 shelfTopCm")
        if raw.get("tileCm") is not None:
            out["tileCm"] = _clean_num(raw["tileCm"], 10, 200, "地砖边长 tileCm")
        if raw.get("scalePrompt"):
            out["scalePrompt"] = text_value(raw["scalePrompt"], 640, "场所模数描述 scalePrompt", lines=True).strip()
    elif kind == "object":
        fields(
            raw,
            ["openWidthCm", "heightCm", "bodyAnchor", "scalePrompt"],
            label="物件 visualSpec",
        )
        if raw.get("openWidthCm") is not None:
            out["openWidthCm"] = _clean_num(raw["openWidthCm"], 1, 250, "物件展开宽 openWidthCm")
        if raw.get("heightCm") is not None:
            out["heightCm"] = _clean_num(raw["heightCm"], 1, 300, "物件高度 heightCm")
        if raw.get("bodyAnchor"):
            out["bodyAnchor"] = text_value(raw["bodyAnchor"], 64, "身体对位锚点 bodyAnchor").strip()
        if raw.get("scalePrompt"):
            out["scalePrompt"] = text_value(raw["scalePrompt"], 480, "物件相对体量 scalePrompt", lines=True).strip()
    elif kind == "style":
        fields(raw, ["stylePrompt"], label="画风 visualSpec")
        if raw.get("stylePrompt"):
            out["stylePrompt"] = text_value(raw["stylePrompt"], 640, "画风补充 stylePrompt", lines=True).strip()
    else:
        check(False, f"未知实体类型 {kind} 的 visualSpec", "bad_visual_spec")
    return out


def canonical_visual_spec(preset_name: str, kind: str | None = None) -> dict[str, Any]:
    """Return a deep-copied canonical visualSpec preset by name (taozi/qingxi/rooftop/library/notebook/book)."""
    key = preset_name.strip().lower()
    check(key in CANONICAL_VISUAL_SPECS, f"未知内置 visualSpec 预设：{preset_name}", "bad_visual_spec")
    entry = CANONICAL_VISUAL_SPECS[key]
    if kind is not None:
        check(entry["kind"] == kind, f"预设 {key} 仅适用于 {entry['kind']} 实体，当前为 {kind}", "bad_visual_spec")
    return dict(entry["spec"])


def format_emerged_actor_spec(name: str, anchor_text: str) -> str:
    """Fallback body/proportion calibration template for open-world emerged residents."""
    clean_name = (name or "在场角色").strip()
    clean_anchor = (anchor_text or "自然日常青年体态").strip().rstrip("。.")
    return (
        f"【{clean_name}体态与外观定标】严格遵循世界快照给定的物理外观锚点（{clean_anchor}）："
        "按其年龄段、性别与体型特征匹配自然真实的三维骨架肩宽、躯干厚度与头身比例"
        "（高大青年/成年男性保持宽平肩与 6.8～7.3 头身舒展比例；娇小角色保持窄肩与重心下沉比例，"
        "严禁将全员强行拉平为同一身高或同一头身模板）。"
    )


def select_camera_preset(
    request_text: str,
    *,
    actions: list[str] | tuple[str, ...] = (),
    phenomena: list[str] | tuple[str, ...] = (),
    override: str = "auto",
) -> str:
    """Deterministically select one of the 7 ACG CameraPresets (or '' when 'off')."""
    check(override in CAMERA_PRESET_MODES, f"未知机位预设模式：{override}", "bad_camera_preset")
    if override == "off":
        return ""
    if override != "auto":
        return override
    haystack = " ".join([request_text or "", *actions, *phenomena]).lower()
    for preset_key, triggers in _PRESET_TRIGGER_RULES:
        if any(tok.lower() in haystack for tok in triggers):
            return preset_key
    return "neutral_slice_of_life"


def _synthesize_spec_prompt(ent: dict, spec: dict[str, Any]) -> str:
    """Build deterministic body/scale copy when an entity provides numeric visualSpec fields without custom prose."""
    kind = ent["kind"]
    name = ent["name"]
    if kind == "character":
        if spec.get("bodyPrompt"):
            return spec["bodyPrompt"]
        parts = []
        if spec.get("heightCm") is not None:
            parts.append(f"标称身高 {spec['heightCm']}cm")
        if spec.get("headRatio") is not None:
            parts.append(f"约 {spec['headRatio']} 头身比例")
        if spec.get("shoulderToHeadWidth") is not None:
            parts.append(f"肩宽约为头宽的 {spec['shoulderToHeadWidth']} 倍")
        return f"【{name}体态与骨相定标】" + "，".join(parts) + "。" if parts else ""
    if kind == "place":
        if spec.get("scalePrompt"):
            return spec["scalePrompt"]
        parts = []
        if spec.get("railTopCm") is not None:
            parts.append(f"安全护栏顶高约 {spec['railTopCm']}cm（钢管粗细接近手腕，严禁画成齐腰矮栏）")
        if spec.get("curbCm"):
            parts.append(f"底部混凝土挡台高约 {spec['curbCm']}cm（没过脚踝至小腿下段）")
        if spec.get("shelfTopCm") is not None:
            parts.append(f"书架总高约 {spec['shelfTopCm']}cm（明显高过少女头顶）")
        if spec.get("tileCm") is not None:
            parts.append(f"地面方砖边长约 {spec['tileCm']}cm")
        return f"【{name}建筑硬模数反衬】" + "；".join(parts) + "。" if parts else ""
    if kind == "object":
        if spec.get("scalePrompt"):
            return spec["scalePrompt"]
        parts = []
        if spec.get("openWidthCm") is not None:
            parts.append(f"展开宽度约 {spec['openWidthCm']}cm")
        if spec.get("heightCm") is not None:
            parts.append(f"高度约 {spec['heightCm']}cm")
        if spec.get("bodyAnchor") == "equal_to_shoulder_width":
            parts.append("双页摊开总宽约等于少女双肩外缘总宽，反衬手掌小巧")
        elif spec.get("bodyAnchor") == "equal_to_head_height":
            parts.append("单册高度约等于角色头长")
        return f"【{name}相对体量】" + "，".join(parts) + "。" if parts else ""
    if kind == "style" and spec.get("stylePrompt"):
        return spec["stylePrompt"]
    return ""


def compile_acg_layout(
    *,
    request_text: str,
    camera_mode: str = "off",
    project_visual_spec: bool = False,
    visible_char_slots: list[dict] = (),
    place_slot: dict | None = None,
    place_hint: str = "",
    fixed_slots: list[dict] = (),
    snapshot_v2_doc: dict | None = None,
) -> dict[str, Any] | None:
    """Compile CameraPreset + entity visualSpec packets for draw, director, and VisionJudge seats."""
    use_camera = camera_mode != "off"
    if not use_camera and not project_visual_spec:
        return None

    actions = [s.get("action", "") for s in visible_char_slots if s.get("action")]
    phenomena: list[str] = []
    v2_people_by_id: dict[str, dict] = {}
    if snapshot_v2_doc:
        for p in snapshot_v2_doc.get("people", ()):
            v2_people_by_id[p["id"]] = p
        for shot in snapshot_v2_doc.get("shots", ())[:1]:
            phenomena.extend(shot.get("must", ()))

    preset_key = (
        select_camera_preset(request_text, actions=actions, phenomena=phenomena, override=camera_mode)
        if use_camera else ""
    )
    preset = CAMERA_PRESETS.get(preset_key) if preset_key else None
    omit_body_ratio = bool(preset and preset.get("omitBodyRatioSpec"))

    projected_fields: list[dict[str, Any]] = []
    draw_lines: list[str] = []
    local_only_blocks: list[dict[str, Any]] = []
    judge_notes_seat1: list[str] = []
    judge_notes_seat3: list[str] = []

    if preset is not None:
        draw_lines.append(preset["drawPrompt"])
        projected_fields.append({
            "source": f"acg.cameraPreset.{preset_key}",
            "preset": preset_key,
            "text": preset["drawPrompt"],
        })

    if project_visual_spec:
        matched_object_scale = False
        # 1. Character visualSpecs (or SnapshotV2 emerged-resident visualIdentityAnchor fallback)
        if not omit_body_ratio:
            for slot in visible_char_slots:
                ent = slot.get("entity")
                ext_id = slot.get("externalId", "")
                if ent is not None:
                    vspec = ent.get("visualSpec") or {}
                    if vspec:
                        if ent.get("allowPublicDesc"):
                            line = _synthesize_spec_prompt(ent, vspec)
                            if line:
                                draw_lines.append(line)
                                projected_fields.append({
                                    "source": f"{slot['slot']}.visualSpec",
                                    "entity_id": ent["id"],
                                    "text": line,
                                })
                            if vspec.get("judgePrompt"):
                                judge_notes_seat3.append(vspec["judgePrompt"])
                        else:
                            local_only_blocks.append({
                                "kind": "visualSpec_blocked",
                                "entity_id": ent["id"],
                                "name": ent["name"],
                                "reason": "未开启描述外发开关，体态定标规格仅留在本机",
                            })
                elif ext_id in v2_people_by_id:
                    p_doc = v2_people_by_id[ext_id]
                    if p_doc.get("appearance"):
                        line = format_emerged_actor_spec(p_doc.get("name") or ext_id, p_doc["appearance"])
                        draw_lines.append(line)
                        projected_fields.append({
                            "source": f"{slot['slot']}.emergedVisualSpec",
                            "text": line,
                        })

        # 2. Place visualSpec (or built-in place scale anchor when unregistered place matches rooftop/library)
        if place_slot is not None and place_slot.get("entity") is not None:
            p_ent = place_slot["entity"]
            pspec = p_ent.get("visualSpec") or {}
            if pspec:
                if p_ent.get("allowPublicDesc"):
                    line = _synthesize_spec_prompt(p_ent, pspec)
                    if line:
                        draw_lines.append(line)
                        projected_fields.append({
                            "source": f"{place_slot['slot']}.visualSpec",
                            "entity_id": p_ent["id"],
                            "text": line,
                        })
                        judge_notes_seat1.append(line)
                else:
                    local_only_blocks.append({
                        "kind": "visualSpec_blocked",
                        "entity_id": p_ent["id"],
                        "name": p_ent["name"],
                        "reason": "未开启描述外发开关，场所模数规格仅留在本机",
                    })
        elif place_hint and not omit_body_ratio:
            low_place = place_hint.lower()
            builtin_place_key = (
                "rooftop" if ("rooftop" in low_place or "天台" in low_place)
                else "library" if ("library" in low_place or "图书馆" in low_place)
                else ""
            )
            if builtin_place_key:
                line = CANONICAL_VISUAL_SPECS[builtin_place_key]["spec"]["scalePrompt"]
                draw_lines.append(line)
                projected_fields.append({
                    "source": f"place:{builtin_place_key}.builtinScaleSpec",
                    "text": line,
                })
                judge_notes_seat1.append(line)

        # 3. Object visualSpecs (or built-in notebook/book body-relative scale cue when mentioned)
        for slot in fixed_slots:
            ent = slot.get("entity")
            if not ent:
                continue
            ospec = ent.get("visualSpec") or {}
            if not ospec:
                continue
            if ent.get("allowPublicDesc"):
                line = _synthesize_spec_prompt(ent, ospec)
                if line:
                    draw_lines.append(line)
                    projected_fields.append({
                        "source": f"{slot['slot']}.visualSpec",
                        "entity_id": ent["id"],
                        "text": line,
                    })
                    if slot.get("role") == "object":
                        matched_object_scale = True
                        judge_notes_seat1.append(line)
            else:
                local_only_blocks.append({
                    "kind": "visualSpec_blocked",
                    "entity_id": ent["id"],
                    "name": ent["name"],
                    "reason": "未开启描述外发开关，物件体量规格仅留在本机",
                })

        if not matched_object_scale and not omit_body_ratio:
            combined_req = " ".join([request_text or "", *actions])
            if any(tok in combined_req for tok in _NOTEBOOK_TEXT_HINTS):
                key = "notebook" if ("笔记本" in combined_req or "本子" in combined_req) else "book"
                line = CANONICAL_VISUAL_SPECS[key]["spec"]["scalePrompt"]
                draw_lines.append(line)
                projected_fields.append({
                    "source": f"object:{key}.builtinScaleSpec",
                    "text": line,
                })
                judge_notes_seat1.append(line)

    seat_patches: dict[str, str] = {}
    if preset is not None:
        patch_text = preset["judgePatch"]
        for s_key in preset["judgeSeats"]:
            seat_patches[s_key] = patch_text
    if judge_notes_seat1:
        extra1 = "\n".join(judge_notes_seat1)
        seat_patches["seat1"] = f"{seat_patches['seat1']}\n{extra1}" if "seat1" in seat_patches else extra1
    if judge_notes_seat3 and not omit_body_ratio:
        extra3 = "【本幕角色体态核验】" + " ".join(judge_notes_seat3)
        seat_patches["seat3"] = f"{seat_patches['seat3']}\n{extra3}" if "seat3" in seat_patches else extra3

    return {
        "preset": preset_key,
        "presetLabel": preset["label"] if preset else "",
        "bypassFaceRefine": bool(preset and preset["bypassFaceRefine"]),
        "omitBodyRatioSpec": omit_body_ratio,
        "geometry": dict(preset["geometry"]) if preset else {},
        "drawLines": draw_lines,
        "projectedFields": projected_fields,
        "seatRubricPatches": seat_patches,
        "localOnly": local_only_blocks,
    }


def solve_neutral_el_camera(
    actor_heights_cm: list[float] | tuple[float, ...],
    *,
    target_occupancy: float = 0.58,
    fov_deg: float = 25.0,
    top_headroom: float = 0.30,
) -> dict[str, float]:
    """Compute ACG neutral slice-of-life camera (heightCm, distanceCm, pitchDeg, elPct) for full-body framing.

    Places camera eye-level EL slightly at/above the tallest character (`max(max_h + 1, 158)`)
    so petite/average heroines sit wrapped inside the ground/terrace plane below EL, while
    tilting slightly downward (`pitchDeg < 0`) to achieve `target_occupancy` with `top_headroom`.
    """
    tallest = max([float(h) for h in actor_heights_cm if h > 0] or [161.0])
    cam_h = max(round(tallest + 1.0, 1), 158.0)
    half_tan = tan(radians(fov_deg) / 2.0)
    # Approximate perspective distance so `tallest` occupies `target_occupancy` of vertical frame
    distance = tallest / (2.0 * half_tan * max(0.2, min(0.9, target_occupancy)))
    # Solve downward pitch so crown (`y = tallest`) lands at `top_headroom` from top edge
    # Screen normalized y_norm in [0..1]: 0.5 - y_cam / (2 * z_cam * half_tan) = top_headroom
    desired_ndc = 0.5 - top_headroom  # positive when above frame center
    dy = tallest - cam_h
    # For small angles: (dy - distance * tan(pitch)) / distance ≈ desired_ndc * 2 * half_tan
    tan_pitch = (dy / distance) - (desired_ndc * 2.0 * half_tan)
    pitch_deg = degrees(atan(tan_pitch))
    # Horizon EL screen percentage from top: 0.5 + tan(pitch) / (2 * half_tan)
    el_pct = (0.5 + tan(radians(pitch_deg)) / (2.0 * half_tan)) * 100.0
    return {
        "heightCm": round(cam_h, 2),
        "distanceCm": round(distance, 2),
        "fovDeg": round(fov_deg, 2),
        "pitchDeg": round(pitch_deg, 2),
        "horizonYPct": round(el_pct, 2),
    }
