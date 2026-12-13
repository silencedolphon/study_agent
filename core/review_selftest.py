"""Courseware fill-in review attempts stored in the current subject database."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import PurePosixPath
from uuid import uuid4

from core import db, study_coach

_TABLE = """CREATE TABLE IF NOT EXISTS review_selftest_attempts (
    id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'generating', 'ready', 'grading', 'done', 'generation_failed', 'grading_failed'
    )),
    created_at REAL NOT NULL,
    completed_at REAL,
    points TEXT NOT NULL,
    questions TEXT NOT NULL DEFAULT '[]',
    answers TEXT NOT NULL DEFAULT '{}',
    marks TEXT NOT NULL DEFAULT '[]',
    weak_points TEXT NOT NULL DEFAULT '[]',
    score INTEGER,
    error TEXT NOT NULL DEFAULT ''
)"""
_INDEX = """CREATE INDEX IF NOT EXISTS review_selftest_history
    ON review_selftest_attempts(course_id, created_at DESC)"""
_ACTIVE = """CREATE UNIQUE INDEX IF NOT EXISTS review_selftest_single_active
    ON review_selftest_attempts(course_id)
    WHERE status IN ('generating', 'ready', 'grading', 'grading_failed')"""
_BLANK = re.compile(r"(?<!_)____(?!_)")
_LITERAL = re.compile(r"(?P<quote>`{1,3}|[$]{1,2}).*?(?P=quote)|\\\(.*?\\\)|\\\[.*?\\\]", re.DOTALL)
_POINT_FIELDS = ("point_id", "title", "chapter", "document_id")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _normalize_path(value):
    return PurePosixPath(str(value).replace("\\", "/")).as_posix()


def _course_id(path):
    return "review-" + db.sha256_text(path)[:32]


def _courses(conn):
    """Join raw files to lecture sections, including older chapter-only lectures."""
    sources = [row for row in study_coach.options(conn)["sources"] if row["category"] == "课件"]
    raw = {_normalize_path(row["file"]): row for row in sources}
    variants = {
        _normalize_path(row["converts_to"]): path
        for path, row in raw.items()
        if row.get("converts_to")
    }
    for path in raw:
        file = PurePosixPath(path)
        if file.suffix.lower() == ".pdf" and file.stem.endswith("_slides"):
            original = file.with_stem(file.stem.removesuffix("_slides")).as_posix()
            if original in raw:
                variants[path] = original
    courses = {}

    def add(path, title):
        return courses.setdefault(path, {
            "id": _course_id(path), "title": title, "chapter": "",
            "document_id": 0, "points": {}, "point_count": 0,
            "files": {path}, "chapters": set(),
        })

    for path, row in raw.items():
        if path not in variants:
            add(path, PurePosixPath(row["name"]).stem)
    if study_coach.db_has_outputs(conn):
        rows = conn.execute(
            """SELECT chapter,title,document_id,payload FROM study_coach_outputs
            WHERE kind='lecture' ORDER BY updated_at DESC,chapter"""
        )
        for row in rows:
            sections = [section for section in json.loads(row["payload"])
                        if section.get("section_kind") not in ("terms", "exam", "memory")
                        and str(section.get("body") or "").strip()]
            deck_files = set()
            for section in sections:
                file = (section.get("slide") or {}).get("file")
                if file:
                    normalized = _normalize_path(file)
                    deck_files.add(variants.get(normalized, normalized))
            for section in sections:
                file = (section.get("slide") or {}).get("file")
                if file:
                    normalized = _normalize_path(file)
                    path = variants.get(normalized, normalized)
                else:
                    matches = set()
                    for ref in section.get("refs") or ():
                        if ref.get("file"):
                            normalized = _normalize_path(ref["file"])
                            if study_coach.source_category(normalized) != "课件":
                                continue
                            matches.add(variants.get(normalized, normalized))
                    if len(matches) == 1:
                        path = next(iter(matches))
                    elif not matches and len(deck_files) == 1:
                        path = next(iter(deck_files))
                    else:
                        # Old outputs without file references have no reliable raw-file mapping.
                        path = f"讲义/{row['chapter']}"
                title = (row["title"].removesuffix(" · 课件精讲") if path.startswith("讲义/")
                         else PurePosixPath(path).stem)
                course = add(path, title)
                if row["chapter"]:
                    course["chapters"].add(row["chapter"])
                if not course["chapter"]:
                    course["chapter"] = row["chapter"]
                    course["document_id"] = row["document_id"]
                point_id = study_coach.point_id(section)
                course["points"].setdefault(point_id, {
                    "point_id": point_id, "title": section["title"], "chapter": row["chapter"],
                    "document_id": row["document_id"], "body": section["body"],
                })
    for alias, path in variants.items():
        if path in courses:
            courses[path]["files"].add(alias)
    for course in courses.values():
        course["point_count"] = len(course["points"])
    return {course["id"]: course for course in courses.values()}


def _course_view(course):
    return {key: value for key, value in course.items() if key not in ("points", "files", "chapters")}


def overview(conn):
    """Use the same lecture points and latest completed score as the review tab."""
    if not study_coach.db_has_outputs(conn):
        return []
    result = []
    for course in catalog(conn)["courses"]:
        if not course["point_count"]:
            continue
        latest = None
        if _has_attempts(conn):
            latest = conn.execute(
                """SELECT score FROM review_selftest_attempts
                WHERE course_id=? AND status='done' ORDER BY completed_at DESC,rowid DESC LIMIT 1""",
                (course["id"],)).fetchone()
        result.append({"doc_id": course["document_id"], "title": course["title"],
                       "n_kps": course["point_count"],
                       "selftest": {"exists": latest is not None,
                                    "familiarity": latest[0] / 100 if latest else 0}})
    return result


def catalog(conn):
    courses = [_course_view(course) for course in _courses(conn).values()]
    return {"courses": sorted(courses, key=lambda row: (not row["point_count"], row["title"].casefold(), row["id"]))}


def _course(conn, course_id):
    course = _courses(conn).get(course_id) if isinstance(course_id, str) and course_id else None
    if course is None:
        raise ValueError("所选课件不可用，请重新选择。")
    return course


def _has_attempts(conn):
    return bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_selftest_attempts'"
    ).fetchone())


def _history(conn, course_id):
    if not _has_attempts(conn):
        return []
    return [{
        "id": row["id"], "completed_at": row["completed_at"], "score": row["score"],
        "weak_points": json.loads(row["weak_points"]),
    } for row in conn.execute(
        """SELECT id,completed_at,score,weak_points FROM review_selftest_attempts
        WHERE course_id=? AND status='done' ORDER BY completed_at DESC,rowid DESC""",
        (course_id,),
    )]


def _weak_memory(history, points):
    memory = {}
    for row in history[:3]:
        for weak in row["weak_points"]:
            point_id = weak["point_id"]
            if point_id not in points:
                continue
            point = points[point_id]
            entry = memory.setdefault(point_id, {
                **{key: point[key] for key in _POINT_FIELDS}, "note": weak["note"], "count": 0,
            })
            entry["count"] += 1
    return list(memory.values())


def _public_attempt(row):
    if row is None:
        return None
    result = {key: row[key] for key in ("id", "status", "error", "created_at", "completed_at", "score")}
    result["questions"] = [
        {key: item[key] for key in ("id", "point_id", "prompt")}
        for item in json.loads(row["questions"])
    ]
    result["answers"] = json.loads(row["answers"])
    result["marks"] = json.loads(row["marks"])
    result["weak_points"] = json.loads(row["weak_points"])
    return result


def state(conn, course_id):
    course = _course(conn, course_id)
    history = _history(conn, course_id)
    latest = conn.execute(
        """SELECT * FROM review_selftest_attempts WHERE course_id=?
        ORDER BY created_at DESC,rowid DESC LIMIT 1""", (course_id,)
    ).fetchone() if _has_attempts(conn) else None
    return {
        "course": _course_view(course), "attempt": _public_attempt(latest),
        "history": history,
    }


def completed_attempt(conn, course_id, attempt_id):
    if not isinstance(course_id, str) or not isinstance(attempt_id, str) or not _has_attempts(conn):
        raise ValueError("找不到这次已批改的自测。")
    row = conn.execute(
        "SELECT * FROM review_selftest_attempts WHERE id=? AND course_id=? AND status='done'",
        (attempt_id, course_id),
    ).fetchone()
    if row is None:
        raise ValueError("找不到这次已批改的自测。")
    return _public_attempt(row)


def mistakes(conn):
    """Group wrong answers from the subject's completed attempts by course and question."""
    if not _has_attempts(conn):
        return {"courses": []}

    grouped = {}
    rows = conn.execute(
        """SELECT id,course_id,completed_at,points,questions,answers,marks
        FROM review_selftest_attempts WHERE status='done'
        ORDER BY completed_at DESC,rowid DESC"""
    )
    for row in rows:
        wrong = {mark["question_id"]: mark for mark in json.loads(row["marks"])
                 if mark.get("correct") is False}
        if not wrong:
            continue
        points = {point["point_id"]: point for point in json.loads(row["points"])}
        answers = json.loads(row["answers"])
        for question in json.loads(row["questions"]):
            mark = wrong.get(question["id"])
            if mark is None:
                continue
            prompt = question["prompt"].strip().replace("\r\n", "\n")
            point_id = question["point_id"]
            questions = grouped.setdefault(row["course_id"], {})
            item = questions.setdefault((point_id, prompt), {
                "prompt": prompt, "point": points.get(point_id), "occurrences": [],
            })
            item["occurrences"].append({
                "attempt_id": row["id"],
                "completed_at": row["completed_at"],
                "user_answer": answers.get(question["id"], ""),
                "correct_answer": mark.get("answer", question.get("answer", "")),
                "note": mark.get("note", ""),
            })

    courses = _courses(conn) if grouped else {}
    return {"courses": [{
        "id": course_id,
        "title": courses.get(course_id, {}).get("title", "历史课件"),
        "questions": list(questions.values()),
    } for course_id, questions in grouped.items()]}


