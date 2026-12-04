#!/usr/bin/env python3
"""Check a bilingual translation for the things a machine can actually check.

What this proves: numbers, units, equation/float/citation markers and
abbreviations survived; the glossary was applied; one source term was not given
two different translations; negation was not dropped; a hedge was not turned
into a certainty.

What this does NOT prove: that the translation is correct or idiomatic. Rule
passes are necessary, not sufficient; a human or a model still has to read it.

Usage:
    python validate_translation.py units.json \
        [--glossary glossary.json] [--case /input/case.json] [--strict]

Exit codes: 0 no rule violations, 1 violations, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import parse_contract, validate_document  # noqa: E402

NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\s?%|\s?(?:pp|ms|s|kg|g|mm|cm|m|km|GB|MB|KB|h|dB))?")
EQUATION = re.compile(r"(?<![A-Za-z])(?:Eq\.|Eqs\.|Equation|式)\s*\(?\d{1,3}(?:\s*[–-]\s*\d{1,3})?\)?")
FLOATTAB = re.compile(r"(?<![A-Za-z])(?:Fig\.|Figure|Table|Tab\.|图|表)\s*\d{1,3}[a-z]?")
CITATION = re.compile(r"\[[0-9]{1,3}(?:\s*[-,–]\s*[0-9]{1,3})*\]|\([A-Z][A-Za-z\-]+ et al\.,? \d{4}\)")
ABBREV = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")

PARTIAL = False

NEG_EN = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|isn't|aren't|doesn't|don't|"
                    r"fail(?:s|ed)? to|lack(?:s|ed)?|absent|excluding|except)\b", re.I)
NEG_ZH = re.compile(r"[不无未非]|没有|并非|无法|不能|未能|缺乏|除外|不含")
HEDGE_EN = re.compile(r"\b(?:may|might|could|can|suggest(?:s|ed)?|indicat(?:e|es|ed)|appear(?:s|ed)?|"
                      r"likely|possibly|probably|seem(?:s|ed)?|tend(?:s|ed)?|potential(?:ly)?)\b", re.I)
STRONG_ZH = re.compile(r"一定|必然|必定|证明|证实|显然|毫无疑问|确凿|充分说明")
STRONG_EN = re.compile(r"\b(?:proves?|proven|demonstrates? conclusively|undeniably|certainly)\b", re.I)


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, m):
        self.errors.append(m)

    def warn(self, m):
        self.warnings.append(m)


def norm_num(s):
    return s.replace(" ", "").replace(",", ".")


def bag(items):
    d = {}
    for i in items:
        d[i] = d.get(i, 0) + 1
    return d


def check_unit(u, idx, report, glossary_map):
    uid = u.get("unit_id") or f"units[{idx}]"
    src = (u.get("source_text") or "").strip()
    tgt = (u.get("target_text") or "").strip()
    if not src:
        report.error(f"{uid}: empty source_text")
        return
    if not tgt:
        if u.get("skip_reason"):
            report.warn(f"{uid}: not translated, declared reason: {u['skip_reason']}")
        elif PARTIAL:
            report.warn(f"{uid}: not translated yet (partial run)")
        else:
            report.error(f"{uid}: empty target_text without a declared skip_reason")
        return

    flags = set(u.get("issues") or [])
    for flag in ("source_gap", "oversized_unit", "layout_ambiguous", "sentence_fragment"):
        if flag in flags:
            report.warn(f"{uid}: unit carries {flag}; do not use it as a clean quality sample")

    # 1. numbers, with units and percent attached
    s_num, t_num = bag(NUMBER.findall(src)), bag(NUMBER.findall(tgt))
    for k, v in s_num.items():
        if t_num.get(k, 0) < v:
            report.error(f"{uid}: number/unit lost: {k!r} (source has {v}, target {t_num.get(k, 0)})")
    for k, v in t_num.items():
        if s_num.get(k, 0) < v:
            report.error(f"{uid}: number/unit invented: {k!r} (target has {v}, source {s_num.get(k, 0)})")

    # 2. equation / float / citation markers, compared by their numbers only:
    #    "Eq. (7)" and "式 (7)" are the same marker in two languages.
    for label, rx in (("equation number", EQUATION), ("figure/table number", FLOATTAB)):
        s = bag(re.findall(r"\d{1,3}[a-z]?", " ".join(rx.findall(src))))
        t = bag(re.findall(r"\d{1,3}[a-z]?", " ".join(rx.findall(tgt))))
        for k, v in s.items():
            if t.get(k, 0) < v:
                report.error(f"{uid}: {label} lost: {k!r}")
    s = bag(re.findall(r"\d{1,3}", " ".join(CITATION.findall(src))))
    t = bag(re.findall(r"\d{1,3}", " ".join(CITATION.findall(tgt))))
    for k, v in s.items():
        if t.get(k, 0) < v:
            report.error(f"{uid}: citation marker lost: [{k}]")

    # 3. abbreviations must survive verbatim
    for ab in set(ABBREV.findall(src)):
        if len(ab) < 2 or ab.isdigit():
            continue
        if ab not in tgt:
            report.error(f"{uid}: abbreviation dropped: {ab!r}")

    # 4. glossary compliance
    low = src.lower()
    for term, tgt_term in glossary_map.items():
        if not tgt_term:
            continue
        if re.search(r"\b" + re.escape(term.lower()) + r"\b", low) and tgt_term not in tgt:
            report.error(f"{uid}: glossary term {term!r} must be translated as {tgt_term!r}")

    # 5. negation
    if NEG_EN.search(src) and not NEG_ZH.search(tgt) and not NEG_EN.search(tgt):
        report.error(f"{uid}: negation in source has no counterpart in target")

    # 6. hedge must not become certainty
    if HEDGE_EN.search(src) and (STRONG_ZH.search(tgt) or STRONG_EN.search(tgt)):
        m = STRONG_ZH.search(tgt) or STRONG_EN.search(tgt)
        report.error(f"{uid}: hedge strengthened into a claim ({m.group(0)!r})")


def check_consistency(units, report):
    """One source term must not receive two different translations."""
    seen = {}
    for u in units:
        for t in u.get("terms") or []:
            src, tgt = (t.get("src") or "").strip(), (t.get("tgt") or "").strip()
            if not src or not tgt:
                continue
            key = src.lower()
            if key in seen and seen[key] != tgt:
                report.error(f"term {src!r} translated two ways: {seen[key]!r} vs {tgt!r}")
            seen[key] = tgt
    return seen


def main():
    ap = argparse.ArgumentParser(description="Validate a bilingual translation")
    ap.add_argument("units")
    ap.add_argument("--glossary")
    ap.add_argument("--case")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("--partial", action="store_true",
                    help="a work-in-progress run: untranslated units warn instead of failing")
    args = ap.parse_args()
    global PARTIAL
    PARTIAL = args.partial

    try:
        data = json.loads(Path(args.units).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: not found: {args.units}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read units: {exc}", file=sys.stderr)
        return 2

    units = data.get("units") if isinstance(data, dict) else None
    if not isinstance(units, list) or not units:
        print("ERROR: units.json must contain a non-empty 'units' array", file=sys.stderr)
        return 2

    report = Report()
    glossary_map = {}
    if args.glossary:
        try:
            g = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
            for t in g.get("terms") or []:
                if t.get("src") and t.get("tgt"):
                    glossary_map[t["src"]] = t["tgt"]
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            report.warn(f"glossary unreadable: {exc}")

    for i, u in enumerate(units):
        if not isinstance(u, dict):
            report.error(f"units[{i}] must be an object")
            continue
        check_unit(u, i, report, glossary_map)
    check_consistency(units, report)

    declared = data.get("units_total")
    if isinstance(declared, int) and declared != len(units):
        report.error(f"units_total={declared} but {len(units)} units present")

    contract_state = "not-checked"
    if args.case:
        try:
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(f"ERROR: cannot read case: {exc}", file=sys.stderr)
            return 2
        contract = parse_contract(case.get("output_contract"))
        if not contract.recognized:
            contract_state = "NOT-validated"
            report.warn(f"contract not recognised ({contract.note})")
        else:
            errors, unsupported = validate_document(data, contract.root)
            for e in errors:
                report.error(f"contract: {e}")
            contract_state = "FAILED" if errors else (
                "partial(unsupported keywords)" if unsupported else "validated")

    translated = sum(1 for u in units if isinstance(u, dict) and (u.get("target_text") or "").strip())
    skipped = sum(1 for u in units if isinstance(u, dict) and u.get("skip_reason"))
    summary = (f"contract={contract_state} | units={len(units)} translated={translated} "
               f"skipped={skipped} | rules=numbers,units,equations,floats,citations,abbrev,"
               f"glossary,negation,hedging")

    for w in report.warnings:
        print(f"WARN: {w}", file=sys.stderr)
    if args.strict and report.warnings and not report.errors:
        report.errors.extend(f"(strict) {w}" for w in report.warnings)

    if report.errors:
        for e in report.errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(f"FAILED: {len(report.errors)} violation(s), {len(report.warnings)} warning(s) | {summary}",
              file=sys.stderr)
        return 1
    print(f"OK: {args.units} | {summary} | warnings={len(report.warnings)}")
    print("NOTE: rule checks passed; semantic equivalence still needs a human or model review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
