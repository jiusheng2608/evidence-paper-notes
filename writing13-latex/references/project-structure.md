# 工程结构与主文件判定

## 1. 为什么先判主文件

编译命令作用于一个入口文件。主文件判错会得到"能编译但内容不全"的假成功——最常见的是编了一个只有几行测试内容的 `test.tex`，报告 rc=0，而真正的 `main.tex` 从没被编过。这类错误比编译失败更危险，因为它不会报错。

## 2. 判定规则（按优先级）

1. 含 `\documentclass` 且**未被任何其他 `.tex` 通过 `\input`/`\include`/`\subfile` 引用**的文件 → 主文件候选。
2. 若多个候选（多篇独立文档），按目录深度浅、被 `\input` 引用次数多、文件名含 `main`/`paper`/`ms`/`manuscript` 排序，仍不唯一则**向用户确认**，不要猜。
3. 若无候选（例如只有片段），说明这是"片段"而非工程，标 `partial` 并指出缺少 `\documentclass`。

## 3. 常见工程形态

| 形态 | 特征 | 编译注意 |
|---|---|---|
| 单文件 | 一个 `.tex` 包全部内容 | 最省事，注意 `.bib` 与图片相对路径 |
| 主文件 + `\input` 章节 | `sections/*.tex` | 子文件不要有导言区；路径相对主文件 |
| 主文件 + `\include` | `\include` 会强制分页并生成 `.aux` | `\includeonly` 可能导致交叉引用缺失 |
| 期刊/会议模板 | 含 `.cls`/`.bst`/示例 `.tex` | 必须用模板自带示例的导言区；不要替换 `.cls` |
| 学位论文模板 | `ctexbook` + 多个前置/后置部分 | 中文字体集与页边距强约束；改动前先看模板说明 |

## 4. 引擎选择

| 信号 | 结论 | 理由 |
|---|---|---|
| `\documentclass{ctexart/ctexbook/ctexrep/ctexbeamer}` | `xelatex` | ctex 在 pdfTeX 下中文支持受限 |
| `\usepackage{ctex}` / `xeCJK` / `luatexja` | `xelatex` | 需要 Unicode 引擎 |
| `\usepackage{fontspec}` / `unicode-math` | `xelatex`（或 `lualatex`） | 系统字体加载 |
| 正文含非 ASCII 且无 ctex/xeCJK | `xelatex` + 补 `ctex` | pdfTeX 直接吃 UTF-8 中文会乱码或报错 |
| `\usepackage[utf8]{inputenc}` + `fontenc` 且纯 ASCII | `pdflatex` | pdfTeX 时代写法 |
| 无法判定 | `xelatex` | 对中文更宽容；但必须在记录中写明是默认值而非证据 |

推断结果必须落盘为"推断 + 理由"，不能表述成"模板要求 xelatex"。

## 5. 参考文献工具

| 写法 | 工具 | 轮次 |
|---|---|---|
| `\bibliography{refs}` + `\bibliographystyle{...}` | `bibtex` | 引擎 → bibtex → 引擎 → 引擎 |
| `\addbibresource{refs.bib}` + `\printbibliography` | `biber` | 引擎 → biber → 引擎 → 引擎 |
| 手写 `thebibliography` | 无 | 引擎 ×2 |

`latexmk` 会自动处理这套轮次；手工编译时少一轮就会出现 `??` 或参考文献为空。

## 6. 依赖完整性检查

`detect_project.py` 会输出：

- `missing_graphics`：`\includegraphics` 目标在 `.pdf/.png/.jpg/.jpeg/.eps` 下都找不到 → 一定是 `File not found` 的前兆；
- `missing_inputs`：`\input`/`\include` 目标缺失 → 会得到 `File 'x.tex' not found`；
- `bibliographies[].exists=false` → 会得到空参考文献而不是报错，属于"静默失败"，必须主动报告。

**静默失败清单**（编译 rc=0 但结果错）：

1. `.bib` 不存在或条目 key 不匹配 → 参考文献为空；
2. `\ref` 指向不存在的 label → 正文显示 `??`，只是 warning；
3. 图片路径写错但被 `draft` 模式吞掉 → 出现空框；
4. 字体缺字 → `Missing character`，PDF 里是空白而不是报错；
5. `\includeonly` 未包含某章 → 该章静默消失。
