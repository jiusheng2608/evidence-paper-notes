---
name: literature-knowledge-graph
description: 从真实论文材料（JATS/XML 正文）构建带逐条证据的文献知识图谱。抽取研究者、材料、方法、任务、指标、结论等实体，建立有方向、有条件、有原文短引支撑的关系，处理跨段与跨篇的别名对齐（含明确不得合并的冲突），并导出可重解析的 JSON/JSON-LD/N-Triples 与至少 3 条可执行查询结果。当用户需要把一批论文转成可查询、可回溯的实体-关系图谱，或需要核对某个实体/关系在原文哪一句时使用。所有结论必须能回到 (source_id, paragraph_id, 原文短引)，不接受凭常识补全的实体与关系。
---

# 文献知识图谱构建

把一批真实论文材料转成**每个节点和每条边都能回到原文某一段某一句**的实体-关系图谱，并支持真实查询。

核心立场：**模型只负责提出候选，脚本负责证伪。** 任何无法在声称段落中重新定位的引文、任何无法在原文中找到的数值、任何只在字面相同就打算合并的实体，都会被脚本拒绝并记录原因。被拒绝的候选不静默丢弃，全部进入 `build_report.json` 供复核。

## 何时使用

- 输入是论文正文（JATS XML、或含正文段落的 JSON），需要产出结构化知识图谱；
- 需要回答"某方法在哪些论文中被使用、效果如何、原文哪一句支撑"；
- 需要跨篇处理同名/别名/缩写/同名不同指称；
- 需要把图谱交给别人复核，且复核者要能一键跳回原句。

不适用：纯摘要级问答、文献翻译、参考文献格式化、LaTeX 排版。这些属于其他任务边界，不要用本 Skill 的图谱结构去替代。

## 输入

平台在运行期提供：

| 文件 | 作用 |
|---|---|
| `/input/case.json` | 案例标识、任务说明、`output_contract`（必填输出字段） |
| `/input/task.md` | 人读的任务描述 |
| `/input/corpus-manifest.json` | 各篇 `source_id`、DOI、作者、许可、来源哈希 |
| `/input/primary-material.json` | 第一篇原始材料（含 JATS XML 正文） |
| `/input/secondary-material.json` | 新增的第二篇材料 |
| `/input/material.json` | 两篇正文段落的汇总索引（仅索引，不含正文时以两篇 material 为准） |

这些是已知案例的文件名，不是所有案例的硬性文件清单。若预期文件缺失，`ingest.py` 会在实际输入目录中查找包含 JATS XML 的其他 `.json`/`.xml`，记录 `MATERIAL_DISCOVERED`、文件名与来源身份的不确定性；只能使用真实找到的内容，不按文件名补造第二篇。

**根级 DOI/title/authors 只属于第一篇。** 不得把根字段套到第二篇；`ingest.py` 会比对并写入 `ROOT_METADATA_MISMATCH` 警告。

位置语义：**段落 ID 是组织方 JATS 的 `@id`，不是 PDF 页码。** 本包不提供 PDF 页码，禁止把自己编的"第 1 页"称作原 PDF 页码。若某段没有 `@id`，`ingest.py` 会生成 `gen-xxxx` 并标记 `paragraph_id_origin=generated`，报告中必须如实说明。

## 输出

写入 `/app/output`：

| 文件 | 内容 |
|---|---|
| `graph.json` | 节点、边、合并记录、不得合并记录、计数 |
| `graph.jsonld` | JSON-LD（`@vocab` 简写），可被 rdflib 等重解析 |
| `graph.nt` | N-Triples 最小三元组集 |
| `queries.json` | 5 条真实执行的查询：结果子图 + 证据 + 无法确定项 |
| `validate_report.json` | 独立校验结果（C01–C14，含 result.json 一致性） |
| `build_report.json` | 被拒绝的候选及拒绝原因 |
| `result.json` | 按 `case.json:output_contract` 回填，含 `case_id`、status、`queries`（**恒为列表**）、`queries_meta`、sources、uncertainty、change_log |

## 工作流（闭环）

```
实际输入
  → ① 段落化      ingest.py            读真实文件，落 paragraphs.json
  → ② 候选抽取    模型按 references/claim-spec.md 写 claims.json
  → ③ 证伪入图    build_graph.py       逐条重定位引文，不合格即拒绝
  → ④ 查询         query.py             在图上真跑 5 类查询
  → ⑤ 独立校验     validate_graph.py    C01–C13，不复用 build 中间态
  → ⑥ 契约回填     run_case.py          按 output_contract 映射，未映射项如实登记
```

一条命令跑完 ①③④⑤⑥（②由你完成）：

```bash
python scripts/run_case.py --input /input --work /app/work --out /app/output
```

只重跑查询与校验（改了 claims 之后仍建议整跑）：

