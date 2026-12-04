#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_ledger.py — 从材料目录抽取「事实账本」facts.json。

用法：
    python build_ledger.py --input /input --out /app/work/facts.json
    python build_ledger.py --input /input --out facts.json --exclude case.json task.md

设计原则：
1. 只抽「材料里显式写着」的值，不做任何推断、不做单位换算、不补默认值；
2. 每条事实必须带 `source.file / line / quote`，`quote` 是原文件该行的逐字片段；
3. 同一名字在不同来源取值不一致 → 记 `conflict`，**不擅自选一个**；
4. 值为 TBD/TODO/待定/空 → 记 `gap`，不进事实表。

退出码：0 正常；2 材料目录不存在或为空；3 全部材料不可读；4 账本为空。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mllib as ml  # noqa: E402

PLACEHOLDER = {"tbd", "todo", "xxx", "?", "??", "n/a", "na", "none", "null", "待定",
               "未知", "待确认", "未定", "待补", "-", "--", ""}

SKIP_NAMES = {"case_id", "task", "instruction", "note", "notes", "comment", "comments", "name",
              "description", "desc", "title", "author", "email", "date", "path",
              "output", "outputs", "input", "inputs", "files", "file", "id", "uuid"}


# --------------------------------------------------------------------------- #
# 各形态抽取器：统一返回 [dict(name, value, unit, line, quote, kind_hint, series)]
# --------------------------------------------------------------------------- #

def _fact(name_raw, value, line, quote, series=False, kind_hint=None):
    name = ml.norm_name(name_raw)
    if not name or name in SKIP_NAMES or name.startswith("[-]"):
        return None
    val = ml.canon_value(value)
    if val.strip().lower() in PLACEHOLDER:
        return {"name": name, "name_raw": str(name_raw), "value": val, "unit": "",
                "line": line, "quote": quote.strip(), "gap": True,
                "kind": kind_hint or ml.classify_key(name), "role": None, "series": False}
    # 值里带单位的（"0.001" / "32GB" / "8×A100"）拆出单位
    unit = ""
    m = re.match(r"^([-+]?[\d.,]+(?:[eE][-+]?\d+)?)\s*([A-Za-z%％张幅个条例万千小时分钟秒层维]+)$", val)
    if m and ml.norm_num(m.group(1)) is not None:
        val = ml.norm_num(m.group(1)) or val
        unit = ml.UNIT_CANON.get(m.group(2).lower(), m.group(2))
    kind = kind_hint or ml.classify_key(name)
    role = name if name in ml.ROLE_CANON.values() else None
    if role:
        kind = "split"
    return {"name": name, "name_raw": str(name_raw), "value": val, "unit": unit,
            "line": line, "quote": quote.strip(), "gap": False,
            "kind": kind, "role": role, "series": bool(series)}


def from_json(text):
    out = []
    try:
        data = json.loads(text)
    except ValueError:
        return out, "json_parse_error"
    for path, val in ml.flatten_json(data):
        if isinstance(val, (dict, list)):
            continue
        key = path.split(".")[-1]
        line = ml.line_of(text, f'"{key}"') or 1
        quote = f'"{key}": {json.dumps(val, ensure_ascii=False)}'
        f = _fact(path, val, line, quote)
        if f:
            out.append(f)
    return out, "ok"


def from_yaml(text):
    rows, unsupported = ml.parse_yaml_min(text)
    lines = text.splitlines()
    out = []
    for key, val, lineno in rows:
        quote = lines[lineno - 1] if 0 < lineno <= len(lines) else f"{key}: {val}"
        f = _fact(key, val, lineno, quote)
        if f:
            out.append(f)
    return out, ("ok" if not unsupported else f"ok_with_{len(unsupported)}_unsupported_lines")


_LOG_KV = re.compile(r"(?P<k>[A-Za-z_][A-Za-z0-9_.\-/]{1,40})\s*[=:]\s*"
                     r"(?P<v>[-+]?\d+(?:\.\d+)*(?:[eE][-+]?\d+)?%?)")
