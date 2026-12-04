# 修改类型与理由（change taxonomy）

题面 40 分维度里，"结果可核验性 5 分"直接取决于这张表：每处修改是否有**原文、改文、类型、理由**四元组。缺一项，第三方就无法判断"这处该不该改"。

## 1. 类型枚举（`changes[].type`，只允许这些值）

| type | 适用 | 例子 |
|---|---|---|
| `grammar` | 主谓一致、时态、语态、冠词、介词、单复数、悬垂修饰、标点 | `The results was` → `The results were` |
| `wording` | 搭配不当、词不达意、冗余 | `carry out an analysis of` → `analyse` |
| `terminology` | 按术语表统一写法 | `cellular viability` → `cell viability` |
| `modality` | 限定强度被误改后**恢复** | `demonstrate` → `suggest`（原文是 suggest） |
| `logic` | 因果/条件/让步关系被误改后**恢复** | 删除误加的 `therefore` |
| `mechanics` | 标点、空格、大小写、中英混排 | `使用PCR方法` → `使用 PCR 方法` |
| `structure` | 标题层级、列表编号、段落切分 | 二级标题误用为三级 |
| `clarity` | 长句拆分、指代明确化 | 68 词长句拆两句 |
| `register` | 口语化、宣传化、绝对化 | `very novel` → 删除 |
| `rewrite` | 整段重写（必须配 `REWRITE_EXCESSIVE` 声明） | 悬垂结构整段重构 |

## 2. 理由（`rationale`）的写法

**合格理由 = 依据 + 判断 + 边界**，一句话说完，不写"使表达更流畅"。

| 差 | 好 |
|---|---|
| 使句子更通顺 | 原句 `The data was analyzed` 主谓不一致（data 为复数），改为 `were`；未改动词时态 |
| 优化了表达 | `carry out an analysis of` 为冗余动词短语，按目标期刊风格改为 `analyse`，信息量不变 |
| 术语统一 | 术语表 T02 锁定 `cell viability`，原文 `cellular viability` 为同义混用，已按表替换 |
| 调整语序 | 原句主语 32 词过长，拆为两句；两句均保留 `may` 与 `in vitro` 限定，结论强度未变 |

## 3. 不该出现在理由里的东西

- 自评："这样更好"、"更专业"
- 无依据的领域断言："本领域通常写作 X"（除非术语表已锁定）
- 掩盖性表述："为符合期刊要求"（未说明是哪条要求）
- 对未改内容的解释（理由只解释**这处改动**）

## 4. 记录粒度

- **一词一记录**：单个词替换（`was` → `were`）。
- **一句一记录**：同一句内的同类修改可合并（三个冠词错误合并为一条 `grammar`）。
- **一段一记录**：仅限 `rewrite`，且必须给出前后完整片段。
- 不建议超过 40 条/段：超过说明在重写而非润色，应改用 `rewrite` 并声明。

## 5. JSON 形状

```json
{
  "change_id": "C-0007",
  "unit_id": "U-0003",
  "type": "grammar",
  "source_text": "The results was",
  "edited_text": "The results were",
  "rationale": "主谓不一致：results 为复数，be 动词改 were；时态与其余部分一致，未改",
  "guards_touched": [],
  "review": "accepted"
}
```

`source_text` / `edited_text` 必须是**能在对应文本中原样找到的片段**，否则机检报 `CHANGE_SPAN_NOT_FOUND`。

## 6. 评审视角（为什么这样设计）

评审只需要回答三个问题：

1. 这处改动**有依据**吗？（原文片段存在、类型正确）
2. 这处改动**有必要**吗？（不改是否算错）
3. 这处改动**有没有改坏**？（数字/限定/引用/否定是否守恒）

所以记录必须让前两问能在 10 秒内回答，第三问交给 `guard_check.py`。任何"整段重写 + 一句'提升可读性'"的组合，在第 2 问上必然失分。
