"""Question-level exam tags, chapter outlines and resumable generation."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import Counter

from . import question_bank

TAG_VERSION = "question-exam-tag-v5"
ANSWER_VERSION = "question-exam-answer-v1"
ANSWER_BATCH = 4
_GENERIC = {"其他", "综合", "综合题", "基础", "基础题", "常见题型", "综合应用", "基础知识", "待人工确认"}
_LOCAL_RULE = "local-source-rule"
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS question_exam_tag (
        question_id TEXT PRIMARY KEY REFERENCES question_bank_items(id) ON DELETE CASCADE,
        tag TEXT NOT NULL, status TEXT NOT NULL, confidence REAL, source TEXT NOT NULL,
        locked INTEGER NOT NULL DEFAULT 0, model TEXT NOT NULL, prompt_version TEXT NOT NULL,
        input_hash TEXT NOT NULL, chapter_key TEXT, updated_at REAL NOT NULL, failure_reason TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS question_exam_reference_answer (
        question_id TEXT PRIMARY KEY REFERENCES question_bank_items(id) ON DELETE CASCADE,
        answer TEXT NOT NULL, input_hash TEXT NOT NULL, model TEXT NOT NULL,
        prompt_version TEXT NOT NULL, confidence REAL NOT NULL, updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS question_exam_tag_diagnostic (
        question_id TEXT PRIMARY KEY REFERENCES question_bank_items(id) ON DELETE CASCADE,
        input_hash TEXT NOT NULL, model_label TEXT NOT NULL, suggested_tag TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS question_exam_tag_outline (
        chapter_key TEXT PRIMARY KEY, revision TEXT NOT NULL, model TEXT NOT NULL,
        prompt_version TEXT NOT NULL, labels TEXT NOT NULL, updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS question_exam_tag_cache (
        cache_key TEXT PRIMARY KEY, question_id TEXT NOT NULL REFERENCES question_bank_items(id) ON DELETE CASCADE,
        tag TEXT NOT NULL, confidence REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS question_exam_tag_job (
        id TEXT PRIMARY KEY, chapter TEXT NOT NULL, chapter_name TEXT NOT NULL, subject TEXT NOT NULL,
        state TEXT NOT NULL, single INTEGER NOT NULL, force INTEGER NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        request_count INTEGER NOT NULL DEFAULT 0, request_seconds REAL NOT NULL DEFAULT 0,
        outline_labels TEXT, outline_revision TEXT, outline_inflight INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS question_exam_tag_job_active
        ON question_exam_tag_job((1)) WHERE state IN ('running','pausing')""",
    """CREATE TABLE IF NOT EXISTS question_exam_tag_job_item (
        job_id TEXT NOT NULL REFERENCES question_exam_tag_job(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL, question_id TEXT NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(job_id, question_id)
    )""",
)


def ready(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_exam_tag'").fetchone() is not None


def _init(conn):
    for ddl in _SCHEMA:
        conn.execute(ddl)


def validate(tag):
    value = unicodedata.normalize("NFKC", tag).strip() if isinstance(tag, str) else ""
    if (not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]{4,10}", value)
            or not re.search(r"[\u3400-\u9fff]", value) or value in _GENERIC
            or re.match(r"^(本题|此题|考察|考查|请|试答|题目|第[零〇一二三四五六七八九十\d]+题)", value)):
        raise ValueError("请输入 4–10 个字符的考法短语，包含中文且不带题号或标点")
    return value


def _chapter_title(item):
    title = re.sub(r"^第\s*[0-9零〇一二三四五六七八九十]+\s*章\s*", "", str(item.get("chapter_name") or ""))
    return unicodedata.normalize("NFKC", title).strip()


def _signature(item):
    base = [item.get(k) for k in ("stem", "options", "answer", "analysis", "type", "incomplete")]
    if item.get("fidelity"):
        base += [item.get(k) for k in ("fidelity","pieces","option_pieces","answer_pieces")]
    return question_bank._signature(base)


