"""ck_verify.py -- 校验引擎：正文-文献双向一致性、编号连续性、字段完整性与可疑点。

所有问题都带 code / severity / 证据位置 / 是否需人工确认。
severity: error（必须改）/ warn（很可能有问题）/ info（提示，需人判断）
"""
import re

from ck_norm import norm_doi, sim, author_keys, page_range, year_of
from ck_styles import detect_style

REQUIRED = {
    "article": ["author", "title", "journal", "year"],
    "book": ["author", "title", "publisher", "year"],
    "inproceedings": ["author", "title", "booktitle", "year"],
    "incollection": ["author", "title", "booktitle", "publisher", "year"],
    "phdthesis": ["author", "title", "school", "year"],
    "mastersthesis": ["author", "title", "school", "year"],
    "techreport": ["author", "title", "institution", "year"],
    "misc": ["author", "title", "year"],
    "online": ["title", "url"],
    "unpublished": ["author", "title"],
}
TYPE_ALIAS = {"conference": "inproceedings", "proceedings": "book", "manual": "book"}

CAPTION_RE = re.compile(r"(?i)^\s*(?:figure|fig\.?|table|图|表|scheme|algorithm|算法)\s*\d")
MOJIBAKE_RE = re.compile(r"(Ã.|â€|ï¿½|Â\s)")


def issue(code, severity, message, **ev):
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "evidence": ev.get("evidence", {}),
        "suggestion": ev.get("suggestion", ""),
        "needs_human": ev.get("needs_human", False),
        "target": ev.get("target", ""),
    }


# ---------------------------------------------------------------- 匹配

def match_author_year(who, year, entries):
    """作者-年份串 -> 条目列表（可能多个，表示有歧义）。"""
    cands = []
    who_norm = re.sub(r"\s+(?:et\s+al\.?|and|&)\s+.*$", "", who, flags=re.I)
    who_norm = re.sub(r"(等|等人)$", "", who_norm).strip()
    for e in entries:
        ks = author_keys(e.f("author"))
        if not ks:
            continue
        ey = str(e.year or "") + (e.f("year_suffix") or "")
        if str(year) != ey and str(year) != str(e.year or ""):
            continue
        fam = ks[0]
        target = re.sub(r"[^a-z\u4e00-\u9fff]", "", who_norm.lower())
        if not target:
            continue
        if target == fam or fam.startswith(target) or target.startswith(fam) or sim(target, fam) >= 0.85:
            cands.append(e)
    return cands


def build_resolution(entries, cites, num_map=None):
    """返回 (num2entry, key2entry, unresolved, cited_nums, cited_keys, first_seen, cited_entry_keys)

    num_map：可选的"旧编号 -> 条目"显式映射。去重合并后，正文里的旧编号仍指向原条目，
    必须用该映射解析，否则会把已合并的条目误判为越界。
    """
    if num_map is not None:
        num2entry = num_map
    else:
        num2entry = {i + 1: e for i, e in enumerate(entries)}
    key2entry = {e.key: e for e in entries}
    unresolved = []
    cited_nums, cited_keys, cited_entry_keys = set(), set(), set()
    first_seen = []
    seen = set()
    for c in cites:
        if c["label_kind"] == "num":
            for n in c["labels"]:
                e = num2entry.get(n)
                if e is None:
                    unresolved.append({"cite": c, "label": n, "reason": "编号超出文末列表范围"})
                else:
                    cited_nums.add(n)
                    cited_entry_keys.add(e.key)
                    if e.key not in seen:
                        seen.add(e.key)
                        first_seen.append(e)
        elif c["label_kind"] == "key":
            for k in c["labels"]:
                e = key2entry.get(k)
                if e is None:
                    unresolved.append({"cite": c, "label": k, "reason": "正文键在 .bib 中不存在"})
                else:
                    cited_keys.add(k)
                    cited_entry_keys.add(e.key)
                    if e.key not in seen:
                        seen.add(e.key)
                        first_seen.append(e)
        else:
            cands = match_author_year(c["who"], c["year"], entries)
            if not cands:
                unresolved.append({"cite": c, "label": c["raw"], "reason": "作者-年份未匹配到条目"})
            elif len(cands) > 1:
                unresolved.append({"cite": c, "label": c["raw"],
                                   "reason": "作者-年份匹配到多条，需要 a/b 后缀或人工确认",
                                   "candidates": [x.key for x in cands]})
            for e in cands:
                cited_entry_keys.add(e.key)
                if e.key not in seen:
                    seen.add(e.key)
                    first_seen.append(e)
    return num2entry, key2entry, unresolved, cited_nums, cited_keys, first_seen, cited_entry_keys


