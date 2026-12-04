#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 5 - render deliverables and map them onto the runtime contract.

Produces, under the output directory:

    manuscript.md   clean prose, markers stripped, references appendix
    evidence.json   claim -> unit -> locator -> source, one row per claim
    review.md       human review sheet (the 5-minute audit path)
    canonical.json  full internal record (status / sources / uncertainty / changes)
    result.json     contract-shaped result, every declared field present

`result.json` carries *only* `case_id`, the declared `output_contract` fields,
`status`, and `_unmapped` when a field could not be mapped. Everything else
lives in `canonical.json` so a strict schema still validates.

Usage
-----
    python render_output.py --ledger /app/work/ledger.json \
        --draft /app/work/draft.md --bindings /app/work/bindings.json \
        --guard /app/work/guard.json --outline /app/work/outline.json \
        --out-dir /app/output

Exit codes: 0 clean, 2 partial (blocking violations), 1 crash.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

DEFAULT_FIELDS = [
    "introduction", "related_work", "research_gap", "contributions",
    "citations", "sources", "evidence", "status", "uncertainty", "changes",
    "limits",
]

# key -> canonical slot. Ordered: first match wins.
FIELD_RULES = [
    ("introduction", [r"intro", r"background", r"引言", r"背景", r"开篇"]),
    ("related_work", [r"related", r"literature", r"相关工作", r"相关研究", r"综述"]),
    ("research_gap", [r"gap", r"空白", r"缺口", r"novelty"]),
    ("contributions", [r"contribut", r"贡献"]),
    ("citations", [r"citation", r"reference", r"bibliograph", r"引用", r"参考文献"]),
    # `sources` must be resolved before the evidence patterns: the contract names
    # "sources" as a required block, and it is not the same thing as evidence.
    ("sources", [r"^sources?$", r"sources?_used", r"source_list", r"source_files",
                 r"input_sources", r"来源清单", r"材料清单", r"^来源$"]),
    ("evidence", [r"evidence", r"source_map", r"provenance", r"来源", r"证据", r"事实"]),
    ("manuscript", [r"manuscript", r"draft", r"article", r"paper", r"稿件", r"全文"]),
    ("uncertainty", [r"uncertain", r"不确定"]),
    ("changes", [r"change", r"diff", r"修改", r"变更"]),
    ("limits", [r"limit", r"boundary", r"边界", r"限制"]),
    ("status", [r"^status$", r"状态"]),
    ("case_id", [r"case_?id", r"案例"]),
]


def decide_status(ledger: dict, guard: dict) -> str:
    """Single source of truth for `status`.

    `blocked` means the material itself could not be read, so there is nothing
    to review; `partial` means the draft exists but still has blocking defects.
    """
    if not (ledger.get("units") or []):
        return "blocked"
    return "ok" if guard["summary"]["errors"] == 0 else "partial"


def canonical_slot(field_name: str) -> str | None:
    low = field_name.lower()
    for slot, patterns in FIELD_RULES:
        for pattern in patterns:
            if re.search(pattern, low):
                return slot
    return None


def build_reference_list(ledger: dict, used: list[str], style: str) -> list[str]:
    ref_index = {ref["ref_id"]: ref for ref in ledger["refs"]}
    lines = []
    for order, ref_id in enumerate(used, start=1):
        ref = ref_index.get(ref_id) or {}
        authors = ref.get("authors") or "（作者缺失）"
        year = ref.get("year") or "（年份缺失）"
        title = ref.get("title") or "（题名缺失）"
        venue = ref.get("venue") or "（来源缺失）"
        if style == "numeric":
            lines.append(f"[{order}] {authors} ({year}). {title}. {venue}.")
        else:
            lines.append(f"- {authors} ({year}). {title}. {venue}.")
    return lines


def assemble_manuscript(parsed: dict, ledger: dict, bindings: dict,
                        style: str) -> tuple[str, list[str]]:
    order = [("background", "1 研究背景 / Background"),
             ("related_work", "2 相关工作 / Related Work"),
             ("gap", "3 研究空白 / Research Gap"),
             ("contribution", "4 本文贡献 / Contributions")]
    zh = C.guess_language(" ".join(parsed["sections"].values())) == "zh"
    blocks = []
    for key, heading in order:
        body = parsed["sections"].get(key) or ""
        if not body:
            continue
        title = heading.split(" / ")[0] if zh else heading.split(" / ")[-1]
        blocks.append(f"## {title}\n\n{C.strip_markers(body).strip()}")
    used = sorted(bindings.get("ref_usage", {}).keys())
    if used:
        ref_title = "参考文献" if zh else "References"
        lines = build_reference_list(ledger, used, style)
        blocks.append(f"## {ref_title}\n\n" + "\n".join(lines))
    return "\n\n".join(blocks).strip() + "\n", used


