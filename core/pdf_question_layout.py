"""Read printed question/answer sequences across original PDF pages."""
from collections import defaultdict
import re

from . import question_bank_layout as layout
from .pdf_fidelity_format import DISPLAYS, IMAGES, MATH, PAGE_METADATA

TYPE_LABEL = {"single":"单项选择题", "multiple":"多项选择题", "choice":"选择题",
              "definition":"名词解释", "short":"简答题", "written":"问答题",
              "calculation":"计算题", "judgment":"判断题", "blank":"填空题", "case":"案例题"}
SECTION = re.compile(r"^[一二三四五六七八九十]+[、.．]\s*(名词解释|单项选择题|多项选择题|选择题|问答题|简答题|计算题|填空题|判断题)")
CHAPTER = re.compile(r"^第[一二三四五六七八九十百0-9]+章")
NUM = re.compile(r"(?<![0-9A-Za-z.])([1-9][0-9]{0,2})[.．、](?!\s*[0-9])\s*")
OPT = re.compile(r"(?<![A-Za-z])([A-H])[.．、]\s*")
ANSWER = re.compile(r"(?<!\d)([1-9][0-9]{0,2})[.．、]\s*([A-H](?:[\s,，、]*[A-H]){0,7})(?=\s|$|[1-9,，;；、])")
ANSWER_SECTION = re.compile(r"^(?:[一二三四五六七八九十0-9]+[、.．]\s*)?"
                            r"((?:单项|多项|单|多)?选(?:择)?题)(?=\s|[1-9])")
BACK_MATTER = re.compile(r"^(?:附录(?:[一二三四五六七八九十A-Z0-9]+)?|"
                         r"(?:中英文|中文|英文|主题|名词|术语)?索引|参考文献|参考书目)")
MARK = {"【知识与能力测评】": "question", "【参考答案】": "answer", "【答案】": "answer"}
CREDITS = re.compile(r"^[(（][\u3400-\u9fff\s]{2,12}[)）]$")
FIGURE_CUE = re.compile(r"以下图形|所给图形|如图所示|下图(?!略)|图示如下")
VISUAL = IMAGES | {"table", "unread_page"}
# OCR may stop after the first letter of a mass denominator. Keep the printed
# source available when the token ends at punctuation or a blank.
UNIT_FRAGMENT = re.compile(r"(?<=\d)\s*(?:mL|L|mg|g)\s*/\s*k(?=$|[^A-Za-z])")

def masked_math(text):
    return MATH.sub(lambda m: "\x00" * len(m[0]), text)

def source_reference(row, span=None):
    citation = {"block_id": row["id"], "page": row["page"], "bbox_pt": row["bbox_pt"],
                "source_sha256": row["source_sha256"]}
    if span is not None:
        citation["raw_span"] = list(span)
    return citation


def choice_key(text):
    matches = list(ANSWER.finditer(text))
    if not matches or ANSWER.sub("", text).strip(" \t\n,，;；、|"):
        return []
    output = []
    for m in matches:
        letters = tuple(re.findall(r"[A-H]", m[2]))
        if len(set(letters)) != len(letters):
            return []
        output.append((int(m[1]), letters, m.span(1), m.span(2)))
    return output


def _option_labels(text):
    return [m[1] for m in OPT.finditer(text)]


def _choice_starts(masked, starts, head, active):
    """Identify a packed next question after the previous one's options."""
    boundaries = [(head, head.end())] if head else []
    if not head and not active:
        return []
    current = int(head[1]) if head else active["number"]
    last = head.end() if head else 0
    inherited = [] if head else list(active["options"])
    for marker in starts:
        if marker == head:
            continue
        number = int(marker[1])
        left = masked[last:marker.start()]
        if number == current and boundaries and not _option_labels(left):
            # OCR sometimes repeats the complete first line of the next question.
            # Drop only an exact repeated prefix while retaining the initial number's source span.
            prefix = re.sub(r"\s+", "", left)
            tail = re.sub(r"\s+", "", masked[marker.end():])
            if len(prefix) >= 8 and tail.startswith(prefix):
                boundaries[-1] = (boundaries[-1][0], marker.end())
                last = marker.end()
            continue
        labels = list(dict.fromkeys(inherited + _option_labels(left)))
        after = masked[marker.end():].lstrip()
        if (number != current+1 or len(labels)<3 or labels != list("ABCDEFGH"[:len(labels)])
                or not re.match(r"[㐀-鿿]{3}", after)):
            continue
        boundaries.append((marker, marker.end()))
        current, last, inherited = number, marker.end(), []
    return boundaries


