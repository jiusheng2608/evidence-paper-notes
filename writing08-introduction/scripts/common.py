#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared utilities for the intro / related-work skill.

Design rules
------------
1. Python standard library only. `pypdf`, `pdftotext` and `jsonschema` are
   optional accelerators; every function degrades instead of raising.
2. Deterministic: no randomness, no wall-clock values, no dict-order leaks.
   Two runs on identical input must produce byte-identical JSON.
3. Facts come from the input material only. Nothing here consults the network
   or any built-in knowledge base.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path

SCHEMA_VERSION = "1.0"

# ---------------------------------------------------------------- error codes
# severity: "error" blocks a clean status, "warning" only annotates.
ERROR_CODES = {
    # outline
    "SECTION_MISSING": ("error", "四个必备部分（背景/相关工作/空白/贡献）缺一"),
    "BACKGROUND_NO_PROBLEM": ("error", "研究背景没有任何一句落到具体未解决问题"),
    "BACKGROUND_BOILERPLATE": ("warning", "研究背景出现空转铺垫句式，且无具体技术约束句"),
    "RELATED_TOO_FEW_GROUPS": ("error", "相关工作分组少于 2 组"),
    "RELATED_GROUP_NO_DIMENSION": ("error", "相关工作分组未给出比较维度"),
    "RELATED_GROUP_TOO_SMALL": ("warning", "某分组只有 1 篇工作，无法横向比较"),
    "RELATED_REF_UNKNOWN": ("error", "分组引用了账本中不存在的文献"),
    "GAP_NONE": ("error", "没有研究空白条目"),
    "GAP_TYPE_INVALID": ("error", "研究空白类型不在允许枚举内"),
    "GAP_UNSUPPORTED": ("error", "研究空白没有绑定已引文献的限制类证据"),
    "GAP_SUPPORT_NOT_LIMITATION": ("warning", "空白的支撑单元不是限制/不足类语句"),
    "CONTRIB_NONE": ("error", "没有贡献条目"),
    "CONTRIB_UNBOUND": ("error", "贡献条目没有绑定方法或结果证据"),
    "CONTRIB_EVIDENCE_MISSING_IN_BODY": ("error", "贡献引用的证据单元未在正文出现"),
    # binding
    "UNBOUND_CLAIM": ("warning", "主张句没有绑定任何证据单元"),
    "UNBOUND_CLAIM_HARD": ("error", "含数字或引用的主张句没有绑定证据单元"),
    "UNKNOWN_UNIT": ("error", "绑定了账本中不存在的证据单元"),
    "UNKNOWN_REF": ("error", "绑定了账本中不存在的文献"),
    "CITATION_UNBOUND": ("error", "正文出现的引用未在绑定标记中登记"),
    "INCOMPLETE_METADATA": ("warning", "文献缺作者/年份/来源字段"),
    "UNRESOLVED_REF": ("warning", "文献未能在参考文献表中定位"),
    # guard
    "NUM_NOT_IN_SOURCE": ("error", "正文数字在输入材料中找不到"),
    "FABRICATED_REF": ("error", "正文引用在输入材料中找不到对应文献"),
    "HEDGE_STRENGTHENED": ("warning", "原文限定词被强化为确定断言"),
    "NEGATION_DROPPED": ("warning", "原文否定范围在改写中丢失"),
    "CAUSAL_ADDED": ("warning", "正文新增了原文没有的因果连接"),
    "FUTURE_AS_DONE": ("warning", "把未来工作/计划写成了已完成结果"),
    "CHRONOLOGICAL_LIST": ("warning", "相关工作疑似按年份逐篇罗列，未做分组比较"),
    "CONTRIB_OVERCLAIM": ("warning", "贡献句出现绝对化或超范围表述"),
    "QUOTE_NOT_VERBATIM": ("warning", "标注为直接引用的句子与原文不逐字一致"),
    # io / contract
    "INPUT_UNREADABLE": ("error", "输入文件无法解析"),
    "NO_INPUT_MATERIAL": ("error", "未在输入中找到任何可读材料"),
    "NEEDS_OCR": ("warning", "抽取字符过少，疑似扫描版，需 OCR"),
    "CONTRACT_FIELD_UNMAPPED": ("warning", "output_contract 字段无法映射，已置 null"),
    "CONTRACT_MISSING": ("warning", "case.json 未声明 output_contract，使用规范字段集"),
    "CASE_ID_MISSING": ("error", "case.json 未提供 case_id"),
}

