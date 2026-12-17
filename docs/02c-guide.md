# 02C 联合实验使用指南

2026-12-14 · [设计基线](design.md) · [预登记](02c-protocol.md) · [实测报告](phase-2c.md) · [上轮布局工具](02-guide.md)

## 从一张画开始

1. 打开[杯中银勺起稿台](../runs/20261214T105057Z-02c-studio-24dc08a4a9/index.html)。先改变俯角，再切换左右镜像和只换杯柄，比较两种操作。试一下倒空茶水和切换遮挡视图。预览使用浏览器本机三角形光栅化，可导出 PNG、OBJ 和场景 JSON。这里只设计一组杯子和银勺，不能载入外来网格。
2. 用下面的命令把保存的 JSON 交给解析几何程序。它会先检查支撑和接触，再画出物件编号、区域、线、深度、法线、被挡住的勺子、材质和分层工程。浏览器网格离散化，离线导出按射线与曲面求交。两者有独立的深度判定。单位为毫米，相机焦距用像素。相机深度不等于离镜头中心的欧氏距离。
3. 在 [Krita 样例](../runs/20261214T111858Z-02c-tea-dd70ae6d36/tea.kra)中逐层显隐。想看模型如何使用这些约束，打开[阶段报告](phase-2c.md)的原图画廊。想看同一张桌面只移动纸签，打开[前后并排对照](../runs/20261214T123858Z-02c-placement-98adbd54f2/index.html)。打开本机页面不会发起推理。生成的文件保存在 runs 下的新目录，记录名按 UTC 排序，不改输入。

在画室根目录运行。下文使用 Windows PowerShell 和两个独立环境。把示例中的 .\scene.json 换成自己保存的文件名。省略 --scene 即用默认镜头，加 --mirror 生成另一侧。加 --native 会用已经安装的 Krita 独立批处理，写出 KRA，再导出 PNG 和 ORA 检查图层数量、可见性和每层像素。没有安装插件。

```powershell
$py = '.\.venv\Scripts\python.exe'
$worker = '.\.local\comfy-env\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
& $py -B -X utf8 -m atelier tea-studio
& $py -B -X utf8 -m atelier tea --scene .\scene.json --native
& $py -B -X utf8 -m atelier guides --group both
& $py -B -X utf8 -m atelier check-scenes
& $py -B -X utf8 -m atelier.c_challenge --paper-seed 270031
```

tea 的 checks.json 独立列出检查项。缺少支撑、穿透、越界、封闭的杯柄等不合格状态只产生诊断，能试排时另给 suggestion.json，退出码 2。建议需要重新检查。物件表面是有限圆柱、圆环与简化椭球等解析面，银勺勺斗为实心近似，接触以勺底贴杯底、勺柄靠口沿为约束。投影统一从世界坐标得到。遮挡检查使用显式不透明表面。装满茶时，实际茶水的透光、折射及流动不在求解范围内。投影与接触阴影为绘画近似。

## 纸签校正与有意移动

原图限单帧 1024 × 1024 完全不透明 RGB 或 RGBA PNG。保护图必须是同尺寸单通道 8 位灰度 PNG，**任意非零值均禁止修改**。这和旧 compose 命令的修改遮罩相反。审核产物 area.png 与 union.png 中白色代表允许修改的范围。发现预算为零、存在遮罩冲突、目标不能稳定辨认、超出局部范围或复核失败时原图留存，不会在保护边缘裁一半物件。

```powershell
$paper = '20261214T123720Z-02c-paper-0de5a01c09'
$pg = '20261214T094602Z-02c-guides-8b84334642'
$cg = '20261214T101216Z-02c-guides-1ac8520a98'
& $py -B -X utf8 -m atelier fix-paper --base ".\runs\$paper\cards\regionP_1729\original.png" --pose P
& $py -B -X utf8 -m atelier fix-paper --base ".\runs\$paper\cards\E_1729\original.png" --pose E --native
& $py -B -X utf8 -m atelier.c_relocate --base ".\runs\$paper\cards\up_1729\result.png" --from-pose U
& $py -B -X utf8 -m atelier.c_relocate --paper $paper --native
& $py -B -X utf8 -m atelier fix-cup --guides $cg --pose H --base ".\runs\$cg\H_flat.png"
```

