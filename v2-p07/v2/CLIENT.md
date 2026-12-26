# P07 公开绘图客户端与 Mock LCA

这份说明适用于 `D:\LCA-Atelier\v2-p07\v2` 下的 Windows 版本。依据为 [render.py](render.py)、[独立模拟器](lca_sim.py)、[公开服务](atelier2/studio.py)、[恢复逻辑](atelier2/migration.py) 和[隔离回环复测](TESTING.md)。模拟器只代表本机调用方，未接入 LCA 世界引擎。模型连接和费用边界见[模型协议](PROTOCOL.md)。

## 先在演示工作区走完一张图

双击本目录的 **Start-Demo.cmd**，等画室打开。另开一个 **PowerShell 7** 窗口，显式指定演示目录。命令只在该窗口生效。无须 API Key。

~~~powershell
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-p07\v2'
$py = (Resolve-Path -LiteralPath '..\.local\atelier-v2\runtime\python\python.exe').Path
$demo = (Resolve-Path -LiteralPath '..\data\demo').Path
$env:ATELIER_V2_HOME = $demo
$render = @('-I','-B','-X','utf8','.\render.py')
$hello = & $py @render --capabilities --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$hello.ok -or $hello.capabilities.target.mode -ne 'local' -or
    'legacy' -notin $hello.capabilities.schemas) { throw '请核对演示工作区和本机发布入口' }
$hello.capabilities | ConvertTo-Json -Depth 5
~~~

下面的常量文本只用于本机演示。执行一次提交，记录返回的运行号，再查状态并领取。保留该窗口与输出目录，等待超时不需要重发。

~~~powershell
$key = 'demo-' + [guid]::NewGuid().ToString('N')
$orderDir = Join-Path (Split-Path $demo) $key
$order = & $py @render '午后的书架和蓝色书签' --key $key --submit-only --timeout 8 --save $orderDir --json | ConvertFrom-Json
$order
if ($LASTEXITCODE -ne 0 -or !$order.id) { throw '先核对原单，切勿重跑提交段' }
$jobId = $order.id
& $py @render --status $jobId --json
& $py @render --id $jobId --timeout 120 --out (Join-Path $orderDir 'result.png') --json
~~~

`--status` 查一次。`--id` 会先查单，必要时继续等待，交付后下载。下次只需在正确工作区用原运行号重查。`--out` 必须是现有目录中的新 PNG 文件名，省略时写入该工作区的 `exports`。结束后双击 **Stop-Demo.cmd**，用 **Diagnose-Demo.cmd** 核对，关闭专用终端。关网页不会停服务。

| 入口 | 默认工作区（相对本目录） | 默认端口 | 用途 |
|---|---|---|---|
| Start-Demo.cmd | `..\data\demo` | 19241 | 演示与本机合成，独立启停 |
| Start-Atelier.cmd | `..\data\atelier-v2` | 19240 | 日用发布入口，可能有计费授权 |
| Mock-LCA.cmd | `..\data\mock-lca` | 19249 | 独立模拟队列的控制台，访问的画室由环境指定 |

`Render.cmd` 包装公开客户端，`Demo.cmd` 包装演示库的作者命令。双击演示启动器不会改变别的终端环境。**未配置 `ATELIER_V2_HOME` 时，Render 与 Mock LCA 默认寻找日用画室。** 不要将旧版库、备份目录或别的服务端口代作 P07。日用停止和诊断使用 `Stop-Atelier.cmd`、`Diagnose.cmd`。任一画室实际端口以对应工作区当前实例为准。

## 公开的五个动作

| 动作 | HTTP | Render 参数 | 成功时核对 |
|---|---|---|---|
| 发现能力 | GET `/v1/capabilities` | `--capabilities` | `protocol=atelier.render/1`、`workflow=lca-scene`、`schemas`、`target` |
| 提交一单 | POST `/v1/renders` | `--body-stdin --key KEY --submit-only` | HTTP 202 或 200 和原运行号。及时持久化 |
| 找回原单 | POST `/v1/renders/lookup` | `--lookup --body-stdin --key KEY` | 原键、原正文，只读命中为 200 |
| 查一次 | GET `/v1/renders/{id}` | `--status ID` | 200。按状态处理 |
| 领取交付图 | GET `/v1/renders/{id}/image` | `--id ID --out PATH.png` | 200 且 PNG、尺寸、字节数与 SHA-256 均相符 |

