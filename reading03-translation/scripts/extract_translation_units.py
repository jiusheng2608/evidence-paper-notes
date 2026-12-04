#!/usr/bin/env python3
"""Cut a source PDF into translatable units, column-aware and page-aware.

The unit is the paragraph, not the page. Two things make that non-trivial:

  * a two-column page must be read left column top-to-bottom, then right;
  * a paragraph that continues on the next page must stay one unit, but only
    when the evidence is strong enough — otherwise the two halves stay apart
    and the second one is flagged.

Geometry comes from `pdftotext -bbox`. When no geometry is available the
extractor degrades to plain text and says so (`layout_unverified`); it never
pretends the columns were ordered.

Usage:
    python extract_translation_units.py INPUT.pdf \
        --out /app/work/units.json --glossary /app/work/glossary.json \
        --pages-dir /app/work/pages [--max-pages N] [--first-page N]

Exit codes: 0 units written (possibly partial), 1 nothing usable, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

sys.dont_write_bytecode = True

NS = {"x": "http://www.w3.org/1999/xhtml"}
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\s?%|\s?(?:pp|ms|s|kg|g|mm|cm|m|km|GB|MB|KB|h|dB))?")
CITATION = re.compile(r"\[[0-9]{1,3}(?:\s*[-,–]\s*[0-9]{1,3})*\]|\([A-Z][A-Za-z\-]+ et al\.,? \d{4}\)")
EQUATION = re.compile(r"(?<![A-Za-z])(?:Eq\.|Eqs\.|Equation|式)\s*\(?\d{1,3}(?:\s*[–-]\s*\d{1,3})?\)?")
FLOATTAB = re.compile(r"(?<![A-Za-z])(?:Fig\.|Figure|Table|Tab\.|图|表)\s*\d{1,3}[a-z]?")
ABBREV = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")
HEADING = re.compile(r"^[0-9]+(?:\.[0-9]+)*\.?[ \t]+\S|^[A-Z][A-Z0-9 \-]{6,60}$")
SENT_END = (".", "!", "?", "。", "！", "？")
TOP_BAND, BOTTOM_BAND = 0.10, 0.90


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


def have(name):
    return shutil.which(name) is not None


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=180).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


# ---------------------------------------------------------------- geometry
def read_page(pdf, page):
    """Return (words, width, height, backend). Backend is 'bbox' or 'plain'."""
    if have("pdftotext"):
        out = run(["pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(pdf), "-"])
        if b"<word" in out:
            try:
                root = ET.fromstring(out.decode("utf-8", "ignore"))
            except ET.ParseError:
                root = None
            if root is not None:
                page_el = root.find(".//x:page", NS)
                width = float(page_el.get("width", "0") or 0) if page_el is not None else 0.0
                height = float(page_el.get("height", "0") or 0) if page_el is not None else 0.0
                words = []
                for w in root.findall(".//x:word", NS):
                    t = (w.text or "").strip()
                    if not t:
                        continue
                    try:
                        words.append(Word(float(w.get("xMin")), float(w.get("yMin")),
                                          float(w.get("xMax")), float(w.get("yMax")), t))
                    except (TypeError, ValueError):
                        continue
                if words:
                    return dedupe(words), width, height, "bbox"
    txt = run(["pdftotext", "-f", str(page), "-l", str(page), str(pdf), "-"]).decode("utf-8", "ignore")
    words, y = [], 0.0
    for line in txt.splitlines():
        if not line.strip():
            y += 12
            continue
        words.append(Word(0.0, y, 600.0, y + 10, line.strip()))
        y += 12
    return words, 600.0, max(y, 1.0), "plain"


def dedupe(words, tol=0.6):
    """Drop overprinted duplicates: same text on the same spot (shadow layers)."""
    seen, out = set(), []
    for w in words:
        key = (round(w.x0 / tol), round(w.y0 / tol), round(w.x1 / tol), round(w.y1 / tol), w.text)
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
    return out


def build_rows(words, tol_factor=0.6):
    if not words:
        return []
    hs = sorted(w.y1 - w.y0 for w in words)
    tol = max(2.0, hs[len(hs) // 2] * tol_factor)
    ordered = sorted(words, key=lambda x: (x.y0, x.x0))
    rows, cur = [], [ordered[0]]
    for w in ordered[1:]:
        if abs(w.y0 - cur[0].y0) <= tol:
            cur.append(w)
        else:
            rows.append(sorted(cur, key=lambda x: x.x0))
            cur = [w]
    rows.append(sorted(cur, key=lambda x: x.x0))
    return rows


def detect_columns(rows, width):
    """(column_count, gutters, note). A gutter is a band empty on most rows.

    One, two or three columns. Each row contributes the centres of its internal
    gaps; centres are clustered, and a cluster counts as a gutter only when at
    least 35% of the rows back it.

    Three columns need more than two clusters: the gutters must co-occur on most
    rows *and* the three bands must be comparable in width. Without that test a
    table page looks like a three-column page, and every cell becomes a
    paragraph — which reads worse than leaving the page alone.
    """
    if len(rows) < 8 or width <= 0:
        return 0, [], None
    gap_min = max(11.0, width * 0.022)
    per_row = []
    for row in rows:
        gaps = [((a.x1 + b.x0) / 2) for a, b in zip(row, row[1:]) if b.x0 - a.x1 >= gap_min]
        per_row.append([g for g in gaps if 0.12 * width < g < 0.88 * width])

    centres = sorted(g for gaps in per_row for g in gaps)
    if not centres:
        return 1, [], None
    clusters = []
    for c in centres:
        if clusters and c - clusters[-1][-1] <= width * 0.04:
            clusters[-1].append(c)
        else:
            clusters.append([c])

    need = max(3, len(rows) * 0.35)
    valid = []
    for cluster in clusters:
        centre = cluster[len(cluster) // 2]
        support = sum(1 for gaps in per_row
                      if any(abs(g - centre) <= width * 0.04 for g in gaps))
        if support >= need:
            valid.append((centre, support))
    if not valid:
        return 1, [], None

    valid.sort(key=lambda item: -item[1])
    if len(valid) >= 2:
        first, second = sorted(valid[:2])
        bands = [first[0], second[0] - first[0], width - second[0]]
        even = min(bands) >= width * 0.15
        enough = (first[1] >= len(rows) * 0.45) and (second[1] >= len(rows) * 0.45)
        if even and enough:
            return 3, [first[0], second[0]], None
        dominant = valid[0]
        if dominant[1] >= len(rows) * 0.55 and second[1] < len(rows) * 0.45:
            return 2, [dominant[0]], (
                f"second-gutter-rejected: {second[0]:.0f} at {second[1]}/{len(rows)} rows")
        return 1, [], (f"competing-gutters:{first[0]:.0f}/{second[0]:.0f} support "
                       f"{first[1]}/{second[1]} of {len(rows)} rows, bands "
                       f"{[round(b) for b in bands]}; treating the page as one column")

    return 2, [valid[0][0]], None


def split_row(row, gutters):
    """Split one visual row into per-column segments.

    Returns (segments, spanning). ``segments`` always has len(gutters)+1 slots,
    some possibly empty. A row is *spanning* when a word crosses a gutter, or
    when the gap at a gutter is too small to be a column break.
    """
    if not gutters:
        return [row], False
    for g in gutters:
        if any(w.x0 < g < w.x1 for w in row):
            return None, True
    segments = [[] for _ in range(len(gutters) + 1)]
    for w in row:
        index = 0
        while index < len(gutters) and w.x0 >= gutters[index]:
            index += 1
        segments[index].append(w)
    for index, g in enumerate(gutters):
        left, right = segments[index], segments[index + 1]
        if left and right:
            gap = min(w.x0 for w in right) - max(w.x1 for w in left)
            if gap <= 8.0:
                return None, True
    return segments, False


CONTINUATION_WORDS = {
    "for", "of", "in", "on", "with", "by", "to", "and", "or", "but", "which", "that", "as",
    "from", "at", "into", "over", "under", "while", "where", "when", "whose", "this", "these",
    "those", "it", "its", "their", "we", "our", "the", "a", "an", "is", "are", "was", "were",
}
ABBREV_END = re.compile(r"\b(?:e\.g|i\.e|et al|Fig|Figs|Eq|Eqs|No|vs|cf|resp)\$?\.$", re.I)
LIST_START = re.compile(r"^(?:[•\-–—*]|\(?[0-9]{1,2}[.)]|[a-z][.)])\s")
CAPTION_START = re.compile(r"^(?:Fig\.|Figure|Table|Tab\.|图|表)\s*\d", re.I)
MAX_UNIT_CHARS = 1400
OVERSIZE_CHARS = 2000


def ends_sentence(text):
    """A real sentence end, not an abbreviation dot."""
    t = text.rstrip()
    if not t or not t.endswith((".", "!", "?", "。", "！", "？")):
        return False
    return not ABBREV_END.search(t)


def rows_to_paragraphs(rows, left=None, right=None, gap_factor=1.8):
    """Group rows into paragraphs using spacing, indent, ragged ends and markers.

    A justified line that happens to fill the column is NOT a paragraph break;
    that was the mistake that glued many paragraphs into one 2,105-char unit.
    """
    if not rows:
        return []
    heights = sorted((max(w.y1 for w in r) - min(w.y0 for w in r)) for r in rows)
    h = heights[len(heights) // 2] or 10.0
    gaps = sorted(max(0.0, min(w.y0 for w in rows[i]) - max(w.y1 for w in rows[i - 1]))
                  for i in range(1, len(rows)))
    med_gap = gaps[len(gaps) // 2] if gaps else 0.0
    col_left = left if left is not None else min(min(w.x0 for w in r) for r in rows)
    col_right = right if right is not None else max(max(w.x1 for w in r) for r in rows)
    limit = min(max(med_gap * gap_factor, h * 0.9), h * 2.5)

    paras, cur = [], [rows[0]]
    for prev, row in zip(rows, rows[1:]):
        gap = min(w.y0 for w in row) - max(w.y1 for w in prev)
        prev_text = join_row(prev).rstrip()
        row_text = join_row(row).lstrip()
        indent = min(w.x0 for w in row) - col_left
        ragged = max(w.x1 for w in prev) < col_right - h * 1.5

        first_word = (row_text.split() or [""])[0].strip(",;:.").lower()
        continuation = (not ends_sentence(prev_text)) and (
            row_text[:1].islower() or first_word in CONTINUATION_WORDS)
        if continuation and not (LIST_START.match(row_text) or CAPTION_START.match(row_text)
                                 or looks_like_heading(row_text)):
            new = False
            if gap > limit:
                cur_gap_override = True
        new = False
        prev_at_margin = abs(min(w.x0 for w in prev) - col_left) < h * 0.5
        this_indented = min(w.x0 for w in row) - col_left > h * 1.2
        if gap > limit:
            new = True
        elif LIST_START.match(row_text) or CAPTION_START.match(row_text):
            new = True
        elif prev_at_margin and this_indented and not prev_text.endswith("-"):
            # standard first-line indent: the previous line ended at the margin and
            # this one starts indented; hanging-indent lists go the other way round
            new = True
        elif len(cur) == 1 and looks_like_heading(join_row(cur[0])):
            # a heading must not swallow the paragraph that follows it
            new = True
        elif ends_sentence(prev_text) and row_text[:1].isupper() and ragged:
            new = True

        if new:
            paras.append(cur)
            cur = [row]
        else:
            cur.append(row)
    paras.append(cur)
    return [p for p in (split_oversized(x) for x in paras)]


def split_oversized(para):
    """Cut a paragraph that is really several paragraphs at sentence boundaries."""
    text = join_rows(para)
    if len(text) <= MAX_UNIT_CHARS:
        return para
    out, cur, size = [], [], 0
    for row in para:
        line = join_row(row)
        cur.append(row)
        size += len(line) + 1
        if size >= MAX_UNIT_CHARS and ends_sentence(line):
            out.append(cur)
            cur, size = [], 0
    if cur:
        if out and len(join_rows(cur)) < 200:
            out[-1].extend(cur)
        else:
            out.append(cur)
    return out


def join_row(row):
    out = ""
    for w in row:
        if not out:
            out = w.text
        elif CJK.search(out[-1]) and CJK.search(w.text[0]):
            out += w.text
        else:
            out += " " + w.text
    return out


def join_rows(rows):
    """Join rows into one paragraph, repairing end-of-line hyphenation."""
    text = ""
    for row in rows:
        line = join_row(row)
        if not line:
            continue
        if not text:
            text = line
        elif text.endswith("-") and line[:1].islower():
            text = text[:-1] + line
        elif CJK.search(text[-1]) and CJK.search(line[0]):
            text += line
        else:
            text += " " + line
    return text


def page_layout(words, width, height):
    """Return (paragraphs in reading order, layout info)."""
    rows = build_rows(words)
    ncols, gutters, column_note = detect_columns(rows, width)
    info = {"columns": ncols, "gutter": gutters[0] if len(gutters) == 1 else None,
            "gutters": gutters, "width": width, "height": height, "issues": []}
    if column_note:
        info["issues"].append(column_note)

    # No fixed margin band. A page with a small top margin puts real body text
    # inside any fixed band, and dropping it loses the first lines of the page.
    # Running headers and page numbers are removed later, by content.
    body = rows

    if ncols >= 2 and gutters:
        columns = [[] for _ in range(ncols)]
        span_rows = []
        for row in body:
            segments, spanning = split_row(row, gutters)
            if spanning:
                span_rows.append(row)
                continue
            for index, segment in enumerate(segments):
                if segment:
                    columns[index].append(segment)

        column_paras = []
        for rows_of_column in columns:
            if not rows_of_column:
                column_paras.append([])
                continue
            left = min(min(w.x0 for w in r) for r in rows_of_column)
            right = max(max(w.x1 for w in r) for r in rows_of_column)
            column_paras.append(rows_to_paragraphs(rows_of_column, left, right))

        # a paragraph can run off the bottom of one column into the top of the next
        for index in range(len(column_paras) - 1):
            if not column_paras[index] or not column_paras[index + 1]:
                continue
            a = join_rows(column_paras[index][-1]).rstrip()
            b = join_rows(column_paras[index + 1][0]).lstrip()
            first_word = (b.split() or [""])[0].strip(",;:.").lower()
            if (a and b and not ends_sentence(a)
                    and (b[:1].islower() or first_word in CONTINUATION_WORDS)
                    and not (CAPTION_START.match(b) or looks_like_heading(b))):
                column_paras[index][-1] = column_paras[index][-1] + column_paras[index + 1][0]
                column_paras[index + 1] = column_paras[index + 1][1:]
                info["issues"].append("column-continuation-merged")

        span_paras = rows_to_paragraphs(span_rows) if span_rows else []
        spans = [(min(w.y0 for r in p for w in r), p) for p in span_paras]
        out = []
        if spans:
            bounds = [-1e9] + [y for y, _ in spans] + [1e9]
            for i in range(len(bounds) - 1):
                lo, hi = bounds[i], bounds[i + 1]
                for paras in column_paras:
                    out += [p for p in paras if lo <= min(w.y0 for r in p for w in r) < hi]
                if i < len(spans):
                    out.append(spans[i][1])
        else:
            for paras in column_paras:
                out += paras
        info["issues"].append(f"{ncols}-column:read-left-then-right")
        return out, info

    if ncols == 0:
        info["issues"].append("columns-undetermined")
    if body:
        bb = (min(min(w.x0 for w in r) for r in body), max(max(w.x1 for w in r) for r in body))
        return rows_to_paragraphs(body, *bb), info
    return [], info


def looks_like_heading(text):
    t = text.strip()
    return bool(HEADING.match(t)) and len(t) <= 90


PAGE_NUMBER = re.compile(r"^(?:page\s*)?[0-9]{1,3}$", re.I)


def strip_running_headers(pages):
    """Remove the repeating top block of pages 2..n, at row level.

    A running header is often two lines. Both are removed, and the removal
    happens before paragraph building: a header sits close to the first body
    line, and once the two are merged into one paragraph the header can no
    longer be removed without cutting the paragraph.
    """
    def top_block(entry, limit=2):
        """The first one or two rows of the page, whatever their exact y.

        A y threshold misses the second line of a two-line header; matching the
        block against other pages is what makes the removal safe.
        """
        if not entry["words"] or not entry["height"]:
            return [], ""
        rows = [r for r in build_rows(entry["words"])
                if min(w.y0 for w in r) < entry["height"] * 0.15]
        block = rows[:limit]
        text = " ".join(w.text for r in block for w in r)
        return block, text

    def key(text):
        return " ".join(text.split()).lower()[:50]

    keys = {}
    for entry in pages:
        if entry["page"] < 2:
            continue
        _block, text = top_block(entry)
        if text:
            keys.setdefault(key(text), set()).add(entry["page"])

    removed = {}
    for entry in pages:
        if entry["page"] < 2:
            continue
        block, text = top_block(entry)
        if not block:
            continue
        if len(keys.get(key(text), ())) >= 2:
            drop = {id(w) for row in block for w in row}
            entry["words"] = [w for w in entry["words"] if id(w) not in drop]
            removed[entry["page"]] = sum(len(r) for r in block)
    return removed


def drop_running_matter(units):
    """Remove bare page numbers after unit construction."""
    out = []
    for u in units:
        flat = " ".join(u["source_text"].split()).lower()
        if PAGE_NUMBER.match(flat):
            continue
        out.append(u)
    return out


def can_merge(prev, nxt, prev_is_page_last=True, next_is_page_first=True):
    """Conservative rule for a paragraph that continues on the next page.

    Only the last body paragraph of one page may join the first body paragraph
    of the next. Anything already flagged as oversized, gapped, a caption or a
    heading is left alone.
    """
    a = (prev.get("source_text") or "").rstrip()
    b = (nxt.get("source_text") or "").lstrip()
    if not a or not b:
        return False
    if not (prev_is_page_last and next_is_page_first):
        return False
    if nxt.get("page_start") != prev.get("page_end", prev.get("page_start", 0)) + 1:
        return False
    for u in (prev, nxt):
        if (u.get("unit_type") or "body") != "body":
            return False
        if {"oversized_unit", "source_gap", "layout_ambiguous"} & set(u.get("issues") or []):
            return False
    if a.endswith(SENT_END):
        return False
    if not (b[0].islower() or b[0] in ",;):"):
        return False
    if looks_like_heading(b):
        return False
    return True


def merge_across_pages(units):
    last_of_page, first_of_page = {}, {}
    for u in units:
        if (u.get("unit_type") or "body") != "body":
            continue          # a footer is not the last paragraph of the page
        last_of_page[u["page_start"]] = u["unit_id"]
        first_of_page.setdefault(u["page_start"], u["unit_id"])
    out = []
    for u in units:
        if out and can_merge(out[-1], u,
                             prev_is_page_last=last_of_page.get(out[-1]["page_start"]) == out[-1]["unit_id"],
                             next_is_page_first=first_of_page.get(u["page_start"]) == u["unit_id"]):
            prev = out[-1]
            joiner = "" if (prev["source_text"] and CJK.search(prev["source_text"][-1])) else " "
            prev["source_text"] = prev["source_text"].rstrip() + joiner + u["source_text"].lstrip()
            prev["page_end"] = u["page_end"]
            prev["source_spans"].extend(u["source_spans"])
            prev["merge_reason"] = ("prev page ends mid-sentence, next page starts lowercase; "
                                    "both are the last/first body unit of their page")
            if "merged-across-pages" not in prev["issues"]:
                prev["issues"].append("merged-across-pages")
            continue
        out.append(u)
    return out


FRONT_MATTER = re.compile(
    r"(?:©|Copyright|ISBN|DOI|https?://doi|ACM Reference Format|Permission to make digital|"
    r"licensed under|All rights reserved|@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})", re.I)
FOOTNOTE = re.compile(r"^(?:[∗*†‡§]|Corresponding author)", re.I)
REFERENCE_HEAD = re.compile(r"^(?:References|REFERENCES|参考文献)\b")
GAP_HINT = re.compile(r"[.!?]\s+[a-z]{2,}")


KEYWORDS = re.compile(r"^(?:Keywords|KEYWORDS|Index Terms|关键词)\b")
CCS_LINE = re.compile(r"^(?:CCS Concepts|•[^\n]{0,80}→|·[^\n]{0,80}→)")
FORMULA = re.compile(r"^[^A-Za-z]{0,6}[A-Za-z]?\s*[=≈≤≥]|[\(（]\d{1,2}[\)）]\s*$")


def classify_unit(text, page, is_first=False):
    """body / title / heading / caption / formula / footnote / front_matter / reference."""
    s = text.strip()
    if CAPTION_START.match(s):
        return "caption"
    if KEYWORDS.match(s) or CCS_LINE.match(s):
        return "front_matter"
    if is_first and len(s) < 200 and not ends_sentence(s):
        return "title"
    if len(s) < 200 and "=" in s and len(s.split()) <= 30 and not ends_sentence(s):
        return "formula"
    if REFERENCE_HEAD.match(s):
        return "reference"
    if FOOTNOTE.match(s):
        return "footnote"
    if FRONT_MATTER.search(s) and len(s) < 600:
        return "front_matter"
    if looks_like_heading(s) and len(s) <= 90:
        return "heading"
    return "body"


def quality_flags(text, unit_type, backend):
    """Machine-readable reasons a unit must not be used as a clean sample."""
    flags = []
    if len(text) > OVERSIZE_CHARS:
        flags.append("oversized_unit")
    if (len(text) < 120 and unit_type == "body"
            and not ends_sentence(text) and not LIST_START.match(text.strip())):
        flags.append("sentence_fragment")
    if GAP_HINT.search(text):
        flags.append("source_gap")
    if unit_type != "body":
        flags.append("suspected_non_body")
    if backend != "bbox":
        flags.append("layout_ambiguous")
    return flags


def mine(text):
    return {
        "numbers": NUMBER.findall(text),
        "citations": CITATION.findall(text),
        "equations": EQUATION.findall(text),
        "float_refs": FLOATTAB.findall(text),
        "abbrevs": sorted(set(ABBREV.findall(text))),
    }


def term_candidates(text, limit=40):
    cands = re.findall(r"\b(?:[A-Za-z][a-z\-]+(?:\s+[A-Za-z][a-z\-]+){1,2})\b", text)
    counts = {}
    for c in cands:
        if c.lower().split()[0] in {"the", "a", "an", "of", "in", "on", "for", "with", "and", "to",
                                    "we", "this", "as", "by", "is", "are"}:
            continue
        counts[c] = counts.get(c, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [{"src": k, "tgt": "", "locked": False, "occurrences": v} for k, v in ranked]


def main():
    ap = argparse.ArgumentParser(description="Cut a PDF into translation units (column-aware)")
    ap.add_argument("pdf")
    ap.add_argument("--out", required=True)
    ap.add_argument("--glossary")
    ap.add_argument("--pages-dir")
    ap.add_argument("--max-pages", type=int, default=0)
    ap.add_argument("--first-page", type=int, default=1)
    args = ap.parse_args()

    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"ERROR: not a file: {pdf}", file=sys.stderr)
        return 2
    if not have("pdfinfo"):
        print("ERROR: pdfinfo missing", file=sys.stderr)
        return 1

    info = run(["pdfinfo", str(pdf)]).decode("utf-8", "ignore")
    m = re.search(r"Pages:[ ]+([0-9]+)", info)
    pages = int(m.group(1)) if m else 0
    if pages <= 0:
        print("ERROR: cannot determine page count", file=sys.stderr)
        return 1
    last = pages if not args.max_pages else min(pages, args.first_page + args.max_pages - 1)

    pages_data = []
    for page in range(args.first_page, last + 1):
        words, width, height, backend = read_page(str(pdf), page)
        pages_data.append({"page": page, "words": words, "width": width,
                           "height": height, "backend": backend})
        if args.pages_dir:
            pdir = Path(args.pages_dir)
            pdir.mkdir(parents=True, exist_ok=True)
            (pdir / f"p{page:02d}.txt").write_text(
                run(["pdftotext", "-f", str(page), "-l", str(page), str(pdf), "-"]).decode("utf-8", "ignore"),
                encoding="utf-8")

    removed_headers = strip_running_headers(pages_data)

    units, order, layouts, all_text = [], 0, [], []
    backends = set()
    for entry in pages_data:
        page, words = entry["page"], entry["words"]
        width, height, backend = entry["width"], entry["height"], entry["backend"]
        backends.add(backend)
        if not words:
            layouts.append({"page": page, "columns": 0, "issues": ["empty-page"]})
            continue
        paras, lay = page_layout(words, width, height)
        lay["page"] = page
        lay["blocks"] = len(paras)
        lay["backend"] = backend
        if removed_headers.get(page):
            lay["issues"].append(f"running-header-removed:{removed_headers[page]}")
        layouts.append(lay)
        for i, para in enumerate(paras, 1):
            text = join_rows(para).strip()
            if not text:
                continue
            short = len(text) < 20
            order += 1
            found = mine(text)
            utype = classify_unit(text, page, is_first=(order == 1))
            flags = quality_flags(text, utype, backend)
            units.append({
                "unit_id": f"U-{order:04d}",
                "unit_type": utype,
                "page_start": page,
                "page_end": page,
                "block": f"p{page}-b{i}",
                "source_spans": [{"page": page, "block": f"p{page}-b{i}"}],
                "source_text": text,
                "target_text": "",
                "terms": [],
                "numbers": found["numbers"],
                "citations": found["citations"],
                "equations": found["equations"],
                "float_refs": found["float_refs"],
                "abbrevs": found["abbrevs"],
                "confidence": "high" if backend == "bbox" and not flags else "medium",
                "issues": flags + (["short_unit"] if short else []),
                "review_status": "pending",
            })
            all_text.append(text)

    if not units:
        print("ERROR: no translatable text found", file=sys.stderr)
        return 1

    units = drop_running_matter(units)
    for index, u in enumerate(units, 1):
        u["unit_id"] = f"U-{index:04d}"
    merged = merge_across_pages(units)
    has_geometry = "plain" not in backends
    payload = {
        "source_file": pdf.name,
        "pages": last - args.first_page + 1,
        "page_range": [args.first_page, last],
        "units_total": len(merged),
        "geometry_backend": "pdftotext-bbox" if has_geometry else "plain-text",
        "layout_detection": "heuristic",
        "layout_status": "needs_review",
        "layouts": layouts,
        "units": merged,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.glossary:
        Path(args.glossary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.glossary).write_text(
            json.dumps({"source_file": pdf.name, "terms": term_candidates("\n".join(all_text))},
                       ensure_ascii=False, indent=2), encoding="utf-8")

    two = sum(1 for l in layouts if l.get("columns") == 2)
    merged_n = sum(1 for u in merged if "merged-across-pages" in u["issues"])
    by_type = {}
    for u in merged:
        by_type[u.get("unit_type", "body")] = by_type.get(u.get("unit_type", "body"), 0) + 1
    print(f"OK: {pdf.name} | pages={last - args.first_page + 1} | units={len(merged)} | "
          f"2-col pages={two} | merged={merged_n} | backend={payload['geometry_backend']} | "
          f"types={by_type}")
    if not has_geometry:
        print("WARN: no geometry backend; columns were NOT ordered", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
