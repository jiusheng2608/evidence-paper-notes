#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""guard_check.py — 正文 vs 事实账本的守恒检查。

用法：
    python guard_check.py --draft /app/work/manuscript.md --facts /app/work/facts.json \
        --out /app/work/violations.json --report /app/work/guard_report.md \
        [--declarations /app/work/declarations.json]

退出码：0 无 error；1 存在 error 级违规；2 输入缺失/不可读。

违规码与严重度见 references/guard-rules.md。硬错误（改数、改划分、编基线、私解冲突、
补造缺口值）**不可通过声明豁免**。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mllib as ml  # noqa: E402

HARD_CODES = {"NUM_UNSOURCED", "NUM_VALUE_DRIFT", "UNIT_DROPPED", "UNIT_MISMATCH",
              "SPLIT_ROLE_CONFLICT", "CONDITION_MIXED", "BASELINE_UNKNOWN",
              "GAP_SILENTLY_FILLED", "CONFLICT_SILENTLY_RESOLVED", "TABLE_MISMATCH",
              "PROSE_TABLE_DRIFT", "SPLIT_RATIO_MISMATCH"}

SEVERITY = {
    "NUM_UNSOURCED": "error",
    "NUM_VALUE_DRIFT": "error",
    "UNIT_DROPPED": "error",
    "UNIT_MISMATCH": "error",
    "SPLIT_ROLE_CONFLICT": "error",
    "CONDITION_MIXED": "error",
    "BASELINE_UNKNOWN": "error",
    "GAP_SILENTLY_FILLED": "error",
    "CONFLICT_SILENTLY_RESOLVED": "error",
    "TABLE_MISMATCH": "error",
    "PROSE_TABLE_DRIFT": "error",
    "SPLIT_RATIO_MISMATCH": "error",
    "NUM_NAME_UNRESOLVED": "warn",
    "CONFLICT_DECLARED": "warn",
    "BINDING_MISSING": "warn",
    "TERM_UNSOURCED": "warn",
    "CLAIM_OUT_OF_SCOPE": "warn",
    "SEED_NOT_REPORTED": "warn",
    "RESULT_IN_METHODS": "warn",
}

STOP_TOKENS = {
    "the", "and", "for", "with", "from", "this", "that", "these", "those", "table",
    "figure", "section", "eq", "equation", "algorithm", "step", "appendix", "ref",
    "gpu", "cpu", "api", "json", "csv", "pdf", "html", "url", "http", "https",
    "a", "an", "i", "ii", "iii", "iv", "v", "vi", "no", "ok", "todo", "tbd",
    "ml", "ai", "nlp", "cv", "llm", "llms", "rl", "sota", "e", "g", "n",
}

CLAIM_VERBS = re.compile(r"(证明|表明|证实|说明该方法|因此|由此可见|显著优于|"
                         r"\bprove[sd]?\b|\bdemonstrat\w*|\bconfirm\w*|\btherefore\b|"
                         r"\bthus\b|\boutperform\w*)", re.IGNORECASE)

ROLE_WORDS = {
    "train": re.compile(r"(训练集|训练数据|训练样本|training\s+set|train\s+set|train\s+split)", re.I),
    "val": re.compile(r"(验证集|验证数据|开发集|validation\s+set|val\s+set|dev\s+set)", re.I),
    "test": re.compile(r"(测试集|测试数据|测试样本|test\s+set|test\s+split|held-?out)", re.I),
}

LEAK_PATTERNS = [
    (re.compile(r"在?\s*(?:测试集|test\s*set|测试数据)\s*(?:上|中)?\s*"
                r"(?:训练|微调|调参|调优|选模型|early\s*stop|早停)", re.I),
     "在测试集上训练/调参（数据泄漏）"),
    (re.compile(r"(?:训练集|train\s*set)\s*(?:上|中)?\s*(?:评估|评测|报告|测试)\s*(?:最终|性能|结果)", re.I),
     "在训练集上报告最终性能"),
    (re.compile(r"(?:用|使用)\s*(?:测试集|test\s*set)\s*(?:选择|挑选|确定)\s*"
                r"(?:超参|超参数|模型|轮数|epoch)", re.I),
     "用测试集选超参"),
]

