# 独立复测

想自己体验功能，先用 [README 顶部操作卡](README.md)。下面是开发验收命令，全部使用新建的合成工作区。普通使用不需要 Playwright、系统 Python、Ruff、测试脚本或历史实验。

## 最短检查

从资源管理器双击 `Diagnose.cmd`。停机时检查私有程序、字体和示例色卡。运行时还会核验数据库、当前版本、执行图、发布校验原图及待核对单数。看到服务不可用请先回到[排查表](README.md)，不要直接重发订单。

以下命令适用于这个项目所在的 Windows x64 机器和 **PowerShell 7**。在新的 PowerShell 窗口中运行，所有环境变量只影响该窗口和子进程。先检查空间，按需要挑选下列测试。D 盘建议至少留出 6 GiB，保持足够内存。每次建新目录，勿重用上次结果或在作者目录里做故障注入。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-m24'
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$group = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-atelier-v2-review-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$work = (New-Item -ItemType Directory -Path (Join-Path '..\.local' $group)).FullName
$report = (New-Item -ItemType Directory -Path (Join-Path '..\runs' $group)).FullName
$env:TMP = $env:TEMP = (New-Item -ItemType Directory -Path "$work\tmp").FullName
$py = (Resolve-Path '.\.local\atelier-v2\runtime\python\python.exe').Path
Get-PSDrive C,D | Select-Object Name,Free
& $py -I -B -X utf8 '.\v2\runtime\nt\restore.py'
foreach ($case in 'test_bridge','test_topology','test_drawing') {
    & $py -I -B -X utf8 ".\v2\tests\$case.py" -v
}
```

第一项只校验执行环境。后三项应分别为 5、5、9 个测试通过，包括真实 NodeTool 调度、未选分支、候选越界、未命中路径的静态尺寸与文字容量、原始绘图和排版。不要带 `-O`，有些验收脚本需要 Python 断言。

## M2.4 与 M2.5 的验证

在上面的新目录中继续。开发依赖见下一节。只在未使用过的私有临时路径运行。所有名称下面的 `temp`、`out` 子目录必须原先不存在。命令从 `D:\LCA-Atelier\v2-m24` 执行。`probe_blank_google` 只打开空白正式配置页核对预填值，不输入密钥或提交。`probe_local_proxy` 用独立空库和合成凭据验证配置、重开和预演，不提交请求。`test_local_proxy` 只连回环的临时代理与证书，检查建隧道、TLS、鉴权顺序、图片、目录、拒绝与超时。其余付费路径使用特殊测试模式，连接器拒绝向外部地址发送。

~~~powershell
& $py -I -B -X utf8 .\v2\tests\test_gemini.py -v
python -B -P -X utf8 .\v2\tests\test_local_proxy.py -v
python -B -P -X utf8 .\v2\tests\probe_local_proxy.py --temp "$work\proxy" --out "$report\proxy" --port 19187
python -B -P -X utf8 .\v2\tests\probe_gemwire.py --temp "$work\selfG" --out "$report\selfG"
python -B -P -X utf8 .\v2\tests\probe_blank_google.py --temp "$work\empty" --out "$report\empty" --port 19049
python -B -P -X utf8 .\v2\tests\probe_native_cli.py --temp "$work\first" --out "$report\first" --port 19041
python -B -P -X utf8 .\v2\tests\probe_native_policy.py --temp "$work\policyG" --out "$report\policyG" --port 19043
python -B -P -X utf8 .\v2\tests\probe_examples.py --temp "$work\examples" --out "$report\examples" --port 19048
python -B -P -X utf8 .\v2\tests\probe_compose.py --temp "$work\compose" --out "$report\compose" --port 19044
python -B -P -X utf8 .\v2\tests\probe_compose.py --temp "$work\skills" --out "$report\skills" --port 19045 --case skills
python -B -P -X utf8 .\v2\tests\probe_boundaries.py --temp "$work\edges" --out "$report\edges" --port 19046
python -B -P -X utf8 .\v2\tests\probe_native_orders.py --temp "$work\slow" --out "$report\slow" --port 19042 --seconds 121
python -B -P -X utf8 .\v2\tests\probe_boundaries.py --temp "$work\ttl" --out "$report\ttl" --port 19047 --case expiry
foreach ($case in 'shapes','directory','reference','rewrite','response','boundary') {
    python -B -P -X utf8 .\v2\tests\probe_gempeer.py --temp "$work\$case" --out "$report\$case" --port 19070 --suite $case
}
~~~

首次 CLI 开始于空白图，目录 0、文字 0、原生生图 1。`slow` 真实等 121 秒以上，`ttl` 用真实挂钟跨过十分钟预演期限。`selfG` 是接收器自测，单列。每组 `checks.json` 对照各步累计数，`peer/requests.json` 与 `peer/events.jsonl` 由独立接收器生成，`canary.json` 与 `thoughts.json` 是凭据及隐藏片段检查。每个成功和失败的测试都可能留下临时私有资料。先检查归属、进程与端口，再清理自建临时工作区。日用库不参与。

## 磁盘较少时

上面的单组测试只建立新的临时工作区。旧版的全回归包含内置磁盘预检；空间不足时不要改小旧脚本阈值。`tests/legacy_run.py` 提供新的分批控制器，有独立工作副本、资源限制、断言与清退记录。仅用于本仓库的 Windows 合成验证，需要上一级项目保存的两个旧版程序和运行库。每次只运行一个批次，夹具不得指向旧工作区。示例如下，沿用开头独立的 `$group`、`$work` 和 `$report`。

~~~powershell
New-Item -ItemType Directory -Path "$work\legacy","$report\legacy"
python -B -P -X utf8 .\v2\tests\legacy_run.py --group $group --suite mark --tag checkmark
~~~

实际批次、端口、独立核验器、磁盘余量和故障复测都在本轮存档的工程交接中。该目录不参与日用启动。

## 模型管理与外发 · 仅限回环

沿用前面的 PowerShell 窗口。宿主机测试用 Python 3.13、Pillow 12.1.1、cryptography 46.0.5，用于生成独立临时 HTTPS 服务和证书。浏览器脚本还用 Playwright 1.63.0 和本机标准路径的 Chrome。日用产品不会启动这些服务。**禁止在测试中填入真实密钥、真实地址或私人素材。** 独立收件器会保存测试提示词、摘要、短码及图片。`ATELIER_TEST_CA` 仅由测试脚本设置在使用专用测试空间的子进程里，不能在主工作区启用。脚本全部使用新的、未使用过的输出目录。

```powershell
& $py -I -B -X utf8 '.\v2\tests\test_transport.py' -v
python -B -P -X utf8 '.\v2\tests\test_provider_lab.py' --temp "$work\self" --out "$report\self"
python -B -P -X utf8 '.\v2\tests\probe_model_canvas.py' --temp "$work\model" --out "$report\model" --port 18832
python -B -P -X utf8 '.\v2\tests\probe_model_steps.py' --temp "$work\steps" --out "$report\steps" --port 18832
python -B -P -X utf8 '.\v2\tests\probe_model_pending.py' --temp "$work\pending" --out "$report\pending" --port 18832 --seconds 93
python -B -P -X utf8 '.\v2\tests\probe_model_recovery.py' --temp "$work\recovery" --out "$report\recovery" --port 18832
python -B -P -X utf8 '.\v2\tests\probe_author3.py' --temp "$work\author" --out "$report\author" --port 18820 --peer-port 18821
python -B -P -X utf8 '.\v2\tests\probe_policy.py' --temp "$work\policy" --out "$report\policy" --port 18833
python -B -P -X utf8 '.\v2\tests\probe_models.py' --temp "$work\orders" --out "$report\orders" --port 18831 --seconds 93
python -B -P -X utf8 '.\v2\tests\probe_multimodal.py' --temp "$work\multi" --out "$report\multi" --port 18811
python -B -P -X utf8 '.\v2\tests\probe_client3.py' --temp "$work\client" --out "$report\client"
```

| 证据 | 预期 |
| --- | --- |
| `self`、`test_transport` | 收件器不导入画室，自己解析 HTTP 与表单。传输层单测包括纯本地解析、模拟 DNS 与超时、响应、图片和凭据过滤，不向公网发送 |
| `model`、`steps` | 实际浏览器配置连接、手填未知模型、拖线、切回 CLI 编辑、原件下载、重开和授权。分段画布另测停在文字、固定、换预设、导入两个版本、反序和撤权 |
| `pending`、`recovery` | 先只配置文字节点，分步试跑后重启，再固定文字并配置绘图。等待 93 秒期间编辑另存新修订，旧图仍标原修订。另测正式模式只预演 0 外发、隔离服务断流待核对、从历史找回较早的成功试跑、无新增请求发布及撤权 |
| `author` | Windows 隐藏输入和专用管道、从空白用命令搭图、发布和下载。仅使用脚本生成的模拟值 |
| `policy` | 未选分支不计次，缺失覆盖不得发布。同一手动确认并发只获准一次。轮换与停用后旧授权失效。错误证书、同名改址和生产模式误用测试材料均被拦下 |
| `orders` | 真正等待超过 90 秒。慢单在 A，切到 B 后新单先到，再回 A，20 份重复请求只 1 份新受理，12 个不同键争最后 1 次只通过 1 个 |
| `multi` | 使用 18811、18812、18813。独立文字和绘图接收器逐次核对实际输出、结构化错误、冻结、参考字节顺序。合成库中原件损坏时上游文字和下游绘图都不发 |
| `client` | 单独测客户端在画室不在线时的行为和调用参数。含事件推进、慢单和错误矩阵的完整演练见本次交接报告 |

证据中供方统计的 `received` 计收到的动作，`accepted` 计模拟受理。按 `chat`、`generations`、`edits` 分项看实际发出什么。HTTP 202 是画室接单，不能代替供方收件。测试用 CA 没有导入系统证书库。若失败，先确认实例归属、原工作区路径和是否有未决动作。测试脚本不能指向日用库。

## 从新副本走完整 GUI 和 CLI

使用机器上已有的 **系统 Python 3.13**、Playwright 1.63.0、Pillow 12.1.1 及 `C:\Program Files\Google\Chrome\Application\chrome.exe`。与画室的私有解释器分开。执行期间不要启动另一个使用相同测试端口的程序。继续在上面的窗口中执行。

```powershell
python -B -P -X utf8 '.\v2\tests\browser_accept.py' --temp "$work\desktop" --out "$report\desktop" --port 18757 --width 1440 --height 900 --cases all
Get-Content "$report\desktop\results.json" -Raw | ConvertFrom-Json | Select-Object ok,tag,viewport,page_errors,blocked_hosts
```

- 单一测试可改 `--cases` 为 `basic`、`edit`、`build`、`compose` 或 `interact`，每次同时换未使用的 `--temp` 和 `--out`。`all` 在同一新工作区依次走五项。服务端口 18757。
- 脚本复制程序和私有运行库到空目录，副本没有测试、历史报告或开发数据库。从无关工作目录调用真实 `.cmd`，入口使用 `--no-browser` 生成一次性文件交给空白 Chrome 配置。它不调用桌面默认浏览器。`results.json` 记录结论，`events.jsonl` 记录过程，`*.run.json` 保留实际工作流、端口、原件摘要和回执。
- 用 `A.png`、`B.png`、`A-again.png` 对照装裱。V1 与切回的 V1 应同字节，V2 只改变外框。新输入换末位短码应只影响底部文字区。脚本还检查新旧键、草稿与发布隔离、10 轮双向编辑、从空白搭图、三节点替换、原票复用、全拒无交付、选片后署名、缓存损坏与重新登录。
- 下面每行均为单独一轮副本。可按需分次执行。`probe_lifecycle` 要求 18763 可用，检查多启动、服务定位文件临时丢失、队列压力和停机排空。其余脚本分别覆盖小屏与误操作、参考素材与自选校验、上下文顺序与多组评审，以及服务断开后保存和找回未提交画布。

```powershell
python -B -P -X utf8 '.\v2\tests\probe_canvas.py' --temp "$work\layout" --out "$report\layout" --port 18762
python -B -P -X utf8 '.\v2\tests\probe_lifecycle.py' --temp "$work\life" --out "$report\life" --port 18763
python -B -P -X utf8 '.\v2\tests\probe_assets.py' --temp "$work\assets" --out "$report\assets" --port 18764
python -B -P -X utf8 '.\v2\tests\probe_semantics.py' --temp "$work\sem" --out "$report\sem" --port 18765
python -B -P -X utf8 '.\v2\tests\probe_files.py' --temp "$work\files" --out "$report\files" --port 18766
```

## 只测独立 HTTP 客户端和命令行

这两项需要服务。请在新窗口重新执行最上方的初始化，再运行下方完整块。通过 `ATELIER_V2_HOME` 定位全新测试库，结束后恢复该窗口的设置。不会向日常作者数据库发起发布。

```powershell
$prevHome = $env:ATELIER_V2_HOME
$prevPort = $env:ATELIER_V2_PORT
$env:ATELIER_V2_HOME = Join-Path $work 'api-home'
$env:ATELIER_V2_PORT = '18744'
try {
    .\v2\Start-Atelier.cmd --no-browser --json | ConvertFrom-Json | Select-Object ok,pid,url
    & $py -I -B -X utf8 '.\v2\tests\probe_public.py' --out-dir "$report\public" --expect-release V1
    & $py -I -B -X utf8 '.\v2\tests\probe_cli.py' --out-dir "$report\cli" --publish
} finally {
    try { .\v2\Stop-Atelier.cmd --json } finally {
        $env:ATELIER_V2_HOME = $prevHome
        $env:ATELIER_V2_PORT = $prevPort
    }
}
```

`public\probe.json` 检查同键并发、错误身份、跨站写入和原图。`cli\cli.json` 检查增删、接断、布局、导入导出、整段替换、发布和回切。客户端返回同一张图只能证明结果相同，运行次数另用下面的并发探针确认。

## 竞态、历史、故障和备份

这些命令使用上文的 `$py`，每个脚本默认在 `.local` 及 `runs` 下创建独立的带时间戳组。**一次跑一个**，确认余量。保留控制台给出的验收目录。不要引用旧报告目录或把故障工具对准已有工作区。

```powershell
& $py -I -B -X utf8 '.\v2\tests\test_commit.py'
& $py -I -B -X utf8 '.\v2\tests\test_intake.py'
& $py -I -B -X utf8 '.\v2\tests\test_panel.py'
& $py -I -B -X utf8 '.\v2\tests\probe_backup.py'
& $py -I -B -X utf8 '.\v2\tests\probe_upgrade.py'
python -B -P -X utf8 '.\v2\tests\probe_backup.py' --external
python -B -P -X utf8 '.\v2\tests\probe_action_faults.py'
python -B -P -X utf8 '.\v2\tests\probe_action_faults.py' --boundary
python -B -P -X utf8 '.\v2\tests\probe_action_faults.py' --case disable_sending
& $py -I -B -X utf8 '.\v2\tests\probe_races.py'
& $py -I -B -X utf8 '.\v2\tests\probe_faults.py'
```

| 测试 | 核对内容 |
|---|---|
| `test_commit` 和 `test_intake` | 对隔离进程内正式服务的 SQLite 事务注入异常，分别测试提交前、提交后、持续异常、未确认受理与并发旧键。不能当作物理断电测试 |
| `test_panel` | 随机顺序、同分、阈值、旧批次归属、缺件及候选原图重算。程序像素评委不具有真人或模型审美 |
| `probe_upgrade` | 端口 18815，需保留同级原版程序及配套运行库。只在新库构造旧稿、发布和历史，实测升级中断、重复打开、恢复与身份核验 |
| `probe_backup` | 端口 18816、18817，实际停机备份，同一 Windows 账户恢复至新位置，测试写入中断、旧件损坏、动作账本回退与密钥重绑 |
| `probe_action_faults` | 端口 18818、18819。只在合成副本中验证强制中止、发送边界、停止、撤权与本地归档故障。所有联网替身只接受临时测试凭据 |
| `probe_races` | 端口 18753，真实执行进程外部计数，暂停一笔 V1 的绘制让 V2 先切换，同键并发和跨版本领取 |
| `probe_faults` | 端口 18751、18752，隔离副本内验证授权范围、占用端口、错位服务、丢件、素材替换与工作中断 |

所有实测只适用于本版 Windows 单机、合成材料和受限节点。脚本结束会尝试停服务。若失败，先核对报告中的副本根目录，在那一份 `v2` 下运行 `Diagnose.cmd` 和 `Stop-Atelier.cmd`。使用自定义 `ATELIER_V2_HOME` 的测试须指向本次隔离目录。退出后确认监听端口、PID 和启动时间，再清理属于本次测试的独立临时目录。测试库同样有私有身份，勿分享。保留日常的 `.local\atelier-v2\runtime` 和 `data\atelier-v2`。
