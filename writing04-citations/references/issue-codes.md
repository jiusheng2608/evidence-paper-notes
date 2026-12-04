# 问题代码表

`severity`：`error` 必须处理；`warn` 很可能有问题；`info` 提示，需人判断。
`needs_human=true` 表示本工具无法独立定论。

## 一致性

| 代码 | 级别 | 含义 | 建议处置 |
|---|---|---|---|
| `CITE_UNRESOLVED` | error | 正文引用解析不到条目（键不存在 / 编号越界 / 作者-年份无匹配） | 补条目或改标记；**不得凭空补造** |
| `NUMBER_OUT_OF_RANGE` | error | 引用编号超出文末列表条目数 | 重排编号或补齐条目 |
| `NUMBER_GAP` | warn | 文末列表编号不连续 | 按引用顺序重排 |
| `NUMBER_DUPLICATE` | error | 文末列表编号重复 | 修正编号 |
| `LIST_ORPHAN` | warn | 条目未被正文引用 | 补引用 / 删除 / 用 `\nocite` 显式保留 |
| `DUP_KEY` | error | 条目键重复 | 重命名并同步 `\cite` |
| `DUP_DOI` | warn | 不同条目使用同一 DOI | 合并为一条并留依据 |
| `STYLE_MIXED` | warn | 正文同时出现数字制与作者-年份制 | 统一引用制 |
| `AY_AMBIGUOUS` | warn | 同作者同年多篇且无 a/b 后缀 | 按题名排序加 a/b 并同步正文 |
| `MERGE_APPLIED` | info | 两条输入被合并为一条（附合并依据） | 复核 `dedupe.clusters` 的判据与冲突字段 |
| `LIST_BIB_ORDER_MISMATCH` | warn | 稿件文末列表的编号顺序与文献库顺序不一致（正文编号可能指错文献） | 确认以哪一份为准；已按稿件列表解析 |
| `LIST_BIB_ALIGN_FAILED` | warn | 列表与文献库**无法建立可靠对应**（条数不符 / 有条目认不出）；已保留原始编号、不重排 | 先补齐或清理条目，再重跑 |
| `CITATION_CHECKS_SKIPPED` | info | 稿件编码异常，已整批撤掉引用层结论（引用/编号/孤儿） | 转 UTF-8 后重跑 |

> 注：`DUP_KEY` / `DUP_DOI` 由 `duplicate_scan()` 在**输入原样列表**上扫描，
> 因此交付列表里已经合并掉重复项后，这两条仍然会出现——这是审计需要，
> 不是"没修好"。交付列表是否干净，看 `reference_list` 的键是否唯一。

## 字段

| 代码 | 级别 | 含义 |
|---|---|---|
| `FIELD_MISSING` | warn | 该类型必需字段缺失（article 需 author/title/journal/year） |
| `DOI_INVALID` | error | DOI 不符合 `10.\d{4,9}/...` |
| `YEAR_MISSING` | warn | 无法解析年份 |
| `YEAR_SUSPECT` | warn | 年份 <1500 或 >2100 |
| `YEAR_CONFLICT` | warn | `year` 与 `date` 不一致 |
| `PAGES_INVERTED` | warn | 起止页倒置 |
| `MOJIBAKE` | warn | 字段疑似编码损坏（`Ã`/`â€`/`ï¿½`） |
| `TEXT_ENCODING_SUSPECT` | warn | **稿件文本**疑似非 UTF-8（替换符/`锟斤拷`/`ï¿½`），此时其它结论多为假象 |
| `BIB_PARSE_INCOMPLETE` | warn | 文献库 `@` 起始数 > 实际解析条数，存在语法损坏条目 |
| `BIB_MALFORMED` | warn | 单条原始文本花括号不配对，字段可能被截断 |
| `ENTRY_TYPE_UNKNOWN` | info | 条目类型不在标准类型表内 |

## 位置

| 代码 | 级别 | 含义 |
|---|---|---|
| `CITATION_AT_PARAGRAPH_END` | info | 引用在段末，无法判断支撑哪一句 |
| `CITATION_IN_CAPTION` | warn | 引用在图表注行 |
| `CITATION_CLUSTER` | info | 相邻引用标记可合并 |

## 不做的判断（避免越界）

- 不断言"该论断不该引这篇文献"——只给出所在句与所引文献题名，交人判断。
- 不断言"这条文献是编造的"——只能发现 DOI 格式错误、字段缺失、内部矛盾；真伪需外部检索。
- 不自动改题名大小写、不改作者顺序——这些属于"事实"，只能由来源决定。
