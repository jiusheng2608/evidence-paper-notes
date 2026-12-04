#!/usr/bin/env python3
"""Export translation batches and write translations back safely.

Two subcommands:

  export  pick N consecutive clean body units and write one batch file
  apply   read a filled batch and write the translations back atomically

"Clean" means unit_type == body and none of source_gap / oversized_unit /
sentence_fragment / layout_ambiguous in issues.

The apply step never overwrites the original in place: it writes a temp file and
replaces, so a failed batch cannot destroy earlier work.

Usage:
    python units_batch.py export --units units.json --glossary glossary.json \
        --size 6 --out batch-01.json
    python units_batch.py apply --units units.json --batch batch-01.json

Exit codes: 0 done, 1 rejected (id mismatch, missing translation), 2 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

BAD_FLAGS = {"source_gap", "oversized_unit", "sentence_fragment", "layout_ambiguous"}


def is_clean(u, types=("body",), include_flagged=False):
    return (u.get("unit_type", "body") in types
            and (include_flagged or not (BAD_FLAGS & set(u.get("issues") or []))))


def cmd_export(args):
    data = json.loads(Path(args.units).read_text(encoding="utf-8"))
    units = data.get("units") or []
    glossary = []
    if args.glossary and Path(args.glossary).is_file():
        g = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
        glossary = [t for t in (g.get("terms") or []) if t.get("tgt")]

    picked = []
    for u in units:
        if is_clean(u, args.types, args.include_flagged) and not (u.get("target_text") or "").strip():
            picked.append(u)
        if len(picked) >= args.size:
            break
    if not picked:
        print("ERROR: no untranslated unit available for selected types/flags", file=sys.stderr)
        return 1

    prev = None
    idx = units.index(picked[0])
    if idx > 0:
        prev = units[idx - 1]
    batch = {
        "batch_id": args.batch_id or Path(args.out).stem,
        "source_file": data.get("source_file"),
        "instructions": [
            "Translate each unit into Chinese, keeping numbers, units, citation markers, "
            "equation/float numbers and abbreviations exactly as they appear.",
            "Use the glossary for every term listed below; never invent a second translation.",
            "Keep negation and hedging: may/suggest -> 可能/提示, never 一定/证明.",
            "Return one object per unit_id, in the same order, with no extra or missing ids.",
        ],
        "glossary": glossary,
        "context_before": (prev or {}).get("source_text", "")[:600],
        "units": [
            {"unit_id": u["unit_id"], "page_start": u.get("page_start"),
             "source_text": u["source_text"], "numbers": u.get("numbers", []),
             "citations": u.get("citations", []), "equations": u.get("equations", []),
             "abbrevs": u.get("abbrevs", []), "target_text": ""}
            for u in picked
        ],
    }
    Path(args.out).write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
    chars = sum(len(u["source_text"]) for u in picked)
    print(f"OK: exported {len(picked)} units ({chars} source chars) -> {args.out}")
    return 0


def _read_json(path, what):
    """Read JSON with a message a caller can act on, never a traceback."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: {what} not found: {path}", file=sys.stderr)
    except UnicodeDecodeError as exc:
        print(f"ERROR: {what} is not UTF-8: {exc}", file=sys.stderr)
    except json.JSONDecodeError as exc:
        print(f"ERROR: {what} is not valid JSON: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"ERROR: cannot read {what}: {exc}", file=sys.stderr)
    return None


def cmd_apply(args):
    units_path = Path(args.units)
    data = _read_json(units_path, "units file")
    if data is None:
        return 2
    batch = _read_json(args.batch, "batch file")
    if batch is None:
        return 2
    if not isinstance(data, dict) or not isinstance(data.get("units"), list):
        print("ERROR: units file must contain a 'units' array", file=sys.stderr)
        return 2
    if not isinstance(batch, dict) or not isinstance(batch.get("units"), list):
        print("ERROR: batch must contain a 'units' array", file=sys.stderr)
        return 2
    if not batch["units"]:
        print("ERROR: batch contains no units; nothing to apply", file=sys.stderr)
        return 1
    by_id = {u["unit_id"]: u for u in data["units"]}

    filled = {}
    for item in batch["units"]:
        if not isinstance(item, dict):
            print(f"ERROR: batch item is {type(item).__name__}, expected an object", file=sys.stderr)
            return 1
        uid = item.get("unit_id")
        tgt = (item.get("target_text") or "").strip()
        if not uid:
            print("ERROR: batch item without unit_id", file=sys.stderr)
            return 1
        if not tgt:
            print(f"ERROR: {uid} has no target_text", file=sys.stderr)
            return 1
        if uid not in by_id:
            print(f"ERROR: {uid} is not in the units file", file=sys.stderr)
            return 1
        filled[uid] = tgt

    ids_batch = [i.get("unit_id") for i in batch["units"]]
    if len(set(ids_batch)) != len(ids_batch):
        print("ERROR: duplicate unit_id inside the batch", file=sys.stderr)
        return 1

    for uid, tgt in filled.items():
        by_id[uid]["target_text"] = tgt
        by_id[uid]["terms"] = batch.get("glossary") or by_id[uid].get("terms") or []
        by_id[uid]["review_status"] = "translated"

    data["units_total"] = len(data["units"])
    tmp = tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8",
                                      dir=str(units_path.parent), suffix=".tmp")
    try:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.close()
        os.replace(tmp.name, units_path)
    except OSError as exc:
        print(f"ERROR: cannot write back: {exc}", file=sys.stderr)
        return 1

    print(f"OK: applied {len(filled)} translations back into {units_path}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Export/apply translation batches")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("export")
    e.add_argument("--units", required=True)
    e.add_argument("--glossary")
    e.add_argument("--size", type=int, default=6)
    e.add_argument("--out", required=True)
    e.add_argument("--batch-id")
    e.add_argument("--types", nargs="+", default=["body"],
                   help="unit types to export; default: body")
    e.add_argument("--include-flagged", action="store_true",
                   help="include units with source/layout flags after checking the PDF")
    e.set_defaults(func=cmd_export)

    a = sub.add_parser("apply")
    a.add_argument("--units", required=True)
    a.add_argument("--batch", required=True)
    a.set_defaults(func=cmd_apply)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