# ---------------------------------------------------------------- 主校验

def verify(text, fmt, entries, cites, ref_items=None, style=None, manuscript_name="manuscript",
           num_map=None, num_max=None):
    issues = []
    style = style or detect_style(cites)
    num2entry, key2entry, unresolved, cited_nums, cited_keys, first_seen, cited_entry_keys = \
        build_resolution(entries, cites, num_map)

    # 1) 正文引用解析不到
    for u in unresolved:
        c = u["cite"]
        issues.append(issue(
            "CITE_UNRESOLVED", "error",
            f"正文引用 {c['raw']!r} 无法解析：{u['reason']}",
            evidence={"file": manuscript_name, "line": c["line"], "span": [c["start"], c["end"]],
                      "raw": c["raw"], "sentence": c["sentence"]},
            suggestion="补齐对应条目，或修正正文引用标签；不得凭空补造条目",
            needs_human=True,
        ))

    # 2) 编号越界 / 缺号
    if style == "numeric" and (entries or num_map):
        maxn = num_max if num_max is not None else len(entries)
        for c in cites:
            if c["label_kind"] != "num":
                continue
            bad = [n for n in c["labels"] if n < 1 or n > maxn]
            if bad:
                issues.append(issue(
                    "NUMBER_OUT_OF_RANGE", "error",
                    f"引用编号 {bad} 超出文末列表条目数 {maxn}",
                    evidence={"file": manuscript_name, "line": c["line"], "raw": c["raw"]},
                    suggestion="重排编号或补齐条目",
                ))
        listed = [it["num"] for it in (ref_items or []) if it.get("num")]
        if listed:
            expect = set(range(1, len(listed) + 1))
            gaps = sorted(expect - set(listed))
            if gaps:
                issues.append(issue(
                    "NUMBER_GAP", "warn",
                    f"文末列表编号不连续，缺 {gaps}",
                    evidence={"file": manuscript_name, "line": (ref_items or [{}])[0].get("line", 0)},
                    suggestion="按引用顺序重排并同步正文编号",
                ))
            dup = sorted({n for n in listed if listed.count(n) > 1})
            if dup:
                issues.append(issue("NUMBER_DUPLICATE", "error", f"文末列表编号重复：{dup}",
                                    evidence={"file": manuscript_name}))

    # 3) 孤儿条目（用"解析到的条目键"判定，兼容去重后的合并条目与三种引用制）
    for e in entries:
        used = e.key in cited_entry_keys
        if not used and e.f("nocite") != "yes":
            issues.append(issue(
                "LIST_ORPHAN", "warn",
                f"条目 {e.key} 未被正文引用（孤立文献）",
                evidence={"file": e.source or manuscript_name, "line": e.line, "raw": e.title},
                suggestion="补引用、删除该条，或确认是否应保留（如 \nocite）",
                needs_human=True, target=e.key,
            ))

    # 4) 键/DOI 重复
    seen_key = {}
    for e in entries:
        if e.key in seen_key:
            issues.append(issue("DUP_KEY", "error", f"条目键重复：{e.key}",
                                evidence={"file": e.source, "line": e.line},
                                suggestion="重命名键并同步正文 \\cite", target=e.key))
        seen_key[e.key] = e
    seen_doi = {}
    for e in entries:
        d = norm_doi(e.f("doi"))
        if not d:
            continue
        if d in seen_doi and seen_doi[d].key != e.key:
            issues.append(issue(
                "DUP_DOI", "warn", f"DOI 重复：{d}（{seen_doi[d].key} 与 {e.key}）",
                evidence={"file": e.source, "line": e.line, "raw": d},
                suggestion="合并为一条并保留合并依据", target=e.key))
        seen_doi[d] = e

    # 5) 样式混用
    if style == "mixed":
        kinds = {}
        for c in cites:
            kinds.setdefault(c["label_kind"], []).append(c["line"])
        issues.append(issue("STYLE_MIXED", "warn",
                            f"正文同时出现数字型与作者-年份型引用（行 {sorted(set(sum(kinds.values(), [])))[:12]}）",
                            evidence={"file": manuscript_name},
                            suggestion="统一为一种引用制；若确需并存，需在方法说明中声明"))

    # 6) 作者-年份歧义（同年同作者不同文献，缺 a/b）
    if style in ("author-year", "mixed"):
        groups = {}
        for e in entries:
            ks = author_keys(e.f("author"))
            if ks and e.year:
                groups.setdefault((ks[0], e.year), []).append(e)
        for (fam, y), es in groups.items():
            if len(es) > 1:
                suffixes = {e.f("year_suffix") for e in es}
                if len(suffixes) < len(es):
                    issues.append(issue(
                        "AY_AMBIGUOUS", "warn",
                        f"同一作者 {fam} 在 {y} 年有多条文献且未加 a/b 后缀（{', '.join(e.key for e in es)}）",
                        evidence={"file": es[0].source, "line": es[0].line},
                        suggestion="按题名排序加 a/b 后缀，并同步正文引用",
                        needs_human=True))

    # 7) 字段级检查
    for e in entries:
        issues.extend(_field_checks(e))

    # 8) 引用位置检查（"挂得对"的可机检部分）
    issues.extend(_placement_checks(text, cites, entries, num2entry, key2entry, manuscript_name))

    return {
        "style": style,
        "issues": issues,
        "unresolved": [{"raw": u["cite"]["raw"], "line": u["cite"]["line"], "reason": u["reason"],
                        "candidates": u.get("candidates", [])} for u in unresolved],
        "first_seen_keys": [e.key for e in first_seen],
        "counts": _counts(issues),
    }


