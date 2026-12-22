"""Document -> candidates -> arithmetic -> code settles what it can -> LLM judges the rest -> validated ChangeOrder.

1. scanner.py lists candidates for every field (labelled ones, plus any value of the right type).
2. assign.py picks the amount and contract sums that make the document's arithmetic balance.
3. A field is settled by code when its top candidate is strongly labelled and clearly ahead, or when
   the amount balances the printed sums. No LLM for those.
4. Everything else goes to the LLM in one short message: pick a candidate ID (or NONE), or, for a field
   with no candidates, answer from a few keyword lines with a verbatim quote.
5. NONE on a key field or a labelled field earns one more look: its keyword lines.
6. IDs must have been offered, quotes must be in the document, values must be in their quotes, then
   the business rules run. Anything doubtful lowers confidence and sets needs_review.
"""
from __future__ import annotations

import re

import logging
import math
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Optional

from co_extract import normalize as N
from co_extract import breakdown, prompt, signatures
from co_extract.assign import Arithmetic, assign
from co_extract.evidence import EXACT, locate, number_in
from co_extract.excerpts import excerpt
from co_extract.llm import Extractor, LLMError
from co_extract.models import FIELDS, ChangeOrder
from co_extract.pdf_text import OCR_THRESHOLD, Document, page_images
from co_extract.proposal import Answers
from co_extract.scanner import Candidate, Scan, describe, scan
from co_extract.validate import Context, check

log = logging.getLogger(__name__)

# needs_review is set when any field's final confidence is below this.
REVIEW_BELOW = 0.6
# Signatures are not in a PDF's text layer: without page images approval_status is capped here.
TEXT_ONLY_APPROVAL_CAP = 0.5
# Fields whose absence means the extraction is not usable as is.
KEY_FIELDS = ("change_order_number", "amount")
# Fields code may settle on its own. requested_by and description are judgement calls; approval needs signatures.
AUTO_FIELDS = ("project_name", "contract_number", "change_order_number", "date", "amount", "schedule_impact_days")
AUTO_SCORE = 0.85  # top candidate at least this strong ...
AUTO_MARGIN = 0.15  # ... and this far ahead of the next one
LONE_LABEL_SCORE = 0.8  # or: the only labelled candidate, this strong, against values found by type alone ...
LONE_LABEL_FIELDS = ("date", "schedule_impact_days", "change_order_number", "contract_number")  # ... typed fields only:
# a parsed date or number checks itself, free text does not (CO-03's label reads 'STI\\BILIZE SIDPE')
CANDIDATES_SHOWN = 5
SCANNER_ONLY_FACTOR = 0.6  # no LLM: the top candidate is kept, but always below the review line
EXCERPT_FACTOR = 0.9  # found by the LLM in keyword lines, not confirmed by the scanner
ABSENT_CONFIDENCE = 0.8  # nothing anywhere: no label, no value of the type, no keyword line


@dataclass
class Decision:
    field: str
    value: Any = None
    confidence: float = 0.0
    how: str = "none"  # code | arithmetic | ink | llm | llm-excerpt | scanner-only | none
    candidate: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None
    problem: Optional[str] = None


@dataclass
class Extraction:
    result: ChangeOrder
    decisions: dict[str, Decision]
    arithmetic: Arithmetic
    llm_calls: int = 0
    prompt_tokens: int = 0  # rough, chars / 4


def _conf(x: Any, default: float = 0.5) -> float:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(f) else min(1.0, max(0.0, f))


def _display(v: Any) -> str:
    return v.isoformat() if isinstance(v, date) else repr(v)


def _from_candidate(f: str, c: Candidate, confidence: float, how: str) -> Decision:
    o = c.evidence
    value = c.value
    if f == "description":
        value = N.clean_text(value, limit=600)
    return Decision(f, value, round(confidence, 3), how, c.id, o.page, o.raw)


