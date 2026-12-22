# Data extraction: what we tried, what worked, what we dropped

The record behind the pipeline: every step, the tool used, the number it produced, and what was dropped
and why. Measured 19–21 Dec 2026. Scores count 9 fields per document (`make eval`, `make run`); the
description is not scored.

## Results at a glance

Final run, 22 Dec 2026. Fields right out of 9 per document.

| Set | What it is | No LLM | Local `qwen3:4b`, text only |
|---|---|---|---|
| `samples/` CO-01…06 | the six task samples; **every rule was built on these** | 53/54 (98%) | 54/54 (100%) |
| `samples/extra/` NS-01…05 | new layouts; first run 18/45 and 26/36 (+1 crash), then fixed | 33/45 (73%) | 41/45 (91%) |
| `samples/fresh/` NS-06…10 | first run 26/45 and 36/45, then fixed in rounds 3 and 4 | 30/45 (67%) | 42/45 (93%) |
| `samples/fresh2/` NS-11…15 | first run **38/45 (84%)** unseen; then fixed in round 4 | 35/45 (78%) | 42/45 (93%) |
| `samples/fresh3/` NS-16…18 | complete / three fields missing / a four-field note; first run | 21/27 (78%) | **25/27 (93%)**, then 26/27 after round 5 |

**The honest number for unseen documents is NS-11…15's first run: 84%** (38/40 values right). Every
batch has been used for fixes after its first run, so the 91–93% rows are no longer unseen. Most
remaining misses are `needs_review` on documents with no "Description" label (emails, letters, SF-30).

## The pipeline, step by step

```
PDF → 1 text → 2 OCR (if needed) → 4 candidates → 5 arithmetic → 6 code settles → 7 signatures
    → 8 breakdown → 9 LLM judges the rest → 10 checks → JSON
```

### 1. Getting text out of the PDF

| | |
|---|---|
| **Used** | PyMuPDF, `get_text(sort=True)` for text; words with boxes for the layout |
| **Test** | 22 label → value pairs that sit on one visual line: does the parser keep them together? (`scripts/compare_parsers.py`) |
| **Result** | PyMuPDF sorted: 22/22 in 59 ms. It also reads FreeText annotations, where CO-04's values live |

| Dropped | Score | Why |
|---|---|---|
| PyMuPDF default order | 5/22 | labels first, values later in the stream |
| pdfplumber (`layout=True`) | 12/22 | ignores annotations: CO-04's amount is missing, not misplaced |
| pypdf (`layout` mode) | 10–12/22 | same annotation gap |
| pdftotext, Camelot, Tabula | not run | system installs / Java; PyMuPDF already 22/22 |
| Docling, Marker, Unstructured | not run | heavy ML models for layouts these forms don't need |
| Textract, Azure Document Intelligence | not run | paid cloud; the task runs on the reviewer's own LLM key |

### 2. OCR

| | |
|---|---|
| **Used** | Text-quality score per page (share of tokens that are not noise like `Cl1ANC.E`); below 0.85, Tesseract re-reads the page if installed |
| **Result** | All six samples have a text layer (CO-03 is a scan with Acrobat OCR). Clean pages score ≥ 0.95 |
| **Dropped** | OCR on every page: slow, and worse than a good text layer |
| **Open** | Word-like OCR errors (`Cbntractor`) score as clean; fuzzy evidence matching covers them. Tesseract is optional and not installed here, so no scan without a text layer was tested |

### 3. How much text the LLM gets

| Option | Result | Kept? |
|---|---|---|
| Whole document, cut at 60k characters | ~20,000 tokens for six docs; long bundles lose the tail | Dropped |
| One call per page | N calls; a page alone misleads (CO-04 p4 shows only "PCO-02, $6,821") | Dropped |
| Pages chosen by field labels, their full text sent | 14,056 → 7,540 tokens (−46%), but **silently dropped CO-06's email page**, the one with the breakdown error | Dropped |
| **Candidates + keyword lines** (steps 4–9) | ~4,100 tokens for all six; every page is scanned, nothing is dropped | **Kept** |

### 4. Candidates (`scanner.py`, `layout.py`)

