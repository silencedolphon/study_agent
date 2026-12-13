"""Regenerate the original, offline sample with the normal share exporter.

Requires the app dependencies, its local embedding model and ReportLab (build only).
Usage: python tools/build_example.py --model PATH
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
BOOK = "教材/示例教材 · 等差数列.pdf"
SLIDES = "课件/第1章 等差数列 · 示例课件.pdf"
EXERCISES = "考试资料/示例习题 · 等差数列.pdf"
CHAPTER = "第1章 等差数列"
# (type, exam tag, question, choices, reference answer)
QUESTIONS = [
    ("choice", "等差数列判定", "下列哪组数按所给顺序构成等差数列？",
     ["A. 2，4，8，16", "B. 9，6，3，0", "C. 1，4，9，16", "D. 1，2，4，7"],
     "B。相邻两项的差依次为 -3、-3、-3，始终相同。A 的差是 2、4、8；C 是 3、5、7；D 是 1、2、3。"),
    ("choice", "通项与项数", "第 1 排有 12 个座位，以后每排增加 3 个。第 8 排有多少个座位？",
     ["A. 21 个", "B. 33 个", "C. 36 个", "D. 45 个"],
     "B。从第 1 排到第 8 排只增加 7 次，12 + 7 × 3 = 33（个）。36 个是第 9 排的数量。"),
    ("blank", "公差反求", "某等差数列第 3 项为 8，第 7 项为 20，公差为 ____。", [],
     "3。两项之间有 7 - 3 = 4 个间隔，公差为 (20 - 8) ÷ 4 = 3。"),
    ("blank", "前项和计算", "等差数列 2，5，8，… 的前 6 项之和为 ____。", [],
     "57。第 6 项为 2 + 5 × 3 = 17。前 6 项的和为 6 × (2 + 17) ÷ 2 = 57。"),
    ("definition", "等差数列判定", "解释等差数列，并说明常数列是否符合定义。", [],
     "从第 2 项起，每一项与前一项的差都等于同一个常数的数列叫等差数列。常数列满足定义，公差为 0。"),
    ("definition", "公差反求", "解释公差。对数列 10，7，4，1，指出公差并解释符号。", [],
     "公差是等差数列中后一项减去前一项所得的固定差。这里 7 - 10 = -3，负号说明每一步都减少 3。"),
    ("short", "通项与项数", "首项为 5，公差为 2。为什么不能用 5 + 10 × 2 求第 10 项？", [],
     "第 1 项就是 5，此时还没有增加。从第 1 项到第 10 项共跨过 9 个间隔，所以结果是 5 + 9 × 2 = 23。原式算的是第 11 项。"),
    ("short", "前项和计算", "把前 5 项首尾配对时中间一项落单，求和公式还成立吗？说明理由。", [],
     "成立。把同一列数正序、倒序各写一遍，每一列的和都相等。中间一项与自身相加，也等于首项加末项。把 5 列的总和除以 2 即可。"),
    ("written", "等差数列判定", "有人说，只要前三项是 2，5，8，整列就一定是等差数列。请评价并给出反例，再说明何种条件足以得出结论。", [],
     "前三项只能说明前两个差相等。反例为 2，5，8，12，最后一个差是 4。要证明整列等差，需要说明每一个相邻差都相同，例如明确给出从第 2 项起每项都比前一项多 3 的规则。"),
    ("written", "前项和计算", "用两种写法解释为什么等差数列前 n 项的平均值等于首末两项的平均值。", [],
     "按对称位置配对，每对的平均值都等于首末两项的平均值；项数为奇数时，中间项也等于这个值。也可用求和公式：先把首末和乘以项数再除以 2，最后除以项数，就得到首末和的一半。"),
    ("calculation", "前项和计算", "小讲堂共 8 排，第 1 排 12 座，每排比前一排多 3 座。求最后一排座位数及总容量。", [],
     "末排有 12 + (8 - 1) × 3 = 33 座。每对首尾排共 45 座，共 4 对，故总容量为 4 × 45 = 180 座。"),
    ("calculation", "公差反求", "某等差数列第 4 项是 17，第 9 项是 37。求公差、首项及第 15 项。", [],
     "公差为 (37 - 17) ÷ (9 - 4) = 4。由第 4 项退回 3 步得首项 17 - 3 × 4 = 5。第 15 项为 5 + 14 × 4 = 61。"),
]
LESSONS = [
    ("识别规律", "每一排都多 3 个座位",
     "小讲堂的前四排分别有 12、15、18、21 个座位。相邻两排的差是 3、3、3。若规定后面的每排都比前排多 3 个座位，这个规律就能一直用下去。",
     "等差数列（arithmetic sequence）中，从第 2 项起，每项减去前一项的差都是同一个常数。这个常数叫公差（common difference），记作 d。",
     "差必须固定。数列 9，6，3，0 的公差是 -3；数列 4，4，4 的公差是 0。只看是否递增，不能判断是不是等差数列。",
     "d = 15 - 12 = 18 - 15 = 3"),
    ("求第几项", "第 8 排要加几次？",
     "把第 1 排看成出发点。向后走一排，座位数增加 3；从第 1 排走到第 8 排，只走了 7 步。第 8 排的座位数是 12 + 7 × 3 = 33。",
     "首项（first term）是第 1 项。通项公式（general term formula）用项数直接表示相应的项。首项加上 (n - 1) 个公差，就是第 n 项。",
     "已知第 m 项和第 n 项时，它们相差 (n - m) 个公差。例如第 3 项为 8，第 7 项为 20，公差是 (20 - 8) ÷ (7 - 3) = 3，不能直接除以 7。",
     "第 n 项 = 首项 + (n - 1) × 公差"),
    ("合计总数", "8 排一共能坐多少人？",
     "前 n 项和（sum of the first n terms）是从首项到第 n 项的总和。把 8 排的座位数正写一行，再倒写一行，每列都得到 45。",
     "向后移动一列，正序增加一个公差，倒序恰好减少一个公差，所以每列的和不变。8 列合计 360，这是两份座位数，实际有 180 座。",
     "奇数项也适用。例如 2，5，8，11，14 的首末和是 16，中间项 8 与自身相加也是 16。总和为 5 × 16 ÷ 2 = 40。",
     "前 n 项和 = n × (首项 + 末项) ÷ 2"),
]
TERMS = [
    (1, "等差数列", "arithmetic sequence", "从第 2 项起，每项减去前一项都得到同一个常数的数列。判定时要检查所有相邻差。"),
    (1, "公差", "common difference", r"相邻两项中后一项减前一项的固定差，记作 $d$。例如 $9,6,3,0$ 中 $d=-3$。"),
    (2, "首项", "first term", r"排在第一个位置的数，记作 $a_1$。代入通项时，$n=1$ 对应零次增加。"),
    (2, "通项公式", "general term formula", r"把项数和对应的项直接联系起来的公式。等差数列的通项为 $a_n=a_1+(n-1)d$。"),
    (3, "前 n 项和", "sum of the first n terms", r"从首项到第 $n$ 项的总和，记作 $S_n$。注意 $a_n$ 是最后一项，$S_n$ 是所有这些项的和。"),
]


INK, GREEN, LIGHT, BLUE, PAPER = "#182F2B", "#226853", "#DDEDE5", "#335988", "#FAFAF5"
FONT = "STSong-Light"


def text(c, x, y, value, size=15, color=INK, max_width=0):
    c.setFont(FONT, size)
    c.setFillColor(color)
    line = ""
    for ch in value:
        if max_width and pdfmetrics.stringWidth(line + ch, FONT, size) > max_width and ch not in "、。，；）？":
            c.drawString(x, y, line)
            line = ""
            y -= size * 1.68
        line += ch
    c.drawString(x, y, line)
    return y - size * 1.68


def sheet(c, n, title, banner, wide=False):
    w, h = c._pagesize
    c.setFillColor(PAPER)
    c.rect(0, 0, w, h, stroke=0, fill=1)
    c.setFillColor(GREEN)
    c.rect(0, h-9, w, 9, fill=1, stroke=0)
    text(c, 44, h-46, banner + "    /    " + CHAPTER, 14, GREEN)
    text(c, 44, h-99, title, 32 if wide else 25)
    c.setStrokeColor("#C6DCD3")
    c.line(44, 52, w-44, 52)
    text(c, 44, 28, "学习看板     /     示例课程", 12, GREEN)
    text(c, w-68, 28, f"{n:02d}", 13, GREEN)


def documents(raw):
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    for file in (BOOK, SLIDES, EXERCISES):
        (raw / file).parent.mkdir(parents=True, exist_ok=True)
    book = Canvas(str(raw/BOOK), pagesize=(600, 800), invariant=1)
    book.setTitle("示例教材 · 等差数列")
    book.setAuthor("Study Agent")
    slides = Canvas(str(raw/SLIDES), pagesize=(800, 450), invariant=1)
    slides.setTitle("示例课件 · 等差数列")
    slides.setAuthor("Study Agent")
    for n, (part, title, intro, why, example, formula) in enumerate(LESSONS, 1):
        sheet(book, n, title, "示例教材")
        text(book, 44, 635, intro, 16, max_width=490)
        text(book, 44, 516, f"0{n}     {part}", 19, GREEN)
        text(book, 44, 476, why, 16, max_width=490)
        book.setFillColor(LIGHT)
        book.roundRect(44, 286, 512, 78, 10, fill=1, stroke=0)
        text(book, 65, 318, formula, 21, GREEN)
        text(book, 44, 228, "换个例子检验", 18, BLUE)
        text(book, 44, 189, example, 15, max_width=490)
        book.showPage()
        sheet(slides, n, title, "示例课件", True)
        for i in range(8):
            x = 48 + i*90
            y = 204
            slides.setFillColor(GREEN if (n==1 and i<3 or n==2 and i in (0,7) or n==3 and i in (0,7)) else LIGHT)
            slides.roundRect(x, y, 70, 67, 10, fill=1, stroke=0)
            text(slides, x+22, y+24, str(12+3*i), 24, "#ffffff" if i==0 or (i<3 if n==1 else i==7) else INK)
            text(slides, x+14, y-24, f"第 {i+1} 排", 14, GREEN)
            if n==3:
                text(slides, x+22, y+85, str(33-3*i), 23, BLUE)
        if n==1:
            text(slides, 48, 300, "从左到右，后一项减前一项，差是否一样？", 18, BLUE)
        if n==2:
            text(slides, 48, 300, "起点是第 1 排。从第 1 排到第 8 排，一共跨过 7 个间隔。", 18, BLUE)
        text(slides, 48, 113, ["公差 d = 3", "12 + 7 × 3 = 33（座）", "每列都是 45。两份总和是 8 × 45，实际有 180 座。"][n-1], 24, GREEN)
        slides.showPage()
    book.save()
    slides.save()
    workbook = Canvas(str(raw/EXERCISES), pagesize=(600, 800), invariant=1)
    workbook.setTitle("示例习题 · 等差数列")
    workbook.setAuthor("Study Agent")
    for page in range(4):
        answers = page >= 2
        sheet(workbook, page+1, ("参考答案" if answers else "分组练习") + ("    01 – 06" if page%2==0 else "    07 – 12"), "示例习题")
        y = 647
        for i in range((page%2)*6, (page%2+1)*6):
            kind, tag, stem, options, answer = QUESTIONS[i]
            text(workbook, 44, y, f"{i+1:02d}", 16, GREEN)
            y = text(workbook, 82, y, answer if answers else stem, 14, max_width=460)
            if options and not answers:
                for k, option in enumerate(options):
                    text(workbook, 82+225*(k%2), y-21*(k//2), option, 13, BLUE)
                y -= 48
            y -= 21
        if y < 38:
            raise ValueError(f"Example page {page+1} overflows")
        workbook.showPage()
    workbook.save()


EXPLANATIONS = [
    r"""**先算三次差。** 从 12 到 15 多了 3，接下来也是每排多 3。这个固定增量就是公差。

