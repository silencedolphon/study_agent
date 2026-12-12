# 学习看板 Study Agent v1.0

学习看板将本地课件、教材、题库和复习记录放在同一个学习空间。操作台通过 DeepSeek Harness 生成课件精讲、整理题目和考试考点。正式版安装后从空白资料库开始。

## Windows 安装与启动

1. 从 [GitHub Releases](https://github.com/silencedolphon/study_agent/releases/latest) 下载 `study_agent-v1.0-windows-x64.zip`，解压到自己的文件夹。压缩包内置 Python 3.13.18 和 Node.js 24.9.0，无需另行安装。
2. 双击 `install.cmd`。首次安装会联网下载 Python 依赖、Harness 和本地嵌入模型。
3. 双击 `start.cmd`，打开 [学习看板](http://127.0.0.1:1037/)。
4. 在「设置 → 操作台参数」输入自己的 API 密钥。如果使用自定义端点，请同时填写支持 Messages API 的地址和该地址的密钥。
5. 创建或选择学科，上传教材、课件或考试资料。可以在「操作台」提出精讲、摘题和整理考点的要求。

如果下载的是源码包，先安装 [Python 3.13](https://www.python.org/downloads/)（启用 Python Launcher）和 [Node.js 24.9 或更新版本](https://nodejs.org/en/download)，再运行 `install.cmd`。

维护者可用 `python tools/build_windows_bundle.py study_agent-v1.0-windows-x64.zip` 将当前 Git 提交和经过 SHA-256 验证的运行时打包。

默认数据目录为 `%LOCALAPPDATA%\StudyAgent`。个人资料、学习状态和配置都写入数据目录。可用 `start.cmd --data-dir "D:\我的学习看板"` 指定独立数据目录。

使用默认 DeepSeek 官方地址时，问答自动复用操作台密钥，保存后立即生效。已有的问答专用配置或数据目录 `.env` 中的 `DEEPSEEK_API_KEY` 优先。操作台自定义端点的密钥不会用于问答。预习等功能仍可从 `.env` 读取密钥，字段见 `.env.example`。配置密钥前，仍可浏览看板和导入分享包。旧版 Office 格式的自动转换需要本机有支持对应格式的 Office 软件。教务系统课表抓取需要单独安装 timetable-pipeline 并在数据目录的 `.env` 设置 `STUDY_TIMETABLE_PIPELINE`。

## 学习和分享

- 「知识点」显示课件精讲、名词解释和考点，精讲末尾附有便于背诵的重点清单。
- 「复习」可在所选课件内自测，也可按题型或已有考点练习题库原题。题库会标明原文答案和 AI 拟写的参考答案。
- 「总览」集中提供分享包入口。可以整科分享，也可以只选原文件、单份资料、一道题、一个知识点或一篇笔记。整科导出时可勾选包含笔记。导入时拖入 ZIP 并查看包内清单。

## Render 部署

选择 Python 运行环境，根目录留空。将第一条命令填入 Build Command，将第二条填入 Start Command。

```bash
pip install -r requirements.txt && python tools/prepare_seed.py
```

```bash
python tools/start_with_seed.py --host 0.0.0.0 --port "$PORT" --no-open
```

构建仅准备向量模型。首次启动创建空白资料库。若已挂载持久磁盘，可用 `KB_HOME` 指定磁盘上的数据目录并继续使用现有数据。没有持久磁盘时，重启或重新部署可能丢失线上写入。操作台及其他需要本机权限的功能在本机版使用。

## 来源和许可

学习看板源代码采用 MIT 许可，版权归潜声海豚。自学助手改编自 jeremylinnnnn 的 [个人自学教练（personal-study-coach）](https://github.com/jeremylinnnnn/personal-study-coach)。上游 MIT 许可保存在 `tools/study_console/coach_skill/LICENSE`。

第三方字体、渲染器、模型和依赖依据各自许可。源码包包含前端所需的排版资产，运行依赖由安装程序单独取得。PyMuPDF 采用 AGPL-3.0 或商业双许可。组合分发时需要遵守其适用条款。详见 [第三方声明](THIRD-PARTY-NOTICES.md)。
