"""make run [FILE=<pdf, text file or folder>]: every step of the pipeline, live, for one document or many.

Prints a readable report (steps, a field table, review reasons, a summary across documents) and
saves each document's JSON to outputs/<name>.json. With --no-llm the JSON goes to outputs/no-llm/
instead, so the committed LLM outputs are never overwritten by a scanner-only run.
`make extract` is unchanged: it still prints bare JSON on stdout for scripts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from co_extract import pdf_text, pipeline
from co_extract.cli import load_dotenv
from co_extract.evaluate import compare
from co_extract.llm import LLMError, OpenAICompatible, Settings
from co_extract.models import FIELDS

EXPECTED = Path("tests/fixtures/expected")
SUFFIXES = (".pdf", ".txt", ".md")


class Style:
    def __init__(self, on: bool):
        self.on = on

    def _c(self, code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if self.on else s

    def bold(self, s: str) -> str: return self._c("1", s)
    def dim(self, s: str) -> str: return self._c("2", s)
    def green(self, s: str) -> str: return self._c("32", s)
    def yellow(self, s: str) -> str: return self._c("33", s)
    def red(self, s: str) -> str: return self._c("31", s)
    def cyan(self, s: str) -> str: return self._c("36", s)


def _fit(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _show(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:,.2f}"
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


@dataclass
class Row:
    name: str
    amount: object = None
    review: Optional[bool] = None
    llm_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    score: Optional[tuple[int, int]] = None
    error: Optional[str] = None


def files_in(target: Path) -> list[Path]:
    if target.is_dir():
        return sorted(p for p in target.iterdir() if p.suffix.lower() in SUFFIXES)
    return [target]


def process(path: Path, llm, out_dir: Path, st: Style, out=sys.stdout, expected: Path = EXPECTED) -> Row:
    say = lambda s="": print(s, file=out, flush=True)  # noqa: E731
    say(st.bold(st.cyan(f"━━ {path.name} " + "━" * max(3, 60 - len(path.name)))))
    row = Row(path.stem)
    started = time.monotonic()
    clock = [started]
    labels = {"read": "Read", "scan": "Scan", "arithmetic": "Arithmetic", "code": "Code",
              "ink": "Signatures", "llm": "LLM", "llm-done": "LLM", "checks": "Checks", "saved": "Saved"}

    def step(name: str, detail: str) -> None:
        now = time.monotonic()
        took = now - clock[0]
        clock[0] = now
        t = st.dim(f"{took:5.1f}s") if took >= 0.05 else "      "
        say(f"  {labels.get(name, name):<11} {t}  {detail}")

    try:
        doc = pdf_text.load(path)
        sources = sorted({p.source for p in doc.pages})
        step("read", f"{len(doc.pages)} page{'s' if len(doc.pages) != 1 else ''}, "
                     f"{sum(len(p.text) for p in doc.pages):,} characters ({doc.kind}, {'/'.join(sources)})")
        e = pipeline.extract(doc, llm, progress=step)
    except FileNotFoundError:
        row.error = "file not found"
    except pdf_text.DocumentTooLarge as err:
        row.error = f"too large: {err}"
    except LLMError as err:
        row.error = f"LLM: {err}"
    except Exception as err:  # one bad file should not stop a folder run
        row.error = f"{type(err).__name__}: {err}"
    if row.error:
        say("  " + st.red(f"✗ {row.error}"))
        say()
        return row

    result = e.result.model_dump(mode="json")
    reasons = result["review_reasons"]
    step("checks", st.yellow(f"needs review ({len(reasons)} reason{'s' if len(reasons) != 1 else ''})")
         if result["needs_review"] else st.green("all checks passed, no review needed"))
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{path.stem}.json"
    target.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    step("saved", str(target))

    expected_path = expected / f"{path.stem}.json"
    verdict = compare(result, json.loads(expected_path.read_text())) if expected_path.exists() else {}

    say()
    say(st.dim(f"  {'field':<21} {'value':<34} {'conf':>5}  {'decided by':<12} {'page':>4}" +
               ("  expected" if verdict else "")))
    for f in FIELDS:
        d = e.decisions[f]
        conf = result[f]["confidence"]
        c = f"{conf:5.2f}"
        c = st.green(c) if conf >= 0.8 else st.yellow(c) if conf >= pipeline.REVIEW_BELOW else st.red(c)
        mark = ""
        if f in verdict:
            good, _, want = verdict[f]
            mark = "  " + (st.green("✓") if good else st.red(f"✗ want {_fit(_show(want), 24)}"))
        say(f"  {f:<21} {_fit(_show(result[f]['value']), 34):<34} {c}  {d.how:<12} {str(d.page or ''):>4}{mark}")
    if "needs_review" in verdict:
        good, _, want = verdict["needs_review"]
        say(f"  {'needs_review':<21} {str(result['needs_review']):<34} {'':>5}  {'':<12} {'':>4}  "
            + (st.green("✓") if good else st.red(f"✗ want {want}")))
    if reasons:
        say()
        say(st.dim("  review reasons:"))
        for r in reasons:
            say(f"   • {_fit(r, 100)}")
    say()

    row.amount = result["amount"]["value"]
    row.review = result["needs_review"]
    row.llm_calls, row.tokens = e.llm_calls, e.prompt_tokens
    row.seconds = time.monotonic() - started
    if verdict:
        row.score = (sum(v[0] for v in verdict.values()), len(verdict))
    return row


def summary(rows: list[Row], st: Style, out=sys.stdout) -> None:
    say = lambda s="": print(s, file=out)  # noqa: E731
    say(st.bold(st.cyan("━━ Summary " + "━" * 52)))
    say(st.dim(f"  {'document':<14} {'amount':>14}  {'review':<7} {'LLM':>4} {'tokens':>7} {'time':>7}  score"))
    right = total = 0
    for r in rows:
        if r.error:
            say(f"  {r.name:<14} " + st.red(f"failed: {_fit(r.error, 60)}"))
            continue
        review = st.yellow("yes    ") if r.review else st.green("no     ")
        score = ""
        if r.score:
            right, total = right + r.score[0], total + r.score[1]
            s = f"{r.score[0]}/{r.score[1]}"
            score = st.green(s) if r.score[0] == r.score[1] else st.yellow(s)
        say(f"  {r.name:<14} {_show(r.amount):>14}  {review} {r.llm_calls:>4} {r.tokens:>7} {r.seconds:>6.1f}s  {score}")
    if total:
        say(f"  {'':<14} {'':>14}  {'':<7} {sum(r.llm_calls for r in rows):>4} "
            f"{sum(r.tokens for r in rows):>7} {sum(r.seconds for r in rows):>6.1f}s  "
            + st.bold(f"{right}/{total} = {right / total:.0%}"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="make run", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", nargs="?", default="samples", help="a .pdf / .txt file or a folder (default: samples)")
    ap.add_argument("--no-llm", action="store_true", help="scanner and arithmetic only; no model is called")
    ap.add_argument("--out", type=Path, default=None, help="where to save JSON (default outputs/, or outputs/no-llm/)")
    ap.add_argument("--expected", type=Path, default=EXPECTED, help="hand-checked answers to score against")
    args = ap.parse_args(argv)
    st = Style(sys.stdout.isatty() and not os.environ.get("NO_COLOR"))

    target = Path(args.target)
    if not target.exists():
        print(st.red(f"error: {target} does not exist"), file=sys.stderr)
        return 2
    paths = files_in(target)
    if not paths:
        print(st.red(f"error: no .pdf/.txt/.md files in {target}"), file=sys.stderr)
        return 2

    load_dotenv()
    llm = None
    if not args.no_llm:
        try:
            settings = Settings.from_env()
        except LLMError as err:
            print(st.red(f"error: {err}"), file=sys.stderr)
            print("  set LLM_API_KEY / LLM_BASE_URL / LLM_MODEL in .env, or run without a model: "
                  "make run ARGS=--no-llm", file=sys.stderr)
            return 2
        llm = OpenAICompatible(settings)
        where = settings.base_url or "api.openai.com"
        print(st.dim(f"model: {settings.model} at {where}"))
    else:
        print(st.dim("model: none (--no-llm)"))
    out_dir = args.out or (Path("outputs/no-llm") if args.no_llm else Path("outputs"))
    print(st.dim(f"{len(paths)} document{'s' if len(paths) != 1 else ''} → {out_dir}/"))
    print()

    rows = [process(p, llm, out_dir, st, expected=args.expected) for p in paths]
    if len(rows) > 1:
        summary(rows, st)
    return 1 if any(r.error for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
