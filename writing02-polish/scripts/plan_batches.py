#!/usr/bin/env python3
"""Plan the model-request budget for one case. Planning only - it never calls a
model and never pretends a batch was executed.

The runtime contract allows 64 model requests, 900 seconds and 16384 tokens per
response. This script turns a `units.json` into an ordered batch plan:

  phase 1 "coverage"  every unit, minimal edit, so nothing is left unpolished
  phase 2 "polish"    the units that need register/clarity work, if budget left

Usage:
    python plan_batches.py --units units.json --out batches.json \
        [--progress progress.json] [--max-requests 64] [--max-seconds 900] \
        [--tokens-per-request 16384]

`--progress` is a JSON file like {"done_units": ["U-0001", ...]}; already-done
units are excluded so a resumed run re-plans only what is left.

Exit codes: 0 plan written, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import polishlib as P  # noqa: E402

RESERVE_TOKENS = 2600          # system + task + instructions per request
SAFETY_RATIO = 0.55            # do not fill a response to the brim
SECONDS_PER_REQUEST = 12.0     # conservative estimate, measured locally ~2s/script


def est_tokens(text: str, lang: str) -> int:
    if lang == "zh":
        return int(len(text) / 1.6) + 8
    return int(len(text) / 4) + 8


def needs_polish(u: dict) -> bool:
    """Heuristic only: long units, many sentences, or many guard hits."""
    guards = u.get("guards") or {}
    hits = sum(len(v) for v in guards.values() if isinstance(v, list))
    return len(u.get("text", "")) > 400 or len(u.get("sentences") or []) > 4 or hits > 8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--progress", default=None)
    ap.add_argument("--max-requests", type=int, default=64)
    ap.add_argument("--max-seconds", type=int, default=900)
    ap.add_argument("--tokens-per-request", type=int, default=16384)
    ap.add_argument("--max-units-per-batch", type=int, default=40)
    ap.add_argument("--reserve-requests", type=int, default=2,
                    help="requests kept for reading input and finalizing")
    args = ap.parse_args()

    doc = P.load_json(args.units)
    if not doc or not doc.get("units"):
        P.eprint("ERROR cannot read units.json")
        return 2
    lang = doc.get("lang", "en")

    done = set()
    if args.progress:
        prog = P.load_json(args.progress, {}) or {}
        done = set(prog.get("done_units") or [])

    units = [u for u in doc["units"] if u["unit_id"] not in done]
    cap = int((args.tokens_per_request - RESERVE_TOKENS) * SAFETY_RATIO)
    budget_requests = max(0, args.max_requests - args.reserve_requests)
    budget_seconds = args.max_seconds - 5

    def pack(items):
        batches, cur, cur_tok = [], [], 0
        for u in items:
            t = est_tokens(u.get("text", ""), lang)
            if cur and (cur_tok + t > cap or len(cur) >= args.max_units_per_batch):
                batches.append(cur)
                cur, cur_tok = [], 0
            cur.append(u)
            cur_tok += t
        if cur:
            batches.append(cur)
        return batches

    phase1 = pack(units)
    used = len(phase1)
    remaining_requests = max(0, budget_requests - used)
    remaining_seconds = max(0, budget_seconds - used * SECONDS_PER_REQUEST)
    extra_cap = int(remaining_seconds / SECONDS_PER_REQUEST)
    phase2 = pack([u for u in units if needs_polish(u)])[:min(remaining_requests, extra_cap)]

    def render(name, batches, offset):
        out = []
        for i, b in enumerate(batches):
            out.append({
                "batch_id": f"{name}-{i + 1:02d}",
                "phase": name,
                "unit_ids": [u["unit_id"] for u in b],
                "est_source_tokens": sum(est_tokens(u.get("text", ""), lang) for u in b),
                "est_response_tokens": min(
                    args.tokens_per_request, 400 * len(b) + 1200),
                "instruction": ("最小编辑：只改硬错误与语域，不改数字/单位/引用/公式/"
                                "限定/否定/因果；逐单元输出 text"
                                if name == "coverage" else
                                "语言优化：在守恒前提下提升可读性与语体，仍逐单元输出 text"),
                "executed": False,
            })
        return out

    batches = render("coverage", phase1, 0) + render("polish", phase2, len(phase1))
    total_requests = len(batches) + args.reserve_requests
    feasible = total_requests <= args.max_requests and \
        total_requests * SECONDS_PER_REQUEST <= args.max_seconds

    plan = {
        "generated_by": "plan_batches.py",
        "executed": False,
        "note": "本文件只是计划，不代表任何批次已被模型执行。实际执行由 Agent 按此顺序进行，"
                "并把已完成的 unit_id 写入 progress 文件后重跑本脚本。",
        "budget": {
            "max_requests": args.max_requests,
            "reserved_requests": args.reserve_requests,
            "max_seconds": args.max_seconds,
            "tokens_per_request": args.tokens_per_request,
            "est_tokens_per_batch_cap": cap,
        },
        "units_total": doc.get("unit_count"),
        "units_done": sorted(done),
        "units_pending": len(units),
        "phases": [
            {"name": "coverage", "batches": len(phase1),
             "note": "先完整覆盖：每单元至少过一次最小编辑，保证不漏段"},
            {"name": "polish", "batches": len(phase2),
             "note": "后语言优化：只处理长单元/多句/线索密集的单元"},
        ],
        "total_requests": total_requests,
        "est_seconds": round(total_requests * SECONDS_PER_REQUEST, 1),
        "feasible_within_budget": feasible,
        "batches": batches,
        "degrade_policy": [
            "预算将尽：只跑 phase 1，所有单元按最小编辑过一遍，phase 2 记为未完成",
            "时间将尽：立即调用 finalize_result.py 落盘，status=partial，limits 写清未处理单元",
            "任何情况下不得把未处理的单元写成已润色，也不得省略 missing_units",
        ],
    }
    P.dump_json(args.out, plan)
    print(f"pending_units={len(units)} batches={len(batches)} "
          f"requests={total_requests}/{args.max_requests} feasible={feasible} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
