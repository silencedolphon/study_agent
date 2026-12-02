"""AI extraction over ordered source evidence, followed by textbook-based classification."""
from __future__ import annotations

from base64 import b64encode
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

import numpy as np

from . import chat, embed, pdf_fidelity, pdf_questions, question_bank_layout as layout
from .pdf_fidelity_format import PAGE_METADATA
from .pdf_question_layout import BACK_MATTER, Chapter, MARK, TYPE_LABEL, choice_key, masked_math, parts, source_reference


_PROMPTS = Path(__file__).with_name("prompts")
_DRILL = re.compile(r"(?:[？?]\s*$|^\s*(?:\d{1,3}[.．、)）]\s*)?(?:请|试求|简述|试述|论述|计算|比较|分析|何谓|列举|为什么))")
_NUMBER = re.compile(r"^\s*(?:第\s*)?(\d{1,4})\s*(?:[.．](?!\s*\d)|[、)）:：]|题)\s*")
_OPTION = re.compile(r"^[A-H][.．、)]")
_COMPOUND = re.compile(r"(?<![0-9A-Za-z])(\d{1,2})\s*[-–—]\s*(\d{1,3})[.．、]\s*")
_SHARED = re.compile(r"[\[【(（]\s*(\d{1,2})[-–—](\d{1,3})\s*\\?[~～–—至]\s*\1[-–—](\d{1,3})\s*[\]】)）]")
_APPENDIX = re.compile(r"^(?:全书|各章|附录|自测练习|练习题|习题|案例学习)\s*(?:参考)?(?:答案|解答)(?:及解析)?$")
_TABLE_KEY = re.compile(_COMPOUND.pattern + r"([A-H]{1,8})(?=\W|$|\d)")


def _batches(values, size, budget):
    batch, chars = [], 0
    for value in values:
        length = len(json.dumps(value, ensure_ascii=False))
        if batch and (len(batch) >= size or chars + length > budget):
            yield batch
            batch, chars = [], 0
        batch.append(value)
        chars += length
    if batch:
        yield batch


def _request(conn, ctx, doc, filename, payload, valid, *, images=()):
    from . import question_bank as bank

    prompt = (_PROMPTS / filename).read_text(encoding="utf-8")
    key = bank._signature([prompt, ctx.model, ctx.api_base, ctx.reasoning_effort, ctx.max_tokens, payload])
    saved = conn.execute("SELECT payload FROM question_bank_cache WHERE doc_id=? AND signature=?",
                         (doc["id"], key)).fetchone()
    if saved:
        return json.loads(saved[0])
    for suffix in ("", "\n只返回契约内的 JSON，逐项检查编号和原文范围。"):
        data = bank._request(ctx, prompt + suffix, payload, images=images) if images else bank._request(ctx, prompt + suffix, payload)
        try:
            accepted = valid(data)
        except (AttributeError, KeyError, TypeError):
            accepted = False
        if accepted:
            with conn:
                conn.execute("INSERT OR REPLACE INTO question_bank_cache VALUES(?,?,?)",
                             (doc["id"], key, bank._json(data)))
            return data
    raise ValueError("摘题模型返回的编号或原文范围不完整，可重新摘取本章")


def _piece_groups(item):
    return [item["pieces"], *item.get("options", {}).values()]


def _hint(item, ident):
    answer = item.get("answer") or {}
    return {"id": ident, "page": item["start"]["page"], "number": item.get("printed_number") or item["number"] or "",
            "type": item["section"], "stem": pdf_questions._plain(item["pieces"]),
            "options": {key: pdf_questions._plain(pieces) for key, pieces in item.get("options", {}).items()},
            "answer": "".join(answer.get("choice_answer", ())) or pdf_questions._plain(answer.get("pieces", ())),
            "answer_pages": sorted({p["source"]["page"] for p in answer.get("pieces", ())})}


