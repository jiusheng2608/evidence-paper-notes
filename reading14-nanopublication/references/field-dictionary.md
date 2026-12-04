# 字段字典与受控词表

## 1. result.json 顶层字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 取自 `case.json`，必须存在 |
| `status` | enum | `success \| partial \| stuck \| failed` |
| `summary` | string | 一句话结论，含断言数与已验证数 |
| `sources[]` | array | 来源元数据：`doc_id, file, title, authors, year, doi, version, sha256, pages, text_layer, extraction_method, iri` |
| `claims[]` | array | 每条断言的主结果（见 §2） |
| `evidence[]` | array | 证据索引，与 claims 一一对应，便于下游只取证据 |
| `nanopubs[]` | array | `uri, claim_id, graphs[3]{role,iri}, fingerprint, duplicate_of` |
| `entities[]` | array | 出现过的实体 IRI（去重） |
| `relations[]` | array | 出现过的关系 IRI（去重） |
| `provenance` | object | `agent, skill_version, schema, run_at, extractor` |
| `publication_info` | object | `created, creator, version` |
| `uncertainty[]` | array | `{kind, claim_ids?, detail}`：`evidence_unverified / duplicate_assertion / not_started` |
| `limitations[]` | array | 方法边界（固定写两条：实体 IRI 本地铸造、URI 非官方 Trusty URI） |
| `problems[]` | array | 构建期发现的问题码：`E_EVIDENCE_NOT_FOUND / W_PAGE_INFERRED / W_MODALITY_OVERCLAIM / W_OFFSET_APPROXIMATE` |
| `artifacts` | object | 产物相对路径 |
| `contract` | object | `declared[]`（case.json 要求）、`mapped[]`、`unmapped[]`、`schema_errors[]` |
| `checks` | object | `claims, verified, unverified[], problems` |
| `runtime` | object | 运行环境记录 |
| `contract.declared` | array | 构建回填的字段清单；**校验器不采信**，它会重读 case.json 自行比对（C02） |

## 2. claims[] 元素

| 字段 | 说明 |
|---|---|
| `claim_id` | 稳定短 id |
| `claim_uri` | `<nanopub>#claim` |
| `nanopub_uri` | 内容寻址的纳米出版物 URI |
| `text` | 断言文本 |
| `assertion.subject{label, iri, type, id_source}` | `id_source ∈ external \| minted` |
| `assertion.predicate{iri, label, source}` | `source ∈ external \| controlled \| minted` |
| `assertion.object{label, iri, type, unit, value, datatype, id_source}` | 定量结果时 `iri` 为 `null`，改由 `value` + `datatype`（`xsd:decimal` 等）承载；`id_source ∈ external \| minted \| literal` |
| `assertion.qualifiers{modality, polarity, condition, population, context}` | 原样保留 |
| `evidence{doc_id, page, paragraph, quote, char_start, char_end, support, verified, locate_method, figure_table}` | `verified` 由定位结果决定；`page` 同时写入 TriG 的 `npx:page` 与 JSON-LD，三处必须一致 |
| `confidence{level, basis}` | 依据必须可复述 |
| `status` | 断言级状态 |
| `duplicate_of` | 与已有断言内容完全相同时指向首个 claim_id；此时复用同一 `nanopub_uri`，不重复生成图块 |

## 3. 受控词表

### 3.1 关系（`scripts/relation_vocab.json` 为机器可读副本）

| id | IRI | 极性 | 使用边界 |
|---|---|---|---|
| Increases | `npx:Increases` | positive | 数值/量升高；宾语放被测量 |
| Decreases | `npx:Decreases` | negative | 数值/量降低 |
| PositivelyRegulates | `RO:0002213` | positive | 实体/过程间的调控，非数值变化 |
| NegativelyRegulates | `RO:0002212` | negative | 同上 |
| Regulates | `RO:0002211` | neutral | 只说"调控"未给方向 |
| AssociatesWith | `npx:AssociatesWith` | neutral | 仅统计关联，禁止升格因果 |
| Causes | `npx:Causes` | neutral | 需明确因果措辞或干预实验 |
| Binds | `npx:Binds` | neutral | 结合/互作，测定方法进 condition |
| ExpressedIn | `npx:ExpressedIn` | neutral | 表达/定位，组织与阶段进 qualifiers |
| LocatedIn | `RO:0001025` | neutral | 空间定位 |
| HasInput / HasOutput | `RO:0002233 / RO:0002234` | neutral | 反应输入输出 |
| IsPartOf / HasPart | `npx:` | neutral | 组成关系 |
| Measures | `npx:Measures` | neutral | 报告测量值，value+unit 必填 |
| Improves / Worsens | `npx:` | ± | 比较性性能结论，指标进 qualifiers |

`npx:` = `https://w3id.org/nanopub-skill/ns#`。
**只在映射无歧义时给 RO 交叉引用**；词表外关系会被铸成 `npx:<CamelCase>` 并标 `minted`，校验器给 `C11_VOCAB_COVERAGE` warning——这是提示，不是错误。

### 3.2 模态

`Demonstrates`（原文明确证实）/ `Suggests`（suggest, indicate）/ `May`（may, might, could）/ `Uncertain`（unclear, unknown）/ `NotReported`（原文无表态）。
原文有 hedge 而标成 `Demonstrates` → `W_MODALITY_OVERCLAIM`。

