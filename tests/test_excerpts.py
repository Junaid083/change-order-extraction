"""Keyword lines for fields with no candidates, and the layout used for pasted text and OCR pages."""
from pathlib import Path

from co_extract import pdf_text
from co_extract.excerpts import excerpt
from co_extract.layout import document_layout
from co_extract.pdf_text import Document, Page
from co_extract.scanner import Candidate, Occurrence, describe, scan
from co_extract.layout import Box

ROOT = Path(__file__).resolve().parents[1]


def test_excerpt_is_keyword_lines_with_page_marks():
    doc = pdf_text.load(ROOT / "samples/CO-04.pdf")
    text = excerpt(doc, ["approval_status"])
    assert "p1|" in text and "signature" in text.lower()
    assert len(text) < len(doc.text) / 4


def test_lines_wanted_by_several_fields_are_sent_once():
    doc = pdf_text.load(ROOT / "samples/CO-04.pdf")
    both = excerpt(doc, ["contract_number", "approval_status"])
    for line in set(both.splitlines()) - {"  …"}:
        assert both.splitlines().count(line) == 1 or line.strip() == "…"


def test_never_longer_than_the_whole_text(tmp_path):
    p = tmp_path / "short.txt"
    p.write_text("Contract No. 12\nOwner signature: ________\nApproved by: ________\n")
    doc = pdf_text.load(p)
    text = excerpt(doc, ["contract_number", "approval_status", "requested_by", "date"])
    assert text.count("p1|") == 3  # the whole (short) text, each line once


def test_nothing_relevant_in_a_long_document_gives_empty_excerpt(tmp_path):
    p = tmp_path / "x.txt"
    p.write_text("Hello world, nothing to see on this line.\n" * 60)  # over SHORT_DOC, no keyword
    assert excerpt(pdf_text.load(p), ["contract_number"]) == ""


def test_ocr_pages_are_scanned_from_their_ocr_text():
    """A page whose text came from OCR has no useful word boxes; its OCR text is laid out instead."""
    doc = pdf_text.load(ROOT / "samples/CO-01.pdf")
    doc.pages[1] = Page(2, "Change Order No.   9\nAmount of this change order:   $5.00\n", "ocr", 0.9)
    layout = document_layout(doc)
    assert layout[1].lines[0][0].text == "Change Order No."
    assert "9" in scan(doc).values("change_order_number")


def test_description_text_is_not_sent_twice():
    occ = Occurrence(1, "Description of change", "Add two stalls on level 2.", Box(0, 0, 1, 1), 0.9)
    line = describe(Candidate("S1", "description", "Add two stalls on level 2.", [occ]))
    assert line.count("Add two stalls") == 1
    occ2 = Occurrence(1, "in the amount of", "$ (18,542.00)", Box(0, 0, 1, 1), 0.9)
    assert '→ "$ (18,542.00)"' in describe(Candidate("A1", "amount", -18542.0, [occ2]))


def test_a_short_note_is_sent_whole_even_without_keywords(tmp_path):
    from co_extract import pdf_text
    from co_extract.excerpts import excerpt
    p = tmp_path / "note.txt"
    p.write_text("Quick note.\nCO 4 for the Lakeside Clubhouse: two outlets.\n")
    assert "Lakeside Clubhouse" in excerpt(pdf_text.load(p), ["project_name"])


def test_co_followed_by_a_number_is_a_change_order_keyword():
    import re
    from co_extract.excerpts import KEYWORDS
    assert re.search(KEYWORDS["change_order_number"], "CO 4 for the clubhouse", re.I)
