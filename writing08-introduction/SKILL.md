---
name: intro-related-work-writer
description: 起草或修订学术论文的「引言」与「相关工作」两节，并把每条主张绑定到输入材料中的证据单元与真实文献。当用户说「写引言」「帮我写 introduction」「整理相关工作」「related work 分组比较」「从这些材料推研究空白」「核对贡献和结论是否对得上」「补引用/查引用是否真实」时使用；输入为论文全文/摘要/参考文献/实验结果的 PDF、Markdown 或纯文本，输出为可直接进入论文的两节稿件 + 逐句证据表 + 复核单。不用于逐句语言润色、方法与实验章节写作、参考文献格式转换或文献翻译。
license: 仅用于本赛题提交与本地复核
---

# 引言与相关工作写作

## 0. 这个 Skill 解决什么

基础 Agent 写引言，最常见的四类失败不是"文笔差"，而是**结构塌陷**：

| 失败 | 表现 | 后果 |
|---|---|---|
| 背景空转 | "近年来 X 受到广泛关注" 开头，通篇没有具体技术约束 | 评审看不出为什么现在要做 |
| 相关工作逐篇摘要 | A 做了什么、B 做了什么、C 做了什么，按年份排 | 没有比较维度，读者得不到判断依据 |
| 空白无依据 | 直接断言"目前尚无研究" | 空白不是从已引文献推出的，站不住 |
| 贡献与正文脱节 | 贡献写了三条，正文只有两条有证据 | 夸大，评审一查就崩 |

本 Skill 的做法是**把"材料事实"和"写作生成"物理分开**：先用脚本把输入材料切成带编号的证据单元（ledger），再让模型只在证据单元上组织段落，最后由脚本反向核对每一句是否真的落在证据上。模型负责判断与措辞，脚本负责"这句话有没有依据"。

**核心承诺**：稿件里出现的每一个数字、每一条引用、每一句关于他人工作的转述，都能回到输入材料的某个具体位置；回不去的，会被标出来而不是被圆过去。

---

## 1. 什么时候该用 / 不该用

**该用**

- "根据这篇论文写引言和相关工作"
- "把这三篇的 related work 整理成按方法路线分组的比较"
- "从这些材料里推出研究空白，说明本文怎么填"
- "核对一下我的贡献列表和实验结果对不对得上"
- "这几条引用是真的吗，元数据齐不齐"

**不该用**（会误伤，请转交其他能力）

- 逐句语法/中式英语润色 → 语言润色类
- 写 Methods / Results / Discussion → 章节写作类
- 生成 `.bib`、DOI 补全、引用格式转换、去重 → 引用管理类
- 中英互译整篇论文 → 翻译类
- 只要一个标题、摘要或关键词 → 不需要本 Skill

---

## 2. 输入

运行期固定两个入口：

| 路径 | 内容 | 处理方式 |
|---|---|---|
| `/input/case.json` | 案例元数据、材料清单、`output_contract` | **动态解析**，不硬编码字段名 |
| `/input/task.md` | 体裁、语言、篇幅、引用格式、受众、特殊约束 | 逐条读，冲突时以 task.md 为准 |

材料文件由 `case.json` 指向（也可能与 `case.json` 同目录）。支持 `.pdf` `.md` `.txt` `.json` `.tex` `.csv` `.docx`。

PDF 先抽取全文；若 `pypdf` 的可读字符过少，脚本会尝试 `pdftotext` 并采用文本较完整的一份。若两者都很稀疏，检查扫描页或版面后再写作，不把稀疏抽取当成全文。双栏论文还要人工核对段落顺序、引用归属和图表文字。

**`output_contract` 必须运行时读**：三个固定案例的字段名不可预知，`ledger_extract.py` 会把 `contract.declared` 原样存进 ledger，`render_output.py` 再逐键映射。任何写死 `introduction` / `related_work` 的做法都会在某个案例上返回空。

---

## 3. 六步流程

工作目录 `/app/work`，交付目录 `/app/output`。脚本在 `/skills/weekly-skill/scripts/`。

### 步骤 0 — 建账本（脚本，无模型）

```bash
python /skills/weekly-skill/scripts/ledger_extract.py \
  --case /input/case.json --task /input/task.md \
  --out /app/work/ledger.json
```

产出 `ledger.json`：`units`（逐句证据，带 `U###` 编号与 `P<段>S<句>` 定位）、`refs`（参考文献表解析结果，带 `R###`）、`sources`（文件路径 + sha256 + 抽取方式）、`contract`、`stats`。

**读一次 `stats` 再决定怎么做**：

| 情况 | 判断 | 动作 |
|---|---|---|
| `units == 0` | 材料读不出（扫描版/加密/空） | 停止写作，输出 `status=blocked` + `limits`，**不要凭标题编内容** |
| `refs == 0` | 没有参考文献表 | 只能写"材料内互证"版本，所有外部引用位留空并标注 |
| `limitation_units == 0` | 材料没有限制类语句 | 空白必须降级为"作者判断"，显式标注，不得伪造缺口 |
| `stats.units < 30` | 材料过短（只有摘要） | 缩短篇幅，`limits` 写明"仅基于摘要" |

