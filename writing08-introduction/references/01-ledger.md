# 01 证据账本（ledger）

## 1. 为什么要有账本

模型写引言时最容易做两件事：把"我知道的领域常识"当材料事实，把"听起来合理的数字"写进去。账本的作用是给每句话一个**物理位置**，让"这句话从哪来"变成可查询而不是可辩论的问题。

账本只记录**原文**，不做摘要、不做归纳、不做翻译。

## 2. 结构

```json
{
  "case_id": "...",
  "task": {"text": "...", "language": "zh"},
  "contract": {"declared": {...}, "field_names": [...]},
  "sources": [{"source_id":"S01","path":"/input/paper.pdf","extract_method":"pypdf",
               "sha256":"...","chars":48213,"pages":12}],
  "units": [{"unit_id":"U001","source_id":"S01","locator":"P3S2",
             "text":"...","types":["background"],
             "numbers":[...],"citations":[...],"hedge":[],"negation":[],"causal":[]}],
  "refs": [{"ref_id":"R001","label":"1","authors":"Zhang, L., Wang, Y.",
            "year":"2021","title":"...","venue":"...","resolved":true}],
  "stats": {"sources":1,"units":214,"refs":38,"limitation_units":31},
  "violations": [], "summary": {...}
}
```

## 3. 单元（unit）是什么

**一句原文**。切分规则：

- 先按空行分段，段内按 `。！？` / `.?!` + 空格切句；
- `et al.` `e.g.` `Fig.` `Eq.` `vs.` 等缩写与 `0.95` 这类小数不切；
- 少于 8 字符的碎片丢弃（多半是标题残留、页眉）；
- 参考文献行不当单元（避免"引用表"被当成正文证据）。

`locator` 形如 `P12S3` = 第 12 段第 3 句。**段号是文件内段序，不是论文页码**——PDF 页眉页脚会让两者对不上，所以定位用段序，回查靠 `source_id + locator`。

## 4. 类型标签（types）

一句话可以同时是多个类型：

| 类型 | 触发词（节选） | 用途 |
|---|---|---|
| `limitation` | however / limitation / fails / cannot / remains unclear / 局限 / 不足 / 无法 / 尚未 | **研究空白的唯一合法来源** |
| `method` | we propose / we introduce / 本文提出 | 贡献的证据 |
| `result` | outperform / improve / 准确率 / 提升 | 贡献的证据 |
| `citation_mention` | 句中含引用 | 相关工作归属 |
| `background` | 以上都不是 | 背景铺垫 |

`stats.limitation_units == 0` 是**硬信号**：材料里没有任何"前人做不到什么"的表述，此时写"研究空白"必然是编的。

## 5. 元数据字段

每单元另存 `numbers`（含 `kind`: percent / p_value / decimal / quantity / year / integer）、`citations`（含 `style`: latex / numeric / author-year / zh-author-year）、`hedge`、`negation`、`causal`。

这四组标签是负向闸的输入：`hedge` 用来查限定词是否被强化，`negation` 查否定是否丢失，`causal` 查因果是否被凭空加上。

## 6. 引用（refs）

从参考文献表解析，字段 `authors / year / title / venue`。**解析不出来就是 null**，不补。

- `resolved: true` 表示在参考文献表里找到了条目，不代表元数据完整；
- 同一作者同年重复出现时，后者记 `duplicate_of`，不合并内容；
- `label` 保留原文编号（`[12]` 的 `12`），供 numeric 引用匹配。

## 7. 使用账本的三条纪律

1. **只用 `units[].text` 里出现过的内容**写正文。领域常识可以用来**判断**哪句重要，不能用来**填充**内容。
2. **数字只从 `numbers` 取**。手打数字是 `NUM_NOT_IN_SOURCE` 的第一大来源。
3. **引用只从 `refs` 取**。`refs` 里没有的文献，一律不写；确需提及就写"（材料未提供该文献）"并进 `uncertainty`。