| | |
|---|---|
| **Used** | Words → lines → segments (an 18 pt gap splits form columns). Label patterns with a strength per field ("Amount of this Change" 0.95, "ADD:" 0.6). Every money figure, date and "N days" is also a candidate by **type** (0.15, or 0.25 with a typical word beside it), carrying its neighbouring text |
| **Merge** | Same normalised value = one candidate (`009430` = `9430`); +0.05 per extra place, up to +0.15 |
| **Result (samples)** | Expected value among the candidates 42/42; ranked first 40/42; candidate sheet 3–10× smaller than the text |

Problems found and fixed:

| Problem | Example | Fix |
|---|---|---|
| Label cut ate part of a value | "…Chiller **Replacement** Contract For:" | inline label = at most 2 words before the colon |
| Same label, two meanings | CO-04 `Date:` under contract vs change-order header | the section header decides |
| Repetition beat the right value | CO-04 letters repeat "DATE: April 4, 2024" | section strength beats the repetition bonus |
| Unrelated dates and days | CO-05 "COUNCIL MEETING DATE"; CO-06 "Net payment 30 days" | skip lists by neighbouring words (meeting, bid, completion…; payment, pricing, valid…) |
| Earlier change order mentioned | CO-05 "Change order #1 didn't reflect…" | a label mid-sentence counts at half strength |
| A label read as a value | CO-02 "n/a" line took the 0 below | a segment that is itself a label is never a value |
| Garbled text layer | CO-03 `STI\BILIZE SIDPE` | a garbled value (quality < 1) is replaced by a clean copy elsewhere (fuzzy ratio ≥ 80, similar length) |
| People ranked over organisations | CO-04 "Frank T. Lopez", CO-06 "Sam Miller" | `requested_by` is an organisation: names that look like people rank 0.3 lower |

Dropped: a regex template per layout (invoice2data style), which breaks on every new layout.

### 5. Arithmetic (`assign.py`)

| | |
|---|---|
| **Used** | Try amount candidates (and their sign) with the contract-sum candidates; keep the set where before + amount = after and original + previous (+ amount) = before/after |
| **Guards** | the amount's own score counts double, so a strong label is never swapped for a number that merely balances; a failing equation is reported, not hidden |
| **Result** | 5 of 6 sample amounts confirmed by the document's own sums; CO-02's printed sum is wrong and flagged. New set: NS-01 and NS-03 confirmed, including a credit in parentheses |

### 6. Code settles what it can prove (`pipeline.py`)

| Rule | Fields | Confidence |
|---|---|---|
| Amount balances the sums | amount | 0.97 (0.8 if the sign came from the sums) |
| Top candidate labelled, ≥ 0.85, ≥ 0.15 ahead | project, contract no., CO no., date, amount, days | its score |
| Only labelled candidate, ≥ 0.8, rivals found by type only | typed fields only: date, days, CO no., contract no. | 0.8 |

Result: 22 fields settled by code on the samples, 22 right.
Dropped: the lone-label rule for free text, because CO-03's only labelled title was the garbled one.

### 7. Signatures, from ink (`signatures.py`)

| | |
|---|---|
| **Used** | For each signature label ("BY:", "SIGNATURE", "Owner Signature", "Approved:" …) render the box around it, white out printed words and ruled lines, count the dark pixels left |
| **Rules** | optional boxes ("when required") don't count; only the page with the most signature labels counts (an attached quote's blank line doesn't); any required box blank → pending, all signed → approved, otherwise the LLM decides |
| **Result** | samples 6/6, new set 4/4 (NS-04 is text); ~0.1 s per document; no model |
| **Measured** | ink share: blank 0.000–0.0023, signed 0.0068–0.046 |
| **Dropped** | a vision model for signatures: costly per page, and the text-only local model said "approved" for all six samples |
| **Open** | boxes labelled only by a role ("PROJECT ENGINEER") are not found; CO-03's approval rests on the one box that is |

### 8. Cost breakdown (`breakdown.py`)

| | |
|---|---|
| **Used** | subtotal line → additions (markup, OH&P, tax, bond…) → total line. Only the breakdown whose total is the amount is checked |
| **Result** | CO-06: 66,882 + 11,161 = 78,043 ≠ 77,583, flagged. No false breakdowns in the other samples; NS-05's (21,600 + 3,240 = 24,840) adds up |

