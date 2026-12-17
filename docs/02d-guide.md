# 02D-0　从第一张草图到可编辑角色

## 查看这一版

打开[本地评审台](../runs/20261214T151456Z-02d-package-42da1f25bb/index.html)。项目移动时也可以只解压[角色包](../runs/20261214T151456Z-02d-package-42da1f25bb/Qingxi.zip)，在解压目录打开 index.html。保留同目录文件。浏览时不需要模型、服务器或网络。角色与场景未接入 LCA。

1. 在“原稿校对”中选“表现稿”，左右拖动原稿叠加。对照眼睛斜率、发卡、颌缘、指尖和发束。选“首稿”可以检查改过的地方。原始暗线和蓝线并不完全对应人体和衣服，程序按颜色分解。歧义线保留在[独立的 KRA](../runs/20261214T143932Z-02d-intake-5d4cab3745/split.kra)。
2. 在“四面与细节”中看正、右、背、左。右侧指人物自身。用背领结构看被头发遮住的衣领。四分之三面单独绘制。再切到表情，对比眉眼和嘴形，检查头外是否发生跳动。
3. 在“日常动作”观察抱书、坐姿、拢发。独立立绘含透明角色、带海景的宣传图和未加轮廓光的版本。深浅底可切换，点击查看原尺寸。
4. 使用原构图工程编辑 14 层部件。场景工程含远景、角色的 14 层、轮廓光和前景，共 17 层。总图工程有 7 组栅格图层。修改单独散件后需要重新排版，工程间没有动态链接。PSD 经过 Krita 重开，未在 Photoshop 内验证。印刷尺寸立绘另存 PNG，分层场景为 1050 × 1430。SVG 可放大。字体只在本机排版时使用。
5. 评审对手前保留未经加工的两套原件和哈希。先在上方选择同类型文件，再展开“并排评审”。两边均使用相同尺寸的白色框，按原比例缩放。重新选择文件会清空临时分数，点击揭晓后能看到对方文件的 SHA-256。页面未做身份匿名化，风格、画内题字和看过原稿都会影响判断。页面无持久化，无自动胜负。对手没有相同项目时按[协议](02d-protocol.md)列为缺项。

## 在画室重建

依赖主项目虚拟环境、已封存原件与首稿、本机 Krita、Windows 字体和项目内的 resvg-py 0.5.0。工具不读取运行中的 Krita 画布。新的环境先按项目说明安装 core，再运行 tools/setup-draw.ps1。本机已经装好。若只拿到角色包，可以编辑独立工程和 SVG，不能据此运行完整的开发侧验收。

在画室根目录运行以下命令。第一行核对已封存的角色包。第二行用相同标注和绘制程序在新目录重建并对比。第三行只运行离线回归。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m atelier.role_replay
.\.venv\Scripts\python.exe -B -X utf8 -u -m atelier.role_replay --rebuild
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -q
```

[重建入口](../atelier/role_replay.py)限制了当前校准用的唯一原画。首稿按哈希和设计记录复用，供历史对照。独立重建时拆线、比例、衣装、人物、四向、动作、排版、Krita 导出和打包全部重做。新目录有 SHA256.json 后才是完整步骤。每次重建都会保留工程和核验文件。不会重新提交 02C 生图，不会启动训练。只有修改绘制程序后才应产生新的正式候选。现有封存稿始终保留。

[浏览器用例](../tools/check-roles.cjs)使用系统已有的 Edge 和本机 Playwright。按[软件说明](sources.md)设置 ATELIER_PLAYWRIGHT 和 ATELIER_BROWSER 后运行下列命令。用本作首稿模拟另一方，不视为对手提交。

```powershell
node tools/check-roles.cjs runs/20261214T151456Z-02d-package-42da1f25bb/index.html
```

## 结构与限制

- [原图拆线](../atelier/roles/intake.py)保留混色。27 个手工标注是这次工作的一部分。[比例](../atelier/roles/body.py)和[部件契约](../atelier/roles/design.py)保存来源、接触对、候选和不可自动采用状态。
- [原构图](../atelier/roles/portrait.py)、[正侧背](../atelier/roles/turn.py)、[另一个转角](../atelier/roles/study.py)、[日常动作](../atelier/roles/motion.py)和[立绘](../atelier/roles/hero.py)调用共享的材料、五官、服饰及配件。各个镜头仍有单独的曲线与构图。spec.json 是记录与检查依据，不能单靠编辑其中的数字给任意人物换装。
- [表情与场景测试](../atelier/roles/motion_test.py)、[排版](../atelier/roles/sheet.py)和[封包核验](../atelier/roles/collect.py)检查回放结果。限制在已声明的部件、保护区和投影。当前版本没有通用三维人体、布料模拟、自动画师评价器或未知角色解读能力。

