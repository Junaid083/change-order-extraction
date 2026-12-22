"""Candidate scanner: every value that could fill a field, with where it was found. No LLM.

Two ways a value becomes a candidate:

- label: a known label ('Change Order No.', 'in the amount of') with a value next to it. Strong.
- type:  any value of the field's type (every money figure, date, 'N days'), whatever its label.
         Weak, but it means a label we have no pattern for ('Modification No.', 'Value of change')
         still leaves the value on the list, with the text beside it as context. (Glean, Google
         Research 2020: generate candidates by type, score them by context.)

Occurrences with the same normalised value are merged into one candidate; a value found under labels
in several places ranks higher. The LLM later picks among candidate IDs. See docs/data-extraction.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from co_extract import normalize as N
from co_extract.layout import Box, PageLayout, Segment, document_layout, load_layout

# --- value readers: text near a label -> typed value, or None if it isn't one ----------------------

_UNDERSCORES = re.compile(r"_+")
_EMAIL = re.compile(r"<?[\w.+-]+@[\w-]+(\.[\w-]+)+>?")
_TEMPLATE_HINT = re.compile(r"\((name|insert|firm name)[^)]*\)?", re.I)
_NEXT_LABEL = re.compile(r"\s(?=[A-Z][A-Za-z.']+(?: [A-Za-z.']+)?:\s)")  # 'Contract For: ...' starts another field
_IDENT = re.compile(r"[A-Z0-9][A-Z0-9\-/.]*\d[A-Z0-9\-/.]*", re.I)
_CONUM = re.compile(r"^[\s#:._-]*([A-Za-z]{1,3}\d{2,}|\d+[A-Za-z]?|[A-Za-z]+)\b")  # 'P00004' (SF-30), '3', '3A', 'SIX'
_NOT_A_NAME = re.compile(
    r"^(signature|date|printed name|name, title|address|company|owner|by|initials|city/state/zip|"
    r"engineer|architect|contractor|sign)\b", re.I)


def _clean(text: str) -> str:
    text = _TEMPLATE_HINT.sub(" ", _UNDERSCORES.sub(" ", text))
    return re.sub(r"\s+", " ", text).strip(" :;,-")


def read_money(text: str) -> Optional[float]:
    t = _UNDERSCORES.sub(" ", text)
    if not re.search(r"\d", t) or re.search(r"\bn/?a\b", t, re.I) and not re.search(r"\d[\d,]*\.\d", t):
        return None
    return N.parse_money(t)


def read_credit(text: str) -> Optional[float]:
    """Money under a 'Credit:' label is a decrease, whatever sign is printed."""
    v = read_money(text)
    return -abs(v) if v is not None else None


_NUMBER_MARK = re.compile(r"^\s*(no\.?|number|#)\s*(?=\w)", re.I)


def read_marked_conum(text: str) -> Optional[str]:
    """'No. 5' / '# 5' under a bare CHANGE ORDER title. Nothing without the mark, so a title alone gives no number."""
    m = _NUMBER_MARK.match(text)
    return read_conum(text[m.end():]) if m else None


def read_date(text: str) -> Optional[date]:
    return N.parse_date(_UNDERSCORES.sub(" ", text))


def read_days(text: str) -> Optional[int]:
    return N.parse_days(_UNDERSCORES.sub(" ", text))


_TIME_CHANGE = re.compile(r"\b(no change|unchanged|none|increase[ds]?|decrease[ds]?|extend(ed|s)?|reduc(ed|es)|add(ed|s)?)\b", re.I)


def read_days_change(text: str) -> Optional[int]:
    """Days only when the words say they are a change: 'increased by 5 days', 'no change'.
    'Contract Time: 120 days' is the total, not this change order's impact."""
    t = _UNDERSCORES.sub(" ", text)
    return N.parse_days(t) if _TIME_CHANGE.search(t) else None


def read_ident(text: str) -> Optional[str]:
    m = _IDENT.search(_UNDERSCORES.sub(" ", text))
    return m.group(0).rstrip(".") if m else None


