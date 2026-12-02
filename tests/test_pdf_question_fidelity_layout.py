"""Regression cases for the source-backed question layout."""
import unittest

from core.pdf_question_layout import Chapter


def row(order, text="", kind="text", page=1, **kwargs):
    return {"id":f"P{page}-B{order:02}", "type":kind, "raw":text, "page":page,
            "bbox_pt":[50,30+order*20,400,49+order*20], "source_sha256":"x",
            "formulas":[], "captions":[], **kwargs}


class PdfQuestionFidelityLayoutTest(unittest.TestCase):
    def test_back_matter_ends_questions_without_losing_real_ref_text(self):
        rows = [row(1,"思考题","paragraph_title"),
                row(2,"1. 请解释模型的适用条件？","ref_text"),
                row(3,"参考文献","paragraph_title",page=2),
                row(4,"[1] 文献资料","ref_text",page=2),
                row(5,"附录二术语","paragraph_title",page=2),
                row(6,"一、问答题","paragraph_title",page=2),
                row(7,"1. 附录中带编号的普通内容",page=2),
                row(8,"索引条目","index",page=2)]
        chapter = Chapter(16)
        result = chapter.assemble(rows)
        self.assertFalse(chapter.flags)
        self.assertEqual([q["number"] for q in result], [1])
        self.assertEqual([p["source"]["page"] for p in result[0]["pieces"]], [1])

    def test_split_packed_and_repeated_choice_stem(self):
        second = "第二道题的题干明确问条件是哪一种"
        rows = [row(1,"【知识与能力测评】","header"), row(2,"一、单项选择题","paragraph_title"),
                row(3,"1. 第一道题如何选择？ A.甲 B.乙 C.丙 D.丁2."+second+" 2."+second),
                row(4,"A. 上 B. 下 C. 前 D. 后",page=2),
                row(5,"3. 下一道试题条件是什么？ A.甲 B.乙 C.丙 D.丁",page=2)]
        chapter = Chapter(12)
        result = chapter.assemble(rows)
        self.assertFalse(chapter.flags)
        self.assertEqual([q["number"] for q in result],[1,2,3])
        self.assertEqual(result[0]["options"]["D"][0]["text"],"丁")
        self.assertEqual(result[1]["pieces"][0]["text"],second)
        self.assertEqual(result[1]["options"]["A"][0]["source"]["page"],2)

    def test_compact_key_with_heading_and_separated_letters(self):
        rows = [row(1,"【知识与能力测评】","header"), row(2,"一、多项选择题","paragraph_title"),
                row(3,"1. 请选正确选项？ A.甲 B.乙 C.丙 D.丁"),
                row(4,"2. 请选另一项？ A. 上 B. 下 C. 前 D. 后"),
                row(5,"【参考答案】","header"), row(6,"一、多项选择题1. A,C 2. B")]
        result = Chapter(13).assemble(rows)
        self.assertEqual([q["answer"]["choice_answer"] for q in result],[["A","C"],["B"]])

    def test_table_letters_must_come_from_verified_regions(self):
        rows = [row(1,"【知识与能力测评】","header"), row(2,"一、单项选择题","paragraph_title"),
                row(3,"1. 请选正确选项？ A.甲 B.乙 C.丙 D.丁"),
                row(4,"2. 请选另一项？ A. 上 B. 下 C. 前 D. 后"),
                row(5,"【参考答案】","header"), row(6,"一、单项选择题","paragraph_title"),
                row(7,"| 1. B | 2. A |","table",asset={"sha256":"source"})]
        chapter = Chapter(12)
        before = chapter.assemble(rows)
        self.assertIsNone(before[0]["answer"])
        self.assertEqual(chapter.flags[0]["missing"],[1,2])
        chapter = Chapter(12)
        after = chapter.assemble(rows,table_keys={"P1-B07":{1:("C",),2:("D",)}})
        self.assertFalse(chapter.flags)
        self.assertEqual(before[0]["options"],after[0]["options"])
        self.assertEqual(after[0]["answer"]["choice_answer"],["C"])
        self.assertEqual(after[0]["answer"]["pieces"][1]["type"],"table_crop")

    def test_recovered_number_splits_formula_from_previous_answer(self):
        rows = [row(1,"思考题","paragraph_title"),row(2,"一、名词解释","paragraph_title"),
                row(3,"1. 概念甲"),row(4,"2. 概念乙"),row(5,"3. 概念丙"),
                row(6,"【参考答案】","paragraph_title"),row(7,"一、名词解释","paragraph_title"),
                row(8,"1. 定义甲"),row(9,"第二题原页公式","equation"),
                row(10,"3. 定义丙")]
        chapter = Chapter(13)
        before = chapter.assemble(rows)
        self.assertIsNone(before[1]["answer"])
        chapter = Chapter(13)
        after = chapter.assemble(rows,anchors={"P1-B09":{"section":"名词解释","number":2,"evidence":{"page":1}}})
        self.assertFalse(chapter.flags)
        self.assertEqual(len(after[0]["answer"]["pieces"]),1)
        self.assertEqual(after[1]["answer"]["number_evidence"]["page"],1)


if __name__ == "__main__":
    unittest.main()
