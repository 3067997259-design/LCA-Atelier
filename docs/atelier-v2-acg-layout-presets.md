# Atelier v3.3+ 四层解耦构图定标、七档演出机位与随图锚定规范

本文档记录 `v2-p07/v2/atelier2/acg_layout.py` 及相关节点（`AssetCompose`、`LLM` 导演、`Generate`、`VisionJudge`、`BoundedRepair`、`scenelab_geometry`）的四层解耦设计、零改码积木开关与评委联动规则。

## 1. 背景与核心问题

在天台双人看书与局部手部特写实测中暴露出三类根因：

1. **视平线 `EL` 盲区与满框显高**：`98～130 cm` 平拍导致少女双肩与头部顶破远方地平线，叠加 `95%+` 纵框占比与设施缩水，造成 `170 cm+` 巨人错觉。
2. **实体层与具体立绘服设混写导致改衣与串装**：把“上衣下摆自然垂落遮住高腰连接处”写进实体层后，虽然压低了腿长错觉，却擅自把晴汐夏装原本的**短款微露腰水手服**拉长了，且换装时必然串装。
3. **局部特写评委豁免过宽导致遗漏拓扑破绽**：手部特写只查手部解剖、未设永不豁免的通用物理拓扑红线，导致笔记本左侧出现“书页脱离书脊画飞”却三席高分通过。

为此将提示词与评审规则按是否依赖具体艺术资产彻底拆分为**四层正交结构**，并全部保持为画布节点与数据库的可编辑参数（零改码搭积木）：

| 层级 | 存放与编辑位置 | 核心职责（写什么） | 严禁混入什么 |
| :--- | :--- | :--- | :--- |
| **第 1 层 · 引擎与工作流法则层** | `acg_layout.py` 内置通用算式/机位 + 画布节点面板参数（可关、可覆写） | 动态身高反解视平线 `EL`、7 档镜头光学约束、导演通用受力与画幅锁定、**永不豁免的通用物理拓扑红线（防断页/悬浮/穿模）**、评委机位条件豁免与无头/远景跳过精修短路 | 任何具体角色名、固定写死身高（如 `161cm`）、具体季节服装款式 |
| **第 2 层 · 语义实体固有层** | 数据库 `SemanticEntity.visualSpec`（CLI / 网页语义库编辑，随世界包导出） | 角色跨服装不变的**裸体格与骨相**（`heightCm`、`headRatio`、`shoulderToHeadWidth`、`bodyPrompt`、`judgePrompt`）；场所真实建筑尺度（护栏、书架、地砖）；物件物理尺寸与装订结构 | 某一季特定服装的剪裁、裙摆、鞋袜（否则换装必串装） |
| **第 3 层 · 艺术资产绑定层** | 数据库 `AssetBinding.assetPrompt` / `judgeNote`（绑在具体 `material_id + variant` 上，CLI / 网页编辑） | **图在词在，图换词换**：这张参考图本身画了什么、防走样锚点与专属配饰侧别（如晴汐夏装“保持短款微露腰原剪裁 + 百褶短裙腰位锚定在肚脐下中低腰防高腰长腿”） | 通用镜头机位指令、与本参考图无关的其他季节服饰 |
| **第 4 层 · 单幕动态演出层** | `SceneInput` / `visual-snapshot/2` 单次请求 | 这一秒的动作、情绪、时间光线、第一人称隐身观察者、未登记涌现居民的 `visualIdentityAnchor` | 篡改第 1 层视平线/画幅或第 3 层参考图的固有服装剪裁 |

## 2. 零改码积木开关（保持画布自由拼装）

所有新增能力均以节点面板参数形式暴露，老工作流与自定义非 ACG 流默认不受侵扰：

- **`AssetCompose` 节点**：
  - `cameraPreset`：`off` / `auto` / 0–6 显式档位（`off` 时完全不注入 ACG 机位词）；
  - `topologyGuard`：`auto`（随机位自动开）/ `on`（始终开）/ `off`（关闭，用于超现实/浮空构图）；
  - `projectVisualSpec`（开关）：控制是否投影第 2 层实体固有体格与建筑硬模数；
  - `projectAssetPrompt`（开关）：控制是否投影第 3 层本次命中 `selectedRefs` 的 `assetPrompt` 与 `judgeNote`；
  - `cameraOverride`（可选多行文本框）：留空走内置机位，填字则直接覆盖第 1 层机位说明。
- **`Generate` 节点**：
  - `bypassOnAcgFaceSkip`（默认 `False`，`scene-reviewed-studio` 模板对 `refine_paint` / `fallback_refine` 开启）：命中 `limb_insert` / `super_long` 时在预估期直接标记跳过（不预留外发动作与费用），执行期零成本直传上游底图给下游评委。
- **`VisionJudge` 节点**：
  - `applyAcgPatches`（默认 `True`）：控制是否叠加机位补丁与物理拓扑红线；自定义特殊评委节点可单独关闭。
- **`BoundedRepair` 复审**：
  - `rejudge` 复审席自动接收合并去重后的 `seatRubricPatches["rejudge"]`（包含机位豁免、永不豁免物理拓扑红线、命中参考图 `judgeNote` 与实体体格要点）。

