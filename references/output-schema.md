# 输出契约与结果骨架

## 一、第一原则：contract 优先

`/input/case.json` 里的 `output_contract` 是**唯一权威**。本文件的所有字段都是兜底默认值。

优先级：

1. `output_contract` 明确声明的字段名、层级、类型、枚举 → 必须照办，一个都不能少；
2. contract 未覆盖、但本文件有定义的规范字段 → 可以作为补充加入；
3. 两者冲突（同名不同义）→ **按 contract 的语义填**，把差异记进 `uncertainties`，不要为了"符合本文档"而改变官方字段含义。

禁止行为：用本文档的固定 schema 覆盖官方 contract；删除 contract 字段；把 contract 字段降级成自由文本。

## 二、读 contract 的算法

```
1. case_id = case.get("case_id") or case.get("id")
2. contract = case["output_contract"]
3. 判定 contract 形态：
   a. {"fields": [{"name": ..., "type": ..., "required": ...}, ...]}   -> declarative
   b. {"type":"object","properties":{...},"required":[...]}            -> schema
      也接受 {"schema": {...}} / {"output_schema": {...}} 包一层
   c. 其它 -> unknown（必须报警告，不得声称契约已校验）
4. 逐字段记下：name、type（含 nullable 列表）、required、enum、const、items、
   additionalProperties
5. 按 additionalProperties 三档策略决定本地字段是否注入（见二之一）
6. contract 声明的 enum/const -> 用 contract 的值，不要用本文档的
```

`scripts/contract_schema.py` 实现了上述解析，`init_result.py` 与 `validate_result.py` 共用它。支持的 schema 关键字只有：

`type`（含 nullable 列表）、`properties`、`required`、`enum`、`const`、`items`、`additionalProperties`、`$ref`（本地 `#/definitions/...` 与 `#/$defs/...`）、`definitions`/`$defs`

其它关键字（`pattern`、`anyOf`、`oneOf`、`allOf`、`format`、`minItems`、外部 `$ref` 等）**不做校验**，只报告为 unsupported——遇到它们时校验结果是 `contract=partial`，不能当成通过。

## 二之一、额外字段策略与 strict contract

`additionalProperties` 决定本地规范字段能不能出现在根 JSON 里，分三档：

| `additionalProperties` | 策略 | 注入行为 |
|---|---|---|
| 未声明 或 `true` | `allow` | 注入全部规范区块 |
| `false` | `forbid` | 一个都不注入 |
| `{"type":"string"}` 等 schema | `schema` | 只注入**实际通过该 schema** 的字段（保守：schema 含未支持关键字时一律视为不通过） |

`schema` 策略下的两条规则：

1. **标量字段逐个判断**：`status`、`output_contract` 单独检查，通过才注入；
2. **规范区块整组判断**：`research_card`、`evidence`、`uncertainties`、`change_record`、`artifacts`、`input`、`paper` 要么全部通过一起注入，要么全部跳过。半套注入会让论断指向不存在的证据 ID，比不注入更糟。

实际效果：

| contract | 根 JSON 里会出现 |
|---|---|
| `{"type":"string"}` | 声明字段 + `case_id` + `status`（字符串通过）；无对象/数组 |
| `{"type":"object"}` | 声明字段 + `case_id`；`status` 是字符串不通过，也不注入 |
| `{"type":["object","array","null"]}` | 声明字段 + `case_id` + 全部规范区块（整组通过）；`status` 仍不通过 |

`forbid` 与 `schema` 两种策略下，证据卡片应写成 `/app/output/paper_note.md` 与 `evidence_index.md`，或在 contract 声明的字段里按官方语义映射。

`case_id` 是唯一例外：平台 Runtime contract 要求它必须存在，即使 schema 未声明也要写入。脚本会说明原因（`additionalProperties is false` / 符合 schema / 不符合 schema），校验器按 warning 处理而不是报错。

## 二之二、contract 声明了 status 时

官方 `status` 的 type/enum/const **优先于**本地四态（`success/partial/failed/refused`）。

- 官方枚举含 `partial` 且未指定 `--status` → 初始值取 `partial`；
- 官方枚举不含 `partial` → 取枚举第一个值并警告；
- `--status` 不在官方枚举内 → 直接报错退出 2，不生成文件；
- 官方值为自定义值（如 `ok`）时，本地 success/partial 一致性规则不适用，校验器输出 `status_rules=skipped(contract-specific value)`。

contract 未声明 `status` 时，才按本地四态处理。

## 三、规范区块（contract 未声明时使用）

仅当 contract 未声明该字段**且**额外字段策略为 `allow`（或整组通过 `schema`）时才加入。

```json
{
  "case_id": "原样回写",
  "status": "success | partial | failed | refused",
  "status_reason": "非 success 时必填",

  "input": {
    "files": [], "language": null, "page_count": null,
    "extraction_method": [], "extraction_issues": [], "coverage": null
  },

  "paper": {
    "title": null, "authors": [], "year": null, "doi": null,
    "venue": null, "sections": [{"id": "3.2", "title": "Ablation Study", "page": 6, "purpose": "..."}]
  },

  "research_card": {
    "research_questions": [], "scope_and_assumptions": [], "data_and_samples": [],
    "methods": [], "findings": [], "contributions": [], "limitations": [],
    "reproducibility": [], "knowledge_items": []
  },

  "evidence": [],
  "uncertainties": [],
  "artifacts": [],
  "change_record": [],
  "contract_conflicts": []
}
```

