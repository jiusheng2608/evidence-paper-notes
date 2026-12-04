#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_graph.py — 由「模型抽取的 claims」+「真实段落」构建知识图谱。

这是本题的核心：模型只负责"提出候选"（claims.json），脚本负责"证伪"。
任何引文无法在声称的段落中重定位，一律拒绝入图（记入 rejected）。

用法：
    python build_graph.py --work /app/work --claims claims.json --out /app/output

输入 claims.json（模型产出，结构见 references/claim-spec.md）：
{
  "entities": [
    {"type": "Method", "canonical": "...", "aliases": ["..."],
     "mentions": [{"source_id":"S1","paragraph_id":"p-3","quote":"...","offset":123}],
     "provenance_kind": "stated"}
  ],
  "relations": [
    {"type": "USES", "subject": "<canonical 或 entity_ref>", "object": "...",
     "evidence": [{"source_id":"S1","paragraph_id":"p-3","quote":"..."}],
     "conditions": "", "asserted_by": "authors", "provenance_kind": "stated"}
  ],
  "merges": [
    {"kept": "<canonical>", "absorbed": ["<canonical>"], "basis": "abbrev_expansion",
     "evidence": [{"source_id":"S1","paragraph_id":"p-2","quote":"..."}]}
  ],
  "non_merges": [
    {"a": "...", "b": "...", "reason": "different_dataset", "evidence": [...]}
  ]
}

输出：
    graph.json       节点 + 边 + 合并记录 + 拒绝记录
    graph.jsonld     JSON-LD 序列化
    graph.nt         N-Triples
    build_report.json 计数与拒绝原因
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

# 第 02 轮补正：本包会被评测器装到 /skills/ 下直接运行，import kg_core 会在包内
# 生成 __pycache__/*.pyc（二进制，计入 50 文件 / 2MB 限额）。必须在导入前禁止。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402


# ------------------------------------------------------------------ 证据核验

def verify_evidence(ev_list, pidx, required=True):
    """把一组声明证据逐条重定位。返回 (verified, problems)。"""
    verified, problems = [], []
    if not ev_list:
        if required:
            problems.append("NO_EVIDENCE")
        return verified, problems
    for ev in ev_list:
        sid = (ev or {}).get("source_id", "")
        pid = (ev or {}).get("paragraph_id", "")
        quote = (ev or {}).get("quote", "")
        para = pidx.get((sid, pid))
        if para is None:
            problems.append(f"SOURCE_NOT_FOUND:{sid}/{pid}")
            continue
        if not quote:
            problems.append(f"EMPTY_QUOTE:{sid}/{pid}")
            continue
        loc = K.relocate_quote(para["text"], quote, ev.get("offset"))
        if not loc["found"]:
            problems.append(f"QUOTE_NOT_IN_SOURCE:{sid}/{pid}")
            continue
        verified.append(
            {
                "source_id": sid,
                "paragraph_id": pid,
                "section": para["section"],
                "paragraph_id_origin": para["paragraph_id_origin"],
                "start": loc["start"],
                "end": loc["end"],
                "quote": para["text"][loc["start"]: loc["end"]],
                "relocate_mode": loc["mode"],
                "offset_adjusted": loc["mode"] != "offset_hint" and ev.get("offset") is not None,
            }
        )
    return verified, problems


AFFIRMATIVE_TYPES = {"OUTPERFORMS", "SUPPORTS", "USES", "EVALUATES_ON"}


def verify_attributes(attrs, pidx):
    """核验数值属性：value 必须真实出现在所引段落，单位原样保留，不得换算或补造。"""
    ok, problems = [], []
    for a in attrs or []:
        sid, pid = a.get("source_id", ""), a.get("paragraph_id", "")
        para = pidx.get((sid, pid))
        if para is None:
            problems.append(f"ATTR_SOURCE_NOT_FOUND:{sid}/{pid}")
            continue
        if not K.numeric_grounded(para["text"], a.get("value")):
            problems.append(f"ATTR_VALUE_NOT_IN_SOURCE:{a.get('name')}={a.get('value')} @{sid}/{pid}")
            continue
        ok.append({"name": a.get("name", ""), "value": a.get("value"),
                   "unit": a.get("unit", ""), "source_id": sid, "paragraph_id": pid,
                   "section": para["section"]})
    return ok, problems


