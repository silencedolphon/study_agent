"""Question-level exam tags, chapter outlines and resumable generation."""
from __future__ import annotations

import json
import math
import re
import threading
import time
import unicodedata
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from . import agent_bridge, chat, db, question_bank, question_bank_repair
from .pipeline_runtime import context
from .pipeline_runtime.state import RemoteUnknownError

TAG_VERSION = "question-exam-tag-v5"
ANSWER_VERSION = "question-exam-answer-v1"
OUTLINE_VERSION = "question-exam-outline-v1"
WORKERS = 3
BATCH = 8
ANSWER_BATCH = 4
UNKNOWN = "待人工确认"
SCHOOL_LEVEL = "大学专业课"
_PROMPTS = Path(__file__).with_name("prompts")
_GENERIC = {"其他", "综合", "综合题", "基础", "基础题", "常见题型", "综合应用", "基础知识", "待人工确认"}
_IN_PROGRESS = ("running", "pausing")
_LEGACY_PROPOSAL = "模型建议新标签，待人工确认"
_LOCK = threading.RLock()
_ACTIVE = {}
_LOCAL_RULE = "local-source-rule"
_FRAGMENT = re.compile(
    r"^(?:以下|下列|关于|什么是|给成年|给某|口服某|在某|某患者|某单室|理论上讲|以时间为横坐标|除缓释)"
    r"|(?:的描述|的叙述|是指|主要包括|效应包括|应为|表示为|可求出|的是|才开始消除)$")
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


def visible_reference(row, item):
    if row and not item.get("answer") and row["input_hash"] == _signature(item):
        return {key: row[key] for key in ("answer", "model", "prompt_version", "confidence", "updated_at")}
    return None


def import_reference(conn, ident, item, incoming):
    if item.get("answer") or not isinstance(incoming, dict):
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
    pending = {}
    if rows or ready(conn):
        current = _job(conn)
        if current and current["state"] in (*_IN_PROGRESS, "paused"):
            pending = {r["question_id"]: ("generating" if current["single"] and current["state"] in _IN_PROGRESS else r["state"])
                       for r in conn.execute(
                "SELECT question_id,state FROM question_exam_tag_job_item WHERE job_id=? AND state IN ('pending','generating')",
                (current["id"],))}
    for item in items:
        row = rows.get(item["id"])
        view = {"status": "pending", "tag": "", "locked": False}
        if row and _matches(row, item):
            view.update({key: row[key] for key in ("status", "tag", "locked", "source", "failure_reason", "updated_at")})
        elif row and _rule_output(row):
            view["failure_reason"] = "旧版暂定标签，等待模型重新生成"
        elif row and row["status"] == "done":
            view["failure_reason"] = "题目或章节已更新"
        if not view["locked"] and item["id"] in pending:
            view["status"] = pending[item["id"]]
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
    if not item.get("answer"):
        if re.search(r"如[下上]?图所示|根据[下上]?图|[参详]见[下上]?图|如表所示|[参详]见[下上]?表", text):
            return "缺少作答所需的图表"
        if item.get("incomplete"):
            return "题干、公式或选项不完整"
        if item.get("type") in {"single", "multiple", "choice"} and len(item.get("options") or []) < 2:
            return "缺少作答所需的选项"
    return ""


def _targets(conn, chapter, ident, force):
    if ident is None and (not isinstance(chapter, str) or not chapter):
        raise ValueError("请选择明确的章节；待归章题目可以单题生成")
    items = _items(conn, chapter, ident)
    stored = _all_tags(conn, [item["id"] for item in items])
    selected = []
    for item in items:
        prev = stored.get(item["id"])
        if prev and (prev["locked"] or not force and _matches(prev, item) and
                     (prev["status"] == "done" or str(prev["failure_reason"]).startswith("模型结果未知"))):
            continue
        selected.append(item)
    return items, selected


