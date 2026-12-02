
"""Typed dashboard capabilities exposed to the Study Desk MCP plugin."""
from dataclasses import dataclass, field
from urllib.parse import urlencode
import json
import re


@dataclass(frozen=True)
class Capability:
    title: str
    route: str
    fields: dict = field(default_factory=dict)
    effect: str = ""
    prepare: str = ""


ID = {"type": "integer", "minimum": 1, "maximum": 2**53-1}
NUMBER = {"type": "integer", "minimum": 0, "maximum": 100_000}
TEXT = {"type": "string", "minLength": 1, "maxLength": 400}
BODY = {**TEXT, "maxLength": 12_000}
FLAG = {"type": "boolean"}
WORKERS = {**ID, "maximum": 4}
INGEST_OPTIONS = {"force": FLAG, "no_ocr": FLAG, "no_figures": FLAG, "workers": WORKERS}
DIRECT_INGEST = {"ingest_pending", "estimate_ingest", "convert_office", "import_path"}
IDS = {"type": "array", "items": ID, "minItems": 1, "maxItems": 50, "uniqueItems": True}
PATHS = {"type": "array", "items": TEXT, "minItems": 1, "maxItems": 50, "uniqueItems": True}
CH = {"doc_id": ID, "chapter": ID}
DOC = {"doc_id": ID}
NOTE = {"name": TEXT}
WEEKDAY = {**ID, "maximum": 7, "description": "1 是周一，7 是周日"}
WEEK = {**ID, "maximum": 60}
PERIOD = {**NUMBER, "maximum": 30, "description": "使用 0 清除节次；至少保留时间或节次之一"}
LESSON_FIELDS = {
    "title": {**TEXT, "maxLength": 100},
    "weekday": WEEKDAY,
    "start_time": {**TEXT, "minLength": 0, "maxLength": 5, "description": "24 小时制 HH:MM，空字符串清除"},
    "end_time": {**TEXT, "minLength": 0, "maxLength": 5, "description": "24 小时制 HH:MM，空字符串清除"},
    "location": {**TEXT, "minLength": 0, "maxLength": 120},
    "notes": {**TEXT, "minLength": 0, "maxLength": 500},
    "teacher": {**TEXT, "minLength": 0, "maxLength": 120},
    "term": {**TEXT, "minLength": 0, "maxLength": 30},
    "term_start_date": {**TEXT, "minLength": 0, "maxLength": 10, "description": "第一周周一 YYYY-MM-DD"},
    "start_period": PERIOD,
    "end_period": PERIOD,
    "weeks": {**IDS, "items": WEEK, "minItems": 0, "maxItems": 60, "description": "实际开课周次列表；空列表表示未限定"},
}
LESSON_TARGET = {"id": ID, "revision": ID}


def choices(*values):
    return {"type": "string", "enum": values}


def read(title, route, **fields):
    return Capability(title, route, fields)


def action(title, route, fields, effect="修改当前学科的数据。", prepare=""):
    return Capability(title, route, fields, effect, prepare)


TIMETABLE_CLI = {
    "timetable_cli_info": read("运行原课表管线的 --help 和 schools，确认支持的学校与用法", ""),
    "timetable_cli_inspect": read("使用原 CLI inspect 检查用户指定的本地会话文件，只返回识别摘要",
                                  "", input={**TEXT, "maxLength": 1024}, school=TEXT, url=TEXT),
    "timetable_cli_run": read("调用原 timetable CLI 的 fetch/extract/import 并保存 timetable.json",
                               "", command=choices("fetch", "extract", "import"), input={**TEXT, "maxLength": 1024},
                               term=TEXT, term_start=TEXT, school=TEXT, adapter=TEXT, base_url=TEXT, url=TEXT,
                               format=choices("auto", "schema", "hub", "raw")),
    "timetable_cli_review": read("按原管线的结果校验流程读取生成的 timetable.json", "", artifact_id=TEXT),
    "timetable_cli_stage": read("从已校验的原始产物准备加入总览，返回 import_id", "", artifact_id=TEXT),
}
TEXT_OFFSET = {**NUMBER, "maximum": 2**53 - 1}
CONSOLE_TEXT = {
    "read_conversation_message": read("按字符偏移续读当前对话的完整历史指令、回复或补充回答", "",
                                      turn_id=TEXT, field=choices("prompt", "answer", "clarifications"),
                                      offset=TEXT_OFFSET),
    "read_tool_output": read("按偏移续读当前对话中此前工具返回的长结果", "", result_id=TEXT, offset=TEXT_OFFSET),
}