def parts(row, start=0, end=None):
    raw = row["raw"]
    end = len(raw) if end is None else end
    if row["type"] in VISUAL:
        part = {"type": {"table": "table_crop", "unread_page": "text_crop"}.get(row["type"], "image_crop"),
                "source": source_reference(row), "asset": row.get("asset")}
        if row["type"] == "table" and row.get("table", {}).get("status") == "grid_candidate":
            part["grid_candidate"] = row["table"]["cells"]
        return [part]
    result, last = [], start

    def append_text(lo, hi):
        for match in UNIT_FRAGMENT.finditer(raw, lo, hi):
            if raw[lo:match.start()].strip():
                result.append({"type": "text", "text": raw[lo:match.start()],
                               "source": source_reference(row, (lo, match.start()))})
            result.append({"type": "text_crop", "reason": ["possibly_truncated_unit"],
                           "source": source_reference(row, match.span()), "asset": row["asset"]})
            lo = match.end()
        if raw[lo:hi].strip():
            result.append({"type": "text", "text": raw[lo:hi],
                           "source": source_reference(row, (lo, hi))})

    for formula in row["formulas"]:
        left, right = formula["raw_span"]
        if right <= start or left >= end:
            continue
        if left < start or right > end:
            raise ValueError(f"Boundary cuts a formula in {row['id']}")
        append_text(last, left)
        citation = source_reference(row, (left, right))
        if formula["status"] == "candidate":
            result.append({"type": "formula_candidate", "latex": formula["latex"],
                           "display": formula["display"], "label": formula.get("label"),
                           "source": citation, "asset": row["asset"]})
        elif formula["status"] == "plain_text":
            result.append({"type": "text", "text": formula["text"], "source": citation})
        else:
            result.append({"type": "formula_crop", "reason": formula["flags"],
                           "source": citation, "asset": row["asset"]})
        if formula.get("following_text"):
            result.append({"type": "text", "text": formula["following_text"], "source": citation})
        last = right
    append_text(last, end)
    return result
