"""Deterministic parsers that turn the raw text the LLM quotes into typed values.

The LLM also proposes a typed value, but Python re-derives it from the raw text wherever a parser
exists, so formatting rules (parentheses mean negative, 'SIX' means 6) live in tested code.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

_WORDS = {
    "zero": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
_DECREASE = re.compile(r"\b(decrease[ds]?|deduct(ion|ed)?|credit|reduc(e|ed|tion)|delete[ds]?|less)\b", re.I)
_INCREASE = re.compile(r"\b(increase[ds]?|add(ed|ition)?|extra)\b", re.I)
_UNCHANGED = re.compile(r"\b(unchanged|no change|no additional|not change|n/?a)\b", re.I)
_MONEY = re.compile(r"\(?-?\s*\$?\s*\(?\s*\d[\d,]*(?:\s?\.\s?\d+)?\s*\)?")


def parse_money(raw: object) -> Optional[float]:
    """'$1,779.00' -> 1779.0, '(17,180.23)' -> -17180.23, '$26,271 .88' -> 26271.88."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw)
    m = _MONEY.search(s)
    if not m:
        return None
    token = m.group(0)
    negative = "(" in token and ")" in token or "-" in token
    digits = re.sub(r"[^\d.]", "", token.replace(" ", ""))
    if not digits or digits == ".":
        return None
    try:
        value = float(digits)
    except ValueError:
        return None
    return -value if negative else value


def money_with_direction(raw: object) -> Optional[float]:
    """parse_money, then make it negative when the surrounding words say decrease/deduct/credit."""
    value = parse_money(raw)
    if value is None:
        return None
    if value > 0 and _DECREASE.search(str(raw)) and not _INCREASE.search(str(raw)):
        return -value
    return value


def direction_of(text: object) -> Optional[str]:
    """'increase', 'decrease' or None, from words such as 'will be decreased by'."""
    if not text:
        return None
    s = str(text)
    dec, inc = bool(_DECREASE.search(s)), bool(_INCREASE.search(s))
    if dec and not inc:
        return "decrease"
    if inc and not dec:
        return "increase"
    return None


_DATE_FORMATS = (
    "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y", "%B %d, %Y", "%B %d %Y",
    "%b %d, %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%A, %B %d, %Y",
)


def parse_date(raw: object) -> Optional[date]:
    """Common US change-order formats to a date. Returns None rather than guessing."""
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    s = re.sub(r"\s+", " ", str(raw)).strip().rstrip(".")
    s = re.sub(r"(?i)^(date|dated)\s*:?\s*", "", s)
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s)
    s = s.replace("Sept ", "Sep ")
    candidates = [s]
    m = re.search(r"\d{1,4}[/-]\d{1,2}[/-]\d{2,4}", s)
    if m:
        candidates.append(m.group(0))
    m = re.search(r"[A-Za-z]+\.? \d{1,2},? \d{4}", s)
    if m:
        candidates.append(m.group(0).replace(".", ""))
    for c in candidates:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(c, fmt).date()
            except ValueError:
                continue
    return None


def words_to_int(raw: object) -> Optional[int]:
    """'SIX' -> 6, 'Twenty (20)' -> 20, '02' -> 2, 'twenty-one' -> 21, '-5' -> -5."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw) if raw.is_integer() else None
    s = str(raw).strip()
    m = re.search(r"\(\s*(-?\d+)\s*\)", s)  # "Twenty (20)" or "( 90 )": trust the digits
    if m:
        return int(m.group(1))
    m = re.search(r"-?\d+", s)
    if m:
        return int(m.group(0))
    total, seen = 0, False
    for w in re.findall(r"[a-z]+", s.lower()):
        if w in _WORDS:
            seen = True
            total = total * 100 if w == "hundred" else total + _WORDS[w]
    return total if seen else None


def parse_days(raw: object) -> Optional[int]:
    """Schedule impact in days. 'unchanged' -> 0, 'decreased by (5) days' -> -5."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return int(raw)
    s = str(raw)
    n = words_to_int(s)
    if n is None:
        return 0 if _UNCHANGED.search(s) else None
    if n > 0 and direction_of(s) == "decrease":
        return -n
    return n


