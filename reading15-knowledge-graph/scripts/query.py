#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""query.py — 在已构建的图谱上执行真实查询，输出子图 + 证据 + 无法确定项。

题面要求"给出至少 3 个实际执行的查询及其结果和证据"。本脚本固定执行 5 类查询，
全部基于实际 graph.json 计算，不含预置答案：

  Q1 ENTITY_LOCATE   某类实体的全部提及位置与原文短引
  Q2 RELATION_TRACE  某条关系（类型+主体+客体）的方向、条件、证据句
  Q3 CROSS_ALIGN     跨篇合并记录（依据）与明确不得合并的冲突对
  Q4 EVIDENCE_BACKTRACE 指定节点的全部证据回溯（source_id/paragraph_id/quote）
  Q5 UNCERTAINTY     证据不足、跨篇受限、源内冲突与无法确定项

用法：python query.py --out /app/output
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# 第 02 轮补正：本包会被评测器装到 /skills/ 下直接运行，import kg_core 会在包内
# 生成 __pycache__/*.pyc（二进制，计入 50 文件 / 2MB 限额）。必须在导入前禁止。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402


def _load(p):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def run_queries(graph):
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    by_id = {n["id"]: n for n in nodes}
    out = []

    def ev_view(evs):
        return [
            {"source_id": e["source_id"], "paragraph_id": e["paragraph_id"],
             "section": e.get("section", ""), "quote": e["quote"],
             "char_range": [e.get("start"), e.get("end")]}
            for e in evs
        ]

    # ---------- Q1：按类型定位实体（取图中数量最多的实体类型，避免硬编码）----------
    type_counts = {}
    for n in nodes:
        type_counts[n["type"]] = type_counts.get(n["type"], 0) + 1
    top_type = max(type_counts, key=type_counts.get) if type_counts else None
    q1_results, q1_undet = [], []
    for n in nodes:
        if n["type"] != top_type:
            continue
        srcs = sorted({m["source_id"] for m in n["mentions"]})
        q1_results.append({
            "node_id": n["id"], "label": n["label"], "type": n["type"],
            "aliases": n["aliases"], "source_ids": srcs,
            "evidence": ev_view(n["mentions"]),
        })
    if top_type and len({len(r["source_ids"]) for r in q1_results}) == 1 and len(q1_results) > 0:
        q1_undet.append("该类型实体全部只出现在单一论文中，不存在跨篇同类型实体可对齐")
    if not nodes:
        q1_undet.append("图中没有任何节点，无法回答实体定位查询（上游抽取为空或全部候选被拒绝）")
    out.append({
        "query_id": "Q1_ENTITY_LOCATE",
        "question": f"图谱中数量最多的实体类型（{top_type}）共有哪些实体？各自在哪些论文、哪一段、哪句原文出现？",
        "cypher_like": f"MATCH (n:{top_type}) RETURN n.id, n.label, n.mentions",
        "results": q1_results,
        "undetermined": q1_undet,
        "result_count": len(q1_results),
    })

    # ---------- Q2：关系回溯（选证据最完整的一条边）----------
    q2_results, q2_undet = [], []
    ranked = sorted(edges, key=lambda e: (-len(e["evidence"]), e["type"]))
    for e in ranked[:5]:
        q2_results.append({
            "edge_id": e["id"], "type": e["type"],
            "subject": e["subject_label"], "object": e["object_label"],
            "direction": e["direction"], "conditions": e["conditions"],
            "asserted_by": e["asserted_by"], "provenance_kind": e["provenance_kind"],
            "evidence_strength": e["evidence_strength"],
            "evidence": ev_view(e["evidence"]),
        })
    for e in edges:
        if not e.get("conditions") and e["type"] in ("OUTPERFORMS", "COMPARES_WITH"):
            q2_undet.append(f"{e['type']}({e['subject_label']} -> {e['object_label']}) 未记录适用条件，"
                            "无法判断该比较在何种样本/设置下成立")
    if not edges:
        q2_undet.append("图中没有任何关系，无法回答关系类查询")
    out.append({
        "query_id": "Q2_RELATION_TRACE",
        "question": "证据最充分的几条关系分别是什么类型、方向如何、在什么条件下成立、原文哪一句支撑？",
        "cypher_like": "MATCH (a)-[r]->(b) RETURN r.type, a.label, b.label, r.conditions, r.evidence ORDER BY size(r.evidence) DESC LIMIT 5",
        "results": q2_results,
        "undetermined": q2_undet,
        "result_count": len(q2_results),
    })

    # ---------- Q3：跨篇对齐与不得合并 ----------
    merges = graph.get("merges") or []
    non_merges = graph.get("non_merges") or []
    q3_results = []
    for m in merges:
        q3_results.append({
            "kind": "merge", "merge_id": m["merge_id"],
            "kept": m["kept_label"],
            "absorbed": [a["absorbed_label"] for a in m["absorbed"]],
            "basis": m["basis"], "basis_note": m.get("basis_note", ""),
            "cross_paper": m.get("cross_paper", False),
            "evidence": ev_view(m.get("evidence") or []),
        })
    for nm in non_merges:
        q3_results.append({
            "kind": "non_merge", "a": nm.get("a"), "b": nm.get("b"),
            "reason": nm.get("reason"), "evidence": ev_view(nm.get("evidence") or []),
        })
    q3_undet = []
    cross_nodes = {}
    for n in nodes:
        if len(n["source_ids"]) > 1:
            cross_nodes[n["label"]] = n["source_ids"]
    if not merges:
        q3_undet.append("未产生任何合并：可能是两篇材料没有共享实体，也可能是别名未被显式声明（无法仅凭字面判断）")
    if not non_merges:
        q3_undet.append("未记录不得合并的冲突对；若两篇存在同名字面但不同指称的对象，此处应为缺口")
    out.append({
        "query_id": "Q3_CROSS_ALIGN",
        "question": "两篇论文之间哪些实体被判为同一概念（依据是什么）？哪些看起来同名但明确不得合并（为什么）？",
        "cypher_like": "MATCH (n) WHERE size(n.source_ids) > 1 RETURN n.label, n.merge_basis",
        "results": q3_results,
        "undetermined": q3_undet,
        "result_count": len(q3_results),
        "cross_paper_nodes": cross_nodes,
    })

    # ---------- Q4：证据回溯（对跨篇节点或首个节点）----------
    target = max(nodes, key=lambda n: len(n["mentions"])) if nodes else None
    q4_results, q4_undet = [], []
    if target:
        q4_results.append({
            "node_id": target["id"], "label": target["label"], "type": target["type"],
            "aliases": target["aliases"],
            "mention_count": len(target["mentions"]),
            "evidence": ev_view(target["mentions"]),
        })
        if len(target["source_ids"]) == 1:
            q4_undet.append(f"{target['label']} 仅出现在 {target['source_ids'][0]}，不构成跨篇证据")
    else:
        q4_undet.append("图中没有节点，无法回溯")
    out.append({
        "query_id": "Q4_EVIDENCE_BACKTRACE",
        "question": f"实体「{target['label'] if target else 'N/A'}」的每一次出现能否回到具体论文段落与原文片段？",
        "cypher_like": "MATCH (n {label:$label})-[:MENTIONED_IN]->(p) RETURN p.source_id, p.paragraph_id, p.quote",
        "results": q4_results,
        "undetermined": q4_undet,
        "result_count": len(q4_results),
    })

    # ---------- Q5：不确定性与冲突 ----------
    q5_results, q5_undet = [], []
    for e in edges:
        if e["provenance_kind"] == "inferred":
            q5_results.append({"kind": "inferred_edge", "edge_id": e["id"],
                               "desc": f"{e['subject_label']} -{e['type']}-> {e['object_label']}（推断，非原文直述）",
                               "evidence": ev_view(e["evidence"])})
        if e["type"] == "CONTRADICTS":
            q5_results.append({"kind": "contradiction", "edge_id": e["id"],
                               "desc": f"{e['subject_label']} 与 {e['object_label']} 冲突",
                               "evidence": ev_view(e["evidence"])})
        if len({x["source_id"] for x in e["evidence"]}) > 1 and not K.RELATION_TYPES.get(e["type"], ("", True, ""))[1]:
            q5_results.append({"kind": "cross_paper_restricted", "edge_id": e["id"], "desc": e["type"],
                               "evidence": ev_view(e["evidence"])})
    for n in nodes:
        if len(n["mentions"]) == 1:
            q5_undet.append(f"{n['label']} 仅有 1 处提及，别名覆盖可能不完整")
    if not q5_results:
        q5_undet.append("未发现显式冲突或推断边；这不等于材料中没有冲突，只说明本次未抽取到")
    out.append({
        "query_id": "Q5_UNCERTAINTY",
        "question": "图中有哪些推断关系、源内冲突、跨篇受限关系和覆盖不足项？哪些结论无法确定？",
        "cypher_like": "MATCH ()-[r]->() WHERE r.provenance_kind='inferred' OR r.type='CONTRADICTS' RETURN r",
        "results": q5_results,
        "undetermined": q5_undet,
        "result_count": len(q5_results),
    })

    return {"executed_at_utc": graph.get("generated_at_utc", ""),
            "graph_counts": graph.get("counts", {}),
            "queries": out}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args()
    gp = os.path.join(args.out, "graph.json")
    if not os.path.isfile(gp):
        print("ERROR graph.json missing", file=sys.stderr)
        return 4
    res = run_queries(_load(gp))
    with open(os.path.join(args.out, "queries.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(res))
    print(f"query: {len(res['queries'])} queries executed")
    for q in res["queries"]:
        print(f"  {q['query_id']:22} results={q['result_count']} undetermined={len(q['undetermined'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