def _counts(issues):
    c = {"error": 0, "warn": 0, "info": 0}
    for i in issues:
        c[i["severity"]] = c.get(i["severity"], 0) + 1
    return c


def _field_checks(e):
    out = []
    t = TYPE_ALIAS.get(e.type, e.type)
    if t not in REQUIRED and e.type not in REQUIRED:
        out.append(issue("ENTRY_TYPE_UNKNOWN", "info", f"条目 {e.key} 类型 {e.type} 未在标准类型表内",
                         evidence={"file": e.source, "line": e.line}, target=e.key))
    for f in REQUIRED.get(t, []):
        if not e.f(f):
            out.append(issue("FIELD_MISSING", "warn", f"条目 {e.key} 缺少必需字段 {f}",
                             evidence={"file": e.source, "line": e.line},
                             suggestion=f"从权威来源补全 {f}，或明确标注为缺失", needs_human=True,
                             target=e.key))
    d = e.f("doi")
    if d:
        nd = norm_doi(d)
        if not nd:
            out.append(issue("DOI_INVALID", "error", f"条目 {e.key} 的 DOI 格式非法：{d}",
                             evidence={"file": e.source, "line": e.line, "raw": d},
                             suggestion="按 10.xxxx/yyyy 形式修正；无法确认则删除 DOI 字段", target=e.key))
    y = e.year
    if y is None:
        if "year" not in [f for f in REQUIRED.get(t, [])]:
            pass
        else:
            out.append(issue("YEAR_MISSING", "warn", f"条目 {e.key} 无法解析年份",
                             evidence={"file": e.source, "line": e.line}, target=e.key))
    else:
        if y > 2100 or y < 1500:
            out.append(issue("YEAR_SUSPECT", "warn", f"条目 {e.key} 年份异常：{y}",
                             evidence={"file": e.source, "line": e.line}, target=e.key))
        du = e.f("date")
        if du:
            dy = year_of(du)
            if dy and dy != y:
                out.append(issue("YEAR_CONFLICT", "warn",
                                 f"条目 {e.key} 的 year={y} 与 date={du} 不一致",
                                 evidence={"file": e.source, "line": e.line}, target=e.key))
    pr = page_range(e.f("pages"))
    if pr and pr[0] > pr[1]:
        out.append(issue("PAGES_INVERTED", "warn", f"条目 {e.key} 页码倒置：{e.f('pages')}",
                         evidence={"file": e.source, "line": e.line}, target=e.key))
    for f in ("title", "author", "journal", "booktitle", "publisher"):
        v = e.f(f)
        if v and MOJIBAKE_RE.search(v):
            out.append(issue("MOJIBAKE", "warn", f"条目 {e.key} 的 {f} 疑似编码损坏",
                             evidence={"file": e.source, "line": e.line, "raw": v[:80]}, target=e.key))
            break
    return out


