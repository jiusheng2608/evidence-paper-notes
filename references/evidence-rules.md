# 证据锚点规则

锚点的唯一标准：**一个没读过这篇论文的人，按这条记录能在 30 秒内翻到原文那一处，并判断它是否支持该论断。**

## 一、证据记录必填字段

```json
{
  "evidence_id": "E-0007",
  "source_file": "paper.pdf",
  "page": 6,
  "printed_page": "5",
  "section": "3.2 Ablation Study",
  "locator_type": "table",
  "locator": "Table 3, row 'w/o pretraining', column 'F1'",
  "quote": "removing pretraining lowers F1 from 84.2 to 79.6",
  "excerpt": "w/o pretraining 79.6 ... full model 84.2",
  "support": "证明预训练贡献约 4.6 个 F1 点",
  "verification": "verified"
}
```

| 字段 | 说明 |
|---|---|
| `page` | PDF 物理页码，从 1 开始。必填。 |
| `printed_page` | 页面上印的页码；与物理页不一致时必填，一致可填 `null`。 |
| `section` | 论文自身的章节编号与标题原文。不要自创章节名。 |
| `locator_type` | `page` / `section_para` / `table` / `figure` / `equation` / `caption` / `footnote` / `abstract` / `appendix` / `reference` |
| `locator` | 精确定位串，见下节。 |
| `quote` | **逐字片段**：必须是该页提取文本的子串，≤30 词/40 字。不得用 `…` 拼接、不得把符号转写成词（`β`→`beta`、`λ`→`lambda`）。表/图/公式填 `null`，改用 `excerpt` + locator。 |
| `excerpt` | 足以认出该位置的最小片段（表头+行名、图注首句、公式编号）。 |
| `support` | 这条锚点支持哪一条论断的哪一部分。空泛写"支持结论"等于没写。 |
| `verification` | `verified` / `uncertain` / `unverified` |

## 二、locator 的写法

- 散文：`section + 段落序号 + 首句前 6 词`，例：`3.2, para 2, starts "To isolate the effect…"`
- 表：`表号 + 行名 + 列名`，例：`Table 2, row 'BERT-base', col 'Accuracy (%)'`
- 图：`图号 + 子图 + 图注关键短语`，例：`Fig. 4(b), caption "dose–response"`；图内数值若不可读，不得据图报数
- 公式：`公式编号`，例：`Eq. (7)`
- 脚注/附录：`Footnote 3` / `Appendix B.2, Table B1`
- 无编号时：`page 7, right column, para 3`

## 三、粒度规则

1. **能窄不宽**：能用 Table 3 的行列就不要用"第 5 页"。
2. **一锚一义**：一条证据只支持一个可判真假的陈述。跨章节组合的论断给多个锚点。
3. **不合并**：不同人群、数据集、指标、时间点、实验条件不得合并成一条 claim。宁可拆成两条。
4. **数值必带上下文**：只写"78.4%"是无效笔记，必须带指标名、数据集、比较对象、方向。
5. **依赖图表时**：若论断本质来自表/图，锚点必须是该表/图，不能用正文复述代替。

## 四、假锚点清单（复核时逐条排查）

以下情况**不构成**支持，必须换锚点或降级：

- 标题、摘要、关键词里出现同一术语 → 不支持具体方法或数值；
- 参考文献列表里引用了某工作 → 不支持本文的任何结果；
- 正文说"as shown in Fig. 5"但图不可读 → 只能标 `uncertain`，不能当作已核实；
- 图注提到指标名、但数值只在正文别处 → 锚点应为正文那处；
- 锚点讨论的是**相关工作**或**背景动机**，而非本文的发现；
- 锚点是同一作者在别处的表述（预印本 vs 正式版冲突时尤其危险）；
- 只支持了论断的一半（如只支持了数值，没支持比较方向）。

## 五、数值核验清单

报任何一个数字前，逐项确认（缺项就写明"未报告"，不要默认）：

