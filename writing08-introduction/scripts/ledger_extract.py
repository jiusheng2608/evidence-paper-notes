#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 - build the fact ledger.

Reads /input/case.json and /input/task.md, discovers the material files the
case actually points at, extracts text, and cuts it into numbered evidence
units. Nothing is summarised and nothing is inferred: every unit is a verbatim
sentence with a locator that points back into the source file.

Usage
-----
    python ledger_extract.py --case /input/case.json --task /input/task.md \
        --out /app/work/ledger.json

Exit codes: 0 clean, 2 blocking violation (no material / unreadable), 1 crash.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402


def build(case_path: Path, task_path: Path, input_dir: Path | None) -> dict:
    violations: list[dict] = []
    case = {}
    if case_path.is_file():
        try:
            case = C.read_json(case_path)
        except Exception as exc:  # noqa: BLE001
            violations.append(C.violation(
                "INPUT_UNREADABLE", f"case.json 解析失败: {type(exc).__name__}",
                path=str(case_path)))
    else:
        violations.append(C.violation(
            "INPUT_UNREADABLE", "未找到 case.json", path=str(case_path)))

    if input_dir is None:
        input_dir = case_path.parent if case_path.is_file() else Path("/input")

    case_id = C.discover_case_id(case) if isinstance(case, dict) else None
    if not case_id:
        violations.append(C.violation(
            "CASE_ID_MISSING", "case.json 中未找到 case_id 类字段，将使用文件名占位"))
        case_id = case_path.stem or "unknown-case"

    contract, contract_key = C.discover_output_contract(case) if isinstance(case, dict) else ({}, "")
    if not contract:
        violations.append(C.violation(
            "CONTRACT_MISSING", "case.json 未声明 output_contract，将回退到规范字段集"))

    task_text = ""
    task_method = "missing"
    if task_path.is_file():
        task_text, task_method, _ = C.read_text_any(task_path)
    else:
        violations.append(C.violation(
            "INPUT_UNREADABLE", "未找到 task.md", path=str(task_path)))

    # ---- materials -------------------------------------------------------
    declared = C.discover_input_paths(case, input_dir) if isinstance(case, dict) else []
    if not declared:
        for name in ("paper.pdf", "materials.md", "manuscript.md", "paper.md"):
            candidate = input_dir / name
            if candidate.is_file():
                declared.append({"path": str(candidate), "json_path": "(fallback)"})
    # task.md itself is an instruction file, not material
    declared = [item for item in declared
                if Path(item["path"]).name.lower() != "task.md"]

    sources: list[dict] = []
    units: list[dict] = []
    refs: list[dict] = []
    unit_seq = 0
    ref_seq = 0

    for order, item in enumerate(declared, start=1):
        path = Path(item["path"])
        text, method, meta = C.read_text_any(path)
        source_id = f"S{order:02d}"
        if not text.strip():
            violations.append(C.violation(
                "INPUT_UNREADABLE", "文件未能抽出任何文本",
                path=str(path), method=method))
            sources.append({
                "source_id": source_id, "path": str(path),
                "declared_as": item["json_path"], "kind": path.suffix.lower().lstrip("."),
                "extract_method": method, "chars": 0, "sha256": C.sha256_file(path)
                if path.is_file() else None, "readable": False, **meta,
            })
            continue

        pages = meta.get("pages")
        if pages and len(text) / max(pages, 1) < 200:
            violations.append(C.violation(
                "NEEDS_OCR", "每页抽取字符过少，疑似扫描版",
                source=source_id, chars_per_page=round(len(text) / pages, 1)))

        sources.append({
            "source_id": source_id,
            "path": str(path),
            "declared_as": item["json_path"],
            "kind": path.suffix.lower().lstrip("."),
            "extract_method": method,
            "chars": len(text),
            "sha256": C.sha256_file(path) if path.is_file() else None,
            "readable": True,
            **{k: v for k, v in meta.items() if k != "pages"},
            **({"pages": pages} if pages else {}),
        })

        # reference list is cut off before segmentation, so its lines can never
        # be mistaken for evidence sentences
        body_text, ref_block = split_reference(text)
        for ref in C.parse_reference_lines(ref_block):
            ref_seq += 1
            ref["ref_id"] = f"R{ref_seq:03d}"
            ref["source_id"] = source_id
            refs.append(ref)

        for para_index, para in enumerate(C.split_paragraphs(body_text), start=1):
            if is_reference_heading(para):
                continue
            for sent_index, sentence in enumerate(C.split_sentences(para), start=1):
                if len(sentence.strip()) < 8:
                    continue
                if is_reference_line(sentence):
                    continue
                unit_seq += 1
                unit_id = f"U{unit_seq:03d}"
                units.append({
                    "unit_id": unit_id,
                    "source_id": source_id,
                    "locator": f"P{para_index}S{sent_index}",
                    "text": sentence,
                    "types": C.classify_unit(sentence),
                    "numbers": C.extract_numbers(sentence),
                    "citations": C.extract_citations(sentence),
                    "hedge": C.hedge_hits(sentence),
                    "negation": C.negation_hits(sentence),
                    "causal": C.causal_hits(sentence),
                })

    if not units:
        violations.append(C.violation(
            "NO_INPUT_MATERIAL", "未从任何输入文件中抽出可用的证据单元"))

    # ---- de-duplicate references by (author stem, year) ------------------
    merged: dict[tuple, dict] = {}
    for ref in refs:
        stem = (ref.get("authors") or "")[:40].lower()
        key = (stem, ref.get("year") or "")
        if key in merged:
            merged[key]["duplicate_of"] = merged[key]["ref_id"]
            merged[key].setdefault("also_in", []).append(ref["source_id"])
            continue
        merged[key] = ref
    refs_out = sorted(merged.values(), key=lambda ref: ref["ref_id"])

    ledger = {
        "schema_version": C.SCHEMA_VERSION,
        "case_id": case_id,
        "task": {
            "path": str(task_path),
            "extract_method": task_method,
            "chars": len(task_text),
            "text": task_text,
            "language": C.guess_language(task_text) if task_text else "unknown",
        },
        "contract": {
            "source_key": contract_key,
            "declared": contract,
            "field_names": sorted(contract.keys()),
        },
        "sources": sources,
        "units": units,
        "refs": refs_out,
        "stats": {
            "sources": len(sources),
            "units": len(units),
            "refs": len(refs_out),
            "numbers": sum(len(unit["numbers"]) for unit in units),
            "limitation_units": sum(1 for unit in units if "limitation" in unit["types"]),
            "result_units": sum(1 for unit in units if "result" in unit["types"]),
            "method_units": sum(1 for unit in units if "method" in unit["types"]),
        },
        "violations": violations,
        "summary": C.summarize(violations),
    }
    return ledger


