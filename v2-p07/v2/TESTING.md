# 第七版 · 在独立工作区复测

只想亲手体验，请看[作者操作卡](CARDS.md)。双击 **Start-Demo.cmd** 即可。演示只需产品自带的本机绘制，双击 **Stop-Demo.cmd** 正常退出，**Diagnose-Demo.cmd** 可核对状态。关闭网页后服务仍在。日用入口和备份恢复另见 [README](README.md) 与[恢复说明](BACKUP.md)。

下列命令供开发复核。所有输入均为新建的合成材料，测试不接 LCA，也不需要填写真实 API Key。浏览器操作由独立代理通过真实控件完成，盲评题中的提交为合成选择。作者是否认可画质、是否采用均留给作者决定。

## 准备一次全新测试

在本仓库的 Windows 主机上，用新的 **PowerShell 7** 窗口运行。请先确认 P07 私有运行库已安装，使用仓库根目录和产品的原始层级。需要仓库内的合同、样例和需求文档。离线测试不需要桌面浏览器。涉及服务的脚本使用 `127.0.0.1` 以及独立端口。被系统沙箱阻止时会中止，不能借用正在运行的画室。

~~~powershell
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath 'D:\LCA-Atelier'
$repo = (Get-Location).Path
$product = Join-Path $repo 'v2-p07\v2'
$py = (Resolve-Path -LiteralPath "$repo\v2-p07\.local\atelier-v2\runtime\python\python.exe").Path
$run = [DateTime]::UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'") + '-atelier-v2-p07-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$work = Join-Path $repo ".local\$run"
$report = Join-Path $repo "runs\$run"
if ((Get-PSDrive -Name D).Free -le 3GB) { throw '请先在 D 盘留足运行和临时空间' }
foreach ($folder in @($work,$report)) {
    New-Item -ItemType Directory -Path $folder | Out-Null
    New-Item -ItemType Directory -Path "$folder\qa" | Out-Null
}
$env:TEMP = $env:TMP = (New-Item -ItemType Directory -Path "$work\qa\temporary").FullName
$env:ATELIER_V2_HOME = "$work\qa\unused"
$env:PYTHONDONTWRITEBYTECODE = '1'
function Invoke-AtelierP07Qa {
    param([string]$Test, [string]$Tag, [string[]]$Options = @())
    if ($Test -notin @('world','legacy','probes','models','protocol','lifecycle','save','client','cold','walk','holdout','h02','x2','browser')) {
        throw '不支持的测试名'
    }
    & $py -I -B -X utf8 "$product\tests\p07_qa_$Test.py" --run $run --tag $Tag @Options
    if ($LASTEXITCODE -ne 0) { throw "复测未通过，请保留本组记录 $report\qa\$Tag" }
}
Write-Output $report
~~~

每段可分别执行。保持同一组内的步骤顺序。每个新实验使用从未使用的 `Tag`。同一组的后置检查器必须沿用前一步的 `Tag`。测试期间请勿改动程序或同时占用相同端口。脚本只允许分配的回环地址，常用范围为 19360 至 19399。下面串行使用 19360，部分组还会检查后续端口。如有冲突，可在有服务的命令末尾用 `--port` 指定 19360 至 19396 之间的空闲起始端口，并预留后续三个端口。

## 优先复核

~~~powershell
Invoke-AtelierP07Qa world kit @('--copy')
Invoke-AtelierP07Qa legacy offline @('--suite','offline')
Invoke-AtelierP07Qa save saved
$pwsh = (Get-Command pwsh -CommandType Application | Select-Object -First 1).Source
Invoke-AtelierP07Qa client samples @('--pwsh',$pwsh)
Invoke-AtelierP07Qa protocol wire @('--case','public')
Invoke-AtelierP07Qa protocol wait121 @('--case','delayed')
Invoke-AtelierP07Qa protocol mix @('--case','mixed-after')
Invoke-AtelierP07Qa lifecycle draining
~~~