READ = {
    "overview": read("学科总览", "/api/stats"),
    "timetable": read("读取课程表和课程编号、版本，可按学期、周次、星期查询，使用 next_after_id 续读",
                      "/api/timetable", weekday=WEEKDAY, after_id=ID, term={**TEXT, "maxLength": 30}, week=WEEK),
    "timetable_imports": read("读取用户在本机准备的教务课表及导入编号", "/api/timetable/imports"),
    "documents": read("已入库资料", "/api/docs"),
    "document": read("资料详情", "/api/doc", id=ID),
    "raw_files": read("本机资料清单（相对路径 rel）", "/api/raw"),
    "search": read("按关键词搜索入库内容", "/api/search", q=TEXT, k={**ID, "maximum": 20}),
    "source_excerpt": read("读来源切块", "/api/chunk", id=ID),
    "outline": read("课件知识导图", "/api/mindmap", doc_id=ID),
    "point": read("课件知识点总结", "/api/summary-kp", doc_id=ID, kp_id=TEXT),
    "related_knowledge": read("已整理知识点的关联候选", "/api/knowledge-links", doc_id=ID, kp_id=TEXT),
    "terms": read("课件名词解释", "/api/terms", doc_id=ID),
    "chapter_glossary": read("读取操作台生成的名词解释。省略 chapter 时列出已有成果的章节",
                             "/api/study-coach/terms", chapter=TEXT),
    "term_filter_options": read("教材名词筛选条件", "/api/terms/textbook-filter/options", doc_id=ID),
    "courseware_options": read("课件整理清单与费用（可按资料编号或标题关键词查询）",
                              "/api/kp-build/batch/options", doc_id=ID, q=TEXT),
    "courseware_progress": read("批量课件知识点进度和每份课件的结果", "/api/kp-build/batch/progress"),
    "textbooks": read("教材清单", "/api/preview/options"),
    "chapters": read("教材章节清单", "/api/preview/chapters", doc_id=ID),
    "preview": read("教材预习结果", "/api/preview/doc", **CH),
    "chapter_summary": read("教材知识点总结", "/api/textbook-kp/doc", **CH),
    "chapter_binding": read("课件与教材的章节绑定", "/api/deck-chapter", doc_id=ID),
    "questions": read("题库章节、题目与考点", "/api/question-bank", chapter=TEXT, offset=NUMBER,
                      source_id=ID, question_type=choices("choice", "blank", "definition", "short", "written", "calculation", "other")),
    "exam_tag_progress": read("考点任务进度", "/api/question-bank/tags/status", id=ID),
    "review_queue": read("待复习清单", "/api/queue", limit={**ID, "maximum": 50}),
    "review_items": read("知识点复习条目", "/api/kps"),
    "review_courseware": read("课件复习清单", "/api/review/coursewares"),
    "review_flow": read("课件复习进度", "/api/review/flow", doc_id=ID),
    "mistakes": read("错题", "/api/mistakes"),
    "notes": read("笔记目录", "/api/notes"),
    "note": read("笔记正文", "/api/note", **NOTE),
    "subjects": read("学科清单", "/api/subjects"),
    "share_packages": read("本机分享包清单（按包文件名导入）", "/api/share/packages"),
    "ingest_progress": read("批量入库进度和批次编号", "/api/ingest/batch/progress", batch=TEXT),
    "ingest_single_progress": read("单份与教材按章入库进度", "/api/ingest/progress"),
    "ingest_options": read("当前入库联动设置", "/api/ingest/options"),
    "tasks": read("当前学科正在运行的任务", ""),
}

