# 第三方声明

`LICENSE` 适用于学习看板自身的 MIT 源代码。本项目使用以下第三方组件，第三方组件保留自己的许可。

| 组件 | 许可与来源 | 随源码包提供的文件 |
| --- | --- | --- |
| 个人自学教练 | MIT。[jeremylinnnnn/personal-study-coach](https://github.com/jeremylinnnnn/personal-study-coach) | 改编技能和原许可 `tools/study_console/coach_skill/LICENSE` |
| KaTeX | MIT。[KaTeX](https://github.com/KaTeX/KaTeX/blob/main/LICENSE) | 渲染器、样式和 `core/frontend/vendor_katex.LICENSE.txt` |
| KaTeX 字体 | SIL Open Font License 1.1。版权所有者与保留字体名见字体的元数据。[KaTeX 字体说明](https://github.com/KaTeX/KaTeX/issues/339) | 字体和 `core/frontend/katex_fonts/OFL.txt` |
| markdown-it | MIT。[markdown-it](https://github.com/markdown-it/markdown-it) | 渲染器和 `core/frontend/vendor_markdown_it.LICENSE.txt` |
| markdown-it-texmath | MIT。[goessner/markdown-it-texmath](https://github.com/goessner/markdown-it-texmath) | 插件和 `core/frontend/vendor_texmath.LICENSE.txt` |
| DeepSeek Harness | MIT。[deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness) | SDK 安装脚本和本项目的接入代码 |
| PyMuPDF | AGPL-3.0 或 Artifex 商业许可。[官方许可说明](https://pymupdf.io/licensing) | Python 依赖清单 `requirements.txt` |
| bge-small-zh-v1.5 ONNX | [Xenova 模型卡](https://huggingface.co/Xenova/bge-small-zh-v1.5)及[原始模型](https://huggingface.co/BAAI/bge-small-zh-v1.5) | 模型下载脚本 |

Windows x64 压缩包附带 [Astral Python Build Standalone 的 CPython 3.13.18](https://github.com/astral-sh/python-build-standalone/releases/tag/20261208) 和 [Node.js 24.9.0](https://nodejs.org/en/blog/release/v24.9.0)，原发行物的许可证随各自运行时提供。运行 `install.cmd` 时另行下载应用依赖、Harness 和嵌入模型。另行制作含第三方依赖的安装包或提供托管服务时，请分别遵守适用许可，特别是 PyMuPDF 的许可和再分发条件。

