"""Launch v1.1.0 from the existing Render start command."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from urllib.parse import urlparse

from prepare_seed import MODEL_DIR, PROJECT_ROOT


# A shared Render instance has no account isolation. Only expose the shipped
# example and an explicit set of reading endpoints. New routes are private by default.
DEMO_READS = frozenset("""
/ /index.html /img/slide /api/firstrun /api/subjects /api/stats /api/docs /api/doc
/api/notes /api/notes/by_kp /api/note /api/raw /api/chunk /api/search /api/knowledge-links
/api/kps /api/kp /api/terms /api/page-kps /api/teach-page /api/mindmap /api/mindmap/kp
/api/summary-kp /api/queue /api/timetable /api/mistakes /api/review/coursewares
/api/preview/options /api/preview/chapters /api/preview/doc /api/preview/progress
/api/textbook-kp/doc /api/textbook-kp/due /api/textbook-batch/progress /api/ingest/progress
/api/study-coach/library /api/study-coach/terms /api/study-coach/options
/api/study-coach/page /api/study-coach/textbook-pages /api/question-bank /api/question-bank/crop
/api/review-selftest/courses /api/review-selftest/state /api/review-selftest/practice
/api/review-selftest/mistakes
""".split())


def demo_handler(base):
    class DemoHandler(base):
        public_demo = True

        def do_GET(self):
            path = urlparse(self.path).path
            if path in DEMO_READS or path.startswith("/assets/katex/"):
                return super().do_GET()
            return self._read_only()

        def _read_only(self):
            self.close_connection = True
            self._json({"error": "在线示例仅供阅读和练习，请在本机版使用这项功能。"}, 403)

        do_POST = _read_only

    return DemoHandler


def main() -> int:
    default = PROJECT_ROOT / ".study_data"
    os.environ.setdefault("STUDY_AGENT_INSTALLED_MODEL_DIR", str(MODEL_DIR))
    home = Path(os.environ.get("KB_HOME") or default).resolve()
    if os.environ.get("RENDER") == "true" and home == default:
        with tempfile.TemporaryDirectory(prefix="study-example-") as tmp:
            os.environ["KB_HOME"] = tmp
            from dashboard import Handler, main as serve

            return serve(handler=demo_handler(Handler))

    os.environ.setdefault("KB_HOME", str(default))
    from dashboard import main as serve

    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