def _placement_checks(text, cites, entries, num2entry, key2entry, mname):
    from ck_text import paragraph_spans

    out = []
    # 段落末尾堆引用
    paras = paragraph_spans(text)
    for c in cites:
        p_end = None
        for a, b in paras:
            if a <= c["start"] <= b:
                p_end = b
                break
        if p_end is None:
            continue
        tail = text[c["end"]:p_end].strip()
        if tail == "" or re.fullmatch(r"[。．.！!？?；;：:)\]}]*", tail):
            if len(tail) <= 3:
                out.append(issue(
                    "CITATION_AT_PARAGRAPH_END", "info",
                    f"引用 {c['raw']} 位于段落末尾，无法判断它支撑的是哪一句论断",
                    evidence={"file": mname, "line": c["line"], "raw": c["raw"],
                              "sentence": c["sentence"]},
                    suggestion="把引用移到具体论断句后；若确为整段总括，需在报告中说明",
                    needs_human=True))
    # 图表注中的引用
    lines = text.splitlines()
    for c in cites:
        ln = lines[c["line"] - 1] if 0 < c["line"] <= len(lines) else ""
        if CAPTION_RE.match(ln.strip()):
            out.append(issue("CITATION_IN_CAPTION", "warn",
                             f"引用出现在图表注释行（第 {c['line']} 行），可能不是最佳挂载位置",
                             evidence={"file": mname, "line": c["line"], "raw": ln.strip()[:120]},
                             needs_human=True))
    # 连续多个引用标记（一句多引）
    for i in range(len(cites) - 1):
        a, b = cites[i], cites[i + 1]
        if b["start"] - a["end"] <= 2 and a["label_kind"] == b["label_kind"] == "numeric":
            out.append(issue("CITATION_CLUSTER", "info",
                             f"相邻引用标记可合并：{a['raw']}{b['raw']}（第 {a['line']} 行）",
                             evidence={"file": mname, "line": a["line"]},
                             suggestion="按目标规范合并为一个括号，如 [1,2]"))
    return out


# ---------------------------------------------------------------- 编号重排

