# output_contract 映射与 result.json

## 1. 为什么需要映射层

运行时 `/input/case.json` 里的 `output_contract` 字段名事先不可知，且不同案例可能不同。
硬编码 `citations` / `issues` 会导致"结果算对了但没落到契约字段上"，直接丢分。

`ck_contract.build_result` 做三件事：

1. 逐键匹配（先按键名正则，再按 `description` 文本）；
2. 类型与枚举适配（如 `status` 契约要求 `success/partial/failed`，内部是 `ok/partial/failed`）；
3. 未命中键显式 `null` + 记录到 `_contract_map.unmapped`。

## 2. 同义词表（节选）

| 契约键模式 | 内部字段 |
|---|---|
| `case_id` / `task_id` / `sample_id` | `case_id` |
| `citation*` / `intext` / `正文引用` | `citations` |
| `reference*` / `bibliograph*` / `文献表` | `reference_list` |
| `dedup*` / `merge*` / `duplicate*` / `去重` | `dedupe` |
| `issue*` / `problem*` / `finding*` / `问题` | `issues` |
| `change*` / `diff*` / `modif*` / `修改` | `changes` |
| `uncertain*` / `ambigu*` | `uncertainty` |
| `limit*` / `boundar*` / `scope` | `limits` |
| `source*` / `provenance*` / `evidence*` | `sources` |
| `artifact*` / `output_file*` / `deliverable*` | `artifacts` |
| `report*` / `markdown*` | `report_markdown` |
| `style` / `format` / `规范` | `target_style` |
| `stat*` / `count*` / `metric*` | `stats` |
| `number*` / `renumber*` / `编号` | `numbering` |

## 3. 未命中怎么办

- 契约键在内部无对应：`null` + `_contract_map.unmapped`。**不编内容**。
- 内部字段有值但契约没要求：放进 `_extra`，不污染契约键。
- `case_id`：无论契约是否声明，都强制注入（运行时契约明确要求）。

## 4. 自检

`ck_contract.validate_light` 检查：契约键是否齐全、数组/对象/字符串/整数类型是否匹配。
`null` 视为合法（表示"无法生成"），不算类型错误。结果写入 `_contract_warnings`。

## 5. 完整结构

见 `SKILL.md` 第 5 节。关键点：`evidence` 必须能定位（文件 + 行号 + 原文），
`needs_human` 必须诚实，`limits` 在失败时不得为空。
