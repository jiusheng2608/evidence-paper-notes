# 编译错误分类与修复策略

## 0. 读日志的顺序

1. **最后一行**先看：`! Emergency stop` / `no output PDF file produced` 说明没出 PDF；若显示 `Output written on ... (N pages)` 则已出 PDF，剩余多为 warning。
2. **第一个 `!`** 才是根因；后续 `!` 多为级联。
3. `-file-line-error` 让首行带 `文件:行号`，没有该选项时只能靠 `l.N` 标记定位。

## 1. 致命错误分类

| 类别 | 日志特征 | 根因 | 修复 |
|---|---|---|---|
| `missing_package` | `! LaTeX Error: File 'xxx.sty' not found.` | 未安装 / 名字错 / TEXMF 路径不含 | `kpsewhich xxx.sty` 确认；装包或换等价宏包 |
| `missing_class` | `File 'xxx.cls' not found` | 模板类文件缺失 | 向用户索取 `.cls`；**不要**伪造模板 |
| `missing_font` | `Package fontspec Error: The font "X" cannot be found` | 字体名不存在或字重拼错 | 列真实字体名；或用 `ctex` 的 `fontset=` 预设 |
| `undefined_control_sequence` | `! Undefined control sequence.` | 宏包未加载 / 拼写错 / 命令作用域不对 | 看 `l.N` 上文的命令名，补 `\usepackage` |
| `unbalanced_braces` | `Runaway argument?` / `File ended while scanning use of` | `{` 未闭合，吞掉后续全部内容 | 从该命令回溯配平；优先查 `\newcommand`、`\caption{}` |
| `math_or_syntax` | `Missing $ inserted` / `Missing number, treated as zero` | 数学环境外用了 `_`/`^`，或长度参数非数字 | 补 `$...$`；长度写成 `2cm` 而非 `2` |
| `environment_mismatch` | `\begin{X} on input line N ended by \end{Y}` | 环境名错配或环境未定义 | 核对配对；确认环境由哪个宏包提供 |
| `missing_file` | `File 'fig/a.pdf' not found` | 相对路径/扩展名/大小写 | 用 `\graphicspath{{fig/}}`；扩展名可省但目录不可省 |
| `structure_error` | `Can be used only in preamble` / `Two \documentclass` | 导言区命令写进正文 | 命令移回 `\begin{document}` 前 |
| `list_error` | `Something's wrong--perhaps a missing \item` | `\item` 在列表外，或 `\begin{itemize}` 未闭合 | 核对列表结构 |
| `resource_limit` | `TeX capacity exceeded` | 递归宏 / 超大表格 / 深层嵌套 | 拆表拆文件；不要盲目调 `main_memory` |
| `package_error` | `Package xxx Error: ...` | 宏包自身参数不合法 | 按宏包文档改选项，日志里通常写了允许值 |
| `cjk_encoding` | `Unicode character 未 (U+672A) not set up for use with LaTeX` | 用 pdfLaTeX 直接处理中文/中文标点 | 换 `xelatex` + `ctex`；**不要**逐字替换成 `\char` 或删字 |
| `emergency_stop` | `! Emergency stop.` | TeX 放弃编译（上游未闭合参数、缺 `\end{document}`、连续错误） | 不是根因；回到它之前的第一条真实错误 |

## 2. 级联识别

一个 `!` 之后短时间内出现大量 `!`，且报错位置集中在同一区域 → 只修第一个。判据：

- 首个错误修复后重编译，错误数显著下降 → 其余为级联；
- 错误位置跨章节、类别不同 → 多为独立故障，逐个修。

**不要**按"错误条数"批量改。改一处、编一次、看计数，是可归因的最低成本。

### 2.1 两种折叠规则（`parse_log.py` 已实现）

