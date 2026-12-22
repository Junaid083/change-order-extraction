"""Candidate scanner on the six samples, checked against the hand-checked expected values."""
import json
from datetime import date
from pathlib import Path

import pytest
from rapidfuzz import fuzz

from co_extract import pdf_text
from co_extract.layout import load_layout
from co_extract.scanner import read_conum, read_money, read_name, scan, sheet

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [f"CO-0{i}" for i in range(1, 7)]
_cache = {}


def scanned(name):
    if name not in _cache:
        _cache[name] = scan(ROOT / "samples" / f"{name}.pdf")
    return _cache[name]


def expected(name):
    return json.loads((ROOT / "tests/fixtures/expected" / f"{name}.json").read_text())


def same(field, got, want):
    if isinstance(got, date):
        got = got.isoformat()
    if field in ("project_name", "requested_by"):
        return fuzz.token_set_ratio(str(got).lower(), str(want).lower()) >= 80
    if field == "amount":
        return abs(float(got) - float(want)) < 0.01
    return str(got).lower() == str(want).lower()


# Fields the scanner must rank first on every sample. requested_by is left to the LLM:
# who 'requested' a change is a judgement, so the scanner only has to offer the right party.
RANKED_FIRST = ("project_name", "contract_number", "change_order_number", "date", "amount", "schedule_impact_days")


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("field", RANKED_FIRST + ("requested_by",))
def test_expected_value_is_a_candidate(name, field):
    want = expected(name)[field]
    cands = scanned(name).candidates.get(field) or []
    values = [c.value for c in cands]
    if want is None:
        # Weak type-only candidates are fine (the LLM answers NONE to them); no label may point at a value.
        assert not any(c.labelled for c in cands), f"{field} should have no labelled candidates, got {values}"
    else:
        assert any(same(field, v, want) for v in values), f"{want!r} not in {values}"


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("field", RANKED_FIRST)
def test_expected_value_ranks_first(name, field):
    want = expected(name)[field]
    if want is None:
        pytest.skip("null expected; covered by the candidate test")
    best = scanned(name).best(field)
    assert best is not None and same(field, best.value, want), f"top is {best and best.value!r}, want {want!r}"


@pytest.mark.parametrize("name", SAMPLES)
def test_sheet_is_much_smaller_than_the_document(name):
    full = len(pdf_text.load(ROOT / "samples" / f"{name}.pdf").text)
    assert len(sheet(scanned(name))) < max(full / 2, 2000)


def test_co04_values_typed_as_annotations_are_found():
    assert scanned("CO-04").best("amount").value == -18542.0
    assert scanned("CO-04").best("change_order_number").value == "1"


def test_co04_section_header_tells_the_two_dates_apart():
    s = scanned("CO-04")
    assert s.best("date").value == date(2024, 5, 14)          # under CHANGE ORDER INFORMATION
    assert s.best("contract_date").value == date(2023, 8, 31)  # under CONTRACT INFORMATION


def test_co01_contract_date_is_a_separate_field():
    assert scanned("CO-01").best("contract_date").value == date(2025, 11, 6)
    assert date(2025, 11, 6) not in scanned("CO-01").values("date")


def test_co03_repeated_contract_number_is_merged_despite_leading_zeros():
    c = scanned("CO-03").best("contract_number")
    raws = {o.raw for o in c.occurrences}
    assert c.value == "009430" and len(c.occurrences) >= 3
    assert any("9430" in r and "009430" not in r for r in raws)  # attachments write 9430
    assert c.score > max(o.strength for o in c.occurrences)    # confirmed in several places


def test_co05_mid_sentence_change_order_mention_ranks_below_the_real_one():
    values = scanned("CO-05").values("change_order_number")
    assert values[0] == "2" and "1" in values  # 'Change order #1 didn't reflect WSST'


def test_co05_council_meeting_date_is_not_the_change_order_date():
    assert date(2025, 11, 10) not in scanned("CO-05").values("date")


def test_co06_number_word_becomes_digit():
    assert scanned("CO-06").best("change_order_number").value == "6"


def test_co02_na_contract_time_is_not_read_as_money():
    assert scanned("CO-02").values("contract_sum_before") == [676835.23]


