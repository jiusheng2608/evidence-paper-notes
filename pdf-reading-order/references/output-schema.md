# 输出模型与契约映射

## 一、第一原则：contract 优先

`/input/case.json` 的 `output_contract` 是唯一权威。本文的 block 模型只是**中间表示**，不是提交 schema。

优先级：

1. contract 声明的字段名、层级、类型、枚举 → 照办，一个都不能少；
2. contract 未覆盖、但确实需要承载解析结果 → 放进 contract 允许的容器（通常是 `blocks`、`items`、`sections` 这类数组），或作为独立 artifact 输出；
3. 同名不同义 → 按 contract 语义填，把差异写进 `status_reason` 或 `uncertainties`。

禁止：用本文档的固定 schema 覆盖官方 contract；删除 contract 字段；把结构化字段降级成自由文本。

## 二、block 模型

```json
{
  "block_id": "B-0007",
  "type": "paragraph",
  "page": 3,
  "printed_page": "2",
  "order": 12,
  "text": "逐字原文",
  "number": "3.2",
  "level": 2,
  "caption": null,
  "rows": null,
  "cols": null,
  "cells": null,
  "bbox": [72.0, 310.5, 540.2, 402.8],
  "confidence": "high",
  "source": "text-layer",
  "issues": [],
  "continues_from": null,
  "continues_to": null
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `block_id` | 是 | 全局唯一，`B-0001` 起按阅读顺序递增 |
| `type` | 是 | 见下方枚举 |
| `page` | 是 | PDF 物理页码，从 1 开始 |
| `printed_page` | 否 | 页面上印的页码；与物理页不一致时必填 |
| `order` | 是 | 阅读顺序，整数，允许同页并列但不得重复跳号 |
| `text` | 条件 | 文本类必填；必须是该页文本的逐字子串 |
| `number` | 否 | 章节号 / 表号 / 图号 / 公式号，如 `3.2`、`Table 3`、`Eq. (7)` |
| `level` | 否 | 标题层级，1 为最高 |
| `caption` | 否 | 表/图题注原文 |
| `rows` / `cols` / `cells` | 条件 | 表格必填；`cells` 是二维数组 |
| `cell_boxes` | 否 | 与 `cells` 同形的 `[x0,y0,x1,y1]` 数组；有它才能机检"值是否放错列" |
| `source_word_ids` | 是（extract_blocks 自动写入） | 该页词框下标；校验器用它重提词框核对文本来源 |
| `bbox` | 否 | `[x0, y0, x1, y1]`，单位为 PDF point |
| `confidence` | 是 | `high` / `medium` / `low` |
| `source` | 是 | `text-layer` / `ocr` / `render` / `metadata` |
| `issues` | 否 | 机器可读的问题标记，见下表 |
| `continues_from` / `continues_to` | 否 | 跨页续接的 block_id |

**type 枚举**：`title`、`authors`、`affiliation`、`abstract`、`heading`、`paragraph`、`table`、`figure`、`formula`、`reference`、`footnote`、`header`、`footer`、`list`、`caption`、`other`。

**issues 常用值**：`column-mix`、`cell-merge`、`symbol-loss`、`ocr-noise`、`caption-missing`、`continued-across-pages`、`header-repeated`、`truncated`、`low-resolution`、`no-text-layer`、`not-parsed`。

### 表格核验的能力边界

| 有 `cell_boxes` | 校验器能查出 | 校验器查不出 |
|---|---|---|
| 有 | 单元格文字是否在该页出现；同一列 x 起点是否聚类（放错列会被发现）；同一行 y 起点是否聚类 | 合并单元格的语义归属；表头与数据行的对应 |
| 无 | 单元格文字是否在该页出现；行列维度是否一致 | **值是否放错列**——只能靠人工看 `cells` 与表头 |

所以：能拿到坐标就填 `cell_boxes`；拿不到就明确降 `confidence`，不要用"校验通过"暗示归属正确。

## 三、映射到 contract

拿到 contract 后，先判断它属于哪一类：

| contract 形态 | 映射做法 |
|---|---|
| 有 `blocks` / `items` / `elements` 数组 | 直接把 block 写进去，字段名按 contract 改 |
| 有 `sections[]`（层级结构） | 按 `heading` 分组，把段落、表格挂到对应 section |
| 只有 `answer` / `text` 等自由字段 | 答案写进自由字段，blocks 作为 artifact（`blocks.json`）输出并登记 |
| `additionalProperties: false` 且无容器字段 | 只填声明字段；blocks 写成 `/app/output/blocks.json` 并在 `status_reason` 说明位置 |

**永远不要**为了放下 blocks 而新增 contract 未声明的顶层字段。

## 四、最小合法示例（示例，非正式案例答案）

```json
{
  "case_id": "demo-001",
  "status": "partial",
  "status_reason": "第 7 页为扫描页且环境无 OCR，该页仅保留图占位；其余 11 页已解析",
  "input": {
    "files": ["paper.pdf"], "language": "en", "page_count": 12,
    "extraction_method": ["pdftotext"], "extraction_issues": ["p.7 无文本层"],
    "coverage": "p.1-6, p.8-12"
  },
  "blocks": [
    {"block_id": "B-0001", "type": "title", "page": 1, "order": 1,
     "text": "A Demo Paper Title", "confidence": "high", "source": "text-layer"},
    {"block_id": "B-0002", "type": "heading", "page": 2, "order": 4,
     "number": "3.1", "level": 2, "text": "3.1 Setup", "confidence": "high", "source": "text-layer"},
    {"block_id": "B-0003", "type": "table", "page": 5, "order": 9,
     "number": "Table 2", "caption": "Ablation results",
     "rows": 2, "cols": 2, "cells": [["setting", "F1"], ["w/o X", "79.6"]],
     "confidence": "medium", "source": "text-layer", "issues": ["cell-merge"]}
  ],
  "artifacts": [{"path": "blocks.json", "kind": "data", "description": "全部解析块"}],
  "uncertainties": [{"item": "p.7", "issue": "无文本层", "next_check": "人工 OCR"}]
}
```

## 五、常见错误

| 错误 | 后果 | 正确做法 |
|---|---|---|
| 把两栏句子拼成一句 | 阅读顺序错，后续全错 | 按栏读，跨栏元素单列 |
| `text` 是转述而非原文 | 逐字性检查失败 | 直接复制页文本片段 |
| 表格只给 `rows/cols` 不给 `cells` | 单元格归属无法核验 | 补 `cells`，或降 `confidence` 并标 `issues` |
| 用 `cells=x/y` 通过暗示归属正确 | 值放错列也照样"通过" | 同时提供 `cell_boxes`，或明确写"归属未机检" |
| 页眉页脚混进正文 | "提得全"变"提得脏" | 单独成块 |
| 读不出的块直接删掉 | 覆盖率虚高 | 保留占位 + `issues` + `low` |
| 公式改写成文字 | 符号失真 | 保留编号或原符号 |
| 新增 contract 未声明的顶层字段 | 契约校验失败 | 放容器字段或独立 artifact |