def _settle(f: str, s: Scan, arith: Arithmetic) -> Optional[Decision]:
    """Code's own decision, or None when the field needs judgement."""
    if f == "amount" and arith.confirmed and arith.amount is not None:
        d = _from_candidate(f, arith.amount, 0.8 if arith.sign_flipped else 0.97, "arithmetic")
        d.value = arith.amount_value
        if arith.sign_flipped:
            d.problem = "amount: sign taken from the contract-sum arithmetic, not from the text"
        return d
    cands = s.candidates.get(f) or []
    if not cands or not cands[0].labelled or f not in AUTO_FIELDS:
        return None
    top = cands[0]
    if top.score >= AUTO_SCORE and (len(cands) == 1 or top.score - cands[1].score >= AUTO_MARGIN):
        return _from_candidate(f, top, min(top.score, 0.95), "code")
    # "DATE: April 11, 2025" against "June 5, 2025" found only by its type: the label decides. A small
    # local model picked the completion date here (CO-01); there is nothing for it to judge.
    if f in LONE_LABEL_FIELDS and top.score >= LONE_LABEL_SCORE and not any(c.labelled for c in cands[1:]):
        return _from_candidate(f, top, top.score, "code")
    return None


_CO_NUMBER_SHAPE = re.compile(r"^(c\.?o\.?|p?co|cor|change order)\s*[#:.-]?\s*\d+[a-z]?$", re.I)  # 'CO-003', 'PCO 12'
_BARE_ROLES = {"owner", "the owner", "contractor", "the contractor", "client", "the client", "architect", "engineer"}


def _normalise(key: str, value: Any) -> tuple[Any, Optional[str]]:
    """Typed value for a field the LLM read from an excerpt, or (None, reason)."""
    if value is None:
        return None, None
    if key == "amount":
        v = N.money_with_direction(value)
        return (v, None) if v is not None else (None, f"amount '{value}' could not be read as money")
    if key == "date":
        d = N.parse_date(value)
        return (d, None) if d else (None, f"date '{value}' could not be parsed")
    if key == "schedule_impact_days":
        days = N.parse_days(value)
        return (days, None) if days is not None else (None, f"schedule impact '{value}' could not be read")
    if key == "change_order_number":
        return N.clean_change_order_number(value), None
    if key == "contract_number":
        if N.looks_like_address_or_phone(value):
            return None, f"contract_number '{value}' is an address or phone number, not a contract number"
        if _CO_NUMBER_SHAPE.match(str(value).strip()):
            return None, f"contract_number '{value}' is a change order number, not a contract number"
        return N.clean_identifier(value), None
    if key == "requested_by" and str(value).strip(" .:").lower() in _BARE_ROLES:
        return None, f"requested_by '{value}' is a role, not the name of who asked for the change"
    if key == "approval_status":
        status = N.approval(value)
        return (status, None) if status else (None, f"approval status '{value}' is not approved/pending/rejected")
    return N.clean_text(value, limit=600 if key == "description" else 300), None


def _value_in_quote(key: str, value: Any, quote: str) -> bool:
    if key == "amount":
        return number_in(quote, value)
    if key in ("contract_number", "change_order_number"):
        return str(value).lower() in quote.lower() or (key == "change_order_number" and N.words_to_int(quote) == N.words_to_int(value))
    return True


def _from_excerpt(f: str, a: dict, doc: Document, used_images: bool) -> Decision:
    """A value the LLM read from keyword lines: grounded like any quote, or dropped."""
    llm_conf = _conf(a.get("confidence"))
    value, problem = _normalise(f, a.get("value"))
    if problem:
        return Decision(f, None, 0.3, "llm-excerpt", problem=problem)
    if value is None:
        return Decision(f, None, round(min(llm_conf, 0.9) * 0.9, 3), "llm-excerpt")
    quote = (a.get("evidence") or "").strip()
    if f == "contract_number" and N.labelled_as_other_number(value, quote):
        return Decision(f, None, 0.3, "llm-excerpt", quote=quote,
                        problem=f"contract_number '{value}' is labelled as another number (project, bid, PO) in '{quote[:60]}'")
    factor = 1.0 if f == "approval_status" else EXCERPT_FACTOR
    if a.get("source") == "image":
        if not used_images:
            return Decision(f, None, 0.2, "llm-excerpt", quote=quote,
                            problem=f"{f}: model claimed it read the value from an image, but no images were sent")
        return Decision(f, value, round(llm_conf * factor * 0.85, 3), "llm-excerpt", quote=quote)
    match = locate(quote, [p.text for p in doc.pages])
    if not match.found:
        return Decision(f, None, 0.2, "llm-excerpt", quote=quote,
                        problem=f"{f}: the quoted evidence was not found in the document, so the value was dropped as a possible guess")
    if match.score < EXACT:
        factor *= 0.85
    quality = {p.number: p.quality for p in doc.pages}.get(match.page, 1.0)
    if quality < OCR_THRESHOLD:
        factor *= 0.9
    d = Decision(f, value, 0.0, "llm-excerpt", page=match.page, quote=quote)
    if not _value_in_quote(f, value, quote):
        d.problem = f"{f}: value {value} does not appear in its quoted evidence"
        factor *= 0.6
    d.confidence = round(llm_conf * factor, 3)
    return d