def read_conum(text: str) -> Optional[str]:
    text = re.sub(r"(?i)^[\s#:]*(c\.\s?o\.?|co)\s*[-#:]?\s*(?=\d)", "", _UNDERSCORES.sub(" ", text))  # 'CO-003'
    m = _CONUM.match(text)
    if not m:
        return None
    token = m.group(1)
    if token.isalpha() and N.words_to_int(token) is None:
        return None  # 'Between', 'Title', ...: a word that isn't a number word
    return N.clean_change_order_number(token)


def read_name(text: str) -> Optional[str]:
    t = _clean(_EMAIL.sub(" ", _NEXT_LABEL.split(text, maxsplit=1)[0]))
    if len(t) < 3 or t.endswith(":") or _NOT_A_NAME.match(t) or not re.search(r"[A-Za-z]{2}", t):
        return None
    return t


# --- label specs ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Spec:
    field: str
    pattern: re.Pattern
    strength: float
    read: Callable[[str], Any]
    mode: str = "after"  # after: value follows the label; line: rest of line; segment: the label's own segment; para: lines below
    fixed: Any = None  # value to use when the label itself is the evidence (ticked checkbox, 'no change')


def _s(field, pattern, strength, read, mode="after", fixed=None):
    return Spec(field, re.compile(pattern, re.I), strength, read, mode, fixed)


