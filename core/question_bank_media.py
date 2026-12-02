"""Attach source visuals to questions read through the text-only index."""
from __future__ import annotations

from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
import re

from . import config, db, pdf_fidelity


_REF = re.compile(r"(?:p\.|slide\s+|para\s+)(\d+)(?:\s*[-–—]\s*(?:p\.\s*)?(\d+))?", re.I)
_FIGURE = re.compile(r"(?:如|见|根据|观察|参照|下|上)\s*(?:图|表)|[图表]\s*[\d一二三四五]")
_TABLE = re.compile(r"(?:如|见|根据|观察|参照|下|上)\s*表|表\s*[\d一二三四五]|表格")


def _positions(refs):
    positions = set()
    for ref in refs:
        match = _REF.search(ref.get("ref", ""))
        if match:
            start, end = int(match[1]), int(match[2] or match[1])
            positions.update(range(start, min(end, start + 32) + 1))
    return positions


def _part(kind, page, location, asset=None, table=None):
    return {"type": kind, "source": {"page": page, "location": location}, "asset": asset,
            **({"grid_candidate": table} if table else {})}


def _png_asset(image):
    image.thumbnail((3000, 3000))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    data = buffer.getvalue()
    if len(data) > pdf_fidelity.MAX_ASSET_BYTES:
        return None
    return {"sha256": pdf_fidelity._put_asset(data)}


def _pdf(path, pages, tables):
    import pymupdf

    output = defaultdict(list)
    with pymupdf.open(path) as pdf:
        for page_no in sorted(n for n in pages if 0 < n <= len(pdf)):
            page = pdf[page_no - 1]
            regions = [(i["bbox"], "image", None) for i in page.get_image_info()
                       if pymupdf.Rect(i["bbox"]).get_area() < page.rect.get_area() * .8]
            if page_no in tables:
                regions.extend((t.bbox, "table", [[{"text":str(cell)} if cell else None for cell in line]
                                                   for line in t.extract()]) for t in page.find_tables().tables)
            for box, kind, grid in regions:
                asset = pdf_fidelity.make_asset(pdf, {"page":page_no,"type":kind,"bbox_pt":box})
                if asset or grid:
                    output[page_no].append(_part(kind + "_crop",page_no,"PDF",asset,grid))
            if page_no in tables and not output[page_no]:
                asset = pdf_fidelity.make_asset(pdf, {"page":page_no,"type":"image","bbox_pt":list(page.rect)})
                if asset:
                    output[page_no].append(_part("image_crop",page_no,"PDF",asset))
    return output


def _slides(path, pages, digest):
    from PIL import Image
    from pptx import Presentation
    from . import figures

    source = Presentation(str(path))
    shapes = {}
    for n in sorted(pages):
        if 0 < n <= len(source.slides):
            shapes[n] = [s for s in source.slides[n-1].shapes if s.has_table or s.has_chart or s.shape_type == 13]
    selected = [n for n, regions in shapes.items() if regions]
    if not selected:
        return {}
    rendered, _ = figures.render_pages_cached(path, config.ROOT/"_work"/"question-bank-crops"/digest,
                                              kind="pptx", width=1920, pages=selected)
    output = defaultdict(list)
    for n, file in rendered.items():
        with Image.open(file) as image:
            for shape in shapes[n]:
                x, y = image.width / source.slide_width, image.height / source.slide_height
                box = (max(0,int(shape.left*x)),max(0,int(shape.top*y)),
                       min(image.width,int((shape.left+shape.width)*x)),
                       min(image.height,int((shape.top+shape.height)*y)))
                if box[0] >= box[2] or box[1] >= box[3]:
                    continue
                with image.crop(box) as crop:
                    asset = _png_asset(crop)
                if asset:
                    output[n].append(_part("table_crop" if shape.has_table else "image_crop",n,"幻灯片",asset))
    return output


def _word(path, pages):
    from docx import Document
    from PIL import Image

    doc = Document(str(path))
    output = defaultdict(list)
    number = 0
    for paragraph in doc.paragraphs:
        number += int(bool((paragraph.text or "").strip()))
        if number not in pages:
            continue
        for link in paragraph._p.xpath(".//a:blip"):
            ident = link.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
            target = paragraph.part.related_parts.get(ident)
            if not target or not target.content_type.startswith("image/"):
                continue
            try:
                with Image.open(BytesIO(target.blob)) as image:
                    asset = _png_asset(image)
            except OSError:
                continue
            if asset:
                output[number].append(_part("image_crop",number,"Word 段落",asset))
    for i, table in enumerate(doc.tables, number + 1):
        if i in pages:
            grid = [[{"text":cell.text} for cell in row.cells] for row in table.rows]
            output[i].append(_part("table_crop",i,"Word 表格",table=grid))
    return output


def attach(doc, items):
    path = Path(doc["abs_path"] or "")
    digest = doc["content_hash"]
    if (not items or not path.is_file() or path.suffix.lower() not in {".pdf",".pptx",".docx"}
            or not re.fullmatch(r"[a-f0-9]{64}",digest)):
        return []
    targets = []
    counts = Counter()
    for item in items:
        for field, refs, text in (("visuals",item["refs"],item["stem"]),
                                   ("answer_visuals",item["answer_refs"],item["answer"])):
            pages = _positions(refs)
            if text and pages:
                counts.update(pages)
                targets.append((item,field,text,pages))
    if not targets:
        return []
    if db.sha256_file(path) != digest:
        return ["源文件内容已变化，图表裁片需要重新入库后才能附上。"]
    pages = set(counts)
    table_pages = {n for _,_,text,pp in targets if _TABLE.search(text) for n in pp}
    if path.suffix.lower() == ".pdf":
        visuals = _pdf(path,pages,table_pages)
    elif path.suffix.lower() == ".pptx":
        visuals = _slides(path,pages,digest)
    else:
        visuals = _word(path,pages)
    missing = 0
    for item,field,text,locations in targets:
        # For shared pages only attach a visual when the question explicitly refers to it
        # and the page has one unambiguous visual.
        values = [part for n in sorted(locations) for part in visuals.get(n,())
                  if counts[n] == 1 or _FIGURE.search(text) and len(visuals[n]) == 1]
        if values:
            item[field] = values
        elif _FIGURE.search(text):
            item["incomplete"] = True
            missing += 1
    return [f"{missing} 处图表的归属未确认，已保留原文出处。"] if missing else []
