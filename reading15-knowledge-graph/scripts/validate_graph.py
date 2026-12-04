#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_graph.py — 对已生成的图谱做独立校验（不复用 build 的中间态）。

校验项：
  C01_SCHEMA            必填字段与类型
  C02_ID_UNIQUE         节点/边 ID 唯一
  C03_NO_DANGLING       边的两端必须存在
  C04_EVIDENCE_LOCATED  每条 mention/evidence 的 quote 必须在所引段落中真实存在（重新定位）
  C05_EVIDENCE_REQUIRED 边必须有证据
  C06_SOURCE_REAL        source_id / paragraph_id 必须来自实际材料
  C07_VOCAB             实体类型与关系类型必须在受控词表内
  C08_MERGE_JUSTIFIED   每条合并必须有允许的 basis 与可定位证据
  C09_CROSS_PAPER_COND  跨篇证据不得用于要求同条件的关系（OUTPERFORMS 等）
  C10_STATED_INFERRED   inferred 不得混入 stated 字段
  C11_REPARSE           graph.jsonld / graph.nt 与 graph.json 的节点边计数一致
  C12_QUERY_COVERAGE    queries.json 至少 3 条，且每条含结果与证据或明确的无法确定项

用法：python validate_graph.py --out /app/output --work /app/work
退出码：0 全通过（允许 warning）；4 存在 error
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

# 第 02 轮补正：本包会被评测器装到 /skills/ 下直接运行，import kg_core 会在包内
# 生成 __pycache__/*.pyc（二进制，计入 50 文件 / 2MB 限额）。必须在导入前禁止。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

