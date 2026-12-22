from datetime import date

from co_extract.validate import Context, check

TODAY = date(2026, 12, 19)


def messages(values, ctx):
    return [i.message for i in check(values, ctx, today=TODAY)]


def test_consistent_document_passes():
    # CO-01: 439,500 + 2,620 = 442,120; 442,120 + 1,779 = 443,899
    ctx = Context(439_500, 2_620, 442_120, 443_899, amount_breakdown=(1364, 425, 275, 1015, 95, -380, -775, -240),
                  contract_date=date(2024, 11, 6), direction="increase")
    assert messages({"amount": 1779.0, "date": date(2025, 4, 11), "description": "Replace valve boxes"}, ctx) == []


def test_contract_sum_that_does_not_add_up_is_flagged():
    # CO-02 prints 643,655.00 where 676,835.23 - 17,180.23 = 659,655.00
    issues = check({"amount": -17180.23}, Context(contract_sum_before=676_835.23, contract_sum_after=643_655.00), today=TODAY)
    assert len(issues) == 1 and issues[0].fields == ("amount",)
    assert "659,655.00" in issues[0].message and "643,655.00" in issues[0].message


def test_original_plus_previous_must_equal_sum_before():
    msgs = messages({"amount": 10.0}, Context(original_contract_sum=100, previous_changes_total=5, contract_sum_before=110))
    assert any("previous changes" in m for m in msgs)


def test_breakdown_that_does_not_add_up_is_flagged():
    # CO-06 email: subtotal 66,882 + markup 11,161 = 78,043, but total says 77,583
    msgs = messages({"amount": 77583.0}, Context(amount_breakdown=(66_882, 11_161)))
    assert msgs == ["the cost breakdown adds up to 78,043.00, not the amount 77,583.00"]


def test_single_breakdown_value_is_not_a_check():
    assert messages({"amount": 5.0}, Context(amount_breakdown=(7,))) == []


def test_sign_must_match_words():
    assert messages({"amount": 18542.0}, Context(direction="decrease"))
    assert messages({"amount": -1779.0}, Context(direction="increase"))
    assert not messages({"amount": -18542.0}, Context(direction="decrease"))


def test_amount_larger_than_contract_is_flagged():
    assert messages({"amount": 2_000_000.0}, Context(contract_sum_before=1_000_000))


def test_contract_date_after_change_order_date_is_flagged():
    # CO-01: contract dated Nov 6, 2025 but change order Apr 11, 2025
    msgs = messages({"date": date(2025, 4, 11)}, Context(contract_date=date(2025, 11, 6)))
    assert msgs == ["contract date 2025-11-06 is after the change order date 2025-04-11"]


def test_dates_out_of_range():
    assert messages({"date": date(1900, 1, 1)}, Context())
    assert messages({"date": date(2030, 1, 1)}, Context())
    assert not messages({"date": date(2026, 10, 16)}, Context())


def test_schedule_and_identifier_ranges():
    assert messages({"schedule_impact_days": 5000}, Context())
    assert not messages({"schedule_impact_days": -20}, Context())
    assert messages({"change_order_number": "x" * 30}, Context())
    assert messages({"contract_number": "---"}, Context())


def test_missing_values_skip_checks():
    assert messages({}, Context(contract_sum_before=1, contract_sum_after=5)) == []
