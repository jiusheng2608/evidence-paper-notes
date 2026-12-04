---
name: bilingual-glossary-translate
description: 把科研论文按段落切成可翻译单元，用锁定的术语表翻译成中文，按 output_contract 产出段落级双语对照，并机检数字、单位、公式号、图表号、引用号、缩写、否定与限定是否保真。当任务要求翻译文献、保持术语一致、产出双语对照、核对译文是否漏译或改数时使用。语义是否正确仍需人工复核，本 Skill 只保证可机检的那部分。
---

# Bilingual Glossary Translate / 术语锁定的段落级文献翻译

**本版只做深一件事：让术语表真正被执行，让每段译文能回到原文，让交付状态不夸大。**

| 题面目标 | 本版做法 |
|---|---|
| 术语稳 | 术语表是**数据**不是提示：`glossary.json` 里 `locked: true` 的条目，每段译文必须原样出现 |
| 段落全 | 段落为最小单元；双栏按栏排序；**可信时**才合并跨页续段，否则拆开并标记 |
| 关系准 | 逐单元比对数字、单位、公式号、图表号、引用号、缩写、否定、限定 |
| 可核验 | 每个单元带原文位置与质量标记；未译的必须写 `skip_reason`；状态由证据决定 |

**明确不做**：不做扫描件 OCR 质量承诺；不做公式符号级还原；不判断译文是否通顺；不替代人工审校。

## 一、依赖与运行契约

| 项 | 约定 |
|---|---|
| 外部依赖 | **Poppler**：`pdftotext`、`pdfinfo`。缺失时提取器只能退化为纯文本（单元为空或顺序不可信），`finalize_result.py` 会直接报错退出，不会假装成功 |
| 输入 | `/input/case.json`（含 `output_contract`）、`/input/task.md`、论文 PDF |
| 工作区 / 交付 | `/app/work`、`/app/output` |
| 预算 | 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens |
| 包体 | ≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接 |

`output_contract` 只在运行时出现，每案不同，**可能没有 `units` 字段**。`units` 是本地中间表示；contract 有容器就映射，没有就作为 artifact 输出。

## 二、工作流

### 步骤 0 — 读输入（1 次请求）

读 `/input/case.json` 的 `output_contract`、`case_id`、`files`；读 `/input/task.md` 确认要译**整篇**还是**某几节**。PDF 从 `files` 或 `task.md` 里找，再不行列 `/input/*.pdf`。

```bash
# 先确认外部依赖。缺 pdftotext 就没有几何信息，后面的栏判断与坐标都无从谈起。
command -v pdftotext && command -v pdfinfo || echo "POPPLER MISSING"

python /skills/weekly-skill/scripts/init_result.py --case /input/case.json \
  --out /app/work/skeleton.json --print-contract
```

`POPPLER MISSING` 时不要假装能解析：先看 `/input` 里有没有现成的文本，没有就交 `failed` 并写明原因。

骨架只用于确认字段名，**最终结果由 `finalize_result.py` 写**。

### 步骤 1 — 切单元 + 挖术语候选（1 次请求）

```bash
python /skills/weekly-skill/scripts/extract_translation_units.py "$PDF" \
  --out /app/work/units.json --glossary /app/work/glossary.json \
  --pages-dir /app/work/pages
```

产出：每段一个 `unit_id`（`U-0001` 起），带 `page_start`/`page_end`/`source_spans`/`source_text`/`unit_type`/`issues`，以及抽出的 `numbers` / `citations` / `equations` / `float_refs` / `abbrevs`。

**布局处理（做了什么、什么条件下做）**：

| 情况 | 处理 | 标记 |
|---|---|---|
| 有 bbox 几何 | 按行聚类 → 判栏（1/2/3 栏）→ 逐栏到底再右移 | `geometry_backend: pdftotext-bbox` |
| 无 bbox 几何 | 退化为纯文本，**不声称已排序** | `geometry_backend: plain-text` + 每单元 `layout_ambiguous` |
| 页眉页脚 | 第 2 页起，与其它页重复的顶部行按行删除；裸页码删除 | `running-header-removed:N` |
| 跨页续段 | 上一单元未结句 + 下一单元小写/介词开头 + 不像标题 + 必须是相邻页 | `merged-across-pages` |
| 栏间断句 | 左栏末段未结句 + 右栏首段小写/介词开头 | `column-continuation-merged` |
| 两个候选栏缝互不相容 | 按单栏处理（通常是表格页） | `competing-gutters:...` |
| 栏数无法判定 | 按单栏处理 | `columns-undetermined` |

**不再使用固定页边带**。固定带会把小页边距文档的正文首行一起删掉；页眉改为按内容判定（第 2 页起、与其它页重复的顶部行）。

