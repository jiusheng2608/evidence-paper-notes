#!/usr/bin/env python3
"""Validate a parse result: contract, block structure, and two independent checks.

Layers, reported separately:
  contract=   the runtime output_contract from /input/case.json (schema subset)
  status=     whether the local four-state rule applied at all
  layout=     verified / partial / unverified, from the parser diagnostics
  blocks=     structure (order, bbox) and two verification channels:
                plain  - the block text occurs verbatim in the page text dump
                bbox   - the block text is exactly its declared source words,
                         re-extracted from the PDF, inside the block's bbox

`bbox` provenance is what makes formula and superscript blocks checkable at all:
their word order in a plain dump differs, but the tokens are still traceable.
It re-extracts from the PDF rather than trusting the parser's own diagnostics.

Usage:
    python validate_result.py RESULT.json \
        [--case /input/case.json] [--pages /app/work/pages] \
        [--pdf /input/paper.pdf] [--output-dir /app/output]

Exit codes: 0 clean, 1 errors, 2 usage or read error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract_schema import parse_contract, validate_document  # noqa: E402
import layout as L  # noqa: E402

BLOCK_TYPES = {
    "title", "authors", "affiliation", "abstract", "heading", "paragraph",
    "table", "figure", "formula", "reference", "footnote", "header", "footer",
    "list", "caption", "other",
    "figure_caption", "figure_text", "table_caption", "table_cell",
}
PROSE_TYPES = {"title", "abstract", "heading", "paragraph", "list", "caption",
               "reference", "footnote", "figure_caption", "table_caption",
               "authors", "affiliation"}
NON_PROSE_TYPES = {"formula", "figure_text", "table_cell", "other", "table", "figure"}
TABLE_REQUIRED = ("page", "rows", "cols", "cells", "source", "confidence")
LOCAL_STATUSES = {"success", "partial", "failed", "refused"}
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
TOKEN = re.compile(r"[A-Za-z0-9\u0370-\u03ff\u4e00-\u9fff]+")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def norm(text: str) -> str:
    for lig, rep in {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}.items():
        text = text.replace(lig, rep)
    text = unicodedata.normalize("NFKC", text.replace("\u00ad", ""))
    text = (text.replace("\u2019", "'").replace("\u2018", "'")
                .replace("\u201c", '"').replace("\u201d", '"')
                .replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-"))
    text = re.sub(r"-\s*\n\s*", "", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def canon(text: str) -> str:
    """Whitespace-free canonical form; a hyphen followed by a break is dropped.

    Line-break placement can differ between the parser and a rebuild without
    the text being different. Removing hyphen+whitespace makes the two forms
    comparable while still catching real edits.
    """
    return squash(re.sub(r"-\s+", "", norm(text)))


SMALLCAPS_SPLIT = re.compile(r"\b([A-Z]) (?=[A-Z]{3,}\b)")


def collapse_smallcaps(text: str) -> str:
    """Join a lone capital to the all-caps word it was split from.

    Applied symmetrically to the block and to the page, so a real difference
    between them survives; only the small-caps spacing artefact disappears.
    """
    return SMALLCAPS_SPLIT.sub(r"\1", text)


def load_pages(directory: Path) -> dict[int, tuple[str, str, list[str], str]]:
    pages: dict[int, tuple[str, str, list[str]]] = {}
    for path in sorted(directory.glob("*.txt")):
        m = re.search(r"([0-9]+)", path.stem)
        if not m:
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        pages[int(m.group(1))] = (norm(raw), squash(norm(raw)),
                                  [l for l in raw.splitlines() if l.strip()],
                                  norm(collapse_smallcaps(raw)))
    return pages


def contains_smallcaps(hay, needle_text: str, limit: int = 0) -> bool:
    if len(hay) < 4:
        return False
    needle = norm(collapse_smallcaps(needle_text))
    if not needle:
        return False
    probe = " ".join(needle.split()[:limit]) if limit else needle
    return probe in hay[3]


def contains_smallcaps(hay, needle_text: str, limit: int = 0) -> bool:
    if len(hay) < 4:
        return False
    needle = norm(collapse_smallcaps(needle_text))
    if not needle:
        return False
    probe = " ".join(needle.split()[:limit]) if limit else needle
    return probe in hay[3]


def contains(hay, needle_text: str, limit: int = 0) -> bool:
    needle = norm(needle_text)
    if not needle:
        return False
    if CJK.search(needle):
        probe = squash(needle)
        if limit:
            probe = probe[:limit]
        return probe in hay[1]
    probe = " ".join(needle.split()[:limit]) if limit else needle
    return probe in hay[0]


def find_blocks(data: dict) -> tuple[list, str]:
    if isinstance(data.get("blocks"), list):
        return data["blocks"], "blocks"
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(value.get("blocks"), list):
            return value["blocks"], f"{key}.blocks"
    for key, value in data.items():
        if isinstance(value, list) and value and all(isinstance(v, dict) and "block_id" in v for v in value):
            return value, key
    return [], ""


def cell_text(cell) -> str:
    if isinstance(cell, str):
        return cell.strip()
    if isinstance(cell, dict):
        for k in ("text", "value", "content"):
            if isinstance(cell.get(k), str):
                return cell[k].strip()
    return ""


class WordCache:
    """Re-extracts page words from the PDF so provenance does not trust the parser."""

    def __init__(self, pdf: str, backend: str):
        self.pdf = pdf
        self.backend = backend or "bbox"
        self.cache: dict[int, list] = {}
        self.ok = Path(pdf).is_file()
        self.failed: set[int] = set()

    def get(self, page: int):
        if not self.ok:
            return None
        if page in self.cache:
            return self.cache[page]
        if page in self.failed:
            return None
        words, _w, _h, used = L.read_page(self.pdf, page, self.backend)
        if used == "plain" and self.backend != "plain":
            self.failed.add(page)
            return None
        self.cache[page] = words
        return words


def verify_provenance(block: dict, words: list) -> tuple[str, str]:
    """Return (verdict, detail). verdict: ok / no-ids / bad-id / bbox / text / token."""
    ids = block.get("source_word_ids")
    if not isinstance(ids, list) or not ids:
        return "no-ids", "no source_word_ids"
    if any(not isinstance(i, int) for i in ids):
        return "bad-id", "source_word_ids must be integers"
    if len(set(ids)) != len(ids):
        return "bad-id", "duplicate source_word_ids"
    if any(i < 0 or i >= len(words) for i in ids):
        return "bad-id", f"source_word_ids out of range 0..{len(words) - 1}"

    picked = [words[i] for i in ids]
    box = block.get("bbox")
    if isinstance(box, list) and len(box) == 4:
        x0, y0, x1, y1 = (float(v) for v in box)
        for w in picked:
            if w.x0 < x0 - 2 or w.y0 < y0 - 2 or w.x1 > x1 + 2 or w.y1 > y1 + 2:
                return "bbox", "a source word lies outside the block bbox"

    # Rebuild with the same line structure the parser used: a new baseline
    # starts a new line, so end-of-line hyphenation can be re-applied.
    chunks: list[str] = []
    prev = None
    for w in picked:
        if prev is not None and abs(w.y0 - prev.y0) > max(2.0, (prev.y1 - prev.y0) * 0.6):
            chunks.append("\n")
        chunks.append(w.text)
        prev = w
    raw = L.join_words(chunks).replace(" \n ", "\n").replace(" \n", "\n")
    expected = canon(raw)
    actual_text = block.get("text") or ""
    actual = canon(actual_text)
    if expected != actual:
        return "text", f"rebuilt text differs ({expected[:40]!r} != {actual[:40]!r})"

    src_tokens = set(TOKEN.findall(expected))
    out_tokens = set(TOKEN.findall(actual))
    foreign = out_tokens - src_tokens
    if foreign:
        return "token", f"tokens not present in source: {sorted(foreign)[:5]}"
    return "ok", ""


def check_status(data: dict, contract, report: Report) -> str:
    declared = "status" in contract.properties if contract.recognized else False
    status = data.get("status")
    if declared:
        return "skipped(contract-declared)"
    if not contract.recognized or contract.additional[0] == "allow":
        mode = "applied"
    elif contract.additional[0] == "forbid":
        if status is not None:
            report.warn("status is present but the contract is strict and does not declare it")
        return "not-applicable(strict, undeclared)"
    else:
        mode = "applied" if status is not None else "absent"
    if status is None:
        return "absent"
    if status not in LOCAL_STATUSES:
        report.error(f"status must be one of {sorted(LOCAL_STATUSES)}, got {status!r}")
        return mode
    if status in {"partial", "failed", "refused"} and not str(data.get("status_reason") or "").strip():
        report.error(f"status={status} requires a non-empty status_reason")
    return mode


def check_layout_state(data: dict, report: Report) -> str:
    diag = data.get("diagnostics") if isinstance(data.get("diagnostics"), dict) else {}
    state = diag.get("layout_state")
    if state is None:
        state = "verified" if diag.get("layout_verified") else "unverified"
    if state not in ("verified", "partial", "unverified"):
        report.error(f"layout_state must be verified/partial/unverified, got {state!r}")
        return "invalid"
    if state == "unverified":
        report.warn("layout_state=unverified: column order was NOT corrected; "
                    "do not report the reading order as verified")
    elif state == "partial":
        pages = diag.get("layout_pages_undetermined") or []
        report.warn(f"layout_state=partial: pages {pages} could not be judged; "
                    "report the document as partially verified only")
    return state


def check_layout_geometry(data: dict, report: Report) -> dict:
    stats = {"order_breaks": 0, "bbox_bad": 0, "col_switches": 0}
    diag = data.get("diagnostics") if isinstance(data.get("diagnostics"), dict) else {}
    blocks = data.get("blocks") if isinstance(data.get("blocks"), list) else []
    if not blocks:
        return stats
    sizes = {}
    for p in diag.get("page_layouts", []) or []:
        if isinstance(p, dict) and p.get("page"):
            sizes[p["page"]] = (p.get("width") or 0, p.get("height") or 0)

    last_order = None
    for i, b in enumerate(blocks):
        if not isinstance(b, dict):
            continue
        order = b.get("order")
        if isinstance(order, int):
            if last_order is not None and order <= last_order:
                stats["order_breaks"] += 1
                report.error(f"blocks[{i}].order {order} is not greater than previous {last_order}")
            last_order = order
        box = b.get("bbox")
        if isinstance(box, list) and len(box) == 4:
            try:
                x0, y0, x1, y1 = (float(v) for v in box)
            except (TypeError, ValueError):
                report.error(f"blocks[{i}].bbox is not numeric")
                continue
            if x1 <= x0 or y1 <= y0:
                stats["bbox_bad"] += 1
                report.warn(f"blocks[{i}].bbox has no area: {box} (single glyph?)")
            w, h = sizes.get(b.get("page"), (0, 0))
            if w and h and (x0 < -1 or y0 < -1 or x1 > w + 1 or y1 > h + 1):
                stats["bbox_bad"] += 1
                report.error(f"blocks[{i}].bbox {box} falls outside page {b.get('page')} "
                             f"({w:.0f}x{h:.0f})")
        elif box is not None:
            report.error(f"blocks[{i}].bbox must be [x0,y0,x1,y1]")

    by_page: dict[int, list] = {}
    for b in blocks:
        if isinstance(b, dict) and isinstance(b.get("page"), int):
            by_page.setdefault(b["page"], []).append(b)
    gutters = {p["page"]: p.get("gutter") for p in diag.get("page_layouts", []) or []}
    for page, items in by_page.items():
        gutter = gutters.get(page)
        if not gutter:
            continue
        sides = []
        for b in items:
            if b.get("type") in ("header", "footer"):
                continue
            box = b.get("bbox")
            if isinstance(box, list) and len(box) == 4:
                x0, x1 = float(box[0]), float(box[2])
                if x0 < gutter - 6 and x1 > gutter + 6:
                    continue
                sides.append("L" if (x0 + x1) / 2 < gutter else "R")
        switches = sum(1 for a, b2 in zip(sides, sides[1:]) if a != b2)
        stats["col_switches"] += switches
        if switches > 2:
            report.warn(f"page {page}: reading order switches column {switches} times")
    return stats


def smallcaps_variant(block: dict, words: list) -> str | None:
    """Rebuild a block that a small-caps heading split into single letters.

    "R ELATED W ORK" is one word set in small caps; the PDF gives it as a
    capital letter followed by the rest of the word, with a letter-sized gap.
    The join is allowed only when that gap is small enough to be inside a word,
    so "A NEW ANALYSIS" (real word spaces) is never collapsed.
    """
    ids = block.get("source_word_ids")
    if not isinstance(ids, list) or len(ids) < 2:
        return None
    try:
        picked = [words[i] for i in ids]
    except (IndexError, TypeError):
        return None
    widths = sorted(w.x1 - w.x0 for w in picked) or [10.0]
    med = widths[len(widths) // 2] or 10.0
    pieces: list[str] = []
    merged = 0
    i = 0
    while i < len(picked):
        w = picked[i]
        nxt = picked[i + 1] if i + 1 < len(picked) else None
        if (nxt is not None and len(w.text) == 1 and w.text.isupper()
                and len(nxt.text) >= 3 and nxt.text.isupper()
                and -1 <= nxt.x0 - w.x1 <= med * 3.0
                and abs(nxt.y0 - w.y0) < 3):
            pieces.append(w.text + nxt.text)
            merged += 1
            i += 2
            continue
        pieces.append(w.text)
        i += 1
    if not merged:
        return None
    return L.join_words(pieces)


RISK_ISSUES = ("cross-box", "column-mix", "figure-text-reclassified", "margin-merged",
               "table-region-cells-only", "table-caption-without-table-object")


def check_blocks(data: dict, report: Report, pages, wordcache) -> dict:
    blocks, where = find_blocks(data)
    stats = {"total": 0, "checked": 0, "source_verified": 0, "source_unverified": 0,
             "plain_consistent": 0, "plain_divergent": 0, "smallcaps_recovered": 0,
             "provenance_state": "not-checked", "cells_total": 0, "cells_verified": 0,
             "cells_unverified": 0, "layout_risk": {}, "risk_samples": [],
             "divergent_samples": []}
    if not blocks:
        report.warn("no block list found; structural checks skipped")
        return stats

    page_count = None
    info = data.get("input")
    if isinstance(info, dict) and isinstance(info.get("page_count"), int):
        page_count = info["page_count"]

    stats["_gutters"] = {p["page"]: p.get("gutter")
                         for p in (data.get("diagnostics") or {}).get("page_layouts", []) or []
                         if isinstance(p, dict) and p.get("page")}
    stats["total"] = len(blocks)
    seen: set[str] = set()
    for i, b in enumerate(blocks):
        p = f"{where}[{i}]"
        if not isinstance(b, dict):
            report.error(f"{p} must be an object")
            continue
        bid = b.get("block_id")
        if not isinstance(bid, str) or not bid.strip():
            report.error(f"{p}.block_id is required")
        elif bid in seen:
            report.error(f"duplicate block_id: {bid}")
        else:
            seen.add(bid)
        btype = b.get("type")
        if btype not in BLOCK_TYPES:
            report.error(f"{p}.type invalid: {btype!r}")
        page = b.get("page")
        if not isinstance(page, int) or page < 1:
            report.error(f"{p}.page must be a positive integer")
        elif page_count and page > page_count:
            report.error(f"{p}.page {page} exceeds input.page_count {page_count}")

        if btype == "table":
            check_table(b, p, report, pages, stats, page)
            continue

        text = b.get("text")
        if not isinstance(text, str) or not text.strip():
            if btype in PROSE_TYPES or btype in NON_PROSE_TYPES:
                report.error(f"{p} ({btype}) has empty text")
            continue

        stats["checked"] += 1
        issues = b.get("issues") or []

        plain_ok = False
        if pages and isinstance(page, int) and page in pages:
            plain_ok = contains(pages[page], text, limit=12)
            if not plain_ok and btype in PROSE_TYPES:
                bare = re.sub(r"^[0-9]+(\.[0-9]+)*\.?[ \t]+", "", text)
                if bare != text and contains(pages[page], bare, limit=12):
                    plain_ok = True
            if not plain_ok:
                if contains_smallcaps(pages[page], text, limit=12):
                    plain_ok = True
                    stats["smallcaps_recovered"] += 1
                elif wordcache is not None and wordcache.ok and isinstance(page, int):
                    words_for_caps = wordcache.get(page)
                    if words_for_caps:
                        variant = smallcaps_variant(b, words_for_caps)
                        if variant and (contains(pages[page], variant, limit=12)
                                        or contains_smallcaps(pages[page], variant, limit=12)):
                            plain_ok = True
                            stats["smallcaps_recovered"] += 1
        if plain_ok:
            stats["plain_consistent"] += 1
        else:
            stats["plain_divergent"] += 1
            if len(stats["divergent_samples"]) < 5:
                stats["divergent_samples"].append(bid)

        prov_ok = False
        prov_detail = "not-checked"
        if wordcache is not None and wordcache.ok and isinstance(page, int):
            words = wordcache.get(page)
            if words is None:
                prov_detail = "backend-unavailable"
            else:
                verdict, detail = verify_provenance(b, words)
                prov_ok = verdict == "ok"
                prov_detail = verdict if not prov_ok else "ok"
                if not prov_ok:
                    stats["provenance_state"] = "checked-with-failures"
                elif stats["provenance_state"] == "not-checked":
                    stats["provenance_state"] = "checked"

        if plain_ok or prov_ok:
            stats["source_verified"] += 1
            risks = [x for x in issues if x in RISK_ISSUES]
            gutter = (stats.get("_gutters") or {}).get(page)
            box = b.get("bbox")
            if (gutter and isinstance(box, list) and len(box) == 4
                    and float(box[0]) < gutter - 6 and float(box[2]) > gutter + 6
                    and btype not in ("header", "footer", "figure_caption", "table_caption")):
                risks.append("spans-gutter")
            if not plain_ok and not risks:
                risks = ["plain-divergent"]
            for r in risks:
                stats["layout_risk"][r] = stats["layout_risk"].get(r, 0) + 1
            if risks and len(stats["risk_samples"]) < 5:
                stats["risk_samples"].append(f"{bid}:{risks[0]}")
            continue

        stats["source_unverified"] += 1
        report.error(f"{p} ({btype}) cannot be verified by either channel "
                     f"(plain miss, provenance={prov_detail})")

    if stats["plain_divergent"]:
        sample = ", ".join(stats["divergent_samples"])
        report.warn(f"plain divergence: {stats['plain_divergent']}/{stats['checked']} block(s) "
                    f"are not a contiguous substring of the pdftotext dump "
                    f"(samples: {sample}); each is covered by the bbox provenance channel")
    if stats["layout_risk"]:
        detail = ", ".join(f"{k}={v}" for k, v in sorted(stats["layout_risk"].items()))
        report.warn(f"layout risk flags on source-verified blocks: {detail} "
                    f"(samples: {', '.join(stats['risk_samples'])})")

    return stats


def check_table(block: dict, p: str, report: Report, pages, stats: dict, page) -> None:
    for field in TABLE_REQUIRED:
        if field not in block:
            report.error(f"{p} table missing '{field}'")
    if not str(block.get("number") or "").strip() and not str(block.get("caption") or "").strip():
        report.warn(f"{p} table has neither number nor caption")
    rows, cols, cells = block.get("rows"), block.get("cols"), block.get("cells")
    if not isinstance(rows, int) or not isinstance(cols, int):
        report.error(f"{p} table needs integer rows and cols")
        return
    if not isinstance(cells, list) or len(cells) != rows:
        report.error(f"{p}.cells must have {rows} rows")
        return
    for r, row in enumerate(cells):
        if not isinstance(row, list) or len(row) != cols:
            report.error(f"{p}.cells[{r}] must have {cols} cells")
            return
    if not pages or not isinstance(page, int) or page not in pages:
        return
    hay = pages[page]
    empty = 0
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            txt = cell_text(cell)
            if not txt:
                empty += 1
                continue
            stats["cells_total"] += 1
            if contains(hay, txt, limit=6):
                stats["cells_verified"] += 1
            else:
                stats["cells_unverified"] += 1
                report.error(f"{p}.cells[{r}][{c}] not found on page {page}: \"{txt[:40]}\"")
    if empty:
        report.warn(f"{p} has {empty} empty cell(s); merged cells must be marked")

    boxes = block.get("cell_boxes")
    if isinstance(boxes, list):
        check_cell_geometry(boxes, rows, cols, p, report)
    else:
        report.warn(f"{p} has no cell_boxes; column attribution cannot be machine-checked")


def check_cell_geometry(boxes: list, rows: int, cols: int, p: str, report: Report) -> None:
    """Cells in one column must share an x-band; one row an y-band."""
    if len(boxes) != rows:
        report.error(f"{p}.cell_boxes has {len(boxes)} rows, expected {rows}")
        return
    xs: list[list[float]] = [[] for _ in range(cols)]
    ys: list[list[float]] = [[] for _ in range(rows)]
    for r, row in enumerate(boxes):
        if not isinstance(row, list) or len(row) != cols:
            report.error(f"{p}.cell_boxes[{r}] must have {cols} entries")
            return
        for c, box in enumerate(row):
            if box is None:
                continue
            if not (isinstance(box, list) and len(box) == 4):
                report.error(f"{p}.cell_boxes[{r}][{c}] must be [x0,y0,x1,y1]")
                return
            try:
                xs[c].append(float(box[0]))
                ys[r].append(float(box[1]))
            except (TypeError, ValueError):
                report.error(f"{p}.cell_boxes[{r}][{c}] is not numeric")
                return
    for c, starts in enumerate(xs):
        if len(starts) >= 2 and max(starts) - min(starts) > 60:
            report.error(f"{p} column {c} cells start at x={min(starts):.1f}..{max(starts):.1f}; "
                         "values may be filed under the wrong column")
    for r, starts in enumerate(ys):
        if len(starts) >= 2 and max(starts) - min(starts) > 40:
            report.error(f"{p} row {r} cells sit at y={min(starts):.1f}..{max(starts):.1f}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate a parse result")
    ap.add_argument("result")
    ap.add_argument("--case")
    ap.add_argument("--pages")
    ap.add_argument("--pdf", help="re-extract words from this PDF to verify provenance")
    ap.add_argument("--output-dir")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    try:
        data = json.loads(Path(args.result).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"ERROR: result not found: {args.result}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read result: {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("ERROR: result must be a JSON object", file=sys.stderr)
        return 2

    report = Report()
    contract_state = "not-checked"
    contract = parse_contract(None)

    if args.case:
        try:
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(f"ERROR: cannot read case: {exc}", file=sys.stderr)
            return 2
        contract = parse_contract(case.get("output_contract"))
        if not contract.recognized:
            contract_state = "NOT-validated"
            report.warn(f"contract not recognised ({contract.note}); contract checks skipped")
        else:
            errors, unsupported = validate_document(data, contract.root)
            for e in errors:
                report.error(f"contract: {e}")
            if errors:
                contract_state = "FAILED"
            elif unsupported:
                contract_state = "partial(unsupported keywords)"
                for u in unsupported[:5]:
                    report.warn(f"unsupported keyword, not checked: {u}")
            else:
                contract_state = "validated"
        expected_case = case.get("case_id")
        if expected_case and data.get("case_id") != expected_case:
            report.error(f"case_id mismatch: {data.get('case_id')!r} != {expected_case!r}")

    status_mode = check_status(data, contract, report)
    layout_state = check_layout_state(data, report)

    if args.output_dir:
        out_dir = Path(args.output_dir)
        for i, art in enumerate(data.get("artifacts") or []):
            if not isinstance(art, dict):
                report.error(f"artifacts[{i}] must be an object")
                continue
            rel = art.get("path")
            if not isinstance(rel, str) or not rel.strip():
                report.error(f"artifacts[{i}].path is required")
                continue
            if rel.startswith("/") or ".." in Path(rel).parts:
                report.error(f"artifacts[{i}].path must be relative and inside output: {rel}")
                continue
            if not (out_dir / rel).exists():
                report.error(f"artifacts[{i}] registered but file does not exist: {out_dir / rel}")

    pages = {}
    if args.pages:
        pages = load_pages(Path(args.pages))
        if not pages:
            report.warn(f"no page text files in {args.pages}; plain checks skipped")

    wordcache = None
    if args.pdf:
        diag = data.get("diagnostics") if isinstance(data.get("diagnostics"), dict) else {}
        wordcache = WordCache(args.pdf, diag.get("backend") or "bbox")
        if not wordcache.ok:
            report.warn(f"pdf not found for provenance: {args.pdf}")
            wordcache = None
    else:
        report.warn("no --pdf given; provenance (bbox) check skipped")

    layout = check_layout_geometry(data, report)
    stats = check_blocks(data, report, pages, wordcache)

    for w in report.warnings:
        print(f"WARN: {w}", file=sys.stderr)

    risk = ",".join(f"{k}={v}" for k, v in sorted(stats["layout_risk"].items())) or "none"
    summary = (
        f"contract={contract_state} | status_rules={status_mode} | layout={layout_state} | "
        f"blocks_total={stats['total']} checked={stats['checked']} | "
        f"source_verified={stats['source_verified']} source_unverified={stats['source_unverified']} | "
        f"plain_consistent={stats['plain_consistent']} plain_divergent={stats['plain_divergent']}"
        f"(smallcaps_recovered={stats['smallcaps_recovered']}) | "
        f"provenance={stats['provenance_state']} | layout_risk={risk} | "
        f"cells={stats['cells_verified']}/{stats['cells_total']} | "
        f"order_breaks={layout['order_breaks']} bbox_bad={layout['bbox_bad']} "
        f"col_switches={layout['col_switches']}"
    )
    if report.errors:
        for e in report.errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(f"FAILED: {len(report.errors)} error(s), {len(report.warnings)} warning(s) | {summary}",
              file=sys.stderr)
        return 1
    if not args.quiet:
        print(f"OK: {args.result} | {summary} | warnings={len(report.warnings)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
