# 翻译单元模型与契约映射

## 一、第一原则：contract 优先

`/input/case.json` 的 `output_contract` 是唯一权威。本文件的 `units` 只是**本地中间表示**，不假设官方声明了它。

映射优先级：

1. contract 声明的字段 → 照办，一个都不能少；
2. contract 有容器（`units` / `paragraphs` / `segments` / `items`）→ 把单元映射进去，字段名按 contract 改；
3. 只有自由字段（`translation` / `text`）→ 全文写进去，`units.json` 作为 artifact 输出并登记；
4. strict 且无容器 → 只填声明字段，units 走 artifact，在 `status_reason` 说明位置。

禁止为了放 units 而新增 contract 未声明的顶层字段。

## 二、单元字段

```json
{
  "unit_id": "U-0007",
  "page_start": 3,
  "page_end": 4,
  "block": "p3-b4",
  "source_spans": [{"page": 3, "block": "p3-b4"}, {"page": 4, "block": "p4-b1"}],
  "source_text": "原文逐字",
  "target_text": "译文",
  "terms": [{"src": "diffusion model", "tgt": "扩散模型"}],
  "numbers": ["0.75", "45%"],
  "citations": ["[19]"],
  "equations": ["Eq. (7)"],
  "float_refs": ["Table 2"],
  "abbrevs": ["CIA"],
  "confidence": "high",
  "issues": [],
  "review_status": "pending",
  "skip_reason": null
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `unit_id` | 是 | `U-0001` 起，按阅读顺序 |
| `page_start` / `page_end` | 是 | 起止页；跨页续段时两者不同 |
| `source_spans` | 是 | 组成该单元的所有原文区块，跨页时会有多条 |
| `block` | 是 | 起始区块，便于快速定位 |
| `source_text` | 是 | 原文逐字，不改写 |
| `target_text` | 条件 | 译文；未译时必须给 `skip_reason` |
| `terms` | 否 | 本段命中的术语与译名 |
| `numbers` / `citations` / `equations` / `float_refs` / `abbrevs` | 否 | 脚本自动抽，供校验 |
| `unit_type` | 是 | `body` / `title` / `heading` / `caption` / `formula` / `footnote` / `front_matter` / `reference` |
| `confidence` | 是 | `high` / `medium` / `low` |
| `issues` | 否 | 机器可读标记，见下表 |
| `review_status` | 是 | `pending` / `checked` / `flagged` / `uncertain` / `error` |

## 三、为什么以段落为单元

以页为单元会切断跨页段落；以句子为单元会丢掉上下文里的指代。段落是「能独立翻译且能回到原文」的最小单位。

跨页段落：段末没有句号、下页首行小写、且下页首行不像标题 → 合并为一个单元，`page_start` 与 `page_end` 不同，`source_spans` 记两条。

**保守原则**：拿不准就不合并。合并错误的代价（一句话被拼到另一段）远大于分开的代价（多一个单元，人工能看出来）。合并过的单元一定带 `merged-across-pages` 标记。

**布局不可判定时**：单元带 `layout_ambiguous`，文档级 `geometry_backend: plain-text`，此时不得声称"已按栏排序"。

## 四、最小合法示例（示例，非正式案例答案）

```json
{
  "units_total": 2,
  "units": [
    {"unit_id": "U-0001", "page_start": 1, "page_end": 1, "block": "p1-b1",
     "source_text": "The model does not require extra annotations.",
     "target_text": "该模型不需要额外标注。",
     "terms": [], "numbers": [], "citations": [], "equations": [],
     "confidence": "high", "issues": [], "review_status": "pending"},
    {"unit_id": "U-0002", "page_start": 1, "page_end": 1, "block": "p1-b2",
     "source_text": "[Reference list]",
     "target_text": "",
     "skip_reason": "reference list is not translated",
     "confidence": "high", "issues": [], "review_status": "pending"}
  ]
}
```

## 五、常见错误

| 错误 | 后果 | 正确做法 |
|---|---|---|
| 把两页的段落各译一半 | 漏译/重复 | 合并成一个单元再译 |
| 数字换算成中文数字 | 机检报"数字丢失" | 原样保留阿拉伯数字 |
| 术语表写在提示里、没落成 json | 无法机检，评审不可核 | 落成 `glossary.json` 并逐段校验 |
| 未译段直接删掉 | 覆盖率虚高 | 保留单元 + `skip_reason` |
| 把 `may` 译成"一定" | 结论被加强 | 译"可能"并保留限定 |


---

## 六、质量标记

| 标记 | 触发条件 | 处置 |
|---|---|---|
| `oversized_unit` | 文本 > 2000 字符 | 拆段或人工确认；不得当干净样例 |
| `sentence_fragment` | body 单元 < 120 字符且不以句末标点结尾、也不是列表项 | 回页面核对是否被误切 |
| `source_gap` | 出现「句号 + 小写词」（`datasets. few-shot`）这类缺句首的痕迹 | **必须回 bbox / 页面复核**，不得直接翻译残缺句 |
| `suspected_non_body` | `unit_type != body` | 可译但单独归类，不计入正文覆盖率 |
| `layout_ambiguous` | 无几何后端或栏数无法判定 | 不得声称已按栏排序 |
| `merged-across-pages` | 跨页续段合并 | 保留两个 `source_spans` 与 `merge_reason` |

**validator 行为**：带前四类标记的单元，validator 至少给 warning；它们不能作为"正向质量样例"。

## 七、批次格式

```json
{
  "batch_id": "b01",
  "glossary": [{"src": "object detection", "tgt": "目标检测", "locked": true}],
  "context_before": "上一单元尾段（可选）",
  "units": [
    {"unit_id": "U-0012", "source_text": "...", "target_text": ""}
  ]
}
```

回填时 `units` 的条数与 `unit_id` 必须与输入一致；`apply` 会拒绝缺项、多项、重复 id。

## 八、按 contract schema 投影字段

`finalize_result.py` 不会假定容器条目能接受固定五字段。它读 `units.items` 的 schema：

| item schema | 行为 |
|---|---|
| 无 `items` | 输出默认字段集（`unit_id`/`page_start`/`page_end`/`source_text`/`target_text`/`unit_type`/`issues`/`review_status`） |
| `properties` + `additionalProperties: false` | **只输出声明的字段**，多一个都不写 |
| `required` 里有拿不到的字段 | **exit 1**，不填空、不猜 |
| `additionalProperties: {...}` | 额外字段逐值校验，通不过就丢 |

字段名不一致时按别名表匹配，别名表是封闭的：

| contract 可能写成 | 本地字段 |
|---|---|
| `unit_id` / `id` / `uid` / `unit` | `unit_id` |
| `source_text` / `source` / `original` / `src` | `source_text` |
| `target_text` / `translation` / `target` / `translated_text` / `tgt` | `target_text` |
| `page_start` / `page` | `page_start` |
| `page_end` / `end_page` | `page_end` |
| `issues` / `warnings` / `flags` | `issues` |
| `review_status` / `review` | `review_status` |
| `source_spans` / `spans` / `provenance` | `source_spans` |

别名表之外的名字必须显式给 `--mapping`，不允许模糊猜测：

```json
{"fields": {"unit_id": "uid", "target_text": "zh_text"}}
```

## 九、翻译范围清单

```json
{
  "scope_id": "abstract-related-work",
  "mode": "range",
  "from": "U-0008",
  "to": "U-0034",
  "required_types": ["body", "caption"],
  "selection_basis": "task asked for the abstract and the introduction"
}
```

| mode | 派生 | 备注 |
|---|---|---|
| `pages` | `page_start..page_end` 内、且完全落在范围内的单元 | 跨页单元会被排除 |
| `range` | 阅读顺序上 `from`→`to` 的连续切片 | 不能跳选 |
| `sections` | 命名标题到下一个标题 | 标题须被识别为 `heading` |
| `units` | 显式 `unit_ids` | 报告标 `agent-listed` |

| 规则 | 说明 |
|---|---|
| 派生是权威 | `unit_ids` 只是“主张”，与派生不一致即拒绝并列出差异 |
| 未知 / 重复 / 空 id | 拒绝 |
| 页范围与单元矛盾 | 拒绝 |
| 范围小于全文却无 `selection_basis` | **拒绝**——这是说明义务，不是授权 |
| 任务要求整篇 | 不传 `--scope`，全部单元在范围内 |

报告写 `scope_origin`，评审可以区分“派生”与“手写”。

产物里 `translation-units.json` 保留全部单元并逐个标 `in_scope`，`validation-report.json` 同时给 `target_coverage` 与 `document_progress`。**范围成功不等于全文完成**。

## 十、schema 关键字

| 关键字 | 支持 | 失败时的行为 |
|---|---|---|
| `type` / `enum` / `const` | 是 | 拒绝并给路径 |
| `properties` / `required` / `additionalProperties` | 是 | 缺必填、多余字段都拒绝 |
| `items` | 是（单 schema 形式） | 逐项校验 |
| `maxLength` / `minLength` | 是 | 拒绝并给长度与上限 |
| `pattern` | 是（`re.search`） | 不匹配拒绝；非法正则记为不可核验 |
| `minimum` / `maximum` / `exclusive*` | 是 | 拒绝并给边界 |
| `oneOf` / `anyOf` / `allOf` | 是（结构化） | 分支数不符即拒绝 |
| `$ref` / `$defs` | 仅本地 `#/...` | 外部引用记为不可核验 |
| 其它（`format`、`multipleOf`、`uniqueItems`…） | 否 | **字段视为不可核验**：不写入、给 `$` 路径，不静默通过 |

## 十一、状态映射

内部状态由证据决定，写入 contract 时按语义匹配，不取 enum 第一项：

| 内部 | 允许写入 |
|---|---|
| `success` | `success` / `ok` / `completed` / `complete` / `done` / `passed` |
| `partial` | `partial` / `incomplete` / `needs_review`（enum 无 partial 类时允许降级到失败类） |
| `failed` | `failed` / `error` / `unable` / `blocked` |

找不到安全映射时 `finalize` exit 1，不写 `result.json`；已有的上一轮产物不受影响。
