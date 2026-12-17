# 备份与恢复画室

[五分钟操作卡](README.md) · [执行环境](NODETOOL.md) · [备份程序](atelier2/backup.py)

## 平时备份

1. 在画布里保存草稿。双击 [Stop-Atelier.cmd](Stop-Atelier.cmd) 停机，等已经接到的任务收尾。
2. 双击 [Backup-Atelier.cmd](Backup-Atelier.cmd)。看到「本机备份完成」后，记下窗口中的目录。每次运行新建一份，不会覆盖上一份。命令行入口为 `.\Backup-Atelier.cmd --json`。
3. 默认目录为 `D:\LCA-Atelier\data\atelier-v2\backups\Atelier-日期-时间-短号`。把**本次的整个目录**另存到自己保管的本机私有位置。留在原盘的副本无法防御整盘丢失。请同时留住当前 `v2` 和 `.local\atelier-v2\runtime` 的配套版本。

目录里有两项。`atelier-v2` 是可恢复的作者空间，包含 `atelier.sqlite`、`workspace.json`、`credentials` 和 `objects`。`manifest.json` 在作者空间外，列出文件 SHA-256、图和执行环境的锁摘要、在用版本及数量统计。这里只备份数据库中登记的原图与中间件。浏览器临时入口、导出副本、旧备份、其他文件和软件本身均不打包。自带示例色卡跟随 `v2` 保存。

**仅限本机原 Windows 用户。** 两个身份文件受 Windows DPAPI 保护。数据库和原图仍可直接读取。请勿分享或上传备份、清单和身份文件。保留相应画室版本和字体，执行环境变化后旧发布可能无法重新执行。

## 先恢复到新目录

下列步骤都保留原工作区。请始终只打开其中一份，同一身份下的两份独立历史一旦继续写入就会分叉。

1. 先停机。打开一份成功备份的目录，把其中 `atelier-v2` **整个文件夹复制**到新的本机私有位置，避免与已有文件夹合并。可在 `D:\LCA-Atelier\data` 下先建一个空的 `复核副本` 文件夹，复制后路径为 `D:\LCA-Atelier\data\复核副本\atelier-v2`。不要直接在备份目录上启动。
2. 在 `v2` 文件夹打开 PowerShell，修改第一行中的备份名称，按实际位置填写第二行。下面只读取副本和清单，逐件比对。只使用自己保存的原始备份。

```powershell
$Snapshot = 'D:\LCA-Atelier\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\data\复核副本\atelier-v2'
$Manifest = Get-Content -LiteralPath (Join-Path $Snapshot 'manifest.json') -Encoding UTF8 -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
if ($Manifest.format -ne 'atelier-workspace-1') { throw '无法识别这份清单' }
$Checked = 0
foreach ($Item in $Manifest.files.PSObject.Properties) {
    if ($Item.Name -cnotmatch '^(atelier\.sqlite|workspace\.json|credentials/(owner|render)\.dpapi|objects/[a-f0-9]{2}/[a-f0-9]{64}\.png)$') { throw '清单路径异常' }
    $Hash = Get-FileHash -LiteralPath (Join-Path $Restored $Item.Name) -Algorithm SHA256 -ErrorAction Stop
    if ($Hash.Hash -ne $Item.Value) { throw ('文件不一致 ' + $Item.Name) }
    $Checked++
}
if ($Checked -ne (4 + $Manifest.summary.objects)) { throw '清单文件数异常' }
"已通过 $Checked 个文件的复核"
```

3. 在**同一个 PowerShell 窗口**先执行以下命令。变量仅作用于当前窗口及其子进程。其他窗口和资源管理器双击仍指向默认工作区，不要混用。启动后观察右上角当前版本与旧草稿，在「运行记录」中核对历史原图。运行新任务会向这个副本写入数据。

```powershell
$env:ATELIER_V2_HOME = $Restored
.\Start-Atelier.cmd
.\Diagnose.cmd
```

4. 验证后在同一窗口运行 `.\Stop-Atelier.cmd`。确认停止后关闭该窗口。要让资源管理器日后默认打开恢复版，请先把原有 `data\atelier-v2` 手动改为一个未用过的保留名称，再将复核通过的文件夹复制到 `data\atelier-v2`。始终保持目标目录原先不存在。按操作卡双击启动并复核。要回到原空间，先停机，将这份副本改为其他保留名称，再把原目录改回 `atelier-v2`。不要在两份之间单独替换数据库、凭据或原图。

## 出错时

- 只关网页不会停机。提示工作区仍在使用或未完整关闭时，先正常启动、核对待确认的运行并正常停止。不要手动删除数据库旁的 `-wal`、`-shm`、`-journal` 或实例文件。
- 若工作区、原件或身份缺失，或签名、摘要不符，请保留现状，找到最近一份完整备份，按上文在旁边复核。程序不会自动重画或覆盖旧资料。
- 写入失败或突然断电可能留下 `.partial-` 开头的目录。这些目录没有完成最后的核验与改名，不能用于恢复。请先检查剩余空间和权限。
- 清单用于发现误拷、缺件和损坏。它不能证明来自他人的副本可信。请仅在自己控制的本地目录操作。
