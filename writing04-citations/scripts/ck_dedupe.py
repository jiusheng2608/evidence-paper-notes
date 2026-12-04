"""ck_dedupe.py -- 可解释的条目去重。

核心约束（来自题面"避免误合并同名作者的不同文献"）：
1. 只在证据足够时自动合并；证据不足只给"疑似重复"建议，交人工确认。
2. 每次合并必须留下理由（哪几个字段、什么数值），不许黑箱。
3. 两个不同的非空 DOI 一律不合并，标记冲突。
4. 同名作者 + 同年但题名差异大 -> 判为不同文献，只提示需要 a/b 后缀。
"""
from ck_norm import (norm_doi, norm_title, core_title, sim, token_jaccard, title_tokens,
                     author_keys, norm_pages, collapse_ws)
from ck_bib import BibEntry

MERGE_TITLE_SIM = 0.93
PROBABLE_TITLE_SIM = 0.85
AUTHOR_MIN = 0.6


def _sig(e):
    return {
        "key": e.key,
        "doi": norm_doi(e.f("doi")),
        "title": norm_title(e.title),
        "core": core_title(e.title),
        "tokens": title_tokens(e.title),
        "authors": author_keys(e.f("author")),
        "year": e.year,
        "venue": norm_title(e.f("journal", "journaltitle", "booktitle", "publisher")),
        "pages": norm_pages(e.f("pages")),
        "volume": e.f("volume").strip(),
        "is_preprint": _is_preprint(e),
        "nfields": sum(1 for k in e if e.get(k)),
    }


def _is_preprint(e):
    t = e.type
    if t in ("unpublished", "misc") and (e.f("eprint") or e.f("archiveprefix")):
        return True
    if e.f("archiveprefix", "eprint"):
        return True
    j = (e.f("journal", "journaltitle") + " " + e.f("note")).lower()
    return any(w in j for w in ("arxiv", "biorxiv", "medrxiv", "preprint", "ssrn", "research square"))


def compare(a_sig, b_sig):
    """返回 (decision, reasons, metrics)。decision ∈ {merge, probable, reject, conflict}"""
    m = {
        "doi_equal": bool(a_sig["doi"] and a_sig["doi"] == b_sig["doi"]),
        "doi_conflict": bool(a_sig["doi"] and b_sig["doi"] and a_sig["doi"] != b_sig["doi"]),
        "title_sim": round(sim(a_sig["title"], b_sig["title"]), 3),
        "core_sim": round(sim(a_sig["core"], b_sig["core"]), 3),
        "token_jaccard": round(token_jaccard(a_sig["tokens"], b_sig["tokens"]), 3),
        "author_overlap": round(_overlap(a_sig["authors"], b_sig["authors"]), 3),
        "year_delta": (abs(a_sig["year"] - b_sig["year"])
                       if a_sig["year"] and b_sig["year"] else None),
        "venue_sim": round(sim(a_sig["venue"], b_sig["venue"]), 3) if a_sig["venue"] and b_sig["venue"] else None,
        "pages_equal": bool(a_sig["pages"] and a_sig["pages"] == b_sig["pages"]),
        "volume_equal": bool(a_sig["volume"] and a_sig["volume"] == b_sig["volume"]),
    }
    if m["doi_equal"]:
        return "merge", ["DOI 完全一致"], m
    if m["doi_conflict"]:
        # 不同 DOI 但题名高度相似：可能是"预印本/正式版"或"更正版"，也可能是错配，交人工
        if m["title_sim"] >= MERGE_TITLE_SIM and m["author_overlap"] >= AUTHOR_MIN:
            return "probable", ["题名高度相似但 DOI 不同（可能预印本/正式版或更正版）"], m
        return "reject", ["DOI 不同，不合并"], m

    ts, ao = m["title_sim"], m["author_overlap"]
    yd = m["year_delta"]

    # 预印本 / 正式版：版本不同，默认只给"疑似"，必须人工确认后再合并
    if a_sig["is_preprint"] != b_sig["is_preprint"] and ts >= PROBABLE_TITLE_SIM and ao >= AUTHOR_MIN:
        return "probable", [
            f"题名相似度 {ts}", f"作者重合度 {ao}",
            "一条为预印本、一条为正式版（版本不同，默认不自动合并）",
        ], m

    if ts >= MERGE_TITLE_SIM and ao >= AUTHOR_MIN and (yd is None or yd <= 1):
        reasons = [f"题名相似度 {ts}"]
        if m["author_overlap"] >= AUTHOR_MIN:
            reasons.append(f"作者重合度 {ao}")
        if m["pages_equal"]:
            reasons.append("页码一致")
        if m["volume_equal"]:
            reasons.append("卷号一致")
        return "merge", reasons, m

    if ts >= PROBABLE_TITLE_SIM and ao >= AUTHOR_MIN and (yd is None or yd <= 2):
        why = [f"题名相似度 {ts}", f"作者重合度 {ao}"]
        if a_sig["is_preprint"] != b_sig["is_preprint"]:
            why.append("一条为预印本、一条为正式版")
        if m["venue_sim"] is not None and m["venue_sim"] < 0.6:
            why.append("发表载体不同")
        return "probable", why, m

    if ao >= 0.8 and ts < 0.5:
        return "reject", ["作者相同但题名差异大：判为不同文献，注意作者-年份样式需要 a/b 区分"], m

    return "reject", [], m


