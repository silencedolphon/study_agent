# 学习看板 Study Agent v1.1.0

学习看板将本地课件、教材、题库和复习记录放在同一个学习空间。操作台通过 DeepSeek Harness 生成课件精讲、整理题目和考试考点。新用户可以先体验内置示例课，再为自己的资料新建学科。

## Windows 安装与启动

1. 从 [GitHub Releases](https://github.com/silencedolphon/study_agent/releases/latest) 下载 `study_agent-v1.1.0-windows-x64.zip`，解压到自己的文件夹。压缩包内置 Python 3.13.18 和 Node.js 24.9.0，无需另行安装。
2. 双击 `install.cmd`。首次安装会联网下载 Python 依赖、Harness 和本地嵌入模型。
3. 双击 `start.cmd`，打开 [学习看板](http://127.0.0.1:1037/)。
4. 点「体验示例课」，跟着使用指南学习。需要生成自己的内容时，在「设置 → 操作台参数」输入自己的 API 密钥。如果使用自定义端点，请同时填写支持 Messages API 的地址和该地址的密钥。
5. 创建或选择学科，上传教材、课件或考试资料。可以在「操作台」提出精讲、摘题和整理考点的要求。

如果下载的是源码包，先安装 [Python 3.13](https://www.python.org/downloads/)（启用 Python Launcher）和 [Node.js 24.9 或更新版本](https://nodejs.org/en/download)，再运行 `install.cmd`。

维护者可用 `python tools/build_windows_bundle.py study_agent-v1.1.0-windows-x64.zip` 将当前 Git 提交和经过 SHA-256 验证的运行时打包。

默认数据目录为 `%LOCALAPPDATA%\StudyAgent`。个人资料、学习状态和配置都写入数据目录。可用 `start.cmd --data-dir "D:\我的学习看板"` 指定独立数据目录。

使用默认 DeepSeek 官方地址时，问答自动复用操作台密钥，保存后立即生效。已有的问答专用配置或数据目录 `.env` 中的 `DEEPSEEK_API_KEY` 优先。操作台自定义端点的密钥不会用于问答。预习等功能仍可从 `.env` 读取密钥，字段见 `.env.example`。配置密钥前，仍可浏览看板和导入分享包。旧版 Office 格式的自动转换需要本机有支持对应格式的 Office 软件。教务系统课表抓取需要单独安装 timetable-pipeline 并在数据目录的 `.env` 设置 `STUDY_TIMETABLE_PIPELINE`。

## 先体验一堂示例课

首次使用全新数据目录时，看板会把原创微课「等差数列」导入默认学科。跟着「使用指南 → 示例课」走一遍，从讲堂的座位数理解公差、通项和求和。可以随时退出，在指南中继续。阅读和题库练习无需密钥，AI 生成、自测和问答需要配置模型。

- 教材预习有 3 个小节，点「查看教材总结」可阅读教材精讲并做回忆题。逐页精讲可对照课件和教材原页，最后有记忆清单，另附 5 个双语名词、一份考点聚焦和一篇笔记。
- 题库有 6 种题型、12 道题、4 类考点。可按考点筛选，在复习里作答并核对原文答案。
- 升级时关闭旧版，解压到新文件夹，依次运行安装和启动脚本。沿用原来的数据目录，已有资料库不会自动混入示例。手动体验时，新建并切换到一个空学科，在「总览」拖入发行包内的 `examples/starter.zip`。无需再解压这个小 ZIP。
- 希望直接从空白库开始，可在新数据目录第一次启动时使用 `start.cmd --no-example`。删除过的示例不会在重启时重新生成。

示例文字、题目与 PDF 均由本项目原创，按项目 MIT 许可分发。维护者可在已安装项目依赖及 ReportLab 的环境中执行 `python tools/build_example.py --model 本地嵌入模型目录` 重新生成示例包。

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

[在线体验示例课](https://study-agent-uukw.onrender.com/) 直接打开等差数列示例。Render 使用默认目录时，每次启动都会在隔离的临时目录导入随包示例，只开放阅读和浏览器内练习。访客可以跟着使用指南看教材与课件原页、查名词、看考点和核对答案。需要上传自己的资料、保存学习记录或使用 AI 时，请下载本机版。

仅在自行做好访问控制的私有环境中，将 KB_HOME 指向单独的持久磁盘目录以使用自己的库。这会退出公开示例模式。操作台等需要本机权限的功能仍限本机使用。

## 来源和许可

学习看板源代码采用 MIT 许可，版权归潜声海豚。自学助手改编自 jeremylinnnnn 的 [个人自学教练（personal-study-coach）](https://github.com/jeremylinnnnn/personal-study-coach)。上游 MIT 许可保存在 `tools/study_console/coach_skill/LICENSE`。

第三方字体、渲染器、模型和依赖依据各自许可。源码包包含前端所需的排版资产，运行依赖由安装程序单独取得。PyMuPDF 采用 AGPL-3.0 或商业双许可。组合分发时需要遵守其适用条款。详见 [第三方声明](THIRD-PARTY-NOTICES.md)。

## 课件精讲与断点续跑

- 知识点窗口优先展示概念之间的联系、成立条件与关键推导，按需展开补充讲解。部分旧讲义也支持折叠，原稿和导出内容不变。
- 操作台按小组撰写，逐页核验原图、页码和引用，只为可疑页面派发复核。正常完成一组后，在学科索引目录的 `.lecture-progress` 下保存本地断点，整份成功保存后清理。
- 汇总失败会自动重试一次。若任务暂停或看板重启，在操作台指定原章节和原课件继续精讲。相同资料版本、教材切块和精讲规则下会恢复完整分组，未完成的小组需要重新处理。
- 操作台回复下的「Token 用量」可展开查看各阶段输入、输出和缓存读取。用量来自模型已返回的记录，实际费用以服务商账单为准。
- 在「设置 → 操作台参数 → 子代理与工具」可分别调整异常页复核和记忆清单的推理强度，默认均为 high。

本地回归检查可运行 `python tools/check_lecture_resume.py` 和 `node tools/check_lecture_runtime.mjs`，无需模型密钥。
