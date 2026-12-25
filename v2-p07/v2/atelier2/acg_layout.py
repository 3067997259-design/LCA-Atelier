"""Four-layer deterministic ACG layout grammar, CameraPreset state machine, and visualSpec/assetPrompt compiler.

Layer 1 (Engine & Workflow Rules — character/outfit-agnostic):
  - 7-preset optical CameraPreset state machine with dynamic height-driven EL solver
  - Universal physical topology & continuity redline (never exempted by any preset unless toggled off)
  - Universal biomechanical Director system copy (aspect-ratio & asset-cut fidelity guards)
Layer 2 (Semantic Entity Invariants — SemanticEntity.visualSpec):
  - Outfit-independent body proportions / bone structure and architectural place/object hard scales
Layer 3 (Art Asset Binding Spec — AssetBinding.assetPrompt / judgeNote):
  - Reference-image-bound clothing cuts, anti-drift anchors & per-outfit accessory cues ("图在词在，图换词换")
Layer 4 (Single-Shot Dynamic Performance — SceneInput / VisualSnapshotV2):
  - Moment-specific actions, mood, lighting, first-person invisible observer, emerged-resident anchors
"""
from __future__ import annotations

from math import atan, degrees, isfinite, radians, tan
from typing import Any

from .common import check, fields, text_value

DIRECTOR_SYSTEM_COPY = (
    "你是日系校园动画的分镜表演与人体力学导演。上游编译器已按四层结构锁定本幕的【机位预设与视平线EL约束】、"
    "【实体固有体格与建筑相对尺】及【本次命中参考图的造型锚定】。"
    "你必须严格服从上游锁定的视平线切位与人物占画比上限，严禁在日常平视预设下擅自把机位压低至 90～135cm 的胸腰盲区，"
    "严禁擅自更改上游既定的画幅横竖比例，严禁为调节视觉比例而篡改命中参考图的固有服装剪裁（例如擅自拉长短款上衣或改变裙长）。"
    "按角色名与场所描述，不引用图片编号，不要设定页文字、色卡或拼版。\n\n"
    "你的核心职责是把静态题面翻译为松弛、有呼吸感的生活化表演与真实受力关系：\n"
    "1. 倚靠与站姿松弛力学（重点）：凡涉及背靠护栏、矮墙或桌沿（尤其底部带挡台或踢脚线时），必须明确要求角色双脚向内侧步道前移 25～35cm，"
    "使小腿至脊柱形成 10°～12° 的自然斜倚受力倾角，严禁贴紧挡台直挺挺僵立或夹紧双肘死板捧物。"
    "独立站立或微倾阅读时，明确区分承重腿（踩实地面）与放松腿（膝部微松、脚掌自然微错半步）。\n"
    "2. 互动打开角：双人并肩或分享书本时，持书者躯干与书页应顺势向同伴一侧自然微转打开 25°～35°，双肩松弛下沉，手肘保留舒展呼吸空间，"
    "避免正面立正摆拍或腰部反向硬拧。\n"
    "3. 道具拓扑与不对称配饰换算：涉及书本、笔记本持握或翻页时，明确纸页连续装订于中央书脊并自然贴合，不产生脱离书脊的悬空飞页或断页；"
    "根据角色头部朝向，将命中参考图中的“角色自身左/右侧配饰”明确换算为当前画面中的左/右可见方位与风向飘动方向。"
)

UNIVERSAL_TOPOLOGY_REDLINE_DRAW = (
    "【第1层 · 通用物理拓扑与连通铁律】书本与笔记本所有纸页须连续装订于中央书脊并顺应重力贴合，"
    "严禁断页、脱离装订脊的悬空飞页、凭空多出悬浮纸角或双层错位书脊；"
    "所有手持物、器皿、衣物与建筑护栏须满足真实接触、重力承托与前后遮挡顺序，严禁非重力漂浮、穿模断裂或栏杆内外倒置。"
)

UNIVERSAL_TOPOLOGY_REDLINE_JUDGE = (
    "【永不豁免 · 通用物理拓扑红线】无论本幕采用何种机位或局部裁切，凡画框内出现的道具、书本与环境必须物理拓扑完整："
    "严禁书页脱离装订脊悬空飘飞、断页、错位双书脊、手持物悬浮、肢体/衣物与家具护栏穿模或栏杆内外倒置。"
    "若画框内出现上述拓扑破绽须明确扣分或判 fail，绝不得因局部特写/远景豁免而放过。"
)

TOPOLOGY_GUARD_CHOICES: tuple[tuple[str, str], ...] = (
    ("auto", "随摄影机位自动开启"),
    ("on", "始终开启"),
    ("off", "关闭（超现实/自由构图）"),
)

