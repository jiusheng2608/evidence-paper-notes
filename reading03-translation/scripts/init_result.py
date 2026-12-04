#!/usr/bin/env python3
"""Write a contract-shaped skeleton for the parse result.

The official `output_contract` decides every field name and type. This script
only fills placeholders: it never invents scientific content and never injects
a private schema. Anything the contract does not declare stays out.

Usage:
    python init_result.py --case /input/case.json --out /app/output/result.json [--force]

Exit codes: 0 written, 1 output exists, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import parse_contract, placeholder  # noqa: E402


def fail(message: str, code: int = 2) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    return code


def main() -> int:
    ap = argparse.ArgumentParser(description="Contract-shaped result skeleton")
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--print-contract", action="store_true")
    args = ap.parse_args()

    case_path, out_path = Path(args.case), Path(args.out)
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fail(f"case not found: {case_path}")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return fail(f"cannot read case: {exc}")

    case_id = case.get("case_id") or case.get("id") or ""
    contract = parse_contract(case.get("output_contract"))

    if args.print_contract:
        print(f"case_id: {case_id}")
        print(f"contract: mode={contract.mode} recognized={contract.recognized} "
              f"additional={contract.additional[0]}")
        for name, spec in contract.properties.items():
            print(f"  - {name}: {spec.get('type') if isinstance(spec, dict) else 'unspecified'}")

    if not contract.recognized:
        print(f"WARN: contract not recognised ({contract.note}); wrote only case_id. "
              "Read task.md and the contract by hand.", file=sys.stderr)
        result = {"case_id": case_id}
    else:
        result = {name: placeholder(spec) for name, spec in contract.properties.items()}
        for name in contract.required:
            result.setdefault(name, None)
        declared = "case_id" in contract.properties
        result["case_id"] = case_id
        if not declared and contract.additional[0] != "allow":
            print("WARN: case_id is not declared by the contract but is required by the "
                  "platform runtime contract; added anyway", file=sys.stderr)

    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if out_path.exists() and not args.force:
        return fail(f"{out_path} exists; pass --force to overwrite", 1)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    except OSError as exc:
        return fail(f"cannot write {out_path}: {exc}")

    print(f"OK: wrote skeleton to {out_path} ({len(result)} field(s), "
          f"contract={contract.mode}, additional={contract.additional[0]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