# ------------------------------------------------------------------ 主流程

def build(claims, paragraphs, sources):
    pidx = K.paragraph_index(paragraphs)
    # 未在 sources 中的 source_id 无法通过 pidx 校验，因此不需要单独的 valid_sids 集合。

    nodes, rejected = [], []
    # 关键：键必须含类型。仅按字面合并会把"PRISM 数据集"与"PRISM 软件"错误并成一个节点。
    by_key: dict[tuple, dict] = {}

    def resolve(ref: str):
        """把 claims 里的引用解析成节点。支持 "Type:label" 精确写法与唯一字面匹配。

        返回 (node, reason)；reason 非空表示失败或歧义，绝不静默取第一个。

        第 02 轮修复：只有冒号前是合法实体类型时才按 "Type:label" 解析。
        旧实现无条件 split(":", 1)，导致 canonical 本身含冒号（如
        "PRISM: a Python package"）时把 "PRISM" 当成类型而解析失败。
        """
        ref = K.norm_ws(ref or "")
        if not ref:
            return None, "EMPTY_REFERENCE"
        if ":" in ref:
            t, l = ref.split(":", 1)
            if t.strip().casefold() in {x.casefold() for x in K.ENTITY_TYPES}:
                t, l = t.strip().casefold(), K.norm_ws(l).casefold()
                for (kt, kl), n in by_key.items():
                    if kt.casefold() == t and kl == l:
                        return n, ""
                return None, f"REF_NOT_FOUND:{ref}"
        cands = [n for (kt, kl), n in by_key.items() if kl == ref.casefold()]
        if len(cands) == 1:
            return cands[0], ""
        if len(cands) > 1:
            return None, f"AMBIGUOUS_REFERENCE:{ref}（同名多类型，须写成 Type:label）"
        return None, f"REF_NOT_FOUND:{ref}"

    for i, e in enumerate(claims.get("entities") or []):
        etype = e.get("type", "")
        canon = K.norm_ws(e.get("canonical", ""))
        if etype not in K.ENTITY_TYPES:
            rejected.append({"kind": "entity", "index": i, "canonical": canon,
                             "reasons": [f"BAD_TYPE:{etype}"]})
            continue
        if not canon:
            rejected.append({"kind": "entity", "index": i, "canonical": "",
                             "reasons": ["EMPTY_CANONICAL"]})
            continue

        mentions, problems = verify_evidence(e.get("mentions") or [], pidx, required=True)
        if problems:
            rejected.append({"kind": "entity", "index": i, "canonical": canon,
                             "reasons": problems})
            continue

        attrs, a_problems = verify_attributes(e.get("attributes") or [], pidx)
        if a_problems:
            rejected.append({"kind": "entity", "index": i, "canonical": canon,
                             "reasons": a_problems})
            continue

        # 实体提及必须与 canonical 或别名之一字面相关，防止"名字对不上原文"
        surfaces = [m["quote"] for m in mentions]
        canon_key = canon.casefold()
        alias_lower = [K.norm_ws(a).casefold() for a in (e.get("aliases") or [])]
        grounded = any(
            canon_key in s.casefold() or any(a and a in s.casefold() for a in alias_lower)
            for s in surfaces
        )
        if not grounded:
            rejected.append({"kind": "entity", "index": i, "canonical": canon,
                             "reasons": ["SURFACE_NOT_GROUNDED: canonical/alias 未出现在所引原句"]})
            continue

        nid = K.node_id(etype, canon)
        key = (etype, canon_key)
        if key in by_key:
            # 同类型同 canonical 重复声明 -> 合并提及，不产生重复节点
            by_key[key]["mentions"].extend(mentions)
            for a in e.get("aliases") or []:
                if a not in by_key[key]["aliases"]:
                    by_key[key]["aliases"].append(a)
            continue

        node = {
            "id": nid,
            "type": etype,
            "label": canon,
            "aliases": list(dict.fromkeys([K.norm_ws(a) for a in (e.get("aliases") or []) if a])),
            "mentions": mentions,
            "attributes": attrs,
            "provenance_kind": "stated",
            "confidence": round(float(e.get("confidence", 0.9)), 3),
            "source_ids": sorted({m["source_id"] for m in mentions}),
            "notes": e.get("notes", ""),
        }
        nodes.append(node)
        by_key[key] = node

    # ---- 合并记录（先做合并，再建边）
    merges = []
    for m in claims.get("merges") or []:
        basis = m.get("basis", "")
        ev, problems = verify_evidence(m.get("evidence") or [], pidx, required=True)
        if basis in K.FORBIDDEN_MERGE_BASES:
            rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": m.get("absorbed"),
                             "reasons": [f"FORBIDDEN_MERGE_BASIS:{basis}"]})
            continue
        if basis not in K.MERGE_BASES:
            rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": m.get("absorbed"),
                             "reasons": [f"UNKNOWN_MERGE_BASIS:{basis}"]})
            continue
        if problems:
            rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": m.get("absorbed"),
                             "reasons": problems})
            continue
        target, r_reason = resolve(m.get("kept", ""))
        if target is None:
            rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": m.get("absorbed"),
                             "reasons": [f"KEPT_{r_reason}"]})
            continue
        applied = []
        for a in (m.get("absorbed") or []):
            src_node, s_reason = resolve(a)
            if src_node is None:
                rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": [a],
                                 "reasons": [f"ABSORBED_{s_reason}"]})
                continue
            if src_node["id"] == target["id"]:
                continue
            if src_node["type"] != target["type"]:
                rejected.append({"kind": "merge", "kept": m.get("kept"), "absorbed": [a],
                                 "reasons": ["TYPE_MISMATCH: 不同类型不得合并（需先统一类型或记为 non_merge）"]})
                continue
            # 别名与提及并入，节点删除
            for al in [src_node["label"]] + src_node["aliases"]:
                if al and al not in target["aliases"] and K.norm_ws(al).casefold() != K.norm_ws(target["label"]).casefold():
                    target["aliases"].append(al)
            target["mentions"].extend(src_node["mentions"])
            target["attributes"].extend(src_node.get("attributes") or [])
            target["source_ids"] = sorted(set(target["source_ids"]) | set(src_node["source_ids"]))
            applied.append({"absorbed_id": src_node["id"], "absorbed_label": src_node["label"]})
            nodes = [n for n in nodes if n["id"] != src_node["id"]]
            by_key.pop((src_node["type"], K.norm_ws(src_node["label"]).casefold()), None)
        if applied:
            merges.append({
                "merge_id": K.stable_id("M", target["id"], basis),
                "kept": target["id"], "kept_label": target["label"],
                "absorbed": applied, "basis": basis,
                "basis_note": K.MERGE_BASES[basis],
                "evidence": ev,
                "cross_paper": len({x["source_id"] for x in ev}) > 1,
            })

    # ---- 边
    edges = []
    for i, r in enumerate(claims.get("relations") or []):
        rtype = r.get("type", "")
        sn, s_reason = resolve(r.get("subject", ""))
        on, o_reason = resolve(r.get("object", ""))
        reasons = []
        if rtype not in K.RELATION_TYPES:
            reasons.append(f"BAD_RELATION_TYPE:{rtype}")
        if sn is None:
            reasons.append(f"SUBJECT_{s_reason}")
        if on is None:
            reasons.append(f"OBJECT_{o_reason}")
        ev, problems = verify_evidence(r.get("evidence") or [], pidx, required=True)
        reasons.extend(problems)
        if sn is not None and on is not None and sn["id"] == on["id"]:
            reasons.append("SELF_LOOP")

        # 连得对：证据句必须至少提到主体或客体之一，且方向不得与原文语序相反
        direction = {}
        if sn is not None and on is not None:
            s_surf = [sn["label"]] + sn["aliases"]
            o_surf = [on["label"]] + on["aliases"]
            joined = " ".join(x["quote"] for x in ev) if ev else ""
            direction = K.check_direction(joined, s_surf, o_surf, rtype)
            if direction["reason"] == "neither_surface_present":
                reasons.append("EDGE_SURFACE_NOT_GROUNDED: 证据句未提及主体或客体，关系无法定位")
            elif direction["reason"] == "reversed_order":
                reasons.append("REVERSED_DIRECTION: 证据句中客体先于主体且无被动标记，疑似方向写反")
            # 否定 / 模态：肯定型关系不得用含否定的句子支撑
            negs = K.has_any(joined, K.NEGATION_MARKERS)
            if negs and rtype in AFFIRMATIVE_TYPES:
                reasons.append(f"NEGATION_MISMATCH: 证据句含否定词 {negs}，不能支撑肯定型关系 {rtype}")

        if reasons:
            rejected.append({"kind": "relation", "index": i, "type": rtype,
                             "subject": r.get("subject"), "object": r.get("object"),
                             "reasons": reasons})
            continue

        ev_sources = {x["source_id"] for x in ev}
        cross = len(ev_sources) > 1
        spec = K.RELATION_TYPES[rtype]
        if cross and not spec[1]:
            rejected.append({"kind": "relation", "index": i, "type": rtype,
                             "subject": r.get("subject"), "object": r.get("object"),
                             "reasons": [f"CROSS_PAPER_NOT_ALLOWED:{rtype}（该关系要求同条件同篇证据）"]})
            continue

        strength = r.get("evidence_strength") or ("direct" if r.get("asserted_by", "authors") == "authors" else "indirect")
        joined_all = " ".join(x["quote"] for x in ev)
        modals = K.has_any(joined_all, K.MODAL_MARKERS)
        if modals:
            strength = "weak"
        edges.append({
            "id": K.edge_id(rtype, sn["id"], on["id"], ev[0]["source_id"], ev[0]["paragraph_id"]),
            "type": rtype,
            "direction": "subject->object",
            "subject": sn["id"], "subject_label": sn["label"],
            "object": on["id"], "object_label": on["label"],
            "conditions": r.get("conditions", ""),
            "asserted_by": r.get("asserted_by", "authors"),
            "provenance_kind": r.get("provenance_kind", "stated"),
            "evidence_strength": strength,
            "modality_markers": modals,
            "direction_check": direction.get("reason", ""),
            "evidence": ev,
            "cross_paper": cross,
        })

    # 去重（同 type+subject+object+首证据）
    seen, dedup = set(), []
    for e in edges:
        k = (e["type"], e["subject"], e["object"], e["evidence"][0]["source_id"], e["evidence"][0]["paragraph_id"])
        if k in seen:
            rejected.append({"kind": "relation", "type": e["type"], "subject": e["subject_label"],
                             "object": e["object_label"], "reasons": ["DUPLICATE_EDGE"]})
            continue
        seen.add(k)
        dedup.append(e)
    edges = dedup

    graph = {
        "schema_version": "kg-draft-1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "serialization_note": (
            "graph.jsonld 承载全部字段（含 skos:altLabel、kg:start/end、provenanceKind 等）；"
            "graph.nt 只承载核心事实三元组（rdf:type / prefLabel / subject / object / quote / jatsParagraphId），"
            "是子集而非等价表示。两者节点数与边数必须一致，三元组数不必相等。"
        ),
        "sources": sources,
        "nodes": sorted(nodes, key=lambda x: x["id"]),
        "edges": sorted(edges, key=lambda x: x["id"]),
        "merges": merges,
        "non_merges": claims.get("non_merges") or [],
        "counts": {"nodes": len(nodes), "edges": len(edges), "merges": len(merges),
                   "rejected": len(rejected)},
    }
    return graph, rejected


