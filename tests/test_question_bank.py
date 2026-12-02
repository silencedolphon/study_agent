"""Regressions for shared chapter ingestion and a question-only batch."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from core import config, db, ingest, pdf_fidelity, pdf_questions, question_bank, question_bank_ai, question_bank_layout as layout, question_bank_repair, question_bank_stages, question_exam_tags, textbook
from core.pdf_fidelity_format import compile_math
from core.chunk import Chunk
from core.pipeline_runtime.state import RemoteUnknownError
from tools import dashboard
from tests.test_pdf_question_fidelity_layout import row as layout_row


class QuestionBankTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db_path = self.root / "study.db"
        self.conn = db.connect(self.db_path, immediate=True)
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)

    def add(self, ident, folder, role, text, heading="", corpus="main"):
        rel = f"subjects/s/raw/{folder}/资料{ident}.txt"
        with self.conn:
            self.conn.execute("INSERT INTO documents(id,path,abs_path,kind,title,role,corpus,status,n_chunks,content_hash) "
                              "VALUES(?,?,?,'text',?,?,?,'ok',1,?)",
                              (ident, rel, str(self.root / rel), f"资料{ident}", role, corpus, f"v{ident}"))
            self.conn.execute("INSERT INTO chunks(doc_id,ord,text,heading_path,source_ref) VALUES(?,0,?,?,'p.1')",
                              (ident, text, heading))

    def test_browse_groups_source_chapter_and_type_before_pagination(self):
        self.add(1, "教材", "textbook", "教材题", "教材 > 第十一章 多剂量给药")
        self.add(2, "考试资料", "reference", "试题", "题集 > 第十一章 多剂量给药", "aux")
        self.conn.executescript(question_bank._SCHEMA)
        types = ["single", "多项选择题", None] + ["choice"] * 39
        types += ["blank", "definition", "short", "问答题", "calculation", "judgment"]
        chunk_ids = dict(self.conn.execute("SELECT doc_id,id FROM chunks"))
        with self.conn:
            for index, kind in enumerate(types):
                doc_id = 1 if index == 0 else 2
                payload = {"stem": f"题目 {index}", "type": kind, "options": ["A", "B"] if kind is None else [],
                           "answer": "答案", "refs": [{"chunk_id": chunk_ids[doc_id], "ref": "p.1"}]}
                chapter = "" if kind == "judgment" else "1:11"
                self.conn.execute("INSERT INTO question_bank_items VALUES(?,?,?,?,?,0,?)",
                                  (str(index), doc_id, chunk_ids[doc_id], f"v{doc_id}", chapter, json.dumps(payload)))
        view = question_bank.view(self.conn, "1:11", 40, question_type="choice")
        self.assertEqual(view["filtered_count"], 42)
        self.assertEqual(len(view["items"]), 2)
        self.assertEqual({row["label"]: row["count"] for row in view["question_types"]},
                         {"选择题": 42, "填空题": 1, "名词解释": 1, "简答题": 1, "论述题": 1, "计算题": 1})
        source = question_bank.view(self.conn, "1:11", 0, source_id=2, question_type="auto")
        self.assertEqual((source["selected_type"], source["filtered_count"]), ("choice", 41))
        self.assertEqual(source["groups"][0]["count"], 46)
        self.assertEqual([row["count"] for row in source["browse_sources"]], [1, 47])
        self.assertTrue(all(row["doc_id"] == 2 for row in source["items"]))
        unassigned = question_bank.view(self.conn, "", 0, source_id=2, question_type="auto")
        self.assertEqual((unassigned["selected_type"], unassigned["filtered_count"]), ("other", 1))
        self.assertEqual(unassigned["items"][0]["type"], "judgment")

    def test_exam_runs_the_same_chapter_splitter_as_textbook(self):
        source = self.root / "raw" / "考试资料" / "练习册 第4版.txt"
        source.parent.mkdir(parents=True)
        source.write_text("第一章 绪论\n练习题\n1. 请介绍两种给药方式。" * 12, encoding="utf-8")
        conn = self.conn
        with patch.object(config, "ROOT", self.root), patch.object(config, "RAW_DIR", source.parent.parent), \
             patch.object(ingest, "get_embedder"), patch.object(ingest, "embed_documents_cached", return_value=[]), \
             patch.object(textbook, "cut_by_chapter", wraps=textbook.cut_by_chapter) as cut:
            result = ingest.ingest_file(conn, source)
            self.assertEqual(result["status"], "added", result)
            self.assertEqual(ingest.ingest_file(conn, source)["status"], "skipped")
        self.assertEqual(cut.call_count, 1)
        row = conn.execute("SELECT role,corpus,extra FROM documents").fetchone()
        self.assertEqual((row["role"], row["corpus"]), ("reference", "aux"))
        self.assertEqual(json.loads(row["extra"])["chunk_scheme"], ingest.TEXTBOOK_CHUNK_SCHEME)

    def test_fidelity_extraction_reads_ingested_blocks_and_keeps_answer_headers(self):
        heading = "资料1 > 第1章 试验"
        text = "1. 请选出合适的选项？ A.甲 B.乙 C.丙 D.丁"
        self.add(1, "考试资料", "reference", text, heading, "aux")
        self.conn.executescript(question_bank._SCHEMA)
        chunk_id = self.conn.execute("SELECT id FROM chunks WHERE doc_id=1").fetchone()[0]
        self.conn.execute("INSERT INTO embeddings(chunk_id,model,dim,vec) VALUES(?,?,?,?)",
                          (chunk_id, "fixture", 1, bytes(4)))
        rows = [
            layout_row(0, "第一章 试验", "paragraph_title"),
            layout_row(1, "【知识与能力测评】", "header"),
            layout_row(2, "一、单项选择题", "paragraph_title"),
            layout_row(3, text),
            layout_row(4, "【参考答案】", "header"),
            layout_row(5, "一、单项选择题1. B"),
        ]
        for order, row in enumerate(rows):
            row["order"] = order
        chapters = textbook.Chapters([textbook.Chapter(1, "试验", 0, 5, 1, 1)], book_title="资料1")
        # Running headers are excluded from vector text but may identify the answers section.
        origins = {(1, order + 1): 1 for order in (0, 2, 3, 5)}
        with patch("pymupdf.open"):
            material = pdf_questions.prepare(self.root / "source.pdf", {"rows": rows, "warnings": []},
                                             [Chunk(text, heading, "p.1", 0)], chapters, origins)
        self.conn.execute("INSERT INTO pdf_question_material VALUES (1,'v1',?)", (material,))
        self.conn.commit()
        doc = dict(self.conn.execute("SELECT * FROM documents WHERE id=1").fetchone())
        with patch.object(pdf_fidelity, "ensure", side_effect=AssertionError("OCR must stay in ingestion")), \
             patch("pymupdf.open", side_effect=AssertionError("Extraction must read indexed data")):
            warnings = pdf_questions.process(self.conn, doc, {}, "", lambda **_: None)
        item = json.loads(self.conn.execute("SELECT payload FROM question_bank_items").fetchone()[0])
        self.assertEqual(warnings, [])
        self.assertEqual(item["answer"], "B")
        self.assertEqual(item["refs"], [{"chunk_id": chunk_id, "ref": "p.1"}])
        self.assertEqual(item["answer_refs"], [{"chunk_id": chunk_id, "ref": "p.1"}])

    def test_batch_priority_chapter_provenance_and_resume(self):
        book, exam, deck = "请解释教材中的概念甲。", "请根据真题计算指标乙。", "请比较课件中的方案丙。"
        self.add(3, "课件", "courseware", deck)
        self.add(2, "考试资料", "reference", exam, "试卷 > 第十一章 多剂量给药", "aux")
        self.add(1, "教材", "textbook", book, "教材 > 第11章 多剂量给药")
        self.add(4, "学习笔记", "courseware", "综述，没有题目。")
        requests = []

        def pretend(_ctx, _prompt, args):
            if "questions" in args:
                return {"pairs":[{"question":row["id"],"answer":""} for row in args["questions"]]}
            text = args["chunks"][0]["text"]
            requests.append(text)
            return {"questions": [{"stem": text, "quote": text, "chapter": "1:11"}]}

        def run():
            question_bank.start(self.conn, "bank-test", {"confirmed":True, "doc_ids":[3, 2, 1]})
            for _ in range(200):
                snap = question_bank.progress("bank-test")
                if not snap["active"]:
                    self.assertEqual(snap["status"], "partial", snap)
                    self.assertTrue(all(file["chapters_done"] == 1 and file["stages"]["matching"] == "done"
                                        for file in snap["files"]), snap)
                    return
                time.sleep(.02)
            self.fail("题库任务未结束")

        with patch.object(config, "DB_PATH", self.db_path), patch.object(config, "LOG_DIR", self.root), \
             patch.object(question_bank, "_request", side_effect=pretend):
            run()
            run()
            view = question_bank.view(self.conn, "1:11", 0)
            self.assertEqual([s["id"] for s in view["sources"]], [1, 2, 3])
            self.assertEqual([x["stem"] for x in view["items"]], [book, exam, deck])
            self.assertEqual(view["groups"][0]["count"], 3)
            self.assertTrue(all(x["refs"][0]["ref"] == "p.1" for x in view["items"]))
            question_bank.assign(self.conn, view["items"][0]["id"], "")
            run()
            self.assertEqual(question_bank.view(self.conn, "", 0)["items"][0]["stem"], book)
        self.assertEqual(requests, [book, exam, deck])

    def test_three_stages_pair_after_parallel_text_only_extraction(self):
        self.add(1, "教材", "textbook", "原始实验数据", "教材 > 第1章 数据分析")
        self.add(2, "考试资料", "reference", "计算原题给出的总量。", "题集 > 第3章 数据分析", "aux")
        self.conn.executescript(question_bank._SCHEMA)
        docs = question_bank._sources(self.conn)
        catalog, _, _ = question_bank._catalog(self.conn, docs)
        source = {"sha256":"a"*64}
        rows = [
            layout_row(0,"思考题","paragraph_title"),
            layout_row(1,"一、计算题","paragraph_title"),
            layout_row(2,"1. 计算原题给出的总量。"),
            layout_row(3,"", "image",asset=source),
            layout_row(0,"| 指标 | 结果 |","table",page=2,
                       table={"status":"grid_candidate","cells":[[{"text":"结果"},{"text":"$C_0$"}]]},asset=source),
            layout_row(0,"【参考答案】","header",page=4),
            layout_row(1,"一、计算题","paragraph_title",page=4),
            layout_row(2,"1. 原始结果是总量为三。",page=4),
            layout_row(0,"承接上一页计算过程。",page=5),
        ]
        group = {"number":3,"name":"数据分析","rows":rows,"anchors":{},"tables":{}}
        chunk = self.conn.execute("SELECT id FROM chunks WHERE doc_id=2").fetchone()[0]
        index = {row["id"]:chunk for row in rows}
        parallel = Barrier(2,timeout=3)
        called = set()
        progress = []

        def model(_ctx, _prompt, payload):
            self.assertNotIn("sha256", json.dumps(payload))
            if "questions" in payload:
                self.assertEqual(called, {"questions","answers"})
                self.assertIn("承接上一页计算过程", payload["answers"]["a0"]["answer"])
                return {"pairs":[{"question":"q0","answer":"a0"}]}
            item, = payload["items"]
            called.add("questions" if item["id"].startswith("q") else "answers")
            parallel.wait()
            return {"items":[{"id":item["id"],"keep":True}]}

        stages = question_bank_stages
        with patch.object(config,"DB_PATH",self.db_path), \
             patch.object(pdf_questions,"load_material",return_value=({"warnings":[],"chapters":[group]},index)), \
             patch.object(question_bank,"_request",side_effect=model), \
             patch.object(pdf_fidelity,"_asset_file",side_effect=AssertionError("No source images in this pipeline")):
            ctx = question_bank.context.make_context("courseware_kp")
            names = stages.ChapterNames(docs,docs,catalog)
            warnings = stages.extract_pdf(self.conn,ctx,docs[1],catalog,names,"",lambda **event:progress.append(event))
        self.assertEqual(warnings, [])
        self.assertEqual(progress[-1]["stages"], {"questions":"done","answers":"done","matching":"done"})
        result, = question_bank.view(self.conn,"1:1",0)["items"]
        self.assertEqual([ref["ref"] for ref in result["answer_refs"]], ["p.4","p.5"])
        self.assertIn("source_text_unavailable",result["fidelity_flags"])
        table, = [part["latex"] for part in result["pieces"] if part["type"] == "formula_candidate"]
        self.assertEqual(compile_math([[table,True]]), [None])
        self.assertFalse(any(part.get("asset") for part in result["pieces"]+result["answer_pieces"]))

    def test_ai_pdf_keeps_cross_page_visuals_and_uses_textbook_chapter(self):
        self.add(1, "教材", "textbook", "原始实验数据", "教材 > 第1章 数据分析")
        self.add(2, "考试资料", "reference", "计算图表中给出的总量。", "题集 > 第3章 混合练习", "aux")
        self.conn.executescript(question_bank._SCHEMA)
        docs = question_bank._sources(self.conn)
        chapters, mapping, _ = question_bank._catalog(self.conn, docs)
        doc = docs[1]
        asset = {"sha256":"a"*64}
        rows = [
            layout_row(0, "思考题", "paragraph_title"),
            layout_row(1, "一、计算题", "paragraph_title"),
            layout_row(2, "1. 根据原图和表格计算总量。"),
            layout_row(3, "", "image", asset=asset),
            layout_row(0, "| 指标 | 结果 |", "table", page=2,
                       table={"status":"grid_candidate","cells":[[{"text":"结果"}]]},asset=asset),
            layout_row(1, "请同时说明推导依据。", page=2),
            layout_row(0, "【参考答案】", "header", page=4),
            layout_row(1, "一、计算题", "paragraph_title", page=4),
            layout_row(2, "1. 原始结果是总量为三。", page=4),
            layout_row(0, "计算依据见表。", page=5),
        ]
        group = {"number":3,"name":"混合练习","rows":rows,"anchors":{},"tables":{}}
        cid = self.conn.execute("SELECT id FROM chunks WHERE doc_id=2").fetchone()[0]
        index = {row["id"]:cid for row in rows}
        calls = []

        def model(_ctx, prompt, args):
            if "chapters" in args:
                calls.append("chapter")
                self.assertEqual(args["items"][0]["choices"], ["1:1"])
                return {"assignments":[{"id":"0","chapter":"1:1"}]}
            calls.append("review")
            self.assertIn("请同时说明推导依据", args["items"][0]["stem"])
            self.assertIn("计算依据见表", args["items"][0]["answer"])
            return {"decisions":[{"id":"q0","keep":True,"answer_id":""}]}

        ctx = question_bank.context.make_context("courseware_kp")
        reference = question_bank_ai.TextbookBank(self.conn,ctx,docs,docs,chapters,mapping)
        with patch.object(pdf_questions, "load_material", return_value=({"warnings":[],"chapters":[group]},index)), \
             patch.object(question_bank, "_request", side_effect=model):
            warnings = question_bank_ai.extract_pdf(self.conn,ctx,doc,chapters,"",lambda **_:None,
                        lambda items:reference.classify(doc,items,""))
        self.assertEqual(warnings, [])
        self.assertEqual(calls, ["review", "chapter"])
        result, = question_bank.view(self.conn,"1:1",0)["items"]
        self.assertEqual([r["ref"] for r in result["answer_refs"]], ["p.4","p.5"])
        self.assertEqual([r["ref"] for r in result["refs"]], ["p.1","p.2"])
        self.assertTrue({"image_crop","table_crop"}.issubset({p["type"] for p in result["pieces"]}))

    def test_compound_numbers_link_to_book_appendix_and_share_options(self):
        questions = {"number":2,"rows":[
            layout_row(0,"自测练习","paragraph_title"),
            layout_row(1,"二、配比选择题","paragraph_title"),
            layout_row(2,"[2-11～2-12] A. 指标甲 B. 指标乙 C. 指标丙"),
            layout_row(3,"2-11. 5项数据采用哪一种指标？"),
            layout_row(0,"2-12. 3项数据应如何分类？",page=2),
        ]}
        appendix = {"number":9,"rows":[
            layout_row(0,"自测练习参考答案","doc_title",page=8),
            layout_row(1,"第二章 数据分析","paragraph_title",page=8),
            layout_row(2,"2-11. A 2-12. C",page=8),
            layout_row(3,"2-13. 说明录入依据。",page=8),
            layout_row(0,"承接上一页的原书解答。",page=9),
            layout_row(1,"| . ABC 2-14. |", "table",page=9,asset={"sha256":"fixture"},
                       table={"status":"source_crop",
                              "ocr_candidates":[{"text":"2-14. ABC","confidence":0.91}]}),
        ]}
        items = question_bank_ai._compound_questions(questions)
        answers = question_bank_ai._answer_index([questions, appendix])
        self.assertEqual([item["printed_number"] for item in items], ["2-11","2-12"])
        self.assertEqual([list(item["options"]) for item in items], [list("ABC"),list("ABC")])
        self.assertEqual(answers[2,11][0]["choice_answer"], ["A"])
        self.assertEqual(answers[2,12][0]["choice_answer"], ["C"])
        self.assertEqual({part["source"]["page"] for part in answers[2,13][0]["pieces"]}, {8,9})
        verified = question_bank_stages._pdf_answer_index([questions,appendix])
        self.assertEqual(verified[2,14][0]["choice_answer"], list("ABC"))
        self.assertEqual(verified[2,14][0]["number_evidence"]["text"], "2-14. ABC")

    def test_clearing_exam_data_and_extraction_data_have_different_scopes(self):
        self.add(1, "教材", "textbook", "原始内容", "教材 > 第1章 数据分析")
        c = self.conn
        c.executescript(question_bank._SCHEMA)
        question_exam_tags._init(c)
        c.execute(question_bank_repair._SCHEMA)
        with c:
            for ident in ("q1", "alias"):
                payload = json.dumps({"stem":"根据材料给出计算结果。","answer":"","options":[]})
                c.execute("""INSERT INTO question_bank_items(id,doc_id,chunk_id,source_hash,chapter,payload)
                             VALUES(?,1,(SELECT id FROM chunks WHERE doc_id=1),'v1','1:1',?)""", (ident,payload))
            c.execute("INSERT INTO question_bank_alias VALUES('alias','q1')")
            c.execute("INSERT INTO question_bank_cache VALUES(1,'extract-cache','{}')")
            c.execute("""INSERT INTO question_exam_tag_job(id,chapter,chapter_name,subject,state,single,force,created_at,updated_at)
                         VALUES('job','1:1','数据分析','isolated','paused',0,0,1,1)""")
            c.execute("INSERT INTO question_exam_tag_job_item VALUES('job',0,'q1','pending','')")
            c.execute("INSERT INTO question_exam_tag_cache VALUES('tag-cache','q1','参数计算',0.8)")
            c.execute("INSERT INTO question_exam_tag_outline VALUES('1:1','rev','fixture','v1','[]',1)")
        question_exam_tags.edit(c, {"id":"q1","tag":"参数计算","locked":True})
        item, = question_bank.exam_items(c, ident="q1")
        with c:
            question_exam_tags.import_reference(c, "q1", item, {"answer":"先确认数据。","confidence":0.8})

        def preview(scope):
            return question_bank.clear_data(c,"isolated",{"scope":scope,"dry_run":True})["counts"]

        def clear(scope, expected):
            return question_bank.clear_data(c,"isolated",{"scope":scope,"confirmed":True,"expected":expected})["deleted"]

        exam = preview("exam_tags")
        self.assertEqual(exam["question_exam_tag"], 1)
        with self.assertRaisesRegex(ValueError, "已变化"):
            clear("exam_tags", {**exam,"question_exam_tag":0})
        self.assertEqual(preview("exam_tags"), exam)
        self.assertEqual(clear("exam_tags", exam), exam)
        self.assertEqual(question_exam_tags.status(c), {"state":"idle"})
        self.assertEqual(len(question_bank.exam_items(c)), 1)
        extraction = preview("questions")
        self.assertEqual(extraction["question_bank_items"], 2)
        self.assertEqual(extraction["question_exam_reference_answer"], 1)
        self.assertEqual(extraction["question_bank_cache"], 1)
        self.assertEqual(clear("questions", extraction), extraction)
        self.assertFalse(any(preview("questions").values()))
        self.assertEqual(c.execute("SELECT text FROM chunks WHERE doc_id=1").fetchone()[0], "原始内容")

    def test_removes_unverified_answer_and_marks_missing_options(self):
        text = "1. 选择适合的指标。\nA. 指标甲"
        items, rejected = question_bank._validate({"questions": [
            {"stem": "选择适合的指标。", "quote": text, "options": ["A. 指标甲", "B. 未出现"],
             "answer": "A", "answer_quote": "标准答案：A"},
            {"stem": "模型自创题目。", "quote": text},
        ]}, [{"id": 7, "ref": "slide 2", "text": text}], {}, {}, "")
        self.assertEqual(rejected, 1)
        self.assertTrue(items[0]["incomplete"])
        self.assertEqual(items[0]["answer"], "")
        self.assertEqual(items[0]["options"], ["A. 指标甲"])

    def test_docs_exposes_folder_in_unified_list(self):
        self.add(1, "考试资料", "reference", "模拟试题", corpus="aux")
        with patch.object(config, "ROOT", self.root), \
             patch.object(config, "RAW_DIR", self.root / "subjects/s/raw"):
            row, = dashboard.api_docs(self.conn)["documents"]
        self.assertEqual(row["folder"], "考试资料")

    def test_marked_sections_and_later_answers_are_matched_by_chapter_and_type(self):
        text = ("教材概述，不含练习。\n单项选择题\n1. 选择本章指标。\n多项选择题\n1. 选择所有适合指标。\n"
                "【参考答案】\n一、单项选择题\n1. B\n二、多项选择题\n1. AC\n"
                "【知识要点】\n正文内容无需送出。")
        self.add(3, "考试资料", "reference", text, "材料 > 第1章 例一", "aux")
        with self.conn:
            self.conn.execute("INSERT INTO chunks(doc_id,ord,text,heading_path,source_ref) VALUES(3,1,?,?,?)",
                              ("简答题\n1. 请解释概念乙。\n【参考答案】\n简答题\n1. 这是概念乙的原始解释。",
                               "材料 > 第2章 例二", "p.2"))
        self.conn.executescript(question_bank._SCHEMA)
        docs = question_bank._sources(self.conn)
        chapters, mapping, defaults = question_bank._catalog(self.conn, docs)
        ctx = question_bank.context.make_context("courseware_kp")
        seen = []

        def mock_extract(_ctx, _prompt, args):
            row = args["chunks"][0]
            seen.extend(chunk["text"] for chunk in args["chunks"])
            if row["mode"] == "answers":
                return {"answers": [{"answer": row["text"].partition(". ")[2], "quote": row["text"]}]}
            return {"questions": [{"stem": piece["text"].partition(". ")[2], "quote": piece["text"]}
                                  for piece in args["chunks"]]}

        with patch.object(question_bank, "_request", side_effect=mock_extract), \
             patch.object(layout, "numbered_answers", return_value=[]):
            state = {}
            self.assertEqual(question_bank._extract_doc(self.conn, ctx, docs[0], chapters, mapping, "", state), [])
        self.assertEqual(len(seen), 4)
        self.assertTrue(all("正文" not in value and "概述" not in value for value in seen))
        chapter1 = question_bank.view(self.conn, "3:1", 0)["items"]
        self.assertEqual([x["answer"] for x in chapter1], ["B", "AC"])
        chapter2, = question_bank.view(self.conn, "3:2", 0)["items"]
        self.assertEqual(chapter2["answer"], "这是概念乙的原始解释。")
        self.assertEqual(chapter2["answer_refs"][0]["ref"], "p.2")
        self.assertEqual(state["answers"], 3)

    def test_timeout_and_malformed_json_keep_other_segments_and_resume(self):
        self.add(1, "教材", "textbook", "思考题\n1. 请解释概念甲。\n第2章 示例\n"
                 "简答题\n1. 请解释概念乙。\n第3章 示例\n计算题\n1. 请计算丙。", "教材 > 第1章 示例")
        self.conn.executescript(question_bank._SCHEMA)
        docs = question_bank._sources(self.conn)
        chapters, mapping, defaults = question_bank._catalog(self.conn, docs)
        ctx = question_bank.context.make_context("courseware_kp")
        attempts = []
        recovered = False

        def mock_extract(_ctx, prompt, args):
            value = args["chunks"][0]["text"]
            attempts.append(value)
            if "甲" in value and not recovered:
                raise RemoteUnknownError("读超时")
            if "乙" in value and not prompt.endswith(question_bank._RETRY):
                return {"unexpected": []}
            return {"questions": [{"stem": value.partition(". ")[2], "quote": value}]}

        with patch.object(question_bank, "_request", side_effect=mock_extract):
            warnings = question_bank._extract_doc(self.conn, ctx, docs[0], chapters, mapping, "", {})
            self.assertEqual(len(warnings), 2)
            self.assertIn("续跑", warnings[0])
            self.assertIn("后续 2 章", warnings[1])
            self.assertEqual(len(question_bank.view(self.conn, "1:1", 0)["items"]), 0)
            self.assertEqual(len(attempts), 1)
            recovered = True
            self.assertEqual(question_bank._extract_doc(self.conn, ctx, docs[0], chapters, mapping, "", {}), [])
        self.assertEqual(len(attempts), 5)
        self.assertIn("甲", attempts[1])
        self.assertEqual(len(question_bank.view(self.conn, "1:1", 0)["items"]), 3)

    def test_answers_at_back_are_processed_and_committed_before_next_chapter(self):
        self.add(3, "考试资料", "reference", "第1章 第一部分\n简答题\n1. 请解释概念甲。\n"
                 "第2章 第二部分\n简答题\n1. 请解释概念乙。\n附录 参考答案\n"
                 "第1章 参考答案\n简答题\n1. 这是甲的原文解答。\n"
                 "第2章\n简答题参考解答\n1. 这是乙的原文解答。", corpus="aux")
        self.conn.executescript(question_bank._SCHEMA)
        doc, = question_bank._sources(self.conn)
        ctx = question_bank.context.make_context("courseware_kp")
        called = []

        def mock_extract(_ctx, _prompt, args):
            row, = args["chunks"]
            called.append((row["mode"], row["scope"]))
            value = row["text"].partition(". ")[2]
            if row["mode"] == "answers":
                return {"answers": [{"answer": value, "quote": row["text"]}]}
            if row["scope"] == "chapter-2":
                saved, = self.conn.execute("SELECT payload FROM question_bank_items")
                self.assertEqual(json.loads(saved[0])["answer"], "这是甲的原文解答。")
                self.assertFalse(self.conn.in_transaction)
            return {"questions": [{"stem": value, "quote": row["text"]}]}

        with patch.object(question_bank, "_request", side_effect=mock_extract), \
             patch.object(layout, "numbered_answers", return_value=[]):
            state = {}
            self.assertEqual(question_bank._extract_doc(self.conn, ctx, doc, {}, {}, "", state), [])
        self.assertEqual(called, [("questions", "chapter-1"), ("answers", "chapter-1"),
                                  ("questions", "chapter-2"), ("answers", "chapter-2")])
        self.assertEqual((state["chapters_done"], state["answers"]), (2, 2))

    def test_answer_heading_variants_and_inline_answers(self):
        for label in ("答案", "【参考答案】", "附录 参考解析", "习题答案及详解", "二、选择题答题参考"):
            self.assertEqual(layout.section(label)[0], "answers", label)
        raw = [{"id": 4, "heading": "", "text": "选择题\n1. 选出答案。\n答案：A\n2. 请再选择。\n参考答案：1. A 2. B"}]
        questions, answers = layout.regions(raw, "exam")
        self.assertIn("答案：A\n2. 请再选择。", questions["text"])
        self.assertEqual(answers["text"], "1. A 2. B")

    def test_ambiguous_unscoped_answers_do_not_attach_to_any_question(self):
        first = {"number": "1", "scope": "chapter-1", "type": "single"}
        second = {"number": "1", "scope": "chapter-2", "type": "single"}
        part = [{"id": 10, "ref": "p.3", "scope": "", "type": "single", "text": "1-2 BD"}]
        answers, complete = layout.local_keys(part)
        self.assertTrue(complete)
        self.assertEqual([x["answer"] for x in answers], ["B", "D"])
        layout.link_answers([first, second], answers)
        self.assertNotIn("answer", first)
        self.assertNotIn("answer", second)

    def test_numbered_answers_join_page_continuations_and_retain_both_references(self):
        base = {"mode": "answers", "scope": "chapter-2", "type": "written"}
        part = [
            {**base, "id": 1, "ref": "p.27", "text": "1. 这段原文跨页延\n"},
            {**base, "id": 2, "ref": "p.28", "text": "23\n续到下一页。\n这是没有被重复拼接的原文。"},
            {**base, "id": 3, "ref": "p.28", "text": "这是没有被重复拼接的原文。\n2. 另一个答案。\n(1) 这个步骤没有另立题号。"},
        ]
        answers = layout.numbered_answers(part)
        self.assertEqual([a["number"] for a in answers], ["1", "2"])
        self.assertEqual(answers[0]["answer"], "这段原文跨页延\n续到下一页。\n这是没有被重复拼接的原文。")
        self.assertEqual([r["chunk_id"] for r in answers[0]["answer_refs"]], [1, 2])
        self.assertIn("(1) 这个步骤", answers[1]["answer"])
        self.assertEqual(layout.numbered_answers([{**part[0], "text": "1. 原文\n3. 跳号"}]), [])

    def test_unverified_response_records_warning_and_processes_next_chapter(self):
        self.add(1, "教材", "textbook", "第1章 示例\n简答题\n1. 请解释概念甲。\n"
                 "第2章 示例\n简答题\n1. 请解释概念乙。")
        self.conn.executescript(question_bank._SCHEMA)
        doc, = question_bank._sources(self.conn)
        ctx = question_bank.context.make_context("courseware_kp")
        seen = []

        def pretend(_ctx, _prompt, args):
            row, = args["chunks"]
            seen.append(row["scope"])
            rows = [{"stem": row["text"][3:].strip(), "quote": row["text"]}]
            if row["scope"] == "chapter-1":
                rows.append({"stem": "此条无法核对", "quote": "原文未出现"})
            return {"questions": rows}

        with patch.object(question_bank, "_request", side_effect=pretend):
            state = {}
            warnings = question_bank._extract_doc(self.conn, ctx, doc, {}, {}, "", state)
        self.assertEqual(seen, ["chapter-1", "chapter-1", "chapter-2"])
        self.assertEqual(state["chapters_done"], 2)
        self.assertFalse(state.get("paused"))
        self.assertEqual(state["questions"], 2)
        self.assertIn("待复核", warnings[0])


if __name__ == "__main__":
    unittest.main()
