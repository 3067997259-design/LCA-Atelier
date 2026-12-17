# 用命令行搭画室工作流

[返回操作卡](README.md) · [只领已发布的图](CLIENT.md) · [作者命令源码](atelier2/cli.py)

先双击 `Start-Atelier.cmd`。下面的示例在 PowerShell 7 中运行。`atelier.cmd` 用本机作者身份编辑和试跑，`Render.cmd` 用独立调用身份领取已发布的图。两个入口都不要求手填密钥。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2'
.\atelier.cmd flow list
.\atelier.cmd release list
.\atelier.cmd node list
.\atelier.cmd node describe Frame
```

**先看两个数字。** `--expect` 是这张草稿当前修订号，改图时必填。`--epoch` 是发布入口的切换编号，发布和回滚时必填。改草稿不会切换入口，切换入口也不会改草稿。出现冲突时打开当前图和差异，确认别人或另一个窗口改了哪里，再决定如何接续。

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

下面发布第一节的海岸草稿。`flow plan` 仅检查影响，返回的 `approval` 可以作为本次预演的核对值。确认看到的版本、画法和最大张数符合预期后再执行第二组。发布会改变**本机正式入口**，不向外部服务发送内容。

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
| 新图和名称 | `flow new 名称 --template sample`，模板可选 `blank / sample / direct / jury / branch`。`flow rename 图ID 名称 --expect N` |
| 调整位置或移除 | `node move 图ID 节点ID X Y --expect N`、`node remove 图ID 节点ID --expect N` |
| 断开一条线 | `edge disconnect 图ID 线ID --expect N`。移除节点时与之相连的线也会删除 |
| 在一条线上插入 | `edge insert 图ID 线ID Signature --id finalMark --param name=清风 --expect N`。自动接好两端，并适当移动右侧节点。先用 `edge list` 核对图像端口 |
| 收起和恢复 | `flow archive 图ID --expect N` 和 `flow unarchive 图ID --expect N`。仅用于自建工作流，草稿修订、已发布版本和历史原图不变 |
| 指定试跑上下文 | `run preview 图ID '图书馆全景，晴汐坐在窗前' --context place=library --context subject=晴汐 --context encounter=2 --expect N --wait`。每项只填一次，相遇次数的常用非负整数字符串转为数字。不能与 `--from` 混用 |
| 指定发布校验 | 在 `flow plan` 和 `release publish` 两条命令里都加同一个 `--probe-run 运行号`。它必须来自这一修订的成功试跑。核对计划中 `probe` 的请求及上下文，发布时会新开校验作业。默认样例是内置书架请求 |
| 读取旧稿 | `flow show 图ID --rev N`。`flow diff 图ID --rev N` 显示指定修订到当前修订的变化 |
| 查看运行 | `run list` 默认返回最近 40 笔，`run list --offset 40` 继续查看。`run show 运行号` 读取候选、理由和本单绘制次数。`--wait` 默认最多等 60 秒，`--wait 120` 自定秒数。省略时立即返回当前状态 |
| 查看更多参数 | `.\atelier.cmd flow --help`、`.\atelier.cmd flow replace --help` 等 |

- PowerShell 中带空格的值应整体加引号，例如 `--param 'pattern=海风来信 {text}'`。开关使用 `true` 或 `false`。命令中的 ID 以英文字母开头，可含数字、连字符和下划线，最长 48 位。
- 加 `--json` 时输出一行 JSON。成功含 `ok=true`，草稿对象直接含 `id`、`rev`、`graph`。失败含 `ok=false`、`code`、`status`、`error`。退出码 0 表示命令完成，2 表示检查、冲突或等待失败，3 表示服务或本机文件异常。
- 提交试跑后若未等待，成功回执仅说明已受理。查单成功仍须看 `state`。全拒、失败和待核对都不交图。连接中断或超时后先查 `run list` 与 `run show`，不要直接再试跑。草稿保存或发布时中断，先查当前修订或入口。
