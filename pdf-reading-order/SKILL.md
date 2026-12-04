---
name: pdf-reading-order
description: 修正多栏 PDF 的阅读顺序，并把每一块正文回链到原文页码与区块：先判栏数，再按栏重建顺序，跨栏元素单独处理，最后逐块做原文子串校验。当任务要求解析/提取/结构化 PDF 正文、核对阅读顺序、处理双栏或多栏论文、或要求每段文字能指回原文位置时使用。表格与章节层级作为辅助；OCR 与完整公式识别不在本版范围。
---

# PDF Reading Order / 多栏阅读顺序与逐块回链

**本版只做深一件事：把多栏 PDF 的阅读顺序修对，并让每一块文字都能回到原文页码。**

多栏论文最常见的失败不是"提取不出文字"，而是**提取出来的顺序是错的**：左右栏被拼成一行，读者读到的是"左栏末句 + 右栏首句"的假句子。这种错误不会报错，也不会缺字，但会让后续所有翻译、问答、抽取都建立在错句上。

本 Skill 的判分口径对应题面的「排得对」与「核得回」：

| 目标 | 本版做法 |
|---|---|
| **排得对** | 先判栏数 → 按栏重建顺序 → 跨栏元素单独处理 → 连续块顺序自检 |
| **核得回** | 每块带 `page` + `order`；`text` 必须是该页原文的逐字子串；校验器逐块比对 |
| 提得全 | 逐块提取，页眉页脚单列；读不出的保留占位而不是删除 |
| 拆得清 | 章节层级与表格行列作为辅助能力，不做深 |

**明确不做**（避免"大而全但没有一项做深"）：

- 不承诺完整公式识别，只按编号定位并提示渲染核对；
- 不承诺扫描件 OCR 质量，只做检测与诚实降级；
- 不承诺任意复杂表格的结构还原，只保证维度一致 + 单元格可在页面找到 + 有 bbox 时查列归属。

---

## 一、运行契约

| 项目 | 约定 |
|---|---|
| 输入 | `/input/case.json`（含 `output_contract`）、`/input/task.md`；PDF 由平台提供，**没有预抽取的答案层** |
| 资源 | 使用案例实际提供的 `environment/resources.yaml`（若存在），并以运行环境中的命令探测为准 |
| 工作区 | `/app/work`（页文本、渲染图、blocks 草稿） |
| 交付 | `/app/output/result.json`（contract 全部字段 + `case_id`），必要时附 `blocks.json` |
| 预算 | 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens |
| 包体 | ≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接 |

**关于 `output_contract`**：官方不会在题面里公开隐藏案例的字段。它只在运行时从 `/input/case.json` 出现，**每案可能不同，也可能缺失**。本 Skill 不预设任何字段名；`blocks` 只是本地中间表示，contract 有容器就映射进去，没有就作为独立 artifact 输出。

**固定启动顺序：**

1. 读 `/input/task.md` → 抄成 3–8 条清单写进 `/app/work/task_checklist.md`。
2. 读 `/input/case.json` → 取 `case_id` 与 `output_contract`。
3. 在 `/input` 中查找案例提供的 `environment/resources.yaml`；若没有，运行 `command -v pdftotext pdfinfo pdftoppm` 探测工具，并记录缺失项。不要假定 Skill 包内含该文件。
4. 从 `/input/case.json`、`/input/task.md` 和 `/input` 实际文件清单确定目标 PDF，设置 `PDF` 为绝对路径。若有多个 PDF 且无法判定目标，先列出候选并交 `partial`，不要任选一个。以上三步完成后才打开 PDF。

## 二、工作流

### 步骤 0 — 契约骨架（约 1 次请求）

```bash
python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --out /app/output/result.json
```

只按 contract 声明的类型填占位，不注入任何领域字段。骨架故意不完整。

### 步骤 1 — 判栏与提取（约 3 次请求，本版的地基）

```bash
python /skills/weekly-skill/scripts/extract_blocks.py "$PDF" \
  --out /app/work/blocks.json \
  --pages-dir /app/work/pages \
  --diagnostics /app/work/layout_diagnostics.json
```

