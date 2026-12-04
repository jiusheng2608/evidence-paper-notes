"""validate.py -- independent verification of the built output.

Design rule (round 03): this file must NOT import build_nanopubs.  Every check
either re-reads an original input (case.json / claims.json / pages.json) or
re-parses a produced artifact (nanopubs.trig / nanopubs.jsonld).  result.json is
treated as the *claim under test*, never as evidence.

The assertion-graph construction and the evidence signature are re-implemented
here on purpose.  Duplication is the point: if the two implementations ever
disagree, one of them is wrong and the check fails loudly.  np_core is shared
only for primitives (term model, N-Triples parsing, canonical JSON, hashing).

Usage:
    python scripts/validate.py --case /input/case.json --pages /app/work/pages.json \
        --claims /app/work/claims.json --out /app/output

Exit codes: 0 no errors, 1 errors found, 2 missing/invalid input.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from np_core import (  # noqa: E402
    IRI, Lit, NS, T, XSD, canonical_json, dump_json, load_json, nanopub_uri,
    normalize_space, ntriple_line, parse_nt_block, sha256_hex,
)

# ---------------------------------------------------------------- constants
# Deliberately duplicated from the builder.  Do not "deduplicate" this file by
# importing build_nanopubs: that would turn the audit into a self-check.

NPX = NS["npx"]
NP = NS["np"]
PROV = NS["prov"]
DCT = NS["dcterms"]
RDFNS = NS["rdf"]
OA = NS["oa"]
ENTITY_BASE = "https://w3id.org/nanopub-skill/entity/"
PLACEHOLDER = "https://w3id.org/np/PLACEHOLDER"
URI_RE = re.compile(r"^https://w3id\.org/np/RA[A-Za-z0-9_-]{43}$")
REQUIRED_CLAIM_FIELDS = ("claim_id", "text", "assertion", "evidence", "nanopub_uri")

MODALITIES = {
    "demonstrates": "Demonstrates", "shows": "Demonstrates", "establishes": "Demonstrates",
    "suggests": "Suggests", "indicates": "Suggests", "implies": "Suggests",
    "may": "May", "might": "May", "could": "May", "possibly": "May",
    "uncertain": "Uncertain", "unclear": "Uncertain",
    "not_reported": "NotReported", "unknown": "NotReported",
}
SUPPORT_TYPES = {"direct": "Direct", "indirect": "Indirect", "inferential": "Inferential"}

_LIT_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"(?:\^\^<([^>]*)>|@([A-Za-z-]+))?$')
_TRIPLE_RE = re.compile(r"^(<[^>]*>|_:[^\s]+)\s+(<[^>]*>)\s+(.+?)\s*\.$")


# ------------------------------------------------------------------ helpers


def _norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _unescape(raw):
    out, i = [], 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            nxt = raw[i + 1]
            out.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _literal(raw):
    m = _LIT_RE.match((raw or "").strip())
    return (_unescape(m.group(1)), m.group(2)) if m else (None, None)


def _split(line):
    m = _TRIPLE_RE.match(line.strip())
    return (m.group(1), m.group(2), m.group(3).strip()) if m else (None, None, None)


def _object_of(lines, subj_nt, pred_nt):
    for line in lines:
        s, p, o = _split(line)
        if s == subj_nt and p == pred_nt:
            return o
    return None


def _strict_int(lines, subj_nt, pred_nt, name):
    """Read an integer literal without tolerating a wrong/missing datatype.

    Returns (value, error).  Absent predicate -> (None, None), because a claim
    without a page legitimately has no npx:page triple.
    """
    raw = _object_of(lines, subj_nt, pred_nt)
    if raw is None:
        return None, None
    lex, dt = _literal(raw)
    if dt != XSD + "integer":
        return None, "%s datatype=%s (expected xsd:integer)" % (name, dt or "none")
    if not re.match(r"^-?\d+$", lex or "") or str(int(lex)) != lex:
        return None, "%s lexical=%r is not a canonical integer" % (name, lex)
    return int(lex), None


def _vocab_table(script_dir):
    doc = load_json(os.path.join(script_dir, "relation_vocab.json"), {}) or {}
    table = {}
    for rel in doc.get("relations", []):
        for key in [rel["id"], rel["label"].lower()] + [a.lower() for a in rel.get("aliases", [])]:
            table[key] = rel
    return table, {r["iri"]: r for r in doc.get("relations", [])}


def _resolve_predicate(pred, vocab):
    raw_id = (pred.get("id") or "").strip()
    label = (pred.get("label") or "").strip()
    if raw_id.startswith("http"):
        return IRI(raw_id), "external", label
    key = (raw_id or label).lower()
    if key in vocab:
        rel = vocab[key]
        return IRI(rel["iri"]), "controlled", rel["label"]
    slug = re.sub(r"[^A-Za-z0-9]+", "", label.title()) or "RelatedTo"
    return IRI(NPX + slug), "minted", label or slug


def _entity_iri(label, kind=None):
    key = "%s|%s" % (_norm(label).lower(), (kind or "").lower())
    return IRI(ENTITY_BASE + sha256_hex(key)[:16])


def _subject_term(spec):
    sid = (spec.get("id") or "").strip()
    if sid.startswith("http"):
        return IRI(sid), "external"
    return _entity_iri(spec["label"], spec.get("type")), "minted"


def _object_term(spec):
    if "value" in spec and spec.get("value") not in (None, ""):
        val = spec["value"]
        if isinstance(val, bool):
            return Lit("true" if val else "false", XSD + "boolean"), "literal"
        if isinstance(val, int):
            return Lit(str(val), XSD + "integer"), "literal"
        if isinstance(val, float):
            return Lit(repr(val), XSD + "double"), "literal"
        return Lit(str(val)), "literal"
    oid = (spec.get("id") or "").strip()
    if oid.startswith("http"):
        return IRI(oid), "external"
    return _entity_iri(spec["label"], spec.get("type")), "minted"


def _assertion_triples(claim, np_uri, vocab):
    """Independent re-implementation of the assertion graph (see module docstring)."""
    claim_node = IRI(np_uri + "#claim")
    a = claim["assertion"]
    s_term, s_src = _subject_term(a["subject"])
    o_term, o_src = _object_term(a["object"])
    p_term, p_src, p_label = _resolve_predicate(a.get("predicate", {}), vocab)
    q = a.get("qualifiers") or {}
    triples = [
        T(s_term, p_term, o_term),
        T(claim_node, IRI(RDFNS + "type"), IRI(NPX + "ScientificClaim")),
        T(claim_node, IRI(RDFNS + "type"), IRI(NPX + "QualifiedAssertion")),
        T(claim_node, IRI(RDFNS + "subject"), s_term),
        T(claim_node, IRI(RDFNS + "predicate"), p_term),
        T(claim_node, IRI(RDFNS + "object"), o_term),
        T(claim_node, IRI(NPX + "subjectLabel"), Lit(a["subject"]["label"])),
        T(claim_node, IRI(NPX + "objectLabel"), Lit(a["object"]["label"])),
        T(claim_node, IRI(NPX + "relationLabel"), Lit(p_label)),
        T(claim_node, IRI(NPX + "relationSource"), IRI(NPX + p_src.capitalize())),
        T(claim_node, IRI(NPX + "subjectIdSource"), IRI(NPX + s_src.capitalize())),
        T(claim_node, IRI(NPX + "objectIdSource"), IRI(NPX + o_src.capitalize())),
    ]
    if a["subject"].get("type"):
        triples.append(T(claim_node, IRI(NPX + "subjectType"), Lit(a["subject"]["type"])))
    if a["object"].get("type"):
        triples.append(T(claim_node, IRI(NPX + "objectType"), Lit(a["object"]["type"])))
    if a["object"].get("unit"):
        triples.append(T(claim_node, IRI(NPX + "unit"), Lit(a["object"]["unit"])))
    if q.get("condition"):
        triples.append(T(claim_node, IRI(NPX + "condition"), Lit(q["condition"])))
    if q.get("population") or q.get("species"):
        triples.append(T(claim_node, IRI(NPX + "population"), Lit(q.get("population") or q["species"])))
    if q.get("context"):
        triples.append(T(claim_node, IRI(NPX + "context"), Lit(q["context"])))
    triples.append(T(claim_node, IRI(NPX + "modality"),
                     IRI(NPX + MODALITIES.get((q.get("modality") or "").strip().lower(), "NotReported"))))
    triples.append(T(claim_node, IRI(NPX + "polarity"),
                     IRI(NPX + {"positive": "Positive", "negative": "Negative"}.get(
                         (q.get("polarity") or "not_applicable").lower(), "NotApplicable"))))
    triples.append(T(claim_node, IRI(NPX + "claimText"), Lit(claim["text"])))
    triples.append(T(claim_node, IRI(NPX + "claimId"), Lit(claim["claim_id"])))
    conf = claim.get("confidence") or {}
    triples.append(T(claim_node, IRI(NPX + "confidenceLevel"),
                     IRI(NPX + (conf.get("level") or "low").capitalize())))
    if conf.get("basis"):
        triples.append(T(claim_node, IRI(NPX + "confidenceBasis"), Lit(conf["basis"])))
    triples.append(T(claim_node, IRI(NPX + "claimStatus"),
                     IRI(NPX + (claim.get("status") or "asserted").lower().capitalize())))
    return triples


def _payload(claim, doc_iri, vocab):
    """Re-derived URI payload: sorted assertion N-Triples + evidence signature."""
    lines = sorted(ntriple_line(t) for t in _assertion_triples(claim, PLACEHOLDER, vocab))
    ev = claim["evidence"]
    signature = canonical_json([
        _norm(ev["quote"]),
        ev.get("page"),
        ev.get("paragraph"),
        str(doc_iri),
        SUPPORT_TYPES.get((ev.get("support") or "direct").lower(), "Direct"),
    ])
    return "\n".join(lines) + "\n--evidence--\n" + signature


def _locate(page_text, quote):
    """Three-tier quote lookup, re-implemented (not imported from the builder)."""
    if not page_text:
        return {"found": False, "reason": "empty_page"}
    page = _norm(page_text)
    q = _norm(quote)
    if not q:
        return {"found": False, "reason": "empty_quote"}
    idx = page.find(q)
    method, confidence = "exact", "exact"
    if idx < 0:
        idx = page.lower().find(q.lower())
        method = "casefold"
    if idx < 0:
        dehy = re.sub(r"-\s+", "", page)
        idx = dehy.find(re.sub(r"-\s+", "", q))
        method, confidence = "dehyphenated", "approximate"
        if idx < 0:
            return {"found": False, "reason": "quote_not_in_page"}
    return {"found": True, "method": method, "char_start": idx, "confidence": confidence}


def _resolve_page(claim, page_text):
    """Page from the claim, else the first page that contains the quote."""
    ev = claim["evidence"]
    if ev.get("page") is not None:
        return int(ev["page"])
    for pno in sorted(page_text):
        if _locate(page_text[pno], ev.get("quote", "")).get("found"):
            return pno
    return None


def _contract_fields(contract):
    """Extract declared field names from whatever shape case.json uses."""
    if not contract:
        return [], None
    if isinstance(contract, list):
        return [c if isinstance(c, str) else (c.get("name") or "") for c in contract], None
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), list):
            return [c if isinstance(c, str) else (c.get("name") or "") for c in contract["fields"]], None
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"].keys()), contract
        if isinstance(contract.get("output_contract"), dict):
            return _contract_fields(contract["output_contract"])
        return [k for k in contract if isinstance(contract[k], (dict, str))], None
    return [], None


class Report:
    def __init__(self):
        self.checks = []

    def add(self, cid, severity, ok, detail):
        status = "pass" if ok else ("fail" if severity == "error" else "warn")
        self.checks.append({"id": cid, "severity": severity, "status": status, "detail": detail})
        return ok

    def errors(self):
        return [c for c in self.checks if c["status"] == "fail"]

    def warnings(self):
        return [c for c in self.checks if c["status"] == "warn"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--pages", default="/app/work/pages.json")
    ap.add_argument("--claims", default="/app/work/claims.json")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args(argv)

    try:
        result = load_json(os.path.join(args.out, "result.json"))
        claims_doc = load_json(args.claims)
        pages_doc = load_json(args.pages)
        case = load_json(args.case, {}) or {}
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(json.dumps({"status": "failed", "code": "invalid_json", "detail": str(exc)}))
        return 2
    if not result or not claims_doc or not pages_doc:
        print(json.dumps({"status": "failed", "code": "missing_input",
                          "detail": "result.json / claims.json / pages.json must exist"}))
        return 2

    script_dir = os.path.dirname(os.path.abspath(__file__))
    vocab, by_iri = _vocab_table(script_dir)
    rep = Report()
    doc = next((d for d in pages_doc.get("documents", [])
                if d.get("doc_id") == claims_doc.get("source", {}).get("doc_id")), None)
    page_text = {p["page"]: p["text"] for p in (doc or {}).get("pages", [])}
    outs = result.get("claims") or []
    specs = claims_doc.get("claims") or []

    # ---- C01 shape
    stuck_no_claims = result.get("status") in ("stuck", "failed") and not outs
    missing = [f for f in REQUIRED_CLAIM_FIELDS if any(f not in c for c in outs)]
    rep.add("C01_REQUIRED_FIELDS", "error",
            bool(result.get("case_id")) and (bool(outs) or stuck_no_claims) and not missing,
            "case_id=%r, claims=%d, status=%r, missing=%s" % (
                result.get("case_id"), len(outs), result.get("status"), missing or "none"))

    # ---- C02 contract, re-read from case.json
    declared_case, contract_schema = _contract_fields(case.get("output_contract"))
    declared_result = (result.get("contract") or {}).get("declared") or []
    unmapped = set((result.get("contract") or {}).get("unmapped") or [])
    declared_diff = sorted(set(declared_case) ^ set(declared_result))
    null_known = [n for n in declared_case if result.get(n) is None and n not in unmapped]
    rep.add("C02_CONTRACT_COVERAGE", "error", not null_known and not declared_diff,
            "case.json declares %d field(s); null(known)=%s; declared mismatch=%s" % (
                len(declared_case), null_known or "none", declared_diff or "none"))
    rep.add("C02b_CONTRACT_UNMAPPED", "warn", not unmapped,
            "contract fields this skill cannot fill: %s" % (sorted(unmapped) or "none"))
    if contract_schema:
        schema_errors = (result.get("contract") or {}).get("schema_errors") or []
        rep.add("C02c_CONTRACT_SCHEMA", "error", not schema_errors,
                "output_contract JSON-Schema violations: %s" % (schema_errors[:3] or "none"))

    # ---- C03 uri syntax
    bad = [c.get("claim_id") for c in outs if not URI_RE.match(c.get("nanopub_uri") or "")]
    rep.add("C03_URI_SYNTAX", "error", not bad, "malformed nanopub URIs: %s" % (bad or "none"))

    # ---- C04a/b counts (explicit; no zip truncation anywhere)
    rep.add("C04a_CLAIM_COUNT", "error", len(specs) == len(outs),
            "claims.json has %d, result.json has %d" % (len(specs), len(outs)))
    uri_set = {c.get("nanopub_uri") for c in outs}
    declared_np = {n.get("uri") for n in (result.get("nanopubs") or [])}
    rep.add("C04b_NANOPUB_COUNT", "error", uri_set == declared_np,
            "claims use %d distinct URIs, result.nanopubs lists %d (%s)" % (
                len(uri_set), len(declared_np), "match" if uri_set == declared_np else "mismatch"))

    # ---- C04 uri determinism, rebuilt here (not by the builder)
    doc_iri = (result.get("sources") or [{}])[0].get("iri")
    drift = []
    for spec, out in zip(specs, outs):
        target = spec
        if out.get("duplicate_of"):
            target = next((s for s in specs if s.get("claim_id") == out["duplicate_of"]), spec)
        probe = json.loads(json.dumps(target))
        probe["evidence"]["page"] = _resolve_page(probe, page_text)
        recomputed = nanopub_uri(_payload(probe, doc_iri, vocab))
        if recomputed != out.get("nanopub_uri"):
            drift.append({"claim_id": out.get("claim_id"),
                          "recorded": out.get("nanopub_uri"), "recomputed": recomputed})
    rep.add("C04_URI_DETERMINISM", "error", not drift,
            "%d/%d URIs reproduce from claims.json; drift=%s" % (
                len(outs) - len(drift), len(outs), drift[:3] or "none"))

    # ---- C05 duplicate ids / collapsed distinct claims
    ids = [c.get("claim_id") for c in outs]
    dup_ids = sorted({i for i in ids if ids.count(i) > 1})
    texts_by_uri = {}
    for c in outs:
        texts_by_uri.setdefault(c.get("nanopub_uri"), set()).add(_norm(c.get("text")))
    collapsed = [u for u, t in texts_by_uri.items() if len(t) > 1]
    rep.add("C05_ID_UNIQUENESS", "error", not dup_ids and not collapsed,
            "duplicate_ids=%s, same_uri_different_text=%s" % (dup_ids or "none", collapsed or "none"))

    # ---- C06 evidence re-location from page text
    ev_fail = []
    for c in outs:
        ev = c.get("evidence") or {}
        page = ev.get("page")
        if page is None or page not in page_text:
            ev_fail.append({"claim_id": c.get("claim_id"), "why": "page %r not in document" % page})
            continue
        loc = _locate(page_text[page], ev.get("quote", ""))
        if not loc.get("found"):
            ev_fail.append({"claim_id": c.get("claim_id"), "why": loc.get("reason")})
        elif ev.get("char_start") is not None and loc.get("confidence") == "exact" \
                and loc["char_start"] != ev.get("char_start"):
            ev_fail.append({"claim_id": c.get("claim_id"), "why": "offset %s vs %s" % (
                ev.get("char_start"), loc["char_start"])})
    rep.add("C06_EVIDENCE_LOCATED", "error", not ev_fail,
            "unlocated/mismatched: %s" % (ev_fail[:5] or "none"))

    # ---- C07 page range
    total = (doc or {}).get("pages_total") or 0
    oob = [c.get("claim_id") for c in outs
           if isinstance((c.get("evidence") or {}).get("page"), int)
           and total and not (1 <= c["evidence"]["page"] <= total)]
    rep.add("C07_PAGE_IN_RANGE", "error", not oob,
            "out-of-range pages: %s (total=%s)" % (oob or "none", total))

    # ---- C08/C09/C10 artifacts
    graphs, parse_err = {}, None
    try:
        graphs = parse_nt_block(open(os.path.join(args.out, "nanopubs.trig"),
                                     encoding="utf-8").read())
    except Exception as exc:  # noqa: BLE001
        parse_err = str(exc)
    need = 3 * len(declared_np)
    rep.add("C08_TRIG_REPARSES", "error", parse_err is None and len(graphs) == need,
            "graph_blocks=%d expected=%d err=%s" % (len(graphs), need, parse_err))

    absent = []
    for c in outs:
        g = (c.get("nanopub_uri") or "") + "#assertion"
        lines = graphs.get(g) or []
        s = "<%s>" % (c.get("assertion") or {}).get("subject", {}).get("iri")
        p = "<%s>" % (c.get("assertion") or {}).get("predicate", {}).get("iri")
        if not any(line.startswith(s + " " + p + " ") for line in lines):
            absent.append(c.get("claim_id"))
    rep.add("C09_ASSERTION_SERIALIZED", "error", not absent,
            "assertion triples missing from TriG: %s" % (absent or "none"))

    jsonld_ok, jsonld_detail = False, ""
    try:
        doc_ld = json.load(open(os.path.join(args.out, "nanopubs.jsonld"), encoding="utf-8"))
        n_graph = len(doc_ld.get("@graph", []))
        jsonld_ok = isinstance(doc_ld.get("@graph"), list) and n_graph == need
        jsonld_detail = "graph_objects=%d expected=%d" % (n_graph, need)
    except Exception as exc:  # noqa: BLE001
        jsonld_detail = "parse error: %s" % exc
    rep.add("C10_JSONLD_PARSES", "error", jsonld_ok, jsonld_detail)

    # ---- C15 re-derive every URI from the TriG alone
    # Strict literal typing: page/paragraph must be canonical xsd:integer.
    # Coercing "2" or "2.0" to 2 would let a datatype tamper pass unnoticed.
    artifact_drift, checked = [], 0
    for np_entry in (result.get("nanopubs") or []):
        np_uri = np_entry.get("uri") or ""
        a_lines = graphs.get(np_uri + "#assertion") or []
        p_lines = graphs.get(np_uri + "#provenance") or []
        if not a_lines or not p_lines:
            artifact_drift.append({"uri": np_uri, "why": "graph blocks missing"})
            continue
        ev_node = "<%s#evidence>" % np_uri
        quote, _ = _literal(_object_of(p_lines, ev_node, "<%squote>" % NPX))
        page_val, page_err = _strict_int(p_lines, ev_node, "<%spage>" % NPX, "npx:page")
        para_val, para_err = _strict_int(p_lines, ev_node, "<%sparagraph>" % NPX, "npx:paragraph")
        src = _object_of(p_lines, ev_node, "<%shasSource>" % OA)
        support_iri = _object_of(p_lines, ev_node, "<%ssupportType>" % NPX)
        if page_err or para_err:
            artifact_drift.append({"uri": np_uri, "why": "; ".join(e for e in (page_err, para_err) if e)})
            checked += 1
            continue
        payload = "\n".join(sorted(l.replace(np_uri, PLACEHOLDER) for l in a_lines))
        payload += "\n--evidence--\n" + canonical_json([
            _norm(quote), page_val, para_val,
            (src or "").strip("<>") or None,
            (support_iri or "").strip("<>").rsplit("#", 1)[-1] or None,
        ])
        checked += 1
        if nanopub_uri(payload) != np_uri:
            artifact_drift.append({"uri": np_uri, "recomputed": nanopub_uri(payload)})
    rep.add("C15_URI_FROM_ARTIFACT", "error", checked > 0 and not artifact_drift,
            "%d/%d URIs re-derived from TriG; drift=%s" % (
                checked - len(artifact_drift), checked, artifact_drift[:3] or "none"))

    # ---- C16 literal datatypes across provenance + pubinfo
    # Broader net than C15: charStart/charEnd/evidenceVerified/endedAtTime/created
    # are not part of the URI signature, so they need their own type check.
    EXPECTED_TYPES = {
        "<%spage>" % NPX: XSD + "integer",
        "<%spageLabel>" % NPX: None,
        "<%sparagraph>" % NPX: XSD + "integer",
        "<%scharStart>" % NPX: XSD + "integer",
        "<%scharEnd>" % NPX: XSD + "integer",
        "<%sevidenceVerified>" % NPX: XSD + "boolean",
        "<%squote>" % NPX: None,
        "<%slocateMethod>" % NPX: None,
        "<%sendedAtTime>" % PROV: XSD + "dateTime",
        "<%screated>" % DCT: XSD + "dateTime",
    }
    type_bad = []
    for g, lines in graphs.items():
        for line in lines:
            s, p, o = _split(line)
            if p not in EXPECTED_TYPES or not o.startswith('"'):
                continue
            lex, dt = _literal(o)
            want = EXPECTED_TYPES[p]
            if dt != want:
                type_bad.append({"graph": g.rsplit("#", 1)[-1], "pred": p.strip("<>").rsplit("#", 1)[-1],
                                 "value": (lex or "")[:20], "datatype": dt or "none",
                                 "expected": want or "none"})
            elif want == XSD + "integer" and not re.match(r"^-?\d+$", lex or ""):
                type_bad.append({"graph": g.rsplit("#", 1)[-1], "pred": p.strip("<>").rsplit("#", 1)[-1],
                                 "value": lex, "datatype": dt, "expected": "canonical integer lexical form"})
    rep.add("C16_PROVENANCE_DATATYPES", "error", not type_bad,
            "literal datatype violations: %s" % (type_bad[:3] or "none"))

    # ---- C11/C12 vocabulary + polarity
    minted, conflict = [], []
    for c in outs:
        pir = (c.get("assertion") or {}).get("predicate", {}).get("iri")
        rel = by_iri.get(pir)
        if not rel:
            minted.append(c.get("claim_id"))
            continue
        declared = ((c.get("assertion") or {}).get("qualifiers") or {}).get("polarity", "").lower()
        if declared and rel.get("polarity") not in (None, "neutral") and declared != rel["polarity"]:
            conflict.append({"claim_id": c.get("claim_id"), "relation": rel["id"], "declared": declared})
    rep.add("C11_VOCAB_COVERAGE", "warn", not minted,
            "predicates outside the controlled vocabulary: %s" % (minted or "none"))
    rep.add("C12_POLARITY_CONSISTENT", "error", not conflict, "polarity conflicts: %s" % (conflict or "none"))

    # ---- C13 atomicity lint (advisory)
    lint = []
    for c in outs:
        text = c.get("text") or ""
        flags = []
        if len(re.findall(r"[.!?]\s+[A-Z]", text)) >= 1:
            flags.append("multi_sentence")
        if re.search(r"\b(and|as well as|whereas|while also)\b", text, re.I) and len(text) > 160:
            flags.append("possible_conjunction")
        if len(text) > 320:
            flags.append("long_claim_text")
        if flags:
            lint.append({"claim_id": c.get("claim_id"), "flags": flags})
    rep.add("C13_ATOMICITY_LINT", "warn", not lint, "advisory flags: %s" % (lint[:5] or "none"))

    # ---- C14 honest status
    has_unverified = any(not (c.get("evidence") or {}).get("verified") for c in outs)
    rep.add("C14_STATUS_HONESTY", "error", not (result.get("status") == "success" and has_unverified),
            "status=%r, unverified evidence present=%s" % (result.get("status"), has_unverified))

    errors, warnings = rep.errors(), rep.warnings()
    out = {
        "case_id": result.get("case_id"),
        "status": "pass" if not errors else "fail",
        "counts": {"checks": len(rep.checks), "errors": len(errors), "warnings": len(warnings)},
        "checks": rep.checks,
        "errors": errors,
        "warnings": warnings,
        "independent_of_builder": True,
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    dump_json(os.path.join(args.out, "validation_report.json"), out)
    print(canonical_json({"status": out["status"], "errors": len(errors),
                          "warnings": len(warnings),
                          "failed_checks": [e["id"] for e in errors]}))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