- `world` 仅需 Python 标准库。首次在该组下用 `--copy` 建立独立的 `$report\world-kit`，之后换标签并去掉 `--copy`。检查器在另一中文空目录重开，逐项核对起始合同、事实、拒绝用例、丢弃和暂停恢复。证据在 `$report\qa\world-kit\verification.json`。分发包自测可在包目录直接运行 `python -I -B -X utf8 check.py`。
- `offline` 依次覆盖图执行、分支及节点类型、绘制、协议处理、连接配置、审查回归、回执和恢复。每个驱动独立启动，`inherited.json` 按文件和单测列出结果。
- `saved` 走实际 `Render.cmd --save`。受理后 legacy 留五个回执字段，场景单另保留 `target`。复用目的目录必须在发送前被拒。遗失回执只凭原正文和原键查证。
- `samples` 运行 [CLIENT.md](CLIENT.md) 中经摘要固定的五段 PowerShell 示例，只把默认路径改到本组隔离副本和工作区。先核对普通单仅一份和 PNG 摘要，再在本机合成发布上验证模拟器只读找回及迟图归档。示例改动后须先审阅内容再更新测试中的摘要。
- `wire` 使用独立 HTTP 客户端、Render CLI 和模拟调用方，覆盖能力查询、提交、只读核对、状态和 PNG。核对并发同键、异文冲突、场景资产、普通文本、陈旧目标、发布切换、回滚以及原件缺失。`wait121` 在本机注入 121 秒延迟和丢回执，另起调用进程推进一幕，原图迟到只归档。`mix` 检查草案字段不会降级混入 RC1。
- `draining` 验证并发启动、描述文件丢失、队列压力、关停中再次启动、原进程退出以及旧客户端对新进程失效。故障只注入本组临时库。

## 真实控件与冷启动

使用本机测试用的 Python 3.13 Playwright 1.63.0 及配套的 Chromium headless shell build 1234。脚本只读本机已有开发包和浏览器可执行文件，按轮次创建新的 D 盘用户配置，不接管任何现有浏览器。缺少开发依赖时应记录该项未测，普通使用不依赖这些组件。

~~~powershell
Invoke-AtelierP07Qa cold reopen
Invoke-AtelierP07Qa walk second @('--size','wide','--replay','h02')
Invoke-AtelierP07Qa h02 second
Invoke-AtelierP07Qa x2 blind @('--case','ui')
Invoke-AtelierP07Qa x2 abstain @('--case','extended')
~~~

`cold` 由真实 `Start-Atelier.cmd --no-browser --json` 和自动化专用启动页进入空库。操作者按[操作卡](CARDS.md)重放 H01 固定题，先在 1366×768 从空白录入两个人及护栏，触发负数报错后更正，直出和切换受审工作流，检查兜底原稿、只复评和只汇总。核验停机再开后原票、原稿、旧修订以及复评来源。随后改用 1680×960，在同一项目完成 GUI r6、CLI r7、GUI r8，并从 CLI 读取每次修订。共四个新进程与四个新浏览器配置。`G2.json`、`H01.json`、截图和 `events.jsonl` 共同核对。该隔离测试不启动用户的默认日用库或演示库。

H02 使用另一组事先固定的数据，核对观察者不可见、未知值、物件与颜色对照、并排原稿、匿名选择，以及 GUI 未保存编辑与 CLI 写入冲突后的复制和回读。从历史单更换观察者并缩小可见范围后，原单关联的预演应被拒绝。点「独立试跑设置 → 解除原单关联」后，按当前修订重新预演。`H02.json` 记录像素检查与前后历史。单独重放 H01 可用下面两行。

~~~powershell
Invoke-AtelierP07Qa walk first @('--size','laptop','--replay','h01')
Invoke-AtelierP07Qa holdout first
~~~

`tests\p07_qa_recipes` 存放两套静态控件操作，每套重放前检查摘要。脚本不支持从外部网址加载操作。`x2` 在浏览器或作者 CLI 中核对未作答保存、重新打开、揭晓、无选择情形和分母。其测试选择不能计入真实作者判断。

## 旧版兼容和模型回环

隔离驱动使用 Windows 上现有 Python 3.13 的开发包目录。临时 HTTPS 证书和收件器需要本地 `cryptography`，不安装到系统信任库。服务进程与对端均只用合成数据和本次新目录。演练中会真的在本机发出请求，模型回复内容由本地程序构造，不能作为真实供应商兼容证明。