```bash
python scripts/run_case.py --input /input --work /app/work --out /app/output --skip-build
```

## 第 ② 步：如何写 claims.json

这是唯一需要模型判断的环节。**先读段落，再写候选；每写一条，必须能指出它在哪一段哪一句。**

最小结构（完整字段见 `references/claim-spec.md`）：

```json
{
  "entities": [
    {"type": "Method", "canonical": "message-passing neural network",
     "aliases": ["MPNN"],
     "mentions": [{"source_id": "S1", "paragraph_id": "p-m-1",
                   "quote": "the message-passing neural network (MPNN, hereafter MPNN)"}],
     "attributes": [{"name": "compound_count", "value": 4210, "unit": "compounds",
                     "source_id": "S1", "paragraph_id": "p-m-2"}]}
  ],
  "relations": [
    {"type": "OUTPERFORMS", "subject": "Method:message-passing neural network",
     "object": "Method:random forest",
     "evidence": [{"source_id": "S1", "paragraph_id": "p-r-1",
                   "quote": "MPNN outperformed RF on the PRISM dataset under 10-fold cross-validation"}],
     "conditions": "PRISM 数据集，10-fold 交叉验证", "asserted_by": "authors"}
  ],
  "merges": [
    {"kept": "Method:message-passing neural network", "absorbed": ["Method:MPNN"],
     "basis": "abbrev_expansion",
     "evidence": [{"source_id": "S1", "paragraph_id": "p-m-1",
                   "quote": "the message-passing neural network (MPNN, hereafter MPNN)"}]}
  ],
  "non_merges": [
    {"a": "Dataset:PRISM", "b": "Method:PRISM", "reason": "same_surface_diff_referent",
     "evidence": [{"source_id": "S1", "paragraph_id": "p-m-2", "quote": "the PRISM dataset, which contains 4210 compounds"},
                  {"source_id": "S2", "paragraph_id": "p2-abs-1", "quote": "We present PRISM, an open-source Python package"}]}
  ]
}
```

三条硬规矩：

1. **canonical 是身份键。** 同类型 + 同 canonical 视为同一实体，会被合并。所以同名不同指称时，canonical 必须带限定词（`PRISM` vs `PRISM (S2 baseline)`），并在 `non_merges` 里写清为什么不能合并。
2. **引用要写全 `Type:label`。** 只写 `PRISM` 会被判为歧义并拒绝（`AMBIGUOUS_REFERENCE`）——这是故意的，防止静默选错节点。
3. **区分 stated 与 inferred。** 材料里明说的写 `provenance_kind: "stated"`；你的推断必须写 `"inferred"`，并会在查询 Q5 与 `uncertainty` 里单独列出。把推断写成事实是最严重的错误。

## 抽取纪律

| 做 | 不做 |
|---|---|
| 只抽在正文里**真实出现**的实体 | 用常识补"应该存在"的实体 |
| 关系必须有同一段的可定位短引 | 用两篇各一句拼出一条"优于"结论 |
| 数值原样转录，单位沿用原文 | 做单位换算、跨篇数值合并 |
| 作者自述与他引转述分开（`asserted_by`） | 把综述里的"某某报道"当成本文直接实验 |
| 同篇内的缩写/全称显式声明才合并 | 仅凭"随机森林""血清样本"这类通用词跨篇合并 |
| 未报告、冲突、无法判断显式写入 `uncertainty` | 用"可能""大致"含糊过去 |

## 拒绝清单（build 阶段自动执行）

共 **19** 个拒绝码，全部写入 `build_report.json: rejected[].reasons`，不静默丢弃。

### 证据类

| 代码 | 含义 |
|---|---|
| `SURFACE_NOT_GROUNDED` | canonical/别名未出现在所引原句 |
| `QUOTE_NOT_IN_SOURCE` | 引文在该段中找不到（含空白归一化后仍找不到） |
| `SOURCE_NOT_FOUND` | source_id 或 paragraph_id 不存在 |
| `NO_EVIDENCE` | 边/实体没有证据 |
| `EDGE_SURFACE_NOT_GROUNDED` | 证据句既未提主体也未提客体 |
| `ATTR_VALUE_NOT_IN_SOURCE` | 数值未在原文出现 |
| `ATTR_SOURCE_NOT_FOUND` | 数值属性声明的段落不存在 |

### 语义类

| 代码 | 含义 |
|---|---|
| `REVERSED_DIRECTION` | 客体先于主体且无被动标记，疑似方向写反 |
| `NEGATION_MISMATCH` | 否定句支撑了肯定型关系 |
| `CROSS_PAPER_NOT_ALLOWED` | `OUTPERFORMS` 等要求同条件的关系统用了两篇证据 |
| `SELF_LOOP` | 边的两端是同一节点 |

### 结构类

