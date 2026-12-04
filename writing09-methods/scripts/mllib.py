#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mllib.py — 公共库：材料读取、最小 YAML 解析、数值/单位归一化、事实名归一化。

纯标准库（json / re / csv / zipfile / xml.etree / hashlib / decimal / os / sys）。
不使用 PyYAML / pandas / numpy —— 评测镜像不保证有（见 references/failure-modes.md）。

被 build_ledger.py / guard_check.py / coverage.py / finalize_result.py 共用。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

# --------------------------------------------------------------------------- #
# 1. 读取
# --------------------------------------------------------------------------- #

TEXT_EXT = {".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".log", ".out",
            ".csv", ".tsv", ".tex", ".py", ".sh", ".cfg", ".ini", ".toml"}


def read_text(path):
    """读文本，UTF-8 → GB18030 → latin-1 逐级退化。返回 (text, encoding)。"""
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8/replace"


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def file_kind(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        return "json"
    if ext in (".yaml", ".yml"):
        return "yaml"
    if ext in (".log", ".out"):
        return "log"
    if ext in (".csv", ".tsv"):
        return "table"
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext == ".py":
        return "code"
    if ext in (".sh", ".bash"):
        return "shell"
    if ext in (".md", ".markdown", ".txt", ".tex"):
        return "prose"
    return "unknown"


def walk_materials(root):
    """递归列出材料文件（跳过隐藏文件与 __pycache__），按路径排序保证确定性。"""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                continue
            out.append(full)
    return sorted(out)


def line_of(text, needle):
    """返回 needle 首次出现的 1-based 行号；找不到返回 0。"""
    idx = text.find(needle)
    if idx < 0:
        return 0
    return text.count("\n", 0, idx) + 1


def line_at(text, offset):
    return text.count("\n", 0, max(0, offset)) + 1


# --------------------------------------------------------------------------- #
# 2. 最小 YAML 解析（只支持 key: value / 两级缩进 / - item）
# --------------------------------------------------------------------------- #

_YAML_KV = re.compile(r"^(?P<indent>\s*)(?P<key>[A-Za-z0-9_.\-/]+)\s*:\s*(?P<val>.*)$")
_YAML_ITEM = re.compile(r"^(?P<indent>\s*)-\s+(?P<val>.+)$")


def _strip_comment(s):
    # 只处理 " #" 起始的注释，避免切坏 URL 与引号内内容
    if "#" not in s:
        return s.rstrip()
    out, in_s, in_d = [], False, False
    for i, ch in enumerate(s):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or s[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _unquote(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def parse_yaml_min(text):
    """返回 [(dotted_key, raw_value, line_no)]。

    不支持：锚点/别名、多行块标量（| >）、flow 映射（{a: b}）、flow 列表内的逗号切分。
    遇到无法解析的行不抛异常，收集到第三个返回值 unsupported 里。
    """
    rows, stack, unsupported = [], [], []
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        line = _strip_comment(raw)
        if not line.strip():
            continue
        m = _YAML_ITEM.match(line)
        if m:
            indent = len(m.group("indent"))
            while stack and stack[-1][0] >= indent:
                stack.pop()
            parent = ".".join(k for _, k in stack)
            key = f"{parent}[-]" if parent else "[-]"
            rows.append((key, _unquote(m.group("val")), lineno))
            continue
        m = _YAML_KV.match(line)
        if not m:
            unsupported.append((lineno, raw.rstrip()))
            continue
        indent = len(m.group("indent"))
        val = _unquote(_strip_comment(m.group("val")))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, m.group("key")))
        if val == "":
            continue  # 纯父节点
        rows.append((".".join(k for _, k in stack), val, lineno))
    return rows, unsupported


# --------------------------------------------------------------------------- #
# 3. JSON / CSV / DOCX / PDF
# --------------------------------------------------------------------------- #

def flatten_json(obj, prefix=""):
    rows = []
    if isinstance(obj, dict):
        for k in obj:
            rows.extend(flatten_json(obj[k], f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            rows.extend(flatten_json(v, f"{prefix}[{i}]"))
    else:
        rows.append((prefix, obj))
    return rows


def parse_csv_rows(text, delim=None):
    if delim is None:
        delim = "\t" if text.count("\t") > text.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    return [r for r in reader if any(c.strip() for c in r)]


def docx_text(path):
    """手解 docx（zip + xml），只取段落文本。"""
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(xml)
    lines = []
    for p in root.iter(ns + "p"):
        buf = [t.text or "" for t in p.iter(ns + "t")]
        if buf:
            lines.append("".join(buf))
    return "\n".join(lines)


def pdf_text(path):
    """pdftotext 优先，pypdf 退化。返回 (text, tool) 或 (None, reason)。"""
    import shutil
    import subprocess
    import tempfile

    exe = shutil.which("pdftotext")
    if exe:
        fd, tmp = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        try:
            proc = subprocess.run([exe, "-enc", "UTF-8", path, tmp],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=180)
            if proc.returncode == 0:
                text, _ = read_text(tmp)
                if text.strip():
                    return text, "pdftotext"
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    try:
        from pypdf import PdfReader
    except ImportError:
        return None, "no_pdf_backend"
    try:
        reader = PdfReader(path)
        chunks = []
        for page in reader.pages:
            chunks.append(page.extract_text() or "")
        text = "\n".join(chunks)
        if not text.strip():
            return None, "empty_text_layer(may_need_ocr)"
        return text, "pypdf"
    except Exception as exc:  # noqa: BLE001 - 第三方解析器异常类型不稳定
        return None, f"pypdf_failed:{type(exc).__name__}"


# --------------------------------------------------------------------------- #
# 4. 数值与单位归一化
# --------------------------------------------------------------------------- #

# 数字：允许千分位、科学计数、负数、小数；不匹配纯日期片段
NUM_RE = re.compile(
    r"(?<![\w.])[-+]?\d+(?:\.\d+){2,3}(?![\w.])"
    r"|(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])"
    r"|(?<![\w.])[-+]?(?:\d+\.\d+|\d+|\.\d+)(?:[eE][-+]?\d+)?(?![\w])"
)

# 数字前若命中这些词，视为结构性编号（图/表/式/节/算法/引用），不计入数值核对
STRUCT_PREFIX = re.compile(
    r"(?:图|表|式|节|章|算法|步骤|附录|第|Figure|Fig\.?|Table|Tab\.?|Eq\.?|Equation|"
    r"Section|Sec\.?|Algorithm|Step|Appendix|Ref\.?|Reference|\[\s*)$",
    re.IGNORECASE,
)

UNIT_CANON = {
    "%": "%", "％": "%",
    "s": "s", "sec": "s", "secs": "s", "second": "s", "seconds": "s", "秒": "s",
    "ms": "ms", "毫秒": "ms",
    "min": "min", "mins": "min", "minute": "min", "minutes": "min", "分钟": "min",
    "h": "h", "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "小时": "h",
    "gb": "GB", "gib": "GB", "mb": "MB", "mib": "MB", "tb": "TB",
    "张": "张", "幅": "幅", "个": "个", "条": "条", "例": "例", "样本": "样本",
    "万": "万", "千": "千", "k": "K", "K": "K", "M": "M", "B": "B",
    "epoch": "epoch", "epochs": "epoch", "轮": "epoch",
    "step": "step", "steps": "step", "iter": "step", "iterations": "step", "步": "step",
    "token": "token", "tokens": "token",
    "image": "image", "images": "image",
    "param": "param", "params": "param", "参数": "param",
    "layer": "layer", "layers": "layer", "层": "layer",
    "dim": "dim", "维": "dim",
    "×": "x", "x": "x",
    "°c": "°C", "c": "°C",
    "mm": "mm", "cm": "cm", "m": "m", "km": "km",
    "mg": "mg", "g": "g", "kg": "kg", "ml": "mL", "l": "L",
    "hz": "Hz", "khz": "kHz", "mhz": "MHz", "ghz": "GHz",
}

_ASCII_UNITS = [u for u in UNIT_CANON if u.isascii()]
_CJK_UNITS = [u for u in UNIT_CANON if not u.isascii()]
_ASCII_ALT = "|".join(sorted((re.escape(u) for u in _ASCII_UNITS), key=len, reverse=True))
_CJK_ALT = "|".join(sorted((re.escape(u) for u in _CJK_UNITS), key=len, reverse=True))
# 拉丁单位后面不能紧跟字母（避免 size 里的 s）；中文单位不需要这个约束（"张图像"里的"张"仍是单位）
UNIT_AFTER = re.compile(
    rf"^\s*(?:(?P<a>{_ASCII_ALT})(?![\w])|(?P<c>{_CJK_ALT}))", re.IGNORECASE)


def norm_num(raw):
    """'1,000' → '1000'；'1e-3' → '0.001'；'0.0010' → '0.001'。失败返回 None。"""
    s = str(raw).strip().replace(",", "").replace("，", "")
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    if d == d.to_integral_value():
        return str(d.quantize(Decimal(1)))
    return format(d.normalize(), "f")


def numbers_in(text):
    """抽取文本中的数值 token，返回 [{'raw','norm','start','end','unit','ctx'}]。

    跳过结构性编号（图 3 / Table 2 / [7] 等）与年份式四位数（1900–2099 且后接“年”或独立出现）。
    """
    out = []
    for m in NUM_RE.finditer(text):
        start, end = m.span()
        raw = m.group(0)
        prefix = text[max(0, start - 12):start]
        if STRUCT_PREFIX.search(prefix):
            continue
        # 标识符片段（A100 / ViT-B/16 / v1.0 / Recall@1 / 3.10.13 的尾巴）不算独立数值
        prev1 = text[start - 1] if start > 0 else ""
        prev2 = text[start - 2] if start > 1 else ""
        if prev1 and (prev1.isalpha() or prev1 in "@%"):
            continue
        if prev1 and prev1 in "/-_.:" and prev2.isalnum():
            continue
        norm = norm_num(raw)
        if norm is None:
            continue
        tail = text[end:end + 10]
        um = UNIT_AFTER.match(tail)
        uraw = (um.group("a") or um.group("c")) if um else ""
        unit = (UNIT_CANON.get(uraw.lower()) or UNIT_CANON.get(uraw) or "") if uraw else ""
        out.append({"raw": raw, "norm": norm, "start": start, "end": end,
                    "unit": unit, "unit_raw": uraw})
    return out


# --------------------------------------------------------------------------- #
# 5. 事实名归一化与别名
# --------------------------------------------------------------------------- #

NAME_ALIASES = {
    "lr": "learning_rate", "learningrate": "learning_rate", "学习率": "learning_rate",
    "bs": "batch_size", "batchsize": "batch_size", "批次大小": "batch_size", "批大小": "batch_size",
    "wd": "weight_decay", "weightdecay": "weight_decay", "权重衰减": "weight_decay",
    "ep": "epochs", "epoch": "epochs", "轮数": "epochs", "训练轮数": "epochs",
    "opt": "optimizer", "优化器": "optimizer",
    "gpu": "device", "device": "device", "设备": "device", "显卡": "device",
    "seed": "seed", "random_seed": "seed", "随机种子": "seed", "种子": "seed",
    "n_layer": "num_layers", "num_layers": "num_layers", "layers": "num_layers", "层数": "num_layers",
    "hidden": "hidden_size", "hidden_size": "hidden_size", "d_model": "hidden_size",
    "dropout": "dropout", "drop": "dropout",
    "warmup": "warmup_steps", "warmup_steps": "warmup_steps",
    "max_len": "max_length", "max_length": "max_length", "max_seq_len": "max_length",
    "num_workers": "num_workers", "workers": "num_workers",
    "val": "val", "valid": "val", "validation": "val", "验证集": "val",
    "train": "train", "training": "train", "训练集": "train",
    "test": "test", "testing": "test", "测试集": "test",
    "划分比例": "split_ratio", "数据划分": "split_ratio", "split_ratio": "split_ratio",
    "最大长度": "max_length", "截断长度": "max_length",
    "隐藏维度": "hidden_size", "隐藏层维度": "hidden_size", "嵌入维度": "hidden_size",
    "图像尺寸": "image_size", "输入尺寸": "image_size", "分辨率": "image_size",
    "温度系数": "temperature", "温度": "temperature",
    "批次数": "batch_size", "全局批大小": "batch_size",
    "训练集规模": "train", "验证集规模": "val", "测试集规模": "test",
    "数据集规模": "规模", "总规模": "规模",
}

ROLE_CANON = {"train": "train", "val": "val", "test": "test"}


def norm_name(name):
    """归一化事实名：去前缀路径噪声、小写、去分隔符、查别名表。"""
    s = str(name).strip().strip(".")
    s = re.sub(r"\[-\]|\[\d+\]", "", s)          # yaml 列表 / json 下标
    s = re.sub(r"^(config|args|params|hparams|hyper|experiment|run|model|data|dataset)\.", "", s,
               flags=re.IGNORECASE)
    s = s.split(".")[-1]
    key = re.sub(r"[\s\-_/]+", "", s).lower()
    if key in NAME_ALIASES:
        return NAME_ALIASES[key]
    if s.lower() in NAME_ALIASES:
        return NAME_ALIASES[s.lower()]
    return re.sub(r"[\s\-]+", "_", s).lower()


def classify_key(name):
    """按事实名猜 kind。顺序有意义：先具体后一般。"""
    n = norm_name(name)
    if n in ("seed",):
        return "seed"
    if n in ROLE_CANON.values():
        return "split"
    if n in ("learning_rate", "batch_size", "weight_decay", "epochs", "dropout",
             "warmup_steps", "num_layers", "hidden_size", "max_length", "num_workers"):
        return "param"
    if any(k in n for k in ("lr", "rate", "size", "decay", "momentum", "beta", "eps",
                            "alpha", "lambda", "temperature", "top_p", "threshold",
                            "dim", "heads", "kernel", "stride", "patience")):
        return "param"
    if any(k in n for k in ("optimizer", "scheduler", "loss", "activation", "framework",
                            "library", "version", "cuda", "cudnn", "torch", "python",
                            "environment", "image", "docker")):
        return "version" if any(k in n for k in ("version", "cuda", "cudnn", "torch", "python")) else "setting"
    if any(k in n for k in ("dataset", "corpus", "benchmark", "split", "fold", "ratio")):
        return "dataset"
    if any(k in n for k in ("gpu", "cpu", "device", "memory", "node", "a100", "v100",
                            "h100", "rtx", "tpu", "硬件", "显存")):
        return "hardware"
    if any(k in n for k in ("baseline", "compare", "control", "ablation", "基线", "对照")):
        return "baseline"
    if any(k in n for k in ("acc", "f1", "auc", "precision", "recall", "bleu", "rouge",
                            "perplexity", "ppl", "wer", "cer", "map", "iou", "指标")):
        return "metric"
    if any(k in n for k in ("metric", "metrics")):
        return "metric"
    return "other"


def canon_value(v):
    """把值统一成字符串；数字走 norm_num，布尔/None 走小写字面量。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        s = repr(v) if isinstance(v, float) else str(v)
        return norm_num(s) or s
    s = str(v).strip()
    n = norm_num(s)
    return n if (n is not None and re.fullmatch(r"[-+]?[\d.,]+(?:[eE][-+]?\d+)?", s)) else s


def is_numeric(v):
    return norm_num(str(v).strip()) is not None and re.fullmatch(
        r"\s*[-+]?[\d.,]+(?:[eE][-+]?\d+)?\s*", str(v))