class Chapter:
    def __init__(self, chapter, *, sequential_options=False):
        self.chapter = chapter
        self.mode = ""
        self.section = ""
        self.active = None
        self.questions = {}
        self.answers = {}
        self.sequence = defaultdict(int)
        self.flags = []
        self.answer_tables = {}
        self.back_matter = False
        self.sequential_options = sequential_options

    def begin(self, number, row, span):
        key = self.section, number
        table = self.questions if self.mode == "question" else self.answers
        if key in table:
            self.flags.append({"kind": "duplicate_number", "mode": self.mode, "key": key,
                               "source": source_reference(row, span)})
            self.active = None
            return
        expected = self.sequence[self.mode, self.section]+1
        if number != expected:
            self.flags.append({"kind": "number_gap", "mode": self.mode, "key": key,
                               "expected": expected, "source": source_reference(row, span)})
        self.sequence[self.mode, self.section] = max(number, self.sequence[self.mode, self.section])
        self.active = {"number": number, "section": self.section, "start": source_reference(row, span),
                       "pieces": [], "options": {}, "assets": [], "flags": []}
        table[key] = self.active

    def piece(self, row, start=0, end=None):
        if self.active is None:
            self.flags.append({"kind": "unassigned_content", "source": source_reference(row)})
            return
        kind = row["type"]
        if kind in VISUAL:
            original = parts(row)
            self.active["assets"].extend(original)
            self.active["pieces"].extend(original)
            for caption in row.get("captions",[]):
                if isinstance(caption,dict) and caption.get("content"):
                    self.active["pieces"].append({"type":"caption","text":caption["content"],
                                                   "source":source_reference(row)})
            return
        end = len(row["raw"]) if end is None else end
        text = row["raw"][start:end]
        if "选择题" in self.section and self.mode == "question":
            offset = start
            for option in OPT.finditer(masked_math(text)):
                if self.sequential_options and option[1] != chr(ord("A") + len(self.active["options"])):
                    continue
                self.push(parts(row, offset, start+option.start()))
                label = option[1]
                if label in self.active["options"]:
                    self.active["flags"].append("duplicate_option_marker")
                self.active["options"].setdefault(label, [])
                self.active["current_option"] = label
                offset = start+option.end()
            self.push(parts(row, offset, end))
        else:
            self.push(parts(row, start, end))

    def push(self, values):
        current = self.active.get("current_option")
        if current:
            self.active["options"][current].extend(values)
        else:
            self.active["pieces"].extend(values)

    def _record_choice_key(self, row, keys, *, from_table=False):
        for number, letters, mark, value in keys:
            self.begin(number, row, mark)
            if self.active is None:
                continue
            self.active["choice_answer"] = list(letters)
            if from_table:
                self.active["pieces"].append({"type":"text","text":"".join(letters),
                                              "source":source_reference(row)})
                self.active["pieces"].extend(parts(row))
            else:
                self.piece(row, *value)

    def ingest(self, row, anchors, table_keys):
        raw = row["raw"]
        clean = raw.strip()
        heading = row["type"] in {"paragraph_title", "doc_title", "heading", "header"}
        marker_text = row["type"] in {"text", "paragraph_title", "heading", "doc_title"}
        detected, kind = layout.section(clean) if marker_text else ("", "")
        mode = MARK.get(clean.replace(" ", "")) or {"answers":"answer","questions":"question"}.get(detected)
        if mode and (not self.back_matter or mode == "answer"):
            self.mode, self.section, self.active = mode, "", None
            self.back_matter = False
            if kind:
                self.section = TYPE_LABEL[kind]
            elif mode == "question":
                self.section = "问答题"
            return

        if row["type"] == "index" or (row["type"] == "ref_text" and (not self.mode or re.match(r"^\[\d+\]",clean))):
            return
        if ((heading or (marker_text and len(clean) <= 30)) and BACK_MATTER.match(clean)
                and not re.search(r"答案|题解|解答", clean)):
            self.mode, self.section, self.active = "", "", None
            self.back_matter = True
            return
        if row["type"] in PAGE_METADATA or self.back_matter:
            return
        if detected == "body" or heading and CHAPTER.match(clean):
            self.mode, self.section, self.active = "", "", None
            return

        if self.mode == "answer" and marker_text:
            heading_and_keys = ANSWER_SECTION.match(clean)
            if heading_and_keys:
                next_mode, next_kind = layout.section(heading_and_keys[1])
                if next_mode == "section" and next_kind:
                    offset = raw.find(clean) + heading_and_keys.end()
                    keys = choice_key(raw[offset:])
                    if keys:
                        self.section,self.active=TYPE_LABEL[next_kind],None
                        self._record_choice_key(row,[(n,letters,(a+offset,b+offset),(v+offset,w+offset))
                                                     for n,letters,(a,b),(v,w) in keys])
                        return
        section = SECTION.match(clean)
        if (section or detected == "section") and marker_text:
            if self.mode or heading:
                self.mode = self.mode or "question"
                self.section = section[1] if section else TYPE_LABEL[kind]
                self.active = None
            return
        if not self.mode or not self.section or CREDITS.fullmatch(clean):
            return

        repaired = anchors.get(row["id"])
        if repaired and self.mode == "answer" and repaired["section"] == self.section:
            self.begin(repaired["number"], row, (0, 0))
            if self.active is not None:
                self.active["number_evidence"] = repaired["evidence"]
                self.piece(row)
            return
        if self.mode == "answer" and "选择题" in self.section:
            if row["type"] == "table":
                self.answer_tables[row["id"]] = (self.section, row)
                expected = {number for section,number in self.questions if section==self.section}
                accepted = table_keys.get(row["id"], {})
                valid = [(n, letters, None, None) for n,letters in sorted(accepted.items()) if n in expected]
                self._record_choice_key(row, valid, from_table=True)
                self.active = None
                return
            if marker_text:
                keys = choice_key(raw)
                if keys:
                    self._record_choice_key(row, keys)
                    return
        if row["type"] in VISUAL | DISPLAYS:
            self.piece(row)
            return
        masked = masked_math(raw)
        starts = list(NUM.finditer(masked))
        head = starts[0] if starts and not raw[:starts[0].start()].strip() else None
        boundaries = [(head,head.end())] if head else []
        if self.mode == "question" and "选择题" in self.section:
            boundaries = _choice_starts(masked,starts,head,self.active)
        elif head and self.section in {"名词解释", "问答题", "简答题"} and self.mode == "question":
            for candidate in starts[1:]:
                last, body_start = boundaries[-1]
                gap = masked[body_start:candidate.start()].strip()
                if int(candidate[1]) == int(last[1])+1 and len(gap) >= 2:
                    boundaries.append((candidate,candidate.end()))
        if not boundaries:
            self.piece(row)
            return
        if not head and boundaries[0][0].start():
            self.piece(row,0,boundaries[0][0].start())
        for i,(mark,body_start) in enumerate(boundaries):
            self.begin(int(mark[1]),row,mark.span(1))
            if self.active:
                end=boundaries[i+1][0].start() if i+1<len(boundaries) else len(raw)
                self.piece(row,body_start,end)

    def assemble(self, rows, anchors=None, table_keys=None):
        anchors = anchors or {}
        table_keys = table_keys or {}
        if rows:
            # An overlapping option graphic may be emitted before its owning text block.
            # Only move visuals across adjacent text whose lower edge covers their top.
            rows = rows[:]
            for i in range(len(rows)-1):
                visual, text = rows[i:i+2]
                if (visual["type"] in VISUAL and text["page"] == visual["page"]
                        and NUM.match(masked_math(text["raw"])) and
                        text["bbox_pt"][1] < visual["bbox_pt"][1] < text["bbox_pt"][3]):
                    rows[i:i+2] = text, visual
        for row in rows:
            self.ingest(row, anchors, table_keys)
        # Several consecutive tables can contain one answer key. Compare
        # coverage only once the entire named answer section has been read.
        first_table = {}
        for section,row in self.answer_tables.values():
            first_table.setdefault(section,row)
        for section,row in first_table.items():
            missing = sorted(n for kind,n in self.questions if kind==section and
                             not self.answers.get((kind,n), {}).get("choice_answer"))
            if missing:
                self.flags.append({"kind":"answer_key_unverified","mode":"answer",
                                   "source":source_reference(row),"missing":missing})
        result = []
        for key, question in self.questions.items():
            question.pop("current_option", None)
            answer = self.answers.get(key)
            if answer is not None:
                answer.pop("current_option", None)
            else:
                question["flags"].append("source_answer_not_located")
            if not any(part["type"] in {"text", "formula_candidate"} for part in question["pieces"]):
                question["flags"].append("insufficient_stem")
            body = "".join(p.get("text", "") for p in question["pieces"])
            if FIGURE_CUE.search(body) and not any(p["type"] == "image_crop" for p in question["assets"]):
                question["flags"].append("referenced_image_not_located")
            if "选择题" in key[0]:
                labels = list(question["options"])
                if len(labels) < 2 or labels != list("ABCDEFGH"[:len(labels)]):
                    question["flags"].append("option_sequence_unverified")
                if question["assets"] and not FIGURE_CUE.search(body):
                    question["flags"].append("image_options_kept_as_group")
                if any(not option for option in question["options"].values()):
                    question["flags"].append("option_content_missing")
                if answer and any(k not in labels for k in answer.get("choice_answer", [])):
                    question["flags"].append("answer_option_not_found")
            all_parts = question["pieces"] + [part for option in question["options"].values() for part in option]
            if answer:
                all_parts += answer["pieces"]
            if any(part["type"] in {"formula_crop", "text_crop"} for part in all_parts):
                question["flags"].append("source_crop_needed")
            status = "insufficient" if "insufficient_stem" in question["flags"] else (
                "provisional" if question["flags"] else "candidate")
            result.append({**question, "chapter": self.chapter, "answer": answer,
                           "key": f"{self.chapter}:{key[0]}:{key[1]}", "status": status})
        return result
