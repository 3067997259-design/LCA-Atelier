# Atelier 画室 · v2.6.0

双击 [Start-Atelier.cmd](Start-Atelier.cmd) 启动本地画室（目录 `D:\LCA-Atelier\v2-m26\v2`，首选端口 `19040`，与旧版本 `v2-m24` / `v2-m25` 工作区完全隔离）。

完整三张离线零外发上手卡片见 [CARDS.md](CARDS.md) 或双击打开 [Quickstart.html](Quickstart.html)。

## 核心能力（v2.6.0）

1. **语义资产库与确定性选图（M2.6）**
   - 顶栏 **「资产库」** 管理角色、场所、物件、画风四类一等实体，支持世界与分支隔离的外部 ID 映射、多套服装/视角精确版本绑定（`候选 / 采用 / 默认 / 停用`）、改名不串历史身份，以及永不外发的本机私有备注。
   - 节点图可组合 `SceneInput → IdentityResolve → AssetRetrieve → AssetCompose → [ScenePreview | 可选 LLM → Generate(上游动态参考图)] → Output`，本机零外发预览解析决策与排除原因。
   - 外发工作流发布前必须完成同修订成功试跑，并核对 **「试跑本场 vs 发布允许范围清单」**（不可变允许清单 + 逐单原子快照 + 发送前实时撤权复核）。
2. **公开场景契约与独立模拟 LCA（M3.0 RC1）**
   - 公开回环接口 `GET /v1/capabilities`、`POST /v1/renders`、`POST /v1/renders/lookup`（只读找原单）、`GET /v1/renders/{id}` 与 `/image`（严格 ≤3200px / ≤16 MiB 交付）。
   - 支持严格校验的 `lca.scene/1` 与旧版 `legacy` 兼容，带 `workspace_id / release / epoch / mode` 入口防错位保护。
   - 双击 [Mock-LCA.cmd](Mock-LCA.cmd) 启动独立零内部依赖模拟调用方（默认端口 `19049`），默认拦截 `external` 模式，验证非阻塞异步提交、进程重启队列恢复与迟到归档保护。
3. **显式网络代理与安全阀**
   - 新建服务商默认 **「直连」**，绝不隐式继承系统环境变量；需要代理时点击 **「一键读取系统代理」** 显式回填。
   - 支持直接手填任意新模型 ID 与自定义画幅/4K 档位，修改自动同步给上游文字模型。
4. **既有图盲评与实验对照（M2.7）**
   - 顶栏 **「盲评」** 支持基于已交付原图建立去元数据、乱序、双席隔离、先投票后揭盲的零重画盲评（E1）；命令行同时支持 A/B/C 同题对照（E2）、受控多候选批排（E3）与独立授权的多模态视觉评委节点（E4）。

## 常用命令

- `.\Start-Atelier.cmd` / `.\Stop-Atelier.cmd` / `.\Diagnose.cmd`：启停与自检本机画室。
- `.\Mock-LCA.cmd`：启动独立模拟 LCA 控制台（默认 `http://127.0.0.1:19049`）。
- `.\Render.cmd --capabilities --json` / `--lookup --key <键> --body-stdin --json`：独立调用端命令行。
- `.\atelier.cmd entity list` / `binding list` / `scene resolve` / `blind list` / `flow list`：作者全功能命令行。
