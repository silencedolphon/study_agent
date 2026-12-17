"""Local PDF structure, original-region assets and portable question evidence."""
from __future__ import annotations

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import groupby
import json
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import zipfile

from . import config, db
from .pdf_fidelity_format import (DISPLAYS, IMAGES, MATH, PAGE_METADATA, adapt_formula,
                                  compile_math, quantities, read_single_line, source_rect)
from .pdf_table_grid import propose_grid

VERSION = "local-pdf-v1"
WINDOW = 32
_TABLE_TIMEOUT = 25
_LOCK = threading.RLock()
_SHA = re.compile(r"[a-f0-9]{64}")
_PIECE_FIELDS = ("pieces", "answer_pieces", "visuals", "answer_visuals")
MAX_ASSET_BYTES = 6*1024*1024
MAX_SHARE_BYTES = 8*1024*1024
UNIT_FRAGMENT = re.compile(r"(?<=\d)\s*(?:mL|L|mg|g)\s*/\s*k(?=$|[^A-Za-z])")

def runtime():
    explicit = os.getenv("STUDY_LOCAL_MINERU_HOME")
    if explicit:
        return Path(explicit)
    root = config.BUNDLE_ROOT
    return root.parent/"ocr-pilot" if root.name == "workspace" and (root.parent/"README-LAB.md").is_file() else None

def enabled():
    flag = os.getenv("STUDY_LOCAL_PDF_OCR")
    return flag != "0" and (flag == "1" or runtime() is not None)

def _cache():
    return config.ROOT/"_work"/"pdf-fidelity"

def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cached_structure(digest):
    """Read prepared page layout without starting the full fidelity pipeline."""
    path = _cache() / VERSION / digest / "structure.json"
    if not _SHA.fullmatch(digest) or not path.is_file():
        return None
    try:
        result = _read(path)
    except (OSError, ValueError):
        return None
    return result if (isinstance(result, dict) and result.get("version") == VERSION
                      and result.get("source_sha256") == digest and isinstance(result.get("rows"), list)) else None


def use_for_doc(doc):
    return bool((enabled() or doc.get("pdf_material_ready")) and doc.get("kind") in {"textbook","exam"} and
                Path(doc.get("abs_path") or doc.get("path") or "").suffix.lower()==".pdf")

def _asset_file(digest):
    if not isinstance(digest, str) or not _SHA.fullmatch(digest):
        raise ValueError("原图裁片标识无效")
    return _cache()/"assets"/digest[:2]/(digest+".png")

def _put_asset(data):
    digest = sha256(data).hexdigest()
    target = _asset_file(digest)
    if not target.is_file():
        _atomic(target,data)
    return digest

def make_asset(pdf,row):
    import pymupdf
    original = pdf[row["page"]-1]
    padding = 0 if row.get("type") == "table" else 2
    rect = (pymupdf.Rect(row["bbox_pt"])+pymupdf.Rect(-padding,-padding,padding,padding)) & original.rect
    if rect.is_empty or not rect.is_valid:
        return None
    # A pathological poster can have enormous physical dimensions. Retain a
    # legible crop within the same byte/pixel bounds as exported evidence.
    dpi = min(300, max(24, int(72*3800/max(rect.width,rect.height))))
    png = original.get_pixmap(clip=rect,dpi=dpi,alpha=False).tobytes("png")
    if len(png)>MAX_ASSET_BYTES:
        return None
    return {"sha256":_put_asset(png),"dpi":dpi,"crop_bbox_pt":list(rect)}

def _mineru_python(home):
    return home/"mineru-venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")

