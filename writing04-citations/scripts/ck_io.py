"""ck_io.py -- 输入发现与文本提取（纯标准库；PDF 依赖 pypdf，缺失时如实降级）。

为什么自己写 docx 提取：运行镜像不保证装 python-docx，但 docx 本质是 zip+xml，
标准库足够读出段落与表格文本，避免因缺库直接失败。
"""
import json
import os
import re
import zipfile
from html import unescape



TEXT_EXT = {".md", ".markdown", ".tex", ".ltx", ".txt", ".bib", ".ris", ".json", ".yaml", ".yml"}
MANU_HINT = ("manuscript", "paper", "draft", "article", "main", "document", "稿件", "正文", "论文")
BIB_HINT = ("ref", "bib", "literature", "bibliography", "文献")


def list_files(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            out.append(os.path.join(dirpath, fn))
    return sorted(out)


def extract_text(path):
    """返回 (text, meta)。meta 含 extractor 与 note。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(), {"extractor": "utf8-read", "note": ""}
    if ext == ".docx":
        return _docx_text(path)
    if ext == ".pdf":
        return _pdf_text(path)
    return "", {"extractor": "none", "note": f"不支持的扩展名 {ext}"}


def _docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.startswith("word/") and n.endswith(".xml")]
            target = "word/document.xml" if "word/document.xml" in names else (
                names[0] if names else None)
            if not target:
                return "", {"extractor": "docx", "note": "包内无 word/*.xml"}
            xml = z.read(target).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return "", {"extractor": "docx", "note": f"打开失败：{type(e).__name__}"}
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    paras = re.findall(r"<w:p\b.*?</w:p>|<w:p\b[^>]*/>", xml, flags=re.S)
    lines = []
    for p in paras:
        txt = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        txt = unescape(re.sub(r"<[^>]+>", "", txt))
        lines.append(txt)
    text = "\n".join(lines)
    return text, {"extractor": "docx-xml", "note": f"{len(paras)} 段"}


def _pdf_text(path):
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        return "", {"extractor": "pdf", "note": "pypdf 不可用，未能提取 PDF 文本"}
    try:
        r = PdfReader(path)
        pages = []
        for i, p in enumerate(r.pages):
            try:
                pages.append(p.extract_text() or "")
            except Exception:
                pages.append("")
        return "\n\n".join(pages), {"extractor": "pypdf", "note": f"{len(r.pages)} 页"}
    except Exception as e:  # noqa: BLE001
        return "", {"extractor": "pdf", "note": f"解析失败：{type(e).__name__}"}


# ---------------------------------------------------------------- case.json

def load_case(case_path):
    with open(case_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"_raw": raw, "_parse_error": True}


def find_output_contract(case):
    """在 case.json 里递归找 output_contract（键名或形状）。"""
    if not isinstance(case, dict):
        return None, None
    for k, v in case.items():
        if k.lower() == "output_contract":
            return v, k
    for k, v in case.items():
        if isinstance(v, dict):
            got, path = find_output_contract(v)
            if got is not None:
                return got, f"{k}.{path}"
    return None, None


def contract_keys(contract):
    """把 output_contract 统一成 {key: spec} 与顺序列表。"""
    if contract is None:
        return [], {}
    if isinstance(contract, dict):
        if "fields" in contract and isinstance(contract["fields"], (dict, list)):
            return contract_keys(contract["fields"])
        if "properties" in contract and isinstance(contract["properties"], dict):
            return list(contract["properties"].keys()), contract["properties"]
        return list(contract.keys()), contract
    if isinstance(contract, list):
        keys, specs = [], {}
        for it in contract:
            if isinstance(it, str):
                keys.append(it)
                specs[it] = {}
            elif isinstance(it, dict):
                name = it.get("name") or it.get("key") or it.get("field") or it.get("id")
                if name:
                    keys.append(name)
                    specs[name] = it
        return keys, specs
    return [], {}


def case_id_of(case):
    if not isinstance(case, dict):
        return ""
    for k in ("case_id", "caseId", "id", "task_id", "taskId"):
        v = case.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    meta = case.get("meta") or case.get("metadata")
    if isinstance(meta, dict):
        for k in ("case_id", "caseId", "id"):
            if meta.get(k):
                return str(meta[k])
    return ""


# ---------------------------------------------------------------- 输入配对

def guess_role(path, text):
    """判断文件是稿件还是文献库。"""
    ext = os.path.splitext(path)[1].lower()
    low = os.path.basename(path).lower()
    if ext == ".bib":
        return "bib"
    if ext == ".ris":
        return "ris"
    if any(h in low for h in BIB_HINT) and ext in (".md", ".txt", ".json"):
        return "reflist"
    if ext in (".tex", ".md", ".docx", ".txt", ".pdf"):
        if any(h in low for h in MANU_HINT):
            return "manuscript"
        if re.search(r"\\cite[a-z]*\{|\[\d{1,3}\]|参考文献", text or ""):
            return "manuscript"
    if ext == ".json" and isinstance(text, str) and text.strip().startswith("["):
        return "csljson"
    return "other"


def discover_inputs(input_dir):
    """返回 {manuscript: [...], bib: [...], others: [...]}"""
    roles = {"manuscript": [], "bib": [], "ris": [], "reflist": [], "csljson": [], "other": []}
    for p in list_files(input_dir):
        ext = os.path.splitext(p)[1].lower()
        if ext in (".json", ".md") and os.path.basename(p).lower() in ("case.json", "task.md"):
            continue
        if ext not in TEXT_EXT and ext not in (".docx", ".pdf"):
            continue
        text = ""
        if ext in (".tex", ".md", ".txt"):
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception:
                text = ""
        role = guess_role(p, text)
        roles.setdefault(role, []).append(p)
    return roles
