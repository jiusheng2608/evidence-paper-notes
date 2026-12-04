# 术语表格式（glossary）

术语表是**数据**，不是提示词里的一句"请保持术语一致"。脚本读它、锁它、查它。

## 1. 文件格式

```json
{
  "version": "1.0",
  "lang_pair": "zh->en",
  "domain": "oncology",
  "entries": [
    {
      "id": "T01",
      "source": "肿瘤微环境",
      "target": "tumor microenvironment",
      "aliases": ["肿瘤的微环境", "瘤周微环境"],
      "abbrev": "TME",
      "locked": true,
      "case_sensitive": false,
      "note": "首次出现写作 tumor microenvironment (TME)"
    }
  ]
}
```

也接受最简形式：顶层直接是数组，或 `{"entries": [...]}`。

## 2. 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 否 | 缺省用 `source` 代替 |
| `source` | **是** | 原文侧写法。脚本按它判断"这一段是否出现该术语" |
| `target` | **是** | 锁定译法/写法。`locked: true` 时改文必须出现 |
| `aliases` | 否 | 原文侧的其他写法（同义混用、旧译名），用于召回 |
| `abbrev` | 否 | 缩写。给出时脚本检查首次出现是否带全称 |
| `locked` | 否 | 默认 `true`。`false` 表示仅记录、不强制 |
| `case_sensitive` | 否 | 默认 `false`。缩写、基因名、化合物编号建议设 `true` |
| `note` | 否 | 给人和模型看的说明，不参与机检 |

## 3. 使用规则

1. **先建表再改写**：从原文抽取 10–40 个高频/易漂移术语，不确定的标 `locked: false`。
2. **原文没有的术语不要进表**：表里出现原文没有的概念，等于给模型埋了"补写"的诱因。
3. **大小写与连字符写进 `target`**：`Tumor Microenvironment` 与 `tumor microenvironment` 是两个不同 target，脚本按字面判。
4. **中英双语稿**：`lang_pair` 写清方向（`zh->en` / `en->zh` / `en->en`），`source` 与 `target` 保持同方向。
5. **同义混用必须显式列 `aliases`**：否则脚本只会认 `source` 那一种写法，漏掉漂移。
6. **表内冲突要停下**：同一 `source` 出现两个不同 `target` 时，脚本不会自动选，`finalize_result.py` 会把冲突写进 `uncertainty`，由人决定。

## 4. 漂移检测

- `TERM_LOCKED_MISSING`（error）：`locked` 术语在原文出现，但改文没有 `target`。
- `TERM_VARIANT`（warn）：改文出现了 `aliases` 里的旧写法，或同一术语在不同段落用了两种 target 写法。
- 跨章节漂移：脚本按单元比对，同一 `glossary_id` 在多个单元命中不同写法时汇总报告。

## 5. 最小示例（可直接复制）

```json
{"entries": [
  {"id": "T01", "source": "cell viability", "target": "cell viability", "locked": true},
  {"id": "T02", "source": "细胞活力", "target": "cell viability", "locked": true},
  {"id": "T03", "source": "IC50", "target": "IC50", "locked": true, "case_sensitive": true}
]}
```

`T01` 这种"同形锁定"不是冗余：它让脚本能证明"这一段确实被检查过术语"，也防止模型把 `cell viability` 顺手改成 `cellular viability`。
