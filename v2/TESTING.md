# 独立复测

想自己体验功能，先用 [README 顶部操作卡](README.md)。下面是开发验收命令，全部使用新建的合成工作区。普通使用不需要 Playwright、系统 Python、Ruff、测试脚本或历史实验。

## 最短检查

从资源管理器双击 `Diagnose.cmd`。停机时检查私有程序、字体和示例色卡。运行时还会核验数据库、当前版本、执行图、发布校验原图及待核对单数。看到服务不可用请先回到[排查表](README.md)，不要直接重发订单。

以下命令适用于这个项目所在的 Windows x64 机器和 **PowerShell 7**。在新的 PowerShell 窗口中运行，所有环境变量只影响该窗口和子进程。先检查空间，按需要挑选下列测试。D 盘建议至少留出 6 GiB，保持足够内存。每次建新目录，勿重用上次结果或在作者目录里做故障注入。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier'
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$group = [datetime]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-atelier-v2-review-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$work = (New-Item -ItemType Directory -Path (Join-Path '.local' $group)).FullName
$report = (New-Item -ItemType Directory -Path (Join-Path 'runs' $group)).FullName
$env:TMP = $env:TEMP = (New-Item -ItemType Directory -Path "$work\tmp").FullName
$py = (Resolve-Path '.\.local\atelier-v2\runtime\python\python.exe').Path
Get-PSDrive C,D | Select-Object Name,Free
& $py -I -B -X utf8 '.\v2\runtime\nt\restore.py'
foreach ($case in 'test_bridge','test_topology','test_drawing') {
    & $py -I -B -X utf8 ".\v2\tests\$case.py" -v
}
```

第一项只校验执行环境。后三项应分别为 5、5、9 个测试通过，包括真实 NodeTool 调度、未选分支、候选越界、未命中路径的静态尺寸与文字容量、原始绘图和排版。不要带 `-O`，有些验收脚本需要 Python 断言。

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
& $py -I -B -X utf8 '.\v2\tests\probe_races.py'
& $py -I -B -X utf8 '.\v2\tests\probe_faults.py'
```

| 测试 | 核对内容 |
|---|---|
| `test_commit` 和 `test_intake` | 对隔离进程内正式服务的 SQLite 事务注入异常，分别测试提交前、提交后、持续异常、未确认受理与并发旧键。不能当作物理断电测试 |
| `test_panel` | 随机顺序、同分、阈值、旧批次归属、缺件及候选原图重算。程序像素评委不具有真人或模型审美 |
| `probe_backup` | 端口 18760，实际停机备份，同一 Windows 账户恢复至新位置，测试写入中断和旧件损坏 |
| `probe_races` | 端口 18753，真实执行进程外部计数，暂停一笔 V1 的绘制让 V2 先切换，同键并发和跨版本领取 |
| `probe_faults` | 端口 18751、18752，隔离副本内验证授权范围、占用端口、错位服务、丢件、素材替换与工作中断 |

所有实测只适用于本版 Windows 单机、合成材料和受限节点。脚本结束会尝试停服务。若失败，先核对报告中的副本根目录，在那一份 `v2` 下运行 `Diagnose.cmd` 和 `Stop-Atelier.cmd`。使用自定义 `ATELIER_V2_HOME` 的测试须指向本次隔离目录。退出后确认监听端口、PID 和启动时间，再清理属于本次测试的独立临时目录。测试库同样有私有身份，勿分享。保留日常的 `.local\atelier-v2\runtime` 和 `data\atelier-v2`。