- [ ] 数值与单位（%还是百分点？ms 还是 s？）
- [ ] 分母 / 样本量 / 数据划分（train/val/test 哪一个）
- [ ] 误差、方差、置信区间、显著性检验
- [ ] 数据集名称与版本、人群或语种
- [ ] 基线是什么、基线是否同条件复现
- [ ] 比较方向（更高更好还是更低更好）
- [ ] 时间点 / epoch / 轮次
- [ ] 是单次运行还是多次平均
- [ ] 表格里是 mean 还是 best（best 不可当 mean 用）

百分点与百分比的混淆、best 与 mean 的混用，是本类任务最常见的错误来源。

## 六、certainty 五态

| 取值 | 定义 | 附加必填 |
|---|---|---|
| `explicit` | 原文直接这样陈述 | — |
| `derived` | 由原文数值经透明计算得出 | `derivation`：写清算式与所用证据 ID |
| `inferred` | 需要解读才能得出 | `rationale`：写清推理链，且不得表述为作者原话 |
| `not_reported` | 找过但没有 | `search_record` |
| `uncertain` | 提取质量、术语或冲突导致无法可靠判定 | `reason` |

`derived` 示例：`derivation: "84.2 − 79.6 = 4.6（E-0007, E-0009 同一测试集）"`

## 七、not_reported 的搜索记录

必须能被别人复现"你也搜过这里"：

```json
"search_record": {
  "scope": ["Abstract", "Sec. 3", "Sec. 4.2", "Table 1–3", "Appendix A"],
  "terms": ["confidence interval", "std", "variance", "±", "error bar"],
  "result": "正文与表格均只报均值，未给离散度；附录 A 仅列超参",
  "conclusion": "论文未报告不确定性"
}
```

只写"未找到"不合格。`scope` 要具体到章节与表号。

**`not_reported` 的门槛是"搜过"，不是"没读"。** 时间不够、跳过附录、没打开某一节，都不能写成 `not_reported`——那会凭空造出一份不存在的搜索记录。这类情况改用：`status=partial` + 在 `uncertainties` 列出未覆盖章节 + `status_reason` 写明停止点 + `change_record` 记一条 `stop`。判据很简单：说不出搜索范围和关键词，就是没读。

## 八、冲突处理

原文自相矛盾（正文 vs 表格、摘要 vs 结果、正文前后不一致）时：

1. **不要选边**，不要平均，不要"取更合理的那个"；
2. 建两条 claim 各自锚定，或一条 claim 带 `conflict: true` 且 `evidence_ids` 至少 2 条；
3. `certainty` 置为 `uncertain`，`reason` 写清冲突形态与两处位置；
4. 在 `uncertainties` 里给出人工裁决建议（例如"需查正式版或作者勘误"）。

```json
{"claim_id": "C-FD-05", "claim": "测试集规模在正文与表 1 中不一致（12,000 vs 11,840）",
 "claim_type": "data", "certainty": "uncertain", "conflict": true,
 "evidence_ids": ["E-0006", "E-0012"],
 "reason": "Sec. 4.1 正文写 12,000，Table 1 合计 11,840，差值 160 未见解释"}
```

## 九、verification 三态与降级

- `verified`：本轮重新打开锚点，确认其蕴含该论断，且数值/引文逐字一致。
- `uncertain`：锚点存在但读不准（OCR 模糊、公式缺字、图不可读、术语歧义）。
- `unverified`：尚未复核，或复核未通过但暂未修正。

**被实质论断引用的证据里只要有一条不是 `verified`，`status` 就不能是 `success`。** 没有被任何论断引用的辅助定位记录只产生 orphan 警告，不会单独把结果压成 partial——但也不要为了"凑"引用而把它们挂到无关论断上。复核通过后要真的把字段改回 `verified`，不要"心里确认了但没改"。

## 十、复核循环（低成本做法）

```bash
sed -n '1,60p' /app/work/pages/p06.txt      # 只重开该页，不要重新提取
```

按页批量复核：把同一页的所有证据聚在一起，一次打开该页核对全部，比逐条重开省一个数量级的时间。

**引文用机检，不要靠眼睛：**

```bash
python /skills/weekly-skill/scripts/check_quotes.py /app/output/result.json --pages /app/work/pages
```

它把每条 `quote` 规范化后与对应页文本做子串比对，转述、省略号拼接、符号转写都会失败。表/图/公式的 `quote: null` 不参与比对，但要保证 `excerpt` 与 locator 足以定位。
