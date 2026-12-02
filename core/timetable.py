"""The recurring weekly timetable is shared by all subjects on this dashboard."""

from contextlib import closing, contextmanager
from datetime import date
import hashlib
import json
import re
import secrets
import sqlite3

from . import config

_EXTRA_COLUMNS = {
    "term": "TEXT NOT NULL DEFAULT ''", "term_start_date": "TEXT NOT NULL DEFAULT ''",
    "teacher": "TEXT NOT NULL DEFAULT ''", "start_period": "INTEGER", "end_period": "INTEGER",
    "weeks": "TEXT NOT NULL DEFAULT '[]'", "school": "TEXT NOT NULL DEFAULT ''",
}
_FIELDS = ("title", "weekday", "start_time", "end_time", "location", "notes",
           "term", "term_start_date", "teacher", "start_period", "end_period", "weeks", "school")

@contextmanager
def _database():
    path = config.ROOT / "index" / "timetable.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE IF NOT EXISTS lesson (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL, weekday INTEGER NOT NULL CHECK(weekday BETWEEN 1 AND 7),
            start_time TEXT NOT NULL, end_time TEXT NOT NULL,
            location TEXT NOT NULL, notes TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1
        )""")
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(lesson)")}
        if _EXTRA_COLUMNS.keys() - existing:
            conn.execute("BEGIN IMMEDIATE")
            existing = {row["name"] for row in conn.execute("PRAGMA table_info(lesson)")}
            for key, sql_type in _EXTRA_COLUMNS.items():
                if key not in existing:
                    conn.execute(f"ALTER TABLE lesson ADD COLUMN {key} {sql_type}")
            conn.commit()
        conn.execute("""CREATE TABLE IF NOT EXISTS lesson_import (
            id TEXT PRIMARY KEY, source TEXT NOT NULL, rows TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ready', result TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("CREATE TABLE IF NOT EXISTS lesson_import_seen (fingerprint TEXT PRIMARY KEY)")
        yield conn


def _integer(value, field, maximum=2**53-1):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{field}无效。")
    return value


def _text(value, field, maximum, required=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise ValueError(f"{field}无效，最多 {maximum} 字。")
    return value.strip()


def _time(value):
    if value == "":
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("时间请使用 24 小时制 HH:MM。")
    return value


def _date(value):
    if not value:
        return ""
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        start = date.fromisoformat(value)
        if start.weekday() != 0:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("学期起始日须填写第 1 周周一，格式 YYYY-MM-DD。") from None
    return start.isoformat()


def _term(value):
    value = _text(value, "学期", 30)
    short = re.fullmatch(r"([0-9]{4})(?:-[0-9]{4}-|-)?([123])", value)
    if short:
        year, semester = short.groups()
        return f"{year}-{int(year)+1}-{semester}"
    return value


def _lesson(payload, current=None):
    def value(key, default=None):
        return payload.get(key, current[key] if current else default)

    title = _text(value("title"), "课程名称", 100, required=True)
    day = _integer(value("weekday"), "星期", 7)
    start, end = _time(value("start_time", "")), _time(value("end_time", ""))
    if bool(start) != bool(end) or (start and end <= start):
        raise ValueError("请填写完整时间，结束须晚于开始。")
    first, last = value("start_period"), value("end_period")
    first = None if first == 0 else first
    last = None if last == 0 else last
    if first is not None or last is not None:
        first, last = _integer(first, "开始节次", 30), _integer(last, "结束节次", 30)
        if first > last:
            raise ValueError("结束节次须不早于开始节次。")
    if not start and first is None:
        raise ValueError("请填写上课时间或节次。")
    weeks = value("weeks", [])
    if not isinstance(weeks, list) or len(weeks) > 60:
        raise ValueError("周次须填写为周数列表。")
    weeks = sorted({_integer(week, "周次", 60) for week in weeks})
    return dict(zip(_FIELDS, (
        title, day, start, end, _text(value("location", ""), "地点", 120),
        _text(value("notes", ""), "备注", 500), _term(value("term", "")), _date(value("term_start_date", "")),
        _text(value("teacher", ""), "教师", 120), first, last, weeks, _text(value("school", ""), "学校", 120),
    )))


def _public(row):
    return {**dict(row), "weeks": json.loads(row["weeks"])}


def _write(conn, lesson, ident=None):
    params = [json.dumps(lesson[key]) if key == "weeks" else lesson[key] for key in _FIELDS]
    if ident is None:
        names = ",".join(_FIELDS)
        marks = ",".join("?" for _ in _FIELDS)
        ident = conn.execute(f"INSERT INTO lesson({names}) VALUES({marks})", params).lastrowid
    else:
        names = ",".join(f"{key}=?" for key in _FIELDS)
        conn.execute(f"UPDATE lesson SET {names}, revision=revision+1 WHERE id=?", (*params, ident))
    return _public(conn.execute("SELECT * FROM lesson WHERE id=?", (ident,)).fetchone())


def lessons(weekday=None, after_id=None, *, term=None, week=None, paged=False):
    with _database() as conn:
        day = _integer(weekday, "星期", 7) if weekday is not None else None
        after = _integer(after_id, "续读编号") if after_id is not None else None
        target_week = _integer(week, "周次", 60) if week is not None else None
        target_term = _term(term) if term is not None else None
        paged = paged or day is not None or after is not None
        order = "id" if paged else "weekday,start_time,start_period,id"
        rows = [_public(row) for row in conn.execute(f"SELECT * FROM lesson ORDER BY {order}")
                if (day is None or row["weekday"] == day) and (after is None or row["id"] > after)
                and (target_term is None or row["term"] == target_term)]
        if target_week is not None:
            rows = [row for row in rows if not row["weeks"] or target_week in row["weeks"]]
        if paged:
            return {"lessons": rows[:20], "next_after_id": rows[19]["id"] if len(rows) > 20 else None}
        return {"lessons": rows}


def change(payload, action):
    with _database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ident = payload.get("id")
        current = None
        if ident is not None or action == "delete":
            ident = _integer(ident, "课程编号")
            revision = _integer(payload.get("revision"), "课程版本")
            current = conn.execute("SELECT * FROM lesson WHERE id=?", (ident,)).fetchone()
            if not current or current["revision"] != revision:
                raise ValueError("这节课已被修改或删除，请重新读取课程表。")
        if action == "delete":
            conn.execute("DELETE FROM lesson WHERE id=?", (ident,))
            return {"ok": True, "deleted": _public(current)}
        return {"ok": True, "lesson": _write(conn, _lesson(payload, _public(current) if current else None), ident)}


def stage_import(data):
    source, meetings = data.get("source"), data.get("meetings")
    if data.get("schema_version") != "1.0" or not isinstance(source, dict) or not isinstance(meetings, list):
        raise ValueError("课表管线输出格式不受支持。")
    if not meetings:
        raise ValueError("没有读取到课程，请核对学期和课表文件。")
    term = _term(source.get("term") or "")
    if not term:
        raise ValueError("这份课表没有学期，请填写后重新读取。")
    start = _date(source.get("term_start_date") or "")
    school = _text(source.get("university") or "", "学校", 120)
    rows = [_lesson({"title": item["course"], "weekday": item["weekday"],
                     "start_period": item["start_period"], "end_period": item["end_period"],
                     "weeks": (item.get("weeks") or {}).get("weeks") or [], "teacher": item.get("teacher") or "",
                     "location": item.get("location") or "", "notes": item.get("note") or "",
                     "term": term, "term_start_date": start, "school": school})
            for item in meetings]
    summary = {"term": term, "term_start_date": start, "school": school, "meetings": len(rows),
               "courses": len({row["title"] for row in rows}), "mode": source.get("mode"),
               "warning_count": len(data.get("warnings") or [])}
    ident = secrets.token_urlsafe(16)
    with _database() as conn:
        conn.execute("INSERT INTO lesson_import(id,source,rows) VALUES(?,?,?)",
                     (ident, json.dumps(summary, ensure_ascii=False), json.dumps(rows, ensure_ascii=False)))
    return {"id": ident, **summary, "rows": rows[:12]}


def pending_imports():
    with _database() as conn:
        return {"imports": [{"id": row["id"], **json.loads(row["source"])} for row in conn.execute(
            "SELECT id,source FROM lesson_import WHERE status='ready' ORDER BY rowid DESC LIMIT 10")]}


def commit_import(ident):
    if not isinstance(ident, str):
        raise ValueError("请先准备一份教务课表。")
    with _database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute("SELECT * FROM lesson_import WHERE id=?", (ident,)).fetchone()
        if not batch:
            raise ValueError("未找到这份待导入课表。")
        if batch["status"] == "done":
            return {**json.loads(batch["result"]), "already_imported": True}
        added = skipped = 0
        for row in json.loads(batch["rows"]):
            signature = [row[key] for key in ("term","title","weekday","start_period","end_period","location","weeks")]
            digest = hashlib.sha256(json.dumps(signature, ensure_ascii=False).encode("utf-8")).hexdigest()
            inserted = conn.execute("INSERT OR IGNORE INTO lesson_import_seen VALUES(?)", (digest,)).rowcount
            if inserted:
                _write(conn, row)
                added += 1
            else:
                skipped += 1
        result = {"ok": True, "added": added, "skipped": skipped, "term": json.loads(batch["source"])["term"],
                  "message": f"新增 {added} 条课程安排，跳过 {skipped} 条已导入安排。"}
        conn.execute("UPDATE lesson_import SET status='done',rows='[]',result=? WHERE id=?", (json.dumps(result), ident))
        return result