def test_cross_check_sums_are_collected():
    s = scanned("CO-01")
    assert (s.best("original_contract_sum").value, s.best("previous_changes_total").value,
            s.best("contract_sum_before").value, s.best("contract_sum_after").value) == (439500, 2620, 442120, 443899)
    assert scanned("CO-02").best("contract_sum_after").value == 643655.00  # the wrong total, kept for the check


def test_descriptions_are_body_text_not_form_instructions():
    for name in SAMPLES:
        for c in scanned(name).candidates.get("description", []):
            assert "(Insert" not in c.value and "detailed description" not in c.value
    assert scanned("CO-05").best("description").value.startswith("Change order #1 didn't reflect WSST")
    assert scanned("CO-04").best("description").value.startswith("PCO-01 Scope of work")


def test_layout_splits_columns_on_one_line():
    line = load_layout(ROOT / "samples/CO-04.pdf")[0].lines[4]
    assert [s.text for s in line][-1] == "Change Order Number: 1"


@pytest.mark.parametrize("text, want", [("Between Dewees", None), ("SIX", "6"), ("__ 2", "2"), (": 02", "2"), ("#004", "4")])
def test_read_conum(text, want):
    assert read_conum(text) == want


@pytest.mark.parametrize("text, want", [("n/a", None), ("______n/a___________ Substantial", None), ("$_(17,180.23)__", -17180.23)])
def test_read_money(text, want):
    assert read_money(text) == want


@pytest.mark.parametrize("text, want", [
    ("SIGNATURE", None), ("(name and address)", None),
    ("RFB 2023-144 Plaza Building Chiller Replacement Contract For: $2,548,186.00", "RFB 2023-144 Plaza Building Chiller Replacement"),
    ("Bill Dewees <bill@deweesconstruction.com>", "Bill Dewees"),
])
def test_read_name(text, want):
    assert read_name(text) == want


def test_type_candidates_carry_their_neighbouring_text():
    """CO-06's contract sums have no label pattern; as type candidates they still come with their label text."""
    by_value = {c.value: c for c in scanned("CO-06").candidates["amount"]}
    assert "Prior to this Change" in by_value[4770887.88].evidence.label
    assert by_value[4770887.88].score < 0.5  # weak: type only


def test_unknown_labels_still_leave_the_values_on_the_list(tmp_path):
    """A layout with none of our label wordings: type candidates keep recall up."""
    p = tmp_path / "variant.txt"
    p.write_text(
        "Modification No. 4\nIssued: 3 March 2025\n"
        "Value of this modification:   $12,500.00\nRevised total:   $512,500.00\n"
        "Time extension granted: five (5) calendar days\n")
    s = scan(pdf_text.load(p))
    assert 12500.0 in s.values("amount") and 512500.0 in s.values("amount")
    assert date(2025, 3, 3) in s.values("date")
    assert 5 in s.values("schedule_impact_days")


def test_decrease_label_makes_the_amount_negative(tmp_path):
    p = tmp_path / "dec.txt"
    p.write_text("The Contract Sum will be decreased by $2,000.00\n")
    assert scan(pdf_text.load(p)).best("amount").value == -2000.0


def test_payment_terms_are_not_schedule_days():
    # CO-06 "Net payment 30 days": a local model took it as 30 days of schedule impact.
    from conftest import SAMPLES as SAMPLE_DIR
    assert not scan(SAMPLE_DIR / "CO-06.pdf").candidates.get("schedule_impact_days")
    co04 = scan(SAMPLE_DIR / "CO-04.pdf").candidates["schedule_impact_days"]
    assert not any("Pricing valid" in c.evidence.label for c in co04)


@pytest.mark.parametrize("name,org", [("CO-04", "ENDUR CONTRACTORS LLC"), ("CO-06", "DeWees Construction Inc."),
                                      ("CO-02", "Hoosier Pride Excavating Inc.")])
def test_organisations_rank_above_people_for_requested_by(name, org):
    from conftest import SAMPLES as SAMPLE_DIR
    assert scan(SAMPLE_DIR / f"{name}.pdf").best("requested_by").value == org