def estimate(conn, payload):
    chapter, ident = payload.get("chapter"), payload.get("id")
    force = ident is not None and payload.get("force") is True
    items, selected = _targets(conn, chapter, ident, force)
    if not any(not item.get("fidelity") and not item.get("answer") for item in selected):
        return _estimate_items(conn, items, selected)
    # Preview the same local reconciliation that start() uses without committing changes.
    conn.execute("SAVEPOINT exam_estimate")
    try:
        question_bank_repair.repair_selection(conn, chapter, ident)
        return _estimate_items(conn, *_targets(conn, chapter, ident, force))
    finally:
        conn.execute("ROLLBACK TO exam_estimate")
        conn.execute("RELEASE exam_estimate")


def _estimate_items(conn, items, selected):
    valid = [item for item in selected if not _invalid(item)]
    eligible = len(valid)
    chapter = items[0]["chapter"] if items else ""
    outline = _outline(conn, chapter)
    references = reference_answers(conn, [item["id"] for item in valid])
    to_solve = sum(not item.get("answer") and not visible_reference(references.get(item["id"]), item) for item in valid)
    solve_calls = math.ceil(to_solve / ANSWER_BATCH)
    calls = math.ceil(len(valid) / BATCH) + int(bool(valid and chapter and not outline)) + solve_calls
    history = conn.execute("""SELECT SUM(request_count),SUM(request_seconds) FROM question_exam_tag_job
                             WHERE request_count>0""").fetchone() if ready(conn) else (0, 0)
    eta = round((history[1] / history[0]) * (math.ceil(len(valid) / BATCH / WORKERS) + int(bool(valid and chapter and not outline)) + solve_calls)) if history[0] else None
    return {"total": len(items), "eligible": eligible,
            "precheck_failed": len(selected) - eligible,
             "skipped": len(items) - len(selected), "calls": calls, "estimated_seconds": eta,
            "reference_answers": to_solve, "reference_calls": solve_calls}


def _job(conn, job_id=None):
    if not ready(conn):
        return None
    if job_id:
        return conn.execute("SELECT * FROM question_exam_tag_job WHERE id=?", (job_id,)).fetchone()
    return conn.execute("SELECT * FROM question_exam_tag_job ORDER BY "
                        "(state IN ('running','pausing')) DESC,(state = 'paused') DESC,created_at DESC LIMIT 1").fetchone()


def running():
    with _LOCK:
        return bool(_ACTIVE)


def status(conn, job_id=None):
    row = _job(conn, job_id)
    if row is None:
        return {"state": "idle"}
    with _LOCK:
        phase = _ACTIVE.get(row["id"], "")
    counts = Counter({r["state"]: r["n"] for r in conn.execute(
        "SELECT state,COUNT(*) n FROM question_exam_tag_job_item WHERE job_id=? GROUP BY state", (row["id"],))})
    state = "paused" if not phase and row["state"] in _IN_PROGRESS else row["state"]
    reasons = [{"reason": x["reason"], "count": x["n"]} for x in conn.execute(
        "SELECT reason,COUNT(*) n FROM question_exam_tag_job_item WHERE job_id=? AND state='failed' "
        "GROUP BY reason ORDER BY n DESC", (row["id"],))]
    return {"id": row["id"], "state": state, "chapter": row["chapter"], "chapter_name": row["chapter_name"],
            "single": bool(row["single"]), "total": sum(counts.values()), "success": counts["done"],
            "failed": counts["failed"], "skipped": counts["skipped"], "remaining": counts["pending"] + counts["generating"],
            "requests": row["request_count"], "phase": phase, "reasons": reasons}


def _set_phase(job_id, phase):
    with _LOCK:
        if job_id in _ACTIVE:
            _ACTIVE[job_id] = phase


