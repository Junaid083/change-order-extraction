"""Read a change order into per-page text, with a quality score and optional OCR fallback."""
from __future__ import annotations

import base64
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

log = logging.getLogger(__name__)

# A page whose text layer scores below this is re-read with OCR when Tesseract is available.
OCR_THRESHOLD = 0.85
# Below this many characters a page is treated as having no text layer at all.
MIN_CHARS = 40

# A change order is a few pages. Anything far bigger is refused before it is read, so a 1,000-page upload
# cannot tie up memory or an LLM. Both limits can be raised with CO_MAX_PAGES / CO_MAX_MB.
MAX_PAGES = 50
MAX_MB = 25


class DocumentTooLarge(ValueError):
    """The file is over the page or size limit; nothing was extracted."""


def _limit(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


_ODD = set("~\\|{}^`·•¦¬")
_TOKEN = re.compile(r"\S+")
_LETTER_DIGIT_LETTER = re.compile(r"[A-Za-z][0-9][A-Za-z]")
_SIGNATURE_HINTS = re.compile(
    r"signature|signed|approved|approval|executed|accepted|\bby:|attest", re.I
)


@dataclass
class Page:
    number: int  # 1-based
    text: str
    source: str  # "text" (PDF text layer), "ocr" or "none"
    quality: float  # 0..1, share of tokens that look like real words or numbers


@dataclass
class Document:
    path: Path
    pages: list[Page] = field(default_factory=list)
    kind: str = "pdf"  # "pdf" or "text"

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.pages)


def text_quality(text: str) -> float:
    """Rough share of tokens that are not OCR noise such as 'Cl1ANC.E' or '~~;;'."""
    tokens = _TOKEN.findall(text)
    if not tokens:
        return 0.0
    bad = 0
    for t in tokens:
        if any(c in _ODD for c in t) or _LETTER_DIGIT_LETTER.search(t):
            bad += 1
        elif len(t) > 2 and not any(c.isalnum() for c in t):
            bad += 1  # runs of punctuation like '---~' or '.,..'
    return round(1 - bad / len(tokens), 3)


def tesseract_available() -> bool:
    if not shutil.which("tesseract"):
        return False
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return True


def _ocr_page(page: pymupdf.Page) -> str:
    import io

    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=300)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    return pytesseract.image_to_string(img)


def load(path: str | Path) -> Document:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    max_mb = _limit("CO_MAX_MB", MAX_MB)
    size_mb = path.stat().st_size / 1_048_576
    if size_mb > max_mb:
        raise DocumentTooLarge(f"{path.name} is {size_mb:.1f} MB; the limit is {max_mb} MB (CO_MAX_MB)")
    if path.suffix.lower() == ".pdf":
        return _load_pdf(path)
    # Anything else is treated as pasted text.
    text = path.read_text(encoding="utf-8", errors="replace")
    return Document(path, [Page(1, text, "text", text_quality(text))], kind="text")


def _load_pdf(path: Path) -> Document:
    doc = Document(path)
    can_ocr = tesseract_available()
    with pymupdf.open(path) as pdf:
        max_pages = _limit("CO_MAX_PAGES", MAX_PAGES)
        if pdf.page_count > max_pages:
            raise DocumentTooLarge(f"{path.name} has {pdf.page_count} pages; the limit is {max_pages} (CO_MAX_PAGES)")
        for i, page in enumerate(pdf):
            # sort=True rebuilds visual lines, so a form label and its value stay on one line
            # (default order put CO-04's values after all its labels). Also reads FreeText
            # annotations, which is where CO-04's typed-in values live.
            text = page.get_text(sort=True)
            source = "text" if len(text.strip()) >= MIN_CHARS else "none"
            quality = text_quality(text) if source == "text" else 0.0
            if can_ocr and quality < OCR_THRESHOLD:
                try:
                    ocr = _ocr_page(page)
                    q = text_quality(ocr)
                    if len(ocr.strip()) >= MIN_CHARS and q > quality:
                        log.info("page %d: OCR quality %.2f beats text layer %.2f", i + 1, q, quality)
                        text, source, quality = ocr, "ocr", q
                except Exception as e:  # OCR is a fallback; never fail the run on it
                    log.warning("page %d: OCR failed: %s", i + 1, e)
            elif quality < OCR_THRESHOLD:
                log.info("page %d: text quality %.2f and Tesseract not installed, keeping text layer", i + 1, quality)
            doc.pages.append(Page(i + 1, text, source, quality))
    return doc


def page_images(doc: Document, max_pages: int = 4, dpi: int = 110) -> list[tuple[int, str]]:
    """Base64 JPEGs of the pages most worth showing a vision model.

    Signatures, ticks and handwriting only exist in the image, so pages that mention signing or
    approval come first, then pages with no usable text, then the first pages.
    """
    if doc.kind != "pdf":
        return []
    ranked = sorted(
        doc.pages,
        key=lambda p: (
            not _SIGNATURE_HINTS.search(p.text),
            p.source != "none" and p.quality >= OCR_THRESHOLD,
            p.number,
        ),
    )
    chosen = sorted(p.number for p in ranked[:max_pages])
    out = []
    with pymupdf.open(doc.path) as pdf:
        for n in chosen:
            pix = pdf[n - 1].get_pixmap(dpi=dpi)
            out.append((n, base64.b64encode(pix.tobytes("jpeg", jpg_quality=75)).decode()))
    return out
