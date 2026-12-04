#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""coverage.py — 六要素覆盖表 + 缺口追问清单。

六要素（题面「结果完整性」原文）：步骤、实验设置、参数、数据集、对照、复现与限制。

用法：
    python coverage.py --draft /app/work/manuscript.md --facts /app/work/facts.json \
        --out /app/work/coverage.json --questions /app/work/questions.md

判定是**双侧**的：材料侧有依据（ledger） + 正文侧有落地（draft）。只有单侧 → partial。
缺口不补写，一律转成追问条目。

退出码：0 完成；2 输入缺失。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mllib as ml  # noqa: E402

ELEMENTS = [
    ("steps", "方法步骤", "有序、可执行的步骤序列（每步输入/操作/输出/判断条件）"),
    ("settings", "实验设置", "训练/验证/测试流程分开；硬件、软件版本、运行环境"),
    ("params", "参数与来源", "名称、取值、单位、作用对象、来源；正文与参数表对齐"),
    ("datasets", "数据集与划分", "名称、版本、规模、预处理、划分比例、随机方式、子集用途"),
    ("controls", "对照实验", "基线对象及版本、是否同预算、指标与统计方式"),
    ("reproducibility", "复现与限制", "代码版本、环境、命令、数据获取；限制指向具体失效场景"),
]

STEP_RX = re.compile(r"(首先|先|然后|接着|随后|最后|第一步|第二步|再|之后|"
                     r"\bfirst\b|\bthen\b|\bnext\b|\bfinally\b|\bsubsequently\b|"
                     r"\bwe\s+(?:first|then|apply|train|compute|extract|normalize)\b)", re.I)
SETTING_RX = re.compile(r"(GPU|CPU|A100|V100|H100|显卡|显存|内存|CUDA|cuDNN|PyTorch|TensorFlow|"
                        r"Python|版本|环境|容器|镜像|单卡|多卡|节点)", re.I)
PARAM_RX = re.compile(r"(学习率|批大小|批次大小|权重衰减|轮数|dropout|层数|"
                      r"learning\s*rate|batch\s*size|weight\s*decay|epochs?|"
                      r"warmup|momentum|优化器|optimizer)", re.I)
DATA_RX = re.compile(r"(数据集|语料|样本|图像|划分|训练集|验证集|测试集|"
                     r"dataset|corpus|split|train\s*set|test\s*set|validation)", re.I)
CTRL_RX = re.compile(r"(基线|对照|消融|ablation|baseline|control|compared\s+with|"
                     r"同等预算|same\s+budget|公平)", re.I)
REPRO_RX = re.compile(r"(随机种子|种子|seed|复现|reproduc|代码|commit|仓库|"
                      r"requirements|environment\.ya?ml|命令|command|`[^`]+`)", re.I)
LIMIT_RX = re.compile(r"(限制|局限|不适用|失效|仅在|仅适用|无法|未覆盖|"
                      r"limitation|only\s+applies|caveat|fail)", re.I)


