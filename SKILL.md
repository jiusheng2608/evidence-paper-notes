---
name: evidence-paper-notes
description: 把论文 PDF 变成证据可追溯的研究卡片，按论文自身章节结构整理研究问题、数据、方法条件、主要发现与局限，并让每条关键论断、数值与限制都能回到页码/章节/段落/图表/公式。当用户要求文献总结、论文笔记、结构化论文卡片、精读论文、提取方法与结论、核对论文中的数值、或要求"给出原文依据/出处"时使用；也适用于中英文论文、扫描件、双栏与超长 PDF。不要用于没有原文依据的自由摘要，也不要用于凭空生成引用。
---

# Evidence Paper Notes / 证据可追溯论文卡片

把一篇真实论文变成"能回到原文"的结构化笔记。目标不是压缩成一段摘要，而是让每条重要论断、数值、方法条件与限制都带着可核验锚点，并诚实区分**未报告**、**无法判断**与**原文冲突**。

## 一、运行契约（先读，再动手）

| 项目 | 约定 |
|---|---|
| 输入 | `/input/case.json`、`/input/task.md`；论文与材料由平台按案例提供 |
| 资源 | `environment/resources.yaml`，声明可用的 PDF 提取 / 渲染 / OCR 工具 |
| 工作区 | `/app/work` 放中间产物 |
| 交付 | `/app/output/result.json` 必需；`paper_note.md`、`evidence_index.md` 建议 |
| 预算 | 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens |
| 语言 | 输出语言跟随 `task.md`；外文论文可用中文写笔记，但引文与术语保留原文 |

**固定启动顺序，不得跳步：**

1. 读 `/input/task.md`：明确本题到底要哪些字段、什么粒度、什么语言。
2. 把 task.md 的显式要求抄成 3–8 条清单，写进 `/app/work/task_checklist.md`，每条注明落到哪个 contract 字段或规范区块。**这是"完成度"的验收单**：contract 只声明字段，不保证回答了题目真正问的东西。清单里出现 contract 没有的要求时，优先映射到语义最接近的官方字段；实在没有，就写进 `paper_note.md` 并在 `status_reason` 说明。
3. 读 `/input/case.json`：取出 `case_id` 与 `output_contract`。**逐字保留** contract 的全部字段名、层级与取值约束；本 Skill 的字段表只是兜底，不得覆盖官方 contract。字段映射规则见 [references/output-schema.md](references/output-schema.md)。
4. 读 `environment/resources.yaml`：确认哪些提取/渲染/OCR 工具**真实存在**。本文档提到某工具不等于环境里有它。
5. 以上四步完成后才打开论文。任何"凭案例标签推测论文内容"的做法都是伪造。

## 二、工作流

### 步骤 0 — 铺好契约骨架（约 1 次请求）

先跑 `init_result.py`（本 Skill 安装在 `/skills/weekly-skill`，工作目录是 `/app/work`，脚本必须用绝对路径）：

```bash
python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --out /app/output/result.json
```

它做三件事，边界必须说清楚：

1. 按 contract **声明的类型**生成每个字段的起始值：`string → ""`、`array → []`、`object → 按嵌套 properties 递归`、`number/integer/boolean → null`（不替你编数）；
2. 写入 `case_id`（平台 Runtime contract 强制要求，即使 contract 未声明也会写入并给出 warning）；
3. 按下面的**额外字段策略**决定是否加入本 Skill 的规范区块（`research_card`、`evidence` 等）。

它**不保证**骨架满足 contract 的全部约束：`enum`/`const` 字段会被填成 `null` 等中性值，`required` 里的嵌套字段也未必齐全。这些要你在填内容时解决。脚本会打印解析到的 contract 形态（`schema` / `declarative` / `unknown`）与额外字段策略（`allow` / `schema` / `forbid`）。

**额外字段策略（决定本地字段能不能出现）：**

| `additionalProperties` | 策略 | 行为 |
|---|---|---|
| 未声明 或 `true` | `allow` | 注入全部规范区块 |
| `false` | `forbid` | 一个都不注入，根 JSON 只有声明字段 + `case_id` |
| 一个 schema，如 `{"type":"string"}` | `schema` | 只注入**实际通过该 schema** 的字段 |

`schema` 策略下有两类处理：
- **单个标量字段**（`status`、`output_contract`）逐个判断，通过就注入；
- **规范区块当作一个整体**（`research_card` + `evidence` + `uncertainties` 等）：要么全部通过 schema 一起注入，要么全部跳过。半套注入会让 `research_card` 的论断指向不存在的 `evidence`，比不注入更糟。