**字段语义（不要误读）**：

| 字段 | 取值 | 含义 |
|---|---|---|
| `geometry_backend` | `pdftotext-bbox` / `plain-text` | 用了哪种后端，不代表版面正确 |
| `layout_detection` | `heuristic` | 栏数由启发式判定，未经人工确认 |
| `layout_status` | `needs_review` / `reviewed` | 脚本永远输出 `needs_review`；只有人工逐页核过才能改 |

**单元类型与质量标记**：`unit_type` ∈ `body` / `title` / `heading` / `caption` / `formula` / `footnote` / `front_matter` / `reference`。出现 `source_gap`、`oversized_unit`、`sentence_fragment`、`layout_ambiguous` 的单元**不得当作干净样例**，要么回页面复核，要么单独说明。

**版式验证范围**（本地构造的夹具，非真实期刊）：三栏、跨页双栏、跨页长表、合并单元格、无文字层扫描页均有回归用例。**未验证**：真实期刊的三栏排版、竖排文字、双栏页内的通栏表格。表格行列归属仍未恢复——一行表格可能整体成为一个单元。

脚本只挖**候选**，不替你定译名。候选里会有 `Based Augmentation` 这类噪声，要人工筛。

### 步骤 2 — 定术语表（3–6 次请求，本版核心）

打开 `glossary.json`，对候选逐条判断：

- 真正的领域术语 → 填 `tgt`，`locked: true`；
- 普通词组 / 切错的短语 → 删掉；
- 缩写与全称 → 两条都记，指向同一译名；
- 指标名与变量名（`mAP`、`FID`）→ 不翻译，`tgt` 写原词。

**锁定的含义**：该术语在原文出现的每一段，译文都必须出现这个译名，一字不差。校验器逐段查。

格式与判据见 [references/glossary-and-style.md](references/glossary-and-style.md)。

### 步骤 3 — 批量翻译（6–10 次请求，占预算大头）

**默认批量，不是逐段。**

```bash
python /skills/weekly-skill/scripts/units_batch.py export \
  --units /app/work/units.json --glossary /app/work/glossary.json \
  --size 6 --out /app/work/batch-01.json
```

- 只挑 `unit_type=body` 且无 `source_gap`/`oversized_unit`/`sentence_fragment`/`layout_ambiguous` 的单元；
- 每批带锁定术语表与上一单元尾段作为上下文；
- 每批 4–8 个中等段落；单段超过 1200 字符时缩到 3–4 段。

译文按 `unit_id` 写回同一份 JSON 后原子回填：

```bash
python /skills/weekly-skill/scripts/units_batch.py apply \
  --units /app/work/units.json --batch /app/work/batch-01.json
```

`apply` 拒绝缺项、多项、重复 id，先写临时文件再替换，失败不毁掉前几批。

正文批次结束后，按任务范围检查所有未译单元。标题、节标题、图表说明和脚注若在翻译范围内，用 `export --types title heading caption footnote` 再分批翻译；公式只保留原符号并翻译可读文字。带 `source_gap` 等标记的单元先回 PDF 核对，必要时用 `export --include-flagged --types body caption` 单独处理，并在结果中保留原文残缺说明。不要因为默认导出器只选干净正文，就把其他必需单元静默跳过或把整篇说成已完成。

**防止跨单元串译**：每批输出必须是 `{"units":[{"unit_id":"U-0007","target_text":"…"}, …]}`，条数与顺序与输入一致；不许把两段合成一条，也不许输出 Markdown 表格。

逐段翻译时的七条（长段或疑难段才用）：术语照抄、数字原样、编号保留、缩写保留、否定不丢、限定不加强、不确定就标。

### 步骤 4 — 机检（2 次请求）

```bash
# 过程中（宽松）：未译单元只警告
python /skills/weekly-skill/scripts/validate_translation.py /app/work/units.json \
  --glossary /app/work/glossary.json --partial

# 交付前（严格）：未译且无 skip_reason 的单元算错误
python /skills/weekly-skill/scripts/validate_translation.py /app/work/units.json \
  --glossary /app/work/glossary.json --case /input/case.json
```

退出码：`0` 无违规、`1` 有违规、`2` 用法或读错误。

它检查九件事：数字与单位、公式编号、图表编号、引用标记、缩写、术语表执行、同词两译、否定、限定加强。

**机检通过 ≠ 翻译正确。** 它只证明这些可枚举的东西没丢。

### 步骤 5 — 声明翻译范围（仅在任务不是整篇时）

任务要求整篇：**不要写 scope**，`finalize` 默认全部单元在范围内。

任务只要求某几节/某几页：把决定写成文件，不要指望脚本猜。

