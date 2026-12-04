# claims.json 字段规格

模型抽取阶段的唯一产出。脚本按本规格逐条证伪，不合格即拒绝并记录原因。

## 顶层

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `entities` | array | 是 | 实体候选 |
| `relations` | array | 否 | 关系候选 |
| `merges` | array | 否 | 合并记录（同篇跨段或跨篇） |
| `non_merges` | array | 否 | 明确不得合并的记录 |
| `_note` | string | 否 | 任意备注，不参与计算 |

## entity

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `type` | string | 是 | 必须在受控词表内（见 `entity-relation-vocab.md`） |
| `canonical` | string | 是 | 规范名，**即身份键**；同类型同 canonical 会被视为同一实体 |
| `aliases` | string[] | 否 | 别名/缩写/全称；仅在原文有依据时填写 |
| `mentions` | array | 是 | 至少 1 条，见下 |
| `attributes` | array | 否 | 数值属性，见下 |
| `confidence` | number | 否 | 0–1，默认 0.9；仅表示抽取把握，不表示真值概率 |
| `notes` | string | 否 | 供人工复核的说明 |

### mention

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `source_id` | string | 是 | 必须存在于 `corpus-manifest.json` |
| `paragraph_id` | string | 是 | 必须是该篇实际段落 ID（JATS `@id`） |
| `quote` | string | 是 | **逐字**原文片段；空白会被归一化后比对，但字词不得改写 |
| `offset` | number | 否 | 声明偏移；错位时脚本自动修正并记 `offset_adjusted` |

校验规则：`quote` 必须能在该段中定位，且 `canonical` 或某个 `alias` 必须出现在该 `quote` 里（`SURFACE_NOT_GROUNDED` 检查）。这条规则防止"实体名对不上原文"。

### attribute

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `name` | string | 是 | 属性名，建议英文小写下划线 |
| `value` | number/string | 是 | **必须原样出现在所引段落中**；不做换算 |
| `unit` | string | 是 | 原文单位；无单位写空串，不臆造 |
| `source_id` / `paragraph_id` | string | 是 | 数值出处 |

## relation

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `type` | string | 是 | 必须在关系词表内 |
| `subject` | string | 是 | `Type:label` 或唯一字面；同名多类型必须带前缀 |
| `object` | string | 是 | 同上 |
| `evidence` | array | 是 | 至少 1 条 mention 结构 |
| `conditions` | string | 否 | 适用条件（数据集、剂量、时间窗、人群）；`OUTPERFORMS`/`COMPARES_WITH` 建议必填 |
| `asserted_by` | string | 否 | `authors`（本文实验）或 `others`（转述他人）；默认 `authors` |
| `provenance_kind` | string | 否 | `stated`（默认）或 `inferred` |
| `evidence_strength` | string | 否 | `direct` / `indirect` / `weak`；含模态词时强制 `weak` |

## merge

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `kept` | string | 是 | 保留节点的引用 |
| `absorbed` | string[] | 是 | 被并入节点的引用；类型必须与 `kept` 相同 |
| `basis` | string | 是 | 见下表，只接受允许值 |
| `evidence` | array | 是 | 必须能定位到"声明两者同一"的原句 |

允许的 `basis`：

| 值 | 含义 |
|---|---|
| `explicit_alias` | 原文显式声明 A 即 B |
| `abbrev_expansion` | 缩写与全称在同篇内被显式给出 |
| `shared_external_id` | 共享同一 DOI/登记号/本体 ID |
| `author_declared` | 作者在方法或脚注中声明为同一对象 |
| `ontology_match` | 映射到同一受控词表条目且原文无冲突 |

禁止的 `basis`（会被拒绝）：

| 值 | 为什么禁止 |
|---|---|
| `generic_term` | 通用方法/材料词面相同不代表同一实例 |
| `cooccurrence` | 同段共现不是同一性证据 |
| `same_surface` | 字面同名但未论证同一指称 |

## non_merge

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `a` / `b` | string | 是 | 两个实体的引用 |
| `reason` | string | 是 | 建议值见 `alignment-rules.md` |
| `note` | string | 否 | 人读解释，会进入 `queries.json` 与 `result.json` |
| `evidence` | array | 是 | 支撑"两者不同"的原句 |

`non_merge` 不是失败记录，而是**结论**：它证明系统没有把不同对象错误合并。跨篇案例中应至少有 1 条。

## 完整示例

见 `SKILL.md` 第 ② 步，以及 `tests-local/claims/claims_synth.json`（含 10 条负向候选）。
