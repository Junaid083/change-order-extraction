"""Documents over the page or size limit are refused before they are read."""
import pymupdf
import pytest

from co_extract import cli, pdf_text


def _pdf(tmp_path, pages):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"page {i + 1}")
    path = tmp_path / f"doc{pages}.pdf"
    doc.save(path)
    return path


def test_a_pdf_over_the_page_limit_is_refused(tmp_path):
    with pytest.raises(pdf_text.DocumentTooLarge, match="51 pages; the limit is 50"):
        pdf_text.load(_pdf(tmp_path, 51))


def test_a_pdf_at_the_limit_is_read(tmp_path):
    assert len(pdf_text.load(_pdf(tmp_path, 50)).pages) == 50


def test_the_page_limit_can_be_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_MAX_PAGES", "3")
    with pytest.raises(pdf_text.DocumentTooLarge):
        pdf_text.load(_pdf(tmp_path, 4))


def test_a_bad_limit_value_falls_back_to_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_MAX_PAGES", "lots")
    assert len(pdf_text.load(_pdf(tmp_path, 5)).pages) == 5


def test_a_file_over_the_size_limit_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_MAX_MB", "1")
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * (1_048_576 + 10))
    with pytest.raises(pdf_text.DocumentTooLarge, match="limit is 1 MB"):
        pdf_text.load(big)


def test_the_cli_exits_2_with_a_clear_message(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("CO_MAX_PAGES", "2")
    assert cli.main(["--no-llm", str(_pdf(tmp_path, 3))]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "the limit is 2" in out.err
