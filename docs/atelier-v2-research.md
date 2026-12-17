# 画室二代　开源项目调查与复用决策

2026-12-16 · 技术调研，供选型使用。二代是方案称呼，尚未发版。可直接阅读[产品与系统设计](atelier-v2-design.md)或[分阶段实施与验收](atelier-v2-roadmap.md)。

## 可以少做哪些工作

**先用现成产品验证创作体验，再决定要写多少。** 最有希望直接当画室工作台的是 NodeTool。最值得借来做 GUI 和 CLI 协同的是 Sim。以这台 Windows 电脑现有条件为准，我的默认落地方案是用 React Flow 做交互，用 Python 管理工作流和运行记录，先把 ComfyUI 当成一个可选绘制节点。先做一次有时间上限的替代测试，允许现成方案胜出。

最值得掌握在画室手里的有三件事。

1. **对外承诺。** 调用方用同一个名字和凭据取得插图，内部可以从一组模型换成一个 Agent。
2. **创作依据。** 当时谁在看、谁入镜、用哪个版本的衣服、缺哪一个角度、哪些图允许交给哪个服务，都要能回答。
3. **实验依据。** 一次审稿能追到真正发出的材料和收到的图。重新审稿可以少花一轮生图费用，改画法可以在相同输入上比，交付失败可以单独恢复。

用三种证据区分成熟度。**源码**表示读过实现、清单或许可证，**文档**表示上游给出了接口或操作说明，**待验**表示需要在目标机器与指定版本上验证。下文没有将文档能力记成本机通过。没有安装这些候选，没有调用模型、提交图片或连接 LCA。项目的主分支、在线文档、桌面发行包和 npm、PyPI 包可能不同。文中许可是对上游文件的识别，正式分发应对选定版本、文件、依赖、模型和素材逐项复核。

## 一　相似产品能走多远