MODEL = "将调用外接模型并按实际用量计费。"
WRITE = {
    "add_lesson": action("添加每周课程", "/api/timetable/save", LESSON_FIELDS, "写入总览的每周课程表。"),
    "edit_lesson": action("修改每周课程，只填需要修改的字段；请先取得课程编号和版本",
                          "/api/timetable/save", {**LESSON_TARGET, **LESSON_FIELDS}, "更新总览的每周课程表。"),
    "delete_lesson": action("从课程表删除一节课；请先取得课程编号和版本",
                             "/api/timetable/delete", LESSON_TARGET, "从总览的每周课程表删除指定课程。"),
    "import_timetable": action("导入用户已准备的教务课表；先查询 read_timetable_imports",
                               "/api/timetable/import", {"import_id": TEXT}, "把教务课程加入总览课程表。"),
    "ingest_courseware": action("入库课件和普通资料", "/api/ingest/batch", {"paths": PATHS, **INGEST_OPTIONS}, MODEL, "ingest"),
    "ingest_pending": action("入库全部待处理课件和普通资料", "/api/ingest/batch",
                             {"no_ocr": FLAG, "no_figures": FLAG, "workers": WORKERS}, MODEL, "ingest_pending"),
    "estimate_ingest": action("预估指定资料的入库工作量", "/api/ingest/batch/plan",
                              {"paths": PATHS, **INGEST_OPTIONS}, "只读取资料元信息和入库设置。", "estimate_ingest"),
    "ingest_books": action("按章节入库教材或考试资料", "/api/ingest/textbook",
                           {"paths": PATHS, "force": FLAG, "with_figures": FLAG},
                           "使用现有教材入库管线处理选定的本机资料。", "books"),
    "cancel_ingest": action("停止批量入库", "/api/ingest/batch/cancel", {"batch_id": TEXT}, "会停止尚未开始的资料处理。"),
    "retry_ingest": action("重试批量入库中的失败文件", "/api/ingest/batch/retry", {"batch_id": TEXT, "workers": WORKERS}, MODEL),
    "convert_office": action("转换旧版 Office 文件", "/api/ingest/convert-office",
                             {"files": PATHS}, "转换选中资料，保留原件。"),
    "import_path": action("从本机路径导入资料", "/api/import",
                          {"src": TEXT, "sub": TEXT, "recursive": FLAG, "dry_run": FLAG},
                          "从本轮用户指定的本机文件或文件夹导入资料。"),
    "summarize_courseware": action("批量整理课件知识点", "/api/kp-build/batch",
                                   {"doc_ids": IDS}, MODEL, "courseware"),
    "redo_courseware": action("重做课件知识点整理（强制重跑）", "/api/kp-build/batch",
                              {"doc_ids": IDS}, "会先备份旧产物，再重新生成知识点。" + MODEL, "courseware"),
    "cancel_courseware": action("停止批量整理课件知识点", "/api/kp-build/batch/cancel", {},
                                "会停止尚未开始的课件整理。"),
    "clear_courseware_summary": action("清除课件整理产物", "/api/kp-build/clear", {"doc_ids": IDS},
                                         "会永久删除所选课件的知识点产物和备份，原资料留在库中。", "select_documents"),
    "start_preview": action("预习教材章节（可重新生成）", "/api/preview/start", {**CH, "force": FLAG}, MODEL, "preview"),
    "summarize_chapter": action("整理教材章节知识点（可重新生成）", "/api/textbook-kp/start", {**CH, "force": FLAG}, MODEL, "textbook"),
    "batch_textbook": action("批量处理教材章节", "/api/textbook-batch/start",
                             {**DOC, "chapters": IDS, "mode": choices("preview", "textbook")}, MODEL, "batch_textbook"),
    "bind_chapter": action("绑定课件与教材章节", "/api/deck-chapter", {**CH, "book_id": ID}),
    "extract_questions": action("批量摘取题目与答案", "/api/question-bank/start", {"doc_ids": IDS}, MODEL),
    "assign_question": action("调整题目所属章节", "/api/question-bank/assign", {"id": ID, "chapter": TEXT}),
    "generate_exam_tags": action("生成题目考点", "/api/question-bank/tags/start",
                                {"id": ID, "chapter": TEXT}, MODEL, "tags"),
    "pause_exam_tags": action("暂停考点生成", "/api/question-bank/tags/pause", {"job_id": ID},
                              "本次任务将暂停，已完成结果会保留。"),
    "resume_exam_tags": action("继续考点生成", "/api/question-bank/tags/resume", {"job_id": ID}, MODEL),
    "edit_exam_tag": action("修改并锁定题目考点", "/api/question-bank/tags/edit", {"id": ID, "tag": {**TEXT, "maxLength": 10}}),
    "clear_bank": action("清除题库数据", "/api/question-bank/clear", {"scope": choices("questions", "exam_tags")},
                         "永久清除当前学科所选的数据。清除摘题会同时清除相应答案、考点及缓存。", "clear"),
    "enroll_review": action("加入课件复习计划", "/api/deck-enroll", DOC),
    "mark_review": action("更新课件复习状态", "/api/deck-mark",
                          {"plan_id": ID, "round": ID, "state": choices("done", "skip")}),
    "record_textbook_review": action("记录教材知识点的用户自评", "/api/textbook-kp/review",
                                     {**CH, "point_id": TEXT, "remembered": FLAG}),
    "record_point_review": action("记录用户给出的知识点复习评分", "/api/review",
                                  {"kp_id": ID, "grade": {**NUMBER, "maximum": 5}}),
    "save_note": action("保存课件笔记", "/api/note/deck", {**DOC, "body": BODY, "title": TEXT}),
    "edit_note": action("修改已有笔记正文", "/api/note/update", {"file": TEXT, "body": BODY},
                        "保存新正文，保留笔记关联和元数据。", "edit_note"),
    "delete_notes": action("删除所选笔记", "/api/notes/delete", {"files": PATHS},
                           "会永久移除选中的笔记。", "notes"),
    "delete_mistakes": action("移除所选错题记录", "/api/mistake/delete", {"ids": IDS},
                              "会移除所选错题记录。"),
    "rename_document": action("修改资料标题", "/api/doc/rename", {**DOC, "title": TEXT}),
    "rename_outline": action("修改课件知识导图标题", "/api/artifact/rename", {**DOC, "name": TEXT},
                             "备份旧产物后修改导图标题，保留现有知识点。", "dry_run"),
    "rename_raw": action("修改资料原文件名", "/api/rename/raw", {"rel": TEXT, "new_name": TEXT},
                         "在当前学科资料目录中改名，保留文件格式和已有索引。", "dry_run"),
    "delete_raw": action("删除本机资料原文件", "/api/raw/delete-batch", {"paths": PATHS},
                         "会永久删除原文件。已入库的文件同时移除索引和相关产物。", "delete_raw"),
    "remove_document": action("移除已入库资料", "/api/docs/delete", {"doc_ids": IDS},
                                "移除选定资料的索引、切块和关联产物。保留本机原文件。", "remove"),
    "add_term": action("新增课件名词", "/api/terms/manage", {**DOC, "term": TEXT, "en": TEXT, "definition": BODY},
                       "保存名词释义，并同步到课件绑定的教材章节。"),
    "edit_term": action("修改课件名词", "/api/terms/manage", {**DOC, "index": NUMBER, "expected_term": TEXT,
                       "term": TEXT, "en": TEXT, "definition": BODY}, "更新名词释义和关联位置的显示。"),
    "delete_term": action("删除课件名词", "/api/terms/manage", {**DOC, "index": NUMBER, "expected_term": TEXT},
                          "永久移除所选名词及其关联位置的显示。"),
    "filter_terms": action("按关联度筛选教材名词", "/api/terms/filter-textbook",
                           {**DOC, "threshold": {"type": "number", "minimum": 0, "maximum": 1}}),
    "export_share": action("导出资料及子文件分享包", "/api/share/export", DOC,
                           "在本机分享目录创建包含原文件及派生内容的分享包。", "export"),
    "import_share": action("导入本机分享包", "/api/share/import", {"name": TEXT},
                           "导入当前学科，遇到重复内容会跳过。", "import"),
    "create_subject": action("新建并进入学科", "/api/subjects/create", {"name": TEXT}, "会创建新学科并切换到新学科。"),
    "switch_subject": action("切换学科", "/api/subjects/switch", {"slug": TEXT}, "会切换整个看板的当前学科。"),
    "rename_subject": action("修改学科名称", "/api/subjects/rename", {"slug": TEXT, "name": TEXT},
                             "修改学科的显示名称，保留学科目录及资料。"),
    "analyze_knowledge_link": action("用 AI 分析两项知识点的关联", "/api/knowledge-links/analyze",
                                    {**DOC, "kp_id": TEXT, "target_doc_id": ID, "target_kp_id": TEXT,
                                     "via_kp_id": TEXT}, "根据两侧原始出处分析，预计调用模型一次。", "knowledge_link"),
    "learning_preferences": action("更新学习联动设置", "/api/settings",
                                   {"auto_summarize_courseware": FLAG, "auto_summarize_textbook": FLAG},
                                   "应用到后续入库或预习任务。"),
}