def _answer_index(groups, table_sources=None):
    """Find numbered answers in their original order, including a book-wide appendix."""
    matches = defaultdict(list)
    appendix = False
    for group in groups:
        scope = 0 if appendix else group["number"]
        mode, kind, current = appendix, "", None
        appendix_pages = {row["page"] for row in group["rows"] if _APPENDIX.fullmatch(row["raw"].strip())}
        for row in group["rows"]:
            text = row["raw"].strip()
            role, section = layout.section(text)
            chapter = layout._chapter(text)
            if row["type"] == "table" and (appendix or row["page"] in appendix_pages):
                current = None
                if table_sources is not None and (row.get("asset") or {}).get("sha256"):
                    for marker in _COMPOUND.finditer(text):
                        table_sources[int(marker[1]), int(marker[2])] = row
                # Use only printed number/letter pairs present in the recognized table.
                for key in _TABLE_KEY.finditer(text):
                    chapter_no, number, letters = int(key[1]), int(key[2]), key[3]
                    matches[chapter_no, number].append({
                        "type":"选择题", "start":source_reference(row, key.span(2)),
                        "choice_answer":list(letters), "pieces":parts(row),
                    })
                continue
            if _APPENDIX.fullmatch(text):
                appendix, mode, scope, kind, current = True, True, 0, "", None
                continue
            if role == "answers" or MARK.get(text) == "answer":
                current, mode, kind = None, True, section
                if text.strip("【】[] ").startswith(("附录", "全书", "各章")):
                    appendix, scope = True, 0
                continue
            if chapter:
                chapter = int(chapter)
                current, kind = None, ""
                if appendix or mode and chapter != scope or re.search(r"参考答案|习题解答|答案及解析", text):
                    mode, scope = True, chapter
                continue
            if row["type"] in PAGE_METADATA:
                continue
            if role in {"questions", "body"} or BACK_MATTER.match(text):
                current, mode = None, False
                if role == "questions":
                    appendix = False
                continue
            if not mode:
                continue
            if role == "section":
                current, kind = None, section
                continue
            printed_keys = list(_TABLE_KEY.finditer(text))
            if printed_keys and not re.search(r"[\u3400-\u9fffA-Za-z]", _TABLE_KEY.sub("", text)):
                current = None
                for key in printed_keys:
                    matches[int(key[1]), int(key[2])].append({
                        "type":"选择题", "start":source_reference(row, key.span(2)),
                        "choice_answer":list(key[3]), "pieces":parts(row, *key.span(3)),
                    })
                continue
            keys = choice_key(row["raw"]) if kind in {"single", "multiple", "choice", ""} else []
            if keys:
                current = None
                for number, letters, span, value_span in keys:
                    matches[scope, number].append({
                        "type": TYPE_LABEL.get(kind, ""), "start": source_reference(row, span),
                        "choice_answer": letters, "pieces": parts(row, *value_span),
                    })
                continue
            compound = _COMPOUND.match(row["raw"])
            if compound:
                current = {"type": TYPE_LABEL.get(kind, ""), "start": source_reference(row, compound.span(2)),
                           "pieces": parts(row, compound.end())}
                matches[int(compound[1]), int(compound[2])].append(current)
                continue
            marker = _NUMBER.match(row["raw"]) if row["type"] not in {"table", "equation"} else None
            if marker:
                current = {"type": TYPE_LABEL.get(kind, ""), "start": source_reference(row, marker.span(1)),
                           "pieces": parts(row, marker.end())}
                matches[scope, int(marker[1])].append(current)
            elif current is not None:
                current["pieces"].extend(parts(row))
    return matches


def _read_missing_keys(conn, ctx, doc, items, alternatives, table_sources):
    requested = defaultdict(dict)
    for item in items:
        key = (item["chapter"], item["number"])
        row = table_sources.get(key)
        if item.get("answer") or not row or not item["section"].endswith("选择题") or not item["options"]:
            continue
        existing = {tuple(answer["choice_answer"]) for answer in alternatives[key]
                    if answer.get("choice_answer") and set(answer["choice_answer"]) <= item["options"].keys()}
        if len(existing) != 1:
            requested[row["id"]][key] = (row, item["options"].keys())
    warnings = []
    for choices in requested.values():
        row = next(iter(choices.values()))[0]
        digest = row["asset"]["sha256"]
        try:
            data = pdf_fidelity._asset_file(digest).read_bytes()
            if len(data) > pdf_fidelity.MAX_ASSET_BYTES or sha256(data).hexdigest() != digest:
                raise ValueError("答案表裁片无法校验")
            image = {"type":"image_url","image_url":{"url":"data:image/png;base64," + b64encode(data).decode(),
                                                       "detail":"original"}}
            keys = {f"{chapter}-{number}": (chapter, number) for chapter, number in choices}

            def valid(output):
                if not isinstance(output, dict) or not isinstance(output.get("keys"), dict):
                    return False
                return all(key in keys and isinstance(value, str) and re.fullmatch(r"[A-H]{1,8}",value)
                           and set(value) <= choices[keys[key]][1] for key,value in output["keys"].items())

            output = _request(conn, ctx, doc, "question-bank-answer-image-v1.txt",
                              {"page":row["page"],"crop":digest,"numbers":list(keys)}, valid, images=[image])
            for label, letters in output["keys"].items():
                key = keys[label]
                alternatives[key] = [{"type":"选择题","start":source_reference(row),
                                      "choice_answer":list(letters),"pieces":parts(row)}]
        except (OSError, ValueError, chat.ChatError):
            warnings.append(f"PDF 第 {row['page']} 页的答案表仍有题号未能核对，已保留原出处。")
    return warnings


