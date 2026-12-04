# 异常与降级处置

原则：**先如实记录，再决定继续还是停下。** 不允许静默跳过，不允许用推测填补缺失。

## 1. 输入层

| 情况 | 代码 | 处置 | status |
|---|---|---|---|
| `case.json` 缺失 | `CASE_JSON_MISSING` | 按纯材料目录处理，`case_id` 用目录名 | `partial` |
| `corpus-manifest.json` 缺失 | `MANIFEST_MISSING` | 继续，但跨篇对齐降级为"仅显式别名可合并" | `partial` |
| 某篇 material 文件缺失 | `MATERIAL_MISSING` | 只用可用的一篇，不推断缺失篇内容 | `partial` |
| material 内无 JATS XML | `MATERIAL_NO_JATS` | 跳过该篇，记录文件名 | `partial` |
| JATS 解析失败 | `JATS_XML_PARSE_ERROR` | 跳过该篇并给出异常信息 | `partial` |
| 某篇无 DOI | `DOI_MISSING` | 允许继续，但禁止据此做跨篇合并 | `partial` |
| 根 DOI 与第一篇不一致 | `ROOT_METADATA_MISMATCH` | 保留警告，**禁止把根字段套到第二篇** | `partial` |
| 段落无 `@id` | `PARAGRAPH_ID_GENERATED` | 生成 `gen-序号-哈希`，标 `paragraph_id_origin=generated` | 不变 |

## 2. 抽取层（build 拒绝，不中断）

单条候选不合格 → 记入 `build_report.json: rejected`，其余照常入图。**不因一条错就整份失败。**

| 代码 | 原因 | 修复方式 |
|---|---|---|
| `SURFACE_NOT_GROUNDED` | canonical/别名不在所引原句 | 检查是否抄错了实体名，或引错了段 |
| `QUOTE_NOT_IN_SOURCE` | 引文找不到 | 回到原文重抄，注意全角/半角与断行 |
| `SOURCE_NOT_FOUND` | 段不存在 | 核对 `paragraph_id` |
| `NO_EVIDENCE` | 无证据 | 补证据，或删掉这条候选 |
| `EDGE_SURFACE_NOT_GROUNDED` | 证据句与关系无关 | 换一句真正提到主体/客体的原文 |
| `REVERSED_DIRECTION` | 方向写反 | 调换 subject/object |
| `NEGATION_MISMATCH` | 否定句支撑肯定关系 | 删边，或改写成 `Finding` 记录"未做" |
| `CROSS_PAPER_NOT_ALLOWED` | 跨篇合成 | 拆成两条各篇边 |
| `FORBIDDEN_MERGE_BASIS` | 违规合并 | 改为 `non_merge` |
| `TYPE_MISMATCH` | 跨类型合并 | 统一类型，或写 `non_merge` |
| `AMBIGUOUS_REFERENCE` | 同名多类型 | 引用写成 `Type:label` |
| `ATTR_VALUE_NOT_IN_SOURCE` | 数值不在原文 | 原样转录，或删掉属性 |
| `DUPLICATE_EDGE` | 重复边 | 无需处理（已自动去重） |
| `BAD_TYPE` / `BAD_RELATION_TYPE` | 类型不在受控词表 | 改成词表内的类型，或说明为何需要扩表 |
| `EMPTY_CANONICAL` | 实体缺 canonical | 补规范名 |
| `REF_NOT_FOUND` | 引用解析不到节点（输出为 `SUBJECT_REF_NOT_FOUND` / `OBJECT_REF_NOT_FOUND`） | 核对 canonical 拼写与类型前缀 |
| `SELF_LOOP` | 边两端同一节点 | 改写成 `PART_OF` 或删除 |
| `ATTR_SOURCE_NOT_FOUND` | 数值属性段落不存在 | 核对 `paragraph_id` |
| `UNKNOWN_MERGE_BASIS` | 合并依据不在允许表 | 改用 5 种允许依据之一，或降级为 `non_merge` |

## 3. 查询层

| 情况 | 处置 |
|---|---|
| 图中无该类型实体 | `results: []`，`undetermined` 写"图中不存在 X 类型实体" |
| 查询无结果 | 同上，不留空对象 |
| 跨篇节点不存在 | Q3 的 `undetermined` 写"未产生任何合并"，并说明可能是"无共享实体"或"别名未声明" |
| 只有单一来源 | Q4 明确写"仅出现在 Sx，不构成跨篇证据" |

## 4. 预算层

| 情况 | 处置 |
|---|---|
| 请求数接近上限 | 停止扩抽，把已有 claims 落盘，跑完整流水线，status=`partial` |
| 时间接近上限 | 同上；`result.json` 先写出，再考虑补充 |
| 单次回复 token 不足 | 按 `source_id` 分块抽取，每块独立写 claims 片段，最后合并 |

**先落盘原则**：任何时候都应存在一个合法的 `result.json`。哪怕节点只有 3 个，也比"还在处理中"更有价值。

## 5. 不得做的事

- 不得用领域标签推断正文内容（"这是化学论文，所以一定有某某材料"）；
- 不得把生成式补全的句子当作原文引用；
- 不得在找不到证据时降低校验标准；
- 不得把 `tests-local/` 的合成结果描述成官方固定案例的表现；
- 不得声明任何平台分数。
