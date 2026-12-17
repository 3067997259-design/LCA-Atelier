# 画室的来源与复现说明

## 02A 与 02B 增补

- 本机的 [Comfy-Org MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/tree/2929efe3cdd506c0a430bcfca70a9a8d805cc095) 固定三份文件，大小及摘要在[本地锁文件](../tools/moss-lock.json)。使用 SFT INT8 ConvRot、Qwen3.5 9B W4A8 GPTQ、Flux.2 小型解码器。本项目没有打包和再分发这些权重。
- [ComfyUI MOSS-Image 教程](https://docs.comfy.org/tutorials/image/moss-image/moss-image)与[模板仓库](https://github.com/Comfy-Org/workflow_templates)用于核对工作流。连线、组件初始值与具体组合以[本机模板检查](../runs/20261214T071214Z-02-inspect-05203a07c9/inspection.json)为准。原始模板未并入实验代码。自写节点图与官方完整 UI 模板的行为差异见[使用指南](02-guide.md)。
- [OpenMOSS 提示词与版式说明](https://github.com/OpenMOSS/MOSS-Image/blob/main/skills/moss-image-prompt-enhancer/SKILL.md)及[布局草案](https://github.com/OpenMOSS/MOSS-Image/blob/main/skills/moss-image-prompt-enhancer/references/layout.md)只作为设计资料阅读，GitHub 文件对象分别以 33c6b562 和 cb0126c7 开头。[Base 用户指南](https://github.com/OpenMOSS/MOSS-Image/blob/main/USERGUIDE_ZH.md)的建议不能直接当作 SFT 结论。未复制上游改写器、内置系统提示词、示例图或艺术家标签集。
- 本机独立 ComfyUI 0.48.0 中检查了边框构造、MOSS 图文布局、条件存取与文本编码节点。实现摘要见[原生核对](../runs/20261214T072421Z-02-native-layout-bb3a7bd16a/summary.json)。实验脚本只提交固定 API 图。GUI 生成的可编辑描述和 JSON 文件不会自动执行。
- 本机使用的模板、模型、运行日志、原始生成图、Krita 与用户资料的许可相互独立。编译和测量成功不代表取得公开发布权。没有读取校园、聊天或角色私人数据。相关素材仅作本地研究候选。

## 阶段一原始说明

- [ComfyUI v0.48.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.48.0) 固定修订 96489a738aa2b10cf8505d63348543d5d9e0595a。按 [GPL-3.0](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) 管理，作为本机独立执行服务。项目没有复制其代码到自有源码中。接口见[本地服务器路由](https://docs.comfy.org/development/comfyui-server/comms_routes)。
- [Tiny AutoEncoder](https://github.com/madebyollin/taesd) 固定修订 fdbae2df989db95761f482efb8977e1182fb68d2，MIT。使用 taesd 与 taesdxl 两组各自的 encoder 和 decoder。来源与校验值见 [安装工具](../tools/setup_comfy.py) 和 [文件锁](../tools/source-lock.json)。模型只在本地依赖目录中。
- [ComfyUI 官方模板](https://github.com/Comfy-Org/workflow_templates) 以 JSON 包 0.1.155 中的 image_moss_image_t2i、image_anima_base_v1、image_sdxl_simple 作为文件名和节点参考。自写配方保留通用文生图路径，关闭可选加速和布局分支。配方不是厂商推荐质量基准。完整模型、参考图适配、LoRA 和精修尚未验证。
- [MOSS-Image](https://github.com/OpenMOSS/MOSS-Image)、[Anima](https://huggingface.co/circlestone-labs/Anima/blob/main/LICENSE.md)、[SDXL](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) 分别管理。引擎、权重、衍生物、输出和训练用素材应分开审查。Anima 仅列研究候选。没有授予分发权，也未将生成主干嵌入应用。
- Krita 使用已安装的 5.3.5。依据 [OpenRaster 格式说明](https://docs.krita.org/en/general_concepts/file_formats/file_ora.html)、[命令行导出](https://docs.krita.org/en/reference_manual/linux_command_line.html) 进行实际文件测试。未来研究 [Krita AI Diffusion 1.53.0](https://github.com/Acly/krita-ai-diffusion/releases/tag/v1.53.0) 和 [自定义工作流](https://docs.interstice.cloud/custom-graph/)。当前没有安装或启用插件。
- LCA 读取范围为 src/renderer/src/assets 下的图像及运行清单、art/design-sheet、art/retouch、art/film-frozen、art/gen-log.jsonl、三份采用清单和可选本机原始生成目录。只记录图像和必要元数据，不带出凭据、聊天、原始角色卡或提示词全文。历史测试使用 art/retouch/2026-11-09-image26-probe 既有记录和图像，另见 LCA docs/research/world-image-probe-20261109.md。项目内的复测数据不等于可公开发布素材。
- 额外浏览器测试可使用已有 Playwright 和 Edge。在环境变量 ATELIER_PLAYWRIGHT、ATELIER_BROWSER 中分别指定可被 Node 加载的 Playwright 模块位置及浏览器程序，运行 node tools/check-review.cjs 后跟本次 index.html 路径。无须安装其他浏览器。

## 02C 本地实验增补

- [Comfy-Org 的 MOSS-Image 模型仓](https://huggingface.co/Comfy-Org/MOSS-Image)提供本机使用的 SFT INT8、文本编码器和 VAE，锁文件见 [moss-lock.json](../tools/moss-lock.json)。[OpenMOSS 官方项目](https://github.com/OpenMOSS/MOSS-Image)供核对基础能力。原有主干未重新训练。
- 分区与深度路径采用 [darask0 的颜色与深度控制适配器](https://huggingface.co/darask0/MOSS-Image-color-depth-control)在 [Comfy-Org 固定版本](https://huggingface.co/Comfy-Org/MOSS-Image/blob/2929efe3cdd506c0a430bcfca70a9a8d805cc095/loras/moss_image_color_depth_control.safetensors)的文件。大小 313,063,368 字节，SHA-256 与下载位置见 [control-lock.json](../tools/control-lock.json)。只在本机已有 ComfyUI 模型目录下使用。查阅了 [ComfyUI MOSS 教程源文档](https://github.com/Comfy-Org/docs/blob/main/tutorials/image/moss-image/moss-image.mdx)及[颜色与深度模板](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_moss_image_color_depth_control.json)。本实验自行计算深度与分区，没有读取参考照片或运行深度估计网络。
- [图生图说明](https://docs.comfy.org/tutorials/basic/image-to-image)用于区分图像初值与控制条件。本机试验使用分块 VAE，把真实执行图、提示、控制图、次数与结果分开存档。对线稿的试验沿用图生图路径，没有调用独立线稿适配器。
- [OpenCV Python Headless](https://pypi.org/project/opencv-python-headless/)用于轮廓、重投影、局部纹理和距离场，版本见 [requirements.txt](../requirements.txt)。几何体、解析相机、浏览器栅格化、故障样本和检测程序为本项目实现。局部移动和遮挡修改图只是实验候选。
- 项目未向外分发权重、模型输出或历史 LCA 素材。发布改动前应分别复核代码、依赖、模型权重与作品许可。引用网页不授予额外使用权限。

## 02D-0 本地角色绘制

- 用户授权的首张双色草图与后续文字说明用于本机校准。原件指纹、后补设计和比较条件见[输入边界](02d-inputs.md)。不包含其他生成流程产物、人物训练集或 LCA 已采用人物资产。角色包内含原稿裁切，请勿作为公开样例分发。
- [resvg-py](https://pypi.org/project/resvg-py/0.5.0/) 通过[本地安装脚本](../tools/setup-draw.ps1)固定 0.5.0，独立安装到 .local/d-draw。矢量绘制与校验代码位于 atelier/roles。系统字体用于本机栅格排版，不附带字体文件。Krita 通过本机隔离的命令行导入导出，不修改用户的绘画配置。