$$d=a_{n+1}-a_n=3$$

**为什么要看差？** 只看递增容易误判。例如 $2,4,8,16$ 也一直增加，但增加的量分别是 2、4、8，无法用同一步长走完全程。

教材 PDF 第 1 页还给出了公差为负数和零的例子。带着这个定义看课件第 2 页，试着数一数到第 8 排要走几步。""",
    r"""**先画起点，再数间隔。** 站在第 1 排时已经有 12 个座位。到第 2 排只走了一步，到第 8 排就走了 7 步。

$$a_n=a_1+(n-1)d \qquad a_8=12+7\times3=33$$

**为什么要减一？** 把 $n=1$ 代回公式，应该正好得到首项。如果用了 $nd$，出发时就会平白多加一次公差。

教材 PDF 第 2 页把同样的方法用在两项之间。由第 3 项走到第 7 项跨了四个间隔，故 $d=(a_7-a_3)/4$。再看课件第 3 页，想一想怎样合计所有座位。""",
    r"""**把同一列数倒过来再写一次。** 蓝色数字从 33 逐步减少，绿色一行从 12 逐步增加。一个减 3，另一个加 3，每列相加始终是 45。

$$2S_n=n(a_1+a_n) \qquad S_8=\frac{8(12+33)}{2}=180$$

