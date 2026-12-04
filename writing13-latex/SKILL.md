---
name: latex-build-doctor
description: 定位并修复 LaTeX 工程编译问题，交付可编译、可复核、可复现的 .tex 成果。当输入包含 .tex/.bib/模板工程、需要编译出 PDF、需要按模板适配、需要定位"编译不过/引用显示 ??/表格溢出/中文乱码/缺字体"等具体故障，或需要给出可重复的编译记录与结构化结果时使用。触发词：LaTeX、编译报错、xelatex、pdflatex、latexmk、模板适配、公式对齐、三线表、参考文献不显示、交叉引用问号、Overfull、缺字体。
---

# LaTeX 写作与编译

## 这个 Skill 解决什么问题

不是"帮你写一段 LaTeX"，而是**把一份已有（或半成品）LaTeX 工程带到能编译、能复核、能被别人复现的状态**，并把每一处改动和判断留下证据。

四个硬标准，缺一不算完成：

| 标准 | 判定方式 | 本 Skill 的做法 |
|---|---|---|
| 编译得通 | 指定引擎下退出码为 0，且产出 PDF | `build.py` 记录命令、引擎、轮次、rc、耗时、完整日志 |
| 改得对 | 公式/编号/引用/表格数值与原文意图一致 | 只做定位明确的改动，逐处记录 before/after 与依据 |
| 交得可用 | 交付 `.tex` 源码 + 可编译工程，不是截图或片段 | `verify_pdf.py` 抽文本、查占位符、渲染页面供核验 |
| 复现得了 | 他人按记录能得同一份产物 | 记录发行版、宏包、字体、命令、轮次；不写本机绝对路径 |

## 触发条件

满足任一条即应使用：

- 输入目录含 `.tex`、`.bib`、`.cls`、`.sty`，或题目要求产出 LaTeX 稿件/编译 PDF；
- 编译失败，需要把"第一条报错"变成"根因 + 文件:行号 + 修法"；
- PDF 能出但质量不对：`??`、参考文献不显示、表格溢出、公式错位、中文缺字、页码错乱；
- 要求把稿件迁入指定模板并保持版式合规；
- 要求说明编译环境以便他人复现。

不适用：纯文本写作、纯 Markdown、无需编译的排版建议。

## 输入

| 输入 | 必需 | 说明 |
|---|---|---|
| 工程目录 | 否 | 有现成工程时从 `/input` 复制到 `/app/work/project`；纯任务说明时在工作区创建工程 |
| 主文件 | 否 | 未指定时由 `detect_project.py` 判定 |
| 引擎 | 否 | 未指定时按文档类与宏包推断，推断理由必须落盘 |
| 模板/版式要求 | 否 | 来自题面或 `task.md`；有则作为合规检查项 |
| 官方 contract | 否 | `/input/case.json`；按 `output_contract` 声明的字段与类型生成结果 |

## 输出

- `/app/output/project/` 下可继续编辑的 `.tex` 工程及其必要 `.bib`、图片和模板文件；保留相对结构；
- `build/` 下的 `detect.json`、`assets.json`、`build.json`、`build/logs/*.log`、`parse.json`、`verify/verify.json`、渲染 PNG；
- `result.json`：按官方 contract 映射的状态、编译记录、诊断与产物；严格契约不加入未声明字段；
- `status` 取 `success` / `partial` / `failed`，语义见 `references/output-schema.md`。

## 运行闭环

```
实际输入 → 先读 case.json、task.md 和文件清单，将工程复制到 /app/work/project；无主文件则按材料创建 main.tex
  → 1 识别工程结构（主文件、引擎、bib 工具、缺失依赖）   detect_project.py
  → 2 编译前资源核查（缺 .bib / 图片 / 子文件，一次报全）  check_assets.py
  → 3 首次编译（干净命令，非交互，记录 rc 与全量日志）    build.py
  → 4 解析日志（首个致命错误 + 级联分离 + 溢出/未解析引用） parse_log.py
  → 5 修复（一次只改一类问题，改完立刻重编译）
  → 6 重复 3–5，直到 rc=0 且无阻塞项
  → 7 产物核验（页数、文本、占位符、渲染）               verify_pdf.py
  → 8 生成结构化结果（官方 contract 原样保留）           emit_result.py
```

### 第 1 步：识别工程

