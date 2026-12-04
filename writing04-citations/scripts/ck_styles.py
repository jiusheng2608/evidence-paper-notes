"""ck_styles.py -- 目标格式渲染：GB/T 7714-2015（顺序编码制/著者-出版年制）、APA 7。

渲染只读取条目字段，不做任何补全；缺字段时以显式占位（[缺失:xxx]）呈现，
以便评审一眼看出是"原文缺"还是"Skill 漏"。
"""
import re

from ck_norm import (norm_pages, norm_doi, split_authors, author_obj, fmt_authors_gbt,
                     fmt_authors_apa, looks_chinese, year_of)

MISSING = "[缺失:{}]"

GBT_TAG = {
    "article": "J", "book": "M", "inproceedings": "C", "conference": "C",
    "incollection": "A", "phdthesis": "D", "mastersthesis": "D", "techreport": "R",
    "standard": "S", "patent": "P", "newspaper": "N", "online": "EB/OL",
    "misc": "Z", "unpublished": "Z", "proceedings": "C", "manual": "M",
}


def _zh(e):
    return looks_chinese(e.title) or looks_chinese(e.f("author")) or \
        str(e.f("language", "langid")).lower() in ("chinese", "zh", "cn")


def _clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip().rstrip(".")


def _pages(e):
    p = norm_pages(e.f("pages"))
    return p


def _doi_tail(e):
    d = norm_doi(e.f("doi"))
    return f" DOI: {d}." if d else ""


def _gbt_authors(e):
    a = e.f("author")
    if not a:
        return MISSING.format("author")
    return fmt_authors_gbt(a, maxn=3, lang="zh" if _zh(e) else "en")


def _online_tag(e, base):
    """GB/T 7714-2015：带 DOI/URL 的电子版载体用 [J/OL]、[M/OL] 等。

    与 TeX Live 的 gbt7714-numerical.bst 行为保持一致（有 DOI 即加 /OL），
    避免本工具渲染结果与官方样式包不一致。
    """
    if base in ("J", "M", "C", "D") and (norm_doi(e.f("doi")) or e.f("url")):
        return base + "/OL"
    return base


def render_gbt(e, num=None):
    """GB/T 7714-2015 单条。num 为 None 时不加序号（著者-出版年制）。"""
    t = e.type
    tag = _online_tag(e, GBT_TAG.get(t, "Z"))
    au = _gbt_authors(e)
    title = _clean(e.title) or MISSING.format("title")
    year = e.year or MISSING.format("year")
    vol = e.f("volume")
    iss = e.f("number", "issue")
    pg = _pages(e)
    pub = e.f("publisher")
    place = e.f("address", "location")

    if t in ("article",):
        venue = _clean(e.f("journal", "journaltitle")) or MISSING.format("journal")
        volpart = f", {vol}" if vol else ""
        isspart = f"({iss})" if iss else ""
        pgpart = f": {pg}" if pg else ""
        body = f"{au}. {title}[{tag}]. {venue}, {year}{volpart}{isspart}{pgpart}."
    elif t in ("inproceedings", "conference"):
        venue = _clean(e.f("booktitle")) or MISSING.format("booktitle")
        ed = e.f("editor")
        edpart = f"{fmt_authors_gbt(ed, 3, 'zh' if _zh(e) else 'en')}. " if ed else ""
        loc = f"{place}: " if place else ""
        body = f"{au}. {title}[{tag}]//{edpart}{venue}. {loc}{pub or MISSING.format('publisher')}, {year}"
        body += f": {pg}." if pg else "."
    elif t in ("incollection",):
        venue = _clean(e.f("booktitle")) or MISSING.format("booktitle")
        loc = f"{place}: " if place else ""
        body = f"{au}. {title}[{tag}]//{venue}[M]. {loc}{pub or MISSING.format('publisher')}, {year}"
        body += f": {pg}." if pg else "."
    elif t in ("book", "manual", "proceedings"):
        ed = f", {e.f('edition')}版" if e.f("edition") else ""
        loc = f"{place}: " if place else ""
        body = f"{au}. {title}[{tag}]{ed}. {loc}{pub or MISSING.format('publisher')}, {year}"
        body += f": {pg}." if pg else "."
    elif t in ("phdthesis", "mastersthesis"):
        school = e.f("school", "institution") or MISSING.format("school")
        loc = f"{place}: " if place else ""
        body = f"{au}. {title}[{tag}]. {loc}{school}, {year}."
    elif t in ("techreport",):
        inst = e.f("institution", "school") or MISSING.format("institution")
        loc = f"{place}: " if place else ""
        body = f"{au}. {title}[{tag}]. {loc}{inst}, {year}."
    elif t in ("online",):
        url = e.f("url") or MISSING.format("url")
        urldate = e.f("urldate")
        dpart = f" [{urldate}]" if urldate else ""
        body = f"{au}. {title}[{tag}]. {year}{dpart}. {url}."
    else:
        loc = f"{place}: " if place else ""
        tail = f"{loc}{pub}, {year}" if pub else f"{year}"
        body = f"{au}. {title}[{tag}]. {tail}"
        body += f": {pg}." if pg else "."

    body += _doi_tail(e) if not body.rstrip().endswith(".") else _doi_tail(e)
    body = re.sub(r"\.\.$", ".", body)
    if num is None:
        return body
    return f"[{num}] {body}"


