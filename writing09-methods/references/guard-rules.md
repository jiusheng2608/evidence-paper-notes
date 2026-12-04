# 守恒规则（guard rules）

本文件定义 `guard_check.py` 的判定口径。**规则只做「正文是否与材料一致」的判断，不做科学正确性判断。**

## 1. 归一化

### 1.1 数值

| 原样 | 归一化 | 说明 |
|---|---|---|
| `1,000` / `1，000` | `1000` | 去千分位 |
| `1e-3` / `1E-3` | `0.001` | 十进制归一 |
| `0.0010` | `0.001` | 去尾零 |
| `−0.5` / `–0.5` / `—0.5` | `-0.5` | 统一负号 |
| `3.10.13` | 不归一 | 多段版本号，只做字符串出现检查 |

### 1.2 单位

`UNIT_CANON` 表把 `秒/second/sec` 归到 `s`、`张/幅` 保持原样、`分钟/minute` 归到 `min`、`万/千` 保持。
拉丁单位后必须是非字母（避免 `size` 里的 `s` 被当成秒）；中文单位不受此限（`张图像` 里的 `张` 仍是单位）。

### 1.3 名称

1. 去掉 YAML 列表标记 `[-]`、JSON 下标 `[0]`；
2. 去掉前缀 `config.` / `args.` / `params.` / `experiment.` / `model.` / `data.`；
3. 取最后一段，去分隔符小写，查 `NAME_ALIASES`（`lr`→`learning_rate`、`bs`→`batch_size`、`学习率`→`learning_rate`、`训练集`→`train` …）。

### 1.4 结构性编号豁免

数字前 12 个字符命中 `图|表|式|节|章|算法|步骤|附录|第|Figure|Table|Eq|Section|Algorithm|Step|Ref|[…]` 时不计入数值核对。

## 2. 归属算法（正文数值 → 账本条目）

对每个数值 token：

1. 收集句中所有参数名的出现位置（拉丁名按词边界匹配，中文名按子串匹配）；
2. 计算「名称 → 数值」的距离，**只有中间只含连接成分时才算强归属**：
   - 连接成分：`为 是 取 设 共 约 用 有 固定 的 等于 : ： = ， 、 空格`，以及名称尾巴 `步数 轮数 大小 系数 取值 数量 次数 长度 规模 比例 阈值 维度`；
   - 中间出现实义动词（`存在` `达到` `包含` `提升`）→ **弱归属**，不采用；
3. 右侧候选整体降权 40（优先左侧：中文习惯「名称 + 为 + 数值」）；
4. 强归属取最近者；弱归属一律视为无归属；
5. 无归属时依次尝试：账本同值条目（同名多条目视为唯一）→ `number_pool` → 报 `NUM_UNSOURCED`。

**为什么这么严**：`验证集与测试集存在 37 张重叠` 里的 `37` 若按距离归属会给到「测试集」，从而误报「测试集规模不是 37」。宁可退回 `NUM_NAME_UNRESOLVED`（warn），也不制造一条假 error。

## 3. 违规码表

| code | 级别 | 触发 | 豁免 |
|---|---|---|---|
| `NUM_UNSOURCED` | error | 数值在账本与 `number_pool` 中都不存在 | 否 |
| `NUM_VALUE_DRIFT` | error | 强归属到参数名，但取值不在该名的账本值集合内 | 否 |
| `UNIT_DROPPED` | error | 账本该参数有单位，正文数值未带单位 | 否 |
| `UNIT_MISMATCH` | error | 正文单位 ≠ 账本单位 | 否 |
| `SPLIT_ROLE_CONFLICT` | error | 数值归到 `train/val/test` 之一，但该值属于另一子集 | 否 |
| `SPLIT_RATIO_MISMATCH` | error | 正文 `a:b:c` 与账本 `split_ratio` 不同 | 否 |
| `CONDITION_MIXED` | error | 「在测试集上训练/微调/调参/选模」「用测试集选超参」「在训练集上报最终性能」 | 否 |
| `BASELINE_UNKNOWN` | error | 含基线语境的句子出现材料中没有的模型/软件专名 | 否 |
| `GAP_SILENTLY_FILLED` | error | 账本 `gaps` 中的字段在正文被赋予具体数值 | 否 |
| `CONFLICT_SILENTLY_RESOLVED` | error | 账本 `conflicts` 中的参数被采用，且同段未写取舍依据 | 否 |
| `TABLE_MISMATCH` | error | 参数表某行数值 ≠ 账本值 | 否 |
| `PROSE_TABLE_DRIFT` | error | 同名参数正文值 ≠ 表格值（冲突参数除外） | 否 |
| `CONFLICT_DECLARED` | warn | 冲突参数已写明取舍依据 | — |
| `NUM_NAME_UNRESOLVED` | warn | 数值在账本/`number_pool` 中存在，但句中无参数名 | 可声明 |
| `TERM_UNSOURCED` | warn | 专名（含数字或连续大写）未在 `lexicon` 中 | 可声明 |
| `CLAIM_OUT_OF_SCOPE` | warn | 出现结论性动词（证明/表明/因此/prove/demonstrate/outperform…），且非假设/非否定语境 | 可声明 |
| `RESULT_IN_METHODS` | warn | 引用了 `kind=metric` 的账本值（属结果章节） | 可声明 |
| `SEED_NOT_REPORTED` | warn | 账本有 `seed`，正文未出现 | 可声明 |
| `BINDING_MISSING` | warn | `param/seed/version/hardware` 数值在正文出现，但参数表与行内 `{{F####}}` 都未给事实 ID | 可声明 |

## 4. 不可豁免的理由

| code | 为什么不可豁免 |
|---|---|
| `NUM_VALUE_DRIFT` | 改数是最典型的「为段落顺畅补值」，一旦可声明，整条防线失效 |
| `SPLIT_ROLE_CONFLICT` | 子集搬错会让复现者拿错数据，属实质错误 |
| `GAP_SILENTLY_FILLED` | 把 TBD 填成具体值是**编造**，不是编辑 |
| `CONFLICT_SILENTLY_RESOLVED` | 冲突必须由作者定，Skill 无权择一 |
| `BASELINE_UNKNOWN` | 虚构基线会直接污染「可比结论」 |

## 5. 声明机制

```json
{"declarations": [
  {"code": "NUM_NAME_UNRESOLVED", "match": "短边 256",
   "reason": "预处理叙述中的尺寸，README 已给出，非参数赋值"},
  {"code": "CLAIM_OUT_OF_SCOPE", "match": "因此无法给出完整命令",
   "reason": "否定句，说明材料缺失，不是结论"}
]}
```

- `match` 必须出现在违规条目的 `excerpt` 里；
- `reason` 为空不生效；
- 命中后 `severity` 变 `accepted`，条目仍留在报告里（评审可见）；
- 只对 `warn` 生效；对 `error` 声明无效，且不会改变退出码。

## 6. 检查覆盖与不覆盖

**覆盖**：数值来源、数值一致、单位、子集归属、划分比例、条件串台、基线真实性、缺口填充、冲突消解、表格一致、绑定完整性、专名真实性、越界表述、种子报告。

**不覆盖**（必须写进 `limits[]`）：
- 句子是否通顺、术语是否符合领域惯例；
- 步骤顺序在物理/逻辑上是否可行；
- 统计检验是否选对、样本量是否充分；
- 材料本身是否可信（只保证正文与材料一致）；
- 多段版本号的数值比较。
