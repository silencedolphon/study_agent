"""Launch the standalone Study Agent release."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def default_data_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "StudyAgent"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "StudyAgent"


def main() -> int:
    parser = argparse.ArgumentParser(description="学习看板 Study Agent v1.1.0")
    parser.add_argument("--version", action="version", version="Study Agent 1.1.0")
    parser.add_argument("--data-dir", type=Path, default=default_data_dir(), help="学习看板数据目录")
    parser.add_argument("--no-open", action="store_true", help="启动时不打开浏览器")
    parser.add_argument("--no-example", action="store_true", help="首次启动时使用空白资料库")
    args = parser.parse_args()
    data_dir = args.data_dir.expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    # Isolate this installation from other projects or an active Harness shell.
    for key in tuple(os.environ):
        if key in {"KB_SETTINGS_FILE", "EMBED_MODEL_DIR", "STUDY_TIMETABLE_PIPELINE"} or (
            key.startswith(("KB_", "CONSOLE_")) or key.endswith(("_API_KEY", "_API_TOKEN"))
        ):
            os.environ.pop(key, None)
    os.environ["KB_HOME"] = str(data_dir)
    os.environ["STUDY_AGENT_INSTALLED_MODEL_DIR"] = str(default_data_dir() / "models" / "bge-small-zh-v1.5")

    from tools import dashboard
    argv = ["--host", "127.0.0.1", "--port", "1037"]
    if args.no_example:
        argv.append("--no-example")
    if args.no_open:
        argv.append("--no-open")
    return dashboard.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
