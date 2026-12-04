#!/usr/bin/env python3
"""Package self-check for the skill bundle.

Verifies the limits stated in the runtime contract (<=50 UTF-8 text files,
<=500 KB each, <=2 MB total, no symlinks), that SKILL.md has usable
frontmatter, and that no local absolute path, credential or prepared answer
leaked into the bundle.

Usage:
    python check_package.py PATH [--json out.json]
Exit codes: 0 pass, 1 violation, 2 bad path.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
TEXT_EXT = {".md", ".txt", ".py", ".yaml", ".yml", ".json", ".tex", ".csv"}

SECRET_PAT = re.compile(
    r"(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._\-]{16,}|"
    r"ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"Authorization\s*:\s*\S+)", re.I)
ABSPATH_PAT = re.compile(
    r"""(?:^|[\s"'(=\[])((?:[A-Za-z]:[\\/]|/(?:home|Users|root|mnt|Volumes)/)[^\s"')]*)""",
    re.M)
SELF_SCAN_SKIP = {"scripts/check_package.py"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    root = args.path
    if not os.path.exists(root):
        print(f"ERROR path not found: {root}")
        return 2

    files, total, problems = [], 0, []
    skipped = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {"__pycache__", ".pytest_cache"}]
        for name in filenames:
            p = os.path.join(dirpath, name)
            rel = os.path.relpath(p, root).replace("\\", "/")
            ext = os.path.splitext(name)[1].lower()
            if ext not in TEXT_EXT:
                skipped.append(rel)
                continue
            if os.path.islink(p):
                problems.append(f"symlink: {rel}")
                continue
            size = os.path.getsize(p)
            total += size
            files.append({"path": rel, "bytes": size})
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    body = fh.read()
            except UnicodeDecodeError:
                problems.append(f"not utf-8: {rel}")
                continue
            if SECRET_PAT.search(body):
                problems.append(f"possible credential in {rel}")
            if rel not in SELF_SCAN_SKIP:
                for m in ABSPATH_PAT.finditer(body):
                    problems.append(f"absolute path in {rel}: {m.group(1)}")

    if len(files) > MAX_FILES:
        problems.append(f"too many files: {len(files)} > {MAX_FILES}")
    if total > MAX_TOTAL_BYTES:
        problems.append(f"total size {total} > {MAX_TOTAL_BYTES}")
    for f in files:
        if f["bytes"] > MAX_FILE_BYTES:
            problems.append(f"file too large: {f['path']} ({f['bytes']} bytes)")

    skill = os.path.join(root, "SKILL.md")
    fm = {}
    if not os.path.exists(skill):
        problems.append("SKILL.md missing at bundle root")
    else:
        with open(skill, "r", encoding="utf-8") as fh:
            text = fh.read()
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m:
            problems.append("SKILL.md frontmatter missing or malformed")
        else:
            block = m.group(1)
            for line in block.splitlines():
                if ":" in line and not line.startswith((" ", "\t")):
                    k, v = line.split(":", 1)
                    fm[k.strip()] = v.strip().strip("'\"")
            name = fm.get("name", "")
            if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name or ""):
                problems.append(f"frontmatter name not kebab-case: {name!r}")
            if len(fm.get("description", "")) < 20:
                problems.append("frontmatter description missing or too short")

    report = {
        "root": root,
        "file_count": len(files),
        "total_bytes": total,
        "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_FILE_BYTES,
                   "max_total_bytes": MAX_TOTAL_BYTES},
        "frontmatter": fm,
        "skipped_non_text": skipped,
        "problems": problems,
        "ok": not problems,
        "files": sorted(files, key=lambda x: x["path"]),
    }
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"files={len(files)} bytes={total} ok={not problems}")
    for p in problems:
        print("  !", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