HTTP 动作返回能力或订单本身。CLI 的 `--json` 输出一行 JSON，能力对象在 `capabilities`，完整状态在 `job`。不要把外层 `ok` 当成交图。`--id` 下载成功后外层包含 `path`。`--timeout` 单位为秒，默认 60，范围为大于 0 且不超过 3600。提交、轮询与下载合用本次调用的网络等待预算。外部程序宜用短提交和自己的异步队列。

公开 PNG 可能由画室按 RC1 尺寸和体积上限从原图转换。请按公开订单的尺寸与摘要验证交付图。转换细节见[模型协议](PROTOCOL.md)。

**集成优先调用私有 Python 和 render.py。** 用参数数组、`shell=False` 和标准输入的 UTF-8 JSON 字节，动态请求不要拼入 `cmd.exe`、命令行或脚本。`--key` 是调用方自己生成并持久化的幂等键，限 `[A-Za-z0-9._:-]{1,96}`。两种 POST 都必须有单一的 `Idempotency-Key` 和 `Content-Type: application/json`。同键同文找到同一笔，改文不能复用该键。它和供应商 Key、画室本机身份是三种不同数据。

### 正文与版本

- 整体最多 512 KiB，UTF-8 无 BOM，禁止重复字段与非有限数。`request` 非空，最多 8192 字符、32768 字节、128 行。使用 LF 换行，避开控制字符。
- 普通单可只交 `{"request":"午后的书架"}`。还可带 `workflow`（只能为 `lca-scene`）与 `context`（最多 16 个短标量字段）。普通单没有 `schema` 和 `target`，也无远端发布目标锁定能力。需要强制绑定目标的调用方应使用场景单。
- 只有 `schemas` 明示 `lca.scene/1` 才能交场景单。顶层恰为 `schema, workflow, target, request, scene, camera, characters`。从刚获准的能力响应逐值复制 `target` 的 `workspace_id, release, epoch, mode`。发布、回滚或切换工作区后旧目标可能失效，同名发布版仍需校验 `epoch`。任一可达分支可能外发时按 `external` 看待。模式只说明路线，不保证可用额度、连接状态或实际出图。
- 结构与合成例子见[场景 Schema](../../docs/atelier-v2-lca-contract/scene-v1.schema.json)、[回执 Schema](../../docs/atelier-v2-lca-contract/job-v1.schema.json) 和[示例](../../docs/atelier-v2-lca-contract/fixtures.json)。样例中的发布目标只作示意。W1 草案、人物完整档案和私有路径不得混入当前 RC1。场景缺绑定或版本不匹配时交由作者处理，禁止默默改成普通单。

### 三方联调中的视觉快照与首图定妆

能力明确列出 `visual-snapshot/2` 时，调用方可以提交带 `snapshot` 和原目标的 V2 场景单。请保留原书、分支、时刻、场景修订和观察者。使用旧事件代替静默变化后的场景会取到另一张图。暂时只在本人本机的隔离工作区核对。旧安装包和已经准备的运行目录不会随源码改动而更新。

