"""Choose the amount and the contract sums together, so that the document's own arithmetic picks them.

A change order usually prints the sums around the amount:

    original + previous changes = sum before      sum before + amount = sum after

Each of these figures can have several candidates (labelled ones, plus any money figure whose
neighbouring text reads like 'Revised contract amount'). We try the combinations and keep the one with
the best score, where an equation that holds earns a bonus and one that fails costs a penalty.

Two guards keep arithmetic from overruling the document:
- the amount's own score counts double, so a strongly labelled amount is never swapped for an
  unlabelled number just because that number happens to balance;
- a role with candidates is never left empty to dodge a failing equation: the failure is reported.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Optional

from co_extract.scanner import Candidate, Scan

CENTS = 0.005
EQUATION_BONUS = 0.5
EQUATION_PENALTY = 0.5
SIGN_FLIP_PENALTY = 0.3
ROLE_FROM_CONTEXT = 0.3  # score of a money figure whose neighbouring text names the role
TOP_AMOUNTS = 10
TOP_PER_ROLE = 3

ROLES = ("original_contract_sum", "previous_changes_total", "contract_sum_before", "contract_sum_after")
# Neighbouring text that names a role, checked in this order (a figure takes the first role it matches).
_ROLE_WORDS = [
    ("original_contract_sum", re.compile(r"\boriginal\b", re.I)),
    ("previous_changes_total", re.compile(r"\bprevious|previously authorized|prior change orders", re.I)),
    ("contract_sum_after", re.compile(r"\brevised\b|\bnew contract|including this|\bafter\b|adjusted contract", re.I)),
    ("contract_sum_before", re.compile(r"prior to this|\bbefore\b|current contract", re.I)),
]


@dataclass
class Option:
    value: float
    score: float
    candidate: Optional[Candidate]  # None when the figure was named only by its neighbouring text


@dataclass
class Arithmetic:
    amount: Optional[Candidate] = None
    amount_value: Optional[float] = None
    sign_flipped: bool = False
    sums: dict[str, Optional[float]] = field(default_factory=dict)
    holds: list[str] = field(default_factory=list)
    fails: list[str] = field(default_factory=list)

    @property
    def confirmed(self) -> bool:
        """The amount balances the sums printed around it."""
        return any(h.startswith("amount:") for h in self.holds)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= CENTS


def _m(x: float) -> str:
    return f"{x:,.2f}"


def role_options(scan: Scan) -> dict[str, list[Option]]:
    """Candidates for each contract-sum role: labelled ones first, then money figures named by their context."""
    out: dict[str, list[Option]] = {r: [] for r in ROLES}
    for r in ROLES:
        for c in (scan.candidates.get(r) or [])[:TOP_PER_ROLE]:
            out[r].append(Option(float(c.value), c.score, c))
    for c in scan.candidates.get("amount") or []:
        for o in c.occurrences:
            if o.via != "type":
                continue
            for r, words in _ROLE_WORDS:
                if words.search(o.label):
                    if not any(_close(x.value, c.value) for x in out[r]) and len(out[r]) < 2 * TOP_PER_ROLE:
                        out[r].append(Option(abs(float(c.value)) if r != "previous_changes_total" else float(c.value),
                                             ROLE_FROM_CONTEXT, None))
                    break
    return out


def _equations(amount: Optional[float], s: dict[str, Optional[float]]):
    """(name, holds) for every equation whose terms are all present."""
    o, p, b, a = (s.get(r) for r in ROLES)
    if amount is not None and b is not None and a is not None:
        yield f"amount: {_m(b)} + {_m(amount)} = {_m(a)}", _close(b + amount, a)
    elif amount is not None and None not in (o, p, a):
        yield f"amount: {_m(o)} + {_m(p)} + {_m(amount)} = {_m(a)}", _close(o + p + amount, a)
    if None not in (o, p, b):
        yield f"sums: {_m(o)} + {_m(p)} = {_m(b)}", _close(o + p, b)


def assign(scan: Scan) -> Arithmetic:
    roles = role_options(scan)
    amounts = (scan.candidates.get("amount") or [])[:TOP_AMOUNTS]
    amount_opts: list[tuple[Optional[Candidate], Optional[float], bool, float]] = [(None, None, False, 0.0)]
    for c in amounts:
        v = float(c.value)
        amount_opts.append((c, v, False, 2 * c.score))
        amount_opts.append((c, -v, True, 2 * c.score - SIGN_FLIP_PENALTY))
    # Only leave the amount empty when there is no candidate at all.
    if amounts:
        amount_opts = amount_opts[1:]
    role_choices = [roles[r] or [None] for r in ROLES]

    best: tuple[float, Arithmetic] | None = None
    for (cand, value, flipped, a_score), *picked in itertools.product(amount_opts, *role_choices):
        sums = {r: (opt.value if opt else None) for r, opt in zip(ROLES, picked)}
        score = a_score + 0.5 * sum(opt.score for opt in picked if opt)
        holds, fails = [], []
        for name, ok in _equations(value, sums):
            (holds if ok else fails).append(name)
            score += EQUATION_BONUS if ok else -EQUATION_PENALTY
        if best is None or score > best[0] + 1e-9:
            best = (score, Arithmetic(cand, value, flipped, sums, holds, fails))
    return best[1] if best else Arithmetic(sums={r: None for r in ROLES})