### 3.3 证据支持类型

`Direct`（原文直接陈述）/ `Indirect`（原文陈述了等价事实，需一步等价替换）/ `Inferential`（需多步推理，必须在 `confidence.basis` 说明）。

### 3.4 断言状态

`Asserted`（原文断言）/ `Hypothesis`（原文为假设或推测）/ `Contested`（材料内存在相反结论）/ `Unresolved`（材料不足以判断）。

## 4. 命名空间

| 前缀 | IRI | 用途 |
|---|---|---|
| `np` | `http://www.nanopub.org/nschema#` | 纳米出版物三图结构（assertion / provenance / pubinfo） |
| `npx` | `https://w3id.org/nanopub-skill/ns#` | 本 Skill 扩展（断言限定、证据、状态） |
| `prov` | `http://www.w3.org/ns/prov#` | 溯源 |
| `dcterms` | `http://purl.org/dc/terms/` | 出版信息 |
| `oa` | `http://www.w3.org/ns/oa#` | 文本引用选择器（TextQuoteSelector） |
| `rdf` / `xsd` | 标准 | 类型与字面量 |

## 5. validation_report.json

| 字段 | 说明 |
|---|---|
| `status` | `pass` / `fail` |
| `counts` | `checks` / `errors` / `warnings` |
| `checks[]` | `{id, severity, status, detail}`，id 形如 `C04_URI_DETERMINISM` |
| `errors[]` / `warnings[]` | 失败项与告警项 |
| `independent_of_builder` | 恒为 `true`：校验器不 import 构建代码 |

## 6. 校验项清单（C01–C16）

`validate.py` 每次运行产出 19 项（契约是 JSON Schema 时多一项 C02c）。`error` 决定退出码 1，`warn` 只记录。

| id | 级别 | 检查什么 | 数据来源 |
|---|---|---|---|
| `C01_REQUIRED_FIELDS` | error | `case_id` 存在；每条 claim 有 `claim_id/text/assertion/evidence/nanopub_uri`；`stuck` 且无 claim 时豁免 | result.json |
| `C02_CONTRACT_COVERAGE` | error | `case.json:output_contract` 声明的字段全部非空，且与构建回填的 `declared` 无对称差 | **case.json 重读** |
| `C02b_CONTRACT_UNMAPPED` | warn | 声明了但无法回填的字段 | result.json |
| `C02c_CONTRACT_SCHEMA` | error | 契约是 JSON Schema 时的结构违规（仅此时存在） | case.json + result.json |
| `C03_URI_SYNTAX` | error | `https://w3id.org/np/RA<43 位 base64url>` | result.json |
| `C04a_CLAIM_COUNT` | error | `claims.json` 条数 = `result.claims` 条数 | 两者 |
| `C04b_NANOPUB_COUNT` | error | claim 使用的唯一 URI 集合 = `result.nanopubs` 的 URI 集合 | result.json |
| `C04_URI_DETERMINISM` | error | 由 `claims.json` 独立重建 payload 复算 URI；`run_at` 固定 1970 | **claims.json + pages.json** |
| `C05_ID_UNIQUENESS` | error | claim_id 不重复；同一 URI 不对应不同 text | result.json |
| `C06_EVIDENCE_LOCATED` | error | 引文在指定页原文中重新定位，偏移一致 | **pages.json 原文** |
| `C07_PAGE_IN_RANGE` | error | 页码落在 `1..pages_total` | pages.json |
| `C08_TRIG_REPARSES` | error | TriG 可逐行重解析，图块数 = 3 × 唯一 nanopub 数 | **nanopubs.trig** |
| `C09_ASSERTION_SERIALIZED` | error | 每条 claim 的核心三元组确实出现在断言图里 | **nanopubs.trig** |
| `C10_JSONLD_PARSES` | error | JSON-LD 可解析，命名图对象数 = 3 × 唯一 nanopub 数 | **nanopubs.jsonld** |
| `C15_URI_FROM_ARTIFACT` | error | **只凭 TriG** 反推 URI；`page`/`paragraph` 必须是规范 `xsd:integer` | **nanopubs.trig** |
| `C16_PROVENANCE_DATATYPES` | error | `charStart/charEnd`→integer、`evidenceVerified`→boolean、`endedAtTime/created`→dateTime、`quote/pageLabel/locateMethod`→无 datatype | **nanopubs.trig** |
| `C11_VOCAB_COVERAGE` | warn | 谓词是否落在受控词表内（词表外会标 `minted`） | relation_vocab.json |
| `C12_POLARITY_CONSISTENT` | error | `Increases`/`Decreases` 等关系的极性与声明极性一致 | relation_vocab.json + result |
| `C13_ATOMICITY_LINT` | warn | 多句 / 过长 / 并列连接词的原子性提示 | result.json |
| `C14_STATUS_HONESTY` | error | `status=success` 时不允许存在 `verified=false` 的证据 | result.json |

`validate.py` 不 import `build_nanopubs.py`：断言图与签名在本文件内独立实现，两侧实现不一致会直接报错，而不是互相掩盖。
