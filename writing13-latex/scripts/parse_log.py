#!/usr/bin/env python3
"""Parse a LaTeX .log file into classified, locatable diagnostics.

Design goal: report the *first* fatal error with a concrete file:line and root
cause, and keep cascades separate instead of dumping the whole log.

Usage:
    python3 parse_log.py <main.log> [--json-out out.json] [--max-warnings 40]
"""
import argparse
import json
import re
import sys
from pathlib import Path

FILE_LINE_ERR = re.compile(r"^(?P<file>[^:\n]+?):(?P<line>\d+):\s*(?P<msg>.+)$")
BANG_ERR = re.compile(r"^!\s*(?P<msg>.+)$")
OVERFULL = re.compile(r"^(?P<kind>Overfull|Underfull) \\[hv]box \((?P<amt>[\d.]+)pt too (?:wide|high)\)[^\n]*?(?:at lines? (?P<lines>\d+(?:--\d+)?)|in paragraph at lines (?P<plines>\d+(?:--\d+)?))?")
UNDEF_REF = re.compile(r"LaTeX Warning: Reference `(?P<name>[^']*)' on page (?P<page>\S+) undefined on input line (?P<line>\d+)")
UNDEF_CITE = re.compile(r"LaTeX Warning: Citation `(?P<name>[^']*)' on page (?P<page>\S+) undefined on input line (?P<line>\d+)")
MISSING_CHAR = re.compile(r"Missing character: There is no (?P<ch>.+?) in font (?P<font>.+?)!")
RERUN = re.compile(r"(Rerun to get|Label\(s\) may have changed|Please \(?re\)?run)")
NO_OUTPUT = re.compile(r"no output PDF file produced|Emergency stop|Fatal error occurred")
EMERGENCY = re.compile(r"Emergency stop|Fatal error occurred")
TEX_OPEN = re.compile(r"\((\.?/?[^()\s]+\.tex)\b")
L_MARKER = re.compile(r"^l\.(\d+)")

CATEGORIES = [
    (re.compile(r"Emergency stop"), "emergency_stop",
     "TeX 放弃编译：通常是上游未闭合参数、缺 \\end{document} 或连续错误触发",
     "不要从 Emergency stop 本身修；回到它之前的第一个真实错误，修完重编译"),
    (re.compile(r"Unicode character .* not set up for use with LaTeX|inputenc Error: Unicode char"), "cjk_encoding",
     "pdfLaTeX 无法直接处理该 Unicode 字符（汉字或中文标点）",
     "换 xelatex + ctex 重新编译；不要逐字替换或删字掩盖，那会改内容"),
    (re.compile(r"File `?([^'`]+\.(?:sty|cls|def|cfg))'? not found"), "missing_package",
     "宏包/文档类未安装或路径不在 TEXINPUTS 中",
     "确认宏包名与 TeX 发行版；缺失则安装对应包，或改用发行版自带等价宏包；不要靠删宏包绕过"),
    (re.compile(r"The font \"?([^\"]+)\"? cannot be found|Font \\?[^ ]+ not loadable"), "missing_font",
     "字体文件不存在或字体名拼写/字重不匹配",
     "用 font-discovery 列出实际可用字体名，改 fontspec 的 Font= 或加 FallbackFont；不要靠改 PDF 外观掩盖"),
    (re.compile(r"Undefined control sequence"), "undefined_control_sequence",
     "命令未定义：拼写错误、宏包未加载、或命令在导言区外使用",
     "看报错行上下文确认命令名与来源宏包；补 \\usepackage 或改拼写；不要全局重定义掩盖"),
    (re.compile(r"Missing \$ inserted|Missing number, treated as zero|Extra \}, or forgotten \$|You can't use `macro parameter"), "math_or_syntax",
     "数学模式或参数语法错误：$ 不配对、上下标位置非法、花括号错配",
     "按报错行定位并补齐 $ 或 {}；修完立刻重编译，避免一次改多处"),
    (re.compile(r"Runaway argument|File ended while scanning use of|Paragraph ended before"), "unbalanced_braces",
     "花括号/环境参数未闭合，吞掉了后续内容",
     "从报错所指命令往回找未闭合的 { 或缺失的 \\end；用编辑器括号匹配，不要靠注释大段内容试探"),
    (re.compile(r"LaTeX Error: Environment (\S+) undefined|\\begin\{(?P<a>[^}]+)\} on input line \d+ ended by \\end\{(?P<b>[^}]+)\}"), "environment_mismatch",
     "环境未定义或 begin/end 不配对",
     "确认环境名与宏包；核对每个 \\begin 的配对 \\end"),
    (re.compile(r"File `([^']+)' not found"), "missing_file",
     "被 \\input / \\includegraphics 引用的文件不存在",
     "核对相对路径、扩展名与大小写；图片优先用 PDF/PNG；路径不要写本机绝对路径"),
    (re.compile(r"Missing \\(begin\{document\}|end\{document\})|Two \\documentclass|Can be used only in preamble"), "structure_error",
     "文档结构错误：导言区/正文区命令放错位置",
     "把导言区命令移回 \\begin{document} 之前；确认只有一个 \\documentclass"),
    (re.compile(r"TeX capacity exceeded|Sorry, I ran out of|TeX memory"), "resource_limit",
     "超出 TeX 内存或递归深度（常见于递归宏或超大表格）",
     "拆表/拆文件，减少递归宏；不要盲目调大 main_memory"),
    (re.compile(r"Package .* Error"), "package_error", "宏包自身报错", "读该宏包错误文本里的具体键值；按宏包文档改选项"),
    (re.compile(r"LaTeX Error: Something's wrong--perhaps a missing \\item|Lonely \\item"), "list_error", "列表环境结构错误", "检查 \\item 是否在列表环境内，环境是否闭合"),
]


