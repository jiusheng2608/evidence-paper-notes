"""run_case.py -- one-command pipeline: ingest -> build -> validate.

    python scripts/run_case.py --case /input/case.json --task /input/task.md \
        --work /app/work --out /app/output

The semantic step (reading the paper, splitting claims, choosing quotes) is the
agent's job and lands in <work>/claims.json.  This script never fabricates that
file; if it is missing it writes an honest partial result and stops with code 7
so the caller knows exactly where human/agent work is still required.

Exit codes: 0 ok, 1 validation errors, 3 no material, 4 no text layer,
            5 invalid claims spec, 6 missing claims, 7 claims not authored.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from np_core import dump_json, load_json  # noqa: E402


def run(script, *args):
    cmd = [sys.executable, os.path.join(HERE, script)] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args(argv)

    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    pages = os.path.join(args.work, "pages.json")
    claims = os.path.join(args.work, "claims.json")
    previous_pages = load_json(pages, {}) if os.path.exists(pages) else None

    def write_stuck(stuck_at, summary, suggestion, kind):
        """Always leave a result.json behind, even when we stop early."""
        dump_json(os.path.join(args.out, "result.json"), {
            "case_id": (load_json(args.case, {}) or {}).get("case_id", "unknown"),
            "status": "stuck",
            "stuck_at": stuck_at,
            "summary": summary,
            "next_suggestion": suggestion,
            "claims": [],
            "evidence": [],
            "uncertainty": [{"kind": kind, "detail": summary}],
        })

    # Re-ingest on every run: a shared work directory can retain pages.json
    # from a different case or from before the source PDF was replaced.
    code, out, err = run("ingest.py", "--case", args.case, "--task", args.task,
                         "--out", args.work, "--allow-missing")
    print("[ingest] rc=%d %s" % (code, out.replace("\n", " ")[:400]))
    if code not in (0, 3, 4):
        print("[ingest] error: %s" % err[-400:])
        return code

    # cached pages must be re-checked: an earlier ingest may have produced an
    # image-only document, and asking for claims on empty text would be a lie
    cached = load_json(pages, {}) or {}
    docs = cached.get("documents") or []
    if docs and not any(d.get("text_layer") for d in docs):
        print("[ingest] cached pages.json has no text layer -> ocr_required (rc=4)")
        write_stuck("ocr_required",
                    "Cached page text is empty: the source has no text layer.",
                    "Run OCR on the pages, then delete %s and re-run." % pages,
                    "ocr_required")
        return 4
    if not docs:
        print("[ingest] cached pages.json lists no documents -> no_material (rc=3)")
        write_stuck("no_material", "Cached pages.json contains no documents.",
                    "Re-run ingest.py against the real case.json.", "no_material")
        return 3

    if previous_pages and os.path.exists(claims):
        old_sources = [(d.get("file"), d.get("sha256"))
                       for d in previous_pages.get("documents", [])]
        new_sources = [(d.get("file"), d.get("sha256")) for d in docs]
        if (previous_pages.get("case_id") != cached.get("case_id")
                or old_sources != new_sources
                or previous_pages.get("task_md") != cached.get("task_md")):
            write_stuck("claims_stale",
                        "The case, source material, or task changed after claims.json was authored.",
                        "Review the new pages.json and rewrite claims.json for this case.",
                        "claims_stale")
            return 7

    if not os.path.exists(claims):
        write_stuck("claims_not_authored",
                    "Materials were ingested but no claims file exists yet. The reading and "
                    "claim-splitting step must be done against the actual text; nothing is guessed here.",
                    "Read %s, follow references/claim-spec.md, write %s, then re-run "
                    "scripts/run_case.py." % (pages, claims),
                    "not_started")
        print("[build] skipped: %s missing" % claims)
        return 7

    code, out, err = run("build_nanopubs.py", "--case", args.case, "--pages", pages,
                         "--claims", claims, "--out", args.out)
    print("[build] rc=%d %s" % (code, out.replace("\n", " ")[:500]))
    if code != 0:
        if err:
            print("[build] stderr: " + err[-600:])
        return code

    code, out, err = run("validate.py", "--case", args.case, "--pages", pages,
                         "--claims", claims, "--out", args.out)
    print("[validate] rc=%d %s" % (code, out.replace("\n", " ")[:600]))
    if code == 1:
        print("[validate] fix the failing checks listed in %s, then re-run"
              % os.path.join(args.out, "validation_report.json"))
    elif code == 2:
        print("[validate] inputs unreadable or invalid JSON; see %s" % out[:300])
    if err:
        print("[validate] stderr: " + err[-400:])
    return code


if __name__ == "__main__":
    sys.exit(main())
