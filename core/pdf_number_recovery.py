"""Recover numbered source answers using local OCR on their original PDF regions."""
from collections import defaultdict
from statistics import median
import re

import numpy as np
import pymupdf

from .pdf_question_layout import choice_key
from .pdf_rapid import rapid_reader

MARKER = re.compile(r"^([1-9][0-9]{0,2})[.．、](?![0-9])")
REGION_TYPES = {"equation", "formula", "interline_equation"}
PROSE_SECTIONS = {"计算题", "名词解释", "问答题", "简答题", "填空题", "案例题"}
DPI = 260
MIN_CONFIDENCE = 0.68
MAX_MARGIN_PAGES = 8
MAX_KEY_TABLES = 12


class OriginalAnswers:
    def __init__(self, pdf, make_asset):
        self.pdf = pdf
        self.make_asset = make_asset
        self.reader = None

    def _engine(self):
        if self.reader is None:
            self.reader = rapid_reader(detect=True)
        return self.reader

    def _pixels(self, page, bbox, dpi=DPI):
        clip = pymupdf.Rect(bbox) & page.rect
        if clip.is_empty:
            return None, None
        pix = page.get_pixmap(clip=clip, dpi=dpi, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        return pix, rgb[:, :, ::-1].copy()

    def _detect(self, page, clip, dpi=DPI):
        pix, image = self._pixels(page, clip, dpi)
        if image is None:
            return []
        boxes, _ = self._engine()(image)
        items = []
        for polygon, text, score in boxes or []:
            xs = [(x + pix.x)*72/dpi for x, _ in polygon]
            ys = [(y + pix.y)*72/dpi for _, y in polygon]
            items.append((text.strip(), float(score), [min(xs),min(ys),max(xs),max(ys)]))
        return items

    def numbers(self, rows, questions):
        search = self._missing_formula_regions(rows, questions)
        if not search or len(search) > MAX_MARGIN_PAGES:
            return {}
        candidates = defaultdict(dict)
        recognized = {}
        for number, entries in search.items():
            page = self.pdf[number-1]
            for key, row in entries:
                section, expected = key
                x0,y0,x1,y1 = row["bbox_pt"]
                # Crop a short band around the actual formula instead of
                # passing adjacent formulas and their numbers to the reader.
                left = max(0, min(x0-12, page.rect.width*.12))
                right = min(x1 + 3, max(x0+55, page.rect.width*.26))
                clips = ([left,y0-4,right,y1+4],
                         [max(0,x0-10),y0-5,min(x1+3,x0+60),y1+5],
                         [max(0,min(x0-14,page.rect.width*.065)),y0-10,
                          min(x1+3,max(x0+105,page.rect.width*.33)),y1+5])
                for clip in clips:
                    readings = []
                    crop = (number, *clip)
                    if crop not in recognized:
                        recognized[crop] = self._detect(page, clip)
                    for text, score, rect in recognized[crop]:
                        marker = MARKER.match(text)
                        mid = (rect[1]+rect[3])/2
                        if (marker and int(marker[1])==expected and score>=MIN_CONFIDENCE
                                and y0<=mid<=y1 and abs(x0-rect[0])<=22):
                            readings.append((score, text, rect))
                    if readings:
                        score,text,rect=max(readings)
                        candidates[key][row["id"]]=(row,score,text,rect)
                        break
        unique_by_block = defaultdict(list)
        for (section,number), alternatives in candidates.items():
            if len(alternatives)==1:
                ident, evidence = next(iter(alternatives.items()))
                unique_by_block[ident].append((section, number, evidence))
        anchors = {}
        for ident, matches in unique_by_block.items():
            if len(matches)!=1:
                continue
            section, number, (row,score,text,rect) = matches[0]
            anchors[ident] = {"section":section,"number":number,"evidence":{
                "page":row["page"],"bbox_pt":rect,"text":text,"confidence":score,"engine":"RapidOCR",
                "asset":self.make_asset(self.pdf,{**row,"bbox_pt":rect})}}
        return anchors

    @staticmethod
    def _missing_formula_regions(rows, questions):
        existing = {}
        by_id = {row["id"]:row for row in rows}
        search = defaultdict(dict)
        for question in sorted(questions,key=lambda item:(item["section"],item["number"])):
            section, number = question["section"], question["number"]
            if section not in PROSE_SECTIONS:
                continue
            answer = question["answer"]
            if answer:
                existing[section] = answer
                continue
            previous = existing.get(section)
            if not previous:
                continue
            for part in previous["pieces"]:
                ident = part["source"]["block_id"]
                row = by_id[ident]
                if ident == previous["start"]["block_id"]:
                    continue
                formula_only = row["formulas"] and not row["raw"][:row["formulas"][0]["raw_span"][0]].strip()
                if row["type"] in REGION_TYPES or formula_only:
                    search[row["page"]][(section,number,ident)] = ((section,number),row)
        return {page:list(entries.values()) for page,entries in search.items()}

    def tables(self, answer_tables, questions):
        if not answer_tables or len(answer_tables)>MAX_KEY_TABLES:
            return {}
        numbers = defaultdict(set)
        options = {}
        for question in questions:
            section,number = question["section"],question["number"]
            numbers[section].add(number)
            options[section,number] = set(question["options"])
        result = {}
        for ident,(section,row) in answer_tables.items():
            expected = numbers[section]
            if not expected:
                continue
            entries = self._table_cells(row, expected)
            result[ident] = {number:letters for number,letters in entries.items()
                             if set(letters)<=options[section, number]}
        return result

    def _table_cells(self,row,expected):
        page = self.pdf[row["page"]-1]
        x0,y0,x1,y1 = row["bbox_pt"]
        if not 0 < y1-y0 < page.rect.height*.4:
            return {}
        boxes = self._detect(page,[x0-4,y0-4,x1+4,y1+4])
        numbered = []
        for text,score,bbox in boxes:
            marker = MARKER.match(text)
            if marker and score>=.55 and int(marker[1]) in expected:
                numbered.append((int(marker[1]),text,score,bbox))
        if not numbered:
            return {}
        typical_height = median(n[3][3]-n[3][1] for n in numbered)
        lines = []
        for item in sorted(numbered,key=lambda item:(item[3][1]+item[3][3])/2):
            middle = (item[3][1]+item[3][3])/2
            if not lines or abs(middle-lines[-1][0])>typical_height*.65:
                lines.append((middle,[]))
            lines[-1][1].append(item)

        readings = defaultdict(list)
        for middle,line in lines:
            line.sort(key=lambda item:item[3][0])
            for i,(number,text,score,bbox) in enumerate(line):
                if score>=MIN_CONFIDENCE:
                    key = choice_key(text)
                    if len(key)==1 and key[0][0]==number:
                        readings[number].append(key[0][1])
                        continue
                # When the detector returned the number and letter separately,
                # re-read the complete cell bounded by the next printed number.
                right = line[i+1][3][0]-2 if i+1<len(line) else x1+3
                left = bbox[0]-2
                if not 5<right-left<page.rect.width*.22:
                    continue
                _,image = self._pixels(page,[left,middle-typical_height*.62,
                                              right,middle+typical_height*.62],dpi=300)
                if image is None:
                    continue
                rows,_ = self._engine().text_recognizer([image])
                if not rows or float(rows[0][1])<MIN_CONFIDENCE:
                    continue
                key = choice_key(rows[0][0].strip())
                if len(key)==1 and key[0][0]==number:
                    readings[number].append(key[0][1])
        # Conflicting/duplicate printed numbers are never assigned automatically.
        return {number:values[0] for number,values in readings.items() if len(values)==1}