| 代码 | 含义 |
|---|---|
| `BAD_TYPE` | 实体类型不在受控词表内 |
| `BAD_RELATION_TYPE` | 关系类型不在受控词表内 |
| `EMPTY_CANONICAL` | 实体缺少 canonical |
| `AMBIGUOUS_REFERENCE` | 同名多类型，引用未加类型前缀 |
| `REF_NOT_FOUND` | 引用解析不到节点（实际输出为 `SUBJECT_REF_NOT_FOUND` / `OBJECT_REF_NOT_FOUND`） |
| `TYPE_MISMATCH` | 试图合并两个不同类型的节点 |
| `DUPLICATE_EDGE` | 同类型同两端同首证据的重复边 |
| `FORBIDDEN_MERGE_BASIS` / `UNKNOWN_MERGE_BASIS` | 合并依据属禁止值或不在允许表内 |

## 预算与稳定性

平台给 64 次模型请求 / 900 秒 / 单次回复 16384 token。设计上：**读一遍材料 → 写一次 claims → 跑两次脚本**。脚本不调用模型，重跑不耗预算。

建议顺序：

1. `ingest.py` 先跑，看 `ingest_report.json` 的段落数与警告；
2. 分批读段落（按 `source_id` + `section` 分块），边读边写 claims 的对应片段；
3. 写完立刻 `build_graph.py`，看 `rejected`——被拒绝的通常是引文抄错或方向写反，改 claims 比改代码快；
4. `query.py` + `validate_graph.py` 通过后，再决定是否扩充实体类型覆盖。

**先落盘再改进**：哪怕只有 5 个节点，也要先产出合法的 `result.json`，再迭代。

## 异常处理

| 情况 | 处理 |
|---|---|
| 材料文件缺失 | `ingest.py` 记 `MATERIAL_MISSING`，status 降为 `partial`，不编造内容 |
| JATS 解析失败 | 记 `JATS_XML_PARSE_ERROR`，跳过该篇并说明，不猜正文 |
| 段落无 `@id` | 生成 `gen-` ID 并标 `paragraph_id_origin=generated` |
| 无 DOI | 记 `DOI_MISSING`，跨篇对齐降级为"仅显式别名可合并" |
| 同名实体 | 引用必须带 `Type:` 前缀；无法判定时写 `non_merges` 而非硬合并 |
| 关系证据冲突 | 保留两条边，类型用 `CONTRADICTS`，不取平均、不择一 |
| 查询无结果 | `queries.json` 中该条 `results: []` 且 `undetermined` 写明原因，不留空 |

## 自检

```bash
python scripts/validate_graph.py --out /app/output --work /app/work
```

退出码 0 = 无 error；4 = 有 error。报告里每条 finding 都带 `code` 与定位，可直接回到 claims 修。

### 退出码约定

| 码 | 含义 | 出现在 |
|---|---|---|
| 0 | 成功 | 全部脚本 |
| 2 | 输入目录不存在 | `ingest.py` |
| 3 | 无可用段落 | `ingest.py` |
| 4 | 必需产物缺失或校验不通过 | `build_graph.py` / `query.py` / `validate_graph.py` |
| 6 | 最终 status=failed（仅 `--strict`） | `run_case.py` |

`run_case.py` 默认恒返回 0，因为平台以 `result.json` 为事实来源，不应把"部分完成"当成崩溃；
各子步骤的真实退出码记录在 `result.json: run_steps` 里。需要脚本级失败信号时加 `--strict`。

## 目录

```
SKILL.md
agents/openai.yaml            可选：仅在评测器需要 OpenAI 风格工具声明时提供
environment/resources.yaml    资源入口：打包文件清单 + 预装运行时
references/
  claim-spec.md               claims.json 字段规格
  entity-relation-vocab.md    实体类型与关系类型受控词表
  alignment-rules.md          别名/缩写/同名对齐与不得合并规则
  evidence-binding.md         证据定位、偏移修正、强度与模态
  output-contract.md          result.json 与 output_contract 映射
  exceptions.md               异常与降级处置
scripts/
  kg_core.py                  文本工具、JATS 解析、ID、词表（仅标准库）
  ingest.py                   ① 段落化
  build_graph.py              ③ 证伪入图
  query.py                    ④ 查询
  validate_graph.py           ⑤ 独立校验
  run_case.py                 端到端
```

## 已知边界（不要夸大）

- 方向核对是**语序启发式**，不是句法分析：被动语态识别依赖标记词表，长句嵌套可能误判；
- 否定检测是**词表匹配**，双重否定、条件句中的否定可能漏检；
- 实体类型判定依赖 canonical 用词，未见过的领域术语可能落错类型；
- 跨篇合并只在有显式别名/共享外部 ID 时才允许，因此**召回偏低但不会错并**——这是刻意的取舍；
- 本 Skill 不产生任何平台分数，`tests-local/` 的合成测试结果不能当作官方固定案例的表现。
