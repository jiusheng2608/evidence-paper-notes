"""ck_bib.py -- BibTeX 解析/序列化 + RIS / CSL-JSON 互转（纯标准库）。

BibTeX 解析器特性（决定本 Skill 能否在真实文献库上跑）：
- 支持 {} 与 () 两种条目定界
- 支持 @string 宏与 # 拼接
- 支持引号值、数字值、裸词值
- 保留字段原始文本与出现顺序（用于"原样保留"审计）
- 记录每个条目的起始行号（用于证据定位）
"""
import re

from ck_norm import collapse_ws, norm_pages, split_authors, author_obj, year_of

ENTRY_START = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")


class BibEntry(dict):
    """dict 子类，附带 key/type/fields 顺序/原始文本/行号。"""

    def __init__(self, etype, key, fields, raw="", line=0, source=""):
        super().__init__(fields)
        self.type = etype
        self.key = key
        self.order = list(fields.keys())
        self.raw = raw
        self.line = line
        self.source = source

    # -- 便捷访问
    def f(self, *names, default=""):
        for n in names:
            v = self.get(n)
            if v:
                return v
        return default

    @property
    def doi(self):
        return self.f("doi")

    @property
    def title(self):
        return self.f("title")

    @property
    def year(self):
        return year_of(self.f("year"), self.f("date"), self.f("urldate"))

    def as_dict(self):
        return {
            "key": self.key,
            "type": self.type,
            "fields": {k: self[k] for k in self.order},
            "line": self.line,
        }


def _scan_entry(text, start, open_ch):
    """从 body 起点扫描到匹配的闭合符，返回闭合符下标。"""
    depth = 1
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if open_ch == "{":
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        else:  # ( ... ) 形式，仍需跳过 {} 组
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif ch == ")" and depth == 1:
                return i
        i += 1
    return n


def _split_top(body, sep=","):
    """按顶层逗号切分（忽略 {} 与 "" 内部）。"""
    out, buf, depth, inq = [], [], 0, False
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            buf.append(body[i : i + 2])
            i += 2
            continue
        if ch == '"' and depth == 0:
            inq = not inq
            buf.append(ch)
        elif ch == "{" and not inq:
            depth += 1
            buf.append(ch)
        elif ch == "}" and not inq:
            depth -= 1
            buf.append(ch)
        elif ch == sep and depth == 0 and not inq:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if "".join(buf).strip():
        out.append("".join(buf))
    return out


def _parse_value(expr, macros):
    """解析字段值表达式，支持 "a" # macro # {b} 拼接。"""
    expr = expr.strip()
    if not expr:
        return ""
    parts = []
    for chunk in _split_concat(expr):
        c = chunk.strip()
        if not c:
            continue
        if c.startswith("{") and c.endswith("}"):
            parts.append(c[1:-1])
        elif c.startswith('"') and c.endswith('"'):
            parts.append(c[1:-1])
        elif re.fullmatch(r"\d+", c):
            parts.append(c)
        else:
            parts.append(macros.get(c.lower(), c))
    return collapse_ws("".join(parts))


def _split_concat(expr):
    out, buf, depth, inq = [], [], 0, False
    for ch in expr:
        if ch == '"' and depth == 0:
            inq = not inq
            buf.append(ch)
        elif ch == "{" and not inq:
            depth += 1
            buf.append(ch)
        elif ch == "}" and not inq:
            depth -= 1
            buf.append(ch)
        elif ch == "#" and depth == 0 and not inq:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return out


def parse_bib(text, source=""):
    entries, macros = [], {}
    i, n = 0, len(text)
    while i < n:
        at = text.find("@", i)
        if at < 0:
            break
        m = ENTRY_START.match(text, at)
        if not m:
            i = at + 1
            continue
        etype = m.group(1).lower()
        open_ch = m.group(2)
        body_start = m.end()
        close = _scan_entry(text, body_start, open_ch)
        body = text[body_start:close]
        line = text.count("\n", 0, at) + 1
        raw = text[at : close + 1]
        i = close + 1

        if etype in ("comment", "preamble"):
            continue
        if etype == "string":
            for part in _split_top(body):
                if "=" in part:
                    k, v = part.split("=", 1)
                    macros[k.strip().lower()] = _parse_value(v, macros)
            continue

        chunks = _split_top(body)
        if not chunks:
            continue
        key = chunks[0].strip().rstrip(",")
        fields = {}
        for part in chunks[1:]:
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip().lower()
            if not re.fullmatch(r"[a-z0-9_\-]+", k):
                continue
            fields[k] = _parse_value(v, macros)
        if not key:
            key = fields.get("id") or f"entry{len(entries) + 1}"
        entries.append(BibEntry(etype, key, fields, raw=raw, line=line, source=source))
    return entries


# ---------------------------------------------------------------- 序列化

