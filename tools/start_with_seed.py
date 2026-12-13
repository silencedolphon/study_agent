"""Launch v1.1.0 from the existing Render start command."""
from __future__ import annotations

import os

from prepare_seed import MODEL_DIR, PROJECT_ROOT


def main() -> int:
    os.environ.setdefault("KB_HOME", str(PROJECT_ROOT / ".study_data"))
    os.environ.setdefault("STUDY_AGENT_INSTALLED_MODEL_DIR", str(MODEL_DIR))
    from dashboard import main as serve

    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
