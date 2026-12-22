"""The whole pipeline: what code settles, what the LLM is asked, and how its answers are checked."""
import json
from datetime import date
from pathlib import Path

import jsonschema
import pytest

from co_extract import pdf_text
from co_extract.pipeline import _normalise, extract, run
from conftest import FakeLLM, choice, value

TODAY = date(2026, 12, 20)
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schema/change_order.schema.json").read_text())
SAMPLES = [f"CO-0{i}" for i in range(1, 7)]


def as_json(result):
    out = result.model_dump(mode="json")
    jsonschema.validate(out, SCHEMA)  # every result must match the published schema
    return out


def load(name):
    return pdf_text.load(ROOT / "samples" / f"{name}.pdf")


def expected(name):
    return json.loads((ROOT / "tests/fixtures/expected" / f"{name}.json").read_text())


def _iso(v):
    return v.isoformat() if isinstance(v, date) else v


# --- what code settles on its own -----------------------------------------------------------------


@pytest.mark.parametrize("name", SAMPLES)
def test_fields_settled_by_code_are_right(name):
    e = extract(load(name), None, today=TODAY)
    as_json(e.result)
    settled = {f: d for f, d in e.decisions.items() if d.how in ("code", "arithmetic")}
    assert len(settled) >= 2
    for f, d in settled.items():
        want = expected(name)[f]
        assert (_iso(d.value) == want) or (f == "amount" and abs(d.value - want) < 0.01), (f, d.value, want)


@pytest.mark.parametrize("name", ["CO-01", "CO-03", "CO-04", "CO-05", "CO-06"])
def test_amount_is_confirmed_by_the_documents_own_sums(name):
    d = extract(load(name), None, today=TODAY).decisions["amount"]
    assert d.how == "arithmetic" and d.confidence == 0.97


def test_sums_that_do_not_add_up_flag_the_amount():
    out = as_json(run(load("CO-02"), None, today=TODAY))
    assert out["amount"]["value"] == -17180.23 and out["amount"]["confidence"] < 0.6
    assert any("contract sum does not add up" in r for r in out["review_reasons"])


def test_without_an_llm_nothing_unsettled_passes_review():
    for name in SAMPLES:
        e = extract(load(name), None, today=TODAY)
        for f, d in e.decisions.items():
            if d.how not in ("code", "arithmetic", "ink"):
                assert e.result.model_dump()[f]["confidence"] < 0.6, (name, f)
        assert e.result.needs_review and e.llm_calls == 0


# --- what the LLM is asked ---------------------------------------------------------------------------

CO01_ANSWERS = {
    "project_name": choice("P1"),
    "date": choice("D1"),
    "requested_by": choice("R1", 0.7),
    "description": choice("S1"),
    "contract_number": value(None, confidence=0.85),
    "approval_status": value("pending", "All BY and DATE lines are blank", source="image", confidence=0.85),
}


@pytest.fixture
def no_ink(monkeypatch):
    """The LLM's approval path, as for pasted text or a form whose signature labels the check cannot find."""
    from co_extract import signatures
    monkeypatch.setattr(signatures, "check", lambda path: signatures.SignatureCheck())


def test_llm_is_asked_only_what_code_could_not_settle(co01, no_ink):
    llm = FakeLLM(CO01_ANSWERS)
    e = extract(co01, llm, today=TODAY)
    out = as_json(e.result)
    assert e.llm_calls == 1
    call = llm.calls[0]
    assert "amount" not in call["asked"] and "change_order_number" not in call["asked"]
    assert "amount = 1779.0" in call["user"]  # settled values are given as context
    assert call["images"] >= 1  # signature pages, for approval
    assert out["approval_status"] == {"value": "pending", "confidence": 0.72}
    assert out["requested_by"]["value"] == "Cheeney Landscaping, Inc."
    # The contract date is after the change order date: the date is doubted, review needed.
    assert out["date"]["confidence"] < 0.6 and out["needs_review"]


def test_prompt_is_a_fraction_of_the_document():
    doc = load("CO-04")
    llm = FakeLLM()
    e = extract(doc, llm, today=TODAY)
    full_tokens = len(doc.text) // 4
    assert e.prompt_tokens < full_tokens / 3, (e.prompt_tokens, full_tokens)


