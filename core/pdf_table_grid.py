"""Propose a grid only for regular tables; retain the source for every table."""
from collections import defaultdict
from statistics import median
import re

NUMBER = re.compile(r"[-+−]?[0-9]+(?:\.\s*[0-9]+)?%?")

def numeric(text):
    return re.sub(r"\s+", "", text).replace("−", "-") if NUMBER.fullmatch(text) else None

def propose_grid(data):
    if data.get("error") or not data.get("boxes"):
        return {"status": "source_crop", "reason": data.get("error") or "no_text_regions"}
    regions = []
    for raw_box, text, score in data["boxes"]:
        xs, ys = zip(*raw_box)
        regions.append({"bbox_px": [min(xs), min(ys), max(xs), max(ys)],
                        "x": (min(xs)+max(xs))/2, "y": (min(ys)+max(ys))/2,
                        "height": max(ys)-min(ys), "text": text.strip(), "confidence": float(score)})
    # This branch is intended for regular numeric tables with one visual line per row.
    tolerance = max(4, median(r["height"] for r in regions)*0.62)
    rows = []
    for region in sorted(regions, key=lambda r: r["y"]):
        if not rows or abs(rows[-1][0]["y"] - region["y"]) > tolerance:
            rows.append([])
        rows[-1].append(region)
    rows = [sorted(row, key=lambda r: r["x"]) for row in rows]
    numeric_rows = [row for row in rows[1:] if sum(numeric(r["text"]) is not None for r in row) >= 2]
    if len(numeric_rows) < 3 or len(numeric_rows) != len(rows) - 1:
        return {"status": "source_crop", "reason": "no_regular_numeric_grid", "ocr_candidates": regions}
    widest = max(numeric_rows, key=len)
    anchors = [r["x"] for r in widest]
    if len(anchors) < 3:
        return {"status": "source_crop", "reason": "not_enough_columns", "ocr_candidates": regions}
    mapping = []
    aligned_support = defaultdict(int)
    for row in rows:
        indexed = {}
        for region in row:
            idx = min(range(len(anchors)), key=lambda j: abs(region["x"]-anchors[j]))
            neighbors = [abs(anchors[j]-anchors[idx]) for j in (idx-1, idx+1) if 0 <= j < len(anchors)]
            if idx in indexed or abs(region["x"]-anchors[idx]) > min(neighbors)*0.40:
                return {"status": "source_crop", "reason": "ambiguous_columns", "ocr_candidates": regions}
            indexed[idx] = {"text": region["text"], "confidence": region["confidence"],
                            "bbox_px": region["bbox_px"]}
            if region["confidence"] >= 0.35:
                aligned_support[idx] += 1
        mapping.append([indexed.get(col) for col in range(len(anchors))])
    if min(aligned_support[j] for j in range(len(anchors))) < 2:
        return {"status": "source_crop", "reason": "column_lacks_support", "ocr_candidates": regions}
    return {"status": "grid_candidate", "cells": mapping, "ocr_size_hw": data["size"],
            "reason": "regular_numeric_grid_requires_source",
            "unobserved_slots": sum(cell is None for row in mapping for cell in row)}

