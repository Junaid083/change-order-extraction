"""Cost breakdowns: 'Subtotal $66,882 / MU $11,161 / TOTAL $77,583' (CO-06's email).

A breakdown starts at a subtotal line, takes the additions that follow (markup, overhead, profit, tax,
bond, insurance, fee), and ends at a total line. Only a breakdown whose stated total is the change order's
amount is this change order's own: its parts go to the business rules, which check that they add up.
CO-06: 66,882 + 11,161 = 78,043, but the total and the amount say 77,583.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from co_extract import normalize as N

_MONEY = re.compile(r"\(?-?\$?\s*\d{1,3}(?:,\d{3})+(?:\.\d{2})?\)?|\(?-?\$\s*\d+(?:\.\d{2})?\)?|\b\d+\.\d{2}\b")
_SUBTOTAL = re.compile(r"\bsub[\s-]?total\b", re.I)
_ADDITION = re.compile(
    r"\b(mu|mark[\s-]?up|overhead|profit|oh\s*&\s*p|o\s*&\s*p|fee|tax|wsst|bond|insurance|contingency)\b", re.I)
_TOTAL = re.compile(r"\btotal\b", re.I)
MAX_GAP = 2  # lines without money allowed inside a breakdown


@dataclass
class Breakdown:
    page: int
    parts: tuple[float, ...]
    total: float


def _money(line: str):
    m = _MONEY.findall(line)
    return N.parse_money(m[-1]) if m else None


def find(pages: list[tuple[int, str]]) -> list[Breakdown]:
    """pages: (page number, text). Every subtotal → additions → total run found."""
    out = []
    for number, text in pages:
        lines = [ln.strip() for ln in text.splitlines()]
        i = 0
        while i < len(lines):
            line = lines[i]
            start = _money(line) if _SUBTOTAL.search(line) else None
            if start is None:
                i += 1
                continue
            parts, gap, j = [start], 0, i + 1
            while j < len(lines) and gap <= MAX_GAP:
                ln, v = lines[j], _money(lines[j])
                if v is None:
                    gap += 1
                elif _TOTAL.search(ln) and not _SUBTOTAL.search(ln):
                    if len(parts) >= 2:
                        out.append(Breakdown(number, tuple(parts), v))
                    break
                elif _ADDITION.search(ln):
                    parts.append(v)
                    gap = 0
                else:
                    break
                j += 1
            i = j if j > i else i + 1
    return out


def for_amount(pages: list[tuple[int, str]], amount) -> tuple[float, ...]:
    """The parts of the breakdown whose stated total is this amount, or ()."""
    if amount is None:
        return ()
    for b in find(pages):
        if abs(abs(b.total) - abs(float(amount))) <= 0.01:
            return b.parts
    return ()
