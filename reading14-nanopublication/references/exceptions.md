# 异常与降级处理

原则：**材料缺失、无法判断、运行失败要分别说明**，绝不把"不确定"写成"事实"。
每个异常都要落到 `result.json` 的 `status` / `stuck_at` / `uncertainty` / `problems` 之一。

## 1. 输入侧

| 异常 | 检测 | 处置 | status |
|---|---|---|---|
| `case.json` 不存在或不可解析 | `ingest.py` 读不到材料 → rc=3 | `stuck_at: "no_material"`，`next_suggestion` 指向实际输入路径 | `stuck` |
| 材料路径在 JSON 里但文件不存在 | `discover_materials` 找不到可读文件 | 同上，并列出尝试过的候选路径 | `stuck` |
| 扫描版 PDF，无文本层 | 多数页非空白字符 < 40 → `text_layer: false` | 若环境有 OCR 工具则先 OCR 再走流程；没有就 `stuck_at: "ocr_required"` | `stuck` |
| 只有部分页有文本层 | 逐页 `chars_nonspace` | 有文本的页正常抽；无文本页的断言标 `support: inferential`，`uncertainty` 说明 | `partial` |
| 材料是纯图片/图表为主 | 文本层稀薄 | 只抽文本可证的断言，图表结论标 `hypothesis` | `partial` |
| 多份材料（正文+补充材料） | `documents[]` 长度 > 1 | 每条断言 `doc_id` 必须指向具体文档；跨文档证据拆成两条 | `success`/`partial` |

## 2. 断言侧

| 异常 | 检测 | 处置 |
|---|---|---|
| 引文在指定页找不到 | `E_EVIDENCE_NOT_FOUND` | 先缩短引文到单句；再核对物理页码；仍不行 → 该断言 `verified:false`，`status: partial` |
| 引文跨页 | 两级匹配都失败 | 只保留单页内的完整子句，宁可短一点 |
| 页码缺失 | `page` 为 null | 脚本全篇搜索并回填，记 `W_PAGE_INFERRED`；人工复核该页 |
| 页码越界 | `C07_PAGE_IN_RANGE` | 改用物理页码 |
| 断言与证据冲突（证据说 unchanged，断言说 reduces） | `C06` 能定位但语义相反 → 校验器无法自动判断 | **人工判断**：改断言或改 `status: contested`，并在 `uncertainty` 写明冲突原文 |
| 原文内部矛盾（Results 说 A，Discussion 说非 A） | 需要阅读比对 | 两条断言都保留，第二条 `status: contested`，`confidence.level: low`，`basis` 写冲突位置 |
| 断言过宽（无条件的普适结论） | `C13` 提示 + 人工 | 补 `qualifiers.population/condition`，或降级为 `hypothesis` |
| 主体混淆（把"处理组"当"化合物"） | 人工 | 主语必须是原文的实体，不是实验分组名 |
| 关系类型错误（相关写成因果） | `C12` 只查极性冲突 | 人工核对 `AssociatesWith` vs `Causes` |

## 3. 结构与导出侧

| 异常 | 检测 | 处置 |
|---|---|---|
| `claims.json` 结构不合规 | rc=5，`detail` 指出 `$.claims[n]` | 按 `claim-spec.md` 补齐 |
| 断言 id 重复 | `C05_ID_UNIQUENESS` | 改 id；不同断言不能共用一个 URI |
| 两条不同断言哈希相同 | 内容指纹相同 → `duplicate_of` | 若确实同一断言，删掉一条；若不同，说明断言文本或证据定位被写成了完全一样（需修） |
| URI 不能复现 | `C04_URI_DETERMINISM` | 说明 `claims.json` 与 `result.json` 不一致（可能手改过 result）→ 重跑 build |
| TriG 无法重解析 | `C08_TRIG_REPARSES` | 检查是否手改了导出文件；重跑 build |
| `output_contract` 字段缺失 | `C02_CONTRACT_COVERAGE` | 检查 `contract.unmapped`，按需扩展 `CONTRACT_ALIASES` |
| 预算耗尽（64 请求 / 900 秒） | 自查 | 先落盘已完成的断言（`partial`），不要留空结果 |

## 4. 明确拒答的情形

以下情形应直接给 `status: stuck` 或 `failed`，并写清原因，而不是硬凑：

1. 输入里根本没有论文材料（只有任务说明）。
2. 材料语言/领域完全超出可读范围，且无法用原文片段支撑任何断言。
3. 要求"给出结论"但原文明确写 `not determined` / `not reported` —— 这本身就是结论：写成 `status: unresolved` 的断言，`text` 为"原文未报告 X"，quote 引那句 `not reported`。
4. 要求预测或补全原文没有的数值。

## 5. 报告模板（异常时必填）

```json
{
  "status": "partial",
  "stuck_at": "page_7_no_text_layer",
  "uncertainty": [
    {"kind": "evidence_unverified", "claim_ids": ["c012", "c013"],
     "detail": "引文位于扫描页 7，无文本层，未能逐字校验"},
    {"kind": "source_conflict", "claim_ids": ["c004", "c009"],
     "detail": "Results 称 ECAR 升高，Discussion 称未达显著；两条均保留并标 contested"}
  ],
  "next_suggestion": "对第 7 页做 OCR 后重跑 validate.py；或人工核对 c012/c013 的引文"
}
```
