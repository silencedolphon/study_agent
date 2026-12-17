"""Editable defaults for the dashboard's model workflows."""

from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Callable

from . import config


_LOCK = RLock()
_LIMIT = 100_000


def _path():
    return Path(config.ROOT) / "prompts.local.json"


def _read(*, strict=False):
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if not isinstance(data, dict) or any(not isinstance(v, str) for v in data.values()):
            raise ValueError("提示词覆盖文件格式无效。")
        return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if strict:
            raise
        return {}


def get(prompt_id, default):
    return _read().get(prompt_id, default)


def revision(prompt_id, default_revision):
    text = _read().get(prompt_id)
    if text is None:
        return default_revision
    fingerprint = sha256(text.encode("utf-8")).hexdigest()[:24]
    return f"{default_revision}:{fingerprint}"


def render(prompt_id, default, **values):
    """Insert known values once, leaving JSON and LaTeX braces untouched."""
    tokens = {"{" + key + "}": str(value) for key, value in values.items()}
    pattern = "|".join(map(re.escape, tokens))
    return re.sub(pattern, lambda match: tokens[match[0]], get(prompt_id, default))


def apply_blocks(group, data, keys):
    """Preserve existing fingerprints when no block was customized."""
    overrides = _read()
    updated = {key: overrides.get(f"{group}_{key}", data[key]) for key in keys}
    if any(value != data[key] for key, value in updated.items()):
        data.update(updated)
        encoded = json.dumps(updated, ensure_ascii=False, sort_keys=True).encode("utf-8")
        data["sha256"] = sha256(encoded).hexdigest()
        data["chars"] = sum(map(len, updated.values()))
    return data


def file_text(filename):
    return (Path(__file__).with_name("prompts") / filename).read_text(encoding="utf-8")


def _attribute(module, attr):
    return lambda: getattr(import_module(f"core.{module}"), attr)


def _block(module, path_function, tag):
    def read():
        path = getattr(import_module(f"core.{module}"), path_function)()
        from .kp_build import _grab
        return _grab(path.read_bytes().decode("utf-8"), tag, path)
    return read


@dataclass(frozen=True)
class Prompt:
    id: str
    label: str
    role: str
    default: Callable[[], str]
    placeholders: tuple[str, ...] = ()
    editable: bool = True


def _constant(prompt_id, label, module, attr, *placeholders, role="系统提示词"):
    return Prompt(prompt_id, label, role, _attribute(module, attr), placeholders)


def _file(prompt_id, label, filename):
    return Prompt(prompt_id, label, "系统提示词", lambda: file_text(filename))


def _md(group, module, path_function, items):
    return tuple(Prompt(f"{group}_{key}", label, "输入模板" if key.endswith("user") else "系统提示词",
                        _block(module, path_function, tag), tuple(fields.split()))
                 for key, label, tag, fields in items)