def test_an_id_that_was_not_offered_is_rejected_and_gets_a_second_look():
    llm = FakeLLM({"date": lambda user, n: choice("D99") if n == 1 else value("2024-05-14", "5/14/2024", 0.8)})
    e = extract(load("CO-04"), llm, today=TODAY)
    assert e.llm_calls == 2 and llm.calls[1]["asked"] == ["date"]
    d = e.decisions["date"]
    assert d.value == date(2024, 5, 14) and d.how == "llm-excerpt" and d.confidence < 0.8
    assert "date: model chose 'D99', which was not offered" in e.result.review_reasons


def test_none_on_a_weak_type_only_candidate_means_null_without_a_second_call():
    llm = FakeLLM({"schedule_impact_days": choice("NONE", 0.8)})
    e = extract(load("CO-06"), llm, today=TODAY)
    assert e.result.schedule_impact_days.value is None and e.llm_calls == 1


def test_quote_that_is_not_in_the_document_is_dropped(co01):
    answers = dict(CO01_ANSWERS, contract_number=value("GC-2025-003", "Contract Number: GC-2025-003"))
    out = as_json(run(co01, FakeLLM(answers), today=TODAY))
    assert out["contract_number"] == {"value": None, "confidence": 0.2}
    assert any(r.startswith("contract_number: the quoted evidence was not found") for r in out["review_reasons"])


def test_image_claim_without_images_is_dropped(co01, no_ink):
    out = as_json(run(co01, FakeLLM(CO01_ANSWERS, accepts_images=False), today=TODAY))
    assert out["approval_status"]["value"] is None
    assert any("no images were sent" in r for r in out["review_reasons"])


def test_text_only_approval_is_capped(co01, no_ink):
    answers = dict(CO01_ANSWERS, approval_status=value("pending", "BY:", 0.9))
    out = as_json(run(co01, FakeLLM(answers, accepts_images=False), today=TODAY))
    assert out["approval_status"] == {"value": "pending", "confidence": 0.5}


def test_missing_answers_do_not_crash_and_need_review(co01):
    out = as_json(run(co01, FakeLLM({}), today=TODAY))
    assert out["needs_review"] and out["amount"]["value"] == 1779.0


# --- layouts we have never seen ---------------------------------------------------------------------

VARIANT = (
    "MODIFICATION REQUEST\n"
    "Modification No. 4\n"
    "Issued: 3 March 2025\n"
    "Contract value before this modification:   $500,000.00\n"
    "Value of this modification:   $12,500.00\n"
    "Revised total:   $512,500.00\n"
)


def test_unknown_labels_amount_is_picked_by_arithmetic(tmp_path):
    """No label we know: the amount is found by type and chosen because the sums balance."""
    p = tmp_path / "variant.txt"
    p.write_text(VARIANT)
    e = extract(pdf_text.load(p), None, today=TODAY)
    assert e.decisions["amount"].how == "arithmetic" and e.decisions["amount"].value == 12500.0
    assert e.result.change_order_number.value == "4"  # "Modification No." is standard (SF-30) vocabulary now


def test_unknown_labels_key_field_is_read_from_keyword_lines(tmp_path):
    p = tmp_path / "variant.txt"
    p.write_text(VARIANT)
    llm = FakeLLM({"change_order_number": value("4", "Modification No. 4", 0.9)})
    e = extract(pdf_text.load(p), llm, today=TODAY)
    assert e.result.change_order_number.value == "4"
    assert "Modification No. 4" in llm.calls[0]["user"]  # it was in the excerpt the model saw


def test_clean_pasted_text_needs_no_review(tmp_path):
    p = tmp_path / "co.txt"
    p.write_text(
        "Project: Riverside Library Renovation\nContract No. RL-2024-07\nChange Order No. 4\n"
        "Date: March 3, 2025\nRequested by: City of Riverside\n"
        "Description of change:\nAdd two accessible restroom stalls on level 2.\n\n"
        "Contract sum prior to this change order:   $500,000.00\n"
        "Amount of this change order:   $12,500.00\n"
        "New contract sum including this change order:   $512,500.00\n"
        "Contract time will be increased by 5 calendar days.\n"
        "Status: Approved and executed by owner on March 5, 2025.\n"
    )
    llm = FakeLLM({
        "project_name": choice("P1", 0.95),
        "date": choice("D1", 0.95),
        "requested_by": choice("R1", 0.95),
        "description": choice("S1", 0.95),
        "approval_status": value("approved", "Status: Approved and executed by owner on March 5, 2025.", 0.95),
    })
    e = extract(pdf_text.load(p), llm, today=TODAY)
    out = as_json(e.result)
    assert out["review_reasons"] == [] and out["needs_review"] is False
    assert out["amount"] == {"value": 12500.0, "confidence": 0.97}
    assert (out["contract_number"]["value"], out["change_order_number"]["value"], out["date"]["value"]) == ("RL-2024-07", "4", "2025-03-03")
    assert out["schedule_impact_days"]["value"] == 5


