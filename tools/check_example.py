"""Offline regression check for the shipped example; never opens a real user library."""
import json
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def check(root):
    for key in list(os.environ):
        if key.startswith("KB_") or key.endswith(("_API_KEY", "_API_TOKEN")):
            del os.environ[key]
    os.environ["KB_HOME"] = str(root)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from core import (config, db, subjects, starter, study_coach, review_practice,
                      review_selftest, textbook_kp, preview, study)
    assert config.ROOT == root.resolve()
    subjects.restore()
    config.ensure_dirs()
    for path in [config.DB_PATH, config.RAW_DIR / "existing.pdf", config.NOTES_DIR / "user.md",
                 subjects.registry_path(), config.ROOT / "config.local.json"]:
        path.write_bytes(b"existing")
        assert not starter.install_example()
        assert path.read_bytes() == b"existing"
        path.unlink()
    assert starter.install_example()
    assert not starter.install_example()
    with closing(db.connect()) as conn:
        db.init_db(conn)
        demo = starter.find_example(conn)
        assert demo and demo["chapter"] in study_coach.chapters(conn)
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 17
        if db.has_fts5(conn):
            assert conn.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH '等差数列'").fetchone()[0]
        for path, in conn.execute("SELECT abs_path FROM documents WHERE kind='pdf'"):
            assert Path(path).is_file() and Path(path).is_relative_to(root)
        courses = review_selftest.overview(conn)
        assert len(courses) == 1 and courses[0]["n_kps"] == 3
        assert not courses[0]["selftest"]["exists"]
        data = review_practice.view(conn, demo["course"], 0)
        assert data["filtered_count"] == 12
        for i in range(12):
            item = review_practice.view(conn, demo["course"], i)["items"][0]
            assert item["answer"] and item["answer_refs"] and item["refs"]
            assert item["exam_tag"]["status"] == "done"
        assert review_practice.view(conn, demo["course"], 0, tag="前项和计算")["filtered_count"] == 4
        sections = study_coach.library(conn, demo["chapter"])["outputs"][0]["sections"]
        assert sum(bool(s.get("slide")) for s in sections) == 3
        assert sum(s.get("section_kind") == "terms" for s in sections) == 5
        assert {s.get("section_kind") for s in sections} >= {"memory", "exam"}
        for section in sections:
            slide = section.get("slide")
            if slide:
                path = config.RAW_DIR / slide["file"]
                assert slide["version"] == ":".join(map(str, study_coach._version(path)))
        assert study.list_notes()[0]["kp_id"] == study_coach.point_id(sections[1])
        preview_path = preview.preview_out_file_per_chapter(demo["book"], 1)
        assert len(json.loads(preview_path.read_text(encoding="utf-8"))["subsections"]) == 3
        summary = textbook_kp.read_summary(demo["book"], 1)
        assert not summary.get("stale") and len(summary["points"]) == 3
    # Deleting a sample file must never cause an automatic restore.
    deck = config.RAW_DIR / starter.DECK
    deck.unlink()
    assert not starter.install_example() and not deck.exists()
    print("OK: new and existing libraries, search, textbook, slides, focus, terms, practice and notes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
