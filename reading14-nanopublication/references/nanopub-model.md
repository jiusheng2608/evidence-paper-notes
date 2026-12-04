# Nanopublication 数据模型与 URI 方案

## 1. 四图结构

一条断言 = 一个纳米出版物 = 三个命名图 + 一个声明节点（pubinfo 图内）。

```
<np>  a np:Nanopublication
      np:hasAssertion      <np#assertion>     # 断言：可判真假的核心
      np:hasProvenance     <np#provenance>    # 溯源：证据 + 来源 + 活动
      np:hasPublicationInfo <np#pubinfo>      # 出版信息：谁在何时发布了它
```

三个 `np:has*` 三元组按惯例写在 **pubinfo 图**内。

### assertion 图

```turtle
<ZX-1> npx:Increases <lactate-secretion> .          # 核心三元组：唯一必须存在的可判定事实

<np#claim> a npx:ScientificClaim, npx:QualifiedAssertion ;
    rdf:subject   <ZX-1> ;
    rdf:predicate npx:Increases ;
    rdf:object    <lactate-secretion> ;
    npx:claimText "..." ;
    npx:claimId "c001" ;
    npx:modality npx:Demonstrates ;
    npx:polarity npx:Positive ;
    npx:condition "10 uM, 24 h" ;
    npx:population "cultured human hepatocytes" ;
    npx:confidenceLevel npx:High ;
    npx:confidenceBasis "..." ;
    npx:claimStatus npx:Asserted ;
    npx:subjectIdSource npx:Minted .
```

- **核心三元组单独存在**：SPARQL 可以直接 `?s ?p ?o` 查到，不需要理解限定结构。
- **声明节点用 `rdf:subject/predicate/object` 就地具象化**：标准 RDF 词表，任何三元组库都能读；限定条件挂在同一节点上，不引入 RDF-star 之类实验特性。
- `subjectIdSource` / `objectIdSource` = `Minted | External`：**明确区分"这是权威 IRI"还是"这是本地按标签铸的 IRI"**，下游不会被误导。

### provenance 图

```turtle
<np#claim> npx:evidence <np#evidence> ;
           prov:wasDerivedFrom <source-doc> ;
           prov:wasGeneratedBy <np#activity> .

<np#evidence> a npx:EvidenceSpan ;
    oa:hasSource   <source-doc> ;
    oa:hasSelector <np#selector> ;
    npx:quote "increased lactate secretion by 38% relative to vehicle controls" ;
    npx:page 1 ; npx:paragraph 1 ; npx:charStart 137 ; npx:charEnd 200 ;
    npx:supportType npx:Direct ;
    npx:evidenceVerified true ;
    npx:locateMethod "exact" .

<np#selector> a oa:TextQuoteSelector ;
    oa:exact "..." ; oa:prefix "前 60 字" ; oa:suffix "后 60 字" .

<np#activity> a prov:Activity ;
    prov:used <source-doc> ;
    prov:wasAssociatedWith <agent> ;
    prov:endedAtTime "2026-12-04T04:02:37Z"^^xsd:dateTime .
```

`oa:TextQuoteSelector` 的 `exact/prefix/suffix` 是 W3C Web Annotation 标准做法：即使 PDF 版本重排，也能靠上下文重新定位。

### pubinfo 图

```turtle
<np> dcterms:created "..."^^xsd:dateTime ;
     dcterms:creator <agent> ;
     dcterms:title "论文标题 -- c001" ;
     prov:wasAttributedTo <agent> ;
     npx:version "1" ; npx:skillVersion "0.1.0" ;
     npx:caseId "..." ;
     npx:sourceDocument <source-doc> ;
     npx:sourceDoi "unknown" .     # 没有 DOI 时显式写 unknown，不省略
```

来源文档 `npx:sourceDocument` 指向 `https://w3id.org/nanopub-skill/source/<sha256 前 16 位>`——**内容哈希做身份**，同一 PDF 换个文件名也还是同一来源。

## 2. URI 方案

```
https://w3id.org/np/RA<43 位 base64url>
```

计算：`base64url_nopad(sha256(sha256(payload)))[:43]`，前缀 `RA`。

`payload` = 断言图全部三元组的排序 N-Triples 行（纳米出版物 URI 以占位符代入）+ 证据签名 `[quote, page, paragraph, doc_iri, support]`（`doc_iri` 由来源文件 sha256 派生，与 TriG 中 `oa:hasSource` 同一 IRI，因此 URI 可仅凭产物复算）。

**刻意排除**：时间戳、agent IRI、pubinfo 文本。理由：
- 包含时间戳会让同一论文每次运行产生不同 URI，破坏"稳定标识符"这个前提；
- 断言 + 证据定位才是这条知识单元的身份，同一论文同一断言重复运行必须得到同一 URI。

**可验证**：`validate.py` 的 `C04_URI_DETERMINISM` 从 `claims.json` 重新计算并比对，不一致直接 error。这是"追得回"的机器证明，不是文字承诺。

**诚实的边界**：本方案借鉴 Trusty URI 的 artifact code 形态（`RA` + base64url SHA-256、双重哈希防长度扩展），但官方 Trusty URI 对整份规范化文档（含 pubinfo）取哈希，本实现不是。因此我们不声称官方 Trusty URI 合规，只在 `limitations` 里写明。评审可以用我们自己的校验器复现，不需要信任任何第三方服务。

## 3. 序列化

| 文件 | 格式 | 校验方式 |
|---|---|---|
| `nanopubs.trig` | TriG，每个命名图一个 `GRAPH <iri> { ... }` 块，块内为纯 N-Triples | `parse_nt_block()` 逐行重解析 + rdflib Dataset 交叉验证（本地可用时） |
| `nanopubs.jsonld` | JSON-LD 1.1，`@graph` 内每个元素是一个带 `@id` 的命名图 | `json.load` + 图对象数量比对 |
| `claims.jsonl` | 每行一条 claim 的 canonical JSON | 逐行 `json.loads` |

选择"块内纯 N-Triples"是刻意的：任何语言的 RDF 库、甚至 20 行正则都能读，**不依赖 Turtle 前缀展开**。同时 `@prefix` 头保留，人工阅读也友好。
