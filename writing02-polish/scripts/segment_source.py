#!/usr/bin/env python3
"""Step 1: read the actual source, split it into addressable units.

Usage:
    python segment_source.py INPUT --out units.json [--glossary glossary.json]
                                   [--lang auto|en|zh]

INPUT may be .md/.markdown/.txt/.tex/.docx/.pdf. Nothing is assumed from file
names or case labels: the text is read from the file itself. If a format cannot
be read with the tools present, the script exits non-zero and says so - it never
emits an empty-but-successful units file.

DOCX: paragraphs and table rows are emitted in document order; each table row
becomes its own `table` block (`| a | b |`) so cell text stays traceable.
LaTeX: `\\begin{...}` .. `\\end{...}` blocks are kept whole by polishlib.segment.
PDF: pdftotext -> pypdf -> hard failure (exit 3). No silent empty result.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _para_text(p) -> str:
    return "".join(t.text or "" for t in p.iter(NS + "t")).strip()


def _walk(el):
    """Yield ('p'|'tbl', element) in document order, descending into sdt wrappers."""
    for child in el:
        if child.tag == NS + "p":
            yield ("p", child)
        elif child.tag == NS + "tbl":
            yield ("tbl", child)
        elif child.tag in (NS + "sdt", NS + "sdtContent", NS + "customXml"):
            yield from _walk(child)


def read_docx(path: str) -> tuple[str, dict]:
    """Paragraphs + table rows in document order, with extraction stats."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "word/document.xml" not in names:
            raise RuntimeError("DOCX has no word/document.xml (not a Word file?)")
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find(NS + "body")
    if body is None:
        raise RuntimeError("DOCX body missing")

    blocks: list[str] = []
    stats = {"paragraphs": 0, "headings": 0, "tables": 0, "table_rows": 0,
             "empty_paragraphs": 0}

    for kind, el in _walk(body):
        if kind == "p":
            line = _para_text(el)
            style = el.find(f"{NS}pPr/{NS}pStyle")
            name = (style.get(NS + "val") if style is not None else "") or ""
            if not line:
                stats["empty_paragraphs"] += 1
                continue
            if name.lower().startswith("heading"):
                lvl = re.sub(r"\D", "", name) or "1"
                line = "#" * min(int(lvl), 6) + " " + line
                stats["headings"] += 1
            stats["paragraphs"] += 1
            blocks.append(line)
        else:
            stats["tables"] += 1
            for tr in el.findall(NS + "tr"):
                cells = []
                for tc in tr.findall(NS + "tc"):
                    txt = " ".join(_para_text(p) for p in tc.findall(NS + "p")).strip()
                    cells.append(txt)
                if not any(cells):
                    continue
                stats["table_rows"] += 1
                blocks.append("| " + " | ".join(cells) + " |")

    if not blocks:
        raise RuntimeError("DOCX parsed but produced no text blocks")
    return "\n\n".join(blocks), stats


def read_pdf(path: str) -> tuple[str, str]:
    """pdftotext (poppler) first, pypdf second. Raises when both fail."""
    exe = shutil.which("pdftotext")
    if exe:
        tmp = path + ".txt"
        r = subprocess.run([exe, "-layout", "-enc", "UTF-8", path, tmp],
                           capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(tmp):
            with open(tmp, "r", encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
            os.remove(tmp)
            if txt.strip():
                return txt, "pdftotext"
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(path)
        txt = "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
        if txt.strip():
            return txt, "pypdf"
        raise RuntimeError("pypdf returned no text (scanned PDF without text layer?)")
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "PDF text extraction failed: neither pdftotext nor pypdf produced text "
            f"({exc}). A scanned PDF needs OCR; report the case as blocked instead "
            "of inventing content."
        )


def load_source(path: str) -> tuple[str, str, str, dict]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        text, stats = read_docx(path)
        return text, "docx-xml", "utf-8", stats
    if ext == ".pdf":
        txt, backend = read_pdf(path)
        return txt, backend, "utf-8", {}
    txt, enc = P.read_text(path)
    return txt, "plain", enc, {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--out", required=True)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--lang", default="auto", choices=["auto", "en", "zh", "mixed"])
    ap.add_argument("--min-chars", type=int, default=1,
                    help="units shorter than this are kept but marked thin")
    args = ap.parse_args()

    if not os.path.exists(args.input):
        P.eprint(f"ERROR input not found: {args.input}")
        return 2
    try:
        text, backend, enc, read_stats = load_source(args.input)
    except Exception as exc:  # noqa: BLE001
        P.eprint(f"ERROR cannot read source: {exc}")
        return 3
    if not text.strip():
        P.eprint("ERROR source text is empty after extraction; refusing to continue.")
        return 4

    glossary = P.load_json(args.glossary, []) if args.glossary else []
    if isinstance(glossary, dict):
        glossary = glossary.get("entries", [])

    doc = P.segment(text, os.path.basename(args.input))
    if args.lang != "auto":
        doc["lang"] = args.lang
    doc["reader_backend"] = backend
    doc["encoding"] = enc
    doc["source_chars"] = len(text)
    doc["read_stats"] = read_stats

    warnings = []
    size = os.path.getsize(args.input)
    if backend in ("pdftotext", "pypdf") and len(text) < 200 and size > 20000:
        warnings.append(
            f"extracted only {len(text)} chars from a {size}-byte PDF: likely a "
            "scanned page or a broken text layer")
    if backend == "plain" and enc not in ("utf-8", "utf-8-sig"):
        warnings.append(f"source decoded as {enc}; verify accents and symbols")
    doc["extraction_warnings"] = warnings

    for u in doc["units"]:
        u["guards"] = P.extract_guards(u["text"], glossary)
        u["thin"] = len(u["text"].strip()) < args.min_chars
        u["sentence_count"] = len(u["sentences"])

    doc["stats"] = {
        "units": doc["unit_count"],
        "sentences": sum(u["sentence_count"] for u in doc["units"]),
        "numbers": sum(len(u["guards"]["numbers"]) for u in doc["units"]),
        "citations": sum(len(u["guards"]["citations"]) for u in doc["units"]),
        "xrefs": sum(len(u["guards"]["xrefs"]) for u in doc["units"]),
        "equations": sum(len(u["guards"]["equations"]) for u in doc["units"]),
        "terms_matched": sum(len(u["guards"]["terms"]) for u in doc["units"]),
        "blocks": {},
    }
    for u in doc["units"]:
        doc["stats"]["blocks"][u["block"]] = doc["stats"]["blocks"].get(u["block"], 0) + 1

    P.dump_json(args.out, doc)
    print(f"units={doc['unit_count']} sentences={doc['stats']['sentences']} "
          f"backend={backend} enc={enc} lang={doc['lang']} -> {args.out}")
    for w in warnings:
        P.eprint(f"WARN {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
