"""PDF loading, the LLM client's fallbacks, the CLI contract and the published schema."""
import json
from pathlib import Path

import jsonschema
import openai
import pytest

from co_extract import cli, pdf_text
from co_extract.llm import LLMError, OpenAICompatible, Settings, parse_json
from co_extract.models import FIELDS
from co_extract.proposal import Answers
from conftest import FakeLLM, choice, value

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schema/change_order.schema.json").read_text())


# --- PDF loading ---------------------------------------------------------------------------------

def test_pdf_pages_and_quality():
    doc = pdf_text.load(ROOT / "samples/CO-04.pdf")
    assert len(doc.pages) == 13
    q = {p.number: p.quality for p in doc.pages}
    assert q[1] > 0.95  # clean AIA form
    assert min(q[4], q[6], q[8]) < pdf_text.OCR_THRESHOLD  # scanned PCO sheets ('Cl1ANC.E OADEA')


@pytest.mark.parametrize("name, page, label, value", [
    ("CO-04", 1, "in the amount of", "(18,542.00)"),        # value is a FreeText annotation
    ("CO-04", 1, "Change Order Number:", "1"),
    ("CO-02", 2, "New Contract Sum including this Change Order", "643,655.00"),
    ("CO-01", 1, "The Contract Sum will be increased by", "$1,779.00"),
    ("CO-06", 1, "Amount of this contract Change Order", "$77,583.00"),
])
def test_form_label_and_value_share_a_line(name, page, label, value):
    """Default PyMuPDF order splits labels from values on these forms; sort=True keeps them together."""
    doc = pdf_text.load(ROOT / f"samples/{name}.pdf")
    lines = doc.pages[page - 1].text.splitlines()
    assert any(label in line and value in line for line in lines)


def test_blank_page_has_no_text_source():
    doc = pdf_text.load(ROOT / "samples/CO-02.pdf")
    assert doc.pages[2].source == "none"  # page 3 only says "Attachments:"


def test_page_images_prefer_signature_pages():
    doc = pdf_text.load(ROOT / "samples/CO-04.pdf")
    chosen = [n for n, _ in pdf_text.page_images(doc)]
    assert len(chosen) == 4 and 1 in chosen


def test_pasted_text_is_one_page(tmp_path):
    p = tmp_path / "x.txt"
    p.write_text("Change Order No. 7\nAmount: $100.00")
    doc = pdf_text.load(p)
    assert doc.kind == "text" and len(doc.pages) == 1 and pdf_text.page_images(doc) == []


def test_text_quality_spots_ocr_noise():
    assert pdf_text.text_quality("The Contract Sum will be increased by $1,779.00") == 1.0
    assert pdf_text.text_quality("Cl1ANC.E OADEA f'\\EA5ON ~~;; --:--~!") < 0.5


# --- LLM client --------------------------------------------------------------------------------------

@pytest.mark.parametrize("reply", [
    '{"a": 1}', '```json\n{"a": 1}\n```', 'Here you go:\n{"a": 1}\nThanks',
])
def test_parse_json_tolerates_wrappers(reply):
    assert parse_json(reply) == {"a": 1}


def test_settings_need_a_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        Settings.from_env()


def test_settings_read_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "some-model")
    s = Settings.from_env()
    assert (s.base_url, s.model, s.vision) == ("https://example.invalid/v1", "some-model", "auto")


def _bad_request(msg):
    try:  # openai 3.x ships its own fork of httpx; 1.x/2.x use httpx
        import httpx2 as httpx
    except ImportError:
        import httpx
    resp = httpx.Response(400, request=httpx.Request("POST", "https://example.invalid/v1/chat/completions"))
    return openai.BadRequestError(msg, response=resp, body=None)


class _Reply:
    def __init__(self, text):
        self.choices = [type("C", (), {"message": type("M", (), {"content": text})()})()]


class _Completions:
    def __init__(self, script):
        self.script, self.requests = list(script), []

    def create(self, **kw):
        self.requests.append(kw)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return _Reply(step)


def _client(script, vision="auto"):
    c = OpenAICompatible(Settings("k", None, "m", vision))
    c.client = type("Client", (), {})()
    c.client.chat = type("Chat", (), {})()
    c.client.chat.completions = _Completions(script)
    return c


VALID = json.dumps({"fields": {"amount": choice("A1"), "date": value("2025-04-11", "DATE: April 11, 2025")}})


def ask(c, images=(), required=("amount",)):
    return c.ask("system", "user", Answers, images, required)


def test_falls_back_to_text_when_images_are_rejected():
    c = _client([_bad_request("image_url is not supported by this model"), VALID])
    out, used = ask(c, [(1, "AAAA")])
    assert out["fields"]["amount"]["choice"] == "A1" and used is False
    second = c.client.chat.completions.requests[1]["messages"][1]["content"]
    assert not any(part["type"] == "image_url" for part in second)


def test_falls_back_when_json_mode_is_unsupported():
    c = _client([_bad_request("response_format is not supported"), VALID])
    out, _ = ask(c)
    assert out["fields"]["date"]["value"] == "2025-04-11"
    assert "response_format" not in c.client.chat.completions.requests[1]


def test_retries_once_on_invalid_json_then_gives_up():
    assert ask(_client(["not json", VALID]))[0]["fields"]["amount"]["choice"] == "A1"
    with pytest.raises(LLMError):
        ask(_client(["not json", "still not"]))


