"""Prepare and save missing reference answers before the chapter exam analysis."""

from . import config, db, prompt_settings, question_bank, question_exam_tags as tags

VERSION = "coach-exam-answers-v1"
TAG_VERSION = "coach-exam-tags-v1"
TAG_BATCH = 15


class Preparation:
    def __init__(self, chapter, *, integrated):
        self.chapter = chapter
        self.model = ((config.value_of("CONSOLE_SUBAGENT_MODEL") if integrated else "")
                      or config.value_of("CONSOLE_MODEL"))
        self.revision = prompt_settings.revision("coach_exam_answers", VERSION)
        self.tag_revision = prompt_settings.revision("coach_exam_tags", TAG_VERSION)
        self.offered = {}
        self.attempted = {}
        self.listed = {}
        self.untaggable = {}

    def _state(self, conn):
        items = question_bank.exam_items(conn, self.chapter)
        cached = tags.reference_answers(conn, [item["id"] for item in items])
        pending, unavailable, references = [], {}, {}
        for item in items:
            ident = item["id"]
            if tags.has_source_answer(item):
                continue
            if reference := tags.visible_reference(cached.get(ident), item):
                references[ident] = reference
            elif reason := tags._invalid(item):
                unavailable[ident] = reason
            else:
                signature, reason = self.attempted.get(ident, (None, ""))
                if signature == tags._signature(item):
                    unavailable[ident] = reason
                else:
                    pending.append(item)
        return items, pending, unavailable, references

    def batch(self, conn):
        items, pending, unavailable, references = self._state(conn)
        batch = pending[:tags.ANSWER_BATCH]
        self.offered = {item["id"]: tags._signature(item) for item in batch}
        return {"total": len(items), "remaining": len(pending), "ai_reference_count": len(references),
                "unavailable_count": len(unavailable), "items": [tags._material(item) for item in batch]}

    def save(self, conn, replies):
        if not isinstance(replies, list) or not 1 <= len(replies) <= tags.ANSWER_BATCH:
            raise ValueError(f"每批提交 1–{tags.ANSWER_BATCH} 道题的拟答。")
        accepted, rejected, attempted = [], [], {}
        with conn:
            # Lock across checking the current item and writing its reference result.
            conn.execute("BEGIN IMMEDIATE")
            _, pending, unavailable, references = self._state(conn)
            current = {item["id"]: item for item in pending if item["id"] in self.offered}
            changed = False
            for index, reply in enumerate(replies, 1):
                try:
                    ident = reply.get("id") if isinstance(reply, dict) else None
                    if not isinstance(ident, str) or ident not in self.offered:
                        raise ValueError("请使用最近一批待拟答原题的 id。")
                    if ident in accepted:
                        raise ValueError("本批中该题已处理。")
                    if ident in references or ident in unavailable:
                        accepted.append(ident)
                        continue
                    item = current.get(ident)
                    if item is None or tags._signature(item) != self.offered[ident]:
                        raise ValueError("题目已变化，请重新读取待拟答批次。")
                    if reply.get("solvable") is False:
                        reason = reply.get("reason")
                        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 200:
                            raise ValueError("无法作答时请给出具体缺失条件，最多 200 字。")
                        attempted[ident] = (self.offered[ident], reason.strip())
                    elif reply.get("solvable") is True:
                        confidence = tags._confidence(reply.get("confidence"))
                        answer = reply.get("answer")
                        if not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 700 or not confidence:
                            raise ValueError("拟答应为 1–700 字，置信度应大于 0 且不超过 1。")
                        changed |= tags.import_reference(conn, ident, item, {
                            "answer": answer, "confidence": confidence, "model": self.model,
                            "prompt_version": self.revision,
                        })
                    else:
                        raise ValueError("请提供布尔类型 solvable 标记。")
                    accepted.append(ident)
                except ValueError as exc:
                    rejected.append({"index": index, "reason": str(exc)})
            if changed:
                db.bump_data_revision(conn)
        self.attempted.update(attempted)
        return {"accepted": len(accepted), "rejected": rejected,
                "remaining": len(self._state(conn)[1])}

    def ready_items(self, conn):
        items, pending, unavailable, references = self._state(conn)
        if pending:
            raise ValueError(f"还有 {len(pending)} 道原题待拟答。请调用 coach_exam_answer_batch，逐批调用 coach_save_exam_answers。")
        return items, unavailable, references

    def _tag_state(self, conn, items):
        rows = tags._all_tags(conn, [item["id"] for item in items])
        pending, existing = {}, {}
        for item in items:
            ident = item["id"]
            row = rows.get(ident)
            if saved := tags.export_tag(row, item, self.chapter):
                existing[ident] = saved["tag"]
            elif not (row and (row["locked"] or row["source"] == "manual")) and not tags._invalid(item):
                if self.untaggable.get(ident, (None, ""))[0] != tags._signature(item):
                    pending[ident] = item
        return pending, existing

    def list_questions(self, conn, offset):
        items, unavailable, references = self.ready_items(conn)
        pending, existing = self._tag_state(conn, items)
        page = items[offset:offset + TAG_BATCH]
        self.listed.update({item["id"]: tags._signature(item) for item in page})
        return {"total": len(items), "next": offset + TAG_BATCH if offset + TAG_BATCH < len(items) else None,
                "tag_labels": sorted(set(existing.values())), "remaining_tags": len(pending),
                "items": [{**{field: item.get(field) for field in (
                    "id", "title", "type", "stem", "number", "options", "answer", "analysis", "coach_refs", "refs",
                    "coach_answer_refs", "answer_refs")},
                    "has_source_answer": tags.has_source_answer(item), "exam_reference_answer": references.get(item["id"]),
                    "exam_answer_unavailable": unavailable.get(item["id"]),
                    "exam_tag": existing.get(item["id"]), "needs_exam_tag": item["id"] in pending,
                    "exam_tag_unavailable": self.untaggable.get(item["id"], (None, ""))[1]} for item in page]}

    def save_tags(self, conn, replies):
        if not isinstance(replies, list) or not 1 <= len(replies) <= TAG_BATCH:
            raise ValueError(f"每批提交 1–{TAG_BATCH} 道题的考点标签。")
        accepted, rejected, untaggable = [], [], {}
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            items, _, _ = self.ready_items(conn)
            pending, existing = self._tag_state(conn, items)
            changed = False
            for index, reply in enumerate(replies, 1):
                try:
                    ident = reply.get("id") if isinstance(reply, dict) else None
                    if not isinstance(ident, str) or ident not in self.listed:
                        raise ValueError("请使用已读取的原题 id。")
                    if ident in accepted:
                        raise ValueError("本批中该题已处理。")
                    if ident in existing or (ident in self.untaggable and ident not in pending):
                        accepted.append(ident)
                        continue
                    item = pending.get(ident)
                    if item is None or tags._signature(item) != self.listed[ident]:
                        raise ValueError("题目已变化或无法自动标注，请重新读取题库。")
                    if reply.get("tag"):
                        tag = tags.validate(reply["tag"])
                        if tag == tags._chapter_title(item):
                            raise ValueError("考点标签须比章节名更具体。")
                        if not changed:
                            tags._init(conn)
                        changed |= tags._store(conn, item, tag, "done", model=self.model, version=self.tag_revision)
                        conn.execute("DELETE FROM question_exam_tag_diagnostic WHERE question_id=?", (ident,))
                    elif isinstance(reply.get("reason"), str) and 1 <= len(reply["reason"].strip()) <= 200:
                        untaggable[ident] = (self.listed[ident], reply["reason"].strip())
                    else:
                        raise ValueError("请填写考点标签，或在题意不足时给出具体原因。")
                    accepted.append(ident)
                except ValueError as exc:
                    rejected.append({"index": index, "reason": str(exc)})
            if changed:
                db.bump_data_revision(conn)
        self.untaggable.update(untaggable)
        return {"accepted": len(accepted), "rejected": rejected,
                "remaining": len(set(pending) - set(accepted))}

    def verify_tag_coverage(self, conn):
        items, _, _ = self.ready_items(conn)
        pending, _ = self._tag_state(conn, items)
        if pending:
            raise ValueError(f"还有 {len(pending)} 道原题待标注考点，请调用 coach_save_exam_tags 补齐。")
