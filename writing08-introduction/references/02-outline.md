# 02 计划（plan）与结构校验

## 1. 为什么先写计划再写散文

直接写引言，模型会"顺着语感走"，结构缺陷藏在流利的句子里，事后很难发现。先写结构计划，就能在**没有文字**的时候被脚本判死：缺段、分组太少、空白没有限制类证据、贡献没有方法/结果证据——这些都是结构问题，不是措辞问题。

规则：**plan 过不了 `outline_build.py`，不许写正文。**

## 2. plan.json 结构

```json
{
  "language": "zh",
  "sections": {
    "background": [
      {"slot": "B1", "role": "context",    "units": ["U001", "U002"], "note": "领域与场景"},
      {"slot": "B2", "role": "constraint", "units": ["U007"],         "note": "低温 + 高倍率的硬约束"},
      {"slot": "B3", "role": "problem",    "units": ["U014"],         "note": "具体未解决问题"},
      {"slot": "B4", "role": "consequence","units": ["U015"],         "note": "不解决的代价"}
    ],
    "related_work": [
      {"group": "G1", "dimension": "电解质路线",
       "criterion": "按水系/有机/凝胶三条路线比界面稳定性与温域",
       "members": [
         {"ref": "R001", "support_units": ["U021"], "takeaway": "水系温域窄",
          "limit_unit": "U022"},
         {"ref": "R004", "support_units": ["U026"], "takeaway": "有机成本高",
          "limit_unit": "U027"}
       ]}
    ],
    "gap": [
      {"gap_id": "P1", "type": "common_limitation",
       "statement": "三条路线都在 −20 °C 以下失效，且没有工作报告界面阻抗的定量分解",
       "support_units": ["U022", "U027", "U031"]}
    ],
    "contribution": [
      {"cid": "C1", "text": "提出 X 界面层，把 −20 °C 界面阻抗降低 62%",
       "evidence_units": ["U045", "U047"], "anchors": ["Fig. 3", "Table 2"]}
    ]
  }
}
```

## 3. background 的四个 role

| role | 写什么 | 缺了会怎样 |
|---|---|---|
| `context` | 领域、场景、为什么这类体系值得研究 | 背景没有落点 |
| `constraint` | **具体技术约束**：温度、成本、寿命、工艺窗口、可扩展性 | 变成"近年来广受关注" |
| `problem` | 一个可陈述的未解决问题（不是"研究不足"） | 报 `BACKGROUND_NO_PROBLEM` |
| `consequence` | 不解决会怎样（可选，但强烈建议） | 动机弱 |

**至少一个 `problem` 槽位，且背景总绑定单元 ≥2 个**——一条证据撑不起"脉络 + 问题"。

## 4. related_work 的硬规则

- 组数 ≥ 2（只有一组等于没分组）；
- 每组必须有 `dimension`（比较维度）与 `criterion`（按什么比）；
- 每组 ≥ 2 篇（一篇无法横向比较，报 `RELATED_GROUP_TOO_SMALL`）；
- 每个成员必须有 `ref`（指向账本 `R###`）与 `takeaway`（一句话结论，不是摘要）；
- 每个成员建议填 `limit_unit`（这篇的限制在哪一句），空白推导会用到。

## 5. gap 的五个类型（枚举）

| type | 含义 | 典型句式 |
|---|---|---|
| `common_limitation` | 已引工作共同做不到的事 | "上述三条路线均未在 −20 °C 以下保持…" |
| `uncovered_setting` | 场景/条件没被覆盖 | "现有报道集中在扣式电池，未见软包尺度验证" |
| `conflict` | 已引结论互相冲突 | "A 报告提升，B 报告下降，差异来源未澄清" |
| `scale_bottleneck` | 规模/成本/工艺瓶颈 | "实验室可行，但面容量 >3 mAh cm⁻² 时失效" |
| `evaluation_gap` | 评价方式缺失或不统一 | "各工作用的阻抗测试条件不同，无法横向比较" |

**`support_units` 必须至少有一个 `limitation` 类型单元**，否则报 `GAP_SUPPORT_NOT_LIMITATION`——这是"空白由缺口推出"的机检口径。

## 6. contribution 的对齐要求

每条贡献：

- `evidence_units` 非空，且单元类型必须是 `method` 或 `result`（背景句不能当贡献证据）；
- `anchors` 填图表编号（`Fig. 3` / `Table 2` / `图 3`），材料里没有图表就留空数组，**不要编图表号**；
- `text` 不出现绝对化词（`all` / `完全` / `彻底` / `无条件`），否则 `CONTRIB_OVERCLAIM`。

## 7. 校验输出

```bash
python scripts/outline_build.py --ledger work/ledger.json \
  --plan work/plan.json --out work/outline.json
```

`outline.json` 里保留 `unit_map`（`U### → locator/source_id/types/text`）与 `ref_map`，后续步骤直接查它，不必反复读 ledger。

退出码：`0` 通过 / `2` 结构不成立 / `1` 崩溃。
