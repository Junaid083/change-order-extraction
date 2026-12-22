from datetime import date

import pytest

from co_extract import normalize as N


@pytest.mark.parametrize("raw, want", [
    ("$1,779.00", 1779.0),
    ("(17,180.23)", -17180.23),          # CO-02: brackets mean negative
    ("$_(17,180.23)_________", -17180.23),
    ("$ 1,097.27", 1097.27),
    ("$26,271 .88", 26271.88),            # CO-06 OCR puts a space before the decimals
    ("780,000,00", 78000000.0),           # documented limitation: OCR comma for a decimal point is not guessed
    ("-$35,209.00", -35209.0),
    (1779, 1779.0),
    ("n/a", None),
    (None, None),
])
def test_parse_money(raw, want):
    assert N.parse_money(raw) == want


def test_money_with_direction_uses_words():
    assert N.money_with_direction("TOTAL DEDUCT $18,542.00") == -18542.0
    assert N.money_with_direction("The Contract Sum will be increased by $1,779.00") == 1779.0
    assert N.money_with_direction("(18,542.00)") == -18542.0


@pytest.mark.parametrize("raw, want", [
    ("April 11, 2025", date(2025, 4, 11)),
    ("DATE:  April 11, 2025", date(2025, 4, 11)),
    ("10/16/2026", date(2026, 10, 16)),
    ("10/14/19", date(2019, 10, 14)),     # CO-03 two-digit year
    ("5/14/24", date(2024, 5, 14)),
    ("Thursday, April 3, 2025", date(2025, 4, 3)),
    ("Sep 26, 2024", date(2024, 9, 26)),
    ("2024-09-27", date(2024, 9, 27)),
    ("October I 0, 2019", None),          # OCR garbage: no guess
    ("13/45/2020", None),
])
def test_parse_date(raw, want):
    assert N.parse_date(raw) == want


@pytest.mark.parametrize("raw, want", [
    ("SIX", 6), ("Twenty (20)", 20), ("( 90 )", 90), ("02", 2), ("twenty-one", 21), ("abc", None),
])
def test_words_to_int(raw, want):
    assert N.words_to_int(raw) == want


@pytest.mark.parametrize("raw, want", [
    ("The Contract Time will be unchanged", 0),
    ("Twenty (20) working days are added", 20),
    ("decreased by (5) days", -5),
    ("Net increased/decreased resulting from this Change Order __0__ Days", 0),
    ("not stated anywhere", None),
])
def test_parse_days(raw, want):
    assert N.parse_days(raw) == want


@pytest.mark.parametrize("raw, want", [
    ("SIX", "6"), ("CO-003", "3"), ("02", "2"), ("Change Order# 3", "3"), ("CO #12", "12"), ("3A", "3A"), (None, None),
])
def test_change_order_number(raw, want):
    assert N.clean_change_order_number(raw) == want


def test_contract_number_keeps_leading_zeros():
    assert N.clean_identifier(" 009430 ") == "009430"


@pytest.mark.parametrize("raw, want", [
    ("approved", "approved"), ("Executed", "approved"), ("partially signed", "pending"),
    ("rejected", "rejected"), ("maybe", None), (None, None),
])
def test_approval(raw, want):
    assert N.approval(raw) == want


def test_direction_of_template_with_both_words_is_unknown():
    # CO-02's form prints "increased/decreased" and strikes one out; text alone can't tell which.
    assert N.direction_of("Contract Sum will be increased/decreased by") is None
    assert N.direction_of("will be decreased by") == "decrease"


@pytest.mark.parametrize("raw,bad", [
    ("PO Box 602", True), ("P.O. Box 12", True), ("(253) 555-0100", True), ("1200 Main St", True),
    ("Suite 400", True), ("009430", False), ("24-102", False), ("RL-2024-07", False), ("NHPP-0101(383)", False),
])
def test_addresses_and_phones_are_not_identifiers(raw, bad):
    assert N.looks_like_address_or_phone(raw) is bad


@pytest.mark.parametrize("raw,person", [
    ("Frank T. Lopez, Assistant Director – Facilities Management", True), ("Sam Miller", True),
    ("Tim Beyer, District 1", True), ("Hoosier Pride Excavating Inc.", False), ("ENDUR CONTRACTORS LLC", False),
    ("Engineer", False), ("Converse County", False), ("Cannon Construction", False), ("Deweese", False),
    ("Miller Brothers", False), ("Smith & Sons", False), ("Johnson Electric", False),
])
def test_people_and_organisations(raw, person):
    assert N.looks_like_person(raw) is person


@pytest.mark.parametrize("value,evidence,other", [
    ("IT24.7", "Project No:  IT24.7", True), ("RFB 2023-144", "RFB 2023-144", True),
    ("4471", "PO # 4471", True), ("009430", "Contract No. 009430", False), ("24-102", "24-102", False),
])
def test_numbers_labelled_as_something_else(value, evidence, other):
    assert N.labelled_as_other_number(value, evidence) is other
