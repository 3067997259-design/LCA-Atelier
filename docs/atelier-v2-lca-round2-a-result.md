# LCA × Atelier 第二轮阶段 A 本机实图联调结果

2026-12-18（UTC+8） · **第二轮阶段 A（四张实图本机双程序两单 + 冷重开复领）通过。** 同一台 Windows 机器上，LCA Electron 实际提交 2 次，Atelier 受理 2 单，2 幅 1200 × 768 本机构图预览 PNG 均解码入册为未自动采用候选，双边账本一致，画室外发动作 0。退出后冷重开并保持总开关关闭，按原号复领 `duo`（r4）一次通过且无重复入册。结尾总开关关闭，隔离书与画室均已正常退出。阶段 B/C（真实绘制与人工成图审看）尚未执行。

[第二轮测试计划](atelier-v2-lca-round2-test-plan.md) · [独立素材预检](atelier-v2-lca-round2-check.json) · [隔离工作区准备记录](../runs/20261218-round2-a-1218/prep.json) · [双边对账](../runs/20261218-round2-a-1218/ledger.json) · [停机全链核验](../runs/20261218-round2-a-1218/evidence.json) · [分段记录（UTC）](../runs/20261218-round2-a-1218/steps.jsonl)

## 1　场次与隔离标识

| 项目 | 本场实测值 |
|---|---|
| 场次编号 | `round2-a-1218`（未复用第一轮 `preflight-1218`） |
| Atelier 候选与安装根 | `D:\LCA-Atelier\v2-m31`（`Atelier 3.1.0` / `edition.m31`），原生确认框根短指纹 `4cc43c4d4a` |
| Atelier 隔离工作区 | `D:\LCA-Atelier\v2-m31\data\wv04b-round2-a-1218`，端口 `19182`（停机后 `instance.json` 已清除） |
| 协商目标 | 协议 `atelier.render/1`，工作流 `lca-scene`，格式 `lca.scene/1`，工作区短标识 `c394c1ea`，发布 `V2`，`epoch 2`，`mode=local`，`demo / main` |
| LCA 候选与隔离书 | `D:\lca-wv04a`（`codex/world-visual-04a` 现有 `out/` 构建），源码指纹 `791183c03db41daee10696380db8968e6b95727ac57a42d6f0ce1dcb06644e3a`，隔离书 `D:\.lca-cache\data\wv04b-round2-a-1218` |
| 历史与既有现场保护 | 第一轮 `preflight-1218` 复核未变；旧版 4 个监听端口 `18740 / 18840 / 18940 / 18950` 原 PID 全程未受干扰 |

## 2　两单实测与 `AssetRetrieve` 选材核验

| 用例 | 耗时与状态 | `AssetRetrieve` 实际选材与归一化 PNG 摘要 | 成品与画册结果 |
|---|---|---|---|
| [书架够书 r3](../runs/20261218-round2-a-1218/r3.png)（`evt-02 / library-aisle`） | 拿号 `636 ms`（≤8s），入册总计 `4,612 ms`（领图 `3,974 ms` ≤30s），运行号散列 `ca9c25017333` | 观察者 `ent_taozi`（不入镜）；顺序 `[qingxi_summer (actor / summer, cb5a5fc4..., 361,873 B), library_close (close, 7022b34a..., 1,531,074 B)]`，合计 `1,892,947 B`，`missing=[]`（无近景回退） | `1200 × 768` PNG（`166,386 B`），SHA-256 `b2df3a574ef651bb2f71e19d3ee0eab4214a005a06c82102d32a7aa2349f60d2`；解码可预览，画册状态 `candidate` / `current-candidate`（未自动采用） |
| [过道递书 r4](../runs/20261218-round2-a-1218/r4.png) 与 [复领](../runs/20261218-round2-a-1218/r4-reclaimed.png)（`evt-03 / library-aisle`） | 拿号 `487 ms`（≤8s），入册总计 `4,498 ms`（领图 `4,010 ms` ≤30s）；冷重开后关新单复领 `402 ms`（≤30s），运行号散列 `e91e7fb56d37` | 第三人称，左桃子接书、右晴汐递书；顺序 `[taozi_v2 (actor, ee766fe3..., 11,444,121 B), qingxi_summer (actor / summer, cb5a5fc4..., 361,873 B), library_wide (wide, 05d09455..., 1,691,901 B)]`，合计 `13,497,895 B`，`missing=[]` | `1200 × 768` PNG（`214,337 B`），SHA-256 `71743605157abd17b5e587ebe1cb14cfac7ccc97875effd7e2967935b921dc9e`；解码可预览，画册共 2 条 `candidate`（无重复入册、未自动采用），复领前后原图及 `.blob` 摘要逐字节一致 |

## 3　双边计数与内部试跑单列

**LCA 按进程分段计数（Render CLI 实联）：**

| 进程会话 | 能力 | 提交 | 受理 | 找回 | 查单 | 领图含复领 | 总开关终态 |
|---|---:|---:|---:|---:|---:|---:|---|
| 会话 1（绑定 + `aisle` r3 + `duo` r4） | 8 | 2 | 2 | 0 | 4 | 2 | 关闭 |
| 会话 2（冷重开 + 关新单复领 r4） | 1 | 0 | 0 | 0 | 0 | 1 | 关闭 |

**Atelier 停机数据库核账：**

- 公开 API 订单：`apiCount = 2`（`ca9c25017333`、`e91e7fb56d37`，正文除 `target` 外均与 RC1 样例逐字段一致），外发动作 `externalActions = 0`。
- 内部建库与发布试跑（单独记录，不计入公开订单）：`3` 笔（均 `delivered`）：
  - `8fbdf8560914`：`sample` rev 1，`mode=check`（建库初始化）；
  - `55548da9309c`：`scene_local` rev 1，`mode=preview`（发布前试跑 `aisle` 实图）；
  - `ac8d3f62abe2`：`scene_local` rev 1，`mode=check`（`V2` 锁定 3 实体 4 绑定发布校验）。

## 4　边界与离线只读复查命令

本次验证范围限于本机 `scene_local`（`ScenePreview` 构图缩略图预览）下的四张实图导入、绑定、双程序取用顺序、归一化 PNG 摘要、画册解码预览与冷重开复领，**不代表外部模型成图能力或画质通过**。保持本场画室与隔离书关闭，在 `D:\LCA-Atelier` 根目录运行以下命令可随时只读复核：

```powershell
$py = '.\v2-m31\.local\atelier-v2\runtime\python\python.exe'
& $py -I -B -X utf8 tools/prepare_round2_a.py --audit round2-a-1218 | node tools/audit_round2_a.mjs round2-a-1218
& $py -I -B -X utf8 runs/20261218-round2-a-1218/check.py
```