def _compatible_answer(section, answer):
    other = answer.get("type")
    return ((not answer.get("choice_answer") or section.endswith("选择题")) and
            (not other or section == other or section.endswith("选择题") and other == "选择题"))


def _compound_questions(group):
    """Preserve chapter-prefixed numbering and shared option sets found in workbooks."""
    number = group["number"]
    parser = Chapter(number, sequential_options=True)
    parser.mode = "question"
    current = shared = None
    exercises = False
    result = []
    for row in group["rows"]:
        raw = row["raw"]
        text = raw.strip()
        role, kind = layout.section(text)
        if _APPENDIX.fullmatch(text):
            break
        if role in {"answers", "body"} or MARK.get(text) == "answer":
            current, shared, exercises = None, None, False
        if role == "questions" or MARK.get(text) == "question":
            exercises = True
            current, shared = None, None
            parser.section = "问答题"
            continue
        if re.fullmatch(r"(?:[一二三四五六七八九十]+[、.．]\s*)?(?:自测练习|配比选择题|比较选择题|配伍选择题)(?:[:：])?", text):
            exercises = True
            current, shared = None, None
            parser.section = "选择题" if "选择题" in text else "问答题"
            continue
        if role == "section":
            exercises = True
            current, shared = None, None
            parser.section = TYPE_LABEL[kind]
            continue
        if not exercises or row["type"] in PAGE_METADATA:
            continue
        masked = masked_math(raw)
        events = [(m.start(), m.end(), "number", m) for m in _COMPOUND.finditer(masked) if int(m[1]) == number]
        events += [(m.start(), m.end(), "shared", m) for m in _SHARED.finditer(masked) if int(m[1]) == number]
        offset = 0
        for lo, hi, event, match in sorted(events, key=lambda e: e[0]):
            if current is not None and lo > offset:
                parser.active = current
                parser.piece(row, offset, lo)
            if event == "shared":
                current = {"pieces":[],"options":{},"assets":[],"flags":[]}
                shared = (int(match[2]), int(match[3]), current)
            else:
                printed = int(match[2])
                options = {}
                if shared and shared[0] <= printed <= shared[1]:
                    options = {key:list(pieces) for key,pieces in shared[2]["options"].items()}
                current = {"number":printed,"printed_number":f"{number}-{printed}","chapter":number,
                           "section":parser.section or "问答题","start":source_reference(row,match.span(2)),
                           "pieces":[],"options":options,"assets":[],"flags":["source_answer_not_located"],
                           "status":"provisional","answer":None}
                result.append(current)
            offset = hi
        if current is not None and (offset < len(raw) or row["type"] in {"image","table","equation","interline_equation"}):
            parser.active = current
            if row["type"] == "text" and offset == 0:
                # Some running headers share an OCR row with next-page options.
                heading = layout._chapter(text)
                option = re.search(r"(?<![A-Za-z])[A-H][.．、)]", raw) if heading else None
                if heading and option:
                    offset = option.start()
            parser.piece(row, offset)
    for item in result:
        if item["section"].endswith("选择题") and len(item["options"]) < 2 and not item["assets"]:
            item["flags"].append("option_sequence_unverified")
    return [item for item in result if item["pieces"] or item["options"]]


