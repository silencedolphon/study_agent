
"""Reuse the dashboard's existing JSON routes for console capabilities."""
import json
from math import ceil
from pathlib import Path
import re
from threading import local
import unicodedata
from urllib.parse import urlparse

from core import console_capabilities as caps


LONG = {"ingest_books", "convert_office", "export_share", "import_share", "filter_terms"}
_INGEST_START = {"ingest_courseware", "ingest_pending", "retry_ingest"}
_CNY_FIELDS = ("est_cost_cny", "cost_cny_max", "estimated_cost_cny", "cost_cny")
_DOCUMENT_DELETE = {"remove_document", "clear_courseware_summary"}
_DELETE = _DOCUMENT_DELETE | {"delete_raw", "delete_notes", "delete_mistakes", "clear_bank", "delete_term"}
_DELETE_COMMAND = re.compile(r"^(?:(?:请|麻烦|帮我|为我|给我|现在|直接|立即)[，,\s]*)*"
                             r"(?:[把将][^。！!；;?？\n]{1,160}?)?(?:删除|删掉|移除|清除|清空|删去|删)")
_NO_DELETE = re.compile(r"不要|别删|不必|不用删|先不|禁止|取消|是否|能否|可否|要不要|如何|怎么|如果|假如|什么意思|吗[。！!\s]*$")


class _DashboardNamespace:
    def __init__(self, namespace):
        self.namespace = namespace

    def __getattr__(self, name):
        return self.namespace[name]


