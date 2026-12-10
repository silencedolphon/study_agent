"""Portable chapter coach outputs carried by document share packages."""
from __future__ import annotations

import json
import re
from collections import defaultdict

from . import db, share_content


SECTION_KINDS = {
    "lecture": "coach_lecture_point",
    "memory": "coach_memory",
    "terms": "coach_terms",
    "exam": "coach_exam",
    "selftest": "coach_selftest",
}
OUTPUT_KINDS = {"lecture", "terms", "exam", "selftest"}
_SOURCE_ORDER = "share_source_order"


def _section_kind(output_kind, section):
    kind = section.get("section_kind", output_kind)
    return SECTION_KINDS.get(kind) if isinstance(kind, str) else None


def _exact_reference(conn, chunk_id):
    if type(chunk_id) is not int or not 0 < chunk_id < 2**63:
        return None
    row = conn.execute(
        "SELECT d.content_hash source,c.ord,c.source_ref ref,c.text FROM chunks c "
        "JOIN documents d ON d.id=c.doc_id WHERE c.id=?", (chunk_id,),
    ).fetchone()
    if row:
        return {"source": row["source"], "ord": row["ord"], "ref": row["ref"],
                "text_hash": db.sha256_text(row["text"])}
    return None


def _portable_section(conn, section):
    payload = {key: value for key, value in section.items() if key != _SOURCE_ORDER}
    payload["refs"] = []
    for ref in section.get("refs") or []:
        copy = dict(ref)
        chunk_ids = copy.pop("chunk_ids", [])
        if chunk_ids or "share_chunk_refs" in copy:
            copy["share_chunk_refs"] = copy.get("share_chunk_refs") or [
                exact for chunk_id in chunk_ids if (exact := _exact_reference(conn, chunk_id))
            ]
        payload["refs"].append(copy)
    return payload


def _section_chunks(conn, doc_id):
    chunks = defaultdict(list)
    for row in conn.execute(
        "SELECT id,topic,source_ref FROM chunks WHERE doc_id=? ORDER BY ord,id", (doc_id,),
    ):
        topic = re.fullmatch(r"coach:(\d+)", row["topic"] or "")
        if topic:
            chunks[int(topic[1])].append(row["id"])
            continue
        number = re.fullmatch(r"讲义节\s*([1-9]\d*)", row["source_ref"] or "")
        if number:
            chunks[int(number[1]) - 1].append(row["id"])
    return chunks


def inventory(conn, doc):
    from . import study_coach

    if not study_coach.db_has_outputs(conn):
        return []
    outputs = conn.execute(
        "SELECT chapter,kind,title,payload FROM study_coach_outputs WHERE document_id=? ORDER BY kind",
        (doc["id"],),
    ).fetchall()
    if not outputs:
        return []
    chunks = _section_chunks(conn, doc["id"])
    provenance = share_content.document_extra(doc).get("share_coach_chapter")
    records = []
    for output in outputs:
        if output["kind"] not in OUTPUT_KINDS:
            continue
        chapter = provenance or share_content._portable_chapter(conn, output["chapter"])
        for index, section in enumerate(json.loads(output["payload"])):
            kind = _section_kind(output["kind"], section)
            if not kind:
                continue
            position = section.get(_SOURCE_ORDER, index)
            point_id = study_coach.point_id(section)
            records.append(share_content._record(
                doc, kind, [output["kind"], position, point_id], section["title"],
                point_id=point_id, output_kind=output["kind"], output_title=output["title"],
                chapter=chapter, position=position, payload=_portable_section(conn, section),
                chunk_ids=chunks[index],
            ))
    return records


def _valid_chapter(chapter):
    return (isinstance(chapter, dict) and isinstance(chapter.get("key"), str)
            and chapter["key"].startswith("content:") and len(chapter["key"]) <= 264
            and type(chapter.get("chapter")) is int and 0 < chapter["chapter"] < 2**63)


def _local_chapter(conn, doc, chapter, kind):
    if _valid_chapter(chapter):
        book = share_content.by_source(conn, chapter)
        if book and conn.execute("SELECT role FROM documents WHERE id=?", (book["id"],)).fetchone()[0] == "textbook":
            key = f"{book['id']}:{chapter['chapter']}"
            if not conn.execute(
                "SELECT 1 FROM study_coach_outputs WHERE chapter=? AND kind=?", (key, kind),
            ).fetchone():
                return key
        grouped = conn.execute(
            "SELECT c.chapter FROM study_coach_outputs c JOIN documents d ON d.id=c.document_id "
            "WHERE c.chapter LIKE 'shared-%' "
            "AND json_extract(d.extra,'$.share_coach_chapter.key')=? "
            "AND json_extract(d.extra,'$.share_coach_chapter.chapter')=? "
            "AND NOT EXISTS (SELECT 1 FROM study_coach_outputs used WHERE used.chapter=c.chapter AND used.kind=?) "
            "ORDER BY c.document_id LIMIT 1",
            (chapter["key"], chapter["chapter"], kind),
        ).fetchone()
        if grouped:
            return grouped["chapter"]
    return f"shared-{doc['id']}"