**为什么除以二？** 目前的 360 座数了两个完全相同的讲堂。只取一份就得到 180 座。

**奇数项也成立吗？** 中间项正好和自己配对，仍然有两份。教材 PDF 第 3 页给出了五项的例子。需要复核末排的 33 座时，回看课件第 2 页。""",
]
MEMORY = r"""| 要解决的问题 | 记忆线索 | 回看 |
|---|---|---|
| 能否用等差公式 | 逐个验差，负数和零也行 | 课件第 1 页 |
| 第 $n$ 项是多少 | $a_n=a_1+(n-1)d$，从首项只走 $n-1$ 步 | 课件第 2 页 |
| 前 $n$ 项合计 | $S_n=n(a_1+a_n)/2$，倒序相加再减半 | 课件第 3 页 |

**合上讲义试一试。** 讲堂再增一排，多出多少座位？新一排有 $33+3=36$ 座，总数变为 $180+36=216$ 座。"""
FOCUS = r"""**本章 12 道示例题中，4 道考前项和。** 先分清题目问的是最后一排，还是所有排的总和。这里的次数只统计示例习题。

| 考法 | 题号 | 下笔前先问 |
|---|---|---|
| 前项和计算 | 4、8、10、11 | 倒序相加后，有几份总和？ |
| 等差数列判定 | 1、5、9 | 每一个相邻差都验证过吗？ |
| 公差反求 | 3、6、12 | 两项之间有几个间隔？ |
| 通项与项数 | 2、7 | 起点是否被重复计入？ |

