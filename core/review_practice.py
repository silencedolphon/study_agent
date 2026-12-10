"""Read the existing question bank in the scope of a review course."""
from __future__ import annotations

import json
import os

from . import config, ingest, question_bank, review_selftest, share_content


def _path_key(value):
    return os.path.normcase(value.replace("\\", "/"))


def _course_scope(conn, course, docs, chapters, mapping, defaults):
    root = config.RAW_DIR.resolve()
    files = {file: (root / file).resolve() for file in course["files"]}
    files = {file: path for file, path in files.items() if path.is_relative_to(root)}
    paths = {_path_key(ingest._rel(path)) for path in files.values()}
    decks = [doc for doc in docs if doc["kind"] == "courseware" and _path_key(doc["path"]) in paths]
    source_ids = {doc["id"] for doc in decks}
    # The coach can attach extracted questions to an original before it is indexed.
    originals = {_path_key("coach-source/" + file): _path_key(str(path)) for file, path in files.items()}
    source_ids.update(row["id"] for row in conn.execute(
        "SELECT id,path,abs_path FROM documents WHERE status='coach_raw' AND corpus='coach_raw'"
    ) if originals.get(_path_key(row["path"])) == _path_key(row["abs_path"]))
    keys = set(course["chapters"])
    keys.update(defaults[ident] for ident in source_ids if ident in defaults)
    if source_ids:
        keys.update(mapping.get(row[0]) for row in conn.execute(
            "SELECT id FROM chunks WHERE doc_id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(source_ids)),)
        ) if row[0] in mapping)
    if share_content.has_table(conn, "share_chapter_links"):
        for deck in decks:
            row = conn.execute("SELECT target FROM share_chapter_links WHERE doc_id=? AND source_hash=?",
                               (deck["id"], deck["content_hash"])).fetchone()
            if row:
                keys.add(share_content._local_chapter(conn, json.loads(row[0]), deck))
    return keys.intersection(chapters), source_ids


def view(conn, course_id, offset, question_type=None, tag=None):
    if question_type not in (None, "", *question_bank._QUESTION_TYPES, "judgment", "case"):
        raise ValueError("请选择有效的题型")
    if tag and len(tag) > 50:
        raise ValueError("考点筛选无效")
    course = review_selftest._course(conn, course_id)
    items = []
    if share_content.has_table(conn, "question_bank_items"):
        docs = question_bank._sources(conn)
        chapters, mapping, defaults = question_bank._catalog(conn, docs)
        scope = _course_scope(conn, course, docs, chapters, mapping, defaults)
        if any(scope):
            items = question_bank._visible_rows(conn, None, chapters, course_scope=scope)
    return question_bank._question_page(conn, items, offset, (tag,) if tag else (), question_type or None, practice=True)
