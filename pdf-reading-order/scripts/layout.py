#!/usr/bin/env python3
"""Shared layout primitives: word extraction, column detection, line/block clustering.

Used by both `probe_pdf.py` (triage) and `extract_blocks.py` (parser) so the two
never drift into two different answers for the same page.

Backends, in preference order:
  bbox        pdftotext -bbox        word boxes, one flat list
  bbox_layout pdftotext -bbox-layout word boxes inside flow/block/line
  plain       pdftotext              no geometry; columns cannot be verified

Nothing here writes bytecode and nothing assumes a path outside PATH.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
NS = {"x": "http://www.w3.org/1999/xhtml"}


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    index: int = -1


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)
    y0: float = 0.0
    y1: float = 0.0
    x0: float = 0.0
    x1: float = 0.0

    def finish(self) -> "Line":
        self.x0 = min(w.x0 for w in self.words)
        self.x1 = max(w.x1 for w in self.words)
        self.y0 = min(w.y0 for w in self.words)
        self.y1 = max(w.y1 for w in self.words)
        return self

    @property
    def text(self) -> str:
        return join_words([w.text for w in self.words])

    @property
    def height(self) -> float:
        """Median word height: robust against superscripts stretching the bbox."""
        hs = sorted(w.y1 - w.y0 for w in self.words) or [0.0]
        return hs[len(hs) // 2]


@dataclass
class Block:
    lines: list[Line] = field(default_factory=list)
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0

    def finish(self) -> "Block":
        self.x0 = min(l.x0 for l in self.lines)
        self.x1 = max(l.x1 for l in self.lines)
        self.y0 = min(l.y0 for l in self.lines)
        self.y1 = max(l.y1 for l in self.lines)
        return self

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines)

    @property
    def words_per_line(self) -> float:
        return sum(len(l.words) for l in self.lines) / max(1, len(self.lines))


def join_words(parts: list[str]) -> str:
    """Join word fragments. No space between CJK characters (Chinese has none)."""
    out = ""
    for part in parts:
        if not part:
            continue
        if not out:
            out = part
            continue
        if CJK.search(out[-1]) and CJK.search(part[0]):
            out += part
        else:
            out += " " + part
    return out


def have(name: str) -> bool:
    return shutil.which(name) is not None


def run(cmd: list[str], timeout: int = 120) -> bytes:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def pick_backend() -> str:
    """Choose the richest available backend without assuming it exists."""
    return "bbox" if have("pdftotext") else "plain"


def backend_works(pdf: str, backend: str) -> bool:
    if backend == "plain":
        return have("pdftotext")
    if backend == "bbox":
        out = run(["pdftotext", "-bbox", "-f", "1", "-l", "1", str(pdf), "-"])
    else:
        out = run(["pdftotext", "-bbox-layout", "-f", "1", "-l", "1", str(pdf), "-"])
    return b"<word" in out


def read_page(pdf: str, page: int, backend: str) -> tuple[list[Word], float, float, str]:
    """Return (words, page_width, page_height, backend_actually_used)."""
    if backend in ("bbox", "bbox_layout"):
        flag = "-bbox" if backend == "bbox" else "-bbox-layout"
        out = run(["pdftotext", flag, "-f", str(page), "-l", str(page), str(pdf), "-"])
        if b"<word" in out:
            words, w, h = parse_xhtml(out)
            if words:
                return words, w, h, backend
    # fallback: plain text, synthesize geometry so downstream code still works
    txt = run(["pdftotext", "-f", str(page), "-l", str(page), str(pdf), "-"]).decode("utf-8", "ignore")
    words = []
    y = 0.0
    for line in txt.splitlines():
        if not line.strip():
            y += 12
            continue
        words.append(Word(0.0, y, 600.0, y + 10, line.strip(), len(words)))
        y += 12
    return words, 600.0, max(y, 1.0), "plain"


def parse_xhtml(raw: bytes) -> tuple[list[Word], float, float]:
    try:
        root = ET.fromstring(raw.decode("utf-8", "ignore"))
    except ET.ParseError:
        return [], 0.0, 0.0
    page_el = root.find(".//x:page", NS)
    width = float(page_el.get("width", "0") or 0) if page_el is not None else 0.0
    height = float(page_el.get("height", "0") or 0) if page_el is not None else 0.0
    words = []
    for w in root.findall(".//x:word", NS):
        text = (w.text or "").strip()
        if not text:
            continue
        try:
            words.append(Word(float(w.get("xMin")), float(w.get("yMin")),
                              float(w.get("xMax")), float(w.get("yMax")), text))
        except (TypeError, ValueError):
            continue
    for i, w in enumerate(words):
        w.index = i
    return words, width, height


def detect_columns(words: list[Word], width: float) -> tuple[int, float | None]:
    """Return (column_count, gutter_x). 0 means "cannot tell".

    The signal is the gutter itself: on a two-column page most visual lines
    contain exactly one wide internal gap with text on both sides. Justified
    single-column text (Latin or CJK) has no such gap. Counting words per x-bin
    over-triggers on Chinese pages, and counting rows fails because a row that
    contains both columns spans the full width.
    """
    if not words or width <= 0 or len(words) < 40:
        return 0, None

    heights = sorted(w.y1 - w.y0 for w in words)
    tol = max(2.0, heights[len(heights) // 2] * 0.6)
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda x: (x.y0, x.x0)):
        if rows and abs(w.y0 - rows[-1][0].y0) <= tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    if len(rows) < 8:
        return 0, None

    gap_min = max(14.0, width * 0.03)
    centres: list[float] = []
    for row in rows:
        row.sort(key=lambda x: x.x0)
        gaps = []
        for a, b in zip(row, row[1:]):
            if b.x0 - a.x1 >= gap_min:
                gaps.append(((a.x1 + b.x0) / 2, a, b))
        if len(gaps) != 1:
            continue
        centre, a, b = gaps[0]
        left_words = sum(1 for w in row if w.x1 <= a.x1 + 1)
        right_words = sum(1 for w in row if w.x0 >= b.x0 - 1)
        if left_words >= 3 and right_words >= 3 and 0.2 * width < centre < 0.8 * width:
            centres.append(centre)

    if len(centres) < len(rows) * 0.35:
        return 1, None
    centres.sort()
    median = centres[len(centres) // 2]
    # Drop outliers (captions with their own wide gaps) and require the rest to
    # agree on one gutter position.
    near = [c for c in centres if abs(c - median) <= width * 0.06]
    if len(near) < len(rows) * 0.35:
        return 1, None
    return 2, near[len(near) // 2]


def build_lines(words: list[Word]) -> list[Line]:
    """Group words into visual lines by baseline. No horizontal cutting here.

    Splitting at arbitrary gaps breaks prose that contains inline maths. The
    only place a line is legitimately cut is the column gutter, which
    `split_at_gutter` handles once the gutter is known.
    """
    if not words:
        return []
    heights = sorted(w.y1 - w.y0 for w in words)
    tol = max(2.0, heights[len(heights) // 2] * 0.6)
    ordered = sorted(words, key=lambda w: (w.y0, w.x0))
    rows: list[list[Word]] = []
    current: list[Word] = [ordered[0]]
    for w in ordered[1:]:
        if abs(w.y0 - current[0].y0) <= tol:
            current.append(w)
        else:
            rows.append(current)
            current = [w]
    rows.append(current)
    return [Line(sorted(r, key=lambda x: x.x0)).finish() for r in rows]


def split_at_gutter(line: Line, gutter: float) -> tuple[Line | None, Line | None, Line | None]:
    """Cut one visual line into (left, right, spanning).

    A line only counts as spanning when the words actually bridge the gutter
    (gap smaller than a word space). Side-by-side boxes leave a real gap and
    are split into two independent lines.
    """
    left = [w for w in line.words if w.x1 <= gutter]
    right = [w for w in line.words if w.x0 >= gutter]
    crossing = [w for w in line.words if w.x0 < gutter < w.x1]
    if crossing:
        return None, None, line
    if left and right:
        gap = min(w.x0 for w in right) - max(w.x1 for w in left)
        if gap <= 8.0:
            return None, None, line
        return Line(left).finish(), Line(right).finish(), None
    if left:
        return line, None, None
    return None, line, None


def build_blocks(lines: list[Line]) -> list[Block]:
    """Group lines into paragraphs.

    Splitting uses four signals, because no single one is reliable across
    publishers: vertical gap larger than the page's own line rhythm, a change
    in line height (title vs body), a first-line indent, and a short line that
    ends a sentence followed by a capitalised start.
    """
    if not lines:
        return []
    lines = sorted(lines, key=lambda l: (l.y0, l.x0))
    heights = sorted(l.height for l in lines)
    median_h = heights[len(heights) // 2] or 10.0
    positive = sorted(max(0.0, lines[i].y0 - lines[i - 1].y1)
                      for i in range(1, len(lines))
                      if lines[i].y0 - lines[i - 1].y1 > 0.5)
    median_gap = positive[len(positive) // 2] if positive else median_h * 0.2
    # With few lines the median gap can be the page height; cap it so a
    # header and a footer never merge into one block.
    gap_limit = min(max(median_gap * 1.6, median_h * 0.55), median_h * 2.5)

    blocks: list[Block] = []
    current = [lines[0]]
    for line in lines[1:]:
        prev = current[-1]
        gap = line.y0 - prev.y1
        overlap = min(prev.x1, line.x1) - max(prev.x0, line.x0)
        narrow = min(prev.x1 - prev.x0, line.x1 - line.x0) or 1.0

        new = False
        block_x = sorted(l.x0 for l in current)[len(current) // 2]
        if overlap <= narrow * 0.25:
            new = True
        elif abs(line.x0 - block_x) > median_h * 2.0:
            # A different text box starts here (sidebar, caption, second column).
            new = True
        elif gap > gap_limit:
            new = True
        elif abs(line.height - prev.height) > median_h * 1.2:
            new = True
        elif (line.x0 - min(l.x0 for l in current) > median_h * 1.6
              and (line.text[:1].isupper() or CJK.search(line.text[:1] or ' '))
              and not prev.text.rstrip().endswith('-')):
            new = True
        elif (prev.text.rstrip().endswith((".", "!", "?", "。", "！", "？"))
              and prev.x1 < max(l.x1 for l in current) - median_h * 2.0
              and (line.text[:1].isupper() or line.text[:1] in "（([【")):
            new = True

        if new:
            blocks.append(Block(current).finish())
            current = [line]
        else:
            current.append(line)
    blocks.append(Block(current).finish())
    return split_heading_first_line(join_hyphenated(blocks))


def split_heading_first_line(blocks: list[Block]) -> list[Block]:
    """A numbered heading must not carry body text into the same block."""
    out: list[Block] = []
    for b in blocks:
        if len(b.lines) >= 2:
            first = b.lines[0].text.strip()
            m = HEADING_NUM.match(first)
            if m and len(first) <= 90 and not first.endswith("."):
                out.append(Block([b.lines[0]]).finish())
                rest = Block(b.lines[1:]).finish()
                if rest.text.strip():
                    out.append(rest)
                continue
        out.append(b)
    return out


def join_hyphenated(blocks: list[Block]) -> list[Block]:
    """Re-attach a block that starts mid-word after a trailing hyphen."""
    merged: list[Block] = []
    for b in blocks:
        if merged and merged[-1].text.rstrip().endswith("-") and b.text[:1].islower():
            prev = merged[-1]
            prev.lines.extend(b.lines)
            merged[-1] = prev.finish()
        else:
            merged.append(b)
    return merged


def split_by_column(blocks: list[Block], gutter: float | None) -> tuple[list, list, list]:
    """Split blocks into (left, right, spanning)."""
    if gutter is None:
        return [], [], list(blocks)
    left, right, span = [], [], []
    for b in blocks:
        if b.x0 < gutter - 6 and b.x1 > gutter + 6:
            span.append(b)
        elif (b.x0 + b.x1) / 2 < gutter:
            left.append(b)
        else:
            right.append(b)
    return left, right, span


def order_two_column(left: list[Block], right: list[Block], span: list[Block]) -> list[Block]:
    """Read each vertical band left-to-right; spanning blocks end their band."""
    span = sorted(span, key=lambda b: b.y0)
    if not span:
        return sorted(left, key=lambda b: b.y0) + sorted(right, key=lambda b: b.y0)

    ordered: list[Block] = []
    bands = []
    prev_y = -1e9
    for s in span:
        bands.append((prev_y, s.y0))
        prev_y = s.y1
    bands.append((prev_y, 1e9))

    for (y0, y1), s in zip(bands, span + [None]):
        lo = [b for b in left if y0 <= (b.y0 + b.y1) / 2 < y1]
        ro = [b for b in right if y0 <= (b.y0 + b.y1) / 2 < y1]
        ordered += sorted(lo, key=lambda b: b.y0)
        ordered += sorted(ro, key=lambda b: b.y0)
        if s is not None:
            ordered.append(s)
    return ordered


HEADING_NUM = re.compile(r"^([0-9]+(?:\.[0-9]+)*)\.?[ \t]+(\S.{0,80})$")
CAPTION_TABLE = re.compile(r"^(Table|TABLE|表)[ \t]*([0-9]+[A-Za-z]?)[ \t]*[:：.]")
CAPTION_FIGURE = re.compile(r"^(Figure|FIGURE|Fig\.?|图)[ \t]*([0-9]+[A-Za-z]?)[ \t]*[:：.]")


def classify(block: Block) -> tuple[str, dict]:
    """Return (type, extra) for a text block. Never guesses silently."""
    text = block.text.strip()
    first = text.split("\n", 1)[0].strip()
    extra: dict = {}
    if CAPTION_TABLE.match(first):
        extra["number"] = CAPTION_TABLE.match(first).group(0)[:40]
        return "table_caption", extra
    if CAPTION_FIGURE.match(first):
        extra["number"] = CAPTION_FIGURE.match(first).group(0)[:40]
        return "figure_caption", extra
    m = HEADING_NUM.match(first)
    if (m and len(first) <= 90 and not first.rstrip().endswith(".")
            and m.group(2)[:1].isalpha() and len(m.group(1).split(".")) <= 4):
        extra["number"] = m.group(1)
        extra["level"] = m.group(1).count(".") + 1
        return "heading", extra
    if is_figure_text(block):
        return "figure_text", {}
    return "paragraph", {}


def is_figure_text(block: Block) -> bool:
    """Discrete graphics labels: axis ticks, legends, scattered numeric tokens.

    Three independent signals, because no single one is safe:
      * numeric/short-token density
      * horizontal scatter of line starts (labels are placed, not flowed)
      * almost no sentence punctuation (prose always has some)
    A prose block must fail all three before it is reclassified.
    """
    if len(block.lines) < 3:
        return False
    tokens = block.text.split()
    if len(tokens) < 4:
        return False

    numeric = sum(1 for t in tokens if re.fullmatch(r"[0-9.,%+\-–—↑↓]+", t))
    tiny = sum(1 for t in tokens if len(t) <= 2)
    dense = (numeric + tiny) / len(tokens) > 0.35

    starts = [l.x0 for l in block.lines]
    mean = sum(starts) / len(starts)
    spread = (sum((x - mean) ** 2 for x in starts) / len(starts)) ** 0.5
    heights = sorted(l.height for l in block.lines) or [10.0]
    scattered = spread > heights[len(heights) // 2] * 1.5

    periods = sum(l.text.rstrip().endswith((".", "!", "?", "。", "！", "？")) for l in block.lines)
    prose_punct = periods >= max(1, len(block.lines) * 0.34)

    if prose_punct:
        return False
    return dense or scattered


def normalize_text(text: str) -> tuple[str, list[str]]:
    """Only whitespace / soft hyphen / hyphenation fixes. Never rewrites words."""
    ops = []
    if "\u00ad" in text:
        text = text.replace("\u00ad", "")
        ops.append("soft-hyphen-removed")
    joined = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)
    if joined != text:
        ops.append("end-of-line-hyphen-joined")
        text = joined
    if re.search(r"[ \t]{2,}", text):
        text = re.sub(r"[ \t]{2,}", " ", text)
        ops.append("runs-of-spaces-collapsed")
    return text.strip(), ops