单图命令可以附加 --protect .\protect.png。自动校正的 fix-paper 也可把 --pose 换成 --scene 加旧二维起稿台导出的场景。检测器只接收 RGB 和纸签所在侧，限定在浅色、细长、可见一个孔的纸签上。它先提取多个通道的四边形和线段候选，再做跨边采样、拟合、透视校正、圆孔与孔边的径向复测，最终与独立设计比较。它不知道正确答案的角点或孔位。

|代号|设计与用途|
|---|---|
|E、R|旧镜头的右、左纸签，历史图复测|
|U、V|固定书的位置，纸签在上或下|
|P、M|纸签分别旋转 +10°、−10°，孔距纸签自身左侧 10、34 mm，半径 4、7 mm|
|H、L|杯柄向右或左，银勺与相机相应镜像|

校正最多两次，先取原图，不复用失败候选。四角已通过且孔周有余量时只重新开孔，否则重投影纸张与邻近桌面。单个角点偏差超过 104 px 不会作为自动校正。明确指定的 c_relocate 只在 U 与 V 两个已知工位间换位，要求起始构图已经对准、右侧通道空闲、书不变。移动时把原接触阴影纳入允许范围，合并校准和移动的完整允许范围保存在 union.png，合成的两层工程为 combined.ora。原来被纸签挡住的地方以低频照度和相邻木纹估计。用户需要另行保护通道中未建模的小物。

单图的 review 状态返回退出码 2，仍有可核验的回执。批次可以包含部分待审项目。图层重读检查与二次执行不再改动属于技术检查。通过后仍需查看纹理、构图和额外内容。

## 杯勺检查的两层证据

常规检查在合成前后取图像边缘。五项正向要求是杯身、口沿、杯柄、勺柄、液面附近 6 px 内的连续边缘覆盖率至少为 77%、69%、74%、76%、64%。隐藏勺子边缘附近 3 px 的覆盖率上限为 22%。样本过少或轮廓大面积错位会留作待审。少数局部错位可以借结构稿修补。结构重建、空桌与材质分层合成单列为不同的制作方式，不混入模型原图通过数。

追加的 c_opaque 专供这两份已知机位、明确要求液体不透明的画稿。它从每张原始杯图独立起算，排除接近杯壁和露出液面的部分，单独检查水下投影轮廓。少于 50 个点时不猜。匹配比例不超过 25% 且整杯复核通过则保留，25% 至 50% 之间不改，达到 50% 且整体位置可靠时，才允许在茶面内部估计新表面。复核必须回到 25% 以内并通过整杯检查，最多两次。候选可能改变反光，仍需审阅。透明度未声明时内部函数跳过，批量命令要求显式 --opaque。每个实验独立操作原图，不把两轮各两次串成四次自动重绘。

## 同一张图多次摆放

在[六份底稿的五次摆放](../runs/20261214T133224Z-02c-route-88e0aa1ee5/index.html)里切换原图、角度、位置和允许区。相对于已校准的正俯视底稿，以下命令可以在已知右侧空白区域指定纸签的中心和角度。输入 X、Y 使用桌面毫米坐标，正角顺时针，限制在 ±10° 内。示例把 U 稿移到 (412, 161)，倾角为 −7°。

```powershell
& $py -B -X utf8 -m atelier.c_route --base ".\runs\$paper\cards\up_1729\result.png" --from-pose U --destination 412 161 -7
& $py -B -X utf8 -m atelier.c_route --paper $paper --native
```

相机、书、桌面、纸签尺寸与孔的位置都固定。底稿需要已校准，不能随意用别的场景替换。每次提供同一份底稿，保留其文件名和哈希，再传入新的坐标。返回初始坐标时会直接取回底稿。回放时不能把上一次的候选扁平图继续当底稿。