所以 `additionalProperties: {"type":"string"}` 时只会有声明字段、`case_id` 和 `status`；`{"type":"object"}` 时连 `status` 都不会注入（字符串不满足 object）。这两种情况下证据卡片要写成 `/app/output` 下的 artifact。

**contract 不声明 `status` 时**，`status` 按同样策略当作额外字段处理：`allow` 注入本地四态默认值 `partial`，`schema` 仅当值通过 schema 才注入，`forbid` 不注入。

**strict contract（`additionalProperties: false`）下的关键差异：**

- 根 JSON 里**只有** contract 声明的字段（外加 `case_id`），不会出现 `research_card`、`evidence`、`artifacts`、`status`、`uncertainties`、`change_record`；
- 这时不要再把卡片内容往这些字段里塞，两条路选一条：
  - **映射**：把研究问题/方法/发现/局限/证据锚点填进 contract 声明的位置（例如 `answer`、`sections[].claims`、`evidence[]`），字段语义以官方为准；
  - **外置**：卡片正文写进 `/app/output/paper_note.md` 与 `/app/output/evidence_index.md`，并在 contract 允许的字段里登记文件名（若 contract 没有登记位，就在正文中说明这两个文件的位置）。
- 校验器对 strict 结果的判断以官方 schema 为准；本地规范检查降级为提示，不会因为"缺少 research_card"而报错。

**contract 自己声明了 `status` 时，官方枚举优先。** 例如 `enum: ["ok","partial"]`：`--status ok` 合法，生成 `{"status":"ok"}`；`--status invalid` 直接失败退出 2。此时本地的 `success/partial/failed/refused` 四态规则**不适用**，校验器会输出 `status_rules=skipped(contract-specific value)` 并说明本地一致性规则未应用。只有当官方值恰好落在本地四态内（如 `partial`）时才继续套用本地规则。

若某官方字段与本 Skill 的区块同名但语义不同，脚本记为 `contract_conflicts`（非 `allow` 策略下改为打印警告）——按官方语义填，把差异写进说明。

注意：刚生成的骨架**故意通不过校验**（非 `allow` 策略下 `status=partial` 却没有 `status_reason`、`uncertainties`、`change_record`；`forbid` 下 `required` 的嵌套字段为空），这是防止"空结果被当成完成"的闸门。填完内容再跑校验。

### 步骤 1 — 文档体检（约 2 次请求）

只读元信息，不要整篇塞进上下文。先固定变量，不要用未定义的空变量：

```bash
PDF=/input/<实际文件名>.pdf        # 从 task.md 或 case.json 取，不要猜
pdfinfo "$PDF" 2>/dev/null | grep -E "Pages|Page size|Encrypted"
```

**先判断单栏还是双栏——这决定后续所有文本的来源，不能省：**

```bash
pdftotext -f 1 -l 2 "$PDF" - | head -60           # 默认模式：按栏阅读顺序
pdftotext -layout -f 1 -l 2 "$PDF" - | head -60   # 版面模式：保留列位置
```

判据：默认模式句子连贯，而 `-layout` 出现"左栏句子 + 右栏句子"拼在同一行、或行尾断在半句——这就是双栏。

| 版面 | 正文与引文用 | 表格 / 公式用 |
|---|---|---|
| 单栏 | `pdftotext`（默认） | `pdftotext -layout -f N -l N` |
| 双栏 | `pdftotext`（默认），**不要用 `-layout`** | `pdftotext -layout -f N -l N`，必要时加 `-x/-W` 裁单栏 |
| 扫描 / 无文本层 | 渲染 PNG + 资源清单里的 OCR | 同左 |

**按页落盘**（切片读取和引文机检都要用）：

```bash
mkdir -p /app/work/pages
for i in $(seq 1 <PAGES>); do pdftotext -f $i -l $i "$PDF" /app/work/pages/p$(printf %02d $i).txt; done
```

体检必须回答并写进 `input` 区块：页数、语言、有无文本层、是否有扫描页、是否加密、是否双栏、图表公式是否可读、是否存在补充材料。**检测到的每个缺陷都要进 `input.extraction_issues`，并在需要时影响 `status`。**

工具不可用时的降级链（逐级尝试，每级最多试一次，不要重试循环）：`pdftotext` → `pymupdf`/`pdfplumber` 按页取文本 → 页面渲染 PNG + 资源清单声明的 OCR → 仍失败则标 `uncertain` 并说明，不要把空文本当成"论文没写"。

