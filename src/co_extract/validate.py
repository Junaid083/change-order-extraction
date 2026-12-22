"""Business rules beyond types. Each failed rule names the fields it casts doubt on."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

# Money is compared to the cent, with half a cent of slack for float rounding.
CENTS = 0.005
MAX_AMOUNT = 1_000_000_000
MAX_DAYS = 3650
EARLIEST = date(1950, 1, 1)


@dataclass
class Issue:
    fields: tuple[str, ...]
    message: str


@dataclass
class Context:
    """Cross-check figures from the document. Only ones whose quote was found in the text get here."""

    original_contract_sum: Optional[float] = None
    previous_changes_total: Optional[float] = None
    contract_sum_before: Optional[float] = None
    contract_sum_after: Optional[float] = None
    amount_breakdown: tuple[float, ...] = ()
    contract_date: Optional[date] = None
    direction: Optional[str] = None  # "increase" / "decrease" from the words around the amount


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= CENTS


def _money(x: float) -> str:
    return f"{x:,.2f}"


def check(values: dict, ctx: Context, today: Optional[date] = None) -> list[Issue]:
    today = today or date.today()
    issues: list[Issue] = []
    amount = values.get("amount")
    d = values.get("date")

    # --- contract sum arithmetic -------------------------------------------------------------
    if amount is not None and ctx.contract_sum_before is not None and ctx.contract_sum_after is not None:
        expected = ctx.contract_sum_before + amount
        if not _close(expected, ctx.contract_sum_after):
            issues.append(Issue(("amount",), (
                f"contract sum does not add up: {_money(ctx.contract_sum_before)} + {_money(amount)} = "
                f"{_money(expected)}, but the document says {_money(ctx.contract_sum_after)}")))
    if None not in (ctx.original_contract_sum, ctx.previous_changes_total, ctx.contract_sum_before):
        expected = ctx.original_contract_sum + ctx.previous_changes_total
        if not _close(expected, ctx.contract_sum_before):
            issues.append(Issue(("amount",), (
                f"original sum {_money(ctx.original_contract_sum)} + previous changes "
                f"{_money(ctx.previous_changes_total)} = {_money(expected)}, but the document gives the "
                f"sum before this change as {_money(ctx.contract_sum_before)}")))
    if amount is not None and len(ctx.amount_breakdown) >= 2:
        total = sum(ctx.amount_breakdown)
        if not _close(total, amount):
            issues.append(Issue(("amount",), (
                f"the cost breakdown adds up to {_money(total)}, not the amount {_money(amount)}")))

    # --- amount sign and range ------------------------------------------------------------------
    if amount is not None:
        if ctx.direction == "decrease" and amount > 0:
            issues.append(Issue(("amount",), "the document says the contract decreases but the amount is positive"))
        if ctx.direction == "increase" and amount < 0:
            issues.append(Issue(("amount",), "the document says the contract increases but the amount is negative"))
        if abs(amount) > MAX_AMOUNT:
            issues.append(Issue(("amount",), f"amount {_money(amount)} is outside the plausible range"))
        base = ctx.contract_sum_before or ctx.original_contract_sum
        if base and abs(amount) > base:
            issues.append(Issue(("amount",), (
                f"amount {_money(amount)} is larger than the whole contract sum {_money(base)}")))

    # --- dates -------------------------------------------------------------------------------------
    if d is not None:
        if d < EARLIEST or d > today + timedelta(days=366):
            issues.append(Issue(("date",), f"date {d.isoformat()} is outside the plausible range"))
        if ctx.contract_date is not None and ctx.contract_date > d:
            issues.append(Issue(("date",), (
                f"contract date {ctx.contract_date.isoformat()} is after the change order date {d.isoformat()}")))

    # --- schedule -----------------------------------------------------------------------------------
    days = values.get("schedule_impact_days")
    if days is not None and abs(days) > MAX_DAYS:
        issues.append(Issue(("schedule_impact_days",), f"schedule impact of {days} days is outside the plausible range"))

    # --- identifiers and text ---------------------------------------------------------------------------
    for key, limit in (("change_order_number", 20), ("contract_number", 40)):
        v = values.get(key)
        if v is not None and (len(v) > limit or not any(c.isalnum() for c in v)):
            issues.append(Issue((key,), f"{key} '{v}' does not look like an identifier"))
    desc = values.get("description")
    if desc is not None and len(desc) < 10:
        issues.append(Issue(("description",), "description is too short to be useful"))

    return issues