| 候选 | 最接近用户需求的操作 | 直接使用的方式 | 还需要解决的事 |
|---|---|---|---|
| [NodeTool Studio](https://github.com/nodetool-ai/nodetool/releases/tag/v0.8.29) | 多模态节点、角色地点参考、子图、局部运行、接口提交 | 优先试作完整工作台，必要时只接一个已发布的子流程 | 锁定到旧任务的材料、外发前检查、全链路费用、版本与许可 |
| [Sim](https://docs.sim.ai/workflows/code) | 在 UI 或终端改同一张图，比较草稿，发布，用指定旧运行的上游状态试跑草稿 | 现成服务对照，或专门承载复杂 Agent 流程 | 自托管成本、媒体编辑手感、历史状态保留期、社区功能范围 |
| [Flow](https://github.com/galElmalah/flow) | 画布、CLI、SDK、MCP 共享本地创作服务和素材来源 | 读设计或运行独立离线样例，借项目与命令接口 | 节点枚举固定，Windows 未获上游验证，可信本地边界 |
| [Langflow 与 LFX](https://docs.langflow.org/lfx-overview) | 终端建图，回到 GUI 编辑，导出 JSON 独立运行 | 作为规划器或评审器的可换子流程 | LFX 单独运行不保存画室历史，图片比较和权限另做 |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | 精细控制采样、模型、遮罩，封装子图 | 使用已有独立后端和已核准的工作流 | 画室外层要理解非扩散任务、资产版本和审稿，不能只接收采样参数 |
| [影策](https://github.com/ddcat-ai/open-ai-canvas) | 中文无限画布、素材管理、生成任务恢复 | 参考服务端任务设计和选片界面 | 要核对可发布接口、CLI 编辑、导出与离线依赖 |
| [BeatDesign](https://github.com/BeatAPI/BeatDesign) | 素材多版本、固定引用、模板槽位、MCP | 参考项目组织和引用语义 | 项目画布上的连线有组织用途，不能据此推导执行顺序 |
| [Nodaro](https://github.com/nodaroai/app.nodaro.ai) | 多媒体连线、REST、SDK、CLI、MCP | 研究接口分层，若部署再评估客户端 | 核心、客户端、企业目录的条款不同 |
| [Dify](https://docs.dify.ai/en/cli/reference/command-index) | 从 DSL 更新应用，检查、发布、恢复 | 可外接为已发布的服务，单独评估其开源引擎 Graphon | 主产品附加许可与部署依赖，媒体资产需另管 |

### 1. NodeTool 最有希望直接作为工作台

本次核对 [v0.8.29 的工作流接口](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/workflow-api.md#L65-L180)、[CLI](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/cli.md)、[编辑器](https://docs.nodetool.ai/workflow-editor)。它能保存图、检查过期修改、运行指定节点，支持异步作业与部分复用。CLI 能按 ID、JSON 或 TypeScript 执行。这给出了从创作到后台执行的真实起点。是否能在 CLI 不擦除编辑信息的前提下替换一组节点，仍应拿实际文件做一次往返。

三个容易误判的地方决定它适不适合长期用。

- [参考资料](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/entities.md#L63-L86)已有角色、场景、画风、道具。未选择时按提示中出现的名字匹配，特定空提示会带入全部。桃子与晴汐同时出现在请求中，却只有晴汐需要作为画面主体。需要由画室先确定参考图清单。
- [局部重跑](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/workflow-api.md#L155-L178)可能取编辑器里选中的生成结果，缺省时取最近结果。要测试能否传入历史运行固定的三张图，并取得实际用到的摘要。不能靠“编辑器看起来还是那三张图”通过。
- [Mini Apps 的发布](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/mini-apps.md#L98-L108)会冻结应用及其图，支持回退。文档把程序调用另指向工作流 API。正式验证必须证明后台调用也能绑定指定快照，防止 GUI 下次保存后影响线上请求。

[整体许可为 AGPL-3.0](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/LICENSE.txt)。[便携执行包](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/packages/workflow-runner/package.json)在该标签内却标为 MIT、版本 0.8.21，依赖若干内部包。它支持注入注册表、存储、缓存和密钥解析器，[执行路径对照](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/docs/execution-lifecycle.md)说明便携入口没有完整的 Python 桥接、节点包安装和会话清理策略。选这个包要再查实际发布包及依赖，不能把桌面版能力或单包许可外推到全部代码。

**胜出条件**是只需外接画室的资产、调用和记录服务就能通过[阶段 0 验收](atelier-v2-roadmap.md#p0)。若每个付费节点都能绕过画室的出站检查，或必须长期维护一份编辑器分叉才可锁定旧产物，保留它作为可选工具。

### 2. Sim 直接回答“终端和画布怎么一起改”

[源码设计](https://github.com/simstudioai/sim/blob/2b8b77aeed91f0a74e39fad7da066fedc96cdea9/packages/workflow-code/DESIGN.md#L10-L88)把可执行部分投影为简短源文件，布局和某些未知字段留在原始图中。写回时结合旧图恢复。[CLI 清单](https://github.com/simstudioai/sim/blob/2b8b77aeed91f0a74e39fad7da066fedc96cdea9/packages/sim-cli/README.md)给出了取出、离线检查、状态、差异、预演、应用的完整操作。单拿源文件跨机器搬迁要另查布局和外部资源是否齐全。

[程序调用](https://docs.sim.ai/workflows/deployment/api)使用激活的快照，合适权限可点名旧版。[运行接口](https://docs.sim.ai/api-reference/workflows/executeWorkflowV2)仅在草稿模式可以用同一工作流的具体旧运行作上游来源，并从指定块起跑。不能同时要求运行旧部署版。状态过期会失败。重复的 `X-Run-Id` 返回 409，不自动重放原结果，查询返回 404 也不足以证明未执行。尤其要小心两种预演。保存前检查和执行时的 dry 模式作用不同，后者仍可真实调用模型。画室将单独定义零模型调用的 `plan`。

[根许可](https://github.com/simstudioai/sim/blob/2b8b77aeed91f0a74e39fad7da066fedc96cdea9/LICENSE)为 Apache-2.0，[企业目录](https://github.com/simstudioai/sim/blob/2b8b77aeed91f0a74e39fad7da066fedc96cdea9/apps/sim/ee/LICENSE)另列条款。[编译包](https://github.com/simstudioai/sim/blob/2b8b77aeed91f0a74e39fad7da066fedc96cdea9/packages/workflow-code/package.json)设为 private 并引用 workspace 包。[自托管方案](https://docs.sim.ai/platform/self-hosting/docker)涉及多个服务和 PostgreSQL。若接受常驻服务，Sim 的整套后台值得试。当前先借它的编辑语义。

### 3. Flow 的规模和交互特别接近个人画室

[说明与限制](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/README.md#L17-L86)明确说 Windows 还没验证，另有不用账号和权重的本地色彩图样例。[序列化](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/shared/flow-file.mjs)把格式名、版本和图放在一起。[项目接口](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/docs/agents.md)将生成和最终选用分开。[提交实现](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/server/run-service.mjs#L19-L108)将请求标识、作用域与内容摘要关联，可用于设计幂等提交。

关键差异在[节点枚举与连线表](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/shared/graph.mjs#L106-L166)。该快照列出 13 种节点，端口集中在文字、图像与视频，节点上限 150。想让使用者安装新评审器、场景约束检查器和可替换的子流程，需要改造这层。它的[许可是 MIT](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/LICENSE)。优先借鉴小而完整的本地体验，暂不把它的文件格式定为画室标准。

### 4. 两个创作项目已经写下的教训

- [BeatDesign 的数据关系](https://github.com/BeatAPI/BeatDesign/blob/174e652451a3533c20462acb7380008428670ff6/docs/ARCHITECTURE.md#L19-L27)把布局关系和生成来源分存。[项目组织](https://github.com/BeatAPI/BeatDesign/blob/174e652451a3533c20462acb7380008428670ff6/docs/PROJECT_ORGANIZATION.md#L18-L35)说明引用固定具体版本，模板缺必要材料时停止。取自 Apache-2.0 项目的开发快照，不能假定二进制版已经包含。画室应允许把新参照图拖近旧稿做比较，只有明确接线才算输入，只有执行回执才能证明实际使用。
- [影策的恢复策略](https://github.com/ddcat-ai/open-ai-canvas/blob/1d30d601eecaa2645fd9bdd430836d72417353e6/docs/content/docs/backend/task-runtime-stability.mdx#L53-L60)先保存上游交付信息，再下载、存储和登记。画室可以吸收这一设计。下载出错仅续取已有结果，不能触发第二次作画。该项目[根仓库标注 MIT](https://github.com/ddcat-ai/open-ai-canvas)。

### 5. 另外三条直接复用的路径

**规划和审图可外包给现成子流程。** [Langflow 的 LFX MCP](https://docs.langflow.org/lfx-mcp)能让命令行 Agent 通过 REST 创建可见于 GUI 的图。它有[显式版本](https://docs.langflow.org/concepts-flows)和[上游冻结](https://docs.langflow.org/concepts-components)，[LFX](https://docs.langflow.org/lfx-overview)可独立执行和提供 HTTP 服务。[MIT 源码](https://github.com/langflow-ai/langflow/blob/b9ba7fa3c00f41809ed0ba8e012e84b2f302e741/LICENSE)下的 [LFX 清单](https://github.com/langflow-ai/langflow/blob/b9ba7fa3c00f41809ed0ba8e012e84b2f302e741/src/lfx/pyproject.toml)标 1.14.1。适合有明确输入输出的规划、分类、评审。独立执行时仍由画室持久化结果。

**已有用户可直接调用发布好的应用。** [Dify 命令索引](https://docs.dify.ai/en/cli/reference/command-index)包括发布前检查、版本和恢复，恢复先进入草稿。[主产品许可](https://github.com/langgenius/dify/blob/9a55d4eb93cb57f06b158515acae509e031e7f59/LICENSE)写有多租户和前端标识附加条款。独立 Graphon 项目另看下面的许可。

**源码可见的产品分开处理。** [Nodaro 许可](https://github.com/nodaroai/app.nodaro.ai/blob/f67f0bc166e537eb07e10a3f2ee85208bd9eabd9/LICENSE)把客户端、共享包、CLI 的 Apache-2.0 与核心的 Sustainable Use、企业目录分开，提示词包还有 FSL-1.1-Apache-2.0 条款。[n8n 许可](https://github.com/n8n-io/n8n/blob/master/LICENSE.md)也对不同部分采用不同条款，可借鉴其[从历史运行载入数据](https://docs.n8n.io/workflows/executions/all-executions/)的体验。两者都没有列入默认随包分发清单。

## 二　直接拿来用的零件

下表中的“采用”表示推荐在自有工作台路线安装上游包或透过正式接口使用。当前没有变更依赖。若阶段 0 选用整套产品，跳过它已覆盖的行。

| 环节 | 选择及证据 | 画室承担的部分 |
|---|---|---|
| 交互画布 | **采用** [React Flow / @xyflow/react，MIT](https://github.com/xyflow/xyflow/blob/a50bf035631cc993177a5d93745363433bba71ab/LICENSE)。[自定义节点](https://reactflow.dev/learn/customization/custom-nodes)、[视图保存](https://reactflow.dev/examples/interaction/save-and-restore)、[分组](https://reactflow.dev/learn/layouting/sub-flows) | 端口语义、选片、类型诊断、撤销命令、组合为真正可执行的子图。父子相对定位只解决布局。[Pro 示例](https://reactflow.dev/examples/interaction/undo-redo)单独看许可 |
| 表单较重的画布备选 | [FlowGram，MIT](https://github.com/bytedance/flowgram.ai/tree/6b7c2ee0c457ea951b95777a67d316f0fdfb127f)，自带表单、变量、自由布局和[读写](https://flowgram.ai/en/guide/free-layout/load.html) | 若大多数工作变成跨字段变量绑定再测。其[运行时说明](https://flowgram.ai/en/guide/runtime/introduction.html)写明处于早期、面向 Node.js 和自由布局，需单独评估 |
| 图定义及接口 | **采用** [Pydantic v2 的 JSON Schema](https://pydantic.dev/docs/validation/latest/concepts/json_schema/) 和 [FastAPI 的 OpenAPI](https://fastapi.tiangolo.com/features/)，CLI 可用 [Typer](https://typer.tiangolo.com/) | 在 Python 中定义类型，生成前端和 CLI 提示用的规范。图约束、编辑命令和错误归因由画室维护 |
| 本地执行 | **先采用** [Python 3.13 graphlib](https://docs.python.org/3.13/library/graphlib.html) 的拓扑检查与就绪节点选择。进程间只传结构数据和制品引用 | 任务领取、超时、恢复、未知提交、预算、人工暂停、扇出汇合都需显式实现。复杂度过高时转入下节对照 |
| 资产与产物 | **采用** SQLite + 只追加的本机文件，先用精确索引和 FTS5，沿用 Pillow、NumPy、OpenCV、ORA | 角色身份、时态、授权、二字人名、版本、固定引用、图片归档以及备份恢复 |
| 本地绘制 | **采用** 已有 ComfyUI 的[独立请求接口](https://docs.comfy.org/development/comfyui-server/comms_routes)。后续比对 MIT 的 [Python SDK](https://github.com/Comfy-Org/comfy-python-sdk) 和 [API v2 本机代理](https://github.com/Comfy-Org/comfy-api-proxy) | 先支持已核准模板与输入槽位，固定后端、模型、控制和节点版本。经典接口与 v2 分开探测 |
| 托管模型 | **按需采用** 供应商 SDK 或 [HTTPX](https://www.python-httpx.org/advanced/timeouts/)，现成网关可选 [LiteLLM](https://docs.litellm.ai/docs/image_generation) | 统一收据和能力声明，保留供应商独有字段。逐项核对[路由及回退](https://docs.litellm.ai/docs/routing)和[企业目录许可](https://github.com/BerriAI/litellm/blob/main/LICENSE)。首版不用再常驻一个网关 |

选择 React Flow 有直接的同类证据。[NodeTool](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/web/package.json#L51)、[Flow](https://github.com/galElmalah/flow/blob/679dc7b614195c29314514314e20b281c403b6b1/package.json#L49)、[BeatDesign](https://github.com/BeatAPI/BeatDesign/blob/174e652451a3533c20462acb7380008428670ff6/package.json#L60)的前端清单都有这个包。三者在同样的画布库上实现了不同的领域行为。我们也应让画室图文件独立于某个组件库。

### 执行器选型的分界

| 备选 | 可省掉的工作 | 何时值得接入，何时先搁置 |
|---|---|---|
| [Graphon 0.10.0](https://pypi.org/project/graphon/0.10.0/) · [Apache-2.0](https://github.com/langgenius/graphon/blob/16e129c4cf2a1e9a4a34297c139344947b46696a/LICENSE) | [嵌入式执行、节点工厂、并发、事件、暂停恢复](https://github.com/langgenius/graphon/blob/16e129c4cf2a1e9a4a34297c139344947b46696a/ARCHITECTURE.md) | 最值得对照的 Python 通用引擎。宿主仍负责持久化、外部副作用和改图分支。[依赖](https://github.com/langgenius/graphon/blob/16e129c4cf2a1e9a4a34297c139344947b46696a/pyproject.toml)包含 pandas、transformers、unstructured，先量隔离安装成本 |
| [DBOS Python](https://docs.dbos.dev/python/reference/configuration) · [MIT](https://github.com/dbos-inc/dbos-transact-py/blob/main/LICENSE) | 进程内持久步骤、队列与[从步骤创建分支](https://docs.dbos.dev/python/tutorials/workflow-management) | 若主要成本是崩溃恢复就试。保持原运行，禁用破坏历史的回退。按位置恢复仍需处理改图后的依赖失效，[未记下结果的步骤](https://docs.dbos.dev/architecture)可能再次执行 |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/use-graph-api) · [MIT](https://github.com/langchain-ai/langgraph/blob/main/LICENSE) | Agent 多步决策、条件、人工中断与检查点 | 作为复杂 Agent 内部实现。[回放](https://docs.langchain.com/oss/python/langgraph/use-time-travel)会重做检查点之后的模型和接口调用，历史看图必须从本地档案读 |
| [Haystack](https://docs.haystack.deepset.ai/docs/pipelines) + [Hayhooks](https://github.com/deepset-ai/hayhooks) | 类型端口、[子图](https://docs.haystack.deepset.ai/docs/supercomponents)、YAML、检索、服务 | 若检索规划变复杂，可作为一个子流程。[持久执行](https://deepset-ai.github.io/hayhooks/features/durable-execution/)引入 Redis 或 Valkey，先不作为桌面前置 |
| [Prefect](https://www.prefect.io/docs/v3/concepts/caching) / [Temporal](https://docs.temporal.io/develop/python/failure-detection) | 前者可承载离线批量评测，后者适合跨机持久工作 | 有多机器、长队列再评估。Prefect 缓存需配置持久化和跨运行条件，Temporal 的 Activity 也需幂等处理 |
| [Apache Hamilton](https://hamilton.apache.org/concepts/caching/) | [节点逻辑及依赖版本的缓存思路](https://hamilton.apache.org/reference/caching/caching-logic/) | 借鉴内容寻址与依赖失效。画室另含模型、技能、工具包、实际参考图与许可，不能只哈希入口函数 |

**执行器只能有一个调度权威。** 若采用 Graphon，由它决定哪些节点就绪，画室负责把就绪事件变成可记账的尝试并持久化。若采用原生方案，画室在每次恢复时从节点记录重建就绪集合。不能两个引擎同时做重试。任何一条路线都要过断电、请求已发送、结果未落盘的故障测试。

### 两个本机会踩到的细节

1. 本轮只读检查得到核心 Python 3.13.14、自带 SQLite 3.50.4、FTS5 已启用。SQLite [trigram 说明](https://www.sqlite.org/fts5.html#the_trigram_tokenizer)指出短于三个 Unicode 字符的全文查询不命中。“桃子”“晴汐”首先走标准名与别名索引，模糊搜索是补充。
2. [SQLite WAL 官方说明第 11 节](https://www.sqlite.org/wal.html#the_wal_reset_bug)列出特定并发写入与 checkpoint 下的罕见问题，3.50.4 在所述范围内。新工作台先由服务单写、使用默认回滚日志。确需 WAL 时验证带修复的引擎，例如 3.50.7 回移版或 3.51.3 及以后。旧实验未发现因此损坏的证据，当前不动其依赖。运行中备份使用[在线备份接口](https://www.sqlite.org/backup.html)配合同一时点的制品清单。

### 保留本地绘图接口的理由

[ComfyUI 普通保存和 API 格式](https://docs.comfy.org/development/api-development/workflow-api-format)承载的信息不同。应同时保留可编辑工作流、提交图、实际参数、模型与节点清单。可以把内部的[子图](https://docs.comfy.org/interface/features/subgraph)作为画室的一块积木，双击进入专用工具。官方 [v2 代理批处理说明](https://github.com/Comfy-Org/comfy-api-proxy/blob/f2594e9b29da0eb4582ddb37c96111a417e49fad/docs/batch-workloads.md#L12-L44)区分了代理状态与后端记录，持久化需要主动配置。画室要自行收回原图，不能永久依赖队列历史。

[ComfyUI 主项目](https://github.com/Comfy-Org/ComfyUI)标 GPL-3.0。首选连接用户已有独立进程，发布清单另核对后端、代理、模型、节点及权重。是否打包、如何履行许可需要结合实际发行方式判断。现有 [MOSS](../tools/moss-lock.json) 与[控制权重](../tools/control-lock.json)清单继续作为来源记录。

## 三　选型结论的有效范围

建议的顺序为 **先试完整产品，再用最小调度方案与一个嵌入执行器做对照**。完整产品优先验证 NodeTool 的媒体操作、Sim 的编辑和发布。若都无法满足目标环境，独立工作台以最小调度为基准，只挑一个能明显减负的执行器对照，避免为了调研实现多套系统。

对新项目的更新频率、Windows 性能、导入损耗、无网络表现、媒体输出保留、企业版功能分界均不凭宣传判断。上述源码链接尽量固定到标签或提交，实施时记录实际安装包、版本、哈希、运行参数、实测记录和归属声明。涉及第三方许可的结论仅供技术筛选，所用包和依赖按实际发布物核对。
