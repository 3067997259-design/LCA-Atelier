# 从独立程序向画室下单

[操作卡](README.md) · [作者命令](CLI.md) · [独立客户端源码](render.py) · [模拟事件验收](tests/probe_native_orders.py)

在 `D:\LCA-Atelier\v2-m24\v2` 双击 `Start-Atelier.cmd`。确认当前发布版及其权限。关掉浏览器也能接单，画室服务需要保持运行。

**每笔新订单可能消耗供应商额度。** 若只想取回试跑图，在画室的运行记录里下载。双击 `Render.cmd`，输入一句话再按回车，会向**当前发布版**提交新订单。默认图片保存在 `D:\LCA-Atelier\v2-m24\data\atelier-v2\exports\`。控制台会显示运行号、发布版、尺寸、SHA-256 和实际保存路径。

- `--key` 指调用方的幂等键。切勿填写模型 API Key。供应商密钥只在画室的连接管理中设置。
- 已有公共运行号时，`--status ID` 只查一次状态，`--id ID` 等待并领取旧图。两者都只发 GET，不新建订单。
- 对接长期运行的程序时，使用 `--submit-only` 拿到运行号就返回。调用方应把本地提交交给独立任务，外部世界无需等图。这个客户端不启动或修改 LCA。

## 留在调用方的记录

相同的 `POST /v1/renders` 可交给免费、Google 或 OpenAI 工作流。调用方不传模型、Key、授权、改写或供应商参数。它只认已发布的入口。个人试跑不能直接作为公共订单领取。原始供应商文件仅向本机作者开放。

建议调用方在本地保留事件 ID、场景修订、幂等键、原始请求、画室运行号、发布版号及交付图摘要。取回时对照事件修订。若剧情已从 41 推进到 42，晚到的 41 只归在旧版本下。撤权、发布切换和按 ID 下载都不会新建订单。下例仅使用合成事件，无需打开 LCA。

## 一次提交，之后只查原单

以下示例使用 PowerShell 7 的 UTF-8 管道和合成场景。**只有第一段会提交订单**。先确定当前发布版允许这一次调用。请勿把外部传入的文字拼到命令行，使用 `--body-stdin` 传 UTF-8 JSON。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-m24\v2'
$orders = New-Item -ItemType Directory -Force -Path '..\data\orders'
$folder = Join-Path $orders.FullName 'example-library-002-r3'
$payload = @{
    request = '以桃子的视角，看到书架间的晴汐踮起脚去够书。'
    context = @{
        event_id = 'example-library-002'
        scene_revision = 3
        place = 'library'
        observer = '桃子'
        subject = '晴汐'
        encounter = 2
    }
} | ConvertTo-Json -Depth 4 -Compress
$submit = $payload | .\Render.cmd --body-stdin --submit-only --save $folder --timeout 8 --json | ConvertFrom-Json
$submit | Format-List
```

`--save` 创建全新目录。客户端会先把幂等键与原正文写入 `order.json`，刷新到磁盘并回读校验，再尝试连接画室。拿到运行号后另外写入 `accepted.json`。前者含明文提示词和上下文，请妥善保管。两份文件都不含画室调用令牌或供应商密钥。目录已存在时会拒绝发送，避免误覆盖和重复下单。省略 `--save` 时请由调用方自行保存原键和正文。