def plan_numbering(entries, cites, style, num_map=None):
    """按首次引用顺序重排编号。返回 (new_order, mapping, unresolved_nums)

    num_map：旧编号 -> 条目（去重合并后必须由调用方传入），保证"正文旧编号"与
    "交付列表新顺序"能对齐；多个旧编号指向同一条目时，会映射到同一个新编号。
    """
    if style != "numeric":
        first_seen = []
        seen = set()
        key2entry = {e.key: e for e in entries}
        for c in cites:
            if c["label_kind"] == "key":
                for k in c["labels"]:
                    if k in key2entry and k not in seen:
                        seen.add(k)
                        first_seen.append(key2entry[k])
            elif c["label_kind"] == "authoryear":
                for e in match_author_year(c["who"], c["year"], entries):
                    if e.key not in seen:
                        seen.add(e.key)
                        first_seen.append(e)
        rest = [e for e in entries if e.key not in seen]
        return first_seen + rest, {}, []

    num2entry = num_map if num_map is not None else {i + 1: e for i, e in enumerate(entries)}
    first_seen, seen, bad = [], set(), []
    for c in cites:
        if c["label_kind"] != "num":
            continue
        for n in c["labels"]:
            e = num2entry.get(n)
            if e is None:
                if n not in bad:
                    bad.append(n)
                continue
            if e.key not in seen:
                seen.add(e.key)
                first_seen.append(e)
    rest = [e for e in entries if e.key not in seen]
    new_order = first_seen + rest
    pos = {e.key: i for i, e in enumerate(new_order, 1)}
    mapping = {}
    for old_i, old_e in num2entry.items():
        if old_e is not None and old_e.key in pos:
            mapping[old_i] = pos[old_e.key]
    return new_order, mapping, bad

def duplicate_scan(entries):
    """对"输入原样列表"做重复扫描（DUP_KEY / DUP_DOI）。

    为什么单独一个函数：去重之后交付列表里已经没有重复项，但评审需要知道
    "输入本来有重复、被合并了"。因此这一步永远跑在原始条目上，与交付列表无关。
    """
    out = []
    seen_key = {}
    for e in entries:
        if e.key in seen_key:
            out.append(issue("DUP_KEY", "error", f"条目键重复：{e.key}",
                             evidence={"file": e.source, "line": e.line},
                             suggestion="重命名键并同步正文 \\cite；交付列表已保留一条",
                             target=e.key))
        seen_key[e.key] = e
    seen_doi = {}
    for e in entries:
        d = norm_doi(e.f("doi"))
        if not d:
            continue
        if d in seen_doi and seen_doi[d].key != e.key:
            out.append(issue("DUP_DOI", "warn",
                             f"DOI 重复：{d}（{seen_doi[d].key} 与 {e.key}）",
                             evidence={"file": e.source, "line": e.line, "raw": d},
                             suggestion="合并为一条并保留合并依据",
                             target=e.key))
        seen_doi[d] = e
    return out


def count_issues(issues):
    return _counts(issues)

def bib_health(text, entries):
    """文献库语法健康度：条目数对不上、或单条花括号不配对，都要显式报出来。

    否则一个被截断的 .bib 会安静地变成"1 条来源"，后续所有引用都挂在这条坏数据上。
    """
    out = []
    starts = len(re.findall(r"@\s*(?!comment|string|preamble)[A-Za-z]+\s*[{(]", text or "", re.I))
    if starts and len(entries) < starts:
        out.append(issue(
            "BIB_PARSE_INCOMPLETE", "warn",
            f"文献库识别到 {starts} 个条目起始，但只成功解析 {len(entries)} 条；"
            f"其余条目可能存在语法错误（缺右花括号、逗号错位等）",
            evidence={"file": "library", "line": 0, "raw": f"@{starts} vs parsed {len(entries)}"},
            suggestion="用 BibTeX 语法检查工具或人工核对该文件；不要把损坏条目当可靠来源",
            needs_human=True))
    for e in entries:
        raw = getattr(e, "raw", "") or ""
        if raw and raw.count("{") != raw.count("}"):
            out.append(issue(
                "BIB_MALFORMED", "warn",
                f"条目 {e.key} 的原始文本花括号不配对，字段可能被截断",
                evidence={"file": e.source, "line": e.line, "raw": raw[:100]},
                suggestion="修正该条目语法后重跑；截断条目的字段不应作为事实依据",
                needs_human=True, target=e.key))
    return out