SPECS: list[Spec] = [
    # amount and the contract sums used to cross-check it
    _s("amount", r"contract sum will be (increased|decreased)\b(?!\s*/)( by)?", .95, read_money),
    _s("amount", r"contract sum will be increased\s*/\s*decreased by this change order", .85, read_money),
    _s("amount", r"in the amount of", .9, read_money),
    _s("amount", r"amount of this (contract )?change( order)?\s*:?", .95, read_money),
    _s("amount", r"(estimated )?net change this order\s*:?", .95, read_money),
    _s("amount", r"approximate cost change to contract price\s*:?", .7, read_money),
    _s("amount", r"\b(add|deduct)\s*:", .6, read_money),
    _s("amount", r"total (cost|deduct)\b\s*-?", .4, read_money),
    _s("original_contract_sum", r"original \(?contract (sum|price|amount)\)?( \(guaranteed maximum price\))?( was)?\s*:?", .9, read_money),
    _s("previous_changes_total", r"net change (by|of) previous(ly authorized)?( contract)? change orders", .9, read_money),
    _s("contract_sum_before", r"(prior to this change( order)?( was)?|current contract amount\s*:?)", .9, read_money),
    _s("contract_sum_after", r"(new \(?contract sum\)?[^$]*?(will be|including this change order)|revised contract amount[^$]*|contract total after change\s*:?)", .9, read_money),
    # identifiers
    _s("change_order_number", r"(contract\s+)?change\s*order\s*(no\.?|number|#)\s*:?", .95, read_conum),
    _s("change_order_number", r"contract change request\s*(no\.?|#)\s*:?", .5, read_conum),
    _s("change_order_number", r"change order request\s*#?", .3, read_conum),
    _s("contract_number", r"contract\s*(no\.?|number|#)\s*:?", .95, read_ident),
    # dates
    _s("date", r"\bdate\s*:", .8, read_date),
    _s("date", r"change order,? made this", .9, read_date),
    # schedule
    _s("schedule_impact_days", r"contract time will be", .9, read_days, "line"),
    _s("schedule_impact_days", r"net increased/decreased resulting from this change order", .9, read_days, "line"),
    _s("schedule_impact_days", r"\b(working|calendar)?\s*days are added", .85, read_days, "segment"),
    _s("schedule_impact_days", r"contract time is\s*:", .4, read_days, "line"),  # a row of tick boxes
    # names and parties
    _s("project_name", r"project name\s*:", .95, read_name),
    _s("project_name", r"\bproject\s*:", .8, read_name),
    _s("project_name", r"contract title\s*:", .8, read_name),
    _s("requested_by", r"requested by\s*:", .9, read_name),
    _s("requested_by", r"\(x\)\s*ordered by (the )?engineer", .7, read_name, fixed="Engineer"),
    _s("requested_by", r"\(x\)\s*change proposed by contractor", .7, read_name, fixed="Contractor"),
    _s("requested_by", r"^from\s*:", .6, read_name),
    _s("requested_by", r"^(prime |general )?contractor\b\s*(/ ?design-builder)?\s*:?", .5, read_name),
    # description: paragraphs under these headings
    _s("description", r"description of (the )?(change|work)s?\s*:?", .9, _clean, "para"),
    _s("description", r"change description", .8, _clean, "para"),
    _s("description", r"^(change order )?description\s*:", .85, _clean, "para"),
    _s("description", r"the contract is changed as follows\s*:?", .8, _clean, "para"),
    _s("description", r"you are directed to make the following changes( in this contract)?\s*:?", .8, _clean, "para"),
    _s("description", r"reason for change\s*:?", .7, _clean, "para"),
    _s("description", r"change order title\s*:", .7, _clean, "para"),
    _s("description", r"reference\s*:\s*materials and labor to\s*:?", .7, _clean, "para"),
    _s("description", r"scope of work\b", .6, _clean, "para"),
    # --- common vocabulary of standard forms (AIA G701, EJCDC C-941, ConsensusDocs 202, federal SF-30,
    # state DOT forms) and of change-order letters/emails. Not taken from any one sample.
    _s("amount", r"(total |net )?(change order|co) (amount|total|value|price)\s*:?", .9, read_money),
    _s("amount", r"total (amount )?(of )?(this|the) change( order)?\s*:?", .9, read_money),
    _s("amount", r"(amount|cost|value) of (this )?(change|modification)\s*:?", .9, read_money),
    _s("amount", r"(increase|decrease|increase\s*/\s*decrease) (of|in) (the )?contract (price|sum|amount)( of| by)?( this change( order)?)?\s*:?", .9, read_money),
    _s("amount", r"^this (change|modification)( order)?\s*(:|$)", .75, read_money),  # a row label, not "prior to this change"
    _s("amount", r"\b(credit|deduct(ion)?) (for|of) (this )?(change|modification)( order)?\s*:?", .85, read_money),
    _s("amount", r"\bcontract (sum|price|amount|value)( is| will be| shall be)?( hereby)? (increased|decreased|reduced) by", .9, read_money),
    _s("amount", r"^(change )?amount\s*:", .7, read_money),
    _s("amount", r"^net (contract )?change\s*:", .85, read_money),
    _s("amount", r"^credit( amount)?\s*:", .85, read_credit),
    _s("change_order_number", r"^change order\s*$", .7, read_marked_conum),  # title, number on the line below  # not "net change by previous change orders"
    _s("original_contract_sum", r"original contract (price|value)\s*:?", .9, read_money),
    _s("previous_changes_total", r"(previous|prior|previously approved) (change orders|modifications)( total)?\s*:?", .85, read_money),
    _s("contract_sum_before", r"contract (sum|price|amount|value) prior to this (modification|change)\s*:?", .9, read_money),
    _s("contract_sum_after", r"(contract (sum|price|amount|value) (including|incorporating|after) this (modification|change( order)?)|revised contract (sum|price|value)|new contract (amount|price|value|total))\s*:?", .9, read_money),
    _s("change_order_number", r"\b(modification|amendment|mod\.?)\s*(no\.?|number|#)\s*:?", .9, read_conum),
    _s("change_order_number", r"\b(c\.\s?o\.?|co)\s*(no\.?|number|#)\s*:?", .9, read_conum),
    _s("change_order_number", r"^change order\s*:", .85, read_conum),
    _s("contract_number", r"\b(agreement|contract id|contract)\s*(no\.?|number|#|id)\s*:?", .85, read_ident),
    _s("date", r"(change order|modification|co) date\s*:?", .95, read_date),
    _s("date", r"(date issued|issue date|date of issu(e|ance)|effective date)\s*:?", .9, read_date),
    _s("schedule_impact_days", r"(contract time|completion date|time for completion|contract completion)( is| will be| shall be)?( hereby)? (extended|increased|decreased|reduced) by", .9, read_days, "line"),
    _s("schedule_impact_days", r"(time extension|days (added|extended)|extension of time|change in contract time)\s*:?", .85, read_days),
    _s("schedule_impact_days", r"^contract (time|completion)\s*:", .85, read_days_change),
    _s("schedule_impact_days", r"(no change (in|to) (the )?contract time|contract time\s*:\s*(no change|unchanged)|time extension\s*:\s*(none|n/a|0))", .9, read_days, "segment", fixed=0),
    _s("project_name", r"(project title|job name|owner'?s project|name of project)\s*:", .9, read_name),
    _s("requested_by", r"(initiated|originated|proposed|submitted|requested) by\s*:", .85, read_name),
    _s("approval_statement", r"\b(fully executed|has been (fully )?executed|all parties have signed|approved by all parties)\b", .8, read_name, "segment", fixed="approved"),
]