FIELD_ORDER = [
    "author", "editor", "title", "booktitle", "journal", "journaltitle",
    "series", "volume", "number", "issue", "pages", "publisher",
    "address", "location", "school", "institution", "organization",
    "edition", "year", "date", "month", "doi", "url", "urldate",
    "isbn", "issn", "language", "langid", "note", "abstract", "keywords",
]


def to_bibtex(entry, key=None, keep_unknown=True):
    key = key or entry.key
    fields = []
    seen = set()
    for f in FIELD_ORDER:
        if entry.get(f):
            fields.append((f, entry[f]))
            seen.add(f)
    if keep_unknown:
        for f in entry.order:
            if f not in seen and entry.get(f) and not f.startswith("_"):
                fields.append((f, entry[f]))
    lines = [f"@{entry.type}{{{key},"]
    for k, v in fields:
        v = str(v).replace("\n", " ")
        if v.count("{") != v.count("}"):
            v = "{" + v.replace("{", "").replace("}", "") + "}"
        lines.append(f"  {k} = {{{v}}},")
    lines.append("}")
    return "\n".join(lines)


def to_bibtex_all(entries):
    return "\n\n".join(to_bibtex(e) for e in entries) + "\n"


# ---------------------------------------------------------------- RIS

RIS_TY = {
    "article": "JOUR", "book": "BOOK", "inproceedings": "CPAPER",
    "conference": "CPAPER", "incollection": "CHAP", "phdthesis": "THES",
    "mastersthesis": "THES", "techreport": "RPRT", "misc": "GEN",
    "unpublished": "UNPB", "proceedings": "CONF", "booklet": "PAMP",
    "manual": "GEN", "online": "ELEC", "patent": "PAT",
}
RIS_TYPE_BACK = {v: k for k, v in RIS_TY.items()}
RIS_TYPE_BACK.update({"JOUR": "article", "BOOK": "book", "CPAPER": "inproceedings",
                      "CHAP": "incollection", "THES": "phdthesis", "RPRT": "techreport",
                      "CONF": "proceedings", "ELEC": "online"})


def to_ris(entries):
    out = []
    for e in entries:
        ty = RIS_TY.get(e.type, "GEN")
        lines = [f"TY  - {ty}"]
        for n in split_authors(e.f("author")):
            lines.append(f"AU  - {n}")
        if e.f("editor"):
            for n in split_authors(e.f("editor")):
                lines.append(f"ED  - {n}")
        if e.title:
            lines.append(f"TI  - {e.title}")
        j = e.f("journal", "journaltitle", "booktitle")
        if j:
            lines.append(f"T2  - {j}")
        if e.f("volume"):
            lines.append(f"VL  - {e.f('volume')}")
        if e.f("number", "issue"):
            lines.append(f"IS  - {e.f('number', 'issue')}")
        pg = norm_pages(e.f("pages"))
        if pg:
            if "-" in pg:
                a, b = pg.split("-", 1)
                lines.append(f"SP  - {a}")
                lines.append(f"EP  - {b}")
            else:
                lines.append(f"SP  - {pg}")
        if e.f("publisher"):
            lines.append(f"PB  - {e.f('publisher')}")
        if e.f("address", "location"):
            lines.append(f"CY  - {e.f('address', 'location')}")
        if e.year:
            lines.append(f"PY  - {e.year}")
        if e.doi:
            lines.append(f"DO  - {e.doi}")
        if e.f("url"):
            lines.append(f"UR  - {e.f('url')}")
        if e.f("isbn"):
            lines.append(f"SN  - {e.f('isbn')}")
        if e.f("issn"):
            lines.append(f"SN  - {e.f('issn')}")
        if e.f("abstract"):
            lines.append(f"AB  - {e.f('abstract')}")
        for kw in re.split(r"[;,]", e.f("keywords")):
            if kw.strip():
                lines.append(f"KW  - {kw.strip()}")
        lines.append("ER  - ")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


def parse_ris(text, source=""):
    entries, cur, line_no = [], {}, 0
    for raw in text.splitlines():
        line_no += 1
        m = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", raw)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"_ty": val, "_line": line_no, "AU": [], "KW": []}
        elif tag == "ER":
            if cur:
                entries.append(_ris_to_entry(cur, source))
            cur = {}
        elif cur:
            if tag in ("AU", "A1"):
                cur["AU"].append(val)
            elif tag in ("KW",):
                cur["KW"].append(val)
            else:
                cur[tag] = val
    if cur and cur.get("_ty"):
        entries.append(_ris_to_entry(cur, source))
    return entries


