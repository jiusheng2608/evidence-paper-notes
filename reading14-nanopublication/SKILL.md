---
name: nanopublication-claims
description: >
  Turn a scientific paper into evidence-bound nanopublications: split prose into
  atomic, individually checkable claims; bind each claim to a verbatim minimal
  quote with page/paragraph/character location; record provenance and
  publication info; mint a stable content-addressed URI per claim; export
  machine-readable TriG + JSON-LD + result.json with honest status and
  uncertainty. Use when the task asks for nanopublications, claim extraction,
  assertion/evidence alignment, knowledge-unit structuring from a PDF or paper,
  or "answer with evidence" reading tasks. 中文触发：纳米出版物、断言拆解、
  证据绑定、知识单元、结构化抽取、论文结论可核验。
license: MIT
metadata:
  version: "0.1.0"
  schema: "claim-spec/0.1"
  python: ">=3.9, standard library only"
---

# Nanopublication: 拆断言 · 绑证据 · 可回溯

## 这个 Skill 解决什么

把论文里的一段结论变成**一条条可以单独判真假的断言**，每条断言绑定**最小充分证据片段**和**原文位置**，再导出成**机器可直接解析**的结构（TriG / JSON-LD / result.json），并给出**诚实的运行状态与不确定性**。

它不替你做阅读理解。语义判断由你（Agent）完成，写入 `claims.json`；脚本只做确定性的事：定位引文、生成 URI、序列化、校验。**两者分工固定，不得互相越界**——脚本绝不补写断言，你也绝不自称校验通过。

## 运行环境（Runtime contract）

| 位置 | 内容 |
|---|---|
| `/input/case.json` | 官方案例输入；`output_contract` 字段定义必须回填的字段名 |
| `/input/task.md` | 该案例的任务说明；决定要抽哪些断言 |
| `/app/work/` | 中间产物：`pages.json`（逐页文本）、`claims.json`（你写的断言） |
| `/app/output/` | 交付：`result.json`（必须含 case_id 与全部 output_contract 字段）、`nanopubs.trig`、`nanopubs.jsonld`、`claims.jsonl`、`evidence_index.json`、`validation_report.json`、`manifest.json`、`summary.md` |

预算：64 次模型请求 / 900 秒 / 单次回复 16384 token。**先落盘可交付的部分结果，再迭代**；不要为了凑满断言耗尽预算。

## 五步闭环

### 1. 读真实输入（不要根据标签猜内容）

```bash
python scripts/ingest.py --case /input/case.json --task /input/task.md --out /app/work
```

产出 `pages.json`：每份材料的 sha256、页数、逐页文本、抽取方法、是否有文本层。
先看 `status`：`no_material`（找不到材料）或 `ocr_required`（无文本层）时**不要继续编造**，按 `references/exceptions.md` 降级并在 `result.json` 里写清 `stuck_at`。

同时读 `case.json` 的 `output_contract`，记下它要求的字段名——`build_nanopubs.py` 会自动回填，但你要在最后核对一遍没有 `null`。

### 2. 拆断言（`references/atomicity-rubric.md`）

一条断言 = 一个主语 + 一个关系 + 一个宾语 + 可枚举的限定条件，**单独看能判真假**。

- 复合句按并列/因果拆开：`A 升高 B 并降低 C` → 两条。
- 条件、剂量、时间、细胞系、物种进 `qualifiers`，**不要塞进主语字符串**。
- 模态词必须保留：`may / suggest / indicate / likely` → `modality`，`status: hypothesis`。**不得把 "may" 写成 "demonstrates"**。
- 相关性不得升格为因果：`associated with` 不能写成 `causes`。
- 定量结果把数值和单位放 `object.value` / `object.unit`，不要留在文字里。

### 3. 绑证据（`references/evidence-anchoring.md`）

- `quote` 必须是**原文逐字片段**（脚本会做空白归一化后在指定页查找，找不到即失败）。
- 片段要**刚好够**支撑断言：包含主语、关系、宾语的关键词，不额外拖入无关句子。
- 必须给 `page`（PDF 物理页码）；能定位段落给 `paragraph`。
- 区分 `support: direct | indirect | inferential`——原文直接陈述 vs 需要一步推理。
- 图表证据：`figure_table: "Fig. 2b"`，并把图注原文作为 quote。

### 4. 生成 nanopublication

```bash
python scripts/build_nanopubs.py --case /input/case.json \
    --pages /app/work/pages.json --claims /app/work/claims.json --out /app/output
```

`claims.json` 的写法见 `references/claim-spec.md`。脚本会：定位引文并回填字符偏移、生成三图结构（assertion / provenance / pubinfo）+ 声明节点、按内容哈希铸造稳定 URI、回填 `output_contract` 字段、写 TriG 与 JSON-LD。同一断言重复出现时按内容指纹合并，复用同一 URI，不重复生成图块。

URI 规则：`https://w3id.org/np/RA<43 位 base64url>`，对**断言三元组 + 证据定位**做双重 SHA-256，**不含时间戳**，所以同一论文同一断言重复运行得到同一 URI，不同断言必然不同。详见 `references/nanopub-model.md`。

### 5. 校验并如实报告

```bash
python scripts/validate.py --case /input/case.json --pages /app/work/pages.json \
    --claims /app/work/claims.json --out /app/output
```

