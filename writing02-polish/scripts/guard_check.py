#!/usr/bin/env python3
"""Step 3: machine-check a polished text against the source.

This is the part of polishing that can be decided without judgement: numbers,
units, citations, cross-references, equations, hedge strength, negation,
logical connectives, locked terminology, abbreviation form, structure and
coverage. Everything else (is the grammar now correct? is the register right?)
is left to human review - the checker says so instead of pretending.

v2: hedge / negation / connective checks run **sentence by sentence** when the
sentences can be paired reliably. When pairing is unreliable the checker falls
back to unit level and emits `SENTENCE_PAIR_UNRELIABLE` - it never forces a
pass. Bilingual input (`target` instead of `text`) is accepted transparently.

Usage:
    python guard_check.py --units units.json --edited edited.json \
        --out violations.json [--glossary glossary.json] \
        [--changes changes.json] [--report guard_report.md] \
        [--min-similarity 0.55]

Exit codes:
    0  no error-level violation
    1  at least one error-level violation
    2  bad input / cannot read
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

CLAIM_VERBS = {
    "suggest", "suggests", "suggested", "indicate", "indicates", "indicated",
    "show", "shows", "showed", "shown", "demonstrate", "demonstrates",
    "find", "finds", "found", "report", "reports", "reported", "conclude",
    "concludes", "concluded", "observe", "observes", "observed", "propose",
    "proposes", "proposed", "hypothesize", "hypothesized", "argue", "argues",
    "associated", "correlate", "correlates", "correlated", "predict",
    "predicts", "predicted",
    "表明", "提示", "显示", "发现", "报道", "认为", "推测", "相关",
}

SEVERITY = {
    "COVERAGE_MISSING_UNIT": "error",
    "COVERAGE_DUPLICATE_UNIT": "error",
    "COVERAGE_UNKNOWN_UNIT": "error",
    "EMPTY_EDIT": "error",
    "BILINGUAL_MISSING_TARGET": "warn",
    "NUM_MISMATCH": "error",
    "CITATION_MISMATCH": "error",
    "XREF_MISMATCH": "error",
    "EQUATION_CHANGED": "error",
    "NEGATION_CHANGED": "error",
    "HEDGE_STRENGTHENED": "error",
    "HEDGE_DROPPED": "error",
    "CAUSAL_ADDED": "error",
    "TERM_LOCKED_MISSING": "error",
    "CHANGE_UNRECORDED": "error",
    "CHANGE_UNKNOWN_UNIT": "error",
    "UNIT_CHANGED": "warn",
    "HEDGE_WEAKENED": "warn",
    "STAT_CLAIM_DROPPED": "warn",
    "RELATION_DROPPED": "warn",
    "CONDITION_ADDED": "warn",
    "RELATION_ADDED": "warn",
    "TERM_VARIANT": "warn",
    "ABBREV_FORM": "warn",
    "ABBREV_UNDEFINED": "warn",
    "REWRITE_EXCESSIVE": "warn",
    "SENTENCE_COUNT_CHANGED": "warn",
    "SENTENCE_PAIR_UNRELIABLE": "warn",
    "SENTENCE_UNPAIRED": "warn",
    "STRUCTURE_CHANGED": "warn",
    "LANG_MIXED": "warn",
    "CHANGE_RATIONALE_MISSING": "warn",
    "CHANGE_SPAN_NOT_FOUND": "warn",
}

# codes that a `declared` entry may NOT waive
NON_WAIVABLE = {"NUM_MISMATCH", "CITATION_MISMATCH", "NEGATION_CHANGED",
                "XREF_MISMATCH", "EQUATION_CHANGED"}


def edited_text(unit_entry: dict) -> str:
    """Accept both mono (`text`) and bilingual (`target`) shapes."""
    if not isinstance(unit_entry, dict):
        return ""
    return (unit_entry.get("text") or unit_entry.get("target") or "")


def add(vs, code, unit_id, detail, source="", edited="", declared=None):
    sev = SEVERITY.get(code, "warn")
    entry = {
        "code": code,
        "severity": sev,
        "unit_id": unit_id,
        "detail": detail,
        "source": source[:400],
        "edited": edited[:400],
        "declared": bool(declared),
    }
    if declared and code not in NON_WAIVABLE:
        entry["severity"] = "accepted"
        entry["declared_reason"] = declared
    vs.append(entry)


# --------------------------------------------------------------------------
# sentence-level comparisons
# --------------------------------------------------------------------------

def _tier(profile: dict) -> int:
    if profile["strong"]:
        return 3
    if profile["moderate"]:
        return 2
    if profile["weak"]:
        return 1
    return 0


def hedge_check(src: str, edt: str, where: str, vs, decl, scope: str):
    hs, he = P.hedge_profile(src), P.hedge_profile(edt)
    src_any = hs["strong"] or hs["moderate"] or hs["weak"]
    edt_any = he["strong"] or he["moderate"] or he["weak"]
    new_strong = [c for c in he["strong"] if c not in hs["strong"]]
    if new_strong and (hs["moderate"] or hs["weak"]):
        add(vs, "HEDGE_STRENGTHENED", where,
            f"[{scope}] 新增确定语气 {new_strong}（原文仅有 {hs['moderate'] + hs['weak']}）",
            src, edt, decl("HEDGE_STRENGTHENED"))
    if src_any and not edt_any:
        low = " " + src.lower() + " "
        claim = any(v in low for v in CLAIM_VERBS) or bool(hs["stat"])
        add(vs, "HEDGE_DROPPED", where,
            f"[{scope}] 原文限定词 {hs['strong'] + hs['moderate'] + hs['weak']} 消失，"
            "结论被加强为事实断言", src, edt, decl("HEDGE_DROPPED"))
        if not claim and not decl("HEDGE_DROPPED"):
            vs[-1]["severity"] = "warn"
    if hs["strong"] and not he["strong"] and (he["moderate"] or he["weak"]):
        add(vs, "HEDGE_WEAKENED", where,
            f"[{scope}] 原文强断言 {hs['strong']} 被弱化", src, edt,
            decl("HEDGE_WEAKENED"))
    if hs["stat"] and not he["stat"]:
        add(vs, "STAT_CLAIM_DROPPED", where,
            f"[{scope}] 统计显著性表述 {hs['stat']} 消失，需确认不是漏改",
            src, edt, decl("STAT_CLAIM_DROPPED"))


def negation_check(src: str, edt: str, where: str, vs, decl, scope: str):
    ns, ne = P.negation_hits(src), P.negation_hits(edt)
    if len(ns) != len(ne):
        add(vs, "NEGATION_CHANGED", where,
            f"[{scope}] 否定线索数量变化 {ns} -> {ne}", src, edt,
            decl("NEGATION_CHANGED"))


def connective_check(src: str, edt: str, where: str, vs, decl, scope: str):
    cs, ce = P.connective_hits(src), P.connective_hits(edt)
    for kind in ("causal", "conditional", "concessive", "contrast"):
        s, t = cs[kind], ce[kind]
        if s and not t:
            add(vs, "RELATION_DROPPED", where,
                f"[{scope}] {kind} 关系线索 {s} 消失", src, edt,
                decl("RELATION_DROPPED"))
        elif t and not s:
            code = "CAUSAL_ADDED" if kind == "causal" else (
                "CONDITION_ADDED" if kind == "conditional" else "RELATION_ADDED")
            add(vs, code, where, f"[{scope}] 原文无 {kind} 线索，改文新增 {t}",
                src, edt, decl(code))


def check_sentences(u, edt, vs, decl, cross_lang=False):
    """Pair sentences and run hedge/negation/connective checks per pair.

    Cross-language (bilingual) units are not paired sentence by sentence: token
    similarity across languages is meaningless. The hedge/negation/connective
    lexicons cover both Chinese and English, so the unit-level comparison is
    still informative there.
    """
    src_sents = [s["text"] for s in (u.get("sentences") or [])]
    spans = P.split_sentences(edt)
    edt_sents = [edt[s:e] for s, e in spans]
    if not src_sents and not edt_sents:
        return
    uid = u["unit_id"]

    if cross_lang:
        hedge_check(u["text"], edt, uid, vs, decl, "双语单元级")
        negation_check(u["text"], edt, uid, vs, decl, "双语单元级")
        connective_check(u["text"], edt, uid, vs, decl, "双语单元级")
        return

    pairing = P.pair_sentences(src_sents, edt_sents)

    if not pairing["reliable"]:
        add(vs, "SENTENCE_PAIR_UNRELIABLE", uid,
            f"句级配对覆盖率 {pairing['coverage']}（{len(src_sents)} 句 -> "
            f"{len(edt_sents)} 句），改用单元级检查；结论需人工复核",
            u["text"], edt, decl("SENTENCE_PAIR_UNRELIABLE"))
        hedge_check(u["text"], edt, uid, vs, decl, "单元级")
        negation_check(u["text"], edt, uid, vs, decl, "单元级")
        connective_check(u["text"], edt, uid, vs, decl, "单元级")
        return

    for i, j in pairing["pairs"]:
        where = f"{uid}/S{i + 1}"
        hedge_check(src_sents[i], edt_sents[j], where, vs, decl, f"句 {i + 1}")
        negation_check(src_sents[i], edt_sents[j], where, vs, decl, f"句 {i + 1}")
        connective_check(src_sents[i], edt_sents[j], where, vs, decl, f"句 {i + 1}")

    for i in pairing["unmatched_src"]:
        add(vs, "SENTENCE_UNPAIRED", f"{uid}/S{i + 1}",
            f"原文第 {i + 1} 句在改文中找不到对应句（可能被合并或删除）",
            src_sents[i], "", decl("SENTENCE_UNPAIRED"))
    for j in pairing["unmatched_edt"]:
        txt = edt_sents[j]
        conn = P.connective_hits(txt)
        if conn["causal"] and not P.connective_hits(u["text"])["causal"]:
            add(vs, "CAUSAL_ADDED", f"{uid}/T{j + 1}",
                f"改文第 {j + 1} 句为新增句，且含因果线索 {conn['causal']}",
                "", txt, decl("CAUSAL_ADDED"))
        if P.negation_hits(txt) and not P.negation_hits(u["text"]):
            add(vs, "NEGATION_CHANGED", f"{uid}/T{j + 1}",
                f"改文第 {j + 1} 句为新增句，且含否定线索 {P.negation_hits(txt)}",
                "", txt, decl("NEGATION_CHANGED"))


# --------------------------------------------------------------------------
# unit-level comparisons
# --------------------------------------------------------------------------

def check_unit(u, e, vs, glossary, min_sim, case_lang, cross_lang=False):
    uid = u["unit_id"]
    src = u["text"]
    edt = edited_text(e)
    declared_map = {}
    for d in (e.get("declared") or []) if isinstance(e, dict) else []:
        code = d.get("code") or d.get("rule")
        reason = (d.get("reason") or "").strip()
        if code and reason:
            declared_map[code] = reason

    def decl(code):
        return declared_map.get(code)

    if isinstance(e, dict) and "target" in e and "text" not in e:
        if not (e.get("target") or "").strip() and (e.get("source") or "").strip():
            add(vs, "BILINGUAL_MISSING_TARGET", uid,
                "双语模式下该单元缺少 target，已按原文保留并标记缺口",
                src, "", decl("BILINGUAL_MISSING_TARGET"))

    if not edt.strip():
        add(vs, "EMPTY_EDIT", uid, "润色结果为空，原文非空", src, edt, decl("EMPTY_EDIT"))
        return

    gs = u.get("guards") or P.extract_guards(src, glossary)

    # numbers / units
    gnums = P.extract_numbers(edt)
    dnum = P.multiset_diff(gs["numbers"], gnums)
    if dnum["missing"] or dnum["added"]:
        add(vs, "NUM_MISMATCH", uid,
            f"数字不守恒 丢失={dnum['missing']} 新增={dnum['added']}",
            src, edt, decl("NUM_MISMATCH"))
    else:
        dq = P.multiset_diff(gs["quantities"], P.extract_quantities(edt))
        if dq["missing"] or dq["added"]:
            add(vs, "UNIT_CHANGED", uid,
                f"数值未变但量纲/单位写法变化 丢失={dq['missing']} 新增={dq['added']}",
                src, edt, decl("UNIT_CHANGED"))

    # citations / xrefs / equations
    for key, code, label, fn in (
        ("citations", "CITATION_MISMATCH", "引用标记", P.extract_citations),
        ("xrefs", "XREF_MISMATCH", "图表/公式指向", P.extract_xrefs),
        ("equations", "EQUATION_CHANGED", "公式", P.extract_equations),
    ):
        d = P.multiset_diff(gs[key], fn(edt))
        if d["missing"] or d["added"]:
            add(vs, code, uid,
                f"{label}不守恒 丢失={d['missing']} 新增={d['added']}",
                src, edt, decl(code))

    # locked terminology
    for hit in gs["terms"]:
        if not hit["locked"] or not hit["target"]:
            continue
        if hit["target"].lower() not in edt.lower():
            add(vs, "TERM_LOCKED_MISSING", uid,
                f"术语 {hit['source']!r} 锁定为 {hit['target']!r}，改文未出现",
                src, edt, decl("TERM_LOCKED_MISSING"))

    # minimal edit
    if src.strip() != edt.strip():
        sim = P.similarity(src, edt)
        if sim < min_sim:
            add(vs, "REWRITE_EXCESSIVE", uid,
                f"词级相似度 {sim:.2f} < {min_sim}：疑似整段重写，违反最小编辑原则",
                src, edt, decl("REWRITE_EXCESSIVE"))
    n_edt_sents = len(P.split_sentences(edt))
    if len(u.get("sentences") or []) and n_edt_sents != len(u["sentences"]):
        add(vs, "SENTENCE_COUNT_CHANGED", uid,
            f"句数 {len(u['sentences'])} -> {n_edt_sents}：合句/拆句需在修改记录中声明",
            src, edt, decl("SENTENCE_COUNT_CHANGED"))

    # language mix
    if case_lang == "en" and P.cjk_ratio(edt) > 0.15:
        add(vs, "LANG_MIXED", uid,
            f"英文任务中出现大段中文（CJK 占比 {P.cjk_ratio(edt):.2f}）",
            src, edt, decl("LANG_MIXED"))
    if case_lang == "zh" and P.cjk_ratio(edt) < 0.15 and len(edt) > 40:
        add(vs, "LANG_MIXED", uid,
            f"中文任务中改文几乎无中文（CJK 占比 {P.cjk_ratio(edt):.2f}）",
            src, edt, decl("LANG_MIXED"))

    check_sentences(u, edt, vs, decl, cross_lang)


def check_structure(units, edited_by_id, vs):
    seq_src = [(u["unit_id"], u["block"], u.get("level", 0)) for u in units]
    seq_edt = []
    for u in units:
        e = edited_by_id.get(u["unit_id"])
        if not e:
            continue
        etext = edited_text(e)
        btype, level = P.classify_block(etext) if etext.strip() else (
            u["block"], u.get("level", 0))
        seq_edt.append((u["unit_id"], btype, level))
        if u["block"] == "heading" and level != u.get("level", 0):
            add(vs, "STRUCTURE_CHANGED", u["unit_id"],
                f"标题层级 {u.get('level')} -> {level}", u["text"], etext, None)
    src_types = [b for _, b, _ in seq_src]
    edt_types = [b for _, b, _ in seq_edt]
    if src_types != edt_types:
        for i, (a, b) in enumerate(zip(src_types, edt_types)):
            if a != b:
                add(vs, "STRUCTURE_CHANGED", units[i]["unit_id"],
                    f"块类型 {a} -> {b}", units[i]["text"],
                    edited_text(edited_by_id.get(units[i]["unit_id"], {})), None)
                break


def check_abbrev(full_text_src: str, full_text_edt: str, vs):
    def scan(text):
        defs, uses = {}, []
        for m in re.finditer(
                r"([A-Za-z][A-Za-z\-]*(?:\s+[A-Za-z][A-Za-z\-]*){0,4})\s*\(([A-Z]{2,6})\)",
                text):
            defs.setdefault(m.group(2), m.start())
        for m in re.finditer(r"\b([A-Z]{2,6})\b", text):
            uses.append((m.group(1), m.start()))
        return defs, uses

    defs_s, _ = scan(full_text_src)
    defs_e, uses_e = scan(full_text_edt)
    for abbr, pos in defs_e.items():
        if abbr in defs_s and pos > defs_s[abbr] + 200:
            add(vs, "ABBREV_FORM", "-",
                f"缩写 {abbr} 在改文中被重复定义（首次定义后不应再展开）", "", "")
    for abbr, pos in uses_e:
        if abbr in defs_e and pos < defs_e[abbr]:
            add(vs, "ABBREV_UNDEFINED", "-",
                f"缩写 {abbr} 首次使用早于其定义位置", "", "")
            break


def check_changes(changes, edited_by_id, units_by_id, vs):
    seen = set()
    for c in changes:
        uid = c.get("unit_id")
        if uid not in units_by_id:
            add(vs, "CHANGE_UNKNOWN_UNIT", str(uid),
                f"修改记录指向不存在的单元 {uid}", "", "")
            continue
        seen.add(uid)
        if not (c.get("rationale") or "").strip() or \
                (c.get("rationale") or "").strip().upper() in {"TODO", "TBD", "..."}:
            add(vs, "CHANGE_RATIONALE_MISSING", uid,
                f"修改 {c.get('change_id')} 缺少理由", "", "")
        etext = edited_text(edited_by_id.get(uid, {}))
        stext = units_by_id[uid]["text"]
        qs = c.get("source_text") or ""
        qe = c.get("edited_text") or ""
        if qs and qs not in stext:
            add(vs, "CHANGE_SPAN_NOT_FOUND", uid,
                f"修改 {c.get('change_id')} 的原文片段在源文本中找不到", qs, "")
        if qe and qe not in etext:
            add(vs, "CHANGE_SPAN_NOT_FOUND", uid,
                f"修改 {c.get('change_id')} 的改文片段在改文中找不到", "", qe)
    for uid, e in edited_by_id.items():
        if uid not in units_by_id:
            continue
        if units_by_id[uid]["text"].strip() == edited_text(e).strip():
            continue
        if uid not in seen:
            add(vs, "CHANGE_UNRECORDED", uid,
                "该单元有改动但没有任何修改记录", units_by_id[uid]["text"],
                edited_text(e))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--edited", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--changes", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--min-similarity", type=float, default=0.55)
    args = ap.parse_args()

    units_doc = P.load_json(args.units)
    edited_doc = P.load_json(args.edited)
    if units_doc is None or edited_doc is None:
        P.eprint("ERROR cannot read units.json / edited.json")
        return 2
    glossary = P.load_json(args.glossary, []) if args.glossary else []
    if isinstance(glossary, dict):
        glossary = glossary.get("entries", [])
    changes = P.load_json(args.changes, []) if args.changes else []
    if isinstance(changes, dict):
        changes = changes.get("changes", [])

    units = units_doc["units"]
    units_by_id = {u["unit_id"]: u for u in units}
    edited_units = edited_doc.get("units", [])
    edited_by_id = {}
    vs: list[dict] = []
    for e in edited_units:
        uid = e.get("unit_id")
        if uid in edited_by_id:
            add(vs, "COVERAGE_DUPLICATE_UNIT", str(uid), "同一单元出现多次", "", "")
        edited_by_id[uid] = e

    for uid in edited_by_id:
        if uid not in units_by_id:
            add(vs, "COVERAGE_UNKNOWN_UNIT", str(uid), "改文包含源文本中不存在的单元", "", "")
    order = [u["unit_id"] for u in edited_units if u.get("unit_id") in units_by_id]
    expected = [u["unit_id"] for u in units if u["unit_id"] in edited_by_id]
    if order != expected:
        add(vs, "STRUCTURE_CHANGED", "-", "单元顺序与原文不一致", "", "")

    case_lang = edited_doc.get("lang") or units_doc.get("lang", "unknown")
    bilingual = bool(edited_doc.get("bilingual")) or any(
        isinstance(e, dict) and "target" in e for e in edited_units)
    src_lang = units_doc.get("lang")
    tgt_lang = edited_doc.get("lang") or src_lang
    cross_lang = bool(bilingual and src_lang and tgt_lang and src_lang != tgt_lang
                      and "mixed" not in (src_lang, tgt_lang))
    for u in units:
        e = edited_by_id.get(u["unit_id"])
        if e is None:
            add(vs, "COVERAGE_MISSING_UNIT", u["unit_id"],
                "该单元没有润色结果（漏段）", u["text"][:200], "")
            continue
        check_unit(u, e, vs, glossary, args.min_similarity, case_lang,
                   cross_lang)

    check_structure(units, edited_by_id, vs)
    if changes:
        check_changes(changes, edited_by_id, units_by_id, vs)

    full_src = "\n".join(u["text"] for u in units)
    full_edt = "\n".join(edited_text(edited_by_id.get(u["unit_id"]) or {}) for u in units)
    check_abbrev(full_src, full_edt, vs)

    by_code: dict[str, int] = {}
    for v in vs:
        by_code[v["code"]] = by_code.get(v["code"], 0) + 1
    errors = [v for v in vs if v["severity"] == "error"]
    warns = [v for v in vs if v["severity"] == "warn"]
    accepted = [v for v in vs if v["severity"] == "accepted"]

    report = {
        "case_id": edited_doc.get("case_id") or units_doc.get("case_id"),
        "bilingual": bilingual,
        "cross_language": cross_lang,
        "checked_units": len(units),
        "edited_units": len(edited_by_id),
        "min_similarity": args.min_similarity,
        "summary": {
            "violations": len(vs),
            "errors": len(errors),
            "warnings": len(warns),
            "accepted_declared": len(accepted),
            "by_code": by_code,
            "sentence_level": any(v["code"] in (
                "SENTENCE_PAIR_UNRELIABLE", "SENTENCE_UNPAIRED") for v in vs),
        },
        "violations": vs,
        "not_checked": [
            "语法是否正确（需人工/模型判断）",
            "语域是否贴合目标文体（需人工判断）",
            "改写是否提升了可读性（需人工判断）",
            "科学结论是否被曲解（脚本只保证线索守恒，不保证语义等价）",
            "句级配对不可靠时，限定/否定/连接只做单元级兜底（见 SENTENCE_PAIR_UNRELIABLE）",
            "双语跨语言时不做句级配对，限定/否定/连接按单元级比较（词表覆盖中英）",
        ],
    }
    P.dump_json(args.out, report)

    if args.report:
        lines = ["# 机检报告", "",
                 f"- 单元：{len(units)}，已改：{len(edited_by_id)}"
                 f"{'（双语）' if bilingual else ''}",
                 f"- 错误 {len(errors)} / 警告 {len(warns)} / 已声明 {len(accepted)}", ""]
        if vs:
            lines += ["| 严重度 | 代码 | 单元 | 说明 |", "|---|---|---|---|"]
            for v in vs:
                lines.append(f"| {v['severity']} | `{v['code']}` | {v['unit_id']} | "
                             f"{v['detail'].replace('|', '/')} |")
        else:
            lines.append("无机检违规。")
        lines += ["", "## 本检查器不判断的内容", ""]
        lines += [f"- {x}" for x in report["not_checked"]]
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    print(f"violations={len(vs)} errors={len(errors)} warnings={len(warns)} "
          f"accepted={len(accepted)} -> {args.out}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
