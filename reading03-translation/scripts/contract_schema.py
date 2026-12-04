#!/usr/bin/env python3
"""Minimal JSON Schema subset for the official output_contract.

Supported: type (string or nullable list), properties, required, enum, const,
items, additionalProperties (bool or schema), $ref/$defs, and the value
constraints maxLength / minLength / pattern / minimum / maximum /
exclusiveMinimum / exclusiveMaximum, plus oneOf / anyOf / allOf.

Inert metadata: title, description, default, examples, $schema, $id, $comment.

Anything else is reported as *unsupported* with its path. Unsupported is never
treated as a pass: a field is only injected when every declared rule could be
checked. Callers must surface the reason, not swallow it.

Standard library only. This is deliberately not a full JSON Schema
implementation; it covers what a task contract realistically uses.
"""

from __future__ import annotations

import copy
import re

SUPPORTED_KEYWORDS = {
    "type", "properties", "required", "enum", "const", "items", "additionalProperties",
    "$ref", "definitions", "$defs",
    "maxLength", "minLength", "pattern", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum",
    "oneOf", "anyOf", "allOf",
}
INERT_KEYWORDS = {"title", "description", "default", "examples", "$schema", "$id", "$comment"}
KNOWN_KEYWORDS = SUPPORTED_KEYWORDS | INERT_KEYWORDS

JSON_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


class Contract:
    """Parsed output_contract."""

    def __init__(self, root: dict | None = None, recognized: bool = False,
                 mode: str = "unknown", note: str = "") -> None:
        self.root = root
        self.recognized = recognized
        self.mode = mode
        self.note = note

    @property
    def properties(self) -> dict:
        if not isinstance(self.root, dict):
            return {}
        props = self.root.get("properties")
        return props if isinstance(props, dict) else {}

    @property
    def required(self) -> list[str]:
        if not isinstance(self.root, dict):
            return []
        req = self.root.get("required")
        return [x for x in req if isinstance(x, str)] if isinstance(req, list) else []

    @property
    def strict(self) -> bool:
        """True when undeclared top-level fields are forbidden."""
        return isinstance(self.root, dict) and self.root.get("additionalProperties") is False

    @property
    def additional(self) -> tuple[str, dict | None]:
        """Policy for undeclared top-level fields.

        ("forbid", None)  additionalProperties: false
        ("schema", spec)  additionalProperties: {...} - only matching values may be added
        ("allow",  None)  additionalProperties: true or absent
        """
        if not isinstance(self.root, dict):
            return ("allow", None)
        policy = self.root.get("additionalProperties", True)
        if policy is False:
            return ("forbid", None)
        if isinstance(policy, dict):
            return ("schema", policy)
        return ("allow", None)

    def field_names(self) -> list[str]:
        names = list(self.properties)
        for name in self.required:
            if name not in names:
                names.append(name)
        return names


def _as_schema(obj) -> dict | None:
    if not isinstance(obj, dict):
        return None
    for key in ("schema", "output_schema", "json_schema", "result_schema"):
        inner = obj.get(key)
        if isinstance(inner, dict):
            return inner
    if isinstance(obj.get("properties"), dict):
        return obj
    if isinstance(obj.get("required"), list):
        return obj
    if obj.get("type") == "object":
        return obj
    return None


def _from_field_list(fields: list, wrapper: dict) -> dict:
    props: dict = {}
    required: list[str] = []
    for item in fields:
        if isinstance(item, str):
            props[item] = {}
            required.append(item)
            continue
        if not isinstance(item, dict):
            continue
        name = None
        for key in ("name", "field", "key", "id"):
            if isinstance(item.get(key), str):
                name = item[key]
                break
        if not name:
            continue
        spec = {
            key: value for key, value in item.items()
            if key in SUPPORTED_KEYWORDS and key not in ("required",)
        }
        props[name] = spec
        if item.get("required") is True:
            required.append(name)

    root: dict = {"type": "object", "properties": props}
    if required:
        root["required"] = required
    if "additionalProperties" in wrapper:
        root["additionalProperties"] = wrapper["additionalProperties"]
    return root


def parse_contract(contract) -> Contract:
    """Parse an output_contract into a schema root, or report it as unrecognised."""
    if not isinstance(contract, dict):
        return Contract(None, False, "unknown", "output_contract is missing or not an object")

    for key in ("fields", "output_fields", "required_fields"):
        block = contract.get(key)
        if isinstance(block, list) and block and all(isinstance(x, (str, dict)) for x in block):
            return Contract(_from_field_list(block, contract), True, "declarative", f"{key} list")

    schema = _as_schema(contract)
    if schema is not None:
        return Contract(schema, True, "schema", "JSON Schema")

    return Contract(None, False, "unknown",
                    "output_contract is neither a recognised JSON Schema object nor a field list")