# ---------------------------------------------------------------- vocabularies
HEDGE_WORDS = [
    "may", "might", "could", "would", "suggest", "suggests", "suggesting",
    "indicate", "indicates", "appear", "appears", "likely", "unlikely",
    "possibly", "probably", "presumably", "tend to", "tends to", "seem",
    "seems", "potential", "potentially", "preliminary", "to some extent",
    "可能", "或许", "也许", "提示", "似乎", "倾向于", "初步", "有待", "推测",
]
ASSERTIVE_WORDS = [
    "prove", "proves", "proven", "demonstrate", "demonstrates", "confirm",
    "confirms", "establish", "establishes", "conclusively", "definitively",
    "证明", "证实", "确证", "充分说明", "毫无疑问",
]
NEGATION_WORDS = [
    "not", "no", "never", "without", "cannot", "none", "neither", "nor",
    "fail", "fails", "failed", "unable", "lack", "lacks",
    "不", "未", "无", "非", "没有", "不能", "无法", "并未", "尚未",
]
# Chinese "不" is a substring of 不足/不仅/不断/不同..., which are not negations
# of the claim itself. The regex keeps the real negations and drops those.
NEGATION_RE = re.compile(
    r"\b(?:not|no|never|without|cannot|none|neither|nor|fails?|failed|unable|lacks?)\b"
    r"|不(?!足|仅|断|同|久|少|妨|过|得已)"
    r"|未(?!来)"
    r"|没有|不能|无法|并未|尚未",
    re.I,
)
CAUSAL_WORDS = [
    "because", "therefore", "thus", "hence", "consequently", "as a result",
    "owing to", "due to", "leads to", "lead to", "results in", "result in",
    "因此", "因而", "所以", "导致", "从而", "由此",
]
BOILERPLATE_PATTERNS = [
    r"has (?:attracted|received) (?:extensive|increasing|considerable|growing) attention",
    r"has been (?:widely|extensively) (?:studied|investigated|used)",
    r"plays? an? (?:important|vital|crucial|key) role",
    r"is of (?:great|significant|considerable) (?:importance|significance)",
    r"in recent years,?\s+\w+\s+has",
    r"近年来[，,].{0,20}(?:受到|引起).{0,10}(?:广泛)?(?:关注|重视)",
    r"具有(?:重要|重大)(?:意义|价值)",
    r"发挥着?(?:重要|关键)作用",
    r"随着.{0,20}(?:发展|进步|普及)",
]
FUTURE_WORDS = ["will", "shall", "future work", "in future", "next step", "plan to",
                "将", "后续", "下一步", "未来工作", "有待进一步"]
LIMITATION_MARKERS = [
    "however", "but ", "limitation", "limited", "fails", "fail to", "cannot",
    "remains unclear", "unclear", "suffer", "insufficient", "lack", "lacks",
    "drawback", "bottleneck", "restricted", "only when", "challenge",
    "remains unknown", "poor", "degrad", "not been", "trade-off", "yet to",
    "never", "no model", "not yet",
    "局限", "不足", "无法", "尚未", "难以", "受限于", "受限", "瓶颈", "挑战", "欠缺",
    "仍不清楚", "仍有待", "性能下降", "衰减", "未能", "均未", "未在", "未给出",
    "未见", "但", "权衡", "缺乏", "不一致", "不统一", "难以比较",
]
RESULT_MARKERS = [
    "outperform", "improv", "increas", "reduc", "achiev", "accuracy", "rmse",
    "mae", "precision", "recall", "f1", "significan", "yield", "retention",
    "capacity", "conductivity", "efficiency",
    "scales with", "correlat", "proportional", "falls from", "drops",
    "提升", "提高", "降低", "达到", "优于", "准确率", "误差",
    "降至", "升至", "降幅", "提升至", "扩展至", "拓宽至",
]
METHOD_MARKERS = [
    "we propose", "we introduce", "we present", "we develop", "we design",
    "we report", "here we", "our approach", "our method", "our work",
    "本文提出", "我们提出", "本研究提出", "我们设计", "本文设计", "本工作提出",
]

