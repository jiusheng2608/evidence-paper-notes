#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_package.py — 提交包自检（包体上限、frontmatter、凭据、个人路径、符号链接）。

用法：
    python check_package.py --root /app/submission

对应题面硬约束：
- at most 50 UTF-8 text files, 500KB each and 2MB total, no symlinks
- valid name/description YAML frontmatter

退出码：0 全部通过；1 存在 error。
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mllib as ml  # noqa: E402

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
BINARY_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".zip", ".xlsx", ".docx", ".pt", ".bin"}

CRED_PATTERNS = [
    re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|authorization)\b\s*[:=]\s*\S{8,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
]

PERSONAL_PATH = re.compile(r"(?i)([A-Z]:\\Users\\[^\\\s]+|/home/[^/\s]+/|/Users/[^/\s]+/)")


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None, "no_frontmatter"
    end = text.find("\n---", 3)
    if end < 0:
        return None, "unterminated_frontmatter"
    block = text[3:end].strip("\n")
    data = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            return None, f"bad_line:{line[:40]}"
        k, v = line.split(":", 1)
        data[k.strip()] = v.strip().strip("\"'")
    return data, "ok"


def main(argv=None):
    ap = argparse.ArgumentParser(description="提交包自检")
    ap.add_argument("--root", required=True)
    args = ap.parse_args(argv)

    if not os.path.isdir(args.root):
        print(f"ERROR 目录不存在: {args.root}", file=sys.stderr)
        return 1

    errors, warns, files = [], [], []
    total = 0
    for dirpath, dirnames, filenames in os.walk(args.root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, args.root).replace("\\", "/")
            if os.path.islink(full):
                errors.append(f"SYMLINK: {rel}")
                continue
            size = os.path.getsize(full)
            ext = os.path.splitext(name)[1].lower()
            files.append((rel, size, ext))
            total += size

    if len(files) > MAX_FILES:
        errors.append(f"TOO_MANY_FILES: {len(files)} > {MAX_FILES}")
    for rel, size, ext in files:
        if size > MAX_FILE_BYTES:
            errors.append(f"FILE_TOO_LARGE: {rel} {size}B > 500KB")
    if total > MAX_TOTAL_BYTES:
        errors.append(f"TOTAL_TOO_LARGE: {total}B > 2MB")

    # frontmatter
    skill = os.path.join(args.root, "SKILL.md")
    if not os.path.exists(skill):
        errors.append("MISSING_SKILL_MD")
    else:
        text, _ = ml.read_text(skill)
        fm, status = parse_frontmatter(text)
        if fm is None:
            errors.append(f"FRONTMATTER_{status.upper()}")
        else:
            for key in ("name", "description"):
                if not fm.get(key):
                    errors.append(f"FRONTMATTER_MISSING_{key.upper()}")
            if fm.get("name") and not re.fullmatch(r"[a-z0-9][a-z0-9\-]{1,63}", fm["name"]):
                warns.append(f"NAME_NOT_KEBAB: {fm.get('name')}")
            if fm.get("description") and len(fm["description"]) > 1024:
                warns.append("DESCRIPTION_TOO_LONG")

    # 凭据与个人路径
    for rel, size, ext in files:
        if ext in BINARY_EXT:
            continue
        if os.path.basename(rel) == "check_package.py":
            continue  # 本文件自带检测正则，跳过自身避免自我命中
        text, _ = ml.read_text(os.path.join(args.root, rel))
        for rx in CRED_PATTERNS:
            if rx.search(text):
                errors.append(f"CREDENTIAL_LIKE: {rel}")
                break
        m = PERSONAL_PATH.search(text)
        if m:
            warns.append(f"PERSONAL_PATH: {rel} -> {m.group(0)}")

    n_text = sum(1 for _, _, e in files if e not in BINARY_EXT)
    print(f"files={len(files)} (text={n_text}) total={total}B "
          f"({total / 1024:.1f}KB) errors={len(errors)} warns={len(warns)}")
    for e in errors:
        print(f"  ERROR {e}")
    for w in warns:
        print(f"  WARN  {w}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