稍后查一次进度。重开终端后也能执行这段。若只有 `order.json`，请先核对画室运行记录，避免重复提交。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-m24\v2'
$folder = '..\data\orders\example-library-002-r3'
$order = Get-Content -LiteralPath "$folder\order.json" -Raw | ConvertFrom-Json
$accepted = Get-Content -LiteralPath "$folder\accepted.json" -Raw -ErrorAction Stop | ConvertFrom-Json
if ($accepted.key -cne $order.key) { throw '本机订单与回执不匹配' }
$status = .\Render.cmd --status $accepted.id --timeout 5 --json | ConvertFrom-Json
$status | Format-List
```

只有 `ready=true` 才需要取图。示例故意让场景已经推进到下一修订。迟到的图按原事件和原修订归档，不改变场景事实。此处 `$currentEvent` 和 `$currentRevision` 由调用方独立维护。

```powershell
$currentEvent = 'example-library-002'
$currentRevision = 4
if ($status.ok -and $status.ready -and $status.id -ceq $accepted.id -and $status.release -ceq $accepted.release) {
    $download = .\Render.cmd --id $accepted.id --out "$folder\candidate.png" --json | ConvertFrom-Json
    if ($download.ok -and $download.id -ceq $accepted.id -and $download.release -ceq $accepted.release) {
        $source = $order.body.context
        if ($source.event_id -ceq $currentEvent -and $source.scene_revision -eq $currentRevision) {
            Write-Output "当前事件的候选插画保存在 $($download.path)"
        } else {
            Write-Output "原事件的候选插画已归档，不替换当前画面。"
        }
    }
}
```

字段 `event_id`、`scene_revision` 用于调用方关联。工作流默认不向模型发送这两个字段。作者若主动选择上下文字段或将其写进提示词，请先核对外发预演。

## 等待、恢复与错误

| 状态 | 调用方如何处理 |
| --- | --- |
| `queued`、`running` | 已受理。继续自己的任务，稍后按原 ID 查状态 |
| `delivered` | 按原 ID 下载交付的 PNG。每次另存新文件，`--out` 不能覆盖旧文件 |
| `unknown` | 请求可能已被供应商接收。保留原单，由作者核对，禁止自动重投 |
| `failed`、`rejected` | 本单无可交付图片。保留原单并继续推进场景。`recordedState=delivered` 表示先前已交付，当前原件缺失或损坏，应恢复备份 |
| 未拿到运行号 | 离线、超时、限额不足或服务拒绝都不应阻塞场景。检查 `code`、`http` 和原单。恢复时不生成新键 |

默认 `--timeout 60` 是本次客户端的网络等待上限，允许大于 0 且不超过 3600 秒。它独立于画室任务时限和供应商连接超时。超时、关闭终端或停止轮询都不会撤回已受理的任务。确需阻止后续外发时，在画室停用连接或撤销授权，并核对在途动作。

**幂等性。** 省略 `--key` 时每次新建不同的键。在同一画室和调用身份下，同键同体取回同一笔，跨发布仍有效。更换提示词或上下文后使用旧键会得到 HTTP 409。省略字段与显式填写该字段视为不同正文。没有收到运行号也不能假设一定没受理。如确需恢复，先核对服务及存储，确认允许此次操作后再用 `order.json` 里的原键和原正文。原单若从未受理，此举可能新建付费订单。客户端没有自动补投逻辑。

`--json` 输出单行 UTF-8 JSON。退出码 0 且 `ok=true` 表示本次操作完成。仅提交或查状态时要另看 `state` 和 `ready`，不返回图片路径。完整领图时 `path` 指已校验并存盘的绝对路径。失败时查看 `code` 和 `error`，有 `id` 时优先按 ID 查证。

| 退出码 | 要检查的内容 |
| --- | --- |
| 2 | 参数、路径、现有文件或目录、提示词、上下文或 JSON |
| 3 | 服务、调用身份、端口校验或连接 |
| 4 | HTTP 拒绝及 `http` 状态码 |
| 5 | 运行失败、待核对或全拒 |
| 6 | 等待超时或客户端中断 |
| 7 | 回执格式、图片校验或本机存储。`code=ticket` 时请立即记录返回的 ID |

## HTTP 约定

客户端只使用内嵌 Python 标准库、画室的公开 HTTP 接口和当前 Windows 用户的本机调用身份。它不读取画室数据库，不能改草稿、发布、选模型、改供应商地址或提升额度。启动后画室将本机调用令牌用当前用户的 DPAPI 密封到 `data\atelier-v2\credentials\render.dpapi`。只在本机解封。能以同一 Windows 账户运行的程序属于同一信任范围。不要共享凭据目录或把令牌写入网址、日志、命令行和截图。

从工作区的 `instance.json` 读取运行端口，直连 `127.0.0.1`，不走环境代理、不跟随跳转。每次调用在同一条 TCP 连接上先发 `GET /health?challenge=…`，其中 challenge 为随机 24 字节的小写十六进制。以本机调用令牌为密钥，计算 ASCII 字节 `atelier-v2:` 加 challenge 的 HMAC-SHA256 小写十六进制值。只有 `proof` 匹配后才在原连接使用 Authorization Bearer 头。端口被其他程序占用或中途断开时不会把令牌发到新连接。

| 接口 | 约定 |
| --- | --- |
| `POST /v1/renders` | `Content-Type: application/json`，另带 `Idempotency-Key`。最简正文为 `{"request":"青色书签"}`。新单 202，旧单 200，冲突 409 |
| `GET /v1/renders/{id}` | 查运行号、发布号、状态。公开回执不暴露供应商凭据或工作流内部信息 |
| `GET /v1/renders/{id}/image` | 只取已登记的交付 PNG。校验 MIME、SHA-256、尺寸、PNG 分块和解压后的像素流。单帧、非交错、8 位 RGB 或 RGBA，最长边 3200 像素、最大 16 MiB |

- `request` 为 1–8192 个字符的非空文字，最多 128 行且 UTF-8 最多 32 KiB。整个 JSON 正文最多 512 KiB。`workflow` 可省略，提供时固定为 `lca-scene`。
- `context` 可省略。最多 16 项，名称以英文字母起头，后接字母、数字、下划线或连字符，总长不超过 48，避开 `constructor` 等保留名称。值可为最多 160 字的单行文字、绝对值不超过 10¹² 的有限数字、布尔值或 null。
- 幂等键长度 1–96，只能使用英文字母、数字和 `._:-`。它用于整笔画室订单。一次订单可能包含多个已授权的模型动作，按实际动作核对额度。
