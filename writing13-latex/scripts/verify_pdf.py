#!/usr/bin/env python3
"""Verify a produced PDF: page count, page size, text presence, placeholders, render.

This is the "交得可用" gate: a PDF that exists is not the same as a PDF that is
readable, non-empty, and free of unresolved references. Rendering is optional but
recommended when a human or a vision model must confirm layout.

Usage:
    python3 verify_pdf.py <file.pdf> [--render-pages 1,2] [--dpi 110]
                          [--outdir build/verify] [--json-out ...]
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PLACEHOLDER_PATTERNS = [
    (re.compile(r"\?\?"), "unresolved_reference_marker"),
    (re.compile(r"\[\?\]"), "unresolved_citation_marker"),
    (re.compile(r"TODO|TBD|FIXME|XXX"), "author_placeholder"),
    (re.compile(r"\bundefined\b", re.IGNORECASE), "undefined_word"),
]


def run(cmd, timeout=120):
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout)
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, "tool not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--render-pages", default="")
    ap.add_argument("--dpi", type=int, default=110)
    ap.add_argument("--outdir", default="")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(json.dumps({"error": "pdf not found: %s" % pdf}), file=sys.stderr)
        return 2

    outdir = Path(args.outdir) if args.outdir else pdf.parent / "verify"
    outdir.mkdir(parents=True, exist_ok=True)

    report = {
        "pdf": str(pdf),
        "bytes": pdf.stat().st_size,
        "pages": None,
        "page_size": None,
        "text_chars": None,
        "placeholders": [],
        "renders": [],
        "tools": {},
        "checks": {},
    }

    rc, out = run(["pdfinfo", str(pdf)])
    report["tools"]["pdfinfo"] = "ok" if rc == 0 else "rc=%d" % rc
    if rc == 0:
        for line in out.splitlines():
            if line.startswith("Pages:"):
                report["pages"] = int(line.split(":", 1)[1].strip())
            elif line.startswith("Page size:"):
                report["page_size"] = line.split(":", 1)[1].strip()

    rc, text = run(["pdftotext", "-layout", str(pdf), "-"])
    report["tools"]["pdftotext"] = "ok" if rc == 0 else "rc=%d" % rc
    if rc == 0:
        stripped = text.strip()
        report["text_chars"] = len(stripped)
        for pattern, kind in PLACEHOLDER_PATTERNS:
            hits = pattern.findall(stripped)
            if hits:
                report["placeholders"].append({"kind": kind, "count": len(hits)})
        (outdir / "extracted.txt").write_text(text, encoding="utf-8")

    pages_to_render = []
    if args.render_pages:
        for part in args.render_pages.split(","):
            part = part.strip()
            if part.isdigit():
                pages_to_render.append(int(part))
    for page in pages_to_render:
        prefix = outdir / ("page-%02d" % page)
        rc, out = run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(args.dpi),
                       "-png", "-singlefile", str(pdf), str(prefix)])
        png = Path(str(prefix) + ".png")
        report["renders"].append({
            "page": page,
            "returncode": rc,
            "png": str(png) if png.is_file() else None,
            "png_bytes": png.stat().st_size if png.is_file() else 0,
        })

    checks = {
        "pdf_exists": True,
        "non_empty": report["bytes"] > 1024,
        "has_pages": bool(report["pages"]),
        "has_text": (report["text_chars"] or 0) > 0,
        "no_placeholders": not report["placeholders"],
        "rendered_ok": all(r["returncode"] == 0 and r["png"] for r in report["renders"]) if report["renders"] else None,
    }
    report["checks"] = checks
    report["verdict"] = "ok" if all(v for k, v in checks.items() if v is not None) else "attention"

    out_json = Path(args.json_out) if args.json_out else (outdir / "verify.json")
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verdict": report["verdict"], "pages": report["pages"],
                      "text_chars": report["text_chars"],
                      "placeholders": report["placeholders"]}, ensure_ascii=False))
    return 0 if report["verdict"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
