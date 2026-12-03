#!/usr/bin/env python3
"""Extract ordered text blocks from a PDF, page by page.

This is the executable parser: it reads geometry, detects the layout of each
page separately, clusters words into lines and paragraphs, and orders them by
reading order (left column to bottom, then right column; spanning elements end
their vertical band).

Every block carries `source_word_ids`: the indices of the words it was built
from, within that page's word list. A validator can re-extract the same words
from the PDF and check the block text is exactly those tokens.

Usage:
    python extract_blocks.py INPUT.pdf \
        --out /app/work/blocks.json \
        --pages-dir /app/work/pages \
        --diagnostics /app/work/layout_diagnostics.json

Exit codes: 0 extracted (possibly partial), 1 nothing usable, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import layout as L  # noqa: E402

TOP_BAND = 0.10
BOTTOM_BAND = 0.90


def looks_like_table_page(lines: list) -> bool:
    """A page dominated by short numeric fragments is a table, not two columns."""
    if len(lines) < 25:
        return False
    short = numeric = long = 0
    for l in lines:
        t = l.text.strip()
        if len(t) <= 14:
            short += 1
        if len(t) > 60:
            long += 1
        if re.fullmatch(r"[0-9.,%+\-–—↑↓]+", t):
            numeric += 1
    return (short / len(lines) > 0.7 and numeric / len(lines) > 0.4
            and long / len(lines) < 0.05)


def is_cell_block(b) -> bool:
    t = b.text.strip()
    return len(t) <= 14 and (bool(re.fullmatch(r"[0-9.,%+\-–—↑↓()]+", t)) or len(t.split()) <= 2)


def regroup_table_cells(ordered: list) -> tuple[list, int]:
    """Pull scattered table cells into one contiguous, row-ordered run."""
    cells = [b for b in ordered if is_cell_block(b)]
    if len(cells) < 20:
        return ordered, 0
    first = ordered.index(cells[0])
    rest = [b for b in ordered if b not in cells]
    cells.sort(key=lambda b: (round(b.y0 / 3), b.x0))
    return rest[:first] + cells + rest[first:], len(cells)


def merge_margin_halves(blocks: list[dict]) -> tuple[list[dict], int]:
    """Join two margin pieces that sit on the same baseline into one header.

    A running head is often two text boxes (journal name on the left, author on
    the right). Left as two blocks they look like a column switch in the body.
    """
    merged = 0
    out: list[dict] = []
    used: set[int] = set()
    for i, a in enumerate(blocks):
        if i in used:
            continue
        if not ({"margin-top", "margin-bottom"} & set(a["issues"])):
            out.append(a)
            continue
        for j in range(i + 1, len(blocks)):
            if j in used:
                continue
            b = blocks[j]
            if not ({"margin-top", "margin-bottom"} & set(b["issues"])):
                continue
            if abs(a["bbox"][1] - b["bbox"][1]) > 4:
                continue
            overlap = min(a["bbox"][2], b["bbox"][2]) - max(a["bbox"][0], b["bbox"][0])
            if overlap > 0:
                continue
            lo, hi = sorted((a, b), key=lambda x: x["bbox"][0])
            joined = dict(lo)
            joined["text"] = lo["text"] + " " + hi["text"]
            joined["bbox"] = [lo["bbox"][0], min(lo["bbox"][1], hi["bbox"][1]),
                              hi["bbox"][2], max(lo["bbox"][3], hi["bbox"][3])]
            joined["source_word_ids"] = sorted(lo["source_word_ids"] + hi["source_word_ids"])
            joined["issues"] = [x for x in lo["issues"] if x not in ("margin-top", "margin-bottom")]
            joined["issues"].append("margin-merged")
            joined["issues"].append("margin-top" if "margin-top" in a["issues"] else "margin-bottom")
            out.append(joined)
            used.add(i)
            used.add(j)
            merged += 1
            break
        if i not in used:
            out.append(a)
    return out, merged


def page_blocks(pdf: str, page: int, backend: str) -> dict:
    words, pw, ph, used = L.read_page(pdf, page, backend)
    if not words:
        return {"page": page, "blocks": [], "columns": 0, "gutter": None,
                "width": pw, "height": ph, "backend": used, "word_count": 0,
                "issues": ["empty-page"], "table_structure_status": "none",
                "table_cells": 0, "merged_margin_pairs": 0}

    ncols, gutter = L.detect_columns(words, pw)
    lines = L.build_lines(words)

    table_page = looks_like_table_page(lines)
    if table_page:
        ordered = sorted(L.build_blocks(lines), key=lambda b: (round(b.y0 / 4), b.x0))
    elif ncols == 2 and gutter is not None:
        left_lines, right_lines, span_lines = [], [], []
        for line in lines:
            lft, rgt, spn = L.split_at_gutter(line, gutter)
            if lft:
                left_lines.append(lft)
            if rgt:
                right_lines.append(rgt)
            if spn:
                span_lines.append(spn)
        ordered = L.order_two_column(L.build_blocks(left_lines), L.build_blocks(right_lines),
                                     L.build_blocks(span_lines))
    else:
        ordered = L.build_blocks(lines)

    ordered, cell_count = regroup_table_cells(ordered)

    out = []
    for b in ordered:
        text, ops = L.normalize_text(b.text)
        if not text:
            continue
        btype, extra = L.classify(b)
        if table_page and len(text) <= 14:
            btype = "table_cell"
        issues = list(ops)
        y_mid = (b.y0 + b.y1) / 2
        if ph > 0 and y_mid < ph * TOP_BAND:
            issues.append("margin-top")
        if ph > 0 and y_mid > ph * BOTTOM_BAND:
            issues.append("margin-bottom")
        if used == "plain":
            issues.append("layout_unverified")
        out.append({
            "type": btype,
            "text": text,
            "bbox": [round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1)],
            "source_word_ids": [w.index for line in b.lines for w in line.words],
            "issues": issues,
            **extra,
        })

    out, merged = merge_margin_halves(out)

    issues = []
    if ncols == 0:
        issues.append("sparse-page" if len(words) < 40 else "columns-undetermined")
    if used == "plain":
        issues.append("no-geometry-backend")
    table_status = "none"
    has_caption = any(b["type"] == "table_caption" for b in out)
    if cell_count >= 20:
        table_status = "partial"
        issues.append("table-region-cells-only")
    elif has_caption:
        # A table caption with no table object: rows were emitted as text blocks,
        # so row/column ownership is not established.
        table_status = "unverified"
        issues.append("table-caption-without-table-object")
    return {"page": page, "blocks": out, "columns": ncols, "gutter": gutter,
            "width": pw, "height": ph, "backend": used, "word_count": len(words),
            "issues": issues, "table_structure_status": table_status,
            "merged_margin_pairs": merged, "table_cells": cell_count}


def mark_margins(pages: list[dict]) -> dict:
    seen: dict[str, set[int]] = {}
    for p in pages:
        for b in p["blocks"]:
            if {"margin-top", "margin-bottom"} & set(b["issues"]):
                key = " ".join(b["text"].split())[:120]
                seen.setdefault(key, set()).add(p["page"])

    promoted = {"header": 0, "footer": 0, "single": 0}
    for p in pages:
        for b in p["blocks"]:
            if not ({"margin-top", "margin-bottom"} & set(b["issues"])):
                continue
            key = " ".join(b["text"].split())[:120]
            repeated = len(seen.get(key, ())) >= 2
            page_number = bool(re.fullmatch(r"[0-9]{1,4}", key))
            if repeated or page_number:
                b["type"] = "header" if "margin-top" in b["issues"] else "footer"
                b["confidence"] = "high"
                promoted[b["type"]] += 1
            else:
                b["confidence"] = "low"
                b["issues"].append("single-occurrence-margin")
                promoted["single"] += 1
    return promoted


def layout_state(pages: list[dict], backend: str) -> tuple[str, list[int], list[int]]:
    """verified / partial / unverified, plus determined and undetermined pages."""
    if backend == "plain":
        return "unverified", [], [p["page"] for p in pages]
    body = [p for p in pages if p["word_count"] >= 40]
    if not body:
        return "unverified", [], [p["page"] for p in pages]
    determined = [p["page"] for p in body if p["columns"] in (1, 2)]
    undetermined = [p["page"] for p in body if p["columns"] not in (1, 2)]
    if not undetermined:
        return "verified", determined, []
    if len(determined) >= 0.8 * len(body):
        return "partial", determined, undetermined
    return "unverified", determined, undetermined


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract ordered blocks from a PDF")
    ap.add_argument("pdf")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages-dir")
    ap.add_argument("--diagnostics")
    ap.add_argument("--backend", default="", help="bbox | bbox_layout | plain (default: auto)")
    ap.add_argument("--max-pages", type=int, default=0)
    args = ap.parse_args()

    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"ERROR: not a file: {pdf}", file=sys.stderr)
        return 2

    backend = args.backend or L.pick_backend()
    if backend != "plain" and not L.backend_works(str(pdf), backend):
        print(f"WARN: backend '{backend}' produced no word boxes; falling back to plain text",
              file=sys.stderr)
        backend = "plain"

    pages_total = 0
    if L.have("pdfinfo"):
        info = L.run(["pdfinfo", str(pdf)]).decode("utf-8", "ignore")
        m = re.search(r"Pages:[ ]+([0-9]+)", info)
        pages_total = int(m.group(1)) if m else 0
    if pages_total <= 0:
        print("ERROR: cannot determine page count", file=sys.stderr)
        return 1
    if args.max_pages:
        pages_total = min(pages_total, args.max_pages)

    pages, blocks, order = [], [], 0
    for page in range(1, pages_total + 1):
        data = page_blocks(str(pdf), page, backend)
        pages.append(data)
        for b in data["blocks"]:
            order += 1
            b["block_id"] = f"B-{order:04d}"
            b["page"] = page
            b["order"] = order
            b.setdefault("confidence", "high" if backend != "plain" else "low")
            b.setdefault("source", "text-layer" if backend != "plain" else "plain-text")
            b.setdefault("issues", [])
            blocks.append(b)

    promoted = mark_margins(pages)
    state, determined, undetermined = layout_state(pages, backend)

    if args.pages_dir:
        pdir = Path(args.pages_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        for page in range(1, pages_total + 1):
            txt = L.run(["pdftotext", "-f", str(page), "-l", str(page), str(pdf), "-"]).decode(
                "utf-8", "ignore")
            (pdir / f"p{page:02d}.txt").write_text(txt, encoding="utf-8")

    counts: dict[str, int] = {}
    for b in blocks:
        counts[b["type"]] = counts.get(b["type"], 0) + 1
    table_pages = [p["page"] for p in pages if p["table_structure_status"] != "none"]
    diagnostics = {
        "file": pdf.name,
        "pages": pages_total,
        "backend": backend,
        "layout_state": state,
        "layout_verified": state == "verified",
        "layout_pages_determined": determined,
        "layout_pages_undetermined": undetermined,
        "page_layouts": [
            {"page": p["page"], "columns": p["columns"], "gutter": p["gutter"],
             "width": p["width"], "height": p["height"], "word_count": p["word_count"],
             "blocks": len(p["blocks"]), "issues": p["issues"],
             "table_structure_status": p["table_structure_status"],
             "table_cells": p["table_cells"]}
            for p in pages
        ],
        "type_counts": counts,
        "margins": promoted,
        "table_pages": table_pages,
        "table_structure_status": "partial" if table_pages else "none",
        "normalisation": ["soft-hyphen-removed", "end-of-line-hyphen-joined",
                          "runs-of-spaces-collapsed"],
        "provenance": "every block carries source_word_ids into its page's word list",
        "notes": [
            "text is verbatim apart from whitespace, soft hyphens and end-of-line hyphenation",
            "margin blocks are promoted to header/footer only when the text repeats or is a page number",
            "figure_text marks discrete graphics labels; it is not prose",
            "table_structure_status=partial means cells were found but row/column ownership is NOT verified",
        ],
    }
    if state != "verified":
        diagnostics["notes"].append(
            f"layout_state={state}: pages {undetermined} could not be judged; "
            "do not report the whole document as fully verified")

    payload = {
        "file": pdf.name,
        "pages": pages_total,
        "backend": backend,
        "layout_state": state,
        "layout_verified": state == "verified",
        "blocks": blocks,
        "diagnostics": diagnostics,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.diagnostics:
        Path(args.diagnostics).parent.mkdir(parents=True, exist_ok=True)
        Path(args.diagnostics).write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2),
                                          encoding="utf-8")

    two = sum(1 for p in pages if p["columns"] == 2)
    one = sum(1 for p in pages if p["columns"] == 1)
    print(f"OK: {pdf.name} | pages={pages_total} | backend={backend} | "
          f"blocks={len(blocks)} | 1-col={one} 2-col={two} | layout_state={state}")
    if state != "verified":
        print(f"WARN: layout_state={state}; undetermined pages {undetermined}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