def placeholder(spec) -> object:
    """Neutral starting value for a declared field, based on its declared type."""
    if not isinstance(spec, dict):
        return None
    if "const" in spec:
        return copy.deepcopy(spec["const"])
    if isinstance(spec.get("enum"), list):
        return None  # must be chosen deliberately, never invented

    declared = spec.get("type")
    types = declared if isinstance(declared, list) else ([declared] if declared else [])
    if types:
        concrete = [t for t in types if t != "null"]
        if not concrete:
            return None
        declared = concrete[0]
    else:
        declared = None

    props = spec.get("properties")
    if isinstance(props, dict) and (declared in (None, "object")):
        return {name: placeholder(sub) for name, sub in props.items()}
    if declared == "object":
        return {}
    if declared == "array":
        return []
    if declared == "string":
        return ""
    return None


def accepts(spec, value) -> bool:
    """True only when every declared rule could be checked and passed."""
    ok, _reasons = check(spec, value)
    return ok


def check(spec, value) -> tuple[bool, list[str]]:
    """Return (accepted, reasons). Reasons are never empty when accepted is False."""
    if spec is None:
        return True, []
    errors, unsupported = validate_document(value, spec)
    reasons = list(errors) + [f"unsupported keyword at {u}" for u in unsupported]
    return (not errors and not unsupported), reasons


