<div align="center">

# LCA-Atelier · 画室

**面向连续世界与原创角色的模块化节点图（DAG）插画工作台 & 四层光学/资产解耦生图引擎。**

[![License: MIT](https://img.shields.io/badge/License-MIT-0f172a?style=flat-square)](LICENSE)
[![Version: 3.3.0](https://img.shields.io/badge/Edition-v3.3.0%20(p07)-0284c7?style=flat-square)](atelier-edition.json)
[![Engine: Python + NodeTool DAG](https://img.shields.io/badge/Workflow-Python%203.13%20%2B%20NodeTool-4338ca?style=flat-square)](v2-p07/v2/NODETOOL.md)
[![Ecosystem: LCA](https://img.shields.io/badge/Host-Love%2C%20College%20%26%20Agent-d97706?style=flat-square)](https://github.com/3067997259-design/love-college-agent)
[![World: Entelecheia](https://img.shields.io/badge/World%20Kernel-Entelecheia-0f172a?style=flat-square)](https://github.com/3067997259-design/LCA-Entelecheia)

[零密钥快速体验](#零密钥三分钟上手) · [四层解耦提示词架构](#核心突破四层光学与资产解耦架构) · [积木式节点工作流](#积木式-dag-画布与多席盲评受审) · [HTTP 协议与外部接入](#作为独立插画服务接入外部宿主) · [v3.3 操作手册](v2-p07/v2/README.md) · [开源协议](#许可证与第三方组件)

<br />

<img src="v2-p07/v2/guide/start.png" alt="LCA-Atelier 网页节点与场景工作台预览" width="760" />

<p><em>无需改动引擎源码，在本地网页画布中像搭积木一样拼装检索、导演、生图、精修与多席物理评委节点；支持零 API Key 离线几何预演。</em></p>

</div>

---

## 为什么做 LCA-Atelier

在为拥有持续时间的角色与世界绘制插画时，常规单次文生图（Text-to-Image）工作流很容易撞上三类结构性失真：

1. **造型与机位串层**：把「压低视觉分腰防长腿」写死在角色通用描述里，结果模型为了服从文字把原本露脐短款夏装水手服硬生生拉长；换一套冬装又发生跨季串装。
2. **焦点局部正确、全局物理崩坏**：手部特写镜头里模型和单席评委只盯着手指细节，却放过了旁边飘在半空、装订断裂的书页。
3. **镜头越权剧透或篡改设定**：画师节点凭空脑补出未开启的后屋陈设，或把本该处于第一人称画外同行的观察者画成站在画面里的路人。

**LCA-Atelier（画室，当前主干 `v3.3.0 / edition.p07`）** 由 **AfterRain** 独立开发并以 **MIT 协议**开源，是一套完全可脱离宿主单独运行的本地插画工程台：通过**四层提示词与资产绑定解耦**、**七档 ACG 光学镜头几何算式**、**积木式 NodeTool DAG 画布**以及**多席盲评返修闭环**，把连续场景出图变成可审计、可复现、可自由拼装的本地工作流。

---

## 核心突破：四层光学与资产解耦架构

画室将每一次出图的约束严格拆分为生命周期完全正交的四层，彻底消除「改机位毁服设、换衣服改骨相、审手部漏书页」的耦合泥潭（详见 [四层构图与七档机位规范](docs/atelier-v2-acg-layout-presets.md)）：

| 层级 | 是否绑定具体参考图 | 存放与编辑位置 | 核心职责（写什么） | 严禁混入什么 |
| --- | --- | --- | --- | --- |
| **1. 引擎与工作流法则层** | 完全脱钩（跨任何世界、角色与画风通用） | 内置光学算式 + 工作流节点面板（GUI 可覆写） | 七档 ACG 镜头光学几何（视平线 `EL` 算式、头顶/脚底留白比、第三灭点、前景虚化）、通用人体重心与承重腿力学、评委通用物理拓扑红线（防断页/穿模/悬空）及特写裁切豁免协议 | 任何具体角色名、写死的单一身高数字、具体衣服款式 |
| **2. 语义实体固有层** | 绑定角色/场所概念，与穿哪套衣服无关 | 数据库 `SemanticEntity`（CLI / 网页语义库编辑，随世界包导入导出） | 角色跨服装不变的固有体格与骨相（如 `heightCm: 155`、头身比、肩宽比、面部骨相、常驻发色瞳色）；场所真实建筑尺度（护栏 `115 cm`、高书架 `240 cm`） | 某一季特定衣服的剪裁细节（防换装串词） |
| **3. 艺术资产绑定层** | **与具体那张参考立绘强绑定**（命中该图才生效） | 数据库 `AssetBinding`（`assetPrompt` + `judgeNote`，图在词在，图换词换） | 这张参考图本身画了什么、最容易被生图模型拉走样什么（如夏装卡专属「短款衣摆 + 中低腰百褶裙锚定防裙腰上提」、专属发饰侧别、道具装订结构） | 镜头机位指令、其他季节服饰或通用物理法则 |
| **4. 单幕动态演出层** | 单次订单输入 | `SceneInput` / `VisualSnapshotV2` | 这一秒的动作、视线、微表情、时段天光、第一人称隐身观察者约束，以及无既有立绘首秀居民的即时定妆外观锚点 | 篡改第 1 层锁定的光学视平线或第 3 层参考图的固有服设 |

---

## 积木式 DAG 画布与多席盲评受审

画室底层执行器基于锁定的本地 **NodeTool WorkflowRunner** 与 Python 标准库构建。所有工作流都是存储在工作区内的可视化有向无环图（DAG），**无需修改一行 Python 源码**即可在浏览器里增删节点、调整连线、替换生图/多模态评委接口或发布新画法。

```mermaid
flowchart LR
  Snap["单幕输入 (SceneInput / VisualSnapshotV2)"] --> Bind["语义实体检索 & Layer 1-4 组装"]
  Bind --> Draft["起稿 / 构图生图节点"]
  Draft --> Retouch["可选局部精修 / 保护区合成"]
  Retouch --> Judges["三席独立盲评 (物理拓扑 / 角色服设一致性 / 镜头构图)"]
  Judges -->|"命中可修硬伤 & 预算内"| Draft
  Judges -->|"通过或兜底封存"| Gallery["候选画廊 & 人工审图采用回执"]
```

<div align="center">
  <img src="v2-p07/v2/guide/terrace.png" alt="天台护栏与角色身高光学比例对照" width="48%" />
  <img src="v2-p07/v2/guide/vote.png" alt="多席评委独立打分、拒稿原因与只复评模式" width="48%" />
</div>

- **七档标准化 ACG 机位与真实厘米级空间校核**：改变角色的标称身高（例如从 `155 cm` 调到 `165 cm`），正视机位下头顶、脚底与 `115 cm` 天台护栏的交界比例会按算式同步移动。
- **三席评委与「只复评」调参**：支持拆分物理拓扑席、身份服设席与构图光影席；调整评委提示词或权重时支持对已有候选图执行**只复评（Review-Only）**，无需重新花钱调生图接口。
- **首秀居民定妆闭环**：面对世界引擎新涌现、尚无固定立绘的角色，接收结构化外观特征生成首秀候选，经作者拍板后可一键固化回写为新的第 3 层 `AssetBinding` 参考资产。
- **严苛预算与安全护栏**：演示库服务端硬性禁止任何外发请求；日用库默认逐次确认外发、支持单日额度上限与紧急熔断暂停，API 密钥通过 Windows 当前用户 DPAPI 本地加密存储。

---

## 零密钥三分钟上手

当前正式主干位于 [`v2-p07/v2`](v2-p07/v2/README.md)（由根目录 [`atelier-edition.json`](atelier-edition.json) 指向）。服务仅监听本机回环地址 `127.0.0.1`，前端无任何外部 CDN 依赖。

### 1. 恢复或准备本地独立运行库（首次克隆源码时）

仓库不追踪体积庞大的二进制解释器与个人数据目录。首次在 Windows x64 机器克隆后，可按锁文件恢复隔离的 Python 3.13 + Pillow + NodeTool 运行时（不污染系统环境变量 `PATH`）：

```powershell
Set-Location v2-p07\v2
python -I -B -X utf8 .\runtime\restore_python.py --download
& '..\.local\atelier-v2\runtime\python\python.exe' -I -B -X utf8 '.\runtime\nt\restore.py' --install
```

首次恢复需要联网下载锁定的运行时；恢复完成后，演示不需要联网调用模型。已有运行时不必重新安装。NodeTool 执行器校验与恢复步骤详见 [`v2-p07/v2/NODETOOL.md`](v2-p07/v2/NODETOOL.md)。

### 2. 启动零外发演示工作台（无需账号与 API Key）

双击 `v2-p07\v2\Start-Demo.cmd`（默认端口 `19241`，数据隔离在 `data\demo`）：

1. 在浏览器打开启动窗口提示的本机地址，进入 **「场景」** 选 **「天台 · 护栏与身高」**，使用 **「镜头 · 直出构图」** 预演并试跑，直观观察身高参数对护栏遮挡几何的影响。
2. 切换到 **「图书馆 · 够书到接住」** 与 **「镜头 · 三席受审」**，查看多席评委的返修链路、落选诊断与投票揭盲。
3. 体验完毕后双击 `Stop-Demo.cmd` 停止后台守护进程；双击 `Reset-Demo.cmd` 可随时归档并重置全新演示库。

### 3. 启动日用创作工作台

双击 `v2-p07\v2\Start-Atelier.cmd`（默认端口 `19240`，数据位于 `data\atelier-v2`）。在连接设置中填入兼容的生图与多模态评审接口后，即可搭建自定义节点图、导入世界包并发布公开画法。

| 工作台入口 | 启动脚本 | 停止与健康检查 | 默认端口 | 用途说明 |
| --- | --- | --- | --- | --- |
| **演示模式** | `Start-Demo.cmd` | `Stop-Demo.cmd` · `Diagnose-Demo.cmd` | `19241` | 服务端硬禁外发，内置合成色卡与离线几何/评审演练 |
| **日用工作台** | `Start-Atelier.cmd` | `Stop-Atelier.cmd` · `Diagnose.cmd` | `19240` | 真实模型连接、资产库管理、画法发布与外部宿主接单 |
| **模拟调用方** | `Mock-LCA.cmd` | 终端 `Ctrl+C` | `19249` | 独立模拟外部宿主下单、轮询、迟到归档与幂等恢复 |

---

## 作为独立插画服务接入外部宿主

画室通过清晰的本地 HTTP JSON 协议与任何上游世界引擎、视觉小说框架或桌面 Agent 对接（完整报文契约见 [`PROTOCOL.md`](v2-p07/v2/PROTOCOL.md) 与 [`CLIENT.md`](v2-p07/v2/CLIENT.md)）：

- **双协议订单输入**：既兼容轻量级场景描述 `lca.scene/1`，也原生支持承载观察者知情裁减、精确建筑尺度、32 槽分级禁画清单与首秀外观锚点的 `VisualSnapshotV2`。
- **幂等键与断线重连**：所有订单绑定调用方幂等键与目标槽位修订号，支持宿主重启后按原单号对账领回迟到完稿，绝不静默重复扣费。
- **三仓生态现成联调**：既可接收 **[LCA-Entelecheia（隐德来希）](https://github.com/3067997259-design/LCA-Entelecheia)** 导出的观察者快照，也可作为内置按需子系统嵌入 **[Love, College & Agent](https://github.com/3067997259-design/love-college-agent)**。

---

## 文档导航与目录结构

```text
LCA-Atelier/
├── atelier-edition.json      # 当前激活发行版指针（v3.3.0 / edition.p07）
├── v2-p07/v2/                # v3.3 正式画室主干（HTTP 服务、四层组装器、DAG 画布前端、CLI 与测试）
│   ├── atelier2/             # 核心 Python 包（光学布局 acg_layout、图执行、传输、盲评、SQLite 账本）
│   ├── guide/                # 离线操作图文指南与界面截图
│   ├── runtime/              # 锁定的可复现 Python / NodeTool 运行时清单与恢复脚本
│   └── tests/                # 单元、并发幂等、预算竞争、四层提示词解耦与无头浏览器回归测试
├── docs/                     # 架构规范、七档 ACG 光学预设、世界引擎对接需求与历次联调报告
├── src/atelier/              # 一代画室本地像素保护区合成、Krita/ORA 分层往返与几何校验研究工具
└── LICENSE                   # MIT 开源许可证
```

- **v3.3 核心手册**：[上手总览](v2-p07/v2/README.md) · [四张速查操作卡](v2-p07/v2/CARDS.md) · [画布与节点端口](v2-p07/v2/CANVAS.md) · [镜头与场景实操](v2-p07/v2/SCENES.md) · [评审与预算控制](v2-p07/v2/REVIEW.md) · [作者 CLI](v2-p07/v2/CLI.md) · [备份与恢复](v2-p07/v2/BACKUP.md)
- **架构与联调专题**：[四层构图与七档机位规范](docs/atelier-v2-acg-layout-presets.md) · [Persist-07 总结](docs/atelier-v2-p07-summary.md) · [给世界引擎的连续性需求 R1–R7](docs/atelier-v2-world-engine-requirements.md) · [开发路线图](docs/atelier-v2-roadmap.md)
- **一代画室离线像素/Krita 实验档案**：[初代设计](docs/design.md) · [实验协议](docs/protocol.md) · [软件与模型来源](docs/sources.md)

运行 v3.3 单元回归测试（无需联网或真实 API Key，完整 QA 矩阵见 [`TESTING.md`](v2-p07/v2/TESTING.md)）：

```powershell
Set-Location v2-p07\v2
..\.local\atelier-v2\runtime\python\python.exe -B -X utf8 -m unittest discover -s tests -v
```

---

## 许可证与第三方组件

本项目源码以 **[MIT License](LICENSE)** 开源，Copyright (c) 2026 **AfterRain**。

按锁文件在本地恢复的独立运行时组件（CPython PSF-2.0、Pillow MIT-CMU、Node.js 及 NodeTool MIT 依赖包）遵循各自上游许可证，详细清单与哈希锁见 [`v2-p07/v2/THIRD-PARTY.md`](v2-p07/v2/THIRD-PARTY.md) 与 [`v2-p07/v2/NODETOOL.md`](v2-p07/v2/NODETOOL.md)。
