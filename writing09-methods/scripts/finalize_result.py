#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""finalize_result.py — 按 case.json 的 output_contract 装配 result.json。

用法：
    python finalize_result.py --case /input/case.json --facts /app/work/facts.json \
        --violations /app/work/violations.json --coverage /app/work/coverage.json \
        --manuscript /app/work/manuscript.md --out /app/output/result.json \
        --manuscript-out /app/output/manuscript.md --report /app/output/result.md

规则：
1. `case_id` 必填，来自 case.json；
2. `output_contract` **逐键映射**，不硬编码任何键名假设；映射不上的键写 `null` 并列入
   `_contract.unmapped_keys`，绝不静默丢弃；
3. 无时间戳、无随机数，重复运行字节级稳定。

退出码：0 成功；2 输入缺失；3 case.json 无 case_id。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mllib as ml  # noqa: E402

VERSION = "0.1.0"

# 键名 → 取值器。按顺序匹配，先匹配者胜。
ROUTES = [
    ("case_id", ("case_id", "caseid", "id")),
    ("manuscript", ("manuscript", "section", "chapter", "methods", "experiment", "text",
                    "draft", "writing", "content", "body")),
    ("param_table", ("param_table", "parameter", "hyperparam", "config_table", "table")),
    ("fact_sources", ("fact", "source", "evidence", "trace", "mapping", "ledger", "citation")),
    ("uncertainty", ("uncertain", "unknown", "gap", "question", "open_issue", "confirm")),
    ("limits", ("limit", "caveat", "boundary", "scope")),
    ("changes", ("change", "revision", "diff", "edit")),
    ("coverage", ("coverage", "complete", "element", "checklist")),
    ("status", ("status", "outcome", "state")),
    ("datasets", ("dataset", "data_description", "split")),
    ("steps", ("step", "procedure", "pipeline", "workflow")),
    ("reproducibility", ("reproduc", "environment", "command", "code_version")),
]


def load_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    try:
        return json.loads(ml.read_text(path)[0])
    except ValueError:
        return default


def param_table_md(facts, limit=40):
    rows = [f for f in facts if f.get("kind") in ("param", "seed", "setting", "version")
            and not f.get("gap")]
    seen, out = set(), ["| 参数 | 取值 | 单位 | 作用对象 | 来源 | 事实 ID |",
                        "|---|---|---|---|---|---|"]
    for f in rows:
        key = (f["name"], f["value"])
        if key in seen:
            continue
        seen.add(key)
        src = f"{f['source']['file']}:{f['source']['line']}"
        out.append(f"| `{f['name']}` | {f['value']} | {f.get('unit') or '—'} | "
                   f"{f.get('kind')} | `{src}` | {f['fact_id']} |")
        if len(out) > limit:
            out.append(f"| … | （其余 {len(rows) - limit} 条见 facts.json） | | | | |")
            break
    if len(out) == 2:
        out.append("| （材料中无可识别参数） | — | — | — | — | — |")
    return "\n".join(out)


def fact_sources(facts, conflicts, gaps):
    return [{
        "fact_id": f["fact_id"], "kind": f.get("kind"), "name": f["name"],
        "value": f["value"], "unit": f.get("unit") or "",
        "source": f.get("source"),
        "conflict": bool(f.get("conflict")), "gap": bool(f.get("gap")),
    } for f in facts]