### 9. The LLM judges the rest (`prompt.py`, `llm.py`, `proposal.py`)

| | |
|---|---|
| **Used** | One message per document: settled values as context; for each open field its candidates as IDs (or NONE); for fields without candidates, merged keyword lines to quote from |
| **Reply** | JSON checked with Pydantic; one retry with the errors. If the retry also fails, the asked fields fall back to the scanner, below the review line, instead of failing the document |
| **Second look** | NONE or an ID not offered, on a key or labelled field, gets that field's keyword lines once |
| **Size** | ~500–970 tokens per document, ~4,100 for all six |

| Dropped | Why |
|---|---|
| Free reading of the text by the LLM | first real run: 41/54, worse than no LLM (45/54) |
| Trusting NONE alone | NOTA studies show models misuse it; NONE triggers a second look |
| Defaulting a missing model confidence to 0.5 | every LLM field fell under the review line; retrying is cheaper |

### 10. Checks after the LLM (`pipeline.py`, `validate.py`, `evidence.py`)

| Check | Caught on the samples |
|---|---|
| Chosen ID was offered | — |
| Quote found in the document (fuzzy, ≥ 0.80) | invented quotes dropped |
| Value appears in its quote | — |
| Address/phone is not a contract number | CO-01 "PO Box 602" |
| A number labelled project/RFB/bid/PO is not a contract number | CO-04 "RFB 2023-144", CO-05 "Project No: IT24.7" |
| Unlabelled pick over a strongly labelled one | CO-04 "75 days" over the labelled 90 |
| Person chosen when an organisation was offered | flagged |
| Business rules: sums, dates in order, breakdown, ranges | CO-01 contract date after CO date; CO-02 sums; CO-06 breakdown |

Each failed check lowers confidence; anything below 0.6 sets `needs_review` with a reason.

### 11. Running a local model

| Setting | Why |
|---|---|
| `OLLAMA_CONTEXT_LENGTH=8192` | prompts are ~1,000 tokens; 32k made the laptop hang |
| `LLM_REASONING=none` | qwen3 otherwise "thinks" at length before a small JSON reply |
| `LLM_MAX_TOKENS=2000` | caps the reply |
| Result | six documents in ~40 s; memory stayed ≥ 21% free |

## Real-model rounds (samples, qwen3:4b)

| Round | No LLM | LLM | What changed |
|---|---|---|---|
| 1 | 45/54 | 41/54 | first run: the LLM made it worse (completion date, PO Box, RFB number, people, payment days) |
| 2 | 47/54 | 47/54 | lone-label rule, contract-number checks, payment-days skip, organisations first, unlabelled-pick flag |
| 3 | 53/54 | 54/54 | signatures from ink, garbled-title repair, breakdown check |

## New samples (`samples/extra/`, `scripts/make_extra_samples.py`)

Five made-up change orders, each with a trap. Results with qwen3:4b after the bug fixes:

| Doc | Layout and trap | Score | Wrong |
|---|---|---|---|
| NS-01 | "Contract Modification", "Date Issued", credit in parentheses, all signed | 9/9 | — |
| NS-02 | a letter, all in sentences, "ten (10) working days", blank signature | 7/9 | `requested_by` = the addressee (City of Riverside), not the writer; review flag |
| NS-03 | sums table labelled "This Change", "CO-003", one signature missing | 9/9 | — |
| NS-04 | pasted email (.txt), "fully executed" | 4/9 | the model's reply failed twice; the scanner fallback kept the document but left project, amount, days, approval empty |
| NS-05 | cover letter dated after the CO, "Total Change Order Amount", attached quote with a blank line | 6/9 | date = cover-letter date (0.85); amount = the supplier quote 14,880 (0.63); review flag |

What the first run showed, and what was done:

| Finding | Kind | Done |
|---|---|---|
| An invalid LLM reply failed the whole document (NS-04) | bug | fixed: scanner fallback |
| "Owner Signature" not seen as a signature label; NS-05 went "pending" (0.8) from the attached quote's blank line | bug | fixed: role + "signature" labels |
| "CO-003" became "-003" | bug | fixed in the normaliser |
| Labels not known: "Date Issued", "Change Order Date", "Total Change Order Amount", "Proposed by", "Modification No." | coverage | **not** added: adding them after seeing the test would fake the score |
| `needs_review` is set on every new document | calibration | open: unknown labels leave fields at low confidence |
| Confident wrong values: NS-05 date 0.85, NS-02 `requested_by` 0.73 | judgement | open: a stronger model, and a check that a date sits on the form page |

## Round 2: general vocabulary, then a fresh test (21 Dec 2026)

After NS-01…05 the fix was **not** to add their labels, but the vocabulary of standard forms and letters:

| Added | Example | Source of the wording |
|---|---|---|
| Change order number | "Modification No.", "Amendment No.", "C.O. No.", "Change Order: CO-003" | federal SF-30, common forms |
| Date | "Change Order Date", "Date Issued", "Effective Date", "Date of Issuance" | EJCDC C-941, SF-30 |
| Amount | "Total Change Order Amount", "Increase/Decrease of this Change Order", "Contract price is increased by", a "This Change" row | EJCDC, letters |
| Contract sums | "Original Contract Price", "Contract Price prior to / incorporating this Change Order" | EJCDC |
| Days | "Time Extension", "contract time is extended by", "Contract Time: increased by 5 days", "no change" = 0; a bare "Contract Time: 120 days" is the total and is ignored | AIA, EJCDC, letters |
| Parties, project | "Initiated / Proposed / Submitted by", "Project Title", "Job Name", "Agreement No." | common forms |
| Approval in text | "fully executed", "all parties have signed" (only when there is no ink to read) | emails |
| Amount by breakdown | subtotal + additions = total, and the total is an amount candidate → settled like the sums | — |
| LLM reply missing only "confidence" twice | answers kept at 0.5 instead of all lost | NS-04 |

Then NS-06…10 were written (EJCDC table, federal SF-30, state DOT deduct, pasted memo, time-only change
order) and run once. Nothing was changed after. What they got wrong, with the LLM:

| Doc | Score | Wrong | Why |
|---|---|---|---|
| NS-06 EJCDC | 7/9 | `requested_by` = the Owner (expected null: nobody is named as requester); review flag | judgement; "Owner:" is printed on the form |
| NS-07 SF-30 | 7/9 | change order number 6 instead of P00004; review flag | the reader does not take letter-led codes like "P00004", and SF-30 box numbers ("6. ISSUED BY") look like values |
| NS-08 DOT | 7/9 | approval "approved" (0.5) instead of pending; review flag | signature lines labelled only by role ("Resident Engineer", "Contractor") are not found, so the text-only LLM guessed, held at 0.5 |
| NS-09 memo | 8/9 | review flag only | — |
| NS-10 time only | 7/9 | amount null instead of 0.00; review flag | a zero amount is dropped as "no value" |

Old samples after round 2: unchanged (53/54 without, 54/54 with the LLM).

## Round 3: three small fixes, then another fresh test

| Fix | Example | Effect |
|---|---|---|
| Letter-led change order numbers | SF-30 "P00004" | NS-07 right |
| "Net Change:" as an amount label (only with the colon) | "Net Change: $0.00" (time-only order) | NS-10 right; "Net change by previous…" still not taken |
| A role alone under a drawn signature line is a signature box | "Resident Engineer", "Contractor" | NS-08 pending from ink; a role printed in a header does not count |

