# Change-order extraction

Turns a construction change order (PDF or pasted text) into one validated JSON object: nine fields, each
`{"value", "confidence"}`, plus `needs_review` and the reasons for it.

```bash
cp .env.example .env              # add LLM_API_KEY (and LLM_BASE_URL / LLM_MODEL if not OpenAI)
make run                          # all samples, every step live, field table + summary, JSON to outputs/
make run FILE=samples/CO-04.pdf   # one document (a folder works too)
make run ARGS=--no-llm            # no model at all; JSON to outputs/no-llm/
make extract FILE=samples/CO-01.pdf   # bare JSON on stdout, for scripts
make extract FILE=my_pasted_change_order.txt
make explain FILE=samples/CO-04.pdf   # how each field was decided, no LLM, no key
make test                         # 300+ tests, no key needed (the LLM is faked)
make samples                      # re-run all six samples into outputs/
make eval                         # score outputs/ against hand-checked answers
```

`make extract` creates `.venv` on first run. stdout carries only the JSON; logs and errors go to stderr
(`-v` for step logs). Exit code 2 means bad input or config (no file, no key), 1 an unexpected failure.
`ARGS=--no-llm` runs scanner and arithmetic only; `ARGS=--explain` prints the decision table to stderr.

The output contract is [`schema/change_order.schema.json`](schema/change_order.schema.json). Every committed
output and every test result is validated against it.

Why PyMuPDF, how pages are chosen and how repeated values are reconciled, with the measurements:
[`docs/data-extraction.md`](docs/data-extraction.md).

## How it works

The LLM is not the extractor. Code finds every candidate value and settles what it can prove; the LLM is
a judge for what is left, and it may only pick from what code found or quote the document.

```
PDF ─► words with positions (PyMuPDF) ─► lines and column segments          (pasted text / OCR: text layout)
                    │
                    ▼
  1. candidates     labelled:  'Change Order No.' → '1', 'in the amount of' → (18,542.00)       strong
                    by type:   every money figure, date, 'N days', with the text beside it   weak
                    │
  2. arithmetic     pick amount + contract sums so that  before + amount = after, original + previous = before
                    │
  3. code settles   strong label and clearly ahead, or amount balances the sums  → no LLM for that field
                    │
  4. LLM judges     the rest, in one short message:  candidate ID or NONE  |  keyword lines → verbatim quote
                    │                                (page images only when signatures are asked about)
  5. second look    NONE on a key or labelled field → its keyword lines, once
                    │
  6. checks         ID was offered? quote in document? value in quote? business rules → confidence → needs_review
```

On the six samples, without any LLM: **53 of 54** scored fields are right (the miss: CO-03 stays under
review, because without the LLM its project name keeps a low confidence). With a local `qwen3:4b`, text
only, the committed `outputs/` score **54 of 54**, ~40 s for all six on a laptop, ~4,100 prompt tokens in
all. Code settles every field it can prove: amounts by the document's own sums, labelled typed fields,
and `approval_status` by the ink in the signature boxes (`signatures.py`, no vision model needed).
The LLM is left with judgement: which description, which project name, who requested the change.
The LLM message stays at roughly 750–1,350 tokens whatever the document's length: all six samples
together ~20,000 → ~5,700 tokens (28%), CO-04 ~6,300 → ~1,350. A one-page form saves nothing (CO-05 costs
a little more than its own text); long bundles save the most.

Why this and not "send the PDF to the LLM": the model cannot invent a number it can only point to, the
cost does not grow with page count, and every value comes with the page and text it came from
(`make explain`). The design follows Google's Glean (candidates by type, scored by context), regex-first /
LLM-on-doubt hybrids, and LangExtract-style grounding; sources and measurements are in
[`docs/data-extraction.md`](docs/data-extraction.md).

Checks, all in Python:

- **Offered IDs only.** A choice that was not on the list is rejected and the field gets a second look.
- **Evidence, so a guess becomes null.** A value read from keyword lines must quote them. The quote is
  fuzzy-matched against the document (OCR needs slack); if it isn't there, the value is dropped to null
  with confidence 0.2. Values read from page images (signatures) count only if images were sent.
