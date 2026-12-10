"""Portable subject or custom collections of the existing document share packages."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from . import config, db, share, share_content, study

FORMAT = "study_agent.subject_share"
VERSION = 1
POINTS = "saved-points.json"
MAX_ENTRIES = 20000
MAX_BYTES = 64 << 30


def _documents(conn):
    return [dict(row) for row in conn.execute(
        "SELECT * FROM documents ORDER BY CASE WHEN role='textbook' THEN 0 ELSE 1 END,id")]


def _files(raw_dir):
    root = Path(raw_dir).resolve()
    return {path.relative_to(root).as_posix(): path for path in sorted(root.rglob("*"))
            if path.is_file() and not path.name.startswith(("~$", ".")) and path.suffix != ".part"
            and path.resolve().is_relative_to(root)}


def _file_revision(path):
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _source_revision(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}:-?[0-9]{1,20}", value) else ""


def _coach_source_files(doc_zip, available):
    """Keep version-matched source files for the selected lecture sections."""
    with zipfile.ZipFile(doc_zip) as archive:
        children = json.loads(share._Entry(archive, share_content.ENTRY).text(max_bytes=64 << 20))["children"]
    result = {}
    for record in children:
        if not record.get("kind", "").startswith("coach_"):
            continue
        section = record.get("payload", {})
        for ref in [section.get("slide") or {}, *(section.get("refs") or [])]:
            if not isinstance(ref, dict):
                continue
            relative = ref.get("file")
            path = available.get(relative) if isinstance(relative, str) else None
            if path is not None and relative not in result and _file_revision(path) == ref.get("version"):
                result[relative] = path
    return result



def _points(conn):
    if conn is None or not share_content.has_table(conn, "knowledge_points"):
        return []
    return [dict(row) for row in conn.execute("SELECT id,name,summary FROM knowledge_points ORDER BY id")]


def _open_db(db_path):
    return closing(db.connect(db_path)) if Path(db_path).is_file() else nullcontext()


def _notes(notes_dir):
    if notes_dir is None:
        return {}
    root = Path(notes_dir).resolve()
    return {path.name: path for path in sorted(root.glob("*.md"))
            if path.is_file() and not path.name.startswith(".") and path.resolve().parent == root}


def catalog(db_path, raw_dir, notes_dir=None):
    with _open_db(db_path) as conn:
        docs = _documents(conn) if conn and share_content.has_table(conn, "documents") else []
        points = _points(conn)
    return {"documents": [{k: row[k] for k in ("id", "title", "kind", "role")} for row in docs],
            "raw_files": list(_files(raw_dir)), "notes": list(_notes(notes_dir)),
            "points": [{"id": row["id"], "title": row["name"]} for row in points]}


def find_children(db_path, log_dir, query, limit=120):
    found = []
    skipped = 0
    with _open_db(db_path) as conn:
        if conn is None or not share_content.has_table(conn, "documents"):
            return {"items": found, "truncated": False, "skipped_docs": skipped}
        for doc in _documents(conn):
            try:
                records, _ = share_content.inventory(conn, doc, log_dir)
            except (ValueError, OSError):
                skipped += 1
                continue
            for record in records:
                if query not in record["title"].casefold():
                    continue
                if len(found) == limit:
                    return {"items": found, "truncated": True, "skipped_docs": skipped}
                found.append({**share_content.public([record])[0], "doc_id": doc["id"], "doc_title": doc["title"]})
    return {"items": found, "truncated": False, "skipped_docs": skipped}


def _selected(values, valid):
    if not isinstance(values, list) or any(type(value) not in (str, int) for value in values):
        raise share.ShareError("分享包选择无效")
    if len(values) != len(set(values)) or set(values) - valid:
        raise share.ShareError("分享包清单已变化，请重新选择内容")
    return set(values)


def _export_points(conn, points):
    by_id = {point["id"]: point for point in points}
    if not by_id:
        return {"points": [], "edges": []}
    references = {key: [] for key in by_id}
    for row in conn.execute("SELECT s.kp_id,d.content_hash source,c.ord,c.source_ref ref,c.text,s.note "
                            "FROM kp_sources s JOIN chunks c ON c.id=s.chunk_id "
                            "JOIN documents d ON d.id=c.doc_id"):
        if row["kp_id"] in by_id:
            references[row["kp_id"]].append({**{key: row[key] for key in ("source", "ord", "ref", "note")},
                                             "text_hash": db.sha256_text(row["text"])})
    if share_content.has_table(conn, "share_saved_point_sources"):
        for row in conn.execute("SELECT kp_id,reference FROM share_saved_point_sources"):
            if row["kp_id"] in by_id:
                references[row["kp_id"]].append(json.loads(row["reference"]))
    edges = [{"src": by_id[row["src_id"]]["name"], "dst": by_id[row["dst_id"]]["name"], "kind": row["kind"]}
             for row in conn.execute("SELECT src_id,dst_id,kind FROM kp_edges")
             if row["src_id"] in by_id and row["dst_id"] in by_id]
    return {"points": [{"name": row["name"], "summary": row["summary"], "sources": references[row["id"]]}
                       for row in points], "edges": edges}


def export_collection(*, db_path, log_dir, raw_dir, root, subject, whole, selections,
                      with_original, with_pages, notes_dir=None, with_notes=False, note="", exported_by="", progress=None):
    root, raw_dir = Path(root), Path(raw_dir)
    with _open_db(db_path) as conn:
        docs = _documents(conn) if conn and share_content.has_table(conn, "documents") else []
        points = _points(conn)
        raw = _files(raw_dir)
        notes = _notes(notes_dir)
        requested = selections.get("documents", [])
        if not isinstance(requested, list) or any(not isinstance(item, dict) for item in requested):
            raise share.ShareError("资料选择无效")
        selected_docs = _selected([item.get("doc_id") for item in requested], {row["id"] for row in docs})
        options = {item["doc_id"]: item for item in requested}
        selected_raw = _selected(selections.get("raw_files", []), raw.keys())
        selected_points = _selected(selections.get("points", []), {point["id"] for point in points})
        sources = {str(doc["id"]): doc["content_hash"] for doc in docs}
        docs = [row for row in docs if whole or row["id"] in selected_docs]
        points = [row for row in points if whole or row["id"] in selected_points]
        available_raw = raw
        raw = {key: path for key, path in available_raw.items() if whole and with_original or key in selected_raw}
        if whole:
            if not with_notes:
                notes = {}
        else:
            selected_notes = _selected(selections.get("notes", []), notes.keys())
            notes = {key: path for key, path in notes.items() if key in selected_notes}
        saved = _export_points(conn, points)
    if not (docs or points or raw or notes):
        raise share.ShareError("没有可导出的内容，请选择资料、原文件或子内容")
    title = subject if whole else "自选学习资料"
    destination = root / share.SHARE_DIRNAME
    destination.mkdir(parents=True, exist_ok=True)
    stem = share.clean_name(title)
    result = {"status": "exported", "scope": "subject" if whole else "selection",
              "n_docs": len(docs), "n_points": len(points), "n_files": 0, "n_children": 0, "n_pages": 0,
              "counts": {"chunks": 0, "embeddings": 0, "figure_desc": 0}, "warnings": []}
    with tempfile.TemporaryDirectory(prefix=".collection-", dir=destination) as temp:
        tmp = Path(temp) / "package.zip"
        doc_zip = Path(temp) / "document.zip"
        entries = []
        done, total = 0, len(docs) + len(raw) + len(notes)
        nested_originals = set()
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as archive:
            for doc in docs:
                share._ipc(progress, "export_collection", done, total)
                choice = options.get(doc["id"], {})
                child_ids = None if whole else choice.get("children")
                item = share.export_doc(
                    doc["id"], doc_zip, db_path=db_path, log_dir=log_dir, raw_dir=raw_dir, root=root,
                    subject=subject, with_original=with_original, with_pages=with_pages,
                    children=child_ids, minimize_context=child_ids is not None,
                    exported_by=exported_by, note=note, preserve_raw_path=True)
                name = f"documents/{len(entries):05}.zip"
                size, digest = share._put_stream(archive, name, share._file_blocks(doc_zip), zipfile.ZIP_STORED)
                if size > share.MAX_TOTAL_UNCOMPRESSED:
                    raise share.ShareError(f"资料子包超过 2 GB：{doc['title']}")
                entries.append({"name": name, "kind": "document", "sha256": digest})
                included = (item["manifest"].get("original") or {}).get("raw_path")
                if included:
                    nested_originals.add(included)
                    if included in raw:
                        raw.pop(included)
                        total -= 1
                if with_original and not whole and any(
                        child["kind"].startswith("coach_") for child in item["children"]):
                    for file, path in _coach_source_files(doc_zip, available_raw).items():
                        if file not in nested_originals and file not in raw:
                            raw[file] = path
                            total += 1
                for key in result["counts"]:
                    result["counts"][key] += item["counts"][key]
                result["n_children"] += len(item["children"])
                result["n_pages"] += item["n_pages"]
                result["warnings"].extend(f"{doc['title']} · {warning}" for warning in item["warnings"])
                done += 1
            for relative, path in raw.items():
                share._ipc(progress, "export_collection", done, total)
                share_content.raw_destination(raw_dir, relative)
                name = f"files/{len(entries):05}.bin"
                _, digest = share._put_stream(archive, name, share._file_blocks(path), zipfile.ZIP_STORED)
                entries.append({"name": name, "kind": "raw", "sha256": digest, "path": relative,
                                "source_version": _file_revision(path)})
                done += 1
            for filename, path in notes.items():
                share._ipc(progress, "export_collection", done, total)
                _note_path(notes_dir, filename)
                if path.stat().st_size > share.MAX_META_BYTES:
                    raise share.ShareError(f"笔记超过 8 MB：{filename}")
                name = f"notes/{len(entries):05}.md"
                note_text = path.read_text(encoding="utf-8")
                meta = study.parse_note_meta(note_text)
                source = sources.get(meta.get("doc_id")) or meta.get("share_source_hash")
                _, digest = share._put_text(archive, name, note_text, zipfile.ZIP_STORED)
                entries.append({"name": name, "kind": "note", "sha256": digest, "path": filename, "source": source})
                done += 1
            if points:
                size, digest = share._put_text(archive, POINTS, share_content.canonical(saved))
                if size > 64 << 20:
                    raise share.ShareError("保存的知识点清单超过 64 MB，请分批导出")
                entries.append({"name": POINTS, "kind": "points", "sha256": digest})
            manifest = {"format": FORMAT, "format_version": VERSION, "title": title,
                        "subject": subject, "scope": result["scope"], "created_at": share._iso(share._now()),
                        "exported_by": exported_by, "note": note, "entries": entries}
            share._put_text(archive, share.MANIFEST, share_content.canonical(manifest))
            _collection_members(archive, manifest)
        out = share._unique_path(destination / f"{stem}-share.zip")
        tmp.replace(out)
    share._ipc(progress, "export_collection", total, total)
    return {**result, "zip": str(out), "bytes": out.stat().st_size, "n_files": len(raw), "n_notes": len(notes)}


def _collection_members(archive, manifest):
    if manifest.get("format_version") != VERSION or not isinstance(manifest.get("entries"), list):
        raise share.ShareError("学科分享包格式不受支持")
    valid = {"document": r"documents/\d{5}\.zip", "raw": r"files/\d{5}\.bin", "points": re.escape(POINTS),
             "note": r"notes/\d{5}\.md"}
    registered = {share.MANIFEST}
    paths = set()
    for row in manifest["entries"]:
        if (not isinstance(row, dict) or row.get("kind") not in valid
                or not re.fullmatch(valid[row["kind"]], str(row.get("name") or ""))
                or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256") or ""))
                or row["name"] in registered):
            raise share.ShareError("学科分享包的文件清单无效")
        registered.add(row["name"])
        if row["kind"] in {"raw", "note"}:
            path = row.get("path")
            if not isinstance(path, str) or (row["kind"], path.casefold()) in paths:
                raise share.ShareError("学科分享包文件路径重复或无效")
            paths.add((row["kind"], path.casefold()))
    infos = archive.infolist()
    if (not manifest["entries"] or len(infos) > MAX_ENTRIES or len(infos) != len(registered)
            or {row.filename for row in infos} != registered):
        raise share.ShareError("学科分享包的文件清单与实际条目不一致，或条目数超过上限")
    if sum(row.file_size for row in infos) > MAX_BYTES:
        raise share.ShareError("学科分享包超过 64 GB，请分批处理")
    if any(row.compress_type != zipfile.ZIP_STORED and row.filename != share.MANIFEST
           and row.filename != POINTS for row in infos):
        raise share.ShareError("学科分享包含不支持的压缩条目")
    return manifest["entries"]


def _check_points(value):
    if not isinstance(value, dict) or not isinstance(value.get("points"), list) or not isinstance(value.get("edges"), list):
        raise share.ShareError("保存的知识点清单无效")
    names = set()
    for point in value["points"]:
        if (not isinstance(point, dict) or not isinstance(point.get("name"), str) or not point["name"].strip()
                or point["name"] in names or not isinstance(point.get("summary"), (str, type(None)))
                or not isinstance(point.get("sources"), list)):
            raise share.ShareError("保存的知识点格式无效")
        names.add(point["name"])
        for ref in point["sources"]:
            if (not isinstance(ref, dict) or not isinstance(ref.get("source"), str)
                    or type(ref.get("ord")) is not int or not 0 <= ref["ord"] < 2**63
                    or not isinstance(ref.get("text_hash"), str)
                    or not isinstance(ref.get("ref"), (str, type(None)))
                    or not isinstance(ref.get("note"), (str, type(None)))):
                raise share.ShareError("保存的知识点出处无效")
    for edge in value["edges"]:
        if (not isinstance(edge, dict) or not all(isinstance(edge.get(key), str) for key in ("src", "dst", "kind"))
                or edge["src"] not in names or edge["dst"] not in names):
            raise share.ShareError("知识点关联无效")
    return value


@contextmanager
def _prepare(zip_path, *, db_path, raw_dir, notes_dir=None, embed_model=None, embed_dim=None):
    zip_path = Path(zip_path)
    with zipfile.ZipFile(zip_path) as archive, tempfile.TemporaryDirectory(prefix="study-share-") as temp:
        manifest = json.loads(share._Entry(archive, share.MANIFEST).text())
        rows = _collection_members(archive, manifest)
        local = (str(embed_model or config.EMBED_MODEL_REPO), int(embed_dim or config.EMBED_DIM))
        conflicts = set()
        if Path(db_path).is_file():
            with closing(db.connect(db_path)) as conn:
                if share_content.has_table(conn, "embeddings"):
                    local = share.local_embedding_identity(conn, embed_model, embed_dim)
                if share_content.has_table(conn, "documents"):
                    conflicts = {row[0] for row in conn.execute("SELECT DISTINCT content_hash FROM documents")}
        documents, raw, notes, points = [], [], [], {"points": [], "edges": []}
        for row in rows:
            entry = share._Entry(archive, row["name"], row["sha256"])
            if row["kind"] == "document":
                path = Path(temp) / Path(row["name"]).name
                if archive.getinfo(row["name"]).file_size > share.MAX_TOTAL_UNCOMPRESSED:
                    raise share.ShareError("资料子包超过 2 GB")
                entry.write_to(path)
                info = share.inspect_package(path)
                doc, man = info["doc"], info["manifest"]
                original = man.get("original") or {}
                if original.get("raw_path") is not None:
                    share_content.raw_destination(raw_dir, original["raw_path"])
                identity = (info["embeddings"]["model"], info["embeddings"]["dim"])
                documents.append({"path": path, "title": doc["title"], "role": doc.get("role"),
                                  "conflict": doc["content_hash"] in conflicts,
                                  "n_children": len(info["children"]), "n_chunks": info["counts"]["total"],
                                  "importable": not info["embeddings"]["total"] or local == identity,
                                  "embedding": identity, "original": original})
            elif row["kind"] == "raw":
                dest = share_content.raw_destination(raw_dir, row["path"])
                entry.verify()
                raw.append((entry, dest, row["path"], _source_revision(row.get("source_version"))))
            elif row["kind"] == "note":
                target_notes = notes_dir if notes_dir is not None else Path(raw_dir).parent / "notes"
                dest = _note_path(target_notes, row["path"])
                source = row.get("source")
                if source is not None and (not isinstance(source, str) or not source or len(source) > 256
                                           or any(char.isspace() for char in source)):
                    raise share.ShareError("笔记来源无效")
                entry.text()
                notes.append((entry, dest, source))
            else:
                points = _check_points(json.loads(entry.text(max_bytes=64 << 20)))
        documents.sort(key=lambda doc: doc["role"] != "textbook")
        yield manifest, documents, raw, notes, points


def inspect_collection(zip_path, **target):
    try:
        with _prepare(zip_path, **target) as (manifest, documents, raw, notes, points):
            return {"scope": manifest.get("scope"), "title": manifest.get("title"),
                    "source": {"subject": manifest.get("subject")}, "format_version": VERSION,
                    "created_at": manifest.get("created_at"), "exported_by": manifest.get("exported_by"),
                    "n_docs": len(documents), "n_files": len(raw), "n_points": len(points["points"]),
                    "n_notes": len(notes),
                    "n_children": sum(item["n_children"] for item in documents),
                    "documents": [{key: value for key, value in item.items() if key != "path"} for item in documents],
                    "importable": all(item["importable"] for item in documents),
                    "conflict_n": sum(item["conflict"] for item in documents), "bytes": Path(zip_path).stat().st_size}
    except (ValueError, RuntimeError, OSError, zipfile.BadZipFile) as exc:
        raise share.ShareError(f"无法读取学科分享包：{exc}") from exc


def _import_points(db_path, saved, action):
    if not saved["points"]:
        return {"imported": 0, "skipped": 0, "pending_sources": 0}
    with closing(db.connect(db_path)) as conn, conn:
        db.init_db(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS share_saved_point_sources ("
                     "kp_id INTEGER NOT NULL REFERENCES knowledge_points(id) ON DELETE CASCADE,"
                     "reference TEXT NOT NULL, PRIMARY KEY(kp_id,reference))")
        ids = {}
        imported = skipped = pending = 0
        for point in saved["points"]:
            row = conn.execute("SELECT id,summary FROM knowledge_points WHERE name=?", (point["name"],)).fetchone()
            if row is None:
                now = share._now()
                kp_id = conn.execute("INSERT INTO knowledge_points(name,summary,created_at,updated_at) VALUES(?,?,?,?)",
                                     (point["name"], point["summary"], now, now)).lastrowid
                imported += 1
            else:
                kp_id = row["id"]
                if action == "skip":
                    skipped += 1
                    continue
                if point["summary"] and (action == "overwrite" or not row["summary"]):
                    conn.execute("UPDATE knowledge_points SET summary=?,updated_at=? WHERE id=?",
                                 (point["summary"], share._now(), kp_id))
                imported += 1
            ids[point["name"]] = kp_id
            for ref in point["sources"]:
                if not share_content.restore_point_reference(conn, kp_id, ref):
                    pending += conn.execute("INSERT OR IGNORE INTO share_saved_point_sources VALUES(?,?)",
                                            (kp_id, share_content.canonical(ref))).rowcount
        for edge in saved["edges"]:
            if edge["src"] in ids and edge["dst"] in ids:
                conn.execute("INSERT OR IGNORE INTO kp_edges(src_id,dst_id,kind) VALUES(?,?,?)",
                             (ids[edge["src"]], ids[edge["dst"]], edge["kind"]))
    return {"imported": imported, "skipped": skipped, "pending_sources": pending}


def _note_path(directory, name):
    if not isinstance(name, str) or "/" in name or not name.lower().endswith(".md"):
        raise share.ShareError("分享包内的笔记文件名无效")
    return share_content.raw_destination(directory, name)


def _note_payload(conn, entry, source):
    text = entry.text()
    source_ids = []
    if source and conn is not None and share_content.has_table(conn, "documents"):
        source_ids = conn.execute("SELECT id FROM documents WHERE content_hash=? LIMIT 2", (source,)).fetchall()
    if not study.parse_note_meta(text) and not source:
        return text.encode("utf-8")
    clean = text.lstrip("\ufeff \t\r\n")
    end = clean.find("\n---", 3) if clean.startswith("---") else -1
    if end < 0:
        return text.encode("utf-8")
    front = [line for line in clean[3:end].splitlines() if line.partition(":")[0].strip()
             not in {"doc_id", "share_source_hash"}]
    if len(source_ids) == 1:
        front.append(f"doc_id: {source_ids[0][0]}")
    if source:
        front.append(f"share_source_hash: {source}")
    return ("---\n" + "\n".join(line for line in front if line) + clean[end:]).encode("utf-8")


def _copy_raw(entry, path, action, content=None):
    original = path
    version = 0
    digest = entry.want if content is None else hashlib.sha256(content).hexdigest()
    while path.exists():
        if path.is_file() and share.sha256_file(path) == digest:
            return "skipped", path
        if action == "skip":
            return "skipped", path
        version += 1
        path = original.with_name(f"{original.stem}_share{version}{original.suffix}")
    if content is None:
        entry.write_to(path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        share._atomic_artifact(path, content)
    return "imported", path


def _relink_coach_files(conn, imported, mapped):
    if not imported or not mapped or not share_content.has_table(conn, "study_coach_outputs"):
        return
    scopes = {}
    for (relative, _), (actual, _) in mapped.items():
        scopes.setdefault(relative, set()).add(actual)
    with conn:
        for ident in imported:
            for row in conn.execute("SELECT chapter,kind,payload FROM study_coach_outputs WHERE document_id=?", (ident,)):
                sections = json.loads(row["payload"])
                modified = False
                for section in sections:
                    for ref in [section.get("slide") or {}, *(section.get("refs") or [])]:
                        if not isinstance(ref, dict):
                            continue
                        file, version = ref.get("file"), ref.get("version")
                        replacement = mapped.get((file, version)) if isinstance(file, str) and isinstance(version, str) else None
                        if replacement:
                            ref["file"], ref["version"] = replacement
                            modified = True
                    scope = section.get("scope")
                    options = scopes.get(scope) if isinstance(scope, str) else None
                    if options and len(options) == 1 and scope not in options:
                        section["scope"] = next(iter(options))
                        modified = True
                if modified:
                    conn.execute("UPDATE study_coach_outputs SET payload=? WHERE chapter=? AND kind=?",
                                 (share_content.canonical(sections), row["chapter"], row["kind"]))


def import_collection(zip_path, *, db_path, log_dir, raw_dir, root, notes_dir=None,
                      conflict_action="merge", progress=None, package_name=""):
    done = 0
    results = []
    warnings = []
    imported = set()
    versions = {}
    try:
        with _prepare(zip_path, db_path=db_path, raw_dir=raw_dir, notes_dir=notes_dir) as (manifest, docs, raw, notes, points):
            if any(not item["importable"] for item in docs):
                raise share.ShareError("部分资料的嵌入模型与接收库不同，请切换目标学科。")
            total = len(docs) + len(raw) + len(notes) + bool(points["points"])
            for item in docs:
                share._ipc(progress, "import_collection", done, total)
                try:
                    res = share.import_package(item["path"], db_path=db_path, log_dir=log_dir,
                                               raw_dir=raw_dir, root=root, conflict_action=conflict_action,
                                               package_name=package_name or Path(zip_path).name)
                    warnings.extend(f"{item['title']} · {warning}" for warning in res.get("warnings", []))
                    results.append({"title": item["title"], "status": res["status"], "doc_id": res.get("doc_id"),
                                    "content_report": res.get("content_report")})
                    if res.get("doc_id") and res["status"] != "skipped":
                        imported.add(res["doc_id"])
                        original = item["original"]
                        revision = _source_revision(original.get("source_version"))
                        if revision and original.get("raw_path"):
                            with _open_db(db_path) as conn:
                                row = conn.execute("SELECT abs_path FROM documents WHERE id=?", (res["doc_id"],)).fetchone()
                            copied = Path(row["abs_path"]).resolve() if row and row["abs_path"] else None
                            if copied and copied.is_relative_to(Path(raw_dir).resolve()) and copied.is_file():
                                if share.sha256_file(copied) == original.get("sha256"):
                                    actual = copied.relative_to(Path(raw_dir).resolve()).as_posix()
                                    versions[(original["raw_path"], revision)] = (actual, _file_revision(copied))
                except (share.ShareError, ValueError, OSError, sqlite3.Error) as exc:
                    results.append({"title": item["title"], "status": "failed", "error": str(exc)})
                done += 1
            for entry, path, relative, version in raw:
                share._ipc(progress, "import_collection", done, total)
                try:
                    status, copied = _copy_raw(entry, path, conflict_action)
                    actual = copied.relative_to(Path(raw_dir).resolve()).as_posix()
                    if version and copied.is_file() and (status == "imported" or share.sha256_file(copied) == entry.want):
                        versions[(relative, version)] = (actual, _file_revision(copied))
                    results.append({"title": actual, "status": status})
                except OSError as exc:
                    results.append({"title": path.name, "status": "failed", "error": str(exc)})
                done += 1
            with _open_db(db_path) as conn:
                if conn is not None:
                    _relink_coach_files(conn, imported, versions)
                for entry, path, source in notes:
                    share._ipc(progress, "import_collection", done, total)
                    try:
                        status, copied = _copy_raw(entry, path, conflict_action, _note_payload(conn, entry, source))
                        results.append({"title": copied.name, "status": status})
                    except (share.ShareError, OSError, sqlite3.Error) as exc:
                        results.append({"title": path.name, "status": "failed", "error": str(exc)})
                    done += 1
            try:
                point_report = _import_points(db_path, points, conflict_action)
            except (ValueError, sqlite3.Error) as exc:
                point_report = {"imported": 0}
                results.append({"title": "保存的知识点", "status": "failed", "error": str(exc)})
            share._ipc(progress, "import_collection", total, total)
    except (ValueError, RuntimeError, OSError, zipfile.BadZipFile) as exc:
        raise share.ShareError(f"无法导入学科分享包：{exc}") from exc
    counts = {status: sum(row["status"] == status for row in results) for status in ("imported", "skipped", "failed")}
    return {"scope": manifest.get("scope"), "status": "partial" if counts["failed"] else "imported",
            "title": manifest.get("title"), "counts": counts, "results": results,
            "points": point_report, "warnings": warnings}
