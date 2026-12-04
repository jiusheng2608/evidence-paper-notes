---
name: citation-consistency-kit
description: >
  参考文献与引用管理 Skill。用于把一份真实稿件和一份真实文献库整理成"可继续编辑的稿件 +
  同步的文献表 + 可逐条回溯的证据"。覆盖正文引用定位、正文—文献双向一致性核验、编号重排与
  交叉引用同步、文献去重归并、BibTeX/RIS/CSL-JSON 互转与 GB/T 7714-2015 / APA 7 渲染、
  条目字段完整性与可疑点检查。当任务涉及 citation、reference、bibliography、参考文献、
  引用编号、文献去重、格式转换、GB/T 7714、APA、BibTeX、RIS、EndNote、正文与文献表对不上
  时使用。纯标准库实现，离线可跑，不联网补全元数据。
license: 仅用于本赛事提交与本地复现
---

# 参考文献与引用管理（citation-consistency-kit）

## 0. 这个 Skill 解决什么

一份稿子交出去之前，参考文献通常有四类问题，本 Skill 逐类给出**可机检、可回溯**的结论：

| 问题 | 表现 | 本 Skill 的处理 |
|---|---|---|
| 挂得不对 | 引用堆在整段末尾、落在图表注里、一句多引没合并 | 逐条记录引用位置、所在句、段落关系，标出可疑位置（需人工确认） |
| 编不顺 | 插删条目后正文编号与文末列表不同步、跳号、重号 | 按首次引用顺序重排，生成旧→新映射，同步改写正文标记 |
| 收不净 | 同一文献中英文题名/预印本/正式版/不同库导出重复 | 分桶比对 + 可解释判据，自动合并强证据，弱证据只提示 |
| 对不上 | 正文引了但列表没有、列表有但正文没引、DOI 非法、字段缺失 | 双向核验 + 字段级检查，逐条给出代码、位置、建议 |

**它不做什么**：不判断"这个论断在学术上是否成立"，不联网检索论文元数据，不代写正文，
不生成"看起来合理"的假条目。凡是无法离线确认的，一律标为需人工确认并说明原因。

## 1. 何时用 / 不用

**用**：稿件 + 文献库需要对齐；投稿前参考文献自查；格式从 BibTeX 转 GB/T 7714 或 APA；
一个文献库混了多个数据库导出需要去重；需要交付"改了什么、依据是什么"的审计材料。

**不用**：需要从零写引言/方法章节（属写作任务）；需要联网核验 DOI 是否真实存在（本 Skill
只做格式与内部一致性检查，联网核验需外部工具且必须由使用者显式授权）。

## 2. 快速开始

```bash
# 0) 看清运行时到底给了什么（只读，不改文件）
python3 /skills/weekly-skill/scripts/citekit.py inspect --input /input

# 1) 一条命令跑完整流水线（推荐）
python3 /skills/weekly-skill/scripts/citekit.py run --input /input --out /app/output

# 2) 只做一致性检查（不改稿，只要问题清单）
python3 /skills/weekly-skill/scripts/citekit.py check --manuscript /input/manuscript.md --bib /input/refs.bib

# 3) 只要格式转换
python3 /skills/weekly-skill/scripts/citekit.py convert --input /input/refs.bib --to gbt7714

# 4) 内置自检（75+ 断言，确认环境里能跑）
python3 /skills/weekly-skill/scripts/citekit.py selftest
```

`run` 的退出码是**稳定契约**，自动化流程可直接依赖：

| 退出码 | 对应 `status` | 含义 | 产物 |
|---|---|---|---|
| `0` | `ok` | 无 error、无降级 | 已生成 |
| `2` | `partial` | 有 error 级问题，或已知降级（编码异常 / 列表与文献库对不上 / `.bib` 语法损坏） | **仍已生成**，`limits`/`issues` 说明缺陷 |
| `3` | `failed` | 输入不可用（无稿件 / 稿件为空 / 文件不存在 / 目录不存在） | 不产出假结果，`limits` 写明原因 |
| `4` | — | 仅 `selftest` 用：内置断言失败 | — |

`check` / `convert` / `dedupe` 同样用 `0` 成功、`3` 输入不可用、`2` 检出 error。

## 3. 运行契约