def clear_attempts(conn, course_id):
    """Return the IDs actually removed from the selected course in this database."""
    _course(conn, course_id)
    if not _has_attempts(conn):
        return []
    with conn:
        return [row["id"] for row in conn.execute(
            "DELETE FROM review_selftest_attempts WHERE course_id=? RETURNING id", (course_id,)
        )]


def _find_attempt(conn, attempt_id):
    row = conn.execute("SELECT * FROM review_selftest_attempts WHERE id=?", (attempt_id,)).fetchone()
    if row is None:
        raise ValueError("找不到这次自测。")
    return row


def _require_status(row, statuses):
    if row["status"] not in statuses:
        raise ValueError("这次自测的状态已更新，请刷新后继续。")


def begin_generation(conn, course_id):
    course = _course(conn, course_id)
    points = list(course["points"].values())
    if not points:
        raise ValueError("这份课件还没有可测试的精讲知识点。")
    memory = _weak_memory(_history(conn, course_id), course["points"])
    attempt_id = uuid4().hex
    try:
        with conn:
            conn.execute(_TABLE)
            conn.execute(_INDEX)
            conn.execute(_ACTIVE)
            conn.execute(
                """INSERT INTO review_selftest_attempts(id,course_id,status,created_at,points)
                VALUES(?,?,'generating',?,?)""", (
                    attempt_id, course_id, db.now(),
                    _json([{key: point[key] for key in _POINT_FIELDS} for point in points]),
                )
            )
    except sqlite3.IntegrityError as exc:
        if "review_selftest_attempts.course_id" in str(exc):
            raise ValueError("这份课件已有未完成的自测，请先完成当前测试。") from exc
        raise
    return {"id": attempt_id, "course": _course_view(course), "points": points, "weak_points": memory}


