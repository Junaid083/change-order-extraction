"""Check that the quote the LLM gives for a field really is in the document.

This is what turns "null, never a guess" from a prompt instruction into something enforced in code:
a value whose quote cannot be found is treated as a guess.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from rapidfuzz import fuzz

# A quote that matches at least this well counts as found. OCR text needs some slack
# ('Cbntractor' vs 'Contractor'), so this is a fuzzy threshold, not exact match.
FOUND = 0.80
EXACT = 0.97


def _norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[_\s]+", " ", s)  # form blanks '$_676,835.23___' read as spaces
    return s.strip().lower()


@dataclass
class EvidenceMatch:
    score: float  # 0..1, how well the quote matches the document
    page: Optional[int]  # 1-based page where it matched best

    @property
    def found(self) -> bool:
        return self.score >= FOUND


def locate(quote: Optional[str], pages: list[str]) -> EvidenceMatch:
    """Best fuzzy match of `quote` in any page. Pages are tried one at a time so the page is known."""
    if not quote or not quote.strip():
        return EvidenceMatch(0.0, None)
    q = _norm(quote)
    best = EvidenceMatch(0.0, None)
    for i, text in enumerate(pages, start=1):
        t = _norm(text)
        if q in t:
            return EvidenceMatch(1.0, i)
        # partial_ratio aligns the quote against the best window of the page text.
        score = fuzz.partial_ratio(q, t) / 100 if len(q) <= len(t) else fuzz.ratio(q, t) / 100
        if score > best.score:
            best = EvidenceMatch(round(score, 3), i)
    return best


def number_in(quote: Optional[str], value: float) -> bool:
    """Is |value| written in the quote, in any usual format ('1,779.00', '1779', '17,180.23')?"""
    if not quote:
        return False
    digits = re.sub(r"[^\d.]", " ", re.sub(r"(?<=\d),(?=\d)", "", quote.replace(" .", ".")))
    for tok in digits.split():
        try:
            if abs(float(tok.strip(".")) - abs(value)) < 0.005:
                return True
        except ValueError:
            continue
    return False
