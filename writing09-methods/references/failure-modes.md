# 异常处置与状态语义

## 1. 状态语义

| status | 含义 | 触发条件 | 允许交付 |
|---|---|---|---|
| `ok` | 全链路通过 | 无 error、无 warn、六要素无 missing | 是 |
| `ok_with_warnings` | 通过但有留痕 | 无 error；有 warn，或六要素有 partial/missing | 是 |
| `partial` | 有实质缺陷 | 存在未处理的 error（改数、搬子集、编基线、补缺口） | 是，但必须在 `limits[]` 写明 |
| `blocked` | 无法产出 | 材料目录为空、全部材料不可读、账本为空、`case.json` 无 `case_id` | 只交 `result.json` 的边界说明 |

**映射到平台 handoff 时**（若需要）：`ok`/`ok_with_warnings` → `partial`（题面枚举不接受 `complete`/`success`）；`partial` → `partial`；`blocked` → `stuck` 或 `failed`。
参见 `02_官方接口与评分边界.md` §3.1：`status` 只能写 `partial` / `failed` / `stuck`。

## 2. 材料类异常

| 情况 | 检测点 | 处置 | 写进哪里 |
|---|---|---|---|
| 材料目录不存在 / 为空 | `build_ledger.py` 退出码 2 | 直接 `blocked`，不猜内容 | `limits[]` + `uncertainty[]` |
| 全部材料不可读 | 退出码 3 | `blocked` | 同上 |
| 账本为空（读到了但没有可识别事实） | 退出码 4 | `blocked`，并列出材料清单让作者确认格式 | `uncertainty[]` |
| 单份材料不可读（PDF 无文本层 / docx 损坏） | `notes[]` 的 `MATERIAL_UNREADABLE` | 其余材料照常推进；该份转追问「请提供可读版本或确认可忽略」 | `limits[]` + `uncertainty[]` |
| 材料格式不支持（`.xlsx` / 图片） | `MATERIAL_UNSUPPORTED` | 不假装能读；转追问 | 同上 |
| YAML 有无法解析的行（锚点/块标量） | `notes[]` 的 `MATERIAL_PARTIAL` | 已解析部分照用，未解析部分转追问 | `limits[]` |

## 3. 数据类异常

| 情况 | 检测点 | 处置 |
|---|---|---|
| 参数同名不同值 | `conflicts[]` | 正文不写该参数，或写明取舍依据；追问作者 |
| 参数为 TBD / 待定 | `gaps[]` | 正文写「材料未报告」；追问作者 |
| 数据集版本不明 | 账本无 `version` 类事实 | 正文写「版本未标注」；追问 |
| 划分比例与子集规模互相矛盾 | 账本同时有 `split_ratio` 与 `split_*` 时人工核对 | 在 `uncertainty[]` 标「比例与规模不一致」，不自行换算 |
| 正文数值无来源 | `NUM_UNSOURCED` | 删除或补材料；**不得保留** |
| 数值有来源但归属不明 | `NUM_NAME_UNRESOLVED` | 补参数名；纯叙述性数值可声明保留 |

## 4. 预算类异常

| 情况 | 处置 |
|---|---|
| 材料过大（>10MB 日志） | 脚本按行流式读，不整体载入；必要时先 `head -n 20000` 采样，并在 `limits[]` 注明「仅解析前 N 行」 |
| 事实数超过 `--max-facts`（默认 4000） | 截断并写 `limits[]`，不静默丢 |
| 模型请求接近 64 次上限 | 立刻执行步骤 5 装配并交付 `partial`，**先落最小可交付再增量改进**（题面要求） |
| 单次响应超 16384 tokens | 分节写：3.x 一次、4.x 一次、5.x 一次；不要一次输出全章 |
| 900 秒超时 | 保留 `facts.json` / `violations.json`，交 `partial` 并写明中断位置 |

## 5. 权限与路径异常

| 情况 | 处置 |
|---|---|
| `/input` 只读 | 所有中间件写 `/app/work`，交付写 `/app/output` |
| `/skills/weekly-skill` 路径不存在 | 先确认平台是否已安装 Skill；不存在时按相对路径 `scripts/` 调用，并在 `limits[]` 注明 |
| `pdftotext` 不存在 | 自动退化 `pypdf`；两者都不可用 → PDF 标 `MATERIAL_UNREADABLE` |
| `pypdf` 不存在 | 只用 `pdftotext`；都没有 → 同上 |
| 无 `PyYAML` | `mllib.parse_yaml_min` 兜底；解析不了的行进 `notes`，**不 pip install** |

## 6. 交付前必须检查的三件事

1. `result.json` 里 `case_id` 存在且与 `case.json` 一致；
2. `output_contract` 的每个键都出现在 `result.json` 中（未识别的写 `null` 并在 `_contract.unmapped_keys` 列出，不静默丢键）；
3. `limits[]` 非空——**没有任何限制的交付，本身就是不可信的交付**。

## 7. 常见失败模式（来自本地合成测试）

| 现象 | 根因 | 修法 |
|---|---|---|
| 把「37 张重叠」误判成「测试集规模」 | 按距离硬归属 | 只在「名称—连接词—数值」紧邻时归属；跨实义动词退回数值池 |
| 把「ViT-B/16」里的 16 当成层数 | 标识符里的数字被当数值 | `numbers_in` 跳过前接字母/`/`/`-` 的数字 |
| 把「3.10.13」截成「3.10」 | 数字正则不认多段版本 | 版本号单独一条正则，归一化失败则只做字符串检查 |
| 表格里的 `image_size` 匹配不上 | 归一化时把下划线删了 | 表格单元格只去反引号与星号，不动下划线 |
| 冲突参数每句都报一次 | 逐句判定 | 段落级「已声明」判定 + 同码去重 |