## 3. 七档演出机位状态机（`CameraPreset`）与评委分席路由

在 `auto` 模式下，常规日常幕默认锁定档位 0，并按本幕出场实体的 `heightCm` / `standingHeightCm` 动态调用 `solve_neutral_el_camera()` 计算 `EL`；命中戏剧或受限视角线索时整包切换：

| 档位标识 | 演出定位与触发情境 | 第 1 层核心光学约束 | 评委条件豁免（不豁免画框内物理拓扑红线） |
| :--- | :--- | :--- | :--- |
| `neutral_slice_of_life` | 默认锁（日常交谈、看书、散步、平地递接） | 按在场角色身高动态解算 `EL` 高度与微俯角、`55mm` 中焦；`EL` 落在上起 `30%～35%`；占画高 `56%～68%`，天留白 `≥ 2×` 地留白 | `Seat 1` 严查低机位破头、顶天立地满框及设施缩水 |
| `low_angle_aori` | 突发紧张对峙、下定决心、踮脚够高处书架 | `25～50 cm` 低位、`+20°～+32°`、`28～35mm` 广角；强制建筑竖线向上第 3 灭点收敛或底沿前景参照 | `Seat 1` 豁免天际线不破头与平视身高直测，改查纵向第 3 灭点收敛 |
| `high_angle_fukan` | 孤立无援、委屈退缩、秘密撞破僵住 | `230～320 cm` 高位、`-28°～-42°`、`50～70mm` 中长焦防大头畸变，连续地面网格铺满背景 | `Seat 1` 允许俯视短缩投影头身，查接地阴影与防广角球面畸变 |
| `occluded_peek` | `H08` 隔物暗中观察、偶遇停步、欲言又止 | `85～105mm` 浅景深，单侧 `20%～30%` 虚化前景遮挡，聚焦中景上半身 | `Seat 1 & 2` 豁免双脚完整入镜与远近身高反推，查遮挡层次与上半身配饰 |
| `dutch_tilt` | 心理动摇、尴尬冷场、突发误会失衡 | 取景框滚转倾斜 `10°～14%` + 偏置留白；人物自身承重线须与场景重力方向保持平行 | `Seat 1` 允许背景等角倾斜，严查人物未失重歪倒 |
| `limb_insert` | 手部/足部情绪局部切镜（触发 `bypassFaceRefine`） | `85mm` 浅景深裁切头部于画外，聚焦双手/双脚微受力与道具交互 | `Seat 1/2/3` **仅豁免画框外被裁切的人脸/发饰/全身头身比**；严查入镜手足解剖、入镜袖口（保留第 3 层绑定词）与画框内道具拓扑完整（严禁飞页/断页） |
| `super_long` | 章节余韵、黄昏入夜、静默远景（触发 `bypassFaceRefine`） | 人物占画高 `18%～26%`，环境占 `75%+`；微小脸部概括留白 | `Seat 1/2/3` 仅豁免微小五官与细小发夹，查主服装色块、剪影高矮与大环境结构连通 |

评委分席路由：
- **`Seat 1`（空间与几何）**：第 1 层机位约束 + **永不豁免物理拓扑红线** + 第 2 层场所/物件硬模数；
- **`Seat 2`（服设与配饰一致）**：命中参考图的第 3 层 `judgeNote` + 对应机位豁免；
- **`Seat 3`（体格与综合完整）**：第 2 层实体固有 `judgePrompt`（`limb_insert` 省略）+ **永不豁免物理拓扑红线** + 对应机位豁免。

## 4. 权限门控、CLI 与网页端管理

- **安全门控一致**：第 2 层 `visualSpec` 与第 3 层 `assetPrompt` / `judgeNote` 统一受所属实体 `allowPublicDesc` 外发开关与 `check_live_revocations` 实时撤销门控保护（私有 `notes` 永不外发），并完整进入 `resolutionHash`。
- **CLI 管理**：
  - 实体层：`atelier.cmd entity create|update` 支持 `--visual-preset {taozi,qingxi,rooftop,library,notebook,book}`、`--visual-spec <JSON>`、`--visual-spec-file <path>`；
  - 绑定层：`atelier.cmd binding create|update` 支持 `--asset-preset {taozi_outing,taozi_home,qingxi_summer}`、`--asset-prompt <text>`、`--asset-prompt-file <path>`、`--judge-note <text>`、`--role-label <text>`。
- **网页端（`web/semantic.js`）**：语义资产库的实体编辑框已提供 `visualSpec` JSON 编辑，绑定编辑框已提供 `assetPrompt` 与 `judgeNote` 编辑，无需改源码即可维护全部四层设定。

## 5. 离线几何投影器 `pitch` 扩展

`scenelab_model.py`、`scenelab_geometry.py` 与 `scenelab_compile.py` 支持镜头 `camera.pitch`（度，范围 `[-60, 60]`，省略或为 `0` 时与水平针孔/正投影逐位一致），并在 `camera["horizonPx"]` 输出精确视平线纵坐标，可与 `acg_layout.solve_neutral_el_camera()` 配合做离线比例校验。
