# 00 输入勘察

## 1. 两个入口，两种权威

| 文件 | 权威范围 | 冲突时 |
|---|---|---|
| `/input/case.json` | 材料清单、案例标识、`output_contract` | 字段名以它为准 |
| `/input/task.md` | 体裁、语言、篇幅、受众、引用格式、特殊禁止项 | **任务约束以它为准** |

`task.md` 优先。若 `task.md` 说"只写 400 词"，而 `case.json` 的 contract 里有个 `long_form` 字段，就按 400 词写，字段照填。

## 2. case.json 解析顺序

1. `case_id`：依次尝试 `case_id` / `caseId` / `caseID` / `id` / `case` / `name` / `slug`，再看 `case.{id,name}`。都没有就报 `CASE_ID_MISSING`，用文件名占位，**不要编一个像样的 ID**。
2. `output_contract`：依次尝试 `output_contract` / `outputContract` / `output_schema` / `result_contract` / `outputs` / `expected_outputs`，再看 `case.*`。取到 dict 就用它的键名；取到 list 就当成字段名列表。
3. 材料路径：遍历整个 JSON 的所有字符串值，凡后缀属于 `.pdf .md .txt .json .tex .csv .docx .markdown .bib` 且文件存在，即为材料。**不信任键名**——`"title": "study.pdf"` 也可能真是文件。

## 3. 材料识别的三条硬规则

1. **不看标签看内容**。`"type": "abstract"` 不保证文件里只有摘要；一律实际抽文本。
2. **`task.md` 不是材料**。它是指令文件，抽取时会排除，否则它的"请写引言"会变成证据单元。
3. **PDF 没有答案层**。契约明说 `PDF parsing receives the actual PDF without a pre-extracted answer layer`。任何"从文件名推断主题"的做法都违反这条。

## 4. task.md 必须提取的 8 项

逐项在 task.md 里找，找不到就记入 `limits`，不要默认成"没有要求"：

| # | 项 | 典型表述 | 缺失时 |
|---|---|---|---|
| 1 | 体裁 | 期刊论文 / 学位论文 / 基金申请 / 综述 | 按期刊论文 |
| 2 | 语言 | 中文 / English / 双语 | 跟随材料语言 |
| 3 | 篇幅 | 字数、段数、页数 | 800–1200 词（中）/ 600–900（英） |
| 4 | 受众 | 领域专家 / 跨学科 / 审稿人 | 领域专家 |
| 5 | 引用格式 | author-year / numeric / `\cite{}` / GB/T 7714 | author-year |
| 6 | 章节范围 | 只要引言 / 引言+相关工作 / 是否含摘要 | 引言+相关工作 |
| 7 | 禁止项 | 不得引用某类文献、不得出现某表述 | 无 |
| 8 | 特殊要求 | 必须覆盖某条路线、必须提到某工作 | 无 |

## 5. 材料不足时的四档降级

| 材料状况 | 能做什么 | 输出标记 |
|---|---|---|
| 全文 + 参考文献 | 完整四段 + 引用核验 | `status=ok` |
| 全文，无参考文献表 | 四段可写，引用只能"材料内互证" | `partial` + `limits` |
| 只有摘要 | 背景/空白/贡献可写，相关工作只能点到 | `partial` + 缩短篇幅 |
| 无可用文本 | 什么都不写 | `blocked` + `limits` |

**只有摘要时不要硬撑相关工作**：摘要里通常没有对比对象，硬写必然变成编造。
