"""Match Poudre's unofficial transcript to completed StudentVUE course records."""

import re
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

from pypdf import PdfReader


def _positions(page):
    """Use PDF coordinates because neighboring columns share text baselines."""
    items = []

    def visit(text, cm, tm, font, size):
        if text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            items.append((x, y, " ".join(text.split())))

    page.extract_text(visitor_text=visit)
    return items


def _courses(items):
    # Each printed column starts with Course Title. The narrow code column
    # precedes the title. Read top to bottom, including continued terms.
    headings = sorted((x, y) for x, y, text in items if text == "Course Title")
    for left, top in headings:
        column = sorted(((x - left, y, s) for x, y, s in items
                         if left - 17 < x < left + 162 and y < top - 2), key=lambda p: -p[1])
        grade = term = ""
        for x, y, text in column:
            if not (3 < x < 7 or (abs(x) < 1 and text == "Yr:")):
                continue
            line = [(u, s) for u, v, s in column if abs(v - y) < 1]

            def field(start, end):
                values = [s for u, s in line if start < u < end]
                return values[0] if len(values) == 1 else ""

            if text == "Yr:":
                grade, term = field(134, 150), field(76, 90)
                continue
            mark, credits = field(102, 116), field(120, 134)
            if not mark or not re.fullmatch(r"\d+\.\d+", credits) or not Decimal(credits):
                continue
            code = field(-16, -6)
            yield (grade, term, text, mark, Decimal(credits), code)


def _matches_gpa(points, credits, reported):
    if not credits or not re.fullmatch(r"\d\.\d{3,6}", reported):
        return False
    target = Decimal(reported)
    return (points / credits).quantize(target, rounding=ROUND_HALF_UP) == target


def _match_rows(rows, history):
    candidates = [(t, c) for t in history["terms"] for c in t["courses"]
                  if c["level"] == "High School" and c["mark"] and Decimal(c["earned"] or "0") > 0]
    if not candidates or len(candidates) != len(rows):
        return
    regular = bonus = credits = Decimal(0)
    tagged = []
    for grade, term, title, mark, earned, code in rows:
        matches = [(t, c) for t, c in candidates
                   if t["grade"] == grade and t["name"] == term
                   and " ".join(c["title"].split()) == title and c["mark"] == mark
                   and Decimal(c["earned"]) == earned]
        if len(matches) != 1 or code not in ("", "AP", "PS", "IB") or not re.fullmatch("[ABCD][+-]?", mark):
            return
        candidates.remove(matches[0])
        credits += earned
        regular += earned * {"A": 4, "B": 3, "C": 2, "D": 1}[mark[0]]
        if code:
            tagged.append((matches[0][1], code))
            bonus += earned

    # The transcript identifies programs, not individual bonus amounts. Require
    # the complete record to reproduce BOTH district values at printed precision.
    scores = {g["label"]: g["score"] for g in history["gpas"]}
    if (_matches_gpa(regular, credits, scores.get("Cum GPA", ""))
            and _matches_gpa(regular + bonus, credits, scores.get("Weighted GPA - Ranked", ""))):
        for course, code in tagged:
            course["weightCode"] = code
        history["transcriptMatched"] = True


def match_transcript(pdf, history):
    """Keep only reconciled course codes. Never return the PDF or identifiers."""
    if not pdf.startswith(b"%PDF-"):
        return
    reader = PdfReader(BytesIO(pdf))
    if not 1 <= len(reader.pages) <= 5:
        return
    pages = [_positions(page) for page in reader.pages]
    # Accept only this district's known regular and weighted mark legend.
    def has_scale(items):
        labels = {s for _, _, s in items}
        if not {"Regular", "WGT", "Advanced Placement", "Post-Secondary", "International Baccalaureate"} <= labels:
            return False
        for x, y, label in items:
            if label == "Regular":
                scale = [s for u, v, s in sorted(items, key=lambda p: (-round(p[1], 1), p[0]))
                         if x - 35 < u < x + 50 and y - 32 < v < y - 3]
                if scale == "A 4.0 5.0 B 3.0 4.0 C 2.0 3.0 D 1.0 2.0".split():
                    return True
        return False

    if any(has_scale(items) for items in pages):
        _match_rows([row for items in pages for row in _courses(items)], history)
