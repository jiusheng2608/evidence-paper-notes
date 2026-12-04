---
name: academic-polish-guard
description: 按"最小编辑"原则润色学术文本，交付润色全文＋逐句修改记录（原文/改文/类型/理由），并用机检锁死数字、单位、引用、图表指向、公式、限定强度、否定、因果与锁定术语；限定/否定/连接按句配对检查，配对不可靠时明确降级而不是判通过；支持中英双语段落对照与 64 次请求预算内的两阶段分批。当任务要求学术语言润色、语言润色、改稿、审校、语法与语域修正、术语统一、中译英去直译腔，且必须保留事实与来源时使用；纯内容问答或要求代写新内容时不要用本 Skill。
---

# Academic Polish Guard / 有守恒检查的学术润色

**只做深一件事：让每一处修改都能被第三方判断"该不该改"，让"没改坏"变成机检结论而不是口头承诺。**

| 题面关注点 | 本版做法 |
|---|---|
| 改得对 | 模型改，脚本**不判**语法对错，只判"改了有没有记录、改的片段是否真实存在" |
| 说得像 | `references/style-guide.md` 五类语域规则 + 禁词表；语域不明则不套模板 |
| 没改坏 | 九类线索机检，限定/否定/连接**按句配对**，配对不可靠时明示降级 |
| 讲得清 | 每条修改四元组：原文片段、改文片段、类型、理由；空理由报 warn |
| 可交付 | `output_contract` 递归映射（嵌套/数组/required/类型冲突），双语对照，预算内两阶段分批 |

**明确不做**：不整段代写，不补原文没有的内容，不判语义等价，不判译文忠实度，不替代人工终审。

## 一、运行契约

| 项 | 约定 |
|---|---|
| 安装路径 | `/skills/weekly-skill`（平台注入，脚本内调用一律用绝对路径） |
| 输入 | `/input/case.json`（含 `output_contract`）、`/input/task.md`、题目附带正文文件 |
| 工作区 / 交付 | `/app/work`（中间件） → `/app/output`（`result.json` + 稿件 + 预览） |
| 预算 | 64 次请求、900 秒、单次 ≤16384 tokens |
| 包体 | ≤50 个 UTF-8 文本文件、单文件 ≤500KB、总量 ≤2MB、无符号链接 |
| 依赖 | Python 3 标准库（json/re/difflib/zipfile/xml）；PDF 优先 `pdftotext`，退化 `pypdf` |

`output_contract` **只在运行时存在，且每案不同**。`finalize_result.py` 支持四种形状：扁平 `{"text":"string"}`、嵌套对象 `{"deliverables":{"text":"string"}}`、数组对象 `{"changes":["change_id","type","rationale"]}`、带类型 `{"type":"array","items":{...}}`。未识别的**叶子**键置 `null` 并列入 `unmapped_keys`；未识别的**容器**键仍递归映射子字段（记 `MAPPING_CONTAINER_UNMAPPED`）；`required` 无法满足时降级为 `partial`。

契约字段直接写在 `result.json` 顶层；`additionalProperties: false` 时只写声明字段及平台必需的 `case_id`。契约限制状态枚举时只作同等级或降级映射，无法安全映射则报错，不把未完成任务标成成功。

## 二、工作流（一案 ≤8 次模型请求）

### 步骤 0 — 读输入，切单元（1 次请求）

```bash
python /skills/weekly-skill/scripts/segment_source.py /input/<正文文件> \
  --out /app/work/units.json --glossary /app/work/glossary.json
```

- 支持 `.md/.txt/.tex/.docx/.pdf`；DOCX 解析段落**与表格行**（每行一个 `table` 单元，`| a | b |`），保持文档顺序；LaTeX 的 `\begin{...}`…`\end{...}` 整体成块，不被切断。
- 退出码 2/3/4 = 路径不存在 / 读不出 / 抽出为空。**任何一种都转 `blocked`，不得凭文件名猜内容**。

### 步骤 1 — 术语表（0 请求 + 人工确认）