# ------------------------------------------------------------------ 序列化

def to_jsonld(graph):
    ctx = {
        "@vocab": "https://example.org/kg#",
        "kg": "https://example.org/kg#",
        "prov": "http://www.w3.org/ns/prov#",
        "skos": "http://www.w3.org/2004/02/skos/core#",
        "source_id": "kg:sourceId",
        "paragraph_id": "kg:jatsParagraphId",
        "quote": "kg:verbatimQuote",
    }
    out = {"@context": ctx, "@graph": []}
    for n in graph["nodes"]:
        out["@graph"].append({
            "@id": n["id"], "@type": f"kg:{n['type']}",
            "skos:prefLabel": n["label"],
            "skos:altLabel": n["aliases"],
            "kg:provenanceKind": n["provenance_kind"],
            "kg:mentions": [
                {"source_id": m["source_id"], "paragraph_id": m["paragraph_id"],
                 "kg:section": m["section"], "quote": m["quote"],
                 "kg:start": m["start"], "kg:end": m["end"]}
                for m in n["mentions"]
            ],
        })
    for e in graph["edges"]:
        out["@graph"].append({
            "@id": e["id"], "@type": f"kg:{e['type']}",
            "kg:subject": {"@id": e["subject"]},
            "kg:object": {"@id": e["object"]},
            "kg:conditions": e["conditions"],
            "kg:assertedBy": e["asserted_by"],
            "kg:provenanceKind": e["provenance_kind"],
            "kg:evidenceStrength": e["evidence_strength"],
            "kg:evidence": [
                {"source_id": x["source_id"], "paragraph_id": x["paragraph_id"],
                 "kg:section": x["section"], "quote": x["quote"]}
                for x in e["evidence"]
            ],
        })
    return out