def _valid_record(record):
    payload = record.get("payload")
    if not isinstance(payload, dict) or not all(isinstance(payload.get(key), str) for key in ("title", "body")):
        return False
    refs = payload.get("refs")
    kind = record.get("output_kind")
    position = record.get("position")
    chunks = record.get("chunk_ids")
    point_id = record.get("point_id")
    return (
        isinstance(kind, str) and kind in OUTPUT_KINDS and _section_kind(kind, payload) == record["kind"]
        and isinstance(point_id, str) and re.fullmatch(r"coach-[0-9a-f]{32}", point_id) is not None
        and isinstance(record.get("output_title"), str) and type(position) is int and 0 <= position < 2**63
        and isinstance(refs, list) and all(isinstance(ref, dict) for ref in refs)
        and isinstance(payload.get("outline", []), list)
        and (payload.get("slide") is None or isinstance(payload["slide"], dict))
        and (payload.get("section_kind") != "memory" or isinstance(payload.get("scope"), str))
        and isinstance(chunks, list) and all(type(chunk) is int for chunk in chunks)
        and (record.get("chapter") is None or _valid_chapter(record["chapter"]))
    )


def _local_section(conn, record):
    payload = {**record["payload"], _SOURCE_ORDER: record["position"], "share_point_id": record["point_id"]}
    payload["refs"] = []
    for ref in record["payload"]["refs"]:
        copy = {key: value for key, value in ref.items() if key != "chunk_ids"}
        portable = copy.get("share_chunk_refs")
        if isinstance(portable, list):
            refs = [
                item for item in portable
                if isinstance(item, dict) and type(item.get("ord")) is int and 0 <= item["ord"] < 2**63
                and isinstance(item.get("source"), str) and isinstance(item.get("text_hash"), str)
                and "ref" in item and isinstance(item["ref"], (str, type(None)))
            ]
            copy["share_chunk_refs"] = refs
            copy["chunk_ids"] = [
                chunk for item in refs if (chunk := share_content.matching_chunk(conn, item)) is not None
            ]
        payload["refs"].append(copy)
    return payload


def import_sections(conn, doc, records, id_map, action):
    from . import study_coach

    batches = defaultdict(list)
    outcomes = []
    for record in records:
        if not _valid_record(record):
            reason = "课件精讲成果格式无法识别"
            share_content.hold(conn, doc, record, reason)
            outcomes.append((record, "unclassified", reason))
        else:
            batches[record["output_kind"]].append(record)
    if not batches:
        return outcomes
    conn.execute(study_coach.SCHEMA)
    extra = share_content.document_extra(doc)
    for kind, sections in batches.items():
        received = conn.execute(
            "SELECT chapter,title,payload FROM study_coach_outputs WHERE document_id=? AND kind=?",
            (doc["id"], kind),
        ).fetchone()
        chapter_ref = sections[0].get("chapter")
        chapter = received["chapter"] if received else _local_chapter(conn, doc, chapter_ref, kind)
        prior = json.loads(received["payload"]) if received else []
        by_source_order = {section.get(_SOURCE_ORDER, i): section for i, section in enumerate(prior)}
        prior_chunks = _section_chunks(conn, doc["id"]) if received else {}
        incoming_chunks = {id_map[chunk] for record in sections for chunk in record["chunk_ids"] if chunk in id_map}
        by_position_chunks = {
            section.get(_SOURCE_ORDER, i): [chunk for chunk in prior_chunks.get(i, ()) if chunk not in incoming_chunks]
            for i, section in enumerate(prior)
        }
        changed = False
        for record in sections:
            position = record["position"]
            target_chunks = by_position_chunks.setdefault(position, [])
            target_chunks.extend(id_map[chunk] for chunk in record["chunk_ids"] if chunk in id_map)
            if position in by_source_order and action != "overwrite":
                outcomes.append((record, "skipped", "保留本地已有的同一节成果"))
                continue
            by_source_order[position] = _local_section(conn, record)
            share_content.clear_hold(conn, doc, record)
            outcomes.append((record, "success", ""))
            changed = True
        ordered = sorted(by_source_order)
        if changed:
            conn.execute(
                "INSERT INTO study_coach_outputs VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(chapter,kind) DO UPDATE SET title=excluded.title,payload=excluded.payload,"
                "updated_at=excluded.updated_at",
                (chapter, kind, received["title"] if received else sections[0]["output_title"],
                 share_content.canonical([by_source_order[pos] for pos in ordered]), doc["id"], db.now()),
            )
            extra.update(chapter=chapter, study_coach=kind)
            if chapter_ref:
                extra["share_coach_chapter"] = chapter_ref
            conn.execute("UPDATE documents SET extra=? WHERE id=?", (share_content.canonical(extra), doc["id"]))
        for index, position in enumerate(ordered):
            conn.executemany(
                "UPDATE chunks SET topic=? WHERE id=? AND doc_id=?",
                [(f"coach:{index}", chunk_id, doc["id"]) for chunk_id in set(by_position_chunks.get(position, ()))],
            )
    return outcomes
