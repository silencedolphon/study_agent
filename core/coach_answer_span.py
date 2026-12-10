"""Find an unambiguous printed answer boundary without inventing missing text."""
from dataclasses import dataclass
import re
import unicodedata

from core import question_bank_layout as layout


_CHAPTER_ITEM = re.compile(r"^[ \t]*(\d{1,3})[ \t]*[-‐‑‒–—－][ \t]*(\d{1,4})"
                           r"(?:[.．、:：)）](?!\d)[ \t]*|[ \t]+|$)")
_SECTION_ITEM = re.compile(r"^[ \t]*(\d{1,4})[ \t]*[.．、:：)）](?!\d)[ \t]*")
_SECTION_NUMBER = re.compile(r"^[一二三四五六七八九十\d]+[、.．]\s*")
_FOOTER = re.compile(r"^\s*[·•]?\s*\d{1,4}\s*[·•]\s*$")
_EXTRA_SECTION = re.compile(r"^(?:[一二三四五六七八九十\d]+[、.．]\s*)?(?:配比|比较)选择题[：:]?$")
_VISUAL = re.compile(r"\[(?:原图|原表|[^\]\n]*(?:识别失败|无法识别))[^\]\n]*\]")
_REFERENCE_PAGES = re.compile(r"^[（(]\s*\d{3,4}(?:\s*\\?[~～〜–—－-]\s*\d{3,4})?\s*[）)]\s*")
_CREDIT = re.compile(r"^[（(][\u3400-\u9fff]{2,4}(?:[ \t、]+[\u3400-\u9fff]{2,4})+[）)]$")


@dataclass(frozen=True)
class AnswerSpan:
    text: str
    start: int
    end: int


def _plain(line):
    return unicodedata.normalize("NFKC", line).strip().strip("#*【】[] ").strip()


def _heading(line):
    plain = _plain(line)
    if layout.section(plain)[0] not in ("section", "answers") and not _EXTRA_SECTION.fullmatch(plain):
        return ""
    return _heading_key(plain)


def _heading_key(line):
    base = _SECTION_NUMBER.sub("", _plain(line))
    return re.sub(r"(?:\([^)]*\)|(?:参考)?答案|[:：\s])+\Z", "", base)


def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def needs_image(text):
    return bool(_VISUAL.search(text))


def without_image_markers(text):
    return _VISUAL.sub("", text)


_PROOF_MODES = {"numbered_span", "original_image"}
ANSWER_FIELDS = ("answer", "answer_status", "coach_answer_refs", "coach_answer_figures", "coach_answer_check")


def preserve_verified_answer(previous, incoming):
    """A rerun cannot shorten an answer already verified against the original."""
    if (previous.get("coach_answer_check") or {}).get("mode") not in _PROOF_MODES:
        return False
    if (incoming.get("coach_answer_check") or {}).get("mode") not in _PROOF_MODES:
        return True
    old_text, new_text = (normalized(str(row.get("answer") or "")) for row in (previous, incoming))
    return (len(new_text) < len(old_text)
            or bool(previous.get("coach_answer_figures") and not incoming.get("coach_answer_figures")))


def extends_original_answer(previous, incoming):
    if (incoming.get("coach_answer_check") or {}).get("mode") != "numbered_span":
        return False
    old_refs = previous.get("coach_answer_refs") or []
    new_refs = incoming.get("coach_answer_refs") or []
    if not old_refs or not new_refs:
        return False
    old, new = old_refs[0], new_refs[0]
    if (old.get("file"), old.get("start")) != (new.get("file"), new.get("start")):
        return False
    short, full = (normalized(str(row.get("answer") or "")) for row in (previous, incoming))
    return bool(short and full.startswith(short) and len(full) > len(short))


def answer_text(span, *, reference_pages=False):
    return _without_page_note(span.text, reference_pages)


def _without_page_note(text, reference_pages):
    return _REFERENCE_PAGES.sub("", text).strip() if reference_pages else text


def quoted_answer(text, number, *, reference_pages=False):
    marker = (_CHAPTER_ITEM if re.search(r"[-‐‑‒–—－]", number) else _SECTION_ITEM).match(text)
    if marker is None:
        return None
    printed = "-".join(str(int(part)) for part in marker.groups())
    if printed != "-".join(str(int(part)) for part in re.findall(r"\d+", number)):
        return None
    return _without_page_note(text[marker.end():].strip(), reference_pages)


def numbered_span(pages, number, start, end, *, section="", terminal=False, unreadable=()):
    """Require the next printed item or an explicit boundary; retain every intervening line."""
    identity = re.fullmatch(r"(\d{1,3})\s*[-‐‑‒–—－]\s*(\d{1,4})|(\d{1,4})", number or "")
    if identity is None:
        return None
    chapter = int(identity[1]) if identity[1] else None
    wanted = int(identity[2] or identity[3])
    section = _heading_key(section)
    current_section = ""
    explicit_answer_area = any(layout.section(line) == ("answers", "")
                               for page, text in pages.items() if page not in unreadable
                               for line in text.splitlines())
    in_answers = not explicit_answer_area
    started = None
    last = 0
    body = []
    result = []

    def close(end_of_chapter=False):
        if end_of_chapter:
            while body and (not body[-1].strip() or _CREDIT.fullmatch(body[-1].strip())):
                body.pop()
        text = "\n".join(body).strip()
        if text:
            result.append(AnswerSpan(text, started, last))
        body.clear()

    for page, text in sorted(pages.items()):
        if started is not None and (page in unreadable or page > last + 1):
            body.clear()
            started = None
        if page in unreadable:
            current_section = ""
            continue
        for raw in text.splitlines():
            heading = _heading(raw)
            mode, kind = layout.section(raw)
            answer_banner = (mode, kind) == ("answers", "")
            if heading or answer_banner or layout._chapter(raw):
                if started is not None:
                    close()
                    started = None
                current_section = heading
                if answer_banner:
                    in_answers = True
                continue
            marker = (_CHAPTER_ITEM if chapter is not None else _SECTION_ITEM).match(raw)
            if marker:
                match_chapter = int(marker[1]) if chapter is not None else None
                match_number = int(marker[2] if chapter is not None else marker[1])
                same_scope = match_chapter == chapter and (not section or section == current_section)
                is_target = in_answers and same_scope and match_number == wanted and start <= page <= end
                if started is not None and (match_chapter != chapter or match_number == wanted + 1):
                    close()
                    started = None
                elif started is not None and is_target:
                    return None
                if is_target:
                    started = last = page
                    raw = raw[marker.end():]
            if started is not None and not _FOOTER.fullmatch(raw):
                body.append(raw)
                if raw.strip():
                    last = page
    if started is not None and terminal:
        close(end_of_chapter=True)
    return result[0] if len(result) == 1 else None
