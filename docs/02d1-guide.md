# 02D.1　参考库、边界与复测

2026-12-15。点开[离线研究簿](../runs/20261214T165008Z-02d1-desk-10104f6aa0/index.html)即可使用，不需服务或联网。依赖同级 runs 和 data 里的本地文件，不要单独移动页面。研究簿的“查参考”页可切换动作、手、布、光，滑动或用方向键看不同样本，旋转三维投影。清空动作标签后搜索 81_01/132 能看到本次起始姿态。立绘页为文字索引。图像保留在原文件中，不在页面加载远程资源。

[设计和本轮结论](02d1-study.md) · [SQLite](../runs/20261214T162431Z-02d1-library-fe54d951af/references.sqlite) · [清单和 SHA-256](../runs/20261214T162431Z-02d1-library-fe54d951af/inventory.json) · [数量](../runs/20261214T162431Z-02d1-library-fe54d951af/catalog.json) · [源代码](../atelier/reference/) · [回归](../tests/test_reference.py)

## 规模和来源

本机缓存 140 个来源文件，共 197,840,935 字节，含说明与许可。另有 6,930,432 字节 SQLite 索引、本机生成的布片和各阶段产物。原图、动捕、HDRI、压缩包、个人研究结果和模型均留在本机。当前下载范围服务于私有参考研究，未向生图模型发送图片，未训练或发布。署名、来源 URL、材料说明、文件摘要和长度按文件记录。参考素材的用途和角色素材的采用状态分开管理。