def route(field, payload):
    key = re.sub(r"[^a-z0-9]+", "_", str(field).lower())
    for target, needles in ROUTES:
        if any(n in key for n in needles):
            return target, payload.get(target)
    return None, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="按 output_contract 装配 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--violations", default=None)
    ap.add_argument("--coverage", default=None)
    ap.add_argument("--manuscript", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--manuscript-out", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)

    for p in (args.case, args.facts, args.manuscript):
        if not os.path.exists(p):
            print(f"ERROR 输入缺失: {p}", file=sys.stderr)
            return 2
    case = load_json(args.case, {}) or {}
    case_id = case.get("case_id") or case.get("id")
    if not case_id:
        print("ERROR case.json 无 case_id", file=sys.stderr)
        return 3

    ledger = load_json(args.facts, {}) or {}
    viol = load_json(args.violations, {}) or {}
    cov = load_json(args.coverage, {}) or {}
    manuscript, _ = ml.read_text(args.manuscript)

    facts = ledger.get("facts", [])
    conflicts = ledger.get("conflicts", [])
    gaps = ledger.get("gaps", [])
    errors = viol.get("summary", {}).get("n_error", 0)
    warns = viol.get("summary", {}).get("n_warn", 0)
    missing = cov.get("summary", {}).get("missing", 0)
    partial = cov.get("summary", {}).get("partial", 0)

    if not manuscript.strip() or not facts:
        status = "blocked"
    elif errors:
        status = "partial"
    elif warns or missing or partial:
        status = "ok_with_warnings"
    else:
        status = "ok"

    limits = []
    if errors:
        limits.append(f"存在 {errors} 条 error 级守恒违规未处理，正文可能含未溯源数值或条件串台。")
    if missing:
        limits.append(f"{missing} 个六要素在材料中无依据，正文以「未报告」占位，未补写。")
    if conflicts:
        limits.append(f"{len(conflicts)} 个参数在材料中取值冲突，正文未擅自择一，已转追问。")
    if ledger.get("notes"):
        limits.append(f"{len(ledger['notes'])} 份材料未能完整读取，见 uncertainty。")
    limits.append("未做统计正确性判断：只核对数值/单位/条件是否与材料一致，不判断实验设计是否合理。")
    limits.append("未生成 LaTeX/PDF 成品；如需排版请用 references 中的编译命令自行产出。")

    uncertainty = []
    for q in cov.get("questions", []):
        uncertainty.append({"id": q["q_id"], "blocking": q["blocking"],
                            "element": q["element"], "question": q["question"],
                            "evidence": q.get("evidence", "")})
    for c in conflicts:
        uncertainty.append({"id": f"C-{c['name']}", "blocking": "blocking",
                            "element": "params",
                            "question": f"「{c['name']}」取值冲突：{c['values']}",
                            "evidence": "; ".join(f"{f['source']['file']}:{f['source']['line']}"
                                                  for f in c["facts"][:4])})

    payload = {
        "case_id": case_id,
        "manuscript": manuscript,
        "param_table": param_table_md(facts),
        "fact_sources": fact_sources(facts, conflicts, gaps),
        "uncertainty": uncertainty,
        "limits": limits,
        "changes": [{"change_id": f"V{i:03d}", "code": v["code"], "severity": v["severity"],
                     "line": v["line"], "message": v["message"]}
                    for i, v in enumerate(viol.get("violations", [])[:50], 1)],
        "coverage": cov.get("items", []),
        "status": status,
        "datasets": [f for f in fact_sources(facts, conflicts, gaps)
                     if f["kind"] in ("dataset", "split")],
        "steps": [f for f in fact_sources(facts, conflicts, gaps) if f["kind"] == "other"][:40],
        "reproducibility": {
            "seed": [f["value"] for f in facts if f["name"] == "seed"],
            "versions": [{"name": f["name"], "value": f["value"]} for f in facts
                         if f["kind"] == "version"][:20],
            "hardware": [{"name": f["name"], "value": f["value"]} for f in facts
                         if f["kind"] == "hardware"][:10],
            "note": "以上均来自材料；材料未给的项目在 uncertainty 中追问，未补默认值。",
        },
    }

    contract = case.get("output_contract") or {}
    result, mapped, unmapped, null_keys = {"case_id": case_id}, {}, [], []
    strict = False
    specs = {}
    if isinstance(contract, dict):
        schema = contract.get("schema", contract)
        if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
            specs = schema["properties"]
            fields = list(specs)
            strict = schema.get("additionalProperties") is False
        elif isinstance(contract.get("fields"), list):
            specs = {str(f.get("name") or f.get("field")): f
                     for f in contract["fields"] if isinstance(f, dict)
                     and (f.get("name") or f.get("field"))}
            fields = list(specs)
            strict = contract.get("additionalProperties") is False
        else:
            fields = list(contract.keys())
    elif isinstance(contract, list):
        fields = [f if isinstance(f, str) else (f.get("name") or f.get("field") or "")
                  for f in contract]
        fields = [f for f in fields if f]
    else:
        fields = []

    for field in fields:
        target, value = route(field, payload)
        if target is None:
            result[field] = None
            unmapped.append(field)
            null_keys.append(field)
        else:
            spec = specs.get(field, {})
            if isinstance(spec, dict) and target == "status" and isinstance(spec.get("enum"), list):
                if value not in spec["enum"]:
                    aliases = {"ok": ("success", "complete"),
                               "ok_with_warnings": ("partial", "success"),
                               "blocked": ("stuck", "failed")}
                    value = next((v for v in aliases.get(value, ()) if v in spec["enum"]), None)
            result[field] = value
            mapped[field] = target

    for key in (() if strict else ("status", "sources", "uncertainty", "changes", "limits", "checks")):
        if key == "sources":
            result.setdefault("sources", fact_sources(facts, conflicts, gaps))
        elif key == "checks":
            result.setdefault("checks", viol.get("checks", {}))
        else:
            result.setdefault(key, payload.get(key if key != "sources" else "fact_sources"))

    contract_audit = {
        "raw_fields": fields,
        "mapped": mapped,
        "unmapped_keys": unmapped,
        "null_keys": null_keys,
        "note": "未识别的键写 null 并记入 unmapped_keys，不静默丢弃。",
    }
    if not strict:
        result["_contract"] = contract_audit
    if not strict:
        result["_meta"] = {
            "generator": f"methods-experiment-writer/{VERSION}",
            "ledger_stats": ledger.get("stats", {}),
            "guard_summary": viol.get("summary", {}),
            "coverage_summary": cov.get("summary", {}),
        }

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write("\n")

    if args.manuscript_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.manuscript_out)) or ".", exist_ok=True)
        with open(args.manuscript_out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(manuscript)

    if args.report:
        write_report(args.report, result, payload, ledger, viol, cov)

    print(f"OK status={status} fields={len(fields)} mapped={len(mapped)} "
          f"unmapped={len(unmapped)} -> {args.out}")
    return 0


def write_report(path, result, payload, ledger, viol, cov):
    s = viol.get("summary", {})
    c = cov.get("summary", {})
    lines = ["# 方法与实验章节 — 交付说明", "",
             f"- case_id: `{result['case_id']}`",
             f"- status: **{payload['status']}**",
             f"- 守恒检查: error {s.get('n_error', 0)} / warn {s.get('n_warn', 0)} / "
             f"binding {len(viol.get('bindings', []))}",
             f"- 六要素: covered {c.get('covered', 0)} / partial {c.get('partial', 0)} / "
             f"missing {c.get('missing', 0)}",
             f"- 材料: {ledger.get('stats', {}).get('n_materials', 0)} 份，"
             f"事实 {ledger.get('stats', {}).get('n_facts', 0)} 条，"
             f"冲突 {ledger.get('stats', {}).get('n_conflicts', 0)}，"
             f"占位缺口 {ledger.get('stats', {}).get('n_gaps', 0)}", "",
             "## 六要素覆盖", "", "| 要素 | 状态 | 正文命中 | 材料事实 |", "|---|---|---|---|"]
    for it in cov.get("items", []):
        lines.append(f"| {it['label']} | {it['status']} | {it['draft_hits']} | {it['ledger_facts']} |")
    lines += ["", "## 待作者确认（不自行补写）", ""]
    if payload["uncertainty"]:
        lines += ["| 编号 | 级别 | 问题 |", "|---|---|---|"]
        for u in payload["uncertainty"]:
            lines.append(f"| {u['id']} | {u['blocking']} | {u['question']} |")
    else:
        lines.append("无。")
    lines += ["", "## 边界", ""] + [f"- {x}" for x in payload["limits"]]
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
