#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4 - the negative gate.

Every check here is a way an intro / related-work draft can be *wrong* rather
than merely plain. All of them compare the draft against the ledger, never
against world knowledge, so a clean run means "consistent with the supplied
material", not "scientifically true".

Usage
-----
    python guard_check.py --ledger /app/work/ledger.json \
        --draft /app/work/draft.md --bindings /app/work/bindings.json \
        --outline /app/work/outline.json --out /app/work/guard.json

Exit codes: 0 clean, 2 blocking violation, 1 crash.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

MIN_SECTION_WORDS = 40
QUOTE_RE = re.compile(r"[“\"「『]([^”\"」』]{8,300})[”\"」』]")
COMPLETED_MARKERS = ["we have", "we showed", "our results", "we found",
                     "已完成", "本文已", "结果表明", "实验表明"]


def check_numbers(ledger: dict, parsed: dict, violations: list[dict]) -> int:
    allowed = set()
    for unit in ledger["units"]:
        for number in unit["numbers"]:
            allowed.add(number["key"])
    for number in C.extract_numbers(ledger["task"].get("text") or ""):
        allowed.add(number["key"])
    hits = 0
    for record in parsed["records"]:
        if record["kind"] != "sentence":
            continue
        keys = C.significant_numbers(record["text"])
        # "87" and "87%" describe the same figure; report only the longer form
        keys = [k for k in keys if not any(o != k and o.startswith(k) for o in keys)]
        for key in keys:
            hits += 1
            if key not in allowed:
                violations.append(C.violation(
                    "NUM_NOT_IN_SOURCE",
                    f"{record['section']} 出现材料中不存在的数字 `{key}`",
                    section=record["section"], number=key,
                    text=record["text"][:120]))
    return hits


def check_refs(ledger: dict, parsed: dict, violations: list[dict]) -> int:
    refs = ledger["refs"]
    by_author_year = {}
    by_label = {}
    for ref in refs:
        authors = (ref.get("authors") or "").split(",")[0]
        authors = re.sub(r"\bet\s+al\.?", "", authors, flags=re.I).strip()
        surname = authors.split()[0].lower().strip(".,;:()") if authors.split() else ""
        year = (ref.get("year") or "").strip()
        if surname and year:
            by_author_year.setdefault((surname, year), ref["ref_id"])
        if ref.get("label"):
            by_label[str(ref["label"])] = ref["ref_id"]
    hits = 0
    for record in parsed["records"]:
        if record["kind"] != "sentence":
            continue
        for citation in C.extract_citations(record["text"]):
            hits += 1
            ok = False
            if citation["style"] == "numeric":
                ok = re.split(r"[,–\-]", citation["key"])[0].strip() in by_label
            elif citation["style"] == "latex":
                ok = any(surname in citation["key"].lower()
                         for surname, _ in by_author_year)
            else:
                surname = (citation.get("author") or "").split()[0].lower() \
                    if (citation.get("author") or "").split() else ""
                ok = (surname, (citation.get("year") or "")) in by_author_year
            if not ok:
                violations.append(C.violation(
                    "FABRICATED_REF",
                    f"{record['section']} 的引用 `{citation['raw']}` 在输入材料中不存在",
                    section=record["section"], citation=citation["raw"]))
    return hits


def check_hedge_and_logic(ledger: dict, bindings: dict, violations: list[dict]) -> int:
    unit_index = {unit["unit_id"]: unit for unit in ledger["units"]}
    compared = 0
    for item in bindings["bindings"]:
        if item["kind"] != "sentence" or not item["units"]:
            continue
        text = item["text"]
        source_texts = [unit_index[u["unit_id"]]["text"] for u in item["units"]
                        if u["unit_id"] in unit_index]
        if not source_texts:
            continue
        compared += 1
        joined = " ".join(source_texts)

        source_hedge = C.hedge_hits(joined)
        draft_assertive = C.assertive_hits(text)
        if source_hedge and draft_assertive and not C.assertive_hits(joined):
            violations.append(C.violation(
                "HEDGE_STRENGTHENED",
                f"原文限定（{','.join(sorted(set(source_hedge))[:3])}）被强化为 "
                f"（{','.join(sorted(set(draft_assertive))[:3])}）",
                section=item["section"], text=text[:120]))

        if C.negation_hits(joined) and not C.negation_hits(text):
            violations.append(C.violation(
                "NEGATION_DROPPED",
                "原文含否定/未达成表述，改写后消失",
                section=item["section"], text=text[:120]))

        draft_causal = C.causal_hits(text)
        if draft_causal and not C.causal_hits(joined):
            violations.append(C.violation(
                "CAUSAL_ADDED",
                f"改写新增原文没有的因果连接（{','.join(sorted(set(draft_causal))[:3])}）",
                section=item["section"], text=text[:120]))
    return compared