| 项 | 约定 |
|---|---|
| 输入 | `/input/case.json`（含 `output_contract` 与 `case_id`）、`/input/task.md`、稿件与文献库文件 |
| 中间产物 | `/app/work`（可随意丢弃） |
| 交付产物 | `/app/output/*`，其中 `result.json` 必须带 `case_id` 且覆盖 `output_contract` 全部字段 |
| 依赖 | Python 3.8+ 标准库；`pypdf` 可选（仅 PDF 输入）；无第三方必需依赖 |
| 联网 | **默认不联网**。DOI/元数据核验只做格式与内部一致性，不做外部检索 |
| 预算 | 0～2 次模型请求即可完成一案（流水线是确定性的，模型只用于解读报告） |
| 包体 | 文本文件 < 50 个、单个 < 500KB、合计 < 2MB，无符号链接 |
| 资源清单 | 题面提到 `environment/resources.yaml` 作为资源入口；本 Skill **不依赖**该文件（零外部资源），若评测要求提供，可按"无附加资源"声明 |
| 容器 | 本 Skill 只要求 Python 3.8+ 标准库；**不需要** GPU、不需要联网、不需要 TeX（TeX 仅用于本地验证） |

## 4. 工作流（6 步，全部可复现）

### 步骤 0：读实际输入，不猜字段

```bash
python3 /skills/weekly-skill/scripts/citekit.py inspect --input /input
```

产出：文件清单、`case_id`、`output_contract` 的键与类型。
**硬规则**：`output_contract` 的键名事先未知，禁止假设 `citations` / `issues` 一定存在；
映射由 `scripts/ck_contract.py` 在运行时完成，未命中的键显式置 `null` 并写入 `_contract_map`。

### 步骤 1：定位正文引用

支持四种标记：LaTeX `\cite/\citep/\citet/\parencite[p.~3]{k}`、数字制 `[1] [2,3] [4–6]`、
上标 `^{[1]}`、作者-年份 `(Smith, 2020)` / `Smith et al. (2020)` / `（张三，2021）`、
脚注 `[^key]`。

每条引用记录：原始标记、行号、字符区间、所在句、是否解析到具体条目。
**先切掉文末参考文献段再抽引用**，否则列表里的 `[1]` 会被误当成正文引用。

### 步骤 2：解析文献库并规范化（只用于比较）

- BibTeX：支持 `{}`/`()` 定界、`@string` 宏、`#` 拼接、嵌套花括号、`@comment`。
- 也接受 RIS、CSL-JSON，或从稿件文末列表反解析（后者字段保真度低，会写进 `uncertainty`）。
- 规范化只作用于**比较键**（DOI 小写、题名去标点/花括号、页码统一短横、作者取姓）；
  **原始值一律保留**，`references_normalized.bib` 里改动的字段会在报告中列出。

### 步骤 3：去重归并（可解释，不静默）

判据见 `references/dedupe-policy.md`。要点：

- DOI 相同 → 合并；**两个不同的非空 DOI → 绝不合并**，标冲突。
- 题名规范化后相同 + 作者重合 → 合并。
- 预印本 vs 正式版 → **只提示不合并**（版本不同，年份/载体/页码都会变）。
- 作者相同但题名差异大 → 判为不同文献，并提示作者-年份制需要 a/b 后缀。

每组合并都输出：合并了哪些键、依据哪几个字段、字段冲突时保留谁/丢弃谁。

### 步骤 4：双向核验 + 编号重排

**顺序硬约束**：先去重，再校验，最后重排。校验对象必须是"最终交付的那份列表"，
否则去重合并后原稿编号会指向已合并掉的条目，正文与列表再次不同步。

**编号对应硬约束**：正文里的 `[n]` 指的是**稿件文末那张列表**的第 n 条，不是 `.bib` 的行序。
两者条数或顺序不同时必须：

- 能逐条对齐（DOI 优先、题名相似度 ≥0.88 兜底）→ 按稿件列表解析，位置有差异时报
  `LIST_BIB_ORDER_MISMATCH`（warn，`needs_human`）；
- 无法对齐（条数不符 / 有条目认不出）→ **保留原始编号、不重排、不重排列表**，
  报 `LIST_BIB_ALIGN_FAILED`，`status=partial`、退出码 `2`；