```json
{
  "scope_id": "abstract-introduction",
  "mode": "range",
  "from": "U-0008",
  "to": "U-0034",
  "required_types": ["body", "caption"],
  "selection_basis": "the task asked for the abstract and the introduction"
}
```

**单元集合由规则派生，不由 Agent 手写**：

| mode | 派生方式 | 说明 |
|---|---|---|
| `pages` | `page_start..page_end` 内的单元 | 跨页单元只取完全落在范围内的 |
| `range` | 阅读顺序上 `from` 到 `to` 的连续切片 | 不能跳选中间单元 |
| `sections` | 从命名的标题到下一个标题 | 标题需被识别为 `heading` |
| `units` | 显式列表（兼容旧写法） | 报告中标记 `origin: agent-listed` |

`required_types` 在派生之后过滤。`unit_ids` 可以作为“主张”写进去，但**必须与派生结果完全一致**，否则拒绝并列出差异。`selection_basis` 只是说明，不是授权；范围小于全文时它必填，但写了也不改变派生结果。

报告里的 `scope_origin` 会写 `derived:pages` / `derived:range` / `derived:sections` / `agent-listed` / `whole-document`，评审据此判断范围是怎么来的。

### 步骤 6 — 交付闭环（1 次请求）

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --input-dir /input --output-dir /app/output \
  --units /app/work/units.json --glossary /app/work/glossary.json \
  --pdf "$PDF" [--scope /app/work/scope.json] [--mapping /app/work/mapping.json]
