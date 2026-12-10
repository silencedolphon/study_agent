"""Chapter-level completeness audit for workbook extraction.

Pure helpers only: no DB, no LLM. Imported by :mod:`core.study_coach` to keep the
per-chapter contract explicit and testable.
"""

# Manifest section type -> intake type used by the existing question bank.
# Keep in sync with core.coach_workbook.TYPES.
SECTION_TYPES = {
    "single_choice", "multiple_choice", "matching", "comparison",
    "terminology", "fill_blank", "true_false", "short_answer", "calculation",
}

_MANIFEST_TYPES = {
    "single_choice": "single_choice", "single": "single_choice", "单选题": "single_choice",
    "multiple_choice": "multiple_choice", "multiple": "multiple_choice", "多选题": "multiple_choice",
    "matching": "matching", "配比选择题": "matching", "comparison": "comparison", "比较选择题": "comparison",
    "terminology": "terminology", "definition": "terminology", "名词解释": "terminology",
    "fill_blank": "fill_blank", "blank": "fill_blank", "填空题": "fill_blank",
    "true_false": "true_false", "judgment": "true_false", "是非题": "true_false", "判断题": "true_false",
    "short_answer": "short_answer", "short": "short_answer", "written": "short_answer",
    "问答题": "short_answer", "简答题": "short_answer", "论述题": "short_answer",
    "calculation": "calculation", "计算题": "calculation",
}


def canonical_type(value):
    """Map any known label to the manifest vocabulary (unknown -> other)."""
    text = str(value or "").strip()
    if not text:
        return "other"
    return _MANIFEST_TYPES.get(text, _MANIFEST_TYPES.get(text.lower(), "other"))


def expected_positions(chapter):
    """{(section_key, number)} declared by the layout manifest for one chapter."""
    return {(str(section["key"]), int(number))
            for section in chapter.get("sections", [])
            for number in range(int(section["first"]), int(section["last"]) + 1)}


def section_types(chapter):
    return {str(section["key"]): canonical_type(section.get("type"))
            for section in chapter.get("sections", [])}


def answered(item):
    """A question counts as answered when it carries text/figures or is marked absent."""
    if str(item.get("answer") or "").strip():
        return True
    if item.get("coach_answer_figures") or item.get("answer_pieces"):
        return True
    return item.get("answer_status") == "absent"


def positions_of(items, chapter_number):
    """{(section_key, number): item} for items belonging to this original chapter."""
    found = {}
    for item in items:
        meta = item.get("coach_workbook")
        if not meta or meta.get("chapter") != chapter_number:
            continue
        try:
            key = (str(meta["section"]), int(meta["number"]))
        except (KeyError, TypeError, ValueError):
            continue
        found[key] = item
    return found


def audit(chapter, items):
    """Audit one original chapter against the manifest.

    ``items`` may mix stored payloads and freshly staged items; later entries win.
    Returns a dict with everything the caller needs to explain a rejection.
    """
    expected = expected_positions(chapter)
    seen = positions_of(items, chapter.get("number"))
    types = section_types(chapter)
    missing = sorted(expected - seen.keys())
    answerless = sorted(pos for pos, item in seen.items() if not answered(item))
    type_mismatch = []
    for pos, item in seen.items():
        declared = item.get("section_type") or (item.get("coach_workbook") or {}).get("section_type")
        if not declared:
            continue  # payloads written before section_type existed are tolerated
        expected_type = types.get(pos[0])
        if expected_type and canonical_type(declared) != expected_type:
            type_mismatch.append((pos, declared))
    type_mismatch.sort()
    unknown = sorted(pos for pos in seen if pos[0] not in types)
    return {
        "expected": len(expected),
        "submitted": len(seen),
        "missing": missing,
        "answerless": answerless,
        "absent": sorted(pos for pos, item in seen.items() if item.get("answer_status") == "absent"),
        "type_mismatch": type_mismatch,
        "unknown_sections": unknown,
        "ok": not missing and not answerless and not type_mismatch and not unknown,
    }


def describe(pairs, limit=16):
    """'题型 1 第 3 题' style summary for error messages."""
    labels = []
    for section, number in pairs[:limit]:
        labels.append(f"题型 {section} 第 {number} 题")
    more = "" if len(pairs) <= limit else f" 等 {len(pairs)} 题"
    return "、".join(labels) + more


_LETTERS = "ABCDE"


def group_keys(options, figures, provided=None):
    """配比/比较题共用选项的字母表。

    - 调用方显式给了 option_keys 就用它（图形选项必须给）；
    - 文本选项按数量推出 A..；
    - 只给图形又没给字母时返回空列表，由调用方决定是否拒收。
    """
    if provided is not None:
        keys = [str(k).strip().upper() for k in provided]
        bad = [k for k in keys if k not in _LETTERS or keys.count(k) > 1]
        if bad:
            raise ValueError("共用选项字母只能是 A–E 且不重复。")
        return keys
    count = len(options or [])
    if count:
        return list(_LETTERS[:count])
    return []


def group_error(options, figures, keys):
    """组选项的验收结论：返回错误信息或 None。"""
    if not options and not figures:
        return "请先提交本组共用的选项文本或选项原图。"
    if not keys:
        if figures:
            return "图形共用选项必须同时给出 option_keys（如 [\"A\",\"B\",\"C\",\"D\",\"E\"]），否则无法把答案字母对应到图上。"
        return None
    size = len(options) if options else len(figures)
    if len(keys) != size:
        return f"共用选项有 {size} 项，但 option_keys 给了 {len(keys)} 个。"
    return None