def check_future(parsed: dict, violations: list[dict]) -> int:
    hits = 0
    for record in parsed["records"]:
        if record["kind"] != "sentence":
            continue
        text = record["text"]
        if not C.has_any(text, C.FUTURE_WORDS):
            continue
        completed = C.has_any(text, COMPLETED_MARKERS)
        if record["section"] in {"contribution", "gap"} or completed:
            hits += 1
            violations.append(C.violation(
                "FUTURE_AS_DONE",
                "未来工作/计划表述出现在贡献或空白段，或被写成已完成",
                section=record["section"], text=text[:120]))
    return hits


def check_sections(parsed: dict, violations: list[dict]) -> int:
    measured = 0
    for key in C.SECTION_ORDER:
        body = parsed["sections"].get(key) or ""
        words = C.section_word_count(body)
        if words > 0:
            measured += 1
        if words == 0:
            violations.append(C.violation(
                "SECTION_MISSING", f"{key} 部分为空", section=key))
        elif words < MIN_SECTION_WORDS:
            violations.append(C.violation(
                "SECTION_MISSING",
                f"{key} 部分只有 {words} 个词，低于 {MIN_SECTION_WORDS}，无法承接",
                section=key, words=words))
    return measured


def check_boilerplate(parsed: dict, violations: list[dict]) -> int:
    body = parsed["sections"].get("background") or ""
    hits_list = C.boilerplate_hits(body)
    if not hits_list:
        return 0
    has_constraint = bool(re.search(
        r"\d|%|constraint|限制|条件下|at (?:low|high) temperature|under ", body))
    if not has_constraint:
        for hit in hits_list:
            violations.append(C.violation(
                "BACKGROUND_BOILERPLATE",
                f"背景出现空转铺垫且无具体技术约束句: `{hit}`",
                section="background", pattern=hit))
    return len(hits_list)


def check_chronological(parsed: dict, violations: list[dict]) -> int:
    body = parsed["sections"].get("related_work") or ""
    if not body:
        return 0
    sentences = [s for s in C.split_sentences(body) if len(s) > 10]
    if len(sentences) < 4:
        return 0
    with_year = [s for s in sentences if re.search(r"\b(19|20)\d{2}\b", s)]
    has_grouping = bool(re.search(r"^\s*(#{2,6}\s|\*\*|G\d|分组|Group)", body, re.M))
    ratio = len(with_year) / len(sentences)
    if ratio >= 0.6 and not has_grouping:
        violations.append(C.violation(
            "CHRONOLOGICAL_LIST",
            f"相关工作 {len(with_year)}/{len(sentences)} 句带年份且无分组标题，"
            f"疑似按时间逐篇罗列",
            section="related_work", ratio=round(ratio, 2)))
        return 1
    return 0


def check_contrib_alignment(outline: dict, bindings: dict,
                            violations: list[dict]) -> int:
    body_units = set()
    for item in bindings["bindings"]:
        for unit in item["units"]:
            body_units.add(unit["unit_id"])
    hits = 0
    for contrib in (outline.get("sections") or {}).get("contribution") or []:
        cid = contrib.get("cid")
        for unit_id in contrib.get("evidence_units") or []:
            hits += 1
            if unit_id not in body_units:
                violations.append(C.violation(
                    "CONTRIB_EVIDENCE_MISSING_IN_BODY",
                    f"贡献 {cid} 的证据单元 {unit_id} 未在正文任何位置出现",
                    cid=cid, unit_id=unit_id))
        text = str(contrib.get("text") or "")
        if re.search(r"\b(?:all|every|any|none)\b|完全|所有|彻底|无条件|一律", text, re.I):
            violations.append(C.violation(
                "CONTRIB_OVERCLAIM",
                f"贡献 {cid} 出现绝对化表述", cid=cid, text=text[:120]))
    return hits


