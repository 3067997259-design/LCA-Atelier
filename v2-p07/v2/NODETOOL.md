# 画室怎样使用 NodeTool

本机版把图交给 NodeTool 的 **WorkflowRunner**。每次运行都由它根据边和端口决定哪个节点可以处理数据。画布、命令行、发布历史、图片与评审由画室提供。在这台机器上，双击启动画室即可，平时无需打开 Studio、安装 npm 或登录账号。

## 先检查，缺件再恢复

从 P07 版本根目录打开 PowerShell。第一条检查私有执行环境，第二条实际运行几张合成图，覆盖分叉、合并、并发、失败与超时。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-p07'
& '.\.local\atelier-v2\runtime\python\python.exe' -I -B -X utf8 '.\v2\runtime\nt\restore.py'
& '.\.local\atelier-v2\runtime\python\python.exe' -I -B -X utf8 '.\v2\tests\test_bridge.py' -v
```

本版正常时，第一条输出的完整锁摘要为 `33208fd65401feb26fa0dfc2b85b72e6cc0927d8d539f8eeaa6eb9b8f9d1a1be`。第二条应显示 `OK`。测试无需打开浏览器或服务。

| 看到的情况 | 处理办法 |
|---|---|
| 找不到专用 Python | 先按[画室说明](README.md)恢复该版本的 Python 环境。下方命令需要它 |
| `v2/runtime/nt/` 或 `v2/atelier2/bridge.py` 发生变化 | 从本版可信备份一起恢复应用代码、脚本和锁。不要把摘要改成当前损坏文件的摘要 |
| 本机执行环境缺失 | 正常停止画室。可从配套备份原样还原 `.local/atelier-v2/runtime/nodetool/`，或在可联网时执行下方复装 |
| 本机执行环境存在但校验失败 | 停止画室后，先将这个专属 `nodetool` 文件夹改成未使用的备份名，保留原件。复装工具不会覆盖已有目录。不要挪动 `data/atelier-v2/`、Python 或其他产品的文件 |
| 下载中断、上游不可达或摘要不同 | 保留旧备份。先核对网络与版本，必要时直接从可信备份离线恢复。已有不完整目录仍按上一行处理 |

**只有主动复装缺失环境时才需要公开下载。** 在仓库根目录运行下方命令，完成后重做上面的离线检查，再正常启动画室。

```powershell
& '.\.local\atelier-v2\runtime\python\python.exe' -I -B -X utf8 '.\v2\runtime\nt\restore.py' --install
```

复装先在 `C:\Program Files\nodejs\node.exe` 寻找与锁完全一致的版本。没有命中时会尝试官方 Windows x64 单文件。随后按锁获取 Node.js 许可及七个 npm 压缩包，校验字节再写入专用目录。工具没有全局安装、npm 脚本或管理员操作，不跟随重定向。已存在的目录只做校验。该命令仅处理执行环境，不能恢复丢失的作者数据。

## 运行范围

- **共享一份图。** 编辑器与 CLI 使用 `nodes`、`edges`，节点保存 `id`、`type`、`data` 和 `ui_properties.position`，数据边保存输入输出端口。发布与试跑在同一个适配器上读回。图摘要包含参数、连线、节点顺序和布局。
- **唯一调度。** [执行适配](runtime/nt/dispatch.mjs)调用 `Graph.fromDict`、`validate`、`topologicalSort`、`withExplicitNodeFlags` 和 `WorkflowRunner.run`。前几步验证图和单次执行属性，调度与合流由 NodeTool 完成。[Python 接口](atelier2/bridge.py)核对读回图、真实输入句柄、每个节点的唯一调用及指定输出。运行时通过独立进程的标准输入输出传递图、状态与句柄。
- **本机节点。** 每个节点的实际计算由画室登记的函数完成。图内不能指定任意程序、网络地址、动态执行属性或外部文件。本版只开放本地、无环、非流式数据边。分流时未选端收到跳过标记，原生节点完成事件本身无法证明是否有实际绘制。
- **失败。** 回调发生异常会中止该次调度并把异常交还给调用者。执行器不会擅自重试。进程超时会中止后续调用，已开始的同步 Python 操作仍须自行限制耗时。
- **隔离边界。** 每笔作业使用独立的 Node 进程、最小环境和只读目录授权。关闭原生插件、全局包搜索，另有[进程内的网络限制](runtime/nt/offline.cjs)。只允许运行已知代码。这些措施不能当成操作系统沙箱来运行不可信脚本，也不提供多人或跨账户隔离。

## 锁定的版本和来源

具体下载位置、压缩包 SHA-512、运行文件树与适配脚本 SHA-256 见[运行锁](runtime/nt/lock.json)。本版 NodeTool 专用目录有 817 个文件，合计 99,837,970 字节。该数值不含 Python、画室代码和作者数据。

| 组件 | 使用范围与来源记录 |
|---|---|
| [Node.js 24.14.0 Windows x64](https://nodejs.org/dist/v24.14.0/SHASUMS256.txt) | 私有 `node.exe` 与 `LICENSE.node.txt`，保留 Node.js 及其附带组件的许可说明 |
| [@nodetool-ai/execution-core 0.8.21](https://registry.npmjs.org/@nodetool-ai/execution-core/0.8.21)、[@nodetool-ai/config 0.8.21](https://registry.npmjs.org/@nodetool-ai/config/0.8.21)、[@nodetool-ai/protocol 0.8.21](https://registry.npmjs.org/@nodetool-ai/protocol/0.8.21) | npm 清单均标 MIT。运行所需的 JavaScript、JSON 与原包说明按字节提取，包内没有独立的 LICENSE 文本 |
| [@opentelemetry/api 1.9.1](https://registry.npmjs.org/@opentelemetry/api/1.9.1) | 清单标 Apache-2.0，保留 LICENSE。未配置遥测导出器 |
| [argparse 2.0.1](https://registry.npmjs.org/argparse/2.0.1) | 清单标 Python-2.0，保留 LICENSE |
| [js-yaml 4.3.3](https://registry.npmjs.org/js-yaml/4.3.3)、[zod 4.6.7](https://registry.npmjs.org/zod/4.6.7) | 清单标 MIT，保留各自 LICENSE |

本次实测的 [Studio 0.8.29 主仓](https://github.com/nodetool-ai/nodetool/blob/v0.8.29/LICENSE.txt)许可与这些 npm 清单单独记录。上述信息用于核对本机取用范围，尚未评估对外分发条件。本机启动不加载 Studio Web、Mini App 后端、官方 CLI、工作流高层 SDK、图像模型或云供应商 SDK。

## 每个节点自己的端口

`catalog.interface` 从节点类型和该实例的字段、输入来源导出实际端口。不同改写节点可以同时有不同的输出。图中保留端口 ID，调度模块在读图前登记对应节点的端口，Python 同时校验原图摘要、输入来源和类型。读取下游能力只解析元数据，执行图的边仍然从上游指向下游。`Detail` 只取已校验的标量，`Generate.ratio` 只接已绑定的必填枚举。能否发出请求仍由动作账本和预演约束决定。

本次更新了 [dispatch.mjs](runtime/nt/dispatch.mjs) 及 [lock.json](runtime/nt/lock.json)。外部 Node、Python 程序和锁定的第三方库没有新增依赖。程序代码、能力与编码映射纳入发布锁。更新代码后，已有发布不能拿旧的试跑证明批准新行为。

## 模型节点

连接器、凭据与账本由 Python 服务维护。WorkflowRunner 使用和本机节点一样的边与端口调度模型节点。图内交接的是不透明结果引用。收到模型节点的回调后，画室核对本次批准的外发范围、输入和当前许可。只有 Python 连接器持有认证和 HTTP 能力。Node 进程没有接收 API Key 的接口。文字分步结束后可固定原输出，后续按修改后的同一份图运行。发布时复核有签名的运行和外部回执，不额外跑一笔模型单。

## 为什么暂用画室自己的画布

在同版官方 Web 包上，只有静态文件时，首页报元数据加载失败。补充本机模拟的元数据、配置和预设后，确实可以打开工作流并插入一个画室节点。只声明这一种节点时，选择器仍列出 191 个条目。保存还需要配套 tRPC 服务和工作区状态。现场没有给这些接口伪造成功的回复。

结合上轮完整 Studio 的发布竞争、资产被换和旧写反例，本次选择让画室管理编辑、发布和受理，直接复用 NodeTool 的执行内核。这里没有验证任意 Studio 文件导入、上游全部节点、任意子图或相邻版本兼容。未来若重接 Studio，先独立验证草稿写权限、缺失修订拒绝、依赖字节锁定与未选分支的实际接收记录。