def build_evidence(parsed: dict, bindings: dict, guard: dict) -> dict:
    rows = []
    flagged = {}
    for item in guard.get("violations", []):
        text = item.get("text")
        if text:
            flagged.setdefault(text, []).append(item["code"])
    for item in bindings["bindings"]:
        if item["kind"] != "sentence":
            continue
        if not item["units"] and not item["refs"]:
            continue
        rows.append({
            "section": item["section"],
            "claim": item["text"],
            "units": [{"unit_id": u["unit_id"], "locator": u["locator"],
                       "source_id": u["source_id"], "types": u["types"]}
                      for u in item["units"]],
            "refs": [r["ref_id"] for r in item["refs"]],
            "flags": sorted(set(flagged.get(item["text"], []))),
        })
    return {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": bindings["case_id"],
        "claims": rows,
        "coverage": bindings.get("coverage", {}),
        "unused_refs": bindings.get("unused_refs", []),
    }


def build_review(parsed: dict, bindings: dict, guard: dict, outline: dict | None) -> str:
    lines = ["# 复核单 / Review Sheet", "",
             "每一行是一句进入稿件的断言。`units` 是它的证据锚点，"
             "`refs` 是它引用的文献，`flags` 是机器告警。", ""]
    lines.append("| 节 | 句 | 证据 | 文献 | 告警 |")
    lines.append("|---|---|---|---|---|")
    for item in bindings["bindings"]:
        if item["kind"] != "sentence":
            continue
        units = ", ".join(u["unit_id"] for u in item["units"]) or "—"
        refs = ", ".join(r["ref_id"] for r in item["refs"]) or "—"
        flags = ",".join(sorted({v["code"] for v in guard["violations"]
                                 if v.get("text") == item["text"]})) or "—"
        snippet = item["text"].replace("|", "\\|")
        if len(snippet) > 90:
            snippet = snippet[:90] + "…"
        lines.append(f"| {item['section']} | {snippet} | {units} | {refs} | {flags} |")
    lines.append("")
    if outline:
        lines.append("## 空白推导 / Gap derivation")
        lines.append("")
        for gap in (outline.get("sections") or {}).get("gap") or []:
            support = ", ".join(gap.get("support_units") or [])
            lines.append(f"- `{gap.get('gap_id')}` ({gap.get('type')}) → {support}")
        lines.append("")
        lines.append("## 贡献对照 / Contribution alignment")
        lines.append("")
        for contrib in (outline.get("sections") or {}).get("contribution") or []:
            evidence = ", ".join(contrib.get("evidence_units") or [])
            anchors = ", ".join(contrib.get("anchors") or []) or "—"
            lines.append(f"- `{contrib.get('cid')}` → {evidence} (anchors: {anchors})")
    return "\n".join(lines) + "\n"


