"""Typed access to the original timetable-pipeline CLI from the Study Desk."""

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

from . import timetable
from .school_timetable import pipeline_root

_ERRORS = {
    "E_AUTH": "登录状态失效，请在教务网页重新登录并保存新的会话文件。",
    "E_DETECT": "原管线没识别到教务系统，请核实学校或改用 HAR / JSON。",
    "E_PARSE": "原管线无法识别课表数据，请核对学期和文件内容是否来自课表页。",
    "E_NOT_IMPLEMENTED": "该适配器暂未实现，请改用 HAR / JSON。",
    "E_USAGE": "原管线没有接受当前参数，请核对文件、学校和学期。",
    "E_HTTP_STATUS": "原管线访问教务系统失败，请检查网络或稍后重试。",
    "E_OTHER": "原管线运行出错，请核对输入文件和系统状态。",
}


def _run(root, args, stop):
    # The configured checkout is the CLI entry point. Do not inherit model keys
    # or pass input as shell code, arguments are only paths and CLI options.
    environment = {key: value for key, value in os.environ.items()
                   if key.lower() in {"path", "systemroot", "windir", "temp", "tmp", "pathext",
                                      "http_proxy", "https_proxy", "no_proxy", "ssl_cert_file"}}
    with subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-m", "timetable", *args],
                          cwd=root, env=environment, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        while not stop.is_set():
            try:
                stdout, _ = process.communicate(timeout=0.25)
                return process.returncode, stdout
            except subprocess.TimeoutExpired:
                continue
        if process.poll() is None:
            process.kill()
        process.communicate()
        raise ValueError("本轮课表操作已停止。")


def _json_command(root, args, stop):
    status, stdout = _run(root, [*args, "--json-output"], stop)
    try:
        result = json.loads(stdout)
    except ValueError:
        result = {}
    if status == 0 and isinstance(result, dict) and result.get("ok"):
        return result
    code = result.get("code") if isinstance(result, dict) else None
    if code not in _ERRORS:
        code = "E_OTHER"
    # Some adapters include raw response fragments in failure diagnostics.
    return {"ok": False, "code": code, "exit_code": status, "message": _ERRORS[code]}


def _provided(raw, thread, turn):
    requested = raw.replace("\\", "/")
    boundary = r"(?<![a-zA-Z0-9:/])" + re.escape(requested) + r"(?=$|[\s\"'，。；、,;)）])"
    for recorded in (*thread.get("turns", []), turn):
        evidence = [recorded["prompt"], *[answer.get("custom", "") for card in recorded["actions"]
                                          if card["kind"] == "question" and card["status"] == "answered"
                                          for answer in card.get("answers", [])]]
        if raw and any(re.search(boundary, value.replace("\\", "/"), re.I) for value in evidence):
            return True
    return False


def _input_file(root, raw, command, thread, turn):
    raw = raw.strip().strip('"').strip("'")
    if not _provided(raw, thread, turn):
        raise ValueError("请用提问卡收集用户提供的本地文件路径，再调用课表管线。")
    path = Path(raw)
    if path.drive.startswith("\\\\"):
        raise ValueError("请使用本机的课表文件路径。")
    if not path.is_absolute():
        if path.anchor or ".." in path.parts:
            raise ValueError("请输入完整绝对路径，或使用相对于课表管线目录的文件路径。")
        path = (root / path).resolve()
        if not path.is_relative_to(root):
            raise ValueError("请为管线目录外的文件提供绝对路径。")
    else:
        path = path.resolve()
    extensions = {"extract": {".har"}, "import": {".json"}}
    if not path.is_file() or path.suffix.lower() not in extensions.get(command, {".txt", ".curl", ".har", ".cookies"}):
        raise ValueError("找不到指定文件，或文件扩展名与当前课表命令不匹配。")
    return path


def _options(args, *fields):
    return [part for field in fields if args.get(field)
            for part in ("--" + field.replace("_", "-"), args[field])]


def _review(data):
    if not isinstance(data, dict):
        raise ValueError("原课表产物的结构不是 timetable.json schema 1.0。")
    source, rows = data.get("source"), data.get("meetings")
    if data.get("schema_version") != "1.0" or not isinstance(source, dict) or not isinstance(rows, list):
        raise ValueError("原课表产物的结构不是 timetable.json schema 1.0。")
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("原课表产物包含无法读取的课程条目。")
    weeks = set()
    suspicious = []
    for row in rows:
        week_data = row.get("weeks")
        dates = week_data.get("weeks") if isinstance(week_data, dict) else None
        dates = [week for week in dates if type(week) is int] if isinstance(dates, list) else []
        weeks.update(dates)
        day, first, last = (row.get(key) for key in ("weekday", "start_period", "end_period"))
        issues = []
        if type(day) is not int or not 1 <= day <= 7:
            issues.append("星期异常")
        if type(first) is not int or type(last) is not int or not 1 <= first <= last:
            issues.append("节次异常")
        if not dates or min(dates) < 1 or max(dates) > 25:
            issues.append("周次待核对")
        if not row.get("teacher"):
            issues.append("缺教师")
        if not row.get("location"):
            issues.append("缺教室")
        if issues:
            suspicious.append({"course": row.get("course", ""), "weekday": day, "issues": issues})
    missing_teacher = sum(not row.get("teacher") for row in rows)
    missing_location = sum(not row.get("location") for row in rows)
    return {
        "schema_version": data["schema_version"], "source": {key: source.get(key) for key in
            ("vendor", "adapter", "university", "term", "term_start_date", "mode")},
        "meetings": len(rows), "courses": len({str(row.get("course") or "") for row in rows}),
        "week_min": min(weeks, default=None), "week_max": max(weeks, default=None),
        "missing_teacher": missing_teacher, "missing_location": missing_location,
        "missing_teacher_ratio": round(missing_teacher / len(rows), 4) if rows else None,
        "missing_location_ratio": round(missing_location / len(rows), 4) if rows else None,
        "suspicious": suspicious[:5], "suspicious_count": len(suspicious),
        "warnings": (data.get("warnings") or [])[:10],
        "warning_count": len(data.get("warnings") or []),
    }


