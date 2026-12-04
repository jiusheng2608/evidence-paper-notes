#!/usr/bin/env python3
"""selftest.py -- 内置断言（合成数据，不含任何官方案例答案）。

运行：python3 scripts/selftest.py
退出码：0 全通过；4 有失败。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ck_bib
import ck_contract
import ck_dedupe
import ck_norm
import ck_styles
import ck_text
import ck_verify

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


# ---------------------------------------------------------------- 1. BibTeX 解析

BIB = r"""
@string{jml = "Journal of Machine Learning"}
@comment{this is a comment with @ inside}
@preamble{"\newcommand{\noop}[1]{}"}

@article{smith2020,
  author = {Smith, John A. and Doe, Jane and others},
  title = {A Study of {DNA} {S}equencing and Its Limits},
  journal = jml,
  year = {2020},
  volume = {12},
  number = {3},
  pages = {45--67},
  doi = {https://doi.org/10.1000/ABC.123},
}

@inproceedings(doe2019,
  author = "Doe, Jane",
  title = "Preprint Title: A Subtitle",
  booktitle = {Proc. of the 2019 Conference on Things},
  year = 2019,
  pages = {1-10}
)
"""


def t_bib_parse():
    es = ck_bib.parse_bib(BIB)
    check("bib: 条目数=2", len(es) == 2, len(es))
    e = es[0]
    check("bib: key", e.key == "smith2020", e.key)
    check("bib: @string 宏展开", e["journal"] == "Journal of Machine Learning", e["journal"])
    check("bib: 嵌套花括号原样保留（保护大小写）", "{DNA}" in e["title"], e["title"])
    check("bib: 比较用题名去掉花括号", ck_norm.norm_title(e["title"]) == "a study of dna sequencing and its limits",
          ck_norm.norm_title(e["title"]))
    check("bib: pages 原样", e["pages"] == "45--67", e["pages"])
    check("bib: () 定界条目", es[1].key == "doe2019", es[1].key)
    check("bib: 数字值", es[1]["year"] == "2019", es[1]["year"])
    check("bib: DOI 规范化", ck_norm.norm_doi(e["doi"]) == "10.1000/abc.123",
          ck_norm.norm_doi(e["doi"]))
    check("bib: 行号记录", e.line > 0, e.line)


# ---------------------------------------------------------------- 2. 格式互转

def t_convert():
    es = ck_bib.parse_bib(BIB)
    csl = ck_bib.to_csl_json(es)
    check("csl: 条数一致", len(csl) == 2, len(csl))
    check("csl: 类型映射", csl[0]["type"] == "article-journal", csl[0]["type"])
    back = ck_bib.from_csl_json(csl)
    check("csl->bib: 键保留", [e.key for e in back] == ["smith2020", "doe2019"],
          [e.key for e in back])
    check("csl->bib: DOI 保留", ck_norm.norm_doi(back[0].f("doi")) == "10.1000/abc.123",
          back[0].f("doi"))
    ris = ck_bib.to_ris(es)
    check("ris: TY 标记", "TY  - JOUR" in ris, ris[:40])
    re_ = ck_bib.parse_ris(ris)
    check("ris 往返: 条数", len(re_) == 2, len(re_))
    check("ris 往返: 题名", re_[0].title.startswith("A Study of"), re_[0].title)
    bib2 = ck_bib.to_bibtex(es[0])
    check("bib 序列化: 含 doi", "doi = {" in bib2, bib2[:80])


# ---------------------------------------------------------------- 3. 引用定位

MD = """# 稿件

已有研究表明该方法在低资源场景下有效[1]。另一项工作给出了不同结论[2,3]。
多篇综述也支持这一判断[4-6]。

Smith (2020) 提出了新的框架，但 Doe 等人[7]认为其假设过强。
中文文献也有类似结论（张三，2021）。

Figure 1. 不同方法的效果对比[8]。

## References

[1] Smith J. A. A study of DNA sequencing. JML, 2020, 12(3): 45-67.
[2] Doe J. Preprint title. 2019.
[3] Roe R. Another paper. 2018.
[4] Aa A. Review one. 2017.
[5] Bb B. Review two. 2017.
[6] Cc C. Review three. 2017.
[7] Doe J. Third paper. 2020.
[8] Ee E. Figure source. 2016.
"""


def t_citations():
    span = ck_text.find_reference_section(MD)
    check("ref: 找到 References 段", span is not None)
    body = MD[: span[0]]
    items = ck_text.extract_reference_items(MD, span)
    check("ref: 条目数=8", len(items) == 8, len(items))
    check("ref: 首条编号", items[0]["num"] == 1, items[0]["num"])
    cites = ck_text.extract_citations(body, "markdown")
    nums = [c["labels"] for c in cites if c["label_kind"] == "num"]
    check("cite: 数字型检出", [1] in nums and [2, 3] in nums and [4, 5, 6] in nums, nums)
    check("cite: 范围展开", any(c["labels"] == [4, 5, 6] for c in cites), nums)
    ay = [c for c in cites if c["label_kind"] == "authoryear"]
    check("cite: 作者-年份检出>=2", len(ay) >= 2, len(ay))
    check("cite: 中文作者-年份", any("张三" in (c.get("who") or "") for c in ay),
          [c.get("who") for c in ay])
    check("cite: 不把列表条目当正文引用",
          all(c["start"] < span[0] for c in cites), [c["line"] for c in cites])
    check("cite: 句子上下文非空", all(c["sentence"] for c in cites))
    check("num: 压缩 1,2,3,5 -> 1–3, 5",
          ck_text.compress_nums([1, 2, 3, 5]) == "1–3, 5", ck_text.compress_nums([1, 2, 3, 5]))
    check("num: 压缩 1,2 -> 1, 2", ck_text.compress_nums([1, 2]) == "1, 2",
          ck_text.compress_nums([1, 2]))


def t_latex():
    tex = r"""
\section{Intro}
Previous work~\cite{smith2020,doe2019} shows this. Another~\citep[p.~3]{roe2018}.
\begin{thebibliography}{9}
\bibitem{smith2020} Smith, 2020.
\end{thebibliography}
"""
    span = ck_text.find_reference_section(tex)
    check("tex: 识别 thebibliography", span is not None)
    body = tex[: span[0]]
    cites = ck_text.extract_citations(body, "latex")
    check("tex: \\cite 多键", any(c["labels"] == ["smith2020", "doe2019"] for c in cites),
          [c["labels"] for c in cites])
    check("tex: 带可选参数的 \\citep", any(c["labels"] == ["roe2018"] for c in cites),
          [c["labels"] for c in cites])
    check("tex: 引用制判定", ck_styles.detect_style(cites) == "key-based",
          ck_styles.detect_style(cites))


# ---------------------------------------------------------------- 4. 去重

def t_dedupe():
    es = ck_bib.parse_bib(r"""
@article{a1, author={Smith, John}, title={Deep Learning for Seismic Imaging}, journal={Geophysics}, year={2020}, volume={85}, pages={1-12}, doi={10.1190/geo2020}}
@article{a2, author={Smith, John}, title={Deep learning for seismic imaging.}, journal={Geophysics}, year={2020}, volume={85}, pages={1-12}, doi={https://doi.org/10.1190/GEO2020}}
@article{b1, author={Smith, John}, title={Deep Learning for Seismic Imaging}, journal={arXiv preprint}, year={2019}, eprint={2001.00001}, archiveprefix={arXiv}}
@article{c1, author={Smith, John}, title={A Completely Different Topic on Faults}, journal={Tectonics}, year={2020}}
@article{d1, author={Lee, K.}, title={Deep Learning for Seismic Imaging}, journal={Geophysics}, year={2020}, doi={10.9999/other}}
""")
    dd = ck_dedupe.dedupe(es)
    keys = [e.key for e in dd["entries"]]
    check("dedupe: 同 DOI 合并", "a2" not in keys, keys)
    check("dedupe: 预印本不静默合并", "b1" in keys, keys)
    check("dedupe: 疑似重复被记录", any(d["decision"] == "probable" for d in dd["decisions"]),
          dd["decisions"])
    check("dedupe: 同名作者不同题名不合并", "c1" in keys, keys)
    check("dedupe: 不同 DOI 不合并", "d1" in keys, keys)
    check("dedupe: 输出条数", len(dd["entries"]) == 4, len(dd["entries"]))
    check("dedupe: 合并留痕", all("_merged_from" in c["entry"] for c in dd["clusters"]))
    merged = [c for c in dd["clusters"] if "a1" in c["keys"]][0]
    check("dedupe: 合并理由可读", any("DOI" in r for r in merged["reasons"]), merged["reasons"])


# ---------------------------------------------------------------- 5. 校验

def t_verify():
    es = ck_bib.parse_bib(r"""
@article{k1, author={Smith, John}, title={Paper One}, journal={J}, year={2020}, pages={9-3}, doi={not-a-doi}}
@article{k1, author={Smith, John}, title={Paper Two}, journal={J}, year={3000}}
@article{k3, author={Smith, John}, title={Paper Three}, journal={J}, year={2020}, doi={10.1000/dup}}
@article{k4, author={Smith, John}, title={Paper Four}, journal={J}, year={2020}, doi={10.1000/DUP}}
@article{k5, title={No Author Paper}, journal={J}, year={2020}}
""")
    md = "Text with cite[1] and [9]. Another[2].\n"
    cites = ck_text.extract_citations(md, "text")
    ver = ck_verify.verify(md, "text", es, cites, ref_items=[], style="numeric")
    codes = [i["code"] for i in ver["issues"]]
    check("verify: 编号越界", "NUMBER_OUT_OF_RANGE" in codes, codes)
    check("verify: 重复键", "DUP_KEY" in codes, codes)
    check("verify: DOI 非法", "DOI_INVALID" in codes, codes)
    check("verify: 年份异常", "YEAR_SUSPECT" in codes, codes)
    check("verify: 页码倒置", "PAGES_INVERTED" in codes, codes)
    check("verify: 缺作者", "FIELD_MISSING" in codes, codes)
    check("verify: 重复 DOI", "DUP_DOI" in codes, codes)
    check("verify: 孤儿条目", "LIST_ORPHAN" in codes, codes)
    check("verify: 未解析引用", len(ver["unresolved"]) >= 1, ver["unresolved"])
    check("verify: 计数一致", ver["counts"]["error"] + ver["counts"]["warn"] +
          ver["counts"]["info"] == len(ver["issues"]))


# ---------------------------------------------------------------- 6. 编号重排

def t_renumber():
    es = ck_bib.parse_bib(r"""
@article{A, author={Aa A}, title={Alpha}, year={2020}}
@article{B, author={Bb B}, title={Beta}, year={2020}}
@article{C, author={Cc C}, title={Gamma}, year={2020}}
""")
    md = "First[2]. Then[1]. Again[3].\n"
    cites = ck_text.extract_citations(md, "text")
    order, mapping, bad = ck_verify.plan_numbering(es, cites, "numeric")
    check("renumber: 新顺序按首次出现", [e.key for e in order] == ["B", "A", "C"],
          [e.key for e in order])
    check("renumber: 映射 2->1", mapping.get(2) == 1, mapping)
    new, changes = ck_text.rewrite_numbers(md, cites, mapping)
    check("renumber: 正文改写", new.strip() == "First[1]. Then[2]. Again[3].",
          new.strip())
    check("renumber: 只记录真正改动的标记", len(changes) == 2, len(changes))


# ---------------------------------------------------------------- 7. 渲染

def t_render():
    e = ck_bib.parse_bib(r"""
@article{x1, author={Smith, John A. and Doe, Jane and Roe, Richard and Poe, Edgar},
 title={A Study of Things}, journal={Journal of Things}, year={2020}, volume={12},
 number={3}, pages={45-67}, doi={10.1000/xyz}}
""")[0]
    g = ck_styles.render_gbt(e, 1)
    check("gbt: 序号+类型标识(有 DOI 用 [J/OL])", g.startswith("[1] ") and "[J/OL]" in g, g)
    nodoi = ck_bib.parse_bib(r"@article{n, author={A, B}, title={T}, journal={J}, year={2020}}")[0]
    check("gbt: 无 DOI 用 [J]", "[J]" in ck_styles.render_gbt(nodoi, 1),
          ck_styles.render_gbt(nodoi, 1))
    check("gbt: 卷期页", "12(3): 45-67" in g, g)
    check("gbt: 超 3 作者加 et al", "et al" in g, g)
    check("gbt: DOI 结尾", "DOI: 10.1000/xyz" in g, g)
    a = ck_styles.render_apa(e)
    check("apa: 年份括号", "(2020)." in a, a)
    check("apa: DOI 链接", "https://doi.org/10.1000/xyz" in a, a)
    check("apa: 页码 en dash", "45–67" in a, a)
    zh = ck_bib.parse_bib(r"""
@article{z1, author={张三 and 李四}, title={中文论文题名}, journal={中国科学}, year={2021},
 volume={51}, number={2}, pages={100-110}}
""")[0]
    gz = ck_styles.render_gbt(zh, 2)
    check("gbt: 中文条目", "张三, 李四" in gz and "[J]" in gz, gz)
    check("gbt: 中文作者-年份", "（张三" in ck_styles.intext_gbt_ay(zh),
          ck_styles.intext_gbt_ay(zh))


# ---------------------------------------------------------------- 8. 契约映射

def t_contract():
    contract = {
        "case_id": {"type": "string"},
        "citation_map": {"type": "array", "description": "citation positions"},
        "deduplicated_references": {"type": "array", "description": "merge duplicates"},
        "issues": {"type": "array"},
        "run_status": {"type": "string", "enum": ["success", "partial", "failed"]},
        "unknown_thing": {"type": "object"},
    }
    internal = {"case_id": "c1", "citations": [{"a": 1}], "reference_list": [{"k": 1}],
                "issues": [{"c": 1}], "status": "ok", "dedupe": {"n": 0}}
    res, audit = ck_contract.build_result(internal, contract, "output_contract", "c1")
    check("contract: 全部键存在", set(contract) <= set(res), list(res))
    check("contract: citation_map 映射", res["citation_map"] == [{"a": 1}], res["citation_map"])
    check("contract: dedupe 映射", res["deduplicated_references"] == [{"k": 1}],
          res["deduplicated_references"])
    check("contract: status 适配枚举", res["run_status"] == "success", res["run_status"])
    check("contract: 未知键置 null 并留档",
          res["unknown_thing"] is None and any(u["key"] == "unknown_thing" for u in audit["unmapped"]),
          audit["unmapped"])
    check("contract: 轻校验无告警", ck_contract.validate_light(res, contract) == [],
          ck_contract.validate_light(res, contract))


# ---------------------------------------------------------------- 9. 负向

def t_negative():
    es = ck_bib.parse_bib(r"""
@article{n1, author={Smith, John}, title={Paper}, journal={J}, year={2020}, doi={10.1000/ok}}
""")
    es[0]["doi"] = "10.1000/ok"  # 正确
    md = "Claim[1].\n"
    cites = ck_text.extract_citations(md, "text")
    v1 = ck_verify.verify(md, "text", es, cites, style="numeric")
    check("neg: 干净样例无 error", v1["counts"]["error"] == 0, v1["counts"])
    es[0]["year"] = "1999"
    v2 = ck_verify.verify(md, "text", es, cites, style="numeric")
    check("neg: 篡改年份 -> 孤儿? 不误报 error", v2["counts"]["error"] == 0, v2["counts"])
    es2 = ck_bib.parse_bib(r"@article{n2, author={Smith, John}, title={Paper}, journal={J}, year={2020}}")
    cites2 = ck_text.extract_citations("Claim[2].\n", "text")
    v3 = ck_verify.verify("Claim[2].\n", "text", es2, cites2, style="numeric")
    check("neg: 编号越界被拒", v3["counts"]["error"] >= 1, v3["counts"])
    md2 = "Claim (Smith, 2020).\n"
    c2 = ck_text.extract_citations(md2, "text")
    v4 = ck_verify.verify(md2, "text", es, c2, style="author-year")
    check("neg: 作者-年份错配被检出", len(v4["unresolved"]) == 1 or v4["counts"]["error"] >= 1,
          v4["unresolved"])
    check("neg: 空输入不崩溃", ck_verify.verify("", "text", [], [], style="unknown")["issues"] == [])


def main():
    for fn in (t_bib_parse, t_convert, t_citations, t_latex, t_dedupe, t_verify,
               t_renumber, t_render, t_contract, t_negative, t_align):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(fn.__name__ + ": 异常", False, f"{type(e).__name__}: {e}")
    total = len(RESULTS)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{total - len(failed)}/{total} passed")
    return 0 if not failed else 4




# ---------------------------------------------------------------- 10. 印刷编号对齐

def t_align():
    import citekit
    es = ck_bib.parse_bib(r"""
@article{a, author={Aa, An}, title={Alpha paper}, journal={J}, year={2020}, doi={10.1000/a}}
@article{b, author={Bb, Bo}, title={Beta paper}, journal={J}, year={2020}, doi={10.1000/b}}
@article{c, author={Cc, Cy}, title={Gamma paper}, journal={J}, year={2020}, doi={10.1000/c}}
""")
    base = {i + 1: e for i, e in enumerate(es)}
    # 列表顺序 = A, C, B（与 bib 顺序不同，但逐条可对齐）
    items = [
        {"num": 1, "raw": "AA A. Alpha paper[J]. J, 2020, 1(1): 1-10. DOI: 10.1000/a."},
        {"num": 2, "raw": "CC C. Gamma paper[J]. J, 2020, 1(3): 21-30. DOI: 10.1000/c."},
        {"num": 3, "raw": "BB B. Beta paper[J]. J, 2020, 1(2): 11-20. DOI: 10.1000/b."},
    ]
    m, iss, ok = citekit._align_by_printed_list(es, es, {}, items, "numeric", base)
    check("align: 可对齐时可靠", ok is True)
    check("align: 按列表解析 [2]->gamma", m.get(2) is not None and m[2].key == "c",
          {k: (v.key if v else None) for k, v in m.items()})
    check("align: 位置差异被报出", any(i["code"] == "LIST_BIB_ORDER_MISMATCH" for i in iss),
          [i["code"] for i in iss])

    # 条数不符 -> 不可靠，必须保留原编号
    m2, iss2, ok2 = citekit._align_by_printed_list(es, es, {}, items[:2], "numeric", base)
    check("align: 条数不符 -> 不可靠", ok2 is False)
    check("align: 条数不符 -> 保留原始映射", m2 == base)
    check("align: 条数不符 -> LIST_BIB_ALIGN_FAILED",
          any(i["code"] == "LIST_BIB_ALIGN_FAILED" for i in iss2), [i["code"] for i in iss2])

    # 有条目认不出 -> 不可靠
    items3 = list(items)
    items3[2] = {"num": 3, "raw": "ZZ Z. Completely unrelated title[J]. J, 2020, 1(1): 1-2."}
    m3, iss3, ok3 = citekit._align_by_printed_list(es, es, {}, items3, "numeric", base)
    check("align: 认不出条目 -> 不可靠", ok3 is False and m3 == base)
    check("align: 认不出条目 -> ALIGN_FAILED",
          any(i["code"] == "LIST_BIB_ALIGN_FAILED" for i in iss3))


if __name__ == "__main__":
    sys.exit(main())
