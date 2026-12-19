# 从独立程序向 Atelier 3.1.0 下单（M3.0 RC1 / M3.1）

[画室主页](README.md) · [三张操作卡](CARDS.md) · [独立客户端源码](render.py) · [模拟调用方](lca_sim.py)

双击 `D:\LCA-Atelier\v2-m31\v2\Start-Atelier.cmd` 启动画室（首选端口 `19140`）。关闭浏览器标签页不会停机，后台继续接单；需要停机时双击 `Stop-Atelier.cmd`。

---

## 一、五项公开标准操作（HTTP & Render CLI）

独立调用方仅使用 `/v1/*` 公开接口与本机 DPAPI 解封的 `render` 令牌，不能访问管理接口、试跑记录或供应商配置。启用 CLI 子进程模式时，以下五步全部通过 `render.py` 执行：

| 操作 | HTTP 接口 | Render CLI 参数 |
|---|---|---|
| 查能力与目标 | `GET /v1/capabilities` | `--capabilities --timeout 5 --json` |
| 异步提交一次 | `POST /v1/renders`（带 `Idempotency-Key`） | `--body-stdin --key <K> --submit-only --timeout 8 --json` |
| 丢执只读找单 | `POST /v1/renders/lookup`（带 `Idempotency-Key`） | `--lookup --body-stdin --key <K> --timeout 5 --json` |
| 单次查状态 | `GET /v1/renders/{id}` | `--status <ID> --timeout 5 --json` |
| 领交付 PNG | `GET /v1/renders/{id}/image` | `--id <ID> --out <新路径.png> --timeout 30 --json` |

- **进程安全**：调用方以固定可执行文件 `..\.local\atelier-v2\runtime\python\python.exe -I -B -X utf8 v2\render.py` 启动，`shell=False`，正文只走无 BOM UTF-8 stdin，场景文本不得指定任何程序或文件路径。
- **`--key` 是订单幂等键**（`[A-Za-z0-9._:-]{1,96}`），绝非供应商 API Key。
- **严禁覆盖已有文件**：`--out` 目标已存在时退出码为 `2`，原文件不受影响。

---

## 二、同连接握手与回执校验

1. 每次调用直连 `127.0.0.1:{port}`（禁用代理与重定向），在同一条 TCP 连接上先发 `GET /health?challenge=<48位小写hex>`，验证 `proof == HMAC-SHA256(render_token, "atelier-v2:" + challenge)` 后，才在**同一连接**发送 `Authorization: Bearer <token>`。握手失败或断开立即中止，绝不向新连接重发令牌或正文。
2. 严格核对回执结构：`delivered` 必须满足 `pending=false`、`ready=true`、含 `created`/`updated`/`width`/`height`/`bytes`/`sha256` 且不含 `recordedState`；允许忽略未来扩展字段；非法回执与坏 PNG（损坏 CRC、截断、多帧 APNG、尾随字节、超 16 MiB 或单边超 3200px）一律拒绝并退出码 `7`，不落正式缓存。

---

## 三、CLI 退出码速查

| 退出码 | 含义 | 调用方动作 |
|---:|---|---|
| `0` | 成功（`ok=true`） | 提交/查状态看 `state` 与 `ready`；领图核对 `path / sha256 / id / release` |
| `2` | 参数、路径、已存在文件或请求 JSON 非法 | 修正输入，禁止自动改键重投 |
| `3` | 服务离线、错版工作区、握手失败或连接中断 | 保持主世界继续；已发起提交时记待核对，后续走 `--lookup` |
| `4` | HTTP 拒绝（查看 `http` 与 `cause`） | 按状态码处置（`409 target_changed / key_conflict`、`429 budget`），禁止静默降级 |
| `5` | 订单终态无图（`failed` / `rejected` / `unknown`） | 保留原单与 `id`；`unknown` 留人工核对，严禁自动重画 |
| `6` | 客户端超时或中断 | 有 `id` 查状态，无 `id` 用原键原正文走 `--lookup` |
| `7` | 回执格式异常、PNG 完整性校验失败或写盘失败 | 拒绝写入缓存，保留已知 `id`，禁止新下单 |