def _nt_escape(s):
    return (s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def to_nt(graph):
    lines = []
    NS = "https://example.org/kg#"
    for n in graph["nodes"]:
        s = f"<{NS}{n['id']}>"
        lines.append(f"{s} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{NS}{n['type']}> .")
        lines.append(f'{s} <http://www.w3.org/2004/02/skos/core#prefLabel> "{_nt_escape(n["label"])}" .')
        for m in n["mentions"]:
            lines.append(f'{s} <{NS}quote> "{_nt_escape(m["quote"])}" .')
            lines.append(f'{s} <{NS}jatsParagraphId> "{_nt_escape(m["paragraph_id"])}" .')
    for e in graph["edges"]:
        s = f"<{NS}{e['id']}>"
        lines.append(f"{s} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{NS}{e['type']}> .")
        lines.append(f"{s} <{NS}subject> <{NS}{e['subject']}> .")
        lines.append(f"{s} <{NS}object> <{NS}{e['object']}> .")
        for x in e["evidence"]:
            lines.append(f'{s} <{NS}quote> "{_nt_escape(x["quote"])}" .')
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--claims", default="claims.json")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args()

    t0 = time.time()
    os.makedirs(args.out, exist_ok=True)

    def _load(name):
        p = name if os.path.isabs(name) else os.path.join(args.work, name)
        if not os.path.isfile(p):
            # 第 02 轮修复：退出码统一为数字 4（"必需产物缺失"），
            # 旧写法 raise SystemExit("字符串") 会得到退出码 1 且把信息塞进 stderr 顶部。
            print(f"ERROR MISSING: {p}", file=sys.stderr)
            raise SystemExit(4)
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)

    paragraphs = _load("paragraphs.json")
    sources = _load("sources.json")
    claims = _load(args.claims)

    graph, rejected = build(claims, paragraphs, sources)

    for name, content in (("graph.json", K.dumps(graph)),
                          ("graph.jsonld", K.dumps(to_jsonld(graph))),
                          ("graph.nt", to_nt(graph))):
        with open(os.path.join(args.out, name), "w", encoding="utf-8") as f:
            f.write(content)

    report = {
        "stage": "build",
        # 第 02 轮修正：status 只描述"是否产出图谱"，不再把"存在被拒候选"当成 partial。
        # 被拒候选是正常工作结果，其数量单独由 counts.rejected 与 rejected 列表表达。
        "status": "success" if graph["nodes"] else "empty",
        "counts": graph["counts"],
        "rejected": rejected,
        "elapsed_sec": round(time.time() - t0, 3),
    }
    with open(os.path.join(args.out, "build_report.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(report))

    print(f"build: nodes={graph['counts']['nodes']} edges={graph['counts']['edges']} "
          f"merges={graph['counts']['merges']} rejected={len(rejected)}")
    for r in rejected:
        print("  REJECT", r.get("kind"), r.get("canonical") or r.get("subject") or r.get("kept"),
              r.get("reasons"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
