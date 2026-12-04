#!/usr/bin/env python3
"""Step 5: assemble result.json against the runtime output_contract.

The contract is only known at run time (it lives in /input/case.json and is
different for every case). This script therefore never assumes a field name:
it reads the contract, tries to satisfy each key from what the run actually
produced, and records every key it could not satisfy instead of inventing a
value. `case_id` is always written.

v2 contract handling
--------------------
* nested object specs      {"deliverables": {"text": "string", ...}}
* array-of-object specs    {"changes": ["change_id", "type", "rationale"]}
* {"type": "array", "items": {...}} / {"type": "object", "properties": {...}}
* required keys            contract-level `required` or per-field `required: true`
* type conflicts           recorded as MAPPING_TYPE_CONFLICT, value kept as-is
* everything unmapped      -> null + `unmapped_keys`, with a `mapping_basis`
  record per key so a reviewer can see why each value landed where it did.

Usage:
    python finalize_result.py --case /input/case.json \
        --units units.json --edited edited.json \
        --changes changes.json --violations violations.json \
        --out /app/output/result.json [--glossary glossary.json] \
        [--polished-out /app/output/polished.md] [--markdown /app/output/result.md] \
        [--bilingual-out /app/output/bilingual.md]
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

ALIASES = {
    "polished_text": {"polishedtext", "revisedtext", "finaltext", "text", "output",
                      "polished", "revision", "resulttext", "editedtext",
                      "润色后文本", "改稿"},
    "changes": {"changes", "changelog", "edits", "revisions", "modificationlist",
                "diff", "changelist", "修改记录", "修改清单"},
    "glossary": {"glossary", "termbase", "terms", "terminology", "术语表"},
    "status": {"status", "runstatus", "状态"},
    "case_id": {"caseid", "id"},
    "sources": {"sources", "provenance", "evidence", "factmap", "sourcemap",
                "factandsourcemapping", "事实与来源映射"},
    "uncertainty": {"uncertainty", "uncertainties", "flags", "needsreview",
                    "manualconfirmation", "人工确认", "不确定性"},
    "limits": {"limits", "limitations", "边界", "限制"},
    "previews": {"preview", "previews", "render", "rendered", "预览"},
    "checks": {"checks", "guards", "violations", "checkreport", "机检"},
    "summary": {"summary", "overview", "摘要"},
    "bilingual": {"bilingual", "bilingualpairs", "alignment", "对照", "双语"},
}

ITEM_ALIASES = {
    "change_id": {"changeid", "id", "index", "no", "序号", "编号"},
    "unit_id": {"unitid", "unit", "paragraph", "section", "段落", "单元"},
    "type": {"type", "kind", "category", "标签", "类型"},
    "source_text": {"sourcetext", "original", "before", "from", "原文"},
    "edited_text": {"editedtext", "revised", "after", "to", "改文", "润色后"},
    "rationale": {"rationale", "reason", "why", "explanation", "justification",
                  "理由", "依据"},
    "guards_touched": {"guardstouched", "guards", "checks", "涉及检查"},
}

TYPE_NAMES = {"string", "array", "object", "integer", "number", "boolean", "null"}
FIELD_SPEC_KEYS = {"type", "required", "items", "properties", "description",
                   "enum", "format"}


def norm_key(k: str) -> str:
    return "".join(ch for ch in str(k).lower() if ch.isalnum())


def resolve(contract_key: str) -> str | None:
    nk = norm_key(contract_key)
    for canon, alts in ALIASES.items():
        if nk == norm_key(canon) or nk in {norm_key(a) for a in alts}:
            return canon
    return None


def resolve_item(key: str) -> str | None:
    nk = norm_key(key)
    for canon, alts in ITEM_ALIASES.items():
        if nk == norm_key(canon) or nk in {norm_key(a) for a in alts}:
            return canon
    return None


def type_of(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return type(value).__name__


def is_field_spec(spec) -> bool:
    return isinstance(spec, dict) and bool(FIELD_SPEC_KEYS & set(spec)) and \
        not (set(spec) - FIELD_SPEC_KEYS)


class Mapper:
    def __init__(self, result: dict):
        self.result = result
        self.unmapped: list[str] = []
        self.warnings: list[dict] = []
        self.basis: list[dict] = []
        self.required_missing: list[str] = []
        self.type_conflicts: list[dict] = []

    # -- helpers ---------------------------------------------------------
    def warn(self, code, path, detail):
        self.warnings.append({"code": code, "path": path, "detail": detail})

    def basis_add(self, path, canon, basis, expected=None, actual=None, ok=True):
        self.basis.append({"path": path, "canon": canon, "basis": basis,
                           "expected_type": expected, "actual_type": actual,
                           "ok": ok})

    def coerce(self, spec_type: str, value, path):
        actual = type_of(value)
        if value is None:
            return None
        if spec_type == actual or (spec_type in ("number", "integer")
                                   and actual in ("integer", "number")):
            return value
        if spec_type == "string" and actual in ("integer", "number", "boolean"):
            return str(value)
        if spec_type == "array" and actual != "array":
            self.type_conflicts.append({"path": path, "expected": "array",
                                        "actual": actual})
            self.warn("MAPPING_TYPE_CONFLICT", path,
                      f"contract 期望 array，实际为 {actual}；保留实际值，需人工确认")
            return value
        if spec_type == "object" and actual != "object":
            self.type_conflicts.append({"path": path, "expected": "object",
                                        "actual": actual})
            self.warn("MAPPING_TYPE_CONFLICT", path,
                      f"contract 期望 object，实际为 {actual}；保留实际值，需人工确认")
            return value
        self.type_conflicts.append({"path": path, "expected": spec_type,
                                    "actual": actual})
        self.warn("MAPPING_TYPE_CONFLICT", path,
                  f"contract 期望 {spec_type}，实际为 {actual}；保留实际值")
        return value

    # -- item shaping ----------------------------------------------------
    def shape_items(self, items, keys, path):
        out = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                out.append(item)
                continue
            row = {}
            for k in keys:
                canon = resolve_item(k)
                if canon is None:
                    row[k] = None
                    self.warn("MAPPING_ITEM_FIELD_UNMAPPED", f"{path}[{idx}].{k}",
                              f"数组项字段 {k!r} 无法识别，置 null")
                else:
                    row[k] = item.get(canon)
            out.append(row)
        return out

    # -- recursive mapping ----------------------------------------------
    def map_value(self, spec, value, path):
        if isinstance(spec, str):
            if spec in TYPE_NAMES:
                v = self.coerce(spec, value, path)
                self.basis_add(path, path.split(".")[-1], "type:" + spec,
                               spec, type_of(v))
                return v
            # a bare string that is not a type name: treat as alias hint
            canon = resolve(spec)
            if canon:
                v = self.result.get(canon)
                self.basis_add(path, canon, "value-alias:" + spec,
                               None, type_of(v))
                return v
            self.unmapped.append(path)
            self.warn("MAPPING_UNKNOWN_SPEC", path, f"无法解释的 contract 片段 {spec!r}")
            return None

        if isinstance(spec, list):
            if not spec:
                self.basis_add(path, path.split(".")[-1], "array:as-is",
                               "array", type_of(value))
                return value
            if all(isinstance(x, str) for x in spec):
                if not isinstance(value, list):
                    self.warn("MAPPING_TYPE_CONFLICT", path,
                              f"contract 期望对象数组，实际为 {type_of(value)}")
                    self.type_conflicts.append({"path": path, "expected": "array",
                                                "actual": type_of(value)})
                    return value
                self.basis_add(path, path.split(".")[-1], "array-of-objects",
                               "array", "array")
                return self.shape_items(value, spec, path)
            if isinstance(spec[0], dict):
                if not isinstance(value, list):
                    return value
                self.basis_add(path, path.split(".")[-1], "array-of-objects(template)",
                               "array", "array")
                return [self.map_value(spec[0], item, f"{path}[{i}]")
                        for i, item in enumerate(value)]
            return value

        if isinstance(spec, dict):
            if is_field_spec(spec):
                t = spec.get("type", "string")
                if t == "object" and isinstance(spec.get("properties"), dict):
                    v = value if isinstance(value, dict) else {}
                    if not isinstance(value, dict) and value is not None:
                        self.warn("MAPPING_TYPE_CONFLICT", path,
                                  f"contract 期望 object，实际为 {type_of(value)}")
                    return self.map_object(spec["properties"], v, path)
                if t == "array" and "items" in spec:
                    items = spec["items"]
                    if not isinstance(value, list):
                        if value is not None:
                            self.warn("MAPPING_TYPE_CONFLICT", path,
                                      f"contract 期望 array，实际为 {type_of(value)}")
                        return value
                    return [self.map_value(items, it, f"{path}[{i}]")
                            for i, it in enumerate(value)]
                v = self.coerce(t, value, path)
                self.basis_add(path, path.split(".")[-1], "type:" + t, t, type_of(v))
                if spec.get("required") and v is None:
                    self.required_missing.append(path)
                return v
            return self.map_object(spec, value, path)

        self.unmapped.append(path)
        return None

    def pick_array(self, keys):
        """Choose which result array an unknown array-of-objects key refers to."""
        canon_keys = {resolve_item(k) for k in keys}
        scores = {
            "changes": len(canon_keys & {"change_id", "type", "rationale",
                                         "source_text", "edited_text"}),
            "sources": len(canon_keys & {"unit_id", "section"}),
            "uncertainty": len(canon_keys & {"code", "detail"}),
        }
        best = max(scores, key=lambda k: scores[k])
        if scores[best] == 0:
            return None
        val = self.result.get(best)
        return val if isinstance(val, list) else None

    def map_object(self, spec: dict, value, path):
        out = {}
        for k, sub in spec.items():
            child = f"{path}.{k}" if path else k
            canon = resolve(k)
            if canon is None:
                # An unknown *container* is still worth recursing into: the leaf
                # names may be recognisable even when the wrapper is not.
                if isinstance(sub, dict) and not is_field_spec(sub):
                    v = self.map_object(sub, self.result, child)
                    out[k] = v
                    self.warn("MAPPING_CONTAINER_UNMAPPED", child,
                              f"容器键 {k!r} 无法识别，已按其子字段递归映射")
                    self.basis_add(child, None, "container-recurse", "object",
                                   type_of(v))
                    continue
                if isinstance(sub, dict) and sub.get("type") == "object" and \
                        isinstance(sub.get("properties"), dict):
                    v = self.map_object(sub["properties"], self.result, child)
                    out[k] = v
                    self.warn("MAPPING_CONTAINER_UNMAPPED", child,
                              f"容器键 {k!r} 无法识别，已按 properties 递归映射")
                    self.basis_add(child, None, "container-recurse", "object",
                                   type_of(v))
                    continue
                if isinstance(sub, list) and sub and all(isinstance(x, str) for x in sub):
                    arr = self.pick_array(sub)
                    if arr is not None:
                        out[k] = self.shape_items(arr, sub, child)
                        self.warn("MAPPING_CONTAINER_UNMAPPED", child,
                                  f"数组键 {k!r} 无法识别，按字段名推断为 "
                                  f"{len(arr)} 条记录")
                        self.basis_add(child, None, "array-inferred", "array",
                                       "array")
                        continue
                out[k] = None
                self.unmapped.append(child)
                self.warn("MAPPING_KEY_UNMAPPED", child,
                          f"contract 键 {k!r} 无法识别，保守置 null")
                self.basis_add(child, None, "unmapped", None, None, ok=False)
                continue
            base = self.result.get(canon)
            if isinstance(sub, dict) and not is_field_spec(sub):
                v = self.map_object(sub, base if isinstance(base, dict) else {},
                                    child)
            elif isinstance(sub, dict) and sub.get("type") == "object" and \
                    isinstance(sub.get("properties"), dict):
                v = self.map_value(sub, base, child)
            else:
                v = self.map_value(sub, base, child)
            out[k] = v
            req = False
            if isinstance(sub, dict):
                req = bool(sub.get("required"))
            if req and v is None:
                self.required_missing.append(child)
            self.basis_add(child, canon, "alias:" + k, None, type_of(v))
        return out


def contract_parts(case: dict):
    """Return (spec, required_paths, declared_keys)."""
    c = case.get("output_contract")
    required = set()
    if isinstance(c, dict):
        if isinstance(c.get("schema"), dict):
            c = c["schema"]
        if isinstance(c.get("required"), list):
            required |= {str(x) for x in c["required"]}
        if isinstance(c.get("properties"), dict):
            c = c["properties"]
        elif isinstance(c.get("fields"), (dict, list)):
            c = c["fields"]
    if isinstance(c, dict):
        keys = list(c.keys())
    elif isinstance(c, list):
        keys = [x if isinstance(x, str) else (x.get("name") or x.get("key") or "")
                for x in c]
    else:
        keys = []
        c = {}
    return c, required, [k for k in keys if k]


def build_bilingual(units, edited_by_id, source_units_by_id):
    rows = []
    for u in units:
        e = edited_by_id.get(u["unit_id"]) or {}
        src = e.get("source") or source_units_by_id.get(u["unit_id"], {}).get("text", "")
        tgt = e.get("target")
        rows.append({
            "unit_id": u["unit_id"],
            "section": u.get("section", ""),
            "source": src,
            "target": tgt if tgt is not None else "",
            "aligned": bool((tgt or "").strip()),
            "gap": None if (tgt or "").strip() else "no_target",
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default=None)
    ap.add_argument("--units", required=True)
    ap.add_argument("--edited", required=True)
    ap.add_argument("--changes", default=None)
    ap.add_argument("--violations", default=None)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--polished-out", default=None)
    ap.add_argument("--markdown", default=None)
    ap.add_argument("--bilingual-out", default=None)
    args = ap.parse_args()

    units_doc = P.load_json(args.units)
    edited_doc = P.load_json(args.edited)
    if units_doc is None or edited_doc is None:
        P.eprint("ERROR cannot read units.json / edited.json")
        return 2
    changes_doc = P.load_json(args.changes, {}) if args.changes else {}
    vio = P.load_json(args.violations, {}) if args.violations else {}
    glossary = P.load_json(args.glossary, []) if args.glossary else []
    if isinstance(glossary, dict):
        glossary = glossary.get("entries", [])
    case = P.load_json(args.case, {}) if args.case else {}
    case = case or {}

    case_id = (case.get("case_id") or case.get("id")
               or edited_doc.get("case_id") or units_doc.get("case_id")
               or "unknown-case")

    def text_of(e):
        if not isinstance(e, dict):
            return ""
        return e.get("text") or e.get("target") or ""

    edited_by_id = {e["unit_id"]: e for e in edited_doc.get("units", []) if e.get("unit_id")}
    parts, missing = [], []
    for u in units_doc["units"]:
        e = edited_by_id.get(u["unit_id"])
        if e is None:
            missing.append(u["unit_id"])
            parts.append(u["text"].rstrip("\n"))
        else:
            parts.append(text_of(e).rstrip("\n"))
    polished = "\n\n".join(parts).strip() + "\n"

    changes = changes_doc.get("changes", []) if isinstance(changes_doc, dict) else (changes_doc or [])
    summary = (vio.get("summary") or {}) if isinstance(vio, dict) else {}
    errors = int(summary.get("errors", 0) or 0)
    warnings = int(summary.get("warnings", 0) or 0)

    bilingual_rows = []
    is_bilingual = bool(edited_doc.get("bilingual")) or any(
        isinstance(e, dict) and "target" in e for e in edited_doc.get("units", []))
    if is_bilingual:
        bilingual_rows = build_bilingual(units_doc["units"], edited_by_id,
                                         {u["unit_id"]: u for u in units_doc["units"]})

    limits = []
    if missing:
        limits.append(f"{len(missing)} 个单元未产出润色结果：{', '.join(missing[:10])}")
    if errors:
        limits.append(f"机检仍有 {errors} 条 error 级违规，需人工判断或修正后再交付")
    if is_bilingual:
        gaps = [r["unit_id"] for r in bilingual_rows if not r["aligned"]]
        if gaps:
            limits.append(f"双语对照有 {len(gaps)} 个单元缺少译文，已保留原文并标 gap："
                          f"{', '.join(gaps[:10])}")
    limits.append("脚本只保证可机检线索守恒（数字/单位/引用/公式/限定/否定/连接/术语），"
                  "不保证语义等价，也不判断语法是否已完全正确")
    limits.append("未做期刊模板级排版，产物为可继续编辑的纯文本/Markdown")

    uncertainty = []
    for v in (vio.get("violations") or [])[:50]:
        if v.get("severity") in {"error", "warn"}:
            uncertainty.append({
                "unit_id": v.get("unit_id"),
                "code": v.get("code"),
                "detail": v.get("detail"),
                "needs": "human_confirm",
            })

    sources = []
    for u in units_doc["units"]:
        e = edited_by_id.get(u["unit_id"], {})
        sources.append({
            "unit_id": u["unit_id"],
            "section": u.get("section", ""),
            "block": u.get("block"),
            "source_char_range": [u.get("char_start"), u.get("char_end")],
            "sentence_count": len(u.get("sentences") or []),
            "edited": bool(e),
            "guards": {k: (len(v) if isinstance(v, list) else v)
                       for k, v in (u.get("guards") or {}).items()},
        })

    result = {
        "case_id": case_id,
        "status": "pending",
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "summary": {
            "units": units_doc.get("unit_count"),
            "edited_units": len(edited_by_id),
            "missing_units": missing,
            "changes": len(changes),
            "errors": errors,
            "warnings": warnings,
            "source_lang": units_doc.get("lang"),
            "reader_backend": units_doc.get("reader_backend"),
            "bilingual": is_bilingual,
        },
        "polished_text": polished,
        "changes": changes,
        "glossary": glossary,
        "sources": sources,
        "uncertainty": uncertainty,
        "limits": limits,
        "checks": {
            "tool": "guard_check.py",
            "checked_units": (vio or {}).get("checked_units"),
            "violations": (vio or {}).get("violations", []),
            "not_checked": (vio or {}).get("not_checked", []),
        },
        "previews": [],
        "bilingual": bilingual_rows,
    }

    # ---- contract mapping ---------------------------------------------
    spec, required_top, keys = contract_parts(case)
    mapper = Mapper(result)
    fields = {}
    if isinstance(spec, dict):
        fields = mapper.map_object(spec, result, "")
    elif isinstance(spec, list):
        for k in keys:
            child = str(k)
            canon = resolve(child)
            if canon is None:
                fields[child] = None
                mapper.unmapped.append(child)
                mapper.basis_add(child, None, "unmapped", None, None, ok=False)
                mapper.warn("MAPPING_KEY_UNMAPPED", child,
                            f"contract 键 {child!r} 无法识别，保守置 null")
                continue
            v = result.get(canon)
            fields[child] = v
            mapper.basis_add(child, canon, "alias:" + child, None, type_of(v))
            if child in required_top and v is None:
                mapper.required_missing.append(child)

    def _get_path(tree, path):
        cur = tree
        for part in str(path).split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur

    for path in sorted(required_top):
        if not any(b["path"] == path for b in mapper.basis):
            mapper.required_missing.append(path)
            mapper.warn("MAPPING_REQUIRED_ABSENT", path,
                        f"contract 声明 required 但未在字段表中出现：{path}")
        elif _get_path(fields, path) is None:
            mapper.required_missing.append(path)
            mapper.warn("MAPPING_REQUIRED_EMPTY", path,
                        f"contract 声明 required 但映射结果为空：{path}")

    result["output_contract_fields"] = fields
    result["_contract"] = {
        "declared_keys": keys,
        "required_keys": sorted(required_top),
        "mapped_keys": [b["path"] for b in mapper.basis if b["ok"]],
        "unmapped_keys": sorted(set(mapper.unmapped)),
        "required_missing": sorted(set(mapper.required_missing)),
        "type_conflicts": mapper.type_conflicts,
        "mapping_warnings": mapper.warnings,
        "mapping_basis": mapper.basis,
        "note": "未识别键保留 null 并列入 unmapped_keys；不做猜测填充。"
                "mapping_basis 逐键记录映射依据，便于复核。",
    }

    # ---- status --------------------------------------------------------
    if not polished.strip():
        status = "blocked"
    elif errors or missing or result["_contract"]["required_missing"]:
        status = "partial"
    elif warnings or mapper.type_conflicts:
        status = "ok_with_warnings"
    else:
        status = "ok"
    result["status"] = status
    for key in fields:
        if resolve(key) == "status":
            status_spec = spec.get(key) if isinstance(spec, dict) else None
            allowed = status_spec.get("enum") if isinstance(status_spec, dict) else None
            if isinstance(allowed, list) and status not in allowed:
                aliases = {
                    "ok": ("success", "complete"),
                    "ok_with_warnings": ("success", "complete", "partial"),
                    "partial": ("incomplete", "failed"),
                    "blocked": ("failed", "stuck"),
                }
                mapped = next((v for v in aliases.get(status, ()) if v in allowed), None)
                if mapped is None:
                    P.eprint(f"ERROR no safe status mapping for {status!r} in {allowed!r}")
                    return 2
                fields[key] = mapped
            else:
                fields[key] = status
    # Contract fields belong at the root of result.json. Extra diagnostics
    # are retained only when the schema permits additional properties.
    raw_contract = case.get("output_contract") or {}
    schema = raw_contract.get("schema", raw_contract) if isinstance(raw_contract, dict) else {}
    strict = isinstance(schema, dict) and schema.get("additionalProperties") is False
    if strict:
        published = dict(fields)
        published.setdefault("case_id", result["case_id"])
    else:
        published = dict(result)
        published.update(fields)

    P.dump_json(args.out, published)
    if args.polished_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.polished_out)), exist_ok=True)
        with open(args.polished_out, "w", encoding="utf-8") as fh:
            fh.write(polished)

    if args.bilingual_out and is_bilingual:
        lines = ["# 双语段落对照", "",
                 "| 单元 | 小节 | 原文 | 译文 | 对齐 |", "|---|---|---|---|---|"]
        for r in bilingual_rows:
            src = r["source"].replace("\n", " ").replace("|", "/").strip()
            tgt = r["target"].replace("\n", " ").replace("|", "/").strip()
            lines.append(f"| {r['unit_id']} | {r['section']} | {src} | "
                         f"{tgt or '（缺译，保留原文）'} | {'✓' if r['aligned'] else '✗'} |")
        lines += ["", "缺口单元不补写内容，只标注 `gap`。", ""]
        os.makedirs(os.path.dirname(os.path.abspath(args.bilingual_out)), exist_ok=True)
        with open(args.bilingual_out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    if args.markdown:
        lines = [
            f"# 润色结果 {case_id}", "",
            f"- 状态：**{status}**",
            f"- 单元：{result['summary']['units']}（已改 {len(edited_by_id)}，"
            f"缺失 {len(missing)}）",
            f"- 修改记录：{len(changes)} 条",
            f"- 机检：error {errors} / warn {warnings}",
            f"- contract：声明 {len(keys)} 键，未识别 "
            f"{len(result['_contract']['unmapped_keys'])} 键，"
            f"必填缺失 {len(result['_contract']['required_missing'])}", "",
            "## 机检违规", "",
        ]
        if result["checks"]["violations"]:
            lines += ["| 严重度 | 代码 | 单元 | 说明 |", "|---|---|---|---|"]
            for v in result["checks"]["violations"]:
                lines.append(f"| {v['severity']} | `{v['code']}` | {v['unit_id']} | "
                             f"{v['detail'].replace('|', '/')} |")
        else:
            lines.append("无。")
        lines += ["", "## 修改清单", ""]
        for c in changes[:200]:
            lines.append(f"- `{c.get('change_id')}` {c.get('unit_id')} "
                         f"[{c.get('type')}] {c.get('source_text')!r} → "
                         f"{c.get('edited_text')!r} — {c.get('rationale') or '（理由缺失）'}")
        lines += ["", "## 边界与不确定", ""]
        lines += [f"- {x}" for x in limits]
        lines += ["", "## contract 映射", "",
                  "| 路径 | 依据 | 期望类型 | 实际类型 |", "|---|---|---|---|"]
        for b in result["_contract"]["mapping_basis"][:80]:
            lines.append(f"| `{b['path']}` | {b['basis']} | {b['expected_type']} | "
                         f"{b['actual_type']} |")
        if result["_contract"]["mapping_warnings"]:
            lines += ["", "映射告警：", ""]
            for w in result["_contract"]["mapping_warnings"]:
                lines.append(f"- `{w['code']}` {w['path']}: {w['detail']}")
        os.makedirs(os.path.dirname(os.path.abspath(args.markdown)), exist_ok=True)
        with open(args.markdown, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    print(f"status={status} units={len(edited_by_id)}/{units_doc.get('unit_count')} "
          f"changes={len(changes)} errors={errors} "
          f"contract_keys={len(keys)} unmapped={len(result['_contract']['unmapped_keys'])} "
          f"-> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
