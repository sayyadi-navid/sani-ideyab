"""Versioned, fail-closed evidence/identity overlay. Never edits the evidence ledger.

A receipt checks binding and declared review, not the truth of a remote page.
Legacy observations remain available; no identity is inferred from a name or package.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit
import re

from .models import fingerprint

VERSION = 1
STORES = {"bazaar": "cafebazaar.ir", "myket": "myket.ir"}
PRODUCT_KINDS = {"review", "question", "feature", "price", "purchase"}
METHODS = {"official_identity", "direct_test", "independent_document"}
SECTIONS = {
    "decision_brief", "competitors", "competitive_actions", "feature_parity", "strength", "weakness", "gap",
    "price", "growth", "features", "mvp", "ux_flows", "engineering", "business_assumptions", "economics",
    "risks", "commercial_plan", "innovation_portfolio", "gate", "profile_details", "delivery_plan",
    "validation_plan", "research_context", "clusters", "opportunities", "criteria", "claims",
}
KINDS = {"observation", "feature_declared", "feature_tested", "feature_absent", "review_report", "listed_price",
         "payment", "counter_change", "market_share", "sales", "causal_inference", "hypothesis", "requirement", "design", "scenario"}


def public_url(value):
    try:
        u = urlsplit(value)
        return bool(u.scheme in {"http", "https"} and u.hostname and u.port in (None,80,443) and not u.username and not u.password
                    and not u.fragment and not any(x in u.query.lower() for x in ("token=", "secret=", "password=", "key=")))
    except (ValueError, TypeError, AttributeError):
        return False


def date_ok(value):
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.tzinfo is not None and d.utcoffset() is not None
    except (ValueError, TypeError, AttributeError):
        return False


def text(value):
    return isinstance(value, str) and bool(value.strip())


def locator(row):
    return (row.get("market"), row.get("source"), row.get("scope"), row.get("url"))


def exact_listing(source, scope, url):
    if not public_url(url):
        return False
    u = urlsplit(url)
    if source in STORES:
        return (u.scheme == "https" and u.hostname == STORES[source] and u.port in (None, 443)
                and u.path.rstrip("/") == "/app/" + str(scope) and not u.query
                and bool(re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+", str(scope))))
    return False  # unknown storefronts need a reviewed exact locator, not a guessed parser


def identity_audit(rows, registry=None, *, metadata_only=False, duplicate_audit=None):
    """Registry v1 binds exact records to independently documented identity receipts.

    Product key is derived from platform/package/publisher; listing keys include market/store.
    Same package with conflicting publishers is not merged. No raw record is deleted.
    """
    rows = list(rows)
    idx = {r.get("evidence_id", r.get("id")): r for r in rows if isinstance(r, dict)}
    if len(idx) != len(rows) or None in idx:
        raise ValueError("identity audit requires unique record IDs")
    registry = {"schema_version": 1, "identities": []} if registry is None else registry
    if not isinstance(registry, dict) or type(registry.get("schema_version")) is not int or registry["schema_version"] != 1 or not isinstance(registry.get("identities"), list):
        raise ValueError("identity registry schema 1 required")
    entries = defaultdict(list)
    issues = []
    for entry in registry["identities"]:
        if not isinstance(entry, dict) or not text(entry.get("evidence_id")) or entry["evidence_id"] not in idx:
            raise ValueError("identity registry references unknown evidence")
        entries[entry["evidence_id"]].append(entry)
    results = {}
    changed_duplicates={d['kept'] for d in (duplicate_audit or {}).get('duplicates',[]) if d.get('content_changed')}
    from evidence import validate
    for eid, row in idx.items():
        reasons = []
        if not metadata_only and validate(row): reasons.append("invalid_evidence_contract")
        if eid in changed_duplicates: reasons.append("conflicting_duplicate_record")
        market, source, scope, url = locator(row)
        is_product = row.get("kind") in PRODUCT_KINDS
        if not public_url(url): reasons.append("missing_or_unsafe_public_url")
        if not date_ok(row.get("observed_at")): reasons.append("missing_or_invalid_observation_time")
        if row.get("published_at") is not None and not date_ok(row.get("published_at")): reasons.append("publication_time_unverified")
        if date_ok(row.get("published_at")) and date_ok(row.get("observed_at")) and datetime.fromisoformat(row["published_at"].replace("Z", "+00:00")) > datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00")):
            reasons.append("publication_after_observation")
        if row.get("dataset") != "real": reasons.append("synthetic_or_dataset_unverified")
        if metadata_only: reasons.append("raw_record_unavailable")
        if row.get("authenticity") in {"suspected", "fabricated", "unknown"}: reasons.append("authenticity_requires_review")
        if is_product and source in STORES and not exact_listing(source, scope, url): reasons.append("storefront_package_url_mismatch")
        candidates = entries[eid]
        record = candidates[0] if len(candidates) == 1 else {}
        if len(candidates) > 1: reasons.append("conflicting_identity_reviews")
        elif not candidates: reasons.append("independent_identity_receipt_missing")
        canonical = None
        listing = fingerprint([market, source, scope, url])[:24] if all(text(v) for v in (market, source, scope, url)) and public_url(url) else None
        if record:
            expected = {"market": market, "storefront": source, "scope": scope, "url": url, "observed_at": row.get("observed_at"), "record_sha256": fingerprint(row)}
            if any(record.get(k) != v for k, v in expected.items()): reasons.append("identity_record_binding_mismatch")
            for field in ("platform", "publisher", "reviewer", "rationale", "authority_url", "reviewed_at", "method"):
                if not text(record.get(field)): reasons.append("missing_" + field)
            if record.get("method") not in METHODS or record.get("review_status") != "confirmed": reasons.append("identity_not_confirmed_by_review")
            if not public_url(record.get("authority_url")) or record.get("authority_url") == url: reasons.append("independent_authority_missing")
            authority=idx.get(record.get("authority_evidence_id")) if isinstance(record.get("authority_evidence_id"),str) else None
            if (not authority or record.get("authority_evidence_id")==eid or authority.get("dataset")!="real"
                    or authority.get("market")!=market or authority.get("url")!=record.get("authority_url")
                    or record.get("authority_sha256")!=fingerprint(authority) or not date_ok(authority.get("observed_at"))
                    or validate(authority) or authority.get("kind")!="feature" or authority.get("verification")!="identity_document"
                    or authority.get("scope")!=scope or authority.get("package")!=record.get("package")
                    or authority.get("platform")!=record.get("platform") or authority.get("publisher")!=record.get("publisher")
                    or not isinstance(authority.get("listing_urls"),list) or url not in authority["listing_urls"]
                    or authority.get("authenticity") in {"suspected","fabricated","unknown"}):
                reasons.append("authority_record_missing_or_mismatched")
            elif date_ok(record.get("reviewed_at")) and datetime.fromisoformat(authority["observed_at"].replace("Z", "+00:00"))>datetime.fromisoformat(record["reviewed_at"].replace("Z", "+00:00")):
                reasons.append("authority_observed_after_review")
            if not date_ok(record.get("reviewed_at")): reasons.append("invalid_review_time")
            elif date_ok(row.get("observed_at")) and datetime.fromisoformat(record["reviewed_at"].replace("Z", "+00:00")) < datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00")): reasons.append("review_precedes_observation")
            if record.get("version") != row.get("version"): reasons.append("version_binding_mismatch")
            if is_product:
                if not text(record.get("package")) or (source in STORES and (record.get("package") != scope or record.get("platform") != "android")): reasons.append("package_or_platform_mismatch")
                if text(record.get("publisher")) and public_url(record.get("authority_url")):
                    host = urlsplit(record["authority_url"]).hostname
                    if host != record["publisher"].lower() and not host.endswith("." + record["publisher"].lower()): reasons.append("authority_publisher_mismatch")
                if not reasons:
                    canonical = "product:" + fingerprint([record["platform"], record["package"], record["publisher"].lower()])[:32]
                    if record.get("canonical_id") not in (None, canonical):
                        reasons.append("canonical_id_mismatch"); canonical = None
        results[eid] = {"evidence_id": eid, "identity_status": "review_attested" if not reasons else "unverified",
                        "canonical_id": canonical, "listing_id": listing, "platform": record.get("platform") or ("android" if source in STORES else None),
                        "storefront": source, "package": record.get("package") or (scope if source in STORES else None), "scope": scope,
                        "market": market, "publisher": record.get("publisher"), "url": url if public_url(url) else None,
                        "version": row.get("version"), "observed_at": row.get("observed_at"), "published_at": row.get("published_at"),
                        "kind": row.get("kind"), "dataset": row.get("dataset"), "record_sha256": fingerprint(row),
                        "independent_source": urlsplit(url).hostname if not reasons and public_url(url) else None,
                        "review_receipt": {k: (record.get(k) if k != "authority_url" or public_url(record.get(k)) else None) for k in ("method", "reviewer", "rationale", "authority_url", "authority_evidence_id", "authority_sha256", "reviewed_at", "review_status")} if record else None,
                        "reasons": sorted(set(reasons)), "eligible": not reasons}
    by_listing = defaultdict(list)
    for result in results.values():
        if result["listing_id"] and result["canonical_id"]: by_listing[result["listing_id"]].append(result)
    for group in by_listing.values():
        if len({r["canonical_id"] for r in group}) > 1:
            for r in group:
                r.update(identity_status="unverified", canonical_id=None, eligible=False, independent_source=None)
                r["reasons"].append("conflicting_publisher_for_listing")
    # Identical/reposted review text is not a second independent record.
    by_text = defaultdict(list)
    for eid, row in idx.items():
        if text(row.get("text")) and row.get("kind") == "review":
            by_text[(row.get("market"), " ".join(row["text"].split()).casefold())].append(eid)
    for ids in by_text.values():
        if len(ids) > 1:
            for eid in ids:
                results[eid]["reasons"].append("possible_repost_or_duplicate_review")
                results[eid]["eligible"] = False
    for eid, result in results.items():
        for code in result["reasons"]: issues.append({"evidence_id": eid, "code": code})
    return {"schema_version": VERSION, "status": "review_required", "metadata_only": metadata_only,
            "records": results, "issues": issues, "record_count": len(results),
            "eligible_record_count": sum(r["eligible"] for r in results.values()),
            "verified_product_count": len({r["canonical_id"] for r in results.values() if r["eligible"] and r["canonical_id"]}),
            "limitations": ["Review attestations are supplied by the host; no live truth, review authenticity or human accuracy is independently established.",
                            "Listing/product/source/review are distinct. Product identity does not establish independent purchasers."]}


def support(audit, ids):
    if not isinstance(ids, (tuple,list,set)) or any(not isinstance(i,str) for i in ids):
        raise ValueError("evidence IDs must be strings")
    ids = list(dict.fromkeys(ids))
    records = audit["records"]
    eligible = [i for i in ids if i in records and records[i]["eligible"]]
    return {"reported_ids": ids, "eligible_ids": eligible, "unknown_ids": [i for i in ids if i not in eligible],
            "canonical_product_count": len({records[i]["canonical_id"] for i in eligible if records[i]["canonical_id"]}),
            "independent_source_count": len({records[i]["independent_source"] for i in eligible if records[i]["independent_source"]}),
            "actor_independence": "unknown"}


def claim_audit(rows, document, identities=None):
    """Typed claim ledger with exact references, evidence kind, version and review binding.

    Does not interpret arbitrary prose. Absolute market/sales claims are unsupported by this ledger.
    """
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int or document["schema_version"] != 1 or not isinstance(document.get("claims"), list):
        raise ValueError("credibility claim schema 1 required")
    identities = identity_audit(rows, document.get("identity_registry")) if identities is None else identities
    idx = {r["evidence_id"]: r for r in rows}; seen = set(); output = []
    for c in document["claims"]:
        if not isinstance(c, dict) or not text(c.get("id")) or c["id"] in seen or c.get("section") not in SECTIONS or c.get("kind") not in KINDS or not text(c.get("statement")):
            raise ValueError("invalid or duplicate credibility claim")
        seen.add(c["id"]); reasons = []
        refs = c.get("evidence_ids", []); counters = c.get("counter_evidence_ids", [])
        for v in (refs, counters):
            if not isinstance(v, list) or any(not isinstance(i, str) or i not in idx for i in v) or len(v) != len(set(v)):
                raise ValueError("fabricated or duplicate credibility reference")
        if set(refs) & set(counters): reasons.append("support_counter_overlap")
        if any(idx[i].get("market") != c.get("market") or idx[i].get("dataset") != "real" for i in refs+counters): reasons.append("cross_cohort_or_synthetic")
        s = support(identities, refs); k = c["kind"]
        if not text(c.get("coverage_limit")): reasons.append("coverage_limit_missing")
        if not text(c.get("counter_search")) or c.get("counter_search_status") not in {"found","none_in_sample"}: reasons.append("counter_search_missing")
        if bool(counters)!=(c.get("counter_search_status")=="found"): reasons.append("counter_search_inconsistent")
        resolutions=c.get("counter_resolution",{})
        if counters and (not isinstance(resolutions,dict) or set(resolutions)!=set(counters) or any(not isinstance(v,dict) or v.get("effect") not in {"narrowed_statement","different_version","different_facet"} or not text(v.get("rationale")) for v in resolutions.values())): reasons.append("counter_evidence_requires_resolution")
        if counters and support(identities,counters)["unknown_ids"]: reasons.append("counter_identity_or_content_unverified")
        if c.get("record_hashes")!={i:fingerprint(idx[i]) for i in sorted(set(refs+counters))}: reasons.append("claim_record_hash_mismatch")
        if not refs or s["unknown_ids"]: reasons.append("support_unverified")
        if k in {"feature_declared", "feature_tested", "feature_absent", "review_report", "listed_price"}:
            if not text(c.get("target_version")) or any(idx[i].get("version") != c.get("target_version") for i in refs): reasons.append("version_unknown_or_incompatible")
            if s["canonical_product_count"] != 1: reasons.append("product_scope_unverified_or_mixed")
        if k == "feature_declared" and any(idx[i].get("kind") != "feature" or idx[i].get("verification") != "official_claim" for i in refs): reasons.append("official_feature_evidence_required")
        if k == "review_report" and any(idx[i].get("version_origin")!="review_metadata" or not date_ok(idx[i].get("published_at")) for i in refs): reasons.append("review_subject_version_or_date_unknown")
        if k in {"feature_tested", "feature_absent", "causal_inference"} and (any(idx[i].get("kind") != "feature" or idx[i].get("verification") != "direct_test" or idx[i].get("test_scope")!=c.get("test_scope") or idx[i].get("test_result")!=("not_observed" if k=="feature_absent" else "observed") for i in refs) or not text(c.get("test_scope"))): reasons.append("bounded_direct_test_required")
        if k == "causal_inference": reasons.append("causal_attribution_requires_controlled_comparison")
        if k == "listed_price" and (type(c.get("value")) not in (int,float) or not text(c.get("currency")) or any(idx[i].get("kind") != "price" or idx[i].get("amount_min") != c.get("value") or idx[i].get("currency") != c.get("currency") for i in refs)): reasons.append("dated_price_record_required")
        if k == "payment" and any(idx[i].get("kind") != "purchase" or (idx[i].get("payment_level") or 0) < 4 or idx[i].get("verification") not in {"documented_purchase","transaction_receipt"} or (c.get("value") is not None and (idx[i].get("amount_min")!=c.get("value") or idx[i].get("currency")!=c.get("currency"))) for i in refs): reasons.append("documented_payment_required")
        if k in {"sales", "market_share", "counter_change"}: reasons.append("requires_separate_population_or_snapshot_contract")
        if k == "review_report" and any(idx[i].get("kind") != "review" for i in refs): reasons.append("review_evidence_required")
        statement = c["statement"].casefold()
        if re.search(r"\b(?:all users|always|never|guaranteed|no competitor|every competitor|market share|sales proved|100% of users)\b|تمام کاربران|همه کاربران|هیچ رقیب|تضمین سود|سهم قطعی بازار|فروش قطعی", statement):
            reasons.append("absolute_or_population_assertion_requires_review")
        if k == "feature_absent": reasons.append("absence_limited_to_test_scope_not_universal")
        if k == "observation" and c.get("observation_scope") not in {"selected_sample","historical_record"}: reasons.append("observation_scope_missing")
        reviewer = c.get("review") or {}
        if not isinstance(reviewer, dict) or reviewer.get("status") != "supports" or not text(reviewer.get("reviewer")) or reviewer.get("reviewer") == c.get("author") or not text(c.get("author")) or not text(reviewer.get("rationale")) or not date_ok(reviewer.get("reviewed_at")) or reviewer.get("claim_sha256") != fingerprint({a:b for a,b in c.items() if a != "review"}): reasons.append("independent_semantic_review_missing_or_unbound")
        if isinstance(reviewer,dict) and date_ok(reviewer.get("reviewed_at")) and any(date_ok(idx[i].get("observed_at")) and datetime.fromisoformat(idx[i]["observed_at"].replace("Z", "+00:00"))>datetime.fromisoformat(reviewer["reviewed_at"].replace("Z", "+00:00")) for i in refs+counters): reasons.append("semantic_review_precedes_evidence")
        if k in {"hypothesis", "requirement", "design", "scenario"}: status = "proposal_only"
        else: status = "review_attested_observation" if not reasons else "unverified"
        output.append({"id":c["id"], "section":c["section"], "kind":k,"statement":c["statement"], "status":status,
                       "support":s,"counter":support(identities,counters),"reasons":sorted(set(reasons)), "claim_sha256":fingerprint(c),"target_id":c.get("target_id"),"target_sha256":c.get("target_sha256"),
                       "target_version":c.get("target_version"),"coverage_limit":c.get("coverage_limit"),"counter_search":c.get("counter_search"),"counter_resolution":resolutions,
                       "review_receipt":reviewer if isinstance(reviewer,dict) else None,"confidence":"review_attested_not_human_verified" if status=="review_attested_observation" else "unknown"})
    return {"schema_version":VERSION, "status":"review_required", "claims":output, "identities":identities,
            "section_coverage":{s:sum(c["section"]==s for c in output) for s in sorted(SECTIONS)},
            "limitations":["Typed checks and review receipts do not establish human semantic accuracy."]}


def section_receipt(audit, name, ids=(), counters=(), *, proposal=False):
    return {"section": name, "status":"proposal_only" if proposal else "review_required", "support":support(audit, ids),
            "counter":support(audit,counters), "coverage_limit":"selected records only; no population inference",
            "semantic_status":"not_verified"}


def linked_review(ledger, section, target, ids, *, kinds=None):
    """Match the exact target object, not merely its ID or another section's receipt."""
    return [c for c in (ledger or {}).get("claims", [])
            if c["section"] == section and c.get("target_id") == target.get("id")
            and c.get("target_sha256") == fingerprint(target)
            and c["status"] == "review_attested_observation"
            and set(c["support"]["eligible_ids"]) == set(ids)
            and (kinds is None or c["kind"] in kinds)]


