# 一册书的四个时点

**W1 离线交换包 · w1-kit/1 · 2026-12-20**  
给世界引擎、应用适配器和画室的共同练习。所有人物、时钟、尺寸、照片标记和权限均为合成数据。没有真实存档、图像素材或授权。不要写入正式设定。

把整个 `world-kit` 目录复制到任意本地位置。只需 CPython 3.11 或以上版本的标准库，实测 Windows x64 的 CPython 3.13.14。无需安装画室、LCA、模型、网络服务或第三方包。在复制出的文件夹内打开 PowerShell 7。如果解释器不在 PATH，可把 `python` 换为 `& $Py`，其中 `$Py` 指向已安装的 python.exe。

## 三分钟核对

```powershell
python -I -B -X utf8 .\check.py --manifest
python -I -B -X utf8 .\check.py
python -I -B -X utf8 .\check.py --check .\snapshots\03-offer.json
python -I -B -X utf8 .\check.py --pair .\snapshots\03-offer.json .\snapshots\04-catch.json
python -I -B -X utf8 .\check.py --check .\invalid\double-holder.json
$LASTEXITCODE
```

前四条返回 0。默认检查读取 9 份合法快照、4 份非法快照、4 条合法 RC1 场景请求和 13 条故障向量，并比较模拟时间线。相邻镜头核对返回 `copy-a = same`。最后一条故意失败，退出码 2，`path` 为 `/facts/5`，规则为 `unique_property`。甲册被两个不同的人同时持有。删掉后来混入的那条断言，或将接稳后的事实另存为下一步，再用 `--check` 核对。

`--manifest` 比对整包文件及 SHA-256，不含清单自身。新增或修改文件时请把副本另存到包外，再用 `--check` 读取。清单只检查本次复制内容的一致性，不鉴定发布者身份。检查器只读输入，输出 UTF-8 JSON，不执行输入内容、不访问网络、不领取材料、不产生订单。

## 从哪里看起

| 入口 | 先核对什么 |
|---|---|
| [最小空镜](snapshots/minimal.json) · [天台](snapshots/roof.json) | 只有一个地点也可成页。天台的 110 cm 已含挡台 |
| [够书](snapshots/01-reach.json) → [取下](snapshots/02-take.json) → [递出](snapshots/03-offer.json) → [接住](snapshots/04-catch.json) | 第 13 天。递出时仍由晴汐托着甲册，接稳后才换成桃子，始终归图书馆所有 |
| [同款乙册](snapshots/05-other.json) · [未知是否同册](snapshots/05-unknown.json) · [另一分支](snapshots/02-branch.json) | 前两题分别接在第四步之后，互为替代。分支中的颜色只留在本机 |
| [字段与单位](FIELDS.md) · [验收表与回传清单](CHECKS.md) | 可接受的草案、未支持项、故障规则和需要另一侧独立回验的地方 |
| [输入](simulation/world.json) · [预期](simulation/expected.json) | 练习用本地原始记录，包含保密测试标记。不要整份导入画室或作为题面 |
| [独立回环题](rc1/loopback-only.json) · [原版场景 Schema](rc1/scene-v1.schema.json) · [回执 Schema](rc1/job-v1.schema.json) · [原向量](rc1/fixtures.json) | 回环题只含普通 RC1 字段，目标是合成占位。其余三个文件与原合同逐字节一致 |

## 检查延迟与恢复

```powershell
python -I -B -X utf8 .\check.py --trace
$point = Join-Path (Split-Path $PWD.Path -Parent) ("合成检查点 " + [guid]::NewGuid().ToString('N') + ".json")
python -I -B -X utf8 .\check.py --pause | Set-Content -Encoding utf8NoBOM -LiteralPath $point
python -I -B -X utf8 .\check.py --resume $point
```

`--trace` 给出合成内部对账，含两位观察者各自有权知道的内容和实际筛选结果。不要用完整对账代替任一观察者导出。第一进程在取书后输出状态，由外层 PowerShell 将其写到包外。第二进程先核对固定输入、原意图和步骤，再推进到递出、接住。应看到 `submitted=1`、`archived=[1]`、`accepted=[]`、`resumes=1`。三种场景的 `state_sha256` 相同。若 PowerShell 环境的管道编码不为 UTF-8，可先在当前窗口执行 `[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)`。检查点只含合成记录，完成后可单独移除。

## 本地导入和公开协议分开

在支持本草案的画室里，选择场景导入并打开 `snapshots` 中一个文件，核对作用域、入镜人物、来源和许可后只保存本地修订。每份草案都为 `local_only`。导入不授予模型外发、素材复用、公共发布、预算或世界回写权限。版本和关键语义无法保留就停止并回传差异。第 5 节递书原文允许单独打开，无须有上一幕的图片。

`visual-snapshot-draft/0` 不能 POST 到 `atelier.render/1`。普通回环题单独编写，不从草案截字段生成。RC1 只表达普通场景和人物，缺少物品实例、通用档案与按事实分级授权。有这些要求的任务停留在本地，不能把整份草案写进 request，也不能退回 legacy 另发一单。检查器不读取真实端点和凭据。未来做公开传输回验时，应由双方单独批准隔离环境，读取当次能力和完整目标后再决定是否创建新意图。

本包验证合成输入与确定性输出。真实 LCA 数据事务、应用崩溃恢复、模型画质、角色自主决策、百日日用与作者审美尚未验证。