def _text(value, limit, label, *, optional=False):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{label}格式或长度不合规。")
    value = value.strip()
    if not value and not optional:
        raise ValueError(f"{label}不能为空。")
    return value


def check_generation(points, questions):
    """Validate one fill-in blank per question and coverage of every point."""
    point_ids = {point["point_id"] for point in points}
    if not points or not isinstance(questions, list) or not questions:
        raise ValueError("请提交覆盖全部知识点的填空题。")
    covered, seen, validated = set(), set(), []
    for idx, row in enumerate(questions, 1):
        if not isinstance(row, dict) or not isinstance(row.get("point_id"), str) or row["point_id"] not in point_ids:
            raise ValueError(f"第 {idx} 题的知识点引用无效。")
        prompt = _text(row.get("prompt"), 4000, f"第 {idx} 题的题干")
        matches = list(_BLANK.finditer(prompt))
        if len(matches) != 1 or not (prompt[:matches[0].start()] + prompt[matches[0].end():]).strip():
            raise ValueError(f"第 {idx} 题必须有完整题干和恰好一个 ____ 空位。")
        if any(_BLANK.search(span.group()) for span in _LITERAL.finditer(prompt)):
            raise ValueError(f"第 {idx} 题的空位须放在普通正文中，便于填写。")
        if prompt in seen:
            raise ValueError(f"第 {idx} 题与已提交的题干重复，请换一个填空。")
        answer = _text(row.get("answer"), 1500, f"第 {idx} 题的参考答案")
        covered.add(row["point_id"])
        seen.add(prompt)
        validated.append({"id": f"q{idx}", "point_id": row["point_id"], "prompt": prompt, "answer": answer})
    missing = point_ids - covered
    if missing:
        sample = "、".join(point["title"] for point in points if point["point_id"] in missing)
        raise ValueError(f"尚有 {len(missing)} 个知识点未覆盖：{sample[:250]}")
    return validated


