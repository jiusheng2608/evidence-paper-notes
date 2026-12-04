#!/usr/bin/env python3
"""Explicit translation scope, derived from the document where possible.

The agent decides the range *after* reading ``/input/task.md`` and the paper,
then writes that decision down. Nothing here parses natural language.

The point of this module is that ``selection_basis`` is documentation, **not
authorisation**. The unit set is either derived from a deterministic rule over
the units file (pages / contiguous range / section headings) or, when the agent
lists units by hand, the manifest is marked ``agent-listed`` and the report says
so. A hand-written list can never be silently presented as a derived one.

    /app/work/scope.json
    {"scope_id": "abstract-introduction", "mode": "range",
     "from": "U-0004", "to": "U-0021",
     "required_types": ["body", "caption"],
     "selection_basis": "task asked for the abstract and the introduction"}

Modes:

    pages     page_start..page_end, optionally filtered by required_types
    range     contiguous slice from `from` to `to` in reading order
    sections  from each named heading to the next heading
    units     explicit list (legacy); marked agent-listed

``unit_ids`` may be supplied in any mode as a claim to be checked: for the
derived modes it must equal the derived set exactly, otherwise the manifest is
rejected with the difference spelled out.

Standard library only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

KNOWN_TYPES = ("body", "title", "heading", "caption", "formula", "footnote",
               "front_matter", "reference", "list", "table", "figure")
MODES = ("pages", "range", "sections", "units")
HEADING_NUM = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.)\s+")


class ScopeError(ValueError):
    """The manifest is unusable; the caller must not narrow the run silently."""


@dataclass
class Scope:
    scope_id: str
    unit_ids: frozenset[str]
    mode: str = "units"
    origin: str = "agent-listed"
    label: str = ""
    selection_basis: str = ""
    page_start: int | None = None
    page_end: int | None = None
    required_types: tuple[str, ...] = ()
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "scope_id": self.scope_id,
            "mode": self.mode,
            "origin": self.origin,
            "label": self.label,
            "selection_basis": self.selection_basis,
            "unit_ids": sorted(self.unit_ids),
            "unit_count": len(self.unit_ids),
            "page_start": self.page_start,
            "page_end": self.page_end,
            "required_types": list(self.required_types),
            "warnings": list(self.warnings),
        }


def _norm_title(text: str) -> str:
    t = HEADING_NUM.sub("", (text or "").strip())
    return re.sub(r"\s+", " ", t).strip().lower()


def _as_int(value, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScopeError(f"{name} must be an integer, got {type(value).__name__}")
    return value


def _filter_types(units: list[dict], types: tuple[str, ...]) -> list[dict]:
    if not types:
        return list(units)
    return [u for u in units if (u.get("unit_type") or "body") in types]


def _derive_pages(units, start, end, types):
    picked = []
    for u in units:
        ps = u.get("page_start")
        pe = u.get("page_end", ps)
        if ps is None:
            continue
        if ps >= start and (pe or ps) <= end:
            picked.append(u)
    return _filter_types(picked, types)


def _derive_range(units, first: str, last: str, types):
    ids = [u.get("unit_id") for u in units]
    if first not in ids or last not in ids:
        raise ScopeError(f"range endpoints must be known unit ids: {first!r}, {last!r}")
    i, j = ids.index(first), ids.index(last)
    if i > j:
        raise ScopeError(f"range start {first} comes after end {last} in reading order")
    return _filter_types(units[i:j + 1], types)


def _derive_sections(units, titles: tuple[str, ...], types):
    headings = [(i, _norm_title(u.get("source_text") or ""))
                for i, u in enumerate(units) if (u.get("unit_type") or "") == "heading"]
    picked: list[dict] = []
    for title in titles:
        want = _norm_title(title)
        start = next((i for i, t in headings if t == want), None)
        if start is None:
            # an unnumbered "Abstract" is often a body unit, not a heading
            start = next((i for i, u in enumerate(units)
                          if (u.get("unit_type") or "body") == "body"
                          and (u.get("source_text") or "").strip().lower().startswith(want + " ")),
                         None)
        if start is None:
            raise ScopeError(f"section {title!r} has no heading or opening paragraph in the units")
        end = next((i for i, _t in headings if i > start), len(units))
        picked.extend(units[start:end])
    seen, unique = set(), []
    for u in picked:
        if u["unit_id"] in seen:
            continue
        seen.add(u["unit_id"])
        unique.append(u)
    return _filter_types(unique, types)


def load_scope(path, units: list[dict]) -> Scope:
    """Read, derive and validate a scope manifest against the units it refers to."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScopeError(f"scope file not found: {p}") from None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ScopeError(f"cannot read scope file: {exc}") from None
    if not isinstance(raw, dict):
        raise ScopeError("scope manifest must be a JSON object")

    scope_id = raw.get("scope_id")
    if not isinstance(scope_id, str) or not scope_id.strip():
        raise ScopeError("scope_id is required and must be a non-empty string")

    mode = raw.get("mode")
    if mode is None:
        mode = "units"
    if mode not in MODES:
        raise ScopeError(f"mode must be one of {MODES}, got {mode!r}")

    required_types = raw.get("required_types")
    if required_types is not None:
        if (not isinstance(required_types, list)
                or any(not isinstance(t, str) for t in required_types)):
            raise ScopeError("required_types must be an array of strings")
        required_types = tuple(required_types)
    else:
        required_types = ()

    warnings: list[str] = []
    odd = [t for t in required_types if t not in KNOWN_TYPES]
    if odd:
        warnings.append(f"required_types has unknown type(s): {odd}")

    start = _as_int(raw.get("page_start"), "page_start")
    end = _as_int(raw.get("page_end"), "page_end")
    if start is not None and end is not None and start > end:
        raise ScopeError(f"page_start {start} is greater than page_end {end}")

    claimed = raw.get("unit_ids")
    if claimed is not None:
        if not isinstance(claimed, list) or not claimed:
            raise ScopeError("unit_ids must be a non-empty array when given")
        if any(not isinstance(x, str) or not x.strip() for x in claimed):
            raise ScopeError("unit_ids must contain non-empty strings")
        if len(set(claimed)) != len(claimed):
            dupes = sorted({x for x in claimed if claimed.count(x) > 1})
            raise ScopeError(f"unit_ids contains duplicates: {dupes}")
        known_ids = {u.get("unit_id") for u in units}
        unknown = [x for x in claimed if x not in known_ids]
        if unknown:
            raise ScopeError(f"unit_ids not present in the units file: {unknown[:8]}")

    if mode == "pages":
        if start is None or end is None:
            raise ScopeError("mode 'pages' requires page_start and page_end")
        selected = _derive_pages(units, start, end, required_types)
        origin = "derived:pages"
    elif mode == "range":
        first, last = raw.get("from"), raw.get("to")
        if not isinstance(first, str) or not isinstance(last, str):
            raise ScopeError("mode 'range' requires string fields 'from' and 'to'")
        selected = _derive_range(units, first, last, required_types)
        origin = "derived:range"
    elif mode == "sections":
        titles = raw.get("sections")
        if (not isinstance(titles, list) or not titles
                or any(not isinstance(t, str) or not t.strip() for t in titles)):
            raise ScopeError("mode 'sections' requires a non-empty 'sections' array of strings")
        selected = _derive_sections(units, tuple(titles), required_types)
        origin = "derived:sections"
        warnings.append(f"sections resolved to {len(selected)} unit(s)")
    else:
        if claimed is None:
            raise ScopeError("mode 'units' requires unit_ids")
        chosen = set(claimed)
        selected = [u for u in units if u.get("unit_id") in chosen]
        origin = "agent-listed"

    ids = [u.get("unit_id") for u in selected]
    if not ids:
        raise ScopeError("the manifest selects no unit; refusing an empty scope")

    if claimed is not None and mode != "units":
        if set(claimed) != set(ids):
            extra = sorted(set(claimed) - set(ids))
            missing = sorted(set(ids) - set(claimed))
            raise ScopeError(
                "unit_ids does not match what the mode derives "
                f"(claimed but not derived: {extra[:6]}; derived but not claimed: {missing[:6]})")

    if start is not None and end is not None:
        outside = []
        for u in selected:
            ps, pe = u.get("page_start"), u.get("page_end", u.get("page_start"))
            if ps is None:
                continue
            if ps < start or (pe or ps) > end:
                outside.append(f"{u['unit_id']}(p{ps}-{pe})")
        if outside:
            raise ScopeError(
                f"page range {start}-{end} contradicts the selected units: {outside[:6]}")

    basis = raw.get("selection_basis") or ""
    if not isinstance(basis, str):
        raise ScopeError("selection_basis must be a string")
    if len(ids) < len(units) and not basis.strip():
        raise ScopeError(
            f"scope selects {len(ids)} of {len(units)} units; selection_basis must "
            f"say why the range is narrower than the document")

    label = raw.get("label") or ""
    if not isinstance(label, str):
        raise ScopeError("label must be a string")

    for u in selected:
        ut = u.get("unit_type", "body")
        if required_types and ut not in required_types:
            warnings.append(f"{u['unit_id']} is type {ut!r}, outside required_types")

    pages = [u.get("page_start") for u in selected if u.get("page_start") is not None]
    last_page = max((u.get("page_end") or u.get("page_start")) for u in selected) if pages else end
    return Scope(scope_id=scope_id.strip(), unit_ids=frozenset(ids), mode=mode, origin=origin,
                 label=label, selection_basis=basis.strip(),
                 page_start=min(pages) if pages else start,
                 page_end=last_page,
                 required_types=required_types, warnings=warnings)

if __name__ == "__main__":
    print(__doc__.strip().splitlines()[0])
    print("Library module: import it, or use --scope with finalize_result.py.")
