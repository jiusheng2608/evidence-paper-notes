# 证据绑定：定位、偏移、强度与模态

## 1. 证据四元组

每条节点提及、每条边、每条合并记录、每个数值属性，都必须能落到：

```
(source_id, paragraph_id, char_range, quote)
```

- `source_id`：来自 `corpus-manifest.json`，不允许自造；
- `paragraph_id`：组织方 JATS 的 `@id`，**不是 PDF 页码**；
- `char_range`：在该段 `text` 中的 `[start, end)`，由脚本重定位后填入，不是模型自己数出来的；
- `quote`：逐字片段，用于人读复核。

## 2. 重定位算法

`kg_core.relocate_quote()` 三级：

1. **offset_hint**：若声明了 `offset` 且 `text[offset:offset+len(quote)] == quote`，直接采用；
2. **exact**：在整段中查找精确子串；
3. **normalized**：把段落与引文都做空白折叠（含全角空格、换行、连续空格）后查找，再映射回原索引。用于跨换行抄写、PDF 提取留下的断行；
4. 都不命中 → `not_found`，该条证据作废，所属候选被拒绝。

**绝不模糊匹配。** 不做编辑距离、不做同义词替换、不做"大概意思对"的近似。找不到就是找不到，宁缺勿错。

## 3. 偏移修正

模型自己数 `offset` 极易出错。脚本的行为：

- 若 `offset` 与重定位结果不一致但引文能找到 → 采用重定位结果，并记 `offset_adjusted: true`；
- validate 阶段会给出 `warning`（不是 error），因为引文本身是对的，只是偏移声明错了；
- 复核时看 `relocate_mode` 就能知道是精确命中还是归一化命中。

## 4. 证据强度

| 值 | 判定 | 触发条件 |
|---|---|---|
| `direct` | 原文直接陈述 | 作者自述 + 无模态词 |
| `indirect` | 转述/间接支撑 | `asserted_by: others`，或依赖其他结论 |
| `weak` | 模态/不确定 | 证据句含 `may`/`might`/`suggest`/`可能`/`推测` 等 |

含模态词时强度**强制降为 `weak`**，并在边的 `modality_markers` 里记录命中的词。这不是可选标注——模态句不能当确定结论用。

## 5. 否定

`NEGATION_MISMATCH`：证据句含否定词（`not`/`no`/`never`/`cannot`/`未`/`不`/`无法`…）却支撑了肯定型关系（`OUTPERFORMS`/`SUPPORTS`/`USES`/`EVALUATES_ON`）。

典型错法：

> 原文："We did not evaluate MPNN on the HELIX cohort."
> 错误抽取：`MPNN --EVALUATES_ON--> HELIX cohort`

正确处置：

- 可以保留 `HELIX cohort` 这个**实体**（它确实被提及）；
- **不能**建立 `EVALUATES_ON` 边；
- 若这个"未做"本身有科研价值，用 `Finding` 记录（如"HELIX 队列未参与评估"），并标 `provenance_kind: stated`。

## 6. 作者自述 vs 他人转述

`asserted_by`：

- `authors`：本文自己做的实验/得出的结论；
- `others`：综述转述、"XX 等报道"、"it has been shown that"。

区分方法：看主语。第一人称（we/our）或被动但指本文工作 → `authors`；出现引文编号或他人姓名 + 动词 → `others`。转述内容不得作为本文的直接实验证据。

## 7. 数值与单位

- 数值**原样转录**：`0.92` 就写 `0.92`，不写 `92%`；
- 单位**沿用原文**：原文 `micrographs` 就写 `micrographs`，不换成"张"；
- 不做单位换算、不做跨篇数值合并、不做统计推断；
- 校验：`numeric_grounded()` 要求数值字符串（或等值浮点）在该段真实出现；`1,000` 与 `1000` 视为等价，但 `0.18` 与 `18%` 不等价。

## 8. 位置语义的诚实性

本包**没有 PDF 页码**。禁止：

- 把自建页面的"第 1 页"称作原 PDF 页码；
- 用"图 3"指代一个自己编号的图；
- 用行号冒充段落 ID。

只能写：`source_id` + JATS `paragraph_id` + `section` 标题 + 字符区间。若某段原本没有 `@id`，脚本生成的 `gen-` ID 会带 `paragraph_id_origin: "generated"`，报告中必须说明这一点。

## 9. 复核路径

给定任意一条边，复核者应能：

1. 在 `graph.json` 找到该边 → `evidence[0].source_id/paragraph_id/quote`；
2. 在 `paragraphs.json` 找到对应段落 → 用 `char_range` 定位到原句；
3. 判断该句是否真的支撑这条关系与这个方向；
4. 若不支撑，在 `build_report.json` 或 `uncertainty` 中留下记录。

这条路径是题面"查得到、回得去"的直接落实。
