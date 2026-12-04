#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ingest.py — 读取案例输入，落盘段落与材料元数据。

用法：
    python ingest.py --input /input --work /app/work

输出（写入 --work）：
    paragraphs.json   段落清单（source_id, paragraph_id, section, text, char_len）
    sources.json      每篇材料元数据（DOI/标题/作者/许可/角色/文件）
    ingest_report.json 状态、计数、警告

原则：只读实际文件，不依据文件名或领域标签猜内容。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

# 第 02 轮补正：本包会被评测器装到 /skills/ 下直接运行，import kg_core 会在包内
# 生成 __pycache__/*.pyc（二进制，计入 50 文件 / 2MB 限额）。必须在导入前禁止。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input", help="案例输入目录（含 case.json / *-material.json）")
    ap.add_argument("--work", default="/app/work", help="工作目录")
    args = ap.parse_args()

    t0 = time.time()
    os.makedirs(args.work, exist_ok=True)

    if not os.path.isdir(args.input):
        print(f"ERROR INPUT_DIR_NOT_FOUND: {args.input}", file=sys.stderr)
        return 2

    bundle = K.load_case(args.input)

    with open(os.path.join(args.work, "paragraphs.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(bundle["paragraphs"]))
    with open(os.path.join(args.work, "sources.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(bundle["sources"]))

    per_source = {}
    for p in bundle["paragraphs"]:
        d = per_source.setdefault(p["source_id"], {"paragraphs": 0, "chars": 0, "sections": []})
        d["paragraphs"] += 1
        d["chars"] += p["char_len"]
        if p["section"] not in d["sections"]:
            d["sections"].append(p["section"])

    ok = len(bundle["paragraphs"]) > 0
    status = "success" if ok and not any(w.startswith(("MATERIAL_MISSING", "MATERIAL_NO_JATS", "JATS_XML")) for w in bundle["warnings"]) else ("partial" if ok else "failed")

    report = {
        "stage": "ingest",
        "status": status,
        "input_dir": os.path.abspath(args.input),
        "sources": bundle["sources"],
        "per_source": per_source,
        "total_paragraphs": len(bundle["paragraphs"]),
        "total_chars": sum(p["char_len"] for p in bundle["paragraphs"]),
        "generated_paragraph_ids": sum(1 for p in bundle["paragraphs"] if p["paragraph_id_origin"] == "generated"),
        "warnings": bundle["warnings"],
        "elapsed_sec": round(time.time() - t0, 3),
    }
    with open(os.path.join(args.work, "ingest_report.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(report))

    print(f"ingest: {status}  paragraphs={len(bundle['paragraphs'])}  sources={len(bundle['sources'])}")
    for w in bundle["warnings"]:
        print("  WARN", w)
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
