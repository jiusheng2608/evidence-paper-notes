# 断言拆解判据（Atomicity Rubric）

核心问题：**这段结论能不能被拆成若干条各自可判真假的断言，而不是把整段话塞进一个字段。**

## 1. 原子性四问

一条合格断言必须同时通过：

| 判据 | 问法 | 不合格示例 |
|---|---|---|
| **单一关系** | 是否只有一个主语—关系—宾语？ | "ZX-1 升高乳酸并降低耗氧" → 两条 |
| **可独立判真假** | 单独拿出来，能不能说"对/错/材料没说"？ | "结果见 Fig. 2" 无法判真假 |
| **限定完备** | 条件、剂量、时间、体系是否都在 qualifiers 里？ | "ZX-1 升高乳酸"（缺 10 uM/24h/肝细胞） |
| **不夹带解释** | 是否混入了作者的机制解释？ | "ZX-1 通过抑制 MCT4 升高乳酸" 若原文只证明相关性 → 拆成"升高"与"机制未证" |

## 2. 复合句处理

- **并列**：`A increases B and C` → 两条断言（B、C 各自可判真假）。
- **转折**：`A increased B, whereas C was unchanged` → 两条；第二条极重要，常被漏掉（阴性结果同样是可判真假的断言）。
- **因果**：`A increases B through C` → 断言 1「A 升高 B」（原文支持），断言 2「该效应经由 C」只有在原文做了干预/敲除时才成立，否则 `status: hypothesis` 或 `support: inferential`。
- **条件嵌套**：`In HepG2, but not in HeLa, A increased B` → 一条断言 + `population: HepG2` + `context: not observed in HeLa`（把反例写进 context，而不是丢掉）。
- **比较句**：`A was 2.4-fold higher than control` → 关系用 `Increases`，`object.value = 2.4`，`unit = "fold"`，`condition = "vs vehicle control"`。

## 3. 模态与强度

| 原文措辞 | modality | status |
|---|---|---|
| demonstrates / shows / we found | Demonstrates | asserted |
| indicates / suggests / implies | Suggests | asserted 或 hypothesis |
| may / might / could / possibly | May | hypothesis |
| remains unknown / unclear | Uncertain | unresolved |
| 无表态的客观陈述 | NotReported | asserted |

**降级不升级**：宁可 `Suggests`，不要 `Demonstrates`。校验器 `W_MODALITY_OVERCLAIM` 专门抓"有 hedge 却标 Demonstrates"。

相关性 → 因果的升格是最常见的失真，`AssociatesWith` 不允许写成 `Causes`。

## 4. 粒度标定

- 太粗：一句话三个动词、两个宾语 → 拆。
- 太细：把"n = 6"、"p < 0.01" 拆成独立断言 → 不必要，进 `confidence.basis` 或 `condition`。
- 经验阈值：一条断言的 `text` 通常 12–40 个词；超过 320 字符校验器会给 `C13_ATOMICITY_LINT` 提示。
- 目标密度：一篇 8–12 页论文的 Results/Discussion，通常 15–30 条断言；少于 8 条通常意味着漏拆阴性结果与定量结果。

## 5. 自检清单（提交前逐条过）

1. 每条 `text` 单独读，能否判真假？
2. 每条是否只有一个关系？
3. 条件是否都进了 `qualifiers`，而不是留在主语字符串里？
4. 阴性结果（unchanged / no effect）是否单独成条？
5. 模态是否与原文一致（没有偷偷加强）？
6. 是否存在两条 `text` 不同但语义重复？（脚本用内容指纹查重，重复会标 `duplicate_of`）
7. 有没有把"作者的解释"写成"论文的发现"？