### 步骤 2 — 结构图（约 3 次请求）

用目录/标题行重建论文**真实的**章节层级与论证顺序，写进 `paper.sections`。

标题样式因出版社而异，单条正则经常全 miss。**三条探针都跑一遍，取并集**：

```bash
# 探针 1：编号 + 空格 + 非数字开头（不限语种；要求编号后确有空格，避免命中坐标轴数字）
awk 'length($0)<=40 && $0 ~ /^[0-9]+(\.[0-9]+)*[[:space:]]+[^0-9[:space:]]/ {print FILENAME": "NR": "$0}' /app/work/pages/*.txt | head -40
# 探针 2：常见章节名（中英）
grep -HnE '(Abstract|Introduction|Related Work|Methods?|Results?|Discussion|Conclusions?|Limitations?|References|Appendix|摘要|引言|前言|相关工作|方法|实验|结果|讨论|结论|参考文献|附录)' /app/work/pages/*.txt | grep -E '.{0,40}$' | head -30
# 探针 3：全大写短行（小体大写样式，标题常被拆成「编号 + 大写行」两行）
grep -HnE '^[A-Z][A-Z ]{3,40}$' /app/work/pages/*.txt | head -30
```

三条都没命中时，直接读前两页找目录或首段小标题，不要因为 grep 空输出就断定"没有章节结构"。输出形如 `p03.txt:57:Methods`，文件名即页码，直接用来填 `paper.sections[].page`。

规则：不要把所有论文强行套成 IMRaD。理论论文可能只有"设定—引理—证明—讨论"，综述可能是"分类—比较—展望"。章节目的要来自论文自身的过渡句，不是你的想象。

### 步骤 3 — 采集证据（约 25 次请求）

按章节推进，一次只处理一个章节的文本窗口（建议 ≤400 行），边读边登记证据，读完即写，不要把全文攒到最后。切片用 `sed -n 'a,bp' /app/work/pages/pNN.txt`，不要 `cat` 整篇。

证据 ID 用 `E-001` 起按论文出现顺序递增，锚点格式见 [references/evidence-rules.md](references/evidence-rules.md)。每采集一条就同时填 `support`（这条锚点支持什么）与 `verification`，不要留到最后补。

### 步骤 4 — 填卡片（约 15 次请求）

按 `output_contract` 的字段逐个填。每条笔记对象至少含：

```json
{"claim_id": "C-FD-01", "claim": "...", "claim_type": "measured_result",
 "certainty": "explicit", "evidence_ids": ["E-0007"], "conflict": false}
```

- `claim` 写成可被单条锚点支持的最小陈述。一句话里塞进"方法条件 + 数值 + 比较方向"就必须配多个锚点。
- 作者的话（`author_claim`）、实测结果（`measured_result`）、你的解读（`inferred`）三者不得混写成一句。
- 找不到就写 `not_reported` 并附 `search_record`；读不准就写 `uncertain`。**任何情况下都不许用常识补齐论文没写的内容。**
- **没读过不等于没报告**：`not_reported` 的前提是你真的在明确范围内搜过（见 §四之一）。时间不够、来不及读、跳过附录，都不是 `not_reported`。

字段语义、枚举取值与状态判定见 [references/field-dictionary.md](references/field-dictionary.md)。

### 步骤 5 — 复核（约 8 次请求，不可省）

对每条 `explicit`/`derived` 的证据做一次**只重开锚点位置**的核对（`sed -n` 读 `/app/work/pages/pNN.txt` 即可，成本很低），逐项确认：

1. 锚点**蕴含**该论断，而不只是提到了同一主题；
2. 数字同时核对：数值、单位、分母、误差/置信区间、数据集或人群、基线、比较方向、时间点；
3. 引文逐字无误（见下面的机检）；
4. 结论依赖"方法条件 + 实验结果"两处时，两个锚点都在。

**引文机检（必做，一次命令覆盖全部证据）：**

```bash
python /skills/weekly-skill/scripts/check_quotes.py /app/output/result.json --pages /app/work/pages
```

它把每条 `quote` 与对应页文本做规范化后的子串比对。退出码非 0 时，逐条改成原文片段，或把该条改为 `quote: null` + `excerpt`，重跑到 0。**不要靠肉眼判断"看起来一样"**——转述、省略号拼接、把 `β`/`λ` 写成 `beta`/`lambda` 都会被抓出来。

