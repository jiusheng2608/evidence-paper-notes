# 事实账本（fact ledger）规格

账本是本 Skill 的唯一事实源。**正文只能写账本里有的东西**；账本没有的，转追问。

## 1. 顶层结构

```json
{
  "schema": "methods-fact-ledger/1",
  "case_id": "…",
  "materials": [{"path": "materials/config.yaml", "kind": "yaml", "bytes": 412,
                 "status": "read", "encoding": "utf-8", "sha256": "…"}],
  "facts": [ … ],
  "conflicts": [ … ],
  "gaps": [ … ],
  "notes": [{"file": "…", "code": "MATERIAL_UNREADABLE", "detail": "…"}],
  "lexicon": ["a100", "adamw", "…"],
  "number_pool": {"0.0002": [{"file": "…", "line": 12, "unit": ""}]},
  "stats": {"n_materials": 5, "n_facts": 49, "n_conflicts": 1, "n_gaps": 1, "kinds": {…}}
}
```

## 2. 事实条目

```json
{"fact_id": "F0007", "kind": "param", "name": "learning_rate", "name_raw": "train.learning_rate",
 "value": "0.0002", "unit": "", "role": null, "series": false, "conflict": false, "gap": false,
 "source": {"file": "materials/config.yaml", "line": 12, "quote": "  learning_rate: 0.0002"}}
```

| 字段 | 说明 |
|---|---|
| `fact_id` | `F0001` 起，按抽取顺序编号；正文/参数表引用它 |
| `kind` | `param` / `setting` / `version` / `hardware` / `dataset` / `split` / `seed` / `metric` / `baseline` / `other` |
| `name` | 归一化名（小写、去前缀、查别名表）。`train.learning_rate` → `learning_rate` |
| `value` | 归一化值。`1e-3` → `0.001`；`1,000` → `1000`；版本号保持原样 |
| `unit` | 从值尾或正文邻接抽取，走 `UNIT_CANON` 归一（`秒`→`s`、`张`→`张`） |
| `role` | 仅 `split` 类：`train` / `val` / `test` |
| `series` | `true` 表示日志时间序列（只存末值），**不参与冲突判定** |
| `source.quote` | 原文件该行的逐字片段，评审可直接对照 |

## 3. 各类材料的抽取规则

| 形态 | 抽取内容 | 不抽取 |
|---|---|---|
| `.json` | 递归展平叶子值，键路径即 `name_raw` | 数组下标语义、嵌套结构本身 |
| `.yaml` | `key: value` + 两级缩进 + `- item`；支持行内注释剥离 | 锚点/别名、多行块标量（`\|` `>`）、flow 映射；不支持的行走 `notes` |
| `.log` / `.out` | `key=value` / `key: value`；单值键取首次，指标类取末值并标 `series` | `epoch=` / `step=` 计数器（不是总轮数） |
| `.csv` | 行列数、列名；两列且首列为参数名时按参数表处理 | 单元格内的区间与单位换算 |
| `.py` | `add_argument(..., default=X)`、`SEED = 42` 等字面量常量 | **不执行代码**、不解析表达式、不追 `**kwargs` |
| `.md` / `.txt` / `.tex` | 通用 `键: 值`、中文参数句式（学习率/批大小/轮数/种子/温度/最大长度/层数）、数据集名、`8:1:1` 划分、`4×A100` 硬件、`PyTorch 2.1.2` 版本 | 叙述性句子里的形容词、主观描述 |
| `.pdf` | `pdftotext` → 退化 `pypdf`，再走散文规则 | 扫描件（无文本层）→ `MATERIAL_UNREADABLE`，不假装 OCR |
| `.docx` | `zipfile` + `xml.etree` 取 `w:p` 文本，再走散文规则 | 表格样式、批注、修订记录 |
| `.xlsx` | **不支持** → `MATERIAL_UNSUPPORTED`，写进 `limits[]` | — |

## 4. 冲突（conflicts）判定

同名事实出现 ≥2 个不同 `value` 且满足以下全部条件，记一条冲突：

1. 至少两条非 `gap`、非 `series` 的条目；
2. 值不是自由文本（长度 ≤40 且不含 `。，；,;`）；
3. 值集合大小 > 1。

```json
{"name": "num_layers", "values": ["12", "16"], "reason": "multi_source_disagreement",
 "facts": [{"source": {"file": "materials/config.yaml", "line": 9}}, …]}
```

**冲突不自动消解**。配置覆盖代码默认值是常态，但「以哪个为准」只能由作者定，Skill 只能：
- 正文不写该参数；或
- 正文写明「配置文件中为 X，日志/代码中为 Y，本文以 Z 为准」→ 机检降为 `CONFLICT_DECLARED`（warn）。

## 5. 缺口（gaps）判定

值为占位符即记缺口：`TBD` / `TODO` / `?` / `N/A` / `None` / `待定` / `未知` / `待确认` / `-` / 空串。

```json
{"name": "warmup_steps", "reason": "placeholder_value",
 "facts": [{"value": "TBD", "source": {"file": "materials/config.yaml", "line": 15}}]}
```

正文若给出具体值 → `GAP_SILENTLY_FILLED`（error，不可豁免）。

## 6. number_pool 与 lexicon

- `number_pool`：材料全文中出现过的数值 → 归一化值 → 首个出现位置（最多 3 处）。用途：正文写了材料里确实有的数、但句中没有参数名时，判 `NUM_NAME_UNRESOLVED`（warn）而不是 `NUM_UNSOURCED`（error）。
- `lexicon`：材料全文中的拉丁词元（小写）。用途：正文出现材料里没有的专名（基线、软件、模型）时报警。

## 7. 抽取能力的已知边界

| 边界 | 影响 | 处置 |
|---|---|---|
| 只抽显式赋值，不推断默认值 | 代码里 `if args.lr is None: lr = 1e-4` 这类回退逻辑抽不到 | 正文不得写该值；转追问 |
| 自由文本里的数字不建条目 | 「短边缩放到 256」只进 `number_pool` | 判 `NUM_NAME_UNRESOLVED`，不判 error |
| 多段版本号不比较 | `3.10.13` 归一化失败 | 只做字符串出现检查 |
| 单位换算不做 | `1e3` 与 `1000` 视为同值（数值），但 `1k` 与 `1000` 不自动等价 | 需要时人工在材料里统一 |
| 表格结构不解析 | `.csv` 多列表只取列名与行数 | 需要表格级核对时转人工 |