~~~powershell
Invoke-AtelierP07Qa legacy loop @('--suite','loop')
Invoke-AtelierP07Qa probes peers @('--suite','receivers')
Invoke-AtelierP07Qa probes clients @('--suite','clients')
foreach ($case in @('limits','receipt','directory','proxy','transition','native-cli','structure','skills','examples','native-policy','policy','gemini-rewrite','dual-current')) {
    Invoke-AtelierP07Qa models "m-$case" @('--case',$case)
}
~~~

| 组别 | 核验点 |
|---|---|
| `loop` | 本地代理与 TLS。集成单测用发送函数替身核对参考图、授权、盲评、账目、RC1 与批量中断。独立收件另测 |
| `peers`、`clients` | 两种独立收件器自测、Render 客户端、公开 HTTP 及作者 CLI 兼容 |
| `limits`、`receipt` | 未试跑的外发分支不得发布，手动范围优先，禁止漏确认、复用过期素材权限或发送已改 Skill |
| `directory` | 目录只在确认和修订匹配后发出，错票不能取消、重开不复用已用票、停用连接不发出 |
| `proxy` | 两种协议分别验证 CLI 直连切换到显式本机代理，再从显式代理切回直连。核对保存后的状态和目录预览，收件器应收零条 |
| `transition` | 图片按实际尺寸落档，要求了比例才提示偏差。切回历史版本不能恢复已用额度，原单仍可核对和领图 |
| `native-cli`、`structure`、`skills`、`examples` | 空图构造、字段和枚举、上下游约束、写作提示修订、CLI 示例 |
| `native-policy`、`policy`、`gemini-rewrite` | 隔离授权、条件路线、文字改写、目录与图像动作分账 |
| `dual-current` | 两个独立收件器，文字与图片分别计数。自定义文生图模型明确不接参考图，编辑模型声明最多两张。验证素材版本、撤销权限、损坏原件及不携带历史的导入 |

选测 `Invoke-AtelierP07Qa models expires @('--case','expiry')` 需要实际等待十分钟以上。它在不修改时钟的条件下等预演过期，验证原票不能再发送。其余 `--case` 选项中有旧协议专用探针，判据可能已经过时。例如旧探针要求拒绝非预期图像尺寸或拒绝重新激活已用完额度的路由。当前分别核对实际尺寸与提示、剩余额度和外发次数。历史测试失败要单列，不得据替代用例通过直接判为原测试通过。

## 批次确认与独立收件

接着上面的准备段，单独使用 19336 起的空闲本机端口。先核对 D 盘临时目录与报告位置。每次复测使用新的 `$run`。本组以两个回环协议分别充当导演与图片编辑器，先拒绝八种缺确认、审批或预算不符的请求并核对零收件。再经 CLI 启动两份候选，各发一文一图。重启后仍是同一批，重复使用批准值会被拒绝。

~~~powershell
$sandbox = (New-Item -ItemType Directory -Path "$work\review").FullName
$evidence = (New-Item -ItemType Directory -Path "$report\review").FullName
& $py -I -B -X utf8 "$product\tests\p07_batch_consent.py" --port 19336 --temp "$sandbox\batch" --out "$evidence\batch"
if ($LASTEXITCODE -ne 0) { throw '请保留批次核对记录' }
Get-Content -Encoding utf8 -Raw "$evidence\batch\batch.json"
~~~

## 取证、停机与清理

- 每组 `program.json` 对执行代码及非 Markdown 资源取摘要，排除 `tests` 和 `guide`。`events.jsonl` 记录启动、结束和程序是否变化。独立 W1 使用自己的文件清单。`model.json` 汇总回环组，`probes.json` 汇总兼容探针。单独出现 `finish` 只说明收尾执行过，须同时看命令退出码及对应结论文件。
- 完整清单还包括场景、连续镜头、资产、评审、备份、级联恢复及桌面入口专用的 `p07_*.py`。各有专属隔离要求和参数。按本轮交接证据中的对应入口复核。旧 `legacy_*.py` 及依赖旧副本的注入脚本保留供比对，不能直接拿旧工作目录运行。
- 请保留 `$report`。`$work` 只用于本次合成运行，其中包括临时私钥、模拟授权、浏览器资料及试跑库，不要共享。若脚本中断，先核对本次专属路径、测试端口、PID 与创建时刻再停止对应测试进程。确认退出和端口释放后方可清理本次临时目录。不要按通用进程名结束进程，不要拿日用或演示库做故障实验。