NODE_REQUIRED = {"id": str, "type": str, "label": str, "mentions": list, "provenance_kind": str}
EDGE_REQUIRED = {"id": str, "type": str, "subject": str, "object": str, "evidence": list}


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--no-require-result", action="store_true",
                    help="result.json 尚不存在时（run_case 首轮校验）把 C14 降为 warning")
    args = ap.parse_args()

    findings = []

    def add(level, code, msg, where=""):
        findings.append({"level": level, "code": code, "message": msg, "where": where})

    gp = os.path.join(args.out, "graph.json")
    if not os.path.isfile(gp):
        print("ERROR graph.json missing", file=sys.stderr)
        return 4
    graph = _load(gp)
    paragraphs = _load(os.path.join(args.work, "paragraphs.json"))
    pidx = K.paragraph_index(paragraphs)
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []

    # C01
    for n in nodes:
        for k, t in NODE_REQUIRED.items():
            if k not in n or not isinstance(n[k], t):
                add("error", "C01_SCHEMA", f"node 缺字段/类型错: {k}", n.get("id", "?"))
    for e in edges:
        for k, t in EDGE_REQUIRED.items():
            if k not in e or not isinstance(e[k], t):
                add("error", "C01_SCHEMA", f"edge 缺字段/类型错: {k}", e.get("id", "?"))

    # C02
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        dup = {i for i in ids if ids.count(i) > 1}
        add("error", "C02_ID_UNIQUE", f"重复节点 ID: {sorted(dup)}")
    eids = [e["id"] for e in edges]
    if len(eids) != len(set(eids)):
        add("error", "C02_ID_UNIQUE", "重复边 ID")

    # C03
    nset = set(ids)
    for e in edges:
        if e["subject"] not in nset:
            add("error", "C03_NO_DANGLING", f"subject 不存在: {e['subject']}", e["id"])
        if e["object"] not in nset:
            add("error", "C03_NO_DANGLING", f"object 不存在: {e['object']}", e["id"])
        if e["subject"] == e["object"]:
            add("error", "C03_NO_DANGLING", "自环边", e["id"])

    # C04 + C06
    def check_ev(evs, where, required=True):
        if required and not evs:
            add("error", "C05_EVIDENCE_REQUIRED", "缺证据", where)
            return
        for ev in evs:
            sid, pid, q = ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote")
            para = pidx.get((sid, pid))
            if para is None:
                add("error", "C06_SOURCE_REAL", f"段落不存在: {sid}/{pid}", where)
                continue
            if not q:
                add("error", "C04_EVIDENCE_LOCATED", "空引文", where)
                continue
            loc = K.relocate_quote(para["text"], q, ev.get("start"))
            if not loc["found"]:
                add("error", "C04_EVIDENCE_LOCATED", f"引文在原文中找不到: {q[:40]!r}", f"{where} @{sid}/{pid}")
            elif ev.get("start") is not None and loc["start"] != ev.get("start"):
                add("warning", "C04_EVIDENCE_LOCATED", f"偏移已修正 {ev.get('start')}->{loc['start']}", where)

    for n in nodes:
        check_ev(n.get("mentions") or [], n.get("id", "?"), required=True)
    for e in edges:
        check_ev(e.get("evidence") or [], e.get("id", "?"), required=True)

    # C07
    for n in nodes:
        if n.get("type") not in K.ENTITY_TYPES:
            add("error", "C07_VOCAB", f"未知实体类型: {n.get('type')}", n["id"])
    for e in edges:
        if e.get("type") not in K.RELATION_TYPES:
            add("error", "C07_VOCAB", f"未知关系类型: {e.get('type')}", e["id"])

    # C08
    for m in graph.get("merges") or []:
        basis = m.get("basis")
        if basis in K.FORBIDDEN_MERGE_BASES:
            add("error", "C08_MERGE_JUSTIFIED", f"禁止的合并依据: {basis}", m.get("merge_id", "?"))
        elif basis not in K.MERGE_BASES:
            add("error", "C08_MERGE_JUSTIFIED", f"未知合并依据: {basis}", m.get("merge_id", "?"))
        if not (m.get("evidence") or []):
            add("error", "C08_MERGE_JUSTIFIED", "合并无证据", m.get("merge_id", "?"))

    # C09
    for e in edges:
        spec = K.RELATION_TYPES.get(e.get("type"), ("", True, ""))
        srcs = {(x.get("source_id")) for x in (e.get("evidence") or [])}
        if len(srcs) > 1 and not spec[1]:
            add("error", "C09_CROSS_PAPER_COND", f"{e['type']} 不允许跨篇合并证据", e["id"])

    # C10
    for n in nodes:
        if n.get("provenance_kind") not in ("stated", "inferred"):
            add("error", "C10_STATED_INFERRED", f"provenance_kind 非法: {n.get('provenance_kind')}", n["id"])
    for e in edges:
        if e.get("provenance_kind") not in ("stated", "inferred"):
            add("error", "C10_STATED_INFERRED", f"provenance_kind 非法: {e.get('provenance_kind')}", e["id"])

    # C11
    jl = os.path.join(args.out, "graph.jsonld")
    nt = os.path.join(args.out, "graph.nt")
    if os.path.isfile(jl):
        try:
            d = _load(jl)
            g = d.get("@graph") or []
            nn = sum(1 for x in g if "kg:mentions" in x)
            ne = sum(1 for x in g if "kg:subject" in x)
            if nn != len(nodes) or ne != len(edges):
                add("error", "C11_REPARSE", f"jsonld 计数不一致 nodes {nn}/{len(nodes)} edges {ne}/{len(edges)}")
        except Exception as exc:  # noqa: BLE001
            add("error", "C11_REPARSE", f"jsonld 无法解析: {exc}")
    else:
        add("warning", "C11_REPARSE", "graph.jsonld 缺失")
    if os.path.isfile(nt):
        with open(nt, "r", encoding="utf-8") as fh:
            txt = fh.read()
        triples = [ln for ln in txt.splitlines() if ln.strip()]
        bad = [ln for ln in triples if not ln.rstrip().endswith(".")]
        if bad:
            add("error", "C11_REPARSE", f"N-Triples 有 {len(bad)} 行未以 . 结尾")
        expect_min = len(nodes) * 2 + len(edges) * 3
        if len(triples) < expect_min:
            add("warning", "C11_REPARSE", f"N-Triples 行数 {len(triples)} < 预期下限 {expect_min}")
    else:
        add("warning", "C11_REPARSE", "graph.nt 缺失")

    # C12
    qp = os.path.join(args.out, "queries.json")
    if not os.path.isfile(qp):
        add("error", "C12_QUERY_COVERAGE", "queries.json 缺失（题面要求至少 3 个实际执行的查询）")
    else:
        q = _load(qp)
        qs = q.get("queries") or []
        if len(qs) < 3:
            add("error", "C12_QUERY_COVERAGE", f"查询数 {len(qs)} < 3")
        for i, item in enumerate(qs):
            if not item.get("query_id") or not item.get("question"):
                add("error", "C12_QUERY_COVERAGE", f"查询 {i} 缺 query_id/question")
            has_result = bool(item.get("results"))
            has_undet = bool(item.get("undetermined"))
            if not has_result and not has_undet:
                add("error", "C12_QUERY_COVERAGE", f"查询 {item.get('query_id', i)} 既无结果也无明确无法确定项")
            for r in item.get("results") or []:
                evs = r.get("evidence") or []
                if not evs:
                    add("error", "C12_QUERY_COVERAGE", f"查询结果 {r.get('label')} 无证据")
                    continue
                # 第 02 轮补充：查询里的证据也必须能回到原文，不能只是"有个 quote 字段"
                for ev in evs:
                    para = pidx.get((ev.get("source_id"), ev.get("paragraph_id")))
                    if para is None:
                        add("error", "C12_QUERY_COVERAGE",
                            f"查询证据段落不存在: {ev.get('source_id')}/{ev.get('paragraph_id')}",
                            r.get("label") or r.get("node_id") or "")
                    elif not K.relocate_quote(para["text"], ev.get("quote", ""))["found"]:
                        add("error", "C12_QUERY_COVERAGE",
                            f"查询证据引文在原文中找不到: {(ev.get('quote') or '')[:40]!r}",
                            r.get("label") or r.get("node_id") or "")

    # C13 方向与数值：独立重算，不信任 build 阶段的判定
    labels = {n["id"]: ([n["label"]] + (n.get("aliases") or [])) for n in nodes}
    for e in edges:
        if e.get("type") not in K.DIRECTIONAL_TYPES:
            continue
        joined = " ".join(x.get("quote", "") for x in (e.get("evidence") or []))
        g = K.check_direction(joined, labels.get(e["subject"], []), labels.get(e["object"], []), e["type"])
        if g["reason"] == "neither_surface_present":
            add("error", "C13_DIRECTION", "证据句未提及主体或客体", e["id"])
        elif g["reason"] == "reversed_order":
            add("error", "C13_DIRECTION", "疑似反向关系（客体先于主体，无被动标记）", e["id"])
        negs = K.has_any(joined, K.NEGATION_MARKERS)
        if negs and e["type"] in ("OUTPERFORMS", "SUPPORTS", "USES", "EVALUATES_ON"):
            add("error", "C13_DIRECTION", f"否定句支撑肯定型关系，否定词={negs}", e["id"])
    for n in nodes:
        for a in n.get("attributes") or []:
            para = pidx.get((a.get("source_id"), a.get("paragraph_id")))
            if para is None:
                add("error", "C13_ATTR", f"属性来源段落不存在: {a.get('source_id')}/{a.get('paragraph_id')}", n["id"])
            elif not K.numeric_grounded(para["text"], a.get("value")):
                add("error", "C13_ATTR", f"属性值未在原文出现: {a.get('name')}={a.get('value')}", n["id"])

    # C14 result.json 与 graph.json / queries.json 的前后一致性
    rp = os.path.join(args.out, "result.json")
    if not os.path.isfile(rp):
        lvl = "warning" if args.no_require_result else "error"
        add(lvl, "C14_RESULT_CONSISTENCY",
            "result.json 缺失（Runtime contract 要求）；本轮为 run_case 首轮校验，故降级")
    else:
        try:
            res = _load(rp)
        except Exception as exc:  # noqa: BLE001
            add("error", "C14_RESULT_CONSISTENCY", f"result.json 无法解析: {exc}")
            res = None
        if isinstance(res, dict):
            if not res.get("case_id"):
                add("error", "C14_RESULT_CONSISTENCY", "result.json 缺 case_id")
            if res.get("status") not in K.STATUS_ENUM:
                add("error", "C14_RESULT_CONSISTENCY", f"status 不在枚举内: {res.get('status')}")
            g = res.get("graph") or {}
            if len(g.get("nodes") or []) != len(nodes):
                add("error", "C14_RESULT_CONSISTENCY",
                    f"result.graph.nodes 数 {len(g.get('nodes') or [])} != graph.json {len(nodes)}")
            if len(g.get("edges") or []) != len(edges):
                add("error", "C14_RESULT_CONSISTENCY",
                    f"result.graph.edges 数 {len(g.get('edges') or [])} != graph.json {len(edges)}")
            qs2 = (_load(qp).get("queries") if os.path.isfile(qp) else []) or []
            rq = res.get("queries")
            if isinstance(rq, dict):
                rq = rq.get("queries")
            if rq is not None and len(rq) != len(qs2):
                add("error", "C14_RESULT_CONSISTENCY", "result.queries 与 queries.json 条数不一致")
            for key in ("sources", "uncertainty", "change_log", "evidence_index"):
                if key not in res:
                    add("error", "C14_RESULT_CONSISTENCY", f"result.json 缺字段 {key}")
            ct = res.get("contract") or {}
            if ct.get("unmapped"):
                add("warning", "C14_RESULT_CONSISTENCY",
                    f"output_contract 有未映射字段: {ct['unmapped']}（已如实登记，非错误）")

    errors = [f for f in findings if f["level"] == "error"]
    warns = [f for f in findings if f["level"] == "warning"]
    report = {
        "stage": "validate",
        "status": "pass" if not errors else "fail",
        "counts": {"nodes": len(nodes), "edges": len(edges),
                   "errors": len(errors), "warnings": len(warns)},
        "findings": findings,
    }
    with open(os.path.join(args.out, "validate_report.json"), "w", encoding="utf-8") as f:
        f.write(K.dumps(report))
    print(f"validate: {report['status']}  errors={len(errors)} warnings={len(warns)}")
    for f_ in findings:
        print(f"  {f_['level'].upper():7} {f_['code']:24} {f_['message']}  {f_['where']}")
    return 0 if not errors else 4


if __name__ == "__main__":
    raise SystemExit(main())
