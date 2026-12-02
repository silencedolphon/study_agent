"""Local bridge from the dashboard to the timetable-pipeline checkout."""

import json
import os
from pathlib import Path
import subprocess
import sys

from . import config, timetable


def pipeline_root():
    configured = os.environ.get("STUDY_TIMETABLE_PIPELINE", "").strip()
    roots = ([Path(configured).expanduser()] if configured else
             [config.BUNDLE_ROOT.parent / "timetable-pipeline",
              Path(r"D:\论文复现2\timetable-pipeline")])
    for root in roots:
        if (root / "timetable" / "cli.py").is_file():
            return root.resolve()
    raise ValueError("未找到教务课表管线。请在 .env 中将 STUDY_TIMETABLE_PIPELINE 设为原管线目录。")


def prepare(payload):
    if not isinstance(payload, dict):
        raise ValueError("请提交教务课表。")
    mode = payload.get("mode")
    content = payload.get("content")
    term = timetable._term(payload.get("term", ""))
    start = timetable._date(payload.get("term_start_date", ""))
    if mode not in ("offline", "live") or not isinstance(content, str) or not content.strip():
        raise ValueError("请上传 HAR、JSON，或粘贴教务课表请求。")
    if len(content.encode("utf-8")) > (64 * 1024 if mode == "live" else 16 * 1024 * 1024):
        raise ValueError("文件太大，请只导出课表页的请求或直接保存接口的 JSON 响应。")
    if mode == "live" and not term:
        raise ValueError("在线读取需要指定学期。")
    root = pipeline_root()
    bridge = config.BUNDLE_ROOT / "tools" / "school_timetable_bridge.py"
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-B", str(bridge)],
            cwd=root, input=json.dumps({"mode": mode, "content": content, "term": term, "term_start_date": start},
                                       ensure_ascii=False), encoding="utf-8",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=110 if mode == "live" else 30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ValueError("读取教务课表超时，可以重新读取或改为导入 HAR / JSON。") from None
    except OSError:
        raise ValueError("无法启动本机课表抓取管线。") from None
    try:
        data = json.loads(process.stdout)
    except (TypeError, ValueError):
        data = None
    if process.returncode or not isinstance(data, dict):
        raise ValueError("课表管线没有返回可用结果。")
    if data.get("error"):
        raise ValueError(data["error"])
    try:
        return timetable.stage_import(data)
    except (AttributeError, KeyError, TypeError):
        raise ValueError("课表管线返回了格式不完整的课程安排。") from None
