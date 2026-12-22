"""make eval: score outputs/*.json against the hand-checked values in tests/fixtures/expected/.

Exact match for identifiers, dates, numbers and status; fuzzy match for names, since
'Cheeney Landscaping, Inc' and 'Cheeney Landscaping, Inc.' are the same answer. The free-text
description is not scored.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from rapidfuzz import fuzz

FUZZY = ("project_name", "requested_by")
SCORED = (
    "project_name", "contract_number", "change_order_number", "date", "requested_by",
    "amount", "schedule_impact_days", "approval_status", "needs_review",
)


def same(key: str, got, want) -> bool:
    if want is None or got is None:
        return got is None and want is None
    if key == "amount":
        return abs(float(got) - float(want)) < 0.01
    if key in FUZZY:
        return fuzz.token_set_ratio(str(got).lower(), str(want).lower()) >= 80
    return str(got).strip().lower() == str(want).strip().lower()


def compare(output: dict, expected: dict) -> dict[str, tuple[bool, object, object]]:
    res = {}
    for key in SCORED:
        got = output.get(key)
        got = got.get("value") if isinstance(got, dict) else got
        res[key] = (same(key, got, expected.get(key)), got, expected.get(key))
    return res


def main(root: Path = Path(".")) -> int:
    exp_dir, out_dir = root / "tests/fixtures/expected", root / "outputs"
    total = right = 0
    for exp_path in sorted(exp_dir.glob("*.json")):
        out_path = out_dir / exp_path.name
        if not out_path.exists():
            print(f"{exp_path.stem}: no output yet (run make samples)")
            continue
        res = compare(json.loads(out_path.read_text()), json.loads(exp_path.read_text()))
        ok = sum(r[0] for r in res.values())
        total, right = total + len(res), right + ok
        print(f"{exp_path.stem}: {ok}/{len(res)}")
        for key, (good, got, want) in res.items():
            if not good:
                print(f"   ✗ {key}: got {got!r}, expected {want!r}")
    if total:
        print(f"\noverall: {right}/{total} = {right / total:.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
