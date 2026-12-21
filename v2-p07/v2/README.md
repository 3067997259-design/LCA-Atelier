# Atelier 画室 3.3.0 · 第七次 Persist

**第一次打开，请双击 [Start-Demo.cmd](Start-Demo.cmd)**。也可先看[带图上手页](Quickstart.html)或[四张操作卡](CARDS.md)。版本目录为 `D:\LCA-Atelier\v2-p07\v2`。

## 先看一次镜头变化

在工作台打开「场景」，选「天台 · 护栏与身高」。保留输入 C，选「镜头 · 直出构图」。预演后按当前修订试跑，在「作品与记录」看图。把晴汐的标称身高从 155 改为 165 cm，保存新修订，再试一次。正视时可对照头顶、脚底与护栏相交的位置。人物、物件、尺寸都来自合成样例。离线绘制和模拟评审只验证工作流、几何与记录。

换到「图书馆 · 够书到接住」和「镜头 · 三席受审」，选择「兜底通过」。可以逐张查看返修和落选原因，只换评委，或只改权重。演示库从服务端禁止模型外发。无需 LCA、账号和 API Key。

## 工作区和入口

以下目录均相对 `D:\LCA-Atelier\v2-p07`。双击由本版私有运行库启动。服务只监听本机，端口以启动窗口为准。**关闭网页后服务仍在**。用同一行的停止入口完成关机，第二天用原入口重开。

| 用途 | 启动 | 停止与诊断 | 存放位置 |
|---|---|---|---|
| 演示 · 首选 19241 | [Start-Demo.cmd](Start-Demo.cmd) | [Stop-Demo.cmd](Stop-Demo.cmd) · [Diagnose-Demo.cmd](Diagnose-Demo.cmd) | `data\demo` |
| 日用 · 首选 19240 | [Start-Atelier.cmd](Start-Atelier.cmd) | [Stop-Atelier.cmd](Stop-Atelier.cmd) · [Diagnose.cmd](Diagnose.cmd) | `data\atelier-v2` |
| 模拟调用方 · 19249 | [Mock-LCA.cmd](Mock-LCA.cmd)，另开日用服务 | 在其终端 Ctrl+C，仅停该调用方 | `data\mock-lca` |

- 演示 CLI 用 `.\Demo.cmd`，日用用 `.\atelier.cmd`。请从本版 `v2` 目录打开 PowerShell。可先运行 `.\Demo.cmd scene --help`。发布、撤回和接口领取走日用入口。场景工作台中的私有镜头只供作者试跑。RC1 调用方只读已发布的公开画法。
- 想清空演示时，先停止演示，再双击 [Reset-Demo.cmd](Reset-Demo.cmd)。工作区会改名为 `data\demo-saved-日期-时间-短号`，下次启动建立新演示。历史副本会占用磁盘。请保留需要的版本。日用资料不随之改变。
- 日用库的模型操作**默认逐次确认**。确认调用可能计费。请核对实际收件方、材料、条件分支和上限。关闭确认页可取消。已送出且结果未知的动作只查原单。阻止新外发可打开模型设置中的紧急暂停，再停止在途订单的后续动作。
- 停机后日用双击 [Backup-Atelier.cmd](Backup-Atelier.cmd)。完整指引见[备份与恢复](BACKUP.md)。本版使用 `edition.p07` 和独立工作区身份。请勿覆盖或套用旧库。若需退回，停止本版后使用保留的 `v2-m31\v2` 与它自己的数据。

## 按任务找说明

| 想做什么 | 从这里继续 |
|---|---|
| 搭建场景、导出序列、局部改图、同题对照 | [作者操作卡](CARDS.md) · [镜头命令实操](SCENES.md) |
| 连接节点、检索资产、核对模型参数 | [画布与端口](CANVAS.md) · [作者 CLI](CLI.md) |
| 理解受审流程、预算、只复评、旧批次 | [评审说明](REVIEW.md) |
| 模拟第二个调用程序、查询迟到结果 | [调用方与 Mock](CLIENT.md) · [协议](PROTOCOL.md) |
| 在没有画室的电脑上核对世界场景 | [W1 离线包](world-kit/README.md) |
| 复查实现与验证边界 | [测试](TESTING.md) · [NodeTool](NODETOOL.md) · [第三方说明](THIRD-PARTY.md) |

## 启动器报告运行库缺件时

本机已配一套私有 Windows x64 运行库。正常打开请跳过此段。只复制程序源文件到别处时，保留 `v2-p07\v2` 这个目录层级。准备系统 Python 3 与 [Python 锁文件](runtime/python.lock.json)指定的公开压缩包，再在本版 `v2` 目录手动运行 `python -I -B -X utf8 .\runtime\restore_python.py --cache '已有压缩包的目录'`。若自行选择从公开源取得，可把 `--cache '已有压缩包的目录'` 换为 `--download`。此步骤适用于缺失的运行库，已有目录先保留并查清原因。随后按 [NodeTool 说明](NODETOOL.md) 校验并按需补齐执行器。无需修改系统 PATH、代理、证书或旧版文件。
