#!/usr/bin/env python3
"""Propose glossary candidates. Proposal only - it never locks anything.

A locked term is a commitment that changes how the text is checked, so the tool
only reports evidence (frequency, first position, abbreviation pairing, case
variants) and leaves `locked: false` / `needs_confirmation: true` on every
entry. The user or the task input has to confirm.

Usage:
    python suggest_glossary.py --units units.json --out glossary_candidates.json \
        [--min-count 2] [--max-terms 40] [--lang auto]

Exit codes: 0 written, 2 bad input.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

EN_STOP = {
    "the", "a", "an", "and", "or", "but", "of", "in", "on", "at", "to", "for",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been",
    "being", "this", "that", "these", "those", "it", "its", "we", "our", "they",
    "their", "which", "who", "whom", "than", "then", "also", "such", "can",
    "may", "might", "not", "no", "has", "have", "had", "do", "does", "did",
    "will", "would", "could", "should", "more", "most", "less", "least",
    "between", "among", "into", "during", "after", "before", "both", "each",
    "all", "any", "some", "other", "however", "therefore", "thus", "here",
    "there", "when", "where", "while", "because", "although", "using", "used",
    "use", "based", "results", "result", "study", "studies", "data", "figure",
    "table", "fig", "eq", "section", "supplementary",
}
ZH_STOP = {"的", "了", "和", "与", "在", "是", "为", "对", "中", "上", "下",
           "我们", "本文", "研究", "结果", "方法", "表明", "显示", "具有",
           "可以", "以及", "通过", "进行", "不同", "显著"}


def en_candidates(text: str) -> Counter:
    words = re.findall(r"[A-Za-z][A-Za-z\-]{2,}", text)
    low = [w.lower() for w in words]
    cnt: Counter = Counter()
    for n in (1, 2, 3):
        for i in range(len(low) - n + 1):
            gram = low[i:i + n]
            if any(w in EN_STOP for w in gram):
                continue
            if n == 1 and len(gram[0]) < 5:
                continue
            cnt[" ".join(gram)] += 1
    return cnt


def zh_candidates(text: str) -> Counter:
    runs = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    cnt: Counter = Counter()
    for run in runs:
        for n in (2, 3, 4, 5):
            for i in range(len(run) - n + 1):
                gram = run[i:i + n]
                if gram in ZH_STOP or any(gram.startswith(s) for s in ("的", "了")):
                    continue
                cnt[gram] += 1
    return cnt


def abbrev_pairs(text: str) -> list[dict]:
    out = []
    for m in re.finditer(
            r"([A-Za-z][A-Za-z\-]*(?:\s+[A-Za-z][A-Za-z\-]*){0,4})\s*\(([A-Z]{2,6})\)",
            text):
        out.append({"full": m.group(1).strip(), "abbrev": m.group(2),
                    "offset": m.start()})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-count", type=int, default=2)
    ap.add_argument("--max-terms", type=int, default=40)
    ap.add_argument("--lang", default="auto", choices=["auto", "en", "zh"])
    args = ap.parse_args()

    doc = P.load_json(args.units)
    if not doc or not doc.get("units"):
        P.eprint("ERROR cannot read units.json")
        return 2
    lang = doc.get("lang", "en") if args.lang == "auto" else args.lang

    first_pos: dict[str, tuple[str, int]] = {}
    counts: Counter = Counter()
    variants: dict[str, set[str]] = {}

    for u in doc["units"]:
        text = u.get("text", "")
        cand = en_candidates(text) if lang != "zh" else zh_candidates(text)
        if lang == "mixed":
            cand = en_candidates(text) + zh_candidates(text)
        for term, c in cand.items():
            counts[term] += c
            first_pos.setdefault(term, (u["unit_id"], u.get("char_start", 0)))
            variants.setdefault(term.lower(), set()).add(term)

    pairs = []
    for u in doc["units"]:
        for p in abbrev_pairs(u.get("text", "")):
            p["unit_id"] = u["unit_id"]
            pairs.append(p)

    terms = []
    for term, c in counts.most_common():
        if c < args.min_count:
            continue
        unit_id, offset = first_pos[term]
        abbrev = ""
        for p in pairs:
            if p["full"].lower() == term.lower():
                abbrev = p["abbrev"]
                break
        terms.append({
            "term": term,
            "count": c,
            "first_unit": unit_id,
            "first_char_offset": offset,
            "abbrev": abbrev,
            "variants": sorted(variants.get(term.lower(), {term})),
            "source": term,
            "target": "",
            "locked": False,
            "needs_confirmation": True,
            "note": "工具不自动锁定；请确认 target 与 locked 后再并入 glossary.json",
        })
        if len(terms) >= args.max_terms:
            break

    out = {
        "generated_by": "suggest_glossary.py",
        "policy": "只提候选。locked 必须由用户或任务输入确认，工具不会自动置 true。",
        "lang": lang,
        "min_count": args.min_count,
        "abbrev_pairs": pairs,
        "candidates": terms,
        "next_step": "人工/任务确认后写入 glossary.json（见 references/glossary-format.md）",
    }
    P.dump_json(args.out, out)
    print(f"candidates={len(terms)} abbrev_pairs={len(pairs)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