- **Normalising in code.** `(17,180.23)` → −17180.23, `SIX` → 6, `10/14/19` → 2019-10-14, "unchanged" →
  0 days, "will be decreased by $500" → −500.
- **Rules beyond types** (`validate.py`). Sum before + amount = sum after; original + previous = sum
  before; the sign matches "increase"/"decrease"; the amount is not bigger than the contract; dates are
  plausible and the contract date is not after the change order date; days within ±3650.
- **Confidence.** Settled by code: the label's strength (arithmetic-confirmed amount 0.97). Picked by the
  LLM: its confidence × the candidate's strength. Read from keyword lines: its confidence × evidence
  quality × 0.9. Each failed rule halves it. Without an LLM, anything code did not settle stays below
  0.6. `needs_review` is true when any rule fails, `amount` or `change_order_number` is missing, or any
  confidence is below 0.6; `review_reasons` says why.

## LLM

Any OpenAI-compatible endpoint through `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` (default `gpt-4o-mini`).
Usually one call per document, two when a second look is needed. With `LLM_VISION=auto` up to four page
images are sent when approval is asked, signature pages first; if the endpoint rejects images it retries
text-only, and if it rejects JSON mode it retries without it. Replies are checked with Pydantic and sent
back once with the errors (wrong shape, or a field left out). Without images, `approval_status` is capped
at 0.5: signatures exist only in the image.

Local models: `LLM_MAX_TOKENS=2000` and `LLM_REASONING=none` (see `.env.example`) stop a thinking model
from reasoning at length before a small JSON reply, and `OLLAMA_CONTEXT_LENGTH=8192` is plenty for
~1,400-token prompts; `OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0` halves the cache. Without them a 4B model with a 32k context made a laptop hang.

## Decisions on ambiguous fields

| Field | Rule | Effect on the samples |
|---|---|---|
| `contract_number` | Only a value labelled as the contract number. Bid/RFB, project and PO numbers are not. | null for CO-01, 02, 04 (RFB 2023-144), 05 (Project No IT24.7) |
| `change_order_number` | This order's number, not the PCOs or requests inside it. Plain numbers as digits. | CO-04 = 1 (not PCO-01..04), CO-06 `SIX` = 6, CO-03 `02` = 2 |
| `requested_by` | The party that initiated it: the ordering engineer/owner if the form says so, else the proposing contractor. | CO-03 = WSDOT engineer ("Ordered by Engineer" ticked); CO-05 = Cannon Construction (low confidence) |
| `schedule_impact_days` | "Unchanged" is 0; silence is null. | CO-01, 05 = 0; CO-06 = null |
| `approval_status` | Approved only when every required signature is there or it says executed. | CO-06 = pending (owner signed, contractor did not); CO-04 = pending (owner blank) |
| `review_reasons` | Added beyond the brief so a reviewer knows what to look at. | |

## What the samples test

| | Trap | What catches it |
|---|---|---|
| CO-01 | No contract number; contract date (Nov 2025) after change order date (Apr 2025); unsigned | null; date rule; approval |
| CO-02 | Document's own maths is wrong: 676,835.23 − 17,180.23 is 659,655.00, it prints 643,655.00 | contract-sum rule |
| CO-03 | Scanned with noisy OCR ("Cbntractor"); working days; narrative estimates near the amount | leading-zero merge (009430 = 9430); arithmetic confirms 780,000 |
| CO-04 | One change order bundling four PCOs; values typed as PDF annotations; two `Date:` labels | annotations read by PyMuPDF; section header tells contract date from CO date; arithmetic |
| CO-05 | "Change order #1 didn't reflect…" inside CO #2; council meeting date; unsigned | mid-sentence label at half strength; date prefix skip; approval |
| CO-06 | Number in words; contract sums with no known label; email subtotal + markup = 78,043 ≠ 77,583 | normaliser; type candidates + arithmetic; breakdown not checked yet (see limits) |

`tests/fixtures/expected/` holds the answers I checked by hand; `make eval` compares `outputs/` to them.

## Layout