def build_canonical(ledger: dict, parsed: dict, bindings: dict, guard: dict,
                    outline: dict | None, used_refs: list[str]) -> dict:
    unit_index = {unit["unit_id"]: unit for unit in ledger["units"]}
    ref_index = {ref["ref_id"]: ref for ref in ledger["refs"]}
    lang = C.guess_language(" ".join(parsed["sections"].values()) or "")

    def t(zh: str, en: str) -> str:
        return en if lang == "en" else zh

    uncertainty = []
    for item in ledger["violations"]:
        if item["severity"] == "warning":
            uncertainty.append({"code": item["code"], "detail": item["message"]})
    for item in guard["violations"]:
        uncertainty.append({"code": item["code"], "detail": item["message"],
                            "section": item.get("section")})
    for ref_id in used_refs:
        ref = ref_index.get(ref_id) or {}
        missing = [f for f in ("authors", "year", "title", "venue") if not ref.get(f)]
        if missing:
            uncertainty.append({
                "code": "INCOMPLETE_METADATA",
                "detail": t(f"{ref_id} 缺 {','.join(missing)}，投稿前需人工补全",
                            f"{ref_id} is missing {','.join(missing)}; complete it before submission"),
                "ref_id": ref_id,
            })
    limits = []
    if ledger["stats"]["refs"] == 0:
        limits.append(t("输入材料未包含参考文献表，无法核对引用元数据",
                        "the input contains no reference list, so citation metadata could not be checked"))
    if ledger["stats"]["units"] == 0:
        limits.append(t("未能从输入材料抽取任何证据单元，需 OCR 或人工提供可读文本后重跑",
                        "no evidence unit could be extracted; OCR or a readable text "
                        "version is required before this can be re-run"))
    if not (outline or {}).get("sections", {}).get("gap"):
        limits.append(t("研究空白缺少结构化推导记录",
                        "the research gap has no structured derivation record"))
    blocking = guard["summary"]["errors"]
    if blocking:
        limits.append(t(f"仍有 {blocking} 项阻断性缺陷未修复（见 uncertainty），稿件未达可投稿状态",
                        f"{blocking} blocking defect(s) remain (see uncertainty); "
                        f"the draft is not submission-ready"))
    if not parsed["sections"].get("gap"):
        limits.append(t("正文缺少研究空白段，四段承接不完整",
                        "the draft has no research gap section, so the four-part chain is incomplete"))
    limits.append(t("本 Skill 只做材料内一致性核验，不判断科学结论是否正确",
                    "this skill checks consistency with the supplied material only; "
                    "it does not judge whether the science is correct"))
    changes = [{
        "action": "draft_assembled",
        "detail": t("由 plan + ledger 生成四段式初稿，标记已剥离",
                    "four-part draft assembled from plan + ledger; markers stripped"),
        "sections": [k for k in C.SECTION_ORDER if parsed["sections"].get(k)],
    }]
    for item in guard["violations"]:
        changes.append({"action": "flagged", "code": item["code"],
                        "detail": item["message"]})
    return {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": ledger["case_id"],
        "status": decide_status(ledger, guard),
        "sections": {key: C.strip_markers(parsed["sections"].get(key) or "")
                     for key in C.SECTION_ORDER},
        "sources": [{
            "source_id": s["source_id"], "path": s["path"],
            "extract_method": s["extract_method"], "sha256": s.get("sha256"),
            "chars": s.get("chars"),
        } for s in ledger["sources"]],
        "unit_map": {unit_id: {
            "locator": unit_index[unit_id]["locator"],
            "source_id": unit_index[unit_id]["source_id"],
            "types": unit_index[unit_id]["types"],
        } for unit_id in sorted(unit_index)},
        "citations": [{
            "ref_id": ref_id,
            "authors": ref_index[ref_id].get("authors"),
            "year": ref_index[ref_id].get("year"),
            "title": ref_index[ref_id].get("title"),
            "venue": ref_index[ref_id].get("venue"),
            "sections": bindings.get("ref_usage", {}).get(ref_id, []),
        } for ref_id in used_refs if ref_id in ref_index],
        "uncertainty": uncertainty,
        "changes": changes,
        "limits": limits,
        "checks": {
            "bindings": bindings["summary"],
            "guard": guard["summary"],
            "coverage": bindings.get("coverage", {}),
            "outline": (outline or {}).get("summary", {}),
        },
    }


