# 本机组件和来源

双击启动只用当前目录和同级私有安装，另需本机 Windows x64、可打开 HTML 的现代浏览器及系统中文字体。这里列的是开发与复测时实际取用的范围。没有把上游桌面编辑器、测试用浏览器、系统字体或模型权重打包到 `v2`。

## 留用的第三方程序

以下路径相对项目下 `.local\atelier-v2\runtime`。来源、版本、字节数与校验值分别由 [Python 包锁](runtime/python.lock.json)、[Python 文件清单](runtime/python.files.json) 和 [NodeTool 运行锁](runtime/nt/lock.json) 记录。许可名称按本次获取的发行材料抄录。

| 用途 | 锁定来源与文件 | 许可和边界 |
| --- | --- | --- |
| 本地服务、命令行和独立 HTTP 调用 | [CPython Windows embeddable 3.13.14 x64](https://www.python.org/downloads/release/python-31314/)，`python\python.exe`、`python\pythonw.exe`，实测内置 SQLite 3.50.4 | Python 发行包的 PSF-2.0 和附带组件说明见 `python\LICENSE.txt`。使用其内置标准库、SQLite 和系统加密 API |
| PNG 编码、绘制、取色与统计 | [Pillow 12.1.1 Windows cp313 x64](https://pypi.org/project/pillow/12.1.1/)，`python\PIL` | MIT-CMU 及其附带说明见 `python\pillow-12.1.1.dist-info\licenses\LICENSE` |
| 图执行 | Node.js 24.14.0 Windows x64，NodeTool execution-core、protocol、config 0.8.21 及四个依赖，`nodetool` | [逐包版本与许可](NODETOOL.md)。Node.js 许可位于 `nodetool\LICENSE.node.txt`，依赖的单独文本留在各自的 `node_modules` 子目录。三个 NodeTool npm 包清单标 MIT，压缩包内没有单独的 LICENSE |
| 中文排版 | Windows 自带 Microsoft YaHei，读取 `%SystemRoot%\Fonts\msyh.ttc`，启动时验证若干样字 | 系统组件。未从外部下载、打包或另存字体。字体变化可能使旧发布校验失效 |

专用 Python 154 个文件共 35,869,213 字节。NodeTool 私有运行时 817 个文件共 99,837,970 字节。依赖恢复方法见 [README](README.md) 及 [NodeTool 说明](NODETOOL.md)。产品不会在每次启动时安装包、运行 npm 脚本或自动跟踪新版本。

## 局部实现和测试材料

- [三个原始程序场景](atelier2/illustrations/)按图形、文字和配色生成。两份本地[合成色卡](examples/assets.json)由[创建脚本](examples/build_swatches.py)绘制。晴汐 q2 表示服装色样，图书馆 wide-1 表示场所色样。没有导入私人素材、原角色设定稿、书店图片或历史实验文件。
- 画布与图标为本地 HTML、CSS 和 JavaScript，运行时无 CDN。画室负责节点白名单、输入校验、文件保存和实际像素处理，NodeTool WorkflowRunner 负责按边驱动处理。
- 生产连接器复用内置 Python 的 `ssl`、`http.client`、SQLite、Pillow 和 Windows 当前用户的 DPAPI。没有安装供应商 SDK、模型权重或代理。既有运行库锁不变。
- [第七次隔离验收](TESTING.md)使用本机 Playwright 与私有浏览器配置、Chromium Headless Shell、Python、Pillow、PowerShell。HTTPS 收件器另用开发环境的 cryptography 制作临时测试证书。测试工具不作为产品运行依赖。日用执行图调用本版锁定的 NodeTool WorkflowRunner。
- 项目自身源码按根目录 [MIT License](../../LICENSE) 开源；独立恢复的本地运行库组件（CPython、Pillow、Node.js、NodeTool）遵循各自上游许可证。分享或迁移目录前请排除 `data/`、`credentials/`、`.local/` 与本地备份。