def test_wrong_shape_is_sent_back_with_the_errors():
    bad = json.loads(VALID)
    bad["fields"]["amount"]["confidence"] = "high"  # not a number
    c = _client([json.dumps(bad), VALID])
    out, _ = ask(c)
    assert out["fields"]["amount"]["confidence"] == 0.9
    retry = c.client.chat.completions.requests[1]["messages"][-1]["content"]
    assert "fields.amount.confidence" in retry


def test_a_field_left_out_is_asked_for_again():
    c = _client([VALID, json.dumps({"fields": {"amount": choice("A1"), "date": choice("D1"), "project_name": choice("P1")}})])
    out, _ = ask(c, required=("amount", "project_name"))
    assert out["fields"]["project_name"]["choice"] == "P1"
    assert "project_name" in c.client.chat.completions.requests[1]["messages"][-1]["content"]


def test_shape_check_coerces_harmless_types():
    out = Answers.model_validate({"fields": {"change_order_number": {"choice": 1, "evidence": 7, "confidence": 1, "x": 0}}}).model_dump()
    assert out["fields"]["change_order_number"]["choice"] == "1" and out["fields"]["change_order_number"]["evidence"] == "7"


def test_confidence_outside_0_1_is_rejected():
    from co_extract.proposal import ValidationError
    with pytest.raises(ValidationError):
        Answers.model_validate({"fields": {"amount": {"choice": "A1", "confidence": 95}}})


def test_vision_off_sends_no_images():
    c = _client([VALID], vision="0")
    _, used = ask(c, [(1, "AAAA")])
    assert used is False


# --- CLI ----------------------------------------------------------------------------------------------

def test_cli_without_key_fails_cleanly(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert cli.main([str(ROOT / "samples/CO-01.pdf")]) == 2
    out, err = capsys.readouterr()
    assert out == "" and "LLM_API_KEY" in err


def test_cli_missing_file(monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", "k")
    assert cli.main(["does/not/exist.pdf"]) == 2
    assert capsys.readouterr().out == ""


def test_cli_prints_only_schema_valid_json(monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setattr(cli, "OpenAICompatible", lambda settings: FakeLLM({"date": choice("D1")}))
    assert cli.main([str(ROOT / "samples/CO-01.pdf")]) == 0
    out = json.loads(capsys.readouterr().out)
    jsonschema.validate(out, SCHEMA)


def test_cli_no_llm_needs_no_key_and_explains(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert cli.main(["--no-llm", "--explain", str(ROOT / "samples/CO-01.pdf")]) == 0
    out, err = capsys.readouterr()
    jsonschema.validate(json.loads(out), SCHEMA)
    assert "arithmetic" in err and "442,120.00 + 1,779.00 = 443,899.00" in err and "LLM calls: 0" in err


def test_dotenv_does_not_override_real_env(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("LLM_MODEL=from-file\n# comment\nLLM_BASE_URL='https://x.invalid'\n")
    monkeypatch.setenv("LLM_MODEL", "from-env")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    cli.load_dotenv(env)
    import os
    assert os.environ["LLM_MODEL"] == "from-env" and os.environ["LLM_BASE_URL"] == "https://x.invalid"
    monkeypatch.delenv("LLM_BASE_URL")


# --- schema ------------------------------------------------------------------------------------------

def test_schema_is_valid_and_matches_model():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    assert set(SCHEMA["required"]) == set(FIELDS) | {"needs_review", "review_reasons"}


@pytest.mark.parametrize("path", sorted((ROOT / "outputs").glob("*.json")), ids=lambda p: p.name)
def test_committed_outputs_match_schema(path):
    jsonschema.validate(json.loads(path.read_text()), SCHEMA)


def test_reply_cap_and_reasoning_are_sent_only_when_set(monkeypatch):
    plain = _client([VALID])
    ask(plain)
    sent = plain.client.chat.completions.requests[0]
    assert "max_tokens" not in sent and "reasoning_effort" not in sent  # real OpenAI models get no surprises

    local = _client([VALID])
    local.s.max_tokens, local.s.reasoning = 2000, "none"
    ask(local)
    sent = local.client.chat.completions.requests[0]
    assert sent["max_tokens"] == 2000 and sent["reasoning_effort"] == "none"

    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MAX_TOKENS", "abc")
    with pytest.raises(LLMError):
        Settings.from_env()
    monkeypatch.setenv("LLM_MAX_TOKENS", "1500")
    monkeypatch.setenv("LLM_REASONING", "None")
    s = Settings.from_env()
    assert s.max_tokens == 1500 and s.reasoning == "none"


def test_a_reply_missing_only_confidence_twice_keeps_its_answers():
    no_conf = json.dumps({"fields": {"amount": {"choice": "A1"}}})
    out, _ = ask(_client([no_conf, no_conf]))
    assert out["fields"]["amount"] == {**out["fields"]["amount"], "choice": "A1", "confidence": 0.5}


def test_a_reply_wrong_in_other_ways_still_fails_after_the_retry():
    bad = json.dumps({"fields": {"amount": {"choice": "A1", "confidence": 7}}})
    with pytest.raises(LLMError):
        ask(_client([bad, bad]))