def _overlap(a, b):
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def candidate_pairs(entries):
    """分桶减少比较次数：DOI / 题名前缀 / 首作者+年份。"""
    sigs = {e.key: _sig(e) for e in entries}
    buckets = {}
    for k, s in sigs.items():
        if s["doi"]:
            buckets.setdefault("doi:" + s["doi"], set()).add(k)
        if s["title"]:
            buckets.setdefault("t:" + s["title"], set()).add(k)
            buckets.setdefault("tp:" + s["title"][:18], set()).add(k)
        if s["authors"]:
            y = s["year"] or 0
            for dy in (-1, 0, 1, 2):
                buckets.setdefault(f"ay:{s['authors'][0]}:{y + dy}", set()).add(k)
    pairs = set()
    for b in buckets.values():
        if len(b) < 2:
            continue
        lst = sorted(b)
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                pairs.add((lst[i], lst[j]))
    return sigs, sorted(pairs)


def dedupe(entries, merge_probable=False, max_report=200):
    sigs, pairs = candidate_pairs(entries)
    by_key = {e.key: e for e in entries}
    decisions = []
    parent = {k: k for k in by_key}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in pairs:
        dec, reasons, metrics = compare(sigs[a], sigs[b])
        if dec == "reject" and not reasons:
            continue
        if dec in ("merge", "probable") and len(decisions) < max_report:
            decisions.append({"a": a, "b": b, "decision": dec, "reasons": reasons, "metrics": metrics})
        if dec == "merge" or (dec == "probable" and merge_probable):
            union(a, b)

    groups = {}
    for k in by_key:
        groups.setdefault(find(k), []).append(k)

    merged_entries, clusters = [], []
    for root, keys in groups.items():
        if len(keys) == 1:
            merged_entries.append(by_key[keys[0]])
            continue
        cluster = _merge_group([by_key[k] for k in keys])
        merged_entries.append(cluster["entry"])
        clusters.append(cluster)

    # 保持原顺序（以首次出现位置为准）
    order = {e.key: i for i, e in enumerate(entries)}
    merged_entries.sort(key=lambda e: min(order.get(k, 10**9) for k in e.get("_merged_from", [e.key])))

    return {
        "entries": merged_entries,
        "clusters": clusters,
        "decisions": decisions,
        "stats": {
            "input": len(entries),
            "output": len(merged_entries),
            "clusters": len(clusters),
            "auto_merged": sum(1 for d in decisions if d["decision"] == "merge"),
            "probable_not_merged": sum(1 for d in decisions if d["decision"] == "probable"),
        },
    }


def _merge_group(group):
    # 主条目：有 DOI 优先，其次字段最全
    group = sorted(group, key=lambda e: (0 if norm_doi(e.f("doi")) else 1, -len(list(e.keys()))))
    primary = group[0]
    fields = dict(primary)
    conflicts = []
    sources = []
    for e in group:
        sources.append({"key": e.key, "type": e.type, "line": e.line, "source": e.source})
        for k in e.order:
            v = e[k]
            if not v:
                continue
            if k not in fields or not fields[k]:
                fields[k] = v
            elif collapse_ws(str(fields[k])).lower() != collapse_ws(str(v)).lower():
                if k in ("author", "title", "year", "journal", "journaltitle", "volume",
                         "number", "pages", "doi", "publisher"):
                    conflicts.append({"field": k, "kept": fields[k], "dropped": v, "from": e.key})
    merged = BibEntry(primary.type, primary.key, fields, source=primary.source, line=primary.line)
    merged["_merged_from"] = [e.key for e in group]
    merged["_merge_conflicts"] = conflicts
    return {
        "key": primary.key,
        "keys": [e.key for e in group],
        "reasons": _group_reasons(group),
        "conflicts": conflicts,
        "sources": sources,
        "entry": merged,
    }


def _group_reasons(group):
    out = []
    dois = {norm_doi(e.f("doi")) for e in group if norm_doi(e.f("doi"))}
    if len(dois) == 1:
        out.append("DOI 一致：" + list(dois)[0])
    titles = {norm_title(e.title) for e in group if e.title}
    if len(titles) == 1:
        out.append("规范化题名一致")
    years = {e.year for e in group if e.year}
    if len(years) > 1:
        out.append("年份存在差异：" + ",".join(str(y) for y in sorted(years)))
    return out
