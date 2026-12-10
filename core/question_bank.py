"""Extract source-backed exercises and file them by chapter."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from . import db, deck_chapter, ingest, question_bank_layout as layout, share_content, textbook
from . import pdf_fidelity, question_bank_repair


_SCHEMA = """
CREATE TABLE IF NOT EXISTS question_bank_items (
    id TEXT PRIMARY KEY,
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    source_hash TEXT NOT NULL, chapter TEXT NOT NULL,
    manual_chapter INTEGER NOT NULL DEFAULT 0, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS question_bank_doc ON question_bank_items(doc_id, chapter);
CREATE TABLE IF NOT EXISTS question_bank_cache (
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    signature TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(doc_id,signature)
);
"""

_LABELS = {"textbook": "教材", "exam": "考试资料", "courseware": "课件"}
_PRIORITY = {key: i for i, key in enumerate(_LABELS)}
_UNASSIGNED = "待归章"
_QUESTION_TYPES = {
    "choice": "选择题", "blank": "填空题", "definition": "名词解释",
    "short": "简答题", "written": "论述题", "calculation": "计算题", "other": "其他题型",
}
_TYPE_GROUPS = {
    "single": "choice", "multiple": "choice", "choice": "choice",
    "blank": "blank", "definition": "definition", "short": "short",
    "written": "written", "calculation": "calculation", "judgment": "other", "case": "other",
}


def _original_question_type(item):
    original = str(item.get("type") or "").strip()
    if not original and (item.get("options") or item.get("option_pieces")):
        return "choice"
    return layout.section(original)[1] if original not in _TYPE_GROUPS else original


def _question_type(item):
    return _TYPE_GROUPS.get(_original_question_type(item), "other")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _signature(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))


def _sources(conn):
    docs = []
    for row in conn.execute("SELECT d.id,d.title,d.path,d.abs_path,d.role,d.corpus,d.content_hash,d.n_chunks,"
                            "EXISTS(SELECT 1 FROM pdf_question_material m WHERE m.doc_id=d.id "
                            "AND m.source_hash=d.content_hash) AS pdf_material_ready FROM documents d "
                            "WHERE d.n_chunks>0 AND d.status IN ('ok','partial')"):
        doc = dict(row)
        folder = db.raw_folder(doc["path"])
        if not folder and doc["abs_path"]:
            folder = ingest.material_folder(Path(doc["abs_path"]))
        kind = ("exam" if folder in ingest.EXAM_FOLDERS else
                {"教材": "textbook", "课件": "courseware"}.get(folder))
        if not kind and doc["corpus"] == "main" and folder != "学习笔记":
            kind = doc["role"]
        if kind in _LABELS:
            docs.append({**doc, "kind": kind, "category": _LABELS[kind]})
    return sorted(docs, key=lambda d: (_PRIORITY[d["kind"]], d["title"], d["id"]))


def _chapter_heading(value):
    heading = textbook._CHAPTER_LINE.fullmatch(str(value or "").strip())
    if heading:
        return textbook._cn_to_int(heading[1]), heading[2].strip()
    return None


def _catalog(conn, docs, *, log_dir=None):
    chapters, mapping, defaults = {}, {}, {}
    names = {}
    for doc in docs:
        ident = doc["id"]
        listed = {}
        for row in conn.execute("SELECT id,heading_path FROM chunks WHERE doc_id=? ORDER BY ord,id", (ident,)):
            for crumb in str(row["heading_path"] or "").split(">")[1:]:
                heading = _chapter_heading(crumb)
                if heading:
                    listed.setdefault(heading, []).append(row["id"])
                    break
        titled = _chapter_heading(doc["title"]) if not listed and doc["kind"] != "textbook" else None
        if titled:
            listed[titled] = []
        for (no, title), ids in listed.items():
            label = f"第 {no} 章 {title}".strip()
            matches = names.get(_norm(title), []) if title else []
            own = f"{ident}:{no}"
            key = matches[0] if doc["kind"] != "textbook" and len(matches) == 1 else own
            if key == own:
                chapters[key] = {"key": key, "label": label, "source": doc["title"]}
            if title and doc["kind"] == "textbook":
                names.setdefault(_norm(title), []).append(key)
            mapping.update((block, key) for block in ids)
            if titled:
                defaults[ident] = key
    if any(doc["kind"] == "courseware" for doc in docs):
        links = deck_chapter._read(deck_chapter._path(log_dir))
        by_id = {str(d["id"]): d for d in docs if d["kind"] == "textbook"}
        for doc in docs:
            if doc["kind"] != "courseware":
                continue
            link = links.get(str(doc["id"]))
            if isinstance(link, dict) and link.get("deck_path") == doc["path"]:
                book = by_id.get(str(link.get("book_id")), {})
                key = f'{book.get("id")}:{link.get("chapter")}'
                if key in chapters and book.get("path") == link.get("book_path"):
                    defaults[doc["id"]] = key
    if share_content.has_table(conn, "question_bank_items"):
        own_ids = {doc["id"]: doc for doc in docs}
        for row in conn.execute("""SELECT DISTINCT q.doc_id,q.chapter,json_extract(q.payload,'$.chapter_label') label
            FROM question_bank_items q JOIN documents d ON d.id=q.doc_id AND q.source_hash=d.content_hash
            WHERE q.chapter<>'' AND json_extract(q.payload,'$.fidelity') IS NOT NULL"""):
            if row["chapter"] not in chapters and row["doc_id"] in own_ids and row["label"]:
                chapters[row["chapter"]] = {"key":row["chapter"], "label":row["label"],
                                            "source":own_ids[row["doc_id"]]["title"]}
    return chapters, mapping, defaults


def _windows(conn, doc_id, material):
    rows = conn.execute("SELECT id,source_ref,heading_path,text FROM chunks WHERE doc_id=? ORDER BY ord,id",
                        (doc_id,))
    originals = []
    for row in rows:
        text = str(row["text"] or "").split(ingest.PAGE_CHUNK_IMAGE_HEAD, 1)[0].strip()
        if text and not str(row["source_ref"] or "").endswith("· 图"):
            originals.append({"id": row["id"], "ref": row["source_ref"] or "",
                              "heading": row["heading_path"] or "", "text": text})
    part, size, previous = [], 0, None
    for row in layout.regions(originals, material):
        local_answer = row["mode"] == "answers" and layout.local_keys([row])[1]
        group = (row["mode"], row["scope"], local_answer)
        if part and group != previous:
            yield part
            part, size = [], 0
        previous = group
        text = row["text"]
        for start in range(0, len(text), 2800):
            fragment = text[start:start+3100]
            if part and size + len(fragment) > 3500:
                yield part
                prior = part[-1]
                part = [] if prior["id"] == row["id"] else [{**prior, "text": prior["text"][-300:]}]
                size = sum(len(p["text"]) for p in part)
            part.append({**row, "text": fragment})
            size += len(fragment)
            if start + len(fragment) == len(text):
                break
    if part:
        yield part


def _item_key(item):
    return (_norm(item["stem"]), tuple(_norm(o) for o in item["options"]))


_EXAM_DATA = ("question_exam_tag_job_item", "question_exam_tag_job", "question_exam_tag_diagnostic",
              "question_exam_tag_cache", "question_exam_tag_outline", "question_exam_tag")
_EXTRACTION_DATA = ("question_exam_reference_answer", "question_bank_alias",
                    "question_bank_cache", "question_bank_items")


def clear_data(conn, subject, payload):
    """Clear derived data in this subject's database as one transaction."""
    scope = payload.get("scope")
    if scope not in ("questions", "exam_tags"):
        raise ValueError("请选择要清除的题库数据")
    tables = _EXAM_DATA + (_EXTRACTION_DATA if scope == "questions" else ())
    existing = [table for table in tables if share_content.has_table(conn, table)]

    def counts():
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                if table in existing else 0 for table in tables}

    if payload.get("dry_run") is True:
        return {"ok": True, "counts": counts()}
    if payload.get("confirmed") is not True or not isinstance(payload.get("expected"), dict):
        raise ValueError("请先查看数量并确认清除")

    with conn:
        conn.execute("BEGIN IMMEDIATE")
        current = counts()
        if current != payload["expected"]:
            raise ValueError("题库数据已变化，请重新查看数量并确认")
        for table in existing:
            if current[table]:
                conn.execute(f"DELETE FROM {table}")
        if any(current.values()):
            db.bump_data_revision(conn)
    return {"ok": True, "deleted": current}