NS-11…15 were then written (AIA-style sums, pasted email with a credit, a contractor's letter "per your
direction", a breakdown table, a transmittal cover page) and run once:

| Doc | Score | Wrong |
|---|---|---|
| NS-11 AIA-style | 8/9 | review flag only |
| NS-12 email | 7/9 | amount 1,150 instead of −1,150 ("Credit: $1,150.00 (deduct)"), at 0.37 and flagged |
| NS-13 letter | 7/9 | `requested_by` "Owner" instead of the owner's name |
| NS-14 breakdown table | 8/9 | review flag only |
| NS-15 cover page | 8/9 | review flag only (the cover-page date was correctly ignored) |

## Round 4: why every new document went to review

All five NS-11…15 outputs had one review reason in common: `description: low confidence (0.30)`.
`description` is not in the score, so this stayed hidden.

| Fix | Example | Effect |
|---|---|---|
| Plain "Description:" label (the list had only "Description of change", "Scope of work"…) | NS-11 "Description: Replace two failed…" | description found on 7 new documents; NS-11, 14, 15 no longer flagged |
| "Credit:" label reads as a decrease | NS-12 "Credit: $1,150.00 (deduct)" | −1,150, right |
| A bare role ("Owner", "the Contractor") is not a requester | NS-13 "Owner" | becomes null and flagged instead of a wrong value |
| "CHANGE ORDER" title with "No. 5" on the line below | NS-06 | CO number from code, no longer left to the LLM |

Not fixed, on purpose: NS-04's project name sits only inside a sentence ("Change Order No. 7 for the Elm
Street Culvert Replacement"); a pattern for it would fit that one sentence. Documents with no
description label stay flagged: writing a summary would need a new LLM path.

Local runs now also use `OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0` to halve the model's cache;
free memory stayed at 16–24% through every run.

## Round 5: complete, missing and few-field documents; a size limit

| Doc | What it tests | First run (LLM) | Note |
|---|---|---|---|
| NS-16 | every field present, all signed, new label words ("C.O. #", "Issued", "Initiated by") | 9/9, not flagged | |
| NS-17 | no contract number, no requester, nothing about time | 9/9, not flagged | the three missing fields came back null, not guessed |
| NS-18 | four-line note: project, CO number, description, price | 7/9 | project and CO number never reached the LLM: no label, no keyword |

| Fix | Effect |
|---|---|
| A document under 1,500 characters is sent to the LLM whole, even when no keyword matches | NS-18 project and CO number right; NS-04 project right |
| "CO 4" is a change order keyword | |
| A value shaped like a change order number ("CO-003", "PCO 12") is refused as a contract number | the whole-text rule had let NS-03 take "CO-003" as its contract number |
| Page and size limit: 50 pages, 25 MB (`CO_MAX_PAGES`, `CO_MAX_MB`) | a 1,000-page PDF is refused in 0.2 s with exit 2, before any page is read |

Left as is: NS-18 approval "pending" at 0.5 (flagged); NS-13 `requested_by` follows the prompt's "letter →
sender's organisation" rule, but the letter says "per your direction", so the owner asked. Ambiguous wording.

## Still open

| Item | Effect | Next step |
|---|---|---|
| `needs_review` on every new document | safe, but a person checks everything new | calibrate confidence on a larger labelled set |
| No description label (emails, letters, SF-30) | document flagged for review | let the LLM write a one-line description from the body |
| Labels outside the known list | new layouts score 47% without the LLM | learned labels: when the LLM finds a value in keyword lines, the text next to it becomes a label (CACHE-ED2 idea) |
| One weak local model tested | NS-04 reply failures, NS-02/05 judgement errors | run on a stronger API model |
| Expected answers written by the same person who wrote the rules | possible shared blind spots | answers checked by someone else |
| Signature boxes labelled only by role ("Resident Engineer") | approval not found from ink (NS-08); CO-03 rests on one box | role words next to a signature line |
| No real scanned PDF without a text layer tested | OCR path unproven | install Tesseract, add one |

## Sources

[Google Research, Glean](https://research.google/blog/extracting-structured-data-from-templatic-documents/),
[ACL 2020 paper](https://preview.aclanthology.org/fix_video/2020.acl-main.580.pdf),
[hybrid regex + LLM (medRxiv)](https://www.medrxiv.org/content/10.64898/2026.01.21.26344531.full.pdf),
[CACHE-ED2 (Amazon)](https://cdn.amazon.science/7b/83/8b6d627f4346b8df584f7b587922/scipub-approval152129-47230154-cacheed2-compiling-llm-reasoning-into-reusable-extraction-programs-for-document-extraction-at-scale.pdf),
[LangExtract](https://github.com/google/langextract),
[invoice2data](https://docsearch.algolia.com/mcp/docs/repo/invoice-x/invoice2data),
[oncofiles #714](https://github.com/peter-fusek/oncofiles/issues/714),
[NOTA in LLMs (arXiv 2503.01550)](https://arxiv.org/abs/2503.01550).
