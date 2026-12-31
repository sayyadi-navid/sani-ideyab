"""Audit a proposed product blueprint against normalized evidence.

This validates references and structure, not the truth of an LLM's interpretation.
"""
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

PHASES = ("mvp", "next", "later", "exclude")
TYPES = {"preserve_strength", "fix_weakness", "unmet_need", "table_stakes", "experiment"}
ROLES = {"strength", "weakness", "request", "counter", "market_fact"}
EFFORTS = {"small", "medium", "large", "unknown"}

def required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}: nonempty text required")
    return value

def provenance(reference):
    """Check receipt syntax, not the truth of a source claim."""
    url = required_text(reference.get("url"), "source URL")
    parsed = urlsplit(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("public HTTP(S) source URL required")
    observed = required_text(reference.get("observed_at"), "observed_at")
    try:
        datetime.fromisoformat(observed.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("ISO observed_at required") from exc

def product_blueprint(rows, blueprint):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows or ())
    if not isinstance(blueprint, dict) or blueprint.get("schema_version") != 1:
        raise ValueError("blueprint schema_version must be 1")
    index = {r["evidence_id"]: r for r in rows}
    if len(index) != len(rows):
        raise ValueError("duplicate evidence ID")
    market = required_text(blueprint.get("market"), "market")
    dataset = blueprint.get("dataset")
    if dataset not in {"real", "synthetic"}:
        raise ValueError("dataset must be real or synthetic")
    for field in ("idea", "audience", "decision", "sampling_limit"):
        required_text(blueprint.get(field), field)
    if blueprint["decision"] not in {"VALIDATE", "PIVOT", "SKIP", "BUILD_CANDIDATE"}:
        raise ValueError("blueprint is a proposal, not BUILD authorization")
    features = blueprint.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("at least one proposed feature required")
    results = []
    ids = set()
    for f in features:
        if not isinstance(f, dict):
            raise ValueError("feature must be an object")
        feature_id = required_text(f.get("id"), "feature ID")
        if feature_id in ids:
            raise ValueError("duplicate feature ID")
        ids.add(feature_id)
        for field in ("name", "problem", "proposal", "acceptance", "risk", "priority_reason", "competitor_check"):
            required_text(f.get(field), f"{feature_id}.{field}")
        if f["acceptance"].strip().casefold().rstrip(".") in {"works well", "works", "good", "ok", "کار کند", "خوب کار کند", "درست کار کند"}:
            raise ValueError(f"{feature_id}: vague acceptance criterion")
        phase = f.get("phase")
        typ = f.get("type")
        effort = f.get("effort")
        if phase not in PHASES or typ not in TYPES or effort not in EFFORTS:
            raise ValueError(f"{feature_id}: invalid phase, type or effort")
        refs = f.get("evidence")
        if not isinstance(refs, list):
            raise ValueError("feature evidence must be a list")
        seen = set()
        linked = []
        roles = Counter()
        for ref in refs:
            if not isinstance(ref, dict):
                raise ValueError("evidence reference must be an object")
            eid = ref.get("id")
            role = ref.get("role")
            if eid not in index or eid in seen or role not in ROLES:
                raise ValueError(f"{feature_id}: unknown/duplicate evidence or role")
            seen.add(eid)
            row = index[eid]
            if row["market"] != market or row["dataset"] != dataset:
                raise ValueError(f"{feature_id}: market/dataset mismatch")
            required_text(ref.get("interpretation"), "reference interpretation")
            roles[role] += 1
            linked.append({**ref, "source": row["source"], "scope": row["scope"],
                           "url": row["url"], "observed_at": row["observed_at"],
                           "published_at": row.get("published_at"),
                           "published_at_raw": row.get("published_at_raw"),
                           "stars": row.get("stars")})
        needed = {"preserve_strength": {"strength"}, "fix_weakness": {"weakness"},
                  "unmet_need": {"request", "weakness"}}.get(typ, set())
        if needed and not needed.intersection(roles):
            raise ValueError(f"{feature_id}: required supporting evidence role missing")
        if not linked and typ not in {"experiment", "table_stakes"}:
            raise ValueError(f"{feature_id}: unsupported proposal")
        if not linked and phase == "mvp" and typ != "table_stakes":
            raise ValueError(f"{feature_id}: untested feature cannot be committed MVP")
        deps = f.get("dependencies", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps) or len(deps) != len(set(deps)):
            raise ValueError(f"{feature_id}: invalid dependencies")
        results.append({**f, "evidence": linked, "evidence_roles": dict(roles),
                        "distinct_source_scopes": len({(r["source"], r["scope"]) for r in linked}),
                        "evidence_status": "linked_not_semantically_verified" if linked else "hypothesis"})
    phase_by_id = {f["id"]: PHASES.index(f["phase"]) for f in results}
    graph = {f["id"]: f.get("dependencies", []) for f in results}
    for fid, deps in graph.items():
        if any(d not in graph or d == fid or phase_by_id[d] > phase_by_id[fid] for d in deps):
            raise ValueError(f"{fid}: invalid, excluded or later dependency")
    done = set()
    def visit(fid, visiting):
        if fid in visiting:
            raise ValueError("dependency cycle")
        if fid not in done:
            for dep in graph[fid]:
                visit(dep, visiting | {fid})
            done.add(fid)
    for fid in graph:
        visit(fid, set())
    from .credibility import identity_audit, claim_audit, support, linked_review
    identity = identity_audit(rows, blueprint.get("identity_registry"))
    ledger = claim_audit(rows, blueprint["credibility_claims"], identity) if "credibility_claims" in blueprint else None
    for f in results:
        original=next(x for x in features if x["id"]==f["id"])
        ids=[r["id"] for r in f["evidence"] if r["role"]!="counter"]
        f["credibility"] = support(identity,ids)
        f["counter_credibility"] = support(identity,[r["id"] for r in f["evidence"] if r["role"]=="counter"])
        linked=linked_review(ledger,"features",original,ids,kinds={"review_report","observation","feature_declared","feature_tested"})
        f["review_claim_ids"]=[c["id"] for c in linked]
        if dataset=="real":
            f["reported_phase"]=f["phase"]
            if f["phase"]!="exclude": f["phase"]="next"
            f["effective_stage"]="validate" if f["phase"]!="exclude" else "exclude"
            if not linked and f["type"] not in {"experiment","table_stakes"}:
                f["reported_type"]=f["type"];f["type"]="experiment"
            f["evidence_status"]="review_attested_not_human_verified" if linked else "hypothesis_pending_semantic_review"
    decision = "VALIDATE" if blueprint["decision"]=="BUILD_CANDIDATE" else blueprint["decision"]
    return {**blueprint, "decision":decision,"credibility_status":"review_required", "identity":identity, "features": sorted(results, key=lambda x: PHASES.index(x["phase"])),
            "coverage": dict(Counter(f["type"] for f in results)),
            "phase_counts": dict(Counter(f["phase"] for f in results)),
            "note": "Evidence references are validated structurally, not semantically. "
                    "Counts are selected references, not market prevalence, verified feature absence or independent buyers."}

def competitor_matrix(matrix, *, rows=None, registry=None, ledger=None):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows or ())
    """Count explicitly researched feature states; no inference from omissions."""
    if not isinstance(matrix, dict) or matrix.get("schema_version") != 1:
        raise ValueError("matrix schema_version must be 1")
    competitors = matrix.get("competitors")
    if not isinstance(competitors, list) or not competitors:
        raise ValueError("competitors list required")
    ids = set()
    for c in competitors:
        require_bound_inputs([c])
        cid = required_text(c.get("id"), "competitor ID")
        if cid in ids:
            raise ValueError("duplicate competitor ID")
        ids.add(cid)
        for field in ("name", "market", "url"):
            required_text(c.get(field), field)
        parsed = urlsplit(c["url"])
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("public HTTP(S) competitor URL required")
        if c["market"] != matrix.get("market"):
            raise ValueError("compare markets separately")
    features = matrix.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("features list required")
    found = set()
    result = []
    n = len(ids)
    for f in features:
        fid = required_text(f.get("id"), "feature ID")
        required_text(f.get("name"), "feature name")
        if fid in found:
            raise ValueError("duplicate matrix feature")
        found.add(fid)
        cells = f.get("cells")
        if not isinstance(cells, dict) or set(cells) != ids:
            raise ValueError("exactly one status per competitor, including unknown")
        counts = Counter()
        for cell in cells.values():
            if not isinstance(cell, dict):
                raise ValueError("cell must be object")
            status = cell.get("status")
            if status not in {"present", "absent", "partial", "unknown"}:
                raise ValueError("invalid feature status")
            if status != "unknown":
                for field in ("url", "observed_at", "basis"):
                    required_text(cell.get(field), field)
                provenance(cell)
                if cell.get("verification") not in {"official_claim", "direct_test", "user_report"}:
                    raise ValueError("verification level required")
            counts[status] += 1
        known = n - counts["unknown"]
        base_candidate = n >= 3 and known / n >= .8 and counts["present"] / n >= .7
        result.append({**f, "counts": {s: counts[s] for s in ("present","absent","partial","unknown")},
                       "coverage": known / n, "present_share_all": counts["present"] / n,
                       "present_share_known": counts["present"] / known if known else None,
                       "table_stakes_candidate": base_candidate})
    report = {**matrix, "features": result, "note": "Table-stakes candidate is a heuristic: >=3 competitors, "
            ">=80% checked and >=70% present out of all competitors; official claims are not direct tests. "
            "Unknown is not absent, partial is not present; evidence and relevance still need review."}
    from .credibility import protect_matrix
    verified = protect_matrix(report, rows or [], registry, ledger)
    if rows is not None:
        return verified
    # Retain v1 API's reported heuristic fields for old clients/tests; explicit verified view is authoritative.
    report["credibility_status"]="review_required"
    report["verified_view"]=verified
    report["note"] += " Legacy counts are reported assertions only; use verified_view or the strict CLI."
    return report

