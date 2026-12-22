"""Ink in signature boxes decides approval_status. Synthetic forms, so the rule is tested off the samples."""
import pymupdf
import pytest

from co_extract import signatures


def form(tmp_path, boxes, extra_page_blank=False):
    """boxes: list of (label, signed, note_above). Draws a ruled line, the label under it, a squiggle if signed."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "CHANGE ORDER No. 7", fontsize=14)
    for i, (label, signed, note) in enumerate(boxes):
        x, y = 72 + 170 * i, 400
        if note:
            page.insert_text((x, y - 60), note, fontsize=8)
        page.draw_line((x, y), (x + 150, y), width=0.8)
        page.insert_text((x, y + 10), label, fontsize=8)
        if signed:  # a handwritten-looking stroke above the line
            pts = [(x + 10 + 8 * k, y - 6 - (10 if k % 2 else 0)) for k in range(14)]
            page.draw_polyline(pts, color=(0, 0, 0.6), width=1.5)
    if extra_page_blank:  # an attached quote with its own empty signature line
        q = doc.new_page()
        q.draw_line((72, 300), (222, 300))
        q.insert_text((72, 310), "SIGNATURE", fontsize=8)
    path = tmp_path / "form.pdf"
    doc.save(path)
    return path


def test_all_signed_is_approved(tmp_path):
    c = signatures.check(form(tmp_path, [("SIGNATURE", True, None), ("SIGNATURE", True, None)]))
    assert c.status == "approved" and [b.state for b in c.boxes] == ["signed", "signed"]


def test_one_blank_is_pending(tmp_path):
    c = signatures.check(form(tmp_path, [("SIGNATURE", True, None), ("SIGNATURE", False, None)]))
    assert c.status == "pending" and "blank: SIGNATURE" in c.summary


def test_an_optional_box_left_blank_does_not_block_approval(tmp_path):
    c = signatures.check(form(tmp_path, [("SIGNATURE", True, None), ("SIGNATURE", False, "OTHER APPROVAL WHEN REQUIRED")]))
    assert c.status == "approved"
    assert [b.optional for b in c.boxes] == [False, True]


def test_a_typed_name_is_not_a_signature(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_line((72, 400), (222, 400))
    page.insert_text((80, 395), "John Smith", fontsize=10)  # printed, in the text layer
    page.insert_text((72, 410), "SIGNATURE", fontsize=8)
    path = tmp_path / "typed.pdf"
    doc.save(path)
    assert signatures.check(path).status == "pending"


def test_only_the_form_page_counts(tmp_path):
    # Two signed boxes on the form, one blank line on an attached quote: still approved.
    c = signatures.check(form(tmp_path, [("BY:", True, None), ("BY:", True, None)], extra_page_blank=True))
    assert c.status == "approved" and c.page == 1


def test_no_labels_decides_nothing(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 80), "Letter: please find the change order attached.")
    path = tmp_path / "letter.pdf"
    doc.save(path)
    assert signatures.check(path).status is None


def test_unreadable_file_decides_nothing(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    assert signatures.check(bad).status is None


def test_role_signature_labels_are_found(tmp_path):
    # 'Owner Signature' / 'Contractor Signature': the form's boxes, not an attached quote's blank line.
    path = form(tmp_path, [("Contractor Signature", True, None), ("Owner Signature", True, None)],
                extra_page_blank=True)
    c = signatures.check(path)
    assert c.status == "approved" and c.page == 1 and len(c.boxes) == 2


def test_a_role_under_a_signature_line_is_a_box_but_not_in_a_header(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Contractor", fontsize=9)  # header: no line above it
    page.draw_line((72, 400), (222, 400))
    page.insert_text((72, 410), "Resident Engineer", fontsize=8)  # under a signature line, blank
    path = tmp_path / "dot.pdf"
    doc.save(path)
    c = signatures.check(path)
    assert c.status == "pending" and [b.label for b in c.boxes] == ["Resident Engineer"]
