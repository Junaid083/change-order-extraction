"""Words with positions -> visual lines -> segments.

A segment is a run of words on one line with no big horizontal gap. Forms put two columns on one line
(CO-04: 'Contract For: $2,548,186.00     Change Order Number: 1'), so a label's value is looked for in
its own segment first, then the next segment to the right, then the segment just below.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import re

import pymupdf

# Words whose bottoms are within this many points share a line.
SAME_LINE = 3.0
# A horizontal gap wider than this (points) starts a new segment.
COLUMN_GAP = 18.0


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    def __or__(self, o: "Box") -> "Box":
        return Box(min(self.x0, o.x0), min(self.y0, o.y0), max(self.x1, o.x1), max(self.y1, o.y1))


@dataclass
class Segment:
    page: int  # 1-based
    line: int  # index of its line on the page
    text: str
    box: Box


@dataclass
class PageLayout:
    number: int
    width: float
    height: float
    lines: list[list[Segment]]

    def segments(self):
        for line in self.lines:
            yield from line

    def line_text(self, i: int) -> str:
        return "   ".join(s.text for s in self.lines[i])


def _segments_of(words: list[tuple], page: int, line_no: int) -> list[Segment]:
    words = sorted(words, key=lambda w: w[0])
    out: list[Segment] = []
    cur = [words[0]]
    for w in words[1:]:
        if w[0] - cur[-1][2] > COLUMN_GAP:
            out.append(_make(cur, page, line_no))
            cur = [w]
        else:
            cur.append(w)
    out.append(_make(cur, page, line_no))
    return out


def _make(words: list[tuple], page: int, line_no: int) -> Segment:
    box = Box(words[0][0], words[0][1], words[0][2], words[0][3])
    for w in words[1:]:
        box = box | Box(w[0], w[1], w[2], w[3])
    return Segment(page, line_no, " ".join(w[4] for w in words), box)


def page_layout(page: pymupdf.Page) -> PageLayout:
    # Includes FreeText annotations (CO-04's typed-in values), which pdfplumber and pypdf miss.
    words = [w for w in page.get_text("words", sort=True) if w[4].strip()]
    rows: list[list[tuple]] = []
    for w in sorted(words, key=lambda w: (w[3], w[0])):
        if rows and abs(rows[-1][-1][3] - w[3]) <= SAME_LINE:
            rows[-1].append(w)
        else:
            rows.append([w])
    lines = [_segments_of(r, page.number + 1, i) for i, r in enumerate(rows)]
    return PageLayout(page.number + 1, page.rect.width, page.rect.height, lines)


def load_layout(path: str | Path) -> list[PageLayout]:
    with pymupdf.open(path) as pdf:
        return [page_layout(p) for p in pdf]


# Plain text has no coordinates: give each character a fixed width and each line a fixed height, and
# treat a run of 3+ spaces (or a tab) as a column gap. Enough for label/value reading on pasted text and OCR.
_CHAR_W, _LINE_H = 5.0, 12.0
_TEXT_GAP = re.compile(r"\t+| {3,}")


def text_layout(text: str, number: int = 1) -> PageLayout:
    lines: list[list[Segment]] = []
    for row in text.splitlines():
        if not row.strip():
            continue
        y0 = len(lines) * _LINE_H
        segs, pos = [], 0
        for part in _TEXT_GAP.split(row):
            start = row.index(part, pos) if part else pos
            pos = start + len(part)
            if part.strip():
                lead = len(part) - len(part.lstrip())
                x0 = (start + lead) * _CHAR_W
                segs.append(Segment(number, len(lines), part.strip(), Box(x0, y0, x0 + len(part.strip()) * _CHAR_W, y0 + _LINE_H - 2)))
        lines.append(segs)
    return PageLayout(number, 612.0, max(792.0, len(lines) * _LINE_H), lines)


def document_layout(doc) -> list[PageLayout]:
    """Layout for a loaded pdf_text.Document: PDF word boxes, or text layout for pasted text and OCR pages."""
    if doc.kind != "pdf":
        return [text_layout(p.text, p.number) for p in doc.pages]
    pages = load_layout(doc.path)
    by_number = {p.number: p for p in doc.pages}
    return [text_layout(by_number[p.number].text, p.number) if by_number.get(p.number) and by_number[p.number].source == "ocr" else p
            for p in pages]