TOPOLOGY_GUARD_MODES = tuple(k for k, _ in TOPOLOGY_GUARD_CHOICES)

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
            "【第1层 · 构图与机位建议（非像素卡尺硬门槛）· 日常平视拉远基准（引き構図）】\n"
            "1. 视平线EL倾向：采用成人平视微俯标准中焦镜头（等效 55mm，无广角拉伸畸变）。"
            "远景地平线或室内纵深灭点水平线（视平线EL）宜保持在画面偏上区域，接近或略高于在场最高角色的发顶、"
            "避免压低至胸腰盲区造成室外双肩与整颗头高高顶破远方地平线的显高巨人错觉。\n"
            "2. 留白与全身入镜倾向：中远景全身构图，人物垂直总高宜落在画面高度的约 60%～76%（室外开阔景可更拉远，室内走廊景可略靠近以兼顾环境层次）；"
            "头顶保留充裕天空或室内上部空间，鞋底保留完整接地与投影，严禁把人物拉大撑满 92% 以上顶天立地或裁切头脚。"
        ),
        "judgePatch": (
            "【本幕机位核验 · 日常平视基准】本幕提示词中的占框与留白百分比仅作画师构图倾向参考（归 optional），"
            "严禁拿像素卡尺因占画高 70%～85% 或室内书架透视线略低于发顶而判 required: fail 或一票否决！"
            "仅在出现以下明显硬伤时才扣重分或拒稿：①人物撑满 92% 以上纵向画高导致严重压迫或裁切头脚；"
            "②室外/开阔场景明显低机位仰拍使角色整颗头与双肩高高顶破远方地平线且引发 170cm+ 成人巨人错觉；"
            "③建筑护栏/书架/手持书本严重缩水导致比例失真。只要头脚完整、环境尺度明显高于人物、体态自然协调，机位即判合格。"
        ),
        "judgeSeats": ("seat1",),
        "bypassFaceRefine": False,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 162.0, "pitchDeg": -7.0, "fovDeg": 25.0, "occupancyPct": (60, 76)},
    },
    "low_angle_aori": {
        "label": "显式三点透视低位仰拍",
        "drawPrompt": (
            "【第1层 · 机位与构图硬约束 · 显式三点透视低位仰拍（アオリ）】\n"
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
            "【第1层 · 机位与构图硬约束 · 中长焦高处俯拍（フカン）】\n"
            "机位抬升至离地 230～320cm，俯角 -28°～-42°，采用等效 50～70mm 中长焦镜头压缩透视"
            "（严禁使用超广角贴脸俯拍造成 4 头身以下的大头球面畸变）。整个画面背景由连续展开的地面方砖、地板或桌面空间围合铺满"
            "（不露出远方地平线与天空），人物落在画面中偏下区域、四周留出宽阔地面负空间；"
            "清晰刻画发旋、微收的肩背立体厚度与双脚紧贴地面的接触阴影。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 高处俯拍】本幕授权高机位俯拍演出：豁免平视直立头身像素直测（允许自然俯视透视短缩投影头身）；"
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
            "【第1层 · 机位与构图硬约束 · 前景遮挡中长焦窥视构图（ナメ・物陰覗き）】\n"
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
            "【第1层 · 机位与构图硬约束 · 倾斜视平线失衡构图（ダッチアングル）】\n"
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
            "【第1层 · 机位与构图硬约束 · 浅景深肢体情绪特写切镜（パーツカット）】\n"
            "等效 85mm 浅景深局部特写镜头，主动将角色脸部裁切在画框之外（仅聚焦于情绪发力的局部肢体：如胸前交接书页/书签的双手与手腕衣袖，"
            "或地砖/室内地板上微微错开的双脚鞋袜与裙摆下缘）。背景柔和虚化，把全部笔触精度集中于手指骨节轻捏纸页的"
            "微受力形变、入镜衣袖质感、手持道具的物理装订完整性与清晰的接触投影。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 局部肢体特写】本幕为故意裁切头部的手部/足部情绪局部特写：仅豁免画框外被裁切的面部五官、发色瞳色、头部发饰及全身头身比核验！"
            "画框内入镜的局部肢体解剖（手指数量与握持受力、或鞋袜款式与接地实感）、入镜衣袖服设及手持道具的物理结构完整性均须严格核验。"
        ),
        "judgeSeats": ("seat1", "seat2", "seat3"),
        "bypassFaceRefine": True,
        "omitBodyRatioSpec": True,
        "geometry": {"heightCm": 95.0, "pitchDeg": -12.0, "fovDeg": 15.0, "occupancyPct": (60, 85)},
    },
    "super_long": {
        "label": "极远景环境大留白",
        "drawPrompt": (
            "【第1层 · 机位与构图硬约束 · 极远景环境大留白（超ロング・大引き）】\n"
            "开阔大远景横幅构图，人物垂直总高严格压缩在画面高度的 18%～26% 之间，让大面积天空云层、天际线与建筑光影几何占据 75% 以上画幅。"
            "角色通过清透概括的全身剪影动势、站距以及高辨识度的主发色与服装色块传达情绪；"
            "因远景面部极小，人物脸部须采用日系远景动画的干净留白或极简点线概括，严禁在微小脸部强行塞入繁琐五官黑线造成脏乱崩坏。"
        ),
        "judgePatch": (
            "【本幕机位豁免 · 极远景大留白】本幕为人物占画高 18%～26% 的极远景：仅豁免微小面部五官细节与细小发夹识别"
            "（日系远景极简概括脸判为合格，反拒强行刻画导致的面部黑线糊团）；仍须核验主发色、主服装大色块、剪影高矮体态关系与大环境结构连通。"
        ),
        "judgeSeats": ("seat1", "seat2", "seat3"),
        "bypassFaceRefine": True,
        "omitBodyRatioSpec": False,
        "geometry": {"heightCm": 165.0, "pitchDeg": -4.0, "fovDeg": 28.0, "occupancyPct": (18, 26)},
    },
}

