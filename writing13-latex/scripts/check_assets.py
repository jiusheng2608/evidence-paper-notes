#!/usr/bin/env python3
"""Pre-compile asset check: missing .bib / images / \\input targets.

Why a separate script: when the compiler aborts on the first missing image, it
never reaches the bibliography step, so a missing .bib stays invisible. This
check runs before any compile and reports every missing asset at once.

Read-only. Exit 0 = all assets present, 1 = at least one missing, 2 = bad input.

Usage:
    python3 check_assets.py <project_root> [--main main.tex] [--json-out path]
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--main")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(json.dumps({"error": "not a directory: %s" % root}), file=sys.stderr)
        return 2

    try:
        from detect_project import scan
        info = scan(root)
    except Exception as exc:
        print(json.dumps({"error": "scan failed: %s" % exc}), file=sys.stderr)
        return 2

    missing = []
    for item in info.get("missing_graphics", []):
        missing.append({"kind": "graphics", "file": item["file"], "target": item["target"],
                        "impact": "编译将报 File not found，PDF 缺图或整体中止"})
    for item in info.get("missing_inputs", []):
        missing.append({"kind": "input", "file": item["file"], "target": item["target"],
                        "impact": "被 \\input/\\include 的文件不存在，章节内容会静默缺失或报错"})
    for item in info.get("bibliographies", []):
        if not item.get("exists"):
            missing.append({"kind": "bibliography", "file": item["file"], "target": item["target"],
                            "impact": "参考文献数据库缺失，引用会显示 [?] 且不报致命错误（静默失败）"})

    # Document class: a template .cls that is not on TEXMFPATH aborts the run at
    # the very first line, before any of the checks above can be reported.
    class_check = {"tool": shutil.which("kpsewhich"), "checked": [], "skipped_reason": None}
    if class_check["tool"]:
        seen_cls = set()
        for cand in info.get("main_candidates", []):
            cls = cand.get("documentclass")
            if not cls or cls in seen_cls:
                continue
            seen_cls.add(cls)
            proc = subprocess.run([class_check["tool"], "%s.cls" % cls],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            resolved = proc.stdout.decode("utf-8", "replace").strip()
            class_check["checked"].append({"class": cls, "resolved": resolved or None})
            if not resolved:
                missing.append({"kind": "document_class", "file": cand["file"],
                                "target": "%s.cls" % cls,
                                "impact": "文档类不在 TeX 搜索路径，编译在 \\documentclass 处即中止"})
    else:
        class_check["skipped_reason"] = "kpsewhich 不在 PATH，未检查文档类（不视为通过）"

    report = {
        "root": str(root),
        "main_hint": args.main,
        "checked": {
            "tex_files": info.get("tex_file_count"),
            "bibliographies": len(info.get("bibliographies", [])),
            "main_candidates": len(info.get("main_candidates", [])),
            "document_classes": len(class_check["checked"]),
        },
        "class_check": class_check,
        "missing_count": len(missing),
        "missing": missing,
        "verdict": "ok" if not missing else "missing_assets",
    }

    out = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        p = Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out, encoding="utf-8")
    print(json.dumps({"verdict": report["verdict"], "missing_count": len(missing),
                      "kinds": sorted({m["kind"] for m in missing})}, ensure_ascii=False))
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