核对不通过：先修 `claim` 使其与锚点相符；修不了就降级 `certainty`，并把问题写进 `uncertainties`。**被实质论断引用的证据里只要有一条未验证，`status` 就不能是 `success`**（未被任何论断引用的辅助锚点只产生 orphan 警告，不阻断 success）。

### 步骤 6 — 先交付 partial，再增量完善

`result.json` 一有可用内容就落盘（哪怕只有前半部分章节），之后每完成一个章节覆盖一次。中途被预算打断时，磁盘上必须已经有一份诚实的、结构完整的 partial 结果。

同时产出：

- `paper_note.md`：按论文真实章节层级组织，行内标注 `[E-003]`；
- `evidence_index.md`：证据 ID、对应 claim ID、文件、页码、章节、定位、支持内容、核验状态。

两者都要在 `result.json` 的 `artifacts` 里登记（相对 `/app/output` 的路径）。

### 步骤 7 — 自检

```bash
python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json --case /input/case.json --output-dir /app/output
```

看**退出码**，不只看输出：`0` 无错误、`1` 有错误、`2` 用法或读写错误。引文机检（步骤 5 的 `check_quotes.py`）同样要求退出码 0，两个命令都过才算收尾。

输出行分三段，含义不同，不要混用：

**`contract=`（官方契约规则）**

| 状态 | 含义 |
|---|---|
| `contract=validated` | 用支持的 schema 子集（type/properties/required/enum/const/items/additionalProperties）逐项比对通过 |
| `contract=partial(unsupported keywords)` | 已比对支持的部分，但 contract 用了未支持的关键字（如 `pattern`、`anyOf`），**这些部分没有验证** |
| `contract=NOT-validated` | contract 形态无法识别，**完全没有做契约校验**，只跑了本地规范检查 |
| `contract=not-checked` | 没传 `--case`，或 case.json 里没有 contract |

**`local=`（本 Skill 自己的结构规则）**：`local=passed` 只表示 claim/evidence 链接、certainty 义务、artifact 登记这些本地规则通过，与官方契约无关。

**`status_rules=`（本地状态规则到底有没有生效）**

| 取值 | 含义 |
|---|---|
| `applied` | 本地四态规则生效（官方 status 未声明，或官方值落在本地四态内） |
| `skipped(contract-specific value)` | 官方 status 用了自定义值（如 `ok`），契约枚举已管住，本地 success/partial 一致性规则**未应用** |
| `absent` | 结果里没有 status 字段，本地状态规则无从应用 |

只有 `contract=validated` 才能对外说"契约已核对"。校验器不能判断锚点是否真的蕴含论断，那仍需人工复核。

## 三、异常处置手册

| 情况 | 检测信号 | 处置 | 必记字段 |
|---|---|---|---|
| 扫描件无文本层 | 提取结果近空或全是乱码 | 渲染该页 + 声明过的 OCR；逐页确认 | `extraction_method`、`extraction_issues` |
| 加密 / 权限受限 | `is_encrypted`、打开报错 | 能读元信息就只交元信息 + `partial`；完全读不了交 `failed` | `status_reason` |
| 双栏错序 | 句子跨栏断裂、行首尾不相接 | 按栏裁剪渲染或按页取文本块重排，不要直接引用拼接文本 | `extraction_issues` |
| 图表/公式缺失 | 图区空白、公式成乱码 | 以正文描述与表注为锚点，并标注"图不可读" | `uncertainties` |
| 超长文（>60 页） | 页数超预算 | 先做结构图 + 每章 1 条要点，再按重要性加深；交 partial | `coverage` |
| 非中文/多语论文 | 语言检测 | 术语保留原文并给中文对照，避免意译失真 | `paper.language` |
| 补充材料 | 有 SI/附录 | 与正文分开登记，不混入主论证 | `paper.sections` |
| 页眉页脚污染 | 每页重复字符串 | 提取后先清理再切片，避免污染引文 | `extraction_issues` |

## 四、状态判定

| status | 条件 |
|---|---|
| `success` | 交付齐全，且**被实质论断引用的**证据全部 `verification=verified`、无 `uncertain` 论断、无未解冲突 |
| `partial` | 有可用产出，但覆盖不全 / 提取降级 / 引用证据未验证 / 仍有冲突项 |
| `failed` | 论文无法读取，或无法产出任何可靠结果 |
| `refused` | 任务要求编造或伪造科学内容 |

