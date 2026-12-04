#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_core.py — 文献知识图谱核心库（零第三方依赖，仅标准库）。

设计约束（对应 Runtime contract）：
- 只用 Python 标准库；rdflib / networkx 若存在则用于可选导出与图算法，缺失时降级。
- 所有脚本用 __file__ 相对定位，不依赖安装绝对路径。
- 一切结论必须能回到 (source_id, paragraph_id, char offset, quote) 四元组。
- 严格区分 stated（材料原文明确出现）与 inferred（模型推断）。

模块内容：
  A. 文本与证据工具：norm_ws / relocate_quote / sha1_*
  B. JATS 解析：parse_jats -> 段落记录列表
  C. 案例装载：load_case -> CaseBundle（manifest + 两篇材料）
  D. ID 规范化：stable_id / slug
  E. 词表：ENTITY_TYPES / RELATION_TYPES / MERGE_BASES
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------- A. 文本工具

_WS = re.compile(r"[\s\u00a0\u3000]+")


def norm_ws(s: str) -> str:
    """折叠所有空白（含全角空格）为单个半角空格并 strip。用于跨换行比对。"""
    return _WS.sub(" ", s or "").strip()


def sha1_short(s: str, n: int = 10) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n]


def slug(s: str, maxlen: int = 40) -> str:
    """把任意表面形式压成可读 ASCII 片段；中文保留，其余非字母数字转连字符。"""
    s = unicodedata.normalize("NFKC", s or "").strip()
    out = []
    for ch in s:
        if ch.isalnum() or ch in "-_":
            out.append(ch)
        elif ch.isspace() or ch in "/\\.,;:()[]{}'\"|+*&^%$#@!?~`<>=":
            out.append("-")
    r = re.sub(r"-{2,}", "-", "".join(out)).strip("-")
    return (r[:maxlen] or "x").lower()


def relocate_quote(text: str, quote: str, hint_start: int | None = None) -> dict:
    """独立重定位一段引文。

    返回 {"found": bool, "start": int, "end": int, "mode": str}
    mode: exact | offset_hint | normalized | not_found
    优先按声明偏移核对；失败则做空白归一化后的检索；再失败返回 not_found。
    绝不"猜"一个位置——找不到就是找不到。
    """
    if not quote:
        return {"found": False, "start": -1, "end": -1, "mode": "empty_quote"}
    text = text or ""

    # 1) 精确子串
    if hint_start is not None and 0 <= hint_start <= len(text):
        end = hint_start + len(quote)
        if text[hint_start:end] == quote:
            return {"found": True, "start": hint_start, "end": end, "mode": "offset_hint"}
    i = text.find(quote)
    if i >= 0:
        return {"found": True, "start": i, "end": i + len(quote), "mode": "exact"}

    # 2) 空白归一化后在归一化文本上检索，再映射回原串
    nq = norm_ws(quote)
    if not nq:
        return {"found": False, "start": -1, "end": -1, "mode": "empty_quote"}
    # 构造 归一化字符 -> 原索引 的映射
    buf, idxmap = [], []
    prev_space = False
    for i, ch in enumerate(text):
        if ch.isspace() or ch in "\u00a0\u3000":
            if prev_space:
                continue
            buf.append(" ")
            idxmap.append(i)
            prev_space = True
        else:
            buf.append(ch)
            idxmap.append(i)
            prev_space = False
    ntext = "".join(buf)
    j = ntext.find(nq)
    if j >= 0:
        s0 = idxmap[j]
        e0 = idxmap[j + len(nq) - 1] + 1
        return {"found": True, "start": s0, "end": e0, "mode": "normalized"}
    return {"found": False, "start": -1, "end": -1, "mode": "not_found"}


def make_quote(text: str, start: int, end: int, maxlen: int = 240) -> str:
    """从原文截取一段不超过 maxlen 的短引，尽量在句边界收口。"""
    frag = (text or "")[start:end]
    if len(frag) <= maxlen:
        return frag
    cut = frag[:maxlen]
    for sep in ("。", "；", ". ", "; "):
        k = cut.rfind(sep)
        if k > maxlen * 0.4:
            return cut[: k + len(sep)].strip()
    return cut.strip()


# ---------------------------------------------------------------- B. JATS 解析

_TAG = re.compile(r"\{[^}]*\}")


def _local(tag: str) -> str:
    return _TAG.sub("", tag)