PAGES = {
    "timetable": "打开总览课程表",
    "timetable_import": "打开教务课表导入",
    "overview": "打开总览", "materials": "打开资料中心", "upload": "打开资料上传或教材入库",
    "share": "打开分享包导入与导出", "data_delete": "打开资料删除与清理",
    "bank": "打开题库", "bank_clear": "打开题库数据清理", "kps": "打开知识点",
    "term_import": "打开名词解释导入", "term_edit": "打开名词解释编辑",
    "knowledge_links": "打开知识点关联分析", "preview": "打开教材预习",
    "review": "打开复习和自测", "assistant": "打开问答", "notes": "打开笔记",
    "mistakes": "打开错题", "settings": "打开设置", "guide": "开始新手指引",
}

CATALOG = [
    {"title": "查询", "items": ["资料与出处", "知识点和名词", "预习结果", "题库和考点", "复习、笔记和错题", "任务进度"]},
    {"title": "确认后执行", "items": ["资料入库与重试", "教材预习", "知识点整理与重做", "知识点关联分析",
                                     "摘题与生成考点", "章节归属", "资料和笔记管理", "分享包", "复习记录", "学科管理"]},
    {"title": "打开对应功能", "items": ["文件上传", "外部名词导入", "模型密钥设置"]},
]

