# LCA × Atelier 本机联调预审与三单操作卡

> **执行后更新**　[第一轮本机三单已通过](atelier-v2-lca-v04b-result.md)。下文保留执行前的预审状态。此处的 `preflight-1218` 已有三笔订单，留作只读复查，不再按空库启动。参见[第二轮参考图委托单](atelier-v2-lca-round2-art.md)。

2026-12-18 · **可以启动 V04-B 的隔离本机验证。** 初审时有阻塞，修复和两边独立复测已经完成。两程序尚未互连。真实模型、外发、私人书、自动采用与画质都不在本次放行范围。

## 1　实际候选

| 项目 | 本轮核对结果 |
| --- | --- |
| LCA | 在 `D:\lca-wv04a` 的 `codex/world-visual-04a`，提交 `a7280a0` 加本次未提交修复。源码指纹 `791183c03db41daee10696380db8968e6b95727ac57a42d6f0ce1dcb06644e3a`。已重建 365 个文件。原检出 `D:\love, college&agent` 是另一条分支，不从那里启动。 |
| Atelier | 目录 `D:\LCA-Atelier\v2-m31`，版本 3.1.0、edition.m31。主仓 `84fdf11` 没有包含这份本地候选。167 个文件摘要 `b6955b5e998e376ba0a5c78165f90ee1af6f35c5776b200e7c88c4721ac239e9`，与 M3.1 冻结记录一致。 |
| RC1 | 协议 `atelier.render/1`，入口 `lca-scene`，格式 `lca.scene/1`。三份契约文件和扩展向量逐字节相同。走独立 Render CLI，正文经 UTF-8 stdin，LCA 不读画室数据库或凭据。 |
| 预备工作区 | `D:\LCA-Atelier\v2-m31\data\wv04b-preflight-1218`，已离线发布并冷重开。安装根短指纹 **4cc43c4d4a**。能力返回的工作区短标识 **1cf0883d**，发布 **V2**，epoch **2**，模式 **local**。预审结束时服务未启动，公开订单 0，外发动作 0。 |
| 隔离书 | 为首轮预留 `D:\.lca-cache\data\wv04b-preflight-1218`，首次执行下方命令才建立。全新开发书使用模拟日 10:00、1 倍速，便于夜间验证。严禁导入私人资料。 |

[本次 C01–C06 脱敏回报](atelier-v2-lca-v04b-consumer-result.json) · [M3.1 原始验收](../runs/20261217T143514Z-atelier-v2-p06-m31a/acceptance.md) · [原准备清单](atelier-v2-lca-m31-preflight.md) · [工作区准备脚本](../tools/prepare_wv04b.py) · [停机对账](../tools/audit_wv04b.mjs)

## 2　启动步骤

