#!/usr/bin/env python3
"""Check that every evidence `quote` is a verbatim substring of its source page.

The model writes quotes by copying text, but paraphrasing, ellipsis splicing and
symbol transliteration (beta for the Greek letter, lambda for the symbol) are
common and invisible to a structural validator. This script compares each quote
against the extracted page text with a shared normalisation, so a paraphrase
cannot pass as a quotation.

Inputs:
    result.json           the result to check
    --pages DIR           directory of per-page text files (p01.txt, p02.txt, ...)
                          extracted with the SAME pdftotext mode used for reading

Exit codes: 0 all quotes verified, 1 mismatch found, 2 usage / I/O error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}

# CJK text has no word spaces, so a line break inside a sentence becomes a
# spurious space after whitespace collapsing. Quotes containing CJK are
# therefore compared with all whitespace removed; Latin-only quotes keep the
# single-space form so ordinary word boundaries are still enforced.
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def normalise(text: str) -> str:
    """Same normalisation for both sides: unify quotes/dashes, drop soft hyphens,
    join end-of-line hyphenation, collapse whitespace, casefold."""
    for lig, repl in LIGATURES.items():
        text = text.replace(lig, repl)
    text = text.replace("\u00ad", "")
    text = unicodedata.normalize("NFKC", text)
    text = (text.replace("\u2019", "'").replace("\u2018", "'")
                .replace("\u201c", '"').replace("\u201d", '"')
                .replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-"))
    text = re.sub(r"-\s*\n\s*", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()


def load_pages(directory: Path) -> tuple[dict[int, str], dict[int, str]]:
    """Return (spaced, squashed) page text, both normalised."""
    spaced: dict[int, str] = {}
    squashed: dict[int, str] = {}
    for path in sorted(directory.glob("*.txt")):
        match = re.search(r"(\d+)", path.stem)
        if not match:
            continue
        try:
            text = normalise(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            print(f"WARN: cannot read {path}: {exc}", file=sys.stderr)
            continue
        page = int(match.group(1))
        spaced[page] = text
        squashed[page] = squash(text)
    return spaced, squashed


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify evidence quotes against page text")
    parser.add_argument("result", help="path to result.json")
    parser.add_argument("--pages", required=True, help="directory of per-page text files")
    parser.add_argument("--quiet", action="store_true", help="only print failures")
    args = parser.parse_args()

    try:
        data = json.loads(Path(args.result).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: result not found: {args.result}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read result: {exc}", file=sys.stderr)
        return 2

    pages_dir = Path(args.pages)
    if not pages_dir.is_dir():
        print(f"ERROR: pages directory not found: {pages_dir}", file=sys.stderr)
        return 2

    pages, squashed = load_pages(pages_dir)
    if not pages:
        print(f"ERROR: no page text files in {pages_dir}", file=sys.stderr)
        return 2

    evidence = data.get("evidence") or []
    if not isinstance(evidence, list):
        print("ERROR: evidence must be a list", file=sys.stderr)
        return 2

    checked = 0
    skipped_no_quote = 0
    failures: list[str] = []
    empty_pages: set[int] = set()

    for item in evidence:
        if not isinstance(item, dict):
            continue
        eid = item.get("evidence_id", "?")
        quote = item.get("quote")
        if not quote or not str(quote).strip():
            skipped_no_quote += 1
            if not item.get("excerpt"):
                failures.append(f"{eid}: has neither quote nor excerpt, nothing identifies the location")
            continue

        page = item.get("page")
        if not isinstance(page, int) or page not in pages:
            expected = f"p{page:02d}.txt" if isinstance(page, int) else "pNN.txt"
            failures.append(f"{eid}: no page text for page={page!r} (expected {pages_dir}/{expected})")
            continue
        if not pages[page]:
            empty_pages.add(page)
            failures.append(f"{eid}: page {page} has no extractable text (scan-only or extraction failed)")
            continue

        checked += 1
        needle = normalise(str(quote))
        if CJK.search(needle):
            found = squash(needle) in squashed[page]
        else:
            found = needle in pages[page]
        if not found:
            snippet = str(quote).strip().replace("\n", " ")[:60]
            failures.append(f"{eid}: quote not found verbatim on page {page}: \"{snippet}\"")

    if not args.quiet:
        print(f"pages: {pages_dir} ({len(pages)} file(s))")
        print(f"quotes checked: {checked} | without quote (table/figure/equation): {skipped_no_quote}")

    if empty_pages:
        print(f"WARN: pages with no text layer: {sorted(empty_pages)}", file=sys.stderr)

    if failures:
        for message in failures:
            print(f"ERROR: {message}", file=sys.stderr)
        print(f"FAILED: {len(failures)} quote problem(s)", file=sys.stderr)
        return 1

    if not args.quiet:
        print("OK: every quote occurs verbatim in its source page")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
