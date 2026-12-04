#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 - validate the structural plan before any prose is written.

The plan is authored by the model (it is the only step that needs judgement),
but it is machine-checked against the ledger. A plan that cannot name the
evidence unit behind every slot is rejected here, not discovered later in the
draft.

Usage
-----
    python outline_build.py --ledger /app/work/ledger.json \
        --plan /app/work/plan.json --out /app/work/outline.json

Exit codes: 0 clean, 2 blocking violation, 1 crash.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

GAP_TYPES = {
    "common_limitation", "uncovered_setting", "conflict", "scale_bottleneck",
    "evaluation_gap",
}
BACKGROUND_ROLES = {"context", "constraint", "problem", "consequence"}
MIN_BACKGROUND_UNITS = 2
MIN_GROUPS = 2
MIN_GROUP_MEMBERS = 2
MIN_SECTION_UNITS = 1


def validate(ledger: dict, plan: dict) -> tuple[dict, list[dict]]:
    violations: list[dict] = []
    unit_index = {unit["unit_id"]: unit for unit in ledger["units"]}
    ref_index = {ref["ref_id"]: ref for ref in ledger["refs"]}

    sections = plan.get("sections") or {}
    for key in C.SECTION_ORDER:
        if key not in sections:
            violations.append(C.violation(
                "SECTION_MISSING", f"计划缺少 {key} 部分", section=key))

    # ---- background ------------------------------------------------------
    background = sections.get("background") or []
    if len(background) < MIN_SECTION_UNITS:
        violations.append(C.violation(
            "SECTION_MISSING", "研究背景为空", section="background"))
    roles = set()
    background_units: list[str] = []
    for slot in background:
        roles.add(str(slot.get("role", "")).strip())
        for unit_id in slot.get("units") or []:
            if unit_id not in unit_index:
                violations.append(C.violation(
                    "UNKNOWN_UNIT", f"背景槽位引用了不存在的单元 {unit_id}",
                    slot=slot.get("slot"), unit_id=unit_id))
            else:
                background_units.append(unit_id)
    if "problem" not in roles:
        violations.append(C.violation(
            "BACKGROUND_NO_PROBLEM",
            "研究背景没有任何槽位标注 role=problem（具体未解决问题）"))
    if len(set(background_units)) < MIN_BACKGROUND_UNITS:
        violations.append(C.violation(
            "BACKGROUND_NO_PROBLEM",
            f"研究背景只绑定了 {len(set(background_units))} 个证据单元，"
            f"少于 {MIN_BACKGROUND_UNITS} 个，无法支撑脉络+问题"))

    # ---- related work ----------------------------------------------------
    related = sections.get("related_work") or []
    if len(related) < MIN_GROUPS:
        violations.append(C.violation(
            "RELATED_TOO_FEW_GROUPS",
            f"相关工作只有 {len(related)} 组，少于 {MIN_GROUPS} 组"))
    for group in related:
        gid = group.get("group")
        dimension = str(group.get("dimension") or "").strip()
        members = group.get("members") or []
        if not dimension:
            violations.append(C.violation(
                "RELATED_GROUP_NO_DIMENSION",
                f"分组 {gid} 未给出比较维度", group=gid))
        if len(members) < MIN_GROUP_MEMBERS:
            violations.append(C.violation(
                "RELATED_GROUP_TOO_SMALL",
                f"分组 {gid} 只有 {len(members)} 篇工作，无法横向比较", group=gid))
        for member in members:
            ref_id = member.get("ref")
            if ref_id and ref_id not in ref_index:
                violations.append(C.violation(
                    "RELATED_REF_UNKNOWN",
                    f"分组 {gid} 引用了账本中不存在的文献 {ref_id}",
                    group=gid, ref_id=ref_id))
            for unit_id in member.get("support_units") or []:
                if unit_id not in unit_index:
                    violations.append(C.violation(
                        "UNKNOWN_UNIT",
                        f"分组 {gid} 成员引用了不存在的单元 {unit_id}",
                        group=gid, unit_id=unit_id))

    # ---- gap -------------------------------------------------------------
    gaps = sections.get("gap") or []
    if not gaps:
        violations.append(C.violation("GAP_NONE", "没有研究空白条目", section="gap"))
    for gap in gaps:
        gid = gap.get("gap_id")
        gtype = str(gap.get("type") or "").strip()
        if gtype not in GAP_TYPES:
            violations.append(C.violation(
                "GAP_TYPE_INVALID",
                f"空白 {gid} 的类型 `{gtype}` 不在允许枚举内: {sorted(GAP_TYPES)}",
                gap=gid))
        support = gap.get("support_units") or []
        if not support:
            violations.append(C.violation(
                "GAP_UNSUPPORTED", f"空白 {gid} 没有绑定任何支撑单元", gap=gid))
        limitation_seen = False
        for unit_id in support:
            unit = unit_index.get(unit_id)
            if unit is None:
                violations.append(C.violation(
                    "UNKNOWN_UNIT", f"空白 {gid} 引用了不存在的单元 {unit_id}",
                    gap=gid, unit_id=unit_id))
                continue
            if "limitation" in unit["types"]:
                limitation_seen = True
        if support and not limitation_seen:
            violations.append(C.violation(
                "GAP_SUPPORT_NOT_LIMITATION",
                f"空白 {gid} 的支撑单元里没有限制/不足类语句，空白不是由缺口推出的",
                gap=gid))

    # ---- contribution ----------------------------------------------------
    contributions = sections.get("contribution") or []
    if not contributions:
        violations.append(C.violation(
            "CONTRIB_NONE", "没有贡献条目", section="contribution"))
    for contrib in contributions:
        cid = contrib.get("cid")
        evidence = contrib.get("evidence_units") or []
        if not evidence:
            violations.append(C.violation(
                "CONTRIB_UNBOUND", f"贡献 {cid} 没有绑定方法或结果证据", cid=cid))
        for unit_id in evidence:
            unit = unit_index.get(unit_id)
            if unit is None:
                violations.append(C.violation(
                    "UNKNOWN_UNIT", f"贡献 {cid} 引用了不存在的单元 {unit_id}",
                    cid=cid, unit_id=unit_id))
                continue
            if not ({"method", "result", "limitation"} & set(unit["types"])):
                violations.append(C.violation(
                    "CONTRIB_UNBOUND",
                    f"贡献 {cid} 绑定的单元 {unit_id} 既非方法、结果，也非边界（限制）语句",
                    cid=cid, unit_id=unit_id))

    outline = {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": ledger["case_id"],
        "language": plan.get("language") or ledger["task"].get("language") or "en",
        "sections": {
            "background": background,
            "related_work": related,
            "gap": gaps,
            "contribution": contributions,
        },
        "unit_map": {
            unit_id: {
                "locator": unit_index[unit_id]["locator"],
                "source_id": unit_index[unit_id]["source_id"],
                "types": unit_index[unit_id]["types"],
                "text": unit_index[unit_id]["text"],
            }
            for unit_id in sorted(unit_index)
        },
        "ref_map": {
            ref_id: {
                "authors": ref_index[ref_id].get("authors"),
                "year": ref_index[ref_id].get("year"),
                "title": ref_index[ref_id].get("title"),
                "venue": ref_index[ref_id].get("venue"),
            }
            for ref_id in sorted(ref_index)
        },
        "violations": violations,
        "summary": C.summarize(violations),
    }
    return outline, violations


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2: validate the plan")
    parser.add_argument("--ledger", default="/app/work/ledger.json")
    parser.add_argument("--plan", default="/app/work/plan.json")
    parser.add_argument("--out", default="/app/work/outline.json")
    args = parser.parse_args(argv)

    try:
        ledger = C.read_json(args.ledger)
        plan = C.read_json(args.plan)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL outline_build: {type(exc).__name__}: {exc}\n")
        return 1

    try:
        outline, _ = validate(ledger, plan)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL outline_build: {type(exc).__name__}: {exc}\n")
        return 1

    C.write_json(args.out, outline)
    summary = outline["summary"]
    sys.stdout.write(
        f"outline -> {args.out} | groups={len(outline['sections']['related_work'])} "
        f"gaps={len(outline['sections']['gap'])} "
        f"contribs={len(outline['sections']['contribution'])} "
        f"| errors={summary['errors']} warnings={summary['warnings']}\n")
    for item in outline["violations"]:
        sys.stdout.write(f"  [{item['severity']}] {item['code']}: {item['message']}\n")
    return 0 if summary["errors"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
