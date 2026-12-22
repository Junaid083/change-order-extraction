"""Prompts for the judge step. Kept short: code found the candidates, the model only decides.

Shape is enforced by proposal.py, IDs and quotes are checked by pipeline.py.
"""
from __future__ import annotations

SYSTEM = """You check a construction change order. Code has already found candidate values; you decide.
- Field with candidates: {"choice": "<ID>"}, or {"choice": "NONE"} if no candidate is THIS change order's value. Use only IDs shown.
- Field with excerpts: {"value": ..., "evidence": "<verbatim quote from the excerpt>"}, or {"value": null} if not stated. Never guess.
- Seen only in a page image (signature, tick, handwriting): "source": "image", describe it in evidence.
- Always add "confidence": your probability (0-1) that the answer is right; for NONE/null, that the field is truly absent.
Reply with one JSON object covering every field asked, nothing else. Shape:
{"fields": {"date": {"choice": "D1", "confidence": 0.9}, "contract_number": {"value": null, "evidence": null, "confidence": 0.8}}}"""

# One line per field, sent only for the fields being asked.
NOTES = {
    "project_name": "project name, no address",
    "contract_number": "a value labelled contract number; bid/RFB, project or PO numbers do not count",
    "change_order_number": "this change order's own number, not a PCO, request or earlier change order",
    "date": "the change order's own date, not the contract, meeting, letter, quote, completion or due date",
    "requested_by": "the organisation that initiated the change (ordering engineer/owner, or the contractor that proposed it), not a person's name; in a letter or email, the sender's organisation, not the addressee",
    "description": "what changes",
    "amount": "net change to the contract sum; negative for a decrease/deduct/credit",
    "schedule_impact_days": "days added (+) or removed (-) to contract time; 'unchanged' = 0; not mentioned = null",
    "approval_status": "approved (all required signatures present, or stated executed), pending (any required signature blank), rejected (only if stated)",
}


def message(decided: dict[str, str], choose: dict[str, list[str]], read: list[str], excerpt: str,
            has_images: bool) -> str:
    parts = []
    if decided:
        parts.append("Already settled by code (context only, do not answer):\n" +
                     "\n".join(f"  {k} = {v}" for k, v in decided.items()))
    if choose:
        block = ["Choose a candidate ID or NONE:"]
        for f, lines in choose.items():
            block.append(f"{f} ({NOTES[f]}):")
            block += [f"  {ln}" for ln in lines]
        parts.append("\n".join(block))
    if read:
        fields = "\n".join(f"  {f}: {NOTES[f]}" for f in read)
        parts.append(f"Answer these from the excerpt with a verbatim quote, or null:\n{fields}\nExcerpt:\n{excerpt}")
    if "approval_status" in read:
        parts.append("Page images follow: use them for signatures." if has_images else
                     "No page images: you cannot see signatures, so keep approval confidence low.")
    return "\n\n".join(parts)