|槽位|本地内容|证据和边界|
|---|---|---|
|动作|101 个 BVH，143,986 源帧，2,109 个处理后姿态，23 个关节|[CMU Graphics Lab](https://mocap.cs.cmu.edu/) 项目，NSF EIA-0196217。B. Hahne / cgspeed 转换，[BVH 镜像](https://github.com/una-dinosauria/cmu-mocap/tree/09a07f54f3bbb58797325f009282d0b2048a2871) 按清单取用，保留[原始说明](../data/02d1/source/READMEFIRST.txt)。|
|手势|11 组 26 点三维模拟关节、4,787 组唯一二维样本|[微软 MRTK](https://github.com/microsoft/MixedRealityToolkit-Unity/tree/7b3b118410acc57ce65d374361cf8d811d955e6a/Assets/MRTK/Core/Providers/InputSimulation/ArticulatedHandPoses) MIT，另有 [kinivi 的关键点样本](https://github.com/kinivi/hand-gesture-recognition-mediapipe/tree/0e737bb8c45ea03f6fafb1f5dbfe9246c34a8003) Apache-2.0。二维数据仅有张开 1,522、闭合 1,572、指向 1,356、OK 337。没有手物三维接触真值。|
|服装|16 张自制小型布片网格，形状和挂点可追溯|[Blender 求解记录](../runs/20261214T162128Z-02d1-drape-e34ad8ad8e/drape.json)。四种水平跨度、两种端点高差和两档弯曲参数。|
|光线|16 张 1k HDR 全景|[Poly Haven 的素材授权](https://polyhaven.com/license) 为 CC0。球面面积加权，取最亮的 30° 方位区间、仰角估计、能量占比和相对色。[摄影棚](https://polyhaven.com/a/photo_studio_01) 与[清晨](https://polyhaven.com/a/kiara_1_dawn) 已在同一镜头替换验证。|
|立绘|135 个可索引 PNG 变体，共 14 组|LisadiKaprio 的 [Kuudere](https://opengameart.org/content/kuudere-visual-novel-sprite) 和 [Codel](https://opengameart.org/content/codel-visual-novel-sprite) 为 CC BY 4.0。Frances Calceta 的[立绘](https://opengameart.org/content/girl-sprite-for-visual-novels) 为 CC BY 3.0。FALLiNG_AiR 的[角色组](https://opengameart.org/content/visual-novel-character-sprite)和 Technopeasant 的[转面图](https://opengameart.org/content/proportionate-turn-around-clothed-female-raster-version) 为 CC0。仅给选入的文件标注书本、袖口、姿态等观察线索。|
|身份|用户给的上色图，1856 × 2112|仅用于当前人物对照。源 SHA-256 为 b062a2278b83652728dadaef5eda556871386d404554c7d2db85deac18cbf5f9。第一稿用原始草图，输入条件不同。|

[川口イッサ的 350 日常姿势](https://hj-gihousho.com/book/10476) 很适合研究线条和负形。[特典说明](https://hj-gihousho.com/download/10633) 将临摹、描摹限定为购书者，并指向书内第 7 页。这里只登记书目信息，未取用书页或特典。将来的书籍参考需区分翻阅、做笔记、描摹、建索引和训练的使用范围。

## 哪些数字只能用于排查

动捕先读文件的真实通道顺序，剔除第一帧，按约 12 Hz 采样。保留骨盆相对的局部姿态，去掉世界位移和整体朝向。统一骨长后每段以头、肘、腕、膝、踝九点做最远点选择，停止条件为最远候选的均方根距离小于 18 个示意单位，或本段已选 22 个。没有跨片段去重。扭转和足底高度差可供排序，整段标签不能保证每帧都包含目标动作。转身时需要回查原始 BVH。二维手势按坐标字节去重，不能当作 4,787 种手部动作。

布片 0.50 m × 0.23 m，固定两端，21 × 11 网格。初次把平面直接缩短，0.64 跨度时中线仅约 321 mm，已弃用。改为按弧长预弯，再在重力下做 45 帧松弛。16 次的中线弧长 499.60 至 500.28 mm，中央线段最大相对伸长误差 0.93%，末两帧下垂量变化至多 0.002 mm。初态预先带有下垂，不能说求解器凭空预测了布料。弯曲参数两档的下垂量差至多 0.44 mm，无法据此推断衣料。没有袖子、缝合、皮肤和裙摆碰撞。

当前样本可做拢发和换光原型。先按场景覆盖度补缺项，优先收集持书、托杯、双手、左右手遮挡、坐下时衣袖和衣摆受力。对每个任务按演员和完整片段分隔调参与评估，保留检索未命中、动作误召回、接触错误和人物偏离四项独立结果。仅增加同一人的差分数量没有覆盖收益。

## 复测

本机普通环境为 .venv，另在 .local/d1-blender 安装独立 Python 3.11、bpy 4.5.16 和 NumPy 1.26.4。未改变系统 Blender 或 Krita。PowerShell 在画室根目录执行。以下命令只使用已有数据，不执行模型和下载。

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -q
ruff check --no-cache atelier/reference tests/test_reference.py
ruff format --check --no-cache atelier/reference tests/test_reference.py
node tools/check-refdesk.cjs runs/20261214T165008Z-02d1-desk-10104f6aa0/index.html
```

最后一条需可解析的 Playwright 和 Chromium，或用 ATELIER_PLAYWRIGHT、ATELIER_BROWSER 指向已有包和浏览器。实测为本机 Edge 离线，1200 × 915 和 385 × 800 两个视口，检查了三个裁切、六个角度或灯光输出、修正前特写、MOSS 原图、五类样本的切换、空结果、旋转、14 组索引、链接和网络访问。161 项单元及回归检查通过，含 13 项本轮新增。离线归档缺失时本轮 6 个归档测试会跳过，本机没有跳过。重新打开保存的 blend 后可读到 80 个场景对象、6 个发束点和已打包摄影棚贴图。

如需重建，可在各自解释器下以 -m atelier.reference.模块名 运行。每次新建 runs 子目录。先用 drape 生成布片，再用 catalog --drape 目录名 建库，transfer --library 目录名 组合，proxy --transfer 目录名 渲染。drape 和 proxy 用独立 bpy 环境。gaze 读取上色输入与第一稿。最后使用 desk --proxy 目录名 --gaze 目录名，可附加 --previous 旧代理目录名 与 --paint 已完成的绘制目录名。上一版代理必须是相同任务和镜头。源文件复取入口 fetch 会访问外网。inspiration 默认仅打印文字，显式 --execute 才会启动真实模型。二者均未纳入普通回归。

