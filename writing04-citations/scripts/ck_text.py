"""ck_text.py -- 从稿件正文里定位引用、从文末列表里抽出条目、按新编号重写。

只做"定位与替换"，不做语义判断；语义判断交给 verify 模块并标注为需人工确认。
"""
import re

from ck_norm import collapse_ws

# ---------------------------------------------------------------- 格式判定

LATEX_HINT = re.compile(r"\\(?:documentclass|begin\{document\}|cite[a-z]*\{|section\{|usepackage)")


def detect_format(text, path=""):
    p = (path or "").lower()
    if p.endswith(".tex") or p.endswith(".ltx"):
        return "latex"
    if p.endswith(".md") or p.endswith(".markdown"):
        return "markdown"
    head = text[:4000]
    if LATEX_HINT.search(head):
        return "latex"
    if re.search(r"^#{1,3}\s+\S", text, re.M):
        return "markdown"
    return "text"


# ---------------------------------------------------------------- 句子/段落


_SENT_END = re.compile(r"(?<=[。！？；!?;])|(?<=[.])\s+(?=[A-Z\u4e00-\u9fff（(])|(?<=\n)")


def sentence_spans(text):
    spans, start = [], 0
    for m in _SENT_END.finditer(text):
        end = m.end()
        if end <= start:
            continue
        spans.append((start, end))
        start = end
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def paragraph_spans(text):
    """按空行切段落，返回 [(start, end)]。"""
    spans, pos = [], 0
    for m in re.finditer(r"\n[ \t]*\n", text):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    return [(a, b) for a, b in spans if text[a:b].strip()]


def sentence_at(text, pos):
    for a, b in sentence_spans(text):
        if a <= pos < b:
            return collapse_ws(text[a:b])
    return ""


def para_index_at(text, pos):
    return text.count("\n\n", 0, pos)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


# ---------------------------------------------------------------- 引用定位

CITE_LATEX = re.compile(
    r"\\(?P<cmd>cite[a-zA-Z]*|parencite|textcite|autocite|footcite|smartcite|supercite|nocite)"
    r"\s*(?:\[[^\]]{0,80}\]\s*){0,2}\{(?P<keys>[^}]{1,400})\}"
)
NUMERIC = re.compile(r"[\[［]\s*(?P<inner>\d{1,4}(?:\s*[,，、;；\-–—~]\s*\d{1,4})*)\s*[\]］]")
NUM_SUP = re.compile(r"\^\{\s*[\[［]\s*(?P<inner>\d{1,4}(?:\s*[,，、\-–—]\s*\d{1,4})*)\s*[\]］]\s*\}")
AY_PAREN = re.compile(
    r"[\(（]\s*(?P<who>[^()（）]{2,90}?)\s*[,，]\s*(?P<year>(?:1[5-9]|20)\d{2}[a-z]?)"
    r"(?:\s*[,，]\s*(?:pp?\.?|页)\s*[\d\-–—]+)?\s*[\)）]"
)
AY_TEXT = re.compile(
    r"(?P<who>(?:[A-Z][\w'\-]+(?:\s+(?:et\s+al\.?|and|&)\s+[A-Z][\w'\-]+)?|[\u4e00-\u9fff]{2,4}(?:等)?))"
    r"\s*[\(（]\s*(?P<year>(?:1[5-9]|20)\d{2}[a-z]?)\s*[\)）]"
)
FN_REF = re.compile(r"\[\^(?P<key>[\w\-]{1,40})\]")

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "these", "those", "study",
    "results", "table", "figure", "section", "chapter", "eq", "equation", "see",
    "fig", "tab", "p", "pp", "vol", "no", "ed", "eds", "et", "al",
}


