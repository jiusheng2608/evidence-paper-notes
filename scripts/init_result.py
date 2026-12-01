#!/usr/bin/env python3
"""Seed result.json from the official case contract.

Builds every field declared in case.json -> output_contract using the declared
type, and injects this skill's canonical blocks only when the contract allows
additional properties. When the contract is strict (additionalProperties:
false) the official shape is preserved exactly; the only addition is case_id,
which the platform runtime contract requires.

Usage:
    python scripts/init_result.py --case /input/case.json --out /app/output/result.json
    python scripts/init_result.py --case /input/case.json --print-contract --dry-run

Exit codes: 0 written, 1 refused to overwrite, 2 usage / input error.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

# Importing the sibling module must not leave __pycache__ inside the skill
# directory: those .pyc files are binaries and would ship with the submission.
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import Contract, accepts, parse_contract, placeholder  # noqa: E402

CANONICAL = {
    "status_reason": None,
    "input": {
        "files": [], "language": None, "page_count": None,
        "extraction_method": [], "extraction_issues": [], "coverage": None,
    },
    "paper": {"title": None, "authors": [], "year": None, "doi": None, "venue": None, "sections": []},
    "research_card": {
        "research_questions": [], "scope_and_assumptions": [], "data_and_samples": [],
        "methods": [], "findings": [], "contributions": [], "limitations": [],
        "reproducibility": [], "knowledge_items": [],
    },
    "evidence": [],
    "uncertainties": [],
    "artifacts": [],
    "change_record": [],
}

DEFAULT_STATUS = "partial"


class Failure(Exception):
    """Fatal input problem; message goes to stderr with exit code 2."""


def resolve_status(spec, requested: str | None) -> tuple[str | None, list[str]]:
    """Choose an initial status that is legal for the declared schema."""
    notes: list[str] = []
    if not isinstance(spec, dict) or not spec:
        return (requested or DEFAULT_STATUS), notes

    if "const" in spec:
        const = spec["const"]
        if requested is not None and requested != const:
            raise Failure(f"--status {requested!r} conflicts with contract const {const!r}")
        return const, notes

    enum = spec.get("enum")
    if isinstance(enum, list) and enum:
        if requested is not None:
            if requested not in enum:
                raise Failure(f"--status {requested!r} is not in contract enum {enum}")
            return requested, notes
        if DEFAULT_STATUS in enum:
            return DEFAULT_STATUS, notes
        notes.append(f"contract status enum {enum} has no {DEFAULT_STATUS!r}; used {enum[0]!r}")
        return enum[0], notes

    declared = spec.get("type")
    types = declared if isinstance(declared, list) else ([declared] if declared else [])
    if types and "string" not in types:
        notes.append(f"contract declares status with type {declared!r}; not injected")
        return None, notes

    return (requested or DEFAULT_STATUS), notes


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed result.json from case.json output_contract")
    parser.add_argument("--case", default="/input/case.json", help="path to case.json")
    parser.add_argument("--out", default="/app/output/result.json", help="path to write result.json")
    parser.add_argument("--status", default=None, help=f"initial status (default: {DEFAULT_STATUS})")
    parser.add_argument("--print-contract", action="store_true", help="print the parsed contract shape")
    parser.add_argument("--echo-contract", action="store_true",
                        help="also embed the raw contract under output_contract")
    parser.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    parser.add_argument("--force", action="store_true", help="overwrite an existing output file")
    args = parser.parse_args()

    case_path = Path(args.case)
    out_path = Path(args.out)
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: case file not found: {case_path}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read case file: {exc}", file=sys.stderr)
        return 2
    if not isinstance(case, dict):
        print("ERROR: case.json must be a JSON object", file=sys.stderr)
        return 2

    case_id = case.get("case_id") or case.get("id")
    if not case_id:
        print("ERROR: case.json has no case_id/id", file=sys.stderr)
        return 2

    contract: Contract = parse_contract(case.get("output_contract"))
    warnings: list[str] = []

    try:
        if not contract.recognized:
            warnings.append(
                f"contract not recognised ({contract.note}); wrote the canonical skeleton "
                "instead, contract compliance unverified"
            )
            result: dict = {"case_id": case_id, "status": args.status or DEFAULT_STATUS}
            for name, value in CANONICAL.items():
                result[name] = copy.deepcopy(value)
            result["contract_conflicts"] = []
        else:
            props = contract.properties
            result = {name: placeholder(spec) for name, spec in props.items()}
            for name in contract.required:
                result.setdefault(name, None)

            policy, extra_spec = contract.additional
            conflicts: list[dict] = []

            def injectable(value) -> bool:
                """Whether an undeclared field may carry this value."""
                if policy == "forbid":
                    return False
                if policy == "schema":
                    return accepts(extra_spec, value)
                return True

            # case_id: required by the platform runtime contract.
            if "case_id" in result:
                spec = props.get("case_id") or {}
                if "const" in spec and spec["const"] != case_id:
                    warnings.append(
                        f"contract constrains case_id to {spec['const']!r} but case.json says "
                        f"{case_id!r}; kept the case.json value"
                    )
                result["case_id"] = case_id
            else:
                result["case_id"] = case_id
                if policy != "allow":
                    if policy == "forbid":
                        detail = "additionalProperties is false"
                    elif accepts(extra_spec, case_id):
                        detail = "it satisfies the additionalProperties schema but is not declared"
                    else:
                        detail = "it does not satisfy the additionalProperties schema"
                    warnings.append(
                        f"case_id is not declared by the contract ({detail}), but the platform "
                        "runtime contract requires it; added anyway"
                    )

            # status: contract declaration wins; otherwise the extra-field policy decides.
            if "status" in props:
                value, notes = resolve_status(props["status"], args.status)
                warnings.extend(notes)
                if value is not None:
                    result["status"] = value
            else:
                value = args.status or DEFAULT_STATUS
                if policy == "allow":
                    result["status"] = value
                elif policy == "schema" and accepts(extra_spec, value):
                    result["status"] = value
                    warnings.append(
                        f"status {value!r} is not declared but satisfies the additionalProperties "
                        "schema; added as an extra field"
                    )
                elif args.status is not None:
                    warnings.append(
                        f"--status {value!r} ignored: the contract does not declare status and "
                        "the additionalProperties policy does not accept it"
                    )

            # Canonical blocks go in as one unit: a partial injection (say
            # research_card without evidence) would break claim/evidence linkage.
            cluster = {name: copy.deepcopy(value) for name, value in CANONICAL.items()
                       if name not in result}
            if policy == "allow":
                result.update(cluster)
                for name in CANONICAL:
                    if name in props:
                        conflicts.append({
                            "field": name,
                            "issue": "contract declares this field; canonical block not injected",
                            "resolution": "fill per contract semantics, then note the difference",
                        })
                if conflicts:
                    result["contract_conflicts"] = conflicts
                if args.echo_contract:
                    result["output_contract"] = copy.deepcopy(case.get("output_contract"))
            else:
                fits = bool(cluster) and all(accepts(extra_spec, v) for v in cluster.values()) \
                    if policy == "schema" else False
                if fits:
                    result.update(cluster)
                elif cluster:
                    reason = ("additionalProperties is false" if policy == "forbid"
                              else "the canonical blocks do not all satisfy the "
                                   "additionalProperties schema")
                    warnings.append(
                        f"not injected {sorted(cluster)}: {reason}; map card content into "
                        "declared fields or write it to /app/output as artifacts"
                    )
                if args.echo_contract and not injectable(case.get("output_contract")):
                    warnings.append(
                        "--echo-contract ignored: output_contract is an undeclared field the "
                        "contract does not accept"
                    )
                elif args.echo_contract:
                    result["output_contract"] = copy.deepcopy(case.get("output_contract"))
    except Failure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.print_contract:
        print(f"case_id: {case_id}")
        print(f"contract: mode={contract.mode} recognized={contract.recognized} "
              f"additional={contract.additional[0]}")
        for name, spec in contract.properties.items():
            declared = spec.get("type") if isinstance(spec, dict) else None
            print(f"  - {name}: {declared or 'unspecified'}")
        for name in contract.required:
            if name not in contract.properties:
                print(f"  - {name}: required, type unspecified")

    for message in warnings:
        print(f"WARN: {message}", file=sys.stderr)

    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.dry_run:
        print(text)
        return 0

    if out_path.exists() and not args.force:
        print(f"ERROR: {out_path} exists; pass --force to overwrite", file=sys.stderr)
        return 1
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: cannot write {out_path}: {exc}", file=sys.stderr)
        return 2

    print(f"OK: wrote skeleton to {out_path} "
          f"({len(result)} field(s), contract={contract.mode}, "
          f"additional={contract.additional[0]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