def complete_generation(conn, attempt_id, questions):
    row = _find_attempt(conn, attempt_id)
    _require_status(row, ("generating",))
    validated = check_generation(json.loads(row["points"]), questions)
    with conn:
        changed = conn.execute(
            "UPDATE review_selftest_attempts SET status='ready',questions=? WHERE id=? AND status='generating'",
            (_json(validated), attempt_id),
        ).rowcount
        if not changed:
            raise ValueError("这份自测题已处理。")
    return f"自测题已准备好，共 {len(validated)} 道填空题。"


def begin_grading(conn, course_id, attempt_id, answers):
    if not isinstance(attempt_id, str) or not isinstance(answers, dict):
        raise ValueError("自测答卷格式无效。")
    course = _course(conn, course_id)
    if not _has_attempts(conn):
        raise ValueError("找不到这次自测。")
    row = _find_attempt(conn, attempt_id)
    if row["course_id"] != course_id:
        raise ValueError("答卷不属于当前课件。")
    _require_status(row, ("ready", "grading_failed"))
    questions = json.loads(row["questions"])
    ids = {question["id"] for question in questions}
    if answers.keys() - ids:
        raise ValueError("答卷含不属于本次自测的题号。")
    validated = {question["id"]: _text(answers.get(question["id"], ""), 2000, "答案", optional=True)
                 for question in questions}
    with conn:
        changed = conn.execute(
            """UPDATE review_selftest_attempts SET status='grading',answers=?,error=''
            WHERE id=? AND status IN ('ready','grading_failed')""", (_json(validated), attempt_id),
        ).rowcount
        if not changed:
            raise ValueError("这份答卷正在批改或已经批改。")
    return {"id": attempt_id, "course": _course_view(course), "questions": questions, "answers": validated}


def check_grading(questions, answers, marks):
    if not isinstance(marks, list):
        raise ValueError("批改结果必须按题提交。")
    ids = {question["id"] for question in questions}
    checked = {}
    for row in marks:
        if not isinstance(row, dict) or not isinstance(row.get("question_id"), str):
            raise ValueError("批改条目缺少题号。")
        qid = row["question_id"]
        if qid in checked or qid not in ids or type(row.get("correct")) is not bool:
            raise ValueError(f"批改条目的题号或判断无效：{qid[:30]}")
        checked[qid] = (row["correct"], _text(row.get("note", ""), 450, "本题简评", optional=True))
    validated = []
    for question in questions:
        qid = question["id"]
        given = answers[qid]
        if not given:
            correct, note = False, "未作答。"
        elif given == question["answer"]:
            correct, note = True, ""
        elif qid not in checked:
            raise ValueError(f"请补齐 {qid} 的批改结果。")
        else:
            correct, note = checked[qid]
        if not correct and not note:
            raise ValueError(f"请简要说明 {qid} 暴露的薄弱点。")
        validated.append({"question_id": qid, "correct": correct, "note": note, "answer": question["answer"]})
    return validated


def complete_grading(conn, attempt_id, marks):
    row = _find_attempt(conn, attempt_id)
    _require_status(row, ("grading",))
    questions = json.loads(row["questions"])
    validated = check_grading(questions, json.loads(row["answers"]), marks)
    points = {item["point_id"]: item for item in json.loads(row["points"])}
    weak = {}
    for question, mark in zip(questions, validated):
        if not mark["correct"]:
            point_id = question["point_id"]
            weak.setdefault(point_id, {**points[point_id], "note": mark["note"][:100], "count": 1})
    score = int(100 * sum(mark["correct"] for mark in validated) / len(validated) + 0.5)
    with conn:
        changed = conn.execute(
            """UPDATE review_selftest_attempts SET status='done',marks=?,weak_points=?,score=?,completed_at=?
            WHERE id=? AND status='grading'""",
            (_json(validated), _json(list(weak.values())), score, db.now(), attempt_id),
        ).rowcount
        if not changed:
            raise ValueError("这份答卷已处理。")
    return f"自测已批改，熟悉度 {score}%，待巩固知识点 {len(weak)} 个。"


def record_failure(conn, attempt_id, phase, error):
    failed = {"generating": "generation_failed", "grading": "grading_failed"}.get(phase)
    if not failed:
        raise ValueError("未知的自测状态。")
    with conn:
        conn.execute(
            "UPDATE review_selftest_attempts SET status=?,error=? WHERE id=? AND status=?",
            (failed, str(error)[:500], attempt_id, phase),
        )