def protect_dossier(result, audit, ledger=None, original_proposal=None):
    """Apply to a fresh validated dossier or a historical output (metadata-only mode).
    Historical inputs remain untouched. Preserve assertions as reported, not facts.
    """
    r = deepcopy(result); real = r.get("dataset") == "real" or audit.get("metadata_only")
    def target(section,item):
        return next((x for x in (original_proposal or {}).get(section,[]) if x.get("id")==item["id"]),item)
    receipts = []; d = r["decision_brief"]
    receipts.append(section_receipt(audit,"decision_brief",d.get("evidence_ids",[]),d.get("counter_evidence_ids",[])))
    features = r["features"]
    for f in features:
        s = section_receipt(audit,"features/"+f["id"],f.get("evidence_ids",[]),proposal=f.get("basis") != "evidence_backed")
        linked = linked_review(ledger,"features",target("features",f),f.get("evidence_ids",[]),kinds={"review_report","observation","feature_declared","feature_tested"})
        s["target_sha256"]=fingerprint(target("features",f));s["review_claim_ids"]=[c["id"] for c in linked]
        f["credibility"] = s; receipts.append(s)
        if real and f.get("basis") == "evidence_backed" and not linked:
            # Identity alone is not semantic entailment or a current-version feature test.
            f["reported_basis"] = f["basis"]; f["reported_phase"] = f["phase"]; f["reported_intent"] = f.get("intent")
            f["basis"] = "hypothesis"; f["intent"] = "experiment"
            if f["phase"] != "exclude": f["phase"] = "validate"
            f["credibility"]["status"] = "proposal_only"
    if real:
        for f in features:
            if f["phase"] != "exclude":
                f.setdefault("reported_phase",f["phase"]); f["phase"] = "validate"
        r["innovation_portfolio"]["evidence_backed"] = [f["id"] for f in features if f["basis"]=="evidence_backed"]
        r["innovation_portfolio"]["demoted_evidence_hypotheses"] = [f["id"] for f in features if f.get("reported_basis") == "evidence_backed"]
    frefs = {f["id"]:f.get("evidence_ids",[]) for f in features}
    for a in r.get("competitive_actions",[]):
        linked=linked_review(ledger,"competitive_actions",target("competitive_actions",a),a.get("evidence_ids",[]),kinds={"review_report","feature_declared","feature_tested","observation"})
        a["credibility"] = section_receipt(audit,"competitive_actions/"+a["id"],a.get("evidence_ids",[])); receipts.append(a["credibility"])
        a["credibility"]["target_sha256"]=fingerprint(target("competitive_actions",{k:v for k,v in a.items() if k!="credibility"}));a["credibility"]["review_claim_ids"]=[c["id"] for c in linked]
        if real and (not linked or a["kind"]=="gap"):
            a["reported_confidence"] = a["confidence"]; a["confidence"] = "unknown"
    for a in r.get("business_assumptions",[]):
        a["credibility"] = section_receipt(audit,"business_assumptions/"+a["id"],a.get("evidence_ids",[]),proposal=a.get("status") != "observed"); receipts.append(a["credibility"])
        linked=linked_review(ledger,"business_assumptions",target("business_assumptions",{k:v for k,v in a.items() if k!="credibility"}),a.get("evidence_ids",[]),kinds={"listed_price","payment"})
        a["credibility"]["target_sha256"]=fingerprint(target("business_assumptions",{k:v for k,v in a.items() if k!="credibility"}));a["credibility"]["review_claim_ids"]=[c["id"] for c in linked]
        if real and a.get("status") == "observed" and not linked:
            a["reported_observation"] = {k:a.get(k) for k in ("status","value","unit")}; a.update(status="unknown",value=None,unit=None)
    for name in ("ux_flows","delivery_plan","validation_plan","risks"):
        for item in r.get(name,[]):
            ids = [i for f in item.get("feature_ids",[]) for i in frefs.get(f,[])]
            rec = section_receipt(audit,name+"/"+item["id"],ids,proposal=True); receipts.append(rec); item["credibility"] = rec
            if real and name == "delivery_plan" and item.get("phase") != "exclude": item["reported_phase"] = item["phase"]; item["phase"] = "validate"
    for name in ("engineering","commercial_plan","profile_details","innovation_portfolio","research_context","gate"):
        target=r.get(name,{})
        receipt=section_receipt(audit,name,proposal=name not in {"research_context","gate"})
        receipt["target_sha256"]=fingerprint(target);receipts.append(receipt)
    for name in ("competitors","feature_parity","strength","weakness","gap","price","growth","mvp","economics"):
        related = ([a for a in r.get("competitive_actions",[]) if a.get("kind")==name] if name in {"strength","weakness","gap"} else r.get("business_assumptions",[]) if name=="price" else features if name=="mvp" else [])
        refs=[i for a in related for i in a.get("evidence_ids",[])]
        receipts.append(section_receipt(audit,name,refs,proposal=name in {"mvp","economics"}))
    context = r.get("research_context",{})
    if real:
        for name in ("scorecard","competition","competitor_matrix"):
            if context.get(name) is not None: context["reported_"+name] = context[name]; context[name] = None
        if context.get("opportunity"):
            o=context["opportunity"]; o["reported_support_product_scopes"]=o.get("support_product_scopes"); o["support_product_scopes"]=0
        if r["gate"].get("research_tier") == "deeper_validation_candidate": r["gate"]["research_tier"]="insufficient_evidence"
    if r["gate"].get("status") == "structurally_checked": r["gate"]["status"]="review_required"
    r["gate"]["credibility_status"]="review_required"; r["gate"]["implementation_authorized"]=False
    if r["gate"]["decision_proposed"] not in {"SKIP","PIVOT"}: r["gate"]["decision_proposed"]="VALIDATE"
    r["credibility"] = {"schema_version":VERSION,"identity":audit,"sections":receipts,"status":"review_required",
                       "raw_replay":not audit["metadata_only"],"claim_ledger":ledger,"limitations":["Free text in every section is a reported assertion or proposed design, not a verified fact. Identity does not establish entailment."]}
    for ref in r.get("source_registry",[]):
        info=audit["records"].get(ref["id"],{}); ref["identity_status"]=info.get("identity_status","unverified"); ref["canonical_id"]=info.get("canonical_id"); ref["eligible_for_independent_support"]=info.get("eligible",False)
    r["coverage"]["feature_phases"]=dict(Counter(f["phase"] for f in features)); r["coverage"]["assumption_statuses"]=dict(Counter(a["status"] for a in r.get("business_assumptions",[])))
    validated_feature_ids={f for v in r.get("validation_plan",[]) for f in v.get("feature_ids",[])}
    for f in features:
        if f.get("reported_basis")=="evidence_backed" and f["id"] not in validated_feature_ids:
            r["warnings"].append("demoted_hypothesis_requires_linked_experiment:"+f["id"])
    r["warnings"].append("v1_4_semantic_review_required; legacy assertions not independently verified")
    return r


