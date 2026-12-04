# 编译契约与环境

## 1. 平台运行契约（题面原文，逐字）

> This is a Skill authoring task. Create /app/submission/SKILL.md and any required text resources. Use valid name/description YAML frontmatter. Do not submit prepared answers or formal test outputs. The evaluator installs the actual Skill under /skills/weekly-skill, then runs official DeepSeek Harness on each fixed original case.

> At execution time original input is /input/case.json and task.md. Material and artifacts are provided according to the topic. Work under /app/work; final actual results and editable artifacts belong under /app/output, including result.json with all original output_contract fields and case_id. Include honest status, sources, uncertainty and change records. Editable Office/slide/diagram outputs should also have real rendered PDF/PNG previews for inspection. A partial result must identify its limits. Do not fabricate missing software state or scientific data.

> Execution budget: 64 model requests, 900 seconds, 16384 tokens per response including reasoning. Save honest partial deliverables early and improve incrementally. Three cases, three repetitions per condition. Skill resources: at most 50 UTF-8 text files, 500KB each and 2MB total, no symlinks.

### 落地要点

| 项 | 值 | 对实现的约束 |
|---|---|---|
| Skill 提交路径 | `/app/submission/SKILL.md` | 根目录必须有 SKILL.md，frontmatter 含 `name`/`description` |
| 安装路径 | `/skills/weekly-skill` | 脚本内**不得**硬编码本机路径，用相对自身位置或 `--root` 参数 |
| 输入 | `/input/case.json`、`/input/task.md` | 必须先读 contract 再决定输出结构 |
| 工作区 | `/app/work` | 中间文件、`build/` 放这里 |
| 输出 | `/app/output`，必含 `result.json` | 所有 `output_contract` 原始字段 + `case_id` 原样保留 |
| 预算 | 64 次模型请求 / 900 秒 / 单响应 16384 tokens | 编译不能靠反复试错；日志解析必须一次定位 |
| 资源上限 | ≤50 个 UTF-8 文本文件，单文件 ≤500KB，合计 ≤2MB，无符号链接 | 不放字体、PDF、图片等二进制；不放测试产物 |
| 资源入口 | `environment/resources.yaml` | 先读它确认 `latex-compiler`、`pdf-render-tool`、`font-discovery` 的声明路径 |

题面声明的可用资源类型（`resources[]`）：`latex-compiler`、`pdf-render-tool`、`pdf-text-tool`、`ocr-tool`、`font-discovery`、`scientific-python`、`office-renderer`、`browser-automation`、`official-deepseek-harness`、`execution-contract`、`interface-example`、`scientific-tools-provenance`。

**这些只是"声明有"，具体路径与版本必须运行时从 `environment/resources.yaml` 读取**，不能假定命令名或安装位置。

## 2. 引擎与命令

| 场景 | 命令 |
|---|---|
| 通用（推荐） | `latexmk -xelatex -interaction=nonstopmode -file-line-error -synctex=0 -f main.tex` |
| 纯 ASCII 英文稿 | `latexmk -pdf ...`（pdfTeX） |
| 无 latexmk | `xelatex -interaction=nonstopmode -file-line-error main.tex` ×2–3 |
| 含 bibtex | 引擎 → `bibtex main` → 引擎 → 引擎 |
| 含 biber | 引擎 → `biber main` → 引擎 → 引擎 |

必须参数说明：

- `-interaction=nonstopmode`：出错不等人输入。缺它会在 CI 里挂死到超时。
- `-file-line-error`：日志首行给出 `文件:行号`，是"能定位到具体文件行号"的前提。
- `-synctex=0`：不需要反向定位时关掉，减少无用产物。
- `-f`（latexmk）：即使有错也继续跑完，保证日志完整；**不是**忽略错误，rc 仍非零。

## 3. 轮次判定

编译轮次的唯一依据是日志里的重跑提示：

- `Rerun to get cross-references right.`
- `Label(s) may have changed. Rerun to get cross-references right.`
- `Package biblatex Warning: Please (re)run Biber on the file`

三者都消失才算收敛。经验值：无 bib 的稿件 2 轮；bibtex 4 轮；biber 4 轮；含 `longtable` 与大量 `\ref` 可能 3–5 轮。轮次不收敛通常意味着 `.aux` 未清理或存在随机内容（如 `\today` 之外的时间戳宏）。

## 4. 字体

| 环境 | 中文字体方案 |
|---|---|
| Windows | `ctex` 默认 `fontset=windows`（SimSun/SimHei/KaiTi/FangSong） |
| Linux（TeX Live 完整） | `fontset=fandol`（Fandol 系列，随 TeX Live 分发） |
| 平台镜像 | 必须先探测：`fc-list :lang=zh` 或 `font-discovery` 资源；探测失败时用 `fandol` |

规则：

1. 不写死字体文件名，用 `fontspec` 的字体名 + 必要时 `FallbackFont`。
2. 字体缺失属于环境差异，不是稿件错误；应在结果中标注"字体降级"而非声称版式完全一致。
3. 声明字体集时写清实际生效的字体集名称，便于他人复现。

## 5. 可复现记录的最小字段

| 字段 | 例 |
|---|---|
| 发行版 | TeX Live 2026 / MiKTeX 24.x |
| 引擎与版本 | XeTeX 3.141592653-2.6-0.999998 |
| 编译命令 | 完整 argv，含全部选项 |
| 轮次 | 实际执行轮数与每轮 rc |
| 宏包版本 | 关键宏包（`ctex`、`booktabs`、`biblatex`）的 `.sty` 日期 |
| 字体 | 实际生效的字体集/字体名 |
| 产物 | PDF 路径、字节数、页数 |
| 时间 | 开始/结束时间与时区 |

缺任何一项，"复现得了"这一项就不能声称达成。
