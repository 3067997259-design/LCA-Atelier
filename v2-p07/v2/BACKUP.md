# 停机、备份、恢复和回退 · Atelier 3.3.0

本页只适用于 `D:\LCA-Atelier\v2-p07\v2` 和 `atelier-workspace-4` 备份。恢复按同一台 Windows 机器、同一个登录用户设计。仅重开工作请使用原启动器。恢复会产生不同的工作区身份。

## 1　先保存一份可核对的备份

1. 看「作品与记录」中的外发记录。遇到待核对先保留原单号。停止后续，等待正在处理的单据落盘。**未知不等于失败，不补投**。
2. 日用双击 [Stop-Atelier.cmd](Stop-Atelier.cmd)，再双击 [Backup-Atelier.cmd](Backup-Atelier.cmd)。演示双击 [Stop-Demo.cmd](Stop-Demo.cmd)，在本版 `v2` 目录的 PowerShell 中运行 `.\Demo.cmd backup --json`。每次备份会核对关库状态、草稿、执行快照、发布、记录、图像和登记过的原件，再读回副本。
3. 分开记下输出的绝对目录和 64 位清单 SHA-256。保留整个 `Atelier-日期-时间-短号` 目录，顶层应有 `manifest.json` 和 `atelier-v2`。日用默认在 `..\data\atelier-v2\backups`，演示在 `..\data\demo\backups`。不要使用 `.partial-` 临时目录，勿自行改清单或补文件。
4. 备份含图像、私有场景、文字和 Windows 保护的归档凭据 `credentials\archive.dpapi`。本机作者及领图凭据、供应商密钥库不随备份复制。**请私下保管，勿发给协作者。** 给 LCA 设计者的离线样例请用 [world-kit](world-kit/README.md)。程序、依赖和模拟调用方的独立队列另行保留。

## 2　预演到一个全新位置

在新开的 PowerShell 中执行。`$Snapshot` 填实际备份目录，`$Recorded` 填**制作备份时另存**的清单摘要。目标的父目录应存在，目标自身不能存在。请选择原库、旧库和备份以外的本机普通路径。不要用联接、符号链接或网络目录。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-p07\v2'
$Python = '..\.local\atelier-v2\runtime\python\python.exe'
$Snapshot = Read-Host '完整备份目录'
$Recorded = (Read-Host '备份时记录的清单 SHA-256').Trim().ToLowerInvariant()
$Restored = 'D:\LCA-Atelier\v2-p07\data\restored-copy'
$Preview = & $Python -I -B -X utf8 .\atelier2\migration.py --backup $Snapshot --to $Restored --json | ConvertFrom-Json
$Preview
if ($LASTEXITCODE -ne 0 -or !$Preview.ok -or $Preview.applied -or $Preview.manifestSha256 -cne $Recorded) {
    throw '预演或摘要核对失败。请核实目录、登录用户与备份，保留原库。'
}
```

核对目标、草稿、发布、记录数和字节数。预演不会创建目标目录。缺文件、摘要不符或读不出归档身份时，保留这份材料并找一份完整备份。不能从图像缺失推断供应商没有收件。

## 3　确认后再执行恢复

在同一终端执行。程序第二次核对清单、内容和恢复副本，最后才改名到目标路径。不会合并或覆盖已有库。

```powershell
if (!$Preview.ok -or !$Recorded -or $Preview.manifestSha256 -cne $Recorded) { throw '请先完成预演' }
$Copy = & $Python -I -B -X utf8 .\atelier2\migration.py --backup $Snapshot --to $Restored --sha256 $Preview.manifestSha256 --apply --json | ConvertFrom-Json
$Copy
if ($LASTEXITCODE -ne 0 -or !$Copy.applied -or !$Copy.externalPaused) { throw '恢复未完成，请检查上方信息' }
$env:ATELIER_V2_HOME = $Restored
.\atelier.cmd start
.\atelier.cmd diagnose --json
```

- 新库有独立 `restoredWorkspaceId`、新作者和调用方凭据。旧发布授权失效，连接、素材和评委授权停用，外发总闸暂停，恢复为逐次确认。即使来自演示库，恢复到自选目录后也请按**独立日用副本**管理。先核对历史，再考虑是否为新身份另行配置。
- 核对场景修订、原件、判词、来源和分支关系。旧单仍可查。原工作区专属的再次执行会因身份不符被拦截。可在恢复库打开已保存的场景，另建本机试跑。公开调用方重新读取能力和新目标。请勿拿旧授权、旧请求或旧凭据发起新单。
- 使用完在同一终端运行 `.\atelier.cmd stop`，再关闭终端。以后访问副本时，在本版 `v2` 目录新开终端，重新设置 `$env:ATELIER_V2_HOME = 'D:\LCA-Atelier\v2-p07\data\restored-copy'` 后再执行 `.\atelier.cmd start`。资源管理器双击仍走默认库。

## 4　重置演示与回退程序

停演示后双击 [Reset-Demo.cmd](Reset-Demo.cmd) 会保留整个历史演示库并为下次启动空出演示路径。旧演示内的备份也一起改了位置，请按新目录查找。日用不受影响。若只需回退工作流，在「版本」核对目标和授权，再切换既有发布。

程序回退请先正常停掉本版，再按原流程使用保留的 `D:\LCA-Atelier\v2-m31\v2` 和原配数据。P07 拒绝跨版开库。本工具不迁移旧版备份。切勿编辑标记、跨版本替换 SQLite 或复制凭据。
