# LCA × Atelier 第二轮阶段 B 准备就绪报告与操作卡

2026-12-18（UTC+8） · **阶段 B（单幕受控外发绘制）双方离线工程准备已全部完成。** 本轮零真实供应商调用、零真实费用；真实绘制（`B、C 成图 r3/r4`）待你在 Atelier GUI 配置真实模型、代理与授权后逐幕放行。

[第二轮测试计划](atelier-v2-lca-round2-test-plan.md) · [阶段 A 实测结果](atelier-v2-lca-round2-a-result.md) · [阶段 B 备库记录](../runs/20261218-round2-b-dev/prep-r2b-1218.json) · [双程序回环彩排结果](../runs/20261218-round2-b-rehearsal/rehearsal-result.json) · [备库与审账工具](../tools/prepare_round2_b.py) · [双边核账工具](../tools/audit_round2_b.mjs)

---

## 1　已完成的准备与独立验证

| 验证项 | 范围与结论 | 实测摘要 |
|---|---|---|
| **LCA 外发单幕门禁与重编** | `D:\lca-wv04a`（分支 `codex/world-visual-04a`，新构建源码指纹 `e3f39e644bbb0a990f5060a3a423e50c44878418909c8d03a8e6a4b073e6cff6`） | `typecheck`、`lint`（0 errors/warnings）、`test:world-visual-04a`（**11/11 文件、107/107 用例**，含 6 组阶段 B 专项与全部 C01–C06）、`pnpm build` 与 `test:world-visual-04a-book`（三册一致 + 130.8s 真实慢图 + 权限隔离）全通过。 |
| **本机/外发硬隔离与止血** | `scripts/world-visual-04b-book.mjs` + `rc1-queue.ts` + `visual-04a-service.ts` + `src/main/index.ts` | 外发必须使用独立 `r2b-*` 书、`--mode external-once --scene aisle|duo --i-confirm-round2-external`（与本机标志互斥，受 `LCA_FORBID_REAL_ATELIER=1` 拦截）；每幕仅 1 次 `mayHaveSent` 提交额度且跨重启持久保留；严格先 `r3` 后 `r4`；每次提交经系统原生警告弹窗确认（120 秒过期、暂停/漂移失效）；画室回退 `local` 止血时阻断新单并保留原工作区已发外发单的只读找回与复领；画册卡片标注 `画室外发`（`atelier-external`），不自动采用。 |
| **Atelier 双协议回环自检** | `tools/prepare_round2_b.py --self-test`（独立回环 HTTPS `p06_peer.py`，Google 原生 + OpenAI 兼容双协议） | `scene_edit_r2` 强制 `missingActor/Close/Place="stop"`、`requireImageForEdit=True`、`requireRefs=True`；双协议下改写节点均 0 附图、`aisle` 实收 2 图 `[qingxi_summer, library_close]`、`duo` 实收 3 图 `[taozi_v2, qingxi_summer, library_wide]`、缺图 `empty` 均 `409 asset_unavailable` 拦停（0 外发）、额度 `cap=2` 耗尽后二单 `429 budget` 拦停（0 漏发）。 |
| **阶段 B 离线双程序回环彩排** | `runs/20261218-round2-b-rehearsal/rehearse_round2_b.py`（真实重编 Electron + 真实 Atelier M3.1 + 真实原生弹窗 + 回环 HTTPS） | 原生外发弹窗点「取消」→ 0 下单 / 0 线级调用；`aisle` r3 确认后交付并过中段核账（`--expect-scenes aisle`）；`duo` r4 确认后交付并过双单终审（`--expect-scenes aisle,duo`）；画室切回 `scene_local` 止血后 LCA 拒绝新单（`external_target_required`）且只读复领 r4 成功（0 新增外发）。临时彩排库已自动清理，0 测试 CA 残留。 |
| **干净无密钥专用工作区** | `D:\LCA-Atelier\v2-m31\data\wv04b-r2b-1218`（工作区短标识 `6611215e`，安装根短指纹 `4cc43c4d4a`） | 已导入并校验 4 张真实参考图（原件及归一化 PNG 摘要逐字节一致）、建好 3 实体 4 绑定（`demo/main`）与 `scene_edit_r2` 草稿；**0 供应商连接、0 密钥、0 外发许可、未发布 `lca.scene/1`**（默认 `V1/e1/local/legacy`）。 |

---

## 2　进入 GUI 配置前的载荷与尺寸提醒（必读）

以下为 `scene_edit_r2` 使用四张原规格实图在真实传输编码下的精确字节数（实测自 `prepare_round2_b.py`）：

| 场景 | 参考图与顺序 | 归一化 PNG 合计 | Google 原生 JSON（base64） | OpenAI 兼容 Multipart | 关键核对点 |
|---|---|---:|---:|---:|---|
| **够书 `aisle`（r3）** | `[qingxi_summer, library_close]`（2 张，最大边 `1344 px`） | `1,892,947 B`（1.81 MiB） | **`2,524,501 B`**（2.41 MiB） | **`1,894,152 B`**（1.81 MiB） | 远低于常见限制，适合作为阶段 B 首单验证。 |
| **递书 `duo`（r4）** | `[taozi_v2, qingxi_summer, library_wide]`（3 张，最大边 **`4115 px`**） | `13,497,895 B`（12.87 MiB） | **`17,997,796 B`**（17.16 MiB） | **`13,499,205 B`**（12.87 MiB） | **⚠ 两项风险**：① `taozi_v2` 单张归一化 PNG 为 `11.44 MB`、`4115×3571`，Google JSON 总包 `18.00 MB` 紧贴 Gemini Developer API 的 20 MB 内联上限，部分中转网关也可能限制 10–15 MB 或单边 ≤4096 px；② 设定页含居家服与色卡，若试跑出现超限或串装，按计划先审看单人出门服裁切版并重录摘要与许可，**不得静默删图**。 |