def archive_review(result):
    """Metadata-only audit of a saved dossier. Cannot reconstitute missing raw reviews."""
    rows=[{**r,"evidence_id":r["id"],"market":result["market"],"dataset":result["dataset"]} for r in result["source_registry"]]
    return protect_dossier(result,identity_audit(rows,metadata_only=True))


def protect_matrix(matrix, rows=(), registry=None, ledger=None):
    """Verified matrix counts canonical products, not listing rows; unknown is not absent.

    The legacy matrix supplies candidate observations, not a verified product census.
    """
    r=deepcopy(matrix); ids=identity_audit(rows,registry)
    competitors={c["id"]:c for c in r["competitors"]}
    product_keys={}
    for cid,c in competitors.items():
        matched=[x for x in ids["records"].values() if x["eligible"] and x["canonical_id"] and x["url"]==c["url"] and x["market"]==c["market"]]
        keys={x["canonical_id"] for x in matched}
        product_keys[cid]=next(iter(keys)) if len(keys)==1 else "unknown-listing:"+fingerprint([c["market"],c["url"]])[:24]
        c["identity_status"]="review_attested" if len(keys)==1 else "unverified"
        c["canonical_id"]=next(iter(keys)) if len(keys)==1 else None
    for f in r["features"]:
        old={k:f.get(k) for k in ("counts","coverage","present_share_all","present_share_known","table_stakes_candidate")}
        groups=defaultdict(list)
        for cid,cell in f["cells"].items():
            target={"id":f["id"]+":"+cid,"cell":cell,"competitor":{k:v for k,v in competitors[cid].items() if k not in {"canonical_id","identity_status"}}}
            links=cell.get("evidence_ids",[])
            valid=linked_review(ledger,"feature_parity",target,links,kinds={"feature_declared","feature_tested"})
            valid=[c for c in valid if text(cell.get("version")) and cell["version"]==c.get("target_version") and all(ids["records"].get(i,{}).get("canonical_id")==competitors[cid]["canonical_id"] and competitors[cid]["canonical_id"] and ids["records"][i]["url"]==competitors[cid]["url"] for i in links)]
            # Presence reported by an official source differs from a performed test.
            status=cell["status"] if valid and cell["status"] in {"present","partial"} and ((cell.get("verification")=="official_claim" and all(c["kind"]=="feature_declared" for c in valid)) or (cell.get("verification")=="direct_test" and all(c["kind"]=="feature_tested" for c in valid))) else "unknown"
            cell["reported_status"]=cell["status"];cell["status"]=status;cell["review_claim_ids"]=[c["id"] for c in valid]
            groups[product_keys[cid]].append((status,cell.get("version")))
        counts=Counter()
        for statuses in groups.values():
            known={x[0] for x in statuses};versions={x[1] for x in statuses}
            counts[next(iter(known)) if len(known)==1 and len(versions)==1 else "unknown"]+=1
        n=len(groups);known=n-counts["unknown"]
        # Unverified listings remain in denominator; cannot manufacture a base feature by discarding them.
        f.update(reported_metrics=old,counts={k:counts[k] for k in ("present","partial","absent","unknown")},coverage=known/n,
                 present_share_all=counts["present"]/n,present_share_known=counts["present"]/known if known else None,
                 table_stakes_candidate=n>=3 and known/n>=.8 and counts["present"]/n>=.7 and all(c["identity_status"]=="review_attested" for c in competitors.values()),
                 product_group_count=n,verified_canonical_product_count=len({c["canonical_id"] for c in competitors.values() if c["canonical_id"]}),unverified_listing_count=sum(c["identity_status"]=="unverified" for c in competitors.values()),semantic_status="review_required")
    r["credibility"]={"schema_version":1,"identity":ids,"status":"review_required","note":"Unknown listings are not verified independent products. Official declarations are not functional tests."}
    return r