# Words before a 'Date:' label that make it some other date.
_DATE_PREFIX_SKIP = re.compile(r"(bid|sent|completion|submission|acceptance|request|signature|delivery|meeting)\s*$", re.I)
_SECTION_HEADERS = [  # (header text, what a 'date' under it really is)
    (re.compile(r"contract information", re.I), "contract_date"),
    (re.compile(r"change order information", re.I), "date"),
]

FIELDS_SCANNED = (
    "project_name", "contract_number", "change_order_number", "date", "requested_by", "description",
    "amount", "schedule_impact_days",
)
CONTEXT_FIELDS = (
    "original_contract_sum", "previous_changes_total", "contract_sum_before", "contract_sum_after",
    "contract_date", "approval_statement",
)


@dataclass
class Occurrence:
    page: int
    label: str
    raw: str  # the text the value was read from
    box: Box  # where the label is
    strength: float
    via: str = "label"  # label: read next to a known label; type: any value of the field's type


@dataclass
class Candidate:
    id: str
    field: str
    value: Any
    occurrences: list[Occurrence] = field(default_factory=list)
    repaired_from: Optional[str] = None  # garbled text replaced by a clean copy found elsewhere in the document

    @property
    def labelled(self) -> list[Occurrence]:
        return [o for o in self.occurrences if o.via == "label"]

    @property
    def score(self) -> float:
        """Best label strength, +0.05 per further labelled place (up to +0.15). Type-only: its weak strength."""
        labelled = self.labelled
        if not labelled:
            return max(o.strength for o in self.occurrences)
        best = max(o.strength for o in labelled)
        places = len({(o.page, o.box.y0) for o in labelled})
        return round(min(1.0, best + 0.05 * min(places - 1, 3)), 3)

    @property
    def evidence(self) -> Occurrence:
        """The occurrence that best supports the value: strongest label, else the first sighting."""
        return max(self.occurrences, key=lambda o: (o.via == "label", o.strength, -o.page))


@dataclass
class Scan:
    candidates: dict[str, list[Candidate]]  # field -> ranked, best first
    pages: int

    def best(self, field: str) -> Optional[Candidate]:
        c = self.candidates.get(field) or []
        return c[0] if c else None

    def values(self, field: str) -> list[Any]:
        return [c.value for c in self.candidates.get(field) or []]


# --- reading values near a label --------------------------------------------------------------------


def _right_of(page: PageLayout, seg: Segment) -> Optional[Segment]:
    line = page.lines[seg.line]
    i = line.index(seg)
    return line[i + 1] if i + 1 < len(line) else None


def _below(page: PageLayout, seg: Segment, max_lines: int = 2) -> Optional[Segment]:
    """Nearest segment in the next lines that overlaps the label horizontally."""
    for ln in page.lines[seg.line + 1 : seg.line + 1 + max_lines]:
        for s in ln:
            if s.box.x0 < seg.box.x1 + 20 and s.box.x1 > seg.box.x0 - 20:
                return s
    return None


def _is_label(text: str) -> bool:
    return any(spec.pattern.search(text) for spec in SPECS) or bool(re.search(r"^[A-Z][A-Z .'/()]{2,40}:$", text.strip()))


_FORM_HINT = re.compile(r"\((insert|use additional)[^)]*\)?", re.I | re.S)


def _is_heading(text: str) -> bool:
    """A short line that is itself a label. Long lines that merely mention one are body text."""
    t = text.strip()
    return len(t) <= 60 and _is_label(t)