def _recover(conn):
    for row in conn.execute("SELECT id FROM question_exam_tag_job WHERE state IN ('running','pausing')").fetchall():
        if row["id"] in _ACTIVE:
            continue
        in_flight = [r[0] for r in conn.execute(
            "SELECT question_id FROM question_exam_tag_job_item WHERE job_id=? AND state='generating'", (row["id"],))]
        for ident in in_flight:
            items = question_bank.exam_items(conn, None, ident)
            if items:
                _store(conn, items[0], UNKNOWN, "failed", reason="模型结果未知，请手动重试")
            _finish_item(conn, row["id"], ident, "failed", "模型结果未知，请手动重试")
        remaining = conn.execute("SELECT 1 FROM question_exam_tag_job_item WHERE job_id=? AND state='pending'",
                                 (row["id"],)).fetchone()
        conn.execute("UPDATE question_exam_tag_job SET state=?,updated_at=? WHERE id=?",
                     ("paused" if remaining else "done", time.time(), row["id"]))


def _ctx(subject):
    return replace(context.make_context("courseware_kp", subject=subject), pipeline="question_exam_tag",
                   thinking=True, reasoning_effort="max", max_tokens=0, prompt_version=TAG_VERSION)


def start(conn, subject, payload):
    if payload.get("confirmed") is not True:
        raise ValueError("请确认模型调用")
    ident, chapter = payload.get("id"), payload.get("chapter")
    force = ident is not None and payload.get("force") is True
    ctx = _ctx(subject)
    job_id = uuid.uuid4().hex
    with _LOCK:
        if _ACTIVE:
            raise ValueError("已有考点任务在运行")
        with conn:
            _init(conn)
            _recover(conn)
            items, selected = _targets(conn, chapter, ident, force)
            if any(not item.get("fidelity") and not item.get("answer") for item in selected):
                question_bank_repair.repair_selection(conn, chapter, ident)
                items, selected = _targets(conn, chapter, ident, force)
            if not selected:
                raise ValueError("当前没有需要自动生成的题目")
            chapter = items[0]["chapter"]
            conn.execute("INSERT INTO question_exam_tag_job(id,chapter,chapter_name,subject,state,single,force,created_at,updated_at)"
                         " VALUES(?,?,?,?,'running',?,?,?,?)",
                         (job_id, chapter, items[0]["chapter_name"], subject, int(ident is not None), int(force), time.time(), time.time()))
            queued = {item["id"] for item in selected}
            conn.executemany("INSERT INTO question_exam_tag_job_item(job_id,seq,question_id,state) VALUES(?,?,?,?)",
                             ((job_id, index, item["id"], "pending" if item["id"] in queued else "skipped")
                              for index, item in enumerate(items)))
        _launch(job_id, ctx)
    return status(conn, job_id)


def pause(conn, job_id):
    with conn:
        count = conn.execute("UPDATE question_exam_tag_job SET state='pausing',updated_at=? "
                             "WHERE id=? AND state='running'", (time.time(), job_id)).rowcount if ready(conn) else 0
    if not count:
        raise ValueError("该批次已经结束或已暂停")
    return status(conn, job_id)


def resume(conn, job_id, subject):
    ctx = _ctx(subject)
    with _LOCK:
        if _ACTIVE:
            raise ValueError("当前仍有考点任务在运行")
        with conn:
            if not ready(conn):
                raise ValueError("没有可继续的批次")
            _recover(conn)
            count = conn.execute("UPDATE question_exam_tag_job SET state='running',updated_at=? "
                                 "WHERE id=? AND subject=? AND state='paused'", (time.time(), job_id, subject)).rowcount
            if not count:
                raise ValueError("这个批次已结束，失败题可重新选择生成")
        _launch(job_id, ctx)
    return status(conn, job_id)


def _outline(conn, chapter):
    if not chapter or not ready(conn):
        return None
    row = conn.execute("SELECT * FROM question_exam_tag_outline WHERE chapter_key=? AND prompt_version=? AND model<>?",
                       (chapter, OUTLINE_VERSION, _LOCAL_RULE)).fetchone()
    return (json.loads(row["labels"]), row["revision"]) if row else None