def _flag_unlabelled_pick(d: Decision, cands: list[Candidate]) -> None:
    """The model's answer is no labelled candidate, though a strongly labelled one was offered: a person looks.

    CO-04: "estimated duration ... (75) days" over "Contract Time will be ... ( 90 ) days", by ID or written out.
    """
    if d.value is None or d.problem or d.field not in LONE_LABEL_FIELDS + ("amount",):
        return
    labelled = [c for c in cands if c.labelled]
    strong = next((c for c in labelled if c.score >= LONE_LABEL_SCORE), None)
    if strong is None or any(_display(c.value) == _display(d.value) for c in labelled):
        return
    d.confidence = round(d.confidence * 0.5, 3)
    d.problem = f"{d.field}: model chose an unlabelled value ({_display(d.value)}) over the labelled {_display(strong.value)}"


Progress = Callable[[str, str], None]  # (step, what happened), for make run's live display


def _quiet(step: str, detail: str) -> None:
    pass


def extract(doc: Document, llm: Optional[Extractor] = None, today: Optional[date] = None,
            progress: Progress = _quiet) -> Extraction:
    s = scan(doc)
    found = sum(1 for f in FIELDS if s.candidates.get(f))
    progress("scan", f"{sum(len(s.candidates.get(f) or []) for f in FIELDS)} candidates, "
                     f"{found} of {len(FIELDS)} fields have at least one")
    arith = assign(s)
    if arith.holds or arith.fails:
        progress("arithmetic", "  ".join([*(["✓ " + "; ".join(arith.holds)] if arith.holds else []),
                                          *(["✗ " + "; ".join(arith.fails)] if arith.fails else [])]))
    else:
        progress("arithmetic", "no contract sums printed, nothing to check")
    decisions: dict[str, Decision] = {}
    for f in FIELDS:
        d = _settle(f, s, arith)
        if d:
            decisions[f] = d
    progress("code", f"{len(decisions)} of {len(FIELDS)} settled without an LLM"
                     + (f": {', '.join(decisions)}" if decisions else ""))
    if "amount" not in decisions:
        # Subtotal + markup + … = total, and that total is an amount candidate: the document's own sums agree.
        for b in breakdown.find([(p.number, p.text) for p in doc.pages]):
            if abs(sum(b.parts) - b.total) > 0.01:
                continue
            match = next((c for c in s.candidates.get("amount") or [] if abs(abs(c.value) - b.total) <= 0.01), None)
            if match is not None:
                decisions["amount"] = _from_candidate("amount", match, 0.9, "arithmetic")
                progress("arithmetic", f"✓ breakdown p{b.page}: " + " + ".join(f"{v:,.2f}" for v in b.parts)
                         + f" = {b.total:,.2f}")
                break
    if doc.kind == "pdf":
        ink = signatures.check(doc.path)
        if ink.status:
            decisions["approval_status"] = Decision("approval_status", ink.status, signatures.CONFIDENCE, "ink",
                                                    page=ink.page, quote=ink.summary)
        progress("ink", f"{ink.status or 'not decided'}: {ink.summary}" if ink.boxes else "no signature boxes found")
    if "approval_status" not in decisions:
        # No ink to read (pasted text, or no signature boxes found): an explicit statement such as
        # "fully executed" or "all parties have signed" is the evidence.
        stmt = next((c for c in s.candidates.get("approval_statement") or [] if c.labelled), None)
        if stmt is not None:
            decisions["approval_status"] = Decision("approval_status", "approved", 0.75, "code",
                                                    page=stmt.evidence.page, quote=stmt.evidence.raw)
    out = Extraction(None, decisions, arith)  # type: ignore[arg-type]

    # What is left: candidates to choose from, or keyword lines to read.
    choose: dict[str, list[Candidate]] = {}
    excerpts: list[str] = []  # fields to read from keyword lines
    for f in FIELDS:
        if f in decisions:
            continue
        cands = (s.candidates.get(f) or [])[:CANDIDATES_SHOWN]
        if cands and f != "approval_status":
            choose[f] = cands
        elif f != "description" and excerpt(doc, [f]):
            excerpts.append(f)
        else:
            decisions[f] = Decision(f, None, ABSENT_CONFIDENCE if f not in ("description", "approval_status") else 0.3)

    used_images = False
    if llm is None:
        progress("llm", "skipped (--no-llm): unsettled fields stay below the review line")
        for f, cands in choose.items():
            top = cands[0]
            decisions[f] = (_from_candidate(f, top, min(top.score, 0.95) * SCANNER_ONLY_FACTOR, "scanner-only")
                            if top.labelled else Decision(f, None, 0.5, "scanner-only"))
        for f in excerpts:
            decisions[f] = Decision(f, None, 0.3 if f in KEY_FIELDS + ("approval_status",) else 0.5, "none",
                                    problem=f"{f}: no candidate found; needs the LLM or a person")
    elif choose or excerpts:
        progress("llm", f"asking about {len(choose) + len(excerpts)} fields: {', '.join([*choose, *excerpts])} …")
        settled = {f: _display(d.value) for f, d in decisions.items() if d.value is not None}
        images = page_images(doc) if "approval_status" in excerpts else []
        try:
            reply, used_images = _ask(llm, out, settled, {f: [describe(c) for c in cs] for f, cs in choose.items()},
                                      excerpts, images, doc)
        except LLMError as err:
            # An unusable reply must not lose the document: every asked field falls back to the scanner,
            # below the review line, with "no answer from the model" as its reason.
            log.warning("LLM reply unusable, falling back to the scanner: %s", err)
            progress("llm-done", f"reply unusable after a retry; scanner fallback ({str(err)[:60]})")
            reply, used_images = {}, False
        answers = reply.get("fields") or {}
        second_look: list[str] = []
        for f, cands in choose.items():
            if not isinstance(answers.get(f), dict):
                # Left out of the reply: not the same as NONE. Keep the scanner's pick, below the review line.
                top = cands[0]
                decisions[f] = (_from_candidate(f, top, min(top.score, 0.95) * SCANNER_ONLY_FACTOR, "scanner-only")
                                if top.labelled else Decision(f, None, 0.5, "scanner-only"))
                decisions[f].problem = f"{f}: no answer from the model"
                continue
            a = answers[f]
            by_id = {c.id.upper(): c for c in cands}
            pick = (a.get("choice") or "").strip().upper()
            if pick in by_id:
                c = by_id[pick]
                conf = min(0.95, _conf(a.get("confidence")) * (0.75 + 0.25 * c.score))
                decisions[f] = _from_candidate(f, c, conf, "llm")
                if f == "requested_by" and N.looks_like_person(c.value) and any(
                        not N.looks_like_person(x.value) for x in cands):
                    decisions[f].confidence = round(conf * 0.7, 3)
                    decisions[f].problem = f"requested_by: model chose a person ({c.value}); the field wants the organisation"
            elif a.get("value") is not None and not pick:
                decisions[f] = _from_excerpt(f, a, doc, used_images)  # model wrote a value instead of picking
            else:
                problem = None if pick in ("NONE", "") else f"{f}: model chose '{pick}', which was not offered"
                decisions[f] = Decision(f, None, round(min(_conf(a.get("confidence")), 0.9) * 0.9, 3) if not problem else 0.3,
                                        "llm", problem=problem)
                if f != "description" and (f in KEY_FIELDS or any(c.labelled for c in cands) or problem):
                    if excerpt(doc, [f]):
                        second_look.append(f)
            _flag_unlabelled_pick(decisions[f], cands)
        for f in excerpts:
            if isinstance(answers.get(f), dict):
                decisions[f] = _from_excerpt(f, answers[f], doc, used_images)
            else:
                decisions[f] = Decision(f, None, 0.3, "llm-excerpt", problem=f"{f}: no answer from the model")
        if second_look:
            log.info("second look for %s", ", ".join(second_look))
            settled = {f: _display(d.value) for f, d in decisions.items() if d.value is not None}
            try:
                reply2, _ = _ask(llm, out, settled, {}, second_look, [], doc)
            except LLMError as err:
                log.warning("second look unusable: %s", err)
                reply2 = {}
            for f in second_look:
                d = _from_excerpt(f, (reply2.get("fields") or {}).get(f) or {}, doc, used_images=False)
                if d.value is not None or d.problem:
                    earlier = decisions[f].problem
                    _flag_unlabelled_pick(d, choose.get(f, []))
                    if earlier:  # keep why the first answer was not used
                        d.problem = f"{earlier}; {d.problem}" if d.problem else earlier
                    decisions[f] = d
        progress("llm-done", f"{out.llm_calls} call{'s' if out.llm_calls != 1 else ''}, ~{out.prompt_tokens} prompt tokens")
    else:
        progress("llm", "not needed: code settled everything")

    out.decisions = {f: decisions[f] for f in FIELDS}  # schema order, for --explain
    out.result = _finish(doc, s, arith, decisions, used_images, today)
    for f in FIELDS:
        d = decisions[f]
        log.info("%-21s %-12s %-5s p%-3s %s", f, d.how, d.candidate or "", d.page or "-", _display(d.value))
    return out


