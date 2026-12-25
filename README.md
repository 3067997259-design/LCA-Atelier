# Atelier 画室

**二代画室（当前主干 v3.3.0 / `edition.p07`）**　[版本清单](atelier-edition.json) · [v3.3 操作说明](v2-p07/v2/README.md) · [四层构图与七档机位规范](docs/atelier-v2-acg-layout-presets.md) · [Persist-07 总结](docs/atelier-v2-p07-summary.md) · [开发路线图](docs/atelier-v2-roadmap.md) · [给 LCA 的世界引擎需求参考](docs/atelier-v2-world-engine-requirements.md) · [第三轮联调结果](docs/atelier-v2-lca-round3-result.md) · [v3.1 历史说明](v2-m31/v2/README.md)

## 一代画室与早期实验

独立的 Windows 插画实验项目，服务于原创角色、连续场景和可编辑作品。第一阶段交付一套本地研究工具，支持只读清查、历史实验复核、ComfyUI 编解码对照、局部合成、Krita 分层往返与交互对照页。

[设计与路线](docs/design.md) · [实验协议](docs/protocol.md) · [阶段验收和本机样例](docs/phase-1.md) · [软件和模型来源](docs/sources.md)

## 02D A＋B　晴汐与桃子

[五张工作稿](runs/20261215T062222Z-02d-ab-517f63ab01/showcase/five/five.html) · [完整看图](runs/20261215T062222Z-02d-ab-517f63ab01/index.html) · [换一换表情](runs/20261215T062222Z-02d-ab-517f63ab01/rehearsal/mix-01/rehearsal.html) · [五份 Krita 工程](runs/20261215T062222Z-02d-ab-517f63ab01/native/pack-01/Atelier-five.zip) · [复盘与边界](docs/02d-ab-persist-01-results.md)

同一机位已经画好的眼神和嘴型能重组、撤销。正脸正式对照中只有一张可试续画。两路补画都没有救回直接画失败的种子，跨表情续画未通过。作者提醒后的九张修订稿另列。全程本机离线，未接入 LCA，未训练模型。

## 02D-R　四本书，三次练习

[本机查教材与审图](runs/20261214T174017Z-02dr-view-5f641aef2f/index.html) · [三次绘图](runs/20261214T174225Z-02dr-review-1098d07acf/trio.png) · [抽样计划](docs/02d-r-protocol.md) · [结果与复测](docs/02d-r-results.md)

四书抽样共 134 张教学卡，支持按任务查找、诊断反例、回看相关区域以及比较三组绘图。程序验收与美术审查分开。没有全量入库、训练或采用角色资产。

## 02D.1　第二稿前测

[离线研究簿](runs/20261214T165008Z-02d1-desk-10104f6aa0/index.html) · [面相复盘和分工](docs/02d1-study.md) · [参考库与复测](docs/02d1-guide.md) · [三张脸对照](runs/20261214T165231Z-02d1-review-653582e886/face.png)

第一稿的面相、转面和动作没有通过作者审图。以下 02D-0 记录保留作历史对照。本轮获准使用上色图，完成同角度试笔、转面歧义实验、参考库、拢发与换光几何测试和本机 MOSS 单图启发实验。尚未提交第二稿。

## 02D-0　单幅草图的角色设定实验

[离线审图](runs/20261214T151456Z-02d-package-42da1f25bb/index.html) · [本机角色包](runs/20261214T151456Z-02d-package-42da1f25bb/Qingxi.zip) · [结果和限制](docs/phase-2d.md) · [重建与编辑](docs/02d-guide.md) · [预先约定的标准](docs/02d-protocol.md) · [02C 补遗](docs/phase-2c-supplement.md)

暂名“晴汐”。开发者为用户的第一张草图制定控制点和分镜。程序在本机绘制透明人物、四向设定、表情、动作和场景，再用 Krita 核验 KRA 和 PSD。适用于当前校准角色。样例和历史首稿只保存在本机，未采用、未发布。

## 02C 联合实验　从摆放到局部修正

[看完整报告](docs/phase-2c.md) · [使用与复测](docs/02c-guide.md) · [原图及分层对照](runs/20261214T134352Z-02c-review-98cc50ed8c/index.html) · [三维起稿台](runs/20261214T105057Z-02c-studio-24dc08a4a9/index.html)

从[书签孔位](runs/20261214T133941Z-02c-holes-faf7edd4d5/index.html)看同一个小细节怎样在模型出图时消失，再从[五次摆放](runs/20261214T133224Z-02c-route-88e0aa1ee5/index.html)看同一底稿怎样复用。想判断模型增加了多少细节，可打开[输入稿、编解码和采样图](runs/20261214T134352Z-02c-review-98cc50ed8c/gain.html)。想查看遮挡失误和修正边界，可打开[不透明液面复核](runs/20261214T132005Z-02c-opaque-ae401cf35c/index.html)。

本轮涵盖 02A 的物件位置、02B 版型与孔位、02C 的三维起稿和控制对照、提前的 02E 局部修正。新增 33 张实际采样图，另复测 6 张历史输入，6 次中断有独立记录。只对指定的纸签和杯勺场景成立。页面离线可读，打开页面不会发起生图。结果都需要审阅。上述样例使用本机封存的 runs 目录，单独复制源码时不会附带图片和权重。

## 02A / 02B　先设计，再出图

