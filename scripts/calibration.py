"""Do the confidence scores mean something? Bucket every scored field by its confidence and count how
often it was right, and check that wrong values were sent to review.

usage: python scripts/calibration.py OUTPUT_DIR:EXPECTED_DIR [OUTPUT_DIR:EXPECTED_DIR ...]
default: the six samples plus the four new-layout batches in outputs/new_layouts/.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from co_extract.evaluate import same

FIELDS = ("project_name", "contract_number", "change_order_number", "date", "requested_by",
          "amount", "schedule_impact_days", "approval_status")
BUCKETS = [(0.95, 1.01, "0.95 – 1.00"), (0.85, 0.95, "0.85 – 0.95"), (0.70, 0.85, "0.70 – 0.85"),
           (0.50, 0.70, "0.50 – 0.70"), (0.00, 0.50, "below 0.50")]
DEFAULT = ["outputs:tests/fixtures/expected"] + [
    f"outputs/new_layouts:tests/fixtures/expected_{b}" for b in ("extra", "fresh", "fresh2", "fresh3")]


def rows(pairs: list[str]):
    """(field, confidence, right, document needs_review) for every scored field that has an expected file."""
    for pair in pairs:
        out_dir, exp_dir = (Path(p) for p in pair.split(":"))
        for exp_path in sorted(exp_dir.glob("*.json")):
            out_path = out_dir / exp_path.name
            if not out_path.exists():
                continue
            out, exp = json.loads(out_path.read_text()), json.loads(exp_path.read_text())
            for f in FIELDS:
                got = out[f]
                yield f, float(got["confidence"]), same(f, got["value"], exp.get(f)), bool(out["needs_review"])


def main(argv: list[str]) -> int:
    data = list(rows(argv or DEFAULT))
    if not data:
        print("no outputs found", file=sys.stderr)
        return 2
    print(f"{len(data)} fields\n")
    print("| confidence | fields | right | accuracy |\n|---|---|---|---|")
    for lo, hi, name in BUCKETS:
        b = [r for r in data if lo <= r[1] < hi]
        if b:
            right = sum(r[2] for r in b)
            print(f"| {name} | {len(b)} | {right} | {right / len(b):.0%} |")
    wrong = [r for r in data if not r[2]]
    caught = sum(1 for r in wrong if r[3])
    print(f"\nwrong values: {len(wrong)}; in a document flagged for review: {caught} "
          f"({caught / len(wrong):.0%})" if wrong else "\nwrong values: 0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
