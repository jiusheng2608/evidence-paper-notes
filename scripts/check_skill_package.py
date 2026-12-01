#!/usr/bin/env python3
"""Check that this skill package meets the submission constraints.

Limits (Harbor runtime contract):
    <= 50 UTF-8 text files, <= 500 KB each, <= 2 MB total, no symlinks,
    SKILL.md at the package root with valid name/description frontmatter.

Exit codes: 0 pass, 1 violations, 2 usage/IO error.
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
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".idea", ".vscode"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


def is_link_like(path: Path) -> bool:
    """True for symlinks and (on Windows) directory junctions."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        pass
    is_junction = getattr(os.path, "isjunction", None)
    if is_junction is not None:
        try:
            return bool(is_junction(path))
        except OSError:
            return False
    return False


def collect(root: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Walk without following links.

    Returns (regular files, link-like entries, skipped directories). Skipped
    directories are reported so that a stray __pycache__ cannot ship unnoticed.
    """
    files: list[Path] = []
    links: list[Path] = []
    skipped: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        keep: list[str] = []
        for name in sorted(dirnames):
            if name in SKIP_DIRS:
                skipped.append(current / name)
                continue
            full = current / name
            if is_link_like(full):
                links.append(full)
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            if name in SKIP_FILES:
                skipped.append(current / name)
                continue
            full = current / name
            if is_link_like(full):
                links.append(full)
                continue
            files.append(full)
    return files, links, skipped


def parse_frontmatter(text: str) -> dict[str, str] | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    body: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        body.append(line)
    else:
        return None

    data: dict[str, str] = {}
    key = None
    buffer: list[str] = []
    for line in body:
        if not line.strip():
            continue
        if line[:1] in (" ", "\t") and key:
            buffer.append(line.strip())
            continue
        match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        if key:
            data[key] = " ".join(buffer).strip()
        key, buffer = match.group(1), [match.group(2).strip()]
    if key:
        data[key] = " ".join(buffer).strip()

    for name, value in list(data.items()):
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            data[name] = value[1:-1]
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Check skill package against submission limits")
    parser.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: not a directory: {root}", file=sys.stderr)
        return 2

    errors: list[str] = []
    warnings: list[str] = []

    skill = root / "SKILL.md"
    if not skill.is_file():
        errors.append("SKILL.md is missing at the package root")
    else:
        try:
            text = skill.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"SKILL.md is not readable UTF-8: {exc}")
            text = ""
        if text:
            meta = parse_frontmatter(text)
            if meta is None:
                errors.append("SKILL.md has no valid YAML frontmatter block (--- ... ---)")
            else:
                name = meta.get("name", "")
                desc = meta.get("description", "")
                if not name:
                    errors.append("frontmatter.name is missing")
                elif not NAME_RE.match(name):
                    errors.append(f"frontmatter.name is not a valid skill name: {name!r}")
                if not desc:
                    errors.append("frontmatter.description is missing")
                elif len(desc) < 40:
                    warnings.append(f"frontmatter.description is short ({len(desc)} chars) and may not trigger reliably")
                elif len(desc) > 1024:
                    errors.append(f"frontmatter.description is {len(desc)} chars (limit 1024)")

    files, symlinks, skipped = collect(root)

    if symlinks:
        for path in symlinks:
            try:
                shown = path.relative_to(root)
            except ValueError:
                shown = path
            errors.append(f"symlink/junction not allowed: {shown}")

    total = 0
    largest = (0, Path())
    non_utf8: list[Path] = []
    for path in files:
        size = path.stat().st_size
        total += size
        if size > largest[0]:
            largest = (size, path)
        if size > MAX_FILE_BYTES:
            errors.append(f"file exceeds 500 KB: {path.relative_to(root)} ({size} bytes)")
        try:
            path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            non_utf8.append(path)
        except OSError as exc:
            errors.append(f"cannot read {path.relative_to(root)}: {exc}")

    for path in non_utf8:
        errors.append(f"not valid UTF-8 (binary or other encoding): {path.relative_to(root)}")

    if len(files) > MAX_FILES:
        errors.append(f"file count {len(files)} exceeds limit {MAX_FILES}")
    if total > MAX_TOTAL_BYTES:
        errors.append(f"total size {total} bytes exceeds limit {MAX_TOTAL_BYTES}")

    for path in skipped:
        try:
            if path.is_dir():
                count = sum(1 for item in path.rglob("*") if item.is_file())
                if count:
                    errors.append(
                        f"ignored directory would still ship with the package: "
                        f"{path.relative_to(root)} ({count} file(s)) - delete it before submitting"
                    )
            elif path.exists():
                errors.append(
                    f"ignored file would still ship with the package: "
                    f"{path.relative_to(root)} - delete it before submitting"
                )
        except OSError as exc:
            errors.append(f"cannot inspect skipped path {path}: {exc}")

    if largest[0] and largest[0] > MAX_FILE_BYTES // 2:
        warnings.append(f"largest file is {largest[0]} bytes: {largest[1].relative_to(root)}")

    if not args.quiet:
        print(f"root: {root}")
        print(f"text files: {len(files)}/{MAX_FILES}")
        print(f"total size: {total} bytes ({total / 1024:.1f} KB) / {MAX_TOTAL_BYTES // 1024} KB")
        if largest[0]:
            print(f"largest file: {largest[1].relative_to(root)} ({largest[0]} bytes)")
        print(f"symlinks: {len(symlinks)}")
        for message in warnings:
            print(f"WARN: {message}", file=sys.stderr)

    if errors:
        for message in errors:
            print(f"ERROR: {message}", file=sys.stderr)
        return 1

    if not args.quiet:
        print("OK: package meets submission constraints")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