# 日志里的 epoch/step 是计数器，不是「总轮数」，不当参数抽
_LOG_COUNTERS = {"epoch", "epochs", "step", "steps", "iter", "iteration", "global_step"}
_LOG_KEEP = {"param", "seed", "setting", "version", "split", "hardware"}
_METRIC_HINT = re.compile(r"(loss|acc|accuracy|f1|auc|bleu|rouge|ppl|perplexity|wer|"
                          r"map|iou|precision|recall)", re.IGNORECASE)


def from_log(text):
    """日志：单值键取首次出现；指标类取末值并标 series（不参与冲突判定）。"""
    out, seen = [], {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000:
            continue
        for m in _LOG_KV.finditer(line):
            name = ml.norm_name(m.group("k"))
            if name in _LOG_COUNTERS:
                continue
            kind = ml.classify_key(name)
            is_metric = bool(_METRIC_HINT.search(name))
            if not is_metric and kind not in _LOG_KEEP:
                continue
            if is_metric:
                # 指标是时间序列：只保留末值与出现次数
                if name in seen:
                    seen[name]["value"] = ml.canon_value(m.group("v"))
                    seen[name]["line"] = lineno
                    seen[name]["quote"] = line.strip()
                    seen[name]["series_n"] += 1
                else:
                    f = _fact(name, m.group("v"), lineno, line, series=True, kind_hint="metric")
                    if f:
                        f["series_n"] = 1
                        seen[name] = f
                        out.append(f)
                continue
            if name in seen:
                continue
            f = _fact(name, m.group("v"), lineno, line)
            if f:
                seen[name] = f
                out.append(f)
    return out, "ok"


_CN_RULES = [
    ("learning_rate", re.compile(r"(?:学习率|lr|learning\s*rate)\s*(?:为|设为|设为|取|是|=|：|:)?\s*"
                                 r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")),
    ("batch_size", re.compile(r"(?:批(?:次)?大小|batch\s*size|bs)\s*(?:为|设为|取|是|=|：|:)?\s*"
                              r"(\d+)")),
    ("weight_decay", re.compile(r"(?:权重衰减|weight\s*decay|wd)\s*(?:为|设为|取|是|=|：|:)?\s*"
                                r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")),
    ("epochs", re.compile(r"(?:训练|共|总)?\s*(\d+)\s*(?:个)?(?:轮|epochs?|ep)")),
    ("seed", re.compile(r"(?:随机种子|种子|random\s*seed|seed)\s*(?:为|设为|取|是|=|：|:)?\s*(\d+)")),
    ("dropout", re.compile(r"(?:dropout)\s*(?:为|设为|取|是|=|：|:)?\s*(0?\.\d+)", re.IGNORECASE)),
    ("num_layers", re.compile(r"(\d+)\s*(?:层|layers?)")),
    ("max_length", re.compile(r"(?:最大长度|max(?:_|\s)?(?:length|len)|截断长度)\s*(?:为|设为|=|：|:)?\s*(\d+)")),
    ("temperature", re.compile(r"(?:温度(?:系数)?|temperature|tau)\s*(?:为|设为|取|是|=|：|:)?\s*"
                               r"(0?\.\d+|\d+\.\d+)")),
]


def from_prose(text):
    """散文/笔记/论文：按行匹配中英文参数句式 + 通用 key: value。"""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or len(s) > 2000:
            continue
        # 通用 key: value / key = value
        m = re.match(r"^[-*>\s]*(?P<k>[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\-/ \u4e00-\u9fff]{0,40})"
                     r"\s*[:：=]\s*(?P<v>.+)$", s)
        if m and not s.startswith("//") and not s.startswith("#"):
            f = _fact(m.group("k").strip(), m.group("v").strip(" .。;；"), lineno, s)
            if f and not f["gap"]:
                out.append(f)
            elif f and f["gap"]:
                f["line"] = lineno
                f["quote"] = s
                out.append(f)
        # 中文/英文参数句式
        for name, rx in _CN_RULES:
            for mm in rx.finditer(s):
                f = _fact(name, mm.group(1), lineno, s, kind_hint="param" if name != "seed" else "seed")
                if f:
                    out.append(f)
        # 数据集名
        for mm in re.finditer(r"(?:数据集|语料库|dataset|corpus)\s*(?:为|是|采用|使用|：|:)?\s*"
                              r"([A-Za-z][A-Za-z0-9_.\-]{1,40})", s):
            tok = mm.group(1)
            if tok.lower() in ("the", "a", "an", "is", "was", "and", "with", "for"):
                continue
            out.append({"name": "dataset", "name_raw": "dataset", "value": tok, "unit": "",
                        "line": lineno, "quote": s, "gap": False, "kind": "dataset",
                        "series": False})
        # 划分比例 8:1:1 / 80/10/10
        mm = re.search(r"(\d{1,3})\s*[:：/]\s*(\d{1,3})\s*[:：/]\s*(\d{1,3})", s)
        if mm and ("划分" in s or "split" in s.lower() or "比例" in s or ":" in mm.group(0)):
            tot = sum(int(g) for g in mm.groups())
            if 90 <= tot <= 110 or tot <= 20:
                out.append({"name": "split_ratio", "name_raw": "split_ratio",
                            "value": ":".join(ml.norm_num(g) or g for g in mm.groups()),
                            "unit": "", "line": lineno, "quote": s, "gap": False,
                            "kind": "split", "series": False, "role": None})
        # 硬件
        for mm in re.finditer(r"(\d+)\s*[×xX]\s*((?:A100|V100|H100|A800|H800|RTX\s?\d{4}|TPU\s?v?\d)"
                              r"(?:-\d+GB)?)", s):
            out.append({"name": "device", "name_raw": "device",
                        "value": ml.norm_num(mm.group(1)) or mm.group(1), "unit": "",
                        "line": lineno, "quote": s, "gap": False,
                        "kind": "hardware", "series": False, "detail": mm.group(2)})
        # 软件版本
        for mm in re.finditer(r"\b(Python|PyTorch|Torch|CUDA|cuDNN|NumPy|Transformers)\s*"
                              r"(?:==|>=|=|：|:)?\s*(\d+(?:\.\d+){1,3})", s):
            out.append({"name": mm.group(1).lower(), "name_raw": mm.group(1), "value": mm.group(2),
                        "unit": "", "line": lineno, "quote": s, "gap": False,
                        "kind": "version", "series": False})
    return out, "ok"


def from_table(text):
    rows = ml.parse_csv_rows(text)
    out = []
    if not rows:
        return out, "empty_csv"
    header = rows[0]
    out.append({"name": "table_rows", "name_raw": "table_rows", "value": str(max(0, len(rows) - 1)),
                "unit": "行", "line": 1, "quote": ",".join(header[:6]), "gap": False,
                "kind": "dataset", "series": False})
    for i, h in enumerate(header, 1):
        out.append({"name": f"column_{i}", "name_raw": h.strip(), "value": h.strip(), "unit": "",
                    "line": 1, "quote": ",".join(header[:6]), "gap": False,
                    "kind": "dataset", "series": False})
    # 两列且首列像参数名 → 当参数表用
    if len(header) == 2:
        for r_i, row in enumerate(rows[1:], 2):
            if len(row) < 2:
                continue
            f = _fact(row[0], row[1], r_i, ",".join(row[:2]))
            if f:
                out.append(f)
    return out, "ok"


_PY_ARG = re.compile(r"add_argument\(\s*['\"]--(?P<k>[\w\-]+)['\"][^)]*?default\s*=\s*(?P<v>[^,)]+)",
                     re.DOTALL)
_PY_ASSIGN = re.compile(r"^\s*(?P<k>[A-Za-z_]\w{0,30})\s*(?::\s*\w+\s*)?=\s*(?P<v>[-+]?\d+(?:\.\d+)?"
                        r"(?:[eE][-+]?\d+)?)\s*(?:#.*)?$")


def from_code(text):
    """只抽字面量默认值与常量赋值，**不执行代码**。"""
    out = []
    for m in _PY_ARG.finditer(text):
        line = ml.line_of(text, m.group(0)[:40])
        f = _fact(m.group("k"), m.group("v").strip(), line, m.group(0)[:120])
        if f:
            out.append(f)
    for lineno, line in enumerate(text.splitlines(), 1):
        m = _PY_ASSIGN.match(line)
        if not m:
            continue
        name = ml.norm_name(m.group("k"))
        if name not in ("seed", "learning_rate", "batch_size", "weight_decay", "epochs",
                        "num_layers", "hidden_size", "dropout", "max_length", "num_workers"):
            continue
        f = _fact(m.group("k"), m.group("v"), lineno, line)
        if f:
            out.append(f)
    return out, "ok"


# --------------------------------------------------------------------------- #

def collect(input_dir, exclude):
    materials, facts, notes, pool = [], [], [], {}
    for path in ml.walk_materials(input_dir):
        rel = os.path.relpath(path, input_dir).replace("\\", "/")
        if rel in exclude:
            continue
        if rel.split("/")[0] in ("work", "output", "outputs", "negatives", "results",
                                 "__pycache__", ".git"):
            continue
        kind = ml.file_kind(path)
        rec = {"path": rel, "kind": kind, "bytes": os.path.getsize(path), "status": "read"}
        if kind == "pdf":
            text, tool = ml.pdf_text(path)
            if text is None:
                rec["status"] = "unreadable"
                rec["note"] = tool
                materials.append(rec)
                notes.append({"file": rel, "code": "MATERIAL_UNREADABLE", "detail": tool})
                continue
            rec["tool"] = tool
            extracted, status = from_prose(text), "ok"
        elif kind == "docx":
            text = ml.docx_text(path)
            if not text:
                rec["status"] = "unreadable"
                materials.append(rec)
                notes.append({"file": rel, "code": "MATERIAL_UNREADABLE", "detail": "docx_xml_missing"})
                continue
            extracted, status = from_prose(text), "ok"
        elif kind == "unknown":
            rec["status"] = "unsupported"
            materials.append(rec)
            notes.append({"file": rel, "code": "MATERIAL_UNSUPPORTED", "detail": "extension"})
            continue
        else:
            text, enc = ml.read_text(path)
            rec["encoding"] = enc
            rec["sha256"] = ml.sha256_text(text)[:16]
            if kind == "json":
                extracted, status = from_json(text)
            elif kind == "yaml":
                extracted, status = from_yaml(text)
            elif kind == "log":
                extracted, status = from_log(text)
            elif kind == "table":
                extracted, status = from_table(text)
            elif kind == "code":
                extracted, status = from_code(text)
            elif kind == "shell":
                extracted, status = from_log(text) if "=" in text else ([], "ok")
            else:
                extracted, status = from_prose(text)
        rec["status"] = "read" if status.startswith("ok") else status
        if status != "ok":
            notes.append({"file": rel, "code": "MATERIAL_PARTIAL", "detail": status})
        if text:
            for lno, ln in enumerate(text.splitlines(), 1):
                if len(ln) > 2000:
                    continue
                for nm in ml.numbers_in(ln):
                    slot = pool.setdefault(nm["norm"], [])
                    if len(slot) < 3:
                        slot.append({"file": rel, "line": lno, "unit": nm["unit"]})
        for f in extracted:
            f["source"] = {"file": rel, "line": f.pop("line"), "quote": f.pop("quote")}
        facts.extend(extracted)
        materials.append(rec)
    return materials, facts, notes, pool


def dedup(facts):
    seen, out = set(), []
    for f in facts:
        key = (f["name"], f["value"], f["unit"], f["source"]["file"], f["source"]["line"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def detect(facts):
    """返回 (conflicts, gaps)。conflicts 不自动消解，gaps 保留原始行供追问。"""
    by_name = {}
    for f in facts:
        by_name.setdefault(f["name"], []).append(f)
    conflicts, gaps = [], []
    for name in sorted(by_name):
        group = by_name[name]
        gapped = [f for f in group if f.get("gap")]
        live = [f for f in group if not f.get("gap") and not f.get("series")]
        if gapped:
            gaps.append({"name": name, "facts": gapped,
                         "reason": "placeholder_value",
                         "files": sorted({f["source"]["file"] for f in gapped})})
        values = sorted({f["value"] for f in live})
        # 自由文本字段（长句/含标点）不参与冲突判定，避免把叙述差异误报为参数冲突
        free_text = any(len(v) > 40 or any(ch in v for ch in "。，；,;") for v in values)
        if len(values) > 1 and not free_text and len({f["source"]["file"] for f in live}) >= 1:
            # 同一文件内同名字段出现两个值，或跨文件不一致
            conflicts.append({"name": name, "values": values,
                              "facts": live,
                              "reason": "multi_source_disagreement" if len(
                                  {f["source"]["file"] for f in live}) > 1 else "intra_file_duplicate"})
    return conflicts, gaps


def lexicon(facts, materials_text):
    toks = set()
    for t in re.findall(r"[A-Za-z][A-Za-z0-9_.\-]{1,40}", materials_text):
        toks.add(t.lower())
    for f in facts:
        for t in re.findall(r"[A-Za-z][A-Za-z0-9_.\-]{1,40}", f["value"]):
            toks.add(t.lower())
    return sorted(toks)


def main(argv=None):
    ap = argparse.ArgumentParser(description="从材料目录抽取事实账本")
    ap.add_argument("--input", required=True, help="材料目录")
    ap.add_argument("--out", required=True, help="输出 facts.json")
    ap.add_argument("--case", default=None, help="case.json（用于取 case_id）")
    ap.add_argument("--exclude", nargs="*", default=["case.json", "task.md"],
                    help="不当作材料的文件名（相对路径）")
    ap.add_argument("--max-facts", type=int, default=4000)
    args = ap.parse_args(argv)

    if not os.path.isdir(args.input):
        print(f"ERROR 材料目录不存在: {args.input}", file=sys.stderr)
        return 2
    materials, facts, notes, pool = collect(args.input, set(args.exclude))
    if not materials:
        print("ERROR 材料目录为空", file=sys.stderr)
        return 2
    readable = [m for m in materials if m["status"] == "read"]
    if not readable:
        print("ERROR 全部材料不可读", file=sys.stderr)
        return 3

    facts = dedup(facts)[: args.max_facts]
    conflicts, gaps = detect(facts)

    # 词表：用于「正文出现了材料里没有的专名」检查
    blob = []
    for m in readable:
        p = os.path.join(args.input, m["path"])
        if m["kind"] in ("pdf", "docx"):
            continue
        try:
            blob.append(ml.read_text(p)[0])
        except OSError:
            continue
    lex = lexicon(facts, "\n".join(blob))

    case_id = None
    if args.case and os.path.exists(args.case):
        try:
            case_id = json.loads(ml.read_text(args.case)[0]).get("case_id")
        except ValueError:
            case_id = None

    for i, f in enumerate(facts, 1):
        f["fact_id"] = f"F{i:04d}"
    for c in conflicts:
        for f in c["facts"]:
            f["conflict"] = True
    for g in gaps:
        for f in g["facts"]:
            f["gap"] = True

    doc = {
        "schema": "methods-fact-ledger/1",
        "case_id": case_id,
        "materials": materials,
        "facts": facts,
        "conflicts": conflicts,
        "gaps": gaps,
        "notes": notes,
        "lexicon": lex,
        "number_pool": dict(sorted(pool.items())),
        "stats": {
            "n_materials": len(materials),
            "n_read": len(readable),
            "n_facts": len(facts),
            "n_conflicts": len(conflicts),
            "n_gaps": len(gaps),
            "kinds": {k: sum(1 for f in facts if f["kind"] == k)
                      for k in sorted({f["kind"] for f in facts})},
        },
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write("\n")

    if not facts:
        print("ERROR 账本为空：材料里没有可识别的事实", file=sys.stderr)
        return 4
    print(f"OK facts={len(facts)} conflicts={len(conflicts)} gaps={len(gaps)} "
          f"materials={len(materials)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
