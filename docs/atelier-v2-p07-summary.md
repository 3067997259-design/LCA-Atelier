# Atelier v3.3.0（`v2-p07` / `edition.p07`）阶段收口说明

2026-12-21 · 对应分支 `codex/atelier-v33-mainline` · 根级版本发现清单 [atelier-edition.json](../atelier-edition.json)

## 1. 主干入口约定

- `v2-p07/` 原地纳管为 Atelier 3.3.0 正式主干（保留其内部 `v2-p07/.local` 私有 Python 运行时、`edition.p07` 标识与冻结证据路径）。
- 根目录新增 `atelier-edition.json`（`lca.atelier.edition/1`），供 LCA 宿主在选择仓库根目录时自动定位 `v2-p07/v2/render.py` 与默认端口（日用 `19240`、演示 `19241`、Mock `19249`），避免误连旧 `18740 / 19140` 目录。
- 后续版本直接在 `v2-p07/` 原地通过 Git 分支演进，不再每轮复制新的 `v2-xxx/` 平行源码目录。

## 2. Persist-07 离线与回环验收摘要

完整回执位于 `runs/20261220T080119Z-atelier-v2-p07-ba4820e5/`（`.gitignore` 忽略，不入 Git）：

- 35 行核对表：**34 行在离线/隔离回环范围内通过，1 行部分通过（`G4`）**。
- `G4` 部分通过原因：2026-12-20 17:33–18:55 环境中断后，开工时记录的旧监听 `[18740, 18840, 18940, 18950]` 消失，中断期间旧服务连续性无法证明。
- W1 离线包 `v2-p07/v2/world-kit/`（`w1-kit/1`）manifest 共 23 文件，RC1 三文件（`scene-v1.schema.json`、`job-v1.schema.json`、`fixtures.json`）与 `docs/atelier-v2-lca-contract/` 逐字节一致。
- 第三轮核账缺陷修复：`BoundedRepair.fallbackText` 阻断流入 `VisionJudge` 与精修 `Generate`；`scene-reviewed-studio` 强制每次改图后经匿名化+末审评委。

## 3. 探索性真模型试跑登记（`runs/p07-real-eval-20261220/`）

`runs/p07-real-eval-20261220/`（`.gitignore` 忽略，不入 Git）记录了 2026-12-20 晚至 12-21 凌晨的探索性真模型试跑（`gemini-4-neon` + `gpt-image-2.6-sunburst`）：

- 覆盖 S01 天台 C/D 对照与多版 C3 试跑；其中 `v1_repaired` 与 `v4_posture` 验证了 `fb_jury:model_seat_1` 末审拦截（必要项无法判断或未返有效判词时严格拒绝放行）。
- 该目录缺乏正式总结与校验清单，**不计入正式作者审美评分或采用率结论**。

## 4. 开放世界快照 `visual-snapshot/2` 接入

在保持 `visual-snapshot-draft/0`（W1）与 `lca.scene/1`（RC1）零改动的前提下，`atelier2/scenelab_exchange.py` 新增 `import_snapshot_v2`：

- 接受 4 类闭合结构角色：`place`、`person`、`prop`（任意开放 `archetype`）、`phenomenon`（转化为镜头 `must` 检查项）。
- 强制标记 `distribution = "local_only"`，导入不赋予任何外发模型或预算权限；第一人称观察者强制 `visible = false` 并剔除出 `mustShow`。
