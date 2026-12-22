"""make extract FILE=<path>: print one change order's JSON to stdout. Logs go to stderr."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from co_extract import pdf_text, pipeline
from co_extract.llm import LLMError, OpenAICompatible, Settings


def load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env reader so a key can live in a git-ignored file. Real env vars win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def explain(e: pipeline.Extraction) -> str:
    rows = [f"{'field':21} {'decided by':12} {'cand':5} {'page':4} {'conf':5}  value / quote"]
    for f, d in e.decisions.items():
        value = d.value.isoformat() if hasattr(d.value, "isoformat") else d.value
        quote = f'  ← "{d.quote[:60]}"' if d.quote else ""
        rows.append(f"{f:21} {d.how:12} {d.candidate or '':5} {d.page or '':<4} {d.confidence:<5.2f}  {value!r:.40}{quote}")
    a = e.arithmetic
    rows.append("arithmetic: " + ("; ".join(a.holds) if a.holds else "nothing to check") +
                ("" if not a.fails else "  FAILS: " + "; ".join(a.fails)))
    rows.append(f"LLM calls: {e.llm_calls}, ~{e.prompt_tokens} prompt tokens")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="co-extract", description=__doc__)
    ap.add_argument("file", help="change order as .pdf, or pasted text in any other file (.txt, .md)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log pipeline steps to stderr")
    ap.add_argument("--no-llm", action="store_true",
                    help="scanner and arithmetic only; fields that need judgement stay below the review line")
    ap.add_argument("--explain", action="store_true",
                    help="print how each field was decided (code, arithmetic, LLM, excerpt) to stderr")
    args = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    load_dotenv()
    try:
        doc = pdf_text.load(args.file)
        llm = None if args.no_llm else OpenAICompatible(Settings.from_env())
        extraction = pipeline.extract(doc, llm)
        result = extraction.result
    except FileNotFoundError as e:
        print(f"error: no such file: {e}", file=sys.stderr)
        return 2
    except LLMError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except pdf_text.DocumentTooLarge as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # keep stdout clean: the caller expects JSON or nothing
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if args.explain:
        print(explain(extraction), file=sys.stderr)
    json.dump(result.model_dump(mode="json"), sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0
