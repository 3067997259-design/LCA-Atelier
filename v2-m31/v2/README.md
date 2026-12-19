# Atelier 画室 · v3.1.0（M3.1 联调就绪版）

双击 [Start-Atelier.cmd](Start-Atelier.cmd) 启动本地画室（目录 `D:\LCA-Atelier\v2-m31\v2`，首选端口 `19140`，版本标记 `edition.m31`）。

三张核心操作卡见 [CARDS.md](CARDS.md)，或直接双击浏览器打开离线卡册 [Quickstart.html](Quickstart.html)。

---

## 日用入口一览

| 双击入口 | 作用 | 默认端口 / 位置 |
|---|---|---|
| [Start-Atelier.cmd](Start-Atelier.cmd) | 启动本地画室并打开工作台 | `127.0.0.1:19140` |
| [Stop-Atelier.cmd](Stop-Atelier.cmd) | 正常停机（收尾在途记录并落盘 SQLite WAL） | 仅停本版实例 |
| [Diagnose.cmd](Diagnose.cmd) | 离线检查数据库、当前发布、运行库与 `workspace_id` | 只读自检 |
| [Backup-Atelier.cmd](Backup-Atelier.cmd) | 停机后完整打包备份（含素材、原件、盲评匿名图与签名账本） | `data\atelier-v2\backups\` |
| [Mock-LCA.cmd](Mock-LCA.cmd) | 启动独立零依赖模拟调用方控制台（默认拦截 `external`） | `127.0.0.1:19149` |
| [Render.cmd](Render.cmd) | 独立 Render CLI 调用端（支持五步标准子进程调用） | 仅走 `/v1/*` 公开接口 |

---

## 工作区位置、切换、恢复与回退边界

- **日用工作区（默认）**：`D:\LCA-Atelier\v2-m31\data\atelier-v2\`
- **模拟调用方演示库（默认）**：`D:\LCA-Atelier\v2-m31\data\mock-lca\`
- **自定义/演示工作区切换**：仅在需要隔离演练的 PowerShell 窗口中设置 `$env:ATELIER_V2_HOME = 'D:\path\to\demo-home'`，该变量只影响当前窗口，双击入口仍走日用库。
- **版本隔离与回退**：
  - 本版与旧版（`v2-m26` `19040`、`v2-m25` `18950`、`v2-m24` `18940`、`v2-m2` `18840`、`v2` `18740`）完全双向互拒。
  - 需要回退时，只需双击 `v2-m31\v2\Stop-Atelier.cmd` 停止本版，再使用保留的旧版目录启动；**严禁把新版数据库放回旧程序，也不要直接拿旧工作区目录给新版启动**。
- **备份恢复限制**：
  - 备份必须先正常停机；恢复必须指向**尚不存在的新目录**（详见 [BACKUP.md](BACKUP.md)）。
  - 恢复副本会自动分配全新的 `workspace_id`，**不恢复供应商 API Key、已生效外发授权，也不会自动重试未决订单**。
- **清理边界**：
  - 可以随时删除 `data\mock-lca\` 重新演练模拟调用；切勿手动删除运行中的 `atelier.sqlite-wal/-shm`、不要删除 `data\atelier-v2\credentials\` 或覆盖其他版本目录。

---

## 三张核心操作卡

1. **卡 1｜首张零费用图**：零 API Key、零外网请求，从空白工作区完成资产绑定、场景解析与离线合成出图。
2. **卡 2｜慢图、查单和迟到归档**：用 `Mock-LCA.cmd`（或 `Render.cmd`）演示异步拿号、推进世界、重启恢复队列、丢回执只读 `lookup` 与迟到归档保护。
3. **卡 3｜限额、停发与恢复**：配置服务商、显式代理、发布范围清单、默认额度上限（1 单 / 并发 1 / 1 小时）、安全阀一键停发、核对 `unknown` 待确认单及离线备份恢复。

详细步骤见 [CARDS.md](CARDS.md) · 公开调用规范见 [CLIENT.md](CLIENT.md) · 备份恢复细则见 [BACKUP.md](BACKUP.md)。
