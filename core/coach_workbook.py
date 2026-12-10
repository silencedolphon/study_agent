"""Physical-page plans and stable printed identities for workbook extraction."""
from functools import lru_cache
from pathlib import Path
import json
import re
import unicodedata

from core import coach_answer_span, coach_question_audit, coach_question_pages, db, question_bank, question_bank_repair

TYPES = {"single_choice": "choice", "multiple_choice": "choice", "matching": "choice", "comparison": "choice",
         "terminology": "definition", "fill_blank": "blank", "true_false": "judgment",
         "short_answer": "short", "calculation": "calculation"}
_PRINTED = re.compile(r"(?m)^[ \t]*(\d+)\s*[-–—]\s*(\d+)(?:[.、:)]\s*|[ \t]+)")
_NEXT_SECTION = re.compile(r"(?m)^[ \t]*(?:[一二三四五六七八九十]+、|[\[【]\s*\d+\s*[-–—]\s*\d+)")


def question_passage(pages, chapter, number):
    text = unicodedata.normalize("NFKC", "\n".join(pages))
    markers = list(_PRINTED.finditer(text))
    for i, marker in enumerate(markers):
        if (int(marker[1]), int(marker[2])) == (chapter, number):
            end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
            section = _NEXT_SECTION.search(text, marker.end(), end)
            return text[marker.end():section.start() if section else end]
    return ""


@lru_cache(maxsize=1)
def layouts():
    path = Path(__file__).parent / "prompts/workbook-layouts-v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def known_layout(path, version):
    return layouts().get(coach_question_pages._pdf_digest(path, version))


def title_key(name):
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"^第\s*[\d一二三四五六七八九十百]+\s*章\s*", "", name)
    # Keep Latin symbols within a Chinese term, but drop a trailing translation.
    name = re.sub(r"(?<=[\u3400-\u9fff])\s+[A-Za-z].{3,}$", "", name)
    return re.sub(r"[^\w]|_", "", name).casefold()


def targets(chapter, catalog):
    key = title_key(chapter["title"])
    return [c for c in catalog.values() if key and title_key(c["label"]) == key]


def scout(path, version, db_path):
    """Offer locally found chapter/page anchors, with uncertain scopes left unconfirmed."""
    index = coach_question_pages.pdf_index(path, version, db_path=db_path)
    names = {number: title for number, title in index.headings.values() if title_key(title)}
    chapters = []
    for number, title in sorted(names.items()):
        scoped = [page for page, heading in index.headings.items() if heading[0] == number]
        roles = index.candidates(number, title, (min(scoped), max(scoped)))
        question_pages = sorted(page for page, kinds in roles.items() if "questions" in kinds)
        answer_pages = sorted(page for page, kinds in roles.items() if "answers" in kinds
                              and index.headings.get(page, (None,))[0] == number)
        if question_pages:
            chapters.append({"number": number, "title": title, "questions": question_pages,
                             "answers": answer_pages, "sections": []})
    return {"name": path.name, "numbering": "detected", "chapters": chapters}


def expected(chapter):
    return {(section["key"], number) for section in chapter["sections"]
            for number in range(section["first"], section["last"] + 1)}


def printed_number(raw, chapter, numbering):
    if not isinstance(raw, str):
        raise ValueError("请按原书填写印刷题号。")
    value = unicodedata.normalize("NFKC", raw).strip()
    pattern = r"(\d+)\s*[-–—]\s*(\d+)" if numbering == "chapter" else r"(\d+)"
    match = re.fullmatch(pattern, value)
    if not match or (numbering == "chapter" and int(match[1]) != chapter):
        raise ValueError("印刷题号与原书编号规则不符。")
    return int(match[2] if numbering == "chapter" else match[1])


def item_key(item):
    return (item["section"], item["number"])


def rows(conn, path, digest):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='question_bank_items'").fetchone():
        return []
    has_tags = conn.execute("SELECT 1 FROM sqlite_master WHERE name='question_exam_tag'").fetchone()
    return [
        {**json.loads(row["payload"]), "id": row["id"], "chapter": row["chapter"],
         "manual_chapter": row["manual_chapter"], "_manual_tag": bool(row["manual_tag"])}
        for row in conn.execute(f"""SELECT q.id,q.chapter,q.manual_chapter,q.payload,
          {"COALESCE(t.locked,0) OR t.source='manual'" if has_tags else "0"} manual_tag
          FROM question_bank_items q JOIN documents d ON d.id=q.doc_id
          {"LEFT JOIN question_exam_tag t ON t.question_id=q.id" if has_tags else ""}
          WHERE d.abs_path=? AND q.source_hash=? AND {question_bank_repair.hidden_clause(conn, 'q.id')}
          ORDER BY q.rowid""", (str(path), digest))
    ]