def _paragraph(page: PageLayout, seg: Segment, after: str) -> str:
    """Body text under a description heading.

    Takes the segments aligned with the heading on the following lines, skips form instructions,
    and stops at the next heading or at a vertical gap (the end of the block).
    """
    parts = [after] if _clean(after) else []
    x, last_bottom = seg.box.x0, seg.box.y1
    for ln in page.lines[seg.line + 1 : seg.line + 10]:
        aligned = next((s for s in ln if abs(s.box.x0 - x) <= 20), None)
        if aligned is None:
            if parts:
                break
            continue
        gap = aligned.box.y0 - last_bottom
        if _is_heading(aligned.text) or (parts and gap > 12) or (not parts and gap > 60):
            break
        last_bottom = aligned.box.y1
        parts.append(aligned.text)
        if len(_FORM_HINT.sub(" ", " ".join(parts))) > 450:
            break
    text = _clean(_FORM_HINT.sub(" ", " ".join(parts)))
    return text if len(text) <= 400 else text[:399].rsplit(" ", 1)[0] + "…"


def _section_field(page: PageLayout, seg: Segment) -> Optional[str]:
    for ln in reversed(page.lines[max(0, seg.line - 3) : seg.line]):
        for s in ln:
            if abs(s.box.x0 - seg.box.x0) < 25:
                for pat, f in _SECTION_HEADERS:
                    if pat.search(s.text):
                        return f
    return None


def _read(spec: Spec, page: PageLayout, seg: Segment, m: re.Match) -> tuple[Any, str]:
    after = seg.text[m.end():]
    if spec.fixed is not None:
        return spec.fixed, seg.text
    if spec.mode == "segment":
        return spec.read(seg.text), seg.text
    if spec.mode == "line":
        line = page.lines[seg.line]
        rest = " ".join([after] + [s.text for s in line[line.index(seg) + 1 :]])
        return spec.read(rest), rest
    if spec.mode == "para":
        text = _paragraph(page, seg, after)
        return (text or None), text
    after = _NEXT_LABEL.split(after, maxsplit=1)[0]
    tries = [after]
    right = _right_of(page, seg)
    if right is not None and not _is_label(right.text):
        tries.append(right.text)
    below = _below(page, seg)
    if below is not None and not _is_heading(below.text) and not _is_label(below.text):
        tries.append(below.text)  # a label below is another field, not this one's value
    for t in tries:
        if t.strip():
            v = spec.read(t)
            if v is not None:
                return v, t
    return None, ""


def _key(value: Any) -> str:
    """Comparison key: same key = same value. Leading zeros don't distinguish identifiers (009430 = 9430)."""
    if isinstance(value, float):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    s = re.sub(r"\s+", " ", str(value)).strip().lower()
    return s.lstrip("0") or s

# --- type-based candidates -----------------------------------------------------------------------------

TYPE_STRENGTH = 0.15  # a value of the right type with no known label
TYPE_HINT_BONUS = 0.1  # ... whose neighbouring text has a word typical for the field
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_TYPE_PATTERNS: dict[str, re.Pattern] = {
    "amount": re.compile(r"\(?-?\$\s*\(?\d[\d,]*(?:\.\d{2})?\)?|\(?\b\d{1,3}(?:,\d{3})+(?:\.\d{2})?\)?|\(?\b\d+\.\d{2}\b\)?"),
    "date": re.compile(
        rf"\b{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}\b|\b\d{{1,2}} {_MONTH} \d{{4}}\b|"
        r"\b\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})\b|\b\d{4}-\d{2}-\d{2}\b", re.I),
    "schedule_impact_days": re.compile(
        r"\b(\d{1,4}|[A-Za-z]+(?:-[A-Za-z]+)?)\s*(?:\(\s*\d{1,4}\s*\)\s*)?(?:calendar\s+|working\s+|work\s+)?days?\b", re.I),
}
_TYPE_HINTS = {
    "amount": re.compile(r"change|amount|total|increase|decrease|add|deduct|credit|net", re.I),
    "date": re.compile(r"\bdated?\b|change order", re.I),
    "schedule_impact_days": re.compile(r"time|schedule|extension|extend|completion|added|increase|decrease", re.I),
}
# Neighbouring text that says a date is some other date.
# "Net payment 30 days", "Pricing valid for 30 days": a number of days, but not a schedule change.
_NOT_SCHEDULE = re.compile(r"(net|payment|paid|invoice|pricing|price|prices|valid|validity|warranty|notice)\b[^0-9]{0,25}$", re.I)
# requested_by is an organisation: a person's name (an email sender, a signer) ranks below one.
PERSON_RANK_PENALTY = 0.3
_OTHER_DATE = re.compile(r"(contract|bid|sent|completion|submi\w*|acceptance|signature|delivery|meeting|due|start|notice)\b[^0-9]{0,25}$", re.I)


