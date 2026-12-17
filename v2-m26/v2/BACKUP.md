# 三个版本之间的备份与恢复

[画室操作卡](README.md) · [当前命令行](CLI.md) · [备份程序](atelier2/backup.py) · [恢复程序](atelier2/migration.py)

M2.4、M2 和首版分别使用自己的程序、运行库和工作区。第一次使用新版可以直接打开空工作区，**无需迁移**。

| | 本次 M2.4 | 首版 M0/M1 |
|---|---|---|
| 启停、诊断与备份脚本 | `D:\LCA-Atelier\v2-m24\v2\` | `D:\LCA-Atelier\v2\` |
| 运行库 | `D:\LCA-Atelier\v2-m24\.local\atelier-v2\runtime\` | `D:\LCA-Atelier\.local\atelier-v2\runtime\` |
| 默认作者空间 | `D:\LCA-Atelier\v2-m24\data\atelier-v2\` | `D:\LCA-Atelier\data\atelier-v2\` |

上次 M2 在 `D:\LCA-Atelier\v2-m2\v2`，配套运行库与 `data\atelier-v2` 都在 `v2-m2` 下。新版默认端口 18940。18740 与 18840 留给旧版。想带来一份草稿，优先按[操作卡 B](README.md)导入单图再逐一重绑。旧服务可保持原状。

恢复整个库只应使用已停机的配套备份和新的目标目录。新版入口会核对 `edition.m24`，拒绝直接使用两个旧库，也不会接管继承自旧版的 `ATELIER_V2_HOME`。请勿复制标记文件或把旧库直接放到新版旁。没有绑定原收件方的旧模型要先重新声明。已固定的历史文字也要核对取用字段及原始输入。恢复副本不继承外发授权。

**只在原电脑、原 Windows 用户下操作。** 两个本机身份文件受 DPAPI 保护。备份里仍有可直接读取的图片、提示词、供应商配置、费用记录和历史正文。请保存在自己的私有位置，别上传、转交或公开截图。不要把任何 Key 写进工作流、文本、文件名、备注或命令行。

## 日常备份

1. 保存草稿。若正在使用真实连接，先核对进行中和待核对的记录，必要时停用连接。双击配套程序的 [Stop-Atelier.cmd](Stop-Atelier.cmd)，等待收尾。关网页不会停机，也不能取消已发出的请求。
2. 双击同目录的 [Backup-Atelier.cmd](Backup-Atelier.cmd)。看到「本机备份完成」后记下目录，也可用 `.\Backup-Atelier.cmd --json` 取得路径和清单摘要。每次都会新建独立目录。
3. 将整个 `backups\Atelier-日期-时间-短号` 文件夹另存到私有位置，保留配套程序和运行库。保存在同一块盘上的备份无法防范整盘损坏。

每份备份都含 `manifest.json` 和 `atelier-v2`。清单登记 SHA-256、发布锁、数量和当前版本。工作区包含数据库、标记、作者和调用方身份、登记的交付 PNG、所有候选和中间图、上游原件、已导入的各版素材及其来源记录。新版还保留外发记录与授权历史。备份程序停机独占读取，逐件验证，复制并重新读回检查。任一登记原件缺失都会中止。

**供应商密钥、用于核对外发权限的本机凭据 `provider-vault`、启动页、临时文件、导出副本、游离文件、既有备份均不会复制。** 恢复出来的工作区保留可查的历史，外发需要重新绑定与明确授权。不要自行复制整个运行中的工作区或拼接不同时间的密钥目录、数据库与图片。

## 恢复到新目录

新版能读完整的首版 `atelier-workspace-1` 和新版 `atelier-workspace-2` 备份。导入首版时先用首版程序完成停机备份，再按下文用新版恢复到全新的位置。旧库原件和备份始终保留。已使用过的目录、恢复到另一个作者空间内部、直接启动首版库都会被拒绝。

在新版 `D:\LCA-Atelier\v2-m24\v2` 文件夹打开 PowerShell。先停止要备份的源库和可能正在使用目标目录的实例。不要停止无关的服务。先填写前两行。第一行是**包含清单的文件夹**，第二行是**尚不存在的目标目录**，它的父目录需先建好。下面先做只读预演。

```powershell
$Snapshot = 'D:\LCA-Atelier\v2-m24\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\v2-m24\data\本机复核副本'
$Py = '..\.local\atelier-v2\runtime\python\python.exe'
$Tool = '.\atelier2\migration.py'
$Preview = & $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --json | ConvertFrom-Json -ErrorAction Stop
if ($LASTEXITCODE -ne 0 -or !$Preview.ok) { throw $Preview.error }
$Preview | Format-List sourceSchema,schema,active,epoch,drafts,releases,runs,objects,originals,manifestSha256,destination
```

查看工作区版本、草稿与订单数量、当前发布和目标位置。如备份时单独保留了 `manifestSha256`，请先比对。只接受自己保存的备份。清单可以发现缺件和损坏，无法证明他人提供的材料可信。确认后在**同一窗口**执行。

```powershell
& $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --sha256 $Preview.manifestSha256 --apply
if ($LASTEXITCODE -ne 0) { throw '恢复未完成，请先核对上方提示' }
```

程序只按签名记录重新算出的清单复制文件。首版转换在独立副本内完成，使用 SQLite 事务新增表并升级版本号。原有订单、运行签名、发布指向、收起状态、旧键及图像保持原状。完成校验后才会出现目标目录。新版备份恢复时数据库也保持逐字节一致。

### 可选复核

仅在**新版备份恢复后、第一次启动前**可执行下段逐文件对比。首版导入后数据库结构已发生变化，请以恢复程序对首版签名和原件的校验为准。已启动过的工作区也会产生新记录。

<!-- verify-v2 -->
```powershell
$Snapshot = 'D:\LCA-Atelier\v2-m24\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\v2-m24\data\本机复核副本'
$Manifest = Get-Content -LiteralPath (Join-Path $Snapshot 'manifest.json') -Encoding UTF8 -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
if ($Manifest.format -ne 'atelier-workspace-2') { throw '仅适用于新版备份' }
if (Test-Path -LiteralPath (Join-Path $Restored 'provider-vault')) { throw '目标已有密钥目录，请换新目录' }
$Checked = 0
foreach ($Item in $Manifest.files.PSObject.Properties) {
    if ($Item.Name -cnotmatch '^(atelier\.sqlite|workspace\.json|credentials/(owner|render)\.dpapi|objects/[a-f0-9]{2}/[a-f0-9]{64}\.png|originals/[a-f0-9]{2}/[a-f0-9]{64}\.bin)$') { throw '清单路径异常' }
    $Hash = Get-FileHash -LiteralPath (Join-Path $Restored $Item.Name) -Algorithm SHA256 -ErrorAction Stop
    if ($Hash.Hash -ne $Item.Value) { throw ('文件不一致 ' + $Item.Name) }
    $Checked++
}
if ($Checked -ne (4 + $Manifest.summary.objects + $Manifest.summary.originals)) { throw '清单文件数异常' }
"已通过 $Checked 个文件的复核"
```

## 首次打开、重新授权与切回

在上面的 PowerShell 窗口继续操作。下面的环境变量只对该窗口及其子进程生效。资源管理器双击会使用默认目录。

```powershell
$env:ATELIER_V2_HOME = $Restored
.\Start-Atelier.cmd
.\atelier.cmd flow list
.\atelier.cmd release list
.\atelier.cmd run list
```

1. 在「运行记录」核对原图和待核对订单。旧单可按 ID 复领，或用相同请求键、原文与上下文取回原结果。**比备份更晚的订单可能不在记录中。** 先核对原机、供应商后台和费用凭证，切勿盲目再次提交。
2. 导入旧版备份会保留原活动发布的历史。执行实现已变化，新单会被拦下。选中想继续使用的草稿，核对修订、预演后明确发布新版本。要执行首版原发布可退回首版和原库。历史图无需重新绘制。
3. 新版备份恢复后，连接设置、各版素材和旧额度记录可查。重新输入同一密钥也不会恢复旧授权。若只想看历史，请保持未绑定状态。要继续外发时，先对账，再按[操作卡](README.md)重新配置密钥、预设和素材权限，核对预览后单独同意每次新试跑。发布给调用方还需独立设置限额和有效期。
4. 在同一窗口运行 `.\Stop-Atelier.cmd` 并确认停止，再关闭窗口。默认工作区保持原样。若决定以后双击就打开恢复副本，先确保新版已停机，把原来的 `v2-m24\data\atelier-v2` 手动改成未用过的保留名称，再将已核验的恢复目录改名为 `v2-m24\data\atelier-v2`。**请在最终位置重新绑定**，迁移路径本身也会使旧授权失效。同一身份下的两份独立历史会分叉，请只在选定的一份继续工作。
5. 要切回首版，先停新版，双击 `D:\LCA-Atelier\v2\Start-Atelier.cmd` 使用原工作区。若原工作区受损，将配套首版备份的 `atelier-v2` 整个复制到新的私有目录，按[首版恢复说明](../../v2/BACKUP.md)复核后用首版程序打开。首版无法读取新版数据库，恢复首版也不会包含之后在新版做的修改。

## 失败时

- 发现工作区仍在使用或未完整关闭时，使用原版本打开、核对待确认运行并正常停止。不要手动删除 `-wal`、`-shm`、`-journal` 或实例文件。
- 复制、写盘或升级中断可能留下 `.partial-` 开头的目录。保留原库和完整备份，检查空间与权限，使用新的目标路径重新恢复。别把未完成目录改名当成备份或工作区。
- 遇到身份、发布签名、摘要或原件不符时，保留现场，回到配套版本和最近一份完整备份。不要重置身份文件或用重画结果替换原件。