def _active_query(conn):
    alias = question_bank_repair.hidden_clause(conn, "q.id")
    return f"""WITH active AS (
            SELECT q.id,q.rowid AS seq,q.payload,q.doc_id,d.title,d.content_hash,d.extra,
                CASE WHEN q.manual_chapter OR q.chapter <> '' THEN q.chapter
                     ELSE COALESCE((
                         SELECT other.id || ':' || json_extract(q.payload,'$.portable_chapter.chapter')
                         FROM documents other
                         WHERE 'content:' || other.content_hash = json_extract(q.payload,'$.portable_chapter.key')
                         LIMIT 1
                     ), '') END AS chapter
            FROM question_bank_items q JOIN documents d ON d.id=q.doc_id AND d.content_hash=q.source_hash
            WHERE {alias}
        ) """


def _visible_rows(conn, chapter, chapters, ident=None, *, source_id=None, course_scope=None):
    if chapter is not None and chapter and chapter not in chapters:
        raise ValueError("章节已变化，请重新选择")
    where, params = "", []
    if chapter is not None:
        where = "chapter=?" if chapter else "chapter NOT IN (SELECT value FROM json_each(?))"
        params.append(chapter or _json(list(chapters)))
    if ident is not None:
        where = (where + " AND " if where else "") + "id=?"
        params.append(ident)
    if source_id is not None:
        where = (where + " AND " if where else "") + "doc_id=?"
        params.append(source_id)
    if course_scope is not None:
        where = (where + " AND " if where else "") + (
            "(chapter IN (SELECT value FROM json_each(?)) OR doc_id IN (SELECT value FROM json_each(?)))"
        )
        params.extend(_json(sorted(values)) for values in course_scope)
    query = _active_query(conn) + "SELECT * FROM active" + (" WHERE " + where if where else "") + " ORDER BY seq"
    items = []
    for row in conn.execute(query, params):
        item = json.loads(row["payload"])
        group = row["chapter"] if row["chapter"] in chapters else ""
        items.append({**item, "id": row["id"], "title": row["title"], "doc_id": row["doc_id"],
                      "share_item_id": share_content.question_id(row, item),
                      "chapter": group, "chapter_name": chapters[group]["label"] if group else _UNASSIGNED})
    return items


