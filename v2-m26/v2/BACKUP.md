# M2.6 工作区备份与恢复指南

[画室操作卡](README.md) · [命令行参考](CLI.md) · [备份程序](atelier2/backup.py) · [恢复程序](atelier2/migration.py)

M2.6、M2.4、M2 与首版分别使用各自的程序、运行库和工作区。首次使用 M2.6 可以直接打开空工作区，**无需迁移**。

| 项目 | M2.6 | 首版 M0/M1 |
|---|---|---|
| 启停、诊断与备份脚本 | `D:\LCA-Atelier\v2-m26\v2\` | `D:\LCA-Atelier\v2\` |
| 运行库 | `D:\LCA-Atelier\v2-m26\.local\atelier-v2\runtime\` | `D:\LCA-Atelier\.local\atelier-v2\runtime\` |
| 默认作者空间 | `D:\LCA-Atelier\v2-m26\data\atelier-v2\` | `D:\LCA-Atelier\data\atelier-v2\` |

历史版本中，M2 位于 `D:\LCA-Atelier\v2-m2\v2`（端口 18840），M2.4 位于 `D:\LCA-Atelier\v2-m24\v2`（端口 18940），首版位于 `D:\LCA-Atelier\v2`（端口 18740）。M2.6 默认端口为 18950。若只需带入单份工作流草稿，可按[操作卡 B](README.md)导出便携图文件后再逐项重绑。

恢复整个库必须使用已停机的完整备份和全新目标目录。M2.6 启动入口会校验 `edition.m26`，拒绝直接打开旧版目录，也拒绝接管继承自旧版的 `ATELIER_V2_HOME`。不要手工复制版本标记文件或跨版本混放数据库。

**仅限原电脑、原 Windows 登录用户下执行备份与恢复。** `credentials\owner.dpapi` 与 `credentials\render.dpapi` 受本机 DPAPI 保护。备份目录内包含可读图片、提示词、供应商配置、费用记录与历史正文，应存放在私有位置，不要上传、转交或公开截图；也不要把任何密钥写入工作流、文本、文件名、备注或命令行。

## 日常备份

1. 保存全部草稿；若启用了真实模型连接，先确认进行中和待查订单状态，必要时停用连接。双击 `D:\LCA-Atelier\v2-m26\v2` 下的 [Stop-Atelier.cmd](Stop-Atelier.cmd) 等待停机完成（关闭浏览器页面等于断开视图，无法停止后台进程或取消已发出请求）。
2. 双击同目录的 [Backup-Atelier.cmd](Backup-Atelier.cmd)，或执行 `.\Backup-Atelier.cmd --json` 取得备份目录路径与 `manifestSha256`。每次备份都会建立独立子目录。
3. 将整个 `backups\Atelier-日期-时间-短号` 文件夹另存到独立私有介质，并保留配套程序与运行库。

M2.6 `backup.py` 生成格式为 `atelier-workspace-3` 的备份，顶层包含 `manifest.json` 和 `atelier-v2` 目录。清单记录文件 SHA-256、发布锁、各类记录计数与版本摘要。工作区副本包含数据库、`workspace.json`、作者与调用方身份文件、登记的交付 PNG、候选和中间图、上游原件、各版素材及来源记录、语义实体与绑定、盲评与实验记录。任一登记原件缺失或摘要异常都会中止备份。

**供应商密钥、外发权限凭据目录 `provider-vault`、启动页、临时文件、导出副本、游离文件及旧备份均不随备份复制。** 不要手工复制运行中的工作区，也不要拼装不同时间点的密钥目录、数据库和图片。

## 恢复到全新目录

M2.6 `migration.py` 支持从完整的 `atelier-workspace-1`、`atelier-workspace-2` 和 `atelier-workspace-3` 备份恢复到全新空路径，并自动将旧结构升级到 Schema v3。原有源库与备份均保持只读。目标目录已存在、位于其他工作区或备份内部、或使用旧版路径时都会被拒绝。

在 `D:\LCA-Atelier\v2-m26\v2` 打开 PowerShell，先填写备份目录与尚不存在的新目标目录（父目录需预先存在），执行只读预演：

```powershell
$Snapshot = 'D:\LCA-Atelier\v2-m26\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\v2-m26\data\本机复核副本'
$Py = '..\.local\atelier-v2\runtime\python\python.exe'
$Tool = '.\atelier2\migration.py'
$Preview = & $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --json | ConvertFrom-Json -ErrorAction Stop
if ($LASTEXITCODE -ne 0 -or !$Preview.ok) { throw $Preview.error }
$Preview | Format-List sourceSchema,schema,active,epoch,drafts,releases,runs,objects,originals,manifestSha256,destination
```

检查来源 Schema 版本、草稿、发布、运行、原件计数和 `manifestSha256`（若备份时另存了清单摘要，先比对一致）。确认无误后，在同一窗口加上 `--sha256` 和 `--apply` 执行恢复：

```powershell
$Copy = & $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --sha256 $Preview.manifestSha256 --apply --json | ConvertFrom-Json -ErrorAction Stop
if ($LASTEXITCODE -ne 0 -or !$Copy.ok -or !$Copy.applied) { throw '恢复未完成，请查看上方输出' }
$Copy | Format-List sourceSchema,schema,active,epoch,drafts,releases,runs,objects,originals,restoredWorkspaceId,destination
```

恢复过程按清单复制文件并复算全部签名、原件与发布锁；随后在独立事务内升级 Schema（如需要）并为新副本分配**全新的公开工作区标识 `restoredWorkspaceId`**，写入副本内的 `atelier.sqlite` 与 `workspace.json`。因此：

- 恢复副本的 `atelier.sqlite` 和 `workspace.json` 与备份原件字节不同，这是分配独立 `workspace_id` 的预期结果，并非损坏。
- 恢复副本是全新的独立工作区，**不自动沿用原工作区的 LCA `target` 绑定，也不继承任何外发授权或供应商密钥**。

### 恢复后可选复核（首次启动前）

如需在首次启动恢复副本前独立复查原件完整性与新工作区标识，可在同一 PowerShell 窗口执行下段脚本。脚本接受 `atelier-workspace-2` 与 `atelier-workspace-3`，对全部不可变原件和身份文件做 SHA-256 逐件校验，同时确认 `workspace.json` 已切换为新的 32 位十六进制 `workspace_id` 且不存在 `provider-vault`：

<!-- verify-m26 -->
```powershell
$Snapshot = 'D:\LCA-Atelier\v2-m26\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\v2-m26\data\本机复核副本'
$Manifest = Get-Content -LiteralPath (Join-Path $Snapshot 'manifest.json') -Encoding UTF8 -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
if ($Manifest.format -notin @('atelier-workspace-2', 'atelier-workspace-3')) { throw ('不支持的复核格式: ' + $Manifest.format) }
if (Test-Path -LiteralPath (Join-Path $Restored 'provider-vault')) { throw '目标目录存在密钥目录 provider-vault，已停止' }
$SourceWs = Get-Content -LiteralPath (Join-Path $Snapshot 'atelier-v2\workspace.json') -Encoding UTF8 -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
$RestoredWs = Get-Content -LiteralPath (Join-Path $Restored 'workspace.json') -Encoding UTF8 -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
if ($RestoredWs.application -ne 'atelier-v2' -or $RestoredWs.space -ne $SourceWs.space) { throw '恢复副本 workspace.json 空间标识异常' }
if ($RestoredWs.workspace_id -notmatch '^[0-9a-f]{32}$' -or $RestoredWs.workspace_id -eq $SourceWs.workspace_id) { throw '恢复副本未生成独立 workspace_id' }
$ImmutableChecked = 0
foreach ($Item in $Manifest.files.PSObject.Properties) {
    if ($Item.Name -in @('atelier.sqlite', 'workspace.json')) { continue }
    if ($Item.Name -cnotmatch '^(credentials/(owner|render)\.dpapi|objects/[a-f0-9]{2}/[a-f0-9]{64}\.png|originals/[a-f0-9]{2}/[a-f0-9]{64}\.bin)$') { throw ('清单路径异常: ' + $Item.Name) }
    $Hash = (Get-FileHash -LiteralPath (Join-Path $Restored $Item.Name) -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
    if ($Hash -ne $Item.Value.ToLowerInvariant()) { throw ('原件摘要不一致: ' + $Item.Name) }
    $ImmutableChecked++
}
if ($ImmutableChecked -ne (2 + $Manifest.summary.objects + $Manifest.summary.originals)) { throw '不可变文件数与清单摘要不符' }
"复核通过：已校验 $ImmutableChecked 个不可变原件，新公开工作区 ID=$($RestoredWs.workspace_id)，记录汇总 drafts=$($Manifest.summary.drafts) releases=$($Manifest.summary.releases) runs=$($Manifest.summary.runs)"
```

## 首次启动、对账与重新授权

在上面的 PowerShell 窗口中为恢复副本显式设置 `ATELIER_V2_HOME`（仅对本窗口子进程生效；资源管理器双击继续使用默认目录）：

```powershell
$env:ATELIER_V2_HOME = $Restored
.\Start-Atelier.cmd
.\atelier.cmd flow list
.\atelier.cmd release list
.\atelier.cmd run list
```

1. 打开「运行记录」核查历史原图、语义实体绑定及待查订单。比备份更晚发起的订单不会出现在副本记录中；遇到缺失记录先检查原机日志与供应商账单，切勿盲目补投。
2. 恢复副本启用了新的 `workspace_id`，LCA 侧需重新读取 `/v1/capabilities` 并绑定新 `target`，旧工作区下的发布授权和外发许可全部失效。
3. 若仅查阅历史记录，保持未绑定供应商密钥即可。若需继续外发，先完成账目确认，再按[操作卡](README.md)重新配置供应商密钥、素材许可和发布额度。
4. 使用完成后在同一窗口执行 `.\Stop-Atelier.cmd` 停机。若后续决定切换默认目录，停机后将旧 `v2-m26\data\atelier-v2` 改名为保留名称，再把已验证的恢复目录改名为 `v2-m26\data\atelier-v2`，并在最终位置重新配置密钥和授权。

## 异常处置

- 提示工作区未完整关闭时，用对应版本重新启动并正常执行停机脚本，不要手动删除 `-wal`、`-shm`、`-journal` 或 `instance.json`。
- 复制或升级中断可能留下 `.partial-` 临时目录；保留源库与备份，检查磁盘空间与权限后改用新的空目标路径重试。
- 遇到身份、发布签名、摘要或原件校验异常时，保留现场并改用最近一份完整备份，不要重置身份文件或覆盖原件。
