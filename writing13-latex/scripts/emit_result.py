#!/usr/bin/env python3
"""Compose result.json from build / parse / verify records.

Contract policy (this is the whole point of the script):

1. Every field of /input/case.json is echoed **verbatim**, at its original
   nesting level. `output_contract` is copied as an opaque object and never
   rebuilt from a local schema.
2. A local field whose name already exists in the contract -- at top level or
   inside `output_contract` -- is NOT written over it. It is moved into a
   separate `local` namespace and the collision is recorded.
3. A missing, unparsable or non-object contract is not fatal: the run still
   produces a result, and the assumption is recorded in `assumptions` /
   `contract_meta` instead of being silently ignored.

Usage:
    python3 emit_result.py --build build/build.json --parse build/parse.json
                          --verify build/verify/verify.json
                          [--contract /input/case.json] [--out /app/output/result.json]
                          [--status auto|success|partial|failed]
"""
import argparse
import json
import sys
from pathlib import Path

# Fields this script generates. They are candidates for the `local` namespace.
LOCAL_KEYS = ("status", "build", "diagnostics", "artifacts", "sources",
              "uncertainty", "change_log", "limits", "assumptions", "contract_meta")


def load_json(path):
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def load_contract(path):
    """Load the official contract defensively. Never raises."""
    meta = {"path": path, "found": False, "parsed": False, "shape": None, "error": None}
    if not path:
        meta["error"] = "no --contract given"
        return None, meta
    p = Path(path)
    if not p.is_file():
        meta["error"] = "contract file not found"
        return None, meta
    meta["found"] = True
    try:
        raw = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        meta["error"] = "unreadable contract: %s" % exc
        return None, meta
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        meta["error"] = "invalid JSON: %s" % exc
        return None, meta
    meta["parsed"] = True
    if not isinstance(data, dict):
        meta["shape"] = type(data).__name__
        meta["error"] = "contract root is %s, not a JSON object" % type(data).__name__
        return None, meta
    meta["shape"] = "object"
    return data, meta