def exam_items(conn, chapter=None, ident=None):
    if not share_content.has_table(conn, "question_bank_items"):
        return []
    if ident and question_bank_repair.has_aliases(conn):
        duplicate = conn.execute("SELECT canonical_id FROM question_bank_alias WHERE question_id=?", (ident,)).fetchone()
        if duplicate:
            ident = duplicate[0]
    chapters, _, _ = _catalog(conn, _sources(conn))
    return _visible_rows(conn, chapter, chapters, ident)


def view(conn, chapter, offset, tags=(), *, source_id=None, question_type=None):
    if source_id is not None and (type(source_id) is not int or source_id <= 0):
        raise ValueError("请选择有效的资料来源")
    if question_type not in (None, "auto", *_QUESTION_TYPES):
        raise ValueError("请选择有效的题型")
    docs = _sources(conn)
    chapters, _, _ = _catalog(conn, docs)
    sources = [{key:doc[key] for key in ("id","title","category")} |
               {"local_pdf":pdf_fidelity.use_for_doc(doc),
                "pdf_material_ready":bool(doc["pdf_material_ready"])} for doc in docs]
    result = {"sources": sources, "browse_sources": [], "groups": [], "chapters": list(chapters.values()), "items": []}
    if not share_content.has_table(conn, "question_bank_items"):
        return result

    categories = {doc["id"]: doc["category"] for doc in docs}
    priorities = {doc["id"]: _PRIORITY[doc["kind"]] for doc in docs}
    browse_sources, counts = {}, Counter()
    for row in conn.execute(_active_query(conn) +
                            "SELECT doc_id,title,extra,chapter,count(*) AS n FROM active GROUP BY doc_id,chapter"):
        doc_id = row["doc_id"]
        source = browse_sources.setdefault(doc_id, {"id": doc_id, "title": row["title"], "count": 0,
                                                    "category": categories.get(doc_id) or share_content.document_extra(dict(row)).get("category") or "资料"})
        source["count"] += row["n"]
        if source_id is None or source_id == doc_id:
            key = row["chapter"] if row["chapter"] in chapters else ""
            counts[key] += row["n"]
    result["browse_sources"] = sorted(browse_sources.values(), key=lambda source: (
        priorities.get(source["id"], len(_PRIORITY)), source["title"] or "", source["id"]))
    result["groups"] = [{**c, "count": counts[k]} for k, c in chapters.items() if counts[k]]
    if counts[""]:
        result["groups"].append({"key": "", "label": _UNASSIGNED, "source": "", "count": counts[""]})
    if chapter is None:
        return result

    all_chapters = chapter == "all-chapters"
    items = _visible_rows(conn, None if all_chapters else chapter, chapters, source_id=source_id)
    result.update(_question_page(conn, items, offset, tags, question_type, all_chapters=all_chapters))
    return result


