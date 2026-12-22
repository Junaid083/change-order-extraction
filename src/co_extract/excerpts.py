"""Small slices of the document for fields the scanner found nothing for.

The LLM gets the lines that mention those fields' keywords (with one line of context each side), not
the pages. Lines wanted by several fields are sent once. If the slice would be longer than the whole
text, or the document is under SHORT_DOC characters, the whole text is sent instead.
The answer must quote these lines, and the quote is checked against the document like any evidence.
"""
from __future__ import annotations

import re

from co_extract.pdf_text import Document

KEYWORDS = {
    "project_name": r"project|job|\bre:|subject|title",
    "contract_number": r"contract|agreement|job\s*(no|#)|p\.?o\.?\s*(no|#)",
    "change_order_number": r"change\s*order|\bc\.?o\.?\s*(#|no)|\bco\s*#?\s*\d|modification|variation|amendment",
    "date": r"\bdated?\b|\b(19|20)\d\d\b",
    "requested_by": r"request|\bfrom\b|contractor|engineer|owner|initiat|propos",
    "amount": r"amount|\bsum\b|total|increase|decrease|\badd\b|deduct|credit|price|cost",
    "schedule_impact_days": r"\bdays?\b|contract time|schedule|completion|extension",
    "approval_status": r"signature|signed|approv|accept|execut|reject|\bby\s*:|recommended",
}
PER_FIELD = 900
# A document this short (a quick note, a short email) is sent whole even when no keyword matches:
# it costs fewer tokens than one field's slice of a form, and a value said in plain words is not lost.
SHORT_DOC = 1500
PER_FIELD_MAX = {"approval_status": 1400}


def _lines(doc: Document) -> list[tuple[int, int, str]]:
    return [(p.number, i, re.sub(r"\s{3,}", "   ", ln.strip()))
            for p in doc.pages for i, ln in enumerate(p.text.splitlines())]


def _wanted(rows: list[tuple[int, int, str]], field: str) -> list[int]:
    """Indexes into rows: keyword lines ±1, up to the field's character budget."""
    pattern, limit = re.compile(KEYWORDS[field], re.I), PER_FIELD_MAX.get(field, PER_FIELD)
    keep, size = [], 0
    for k, (page, _, text) in enumerate(rows):
        if text and pattern.search(text):
            for j in (k - 1, k, k + 1):
                if 0 <= j < len(rows) and rows[j][0] == page and rows[j][2] and j not in keep:
                    if size + len(rows[j][2]) > limit:
                        return sorted(keep)
                    keep.append(j)
                    size += len(rows[j][2])
    return sorted(keep)


def _render(rows: list[tuple[int, int, str]], idx: list[int]) -> str:
    out, prev = [], None
    for j in idx:
        if prev is not None and j != prev + 1:
            out.append("  …")
        out.append(f"  p{rows[j][0]}| {rows[j][2]}")
        prev = j
    return "\n".join(out)


def excerpt(doc: Document, fields) -> str:
    """One block of lines covering all `fields`, or the whole text if that is shorter."""
    rows = _lines(doc)
    whole = _render(rows, [j for j, r in enumerate(rows) if r[2]])
    if len(whole) <= SHORT_DOC:
        return whole
    union = sorted({j for f in fields for j in _wanted(rows, f)})
    if not union:
        return ""
    sliced = _render(rows, union)
    return whole if len(whole) <= len(sliced) else sliced
