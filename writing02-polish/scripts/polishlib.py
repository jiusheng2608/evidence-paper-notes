"""Shared utilities for the academic polish guard (v2).

Stdlib only (json / re / difflib / unicodedata / zipfile). No third-party
imports: the runtime image is not guaranteed to ship PyYAML, python-docx,
regex, rapidfuzz or nltk, so nothing here may depend on them.

v2 additions over v1
--------------------
* Chinese numerals with measure words (三组 / 两倍 / 24 小时) normalised into
  the same token space as Arabic numbers.
* One auditable unit-equivalence table (`UNIT_EQUIVALENCE` / `canon_unit`)
  instead of ad-hoc string compares.
* Sentence pairing (`pair_sentences`) so hedge / negation / connective checks
  can run sentence by sentence, with an explicit "unreliable" signal.
* Table-row and LaTeX-environment blocks in `segment()`.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import sys
import unicodedata

# --------------------------------------------------------------------------
# lexicons
# --------------------------------------------------------------------------

STRONG_HEDGE = {
    "demonstrate", "demonstrates", "demonstrated", "prove", "proves", "proven",
    "establish", "establishes", "established", "confirm", "confirms", "confirmed",
    "show", "shows", "showed", "shown", "clearly", "must", "always", "never",
    "entirely", "completely", "definitively", "conclusively", "undoubtedly",
    "unambiguously", "causally", "causes", "caused",
    "证明", "证实", "确定", "必然", "完全", "总是", "从不", "毫无疑问",
}
MODERATE_HEDGE = {
    "indicate", "indicates", "indicated", "suggest", "suggests", "suggested",
    "appear", "appears", "appeared", "likely", "probably", "tend", "tends",
    "tended", "may", "might", "can", "could", "consistent with", "supports",
    "support", "is associated with", "are associated with", "imply", "implies",
    "提示", "表明", "可能", "倾向于", "或可", "支持",
}
WEAK_HEDGE = {
    "possibly", "perhaps", "potentially", "unclear", "uncertain",
    "cannot exclude", "cannot be excluded", "remains to be determined",
    "it is possible", "might not", "may not", "推测", "尚不清楚", "无法排除",
}
STAT_SIGNAL = {"significant", "significantly", "significance", "显著"}

NEGATION = {
    "not", "no", "never", "none", "neither", "nor", "without", "cannot",
    "can not", "fail", "fails", "failed", "unable", "n't", "non",
    "不", "未", "无", "非", "没有", "无法", "不能", "并非", "并不", "尚未",
}
NEGATION_EXCEPTIONS = {"not only", "not merely", "no longer than", "not all"}

CONNECTIVES = {
    "causal": {
        "because", "since", "therefore", "thus", "hence", "consequently",
        "due to", "as a result", "owing to", "leads to", "lead to", "results in",
        "result in", "caused by", "attributable to",
        "因为", "由于", "因此", "所以", "因而", "从而", "导致", "造成",
    },
    "conditional": {
        "if", "unless", "provided that", "in case", "on condition that",
        "如果", "若", "除非", "假如", "一旦",
    },
    "concessive": {
        "although", "though", "even though", "despite", "in spite of", "albeit",
        "while", "whereas",
        "尽管", "虽然", "即使", "即便",
    },
    "contrast": {
        "however", "nevertheless", "nonetheless", "in contrast", "by contrast",
        "on the other hand", "but", "yet",
        "然而", "但是", "但", "相反", "相比之下",
    },
}

# --------------------------------------------------------------------------
# units: one auditable table, applied to both sides of every comparison
# --------------------------------------------------------------------------

UNIT_EQUIVALENCE = {
    "ml": "mL", "ML": "mL",
    "ul": "µL", "uL": "µL", "μL": "µL",
    "ug": "µg", "μg": "µg",
    "um": "µm", "μm": "µm",
    "l": "L",
    "sec": "s", "secs": "s", "second": "s", "seconds": "s",
    "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
    "mins": "min", "minute": "min", "minutes": "min",
    "day": "d", "days": "d",
    "week": "wk", "weeks": "wk",
    "month": "mo", "months": "mo",
    "year": "yr", "years": "yr", "y": "yr",
    "℃": "°C",
    "percent": "%",
    "xg": "×g", "g-force": "×g",
}

CASE_FOLD_UNITS = {
    "mg", "kg", "ng", "pg", "mmol", "mol", "nm", "mm", "cm", "km", "kda", "da",
    "bp", "kb", "hz", "khz", "mhz", "rpm", "pa", "kpa", "mpa", "bar", "v", "mv",
    "ma", "w", "mw", "j", "kj", "cal", "kcal", "psi", "torr", "atm", "ppm",
    "ppb", "nt", "aa", "iu",
}

UNIT_LEXICON = {
    "%", "‰", "mg", "g", "kg", "µg", "ug", "ng", "pg", "mL", "ml", "L", "µL",
    "uL", "dL", "cL", "mM", "µM", "uM", "nM", "pM", "M", "mol", "mmol", "µmol",
    "m", "cm", "mm", "µm", "um", "nm", "km", "s", "ms", "µs", "min", "h", "hr",
    "d", "day", "days", "wk", "week", "weeks", "mo", "month", "months", "yr",
    "y", "year", "years", "K", "°C", "°F", "kDa", "Da", "bp", "kb", "Hz",
    "kHz", "MHz", "rpm", "Pa", "kPa", "MPa", "bar", "V", "mV", "A", "mA",
    "W", "mW", "J", "kJ", "cal", "kcal", "N", "mN", "T", "mT", "psi", "torr",
    "atm", "Ω", "kΩ", "MΩ", "ppm", "ppb", "mol/L", "g/L", "mg/mL", "mg/kg",
    "cells/mL", "copies/mL", "×g", "xg", "nt", "aa", "IU/mL", "CFU/mL",
    "ng/µL", "mmol/L", "µmol/L", "g/dL", "m/s", "km/h", "mL/min", "L/min",
    "W/m2", "kg/m2", "N/m2", "µm2", "mm2", "cm2", "m2", "m3", "cm3",
}

ABBREV = {
    "al", "e.g", "i.e", "cf", "vs", "fig", "figs", "tab", "eq", "eqs", "ref",
    "refs", "sec", "suppl", "approx", "no", "nos", "dr", "prof", "st", "mr",
    "ms", "jr", "sr", "etc", "resp", "ca", "viz", "esp", "min", "max", "vol",
    "pp", "ed", "eds", "dept", "univ", "inc", "ltd", "co", "corp", "u.s",
    "u.k", "a.m", "p.m",
}

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]")
WORD_RE = re.compile(r"[A-Za-z]+(?:['\-][A-Za-z]+)*|\d+(?:[.,]\d+)*|[\u4e00-\u9fff]")

NUM_RE = re.compile(
    r"(?<![\w.])[-−+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w])"
)

# Chinese numerals are only taken when followed by a measure word, so that
# ordinary words such as 一致 / 一些 are not mistaken for quantities.
ZH_MEASURE = ("组", "例", "倍", "个", "只", "名", "位", "项", "次", "条", "份",
              "种", "类", "株", "孔", "年", "月", "天", "周", "小时", "分钟",
              "秒", "克", "毫克", "毫升", "微升", "升", "米", "厘米", "毫米",
              "纳米", "人", "篇", "页", "段", "张", "批")
ZH_NUM_CHARS = "零一二两三四五六七八九十百千万亿"
ZH_NUM_RE = re.compile(
    r"([" + ZH_NUM_CHARS + r"]{1,6})(?:" + "|".join(ZH_MEASURE) + r")")
ZH_PERCENT_RE = re.compile(r"百分之([" + ZH_NUM_CHARS + r"]{1,6})")

CITE_RES = [
    re.compile(r"\[[\d\s,;–\-]+\]"),
    re.compile(
        r"\((?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|and|&)\s*[A-Za-z'\-]*)*)"
        r",?\s*(?:19|20)\d{2}[a-z]?(?:\s*[;,]\s*(?:19|20)\d{2}[a-z]?)*\)"
    ),
    re.compile(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{[^}]*\}"),
    re.compile(r"\\ref\{[^}]*\}"),
    re.compile(r"\\eqref\{[^}]*\}"),
    re.compile(r"\\label\{[^}]*\}"),
]
XREF_RE = re.compile(
    r"(?:Supplementary\s+)?(?:Extended\s+Data\s+)?"
    r"(?:Fig(?:ure)?s?|Tab(?:le)?s?|Eq(?:uation)?s?|Section|Sec|Appendix|Suppl)"
    r"\.?\s*\(?\d+[A-Za-z]?(?:\s*[-–]\s*\d+[A-Za-z]?)?"
    r"|(?:图|表|式|附录)\s*[（(]?\d+",
    re.IGNORECASE,
)
EQUATION_RES = [
    re.compile(r"\$\$[^$]*\$\$"),
    re.compile(r"(?<!\$)\$(?!\$)[^$\n]{1,200}\$(?!\$)"),
    re.compile(r"\\\([^)]*\\\)"),
    re.compile(r"\\\[[^\]]*\\\]"),
    re.compile(r"\\begin\{(?:equation|align|eqnarray|gather)\*?\}.*?"
               r"\\end\{(?:equation|align|eqnarray|gather)\*?\}", re.S),
]


# --------------------------------------------------------------------------
# io helpers
# --------------------------------------------------------------------------

def read_text(path: str) -> tuple[str, str]:
    """Read a text file, returning (text, encoding_used)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def load_json(path: str, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def dump_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------
# segmentation
# --------------------------------------------------------------------------

def split_sentences(text: str) -> list[tuple[int, int]]:
    """Split into sentence spans (char offsets into `text`)."""
    if not text.strip():
        return []
    spans: list[tuple[int, int]] = []
    n = len(text)
    start = 0
    i = 0
    while i < n:
        ch = text[i]
        if ch in "。！？；":
            end = i + 1
            while end < n and text[end] in "\"'”’)）":
                end += 1
            spans.append((start, end))
            start = end
            i = end
            continue
        if ch in ".!?":
            nxt = text[i + 1] if i + 1 < n else ""
            boundary = nxt == "" or nxt.isspace() or nxt in "\"'”’)]}）】"
            if boundary and ch == ".":
                if i > 0 and text[i - 1].isdigit() and nxt.isdigit():
                    i += 1
                    continue
                m = re.search(r"([A-Za-z][A-Za-z.\-]*)$", text[start:i])
                if m:
                    w = m.group(1).lower().rstrip(".")
                    if w in ABBREV or len(w) == 1:
                        i += 1
                        continue
            if boundary:
                end = i + 1
                while end < n and text[end] in "\"'”’)）":
                    end += 1
                spans.append((start, end))
                start = end
                i = end
                continue
        i += 1
    if start < n:
        spans.append((start, n))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def classify_block(block: str, in_refs: bool = False) -> tuple[str, int]:
    s = block.lstrip()
    m = re.match(r"^(#{1,6})\s+", s)
    if m:
        return "heading", len(m.group(1))
    m = re.match(r"^\\(?:(sub)*section|chapter|part|paragraph)\*?\{", s)
    if m:
        return "heading", 1 + (len(m.group(1) or "") // 3)
    if in_refs:
        return "reference", 0
    if re.match(r"^[|｜].*[|｜]\s*$", s.rstrip()):
        return "table", 0
    if re.match(r"^(?:[-*+]|\d+[.)])\s+", s):
        return "list_item", 0
    if re.match(r"^(?:Figure|Fig\.|Table|图|表)\s*\d", s, re.I):
        return "caption", 0
    if re.match(r"^\\caption\{", s):
        return "caption", 0
    if s.startswith("$$") or s.startswith("\\begin{") or s.startswith("\\["):
        return "equation", 0
    return "paragraph", 0


def segment(text: str, source_name: str = "input") -> dict:
    """Split text into blocks (paragraph-level units), each with sentence spans.

    LaTeX environments (`\\begin{...}` .. `\\end{...}`) are kept as one block so
    that a display equation or a table float is never cut in half.
    """
    # normalise line endings so a CRLF source and an LF model output compare equal
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    blocks: list[dict] = []
    buf: list[str] = []
    buf_start = 0
    pos = 0
    in_refs = False
    section = ""
    env = None

    def flush(end_pos: int):
        nonlocal buf
        if not buf:
            return
        raw = "".join(buf)
        if raw.strip():
            btype, level = classify_block(raw, in_refs)
            b = {
                "block": btype,
                "level": level,
                "section": section,
                "char_start": buf_start,
                "char_end": end_pos,
                "text": raw,
                "sentences": [],
            }
            for s, e in split_sentences(raw):
                b["sentences"].append({
                    "sid": f"S-{len(b['sentences']) + 1:02d}",
                    "char_start": s,
                    "char_end": e,
                    "text": raw[s:e],
                })
            blocks.append(b)
        buf = []

    for line in lines:
        line_start = pos
        pos += len(line) + 1
        stripped = line.strip()

        # inside a LaTeX environment: accumulate verbatim until \end{...}
        if env is not None:
            buf.append(line + "\n")
            if re.match(r"^\s*\\end\{" + re.escape(env) + r"\}", line):
                flush(pos)
                buf_start = pos
                env = None
            continue
        m_env = re.match(r"^\s*\\begin\{([^}]+)\}", line)
        if m_env:
            flush(line_start)
            buf_start = line_start
            env = m_env.group(1)
            buf.append(line + "\n")
            if re.search(r"\\end\{" + re.escape(env) + r"\}", line):
                flush(pos)
                buf_start = pos
                env = None
            continue

        if not stripped:
            flush(line_start)
            buf_start = pos
            continue
        m_md = re.match(r"^(#{1,6})\s+(.*)", stripped)
        m_tex = re.match(r"^\\(?:(?:sub)*section|chapter|part|paragraph)\*?\{(.+?)\}",
                         stripped)
        if m_md or m_tex:
            flush(line_start)
            buf_start = line_start
            title = (m_md.group(2) if m_md else m_tex.group(1)).strip()
            if re.search(r"reference|bibliograph|参考文献", title, re.I):
                in_refs = True
            section = title
            buf.append(line + "\n")
            flush(pos)          # a heading is always its own unit
            buf_start = pos
            continue
        if stripped.startswith(("|", "｜")) and stripped.endswith(("|", "｜")):
            flush(line_start)
            buf_start = line_start
            if not re.fullmatch(r"[|\s:\-—－]+", stripped):
                buf.append(line + "\n")   # one table row = one unit
                flush(pos)
            buf_start = pos
            continue
        if not buf:
            buf_start = line_start
        buf.append(line + "\n")
    flush(pos)

    for idx, b in enumerate(blocks, 1):
        b["unit_id"] = f"U-{idx:04d}"
        b["order"] = idx
    return {
        "source": source_name,
        "lang": detect_lang(text),
        "char_count": len(text),
        "unit_count": len(blocks),
        "units": blocks,
    }


def detect_lang(text: str) -> str:
    cjk = len(CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    total = cjk + latin
    if total == 0:
        return "unknown"
    if cjk / total > 0.3:
        return "zh"
    if latin / total > 0.7:
        return "en"
    return "mixed"


# --------------------------------------------------------------------------
# numbers and units
# --------------------------------------------------------------------------

def _norm_num(tok: str) -> str:
    t = tok.replace("−", "-").replace("–", "-").replace(",", "")
    if t.startswith("+"):
        t = t[1:]
    if re.fullmatch(r"-?\d+\.0+", t):
        t = t.rstrip("0").rstrip(".")
    return t


def _mask(text: str, rxs) -> str:
    """Blank out spans matched by rxs so their digits are not double-counted."""
    chars = list(text)
    for rx in rxs:
        for m in rx.finditer(text):
            for i in range(m.start(), m.end()):
                chars[i] = " "
    return "".join(chars)


def _numeric_view(text: str) -> str:
    """Numbers inside citations / cross-refs / equations are governed by their
    own guards, so they are masked out of the plain-number multiset."""
    return _mask(text, CITE_RES + [XREF_RE] + EQUATION_RES)


ZH_MEASURE_UNIT = {
    "小时": "h", "分钟": "min", "秒": "s", "天": "d", "周": "wk", "年": "yr",
    "月": "mo", "毫升": "mL", "微升": "µL", "升": "L", "毫克": "mg", "克": "g",
    "米": "m", "厘米": "cm", "毫米": "mm", "纳米": "nm", "倍": "fold",
}


def _zh_value(s: str):
    digits = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}
    total, section, num = 0, 0, 0
    for ch in s:
        if ch in digits:
            num = digits[ch]
        elif ch in units:
            u = units[ch]
            if u >= 10000:
                section = (section + num) * u
                total += section
                section = 0
            else:
                section += (num or 1) * u
            num = 0
        else:
            return None
    return total + section + num


def _cjk_suffix(text: str, end: int) -> str:
    tail = text[end:end + 3]
    for mw in sorted(ZH_MEASURE, key=len, reverse=True):
        if tail.lstrip().startswith(mw):
            return mw
    return ""


def _is_exponent_tail(text: str, start: int) -> bool:
    """True when the digit at `start` is the `-1` of a unit exponent (mg ml-1)."""
    if start >= 2 and text[start - 1] in "-−":
        return text[start - 2].isalpha()
    return False


def canon_unit(unit: str) -> str:
    """Fold equivalent unit spellings. This table is the only place that decides
    equivalence, so it can be audited (see references/unit-equivalence.md)."""
    u = unit.replace("μ", "µ").strip()
    if u in UNIT_EQUIVALENCE:
        return UNIT_EQUIVALENCE[u]
    m = re.fullmatch(r"([A-Za-zµ]+)\s*([A-Za-zµ]+)-1", u)
    if m:
        return _lex_case(f"{m.group(1)}/{m.group(2)}")
    if "/" in u:
        return _lex_case(u)
    low = u.lower()
    if len(u) > 1 and low in CASE_FOLD_UNITS:
        for cand in (u, low, low.capitalize()):
            if cand in UNIT_LEXICON:
                return cand
        return low
    return u


def _lex_case(u: str) -> str:
    """Restore the canonical spelling of a compound unit from the lexicon."""
    if u in UNIT_LEXICON:
        return u
    low = u.lower()
    for cand in UNIT_LEXICON:
        if cand.lower() == low:
            return cand
    return u


def extract_numbers(text: str) -> list[str]:
    """Numeric values only, from Arabic digits and Chinese numerals.

    The measure word is deliberately *not* attached: in a bilingual pair the
    Chinese side naturally writes `12 名` where the English side writes `12`, and
    that must not read as a changed number. Measure-word changes are a wording
    matter and show up in the change log; unit changes are caught by
    `extract_quantities`.
    """
    out = []
    view = _numeric_view(text)
    for m in NUM_RE.finditer(view):
        if _is_exponent_tail(text, m.start()):
            continue
        out.append(_norm_num(m.group(0)))
    for m in ZH_NUM_RE.finditer(view):
        v = _zh_value(m.group(1))
        if v is not None:
            out.append(str(v))
    for m in ZH_PERCENT_RE.finditer(view):
        v = _zh_value(m.group(1))
        if v is not None:
            out.append(f"{v}%")
    return out


def extract_quantities(text: str) -> list[str]:
    """Value + canonical unit, so `24 h` and `24 小时` compare equal."""
    view = _numeric_view(text)
    out = []
    for m in NUM_RE.finditer(view):
        if _is_exponent_tail(text, m.start()):
            continue
        val = _norm_num(m.group(0))
        tail = text[m.end(): m.end() + 16]
        um = re.match(
            r"\s*([A-Za-zµμ°Ω%‰][A-Za-zµμ°Ω%‰0-9/·^.\-]*)"
            r"(?:\s+([A-Za-zµμ]+)-1)?", tail)
        unit = ""
        if um:
            cand = um.group(1).rstrip(".")
            if um.group(2):
                cand = f"{cand}/{um.group(2)}"
            cu = canon_unit(cand)
            if cand in UNIT_LEXICON or cu in UNIT_LEXICON or "/" in cu:
                unit = cu
        if not unit:
            suffix = _cjk_suffix(text, m.end())
            unit = ZH_MEASURE_UNIT.get(suffix, "")
        out.append(f"{val}{unit}")
    for m in ZH_NUM_RE.finditer(view):
        v = _zh_value(m.group(1))
        if v is None:
            continue
        suffix = m.group(0)[len(m.group(1)):]
        unit = ZH_MEASURE_UNIT.get(suffix, "")
        out.append(f"{v}{unit}")
    return out


def extract_citations(text: str) -> list[str]:
    found = []
    for rx in CITE_RES:
        for m in rx.finditer(text):
            found.append(norm_text(m.group(0)).replace(" ", ""))
    return found


def extract_xrefs(text: str) -> list[str]:
    out = []
    for m in XREF_RE.finditer(text):
        s = m.group(0).lower().replace(".", "").replace(" ", "")
        s = s.replace("figure", "fig").replace("figures", "figs")
        s = s.replace("table", "tab").replace("tables", "tabs")
        s = s.replace("equation", "eq").replace("equations", "eqs")
        out.append(s)
    return out


def extract_equations(text: str) -> list[str]:
    out = []
    for rx in EQUATION_RES:
        for m in rx.finditer(text):
            out.append(re.sub(r"\s+", "", m.group(0)))
    return out


def _lex_hits(text: str, lexicon: set[str]) -> list[str]:
    low = " " + re.sub(r"\s+", " ", text.lower()) + " "
    hits = []
    for cue in lexicon:
        if cue.isascii():
            if re.search(r"(?<![a-z])" + re.escape(cue) + r"(?![a-z])", low):
                hits.append(cue)
        elif cue in low:
            hits.append(cue)
    return sorted(set(hits))


def hedge_profile(text: str) -> dict:
    return {
        "strong": _lex_hits(text, STRONG_HEDGE),
        "moderate": _lex_hits(text, MODERATE_HEDGE),
        "weak": _lex_hits(text, WEAK_HEDGE),
        "stat": _lex_hits(text, STAT_SIGNAL),
    }


def negation_hits(text: str) -> list[str]:
    low = " " + re.sub(r"\s+", " ", text.lower()) + " "
    for exc in NEGATION_EXCEPTIONS:
        low = low.replace(" " + exc + " ", " ")
    hits = []
    for cue in NEGATION:
        pat = re.escape(cue)
        if cue.isascii():
            pat = r"(?<![a-z])" + pat + r"(?![a-z])"
        if re.search(pat, low):
            hits.append(cue)
    return sorted(set(hits))


def connective_hits(text: str) -> dict:
    return {k: _lex_hits(text, v) for k, v in CONNECTIVES.items()}


def find_terms(text: str, glossary: list[dict]) -> list[dict]:
    hits = []
    low = text.lower()
    for g in glossary:
        src = g.get("source", "")
        if not src:
            continue
        forms = [src] + list(g.get("aliases") or [])
        cs = bool(g.get("case_sensitive"))
        hay = text if cs else low
        for f in forms:
            needle = f if cs else f.lower()
            if needle and needle in hay:
                hits.append({"glossary_id": g.get("id", src), "form": f,
                             "source": src, "target": g.get("target", ""),
                             "locked": bool(g.get("locked", True))})
                break
    return hits


def extract_guards(text: str, glossary: list[dict] | None = None) -> dict:
    glossary = glossary or []
    return {
        "numbers": extract_numbers(text),
        "quantities": extract_quantities(text),
        "citations": extract_citations(text),
        "xrefs": extract_xrefs(text),
        "equations": extract_equations(text),
        "hedges": hedge_profile(text),
        "negations": negation_hits(text),
        "connectives": connective_hits(text),
        "terms": find_terms(text, glossary),
    }


# --------------------------------------------------------------------------
# diff / similarity / sentence pairing
# --------------------------------------------------------------------------

def tokens(text: str) -> list[str]:
    return WORD_RE.findall(text)


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()


def word_diff(src: str, edt: str) -> list[dict]:
    ta, tb = tokens(src), tokens(edt)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append({
            "op": tag,
            "src": " ".join(ta[i1:i2]),
            "edt": " ".join(tb[j1:j2]),
            "src_tokens": ta[i1:i2],
            "edt_tokens": tb[j1:j2],
        })
    return out


def pair_sentences(src_sents: list[str], edt_sents: list[str],
                   threshold: float = 0.34) -> dict:
    """Greedy sentence pairing by token similarity.

    Returns matched index pairs, unmatched indices on both sides and a
    `reliable` flag. Callers must fall back to unit-level checks (and say so)
    when `reliable` is False - never force a pass.
    """
    if not src_sents and not edt_sents:
        return {"pairs": [], "unmatched_src": [], "unmatched_edt": [],
                "reliable": True, "coverage": 1.0}
    if len(src_sents) == len(edt_sents):
        pairs = [(i, i) for i in range(len(src_sents))]
        cov = 1.0
    else:
        cand = []
        for i, s in enumerate(src_sents):
            for j, e in enumerate(edt_sents):
                cand.append((similarity(s, e), i, j))
        cand.sort(reverse=True)
        used_s, used_e, pairs = set(), set(), []
        for score, i, j in cand:
            if score < threshold:
                break
            if i in used_s or j in used_e:
                continue
            used_s.add(i)
            used_e.add(j)
            pairs.append((i, j))
        pairs.sort()
        cov = len(pairs) / max(1, max(len(src_sents), len(edt_sents)))
    matched_s = {i for i, _ in pairs}
    matched_e = {j for _, j in pairs}
    unmatched_src = [i for i in range(len(src_sents)) if i not in matched_s]
    unmatched_edt = [j for j in range(len(edt_sents)) if j not in matched_e]
    reliable = cov >= 0.6
    return {"pairs": pairs, "unmatched_src": unmatched_src,
            "unmatched_edt": unmatched_edt, "reliable": reliable,
            "coverage": round(cov, 3)}


def multiset_diff(src: list[str], edt: list[str]) -> dict:
    from collections import Counter
    cs, ce = Counter(src), Counter(edt)
    return {
        "missing": sorted((cs - ce).elements()),
        "added": sorted((ce - cs).elements()),
    }


def cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    return len(CJK_RE.findall(text)) / max(1, len(text))


def eprint(*a):
    print(*a, file=sys.stderr)