def section_of(draft):
    """按 markdown 标题切段，返回 [(heading, body)]。无标题则整体一段。"""
    parts, cur, buf = [], "(root)", []
    for line in draft.splitlines():
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", line)
        if m:
            parts.append((cur, "\n".join(buf)))
            cur, buf = m.group(2).strip(), []
        else:
            buf.append(line)
    parts.append((cur, "\n".join(buf)))
    return [(h, b) for h, b in parts if b.strip() or h != "(root)"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="六要素覆盖与追问清单")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--questions", default=None)
    args = ap.parse_args(argv)

    for p in (args.draft, args.facts):
        if not os.path.exists(p):
            print(f"ERROR 输入缺失: {p}", file=sys.stderr)
            return 2
    draft, _ = ml.read_text(args.draft)
    ledger = json.loads(ml.read_text(args.facts)[0])
    facts = [f for f in ledger.get("facts", []) if not f.get("gap")]
    kinds = {}
    for f in facts:
        kinds.setdefault(f["kind"], []).append(f)

    secs = section_of(draft)
    body_all = draft

    def ledger_n(*ks):
        return sum(len(kinds.get(k, [])) for k in ks)

    checks = {
        "steps": (len(re.findall(STEP_RX, body_all)), ledger_n("other"),
                  len(re.findall(STEP_RX, body_all)) >= 3),
        "settings": (len(re.findall(SETTING_RX, body_all)), ledger_n("hardware", "version", "setting"),
                     bool(SETTING_RX.search(body_all))),
        "params": (len(re.findall(PARAM_RX, body_all)), ledger_n("param", "seed"),
                   bool(PARAM_RX.search(body_all))),
        "datasets": (len(re.findall(DATA_RX, body_all)), ledger_n("dataset", "split"),
                     bool(DATA_RX.search(body_all))),
        "controls": (len(re.findall(CTRL_RX, body_all)), ledger_n("baseline"),
                     bool(CTRL_RX.search(body_all))),
        "reproducibility": (len(re.findall(REPRO_RX, body_all)) + len(re.findall(LIMIT_RX, body_all)),
                            ledger_n("seed", "version") + (1 if kinds.get("setting") else 0),
                            bool(REPRO_RX.search(body_all)) and bool(LIMIT_RX.search(body_all))),
    }

    items, questions = [], []
    qid = 0
    for key, label, desc in ELEMENTS:
        n_draft, n_ledger, draft_ok = checks[key]
        if n_ledger > 0 and draft_ok:
            status = "covered"
        elif n_ledger > 0 or draft_ok:
            status = "partial"
        else:
            status = "missing"
        item = {"element": key, "label": label, "requirement": desc,
                "status": status, "draft_hits": n_draft, "ledger_facts": n_ledger}
        items.append(item)
        if status != "covered":
            qid += 1
            if n_ledger == 0:
                q = f"材料中没有可识别的「{label}」信息。请补充：{desc}。"
                ev = "ledger: 0 facts"
                blocking = "blocking"
            elif not draft_ok:
                q = f"材料中有 {n_ledger} 条「{label}」相关记录，但正文未写入。请确认应写哪几条、写在哪一节。"
                ev = f"ledger: {n_ledger} facts"
                blocking = "blocking"
            else:
                q = f"「{label}」只覆盖了一部分（正文 {n_draft} 处、材料 {n_ledger} 条）。请确认是否还有未写出的记录。"
                ev = f"draft_hits={n_draft}, ledger={n_ledger}"
                blocking = "non_blocking"
            questions.append({"q_id": f"Q{qid:02d}", "element": key, "blocking": blocking,
                              "question": q, "evidence": ev})

    # 冲突 / 占位缺口 → 逐条追问（这些是最该问的）
    for c in ledger.get("conflicts", []):
        qid += 1
        srcs = sorted({f"{f['source']['file']}:{f['source']['line']}" for f in c["facts"]})
        questions.append({
            "q_id": f"Q{qid:02d}", "element": "params", "blocking": "blocking",
            "question": f"参数「{c['name']}」在材料中有 {len(c['values'])} 个不同取值 "
                        f"{c['values']}（{'; '.join(srcs)}）。请确认以哪个为准、为什么。",
            "evidence": "; ".join(f"{f['source']['file']}:{f['source']['line']} {f['source']['quote']}"
                                  for f in c["facts"][:4]),
        })
    for g in ledger.get("gaps", []):
        qid += 1
        questions.append({
            "q_id": f"Q{qid:02d}", "element": "params", "blocking": "blocking",
            "question": f"参数「{g['name']}」在材料中是占位值（{'; '.join(f['value'] for f in g['facts'])}），"
                        f"请提供真实取值或确认删除该字段。",
            "evidence": "; ".join(f"{f['source']['file']}:{f['source']['line']}" for f in g["facts"][:4]),
        })
    for n in ledger.get("notes", []):
        qid += 1
        questions.append({
            "q_id": f"Q{qid:02d}", "element": "reproducibility", "blocking": "non_blocking",
            "question": f"材料「{n['file']}」未能完整读取（{n['code']}: {n['detail']}）。"
                        f"请提供可读版本或确认该材料可忽略。",
            "evidence": n["file"],
        })

    covered = sum(1 for i in items if i["status"] == "covered")
    doc = {
        "schema": "methods-coverage/1",
        "case_id": ledger.get("case_id"),
        "summary": {"covered": covered, "partial": sum(1 for i in items if i["status"] == "partial"),
                    "missing": sum(1 for i in items if i["status"] == "missing"),
                    "elements": len(items),
                    "coverage_ratio": round(covered / len(items), 3),
                    "blocking_questions": sum(1 for q in questions if q["blocking"] == "blocking")},
        "items": items,
        "questions": questions,
        "note": "覆盖判定是双侧的：材料侧有依据 + 正文侧有落地才算 covered；"
                "缺口不补写，只转追问。",
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
        fh.write("\n")

    if args.questions:
        lines = ["# 缺口追问清单（交作者确认，不自行补写）", "",
                 f"- case: `{doc['case_id']}`",
                 f"- blocking: {doc['summary']['blocking_questions']} / "
                 f"total: {len(questions)}", "",
                 "| 编号 | 要素 | 级别 | 问题 | 证据 |", "|---|---|---|---|---|"]
        for q in questions:
            ev = q["evidence"].replace("|", "\\|")[:120]
            lines.append(f"| {q['q_id']} | {q['element']} | {q['blocking']} | "
                         f"{q['question']} | `{ev}` |")
        lines += ["", "## 使用方式", "",
                  "1. `blocking` 条目未解决前，正文对应位置写「未报告 / 待作者确认」，不得填值；",
                  "2. `non_blocking` 条目可先按材料现状成稿，在 `uncertainty[]` 中留痕；",
                  "3. 作者答复后，把答复写回材料文件并**重建账本**，再重跑检查——不要直接改正文。"]
        os.makedirs(os.path.dirname(os.path.abspath(args.questions)) or ".", exist_ok=True)
        with open(args.questions, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines))

    print(f"OK covered={covered}/{len(items)} partial={doc['summary']['partial']} "
          f"missing={doc['summary']['missing']} questions={len(questions)} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
