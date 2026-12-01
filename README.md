# Evidence Paper Notes

Evidence Paper Notes is a reusable Agent Skill for converting research-paper PDFs into structured notes whose important claims, values, methods, and limitations link back to verifiable source locations.

This repository is the public submission for the Bohrium University Challenge task **阅读10｜文献总结与结构化笔记**.

## What it improves

- follows the paper's actual section and argument structure;
- separates explicit statements, derivations, inferences, missing information, and uncertainty;
- records page, section, paragraph, equation, figure, or table anchors;
- verifies numeric context such as units, denominators, baselines, and comparison direction;
- adapts to the platform-provided `output_contract` without replacing it with a fixed local schema;
- handles partial extraction and unresolved source conflicts honestly.
- compares PDF extraction modes before reading multi-column papers and works page by page;
- verifies quoted evidence against extracted page text, including CJK line wrapping;
- uses staged time checkpoints so a valid partial result is saved before the runtime limit.

## Entry point

Start with [`SKILL.md`](SKILL.md). Detailed evidence rules and output-contract guidance are in [`references/`](references/). Deterministic helpers for result initialization, validation, and package checks are in [`scripts/`](scripts/).

## Submission boundaries

The repository contains only the Skill and its necessary text resources. It does not contain official test cases, prepared answers, private API credentials, paper PDFs, local evaluation outputs, or fabricated benchmark scores.

## Local validation

```bash
python scripts/check_skill_package.py .
python scripts/check_quotes.py /app/output/result.json --pages /app/work/pages
python scripts/validate_result.py /app/output/result.json \
  --case /input/case.json \
  --output-dir /app/output
```

Validation checks structure and contract compatibility; it does not replace human verification that a source anchor truly entails a scientific claim.

## Version history

- **v2 candidate:** adds task-specific completion checklists, extraction-mode probing, CJK-aware verbatim quote checks, time-budget checkpoints, and clearer handling of unread versus genuinely unreported material.
- **v1:** the original competition submission, preserved in Git history at commit `f8f88b7`.