def _all_tags(conn, ids):
    if not ids or not ready(conn):
        return {}
    return {row["question_id"]: dict(row) for row in conn.execute(
        "SELECT * FROM question_exam_tag WHERE question_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))}


def _by_question(conn, table, ids):
    if not ids or not conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
        return {}
    return {row["question_id"]: dict(row) for row in conn.execute(
        f"SELECT * FROM {table} WHERE question_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}


def reference_answers(conn, ids):
    return _by_question(conn, "question_exam_reference_answer", ids)


def has_source_answer(item):
    return bool(str(item.get("answer") or "").strip() or item.get("answer_pieces")
                or item.get("answer_visuals") or item.get("coach_answer_figures"))


def visible_reference(row, item):
    if row and not has_source_answer(item) and row["input_hash"] == _signature(item):
        return {key: row[key] for key in ("answer", "model", "prompt_version", "confidence", "updated_at")}
    return None


def import_reference(conn, ident, item, incoming):
    if has_source_answer(item) or not isinstance(incoming, dict):
        return False
    answer = incoming.get("answer")
    confidence = _confidence(incoming.get("confidence"))
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 700 or confidence is None:
        return False
    _init(conn)
    return conn.execute("INSERT INTO question_exam_reference_answer VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(question_id) DO UPDATE SET answer=excluded.answer,input_hash=excluded.input_hash,"
                        "model=excluded.model,prompt_version=excluded.prompt_version,confidence=excluded.confidence,"
                        "updated_at=excluded.updated_at WHERE question_exam_reference_answer.input_hash<>excluded.input_hash",
                        (ident, answer.strip(), _signature(item), str(incoming.get("model") or "")[:96],
                         str(incoming.get("prompt_version") or ANSWER_VERSION)[:80], confidence, time.time())).rowcount > 0


def _matches(row, item):
    return (row["locked"] or not _rule_output(row) and row["input_hash"] == _signature(item)
            and (row["chapter_key"] is None or row["chapter_key"] == item["chapter"]))


def _rule_output(row):
    return row.get("model") == _LOCAL_RULE and row.get("source") == "auto"


def decorate(conn, items):
    ids = [item["id"] for item in items]
    rows = _all_tags(conn, ids)
    references = reference_answers(conn, ids)
    diagnostics = _by_question(conn, "question_exam_tag_diagnostic", ids)
    for item in items:
        row = rows.get(item["id"])
        view = {"status": "pending", "tag": "", "locked": False}
        if row and _matches(row, item):
            view.update({key: row[key] for key in ("status", "tag", "locked", "source", "failure_reason", "updated_at")})
        elif row and _rule_output(row):
            view["failure_reason"] = "旧版暂定标签，等待模型重新生成"
        elif row and row["status"] == "done":
            view["failure_reason"] = "题目或章节已更新"
        diagnostic = diagnostics.get(item["id"])
        if view["status"] == "failed" and diagnostic and diagnostic["input_hash"] == _signature(item):
            view.update(model_label=diagnostic["model_label"], suggested_tag=diagnostic["suggested_tag"])
        item["exam_tag"] = view
        item["exam_reference_answer"] = visible_reference(references.get(item["id"]), item)


def distribution(items, by_chapter=False):
    counts = Counter()
    failed = 0
    for item in items:
        tag = item["exam_tag"]
        if tag["status"] == "done":
            counts[tag["tag"]] += 1
        elif tag["status"] == "failed":
            failed += 1
    result = {"total": len(items), "labels": [{"tag": tag, "count": n} for tag, n in
                                            sorted(counts.items(), key=lambda x: (-x[1], x[0]))],
              "failed": failed, "pending": len(items) - sum(counts.values()) - failed}
    if by_chapter:
        groups = {}
        for item in items:
            if item["chapter"]:
                groups.setdefault(item["chapter"], []).append(item)
        result["chapters"] = [{"name": group[0]["chapter_name"], **distribution(group)} for group in groups.values()]
    return result



def _store(conn, item, tag, status, *, model="", confidence=None, manual=False, locked=False, reason="",
           imported=False, updated_at=None, version=TAG_VERSION):
    # A manual edit may finish while a model call is in flight.
    condition = "" if manual and not imported else " WHERE question_exam_tag.locked=0"
    cursor = conn.execute(
        "INSERT INTO question_exam_tag VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(question_id) DO UPDATE SET tag=excluded.tag,status=excluded.status,"
        "confidence=excluded.confidence,source=excluded.source,locked=excluded.locked,model=excluded.model,"
        "prompt_version=excluded.prompt_version,input_hash=excluded.input_hash,chapter_key=excluded.chapter_key,"
        "updated_at=excluded.updated_at,failure_reason=excluded.failure_reason" + condition,
        (item["id"], tag, status, confidence, "manual" if manual else "auto", int(locked), model, version,
         _signature(item), item["chapter"] or (None if imported else ""), updated_at or time.time(), reason))
    return cursor.rowcount > 0


def edit(conn, payload):
    ident = payload.get("id")
    if not isinstance(ident, str) or not ident:
        raise ValueError("题目标识无效")
    item = _items(conn, ident=ident)[0]
    tag = validate(payload.get("tag"))
    if tag == _chapter_title(item):
        raise ValueError("请填写比章节名更具体的考法")
    locked = payload.get("locked", True)
    if type(locked) is not bool:
        raise ValueError("锁定状态无效")
    with conn:
        _init(conn)
        _store(conn, item, tag, "done", manual=True, locked=locked)
        conn.execute("DELETE FROM question_exam_tag_diagnostic WHERE question_id=?", (item["id"],))
    return {"ok": True, "tag": tag, "locked": locked}


def export_tag(row, item, chapter):
    if not row or row["status"] != "done" or (
            not row["locked"] and (_rule_output(row) or row["input_hash"] != _signature(item)
            or chapter and row["chapter_key"] not in (chapter, None))):
        return None
    return {key: row[key] for key in ("tag", "source", "locked", "model", "confidence", "prompt_version", "updated_at")}


def import_tag(conn, ident, item, chapter, incoming, action):
    if not isinstance(incoming, dict) or _rule_output(incoming):
        return False
    try:
        tag = validate(incoming.get("tag"))
    except ValueError:
        return False
    _init(conn)
    existing = _all_tags(conn, [ident]).get(ident)
    if existing and (existing["locked"] or action == "merge" and existing["status"] == "done" and not _rule_output(existing)):
        return False
    manual = incoming.get("source") == "manual"
    return _store(conn, {**item, "id": ident, "chapter": chapter}, tag, "done", manual=manual,
                  locked=manual and incoming.get("locked") in (1, True), imported=True,
                  model=str(incoming.get("model") or "")[:96], confidence=_confidence(incoming.get("confidence")),
                  version=str(incoming.get("prompt_version") or TAG_VERSION)[:80])


def _items(conn, chapter=None, ident=None):
    if ident is not None and (not isinstance(ident, str) or not ident):
        raise ValueError("题目标识无效")
    rows = question_bank.exam_items(conn, chapter, ident)
    if ident is not None and not rows:
        raise ValueError("题目已变更，请刷新")
    return rows


def _confidence(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else None


def _invalid(item):
    if item.get("fidelity"):
        flags = set(item.get("fidelity_flags") or ())
        if item.get("fidelity_status") == "insufficient" or "insufficient_stem" in flags:
            return "缺少可识别的题干或公式"
        if "source_text_unavailable" in flags:
            return "题干、选项或答案缺少可核对的文字"
        if "referenced_image_not_located" in flags:
            return "缺少题目引用的原图"
        if flags & {"option_sequence_unverified", "option_content_missing", "answer_option_not_found"}:
            return "选择题的选项或答案编号不完整"
        if any(part.get("type") in {"formula_crop", "text_crop", "image_crop"} or
               part.get("type") == "table_crop" and not part.get("grid_candidate")
               for part in _prompt_pieces(item)):
            return "题干或选项有只保留原图的内容，文字模型无法可靠读取"
        return ""
    stem = str(item.get("stem") or "")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>|\[图片\]", "", stem)
    if len(re.findall(r"[\w]", text)) < 4:
        return "缺少可识别的题干文字"
    if not has_source_answer(item):
        if re.search(r"如[下上]?图所示|根据[下上]?图|[参详]见[下上]?图|如表所示|[参详]见[下上]?表", text):
            return "缺少作答所需的图表"
        if item.get("incomplete"):
            return "题干、公式或选项不完整"
        if item.get("type") in {"single", "multiple", "choice"} and len(item.get("options") or []) < 2:
            return "缺少作答所需的选项"
    return ""


def _prompt_pieces(item):
    yield from item.get("pieces") or ()
    for parts in (item.get("option_pieces") or {}).values():
        yield from parts


def _material(item):
    material = {"id": item["id"], "type": item.get("type", ""), "stem": str(item.get("stem") or "")[:3500],
                "options": (item.get("options") or [])[:20], "answer": str(item.get("answer") or "")[:2600],
                "ai_reference_answer": str(item.get("_ai_answer") or "")[:1000],
                "analysis": str(item.get("analysis") or "")[:1600]}
    tables = []
    for part in _prompt_pieces(item):
        if part.get("type") != "table_crop" or not part.get("grid_candidate"):
            continue
        cells = part["grid_candidate"]
        if len(tables) == 3 or len(cells) > 24 or any(len(row) > 12 for row in cells):
            continue
        tables.append([[str(cell.get("text") or "")[:160] if cell else None for cell in row] for row in cells])
    if tables:
        material["source_tables"] = tables
    return material