```bash
python /skills/weekly-skill/scripts/suggest_glossary.py --units /app/work/units.json \
  --out /app/work/glossary_candidates.json --min-count 2 --max-terms 40
```

工具**只提候选**（频次、首现单元与偏移、缩写对、大小写变体），所有候选 `locked: false` / `needs_confirmation: true`。锁定必须由人或任务输入确认后写入 `glossary.json`（格式见 `references/glossary-format.md`）。

### 步骤 2 — 分批计划（0 请求）

```bash
python /skills/weekly-skill/scripts/plan_batches.py --units /app/work/units.json \
  --out /app/work/batches.json [--progress /app/work/progress.json]
```

输出两阶段：`coverage`（全部单元，最小编辑）→ `polish`（长单元/线索密集单元）。`executed` 恒为 `false`，本脚本不调用模型。计划超预算时按 `degrade_policy` 只跑 phase 1。

### 步骤 3 — 逐段润色，产出 `edited.json`（≤3 次请求）

```json
{"case_id": "<来自 case.json>", "lang": "en",
 "units": [{"unit_id": "U-0001", "text": "<改后文本>", "declared": []}]}
```

双语任务用 `target` 代替 `text`（可同时给 `source`）：

```json
{"case_id": "...", "lang": "zh", "bilingual": true,
 "units": [{"unit_id": "U-0001", "source": "## 2. Methods", "target": "## 2. 方法"}]}
```

硬约束（违反即被机检拦下）：数字/单位/有效位不变；引用、图表与公式指向不变；限定强度不加强；否定范围不变；因果与条件不凭空新增；术语按 `locked` 条目写；能改词就不改句。

### 步骤 4 — 逐条补理由，再机检（1 次请求）

```bash
python /skills/weekly-skill/scripts/build_changes.py \
  --units /app/work/units.json --edited /app/work/edited.json \
  --glossary /app/work/glossary.json --out /app/work/changes.json \
  --todo /app/work/changes_todo.md
```

先读 `changes_todo.md`，逐条给 `changes.json` 的每个实际修改填写具体 `rationale`（为什么改、保留了什么事实与限定）。不能批量填同一句空泛理由；无法解释的改动撤回。保存后再运行机检：

```bash

python /skills/weekly-skill/scripts/guard_check.py \
  --units /app/work/units.json --edited /app/work/edited.json \
  --changes /app/work/changes.json --glossary /app/work/glossary.json \
  --out /app/work/violations.json --report /app/work/guard_report.md
```

退出码 1 = 有 error 级违规，**必须逐条处理**：改回原文，或在 `declared` 里写明理由（改数/删引用/反转否定不可豁免）。句级违规的 `unit_id` 形如 `U-0003/S2`；配对不可靠会报 `SENTENCE_PAIR_UNRELIABLE` 并退回单元级。

### 步骤 5 — 修复违规并装配（0–1 次请求）

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --units /app/work/units.json --edited /app/work/edited.json \
  --changes /app/work/changes.json --violations /app/work/violations.json \
  --glossary /app/work/glossary.json \
  --out /app/output/result.json --polished-out /app/output/polished.md \
  --markdown /app/output/result.md [--bilingual-out /app/output/bilingual.md]
```

中途失败也要跑这一步：宁可落一份 `partial`，不要留空。
每次修改 `edited.json` 或 `changes.json` 后都必须重新运行 `build_changes.py`（若改了译文）及 `guard_check.py`；重新生成的 `changes.json` 要再次补理由。最终 `violations.json` 必须对应最终稿和最终修改记录，不可沿用补理由之前的旧报告。

## 三、输出形状

```
/app/output/
  result.json     # case_id + contract 字段 + status/sources/uncertainty/limits/checks
  polished.md     # 润色后完整文本（双语时为译文）
  result.md       # 人读版：机检表 + 修改清单 + contract 映射表 + 边界
  bilingual.md    # 仅双语任务：段落级对照，缺译单元标 gap
