"""Smoke-test the public Render routes against a fresh isolated example."""
from __future__ import annotations

import json
import os
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def verify(site):
    def request(path, data=None, status=200):
        req = Request(site + path, data=data, headers={"Origin": site})
        try:
            response = urlopen(req, timeout=90)
        except HTTPError as exc:
            if status != exc.code:
                raise
            response = exc
        with response:
            assert response.status == status, (path, response.status)
            return response.read()

    def get(path, **kw):
        return json.loads(request("/api/" + path + ("?" + urlencode(kw) if kw else "")))

    assert "学习看板 v1.1.0" in request("/").decode()
    info = get("firstrun")
    assert info.get("public_demo") and "credential" not in info
    sample = info["example"]
    subject = get("subjects")["current"]
    book = sample["book"]
    library = get("study-coach/library", doc_id=sample["lecture"])
    sections = library["outputs"][0]["sections"]
    slides = [item["slide"] for item in sections if item.get("slide")]
    assert len(slides) == 3
    for i, slide in enumerate(slides, 1):
        query = urlencode(dict(subject=subject, file=slide["file"], version=slide["version"], page=i))
        assert request("/api/study-coach/page?" + query).startswith(b"\x89PNG")
    print("OK: v1.1.0, example, three slides")
    assert sum(row.get("section_kind") == "terms" for row in sections) == 5
    assert any(row.get("section_kind") == "exam" for row in sections)
    pages = get("study-coach/textbook-pages", subject=subject, doc_id=book, start=1, end=2, numbering="pdf")
    assert len(pages["pages"]) == 2
    assert request(pages["pages"][0]["url"]).startswith(b"\x89PNG")
    course = get("review-selftest/courses", subject=subject)["courses"][0]["id"]
    assert course == sample["course"]
    assert get("review-selftest/state", subject=subject, course=course)["course"]["point_count"] == 3
    practice = get("review-selftest/practice", subject=subject, course=course)
    assert practice["filtered_count"] == 12 and practice["items"][0]["answer"]
    print("OK: terms, exam focus, textbook links, courses and practice")
    if site.startswith("http://127.0.0.1:"):
        for route in ("settings", "console/state", "share/download"):
            request("/api/" + route, status=403)
        for route in ("console/turn", "subjects/create", "review-selftest/start", "settings"):
            request("/api/" + route, b"{}", status=403)
        print("OK: private API and write protection")


def check():
    for key in list(os.environ):
        if key.startswith("KB_") or key.endswith(("_API_KEY", "_API_TOKEN")):
            del os.environ[key]
    os.environ["RENDER"] = "true"
    import start_with_seed
    from unittest.mock import patch

    def exercise(server):
        task = Thread(target=serve_forever, args=(server,), daemon=True)
        task.start()
        try:
            verify(f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
            task.join()

    sys.argv = ["start_with_seed.py", "--port", "0", "--no-open"]
    # Check the real launcher without exposing a local library or waiting for Ctrl+C.
    from http.server import HTTPServer
    serve_forever = HTTPServer.serve_forever
    with patch.object(HTTPServer, "serve_forever", exercise):
        assert start_with_seed.main() == 0


if __name__ == "__main__":
    check()
