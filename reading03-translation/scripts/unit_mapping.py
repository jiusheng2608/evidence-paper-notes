#!/usr/bin/env python3
"""Project local records onto whatever the contract's schema actually allows.

The contract is the authority. A container item may declare three fields, or
require ``issues``, or forbid everything undeclared. This module reads that
schema and emits exactly what fits; it never assumes a fixed field set and
never guesses a field name that is not in the documented alias table.

The alias table is deliberately short. Anything beyond it needs an explicit
``--mapping`` file supplied by the agent:

    {"container": "units",
     "fields": {"target_text": "zh_text", "source_text": "en_text"}}

Required fields that cannot be produced are an error, not a blank string.

Standard library only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import check  # noqa: E402

UNIT_ALIASES: dict[str, tuple[str, ...]] = {
    "unit_id": ("unit_id", "id", "uid", "unit"),
    "source_text": ("source_text", "source", "original", "original_text", "src"),
    "target_text": ("target_text", "translation", "target", "translated_text", "tgt"),
    "unit_type": ("unit_type", "kind"),
    "page_start": ("page_start", "page"),
    "page_end": ("page_end", "end_page"),
    "issues": ("issues", "warnings", "flags"),
    "review_status": ("review_status", "review"),
    "source_spans": ("source_spans", "spans", "provenance"),
    "skip_reason": ("skip_reason", "skip", "skip_note"),
    "confidence": ("confidence",),
    "numbers": ("numbers",),
    "citations": ("citations",),
    "equations": ("equations",),
    "float_refs": ("float_refs",),
    "abbrevs": ("abbrevs",),
    "terms": ("terms",),
}

ARTIFACT_ALIASES: dict[str, tuple[str, ...]] = {
    "path": ("path", "name", "file", "filename", "location"),
    "description": ("description", "desc", "title", "purpose", "kind"),
    "sha256": ("sha256", "checksum", "checksum_sha256", "hash"),
    "bytes": ("bytes", "size", "byte_size"),
    "kind": ("kind", "type", "category"),
}

def _reverse(table: dict[str, tuple[str, ...]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for canon, names in table.items():
        for alias in names:
            out.setdefault(alias, canon)
    return out


UNIT_REVERSE = _reverse(UNIT_ALIASES)
ARTIFACT_REVERSE = _reverse(ARTIFACT_ALIASES)

DEFAULT_UNIT_FIELDS = ("unit_id", "page_start", "page_end", "source_text",
                       "target_text", "unit_type", "issues", "review_status")


class MappingError(ValueError):
    """The contract asks for something that cannot be produced honestly."""


def load_field_map(path) -> dict:
    """Read an explicit agent mapping file: {local_name: contract_name}."""
    if not path:
        return {}
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise MappingError(f"mapping file not found: {p}") from None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MappingError(f"cannot read mapping file: {exc}") from None
    if not isinstance(raw, dict):
        raise MappingError("mapping file must be a JSON object")
    fields = raw.get("fields", raw)
    if not isinstance(fields, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in fields.items()):
        raise MappingError("mapping 'fields' must be an object of string pairs")
    return fields


def _value_for(obj: dict, prop: str, field_map: dict,
               reverse: dict[str, str]) -> tuple[bool, object]:
    for local, target in field_map.items():
        if target == prop and local in obj:
            return True, obj[local]
    if prop in obj:
        return True, obj[prop]
    canon = reverse.get(prop)
    if canon and canon in obj:
        return True, obj[canon]
    return False, None


def project_object(obj: dict, spec, field_map: dict, label: str = "item",
                   aliases: dict[str, tuple[str, ...]] | None = None) -> tuple[dict, list[str]]:
    """Return (projected object, notes). Raises MappingError when required data is absent."""
    if not isinstance(spec, dict):
        return dict(obj), []

    reverse = _reverse(aliases) if aliases is not None else UNIT_REVERSE
    props = spec.get("properties")
    props = props if isinstance(props, dict) else {}
    required = [r for r in spec.get("required") or [] if isinstance(r, str)]
    additional = spec.get("additionalProperties", True)
    notes: list[str] = []

    if not props:
        if additional is False:
            if required:
                raise MappingError(f"{label}: schema requires {required} but declares no properties")
            return {}, [f"{label}: schema declares no properties; emitted an empty object"]
        row = {k: v for k, v in obj.items() if not isinstance(v, (bytes, bytearray))}
        if isinstance(additional, dict):
            kept = {}
            for k, v in row.items():
                ok_fit, why = check(additional, v)
                if ok_fit:
                    kept[k] = v
                else:
                    notes.append(f"{label}: dropped {k!r}: {'; '.join(why[:2])}")
            row = kept
        return row, notes

    row: dict = {}
    missing: list[str] = []
    for name, pspec in props.items():
        ok, value = _value_for(obj, name, field_map, reverse)
        if not ok and isinstance(pspec, dict):
            if "const" in pspec:
                ok, value = True, pspec["const"]
            elif "default" in pspec:
                ok, value = True, pspec["default"]
        if not ok:
            if name in required:
                missing.append(name)
            continue
        ok_fit, reasons = check(pspec, value)
        if ok_fit:
            row[name] = value
        elif name in required:
            missing.append(f"{name} ({'; '.join(reasons[:3])})")
        else:
            notes.append(f"{label}: dropped {name!r}: {'; '.join(reasons[:2])}")

    for name in required:
        if name in props:
            continue
        ok, value = _value_for(obj, name, field_map, reverse)
        if ok:
            row[name] = value
        else:
            missing.append(name)

    if missing:
        raise MappingError(
            f"{label}: cannot supply required field(s) {missing}; "
            f"available keys: {sorted(obj)}")

    if isinstance(additional, dict):
        for key, value in obj.items():
            if key in row or key in props:
                continue
            ok_fit, why = check(additional, value)
            if ok_fit:
                row[key] = value
            else:
                notes.append(f"{label}: extra {key!r} rejected: {'; '.join(why[:2])}")
    return row, notes


def default_unit_row(unit: dict) -> dict:
    row = {name: unit.get(name) for name in DEFAULT_UNIT_FIELDS}
    if unit.get("skip_reason"):
        row["skip_reason"] = unit["skip_reason"]
    if unit.get("source_spans"):
        row["source_spans"] = unit["source_spans"]
    if unit.get("target_text") is None:
        row["target_text"] = ""
    if row.get("issues") is None:
        row["issues"] = []
    return row


def project_rows(objs: list[dict], container_spec, field_map: dict | None = None,
                 label: str = "unit", aliases: dict[str, tuple[str, ...]] | None = None
                 ) -> tuple[list[dict], list[str]]:
    """Project a list of records onto a container schema's item definition."""
    field_map = field_map or {}
    item = container_spec.get("items") if isinstance(container_spec, dict) else None
    if not isinstance(item, dict):
        rows = [default_unit_row(o) for o in objs]
        return rows, ["container has no item schema; emitted the default field set"]

    notes: list[str] = []
    out: list[dict] = []
    for index, obj in enumerate(objs):
        row, row_notes = project_object(obj, item, field_map, f"{label}[{index}]", aliases)
        out.append(row)
        notes.extend(row_notes)
    return out, notes

if __name__ == "__main__":
    print(__doc__.strip().splitlines()[0])
    print("Library module: import it, or use the CLI in SKILL.md (finalize_result.py).")
