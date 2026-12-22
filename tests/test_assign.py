"""Arithmetic picks the amount and sums that balance, but never overrules a clearly labelled amount."""
from co_extract import pdf_text
from co_extract.assign import assign
from co_extract.scanner import scan


def arith(tmp_path, text):
    p = tmp_path / "doc.txt"
    p.write_text(text)
    return assign(scan(pdf_text.load(p)))


def test_balancing_figure_wins_among_equally_weak_labels(tmp_path):
    a = arith(tmp_path, (
        "Contract sum prior to this change order:   $100,000.00\n"
        "ADD:   $4,000.00\n"
        "ADD:   $2,500.00\n"
        "New contract sum including this change order:   $102,500.00\n"))
    assert a.amount_value == 2500.0 and a.confirmed


def test_strong_label_is_not_swapped_for_a_number_that_happens_to_balance(tmp_path):
    a = arith(tmp_path, (
        "Amount of this change order:   $3,000.00\n"
        "Contract sum prior to this change order:   $100,000.00\n"
        "New contract sum including this change order:   $102,500.00\n"
        "Allowance used elsewhere:   $2,500.00\n"))
    assert a.amount_value == 3000.0 and not a.confirmed
    assert a.fails and "100,000.00 + 3,000.00 = 102,500.00" in a.fails[0]


def test_sign_comes_from_the_sums_when_the_text_does_not_say(tmp_path):
    a = arith(tmp_path, (
        "Contract sum will be increased/decreased by this change order:   $1,500.00\n"
        "Contract sum prior to this change order:   $50,000.00\n"
        "New contract sum including this change order:   $48,500.00\n"))
    assert a.amount_value == -1500.0 and a.sign_flipped and a.confirmed


def test_failure_is_reported_not_hidden(tmp_path):
    """A role with a candidate is never left empty to dodge a failing equation."""
    a = arith(tmp_path, (
        "Amount of this change order:   $1,000.00\n"
        "Contract sum prior to this change order:   $10,000.00\n"
        "New contract sum including this change order:   $12,000.00\n"))
    assert a.sums["contract_sum_after"] == 12000.0 and a.fails and not a.holds


def test_original_plus_previous_plus_amount_when_no_sum_before(tmp_path):
    a = arith(tmp_path, (
        "Original contract sum:   $200,000.00\n"
        "Net change by previous change orders:   $5,000.00\n"
        "Amount of this change order:   $7,000.00\n"
        "Revised contract amount:   $212,000.00\n"))
    assert a.confirmed and "200,000.00 + 5,000.00 + 7,000.00 = 212,000.00" in a.holds[0]