def _above(page: PageLayout, seg: Segment, max_lines: int = 2) -> Optional[Segment]:
    for ln in reversed(page.lines[max(0, seg.line - max_lines) : seg.line]):
        for s in ln:
            if s.box.x0 < seg.box.x1 + 20 and s.box.x1 > seg.box.x0 - 20:
                return s
    return None


def _neighbour_text(page: PageLayout, seg: Segment, text: str, start: int) -> str:
    """What the value is next to: text before it in its segment, else the segment to its left, else above."""
    before = _clean(text[:start])[-60:]
    if len(re.sub(r"[^A-Za-z]", "", before)) >= 3:
        return before
    line = page.lines[seg.line]
    i = line.index(seg)
    if i > 0:
        return _clean(line[i - 1].text)[-60:]
    up = _above(page, seg)
    return _clean(up.text)[-60:] if up is not None else ""


def _type_values(field: str, text: str):
    for m in _TYPE_PATTERNS[field].finditer(text):
        token = m.group(0)
        if field == "amount":
            v = N.parse_money(token)
            if v is None or v == 0 or ("$" not in token and "," not in token and "." not in token):
                continue
        elif field == "date":
            v = N.parse_date(token)
        else:
            v = N.words_to_int(m.group(1)) if not m.group(1).isdigit() else int(m.group(1))
            paren = re.search(r"\(\s*(\d{1,4})\s*\)", token)
            if paren:
                v = int(paren.group(1))
        if v is not None:
            yield m, v



def _add(found: dict, f: str, value: Any, occ: Occurrence) -> None:
    bucket = found.setdefault(f, {})
    k = _key(value)
    if k in bucket:
        bucket[k].occurrences.append(occ)
    else:
        bucket[k] = Candidate("", f, value, [occ])


REPAIR_FIELDS = ("project_name", "requested_by")
REPAIR_RATIO = 80  # garbled vs clean copy, rapidfuzz ratio on lower case


def _repair_garbled(pages: list[PageLayout], found: dict[str, dict[str, Candidate]]) -> None:
    """A garbled label value ('US 101, N OF SR 107 STI\\BILIZE SIDPE', a bad text layer) is replaced by a
    clean copy of the same text elsewhere in the document ('US 101/N of SR 107 Stabilize Slope', a table on
    page 1 with no label of its own). Only when the copy is clean, close (ratio >= 80) and of similar length."""
    from rapidfuzz import fuzz

    from co_extract.pdf_text import text_quality

    segments = None
    for f in REPAIR_FIELDS:
        for c in found.get(f, {}).values():
            garbled = str(c.value)
            if text_quality(garbled) >= 1.0:
                continue
            if segments is None:
                segments = [(pg.number, seg.text.strip().strip("'\"`’ ")) for pg in pages for seg in pg.segments()]
            best = None
            for number, text in segments:
                if not text or text_quality(text) < 1.0 or not 0.7 <= len(text) / max(len(garbled), 1) <= 1.3:
                    continue
                r = fuzz.ratio(garbled.lower(), text.lower())
                if r >= REPAIR_RATIO and (best is None or r > best[0]):
                    best = (r, number, text)
            if best:
                c.repaired_from, c.value = garbled, best[2]


