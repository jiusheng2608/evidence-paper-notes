"""np_core.py -- dependency-free core for Nanopublication building.

Standard library only (Python 3.9+). Provides:
  * namespace constants
  * canonical JSON / hashing / deterministic artifact codes (trusty-style URIs)
  * an N-Triples term model and TriG / JSON-LD serializers
  * an N-Triples line re-parser (used to prove the export re-parses)
  * a small JSON-Schema subset validator (for case.json output_contract)

No third-party imports on purpose: the evaluation image is pinned and may not
ship rdflib.  Everything here degrades to plain text files.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import unicodedata

# ---------------------------------------------------------------- namespaces

NS = {
    "np": "http://www.nanopub.org/nschema#",
    "npx": "https://w3id.org/nanopub-skill/ns#",
    "prov": "http://www.w3.org/ns/prov#",
    "dcterms": "http://purl.org/dc/terms/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "oa": "http://www.w3.org/ns/oa#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "foaf": "http://xmlns.com/foaf/0.1/",
}

XSD = NS["xsd"]
RDF = NS["rdf"]

NP_URI_BASE = "https://w3id.org/np/"
AGENT_URI = "https://w3id.org/nanopub-skill/agent/extractor"
SKILL_VERSION = "0.1.0"
SCHEMA_VERSION = "claim-spec/0.1"

# ------------------------------------------------------------ text canonical


def normalize_space(text: str) -> str:
    """Collapse all whitespace runs to single spaces and strip.

    Used for evidence matching so that PDF line-wrapping does not break the
    verbatim check, while character content is otherwise preserved.
    """
    if text is None:
        return ""
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", text).strip()


def canonical_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_hex(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def artifact_code(payload) -> str:
    """Deterministic trusty-style artifact code: 'RA' + 43 base64url chars.

    Double SHA-256 (length-extension hardening), base64url, no padding,
    truncated to the 43 characters that a 32-byte digest encodes to.

    Scope of the claim: this code is *stable for identical semantic content*
    and is verifiable by recomputation (see validate.py check URI_DETERMINISM).
    It is trusty-URI *inspired*; we do not claim official trustyuri validity,
    because the official spec hashes the whole normalized document including
    volatile publication-info fields.
    """
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    digest = hashlib.sha256(hashlib.sha256(payload).digest()).digest()
    return "RA" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:43]


def nanopub_uri(payload) -> str:
    return NP_URI_BASE + artifact_code(payload)


# ---------------------------------------------------------------- RDF terms


class IRI(str):
    """Absolute IRI term."""

    def nt(self) -> str:
        return "<%s>" % self


class BNode(str):
    def nt(self) -> str:
        return "_:" + self


class Lit:
    """Literal term with optional datatype IRI or language tag."""

    __slots__ = ("value", "datatype", "lang")

    def __init__(self, value, datatype=None, lang=None):
        self.value = value
        self.datatype = datatype
        self.lang = lang

    def __str__(self):
        # never let default object repr (memory address) reach an output file
        return self.nt()

    def __repr__(self):
        return "Lit(%r)" % (self.value,)

    def nt(self) -> str:
        esc = (
            str(self.value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        out = '"%s"' % esc
        if self.lang:
            return out + "@" + self.lang
        if self.datatype:
            return out + "^^<%s>" % self.datatype
        return out


def T(s, p, o):
    return (s, p, o)


def as_term(value, datatype=None):
    """Coerce a python value into an RDF term."""
    if isinstance(value, (IRI, BNode, Lit)):
        return value
    if isinstance(value, bool):
        return Lit("true" if value else "false", XSD + "boolean")
    if isinstance(value, int):
        return Lit(str(value), XSD + "integer")
    if isinstance(value, float):
        return Lit(repr(value), XSD + "double")
    if datatype:
        return Lit(value, datatype)
    return Lit(str(value))


def ntriple_line(t) -> str:
    return "%s %s %s ." % (t[0].nt(), t[1].nt(), t[2].nt())


# ------------------------------------------------------------- serialization


def _sort_key(t):
    return (t[0].nt(), t[1].nt(), t[2].nt())


def write_trig(graphs, path, prefixes=None) -> None:
    """graphs: list of (graph_iri, [triples]) -> TriG file.

    Graph blocks are emitted in the given order; triples inside a block are
    sorted so the file is byte-stable across runs.  Inner lines are pure
    N-Triples, which is what makes the file re-parsable without a Turtle
    parser (see parse_nt_block).
    """
    prefixes = prefixes or {k: NS[k] for k in ("np", "npx", "prov", "dcterms", "rdf", "xsd", "oa")}
    lines = []
    for k, v in prefixes.items():
        lines.append("@prefix %s: <%s> ." % (k, v))
    lines.append("")
    for g, triples in graphs:
        lines.append("GRAPH <%s> {" % g)
        for t in sorted(triples, key=_sort_key):
            lines.append("  " + ntriple_line(t))
        lines.append("}")
        lines.append("")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


_NT_LINE = re.compile(
    r'^(<[^>]*>|_:[A-Za-z0-9_.-]+)\s+(<[^>]*>)\s+'
    r'(<[^>]*>|_:[A-Za-z0-9_.-]+|"(?:[^"\\]|\\.)*"(?:@[A-Za-z-]+|\^\^<[^>]*>)?)\s*\.\s*$'
)


def parse_nt_block(text: str):
    """Re-parse a TriG file written by write_trig into {graph: [nt line...]}.

    Raises ValueError on a malformed line, which is exactly the signal we want
    for the 'export must re-parse' check.
    """
    out = {}
    current = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("@prefix") or line.startswith("#"):
            continue
        if line.startswith("GRAPH"):
            m = re.match(r"^GRAPH\s+<([^>]*)>\s*\{$", line)
            if not m:
                raise ValueError("line %d: bad GRAPH header: %s" % (lineno, line))
            current = m.group(1)
            out.setdefault(current, [])
            continue
        if line == "}":
            current = None
            continue
        if current is None:
            raise ValueError("line %d: triple outside a graph block" % lineno)
        if not _NT_LINE.match(line):
            raise ValueError("line %d: not a valid N-Triples statement: %s" % (lineno, line))
        out[current].append(line)
    return out


def write_jsonld(nanopubs, path) -> None:
    """JSON-LD 1.1 document with one named graph per nanopub sub-graph."""
    doc = {
        "@context": {
            "np": NS["np"],
            "npx": NS["npx"],
            "prov": NS["prov"],
            "dcterms": NS["dcterms"],
            "rdf": NS["rdf"],
            "xsd": NS["xsd"],
            "oa": NS["oa"],
        },
        "@graph": [],
    }
    for n in nanopubs:
        for g in n["graphs"]:
            nodes = {}
            for t in g["triples"]:
                key = t[0].nt()
                node = nodes.setdefault(key, {"@id": str(t[0])})
                pred = str(t[1])
                val = _jsonld_value(t[2])
                node.setdefault(pred, [])
                if val not in node[pred]:
                    node[pred].append(val)
            doc["@graph"].append({"@id": g["iri"], "@graph": list(nodes.values())})
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
        fh.write("\n")


def _jsonld_value(term):
    if isinstance(term, Lit):
        v = {"@value": term.value}
        if term.lang:
            v["@language"] = term.lang
        elif term.datatype:
            v["@type"] = str(term.datatype)
        return v
    return {"@id": str(term)}


# ------------------------------------------------------- JSON schema subset


def _type_ok(value, want):
    if want == "object":
        return isinstance(value, dict)
    if want == "array":
        return isinstance(value, list)
    if want == "string":
        return isinstance(value, str)
    if want == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if want == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if want == "boolean":
        return isinstance(value, bool)
    if want == "null":
        return value is None
    return True


def validate_schema(instance, schema, path="$", errors=None):
    """Validate against a pragmatic JSON-Schema subset.

    Supported: type, required, properties, additionalProperties (bool),
    items, enum, const, pattern, minLength, minimum, maximum, minItems,
    maxItems, uniqueItems, anyOf, oneOf, allOf.
    """
    if errors is None:
        errors = []
    if not isinstance(schema, dict):
        return errors

    for key in ("allOf",):
        for sub in schema.get(key, []) or []:
            validate_schema(instance, sub, path, errors)
    if "anyOf" in schema:
        ok = any(not validate_schema(instance, s, path, []) for s in schema["anyOf"])
        if not ok:
            errors.append("%s: does not match any of anyOf" % path)
    if "oneOf" in schema:
        n = sum(1 for s in schema["oneOf"] if not validate_schema(instance, s, path, []))
        if n != 1:
            errors.append("%s: matched %d of oneOf (expected 1)" % (path, n))

    want = schema.get("type")
    if want:
        wants = want if isinstance(want, list) else [want]
        if not any(_type_ok(instance, w) for w in wants):
            errors.append("%s: expected type %s, got %s" % (path, want, type(instance).__name__))
            return errors

    if "const" in schema and instance != schema["const"]:
        errors.append("%s: expected const %r" % (path, schema["const"]))
    if "enum" in schema and instance not in schema["enum"]:
        errors.append("%s: %r not in enum %r" % (path, instance, schema["enum"]))

    if isinstance(instance, str):
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append("%s: %r does not match pattern %s" % (path, instance, schema["pattern"]))
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append("%s: shorter than minLength %d" % (path, schema["minLength"]))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append("%s: longer than maxLength %d" % (path, schema["maxLength"]))

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("%s: below minimum %s" % (path, schema["minimum"]))
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("%s: above maximum %s" % (path, schema["maximum"]))

    if isinstance(instance, dict):
        for req in schema.get("required", []) or []:
            if req not in instance:
                errors.append("%s: missing required property %r" % (path, req))
        props = schema.get("properties", {}) or {}
        for k, sub in props.items():
            if k in instance:
                validate_schema(instance[k], sub, "%s.%s" % (path, k), errors)
        if schema.get("additionalProperties") is False:
            for k in instance:
                if k not in props:
                    errors.append("%s: additional property %r not allowed" % (path, k))

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("%s: fewer than minItems %d" % (path, schema["minItems"]))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append("%s: more than maxItems %d" % (path, schema["maxItems"]))
        if schema.get("uniqueItems"):
            seen = set()
            for item in instance:
                k = canonical_json(item)
                if k in seen:
                    errors.append("%s: duplicate item %s" % (path, k[:60]))
                seen.add(k)
        if "items" in schema:
            for i, item in enumerate(instance):
                validate_schema(item, schema["items"], "%s[%d]" % (path, i), errors)

    return errors


# ------------------------------------------------------------------- io


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def dump_json(path, obj) -> None:
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=False)
        fh.write("\n")
