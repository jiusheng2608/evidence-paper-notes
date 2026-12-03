#!/usr/bin/env python3
"""Triage a PDF before parsing: pages, text layer, scan pages, column layout.

The point is to answer, in one call, the questions that decide the rest of the
pipeline: is there a text layer, which pages are scans, is the body two-column.
It never assumes a specific tool is installed: it probes PATH and degrades.

Usage:
    python probe_pdf.py paper.pdf [--json] [--max-pages N]

Exit codes: 0 probed, 1 file unreadable, 2 usage error.
Standard library only; external PDF tools are optional.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCAN_CHAR_THRESHOLD = 40      # a page with fewer characters than this is treated as image-only
COLUMN_GAP_RATIO = 0.18       # x-gap wider than this share of page width suggests a column gutter


def run(cmd: list[str], timeout: int = 120) -> bytes:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def have(name: str) -> bool:
    return shutil.which(name) is not None


def pdfinfo(path: Path) -> dict:
    info = {"pages": 0, "encrypted": False, "page_size": None, "raw": ""}
    if not have("pdfinfo"):
        return info
    raw = run(["pdfinfo", str(path)]).decode("utf-8", "ignore")
    info["raw"] = raw
    m = re.search(r"Pages:[ ]+([0-9]+)", raw)
    if m:
        info["pages"] = int(m.group(1))
    info["encrypted"] = bool(re.search(r"Encrypted:[ ]+yes", raw))
    m = re.search(r"Page size:[ ]+([0-9.]+) x ([0-9.]+)", raw)
    if m:
        info["page_size"] = [float(m.group(1)), float(m.group(2))]
    return info


def page_text(path: Path, page: int) -> str:
    if not have("pdftotext"):
        return ""
    return run(["pdftotext", "-f", str(page), "-l", str(page), str(path), "-"]).decode("utf-8", "ignore")


def columns_from_bbox(path: Path, page: int) -> int:
    """Count vertical text bands using word bounding boxes; 0 when unknown.

    A real gutter is rarely empty: full-width titles and figure captions put a
    few words in the middle. So instead of demanding an empty band, look for a
    bin that is clearly thinner than the surrounding density while still having
    substantial text on both sides.
    """
    if not have("pdftotext"):
        return 0
    xml = run(["pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(path), "-"])
    if not xml.strip():
        return 0
    try:
        root = ET.fromstring(xml.decode("utf-8", "ignore"))
    except ET.ParseError:
        return 0
    ns = {"x": "http://www.w3.org/1999/xhtml"}
    page_el = root.find(".//x:page", ns)
    words = root.findall(".//x:word", ns)
    if page_el is None or len(words) < 40:
        return 0
    width = float(page_el.get("width", "0") or 0)
    if width <= 0:
        return 0

    bins = [0] * 40
    for w in words:
        x = float(w.get("xMin", "0") or 0)
        bins[min(39, max(0, int(x / width * 40)))] += 1
    total = sum(bins) or 1

    lo, hi = 10, 31
    region = bins[lo:hi]
    ordered = sorted(region)
    median = ordered[len(ordered) // 2] or 1
    gutter = min(range(lo, hi), key=lambda i: bins[i])
    left = sum(bins[1:gutter])
    right = sum(bins[gutter + 1:39])

    thin = bins[gutter] <= median * 0.45
    balanced = left >= total * 0.15 and right >= total * 0.15
    if thin and balanced:
        return 2
    return 1


def columns_from_text(text: str) -> int:
    """Fallback: many lines with a wide internal gap suggest side-by-side columns."""
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 15:
        return 0
    wide = sum(1 for l in lines if re.search(r"\S\s{8,}\S", l))
    return 2 if wide >= len(lines) * 0.35 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Triage a PDF before parsing")
    ap.add_argument("pdf")
    ap.add_argument("--json", action="store_true", help="machine-readable output only")
    ap.add_argument("--max-pages", type=int, default=0, help="limit pages probed (0 = all)")
    args = ap.parse_args()

    path = Path(args.pdf)
    if not path.is_file():
        print(f"ERROR: not a file: {path}", file=sys.stderr)
        return 1

    info = pdfinfo(path)
    pages = info["pages"]
    if pages <= 0:
        # No pdfinfo: fall back to probing pages until three empties in a row.
        pages = 0
        for i in range(1, 200):
            if not page_text(path, i).strip():
                break
            pages = i
        if pages == 0:
            print("ERROR: cannot determine page count (no pdfinfo, no extractable text)", file=sys.stderr)
            return 1

    limit = pages if args.max_pages <= 0 else min(pages, args.max_pages)
    per_page = []
    for i in range(1, limit + 1):
        per_page.append(len(page_text(path, i)))

    scan_pages = [i + 1 for i, n in enumerate(per_page) if n < SCAN_CHAR_THRESHOLD]
    empty_pages = [i + 1 for i, n in enumerate(per_page) if n == 0]

    column_votes = []
    for i in range(1, min(limit, 5) + 1):
        if per_page[i - 1] < SCAN_CHAR_THRESHOLD:
            continue
        c = columns_from_bbox(path, i)
        if c == 0:
            c = columns_from_text(page_text(path, i))
        if c:
            column_votes.append(c)
    columns = max(set(column_votes), key=column_votes.count) if column_votes else 0

    report = {
        "file": path.name,
        "pages": pages,
        "pages_probed": limit,
        "encrypted": info["encrypted"],
        "page_size": info["page_size"],
        "per_page_chars": per_page,
        "scan_pages": scan_pages,
        "empty_pages": empty_pages,
        "columns": columns,
        "tools": {
            "pdfinfo": have("pdfinfo"),
            "pdftotext": have("pdftotext"),
        },
        "warnings": [],
    }
    if info["encrypted"]:
        report["warnings"].append("encrypted: text extraction may fail; report partial and state the limit")
    if scan_pages:
        report["warnings"].append(f"image-only pages (needs OCR): {scan_pages}")
    if columns == 2:
        report["warnings"].append("two-column body: read column by column, do not use layout-preserving dumps for prose")
    if not report["tools"]["pdftotext"]:
        report["warnings"].append("pdftotext missing: use another extractor declared in environment/resources.yaml")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"file      : {report['file']}")
        print(f"pages     : {pages} (probed {limit})")
        print(f"encrypted : {info['encrypted']}")
        print(f"page size : {info['page_size']}")
        print(f"columns   : {columns or 'unknown'}")
        print(f"scan pages: {scan_pages or 'none'}")
        print(f"chars/page: min={min(per_page)} max={max(per_page)} avg={sum(per_page)//max(1,len(per_page))}")
        for w in report["warnings"]:
            print(f"WARN: {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
