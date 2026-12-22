from co_extract.evidence import locate, number_in

PAGES = [
    "DATE: 10/14/19\nCONTRACT NO: 009430\n'Ibis change o:rcler provides ccmpensation for additional effort",
    "The Contract Sum prior to this Change Order was\n$_676,835.23__________",
]


def test_exact_quote_found_with_page():
    m = locate("CONTRACT NO: 009430", PAGES)
    assert m.found and m.score == 1.0 and m.page == 1


def test_whitespace_and_form_blanks_are_ignored():
    m = locate("Change Order was $ 676,835.23", PAGES)
    assert m.found and m.page == 2


def test_quote_with_ocr_errors_corrected_still_matches_fuzzily():
    # The model may 'fix' OCR noise in its quote; that should still count as found.
    m = locate("This change order provides compensation for additional effort", PAGES)
    assert m.found and m.score < 1.0


def test_invented_quote_is_not_found():
    assert not locate("Contract Number: GC-2025-003", PAGES).found


def test_empty_quote_is_not_found():
    assert not locate("", PAGES).found
    assert not locate(None, PAGES).found


def test_number_in_quote():
    assert number_in("The Contract Sum will be increased by $1,779.00", 1779)
    assert number_in("$_(17,180.23)___", -17180.23)
    assert number_in("$26,271 .88", 26271.88)
    assert not number_in("The Contract Sum will be increased by", 1779)
