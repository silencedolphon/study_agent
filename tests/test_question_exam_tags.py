"""Offline grading fixtures for exam tags, including interruption and portability."""
import io
import json
import tempfile
import threading
import time
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import config, db, question_bank, question_bank_repair, question_exam_tags as tags, share

CHAPTER = "1:1"
FIRST, SECOND = "稳态浓度估算", "给药间隔计算"


class QuestionExamTagTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db_path = self.root / "study.db"
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)
        self.conn.executescript(question_bank._SCHEMA)
        with self.conn:
            self.conn.execute(
                "INSERT INTO documents(id,path,abs_path,title,kind,content_hash,role,status,n_chunks)"
                " VALUES(1,'raw/教材/book.txt','missing.txt','教材','text',?,'textbook','ok',1)",
                ("a"*64,))
            self.conn.execute(
                "INSERT INTO chunks(id,doc_id,ord,text,heading_path,source_ref) "
                "VALUES(17,1,0,'第一章 剂量理论','教材 > 第1章 剂量理论','p.1')")
        setting = patch.object(config, "DB_PATH", self.db_path)
        setting.start()
        self.addCleanup(setting.stop)

    def seed(self, count, *, missing=()):
        with self.conn:
            for n in range(count):
                text = f"请根据指定条件推导第 {n+1} 组题目的参数。"
                payload = {"stem": text, "options": [], "answer": "" if n in missing else "依据材料给出的公式求值",
                           "type": "calculation", "number": str(n+1), "incomplete": False,
                           "refs": [{"chunk_id": 17, "ref": "p.1"}], "answer_refs": []}
                self.conn.execute("INSERT INTO question_bank_items(id,doc_id,chunk_id,source_hash,chapter,payload) "
                                  "VALUES(?,1,17,?,?,?)", (str(n), "a"*64, CHAPTER, json.dumps(payload)))

    def wait_state(self, job, expected):
        for _ in range(300):
            snap = tags.status(self.conn, job)
            if snap["state"] in expected and not tags.running():
                return snap
            time.sleep(.02)
        self.fail(f"Unexpected job state: {snap}")

    def test_hundred_questions_pause_resume_no_duplicate_calls_and_filter(self):
        self.seed(100)
        sent, modes = Counter(), Counter()
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def model(messages, **kwargs):
            user = json.loads(messages[-1]["content"])
            self.assertEqual(user["school_level"], "大学专业课")
            self.assertEqual(user["references"], {})
            self.assertLessEqual(kwargs["temperature"], .3)
            if "examples" in user:
                modes["outline"] += 1
                return {"content":json.dumps({"labels":[FIRST, SECOND]}, ensure_ascii=False)}
            modes["batch"] += 1
            started.set()
            if not release.wait(4):
                raise AssertionError("test paused requests were not released")
            results = []
            for item in user["questions"]:
                sent[item["id"]] += 1
                expected = FIRST if int(item["id"])%2 == 0 else SECOND
                code = next(code for code, label in user["labels"].items() if label == expected)
                results.append({"id":item["id"], "tag_id":code, "confidence":.9})
            return {"content":json.dumps({"items":results}, ensure_ascii=False)}

        plan = tags.estimate(self.conn, {"chapter":CHAPTER})
        self.assertEqual((plan["eligible"], plan["calls"]), (100,14))
        with patch.object(tags.chat,"chat_once",side_effect=model):
            job = tags.start(self.conn,"test",{"chapter":CHAPTER,"confirmed":True})["id"]
            try:
                self.assertTrue(started.wait(4))
                self.assertEqual(tags.pause(self.conn,job)["state"],"pausing")
            finally:
                release.set()
            paused = self.wait_state(job, {"paused"})
            self.assertGreater(paused["success"],0)
            self.assertGreater(paused["remaining"],0)
            tags.resume(self.conn,job,"test")
            final = self.wait_state(job, {"done"})
        self.assertEqual((final["success"], final["failed"], final["remaining"]),(100,0,0))
        self.assertEqual((modes["outline"],modes["batch"]),(1,13))
        self.assertEqual(sent, Counter({str(i):1 for i in range(100)}))
        second_page = question_bank.view(self.conn,CHAPTER,40,{SECOND})
        self.assertEqual(second_page["filtered_count"],50)
        self.assertEqual(second_page["exam_distribution"]["total"],100)
        self.assertEqual(len(second_page["items"]),10)
        self.assertTrue(all(i["exam_tag"]["tag"] == SECOND for i in second_page["items"]))

    def test_invalid_material_lock_and_invalid_model_output(self):
        self.seed(4, missing=(0,))
        with self.conn:
            row = json.loads(self.conn.execute("SELECT payload FROM question_bank_items WHERE id='0'").fetchone()[0])
            row["stem"] = "根据下图选择符合条件的表达式。"
            self.conn.execute("UPDATE question_bank_items SET payload=? WHERE id='0'", (json.dumps(row),))
        tags.edit(self.conn,{"id":"1","tag":"手工校对考法","locked":True})
        with self.assertRaises(ValueError):
            tags.edit(self.conn,{"id":"0","tag":"本题考查剂量。","locked":True})
        self.assertEqual(tags.estimate(self.conn,{"chapter":CHAPTER})["eligible"],2)
        def model(messages, **kwargs):
            user = json.loads(messages[-1]["content"])
            if "examples" in user:
                return {"content":json.dumps({"labels":[FIRST]},ensure_ascii=False)}
            self.assertEqual({r["id"] for r in user["questions"]},{"2","3"})
            return {"content":json.dumps({"items":[{"id":"2","tag_id":next(code for code, label in user["labels"].items() if label == FIRST),"confidence":.95},
                                                    {"id":"3","tag":"这是一段超过限额的考点说明","confidence":.98}]},
                                         ensure_ascii=False)}
        with patch.object(tags.chat,"chat_once",side_effect=model):
            job=tags.start(self.conn,"test",{"chapter":CHAPTER,"confirmed":True})["id"]
            final=self.wait_state(job,{"done"})
        self.assertEqual((final["success"],final["failed"],final["skipped"],final["requests"]),(1,2,1,2))
        stats=question_bank.view(self.conn,CHAPTER,0)
        by_id={r["id"]:r["exam_tag"] for r in stats["items"]}
        self.assertTrue(by_id["1"]["locked"])
        self.assertEqual(by_id["0"]["failure_reason"],"缺少作答所需的图表")
        self.assertEqual(by_id["3"]["tag"],tags.UNKNOWN)
        self.assertEqual(by_id["3"]["status"],"failed")
        self.assertEqual(by_id["3"]["failure_reason"],"标签超过 10 个字符")

    def test_single_and_sharing_preserve_manually_locked_label(self):
        self.seed(1)
        question_bank.assign(self.conn,"0","")
        with patch.object(tags.chat,"chat_once",return_value={"content":json.dumps({"tag":FIRST,"confidence":.94})}) as model:
            job=tags.start(self.conn,"test",{"id":"0","confirmed":True})["id"]
            self.assertEqual(self.wait_state(job,{"done"})["success"],1)
            self.assertEqual(model.call_count,1)
            self.assertEqual(tags.estimate(self.conn,{"id":"0"})["calls"],0)
        tags.edit(self.conn,{"id":"0","tag":"手工校对考法","locked":True})
        source=share.export_doc(1,self.root/"tagged.zip",root=self.root,db_path=self.db_path,log_dir=self.root/"logs")
        target=self.root/"receiver"
        target.mkdir()
        result=share.import_package(source["zip"],root=target,db_path=target/"study.db",log_dir=target/"logs",raw_dir=target/"raw")
        self.assertEqual(result["content_report"]["success"],1)
        with closing(db.connect(target/"study.db")) as conn:
            row=conn.execute("SELECT * FROM question_exam_tag").fetchone()
            self.assertEqual((row["tag"],row["source"],row["locked"]),("手工校对考法","manual",1))

    def test_ai_reference_stored_separately_reused_and_shared(self):
        self.seed(1, missing=(0,))
        calls = []

        def model(messages, **kwargs):
            user = json.loads(messages[-1]["content"])
            if "examples" in user:
                calls.append("outline")
                self.assertEqual(user["examples"][0]["ai_reference_answer"], "依据题目给定条件进行换算。")
                return {"content":json.dumps({"labels":[FIRST]})}
            item, = user["questions"]
            if "labels" not in user:
                calls.append("answer")
                return {"content":json.dumps({"items":[{"id":item["id"],"solvable":True,
                    "answer":"依据题目给定条件进行换算。","confidence":.95}]})}
            calls.append("tag")
            self.assertEqual(item["answer"],"")
            self.assertEqual(item["ai_reference_answer"],"依据题目给定条件进行换算。")
            if calls.count("tag") == 1:
                return {"content":json.dumps({"tag_id":"T99","confidence":.95})}
            return {"content":json.dumps({"tag_id":next(iter(user["labels"])),"confidence":.95})}

        self.assertEqual(tags.estimate(self.conn, {"id":"0"})["reference_calls"],1)
        with patch.object(tags.chat,"chat_once",side_effect=model):
            first=tags.start(self.conn,"test",{"id":"0","confirmed":True})["id"]
            self.assertEqual(self.wait_state(first,{"done"})["failed"],1)
            item=question_bank.view(self.conn,CHAPTER,0)["items"][0]
            self.assertEqual(item["exam_tag"]["failure_reason"],"模型选了不存在的标签编号")
            self.assertEqual(tags.estimate(self.conn, {"id":"0","force":True})["reference_calls"],0)
            second=tags.start(self.conn,"test",{"id":"0","force":True,"confirmed":True})["id"]
            self.assertEqual(self.wait_state(second,{"done"})["success"],1)
        self.assertEqual(calls,["answer","outline","tag","tag"])
        item=question_bank.view(self.conn,CHAPTER,0)["items"][0]
        self.assertEqual(item["answer"],"")
        self.assertEqual(item["answer_refs"],[])
        self.assertEqual(item["exam_reference_answer"]["answer"],"依据题目给定条件进行换算。")
        package=share.export_doc(1,self.root/"reference.zip",root=self.root,db_path=self.db_path,log_dir=self.root/"logs")
        target=self.root/"receiving"
        target.mkdir()
        share.import_package(package["zip"],root=target,db_path=target/"study.db",log_dir=target/"logs",raw_dir=target/"raw")
        with closing(db.connect(target/"study.db")) as receiving:
            item=question_bank.view(receiving,CHAPTER,0)["items"][0]
        self.assertEqual(item["answer"],"")
        self.assertEqual(item["exam_reference_answer"]["answer"],"依据题目给定条件进行换算。")
        self.assertEqual(item["exam_tag"]["tag"],FIRST)

    def test_pdf_rules_are_replaced_and_missing_source_answer_is_solved_first(self):
        self.seed(3, missing=(0, 2))
        with self.conn:
            tags._init(self.conn)
            self.conn.execute("""UPDATE question_bank_items SET payload=json_set(payload,
                '$.fidelity','local-pdf-v1','$.incomplete',json('true'),'$.fidelity_status','provisional',
                '$.fidelity_flags',json('["source_answer_not_located"]')) WHERE id='0'""")
            self.conn.execute("""UPDATE question_bank_items SET payload=json_set(payload,
                '$.fidelity','local-pdf-v1','$.fidelity_status','provisional',
                '$.fidelity_flags',json('["referenced_image_not_located"]')) WHERE id='2'""")
            tags._store(self.conn, tags._items(self.conn, ident="0")[0], "给成年男性患者", "done",
                        model="local-source-rule", version="local-source-rule-v1")
            tags._extend_outline(self.conn, CHAPTER, ["以时间为横坐标"], "local-source-rule")
        tags.edit(self.conn, {"id":"1","tag":SECOND,"locked":True})
        old = question_bank.view(self.conn, CHAPTER, 0)["items"][0]
        self.assertEqual(old["exam_tag"]["status"], "pending")
        plan = tags.estimate(self.conn, {"chapter": CHAPTER})
        self.assertEqual((plan["eligible"], plan["skipped"], plan["reference_answers"], plan["precheck_failed"]),
                         (1, 1, 1, 1))
        calls = []

        def model(messages, **_):
            payload = json.loads(messages[-1]["content"])
            if "examples" in payload:
                calls.append("outline")
                self.assertNotIn("给成年男性患者", payload["existing"])
                self.assertEqual(payload["examples"][0]["ai_reference_answer"], "用平均浓度估算。")
                return {"content": json.dumps({"labels": [FIRST, "药物消除是指"]})}
            item, = payload["questions"]
            self.assertEqual(item["id"], "0")
            if "labels" not in payload:
                calls.append("answer")
                return {"content": json.dumps({"items": [{"id":"0","solvable":True,
                    "answer":"用平均浓度估算。","confidence":.95}]})}
            calls.append("tag")
            self.assertEqual(item["ai_reference_answer"], "用平均浓度估算。")
            self.assertNotIn("药物消除是指", payload["labels"].values())
            code = next(k for k,v in payload["labels"].items() if v == FIRST)
            return {"content": json.dumps({"items": [{"id":"0","tag_id":code,"confidence":.95}]})}

        with patch.object(tags.chat, "chat_once", side_effect=model):
            job = tags.start(self.conn, "test", {"chapter": CHAPTER, "confirmed": True})
            outcome = self.wait_state(job["id"], {"done"})
        self.assertEqual(calls, ["answer", "outline", "tag"])
        self.assertEqual((outcome["success"], outcome["failed"], outcome["skipped"]), (1, 1, 1))
        current = tags._all_tags(self.conn, ["0", "1", "2"])
        self.assertEqual((current["0"]["tag"], current["1"]["tag"]), (FIRST, SECOND))
        self.assertEqual(current["2"]["failure_reason"], "缺少题目引用的原图")

    def test_confirmed_duplicates_restore_one_evidenced_answer_and_preview_rolls_back(self):
        self.seed(2, missing=(0,1))
        with self.conn:
            payload = {"stem":"哪项条件符合教材给出的要求？","options":["A. 条件甲","B. 条件乙"],
                       "number":"6","type":"single","scope":"chapter-1","answer":"","answer_refs":[],
                       "refs":[{"chunk_id":17,"ref":"p.1"}]}
            self.conn.execute("UPDATE question_bank_items SET payload=? WHERE id='0'", (json.dumps(payload),))
            self.conn.execute("UPDATE question_bank_items SET payload=? WHERE id='1'",
                              (json.dumps({**payload,"options":[],"incomplete":True}),))
            self.conn.execute("UPDATE chunks SET text=? WHERE id=17",
                              ("第一章 剂量理论\n参考答案\n一、单项选择题\n6. B",))
        plan=tags.estimate(self.conn,{"chapter":CHAPTER})
        self.assertEqual((plan["total"],plan["reference_answers"]),(1,0))
        self.assertEqual(len(question_bank.exam_items(self.conn,CHAPTER)),2)
        with self.conn:
            results=question_bank_repair.repair_selection(self.conn,CHAPTER)
        self.assertEqual(results,{"duplicates":1,"recovered":1})
        item=question_bank.exam_items(self.conn,CHAPTER)[0]
        self.assertEqual(item["options"],["A. 条件甲","B. 条件乙"])
        self.assertEqual((item["answer"],item["answer_refs"][0]["chunk_id"]),("B",17))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM question_bank_items").fetchone()[0],2)

    def test_tag_can_select_from_full_chapter_vocabulary(self):
        vocabulary={"T01":FIRST,"T02":SECOND}
        item={"chapter_name":"第 1 章 剂量理论"}
        self.assertEqual(tags._checked_tag(item,{"tag_id":"T02"},vocabulary),(SECOND,""))
        self.assertEqual(tags._checked_tag(item,{"tag_id":"T99"},vocabulary),
                         (tags.UNKNOWN,"模型选了不存在的标签编号"))
        self.assertEqual(tags._checked_tag(item,{"tag":"剂量理论"},vocabulary),
                         (tags.UNKNOWN,"模型把章节名作为了考点"))

    def test_json_mode_has_keyword_even_with_legacy_template(self):
        def provider(messages, **kwargs):
            self.assertEqual(kwargs["response_format"], {"type":"json_object"})
            self.assertIn("json", messages[0]["content"].casefold())
            return {"content": '{"items":[]}'}
        with patch.object(tags.chat,"chat_once",side_effect=provider) as model:
            for version in (tags.ANSWER_VERSION, "question-exam-tag-v2", tags.TAG_VERSION):
                data, reason, attempts, _ = tags._ask(tags._ctx("test"),version,{"questions":[]})
                self.assertEqual((data,reason,attempts),({"items":[]},"",1))
            self.assertEqual(model.call_count,3)

    def test_exam_calls_send_max_reasoning_without_token_cap(self):
        payloads = []

        def provider(request, **kwargs):
            payloads.append(json.loads(request.data))
            return io.BytesIO(b'{"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}]}')

        with patch.object(tags.chat.model_http, "open_model", side_effect=provider), \
             patch.object(tags.agent_bridge, "complete", return_value=None), \
             patch.object(config, "pipeline_key", return_value="fixture"), \
             patch.object(tags.context, "runtime_enabled", return_value=True):
            ctx = tags._ctx("test")
            for version in (tags.ANSWER_VERSION, tags.OUTLINE_VERSION, tags.TAG_VERSION):
                data, reason, attempts, _ = tags._ask(ctx, version, {"questions": []})
                self.assertEqual((data, reason, attempts), ({}, "", 1))
        self.assertEqual(len(payloads), 3)
        for payload in payloads:
            self.assertEqual(payload["thinking"], {"type": "enabled"})
            self.assertEqual(payload["reasoning_effort"], "max")
            self.assertNotIn("max_tokens", payload)

    def test_provider_error_retains_http_status_without_raw_detail(self):
        error = tags.chat.ChatError("模型接口返回 HTTP 400：messages must contain json; do not forward this detail")
        with patch.object(tags.chat,"chat_once",side_effect=error) as model:
            data, reason, attempts, _ = tags._ask(tags._ctx("test"),tags.TAG_VERSION,{"questions":[]})
        self.assertIsNone(data)
        self.assertEqual((reason,attempts),("模型接口拒绝 JSON 模式参数（HTTP 400）",1))
        self.assertEqual(model.call_count,1)
        self.assertEqual(tags._provider_error(tags.chat.ChatError("HTTP 401: private")),
                         "模型密钥认证失败（HTTP 401）")

    def test_valid_proposals_are_added_once_and_available_to_later_batches(self):
        self.seed(25)
        vocabularies = []

        def model(messages, **kwargs):
            payload = json.loads(messages[-1]["content"])
            if "examples" in payload:
                return {"content":json.dumps({"labels":[FIRST]})}
            vocabularies.append(dict(payload["labels"]))
            if payload["questions"][0]["id"] == "24":
                self.assertEqual(payload["labels"], {"T01":FIRST,"T02":SECOND})
                items = [{"id":"24","tag_id":"T02","confidence":.9}]
            else:
                self.assertEqual(payload["labels"], {"T01":FIRST})
                items = [{"id":question["id"],"proposed_tag":SECOND,"confidence":.9}
                         for question in payload["questions"]]
            return {"content":json.dumps({"items":items})}

        with patch.object(tags.chat, "chat_once", side_effect=model):
            job = tags.start(self.conn, "test", {"chapter":CHAPTER,"confirmed":True})["id"]
            final = self.wait_state(job, {"done"})
        self.assertEqual((final["success"],final["failed"]), (25,0))
        self.assertEqual(tags._outline(self.conn,CHAPTER)[0],[FIRST,SECOND])
        self.assertEqual(len(vocabularies),4)
        results=question_bank.view(self.conn,CHAPTER,0)["items"]
        self.assertTrue(all(item["exam_tag"]["tag"]==SECOND for item in results))
