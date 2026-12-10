"""Persist the PDF crop-aware question stream using the regular question bank."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import re
import unicodedata
import zlib

from . import pdf_fidelity, share_content, textbook
from .pdf_fidelity_format import PAGE_METADATA
from .pdf_number_recovery import OriginalAnswers
from .pdf_question_layout import Chapter, TYPE_LABEL

_PAGE = re.compile(r"p\.\s*(\d+)(?:\s*[-–—~至]\s*(?:p\.)?\s*(\d+))?", re.I)
_TYPES = {label:key for key,label in TYPE_LABEL.items()}
MATERIAL_VERSION = 1


def _normalized(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def prepare(path, parsed, chunks, chapters, source_chapters):
    """Attach OCR rows and verified answer readings to the chapter vector chunks."""
    import pymupdf

    names = {ch.number: ch.name for ch in chapters.body}
    pages = defaultdict(list)
    for chunk in chunks:
        match = _PAGE.fullmatch(chunk.source_ref or "")
        if not match:
            continue
        number = textbook.indexed_chapter_number(chunk.heading_path)
        start, end = int(match[1]), int(match[2] or match[1])
        entry = (chunk.ord, _normalized(chunk.text), end - start)
        for page in range(start, end + 1):
            pages[number, page].append(entry)

    groups = defaultdict(list)
    bindings = {}
    warnings = list(parsed["warnings"])
    unlinked = set()
    number = 0
    for row in parsed["rows"]:
        page = row["page"]
        assigned = source_chapters.get((page, row["order"] + 1))
        if assigned is not None:
            number = assigned
        elif row["type"] not in PAGE_METADATA:
            continue
        # An OCR page header can actually be the “参考答案” section marker.
        # Keep its layout record under the preceding indexed chapter.
        # Front matter belongs in the library but should not supply questions.
        # A file without recognizable chapters can still be read as one group.
        if number == 0 and chapters.body:
            continue
        candidates = pages.get((number, page), [])
        if not candidates and row["type"] not in PAGE_METADATA:
            unlinked.add(page)
        if not candidates:
            continue
        excerpt = _normalized(row["raw"])[:36]
        matching = [entry for entry in candidates if len(excerpt) >= 4 and excerpt in entry[1]]
        bindings[row["id"]] = min(matching or candidates, key=lambda entry: entry[2])[0]
        groups[number].append(row)

    if unlinked:
        warnings.append("部分原页区域未关联到同章向量块。PDF 页 " +
                        "、".join(str(page) for page in sorted(unlinked)[:12]) + "。")
    inputs = []
    with pymupdf.open(path) as original:
        recovery = OriginalAnswers(original, pdf_fidelity.make_asset)
        for number, rows in groups.items():
            chapter = Chapter(number)
            items = chapter.assemble(rows)
            anchors, table_keys = {}, {}
            try:
                table_keys = recovery.tables(chapter.answer_tables, items)
                anchors = recovery.numbers(rows, items)
            except (OSError, ValueError, RuntimeError):
                warnings.append(f"第 {number} 章原页答案补读不可用，已保留原文。")
            inputs.append({"number": number, "name": names.get(number, ""), "rows": rows,
                           "anchors": anchors, "tables": table_keys})
    return zlib.compress(json.dumps({"version": MATERIAL_VERSION, "warnings": warnings,
                                     "bindings": bindings, "chapters": inputs},
                                    ensure_ascii=False, separators=(",", ":")).encode())


def _references(index, start, parts):
    refs = []
    seen = set()
    for source in (start, *(p["source"] for p in parts)):
        ref = (index[source["block_id"]], source["page"])
        if ref not in seen:
            refs.append({"chunk_id": ref[0], "ref": f"p.{ref[1]}"})
            seen.add(ref)
    return refs

def _plain(parts):
    bits=[]
    for part in parts:
        if part["type"]=="formula_candidate":
            fence="$$" if part["display"] else "$"
            label=(part.get("label") or {}).get("display","")
            bits.append(fence+part["latex"]+fence+(" "+label if label else ""))
        elif part.get("text"):
            bits.append(part["text"])
        else:
            bits.append({"table_crop":"[原表]","image_crop":"[原图]","formula_crop":"[公式见原图]",
                         "text_crop":"[文字见原图]"}.get(part["type"],"[见原图]"))
    return "\n".join(bits).strip()

def _chapter_key(doc_id, number, name, catalog, default):
    if not number:
        return default or ""
    own=f"{doc_id}:{number}"
    if own in catalog:
        return own
    label=f"第 {number} 章 {name}".strip()
    matches=[key for key,item in catalog.items() if _normalized(item["label"])==_normalized(label)]
    if name and len(matches)==1:
        return matches[0]
    return own

def _payload(doc, item, index, default_key, title):
    body=item["pieces"]
    options=item["options"]
    answer=item.get("answer")
    original_answer=answer["pieces"] if answer else []
    refs=_references(index,item["start"],body+[part for parts in options.values() for part in parts])
    answer_refs=_references(index,answer["start"],original_answer) if answer else []
    stem=_plain(body) or "[原题待识别]"
    return {
        "stem":stem,"options":[f"{letter}. {_plain(pieces)}".strip() for letter,pieces in options.items()],
        "number":str(item.get("printed_number") or item["number"] or ""),"type":_TYPES[item["section"]],
        "scope":f'chapter-{item["chapter"]}' if item["chapter"] else "",
        "chapter":default_key,"chapter_label":title,"refs":refs,"answer_refs":answer_refs,
        "answer":("".join(answer["choice_answer"]) if "choice_answer" in answer else _plain(original_answer)) if answer else "",
        "incomplete":item["status"]!="candidate","fidelity":pdf_fidelity.VERSION,
        "fidelity_status":item["status"],"fidelity_flags":item["flags"],
        "pieces":body,"option_pieces":options,"answer_pieces":original_answer,
        "answer_number_evidence":answer.get("number_evidence") if answer else None,
        "fidelity_origin":item["start"]["block_id"] if not item["number"] else "",
        "source_tag":share_content.source_tag(doc),
    }

def _save(conn,doc,items,*,preserve_answer=True):
    from .question_bank import _json,_signature
    from . import question_bank_repair as repair

    alias=repair.hidden_clause(conn,"id")
    rows=conn.execute(f"SELECT id,payload FROM question_bank_items WHERE doc_id=? AND source_hash=? AND {alias}",
                      (doc["id"],doc["content_hash"])).fetchall()
    previous=defaultdict(list)
    for row in rows:
        existing=json.loads(row["payload"])
        previous[_identity(existing)].append((row["id"],existing))
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        fresh=conn.execute("SELECT content_hash FROM documents WHERE id=?",(doc["id"],)).fetchone()
        if not fresh or fresh[0]!=doc["content_hash"]:
            raise ValueError("资料已改变，请重新摘取")
        for item in items:
            identity=_identity(item)
            prior=previous.get(identity,[])
            exact=[pair for pair in prior if pair[1].get("fidelity") or
                   re.sub(r"\s+","",str(pair[1].get("stem") or ""))==re.sub(r"\s+","",item["stem"])]
            old=exact[0] if len(exact)==1 else prior[0] if len(prior)==1 else None
            ident=old[0] if old else _signature([doc["id"],"pdf",*identity])[:28]
            if old and old[1].get("share_source_id"):
                item["share_source_id"]=old[1]["share_source_id"]
            if preserve_answer and old and not item["answer"] and old[1].get("answer"):
                for key in ("answer", "answer_refs", "answer_pieces", "answer_number_evidence"):
                    item[key] = old[1].get(key, item[key])
                item["fidelity_flags"] = [flag for flag in item["fidelity_flags"] if flag != "source_answer_not_located"]
                if not item["fidelity_flags"] and item["fidelity_status"] == "provisional":
                    item.update(incomplete=False, fidelity_status="candidate")
            conn.execute("""INSERT INTO question_bank_items(id,doc_id,chunk_id,source_hash,chapter,payload)
                VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET chunk_id=excluded.chunk_id,
                source_hash=excluded.source_hash,payload=excluded.payload,
                chapter=CASE WHEN question_bank_items.manual_chapter THEN question_bank_items.chapter ELSE excluded.chapter END""",
                (ident,doc["id"],item["refs"][0]["chunk_id"],doc["content_hash"],item["chapter"],_json(item)))

def _identity(item):
    scope, kind, number, origin = (str(item.get(k) or "") for k in ("scope","type","number","fidelity_origin"))
    prefix, sep, seq = number.partition("-")
    if sep and prefix.isdigit() and seq.isdigit() and scope == f"chapter-{prefix}":
        number = str(int(seq))
    return scope, kind, number, origin


def decode_material(payload):
    try:
        data = json.loads(zlib.decompress(payload))
    except (ValueError, TypeError, zlib.error) as exc:
        raise ValueError("保真摘题数据无法读取。请在「资料」中重新入库。") from exc
    if not isinstance(data, dict) or data.get("version") != MATERIAL_VERSION or not isinstance(data.get("chapters"), list):
        raise ValueError("保真摘题数据需要更新。请在「资料」中重新入库。")
    return data


def load_material(conn, doc):
    prepared = conn.execute("SELECT payload FROM pdf_question_material WHERE doc_id=? AND source_hash=?",
                            (doc["id"], doc["content_hash"])).fetchone()
    if not prepared:
        raise ValueError("这份 PDF 缺少入库时生成的保真摘题数据。请在「资料」中按章入库后再摘题。")
    data = decode_material(prepared[0])
    blocks = dict(conn.execute("SELECT c.ord,c.id FROM chunks c JOIN embeddings e ON e.chunk_id=c.id "
                               "WHERE c.doc_id=?", (doc["id"],)).fetchall())
    if not blocks or any(order not in blocks for order in data["bindings"].values()):
        raise ValueError("保真摘题数据和向量块不一致。请在「资料」中重新入库。")
    return data, {ident: blocks[order] for ident, order in data["bindings"].items()}


def assemble_group(group):
    chapter = Chapter(group["number"])
    tables = {ident: {int(k): value for k, value in entries.items()}
              for ident, entries in group["tables"].items()}
    return chapter, chapter.assemble(group["rows"], group["anchors"], tables)


def process(conn,doc,catalog,default,update):
    data, index = load_material(conn, doc)
    warnings = list(data["warnings"])
    groups = data["chapters"]
    found = answered = 0
    update(chapters_total=len(groups))
    for n, group in enumerate(groups, 1):
        number, name = group["number"], group["name"]
        label = f"第 {number} 章 {name}".strip() if number else "未标章节"
        update(chapter=label, stage="questions")
        chapter, items = assemble_group(group)
        if not items:
            update(chapters_done=n)
            continue
        key = _chapter_key(doc["id"], number, name, catalog, default)
        payloads = [_payload(doc, item, index, key, label) for item in items]
        update(stage="matching")
        _save(conn, doc, payloads)
        found += len(payloads)
        answered += sum(bool(p["answer"]) for p in payloads)
        if chapter.flags:
            kinds = {"number_gap":"编号跳号", "duplicate_number":"重复编号",
                     "unassigned_content":"内容归属不明", "answer_key_unverified":"答案表待核对"}
            counts = Counter(flag["kind"] for flag in chapter.flags)
            details = "、".join(f"{kinds.get(kind,kind)} {count}" for kind,count in counts.items())
            pages = sorted({flag["source"]["page"] for flag in chapter.flags})
            where = "、".join(str(page) for page in pages[:6]) + (" 等" if len(pages) > 6 else "")
            warnings.append(f"{label}：{details}。PDF 物理页 {where}。")
        update(chapters_done=n, questions=found, answers=answered, stage="saved")
    if not found:
        warnings.append("在已入库的 PDF 版面块中未找到可确认的题目段。")
    return warnings