# 「名称—连接词—数值」之间允许出现的连接成分；出现别的实义词即视为非赋值
CONNECT_RE = re.compile(
    r"(?:[为是取设共约用有固定的等于:：=，、\s]"
    r"|步数|轮数|大小|系数|取值|数量|次数|长度|规模|比例|阈值|维度)*")

SURFACE_CACHE = {}


def surfaces_for(name, facts_by_name):
    """一个事实名可能的写法：原名、空格化、连字符化、别名。"""
    if name in SURFACE_CACHE:
        return SURFACE_CACHE[name]
    out = {name, name.replace("_", " "), name.replace("_", "-")}
    for alias, target in ml.NAME_ALIASES.items():
        if target == name and len(alias) >= 2:
            out.add(alias)
    out = {s for s in out if len(s) >= 2}
    SURFACE_CACHE[name] = sorted(out, key=len, reverse=True)
    return SURFACE_CACHE[name]


def split_sentences(text):
    """按行 + 句末标点切句，保留 1-based 行号。

    跳过：空行、Markdown 标题、表格行、代码围栏——这些不是叙述句，
    表格由独立的表格检查处理，标题里的编号不是实验数值。
    """
    out = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("|") or s.startswith("```"):
            continue
        for part in re.split(r"(?<=[。！？；!?;])\s*", s):
            part = part.strip()
            if not part:
                continue
            for sub in re.split(r"(?<=[a-z\)\]%])\.\s+(?=[A-Z])", part):
                if sub.strip():
                    out.append((sub.strip(), lineno))
    return out


def load_declarations(path):
    if not path or not os.path.exists(path):
        return []
    try:
        data = json.loads(ml.read_text(path)[0])
    except ValueError:
        return []
    if isinstance(data, dict):
        data = data.get("declarations", [])
    return [d for d in data if isinstance(d, dict) and d.get("code") and d.get("reason")]


