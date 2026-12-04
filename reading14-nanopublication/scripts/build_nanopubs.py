"""build_nanopubs.py -- turn an authored claims file into nanopublications.

The agent reads the paper and writes <work>/claims.json (schema in
references/claim-spec.md).  This script is the deterministic half: it binds
quotes to page offsets, mints stable URIs, serializes TriG + JSON-LD, maps the
case's output_contract, and writes result.json.  It never invents claim
content -- a claim that cannot be located verbatim is downgraded, not patched.

Usage:
    python scripts/build_nanopubs.py --case /input/case.json \
        --pages /app/work/pages.json --claims /app/work/claims.json --out /app/output

Exit codes: 0 ok, 5 claim spec invalid, 6 no claims.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from np_core import (  # noqa: E402
    AGENT_URI, BNode, IRI, Lit, NS, SCHEMA_VERSION, SKILL_VERSION, T, XSD,
    canonical_json, dump_json, load_json, nanopub_uri, normalize_space,
    ntriple_line, sha256_hex, validate_schema, write_jsonld, write_trig,
)

NPX = NS["npx"]
NP = NS["np"]
PROV = NS["prov"]
DCT = NS["dcterms"]
RDFNS = NS["rdf"]
OA = NS["oa"]
PLACEHOLDER = "https://w3id.org/np/PLACEHOLDER"
ENTITY_BASE = "https://w3id.org/nanopub-skill/entity/"

MODALITIES = {
    "demonstrates": "Demonstrates", "shows": "Demonstrates", "establishes": "Demonstrates",
    "suggests": "Suggests", "indicates": "Suggests", "implies": "Suggests",
    "may": "May", "might": "May", "could": "May", "possibly": "May",
    "uncertain": "Uncertain", "unclear": "Uncertain",
    "not_reported": "NotReported", "unknown": "NotReported",
}
SUPPORT_TYPES = {"direct": "Direct", "indirect": "Indirect", "inferential": "Inferential"}
STATUSES = {"asserted", "hypothesis", "contested", "unresolved"}
HEDGE_RE = re.compile(
    r"\b(may|might|could|suggest\w*|indicat\w*|likely|presumably|appears?|seems?|"
    r"potentially|possibly|putative|we hypothesi[sz]e)\b", re.I)

CLAIM_SPEC = {
    "type": "object",
    "required": ["source", "claims"],
    "properties": {
        "source": {
            "type": "object",
            "required": ["doc_id"],
            "properties": {
                "doc_id": {"type": "string"},
                "title": {"type": "string"},
                "authors": {"type": "array"},
                "year": {"type": ["integer", "string"]},
                "doi": {"type": ["string", "null"]},
                "version": {"type": ["string", "null"]},
                "file": {"type": "string"},
            },
        },
        "claims": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["claim_id", "text", "assertion", "evidence"],
                "properties": {
                    "claim_id": {"type": "string", "pattern": "^[A-Za-z0-9_.-]+$"},
                    "text": {"type": "string", "minLength": 8},
                    "assertion": {
                        "type": "object",
                        "required": ["subject", "predicate", "object"],
                        "properties": {
                            "subject": {"type": "object", "required": ["label"],
                                        "properties": {"label": {"type": "string", "minLength": 1}}},
                            "predicate": {"type": "object", "anyOf": [{"required": ["label"]},
                                                                     {"required": ["id"]}]},
                            "object": {"type": "object", "required": ["label"],
                                       "properties": {"label": {"type": "string", "minLength": 1}}},
                        },
                    },
                    "evidence": {
                        "type": "object",
                        "required": ["quote"],
                        "properties": {
                            "quote": {"type": "string", "minLength": 8},
                            "page": {"type": ["integer", "null"]},
                        },
                    },
                },
            },
        },
    },
}

CONTRACT_ALIASES = {
    "claims": "claims", "assertions": "claims", "claim": "claims",
    "nanopublications": "nanopubs", "nanopubs": "nanopubs", "nanopub": "nanopubs",
    "evidence": "evidence", "evidences": "evidence", "evidence_spans": "evidence",
    "sources": "sources", "source": "sources", "provenance": "provenance",
    "uncertainty": "uncertainty", "uncertainties": "uncertainty",
    "status": "status", "run_status": "status",
    "case_id": "case_id", "case": "case_id",
    "summary": "summary", "conclusion": "summary",
    "checks": "checks", "quality": "checks", "validation": "checks",
    "artifacts": "artifacts", "files": "artifacts", "outputs": "artifacts",
    "entities": "entities", "relations": "relations",
    "confidence": "confidence", "limitations": "limitations",
    "publication_info": "publication_info", "pubinfo": "publication_info",
}


# --------------------------------------------------------------- vocabulary


def load_vocab():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "relation_vocab.json")
    vocab = load_json(path, {"relations": []}) or {"relations": []}
    table = {}
    for rel in vocab.get("relations", []):
        for key in [rel["id"], rel["label"].lower()] + [a.lower() for a in rel.get("aliases", [])]:
            table[key] = rel
    return table


def resolve_predicate(pred, vocab):
    """Map a predicate to a controlled relation; unknown labels are kept as
    npx:<CamelCase> with a literal label and flagged, never guessed into an
    external ontology."""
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


# ------------------------------------------------------------------ entities


def entity_iri(label, kind=None):
    key = "%s|%s" % (normalize_space(label).lower(), (kind or "").lower())
    return IRI(ENTITY_BASE + sha256_hex(key)[:16])


def subject_term(spec):
    sid = (spec.get("id") or "").strip()
    if sid.startswith("http"):
        return IRI(sid), "external"
    return entity_iri(spec["label"], spec.get("type")), "minted"


def object_term(spec):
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
    return entity_iri(spec["label"], spec.get("type")), "minted"


# ------------------------------------------------------------ evidence match


def locate_quote(page_text, quote):
    """Find the quote inside a page.  Returns offsets in the whitespace-
    normalized page text, or found=False with the reason."""
    if not page_text:
        return {"found": False, "reason": "empty_page"}
    page = normalize_space(page_text)
    q = normalize_space(quote)
    if not q:
        return {"found": False, "reason": "empty_quote"}
    idx = page.find(q)
    method = "exact"
    if idx < 0:
        idx = page.lower().find(q.lower())
        method = "casefold"
    if idx < 0:
        dehy = re.sub(r"-\s+", "", page)
        idx2 = dehy.find(re.sub(r"-\s+", "", q))
        if idx2 >= 0:
            return {"found": True, "method": "dehyphenated", "char_start": idx2,
                    "char_end": idx2 + len(re.sub(r"-\s+", "", q)),
                    "page_norm": page, "offset_confidence": "approximate"}
    if idx < 0:
        return {"found": False, "reason": "quote_not_in_page", "page_norm": page}
    return {"found": True, "method": method, "char_start": idx, "char_end": idx + len(q),
            "page_norm": page, "offset_confidence": "exact"}


def evidence_signature(claim, ctx):
    """The part of provenance that decides the URI: which text, where.

    Deliberately expressed only with values that also appear in the exported
    TriG (quote literal, npx:page, npx:paragraph, oa:hasSource, npx:supportType),
    so a third party can recompute the URI from the artifact alone.
    """
    ev = claim["evidence"]
    return canonical_json([
        normalize_space(ev["quote"]),
        ev.get("page"),
        ev.get("paragraph"),
        str(ctx["doc_iri"]),
        SUPPORT_TYPES.get((ev.get("support") or "direct").lower(), "Direct"),
    ])


def resolve_page(claim, page_text, problems=None):
    """Page given by the author, or inferred by searching every page.

    Shared by build and validate so the two never disagree about which page a
    quote belongs to.  The inferred page is written back into the claim by the
    caller, so the exported graph records it too.
    """
    ev = claim["evidence"]
    page = ev.get("page")
    if page is not None:
        return int(page)
    for pno in sorted(page_text):
        if locate_quote(page_text[pno], ev.get("quote", "")).get("found"):
            if problems is not None:
                problems.append({"claim_id": claim["claim_id"], "code": "W_PAGE_INFERRED",
                                 "detail": "page was not given; located on page %s" % pno})
            return pno
    return None


def assertion_fingerprint(claim, ctx):
    """Identity of the knowledge unit, independent of the claim id.

    Excludes npx:claimId / claimText-free parts on purpose: two claims that say
    the same thing with the same evidence are the same unit and must merge,
    while each keeps its own URI only if the text actually differs.
    """
    a = claim["assertion"]
    s_term, _ = subject_term(a["subject"])
    o_term, _ = object_term(a["object"])
    p_term, _, _ = resolve_predicate(a.get("predicate", {}), ctx["vocab"])
    q = a.get("qualifiers", {}) or {}
    return sha256_hex(canonical_json([
        ntriple_line(T(s_term, p_term, o_term)),
        canonical_json(q),
        normalize_space(claim["text"]),
        normalize_space(claim["evidence"]["quote"]),
        claim["evidence"].get("page"),
        claim["evidence"].get("paragraph"),
    ]))[:16]


# ------------------------------------------------------------------- triples


def build_graphs(claim, ctx, np_uri):
    """Build the three sub-graphs for one claim.  Pure function of
    (claim, ctx, np_uri) -- this is what makes the URI reproducible."""
    g_assert = np_uri + "#assertion"
    g_prov = np_uri + "#provenance"
    g_pub = np_uri + "#pubinfo"
    claim_node = IRI(np_uri + "#claim")
    ev_node = IRI(np_uri + "#evidence")
    sel_node = IRI(np_uri + "#selector")
    act_node = IRI(np_uri + "#activity")
    doc_iri = IRI(ctx["doc_iri"])

    a = claim["assertion"]
    s_term, s_src = subject_term(a["subject"])
    o_term, o_src = object_term(a["object"])
    p_term, p_src, p_label = resolve_predicate(a.get("predicate", {}), ctx["vocab"])

    # ---- assertion graph: the checkable core triple + a reified claim node
    assertion = [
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
        assertion.append(T(claim_node, IRI(NPX + "subjectType"), Lit(a["subject"]["type"])))
    if a["object"].get("type"):
        assertion.append(T(claim_node, IRI(NPX + "objectType"), Lit(a["object"]["type"])))
    if a["object"].get("unit"):
        assertion.append(T(claim_node, IRI(NPX + "unit"), Lit(a["object"]["unit"])))

    q = a.get("qualifiers", {}) or {}
    if q.get("condition"):
        assertion.append(T(claim_node, IRI(NPX + "condition"), Lit(q["condition"])))
    if q.get("population") or q.get("species"):
        assertion.append(T(claim_node, IRI(NPX + "population"), Lit(q.get("population") or q["species"])))
    if q.get("context"):
        assertion.append(T(claim_node, IRI(NPX + "context"), Lit(q["context"])))

    modality_raw = (q.get("modality") or "").strip().lower()
    modality = MODALITIES.get(modality_raw, "NotReported")
    assertion.append(T(claim_node, IRI(NPX + "modality"), IRI(NPX + modality)))
    polarity = (q.get("polarity") or "not_applicable").lower()
    assertion.append(T(claim_node, IRI(NPX + "polarity"), IRI(NPX + {
        "positive": "Positive", "negative": "Negative"}.get(polarity, "NotApplicable"))))
    assertion.append(T(claim_node, IRI(NPX + "claimText"), Lit(claim["text"])))
    assertion.append(T(claim_node, IRI(NPX + "claimId"), Lit(claim["claim_id"])))

    conf = claim.get("confidence", {}) or {}
    level = (conf.get("level") or "low").capitalize()
    assertion.append(T(claim_node, IRI(NPX + "confidenceLevel"), IRI(NPX + level)))
    if conf.get("basis"):
        assertion.append(T(claim_node, IRI(NPX + "confidenceBasis"), Lit(conf["basis"])))

    status = (claim.get("status") or "asserted").lower()
    assertion.append(T(claim_node, IRI(NPX + "claimStatus"), IRI(NPX + status.capitalize())))

    # ---- provenance graph
    ev = claim["evidence"]
    prov = [
        T(claim_node, IRI(NPX + "evidence"), ev_node),
        T(ev_node, IRI(RDFNS + "type"), IRI(NPX + "EvidenceSpan")),
        T(ev_node, IRI(OA + "hasSource"), doc_iri),
        T(ev_node, IRI(OA + "hasSelector"), sel_node),
        T(ev_node, IRI(NPX + "quote"), Lit(normalize_space(ev["quote"]))),
        T(ev_node, IRI(NPX + "supportType"), IRI(NPX + SUPPORT_TYPES.get(
            (ev.get("support") or "direct").lower(), "Direct"))),
        T(ev_node, IRI(NPX + "evidenceVerified"), Lit("true" if ev.get("verified") else "false",
                                                      XSD + "boolean")),
        T(sel_node, IRI(RDFNS + "type"), IRI(OA + "TextQuoteSelector")),
        T(sel_node, IRI(OA + "exact"), Lit(normalize_space(ev["quote"]))),
        T(claim_node, IRI(PROV + "wasDerivedFrom"), doc_iri),
        T(claim_node, IRI(PROV + "wasGeneratedBy"), act_node),
        T(act_node, IRI(RDFNS + "type"), IRI(PROV + "Activity")),
        T(act_node, IRI(PROV + "used"), doc_iri),
        T(act_node, IRI(PROV + "wasAssociatedWith"), IRI(AGENT_URI)),
        T(act_node, IRI(PROV + "generated"), claim_node),
        T(act_node, IRI(PROV + "endedAtTime"), Lit(ctx["run_at"], XSD + "dateTime")),
    ]
    if ev.get("page") is not None:
        prov.append(T(ev_node, IRI(NPX + "page"), Lit(str(ev["page"]), XSD + "integer")))
        prov.append(T(ev_node, IRI(NPX + "pageLabel"), Lit(str(ev.get("page_label") or ev["page"]))))
    if ev.get("paragraph") is not None:
        prov.append(T(ev_node, IRI(NPX + "paragraph"), Lit(str(ev["paragraph"]), XSD + "integer")))
    if ev.get("char_start") is not None:
        prov.append(T(ev_node, IRI(NPX + "charStart"), Lit(str(ev["char_start"]), XSD + "integer")))
        prov.append(T(ev_node, IRI(NPX + "charEnd"), Lit(str(ev["char_end"]), XSD + "integer")))
    if ev.get("prefix"):
        prov.append(T(sel_node, IRI(OA + "prefix"), Lit(ev["prefix"])))
    if ev.get("suffix"):
        prov.append(T(sel_node, IRI(OA + "suffix"), Lit(ev["suffix"])))
    if ev.get("figure_table"):
        prov.append(T(ev_node, IRI(NPX + "figureOrTable"), Lit(str(ev["figure_table"]))))
    if ev.get("locate_method"):
        prov.append(T(ev_node, IRI(NPX + "locateMethod"), Lit(ev["locate_method"])))

    # ---- publication info graph
    pub = [
        T(IRI(np_uri), IRI(RDFNS + "type"), IRI(NP + "Nanopublication")),
        T(IRI(np_uri), IRI(NP + "hasAssertion"), IRI(g_assert)),
        T(IRI(np_uri), IRI(NP + "hasProvenance"), IRI(g_prov)),
        T(IRI(np_uri), IRI(NP + "hasPublicationInfo"), IRI(g_pub)),
        T(IRI(np_uri), IRI(DCT + "created"), Lit(ctx["run_at"], XSD + "dateTime")),
        T(IRI(np_uri), IRI(DCT + "creator"), IRI(AGENT_URI)),
        T(IRI(np_uri), IRI(DCT + "title"), Lit("%s -- %s" % (ctx["source_title"], claim["claim_id"]))),
        T(IRI(np_uri), IRI(PROV + "wasAttributedTo"), IRI(AGENT_URI)),
        T(IRI(np_uri), IRI(NPX + "version"), Lit("1")),
        T(IRI(np_uri), IRI(NPX + "skillVersion"), Lit(SKILL_VERSION)),
        T(IRI(np_uri), IRI(NPX + "caseId"), Lit(ctx["case_id"])),
        T(IRI(np_uri), IRI(NPX + "sourceDocument"), doc_iri),
    ]
    if ctx["source_doi"]:
        pub.append(T(IRI(np_uri), IRI(NPX + "sourceDoi"), Lit(ctx["source_doi"])))
    else:
        pub.append(T(IRI(np_uri), IRI(NPX + "sourceDoi"), Lit("unknown")))

    return [
        {"role": "assertion", "iri": g_assert, "triples": assertion},
        {"role": "provenance", "iri": g_prov, "triples": prov},
        {"role": "pubinfo", "iri": g_pub, "triples": pub},
    ]


def semantic_payload(claim, ctx):
    """Content that decides the URI: assertion triples with a placeholder URI
    plus the evidence locator.  Volatile publication-info (timestamps, agent)
    is excluded on purpose so re-runs mint the same URI."""
    graphs = build_graphs(claim, ctx, PLACEHOLDER)
    assert_lines = sorted(ntriple_line(t) for t in graphs[0]["triples"])
    return "\n".join(assert_lines) + "\n--evidence--\n" + evidence_signature(claim, ctx)


# -------------------------------------------------------------------- output


def contract_field_names(contract):
    """Extract required output field names from whatever shape case.json uses."""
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
            return contract_field_names(contract["output_contract"])
        names = [k for k in contract if isinstance(contract[k], (dict, str))]
        if names and not any(k in ("type", "$schema") for k in names):
            return names, None
    return [], None


def apply_contract(result, contract):
    names, schema = contract_field_names(contract)
    mapped, unmapped = [], []
    for name in [n for n in names if n]:
        if name in result:
            mapped.append(name)
            continue
        alias = CONTRACT_ALIASES.get(name.lower())
        if alias and alias in result:
            result[name] = result[alias]
            mapped.append("%s<-%s" % (name, alias))
        else:
            result[name] = None
            unmapped.append(name)
    errors = validate_schema(result, schema) if schema else []
    return {"declared": [n for n in names if n], "mapped": mapped,
            "unmapped": unmapped, "schema_errors": errors}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--pages", default="/app/work/pages.json")
    ap.add_argument("--claims", default="/app/work/claims.json")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args(argv)

    try:
        case = load_json(args.case, {}) or {}
        pages_doc = load_json(args.pages, {}) or {}
        claims_doc = load_json(args.claims, None)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(json_err("invalid_json", "%s (case=%s pages=%s claims=%s)" % (
            exc, os.path.basename(args.case), os.path.basename(args.pages),
            os.path.basename(args.claims))))
        return 5
    if not isinstance(case, dict):
        print(json_err("invalid_case_json", "case.json must be a JSON object"))
        return 5
    if not claims_doc:
        print(json_err("no_claims_file", args.claims))
        return 6
    errors = validate_schema(claims_doc, CLAIM_SPEC)
    if errors:
        print(json_err("invalid_claim_spec", errors[:12]))
        return 5

    case_id = case.get("case_id") or case.get("id") or pages_doc.get("case_id") or "unknown"
    src = claims_doc["source"]
    doc = next((d for d in pages_doc.get("documents", [])
                if d["doc_id"] == src["doc_id"] or d["file"] == src.get("file")), None)
    doc_iri = IRI("https://w3id.org/nanopub-skill/source/" +
                  sha256_hex((doc or {}).get("sha256") or src["doc_id"])[:16])
    run_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ctx = {
        "case_id": case_id,
        "doc_iri": doc_iri,
        "doc": doc,
        "source_title": src.get("title") or (doc or {}).get("file") or "untitled source",
        "source_doi": (src.get("doi") or "").strip() or None,
        "run_at": run_at,
        "vocab": load_vocab(),
    }

    page_text = {}
    if doc:
        for p in doc.get("pages", []):
            page_text[p["page"]] = p["text"]

    claims_out, nanopubs, evidence_out, problems = [], [], [], []
    fingerprints = {}
    uri_by_fp = {}

    for claim in claims_doc["claims"]:
        ev = claim["evidence"]
        page = resolve_page(claim, page_text, problems)
        # write the resolved page back: the exported provenance graph must carry
        # the same page number that result.json reports
        ev["page"] = page
        loc = locate_quote(page_text.get(page, ""), ev["quote"]) if page is not None else {"found": False, "reason": "no_page"}
        if loc.get("found"):
            ev["verified"] = True
            ev["char_start"] = loc["char_start"]
            ev["char_end"] = loc["char_end"]
            ev["locate_method"] = loc["method"]
            pn = loc["page_norm"]
            ev["prefix"] = pn[max(0, loc["char_start"] - 60):loc["char_start"]]
            ev["suffix"] = pn[loc["char_end"]:loc["char_end"] + 60]
            if loc.get("offset_confidence") == "approximate":
                problems.append({"claim_id": claim["claim_id"], "code": "W_OFFSET_APPROXIMATE",
                                 "detail": "quote matched only after de-hyphenation; char offsets are approximate"})
        else:
            ev["verified"] = False
            problems.append({"claim_id": claim["claim_id"], "code": "E_EVIDENCE_NOT_FOUND",
                             "detail": "%s (page %s)" % (loc.get("reason"), page)})

        # modality sanity: text hedges but spec claims "demonstrates"
        q = claim["assertion"].get("qualifiers", {}) or {}
        if HEDGE_RE.search(claim["text"]) and (q.get("modality") or "").lower() in ("demonstrates", "shows"):
            problems.append({"claim_id": claim["claim_id"], "code": "W_MODALITY_OVERCLAIM",
                             "detail": "hedged sentence tagged as Demonstrates"})
        claim["assertion"]["qualifiers"] = q

        fp = assertion_fingerprint(claim, ctx)
        dup = fingerprints.get(fp)
        if dup is None:
            payload = semantic_payload(claim, ctx)
            np_uri = nanopub_uri(payload)
            fingerprints[fp] = claim["claim_id"]
            uri_by_fp[fp] = np_uri
            graphs = build_graphs(claim, ctx, np_uri)
            nanopubs.append({"uri": np_uri, "claim_id": claim["claim_id"], "graphs": graphs,
                             "fingerprint": fp, "duplicate_of": None})
        else:
            # same statement + same evidence already published: reuse its URI and
            # do NOT emit a second set of graph blocks
            np_uri = uri_by_fp[fp]
            graphs = build_graphs(claim, ctx, np_uri)

        claims_out.append({
            "claim_id": claim["claim_id"],
            "claim_uri": np_uri + "#claim",
            "nanopub_uri": np_uri,
            "text": claim["text"],
            "assertion": {
                "subject": {"label": claim["assertion"]["subject"]["label"],
                            "iri": str(graphs[0]["triples"][0][0]),
                            "type": claim["assertion"]["subject"].get("type"),
                            "id_source": subject_term(claim["assertion"]["subject"])[1]},
                "predicate": {"iri": str(graphs[0]["triples"][0][1]),
                              "label": claim["assertion"]["predicate"].get("label"),
                              "source": resolve_predicate(claim["assertion"].get("predicate", {}), ctx["vocab"])[1]},
                "object": _object_json(graphs[0]["triples"][0][2],
                                       claim["assertion"]["object"],
                                       object_term(claim["assertion"]["object"])[1]),
                "qualifiers": q,
            },
            "evidence": {
                "doc_id": src["doc_id"],
                "page": page,
                "paragraph": ev.get("paragraph"),
                "quote": ev["quote"],
                "char_start": ev.get("char_start"),
                "char_end": ev.get("char_end"),
                "support": ev.get("support", "direct"),
                "verified": bool(ev.get("verified")),
                "locate_method": ev.get("locate_method"),
                "figure_table": ev.get("figure_table"),
            },
            "confidence": claim.get("confidence", {}),
            "status": claim.get("status", "asserted"),
            "duplicate_of": dup,
        })
        evidence_out.append({
            "claim_id": claim["claim_id"], "nanopub_uri": np_uri,
            "doc_id": src["doc_id"], "page": page,
            "char_start": ev.get("char_start"), "char_end": ev.get("char_end"),
            "quote": normalize_space(ev["quote"]), "verified": bool(ev.get("verified")),
        })

    # ---------------- write artifacts
    os.makedirs(args.out, exist_ok=True)
    trig_path = os.path.join(args.out, "nanopubs.trig")
    jsonld_path = os.path.join(args.out, "nanopubs.jsonld")
    graphs_flat = [(g["iri"], g["triples"]) for n in nanopubs for g in n["graphs"]]
    write_trig(graphs_flat, trig_path)
    write_jsonld(nanopubs, jsonld_path)

    jsonl_path = os.path.join(args.out, "claims.jsonl")
    with open(jsonl_path, "w", encoding="utf-8", newline="\n") as fh:
        for c in claims_out:
            fh.write(canonical_json(c) + "\n")

    dump_json(os.path.join(args.out, "evidence_index.json"), {
        "case_id": case_id, "generated_at": run_at, "evidence": evidence_out})

    unverified = [c["claim_id"] for c in claims_out if not c["evidence"]["verified"]]
    status = "success" if not unverified and claims_out else ("partial" if claims_out else "failed")
    uncertainty = []
    if unverified:
        uncertainty.append({
            "kind": "evidence_unverified",
            "claim_ids": unverified,
            "detail": "quote was not located verbatim on the cited page; these claims must not be read as supported",
        })
    duplicates = [c["claim_id"] for c in claims_out if c["duplicate_of"]]
    if duplicates:
        uncertainty.append({"kind": "duplicate_assertion", "claim_ids": duplicates,
                            "detail": "same assertion content as an earlier claim; merged by fingerprint"})

    result = {
        "case_id": case_id,
        "status": status,
        "summary": "Extracted %d atomic claim(s) from %s; %d verified against page text; %d nanopublication(s) minted." % (
            len(claims_out), ctx["source_title"], len(claims_out) - len(unverified), len(nanopubs)),
        "sources": [{
            "doc_id": src["doc_id"],
            "file": src.get("file") or (doc or {}).get("file"),
            "title": src.get("title"),
            "authors": src.get("authors"),
            "year": src.get("year"),
            "doi": src.get("doi") or "unknown",
            "version": src.get("version") or "unknown",
            "sha256": (doc or {}).get("sha256"),
            "pages": (doc or {}).get("pages_total"),
            "text_layer": (doc or {}).get("text_layer"),
            "extraction_method": (doc or {}).get("extraction_method"),
            "iri": str(doc_iri),
        }],
        "claims": claims_out,
        "evidence": evidence_out,
        "nanopubs": [{"uri": n["uri"], "claim_id": n["claim_id"],
                      "graphs": [{"role": g["role"], "iri": g["iri"]} for g in n["graphs"]],
                      "fingerprint": n["fingerprint"], "duplicate_of": n["duplicate_of"]}
                     for n in nanopubs],
        "entities": sorted({c["assertion"]["subject"]["iri"] for c in claims_out} |
                           {c["assertion"]["object"]["iri"] for c in claims_out
                            if c["assertion"]["object"].get("iri")}),
        "relations": sorted({c["assertion"]["predicate"]["iri"] for c in claims_out}),
        "provenance": {"agent": AGENT_URI, "skill_version": SKILL_VERSION,
                       "schema": SCHEMA_VERSION, "run_at": run_at,
                       "extractor": (doc or {}).get("extraction_method")},
        "publication_info": {"created": run_at, "creator": AGENT_URI, "version": "1"},
        "uncertainty": uncertainty,
        "limitations": [
            "Entity IRIs are minted locally from labels when no external identifier is given; they are not claimed to resolve to an authority record.",
            "Nanopub URIs are trusty-URI-style content hashes over assertion+evidence, not official Trusty URI artifact codes.",
        ],
        "problems": problems,
        "artifacts": {"trig": "nanopubs.trig", "jsonld": "nanopubs.jsonld",
                      "jsonl": "claims.jsonl", "evidence_index": "evidence_index.json"},
        "runtime": {"python": sys.version.split()[0], "budget_notes": "deterministic pass, no network"},
    }
    contract_info = apply_contract(result, case.get("output_contract") or pages_doc.get("output_contract"))
    result["contract"] = contract_info
    result["checks"] = {"claims": len(claims_out), "verified": len(claims_out) - len(unverified),
                        "unverified": unverified, "problems": len(problems)}
    dump_json(os.path.join(args.out, "result.json"), result)

    dump_json(os.path.join(args.out, "manifest.json"), {
        "case_id": case_id, "skill_version": SKILL_VERSION, "schema": SCHEMA_VERSION,
        "created": run_at,
        "files": {os.path.basename(p): sha256_hex(open(p, "rb").read())
                  for p in (trig_path, jsonld_path, jsonl_path)},
        "change_record": [{"at": run_at, "action": "build", "claims": len(claims_out)}],
    })
    write_summary(result, os.path.join(args.out, "summary.md"))

    print(canonical_json({"status": status, "claims": len(claims_out),
                          "unverified": unverified, "problems": problems[:6],
                          "out": args.out}))
    return 0


def json_err(code, detail):
    return canonical_json({"status": "failed", "code": code, "detail": detail})


def _object_json(term, spec, id_source):
    """Object may be an IRI or a literal (numeric result).  A literal has no
    IRI, so it is reported as value+datatype instead of a fake IRI string."""
    base = {"label": spec["label"], "type": spec.get("type"),
            "unit": spec.get("unit"), "id_source": id_source}
    if isinstance(term, Lit):
        value = term.value
        if term.datatype in (XSD + "decimal", XSD + "double"):
            try:
                value = float(value)
            except (TypeError, ValueError):
                pass
        elif term.datatype == XSD + "integer":
            try:
                value = int(value)
            except (TypeError, ValueError):
                pass
        elif term.datatype == XSD + "boolean":
            value = str(value).lower() == "true"
        base.update({"iri": None, "value": value, "datatype": term.datatype})
    else:
        base.update({"iri": str(term), "value": None, "datatype": None})
    return base


def write_summary(result, path):
    """Human-readable companion to result.json (same numbers, no new claims)."""
    lines = [
        "# Extraction summary",
        "",
        "- case_id: `%s`" % result["case_id"],
        "- status: **%s**" % result["status"],
        "- claims: %d (verified evidence: %d)" % (
            len(result["claims"]), sum(1 for c in result["claims"] if c["evidence"]["verified"])),
        "- source: %s (sha256 `%s`)" % (
            (result["sources"][0].get("title") or result["sources"][0].get("file")),
            (result["sources"][0].get("sha256") or "")[:16]),
        "",
        "| claim | page | relation | object | verified | quote (trimmed) |",
        "|---|---|---|---|---|---|",
    ]
    for c in result["claims"]:
        quote = c["evidence"]["quote"].replace("|", "\\|")
        if len(quote) > 90:
            quote = quote[:87] + "..."
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            c["claim_id"], c["evidence"]["page"], c["assertion"]["predicate"]["label"],
            c["assertion"]["object"]["label"], "yes" if c["evidence"]["verified"] else "**no**", quote))
    lines += ["", "## Uncertainty", ""]
    if result["uncertainty"]:
        for u in result["uncertainty"]:
            lines.append("- `%s` %s: %s" % (u["kind"], u.get("claim_ids"), u["detail"]))
    else:
        lines.append("- none reported")
    lines += ["", "## Artifacts", ""]
    for k, v in result["artifacts"].items():
        lines.append("- %s: `%s`" % (k, v))
    lines += ["", "## Limits", ""]
    for lim in result["limitations"]:
        lines.append("- " + lim)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