def _ask(llm: Extractor, out: Extraction, settled: dict, choose: dict, read: list[str], images: list,
         doc: Document) -> tuple[dict, bool]:
    user = prompt.message(settled, choose, read, excerpt(doc, read) if read else "", bool(images))
    out.llm_calls += 1
    out.prompt_tokens += (len(prompt.SYSTEM) + len(user)) // 4
    return llm.ask(prompt.SYSTEM, user, Answers, images, required=list(choose) + list(read))


def _finish(doc: Document, s: Scan, arith: Arithmetic, decisions: dict[str, Decision], used_images: bool,
            today: Optional[date]) -> ChangeOrder:
    reasons = [d.problem for d in decisions.values() if d.problem]
    values = {f: decisions[f].value for f in FIELDS}
    conf = {f: decisions[f].confidence for f in FIELDS}

    contract_date = next((c.value for c in s.candidates.get("contract_date") or [] if c.labelled), None)
    amount_d = decisions["amount"]
    amount_c = next((c for c in s.candidates.get("amount") or [] if c.id == amount_d.candidate), None)
    words = f"{amount_c.evidence.label} {amount_c.evidence.raw}" if amount_c else (amount_d.quote or "")
    ctx = Context(
        original_contract_sum=arith.sums.get("original_contract_sum"),
        previous_changes_total=arith.sums.get("previous_changes_total"),
        contract_sum_before=arith.sums.get("contract_sum_before"),
        contract_sum_after=arith.sums.get("contract_sum_after"),
        contract_date=contract_date,
        amount_breakdown=breakdown.for_amount([(p.number, p.text) for p in doc.pages], values.get("amount")),
        direction=N.direction_of(words) if not arith.sign_flipped else None,
    )
    for issue in check(values, ctx, today=today):
        reasons.append(issue.message)
        for f in issue.fields:
            conf[f] = conf.get(f, 0.5) * 0.5

    if (doc.kind == "pdf" and not used_images and values.get("approval_status") is not None
            and decisions["approval_status"].how != "ink"):  # ink is read from the rendered page
        if conf["approval_status"] > TEXT_ONLY_APPROVAL_CAP:
            conf["approval_status"] = TEXT_ONLY_APPROVAL_CAP
            reasons.append("approval_status: signatures are only visible in page images, which were not used")
    if values.get("approval_status") is None and not any(r.startswith("approval_status") for r in reasons):
        reasons.append("approval_status: not determined (signatures need the LLM with page images, or a person)")

    for key in KEY_FIELDS:
        if values.get(key) is None:
            reasons.append(f"{key} is missing")
    for k in (k for k in FIELDS if conf[k] < REVIEW_BELOW):
        if not any(r.startswith(k) for r in reasons):
            reasons.append(f"{k}: low confidence ({conf[k]:.2f})")

    result = {k: {"value": values[k], "confidence": round(conf[k], 2)} for k in FIELDS}
    result["needs_review"] = bool(reasons)
    result["review_reasons"] = reasons
    return ChangeOrder.model_validate(result)


def run(doc: Document, llm: Optional[Extractor] = None, today: Optional[date] = None) -> ChangeOrder:
    return extract(doc, llm, today).result
