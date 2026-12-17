# m26 审查与本地修复记录

2026-12-17 · 审查基线 `main@610d023` · 产品目录 `v2-m26/v2`

## 结论

原版存在会影响外发授权、调用计数和实验结论的问题。本轮优先修复，暂不把 m26 标为通过 Persist 05 全套验收。修复集中在 m26，无需复制工作区、迁移数据库或向供应商发送测试请求。

已核对 [Dot 草稿 PR #5](https://github.com/3067997259-design/LCA-Atelier/pull/5)（`f791fef`）。本地采用了其中对 [#1](https://github.com/3067997259-design/LCA-Atelier/issues/1)、[#2](https://github.com/3067997259-design/LCA-Atelier/issues/2)、[#3](https://github.com/3067997259-design/LCA-Atelier/issues/3)、[#4](https://github.com/3067997259-design/LCA-Atelier/issues/4) 的修复和回归用例，并在相同文件继续修改。原版上用独立的“首笔受理、次笔拒绝”替身复现 #1，其余三项由回归用例复现。未合并远端 PR 或关闭 issue。若采用本地版本，应先比较重叠改动，避免再覆盖一次。

## 哪些问题会改变实际结果

| 优先级 | 原行为及风险 | 修复与复核位置 |
|---|---|---|
| 高 | GUI 发布不传版本额度，后端默认一年、十万次外发动作，查不到许可时还会新建 | `web/views.js`、`web/app.js`、`providers.py` 明示版本总次数、并发与期限。缺授权拒绝，查单或回滚不补发许可。每日安全阀继续独立生效 |
| 高 | 视觉评委多席共用一个外发动作，预算不足仍可能发出请求，异常回执可能计为成功 | `providers.py`、`outbound.py`、`web/models.js` 逐席展示接收方、预留、复核、结算。两席计两次，第一席结果未知时停止，释放未发席位 |
| 高 | GUI 确认页和 CLI 历史复用可能只带文字，切换工作流可能把上一个场景带入下一次试跑 | `web/app.js`、`web/semantic.js`、`cli.py` 统一场景输入，隔离工作流，恢复完整场景。授权覆盖解析结果，预演后换参考会使旧确认失效 |
| 高 | 跨世界同名实体、错误固定版本、已撤销的描述或重新启用的资料可能被旧发布继续使用 | `semantics.py`、`studio.py`、`providers.py` 校验世界、分支、固定版本、接收方和修订历史。发送前复核撤权。更换默认不扩大旧清单，撤销后重新开启需重新批准 |
| 高 | 批量提交中断丢失已受理子单，父预算和并发限制未实际约束每次发送 | `experiments.py`、`journal.py`、`studio.py` 先存父记录，再在子单受理事务中关联。限制并发和总动作，部分中断保留原单，不补投。取消仅拦截未发送动作 |
| 高 | 模拟 LCA 推进后仍显示旧图，丢回执、重复领图或缓存损坏可能造成状态错配 | `lca_sim.py` 校验目标、运行号、状态、摘要和领图时的世界归属。超时按原键查单，迟到归档，重领保留人工决定 |
| 中 | 单席提前揭盲、切回已投席位可读票、重复揭盲报错、未打分路线被填成 75 分，本机模拟视觉评委读取了错误的票据格式 | `experiments.py`、`operations.py`、`web/semantic.js` 在全部投票且揭盲后显示票据，重复揭盲结果一致。无分数记为空，不参与胜出。人工逐图写理由 |
| 中 | 多候选、多张最终图或完成标志缺失的 Gemini 响应可能被当作单图成功 | `gemini.py` 要求单候选、明确 `STOP`，生图需恰好一张最终图。异常保留为待核对，勿自动重发。部分兼容网关可能受影响 |

## 使用影响

1. 有在途单时先等其结束。若 m26 已运行，用本目录的 `Stop-Atelier.cmd` 关闭，再用 `Start-Atelier.cmd` 启动。勿停止其他版本或删除旧库。
2. 程序实现摘要发生变化。调用旧入口前检查「版本」，对需要继续提供服务的工作流重新预演、试跑并发布。外发需本人确认，试跑要匹配已保存修订，单纯移动节点后若保存为新修订也适用。可先用本机工作流验证。
3. GUI 外发发布预填一单所需的总动作数、并发 1、有效期 1 小时，确认前可调整。若一单含改写、绘制及两席评审，预计每单 4 次，试 3 单应填 12。按外发动作计数，实际收费取决于供应商。CLI 发布需提供 `--accept-cost count --cap N --parallel 1 --hours 1`，Google 生图还需 `--accept-output variable`。旧授权不会在本轮被自动撤销。
4. 语义外发和模型评审须明确确认。批次禁用 `quickRun`，外发子单各需独立有效的预演授权。完成后可用 `atelier.cmd exp decide <批次ID> <已交付子单ID> --reason "采用理由"` 或把子单 ID 换成 `reject_all`。只记录决定，不新增绘制，也不代表 LCA 采纳。
5. `blind vote` 的 `reasons` 须覆盖每个候选代号。揭盲前 `ballots` 为空，通过 `votedSeats` 查看进度。本机分席不证明评审者是不同真人。
6. 未更改历史运行、已保存的实验分数或曾经发出的请求。若旧实验依赖缺省打分，请基于原图重新评审。无法从历史聚合分反推哪些 75 分由旧版本自动补齐。

## 复测

本轮结果为私有 Python 61 项通过，无跳过。本机代理 6 项通过，Chrome 单独操作通过。以下两组并发试验都达到预期。四个改动的 JS 文件通过 `node --check`。这些结果对应本地修复后的代码。

在 Windows PowerShell 中进入产品目录。以下命令使用安装好的 m26 私有 Python、合成素材、临时库和回环端口，不需要作者凭据。请允许进程监听本机回环地址。测试不会在本机已有服务上创建订单。

```powershell
Set-Location -LiteralPath 'D:\LCA-Atelier\v2-m26\v2'
$py = '..\.local\atelier-v2\runtime\python\python.exe'
@'
import os, sys, tempfile, unittest
from pathlib import Path
sys.path[:0] = [str(Path.cwd()), str(Path.cwd() / "tests")]
tempfile.tempdir = str(Path.cwd().parent / ".local")
os.environ["ATELIER_M26_LOOPBACK"] = "1"
names = ["test_m26_review_regressions", "test_v25_backend", "test_gemini",
         "test_transport", "test_bridge", "test_drawing", "test_topology", "test_m26_integration"]
result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(names))
sys.exit(not result.wasSuccessful())
'@ | & $py -I -B -X utf8 -
```

额外两项使用本机已有的带 cryptography 和 Playwright 的 Python 及已安装的 Chrome。换机器时修改宿主 Python 路径。

```powershell
$hostPy = 'C:\Users\86130\Anaconda3.0\python.exe'
& $hostPy -B -X utf8 tests/test_local_proxy.py -v
& $hostPy -I -B -X utf8 tests/probe_m26_gui.py
```

## 证据范围

- [回归用例](../v2-m26/v2/tests/test_m26_review_regressions.py) 复核四个 issue 以及身份、错误票据与回执。
- [集成测试](../v2-m26/v2/tests/test_m26_integration.py) 运行真实 SQLite 和工作流。对本机 HTTP 同键并发提交 20 次，预期 1 个 202、19 个 200、一个运行号，异文 409。覆盖查单、回滚、CLI 子进程、迟到归档、缓存损坏、批次中断后两次重新打开。中断由故障注入触发，未模拟断电。
- 模型部分在 `transport.submit` 边界替代收件，实测请求准备、图像摘要、授权、计数和超时。12 个独立键通过服务内部入口竞争 3 次动作额度，每单需要两席，预期一单受理、11 单预算不足。独立的本机代理测试验证 CONNECT、TLS 和错误证书等行为。两层证据不能证明真实供应商接受请求。
- [浏览器操作](../v2-m26/v2/tests/probe_m26_gui.py) 使用独立临时服务和无头 Chrome，覆盖切换工作流、历史场景、匿名图、两席投票、揭盲、预演及试跑确认。模拟供应商完成试跑与发布，验证缺试跑时无法提交、额度初值和修改后提交的授权。
- 旧测试按 m25/m26 的模型、画幅、代理及发布前置条件更新。暂停、额度和回滚由集成用例带成功对照验证。

本轮没有使用私人素材、真实 LCA、线上模型或付费服务。未覆盖 [Persist 05](atelier-v2-persist-05.md) 全部验收项，联合调试前仍需分别验证至少 120 秒慢单、服务强停和备份恢复，以及两种协议的完整 HTTPS 请求内容。实际画质、审美与费用需要另行授权验证。
