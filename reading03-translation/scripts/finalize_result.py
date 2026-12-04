#!/usr/bin/env python3
"""Build the official deliverables, atomically and honestly.

Inputs: ``/input/case.json`` (with ``output_contract``), the PDF, the units
file, optionally a glossary and an explicit scope manifest.

Outputs (one generation, published together):

    result.json               the official answer, shaped by output_contract
    translation-units.json    every unit, with an ``in_scope`` flag
    bilingual-translation.md  human-readable source/target for the scope
    glossary.json             the locked glossary
    validation-report.json    coverage, uncertainty, review state, provenance

Guarantees:

* the status written into the contract is never stronger than the evidence —
  a failed run cannot surface as success (see ``status_map``);
* required contract fields that cannot be produced abort the run instead of
  being filled with blanks or guesses (see ``unit_mapping``);
* everything is staged in a temporary directory and validated before any file
  in the output directory is touched, so a failing run leaves the previous
  generation byte-identical;
* the output directory is never cleaned; unrelated files stay where they are.

Usage:
    python finalize_result.py --input-dir /input --output-dir /app/output \\
        --units /app/work/units.json [--glossary /app/work/glossary.json] \\
        [--scope /app/work/scope.json] [--pdf /input/paper.pdf] \\
        [--mapping /app/work/mapping.json] [--status auto]

Exit codes: 0 published and schema-valid, 1 blocked, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_translation as V  # noqa: E402
from contract_schema import (accepts, check, parse_contract, scan_unsupported,
                             validate_document)  # noqa: E402
from scope_spec import ScopeError, load_scope  # noqa: E402
from status_map import StatusMappingError, map_status  # noqa: E402
from unit_mapping import (ARTIFACT_ALIASES, MappingError, load_field_map,  # noqa: E402
                          project_object, project_rows)

CONTAINERS = ("units", "segments", "paragraphs", "items", "blocks")
TEXT_FIELDS = ("translation", "translated_text", "text", "markdown", "answer", "content")
ARTIFACT_FIELDS = ("artifacts", "files", "outputs")
NOTE_FIELDS = ("status_reason", "reason", "comment", "message")
UNCERTAINTY_FIELDS = ("uncertainties", "unresolved_issues", "warnings", "issues")

UNRECOVERABLE = "unrecoverable_source_gap"
# An array field can carry the detail; a string field can only carry a summary.
# Prefer the array so the unit id and code survive into the contract.
WARNING_SINKS = UNCERTAINTY_FIELDS + NOTE_FIELDS + ("notes", "status_notes")

ARTIFACT_ORDER = ("translation-units.json", "bilingual-translation.md",
                  "glossary.json", "validation-report.json")


class Blocked(RuntimeError):
    """The run cannot produce an honest deliverable."""


def sha256_text(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_pdf(input_dir: Path, explicit: str | None) -> tuple[Path | None, list[str], str]:
    notes: list[str] = []
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p, notes, "explicit"
        notes.append(f"explicit pdf not found: {explicit}")
    pdfs = sorted(input_dir.glob("*.pdf"))
    if len(pdfs) == 1:
        return pdfs[0], notes, "discovered"
    if not pdfs:
        notes.append("no PDF in the input directory")
        return None, notes, "missing"
    notes.append(f"{len(pdfs)} PDFs found; pick one with --pdf")
    return None, notes, "ambiguous"


def coverage(units: list[dict], ids: frozenset[str] | None) -> dict:
    rows = units if ids is None else [u for u in units if u.get("unit_id") in ids]
    by_type: dict[str, dict[str, int]] = {}
    pending: list[str] = []
    translated = skipped = 0
    for u in rows:
        t = u.get("unit_type", "body")
        slot = by_type.setdefault(t, {"total": 0, "translated": 0, "skipped": 0, "pending": 0})
        slot["total"] += 1
        if (u.get("target_text") or "").strip():
            slot["translated"] += 1
            translated += 1
        elif u.get("skip_reason"):
            slot["skipped"] += 1
            skipped += 1
        else:
            slot["pending"] += 1
            pending.append(u.get("unit_id"))
    body = by_type.get("body", {"total": 0, "translated": 0})
    return {
        "units_total": len(rows),
        "translated": translated,
        "skipped": skipped,
        "pending": len(pending),
        "untranslated_ids": pending,
        "by_type": by_type,
        "body_total": body.get("total", 0),
        "body_translated": body.get("translated", 0),
        "body_coverage": round(body["translated"] / body["total"], 4) if body.get("total") else None,
        "translated_ratio": round(translated / len(rows), 4) if rows else None,
    }


def collect_issues(units: list[dict], ids: frozenset[str] | None) -> tuple[dict, list[dict]]:
    by_code: dict[str, dict] = {}
    unresolved: list[dict] = []
    for u in units:
        if ids is not None and u.get("unit_id") not in ids:
            continue
        codes = [c for c in (u.get("issues") or []) if isinstance(c, str)]
        for code in codes:
            slot = by_code.setdefault(code, {"count": 0, "unit_ids": []})
            slot["count"] += 1
            slot["unit_ids"].append(u.get("unit_id"))
        if UNRECOVERABLE in codes:
            unresolved.append({
                "unit_id": u.get("unit_id"),
                "code": UNRECOVERABLE,
                "detail": "the source text is incomplete at the PDF level; translated "
                          "from the visible text only, nothing was invented",
            })
    return by_code, unresolved


def human_review(units: list[dict], ids: frozenset[str] | None) -> dict:
    counts = {"reviewed": 0, "translated_not_reviewed": 0, "pending": 0,
              "uncertain": 0, "error": 0, "other": 0}
    by_status: dict[str, int] = {}
    for u in units:
        if ids is not None and u.get("unit_id") not in ids:
            continue
        st = u.get("review_status") or "pending"
        by_status[st] = by_status.get(st, 0) + 1
        if st in ("reviewed", "checked", "approved"):
            counts["reviewed"] += 1
        elif st in ("translated", "machine_translated", "draft"):
            counts["translated_not_reviewed"] += 1
        elif st in ("pending", "unreviewed"):
            counts["pending"] += 1
        elif st in ("uncertain", "flagged", "needs_review"):
            counts["uncertain"] += 1
        elif st in ("error", "rejected", "failed"):
            counts["error"] += 1
        else:
            counts["other"] += 1
    counts["by_status"] = by_status
    return counts


def decide_status(scope_cov: dict, units_in_scope: list[dict], unresolved: list[dict],
                  validator_errors: list[str], contract, required_types) -> tuple[str, str]:
    """Return (internal status, one-line reason). Never claims more than the data.

    A unit marked ``skip_reason`` is deliberately not translated — that is fine
    for a reference list, but it must not count as a finished body paragraph.
    The check is therefore on ``target_text`` alone, for the required types.
    """
    if scope_cov["pending"]:
        first = scope_cov["untranslated_ids"][0]
        return "partial", (f"{scope_cov['pending']} of {scope_cov['units_total']} scope unit(s) "
                           f"have neither a translation nor a skip_reason (first: {first})")

    wanted = set(required_types) if required_types else {"body"}
    missing = [u.get("unit_id") for u in units_in_scope
               if (u.get("unit_type") or "body") in wanted
               and not (u.get("target_text") or "").strip()]
    if missing:
        return "partial", (f"{len(missing)} of {scope_cov['units_total']} scope unit(s) of type "
                           f"{sorted(wanted)} have no translation (first: {missing[0]}); "
                           f"a skip_reason does not count as translated")
    if validator_errors:
        return "partial", (f"validator reported {len(validator_errors)} rule violation(s); "
                           f"first: {validator_errors[0][:120]}")
    if unresolved:
        declared = set(contract.properties) if contract.recognized else set()
        sink = next((f for f in WARNING_SINKS if f in declared), None)
        if sink:
            return "success", (f"all {scope_cov['units_total']} scope unit(s) translated; "
                               f"{len(unresolved)} unresolved issue(s) recorded in {sink!r}")
        return "partial", (f"all scope units translated, but {len(unresolved)} unresolved "
                           f"issue(s) cannot be recorded: the contract declares no "
                           f"warning or notes field")
    return "success", f"all {scope_cov['units_total']} scope unit(s) translated; no unresolved issues"


def bilingual_markdown(units: list[dict], scope, scope_cov: dict, doc_cov: dict,
                       status: str, basis: str) -> str:
    label = (scope.label or scope.scope_id) if scope else "whole document"
    out = ["# 双语对照 / Bilingual translation", "",
           f"- 范围 / scope: {label}"
           + (f" (`{scope.scope_id}`)" if scope else " (whole document)"),
           f"- 范围单元 / scope units: {scope_cov['translated']}/{scope_cov['units_total']} 已译",
           f"- 全文进度 / document progress: {doc_cov['translated']}/{doc_cov['units_total']} "
           f"units; body {doc_cov['body_translated']}/{doc_cov['body_total']}",
           f"- 状态 / status: {status} — {basis}", "", "---", ""]
    for u in units:
        out.append(f"## {u.get('unit_id')} · p{u.get('page_start')}-{u.get('page_end')} "
                   f"· {u.get('unit_type', 'body')}")
        out.append("")
        out.append("**原文 / Source**")
        out.append("")
        out.append((u.get("source_text") or "").strip())
        out.append("")
        out.append("**译文 / Target**")
        out.append("")
        tgt = (u.get("target_text") or "").strip()
        out.append(tgt if tgt else f"_未译 / not translated: {u.get('skip_reason') or 'pending'}_")
        issues = [c for c in (u.get("issues") or []) if isinstance(c, str)]
        if issues:
            out.append("")
            out.append(f"_issues: {', '.join(issues)}_")
        if UNRECOVERABLE in issues:
            out.append("")
            out.append("> 原文缺失：该段在 PDF 中不完整（缺少句首或整句），"
                       "译文只依据可见原文，未补写任何缺失内容。")
            out.append("> Source is incomplete at the PDF level; the translation covers "
                       "only the visible text.")
        out.append("")
    return "\n".join(out)


def build_result(contract, case: dict, units_in_scope: list[dict], artifacts: list[dict],
                 status_value: str, reason: str, unresolved: list[dict],
                 field_map: dict, progress_note: str = "") -> tuple[dict, list[str]]:
    """Fill only declared fields. Raises Blocked when a required field is unmappable."""
    notes: list[str] = []
    recognized = contract.recognized
    declared = set(contract.properties) if recognized else set()
    result: dict = {}

    if not recognized or "case_id" in declared:
        result["case_id"] = case.get("case_id") or case.get("id") or ""
    elif recognized:
        notes.append("contract does not declare case_id; left out")

    if not recognized or "status" in declared:
        result["status"] = status_value

    container = next((c for c in CONTAINERS if c in declared), None)
    if container:
        spec = contract.properties.get(container)
        try:
            rows, map_notes = project_rows(units_in_scope, spec, field_map, "units")
        except MappingError as exc:
            raise Blocked(str(exc)) from None
        result[container] = rows
        notes.extend(map_notes)
    else:
        text_field = next((f for f in TEXT_FIELDS if f in declared), None)
        if text_field:
            text = "\n\n".join(
                f"{u.get('unit_id')}: {(u.get('target_text') or '').strip()}".rstrip()
                for u in units_in_scope)
            ok_fit, why = check(contract.properties.get(text_field), text)
            if not ok_fit:
                raise Blocked(f"{text_field!r} cannot satisfy the contract: {'; '.join(why[:3])}")
            result[text_field] = text
            notes.append(f"no units container; full text written to {text_field!r}")
        elif recognized:
            notes.append("contract has no container and no text field; units live in artifacts")

    art_field = next((f for f in ARTIFACT_FIELDS if f in declared), None)
    if art_field:
        spec = contract.properties.get(art_field)
        item = spec.get("items") if isinstance(spec, dict) else None
        if isinstance(item, dict):
            projected = []
            for a in artifacts:
                try:
                    row, _ = project_object(a, item, {}, "artifact", ARTIFACT_ALIASES)
                except MappingError as exc:
                    raise Blocked(str(exc)) from None
                projected.append(row)
            result[art_field] = projected
        else:
            result[art_field] = artifacts

    for name in NOTE_FIELDS:
        if name in declared and name not in result:
            text = reason
            if progress_note:
                text += " | " + progress_note
            if unresolved:
                text += " | unresolved: " + ", ".join(
                    f"{x['unit_id']}({x['code']})" for x in unresolved)
            if notes:
                text += " | " + "; ".join(notes)
            if accepts(contract.properties.get(name), text):
                result[name] = text
            else:
                notes.append(f"could not write the reason into {name!r}")

    if unresolved:
        for name in UNCERTAINTY_FIELDS:
            if name not in declared or name in result:
                continue
            spec = contract.properties.get(name)
            for candidate in (unresolved,
                              [f"{x['unit_id']}: {x['code']}" for x in unresolved],
                              "; ".join(f"{x['unit_id']}: {x['code']}" for x in unresolved)):
                if accepts(spec, candidate):
                    result[name] = candidate
                    break
            else:
                notes.append(f"could not record unresolved issues in {name!r}")

    return result, notes


def publish(out: Path, files: dict[str, str], gen_id: str) -> None:
    """Stage every file, verify it, then move them in with result.json last."""
    out.mkdir(parents=True, exist_ok=True)
    stage = out / f".staging-{gen_id}"
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        for name, payload in files.items():
            target = stage / name
            with open(target, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
        for name in files:
            target = stage / name
            if target.stat().st_size == 0:
                raise Blocked(f"staged {name} is empty")
            target.read_text(encoding="utf-8")
        order = [n for n in files if n != "result.json"] + ["result.json"]
        for name in order:
            os.replace(stage / name, out / name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def run_validator(units_in_scope: list[dict], glossary: dict) -> tuple[list[str], list[str]]:
    """Run the rule checks in-process; returns (errors, warnings)."""
    glossary_map = {t["src"]: t["tgt"] for t in (glossary.get("terms") or [])
                    if isinstance(t, dict) and t.get("src") and t.get("tgt")}
    report = V.Report()
    for index, u in enumerate(units_in_scope):
        if (u.get("target_text") or "").strip():
            V.check_unit(u, index, report, glossary_map)
    V.check_consistency(units_in_scope, report)
    return list(report.errors), list(report.warnings)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the official deliverables")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--units", default="")
    ap.add_argument("--glossary", default="")
    ap.add_argument("--scope", default="", help="explicit scope manifest (JSON)")
    ap.add_argument("--mapping", default="", help="explicit local->contract field mapping")
    ap.add_argument("--pdf", default="")
    ap.add_argument("--status", default="auto", choices=["auto", "success", "partial", "failed"])
    args = ap.parse_args()

    inp = Path(args.input_dir)
    out = Path(args.output_dir)

    case_path = inp / "case.json"
    if not case_path.is_file():
        print(f"ERROR: no case.json in {inp}", file=sys.stderr)
        return 1
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read case.json: {exc}", file=sys.stderr)
        return 1

    contract = parse_contract(case.get("output_contract"))
    if not contract.recognized:
        print(f"WARN: contract not recognised ({contract.note}); writing minimal result",
              file=sys.stderr)

    for tool in ("pdftotext", "pdfinfo"):
        if not shutil.which(tool):
            print(f"ERROR: {tool} is not available (install poppler-utils); "
                  f"refusing to claim success", file=sys.stderr)
            return 1

    pdf, notes, _how = find_pdf(inp, args.pdf or None)
    if pdf is None:
        print(f"ERROR: {'; '.join(notes)}", file=sys.stderr)
        return 1

    units_path = Path(args.units) if args.units else None
    if units_path is None or not units_path.is_file():
        print("ERROR: --units is required (run extract_translation_units.py first)",
              file=sys.stderr)
        return 1
    try:
        data = json.loads(units_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read units: {exc}", file=sys.stderr)
        return 1
    units = data.get("units") or []
    if not units:
        print("ERROR: units file is empty", file=sys.stderr)
        return 1

    glossary = {"terms": []}
    if args.glossary and Path(args.glossary).is_file():
        try:
            glossary = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(f"WARN: glossary unreadable: {exc}", file=sys.stderr)

    try:
        field_map = load_field_map(args.mapping or None)
    except MappingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    scope = None
    if args.scope:
        try:
            scope = load_scope(args.scope, units)
        except ScopeError as exc:
            print(f"ERROR: scope rejected: {exc}", file=sys.stderr)
            return 1

    scope_ids = scope.unit_ids if scope else None
    units_in_scope = [u for u in units if scope_ids is None or u.get("unit_id") in scope_ids]
    scope_cov = coverage(units, scope_ids)
    doc_cov = coverage(units, None)
    issues_by_code, unresolved = collect_issues(units, scope_ids)
    review = human_review(units, scope_ids)
    validator_errors, validator_warnings = run_validator(units_in_scope, glossary)

    required_types = scope.required_types if scope and scope.required_types else ()
    status_internal, status_basis = decide_status(scope_cov, units_in_scope, unresolved,
                                                   validator_errors, contract, required_types)
    if args.status != "auto":
        if args.status == "success" and scope_cov["pending"]:
            print(f"ERROR: --status success refused: {scope_cov['pending']} scope unit(s) "
                  f"are still untranslated", file=sys.stderr)
            return 1
        status_internal = args.status
        status_basis = f"forced by --status {args.status}"

    enum = None
    if contract.recognized:
        prop = contract.properties.get("status")
        if isinstance(prop, dict):
            enum = prop.get("enum")
    try:
        status_value, status_how = map_status(status_internal, enum)
    except StatusMappingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    gen_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    scope_dict = scope.as_dict() if scope else {
        "scope_id": "whole-document", "mode": "whole", "origin": "whole-document",
        "label": "whole document",
        "selection_basis": "no scope manifest supplied; every unit is in scope",
        "unit_ids": sorted(u.get("unit_id") for u in units),
        "unit_count": len(units), "page_start": data.get("page_range", [None, None])[0],
        "page_end": data.get("page_range", [None, None])[1], "required_types": [],
        "warnings": [],
    }

    units_payload = {
        "source_file": data.get("source_file"),
        "page_range": data.get("page_range"),
        "geometry_backend": data.get("geometry_backend"),
        "layout_detection": data.get("layout_detection"),
        "layout_status": data.get("layout_status"),
        "target_scope": scope_dict,
        "all_units_total": len(units),
        "target_units_total": len(units_in_scope),
        "units": [dict(u, in_scope=(scope_ids is None or u.get("unit_id") in scope_ids))
                  for u in units],
    }
    md = bilingual_markdown(units_in_scope, scope, scope_cov, doc_cov,
                            status_internal, status_basis)
    payloads = {
        "translation-units.json": json.dumps(units_payload, ensure_ascii=False, indent=2),
        "bilingual-translation.md": md,
        "glossary.json": json.dumps(glossary, ensure_ascii=False, indent=2),
    }
    hashes = {name: sha256_text(text) for name, text in payloads.items()}

    report = {
        "generation": {
            "id": gen_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "files": {name: {"sha256": h, "bytes": len(payloads[name].encode("utf-8"))}
                      for name, h in hashes.items()},
            "note": "validation-report.json and result.json are not listed here to avoid "
                    "a hash cycle; result.json lists every artifact it references",
        },
        "source_file": data.get("source_file"),
        "geometry_backend": data.get("geometry_backend"),
        "layout_detection": data.get("layout_detection"),
        "layout_status": data.get("layout_status"),
        "status": status_internal,
        "status_written": status_value,
        "status_mapping": status_how,
        "status_basis": status_basis,
        "target_scope": scope_dict,
        "scope_origin": scope_dict.get("origin"),
        "target_coverage": scope_cov,
        "document_progress": doc_cov,
        "issues_by_code": issues_by_code,
        "unresolved_issues": unresolved,
        "validator": {
            "source": "in-process (validate_translation)",
            "error_count": len(validator_errors),
            "warning_count": len(validator_warnings),
            "errors": validator_errors,
            "warnings": validator_warnings,
        },
        "human_review": review,
        "contract": {
            "recognized": contract.recognized,
            "mode": contract.mode,
            "unsupported_keywords": scan_unsupported(contract.root) if contract.recognized else [],
            "additional": contract.additional[0],
            "status_enum": enum,
            "status_mapping": status_how,
            "notes": notes,
        },
        "artifacts": [
            {"path": name, "kind": "data",
             "sha256": hashes.get(name),
             "bytes": len(payloads[name].encode("utf-8")) if name in payloads else None,
             "description": {
                 "translation-units.json": "every unit with its scope flag and issues",
                 "bilingual-translation.md": "source and target side by side for the scope",
                 "glossary.json": "locked glossary used for the run",
                 "validation-report.json": "this file (its own hash cannot appear inside it)",
             }[name]}
            for name in ARTIFACT_ORDER
        ],
    }
    report_text = json.dumps(report, ensure_ascii=False, indent=2)
    report_hash = sha256_text(report_text)
    payloads["validation-report.json"] = report_text

    artifacts = [
        {"path": name, "kind": "data",
         "sha256": report_hash if name == "validation-report.json" else hashes[name],
         "bytes": len(payloads[name].encode("utf-8")),
         "description": report["artifacts"][i]["description"]}
        for i, name in enumerate(ARTIFACT_ORDER)
    ]

    try:
        progress_note = ""
        if len(units_in_scope) < len(units):
            progress_note = (f"document progress {doc_cov['translated']}/{doc_cov['units_total']} units "
                             f"(body {doc_cov['body_translated']}/{doc_cov['body_total']}); "
                             f"this status covers only the declared scope, not the whole paper")
        result, map_notes = build_result(contract, case, units_in_scope, artifacts,
                                         status_value, status_basis, unresolved, field_map,
                                         progress_note)
    except Blocked as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    notes.extend(map_notes)

    if contract.recognized:
        errors, unsupported = validate_document(result, contract.root)
        if errors:
            for e in errors:
                print(f"ERROR: result violates contract: {e}", file=sys.stderr)
            return 1
        if unsupported:
            for item in unsupported[:20]:
                print(f"WARN: contract keyword not enforced: {item}", file=sys.stderr)
            if len(unsupported) > 20:
                print(f"WARN: ... and {len(unsupported) - 20} more", file=sys.stderr)
            notes.append(f"{len(unsupported)} contract keyword(s) could not be enforced: "
                         + "; ".join(unsupported[:5]))

    payloads["result.json"] = json.dumps(result, ensure_ascii=False, indent=2)

    try:
        publish(out, payloads, gen_id)
    except Blocked as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"OK: {out / 'result.json'} | case_id={result.get('case_id')} "
          f"| status={result.get('status')} ({status_how}) "
          f"| scope={scope_cov['translated']}/{scope_cov['units_total']} "
          f"| document={doc_cov['translated']}/{doc_cov['units_total']} "
          f"| artifacts={len(artifacts)} "
          f"| contract={'validated' if contract.recognized else 'not-checked'}")
    for w in validator_warnings:
        print(f"WARN: validator: {w}", file=sys.stderr)
    for n in notes:
        print(f"NOTE: {n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