[使用指南](docs/02-guide.md) · [实验预登记](docs/02-protocol.md) · [阶段报告](docs/phase-2.md) · [18 张原图总览](runs/20261214T081148Z-02-review-a76a7e9090/overview.html) · [逐图复核](runs/20261214T081148Z-02-review-a76a7e9090/index.html) · [透视复核](runs/20261214T082049Z-02-perspective-6709b2ebfe/index.html) · [本机起稿台](runs/20261214T073544Z-02-desk-22e73a2d01/index.html) · [本机写词台](runs/20261214T073544Z-02-desk-22e73a2d01/writer.html) · [布局信息对照](runs/20261214T073347Z-02-signal-36654d18f0/index.html)

这一步只研究书、纸书签和一张有相机的桌面。可以离线移动物件、调整镜头、核对毫米级间距、检查角点与投影、保存可编辑结构，再把两个物件框转成 MOSS-Image 的原生布局。保留简短文字、标签、分段描述与布局四类输入，另有标签加描述的组合。Krita 工程保存实际轮廓与圆孔。图像推理单独授权，打开页面不会启动后端。此前阶段报告保留当时的环境和范围。

安装在本机的环境可用以下命令导出一套新的起稿台和写词台。需要 KRA 时在最后加 --native，调用本机 Krita 进行独立批处理。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m atelier desk --side right
```

## 在这台电脑上使用

现有环境已经配置。请在画室根目录调用项目内的 Python。打开阶段报告中的对照页无需启动后端。在 Krita 中打开项目样例，隐藏最上方的“候选修改”层即可比较抬眼前后的表情。另存为自己的 KRA，保留实验样例用于校验。

只跑回归测试，通常不需要联网、显卡或 Krita。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

全流程复测将读取指定 LCA 美术目录，在本地临时启动独立的 CPU 版 ComfyUI 进程和 Krita 批处理。无需升级 Krita 或安装 AI 插件。按次生成新目录，完成时输出对照页和验收路径。请串行运行。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m atelier accept --lca 'D:\love, college&agent' --gen 'D:\lca-workspace\lca-art\gen'
```

对你已有的两张同尺寸图进行保护区合成。第三个文件是同尺寸的 8 位灰度遮罩。黑色保留底图，白色接受候选，灰色按比例混合。保留原图和修改层，不把候选整张写回。输出包括改前、改后、差异、遮罩、局部指标和可编辑 ORA。

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m atelier compose --base original.png --candidate candidate.png --mask mask.png
```

### 单独执行

|命令|需要的参数与产物|
|---|---|
|doctor|传入 --lca，检查身份基准、显卡、磁盘和程序位置|
|catalog|传入 --lca，可附 --gen 仅指向原始绘制目录。得到 assets.sqlite、summary.json 与 cases.json|
|archive|传入 --lca，离线复核本机 11 月的探针记录。新克隆可能没有原始数据|
|recipes|使用本地官方模板编译待实测的 API 工作流，不提交任务|
|baseline|传入 --lca，运行小型编解码器并检查后续模型配方的节点端口|
|demo|传入 --lca 回放 12 个已知差分，追加 --native 运行真实 Krita 往返|
|review|用 --catalog、--archive、--comfy、--recipes、--demo 指定已校验的运行目录，生成 HTML|
|desk / check-desk|起稿、故障判断、可选实测角点与试排建议|
|prompts / compare-drafts|编辑写词与导出工作流，检查设计变化是否进入输入|
|inspect-moss / stress-desk|本机模板、条件缓存和几何压力测试|
|check-layout-nodes / layout-transfer|核对原生布局换算与结构信息保留情况|
|compare|根据已校验的缓存、执行记录、图像和可选评分编译离线画廊|
|tea-studio / tea / guides / check-scenes|杯勺镜头、三维导出、颜色与深度参考、几何检查|
|fix-paper / fix-cup / fix-surface|单图局部纠正，分别检查纸签、杯勺与指定不透明的液体|
|audit-images / readings|离线分析真实输出，构建带采样与结构对照的本机画廊|
|verify|传入单个运行目录路径，检查 SHA256.json 中的文件清单与哈希|

各命令前加 `.\.venv\Scripts\python.exe -X utf8 -B -m atelier`。目录名使用 UTC 便于复跑排序。文件校验用于发现误改，不提供签名或身份认证。没有校验清单的目录是未完成记录，不计入结果。对照页通过相对路径读取关联作业，移动时保留各目录相对位置。

## 重建环境

仅重建时需要下载依赖。Python 3.13 与 uv 已在当前机器可用。核心环境独立。后端从已有 Anaconda Python 3.13 只读复用本地 PyTorch 2.9.1、torchvision 0.24.1 和基础科学计算包，增量依赖装入画室专用环境。脚本面向这台机器，不承诺任意干净电脑可直接运行。首轮不包含完整 ComfyUI 媒体库、付费节点或生成主干。

```powershell
.\setup-core.ps1
.\.venv\Scripts\python.exe -B tools\setup_comfy.py
.\tools\prepare-server.ps1
```

后端启动时指定回环地址、临时端口、独立输入输出目录，关闭浏览器自启、第三方节点和合作方节点。第一阶段的编解码客户端只执行内置的两份固定重建图。02 阶段新增纯预览节点和经显式启用的本机 MOSS 实验执行器，运行方法和资源限制单独列在[使用指南](docs/02-guide.md)。原始 LCA 文件仅用于本机实验，不发送给云端，运行结束关闭本次启动的后端。请不要把实验服务暴露到局域网。

本地依赖、图片、运行档案和隔离配置都不进入分发目录。准备发布前单独检查项目许可证、第三方告知和示例图使用范围。
