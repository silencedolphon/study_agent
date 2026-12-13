"""First-run demo. Existing data directories are never upgraded by seeding."""
from __future__ import annotations

import os
import sqlite3
import shutil
import tempfile
from contextlib import closing
from pathlib import Path

from . import config, subjects

DECK = "课件/第1章 等差数列 · 示例课件.pdf"


def find_example(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='study_coach_outputs'").fetchone():
        return None
    row = conn.execute("""SELECT chapter, document_id FROM study_coach_outputs
        WHERE kind='lecture' AND instr(payload, ?) > 0 LIMIT 1""", (DECK,)).fetchone()
    if row and row[0].split(":")[0].isdigit():
        from .review_selftest import _course_id
        return {"course": _course_id(DECK), "chapter": row[0], "book": int(row[0].split(":")[0]), "lecture": row[1]}
    return None


def _fresh(root):
    if subjects.current() != subjects.DEFAULT_SLUG or subjects.registry_path().exists():
        return False
    if config.DB_PATH != root / "index" / "study.db" or config.DB_PATH.exists():
        return False
    for folder, name in ((config.RAW_DIR, "raw"), (config.NOTES_DIR, "notes"),
                         (config.INDEX_DIR, "index"), (config.LOG_DIR, "logs"),
                         (subjects.subjects_root(), "subjects")):
        if folder.resolve() != root / name:
            return False
        if name == "logs":
            # ensure_dirs also installs the bundled prompt templates.
            if any(p.is_file() and not p.name.startswith("提示词-") for p in folder.rglob("*")):
                return False
        elif folder.exists() and any(folder.iterdir()):
            return False
    return not any((root / name).exists() for name in ("config.local.json", ".env", "prompts.local.json"))


def install_example():
    """Stage a normal share import next to the new data directory, publish DB last."""
    from . import share_collection

    root = config.ROOT.resolve()
    package = config.BUNDLE_ROOT / "examples" / "starter.zip"
    if not _fresh(root) or not package.is_file():
        return False
    with tempfile.TemporaryDirectory(dir=root, prefix=".starter-") as tmp:
        stage = Path(tmp)
        db_path = stage / "index" / "study.db"
        report = share_collection.import_collection(
            package, db_path=db_path, log_dir=stage / "logs", raw_dir=stage / "raw",
            root=stage, notes_dir=stage / "notes")
        if report["status"] != "imported" or any(
                (item.get("content_report") or {}).get("issues") for item in report["results"]):
            raise ValueError("示例分享包未能完整导入")
        with closing(sqlite3.connect(db_path)) as conn:
            if not find_example(conn) or not (stage / "raw" / DECK).is_file():
                raise ValueError("未找到示例精讲或课件")
            for ident, path in conn.execute("SELECT id,abs_path FROM documents").fetchall():
                actual = root / Path(path).relative_to(stage)
                conn.execute("UPDATE documents SET abs_path=? WHERE id=?", (str(actual), ident))
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        if not _fresh(root):
            return False
        files = [p for folder in ("raw", "notes", "logs") for p in (stage / folder).rglob("*")
                 if p.is_file() and not p.name.startswith("提示词-")]
        published = []
        try:
            for src in [*files, db_path]:
                dest = root / src.relative_to(stage)
                dest.parent.mkdir(parents=True, exist_ok=True)
                # A hard link never overwrites another launch's files and keeps slide timestamps.
                try:
                    os.link(src, dest)
                except FileExistsError:
                    raise
                except OSError:
                    # exFAT and some network drives lack hard links. Keep creation exclusive.
                    with src.open("rb") as reader, dest.open("xb") as writer:
                        published.append((None, dest))
                        shutil.copyfileobj(reader, writer)
                    shutil.copystat(src, dest)
                    continue
                published.append((src, dest))
        except OSError:
            for src, dest in reversed(published):
                if dest.exists() and (src is None or src.samefile(dest)):
                    dest.unlink()
            raise
    return True