# Layer 2 seed presets (CLI / asset-pack initialization helpers only — strictly outfit-independent!)
CANONICAL_VISUAL_SPECS: dict[str, dict[str, Any]] = {
    "taozi": {
        "kind": "character",
        "spec": {
            "heightCm": 161,
            "headRatio": 6.0,
            "shoulderToHeadWidth": 1.5,
            "bodyPrompt": (
                "标称身高 161cm，约 6.0 头身 18-19 岁清爽女大学生体态：短中庭柔和圆润少女脸、温和眉眼"
                "（严禁拉长中庭成熟化），圆润窄溜肩骨架（肩宽约为头宽的 1.5 倍），自然匀称的躯干与四肢厚度"
                "（严禁拉伸为 7 头身纤瘦直筒模特比例）；浅蜜桃粉内扣短鲍伯发、暖琥珀棕瞳。"
            ),
            "judgePrompt": (
                "桃子保持清爽大一女生体态、短中庭柔和脸型与窄溜肩比例（直立约 5.5～6.2 头身，"
                "允许低头、斜倚、蓬松短发或外衣轮廓造成的正常视觉投影微缩，仅拦截明显成人化 7 头身模特拉伸或严重比例失调）。"
            ),
        },
    },
    "qingxi": {
        "kind": "character",
        "spec": {
            "heightCm": 155,
            "headRatio": 5.5,
            "shoulderToHeadWidth": 1.45,
            "bodyPrompt": (
                "标称身高 155cm，约 5.5 头身娇小少女体态（骨架比 161cm 同伴明显更纤薄小巧一圈）："
                "幼态短圆脸、微短圆下巴、眼位偏低的清澈浅绿圆润微垂眼与点状小鼻尖，常带安静微怔的柔和神态"
                "（严禁尖下巴与高鼻梁成熟雕塑感）；圆润窄肩（肩宽约 1.45 倍头宽），膝盖、小腿至脚踝线条柔和微短圆润"
                "（严禁时装画式的细长跟腱、窄长脚踝或夸张大长腿比例）；浅奶茶金长发。"
            ),
            "judgePrompt": (
                "晴汐保持娇小窄肩少女体态、幼态短圆脸低眼位圆眼与柔和微短小腿比例（直立约 5.2～5.8 头身，"
                "允许低头、前倾造成的正常视觉投影微缩，仅拦截成人化高腰大长腿拉伸或严重失调），体格明显小于桃子。"
            ),
        },
    },
    "rooftop": {
        "kind": "place",
        "spec": {
            "railTopCm": 115,
            "curbCm": 20,
            "tileCm": 36,
            "scalePrompt": (
                "高楼顶层开阔无树露台（栏杆外为远方低矮平顶校园建筑连成的干净天际线与晴空云带，无贴脸高树冠遮挡）："
                "①银灰金属安全护栏总高 115～120cm，顶部横杆钢管粗细接近手腕（严禁画成纤细铁丝或齐腰矮栏）；"
                "②护栏底部浅暖灰混凝土底座挡台厚实清晰，高约 20cm（没过脚踝至小腿下四分之一）；"
                "③室外浅灰水泥方砖边长约 36cm（约为单只圆头鞋长的 1.5 倍）。"
            ),
        },
    },
    "library": {
        "kind": "place",
        "spec": {
            "shelfTopCm": 235,
            "scalePrompt": (
                "校园木质高书架总高约 225～245cm（明显高出站立人物头顶两个头以上，严禁压缩成平手可够顶层的矮柜）："
                "高层书格位于视线与头顶上方，层板间距约 30～35cm，单册图书脊高约 23～27cm 并保持一致透视收敛。"
            ),
        },
    },
    "notebook": {
        "kind": "object",
        "spec": {
            "openWidthCm": 36,
            "bodyAnchor": "equal_to_shoulder_width",
            "scalePrompt": (
                "摊开的 B5 校园笔记本双页总宽约 36cm（接近少女双肩外缘总宽），纸页在中央装订脊连续装订、"
                "具有真实厚度与柔和微弧，自然反衬手掌小巧，严禁画成巴掌大的微缩袖珍本或断页飞页。"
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
                "摊开阅读时双页总宽接近双肩宽度，闭合单册 32 开/16 开图书脊高约 23～27cm（接近角色头长），"
                "书页连续装订于中央书脊，严禁画成微缩袖珍小册或悬空断页。"
            ),
        },
    },
}

