# 08 负向闸：11 类错误与修法

`guard_check.py` 的所有检查都是**拿稿子对账本**，不引入外部知识。通过 ≠ 科学正确，只等于"与所给材料一致"。

## 1. 错误码总表

| # | 代码 | 级别 | 触发条件 | 修法 |
|---|---|---|---|---|
| 1 | `NUM_NOT_IN_SOURCE` | error | 稿中数字（含单位/小数/百分比/年份/≥2 位整数）在 ledger 所有单元与 task.md 中都不存在 | 从 `units[].numbers` 里取原值；或删掉该数字改为定性表述 |
| 2 | `FABRICATED_REF` | error | 稿中 `(Author, Year)` / `[n]` / `\cite{}` 在 `refs` 中匹配不到 | 换成 `refs` 里真实存在的 `R###`；确需提及则写"（材料未提供）"并进 `uncertainty` |
| 3 | `GAP_UNSUPPORTED` | error | 空白段某句绑定的单元里没有 `limitation` 类型 | 改绑 `limitation` 单元；或把该句降级为 `[作者判断]` |
| 4 | `CONTRIB_EVIDENCE_MISSING_IN_BODY` | error | plan 里贡献的证据单元没在正文任何标记中出现 | 正文补上该证据，或从 plan 删除该贡献 |
| 5 | `SECTION_MISSING` | error | 四段有缺，或某段 < 40 词 | 补齐；材料不足以支撑就写 `limits` 并接受 `partial` |
| 6 | `HEDGE_STRENGTHENED` | warning | 源单元含 `may/suggest/可能`，稿中含 `prove/demonstrate/证明`，且源单元不含后者 | 把稿中动词降回 `提示/表明/可能` |
| 7 | `NEGATION_DROPPED` | warning | 源单元含否定词，稿中该句无否定词 | 恢复否定（`未能` / `not`） |
| 8 | `CAUSAL_ADDED` | warning | 稿中含 `because/therefore/因此`，源单元无因果词 | 改为并列或"这提示" |
| 9 | `FUTURE_AS_DONE` | warning | 含 `will/将/future work` 的句子出现在贡献/空白段，或与"已完成"标记同句 | 移到"展望"或删除；贡献只写已完成 |
| 10 | `CHRONOLOGICAL_LIST` | warning | 相关工作 ≥60% 句子带年份，且无分组标题 | 加 `###` 分组或"第一类/第二类"标记，补比较句 |
| 11 | `BACKGROUND_BOILERPLATE` | warning | 背景命中空转句式，且同段无数字/约束词 | 加一条具体技术约束（温度/成本/寿命/工艺窗口） |

## 2. 三个最容易误判的地方

### 2.1 数字白名单

`1`–`9` 的裸整数不检查（列表序号、编号）。但 `10` 以上、带小数、带单位、带 `%`、年份（19xx/20xx）全部检查。所以：

- ✅ "三个路线" → 中文数字，不触发
- ❌ "3 条路线" → 触发（`3` 是裸整数 <10，实际不触发；但 `30 条` 会）
- ❌ "提升了 62%" → 必然检查

`task.md` 里的数字也算白名单——因为篇幅要求常写"不超过 800 词"，正文若提到 800 不应告警。

### 2.2 否定词误报

中文 `不` 是高频字，`不仅` / `不断` / `不同` 会被 `negation_hits` 命中。所以 `NEGATION_DROPPED` 是 **warning** 而非 error，人工复核时看上下文。英文 `not` 相对干净。

### 2.3 因果词误报

`因此` 在中文写作里常作纯承接（= "所以接下来"）。同样是 warning。判据是"源单元有没有因果"，没有就提醒一句。

## 3. 修法优先级

`exit=2` 时按此顺序修，不要一次性全改：

1. **`FABRICATED_REF`** — 最严重，先清；
2. **`NUM_NOT_IN_SOURCE`** — 第二严重，数字错了整段作废；
3. **`GAP_UNSUPPORTED` / `CONTRIB_EVIDENCE_MISSING_IN_BODY`** — 结构与证据脱节；
4. **`SECTION_MISSING`** — 补段；
5. warning 类 — 逐条看，能改就改，改不了进 `uncertainty`。

## 4. 不许用"改结论"来消警告

警告是给评审看的，不是给脚本看的。把"可能"改成"提示"只为消 `HEDGE_STRENGTHENED`，但把结论方向也改了，属于自伤。

正确做法：**保留原意，调整措辞强度**；如果原意本身就超出材料，改的是**论断范围**，不是措辞。

## 5. 检查覆盖度自检

`guard.json` 的 `checks` 字段记录每类检查扫了多少对象：

```json
{"numbers_scanned": 47, "citations_scanned": 23, "bound_sentences_compared": 61,
 "sections_measured": 4, "gap_sentences": 4, "quoted_spans": 0}
```

若某项为 `0`，说明该类检查**实际没生效**（例如 `quoted_spans=0` 表示稿里没有引号引用，不是检查通过）。汇报时不得把 `0` 说成"零问题"。