```
src/co_extract/
  cli.py        make extract / make explain entry point, .env loading
  signatures.py approval from ink in the signature boxes (rendered, printed text and rules removed)
  breakdown.py  subtotal + markup + … = total, checked against the amount
  run.py        make run: live steps, field table, summary, scored against expected answers
  pdf_text.py   per-page text, quality score, optional Tesseract OCR, page images
  layout.py     words → lines → column segments (text layout for pasted text and OCR)
  scanner.py    candidates: label patterns, values by type, merging, the candidate sheet
  assign.py     amount + contract sums chosen so the document's arithmetic balances
  excerpts.py   keyword lines for fields with no candidates
  prompt.py     the judge prompt (short: shape is enforced in code)
  llm.py        OpenAI-compatible client, retries and fallbacks
  proposal.py   Pydantic model of the LLM reply (the Zod step)
  evidence.py   fuzzy quote matching
  normalize.py  money, dates, number words, days, identifiers
  validate.py   cross-field and range rules
  pipeline.py   puts it together: settle, ask, check, confidence, needs_review
  models.py     output model
  evaluate.py   make eval
```

## Do the confidence scores mean something?

`python scripts/calibration.py` buckets every scored field of the 24 committed outputs (the six samples in
`outputs/`, the 18 new-layout documents in `outputs/new_layouts/`, all from one qwen3:4b run) by its
confidence, and counts how often the value matched the hand-written answer:

| confidence | fields | right | accuracy |
|---|---|---|---|
| 0.95 – 1.00 | 44 | 44 | 100% |
| 0.85 – 0.95 | 58 | 58 | 100% |
| 0.70 – 0.85 | 76 | 75 | 99% |
| 0.50 – 0.70 | 6 | 4 | 67% |
| below 0.50 | 8 | 8 | 100% |

- **Above the review line (0.7), 177 of 178 values are right; between 0.5 and 0.7, 4 of 6.** Every one of
  the 3 wrong values sat in a document flagged `needs_review`.
- The scores are not model self-ratings. They come from how the value was found: arithmetic that closes
  (0.97), a strong label with no rival, ink in a signature box (0.8), a model pick checked against the
  quote; and they are cut when a check fails (an unlabelled pick over a labelled one ×0.5, a person
  where an organisation was offered ×0.7).
- Below 0.5 is mostly "not found": a null the pipeline is unsure about (approval with no signature
  boxes, a missing description). Those happened to be right, but low confidence there means "a person
  should look", not "probably wrong".
- Caveats: 192 fields is a small set, the 18 extra documents were written by the same person who wrote
  the rules, and the over-caution shows: most new documents are flagged even when every value is right.

## Limits

- The text-quality score catches symbol noise (`Cl1ANC.E`) but not OCR that produces word-like errors
  (`Cbntractor`); those pages are still handled by fuzzy evidence matching.
- OCR needs `brew install tesseract` and `pip install -e '.[ocr]'`. Without it, pages keep their text layer
  and the model gets the page images instead. All six samples have a text layer.
- The ink check finds signature boxes by their labels ("BY:", "SIGNATURE", "Approved:" …). A box labelled
  only by a role ("PROJECT ENGINEER") is not found: CO-03's approval rests on one signed box it does find.
  When no box is found, approval goes to the LLM (with page images if the endpoint takes them).
- **On new layouts it is weaker.** Five change orders written after all fixes scored **38/45 (84%)**
  with qwen3:4b on their first run (`samples/fresh2/`); after one more round of general fixes they score
  42/45. Documents with no "Description" label (emails, letters) are still flagged for review. Every
  batch and its misses are in `docs/data-extraction.md`.
- Documents over 50 pages or 25 MB are refused before they are read (`CO_MAX_PAGES`, `CO_MAX_MB`):
  a change order is a few pages, and a huge upload should not tie up memory or the LLM.
- The label patterns and thresholds were tuned on these six samples, so the score
  fields is measured on the data it was built from. `tests/test_pipeline.py` has unseen-layout cases
  ("Modification No.", "Value of this modification"); type candidates, arithmetic and keyword lines keep
  them working, but a real held-out set is the next thing to build.
- Only four page images are sent, chosen by signature keywords.
- Next step for scale: when the LLM finds a value in keyword lines, the text next to it is a new label.
  Saving those for review and adding them to `scanner.py` makes the next document of that layout free
  (Amazon's CACHE-ED2 does this with generated extraction programs).
