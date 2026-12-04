"""ck_norm.py -- 文本/字段规范化工具（纯标准库）。

设计原则：
1. 规范化只用于"比较"，不用于"输出"。原始值永远单独保留。
2. 任何猜测性补全都不在这里做，只做确定性的字符串变换。
"""
import re
import unicodedata
from difflib import SequenceMatcher

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

# ---------------------------------------------------------------- 基础


def nfkc(s):
    return unicodedata.normalize("NFKC", s or "")


def has_cjk(s):
    return bool(CJK_RE.search(s or ""))


def collapse_ws(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u00a0", " ")).strip()


_LATEX_SIMPLE = [
    (re.compile(r"\\(?:emph|textit|textbf|textsc|textrm|textsf|texttt|mbox|text)\s*\{([^{}]*)\}"), r"\1"),
    (re.compile(r"\\(?:url|href)\s*\{([^{}]*)\}"), r"\1"),
    (re.compile(r"\\[a-zA-Z]+\s*"), ""),
    (re.compile(r"[{}$]"), ""),
]


def strip_latex(s):
    """去掉常见的 LaTeX 装饰，保留文字内容。不处理嵌套过深的宏。"""
    out = s or ""
    for _ in range(3):  # 迭代几次以吃掉简单的嵌套
        prev = out
        for pat, rep in _LATEX_SIMPLE:
            out = pat.sub(rep, out)
        if out == prev:
            break
    out = out.replace("~", " ").replace("\\&", "&").replace("\\%", "%")
    out = out.replace("\\_", "_").replace("\\#", "#")
    return collapse_ws(out)


_ESC = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_"}


def escape_latex(s):
    return "".join(_ESC.get(ch, ch) for ch in (s or ""))


# ---------------------------------------------------------------- DOI / URL

DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9<>]+")


def norm_doi(s):
    """返回规范化 DOI（小写、无前缀），非法则返回 ''。"""
    if not s:
        return ""
    t = nfkc(s).strip()
    t = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*|https?://doi\.org/)", "", t, flags=re.I)
    t = t.strip().rstrip(".,;)]}").strip()
    m = DOI_RE.search(t)
    if not m:
        return ""
    return m.group(0).lower()


def is_valid_doi(s):
    d = norm_doi(s)
    return bool(d) and d == (s or "").strip().lower().replace("https://doi.org/", "")


# ---------------------------------------------------------------- 标题


_PUNCT = "\\u2000-\\u206f\\u2e00-\\u2e7f!-/:-@\\[-`{-~"