def parse_num_list(inner):
    """'1,2,5-7' -> [1,2,5,6,7]；保留展开能力。"""
    nums = []
    for part in re.split(r"\s*[,，、;；]\s*", inner.strip()):
        if not part:
            continue
        m = re.match(r"^(\d{1,4})\s*[\-–—~]\s*(\d{1,4})$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b and b - a <= 200:
                nums.extend(range(a, b + 1))
            else:
                nums.append(a)
        elif part.isdigit():
            nums.append(int(part))
    return nums


def compress_nums(nums, range_min=3, dash="–"):
    """[1,2,3,5] -> '1–3, 5'；连续 >= range_min 才压缩。"""
    if not nums:
        return ""
    uniq = sorted(set(nums))
    runs, cur = [], [uniq[0]]
    for x in uniq[1:]:
        if x == cur[-1] + 1:
            cur.append(x)
        else:
            runs.append(cur)
            cur = [x]
    runs.append(cur)
    parts = []
    for r in runs:
        if len(r) >= range_min:
            parts.append(f"{r[0]}{dash}{r[-1]}")
        else:
            parts.extend(str(x) for x in r)
    return ", ".join(parts)


def extract_citations(text, fmt=None):
    """返回按位置排序的引用列表。每个元素是 dict。"""
    fmt = fmt or detect_format(text)
    cites = []
    used = []

    def free(a, b):
        for x, y in used:
            if a < y and x < b:
                return False
        return True

    if fmt == "latex":
        for m in CITE_LATEX.finditer(text):
            keys = [k.strip() for k in m.group("keys").split(",") if k.strip()]
            if m.group("cmd") == "nocite":
                continue
            cites.append({
                "kind": "latex_cite", "raw": m.group(0), "start": m.start(), "end": m.end(),
                "labels": keys, "label_kind": "key", "cmd": m.group("cmd"),
                "line": line_of(text, m.start()), "sentence": sentence_at(text, m.start()),
            })
            used.append((m.start(), m.end()))

    for m in NUM_SUP.finditer(text):
        if not free(m.start(), m.end()):
            continue
        nums = parse_num_list(m.group("inner"))
        cites.append({
            "kind": "numeric_sup", "raw": m.group(0), "start": m.start(), "end": m.end(),
            "labels": nums, "label_kind": "num", "line": line_of(text, m.start()),
            "sentence": sentence_at(text, m.start()),
        })
        used.append((m.start(), m.end()))

    for m in NUMERIC.finditer(text):
        if not free(m.start(), m.end()):
            continue
        nums = parse_num_list(m.group("inner"))
        if not nums:
            continue
        cites.append({
            "kind": "numeric", "raw": m.group(0), "start": m.start(), "end": m.end(),
            "labels": nums, "label_kind": "num", "line": line_of(text, m.start()),
            "sentence": sentence_at(text, m.start()),
        })
        used.append((m.start(), m.end()))

    for m in AY_PAREN.finditer(text):
        if not free(m.start(), m.end()):
            continue
        who = collapse_ws(m.group("who"))
        if _looks_like_heading(who):
            continue
        cites.append({
            "kind": "author_year", "raw": m.group(0), "start": m.start(), "end": m.end(),
            "labels": [f"{who}|{m.group('year')}"], "label_kind": "authoryear",
            "who": who, "year": m.group("year"), "line": line_of(text, m.start()),
            "sentence": sentence_at(text, m.start()),
        })
        used.append((m.start(), m.end()))

    for m in AY_TEXT.finditer(text):
        if not free(m.start(), m.end()):
            continue
        who = collapse_ws(m.group("who"))
        cites.append({
            "kind": "author_year_text", "raw": m.group(0), "start": m.start(), "end": m.end(),
            "labels": [f"{who}|{m.group('year')}"], "label_kind": "authoryear",
            "who": who, "year": m.group("year"), "line": line_of(text, m.start()),
            "sentence": sentence_at(text, m.start()),
        })
        used.append((m.start(), m.end()))

    for m in FN_REF.finditer(text):
        if not free(m.start(), m.end()):
            continue
        cites.append({
            "kind": "footnote", "raw": m.group(0), "start": m.start(), "end": m.end(),
            "labels": [m.group("key")], "label_kind": "key",
            "line": line_of(text, m.start()), "sentence": sentence_at(text, m.start()),
        })

    cites.sort(key=lambda c: c["start"])
    return cites


def _looks_like_heading(s):
    return bool(re.fullmatch(r"(?:19|20)\d{2}", s)) or len(s) > 60


# ---------------------------------------------------------------- 文末列表

HEAD_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?\s*(?:\\[a-zA-Z]+\*?\s*\{)?\s*"
    r"(references?|bibliography|works\s+cited|literature\s+cited|"
    r"参考文献|引用文献|参考资料|文献列表)\s*\}?\s*(?:\*\*)?\s*[:：]?\s*$",
    re.I,
)
BIBENV_RE = re.compile(r"\\begin\{thebibliography\}")
ITEM_NUM = re.compile(r"^\s*(?:[\[［](?P<n1>\d{1,4})[\]］]|(?P<n2>\d{1,4})[.)、])\s+")
ITEM_BULLET = re.compile(r"^\s*[-*+]\s+")


def find_reference_section(text):
    """返回 (start, end, line)；找不到返回 None。"""
    lines = text.splitlines(keepends=True)
    pos, starts = 0, []
    for ln in lines:
        starts.append(pos)
        pos += len(ln)
    starts.append(pos)
    for i, ln in enumerate(lines):
        if HEAD_RE.match(ln.rstrip("\n")):
            return starts[i], len(text), i + 1
    m = BIBENV_RE.search(text)
    if m:
        return m.start(), len(text), line_of(text, m.start())
    return None


def extract_reference_items(text, span=None):
    """解析文末列表，返回 [{label, num, raw, start, end, line}]。"""
    span = span or find_reference_section(text)
    if not span:
        return []
    s, e, _ = span if len(span) == 3 else (span[0], span[1], 0)
    block = text[s:e]
    items = []
    # 按条目起始行切块（数字编号优先）
    entries = []
    cur = None
    offset = 0
    for ln in block.splitlines(keepends=True):
        m = ITEM_NUM.match(ln)
        if m:
            if cur:
                entries.append(cur)
            num = int(m.group("n1") or m.group("n2"))
            cur = {"num": num, "start": s + offset, "buf": [ln[m.end():]]}
        elif cur is not None and ln.strip():
            cur["buf"].append(ln)
        elif not ln.strip() and cur:
            entries.append(cur)
            cur = None
        offset += len(ln)
    if cur:
        entries.append(cur)

    if not entries:
        # 无编号：按空行分段
        for para in re.split(r"\n\s*\n", block):
            if para.strip():
                st = text.find(para, s)
                entries.append({"num": None, "start": st, "buf": [para]})

    for it in entries:
        raw = collapse_ws("".join(it["buf"]))
        raw = re.sub(r"^\s*[-*+]\s+", "", raw)
        if len(raw) < 8:
            continue
        items.append({
            "num": it["num"], "raw": raw, "start": it["start"],
            "end": it["start"] + len(raw), "line": line_of(text, it["start"]),
        })
    return items


# ---------------------------------------------------------------- 列表条目 -> 字段

DOI_IN_TEXT = re.compile(r"(?:doi:\s*|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[^\s,;\]\)]+)", re.I)
YEAR_IN_TEXT = re.compile(r"(?<!\d)((?:1[5-9]|20)\d{2})([a-z]?)(?!\d)")


def parse_reference_string(raw):
    """把一条人写的参考文献串解析成粗字段。只做高置信切分，其余留空。"""
    s = collapse_ws(raw)
    s = re.sub(r"^[\[［]\d{1,4}[\]］]\s*", "", s)
    s = re.sub(r"^\d{1,4}[.)、]\s*", "", s)
    out = {"raw": s}
    m = DOI_IN_TEXT.search(s)
    if m:
        out["doi"] = m.group(1).rstrip(".")
    ym = YEAR_IN_TEXT.search(s)
    if ym:
        out["year"] = ym.group(1)
        if ym.group(2):
            out["year_suffix"] = ym.group(2)
    # 页码：数字-数字 出现在年份之后
    pm = re.search(r"(\d{1,6})\s*[\-–—]\s*(\d{1,6})", s[ym.end():] if ym else s)
    if pm:
        out["pages"] = f"{pm.group(1)}-{pm.group(2)}"
    # 卷(期)
    vm = re.search(r"(?:^|[,，\s])(\d{1,4})\s*[\(（](\d{1,3})[\)）]", s)
    if vm:
        out["volume"] = vm.group(1)
        out["number"] = vm.group(2)
    # 文献类型标识
    tm = re.search(r"\[(J|M|C|D|R|S|P|N|A|G|Z|EB/OL|DB/OL|J/OL|M/OL)\]", s)
    if tm:
        out["gbt_type"] = tm.group(1)
    # 作者段：第一个句点前
    head = re.split(r"[.。]\s*", s, maxsplit=1)[0]
    if head and len(head) < 200:
        out["author_guess"] = head
    # 标题段：第一个句点到第二个句点
    parts = re.split(r"[.。]\s*", s)
    if len(parts) >= 2:
        out["title_guess"] = re.sub(
            r"\[\s*(?:J|M|C|D|R|S|P|N|A|G|Z|EB/OL|DB/OL|J/OL|M/OL|CP/DK)\s*\]", "", parts[1]).strip()
    if len(parts) >= 3:
        out["venue_guess"] = parts[2]
    return out


# ---------------------------------------------------------------- 重写正文

def rewrite_numbers(text, cites, mapping, range_min=3):
    """按 mapping{old_num:new_num} 重写数字型引用。返回 (new_text, changes)。"""
    changes = []
    pieces, last = [], 0
    for c in cites:
        if c["label_kind"] != "num":
            continue
        nums = [mapping.get(n) for n in c["labels"]]
        if any(n is None for n in nums):
            continue
        new_inner = compress_nums(nums, range_min=range_min)
        if c["kind"] == "numeric_sup":
            new_raw = "^{[" + new_inner + "]}"
        else:
            new_raw = "[" + new_inner + "]"
        if new_raw == c["raw"]:
            continue
        pieces.append(text[last:c["start"]])
        pieces.append(new_raw)
        last = c["end"]
        changes.append({
            "line": c["line"], "before": c["raw"], "after": new_raw,
            "old_nums": c["labels"], "new_nums": nums,
        })
    pieces.append(text[last:])
    return "".join(pieces), changes


def apply_replacements(text, repls):
    """repls: [(start,end,new)]，非重叠，按 start 升序。"""
    out, last = [], 0
    for a, b, new in sorted(repls, key=lambda x: x[0]):
        if a < last:
            continue
        out.append(text[last:a])
        out.append(new)
        last = b
    out.append(text[last:])
    return "".join(out)
