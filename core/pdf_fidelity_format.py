"""Normalize OCR formulas while retaining raw readings and original regions."""
import json
import re
import subprocess
import unicodedata

import numpy as np
import pymupdf

from . import config

MATH = re.compile(r'\$\$(.*?)\$\$|(?<!\$)\$([^$\r\n]+)\$|\\\((.*?)\\\)|\\\[(.*?)\\\]', re.S)
DISPLAYS = {"formula", "equation", "interline_equation"}
IMAGES = {"image", "chart", "figure"}
PAGE_METADATA = {"header", "footer", "page_number"}
NUMBER_SENTENCE = re.compile(r"[0-9]+(?:\.[0-9]+)?\s*[。．！？；，、]")
TAG = re.compile(r"\\tag\{\s*式\s*\(\s*([0-9]+(?:[-–－][0-9]+)+)\s*\}\s*$")

CJK = re.compile(r"[\u3400-\u9fff]+")
QUANTITY = re.compile(
    r"(?<![0-9.])([+-]?[0-9]+(?:\.\s*[0-9]+)?)\s*(μg|mg|kg|ml|g|h|l)"
    r"(?:\s*/\s*(ml|l|kg|h))?(?![a-z0-9/])", re.I)

def compile_math(expressions):
    if not expressions:
        return []
    js = """const fs = require("fs"), katex = require(process.argv[1]);
const rows = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(rows.map(([latex, displayMode]) => {
  try {
    katex.renderToString(latex, {displayMode, strict: "error", throwOnError: true, trust: false});
    return null;
  } catch (error) { return error.message; }
})));
"""
    probe = [[r"\frac{x}{2}", True], ["x^{", False]]
    process = subprocess.run(["node", "-e", js, str(config.BUNDLE_ROOT / "core/frontend/vendor_katex.js")], input=json.dumps(probe+expressions),
                             text=True, encoding="utf-8", capture_output=True, check=True, timeout=30)
    answers = json.loads(process.stdout)
    assert answers[0] is None and isinstance(answers[1], str)
    return answers[2:]

def source_rect(page, bbox, padding=2):
    x0, y0, x1, y1 = bbox
    return (pymupdf.Rect(x0*page.rect.width, y0*page.rect.height,
                         x1*page.rect.width, y1*page.rect.height)
            + pymupdf.Rect(-padding, -padding, padding, padding)) & page.rect


def quantities(value):
    value = unicodedata.normalize("NFKC", value).replace(r"\mu", "μ").replace("µ", "μ")
    value = re.sub(r"\\(?:mathrm|text)\s*\{([^{}]*)\}", r"\1", value)
    value = re.sub(r"(?:μ|(?<![A-Za-z])u)\s+g\b", "μg", value)
    value = re.sub(r"(?<![a-z])ug(?![a-z])", "μg", value, flags=re.I)
    result = {}
    for number, unit, denominator in QUANTITY.findall(value):
        key = unit.lower() + ("/" + denominator.lower() if denominator else "")
        result.setdefault(key, set()).add(re.sub(r"\s+", "", number))
    return result

def read_single_line(reader, page, rect):
    pixmap = page.get_pixmap(clip=rect, dpi=260, alpha=False)
    rgb = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
    recognized, _ = reader.text_recognizer([rgb[:, :, ::-1].copy()])
    return recognized[0] if recognized else ("", 0)

def adapt_formula(ident, latex, display, is_table):
    result = {"id": ident, "raw": latex, "display": display, "confidence": None, "flags": []}
    if not display and NUMBER_SENTENCE.fullmatch(latex.strip()):
        return {**result, "status": "plain_text", "text": latex.strip(),
                "flags": ["plain_number_followed_by_punctuation"]}
    normalized = latex.strip()
    match = TAG.search(normalized)
    if match:
        normalized = normalized[:match.start()].rstrip()
        # Store the recognized identifier independently. The label's parentheses are
        # display formatting; raw OCR and the original crop remain available.
        result["label"] = {"id": match[1], "raw": match[0], "display": f"式({match[1]})"}
    result["latex"] = normalized
    result["status"] = "candidate"
    if is_table:
        result["flags"].append("table_formula_requires_cell_alignment")
        result["status"] = "source_crop"
    if CJK.search(normalized):
        # CJK inside an existing \text group can be legitimate. Raw CJK reaching
        # strict KaTeX is kept for review without changing any recognized character.
        outside_text = re.sub(r"\\text\s*\{[^{}]*\}", "", normalized)
        if CJK.search(outside_text):
            result["flags"].append("unverified_cjk_in_math")
            result["status"] = "source_crop"
    # Separate trailing sentence punctuation from ordinary inline math.
    if not display and normalized and normalized[-1] in "。！？；":
        result["following_text"] = normalized[-1]
        result["latex"] = normalized[:-1].rstrip()
    return result

def reader_parts(block):
    def source_part(reason):
        return {"type": "source_crop", "reason": reason, "asset": block.get("asset")}

    def math_part(formula):
        if formula["status"] == "source_crop":
            return source_part(formula["flags"])
        if formula["status"] == "plain_text":
            return {"type": "text", "text": formula["text"]}
        return {"type": "formula_candidate", "id": formula["id"], "latex": formula["latex"],
                "display": formula["display"], "label": formula.get("label")}

    kind = block["type"]
    if kind in PAGE_METADATA:
        return []
    if kind in IMAGES or kind == "table":
        reason = "original_image" if kind in IMAGES else block["table"]["reason"]
        labels = [{"type": "caption", "text": item["content"], "bbox": item.get("bbox")}
                  for item in block["captions"] if "content" in item]
        return [source_part(reason), *labels]
    if kind in DISPLAYS:
        return [math_part(block["formulas"][0])]
    parts, start = [], 0
    for formula in block["formulas"]:
        left, right = formula["raw_span"]
        if left > start:
            parts.append({"type": "text", "text": block["raw"][start:left]})
        parts.append(math_part(formula))
        if formula.get("following_text") and formula["status"] == "candidate":
            parts.append({"type": "text", "text": formula["following_text"]})
        start = right
    if start < len(block["raw"]):
        parts.append({"type": "text", "text": block["raw"][start:]})
    return parts

