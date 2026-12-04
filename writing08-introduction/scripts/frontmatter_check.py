#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-check for SKILL.md frontmatter, without PyYAML.

The runtime contract requires "valid name/description YAML frontmatter". PyYAML
is not guaranteed in the image, so this validator implements the narrow subset
the contract needs: single-line scalars and `|` block scalars.

Usage
-----
    python frontmatter_check.py --skill /app/submission/SKILL.md

Exit codes: 0 clean, 2 blocking violation, 1 crash.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

KEBAB = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_frontmatter(text: str) -> tuple[dict, list[str]]:
    problems = []
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, ["文件未以 `---` 开头，缺少 YAML frontmatter"]
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}, ["frontmatter 未闭合（缺少第二个 `---`）"]
    body = lines[1:end]
    data: dict[str, str] = {}
    index = 0
    while index < len(body):
        line = body[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith((" ", "\t")):
            problems.append(f"第 {index + 2} 行缩进异常，可能是多行值未用块标量")
            index += 1
            continue
        match = re.match(r"^([A-Za-z0-9_\-]+)\s*:\s*(.*)$", line)
        if not match:
            problems.append(f"第 {index + 2} 行不是 `key: value` 形式: {line[:60]}")
            index += 1
            continue
        key, value = match.group(1), match.group(2).strip()
        if value in ("|", ">", "|-", ">-"):
            block = []
            index += 1
            while index < len(body) and (body[index].startswith((" ", "\t"))
                                         or not body[index].strip()):
                block.append(body[index].strip())
                index += 1
            data[key] = "\n".join(block).strip()
            continue
        if value.startswith(("'", '"')):
            quote = value[0]
            if len(value) < 2 or not value.endswith(quote):
                problems.append(f"`{key}` 的引号未闭合")
            data[key] = value.strip("'\"")
        else:
            if ":" in value and not value.startswith(("http", "https")):
                problems.append(f"`{key}` 的值含未转义的冒号，YAML 可能解析失败")
            data[key] = value
        index += 1
    return data, problems


def check(path: Path) -> list[dict]:
    findings = []
    if not path.is_file():
        return [{"severity": "error", "code": "MISSING_FILE", "message": str(path)}]
    text = path.read_text(encoding="utf-8")
    data, problems = parse_frontmatter(text)
    for problem in problems:
        findings.append({"severity": "error", "code": "YAML_INVALID", "message": problem})

    name = (data.get("name") or "").strip()
    description = (data.get("description") or "").strip()
    if not name:
        findings.append({"severity": "error", "code": "NAME_MISSING",
                         "message": "frontmatter 缺少 name"})
    elif not KEBAB.match(name):
        findings.append({"severity": "error", "code": "NAME_NOT_KEBAB",
                         "message": f"name `{name}` 不是 kebab-case"})
    elif len(name) > 64:
        findings.append({"severity": "error", "code": "NAME_TOO_LONG",
                         "message": f"name 长度 {len(name)} > 64"})
    if not description:
        findings.append({"severity": "error", "code": "DESCRIPTION_MISSING",
                         "message": "frontmatter 缺少 description"})
    elif len(description) < 40:
        findings.append({"severity": "warning", "code": "DESCRIPTION_TOO_SHORT",
                         "message": f"description 只有 {len(description)} 字符，"
                                    f"触发条件可能写不清"})
    if "\t" in text.split("---")[1]:
        findings.append({"severity": "error", "code": "TAB_IN_YAML",
                         "message": "YAML 中出现制表符，解析会失败"})
    body = text.split("---", 2)[-1]
    if len(body.strip()) < 500:
        findings.append({"severity": "warning", "code": "BODY_TOO_SHORT",
                         "message": "正文少于 500 字符，可能没有写清调用方式"})
    for keyword in ("输入", "输出", "异常"):
        if keyword not in body:
            findings.append({"severity": "warning", "code": "SECTION_ABSENT",
                             "message": f"正文未出现「{keyword}」相关说明"})
    return findings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="SKILL.md frontmatter self-check")
    parser.add_argument("--skill", default="/app/submission/SKILL.md")
    args = parser.parse_args(argv)
    try:
        findings = check(Path(args.skill))
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"FATAL frontmatter_check: {type(exc).__name__}: {exc}\n")
        return 1
    errors = [f for f in findings if f["severity"] == "error"]
    for item in findings:
        sys.stdout.write(f"[{item['severity']}] {item['code']}: {item['message']}\n")
    sys.stdout.write(f"frontmatter: {len(errors)} error(s), "
                     f"{len(findings) - len(errors)} warning(s)\n")
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