`paper.sections` 用论文自身的编号与标题，`purpose` 写该节在论证中的职能（来自过渡句），这是"对得上"评分的直接依据。

## 四、笔记条目（claim）对象

```json
{
  "claim_id": "C-FD-01",
  "claim": "可被单条锚点支持的最小陈述",
  "claim_type": "measured_result",
  "certainty": "explicit",
  "evidence_ids": ["E-0007"],
  "conflict": false,
  "conditions": "适用条件（数据集/人群/设置），无则 null",
  "quantities": [{"name": "F1", "value": 79.6, "unit": "%", "denominator": "test set", "uncertainty": "not_reported"}],
  "note": "可选：为什么这样归组"
}
```

- `claim_id` 前缀按组：`C-RQ` / `C-SC` / `C-DS` / `C-MT` / `C-FD` / `C-CT` / `C-LM` / `C-RP` / `C-KI`，组内两位序号。全文件唯一。
- `not_reported` 条目：`evidence_ids` 可为空，但必须有 `search_record`。
- `derived` 必须有 `derivation`；`inferred` 必须有 `rationale`；`uncertain` 必须有 `reason`。
- `quantities` 用于让"数值可核验"变成结构化字段，而不只是句子里的数字。一个数值一个对象。

## 五、证据对象

字段定义见 [evidence-rules.md](evidence-rules.md)。要求：`evidence_id` 全局唯一、按论文出现顺序递增；`source_file` 必须是实际输入文件名；`page` 必填。

## 六、artifacts 登记

```json
"artifacts": [
  {"path": "paper_note.md", "kind": "note", "description": "按论文章节组织的笔记，行内标注证据 ID"},
  {"path": "evidence_index.md", "kind": "index", "description": "证据—论断对照表"}
]
```

- `path` 相对 `/app/output`，不得是绝对路径、不得含 `..`；
- 只登记**真实写出**的文件。登记了但文件不存在，等同于伪造运行日志。
- 若 contract 另有 artifact 字段名（如 `outputs`、`files`），用 contract 的名字。

## 七、uncertainties 与 change_record

`uncertainties` 每条写：`{"item": 受影响字段或 claim_id, "issue": 问题, "evidence_ids": [...], "next_check": 人工下一步}`。

`change_record` 记录本轮做了什么、改了什么、为什么：

```json
{"action": "downgrade", "target": "C-FD-03", "from": "explicit", "to": "uncertain",
 "reason": "复核发现正文数值与 Table 3 不符，锚点无法同时支持", "at": "step5"}
```

非 `success` 时 `change_record` 不得为空——它是"结果可核验性"的证据。

## 八、paper_note.md 与 evidence_index.md

`paper_note.md`：

```markdown
# <论文标题>

## 1 Introduction
**目的**：…… [E-0001]
**方法/推理**：…… [E-0002]
**结果/结论**：…… [E-0003]
**与下一节的关系**：……

## 3.2 Ablation Study
……
```

章节层级与编号必须与 `paper.sections` 一致；不得出现无锚点的实质论断。

`evidence_index.md`：一张表，列为 `evidence_id | claim_ids | file | page | section | locator | support | verification`。这张表是评审复核锚点的主要入口，`claim_ids` 要能反向查出该证据被哪些论断使用。

## 九、最小合法示例（示例，非正式案例答案）

```json
{
  "case_id": "case-demo-001",
  "status": "partial",
  "status_reason": "附录未提取，Fig. 4 不可读，相关 2 条论断标 uncertain",
  "input": {"files": ["paper.pdf"], "language": "en", "page_count": 12,
            "extraction_method": ["pdftotext -layout"], "extraction_issues": ["Fig. 4 图区无文本"]},
  "paper": {"title": "Demo", "sections": [{"id": "4.2", "title": "Results", "page": 7, "purpose": "报告主实验结果"}]},
  "research_card": {"findings": [
    {"claim_id": "C-FD-01", "claim": "方法 A 在测试集上 F1 为 79.6，低于完整模型 84.2",
     "claim_type": "measured_result", "certainty": "explicit",
     "evidence_ids": ["E-0007"], "conflict": false}
  ]},
  "evidence": [{"evidence_id": "E-0007", "source_file": "paper.pdf", "page": 7,
                "printed_page": "6", "section": "4.2 Results", "locator_type": "table",
                "locator": "Table 3, row 'w/o pretraining', col 'F1'",
                "excerpt": "w/o pretraining 79.6 | full 84.2",
                "support": "支持 C-FD-01 的两个数值", "verification": "verified"}],
  "uncertainties": [{"item": "Fig. 4", "issue": "图像不可读", "evidence_ids": [], "next_check": "人工查看原图"}],
  "artifacts": [{"path": "paper_note.md", "kind": "note", "description": "章节笔记"}],
  "change_record": [{"action": "create", "target": "result.json", "reason": "先交付 partial", "at": "step6"}],
  "contract_conflicts": []
}
```
