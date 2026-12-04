# result.json 与 output_contract 映射

## 1. 契约来源

`/input/case.json` 中的 `output_contract`（或 `outputContract`）声明本案例必须回填的字段。它可能是：

- 对象：`{"case_id": "...", "nodes": "...", ...}`（键为字段名，值为说明）；
- 数组：`["case_id", "nodes", "edges", ...]`。

`run_case.py` 两种都能读。

## 2. 固定字段（无论契约如何都必须有）

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 与 `case.json` 一致；缺失时用输入目录名并记录 |
| `status` | string | `success` / `partial` / `unable_to_determine` / `refused` / `failed` |
| `summary` | string | 一句话说明节点/边/合并/查询/校验结果 |
| `graph` | object | `{nodes, edges, merges, non_merges, counts}` |
| `queries` | array | 查询列表，**恒为列表**（不是 `queries.json` 信封） |
| `queries_meta` | object | 查询信封：`executed_at_utc`、`graph_counts`、`count` |
| `evidence_index` | array | 扁平化的证据清单，每条含 owner_id + 定位 + 短引 |
| `sources` | object | 各篇 DOI/标题/作者/许可/角色 |
| `uncertainty` | array | 输入警告、校验发现、查询无法确定项、不得合并说明 |
| `change_log` | array | 各阶段做了什么（ingest/build/query/validate） |
| `metrics` | object | 计数（不是分数） |

## 3. 契约字段映射表

`CONTRACT_CANON` 把常见字段名映射到取值函数。大小写不敏感。

| 契约字段名 | 取值 |
|---|---|
| `case_id` | `case_id` |
| `status` | `status` |
| `graph` | 整个 graph 对象 |
| `nodes` / `entities` | `graph.nodes` |
| `edges` / `relations` | `graph.edges` |
| `merges` / `alias_merges` | `graph.merges` |
| `non_merges` / `conflicts` | `graph.non_merges` |
| `queries` / `query_results` | `queries`（列表本身，与固定字段同形） |
| `evidence` / `evidence_index` | 扁平证据清单 |
| `sources` / `source_map` | 各篇元数据 |
| `uncertainty` / `uncertainties` | 不确定性清单 |
| `change_log` / `changes` | 变更记录 |
| `summary` / `notes` | 摘要文字 |
| `metrics` | 计数 |

## 4. 未映射字段的处置

契约里出现表中没有的字段时：

1. **不编造占位值**；
2. 写入 `contract.unmapped`；
3. 在 `uncertainty` 追加一条 `{"kind": "contract", "detail": "..."}`，说明该字段无对应实现。

宁可显式承认缺口，也不要填一个看起来合理但是假的字段。

## 5. 状态判定

优先级：`failed` > `partial` > `success`。

| 条件 | status |
|---|---|
| 图谱 0 节点 | `failed` |
| ingest 失败 | `failed` |
| 校验有 error | `partial` |
| ingest 为 partial（材料缺失、段落 ID 为生成、根元数据不一致等） | `partial` |
| 全部通过 | `success` |

**第 02 轮修正**：旧实现只看校验结果与节点数，导致"少了一篇材料但图里有节点"报成 `success`。
现在 ingest 的 `partial` 会传导到最终 status。

## 5.1 形状稳定性

`result.queries` 恒为列表。早期实现里，若 `output_contract` 声明了 `queries`，
契约映射会把该字段覆盖成列表，而默认路径下它是 `queries.json` 信封（对象）——
同一字段形状随契约漂移，读取方无法稳定处理。现已统一为列表，信封移到 `queries_meta`。

## 5.2 一致性校验（C14）

`validate_graph.py` 的 `C14_RESULT_CONSISTENCY` 会核对：

- `result.json` 存在且可解析；
- `case_id` 非空、`status` 在枚举内；
- `result.graph.nodes/edges` 计数与 `graph.json` 一致；
- `result.queries` 条数与 `queries.json` 一致；
- `sources` / `uncertainty` / `change_log` / `evidence_index` 四个字段齐备；
- `contract.unmapped` 非空时给 warning（如实登记，不算错误）。

由于 `result.json` 由 `run_case.py` 生成、而它又需要校验结论来填 `uncertainty`，
`run_case.py` 会跑两次校验：首轮加 `--no-require-result`（C14 降为 warning），
写盘后再校验一次，使 `validate_report.json` 与 `result.json` 互相一致。

`partial` 必须在 `uncertainty` 中说明**哪一部分没做到**，不能只说"部分完成"。

## 6. 必须如实保留的三类信息

1. **未报告项**：材料里没说的，写"材料未报告"，不写"无"或"0"；
2. **源内冲突**：两处说法不一致，两条都留，用 `CONTRADICTS` 或并列记录；
3. **无法判断项**：查询无结果、证据不足、别名未声明，全部进 `undetermined`。

## 7. 最小示例

```json
{
  "case_id": "synth-kg-001",
  "status": "success",
  "summary": "两篇材料共 12 段；图谱 15 节点 / 9 边 / 2 条合并记录 / 3 条不得合并记录；执行 5 条查询；校验 pass（errors=0）。",
  "graph": {"nodes": ["..."], "edges": ["..."], "merges": ["..."], "non_merges": ["..."],
            "counts": {"nodes": 15, "edges": 9, "merges": 2, "rejected": 10}},
  "queries": {"queries": ["..."]},
  "evidence_index": ["..."],
  "sources": {"S1": {"doi": "...", "role": "primary"}},
  "uncertainty": [{"kind": "query", "query_id": "Q5_UNCERTAINTY", "detail": "..."}],
  "change_log": [{"step": "ingest", "detail": "解析 12 段"}],
  "metrics": {"nodes": 15, "edges": 9, "merges": 2, "evidence_items": 26, "validation_errors": 0},
  "contract": {"declared_fields": ["case_id", "nodes"], "mapped": ["case_id", "nodes"], "unmapped": []}
}
```

注意：`metrics` 是计数，不是分数。不得写"预计得分"。
