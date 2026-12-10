"""Conservative consolidation and recovery of question-bank answer evidence."""
from __future__ import annotations

import json
from collections import defaultdict
from itertools import combinations

from . import question_bank_layout as layout


_SCHEMA = """CREATE TABLE IF NOT EXISTS question_bank_alias (
    question_id TEXT PRIMARY KEY REFERENCES question_bank_items(id) ON DELETE CASCADE,
    canonical_id TEXT NOT NULL REFERENCES question_bank_items(id) ON DELETE CASCADE,
    CHECK(question_id<>canonical_id)
)"""


def has_aliases(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='question_bank_alias'").fetchone() is not None


def hidden_clause(conn, id_expr):
    return f"NOT EXISTS (SELECT 1 FROM question_bank_alias a WHERE a.question_id={id_expr})" if has_aliases(conn) else "1"


def link_alias(conn, duplicate_id, canonical_id):
    conn.execute("UPDATE question_bank_alias SET canonical_id=? WHERE canonical_id=?", (canonical_id, duplicate_id))
    conn.execute("INSERT INTO question_bank_alias VALUES(?,?)", (duplicate_id, canonical_id))


def _references(*groups):
    return list({(r.get("chunk_id"), r.get("ref")): r
                 for group in groups for r in (group or []) if isinstance(r, dict)}.values())


def _evidence(conn, doc_id, material, scope):
    from . import question_bank as bank

    answers = []
    for part in bank._windows(conn, doc_id, material):
        if part[0]["mode"] == "answers" and part[0]["scope"] == scope:
            entries, complete = layout.local_keys(part)
            answers.extend(entries if complete else layout.numbered_answers(part))
    cached = conn.execute("SELECT payload FROM question_bank_cache WHERE doc_id=?", (doc_id,))
    chunks = {r["id"]: bank._norm(r["text"]) for r in conn.execute("SELECT id,text FROM chunks WHERE doc_id=?", (doc_id,))}
    for row in cached:
        for entry in json.loads(row[0]).get("answers", []):
            if entry.get("scope") != scope:
                continue
            refs = [ref.get("chunk_id") for ref in entry.get("answer_refs") or [] if isinstance(ref, dict)]
            answer = bank._norm(entry.get("answer"))
            if refs and answer and all(ident in chunks for ident in refs) and answer in "".join(chunks[ident] for ident in refs):
                answers.append(entry)
    return answers


def _equivalent(left, right):
    from . import question_bank as bank

    left_stem, right_stem = bank._norm(left.get("stem")), bank._norm(right.get("stem"))
    left_options = {bank._norm(x) for x in (left.get("options") or [])}
    right_options = {bank._norm(x) for x in (right.get("options") or [])}
    if not (left_options <= right_options or right_options <= left_options):
        return False
    if left_stem and left_stem == right_stem:
        return True
    short, long = sorted(((left_stem, left), (right_stem, right)), key=lambda pair: len(pair[0]))
    return (len(short[0]) >= 18 and long[0].startswith(short[0])
            and (short[1].get("incomplete") or not short[0].endswith(("？", "?", "。", ".", "！", "!"))))


def repair_document(conn, doc_id, scope, answers=(), *, scan=False, material=""):
    """Link evidence to canonical rows, leaving the old records available through aliases."""
    from . import question_bank as bank

    if not scope:
        return {"duplicates": 0, "recovered": 0}
    conn.execute(_SCHEMA)
    has_tags = conn.execute("SELECT 1 FROM sqlite_master WHERE name='question_exam_tag'").fetchone()
    hidden = hidden_clause(conn, "q.id")
    query = f"""SELECT q.id,q.chapter,q.manual_chapter,q.payload,
                       {"COALESCE(t.locked,0)" if has_tags else "0"} locked,
                       {"COALESCE(t.source,'')" if has_tags else "''"} tag_source
                FROM question_bank_items q JOIN documents d ON d.id=q.doc_id AND d.content_hash=q.source_hash
                {"LEFT JOIN question_exam_tag t ON t.question_id=q.id" if has_tags else ""}
                WHERE q.doc_id=? AND json_extract(q.payload,'$.scope')=?
                AND json_extract(q.payload,'$.fidelity') IS NULL AND {hidden} ORDER BY q.rowid"""
    active = [(dict(r), json.loads(r["payload"])) for r in conn.execute(query, (doc_id, scope))]
    numbering = defaultdict(list)
    for row, item in active:
        number = str(item.get("number") or "")
        if number and item.get("type"):
            numbering[item["type"], number].append((row, item))
    duplicates = set()
    for group in numbering.values():
        if len(group) < 2 or not all(_equivalent(left[1], right[1]) for left, right in combinations(group, 2)):
            continue
        # Conflicting answers, manual chapters or hand-edited tags require review.
        if (len({bank._norm(item["answer"]) for _, item in group if item.get("answer")}) > 1
                or len({row["chapter"] for row, _ in group if row["manual_chapter"]}) > 1
                or sum(row["tag_source"] == "manual" for row, _ in group) > 1):
            continue
        rank = lambda pair: (len(bank._norm(pair[1].get("stem"))), len(pair[1].get("options") or []),
                             not pair[1].get("incomplete"))
        keep, keep_item = max(group, key=lambda pair: (pair[0]["locked"], pair[0]["tag_source"] == "manual",
                                                       pair[0]["manual_chapter"], rank(pair)))
        _, best = max(group, key=rank)
        rich_options = max((item.get("options") or [] for _, item in group), key=len)
        answered = next((item for _, item in group if item.get("answer")), None)
        identity = {key: keep_item[key] for key in ("source_tag", "share_source_id", "portable_chapter") if key in keep_item}
        keep_item.update({**best, **identity, "options": rich_options,
                          "refs": _references(*(item.get("refs") for _, item in group))})
        if answered:
            keep_item.update(answer=answered["answer"],
                             answer_refs=_references(*(item.get("answer_refs") for _, item in group if item.get("answer"))))
        for row, _ in group:
            if row["id"] == keep["id"]:
                continue
            link_alias(conn, row["id"], keep["id"])
            duplicates.add(row["id"])
        conn.execute("UPDATE question_bank_items SET payload=? WHERE id=?", (bank._json(keep_item), keep["id"]))

    visible = [(row, item) for row, item in active if row["id"] not in duplicates]
    missing = {row["id"] for row, item in visible if not item.get("answer")}
    evidence = list(answers)
    if scan and missing:
        evidence.extend(_evidence(conn, doc_id, material, scope))
    if evidence:
        layout.link_answers([item for _, item in visible], evidence)
    recovered = 0
    for row, item in visible:
        if row["id"] in missing and item.get("answer"):
            conn.execute("UPDATE question_bank_items SET payload=? WHERE id=?", (bank._json(item), row["id"]))
            recovered += 1
    return {"duplicates": len(duplicates), "recovered": recovered}


def repair_selection(conn, chapter=None, ident=None):
    from . import question_bank as bank

    selected = bank.exam_items(conn, chapter, ident)
    docs = {doc["id"]: doc["kind"] for doc in bank._sources(conn)}
    scopes = {(item["doc_id"], item.get("scope", "")) for item in selected}
    result = {"duplicates": 0, "recovered": 0}
    for doc_id, scope in sorted(scopes):
        report = repair_document(conn, doc_id, scope, scan=True, material=docs.get(doc_id, ""))
        for key in result:
            result[key] += report[key]
    return result
