#!/usr/bin/env python3
"""Validate an evidence-paper-notes result.json.

Two independent layers, reported separately:

  contract  - the result is checked against the official output_contract using
              the supported JSON Schema subset (type, properties, required,
              enum, const, items, additionalProperties). Keywords outside that
              subset are reported as unsupported, which downgrades the contract
              state to "partial" instead of silently claiming a pass.
  local     - this skill's own structural rules (claim/evidence linkage,
              certainty obligations, artifact registration, status consistency).

Exit codes:
    0  no errors (contract may still be "partial" or "NOT validated")
    1  errors found
    2  usage or I/O error
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PurePosixPath

# Importing the sibling module must not leave __pycache__ inside the skill
# directory: those .pyc files are binaries and would ship with the submission.
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import Contract, parse_contract, validate_document  # noqa: E402

STATUS = {"success", "partial", "failed", "refused"}
VERIFICATION = {"verified", "uncertain", "unverified"}
CERTAINTY = {"explicit", "derived", "inferred", "not_reported", "uncertain"}
CLAIM_TYPES = {
    "research_question", "scope", "data", "method", "measured_result",
    "author_claim", "conclusion", "contribution", "limitation",
    "reproducibility", "knowledge_item", "metadata", "other",
}
LOCATOR_TYPES = {
    "page", "section_para", "table", "figure", "equation",
    "caption", "footnote", "abstract", "appendix", "reference",
}
EVIDENCE_REQUIRED = ("evidence_id", "source_file", "page", "locator", "support", "verification")
# Required by the platform runtime contract, so it is never treated as an
# illegal extra field even under additionalProperties: false.
PLATFORM_FIELDS = frozenset({"case_id"})


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def nonempty(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) > 0
    return True


def load_json(path: Path, label: str, report: Report):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.error(f"{label} not found: {path}")
    except (OSError, UnicodeError) as exc:
        report.error(f"{label} unreadable: {exc}")
    except json.JSONDecodeError as exc:
        report.error(f"{label} is not valid JSON: {exc}")
    return None


def check_contract(data: dict, contract: Contract | None, report: Report) -> str:
    """Validate against the official contract. Returns the contract state label."""
    if contract is None:
        report.warn("no output_contract available; contract validation was NOT performed")
        return "not-checked"

    if not contract.recognized:
        report.warn(
            f"contract shape not recognised ({contract.note}); "
            "contract validation was NOT performed, only local schema checks ran"
        )
        return "NOT-validated"

    errors, unsupported = validate_document(data, contract.root, "$", exempt=PLATFORM_FIELDS)
    for message in errors:
        report.error(f"contract: {message}")
    for message in unsupported:
        report.warn(f"contract: keyword not enforced: {message}")

    if contract.strict and "case_id" in data and "case_id" not in contract.properties:
        report.warn(
            "case_id is not declared by the strict contract but is required by the platform "
            "runtime contract; retained"
        )

    if errors:
        return "FAILED"
    if unsupported:
        return "partial(unsupported keywords)"
    return "validated"


def check_evidence(data: dict, report: Report) -> dict[str, dict]:
    if "evidence" not in data:
        report.warn("no 'evidence' block; evidence linkage checks skipped")
        return {}
    evidence = data["evidence"]
    if not isinstance(evidence, list):
        report.error("evidence must be a list")
        return {}

    input_block = data.get("input")
    page_count = input_block.get("page_count") if isinstance(input_block, dict) else None

    by_id: dict[str, dict] = {}
    for index, item in enumerate(evidence):
        prefix = f"evidence[{index}]"
        if not isinstance(item, dict):
            report.error(f"{prefix} must be an object")
            continue

        eid = item.get("evidence_id")
        if not nonempty(eid):
            report.error(f"{prefix}.evidence_id is required")
        elif eid in by_id:
            report.error(f"duplicate evidence_id: {eid}")
        else:
            by_id[eid] = item

        for field in EVIDENCE_REQUIRED:
            if not nonempty(item.get(field)):
                report.error(f"{prefix}.{field} is required")

        locator_type = item.get("locator_type")
        if locator_type is not None and locator_type not in LOCATOR_TYPES:
            report.error(f"{prefix}.locator_type invalid: {locator_type!r}")

        if item.get("verification") not in VERIFICATION:
            report.error(f"{prefix}.verification must be one of {sorted(VERIFICATION)}")

        if not nonempty(item.get("quote")) and not nonempty(item.get("excerpt")):
            report.error(f"{prefix} needs quote or excerpt to be recognisable")

        page = item.get("page")
        if isinstance(page, int) and isinstance(page_count, int) and page_count > 0 and page > page_count:
            # A warning, not an error: a wrong page_count should surface without
            # rejecting a result that may otherwise be correct.
            report.warn(f"{prefix}.page {page} exceeds input.page_count {page_count}")

    return by_id


def check_card(data: dict, evidence_ids: set[str], report: Report) -> tuple[int, set[str]]:
    if "research_card" not in data:
        report.warn("no 'research_card' block; card checks skipped")
        return 0, set()
    card = data["research_card"]
    if not isinstance(card, dict):
        report.error("research_card must be an object")
        return 0, set()

    claim_ids: list[str] = []
    referenced: set[str] = set()
    total = 0

    for group, items in card.items():
        if not isinstance(items, list):
            report.error(f"research_card.{group} must be a list")
            continue
        for index, item in enumerate(items):
            total += 1
            prefix = f"research_card.{group}[{index}]"
            if not isinstance(item, dict):
                report.error(f"{prefix} must be an object")
                continue

            claim_id = item.get("claim_id")
            if not nonempty(claim_id):
                report.error(f"{prefix}.claim_id is required")
            elif claim_id in claim_ids:
                report.error(f"duplicate claim_id: {claim_id}")
            else:
                claim_ids.append(claim_id)

            if not nonempty(item.get("claim")):
                report.error(f"{prefix}.claim is required")

            claim_type = item.get("claim_type")
            if claim_type is not None and claim_type not in CLAIM_TYPES:
                report.error(f"{prefix}.claim_type invalid: {claim_type!r}")

            certainty = item.get("certainty")
            if certainty not in CERTAINTY:
                report.error(f"{prefix}.certainty must be one of {sorted(CERTAINTY)}")
                continue

            refs = item.get("evidence_ids")

            if certainty == "not_reported":
                record = item.get("search_record")
                if not nonempty(record):
                    report.error(f"{prefix} is not_reported but has no search_record")
                elif isinstance(record, dict):
                    for key in ("scope", "terms", "result"):
                        if not nonempty(record.get(key)):
                            report.error(f"{prefix}.search_record.{key} is required")
                if isinstance(refs, list) and refs:
                    report.warn(f"{prefix} is not_reported but still cites evidence")
                continue

            if not refs:
                report.error(f"{prefix} needs evidence_ids")
            elif not isinstance(refs, list):
                report.error(f"{prefix}.evidence_ids must be a list")
            else:
                referenced.update(str(r) for r in refs)
                missing = sorted({str(r) for r in refs} - evidence_ids)
                if missing:
                    report.error(f"{prefix} references missing evidence IDs: {missing}")
                if len(set(map(str, refs))) != len(refs):
                    report.error(f"{prefix}.evidence_ids contains duplicates")

            if certainty == "derived" and not nonempty(item.get("derivation")):
                report.error(f"{prefix} is derived but has no derivation")
            if certainty == "inferred" and not nonempty(item.get("rationale")):
                report.error(f"{prefix} is inferred but has no rationale")
            if certainty == "uncertain" and not nonempty(item.get("reason")):
                report.error(f"{prefix} is uncertain but has no reason")

            if item.get("conflict") is True:
                if certainty != "uncertain":
                    report.error(f"{prefix} is conflict but certainty is not 'uncertain'")
                if not isinstance(refs, list) or len(set(map(str, refs))) < 2:
                    report.error(f"{prefix} is conflict but cites fewer than 2 evidence IDs")

    return total, referenced


def check_status(data: dict, by_id: dict[str, dict], referenced: set[str],
                 report: Report, contract: Contract | None = None,
                 strict_mode: bool = False) -> str:
    """Apply local status rules, but only where they do not fight the contract.

    Returns a label describing which rule set was actually applied, so the
    summary line keeps contract rules and local rules distinguishable.
    """
    if "status" not in data:
        report.warn("no 'status' field; status consistency checks skipped")
        return "absent"

    status = data["status"]
    declared = bool(
        contract is not None and contract.recognized and "status" in contract.properties
    )

    if status not in STATUS:
        if declared:
            # The contract owns this field: its type/enum/const already passed the
            # contract layer, so a custom value is not a local error.
            report.warn(
                f"status {status!r} is a contract-specific value, not one of the local four "
                f"states {sorted(STATUS)}; the contract enum/const governs and the local "
                "success/partial consistency rules were NOT applied"
            )
            return "skipped(contract-specific value)"
        report.error(f"status must be one of {sorted(STATUS)}")
        return "invalid"

    if status == "success":
        # Only evidence backing a final substantive claim can block success.
        # Unreferenced anchors are reported separately as orphans.
        blocking = sorted(
            eid for eid in referenced
            if eid in by_id and by_id[eid].get("verification") != "verified"
        )
        if blocking:
            report.error(f"success result cites evidence that is not verified: {blocking}")

        card = data.get("research_card") or {}
        if isinstance(card, dict):
            for group, items in card.items():
                if not isinstance(items, list):
                    continue
                for index, item in enumerate(items):
                    if isinstance(item, dict) and item.get("certainty") == "uncertain":
                        report.error(
                            f"success result cannot contain uncertain claim: "
                            f"research_card.{group}[{index}]"
                        )

    if status != "success":
        # Under a contract that blocks the canonical fields these may legitimately
        # be absent, so the obligation is downgraded to a warning there instead of
        # failing a result that is structurally correct for the official schema.
        for field in ("status_reason", "uncertainties", "change_record"):
            if field in data and not nonempty(data[field]):
                message = f"non-success result has an empty '{field}'"
            elif field not in data:
                message = f"non-success result has no '{field}' field"
            else:
                continue
            if strict_mode:
                report.warn(message)
            else:
                report.error(message)

    return "applied"


def check_artifacts(data: dict, output_dir: Path | None, report: Report) -> None:
    if "artifacts" not in data:
        return
    artifacts = data["artifacts"]
    if artifacts in (None, []):
        return
    if not isinstance(artifacts, list):
        report.error("artifacts must be a list")
        return

    for index, item in enumerate(artifacts):
        prefix = f"artifacts[{index}]"
        path = item.get("path") if isinstance(item, dict) else item
        if not nonempty(path) or not isinstance(path, str):
            report.error(f"{prefix}.path is required")
            continue
        pure = PurePosixPath(path.replace("\\", "/"))
        if pure.is_absolute() or ".." in pure.parts:
            report.error(f"{prefix}.path must be relative to /app/output: {path}")
            continue
        if output_dir is not None and not (output_dir / pure).is_file():
            report.error(f"{prefix} registered but file does not exist: {output_dir / pure}")


def has_canonical_content(data: dict) -> bool:
    for key in ("research_card", "evidence", "paper"):
        if nonempty(data.get(key)):
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate evidence-paper-notes result.json")
    parser.add_argument("result", help="path to result.json")
    parser.add_argument("--case", help="path to /input/case.json (enables contract validation)")
    parser.add_argument("--output-dir", help="directory artifacts are relative to (enables existence check)")
    parser.add_argument("--quiet", action="store_true", help="only print errors")
    args = parser.parse_args()

    report = Report()
    result_path = Path(args.result)
    data = load_json(result_path, "result.json", report)
    if data is None:
        for message in report.errors:
            print(f"ERROR: {message}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("ERROR: result.json must be a JSON object", file=sys.stderr)
        return 2

    case = None
    if args.case:
        case = load_json(Path(args.case), "case.json", report)
        if case is None:
            for message in report.errors:
                print(f"ERROR: {message}", file=sys.stderr)
            return 2

    raw_contract = None
    if isinstance(case, dict):
        raw_contract = case.get("output_contract")
        case_id = case.get("case_id") or case.get("id")
        if case_id and data.get("case_id") and str(case_id) != str(data.get("case_id")):
            report.error(f"case_id mismatch: result={data.get('case_id')!r} case={case_id!r}")
    if raw_contract is None:
        raw_contract = data.get("output_contract")

    contract = parse_contract(raw_contract) if raw_contract is not None else None

    if not nonempty(data.get("case_id")):
        report.error("case_id is required (platform runtime contract)")

    contract_state = check_contract(data, contract, report)

    by_id = check_evidence(data, report)
    evidence_ids = set(by_id)
    claim_total, referenced = check_card(data, evidence_ids, report)
    policy = contract.additional[0] if contract is not None and contract.recognized else "allow"
    strict_mode = policy != "allow"
    status_rules = check_status(data, by_id, referenced, report,
                                contract=contract, strict_mode=strict_mode)
    check_artifacts(data, Path(args.output_dir) if args.output_dir else None, report)

    orphans = sorted(evidence_ids - referenced)
    if orphans:
        report.warn(f"evidence not referenced by any claim (orphans, do not block success): {orphans}")

    if (contract_state in {"not-checked", "NOT-validated"}
            and not has_canonical_content(data)
            and data.get("status") not in {"failed", "refused"}):
        # failed/refused legitimately carry no card content: the paper could not
        # be read, or the task demanded fabrication. Only success/partial must
        # show evidence that work was actually done.
        report.error(
            "no recognisable result content (research_card / evidence / paper are all empty) "
            f"and the contract state is {contract_state}"
        )

    for message in report.warnings:
        if not args.quiet:
            print(f"WARN: {message}", file=sys.stderr)

    if report.errors:
        for message in report.errors:
            print(f"ERROR: {message}", file=sys.stderr)
        print(
            f"FAILED: {len(report.errors)} error(s), {len(report.warnings)} warning(s) | "
            f"contract={contract_state} | status_rules={status_rules}",
            file=sys.stderr,
        )
        return 1

    if not args.quiet:
        print(
            f"OK: {result_path} | contract={contract_state} | local=passed | "
            f"status_rules={status_rules} | evidence={len(evidence_ids)} | "
            f"claims={claim_total} | warnings={len(report.warnings)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
