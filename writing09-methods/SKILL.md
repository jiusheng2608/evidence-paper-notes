---
name: methods-experiment-writer
description: 从散落的实验材料（配置文件、训练日志、数据集说明、代码默认值、手写记录）抽取「事实账本」，再写出可复现、可追溯的方法与实验章节；正文每个数值必须命中账本条目，参数表带来源与事实 ID，训练/验证/测试条件不得串台，材料冲突与缺口只追问不补写。当任务要求写 Methods / 实验设置 / 数据集与划分 / 参数表 / 复现清单 / 限制条件，或要求把实验记录整理成章节、核对正文参数与配置是否一致时使用；要求写引言、结果讨论、语言润色或参考文献管理时不要用本 Skill。
---

# Methods & Experiment Writer / 有事实账本的方法与实验章节写作

**只做深一件事：让每个数字都能回到「哪份文件的第几行」，让写不出来的地方变成一条明确的追问，而不是一句读起来很顺的假话。**

| 题面关注点 | 本版做法 |
|---|---|
| 写得全 | 六要素覆盖表（步骤/设置/参数/数据/对照/复现限制）双侧判定：材料侧有依据 + 正文侧有落地才算 covered |
| 写得准 | 正文数值 → 账本条目强制归属；改数报 `NUM_VALUE_DRIFT`，无来源报 `NUM_UNSOURCED`，单位丢失报 `UNIT_DROPPED` |
| 做得着 | 版本、种子、命令、硬件逐项进参数表与复现清单；材料没给就写「未报告」，不填默认值 |
| 说得住 | 冲突取值报 `CONFLICT_SILENTLY_RESOLVED`（除非正文写明取舍依据）；TBD 被填值报 `GAP_SILENTLY_FILLED` |

**明确不做**：不写引言/相关工作、不写结果与讨论、不做语言润色、不做参考文献格式化、不判断实验设计是否科学正确。

## 一、运行契约

| 项 | 约定 |
|---|---|
| 安装路径 | `/skills/weekly-skill`（平台注入，脚本调用一律用绝对路径） |
| 输入 | `/input/case.json`（含 `output_contract`）、`/input/task.md`、`/input/materials/`（或题面指定的材料目录） |
| 工作区 | `/app/work`（中间件：`facts.json` / `violations.json` / `coverage.json` / 草稿） |
| 交付 | `/app/output/result.json` + `manuscript.md` + `result.md` |
| 预算 | 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens；本流程 **≤7 次请求/案** |
| 包体 | ≤50 个 UTF-8 文本文件、单文件 ≤500KB、总量 ≤2MB、无符号链接 |
| 依赖 | Python 3 标准库（`json/re/csv/zipfile/xml.etree/hashlib/decimal`）；PDF 优先 `pdftotext`，退化 `pypdf`。**不依赖 PyYAML / pandas / numpy** |

`output_contract` **只在运行时存在，且每案不同**。不得假设字段名；`finalize_result.py` 支持字段字典、`fields` 列表和 JSON Schema 的 `properties`。严格 Schema（`additionalProperties: false`）只输出声明字段及 `case_id`；未识别字段写 `null`，宽松契约才附 `_contract.unmapped_keys`。

## 二、七步工作流（一案 ≤7 次模型请求）

### 步骤 0 — 建事实账本（0 次请求）

```bash
python /skills/weekly-skill/scripts/build_ledger.py \
  --input /input --case /input/case.json --out /app/work/facts.json
```

退出码 0 才算读到材料；**2/3/4 直接转 `blocked`**，不得凭文件名猜内容。

产出 `facts.json`：每条事实含 `fact_id / kind / name / value / unit / source{file,line,quote}`，另有 `conflicts[]`（同名不同值）、`gaps[]`（TBD/占位）、`number_pool`（材料中出现过的数值）、`lexicon`（材料中出现过的专名）。

`kind` 取值：`param / setting / version / hardware / dataset / split / seed / metric / baseline / other`。

### 步骤 1 — 先看缺口，再动笔（1 次请求）

```bash
python /skills/weekly-skill/scripts/coverage.py \
  --draft /app/work/manuscript.md --facts /app/work/facts.json \
  --out /app/work/coverage.json --questions /app/work/questions.md
```

（首轮 `manuscript.md` 可以先用一行占位文本跑通，目的是拿到 `questions.md`。）

**硬规则**：`blocking` 追问未解决前，正文对应位置只能写「材料未报告 / 待作者确认」。**不得为了段落完整而给出一个数**。

### 步骤 2 — 写章节骨架（1 次请求）

按 `task.md` 的体裁与语言，输出 Markdown 骨架，固定六节（可按题面裁并，但要素不能丢）：

