# 证据绑定与原文定位

目标：**每条断言都能找到真正支撑它的最小证据片段，并且片段的原文位置可以被指出来。**
"他人按记录回到原文，能逐条确认断言、证据片段和来源"是这道题的核心验收标准。

## 1. 最小充分证据（Minimal Sufficiency）

一段引文要**刚好够**：

- **必要**：去掉主语、关系词或宾语中的任何一个，断言就不再被支持。
- **充分**：读者只看这段引文，能判断这条断言成立与否。
- **不冗余**：不把相邻的无关结论、方法细节、文献引用一起框进来。

经验做法：
1. 先定位承载结论的那一句（通常是 Results 的结论句或 Discussion 的首句）。
2. 如果一句里有两个结论，引文只取对应那半句（用分号/逗号边界切开）。
3. 定量结论必须把数值带上（`38%`、`1.2 uM`、`2.4-fold`），否则证据不足。
4. 引文尽量 ≥ 8 个词；太短（如只引 `"38%"`）无法自证。

## 2. 定位四元组

| 层级 | 字段 | 说明 |
|---|---|---|
| 文档 | `doc_id` + `source.sha256` | 内容哈希锁定版本，换文件名不影响 |
| 页 | `evidence.page` | **PDF 物理页码**（从 1 开始），不是印刷页码 |
| 段 | `evidence.paragraph` | 该页内第 n 段（空行或首行缩进切分） |
| 字符 | `char_start` / `char_end` | 空白归一化后的页内偏移，由脚本回填 |
| 上下文 | `oa:prefix` / `oa:suffix` | 前后各 60 字，用于重排后重新锚定 |

PDF 物理页 ≠ 印刷页码：期刊 PDF 前有封面/摘要页时，印刷页码 `p. 1234` 可能对应物理第 3 页。**记录物理页**，印刷页可写进 `page_label`（脚本默认同 page）。

## 3. 脚本如何判定"对得上"

`locate_quote()` 的三级匹配：

1. `exact`：空白归一化（合并连续空白、NFKC）后精确子串匹配 → 字符偏移可信。
2. `casefold`：忽略大小写再试 → 偏移可信，`locateMethod=casefold`。
3. `dehyphenated`：去掉 `-\s+`（PDF 换行连字符）再试 → 偏移**近似**，记 `W_OFFSET_APPROXIMATE`。

三级都失败 → `E_EVIDENCE_NOT_FOUND`，该断言 `verified=false`，`result.json` 降为 `partial`。
**这时正确的动作是回去改引文（或改页码），不是改校验器。**

## 4. 直接证据 vs 间接证据 vs 推论

| support | 定义 | 例子 |
|---|---|---|
| `direct` | 原文直接陈述该断言 | 原文"ZX-1 increased lactate secretion by 38%" |
| `indirect` | 原文陈述了等价事实，需一步等价替换 | 原文报 ECAR 升高，断言写"糖酵解通量升高"（ECAR 是常用代理指标） |
| `inferential` | 需多步推理或跨段组合 | 从 Fig.2 与 Table 1 共同推出结论 |

`indirect` / `inferential` 必须在 `confidence.basis` 说明推理链，并且**不能**标 `status: asserted` 以外的强模态。

## 5. 图表、公式、表格证据

- 图：`figure_table: "Fig. 2b"`，quote 取**图注原文**（图注是文本层，可定位）。
- 表：`figure_table: "Table 1"`，quote 取表题 + 表头关键行；具体单元格数值写进 `object.value`。
- 公式：quote 取公式编号行 + 定义行；符号含义写进 `qualifiers.context`。
- 若图内信息**只在图像里、文本层没有**：标 `support: inferential` + `status: hypothesis`，并在 `uncertainty` 说明"数值需读图，未做像素级测量"。**不要凭印象写数值。**

## 6. 常见失败与处置

| 现象 | 原因 | 处置 |
|---|---|---|
| 引文在页内找不到 | 跨页断句 | 缩短到单页内的完整子句；或改 `page` |
| 偏移对不上但文本在 | 用了 dehyphenation | 接受 `approximate`，在 `uncertainty` 记一笔 |
| 一段话支撑三条断言 | 拆得不够细 | 每条断言给各自的最小片段，共享同一页不同偏移是正常的 |
| 两条断言引用完全相同片段 | 可能其实是同一条 | 检查是否应合并（内容指纹会标 `duplicate_of`） |
| 页码越界 | 用了印刷页码 | 改物理页；`C07_PAGE_IN_RANGE` 会拦 |
