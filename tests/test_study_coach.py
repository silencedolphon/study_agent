
from pathlib import Path
from email.message import Message
from io import BytesIO
import json
import tempfile
import threading
import zipfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pymupdf

from core import coach_workbook, config, db, question_bank, study_coach


class StudyCoachTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        raw = self.root / "raw"
        changes = patch.multiple(config, RAW_DIR=raw, ROOT=self.root, DB_PATH=self.root / "study.db",
                                 LOG_DIR=self.root / "logs")
        changes.start()
        self.addCleanup(changes.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)
        book = raw / "教材" / "Fixture.pdf"
        self.raw_pdf = raw / "课件" / "Exercise.pdf"
        self.pdf(book, ["Value X equals 5 + 3."])
        self.pdf(self.raw_pdf, ["1. What is 5 + 3?\nA. 8\nB. 2", "Answers:\n1. A. 8", "2. What is 5 - 3?\nA. 8\nB. 2"])
        self.conn.execute("INSERT INTO documents(path,abs_path,kind,title,role,n_chunks,content_hash) "
                          "VALUES('raw/教材/Fixture.pdf',?,'pdf','Fixture','textbook',1,?)",
                          (str(book), db.sha256_file(book)))
        self.conn.execute("INSERT INTO chunks(doc_id,ord,text,heading_path,source_ref) "
                          "VALUES(1,0,'Value X equals 5 + 3.','Fixture > 第1章 加法模型','p.1')")
        self.conn.commit()

    @staticmethod
    def pdf(path, texts):
        path.parent.mkdir(parents=True, exist_ok=True)
        with pymupdf.open() as doc:
            for text in texts:
                doc.new_page().insert_text((35,40), text)
            doc.save(path)

    def task(self, mode):
        return study_coach.Task(self.conn, {"chapter": "1:1", "kind": mode, "files": ["课件/Exercise.pdf"]})

    def test_lecture_plan_converts_legacy_deck_and_uses_single_readable_source(self):
        rel = "课件/Older.ppt"
        original = config.RAW_DIR / rel
        original.write_bytes(b"legacy fixture")
        converted = original.with_suffix(".pptx")
        self.assertTrue(any(source["file"] == rel for source in study_coach.options(self.conn)["sources"]))

        def convert(source):
            self.assertEqual(source, original)
            if converted.is_file():
                return {"ok": True, "converted": False}
            with zipfile.ZipFile(converted, "w") as package:
                package.writestr("[Content_Types].xml", "<Types/>")
            return {"ok": True, "converted": True}

        args = {"chapter":"1:1","kind":"lecture","summary":"按原页精讲", "files":[rel]}
        with patch.object(study_coach.extract, "ensure_ooxml", side_effect=convert):
            task = study_coach.desk_plan(self.conn,args)["task"]
            self.assertEqual(task.sources["f1"]["file"],"课件/Older.pptx")
            self.assertEqual(task.sources["f1"]["conversion"]["status"],"converted")
            task = study_coach.desk_plan(self.conn,{**args,"files":[rel,"课件/Older.pptx"]})["task"]
            self.assertEqual(task.sources["f1"]["conversion"]["status"],"reused")
            self.assertEqual(list(task.sources),["book","f1"])
        self.assertTrue(original.is_file())

    def test_lecture_page_identity_and_preview_survive_revisits(self):
        version = ":".join(map(str, study_coach._version(self.raw_pdf)))
        source = "课件/Exercise.pdf"
        ref = {"file": source, "kind": "pdf", "start": 1, "version": version}
        original = {"title": "原先的名称", "slide": ref}
        revised = {"title": "修改后的名称", "slide": {**ref, "version": "new"}}
        self.assertEqual(study_coach.point_id(original), study_coach.point_id(revised))
        self.assertNotEqual(study_coach.point_id(original), study_coach.point_id({**original, "slide": {**ref, "start": 2}}))
        preview = study_coach.source_pdf_page(source, 1, version, preview=True)
        self.assertEqual(preview[:4], b"RIFF")
        self.assertEqual(preview[8:12], b"WEBP")
        with patch.object(pymupdf, "open", side_effect=AssertionError("已生成的预览应直接复用")):
            self.assertEqual(study_coach.source_pdf_page(source, 1, version, preview=True), preview)
        with self.assertRaisesRegex(ValueError, "已更新"):
            study_coach.source_pdf_page(source, 1, "old", preview=True)

    def test_qa_citation_resolves_exact_lecture_section_using_chunk(self):
        task = study_coach.Task(self.conn, {"chapter":"1:1","kind":"lecture","files":["课件/Exercise.pdf"]}, integrated=True)
        task.read("book",1)
        task.read("f1",1,2)
        task.stage([{"title":f"原页 {n}", "body":f"精讲 {n}", "outline":["主题"],
                     "slide":{"source":"f1","start":n},
                     "refs":[{"source":"book","start":1},{"source":"f1","start":n}]} for n in (1,2)])
        with patch.object(study_coach.embed,"embed_documents_cached",
                          side_effect=lambda texts: np.ones((len(texts),3), dtype=np.float32)):
            task.commit(self.conn)
        lecture, = study_coach.library(self.conn,"1:1",reader=True)["outputs"]
        did = lecture["document_id"]
        chunk = self.conn.execute("SELECT id FROM chunks WHERE doc_id=? AND topic='coach:1'", (did,)).fetchone()[0]
        exact, = study_coach.citation_targets(self.conn,did,chunk,source_ref="课件第 2 页")
        self.assertEqual((exact["point_id"], exact["page"]), (lecture["sections"][1]["point_id"], 2))
        self.assertEqual(study_coach.citation_targets(self.conn,did,chunk,source_ref="课件第 99 页"), [])
        self.conn.execute("UPDATE chunks SET topic=NULL,source_ref='讲义节 2' WHERE id=?", (chunk,))
        legacy, = study_coach.citation_targets(self.conn,did,chunk,source_ref="讲义节 2")
        self.assertEqual(legacy["point_id"], exact["point_id"])
        self.assertEqual({target["page"] for target in study_coach.citation_targets(self.conn,1,1)}, {1,2})

    def test_workbook_matches_chapter_titles_checks_missing_items_and_inherits_shared_choices(self):
        file = "考试资料/Workbook.pdf"
        path = config.RAW_DIR / file
        self.pdf(path, ["3-1 What is 5 + 3?\nA. 8\nB. 2", "3-2 What is 5 - 3?", "3-1 A. 8\n3-2 B. 2"])
        layout = {"name": "Workbook", "numbering": "chapter", "chapters": [{
            "number": 3, "title": "加法模型", "questions": [1, 2], "answers": [3],
            "sections": [{"key": "1", "heading": "配比选择题", "type": "matching", "first": 1, "last": 2}],
        }]}
        args = {"kind": "workbook", "files": [file], "workbook_chapter": 3, "summary": "摘取所有原题"}
        with patch.object(coach_workbook, "layouts", return_value={db.sha256_file(path): layout}):
            preview = study_coach.workbook_options(self.conn, {"file": file})
            self.assertEqual(preview["chapters"][0]["target_matches"], ["1:1"])
            with self.assertRaisesRegex(ValueError, "目标章节与原书章名不符"):
                study_coach.desk_plan(self.conn, {**args, "chapter": "1:3"})
            task = study_coach.desk_plan(self.conn, args)["task"]
            self.assertEqual(task.chapter, "1:1")
            self.assertNotIn("book_original", task.sources)
            self.assertEqual(task.locate_questions("f1")["original_chapter"], 3)
            task.read("f1", 1, 3)
            question = {"source": "f1", "section": "1", "type": "choice", "shared_label": "3-1–3-2",
                        "answer_start": 3}
            first = {**question, "number": "3-1", "start": 1, "stem": "What is 5 + 3?", "answer": "A. 8",
                     "answer_quote": "3-1 A. 8", "shared_start": 1, "shared_options": ["A. 8", "B. 2"]}
            second = {**question, "number": "3-2", "start": 2, "stem": "What is 5 - 3?", "answer": "B. 2",
                      "answer_quote": "3-2 B. 2"}
            coverage = [{"source": "f1", "questions": 2, "ranges": [{"start": 1, "end": 3}], "boundary": "已核对"}]
            self.assertEqual(task.stage([{**first, "answer_start": 1}])["accepted"], 0)
            self.assertEqual(task.stage([{**first, "end": 2, "stem": second["stem"]}])["accepted"], 0)
            self.assertEqual(task.stage([{**first, "answer_quote": "3-2 B. 2"}])["accepted"], 0)
            self.assertEqual(task.stage([first])["accepted"], 1)
            with self.assertRaisesRegex(ValueError, "原书清单尚缺 1 题"):
                task.invoke("coach_finish", {"coverage": coverage}, self.conn)
            self.assertEqual(task.stage([second, second])["accepted"], 1)
            task.invoke("coach_finish", {"coverage": coverage}, self.conn)
            self.conn.executescript(question_bank._SCHEMA)
            legacy = {key: value for key, value in task.staged[0].items() if key != "coach_workbook"}
            doc_id, chunk_id = task._anchor(self.conn, task.sources["f1"], db.sha256_file(path))
            for old_id in ("old-original", "old-copy"):
                self.conn.execute("INSERT INTO question_bank_items VALUES(?,?,?,?,?,0,?)",
                                  (old_id, doc_id, chunk_id, db.sha256_file(path), "1:3", json.dumps(legacy)))
            self.conn.commit()
            result = task.commit(self.conn)
            self.assertIn("新增 1", result)
            self.assertIn("合并 1", result)
            self.assertIn("跳过 2", task.commit(self.conn))
            rows = question_bank.exam_items(self.conn, "1:1")
            self.assertEqual({row["number"]: row["answer"] for row in rows}, {"3-1": "A. 8", "3-2": "B. 2"})
            self.assertEqual(question_bank.exam_items(self.conn, ident="old-copy")[0]["id"], "old-original")
            inherited, = [row for row in rows if row["number"] == "3-2"]
            self.assertEqual(inherited["options"], ["A. 8", "B. 2"])
            self.assertEqual([ref["start"] for ref in inherited["coach_refs"]], [2, 1])
            next_task = study_coach.desk_plan(self.conn, args)["task"]
            inventory = next_task.question_inventory(self.conn, "f1")
            self.assertEqual((inventory["remaining"], inventory["already_in_bank"]), (0, 2))
            self.assertEqual(inventory["pages_to_review"], [])
            next_task.invoke("coach_finish", {"coverage": [{"source": "f1", "questions": 0, "ranges": [],
                                                              "boundary": "题号均已核验"}]}, self.conn)

    def test_workbook_section_numbering_preserves_distinct_identifiers(self):
        self.assertEqual(coach_workbook.printed_number("１", 4, "section"), 1)
        self.assertEqual(coach_workbook.expected({"sections": [{"key": "1", "first": 1, "last": 1},
                                                              {"key": "2", "first": 1, "last": 1}]}),
                         {("1", 1), ("2", 1)})
        with self.assertRaises(ValueError):
            coach_workbook.printed_number("4-1", 3, "chapter")

    def test_source_question_preserves_formula_signs_and_paired_answer(self):
        task = self.task("questions")
        self.assertIn("book_original", task.sources)
        self.assertEqual(task.find("f1", "Answers")["matches"][0]["unit"], 2)
        task.read("f1", 1, 2)
        item = {"source": "f1", "start": 1, "number": "1", "type": "choice", "stem": "What is 5 + 3?",
                "options": ["A. 8", "B. 2"], "answer": "A. 8", "answer_start": 2, "answer_quote": "1. A. 8"}
        self.assertEqual(task.stage([{**item, "stem": "What is 5 - 3?"}])["accepted"], 0)
        self.assertEqual(task.stage([{**item, "answer_quote": "2. A. 8"}])["accepted"], 0)
        self.assertEqual(task.stage([item])["accepted"], 1)
        self.assertIn("新增 1", task.commit(self.conn))
        self.assertIn("新增 0", task.commit(self.conn))
        result = question_bank.view(self.conn, "1:1", 0, question_type="choice")
        saved, = result["items"]
        self.assertEqual(saved["answer"], "A. 8")
        self.assertEqual(saved["coach_answer_refs"][0]["start"], 2)
        ref = saved["coach_refs"][0]
        self.assertTrue(study_coach.source_pdf_page(ref["file"], 1, ref["version"]).startswith(bytes.fromhex("89504e47")))
        state = self.conn.execute("SELECT status,n_chunks FROM documents WHERE id=?", (saved["doc_id"],)).fetchone()
        self.assertEqual(tuple(state), ("coach_raw", 0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0], 0)

    def test_repeated_extraction_fills_missing_answer_and_preserves_distinct_formulas(self):
        task = self.task("questions")
        task.read("f1", 1, 3)
        item = {"source": "f1", "start": 1, "number": "1", "type": "choice", "stem": "What is 5 + 3?",
                "options": ["A. 8", "B. 2"]}
        task.stage([item])
        task.commit(self.conn)
        task.staged.clear()
        task.stage([{**item, "answer": "A. 8", "answer_start": 2, "answer_quote": "1. A. 8"},
                    {**item, "start": 3, "number": "2", "stem": "What is 5 - 3?"}])
        self.assertIn("补齐 1", task.commit(self.conn))
        rows = question_bank.exam_items(self.conn, "1:1")
        self.assertEqual([(row["stem"], row["answer"]) for row in rows],
                         [("What is 5 + 3?", "A. 8"), ("What is 5 - 3?", "")])

    def test_chapter_reader_and_vectors_are_stored_together(self):
        task = self.task("lecture")
        task.read("f1", 1)
        task.read("book", 1)
        source = [{"source":"f1","start":1}, {"source":"book","start":1}]
        entry = {"title":"推导", "body":"**结论**：保留公式 $5+3=8$。\n\n" + "例题：条件一致；" * 150, "refs":source}
        self.assertEqual(task.stage([entry])["accepted"], 1)
        with patch.object(study_coach.embed, "embed_documents_cached",
                          side_effect=lambda texts: np.ones((len(texts), 3), dtype=np.float32)):
            task.commit(self.conn)
        output, = study_coach.library(self.conn, "1:1")["outputs"]
        self.assertEqual(output["sections"][0]["body"], entry["body"])
        hits = list(self.conn.execute("SELECT text,vec FROM chunks JOIN embeddings ON chunk_id=chunks.id WHERE doc_id=?",
                                     (output["document_id"],)))
        self.assertGreater(len(hits), 1)
        self.assertLess(len(hits), 8)
        self.assertTrue(all(len(row["vec"])==12 for row in hits))
        self.assertEqual("".join(row["text"] for row in hits), entry["body"])

    def test_path_cannot_escape_raw(self):
        other = self.root / "outside.txt"
        other.write_text("fixture", encoding="utf-8")
        for name in ("../outside.txt", str(other)):
            with self.assertRaises(ValueError):
                study_coach.raw_path(name)

    def test_mcp_accepts_valid_large_lecture_sections(self):
        from core import study_console
        from tools import dashboard

        task = self.task("lecture")
        task.read("book", 1)
        token = "fixture-console-token"
        console = study_console.Console()
        turn = {"token": token, "stop": threading.Event(), "coach": task, "calls": 0, "activities": []}
        console.active = ({"subject": "fixture"}, turn)
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "coach_stage",
            "arguments": {"items": [{"title": f"讲义第{i}节", "body": "公式与推导。" * 1700,
                                      "refs": [{"source": "book", "start": 1}]} for i in range(5)]}}}
        body = json.dumps(request, ensure_ascii=False).encode("utf-8")
        self.assertGreater(len(body), 65_536)
        handler = dashboard.Handler.__new__(dashboard.Handler)
        handler.path = "/api/console/mcp"
        handler.client_address = ("127.0.0.1", 44000)
        handler.server = SimpleNamespace(server_port=8758)
        handler.headers = Message()
        handler.headers["Host"] = "127.0.0.1:8758"
        handler.headers["Content-Type"] = "application/json"
        handler.headers["Content-Length"] = str(len(body))
        handler.headers["Authorization"] = "Bearer " + token
        handler.rfile = BytesIO(body)
        handler._json = lambda result, code=200: (code, result)
        with patch.object(study_console, "console", console):
            code, result = handler._console_request("POST")
        self.assertEqual(code, 200, result)
        self.assertEqual(json.loads(result["result"]["content"][0]["text"])["accepted"], 5)

    def test_integrated_lesson_requires_pages_and_keeps_terms_in_the_same_document(self):
        arguments = {"chapter":"1:1", "files":["课件/Exercise.pdf"]}
        lecture = study_coach.Task(self.conn,{**arguments,"kind":"lecture"},integrated=True)
        lecture.read("f1",1,3)
        section = {"title":"知识点", "body":"本页精讲。", "outline":["主题","小节","推导"],
                   "refs":[{"source":"f1","start":1}]}
        lecture.stage([{**section,"slide":{"source":"f1","start":1}}])
        with self.assertRaisesRegex(ValueError,"尚缺精讲页"):
            lecture.invoke("coach_finish",{},self.conn)
        lecture.stage([{**section,"slide":{"source":"f1","start":n}} for n in (2,3)])
        lecture.invoke("coach_finish",{},self.conn)
        terms = study_coach.Task(self.conn,{**arguments,"kind":"terms"},integrated=True)
        terms.read("book",1)
        terms.stage([{"title":"术语", "body":"重点名词释义。", "refs":[{"source":"book","start":1}]}])
        with patch.object(study_coach.embed,"embed_documents_cached",
                          side_effect=lambda texts: np.ones((len(texts),3),dtype=np.float32)):
            lecture.commit(self.conn)
            terms.commit(self.conn)
        output, = study_coach.library(self.conn,"1:1")["outputs"]
        self.assertEqual(output["kind"],"lecture")
        self.assertEqual([row["slide"]["start"] for row in output["sections"][:3]],[1,2,3])
        self.assertEqual(output["sections"][-1]["section_kind"],"terms")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM knowledge_point_embeddings").fetchone()[0],4)

    def test_question_and_answer_keep_separate_original_crops(self):
        task = study_coach.Task(self.conn,{"chapter":"1:1","kind":"questions","files":["课件/Exercise.pdf"]},integrated=True)
        task.read("f1",1,2)
        item = {"source":"f1","start":1,"type":"choice","number":"1","stem":"What is 5 + 3?",
                "answer":"A. 8","answer_start":2,"answer_quote":"1. A. 8",
                "figures":[{"page":1,"kind":"image","bbox":[.04,.04,.4,.3]}],
                "answer_figures":[{"page":2,"kind":"table","bbox":[.04,.04,.4,.3]}]}
        self.assertEqual(task.stage([item])["accepted"],1)
        task.commit(self.conn)
        question, = question_bank.exam_items(self.conn,"1:1")
        for group,index in (("coach_figures",1),("coach_answer_figures",2)):
            ref, = question[group]
            self.assertEqual(ref["start"], index)
            self.assertTrue(study_coach.source_pdf_page(ref["file"],index,ref["version"],ref["crop"]).startswith(b"\x89PNG"))

    def test_extracting_many_questions_keeps_every_valid_batch(self):
        relative = "考试资料/Large.pdf"
        pages = [[f"How many items are in group {idx}?" for idx in range(page * 20, (page + 1) * 20)]
                 for page in range(17)]
        self.pdf(Path(config.RAW_DIR) / relative, ["\n".join(items) for items in pages])
        task = study_coach.Task(self.conn, {"chapter": "1:1", "kind": "questions", "files": [relative]}, integrated=True)
        for page, items in enumerate(pages, 1):
            task.read("f1", page)
            result = task.stage([{"source": "f1", "start": page, "type": "short", "stem": stem} for stem in items])
            self.assertEqual(result["accepted"], len(items), result)
        task.invoke("coach_finish", {}, self.conn)
        task.commit(self.conn)
        self.assertEqual(len(question_bank.exam_items(self.conn, "1:1")), 340)

    def test_native_extraction_requires_every_source_and_matching_question_counts(self):
        task = study_coach.desk_plan(self.conn, {"chapter": "1:1", "kind": "questions",
            "files": ["课件/Exercise.pdf"], "summary": "核对样张"})["task"]
        book = {"source": "book_original", "ranges": [], "questions": 0,
                "boundary": "教材本章仅有正文"}
        exercises = {"source": "f1", "ranges": [{"start": 1, "end": 3}], "questions": 2,
                     "boundary": "本章题目及答案"}
        self.assertEqual(task.locate_questions("book_original")["candidate_units"], 0)
        task.locate_questions("f1")
        task.read("f1", 1)
        q = {"source": "f1", "start": 1, "number": "1", "type": "choice", "stem": "What is 5 + 3?"}
        task.stage([q, q])
        with self.assertRaisesRegex(ValueError, "原件尚未核对"):
            task.invoke("coach_finish", {"coverage": [book]}, self.conn)
        with self.assertRaisesRegex(ValueError, "未完整读取"):
            task.invoke("coach_finish", {"coverage": [book, exercises]}, self.conn)
        task.read("f1", 2, 2)
        with self.assertRaisesRegex(ValueError, "已通过核对 1 题"):
            task.invoke("coach_finish", {"coverage": [book, exercises]}, self.conn)
        self.assertFalse(task.finished)
        task.stage([{**q, "start": 3, "number": "2", "stem": "What is 5 - 3?"}])
        result = task.invoke("coach_finish", {"coverage": [book, exercises]}, self.conn)
        self.assertEqual(result["coverage"]["f1"], {"questions": 2, "units": 3, "already_in_bank": 0})
        self.assertIn("新增 2 道", task.commit(self.conn))

    def test_native_reader_continues_long_units_before_marking_them_read(self):
        content = "请解释本题的现象？\n" + "第一部分" * 1300 + "末尾一道原题。"
        path = self.raw_pdf.with_name("Long.txt")
        path.write_text(content, encoding="utf-8")
        task = study_coach.desk_plan(self.conn, {"chapter": "1:1", "kind": "questions",
            "files": ["课件/Long.txt"], "summary": "核对样张"})["task"]
        task.locate_questions("f1")
        first = task.read("f1", 1)
        self.assertEqual(first["next"], 1)
        self.assertNotIn(("f1", 1), task.opened)
        with self.assertRaisesRegex(ValueError, "next_offset"):
            task.read("f1", 1, offset=first["next_offset"] + 1)
        second = task.read("f1", 1, offset=first["next_offset"])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(first["units"][0]["text"] + second["units"][0]["text"], content)
        self.assertIn(("f1", 1), task.opened)

    def test_locating_questions_skips_body_and_keeps_a_separate_answer_appendix(self):
        relative = "考试资料/Indexed.txt"
        path = Path(config.RAW_DIR) / relative
        path.parent.mkdir(exist_ok=True)
        text = ["第1章 加法模型", *[f"正文{i} 没有题目" for i in range(12)],
                "思考题", "1. 计算五加三的结果？", "第2章 减法模型", "思考题", "1. 计算五减三的结果？",
                "参考文献", "全书参考答案", "第1章 加法模型", "1. 结果是八。",
                "第2章 减法模型", "1. 结果是二。"]
        path.write_text("\n\n".join(text), encoding="utf-8")
        task = study_coach.desk_plan(self.conn, {"chapter": "1:1", "kind": "questions", "files": [relative],
                                               "summary": "核对样张"})["task"]
        reported = task.locate_questions("f1")
        index = task.question_candidates["f1"]
        self.assertLess(reported["candidate_units"], reported["total"])
        self.assertIn("questions", index[15])
        self.assertIn("answers", index[22])
        self.assertNotIn(7, index)
        self.assertNotIn(18, index)
        with self.assertRaisesRegex(ValueError, "不在.*候选页"):
            task.read("f1", 7)
        self.assertEqual(task.read("f1", 15, 4)["next"], min(i for i in index if i > 16))

    def test_parallel_pdf_index_reads_cached_structure_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from core import coach_question_pages

        path = self.raw_pdf
        signature = study_coach._version(path)
        with patch.object(coach_question_pages.pdf_fidelity, "cached_structure", return_value=None) as load, \
                ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(coach_question_pages.pdf_index, path, signature)
            second = pool.submit(coach_question_pages.pdf_index, path, signature)
            self.assertIs(first.result(), second.result())
            self.assertEqual(load.call_count, 1)

    def test_partial_prepared_pdf_supplies_question_pages_without_ocr(self):
        import zlib
        from core import coach_question_pages, extract, pdf_questions

        book = Path(config.RAW_DIR) / "教材" / "Fixture.pdf"
        self.pdf(book, ["", "", ""])
        digest = db.sha256_file(book)
        self.conn.execute("UPDATE documents SET content_hash=?,status='partial' WHERE id=1", (digest,))
        self.conn.execute("UPDATE chunks SET source_ref='p.1-3' WHERE doc_id=1")

        def block(page, order, raw, kind="text"):
            return {"id": f"P{page}-B{order:02d}", "page": page, "order": order, "type": kind, "raw": raw,
                    "source_sha256": digest, "bbox_pt": [0, 0, 120, 40], "captions": [], "formulas": [], "asset": None}

        rows = [block(1, 1, "1. 请计算五加三。"), block(3, 0, "参考答案", "paragraph_title"),
                block(1, 0, "思考题", "paragraph_title"), block(3, 1, "1. 结果是八。")]
        data = {"version": pdf_questions.MATERIAL_VERSION,
                "chapters": [{"number": 1, "name": "加法模型", "rows": rows}]}
        self.conn.execute("INSERT INTO pdf_question_material VALUES(1,?,?)",
                          (digest, zlib.compress(json.dumps(data).encode())))
        self.conn.commit()
        task = study_coach.desk_plan(self.conn, {"chapter": "1:1", "kind": "questions",
                                                "summary": "核对样张"})["task"]
        with patch.object(coach_question_pages.pdf_fidelity, "cached_structure", return_value=None), \
                patch.object(extract, "_get_ocr", side_effect=AssertionError("prepared material should bypass OCR")) as ocr:
            located = task.invoke("coach_locate_questions", {"source": "book_original"}, self.conn)
            self.assertEqual(located["basis"], "数据库保真资料")
            self.assertEqual(task.read("book_original", 1)["units"][0]["text"], "思考题\n1. 请计算五加三。")
            self.assertIn("unreadable", task.question_candidates["book_original"][2])
            self.assertIn("answers", task.question_candidates["book_original"][3])
            self.assertEqual(task.question_inventory(self.conn, "book_original")["indexed"], 1)
            ocr.assert_not_called()

            self.conn.execute("UPDATE pdf_question_material SET source_hash='old' WHERE doc_id=1")
            self.conn.commit()
            refreshed = coach_question_pages.pdf_index(book, study_coach._version(book), db_path=config.DB_PATH)
            self.assertEqual(refreshed.origin, "PDF 文字与书签")

    def test_inventory_blocks_completion_until_an_unsubmitted_printed_number_is_found(self):
        path = self.raw_pdf.with_name("Printed.txt")
        path.write_text("思考题\n\n1. 简述两数相加的方法。\n\n2. 简述两数相减的方法。", encoding="utf-8")
        args = {"chapter": "1:1", "kind": "questions", "files": ["课件/Printed.txt"], "summary": "核对样张"}
        task = study_coach.desk_plan(self.conn, args)["task"]
        task.locate_questions("book_original")
        task.locate_questions("f1")
        task.read("f1", 2, 2)
        task.stage([{"source": "f1", "start": 2, "number": "1.", "type": "short", "stem": "简述两数相加的方法。"}])
        book = {"source": "book_original", "ranges": [], "questions": 0, "boundary": "无候选题目"}
        exercises = {"source": "f1", "ranges": [{"start": 2, "end": 3}], "questions": 1, "boundary": "已读原题"}
        with self.assertRaisesRegex(ValueError, "原件清单尚缺 1 题"):
            task.invoke("coach_finish", {"coverage": [book, exercises]}, self.conn)
        task.commit(self.conn)

        resume = study_coach.desk_plan(self.conn, args)["task"]
        summary = resume.question_inventory(self.conn, "f1")
        self.assertEqual(summary["already_in_bank"], 1)
        self.assertEqual([entry["number"] for entry in summary["items"]], ["2"])
        self.assertEqual([entry["start"] for entry in summary["pages_to_review"]], [3])

    def test_same_source_anchor_reuses_row_when_number_and_stem_format_change(self):
        from core import coach_question_audit

        args = {"chapter": "1:1", "kind": "questions", "files": ["课件/Exercise.pdf"], "summary": "核对样张"}
        original = {"source": "f1", "start": 1, "number": "思考题1", "type": "choice",
                    "stem": "What is 5 + 3?", "options": ["A. 8", "B. 2"]}
        for mode in ("legacy", "native"):
            task = self.task("questions") if mode == "legacy" else study_coach.desk_plan(self.conn, args)["task"]
            if mode == "native":
                task.locate_questions("f1")
            task.read("f1", 1)
            item = original if mode == "legacy" else {**original, "number": "1.", "stem": "1. What is 5 + 3?"}
            self.assertEqual(task.stage([item])["accepted"], 1)
            self.assertIn("新增 " + ("1" if mode == "legacy" else "0"), task.commit(self.conn))
        self.assertEqual(len(question_bank.exam_items(self.conn, "1:1")), 1)

        duplicate = self.task("questions")
        duplicate.read("f1", 1)
        duplicate.stage([item])
        duplicate.commit(self.conn)
        rows = question_bank.exam_items(self.conn, "1:1")
        self.assertEqual(len(rows), 2)
        report = coach_question_audit.merge_duplicates(self.conn, rows, task.question_indexes["f1"], task.question_printed["f1"])
        self.assertEqual(report, {"hidden": 1, "conflicts": 0})
        self.assertEqual(len(question_bank.exam_items(self.conn, "1:1")), 1)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM question_bank_items").fetchone()[0], 2)

    def test_same_stem_at_distinct_original_positions_keeps_both_questions(self):
        relative = "考试资料/Repeated.pdf"
        self.pdf(Path(config.RAW_DIR) / relative,
                 ["1. Explain the model.", "2. Explain the model."])
        task = study_coach.Task(self.conn, {"chapter": "1:1", "kind": "questions", "files": [relative]}, integrated=True)
        task.read("f1", 1, 2)
        task.stage([{"source": "f1", "start": page, "number": str(page), "type": "short",
                     "stem": "Explain the model."} for page in (1, 2)])
        self.assertIn("新增 2 道", task.commit(self.conn))
        self.assertIn("新增 0 道", task.commit(self.conn))
        self.assertEqual(len(question_bank.exam_items(self.conn, "1:1")), 2)

    def test_console_dispatches_separate_chapters_and_preserves_partial_questions(self):
        from core import study_console

        self.conn.execute("INSERT INTO chunks(doc_id,ord,text,heading_path,source_ref) "
                          "VALUES(1,1,'Another topic','Fixture > 第2章 减法模型','p.1')")
        self.conn.commit()
        console = study_console.Console()
        token = "fixture-console-token"
        turn = {"token": token, "stop": threading.Event(), "desk": True, "plans": {}, "workers": {},
                "calls": 0, "phase": "model", "activities": [], "save_coach": lambda task: task.commit(self.conn)}
        console.active = ({"subject": "fixture"}, turn)

        def call(name, **arguments):
            return console.call_tool(console.active[0], turn, {"name": name, "arguments": arguments}, None, None, None)

        plans = [call("study_plan", kind="questions", chapter=f"1:{chapter}", files=["课件/Exercise.pdf"],
                      summary="核对原题") for chapter in (1, 2)]
        first, second = [console.worker(token, {"action": "begin", "task_id": plan["task_id"]})["worker_id"] for plan in plans]
        self.assertNotEqual(first, second)
        self.assertIn("第1章", call("coach_sources", worker_id=first)["chapter"].replace(" ", ""))
        self.assertIn("第2章", call("coach_sources", worker_id=second)["chapter"].replace(" ", ""))
        call("coach_locate_questions", worker_id=first, source="f1")
        call("coach_read", worker_id=first, source="f1", start=1)
        item = {"source": "f1", "start": 1, "type": "choice", "stem": "What is 5 + 3?"}
        self.assertEqual(call("coach_stage", worker_id=second, items=[item])["accepted"], 0)
        self.assertEqual(call("coach_stage", worker_id=first, items=[item])["accepted"], 1)
        result = console.worker(token, {"action": "finish", "worker_id": first, "status": "end_turn"})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(question_bank.exam_items(self.conn, "1:1")), 1)
        self.assertFalse(question_bank.exam_items(self.conn, "1:2"))
        with self.assertRaisesRegex(ValueError, "已派发"):
            call("coach_sources", worker_id=first)
        self.assertTrue(call("coach_sources", worker_id=second)["sources"])

    def test_legacy_textbook_at_raw_root_is_not_offered_as_courseware(self):
        prior = Path(config.RAW_DIR) / "教材" / "Fixture.pdf"
        original = prior.rename(Path(config.RAW_DIR) / prior.name)
        self.conn.execute("UPDATE documents SET path='raw/Fixture.pdf', abs_path=? WHERE id=1", (str(original),))
        self.assertEqual([item["name"] for item in study_coach.options(self.conn)["sources"]], ["Exercise.pdf"])
        with self.assertRaises(ValueError):
            study_coach.Task(self.conn, {"chapter": "1:1", "kind": "lecture", "files": [original.name]})
        self.assertIn("book_original", self.task("questions").sources)
