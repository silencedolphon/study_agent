"""Run independent source-backed question and answer extraction, then pair the results."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
import re
import unicodedata

from . import db, pdf_questions, question_bank_ai as candidates, question_bank_layout as layout, textbook
from .pdf_question_layout import Chapter, TYPE_LABEL, parts as source_parts, source_reference


_CHAPTER = re.compile(r"^第\s*[\d零〇一二三四五六七八九十百]+\s*章\s*")
_SCOPE = re.compile(r"(?:^|:)chapter-(\d+)(?:$|:)")
_TABLE_DIVIDER = re.compile(r"^:?-{2,}:?$")
_NO_TEXT = "原版面缺少可核对的文字或公式"
_TEX = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "&": r"\&", "%": r"\%",
        "$": r"\$", "#": r"\#", "_": r"\_", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}"}
_CELL_MATH = re.compile(r"\$\$(.+?)\$\$|\$(.+?)\$", flags=re.S)


def _name_keys(value):
    value = _CHAPTER.sub("", unicodedata.normalize("NFKC", str(value or "")).strip())
    # Some OCR titles append an English translation or a fragment of the next line.
    leading_han = re.match(r"^([\u3400-\u9fff](?:[\u3400-\u9fff\s、，（）()·—-]*[\u3400-\u9fff])?)", value)
    plain = re.sub(r"[\s\W_]+", "", value).casefold()
    han = re.sub(r"[^\u3400-\u9fff]", "", leading_han[1]) if leading_han else ""
    return {k for k in (plain, han) if k}


class ChapterNames:
    def __init__(self, docs, selected, catalog, conn=None):
        textbooks = {str(doc["id"]) for doc in selected if doc["kind"] == "textbook"}
        if not textbooks:
            textbooks = {str(doc["id"]) for doc in docs if doc["kind"] == "textbook"}
        self.catalog = {key: row for key, row in catalog.items() if key.split(":", 1)[0] in textbooks}
        self.names = defaultdict(set)
        for key, row in self.catalog.items():
            for name in _name_keys(row["label"]):
                self.names[name].add(key)
        if conn is not None:
            for doc in docs:
                if str(doc["id"]) not in textbooks or not doc.get("pdf_material_ready"):
                    continue
                try:
                    material, _ = pdf_questions.load_material(conn,doc)
                except ValueError:
                    continue
                for group in material["chapters"]:
                    key = f"{doc['id']}:{group['number']}"
                    if key in self.catalog:
                        for name in _printed_names(group):
                            for alias in _name_keys(name):
                                self.names[alias].add(key)

    def resolve(self, name, alternatives=()):
        keys = set().union(*(self.names.get(k,set()) for k in _name_keys(name)))
        if not keys:
            keys = set().union(*(self.names.get(k,set()) for value in alternatives for k in _name_keys(value)))
        return next(iter(keys)) if len(keys) == 1 else ""


def _printed_names(group):
    pages = defaultdict(set)
    for row in group["rows"]:
        if row["type"] != "header":
            continue
        match = textbook._CHAPTER_LINE.fullmatch(row["raw"].strip())
        if match and textbook._cn_to_int(match[1]) == group["number"] and match[2].strip():
            pages[match[2].strip()].add(row["page"])
    return [name for name, references in pages.items() if len(references) >= 2]


def _tex_text(value):
    escaped = "".join(_TEX.get(ch, ch) for ch in " ".join(value.split()))
    return r"\text{" + escaped + "}" if escaped else "{}"


def _table_cell(value):
    output, at = [], 0
    for match in _CELL_MATH.finditer(value):
        formula = match[1] or match[2]
        if _TEX_FORMULA_FORBIDDEN.search(formula) or formula.count("{") != formula.count("}"):
            continue
        output.append(_tex_text(value[at:match.start()]))
        output.append("{" + formula + "}")
        at = match.end()
    output.append(_tex_text(value[at:]))
    return "".join(output)


_TEX_FORMULA_FORBIDDEN = re.compile(r"\\(?:begin|end|hline|def|includegraphics|href)\b|[&\n]")


def _latex_table(part, row):
    grid = part.get("grid_candidate")
    if grid:
        cells = [[str(cell.get("text") or "") if cell else "" for cell in line] for line in grid]
    else:
        cells = []
        for line in row.get("raw", "").splitlines():
            if not line.strip().startswith("|"):
                continue
            values = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if any(value and not _TABLE_DIVIDER.fullmatch(value) for value in values):
                cells.append(values)
    width = max(map(len,cells), default=0)
    if not width or not any(any(line) for line in cells):
        return ""
    rows = [" & ".join(_table_cell(cell) for cell in line + [""] * (width - len(line))) for line in cells]
    return r"\begin{array}{" + "l"*width + "}" + r" \\ ".join(rows) + r"\end{array}"


def _text_parts(parts, rows):
    result = []
    unavailable = False
    for part in parts:
        kind, source = part["type"], part["source"]
        row = rows.get(source["block_id"], {})
        if kind in {"text", "caption", "formula_candidate"}:
            result.append({key: value for key, value in part.items() if key != "asset"})
        elif kind == "table_crop" and (latex := _latex_table(part, row)):
            result.append({"type":"formula_candidate","latex":latex,"display":True,"source":source})
        else:
            # Crop-only content has no independently readable transcription.
            unavailable = True
            result.append({"type":"text","text":f"[{_NO_TEXT}]", "source":source})
    return result, unavailable


def _pdf_question(item, rows):
    pieces, missing = _text_parts(item["pieces"], rows)
    options = {}
    for key, old in item["options"].items():
        options[key], gap = _text_parts(old, rows)
        missing = missing or gap
    flags = set(item.get("flags") or ()) - {"source_answer_not_located"}
    # Images from an older payload are provenance only. The source page remains linked.
    if missing:
        flags.add("source_text_unavailable")
    return {**item, "pieces":pieces,"options":options, "assets":[], "answer":None,
            "flags":sorted(flags), "status":"provisional" if flags else "candidate"}


def _pdf_answer(number, section, entry, rows):
    pieces, gap = _text_parts(entry["pieces"], rows)
    answer = {"number":str(number),"type":section,"start":entry["start"],"pieces":pieces,"gap":gap}
    if entry.get("choice_answer"):
        answer["choice_answer"] = entry["choice_answer"]
    if entry.get("number_evidence"):
        answer["number_evidence"] = entry["number_evidence"]
    return answer


def _pdf_answer_index(groups):
    table_sources = {}
    index = candidates._answer_index(groups,table_sources)
    by_row = {row["id"]:row for row in table_sources.values()}
    for row in by_row.values():
        observed = defaultdict(dict)
        for reading in row.get("table",{}).get("ocr_candidates",()):
            text = unicodedata.normalize("NFKC",str(reading.get("text") or "")).strip()
            match = candidates._TABLE_KEY.fullmatch(text)
            if match and (reading.get("confidence") or 0) >= 0.72:
                observed[int(match[1]),int(match[2])][match[3]] = reading
        table = source_parts(row)
        for key, alternatives in observed.items():
            if len(alternatives) != 1:
                continue
            letters, reading = next(iter(alternatives.items()))
            # One printed number/letter pair in a single OCR box is stronger evidence
            # than the reading order of a flattened multi-column table.
            elsewhere = [entry for entry in index[key] if entry["start"]["block_id"] != row["id"]]
            index[key] = [*elsewhere, {"type":"选择题","start":source_reference(row),
                          "choice_answer":list(letters),"pieces":table,
                          "number_evidence":{"page":row["page"],"text":reading["text"],
                                             "confidence":reading["confidence"],"engine":"入库 OCR"}}]
    return index


def _selected(conn, ctx, doc, title, stage, descriptions):
    result = set()
    for batch in candidates._batches(descriptions, 18, 15000):
        ids = {row["id"] for row in batch}

        def valid(value):
            entries = value.get("items") if isinstance(value, dict) else None
            return (isinstance(entries, list) and len(entries) == len(ids) and
                    all(isinstance(row, dict) and row.get("id") in ids and type(row.get("keep")) is bool
                        for row in entries) and {row["id"] for row in entries} == ids)

        data = candidates._request(conn,ctx,doc, f"question-bank-{stage}-v2.txt",
                                   {"chapter":title,"items":batch},valid)
        result.update(row["id"] for row in data["items"] if row["keep"])
    return result


def _pdf_questions(conn, ctx, doc, title, group, seeds, rows):
    # Recovery uses ordered source spans. Its parser supplies no answer state.
    extra = candidates._rescue(conn,ctx,doc,title,group["number"],group["rows"],seeds,Chapter(group["number"]))
    values = [_pdf_question(item, rows) for item in [*seeds,*extra]]
    descriptions = [{"id":f"q{i}", "number":q.get("printed_number") or str(q["number"] or ""),
                     "type":q["section"], "page":q["start"]["page"],"stem":pdf_questions._plain(q["pieces"]),
                     "options":{key:pdf_questions._plain(parts) for key,parts in q["options"].items()}}
                    for i,q in enumerate(values)]
    chosen = _selected(conn,ctx,doc,title,"questions",descriptions)
    return [row for i,row in enumerate(values) if f"q{i}" in chosen]


def _answer_text(answer):
    return "".join(answer.get("choice_answer", ())) or (pdf_questions._plain(answer["pieces"]) if "pieces" in answer else answer["answer"])


def _answers(conn, ctx, doc, title, answers):
    unique = {}
    for answer in answers:
        text = _answer_text(answer)
        if not text or not text.replace(f"[{_NO_TEXT}]", "").strip():
            continue
        where = (answer["start"]["block_id"] if "start" in answer else
                 tuple(ref["chunk_id"] for ref in answer["answer_refs"]))
        key = (answer["number"], where, text)
        prior = unique.get(key)
        if prior is None or not prior["type"] and answer["type"]:
            unique[key] = answer
    values = list(unique.values())
    descriptions = [{"id":f"a{i}","number":answer["number"],"type":answer["type"],
                     "source":f"p.{answer['start']['page']}" if "start" in answer else
                         ", ".join(ref["ref"] for ref in answer["answer_refs"]),
                     "answer":_answer_text(answer)} for i,answer in enumerate(values)]
    chosen = _selected(conn,ctx,doc,title,"answers",descriptions)
    return [row for i,row in enumerate(values) if f"a{i}" in chosen]


def _number(value):
    value = str(value or "")
    return value.rsplit("-", 1)[-1] if re.fullmatch(r"\d+(?:-\d+)?", value) else ""


def _type(value):
    return next((kind for kind,label in TYPE_LABEL.items() if label == value), value)


def _same_kind(question, answer):
    left, right = _type(question), _type(answer)
    return not left or not right or left == right or ("choice" in (left,right) and {left,right} <= {"choice","single","multiple"})


def _pair(conn, ctx, doc, title, questions, answers, *, pdf):
    remaining = {f"a{i}":entry for i,entry in enumerate(answers)}
    numbered = defaultdict(list)
    for ident, answer in remaining.items():
        numbered[_number(answer["number"])].append(ident)
    selected = {}
    descriptions = []
    for i, question in enumerate(questions):
        number = _number(question["number"])
        kind = question["section"] if pdf else question.get("type", "")
        options = question["options"]
        letters = set(options) if pdf else {match[1].upper() for value in options if (match:=re.match(r"^([A-Ha-h])[.、:)）]",value))}
        possible = [ident for ident in numbered[number] if _same_kind(kind, remaining[ident]["type"])
                    and (not remaining[ident].get("choice_answer") or not letters or
                         set(remaining[ident]["choice_answer"]) <= letters)]
        descriptions.append({"id":f"q{i}", "number":number, "type":kind,
            "stem":(pdf_questions._plain(question["pieces"]) if pdf else question["stem"])[:800],
            "choices":possible[:8]})
    for batch in candidates._batches(descriptions, 16, 10000):
        allowed = {row["id"]:set(row["choices"]) & remaining.keys() for row in batch}
        options = {ident:{"number":remaining[ident]["number"],"type":remaining[ident]["type"],
                          "answer":_answer_text(remaining[ident])[:1700]}
                   for row in allowed.values() for ident in sorted(row)}

        def valid(value):
            pairs = value.get("pairs") if isinstance(value,dict) else None
            if not isinstance(pairs,list) or len(pairs) != len(allowed):
                return False
            if not all(isinstance(pair,dict) and pair.get("question") in allowed and
                       pair.get("answer") in ({""} | allowed[pair["question"]]) for pair in pairs):
                return False
            used = [pair["answer"] for pair in pairs if pair["answer"]]
            return {pair["question"] for pair in pairs} == allowed.keys() and len(used) == len(set(used))

        data = candidates._request(conn,ctx,doc,"question-bank-pair-v2.txt",
                                   {"chapter":title,
                                    "questions":[{**row,"choices":sorted(allowed[row["id"]])} for row in batch],
                                    "answers":options},valid)
        for pair in data["pairs"]:
            if pair["answer"]:
                selected[int(pair["question"][1:])] = remaining.pop(pair["answer"])
    return selected


def _parallel(pool, ctx, questions, answers, update):
    status = {"questions":"running","answers":"running","matching":"pending"}
    update(stage="parallel",stages=dict(status))

    def work(operation):
        with closing(db.connect(ctx.db_path, immediate=True)) as conn:
            return operation(conn)

    futures = {pool.submit(work, callback): kind for kind, callback in
               (("questions",questions),("answers",answers))}
    result, error = {}, None
    for future in as_completed(futures):
        kind = futures[future]
        try:
            result[kind] = future.result()
        except Exception as exc:
            error = error or exc
            status[kind] = "failed"
        else:
            status[kind] = "done"
        update(stages=dict(status))
    if error:
        raise error
    status["matching"] = "running"
    update(stage="matching",stages=dict(status))
    return result["questions"],result["answers"]


def _route(doc, catalog, names, number, name, default, aliases=()):
    if doc["kind"] == "textbook":
        key = f"{doc['id']}:{number}" if number else ""
        return key if key in catalog else ""
    if doc["kind"] == "courseware" and default:
        return default
    return names.resolve(name,aliases)


def _finish(state, seq, added, matched):
    state[0] += len(added)
    state[1] += matched
    return {"chapters_done":seq,"questions":state[0],"answers":state[1],"stage":"saved",
            "stages":{"questions":"done","answers":"done","matching":"done"}}


def extract_pdf(conn, ctx, doc, catalog, names, default, update):
    material,index = pdf_questions.load_material(conn,doc)
    warnings = [note.replace("重新摘取可补读","重新入库可补读") for note in material["warnings"]]
    chapters = sorted(material["chapters"],key=lambda group: (not group["number"],group["number"]))
    rows = {row["id"]:row for group in chapters for row in group["rows"]}
    answer_index = defaultdict(list)
    for (number, question_no), records in _pdf_answer_index(chapters).items():
        answer_index[number].extend(_pdf_answer(question_no,entry["type"],entry,rows) for entry in records)
    stats = [0,0]
    misplaced = 0
    update(chapters_total=len(chapters))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for seq, group in enumerate(chapters,1):
            number,name = group["number"],group["name"]
            title = f"第 {number} 章 {name}".strip() if number else "未标章节"
            update(chapter=title)
            parser,seeds = pdf_questions.assemble_group(group)
            seeds = candidates._compound_questions(group) or seeds
            nearby = [*answer_index[number], *(_pdf_answer(n,section,entry,rows) for (section,n),entry in parser.answers.items())]
            questions,answers = _parallel(pool,ctx,
                lambda c: _pdf_questions(c,ctx,doc,title,group,seeds,rows),
                lambda c: _answers(c,ctx,doc,title,nearby), update)
            pairs = _pair(conn,ctx,doc,title,questions,answers,pdf=True)
            key = _route(doc,catalog,names,number,name,default,_printed_names(group))
            if doc["kind"] != "textbook" and not key:
                misplaced += len(questions)
            label = catalog[key]["label"] if key else title
            for i,question in enumerate(questions):
                answer = pairs.get(i)
                question["answer"] = answer
                if not answer:
                    question["flags"].append("source_answer_not_located")
                elif answer["gap"]:
                    question["flags"].append("source_answer_text_unavailable")
                if question["flags"]:
                    question["status"] = "provisional"
            items = [pdf_questions._payload(doc,question,index,key,label) for question in questions]
            pdf_questions._save(conn,doc,items,preserve_answer=False)
            update(**_finish(stats,seq,items,len(pairs)))
    return _notes(warnings,stats,misplaced)


def _notes(warnings, stats, misplaced):
    if not stats[0]:
        warnings.append("未在入库文字中确认可摘取的题目。")
    if stats[1] < stats[0]:
        warnings.append(f"{stats[0]-stats[1]} 道题没有匹配到可核对的原文答案。")
    if misplaced:
        warnings.append(f"{misplaced} 道题没有匹配到唯一的教材章名，已放入「待归章」。")
    return warnings


def _raw_batch(conn, ctx, doc, parts, catalog, mapping, default):
    from . import question_bank as bank

    questions, answers = {}, []
    for part in parts:
        found, entries, issues = bank._extract_window(conn,ctx,doc,part,catalog,mapping,default)
        if any(issue.blocks_chapter for issue in issues):
            raise ValueError("摘题或答案输入段尚未完整处理，可继续重跑本章")
        for item in found:
            key = (*bank._item_key(item), item["scope"], item["type"], item["number"])
            if key not in questions or questions[key]["incomplete"] and not item["incomplete"]:
                questions[key] = {**item,"answer":"","answer_refs":[]}
        answers.extend(entries)
    return list(questions.values()), answers


def _inline_answers(parts):
    seen = set()
    for part in parts:
        number = ""
        for row in part:
            lines = row["text"].splitlines()
            for i,line in enumerate(lines):
                printed = layout.number_at_start(line)
                if printed:
                    number = printed
                match = re.match(r"^\s*(?:【|\[)?(?:参考答案|答案|解答)(?:】|\])?\s*[:：]\s*(\S.*)",line)
                if match and number:
                    end = next((at for at in range(i+1,len(lines))
                                if layout.number_at_start(lines[at]) or layout.section(lines[at])[0]),len(lines))
                    answer = "\n".join([match[1],*lines[i+1:end]]).strip()
                    key = (number, row["id"], answer)
                    if key not in seen:
                        seen.add(key)
                        yield {"number":number,"answer":answer,"scope":row["scope"],"type":row["type"],
                               "answer_refs":[{"chunk_id":row["id"],"ref":row["ref"]}]}


def _raw_answers(conn,ctx,doc,title,questions,answers,catalog,mapping,default):
    entries = [*_inline_answers(questions)]
    if answers:
        _, extracted = _raw_batch(conn,ctx,doc,answers,catalog,mapping,default)
        entries.extend(extracted)
    return _answers(conn,ctx,doc,title,entries)


def _scope_number(scope):
    match = _SCOPE.search(scope)
    return int(match[1]) if match else 0


def extract_text(conn,ctx,doc,catalog,mapping,names,default,update):
    from . import question_bank as bank

    questions,answers = defaultdict(list),defaultdict(list)
    indexed = {}
    for row in conn.execute("SELECT id,heading_path FROM chunks WHERE doc_id=?", (doc["id"],)):
        indexed[row["id"]] = next((heading[1] for bit in (row["heading_path"] or "").split(">")[1:]
                                   if (heading := bank._chapter_heading(bit))), "")
    for part in bank._windows(conn,doc["id"],doc["kind"]):
        area = answers if part[0]["mode"] == "answers" else questions
        area[part[0]["scope"]].append(part)
    if len(questions) == 1 and "" not in questions and "" in answers:
        answers[next(iter(questions))].extend(answers.pop(""))
    warnings = []
    unmatched = set(answers) - questions.keys()
    if unmatched:
        warnings.append(f"{sum(len(answers[scope]) for scope in unmatched)} 段答案缺少可配对的题目章节。")
    stats = [0,0]
    misplaced = 0
    ordered = sorted(questions,key=lambda scope:(not _scope_number(scope),_scope_number(scope)))
    update(chapters_total=len(ordered))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for seq,scope in enumerate(ordered,1):
            qparts, aparts = questions[scope], answers[scope]
            number = _scope_number(scope)
            heading = next((indexed.get(row["id"]) for part in qparts for row in part if indexed.get(row["id"])), "")
            title = f"第 {number} 章 {heading}".strip() if number else heading or bank._scope_label(scope)
            update(chapter=title)
            items, entries = _parallel(pool,ctx,
                lambda c:_raw_batch(c,ctx,doc,qparts,catalog,mapping,default)[0],
                lambda c:_raw_answers(c,ctx,doc,title,qparts,aparts,catalog,mapping,default),update)
            pairs = _pair(conn,ctx,doc,title,items,entries,pdf=False)
            key = _route(doc,catalog,names,number,heading,default)
            for i,item in enumerate(items):
                if doc["kind"] != "courseware" or key:
                    item["chapter"] = key
                item["chapter_label"] = catalog.get(item["chapter"],{}).get("label",title)
                if i in pairs:
                    item.update(answer=pairs[i]["answer"], answer_refs=pairs[i]["answer_refs"])
            if doc["kind"] != "textbook":
                misplaced += sum(not item["chapter"] for item in items)
            bank._save_chapter(conn,doc,items,[],preserve_answer=False)
            update(**_finish(stats,seq,items,len(pairs)))
    return _notes(warnings,stats,misplaced)
