# Atelier 3.1.0 备份、恢复与版本回退

[画室主页](README.md) · [三张操作卡](CARDS.md) · [备份程序](atelier2/backup.py) · [恢复程序](atelier2/migration.py)

本版（M3.1 / `Atelier 3.1.0`）使用独立程序、独立运行库与独立日用工作区，与历史版本完全双向隔离：

| 项目 | 本次 M3.1 (`v2-m31`) | 上一版 M2.6 (`v2-m26`) | 早期版本 (`v2` / `v2-m2` / `v2-m24` / `v2-m25`) |
|---|---|---|---|
| 入口脚本 | `D:\LCA-Atelier\v2-m31\v2\` | `D:\LCA-Atelier\v2-m26\v2\` | 各自独立目录 |
| 默认端口 | `19140`（Mock `19149`） | `19040`（Mock `19049`） | `18740 / 18840 / 18940 / 18950` |
| 版本标记 | `edition.m31` | `edition.m26` | 各自标记 |
| 默认工作区 | `D:\LCA-Atelier\v2-m31\data\atelier-v2\` | `D:\LCA-Atelier\v2-m26\data\atelier-v2\` | 各自 `data\atelier-v2\` |

---

## 一、停机备份（不触碰密钥库）

1. 先核对进行中与 `unknown`（待确认）记录，再双击 `D:\LCA-Atelier\v2-m31\v2\Stop-Atelier.cmd` 正常停机。
2. 双击同目录 `Backup-Atelier.cmd`（或命令行 `.\Backup-Atelier.cmd --json`），备份会落盘到 `data\atelier-v2\backups\Atelier-日期-时间-短号\`。
3. **备份包含内容（`atelier-workspace-3`）**：
   - `manifest.json`（清单 SHA-256、发布锁与表行数摘要）
   - `atelier.sqlite`、`workspace.json`、`credentials/owner.dpapi`、`credentials/render.dpapi`
   - 所有已签名表（含 `semantic_entities`、`asset_bindings`、`order_snapshots`、`blind_reviews`、`blind_ballots`、`experiments`、`external_actions`、`materials` 等）
   - 所有表外引用文件：规范交付/候选 PNG（`objects/`）、**盲评去元数据匿名 PNG（`objects/`）**、上游原件（`originals/`）
4. **明确不复制的内容**：
   - `provider-vault/`（供应商 API Key 与外发凭据代数）
   - 临时启动页、游离文件、旧备份目录

---

## 二、离线恢复到全新空目录

**仅在原电脑、原 Windows 用户下操作。** 恢复必须指定**尚不存在的新目录**，绝不覆盖源库或已有目录。

在 `D:\LCA-Atelier\v2-m31\v2` 打开 PowerShell，先只读预演：

```powershell
$Snapshot = 'D:\LCA-Atelier\v2-m31\data\atelier-v2\backups\Atelier-日期-时间-短号'
$Restored = 'D:\LCA-Atelier\v2-m31\data\restored-copy'
$Py = '..\.local\atelier-v2\runtime\python\python.exe'
$Tool = '.\atelier2\migration.py'

$Preview = & $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --json | ConvertFrom-Json -ErrorAction Stop
if ($LASTEXITCODE -ne 0 -or !$Preview.ok) { throw $Preview.error }
$Preview | Format-List sourceSchema,schema,active,epoch,drafts,releases,runs,objects,originals,blind_reviews,blind_ballots,manifestSha256,destination
```

核对清单 SHA-256 无误后，在同一窗口正式写入：

```powershell
& $Py -I -B -X utf8 $Tool --backup $Snapshot --to $Restored --sha256 $Preview.manifestSha256 --apply --json
if ($LASTEXITCODE -ne 0) { throw '恢复未完成，请核对上方错误提示' }
```

### 恢复后的安全不变式

- 恢复副本会自动分配**全新 `workspace_id`**，并写入 `edition.m31`；绑定在旧工作区上的调用方不会跨工作区自动追单。
- 历史草稿、语义实体、资产绑定、历史订单快照、交付图、原件、盲评匿名图与票据全部可查可复领。
- **供应商密钥、外发授权与未完成动作的重发权均不恢复**：所有历史授权显示为 `unbound`，启动后外发请求数为 0。若要继续外发，需先对账再重新填 Key 并重新授权发布。

---

## 三、跨版演练与安全回退

- **只迁移工作流定义**：若要把一份草稿带到新版本，导出纯工作流 JSON（不含密钥与本地路径），在目标画室导入后重新绑定模型与参考图，不直接搬运旧库。
- **回退到旧版本**：只需双击 `v2-m31\v2\Stop-Atelier.cmd` 停止本版，改用保留的旧版目录启动即可。**严禁把新版数据库放回旧程序，也不要直接复制 `edition.*` 标记文件**。
- **异常处理**：发现 `.partial-` 临时目录、原件校验失败或表签名不符时，保留原库与完整备份，切勿手动删除 WAL 文件或用重画图覆盖原件。