def check_gap_support(ledger: dict, bindings: dict, violations: list[dict]) -> int:
    unit_index = {unit["unit_id"]: unit for unit in ledger["units"]}
    hits = 0
    for item in bindings["bindings"]:
        if item["section"] != "gap" or item["kind"] != "sentence":
            continue
        text = item["text"]
        # the closing sentence of the gap section hands over to the method
        # ("we propose ..."), so it is judged by contribution rules, not here
        bound_types = set()
        for unit in item["units"]:
            entry = unit_index.get(unit["unit_id"])
            if entry:
                bound_types.update(entry["types"])
        if "method" in bound_types or C.has_any(text, C.METHOD_MARKERS):
            continue
        hits += 1
        limitation = [u["unit_id"] for u in item["units"]
                      if u["unit_id"] in unit_index
                      and "limitation" in unit_index[u["unit_id"]]["types"]]
        if not limitation:
            violations.append(C.violation(
                "GAP_UNSUPPORTED",
                "空白句没有绑定限制/不足类证据单元，空白不是由已引文献推出的",
                section="gap", text=text[:120]))
    return hits


def check_quotes(ledger: dict, parsed: dict, violations: list[dict]) -> int:
    corpus = " ".join(unit["text"] for unit in ledger["units"])
    corpus_norm = C.norm_space(C.nfkc(corpus))
    hits = 0
    for match in QUOTE_RE.finditer(" ".join(parsed["sections"].values())):
        span = C.norm_space(C.nfkc(match.group(1)))
        hits += 1
        if span not in corpus_norm:
            violations.append(C.violation(
                "QUOTE_NOT_VERBATIM",
                f"引号内文字未在材料中逐字出现: `{span[:60]}`",
                quote=span[:60]))
    return hits


def run(ledger: dict, draft_md: str, bindings: dict,
        outline: dict | None) -> dict:
    violations: list[dict] = []
    parsed = C.parse_manuscript(draft_md)
    checks = {}

    checks["numbers_scanned"] = check_numbers(ledger, parsed, violations)
    checks["citations_scanned"] = check_refs(ledger, parsed, violations)
    checks["bound_sentences_compared"] = check_hedge_and_logic(ledger, bindings, violations)
    checks["future_markers"] = check_future(parsed, violations)
    checks["sections_measured"] = check_sections(parsed, violations)
    checks["boilerplate_patterns"] = check_boilerplate(parsed, violations)
    checks["chronological_flag"] = check_chronological(parsed, violations)
    checks["contributions_aligned"] = (check_contrib_alignment(outline, bindings, violations)
                                       if outline else 0)
    checks["gap_sentences"] = check_gap_support(ledger, bindings, violations)
    checks["quoted_spans"] = check_quotes(ledger, parsed, violations)

    return {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": ledger["case_id"],
        "checks": dict(sorted(checks.items())),
        "violations": violations,
        "summary": C.summarize(violations),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 4: negative gate")
    parser.add_argument("--ledger", default="/app/work/ledger.json")
    parser.add_argument("--draft", default="/app/work/draft.md")
    parser.add_argument("--bindings", default="/app/work/bindings.json")
    parser.add_argument("--outline", default=None)
    parser.add_argument("--out", default="/app/work/guard.json")
    args = parser.parse_args(argv)

    try:
        ledger = C.read_json(args.ledger)
        bindings = C.read_json(args.bindings)
        draft_md = Path(args.draft).read_text(encoding="utf-8")
        outline = C.read_json(args.outline) if args.outline else None
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL guard_check: {type(exc).__name__}: {exc}\n")
        return 1

    try:
        result = run(ledger, draft_md, bindings, outline)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL guard_check: {type(exc).__name__}: {exc}\n")
        return 1

    C.write_json(args.out, result)
    summary = result["summary"]
    sys.stdout.write(
        f"guard -> {args.out} | checks={json_dumps(result['checks'])} "
        f"| errors={summary['errors']} warnings={summary['warnings']}\n")
    for item in result["violations"]:
        sys.stdout.write(f"  [{item['severity']}] {item['code']}: {item['message']}\n")
    return 0 if summary["errors"] == 0 else 2


def json_dumps(obj) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


if __name__ == "__main__":
    raise SystemExit(main())