def qualify_scores(card, identities, ledger=None):
    """Unreviewed scores are reported hypotheses, not authoritative estimates."""
    from .analysis import WEIGHTS
    r=deepcopy(card);coverage=0;low=0
    for name,c in r["criteria"].items():
        refs=c.get("evidence_ids",[])
        target={"id":name,**c}
        s=support(identities,refs);c["credibility"]=s
        linked=linked_review(ledger,"criteria",target,refs,kinds={"observation","payment","review_report"})
        if name=="payments": linked=[x for x in linked if x["kind"]=="payment"]
        if c.get("score") is not None and (not linked or not s["eligible_ids"] or s["unknown_ids"]):
            c["reported_score"]=c["score"];c["score"]=None
        if c.get("score") is not None:coverage+=WEIGHTS[name];low+=c["score"]*WEIGHTS[name]/100
    r.update(reported_score=card["score"],reported_coverage_percent=card["coverage_percent"],score=round(low,3) if coverage==100 else None,coverage_percent=coverage,score_range=[round(low,3),round(low+(100-coverage)/10,3)])
    for gate in r["gates"].values():
        gate["reported_status"]=gate["status"];gate["status"]="unknown"
    r["reported_verdict"]=r["verdict"];r["verdict"]=r["verdict"] if r["verdict"] in {"SKIP","PIVOT"} else "VALIDATE";r["credibility_status"]="review_required"
    return r


def qualify_competition(report, identities, ledger=None):
    """Keep reported six-axis judgments and suppress unsupported authoritative scores."""
    from .product import COMPETITION_WEIGHTS
    r=deepcopy(report);total=coverage=0
    for axis,c in r["criteria"].items():
        refs=c.get("evidence_ids",[])
        linked=linked_review(ledger,"competitors",{"id":axis,**c},refs,kinds={"observation","review_report"})
        s=support(identities,refs);c["credibility"]=s
        if c.get("score") is not None and (not linked or not s["eligible_ids"] or s["unknown_ids"]):
            c["reported_score"]=c["score"];c["score"]=None
        if c.get("score") is not None:
            coverage+=COMPETITION_WEIGHTS[axis];total+=COMPETITION_WEIGHTS[axis]*c["score"]
    r.update(reported_coverage_weight_percent=report["coverage_weight_percent"],reported_score_if_complete=report["score_if_complete"],
             coverage_weight_percent=coverage,score_if_complete=total/10 if coverage==100 else None,
             possible_range=[total/10,total/10+100-coverage],credibility_status="review_required")
    return r
