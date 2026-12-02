
from io import StringIO
import json
from queue import SimpleQueue
import secrets
import threading
import unittest
from types import SimpleNamespace

from core import console_capabilities as caps
from core import study_console


class StudyConsoleTest(unittest.TestCase):
    def setUp(self):
        self.console = study_console.Console()
        self.turn = {"id": "turn", "status": "running", "prompt": "准备摘题",
                     "actions": [], "activities": [], "calls": 0,
                     "token": secrets.token_urlsafe(24), "stop": threading.Event()}
        self.thread = {"id": "thread", "subject": "pharmacy", "turns": [self.turn]}
        self.console.threads[self.thread["id"]] = self.thread
        self.console.active = self.thread, self.turn
        self.executions = []

    def request(self, token, method, params=None):
        def unknown(*args):
            self.fail("unexpected dashboard access")
        request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.console.mcp(token, request, unknown, unknown,
                                lambda name, cap, body, subject: (body, f"当前学科 {subject}"))

    def test_mcp_token_and_tools(self):
        self.assertEqual(self.request("invalid", "tools/list")[0], 401)
        code, response = self.request(self.turn["token"], "tools/list")
        self.assertEqual(code, 200)
        advertised = {tool["name"] for tool in response["result"]["tools"]}
        self.assertIn("propose_extract_questions", advertised)
        self.assertFalse(advertised & {"bash", "pwsh", "run_command", "read_file"})
        self.turn["stop"].set()
        self.assertEqual(self.request(self.turn["token"], "tools/list")[0], 401)

    def test_native_desk_replaces_legacy_learning_actions(self):
        self.turn["desk"] = True
        code, response = self.request(self.turn["token"], "tools/list")
        self.assertEqual(code, 200)
        advertised = {tool["name"] for tool in response["result"]["tools"]}
        self.assertTrue({"study_library", "study_plan", "coach_import_textbook"} <= advertised)
        self.assertTrue({"execute_create_subject", "execute_remove_document"} <= advertised)
        self.assertFalse(any(name.startswith("propose_") for name in advertised))
        self.assertTrue({"execute_ingest_books", "execute_ingest_courseware", "execute_ingest_pending",
                         "execute_convert_office", "execute_import_path", "execute_retry_ingest", "execute_cancel_ingest"}
                        <= advertised)
        self.assertFalse({"execute_extract_questions", "execute_filter_terms"} & advertised)

    def test_reply_to_native_question_is_bound_to_the_active_card(self):
        self.turn["runtime_input"] = replies = SimpleQueue()
        event = {"event": "question", "requestId": "ask-1", "questions": [
            {"id": "course", "question": "读哪份资料？", "options": [{"label": "教材"}]},
            {"id": "chapter", "question": "读哪一章？"},
        ]}
        self.console._runtime_question(self.turn, event, "")
        values = {"thread": "thread", "turn": "turn", "action": "ask-1", "answers": [
            {"id": "course", "selected": ["课件"]},
            {"id": "chapter", "selected": [], "custom": "第十一章"},
        ]}
        with self.assertRaises(ValueError):
            self.console.reply_to_question("pharmacy", values)
        self.assertTrue(replies.empty())
        values["answers"][0]["selected"] = ["教材"]
        with self.assertRaises(ValueError):
            self.console.reply_to_question("another-subject", values)
        result = self.console.reply_to_question("pharmacy", values)
        self.assertEqual(result["turns"][0]["actions"][0]["status"], "answered")
        self.assertEqual(replies.get_nowait()["result"]["answers"], values["answers"])
        with self.assertRaises(ValueError):
            self.console.reply_to_question("pharmacy", values)
        self.assertTrue(replies.empty())

        self.console._runtime_question(self.turn, {**event, "requestId": "ask-2"}, "")
        self.console._runtime_question(self.turn, {"event": "question_cancelled", "requestId": "ask-2"}, "")
        self.assertEqual(self.turn["actions"][-1]["status"], "expired")
        with self.assertRaises(ValueError):
            self.console.reply_to_question("pharmacy", {**values, "action": "ask-2", "skip": True})

    def test_desk_executes_once_and_expires_old_cards(self):
        import json
        self.turn.update(desk=True, prompt="把资料 7 的标题改成 新标题")
        args = {"name": "execute_rename_document", "arguments": {"doc_id": 7, "title": "新标题"}}

        def execute(name, cap, body, subject, turn):
            self.executions.append((name, body, subject))
            return {"ok": True}, "资料编号 7"

        for trial in (False, True):
            _, response = self.console.mcp(self.turn["token"], {"jsonrpc":"2.0","id":1,
                "method":"tools/call","params":args}, None, None, None, execute)
            data = json.loads(response["result"]["content"][0]["text"])
            self.assertEqual(data["status"], "executed")
            self.assertEqual(bool(data.get("already_completed")), trial)
        self.assertEqual(len(self.executions), 1)
        self.assertEqual(self.turn["actions"][0]["kind"], "receipt")
        self.turn["actions"].append({"kind":"confirm","id":"before","status":"pending"})
        self.turn["status"] = "done"
        self.assertEqual(self.console._snapshot(self.thread)["turns"][0]["actions"][-1]["status"], "expired")
        with self.assertRaises(ValueError):
            self.console.decide("pharmacy", {"thread":"thread","turn":"turn","action":"before","decision":"approve"}, None)

    def test_rebuilt_lecture_cannot_be_removed_using_old_state(self):
        from unittest.mock import patch
        from tools import dashboard
        bridge = dashboard._console_dashboard
        cap = caps.WRITE["remove_document"]
        current_subject = dashboard.subjects_mod.current()
        old = ("第 11 章 · 课件精讲", "讲义/1-11/lecture.md", "old", 10.0)
        new = (*old[:2], "new", 11.0)
        with patch.object(bridge, "document_versions", return_value={5:new}), patch.object(bridge, "execute") as mutation:
            for prompt in ("请重做讲义，旧稿再删掉", "请删除旧讲义，资料编号 5", "请移除当前讲义，资料编号 5"):
                with self.assertRaises(ValueError):
                    bridge.execute_now("remove_document", cap, {"doc_ids":[5]}, current_subject,
                                       {"prompt":prompt, "document_versions":{5:old}})
            mutation.assert_not_called()
        with patch.object(bridge, "document_versions", return_value={5:new}):
            bridge._authorize_deletion("remove_document", {"doc_ids":[5]},
                                       {"prompt":"请移除当前讲义，资料编号 5", "document_versions":{5:new}})
            with self.assertRaisesRegex(ValueError, "覆盖同一记录"):
                bridge._authorize_deletion("remove_document", {"doc_ids":[5]},
                                           {"prompt":"请删除旧讲义，资料编号 5", "document_versions":{5:new}})
            with self.assertRaises(ValueError):
                bridge._authorize_deletion("clear_bank", {"scope":"questions"},
                                           {"prompt":"请清空第11章题库数据"})

    def test_native_study_turn_continues_past_the_previous_call_limit(self):
        self.turn["desk"] = True
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "read_tasks", "arguments": {}}}
        for _ in range(600):
            code, response = self.console.mcp(self.turn["token"], request, None,
                                              lambda subject: {"tasks": []}, None)
            self.assertEqual(code, 200)
            self.assertFalse(response["result"].get("isError"), response)
        self.assertEqual(self.turn["calls"], 600)
        self.assertEqual(len(self.turn["activities"]), 60)

    def test_proposal_approval_is_bound_and_one_time(self):
        payload = {"name": "propose_extract_questions", "arguments": {"doc_ids": [1]}}
        _, response = self.request(self.turn["token"], "tools/call", payload)
        self.assertFalse(response["result"].get("isError"))
        self.request(self.turn["token"], "tools/call", payload)
        self.assertEqual(len(self.turn["actions"]), 1)
        item = self.turn["actions"][0]
        args = {"thread": "thread", "turn": "turn", "action": item["id"], "decision": "approve"}

        def execute(name, body, subject):
            self.executions.append((name, body, subject))
            return {"started": True}
        with self.assertRaises(ValueError):
            self.console.decide("pharmacy", args, execute)
        self.turn["status"] = "done"
        with self.assertRaises(ValueError):
            self.console.decide("other", args, execute)
        self.assertEqual(self.executions, [])
        self.assertTrue(self.console.decide("pharmacy", args, execute)["ok"])
        self.assertEqual(self.executions, [("extract_questions", {"doc_ids": [1]}, "pharmacy")])
        with self.assertRaises(ValueError):
            self.console.decide("pharmacy", args, execute)

    def test_cannot_send_extra_params_or_raw_route(self):
        payload = {"name": "propose_extract_questions", "arguments": {"doc_ids": [1], "confirmed": True}}
        _, response = self.request(self.turn["token"], "tools/call", payload)
        self.assertTrue(response["result"]["isError"])
        with self.assertRaises(ValueError):
            caps.validate("extract_questions", caps.WRITE["extract_questions"], {"doc_ids": [True]})
        self.assertFalse(self.turn["actions"])

    def test_compact_tool_results(self):
        record = {"path": "D:/absolute", "title": "课程", "body": "a sk-01234567890123456789"}
        self.assertEqual(caps.compact(record), {"title": "课程", "body": "a [已隐藏凭据]"})

    def test_long_runtime_answer_and_previous_message_remain_readable(self):
        answer = "完整段落\n" * 32_000 + "结尾校验"
        frame = json.dumps({"kind": "completed", "answer": answer}, ensure_ascii=False)
        process = SimpleNamespace(stdout=StringIO(frame + "\n"))
        self.assertEqual(self.console._read_runtime_result(process, self.turn)["answer"], answer)
        previous = {"id": "earlier", "status": "done", "prompt": "检查内容", "answer": answer, "actions": []}
        self.thread["turns"].insert(0, previous)
        self.assertTrue(study_console._history(self.thread)[0]["回复"]["需续读"])
        received = []
        offset = 0
        while offset is not None:
            result = self.console._read_console_text(
                "read_conversation_message", {"turn_id": "earlier", "field": "answer", "offset": offset}, self.thread)
            received.append(result["text"])
            offset = result["next_offset"]
        self.assertEqual("".join(received), answer)

    def test_long_tool_output_pages_keep_all_items_with_redaction(self):
        original = {"rows": [str(i) * 180 for i in range(90)], "token": "hidden", "tail": "完整尾部"}
        initial = json.loads(self.console._encode_tool_output(original, self.turn))
        previous = self.console._snapshot(self.thread)
        self.console._activity(self.turn, "读取后续")
        self.assertNotEqual(self.console._snapshot(self.thread)["revision"], previous["revision"])
        current = self.console._snapshot(self.thread)
        self.assertTrue(self.console._snapshot(self.thread, current["revision"])["unchanged"])
        chunks = [initial["text"]]
        offset = initial["next_offset"]
        while offset is not None:
            part = self.console._read_console_text(
                "read_tool_output", {"result_id": initial["result_id"], "offset": offset}, self.thread)
            chunks.append(part["text"])
            offset = part["next_offset"]
        self.assertEqual(json.loads("".join(chunks)), {"rows": original["rows"], "tail": "完整尾部"})

    def test_runtime_phase_events_do_not_end_turn(self):
        process = SimpleNamespace(stdout=StringIO(
            '{"event":"phase","phase":"retrying"}\n{"event":"phase","phase":"model"}\n'
            '{"kind":"completed","answer":"学科名称是什么？"}\n'))
        result = self.console._read_runtime_result(process, self.turn)
        self.assertEqual(self.turn["phase"], "model")
        self.assertEqual(result, {"kind": "completed", "answer": "学科名称是什么？"})

    def test_textbook_batch_prepares_original_queue_plan(self):
        from unittest.mock import patch
        from tools import dashboard
        cap = caps.WRITE["batch_textbook"]
        params = caps.validate("batch_textbook", cap, {"doc_id": 1, "chapters": [3, 4], "mode": "textbook"})
        with patch.object(dashboard, "_book_batch_estimate", return_value={"ok": True, "calls": 2}):
            body, summary = dashboard._console_dashboard.prepare(
                "batch_textbook", cap, params, dashboard.subjects_mod.current())
        self.assertTrue(body["token"])
        self.assertIn("4 次", summary)
        dashboard.textbook_batch_mod._plans.pop(body["token"], None)

    def test_redo_uses_options_documents_and_forces_original_batch_pipeline(self):
        from unittest.mock import patch
        from tools import dashboard
        targets = {"documents": [{"doc_id": 2, "title": "第11章 多剂量给药", "n_leaf_pages": 44,
                                   "already_done": True, "est_calls": 49, "est_cost_cny": 1.847158}]}
        redo = caps.WRITE["redo_courseware"]
        subject = dashboard.subjects_mod.current()
        with patch.object(dashboard, "api_kp_build_options", return_value=targets), \
                patch.object(dashboard.config, "activate"), \
                patch.object(dashboard.kp_batch_mod, "start", return_value={"started": True}) as start:
            bridge = dashboard._console_dashboard
            body, summary = bridge.prepare("redo_courseware", redo, {"doc_ids": [2]}, subject)
            self.assertIn("第11章 多剂量给药", summary)
            self.assertIn("备份旧产物", summary)
            self.assertIn("¥1.8472", summary)
            start.assert_not_called()
            result = bridge.execute("redo_courseware", body, subject)
            self.assertTrue(result["started"])
            self.assertEqual(start.call_args.args, ([2],))
            self.assertIs(start.call_args.kwargs["force"], True)
            self.assertIs(start.call_args.kwargs["skip_done"], False)
            self.assertEqual(start.call_args.kwargs["per_doc_max_cost"], 1.85)

    def test_normal_courseware_plan_skips_completed_items_and_reports_exclusion(self):
        from unittest.mock import patch
        from tools import dashboard
        targets = {"documents": [
            {"doc_id": 2, "title": "已整理的课件", "n_leaf_pages": 5, "already_done": True},
            {"doc_id": 3, "title": "待整理的课件", "n_leaf_pages": 6, "already_done": False,
             "est_calls": 8, "est_cost_cny": 0.6}],
            "excluded": [{"doc_id": 4, "title": "待入库课件", "error": "没有可总结的文本页"}]}
        with patch.object(dashboard, "api_kp_build_options", return_value=targets):
            bridge = dashboard._console_dashboard
            plan = bridge._courseware_plan([2, 3], False)
            self.assertEqual((plan["titles"], plan["calls"], plan["skipped"]), (["待整理的课件"], 8, 1))
            with self.assertRaisesRegex(ValueError, "重做课件知识点整理"):
                bridge._courseware_plan([2], False)
            with self.assertRaisesRegex(ValueError, "待入库课件.*没有可总结的文本页"):
                bridge._courseware_plan([4], True)

    def test_browser_origin(self):
        def request(host, origin):
            from email.message import Message
            headers = Message()
            headers["Host"], headers["Origin"] = host, origin
            headers["Content-Type"] = "application/json"
            return SimpleNamespace(client_address=("127.0.0.1", 42), headers=headers,
                                   server=SimpleNamespace(server_port=8758))
        self.assertTrue(study_console.browser_request(
            request("127.0.0.1:8758", "http://127.0.0.1:8758"), post=True))
        self.assertFalse(study_console.browser_request(
            request("127.0.0.1:8758", "https://example.org"), post=True))
        self.assertFalse(study_console.browser_request(
            request("example.org:8758", "http://example.org:8758"), post=True))