```

| 字段 | 内容 |
|---|---|
| `case_id` | 必填，来自 `case.json` |
| `status` | `ok` / `ok_with_warnings` / `partial` / `blocked` |
| `polished_text` | 完整润色稿，段落顺序与原文一致 |
| `changes[]` | `change_id / unit_id / type / source_text / edited_text / rationale` |
| `glossary[]` | 术语表（含 `locked` 标记） |
| `sources[]` | 每段原文位置、句数、线索计数 |
| `uncertainty[]` | 需人工确认的条目（逐条来自机检） |
| `limits[]` | 必填：漏段、未处理的 error、缺译、未排版 |
| `bilingual[]` | 双语时的 `unit_id / source / target / aligned / gap` |
| `checks` | 机检全文与 `not_checked` |
| `_contract` | `unmapped_keys`、`required_missing`、`type_conflicts`、`mapping_warnings`、`mapping_basis` |

## 四、声明机制（唯一合法例外通道）

```json
{"unit_id": "U-0007", "text": "...", "declared": [
  {"code": "REWRITE_EXCESSIVE", "reason": "原句 68 词悬垂结构，按目标期刊要求拆为两句，限定词与数据未动"}
]}
```

- `code` 必须是 `guard-rules.md` 第 1 节的违规码；`reason` 为空不生效；
- 声明后严重度变 `accepted`，仍出现在报告里；
- **改数、删引用、反转否定、改公式、改图表指向不可通过声明豁免**。

## 五、明确不判（必须写进 `limits`）

- 语法是否已完全正确；改写后是否更好读
- 术语译法是否符合领域惯例（只按术语表判）
- 语义是否等价（只判线索守恒）；译文是否忠实（双语只做单元级线索比较）
- 句级配对不可靠时的局部结论

## 六、最小调用示例（示例，不是正式结果）

输入：

```
The treatment was applied to 24 mice. The results suggests that the drug may reduce tumor growth (Fig. 2) [7].
```

`edited.json`：

```json
{"case_id": "demo", "lang": "en", "units": [
  {"unit_id": "U-0001", "text": "The treatment was applied to 24 mice. The results suggest that the drug may reduce tumour growth (Fig. 2) [7]."}
]}
```

机检示意：`24`、`[7]`、`Fig. 2`、`may` 全部保留 → 无 `NUM_MISMATCH` / `CITATION_MISMATCH` / `XREF_MISMATCH` / `HEDGE_DROPPED`；若把 `may` 改成 `will`，报 `HEDGE_STRENGTHENED`（error）。改动本身只有 `suggests → suggest`（`grammar`）。

## 七、文件清单

| 路径 | 作用 |
|---|---|
| `scripts/polishlib.py` | 分句/块分类/线索抽取/数字与单位归一/句级配对（纯标准库） |
| `scripts/segment_source.py` | md/txt/tex/docx（含表格）/pdf → `units.json` |
| `scripts/suggest_glossary.py` | 术语候选（不自动锁定） |
| `scripts/plan_batches.py` | 64 请求预算内的两阶段分批计划（不调用模型） |
| `scripts/build_changes.py` | 词级差异 → 修改记录骨架（理由留空待填） |
| `scripts/guard_check.py` | 九类线索守恒检查（句级优先）→ `violations.json` + 报告 |
| `scripts/finalize_result.py` | 递归 contract 映射 + 双语装配 → `result.json` |
| `scripts/check_package.py` | 包体/frontmatter/绝对路径/凭据自检 |
| `references/guard-rules.md` | 守恒规则、归一化、声明机制、违规码表 |
| `references/unit-equivalence.md` | 数字与单位等价表（可审计，改规则须同步） |
| `references/style-guide.md` | 五类语域、中文硬错误、中式英语模式 |
| `references/glossary-format.md` | 术语表 schema 与使用规则 |
| `references/change-taxonomy.md` | 修改类型枚举与理由写法 |
| `references/failure-modes.md` | 异常处置、状态语义、v2 新增异常面 |

## 八、边界

- 不写死任何固定案例答案，不读预置答案层；
- 不依赖作者个人路径、个人文件或手工步骤；
- 机检通过 ≠ 质量达标，只代表"可机检的部分没被改坏"；
- 评审仍需人工判断语法、语域、可读性与译文忠实度。
