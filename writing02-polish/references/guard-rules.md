# 守恒规则（guard rules）

本文件是 `scripts/guard_check.py` 的规格说明。**能被机检的只有下面这些线索；语义等价、语法正确、语域贴合都不在机检范围内**，脚本会在 `not_checked` 里如实声明。

## 1. 必须守恒的九类线索

| 类别 | 提取方式 | 违规码 | 默认严重度 |
|---|---|---|---|
| 数字 | 独立数词（含千分位、负数、小数） | `NUM_MISMATCH` | error |
| 数值+单位 | 数词紧邻的单位（mL、mg、°C、%…） | `UNIT_CHANGED` | warn |
| 引用 | `[12]`、`(Smith et al., 2020)`、`\cite{}`、`\ref{}`、`\label{}` | `CITATION_MISMATCH` | error |
| 图表/公式指向 | `Fig. 3`、`Table 2`、`Eq. (1)`、`图 3`、`表 2` | `XREF_MISMATCH` | error |
| 公式 | `$...$`、`$$...$$`、`\(...\)`、`equation/align` 环境 | `EQUATION_CHANGED` | error |
| 限定强度 | strong / moderate / weak 三级词表 | `HEDGE_STRENGTHENED`、`HEDGE_DROPPED`、`HEDGE_WEAKENED` | error / error / warn |
| 否定 | `not / no / never / without / cannot / 不 / 未 / 无` 等 | `NEGATION_CHANGED` | error |
| 逻辑关系 | 因果 / 条件 / 让步 / 转折 四类连接词 | `CAUSAL_ADDED`、`RELATION_DROPPED`、`CONDITION_ADDED` | error / warn / warn |
| 术语 | 术语表 `locked: true` 条目 | `TERM_LOCKED_MISSING`、`TERM_VARIANT` | error / warn |

## 2. 归一化（避免假阳性）

比对前统一做以下归一，两侧同规则，所以不会掩盖真实改动：

- 全角/半角、弯引号/直引号、Unicode 连字符 `−–—` → `-`
- 千分位逗号去掉（`1,234` ≡ `1234`）
- `5 %` ≡ `5%`（空格不计）
- `Fig.` / `Figure` / `FIGURE` ≡ `fig`；`Table`/`Tab.` ≡ `tab`；`Equation`/`Eq.` ≡ `eq`
- 数值 `1.0` 与 `1.00` 视为**不同**（有效位变化必须报告，不得静默）
- 词形变化（`suggest` → `suggests`）视为**不同**线索，但严重度按规则降级

## 3. 限定强度三级表（节选，完整表在 `scripts/polishlib.py`）

| 级别 | 英文 | 中文 | 含义 |
|---|---|---|---|
| strong | demonstrate / prove / show / confirm / establish / clearly / must / always / never | 证明 / 证实 / 确定 / 必然 / 完全 | 事实断言 |
| moderate | indicate / suggest / appear / likely / probably / tend / may / can / consistent with | 表明 / 提示 / 可能 / 倾向于 | 有证据的推断 |
| weak | might / could / possibly / perhaps / cannot exclude / remains unclear | 推测 / 尚不清楚 / 无法排除 | 弱推测 |

**升级即 error**：moderate/weak → strong（例如 `suggest` 改成 `demonstrate`）。
**全删即 error**：原文有限定词，改文一个不剩，且该单元含结论动词或统计显著表述。
**降级即 warn**：strong → moderate/weak（例如 `demonstrate` 改成 `suggest`）。
`significant/significantly` 单独记为统计信号，消失报 `STAT_CLAIM_DROPPED`（warn），因为统计显著与修辞强调需人工分辨。

## 4. 逻辑关系规则

| 情形 | 判定 | 理由 |
|---|---|---|
| 原文无因果词，改文新增 `because/therefore/导致` | `CAUSAL_ADDED` (error) | 把相关写成因果，是最常见的"改坏" |
| 原文有因果词，改文全无 | `RELATION_DROPPED` (warn) | 因果被抹平为并列 |
| 原文无条件词，改文新增 `if/unless` | `CONDITION_ADDED` (warn) | 结论被附加条件 |
| 原文有让步/转折，改文全无 | `RELATION_DROPPED` (warn) | 让步被删除会强化结论 |

## 5. 最小编辑

`similarity` = 词级 `difflib` 比值（中文按字切）。低于 `--min-similarity`（默认 0.55）报 `REWRITE_EXCESSIVE`（warn）。这不是禁止重写，而是要求**重写必须被声明**：在 `edited.json` 的 `declared` 里写明 `REWRITE_EXCESSIVE` 与理由，严重度降为 `accepted`。

## 6. 声明机制（唯一的合法例外通道）

`edited.json` 每个单元可带：

