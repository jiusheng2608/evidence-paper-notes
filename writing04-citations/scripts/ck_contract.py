"""ck_contract.py -- 把内部结果映射到运行时 output_contract 的字段上。

为什么需要这一层：`output_contract` 只在运行时由 `/input/case.json` 给出，字段名事先未知。
硬编码字段名会导致"结果算对了但没落到契约字段上"。这里用"字段名+描述"双向匹配，
并把匹配依据写进 `_contract_map`，未命中的契约键显式置 null 并记录，绝不静默丢弃。
"""
import json
import re

# 契约键 -> 内部字段的匹配规则（**顺序即优先级**：先命中先返回）
# 规则顺序的坑：键名里同时含"引用"和"问题"时（如 citation_issues），必须让 issues 先命中，
# 否则会被当成引用列表。同理 duplicate_references 必须命中 dedupe 而不是 reference_list。
SYNONYMS = [
    (r"case_?id|task_?id|sample_?id", "case_id"),
    (r"^status$|run_?status|state", "status"),
    (r"summary|abstract|overview|结论摘要|概述", "summary"),
    (r"issue|problem|finding|diagnos|check_?result|问题|缺陷", "issues"),
    (r"dedup|merge|duplicate|去重|归并", "dedupe"),
    (r"citation_?list|citations?|intext|正文引用|引用点", "citations"),
    (r"bibliograph|reference_?list|references|refs|文献表|参考文献", "reference_list"),
    (r"change|diff|modif|edit|修改记录|改动", "changes"),
    (r"uncertain|ambigu|不确定|存疑", "uncertainty"),
    (r"limit|boundar|scope|边界|局限", "limits"),
    (r"source|provenance|evidence|trace|来源|证据", "sources"),
    (r"artifact|output_?file|deliverable|产物|文件", "artifacts"),
    (r"report|markdown|说明", "report_markdown"),
    (r"style|format|规范|格式", "target_style"),
    (r"stat|count|metric|统计", "stats"),
    (r"manuscript|draft|稿件|正文文件", "manuscript_path"),
    (r"verif|consisten|校验|一致性", "verification"),
    (r"number|renumber|编号", "numbering"),
]

# 无论契约是否声明，都必须在顶层出现的键（保证 result.json 结构稳定）
STABLE_KEYS = ("case_id", "status", "sources", "uncertainty", "limits")


def _norm(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(s).lower())


def _spec_text(spec):
    if isinstance(spec, dict):
        parts = []
        for k in ("description", "desc", "title", "doc", "comment", "label", "help"):
            if spec.get(k):
                parts.append(str(spec[k]))
        return " ".join(parts)
    if isinstance(spec, str):
        return spec
    return ""


def match_key(contract_key, spec):
    """键名匹配。冲突时按语义优先级裁决，而不是"先写谁算谁"。

    典型冲突：
      citation_issues        -> issues（不是引用列表）
      deduplicated_references -> reference_list（"去重后的参考文献"，是列表本身）
      duplicate_groups       -> dedupe（"重复组"，是去重结果）
    """
    nk = _norm(contract_key)
    hits = [(field, pat) for pat, field in SYNONYMS if re.search(pat, nk)]
    if hits:
        fields = [f for f, _ in hits]
        if "issues" in fields and len(fields) > 1:
            return "issues", 1.0
        if "reference_list" in fields and "dedupe" in fields:
            if re.search(r"reference|refs|list|bibliograph|文献表|参考文献", nk):
                return "reference_list", 1.0
            return "dedupe", 1.0
        return hits[0][0], 1.0
    desc = _norm(_spec_text(spec))
    best, best_score = None, 0
    if desc:
        for pat, field in SYNONYMS:
            if re.search(pat, desc):
                score = 0.6
                if score > best_score:
                    best, best_score = field, score
    return best, best_score