- 必画对象须已声明且可见，不可把同一对象同时列入禁画。第一人称观察者仍按镜头规则隐去。明确的必画约束和显式硬禁画各最多 32 条，每条最多 320 个字符，显式硬禁画优先占槽且超出上限时以 `forbid_capacity` 拒绝；叠加多人 `visualIdentityAnchor` 派生的软反套路禁画若总条数超 32 条，会自动跨角色折叠归并入剩余槽位（单条不超过 320 字，总槽数不超过 32）。对同一人物，保留显式规则并补齐缺少的类别。导演、绘制和评审的文字只有在完整字段已经出现时才省略自动拼接的外貌摘要，几何布局仍可使用结构化记录。
- 导入本地场景、批准发布路线、用户确认冲印和采用定妆是四个独立动作。V2 快照将 `rc1Compat`（`eligible | lossy_v2_only`，旧 RC1 无损降级兼容度）与 `distributionPolicy`（`external_allowed | local_only`，隐私出机许可；旧快照未带该字段时按 `distribution` 兼容推导）拆为独立判断：当 `distributionPolicy` 为 `local_only` 或单项事实含 `use: local_only` 限制时，编译标记 `externalAllowed=false`，并在 `target.mode=external` 公开外发订单入口以 HTTP 403 `scene_restricted` 硬阻断（本机离线 `scene_local` 预览仍可安全运行）；当 `distributionPolicy` 为 `external_allowed` 时，即使 `rc1Compat` 为 `lossy_v2_only`（如含 V2 禁画或非人物必画），已获外发授权的 V2 工作流仍可正常编译接单。
- 另有写入身份参考的 `POST /v1/renders/{id}/adopt-debut`，对应 `render.py --adopt-debut ID --body-stdin`。仅限用户明确确认采用的已交付候选。调用方核对世界、分支、可见角色、运行号、候选 ID 和交付 PNG 摘要。普通收藏、只读查单和收图不会自行触发此操作。该绑定可影响后续使用 `world_adopted` 的场景，不能据此推定冻结版同步变更。
- 在本版源码中，原单、原候选、原图摘要与采用意图全部一致，且对应实体、素材与绑定仍然有效时，重复确认返回已完成的同一绑定。换候选、改意图、旧版绑定无法证明一致、已编辑或已停用等情况需先回画室核对。中断后如只写入部分数据，也要先检查现有版本。不要循环重试或替用户再次确认。
- 宿主只应回收自己启动且归属仍可核对的实例。画室复用或实例更换后，交给原使用者管理。独立画室仍使用本版原有的人工启动与停止入口。

离线回归见 [V2 快照与定妆](tests/test_snapshot_v2.py)、[联合场景](tests/test_stage2b_entelecheia_joint.py) 和 [P07 启停边界](tests/test_p07_issue_fixes.py)。合成测试未验证付费供应商、真实画质或安装包。

### 身份、重开与恢复

同一 Windows 用户下，客户端从该 P07 工作区读取实例描述和 Windows DPAPI 封存的专用 render 调用身份。每次业务请求前，先在 `127.0.0.1` 的当前 TCP 连接上用 `GET /health?challenge=…` 验证服务名、实例、PID 和随机挑战证明，通过后才在**同一连接**发 Bearer 与正文。这个握手不属于公开绘图动作。断线要重新握手。不要复制封存数据、记录令牌、把作者身份交给调用方，或用固定端口加明文密钥替代握手。

- 正常停止和重开同一个工作区保留公开工作区标识，进程实例会改变。刷新实例并验证后再继续查单。对照调用方原先记录的目标与运行号。
- [备份恢复](BACKUP.md)创建独立副本，换发 workspace_id 和本机 owner、render 身份。历史回执随副本保留。活动授权会撤销，连接与相关许可会禁用，确认模式回到每次确认且总闸暂停。原有目标、调用身份与外发批准不得直接沿用。恢复后先核对来源和历史，再由作者决定是否重新配置和批准。

## 只读找回、晚到图和异常

提交前将正文、幂等键、原目标和归属的世界、分支、事件、修订及使用位置落盘。`--save DIR` 可辅助保存。它要求一个尚不存在的新目录，先明文写 `order.json`（`key`、`body`），收到有效回执后再写 `accepted.json`（`key, id, release, http, state`，场景单还含 `target`）。不要上传这些文件。保存回执失败也可能已经受理。

在上述演示窗口只读核对已保存的单子可以用下列命令。只将 `body` 作为标准输入，不发送整份凭单。不用 `--save`、`--submit-only` 或 `--out`。下列命令适用于示例里的简单普通单。正式调用方应直接保留原始 JSON 字节，避免类型与数值精度在重编码中改变。

~~~powershell
$prior = Get-Content -LiteralPath (Join-Path $orderDir 'order.json') -Raw -Encoding utf8 | ConvertFrom-Json
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$prior.body | ConvertTo-Json -Compress -Depth 16 |
    & $py @render --lookup --body-stdin --key $prior.key --json