def _chapter_review(conn, ctx, doc, name, parser, items, alternatives, claimed):
    """The layout pass supplies complete source spans, the model decides what to extract."""
    answers = {f"a{i}": (number, section, content)
               for i, ((section, number), content) in enumerate(parser.answers.items(), 1)}
    paired = {(item["answer"]["start"]["block_id"], item["number"]) for item in items if item.get("answer")}
    hints = []
    for i, item in enumerate(items):
        hint = _hint(item, f"q{i}")
        if not item.get("answer") and item["number"]:
            known = {a["start"]["block_id"] for n, _, a in answers.values() if n == item["number"]}
            for answer in alternatives.get((item["chapter"], item["number"]), []):
                if answer["pieces"] and answer["start"]["block_id"] not in known:
                    answers[f"a{len(answers) + 1}"] = (item["number"], answer["type"], answer)
                    known.add(answer["start"]["block_id"])
            hint["possible_answers"] = [
                {"id": ident, "type": section, "number": item.get("printed_number") or number,
                 "page": answer["start"]["page"],
                 "text": "".join(answer.get("choice_answer", ())) or pdf_questions._plain(answer["pieces"])}
                for ident, (number, section, answer) in answers.items()
                if number == item["number"] and (answer["start"]["block_id"], number) not in paired
                and _compatible_answer(item["section"], {**answer, "type": section})
                and (not answer.get("choice_answer") or not item["options"]
                     or set(answer["choice_answer"]) <= item["options"].keys())][:8]
        hints.append(hint)
    output = []
    for batch in _batches(hints, 18, 18000):
        by_id = {hint["id"]: hint for hint in batch}

        def valid(data):
            if not isinstance(data, dict) or not isinstance(data.get("decisions"), list):
                return False
            result = data["decisions"]
            return (len(result) == len(by_id) and {d.get("id") for d in result if isinstance(d, dict)} == set(by_id)
                    and all(type(d.get("keep")) is bool and (d["keep"] or d.get("reason") in {"not_question", "duplicate"})
                            and d.get("answer_id", "") in {"", *(a["id"] for a in by_id[d["id"]].get("possible_answers", []))}
                            for d in result))

        data = _request(conn, ctx, doc, "question-bank-review-v1.txt", {"chapter": name, "items": batch}, valid)
        for decision in data["decisions"]:
            if not decision["keep"]:
                continue
            item = items[int(decision["id"][1:])]
            link = decision.get("answer_id")
            if link and (answers[link][2]["start"]["block_id"], item["chapter"], item["number"]) not in claimed:
                item["answer"] = answers[link][2]
                claimed.add((item["answer"]["start"]["block_id"], item["chapter"], item["number"]))
                item["flags"] = [flag for flag in item["flags"] if flag != "source_answer_not_located"]
                if not item["flags"]:
                    item["status"] = "candidate"
            output.append(item)
    return output


def _uncovered_groups(rows, items):
    covered = {item["start"]["block_id"] for item in items}
    covered.update(part["source"]["block_id"] for item in items for pieces in _piece_groups(item) for part in pieces)
    mode = ""
    useful = []
    for row in rows:
        value = row["raw"].strip()
        if row["type"] in {"header", "paragraph_title", "doc_title", "text"}:
            section, _ = layout.section(value)
            section = MARK.get(value, section)
            if section in {"question", "questions", "section"} and (mode != "answer" or section != "section"):
                mode = "question"
            elif section in {"answer", "answers"}:
                mode = "answer"
            elif section == "body" or BACK_MATTER.match(value):
                mode = ""
        if row["type"] in PAGE_METADATA:
            continue
        pending = row["id"] not in covered and mode != "answer" and (
            bool(_DRILL.search(value)) and len(value) >= 6 or
            mode == "question" and bool(_NUMBER.match(value)) and not _OPTION.match(value))
        useful.append((row, pending, mode))
    # Preserve nearby continuations, even across a page boundary.
    windows = []
    for i, (_, pending, mode) in enumerate(useful):
        if not pending:
            continue
        first, end = max(i - 1, 0), i + 1
        while end < len(useful) and end - i <= 40:
            row, next_pending, next_mode = useful[end]
            if next_pending or next_mode != mode or _NUMBER.match(row["raw"]) or row["id"] in covered:
                break
            end += 1
        windows.append((first, end))
    merged = []
    for first, end in windows:
        if merged and first < merged[-1][1] and end - merged[-1][0] <= 30:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([first, end])
    for first, end in merged:
        yield [row for row, _, _ in useful[first:end]]