# Layer 3 seed presets (CLI / asset-pack initialization helpers only — bound per reference image!)
CANONICAL_ASSET_PROMPTS: dict[str, dict[str, str]] = {
    "taozi_outing": {
        "assetPrompt": (
            "外出造型：齐肘深藏青短斗篷配白色翻领内搭衬衫（手腕露洁净白衬衫袖口），"
            "浅藕紫百褶长裙呈轻柔微蓬的 A 字梯形散开使视觉重心柔和下沉（严禁画成直筒紧身立柱），"
            "配白袜与圆头小巧棕色乐福鞋；角色自身左耳侧佩戴黑色双垂带蝴蝶结发夹。"
        ),
        "judgeNote": "核验桃子外出装为深藏青齐肘短斗篷 + 浅藕紫微蓬百褶长裙 + 白袜棕色乐福鞋，且自身左耳侧黑色双垂带蝴蝶结方位准确。",
    },
    "taozi_home": {
        "assetPrompt": (
            "居家造型：柔和鹅黄色针织开衫配浅色内搭与居家休闲长裙，肩线放松垂坠；"
            "角色自身左耳侧佩戴黑色双垂带蝴蝶结发夹。"
        ),
        "judgeNote": "核验桃子居家装为鹅黄针织开衫与居家裙装，不串入外出深藏青斗篷，左耳黑色蝴蝶结方位准确。",
    },
    "qingxi_summer": {
        "assetPrompt": (
            "夏装造型：严格保留米白短款微露腰泡泡袖水手服原剪裁（灰蓝水手领与细白滚边，严禁擅自拉长上衣下摆遮盖腰部）；"
            "灰蓝白边百褶短裙轻快微蓬，裙腰明确锚定在肚脐下方自然中低腰/胯上位置"
            "（通过中低腰裙位控制视觉比例，严禁将短裙腰线拉高至肋下形成高腰模特长腿）；"
            "配荷叶边短袜与圆头灰蓝搭扣鞋；角色自身左前额佩戴浅金发夹，脑后系雾紫大蝴蝶结。"
        ),
        "judgeNote": (
            "核验晴汐夏装严格保持短款微露腰泡泡袖水手服原剪裁（未被擅自拉长成遮腰长上衣），"
            "且灰蓝百褶短裙腰位锚定在肚脐下中低腰未拉高成模特长腿；确认自身左前额浅金发夹与脑后雾紫大蝴蝶结方位。"
        ),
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

_GENERIC_PROP_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("笔记本", "摊开的本子", "notebook"),
        "【通用物件尺度】摊开的 B5 笔记本双页总宽约 36cm（接近普通学生双肩外缘宽度），纸页连续装订于中央书脊，严禁画成微缩袖珍本或断页飞页。",
    ),
    (
        ("摊开的书", "书页", "单册书", "诗集", "藏书"),
        "【通用物件尺度】单册 32 开/16 开纸质图书脊高约 23～27cm（接近角色头长），双页连续装订于中央书脊，严禁画成微缩袖珍本或断页飞页。",
    ),
)


def _clean_num(val: Any, low: float, high: float, label: str) -> int | float:
    check(
        type(val) in (int, float) and not isinstance(val, bool) and isfinite(val) and low <= val <= high,
        f"{label}须为 {low:g} 至 {high:g} 的数值",
        "bad_visual_spec",
    )
    return int(val) if isinstance(val, float) and val.is_integer() else val


