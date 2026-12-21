# 用命令行搭画室工作流

[四张操作卡](CARDS.md) · [离线场景、分支和复评](SCENES.md) · [受审模板与额度](REVIEW.md) · [只领已发布的图](CLIENT.md) · [连接协议与限制](PROTOCOL.md) · [作者命令源码](atelier2/cli.py)

以下命令使用**日用库**。首次练习如果只想操纵合成场景，请先读 [镜头命令实操](SCENES.md)。日用时先双击同目录的 `Start-Atelier.cmd`。下面的示例在 PowerShell 7 中运行。`atelier.cmd` 用本机作者身份编辑和试跑，`Render.cmd` 用独立调用身份取图。两者共用同一个本机画室。离线功能无需供应商凭据。要走真实服务，只在模型管理或专用隐藏输入框填写供应商密钥。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-p07\v2'
.\atelier.cmd flow list
.\atelier.cmd release list
.\atelier.cmd node list
.\atelier.cmd node describe Frame
```

**先看两个数字。** `--expect` 是要修改的草稿或配置项当前修订号。`--epoch` 是发布入口的切换编号，发布和回滚时必填。改草稿不会切换入口，切换入口也不会改草稿。出现冲突时打开当前图和差异，确认别人或另一个窗口改了哪里，再决定如何接续。

## Nano Banana · 从零到只确认一次

建议第一次先用 [画布操作说明](CANVAS.md)。下面是另一条独立路径，**不要在已拿到图后重复执行**。在本机用新的 ID，每条命令确认成功再继续。`--json` 便于脚本核验。允许脚本将 Key 经明确选择的私有匿名管道送入 `--key-stdin`，交互使用 `--ask-key`。请勿把密钥写在命令、文件、环境变量、提示词或工作流中。

### 到这里仍为零次供应商请求

~~~powershell
.\atelier.cmd model profiles --json
.\atelier.cmd connection add googleDesk --protocol google --ask-key
.\atelier.cmd connection list
.\atelier.cmd model add banana --connection googleDesk --connection-rev 1 --model-id gemini-3.1-flash-image --capability image --builtin
.\atelier.cmd preset add boat --model banana --aspect-ratio 3:4 --image-size 1K
.\atelier.cmd flow new '纸舟试画' --id boatFlow --template blank
.\atelier.cmd node add boatFlow Request --id start --expect 1
.\atelier.cmd node add boatFlow Generate --id paint --param preset=boat --expect 2
.\atelier.cmd node add boatFlow Output --id out --expect 3
.\atelier.cmd edge connect boatFlow start.text paint.text --id a --expect 4
.\atelier.cmd edge connect boatFlow paint.image out.image --id b --expect 5
.\atelier.cmd flow validate boatFlow --expect 6
$line = '浅蓝色纸舟漂在清晨的水面，橘色的太阳刚刚升起。'
$check = .\atelier.cmd run estimate boatFlow $line --expect 6 --json | ConvertFrom-Json
$check | Format-List
$check.actions | Format-List target,model,prompt,system,kind,aspect_ratio,image_size,parameterSources,refs,pending
~~~

核对 `ok`，仅有 1 个动作、1 笔原生文生图请求、`pending=false`、目标为官方域名与准确型号、无参考图。`variableOutput=true` 表示服务端实际张数与金额未知。到此可关窗口，无需批准。`--expect 6` 来自上面刚从空白搭好的图，模板新稿的修订号不同。

### 作者选择继续才支付可能发生的费用

下面的 `preview` **实际提交**。仅作者同意第一个真实请求时运行一次。预演签名限本机约 10 分钟、限同一输入与修订、使用一次。两个明确选项分别接受按请求计数、实际输出张数无法保证。样例等 210 秒，等待超时不撤销已经受理的单。

~~~powershell
$trial = .\atelier.cmd run preview boatFlow $line --expect 6 --approval $check.approval --accept-cost count --accept-output variable --wait 210 --json | ConvertFrom-Json
$trial | Format-List
~~~

查单、取供方文件都不重画。丢失运行号时先看 `run list`。若输出为待核对、超时或窗口意外关闭，请先查同一笔，切勿自动重发。交付 PNG 也可直接从 GUI 的「运行记录」下载。

~~~powershell
.\atelier.cmd run list
$details = .\atelier.cmd run show $trial.id --json | ConvertFrom-Json
$one = $details.actions | Where-Object kind -eq image
.\atelier.cmd action show $one.id --run $trial.id
.\atelier.cmd action original $one.id --out .\boat-source
~~~

### 可选，准备对外接单

只看首图不用做。`plan` 检查同修订成功试跑。`publish` 另授**公开新单**最多 1 次外发、并行 1、1 小时。发布本身不重画。先看 `canPublish` 为真，检查 `epoch`、模型、快照与试跑号。没有授权意愿就不运行第二块。

~~~powershell
$plan = .\atelier.cmd flow plan boatFlow --expect 6 --probe-run $trial.id --json | ConvertFrom-Json
$plan | Format-List
~~~

~~~powershell
.\atelier.cmd release publish boatFlow --expect 6 --probe-run $trial.id --approval $plan.approval --epoch $plan.epoch --accept-cost count --accept-output variable --cap 1 --parallel 1 --hours 1
.\atelier.cmd action grants
~~~

独立客户端按[查单与异步模式](CLIENT.md)执行。需要阻止后续计费时，核对授权编号后撤销，并按当前修订停用连接。已发出的部分仍可能收费。网页关闭和释放终端不会停止服务。

~~~powershell
.\atelier.cmd action grants
.\atelier.cmd connection list
# 用实际的授权编号和当前连接修订替换两处占位
.\atelier.cmd action revoke 填入授权编号
.\atelier.cmd connection set googleDesk --expect 填入修订号 --disable
~~~

### 手动声明、修订与模型目录

| 需要 | 操作 |
| --- | --- |
| 仅允许少量组合 | 用 `--manual --aspect-ratios 'default,1:1,3:4,16:9' --image-sizes 'default,1K'` 代替 `--builtin`。内置型号也可缩小范围。手填从不放宽适配器 |
| 参考图编辑 | 另建 `--capability edit` 的模型和预设，可用 `--max-refs 2` 主动收窄。`2K` 编辑要选定画幅或连接合法上游。`gemini-2.5-flash-image` 只允许省略分辨率 |
| 节点覆盖 | `node set boatFlow paint aspect_ratio=16:9 image_size=1K --expect 6`。空字符串跟随预设，`image_size=omit` 明确不发。预设与手动列表用 `default` 省略。OpenAI 的 `auto` 将原值发出 |
| 保密与地址 | `connection set googleDesk --expect 1 --ask-key` 轮换。`--forget` 遗忘并停用。换协议或基址需输入新 Key 或停用。地址变更后原模型 `receiverChanged=true`，单独改名不能重绑 |
| 本机代理 | 用 `connection list` 核对当前修订。Google 原生和 OpenAI 兼容的公网连接均可用 `connection set googleDesk --expect N --proxy-port 7897` 指定回环 HTTP 或混合端口，`--direct` 恢复直连。两者互斥。不指定则沿用原值。地址不变时无需重填 Key，更新修订后须重新预演并确认，原授权与素材许可失效 |
| 重新声明 | 核对现连接的实际收件方后，用 `model set banana --expect 1 --connection googleDesk --connection-rev 2 --model-id gemini-3.1-flash-image --capability image --builtin --confirm-receiver`。替换成实际修订。必须重新核对预设、素材和外发。新收件方未选中的参数与 Skill 不继承 |
| 可选目录 | `connection directory googleDesk --expect 1 --pages 2` **只看目标和路由**。显式另加 `--confirm` 才发 GET。配置过密钥时会带上该连接的 Key。Google 原生每页 100，例中最多两页，可选 1–3 页。OpenAI 兼容只请求一页。不带场景或图片，不修改模型。可选 `--ticket` 加未使用的 32 位小写十六进制的本次读取编号，另一终端同连接、修订与编号用 `--cancel` 代替 `--confirm`，仅阻止尚未读取的页 |

### 上游约束、结构端口和写作资料

先保留启用状态下的 `googleDesk`、`boat`。按需独立配文字模型。以下只在本机写配置与预演。

~~~powershell
.\atelier.cmd model add writerG --connection googleDesk --model-id gemini-3.6-flash --capability text --builtin
.\atelier.cmd preset add composeG --model writerG
.\atelier.cmd flow new '上游选择画幅' --id layoutDemo --template layout
.\atelier.cmd node set layoutDemo rewrite preset=composeG --expect 1
.\atelier.cmd node set layoutDemo paint preset=boat --expect 2
.\atelier.cmd node list layoutDemo --json
.\atelier.cmd run estimate layoutDemo $line --expect 3 --json
.\atelier.cmd run estimate layoutDemo $line --expect 3 --stop-at rewrite --json
~~~

第一份预演是整链 2 次，第二份只运行到文字 1 次。图形节点的 `ratioBinding` 显示枚举交集、来源和待定状态。文字 `system` 会显示实际共享的约束。`readDownstream=false` 取消发送能力摘要，画室仍严格检查模型返回值。若分步批准，按下方「固定一段文字」使用相同 `--stop-at` 及签名，固定时 `--run` 必须来自同工作流同修订。改变可用比例或重绑预设后，再次预演。

从上面的第三版继续。此例保留端口 `f_ratio`，把 JSON 输出限制成两个比例和一个观察位置。可选字段用类型末尾的 `?`，`enum` 以逗号分隔。布尔和数字要求真正的 JSON 标量，`false` 与 `0` 不会被忽略。额外端口可接「结构细节」，`node list` 的 `ports` 给出每个实例的类型。想直接用多根线，导入 [分镜工作流](examples/nano-custom.json)。

~~~powershell
.\atelier.cmd node schema layoutDemo rewrite --expect 3 --field 'ratio=aspect_ratio:enum:3:4,16:9' --field 'view=viewpoint:string' --field 'inside=indoor:bool' --field 'level=floor:number?'
.\atelier.cmd node list layoutDemo --json
.\atelier.cmd skill add dawn --name '清晨' --content '画面色彩清淡，把视线引向纸舟。'
.\atelier.cmd model set writerG --expect 1 --skills dawn
.\atelier.cmd node set layoutDemo rewrite skill=dawn --expect 4
.\atelier.cmd run estimate layoutDemo $line --expect 5
.\atelier.cmd skill set dawn --expect 1 --content '薄雾，斜射的晨光。'
.\atelier.cmd skill history dawn
.\atelier.cmd skill copy dawn --from-rev 2 --id mist
.\atelier.cmd skill rollback dawn --from-rev 1 --expect 2
.\atelier.cmd node set layoutDemo rewrite 'skill=' --expect 5
~~~

模型推荐不会自动附加。只选在改写节点的资料进入系统提示，绘图节点选用的资料进入绘图前缀。`skill set dawn --expect 3 --disable` 停用。回滚会新建修订。取消推荐用 `model set writerG --expect 2 --skills -`。资料涉及收件内容，旧预演不能批准新版本。使用 `node schema` 时，先断开不再存在的端口，改名保留字段 ID。改回纯文字需先断开取值线、修改绘图画幅来源，再同时提交 `field=text` 与 `structure=`。

## OpenAI · 从空白到首张模型图

以下命令使用新 ID。若已有同名项目，先用 `connection list`、`model list`、`preset list` 和 `flow list` 核对，另取新 ID 或复用已有配置。**每一步都确认成功再继续。** 隔离协议演练已经验证以下操作，真实供应商的模型、价格和权限仍需本人核对。

### 1. 本地配置与预演，供应商新增请求为 0

示例对应 OpenAI Images。也可以换成同协议的公网 HTTPS 基址，保留服务方要求的路径前缀。请只声明手中模型确实支持的选项。`default` 表示请求省略这一字段。新建时不提供 `--sizes` 或 `--qualities`，对应字段只允许 `default`。没有目录接口也可以手填模型 ID。

```powershell
.\atelier.cmd connection add owner --base 'https://api.openai.com/v1' --ask-key
$modelId = Read-Host '请输入供应商的图像模型 ID'
.\atelier.cmd model add paint --connection owner --model-id $modelId --capability image --sizes 'default,1024x1024,1536x1024,1024x1536' --qualities 'default,medium,high'
.\atelier.cmd preset add paint --model paint --size 1536x1024 --quality medium
.\atelier.cmd flow new '蓝色纸舟' --id blankImage --template blank
.\atelier.cmd node add blankImage Request --id start --expect 1
.\atelier.cmd node add blankImage Generate --id paint --param preset=paint --expect 2
.\atelier.cmd node add blankImage Output --id out --expect 3
.\atelier.cmd edge connect blankImage start.text paint.text --id a --expect 4
.\atelier.cmd edge connect blankImage paint.image out.image --id b --expect 5
.\atelier.cmd flow validate blankImage --expect 6
$line = '蓝色纸舟停在岸边，灯塔位于右上角。'
$check = .\atelier.cmd run estimate blankImage $line --expect 6 --json | ConvertFrom-Json
$check | Format-List
$check.actions | Format-List node,kind,target,model,prompt,system,contextKeys,refs,size,quality,pending
```

`--ask-key` 使用[无回显输入](https://docs.python.org/3.13/library/getpass.html)，不能隐藏时中止。**请勿将密钥粘在命令本身、提示词、环境变量或文件里。** 自动化可明确选择 `--key-stdin`，由父进程通过专用匿名管道送入一行 ASCII 密钥再关闭写端。输入重定向自普通文件、直接终端输入和多行拼接均不接受。连向新地址须重新输入密钥或停用后保存。启停、轮换与预设修改使用各自的当前修订号。

预演应显示本人选择的目标、模型、外发文字、参数、最多 1 次动作和 1 张图。`pending=true` 表示还有上游文字未生成，可先按下文分步运行。多行含引号的请求可在预演和试跑中同时用 `--request-file .\request.txt` 替代 `$line`，按 UTF-8 读取，CRLF 变为 LF。画室入口限 8192 字、128 行、32 KiB。向供应商发送的最终文字另受[协议上限](PROTOCOL.md)约束。

### 2. 只批准这一次，可能计费

先确认 `$check.ok` 为真、目标及输入正确。`--accept-cost count` 表示接受金额未知，仅按次数和张数设限。预演凭据约 10 分钟有效，绑定本次修订、配置和输入，消费一次即失效。修改后须重做预演。

```powershell
$trial = .\atelier.cmd run preview blankImage $line --expect 6 --approval $check.approval --accept-cost count --wait 210 --json | ConvertFrom-Json
$trial | Format-List
```

等待超时或报错请先查单，不要重新授权和提交。只有 `state=delivered` 表示已交图。关闭终端后，可用 `run list` 找回运行号。在同一会话内，以下命令只查原单并下载**供应商原件**，不会重新出图。

```powershell
$details = .\atelier.cmd run show $trial.id --json | ConvertFrom-Json
$image = $details.actions | Where-Object kind -eq image
.\atelier.cmd action show $image.id --run $trial.id
.\atelier.cmd action original $image.id --out .\original
```

下载名省略后缀时按原始格式补齐。已有同名文件不会被替换。`action original` 返回的文件可能与规范化后的交付 PNG 不同。`action list --run 运行号` 可用于较早的订单。

### 3. 可选发布，允许独立调用方再花费

发布已有完整试跑回执的外部图不会重画。**发布授权会让调用方发起新的可能计费请求。** 只看第一张图就停在上一步。下面先检查发布内容，`canPublish` 须为真。

```powershell
$plan = .\atelier.cmd flow plan blankImage --expect 6 --probe-run $trial.id --json | ConvertFrom-Json
$plan | Format-List
```

确认后再单独执行。这里给公开入口 1 小时、并发 1、累计 2 次外发动作。文字改写加生图通常消耗 2 次。`--cap` 取 1 至 1000，`--parallel` 取 1 或 2，`--hours` 取 1 至 720。

```powershell
$live = .\atelier.cmd release publish blankImage --expect 6 --probe-run $trial.id --approval $plan.approval --epoch $plan.epoch --accept-cost count --cap 2 --parallel 1 --hours 1 --json | ConvertFrom-Json
.\atelier.cmd action grants
```

如需验证一次新单，按[独立调用说明](CLIENT.md)使用 `Render.cmd`。传入新的文字且不指定幂等键会再画一张。使用 `--id 已发布订单运行号` 重领只取已存交付图。回切时使用 `.\atelier.cmd release rollback $plan.active --epoch $live.epoch`。回切不会恢复已消费的额度。

### 4. 停用、换模型与核对费用

| 作者意图 | 命令 |
| --- | --- |
| 停用连接，阻止后续外发 | `connection list` 查当前修订，然后 `connection set owner --expect N --disable`。恢复用 `--enable`，旧授权不会自动复活 |
| 轮换或撤销密钥 | `connection set owner --expect N --ask-key` 或 `connection set owner --expect N --forget`。撤销时同时停用 |
| 编辑画布中创建的预设 | `preset list` 后用 `preset set paint --expect N --size 1024x1024 --quality high`。图形界面刷新后读取同一修订，已发布的参数仍保持旧值 |
| 更换供应商模型 | `model set paint --expect N --model-id 新模型名`。也可另建模型和预设，用 `node set blankImage paint preset=新预设ID --expect 图修订` 更换 |
| 紧急撤权 | `action grants` 查看授权 ID，`action revoke 授权ID` 禁止该授权的未发动作，`action cancel 运行号` 停止单笔运行的未发动作 |
| 核对已发或不确定的请求 | `action list` 与 `action show 动作ID` 查看脱敏状态、用量和追踪号。只有实际确认供应商记录后，才用 `action ack 动作ID --note '核对说明'` 标记已核对。占用仍保留 |

停用、撤销或停止等待都不能保证已经发出的请求不计费。可继续下载本地原件。

## 固定一段文字，再换绘图参数

另行手填支持 Chat Completions 的模型。以下命令假设 `owner` 连接已启用且支持两种协议，也可以另建文字连接。

```powershell
$writer = Read-Host '请输入供应商的文字模型 ID'
.\atelier.cmd model add writer --connection owner --model-id $writer --capability text
.\atelier.cmd preset add writer --model writer
.\atelier.cmd flow new '改写再固定' --template rewrite --id compose
.\atelier.cmd node set compose rewrite preset=writer --expect 1
.\atelier.cmd node set compose paint preset=paint --expect 2
$part = .\atelier.cmd run estimate compose $line --expect 3 --stop-at rewrite --json | ConvertFrom-Json
$part.actions | Format-List
```

确认只批准这一笔文字调用，再执行下一组。应看到 `partial`，看过文字后决定是否固定。本次不调用图片模型。

```powershell
$step = .\atelier.cmd run preview compose $line --expect 3 --stop-at rewrite --approval $part.approval --accept-cost count --wait 210 --json | ConvertFrom-Json
.\atelier.cmd run show $step.id
```

```powershell
.\atelier.cmd node freeze compose rewrite --run $step.id --id pinned --expect 3
$next = .\atelier.cmd run estimate compose --from $step.id --expect 4 --json | ConvertFrom-Json
$next.actions | Format-List
```

预演应只剩生图，提示词来自已保存的文字端口。确认后可用 `run preview compose --from $step.id --expect 4 --approval $next.approval --accept-cost count --wait 210` 完成第二段。以后改变图片节点的 `size`、`quality` 或 `preset`，仍用原请求与上下文重复预演，只有再次批准图片调用才会再生图。更换输入会使固定文字校验失败。

LLM 节点的 `instruction` 是系统提示，`pattern` 保留一次 `{text}`。`field=text` 使用纯文字。若选 `prompt`、`camera` 或 `notes`，请在系统提示里明确要求模型只返回这三个字符串字段组成的 JSON 对象。字段错误会中止下游。

## 素材版本和参考图

只使用你有权处理和发送的素材。导入时 `--expect` 指上一版本，首次填写 0。本地导入与授权不会接触供应商。`material export` 保存的是外发前可检查的规范化 PNG，原件在素材库保留。

```powershell
.\atelier.cmd material import q --file .\q-1.png --expect 0 --label '人物初稿' --purpose actor
.\atelier.cmd material import q --file .\q-2.png --expect 1 --label '人物二稿' --purpose actor
.\atelier.cmd material import s --file .\s-1.png --expect 0 --label '全景' --purpose wide
.\atelier.cmd material list
.\atelier.cmd material export q --version 2 --out .\q-normalized
```

确认目标连接接受 `images/edits`，并逐版判断是否允许外发。先执行 `.\atelier.cmd connection list`，看清地址和连接的 `rev`。下面假定接收方连接仍为 r1，若已经更改，请核对新目标后填写实际的 `--connection-rev`。许可的 `--expect` 指这一连接与素材版本组合的许可修订。禁止时使用当前修订和 `--deny`。

```powershell
$editor = Read-Host '请输入支持参考图编辑的模型 ID'
.\atelier.cmd model add editor --connection owner --model-id $editor --capability edit --sizes 'default,1536x1024' --qualities 'default,medium'
.\atelier.cmd preset add editor --model editor --size 1536x1024 --quality medium
.\atelier.cmd flow new '参考图' --template reference --id twoRefs
.\atelier.cmd node set twoRefs refs 'selection=q@2:actor,s@1:wide' --expect 1
.\atelier.cmd node set twoRefs paint preset=editor --expect 2
.\atelier.cmd material permission q --version 2 --connection owner --connection-rev 1 --expect 0 --allow
.\atelier.cmd material permission s --version 1 --connection owner --connection-rev 1 --expect 0 --allow
.\atelier.cmd run estimate twoRefs $line --expect 3
```

预演核对目标、顺序和图片摘要。素材用途可选 `actor` 人物、`wide` 全景、`close` 近景、`object` 物品、`style` 风格。模型图节点只接收明确绑定的版本。替换或反序后须重新预演。

## 从空图得到第一张卡片

这些命令在新图上从修订 1 开始。内容或布局变化才会产生新修订。每一步都可以打开画布查看。如果中途有其他修改，后续命令会拒绝过期修订，请先查 `flow show`。

```powershell
$f = 'card' + [guid]::NewGuid().ToString('N').Substring(0, 6)
.\atelier.cmd flow new '海岸的信' --id $f --template blank
.\atelier.cmd node add $f Request --id start --x 0 --y 42 --expect 1
.\atelier.cmd node add $f Card --id paint --param scene=coast --x 258 --y 42 --expect 2
.\atelier.cmd node add $f Frame --id frame --param color=paper --param width=12 --x 516 --y 42 --expect 3
.\atelier.cmd node add $f Output --id out --x 774 --y 42 --expect 4
.\atelier.cmd edge connect $f start.text paint.text --id a --expect 5
.\atelier.cmd edge connect $f paint.image frame.image --id b --expect 6
.\atelier.cmd edge connect $f frame.image out.image --id c --expect 7
.\atelier.cmd flow validate $f
.\atelier.cmd run preview $f '海边白浪和蓝色风筝 0731' --expect 8 --wait
```

在画室运行记录中查看原图。下面改变边框颜色和宽度，再比较修订。图像每边增加 25 像素，总宽和总高应各增加 50 像素。

```powershell
.\atelier.cmd node set $f frame color=ink width=37 --expect 8
.\atelier.cmd flow diff $f --rev 8
.\atelier.cmd run preview $f '海边白浪和蓝色风筝 0731' --expect 9 --wait
.\atelier.cmd flow show $f
```

## 一次换掉一段画法

保留原评审，先用一个程序模拟的 Agent 替换参考、镜头文本和绘制三个节点。下列命令创建另一张草稿，不会自动发布。

```powershell
$j = 'jury' + [guid]::NewGuid().ToString('N').Substring(0, 6)
.\atelier.cmd flow new '图书馆二遇' --id $j --template jury
.\atelier.cmd node set $j refs order=place-first use=both --expect 1
.\atelier.cmd flow replace $j refs shot paint --with Agent --id agent --expect 2
.\atelier.cmd flow diff $j --rev 2
.\atelier.cmd flow show $j
$test = .\atelier.cmd run preview $j '桃子看到晴汐在图书馆踮脚取书 0316' --expect 3 --wait --json | ConvertFrom-Json
.\atelier.cmd run show $test.id
```

`agent` 会继承可匹配的参考顺序、文本模板和绘制参数。选区须只有一个外部输入和一个对外输出口。同名字段不一致可用 `--param 字段=值` 指定。上下游端口类型不匹配时不保存。对同类型输入输出的处理步骤，可用 `flow replace 图ID 节点ID --with bypass --expect 修订号` 直接旁路。

下面在旧批次上试两种选法。程序重评只看原候选，重新汇总只看原票。两者都不重画。仅支持包含一组程序评审与汇总的旧运行，缺少原件、票据或版本不符时会停止。

```powershell
.\atelier.cmd run rereview $test.id --profile color --threshold 0 --wait
.\atelier.cmd run aggregate $test.id --rule median --threshold 0 --wait
```

把旧修订恢复为新草稿可以撤销、再做。删除整段原评审，换成直接绘一张卡片时，使用 `--from` 再试旧请求会重新画。

```powershell
.\atelier.cmd flow restore $j --rev 2 --expect 3
.\atelier.cmd flow restore $j --rev 3 --expect 4
.\atelier.cmd flow replace $j agent judge select --with Card --id direct --expect 5
.\atelier.cmd run preview $j --from $test.id --expect 6 --wait
```

## 预演、发布、回切

下面发布海岸卡片草稿。`flow plan` 仅检查影响，返回的 `approval` 可以作为本次预演的核对值。确认看到的版本、画法和最大张数符合预期后再执行第二组。发布会改变**本机正式入口**，离线卡片不会调用供应商。**若当前入口已是外部图，请勿照抄前后两次回切对照的 `Render.cmd` 命令，以免给外部图发新单。**

```powershell
$line = '海边白浪和蓝色风筝 0731'
$plan = .\atelier.cmd flow plan $f --expect 9 --json | ConvertFrom-Json
$plan | Format-List
.\Render.cmd $line
```

```powershell
$live = .\atelier.cmd release publish $f --expect $plan.rev --epoch $plan.epoch --approval $plan.approval --json | ConvertFrom-Json
$live | Format-List
.\Render.cmd $line
```

保持同一调用程序、同一句话，回切后再取一次。`Render.cmd` 不填请求键会为每次调用生成新键，旧运行仍可按 ID 原样领取。

```powershell
.\atelier.cmd release rollback $plan.active --epoch $live.epoch
.\Render.cmd $line
```

## 导出与导入

想在图形界面打开命令行文件，可以用画布左上文件夹检查和导入。画布导出的 JSON 也可以交给下方的 `flow inspect`。如果从界面导出的是尚未保存的修改，导入新草稿可保留两份各自的修改。

导出的 JSON 只含草稿 ID、名称、修订和图，不能替代作者空间备份。空图、断线中的草稿均可保存。`inspect` 在本机检查结构和差异，不执行。`save` 只将图保存到目标草稿，保留目标名称。`--sha256` 可防止预审与保存之间文件被换。若要直接复制，优先用 `flow new '副本' --source 图ID --expect 修订号`。

模型图只带引用。导入时查看 `bindingWarnings`，核对预设是否缺失、是否意外指向同名的本机模型，以及素材和历史文字是否存在。密钥、连接配置、授权、历史产物和素材原件不会随图导出。导入后重新用 `run estimate` 核验具体目标和许可。

```powershell
$file = Join-Path $env:TEMP "$f.json"
$copy = $f + 'copy'
.\atelier.cmd flow show $f --out $file
.\atelier.cmd flow new '导入副本' --id $copy
$inspection = .\atelier.cmd flow inspect $copy --file $file --json | ConvertFrom-Json
$inspection.change
.\atelier.cmd flow save $copy --file $file --expect $inspection.rev --sha256 $inspection.file_sha256
.\atelier.cmd flow validate $copy
```

本例写到本机临时目录。长期保留时请把 `$file` 换成自己的本机路径。只处理真实目录下的 `.json` 文件，最多 1 MiB。不会覆盖已有导出，不把本机文件名交给画室服务。导出后如果同一草稿已有新修订，不能把旧导出直接写回该草稿。用 `flow restore` 恢复历史，或另建副本比较。

## 查询与错误

| 要做的事 | 命令形式 |
| --- | --- |
| 现有草稿、节点和端口 | `flow list`、`flow show 图ID`、`node list 图ID`、`edge list 图ID`、`node describe Card` |
| 新图和名称 | `flow new 名称 --template sample`，模板可选 `blank / sample / direct / jury / branch / model / rewrite / reference`。`flow rename 图ID 名称 --expect N` |
| 调整位置或移除 | `node move 图ID 节点ID X Y --expect N`、`node remove 图ID 节点ID --expect N` |
| 断开一条线 | `edge disconnect 图ID 线ID --expect N`。移除节点时与之相连的线也会删除 |
| 在一条线上插入 | `edge insert 图ID 线ID Signature --id finalMark --param name=清风 --expect N`。自动接好两端，并适当移动右侧节点。先用 `edge list` 核对图像端口 |
| 收起和恢复 | `flow archive 图ID --expect N` 和 `flow unarchive 图ID --expect N`。仅用于自建工作流，草稿修订、已发布版本和历史原图不变 |
| 指定试跑上下文 | `run preview 图ID '图书馆全景，晴汐坐在窗前' --context place=library --context subject=晴汐 --context encounter=2 --expect N --wait`。每项只填一次，相遇次数的常用非负整数字符串转为数字。不能与 `--from` 混用 |
| 指定发布校验 | 在 `flow plan` 和 `release publish` 两条命令里都加同一个 `--probe-run 运行号`。它必须来自这一修订的成功试跑。核对 `probe` 中的请求及上下文。离线图发布时重做本机校验。外部图须复用匹配的完整回执，另行批准公开额度 |
| 读取旧稿 | `flow show 图ID --rev N`。`flow diff 图ID --rev N` 显示指定修订到当前修订的变化 |
| 查看运行 | `run list` 默认返回最近 40 笔，`run list --offset 40` 继续查看。`run show 运行号` 读取候选、理由和本单绘制次数。`--wait` 默认最多等 60 秒，`--wait 120` 自定秒数。省略时立即返回当前状态 |
| 查看更多参数 | `.\atelier.cmd flow --help`、`.\atelier.cmd flow replace --help` 等 |

- PowerShell 中带空格的值应整体加引号，例如 `--param 'pattern=海风来信 {text}'`。开关使用 `true` 或 `false`。命令中的 ID 以英文字母开头，可含数字、连字符和下划线，最长 48 位。
- 加 `--json` 时输出一行 JSON。中文使用 Unicode 转义，`ConvertFrom-Json` 后可正常阅读。成功含 `ok=true`，草稿对象直接含 `id`、`rev`、`graph`。失败含 `ok=false`、`code`、`status`、`error`。退出码 0 表示命令完成，2 表示检查、冲突或等待失败，3 表示服务或本机文件异常。
- 提交试跑后若未等待，成功回执仅说明已受理。查单成功仍须看 `state`。全拒、失败和待核对都不交图。连接中断或超时后先查 `run list` 与 `run show`，不要直接再试跑。草稿保存或发布时中断，先查当前修订或入口。

## 同一请求试两到三份

`exp batch --stdin --json` 适合作者在内部做受控对照。它接收 JSON，含 `name`、`flow`、`rev`、`body`（请求对象）、`count`（2 或 3）。可用 `parentBudgetCap` 限制所有子单合计外发动作数，范围 1 到 6，默认等于份数。`maxParallel` 可填 1 或 2。纯本机试验不需要模型审批。

涉及外发时，对完全相同的请求和修订逐份预演。核对接收方、参考图、可能的返修或兜底与各自的最大动作数。把每次预演的一次性批准值依次放进顶层 `approvals` 数组，勿把批准值保存到工作流或日志。只有同意按次数限制且金额未知，才在同一层写 `"acceptCost":"count"`。若预演有 `variableOutput=true`，还须明确接受实际出图数量可能变化，写 `"acceptOutput":"variable"`。不支持快捷直跑。两份各可能外发两次时，总上限至少为 4。

先查返回的 `status`、`submissionError` 和 `childRuns`。若途中停止，已接单的子项可能仍在执行。用 `exp show 批次号 --json` 查明状态，避免重提交。可用 `exp cancel 批次号` 叫停尚未外发的动作。公开渲染入口仍每单最多交一图。

## 开发者复测

见 [P07 复测清单](TESTING.md)。演示、日用、开发验收和恢复副本各有独立身份。请勿指向原有工作区。模型行为在受限回环实测，本文的模型名、地址与上限示例都不代表账号已有权限或服务当前可用。
