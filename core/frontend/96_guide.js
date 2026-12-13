// One registry drives search, task sequences, page navigation and in-page help.
// A step may reveal a panel or fill a draft; it never submits, confirms or deletes.
const GUIDE_PAGES = {home:'学科',find:'搜索',settings:'设置',bank:'资料 · 题库',reader:'精讲窗口',
  ...Object.fromEntries(Object.entries(VIEWS).map(([k,v])=>[k,v.label]))};
const guideStep = (page, target, title, text, options={})=>({page,target,title,text,
  ...(page==='reader'?{link:'lecture',need:'需要先为当前学科生成课件精讲。'}:{}), ...options});
const guideCommand = (title,text,sample)=>guideStep('console','#console-input',title,text,{sample});
const GUIDE_STEPS = {
  demoBook:guideStep('preview','.pv-main h3 | .pv-main h2','先看一道生活里的题','小讲堂有 8 排座位，第一排 12 座，往后每排多 3 座。先猜一猜全场能坐多少人，再点左侧小节读预习。整条体验路线无需密钥。',{fallback:'.pv-top',need:'请先选择示例教材，打开第 1 章预习。'}),
  demoText:guideStep('kps','#bookkp-next | [data-book-window]','读一段教材精讲','这一章有 3 个知识点。试试“先回忆，再看答案”，再对照下方的教材原页。以后可以从教材预习的“查看教材总结”重新打开。',{fallback:'#book-kp-panel',need:'未找到示例教材总结。'}),
  demoSlide:guideStep('reader','#mmkp-next | #coach-point-title','逐页看座位怎样增加','看图中每一排的座位数。点“下一知识点”看第 8 排为什么只加 7 次，再往后读倒序配对和记忆清单。'),
  demoSource:guideStep('reader','#mmkp-body .coach-book-page-link | #mmkp-body .coach-slide-link','把结论和原页对照','点击讲解中的教材页码，对照定义与例子。关掉原页后回到这里。点“课件第几页”也能在讲义内往返。'),
  demoFocus:guideStep('reader','#coach-exam-reading','从一道题看一类考法','看看哪些题要算最后一排，哪些题要合计全场。考点聚焦汇总了本章 12 道示例题，可以据此挑选接下来的练习。',{fallback:'#coach-exam-btn'}),
  demoTerms:guideStep('kps','#term-box .coach-side-item','回顾 5 个双语名词','先读公差的定义，再比较通项公式与前 n 项和。点释义下方的出处可核对教材。',{fallback:'#term-unfold',need:'选择等差数列，展开名词解释。'}),
  demoBank:guideStep('bank','#qb-type-grid','看看 6 种题型','每种题型各有两道。点“计算题”，展开小讲堂那道题，查看原文答案。还可以按考点筛选或查看分布。',{fallback:'#qb-chapter'}),
  demoTry:guideStep('review','[data-rvp-question] [data-rvp-check]','亲手做一道','在题库练习中选题型或考点。先作答，再点“核对答案”。上方的 AI 自测是另一个功能，这里直接使用已有题目。',{fallback:'#rvt-course-picker',need:'选择等差数列示例课件后，再到下方练习。'}),
  demoNote:guideStep('notes','#nt-groups .nt-kp[open] [data-note] | #nt-groups .nt-kp | #nt-groups .nt-grp','把易错点留给下次','打开“为什么少走一步”这篇示例笔记。以后读精讲时，点“记入笔记”就能在对应知识点下记下自己的理解。',{fallback:'#nt-q',reveal:'#nt-groups .nt-kp'}),
  demoEnd:guideStep('home','#subj-btn','开始自己的第一门课','点右上角的学科名，新建一个空白学科，让自己的资料和示例分开。再从使用指南的“快速上手”开始，按步骤配置和添加教材。'),
  subject:guideStep('home','#subj-btn','选好学科','点右上角的学科名，新建、重命名或切换学科。教材、讲义和题库按学科分开，先确认这里显示的是你要学的那一门。'),
  key:guideStep('settings','#setting-CONSOLE_API_KEY','连接 AI','在操作台参数中填写 API 密钥，核对服务地址和模型，再点下方“保存参数”。已经配好可直接下一步。本地搜索和阅读不需要密钥。',{tab:'console'}),
  text:guideStep('docs','#dz','上传教材','分类已选“教材”。把教材文件拖进框里，或点“选择文件”。等上传完成，再到文件列表把教材按章入库。',{folder:'教材'}),
  chapters:guideStep('docs','[data-coach-book][data-force="false"] | [data-coach-book]','按章入库','在对应教材行点“按章入库”。等入库完成，到教材预习检查目录。若按钮显示“重新按章入库”，已经处理过，不必重复点击。',{fallback:'#raw-delete-all | #dz',need:'请先在本机文件列表中添加教材。',link:'text'}),
  slides:guideStep('docs','#dz','添加课件','把 PPT、PPTX 或 PDF 拖进“课件”文件夹。文件名里写清章号和标题，操作台就更容易找到和教材对应的原件。无需另做入库。',{folder:'课件'}),
  exams:guideStep('docs','#im-sub','归档考试资料','习题集、真题、笔记等放入“考试资料”或其子分类。选好再拖入下方区域。摘题可以直接读取这些原件。',{folder:'考试资料'}),
  files:guideStep('docs','#raw-delete-all','管理本机原件','在本机文件列表查看分类和状态。点每行的“⋯”重命名或删除原文件，也可以勾选后批量操作。删除原件和移除入库记录是两种不同的操作。',{fallback:'#dz',need:'添加文件后会在这里列出原件。',link:'text'}),
  indexed:guideStep('docs','#docs-indexed h2','检查入库结果','在“已入库资料”核对资料、状态和时间。行末菜单可修改标题、重命名文件或移除资料。移除索引前仔细查看关联内容，保留原件不代表保留衍生内容。',{fallback:'#docs-tabs'}),
  ask:guideCommand('说清目标和范围','这里可以派任务。说出学科内的文件、章节和预期结果。试试填入示例，按自己的资料改好后再发送。','先列出当前学科已有的教材、课件和考试资料，再告诉我下一步适合做什么。'),
  attach:guideStep('console','#console-folder | #console-attach','随对话添加资料','先选上传分类，再把原件拖进对话区或点“添加资料”。上传教材可能直接触发分章入库；只想整理文件时，从“资料”页上传。',{fallback:'#console-input',link:'text'}),
  dialogue:guideStep('console','.console-question form | .console-question | #console-new','回答追问与新建对话','遇到选项卡，勾选或填写补充信息，再提交给操作台继续。可展开操作记录核对经过。换任务时，用“新对话”开始。'),
  tasks:guideStep('console','#console-refresh','跟踪任务进度','在任务进度区点“刷新”检查状态。任务还在运行时不用重复发送。完成后，到知识点、资料里的题库或复习查看相应结果。'),
  tools:guideStep('console','#console-catalog','查看可操作的功能','这里按类别列出了操作台当前能执行的任务。需要多步操作时，写清顺序和范围，例如“只整理第 1 章，先摘题，再聚焦考点”。',{reveal:'#console-catalog'}),
  lecture:guideCommand('生成课件精讲','把示例里的章节改成实际文件名。发送后，在“任务进度”查看状态。生成完成再去知识点阅读，已有精讲可以直接下一步。','请逐页精讲第 1 章课件，结合教材解释关键原理，标出完整教材页码范围，最后整理本章记忆重点。'),
  map:guideStep('kps','#mm-doc','选择精讲','从学习导图选一份课件精讲，点“展开导图”，再点要读的知识点。也可以跟随下一步，直接进入当前讲义。',{fallback:'#mm-box',need:'当前学科还没有精讲。可以先去操作台生成。',link:'lecture'}),
  read:guideStep('reader','#mmkp-next | #coach-point-title','逐页阅读讲义','用目录或上、下一知识点切换。展开“原页”对照课件和下方讲解。小屏可用顶部“目录”，也可以拖动窗口顶部调整位置。'),
  cite:guideStep('reader','#mmkp-body .coach-book-page-link | #mmkp-body .coach-slide-link | #coach-page-label | #coach-point-title','对照教材与课件','点击教材页码，可在原页窗口前后翻页。点课件里引用其他页的链接可以跳转，再用讲义底部的返回按钮回到原知识点。'),
  insight:guideStep('reader','#coach-exam-btn | #coach-sidebtn','查看考点与名词','“考点聚焦”在阅读区打开章节研判；名词解释在右栏，窄屏可点“名词解释”。没有结果时，可以从指南查找“整理重点名词”或“生成考点聚焦”。'),
  note:guideStep('reader','#mmkp-note','记入笔记','在当前知识点下点“记入笔记”，用自己的话写下易错之处并保存。“查看笔记”可重读。同一个知识点可以持续补充。'),
  related:guideStep('reader','#mmkp-links-btn | #coach-export-point','找联系与导出','点“知识联系”查看关联内容，用“检索此主题”查找相关原文。若只需要带走这一节，用“导出知识点”；可迁移的分享包在总览。'),
  terms:guideCommand('整理重点名词','指定课件或章节。让操作台按原文核对术语，结果会进入名词解释栏和对应精讲。','请整理第 1 章课件与教材中同时有中英文标注和上下文释义的重点名词，保留出处，写入本章精讲。'),
  glossary:guideStep('kps','#term-doc:not(:disabled)','展开名词解释','切换到要复习的章节，点“展开”读中英文、定义与出处。收起后可以换章。也可以在精讲窗口右侧边读边查。',{fallback:'#term-box | #term-doc',need:'暂时没有可以展开的名词释义。',link:'terms'}),
  extract:guideCommand('摘题并匹配答案','先按章入库教材，再上传习题集原件。把示例换成要摘取的范围；已有题库可以直接往下看。','请从考试资料中的习题集摘取第 1 章全部题目，保留选项、图表和跨页答案，逐题配对，按教材章节和题型写入题库。'),
  bank:guideStep('bank','#qb-chapter','定位章节和题型','先选资料来源，再选教材章节。试试只看某一本习题集，也可以选择全部资料做跨来源复习。'),
  types:guideStep('bank','#qb-type-grid .qb-type | #qb-type-grid','按题型分组','点击选择题、填空题、名词解释、简答题、论述题或计算题，查看各组数量。没有题目时，换一章或回操作台摘题。',{fallback:'#qb-chapter',link:'extract'}),
  answer:guideStep('bank','.qbank-item summary','核对原题和答案','点题干展开详情，再展开答案，点击出处核对原页。章节不对时，选择“移到章节”并保存。',{fallback:'#qb-type-grid | #qb-chapter',need:'当前范围没有题目。可以换章节或题型，也可以去摘题。',link:'extract'}),
  move:guideStep('bank','.qbank-item[open] [data-qb-assign]','纠正章节归属','已展开一道题。用“移到章节”选择合适的教材章节，再点“保存章节”。不确定归属时可选“待归章”。',{fallback:'#qb-chapter',need:'需要先选有题目的章节。',link:'extract',reveal:'.qbank-item'}),
  tags:guideStep('bank','#qb-tag-build','研判本章考点','选定章节后，点“研判本章考点”前往操作台，核对章节再发送。查看结果时要区分原文答案、AI 拟答和逐题的考法标签。',{fallback:'#qb-chapter',need:'请先选有题目的章节。',link:'extract'}),
  filter:guideStep('bank','#qb-tag-filter summary','筛选与统计','在“考点筛选”勾选一个或多个标签，结合题型缩小范围。“考点分布”列出本章高频考法；取消筛选可恢复列表。',{fallback:'#qb-chapter',need:'选有题目的章节后可查看考点工具。',link:'extract',reveal:'#qb-tag-filter'}),
  lock:guideStep('bank','.qbank-item[open] .qb-exam-chip','修改并锁定考点','点题目上的考点标签，修改后勾选“人工锁定”并保存，避免重跑时被覆盖。也可以对待确认的题目单独处理。',{fallback:'#qb-chapter',need:'当前没有可编辑的题目标签。',link:'tags',reveal:'.qbank-item'}),
  focus:guideCommand('生成考点聚焦','这一步把逐题信息汇总成整章的备考建议。等完成后，到对应的课件精讲里点“考点聚焦”。','请根据第 1 章题库完成考点聚焦，结合教材说明常见考法、易错点和复习优先级，写入该章课件精讲。'),
  cleanup:guideStep('bank','#qb-management summary','区分两种清除操作','这里的清除范围是当前学科，不是选中的单章。清除考点会保留题目和答案；清除摘题数据会一并移除答案和考点。只体验指南时不用点清除。',{reveal:'#qb-management'}),
  preview:guideStep('preview','.pv-top','选教材做预习','从已入库的教材进入目录。在章名旁生成单章预习，或用“批量预习”一次选择多章。不必等课件精讲生成。'),
  section:guideStep('preview','.pv-chap-head','按小节推进','展开章名，点“查看预习”选小节。先读这一节要解决的问题，再看核心概念和容易混淆的地方。已有教材总结时也可以在此打开。',{fallback:'.pv-top',need:'先选择已分章的教材。',link:'text'}),
  batch:guideStep('preview','.pv-tools button[onclick^="textbookBatchChoose"]','批量预习多章','勾选需要的章节，点击“估算并继续”检查预计费用后再决定是否开始。只想复习某章时，直接使用章目录里的“查看预习”。',{fallback:'.pv-top',need:'先准备按章入库的教材。',link:'text'}),
  previewManage:guideStep('preview','.pv-tools button[onclick^="chapterQuestionsManage"]','整理本章回忆题','选择对应章节，再点“管理本章题目”，按组核对需要移除的题目。这里管理的是预习回忆题，与资料里的摘题题库分开。',{fallback:'.pv-top',need:'先打开一本已入库的教材。',link:'text'}),
  recall:guideStep('preview','.pv-main h3 | .pv-main h2 | .pv-side-h','回忆和核对出处','先合上正文试着回忆，再展开提示和出处，核对教材原页。如果已经生成教材总结，点章旁的“查看教材总结”可以逐点回顾与自评。',{fallback:'.pv-top',need:'选教材并打开有预习内容的一章。',link:'text'}),
  search:guideStep('find','#q','搜索本地资料','在顶栏输入关键词并回车。点命中结果的上下文，查看原文和相邻片段。用结果页的“返回”回到原页签。'),
  scope:guideStep('assistant','#chat-scope','限定问答范围','选择一本教材或一份讲义可以缩小查找范围，选“全部资料”则能跨资料对照。没有资料时，先上传教材并按章入库。'),
  chat:guideStep('assistant','#chatq:not(:disabled)','带着问题阅读','输入具体问题，可以让助手对比两种说法并引用证据，再围绕回答继续追问。需要重新开始时用“清空对话”。',{fallback:'#chat-key-warning | #chatq',need:'问答暂不可用。请检查模型密钥和当前资料。',link:'key'}),
  evidence:guideStep('assistant','#thread .cite | #thread .msg | #chat-scope','从回答回到原文','查看回答中的引用标记和出处，打开证据核对上下文。若出处来自课件精讲，可以沿链接回到对应知识点。'),
  notes:guideStep('notes','#nt-q','检索学习笔记','用关键词查找笔记，按课件或知识点展开分组。还没有笔记时，从精讲窗口的“记入笔记”开始。',{fallback:'#nt-go-kps | #view h2',link:'note'}),
  source:guideStep('notes','#nt-groups .nt-kp | #nt-groups .nt-grp','找回记录时的上下文','打开一条笔记，核对记录时间和来源。已绑定知识点的笔记可以从详情回跳到当时的讲义。',{fallback:'#nt-q | #nt-go-kps | #view h2',need:'当前没有可打开的笔记。',link:'note'}),
  course:guideStep('review','#rvt-course-picker:not(:disabled)','选择复习课件','选一份课件精讲。熟悉度、历史答卷和下方题库练习跟着课件切换，先核对课件名再开始。',{fallback:'#rvt-course-picker',need:'请先准备一份课件精讲。',link:'lecture'}),
  quiz:guideStep('review','[data-rvt-action]:not(:disabled)','开始填空自测','点“开始自测”，在答题窗口逐空填写后提交。批改会指出薄弱知识点并给出熟悉度。系统会在下次出题时参考这些薄弱点。',{fallback:'[data-rvt-action] | #rvt-course-picker',need:'还不能开始？检查课件选择及正在进行的任务。',link:'lecture'}),
  timeline:guideStep('review','.rvt-history-head','重看历史答卷','时间轴与曲线同步显示最近几次成绩，拖动可回看更早的记录。悬停看薄弱点，点击日期重看原题、你的答案、正确答案和批改。',{fallback:'#rvt-course-picker',need:'选择课件精讲并完成一次自测后，才会出现成绩。',link:'lecture'}),
  wrong:guideStep('mistakes','[data-mk-selftest] h2','回到薄弱知识点','按课件展开自测错题，比较你写的答案和正确答案。点“查看原答卷”找回整次测试，或点知识点回精讲补漏。'),
  practice:guideStep('review','[data-rvp-type]','按题型和考点练习','在题库练习里选择题型。有标签时还可限定考点。先自行作答，再核对答案，点上一题或下一题切换。',{fallback:'#rvp-title | #rvt-course-picker',need:'需要选好课件，并且对应章节的题库中有题。',link:'extract'}),
  evaluate:guideStep('review','[data-rvp-check]','核对答案与自评','作答后点“核对答案”，对照原文或拟答，再标记“答对了”或“需要再练”。没有参考答案时只能记录作答。题目下方可查原始出处。',{fallback:'#rvp-title | #rvt-course-picker',need:'当前课件暂没有可作答的练习题。',link:'extract'}),
  workbook:guideStep('mistakes','[data-mk-book] h2','管理错题本','在错题本查看状态与错因，整理已经解决的条目。这里的列表与上面的自测错题分开，批量删除前核对所选范围。'),
  reset:guideStep('review','[data-rvt-clear]','清除本课件自测记录','先核对选中的课件。这项操作只清除该课件的自测数据，包含历史和对应的自测错题。需要保留成绩时不要确认。'),
  overview:guideStep('overview','.ov-stat-link | .ov-stats','看今日进度','顶部数字可以点击。用它快速查看资料、课件知识点、待复习任务、未解决错题和笔记。'),
  queue:guideStep('overview','.ov-panels .ov-panel-head','从总览继续学习','向下浏览今日学习队列、课件自测、预习进度、待回顾教材和最近资料。点条目或卡片右侧入口继续。'),
  weak:guideStep('overview','.ov-secondary .ov-panel:last-child h2','检查薄弱点和资料构成','根据掌握度、复习间隔和遗忘次数选择优先回顾的知识点。旁边的“资料构成”可以检查资料类别和异常状态。'),
  importTime:guideStep('overview','#lesson-import','导入教务课表','选教务课表的读取方式，按窗口提示提供数据、学期和开学日期。读取后先核对课程、星期和节次，再确认写入。',{fallback:'#overview-timetable h2'}),
  courseTime:guideStep('overview','#lesson-add','手动增改课程','点“添加课程”填写课程名、教室、星期、节次与周次。已排好的课程可以点色块修改；用学期和周次查看指定日期。',{fallback:'#overview-timetable h2'}),
  plan:guideStep('console','#console-study-plan button','让操作台排自习','点“安排学习时间”，或直接告诉操作台你想排自习。填写学科、频率、时长、周末偏好和休息要求，系统会从课表里找空档。',{fallback:'#console-input'}),
  calendar:guideStep('overview','#overview-timetable [data-start]','在课表检查安排','确认安排后，自习直接出现在课程表上。按日期切周，检查是否冲突；课表变动后可“调整自习”重新安排，也可以移除自习。',{fallback:'#overview-timetable h2'}),
  share:guideStep('overview','#share-export','选择分享范围','点“导出分享包”，可以选整门学科、指定资料或单项内容。只想发一道题或一节知识点时，展开资料并勾选对应条目即可。'),
  package:guideStep('overview','#share-export','核对打包清单','在导出窗口按名称筛选，检查已选资料、子内容和笔记。按需要勾选原文件和已有页图，确认清单后导出 ZIP。',{exportPanel:true}),
  receive:guideStep('overview','#share-drop','接收分享包','先确认目标学科，把 ZIP 拖到这里或选择文件。预览清单，决定合并缺失、跳过已存在或覆盖匹配内容。导入后查看归位、跳过、待归类和失败明细。'),
  appearance:guideStep('settings','.page-appearance-range | #settings-pane h3','设置字体与公式大小','选择字体，分别调整文字和 LaTeX 公式大小。用牛顿第二定律和麦克斯韦方程组预览行内公式与方程组的比例。',{tab:'appearance'}),
  size:guideStep('settings','#kp-size-width','调整知识点窗口','用宽度和高度滑块调整阅读窗口占网页的比例。预览即时变化，设置会保存在当前浏览器，也可以恢复默认大小。',{tab:'appearance'}),
  model:guideStep('settings','#setting-CONSOLE_REASONING_EFFORT','配置模型与推理强度','选择主模型和推理强度，在下方设置最大上下文、输出和压缩比例。以字段说明为准，修改后记得保存参数。',{tab:'console'}),
  agents:guideStep('settings','#setting-CONSOLE_MAX_SUBAGENTS','管理子代理和超时','调整并行子代理数量、子代理模型及推理强度、工具并发数和超时。任务多时先小幅调整，观察任务进度再决定。',{tab:'console'}),
  prompts:guideStep('settings','.settings-prompt summary','查看或修改提示词','在功能列表选任务，展开具体模板。保留必要的变量和输出格式，编辑后保存；需要时恢复默认。标为固定内容的说明只读。',{tab:'prompt',fallback:'#settings-pane h3'}),
};
const GUIDE_ROUTES = {
  sample:['示例课','用等差数列体验完整学习流程','demoBook demoText demoSlide demoSource demoFocus demoTerms demoBank demoTry demoNote demoEnd'],
  quick:['快速上手','从建好学科到第一次自测','subject key text chapters slides lecture map read course quiz'],
  library:['学科与资料','按正确顺序准备三类资料','subject text chapters slides exams files indexed'],
  console:['操作台','从一句指令到查看任务结果','ask attach dialogue tasks tools'],
  lecture:['课件精讲','生成讲义，逐页阅读并查证','lecture map read cite insight note related'],
  terms:['名词与考点','把术语和考点带回讲义','terms glossary focus insight'],
  bank:['摘题与题库','从习题集整理原题、答案和考法','exams extract bank types answer move tags filter lock cleanup'],
  preview:['教材预习','从一本教材进入小节和回忆练习','preview section batch recall previewManage'],
  review:['复习与错题','自测、回看答卷，再做针对性练习','course quiz timeline wrong practice evaluate workbook reset'],
  research:['查找与问答','从关键词找到可信的原文依据','search scope chat evidence'],
  notes:['学习笔记','随手记下，再回到来源','note notes source'],
  schedule:['课表与自习','安排课程，让操作台寻找自习空档','importTime courseTime plan calendar'],
  overview:['总览与分享','查看进度，分享或接收学习成果','overview queue weak share package receive'],
  settings:['个性化设置','调整阅读体验、AI 参数和提示词','appearance size key model agents prompts']
};
const guideIds = route=>GUIDE_ROUTES[route][2].split(' ');
const GUIDE = {active:false, route:'quick', index:0, token:0, routing:false, target:null, minimized:false};
const GUIDE_BOOKMARK='study-guide:position:v2';
const guideHub=$('#guide-hub'), guideLayer=$('#guide-layer'), guideCard=$('#guide-card');
const guideAvailable = route => route!=='sample' || Boolean(FIRST?.example);
const guideDefault = () => GUIDE.active && guideAvailable(GUIDE.route) ? GUIDE.route : FIRST?.example ? 'sample' : 'quick';
function guideBookmark(){
  try {
    const [route,id]=JSON.parse(localStorage.getItem(GUIDE_BOOKMARK));
    if(Object.hasOwn(GUIDE_ROUTES,route) && guideAvailable(route) && guideIds(route).includes(id)) return {route,id};
  } catch {}
}
function guideDirectory(route){
  const query=$('#gh-find').value.trim().toLowerCase();
  const list=$('#gh-routes'), body=$('#gh-steps');
  list.innerHTML=Object.entries(GUIDE_ROUTES).filter(([k])=>guideAvailable(k)).map(([k,[name]])=>`<button type="button" data-gh-route="${k}" aria-pressed="${k===route&&!query}"><span>${name}</span><small>${guideIds(k).length} 步</small></button>`).join('');
  const button=(k,id,i)=>{
    const step=GUIDE_STEPS[id];
    return `<button type="button" class="gh-step" data-gh-path="${k}" data-gh-step="${id}"><span class="gh-index">${String(i+1).padStart(2,'0')}</span><span class="gh-label">${step.title}</span><small>${GUIDE_PAGES[step.page]}</small><span aria-hidden="true">›</span></button>`;
  };
  if(query){
    const found=new Set(), results=[];
    for(const [k,[name]] of Object.entries(GUIDE_ROUTES).filter(([k])=>k!=='quick' && guideAvailable(k))){
      guideIds(k).forEach((id,i)=>{
        const s=GUIDE_STEPS[id];
        const terms=[name,GUIDE_PAGES[s.page],s.title,s.text,s.sample].join(' ').toLowerCase();
        if(!found.has(id) && query.split(/\s+/).every(term=>terms.includes(term))){
          found.add(id); results.push(button(k,id,i));
        }
      });
    }
    body.innerHTML=`<h3 role="status">找到 ${results.length} 个步骤</h3>`+(results.join('')||'<p>换个关键词试试，或从目录选一个任务。</p>');
  } else {
    const ids=guideIds(route);
    body.innerHTML=`<div class="gh-feature"><div><small>${route==='quick'?'推荐新用户':'分步指引'} · ${ids.length} 步</small><h3>${GUIDE_ROUTES[route][1]}</h3></div><button type="button" class="act" data-gh-path="${route}" data-gh-step="${ids[0]}">开始引导 →</button></div>`+ids.map((id,i)=>button(route,id,i)).join('');
    const selected=$('[aria-pressed="true"]',list);
    list.scrollTop=selected.offsetTop-list.offsetTop-list.clientHeight/2;
    list.scrollLeft=selected.offsetLeft-list.offsetLeft-list.clientWidth/2;
  }
  body.scrollTop=0;
}
function startUserGuide(){
  if(guideHub.open)return;
  const mark=guideBookmark();
  $('#gh-find').value='';
  $('#gh-resume').innerHTML=mark?`<button type="button" class="ghost" data-gh-path="${mark.route}" data-gh-step="${mark.id}">继续上次 · ${GUIDE_STEPS[mark.id].title} →</button>`:'';
  guideHub.showModal();
  guideDirectory(guideDefault());
}
$('#guide-btn').onclick=startUserGuide;
$('#gh-find').oninput=()=>guideDirectory(guideDefault());
guideHub.addEventListener('keydown',e=>{e.stopPropagation();if(e.key==='Enter'&&e.target.id==='gh-find') $('#gh-steps [data-gh-step]')?.click();});
guideHub.onclick=e=>{
  const b=e.target.closest('button');
  if(e.target===guideHub||b?.hasAttribute('data-gh-close'))return guideHub.close();
  if(!b)return;
  if(b.dataset.ghRoute){
    $('#gh-find').value='';guideDirectory(b.dataset.ghRoute);
    safeFocus($(`[data-gh-route="${b.dataset.ghRoute}"]`));
  }
  if(b.dataset.ghPath)guideStart(b.dataset.ghPath,b.dataset.ghStep);
};
const guideFrame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
function guideVisible(selectors){
  for(const selector of (selectors||'').split(' | ').filter(Boolean)){
    const el=$(selector);
    if(el?.getClientRects().length && getComputedStyle(el).visibility!=='hidden')return el;
  }
  return null;
}
function guideCurrent(){return guideIds(GUIDE.route)[GUIDE.index];}
function guidePage(){
  if(settingsDialog.open)return 'settings';
  if(guideVisible('#coach-point-title'))return 'reader';
  return CURRENT==='docs' && DOCS_TAB==='bank'?'bank':CURRENT;
}
function guideExit(done=false){
  GUIDE.token++;GUIDE.active=false;GUIDE.routing=false;GUIDE.target=null;
  guideObserver.disconnect();guideLayer.hidden=true;
  document.body.append(guideLayer);
  if(done){try{localStorage.removeItem(GUIDE_BOOKMARK);}catch{}}
}
function guideStart(route,id=guideIds(route)[0]){
  if(guideHub.open)guideHub.close();
  return guideShow(route,guideIds(route).indexOf(id));
}
// Use the same navigation, folder-change and settings handlers as normal use.
async function guideNavigate(s,token,demo){
  if(s.page!=='settings' && !closeSettings())return false;
  if(s.folder && $('#im-sub')?.disabled){toast('请等当前上传完成后再切换分类。');return false;}
  if(s.page!=='reader' && guideVisible('#coach-point-title'))evPopClose();
  if(!s.exportPanel && $('#modal.on #share-export-body'))closeModal();
  if(s.page==='settings'){
    await openSettings(s.tab==='prompt'?'appearance':s.tab);
    if(token!==GUIDE.token)return false;
    if(s.tab==='prompt' && settingsView?.ready){
      const group=settingsView.groups.find(g=>g.label==='课件精讲') || settingsView.groups[0];
      if(group)chooseSettingsPage(settingsView,'prompt:'+group.id);
    }
    if(!settingsDialog.open)return false;
    settingsDialog.append(guideLayer);
  }else{
    document.body.append(guideLayer);
    if(['home','find'].includes(s.page))return true;
    const view=s.page==='bank'?'docs':s.page==='reader'?'kps':s.page;
    let change= CURRENT!==view || Boolean($('#view > .card > h2')?.textContent.startsWith('检索「'));
    if(view==='docs'){
      const tab=s.page==='bank'?'bank':'main';
      change ||= DOCS_TAB!==tab || !$('#docs-tabs'); DOCS_TAB=tab;
    }
    if(BOOKPOP.open)bookWindowClose();
    if(demo && s===GUIDE_STEPS.demoText){
      BOOKKP.docId=demo.book; BOOKKP.chapter=1;
      MINDMAP.mode='textbook'; change=true;
    }else if(view==='kps' && MINDMAP.mode==='textbook'){
      MINDMAP.mode='courseware';change=true;
    }
    if(demo && view==='preview'){
      PV.docId=demo.book; PV.sel={ch:1,sec:null}; PV.open[1]=true; change=true;
    }
    if(demo && s.page==='bank'){
      Object.assign(Q_BANK_VIEW,{source:'',chapter:demo.chapter,tags:[],kind:null});
      change=true;
    }
    if(demo && s===GUIDE_STEPS.demoTerms){
      coachTermsChoice=demo.chapter; coachTermsOpen=true; change=true;
    }
    if(change)await go(view);
    if(token!==GUIDE.token || CURRENT!==view)return false;
    if(s.folder){
      const select=$('#im-sub');
      if(select && !select.disabled && [...select.options].some(o=>o.value===s.folder)){
        select.value=s.folder;select.dispatchEvent(new Event('change',{bubbles:true}));
      }
    }
    if(demo && s===GUIDE_STEPS.demoText && $('[data-book-window]')){
      await bookOpenWindow($('[data-book-window]').dataset.bookWindow);
    }
    if(demo && s.page==='review'){
      const picker=$('#rvt-course-picker');
      const match=picker && [...picker.options].find(o=>o.value===demo.course);
      if(match && !picker.disabled && picker.value!==match.value){
        picker.value=match.value;
        await picker.onchange();
      }
    }
    if(demo && s.page==='reader'){
      if(!guideVisible('#coach-point-title') || COACH_MAP.documentId!==demo.lecture ||
          (s!==GUIDE_STEPS.demoFocus && $('#coach-exam-reading'))){
        if(guideVisible('#coach-point-title'))evPopClose();
        const select=$('#mm-doc');
        if(select && select.value!==demo.chapter && [...select.options].some(o=>o.value===demo.chapter)){
          select.value=demo.chapter;
          await select.onchange();
        }
        await openCoachReader(demo.chapter,'lecture',0,demo.lecture);
      }
      if(s===GUIDE_STEPS.demoFocus && !$('#coach-exam-reading'))$('#coach-exam-btn')?.click();
    }else if(s.page==='reader' && !guideVisible('#coach-point-title') && $('#mm-doc')?.value){
      await openCoachReader($('#mm-doc').value,'lecture',0,COACH_MAP.documentId);
    }
    if(s.exportPanel && $('#share-export') && !$('#modal.on'))await openShareExport(SUBJ.cur);
  }
  if(s.reveal){
    const d=s.reveal==='.qbank-item'?$('.qbank-item[open]')||$('.qbank-item'):$(s.reveal)?.closest('details');
    if(d)d.open=true;
  }
  return true;
}
async function guideShow(route,index,follow=false){
  if(GUIDE.routing)return;
  const id=guideIds(route)[index], s=GUIDE_STEPS[id];
  if(!s)return;
  const token=++GUIDE.token;
  GUIDE.routing=true;
  const previous=GUIDE.active;
  GUIDE.active=true;
  guideCard.setAttribute('aria-busy','true');
  try{
    if(!follow && !await guideNavigate(s,token,route==='sample' && FIRST?.example)){
      if(token===GUIDE.token && !previous)guideExit();
      return;
    }
    if(token!==GUIDE.token)return;
    Object.assign(GUIDE,{route,index,minimized:false,target:null,missing:null,base:CURRENT,subject:SUBJ.cur});
    try{localStorage.setItem(GUIDE_BOOKMARK,JSON.stringify([route,id]));}catch{}
    await guideFrame();
    if(token!==GUIDE.token)return;
    guideLayer.hidden=false;
    guideRefresh(true);
    if(!follow)safeFocus(guideCard);
    guideObserver.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','disabled','open','class']});
  }catch(err){
    if(token===GUIDE.token){guideExit();toast('无法打开这一步：'+err.message);}
  }finally{
    if(token===GUIDE.token){GUIDE.routing=false;guideCard.removeAttribute('aria-busy');guideSchedule();}
  }
}
function guideRender(){
  const ids=guideIds(GUIDE.route), i=GUIDE.index, s=GUIDE_STEPS[ids[i]], next=GUIDE_STEPS[ids[i+1]];
  const close='<button class="gh-close" data-guide="close" aria-label="退出引导，保留进度" title="退出引导，保留进度">×</button>';
  guideCard.classList.toggle('gh-mini',GUIDE.minimized);
  if(GUIDE.minimized){
    guideCard.innerHTML=`<button class="gh-resume-mini" data-guide="expand">${i+1}/${ids.length} · ${s.title} ↑</button>${close}`;
    return;
  }
  const help=GUIDE.missing&&s.link?`<button class="gh-text" data-guide="help">去${GUIDE_STEPS[s.link].title} →</button>`:'';
  const label=next?`${s.page===next.page?'下一步':'去'+GUIDE_PAGES[next.page]} · ${next.title} →`:'完成引导 ✓';
  guideCard.innerHTML=`<div class="gh-card-top"><button class="gh-text" data-guide="menu" title="打开指南目录">☰　${GUIDE_ROUTES[GUIDE.route][0]}</button><span>${i+1} / ${ids.length}</span>
    <button class="gh-close" data-guide="min" title="收起提示" aria-label="收起提示">−</button>${close}</div>
    <div class="gh-progress"><i style="width:${100*(i+1)/ids.length}%"></i></div>
    <div aria-live="polite"><h3>${s.title}</h3><p>${s.text}</p>
    ${GUIDE.missing?`<div class="gh-tip">${s.need||'这个位置暂不可用，请检查当前页面。'} ${help}</div>`:''}</div>
    ${s.sample?`<div class="gh-sample"><span>${s.sample}</span><button class="gh-text" data-guide="fill">填入指令</button></div>`:''}
    <div class="gh-foot">${i?'<button class="gh-text" data-guide="prev">上一步</button>':''}<button class="act" data-guide="next">${label}</button></div>`;
}
guideCard.onclick=e=>{
  const button=e.target.closest('[data-guide]');if(!button)return;
  const action=button.dataset.guide;
  if(action==='close')return guideExit();
  if(GUIDE.routing)return;
  const ids=guideIds(GUIDE.route), step=GUIDE_STEPS[guideCurrent()];
  if(action==='menu')return startUserGuide();
  if(action==='prev')return guideShow(GUIDE.route,GUIDE.index-1);
  if(action==='next')return GUIDE.index+1===ids.length ? guideExit(true) : guideShow(GUIDE.route,GUIDE.index+1);
  if(action==='help'){
    const route=ids.includes(step.link)?GUIDE.route:Object.keys(GUIDE_ROUTES).find(k=>k!=='quick' && guideIds(k).includes(step.link));
    if(route)return guideStart(route,step.link);
  }
  if(action==='fill'){
    const input=$('#console-input');if(!input||input.disabled)return toast('请等待操作台就绪。');
    if(input.value.trim() && input.value!==step.sample && !confirm('输入框已有草稿，要替换成这条示例吗？'))return;
    input.value=step.sample;input.dispatchEvent(new Event('input',{bubbles:true}));safeFocus(input);
    button.textContent='已填入';return;
  }
  if(action==='min'||action==='expand'){
    GUIDE.minimized=action==='min'; guideRender();guideRefresh(!GUIDE.minimized);safeFocus(guideCard);
  }
};
// Rebind after the page replaces a card asynchronously. Never scroll on a timer:
// the user can read or edit in place, then jump back to the highlighted control.
function guideRefresh(initial=false){
  if(!GUIDE.active)return;
  const step=GUIDE_STEPS[guideCurrent()];
  const panel=step.exportPanel && $('#modal.on #share-export-body');
  const primary=panel?guideVisible('#modal.on .share-scope | #modal.on #share-export-body'):guideVisible(step.target);
  const target=primary||guideVisible(step.fallback)||guideVisible(step.page==='reader'?'#mm-doc | #mm-box':'#view h2 | #view .empty');
  const missing=!primary;
  const covered=Boolean($('#subj-menu.on') || ($('#modal.on')&&!panel));
  guideLayer.hidden=covered;
  if(covered)return;
  if(initial||missing!==GUIDE.missing){GUIDE.missing=missing;guideRender();}
  if(initial || target!==GUIDE.target){
    GUIDE.target=target;
    if(target&&!GUIDE.minimized){
      if(guideVisible('#coach-point-title'))UI_PERSIST.holdUntil=Date.now()+500;
      target.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
    }
  }
  guidePosition();
}
function guidePosition(){
  const hole=$('#guide-hole'), rect=GUIDE.target?.getBoundingClientRect();
  const w=document.documentElement.clientWidth, h=innerHeight, gap=14;
  const cw=guideCard.offsetWidth, ch=guideCard.offsetHeight;
  const clamp=(n,a,b)=>Math.max(a,Math.min(n,b));
  const visible=rect&&rect.width&&rect.height&&rect.bottom>0&&rect.top<h&&rect.right>0&&rect.left<w;
  hole.hidden=GUIDE.minimized||!visible;
  let left=w-cw-gap, top=h-ch-gap;
  if(!hole.hidden){
    const x=Math.max(4,rect.left),y=Math.max(4,rect.top),right=Math.min(w-4,rect.right),bottom=Math.min(h-4,rect.bottom);
    Object.assign(hole.style,{left:(x-4)+'px',top:(y-4)+'px',width:(right-x+8)+'px',height:(bottom-y+8)+'px'});
    const reader=$('#mmkp-body')?.getBoundingClientRect();
    if(reader && GUIDE.target.closest('.evpop') && w-reader.right>cw+gap && right<reader.right+5){left=reader.right+gap;top=y;}
    else if(w-right>cw+gap*2){left=right+gap;top=y;}
    else if(x>cw+gap*2 && rect.width<w*.45){left=x-cw-gap;top=y;}
    else {
      left=right-cw;
      top=(h-bottom>=ch+2*gap||h-bottom>=y)?bottom+gap:y-gap-ch;
    }
  }
  guideCard.style.left=clamp(left,10,w-cw-10)+'px';guideCard.style.top=clamp(top,10,h-ch-10)+'px';
}
let guideFrameId=0;
function guideSchedule(){
  if(!GUIDE.active||guideFrameId||GUIDE.routing||guideHub.open)return;
  guideFrameId=requestAnimationFrame(()=>{
    guideFrameId=0;
    if(!GUIDE.active||GUIDE.routing||guideHub.open)return;
    const step=GUIDE_STEPS[guideCurrent()];
    if(guideCurrent()==='share' && $('#modal.on #share-export-body'))return guideShow('overview',guideIds('overview').indexOf('package'),true);
    if(step.page==='settings' && settingsView?.ready){
      const tab=settingsView.tab.startsWith('prompt:')?'prompt':settingsView.tab;
      if(tab!==step.tab)return guideShow('settings',guideIds('settings').findIndex(id=>GUIDE_STEPS[id].tab===tab),true);
    }
    if(step.page==='kps' && guideVisible('#coach-point-title'))return guideFollow('reader');
    if(step.page==='reader' && GUIDE.target?.closest('.evpop') && !guideVisible('#coach-point-title') && !$('#modal.on'))return guideFollow('kps');
    guideRefresh();
  });
}
const guideObserver=new MutationObserver(records=>{
  if(records.some(r=>!guideLayer.contains(r.target)&&!guideHub.contains(r.target)))guideSchedule();
});
function guideFollow(page){
  const ids=guideIds(GUIDE.route);
  const matches=id=>GUIDE_STEPS[id].page===page;
  const found=ids.findIndex((id,i)=>i>GUIDE.index&&matches(id));
  if(found>=0)return guideShow(GUIDE.route,found,true);
  if(ids.some(matches))return guideShow(GUIDE.route,ids.findIndex(matches),true);
  const route=Object.hasOwn(GUIDE_ROUTES,page)?page:Object.keys(GUIDE_ROUTES).filter(k=>!['quick','sample'].includes(k)).find(k=>guideIds(k).some(matches));
  if(route)guideShow(route,guideIds(route).findIndex(matches),true);
}
// When the learner picks a different upload folder, keep the instructions truthful.
document.addEventListener('change',event=>{
  if(event.target.id!=='im-sub'||!GUIDE.active||GUIDE.routing||!GUIDE_STEPS[guideCurrent()].folder)return;
  const folder=event.target.value.split('/')[0];
  const index=guideIds('library').findIndex(id=>GUIDE_STEPS[id].folder===folder);
  if(index>=0 && folder!==GUIDE_STEPS[guideCurrent()].folder)guideShow('library',index,true);
});
function guideViewReady(){
  if(!GUIDE.active||GUIDE.routing||guideHub.open)return;
  if(GUIDE.route==='sample' && GUIDE.subject!==SUBJ.cur)return guideExit(true);
  const page=guidePage(), step=GUIDE_STEPS[guideCurrent()];
  // Choosing a subject re-renders the old view. It is not a request to skip setup.
  if(step.page==='home' && CURRENT===GUIDE.base){
    if(GUIDE.subject!==SUBJ.cur)return guideShow(GUIDE.route,GUIDE.index+1);
    return guideSchedule();
  }
  if(page==='docs' && step.page!=='docs' && $('#im-sub')){
    const folder=$('#im-sub').value.split('/')[0];
    const index=guideIds('library').findIndex(id=>GUIDE_STEPS[id].folder===folder);
    if(index>=0)return guideShow('library',index,true);
  }
  if(page===step.page)guideSchedule();
  else guideFollow(page);
}
settingsDialog.addEventListener('close',()=>{
  if(settingsDialog.open)return;
  if(guideLayer.parentElement===settingsDialog)document.body.append(guideLayer);
  if(GUIDE.active&&!GUIDE.routing&&GUIDE_STEPS[guideCurrent()].page==='settings'){
    if(GUIDE.route==='quick')guideShow('quick',GUIDE.index+1);
    else guideExit();
  }
});
guideHub.addEventListener('close',guideSchedule);
window.addEventListener('resize',guideSchedule);
window.addEventListener('scroll',guideSchedule,true);
window.addEventListener('keydown',e=>{
  if(!GUIDE.active||guideHub.open||$('#modal.on,dialog[open]:not(#setmodal)')||e.isComposing)return;
  if(e.key==='Escape'){
    e.preventDefault();e.stopImmediatePropagation();guideExit();
  }else if(guideCard.contains(e.target)&&['ArrowLeft','ArrowRight'].includes(e.key)){
    e.preventDefault();$(`[data-guide="${e.key==='ArrowRight'?'next':'prev'}"]`,guideCard)?.click();
  }
},true);
