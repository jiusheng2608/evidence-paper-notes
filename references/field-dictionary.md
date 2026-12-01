# 字段字典

用途：让另一个 Agent 或另一位评审在不看代码的情况下，知道每个字段是什么意思、取值范围、以及能否机器判定。

## 一、顶层字段

| 字段 | 类型 | 含义 | 机器可判定 |
|---|---|---|---|
| `case_id` | string | 原样回写 `case.json` 的值，不得改写 | 是 |
| `status` | enum | 运行状态，见第四节；官方 contract 声明了 `status` 时以官方 type/enum/const 为准 | 部分（依赖证据状态） |
| `status_reason` | string | 非 success 时说明原因与人工接管位置 | 否 |
| `input` | object | 输入体检结果 | 是 |
| `paper` | object | 书目信息与章节结构 | 部分 |
| `research_card` | object | 卡片主体，按组组织 | 部分 |
| `evidence` | array | 证据锚点集合 | 是 |
| `uncertainties` | array | 未解决项 | 否 |
| `artifacts` | array | 实际产出的文件登记 | 是 |
| `change_record` | array | 本轮变更与降级记录 | 否 |
| `contract_conflicts` | array | 官方 contract 与本 Skill 语义冲突处 | 否 |

## 二、input

| 字段 | 类型 | 说明 |
|---|---|---|
| `files` | string[] | 实际读取的文件名（含补充材料），与磁盘一致 |
| `language` | string | ISO 639-1；多语写主语言 |
| `page_count` | int | PDF 物理页数 |
| `extraction_method` | string[] | 如 `["pdftotext -layout"]`、`["pymupdf", "tesseract 5.3"]` |
| `extraction_issues` | string[] | 具体缺陷，含页码。写"双栏错序 p.3-4"，不写"提取有问题" |
| `coverage` | string | 实际精读范围，如 `"Sec.1-5 全文，附录未读"` |

## 三、paper.sections 与 claim 字段

`sections[].purpose` 只能来自论文的过渡句或小标题语义，不得臆造。

| claim 字段 | 必填 | 说明 |
|---|---|---|
| `claim_id` | 是 | 全局唯一，格式 `C-<组>-<两位序号>` |
| `claim` | 是 | 单一可判真假的陈述 |
| `claim_type` | 是 | 见下表 |
| `certainty` | 是 | `explicit` / `derived` / `inferred` / `not_reported` / `uncertain` |
| `evidence_ids` | 条件 | 除 `not_reported` 外非空 |
| `conflict` | 否 | `true` 时必须 ≥2 条 evidence 且 `certainty=uncertain` |
| `conditions` | 否 | 适用条件；结论有前提时必须填 |
| `quantities` | 否 | 结构化数值，见第五节 |
| `search_record` | 条件 | `not_reported` 必填 |
| `derivation` | 条件 | `derived` 必填 |
| `rationale` | 条件 | `inferred` 必填 |
| `reason` | 条件 | `uncertain` 必填 |

`claim_type` 取值：`research_question`、`scope`、`data`、`method`、`measured_result`、`author_claim`、`conclusion`、`contribution`、`limitation`、`reproducibility`、`knowledge_item`、`metadata`、`other`。

区分要点：
- `measured_result` = 论文自己测出来的数；`author_claim` = 作者对结果的说法（可能带解释）；`conclusion` = 上升到一般性的判断。三者不得混写。

## 四、status 判定表

| 条件 | 结论 |
|---|---|
| 关键字段齐全 + **被实质论断引用的**证据全部 `verified` + 无 `uncertain` 论断 + 无未解 `conflict` | `success` |
| 被引用的证据里有 `unverified`/`uncertain` | `partial` |
| 有未解 `conflict` | `partial` |
| 覆盖不全（章节/附录未读） | `partial`，未读章节写进 `uncertainties`；**不得写成 `not_reported`** |
| 提取降级（扫描、错序、图不可读）且影响结论 | `partial` |
| 论文完全无法读取 | `failed` |
| 要求编造内容或伪造数据 | `refused` |

判定顺序：先看能否读（否则 failed/refused），再看证据状态（否则 partial），最后才可能 success。

**本表只在 contract 未声明 `status`，或官方值恰好落在上述四态内时适用。** 若 contract 用自定义枚举（如 `["ok","partial"]`），官方枚举优先，本表不适用——校验器会输出 `status_rules=skipped(contract-specific value)`，此时不要把本地四态硬塞进官方字段。

## 五、quantities 对象

```json
{"name": "F1", "value": 79.6, "unit": "%", "denominator": "test set (n=11,840)",
 "uncertainty": "not_reported", "baseline": "full model 84.2", "direction": "lower_is_worse"}
```

| 字段 | 说明 |
|---|---|
| `name` | 指标原名（保留原文缩写） |
| `value` | 数值，number 或字符串（区间写 `"76.3–78.4"`） |
| `unit` | `%`、`pp`（百分点）、`ms`、`×` 等；百分点与百分比必须区分 |
| `denominator` | 分母/样本/数据划分；未知填 `null` 并在 `uncertainties` 记一笔 |
| `uncertainty` | 标准差/CI/范围；未报告写 `"not_reported"`（这是有效信息，不是缺失） |
| `baseline` | 比较对象及其值 |
| `direction` | `higher_is_better` / `lower_is_better` |

## 六、机检与人工的边界

**可机器判定**：字段是否存在、类型是否正确、`evidence_ids` 是否指向已存在证据、`certainty` 是否在枚举内、`not_reported` 是否带搜索记录、`success` 是否含未验证证据、文件是否真实存在、锚点页码是否超出 `input.page_count`（超界只报警告，不否决结果）。

**必须人工确认**：锚点是否真的**蕴含**该论断（而非只是同主题）、数值在原文是否被正确读出、章节切分是否符合论文原意、`inferred` 的推理是否成立、冲突是否需要外部材料裁决。

`scripts/validate_result.py` 只覆盖前者。**校验通过不等于内容正确**——它只排除结构性错误。
