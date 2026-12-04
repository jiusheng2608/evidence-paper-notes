#!/usr/bin/env python3
"""Check a Skill package against the platform submission limits.

Rules: at most 50 UTF-8 text files, 500 KB per file, 2 MB total, no symlinks,
SKILL.md present with name/description frontmatter, no caches or binaries.

Usage:
    python check_package.py [ROOT] [--quiet]

Exit codes: 0 pass, 1 violations, 2 usage error.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache", ".idea", ".vscode", "node_modules"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


def collect(root: Path):
    files, links, skipped = [], [], []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        keep = []
        for name in sorted(dirnames):
            full = current / name
            if name in SKIP_DIRS:
                skipped.append(full)
                continue
            if full.is_symlink():
                links.append(full)
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            full = current / name
            if name in SKIP_FILES:
                skipped.append(full)
                continue
            if full.is_symlink():
                links.append(full)
                continue
            files.append(full)
    return files, links, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description="Check Skill package limits")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: not a directory: {root}", file=sys.stderr)
        return 2

    errors, warnings = [], []
    files, links, skipped = collect(root)

    for path in links:
        errors.append(f"symlink not allowed: {path.relative_to(root)}")

    total = 0
    largest = (0, None)
    for path in files:
        try:
            size = path.stat().st_size
            raw = path.read_bytes()
        except OSError as exc:
            errors.append(f"cannot read {path.relative_to(root)}: {exc}")
            continue
        total += size
        if size > largest[0]:
            largest = (size, path)
        if size > MAX_FILE_BYTES:
            errors.append(f"file exceeds 500 KB: {path.relative_to(root)} ({size} bytes)")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"not valid UTF-8 (binary?): {path.relative_to(root)}")

    if len(files) > MAX_FILES:
        errors.append(f"file count {len(files)} exceeds {MAX_FILES}")
    if total > MAX_TOTAL_BYTES:
        errors.append(f"total size {total} exceeds {MAX_TOTAL_BYTES}")

    for path in skipped:
        try:
            if path.is_dir():
                n = sum(1 for _ in path.rglob("*") if _.is_file())
                if n:
                    errors.append(f"cache/ignored directory would ship: {path.relative_to(root)} ({n} file(s))")
            elif path.exists():
                errors.append(f"ignored file would ship: {path.relative_to(root)}")
        except OSError as exc:
            errors.append(f"cannot inspect {path}: {exc}")

    skill = root / "SKILL.md"
    if not skill.is_file():
        errors.append("SKILL.md missing at package root")
    else:
        text = skill.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not m:
            errors.append("SKILL.md has no YAML frontmatter block")
        else:
            block = m.group(1)
            name = re.search(r"^name:\s*(.+)$", block, re.M)
            desc = re.search(r"^description:\s*(.+)$", block, re.M)
            if not name or not name.group(1).strip():
                errors.append("frontmatter.name missing")
            elif not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name.group(1).strip()):
                errors.append(f"frontmatter.name invalid: {name.group(1).strip()!r}")
            if not desc or not desc.group(1).strip():
                errors.append("frontmatter.description missing")
            elif len(desc.group(1).strip()) < 40:
                warnings.append("frontmatter.description shorter than 40 chars")

    if not args.quiet:
        print(f"root: {root}")
        print(f"text files: {len(files)}/{MAX_FILES}")
        print(f"total size: {total} bytes ({total/1024:.1f} KB) / {MAX_TOTAL_BYTES//1024} KB")
        if largest[1]:
            print(f"largest file: {largest[1].relative_to(root)} ({largest[0]} bytes)")
        print(f"symlinks: {len(links)}")

    for w in warnings:
        print(f"WARN: {w}", file=sys.stderr)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print("FAILED: package violates submission limits", file=sys.stderr)
        return 1
    if not args.quiet:
        print("OK: package meets submission limits")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