def json_type(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _matches_type(value, name: str) -> bool | None:
    """True/False for known types, None when the type name is unknown."""
    if name == "null":
        return value is None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "string":
        return isinstance(value, str)
    if name == "array":
        return isinstance(value, list)
    if name == "object":
        return isinstance(value, dict)
    return None


def _resolve_ref(ref: str, root) -> dict | None:
    """Resolve a local JSON pointer like #/definitions/claim. External refs are unsupported."""
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node if isinstance(node, dict) else None


def scan_unsupported(spec, path: str = "$", out: list[str] | None = None,
                     depth: int = 0) -> list[str]:
    """List every keyword in the schema that this validator cannot enforce.

    Static: it answers "what in this contract will not be checked" before any
    value is built, so the answer can go into the report.
    """
    out = [] if out is None else out
    if not isinstance(spec, dict) or depth > 32:
        return out
    for key in spec:
        if key not in KNOWN_KEYWORDS:
            out.append(f"{path}: '{key}'")
    props = spec.get("properties")
    if isinstance(props, dict):
        for name, sub in props.items():
            scan_unsupported(sub, f"{path}.{name}", out, depth + 1)
    for key in ("items", "additionalProperties", "not", "if", "then", "else"):
        sub = spec.get(key)
        if isinstance(sub, dict):
            scan_unsupported(sub, f"{path}.{key}", out, depth + 1)
    for key in ("allOf", "anyOf", "oneOf"):
        block = spec.get(key)
        if isinstance(block, list):
            for index, sub in enumerate(block):
                scan_unsupported(sub, f"{path}.{key}[{index}]", out, depth + 1)
    return out


def validate_document(value, spec, path: str = "$", exempt: frozenset[str] = frozenset()):
    """Validate value against the supported schema subset.

    Returns (errors, unsupported) where unsupported lists keywords that were
    seen but not enforced. A non-empty unsupported list means the document was
    only partially validated, and the caller must say so.
    """
    errors: list[str] = []
    unsupported: list[str] = []
    _validate(value, spec, path, errors, unsupported, exempt, root=spec, depth=0)
    return errors, unsupported


def _validate(value, spec, path: str, errors: list[str], unsupported: list[str],
              exempt: frozenset[str], root=None, depth: int = 0) -> None:
    if not isinstance(spec, dict):
        return
    if depth > 32:
        unsupported.append(f"{path}: $ref nesting too deep")
        return

    ref = spec.get("$ref")
    if isinstance(ref, str):
        target = _resolve_ref(ref, root)
        if target is None:
            unsupported.append(f"{path}: external or unresolvable $ref '{ref}'")
            return
        _validate(value, target, path, errors, unsupported, exempt, root=root, depth=depth + 1)
        return

    for key in spec:
        if key not in KNOWN_KEYWORDS:
            unsupported.append(f"{path}: '{key}'")

    if "const" in spec and value != spec["const"]:
        errors.append(f"{path}: expected const {spec['const']!r}, got {value!r}")
        return

    enum = spec.get("enum")
    if isinstance(enum, list) and value not in enum:
        errors.append(f"{path}: {value!r} is not one of {enum}")
        return

    declared = spec.get("type")
    if declared is not None:
        types = declared if isinstance(declared, list) else [declared]
        unknown = [t for t in types if t not in JSON_TYPES]
        for name in unknown:
            unsupported.append(f"{path}: type '{name}'")
        known = [t for t in types if t in JSON_TYPES]
        if known and not any(_matches_type(value, t) for t in known):
            errors.append(
                f"{path}: expected type {'|'.join(known)}, got {json_type(value)}"
            )
            return

    _check_combinators(value, spec, path, errors, unsupported, root, depth)
    _check_scalars(value, spec, path, errors, unsupported)

    if isinstance(value, dict):
        props = spec.get("properties")
        props = props if isinstance(props, dict) else {}

        required = spec.get("required")
        if isinstance(required, list):
            for name in required:
                if isinstance(name, str) and name not in value:
                    errors.append(f"{path}.{name}: required property is missing")

        for name, sub in props.items():
            if name in value:
                _validate(value[name], sub, f"{path}.{name}", errors, unsupported,
                          frozenset(), root=root, depth=depth + 1)

        extra = [k for k in value if k not in props and k not in exempt]
        additional = spec.get("additionalProperties")
        if additional is False and extra:
            errors.append(f"{path}: additional properties not allowed: {sorted(extra)}")
        elif isinstance(additional, dict):
            for name in extra:
                _validate(value[name], additional, f"{path}.{name}", errors, unsupported,
                          frozenset(), root=root, depth=depth + 1)

    elif isinstance(value, list):
        items = spec.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _validate(item, items, f"{path}[{index}]", errors, unsupported,
                          frozenset(), root=root, depth=depth + 1)
        elif isinstance(items, list):
            unsupported.append(f"{path}: 'items' tuple form")


def _check_scalars(value, spec, path, errors, unsupported) -> None:
    """Length, pattern and numeric bounds. Wrong-typed values are left to 'type'."""
    if isinstance(value, str):
        for key, bad in (("maxLength", lambda n: len(value) > n),
                         ("minLength", lambda n: len(value) < n)):
            if key not in spec:
                continue
            limit = spec.get(key)
            if isinstance(limit, bool) or not isinstance(limit, int):
                unsupported.append(f"{path}: {key} is not an integer")
                continue
            if bad(limit):
                errors.append(f"{path}: length {len(value)} violates {key}={limit}")
        pattern = spec.get("pattern")
        if pattern is not None:
            if not isinstance(pattern, str):
                unsupported.append(f"{path}: pattern is not a string")
            else:
                try:
                    if re.search(pattern, value) is None:
                        errors.append(f"{path}: does not match pattern {pattern!r}")
                except re.error:
                    unsupported.append(f"{path}: pattern {pattern!r} is not a valid regex")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for key, bad in (("minimum", lambda n: value < n),
                         ("maximum", lambda n: value > n),
                         ("exclusiveMinimum", lambda n: value <= n),
                         ("exclusiveMaximum", lambda n: value >= n)):
            if key not in spec:
                continue
            bound = spec.get(key)
            if isinstance(bound, bool) or not isinstance(bound, (int, float)):
                unsupported.append(f"{path}: {key} is not a number")
                continue
            if bad(bound):
                errors.append(f"{path}: value {value} violates {key}={bound}")


def _check_combinators(value, spec, path, errors, unsupported, root, depth) -> None:
    """oneOf / anyOf / allOf, checked structurally."""
    for key, need in (("allOf", "all"), ("anyOf", "any"), ("oneOf", "one")):
        block = spec.get(key)
        if block is None:
            continue
        if not isinstance(block, list) or not block:
            unsupported.append(f"{path}: {key} must be a non-empty array")
            continue
        passed = 0
        for index, sub in enumerate(block):
            errs, unsup = [], []
            _validate(value, sub, path, errs, unsup, frozenset(), root=root, depth=depth + 1)
            if unsup:
                unsupported.extend(f"{path}: {key}[{index}] {u}" for u in unsup)
                continue
            if not errs:
                passed += 1
        if need == "all" and passed != len(block):
            errors.append(f"{path}: allOf failed ({len(block) - passed} branch(es) did not match)")
        elif need == "any" and passed == 0:
            errors.append(f"{path}: anyOf matched no branch")
        elif need == "one" and passed != 1:
            errors.append(f"{path}: oneOf matched {passed} branch(es), expected exactly 1")


if __name__ == "__main__":
    print(__doc__.strip().splitlines()[0])
    print("Library module: import it, or use the CLI in SKILL.md (finalize_result.py).")
