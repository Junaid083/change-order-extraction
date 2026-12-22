"""make run: the step-by-step report. No real model is called; FakeLLM stands in."""
import io
import json

import pytest

from co_extract import pipeline, run
from tests.conftest import SAMPLES, FakeLLM, choice

PLAIN = run.Style(False)


def test_steps_in_order_and_json_saved(tmp_path):
    out = io.StringIO()
    row = run.process(SAMPLES / "CO-01.pdf", None, tmp_path, PLAIN, out)
    text = out.getvalue()
    steps = ["Read", "Scan", "Arithmetic", "Code", "Signatures", "LLM", "Checks", "Saved"]
    positions = [text.index(f"  {s} ") for s in steps]
    assert positions == sorted(positions)
    assert "skipped (--no-llm)" in text
    saved = json.loads((tmp_path / "CO-01.json").read_text())
    assert saved["amount"]["value"] == 1779
    assert row.score == (9, 9) and row.llm_calls == 0 and not row.error
    assert "  Signatures " in text and "3 blank" in text


def test_field_table_marks_matches_against_expected(tmp_path):
    out = io.StringIO()
    run.process(SAMPLES / "CO-04.pdf", None, tmp_path, PLAIN, out)
    lines = {ln.split()[0]: ln for ln in out.getvalue().splitlines() if ln.startswith("  ") and ln.split()}
    assert lines["amount"].rstrip().endswith("✓")
    assert lines["approval_status"].rstrip().endswith("✓") and "ink" in lines["approval_status"]


def test_llm_step_is_shown_with_its_cost(tmp_path):
    llm = FakeLLM({"requested_by": choice("R1")})
    out = io.StringIO()
    row = run.process(SAMPLES / "CO-01.pdf", llm, tmp_path, PLAIN, out)
    text = out.getvalue()
    assert "asking about" in text and "requested_by" in text
    assert "1 call, ~" in text
    assert row.llm_calls == 1 and row.tokens > 0


def test_a_bad_file_does_not_stop_the_rest(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "broken.pdf").write_bytes(b"not a pdf")
    (tmp_path / "in" / "CO-01.pdf").write_bytes((SAMPLES / "CO-01.pdf").read_bytes())
    out = io.StringIO()
    rows = [run.process(p, None, tmp_path / "out", PLAIN, out) for p in run.files_in(tmp_path / "in")]
    assert [r.name for r in rows] == ["CO-01", "broken"]
    assert rows[0].error is None and rows[1].error
    summary = io.StringIO()
    run.summary(rows, PLAIN, summary)
    assert "failed:" in summary.getvalue() and "9/9" in summary.getvalue()


def test_main_without_a_key_says_what_to_do(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    (tmp_path / "doc.pdf").write_bytes((SAMPLES / "CO-05.pdf").read_bytes())
    assert run.main(["doc.pdf"]) == 2
    assert "ARGS=--no-llm" in capsys.readouterr().err


def test_main_no_llm_writes_to_its_own_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "doc.pdf").write_bytes((SAMPLES / "CO-05.pdf").read_bytes())
    assert run.main(["--no-llm", "doc.pdf"]) == 0
    assert (tmp_path / "outputs/no-llm/doc.json").exists()
    assert not (tmp_path / "outputs/doc.json").exists()


def test_progress_is_optional():
    from co_extract import pdf_text
    e = pipeline.extract(pdf_text.load(SAMPLES / "CO-05.pdf"))  # no callback: still works
    assert e.result.amount.value == 1097.27


def test_new_layouts_run_end_to_end_without_an_llm(tmp_path):
    # samples/extra: layouts the rules were not built on. No crash, schema-valid JSON, signatures right.
    import jsonschema
    schema = json.loads((SAMPLES.parent / "schema/change_order.schema.json").read_text())
    expected = SAMPLES.parent / "tests/fixtures/expected_extra"
    rows = [run.process(p, None, tmp_path, PLAIN, io.StringIO(), expected=expected)
            for p in run.files_in(SAMPLES / "extra")]
    assert len(rows) == 5 and not any(r.error for r in rows)
    for r in rows:
        out = json.loads((tmp_path / f"{r.name}.json").read_text())
        jsonschema.validate(out, schema)
        want = json.loads((expected / f"{r.name}.json").read_text())["approval_status"]
        if r.name != "NS-04":  # pasted text: no ink to read
            assert out["approval_status"]["value"] == want, r.name


@pytest.mark.parametrize("folder", ["fresh", "fresh2"])
def test_fresh_layouts_run_end_to_end_without_an_llm(tmp_path, folder):
    # New-layout batches, each written before its first run. No crash and schema-valid JSON for every one.
    import jsonschema
    schema = json.loads((SAMPLES.parent / "schema/change_order.schema.json").read_text())
    rows = [run.process(p, None, tmp_path, PLAIN, io.StringIO(), expected=SAMPLES.parent / f"tests/fixtures/expected_{folder}")
            for p in run.files_in(SAMPLES / folder)]
    assert len(rows) == 5 and not any(r.error for r in rows)
    for r in rows:
        jsonschema.validate(json.loads((tmp_path / f"{r.name}.json").read_text()), schema)


def test_the_calibration_report_runs_on_the_committed_outputs(capsys):
    import runpy
    import sys
    sys.argv = ["calibration.py"]
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(SAMPLES.parent / "scripts/calibration.py"), run_name="__main__")
    assert done.value.code == 0 and "| 0.95 – 1.00 |" in capsys.readouterr().out