非 `success` 必须在 `status_reason`、`uncertainties`、`change_record` 中写清：原因、受影响的字段或页码、已完成范围、人工接管的具体位置。若 contract 是 strict 且不声明这些字段，就把说明写进官方允许的字段或 `paper_note.md`，不要为了塞说明而破坏官方结构。

### 四之一、未阅读 ≠ 未报告

这两件事必须分开记，混写等于伪造：

| 情况 | 怎么记 | status |
|---|---|---|
| 在明确范围与关键词下**真的搜过**，确认论文没写 | `certainty: not_reported` + `search_record`（scope / terms / result / conclusion） | 可以是 `success` |
| 时间不够或主动跳过，**根本没读**那一节 | 不建 claim；在 `uncertainties` 列出未覆盖章节，`status_reason` 写明停在哪 | 必须 `partial` |
| 读了但读不准（OCR 模糊、公式缺字、图不可读） | `certainty: uncertain` + `reason` | `partial` |

写 `not_reported` 前先自问：能不能说出搜索范围（哪几节、哪几张表）和关键词？说不出来，那就是"没读"，不是"没报告"。

因预算停止时，在 `change_record` 记一条，把停止点写死：

```json
{"action": "stop", "target": "coverage", "reason": "剩余 6 次请求，Sec.5 与 Appendix B 未读", "at": "budget"}
```

## 五、预算纪律

**按时间切段，不要按请求数均分。** 900 秒是硬约束，请求数常常还没用完就先超时。

| 时间节点 | 必须完成 | 到点没做完怎么办 |
|---|---|---|
| 15% | 契约骨架 + 体检 + task 清单 | 跳过体检细节，先落骨架 |
| 50% | 研究问题、数据、方法、主要发现、局限的第一版（含证据） | 只写已读章节；**未读章节写进 `uncertainties` 与 `status_reason`，`change_record` 记停止点，`status=partial`。不要标 `not_reported`** |
| 75% | 其余章节 + 复核 + 引文机检 | 停止扩章，转去收尾 |
| 90% | `paper_note.md`、`evidence_index.md`、校验通过 | 只修校验错误，不再新增内容 |

**硬止损**：剩余请求 ≤8 或剩余时间 ≤15% 时冻结范围——不再读新章节，把已有内容写成诚实的 `partial`，在 `status_reason` 写明停在哪、人工从哪接手。一个诚实的小结果，比一个超时被截断的大结果得分高。

其余纪律：

- 上下文只放**切片**：先 `grep -n` 定位，再 `sed -n 'a,bp'` 取窗口；不 `cat` 全文。
- 同一页不重复提取：已落盘到 `/app/work/pages/`。
- 越接近上限，越优先保住研究问题、方法条件、主要发现、局限与全部锚点。

## 六、本 Skill 的文件

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口与工作流 |
| `references/evidence-rules.md` | 锚点格式、粒度、假锚点、数值核验、冲突与搜索记录 |
| `references/output-schema.md` | contract 优先的字段映射与结果骨架 |
| `references/field-dictionary.md` | 字段字典、枚举、状态判定、机检/人工边界 |
| `scripts/contract_schema.py` | contract 解析与 schema 子集校验（标准库，无第三方依赖） |
| `scripts/init_result.py` | 从 `case.json` 生成按声明类型填充的结果骨架 |
| `scripts/validate_result.py` | 结果自检（契约子集 + 本地规范两层，分别报告） |
| `scripts/check_quotes.py` | 引文机检：逐条验证 `quote` 是原文页文本的子串 |
| `scripts/check_skill_package.py` | 提交包自检（文件数、大小、UTF-8、符号链接、frontmatter） |
| `references/windows-setup.md` | 本地开发与提交准备说明 |

## 七、最小调用示例（示意，非正式案例结果）

输入：平台给出 `/input/case.json`（含 `case_id`、`output_contract`）与一篇论文 PDF。

调用：`python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --out /app/output/result.json`，然后按上文步骤 1–7 执行。

示意输出片段（仅为接口说明）：

```json
{"claim_id": "C-FD-02",
 "claim": "在 Table 2 的完整数据集中，方法 A 的准确率比基线高 2.1 个百分点（78.4% vs 76.3%），测试集为 X，未报告置信区间。",
 "claim_type": "measured_result", "certainty": "explicit",
 "evidence_ids": ["E-0011", "E-0004"], "conflict": false}
```

其中 `E-0011` 锚定 Table 2 的数值，`E-0004` 锚定测试集构成——数值与分母来自两处，所以给了两个锚点。此片段为格式示例，不是任何正式案例的答案。