不要直接修改 `/input`。先在 `/app/work/project` 建立工作副本；如果输入只有事实底稿和写作任务，没有 `.tex`，依据真实材料和指定模板创建最小 `main.tex`，并把材料不足之处列入不确定性。不要把示例论文当作正式答案。

```bash
python3 scripts/detect_project.py <工程目录> --json-out build/detect.json
```

重点看 `main_candidates`、`missing_graphics`、`missing_inputs`、`bibliographies`、`engine_recommendation`。**主文件判错会让后面所有结论作废**，先确认再编译。

### 第 2 步：编译前资源核查

```bash
python3 scripts/check_assets.py <工程目录> --main main.tex --json-out build/assets.json
```

退出码 0 = 资源齐全，1 = 有缺失，2 = 目录无效。

**为什么必须单独做**：编译器在第一个缺失图片处就中止，永远不会走到参考文献那一步，缺 `.bib` 这类"静默失败"会被完全掩盖。此脚本一次性报全 graphics / input / bibliography 三类缺失，并说明各自后果。

### 第 3 步：编译

```bash
python3 scripts/build.py --root <工程目录> --main main.tex --outdir build
```

默认优先 `latexmk`，缺失时退化为手工多轮（默认 3 轮）。`-interaction=nonstopmode -file-line-error` 是必须的：前者避免编译卡在交互提示，后者让日志带 `文件:行号`。

手工多轮会在第 1 轮后自动插入文献工具：检测到 `\bibliography` 跑 `bibtex`，检测到 `\addbibresource` 跑 `biber`，随后继续引擎轮次。

**回退机制**：若 `latexmk` 因工作目录含非 ASCII 字符而无法创建 `.aux`（Windows + perl 常见），自动回退到显式多轮，并在 `build.json` 的 `fallback` 字段记录原因。回退不是静默的。

### 第 4 步：解析

```bash
python3 scripts/parse_log.py build/logs/main.log --json-out build/parse.json
```

先看 `fatal[0]`：它决定先修什么。`category_counts` 告诉你这是"一个错引发一片"还是"多处独立故障"。**级联错误不单独修**。

两类级联已在解析层处理：

- `cascade_suspected`：同类错误占比 ≥60% 且 ≥5 条 → 单根因，只修首条；
- `folded_after_emergency`：`! Emergency stop` 之后的 `!` 行只计数不逐条列出——它们同属一次中止，不是新故障。

`emergency_stop` 本身**不是根因**，它只是"TeX 放弃编译"的结果；根因永远是它之前的第一条错误。

### 第 5 步：修复原则

1. **一次只改一类**。改完立刻重编译，看错误数是否下降。多处同改会让因果不可归。
2. **改根因而非表象**。`! Undefined control sequence` 的根因常在上文缺 `\usepackage`，不在报错行。
3. **不掩盖**：不加 `\sloppy` 掩盖溢出、不删内容让编译通过、不把 `\ref` 换成手写编号、不用 `\tiny` 压掉超宽表。
4. **不引入材料外事实**：修版式时不改数值、术语、结论。
5. 每处改动记 `file:line` + 原因 + 依据（模板要求/原文意图/宏包文档）。

### 第 6 步：核验

```bash
python3 scripts/verify_pdf.py main.pdf --render-pages 1,2 --outdir build/verify
```

`verify.json` 的 `verdict` 为 `ok` 才可声明交付。有渲染图时应实际看图确认：表线是否齐、公式是否压行、图注是否与图分离。

### 第 7 步：结构化结果

```bash
python3 scripts/emit_result.py --build build/build.json --parse build/parse.json \
  --verify build/verify/verify.json --contract /input/case.json --out /app/output/result.json
```

无 contract 时省略 `--contract`。

编译通过后，把实际使用的 `.tex`、`.bib`、`.cls`、`.sty` 与图片按原相对路径复制到 `/app/output/project/`，把最终 PDF 和必要预览放在 `/app/output/`。对 `/input/case.json` 的 `output_contract` 逐字段检查输出类型和必填项；`emit_result.py` 生成的是编译诊断初稿，不能把复制原始 `case.json` 当成满足输出契约。缺少必要字段时先补齐，再验证 `result.json`。

**contract 合并规则（硬性）**：