def clean_visual_spec(raw: Any, kind: str) -> dict[str, Any]:
    """Validate and normalize an entity's optional Layer-2 visualSpec payload."""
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
            out["bodyPrompt"] = text_value(raw["bodyPrompt"], 640, "角色固有体格描述 bodyPrompt", lines=True).strip()
        if raw.get("judgePrompt"):
            out["judgePrompt"] = text_value(raw["judgePrompt"], 360, "角色固有体格评审要点 judgePrompt", lines=True).strip()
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


def clean_asset_prompt(raw: Any) -> str:
    """Validate an optional Layer-3 reference-bound assetPrompt."""
    if raw is None:
        return ""
    return text_value(raw, 480, "参考图造型锚定词 assetPrompt", empty=True, lines=True).strip()


def clean_judge_note(raw: Any) -> str:
    """Validate an optional Layer-3 reference-bound judgeNote."""
    if raw is None:
        return ""
    return text_value(raw, 240, "参考图评委防走样要点 judgeNote", empty=True, lines=True).strip()


def canonical_visual_spec(preset_name: str, kind: str | None = None) -> dict[str, Any]:
    """Return a deep-copied Layer-2 seed visualSpec preset by name (CLI / seed helper)."""
    key = preset_name.strip().lower()
    check(key in CANONICAL_VISUAL_SPECS, f"未知内置 visualSpec 预设：{preset_name}", "bad_visual_spec")
    entry = CANONICAL_VISUAL_SPECS[key]
    if kind is not None:
        check(entry["kind"] == kind, f"预设 {key} 仅适用于 {entry['kind']} 实体，当前为 {kind}", "bad_visual_spec")
    return dict(entry["spec"])


def canonical_asset_prompt(preset_name: str) -> dict[str, str]:
    """Return a deep-copied Layer-3 seed assetPrompt/judgeNote preset by name (CLI / seed helper)."""
    key = preset_name.strip().lower()
    check(key in CANONICAL_ASSET_PROMPTS, f"未知内置造型绑定预设：{preset_name}", "bad_visual_spec")
    return dict(CANONICAL_ASSET_PROMPTS[key])