def test_a_field_left_out_of_the_reply_is_not_a_none(co01):
    llm = FakeLLM({k: v for k, v in CO01_ANSWERS.items() if k != "requested_by"})
    e = extract(co01, llm, today=TODAY)
    assert e.llm_calls == 1  # no second look
    assert e.decisions["requested_by"].how == "scanner-only" and e.result.requested_by.confidence < 0.6
    assert "requested_by: no answer from the model" in e.result.review_reasons


def test_a_lone_date_label_beats_dates_found_by_type(co01):
    # "DATE: April 11, 2025" (labelled, 0.8) vs "June 5, 2025" next to "Completion" (type only): no LLM needed.
    # A local 4B model picked the completion date when it was asked.
    llm = FakeLLM({"date": choice("D2")})
    e = extract(co01, llm, today=TODAY)
    assert e.decisions["date"].how == "code" and str(e.result.date.value) == "2025-04-11"
    assert "date" not in llm.calls[0]["asked"]


def test_free_text_is_not_settled_on_a_lone_label():
    # CO-03's only labelled title is a garbled text layer; it must still go to judgement.
    from conftest import SAMPLES as SAMPLE_DIR
    e = extract(pdf_text.load(SAMPLE_DIR / "CO-03.pdf"), None, today=TODAY)
    assert e.decisions["project_name"].how != "code"


def test_an_address_is_not_a_contract_number(co01):
    answers = dict(CO01_ANSWERS, contract_number=value("PO Box 602", "PO Box 602", 0.9))
    out = as_json(run(co01, FakeLLM(answers), today=TODAY))
    assert out["contract_number"]["value"] is None
    assert any("address or phone" in r for r in out["review_reasons"])


def test_a_missing_self_confidence_is_a_shape_error_so_the_model_is_asked_again():
    # A silent default (tried: 0.5) put every LLM field under the review line; asking once more is cheaper.
    from pydantic import ValidationError
    from co_extract.proposal import Answers
    with pytest.raises(ValidationError):
        Answers.model_validate({"fields": {"date": {"choice": "D1"}}})


def test_a_written_value_instead_of_a_choice_is_grounded(co01):
    answers = dict(CO01_ANSWERS, project_name=value("Ayres Natural Bridge Park Irrigation",
                                                    "Ayres Natural Bridge Park Irrigation", 0.9))
    out = as_json(run(co01, FakeLLM(answers), today=TODAY))
    assert out["project_name"]["value"] == "Ayres Natural Bridge Park Irrigation"
    invented = dict(CO01_ANSWERS, project_name=value("Lakeside Park", "Project: Lakeside Park", 0.9))
    out = as_json(run(co01, FakeLLM(invented), today=TODAY))
    assert out["project_name"]["value"] is None


def test_explain_lists_fields_in_schema_order(co01):
    from co_extract.models import FIELDS
    assert list(extract(co01, None, today=TODAY).decisions) == list(FIELDS)


def test_an_unlabelled_pick_over_a_strong_label_is_flagged():
    # CO-04: "estimated duration ... (75) days" chosen over "Contract Time will be ... ( 90 ) days".
    from conftest import SAMPLES as SAMPLE_DIR
    doc = pdf_text.load(SAMPLE_DIR / "CO-04.pdf")
    days = {c.value: c.id for c in __import__("co_extract.scanner", fromlist=["scan"]).scan(doc).candidates["schedule_impact_days"]}
    e = extract(doc, FakeLLM({"schedule_impact_days": choice(days[75])}), today=TODAY)
    d = e.decisions["schedule_impact_days"]
    assert d.value == 75 and d.confidence < 0.6
    assert any("unlabelled value (75) over the labelled 90" in r for r in e.result.review_reasons)


