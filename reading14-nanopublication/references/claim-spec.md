# claims.json 规范（claim-spec/0.1）

这是**你（Agent）唯一需要手写的文件**。脚本只认这个结构，不接受自然语言替代。
写完后跑 `build_nanopubs.py`，它会把定位结果回填、把结构变成 RDF。

## 顶层

```json
{
  "source": { ... },
  "claims": [ ... ]
}
```

### source

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `doc_id` | string | 是 | 必须与 `pages.json` 中某份材料的 `doc_id` 一致（通常是 `doc-01`） |
| `title` | string | 建议 | 论文标题，取自材料本身；不确定就写文件名 |
| `authors` | string[] | 否 | 原文列出的作者；没列就留空数组，**不要编** |
| `year` | int/string | 否 | 出版年；无则 `null` |
| `doi` | string/null | 否 | 原文有 DOI 才填；没有就 `null`，导出会写 `"unknown"` |
| `version` | string/null | 否 | 预印本/版本号；无则 `null` |
| `file` | string | 否 | 材料文件名，便于回溯 |

### claims[]

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `claim_id` | string | 是 | `^[A-Za-z0-9_.-]+$`，文件内唯一，建议 `c001` 递增 |
| `text` | string | 是 | 断言的规范化表述，**独立可判真假**，不是整段照抄 |
| `assertion` | object | 是 | 见下 |
| `evidence` | object | 是 | 见下 |
| `confidence` | object | 否 | `{level: high\|medium\|low, basis: "..."}`；`basis` 写依据，不写空话 |
| `status` | string | 否 | `asserted \| hypothesis \| contested \| unresolved`，默认 `asserted` |

### assertion

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `subject.label` | string | 是 | 主语名称，尽量用原文用词 |
| `subject.type` | string | 否 | `chemical / gene / protein / cell / tissue / organism / material / process / metric` |
| `subject.id` | string | 否 | 有权威 IRI 才填（`http...`）；否则留空，脚本按 label 铸本地 IRI 并标注 `Minted` |
| `predicate.label` | string | 是 | 关系短语，如 `increases`、`binds`、`associated with`；会映射到受控词表 |
| `predicate.id` | string | 否 | 明确的 IRI 或词表 id（见 `field-dictionary.md` 词表） |
| `object.label` | string | 是 | 宾语名称 |
| `object.type` | string | 否 | 同上 |
| `object.id` | string | 否 | 同 subject.id |
| `object.value` | number/string | 否 | 定量结果；有值时宾语按字面量导出 |
| `object.unit` | string | 否 | 单位，如 `uM`、`%`、`mpH/min` |
| `qualifiers.modality` | string | 否 | `demonstrates \| suggests \| may \| uncertain \| not_reported` |
| `qualifiers.polarity` | string | 否 | `positive \| negative \| not_applicable`，必须与关系方向一致 |
| `qualifiers.condition` | string | 否 | 剂量、时间、处理条件 |
| `qualifiers.population` / `species` | string | 否 | 细胞系、组织、物种、样本量 |
| `qualifiers.context` | string | 否 | 其他必要限定（体内/体外、温度、pH 等） |

### evidence

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `quote` | string | 是 | **原文逐字片段**；空白差异会被归一化，字词差异会判失败 |
| `page` | int/null | 强烈建议 | PDF 物理页码（从 1 开始）。留空时脚本全篇搜索并记 `W_PAGE_INFERRED` |
| `paragraph` | int/null | 否 | 该页内段落序号（从 1 开始，按空行/缩进切分） |
| `support` | string | 否 | `direct \| indirect \| inferential`，默认 `direct` |
| `figure_table` | string/null | 否 | 如 `Fig. 2b`、`Table 1`；图表证据把图注原文放 quote |

`char_start` / `char_end` / `prefix` / `suffix` / `verified` / `locate_method` **不要手写**，由脚本回填。

## 最小示例（synthetic，仅示意接口，非任何官方案例）

```json
{
  "source": {
    "doc_id": "doc-01",
    "title": "Synthetic note (invented for interface testing)",
    "authors": ["Test Author"],
    "year": 2024,
    "doi": null,
    "version": "v1",
    "file": "synthetic.txt"
  },
  "claims": [
    {
      "claim_id": "c001",
      "text": "Treatment with 10 uM ZX-1 for 24 h increased lactate secretion by 38% relative to vehicle controls.",
      "assertion": {
        "subject": {"label": "ZX-1", "type": "chemical"},
        "predicate": {"label": "increases"},
        "object": {"label": "lactate secretion", "type": "measurement"},
        "qualifiers": {
          "modality": "demonstrates",
          "polarity": "positive",
          "condition": "10 uM, 24 h",
          "population": "cultured human hepatocytes"
        }
      },
      "evidence": {
        "quote": "increased lactate secretion by 38% relative to vehicle controls",
        "page": 1,
        "paragraph": 1,
        "support": "direct"
      },
      "confidence": {"level": "high", "basis": "explicit numeric result with n and p value"},
      "status": "asserted"
    }
  ]
}
```

## 常见拒绝（脚本退出码）

| 退出码 | 含义 | 修法 |
|---|---|---|
| 5 | claims.json 结构不合规（缺字段、类型错、空断言） | 按上表补齐；`detail` 会指出 `$.claims[n]` |
| 6 | 找不到 claims.json | 先写文件 |
| 7 | 还没写 claims.json（`run_case.py`） | 先读材料再写 |
| 3 / 4 | 找不到材料 / 无文本层 | 见 `exceptions.md` |