单图模式可用 --protect、--budget 0、1 或 2 和 --native。零预算禁止制作新候选。目标越界、与书重叠、修改区与保护图相交或无法通过复测时会返回待审。新位置通过后导出四层，依次含纸签、接触阴影、估计的木纹和原底稿。局部层已在当前背景上处理边缘过渡，在 Krita 中改动时请连同接触阴影一起核对。隐藏全部修改层就能取回底稿。若通道内已经有未建模的小物，应先提供保护图。

## 单图检查和诊断

```powershell
$cup = '20261214T131922Z-02c-cup-08fb9e10c4'
& $py -B -X utf8 -m atelier fix-surface --guides $cg --pose L --base ".\runs\$cup\cards\mapL_1729\original.png" --opaque
& $py -B -X utf8 -m atelier.c_punch --paper $paper
```

fix-surface 使用指定的不透明液体假设，支持 --protect 和 --native。参数缺少 --opaque 时拒绝调用。决定为 candidate 时打开 surface/project.ora 检查边缘、反射和质感。决定为 review 时程序保留原图，退出码 2，检查记录在 surface/check.json。不要把这个检查作为对透明茶水的一般判定。

[孔位页](../runs/20261214T133941Z-02c-holes-faf7edd4d5/index.html)用两种途径检查同一批圆孔。初次校正使用图像中找到的四角、圆边与局部对比度，事后复核使用设计四角和霍夫圆。两者都不向生图引擎发送新请求。[采样对照](../runs/20261214T134352Z-02c-review-98cc50ed8c/gain.html)允许同步放大三格，查看输入稿、同图只经 VAE 和真实扩散采样的差别。中间的编解码图跨种子复用。切换到原图与修复后，可以另开遮罩、差异和实际发送给 ComfyUI 的工作流。

## 复跑已经完成的实验

下列各行独立复跑一个步骤。先在当前 PowerShell 中设置上文的 $py、$worker、$paper、$pg 和 $cg。复跑示例仍指向已校验的原始实验，输入不会随上一条命令的结果自动变更。若要另建一整套实验，请把下游输入换成配套的一组目录。c_verify 的 --paper-source 用于核对原纸签实验当时的源码快照，重跑纸签分析后必须选取与新 analysis.json 哈希一致的源码版本。目录锁以 SHA-256 发现误改，无签名认证。已有封存目录只读，移动文件夹时保留相邻相对路径。

```powershell
$paints = @('20261214T095050Z-02c-paint-2a44f226b5','20261214T100920Z-02c-paint-fd55c6aab5','20261214T114052Z-02c-paint-c91e9551a2')
$drinks = @('20261214T120452Z-02c-paint-39b2fd3412','20261214T123820Z-02c-paint-4c3ad304a4','20261214T125311Z-02c-paint-bc480d27eb','20261214T130933Z-02c-paint-d6f47bd1dd')
$cup = '20261214T131922Z-02c-cup-08fb9e10c4'
& $py -B -X utf8 -m atelier audit-images --kind paper --paint $paints --archive 20261214T065953Z-02-paint-38b2ab8add --native
& $py -B -X utf8 -m atelier audit-images --kind cup --paint $drinks --native
& $py -B -X utf8 -m atelier.c_opaque --cup $cup --opaque --native
& $py -B -X utf8 -m atelier.c_codec --paper $paper --cup $cup --codec 20261214T130555Z-02c-codec-fb13ee50cf
& $py -B -X utf8 -m atelier readings --paper $paper --cup $cup --studio 20261214T105057Z-02c-studio-24dc08a4a9 --stress 20261214T124111Z-02c-stress-9e425dd088 --parity 20261214T105345Z-02c-parity-66422bb9b4 --tea 20261214T111858Z-02c-tea-dd70ae6d36 --placement 20261214T123858Z-02c-placement-98adbd54f2 --opaque 20261214T132005Z-02c-opaque-ae401cf35c --calibration 20261214T132029Z-02c-calibration-ffec07a730 --route 20261214T133224Z-02c-route-88e0aa1ee5 --holes 20261214T133941Z-02c-holes-faf7edd4d5
& $py -B -X utf8 -m atelier.c_verify --review 20261214T134352Z-02c-review-98cc50ed8c --calibration 20261214T132029Z-02c-calibration-ffec07a730 --paper-source 20261214T125906Z-02c-analysis-source-4ae2586c04 --challenges 20261214T124151Z-02c-challenge-b1121f1de7 20261214T124230Z-02c-challenge-629eae788d
& $py -B -X utf8 -m unittest discover -s tests -q
```