def classify(msg):
    for pattern, cat, cause, fix in CATEGORIES:
        if pattern.search(msg):
            return cat, cause, fix
    return "other_error", "未归类错误", "读原始日志上下文确认；必要时最小化复现"


def parse(log_text):
    lines = log_text.splitlines()
    fatal, warnings = [], []
    seen = set()
    # After TeX gives up, every further "!" is noise from the same abort.
    emergency_idx = None
    for i, l in enumerate(lines):
        if EMERGENCY.search(l.strip()):
            emergency_idx = i
            break
    folded_after_emergency = 0

    # Some errors (notably a missing .cls) are printed as a bare "! LaTeX Error"
    # with no file:line. Track the last opened .tex so those can still be located.
    file_at = []
    current = None
    for l in lines:
        m = TEX_OPEN.search(l)
        if m:
            current = m.group(1)
        file_at.append(current)

    def recover_location(idx):
        f = file_at[idx] if idx < len(file_at) else None
        ln = None
        for l2 in lines[idx:idx + 14]:
            mm = L_MARKER.match(l2.strip())
            if mm:
                ln = int(mm.group(1))
                break
        return f, ln

    for idx, line in enumerate(lines):
        if emergency_idx is not None and idx > emergency_idx and line.lstrip().startswith("!"):
            folded_after_emergency += 1
            continue
        m = FILE_LINE_ERR.match(line.strip())
        if m and "Warning" not in line:
            msg = m.group("msg").strip()
            # "==> Fatal error occurred, no output PDF..." is TeX's console echo of
            # the abort, already captured by no_output_pdf; counting it would add a
            # phantom error after the real root cause.
            if msg.startswith("==>"):
                continue
            key = (m.group("file"), m.group("line"), msg[:60])
            if key in seen:
                continue
            seen.add(key)
            ctx = [l.rstrip() for l in lines[idx + 1:idx + 5] if l.strip()][:3]
            detail = msg if not msg.endswith(":") or not ctx else "%s %s" % (msg, ctx[0].strip())
            # LaTeX wraps long messages onto following lines; classify on the
            # joined text, keep `message` readable.
            cat, cause, fix = classify(" ".join([msg] + ctx))
            fatal.append({
                "file": m.group("file"),
                "line": int(m.group("line")),
                "message": detail,
                "category": cat,
                "likely_cause": cause,
                "fix_hint": fix,
                "context": ctx,
                "location_source": "file_line_error",
            })
            continue
        m = BANG_ERR.match(line.strip())
        if m:
            msg = m.group("msg").strip()
            if msg.startswith("==>") or msg.startswith("Fatal error"):
                continue
            key = (None, None, msg[:60])
            if key in seen:
                continue
            seen.add(key)
            ctx = [l.rstrip() for l in lines[idx + 1:idx + 5] if l.strip()][:3]
            detail = msg if not msg.endswith(":") or not ctx else "%s %s" % (msg, ctx[0].strip())
            cat, cause, fix = classify(" ".join([msg] + ctx))
            f, ln = recover_location(idx)
            fatal.append({
                "file": f,
                "line": ln,
                "message": detail,
                "category": cat,
                "likely_cause": cause,
                "fix_hint": fix,
                "context": ctx,
                "location_source": "log_l_marker" if (f or ln) else "unknown",
            })

    overfull = []
    for line in lines:
        m = OVERFULL.match(line.strip())
        if m:
            overfull.append({
                "kind": m.group("kind"),
                "amount_pt": float(m.group("amt")),
                "lines": m.group("lines") or m.group("plines"),
            })

    for line in lines:
        m = UNDEF_REF.search(line)
        if m:
            warnings.append({"type": "undefined_reference", "name": m.group("name"),
                             "page": m.group("page"), "line": int(m.group("line"))})
        m = UNDEF_CITE.search(line)
        if m:
            warnings.append({"type": "undefined_citation", "name": m.group("name"),
                             "page": m.group("page"), "line": int(m.group("line"))})
        m = MISSING_CHAR.search(line)
        if m:
            warnings.append({"type": "missing_glyph", "char": m.group("ch"),
                             "font": m.group("font")})

    rerun_needed = any(RERUN.search(l) for l in lines)
    no_output = any(NO_OUTPUT.search(l) for l in lines)

    counts = {}
    for item in fatal:
        counts[item["category"]] = counts.get(item["category"], 0) + 1

    cascade_suspected = False
    cascade_reason = None
    if len(fatal) >= 5 and counts:
        top_cat, top_n = max(counts.items(), key=lambda kv: kv[1])
        if top_n / float(len(fatal)) >= 0.6:
            cascade_suspected = True
            cascade_reason = ("%d 条错误中 %d 条同属 %s，判定为单根因级联；只修首条"
                              % (len(fatal), top_n, top_cat))

    summary_bits = []
    if fatal:
        first = fatal[0]
        loc = "%s:%s" % (first["file"], first["line"]) if first["file"] else "日志无 file:line"
        summary_bits.append("首个致命错误 %s —— %s（%s）" % (loc, first["message"], first["category"]))
    else:
        summary_bits.append("未发现致命错误")
    if cascade_suspected:
        summary_bits.append(cascade_reason)
    if overfull:
        summary_bits.append("溢出框 %d 处" % len(overfull))
    undef_refs = [w for w in warnings if w["type"] == "undefined_reference"]
    undef_cites = [w for w in warnings if w["type"] == "undefined_citation"]
    if undef_refs:
        summary_bits.append("未解析交叉引用 %d 个" % len(undef_refs))
    if undef_cites:
        summary_bits.append("未解析文献引用 %d 个" % len(undef_cites))
    if rerun_needed:
        summary_bits.append("需要再编译一轮")
    if no_output:
        summary_bits.append("未产出 PDF")
    if folded_after_emergency:
        summary_bits.append("Emergency stop 之后折叠 %d 条级联错误（同一次中止的噪声，不单独计数）"
                            % folded_after_emergency)

    return {
        "fatal_count": len(fatal),
        "fatal": fatal,
        "warnings": warnings,
        "overfull": overfull,
        "rerun_needed": rerun_needed,
        "no_output_pdf": no_output,
        "category_counts": counts,
        "cascade_suspected": cascade_suspected,
        "cascade_reason": cascade_reason,
        "folded_after_emergency": folded_after_emergency,
        "summary": "；".join(summary_bits),
        "blocking": bool(fatal) or no_output,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--json-out")
    ap.add_argument("--max-warnings", type=int, default=40)
    args = ap.parse_args()

    p = Path(args.log)
    if not p.is_file():
        print(json.dumps({"error": "log not found: %s" % p}), file=sys.stderr)
        return 2

    text = p.read_bytes().decode("utf-8", "replace")
    data = parse(text)
    data["log"] = str(p)
    data["log_bytes"] = p.stat().st_size
    data["warnings"] = data["warnings"][: args.max_warnings]

    out = json.dumps(data, ensure_ascii=False, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(out, encoding="utf-8")
    print(json.dumps({"blocking": data["blocking"], "fatal_count": data["fatal_count"],
                      "summary": data["summary"],
                      "category_counts": data["category_counts"]}, ensure_ascii=False))
    return 1 if data["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())