class DashboardConsole:
    def __init__(self, dashboard):
        self.d = _DashboardNamespace(dashboard)
        self._caller = local()

    @property
    def executing_direct(self):
        return bool(getattr(self._caller, "direct", False))

    @staticmethod
    def _delete_sentence(prompt):
        sentence = re.split(r"[。！!；;\n]", unicodedata.normalize("NFKC", prompt).strip(), maxsplit=1)[0]
        if not _DELETE_COMMAND.match(sentence) or _NO_DELETE.search(sentence) or re.search(r"[?？]", sentence):
            return ""
        return sentence

    def document_versions(self, prompt):
        if not isinstance(prompt, str) or not self._delete_sentence(prompt):
            return {}
        with self.d.closing(self.d._conn(readonly=True)) as conn:
            return {row["id"]: (row["title"], row["path"], row["content_hash"], row["updated_at"])
                    for row in conn.execute("SELECT id,title,path,content_hash,updated_at FROM documents")}

    def _authorize_deletion(self, name, body, turn):
        sentence = self._delete_sentence(turn["prompt"])
        if not sentence:
            raise ValueError("请在对话中明确下达删除指令，并写明要删除的当前对象。")

        def mentions(value):
            value = unicodedata.normalize("NFKC", value or "").strip()
            return bool(value) and re.search(r"(?<![\w.-])" + re.escape(value) + r"(?![A-Za-z0-9_.-])",
                                             sentence, re.I | re.ASCII)

        def numbered(prefix, ident):
            return re.search(prefix + r"\s*[：:#]?\s*" + str(ident) + r"(?!\d)", sentence, re.I)

        allowed = False
        if name in _DOCUMENT_DELETE:
            if name == "clear_courseware_summary" and not re.search(r"知识点|导图|整理产物", sentence):
                raise ValueError("请明确指定要清除知识点或导图产物。")
            versions = self.document_versions(turn["prompt"])
            expected = turn.get("document_versions", {})
            for ident in body["doc_ids"]:
                version = versions.get(ident)
                if not version or version != expected.get(ident):
                    raise ValueError("目标资料在本轮内已更新或不存在，请重新核对当前版本。")
                title, path, *_ = version
                if path.startswith("讲义/") and re.search(r"旧稿|旧讲义|旧版|旧版本|重做|重新|覆盖", sentence):
                    raise ValueError("讲义生成会覆盖同一记录。请明确是否移除当前讲义。")
                if not (mentions(title) or mentions(path) or numbered(r"(?:资料编号|文档编号|doc)", ident)):
                    raise ValueError("删除指令里须列出每个目标的完整资料标题或资料编号。")
                if not numbered(r"(?:资料编号|文档编号|doc)", ident) and sum(
                        other[0] == title for other in versions.values()) > 1 and not mentions(path):
                    raise ValueError("有多份同名资料，请写明资料编号或完整路径。")
            return
        if name == "delete_raw":
            root = Path(self.d.config.RAW_DIR)
            allowed = bool(re.search(r"原文件|原件|本机文件", sentence)) and all(
                mentions(path.replace("\\", "/")) or (mentions(Path(path).name) and
                sum(p.is_file() for p in root.rglob("*") if p.name.casefold() == Path(path).name.casefold()) == 1)
                for path in body["paths"])
        elif name == "delete_notes":
            allowed = all(mentions(file) for file in body["files"])
        elif name == "delete_mistakes":
            allowed = all(numbered(r"(?:错题编号|错题ID)", ident) for ident in body["ids"])
        elif name == "clear_bank":
            whole_bank = not re.search(r"章节|本章|第.{0,7}章|本节|第.{0,7}题", sentence)
            allowed = whole_bank and (bool(re.search(r"(?:题库|全部|所有|本学科|当前学科).*考点|考点数据", sentence))
                if body["scope"] == "exam_tags" else bool(re.search(r"摘题数据|题库数据|全部题目|所有题目", sentence)))
        if not allowed:
            raise ValueError("请在对话中写明每个删除对象或要清除的数据范围。")

    def execute_now(self, name, cap, body, subject, turn):
        self._caller.direct = True
        try:
            if name == "import_path":
                src = body["src"].strip().strip('"').strip("'")
                prompt = turn["prompt"].replace("\\", "/").replace("“", '"').replace("”", '"')
                literal = src.replace("\\", "/")
                if (not re.search(r"导入|上传|添加|入库|拷入|复制到", prompt)
                        or re.search(r"(?:不要|别|不用|暂不)\s*(?:导入|上传|添加|入库)", prompt)
                        or not re.match(r"^[A-Za-z]:[/\\]", src) or not re.search(
                        re.escape(literal) + r'(?=\s*(?:$|["\'，。；、,;\n]))', prompt, re.I)):
                    raise ValueError("请在本轮指令中写明本机文件或文件夹的完整绝对路径；路径带空格可加引号。")
                self.d.study_coach.folder_path(body["sub"])
                body["src"] = src
            if name in _DELETE:
                with self.d._lock:
                    self.same_subject(subject)
                    self._authorize_deletion(name, body, turn)
                    prepared, summary = self.prepare(name, cap, body, subject)
                    return self.execute(name, prepared, subject), summary
            prepared, summary = self.prepare(name, cap, body, subject)
            return self.execute(name, prepared, subject), summary
        finally:
            self._caller.direct = False

    def same_subject(self, subject):
        if not isinstance(subject, str) or subject != self.d.subjects_mod.current():
            raise ValueError("当前学科已变化，请先切回原学科。")

    def _dispatch(self, method, path, body):
        # Bind a response collector to the existing routes without opening a second
        # browser session or forwarding model-controlled HTTP paths.
        handler = object.__new__(self.d.Handler)
        handler.path = path
        handler._json = lambda obj, code=200: setattr(handler, "_response", (code, obj))
        if method == "GET":
            handler._dashboard_get()
        else:
            handler._dispatch_post(urlparse(path), body)
        status, result = handler._response
        if isinstance(result, dict):
            error = result.get("error")
            if status >= 400 or error or result.get("ok") is False or result.get("started") is False:
                raise ValueError(str(error or result.get("reason") or result.get("message") or "看板未能完成该操作。"))
        return result

    def invoke(self, method, path, body, subject):
        with self.d._lock:
            self.same_subject(subject)
            if method == "GET" and path.startswith("/api/question-bank"):
                path += ("&" if "?" in path else "?") + caps.qroute("", {"subject": subject})[1:]
            if method == "GET" and path.split("?", 1)[0] == "/api/timetable":
                path += ("&" if "?" in path else "?") + "paged=1"
            result = self._dispatch(method, path, body)
            if path.startswith("/api/ingest/batch/progress") and result.get("batch_id"):
                self._check_ingest_batch(result)
            return result

    def _check_ingest_batch(self, batch):
        if Path(batch.get("db_path") or "").resolve() != Path(self.d.config.DB_PATH).resolve():
            raise ValueError("这个批次不属于当前学科。")

    def _safe_paths(self, paths, books):
        root = Path(self.d.config.RAW_DIR).resolve()
        checked = {}
        for rel in paths:
            candidate = Path(rel)
            if not candidate.parts or candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
                raise ValueError("请选择资料页列出的相对路径。")
            path = (root / candidate).resolve()
            if not path.is_relative_to(root) or not path.is_file() or self.d.extract.detect_kind(path) == "unknown":
                raise ValueError("当前学科没有可处理的资料：" + rel)
            parts = path.relative_to(root).parts
            is_book = len(parts) > 1 and self.d.study_coach.source_category(
                path.relative_to(root).as_posix()) in {"教材", "考试资料", *self.d.study_coach.EXAM_FOLDERS}
            if is_book != books:
                raise ValueError("教材和考试资料须按章节入库。请选择对应资料类型。")
            normalized = self.d.extract.legacy_dest(path) if self.d.extract.detect_kind(path) == "legacy" else path
            rel = path.relative_to(root).as_posix()
            if normalized not in checked or path == normalized:
                checked[normalized] = rel
        return list(checked.values())

    def _share_file(self, name):
        root = (Path(self.d.config.ROOT) / self.d.share_mod.SHARE_DIRNAME).resolve()
        candidate = Path(name)
        if candidate.name != name or candidate.drive or candidate.suffix.lower() != ".zip":
            raise ValueError("请从本机分享包清单选择一个 ZIP 文件名。")
        path = (root / name).resolve()
        if path.parent != root or not path.is_file():
            raise ValueError("无法找到所选分享包。")
        return path

    def _courseware_plan(self, doc_ids, force):
        listing = self._dispatch("GET", "/api/kp-build/options", {})
        targets = {row["doc_id"]: row for row in listing["documents"] if row.get("n_leaf_pages")}
        excluded = {row["doc_id"]: row for row in listing.get("excluded", [])}
        for doc_id in doc_ids:
            if doc_id in targets:
                continue
            row = excluded.get(doc_id, {})
            detail = row.get("error") or "请确认目标为已入库且有文本内容的课件。"
            raise ValueError(f"{row.get('title') or '资料 ' + str(doc_id)} 无法整理。{detail}")
        selected = [targets[doc_id] for doc_id in doc_ids]
        runnable = [row for row in selected if force or not row["already_done"]]
        if not runnable:
            raise ValueError("所选课件均已整理完成。如需重新生成，请使用「重做课件知识点整理」。")
        costs = [row.get("est_cost_cny") or 0 for row in runnable]
        return {
            "titles": [str(row.get("title") or row["doc_id"]) for row in runnable],
            "calls": sum(row.get("est_calls") or 0 for row in runnable),
            "est_cost_cny": round(sum(costs), 6),
            "per_doc_cap": max(0.8, ceil(max(costs) * 100) / 100),
            "skipped": len(selected) - len(runnable),
        }

    def _prepare_knowledge_link(self, body):
        query = {key: body[key] for key in ("doc_id", "kp_id")}
        data = self._dispatch("GET", caps.qroute("/api/knowledge-links", query), {})
        via = body.get("via_kp_id")
        target = next((point for point in data.get("bridges" if via else "direct", [])
                       if point.get("doc_id") == body["target_doc_id"] and point.get("kp_id") == body["target_kp_id"]), None)
        if not target:
            raise ValueError("未找到所选关联候选，请先查询知识点的关联。")
        source = target.get("bridge") if via else data["source"]
        if not source or (via and source.get("kp_id") != via):
            raise ValueError("中间知识点已变化，请重新查询关联。")
        settings = data["analysis"]
        body.update(source_version=source["version"], target_version=target["version"],
                    settings_signature=settings["signature"])
        return f"知识点：{source['name']} → {target['name']}。"

    def prepare(self, name, cap, body, subject):
        with self.d._lock:
            self.same_subject(subject)
            note = self._prepare(name, cap, body, subject)
            return body, note

    def _prepare(self, name, cap, body, subject):
        # Confirmation text includes exact parameters and, where available, the same
        # estimate or revision the original page provides to human callers.
        public = body.copy()
        body.update(subject=subject, expected_subject=subject, confirmed=True, confirm=True)
        detail = []
        if cap.prepare == "ingest_pending":
            listing = self._dispatch("GET", "/api/raw", {})
            body["paths"] = [entry["rel"] for entry in listing["files"] if entry["supported"]
                             and entry["state"] in ("new", "changed")
                             and self.d.study_coach.source_category(entry["rel"])
                             not in {"教材", "考试资料", *self.d.study_coach.EXAM_FOLDERS}]
            if not body["paths"]:
                raise ValueError("当前学科没有待入库的课件或普通资料。")
        if cap.prepare in ("ingest", "ingest_pending", "estimate_ingest", "books"):
            body["paths"] = self._safe_paths(body["paths"], cap.prepare == "books")
        if cap.prepare in ("ingest", "ingest_pending"):
            estimate = self._dispatch("POST", "/api/ingest/batch/plan", body)
            body["auto_kp"] = bool(estimate.get("auto_kp"))
            self._estimate(detail, estimate)
            if body["auto_kp"]:
                detail.append("入库后会按当前设置自动整理课件知识点，费用另计。")
        if cap.prepare == "courseware":
            force = name == "redo_courseware"
            plan = self._courseware_plan(body["doc_ids"], force)
            body.update(force=force, skip_done=not force, max_cost=plan["per_doc_cap"],
                        _approved_cost=plan["est_cost_cny"])
            self._estimate(detail, plan)
            detail.append("目标：" + "、".join(plan["titles"]))
            if plan["skipped"]:
                detail.append("跳过 %d 份已完成的课件。" % plan["skipped"])
        if cap.prepare in ("preview", "textbook"):
            root = "/api/preview/estimate" if cap.prepare == "preview" else "/api/textbook-kp/estimate"
            query = {**public, "force": int(public.get("force", False))}
            estimate = self._dispatch("GET", caps.qroute(root, query), {})
            self._estimate(detail, estimate)
            if data := estimate.get("title") or estimate.get("chapter_title"):
                detail.append("章节：" + str(data))
            if cap.prepare == "preview":
                parallel = estimate.get("textbook_kp") or {}
                body.update(auto_textbook_kp=bool(estimate.get("auto_textbook_kp")),
                            book_signature=parallel.get("signature", ""),
                            book_max_calls=parallel.get("calls", 0),
                            book_max_output_tokens=parallel.get("estimated_output_cap", 0),
                            book_terms_enabled=bool(parallel.get("terms_enabled")))
                if body["auto_textbook_kp"]:
                    detail.append("将并行整理教材知识点，预计另调用 %s 次。" % (parallel.get("calls") or 0))
            else:
                body.update(signature=estimate.get("signature", ""), max_calls=estimate.get("calls", 0),
                            max_output_tokens=estimate.get("estimated_output_cap", 0),
                            terms_enabled=bool(estimate.get("terms_enabled")))
        if cap.prepare == "tags":
            self._estimate(detail, self._dispatch("POST", "/api/question-bank/tags/estimate", body))
        if cap.prepare == "batch_textbook":
            plan = self._dispatch("POST", "/api/textbook-batch/plan", public)
            if not plan.get("token"):
                raise ValueError("教材批量计划未准备好。")
            calls = 0
            for row in plan.get("items", []):
                estimate = row.get("estimate") or {}
                calls += (0 if estimate.get("skip_would_happen") else int(estimate.get("calls") or 0))
                calls += int((estimate.get("textbook_kp") or {}).get("calls") or 0)
            detail.append("按章顺序处理，预计外接模型调用 %s 次。" % calls)
            body["token"] = plan["token"]
        if cap.prepare == "clear":
            preview = self._dispatch("POST", cap.route, {**body, "dry_run": True})
            body["expected"] = preview["counts"]
            detail.append("当前计数：" + json.dumps(body["expected"], ensure_ascii=False))
        if cap.prepare in ("remove", "select_documents"):
            if cap.prepare == "remove":
                body["delete_file"] = False
            before = self._dispatch("GET", "/api/docs", {}).get("documents", [])
            names = {row["id"]: row.get("title") or row.get("rel") for row in before}
            if not set(body["doc_ids"]) <= set(names):
                raise ValueError("某些资料已经不在当前学科。")
            detail.append("目标：" + "、".join(str(names[ident]) for ident in body["doc_ids"]))
        if cap.prepare == "dry_run":
            self._dispatch("POST", cap.route, {**body, "dry_run": True})
        if cap.prepare == "delete_raw":
            result = self._dispatch("POST", cap.route, {**body, "dry_run": True})
            body["signatures"] = result["signatures"]
            detail.append("其中 %s 份有入库索引。" % result["indexed"])
        if cap.prepare == "edit_note":
            result = self._dispatch("GET", caps.qroute("/api/note", {"name": body["file"]}), {})
            note = result["note"]
            body.update(file=note["file"], mtime=note["mtime"])
            detail.append("笔记：" + note["title"])
        if cap.prepare == "knowledge_link":
            detail.append(self._prepare_knowledge_link(body))
        if cap.prepare == "export":
            estimate = self._dispatch("POST", "/api/share/estimate", body)
            detail.append("资料：" + str(estimate.get("title") or body["doc_id"]))
        if cap.prepare == "import":
            path = self._share_file(body.pop("name"))
            body.update(zip=str(path), on_conflict="skip")
        if cap.prepare == "notes":
            notes = self._dispatch("GET", "/api/notes", {}).get("notes", [])
            if not set(body["files"]) <= {n.get("file") for n in notes}:
                raise ValueError("请选择当前学科笔记列表中的文件名称。")
            self._dispatch("POST", "/api/notes/delete", {**body, "dry_run": True})
        if name == "save_note":
            if not self._dispatch("GET", caps.qroute("/api/doc", {"id": body["doc_id"]}), {}):
                raise ValueError("未找到对应课件。")
            body["answer"] = body.pop("body")
        if name == "edit_exam_tag":
            body["locked"] = True
        if name in ("add_term", "edit_term", "delete_term"):
            body.update(target="courseware", action={"add_term": "add", "edit_term": "update",
                        "delete_term": "delete"}[name])
        if name == "learning_preferences":
            keys = {"auto_summarize_courseware": "INGEST_AUTO_KP", "auto_summarize_textbook": "PREVIEW_AUTO_TEXTBOOK_KP"}
            body.clear()
            body["values"] = {keys[k]: int(v) for k, v in public.items()}
        if "doc_id" in public and cap.prepare not in ("preview", "textbook", "export", "batch_textbook", "knowledge_link"):
            document = self._dispatch("GET", caps.qroute("/api/doc", {"id": public["doc_id"]}), {})
            if title := (document.get("document") or {}).get("title"):
                detail.append("资料：" + title)
        fields = {"doc_id": "资料编号", "doc_ids": "资料编号", "book_id": "教材编号", "chapter": "章节",
                  "id": "条目编号", "job_id": "任务编号", "plan_id": "计划编号", "round": "轮次",
                  "name": "名称", "slug": "学科", "state": "状态", "scope": "范围",
                  "title": "标题", "paths": "文件", "files": "笔记", "ids": "条目编号", "chapters": "章节",
                  "mode": "任务", "tag": "考点", "threshold": "阈值", "body": "笔记正文",
                  "rel": "原文件", "new_name": "新文件名", "file": "笔记文件", "force": "重新生成",
                  "batch_id": "批次", "kp_id": "知识点编号", "target_doc_id": "目标资料编号",
                  "target_kp_id": "目标知识点编号", "via_kp_id": "中间知识点编号",
                  "point_id": "知识点编号", "remembered": "记住了", "grade": "评分",
                  "term": "名词", "expected_term": "原名词", "index": "名词序号", "en": "英文", "definition": "释义",
                  "auto_summarize_courseware": "入库后整理课件知识点", "auto_summarize_textbook": "预习时整理教材知识点"}
        for k, v in public.items():
            label = fields.get(k, k)
            if k == "scope":
                v = {"questions": "所有摘题与关联考点", "exam_tags": "所有考点"}[v]
            if k == "mode":
                v = {"preview": "教材预习", "textbook": "教材知识点整理"}[v]
            if isinstance(v, list):
                v = "、".join(str(s) for s in v)
            if isinstance(v, bool):
                v = "开启" if v else "关闭"
            detail.append(label + " " + str(v))
        return caps.redact("\n".join([cap.effect, *detail]))

    @staticmethod
    def _estimate(detail, estimate):
        if estimate.get("calls") is not None:
            detail.append("预计模型调用 %s 次。" % estimate["calls"])
        for field in _CNY_FIELDS:
            if type(estimate.get(field)) in (int, float):
                detail.append("预计费用上界 ¥%.4f。" % estimate[field])
                break

    def execute(self, name, body, subject):
        cap = caps.WRITE[name]
        with self.d._lock:
            self.same_subject(subject)
            if cap.prepare in ("ingest", "ingest_pending", "estimate_ingest", "books"):
                self._safe_paths(body["paths"], cap.prepare == "books")
            if name in ("retry_ingest", "cancel_ingest"):
                batch = self.d.pool_mod.snapshot(body.get("batch_id"))
                if batch["batch_id"]:
                    self._check_ingest_batch(batch)
            if name in _INGEST_START and (busy := self.d._subject_running()):
                raise ValueError("正在处理" + busy + "，请等它结束。")
            if cap.prepare == "import":
                self._share_file(Path(body["zip"]).name)
            if cap.prepare == "courseware":
                plan = self._courseware_plan(body["doc_ids"], body["force"])
                if plan["est_cost_cny"] > body["_approved_cost"] or plan["per_doc_cap"] > body["max_cost"]:
                    raise ValueError("课件的整理费用估算有变化，请重新下达指令后确认。")
                body = {key: value for key, value in body.items() if key != "_approved_cost"}
            if name in LONG:
                if busy := self.d._subject_running():
                    raise ValueError("正在处理" + busy + "，请稍后重试。")
                self.d.study_console.console.background = cap.title
            elif name != "analyze_knowledge_link":
                return self._dispatch("POST", cap.route, body)
            # The analysis endpoint pins the subject and reserves its own slot under the lock.
        try:
            return self._dispatch("POST", cap.route, body)
        finally:
            if name in LONG:
                with self.d._lock:
                    self.d.study_console.console.background = ""

    def tasks(self, subject):
        with self.d._lock:
            self.same_subject(subject)
            d = self.d
            states = (
                ("资料入库", d.api_ingest_progress()),
                ("批量入库", d.pool_mod.snapshot()),
                ("课件知识点", d.api_kp_build_progress()),
                ("批量课件知识点", d.api_kp_build_batch_progress()),
                ("教材预习", d.api_preview_progress()),
                ("教材知识点", d.textbook_kp_mod.progress()),
                ("教材章节批量", d.textbook_batch_mod.snapshot()),
                ("摘取题目", d.question_bank.progress(subject)),
                ("分享包处理", d.api_share_progress()),
            )
            out = []
            for title, state in states:
                if not (state.get("active") or state.get("running")
                        or (state.get("started") and not state.get("finished"))):
                    continue
                text = next((state[k] for k in ("stage", "message", "label", "phase", "status")
                             if isinstance(state.get(k), str) and state[k]), "进行中")
                if type(state.get("percent")) in (int, float):
                    text += " · %d%%" % state["percent"]
                out.append({"title": title, "detail": caps.redact(text)})
            if not out and (busy := d._subject_running()):
                out.append({"title": busy, "detail": "进行中"})
            catalog = caps.CATALOG
            if d.study_coach.enabled():
                catalog = [catalog[0], {"title":"资料入库", "items":["上传或按本机路径导入", "旧版 Office 转换",
                           "课件单份与批量入库", "教材和考试资料按章入库", "预估、进度、取消和失败重试"]},
                           {"title":"对话派发", "items":["教材按章入库", "课件精讲", "重点名词",
                           "原题与答案", "考点聚焦", "章节自测"]},
                           {"title":"管理", "items":["资料和笔记", "分享包", "复习记录", "学科与设置"]}]
            return {"tasks": out, "catalog": catalog}