复核程序将工作流、编码缓存、模型文件锁、输入图哈希、实际提交与成功事件、25 步记录、PNG 和分层工程逐一关联。它保留失败进程在中断前完成的样本和花费。没有图像文件又没有明确结论时，应核实首次作业状态，避免盲目重发。画廊读取相邻目录，使用自带的视图和选择器。茶面追加检查和三维重建均单列。

若要重复浏览器检查，在当前进程设置 ATELIER_PLAYWRIGHT 与 ATELIER_BROWSER 为已有 Playwright 模块位置和 Edge 可执行文件，见 [来源说明](sources.md)。用 Node 运行 [check-readings.cjs](../tools/check-readings.cjs)，参数为本次交互页的 index.html 绝对路径。其余文件由页面相对解析。测试会验证卡片、模式切换、遮罩、筛选、窄屏、导出链接，并在本项目 .local 下保留截图。可用同一方式对孔位页运行 [check-holes.cjs](../tools/check-holes.cjs)，对杯勺起稿台运行 [check-tabletop.cjs](../tools/check-tabletop.cjs)。参数都是对应页面的 index.html。

## 重新采样是一项单独操作

本节是有意重跑模型时的说明。普通报告复核无需下载或启动模型。核心在 .venv，后端只使用 .local/comfy-env。沿用[上轮的环境与缓存说明](02-guide.md)。模型与目录见 [锁文件](../tools/moss-lock.json) 和 [颜色与深度适配器锁文件](../tools/control-lock.json)。适配器下载到本机后端 models/loras，在使用前检查大小和哈希。

下列三个命令均为计划预检。只在资源允许且有明确运行任务时给相应命令追加 --execute。第二行使用已有编码。重建编码需保留第一行指定的上一轮负面缓存。第三行单独测分块编解码，不接入文字编码器、控制适配器或扩散主干。

```powershell
& $worker -s -B -X utf8 -m atelier.c_runner encode --cache 20261214T064044Z-02-encode-cdf17e2f1d --minutes 25
& $worker -s -B -X utf8 -m atelier.c_runner paint --cache 20261214T093847Z-02c-encode-738ccd290c --guides $pg --headroom 4.05 --minutes 22 --jobs regionP_1729 regionM_1729
& $worker -s -B -X utf8 -m atelier.calibrate_c --paper $pg --cup $cg --minutes 6
```

[实验配方](../atelier/experiments_c.py)定义全部允许条件和种子。候选作业由条件名、下划线及种子组成。书签使用 up、down、shared、regionP/M、flatP/M、lineP/M、lightP/M。杯勺将 --guides 指向 $cg，使用 mug、mapH/L、formH/L、zH/L、plate。斜线代表任选其一，实际填入完整单个条件名。实验预留的 late 变体没有据此宣称跑过。单机串行。设置 --headroom 指定显存预留，数值大通常让更多权重在采样期间分批调入，具体代价看 samples.csv。系统提交额度和物理内存分开监控。入口还会检查磁盘空间，实际图和临时文件写在项目盘。

运行目录无 SHA256.json 表示证据尚未封存。确认需要在当前张结束后停止，可在本次仍活跃的运行目录新建名为 STOP 的空文件。不要给已封存目录添加标记。只看 summary.json 的 complete 无法确认图像内容，反过来，进程标为 failed 也可能有已完成的前序样本。对照时核对 accepted、events、result、实际文件与服务退出后剩余输出。触发保护时不关闭其他项目或改系统虚拟内存，也不靠降低安全阈值补样。