_SECRET = re.compile(r"(?i)(?:sk-[A-Za-z0-9_-]{12,}|bearer [A-Za-z0-9._-]{12,})")
_PRIVATE_KEYS = {"api_key", "key_preview", "apiKey", "base_url", "raw_dir", "notes_dir", "token",
                 "log_dir", "db_path", "pending_dump", "paths", "root", "env", "credentials",
                 "dir", "prompt_path", "api_key_masked", "cmd", "path", "db", "zip", "abs"}


def redact(value):
    return _SECRET.sub("[已隐藏凭据]", value)


def safe_result(value, depth=0, *, full=False):
    if not full and depth > 9:
        return None
    if isinstance(value, dict):
        items = value.items() if full else list(value.items())[:80]
        return {str(key): safe_result(item, depth+1, full=full) for key, item in items
                if key not in _PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [safe_result(item, depth+1, full=full) for item in (value if full else value[:60])]
    if isinstance(value, str):
        return redact(value if full else value[:4200])
    return value


def compact(value):
    """Keep a valid JSON result even when the view returned a large collection."""
    data = safe_result(value)
    while len(json.dumps(data, ensure_ascii=False, default=str)) > 24_000:
        def reduce(item):
            if isinstance(item, dict):
                return {k: reduce(v) for k, v in list(item.items())[:max(1, len(item)//2)]}
            if isinstance(item, list):
                return [reduce(v) for v in item[:max(1, len(item)//2)]]
            return item[:max(1, len(item)//2)] if isinstance(item, str) else item
        data = reduce(data)
    return data


def _valid(value, schema):
    if "enum" in schema:
        return value in schema["enum"]
    kind = schema["type"]
    if kind == "boolean":
        return isinstance(value, bool)
    if kind in ("integer", "number"):
        good = type(value) is int or (kind == "number" and type(value) is float)
        return good and schema.get("minimum", float("-inf")) <= value <= schema.get("maximum", float("inf"))
    if kind == "string":
        return isinstance(value, str) and schema["minLength"] <= len(value.strip()) <= schema["maxLength"]
    if kind == "array":
        return (isinstance(value, list) and schema["minItems"] <= len(value) <= schema["maxItems"]
                and all(_valid(v, schema["items"]) for v in value) and len(set(value)) == len(value))
    return False


OPTIONAL = {
    "read_conversation_message": {"offset"},
    "read_tool_output": {"offset"},
    "timetable_cli_inspect": {"school", "url"},
    "timetable_cli_run": {"term", "term_start", "school", "adapter", "base_url", "url", "format"},
    "timetable": {"weekday", "after_id", "term", "week"},
    "chapter_glossary": {"chapter"},
    "add_lesson": set(LESSON_FIELDS) - {"title", "weekday"},
    "edit_lesson": set(LESSON_FIELDS),
    "ingest_courseware": set(INGEST_OPTIONS), "ingest_pending": {"no_ocr", "no_figures", "workers"},
    "estimate_ingest": set(INGEST_OPTIONS),
    "ingest_books": {"force", "with_figures"}, "cancel_ingest": {"batch_id"}, "retry_ingest": {"workers"},
    "import_path": {"recursive", "dry_run"}, "ingest_progress": {"batch"},
    "courseware_options": {"doc_id", "q"},
    "outline": {"doc_id"}, "terms": {"doc_id"}, "search": {"k"},
    "questions": {"chapter", "offset", "source_id", "question_type"},
    "exam_tag_progress": {"id"}, "review_queue": {"limit"}, "save_note": {"title"},
    "generate_exam_tags": {"id", "chapter"},
    "add_term": {"en"}, "edit_term": {"en"},
    "start_preview": {"force"}, "summarize_chapter": {"force"},
    "analyze_knowledge_link": {"via_kp_id"},
    "learning_preferences": {"auto_summarize_courseware", "auto_summarize_textbook"},
}


def validate(name, cap, args):
    invalid = set(args) - set(cap.fields)
    missing = set(cap.fields) - OPTIONAL.get(name, set()) - set(args)
    if invalid or missing:
        raise ValueError("参数无效。缺少：" + ", ".join(sorted(missing)) + "；未知：" + ", ".join(sorted(invalid)))
    for key, value in args.items():
        if not _valid(value, cap.fields[key]):
            raise ValueError("参数格式无效：" + key)
    if name == "generate_exam_tags" and len(args) != 1:
        raise ValueError("仅选择一个题目 ID 或一个章节标识。")
    if name == "learning_preferences" and not args:
        raise ValueError("请选择要调整的学习联动开关。")
    if name == "edit_lesson" and not args.keys() & LESSON_FIELDS.keys():
        raise ValueError("请填写要修改的课程字段。")
    return args.copy()


def qroute(route, params):
    return route + ("?" + urlencode(params) if params else "")


def tools(*, direct=False):
    result = []
    for kind, table in (("read", READ), ("execute" if direct else "propose", WRITE)):
        for name, cap in table.items():
            if kind == "propose" and name in DIRECT_INGEST:
                continue
            result.append({"name": kind + "_" + name, "description": cap.title + (
                "。只创建待确认操作，不立即执行。" if kind == "propose" else
                "。立即执行本轮用户已明确要求的操作，返回执行结果。" if kind == "execute" else "。"),
                "inputSchema": {"type": "object", "properties": cap.fields,
                    "required": sorted(set(cap.fields) - OPTIONAL.get(name, set())), "additionalProperties": False}})
    extra = {**CONSOLE_TEXT, **TIMETABLE_CLI} if direct else CONSOLE_TEXT
    for name, cap in extra.items():
        result.append({"name": name, "description": cap.title,
            "inputSchema": {"type": "object", "properties": cap.fields,
                "required": sorted(set(cap.fields) - OPTIONAL.get(name, set())), "additionalProperties": False}})
    result.append({"name": "open_page", "description": "打开用户需要操作的看板功能，返回可点的入口。"
                   + "；".join(k + "=" + v for k, v in PAGES.items()),
                   "inputSchema": {"type": "object", "properties": {"target": choices(*PAGES)},
                                   "required": ["target"], "additionalProperties": False}})
    result.append({"name": "open_document", "description": "为指定资料提供可点击的详情入口。先查资料编号。",
                   "inputSchema": {"type": "object", "properties": {"id": ID},
                                   "required": ["id"], "additionalProperties": False}})
    return result