校验器**不 import 任何构建代码**：断言图构造与证据签名在 `validate.py` 里独立重写，任何一侧改动都会让两边对不上而报错。它重读原始 `case.json` / `claims.json` / `pages.json`，并重新解析 `nanopubs.trig` / `nanopubs.jsonld`，不把 `result.json` 当证据。

- **C04**：从 `claims.json` 独立重建 payload 复算 URI；`run_at` 强制设为 1970，时间戳一旦混入哈希立刻失败。
- **C15**：只读 TriG 产物（断言三元组 + `npx:quote/page/paragraph` + `oa:hasSource` + `npx:supportType`），反推 URI——手改产物、删图块、改字面量都会被这一项抓到。
- **C04a/C04b**：claims 数量、nanopub 数量显式比对，任何地方都不用 `zip` 静默截断。
- **C16**：provenance/pubinfo 里 `page`/`paragraph`/`charStart`/`charEnd` 必须是规范 `xsd:integer`，`evidenceVerified` 是 `xsd:boolean`，`endedAtTime`/`created` 是 `xsd:dateTime`；把页码改成字符串或浮点会被这一项抓到。

### 退出码

| 码 | 出处 | 含义 | 怎么办 |
|---|---|---|---|
| 0 | ingest / build / validate / run_case | 成功（validate 允许 warning） | — |
| 1 | validate | 有 error | 逐条修 `claims.json` 后重跑，别手改 `result.json` |
| 2 | validate | 输入缺失或 JSON 非法 | 先修输入文件 |
| 3 | ingest / run_case | 找不到可读材料 | 核对 `case.json` 里的材料路径，`status: stuck` + `stuck_at: no_material` |
| 4 | ingest / run_case | 无文本层（扫描件），需要 OCR | 先 OCR 再重跑；`stuck_at: ocr_required`，不要凭图像猜内容 |
| 5 | build | `claims.json` / `case.json` 结构不合规或 JSON 非法 | 按 `claim-spec.md` 补齐；`detail` 指出 `$.claims[n]` |
| 6 | build | 找不到 `claims.json` | 先写文件 |
| 7 | run_case | 材料已读但还没写 `claims.json` | 读材料 → 写 `claims.json` → 重跑；`stuck_at: claims_not_authored` |

一键串联：`python scripts/run_case.py`（ingest → build → validate）。提前退出时（3/4/7）都会在 `/app/output/result.json` 留下 `status: stuck` 的记录与 `next_suggestion`，不会留下空目录。

`run_case.py` 每次重新读取真实材料。若案例、任务或材料哈希已变，而 `/app/work/claims.json` 仍是旧稿，会停在 `claims_stale`；先按新 `pages.json` 重写断言，不能沿用前一个案例的定位。首次运行返回 `claims_not_authored` 后，请先读 `pages.json`，按任务范围选出证据充分的原文句，逐条写 `claims.json`（格式见 `references/claim-spec.md`），再运行一次。不要把首次停顿当作已完成交付。

## 输出必须诚实

`result.json` 的 `status` 只能取 `success | partial | stuck | failed`：

| 情形 | status | 要求 |
|---|---|---|
| 全部断言证据已定位、校验无 error | `success` | — |
| 部分断言无法定位证据 / 材料缺页 | `partial` | `uncertainty` 列出受影响 claim_id |
| 材料缺失、无文本层、需要 OCR | `stuck` | `stuck_at` + `next_suggestion` |
| 运行失败 | `failed` | 保留已落盘的中间产物 |

禁止：把无法判断写成事实；把 synthetic 测试当官方结果；声称"通过固定案例"；编造 DOI、页码、实体 ID、评分。

## 何时不要用

- 只要翻译/摘要，不需要断言级结构 → 用普通阅读流程。
- 需要构建全领域知识图谱（实体消歧、大规模对齐）→ 本 Skill 只覆盖单篇论文的断言级知识单元。
- 输入无文本层且无 OCR 工具 → 直接 `stuck`，不要凭图猜。

## 目录

```
SKILL.md
scripts/        np_core.py ingest.py build_nanopubs.py validate.py run_case.py
                relation_vocab.json
references/     claim-spec.md field-dictionary.md nanopub-model.md
                atomicity-rubric.md evidence-anchoring.md exceptions.md
environment/    resources.yaml
```

## 验证状态（截至 0.1.0）

| 项 | 状态 | 说明 |
|---|---|---|
| 合成回归 | **已验证** | 5 套件、51 项用例（18+5+7+17+4）全部通过；材料为自造文本与自造 PDF |
| 官方固定案例 | **unavailable** | 平台未提供案例文件，本 Skill 从未在官方案例上运行；不声称通过 |
| 评测镜像 | **未核实** | `/skills/weekly-skill`、`/input`、`/app` 的真实形态未知 |
| `output_contract` | **部分验证** | 已验证 `{fields:[...]}`、`[name,...]`、JSON Schema 三种合成形态；点号/数组路径与 `$ref` 不支持（会进 `unmapped` 并告警） |
| OCR | **仅验证降级** | 无文本层 → `stuck/ocr_required`（rc=4）；OCR 本身未实测，本机无 tesseract |
| 增益 / 评分 | **未测量** | 不写、不推测任何分数或对照结论 |

版本 0.1.0 · schema claim-spec/0.1 · 仅标准库，无网络依赖
