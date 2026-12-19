# 连接协议与验收边界

此版实现 Google Gemini Developer API、OpenAI Images 与 Chat Completions 的单轮非流式子集。公开资料核对至 2026-12-17。下面列出画室实际发送和接受的内容，具体模型、余额与开通情况由作者在供应商处核对。**只做过独立回环 HTTPS 验证，未向任何真实供应商提交请求。**

## Google Gemini 原生

| 连接器 | 目标与许可 |
| --- | --- |
| `gemini-v1beta/1` | 官方基址 `https://generativelanguage.googleapis.com/v1beta`。自定义地址须为你信任的同协议公网 HTTPS，保留前缀并以 `/v1beta` 结尾 |
| 生成、参考编辑、改写 | 每个获准节点只发一个 POST 到 `/models/{ID}:generateContent`。本机只向选中的连接写 `x-goog-api-key` 头。禁用 Interactions、Vertex、工具与外部文件 URL |
| 可选模型目录 | 单独批准后对相同目标 GET `/models`，每页 100，1–3 页，总计至多 20 秒。停止只拦截未发页。页面令牌不得指定下一个网址。返回目录不改变授权或模型范围 |
| 连接变更 | 只改显示名不能跨收件方刷新声明。换址、换协议、换连接先重新核对接收对象和当前连接修订。旧预演、原 Key 和素材许可均不自动迁移 |

