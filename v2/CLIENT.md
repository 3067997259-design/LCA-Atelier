# 用独立程序领图

[返回操作卡](README.md) · [调用源码](render.py) · [作者命令](CLI.md)

先双击 `Start-Atelier.cmd`。浏览器可以关掉，服务要保持运行。双击 `Render.cmd`，输入一句话再按回车。它会向**当前发布版**下单并打印运行号、发布号、尺寸、SHA-256 和实际保存路径。默认新建在 `data\atelier-v2\exports\`，用照片查看器打开即可。

## 在 PowerShell 比较发布效果

切到 `v2`，先运行第一组命令。每次省略 `--key` 都会生成一个新键，适合观察当前的正式画法。`--json` 返回一行 UTF-8 JSON，普通交互可以不加。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2'
$line = '今天的图书馆，蓝色书签 0731'
$first = .\Render.cmd $line --json | ConvertFrom-Json
$first | Format-List
```

在画布里改一个参数、保存并试跑。尚未发布时再用 `.\Render.cmd $line` 取图，应仍是原效果。发布后执行下一组。第一条取新图，第二条仅领取第一张原图。

```powershell
$next = .\Render.cmd $line --json | ConvertFrom-Json
$old = .\Render.cmd --id $first.id --json | ConvertFrom-Json
$first, $next, $old | Format-Table id, release, state, sha256
$old.sha256 -eq $first.sha256
```

回滚后再执行 `.\Render.cmd $line`。三个新请求的标题相同，画法应该是原版、新版、原版。复领时每次另存一个新文件，旧图不会被覆盖。可用 `--out '我的样张.png'` 指定现有目录中的新文件名。

## 让程序接入

- 已知运行号时用 `.\Render.cmd --id $first.id`。这条路径只发 GET，适合取旧图或接着等已知订单。
- 担心提交后丢回执时，先在调用方生成并保留请求键和原正文。键长 1 至 96，只用英文字母、数字和 `._:-`。同键同体返回同一笔，跨发布仍有效。同键改文字或上下文会得到 409。
- `--timeout 60` 是默认的网络等待秒数。超时即停轮询，服务上可能还在画。先查看运行记录。如果已经有 ID，用 ID 查询。确实要恢复未收到 ID 的订单，沿用原键和原正文，不要重新生成键。若状态为 `unknown`，应先人工核对，不会自动重画。
- 输入限 1 至 96 个字符，最多三行。带换行、引号或命令解释器特殊字符的请求优先使用 `--body-stdin`，把 UTF-8 JSON 从标准输入送入。不要把外部输入拼接成命令行。`context` 最多 16 个简单字段，允许文字、数字、布尔值或空值。`workflow` 省略即可，显式填写时为 `lca-scene`。
- 以下命令适用于 PowerShell 7 的默认 UTF-8 管道。`$key` 和 `$payload` 要在同一轮恢复时保留原值。

```powershell
$key = [guid]::NewGuid().ToString('N')
$payload = @{
  request = '海边散步，灯塔亮起 0369'
  context = @{ place = 'coast'; encounter = 2 }
} | ConvertTo-Json -Compress
$reply = $payload | .\Render.cmd --body-stdin --key $key --json | ConvertFrom-Json
$reply | Format-List
```

成功时 `ok=true` 且退出码为 0，`path` 是通过校验并已写入的本机绝对路径。`http` 为提交响应的状态码，按 ID 取图时为首次查询的状态码。发生错误则看 `ok=false`、`code` 和 `error`，即使服务端报告已交付，也可能因文件缺失或本机无法保存而失败。

| 退出码 | 应检查什么 |
| --- | --- |
| 2 | 参数、路径、重复文件名、文字或 JSON |
| 3 | 服务未开、身份不可用、端口校验或连接异常 |
| 4 | HTTP 拒绝。查看 `http` 和出错提示 |
| 5 | 这笔运行失败、待核对或全拒，没有图片 |
| 6 | 等待超时或停止客户端 |
| 7 | 回执格式、图片校验或本机存储异常 |

## HTTP 约定

这是单机测试调用身份，仅适用于此处的本地合成图服务。启动后画室在本机生成调用令牌，使用当前 Windows 用户的 DPAPI 密封到 `data\atelier-v2\credentials\render.dpapi`。独立客户端按需解封，无须复制令牌或知道管理身份。它只从 `instance.json` 读取端口，直连 `127.0.0.1`，不经环境代理，也不跟随跳转。不要把凭据目录作为示例分享，也不要把令牌写入网址、命令行、日志或截图。能以同一个 Windows 账户运行的程序属于同一信任范围。

每次调用在同一条 TCP 连接中先发 `GET /health?challenge=…`，其中 challenge 为随机 24 字节的小写十六进制。验证 `proof` 等于调用令牌作为密钥，对 ASCII 字节 `atelier-v2:` 加 challenge 的 HMAC-SHA256 小写十六进制值。通过后才将调用令牌以 Bearer 方式放进 Authorization 头。端口被其他应用占用或连接中途关闭时，客户端不会把令牌送到未经验证的新连接。可以直接参考 [实现](render.py)。

| 接口 | 约定 |
| --- | --- |
| `POST /v1/renders` | `Content-Type: application/json`，另带 `Idempotency-Key`。JSON 最简为 `{"request":"今天的图书馆，蓝色书签 0731"}`。新单 202，复领 200，冲突 409 |
| `GET /v1/renders/{id}` | 查运行号、发布号、状态。`queued`、`running` 继续等。`delivered` 可领图。`failed`、`unknown`、`rejected` 停止 |
| `GET /v1/renders/{id}/image` | 只取已登记原件。客户端校验 MIME、摘要、尺寸、PNG 分块与像素流后另存。当前支持 8 位非交错 RGB 或 RGBA，每边至多 4096 像素 |

请求最多 96 个字、3 行，仅支持非空文字。可选的 `workflow` 只能是 `lca-scene`。`context` 最多 16 项简单标量，常用字段有 `place`、`observer`、`subject`、`encounter` 和 `outfit`。请求键用 1–96 位英文字母、数字或 `. _ : -`，请完整保留原正文。省略可选字段与显式提供该字段属于不同正文。

**失败后先核对原键。** 后台两条工作线程，本机最多容纳 16 笔排队和执行中的工作。新请求收到 HTTP 429 时未受理，稍后可自行使用同键同体再试。查旧键不占用新名额。HTTP 503、接收中断或超时可能发生在提交之后，请先恢复服务和存储，用原键同体或已有运行号查询。`unknown` 表示无法证实完整结果，画室不会自动补投。`failed` 若另带 `recordedState=delivered`，表示历史交付成功后原件缺失或受损，先恢复原件。

客户端只使用内嵌 Python 标准库、公开 HTTP 接口和本机调用身份，不读取画室数据库。`Render.cmd` 不能改草稿或发布。需要搭图和管理版本时用 [作者 CLI](CLI.md)。