def format_emerged_actor_spec(name: str, anchor_text: str) -> str:
    """Fallback Layer-4/2 proportion calibration template for unregistered open-world emerged residents."""
    clean_name = (name or "在场角色").strip()
    clean_anchor = (anchor_text or "自然日常青年体态").strip().rstrip("。.")
    return (
        f"【第2层 · {clean_name}即时外观与体格定标】严格遵循世界快照给定的物理外观锚点（{clean_anchor}）："
        "按其年龄段、性别与体型特征匹配自然真实的三维骨架肩宽、躯干厚度与头身比例"
        "（高大青年/成年角色保持舒展肩宽与对应头身；娇小角色保持窄肩与重心下沉比例，"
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
    """Build deterministic Layer-2 body/scale copy from an entity's visualSpec."""
    kind = ent["kind"]
    name = ent["name"]
    if kind == "character":
        if spec.get("bodyPrompt"):
            body = spec["bodyPrompt"].strip()
            return body if body.startswith("【") else f"【第2层 · {name}固有体格与骨相】{body}"
        parts = []
        if spec.get("heightCm") is not None:
            parts.append(f"标称身高 {spec['heightCm']}cm")
        if spec.get("headRatio") is not None:
            parts.append(f"约 {spec['headRatio']} 头身比例")
        if spec.get("shoulderToHeadWidth") is not None:
            parts.append(f"肩宽约为头宽的 {spec['shoulderToHeadWidth']} 倍")
        return f"【第2层 · {name}固有体格与骨相】" + "，".join(parts) + "。" if parts else ""
    if kind == "place":
        if spec.get("scalePrompt"):
            sc = spec["scalePrompt"].strip()
            return sc if sc.startswith("【") else f"【第2层 · {name}空间与建筑硬模数】{sc}"
        parts = []
        if spec.get("railTopCm") is not None:
            parts.append(f"安全护栏顶高约 {spec['railTopCm']}cm（钢管粗细接近手腕，严禁画成齐腰矮栏）")
        if spec.get("curbCm"):
            parts.append(f"底部混凝土挡台高约 {spec['curbCm']}cm（没过脚踝至小腿下段）")
        if spec.get("shelfTopCm") is not None:
            parts.append(f"书架总高约 {spec['shelfTopCm']}cm（明显高过站立人物头顶）")
        if spec.get("tileCm") is not None:
            parts.append(f"地面方砖边长约 {spec['tileCm']}cm")
        return f"【第2层 · {name}空间与建筑硬模数】" + "；".join(parts) + "。" if parts else ""
    if kind == "object":
        if spec.get("scalePrompt"):
            sc = spec["scalePrompt"].strip()
            return sc if sc.startswith("【") else f"【第2层 · {name}物件相对体量】{sc}"
        parts = []
        if spec.get("openWidthCm") is not None:
            parts.append(f"展开宽度约 {spec['openWidthCm']}cm")
        if spec.get("heightCm") is not None:
            parts.append(f"高度约 {spec['heightCm']}cm")
        if spec.get("bodyAnchor") == "equal_to_shoulder_width":
            parts.append("双页摊开总宽约等于双肩外缘总宽，反衬手掌小巧")
        elif spec.get("bodyAnchor") == "equal_to_head_height":
            parts.append("单册高度约等于角色头长")
        return f"【第2层 · {name}物件相对体量】" + "，".join(parts) + "。" if parts else ""
    if kind == "style" and spec.get("stylePrompt"):
        st = spec["stylePrompt"].strip()
        return st if st.startswith("【") else f"【第2层 · {name}画风定标】{st}"
    return ""


def _render_neutral_camera_prompt(heights_cm: list[float]) -> tuple[str, dict[str, Any]]:
    """Dynamically compute Layer-1 neutral slice-of-life EL camera copy from active actor heights."""
    base_geom = dict(CAMERA_PRESETS["neutral_slice_of_life"]["geometry"])
    if not heights_cm:
        return CAMERA_PRESETS["neutral_slice_of_life"]["drawPrompt"], base_geom
    solved = solve_neutral_el_camera(heights_cm, target_occupancy=0.60, fov_deg=25.0, top_headroom=0.30)
    tallest = max(heights_cm)
    shortest = min(heights_cm)
    cam_h = solved["heightCm"]
    pitch_deg = solved["pitchDeg"]
    el_pct = solved["horizonYPct"]
    height_clause = (
        f"略高于在场最高角色（{tallest:g}cm）的发顶、明显高于较矮同伴（{shortest:g}cm）的头顶"
        if len(heights_cm) >= 2 and tallest - shortest >= 2.0
        else f"齐平或略高于在场角色（{tallest:g}cm）的发顶"
    )
    prompt = (
        "【第1层 · 构图与机位建议（非像素卡尺硬门槛）· 日常平视拉远基准（引き構図）】\n"
        f"1. 视平线EL倾向：按本幕在场角色标称身高参考约 {cam_h:g}cm 平视机位、微俯 {pitch_deg:g}°、等效 55mm 标准中焦镜头（无广角拉伸畸变）。"
        f"远景地平线或室内纵深灭点水平线（视平线EL）宜落在画面偏上约 {el_pct:.0f}% 附近，{height_clause}；"
        "室外场景中尽量让人物头部与双肩保持在远方天际线附近或以下，避免压低机位造成巨人显高错觉。\n"
        "2. 留白与全身入镜倾向：中远景全身构图，人物垂直总高宜落在画面高度的约 60%～76%（室外开阔景可更拉远，室内走廊景可略靠近以兼顾环境层次）；"
        "头顶保留充裕天空或室内上部空间，鞋底完整接地并留出地面投影，严禁把人物拉大撑满 92% 以上顶天立地或裁切头脚。"
    )
    geom = {
        "heightCm": solved["heightCm"],
        "distanceCm": solved["distanceCm"],
        "pitchDeg": solved["pitchDeg"],
        "fovDeg": solved["fovDeg"],
        "horizonYPct": solved["horizonYPct"],
        "occupancyPct": (60, 76),
    }
    return prompt, geom


def _dedup_join(items: list[str], sep: str = "\n") -> str:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        s = (raw or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return sep.join(out)


def compile_acg_layout(
    *,
    request_text: str,
    camera_mode: str = "off",
    project_visual_spec: bool = False,
    project_asset_prompt: bool = False,
    topology_guard: str = "auto",
    camera_override: str = "",
    visible_char_slots: list[dict] = (),
    place_slot: dict | None = None,
    place_hint: str = "",
    fixed_slots: list[dict] = (),
    selected_refs: list[dict] = (),
    entities_by_id: dict[str, dict] | None = None,
    snapshot_v2_doc: dict | None = None,
) -> dict[str, Any] | None:
    """Compile four-layer CameraPreset + Entity visualSpec + Binding assetPrompt packets for draw & VisionJudge."""
    check(topology_guard in TOPOLOGY_GUARD_MODES, f"未知物理拓扑红线模式：{topology_guard}", "bad_camera_preset")
    override_text = (camera_override or "").strip()
    use_camera = camera_mode != "off" or bool(override_text)
    topology_enabled = topology_guard == "on" or (topology_guard == "auto" and use_camera)
    if not use_camera and not project_visual_spec and not project_asset_prompt and not topology_enabled:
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
        if camera_mode != "off" else ""
    )
    preset = CAMERA_PRESETS.get(preset_key) if preset_key else None
    omit_body_ratio = bool(preset and preset.get("omitBodyRatioSpec"))

    # Collect active cast heights (from Layer-2 entity visualSpec or SnapshotV2 emerged residents)
    active_heights: list[float] = []
    for slot in visible_char_slots:
        ent = slot.get("entity")
        ext_id = slot.get("externalId", "")
        if ent is not None:
            vspec = ent.get("visualSpec") or {}
            if ent.get("allowPublicDesc") and vspec.get("heightCm"):
                active_heights.append(float(vspec["heightCm"]))
        elif ext_id in v2_people_by_id:
            p_rec = v2_people_by_id[ext_id]
            h_raw = p_rec.get("height") if p_rec.get("height") is not None else p_rec.get("standingHeightCm")
            if isinstance(h_raw, (int, float)) and h_raw > 0:
                active_heights.append(float(h_raw))

    projected_fields: list[dict[str, Any]] = []
    draw_lines: list[str] = []
    local_only_blocks: list[dict[str, Any]] = []
    judge_notes_seat1: list[str] = []
    judge_notes_seat2: list[str] = []
    judge_notes_seat3: list[str] = []
    effective_geometry: dict[str, Any] = dict(preset["geometry"]) if preset else {}

    # --- Layer 1: Engine & Workflow Optical + Topology Rules ---
    if override_text:
        cam_line = override_text if override_text.startswith("【") else f"【第1层 · 自定义机位约束】\n{override_text}"
        draw_lines.append(cam_line)
        projected_fields.append({
            "source": "acg.cameraOverride",
            "preset": preset_key or "custom",
            "text": cam_line,
        })
    elif preset is not None:
        if preset_key == "neutral_slice_of_life":
            cam_draw, effective_geometry = _render_neutral_camera_prompt(active_heights)
        else:
            cam_draw = preset["drawPrompt"]
        draw_lines.append(cam_draw)
        projected_fields.append({
            "source": f"acg.cameraPreset.{preset_key}",
            "preset": preset_key,
            "text": cam_draw,
        })

    if topology_enabled:
        draw_lines.append(UNIVERSAL_TOPOLOGY_REDLINE_DRAW)
        projected_fields.append({
            "source": "acg.topologyGuard",
            "text": UNIVERSAL_TOPOLOGY_REDLINE_DRAW,
        })

    # --- Layer 2: Semantic Entity Invariants (Outfit-independent body & place/object scale) ---
    if project_visual_spec:
        matched_object_scale = False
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
                                "reason": "未开启描述外发开关，实体体格定标仅留在本机",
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
            for hints, generic_line in _GENERIC_PROP_HINTS:
                if any(tok in combined_req for tok in hints):
                    draw_lines.append(generic_line)
                    projected_fields.append({
                        "source": "object.genericPropScale",
                        "text": generic_line,
                    })
                    judge_notes_seat1.append(generic_line)
                    break

    # --- Layer 3: Art Asset Binding Prompts (Active strictly for refs hit in selected_refs!) ---
    if project_asset_prompt and selected_refs:
        ent_lookup = dict(entities_by_id or {})
        for slot in [*visible_char_slots, *([place_slot] if place_slot else []), *fixed_slots]:
            if slot and slot.get("entity"):
                ent_lookup[slot["entity"]["id"]] = slot["entity"]

        seen_asset_prompts: set[tuple[str, str]] = set()
        seen_blocked_entities: set[str] = set()
        for ref in selected_refs:
            a_prompt = (ref.get("assetPrompt") or "").strip()
            j_note = (ref.get("judgeNote") or "").strip()
            if not a_prompt and not j_note:
                continue
            eid = ref.get("entity_id", "")
            ent = ent_lookup.get(eid)
            if ent is not None and not ent.get("allowPublicDesc"):
                if eid not in seen_blocked_entities:
                    seen_blocked_entities.add(eid)
                    local_only_blocks.append({
                        "kind": "assetPrompt_blocked",
                        "entity_id": eid,
                        "name": ent.get("name") or ref.get("entity_name", eid),
                        "reason": "未开启实体描述外发开关，命中参考图的造型锚定词仅留在本机",
                    })
                continue
            ent_name = ref.get("entity_name") or (ent["name"] if ent else eid)
            tag = ref.get("variant") or ref.get("purpose") or "参考图"
            if a_prompt:
                dedup_key = (eid, a_prompt)
                if dedup_key not in seen_asset_prompts:
                    seen_asset_prompts.add(dedup_key)
                    if omit_body_ratio:
                        line = f"【第3层 · {ent_name}({tag})入镜局部造型锚定】仅按入镜局部保留对应袖口、衣缘与道具结构：{a_prompt}"
                    else:
                        line = f"【第3层 · {ent_name}({tag})参考图造型锚定】{a_prompt}"
                    draw_lines.append(line)
                    projected_fields.append({
                        "source": f"{ref.get('slot', 'ref')}.binding:{ref.get('binding_id', '')}.assetPrompt",
                        "entity_id": eid,
                        "binding_id": ref.get("binding_id", ""),
                        "text": line,
                    })
            if j_note:
                judge_notes_seat2.append(f"{ent_name}({tag})：{j_note}")
                projected_fields.append({
                    "source": f"{ref.get('slot', 'ref')}.binding:{ref.get('binding_id', '')}.judgeNote",
                    "entity_id": eid,
                    "binding_id": ref.get("binding_id", ""),
                    "text": j_note,
                })

    # --- Assemble per-seat VisionJudge & Rejudge patches ---
    seat1_parts: list[str] = []
    seat2_parts: list[str] = []
    seat3_parts: list[str] = []
    if preset is not None:
        patch_text = preset["judgePatch"]
        if "seat1" in preset["judgeSeats"]:
            seat1_parts.append(patch_text)
        if "seat2" in preset["judgeSeats"]:
            seat2_parts.append(patch_text)
        if "seat3" in preset["judgeSeats"]:
            seat3_parts.append(patch_text)
    if topology_enabled:
        seat1_parts.append(UNIVERSAL_TOPOLOGY_REDLINE_JUDGE)
        seat3_parts.append(UNIVERSAL_TOPOLOGY_REDLINE_JUDGE)
    if judge_notes_seat1:
        seat1_parts.extend(judge_notes_seat1)
    if judge_notes_seat2:
        seat2_parts.append("【本幕参考图服设与防走样核验】" + "；".join(judge_notes_seat2))
    if judge_notes_seat3 and not omit_body_ratio:
        seat3_parts.append("【本幕角色固有体格核验】" + " ".join(judge_notes_seat3))

    seat_patches: dict[str, str] = {}
    if seat1_parts:
        seat_patches["seat1"] = _dedup_join(seat1_parts)
    if seat2_parts:
        seat_patches["seat2"] = _dedup_join(seat2_parts)
    if seat3_parts:
        seat_patches["seat3"] = _dedup_join(seat3_parts)
    rejudge_text = _dedup_join([*seat1_parts, *seat2_parts, *seat3_parts])
    if rejudge_text:
        seat_patches["rejudge"] = rejudge_text

    return {
        "preset": preset_key,
        "presetLabel": preset["label"] if preset else ("自定义机位" if override_text else ""),
        "topologyGuard": topology_enabled,
        "bypassFaceRefine": bool(preset and preset["bypassFaceRefine"]),
        "omitBodyRatioSpec": omit_body_ratio,
        "geometry": effective_geometry,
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
    """Compute ACG neutral slice-of-life camera (heightCm, distanceCm, pitchDeg, horizonYPct) for full-body framing.

    Places camera eye-level EL slightly at/above the tallest character (`max(max_h + 1, 158)`)
    so characters sit wrapped inside the ground/terrace plane below EL, while
    tilting slightly downward (`pitchDeg < 0`) to achieve `target_occupancy` with `top_headroom`.
    """
    tallest = max([float(h) for h in actor_heights_cm if h > 0] or [161.0])
    cam_h = max(round(tallest + 1.0, 1), 158.0)
    half_tan = tan(radians(fov_deg) / 2.0)
    distance = tallest / (2.0 * half_tan * max(0.2, min(0.9, target_occupancy)))
    desired_ndc = 0.5 - top_headroom
    dy = tallest - cam_h
    tan_pitch = (dy / distance) - (desired_ndc * 2.0 * half_tan)
    pitch_deg = degrees(atan(tan_pitch))
    el_pct = (0.5 + tan(radians(pitch_deg)) / (2.0 * half_tan)) * 100.0
    return {
        "heightCm": round(cam_h, 2),
        "distanceCm": round(distance, 2),
        "fovDeg": round(fov_deg, 2),
        "pitchDeg": round(pitch_deg, 2),
        "horizonYPct": round(el_pct, 2),
    }