def main(argv=None):
    ap = argparse.ArgumentParser(description="方法与实验章节守恒检查")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--declarations", default=None)
    ap.add_argument("--max-violations", type=int, default=400)
    args = ap.parse_args(argv)

    for p in (args.draft, args.facts):
        if not os.path.exists(p):
            print(f"ERROR 输入缺失: {p}", file=sys.stderr)
            return 2
    draft, _ = ml.read_text(args.draft)
    ledger = json.loads(ml.read_text(args.facts)[0])
    facts = ledger.get("facts", [])
    conflicts = ledger.get("conflicts", [])
    gaps = ledger.get("gaps", [])
    lexicon = {t.lower() for t in ledger.get("lexicon", [])}
    number_pool = ledger.get("number_pool", {})

    by_name, by_value = {}, {}
    for f in facts:
        if f.get("gap"):
            continue
        by_name.setdefault(f["name"], []).append(f)
        by_value.setdefault(f["value"], []).append(f)
    gap_fact_names = {g["name"] for g in gaps}
    all_names = sorted(set(by_name) | gap_fact_names, key=len, reverse=True)
    surface_map = {}
    for n in all_names:
        for s in surfaces_for(n, by_name):
            surface_map.setdefault(s.lower(), set()).add(n)
    surfaces_sorted = sorted(surface_map, key=len, reverse=True)

    split_facts = [f for f in facts if f.get("kind") == "split" and f.get("role")]
    ratio_facts = [f for f in facts if f.get("name") == "split_ratio" and not f.get("gap")]
    conflict_names = {c["name"]: c for c in conflicts}
    gap_names = {g["name"]: g for g in gaps}
    declarations = load_declarations(args.declarations)

    violations, bindings = [], []
    declared_hits = set()

    seen_v = set()

    def add(code, message, excerpt, line, fact_ids=None, suggestion=""):
        key = (code, message, line)
        if key in seen_v:
            return
        seen_v.add(key)
        v = {"code": code, "severity": SEVERITY.get(code, "warn"), "message": message,
             "excerpt": excerpt, "line": line, "fact_ids": fact_ids or [],
             "suggestion": suggestion}
        if code in HARD_CODES:
            v["waivable"] = False
        else:
            for d in declarations:
                if d["code"] == code and str(d.get("match", "")) and str(d["match"]) in excerpt:
                    v["severity"] = "accepted"
                    v["declared_reason"] = d["reason"]
                    declared_hits.add((d["code"], str(d["match"])))
                    break
            else:
                v["waivable"] = True
        violations.append(v)

    # 段落级「冲突已声明」：同一段里既有取舍说明又提到该参数名，就算已交代
    explained_conflicts = set()
    for para in re.split(r"\n\s*\n", draft):
        if not re.search(r"(冲突|不一致|不同来源|以.{0,8}为准|按配置|按日志|conflict)", para, re.I):
            continue
        for n in conflict_names:
            for sf in surfaces_for(n, by_name):
                hit = (re.search(rf"(?<![A-Za-z0-9]){re.escape(sf)}(?![A-Za-z0-9])", para, re.I)
                       if sf.isascii() else (sf in para))
                if hit:
                    explained_conflicts.add(n)
                    break

    sentences = split_sentences(draft)
    for sent, line in sentences:
        low = sent.lower()
        # 1) 句中出现的候选事实名（带位置）
        cands = []
        for s in surfaces_sorted:
            if s.isascii():
                # 拉丁名按词边界匹配，避免 "test" 命中 "latest"、"lr" 命中 "color"
                for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(s)}(?![A-Za-z0-9])", low):
                    cands.append((m.start(), m.end(), surface_map[s]))
            else:
                idx = low.find(s)
                while idx >= 0:
                    cands.append((idx, idx + len(s), surface_map[s]))
                    idx = low.find(s, idx + 1)
        cands.sort()
        nums = ml.numbers_in(sent)
        # 去掉绑定标记里的数字（{{F0001}} / [F0001]）
        binding_spans = [(m.start(), m.end()) for m in re.finditer(r"\{\{F\d{4}\}\}|\[F\d{4}\]", sent)]
        # 划分比例整体比对，比例内部的数字不再单独核对
        ratio_spans = []
        for rm in re.finditer(r"(\d{1,3})\s*[:：]\s*(\d{1,3})\s*[:：]\s*(\d{1,3})", sent):
            ratio_spans.append(rm.span())
            token = ":".join(rm.groups())
            if ratio_facts and token not in {f["value"] for f in ratio_facts}:
                add("SPLIT_RATIO_MISMATCH",
                    f"正文划分比例 {token} 与账本 "
                    f"{', '.join(sorted({f['value'] for f in ratio_facts}))} 不一致",
                    sent, line, [f["fact_id"] for f in ratio_facts][:3],
                    "改回材料中的划分比例")

        def in_binding(pos):
            return any(a <= pos < b for a, b in binding_spans + ratio_spans)

        for num in nums:
            if in_binding(num["start"]):
                continue
            # 2) 归属：最近的左侧候选名（40 字符内），否则右侧（25 字符内）
            # 归属只在「名称—连接词—数值」紧邻时成立；跨过实义动词（存在/达到/包含）
            # 说明这不是一次参数赋值，宁可退回数值池，也不硬套一个参数名
            best, best_d = None, 10 ** 9
            for a, b, names in cands:
                if b <= num["start"] and num["start"] - b <= 40:
                    gap = sent[b:num["start"]].strip()
                    strong = bool(CONNECT_RE.fullmatch(gap))
                    d = (num["start"] - b) + (0 if strong else 100)
                elif a >= num["end"] and a - num["end"] <= 25:
                    gap = sent[num["end"]:a].strip()
                    strong = bool(CONNECT_RE.fullmatch(gap))
                    d = (a - num["end"]) + (0 if strong else 100) + 40
                else:
                    continue
                if d < best_d:
                    best, best_d = names, d
            if best is not None and best_d >= 100:
                best = None
            matched, attr_names = None, set()
            if best:
                attr_names = set(best)
                for n in sorted(best):
                    for f in by_name.get(n, []):
                        if f["value"] == num["norm"]:
                            matched = f
                            break
                    if matched:
                        break
                if matched is None:
                    gap_hit = sorted(n for n in best if n in gap_names)
                    if gap_hit:
                        for n in gap_hit:
                            add("GAP_SILENTLY_FILLED",
                                f"「{n}」在材料中为占位/缺失值，正文给出了具体值 {num['raw']}",
                                sent, line, [f["fact_id"] for f in gap_names[n]["facts"]][:4],
                                "删除该数值，改为追问作者或标注「未报告」")
                        continue
                    role_hit = None
                    for n in sorted(best):
                        if n not in ("train", "val", "test"):
                            continue
                        other = [f for f in split_facts
                                 if f.get("role") != n and f["value"] == num["norm"]]
                        if other:
                            role_hit = (n, other)
                            break
                    if role_hit:
                        add("SPLIT_ROLE_CONFLICT",
                            f"正文把 {num['raw']} 归到「{role_hit[0]}」，但账本中该值属于 "
                            f"「{role_hit[1][0].get('role')}」",
                            sent, line, [f["fact_id"] for f in role_hit[1][:3]],
                            "核对子集规模；训练/验证/测试的数字不得互换")
                        continue
                    expected = sorted({f["value"] for n in best for f in by_name.get(n, [])})
                    exp_ids = [f["fact_id"] for n in sorted(best) for f in by_name.get(n, [])][:4]
                    add("NUM_VALUE_DRIFT",
                        f"参数「{'/'.join(sorted(best))}」在正文写作 {num['raw']}，"
                        f"账本值为 {', '.join(expected) or '(空)'}",
                        sent, line, exp_ids,
                        "改回账本值；若账本本身过时，先更新材料并重建账本，不得在正文改数")
                    continue
            else:
                # 无名字归属：先看账本同值条目，再看材料数值池
                hits = by_value.get(num["norm"], [])
                hit_names = {f["name"] for f in hits}
                if len(hit_names) == 1:
                    matched = hits[0]
                    attr_names = {matched["name"]}
                elif len(hits) > 1:
                    matched = hits[0]
                    attr_names = {f["name"] for f in hits}
                    add("NUM_NAME_UNRESOLVED",
                        f"数值 {num['raw']} 在账本中对应多个参数 "
                        f"（{'/'.join(sorted(attr_names))}），句中未出现参数名，无法判断归属",
                        sent, line, [f["fact_id"] for f in hits[:4]],
                        "补上参数名，或改用「名称 + 数值 + 单位」的写法")
                elif num["norm"] in number_pool:
                    src = number_pool[num["norm"]][0]
                    add("NUM_NAME_UNRESOLVED",
                        f"数值 {num['raw']} 在材料 `{src['file']}:{src['line']}` 出现过，"
                        f"但句中无参数名，无法归到具体条目",
                        sent, line, [],
                        "补上参数名；纯叙述性数值可保留，但评审需能定位")
                    matched = None
                else:
                    add("NUM_UNSOURCED",
                        f"数值 {num['raw']} 在材料中找不到任何同值条目",
                        sent, line, [],
                        "删除该数值或从材料中补来源；不得为段落顺畅补数")
                    continue
            # 2b) 冲突 / 占位缺口：不论取值是否命中，都要报（「说得住」的核心）
            for n in sorted(attr_names):
                if n in conflict_names:
                    c = conflict_names[n]
                    explained = n in explained_conflicts or re.search(
                        r"(冲突|不一致|不同来源|配置(?:文件)?(?:中|里|为|取)|日志(?:中|里|为|取)|"
                        r"以.{0,8}为准|按配置|按日志|conflict|per\s+config|per\s+log)",
                        sent, re.I)
                    ids = [f["fact_id"] for f in c["facts"]][:4]
                    if explained:
                        add("CONFLICT_DECLARED",
                            f"「{n}」存在冲突取值 {c['values']}，正文已说明取舍依据",
                            sent, line, ids, "")
                    else:
                        add("CONFLICT_SILENTLY_RESOLVED",
                            f"「{n}」在材料中存在冲突取值 {c['values']}，"
                            f"正文直接取了 {num['raw']} 而未说明来源",
                            sent, line, ids,
                            "在正文或 uncertainty 中显式说明采用哪个来源、为什么")
                if n in gap_names:
                    add("GAP_SILENTLY_FILLED",
                        f"「{n}」在材料中为占位/缺失值，正文给出了具体值 {num['raw']}",
                        sent, line, [f["fact_id"] for f in gap_names[n]["facts"]][:4],
                        "删除该数值，改为追问作者或标注「未报告」")
            # 3) 单位守恒
            if matched and matched.get("unit"):
                fu = matched["unit"]
                if not num["unit"]:
                    add("UNIT_DROPPED",
                        f"「{matched['name']}」账本单位是 {fu}，正文 {num['raw']} 未带单位",
                        sent, line, [matched["fact_id"]],
                        f"补上单位 {fu}")
                elif num["unit"] != fu:
                    add("UNIT_MISMATCH",
                        f"「{matched['name']}」账本单位是 {fu}，正文写作 {num['unit']}",
                        sent, line, [matched["fact_id"]], f"改回 {fu}")
            if matched and matched.get("kind") == "metric":
                add("RESULT_IN_METHODS",
                    f"「{matched['name']}」的取值 {num['raw']} 属实验结果，方法章节不宜报结果数值",
                    sent, line, [matched["fact_id"]],
                    "移到结果章节；方法章节只写「用什么指标、怎么算」")
            if matched:
                bindings.append({"fact_id": matched["fact_id"], "name": matched["name"],
                                 "kind": matched.get("kind"), "value": matched["value"],
                                 "excerpt": sent[:160], "line": line})
            # 4) 划分角色冲突
            if split_facts:
                role_spans = []
                for r, rx in ROLE_WORDS.items():
                    for rm in rx.finditer(sent):
                        role_spans.append((rm.start(), rm.end(), r))
                role_spans.sort()
                nearest, nd = None, 10 ** 9
                for a, b, r in role_spans:
                    if b <= num["start"] and num["start"] - b <= 40:
                        if num["start"] - b < nd:
                            nearest, nd = r, num["start"] - b
                    elif a >= num["end"] and a - num["end"] <= 25:
                        if a - num["end"] < nd:
                            nearest, nd = r, a - num["end"]
                for r in ([nearest] if nearest else []):
                    same_role = [f for f in split_facts if f.get("role") == r]
                    if any(f["value"] == num["norm"] for f in same_role):
                        continue
                    other = [f for f in split_facts if f.get("role") != r and f["value"] == num["norm"]]
                    if other:
                        add("SPLIT_ROLE_CONFLICT",
                            f"正文把 {num['raw']} 归到「{r}」，但账本中该值属于 "
                            f"「{other[0].get('role')}」",
                            sent, line, [f["fact_id"] for f in other[:3]],
                            "核对子集规模；训练/验证/测试的数字不得互换")
        # 5) 条件串台
        for rx, why in LEAK_PATTERNS:
            if rx.search(sent):
                add("CONDITION_MIXED", why, sent, line, [],
                    "训练/验证/测试流程必须分开描述，测试集不得参与训练或选模")
        # 6) 越界结论
        if (CLAIM_VERBS.search(sent)
                and not re.search(r"(假设|待验证|检验|若|如果|hypothes)", sent)
                and not re.search(r"(不写|无法|不能|不予|不做|未|缺|没有)", sent)):
            add("CLAIM_OUT_OF_SCOPE",
                "方法与实验章节出现结论性表述，疑似越界到结果/讨论",
                sent, line, [], "改为过程性描述，或把结论移到结果章节")
        # 7) 未在材料中出现的专名（模型名/软件名）
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*", sent):
            if len(tok) < 3 or tok.lower() in STOP_TOKENS or tok.lower() in lexicon:
                continue
            looks_model = bool(re.search(r"\d", tok)) or bool(re.search(r"[A-Z]{2,}", tok))
            if not looks_model:
                continue
            if re.search(r"(基线|baseline|对比|compared|对照|相比|相较|优于|胜过|outperform)", sent, re.I):
                add("BASELINE_UNKNOWN",
                    f"基线/对照对象「{tok}」未在任何材料中出现",
                    sent, line, [], "删除该基线，或补材料来源与版本")
            else:
                add("TERM_UNSOURCED",
                    f"专名「{tok}」未在任何材料中出现",
                    sent, line, [], "核对是否笔误，或补材料来源")

    # 8) 表格 vs 账本
    table_names_in_draft = set()
    for line_no, raw in enumerate(draft.splitlines(), 1):
        s = raw.strip()
        if not s.startswith("|") or set(s) <= set("|-: "):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        name = ml.norm_name(re.sub(r"[`*]", "", cells[0]))
        if name not in by_name:
            continue
        table_names_in_draft.add(name)
        num = ml.norm_num(re.sub(r"[`*]", "", cells[1]))
        if num is None:
            continue
        vals = sorted({f["value"] for f in by_name[name]})
        if num not in vals:
            add("TABLE_MISMATCH",
                f"参数表「{cells[0]}」写 {cells[1]}，账本值为 {', '.join(vals)}",
                s, line_no, [f["fact_id"] for f in by_name[name]][:4],
                "表格数值必须与账本一致；正文与表格同时改")

    # 8b) 绑定覆盖：正文数值必须能在参数表或行内绑定标记里找到事实 ID
    inline_ids = set(re.findall(r"\{\{(F\d{4})\}\}|\[(F\d{4})\]", draft))
    inline_ids = {a or b for a, b in inline_ids}
    bind_kinds = {"param", "seed", "version", "hardware"}
    unbound = sorted({b["name"] for b in bindings
                      if b.get("kind") in bind_kinds
                      and b["name"] not in table_names_in_draft
                      and b["fact_id"] not in inline_ids})
    if unbound:
        add("BINDING_MISSING",
            f"{len(unbound)} 个参数的数值在正文出现，但参数表与行内标记都未给事实 ID："
            f"{', '.join(unbound[:8])}",
            "", 0, [], "在参数表补「事实 ID」列，或在数值后加 {{F####}}")

    # 9) 正文与参数表漂移
    for b in bindings:
        if b["name"] in table_names_in_draft and b["name"] not in conflict_names:
            table_val = None
            for line_no, raw in enumerate(draft.splitlines(), 1):
                s = raw.strip()
                if s.startswith("|") and ml.norm_name(re.sub(r"[`*]", "", s.strip("|").split("|")[0])) == b["name"]:
                    cells = [c.strip() for c in s.strip("|").split("|")]
                    if len(cells) >= 2:
                        table_val = ml.norm_num(re.sub(r"[`*]", "", cells[1]))
                    break
            if table_val and table_val != b["value"]:
                add("PROSE_TABLE_DRIFT",
                    f"「{b['name']}」正文写 {b['value']}，参数表写 {table_val}",
                    b["excerpt"], b["line"], [], "正文与参数表取同一账本值")

    # 10) 种子是否报告
    if "seed" in by_name and not any(b["name"] == "seed" for b in bindings):
        add("SEED_NOT_REPORTED",
            "账本记录了随机种子，但正文未报告",
            "", 0, [f["fact_id"] for f in by_name["seed"]][:2],
            "在实验设置中写明种子与重复次数")

    violations = violations[: args.max_violations]
    errors = [v for v in violations if v["severity"] == "error"]
    warns = [v for v in violations if v["severity"] == "warn"]
    accepted = [v for v in violations if v["severity"] == "accepted"]
    by_code = {}
    for v in violations:
        by_code[v["code"]] = by_code.get(v["code"], 0) + 1

    doc = {
        "schema": "methods-guard/1",
        "case_id": ledger.get("case_id"),
        "summary": {"n_violations": len(violations), "n_error": len(errors),
                    "n_warn": len(warns), "n_accepted": len(accepted),
                    "by_code": dict(sorted(by_code.items())),
                    "verdict": "fail" if errors else ("pass_with_warnings" if warns else "pass")},
        "violations": violations,
        "bindings": bindings,
        "checks": {
            "checked": ["NUM_UNSOURCED", "NUM_VALUE_DRIFT", "UNIT_DROPPED", "UNIT_MISMATCH",
                        "SPLIT_ROLE_CONFLICT", "CONDITION_MIXED", "BASELINE_UNKNOWN",
                        "GAP_SILENTLY_FILLED", "CONFLICT_SILENTLY_RESOLVED", "TABLE_MISMATCH",
                        "PROSE_TABLE_DRIFT", "BINDING_MISSING", "TERM_UNSOURCED",
                        "CLAIM_OUT_OF_SCOPE", "SEED_NOT_REPORTED"],
            "not_checked": [
                "数值是否被材料之外的外部事实支持（只比对账本，不联网）",
                "句子是否通顺、术语译法是否符合领域惯例",
                "步骤顺序在物理/逻辑上是否可行（只检查文字是否覆盖，不判科学正确性）",
                "统计检验是否选对（只核对是否写了，不判是否该写）",
            ],
        },
        "declarations_used": sorted(f"{c}:{m}" for c, m in declared_hits),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
        fh.write("\n")

    if args.report:
        write_report(args.report, doc)
    print(f"{'FAIL' if errors else 'PASS'} errors={len(errors)} warns={len(warns)} "
          f"accepted={len(accepted)} bindings={len(bindings)} -> {args.out}")
    return 1 if errors else 0


def write_report(path, doc):
    lines = ["# 守恒检查报告", "",
             f"- verdict: **{doc['summary']['verdict']}**",
             f"- error: {doc['summary']['n_error']} / warn: {doc['summary']['n_warn']} / "
             f"accepted: {doc['summary']['n_accepted']}",
             f"- bindings: {len(doc['bindings'])}", ""]
    if doc["summary"]["by_code"]:
        lines += ["## 按违规码统计", "", "| code | count |", "|---|---|"]
        lines += [f"| `{k}` | {v} |" for k, v in doc["summary"]["by_code"].items()]
        lines.append("")
    if doc["violations"]:
        lines += ["## 违规明细", ""]
        for i, v in enumerate(doc["violations"], 1):
            lines.append(f"### {i}. `{v['code']}` ({v['severity']}) @ L{v['line']}")
            lines.append("")
            lines.append(f"- 问题：{v['message']}")
            if v["excerpt"]:
                lines.append(f"- 原句：`{v['excerpt'][:200]}`")
            if v["fact_ids"]:
                lines.append(f"- 相关事实：{', '.join(v['fact_ids'])}")
            if v["suggestion"]:
                lines.append(f"- 建议：{v['suggestion']}")
            if v.get("declared_reason"):
                lines.append(f"- 已声明：{v['declared_reason']}")
            lines.append("")
    else:
        lines += ["## 违规明细", "", "无。", ""]
    lines += ["## 未检查项", ""] + [f"- {x}" for x in doc["checks"]["not_checked"]] + [""]
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
