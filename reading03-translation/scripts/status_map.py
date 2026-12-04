#!/usr/bin/env python3
"""Map an internal run status onto the contract's status enum, fail-safe.

A contract may name its states anything: success / ok / completed, partial /
incomplete, failed / error. An earlier version picked ``enum[0]`` when the
internal value was not listed, which can turn "failed" into "success" — the
worst failure mode there is, because it overclaims.

Rules, in order:

1. exact match wins;
2. otherwise only a *same-meaning* alias is accepted (see ``CLASSES``);
3. a weaker claim may be downgraded but never upgraded: ``failed`` never
   becomes success or partial, ``partial`` never becomes success, and
   ``success`` may only fall back to a partial-class value when the enum
   declares no success word at all (some platform vocabularies are
   ``["stuck", "partial", "failed"]`` and leave the verdict to the server);
4. when no safe mapping exists the caller must abort without writing a result.

Standard library only.
"""

from __future__ import annotations

import re

# Aliases that mean the same thing. Keep these small and boring; a wrong alias
# is exactly the bug this module exists to prevent.
CLASSES: dict[str, tuple[str, ...]] = {
    "success": ("success", "succeeded", "ok", "okay", "completed", "complete",
                "done", "finished", "passed"),
    "partial": ("partial", "partially_complete", "incomplete", "unfinished",
                "needs_review", "in_progress", "draft", "wip"),
    "failed": ("failed", "failure", "fail", "error", "errored", "unable",
               "blocked", "stuck", "cannot_complete"),
}

# Which classes may be used when the exact class is absent from the enum.
# Downgrades only: a weaker claim is never an overclaim.
DOWNGRADE = {"partial": ("failed",), "success": ("partial",), "failed": ()}


class StatusMappingError(ValueError):
    """No mapping is possible without overclaiming."""


def _norm(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().lower())


def classify(value: str) -> str | None:
    """Return 'success' / 'partial' / 'failed' for a status string, or None."""
    key = _norm(value)
    for name, aliases in CLASSES.items():
        if key in aliases:
            return name
    return None


def map_status(internal: str, enum) -> tuple[str, str]:
    """Return (value_to_write, how) or raise StatusMappingError.

    ``how`` is a short machine-readable reason recorded in the validation
    report, so a reader can see whether the status was exact or translated.
    """
    if not isinstance(enum, list) or not enum:
        return internal, "no-enum"

    values = [v for v in enum if isinstance(v, str)]
    if not values:
        raise StatusMappingError("status enum declares no string values")

    if internal in values:
        return internal, "exact"

    normed: dict[str, str] = {}
    for v in values:
        normed.setdefault(_norm(v), v)
    key = _norm(internal)
    if key in normed:
        return normed[key], "normalised"

    for alias in CLASSES.get(internal, ()):
        if alias in normed:
            return normed[alias], f"alias:{alias}"

    for other in DOWNGRADE.get(internal, ()):
        for alias in CLASSES[other]:
            if alias in normed:
                return normed[alias], f"downgraded:{internal}->{other}"

    raise StatusMappingError(
        f"status {internal!r} cannot be mapped onto enum {values} without "
        f"overclaiming; add a matching value or fix the run")


def main() -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Map a status onto a contract enum")
    ap.add_argument("status", choices=["success", "partial", "failed"])
    ap.add_argument("--enum", required=True, help="JSON array, e.g. '[\"ok\",\"error\"]'")
    args = ap.parse_args()
    try:
        enum = json.loads(args.enum)
    except json.JSONDecodeError as exc:
        print(f"ERROR: --enum is not JSON: {exc}")
        return 2
    try:
        value, how = map_status(args.status, enum)
    except StatusMappingError as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"{args.status} -> {value} ({how})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
