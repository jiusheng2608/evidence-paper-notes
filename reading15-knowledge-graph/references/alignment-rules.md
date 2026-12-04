# 别名、缩写、同名对齐规则

## 1. 身份键是 `(type, canonical)`

不是字面。这条设计决定了三件事：

1. 同类型 + 同 canonical → **自动合并**，多写一次不会产生重复节点（幂等）；
2. 不同类型 + 同 canonical → **天然分离**，`PRISM`（Dataset）与 `PRISM`（Method）各是一个节点；
3. 同类型 + 同 canonical 但其实是两个对象 → **必须靠 canonical 限定词区分**，并在 `non_merges` 里说明。

推论：canonical 的写法就是你的判断。写 `random forest` 表示"我认为两篇的随机森林是同一个"，写 `random forest (S2 baseline)` 表示"我明确认为不是"。系统不会替你做这个判断。

## 2. 同篇合并：只在有显式依据时

| 情形 | 是否合并 | basis | 需要的证据 |
|---|---|---|---|
| 首次出现给全称并括注缩写 `X (XY)` | 合并 | `abbrev_expansion` | 那一句本身 |
| `hereafter XY` / `hereinafter` / `以下简称` | 合并 | `explicit_alias` | 那一句本身 |
| 缩写在后文单独出现，前文有定义 | 合并 | `abbrev_expansion` | 定义句 |
| 大小写差异（`RMSE` / `rmse`） | 合并（同一 canonical 归一） | — | 无需额外证据，属归一化 |
| 单复数、连字符差异 | 合并（同一 canonical 归一） | — | 无需额外证据 |
| 两篇各自用了同一个通用词 | **不合并** | — | 写 `non_merge`，reason=`generic_method_term_different_instance` |

## 3. 跨篇合并：只认硬依据

允许的四种硬依据，缺一不可：

| basis | 判定标准 | 例子 |
|---|---|---|
| `shared_external_id` | 两处提及共享同一 DOI、登记号、UniProt/PDB/ChemSpider ID | 同一抗体同一货号 |
| `explicit_alias` | 某篇明确写"与 X 是同一" | 综述明确指出两者等同 |
| `author_declared` | 作者声明沿用前作同一对象 | "the same cohort as in [12]" |
| `ontology_match` | 映射到同一受控词表条目且原文无冲突 | 同一 MeSH 主题词 |

**不允许**：方法名相同、材料名相同、任务名相同、指标名相同、同段共现、语义相似、翻译相同。

理由：题面明确"相同通用方法/材料术语不代表两篇使用了相同物理样品、模型实例、数据集或实验条件"。跨篇错并的代价远高于漏并——错并会让下游查询返回一个不存在的合并对象，且难以发现。

## 4. 常见 `non_merge` 理由

| reason | 用于 |
|---|---|
| `same_surface_diff_referent` | 同名但指称不同（数据集 vs 软件） |
| `generic_method_term_different_instance` | 通用方法词相同但实现/样本不同 |
| `same_surface_unproven_identity` | 字面相同但无证据证明同一 |
| `different_dataset` | 数据集不同 |
| `different_conditions` | 剂量/时间窗/人群不同 |
| `different_granularity` | 一个是个体、一个是类别（"MPNN" vs "message-passing 类方法"） |
| `abbrev_collision` | 同一缩写在不同领域展开不同 |

## 5. 合并记录必须写什么

```json
{
  "kept": "Method:message-passing neural network",
  "absorbed": ["Method:MPNN"],
  "basis": "abbrev_expansion",
  "evidence": [{"source_id": "S1", "paragraph_id": "p-m-1",
                "quote": "the message-passing neural network (MPNN, hereafter MPNN)"}]
}
```

- `evidence` 指向的是**"两者同一"的那句话**，不是任一句提到它们的话；
- 合并后 `kept` 节点会累积 `absorbed` 的别名、提及、数值属性与 `source_ids`；
- 合并记录进入 `graph.merges`，并被查询 Q3 原样返回，复核者能看到依据。

## 6. 不确定时的默认动作

不确定 → **不合并，写 `non_merge`，并在 `uncertainty` 里写"候选合并未采纳，原因：缺显式同一性证据"**。

这条比"看起来像就合并"更符合题面的"连得对、对得齐"。宁可留两个节点让人复核，也不要造一个错节点。