def _practice_kind(item):
    section = (item.get("coach_workbook") or {}).get("section_type")
    specific = {"single_choice": "single", "multiple_choice": "multiple", "true_false": "judgment",
                "matching": "single", "comparison": "single"}
    return specific.get(section) or _original_question_type(item) or _question_type(item)


def _question_page(conn, items, offset, tags, question_type, *, all_chapters=False, practice=False):
    from . import question_exam_tags

    question_exam_tags.decorate(conn, items)
    result = {"exam_distribution": question_exam_tags.distribution(items, by_chapter=all_chapters)}
    if tags:
        items = [item for item in items if item["exam_tag"]["status"] == "done" and item["exam_tag"]["tag"] in tags]
    labels = _QUESTION_TYPES
    if practice:
        labels = {**_QUESTION_TYPES, "judgment": "判断题", "case": "案例分析题"}
        for item in items:
            item["practice_kind"] = _practice_kind(item)
            item["question_type"] = (item["practice_kind"] if item["practice_kind"] in ("judgment", "case")
                                     else _question_type(item))
    typed = [(item, item["question_type"] if practice else _question_type(item)) for item in items]
    type_counts = Counter(kind for _, kind in typed)
    selected = question_type
    if question_type == "auto":
        selected = next((kind for kind in _QUESTION_TYPES if type_counts[kind]), None)
    result["question_types"] = [{"key": kind, "label": label, "count": type_counts[kind]}
                                for kind, label in labels.items()
                                if type_counts[kind] or selected == kind or (not practice and kind != "other")]
    result["selected_type"] = selected
    if selected:
        items = [item for item, kind in typed if kind == selected]
    offset = max(0, offset)
    page_size = 40
    if practice:
        page_size = 1
        offset = min(offset, max(len(items) - 1, 0))
        result["offset"] = offset
    result.update(items=items[offset:offset+page_size], filtered_count=len(items))
    return result


def assign(conn, ident, chapter):
    chapters, _, _ = _catalog(conn, _sources(conn))
    if not isinstance(chapter, str) or (chapter and chapter not in chapters):
        raise ValueError("请选择有效章节")
    with conn:
        count = conn.execute("UPDATE question_bank_items SET chapter=?,manual_chapter=1 WHERE id=?", (chapter, ident)).rowcount
        if not count:
            raise ValueError("题目已变化，请刷新")
        if share_content.has_table(conn, "question_exam_tag"):
            conn.execute("UPDATE question_exam_tag SET input_hash='' WHERE question_id=? AND chapter_key IS NULL AND locked=0",
                         (ident,))
    return {"ok": True}