def _rescue(conn, ctx, doc, name, number, rows, seeded, parser):
    additions = []
    existing = {item["start"]["block_id"] for item in seeded}
    windows = {str(i): window for i, window in enumerate(_uncovered_groups(rows, seeded), 1)}
    positions = {ident: {row["id"]: i for i, row in enumerate(window)}
                 for ident, window in windows.items()}
    payloads = [{"window": ident,
                 "blocks": [{"id": row["id"], "page": row["page"], "type": row["type"], "text": row["raw"]}
                            for row in window]} for ident, window in windows.items()]
    for batch in _batches(payloads, 8, 24000):
        allowed = {entry["window"] for entry in batch}

        def span(question):
            where = positions[question["window"]]
            return windows[question["window"]][where[question["first"]]:where[question["last"]] + 1]

        def valid(data):
            if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
                return False
            return all(isinstance(q, dict) and q.get("type") in TYPE_LABEL and q.get("window") in allowed
                       and span(q)
                       and isinstance(q.get("start_quote"), str) and len(q["start_quote"].strip()) >= 3
                       and span(q)[0]["raw"].lstrip().startswith(q["start_quote"].strip())
                       for q in data["questions"])

        data = _request(conn, ctx, doc, "question-bank-rescue-v1.txt", {"chapter": name, "windows": batch}, valid)
        for question in data["questions"]:
            if question["first"] in existing:
                continue
            region = span(question)
            first = region[0]
            compound = _COMPOUND.match(first["raw"])
            match = compound or _NUMBER.match(first["raw"])
            number_group = 2 if compound else 1
            printed = int(match[number_group]) if match else 0
            layout_chapter = Chapter(number)
            layout_chapter.mode, layout_chapter.section = "question", TYPE_LABEL[question["type"]]
            layout_chapter.begin(printed, first, match.span(number_group) if match else (0, 0))
            layout_chapter.piece(first, match.end() if match else 0)
            for row in region[1:]:
                layout_chapter.piece(row)
            item = layout_chapter.active
            if not any(p["type"] in {"text", "formula_candidate"} for p in item["pieces"]):
                continue
            answer = parser.answers.get((item["section"], printed)) if printed else None
            if answer and any(seed.get("answer") is answer for seed in [*seeded, *additions]):
                answer = None
            item.update(chapter=number, answer=answer, status="candidate" if answer else "provisional")
            if compound:
                item["printed_number"] = f"{int(compound[1])}-{printed}"
            if not answer:
                item["flags"].append("source_answer_not_located")
            if "选择题" in item["section"] and len(item["options"]) < 2:
                item["flags"].append("option_sequence_unverified")
                item["status"] = "provisional"
            existing.add(question["first"])
            additions.append(item)
    return additions


def extract_pdf(conn, ctx, doc, catalog, default, update, classify=None):
    material, index = pdf_questions.load_material(conn, doc)
    warnings = [note.replace("重新摘取可补读", "重新入库可补读") for note in material["warnings"]]
    found = answered = unassigned = 0
    table_sources = {}
    alternatives = _answer_index(material["chapters"], table_sources)
    claimed = set()
    update(chapters_total=len(material["chapters"]))
    for seq, group in enumerate(material["chapters"], 1):
        number, name = group["number"], group["name"]
        chapter_name = f"第 {number} 章 {name}".strip() if number else "未标章节"
        update(stage="questions", chapter=chapter_name)
        parser, candidates = pdf_questions.assemble_group(group)
        compound = _compound_questions(group)
        if compound:
            candidates = compound
        candidates += _rescue(conn, ctx, doc, chapter_name, number, group["rows"], candidates, parser)
        update(stage="answers")
        warnings.extend(_read_missing_keys(conn, ctx, doc, candidates, alternatives, table_sources))
        confirmed = _chapter_review(conn, ctx, doc, chapter_name, parser, candidates, alternatives, claimed)
        key = pdf_questions._chapter_key(doc["id"], number, name, catalog, default)
        items = [pdf_questions._payload(doc, item, index, key, chapter_name) for item in confirmed]
        if classify and items:
            update(stage="classifying")
            classify(items)
            unassigned += sum(not item["chapter"] for item in items)
        update(stage="matching")
        pdf_questions._save(conn, doc, items)
        found += len(items)
        answered += sum(bool(item["answer"]) for item in items)
        update(chapters_done=seq, questions=found, answers=answered, stage="saved")
    if not found:
        warnings.append("在入库的章节题目区域未找到可核对的题目")
    elif found > answered:
        warnings.append(f"{found - answered} 道题没有匹配到可核对的原文答案，已保留题目和出处。")
    if unassigned:
        warnings.append(f"{unassigned} 道题暂时无法确认教材章节，已放入「待归章」。")
    return warnings


