"""Prepare the embedding model for the existing Render build command."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = PROJECT_ROOT / ".runtime" / "models" / "bge-small-zh-v1.5"


def main() -> int:
    if os.environ.get("EMBED_MODEL_DIR"):
        return 0
    return subprocess.call([
        sys.executable, "-X", "utf8", str(PROJECT_ROOT / "tools" / "download_model.py"),
        "--dir", str(MODEL_DIR),
    ])


if __name__ == "__main__":
    raise SystemExit(main())