def _adapt_enum(value, spec, field):
    if not isinstance(spec, dict):
        return value, False
    enum = spec.get("enum") or (spec.get("type") == "enum" and spec.get("values"))
    if not enum or not isinstance(enum, list):
        return value, False
    if value in enum:
        return value, False
    if field == "status":
        aliases = {
            "ok": ("success", "complete"),
            "success": ("ok", "complete"),
            "partial": ("incomplete", "failed"),
            "failed": ("blocked",),
            "blocked": ("failed",),
        }
        return next((v for v in aliases.get(value, ()) if v in enum), None), True
    return None, True


def build_result(internal, contract, contract_path="", case_id=""):
    """internal: dict；contract: output_contract 原始对象。返回 (result, audit)。"""
    from ck_io import contract_keys

    keys, specs = contract_keys(contract)
    schema = contract.get("schema", contract) if isinstance(contract, dict) else {}
    strict = isinstance(schema, dict) and schema.get("additionalProperties") is False
    result = {}
    audit = {"contract_path": contract_path, "mapped": [], "unmapped": [], "missing_internal": []}

    for k in keys:
        spec = specs.get(k, {})
        field, score = match_key(k, spec)
        if field is None:
            result[k] = None
            audit["unmapped"].append({"key": k, "reason": "无同义字段", "spec": _spec_text(spec)[:120]})
            continue
        val = internal.get(field)
        if val is None:
            result[k] = None
            audit["missing_internal"].append({"key": k, "field": field})
            continue
        val, adapted = _adapt_enum(val, spec, field)
        result[k] = val
        if adapted and val is None:
            audit["unmapped"].append({"key": k, "reason": "no safe enum mapping",
                                       "source_value": internal.get(field)})
            continue
        audit["mapped"].append({"key": k, "field": field, "score": score,
                                **({"enum_adapted": True} if adapted else {})})

    # 契约要求的 case_id 无论如何都要有
    if case_id:
        result.setdefault("case_id", case_id)
        if "case_id" not in [m["key"] for m in audit["mapped"]]:
            audit["mapped"].append({"key": "case_id", "field": "case_id", "score": 1.0,
                                    "note": "强制注入"})

    # 五个"任何交付都该有"的键无条件落到顶层：即使没有 case.json（契约未知），
    # result.json 的结构也必须稳定，不能让 case_id/status/sources/uncertainty/limits 只存在于 _extra。
    injected = set()
    for k in (() if strict else STABLE_KEYS):
        if k not in result and internal.get(k) is not None:
            result[k] = internal[k]
            injected.add(k)
            audit["mapped"].append({"key": k, "field": k, "score": 1.0, "note": "结构稳定注入"})

    # 契约里没有、但评审需要看的字段放在 _extra，不污染契约键
    used = {m["field"] for m in audit["mapped"]} | injected
    extra = {k: v for k, v in internal.items() if k not in used and not k.startswith("_")}
    if extra and not strict:
        result["_extra"] = extra
    if not strict:
        result["_contract_map"] = audit
    return result, audit


def validate_light(result, contract):
    """不引入 jsonschema 的轻量自检：键齐全 + 类型与 spec 大体一致。"""
    from ck_io import contract_keys

    keys, specs = contract_keys(contract)
    problems = []
    for k in keys:
        if k not in result:
            problems.append(f"缺契约键 {k}")
            continue
        spec = specs.get(k, {})
        t = (spec.get("type") if isinstance(spec, dict) else None) or ""
        v = result[k]
        if v is None:
            # 未映射/无法生成时显式 null 是诚实行为，不算类型错误
            continue
        if t in ("array", "list") and not isinstance(v, list):
            problems.append(f"{k} 应为数组，实际 {type(v).__name__}")
        elif t in ("object", "dict") and not isinstance(v, dict):
            problems.append(f"{k} 应为对象，实际 {type(v).__name__}")
        elif t in ("string", "str") and not isinstance(v, str):
            problems.append(f"{k} 应为字符串，实际 {type(v).__name__}")
        elif t in ("integer", "int") and not isinstance(v, int):
            problems.append(f"{k} 应为整数，实际 {type(v).__name__}")
    return problems


def dumps(obj, **kw):
    kw.setdefault("ensure_ascii", False)
    kw.setdefault("indent", 2)
    return json.dumps(obj, **kw)