def reference_materials(subject, chapter):
    """Extension point for user-selected syllabi, glossary lists and past exams."""
    return {}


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


def _provider_error(exc):
    message = str(exc)
    match = re.search(r"\bHTTP\s+(\d{3})\b", message, re.I)
    status = int(match[1]) if match else None
    if status == 400 and "json" in message.casefold():
        return "模型接口拒绝 JSON 模式参数（HTTP 400）"
    details = {
        400: "模型接口拒绝请求参数",
        401: "模型密钥认证失败",
        402: "模型账户余额不足",
        403: "当前模型或密钥无调用权限",
        429: "模型接口限流",
    }
    if status:
        return f"{details.get(status, '模型接口返回错误')}（HTTP {status}）"
    return "连接模型失败，请检查网络或代理"


def _ask(ctx, version, payload):
    started = time.monotonic()
    attempts = 0
    try:
        system = (_PROMPTS / f"{version}.txt").read_text(encoding="utf-8")
        if not re.search(r"\bjson\b", system, re.I):
            system += "\n\n请严格返回一个合法的 JSON 对象。"
        for attempt in range(3):
            attempts += 1
            try:
                with agent_bridge.pipeline_scope(ctx.pipeline):
                    response = chat.chat_once(
                        [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                        model=ctx.model, thinking=ctx.thinking, reasoning_effort=ctx.reasoning_effort,
                        temperature=0.1, response_format={"type": "json_object"}, run_context=ctx)
                if response.get("finish_reason") == "length":
                    return None, "模型输出达到上限", attempts, time.monotonic() - started
                value = json.loads(response.get("content") or "")
                if not isinstance(value, dict):
                    raise ValueError
                return value, "", attempts, time.monotonic() - started
            except chat.ChatError as exc:
                if "HTTP 429" not in str(exc) or attempt == 2:
                    return None, _provider_error(exc), attempts, time.monotonic() - started
                time.sleep(2 ** attempt)
    except RemoteUnknownError:
        return None, "模型结果未知，请手动重试", attempts, time.monotonic() - started
    except (OSError, ValueError, TypeError):
        return None, "模型未返回合规 JSON", attempts, time.monotonic() - started


def _meter(conn, job_id, attempts, elapsed):
    conn.execute("UPDATE question_exam_tag_job SET request_count=request_count+?,request_seconds=request_seconds+?,updated_at=? WHERE id=?",
                 (attempts, elapsed, time.time(), job_id))


def _labels(value):
    labels, known = [], set()
    for raw in value if isinstance(value, list) else []:
        try:
            label = validate(raw)
        except ValueError:
            continue
        if label.casefold() not in known and not _FRAGMENT.search(label):
            labels.append(label)
            known.add(label.casefold())
    return labels


def _extend_outline(conn, chapter, new_labels, model):
    prior = _outline(conn, chapter)
    labels = list(prior[0]) if prior else []
    present = {label.casefold() for label in labels}
    labels.extend(label for label in _labels(list(new_labels)) if label.casefold() not in present)
    if prior and labels == prior[0]:
        return prior
    revision = question_bank._signature([OUTLINE_VERSION, labels])
    conn.execute("INSERT OR REPLACE INTO question_exam_tag_outline VALUES(?,?,?,?,?,?)",
                 (chapter, revision, model, OUTLINE_VERSION, json.dumps(labels, ensure_ascii=False), time.time()))
    return labels, revision


def _make_outline(conn, job, ctx, chapter_items, profile):
    current = _outline(conn, job["chapter"])
    existing = _all_tags(conn, [item["id"] for item in chapter_items])
    by_id = {item["id"]: item for item in chapter_items}
    kept = _labels([row["tag"] for row in sorted(existing.values(), key=lambda row: -row["locked"])
                   if row["status"] == "done" and _matches(row, by_id[row["question_id"]])])
    if current:
        with conn:
            values, revision = _extend_outline(conn, job["chapter"], kept, ctx.model)
        return values, revision, ""
    if not job["chapter"]:
        return [], "", ""
    valid = [item for item in chapter_items if not _invalid(item)]
    # Take evenly spread, bounded examples including the last question.
    indexes = list(range(len(valid))) if len(valid) <= 24 else [i * (len(valid) - 1) // 23 for i in range(24)]
    examples = [{"stem": str(valid[i].get("stem") or "")[:350], "type": valid[i].get("type", ""),
                 "options": [str(opt)[:130] for opt in (valid[i].get("options") or [])[:8]],
                 "answer": str(valid[i].get("answer") or "")[:200],
                 "ai_reference_answer": str(valid[i].get("_ai_answer") or "")[:200]} for i in indexes]
    if job["outline_inflight"]:
        return [], "", "模型结果未知，请手动重试"
    with conn:
        conn.execute("UPDATE question_exam_tag_job SET outline_inflight=1 WHERE id=?", (job["id"],))
    data, reason, tries, elapsed = _ask(ctx, OUTLINE_VERSION, {**profile, "existing": kept[:20], "examples": examples})
    proposed = data.get("labels") if data else None
    chapter_title = _chapter_title({"chapter_name": job["chapter_name"]})
    values = [label for label in _labels(kept + (proposed if isinstance(proposed, list) else []))
              if label != chapter_title][:20]
    revision = ""
    with conn:
        _meter(conn, job["id"], tries, elapsed)
        conn.execute("UPDATE question_exam_tag_job SET outline_inflight=0 WHERE id=?", (job["id"],))
        if values:
            values, revision = _extend_outline(conn, job["chapter"], values, ctx.model)
    # Empty but valid outlines still allow models to propose an actual study tag for each question.
    return values, revision, "" if values or data is not None else reason


def _candidates(labels, item):
    text = f"{item.get('stem', '')}{item.get('answer', '')}"
    def rank(tag):
        return sum(2 for i in range(len(tag) - 1) if tag[i:i+2] in text) + sum(char in text for char in set(tag))
    return sorted(labels, key=rank, reverse=True)[:10]


def _unique_results(data):
    rows = data.get("items")
    output, duplicates = {}, set()
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            if row["id"] in output:
                duplicates.add(row["id"])
            output[row["id"]] = row
    return {key: value for key, value in output.items() if key not in duplicates}


def _model_batch(ctx, profile, entries, single, vocabulary):
    payload = {**profile, "mode": "single" if single else "batch", "labels": vocabulary,
               "questions": [{**_material(item), "recommended_ids": recommended} for item, recommended, _ in entries]}
    data, reason, tries, elapsed = _ask(ctx, TAG_VERSION, payload)
    if data is None:
        return {}, reason, tries, elapsed
    return ({entries[0][0]["id"]: data} if single else _unique_results(data)), "", tries, elapsed


def _prepare_references(conn, job, ctx, items, pending, profile):
    cached = reference_answers(conn, pending)
    for ident in pending:
        reference = visible_reference(cached.get(ident), items[ident])
        if reference:
            items[ident]["_ai_answer"] = reference["answer"]
    missing = [ident for ident in pending if not items[ident].get("answer") and not items[ident].get("_ai_answer")]
    if missing:
        _set_phase(job["id"], "answering")
    blocked = set()
    for offset in range(0, len(missing), ANSWER_BATCH):
        if _job(conn, job["id"])["state"] == "pausing":
            break
        ids = []
        with conn:
            for ident in missing[offset:offset+ANSWER_BATCH]:
                if _all_tags(conn, [ident]).get(ident, {}).get("locked"):
                    _finish_item(conn, job["id"], ident, "skipped")
                    blocked.add(ident)
                else:
                    _finish_item(conn, job["id"], ident, "generating")
                    ids.append(ident)
        if not ids:
            continue
        payload = {**profile, "questions": [_material(items[ident]) for ident in ids]}
        data, reason, tries, elapsed = _ask(ctx, ANSWER_VERSION, payload)
        responses = _unique_results(data) if data else {}
        with conn:
            _meter(conn, job["id"], tries, elapsed)
            for ident in ids:
                reply = responses.get(ident, {})
                answer = reply.get("answer")
                confidence = _confidence(reply.get("confidence"))
                failure = reason
                if not failure and not reply:
                    failure = "模型返回中缺少本题的参考答案"
                elif not failure and reply.get("solvable") is False:
                    failure = "模型判断题面不足以可靠作答"
                elif not failure and (reply.get("solvable") is not True or confidence is None or confidence == 0):
                    failure = "参考答案的可作答标记或置信度不合规"
                elif not failure and (not isinstance(answer, str) or not answer.strip() or len(answer) > 700):
                    failure = "AI 参考答案为空或超过 700 字"
                if failure:
                    _result(conn, job, items[ident], ctx.model, None, failure)
                    blocked.add(ident)
                    continue
                answer = answer.strip()
                conn.execute("INSERT OR REPLACE INTO question_exam_reference_answer VALUES(?,?,?,?,?,?,?)",
                             (ident, answer, _signature(items[ident]), ctx.model, ANSWER_VERSION, confidence, time.time()))
                items[ident]["_ai_answer"] = answer
                _finish_item(conn, job["id"], ident, "pending")
    return [ident for ident in pending if ident not in blocked and (items[ident].get("answer") or items[ident].get("_ai_answer"))]


def _finish_item(conn, job_id, ident, state, reason=""):
    conn.execute("UPDATE question_exam_tag_job_item SET state=?,reason=? WHERE job_id=? AND question_id=?",
                 (state, reason, job_id, ident))


def _checked_tag(item, output, vocabulary):
    raw = output.get("tag")
    chosen = output.get("tag_id")
    proposal = output.get("proposed_tag")
    if vocabulary and chosen:
        result = vocabulary.get(chosen.strip().upper()) if isinstance(chosen, str) else None
        if result == _chapter_title(item):
            return UNKNOWN, "模型把章节名作为了考点"
        if result and _FRAGMENT.search(result):
            return UNKNOWN, "标签是题干残句，请改为考法短语"
        return (result or UNKNOWN), ("" if result else "模型选了不存在的标签编号")
    candidate = raw if isinstance(raw, str) and raw else proposal
    if (not isinstance(candidate, str) or not candidate.strip() or candidate.strip() == UNKNOWN):
        return UNKNOWN, "模型未找到贴合的章节标签" if vocabulary else "模型未给出有效考点"
    value = unicodedata.normalize("NFKC", candidate).strip()
    if len(value) > 10:
        return UNKNOWN, "标签超过 10 个字符"
    if value == _chapter_title(item):
        return UNKNOWN, "模型把章节名作为了考点"
    if _FRAGMENT.search(value):
        return UNKNOWN, "标签是题干残句，请改为考法短语"
    try:
        tag = validate(value)
    except ValueError:
        return UNKNOWN, "标签字数或短语格式不符"
    return next((label for label in vocabulary.values() if label.casefold() == tag.casefold()), tag), ""


def _result(conn, job, item, model, output, reason, cache_key="", vocabulary=None, version=TAG_VERSION):
    vocabulary = vocabulary or {}
    output = output if isinstance(output, dict) else {}
    confidence = _confidence(output.get("confidence"))
    tag = UNKNOWN
    if not reason:
        if not output:
            reason = "模型返回缺少本题结果"
        elif confidence is None:
            reason = "模型返回的置信度格式不符"
        elif confidence == 0:
            reason = "模型未找到贴合的章节标签"
        else:
            tag, reason = _checked_tag(item, output, vocabulary)
    new_label = not reason and bool(job["chapter"]) and tag not in vocabulary.values()
    if new_label:
        outline = _outline(conn, job["chapter"])
        if outline:
            original = next((label for label in outline[0] if label.casefold() == tag.casefold()), None)
            if original:
                tag, new_label = original, False
    state = "failed" if reason else "done"
    if _store(conn, item, tag, state, model=model, confidence=confidence, reason=reason, version=version):
        _finish_item(conn, job["id"], item["id"], state, reason)
        conn.execute("DELETE FROM question_exam_tag_diagnostic WHERE question_id=?", (item["id"],))
        if reason and output:
            raw = next((str(output.get(key))[:96] for key in ("tag_id", "tag", "proposed_tag") if output.get(key)), "")
            conn.execute("INSERT INTO question_exam_tag_diagnostic VALUES(?,?,?,?)",
                         (item["id"], _signature(item), raw, ""))
        if new_label:
            labels, revision = _extend_outline(conn, job["chapter"], [tag], model)
            conn.execute("UPDATE question_exam_tag_job SET outline_labels=?,outline_revision=? WHERE id=?",
                         (json.dumps(labels, ensure_ascii=False), revision, job["id"]))
        if cache_key and not reason:
            conn.execute("INSERT OR REPLACE INTO question_exam_tag_cache VALUES(?,?,?,?)",
                         (cache_key, item["id"], tag, confidence))
    else:
        _finish_item(conn, job["id"], item["id"], "skipped")


def _run(conn, job_id, ctx):
    job = _job(conn, job_id)
    rows = _items(conn, job["chapter"]) if job["chapter"] else question_bank.exam_items(conn, "")
    items = {item["id"]: item for item in rows}
    pending = [r[0] for r in conn.execute(
        "SELECT question_id FROM question_exam_tag_job_item WHERE job_id=? AND state='pending' ORDER BY seq", (job_id,))]
    with conn:
        for ident in pending:
            item = items.get(ident)
            if not item:
                _finish_item(conn, job_id, ident, "skipped", "题目或章节已变化")
            elif _invalid(item):
                _result(conn, job, item, ctx.model, None, _invalid(item))
    pending = [ident for ident in pending if ident in items and not _invalid(items[ident])]
    profile = {"school_level": SCHOOL_LEVEL, "subject": job["subject"], "chapter": job["chapter_name"],
               "references": reference_materials(job["subject"], job["chapter"])}
    if not pending or _job(conn, job_id)["state"] == "pausing":
        return
    pending = _prepare_references(conn, job, ctx, items, pending, profile)
    if not pending or _job(conn, job_id)["state"] == "pausing":
        return
    _set_phase(job_id, "outline")
    current_outline = _outline(conn, job["chapter"])
    if current_outline and job["outline_revision"] == current_outline[1]:
        labels, revision, outline_error = *current_outline, ""
    else:
        labels, revision, outline_error = _make_outline(conn, job, ctx, rows, profile)
        if not outline_error:
            with conn:
                conn.execute("UPDATE question_exam_tag_job SET outline_labels=?,outline_revision=? WHERE id=?",
                             (json.dumps(labels, ensure_ascii=False), revision, job_id))
    if outline_error:
        with conn:
            for ident in pending:
                _result(conn, job, items[ident], ctx.model, None, outline_error)
        return
    _set_phase(job_id, "tagging")
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for begin in range(0, len(pending), WORKERS * BATCH):
            # Requests in flight share this immutable code mapping. New labels join the next wave.
            updated = _outline(conn, job["chapter"])
            if updated:
                labels, revision = updated
            vocabulary = {f"T{index:02d}": label for index, label in enumerate(labels, 1)}
            code_by_label = {label: code for code, label in vocabulary.items()}
            calls = {}
            for offset in range(begin, min(begin + WORKERS * BATCH, len(pending)), BATCH):
                if _job(conn, job_id)["state"] == "pausing":
                    break
                entries = []
                with conn:
                    for ident in pending[offset:offset+BATCH]:
                        item = items[ident]
                        prev = _all_tags(conn, [ident]).get(ident)
                        if prev and prev["locked"]:
                            _finish_item(conn, job_id, ident, "skipped")
                            continue
                        candidates = [code_by_label[label] for label in _candidates(labels, item)]
                        key = question_bank._signature([ident, _signature(item), job["chapter"], TAG_VERSION, ctx.model,
                                                        ctx.api_base, ctx.thinking, ctx.reasoning_effort, ctx.max_tokens,
                                                        revision, candidates, item.get("_ai_answer"), profile["references"]])
                        cached = None if job["force"] else conn.execute(
                            "SELECT tag,confidence FROM question_exam_tag_cache WHERE cache_key=?", (key,)).fetchone()
                        if cached:
                            _result(conn, job, item, ctx.model, dict(cached), "", vocabulary=vocabulary)
                        else:
                            _finish_item(conn, job_id, ident, "generating")
                            entries.append((item, candidates, key))
                if entries:
                    calls[pool.submit(_model_batch, ctx, profile, entries, bool(job["single"]), vocabulary)] = entries
            for future in as_completed(calls):
                output, reason, tries, elapsed = future.result()
                with conn:
                    _meter(conn, job_id, tries, elapsed)
                    for item, candidates, key in calls[future]:
                        _result(conn, job, item, ctx.model, output.get(item["id"]), reason, key, vocabulary)
            if _job(conn, job_id)["state"] == "pausing":
                break


def accept_saved_proposals(conn, job_id):
    """Apply previously validated proposals without a provider call."""
    job = _job(conn, job_id)
    if not job or job["state"] != "done":
        raise ValueError("只可补存已完成批次中的考点候选")
    items = {item["id"]: item for item in question_bank.exam_items(conn, job["chapter"])}
    rows = conn.execute("""SELECT i.question_id,d.suggested_tag,d.input_hash,t.confidence,t.model,t.prompt_version
        FROM question_exam_tag_job_item i JOIN question_exam_tag_diagnostic d USING (question_id)
        JOIN question_exam_tag t USING (question_id)
        WHERE i.job_id=? AND i.state='failed' AND i.reason=? AND t.status='failed'
          AND t.failure_reason=? AND t.source='auto' AND t.locked=0 AND t.updated_at>=? ORDER BY i.seq""",
        (job_id, _LEGACY_PROPOSAL, _LEGACY_PROPOSAL, job["created_at"])).fetchall()
    saved = []
    with conn:
        for row in rows:
            item = items.get(row["question_id"])
            if not item or _signature(item) != row["input_hash"]:
                continue
            proposed, error = _checked_tag(item, {"proposed_tag": row["suggested_tag"]}, {})
            if error or not _confidence(row["confidence"]):
                continue
            _result(conn, job, item, row["model"], {"proposed_tag": proposed, "confidence": row["confidence"]}, "",
                    version=row["prompt_version"])
            stored = conn.execute("SELECT status,tag FROM question_exam_tag WHERE question_id=?", (item["id"],)).fetchone()
            if stored and stored["status"] == "done":
                saved.append(stored["tag"])
        if saved:
            conn.execute("UPDATE question_exam_tag_job SET updated_at=? WHERE id=?", (time.time(), job_id))
    return saved



def _launch(job_id, ctx):
    def run():
        try:
            with closing(db.connect(ctx.db_path, immediate=True)) as conn:
                try:
                    _run(conn, job_id, ctx)
                finally:
                    with _LOCK, conn:
                        _ACTIVE.pop(job_id, None)
                        _recover(conn)
        except Exception:
            with _LOCK:
                _ACTIVE.pop(job_id, None)
    _ACTIVE[job_id] = "preparing"
    try:
        threading.Thread(target=run, name="question-exam-tags", daemon=True).start()
    except Exception:
        _ACTIVE.pop(job_id, None)
        raise
