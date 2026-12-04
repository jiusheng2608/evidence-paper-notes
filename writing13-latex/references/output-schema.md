# result.json 字段与状态语义

## 1. 状态枚举

| status | 含义 | 判据 |
|---|---|---|
| `success` | 交付可用 | 编译 rc=0 且产出 PDF，日志无致命错误，PDF 核验 `verdict=ok` |
| `partial` | 部分完成，边界明确 | 编译通过但存在未解决问题（未解析引用、溢出未修、版式未核验），或关键输入缺失 |
| `failed` | 未完成 | 编译失败、无 PDF、或缺少必要输入无法开始 |

`failed` 不等于"什么都没做"：必须写明已定位到什么、卡在哪一步。**不得**用 `success` 掩盖未验证项。

## 2. 顶层结构

```json
{
  "<官方 case.json 的每个顶层字段>": "<逐字保留>",
  "output_contract": { "<官方嵌套契约，整体保留，不重建>" },
  "case_id": "<官方值；官方缺失时由顶层 id 派生，派生事实写入 assumptions>",
  "status": "success | partial | failed",
  "build": { ... },
  "diagnostics": { ... },
  "artifacts": { ... },
  "sources": { ... },
  "uncertainty": [ ... ],
  "change_log": [ ... ],
  "limits": [ ... ],
  "assumptions": [ ... ],
  "contract_meta": { ... },
  "local": { "<仅当与官方字段重名时出现>" }
}
```

### 2.1 contract 合并规则（实现与文档必须一致）

| 情形 | 行为 |
|---|---|
| 官方字段在顶层 | 逐字保留在原层级，不得改名、删减、改写 |
| 官方 `output_contract` 为对象 | 作为**不透明对象**整体复制；不按本地 schema 重建，不补字段，不删字段 |
| 本地字段与官方顶层字段同名 | 本地值写入 `local`，官方值保留 |
| 本地字段与 `output_contract` 内字段同名 | 同上，也进 `local` |
| 本地字段与官方无冲突 | 留在顶层 |
| contract 文件不存在 | 不阻断；`contract_meta.found=false`，`assumptions` 记录原因 |
| contract JSON 损坏 | 不阻断；`contract_meta.error` 以 `invalid JSON` 开头，`assumptions` 记录 |
| contract 根节点不是对象 | 不阻断；`contract_meta.shape` 记录实际类型（如 `list`），`error` 说明原因 |

**为什么用 `local` 而不是改名**：改名（如 `status` → `local_status`）会让字段语义与官方声明脱钩，且改名规则本身无法预测官方未来字段。放进独立命名空间后，"哪些是平台声明的、哪些是本工具生成的"在结构上一目了然，也不存在覆盖。

**`case_id` 的处理**：官方有 `case_id` 则原样保留；官方只有 `id` 时派生 `case_id=id` 并记录；两者都没有时不编造，`assumptions` 写明缺失。

## 3. 各段字段

### build

| 字段 | 类型 | 说明 |
|---|---|---|
| `engine` | string | 实际使用的引擎，不是推断值 |
| `mode` | string | 实际生效的模式：`latexmk` / `manual` |
| `requested_mode` | string | 请求的模式，与 `mode` 不同即说明发生了回退 |
| `fallback` | object/null | 回退记录：`from`、`to`、`reason`；未回退为 `null` |
| `command` | string[] | 每轮完整命令 |
| `returncodes` | int[] | 每轮退出码 |
| `duration_s` | number | 累计耗时 |
| `pdf` / `log` | string | 产物与日志路径（工作区内相对或容器绝对路径） |

### diagnostics

| 字段 | 说明 |
|---|---|
| `fatal_count` | 致命错误条数（不含 Emergency stop 之后折叠的部分） |
| `first_error` | 首个致命错误：`file`、`line`、`message`、`category`、`likely_cause`、`fix_hint` |
| `category_counts` | 按类别计数，用于判断是否级联 |
| `cascade_suspected` / `cascade_reason` | 同类占比 ≥60% 且 ≥5 条时置真，并说明理由 |
| `folded_after_emergency` | `! Emergency stop` 之后被折叠的 `!` 行数（同一次中止的噪声） |
| `summary` | 一句话结论 |
| `overfull_count` | 溢出框数量 |
| `unresolved_references` / `unresolved_citations` | 未解析项清单 |

### artifacts

| 字段 | 说明 |
|---|---|
| `pdf` | 交付 PDF 路径 |
| `pages` / `page_size` | 页数与页面尺寸 |
| `renders` | 渲染 PNG 列表（页码、路径、字节数、rc） |
| `checks` | 布尔检查项：`non_empty`、`has_text`、`no_placeholders`、`rendered_ok` |

### change_log

每处源码改动一条，字段见 `error-taxonomy.md` 第 7 节：`file`、`line`、`before`、`after`、`reason`、`evidence`。无 `evidence` 的条目不合法。

### uncertainty / limits

- `uncertainty`：**我们不知道什么**。例："未执行视觉核验"、"字体发生降级"、"模板版本未声明"。
- `limits`：**结果本身的边界**。例："仅覆盖第 1–3 页"、"表格宽度按 A4 单栏估算"。

两者都必须是具体、可核对的句子，禁止写"可能存在一些问题"这类空话。

## 4. 反例（会被判为造假）

| 写法 | 问题 |
|---|---|
| `"status": "success"` 但 `returncodes` 含非零 | 自相矛盾 |
| 声称"编译通过"但 `pdf` 字段为 null | 无产物 |
| `change_log` 中 `evidence` 写成"人工确认" | 不可独立复核 |
| 把示例输出当作正式案例结果 | 题面明确禁止 |
| 编造平台分数或 benchmark 数值 | 平台自行记录，参赛者不得声称 |
| 用本地 `status` 覆盖官方 `status` | 覆盖平台声明字段，等于伪造契约 |
| 把 `output_contract` 按本地 schema 重建 | 丢失官方未识别的字段 |
| contract 损坏时静默当作"没有 contract" | 掩盖了上游问题，结果字段可能整体错位 |

## 5. 自检清单（提交前）

1. `result.json` 能否与 `case.json` 逐字段对齐？抽查 3 个官方字段的值是否一字不差。
2. 有 `local` 键时，里面每个字段是否都能在 `case.json` 中找到同名来源？
3. `contract_meta.found` 与实际是否一致（文件确实存在却为 `false` 说明路径错）？
4. `build.fallback` 非 `null` 时，`mode` 是否已改成实际生效的模式？
5. `status` 与 `returncodes`、`artifacts.checks` 是否互相支持？