def test_a_garbled_label_value_is_replaced_by_a_clean_copy():
    # CO-03 p3 'CONTRACT TITLE: US 101, N OF SR 107 STI\\BILIZE SIDPE'; pages 1-2 print it cleanly, unlabelled.
    from conftest import SAMPLES as SAMPLE_DIR
    c = scan(SAMPLE_DIR / "CO-03.pdf").best("project_name")
    assert c.value == "US 101/N of SR 107 Stabilize Slope" and "BILIZE" in c.repaired_from


def test_clean_values_are_left_alone():
    from conftest import SAMPLES as SAMPLE_DIR
    for i in (1, 2, 4, 5, 6):
        assert scan(SAMPLE_DIR / f"CO-0{i}.pdf").best("project_name").repaired_from is None


@pytest.mark.parametrize("line,field,want", [
    ("Modification No.: 12", "change_order_number", "12"),
    ("Change Order:   CO-003", "change_order_number", "3"),
    ("C.O. No. 9", "change_order_number", "9"),
    ("Date Issued:  02/14/2025", "date", "2025-02-14"),
    ("Effective Date: March 9, 2024", "date", "2024-03-09"),
    ("Change Order Date:  December 18, 2025", "date", "2025-12-18"),
    ("Total Change Order Amount     $24,840.00", "amount", 24840.0),
    ("Contract Time: increased by 5 days", "schedule_impact_days", 5),
    ("Contract time:       no change", "schedule_impact_days", 0),
    ("Time Extension: 12 calendar days", "schedule_impact_days", 12),
    ("Initiated by:  Lakeview Unified School District", "requested_by", "Lakeview Unified School District"),
    ("Project Title:  North Bay Pump Station", "project_name", "North Bay Pump Station"),
    ("Agreement No.: AG-2231", "contract_number", "AG-2231"),
])
def test_standard_form_vocabulary(tmp_path, line, field, want):
    p = tmp_path / "form.txt"
    p.write_text(line + "\n")
    c = scan(p).best(field)
    assert c is not None and c.labelled
    got = c.value.isoformat() if hasattr(c.value, "isoformat") else c.value
    assert got == want


def test_a_total_contract_time_is_not_a_schedule_change(tmp_path):
    p = tmp_path / "form.txt"
    p.write_text("Contract Time:   120 calendar days\n")
    assert not any(c.labelled for c in scan(p).candidates.get("schedule_impact_days") or [])


def test_prior_to_this_change_is_not_the_amount_row(tmp_path):
    p = tmp_path / "form.txt"
    p.write_text("Contract Sum prior to this Change:    $500,000.00\nThis Change:    $12,000.00\n")
    labelled = [c.value for c in scan(p).candidates["amount"] if c.labelled]
    assert labelled == [12000.0]


@pytest.mark.parametrize("line,field,want", [
    ("2. AMENDMENT/MODIFICATION NO.  P00004", "change_order_number", "P00004"),
    ("Net Change:  $0.00", "amount", 0.0),
])
def test_letter_led_codes_and_a_zero_amount(tmp_path, line, field, want):
    p = tmp_path / "form.txt"
    p.write_text(line + "\n")
    assert scan(p).best(field).value == want


def test_net_change_by_previous_orders_is_not_the_amount(tmp_path):
    p = tmp_path / "form.txt"
    p.write_text("Net change by previous Change Orders:   $26,271.88\n")
    assert not any(c.labelled for c in scan(p).candidates.get("amount") or [])


def test_a_plain_description_label(tmp_path):
    p = tmp_path / "form.txt"
    p.write_text("Description: Replace two failed rooftop unit curbs.\n")
    assert scan(p).best("description").value.startswith("Replace two failed")


def test_a_credit_label_is_a_negative_amount(tmp_path):
    p = tmp_path / "email.txt"
    p.write_text("Credit: $1,150.00 (deduct)\n")
    assert scan(p).best("amount").value == -1150.0


@pytest.mark.parametrize("below,want", [("No. 5", "5"), ("# 12", "12"), ("Pinecrest Library", None)])
def test_a_change_order_title_with_the_number_below(tmp_path, below, want):
    p = tmp_path / "form.txt"
    p.write_text(f"CHANGE ORDER\n{below}\n")
    best = scan(p).best("change_order_number")
    assert (best.value if best else None) == want