def _parse_window(pdf, home, folder, lo, hi, mode):
    import pymupdf
    name = f"p{lo+1}-{hi+1}-{mode}"
    cached = folder/(name+".json")
    if cached.is_file():
        found = _read(cached)
        if isinstance(found,list) and len(found)==hi-lo+1:
            return found
    with tempfile.TemporaryDirectory(prefix="pdf-ocr-",dir=folder) as directory:
        temporary = Path(directory)
        segment = temporary/(name+".pdf")
        with pymupdf.open() as dest:
            dest.insert_pdf(pdf,from_page=lo,to_page=hi)
            dest.save(segment,garbage=4,deflate=True)
        command = [str(_mineru_python(home)), "-B", "-X", "utf8",
                   str(config.BUNDLE_ROOT/"tools/local_mineru.py"), str(home.resolve()),
                   str(segment), "-o", str(temporary/"out"), "--format", "zip", "--tier","basic",
                   "--ocr-mode",mode]
        subprocess.run(command,check=True,timeout=420,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        with zipfile.ZipFile(temporary/"out"/(name+".zip")) as archive:
            raw = json.loads(archive.read("structured_content.json"))["pages"]
        if [p["page_idx"] for p in raw] != list(range(hi-lo+1)):
            raise ValueError("本地识别页序与原件不一致")
        found = [entry["blocks"] for entry in raw]
        _atomic(cached,_encode(found))
        return found

def _row(page,number,index,block,digest):
    bbox = source_rect(page,block["bbox"],0)
    raw, kind = str(block.get("content") or ""), block["type"]
    row = {"type":kind,"id":f"P{number}-B{index:02d}", "page":number, "order":index,
           "raw":raw,"bbox_pt":list(bbox),"source_sha256":digest,"confidence":None,
           "captions":block.get("captions") or [],"footnotes":block.get("footnotes") or [],
           "formulas":[],"warnings":[]}
    if kind in DISPLAYS:
        formula = adapt_formula(row["id"],raw,True,False)
        formula["raw_span"] = [0,len(raw)]
        row["formulas"].append(formula)
    elif kind not in IMAGES | PAGE_METADATA:
        for i, match in enumerate(MATH.finditer(raw),1):
            position,value = next((j,s) for j,s in enumerate(match.groups()) if s is not None)
            formula = adapt_formula(f'{row["id"]}-I{i}',value,position in (0,3),kind=="table")
            formula["raw_span"] = list(match.span())
            row["formulas"].append(formula)
    return row

def _table_worker(path):
    worker=config.BUNDLE_ROOT/"tools/local_pdf_table.py"
    try:
        result = subprocess.run([sys.executable,"-X","utf8","-B",str(worker),str(path)],
                                capture_output=True,encoding="utf-8",timeout=_TABLE_TIMEOUT,check=True)
        return propose_grid(json.loads(result.stdout))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status":"source_crop","reason":"table_worker_unavailable_or_timed_out"}

def _quality(pdf,rows):
    from .pdf_rapid import rapid_reader

    formulas = [f for row in rows for f in row["formulas"] if "latex" in f]
    try:
        checks = compile_math([[f["latex"],f["display"]] for f in formulas])
    except (ValueError, OSError, subprocess.SubprocessError, AssertionError):
        checks = ["strict_validator_unavailable"]*len(formulas)
    for f,error in zip(formulas,checks,strict=True):
        f["strict_ok"] = error is None
        if error:
            f["status"] = "source_crop"
            f["flags"].append("strict_katex_failure")
        if f["latex"].count(r"\langle") != f["latex"].count(r"\rangle"):
            f["status"]="source_crop"
            f["flags"].append("unbalanced_angle_delimiters")

    reader=None
    tables=[]
    for row in rows:
        page=pdf[row["page"]-1]
        if row["formulas"] or row["type"] in IMAGES | DISPLAYS | {"table","unread_page"} or UNIT_FRAGMENT.search(row["raw"]):
            row["asset"]=make_asset(pdf,row)
            if not row["asset"]:
                row["warnings"].append("原图裁片无法获取")
        if row["type"]=="table":
            tables.append((row,_asset_file(row["asset"]["sha256"]) if row["asset"] else None))
        rect=source_rect(page,[v/(page.rect.width if i%2==0 else page.rect.height)
                               for i,v in enumerate(row["bbox_pt"])],3)
        if rect.is_empty or rect.height>0.035*page.rect.height:
            continue
        for f in row["formulas"]:
            vals=quantities(f["raw"]) if f["status"]=="candidate" and not f["display"] else {}
            if len(vals)!=1 or sum(map(len,vals.values()))!=1:
                continue
            if "line_recheck" not in row:
                try:
                    if reader is None:
                        reader=rapid_reader(detect=False)
                    value,score=read_single_line(reader,page,rect)
                    row["line_recheck"]={"text":value,"confidence":float(score)}
                except (OSError,ValueError,RuntimeError):
                    row["line_recheck"]={"error":True}
            secondary=row["line_recheck"]
            (unit, first),=vals.items()
            other=quantities(secondary.get("text","")).get(unit,set())
            if len(other)==1 and first!=other and secondary["confidence"]>=0.65:
                f["status"]="source_crop"
                f["flags"].append("quantity_conflict")
                f["quantity_check"]={"unit":unit,"first":sorted(first),"second":sorted(other)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=pool.map(lambda pair:_table_worker(pair[1]) if pair[1] else
                          {"status":"source_crop","reason":"source_crop_unavailable"},tables)
        for (row,_), outcome in zip(tables,outcomes,strict=True):
            row["table"]=outcome
    return rows

def _retry_window(pdf, home, folder, lo, hi, mode, errors, notify=None):
    """Keep good pages, bisect failed spans, and persist successful repairs."""
    if notify:
        notify(lo+1, hi+1, len(pdf))
    cache = folder / f"p{lo+1}-{hi+1}-{mode}.json"
    try:
        result = _parse_window(pdf, home, folder, lo, hi, mode)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile, KeyError, TypeError) as exc:
        errors.append({"start": lo+1, "end": hi+1, "error": type(exc).__name__,
                       "returncode": getattr(exc, "returncode", None)})
        result = [[] for _ in range(hi-lo+1)]
    missing = [i for i, blocks in enumerate(result) if not blocks]
    if not missing:
        return result
    if lo == hi:
        if cache.is_file():
            cache.unlink(missing_ok=True)
        return [[]]
    for _, run in groupby(enumerate(missing), lambda pair: pair[1]-pair[0]):
        indexes = [i for _,i in run]
        first, last = indexes[0], indexes[-1]
        middle = (first+last)//2
        spans = [(first,middle),(middle+1,last)] if len(indexes)==len(result) else [(first,last)]
        for a,b in spans:
            result[a:b+1] = _retry_window(pdf,home,folder,lo+a,lo+b,mode,errors,notify)
    _atomic(cache, _encode(result))
    return result


def recover_scans(path, pages):
    """Bound memory on desktop. A failed page must not discard its neighbours."""
    from . import extract
    res = extract.ExtractResult()
    engine = extract._get_ocr()
    pending = set(pages)
    if engine is not None:
        def run(batch, retry=False):
            try:
                part = extract.ocr_pdf_pages(path,batch,engine=engine,
                                             dpi=max(config.OCR_DPI,180) if retry else None)
            except Exception as exc:
                if len(batch)>1:
                    mid = len(batch)//2
                    run(batch[:mid])
                    run(batch[mid:])
                elif not retry:
                    run(batch,True)
                else:
                    res.warnings.append(f"第 {batch[0]} 页 OCR 失败：{type(exc).__name__}")
                return
            res.blocks.extend(part.blocks)
            res.warnings.extend(part.warnings)
            pending.difference_update(b.page for b in part.blocks if b.text.strip())
            if not retry:
                for page in batch:
                    if page in pending:
                        run([page],True)
        for i in range(0,len(pages),8):
            run(pages[i:i+8])
    res.meta["missing_pages"] = sorted(pending)
    if pending:
        res.warnings.append(f"仍有 {len(pending)} 页未识别，精讲须核对原图。")
    return res


def ensure(path,digest,notify=None):
    import pymupdf

    path=Path(path)
    if not isinstance(digest,str) or not _SHA.fullmatch(digest) or path.suffix.lower()!=".pdf":
        raise ValueError("PDF 原文件标识无效")
    if db.sha256_file(path)!=digest:
        raise ValueError("PDF 内容已变化，请重新入库")
    home=runtime()
    folder=_cache()/VERSION/digest
    cached=folder/"structure.json"
    with _LOCK:
        if cached.is_file():
            return _read(cached)
        if home is None or not (_mineru_python(home).is_file() and (home/"mineru-config.yaml").is_file()):
            raise ValueError("本地 PDF 识别运行库未配置")
        folder.mkdir(parents=True,exist_ok=True)
        warnings=[]
        errors=[]
        misses=[]
        rows=[]
        with pymupdf.open(path) as pdf:
            modes=("txt" if len(page.get_text().strip())>=30 else "ocr" for page in pdf)
            for mode,pages in groupby(enumerate(modes),lambda item:item[1]):
                group=[idx for idx,_ in pages]
                for offset in range(0,len(group),WINDOW):
                    lo,hi=group[offset],group[min(offset+WINDOW,len(group))-1]
                    parsed=_retry_window(pdf,home,folder,lo,hi,mode,errors,notify)
                    for index,result in enumerate(parsed,lo):
                        page=pdf[index]
                        if not result:
                            misses.append(index+1)
                            result=[{"type":"unread_page","bbox":[0,0,1,1],"content":""}]
                        rows.extend(_row(page,index+1,i,block,digest) for i,block in enumerate(result))
            if errors:
                _atomic(folder/"retry-report.json", _encode({"failures":errors,"remaining":misses}))
            if misses:
                warnings.append(f"本地识别未返回 {len(misses)} 页，已保留原页，重新摘取可补读。")
            result={"version":VERSION,"source_sha256":digest,"pages":len(pdf),
                    "rows":_quality(pdf,rows),"warnings":warnings,"missing_pages":misses}
            if not misses:
                _atomic(cached,_encode(result))
            return result

def extract_result(parsed, original):
    from .extract import Block, ExtractResult
    from .pdf_fidelity_format import reader_parts
    native={b.page for b in original.blocks if b.kind=="body"}
    blocks=[]
    missing=set(parsed["missing_pages"])
    for row in parsed["rows"]:
        page=row["page"]
        tag=row["type"]
        if tag in PAGE_METADATA and tag!="header":
            continue
        if tag=="unread_page":
            text=f"[原页 p.{page} 识别未完成]"
        elif tag=="table":
            cells=row["table"].get("cells") or []
            text="\n".join(" | ".join(cell["text"] if cell else "" for cell in values) for values in cells)
            text+=(f"\n[原表 p.{page}]")
        elif tag in IMAGES:
            text=" ".join(str(x.get("content") or "") for x in row["captions"])
            text+=(f" [原图 p.{page}]")
        else:
            text="".join(
                (("$$" if part.get("display") else "$")+part["latex"]+("$$" if part.get("display") else "$"))
                if part["type"]=="formula_candidate" else part.get("text",f"[公式回退原图 p.{page}]")
                for part in reader_parts(row))
            if tag=="header":
                # Printed running chapter headers help the existing chapter detector.
                if not re.match(r"^第\s*[一二三四五六七八九十百\d]+\s*章",row["raw"].strip()):
                    continue
                text=row["raw"]
        if not text.strip():
            continue
        x0,y0,x1,y1=row["bbox_pt"]
        heading=tag in {"paragraph_title","doc_title","header"}
        blocks.append(Block(text.strip(),page,row["order"]+1,"heading" if heading else "ocr",
                            1 if heading else 0,x0/72,y0/72,x1/72,y1/72))
    blocks.extend(b for b in original.blocks if b.page in missing & native)
    blocks.sort(key=lambda b:(b.page,b.para))
    warnings = list(original.warnings)
    if not missing:
        warnings = [line for line in warnings if "几乎没有文本层" not in line]
    return ExtractResult(blocks,{**original.meta,"ocr_pages":parsed["pages"]-len(missing),
                                 "pdf_fidelity":VERSION},[*warnings,*parsed["warnings"]])

def iter_assets(item):
    options=item.get("option_pieces")
    groups=[item.get(field) for field in _PIECE_FIELDS]
    if isinstance(options,dict):
        groups.extend(options.values())
    for group in groups:
        for part in group if isinstance(group,list) else ():
            asset=part.get("asset") if isinstance(part,dict) else None
            if isinstance(asset,dict) and isinstance(asset.get("sha256"),str):
                yield asset["sha256"]
    evidence=item.get("answer_number_evidence")
    if isinstance(evidence,dict) and isinstance(evidence.get("asset"),dict):
        yield evidence["asset"].get("sha256")

def crop_for_question(conn,ident,digest):
    path=_asset_file(digest)
    row=conn.execute("SELECT q.payload FROM question_bank_items q JOIN documents d "
                     "ON d.id=q.doc_id AND d.content_hash=q.source_hash WHERE q.id=?",(ident,)).fetchone()
    if not row or digest not in set(iter_assets(json.loads(row[0]))) or not path.is_file():
        return None
    data=path.read_bytes()
    return data if len(data)<=MAX_ASSET_BYTES and sha256(data).hexdigest()==digest else None

def portable_assets(item):
    result={}
    total=0
    for digest in dict.fromkeys(iter_assets(item)):
        if not isinstance(digest,str) or not _SHA.fullmatch(digest):
            continue
        path=_asset_file(digest)
        if not path.is_file() or total+path.stat().st_size>MAX_SHARE_BYTES:
            continue
        data=path.read_bytes()
        if sha256(data).hexdigest()!=digest:
            continue
        total+=len(data)
        result[digest]=base64.b64encode(data).decode("ascii")
    return result

def restore_assets(item):
    assets=item.pop("portable_pdf_crops",{})
    if not isinstance(assets,dict):
        return
    needed=set(iter_assets(item))
    total=0
    for digest,encoded in assets.items():
        if digest not in needed or not _SHA.fullmatch(digest) or not isinstance(encoded,str) or len(encoded)>MAX_ASSET_BYTES*4//3+4:
            continue
        try:
            data=base64.b64decode(encoded,validate=True)
        except (binascii.Error,ValueError):
            continue
        if total+len(data)>MAX_SHARE_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n") or sha256(data).hexdigest()!=digest:
            continue
        from PIL import Image
        try:
            with Image.open(BytesIO(data)) as image:
                if image.format!="PNG" or image.width*image.height>16_000_000:
                    continue
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        _put_asset(data)
        total+=len(data)