COMPETITION_WEIGHTS = {"rival_depth":20, "switching_cost":20, "price_pressure":15,
                       "feature_saturation":20, "acquisition_difficulty":15, "trust_compliance":10}

def competition_score(data):
    """Report weighted coverage and bounds, never invent a score for unknown axes."""
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("competition schema_version must be 1")
    criteria = data.get("criteria")
    if not isinstance(criteria, dict) or set(criteria) != set(COMPETITION_WEIGHTS):
        raise ValueError("all six competition axes required")
    total = coverage = 0
    for axis, weight in COMPETITION_WEIGHTS.items():
        item = criteria[axis]
        if not isinstance(item, dict):
            raise ValueError("competition axis must be an object")
        required_text(item.get("rationale"), "axis rationale or uncertainty")
        score = item.get("score")
        if score is None:
            continue
        if type(score) is not int or not 0 <= score <= 10:
            raise ValueError("score must be integer 0..10 or null")
        refs = item.get("sources")
        if not isinstance(refs,list) or not refs:
            raise ValueError("scored axis requires sources")
        for r in refs:
            if not isinstance(r,dict):
                raise ValueError("source must be an object")
            for field in ("url","observed_at","basis"):
                required_text(r.get(field),field)
        coverage += weight
        total += weight*score
    return {**data, "weights":COMPETITION_WEIGHTS, "coverage_weight_percent":coverage,
            "score_if_complete":total/10 if coverage==100 else None,
            "possible_range":[total/10,total/10+100-coverage],
            "note":"Higher score means harder entry, weights and judgments are heuristic. "
                   "Range assigns 0..10 to unknown axes, not a statistical confidence interval."}
