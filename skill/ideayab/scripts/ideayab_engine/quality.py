"""Offline claim-ledger QA. Structural checks are not semantic verification."""
from . import secure_io as sio
import argparse
import json
from collections import Counter
from pathlib import Path

from evidence import audit, read_rows
from .analysis import LABELS, SENTIMENTS, annotation_map, unique_rows

CLAIM_TYPES = {
    "observed_count", "label_frequency", "sentiment_frequency",
    "confirmed_purchase", "qualitative", "hypothesis",
}
STATUSES = {"known", "unknown", "hypothesis"}
COUNTER_SEARCH = {"found", "not_found", "not_reviewed"}
FILTERS = {"source", "scope", "kind"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}: nonempty string required")
    return value


def _ids(value, field):
    if not isinstance(value, list) or any(not isinstance(i, str) or not i.strip() for i in value):
        raise ValueError(f"{field}: list of evidence IDs required")
    if len(set(value)) != len(value):
        raise ValueError(f"{field}: duplicate evidence IDs")
    return set(value)


def quality_audit(rows, annotations, claims_document):
    """Audit the ledger and claims against a single declared sample cohort.

    Invalid input schemas raise ValueError; valid but unsupported or
    contradictory claims return blocking issues with a claim ID. No model or
    network calls, and no source review text is returned.
    """
    if not isinstance(rows, list) or not isinstance(annotations, list):
        raise ValueError("evidence and annotations must be lists")
    ledger = audit(rows)
    if ledger["rejected"]:
        raise ValueError(f"invalid evidence on {len(ledger['rejected'])} row(s)")
    rows = unique_rows(rows)
    mapped = annotation_map(rows, annotations)
    if (not isinstance(claims_document, dict)
            or type(claims_document.get("schema_version")) is not int
            or claims_document["schema_version"] != 1):
        raise ValueError("claim ledger schema_version must be 1")
    market = _text(claims_document.get("market"), "market")
    dataset = claims_document.get("dataset")
    if dataset not in ("real", "synthetic"):
        raise ValueError("dataset must be real or synthetic")
    _text(claims_document.get("sampling_limit"), "sampling_limit")
    claims = claims_document.get("claims")
    if not isinstance(claims, list) or not claims:
        raise ValueError("nonempty claims list required")
    cohort = [r for r in rows if r["market"] == market and r["dataset"] == dataset]
    cohort_ids = {r["evidence_id"] for r in cohort}
    issues = []
    results = []

    def issue(code, severity, claim_id=None):
        issues.append({"code": code, "severity": severity, "claim_id": claim_id})

    if not cohort:
        issue("empty_cohort", "warning")
    if ledger["duplicates"]:
        issue("deduplicated_rows", "warning")
    if any(not r.get("actor_key") for r in cohort):
        issue("actor_independence_unknown", "warning")
    if dataset == "synthetic":
        issue("synthetic_sample_not_real_market", "warning")

    ids = set()
    for c in claims:
        if not isinstance(c, dict):
            raise ValueError("claim must be an object")
        cid = _text(c.get("id"), "claim ID")
        if cid in ids:
            raise ValueError("duplicate claim ID")
        ids.add(cid)
        _text(c.get("statement"), f"{cid}.statement")
        typ, status = c.get("claim_type"), c.get("status")
        if not isinstance(typ, str) or not isinstance(status, str) or status not in STATUSES:
            raise ValueError(f"{cid}: invalid claim type/status")
        if typ not in CLAIM_TYPES:
            issue("unsupported_claim_type", "block", cid)
        filters = c.get("filters", {})
        if not isinstance(filters, dict) or set(filters) - FILTERS:
            raise ValueError(f"{cid}: filters must be source, scope, kind")
        for field, values in filters.items():
            _ids(values, f"{cid}.{field}")
            if not values:
                raise ValueError(f"{cid}: empty filter {field}")
        relevant = [r for r in cohort if all(r[k] in values for k, values in filters.items())]
        relevant_ids = {r["evidence_id"] for r in relevant}
        annot_ids = relevant_ids & mapped.keys()
        polarity = Counter(mapped[i]["sentiment"] for i in annot_ids)
        coverage = len(annot_ids) / len(relevant) if relevant else None
        support = _ids(c.get("evidence_ids", []), f"{cid}.evidence_ids")
        counter = _ids(c.get("counter_evidence_ids", []), f"{cid}.counter_evidence_ids")
        if (support | counter) - cohort_ids:
            issue("unverified_or_cross_cohort_reference", "block", cid)
        elif (support | counter) - relevant_ids:
            issue("reference_outside_claim_scope", "block", cid)
        if support & counter:
            issue("overlapping_support_and_counter", "block", cid)
        search = c.get("counter_search", "not_reviewed")
        if not isinstance(search, str) or search not in COUNTER_SEARCH:
            raise ValueError(f"{cid}: invalid counter search status")
        if search == "found" and not counter or search != "found" and counter:
            issue("counter_search_inconsistent", "block", cid)
        if search != "not_reviewed":
            _text(c.get("counter_search_rationale"), f"{cid}.counter_search_rationale")
        if status != "known":
            _text(c.get("uncertainty"), f"{cid}.uncertainty")
            if c.get("numerator") is not None or c.get("denominator") is not None:
                issue("unknown_claim_has_asserted_numbers", "block", cid)
        elif typ != "hypothesis":
            if search == "not_reviewed":
                issue("counter_search_not_documented", "block", cid)
            if not support and typ in ("qualitative", "confirmed_purchase"):
                issue("missing_support", "block", cid)
            if not relevant:
                issue("known_claim_empty_sample", "block", cid)
        if typ == "hypothesis" and status == "known":
            issue("hypothesis_asserted_as_fact", "block", cid)

        computed = None
        if status == "known" and typ in ("observed_count", "label_frequency", "sentiment_frequency"):
            if c.get("population") != "sample":
                issue("population_not_sample", "block", cid)
            if typ == "observed_count":
                expected, denominator = relevant_ids, len(relevant)
            else:
                value = c.get("value")
                if not isinstance(value, str) or value not in (LABELS if typ == "label_frequency" else SENTIMENTS):
                    raise ValueError(f"{cid}: invalid label/sentiment")
                expected = {i for i in annot_ids if (value in mapped[i]["labels"] if typ == "label_frequency" else value == mapped[i]["sentiment"])}
                denominator = len(annot_ids)
                if coverage != 1:
                    issue("annotation_coverage_incomplete", "warning", cid)
            computed = {"numerator": len(expected), "denominator": denominator,
                        "fraction": len(expected)/denominator if denominator else None}
            if denominator == 0:
                issue("zero_denominator", "block", cid)
            if (type(c.get("numerator")) is not int or c["numerator"] != len(expected)
                    or type(c.get("denominator")) is not int or c["denominator"] != denominator):
                issue("sample_count_mismatch", "block", cid)
            if support != expected:
                issue("count_reference_set_mismatch", "block", cid)
        elif status == "known" and typ == "confirmed_purchase":
            eligible = {r["evidence_id"] for r in relevant if r["dataset"] == "real"
                        and r["kind"] == "purchase" and (r.get("payment_level") or 0) >= 4}
            if not support or support - eligible:
                issue("purchase_without_documented_payment", "block", cid)
        elif status == "known" and typ == "qualitative":
            issue("semantic_review_required", "warning", cid)
            # A broad polarity contrast is only a review prompt, not proof of
            # contradiction on the same facet or claim.
            direction = c.get("target_sentiment")
            if direction is not None:
                if direction not in ("positive", "negative"):
                    raise ValueError(f"{cid}: invalid target sentiment")
                other = "negative" if direction == "positive" else "positive"
                candidates = {i for i in annot_ids if mapped[i]["sentiment"] in (other, "mixed")}
                if candidates - counter:
                    issue("opposing_or_mixed_sentiment_review_candidates", "warning", cid)
            if coverage != 1:
                issue("annotation_coverage_incomplete", "warning", cid)
        if counter:
            issue("counter_evidence_requires_interpretation", "warning", cid)
        if polarity["mixed"]:
            issue("mixed_sentiment_present", "warning", cid)
        if polarity["unknown"]:
            issue("unknown_sentiment_present", "warning", cid)
        if any(i not in mapped for i in (support | counter) & relevant_ids) and typ in (
            "qualitative", "label_frequency", "sentiment_frequency"
        ):
            issue("unannotated_claim_reference", "warning", cid)
        results.append({
            "id": cid, "claim_type": typ, "status_asserted": status,
            "sample_rows": len(relevant), "annotated_rows": len(annot_ids),
            "annotation_coverage": coverage, "sentiment_counts": dict(sorted(polarity.items())),
            "support_count": len(support), "counter_count": len(counter),
            "computed": computed, "semantic_status": "not_verified",
        })

    from .credibility import identity_audit, claim_audit, support
    identity = identity_audit(rows, claims_document.get("identity_registry"),duplicate_audit=ledger)
    typed = claim_audit(rows, claims_document["credibility_claims"], identity) if "credibility_claims" in claims_document else None
    original_by_id = {c["id"]:c for c in claims}
    for result in results:
        original = original_by_id[result["id"]]
        result["credibility_support"] = support(identity, original.get("evidence_ids",[]))
        result["credibility_counter"] = support(identity, original.get("counter_evidence_ids",[]))
        result["effective_status"] = ("sample_observation_only" if result["claim_type"] in {"observed_count","label_frequency","sentiment_frequency"} and result["computed"] is not None and not any(i["severity"]=="block" and i["claim_id"]==result["id"] for i in issues) else "unverified" if result["status_asserted"]=="known" else result["status_asserted"])
    annotated_count = len(cohort_ids & mapped.keys())
    return {
        "schema_version": 1,
        "status": "blocked" if any(i["severity"] == "block" for i in issues) else "review_required",
        "coverage": {"market": market, "dataset": dataset, "input_rows": ledger["input_rows"],
                     "deduplicated_rows": len(rows), "cohort_rows": len(cohort),
                     "annotated_rows": annotated_count,
                     "fraction": annotated_count / len(cohort) if cohort else None,
                     "distinct_source_scopes": len({(r["source"], r["scope"]) for r in cohort}),
                     "documented_actor_keys": len({r["actor_key"] for r in cohort if r.get("actor_key")})},
        "claims": results, "issues": issues, "identity": identity, "credibility_claims": typed,
        "limitations": [
            "Structural checks do not prove semantic truth or detect every hallucinated claim.",
            "All computed counts describe the selected sample, not the market or unique buyers.",
            "Counter search is a reported review step; completeness and relevance are not verified.",
            "Annotations are derived judgments, not verified evidence or human ground truth.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence")
    parser.add_argument("annotations")
    parser.add_argument("claims")
    parser.add_argument("--output")
    args = parser.parse_args()
    result = quality_audit(read_rows(args.evidence),
                           json.loads(Path(args.annotations).read_text(encoding="utf-8-sig")),
                           json.loads(Path(args.claims).read_text(encoding="utf-8-sig")))
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        sio.write(args.output,output)
    else:
        print(output, end="")
    return 2 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
