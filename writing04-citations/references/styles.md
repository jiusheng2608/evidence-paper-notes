# 目标规范字段映射与渲染规则

## 1. GB/T 7714-2015（顺序编码制）

### 1.1 文献类型标识

| 类型 | 标识 | BibTeX type |
|---|---|---|
| 期刊论文 | `[J]` | article |
| 专著 | `[M]` | book / manual |
| 论文集、会议录 | `[C]` | proceedings |
| 论文集析出 | `[A]`（`//` 引出源文献） | incollection |
| 会议论文 | `[C]`（`//` 引出论文集） | inproceedings |
| 学位论文 | `[D]` | phdthesis / mastersthesis |
| 报告 | `[R]` | techreport |
| 标准 | `[S]` | standard |
| 专利 | `[P]` | patent |
| 报纸 | `[N]` | newspaper |
| 电子资源 | `[EB/OL]` | online |

**带 DOI 或 URL 时**：`[J]/[M]/[C]/[D]` 追加 `/OL`（如 `[J/OL]`）。
依据：TeX Live `gbt7714-numerical.bst` 的行为，已用 `bibtex + xelatex` 实测一致。

### 1.2 字段顺序

- 期刊：`作者. 题名[J]. 刊名, 年, 卷(期): 起止页. DOI: xxx.`
- 专著：`作者. 书名[M]. 版本. 出版地: 出版者, 年: 页码.`
- 会议：`作者. 题名[C]//论文集名. 出版地: 出版者, 年: 页码.`
- 学位：`作者. 题名[D]. 出版地: 学校, 年.`
- 电子：`作者. 题名[EB/OL]. 年[引用日期]. URL.`

### 1.3 作者

- ≤3 人全列；>3 人列前 3，后加 `, et al`（中文 `，等`）。
- 西文：姓全大写 + 名缩写（不加点），如 `SMITH J A`。
- 中文：`张三, 李四`。
- 未知作者：输出 `[缺失:author]`，不编造。

### 1.4 标点

统一半角 `.` `,` `:` `//`，与国标示例一致。若目标期刊要求全角，需后处理（本工具不擅自替换）。

## 2. APA 7

- 期刊：`Author, A. A., & Author, B. B. (2020). Title of article. Journal Name, 12(3), 45–67. https://doi.org/xxx`
- 专著：`Author, A. A. (2020). Title of book (2nd ed.). Publisher.`
- 章节：`Author, A. A. (2020). Title of chapter. In E. Editor (Ed.), Title of book (pp. 45–67). Publisher.`
- 会议：`Author, A. A. (2020). Title [Paper presentation]. Conference Name.`
- 学位：`Author, A. A. (2020). Title [Doctoral dissertation, Institution].`
- 作者：≤20 人全列，`&` 连接最后一位；缩写带点，逗号分隔。
- 页码用 en dash `–`；题名仅首词与专名大写（本工具保留原题名大小写，不擅自改）。

## 3. 交换格式

| 目标 | 用途 | 关键映射 |
|---|---|---|
| BibTeX | LaTeX 投稿 | 全字段保留，字段顺序标准化 |
| RIS | EndNote / CNKI / 多数文献管理软件 | `TY` 类型、`AU` 每行一位作者、`SP/EP` 拆页码、`DO` DOI |
| CSL-JSON | Zotero / citeproc / Pandoc | `container-title`、`issued.date-parts`、`page` 用 en dash |

## 4. 与官方样式包的差异（如实记录）

- `gbt7714-numerical.bst` 会在条目中插入 `\allowbreak`，本工具纯文本渲染无此控制符。
- bst 对中文条目会调用 `ctex` 的标点处理，本工具输出半角。
- 因此：**要投稿的 .bib 交给 LaTeX 编译时以 bst 结果为准**；本工具的渲染用于快速核对与人读。