- **任何情况下都不按 `.bib` 顺序静默重编号**。

实现见 `references/workflow.md` 第 2.5 节。该顺序由开发期的不变量测试保证
（数字制重排后正文最大编号必须等于交付条目数），不变量测试属开发侧材料，不随包分发。

检查项见 `references/issue-codes.md`，核心四类：

1. 正文引用了不存在的条目（`CITE_UNRESOLVED` / `NUMBER_OUT_OF_RANGE`）
2. 条目未被正文引用（`LIST_ORPHAN`）
3. 编号不连续/重复/超范围（`NUMBER_GAP` / `NUMBER_DUPLICATE` / `NUMBER_OUT_OF_RANGE`）
4. 引用制混用、作者-年份歧义（`STYLE_MIXED` / `AY_AMBIGUOUS`）

数字制下按**首次引用顺序**重排，输出 `旧编号→新编号` 映射与逐处正文改写记录，
写入完整的 `*_revised.md`（正文与更新后的文献表），即使编号无需改动也交付可编辑稿件。存在无法解析的编号时**不重排**（避免把错误放大）。非 Markdown 输入转成 Markdown 时须人工复核版式。

### 步骤 5：渲染目标格式

- GB/T 7714-2015：`[J]/[M]/[C]/[D]/[R]/[S]/[P]/[N]/[EB/OL]` 类型标识；带 DOI 时用 `[J/OL]`
  （与 TeX Live `gbt7714-numerical.bst` 行为一致，已用真实 `bibtex + xelatex` 编译验证）。
- APA 7：作者、年份、题名、载体、卷(期)、页码、DOI 链接。
- 同时输出 RIS 与 CSL-JSON，便于 EndNote / Zotero / citeproc 接手。
- 缺字段时输出 `[缺失:字段名]` 占位，**不猜、不补造**。

### 步骤 6：组装结果与报告

产物清单（写入 `/app/output`）：

| 文件 | 内容 |
|---|---|
| `result.json` | 契约字段 + `case_id`；允许额外字段时附 `_contract_map`（映射依据）与 `_extra`。状态枚举只作同类或降级映射，无法安全映射时写 `null` 并在审计中说明，绝不把失败映射成成功 |
| `report.md` | 人类可读：引用定位表、双向一致性、去重依据、编号映射、问题清单、来源与限制 |
| `references_normalized.bib` | 规范化、去重、按引用顺序排列的文献库 |
| `references_formatted.md` | 目标规范渲染结果 |
| `references.ris` / `references.csl.json` | 交换格式 |
| `*_revised.md` | 完整可编辑稿件，正文与更新后的文献表；每次有效稿件输入都生成 |

## 5. 结果 JSON 的形状

```json
{
  "case_id": "<从 case.json 读取，必填>",
  "status": "ok | partial | failed",
  "issues": [{"code": "...", "severity": "error|warn|info", "message": "...",
              "evidence": {"file": "...", "line": 12, "raw": "..."},
              "suggestion": "...", "needs_human": true}],
  "citations": [{"line": 7, "raw": "[2,3]", "resolved_key": "lee2020,wang2020",
                 "sentence": "...", "unresolved": false}],
  "reference_list": [{"key": "...", "type": "article", "fields": {...}}],
  "dedupe": {"stats": {...}, "clusters": [...], "decisions": [...]},
  "changes": [{"line": 7, "before": "[3]", "after": "[1]"}],
  "sources": [{"path": "...", "role": "...", "sha256": "..."}],
  "uncertainty": ["..."],
  "limits": ["..."],
  "artifacts": ["..."],
  "_contract_map": {"mapped": [...], "unmapped": [...]},
  "_extra": {"契约里没有、但不应丢掉的内部结果"}
}
```

映射规则与未命中处理见 `references/output-contract.md`。

## 6. 异常与降级（必须如实说明，不许假装成功）