它逐页判断版式（同一 PDF 允许封面、通栏页、双栏正文混合），按栏重建阅读顺序，输出带 `bbox` 的 blocks。**不要**再用 `probe_pdf` 的 `columns=2` 当作解析成功——那只是整篇的一个粗判。

看 `layout_state`（三态，不要压成布尔）：

| 值 | 含义 | 后续动作 |
|---|---|---|
| `verified` | 有几何后端，且所有内容页栏数已判定 | 进入步骤 2 |
| `partial` | 主体页已判定，少数附录/稀疏页无法判定 | 报告时写"部分验证"，并列出无法判定的页 |
| `unverified` | 无 bbox 后端，或主体页面无法判定 | **不要声称已修正多栏**；`status_reason` 写 `layout_unverified`，交 `partial` |

`probe_pdf.py` 与本脚本共用 `layout.py`，栏数结论一致；若两者不一致，以 `extract_blocks` 的逐页结果为准。

### 步骤 2 — 人工复核高风险块（约 4 次请求，不可省）

脚本只能保证几何与顺序自洽，**不能保证读对了**。抽三处看：

1. 任一双栏页连续 10 个 block，读一遍，句子是否连贯；
2. 跨栏元素（标题、通栏图注、通栏表）是否单独成块，而不是被塞进某一栏；
3. `type=figure_text` 的块是否真的是图内标签，而不是被误判的正文。

发现问题就改提取参数（`--backend`、页范围），不要手改 `blocks.json` 里的顺序。

### 步骤 3 — 逐块回链（约 3 次请求）

每个 block 至少：

```json
{"block_id": "B-0007", "type": "paragraph", "page": 3, "order": 12,
 "text": "逐字原文", "bbox": [54.0, 355.0, 296.0, 412.0],
 "source_word_ids": [118, 119, 120, 121],
 "confidence": "high", "source": "text-layer", "issues": []}
```

`text` 必须是该页文本的**逐字子串**：不改写、不补全、不翻译、不拼接、不用省略号。

`source_word_ids` 指向该页词框列表的下标，由 `extract_blocks` 自动写入。**不要手改**——校验器会用 `--pdf` 重新提取同一页的词框，核对文本是否恰好由这些词组成。公式与上下标块在纯文本 dump 里词序会变，靠这条链路才能核验。

### 步骤 4 — 映射到 output_contract（约 4 次请求，辅助）

先读 contract 再决定 blocks 放哪：

| contract 形态 | 做法 |
|---|---|
| 有 `blocks`/`items`/`elements` 数组 | 直接映射，字段名按 contract 改 |
| 有 `sections[]` | 按 `heading` 分组，段落与表格挂到对应 section |
| 只有自由字段 | 答案写自由字段，`blocks.json` 作为 artifact 输出并在允许字段里登记 |
| strict 且无容器 | 只填声明字段，blocks 走 artifact，在 `status_reason` 说明位置 |

章节标题三条探针（编号+短行 / 中英章节名 / 全大写短行），表格要求 `page`、`number`/`caption`、`rows`、`cols`、`cells`、`source`、`confidence`；能拿到坐标就补 `cell_boxes`。细节见 [references/parsing-rules.md](references/parsing-rules.md)。

### 步骤 5 — 自检（约 2 次请求）

```bash
python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json \
  --case /input/case.json --pages /app/work/pages --pdf "$PDF" \
  --output-dir /app/output
```

`--pdf` 不可省：它让校验器独立重提词框，核对每块的来源。没有它，provenance 一栏会写 `not-checked`。

看退出码：`0` 无错误、`1` 有错误、`2` 用法或读写错误。

输出五段：

| 段 | 含义 | 不能推出什么 |
|---|---|---|
| `contract=` | 官方契约结构是否通过 | 不能推出解析正确 |
| `status_rules=` | 本地四态有没有生效（contract 声明了 status 就跳过） | 不能推出状态合理 |
| `blocks_total/checked/verified/unverified` | 总块、可核块、通过块、未通过块 | 未通过不等于错，但必须带 issue |
| `plain=x/y` | 纯文本 dump 连续子串命中数 | 公式与上下标天然命中率低 |
| `bbox=x/y` | 用源词框重建文本的命中数 | 只证明"文字来自这些词"，不证明语义 |
| `cells=x/y` | 多少单元格能在该页找到 | **不能推出归属正确** |
| `order_breaks/bbox_bad/col_switches` | 顺序单调、bbox 在页内、栏切换次数 | 不能推出语义连贯 |