---

## 3　由你接手 GUI 操作与逐幕放行的步骤

### 第一步：启动阶段 B 隔离画室并在 GUI 配置（窗口 A）

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier'
$env:ATELIER_V2_HOME = 'D:\LCA-Atelier\v2-m31\data\wv04b-r2b-1218'
$env:ATELIER_V2_PORT = '19184'
$env:ATELIER_TEST_SLOW_MS = '0'
$py = '.\v2-m31\.local\atelier-v2\runtime\python\python.exe'
& $py -I -B -X utf8 v2-m31/v2/atelier.py start
```

在打开的 `http://127.0.0.1:19184` 画室 GUI 中按顺序操作：
1. **模型与代理**：顶栏「模型」→ 添加你的真实服务商连接与 API Key（代理默认直连；如需走系统代理点「一键读取系统代理」显式保存），同步或手填文字改写模型与多图参考编辑模型（核对模型 `max_refs ≥ 3`）。
2. **工作流与提示词微调**：顶栏切到 **`scene_edit_r2`（第二轮图书馆参考编辑）**，为 `rewrite`（LLM 改写）和 `paint`（图像生成）绑定模型，确认画面比例/尺寸参数（如 `3:2` / `1K` 或 `1536x1024`），保留 `AssetRetrieve` 三项缺图策略为 `stop`、`AssetCompose.requireImageForEdit` 开启、`Generate.requireRefs` 开启。
3. **素材外发许可**：只为本次选定的目标服务商勾选需要的参考图外发许可（首单 `r3` 可先仅勾 `qingxi_summer` + `library_close`，或一并核对四张；核对收件方与模型）。
4. **单次试跑与发布 `r3` 额度**：
   - 在画室先对 `aisle` 完成 1 次试跑（**注意：试跑本身会产生 1 次改写 + 1 次生图费用，将单独记在内部试跑账目中**），审看改写文本是否保住「桃子不入镜 / 晴汐踮脚够书」与生成图质量。
   - 点「发布」，范围仅限 `demo / main` 及 3 实体 4 绑定，外发额度按单幕精确设为：**总动作上限 `2`（1 改写 + 1 编辑）、并发 `1`、有效期 `1` 小时**（如去掉改写节点直连编辑则设为 `1`）。记下发布的版本号（如 `V2`）与 `epoch`。

### 第二步：在独立外发书中只跑第一幕 `aisle`（r3）（窗口 B）

```powershell
Set-Location -LiteralPath 'D:\lca-wv04a'
$env:LCA_TEST_DATA_ROOT = 'D:\.lca-cache\data'
pnpm world-visual-04b:book -- --run r2b-1218 --mode external-once --scene aisle --i-confirm-round2-external
```

1. 打开「工具与设置 → 本机画室隔离联调（RC1）」，依次选安装根 `D:\LCA-Atelier\v2-m31`（核对指纹 `4cc43c4d4a`）和隔离工作区 `D:\LCA-Atelier\v2-m31\data\wv04b-r2b-1218`。
2. 点「检查只读能力」，核对工作区短标识 **`6611215e`**、发布号、`epoch`、模式 **`external（须逐单核准）`**、`lca.scene/1 ✓`。
3. 点「开启单幕确认（尚未外发）」→ 点「写入：书架够书 (aisle)」→ 点「核对并申请本次外发」→ 在系统原生弹窗中核对目标与摘要后点「已核对画室，仅授权本单」。
4. 等 `r3` 入册（标注 `画室外发 · ★ 当前候选`，不自动采用），打开画册与对比页审看；在 LCA 关闭总开关并退出。

### 第三步：`r3` 中段停机核账（核账与审图通过前不跑 `r4`）

在窗口 A 停机并核对 `r3`（单幕技术账目 + 供应商后台账单）：

```powershell
& $py -I -B -X utf8 v2-m31/v2/atelier.py stop
& $py -I -B -X utf8 tools/prepare_round2_b.py --audit r2b-1218 | node tools/audit_round2_b.mjs r2b-1218 --expect-scenes aisle
```

### 第四步：通过后再放行第二幕 `duo`（r4）与终审

1. 核对 `taozi_v2` 的尺寸与载荷（必要时先按计划评审裁切单人出门服版并更新绑定/许可），在窗口 A 启动画室并重新发布 `scene_edit_r2` 授予 `r4` 新的单幕额度（`cap=2, parallel=1, hours=1`）。
2. 在窗口 B 用**同一本 `r2b-1218`** 以 `--scene duo` 启动：
   ```powershell
   pnpm world-visual-04b:book -- --run r2b-1218 --mode external-once --scene duo --i-confirm-round2-external
   ```
3. 检查能力（新 `epoch`）→ 开启单幕确认 → 写入 `duo` → 系统弹窗核准 → 入册审图 → 关闭总开关并退出 LCA → 窗口 A 停机并运行双单终审：
   ```powershell
   & $py -I -B -X utf8 v2-m31/v2/atelier.py stop
   & $py -I -B -X utf8 tools/prepare_round2_b.py --audit r2b-1218 | node tools/audit_round2_b.mjs r2b-1218 --expect-scenes aisle,duo
   ```

### 紧急止血（Kill-Switch）

遇任何异常、`unknown` 状态、超时或非预期行为：① 立即在 LCA 点「关闭总开关」；② 在 Atelier 顶栏「用量与安全阀」开启「暂停全部外发」或切回 `local` 发布；③ 严禁删库或换键重投——画室切回 `local` 后，同一工作区已发订单仍可在 LCA 只读找回或复领，并先到供应商后台核对真实账单。