def _same_original(row, item, destination, mode):
    if row.get("coach_workbook") or row.get("number") != item["number"] or row.get("type") != item["type"]:
        return False
    if mode != "chapter" and row["chapter"] != destination:
        return False
    old_refs = row.get("coach_refs")
    if not old_refs:
        return False
    old, new = old_refs[0], item["coach_refs"][0]
    return (old["start"] <= new["end"] and new["start"] <= old["end"]
            and coach_question_audit.stem_key(row["stem"]) == coach_question_audit.stem_key(item["stem"])
            and question_bank_repair._equivalent(row, item))


def save(task, conn):
    conn.executescript(question_bank._SCHEMA)
    conn.execute(question_bank_repair._SCHEMA)
    source = task.sources["f1"]
    digest = task.question_indexes["f1"].digest
    original_chapter = task.workbook["chapter"]["number"]
    mode = task.workbook["numbering"]
    with conn:
        doc_id, chunk_id = task._anchor(conn, source, digest)
        previous = rows(conn, source["path"], digest)
        canonical = {item_key(meta): row for row in previous if (meta := row.get("coach_workbook"))
                     and meta["chapter"] == original_chapter and meta["file_hash"] == digest}
        added = updated = unchanged = merged = 0
        aliases = set()
        for item in task.staged:
            meta = item["coach_workbook"]
            key = item_key(meta)
            prior = canonical.get(key)
            same = [row for row in previous if row["id"] not in aliases and _same_original(row, item, task.chapter, mode)]
            if prior is None:
                prior = max(same, key=lambda row: (row["_manual_tag"], bool(row["manual_chapter"]),
                            bool(row.get("answer") and row.get("coach_answer_refs"))), default=None)
            if prior is not None:
                private = ("id", "chapter", "manual_chapter", "_manual_tag")
                replacement = {**{k: v for k, v in prior.items() if k not in private}, **item}
                if (coach_answer_span.preserve_verified_answer(prior, item)
                        or not item.get("answer") and prior.get("answer") and prior.get("coach_answer_refs")):
                    for field in coach_answer_span.ANSWER_FIELDS:
                        if field in prior:
                            replacement[field] = prior[field]
                    previous_status = (prior.get("coach_workbook") or {}).get("answer_status", "found")
                    replacement["answer_status"] = previous_status
                    replacement["coach_workbook"] = {**replacement["coach_workbook"], "answer_status": previous_status}
                chapter = prior["chapter"] if prior["manual_chapter"] else task.chapter
                for duplicate in same:
                    old_answer = duplicate.get("answer")
                    answer_matches = not old_answer or question_bank._norm(old_answer) == question_bank._norm(replacement["answer"])
                    if (duplicate["id"] != prior["id"] and not duplicate["_manual_tag"]
                            and (not duplicate["manual_chapter"] or duplicate["chapter"] == chapter) and answer_matches):
                        question_bank_repair.link_alias(conn, duplicate["id"], prior["id"])
                        aliases.add(duplicate["id"])
                        merged += 1
                if chapter == prior["chapter"] and all(prior.get(k) == v for k, v in replacement.items()):
                    unchanged += 1
                    continue
                conn.execute("UPDATE question_bank_items SET chapter=?,payload=? WHERE id=?",
                             (chapter, json.dumps(replacement, ensure_ascii=False), prior["id"]))
                prior.update(replacement)
                updated += 1
            else:
                ident = "workbook-" + db.sha256_text(json.dumps([source["file"], digest, original_chapter, *key]))
                conn.execute("INSERT INTO question_bank_items VALUES(?,?,?,?,?,0,?)",
                             (ident, doc_id, chunk_id, digest, task.chapter, json.dumps(item, ensure_ascii=False)))
                added += 1
        if added or updated or merged:
            db.bump_data_revision(conn)
    return (f"原书第 {original_chapter} 章新增 {added} 道，更新 {updated} 道，"
            f"合并 {merged} 道已确认的旧重复题，跳过 {unchanged} 道重复原题。")