def norm_title(s, keep_subtitle=True):
    t = strip_latex(nfkc(s)).lower()
    t = re.sub(r"<[^>]{1,20}>", " ", t)  # 去 HTML 标签
    if not keep_subtitle:
        t = re.split(r"[:：]\s*", t, maxsplit=1)[0]
    t = re.sub(r"[%s]" % _PUNCT, " ", t)
    t = re.sub(r"[·・—–－_]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def core_title(s):
    """去掉副标题后的主标题，用于容错匹配。"""
    return norm_title(s, keep_subtitle=False)


def title_tokens(s):
    return [w for w in norm_title(s).split() if len(w) > 1 or has_cjk(w)]


def sim(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def token_jaccard(a_tokens, b_tokens):
    a, b = set(a_tokens), set(b_tokens)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ---------------------------------------------------------------- 作者


_AND_RE = re.compile(r"\s+and\s+", re.I)
_ETAL = {"others", "et al", "et al.", "等", "等人"}


def split_authors(raw):
    """把 BibTeX 的 author 字段切成个人名字符串列表。"""
    if not raw:
        return []
    t = strip_latex(raw)
    parts = _AND_RE.split(t)
    out = []
    for p in parts:
        p = collapse_ws(p).strip(" ,;")
        if p:
            out.append(p)
    return out


def author_obj(name):
    """粗略解析单个人名 -> {family, given, raw}。中文名不做姓/名切分。"""
    raw = collapse_ws(name)
    if has_cjk(raw):
        return {"family": raw, "given": "", "raw": raw, "cjk": True}
    if "," in raw:
        fam, giv = raw.split(",", 1)
        return {"family": collapse_ws(fam), "given": collapse_ws(giv), "raw": raw, "cjk": False}
    toks = raw.split()
    if len(toks) == 1:
        return {"family": raw, "given": "", "raw": raw, "cjk": False}
    return {"family": toks[-1], "given": " ".join(toks[:-1]), "raw": raw, "cjk": False}


def author_keys(raw):
    """比较用的作者键：姓的小写字母形式（中文取全名）。"""
    keys = []
    for n in split_authors(raw):
        o = author_obj(n)
        k = re.sub(r"[^a-z\u4e00-\u9fff]", "", o["family"].lower())
        if k:
            keys.append(k)
    return keys


def first_author_key(raw):
    ks = author_keys(raw)
    return ks[0] if ks else ""


def author_overlap(a_raw, b_raw):
    a, b = set(author_keys(a_raw)), set(author_keys(b_raw))
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def fmt_authors_gbt(author_raw, maxn=3, lang="en"):
    """GB/T 7714-2015：≤3 全列；>3 列前 3 加“,等”/“, et al.”。西文姓前名后、名用缩写不加点。"""
    names = split_authors(author_raw)
    if not names:
        return ""
    more = len(names) > maxn
    names = names[:maxn]
    out = []
    for n in names:
        o = author_obj(n)
        if o["cjk"]:
            out.append(o["family"])
            continue
        fam = o["family"].upper()
        initials = " ".join(w[0].upper() for w in re.split(r"[\s.\-]+", o["given"]) if w)
        out.append(f"{fam} {initials}".strip())
    s = ", ".join(out)
    if more:
        s += "，等" if lang == "zh" else ", et al"
    return s


def fmt_authors_apa(author_raw, maxn=20):
    names = split_authors(author_raw)
    if not names:
        return ""
    parts = []
    for n in names[:maxn]:
        o = author_obj(n)
        if o["cjk"]:
            parts.append(o["family"])
            continue
        fam = o["family"]
        giv = " ".join(
            (w[0].upper() + ".") for w in re.split(r"[\s.\-]+", o["given"]) if w
        )
        parts.append(f"{fam}, {giv}".strip().rstrip(","))
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]}, & {parts[1]}"
    return ", ".join(parts[:-1]) + ", & " + parts[-1]


# ---------------------------------------------------------------- 年份 / 页码

YEAR_RE = re.compile(r"(?<!\d)(1[5-9]\d{2}|20\d{2}|21\d{2})(?!\d)")
YEAR_ANY = re.compile(r"(?<!\d)(\d{4})(?!\d)")


def year_of(*vals):
    for v in vals:
        if not v:
            continue
        m = YEAR_RE.search(str(v))
        if m:
            return int(m.group(1))
    # 兜底：任意四位数字（用于检出 3000 这类异常年份，再由 YEAR_SUSPECT 报告）
    for v in vals:
        if not v:
            continue
        m = YEAR_ANY.search(str(v))
        if m:
            return int(m.group(1))
    return None


def year_suffix(*vals):
    for v in vals:
        if not v:
            continue
        m = re.search(r"(1[5-9]\d{2}|20\d{2})([a-z])\b", str(v))
        if m:
            return m.group(2)
    return ""


def norm_pages(s):
    """'45--67' / '45–67' / '45-67' -> '45-67'；单页原样。"""
    if not s:
        return ""
    t = nfkc(s).replace("–", "-").replace("—", "-").replace("−", "-")
    t = re.sub(r"-{2,}", "-", t)
    t = re.sub(r"\s*-\s*", "-", t).strip(" .")
    return t


def page_range(s):
    p = norm_pages(s)
    m = re.match(r"^([A-Za-z]?\d+)\s*-\s*([A-Za-z]?\d+)$", p)
    if not m:
        return None
    try:
        return int(re.sub(r"\D", "", m.group(1))), int(re.sub(r"\D", "", m.group(2)))
    except ValueError:
        return None


# ---------------------------------------------------------------- 语言判定


_MOJI_RE = re.compile(r"(\ufffd|锟斤拷|ï¿½|â€|Ã¤|Ã¶|Ã¼|Ã\u00a0)")


def looks_mojibake(text, limit=4000):
    """替换符或典型 UTF-8/GBK 互转乱码出现即判定编码可疑。"""
    if not text:
        return False
    head = text[:limit]
    hits = len(_MOJI_RE.findall(head))
    return hits >= 3 or "\ufffd" in head


def looks_chinese(text):
    if not text:
        return False
    cjk = len(CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return cjk >= 2 and cjk * 2 >= latin


# ---------------------------------------------------------------- 文件


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_text(path, text):
    import os

    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