| 机制 | 触发 | 输出 | 目的 |
|---|---|---|---|
| `cascade_suspected` | 错误 ≥5 条且同类占比 ≥60% | 布尔 + 理由（"N 条中 M 条同属 X"） | 识别"一个根因刷屏"，如 87 条 unicode 错误 |
| `folded_after_emergency` | 出现 `! Emergency stop` 之后仍有 `!` 行 | 折叠计数 | 中止后的报错是同一次崩溃的噪声，逐条列出只会误导 |

区别：前者是**同类错误的统计判断**，后者是**时间顺序上的截断**。两者可同时成立。

## 3. 非致命但影响交付质量

| 现象 | 日志 | 危害 | 处置 |
|---|---|---|---|
| 交叉引用未解析 | `LaTeX Warning: Reference 'x' undefined` | 正文出现 `??` | 补 `\label` 或多编一轮；`\ref` 不能换成手写数字 |
| 文献引用未解析 | `Citation 'x' undefined` | 显示 `[?]` | 检查 `.bib` key 与 `\cite`；跑 bibtex/biber 后再编两轮 |
| 溢出 | `Overfull \hbox (12.3pt too wide)` | 文字出界被裁 | 调列宽（`tabularx`/`p{}`）、改断行；**不要**用 `\tiny` 或 `\sloppy` 掩盖 |
| 缺字 | `Missing character: There is no 〇 in font ...` | PDF 中该字为空白 | 换字体或加 fallback；中文生僻字常见 |
| 字体替换 | `Font shape ... not available` | 字形回退，版式偏移 | 明确声明字重/字形或换字体族 |
| 需要重跑 | `Rerun to get cross-references right` | 编号过期 | 再编一轮，直到该提示消失 |

## 4. 表格与浮动体专项

| 问题 | 定位 | 修复 |
|---|---|---|
| 宽表溢出 | `Overfull \hbox` 落在 table 行号 | `tabularx` + `X` 列；或 `\resizebox`（仅当缩放后字号仍可读） |
| 跨页宽表 | 表格被截断 | `longtable` + `\endhead`；三线表用 `booktabs` 的 `\toprule/\midrule/\bottomrule` |
| 浮动体跑位 | 图出现在无关章节 | `[htbp]` + `\usepackage{placeins}` 的 `\FloatBarrier`；不要用 `[H]` 硬钉造成大片空白 |
| 表注与表分离 | `threeparttable` 未包住 | 把 `tablenotes` 放进 `threeparttable` 环境内 |

## 5. 公式专项

| 问题 | 修复 |
|---|---|
| 多行不对齐 | `align` + `&` 对齐点放在关系符前 |
| 编号被吞 | `align*` 无编号；需要编号用 `align` 或 `\tag` |
| 单位正体 | `siunitx` 的 `\SI{}{}` / `\unit{}`，不要手打斜体单位 |
| 变量正斜体 | 变量斜体、函数名与单位正体；`\mathrm{}`/`\operatorname{}` |
| 公式超宽 | `split`/`multline` 拆行，不要整体缩小字号 |

## 6. 中文专项

| 现象 | 原因 | 修复 |
|---|---|---|
| 乱码 | pdfLaTeX 直读 UTF-8 中文 | 换 `xelatex` + `ctex` |
| 缺字方框 | 字体不含该字 | 换字体集（`fontset=fandol` 覆盖面较广）或加 fallback |
| 中英混排间距异常 | 未用 `ctex` 的自动间距 | 用 `ctex` 文档类；不要手工插空格 |
| 首行缩进/行距不符模板 | `ctex` 选项与模板冲突 | 以模板 `.cls` 的设定为准，不覆盖 |

## 7. 修复记录格式

每处改动记一条：

```json
{
  "file": "sections/method.tex",
  "line": 42,
  "before": "\\ref{fig:flow}",
  "after": "\\ref{fig:pipeline}",
  "reason": "label 实际定义为 fig:pipeline，原引用指向不存在的 label，导致 ??",
  "evidence": "main.log: LaTeX Warning: Reference `fig:flow' undefined on input line 42"
}
```

没有 `evidence` 的改动视为猜测，不得写入交付说明。