def map_contract(canonical: dict, contract: dict) -> tuple[dict, list[str]]:
    slots = {
        "introduction": canonical["sections"].get("background", ""),
        "related_work": canonical["sections"].get("related_work", ""),
        "research_gap": canonical["sections"].get("gap", ""),
        "contributions": [
            line.strip("-* ").strip()
            for line in canonical["sections"].get("contribution", "").split("\n")
            if line.strip()
        ],
        "citations": canonical["citations"],
        # absence must read as null, never as a silent empty list
        "sources": canonical["sources"] or None,
        "evidence": canonical["unit_map"],
        "manuscript": "\n\n".join(
            canonical["sections"].get(key, "") for key in C.SECTION_ORDER
            if canonical["sections"].get(key)),
        "uncertainty": canonical["uncertainty"],
        "changes": canonical["changes"],
        "limits": canonical["limits"],
        "status": canonical["status"],
        "case_id": canonical["case_id"],
    }
    result = {"case_id": canonical["case_id"]}
    unmapped = []
    schema = contract.get("schema", contract) if isinstance(contract, dict) else {}
    if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
        specs = schema["properties"]
        strict = schema.get("additionalProperties") is False
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), list):
        specs = {str(x.get("name") or x.get("field")): x for x in contract["fields"]
                 if isinstance(x, dict) and (x.get("name") or x.get("field"))}
        strict = contract.get("additionalProperties") is False
    else:
        specs = contract if isinstance(contract, dict) else {}
        strict = False
    field_names = sorted(specs) if specs else DEFAULT_FIELDS
    for name in field_names:
        if name == "case_id":
            result["case_id"] = canonical["case_id"]
            continue
        slot = canonical_slot(name)
        if slot is None or slot == "case_id":
            result[name] = None
            unmapped.append(name)
            continue
        value = slots.get(slot)
        spec = specs.get(name)
        if isinstance(spec, dict):
            if spec.get("type") == "string" and isinstance(value, list):
                value = "\n".join(map(str, value))
            if slot == "status" and isinstance(spec.get("enum"), list):
                enum = spec["enum"]
                if value not in enum:
                    aliases = {"ok": ("success", "complete"),
                               "blocked": ("stuck", "failed"),
                               "partial": ("incomplete",),}
                    value = next((x for x in aliases.get(value, ()) if x in enum), None)
        result[name] = value
    if "status" not in result and not strict:
        result["status"] = canonical["status"]
    # the contract demands that a partial result identifies its limits, so the
    # key is added even when the declared contract does not list it
    if "limits" not in result and canonical["status"] != "ok" and not strict:
        result["limits"] = canonical["limits"]
    if unmapped and not strict:
        result["_unmapped"] = unmapped
    return result, unmapped


def validate_schema(result: dict, schema_path: Path) -> list[str]:
    problems = []
    try:
        import jsonschema  # type: ignore
    except Exception:  # noqa: BLE001
        return ["jsonschema 未安装，跳过 schema 校验"]
    if not schema_path.is_file():
        return [f"未找到 schema: {schema_path}"]
    try:
        schema = C.read_json(schema_path)
        jsonschema.validate(result, schema)
    except Exception as exc:  # noqa: BLE001
        problems.append(f"{type(exc).__name__}: {str(exc)[:300]}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 5: render output")
    parser.add_argument("--ledger", default="/app/work/ledger.json")
    parser.add_argument("--draft", default="/app/work/draft.md")
    parser.add_argument("--bindings", default="/app/work/bindings.json")
    parser.add_argument("--guard", default="/app/work/guard.json")
    parser.add_argument("--outline", default=None)
    parser.add_argument("--out-dir", default="/app/output")
    parser.add_argument("--ref-style", default="author-year",
                        choices=["author-year", "numeric"])
    parser.add_argument("--schema", default=None)
    args = parser.parse_args(argv)

    try:
        ledger = C.read_json(args.ledger)
        bindings = C.read_json(args.bindings)
        guard = C.read_json(args.guard)
        outline = C.read_json(args.outline) if args.outline else None
        draft_md = Path(args.draft).read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL render_output: {type(exc).__name__}: {exc}\n")
        return 1

    try:
        out_dir = C.ensure_dir(args.out_dir)
        parsed = C.parse_manuscript(draft_md)
        manuscript, used_refs = assemble_manuscript(parsed, ledger, bindings, args.ref_style)
        evidence = build_evidence(parsed, bindings, guard)
        canonical = build_canonical(ledger, parsed, bindings, guard, outline, used_refs)
        contract = (ledger.get("contract") or {}).get("declared") or {}
        result, unmapped = map_contract(canonical, contract)

        C.write_text(out_dir / "manuscript.md", manuscript)
        C.write_json(out_dir / "evidence.json", evidence)
        C.write_json(out_dir / "canonical.json", canonical)
        C.write_text(out_dir / "review.md", build_review(parsed, bindings, guard, outline))
        C.write_json(out_dir / "result.json", result)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL render_output: {type(exc).__name__}: {exc}\n")
        return 1

    problems = validate_schema(result, Path(args.schema)) if args.schema else []
    status = canonical["status"]
    sys.stdout.write(
        f"output -> {out_dir} | status={status} fields={len(result)} "
        f"unmapped={len(unmapped)} refs_used={len(used_refs)}\n")
    if unmapped:
        sys.stdout.write(f"  unmapped contract fields: {', '.join(unmapped)}\n")
    for problem in problems:
        sys.stdout.write(f"  schema: {problem}\n")
    return 0 if status == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