~~~

- 尚未拿到运行号就丢回执或超时，只读 `lookup`。404 表示当时未找到，409 可能是同键异文或目标变化，429 表示当前限制，503 表示暂不可用。保留原单核对，不换键补投。
- 已有运行号优先 `--status`。`queued/running` 时 `pending=true`，后台可有间隔地继续查。客户端超时、Ctrl+C 或调用方推进世界均不取消服务端订单。`can_retry=false`。
- `delivered` 才有 `ready=true`。核对 32 位小写十六进制运行号、发布版和场景原目标。仅接收单边 1–3200 像素、最多 16 MiB，摘要和尺寸都与原单一致的 PNG。验收后再核对世界、分支、事件、位置、修订。晚到或已被替换的图只归档，采用状态由调用方单独决定。
- `failed/rejected/unknown` 均停止自动领取。未知或 `pending_review` 先人工核账，尤其不要重试付费动作。历史缺图可能显示 `state=failed` 且 `recordedState=delivered`，领取可能返回 410。保留原单核对备份。
- CLI 退出码 0 表示该操作成功，2 为参数或正文问题，3 为实例、身份或通信问题，4 为 HTTP 拒绝，5 为未交付终态，6 为超时或中断，7 为回执、图片或保存校验失败。即使非零退出也检查 JSON 中已有的 `id`、`key`、`http`、`code` 和 `cause`。

## 独立 Mock LCA 演练

**建议先走[复测手册](TESTING.md)的准备段和 `protocol wire`、`protocol wait121`。** 测试会为本机测试副本配置独立的合成角色、材料、绑定与场景发布，覆盖五个动作、并发与幂等，也能注入 121 秒延迟和回执丢失，验证先推进世界、再只读找回并归档迟到图。只运行这两组也要先执行手册的准备段。不要让两组复用同一标签。

若要手动查看队列，先回到本页演示窗口的准备段。下面的 `--state` 创建独立模拟队列，和画室工作区同级。`--use-cli` 让模拟器走 Render 子进程，省略时默认使用公开 HTTP。全局参数在子命令之前。

~~~powershell
$mockDir = Join-Path (Split-Path $demo) ('mock-play-' + [guid]::NewGuid().ToString('N'))
$mock = @('-I','-B','-X','utf8','.\lca_sim.py','--state',$mockDir,'--atelier-home',$demo,'--use-cli')
$caps = & $py @mock capabilities | ConvertFrom-Json
$caps | ConvertTo-Json -Depth 5
& $py @mock state
~~~

初始本机入口可能只公布 `legacy`。此时只读查看能力即可，场景请求会被挡住。切勿为了示范切换日用发布或打开外发。只有作者已经在演示工作区准备好支持 `demo/main` 下图书馆和人物的本机场景发布，才继续下段。模拟器默认拒绝外发目标。

~~~powershell
if ($caps.target.mode -ne 'local' -or 'lca.scene/1' -notin $caps.schemas) {
    throw '该演示发布尚不能接场景单，请改走 TESTING.md 的隔离演练'
}
$slotKey = 'aisle-' + [guid]::NewGuid().ToString('N')
$sent = & $py @mock submit --event aisle --key $slotKey --lost-receipt | ConvertFrom-Json
if (!$sent.receipt_lost -or $sent.server_http -notin @(200,202)) { throw '未演练成功，请核对原单' }
& $py @mock advance --revision 4
& $py @mock lookup --key $slotKey
& $py @mock poll --key $slotKey
& $py @mock state
& $py @mock transport-log
~~~

`aisle` 是合成的图书馆第一人称 r3 样例。推进到 r4 后，迟到图不得替换当前槽位。若仍在处理中，只重复 `poll` 和 `state`。用原来的 `$mockDir` 和 `$slotKey` 重开可继续核对。`pause/resume` 控制模拟器提交，`adopt --key KEY --state pending|adopted|rejected` 记录模拟器自己的决定。不能据此宣称真实 LCA 已接入、作者已采用或世界事实已确认。
