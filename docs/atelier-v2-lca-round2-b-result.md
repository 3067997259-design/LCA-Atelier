# LCA × Atelier 第二轮阶段 B/C 真实外发联调结果

2026-12-19（UTC+8） · **第二轮阶段 B（真实外部模型双程序两单 `aisle` r3 + `duo` r4 与双边对账）通过。** 在隔离工作区 `wv04b-r2b-1218` 与独立开发书 `wv04b-r2b-1218` 之间，经作者逐单原生弹窗核准，LCA 实际提交 2 笔真实外发订单（`V2 / e2` 跑 `aisle` r3、`V3 / e3` 跑 `duo` r4），Google 官方 API（`gemini-4-neon` 改写 + `gemini-nano-banana-3` 3:2 2K 参考编辑）均一次交付 `2496 × 1664` RGB PNG。两端成品 SHA-256 逐字节一致，画册共入册 2 条 `candidate`（`atelier-external`，未自动采用），双边离线对账 `ledgerMatch = true`，`unsettledActions = 0`。阶段 C 成图审看已保留原图对照并据实记录 `duo` 的桃子串装与丝带镜像问题，是否采用或后续在复合工作流阶段治理留由作者定夺。

[第二轮测试计划](atelier-v2-lca-round2-test-plan.md) · [阶段 B 就绪报告与操作卡](atelier-v2-lca-round2-b-prep.md) · [阶段 A 实测结果](atelier-v2-lca-round2-a-result.md) · [r3 中途对账](../runs/20261218-r2b-1218/audit-r3-combined.json) · [两幕最终双边对账](../runs/20261218-r2b-1218/audit-final-combined.json) · [试跑与发布记录](../runs/20261218-r2b-1218/trial-and-publish.json)

## 1　场次与隔离标识

| 项目 | 本场实测值 |
|---|---|
| 场次编号 | `r2b-1218`（独立于 `preflight-1218` 与 `round2-a-1218`） |
| Atelier 候选与安装根 | `D:\LCA-Atelier\v2-m31`（`Atelier 3.1.0` / `edition.m31`），原生确认框根短指纹 `4cc43c4d4a` |
| Atelier 隔离工作区 | `D:\LCA-Atelier\v2-m31\data\wv04b-r2b-1218`，端口 `19184`（工作区短标识 `6611215e`，已正常停机） |
| 工作流与线上版本 | `scene_edit_r2`（rev 3）：r3 发布 `V2 / epoch 2 / external`（`cap=2, parallel=1, hours=1`）；r4 复用同修订试跑回执发布 `V3 / epoch 3 / external`（`cap=2, parallel=1, hours=1`）；协议 `atelier.render/1`、工作流 `lca-scene`、格式含 `lca.scene/1`、范围 `demo / main` 3 实体 4 绑定 |
| 外部服务与模型 | Google Gemini 官方（`gemini-v1beta/1`，显式本机代理 `127.0.0.1:7897`）；改写 `gemini-4-neon`（0 张图）；参考编辑 `gemini-nano-banana-3`（`aspect_ratio=3:2`，`image_size=2K`，`requireImageForEdit=True`，`requireRefs=True`） |
| LCA 候选与隔离书 | `D:\lca-wv04a`（`codex/world-visual-04a` 已构建 `out/`，源码指纹 `e3f39e644bbb0a990f5060a3a423e50c44878418909c8d03a8e6a4b073e6cff6`），隔离书 `D:\.lca-cache\data\wv04b-r2b-1218`（`sceneId: e702a9a1…`） |
| 历史与既有现场保护 | `preflight-1218`、`round2-a-1218` 完好未改；旧版 4 个监听端口 `18740 / 18840 / 18940 / 18950` 原 PID 全程未受干扰 |

## 2　两单真实绘制与双边对账

| 用例 | 目标、运行号与耗时 | `AssetRetrieve` 选材与实际外发动作 | 成品与画册状态 |
|---|---|---|---|
| [书架够书 r3](../runs/20261218-r2b-1218/r3-aisle-delivered.png)（`evt-02 / library-aisle`） | `6611215e / V2 / e2 / external`，运行号散列 `6ecbac40e772`；拿号 `166 ms` / 返图 `47,611 ms` / 入册 `48,177 ms` | `[qingxi_summer (cb5a5fc4…, 361,873 B), library_close (7022b34a…, 1,531,074 B)]`，合计 `1,892,947 B`，`missing=[]`；① `rewrite` `gemini-4-neon` `13.0 s` / `692 B` / `0` 图 / `1,649 tok`（`H2ola8nTFPG-n88Phuq2sAU`）；② `paint` `gemini-nano-banana-3` `24.2 s` / `2,524,634 B` / `2` 图 / `4,583 tok`（`LWola-_HLtznn88PuN7OmAg`） | `2496 × 1664` PNG（`5,960,571 B`），双端 SHA-256 一致 `dcf069e95ecb6893792e29a373cc8c67de36eee26ce0ee074e17f87fa5b240e1`；画册 `candidate / current-candidate / atelier-external`（未自动采用） |
| [过道递书 r4](../runs/20261218-r2b-1218/r4-duo-delivered.png)（`evt-03 / library-aisle`） | `6611215e / V3 / e3 / external`，运行号散列 `4d36b84b1e57`；拿号 `178 ms` / 返图 `58,240 ms` / 入册 `58,776 ms` | `[taozi_v2 (ee766fe3…, 11,444,121 B), qingxi_summer (cb5a5fc4…, 361,873 B), library_wide (05d09455…, 1,691,901 B)]`，合计 `13,497,895 B`，`missing=[]`；① `rewrite` `gemini-4-neon` `15.5 s` / `632 B` / `0` 图 / `1,805 tok`（`IWwla-zqJ97Km9cPoeuD8AY`）；② `paint` `gemini-nano-banana-3` `35.9 s` / `17,997,992 B` / `3` 图 / `5,817 tok`（`Omwla7S6A8ujjdoPqJHGsA0`） | `2496 × 1664` PNG（`6,250,012 B`），双端 SHA-256 一致 `7159bbff3ccd99b5de2c394b326dcc92c6c68ac82f16693ea09cc1e2a92c3be7`；画册 `candidate / current-candidate / atelier-external`（共 2 条，无重复，未自动采用） |