def invoke(name, args, thread, turn):
    root = pipeline_root()
    stop = turn["stop"]
    if name == "timetable_cli_info":
        status, help_text = _run(root, ["--help"], stop)
        if status:
            raise ValueError("原课表管线的 --help 命令无法运行。")
        listing = _json_command(root, ["schools"], stop)
        if not listing["ok"]:
            return listing
        return {"ok": True, "cli_help": help_text, "schools": {
            key: {field: school.get(field) for field in ("name", "adapter", "term_hint")}
            for key, school in listing["schools"].items()
        }}

    if name in ("timetable_cli_review", "timetable_cli_stage"):
        entry = thread.get("timetable_outputs", {}).get(args["artifact_id"])
        if not entry:
            raise ValueError("请使用当前对话里原管线返回的产物编号。")
        artifact = entry["file"].resolve()
        if not artifact.is_relative_to(root / "out"):
            raise ValueError("原课表产物不在管线的 out 目录。")
        raw = artifact.read_bytes()
        stamp = hashlib.sha256(raw).hexdigest()
        data = json.loads(raw)
        review = _review(data)
        if name == "timetable_cli_review":
            entry["reviewed"] = stamp
            return {"ok": True, "output_file": str(entry["file"]), **review}
        if entry.get("reviewed") != stamp:
            raise ValueError("请先核对原始 timetable.json，再准备导入。")
        if not review["meetings"]:
            raise ValueError("原始课表没有课程，无法导入总览。")
        prepared = timetable.stage_import(data)
        return {"ok": True, "import_id": prepared["id"], "meetings": prepared["meetings"], "term": prepared["term"]}

    command = "inspect" if name == "timetable_cli_inspect" else args["command"]
    path = _input_file(root, args["input"], command, thread, turn)
    for field in ("url", "base_url"):
        if args.get(field) and not _provided(args[field], thread, turn):
            raise ValueError("教务网址请使用用户提供的地址或学校配置。")
    inspected = thread.setdefault("timetable_inspected", {})
    state = path.stat()
    stamp = (state.st_size, state.st_mtime_ns)
    if command == "inspect":
        result = _json_command(root, ["inspect", "--input", str(path), *_options(args, "school", "url")], stop)
        if not result["ok"]:
            return result
        detection = result["detection"]
        school = result.get("school")
        inspected[path] = {"stamp": stamp, "school": school}
        return {"ok": True, "input_name": path.name, "school": school,
                "detection": {key: detection.get(key) for key in ("vendor", "adapter", "confidence", "description")}}

    inspection = inspected.get(path, {})
    if command == "fetch" and inspection.get("stamp") != stamp:
        raise ValueError("请先调用原管线的 inspect 核对这份会话。")
    if command in ("fetch", "extract") and not args.get("term"):
        raise ValueError("请先确认要读取的学期。")
    school = args.get("school") or (inspection.get("school") or {}).get("id") or "my"
    if not re.fullmatch(r"[\w-]{1,80}", school):
        raise ValueError("学校编号请使用 schools 输出中的 id。")
    ident = secrets.token_hex(8)
    out_root = (root / "out").resolve()
    out = (out_root / school).resolve()
    if not out.is_relative_to(out_root) or not out_root.is_relative_to(root):
        raise ValueError("课表输出目录无效。")
    if (out / "timetable.json").exists() or (out / "timetable.json").is_symlink():
        out = out / ident
    cli_args = [command, "--har" if command == "extract" else "--input", str(path), "--out", str(out)]
    cli_args += _options(args, "term", "term_start", "school")
    if command == "fetch":
        if not args.get("school") and school != "my":
            cli_args += ["--school", school]
        cli_args += _options(args, "adapter", "base_url", "url")
    elif command == "import":
        cli_args += _options(args, "format")
    result = _json_command(root, cli_args, stop)
    if not result["ok"]:
        return result
    artifact = out / "timetable.json"
    if not artifact.is_file() or not artifact.resolve().is_relative_to(out_root):
        raise ValueError("原管线没有生成可读取的 timetable.json。")
    outputs = thread.setdefault("timetable_outputs", {})
    if len(outputs) >= 10:
        outputs.pop(next(iter(outputs)))
    outputs[ident] = {"file": artifact}
    return {"ok": True, "artifact_id": ident, "output_file": str(artifact), "stats": result.get("stats", {})}
