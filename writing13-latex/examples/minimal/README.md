# 最小调用示例

> **这是示例输入，不是官方固定案例。** 随附的 `expected-result.json` 是示意输出，
> 用于说明接口与输出结构，**不得作为正式案例结果或成绩依据提交**。

## 文件

| 文件 | 说明 |
|---|---|
| `main.tex` | 最小可编译稿件：中文 + 公式 + 三线表 + bibtex 引用 |
| `refs.bib` | 1 条文献，供 `\cite{knuth1984}` 解析 |
| `expected-result.json` | 本工程运行后的示意结果，路径已归一为 `<work>/` |

## 运行

设 Skill 安装在 `SKILL`（平台上为 `/skills/weekly-skill`，本地为仓库内的 `skill-draft/`），
本示例目录为 `EX`：

```bash
# 1 识别工程（主文件、引擎、bib 工具）
python3 $SKILL/scripts/detect_project.py $EX --json-out $EX/build/detect.json

# 2 编译前资源核查（缺图/缺 .bib/缺 .cls）
python3 $SKILL/scripts/check_assets.py $EX --main main.tex --json-out $EX/build/assets.json

# 3 编译（自动选引擎；无 latexmk 时用 manual 多轮）
python3 $SKILL/scripts/build.py --root $EX --main main.tex --engine xelatex \
  --mode manual --outdir $EX/build

# 4 解析日志（首个致命错误 + 级联 + 溢出 + 未解析引用）
python3 $SKILL/scripts/parse_log.py $EX/build/logs/main.log --json-out $EX/build/parse.json

# 5 核验 PDF（页数、文本、占位符、渲染）
python3 $SKILL/scripts/verify_pdf.py $EX/main.pdf --render-pages 1 --outdir $EX/build/verify

# 6 生成结构化结果（有官方 contract 时加 --contract /input/case.json）
python3 $SKILL/scripts/emit_result.py --build $EX/build/build.json \
  --parse $EX/build/parse.json --verify $EX/build/verify/verify.json \
  --out $EX/result.json
```

Windows 下把 `$SKILL`/`$EX` 换成实际路径，或直接用 `python` 代替 `python3`。

## 预期结果

六步退出码应为 `0/0/0/0/0/0`，`result.json` 的关键字段：

| 字段 | 期望值 |
|---|---|
| `status` | `success` |
| `build.engine` | `xelatex` |
| `build.returncodes` | `[0, 0, 0, 0]`（引擎 → bibtex → 引擎 → 引擎） |
| `diagnostics.fatal_count` | `0` |
| `artifacts.pages` | `1` |
| `artifacts.checks.no_placeholders` | `true` |
| `contract_meta.found` | `false`（未提供 contract） |

完整示意见 `expected-result.json`。

## 它验证了什么

- 引擎推断：`ctexart` → `xelatex`，理由会写进 `detect.json`；
- bib 工具推断：`\bibliography` → `bibtex`，多轮在 `build.runs` 里可逐条核对；
- 中文 + 公式 + 三线表同时通过；
- PDF 核验不是"文件存在就算过"，而是页数/文本/占位符/渲染四项都查。

## 它没有验证什么

- 未提供官方 `case.json`，因此 `local` 命名空间与 contract 合并没有走到；
- 不覆盖缺包、缺字体、模板 `.cls` 缺失、宽表溢出等故障路径（这些在项目内的
  `tests-local/` 合成案例里覆盖，不属于交付包内容）。