**账本汇总（独立于内部试跑）：**
- 公开 API 订单：`submitsRecorded = 2` / `apiCount = 2` / `deliveredCount = 2` / `publicExternalActions = 4`（r3 `2` + r4 `2`，均 `confirmed`），`unsettledActions = 0`，LCA 终态 `finalControlEnabled = false`。
- 内部发布前置试跑（单列，不计入正式双程序单）：`1` 笔 `preview`（`fa92f7b899703ad7b889106067671c17`，`aisle` 实图试跑，`48.9 s`，`internalExternalActions = 2`，改写 `1,531 tok` + 生图 `5,356 tok`，产物 [trial-aisle-preview.png](../runs/20261218-r2b-1218/trial-aisle-preview.png)，SHA-256 `a128d4a649f2bfba…`）；另有建库初始化本机 `sample` 校验 `1` 笔（0 外发）。
- **费用核对说明**：Atelier 仅记录官方返回的 token 用量与 `requestId`，实际人民币/美元计费金额需以 Google AI Studio / Cloud 账单核对为准。

## 3　阶段 C 两幕同框人工审看记录

以下基于导出原图 [r3-aisle-delivered.png](../runs/20261218-r2b-1218/r3-aisle-delivered.png) 与 [r4-duo-delivered.png](../runs/20261218-r2b-1218/r4-duo-delivered.png) 对照 4 张参考原图逐项记录（采用与否由作者决定）：

| 审看项 | 判定 | 观察位置与细节记录 |
|---|---|---|
| 够书视角与身份（r3） | **通过（附小注）** | 仅晴汐一人入镜，桃子不入镜。浅奶茶金长发、脑后雾紫大蝴蝶结、侧脸浅绿瞳色、米白短款泡泡袖水手服（灰蓝白边领）、灰蓝百褶短裙（下摆细白边）、白荷叶边短袜与灰蓝单带鞋均还原，未沿用旧长袖或拈发手势。小注：右后侧视角下左前额浅金发夹被头部角度遮挡未露面。 |
| 够书动作（r3） | **通过** | 抬头视线与伸出的右手指向顶层米棕色书脊，左手轻扶书架，手臂与层板无穿插；双脚脚跟离地踮脚、前脚掌踩实木地板，头顶至鞋尖完整可读。 |
| 递书关系（r4） | **部分不通过（桃子串装与丝带镜像）** | 站位与交接关系正确（左桃子接、右晴汐递，书只有一本，手指接触与遮挡合理，两人身份未互换）。但桃子串穿了 `taozi-v2.webp` 左侧三视图的**浅鹅黄开衫 + 淡紫长裙 + 浅米色平底鞋（居家服）**，未穿出门服（深色披肩 + 棕色乐福鞋）；且桃子深色丝带画在了她本人右侧（靠近镜头一侧），与设定图「系在她本人左侧」相反。 |
| 人物与环境连续（r3 vs r4） | **人物与主体场景通过；次要道具/灯具有差异** | 两幕晴汐可明确认作同一人，衣装一致（r4 左前额浅金发夹在正确一侧露面）。r3 几乎 1:1 延续 `library-close.png`（左上绿植、吊灯、后窗台灯、底层斜放蓝书、暖金窗光与地板树影）；r4 延续 `library-wide.png` 主体结构、青花瓷红果瓶、底层斜放蓝书与树影，但省略了顶部吊灯与后方台灯。r4 手中书为米白/灰绿封面，无法确认为 r3 高处棕色书脊同一本。 |
| 光线与成图 | **通过** | 两幅面部、眼睛、手指、书脊与暗部衣褶清晰可读，亮处窗光与木纹保留；无设定页排字、色卡、拼版、多余身体或水印。 |

**结论边界：**
- **双程序外发联调与账本可靠性（阶段 B）**：完整通过。验证了 LCA 单幕外发门禁、原生确认框、Atelier `lca.scene/1` 语义取图、Google 官方 18 MB 三图直传、按单 `cap=2` 限额与双边零差错对账。
- **单节点参考编辑的素材局限（阶段 C 反馈给下一阶段）**：本次故意采用简单的单改写 + 单生图配置跑通联调，已拿到清晰的实证——多造型设定页在未拆出独立 `outing` 变体绑定时会诱发居家服串装，单次编辑对局部左右朝向（丝带/发夹）与跨幕单本道具延续也缺乏硬约束，这些留作画室下一阶段**复合工作流与资产拆分**的明确输入。

## 4　离线只读复查命令

保持 `wv04b-r2b-1218` 画室与隔离书关闭，在 `D:\LCA-Atelier` 根目录执行：

```powershell
$py = '.\v2-m31\.local\atelier-v2\runtime\python\python.exe'
& $py -I -B -X utf8 tools/prepare_round2_b.py --audit r2b-1218 | node tools/audit_round2_b.mjs r2b-1218 --expect-scenes aisle,duo
```