def _ris_to_entry(d, source):
    fields = {}
    if d["AU"]:
        fields["author"] = " and ".join(d["AU"])
    if d.get("TI"):
        fields["title"] = d["TI"]
    if d.get("T2") or d.get("JO") or d.get("JA"):
        fields["journal"] = d.get("T2") or d.get("JO") or d.get("JA")
    if d.get("VL"):
        fields["volume"] = d["VL"]
    if d.get("IS"):
        fields["number"] = d["IS"]
    if d.get("SP"):
        ep = d.get("EP", "")
        fields["pages"] = f"{d['SP']}-{ep}" if ep else d["SP"]
    if d.get("PB"):
        fields["publisher"] = d["PB"]
    if d.get("CY"):
        fields["address"] = d["CY"]
    if d.get("PY"):
        fields["year"] = d["PY"][:4]
    if d.get("DO"):
        fields["doi"] = d["DO"]
    if d.get("UR"):
        fields["url"] = d["UR"]
    if d.get("SN"):
        fields["isbn"] = d["SN"]
    if d.get("AB"):
        fields["abstract"] = d["AB"]
    if d["KW"]:
        fields["keywords"] = ", ".join(d["KW"])
    etype = RIS_TYPE_BACK.get(d["_ty"], "misc")
    key = (d.get("ID") or "") or _auto_key(fields)
    return BibEntry(etype, key, fields, raw="", line=d.get("_line", 0), source=source)


def _auto_key(fields):
    first = split_authors(fields.get("author", ""))
    fam = ""
    if first:
        fam = re.sub(r"[^A-Za-z\u4e00-\u9fff]", "", author_obj(first[0])["family"])
    yr = year_of(fields.get("year", "")) or ""
    word = ""
    for w in re.split(r"\s+", fields.get("title", "")):
        w = re.sub(r"[^A-Za-z]", "", w)
        if len(w) > 3:
            word = w
            break
    k = f"{fam.lower()}{yr}{word.lower()}"
    return k or "entry"


# ---------------------------------------------------------------- CSL-JSON

CSL_TYPE = {
    "article": "article-journal", "book": "book", "inproceedings": "paper-conference",
    "incollection": "chapter", "phdthesis": "thesis", "mastersthesis": "thesis",
    "techreport": "report", "misc": "document", "online": "webpage",
    "unpublished": "manuscript", "proceedings": "book", "patent": "patent",
}
CSL_BACK = {
    "article-journal": "article", "book": "book", "paper-conference": "inproceedings",
    "chapter": "incollection", "thesis": "phdthesis", "report": "techreport",
    "document": "misc", "webpage": "online", "manuscript": "unpublished",
}


def to_csl_json(entries):
    out = []
    for e in entries:
        authors = []
        for n in split_authors(e.f("author")):
            o = author_obj(n)
            item = {"family": o["family"]}
            if o["given"]:
                item["given"] = o["given"]
            if o["cjk"]:
                item = {"literal": o["family"]}
            authors.append(item)
        d = {
            "id": e.key,
            "type": CSL_TYPE.get(e.type, "document"),
            "title": e.title,
        }
        if authors:
            d["author"] = authors
        j = e.f("journal", "journaltitle", "booktitle")
        if j:
            d["container-title"] = j
        if e.f("volume"):
            d["volume"] = e.f("volume")
        if e.f("number", "issue"):
            d["issue"] = e.f("number", "issue")
        if e.f("pages"):
            d["page"] = norm_pages(e.f("pages")).replace("-", "–")
        if e.year:
            d["issued"] = {"date-parts": [[e.year]]}
        if e.doi:
            d["DOI"] = e.doi
        if e.f("url"):
            d["URL"] = e.f("url")
        if e.f("publisher"):
            d["publisher"] = e.f("publisher")
        if e.f("address", "location"):
            d["publisher-place"] = e.f("address", "location")
        if e.f("isbn"):
            d["ISBN"] = e.f("isbn")
        if e.f("issn"):
            d["ISSN"] = e.f("issn")
        if e.f("edition"):
            d["edition"] = e.f("edition")
        if e.f("abstract"):
            d["abstract"] = e.f("abstract")
        out.append(d)
    return out


def from_csl_json(items, source=""):
    entries = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        fields = {}
        au = []
        for a in it.get("author", []) or []:
            if "literal" in a:
                au.append(a["literal"])
            else:
                fam = a.get("family", "")
                giv = a.get("given", "")
                au.append(f"{fam}, {giv}" if giv else fam)
        if au:
            fields["author"] = " and ".join(au)
        if it.get("title"):
            fields["title"] = it["title"]
        if it.get("container-title"):
            fields["journal"] = it["container-title"]
        for src, dst in (("volume", "volume"), ("issue", "number"), ("publisher", "publisher"),
                         ("publisher-place", "address"), ("DOI", "doi"), ("URL", "url"),
                         ("ISBN", "isbn"), ("ISSN", "issn"), ("edition", "edition"),
                         ("abstract", "abstract")):
            if it.get(src):
                fields[dst] = str(it[src])
        if it.get("page"):
            fields["pages"] = norm_pages(str(it["page"]).replace("–", "-"))
        issued = it.get("issued") or {}
        dp = issued.get("date-parts") or []
        if dp and dp[0] and dp[0][0]:
            fields["year"] = str(dp[0][0])
        etype = CSL_BACK.get(it.get("type", ""), "misc")
        key = it.get("id") or _auto_key(fields) or f"entry{i + 1}"
        entries.append(BibEntry(etype, str(key), fields, source=source))
    return entries