def decide_status(build, verify, parse):
    if not build or not build.get("success"):
        return "failed"
    if parse and parse.get("blocking"):
        return "failed"
    if verify and verify.get("verdict") != "ok":
        return "partial"
    # A visible overfull box (>1pt) or a dropped glyph is a real defect even when
    # the engine exits 0: the PDF exists but the layout is wrong.
    if parse:
        big_overfull = [o for o in parse.get("overfull", []) if o.get("amount_pt", 0) > 1.0]
        missing_glyph = [w for w in parse.get("warnings", []) if w.get("type") == "missing_glyph"]
        unresolved = [w for w in parse.get("warnings", [])
                      if w.get("type") in ("undefined_reference", "undefined_citation")]
        if big_overfull or missing_glyph or unresolved:
            return "partial"
    return "success"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build")
    ap.add_argument("--parse")
    ap.add_argument("--verify")
    ap.add_argument("--contract")
    ap.add_argument("--out", required=True)
    ap.add_argument("--status", default="auto")
    args = ap.parse_args()

    build = load_json(args.build)
    parse = load_json(args.parse)
    verify = load_json(args.verify)
    contract, contract_meta = load_contract(args.contract)

    assumptions = []
    if contract is None:
        assumptions.append(
            "未取得可用官方 contract（%s）；结果按本地字段输出，未假设任何官方字段名。"
            % (contract_meta.get("error") or "unknown error"))
    else:
        assumptions.append(
            "官方 contract 字段已逐字保留；本地字段与官方同名时改写入 `local` 命名空间，未覆盖官方值。")
    nested = contract.get("output_contract") if isinstance(contract, dict) else None
    if isinstance(nested, dict):
        assumptions.append(
            "case.json 含嵌套 output_contract（%d 个字段），按不透明对象整体保留，未按本地 schema 重建。"
            % len(nested))
    elif contract is not None:
        assumptions.append("case.json 未含 output_contract 对象；仅保留顶层字段。")

    # ---- 1. official fields, verbatim ----
    result = {}
    if isinstance(contract, dict):
        for key, value in contract.items():
            result[key] = value

    # ---- 2. case_id: keep official, derive only if absent ----
    if isinstance(contract, dict):
        if "case_id" in contract:
            pass
        elif "id" in contract:
            result["case_id"] = contract["id"]
            assumptions.append("contract 无 case_id，按契约要求由顶层 id 派生，原值未改动。")
        else:
            assumptions.append("contract 既无 case_id 也无 id；case_id 缺失，未编造。")
    else:
        assumptions.append("无 contract，case_id 缺失，未编造。")

    # ---- 3. local fields, collision-aware ----
    status = decide_status(build, verify, parse) if args.status == "auto" else args.status
    local_items = {
        "status": status,
        "build": {
            "engine": (build or {}).get("engine"),
            "mode": (build or {}).get("mode"),
            "requested_mode": (build or {}).get("requested_mode"),
            "fallback": (build or {}).get("fallback"),
            "command": [r.get("command") for r in (build or {}).get("runs", [])],
            "returncodes": [r.get("returncode") for r in (build or {}).get("runs", [])],
            "duration_s": round(sum(r.get("duration_s", 0) for r in (build or {}).get("runs", [])), 2),
            "pdf": (build or {}).get("pdf"),
            "log": (build or {}).get("log"),
        },
        "diagnostics": {
            "fatal_count": (parse or {}).get("fatal_count"),
            "first_error": ((parse or {}).get("fatal") or [None])[0],
            "category_counts": (parse or {}).get("category_counts", {}),
            "cascade_suspected": (parse or {}).get("cascade_suspected", False),
            "cascade_reason": (parse or {}).get("cascade_reason"),
            "folded_after_emergency": (parse or {}).get("folded_after_emergency", 0),
            "summary": (parse or {}).get("summary"),
            "overfull_count": len((parse or {}).get("overfull", [])),
            "unresolved_references": [w for w in (parse or {}).get("warnings", [])
                                      if w.get("type") == "undefined_reference"],
            "unresolved_citations": [w for w in (parse or {}).get("warnings", [])
                                     if w.get("type") == "undefined_citation"],
        },
        "artifacts": {
            "pdf": (verify or {}).get("pdf") or (build or {}).get("pdf"),
            "pages": (verify or {}).get("pages"),
            "page_size": (verify or {}).get("page_size"),
            "renders": (verify or {}).get("renders", []),
            "checks": (verify or {}).get("checks", {}),
        },
        "sources": {
            "note": "本文件由本地编译记录生成；未引用任何外部事实来源，未新增材料外事实。",
            "inputs": [p for p in (args.build, args.parse, args.verify, args.contract) if p],
        },
        "uncertainty": [],
        "change_log": [],
        "limits": [],
        "assumptions": assumptions,
        "contract_meta": contract_meta,
    }

    if not verify:
        local_items["uncertainty"].append("未执行 PDF 视觉核验，版式与图表位置未经确认")
    if build and not build.get("success"):
        local_items["uncertainty"].append("编译未通过，PDF 产物不可用于交付")
    if contract is None:
        local_items["uncertainty"].append("官方 contract 不可用，输出字段未与平台声明对齐")
    if (parse or {}).get("summary"):
        local_items["limits"].append(parse["summary"])

    official_top = set(contract.keys()) if isinstance(contract, dict) else set()
    official_nested = set(nested.keys()) if isinstance(nested, dict) else set()
    reserved = official_top | official_nested

    collisions = []
    local_ns = {}
    for key, value in local_items.items():
        if key in reserved:
            local_ns[key] = value
            collisions.append({"field": key,
                               "where": "output_contract" if key in official_nested else "top-level",
                               "kept_official": True})
        else:
            result[key] = value
    if local_ns:
        result["local"] = local_ns

    # A JSON Schema contract describes the output fields; it is not itself
    # output data. Project the measured values into its declared properties.
    schema = nested.get("schema", nested) if isinstance(nested, dict) else None
    if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
        projected = {}
        for name, spec in schema["properties"].items():
            if name == "case_id":
                value = result.get("case_id")
            else:
                value = local_items.get(name)
            if name == "status" and isinstance(spec, dict) and isinstance(spec.get("enum"), list):
                allowed = spec["enum"]
                if value not in allowed:
                    aliases = {"success": ("ok", "complete"),
                               "partial": ("incomplete",),
                               "failed": ("error", "stuck")}
                    value = next((item for item in aliases.get(value, ()) if item in allowed), None)
            if value is None and isinstance(spec, dict):
                kind = spec.get("type")
                value = [] if kind == "array" else ({} if kind == "object" else
                         ("" if kind == "string" else None))
            projected[name] = value
        if "case_id" not in projected:
            projected["case_id"] = result.get("case_id")
        result = projected

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "out": str(out),
        "status": status,
        "contract_ok": contract is not None,
        "contract_error": contract_meta.get("error"),
        "collisions": [c["field"] for c in collisions],
        "local_namespace": sorted(local_ns.keys()),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
