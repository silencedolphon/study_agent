"""Recover printed question anchors and reconcile them with the question bank."""
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import takewhile
import re
import unicodedata

from core import pdf_question_layout, pdf_questions, question_bank_layout, question_bank_repair

_LEADING = re.compile(r"^\s*(?:例\s*\d+(?:\s*[-－–]\s*\d+)?\s*|"
                      r"(?:第\s*)?\d{1,3}\s*(?:[.．、):：](?!\d)|题(?:[：:]|\s)?)\s*)")
_EXAMPLE = re.compile(r"^\s*例\s*(\d+\s*[-－–]\s*\d+)\s*")
_NUMBERED = re.compile(r"^\s*(\d{1,3})\s*[.．、](?!\d)\s*")
_SOLUTION = re.compile(r"^\s*(?:解|解答|解析)\s*[:：]")
_FINAL = re.compile(r"^\s*答\s*[:：]")
_TYPE = {label: ("choice" if kind in ("single", "multiple") else kind)
         for kind, label in pdf_question_layout.TYPE_LABEL.items()}


def normalize(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()


def stem_key(value):
    return normalize(_LEADING.sub("", str(value or ""), count=1))


def number_key(value):
    return "-".join(str(int(n)) for n in re.findall(r"\d+", unicodedata.normalize("NFKC", str(value or ""))))


def locate(pages, item):
    refs = item.get("coach_refs") or ()
    stem = stem_key(item.get("stem"))
    if not refs or not stem:
        return None
    ref = refs[0]
    offsets, blocks, size = [], [], 0
    for page in range(ref["start"], ref["end"] + 1):
        block = normalize(pages.get(page))
        if block:
            offsets.append((size, page))
            blocks.append(block)
            size += len(block)
    source = "".join(blocks)
    # Each prefix must locate a unique passage in the cited physical pages.
    # A short or repeated lead-in cannot establish an identity by itself.
    for length in dict.fromkeys((len(stem), min(72, len(stem)), min(36, len(stem)), min(20, len(stem)))):
        hits = [match.start() for match in re.finditer(re.escape(stem[:length]), source)]
        if len(hits) == 1:
            offset, page = next((offset, page) for offset, page in reversed(offsets) if offset <= hits[0])
            return page, hits[0] - offset
        if hits:
            break
    return None


def inventory(index, candidates, chapter, gaps=None):
    """Independent inventory of detectable printed items, not a model's count."""
    output = {}

    def add(page, number, stem, kind="", section="", source_item=None, anchor=None):
        body = stem_key(stem)
        if not number_key(number) or not body:
            return
        found = anchor or locate(index.text, {"stem": stem, "coach_refs": [{"start": page, "end": page}]})
        if found:
            output.setdefault(found, {"id": f"{found[0]}:{found[1]}", "page": page, "number": str(number),
                                      "section": section, "type": kind, "excerpt": str(stem)[:120],
                                      "source_item": source_item})

    if index.blocks:
        rows = []
        for page in sorted(candidates):
            if not ({"questions", "answers"} & candidates[page]):
                continue
            if (index.headings.get(page) or (chapter,))[0] != chapter:
                continue
            for row in index.blocks.get(page, ()):
                mode, _ = question_bank_layout.section(row["raw"])
                rows.append({**row, "type": "paragraph_title"} if row["type"] == "header" and mode in ("answers", "questions", "section") else row)
        # A damaged layout record should not discard other chapters' inventories.
        try:
            parser = pdf_question_layout.Chapter(chapter)
            items = parser.assemble(rows)
            if gaps is not None:
                gaps.extend({"page": flag["source"]["page"], "section": flag["key"][0],
                             "expected": flag["expected"], "observed": flag["key"][1]}
                            for flag in parser.flags if flag["kind"] == "number_gap" and flag.get("mode") == "question")
        except (KeyError, ValueError):
            items = []
        blocks = {row["id"]: row for row in rows}
        for item in items:
            page = item["start"]["page"]
            stem = pdf_questions._plain(item["pieces"])
            ident = item["start"]["block_id"]
            position = (item["start"].get("raw_span") or [0])[0]
            raw = blocks[ident]["raw"]
            marker = pdf_question_layout.NUM.match(raw, position)
            offset = (index.block_offsets or {}).get(ident)
            anchor = (page, offset + len(normalize(raw[:marker.end()]))) if marker and offset is not None else None
            if stem and (item.get("status") != "insufficient"):
                add(page, item.get("printed_number") or item["number"], stem,
                    _TYPE.get(item["section"], ""), item["section"], item, anchor)

    # Recover ordinary lines outside a named exam section, including examples.
    for region in (() if index.blocks else index.regions):
        page = region["id"]
        if region["mode"] != "questions" or "questions" not in candidates.get(page, ()):
            continue
        for line in region["text"].splitlines():
            match = _NUMBERED.match(line)
            if match and (region["type"] or re.search(r"[？?]|简述|计算|说明|解释|论述", line)):
                kind = region["type"]
                add(page, match[1], line, "choice" if kind in ("single", "multiple") else kind,
                    pdf_question_layout.TYPE_LABEL.get(kind, ""))
    for page, roles in candidates.items():
        if "questions" not in roles:
            continue
        for line in index.text[page].splitlines():
            if match := _EXAMPLE.match(line):
                add(page, match[1], line, "calculation", "例题")
    return output


def resolve(index, entries, item):
    saved = item.get("coach_anchor")
    if isinstance(saved, list) and len(saved) == 2 and all(type(value) is int for value in saved):
        if tuple(saved) in entries:
            return tuple(saved)
    found = locate(index.text, item)
    if found in entries:
        return found
    refs = item.get("coach_refs")
    if refs:
        ref = refs[0]
        number = number_key(item.get("number"))
        lead = stem_key(item.get("stem"))
        near = []
        for anchor, entry in entries.items():
            if not number or number != number_key(entry["number"]) or not ref["start"] <= anchor[0] <= ref["end"]:
                continue
            expected = stem_key(entry["excerpt"])
            size = min(len(lead), len(expected), 90)
            if size and lead[:size] == expected[:size]:
                near.append(anchor)
            elif size >= 20 and (found is None or (anchor[0] == found[0] and abs(anchor[1] - found[1]) <= 10)):
                if SequenceMatcher(None, lead[:size], expected[:size], autojunk=False).ratio() >= .94:
                    near.append(anchor)
        if len(near) == 1:
            return near[0]
    return found


def merge_duplicates(conn, rows, index, entries):
    """Hide confirmed duplicates behind aliases, retaining their original data."""
    from core import db, question_bank

    grouped = defaultdict(list)
    for row in rows:
        if anchor := resolve(index, entries, row):
            grouped[anchor].append(row)
    grouped = {anchor: group for anchor, group in grouped.items() if len(group) > 1}
    if not grouped:
        return {"hidden": 0, "conflicts": 0}
    tags = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='question_exam_tag'").fetchone():
        tags = {r["question_id"]: (r["source"] == "manual", bool(r["locked"]))
                for r in conn.execute("SELECT question_id,source,locked FROM question_exam_tag")}
    manual_chapters = {r[0] for r in conn.execute("SELECT id FROM question_bank_items WHERE manual_chapter=1")}

    def quality(row):
        return (len(row.get("options") or ()), bool(row.get("coach_figures")), len(stem_key(row["stem"])))

    hidden = conflicts = 0
    with conn:
        conn.execute(question_bank_repair._SCHEMA)
        for anchor, group in grouped.items():
            if sum(tags.get(item["id"], (False, False))[0] for item in group) > 1:
                conflicts += 1
                continue
            keep = max(group, key=lambda item: (*tags.get(item["id"], (False, False)),
                                               item["id"] in manual_chapters, quality(item)))
            best = max(group, key=quality)
            merged = {key: best[key] for key in ("stem", "options", "coach_refs", "coach_figures") if key in best}
            merged["coach_anchor"] = list(anchor)
            answered = [row for row in group if row.get("answer") and row.get("coach_answer_refs")]
            if answered:
                # If answers conflict, retain both originals behind aliases and
                # leave the canonical answer alone for a subsequent source audit.
                if len({normalize(row["answer"]) for row in answered}) > 1:
                    conflicts += 1
                elif not keep.get("answer"):
                    answer = max(answered, key=lambda row: bool(row.get("coach_answer_figures")))
                    merged.update({k: answer[k] for k in ("answer", "coach_answer_refs", "coach_answer_figures") if k in answer})
            conn.execute("UPDATE question_bank_items SET payload=json_patch(payload,?) WHERE id=?",
                         (question_bank._json(merged), keep["id"]))
            for row in group:
                if row is keep:
                    continue
                conn.execute("UPDATE question_bank_alias SET canonical_id=? WHERE canonical_id=?", (keep["id"], row["id"]))
                conn.execute("INSERT INTO question_bank_alias VALUES(?,?)", (row["id"], keep["id"]))
                hidden += 1
        if hidden:
            db.bump_data_revision(conn)
    return {"hidden": hidden, "conflicts": conflicts}


def recover_text_item(task, key, entry):
    """Return a locally verifiable original item using the existing source parser."""
    source = entry.get("source_item")
    if not source and entry["section"] == "例题":
        return _recover_example(task, key, entry)
    if not source or set(source.get("flags", ())) - {"source_answer_not_located", "source_crop_needed"}:
        return None
    index = task.question_indexes[key]
    rows = {row["id"]: row for blocks in index.blocks.values() for row in blocks}

    def exact(parts):
        text = []
        for part in parts:
            ref = part["source"]
            row = rows.get(ref["block_id"])
            span = ref.get("raw_span")
            if not row or span is None or part["type"] not in ("text", "formula_candidate"):
                return ""
            raw = row["raw"][span[0]:span[1]]
            text.append(f"$${raw}$$" if row["type"] in pdf_question_layout.DISPLAYS else raw)
        return "\n".join(text).strip()

    stem = exact(source["pieces"])
    options = [exact(parts) for parts in source["options"].values()]
    all_parts = [part for parts in (source["pieces"], *source["options"].values()) for part in parts]
    pages = [part["source"]["page"] for part in all_parts]
    start, end = entry["page"], max(pages, default=entry["page"])
    if end < start or end - start >= 16:
        return None
    full_text = normalize("".join(index.text.get(page, "") for page in range(start, end+1)))
    needs_crop = (not stem or normalize(stem) not in full_text or not all(options)
                  or bool(source.get("assets")) or "source_crop_needed" in source.get("flags", ()))
    figures = []
    if needs_crop:
        # The source region preserves unreadable formulas and table layouts.
        # Keep only the contiguous, verified opening text as the card's title.
        opening = source["pieces"][:1]
        stem = exact(opening)
        if len(normalize(stem)) < 7:
            first = opening[0]["source"]["block_id"]
            stem = exact(takewhile(lambda part: part["source"]["block_id"] == first, source["pieces"]))
        if not stem or normalize(stem) not in full_text or len(normalize(stem)) < 7:
            return None
        figures = _source_crops(task.sources[key]["path"], [part["source"] for part in all_parts])
        if not figures:
            return None
        if not all(options):
            options = []
    item = {"source": key, "start": start, "end": end, "number": entry["number"], "source_item_id": entry["id"],
            "type": entry["type"] or "short", "stem": stem, "options": options, "figures": figures}
    for page in range(start, end + 1):
        task.opened.add((key, page))
    answer = source.get("answer")
    if answer and not answer.get("assets"):
        body = exact(answer["pieces"])
        anchor = answer["start"]
        if body and anchor.get("raw_span"):
            row = rows[anchor["block_id"]]
            prefix = row["raw"][anchor["raw_span"][0]:]
            pos = normalize(prefix).find(normalize(body))
            answer_start = anchor["page"]
            if pos != -1 and len(prefix) <= 10000:
                task.opened.add((key, answer_start))
                item.update(answer=body, answer_start=answer_start, answer_quote=prefix)
    return item


def _source_crops(path, refs):
    import pymupdf

    bounds = {}
    for ref in refs:
        page, box = ref["page"], ref["bbox_pt"]
        if page in bounds:
            left, top, right, bottom = bounds[page]
            box = (min(left, box[0]), min(top, box[1]), max(right, box[2]), max(bottom, box[3]))
        bounds[page] = box
    crops = []
    with pymupdf.open(path) as document:
        for page, (left, top, right, bottom) in sorted(bounds.items()):
            rect = document[page-1].rect
            points = [max(0, (left-2) / rect.width), max(0, (top-2) / rect.height),
                      min(1, (right+2) / rect.width), min(1, (bottom+2) / rect.height)]
            if points[0] < points[2] and points[1] < points[3]:
                crops.append({"page": page, "kind": "image", "bbox": points})
    return crops


def _recover_example(task, key, entry):
    index = task.question_indexes[key]
    if not index.blocks:
        return None
    start = entry["page"]
    on_page = [row for row in index.blocks[start] if row["id"] in index.block_offsets]
    hits = [i for i, row in enumerate(on_page) if (match := _EXAMPLE.match(row["raw"]))
            and number_key(match[1]) == number_key(entry["number"])]
    if len(hits) != 1:
        return None
    rows = on_page[hits[0]:]
    for page in (start + 1, start + 2):
        if index.headings.get(page) != index.headings.get(start):
            break
        rows.extend(row for row in index.blocks.get(page, ()) if row["id"] in index.block_offsets)

    def rendered(row):
        raw = row["raw"].strip()
        return f"$${raw}$$" if row["type"] in pdf_question_layout.DISPLAYS else raw

    solution = next((i for i, row in enumerate(rows) if _SOLUTION.match(row["raw"]) or _FINAL.match(row["raw"])), None)
    if (re.search(r"[。?？]\s*$", rows[0]["raw"])
            and (solution is None or (len(rows) > 1 and rows[1]["type"] in pdf_question_layout.DISPLAYS))):
        solution = next((i for i, row in enumerate(rows[1:], 1)
                         if row["type"] in pdf_question_layout.DISPLAYS
                         or re.match(r"^(?:由|根据)式", row["raw"])), solution)
    if solution is None or solution == 0 or any(_EXAMPLE.match(row["raw"]) or row["type"] in
            {"paragraph_title", "doc_title"} for row in rows[1:solution]):
        return None
    question_rows = rows[:solution]
    end = question_rows[-1]["page"]
    stem = "\n".join(map(rendered, question_rows))
    visuals = [r for r in question_rows if r["type"] in pdf_question_layout.VISUAL]
    item = {"source": key, "start": start, "end": end, "number": "例" + entry["number"], "source_item_id": entry["id"],
            "type": "calculation", "stem": stem, "options": []}
    if visuals:
        item["stem"] = rendered(question_rows[0])
        item["figures"] = _source_crops(task.sources[key]["path"], question_rows)
    task.opened.update((key, page) for page in range(start, end + 1))
    for row in rows[solution:]:
        if row["type"] in {"paragraph_title", "doc_title"} or _EXAMPLE.match(row["raw"]):
            break
        if _FINAL.match(row["raw"]):
            task.opened.update((key, page) for page in range(start, row["page"] + 1))
            item.update(answer=_FINAL.sub("", rendered(row)), answer_start=start, answer_end=row["page"],
                        answer_quote="\n".join(index.text[page] for page in range(start, row["page"] + 1))[:10000])
            break
    return item