def render_gbt_list(entries, numeric=True, sort="citation"):
    out = []
    if numeric:
        for i, e in enumerate(entries, 1):
            out.append(render_gbt(e, i))
    else:
        seq = sorted(entries, key=lambda e: (_gbt_authors(e).lower(), e.year or 0, _clean(e.title).lower()))
        for e in seq:
            out.append(render_gbt(e, None))
    return out


# ---------------------------------------------------------------- APA 7

def _apa_authors(e):
    a = e.f("author")
    if not a:
        return MISSING.format("author")
    return fmt_authors_apa(a)


def _apa_pages(p):
    return norm_pages(p).replace("-", "–")


def render_apa(e):
    t = e.type
    au = _apa_authors(e)
    yr = f"({e.year})" if e.year else MISSING.format("year")
    title = _clean(e.title) or MISSING.format("title")
    doi = norm_doi(e.f("doi"))
    tail = f" https://doi.org/{doi}" if doi else (f" {e.f('url')}" if e.f("url") else "")

    if t == "article":
        venue = _clean(e.f("journal", "journaltitle")) or MISSING.format("journal")
        vol = e.f("volume")
        iss = e.f("number", "issue")
        pg = _apa_pages(e.f("pages"))
        vp = f"*{venue}*"
        if vol:
            vp += f", *{vol}*"
        if iss:
            vp += f"({iss})"
        if pg:
            vp += f", {pg}"
        return f"{au} {yr}. {title}. {vp}.{tail}"
    if t in ("book", "manual"):
        ed = f" ({e.f('edition')} ed.)" if e.f("edition") else ""
        return f"{au} {yr}. *{title}*{ed}. {e.f('publisher') or MISSING.format('publisher')}.{tail}"
    if t == "incollection":
        bk = _clean(e.f("booktitle"))
        pg = _apa_pages(e.f("pages"))
        pp = f" (pp. {pg})" if pg else ""
        ed = e.f("editor")
        edp = f"In {fmt_authors_apa(ed)} (Ed.), " if ed else "In "
        return f"{au} {yr}. {title}. {edp}*{bk}*{pp}. {e.f('publisher')}.{tail}"
    if t in ("inproceedings", "conference"):
        bk = _clean(e.f("booktitle"))
        pg = _apa_pages(e.f("pages"))
        pp = f" (pp. {pg})" if pg else ""
        return f"{au} {yr}. {title} [Paper presentation]. {bk}{pp}.{tail}"
    if t in ("phdthesis", "mastersthesis"):
        kind = "Doctoral dissertation" if t == "phdthesis" else "Master's thesis"
        return f"{au} {yr}. *{title}* [{kind}, {e.f('school', 'institution')}].{tail}"
    if t == "techreport":
        return f"{au} {yr}. *{title}* (Report). {e.f('institution')}.{tail}"
    return f"{au} {yr}. {title}. {e.f('publisher')}.{tail}"


def render_apa_list(entries):
    seq = sorted(entries, key=lambda e: (_apa_authors(e).lower(), e.year or 0, _clean(e.title).lower()))
    return [render_apa(e) for e in seq]


# ---------------------------------------------------------------- 正文引用（著者-出版年）

def intext_gbt_ay(e):
    a = split_authors(e.f("author"))
    if not a:
        return f"({MISSING.format('author')}, {e.year or 'n.d.'})"
    o = author_obj(a[0])
    fam = o["family"]
    if len(a) >= 3:
        fam = fam + ("等" if o["cjk"] else " et al.")
    elif len(a) == 2:
        o2 = author_obj(a[1])
        fam = fam + ("和" + o2["family"] if o["cjk"] else " & " + o2["family"])
    y = str(e.year or "n.d.") + (e.f("year_suffix") or "")
    return f"（{fam}, {y}）" if o["cjk"] else f"({fam}, {y})"


def detect_style(cites):
    kinds = {c["label_kind"] for c in cites}
    if not kinds:
        return "unknown"
    if "num" in kinds and "authoryear" not in kinds:
        return "numeric"
    if "authoryear" in kinds and "num" not in kinds:
        return "author-year"
    if "num" in kinds and "authoryear" in kinds:
        return "mixed"
    return "key-based"


# ---------------------------------------------------------------- 规范化 .bib 输出

def normalize_entry_fields(e):
    """统一字段名与写法（不改语义）：journaltitle->journal, pages 统一短横，DOI 小写。"""
    changed = []
    if e.get("journaltitle") and not e.get("journal"):
        e["journal"] = e["journaltitle"]
        changed.append("journaltitle->journal")
    if e.get("pages"):
        p = norm_pages(e["pages"])
        if p != e["pages"]:
            changed.append(f"pages {e['pages']}->{p}")
            e["pages"] = p
    if e.get("doi"):
        d = norm_doi(e["doi"])
        if d and d != e["doi"]:
            changed.append("doi 规范化")
            e["doi"] = d
    if e.get("date") and not e.get("year"):
        y = year_of(e["date"])
        if y:
            e["year"] = str(y)
            changed.append("date->year")
    return changed
