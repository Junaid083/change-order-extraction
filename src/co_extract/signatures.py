"""approval_status from ink, without a vision model.

A signature is ink where the form leaves room for one. For each signature label ("BY:", "SIGNATURE",
"Approved:", "ENDORSED BY:" …) the box around it is rendered, printed words (from the text layer) and
ruled lines are whited out, and what dark pixels remain are counted. Handwriting survives that; an empty
line does not.

- Boxes marked optional ("OTHER APPROVAL WHEN REQUIRED", "if applicable") do not count.
- Only the form's own signature block counts: the page with the most signature labels (earliest on a
  tie), so a blank line on an attached quote does not make a signed change order pending.
- Any required box blank → pending. Every required box signed → approved. Anything in between, or no
  labels at all → None, and the field goes to the LLM (with page images when the endpoint takes them).

Measured on the samples (ink share of the box): blank 0.000–0.0023, signed 0.0068–0.046.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

BLANK_BELOW = 0.003  # share of dark pixels left in a box: below this it is empty ...
SIGNED_ABOVE = 0.005  # ... above this it holds a signature; in between we do not decide
DARK = 140  # grey level (0-255) counted as ink
DPI = 100
CONFIDENCE = 0.8

_ANCHOR = re.compile(
    r"^\*?(by|signature|authorized signature.*|signature of approval|authorized signature of approval|"
    r"[a-z']+(\s[a-z']+)?\s+signature|"  # 'Owner Signature', 'Contractor Signature', "Architect's Signature"
    r"approved( by)?|accepted( by)?|recommended( by)?|endorsed by|approval recommended)\s*[:·.]?$",
    re.I,
)
# A role alone under a signature line ("Resident Engineer", "Contractor"): a box only when a drawn line sits
# right above it, so a role printed in a header is not mistaken for one.
_ROLE = re.compile(r"^((resident|project|district|state|city|county)\s+)?(engineer|contractor|owner|architect|"
                   r"contracting officer|inspector|manager)\s*:?$", re.I)
_OPTIONAL = re.compile(r"when required|if required|if applicable|optional", re.I)
_HAS_TEXT = re.compile(r"[A-Za-z]{2,}|\d")


@dataclass
class Box:
    page: int
    label: str
    ink: float
    optional: bool = False

    @property
    def state(self) -> str:
        if self.ink < BLANK_BELOW:
            return "blank"
        return "signed" if self.ink > SIGNED_ABOVE else "unclear"


@dataclass
class SignatureCheck:
    status: Optional[str] = None  # approved | pending | None (not decided)
    page: Optional[int] = None
    boxes: list[Box] = field(default_factory=list)

    @property
    def summary(self) -> str:
        req = [b for b in self.boxes if not b.optional]
        counts = {s: sum(b.state == s for b in req) for s in ("signed", "blank", "unclear")}
        parts = [f"{n} {s}" for s, n in counts.items() if n]
        blank = [b.label for b in req if b.state == "blank"]
        tail = f" (blank: {', '.join(blank)})" if blank else ""
        return f"p{self.page} signature boxes: {', '.join(parts) or 'none'}{tail}"


def _ink(page, rect, words) -> float:
    import pymupdf

    pix = page.get_pixmap(clip=rect, dpi=DPI, colorspace=pymupdf.csGRAY)
    w, h = pix.width, pix.height
    if not w or not h:
        return 0.0
    buf = bytearray(pix.samples)
    stride = pix.stride
    sx, sy = w / rect.width, h / rect.height
    for x0, y0, x1, y1, text, *_ in words:  # printed words are not ink
        if not _HAS_TEXT.search(text) or not rect.intersects((x0, y0, x1, y1)):
            continue
        a, b = max(int((x0 - rect.x0) * sx) - 1, 0), min(int((x1 - rect.x0) * sx) + 1, w)
        c, d = max(int((y0 - rect.y0) * sy) - 1, 0), min(int((y1 - rect.y0) * sy) + 1, h)
        for y in range(c, d):
            buf[y * stride + a : y * stride + b] = b"\xff" * (b - a)
    for y in range(h):  # ruled lines are not ink
        row = buf[y * stride : y * stride + w]
        if sum(v < DARK for v in row) > 0.45 * w:
            buf[y * stride : y * stride + w] = b"\xff" * w
    for x in range(w):
        if sum(buf[y * stride + x] < DARK for y in range(h)) > 0.6 * h:
            for y in range(h):
                buf[y * stride + x] = 255
    dark = sum(sum(v < DARK for v in buf[y * stride : y * stride + w]) for y in range(h))
    return dark / (w * h)


def _boxes(page) -> list[Box]:
    import pymupdf

    words = page.get_text("words")
    rules = [it[1:] for d in page.get_drawings() for it in d["items"]
             if it[0] == "l" and abs(it[1].y - it[2].y) < 1.5 and abs(it[2].x - it[1].x) > 60]
    found = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = " ".join(s["text"] for s in line["spans"]).strip()
            r = pymupdf.Rect(line["bbox"])
            under_rule = any(0 <= r.y0 - a.y <= 6 and min(a.x, b.x) - 5 <= r.x0 <= max(a.x, b.x) for a, b in rules)
            if not (_ANCHOR.match(text) or (_ROLE.match(text) and under_rule)):
                continue
            # Room for a signature: above the label (a line with SIGNATURE under it) and to its right ("BY: ____").
            region = pymupdf.Rect(r.x0 - 5, r.y0 - 26, r.x1 + 230, r.y1 + 3) & page.rect
            above = pymupdf.Rect(r.x0 - 40, r.y0 - 80, r.x1 + 200, r.y0)
            optional = bool(_OPTIONAL.search(" ".join(w[4] for w in words if above.intersects(w[:4]))))
            found.append(Box(page.number + 1, text.rstrip(":·. "), round(_ink(page, region, words), 4), optional))
    return found


def check(path) -> SignatureCheck:
    """Signature boxes of the form's signature page, and what they say about approval."""
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception:
        return SignatureCheck()
    pages = [b for b in (_boxes(p) for p in doc) if b]
    if not pages:
        return SignatureCheck()
    boxes = max(pages, key=lambda bs: (len(bs), -bs[0].page))
    out = SignatureCheck(page=boxes[0].page, boxes=boxes)
    required = [b for b in boxes if not b.optional]
    if not required:
        return out
    states = {b.state for b in required}
    if "blank" in states:
        out.status = "pending"
    elif states == {"signed"}:
        out.status = "approved"
    return out
