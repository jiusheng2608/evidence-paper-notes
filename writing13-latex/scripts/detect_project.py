#!/usr/bin/env python3
"""Scan a LaTeX project: identify main file, engine, bib tool, and missing resources.

Read-only. Prints one JSON object to stdout. Exit 0 on success, 2 on unusable input.

Usage:
    python3 detect_project.py <project_root> [--json-out path]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

DOCUMENTCLASS_RE = re.compile(r"\\documentclass(?:\[([^\]]*)\])?\s*\{([^}]+)\}")
INCLUDE_RE = re.compile(r"\\(?:input|include|subfile|import)\s*\{([^}]+)\}")
GRAPHIC_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\s*\{([^}]+)\}")
BIBLIO_RE = re.compile(r"\\bibliography\s*\{([^}]+)\}")
ADDBIB_RE = re.compile(r"\\addbibresource(?:\[[^\]]*\])?\s*\{([^}]+)\}")
PACKAGE_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\s*\{([^}]+)\}")

GRAPHIC_EXTS = ["", ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".PDF", ".PNG", ".JPG"]
CJK_CLASSES = {"ctexart", "ctexbook", "ctexrep", "ctexbeamer"}
CJK_PACKAGES = {"ctex", "xeCJK", "luatexja", "zhnumber"}
XETEX_ONLY = {"fontspec", "xeCJK", "unicode-math"}
PDFTEX_ONLY = {"inputenc", "fontenc"}


def read_text(path):
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return path.read_bytes().decode("utf-8", "replace")


def strip_comments(text):
    out = []
    for line in text.splitlines():
        idx = None
        for i, ch in enumerate(line):
            if ch == "%":
                backslashes = 0
                j = i - 1
                while j >= 0 and line[j] == "\\":
                    backslashes += 1
                    j -= 1
                if backslashes % 2 == 0:
                    idx = i
                    break
        out.append(line if idx is None else line[:idx])
    return "\n".join(out)


def resolve_asset(base_dirs, raw):
    raw = raw.strip().strip('"')
    for base in base_dirs:
        cand = base / raw
        for ext in GRAPHIC_EXTS:
            p = Path(str(cand) + ext)
            if p.is_file():
                return p
    return None


def scan(root):
    tex_files = sorted(p for p in root.rglob("*.tex") if ".git" not in p.parts)
    sources = {}
    included = set()
    for tex in tex_files:
        text = strip_comments(read_text(tex))
        sources[tex] = text
        for m in INCLUDE_RE.finditer(text):
            name = m.group(1).strip()
            for ext in ("", ".tex"):
                cand = (tex.parent / (name + ext)).resolve()
                if cand.is_file():
                    included.add(cand)
                    break

    mains = []
    for tex, text in sources.items():
        m = DOCUMENTCLASS_RE.search(text)
        if m and tex.resolve() not in included:
            mains.append((tex, m.group(2).strip(), (m.group(1) or "").strip()))

    if not mains:
        for tex, text in sources.items():
            m = DOCUMENTCLASS_RE.search(text)
            if m:
                mains.append((tex, m.group(2).strip(), (m.group(1) or "").strip()))

    result = {
        "root": str(root),
        "tex_file_count": len(tex_files),
        "main_candidates": [],
        "missing_inputs": [],
        "missing_graphics": [],
        "bibliographies": [],
        "bib_tool": "none",
        "engine_recommendation": None,
        "engine_reasons": [],
        "packages": [],
        "has_non_ascii": False,
    }

    packages = set()
    for tex, text in sources.items():
        for m in PACKAGE_RE.finditer(text):
            for name in m.group(2).split(","):
                name = name.strip()
                if name:
                    packages.add(name)
    result["packages"] = sorted(packages)

    for tex, text in sources.items():
        if any(ord(ch) > 127 for ch in text):
            result["has_non_ascii"] = True
        for m in INCLUDE_RE.finditer(text):
            name = m.group(1).strip()
            if not name:
                continue
            found = any((tex.parent / (name + ext)).is_file() for ext in ("", ".tex"))
            if not found:
                result["missing_inputs"].append(
                    {"file": str(tex), "target": name}
                )
        for m in GRAPHIC_RE.finditer(text):
            raw = m.group(1).strip()
            if raw.startswith("#") or "\\" in raw:
                continue
            base_dirs = [tex.parent, root]
            if not resolve_asset(base_dirs, raw):
                result["missing_graphics"].append({"file": str(tex), "target": raw})
        for m in BIBLIO_RE.finditer(text):
            for name in m.group(1).split(","):
                name = name.strip()
                if not name:
                    continue
                cand = tex.parent / (name if name.endswith(".bib") else name + ".bib")
                result["bibliographies"].append(
                    {"file": str(tex), "target": str(cand), "exists": cand.is_file()}
                )
                if cand.is_file():
                    result["bib_tool"] = "bibtex"
        for m in ADDBIB_RE.finditer(text):
            name = m.group(1).strip()
            cand = tex.parent / name
            result["bibliographies"].append(
                {"file": str(tex), "target": str(cand), "exists": cand.is_file()}
            )
            if cand.is_file():
                result["bib_tool"] = "biber"

    for tex, cls, opts in mains:
        text = sources[tex]
        reasons = []
        engine = None
        if cls in CJK_CLASSES:
            engine = "xelatex"
            reasons.append("documentclass %s requires a Unicode engine" % cls)
        hit = sorted(p for p in packages if p in CJK_PACKAGES)
        if hit:
            engine = "xelatex"
            reasons.append("CJK package(s): %s" % ", ".join(hit))
        hit = sorted(p for p in packages if p in XETEX_ONLY)
        if hit:
            engine = "xelatex"
            reasons.append("fontspec/unicode package(s): %s" % ", ".join(hit))
        if engine is None:
            pdf_only = sorted(p for p in packages if p in PDFTEX_ONLY)
            if pdf_only and not result["has_non_ascii"]:
                engine = "pdflatex"
                reasons.append("pdfTeX-era package(s): %s" % ", ".join(pdf_only))
        if engine is None:
            engine = "xelatex" if result["has_non_ascii"] else "pdflatex"
            reasons.append(
                "fallback: %s content"
                % ("non-ASCII" if result["has_non_ascii"] else "ASCII-only")
            )
        result["main_candidates"].append(
            {
                "file": str(tex),
                "documentclass": cls,
                "class_options": opts,
                "engine": engine,
                "reasons": reasons,
            }
        )

    if result["main_candidates"]:
        primary = result["main_candidates"][0]
        result["engine_recommendation"] = primary["engine"]
        result["engine_reasons"] = primary["reasons"]
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(json.dumps({"error": "not a directory: %s" % root}), file=sys.stderr)
        return 2

    data = scan(root)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    print(text)
    return 0 if data["main_candidates"] else 1


if __name__ == "__main__":
    sys.exit(main())