[模型目录](https://ai.google.dev/api/models)中的型号允许带一层 `models/` 前缀，画室去掉前缀后只接受单段英数开头的 ID。目录看到某个名字或方法，不等于它能出图。每次预演和执行都以选中的协议、版本、模型、操作及受限选项核对。内置档案依照 [Google 图片生成](https://aistudio.google.com/docs/image-generation?generate-content=true)、[原生 REST](https://ai.google.dev/api/generate-content)、[认证](https://ai.google.dev/gemini-api/docs/api-key) 与 [停用计划](https://ai.google.dev/gemini-api/docs/deprecations)。文档有 v1 的例子，本版本锁定 v1beta，不自动改道。文字新选项为 [3.6 Flash](https://aistudio.google.com/docs/models/gemini-3.6-flash)，[3.5 别名](https://aistudio.google.com/docs/models/gemini-3.5-flash) 已由服务方转到 3.6。

~~~json
{
  "contents": [{"role":"user","parts":[{"text":"蓝色纸舟与晨光"}]}],
  "generationConfig": {"responseModalities":["IMAGE"],"imageConfig":{"aspectRatio":"3:4","imageSize":"1K"}}
}
~~~

- `gemini-3.1-flash-image` 与 `gemini-3-pro-image` 允许 1K、2K 或省略。`gemini-2.5-flash-image` 支持画幅，不能发送分辨率。模型档案的参数可收窄。节点可继承、覆盖或明确「不发送」。2K 不开 21:9，2K 参考编辑要指定允许比例或由上游受控提供，避免跟随极端参考图超长。4K 超出本机范围。画幅误差上限 4%，指定分辨率后接受该档位边长平方的 70%–120% 像素总量。2.5 验收按 1K 级别。长边最多 3200，后处理还需余量。
- 参考编辑按授权顺序附上用途说明以及 `inlineData.mimeType=image/png` 和 Base64 数据。画室最多 4 张，2.5 至多 3 张，且整份请求编码后 ≤ 20,000,000 字节。纯文字模式不取素材。改写发送 `systemInstruction` 和独立用户输入。控制项不混入 OpenAI 参数。能力读取、Skill、结构字段与固定输入的边界见[画布](CANVAS.md)。
- 返回只有一个候选、正常结束、没有屏蔽且恰好一张合格最终内联图时才交付。思考片段、签名、过程图不保留。完整文字按选择进行额外结构校验。安全可读的 `responseId`、`modelVersion`、`usageMetadata` 会出现在相应回执中。模型报告的名称与申请型号分开看。过滤、无图、多图、意外多候选、截断或解码失败不伪造图片，不自动请求第二次。可能受理时保留占用。
- 次数表示实际外发动作，供应商出图数和金额无法封顶。一次批准一条单节点直出图，至多一笔生成请求。文字改写另占一次。没有接受未知费用和实际张数，不向 Google 发绘图请求。其他服务商的余额和限流也不能从这个本机账本推算。

## OpenAI 兼容 · 从作者连接到一次提交

1. 只在本机作者界面或 CLI 的隐藏输入通道配置密钥。正式基址示例为 `https://api.openai.com/v1`。作者填写同协议公网 HTTPS 服务时，裸域名自动补 `/v1`。指定过路径就保留该路径并去掉末尾斜杠。例如 `https://gateway.example/team/v1/` 的生成目标为 `https://gateway.example/team/v1/images/generations`。这里的 `.example` 是说明用域名。不要把完整接口地址当基址。
2. 画室预演只对请求做本地校验、拼接路径、确定模型与输入、计算摘要。无需读模型目录，不预先询价或试连。新连接、手填的能力和可选参数仍需本人确认。更换地址须重新核对凭据和外发授权。
3. 作者确认后，调用层记录动作和用量预留，连接器才可解析地址并建立 TLS。发送任何 HTTP 字节前，再由调用层检查是否仍获授权并持久化发送状态。检查中止会关闭连接。一次调用最多一个 POST，拒绝跳转、自动重试、备用地址和额外下载。
4. 请求只使用所选连接自己的 `Authorization: Bearer …`，不转发画室登录信息或 Render 令牌。响应只读取通过格式检查的 `x-request-id` 与允许的非负整数 token 统计。追踪号只供供应商核查，无法据此取图、取消或去重。参阅[认证与请求标识](https://developers.openai.com/api/reference/overview/)。

## OpenAI 接口和字段

| 操作 | 追加到基址的路径 | 请求 | 接受的成功响应 |
| --- | --- | --- | --- |
| 图像生成 | `/images/generations` | UTF-8 JSON，含 `model`、`prompt` 和 `n=1`。有值才加 `size`、`quality` | 唯一的 `data[0].b64_json` |
| 参考图编辑 | `/images/edits` | `multipart/form-data`。同样的文字字段，另按作者选定顺序重复提交 `image[]` 文件。文件名固定为顺序号，不带本机路径 | 同上 |
| LLM 文字 | `/chat/completions` | UTF-8 JSON，含 `model` 与 `messages`。如填系统提示，先发一条 `system`，再发一条 `user` | 一条 `choices`，`finish_reason=stop`，`message.role=assistant` 且 `content` 为非空文字 |

[生成接口](https://developers.openai.com/api/reference/resources/images/methods/generate/)和[图像指南](https://developers.openai.com/api/docs/guides/image-generation)说明 GPT Image 默认返回内联图像，旧参数 `response_format` 不适用。画室不发此参数，不假定所有兼容服务支持文件网址、流式响应或相同的质量选项。[编辑接口](https://developers.openai.com/api/reference/resources/images/methods/edit/)提供了多张文件的表单示例。画室不发 URL、文件 ID、蒙版或未经授权的图片。

[Chat Completions 接口](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/)可返回工具调用、拒绝或未完成的结果。画室只接收完整助手文字。结构化输出由节点按配置再做字段校验，不给模型发送工具定义或文件权限。文字中的 URL、命令和路径只作数据。

### 参数与上限

- 模型 ID 最多 256 个可打印字符，不能以空白开头或结尾。连接器不会自动更换模型。密钥为 8 至 4096 个 ASCII 字符，限字母、数字和 `._~+/=-`，不带 `Bearer ` 前缀，不能以 `lab-` 起头。
- 发送给供应商的每段文字与接收的助手文字分别限 32000 个 Unicode 码点，每段 UTF-8 最多 128000 字节。仅允许 LF 换行控制符。画室接单、节点与模板各自的输入限制仍然生效。
- `size` 留空时省略，可明确选择 `auto`、`1024x1024`、`1536x1024`、`1024x1536`。`quality` 留空时省略，可明确选择 `auto`、`low`、`medium`、`high`。对具体模型请只声明它支持的子集。画室目前未开放任意分辨率或其他质量档。
- 编辑接受 1 至 4 张 PNG，单张不超过 16 MiB，合计不超过 32 MiB。摘要按图片顺序计入，MIME 随机边界不影响逻辑请求摘要。只发送调用层交付的已批准字节。导入、规范化与用途检查由本地素材库完成。
- 成功响应须为 HTTP 200、`application/json` 和 UTF-8。支持有效的 Content-Length 或 HTTP/1.1 分块，不接收内容压缩和无长度响应。文字响应体上限 512 KiB，图像响应体上限为 16 MiB 原图的 Base64 预算加 1 MiB。拒绝重复字段、非有限数和异常庞大的 JSON 结构。
- 内联图像经严格 Base64 解码后限 16 MiB、每边最多 3200 像素。仅接受完整单帧 PNG、JPEG、WebP。指定具体尺寸时要求完全一致。不接受多图、URL、动图、截断或尺寸超限结果。原始字节独立保存，处理链使用白底合成、去元数据的 RGB 图像。色彩和透明度可能与原件显示不同，查原始效果请下载作者原件。

## 两种协议共享的传输边界与异常

正式模式只接收 ASCII HTTPS 基址，允许明确端口及由字母、数字、点、短横线、下划线、波浪号组成的非空路径段。拒绝嵌入用户信息、查询、片段、路径跳转、百分号编码、完整操作后缀或重复 `/v1/v1`。本地纯校验不证明服务可达。

默认直连时使用一轮 DNS 解析，所有返回地址都须通过公网检查。优先连接首个数值地址。仅在 TCP 尚未建立时可尝试同一批地址中另一协议族的首个地址。TCP 一旦建立就不再换地址。原主机名用于 TLS 校验。禁用回环、内网、组播和保留地址。系统 DNS 若给出内网或代理占位地址，连接会在发送前停止并提示 `provider_dns_policy`。不自动使用系统 HTTP 代理。TLS 至少 1.2，使用正常根证书和主机名校验，不修改系统信任。详见 [Python TLS 客户端](https://docs.python.org/3.13/library/ssl.html#ssl.PROTOCOL_TLS_CLIENT)和[地址分类](https://docs.python.org/3.13/library/ipaddress.html)。

若使用 [Mihomo 的 Fake IP](https://wiki.metacubex.one/config/dns/)，系统可能返回 `198.18.x.x` 等[非公网地址](https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml)。只有正式 Google Gemini 官方基址可在连接设置中显式指定 `proxyPort`（1024 至 65535，零或空白为直连）。仅向 `127.0.0.1` 的该端口发起 [HTTP CONNECT](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.6)，目标固定为 `generativelanguage.googleapis.com:443`。代理负责域名解析并可获知目标、时间和流量大小，请只选可信本机代理。不接受代理账号、远程代理、SOCKS 专用端口或自定义目标。收到 HTTP 200 后按原主机名建立 TLS，通过证书和发送前授权检查才向供应商写认证头、路径和内容。代理拒绝、超时或证书错误不回退、不重试。建隧道计入 15 秒建连预算。

该端口进入连接修订、预演和外部动作记录。修改使旧预演、授权及素材许可失效，收件方不变时可保留原密钥绑定。模型目录与生成使用同一个显式设置，仍须分别确认。

连接配置为 5 至 600 秒，默认 180 秒。这个预算从本次传输开始计算，包含 DNS 等待（至多 10 秒）、TCP 与 TLS 建连（合计至多 15 秒）、发送前检查、写入和响应读取。供应商处理时间占用同一预算。普通客户端停止等待不会取消已经提交的单。若系统解析调用较晚返回，解析线程无权连接或发出请求。

| 动作证据 | 连接器状态 | 作者处置 |
| --- | --- | --- |
| 参数、目标、证书、连接检查未通过，HTTP 尚未发出 | `unsent` | 查连接和参数。修正后自行预演并确认 |
| 400、401、403、404、405、413、415、422、429 | `rejected` | 供应商明确拒绝。核对模型、权限、余额和配额。费用仍以供应商记录为准 |
| 可能发出后超时、中断、跳转、5xx、无法解析、图片无效、文本不完整等 | `unknown` | 查原单与供应商账单，避免立即重发。已占用次数留待核对 |
| 完整且符合约定的结果 | 返回产物及可用的回执 | 还需调用层完成归档和结算。收到响应不代表本机交付已完成 |

[官方错误说明](https://developers.openai.com/api/docs/guides/error-codes)列出的 429 可能涉及限速或配额。画室不会按 `Retry-After` 自动重试。错误不回显上游正文、原始响应头或密钥。仅保留受限字符的追踪号，丢弃可疑标识或用量字段。成功文字若含密钥或常见凭据特征会被拦截。原件若直接包含密钥或解出的常规图片元数据含密钥也会被拦截。此检查无法防御恶意服务对数据重编码，请只配置可信服务。

## 开发者复测

只运行本地单测无需新依赖。在 `v2-m24` 目录的 PowerShell 执行下列命令。

```powershell
& .\.local\atelier-v2\runtime\python\python.exe -I -B -X utf8 .\v2\tests\test_transport.py -v
& .\.local\atelier-v2\runtime\python\python.exe -I -B -X utf8 .\v2\tests\test_gemini.py -v
```

独立供方演练另需开发机的 Python 3.13、Pillow 和 cryptography。产品运行不需要这套开发环境。下面的例子要求两个此前不存在的专用目录，默认由系统分配回环端口。

```powershell
$tag = [Guid]::NewGuid().ToString('N')
python -B -P -X utf8 .\v2\tests\test_transport.py --lab --temp ".\.local\peer-$tag" --out ".\.local\proof-$tag"
```

测试控制器用私有管道给便携 Python 传入专用假密钥与测试 CA。此模式只允许 `https://127.0.0.1:明确端口`，只信本次测试 CA。供方进程单独记录 `peer/requests.json`、`peer/counts.json` 和合成原图。`connection.json` 记录便携客户端回执和两侧摘要、失败分类、送达增量。检查零新增时先看正例，再核对错误 CA 和发送前撤权两项。程序退出后测试服务关闭。所有结果只代表隔离协议验证。