def clean_identifier(raw: object) -> Optional[str]:
    """Change-order / contract identifiers: trim labels and noise, keep leading zeros of contract numbers."""
    if raw is None:
        return None
    s = re.sub(r"\s+", " ", str(raw)).strip().strip(":#.").strip()
    return s or None


_NOT_AN_ID = re.compile(
    r"^(p\.?\s*o\.?\s*box|box|suite|ste\.?|phone|tel|fax)\b"   # address or contact line
    r"|^\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}$"                   # phone number
    r"|^\d+\s+\w+\s+(st|street|ave|avenue|rd|road|blvd|dr|drive|way|lane|ln)\b",  # street address
    re.I,
)


def looks_like_address_or_phone(raw: object) -> bool:
    """'PO Box 602', '(253) 555-0100', '1200 Main St': things a model may offer as a contract number."""
    return raw is not None and bool(_NOT_AN_ID.search(str(raw).strip()))


_ORG_WORDS = re.compile(
    r"\b(inc|llc|l\.l\.c|ltd|corp|corporation|co|company|construction|contractors?|excavating|engineering|"
    r"landscaping|builders|services|group|associates|consultants|architects?|partners|department|dept|county|"
    r"city|state|authority|dot|wsdot|agency|university|school|district office|sons|brothers|bros|"
    r"electric|plumbing|mechanical|roofing|paving|concrete|industries|enterprises|holdings|systems)\b\.?|&",
    re.I,
)
_NAME_TOKEN = re.compile(r"^[A-Z][a-z'’-]+$|^[A-Z]\.?$")


def looks_like_person(raw: object) -> bool:
    """'Frank T. Lopez, Assistant Director', 'Sam Miller': a person, not an organisation. 'Engineer' is a role."""
    if raw is None:
        return False
    s = str(raw).strip()
    if _ORG_WORDS.search(s):
        return False
    name = re.split(r"[,(<–-]", s, maxsplit=1)[0].split()
    return 2 <= len(name) <= 4 and all(_NAME_TOKEN.match(t) for t in name)


_OTHER_NUMBER = re.compile(
    r"\b(project|job|rfb|rfp|rfq|ifb|bid|solicitation|p\.?\s?o|purchase order|proposal|quote|invoice|permit)"
    r"\s*(no\.?|number|#)?\s*[:#]?\s*$",
    re.I,
)


def labelled_as_other_number(value: object, evidence: object) -> bool:
    """'Project No: IT24.7', 'RFB 2023-144': a number, but not the contract number."""
    v = str(value or "").strip()
    if re.match(r"(rfb|rfp|rfq|ifb|bid|p\.?o\.?)\b", v, re.I):
        return True
    e = str(evidence or "")
    i = e.find(v) if v else -1
    return i > 0 and bool(_OTHER_NUMBER.search(e[:i]))


def clean_change_order_number(raw: object) -> Optional[str]:
    """'SIX' -> '6', '02' -> '2', 'CO #3' -> '3'; keeps codes like '3A' or 'PCO-12' as they are."""
    s = clean_identifier(raw)
    if s is None:
        return None
    s = re.sub(r"(?i)^(change\s*order|c\.?o\.?)\s*(no\.?|number|#)?\s*", "", s).strip(" #:-")  # 'CO-003' -> '3'
    if re.fullmatch(r"\d+", s):
        return str(int(s))
    n = words_to_int(s) if re.fullmatch(r"[A-Za-z\- ]+", s) else None
    return str(n) if n is not None else (s or None)


def clean_text(raw: object, limit: int = 600) -> Optional[str]:
    if raw is None:
        return None
    s = re.sub(r"\s+", " ", str(raw)).strip()
    if not s:
        return None
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def approval(raw: object) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in {"approved", "executed", "accepted", "signed"}:
        return "approved"
    if s in {"rejected", "denied", "declined", "void"}:
        return "rejected"
    if s in {"pending", "unsigned", "partially signed", "awaiting approval", "submitted", "proposed"}:
        return "pending"
    return None
