"""Which PDF parser keeps a form label and its value on one line? Also timing.

Usage: pip install pdfplumber pypdf && python scripts/compare_parsers.py [samples_dir]
Results are recorded in docs/data-extraction.md.
"""
import re, sys, time, io, contextlib, logging
import pymupdf, pdfplumber, pypdf
logging.disable(logging.CRITICAL)
D = sys.argv[1] if len(sys.argv) > 1 else "samples"
CASES = {  # (file, page index): [(label, value)] that sit on one visual line in the PDF
 ("CO-01", 0): [("CHANGE ORDER NUMBER", "3"), ("will be increased by", "1,779.00"), ("DATE:", "April 11, 2025"),
                ("The original Contract Sum was", "439,500.00"), ("CONTRACT DATE:", "November 6, 2025")],
 ("CO-02", 1): [("Contract Sum prior to this Change Order", "676,835.23"), ("New Contract Sum including", "643,655.00"),
                ("CONTRACT CHANGE ORDER NO.:", "1"), ("DATE:", "10/16/2026")],
 ("CO-04", 0): [("Change Order Number:", "1"), ("Contract For:", "2,548,186.00"), ("in the amount of", "18,542.00"),
                ("prior to this Change Order was", "2,548,186.00"), ("(unchanged) by", "90"), ("Date:", "5/14/2024")],
 ("CO-05", 1): [("Amount of This Change:", "1,097.27"), ("Project Name:", "SR 530"), ("Date:", "11/5/2025"),
                ("Revised Contract Amount:", "162,855.57")],
 ("CO-06", 0): [("Amount of this contract Change Order", "77,583.00"), ("Contract Number:", "24-102"),
                ("Original contract Price", "4,744,616.00")],
}
def norm(s): return re.sub(r"\s+", " ", s).lower()
def m_fitz(p, i): return pymupdf.open(p)[i].get_text()
def m_fitz_sort(p, i): return pymupdf.open(p)[i].get_text(sort=True)
def m_fitz_lines(p, i):
    """Group words by baseline into visual lines (our own layout pass on PyMuPDF words)."""
    words = pymupdf.open(p)[i].get_text("words")
    lines = []
    for w in sorted(words, key=lambda w: (round(w[3]), w[0])):
        if lines and abs(lines[-1][0] - w[3]) < 3: lines[-1][1].append(w)
        else: lines.append([w[3], [w]])
    return "\n".join(" ".join(x[4] for x in sorted(ws, key=lambda w: w[0])) for _, ws in lines)
def m_plumber(p, i):
    with pdfplumber.open(p) as pdf: return pdf.pages[i].extract_text() or ""
def m_plumber_layout(p, i):
    with pdfplumber.open(p) as pdf: return pdf.pages[i].extract_text(layout=True) or ""
def m_pypdf(p, i):
    with contextlib.redirect_stderr(io.StringIO()): return pypdf.PdfReader(p).pages[i].extract_text() or ""
def m_pypdf_layout(p, i):
    with contextlib.redirect_stderr(io.StringIO()): return pypdf.PdfReader(p).pages[i].extract_text(extraction_mode="layout") or ""
METHODS = {"pymupdf (default)": m_fitz, "pymupdf sort=True": m_fitz_sort, "pymupdf words→lines": m_fitz_lines,
           "pdfplumber": m_plumber, "pdfplumber layout": m_plumber_layout, "pypdf": m_pypdf, "pypdf layout": m_pypdf_layout}
total = sum(len(v) for v in CASES.values())
for name, fn in METHODS.items():
    ok, t0, miss = 0, time.perf_counter(), []
    for (f, i), pairs in CASES.items():
        lines = [norm(l) for l in fn(f"{D}/{f}.pdf", i).splitlines()]
        for lab, val in pairs:
            if any(norm(lab) in l and norm(val) in l for l in lines): ok += 1
            else: miss.append(f"{f}:{lab[:18]}")
    ms = (time.perf_counter() - t0) * 1000
    print(f"{name:22} {ok:2}/{total} same-line  {ms:6.0f} ms   misses: {', '.join(miss[:4])}{' …' if len(miss)>4 else ''}")