def _itertext_clean(el) -> str:
    """按文档顺序取文本，跳过 <title>，但保留其 tail。

    修复（第 02 轮）：旧实现用 el.iter() 逐节点追加 text/tail，遇到嵌套行内标记
    （如 <italic>in <bold>vivo</bold></italic>）会先输出 italic.tail 再输出 bold.text，
    导致文本错序与丢字。改为递归按子节点顺序拼接。
    """

    def walk(node) -> list:
        parts = [node.text or ""]
        for ch in list(node):
            if _local(ch.tag) == "title":
                parts.append(ch.tail or "")
                continue
            parts.extend(walk(ch))
            parts.append(ch.tail or "")
        return parts

    return norm_ws("".join(walk(el)))


def _find_title(sec) -> str:
    for ch in sec:
        if _local(ch.tag) == "title":
            return norm_ws("".join(ch.itertext()))
    return ""


def parse_jats(xml_text: str, source_id: str) -> list[dict]:
    """解析 JATS XML，返回段落记录。

    段落 = <abstract>/<body> 下最内层的 <p>，或 <sec> 的直接 <p>。
    段落 ID 优先取 org JATS 的 @id；无 @id 时按 顺序+哈希 生成，并标 paragraph_id_origin=generated。
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"JATS_XML_PARSE_ERROR: {exc}") from exc

    recs: list[dict] = []
    order = 0

    def walk(node, section: str):
        nonlocal order
        for ch in list(node):
            tag = _local(ch.tag)
            if tag == "sec":
                title = _find_title(ch) or section
                walk(ch, title)
            elif tag == "p":
                txt = _itertext_clean(ch)
                if not txt:
                    continue
                pid = (ch.get("id") or "").strip()
                origin = "jats"
                if not pid:
                    pid = f"gen-{order:04d}-{sha1_short(txt, 6)}"
                    origin = "generated"
                recs.append(
                    {
                        "source_id": source_id,
                        "paragraph_id": pid,
                        "paragraph_id_origin": origin,
                        "section": section or "Body",
                        "order": order,
                        "text": txt,
                        "char_len": len(txt),
                    }
                )
                order += 1

    # abstract
    for ab in root.iter():
        if _local(ab.tag) == "abstract":
            walk(ab, "Abstract")
    # body
    for body in root.iter():
        if _local(body.tag) == "body":
            walk(body, "Body")

    # 兜底：无 abstract/body 结构时，收集所有 p
    if not recs:
        for p in root.iter():
            if _local(p.tag) == "p":
                txt = _itertext_clean(p)
                if not txt:
                    continue
                pid = (p.get("id") or "").strip()
                recs.append(
                    {
                        "source_id": source_id,
                        "paragraph_id": pid or f"gen-{order:04d}-{sha1_short(txt, 6)}",
                        "paragraph_id_origin": "jats" if pid else "generated",
                        "section": "Body",
                        "order": order,
                        "text": txt,
                        "char_len": len(txt),
                    }
                )
                order += 1
    return recs


# ---------------------------------------------------------------- C. 案例装载

MATERIAL_FILES = [
    ("primary", ["primary-material.json", "primary_material.json"]),
    ("secondary", ["secondary-material.json", "secondary_material.json"]),
]
MANIFEST_FILES = ["corpus-manifest.json", "corpus_manifest.json"]


def _read_json(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _dig_text(obj, depth=0):
    """从 material.json / case.json 的任意嵌套里挖出 JATS XML 字符串。"""
    if depth > 6:
        return None
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith("<") and ("<article" in s[:400] or "<body" in s[:400] or "<sec" in s[:400]):
            return obj
        return None
    if isinstance(obj, dict):
        for k in ("xml", "jats", "jats_xml", "content", "text", "full_text", "raw"):
            if k in obj:
                got = _dig_text(obj[k], depth + 1)
                if got:
                    return got
        for v in obj.values():
            got = _dig_text(v, depth + 1)
            if got:
                return got
    if isinstance(obj, list):
        for v in obj:
            got = _dig_text(v, depth + 1)
            if got:
                return got
    return None


def load_manifest(input_dir: str) -> dict:
    for name in MANIFEST_FILES:
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            data = _read_json(p)
            return data if isinstance(data, dict) else {"entries": data}
    return {}


def _manifest_index(manifest: dict) -> dict:
    """把 manifest 归一成 {source_id: {doi,title,authors,license,sha256}}。

    兼容 entries/papers/documents/corpus 等容器键，以及 DOI/title/authors 的常见别名。
    """
    items = []
    for key in ("entries", "papers", "documents", "corpus", "items", "materials"):
        if isinstance(manifest.get(key), list):
            items = manifest[key]
            break
    if not items and isinstance(manifest, list):
        items = manifest
    idx = {}
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        sid = str(it.get("source_id") or it.get("id") or it.get("key") or f"S{i+1}")
        idx[sid] = {
            "doi": it.get("doi") or it.get("DOI") or "",
            "title": it.get("title") or "",
            "authors": it.get("authors") or [],
            "license": it.get("license") or it.get("licence") or "",
            "sha256": it.get("sha256") or it.get("hash") or it.get("source_hash") or "",
            "file": it.get("file") or it.get("path") or it.get("filename") or "",
        }
    return idx


def _find_xml_for_source(obj, sid: str, doi: str = "", depth: int = 0):
    """在任意嵌套结构里找属于 sid（或 doi）的 JATS XML。

    只在 dict 的显式标识字段上匹配（source_id / sourceId / id / doi），
    不做"字符串里出现 sid 就算"的模糊匹配——那会把别的篇目错配过来。
    """
    if depth > 8:
        return None
    if isinstance(obj, dict):
        ids = {str(obj.get(k)).strip() for k in ("source_id", "sourceId", "id") if obj.get(k) is not None}
        hit = sid in ids or (doi and str(obj.get("doi") or "").strip() == doi)
        if hit:
            xml = _dig_text(obj)
            if xml:
                return xml
        for v in obj.values():
            got = _find_xml_for_source(v, sid, doi, depth + 1)
            if got:
                return got
    elif isinstance(obj, list):
        for v in obj:
            got = _find_xml_for_source(v, sid, doi, depth + 1)
            if got:
                return got
    return None


def load_case(input_dir: str) -> dict:
    """装载一个案例目录。返回 {case, manifest, sources, paragraphs, warnings}。"""
    warnings: list[str] = []
    case = {}
    for name in ("case.json", "task.json"):
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            case = _read_json(p)
            break
    if not case:
        warnings.append("CASE_JSON_MISSING: 未找到 case.json，按纯材料目录处理")

    manifest = load_manifest(input_dir)
    midx = _manifest_index(manifest)
    if not midx:
        warnings.append("MANIFEST_MISSING: 未找到 corpus-manifest.json，DOI/许可/哈希不可核对")

    sources: dict[str, dict] = {}
    paragraphs: list[dict] = []

    for label, names in MATERIAL_FILES:
        path = None
        for n in names:
            cand = os.path.join(input_dir, n)
            if os.path.isfile(cand):
                path = cand
                break
        if not path:
            warnings.append(f"MATERIAL_MISSING: {label} 材料文件缺失（尝试过 {names}）")
            continue
        raw = _read_json(path)
        xml = _dig_text(raw)
        if not xml:
            warnings.append(f"MATERIAL_NO_JATS: {os.path.basename(path)} 内未发现 JATS XML 文本")
            continue

        # source_id 优先取材料文件自带的，其次 manifest 顺序，最后 S1/S2
        sid = ""
        if isinstance(raw, dict):
            for k in ("source_id", "sourceId", "id"):
                if isinstance(raw.get(k), str) and raw[k].strip():
                    sid = raw[k].strip()
                    break
        if not sid:
            ordered = list(midx.keys())
            sid = ordered[0 if label == "primary" else 1] if len(ordered) > (0 if label == "primary" else 1) else ("S1" if label == "primary" else "S2")

        meta = dict(midx.get(sid, {}))
        if isinstance(raw, dict):
            for k in ("doi", "title", "authors", "license"):
                if not meta.get(k) and raw.get(k):
                    meta[k] = raw[k]
        meta.update({"source_id": sid, "role": label, "file": os.path.basename(path)})
        if not meta.get("doi"):
            warnings.append(f"DOI_MISSING: {sid} 无 DOI，跨篇对齐将缺少硬标识")
        sources[sid] = meta

        try:
            recs = parse_jats(xml, sid)
        except ValueError as exc:
            warnings.append(str(exc))
            continue
        for r in recs:
            r["paper_role"] = label
            r["doi"] = meta.get("doi", "")
        paragraphs.extend(recs)

    # 根 DOI/title/authors 归属校验：根字段只属于第一篇
    root_doi = case.get("doi") if isinstance(case, dict) else None
    if root_doi:
        first = next((s for s in sources.values() if s["role"] == "primary"), None)
        if first and first.get("doi") and root_doi != first.get("doi"):
            warnings.append(
                f"ROOT_METADATA_MISMATCH: 根 doi={root_doi} 与第一篇 doi={first.get('doi')} 不一致，"
                "禁止把根 DOI/标题/作者套到第二篇"
            )

    gen = [p for p in paragraphs if p["paragraph_id_origin"] == "generated"]
    if gen:
        warnings.append(f"PARAGRAPH_ID_GENERATED: {len(gen)} 段缺少组织方 JATS @id，已按顺序+哈希生成并标注")

    # 第 02 轮补充：若某篇有元数据但解析出 0 段，必须显式告警，不能静默当成"该篇没有内容"。
    # 同时尝试从 material.json（题面称之为"正文段落汇总索引"）中兜底取该篇 XML。
    got = {p["source_id"] for p in paragraphs}
    missing = [sid for sid in sources if sid not in got]
    if missing:
        mp = os.path.join(input_dir, "material.json")
        recovered = []
        if os.path.isfile(mp):
            idx_raw = _read_json(mp)
            for sid in list(missing):
                xml = _find_xml_for_source(idx_raw, sid, sources[sid].get("doi", ""))
                if not xml:
                    continue
                try:
                    recs = parse_jats(xml, sid)
                except ValueError as exc:
                    warnings.append(str(exc))
                    continue
                if not recs:
                    continue
                role = sources[sid].get("role", "unknown")
                for r in recs:
                    r["paper_role"] = role
                    r["doi"] = sources[sid].get("doi", "")
                paragraphs.extend(recs)
                sources[sid]["file"] = sources[sid].get("file") or "material.json"
                recovered.append(sid)
                warnings.append(
                    f"MATERIAL_FROM_INDEX: {sid} 的 JATS 正文取自 material.json（索引文件），"
                    "已标注来源；请人工确认这与 primary/secondary-material.json 是否同一版本"
                )
        for sid in missing:
            if sid not in recovered:
                warnings.append(
                    f"SOURCE_NO_PARAGRAPHS: {sid} 有元数据但解析出 0 段（JATS 结构可能不含 <p>，"
                    "或正文放在未识别的字段里）；该篇不会贡献任何节点/边"
                )

    # Some cases provide the same JATS material under case-specific filenames.
    # Discover real files only when the declared layout yielded no paragraphs.
    if not paragraphs:
        excluded = {"case.json", "task.json", "corpus-manifest.json",
                    "corpus_manifest.json", "material.json"}
        for name in sorted(os.listdir(input_dir)):
            path = os.path.join(input_dir, name)
            if name in excluded or not os.path.isfile(path):
                continue
            try:
                if name.lower().endswith(".json"):
                    raw = _read_json(path)
                    xml = _dig_text(raw)
                elif name.lower().endswith(".xml"):
                    raw = {}
                    with open(path, "r", encoding="utf-8") as fh:
                        xml = fh.read()
                else:
                    continue
            except (OSError, ValueError, UnicodeError):
                continue
            if not xml:
                continue
            sid = (raw.get("source_id") or raw.get("sourceId") or raw.get("id")) if isinstance(raw, dict) else None
            sid = str(sid or f"S{len(sources) + 1}")
            if sid in sources and sources[sid].get("file") != name:
                sid = f"S{len(sources) + 1}"
            try:
                recs = parse_jats(xml, sid)
            except ValueError as exc:
                warnings.append(str(exc))
                continue
            if not recs:
                continue
            meta = dict(midx.get(sid, {}))
            if isinstance(raw, dict):
                for key in ("doi", "title", "authors", "license"):
                    if not meta.get(key) and raw.get(key):
                        meta[key] = raw[key]
            meta.update({"source_id": sid, "role": "discovered", "file": name})
            sources[sid] = meta
            for rec in recs:
                rec["paper_role"] = "discovered"
                rec["doi"] = meta.get("doi", "")
            paragraphs.extend(recs)
            warnings.append(f"MATERIAL_DISCOVERED: 从 {name} 读取 {len(recs)} 段 JATS；请核对来源身份")

    return {
        "case": case,
        "manifest": manifest,
        "manifest_index": midx,
        "sources": sources,
        "paragraphs": paragraphs,
        "warnings": warnings,
    }


def paragraph_index(paragraphs: list[dict]) -> dict:
    return {(p["source_id"], p["paragraph_id"]): p for p in paragraphs}


# ---------------------------------------------------------------- D. 稳定 ID

def stable_id(prefix: str, *parts: str, n: int = 8) -> str:
    """确定性 ID：同输入必得同 ID，跨次运行可复现。"""
    basis = "\x1f".join(("" if p is None else str(p)) for p in parts)
    return f"{prefix}:{slug(parts[0] if parts else prefix, 24)}-{sha1_short(basis, n)}"


def node_id(etype: str, canonical: str, scope: str = "global") -> str:
    return stable_id(f"E{etype[:2].upper()}", norm_ws(canonical).casefold(), scope)


def edge_id(rtype: str, s: str, o: str, src: str, pid: str) -> str:
    return stable_id("R", rtype, s, o, src, pid)


# ---------------------------------------------------------------- E. 词表

ENTITY_TYPES = [
    "Researcher",   # 研究者（作者/被引研究者）
    "Material",     # 材料、样品、药物、试剂、数据资源
    "Method",       # 方法、模型、算法、技术
    "Task",         # 任务、研究目标
    "Metric",       # 指标、度量
    "Finding",      # 结论、发现、主张
    "Dataset",      # 数据集、队列
    "Condition",    # 实验条件、剂量、时间窗、人群
    "Organism",     # 物种/生物体（生命科学常用）
]

RELATION_TYPES = {
    # type: (说明, 是否允许跨篇, 方向语义)
    "USES": ("主体在本文中使用该材料/方法/数据集", True, "agent->instrument"),
    "EVALUATES_ON": ("在指定数据集/任务/样本上评估", True, "method->dataset"),
    "MEASURED_BY": ("结论/性能由该指标度量", True, "finding->metric"),
    "OUTPERFORMS": ("在同一可比条件下优于对照（必须有同条件证据）", False, "method->method"),
    "COMPARES_WITH": ("与对照进行比较（不蕴含优劣）", True, "method->method"),
    "SUPPORTS": ("证据支持该结论", True, "finding->finding"),
    "CONTRADICTS": ("与该结论冲突（源内或跨源）", True, "finding->finding"),
    "PART_OF": ("组成/上下位关系", True, "part->whole"),
    "AUTHORED_BY": ("论文/结论归属于该研究者", True, "work->researcher"),
    "ALIAS_OF": ("同一实体的别名/缩写（仅用于已论证的合并）", True, "alias->canonical"),
}

MERGE_BASES = {
    "explicit_alias": "原文显式声明 A 即 B（如 “X (hereafter Y)”）",
    "abbrev_expansion": "缩写与全称在同篇内被显式给出",
    "shared_external_id": "共享同一 DOI/登记号/本体 ID",
    "author_declared": "作者在方法或脚注中声明为同一对象",
    "ontology_match": "映射到同一受控词表条目且原文无冲突",
}

FORBIDDEN_MERGE_BASES = {
    "generic_term": "仅因通用方法/材料词面相同（如 “随机森林”“血清样本”）",
    "cooccurrence": "仅因同段共现",
    "same_surface": "仅因字面同名但未论证同一指称",
}

STATUS_ENUM = ["success", "partial", "unable_to_determine", "refused", "failed"]

# ---------------------------------------------------------------- F. 文本判据（启发式，需声明边界）

NEGATION_MARKERS = ["not ", "no ", "never", "none of", "fail to", "failed to", "cannot", "unable to",
                    "未", "不", "没有", "无法", "并未", "尚未"]
MODAL_MARKERS = ["may ", "might ", "could ", "possibly", "presumably", "likely", "suggest",
                 "可能", "推测", "或许", "似乎", "有待", "尚需"]
PASSIVE_MARKERS = ["was outperformed by", "were outperformed by", "is outperformed by",
                   "被", "受到", "由", "compared with", "compared to", "与"]

DIRECTIONAL_TYPES = {"OUTPERFORMS", "COMPARES_WITH", "USES", "EVALUATES_ON", "MEASURED_BY"}


_WORDCHAR = re.compile(r"[0-9A-Za-z]")


def _is_ascii_word_surface(s: str) -> bool:
    return bool(s) and all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in s)


def find_surfaces(text: str, surfaces: list[str]) -> list[dict]:
    """在文本中定位若干表面形式（大小写不敏感）。

    第 02 轮修复：对纯 ASCII 字母数字表面形式加词边界约束。
    旧实现用子串查找，'RF' 会在 'PERFORMANCE' 内被命中（PER|RF|ORMANCE），
    进而污染方向判定。含空格/标点的多词表面形式仍按子串匹配（边界无意义）。
    """
    hits = []
    low = (text or "").casefold()
    n = len(low)
    for s in surfaces:
        s = (s or "").strip()
        if not s:
            continue
        needle = s.casefold()
        strict = _is_ascii_word_surface(s)
        i = low.find(needle)
        while i >= 0:
            j = i + len(needle)
            if strict:
                left_ok = i == 0 or not _WORDCHAR.match(low[i - 1])
                right_ok = j >= n or not _WORDCHAR.match(low[j])
                if not (left_ok and right_ok):
                    i = low.find(needle, i + 1)
                    continue
            hits.append({"surface": s, "start": i, "end": j})
            i = low.find(needle, i + 1)
    return sorted(hits, key=lambda x: x["start"])


def has_any(text: str, markers: list[str]) -> list[str]:
    """返回文本中命中的标记词。

    第 02 轮修复：ASCII 标记词改用词边界匹配（`\\b`），避免
    'no' 命中 'not'/'none'、'may' 命中 'dismay' 这类子串污染；
    CJK 标记（未/不/可能…）仍按子串匹配，因为中文无空格分词。
    标记词本身的多词形式（'compared with'）保留内部空格。
    """
    t = text or ""
    low = t.casefold()
    found = []
    for m in markers:
        key = m.strip()
        if not key:
            continue
        if key.isascii():
            pat = r"(?<![0-9a-z])" + re.escape(key.casefold()) + r"(?![0-9a-z])"
            if re.search(pat, low):
                found.append(m)
        elif key.casefold() in low:
            found.append(m)
    return found


def check_direction(text: str, s_surfaces: list[str], o_surfaces: list[str], rtype: str) -> dict:
    """启发式方向核对。

    规则（须在文档中声明为启发式，非句法解析）：
    - 只对 DIRECTIONAL_TYPES 生效；
    - 主体与客体表面形式都在句中出现时，比较首次出现位置：主体在前视为主动语序（ok）；
    - 客体在前时，若句中有被动/对照标记（被、by、compared with…）则视为被动语序（ok_passive）；
    - 否则判定为疑似反向（reversed）。
    - 只有一方出现时无法判断（undecidable），不据此否决，但记为证据不完整。
    """
    if rtype not in DIRECTIONAL_TYPES:
        return {"ok": True, "reason": "not_directional", "s_pos": None, "o_pos": None}
    s_hits = find_surfaces(text, s_surfaces)
    o_hits = find_surfaces(text, o_surfaces)
    if not s_hits and not o_hits:
        return {"ok": False, "reason": "neither_surface_present", "s_pos": None, "o_pos": None}
    if not s_hits or not o_hits:
        return {"ok": True, "reason": "undecidable_one_side", "s_pos": s_hits[0]["start"] if s_hits else None,
                "o_pos": o_hits[0]["start"] if o_hits else None}
    sp, op = s_hits[0]["start"], o_hits[0]["start"]
    if sp <= op:
        return {"ok": True, "reason": "active_order", "s_pos": sp, "o_pos": op}
    if has_any(text, PASSIVE_MARKERS):
        return {"ok": True, "reason": "passive_order", "s_pos": sp, "o_pos": op}
    return {"ok": False, "reason": "reversed_order", "s_pos": sp, "o_pos": op}


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def numeric_grounded(text: str, value) -> bool:
    """数值是否在原文出现（允许 0.18 与 .18、1,000 与 1000 等写法）。"""
    if value is None or value == "":
        return True
    s = str(value).strip().replace(",", "")
    if s in (text or ""):
        return True
    try:
        f = float(s)
    except ValueError:
        return False
    for m in _NUM.finditer(text or ""):
        try:
            if abs(float(m.group(0)) - f) < 1e-12:
                return True
        except ValueError:
            continue
    return False


def dumps(obj, **kw) -> str:
    kw.setdefault("ensure_ascii", False)
    kw.setdefault("indent", 2)
    return json.dumps(obj, **kw)
