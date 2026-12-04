#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 - bind every claim sentence to ledger evidence and real references.

The draft carries inline markers `{{U012,U031|R004}}` at the end of a claim
sentence. This stage checks that:

* every marker points at a unit / ref that exists in the ledger;
* every sentence carrying a number or a citation is bound at all;
* every citation that appears in the prose is registered in a marker;
* reference metadata (author / year / source) is complete enough to check.

Usage
-----
    python cite_bind.py --ledger /app/work/ledger.json \
        --draft /app/work/draft.md --out /app/work/bindings.json

Exit codes: 0 clean, 2 blocking violation, 1 crash.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

SURNAME_STOP = {"the", "a", "an", "in", "on", "of", "and"}


def surname_of(authors: str | None) -> str | None:
    if not authors:
        return None
    head = authors.split(",")[0]
    head = re.split(r"\s+(?:and|&)\s+", head)[0]
    head = re.sub(r"\bet\s+al\.?", "", head, flags=re.I).strip()
    token = head.split()[0] if head.split() else ""
    token = token.strip(".,;:()").lower()
    if not token or token in SURNAME_STOP:
        return None
    return token


def build_ref_index(refs: list[dict]) -> tuple[dict, dict]:
    by_author_year = {}
    by_label = {}
    for ref in refs:
        surname = surname_of(ref.get("authors"))
        year = (ref.get("year") or "").strip()
        if surname and year:
            by_author_year.setdefault((surname, year), ref["ref_id"])
        label = ref.get("label")
        if label:
            by_label[str(label)] = ref["ref_id"]
    return by_author_year, by_label


def match_ref(citation: dict, by_author_year: dict, by_label: dict) -> str | None:
    style = citation.get("style")
    if style == "latex":
        key = citation.get("key", "").lower()
        for (surname, year), ref_id in by_author_year.items():
            if surname and surname in key:
                return ref_id
        return None
    if style == "numeric":
        raw = citation.get("key", "")
        first = re.split(r"[,–\-]", raw)[0].strip()
        return by_label.get(first)
    author = (citation.get("author") or "").strip()
    year = (citation.get("year") or "").strip()
    surname = surname_of(author)
    if surname and year:
        return by_author_year.get((surname, year))
    return None