### 步骤 1 — 定计划（模型，1 次请求）

按 `references/02-outline.md` 的 schema 写 `/app/work/plan.json`。**这一步不许写散文**，只填结构：

```json
{"language":"zh",
 "sections":{
  "background":[{"slot":"B1","role":"context","units":["U001"],"note":"领域脉络"}],
  "related_work":[{"group":"G1","dimension":"电解质路线","members":[
      {"ref":"R001","support_units":["U012"],"takeaway":"…","limit_unit":"U020"}]}],
  "gap":[{"gap_id":"P1","type":"common_limitation","statement":"…","support_units":["U020"]}],
  "contribution":[{"cid":"C1","text":"…","evidence_units":["U031"],"anchors":["Fig. 2"]}]}}
```

校验：

```bash
python /skills/weekly-skill/scripts/outline_build.py \
  --ledger /app/work/ledger.json --plan /app/work/plan.json \
  --out /app/work/outline.json
```

`exit=2` 表示结构不成立（缺段、分组 <2、空白无限制类证据、贡献无方法/结果证据）。**先改 plan 再写正文**，不要带着结构缺陷往下走。

### 步骤 2 — 写初稿（模型，2–3 次请求）

按 `references/03-writing-rules.md` 写 `/app/work/draft.md`，四个二级标题：`## 研究背景` `## 相关工作` `## 研究空白` `## 本文贡献`（英文对应 Background / Related Work / Research Gap / Contributions）。

**每句主张句末尾加绑定标记**，这是全流程的关键约定：

```
锌离子电池在 −20 °C 下容量保持率降至 41%。{{U018|R003}}
```

- `{{U###}}`：这句的依据是哪个证据单元，可多个，逗号分隔
- `{{U###|R###}}`：同时声明引用了哪篇文献
- 过渡句/纯承接句可以不加，但不带标记的句子**不能含数字或引用**

### 步骤 3 — 绑引用（脚本，无模型）

```bash
python /skills/weekly-skill/scripts/cite_bind.py \
  --ledger /app/work/ledger.json --draft /app/work/draft.md \
  --out /app/work/bindings.json
```

检查：标记里的 `U###`/`R###` 是否存在；含数字或引用的句子是否漏绑；正文出现的 `(Zhang et al., 2021)` / `[3]` / `\cite{}` 是否已在标记中登记；文献元数据是否齐（作者/年份/来源）。

### 步骤 4 — 过负向闸（脚本，无模型）

```bash
python /skills/weekly-skill/scripts/guard_check.py \
  --ledger /app/work/ledger.json --draft /app/work/draft.md \
  --bindings /app/work/bindings.json --outline /app/work/outline.json \
  --out /app/work/guard.json
```

11 类负向检查，全部是"拿稿子对账本"，不引入外部知识：

| 代码 | 含义 | 级别 |
|---|---|---|
| `NUM_NOT_IN_SOURCE` | 稿中数字材料里没有 | error |
| `FABRICATED_REF` | 稿中引用材料里没有 | error |
| `GAP_UNSUPPORTED` | 空白句没绑限制类证据 | error |
| `CONTRIB_EVIDENCE_MISSING_IN_BODY` | 贡献的证据没在正文出现 | error |
| `SECTION_MISSING` | 四段有缺或过短 | error |
| `HEDGE_STRENGTHENED` | `may/suggest` 被写成 `prove/demonstrate` | warning |
| `NEGATION_DROPPED` | 原文的否定/未达成丢了 | warning |
| `CAUSAL_ADDED` | 新增原文没有的因果 | warning |
| `FUTURE_AS_DONE` | 未来工作写成已完成 | warning |
| `CHRONOLOGICAL_LIST` | 相关工作按年份罗列 | warning |
| `BACKGROUND_BOILERPLATE` | 背景空转且无技术约束 | warning |

`exit=2` 时**改稿重跑**，不要靠改结论绕过。

### 步骤 5 — 出交付（脚本，无模型）

```bash
python /skills/weekly-skill/scripts/render_output.py \
  --ledger /app/work/ledger.json --draft /app/work/draft.md \
  --bindings /app/work/bindings.json --guard /app/work/guard.json \
  --outline /app/work/outline.json --out-dir /app/output
```

产出：

| 文件 | 用途 |
|---|---|
| `manuscript.md` | 干净稿件（标记已剥离）+ 参考文献附录 |
| `evidence.json` | 逐句证据表：断言 → 单元 → 定位 → 来源 |
| `review.md` | 人工复核单：一句话一行，5 分钟能审完 |
| `canonical.json` | 完整内部记录：status / sources / uncertainty / changes / limits |
| `result.json` | 契约形状的结果，`case_id` + 全部 `output_contract` 字段 |

