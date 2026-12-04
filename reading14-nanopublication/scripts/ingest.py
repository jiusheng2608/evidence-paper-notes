"""ingest.py -- read the real case input and produce page-anchored text.

Usage:
    python scripts/ingest.py --case /input/case.json --out /app/work

Reads case.json + task.md, discovers material files by walking the JSON (no
hard-coded filenames, no assumption from labels), extracts text per PDF page
so that every later evidence quote can carry a page number, and writes
<out>/pages.json.

Exit codes: 0 ok, 3 no material found, 4 no text layer (OCR needed).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from np_core import dump_json, load_json, sha256_hex  # noqa: E402

TEXT_EXT = (".txt", ".md", ".markdown", ".csv", ".json", ".xml", ".html", ".tex")
PATH_KEYS = (
    "path", "file", "filename", "filepath", "file_path", "location", "pdf",
    "source_path", "material_path", "input", "url_path",
)


def _walk_paths(node, acc):
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str) and k.lower() in PATH_KEYS:
                acc.append(v)
            else:
                _walk_paths(v, acc)
    elif isinstance(node, list):
        for v in node:
            _walk_paths(v, acc)
    elif isinstance(node, str):
        if re.search(r"\.(pdf|txt|md|markdown|json|xml|tex|csv)$", node, re.I):
            acc.append(node)


def discover_materials(case_path):
    case = load_json(case_path, {}) or {}
    raw = []
    _walk_paths(case, raw)
    base_dirs = [os.path.dirname(os.path.abspath(case_path)), "/input", "."]
    found, seen = [], set()
    for r in raw:
        if not isinstance(r, str) or "://" in r:
            continue
        cand = [r] if os.path.isabs(r) else [os.path.join(b, r) for b in base_dirs]
        for c in cand:
            if os.path.isfile(c):
                real = os.path.abspath(c)
                if real not in seen:
                    seen.add(real)
                    found.append(real)
                break
    return case, found


def _run_bytes(cmd, timeout):
    """Run a tool and return (rc, stdout bytes). Bytes on purpose: on Windows
    with a Chinese locale, pdfinfo/pdftotext can emit GBK, and text=True would
    raise UnicodeDecodeError inside the reader thread."""
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return proc.returncode, proc.stdout or b""


def _decode(data):
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def pdf_pages_pdftotext(path):
    exe = shutil.which("pdftotext")
    info = shutil.which("pdfinfo")
    if not exe or not info:
        return None
    try:
        rc, raw = _run_bytes([info, path], 60)
        meta = _decode(raw)
        m = re.search(r"^Pages:\s+(\d+)", meta, re.M)
        total = int(m.group(1)) if m else 0
    except Exception:
        return None
    if not total:
        return None
    pages = []
    for i in range(1, total + 1):
        try:
            rc, raw = _run_bytes(
                [exe, "-f", str(i), "-l", str(i), "-layout", "-enc", "UTF-8", path, "-"], 120)
            pages.append(_decode(raw) if rc == 0 else "")
        except Exception:
            pages.append("")
    return {"pages": pages, "method": "pdftotext -layout -f/-l (poppler)"}


def pdf_pages_pypdf(path):
    try:
        from pypdf import PdfReader  # optional
    except Exception:
        return None
    try:
        reader = PdfReader(path)
        pages = [(p.extract_text() or "") for p in reader.pages]
        return {"pages": pages, "method": "pypdf %s" % getattr(__import__("pypdf"), "__version__", "?")}
    except Exception:
        return None


def extract_pdf(path):
    for fn in (pdf_pages_pdftotext, pdf_pages_pypdf):
        got = fn(path)
        if got and got["pages"]:
            texts = got["pages"]
            # heuristic: a real text layer yields >40 non-space chars on most pages
            dense = sum(1 for t in texts if len(re.sub(r"\s", "", t)) > 40)
            text_layer = dense >= max(1, int(len(texts) * 0.5))
            return texts, got["method"], text_layer
    return [], "none", False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--out", default="/app/work")
    ap.add_argument("--allow-missing", action="store_true")
    args = ap.parse_args(argv)

    case, materials = discover_materials(args.case)
    task_md = ""
    for cand in (args.task, os.path.join(os.path.dirname(os.path.abspath(args.case)), "task.md")):
        if os.path.isfile(cand):
            task_md = open(cand, "r", encoding="utf-8", errors="replace").read()
            break

    docs = []
    for idx, path in enumerate(materials):
        ext = os.path.splitext(path)[1].lower()
        doc = {
            "doc_id": "doc-%02d" % (idx + 1),
            "file": os.path.basename(path),
            "file_ref": path,
            "sha256": sha256_hex(open(path, "rb").read()),
            "bytes": os.path.getsize(path),
            "kind": ext.lstrip("."),
        }
        if ext == ".pdf":
            texts, method, has_layer = extract_pdf(path)
            doc.update({
                "extraction_method": method,
                "text_layer": has_layer,
                "pages_total": len(texts),
                "pages": [
                    {"page": i + 1, "text": t, "chars": len(t), "chars_nonspace": len(re.sub(r"\s", "", t))}
                    for i, t in enumerate(texts)
                ],
            })
        elif ext in TEXT_EXT:
            body = open(path, "r", encoding="utf-8", errors="replace").read()
            doc.update({
                "extraction_method": "utf-8 read",
                "text_layer": True,
                "pages_total": 1,
                "pages": [{"page": 1, "text": body, "chars": len(body),
                           "chars_nonspace": len(re.sub(r"\s", "", body))}],
            })
        else:
            doc.update({"extraction_method": "unsupported", "text_layer": False,
                        "pages_total": 0, "pages": []})
        docs.append(doc)

    out = {
        "case_path": os.path.abspath(args.case),
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "task_md": task_md,
        "output_contract": case.get("output_contract") if isinstance(case, dict) else None,
        "documents": docs,
        "ingested_at_utc": _utc_now(),
    }
    dump_json(os.path.join(args.out, "pages.json"), out)

    no_material = not docs
    no_layer = bool(docs) and not any(d.get("text_layer") for d in docs)
    status = "ok"
    if no_material:
        status = "no_material"
    elif no_layer:
        status = "ocr_required"
    print(json.dumps({
        "status": status,
        "case_id": out["case_id"],
        "documents": [
            {"doc_id": d["doc_id"], "file": d["file"], "kind": d["kind"],
             "pages": d["pages_total"], "text_layer": d["text_layer"],
             "chars": sum(p["chars"] for p in d["pages"])}
            for d in docs
        ],
        "out": os.path.join(args.out, "pages.json"),
    }, ensure_ascii=False, indent=1))

    if no_material and not args.allow_missing:
        return 3
    if no_layer and not args.allow_missing:
        return 4
    return 0


def _utc_now():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    sys.exit(main())
