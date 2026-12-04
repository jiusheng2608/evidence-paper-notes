#!/usr/bin/env python3
"""Compile a LaTeX project and record a reproducible build record.

Never invents success: the exit code and the engine's own return code are
reported verbatim, and the full transcript is written next to the record.

Usage:
    python3 build.py --root <dir> --main main.tex [--engine auto|xelatex|pdflatex|lualatex]
                     [--mode auto|latexmk|manual] [--rounds 3] [--timeout 180]
                     [--outdir build] [--json-out build/build.json]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ENGINE_FLAG = {"xelatex": "-xelatex", "pdflatex": "-pdf", "lualatex": "-lualatex"}
RERUN_MARKERS = ("Rerun to get", "Label(s) may have changed", "Please rerun")


def which(name):
    return shutil.which(name)


def pick_engine(root, main):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from detect_project import scan  # type: ignore
        info = scan(Path(root).resolve())
        for cand in info.get("main_candidates", []):
            if Path(cand["file"]).name == Path(main).name:
                return cand["engine"], cand["reasons"]
        if info.get("engine_recommendation"):
            return info["engine_recommendation"], info.get("engine_reasons", [])
    except Exception as exc:  # detection is advisory, never fatal
        return "xelatex", ["detection failed: %s" % exc]
    return "xelatex", ["fallback default"]


def run(cmd, cwd, timeout):
    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        out = proc.stdout.decode("utf-8", "replace")
        rc = proc.returncode
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", "replace")
        rc = 124
        timed_out = True
    return {
        "command": " ".join(cmd),
        "returncode": rc,
        "timed_out": timed_out,
        "duration_s": round(time.time() - started, 2),
        "stdout_tail": "\n".join(out.splitlines()[-60:]),
        "stdout_full_len": len(out),
    }, out


def detect_bib_tool(root, main):
    try:
        from detect_project import scan  # type: ignore
        return scan(Path(root).resolve()).get("bib_tool", "none")
    except Exception:
        return "none"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--main", required=True)
    ap.add_argument("--engine", default="auto")
    ap.add_argument("--mode", default="auto", choices=["auto", "latexmk", "manual"])
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--outdir", default="build")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    main_tex = (root / args.main)
    if not main_tex.is_file():
        print(json.dumps({"error": "main file not found: %s" % main_tex}), file=sys.stderr)
        return 2

    engine = args.engine
    reasons = []
    if engine == "auto":
        engine, reasons = pick_engine(root, args.main)

    outdir = (root / args.outdir) if not Path(args.outdir).is_absolute() else Path(args.outdir)
    logdir = outdir / "logs"
    logdir.mkdir(parents=True, exist_ok=True)

    mode = args.mode
    requested_mode = mode
    if mode == "auto":
        mode = "latexmk" if which("latexmk") else "manual"

    def compile_manual():
        """Engine rounds with the bibliography tool inserted after round 1."""
        if not which(engine):
            return None, 127, ["%s not found on PATH" % engine]
        runs_local = []
        last_rc = 1
        bib_tool = detect_bib_tool(root, args.main)
        stem = Path(args.main).stem
        for i in range(max(1, args.rounds)):
            cmd = [engine, "-interaction=nonstopmode", "-file-line-error",
                   "-synctex=0", args.main]
            rec, _raw = run(cmd, root, args.timeout)
            runs_local.append(rec)
            last_rc = rec["returncode"]
            if last_rc != 0:
                break
            if i == 0 and bib_tool in ("bibtex", "biber") and which(bib_tool):
                bib_rec, _ = run([bib_tool, stem], root, args.timeout)
                runs_local.append(bib_rec)
        return runs_local, last_rc, []

    runs = []
    rc = 1
    fallback = None
    if mode == "latexmk":
        if not which("latexmk"):
            print(json.dumps({"error": "latexmk not found"}), file=sys.stderr)
            return 2
        cmd = [
            "latexmk",
            ENGINE_FLAG.get(engine, "-xelatex"),
            "-interaction=nonstopmode",
            "-file-line-error",
            "-synctex=0",
            "-f",
            args.main,
        ]
        rec, raw = run(cmd, root, args.timeout)
        runs.append(rec)
        rc = rec["returncode"]
        # latexmk drives perl, which cannot open aux files under a non-ASCII cwd
        # on some Windows installs. Fall back to explicit rounds instead of
        # reporting a project failure that is really a driver failure.
        path_failure = ("Cannot write file" in raw) or ("No such file or directory" in raw
                                                        and ".aux" in raw)
        if rc != 0 and path_failure and not main_tex.with_suffix(".pdf").is_file():
            manual_runs, manual_rc, _ = compile_manual()
            if manual_runs is not None:
                fallback = {
                    "from": "latexmk",
                    "to": "manual",
                    "reason": "latexmk could not create aux files in this working directory "
                              "(perl/cwd encoding); fell back to explicit engine rounds",
                }
                runs.extend(manual_runs)
                rc = manual_rc
    else:
        manual_runs, manual_rc, errs = compile_manual()
        if manual_runs is None:
            print(json.dumps({"error": errs[0]}), file=sys.stderr)
            return 2
        runs.extend(manual_runs)
        rc = manual_rc

    log_path = main_tex.with_suffix(".log")
    pdf_path = main_tex.with_suffix(".pdf")
    copied_log = None
    if log_path.is_file():
        copied_log = logdir / ("%s.log" % main_tex.stem)
        shutil.copy2(log_path, copied_log)

    effective_mode = "manual" if fallback else mode
    record = {
        "root": str(root),
        "main": args.main,
        "engine": engine,
        "engine_reasons": reasons,
        "mode": effective_mode,
        "requested_mode": requested_mode,
        "fallback": fallback,
        "rounds_requested": args.rounds,
        "runs": runs,
        "final_returncode": rc,
        "success": rc == 0 and pdf_path.is_file(),
        "pdf": str(pdf_path) if pdf_path.is_file() else None,
        "pdf_bytes": pdf_path.stat().st_size if pdf_path.is_file() else 0,
        "log": str(copied_log) if copied_log else None,
        "tools": {
            "latexmk": which("latexmk"),
            "engine": which(engine),
            "biber": which("biber"),
            "bibtex": which("bibtex"),
        },
    }

    out_json = Path(args.json_out) if args.json_out else (outdir / "build.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: record[k] for k in ("engine", "mode", "final_returncode", "success", "pdf", "pdf_bytes", "log")}, ensure_ascii=False))
    return 0 if record["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
