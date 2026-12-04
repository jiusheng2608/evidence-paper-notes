# 失败模式与处置（failure modes）

题面"可靠体验 10 分"里，异常处理占 3 分。这里的每一条都是**明确动作 + 明确状态**，不允许"看起来成功了"。

## 1. 输入层

| 情况 | 判定 | 动作 | 状态 |
|---|---|---|---|
| `/input/case.json` 缺失或不可解析 | 无法确定 contract | 只用 `task.md`，把 contract 缺失写进 `limits`，`output_contract_fields` 置空 | `partial` |
| `task.md` 缺失 | 无法确定任务口径 | 读 case.json 的 `task`/`instruction` 字段；两者都无 → `blocked` | `blocked` |
| 正文文件不存在 | 事实依据缺失 | **不生成任何文本**，报路径清单 | `blocked` |
| 编码混乱（GBK/UTF-16/混合） | 可能读出乱码 | 依次尝试 utf-8-sig → utf-8 → gb18030 → latin-1，记录 `encoding`；仍失败则逐行替换并标 `encoding_lossy` | `partial` |
| 源文本为空（PDF 无文字层/扫描件） | 无可润色对象 | 若镜像有 `ocr-tool` 则 OCR，并在 `sources` 标 `ocr: true`；无 OCR → `blocked`，不得编造内容 | `blocked`/`partial` |
| 输入被截断（结尾无标点、句子断裂） | 无法判断完整性 | 最后一段标 `truncated_input`，不补写 | `partial` |

## 2. 语言与体例层

| 情况 | 判定 | 动作 |
|---|---|---|
| 中英日混排 | 目标语不确定 | 以主体语言为目标语，其他语言片段原样保留并标 `LANG_MIXED` |
| 公式与引用混杂（`$...$` 内含 `\cite`） | 字面比对可能误报 | 公式整体作为不可改块原样搬运，比对用归一化字符串 |
| 目标语域不明 | 无法判断"说得像" | 保持原文语域，`uncertainty` 记 `register_unknown`，不套模板 |
| 原文本身有语法歧义（改法不唯一） | 可能改错原意 | 只改可判定的硬错误，歧义处保留并标注 |
| 术语表内部冲突（同一 source 两个 target） | 无法自动选 | 取第一条并在 `uncertainty` 记 `glossary_conflict`，不改该术语 |

## 3. 工具层

| 情况 | 判定 | 动作 |
|---|---|---|
| `pdftotext` / `pypdf` 都不可用 | 无法读 PDF | 报 `RuntimeError`，退出码 3，状态 `blocked`；**不得凭文件名猜内容** |
| `python-docx` 缺失 | 不能读 DOCX | 用内置 zip+xml 解析（`segment_source.py` 已实现），只取段落与标题样式 |
| 无 LaTeX 编译器 | 不能出 PDF 预览 | 产物仍交付 `.tex` + `.md`，`previews` 置空并说明 |
| 无 Office 渲染器 | 不能出 DOCX 预览 | 交付 `.md`/`.txt` 可编辑稿，`previews` 置空并说明 |
| 脚本报错 | 流程中断 | 保留已完成部分，写 `partial` + `limits`，不重试到超时 |

## 4. 预算层

| 情况 | 动作 |
|---|---|
| 输入超长（> 15000 词） | 按章节分批，先出第一批可用结果再继续；每批完成后立即落盘 `result.json` |
| 64 次请求将耗尽 | 保底策略：先把所有单元按"只改硬错误"过一遍（1 次/批），再回头做语域优化 |
| 900 秒将耗尽 | 立即 `finalize_result.py` 落盘当前结果，状态 `partial`，`limits` 写清未处理单元 |

## 5. 绝不允许的行为

1. 把没读到的原文"补"出来。
2. 用领域常识补数字、补引用、补样本量。
3. 机检有 error 却报 `status: ok`。
4. 漏段却声称"全文已处理"。
5. 把声明机制当成改数的免责通道（改数/删引用/反转否定即使声明也是 error）。
6. 在 `result.json` 里写 benchmark 分数或自评得分。

## 6. 状态语义（本 Skill 内部）

| status | 含义 | 何时用 |
|---|---|---|
| `ok` | 全部单元已处理，机检无 error 无 warn | 理想态 |
| `ok_with_warnings` | 全部单元已处理，机检无 error，有 warn | 常见态，需人工过一遍 warn |
| `partial` | 有漏段或有机检 error | 必须写 `limits` |
| `blocked` | 无可用产物 | 必须写原因 |

注意：若将来映射到平台 handoff manifest，`status` 只能取 `partial / failed / stuck`，**不能写 `complete`（被枚举拒绝），也不能写 `success`（schema 直接拒）**。详见 `02_官方接口与评分边界.md` 第 3.1 节。

## 7. v2 新增的异常面

| 情况 | 判定 | 动作 | 状态 |
|---|---|---|---|
| `output_contract` 含未识别的**容器**键 | 包装名未知，子字段可能认识 | 递归映射子字段，记 `MAPPING_CONTAINER_UNMAPPED` | 不变 |
| `output_contract` 含未识别的**叶子**键 | 无法映射 | 置 `null`，列入 `unmapped_keys`，记 `MAPPING_KEY_UNMAPPED` | 不变 |
| `required` 键映射为空 | 无法满足硬要求 | 记 `required_missing` + `MAPPING_REQUIRED_EMPTY` | **partial** |
| contract 类型与产出类型冲突 | 例如要 array 给了 string | 保留实际值，记 `MAPPING_TYPE_CONFLICT` | `ok_with_warnings` |
| 数组键无法识别但字段名可推断 | 例如 `change_log` 未登记 | 按字段名匹配到 `changes`，记 `array-inferred` | 不变 |
| 句级配对覆盖率 < 0.6 | 结论不可用 | 退回单元级 + `SENTENCE_PAIR_UNRELIABLE` | 不变 |
| 双语某单元缺 `target` | 缺口 | 保留原文、标 `gap`、写进 `limits` | 不变 |
| 双语整篇缺译 | 无法对齐 | 全部 `aligned=false`，`limits` 说明，不补写 | partial |
| 长文超出预算 | 只能部分处理 | 先 phase 1 覆盖，`missing_units` 照实写 | **partial** |
| DOCX 无 `word/document.xml` | 不是 Word 文件 | `read_docx` 抛错 → 退出码 3 | blocked |
| DOCX 解析出 0 个文本块 | 空文档或结构异常 | 抛错，不产出 units.json | blocked |
| PDF 无文字层 | 扫描件 | 报错并提示需 OCR，不产出空结果 | blocked |
| 表格行被当正文 | 表格结构丢失 | 每行独立成 `table` 单元，单元格以 `\|` 分隔 | 不变 |

**一句原则**：宁可输出 `partial` + 缺口清单，也不要输出看起来完整的 `ok`。评审能接受缺口，不能接受假完整。