| 情况 | 行为 |
|---|---|
| 找不到稿件 | `status=failed`，`limits` 写明"未找到可解析稿件"，不产出假结果 |
| 只有文末列表、没有 .bib | 反解析条目并降级，`uncertainty` 注明"字段保真度低" |
| .docx | 用 zip+xml 提取段落（不依赖 python-docx） |
| .pdf | 有 `pypdf` 则提取文本；无则 `limits` 写明"未能提取 PDF 文本" |
| 引用解析不到 | 记 `CITE_UNRESOLVED`（error），`needs_human=true`，不补造条目 |
| 编号越界 | 记 `NUMBER_OUT_OF_RANGE`，**跳过重排**，保留原文 |
| 字段冲突 | 保留主条目值，冲突值进 `dedupe.clusters[].conflicts` 留档 |
| `output_contract` 有未知键 | 置 `null` + `_contract_map.unmapped`，不臆造内容 |
| 目标规范无专用渲染器 | 回退 GB/T 7714 并在 `uncertainty` 写明 |

## 7. 已知限制（写进报告，不隐藏）

1. **不联网**：DOI 只校验格式（`10.xxxx/...`），不验证是否真实存在；条目真伪需外部检索。
2. **论断级匹配只能提示**：本 Skill 给出"引用所在句 + 所引文献题名"，并标出"引用在段落末尾
   /在图表注里/相邻标记可合并"等可机检信号；"这句话是否真的被该文献支持"需人判断。
3. **作者-年份匹配是模糊匹配**：同名不同人、缩写歧义会落到 `needs_human`。
4. **中英文混排标点**：GB/T 7714 渲染统一用半角标点（与国标示例一致）；若期刊要求全角，需后处理。
5. **PDF 提取质量取决于 pypdf**：扫描件无文本层时只能报"未能提取"。

## 8. 自检与证据

```bash
python3 /skills/weekly-skill/scripts/citekit.py selftest        # 76 条断言
```

自检覆盖：BibTeX 解析（宏/嵌套/两种定界）、三种格式互转、四类引用标记定位、
去重判据（含"不许误合并"反例）、编号重排、GB/T 与 APA 渲染、契约映射、负向用例。

## 9. 文件结构

```
SKILL.md
scripts/
  citekit.py      CLI 入口（inspect / run / check / convert / dedupe / selftest）
  ck_io.py        输入发现、docx/pdf 文本提取、case.json 与 output_contract 解析
  ck_bib.py       BibTeX 解析/序列化、RIS、CSL-JSON 互转
  ck_text.py      引用定位、文末列表解析、编号重写
  ck_norm.py      DOI/题名/作者/页码规范化与相似度
  ck_dedupe.py    分桶 + 可解释合并
  ck_styles.py    GB/T 7714-2015、APA 7 渲染
  ck_verify.py    双向一致性、字段检查、编号规划
  ck_contract.py  output_contract 映射与轻量校验
  ck_report.py    Markdown 报告
  selftest.py     内置断言
references/
  workflow.md  styles.md  dedupe-policy.md  issue-codes.md
  output-contract.md  failure-modes.md
examples/
  example-input/  最小调用示例（自造，非官方案例）
  example-output/ 示意输出（标注为示例）
```

## 10. 版本与维护

- 版本 0.4.0（第 04 轮：冻结候选包——编号对应硬约束、编码异常整批撤引用结论、退出码契约化）。改动记录见本文件末尾变更表。
- 新增检查项时：先加 `ck_verify` 的 issue code，再补 `references/issue-codes.md`，最后补
  `selftest.py` 断言——三者必须同步，否则视为未完成。

| 版本 | 变更 |
|---|---|
| 0.1.0 | 首版：引用定位、双向核验、去重、编号重排、GB/T 7714 与 APA 渲染、契约映射 |
| 0.4.0 | 编号对应硬约束（对齐失败即保留原编号 + `LIST_BIB_ALIGN_FAILED`）；编码异常时撤掉引用层结论（`CITATION_CHECKS_SKIPPED`）；`partial` 统一退出码 2；新增降级判定（编码/列表不符/.bib 损坏）；清理未使用 import |
| 0.3.0 | 冷启动审计修正：failed 退出码 3、五个稳定键无条件落顶层、编码异常与 .bib 语法损坏显式报码、按稿件文末列表对齐印刷编号（LIST_BIB_ORDER_MISMATCH） |
| 0.2.0 | 修正"先校验后去重"导致的编号与列表不同步；契约键冲突裁决（issues > citations、deduplicated_references → reference_list）；新增 `duplicate_scan` 与 `MERGE_APPLIED` 留痕；`result.json` 不再无条件内嵌整份报告 |