```
# 3 方法
  3.1 总体框架（步骤序列：每步输入→操作→输出→判断条件）
  3.2 各模块（骨干、层数、维度、激活、归一化）
  3.3 训练目标与优化（损失、优化器、学习率、批大小、轮数、种子）
# 4 实验设置
  4.1 数据集与划分（名称、版本、规模、预处理、划分比例与方式、各子集用途）
  4.2 实现细节（硬件、框架版本、CUDA、Python、并行方式）
  4.3 参数表（名称/取值/单位/作用对象/来源/事实 ID）
  4.4 评测协议（指标定义、评测子集、重复次数、统计方式）
  4.5 对照实验（基线对象与版本、是否同预算、可比性前提）
# 5 可复现性与限制
  5.1 复现清单（代码 tag、环境、命令、数据获取）
  5.2 限制条件（具体失效场景与适用范围，不写套话）
```

### 步骤 3 — 填正文（≤2 次请求）

硬约束（违反会被机检拦下）：

1. **数值必须来自账本**：写成「名称 + 取值 + 单位」的紧邻形式，便于归属；
2. **不得跨子集搬数**：训练/验证/测试的规模、用途分开写，测试集不得参与训练或选模；
3. **不得引入材料外专名**：基线、模型名、软件名必须在材料里出现过；
4. **冲突不擅自择一**：账本 `conflicts` 里的参数，正文要么不写，要么写明「配置文件中为 X、日志中为 Y，本文以 Z 为准」；
5. **占位值不填**：`gaps` 里的参数只写「未报告」；
6. **不写结果数值**：方法章节只写「用什么指标、怎么算」，Recall/Acc 的具体值属结果章节。

### 步骤 4 — 机检（0 次请求）

```bash
python /skills/weekly-skill/scripts/guard_check.py \
  --draft /app/work/manuscript.md --facts /app/work/facts.json \
  --out /app/work/violations.json --report /app/work/guard_report.md
```

退出码 1 = 有 error。**必须逐条处理，不得直接交付**：改回账本值，或删除该数值改为追问。

### 步骤 5 — 覆盖复核与装配（1 次请求 + 0 次）

```bash
python /skills/weekly-skill/scripts/coverage.py --draft /app/work/manuscript.md \
  --facts /app/work/facts.json --out /app/work/coverage.json --questions /app/work/questions.md

python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --facts /app/work/facts.json \
  --violations /app/work/violations.json --coverage /app/work/coverage.json \
  --manuscript /app/work/manuscript.md \
  --out /app/output/result.json --manuscript-out /app/output/manuscript.md \
  --report /app/output/result.md
```

### 步骤 6 — 自查交付（0 次请求）

- `result.json` 是否带 `case_id`、`output_contract` 字段是否齐全（`_contract.unmapped_keys` 应为空或已说明）；
- `limits[]` 是否非空；
- `uncertainty[]` 是否覆盖所有 `blocking` 追问与冲突；
- 包体是否超限：`python /skills/weekly-skill/scripts/check_package.py --root /skills/weekly-skill`。

## 三、输出形状

```
/app/output/
  result.json     # case_id + 全部 contract 字段 + status/sources/uncertainty/changes/limits
  manuscript.md   # 可继续编辑的章节正文
  result.md       # 人读版：六要素覆盖表 + 待确认项 + 边界
```

`result.json` 关键字段：

| 字段 | 内容 |
|---|---|
| `case_id` | 必填，来自 `case.json` |
| `status` | `ok` / `ok_with_warnings` / `partial` / `blocked`（语义见 `references/failure-modes.md`） |
| `sources[]` | 每条事实的 `fact_id / name / value / unit / source.file / source.line` |
| `uncertainty[]` | 缺口与冲突追问，带 `blocking` 级别 |
| `changes[]` | 机检违规摘要（code / severity / line / message） |
| `limits[]` | 必填：未处理的 error、未覆盖要素、未做的排版 |
| `_contract` | `raw_fields / mapped / unmapped_keys`，证明 contract 逐键映射 |

## 四、违规码（机检口径）