_GROUPS = (
    ("console", "操作台", (
        _constant("console_active", "学科主代理", "study_console", "DESK_PROMPT", "{base}", "{max_workers}", "{timetable}"),
        Prompt("console_base", "通用操作规则", "注入到 {base}", _attribute("study_console", "CONSOLE_BASE"), editable=False),
    )),
    ("timetable", "课程表", (
        _constant("timetable", "课程表操作与导入", "study_console", "TIMETABLE_PROMPT", "{credential_rule}"),
        Prompt("timetable_credential_rule", "课表凭据处理规则", "注入到 {credential_rule}",
               _attribute("study_console", "TIMETABLE_CREDENTIAL_RULE"), editable=False),
    )),
    ("coach", "章节学习通用指令", (
        _constant("coach_worker", "学习子代理", "study_coach", "_WORKER_TEMPLATE", "{task}", "{plan}"),
        _constant("coach_task", "章节任务通用模板", "study_coach", "_TASK_TEMPLATE", "{chapter}", "{feature}", "{policy}", "{instructions}", "{schema}"),
        Prompt("coach_policy", "资料读取与保存规则", "注入到 {policy}", _attribute("study_coach", "_TASK_POLICY"), editable=False),
    )),
    ("coach_lecture", "课件精讲", (
        _constant("coach_lecture", "课件精讲", "study_coach", "_LECTURE_PROMPT"),
        _constant("coach_math", "公式与单位排版（精讲、名词、考点共用）", "study_coach", "_COACH_MATH_PROMPT"),
        _constant("coach_lecture_quality", "精讲深度和跨章核验", "lecture_groups", "RUBRIC"),
        _constant("coach_lecture_citations", "精讲的教材溯源", "study_coach", "_LECTURE_TEXTBOOK_CITATIONS"),
        _constant("coach_lecture_memory", "课件末尾的记忆清单", "study_coach", "_LECTURE_MEMORY_PROMPT"),
    )),
    ("coach_questions", "摘取原题与答案", (
        _constant("coach_questions", "摘取原题与答案", "study_coach", "_QUESTIONS_PROMPT"),
        _constant("coach_question_sources", "摘题使用的原件", "study_coach", "_QUESTION_SOURCE_PROMPT"),
    )),
    ("coach_workbook", "习题集摘题", (
        _constant("coach_workbook_known", "习题集摘题 · 已登记版式", "study_coach", "_WORKBOOK_KNOWN_PROMPT"),
        _file("coach_workbook_transcribe", "已登记版式的转录步骤", "workbook-transcribe-v1.txt"),
        _constant("coach_workbook_detected", "习题集摘题 · 自动探测版式", "study_coach", "_WORKBOOK_DETECTED_PROMPT"),
    )),
    ("coach_terms", "重点名词", (
        _constant("coach_terms", "重点名词", "study_coach", "_TERMS_PROMPT"),
    )),
    ("coach_exam", "考点聚焦", (
        _constant("coach_exam", "考点聚焦", "study_coach", "_EXAM_PROMPT"),
        _constant("coach_exam_answers", "缺失原文答案的拟答阶段", "study_coach", "_EXAM_ANSWERS_PROMPT"),
        _constant("coach_exam_tags", "逐题考点标签", "study_coach", "_EXAM_TAGS_PROMPT"),
        Prompt("coach_exam_method", "考点研判参考方法", "由 coach_exam_method 提供",
               lambda: import_module("core.study_coach")._guidance_default("exam")),
    )),
    ("coach_selftest", "章节自测", (
        _constant("coach_selftest", "章节自测", "study_coach", "_SELFTEST_PROMPT"),
    )),
    ("review", "课程复习与自测", (
        _constant("review_generate", "出填空题 · 系统提示词", "review_selftest_harness", "_GENERATE_PROMPT", "{guidance}"),
        _constant("review_grade", "批改答卷 · 系统提示词", "review_selftest_harness", "_GRADE_PROMPT", "{guidance}"),
        _constant("review_generate_user", "出填空题 · 任务模板", "review_selftest_harness", "_GENERATE_USER", "{title}", role="任务模板"),
        _constant("review_grade_user", "批改答卷 · 任务模板", "review_selftest_harness", "_GRADE_USER", "{title}", role="任务模板"),
        Prompt("review_guidance", "自测的出题与批改流程", "注入到 {guidance}",
               lambda: import_module("core.review_selftest_harness")._review_guidance(), editable=False),
    )),
    ("textbook_import", "教材分章入库", (
        _constant("coach_textbook_import", "教材分章入库子代理", "study_coach", "_IMPORT_TEXTBOOK_PROMPT"),
    )),
    ("textbook", "教材知识点", (
        _constant("textbook_kp", "教材知识点与考试重点", "textbook_kp", "_SYSTEM"),
        _constant("textbook_terms", "教材知识点中的名词总结", "textbook_kp", "_TERMS_SYSTEM"),
        _constant("textbook_kp_user", "教材知识点 · 分段输入模板", "textbook_kp", "_USER_TEMPLATE",
                  "{title}", "{chapter}", "{chapter_name}", "{terms_instruction}", "{material}", role="输入模板"),
    )),
    ("knowledge_links", "跨课件知识点关联", (
        _constant("knowledge_links", "跨课件知识点关联分析", "knowledge_links_ai", "_SYSTEM"),
    )),
    ("preview", "章节预习", _md("preview", "preview", "prompt_file", (
        ("sys", "预习总结 · 系统提示词", "PROMPT-PREVIEW-SYS", ""),
        ("user", "预习总结 · 输入模板", "PROMPT-PREVIEW-USER", "{deck} {chapter} {heading_path} {n_pages} {page_label} {sections_outline} {chapter_material}"),
    ))),
    ("ingest", "资料入库与识图", (
        _constant("ingest_outline", "入库结构分析", "outline", "PROMPT_HEAD", role="输入指令"),
        _constant("figure_style", "含文字课件的图示说明", "figures", "SYSTEM_STYLE_PROMPT", role="图文指令"),
        _constant("figure_zero_text", "无文字层课件识图", "figures", "ZERO_TEXT_SYSTEM_PROMPT", role="图文指令"),
    ) + _md("structures", "structures", "prompt_file", (
        ("sys", "结构式识别 · 系统提示词", "PROMPT-STRUCT-SYS", ""),
        ("user", "结构式识别 · 输入模板", "PROMPT-STRUCT-USER", "{deck_title} {page} {reasons} {page_text}"),
    ))),
    ("chat", "知识库问答", (
        _constant("chat_system", "基于检索证据回答", "chat", "SYSTEM_PROMPT"),
        _constant("chat_expand", "检索查询改写", "chat", "EXPAND_PROMPT"),
    )),
    ("deck", "课件答疑", ()),
)