---

## 4. 输出字段

`result.json` 包含 `case_id` 与 `output_contract` 声明的字段。JSON Schema 的 `properties` 才是字段清单；若 `additionalProperties: false`，不增加额外的 `status`、`limits` 或 `_unmapped`。其余记录放 `canonical.json`。

字段映射规则（`render_output.py` 的 `FIELD_RULES`）：按字段名子串匹配到 13 个规范槽位之一（`introduction` / `related_work` / `research_gap` / `contributions` / `citations` / `sources` / `evidence` / `manuscript` / `uncertainty` / `changes` / `limits` / `status` / `case_id`）。匹配不上的字段写 `null`，在宽松契约下列入 `_unmapped`——**不猜、不硬塞**。`sources` 匹配 `sources` / `source` / `source_list` / `source_files` / `input_sources` / `sources_used` / `来源清单`；没有材料时写 `null`，**不写空数组冒充**。

`status` 取值：`ok`（无 error）/ `partial`（有 error 但仍有可交付内容）/ `blocked`（`units == 0`，材料读不出）。`blocked` 由 `decide_status()` 单点决定，`result.json`、`canonical.json`、`limits` 三处同源。映射到 handoff manifest 时必须转成 `partial` / `failed` / `stuck`——`complete` 会被枚举拒收，`success` 会直接 schema 校验失败。

---

## 5. 预算

| 步骤 | 模型请求 | 说明 |
|---|---|---|
| 0 建账本 | 0 | 纯脚本 |
| 1 定计划 | 1 | 只填结构 |
| 2 写初稿 | 2–3 | 背景+相关工作一次，空白+贡献一次，修订一次 |
| 3 绑引用 | 0 | 纯脚本 |
| 4 负向闸 | 0–1 | 读告警决定改哪句 |
| 5 出交付 | 0 | 纯脚本 |
| **合计** | **3–5** | 上限 8，留出返工余量（平台硬顶 64） |

无随机数、无时间戳进入任何 JSON，同输入重复运行字节一致（`run.log` 除外）。

---

## 6. 异常处理

| 异常 | 识别 | 处置 |
|---|---|---|
| 材料读不出 | `stats.units == 0` / `NEEDS_OCR` | 停止写作，`status=blocked`，`limits` 写"需 OCR/需人工提供文本"，**不猜内容** |
| 没有参考文献表 | `stats.refs == 0` | 只写材料内互证；外部引用位留空；`limits` 标注 |
| 引用查不到原文 | `refs[].resolved=false` 或 `UNRESOLVED_REF` | 保留引用但标 `待核`，进 `uncertainty` |
| 元数据不全 | `INCOMPLETE_METADATA` | 渲染时写"（年份缺失）"，不补造 |
| 材料里没有限制类语句 | `limitation_units == 0` | 空白降级为"作者判断"，显式标注 `[作者判断]` |
| task.md 没给篇幅 | 读不到字数约束 | 按 800–1200 词（中）或 600–900 词（英）出，`limits` 注明"篇幅为默认值" |
| 语言不明 | `guess_language == unknown` | 跟随材料主体语言；仍不明则用中文并注明 |
| 期刊格式未知 | task.md 无格式要求 | 默认 author-year，`limits` 注明"引用格式为默认" |
| 材料内部矛盾 | 两处数字/结论冲突 | 两处都保留，正文用限定表述，冲突写入 `uncertainty`，不擅自选一个 |
| 重复运行结果不同 | sha256 不一致 | 检查是否引入了时间/随机；脚本本身不含这两者 |

---

## 7. 不做的事

1. 不补造文献、作者、年份、期刊、DOI；
2. 不改写数字、单位、有效位；
3. 不把"可能/提示"写成"证明/证实"；
4. 不把未来工作写成已完成；
5. 不在材料之外新增贡献条目；
6. 不把相关工作写成逐篇摘要（必须分组 + 同维度比较）；
7. 不声称已通过官方固定案例——本地只跑合成材料。

---

## 8. 文件与依赖

```
SKILL.md
references/   00-intake 01-ledger 02-outline 03-writing-rules 04-related-work
              05-gap 06-contribution 07-citation 08-guard 09-output 10-checklist
scripts/      common.py ledger_extract.py outline_build.py cite_bind.py
              guard_check.py render_output.py frontmatter_check.py
templates/    manuscript.template.md plan.template.json result.schema.json
```

依赖：**Python 3.9+ 标准库**。可选增强：`pypdf`（PDF 文本，缺失时退 `pdftotext`）、`jsonschema`（schema 自检，缺失时跳过）。不依赖网络、不依赖任何模型 API。

自检：

```bash
python /skills/weekly-skill/scripts/frontmatter_check.py --skill /skills/weekly-skill/SKILL.md
```

版本：`1.0.0`（草案，本地合成材料验证，未经官方案例运行）