def bind(ledger: dict, draft_md: str) -> dict:
    violations: list[dict] = []
    unit_index = {unit["unit_id"]: unit for unit in ledger["units"]}
    ref_index = {ref["ref_id"]: ref for ref in ledger["refs"]}
    by_author_year, by_label = build_ref_index(ledger["refs"])

    parsed = C.parse_manuscript(draft_md)
    bindings = []
    ref_usage: dict[str, list[str]] = {}
    section_stats = {key: {"sentences": 0, "bound": 0} for key in C.SECTION_ORDER}

    for record in parsed["records"]:
        section = record["section"]
        text = record["text"]
        is_sentence = record["kind"] == "sentence"
        if is_sentence:
            section_stats[section]["sentences"] += 1

        units = []
        refs = []
        for unit_id in record["marker_units"]:
            unit = unit_index.get(unit_id)
            if unit is None:
                violations.append(C.violation(
                    "UNKNOWN_UNIT", f"{section} 第 {record['para']} 段绑定了不存在的单元 {unit_id}",
                    section=section, unit_id=unit_id, text=text[:120]))
                continue
            units.append({"unit_id": unit_id, "locator": unit["locator"],
                          "source_id": unit["source_id"],
                          "types": unit["types"]})
        for ref_id in record["marker_refs"]:
            ref = ref_index.get(ref_id)
            if ref is None:
                violations.append(C.violation(
                    "UNKNOWN_REF", f"{section} 第 {record['para']} 段绑定了不存在的文献 {ref_id}",
                    section=section, ref_id=ref_id, text=text[:120]))
                continue
            refs.append({"ref_id": ref_id, "authors": ref.get("authors"),
                         "year": ref.get("year"), "title": ref.get("title"),
                         "venue": ref.get("venue")})
            ref_usage.setdefault(ref_id, [])
            if section not in ref_usage[ref_id]:
                ref_usage[ref_id].append(section)
            missing = [field for field in ("authors", "year")
                       if not ref.get(field)]
            if not (ref.get("venue") or ref.get("title")):
                missing.append("source")
            if missing:
                violations.append(C.violation(
                    "INCOMPLETE_METADATA",
                    f"文献 {ref_id} 缺少字段: {','.join(missing)}",
                    ref_id=ref_id, missing=missing))
            if ref.get("duplicate_of"):
                violations.append(C.violation(
                    "UNRESOLVED_REF",
                    f"文献 {ref_id} 与 {ref['duplicate_of']} 疑似重复",
                    ref_id=ref_id))
            if not ref.get("resolved"):
                violations.append(C.violation(
                    "UNRESOLVED_REF",
                    f"文献 {ref_id} 未能在参考文献表中定位",
                    ref_id=ref_id))

        if is_sentence:
            numbers = C.significant_numbers(text)
            citations = C.extract_citations(text)
            bound = bool(units or refs)
            if bound:
                section_stats[section]["bound"] += 1
            if not bound:
                code = "UNBOUND_CLAIM_HARD" if (numbers or citations) else "UNBOUND_CLAIM"
                violations.append(C.violation(
                    code,
                    f"{section} 第 {record['para']} 段第 {record['sent']} 句未绑定证据",
                    section=section, text=text[:120]))
            for citation in citations:
                ref_id = match_ref(citation, by_author_year, by_label)
                if ref_id is None:
                    violations.append(C.violation(
                        "FABRICATED_REF",
                        f"正文引用 `{citation['raw']}` 在输入材料中找不到对应文献",
                        section=section, citation=citation["raw"]))
                elif ref_id not in record["marker_refs"]:
                    violations.append(C.violation(
                        "CITATION_UNBOUND",
                        f"正文引用 {citation['raw']}（{ref_id}）未登记在绑定标记中",
                        section=section, ref_id=ref_id, citation=citation["raw"]))

        bindings.append({
            "section": section,
            "para": record["para"],
            "sent": record["sent"],
            "kind": record["kind"],
            "text": text,
            "units": units,
            "refs": refs,
        })

    coverage = {}
    for key, stats in section_stats.items():
        total = stats["sentences"]
        coverage[key] = round(stats["bound"] / total, 3) if total else 0.0

    result = {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": ledger["case_id"],
        "sections": section_stats,
        "coverage": coverage,
        "bindings": bindings,
        "ref_usage": {ref_id: ref_usage[ref_id] for ref_id in sorted(ref_usage)},
        "unused_refs": sorted(set(ref_index) - set(ref_usage)),
        "violations": violations,
        "summary": C.summarize(violations),
    }
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 3: bind claims to evidence")
    parser.add_argument("--ledger", default="/app/work/ledger.json")
    parser.add_argument("--draft", default="/app/work/draft.md")
    parser.add_argument("--out", default="/app/work/bindings.json")
    args = parser.parse_args(argv)

    try:
        ledger = C.read_json(args.ledger)
        draft_md = Path(args.draft).read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL cite_bind: {type(exc).__name__}: {exc}\n")
        return 1

    try:
        result = bind(ledger, draft_md)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL cite_bind: {type(exc).__name__}: {exc}\n")
        return 1

    C.write_json(args.out, result)
    summary = result["summary"]
    cov = " ".join(f"{key}={value}" for key, value in result["coverage"].items())
    sys.stdout.write(
        f"bindings -> {args.out} | coverage {cov} "
        f"| errors={summary['errors']} warnings={summary['warnings']}\n")
    for item in result["violations"]:
        sys.stdout.write(f"  [{item['severity']}] {item['code']}: {item['message']}\n")
    return 0 if summary["errors"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