ABBREVIATIONS = [
    "et al.", "e.g.", "i.e.", "Fig.", "Figs.", "Tab.", "Eq.", "Eqs.",
    "vs.", "Ref.", "Refs.", "No.", "approx.", "cf.", "Sec.", "Suppl.",
]

_DOT = "\u0001"  # placeholder that never appears in real text


# ---------------------------------------------------------------- small utils
def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: str | Path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def read_json(path: str | Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_text(path: str | Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def norm_space(text: str) -> str:
    return re.sub(r"[ \t\u3000]+", " ", text).strip()


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


# ---------------------------------------------------------------- text loading
def _read_pdf(path: Path) -> tuple[str, str, dict]:
    """Return (text, method, meta), retrying sparse pypdf extraction."""
    meta = {"pages": None}
    pypdf_text = ""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
        meta["pages"] = len(pages)
        pypdf_text = "\n\n".join(pages)
        if len(pypdf_text.strip()) >= 200 * max(len(pages), 1):
            return pypdf_text, "pypdf", meta
    except Exception as exc:  # noqa: BLE001
        meta["pypdf_error"] = type(exc).__name__

    exe = shutil.which("pdftotext")
    if exe:
        try:
            proc = subprocess.run(
                [exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                capture_output=True, timeout=120,
            )
            if proc.returncode == 0:
                text = proc.stdout.decode("utf-8", errors="replace")
                if len(text.strip()) > len(pypdf_text.strip()):
                    return text, "pdftotext", meta
            meta["pdftotext_rc"] = proc.returncode
        except Exception as exc:  # noqa: BLE001
            meta["pdftotext_error"] = type(exc).__name__
    if pypdf_text.strip():
        return pypdf_text, "pypdf-sparse", meta
    return "", "unavailable", meta


def _read_docx(path: Path) -> tuple[str, str, dict]:
    """Stdlib fallback: read word/document.xml and keep paragraph breaks."""
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return "", "unavailable", {"error": type(exc).__name__}
    xml = re.sub(r"</w:p>", "\n\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    import html as _html

    text = _html.unescape(xml)
    return text, "docx-xml", {}


def read_text_any(path: str | Path) -> tuple[str, str, dict]:
    """Read any supported input file. Returns (text, method, meta)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text, method, meta = _read_pdf(path)
    elif suffix == ".docx":
        text, method, meta = _read_docx(path)
    else:
        try:
            raw = path.read_bytes()
        except Exception as exc:  # noqa: BLE001
            return "", "unavailable", {"error": type(exc).__name__}
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
            try:
                text = raw.decode(enc)
                method = f"text:{enc}"
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            return "", "unavailable", {"error": "decode_failed"}
        meta = {}
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    return text, method, meta


SUPPORTED_SUFFIXES = {".pdf", ".md", ".txt", ".json", ".tex", ".csv", ".docx", ".markdown", ".bib"}


# ---------------------------------------------------------------- segmentation
def split_paragraphs(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        block = block.strip("\n")
        if block.strip():
            out.append(block)
    return out


def split_sentences(paragraph: str) -> list[str]:
    """Abbreviation- and decimal-safe sentence splitter (EN + ZH)."""
    s = paragraph
    for abbr in ABBREVIATIONS:
        s = s.replace(abbr, abbr.replace(".", _DOT))
    s = re.sub(r"(?<=\d)\.(?=\d)", _DOT, s)
    # a marker `{{...}}` belongs to the sentence before it, never to its own one
    parts = re.split(r"(?<=[。！？])(?!\s*\{\{)|(?<=[.!?])\s+(?!\{\{)", s)
    sentences = []
    pending = ""
    for part in parts:
        part = part.replace(_DOT, ".").strip()
        if not part:
            continue
        if re.fullmatch(r"\d{1,2}[.)、]", part):
            # a list marker such as "1." is not a sentence of its own
            pending = part + " "
            continue
        sentences.append((pending + part).strip())
        pending = ""
    if pending:
        sentences.append(pending.strip())
    return sentences


# ---------------------------------------------------------------- numbers
_NUM_PATTERNS = [
    ("percent", re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*%")),
    ("p_value", re.compile(r"\bp\s*[<>=]\s*0?\.\d+", re.I)),
    ("sample", re.compile(r"\bn\s*=\s*\d+", re.I)),
    ("decimal", re.compile(r"(?<![\w.])\d+\.\d+(?![\w.%])")),
    ("quantity", re.compile(
        r"(?<![\w.])\d+(?:\.\d+)?\s*"
        r"(?:mg|kg|g|mL|ml|L|nm|um|μm|mm|cm|m|s|ms|min|h|K|°C|mA|mV|V|W|kW|"
        r"Hz|kHz|MHz|GHz|mol|mM|μM|ppm|Ω|ohm|S/cm|mS/cm|eV|keV|MeV|T|bar|MPa|kPa|Pa)\b"
    )),
    ("year", re.compile(r"\b(?:19|20)\d{2}\b")),
    ("integer", re.compile(r"(?<![\w.])\d{2,}(?![\w.])")),
]


def extract_numbers(text: str) -> list[dict]:
    found = []
    for kind, pattern in _NUM_PATTERNS:
        for match in pattern.finditer(text):
            raw = match.group(0)
            found.append({
                "raw": norm_space(raw),
                "key": norm_space(raw).lower().replace(" ", ""),
                "kind": kind,
                "start": match.start(),
            })
    found.sort(key=lambda item: (item["start"], item["kind"]))
    seen = set()
    unique = []
    for item in found:
        sig = (item["key"], item["kind"])
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(item)
    return unique


def significant_numbers(text: str) -> list[str]:
    """Numbers worth policing: anything with a unit, a decimal, a p-value, a
    year, or an integer >= 10. Bare 1-9 are treated as list markers."""
    out = []
    for item in extract_numbers(text):
        kind = item["kind"]
        if kind in {"percent", "p_value", "sample", "decimal", "quantity", "year"}:
            out.append(item["key"])
        elif kind == "integer":
            digits = re.sub(r"\D", "", item["raw"])
            if len(digits) >= 2:
                out.append(item["key"])
    return sorted(set(out))


# ---------------------------------------------------------------- citations
_CITE_LATEX = re.compile(r"\\cite[a-z]*\{([^}]*)\}", re.I)
_CITE_BRACKET = re.compile(r"[\[［](\d+(?:\s*[,–\-]\s*\d+)*)[\]］]")
# Chinese prose often wraps an English citation in full-width parentheses
_CITE_PAREN = re.compile(
    r"[(（]([A-Z][A-Za-z'’\-]+(?:\s+et\s+al\.|\s+and\s+[A-Z][A-Za-z'’\-]+)?"
    r"(?:,\s*[A-Z][A-Za-z'’\-]+(?:\s+et\s+al\.)?)*,\s*(\d{4})[a-z]?)[)）]"
)
_CITE_NARRATIVE = re.compile(
    r"([A-Z][A-Za-z'’\-]+(?:\s+et\s+al\.|\s+and\s+[A-Z][A-Za-z'’\-]+)?)\s*\((\d{4})[a-z]?\)"
)
_CITE_ZH = re.compile(r"([\u4e00-\u9fff]{2,4})(?:等|等人)?\s*[（(](\d{4})[）)]")


def extract_citations(text: str) -> list[dict]:
    found = []
    for match in _CITE_LATEX.finditer(text):
        for key in match.group(1).split(","):
            key = key.strip()
            if key:
                found.append({"style": "latex", "raw": key, "key": key,
                              "start": match.start()})
    for match in _CITE_BRACKET.finditer(text):
        found.append({"style": "numeric", "raw": match.group(0),
                      "key": norm_space(match.group(1)), "start": match.start()})
    for match in _CITE_PAREN.finditer(text):
        first = match.group(1).split(",")[0].strip()
        found.append({"style": "author-year", "raw": match.group(0),
                      "author": re.sub(r"\s+et\s+al\.$", "", first).strip(),
                      "year": match.group(2), "start": match.start()})
    for match in _CITE_NARRATIVE.finditer(text):
        author = re.sub(r"\s+et\s+al\.$", "", match.group(1)).strip()
        found.append({"style": "author-year-narrative", "raw": match.group(0),
                      "author": author, "year": match.group(2),
                      "start": match.start()})
    for match in _CITE_ZH.finditer(text):
        found.append({"style": "zh-author-year", "raw": match.group(0),
                      "author": match.group(1), "year": match.group(2),
                      "start": match.start()})
    found.sort(key=lambda item: item["start"])
    return found


_REF_LINE_PATTERNS = [
    re.compile(r"^\s*\[(\d+)\]\s*(.+)$"),
    re.compile(r"^\s*(\d{1,3})\.\s+([A-Z\u4e00-\u9fff].+)$"),
    re.compile(r"^\s*[-*]\s+([A-Z\u4e00-\u9fff].+)$"),
]


def parse_reference_lines(text: str) -> list[dict]:
    """Best-effort reference-list parser. Never invents fields: a missing field
    stays None and is reported as INCOMPLETE_METADATA downstream.

    PDF text wraps a single reference over several physical lines, so lines that
    do not start a new entry are glued back onto the previous one.
    """
    logical: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        starts_entry = any(pattern.match(line) for pattern in _REF_LINE_PATTERNS)
        if starts_entry:
            logical.append(stripped)
        elif logical and not stripped.startswith("#"):
            logical[-1] = f"{logical[-1]} {stripped}"
        # otherwise: stray text before the first entry, dropped

    refs = []
    for entry in logical:
        raw = None
        label = None
        for idx, pattern in enumerate(_REF_LINE_PATTERNS):
            match = pattern.match(entry)
            if match:
                if idx == 0:
                    label, raw = match.group(1), match.group(2)
                elif idx == 1:
                    label, raw = match.group(1), match.group(2)
                else:
                    raw = match.group(1)
                break
        if not raw:
            continue
        raw = raw.strip()
        if len(raw) < 25:
            continue
        year = None
        year_match = re.search(r"\b(19|20)\d{2}[a-z]?\b", raw)
        if year_match:
            year = year_match.group(0)
        authors = None
        title = None
        venue = None
        if year:
            head = raw[: year_match.start()].strip(" ;()[]")
            authors = head or None
            tail = raw[year_match.end():].strip(" .,;)")
            if tail:
                pieces = re.split(r"(?<=[.?!])\s+", tail, maxsplit=1)
                title = pieces[0].strip(" .") or None
                if len(pieces) > 1:
                    venue = pieces[1].strip(" .") or None
        refs.append({
            "label": label,
            "raw": raw,
            "authors": authors,
            "year": year,
            "title": title,
            "venue": venue,
            "resolved": True,
        })
    return refs


# ---------------------------------------------------------------- classify
def classify_unit(text: str) -> list[str]:
    low = text.lower()
    types = []
    if any(marker in low for marker in LIMITATION_MARKERS):
        types.append("limitation")
    if any(marker in low for marker in METHOD_MARKERS):
        types.append("method")
    if any(marker in low for marker in RESULT_MARKERS):
        types.append("result")
    if extract_citations(text):
        types.append("citation_mention")
    if not types:
        types.append("background")
    return types


def has_any(text: str, words: list[str]) -> bool:
    low = text.lower()
    return any(word in low for word in words)


def hedge_hits(text: str) -> list[str]:
    return [word for word in HEDGE_WORDS if word in text.lower()]


def assertive_hits(text: str) -> list[str]:
    return [word for word in ASSERTIVE_WORDS if word in text.lower()]


def negation_hits(text: str) -> list[str]:
    return [match.group(0) for match in NEGATION_RE.finditer(text)]


def causal_hits(text: str) -> list[str]:
    return [word for word in CAUSAL_WORDS if word in text.lower()]


def boilerplate_hits(text: str) -> list[str]:
    hits = []
    for pattern in BOILERPLATE_PATTERNS:
        match = re.search(pattern, text, re.I)
        if match:
            hits.append(match.group(0))
    return hits


# ---------------------------------------------------------------- violations
def violation(code: str, message: str, **extra) -> dict:
    severity = ERROR_CODES.get(code, ("error", ""))[0]
    item = {"code": code, "severity": severity, "message": message}
    item.update({k: v for k, v in extra.items() if v is not None})
    return item


def summarize(violations: list[dict]) -> dict:
    errors = [v for v in violations if v["severity"] == "error"]
    warnings = [v for v in violations if v["severity"] == "warning"]
    by_code = {}
    for item in violations:
        by_code[item["code"]] = by_code.get(item["code"], 0) + 1
    return {
        "errors": len(errors),
        "warnings": len(warnings),
        "by_code": dict(sorted(by_code.items())),
        "status": "ok" if not errors else "partial",
    }


# ---------------------------------------------------------------- case.json
def walk_json_strings(node, path="$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk_json_strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            yield from walk_json_strings(value, f"{path}[{idx}]")
    elif isinstance(node, str):
        yield path, node


def discover_case_id(case: dict) -> str | None:
    for key in ("case_id", "caseId", "caseID", "id", "case", "name", "slug"):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    nested = case.get("case")
    if isinstance(nested, dict):
        for key in ("id", "case_id", "name"):
            value = nested.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def discover_output_contract(case: dict) -> tuple[dict, str]:
    for key in ("output_contract", "outputContract", "output_schema",
                "result_contract", "outputs", "expected_outputs"):
        value = case.get(key)
        if isinstance(value, dict) and value:
            return value, key
        if isinstance(value, list) and value:
            return {str(item): {"type": "unknown"} for item in value}, key
    nested = case.get("case")
    if isinstance(nested, dict):
        return discover_output_contract(nested)
    return {}, ""


def discover_input_paths(case: dict, input_dir: Path) -> list[dict]:
    """Find referenced material files without trusting labels."""
    candidates = []
    for json_path, value in walk_json_strings(case):
        text = value.strip()
        if not text or len(text) > 400:
            continue
        suffix = Path(text).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            continue
        candidates.append({"json_path": json_path, "declared": text})

    resolved = []
    seen = set()
    for item in candidates:
        declared = item["declared"]
        options = [Path(declared)]
        if not Path(declared).is_absolute():
            options.append(input_dir / declared)
            options.append(input_dir / "materials" / declared)
        for option in options:
            try:
                if option.is_file():
                    key = str(option.resolve())
                    if key not in seen:
                        seen.add(key)
                        resolved.append({"path": str(option), "json_path": item["json_path"]})
                    break
            except OSError:
                continue
    # Sibling files are a fallback only: if case.json already points at the
    # material, a nearby .tex/.md copy is a source artefact, not a second input.
    if not resolved and input_dir.is_dir():
        for child in sorted(input_dir.rglob("*")):
            if not child.is_file() or child.name == "case.json":
                continue
            if child.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            key = str(child.resolve())
            if key in seen:
                continue
            seen.add(key)
            resolved.append({"path": str(child), "json_path": "(sibling)"})
    return resolved


# ---------------------------------------------------------------- markdown
MARKER_RE = re.compile(r"\{\{\s*([^}]*)\}\}")
SECTION_ALIASES = {
    # `引言` / `introduction` / `绪论` are the headings an author actually
    # writes for this task, so they must resolve to the background section.
    "background": ["研究背景", "背景", "引言", "绪论", "前言", "background",
                   "introduction", "introduction background"],
    "related_work": ["相关工作", "相关研究", "相关工作概述", "文献综述", "研究现状",
                     "related work", "related works", "literature review"],
    "gap": ["研究空白", "研究缺口", "空白", "研究空白与动机", "gap", "research gap",
            "knowledge gap"],
    "contribution": ["贡献", "本文贡献", "主要贡献", "contributions", "contribution",
                     "main contributions"],
}
SECTION_ORDER = ["background", "related_work", "gap", "contribution"]


def strip_markers(text: str) -> str:
    return MARKER_RE.sub("", text)


def parse_marker(content: str) -> tuple[list[str], list[str]]:
    """`{{U001,U002|R003}}` -> (["U001","U002"], ["R003"])."""
    if "|" in content:
        left, right = content.split("|", 1)
    else:
        left, right = content, ""
    units = [part.strip() for part in re.split(r"[,;]", left) if part.strip()]
    refs = [part.strip() for part in re.split(r"[,;]", right) if part.strip()]
    return units, refs


def normalize_heading(line: str) -> str:
    text = re.sub(r"^#{1,6}\s*", "", line).strip()
    text = re.sub(r"^[\d一二三四五六七八九十]+[.、)\s]+", "", text)
    text = text.strip("*_ ").strip()
    return text.lower()


def detect_section(heading: str, exact: bool = False) -> str | None:
    """Map a heading to one of the four canonical sections.

    `exact=True` is used for level-1 headings, which are document titles: a
    title such as `# 引言与相关工作` must not be mistaken for the background
    section just because it starts with `引言`.
    """
    low = normalize_heading(heading)
    for key, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            if low == alias or (not exact and low.startswith(alias)):
                return key
    return None


def parse_manuscript(md: str) -> dict:
    """Split a draft into sections and sentence records with markers."""
    lines = md.replace("\r\n", "\n").split("\n")
    sections: dict[str, list[str]] = {key: [] for key in SECTION_ORDER}
    unknown: list[str] = []
    current = None
    in_fence = False
    preamble: list[str] = []
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.lstrip().startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            detected = detect_section(line, exact=(level == 1))
            if detected:
                current = detected
                continue
            if level <= 2:
                # a new top-level chapter we do not handle: stop collecting
                current = None
            elif current is not None:
                # level >= 3 headings are group titles: keep them in the body so
                # the manuscript still shows the grouping the reviewer must see
                sections[current].append(line)
            continue
        if current is None:
            preamble.append(line)
        else:
            sections[current].append(line)

    records = []
    for key in SECTION_ORDER:
        body = "\n".join(sections[key]).strip()
        para_index = 0
        for para in split_paragraphs(body):
            para_index += 1
            if para.startswith("|") or re.match(r"^[-*]\s", para.strip()):
                # tables and bullet lists are handled line by line
                for line_index, line in enumerate(para.split("\n"), start=1):
                    if not line.strip():
                        continue
                    records.append({
                        "section": key,
                        "para": para_index,
                        "sent": line_index,
                        "text": line.strip(),
                        "marker_units": [],
                        "marker_refs": [],
                        "kind": "list_or_table",
                    })
                continue
            for sent_index, sentence in enumerate(split_sentences(para), start=1):
                if sentence.lstrip().startswith("#"):
                    continue  # group heading kept for rendering, not a claim
                units, refs = [], []
                for match in MARKER_RE.finditer(sentence):
                    m_units, m_refs = parse_marker(match.group(1))
                    units.extend(m_units)
                    refs.extend(m_refs)
                records.append({
                    "section": key,
                    "para": para_index,
                    "sent": sent_index,
                    "text": strip_markers(sentence).strip(),
                    "raw": sentence.strip(),
                    "marker_units": sorted(set(units)),
                    "marker_refs": sorted(set(refs)),
                    "kind": "sentence",
                })
    return {
        "sections": {key: "\n".join(value).strip() for key, value in sections.items()},
        "preamble": "\n".join(preamble).strip(),
        "unknown_blocks": unknown,
        "records": records,
    }


def section_word_count(text: str) -> int:
    latin = re.findall(r"[A-Za-z][A-Za-z'’\-]*", text)
    han = re.findall(r"[\u4e00-\u9fff]", text)
    return len(latin) + len(han)


def guess_language(text: str) -> str:
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if han == 0 and latin == 0:
        return "unknown"
    return "zh" if han >= latin * 0.3 else "en"


def ensure_dir(path: str | Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path