REFERENCE_HEADINGS = ("references", "reference", "bibliography", "参考文献", "引用文献")


def is_reference_heading(para: str) -> bool:
    stripped = para.strip().strip("#*_ ").strip().lower()
    return stripped in REFERENCE_HEADINGS


def is_reference_line(sentence: str) -> bool:
    if len(sentence) < 12:
        return False
    return bool(__import__("re").match(
        r"^\s*(\[\d+\]|\d{1,3}[.)、]|（?\d{1,3}）)\s*\S", sentence))


def split_reference(text: str) -> tuple[str, str]:
    """Cut the text at the reference heading. Returns (body, reference_block).

    Works line-wise so it also catches a PDF where the heading shares a
    paragraph with the first entry.
    """
    lines = text.split("\n")
    heading_at = None
    for index, line in enumerate(lines):
        stripped = line.strip().strip("#*_ ").strip().lower()
        if stripped in REFERENCE_HEADINGS:
            heading_at = index
    if heading_at is not None:
        return "\n".join(lines[:heading_at]), "\n".join(lines[heading_at + 1:])

    # no heading: accept a tail that clearly looks like a list, and cut at its
    # first entry so numbered paragraphs in the body are not eaten
    window = lines[-400:]
    pattern = __import__("re").compile(r"^\s*(\[\d+\]|\d{1,3}\.)\s+\S")
    hits = [index for index, line in enumerate(window) if pattern.match(line)]
    if len(hits) >= 3:
        cut = len(lines) - len(window) + hits[0]
        return "\n".join(lines[:cut]), "\n".join(lines[cut:])
    return text, ""


def extract_reference_block(text: str) -> str:
    """Return the tail of the document that looks like a reference list."""
    lines = text.split("\n")
    start = None
    for index, line in enumerate(lines):
        stripped = line.strip().strip("#*_ ").strip().lower()
        if stripped in REFERENCE_HEADINGS:
            start = index + 1
    if start is None:
        # no heading: accept only if the tail has >= 3 bracketed entries
        tail = "\n".join(lines[-400:])
        if len(__import__("re").findall(r"^\s*\[\d+\]", tail, __import__("re").M)) >= 3:
            return tail
        return ""
    return "\n".join(lines[start:])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 1: build the fact ledger")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--out", default="/app/work/ledger.json")
    args = parser.parse_args(argv)

    case_path = Path(args.case)
    task_path = Path(args.task)
    input_dir = Path(args.input_dir) if args.input_dir else None

    try:
        ledger = build(case_path, task_path, input_dir)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL ledger_extract: {type(exc).__name__}: {exc}\n")
        return 1

    C.write_json(args.out, ledger)
    summary = ledger["summary"]
    sys.stdout.write(
        f"ledger -> {args.out} | case_id={ledger['case_id']} "
        f"| sources={ledger['stats']['sources']} units={ledger['stats']['units']} "
        f"refs={ledger['stats']['refs']} | errors={summary['errors']} "
        f"warnings={summary['warnings']}\n")
    for item in ledger["violations"]:
        sys.stdout.write(f"  [{item['severity']}] {item['code']}: {item['message']}\n")
    return 0 if summary["errors"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
