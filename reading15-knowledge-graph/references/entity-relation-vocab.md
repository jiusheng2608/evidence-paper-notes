# 实体类型与关系类型受控词表

版本：`kg-vocab-1`。词表是**封闭**的：不在表内的类型会被 `C07_VOCAB` 判为 error。新增类型需同时改 `scripts/kg_core.py` 与本文件，并说明理由。

## 实体类型

| 类型 | 定义 | 典型表面形式 | 反例（不要归入） |
|---|---|---|---|
| `Researcher` | 作者或被引研究者 | 人名、姓名缩写 + et al. | 机构名（本词表暂不设 Institution） |
| `Material` | 材料、样品、药物、试剂、生物样本 | 化合物名、细胞系、抗体 | 数据集（→ `Dataset`） |
| `Method` | 方法、模型、算法、软件、技术 | 方法名、模型名、软件包名 | 指标（→ `Metric`） |
| `Task` | 任务、研究目标 | "property prediction"、"particle picking" | 结论（→ `Finding`） |
| `Metric` | 指标、度量 | RMSE、F1、AUC | 数值本身（数值放 `attributes`） |
| `Finding` | 结论、发现、主张 | 一句话式断言 | 方法（→ `Method`） |
| `Dataset` | 数据集、队列、语料 | 数据集名、cohort | 数据库软件（→ `Method`） |
| `Condition` | 实验条件、剂量、时间窗、人群 | "10-fold CV"、"37 °C" | 指标（→ `Metric`） |
| `Organism` | 物种、生物体 | 物种拉丁名 | 细胞系（→ `Material`） |

判定原则：**按它在原文中承担的论证角色分类，不按词性分类。** 同一个词在不同论文中可以是不同类型（例如 `PRISM` 在一篇是数据集、在另一篇是软件），此时它们本来就是两个节点，且必须写 `non_merge`。

## 关系类型

`跨篇` 列表示该关系是否允许把两篇的证据放在同一条边上。不允许的，一旦检测到多来源证据即拒绝。

| 类型 | 语义 | 方向 | 跨篇 | 适用条件必填 |
|---|---|---|---|---|
| `USES` | 主体在本文中使用该材料/方法/数据集 | agent → instrument | 允许 | 否 |
| `EVALUATES_ON` | 在指定数据集/任务/样本上评估 | method → dataset | 允许 | 建议 |
| `MEASURED_BY` | 结论/性能由该指标度量 | finding → metric | 允许 | 否 |
| `OUTPERFORMS` | 在同一可比条件下优于对照 | method → method | **禁止** | **是** |
| `COMPARES_WITH` | 与对照比较（不蕴含优劣） | method → method | 允许 | 建议 |
| `SUPPORTS` | 证据支持该结论 | finding → finding | 允许 | 否 |
| `CONTRADICTS` | 与该结论冲突（源内或跨源） | finding → finding | 允许 | 建议 |
| `PART_OF` | 组成/上下位 | part → whole | 允许 | 否 |
| `AUTHORED_BY` | 论文/结论归属于该研究者 | work → researcher | 允许 | 否 |
| `ALIAS_OF` | 同一实体的别名（仅用于已论证合并） | alias → canonical | 允许 | 否 |

### 为什么 `OUTPERFORMS` 禁止跨篇

"两篇都做了 A 与 B 的比较，A 都更好"不构成"在可比条件下 A 优于 B"：样本、划分、指标定义、基线实现都可能不同。把它写成一条跨篇边，等于把两篇的条件和数值合成一个结论——这正是题面明令禁止的。

正确做法：两篇各写一条 `OUTPERFORMS`，`conditions` 分别写清各自条件；如需跨篇归纳，用 `Finding` 节点 + `SUPPORTS`，并在 `uncertainty` 中说明归纳是推断（`provenance_kind: "inferred"`）。

## 方向判定的启发式边界

`build_graph.py` 对 `OUTPERFORMS`/`COMPARES_WITH`/`USES`/`EVALUATES_ON`/`MEASURED_BY` 做语序核对：

1. 主体与客体的表面形式都在证据句中出现 → 主体先出现视为主动语序（`active_order`）；
2. 客体先出现 → 若句中有 `被`/`by`/`compared with` 等被动标记，视为 `passive_order`；
3. 客体先出现且无被动标记 → 判为 `reversed_order` 并拒绝；
4. 只有一方出现 → `undecidable_one_side`，不否决但记为证据不完整。

这是**启发式**，不是句法分析。长句嵌套、省略主语、代词指代都可能误判。误判会被记录在 `direction_check` 字段，复核时可直接看到依据。