def scan_layout(pages: list[PageLayout]) -> Scan:
    found: dict[str, dict[str, Candidate]] = {}
    for page in pages:
        for seg in page.segments():
            for spec in SPECS:
                for m in spec.pattern.finditer(seg.text):
                    f, strength = spec.field, spec.strength
                    prefix = seg.text[: m.start()]
                    if f == "date":
                        if re.search(r"contract\s*$", prefix, re.I):
                            f = "contract_date"
                        elif _DATE_PREFIX_SKIP.search(prefix):
                            continue
                        section = _section_field(page, seg)
                        if section:
                            f = section
                            strength = 0.95  # a 'Date:' under a 'Change order information' header
                    if spec.mode == "para" and prefix.strip() and len(seg.text) > 60:
                        continue  # 'description of work' inside a sentence is not a heading
                    if prefix.strip() and spec.mode == "after" and f in ("change_order_number", "contract_number"):
                        strength *= 0.5  # mid-sentence mention, e.g. 'Change order #1 didn't reflect...'
                    value, raw = _read(spec, page, seg, m)
                    if value is None:
                        continue
                    if isinstance(value, int) and not isinstance(value, bool) and f == "amount":
                        value = float(value)
                    if f == "amount" and value > 0 and N.direction_of(m.group(0)) == "decrease":
                        value = -value  # 'will be decreased by $500' / 'DEDUCT: $500'
                    _add(found, f, value, Occurrence(page.number, m.group(0).strip(), raw.strip(), seg.box, strength))
            text = _UNDERSCORES.sub(" ", seg.text)
            for f in _TYPE_PATTERNS:
                for m, value in _type_values(f, text):
                    context = _neighbour_text(page, seg, text, m.start())
                    if f == "date" and _OTHER_DATE.search(context):
                        continue
                    if f == "schedule_impact_days" and _NOT_SCHEDULE.search(context):
                        continue
                    strength = TYPE_STRENGTH + (TYPE_HINT_BONUS if _TYPE_HINTS[f].search(context) else 0)
                    _add(found, f, value, Occurrence(page.number, context, m.group(0).strip(), seg.box, strength, "type"))
    _repair_garbled(pages, found)
    ranked: dict[str, list[Candidate]] = {}
    for f, bucket in found.items():
        def rank(c: Candidate, f: str = f) -> float:
            return c.score - (PERSON_RANK_PENALTY if f == "requested_by" and N.looks_like_person(c.value) else 0)
        cands = sorted(bucket.values(), key=lambda c: (-rank(c), min(o.page for o in c.occurrences)))
        prefix = _ID_PREFIX.get(f, f[:2].upper())
        for i, c in enumerate(cands, start=1):
            c.id = f"{prefix}{i}"
        ranked[f] = cands
    return Scan(ranked, len(pages))


_ID_PREFIX = {
    "project_name": "P", "contract_number": "K", "change_order_number": "N", "date": "D",
    "requested_by": "R", "description": "S", "amount": "A", "schedule_impact_days": "T",
    "original_contract_sum": "SO", "previous_changes_total": "SP", "contract_sum_before": "SB",
    "contract_sum_after": "SA", "contract_date": "DC",
}


def scan(source) -> Scan:
    """Scan a PDF path or a loaded pdf_text.Document (pasted text and OCR pages included)."""
    if isinstance(source, (str, Path)):
        return scan_layout(load_layout(source))
    return scan_layout(document_layout(source))


def describe(c: Candidate, quote_len: int = 90, value_len: int = 220) -> str:
    """One candidate as the LLM sees it: id, value, page, label or neighbouring text, and the source text
    when it adds something (a description's value already is its text, so it is not repeated)."""
    v = c.value.isoformat() if isinstance(c.value, date) else c.value
    if isinstance(v, str) and len(v) > value_len:
        v = v[: value_len - 1].rsplit(" ", 1)[0] + "…"
    o = c.evidence
    where = f'"{o.label}"' if o.via == "label" else f"next to \"{o.label}\"" if o.label else "no label"
    seen = len({(x.page, x.box.y0) for x in c.occurrences})
    more = f" (seen {seen}×)" if seen > 1 else ""
    raw, val = re.sub(r"\W+", " ", o.raw).strip().lower(), re.sub(r"\W+", " ", str(c.value)).strip().lower()
    if raw == val or raw in val or (isinstance(c.value, str) and len(raw) > 40 and val[:40] in raw):
        return f"[{c.id}] {v!r}  p{o.page} {where}{more}"
    quote = o.raw if len(o.raw) <= quote_len else o.raw[: quote_len - 1] + "…"
    return f'[{c.id}] {v!r}  p{o.page} {where} → "{quote}"{more}'


def sheet(result: Scan, fields=None, per_field: int = 4, quote_len: int = 90) -> str:
    """The compact candidate list the LLM chooses from, instead of the whole document."""
    lines = []
    for f in fields or (FIELDS_SCANNED + CONTEXT_FIELDS):
        cands = result.candidates.get(f) or []
        lines.append(f"{f}:" + ("" if cands else " (no candidates)"))
        lines += ["  " + describe(c, quote_len) for c in cands[:per_field]]
    return "\n".join(lines)
