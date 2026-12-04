#!/usr/bin/env python3
"""Step 4: turn the source/edited difference into an addressable change log.

The script does not write the reason for an edit - that is the author's job and
the only part a reviewer can argue with. What it guarantees is that *no* edit
escapes the log: every word-level difference becomes one record with a stable
id, a type guess, the exact fragments and the guards it touched. Empty
rationales are left empty on purpose so they show up as warnings instead of
being silently invented.

Usage:
    python build_changes.py --units units.json --edited edited.json \
        --out changes.json [--glossary glossary.json] [--max-per-unit 40]
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

def _has_connective(text: str) -> bool:
    return any(P.connective_hits(text).values())


HEDGE_WORDS = re.compile(
    r"\b(may|might|suggest\w*|indicat\w*|likely|appear\w*|could|can|cannot)\b"
    r"|可能|表明|提示", re.I)


TYPE_RULES = [
    ("number", lambda a, b: P.extract_numbers(a) != P.extract_numbers(b)),
    ("citation", lambda a, b: bool(P.extract_citations(a) or P.extract_xrefs(a))),
    ("modality", lambda a, b: bool(HEDGE_WORDS.search(a) or HEDGE_WORDS.search(b))),
    ("logic", lambda a, b: _has_connective(a) or _has_connective(b)),
    ("mechanics", lambda a, b: bool(re.fullmatch(r"[\W_]*", a + b))),
]


def guess_type(src_frag: str, edt_frag: str, glossary: list[dict]) -> str:
    for g in glossary:
        t = (g.get("target") or "")
        s = (g.get("source") or "")
        if t and (t in edt_frag or t in src_frag):
            return "terminology"
        if s and (s in src_frag or s in edt_frag):
            return "terminology"
    for name, test in TYPE_RULES:
        try:
            if test(src_frag, edt_frag):
                return name
        except Exception:  # noqa: BLE001
            continue
    return "wording"


def guards_touched(src: str, edt: str) -> list[str]:
    touched = []
    if P.extract_numbers(src) != P.extract_numbers(edt):
        touched.append("numbers")
    if P.extract_citations(src) != P.extract_citations(edt):
        touched.append("citations")
    if P.extract_xrefs(src) != P.extract_xrefs(edt):
        touched.append("xrefs")
    if P.extract_equations(src) != P.extract_equations(edt):
        touched.append("equations")
    if P.hedge_profile(src) != P.hedge_profile(edt):
        touched.append("hedges")
    if P.negation_hits(src) != P.negation_hits(edt):
        touched.append("negation")
    if P.connective_hits(src) != P.connective_hits(edt):
        touched.append("connectives")
    return touched


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--edited", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--max-per-unit", type=int, default=40)
    ap.add_argument("--todo", default=None)
    args = ap.parse_args()

    units_doc = P.load_json(args.units)
    edited_doc = P.load_json(args.edited)
    if units_doc is None or edited_doc is None:
        P.eprint("ERROR cannot read units.json / edited.json")
        return 2
    glossary = P.load_json(args.glossary, []) if args.glossary else []
    if isinstance(glossary, dict):
        glossary = glossary.get("entries", [])
    edited_by_id = {e["unit_id"]: e for e in edited_doc.get("units", []) if e.get("unit_id")}

    changes = []
    n = 0
    for u in units_doc["units"]:
        e = edited_by_id.get(u["unit_id"])
        if not e:
            continue
        src, edt = u["text"], e.get("text", "")
        if src.strip() == edt.strip():
            continue
        ops = P.word_diff(src, edt)
        if not ops:
            n += 1
            changes.append({
                "change_id": f"C-{n:04d}",
                "unit_id": u["unit_id"],
                "type": "mechanics",
                "source_text": src[:120],
                "edited_text": edt[:120],
                "rationale": "",
                "guards_touched": guards_touched(src, edt),
                "review": "pending",
            })
            continue
        if len(ops) > args.max_per_unit:
            ops = [{"op": "replace",
                    "src": " ".join(o["src"] for o in ops if o["src"]),
                    "edt": " ".join(o["edt"] for o in ops if o["edt"])}]
        for o in ops:
            n += 1
            frag_s, frag_e = o.get("src", ""), o.get("edt", "")
            changes.append({
                "change_id": f"C-{n:04d}",
                "unit_id": u["unit_id"],
                "type": guess_type(frag_s, frag_e, glossary),
                "source_text": frag_s,
                "edited_text": frag_e,
                "rationale": "",
                "guards_touched": guards_touched(frag_s, frag_e),
                "similarity": round(P.similarity(src, edt), 3),
                "review": "pending",
            })

    out = {
        "case_id": edited_doc.get("case_id") or units_doc.get("case_id"),
        "generated_by": "build_changes.py",
        "note": "rationale 由作者填写；空值会在机检中报 CHANGE_RATIONALE_MISSING。",
        "change_count": len(changes),
        "changes": changes,
    }
    P.dump_json(args.out, out)

    if args.todo:
        lines = ["# 待补理由的修改", ""]
        for c in changes:
            if not c["rationale"]:
                lines.append(f"- `{c['change_id']}` {c['unit_id']} [{c['type']}] "
                             f"{c['source_text']!r} -> {c['edited_text']!r}")
        lines += ["", "类型枚举：grammar / wording / terminology / modality / logic / "
                      "mechanics / structure / clarity / register / rewrite", ""]
        os.makedirs(os.path.dirname(os.path.abspath(args.todo)), exist_ok=True)
        with open(args.todo, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    print(f"changes={len(changes)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
