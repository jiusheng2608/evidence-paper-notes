"""ck_report.py -- 生成人类可复核的 Markdown 报告。

报告目标：评审 5 分钟内能回答"哪条引用挂错了 / 哪条是编的 / 改了哪些编号"。
"""


def _md_escape(s):
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(_md_escape(c) for c in r) + " |")
    return "\n".join(out)


def build_report(ctx):
    """ctx: dict，由 citekit.run 组装。"""
    L = []
    L.append(f"# 参考文献与引用管理报告：{ctx.get('case_id') or '未命名案例'}")
    L.append("")
    L.append(f"- 生成时间：{ctx.get('generated_at', '')}")
    L.append(f"- 稿件：`{ctx.get('manuscript_name', '')}`（格式 {ctx.get('manuscript_format')}，"
             f"提取器 {ctx.get('extractor', '')}）")
    L.append(f"- 文献库：`{ctx.get('bib_name', '')}`（条目 {ctx.get('n_entries_in', 0)} 条，"
             f"去重后 {ctx.get('n_entries_out', 0)} 条）")
    L.append(f"- 引用制：**{ctx.get('style', 'unknown')}**；目标规范：**{ctx.get('target_style', '')}**")
    c = ctx.get("counts", {})
    L.append(f"- 问题计数：error {c.get('error', 0)} / warn {c.get('warn', 0)} / info {c.get('info', 0)}")
    L.append(f"- 运行状态：**{ctx.get('status', '')}**")
    L.append("")

    L.append("## 1. 结果摘要")
    L.append("")
    for line in ctx.get("summary_lines", []):
        L.append(f"- {line}")
    L.append("")

    L.append("## 2. 正文引用定位")
    L.append("")
    rows = []
    for cit in ctx.get("citations", [])[:80]:
        rows.append([
            cit.get("line"), cit.get("raw"),
            cit.get("resolved_key") or ("未解析" if cit.get("unresolved") else ""),
            (cit.get("sentence") or "")[:70],
        ])
    if rows:
        L.append(_table(["行", "原文标记", "对应条目", "所在句（截断）"], rows))
    else:
        L.append("_未在正文中检测到引用标记。_")
    L.append("")

    L.append("## 3. 正文—文献双向一致性")
    L.append("")
    unres = ctx.get("unresolved", [])
    orphans = [i for i in ctx.get("issues", []) if i["code"] == "LIST_ORPHAN"]
    L.append(f"- 正文引用解析失败：**{len(unres)}** 处")
    for u in unres[:20]:
        L.append(f"  - 第 {u['line']} 行 `{u['raw']}`：{u['reason']}")
    L.append(f"- 孤立条目（未被引用）：**{len(orphans)}** 条")
    for o in orphans[:20]:
        L.append(f"  - `{o.get('target')}`：{o['message']}")
    L.append("")

    L.append("## 4. 去重与归并")
    L.append("")
    st = ctx.get("dedupe_stats", {})
    L.append(f"- 输入 {st.get('input', 0)} 条 → 输出 {st.get('output', 0)} 条；"
             f"自动合并 {st.get('auto_merged', 0)} 组；疑似但未合并 {st.get('probable_not_merged', 0)} 组")
    clusters = ctx.get("clusters", [])
    if clusters:
        L.append("")
        rows = []
        for cl in clusters:
            rows.append([" + ".join(cl["keys"]), cl["entry"].key,
                         "；".join(cl["reasons"]) or "-",
                         len(cl["conflicts"])])
        L.append(_table(["被合并的键", "保留键", "合并依据", "字段冲突数"], rows))
        for cl in clusters:
            if cl["conflicts"]:
                L.append("")
                L.append(f"**冲突字段（保留主条目值，被丢弃值留档）** — `{cl['entry'].key}`：")
                for cf in cl["conflicts"]:
                    L.append(f"- `{cf['field']}`：保留 `{cf['kept']}`；丢弃 `{cf['dropped']}`（来自 {cf['from']}）")
    else:
        L.append("- 未发现重复条目。")
    L.append("")

    L.append("## 5. 编号重排")
    L.append("")
    numbering = ctx.get("numbering") or {}
    if numbering.get("mapping"):
        rows = [[k, v] for k, v in sorted(numbering["mapping"].items())]
        L.append(_table(["旧编号", "新编号"], rows))
        if numbering.get("text_changes"):
            L.append("")
            L.append("正文标记改写：")
            for ch in numbering["text_changes"][:40]:
                L.append(f"- 第 {ch['line']} 行：`{ch['before']}` → `{ch['after']}`")
    else:
        L.append("_无需重排编号（作者-年份制或编号已连续）。_")
    L.append("")

    L.append("## 6. 问题清单")
    L.append("")
    issues = ctx.get("issues", [])
    if issues:
        rows = []
        for i in issues[:200]:
            ev = i.get("evidence") or {}
            rows.append([i["severity"], i["code"], ev.get("line", ""),
                         i["message"], "是" if i.get("needs_human") else ""])
        L.append(_table(["级别", "代码", "行", "说明", "需人工"], rows))
        if len(issues) > 200:
            L.append(f"\n_其余 {len(issues) - 200} 条见 result.json 的 issues 字段。_")
    else:
        L.append("_未发现问题。_")
    L.append("")

    L.append("## 7. 条目对照（按目标规范渲染）")
    L.append("")
    formatted = ctx.get("formatted_list", [])
    if formatted:
        for line in formatted[:120]:
            L.append(f"{line}")
            L.append("")
    else:
        L.append("_无条目。_")

    L.append("## 8. 来源、不确定性与限制")
    L.append("")
    L.append("**来源**")
    for s in ctx.get("sources", []):
        L.append(f"- `{s.get('path')}`：{s.get('role')}，sha256 `{s.get('sha256', '')[:16]}`，{s.get('note', '')}")
    L.append("")
    L.append("**不确定性**")
    for u in ctx.get("uncertainty", []) or ["无"]:
        L.append(f"- {u}")
    L.append("")
    L.append("**限制**")
    for x in ctx.get("limits", []) or ["无"]:
        L.append(f"- {x}")
    L.append("")
    return "\n".join(L)