**窗口 A，PowerShell，画室。** 使用单独的终端，脚本检查预备库存在。跳过日用启动快捷方式。画室启动时产生的本地校验记录不计入公开订单。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier'
$env:ATELIER_V2_HOME = 'D:\LCA-Atelier\v2-m31\data\wv04b-preflight-1218'
$env:ATELIER_V2_PORT = '19181'
$env:ATELIER_TEST_SLOW_MS = '0'
$py = '.\v2-m31\.local\atelier-v2\runtime\python\python.exe'
if (!(Test-Path -LiteralPath "$env:ATELIER_V2_HOME\edition.m31")) { throw '预备库缺失，停止' }
& $py -I -B -X utf8 tools/prepare_wv04b.py --audit preflight-1218
```

首次须看到 `apiCount=0`、`externalActions=0`。有旧订单时先核对，不按新场次启动。保持这个窗口及其目录，在同一窗口执行下面的启动命令。服务可自动选择其他空闲端口，身份由工作区和协议核对。

```powershell
& $py -I -B -X utf8 v2-m31/v2/atelier.py start
```

**窗口 B，PowerShell，LCA。** 在本机联调获准启动后使用。关闭再进入时同样执行这三行。沿用本次已验的 `out/`。

```powershell
Set-Location -LiteralPath 'D:\lca-wv04a'
$env:LCA_TEST_DATA_ROOT = 'D:\.lca-cache\data'
pnpm world-visual-04b:book -- --run preflight-1218 --mode local-real --i-confirm-v04b-local-only
```

进入开发书「工具与设置 → 本机画室隔离联调（RC1）」。如有新手引导，使用合成身份并跳过真实连接。先点「选择安装根」，选 `D:\LCA-Atelier\v2-m31`，核对原生对话框短指纹。再点「选择隔离工作区」，选窗口 A 里的 `ATELIER_V2_HOME`。点「检查只读能力」，**查能力之后**再核对上表的四项目标和场景格式。查询前显示的短码来自目录散列。各项一致才点「确认本机模式并开启」。

## 3　只提交三次

每次先点事件按钮写入合成见闻，核对当前修订和人物摘要，再点一次「确认并提交新单」。本轮不点「明确重画」。默认允许手工决定是否选入。测试图是带合成色卡的构图预览，不能用来评价绘画质量。

| 顺序 | 操作 | 预期 |
| --- | --- | --- |
| 1 · empty | 发空图书馆，等第一张入册。可手动拒绝后点「复领原图」观察保护。 | evt-04、r1，第三人称，人物 0，省略 place/time/encounter。初次入册是当前候选。拒绝后不得复活。 |
| 2 · aisle | 在窗口 A 按下节切到慢单。发书架够书，拿号后点「无关小事」，继续翻书或做一次隔离存档导出。等图入册后点「复领原图」。 | evt-02、r3，桃子是观察者，不入镜。只有晴汐夏装和图书馆全景参考，缺近景须明示。等图时界面可用，无关事件不推进槽位。预期当前候选，无重复订单。 |
| 3 · duo | 慢单完成后在 A 恢复正常速度。发过道递书，提交前勾「一次性丢执演练」。看到待核对且暂停后，点「双人后一幕」推进到 r5，不下单。正常退出 LCA，窗口 B 重开原书。点「原键只读找回」。 | evt-03、r4，左桃子右晴汐。丢执后总数仍为三单。重启后总开关关闭，允许核对原单。若仍在处理，按原号「只读查单」。入册结果为 historical-late / event-advanced，只归 r4，不能顶替 r5。选入后仅作旧景。 |

**慢单切换**只在上一笔完全结束后进行。窗口 A 运行以下命令。第一次把延迟设为 `122000` 毫秒。第二次把同一条赋值改成 `'0'`。每次停机要确认成功，原库原发布重开后在书中重新查能力，目标必须仍同上。若不做慢单，需把真实等待项记为未测。

```powershell
& $py -I -B -X utf8 v2-m31/v2/atelier.py stop
if ($LASTEXITCODE -ne 0) { throw '停机未确认' }
$env:ATELIER_TEST_SLOW_MS = '122000'
& $py -I -B -X utf8 v2-m31/v2/atelier.py start
```

预期空载单次拿号不超过 8 秒，慢单耗时至少 120 秒。领图单独给 30 秒。查单按退避节奏执行。在途单遇到停机、超时或异常时立即按下节处理。

## 4　收尾与判定

在 LCA 关闭总开关并退出。窗口 A 使用相同环境正常停机，然后运行以下离线检查。不要在别的终端直接调用默认停机入口。

```powershell
& $py -I -B -X utf8 v2-m31/v2/atelier.py stop
if ($LASTEXITCODE -ne 0) { throw '停机未确认' }
& $py -I -B -X utf8 tools/prepare_wv04b.py --audit preflight-1218 | node tools/audit_wv04b.mjs preflight-1218
```

- 预期 `ledgerMatch=true`、`submitsRecorded=3`、`apiCount=3`、`externalActions=0`。三个原单的运行号散列、目标、修订与原图 SHA-256 要能对上，r4 丢执和迟到标记都要存在。画室侧读取已停机测试库，核对工具只读取标记为实联的隔离书订单日志并校验散列链。它不读取对话、图片或供应商密钥。
- 界面计数按进程分段，故意丢弃的成功回执不会计入第一次会话的已受理数。重启前后分别记录提交、lookup、status、image 次数和收到的状态。账本相符仍须核对实际 UI、等待时间、复领和人工选择。账本只能证明记录的处理结果，不能代替网络抓包或证明没有隐藏重试。
- **立即停新单**的情形包括指纹、工作区、发布或 epoch 不一致，出现 external，重复受理，旧图错挂，校验失败或结果未知。保存原始测试目录。在原可信目标上，无运行号仅原键原文 lookup，有号只查状态或复领。404、409、410、超时和 unknown 都不能换键补交。若原件已失效保留历史，先查证。关闭新单不会撤回已受理任务。
- 全部检验通过只代表这台机器的本机链路通过。付费外发需另行设计和批准，当前 LCA 入口明确拦截 external。严禁直接切换该测试工作区到真实模型。

## 5　预审发现、修复与复测

| 优先级 | 发现 | 已完成的修复与证据 |
| --- | --- | --- |
| 高 | 重启只记目录，不记可信文件身份。工作区缺失可回落默认库，实联还可能继承选目录钩子。 | `visual-04a-service.ts` 保存 Python、Render 两个 SHA-256。旧绑定需重选。实联需显式隔离工作区，拒绝默认库，重启关闭新单。主进程禁用实联钩子。 |
| 高 | 原工作区核对可被进程内缓存跳过。复领没有校验原客户端。 | `rc1-queue.ts` 每轮核对重新查工作区、模式及原客户端。原单仍验证冻结目标，同库切版本可查旧单。 |
| 高 | 并发查单可能写入重复修订，造成后续回放失败。 | 同单共享读操作，在落盘前检查修订号。四项新回归在修复前全失败、修复后通过。 |
| 高 | 手动入口沿用静默自动化设置，窗口透明且不显示在任务栏。 | `world-visual-04b-book.mjs` 手动入口可见，模拟和实联用不同书，清除继承的调试覆盖。mock 检查建立与恢复、无确认实联拒绝均通过。真实手动窗口待本轮观察。 |
| 中 | 错 HTTP、矛盾订单键或缺失完整 job 可能被接纳。部分测试的能力查询数是推算值。 | `render-cli.ts` 加强外层和内层一致性、领图元数据与路径验证。新增假进程负例。C03、C05 改用实际账本统计能力查询。 |
| 高 | M3.1 空库最初只发布 sample，缺少 demo 角色和服装映射，直接切 scene_local 无法保证人物单成功。 | 新建独立演示库，限制 demo/main 和三项合成绑定。准备工具 `--prepare` 只创建新库，已存在的目录会拒绝覆盖。 |

**本轮亲自复测**

- 画室验收包核对 75 项，独立包 12 项，G01–G09 及汇总俱在。独立解压自检 71 条向量、11 个模拟场景。旧报告中 G05–G09 缺件的问题已解除。保留双方历史包原样，不把旧对照表中 G05–G08 的简称当成同名实测。
- 画室产品代码在一次性库内依次交付三张不同 PNG，同键重放只读回原单，冷重开复领摘要一致。测试用传输拦截保护和账本均为零外发。专用正式测试库单独创建，未用自测预先下单。
- LCA 类型检查、lint、构建通过。专项 11 文件 101 项通过，全量 1,855 通过、12 跳过。三册 Electron 对照相同，丢执演练通过，普通书和迷你窗隔离通过。假 Render 慢单 616 ms 拿号，131,096 ms 完成，17 次查单，期间有 2 轮脚本对话与 230 ms 存档导出。重建交接回报通过原离线校验器。
- 对账工具用合成账本通过正常例与五个负例。仍需在首次实联后检验真实双边记录。画室侧 G01–G09 取自本机冻结包的历史实测，未整轮复跑。未做真实供应商、日用书、安装升级、跨机、长期使用或美术验收。

复测画室侧准备工具可在窗口 A 使用 `& $py -I -B -X utf8 tools/prepare_wv04b.py --self-test` 和 `node tools/audit_wv04b.mjs --self-test`。自测使用临时库。LCA 复测命令为 `pnpm test:world-visual-04a`、`pnpm test:world-visual-04a-book` 和 `pnpm test:world-visual-04a-handoff`。这些命令分别验证两边，不会启动正式联调。