```json
{"unit_id": "U-0007", "text": "...", "declared": [
  {"code": "REWRITE_EXCESSIVE", "reason": "原句为 68 词悬垂结构，按目标期刊要求拆为两句"}
]}
```

- `declared` 里的 `code` 必须来自本文件第 1 节的违规码；
- `reason` 为空则**不生效**（视为未声明）；
- 声明后严重度变为 `accepted`，仍出现在报告里，供评审判断"该不该改"；
- **不得用声明掩盖改数、删引用、反转否定**——这三类即使声明也保持 error。

## 7. 覆盖与结构

| 违规码 | 含义 |
|---|---|
| `COVERAGE_MISSING_UNIT` | 某段没有润色结果（漏段） |
| `COVERAGE_DUPLICATE_UNIT` | 同一段出现两次 |
| `COVERAGE_UNKNOWN_UNIT` | 改文出现源文本没有的单元 |
| `STRUCTURE_CHANGED` | 单元顺序、块类型（标题/正文/图注）或标题层级变了 |
| `SENTENCE_COUNT_CHANGED` | 句数变化（合句/拆句），需声明 |
| `LANG_MIXED` | 英文任务里出现大段中文，或反之 |

## 8. 句级检查（v2）

限定强度、否定、逻辑连接三类线索**默认按句配对检查**，不再只看整段。

| 情形 | 行为 | 违规码 |
|---|---|---|
| 句数相同 | 按序配对，逐句比较 | 违规的 `unit_id` 形如 `U-0003/S2` |
| 句数不同 | 按词级相似度贪心配对（阈值 0.34） | 同上，未配对句单独报告 |
| 配对覆盖率 < 0.6 | **放弃句级**，退回单元级比较，并明确告知 | `SENTENCE_PAIR_UNRELIABLE`（warn） |
| 原文某句在改文找不到 | 报告"可能被合并或删除" | `SENTENCE_UNPAIRED`（warn） |
| 改文多出新句且含因果/否定 | 报告新增断言 | `CAUSAL_ADDED` / `NEGATION_CHANGED`（error），`unit_id` 形如 `U-0003/T4` |

**不允许**在配对不可靠时"当作通过"。退回单元级时，报告里必须出现 `SENTENCE_PAIR_UNRELIABLE`，评审据此知道这一段的句级结论不可用。

已知限制：单个大写字母后接句点（`cohort A.`）会被当作人名缩写而不切句，此时句级粒度变粗，属已知行为。

## 9. 双语对照（v2）

`edited.json` 的单元可以写成 `{"unit_id": ..., "source": "...", "target": "..."}`：

| 情形 | 行为 |
|---|---|
| 全部单元有 `target` | 逐单元对齐，`bilingual[].aligned = true`，可输出 `bilingual.md` |
| 某单元缺 `target` | 保留原文、`aligned = false`、`gap = "no_target"`，并报 `BILINGUAL_MISSING_TARGET`（warn），**不补写内容** |
| 单语任务（无 `target`） | 不启用双语，不强制生成对照文件 |
| 跨语言（源 en、译 zh） | 不做句级配对（跨语言相似度无意义），限定/否定/连接按**单元级**比较，中英词表同时覆盖 |

数字与单位在跨语言时按 `unit-equivalence.md` 归一，`12 名` 与 `12`、`24 小时` 与 `24 h` 视为相同，不会误报。

## 10. 预算与降级（v2）

`plan_batches.py` 只做计划，不调用模型，`executed` 恒为 `false`。

| 项 | 规则 |
|---|---|
| 请求上限 | 64 次，其中 2 次留给读输入与 finalize，其余给批次 |
| 批次容量 | 单批 ≤40 单元，且估算 token 不超过 `(16384-2600)×0.55` |
| 两阶段 | phase 1 `coverage` 覆盖全部单元（最小编辑）；phase 2 `polish` 只处理长单元/线索密集单元 |
| 预算不足 | 只跑 phase 1，phase 2 记为未完成，`result.json` 必须写 `status: partial` |
| 中途失败 | 立即 `finalize_result.py` 落盘，`missing_units` 与 `limits` 写清未处理部分 |
| 禁止 | 把未处理单元写成已润色；把 `partial` 写成 `ok`；声称批次已执行 |

## 11. 明确不判的东西

- 语法是否已完全正确（脚本没有语法分析器，也不假装有）
- 改写后是否更好读
- 术语译法是否符合领域惯例（只按术语表判）
- 语义是否等价（只判线索守恒）
- 句级配对不可靠时的局部结论（见 `SENTENCE_PAIR_UNRELIABLE`）
- 跨语言译文的忠实度（只做单元级线索比较，不做翻译质量评价）

这四项必须写进 `limits`，不能靠"机检通过"暗示质量已达标。