| code | 级别 | 触发条件 | 能否声明豁免 |
|---|---|---|---|
| `NUM_UNSOURCED` | error | 正文数值在材料中找不到同值条目 | 否 |
| `NUM_VALUE_DRIFT` | error | 参数名对应的正文取值 ≠ 账本值 | 否 |
| `UNIT_DROPPED` / `UNIT_MISMATCH` | error | 账本有单位而正文缺单位 / 单位不符 | 否 |
| `SPLIT_ROLE_CONFLICT` | error | 把某子集的规模写到另一子集名下 | 否 |
| `CONDITION_MIXED` | error | 测试集参与训练/调参/选模 | 否 |
| `BASELINE_UNKNOWN` | error | 基线/对照对象未在材料中出现 | 否 |
| `GAP_SILENTLY_FILLED` | error | 材料中为 TBD 的字段被填了具体值 | 否 |
| `CONFLICT_SILENTLY_RESOLVED` | error | 冲突取值被直接采用且未说明依据 | 否 |
| `TABLE_MISMATCH` / `PROSE_TABLE_DRIFT` | error | 参数表与账本/正文不一致 | 否 |
| `SPLIT_RATIO_MISMATCH` | error | 划分比例与材料不一致 | 否 |
| `CONFLICT_DECLARED` | warn | 冲突已写明取舍依据（留痕供复核） | — |
| `NUM_NAME_UNRESOLVED` | warn | 数值在材料中出现但句中无参数名，无法归属 | 可声明 |
| `TERM_UNSOURCED` | warn | 专名未在材料中出现（疑似笔误） | 可声明 |
| `CLAIM_OUT_OF_SCOPE` | warn | 方法章节出现结论性表述 | 可声明 |
| `RESULT_IN_METHODS` | warn | 方法章节报了结果指标数值 | 可声明 |
| `SEED_NOT_REPORTED` | warn | 账本有种子但正文未写 | 可声明 |
| `BINDING_MISSING` | warn | 参数数值在正文出现但参数表未给事实 ID | 可声明 |

细则与归一化规则见 `references/guard-rules.md`。

## 五、声明机制（唯一合法例外通道）

```json
{"declarations": [
  {"code": "NUM_NAME_UNRESOLVED", "match": "短边 256",
   "reason": "预处理叙述中的尺寸，材料 README 已给出，非参数赋值"}
]}
```

- 只有 `warn` 级可声明；`error` 级即使声明也不降级（改数、搬子集、编基线、私解冲突、补造缺口一律不可豁免）；
- `reason` 为空不生效；
- 声明后条目变 `accepted`，仍出现在报告里供评审复核。

## 六、明确不判（必须写进 `limits`）

- 步骤在物理/逻辑上是否可行（只查「写没写」，不查「对不对」）；
- 统计检验是否选对、样本量是否够；
- 术语译法是否符合领域惯例；
- 材料本身是否可信（只保证「正文与材料一致」，不保证「材料与事实一致」）；
- 多段版本号（如 `3.10.13`）只做字符串级出现检查，不做数值比较。

## 七、最小调用示例（示例，不是正式结果）

材料 `config.yaml`：

```yaml
train:
  learning_rate: 0.0002
  batch_size: 128
  warmup_steps: TBD
```

`build_ledger.py` 产出（节选）：

```json
{"facts": [{"fact_id": "F0001", "kind": "param", "name": "learning_rate",
            "value": "0.0002", "unit": "",
            "source": {"file": "config.yaml", "line": 2,
                       "quote": "  learning_rate: 0.0002"}}],
 "gaps": [{"name": "warmup_steps", "reason": "placeholder_value"}]}
```

正文写法（示意）：

```markdown
学习率为 0.0002，批大小为 128；warmup 步数材料未报告，待作者确认。
```

机检结果（示意）：`NUM_UNSOURCED` 无、`NUM_VALUE_DRIFT` 无、`GAP_SILENTLY_FILLED` 无（未填值）；
若把 `0.0002` 写成 `0.001`，则报 `NUM_VALUE_DRIFT`（error，不可声明豁免）；
若写 `warmup 步数为 500`，则报 `GAP_SILENTLY_FILLED`（error）。

## 八、文件清单

| 路径 | 作用 |
|---|---|
| `scripts/mllib.py` | 材料读取、最小 YAML 解析、数值/单位归一化、名称归一化（纯标准库） |
| `scripts/build_ledger.py` | 扫材料目录 → `facts.json`（含 conflicts / gaps / number_pool / lexicon） |
| `scripts/guard_check.py` | 正文 vs 账本守恒检查 → `violations.json` + 报告 |
| `scripts/coverage.py` | 六要素覆盖表 + 缺口追问清单 → `coverage.json` / `questions.md` |
| `scripts/finalize_result.py` | 按 `output_contract` 装配 `result.json`（逐键映射，不丢键） |
| `scripts/check_package.py` | 包体上限、frontmatter、凭据、个人路径、符号链接自检 |
| `references/fact-ledger.md` | 账本 schema、抽取规则、冲突与缺口的判定口径 |
| `references/six-elements.md` | 六要素定义、各要素必填字段、覆盖判定标准 |
| `references/guard-rules.md` | 违规码、归一化规则、归属算法、声明机制 |
| `references/writing-rules.md` | 章节结构模板、条件隔离写法、反模式清单 |
| `references/failure-modes.md` | 异常处置与状态语义（材料缺失/冲突/不可读/超预算） |

## 九、边界

- 不写死任何固定案例的答案，不读预置答案层，不联网补参数；
- 不依赖作者个人路径、个人文件或手工步骤；
- 机检通过 ≠ 章节达标，只代表「可机检的部分没写错」；
- 评审仍需人工判断步骤是否合理、覆盖是否充分、追问是否有价值。