**建议先做第 2 题，再做第 11 题。** 两题使用同一个讲堂。第 2 题求出 33 座就可以停笔，第 11 题还要用首末排的平均数乘排数。若把 33 当成总容量，回看课件第 3 页。"""


def populate(c):
    from core import (config, db, chunk, extract, ingest, study_coach, study,
                      question_bank, question_exam_tags, preview)

    def add(file, pages, role):
        path = config.RAW_DIR / file
        res = extract.ExtractResult(meta={"pages": len(pages), "n_pages": len(pages)})
        heading = path.stem + (" > " + CHAPTER if file == BOOK else "")
        chunks = [chunk.Chunk(body, heading, f"p.{i+1}", i) for i, body in enumerate(pages)]
        ident = ingest._upsert_doc(c, ingest._rel(path), path, "pdf", path.stem,
            db.sha256_file(path), res, len(chunks), sum(map(len, pages)), "ok", role_override=role,
            extra_patch={"chunk_scheme": "textbook-v1"} if file == BOOK else {})
        ingest._write_chunks(c, ident, path.stem, chunks, res, path)
        c.commit()
        ids = [r[0] for r in c.execute("SELECT id FROM chunks WHERE doc_id=? ORDER BY ord", (ident,))]
        return ident, ids

    book, units = add(BOOK, ["\n".join(row) for row in LESSONS], "textbook")
    sheets = [[], [], [], []]
    for i, (_, _, stem, options, answer) in enumerate(QUESTIONS):
        sheets[i//6].append(f"{i+1}. {stem}\n" + "\n".join(options))
        sheets[2+i//6].append(f"{i+1}. {answer}")
    workbook, pages = add(EXERCISES, ["\n".join(rows) for rows in sheets], "reference")
    chapter, = study_coach.chapters(c)
    c.executescript(question_bank._SCHEMA)
    digest = db.sha256_file(config.RAW_DIR / EXERCISES)
    for i, (kind, tag, stem, options, answer) in enumerate(QUESTIONS):
        qid = f"sample-{i+1}"
        item = {"number": str(i+1), "type": kind, "stem": stem, "options": options, "answer": answer,
                "refs": [{"chunk_id": pages[i//6], "ref": f"p.{i//6+1}"}],
                "answer_refs": [{"chunk_id": pages[i//6+2], "ref": f"p.{i//6+3}"}]}
        c.execute("INSERT INTO question_bank_items VALUES(?,?,?,?,?,0,?)",
                  (qid, workbook, pages[i//6], digest, chapter, question_bank._json(item)))
        question_exam_tags.edit(c, {"id": qid, "tag": tag, "locked": False})

    def task(kind):
        return study_coach.Task(c, {"chapter": chapter, "kind": kind, "files": [SLIDES, EXERCISES]},
                                integrated=True)

    lecture = task("lecture")
    lecture.opened.update((key, i) for key in ("book", "f1", "f2") for i in range(1, 4))
    def ref(n, key="book"):
        return lecture._ref(key, n, n)

    for n, (part, title, *_) in enumerate(LESSONS, 1):
        slide = ref(n, "f1")
        lecture.staged.append(dict(title=title, body=EXPLANATIONS[n-1], outline=[part],
                                   refs=[slide, ref(n)], slide=slide))
    lecture.staged.append(dict(title="记忆清单 · 从一排到全场", body=MEMORY,
                               refs=[lecture._ref("book", 1, 3)], section_kind="memory", scope=SLIDES))
    lecture._save_document(c)
    terms = task("terms")
    terms.staged = [dict(title=f"{cn}（{en}）", body=body, refs=[ref(n)]) for n, cn, en, body in TERMS]
    terms._save_document(c)
    exam = task("exam")
    exam.staged = [dict(title="从 12 道题看四种考法", body=FOCUS,
                        refs=[lecture._ref("f2", 1, 2), lecture._ref("book", 1, 3)])]
    exam._save_document(c)
    doc_id = c.execute("SELECT document_id FROM study_coach_outputs WHERE kind='lecture'").fetchone()[0]
    study.save_note(c, "示例笔记 · 为什么少走一步", "第 1 排是起点。求第 8 排只走 7 步。\n\n"
                    "自查时把 $n=1$ 代回通项公式，应当得到首项。", tags=["等差数列"],
                    extra={"origin": "knowledge_point", "doc_id": doc_id,
                           "kp_id": study_coach.point_id(lecture.staged[1]), "source_label": CHAPTER})
    artifact = {
        "meta": {"preview_schema": preview.PREVIEW_SCHEMA, "preview_version": preview.PREVIEW_VERSION,
                 "doc_id": book, "title": Path(BOOK).stem, "chapter_no": 1, "chapter_name": "等差数列",
                 "chapter": CHAPTER, "pages": [1, 2, 3], "page_label": "p.1–3", "status": "ok"},
        "chapter": {"no": 1, "name": "等差数列", "pages": [1, 2, 3]},
        "summary": {"overview": "从每排多 3 个座位出发，算出最后一排和全场的座位数。",
                    "study_order": [part for part, *_ in LESSONS]},
        "subsections": [
            {"no": n, "title": title, "why": intro,
             "core": [{"term": cn, "desc": body} for page, cn, _, body in TERMS if page == n],
             "pitfalls": [example], "self_check": [{"q": title, "a": why + "\n" + formula}],
             "pages": [n], "chunk_ids": [units[n-1]]}
            for n, (_, title, intro, why, example, formula) in enumerate(LESSONS, 1)]}
    from core import textbook_kp
    plan = textbook_kp._plan(book, 1)
    recall = [
        ("逐项相减，检验等差", "后项减前项，方向要统一。", "第一个差是 3 不能保证之后都相同。", 8),
        ("从项数到间隔", "从起点出发时，还没走第一步。", "求第 n 项时多加一次公差。", 6),
        ("倒序配对求总和", "倒序写两份，首尾和乘项数后减半。", "漏除以 2 会让答案翻倍。", 7),
    ]
    points = textbook_kp._clean_points([
        {"title": title, "summary": LESSONS[i][3],
         "key_points": [LESSONS[i][2], LESSONS[i][5], LESSONS[i][4]],
         "source_ids": [units[i]], "memory_tip": tip, "pitfall": pitfall,
         "questions": [{"question": QUESTIONS[q][2], "answer": QUESTIONS[q][4]}]}
        for i, (title, tip, pitfall, q) in enumerate(recall)], units, plan["signature"])
    summary = {key: plan[key] for key in ("doc_id", "chapter", "chapter_name", "title", "signature",
                                        "portable_signature", "source_tag")}
    summary.update(version=textbook_kp.VERSION, status="done", points=points, model="原创示例",
                   terms=[{"term": cn, "en": en, "definition": body, "source_ids": [units[n-1]]}
                          for n, cn, en, body in TERMS],
                   exam_focus=["用相邻差验证整列，辨别递增但不等差的反例。",
                               "用项号之差算间隔，从两项反求公差。",
                               "区分通项和前项和，解释倒序配对中除以二的原因。"])
    textbook_kp._write(textbook_kp._paths(book, 1)[0], summary)
    path = preview.preview_out_file_per_chapter(book, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
    c.commit()


def build():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("KB_"):
            del os.environ[key]
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(KB_HOME=tmp, EMBED_MODEL_DIR=str(args.model.resolve()), HF_HUB_OFFLINE="1")
        from core import config, subjects, db, share_collection
        subjects.restore()
        if config.ROOT != Path(tmp).resolve():
            raise RuntimeError("Expected an isolated data directory")
        config.ensure_dirs()
        documents(config.RAW_DIR)
        with closing(db.connect()) as c:
            db.init_db(c)
            populate(c)
        result = share_collection.export_collection(
            db_path=config.DB_PATH, log_dir=config.LOG_DIR, raw_dir=config.RAW_DIR, root=config.ROOT,
            notes_dir=config.NOTES_DIR, subject="示例课程 · 等差数列", whole=True, selections={},
            with_original=True, with_pages=False, with_notes=True, exported_by="Study Agent")
        print(result["counts"], result["warnings"])
        out = ROOT / "examples" / "starter.zip"
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(result["zip"], out)


if __name__ == "__main__":
    build()
