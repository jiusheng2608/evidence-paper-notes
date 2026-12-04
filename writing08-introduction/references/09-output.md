# 09 输出与契约映射

## 1. 五个产物

| 文件 | 面向谁 | 内容 |
|---|---|---|
| `manuscript.md` | 作者 | 干净两节正文 + 参考文献附录，可直接粘进论文 |
| `evidence.json` | 复核者 | 逐句：断言 → `U###` → `P<段>S<句>` → `S##` → 文件 |
| `review.md` | 复核者 | 一张表 + 空白推导 + 贡献对照，5 分钟审完 |
| `canonical.json` | 平台 / 审计 | status / sources / uncertainty / changes / limits / checks |
| `result.json` | 平台契约 | `case_id` + 全部 `output_contract` 字段 + `status` |

## 2. 契约映射规则

`output_contract` 的字段名不可预知，`render_output.py` 用**子串匹配**映射到 13 个规范槽位：

| 槽位 | 匹配模式（节选） |
|---|---|
| `introduction` | `intro` / `background` / `引言` / `背景` |
| `related_work` | `related` / `literature` / `相关工作` / `综述` |
| `research_gap` | `gap` / `空白` / `缺口` / `novelty` |
| `contributions` | `contribut` / `贡献` |
| `citations` | `citation` / `reference` / `引用` / `参考文献` |
| `sources` | `^sources?$` / `sources_used` / `source_list` / `source_files` / `input_sources` / `来源清单` |
| `evidence` | `evidence` / `source_map` / `来源` / `证据` |
| `manuscript` | `manuscript` / `draft` / `paper` / `稿件` |
| `uncertainty` | `uncertain` / `不确定` |
| `changes` | `change` / `diff` / `修改` |
| `limits` | `limit` / `boundary` / `边界` |
| `status` | `status` / `状态` |
| `case_id` | `case_id` / `案例` |

匹配不上 → 写 `null` 并列入 `_unmapped`。**不猜、不硬塞、不改名**。

`sources` 是运行契约点名要求的内容块，与 `evidence` 不是一回事：`sources` 是输入材料清单（`source_id` / `path` / `extract_method` / `sha256` / `chars`），`evidence` 是单元索引。没有材料时 `sources` 输出 `null`，**不用空数组冒充"有清单但为空"**。

## 3. 为什么 result.json 里字段这么少

契约要求 "result.json with all original output_contract fields and case_id"。若契约是严格 schema（`additionalProperties: false`），多塞字段会让整个结果校验失败。

所以：

- `result.json` = `case_id` + 契约字段 + `status`（若契约没声明）+ `_unmapped`（仅当有未映射字段）；
- 其余全部在 `canonical.json`，人工与审计看这个。

`status` 即使契约没要求也保留——契约同时要求 "Include honest status"。

## 4. status 语义

| 值 | 含义 | 何时出现 |
|---|---|---|
| `ok` | 无 error，四段齐全，引用全部可追溯 | `guard.summary.errors == 0` |
| `partial` | 有 error 但仍有可交付内容 | 有 error 但 manuscript 非空 |
| `blocked` | 材料读不出，无法写作 | `stats.units == 0` |

`partial` 必须配 `limits[]` 非空——"部分结果要说明边界"是契约硬要求。

`status` 由 `render_output.py` 的 `decide_status(ledger, guard)` **单点决定**：`units == 0` 直接 `blocked`，否则看 `guard.summary.errors`。`canonical.json`、`result.json`、`limits` 三处读同一个值，不存在"文档写 blocked、实际输出 partial"的分叉。`blocked` 时 `limits` 必含"需 OCR 或人工提供可读文本"，且 `render_output.py` 退出码为 2。

## 5. handoff manifest 的枚举陷阱（提交时才会用到）

| 想写 | 能不能写 | 实际后果 |
|---|---|---|
| `success` | ❌ | schema 校验阶段失败，整个上传不成立 |
| `complete` | ❌ | schema 收，但枚举拒收，**不会**映射成 `success` |
| `partial` | ✅ | 正常 |
| `failed` | ✅ | 正常 |
| `stuck` | ✅ | 正常 |

所以 `result.json` 内部的 `ok` 映射到 handoff 时必须转成 `partial`。

## 6. 可编辑产物的预览与格式边界

题面要求 "Editable Office/slide/diagram outputs should also have real rendered PDF/PNG previews"。

本 Skill 的产物是 Markdown 与 JSON，不需要额外渲染：

- `manuscript.md` / `review.md` 本身可编辑、可预览（任何 Markdown 编辑器），**不需要 PDF/PNG 渲染**；
- 本包**不提供** Markdown → LaTeX / DOCX / PPT 的转换器；`templates/` 里也没有 `.tex` 或 `.docx` 模板，只有 `manuscript.template.md`、`plan.template.json`、`result.schema.json`；
- 若 task.md 要求其他格式：在 `limits` 写明 `format_not_implemented`（目标格式需外部工具转换），正文只交付 Markdown，**不得声称已生成预览、已提供模板或已提供转换器**；
- 不生成 PPT / 图表产物，所以不涉及 slide/diagram 预览。

## 7. 自检顺序

```bash
python scripts/frontmatter_check.py --skill SKILL.md          # 提交前
python scripts/ledger_extract.py ...                          # 步骤 0
python scripts/outline_build.py ...                           # 步骤 1
python scripts/cite_bind.py ...                               # 步骤 3
python scripts/guard_check.py ...                             # 步骤 4
python scripts/render_output.py ... --schema templates/result.schema.json
```

`render_output.py` 带 `--schema` 时会用 `jsonschema` 校验 `result.json`；未安装 `jsonschema` 时跳过并提示，**不静默通过**。