_PROMPTS = {prompt.id: prompt for _, _, prompts in _GROUPS for prompt in prompts}


def groups():
    overrides = _read()
    return [{"id": group_id, "label": label,
             "prompts": [{"id": p.id, "label": p.label, "role": p.role,
                          "editable": p.editable, "overridden": p.editable and p.id in overrides} for p in prompts],
             **({} if prompts else {"description": "此功能直接发送课件内容、对话与问题。"})}
            for group_id, label, prompts in _GROUPS]


def _default(prompt):
    text = prompt.default()
    return text, tuple(token for token in prompt.placeholders if token in text)


def detail(prompt_id):
    prompt = _PROMPTS.get(prompt_id)
    if not prompt:
        return {"error": f"提示词不存在：{prompt_id}"}
    try:
        default, placeholders = _default(prompt)
    except (OSError, ValueError, SystemExit) as err:
        return {"error": str(err)}
    overrides = _read()
    text = overrides.get(prompt_id, default) if prompt.editable else default
    return {"ok": True, "slot": prompt_id, "label": prompt.label, "role": prompt.role,
            "editable": prompt.editable, "overridden": prompt.editable and prompt_id in overrides, "text": text,
            "default_text": default, "placeholders": list(placeholders), "chars": len(text)}


def save(prompt_id, text=None, *, reset=False):
    prompt = _PROMPTS.get(prompt_id)
    if not prompt:
        return {"error": f"提示词不存在：{prompt_id}"}
    if not prompt.editable:
        return {"error": "此处是流程通用规则。"}
    try:
        default, placeholders = _default(prompt)
        if not reset:
            if not isinstance(text, str) or not text.strip() or len(text) > _LIMIT or "\0" in text:
                return {"error": f"请输入有效的提示词，最多 {_LIMIT} 字。"}
            text = text.replace("\r\n", "\n")
            missing = [token for token in placeholders if token not in text]
            if missing:
                return {"error": "请保留运行时占位符：" + "、".join(missing)}
        with _LOCK:
            old = _read(strict=True)
            updated = dict(old)
            if reset or text == default:
                updated.pop(prompt_id, None)
            else:
                updated[prompt_id] = text
            if updated != old:
                path = _path()
                temporary = None
                try:
                    with NamedTemporaryFile("w", dir=path.parent, prefix=".prompts-", suffix=".tmp",
                                            encoding="utf-8", delete=False) as file:
                        temporary = Path(file.name)
                        json.dump(updated, file, ensure_ascii=False, indent=2)
                        file.write("\n")
                    temporary.replace(path)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
    except (OSError, ValueError, SystemExit) as err:
        return {"error": str(err)}
    return detail(prompt_id)


def registered(prompt_id):
    return prompt_id in _PROMPTS