1. 若 `output_contract` 是 JSON Schema，则以 `properties` 为输出字段清单，把实测编译与核验结果逐字段映射；不把输入的 `case.json` 原样当成输出。其他未识别契约形态保留原值并列出假设。
2. 严格 Schema 只输出声明字段及 `case_id`；宽松或未识别契约中，本地字段与输入字段同名时写入独立的 `local` 命名空间，**不覆盖输入值**。
3. contract 缺失、JSON 损坏或根节点不是对象时，仍产出结果，但把原因写入 `contract_meta.error` 与 `assumptions`，不静默当作"没有 contract"。

## 错误分类（速查）

完整表与修法见 `references/error-taxonomy.md`。

| 类别 | 典型日志 | 首选手法 |
|---|---|---|
| `missing_package` | `File 'xxx.sty' not found` | 确认宏包名；装包或换等价宏包 |
| `missing_font` | `The font "X" cannot be found` | 列出真实字体名后改 `Font=` |
| `undefined_control_sequence` | `! Undefined control sequence` | 补宏包或改拼写，看上文而非报错行 |
| `unbalanced_braces` | `Runaway argument` | 从报错命令回溯未闭合 `{` |
| `math_or_syntax` | `Missing $ inserted` | 补 `$`；上下标位置 |
| `environment_mismatch` | `ended by \end{...}` | 核对 `\begin`/`\end` 配对 |
| `missing_file` | `File 'fig/x.pdf' not found` | 路径/扩展名/大小写 |
| `structure_error` | `Can be used only in preamble` | 命令位置回导言区 |
| `cjk_encoding` | `Unicode character … not set up` | 换 `xelatex` + `ctex`，不逐字替换 |
| `emergency_stop` | `! Emergency stop` | 不是根因；修它之前的第一条错误 |

## 异常处理

| 情况 | 处置 |
|---|---|
| 找不到主文件 | 列出全部含 `\documentclass` 的文件，按"未被 `\input` 引用"排序；仍不确定则标 `partial` 并说明 |
| 引擎缺失 | 记录 `rc=127` 与探测命令；不假装编译过 |
| 宏包缺失且无法安装 | 尝试发行版等价宏包（如 `subfig`→`subcaption` 需改语法），改动记入 `change_log` |
| 字体缺失 | 用 `font-discovery` 或 `fc-list`/系统字体目录取真实名；中文优先 `ctex` 的 `fontset=windows|fandol|ubuntu` |
| 编译超时 | 记 `rc=124`；先排除死循环宏与超大表格 |
| 编译通过但 PDF 异常 | 不降级为"完成"，标 `partial`，给出渲染图与具体异常 |
| 模板缺 `.cls` | 报 `missing_package` 并指出模板文件名与期望路径，不自行伪造模板 |
| `latexmk` 无法写 aux（非 ASCII 路径） | 自动回退显式多轮并记 `fallback`；不把驱动故障当工程故障 |
| contract 缺失 / 损坏 / 非对象 | 仍产出结果，原因写入 `contract_meta` 与 `assumptions`，状态不因此伪造成功 |
| contract 字段与本地字段重名 | 官方值保留，本地值进 `local` 命名空间，冲突逐条记录 |

## 最小调用示例

`examples/minimal/` 是一个可直接运行的最小工程（中文 + 公式 + 三线表 + bibtex 引用）：

| 文件 | 说明 |
|---|---|
| `main.tex` / `refs.bib` | 输入 |
| `README.md` | 六步命令、预期退出码与关键字段 |
| `expected-result.json` | 示意输出，路径已归一为 `<work>/`，**不是**官方案例结果 |

预期：六步 rc 全 0，`status=success`，`build.returncodes=[0,0,0,0]`（引擎→bibtex→引擎→引擎），`artifacts.pages=1`。

## 限制

- 不做"无源生成整篇论文"：本 Skill 面向已有工程与明确任务，不替代写作本身。
- 不保证视觉完美：`verify_pdf.py` 只能查结构性缺陷（页数、文本、占位符），版式审美需人/视觉模型复核。
- 不处理扫描件 OCR 与 PDF 逆向还原源码。
- 平台运行镜像固定，本地探测结果只代表本地环境，不能当作平台结论。
- 不提交、不上传、不创建 Attempt；提交动作需人工授权。

## 参考

- `references/project-structure.md`：工程结构与主文件判定
- `references/error-taxonomy.md`：错误分类、根因定位与修复策略
- `references/compile-contract.md`：引擎/轮次/字体/平台 Runtime contract
- `references/output-schema.md`：`result.json` 字段与状态语义