class TextbookBank:
    def __init__(self, conn, ctx, docs, selected, catalog, mapping):
        ids = {doc["id"] for doc in selected if doc["kind"] == "textbook"}
        if not ids:
            ids = {doc["id"] for doc in docs if doc["kind"] == "textbook"}
        self.conn, self.ctx, self.ids, self.catalog = conn, ctx, ids, catalog
        self.chapters = None
        self.prototypes = None
        self.mapping = mapping

    def _load(self):
        from . import question_bank as bank

        examples = defaultdict(list)
        indexed = defaultdict(list)
        for item in bank._visible_rows(self.conn, None, self.catalog):
            if item["doc_id"] in self.ids and item["chapter"] and item.get("stem"):
                examples[item["chapter"]].append(item["stem"])
        if self.ids:
            for row in self.conn.execute("SELECT id,text FROM chunks WHERE doc_id IN (SELECT value FROM json_each(?)) "
                                         "ORDER BY doc_id,ord,id", (json.dumps(list(self.ids)),)):
                key = self.mapping.get(row["id"])
                if key:
                    indexed[key].append(row["text"])
        self.chapters = {}
        ids = {str(ident) for ident in self.ids}
        for key, chapter in self.catalog.items():
            if key.split(":", 1)[0] not in ids:
                continue
            values = list(dict.fromkeys(examples[key]))
            samples = values if len(values) <= 6 else [values[i * (len(values) - 1) // 5] for i in range(6)]
            self.chapters[key] = {"chapter": chapter["label"], "textbook": chapter["source"],
                                  "examples": [text[:240] for text in samples]}
            if not samples and indexed[key]:
                rows = indexed[key]
                self.chapters[key]["chapter_excerpt"] = [rows[i][:230] for i in sorted({0, len(rows) // 2, len(rows) - 1})]

    def classify(self, doc, items, default):
        if self.chapters is None:
            self._load()
        if not self.chapters:
            for item in items:
                item["chapter"] = ""
                item["chapter_label"] = "待归章"
            return
        keys = list(self.chapters)
        if default in self.chapters:
            # A manually bound courseware chapter is direct evidence.
            for item in items:
                item.update(chapter=default, chapter_label=self.chapters[default]["chapter"])
            return
        if len(keys) > 1:
            if self.prototypes is None:
                names = [entry["chapter"] + "\n" + "\n".join(entry["examples"] or entry.get("chapter_excerpt", []))
                         for entry in self.chapters.values()]
                self.prototypes = self._normalized_vectors(names)
            vectors = self._normalized_vectors([item["stem"][:900] + "\n" + "\n".join(item.get("options", []))[:400]
                                                for item in items])
            ranking = np.argsort(-(vectors @ self.prototypes.T), axis=1)
        else:
            ranking = [[0] for _ in items]
        submitted = []
        for i, (item, order) in enumerate(zip(items, ranking)):
            prior = item["chapter"]
            choices = list(dict.fromkeys([*(keys[pos] for pos in order[:4]),
                                         *([prior] if prior in self.chapters else [])]))
            submitted.append({"id": str(i), "stem": item["stem"][:1300],
                              "options": [o[:160] for o in item.get("options", [])[:8]],
                              "answer": item.get("answer", "")[:420], "source_chapter": item.get("chapter_label", ""),
                              "choices": choices})
        def assignment_batch(batch):
            allowed = {e["id"]: set(e["choices"]) | {""} for e in batch}
            overview = {key: self.chapters[key] for e in batch for key in e["choices"]}

            def valid(data):
                return isinstance(data, dict) and isinstance(data.get("assignments"), list)

            try:
                data = _request(self.conn, self.ctx, doc, "question-bank-classify-v1.txt",
                                {"chapters": overview, "items": batch}, valid)
            except ValueError:
                return {}
            choices = defaultdict(set)
            for row in data["assignments"]:
                if not isinstance(row, dict):
                    continue
                ident, chapter = row.get("id"), row.get("chapter")
                if isinstance(ident, int):
                    ident = str(ident)
                if isinstance(ident, str) and ident in allowed and chapter is None:
                    chapter = ""
                if isinstance(ident, str) and isinstance(chapter, str) and chapter in allowed.get(ident, ()):
                    choices[ident].add(chapter)
            return {ident: next(iter(result)) for ident, result in choices.items() if len(result) == 1}

        classified = {}
        for batch in _batches(submitted, 10, 10000):
            results = assignment_batch(batch)
            missing = [item for item in batch if item["id"] not in results]
            for subset in _batches(missing, 3, 3500):
                results.update(assignment_batch(subset))
            classified.update(results)
        for i, item in enumerate(items):
            chapter = classified.get(str(i), "")
            item.update(chapter=chapter, chapter_label=self.chapters[chapter]["chapter"] if chapter else "待归章")

    @staticmethod
    def _normalized_vectors(texts):
        vectors = embed.embed_documents_cached(texts)
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
