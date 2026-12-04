#!/usr/bin/env python3
"""citekit.py -- 参考文献与引用管理工具（确定性流水线，纯标准库）。

子命令：
  inspect   列出输入目录内容与 output_contract 键（只读）
  run       完整流水线：读稿 -> 定位引用 -> 去重 -> 校验 -> 重排 -> 输出
  check     只做校验，打印问题清单（JSON 或 Markdown）
  convert   文献库格式互转（bib <-> ris <-> csl-json / 渲染 gbt7714、apa）
  dedupe    只做去重，输出去重后的 .bib 与决策记录
  selftest  内置断言，验证解析/去重/重排核心逻辑

退出码：0 全部通过；2 存在 error 级问题；3 输入缺失无法运行；4 内部自检失败。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ck_bib
import ck_contract
import ck_dedupe
import ck_io
import ck_norm
import ck_report
import ck_styles
import ck_text
import ck_verify

VERSION = "0.4.0"

# 这些结论依赖"稿件文本可读"；文本乱码时它们全是假象，必须整批撤掉而不是降级展示
CITATION_DERIVED_CODES = {
    "CITE_UNRESOLVED", "NUMBER_OUT_OF_RANGE", "NUMBER_GAP", "NUMBER_DUPLICATE",
    "LIST_ORPHAN", "CITATION_AT_PARAGRAPH_END", "CITATION_IN_CAPTION",
    "CITATION_CLUSTER", "STYLE_MIXED", "AY_AMBIGUOUS",
}


# ---------------------------------------------------------------- 工具

def sha256_of(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def detect_target_style(*texts):
    blob = " ".join(t or "" for t in texts)
    up = blob.upper()
    if re.search(r"GB\s*/?\s*T\s*7714", up):
        return "gbt7714-2015"
    if re.search(r"\bAPA\b", up):
        return "apa-7"
    if re.search(r"\bIEEE\b", up):
        return "ieee"
    if re.search(r"\bMLA\b", up):
        return "mla-9"
    if re.search(r"CHICAGO", up):
        return "chicago"
    if re.search(r"\bRIS\b", up):
        return "ris"
    return ""


def find_manuscript(roles, preferred=""):
    """在多个候选里挑"最像稿件"的文件：文件名提示 + 体量 + 引用密度。

    只看扩展名会误选（例如带 [1] 的说明文件、README），因此用打分而不是取第一个。
    """
    if preferred and os.path.isfile(preferred):
        return preferred
    cands = [p for p in (roles.get("manuscript", []) + roles.get("other", []))
             if os.path.splitext(p)[1].lower() in (".tex", ".md", ".docx", ".txt", ".pdf")]
    if not cands:
        return ""
    best, best_score = "", -1e9
    for p in cands:
        low = os.path.basename(p).lower()
        score = 0.0
        if any(h in low for h in ck_io.MANU_HINT):
            score += 6
        ext = os.path.splitext(p)[1].lower()
        if ext in (".tex", ".docx"):
            score += 2
        if low.startswith(("readme", "expected", "note", "说明")):
            score -= 8
        try:
            sz = os.path.getsize(p)
        except OSError:
            sz = 0
        score += min(sz / 2000.0, 4)
        text = ""
        if ext in (".md", ".txt", ".tex"):
            try:
                text = ck_norm.read_text(p)
            except Exception:
                text = ""
        if text:
            score += min(len(re.findall(r"\[\d{1,3}(?:[,–\-]\d{1,3})*\]|\\cite[a-z]*\{", text)), 20) * 0.6
            if ck_text.find_reference_section(text):
                score += 2
        if score > best_score:
            best, best_score = p, score
    return best


def find_library(roles, preferred=""):
    if preferred and os.path.isfile(preferred):
        return preferred, ""
    for role in ("bib", "ris", "csljson", "reflist"):
        if roles.get(role):
            return roles[role][0], role
    return "", ""


def load_entries(path, role):
    text = ck_norm.read_text(path)
    if role == "bib" or path.lower().endswith(".bib"):
        return ck_bib.parse_bib(text, source=os.path.basename(path))
    if role == "ris" or path.lower().endswith(".ris"):
        return ck_bib.parse_ris(text, source=os.path.basename(path))
    if role == "csljson" or path.lower().endswith(".json"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                data = data.get("items") or data.get("references") or []
            return ck_bib.from_csl_json(data, source=os.path.basename(path))
        except Exception:
            return []
    return []


def entries_from_reflist(items):
    """文末纯文本列表 -> 条目（低置信，字段可能残缺）。"""
    out = []
    for i, it in enumerate(items, 1):
        f = ck_text.parse_reference_string(it["raw"])
        fields = {}
        if f.get("author_guess"):
            fields["author"] = f["author_guess"]
        if f.get("title_guess"):
            fields["title"] = f["title_guess"]
        if f.get("venue_guess"):
            fields["journal"] = f["venue_guess"]
        if f.get("year"):
            fields["year"] = f["year"]
        if f.get("pages"):
            fields["pages"] = f["pages"]
        if f.get("volume"):
            fields["volume"] = f["volume"]
        if f.get("number"):
            fields["number"] = f["number"]
        if f.get("doi"):
            fields["doi"] = f["doi"]
        key = f"r{it.get('num') or i}"
        out.append(ck_bib.BibEntry("misc", key, fields, raw=it["raw"], line=it.get("line", 0),
                                   source="manuscript:reflist"))
    return out


# ---------------------------------------------------------------- run

def cmd_run(args):
    t0 = time.time()
    input_dir = args.input
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)

    case_path = os.path.join(input_dir, "case.json")
    task_path = os.path.join(input_dir, "task.md")
    case = ck_io.load_case(case_path) if os.path.isfile(case_path) else {}
    task_text = ck_norm.read_text(task_path) if os.path.isfile(task_path) else ""

    contract, contract_path = ck_io.find_output_contract(case)
    case_id = ck_io.case_id_of(case)

    roles = ck_io.discover_inputs(input_dir)
    man_path = find_manuscript(roles, args.manuscript)
    lib_path, lib_role = find_library(roles, args.bib)

    limits, uncertainty, sources = [], [], []
    if not man_path:
        limits.append("未在输入目录找到可解析的稿件文件（.tex/.md/.txt/.docx/.pdf）")
    if not lib_path:
        limits.append("未找到独立文献库文件，改从稿件文末列表解析条目（字段保真度低）")

    man_text, man_meta = ("", {"extractor": "none", "note": ""})
    if man_path:
        man_text, man_meta = ck_io.extract_text(man_path)
        sources.append({"path": os.path.basename(man_path), "role": "manuscript",
                        "sha256": sha256_of(man_path), "note": man_meta.get("note", "")})
        if not man_text.strip():
            limits.append(f"稿件文本为空（提取器 {man_meta.get('extractor')}：{man_meta.get('note')}）")

    # 编码异常：GBK/GB18030 稿件按 UTF-8 读会产生替换符或典型乱码，必须显式报出来，
    # 否则会以 CITE_UNRESOLVED 的形式误报"引用对不上"，把评审带偏。
    enc_suspect = bool(man_text) and ck_norm.looks_mojibake(man_text)
    if enc_suspect:
        uncertainty.append("稿件文本疑似非 UTF-8 编码（检测到替换符或典型乱码），"
                           "引用与条目解析结果不可靠；建议转存为 UTF-8 后重跑")
        limits.append("稿件编码异常：已按 UTF-8 容错读取，文本内容可能不完整")

    fmt = ck_text.detect_format(man_text, man_path)
    ref_span = ck_text.find_reference_section(man_text) if man_text else None
    body = man_text[: ref_span[0]] if ref_span else man_text

    entries, ref_items = [], []
    if lib_path:
        entries = load_entries(lib_path, lib_role)
        sources.append({"path": os.path.basename(lib_path), "role": f"library:{lib_role}",
                        "sha256": sha256_of(lib_path), "note": f"{len(entries)} 条"})
    if not entries and ref_span:
        ref_items = ck_text.extract_reference_items(man_text, ref_span)
        entries = entries_from_reflist(ref_items)
        uncertainty.append("文献条目由稿件文末列表反解析得到，作者/题名/刊名可能存在切分误差，需人工核对")
    elif ref_span:
        ref_items = ck_text.extract_reference_items(man_text, ref_span)

    cites = ck_text.extract_citations(body, fmt) if body else []
    style = ck_styles.detect_style(cites)

    target_style = args.style or detect_target_style(task_text, json.dumps(case, ensure_ascii=False))
    if not target_style:
        target_style = "gbt7714-2015" if ck_norm.looks_chinese(body[:2000]) else "apa-7"
        uncertainty.append(f"任务说明未指明目标规范，按语言默认取 {target_style}，需确认")

    # 去重（先合并，再校验：校验对象必须是"最终交付的那份列表"，否则正文编号会指向已合并掉的条目）
    dd = ck_dedupe.dedupe(entries, merge_probable=args.merge_probable)
    entries_out = dd["entries"]
    alias = {}
    for cl in dd["clusters"]:
        for k in cl["keys"]:
            alias[k] = cl["entry"].key

    # 旧编号 -> 交付条目（合并掉的旧条目指向保留条目；无法解析的保持 None）
    out_by_key = {e.key: e for e in entries_out}
    num_map = {}
    for i, e in enumerate(entries, 1):
        rep = alias.get(e.key, e.key)
        num_map[i] = out_by_key.get(rep)
    # 若稿件自带文末列表，则"印刷编号"以该列表为准（文献库顺序可能与之不同）
    num_map, order_issues, align_ok = _align_by_printed_list(
        entries, entries_out, alias, ref_items, style, num_map)

    # 校验（字段级检查跑在交付列表上；编号越界仍以"原稿印刷编号"的范围为准）
    ver = ck_verify.verify(body, fmt, entries_out, cites, ref_items=ref_items, style=style,
                           manuscript_name=os.path.basename(man_path) or "manuscript",
                           num_map=num_map, num_max=len(entries))
    if order_issues:
        ver["issues"] = order_issues + ver["issues"]
        ver["counts"] = ck_verify.count_issues(ver["issues"])

    # 输入级重复扫描 + 合并留痕（交付列表里已无重复，但审计需要看到"输入有重复"）
    audit_issues = ck_verify.duplicate_scan(entries)
    if lib_path:
        audit_issues += ck_verify.bib_health(ck_norm.read_text(lib_path), entries)
    if enc_suspect:
        audit_issues.insert(0, ck_verify.issue(
            "TEXT_ENCODING_SUSPECT", "warn",
            "稿件文本疑似非 UTF-8 编码（检测到替换符或典型乱码）；"
            "下方 CITE_UNRESOLVED 等结论很可能是编码问题导致的假象，不是引用真的错了",
            evidence={"file": os.path.basename(man_path) if man_path else "manuscript",
                      "line": 0, "raw": "mojibake detected"},
            suggestion="把稿件转存为 UTF-8（无 BOM）后重跑；不要据此修改引用",
            needs_human=True))
    for cl in dd["clusters"]:
        audit_issues.append(ck_verify.issue(
            "MERGE_APPLIED", "info",
            f"合并 {', '.join(cl['keys'])} → {cl['entry'].key}："
            + ("；".join(cl["reasons"]) or "见 dedupe.clusters"),
            evidence={"file": os.path.basename(lib_path) if lib_path else "manuscript",
                      "line": cl["sources"][0].get("line", 0) if cl["sources"] else 0},
            target=cl["entry"].key))
    if audit_issues:
        ver["issues"] = audit_issues + ver["issues"]
        ver["counts"] = ck_verify.count_issues(ver["issues"])
    # 文献库语法损坏、列表与库不一致、编码异常，都算"结果可用但有已知缺陷" -> partial
    degraded = enc_suspect or (not align_ok) or any(
        i["code"] in ("BIB_MALFORMED", "BIB_PARSE_INCOMPLETE", "LIST_BIB_ORDER_MISMATCH")
        for i in ver["issues"])

    # 编码已坏时，引用层结论没有意义：整批撤掉，只留一条说明，避免"误报引用不匹配"
    if enc_suspect:
        keep, dropped = [], 0
        for i in ver["issues"]:
            if i["code"] in CITATION_DERIVED_CODES:
                dropped += 1
                continue
            keep.append(i)
        if dropped:
            keep.insert(0, ck_verify.issue(
                "CITATION_CHECKS_SKIPPED", "info",
                f"因稿件编码异常，已跳过 {dropped} 条引用层检查结论（引用/编号/孤儿），"
                f"这些结论在乱码文本上不可信",
                evidence={"file": os.path.basename(man_path) if man_path else "manuscript",
                          "line": 0, "raw": f"dropped {dropped}"},
                suggestion="把稿件转存为 UTF-8 后重跑，再看引用层结论"))
        ver["issues"] = keep
        ver["counts"] = ck_verify.count_issues(ver["issues"])

    # 编号重排
    numbering = {}
    updated_text = None
    if style == "numeric" and entries:
        if not align_ok:
            # 无法建立可靠对应：保留原始编号，不重排、不重排列表
            numbering = {"mapping": {}, "text_changes": [], "out_of_range": [],
                         "skipped": "list_alignment_failed"}
        else:
            new_order, mapping, bad = ck_verify.plan_numbering(entries_out, cites, style,
                                                               num_map=num_map)
            if mapping and any(k != v for k, v in mapping.items()):
                updated_text, changes = ck_text.rewrite_numbers(body, cites, mapping,
                                                               range_min=args.range_min)
                numbering = {"mapping": mapping, "text_changes": changes, "out_of_range": bad}
            else:
                numbering = {"mapping": {}, "text_changes": [], "out_of_range": bad}
            entries_out = _reorder_like(entries_out, new_order)

    # 渲染
    if target_style.startswith("gbt"):
        numeric = style != "author-year"
        formatted = ck_styles.render_gbt_list(entries_out, numeric=numeric)
    elif target_style.startswith("apa"):
        formatted = ck_styles.render_apa_list(entries_out)
    else:
        formatted = ck_styles.render_gbt_list(entries_out, numeric=True)
        uncertainty.append(f"目标规范 {target_style} 尚无专用渲染器，回退为 GB/T 7714 顺序编码制")

    # 输出文件
    artifacts = []
    base = os.path.splitext(os.path.basename(man_path))[0] if man_path else "manuscript"
    ext = os.path.splitext(man_path)[1] if man_path else ".md"

    # Always deliver a complete editable manuscript. The old renumber-only
    # artifact contained just the body and dropped the reference section.
    if man_text.strip():
        revised_body = updated_text if updated_text is not None else body
        revised = revised_body.rstrip()
        if ref_span and not align_ok:
            revised += "\n\n" + man_text[ref_span[0]:].strip()
        elif formatted:
            revised += "\n\n# References\n\n" + "\n\n".join(formatted)
        elif ref_span:
            revised += "\n\n" + man_text[ref_span[0]:].strip()
        revised += "\n"
        p = os.path.join(out_dir, f"{base}_revised.md")
        ck_norm.write_text(p, revised)
        artifacts.append(os.path.basename(p))
        if ext not in (".md", ".txt"):
            uncertainty.append(f"{ext} 输入已转为可编辑 Markdown；原格式与版式需人工复核")

    bib_out = os.path.join(out_dir, "references_normalized.bib")
    for e in entries_out:
        ck_styles.normalize_entry_fields(e)
    ck_norm.write_text(bib_out, ck_bib.to_bibtex_all(entries_out))
    artifacts.append(os.path.basename(bib_out))

    fmt_out = os.path.join(out_dir, "references_formatted.md")
    ck_norm.write_text(fmt_out, f"# 参考文献（{target_style}）\n\n" +
                       "\n\n".join(formatted) + "\n")
    artifacts.append(os.path.basename(fmt_out))

    if target_style == "ris" or args.also_ris:
        p = os.path.join(out_dir, "references.ris")
        ck_norm.write_text(p, ck_bib.to_ris(entries_out))
        artifacts.append(os.path.basename(p))

    csl_out = os.path.join(out_dir, "references.csl.json")
    ck_norm.write_text(csl_out, ck_contract.dumps(ck_bib.to_csl_json(entries_out)))
    artifacts.append(os.path.basename(csl_out))

    # 引用明细（含解析结果）
    key2entry = {e.key: e for e in entries_out}
    cit_records = []
    for c in cites:
        rk = ""
        if c["label_kind"] == "num":
            rk = ",".join(num_map[n].key for n in c["labels"] if num_map.get(n) is not None)
        elif c["label_kind"] == "key":
            rk = ",".join(k for k in c["labels"] if k in key2entry)
        else:
            cands = ck_verify.match_author_year(c["who"], c["year"], entries_out)
            rk = ",".join(e.key for e in cands)
        cit_records.append({
            "line": c["line"], "raw": c["raw"], "kind": c["kind"],
            "labels": c["labels"], "resolved_key": rk,
            "unresolved": not rk, "sentence": c["sentence"],
        })

    counts = ver["counts"]
    status = "ok"
    if not man_path or not man_text.strip():
        status = "failed"
    elif counts.get("error") or ver["unresolved"] or degraded:
        status = "partial"

    summary_lines = [
        f"正文检出引用 {len(cites)} 处，其中 {sum(1 for r in cit_records if not r['unresolved'])} 处解析到具体条目",
        f"文献库 {len(entries)} 条，去重后 {len(entries_out)} 条（合并 {dd['stats']['clusters']} 组）",
        f"error {counts.get('error', 0)} 条、warn {counts.get('warn', 0)} 条、info {counts.get('info', 0)} 条",
        f"目标规范 {target_style}；引用制 {style}",
    ]
    if numbering.get("mapping"):
        summary_lines.append(f"编号重排：{sum(1 for k, v in numbering['mapping'].items() if k != v)} 条编号发生变化")

    ctx = {
        "case_id": case_id, "generated_at": now_iso(),
        "manuscript_name": os.path.basename(man_path) if man_path else "",
        "manuscript_format": fmt, "extractor": man_meta.get("extractor", ""),
        "bib_name": os.path.basename(lib_path) if lib_path else "(from manuscript reflist)",
        "n_entries_in": len(entries), "n_entries_out": len(entries_out),
        "style": style, "target_style": target_style, "counts": counts, "status": status,
        "summary_lines": summary_lines, "citations": cit_records,
        "unresolved": ver["unresolved"], "issues": ver["issues"],
        "clusters": dd["clusters"], "dedupe_stats": dd["stats"],
        "numbering": numbering, "formatted_list": formatted,
        "sources": sources, "uncertainty": uncertainty, "limits": limits,
    }
    report_md = ck_report.build_report(ctx)
    rep_path = os.path.join(out_dir, "report.md")
    ck_norm.write_text(rep_path, report_md)
    artifacts.append(os.path.basename(rep_path))

    internal = {
        "case_id": case_id,
        "status": status,
        "summary": "；".join(summary_lines),
        "citations": cit_records,
        "reference_list": [e.as_dict() for e in entries_out],
        "bibliography": [e.as_dict() for e in entries_out],
        "dedupe": {"stats": dd["stats"],
                   "clusters": [{"keys": c["keys"], "kept": c["entry"].key,
                                 "reasons": c["reasons"], "conflicts": c["conflicts"]}
                                for c in dd["clusters"]],
                   "decisions": dd["decisions"]},
        "issues": ver["issues"],
        "verification": {"style": style, "counts": counts, "unresolved": ver["unresolved"]},
        "changes": (numbering.get("text_changes") or []),
        "numbering": numbering,
        "sources": sources,
        "uncertainty": uncertainty,
        "limits": limits,
        "artifacts": artifacts,
        "stats": {"citations": len(cites), "entries_in": len(entries), "entries_out": len(entries_out),
                  **dd["stats"]},
        "target_style": target_style,
        "manuscript_path": os.path.basename(man_path) if man_path else "",
        # 契约明确要"报告"时给全文；否则只给文件名，避免 result.json 被整份报告撑大
        "report_markdown": report_md if _wants_report(contract) else os.path.basename(rep_path),
    }

    result, audit = ck_contract.build_result(internal, contract, contract_path, case_id)
    problems = ck_contract.validate_light(result, contract)
    if problems:
        result.setdefault("_contract_warnings", []).extend(problems)

    res_path = os.path.join(out_dir, "result.json")
    ck_norm.write_text(res_path, ck_contract.dumps(result))
    artifacts.append(os.path.basename(res_path))

    print(f"[citekit] status={status} citations={len(cites)} entries={len(entries)}->{len(entries_out)} "
          f"issues={counts} out={out_dir} elapsed={time.time() - t0:.2f}s")
    if audit["unmapped"]:
        print(f"[citekit] 未映射契约键：{[u['key'] for u in audit['unmapped']]}", file=sys.stderr)
    # 稳定退出码：0=ok，2=partial（有问题或降级），3=failed（输入不可用）
    if status == "failed":
        return 3
    if status == "partial":
        return 2
    return 0


def _align_by_printed_list(entries, entries_out, alias, ref_items, style, base_map):
    """稿件自带文末列表时，用它校正"印刷编号 -> 条目"的映射。

    为什么需要：数字型引用指向的是**稿件里那张列表**的位置，而不是 .bib 里的行序。
    两者顺序不同（很常见：作者从不同数据库导出后重排过），若仍按 .bib 顺序解析，
    引用会静默指到别的文献上——比报错更危险。

    返回 (num_map, issues, reliable)：
      reliable=True  -> 已按稿件列表建立可靠对应（可能有 LIST_BIB_ORDER_MISMATCH 提醒）
      reliable=False -> 无法建立可靠对应（条数不符 / 有条目认不出来）：
                        **调用方必须保留原始编号、不重排**，并报 LIST_BIB_ALIGN_FAILED。
    """
    if style != "numeric" or not ref_items:
        return base_map, [], True
    nums = [it.get("num") for it in ref_items if it.get("num")]
    if not nums:
        return base_map, [], True

    if len(nums) != len(entries):
        return base_map, [ck_verify.issue(
            "LIST_BIB_ALIGN_FAILED", "warn",
            f"稿件文末列表有 {len(nums)} 条，文献库有 {len(entries)} 条，条数不一致，"
            f"无法建立可靠的编号对应；已保留原始编号，不做重排",
            evidence={"file": "manuscript", "line": 0, "raw": f"list={len(nums)} bib={len(entries)}"},
            suggestion="先统一两边的条目数（补录或删除），再重跑；不要手工改正文编号",
            needs_human=True)], False

    out_by_key = {e.key: e for e in entries_out}
    mapped, mismatch, unmatched = {}, 0, 0
    for it in ref_items:
        n = it.get("num")
        if not n:
            continue
        f = ck_text.parse_reference_string(it["raw"])
        cand = None
        tg = ck_norm.norm_title(f.get("title_guess", "")) if f.get("title_guess") else ""
        d = ck_norm.norm_doi(f.get("doi", ""))
        if d:
            # 同一 DOI 可能对应多条（重复导出），用题名挑最像的那条，避免把 [2] 认成 [1]
            same = [e for e in entries if ck_norm.norm_doi(e.f("doi")) == d]
            if same:
                cand = max(same, key=lambda e: ck_norm.sim(tg, ck_norm.norm_title(e.title))) if tg else same[0]
        if cand is None and tg:
            best, bs = None, 0.0
            for e in entries:
                s = ck_norm.sim(tg, ck_norm.norm_title(e.title))
                if s > bs:
                    best, bs = e, s
            if bs >= 0.88:
                cand = best
        if cand is None:
            unmatched += 1
            continue
        mapped[n] = out_by_key.get(alias.get(cand.key, cand.key))
        if 1 <= n <= len(entries) and cand.key != entries[n - 1].key:
            mismatch += 1

    if unmatched:
        # 只要有一条认不出来，就不猜：保留原始编号，交给人工
        return base_map, [ck_verify.issue(
            "LIST_BIB_ALIGN_FAILED", "warn",
            f"稿件文末列表有 {unmatched}/{len(nums)} 条无法与文献库条目可靠对应；"
            f"已保留原始编号，不做重排",
            evidence={"file": "manuscript", "line": 0, "raw": f"unmatched {unmatched}/{len(nums)}"},
            suggestion="检查这些条目是否缺 DOI/题名，或与文献库不是同一批文献",
            needs_human=True)], False

    for k, v in base_map.items():
        mapped.setdefault(k, v)
    issues = []
    if mismatch:
        issues.append(ck_verify.issue(
            "LIST_BIB_ORDER_MISMATCH", "warn",
            f"稿件文末列表的编号顺序与文献库顺序不一致（{mismatch}/{len(nums)} 条位置不同）；"
            f"已按稿件列表解析正文编号，请确认最终以哪一份为准",
            evidence={"file": "manuscript", "line": 0, "raw": f"mismatch {mismatch}/{len(nums)}"},
            suggestion="统一列表与文献库的顺序，或确认正文编号指向的确实是目标文献",
            needs_human=True))
    return mapped, issues, True


def _wants_report(contract):
    """契约里是否有一个键映射到 report_markdown。"""
    if contract is None:
        return False
    try:
        keys, specs = ck_io.contract_keys(contract)
    except Exception:
        return False
    for k in keys:
        field, _ = ck_contract.match_key(k, specs.get(k, {}))
        if field == "report_markdown":
            return True
    return False


def _reorder_like(entries_out, new_order):
    order = {e.key: i for i, e in enumerate(new_order)}
    return sorted(entries_out, key=lambda e: order.get(e.key, 10 ** 9))


# ---------------------------------------------------------------- inspect

def cmd_inspect(args):
    input_dir = args.input
    print(f"# input dir: {input_dir}")
    if not os.path.isdir(input_dir):
        print("! 目录不存在", file=sys.stderr)
        return 3
    for p in ck_io.list_files(input_dir):
        sz = os.path.getsize(p)
        print(f"  {os.path.relpath(p, input_dir):60s} {sz:>9d} B")
    case_path = os.path.join(input_dir, "case.json")
    if os.path.isfile(case_path):
        case = ck_io.load_case(case_path)
        contract, path = ck_io.find_output_contract(case)
        keys, specs = ck_io.contract_keys(contract)
        print(f"\n# case_id: {ck_io.case_id_of(case) or '(none)'}")
        print(f"# output_contract at: {path or '(none)'}  keys={len(keys)}")
        for k in keys:
            spec = specs.get(k, {})
            t = spec.get("type", "") if isinstance(spec, dict) else ""
            d = (spec.get("description") or "")[:60] if isinstance(spec, dict) else ""
            print(f"  - {k:28s} {t:10s} {d}")
    else:
        print("\n! 无 case.json")
    return 0


# ---------------------------------------------------------------- check

def cmd_check(args):
    for p in [args.manuscript] + ([args.bib] if args.bib else []):
        if not os.path.isfile(p):
            print(f"! 文件不存在：{p}", file=sys.stderr)
            return 3
    text, meta = ck_io.extract_text(args.manuscript)
    fmt = ck_text.detect_format(text, args.manuscript)
    ref_span = ck_text.find_reference_section(text)
    body = text[: ref_span[0]] if ref_span else text
    ref_items = ck_text.extract_reference_items(text, ref_span) if ref_span else []
    if args.bib:
        entries = load_entries(args.bib, "")
    else:
        entries = entries_from_reflist(ref_items)
    cites = ck_text.extract_citations(body, fmt)
    style = ck_styles.detect_style(cites)
    ver = ck_verify.verify(body, fmt, entries, cites, ref_items, style,
                           manuscript_name=os.path.basename(args.manuscript))
    if args.json:
        print(ck_contract.dumps({"style": style, "counts": ver["counts"],
                                 "issues": ver["issues"], "unresolved": ver["unresolved"]}))
    else:
        print(f"style={style} counts={ver['counts']} cites={len(cites)} entries={len(entries)}")
        for i in ver["issues"]:
            ev = i.get("evidence") or {}
            print(f"[{i['severity']:5s}] {i['code']:26s} L{ev.get('line', ''):<5} {i['message']}")
    return 2 if ver["counts"].get("error") else 0


# ---------------------------------------------------------------- convert

def cmd_convert(args):
    if not os.path.isfile(args.input):
        print(f"! 文件不存在：{args.input}", file=sys.stderr)
        return 3
    entries = load_entries(args.input, "")
    if not entries:
        print("! 未解析到条目", file=sys.stderr)
        return 3
    to = args.to.lower()
    if to in ("bib", "bibtex"):
        out = ck_bib.to_bibtex_all(entries)
    elif to == "ris":
        out = ck_bib.to_ris(entries)
    elif to in ("csl", "csl-json", "json"):
        out = ck_contract.dumps(ck_bib.to_csl_json(entries))
    elif to.startswith("gbt"):
        out = "\n\n".join(ck_styles.render_gbt_list(entries, numeric=True)) + "\n"
    elif to.startswith("apa"):
        out = "\n\n".join(ck_styles.render_apa_list(entries)) + "\n"
    else:
        print(f"! 不支持的目标格式 {to}", file=sys.stderr)
        return 3
    if args.output:
        ck_norm.write_text(args.output, out)
        print(f"wrote {args.output} ({len(entries)} entries)")
    else:
        print(out)
    return 0


# ---------------------------------------------------------------- dedupe

def cmd_dedupe(args):
    if not os.path.isfile(args.input):
        print(f"! 文件不存在：{args.input}", file=sys.stderr)
        return 3
    entries = load_entries(args.input, "")
    if not entries:
        print(f"! 未从 {args.input} 解析到任何条目（格式不支持或文件为空）", file=sys.stderr)
        return 3
    dd = ck_dedupe.dedupe(entries, merge_probable=args.merge_probable)
    if args.output:
        ck_norm.write_text(args.output, ck_bib.to_bibtex_all(dd["entries"]))
    print(ck_contract.dumps({"stats": dd["stats"],
                             "clusters": [{"keys": c["keys"], "kept": c["entry"].key,
                                           "reasons": c["reasons"], "conflicts": c["conflicts"]}
                                          for c in dd["clusters"]],
                             "decisions": dd["decisions"]}))
    return 0


# ---------------------------------------------------------------- selftest

def cmd_selftest(args):
    import selftest
    return selftest.main()


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="citekit", description="参考文献与引用管理流水线")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect", help="列出输入与 output_contract")
    p.add_argument("--input", default="/input")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("run", help="完整流水线")
    p.add_argument("--input", default="/input")
    p.add_argument("--out", default="/app/output")
    p.add_argument("--manuscript", default="")
    p.add_argument("--bib", default="")
    p.add_argument("--style", default="")
    p.add_argument("--range-min", type=int, default=3)
    p.add_argument("--merge-probable", action="store_true")
    p.add_argument("--also-ris", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("check", help="只做一致性校验")
    p.add_argument("--manuscript", required=True)
    p.add_argument("--bib", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("convert", help="格式转换/渲染")
    p.add_argument("--input", required=True)
    p.add_argument("--to", required=True)
    p.add_argument("--output", default="")
    p.set_defaults(func=cmd_convert)

    p = sub.add_parser("dedupe", help="条目去重")
    p.add_argument("--input", required=True)
    p.add_argument("--output", default="")
    p.add_argument("--merge-probable", action="store_true")
    p.set_defaults(func=cmd_dedupe)

    p = sub.add_parser("selftest", help="内置自检")
    p.set_defaults(func=cmd_selftest)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