```

它做五件事：

1. 读 contract，发现 PDF，检查 Poppler；缺任何一项直接 exit 1；
2. 计算**目标范围覆盖**与**全文进度**（两份统计，不要混读）；
3. 决定内部状态（见第三节），再映射到 contract 的 `status` enum；
4. 按 contract **逐字段投影**：容器条目只写 schema 允许的字段；必需字段拿不出来就 exit 1，不填空、不猜名；schema 里无法核验的关键字会让该字段被拒，并把路径写进日志；
5. 五个产物先写进临时 staging，全部校验通过后再落盘，`result.json` 最后落。

产物：

| 文件 | 内容 |
|---|---|
| `result.json` | 官方答案，只含 contract 声明的字段 |
| `translation-units.json` | **全部**单元，每个带 `in_scope` 标志；`target_scope` 记录范围 |
| `bilingual-translation.md` | 范围内的原文/译文对照，头部写明范围与全文进度 |
| `glossary.json` | 本次使用的锁定术语表 |
| `validation-report.json` | 覆盖、不确定性、人工复核状态、机检结果、artifact 哈希 |

退出码：`0` 已发布且合规、`1` 被阻断（**不会改动输出目录里已有的上一轮产物**）、`2` 用法错误。

**支持的 schema 关键字**：`type` / `properties` / `required` / `enum` / `const` / `items` / `additionalProperties` / `$ref` / `maxLength` / `minLength` / `pattern` / `minimum` / `maximum` / `exclusiveMinimum` / `exclusiveMaximum` / `oneOf` / `anyOf` / `allOf`。

其它关键字（`format`、`multipleOf`、`uniqueItems` 等）**不会被忽略**：该字段视为无法核验，不写入结果，并在日志与报告里给出 `$` 路径。宁可拒绝，也不静默降级。

**字段名与 contract 不一致时**：先看 `unit_mapping` 的别名表（`translation`/`target`/`tgt` → `target_text` 等）；仍不匹配就写 `mapping.json` 显式指定，不要靠猜：

```json
{"fields": {"unit_id": "uid", "target_text": "zh_text"}}
```

## 三、状态判定

内部状态由证据决定，**不是自选**：

| 内部状态 | 条件 |
|---|---|
| `partial` | 范围内仍有单元既无 `target_text` 也无 `skip_reason`；**或必需类型（默认 `body`）的单元只写了 `skip_reason` 而没有译文**；或机检有 error；或存在无法记录的 `unrecoverable_source_gap` |
| `success` | 范围内全部译完，机检无 error，且未解决的问题**有字段可记录**（`uncertainties` / `warnings` / `status_reason` 等） |
| `failed` | PDF 读不出、无文字层且无替代方案、或 contract 无法满足 |

写进 contract 时按语义映射，**不取 enum 第一项**：

| 内部 | 可写入的值 |
|---|---|
| `success` | `success` / `ok` / `completed` / `complete` / `done` / `passed`；enum 里**没有** success 类时，可降级为 `partial` 并记录 `downgraded` |
| `partial` | `partial` / `incomplete` / `needs_review`；**绝不写 success 类** |
| `failed` | `failed` / `error` / `unable` / `blocked` / `stuck`；**绝不写 success 或 partial** |

找不到安全映射时 `finalize` exit 1，不写 `result.json`。唯一允许的降级是 `partial` → 失败类值（当 enum 里没有 partial 类时），并在报告里写明 `downgraded`。

## 四、异常处置

| 情况 | 检测信号 | 处置 |
|---|---|---|
| 无文字层 / 扫描页 | 该页单元为空 | 标 `skip_reason: "no text layer"`，不猜补 |
| 跨页段落 | 段末无句号且下页首行小写、不像标题 | 合并，`page_start`/`page_end` 分别记 |
| 跨页但拿不准 | 下页以标题/大写/编号开头 | **不合并**，两段各自保留 |
| 双栏串栏 | 句子在中间断开、语义不接 | 按栏读；拿不准就渲染该页看一眼 |
| 公式不可读 | 符号残缺、编号对不上 | 保留编号，正文引用编号，公式本体标 `issues` |
| 术语多义 | 同一词在不同章节含义不同 | 术语表分条，不要强行统一 |
| 原文残缺 | 截断、乱码 | 标 `source_gap` / `unrecoverable_source_gap`，不补全 |

## 五、预算纪律

| 节点 | 必须完成 | 到点没做完 |
|---|---|---|
| 15% | 骨架 + 切单元 | 先落骨架，单元可只做前几页 |
| 50% | 术语表定稿 + 一半单元译完 | 剩余单元标 `skip_reason`，交 `partial` |
| 75% | 全部单元 + 机检 | 停止扩页，转收尾 |
| 90% | 产物齐全、机检通过 | 只修机检错误 |

硬止损：剩余请求 ≤8 或时间 ≤15% 时冻结范围，把已译部分写进结果，`status_reason` 写明停在第几个单元。

**时间预算（本地实测口径）**：脚本链路（切单元 + 机检 + 交付）在 9 页论文上约 **1.7 秒**，相对 900 秒可忽略；预算几乎全部留给模型请求。

| 请求数 | 允许的平均单次延迟 |
|---:|---:|
| 14（最短路径） | 64 s |
| 17（典型路径） | 53 s |
| 21（文档上限） | 43 s |

单次 120 秒超时 + 其余 20 秒仍能收尾（最坏 522 秒）。**若单次平均超过 43 秒，就减少请求数（合并批次），不要压缩机检与交付。** 这些数字来自脚本实测 + 请求计数，模型侧延迟本身未验证。

## 六、文件

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口与工作流 |
| `references/translation-units.md` | 单元模型、contract 映射、别名表、最小示例 |
| `references/glossary-and-style.md` | 术语表格式、语体规则、否定与限定对照 |
| `scripts/extract_translation_units.py` | 切单元 + 挖术语候选 |
| `scripts/validate_translation.py` | 九项机检 |
| `scripts/units_batch.py` | 批次导出与原子回填 |
| `scripts/finalize_result.py` | 交付闭环：状态、投影、原子发布 |
| `scripts/status_map.py` | 状态到 enum 的 fail-safe 映射 |
| `scripts/scope_spec.py` | 翻译范围清单的校验 |
| `scripts/unit_mapping.py` | 按 contract schema 投影字段 |
| `scripts/contract_schema.py` | 契约解析与 schema 子集校验 |
| `scripts/init_result.py` | 按 contract 生成骨架 |
| `scripts/check_package.py` | 包体合规 |

## 七、最小示例（示意，非正式案例结果）

```bash
PDF=$(find /input -maxdepth 1 -type f -iname '*.pdf' | head -1)
python /skills/weekly-skill/scripts/extract_translation_units.py "$PDF" \
  --out /app/work/units.json --glossary /app/work/glossary.json
# ……定术语表、批量翻译……
python /skills/weekly-skill/scripts/validate_translation.py /app/work/units.json \
  --glossary /app/work/glossary.json --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py \
  --input-dir /input --output-dir /app/output \
  --units /app/work/units.json --glossary /app/work/glossary.json --pdf "$PDF"
```

示意单元（仅说明字段）：

```json
{"unit_id": "U-0007", "page_start": 3, "page_end": 3, "block": "p3-b4",
 "unit_type": "body",
 "source_text": "The diffusion model reaches 0.75 mAP, a 45% gain [19] (Eq. (7)).",
 "target_text": "扩散模型达到 0.75 mAP，提升 45% [19]（式 (7)）。",
 "terms": [{"src": "diffusion model", "tgt": "扩散模型"}],
 "numbers": ["0.75", "45%"], "citations": ["[19]"], "equations": ["Eq. (7)"],
 "confidence": "high", "issues": [], "review_status": "pending"}
```