def test_a_person_picked_for_requested_by_is_flagged():
    from conftest import SAMPLES as SAMPLE_DIR
    from co_extract.scanner import scan as scan_doc
    doc = pdf_text.load(SAMPLE_DIR / "CO-06.pdf")
    sam = next(c.id for c in scan_doc(doc).candidates["requested_by"] if c.value == "Sam Miller")
    e = extract(doc, FakeLLM({"requested_by": choice(sam)}), today=TODAY)
    assert any("model chose a person (Sam Miller)" in r for r in e.result.review_reasons)


def test_a_project_number_is_not_a_contract_number(co01):
    answers = dict(CO01_ANSWERS, contract_number=value("IT24.7", "Project No:  IT24.7", 0.9))
    out = as_json(run(co01, FakeLLM(answers), today=TODAY))
    assert out["contract_number"]["value"] is None


def test_an_unlabelled_value_written_out_is_flagged_too():
    from conftest import SAMPLES as SAMPLE_DIR
    doc = pdf_text.load(SAMPLE_DIR / "CO-04.pdf")
    written = value("75", "seventy-five (75) days", 0.9)
    e = extract(doc, FakeLLM({"schedule_impact_days": written}), today=TODAY)
    assert e.decisions["schedule_impact_days"].value == 75
    assert any("unlabelled value (75) over the labelled 90" in r for r in e.result.review_reasons)


@pytest.mark.parametrize("name", SAMPLES)
def test_ink_decides_approval_without_the_llm(name):
    e = extract(load(name), None, today=TODAY)
    want = expected(name)["approval_status"]
    d = e.decisions["approval_status"]
    assert (d.how, d.value) == ("ink", want)
    assert e.result.approval_status.confidence == 0.8  # read from the page: no text-only cap


def test_approval_is_not_asked_when_ink_decided(co01):
    llm = FakeLLM(CO01_ANSWERS)
    extract(co01, llm, today=TODAY)
    assert "approval_status" not in llm.calls[0]["asked"] and llm.calls[0]["images"] == 0


def test_an_unusable_llm_reply_falls_back_instead_of_losing_the_document(co01):
    from co_extract.llm import LLMError

    class Broken(FakeLLM):
        def ask(self, *a, **k):
            self.calls.append({})
            raise LLMError("model reply still invalid after one retry")

    e = extract(co01, Broken(), today=TODAY)
    assert e.result.amount.value == 1779.0  # code-settled fields are kept
    assert e.decisions["requested_by"].how == "scanner-only" and e.result.needs_review
    assert "requested_by: no answer from the model" in e.result.review_reasons


def test_an_executed_statement_decides_approval_for_pasted_text(tmp_path):
    p = tmp_path / "email.txt"
    p.write_text("Attached is the fully executed Change Order No. 7.\nAmount:   $1,000.00\n")
    d = extract(pdf_text.load(p), None, today=TODAY).decisions["approval_status"]
    assert (d.value, d.how, d.confidence) == ("approved", "code", 0.75)


def test_a_breakdown_that_adds_up_confirms_the_amount(tmp_path):
    p = tmp_path / "co.txt"
    p.write_text("Change Order No. 2\nQuote total   $14,880.00\nSubtotal   $21,600.00\nOH&P 15%   $3,240.00\n"
                 "Total   $24,840.00\n")
    d = extract(pdf_text.load(p), None, today=TODAY).decisions["amount"]
    assert (d.value, d.how) == (24840.0, "arithmetic")


@pytest.mark.parametrize("role", ["Owner", "the Contractor"])
def test_a_bare_role_is_not_a_requester(role):
    value, reason = _normalise("requested_by", role)
    assert value is None and "role" in reason


def test_a_named_organisation_is_kept_as_requester():
    assert _normalise("requested_by", "Maple Grove Housing Partners")[0] == "Maple Grove Housing Partners"


@pytest.mark.parametrize("value", ["CO-003", "PCO 12", "C.O. #4"])
def test_a_change_order_number_is_not_a_contract_number(value):
    got, reason = _normalise("contract_number", value)
    assert got is None and "change order number" in reason


def test_a_real_contract_number_is_kept():
    assert _normalise("contract_number", "CO-2024-118")[0] == "CO-2024-118"
