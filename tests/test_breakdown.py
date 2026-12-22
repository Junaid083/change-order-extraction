"""Cost breakdowns found in text, and only this change order's own one checked against the amount."""
from co_extract import breakdown, pdf_text
from conftest import SAMPLES


def pages(text):
    return [(1, text)]


def test_subtotal_markup_total():
    b = breakdown.find(pages("8. Subtotal $66,882.00\n9. MU $11,161.00\n10. TOTAL Cost - $77,583.00"))
    assert b == [breakdown.Breakdown(1, (66882.0, 11161.0), 77583.0)]


def test_several_additions_and_a_gap():
    text = "Subtotal 10,000.00\nOverhead 1,000.00\n(see note)\nProfit 500.00\nBond $115.00\nTotal $11,615.00"
    assert breakdown.find(pages(text))[0].parts == (10000.0, 1000.0, 500.0, 115.0)


def test_an_unrelated_line_ends_the_run():
    assert breakdown.find(pages("Subtotal $1,000.00\nConcrete $400.00\nTotal $1,400.00")) == []


def test_only_the_breakdown_of_this_amount_counts():
    text = "Quote A\nSubtotal $1,000.00\nTax $80.00\nTotal $1,080.00"
    assert breakdown.for_amount(pages(text), 1080) == (1000.0, 80.0)
    assert breakdown.for_amount(pages(text), 5000) == ()
    assert breakdown.for_amount(pages(text), None) == ()


def test_co06_email_breakdown_does_not_add_up():
    from co_extract.pipeline import extract
    e = extract(pdf_text.load(SAMPLES / "CO-06.pdf"), None)
    assert "the cost breakdown adds up to 78,043.00, not the amount 77,583.00" in e.result.review_reasons
    assert e.result.amount.value == 77583.0  # the value stays; a person looks


def test_no_false_breakdowns_in_the_other_samples():
    for i in (1, 2, 3, 4, 5):
        d = pdf_text.load(SAMPLES / f"CO-0{i}.pdf")
        assert breakdown.find([(p.number, p.text) for p in d.pages]) == []