**边界**：`plain` 只证明"这段字在这一页"，`bbox` 只证明"这段字由这些词组成"，两者都不证明"它在正确的栏/行/列"。归属仍需人工按 `order`、`bbox`、`cell_boxes` 复核。

表格结构未恢复时，`diagnostics.table_structure_status` 为 `partial`，不要声称行列已还原。

## 三、异常处置

| 情况 | 检测信号 | 处置 | 必记 |
|---|---|---|---|
| 双栏串栏 | 连续块语义不接 | 改用默认模式或按栏裁剪重取 | `issues: ["column-mix"]` |
| 扫描页 | `probe_pdf` 报 `scan_pages` | 渲染 + OCR；无 OCR 则留占位 + `low` | `issues: ["no-text-layer"]` |
| 加密 | `encrypted: true` | 能读元信息就只交元信息 + `partial` | `status_reason` |
| 表格跨列粘连 | 一行里两列数值 | 渲染核对；无法拆则 `uncertain` | `issues: ["cell-merge"]` |
| 公式符号丢失 | 求和号/上下标消失 | 按编号定位 + 渲染核对 | `issues: ["symbol-loss"]` |
| 超长文档 | 页数超预算 | 先出结构 + 每节 1 块，按任务加深 | `input.coverage` |

## 四、预算纪律

| 时间节点 | 必须完成 | 到点没做完 |
|---|---|---|
| 15% | 骨架 + 判栏 + 清单 | 跳过渲染复核，先落骨架 |
| 50% | 前 1/2 页的按栏重建 + 逐块回链 | 只做已读页，其余标 `not_parsed` |
| 75% | 剩余页 + 章节/表格 + 自检 | 停止扩页，转去收尾 |
| 90% | 产物齐全、校验通过 | 只修校验错误 |

**硬止损**：剩余请求 ≤8 或剩余时间 ≤15% 时冻结范围，交诚实 `partial`，在 `status_reason` 写明停在第几页。

**时间分配建议**（900 秒）：判栏 60 s、按栏重建 300 s、逐块回链 200 s、章节表格 150 s、自检与收尾 120 s、余量 70 s。

## 五、本 Skill 的文件

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口与工作流 |
| `references/parsing-rules.md` | 阅读顺序、表格、公式、OCR 的判定细则 |
| `references/output-schema.md` | block 模型、contract 映射、最小示例 |
| `scripts/extract_blocks.py` | **核心**：逐页判版式、按栏重建顺序、输出带 bbox 的 blocks |
| `scripts/layout.py` | 版式原语：词框读取、栏缝检测、行/段聚类、排序、分类（与 probe 共用） |
| `scripts/probe_pdf.py` | 体检：页数、文本层、扫描页、栏数 |
| `scripts/init_result.py` | 按 contract 生成骨架 |
| `scripts/validate_result.py` | 契约 + 结构 + 逐字 + 单元格自检 |
| `scripts/check_package.py` | 包体合规检查 |
| `scripts/contract_schema.py` | 契约解析与 schema 子集校验（通用引擎） |

## 六、最小调用示例（示意，非正式案例结果）

```bash
python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --out /app/output/result.json
python /skills/weekly-skill/scripts/extract_blocks.py "$PDF" \
  --out /app/work/blocks.json --pages-dir /app/work/pages --diagnostics /app/work/layout_diagnostics.json
# ……步骤 2-4：复核、映射……
python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json \
  --case /input/case.json --pages /app/work/pages --output-dir /app/output
```

示意 block（仅说明字段，不是任何案例的答案）：

```json
{"block_id": "B-0012", "type": "table", "page": 6, "order": 31,
 "number": "Table 2", "caption": "Ablation on the validation split",
 "rows": 3, "cols": 2,
 "cells": [["setting", "F1"], ["w/o X", "79.6"], ["full", "84.2"]],
 "cell_boxes": [[[72,300,300,312],[300,300,540,312]],
                [[72,312,300,324],[300,312,540,324]],
                [[72,324,300,336],[300,324,540,336]]],
 "confidence": "high", "source": "text-layer"}
```
