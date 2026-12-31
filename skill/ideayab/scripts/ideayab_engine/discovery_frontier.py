"""Evidence-aware, offline discovery frontier for schema-5 research (1.10).

This module performs no I/O. Discovery facts, graph edges, evidence, audits and
decisions are append-only. ``current`` is an explicitly derived projection,
anchored in the event chain; it is not raw evidence. A lexical evidence screen
is a routing heuristic, never independent semantic or canonical verification.

Listing IDs remain source-qualified. Equal package strings across stores do
not establish a canonical product. Registration records every supplied valid
listing, including graph overflow; bounds control crawling, not accounting.
"""
from collections import Counter, defaultdict, deque
from copy import deepcopy
import math
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import fingerprint
from . import competitors


SCHEMA = "discovery-frontier-1.10-v1"
RULE = "scope-evidence-routing-1.10-v1"
CLASSES = ("direct", "adjacent", "substitute", "unrelated_evidenced", "uncertain")
RELEVANT = {"direct", "adjacent", "substitute"}
DEFAULT_POLICY = {
    "max_related_depth": 2,
    "max_related_per_parent": 3,
    "max_related_per_root": 12,
    "rare_quota": .2,
    "quota_window": 5,
    "audit_sample_size": 20,
    "consecutive_low_yield_rounds": 3,
    "max_relevant_per_request": .02,
    "max_relevant_per_second": .01,
    "required_sources": ["bazaar", "myket"],
    "required_families": ["job", "audience", "new"],
    "required_strata": ["established", "exploratory"],
    "required_cells": [],
    "high_priority_score": 60,
}
_ROLES = {"direct": "direct_candidate", "adjacent": "adjacent_candidate",
          "substitute": "substitute_candidate", "unrelated_evidenced": "unrelated_candidate",
          "uncertain": "uncertain"}
_POOLS = {"direct": "direct_candidate", "adjacent": "alternative",
          "substitute": "alternative", "unrelated_evidenced": "excluded",
          "uncertain": "exploration"}
_PENDING = {"pending_profile", "retry_pending"}
_FAILED = {"source_unavailable", "access_blocked", "interrupted_unknown",
           "unknown_due_to_incomplete_evidence"}
_STOP_PARTIAL = {"budget", "budget_exhausted", "time_budget", "time_exhausted",
                 "record_budget", "request_budget", "source_error", "access_blocked",
                 "cancelled", "user_paused", "interrupted_unknown"}
_GENERIC = {"finance", "financial", "money", "app", "application", "software",
            "game", "games", "مالی", "پول", "برنامه", "بازی", "ابزار"}
_PLACEHOLDER = {"description", "app description", "no description", "coming soon",
                "lorem ipsum", "توضیحات", "بدون توضیحات"}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _strings(value):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    _require(isinstance(value, (list, tuple)) and all(isinstance(x, str) and
             x.strip() and len(x) <= 500 for x in value), "bounded nonempty scope strings required")
    return list(dict.fromkeys(x.strip() for x in value))


def _scope(scope):
    _require(isinstance(scope, dict), "scope object required")
    out = deepcopy(scope)
    spec = scope.get("query_spec", {})
    _require(isinstance(spec, dict), "query_spec must be an object")
    for key, value in spec.items():
        out.setdefault(key, deepcopy(value))
    _require(out.get("kind") in (None, "utility", "game", "both"), "unsupported scope kind")
    for key in ("jobs", "audience_terms", "audience_queries", "specific_terms",
                "relevance_terms", "adjacent", "substitute_terms", "exclusion_terms",
                "exclude_terms", "audience_exclusions", "category_exclusions",
                "channels", "query_families", "subdomains", "languages"):
        if key in out:
            out[key] = _strings(out[key])
    if not out.get("audience_terms") and out.get("audience"):
        out["audience_terms"] = _strings(out["audience"])
    return out


def _terms(scope, *keys):
    result = []
    for key in keys:
        for value in _strings(scope.get(key)):
            term = competitors.normalize(value)
            if term and term not in result:
                result.append(term)
    return result


def _url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or
                parsed.password or parsed.port not in (None, 443)):
            return None
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"}]
        return urlunsplit(("https", parsed.hostname.lower(), parsed.path.rstrip("/") or "/",
                           urlencode(query), ""))
    except ValueError:
        return None


def _event(f, kind, data, at=None):
    previous = f["events"][-1]["sha256"] if f["events"] else None
    core = {"sequence": len(f["events"]) + 1, "kind": kind, "at": at,
            "rule_version": RULE, "previous_sha256": previous, "data": deepcopy(data)}
    row = {**core, "sha256": fingerprint(core)}
    f["events"].append(row)
    return row


def _project(f, lid, changes, kind, data=None, at=None):
    f["current"][lid].update(deepcopy(changes))
    payload = {"listing_id": lid, "projection_sha256": fingerprint(f["current"][lid]),
               **(deepcopy(data) if data else {})}
    return _event(f, kind, payload, at)


def _basic(f):
    _require(isinstance(f, dict) and f.get("schema_version") == SCHEMA, "frontier schema mismatch")


def initial(scope, policy=None):
    """Create an offline frontier. Policy is a limit, never network authority."""
    scope = _scope(scope)
    policy = deepcopy(policy or {})
    _require(isinstance(policy, dict) and set(policy) <= set(DEFAULT_POLICY), "unknown frontier policy key")
    p = {**deepcopy(DEFAULT_POLICY), **policy}
    for key in ("max_related_depth", "max_related_per_parent", "max_related_per_root",
                "audit_sample_size", "consecutive_low_yield_rounds", "quota_window",
                "high_priority_score"):
        low = 1 if key in ("consecutive_low_yield_rounds", "quota_window") else 0
        _require(type(p[key]) is int and low <= p[key] <= 10000, "invalid frontier policy: " + key)
    _require(_number(p["rare_quota"]) and 0 <= p["rare_quota"] <= 1, "invalid rare quota")
    for key in ("max_relevant_per_request", "max_relevant_per_second"):
        _require(_number(p[key]), "invalid marginal yield policy")
    for key in ("required_sources", "required_families", "required_strata"):
        p[key] = _strings(p[key])
    _require(isinstance(p["required_cells"], list) and all(isinstance(x, dict) and
             set(x) == {"source", "family", "stratum"} and all(isinstance(v, str) and v for v in x.values())
             for x in p["required_cells"]), "invalid required source/family/stratum cells")
    f = {"schema_version": SCHEMA, "rule_version": RULE, "scope": scope,
         "scope_sha256": fingerprint(scope), "policy": p, "policy_sha256": fingerprint(p),
         "scope_history": [], "nodes": {}, "sources": {}, "queries": {}, "edges": [],
         "events": [], "current": {}, "evidence": {}, "profile_validations": {}, "rejected_observations": [],
         "initial_cohort": None, "rounds": [], "audit_results": [], "canonical_bindings": [],
         "dispatch_count": 0, "rare_dispatch_count": 0, "dispatches": [], "epoch_start_sequence": 0,
         "pending_relevant_ids": [], "edge_index": {}, "adjacency": {},
         "related_by_parent": {}, "related_by_root": {}, "round_source_status": {},
         "saturation": {"status": "PARTIAL", "reason": "no_successful_rounds", "market_census": False}}
    _event(f, "configured", {"scope_sha256": f["scope_sha256"], "policy_sha256": f["policy_sha256"]})
    return f


def _useful_records(card, evidence):
    """Require retained non-title text; source identity binding is not canonical identity."""
    records = [] if evidence is None else evidence if isinstance(evidence, list) else [evidence]
    _require(all(isinstance(x, dict) for x in records), "evidence must be a profile object or list")
    useful, rejected = [], []
    for record in records:
        text = record.get("description") or record.get("text") or ""
        text = text if isinstance(text, str) else ""
        normal = competitors.normalize(text)
        title = competitors.normalize(record.get("name") or record.get("title") or card.get("title") or "")
        why = None
        if record.get("representation") in {"indexed_snippet", "title_only", "related_card"}:
            why = "non_profile_representation"
        elif record.get("status") in {"identity_mismatch", "indexed_only", "empty_shell", "unavailable", "access_blocked"}:
            why = "unusable_evidence_status"
        elif card.get("package") and (record.get("package") or record.get("scope")) != card["package"]:
            why = "evidence_package_mismatch"
        elif card.get("url") and _url(record.get("url")) != _url(card["url"]):
            why = "evidence_url_mismatch"
        elif (len(normal) < 24 or len(normal.split()) < 4 or normal == title or
              normal in _PLACEHOLDER or normal.startswith("lorem ipsum")):
            why = "insufficient_non_title_evidence"
        if why:
            rejected.append({"record_sha256": fingerprint(record), "reason": why})
        else:
            useful.append((record, normal))
    return useful, rejected


def _positive_matches(terms, text):
    matches = competitors.matched_phrases(terms, text, flexible=True)
    positive, negated = [], []
    tokens = text.split()
    for term in matches:
        first = term.split()[0]
        starts = [i for i, token in enumerate(tokens) if token == first]
        neg = []
        for pos in starts:
            window = tokens[max(0, pos - 4):pos]
            neg.append(any(x in {"not", "never", "without", "cannot", "doesnt", "بدون", "فاقد"} for x in window))
        (negated if neg and all(neg) else positive).append(term)
    return positive, negated


def classify(scope, card, evidence=None):
    """Route with useful job/audience evidence, not titles or query recurrence.

    ``evidence`` accepts the existing parsed-profile dictionary. The returned
    compatibility role/pool fields do not upgrade this deterministic heuristic
    to semantic verification. A useful category conflict can exclude a clearly
    different kind, but conflicting positive evidence is kept for review.
    """
    scope = _scope(scope)
    _require(isinstance(card, dict), "candidate card object required")
    useful, rejected = _useful_records(card, evidence)
    text = " ".join(t for _, t in useful)
    title = competitors.normalize(card.get("title") or card.get("name") or "")
    jobs = [x for x in _terms(scope, "jobs", "job_terms") if x not in _GENERIC]
    audiences = _terms(scope, "audience_terms", "audience_queries")
    domain = _terms(scope, "specific_terms", "relevance_terms", "subdomains")
    j, jn = _positive_matches(jobs, text)
    a, an = _positive_matches(audiences, text)
    x, _ = _positive_matches(_terms(scope, "exclusion_terms", "exclude_terms"), text)
    ax, _ = _positive_matches(_terms(scope, "audience_exclusions"), text)
    adj, _ = _positive_matches(_terms(scope, "adjacent", "adjacent_terms"), text)
    alt, _ = _positive_matches(_terms(scope, "substitute_terms", "alternative_queries"), text)
    d, _ = _positive_matches(domain, text)
    together = any(_positive_matches(jobs, record_text)[0] and
                   _positive_matches(audiences, record_text)[0] for _, record_text in useful)
    # The same relation test gates literal and inflected scope terms.
    extension=None
    exact_match=bool(j and a and together)
    if useful and jobs and audiences:
        from .scope_relevance import evidence_matches
        extension=evidence_matches(jobs,audiences,useful,scope)
        together=extension['together']
        if together:
            j=extension['jobs']
            a=extension['audiences']
    kinds = set()
    for record, _ in useful:
        kind = record.get("kind")
        if kind not in {"utility", "game"}:
            kind = competitors.category_kind(record.get("category"))
            if not kind and str(record.get("category", "")).lower() == "softwareapplication":
                kind = "utility"
        if kind:
            kinds.add(kind)
        x.extend(competitors.matched_phrases(_terms(scope, "category_exclusions"),
                  competitors.normalize(record.get("category") or ""), flexible=True))
    expected = scope.get("kind")
    kind_conflict = bool(expected in {"game", "utility"} and kinds and expected not in kinds)
    conflict = len(kinds) > 1 or bool(j and a and (x or ax or kind_conflict)) or bool(jn or an) or bool(extension and extension['conflict'])
    if not useful:
        label, reason, confidence = "uncertain", "title_or_card_only_not_exclusion_evidence", .15
    elif conflict:
        label, reason, confidence = "uncertain", "conflicting_or_negated_scope_evidence", .3
    elif kind_conflict or x or (ax and not a):
        label, reason, confidence = "unrelated_evidenced", "kind_conflict_evidenced" if kind_conflict else "explicit_scope_conflict_evidenced", .8
    elif alt:
        label, reason, confidence = "substitute", "substitute_mechanism_evidenced", .75
    elif j and a and together:
        label, reason, confidence = ("direct", "job_and_audience_concept_supported_candidate", .7) if extension and extension["together"] and not exact_match else ("direct", "job_and_audience_evidenced", .85 if kinds else .7)
    elif adj:
        label, reason, confidence = "adjacent", "adjacent_job_evidenced", .7
    else:
        label, reason, confidence = "uncertain", "job_or_audience_not_established", .3
    title_jobs = competitors.matched_phrases(jobs, title, flexible=True)
    title_audience = competitors.matched_phrases(audiences, title, flexible=True)
    score = {"direct": 100, "adjacent": 65, "substitute": 60,
             "unrelated_evidenced": 0, "uncertain": 25}[label]
    if label == "uncertain":
        score += min(25, 10 * len(title_jobs) + 5 * len(title_audience) + 10 * bool(j))
    evidence_ids = [r.get("evidence_id") or "profile:" + fingerprint(r)[:24] for r, _ in useful]
    return {"classification": label, "role": _ROLES[label], "pool": _POOLS[label],
            "reason": reason, "reason_codes": [reason], "confidence": confidence,
            "score": score, "kind": next(iter(kinds)) if len(kinds) == 1 else None,
            "job_matches": j, "audience_matches": a, "domain_matches": d,
            "alternative_matches": alt + adj, "exclusion_matches": list(dict.fromkeys(x + ax)),
            "negated_matches": jn + an, "title_job_matches": title_jobs,
            "title_audience_matches": title_audience, "evidence_ids": evidence_ids,
            "evidence_sha256": [fingerprint(r) for r, _ in useful], "rejected_evidence": rejected,
            "usable_evidence": bool(useful), "rule_version": RULE,
            "semantic_status": "heuristic_evidence_screen_not_independently_verified",
            "identity_status": "unverified", "basis": "retained_profile_text" if useful else "discovery_lead_only",
            **({"scope_concept_evidence": extension, "scope_concept_rule": extension["traces"][0]["rule_version"]} if extension else {})}


def _reachable(f, start, target):
    stack, seen = [start], set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(f["adjacency"].get(node, []))
    return False


def register(f, provider, cards, task, observed_at=None):
    """Retain discovery facts; return new/touched IDs and explicit rejections."""
    _basic(f)
    _require(isinstance(provider, str) and 0 < len(provider) <= 80, "provider required")
    _require(isinstance(cards, (list, tuple)) and isinstance(task, dict), "cards and task required")
    task = deepcopy(task)
    parent = task.get("parent_id") or task.get("parent_listing_id") or task.get("parent")
    if not parent and task.get("stage") in {"profile", "exploration"} and task.get("package"):
        parent = provider + ":" + task["package"]
    if isinstance(parent, str) and ":" not in parent:
        parent = provider + ":" + parent
    origin = task.get("origin") or ("related" if parent or task.get("family") == "related" else "query")
    family = task.get("family") or ("related" if origin == "related" else "unknown")
    task_id = str(task.get("id") or fingerprint(task))
    source_id = "source:" + provider
    if source_id not in f["sources"]:
        row = {"node_id": source_id, "type": "source", "source": provider, "rule_version": RULE}
        f["sources"][source_id] = row
        _event(f, "source_registered", row, observed_at)
    query_id = "query:" + fingerprint({"source": provider, "family": family, "query": task.get("query")})[:24]
    if query_id not in f["queries"]:
        row = {"node_id": query_id, "type": "query", "source": provider, "family": family,
               "query": task.get("query"), "origin": origin, "rule_version": RULE}
        f["queries"][query_id] = row
        _event(f, "query_registered", row, observed_at)
    new, touched, rejected, touched_set = [], [], [], set()
    for rank, original in enumerate(cards, 1):
        if not isinstance(original, dict):
            card = {"invalid_value": repr(original)[:200]}
        else:
            card = deepcopy(original)
        package, url = card.get("package", ""), _url(card.get("url"))
        why = None
        if not isinstance(package, str) or not competitors.PACKAGE.fullmatch(package):
            why = "invalid_package_identity"
        elif not url:
            why = "invalid_listing_url"
        elif provider in competitors.HOSTS and competitors.package_from_link(provider, url) != package:
            why = "listing_url_package_mismatch"
        if why:
            row = {"source": provider, "task_id": task_id, "rank": rank, "reason": why,
                   "card_sha256": fingerprint(card), "observed_at": observed_at}
            f["rejected_observations"].append(row)
            _event(f, "listing_rejected", row, observed_at)
            rejected.append(row)
            continue
        card["url"] = url
        lid = provider + ":" + package
        if lid not in touched_set:
            touched.append(lid)
            touched_set.add(lid)
        parent_node = f["nodes"].get(parent)
        depth = parent_node["related_depth"] + 1 if origin == "related" and parent_node else 0
        root = parent_node["root_id"] if parent_node else lid
        bound_reason = None
        cycle = bool(origin == "related" and parent and _reachable(f, lid, parent))
        if origin == "related":
            if not parent_node:
                bound_reason = "unknown_parent"
                depth = f["policy"]["max_related_depth"] + 1
            elif cycle:
                bound_reason = "cycle"
            elif depth > f["policy"]["max_related_depth"]:
                bound_reason = "depth_limit"
            elif f["related_by_parent"].get(parent, 0) >= f["policy"]["max_related_per_parent"]:
                bound_reason = "parent_limit"
            elif f["related_by_root"].get(root, 0) >= f["policy"]["max_related_per_root"]:
                bound_reason = "root_limit"
        fresh = lid not in f["nodes"]
        if fresh:
            assessment = classify(f["scope"], card)
            stratum = str(card.get("stratum") or task.get("stratum") or
                          ("recent" if card.get("new_brand") or family == "new" else
                           "exploratory" if not assessment["title_job_matches"] else "established"))
            rare = bool(card.get("rare_brand") or card.get("new_brand") or
                        family in {"new", "rare", "niche"} or not assessment["title_job_matches"])
            explicit_rare = bool(card.get("rare_brand") or card.get("new_brand") or
                                 family in {"new", "rare", "niche"})
            node = {"listing_id": lid, "type": "listing", "provider": provider, "source": provider,
                    "package": package, "url": url, "market": card.get("market") or f["scope"].get("market"),
                    "platform": card.get("platform") or f["scope"].get("platform"),
                    "parent_id": parent, "root_id": root, "origin": origin, "family": family,
                    "rank": rank, "related_depth": depth, "stratum": stratum,
                    "first_order": len(f["nodes"]), "observed_at": observed_at, "task_id": task_id,
                    "query_id": query_id, "rule_version": RULE, "card": card}
            f["nodes"][lid] = node
            f["evidence"][lid] = []
            f["profile_validations"][lid] = []
            f["current"][lid] = {"assessment": assessment, "disposition": "deferred_related_" + bound_reason
                                   if bound_reason else "pending_profile",
                                   "reason": "related_" + bound_reason if bound_reason else "awaiting_authorized_profile",
                                   "eligible_now": True, "ever_eligible": True, "profiled": False,
                                   "evidence_ids": [], "invalidated_evidence_hashes": [],
                                   "owner": None, "rare": rare, "observations": 1,
                                   "expansion_allowed": bound_reason is None,
                                   "pdp_override": bool(explicit_rare and origin == "related"),
                                   "cost": {"requests": 0, "seconds": 0.0, "records": 0},
                                   "dispatched": False, "audit_status": "not_required_yet"}
            _event(f, "listing_registered", {"listing_id": lid, "node_sha256": fingerprint(node),
                    "projection_sha256": fingerprint(f["current"][lid])}, observed_at)
            new.append(lid)
            if origin == "related" and not bound_reason:
                f["related_by_parent"][parent] = f["related_by_parent"].get(parent, 0) + 1
                f["related_by_root"][root] = f["related_by_root"].get(root, 0) + 1
        else:
            _project(f, lid, {"observations": f["current"][lid]["observations"] + 1},
                     "listing_observed_again", {"card_sha256": fingerprint(card), "task_id": task_id,
                                               "rank": rank, "family": family, "source": provider}, observed_at)
        edge_key = fingerprint({"parent": parent, "query_id": query_id, "target": lid,
                                "task_id": task_id, "origin": origin})
        if edge_key not in f["edge_index"]:
            edge = {"edge_id": edge_key, "parent_id": parent, "query_id": query_id,
                    "source_node_id": source_id, "target_id": lid, "source": provider,
                    "origin": origin, "family": family, "rank": rank, "task_id": task_id,
                    "rule_version": RULE, "related_depth": depth, "observed_at": observed_at,
                    "cycle": cycle, "expansion_active": bool(fresh and not bound_reason),
                    "reason": bound_reason or ("new_listing" if fresh else "duplicate_listing_no_new_work")}
            f["edge_index"][edge_key] = len(f["edges"])
            f["edges"].append(edge)
            _event(f, "edge_registered", {"edge_id": edge_key, "edge_sha256": fingerprint(edge)}, observed_at)
            if origin == "related" and parent and not cycle:
                f["adjacency"].setdefault(parent, [])
                if lid not in f["adjacency"][parent]:
                    f["adjacency"][parent].append(lid)
    return {"new_ids": new, "touched_ids": touched, "new_count": len(new),
            "rejected": rejected, "all_listings_retained": True}


def freeze_initial(f, eligible_ids=None):
    """Freeze exact first cohort and denominator once; later scope cannot rewrite it."""
    _basic(f)
    if f["initial_cohort"] is not None:
        if eligible_ids is not None:
            _require(set(eligible_ids) == set(f["initial_cohort"]["eligible_ids"]), "initial denominator is immutable")
        return deepcopy(f["initial_cohort"])
    ids = list(f["nodes"])
    eligible = [lid for lid in ids if f["current"][lid]["eligible_now"]] if eligible_ids is None else list(eligible_ids)
    _require(len(set(eligible)) == len(eligible) and set(eligible) <= set(ids), "invalid initial eligible IDs")
    row = {"listing_ids": ids, "eligible_ids": eligible, "listing_count": len(ids),
           "eligible_count": len(eligible), "scope_sha256": f["scope_sha256"],
           "at_event_sequence": len(f["events"]), "discovery_complete": False,
           "note": "frozen observed cohort; not proof discovery covered the market"}
    row["sha256"] = fingerprint(row)
    f["initial_cohort"] = row
    _event(f, "initial_cohort_frozen", {"sha256": row["sha256"]})
    return deepcopy(row)


def _reopen(f, reason, lid=None):
    e = _event(f, "frontier_reopened", {"reason": reason, "listing_id": lid})
    f["epoch_start_sequence"] = e["sequence"]
    f["saturation"] = {"status": "PARTIAL", "reason": reason, "market_census": False}


def _validate_profile_binding(f, listing_id, records, validation):
    _require(isinstance(validation, dict), "PDP validation object required")
    node = f["nodes"][listing_id]
    expected = validation.get("expected_identity", {})
    provenance = validation.get("provenance", {})
    profile = validation.get("profile")
    _require(validation.get("schema_version") == "pdp-validation-1.10-v1" and
             validation.get("usable") is True and validation.get("disposition") == "usable_matching_profile" and
             validation.get("listing_id") == listing_id and validation.get("store") == node["provider"] and
             validation.get("package") == node["package"], "PDP validation usability/identity mismatch")
    _require(isinstance(profile, dict) and any(fingerprint(profile) == fingerprint(r) for r in records) and
             profile.get("package") == node["package"] and _url(profile.get("url")) == node["url"] and
             expected.get("package") == node["package"] and expected.get("valid_pdp_url") is True,
             "PDP validation does not bind supplied profile")
    _require(all(isinstance(provenance.get(k), str) and re.fullmatch(r"[0-9a-f]{64}", provenance[k])
                 for k in ("response_sha256", "selected_fragment_sha256")) and
             _url(provenance.get("expected_url")) == node["url"] and provenance.get("observed_at"),
             "PDP validation response/fragment provenance required")
    return fingerprint(profile)


def _supersede_inconclusive_profile(f, listing_id, validation):
    """Retire a neutral previous version only after an approved rescreen.

    A prior contradiction, a missing version, an unbound payload, or concurrent
    observations of one version stay in the joint assessment. No history is erased.
    """
    current = f["current"][listing_id]
    if current["audit_status"] != "reinstated":
        return
    prior = [r for r in f["evidence"][listing_id]
             if r["sha256"] not in current["invalidated_evidence_hashes"]]
    if len(prior) != 1:
        return
    old = prior[0]
    match = next((v["record"] for v in f["profile_validations"][listing_id]
                  if v["profile_sha256"] == old["sha256"]), None)
    if not match:
        return
    before, after = old["record"].get("version"), validation["profile"].get("version")
    if not all(isinstance(v, str) and v.strip().lower() not in ("","unknown","null","n/a","none")
               for v in (before, after)) or before.strip().casefold() == after.strip().casefold():
        return
    from .claims import as_time
    if as_time(match["provenance"]["observed_at"]) >= as_time(validation["provenance"]["observed_at"]):
        return
    assessment = classify(f["scope"], f["nodes"][listing_id]["card"], old["record"])
    if assessment["reason"] != "job_or_audience_not_established" or any(
            assessment.get(key) for key in ("negated_matches", "exclusion_matches", "alternative_matches")):
        return
    invalidate_profile(f, listing_id, "prior_inconclusive_version_superseded",
                       provenance={"prior": old["sha256"], "replacement": fingerprint(validation),
                                   "versions": [before, after]})


def screen(f, listing_id, evidence, *, pdp_validation=None):
    """Append evidence and its derived scope class, preserving counterevidence.

    A separately bound PDP validation can establish usable profile coverage
    while a short, valid description remains insufficient for scope relevance.
    This does not lower relevance thresholds or infer directness from usability.
    """
    _basic(f)
    _require(listing_id in f["nodes"], "unknown listing")
    records = evidence if isinstance(evidence, list) else [evidence]
    _require(all(isinstance(x, dict) for x in records), "profile evidence required")
    if pdp_validation is not None:
        profile_hash = _validate_profile_binding(f, listing_id, records, pdp_validation)
        _supersede_inconclusive_profile(f, listing_id, pdp_validation)
        digest = fingerprint(pdp_validation)
        if not any(r["sha256"] == digest for r in f["profile_validations"][listing_id]):
            f["profile_validations"][listing_id].append({"sha256": digest, "profile_sha256": profile_hash,
                                                        "record": deepcopy(pdp_validation)})
            _event(f, "pdp_validation_retained", {"listing_id": listing_id, "validation_sha256": digest,
                                                  "profile_sha256": profile_hash})
    prior = f["current"][listing_id]
    old_label = prior["assessment"]["classification"]
    existing = {x["sha256"] for x in f["evidence"][listing_id]}
    for item in records:
        digest = fingerprint(item)
        if digest not in existing:
            row = {"sha256": digest, "record": deepcopy(item)}
            f["evidence"][listing_id].append(row)
            _event(f, "evidence_retained", {"listing_id": listing_id, "record_sha256": digest}, item.get("observed_at"))
            existing.add(digest)
    invalidated = set(prior["invalidated_evidence_hashes"])
    retained=[x["record"] for x in f["evidence"][listing_id] if x["sha256"] not in invalidated]
    if pdp_validation and prior.get("audit_status")=="reinstated" and len(records)==1:
        # Duplicate observations often differ only in timestamp. They
        # cannot constitute independent support for a second decision.
        latest=records[0]
        same=lambda x: all(x.get(k)==latest.get(k) for k in ("description","name","url","package","version","category"))
        retained=[x for x in retained if not same(x)]+[latest]
    a = classify(f["scope"], f["nodes"][listing_id]["card"],retained)
    validations = [r for r in f["profile_validations"][listing_id] if r["profile_sha256"] not in invalidated]
    valid_pdp = bool(validations)
    label, useful = a["classification"], a["usable_evidence"] or valid_pdp
    if valid_pdp and not a["usable_evidence"]:
        a.update(reason="insufficient_scope_evidence_in_usable_profile",
                 reason_codes=["insufficient_scope_evidence_in_usable_profile"],
                 basis="retained_usable_profile_scope_unknown")
    refs = list(dict.fromkeys(a["evidence_ids"] + ["pdp-validation:" + r["sha256"][:24] for r in validations]))
    status = {"direct": "profiled_relevant", "adjacent": "profiled_adjacent",
              "substitute": "profiled_substitute", "unrelated_evidenced": "screened_unrelated_with_evidence"}.get(label)
    if status is None:
        status = "profiled_uncertain" if useful else "unknown_due_to_incomplete_evidence"
    audit_status = "pending_evidence_bound_review" if label in {"unrelated_evidenced", "uncertain"} else "not_required_for_exclusion"
    if fingerprint(a) == fingerprint(prior["assessment"]) and prior["audit_status"] == "confirmed_attestation_not_independent":
        audit_status = prior["audit_status"]
    changes = {"assessment": a, "disposition": status, "reason": a["reason"],
               "eligible_now": label != "unrelated_evidenced", "ever_eligible": prior["ever_eligible"] or label != "unrelated_evidenced",
               "profiled": useful, "evidence_ids": refs, "owner": None,
               "pdp_override": prior["pdp_override"] or label in RELEVANT,
               "audit_status": audit_status}
    if prior["disposition"] == "user_excluded":
        changes.update(disposition="user_excluded", eligible_now=False, reason=prior["reason"])
    _project(f, listing_id, changes, "screened", {"assessment_sha256": fingerprint(a),
             "classification": label, "evidence_sha256": a["evidence_sha256"]})
    if label in RELEVANT and old_label not in RELEVANT:
        if listing_id not in f["pending_relevant_ids"]:
            f["pending_relevant_ids"].append(listing_id)
        _reopen(f, "new_relevant_evidence", listing_id)
    return deepcopy(a)


def invalidate_profile(f, listing_id, reason, provenance=None):
    """Revoke a prior profile when later evidence finds an identity/payload defect.

    Retained records remain byte-for-byte in the ledger. Revoked evidence cannot
    support coverage or a definitive exclusion on a subsequent rescreen. Unknown
    dispatched work is not automatically replayed; explicit reinstatement or a
    newly authorised task is needed to return it to the queue.
    """
    _basic(f)
    _require(listing_id in f["nodes"] and isinstance(reason, str) and reason.strip(),
             "profile invalidation reason required")
    _require(provenance is None or isinstance(provenance, dict), "invalidation provenance must be an object")
    c = f["current"][listing_id]
    revoked = list(dict.fromkeys(c["invalidated_evidence_hashes"] +
                                 [r["sha256"] for r in f["evidence"][listing_id]]))
    assessment = classify(f["scope"], f["nodes"][listing_id]["card"])
    assessment.update(reason="prior_profile_invalidated", reason_codes=["prior_profile_invalidated"],
                      semantic_status="unknown_due_to_invalidated_evidence")
    _project(f, listing_id, {"assessment": assessment, "profiled": False, "eligible_now": True,
             "ever_eligible": True, "disposition": "unknown_due_to_incomplete_evidence",
             "reason": reason, "evidence_ids": [], "invalidated_evidence_hashes": revoked,
             "owner": None, "audit_status": "prior_evidence_invalidated"},
             "profile_invalidated", {"reason": reason, "revoked_evidence_sha256": revoked,
                                      "provenance": deepcopy(provenance)})
    f["pending_relevant_ids"] = [lid for lid in f["pending_relevant_ids"] if lid != listing_id]
    _reopen(f, "usable_profile_evidence_revoked", listing_id)
    return deepcopy(f["current"][listing_id])


def disposition(f, listing_id, status, reason, evidence_ids=(), cost=None, owner=None):
    """Append an execution/user disposition. Costs are incremental, never forecasts."""
    _basic(f)
    _require(listing_id in f["nodes"], "unknown listing")
    _require(isinstance(status, str) and status and isinstance(reason, str) and reason.strip(), "disposition and reason required")
    c = f["current"][listing_id]
    if status in {"screened_unrelated_with_evidence", "screened_irrelevant_with_reason"}:
        _require(c["assessment"]["classification"] == "unrelated_evidenced" and c["evidence_ids"], "exclusion requires useful evidence")
    if status in {"usable_matching_profile", "profiled_relevant", "profiled_adjacent", "profiled_substitute", "profiled_uncertain"}:
        _require(c["profiled"], "usable disposition requires retained useful profile evidence")
    refs = list(evidence_ids) or c["evidence_ids"]
    _require(set(refs) <= set(c["evidence_ids"]), "disposition evidence outside listing")
    delta = {"requests": 0, "seconds": 0.0, "records": 0, **(cost or {})}
    _require(set(delta) == {"requests", "seconds", "records"} and all(_number(v) for v in delta.values()) and
             type(delta["requests"]) is int and type(delta["records"]) is int, "invalid incremental cost")
    _require(owner is None or isinstance(owner, str) and owner.strip(), "invalid work owner")
    changes = {"disposition": status, "reason": reason, "owner": owner,
               "cost": {key: c["cost"][key] + delta[key] for key in delta}, "evidence_ids": refs}
    if status == "user_excluded":
        changes["eligible_now"] = False
    elif status in _PENDING:
        changes["eligible_now"] = c["assessment"]["classification"] != "unrelated_evidenced"
    # Charge quota progress only on actual dispatch/cost, never read-only preview.
    dispatch_record = None
    if not c["dispatched"] and (status == "dispatched" or delta["requests"] > 0):
        changes["dispatched"] = True
        f["dispatch_count"] += 1
        f["rare_dispatch_count"] += int(c["rare"])
        dispatch_record = {"listing_id": listing_id, "rare": c["rare"], "ordinal": f["dispatch_count"]}
        f["dispatches"].append(dispatch_record)
    _project(f, listing_id, changes, "disposition_recorded", {"status": status, "reason": reason,
             "cost_delta": delta, "dispatch_count": f["dispatch_count"], "rare_dispatch_count": f["rare_dispatch_count"],
             "dispatch_record": dispatch_record})
    return deepcopy(f["current"][listing_id])


def allow_expansion(f, listing_id):
    _basic(f)
    c = f["current"].get(listing_id)
    return bool(c and c["expansion_allowed"] and c["eligible_now"] and
                c["assessment"]["classification"] != "unrelated_evidenced" and
                f["nodes"][listing_id]["related_depth"] < f["policy"]["max_related_depth"])


def schedule(f, limit, owner=None, blocked_sources=(), eligible_ids=None, priorities=None, primary_ids=(), *, all_pages=False):
    """Read-only fair PDP order unless an explicit owner reserves returned work.

    Initial cohort precedes side branches. The final slots of each quota window
    are reserved for available rare candidates; batches of one cannot starve
    the quota or accidentally allocate 100% exploration through rounding.
    In the native full-coverage lane every discovered key is eligible for
    inspection, even when its edge was over the depth/parent/root threshold.
    No quota, consent or receipt is created here.
    """
    _basic(f)
    _require(type(limit) is int and 0 <= limit <= (max(10000,len(f["nodes"])) if all_pages else 10000), "invalid schedule limit")
    _require(owner is None or isinstance(owner, str) and owner.strip(), "invalid work owner")
    allowed = set(f["nodes"]) if eligible_ids is None else set(eligible_ids)
    _require(allowed <= set(f["nodes"]), "unknown allowed listing")
    initial_ids = set((f["initial_cohort"] or {}).get("listing_ids", f["nodes"]))
    blocked = set(blocked_sources)
    candidates = []
    for lid, c in f["current"].items():
        node = f["nodes"][lid]
        deferred = c["disposition"].startswith("deferred_related_")
        if (lid not in allowed or node["provider"] in blocked or not c["eligible_now"] or
                c["profiled"] or c["owner"] or c["dispatched"] and c["disposition"] != "retry_pending"):
            continue
        if c["disposition"] not in _PENDING and not (deferred and (all_pages or c["pdp_override"])):
            continue
        candidates.append(lid)
    candidates.sort(key=lambda lid: (lid not in initial_ids, -f["current"][lid]["assessment"]["score"],
                                     f["nodes"][lid]["first_order"], lid))
    # A later search result belongs in the primary PDP lane even if the
    # initial denominator was frozen earlier. Never rewrite that denominator.
    primary = initial_ids | set(primary_ids)
    if priorities is not None:
        # Rank all unique query results within the fixed initial cohort, and
        # each subsequent expansion tier, without equating priority to relevance.
        candidates.sort(key=lambda lid:(lid not in primary,tuple(-x for x in priorities[lid]),lid))
    selected, selected_ids = [], set()
    dispatched = f["dispatch_count"]
    window = f["policy"]["quota_window"]
    quota = math.ceil(window * f["policy"]["rare_quota"])
    used_in_window = dispatched % window
    rare_in_window = sum(x["rare"] for x in f["dispatches"][-used_in_window:]) if used_in_window else 0
    queues = {tier: {"all": deque(lid for lid in candidates if (lid not in primary) == tier),
                     "rare": deque(lid for lid in candidates if (lid not in primary) == tier and
                                    f["current"][lid]["rare"])} for tier in (False, True)}

    def head(queue):
        while queue and queue[0] in selected_ids:
            queue.popleft()
        return queue[0] if queue else None

    while len(selected) < limit:
        tier = queues[False] if head(queues[False]["all"]) is not None else queues[True]
        first = head(tier["all"])
        if first is None:
            break
        # Do not let a rare side branch displace unresolved initial work.
        rare_first = head(tier["rare"])
        remaining_window = window - used_in_window
        need = max(0, quota - rare_in_window)
        reserve = bool(rare_first is not None and need >= remaining_window)
        lid = rare_first if reserve else first
        c, node = f["current"][lid], f["nodes"][lid]
        item = {"listing_id": lid, "provider": node["provider"], "package": node["package"],
                "url": node["url"], "stage": "profile", "lane": "rare_exploration" if c["rare"] else "priority_profile",
                "classification": c["assessment"]["classification"], "priority": c["assessment"]["score"],
                "initial_cohort": lid in initial_ids, "rare": c["rare"],
                "selection_reason": "guaranteed_rare_quota" if reserve else "initial_cohort_priority" if lid in initial_ids else "bounded_frontier_priority"}
        selected.append(item)
        selected_ids.add(lid)
        dispatched += 1
        rare_in_window += int(c["rare"])
        used_in_window += 1
        if used_in_window == window:
            used_in_window, rare_in_window = 0, 0
    if owner:
        for item in selected:
            disposition(f, item["listing_id"], "scheduled", item["selection_reason"], owner=owner)
    return selected


def audit_sample(f, limit=None, seed="frontier-110-exclusion-audit-v1"):
    """Deterministic stratified sample; every exclusion remains in the population."""
    _basic(f)
    limit = f["policy"]["audit_sample_size"] if limit is None else limit
    _require(type(limit) is int and 0 <= limit <= 10000, "invalid audit limit")
    strata = defaultdict(list)
    population = []
    for lid, c in f["current"].items():
        label = c["assessment"]["classification"]
        if label not in {"unrelated_evidenced", "uncertain"}:
            continue
        n = f["nodes"][lid]
        row = {"listing_id": lid, "classification": label, "source": n["provider"],
               "family": n["family"], "stratum": n["stratum"], "reason": c["assessment"]["reason"],
               "evidence_ids": c["evidence_ids"], "assessment_sha256": fingerprint(c["assessment"])}
        population.append(row)
        strata[(label, n["provider"], n["stratum"])].append(row)
    for rows in strata.values():
        rows.sort(key=lambda row: fingerprint({"seed": seed, "listing_id": row["listing_id"]}))
    sample = []
    # Exclusions first ensures uncertain titles do not crowd all negatives out.
    keys = sorted(strata, key=lambda x: (x[0] != "unrelated_evidenced", x))
    at = 0
    while len(sample) < limit:
        added = False
        for key in keys:
            if at < len(strata[key]) and len(sample) < limit:
                sample.append(strata[key][at])
                added = True
        if not added:
            break
        at += 1
    result = {"seed": seed, "population_count": len(population), "exclusion_population": sum(
              row["classification"] == "unrelated_evidenced" for row in population),
              "population_sha256": fingerprint(population), "sample": sample,
              "status": "pending_model_or_human_attestation_not_independent_truth"}
    result["sample_sha256"] = fingerprint(result)
    return result


def reinstate(f, listing_id, reason, evidence=None, reviewer=None):
    """Restore a mistaken exclusion to a resumable queue, preserving old evidence."""
    _basic(f)
    _require(listing_id in f["nodes"] and isinstance(reason, str) and reason.strip(), "reinstatement reason required")
    if evidence is not None:
        screen(f, listing_id, evidence)
    c = f["current"][listing_id]
    assessment = deepcopy(c["assessment"])
    assessment.update(classification="uncertain", role="uncertain", pool="exploration",
                      reason="audit_reinstated_requires_review", reason_codes=["audit_reinstated_requires_review"],
                      score=max(60, assessment["score"]), semantic_status="review_attested_not_independently_verified")
    _project(f, listing_id, {"assessment": assessment, "eligible_now": True, "ever_eligible": True,
             "profiled": False, "dispatched": False, "disposition": "pending_profile", "owner": None,
             "reason": reason, "pdp_override": True, "audit_status": "reinstated"},
             "listing_reinstated", {"reason": reason, "reviewer": reviewer})
    f["pending_relevant_ids"] = [lid for lid in f["pending_relevant_ids"] if lid != listing_id]
    _reopen(f, "audit_reinstatement", listing_id)
    return deepcopy(f["current"][listing_id])


def audit(f, listing_id, result, reason, evidence=None, reviewer=None, assessment_sha256=None):
    """Record explicit evidence-bound review, not a claim about reviewer independence."""
    _basic(f)
    _require(listing_id in f["nodes"], "unknown audit listing")
    _require(result in {"confirmed", "reinstate", "uncertain"}, "unsupported audit result")
    _require(isinstance(reason, str) and reason.strip(), "audit rationale required")
    before = fingerprint(f["current"][listing_id]["assessment"])
    _require(assessment_sha256 in (None, before), "stale audit assessment")
    refs = list(f["current"][listing_id]["evidence_ids"])
    if result == "confirmed":
        _require(refs and f["current"][listing_id]["assessment"]["classification"] == "unrelated_evidenced",
                 "cannot confirm an exclusion without useful exclusion evidence")
        _project(f, listing_id, {"audit_status": "confirmed_attestation_not_independent"}, "exclusion_audited",
                 {"assessment_sha256": before, "reason": reason, "reviewer": reviewer})
    else:
        reinstate(f, listing_id, reason, evidence=evidence, reviewer=reviewer)
    row = {"listing_id": listing_id, "result": result, "reason": reason, "reviewer": reviewer,
           "assessment_sha256": before, "evidence_ids": refs, "independently_verified": False}
    f["audit_results"].append(row)
    _event(f, "audit_result_recorded", row)
    return deepcopy(row)


def bind_identity(f, listing_ids, canonical_id, evidence):
    """Append a scoped identity attestation; a shared package/name alone is rejected."""
    _basic(f)
    ids = list(dict.fromkeys(listing_ids))
    _require(len(ids) >= 2 and set(ids) <= set(f["nodes"]), "at least two known listings required")
    _require(isinstance(canonical_id, str) and canonical_id.strip() and isinstance(evidence, dict), "identity evidence required")
    refs = evidence.get("bindings", [])
    _require(isinstance(refs, list) and len(refs) == len(ids) and {x.get("listing_id") for x in refs if isinstance(x, dict)} == set(ids), "identity evidence must bind every listing")
    publisher = evidence.get("publisher_domain")
    _require(evidence.get("relation") == "same_product" and evidence.get("basis") == "publisher_cross_link" and
             isinstance(publisher, str) and publisher.strip(), "publisher cross-link evidence required; package/title identity inference forbidden")
    for ref in refs:
        lid = ref["listing_id"]
        known = {x["sha256"]: x["record"] for x in f["evidence"][lid]}
        record = known.get(ref.get("record_sha256"))
        fragment = ref.get("fragment")
        _require(record is not None and isinstance(fragment, str) and fragment.strip() and
                 fragment in (record.get("description") or record.get("text") or ""), "identity fragment/evidence mismatch")
        other_urls = {f["nodes"][other]["url"] for other in ids if other != lid}
        _require(record.get("publisher_domain") == publisher and any(url in fragment for url in other_urls),
                 "identity fragment must retain a publisher cross-link to another bound listing")
    row = {"canonical_id": canonical_id, "listing_ids": ids, "evidence": deepcopy(evidence),
           "status": "evidence_bound_attestation_not_independent_verification"}
    f["canonical_bindings"].append(row)
    _event(f, "identity_attested", row)
    return deepcopy(row)


def revise_scope(f, scope, reason):
    """Explicit scope revision preserves nodes and the original denominator."""
    _basic(f)
    _require(isinstance(reason, str) and reason.strip(), "scope revision reason required")
    normalized = _scope(scope)
    previous = {"scope": deepcopy(f["scope"]), "scope_sha256": f["scope_sha256"], "reason": reason}
    f["scope_history"].append(previous)
    f["scope"], f["scope_sha256"] = normalized, fingerprint(normalized)
    _event(f, "scope_revised", {"previous_scope_sha256": previous["scope_sha256"],
                               "scope_sha256": f["scope_sha256"], "reason": reason})
    _reopen(f, "scope_revised")
    for lid in f["nodes"]:
        if f["evidence"][lid]:
            screen(f, lid, [])
        else:
            a = classify(f["scope"], f["nodes"][lid]["card"])
            _project(f, lid, {"assessment": a}, "scope_lead_reassessed")
    return deepcopy(f["scope"])


def _backlog(f):
    initial_ids = set((f["initial_cohort"] or {}).get("eligible_ids", f["nodes"]))
    high, ownerless = [], []
    for lid, c in f["current"].items():
        unresolved_scope = c["profiled"] and c["assessment"]["classification"] == "uncertain"
        if not c["eligible_now"] or c["profiled"] and not unresolved_scope:
            continue
        if (lid in initial_ids or c["assessment"]["score"] >= f["policy"]["high_priority_score"] or
                c["assessment"]["classification"] in RELEVANT or c["rare"] and c["pdp_override"]):
            high.append(lid)
            if not c["owner"]:
                ownerless.append(lid)
    return high, ownerless


def saturation(f):
    """Read-only bounded-scope saturation assessment; incomplete access is PARTIAL."""
    _basic(f)
    p = f["policy"]
    recent = [r for r in f["rounds"] if r["event_sequence"] > f["epoch_start_sequence"]]
    successful = [r for r in recent if r["coverage_qualified"]]
    sources = {r["source"] for r in successful}
    families = {r["family"] for r in successful}
    strata = {s for r in successful for s in r["strata"]}
    cells = {(r["source"], r["family"], s) for r in successful for s in r["strata"]}
    missing = {"sources": sorted(set(p["required_sources"]) - sources),
               "families": sorted(set(p["required_families"]) - families),
               "strata": sorted(set(p["required_strata"]) - strata),
               "cells": [c for c in p["required_cells"] if (c["source"], c["family"], c["stratum"]) not in cells]}
    streak = 0
    for r in reversed(recent):
        if r["successful"] and r["independent"] and r["low_yield"] and not r["partial_stop"]:
            streak += 1
        else:
            break
    high, ownerless = _backlog(f)
    reported_backlog = recent[-1].get("reported_high_priority_backlog", 0) if recent else 0
    sample = audit_sample(f)
    pending_audit = [r["listing_id"] for r in sample["sample"] if r["classification"] == "unrelated_evidenced" and
                     f["current"][r["listing_id"]]["audit_status"] != "confirmed_attestation_not_independent"]
    faults = sorted(source for source, status in f["round_source_status"].items() if status != "successful")
    reasons = []
    if not f["initial_cohort"]:
        reasons.append("initial_cohort_not_frozen")
    if not recent:
        reasons.append("no_successful_rounds_since_latest_evidence")
    if recent and recent[-1]["partial_stop"]:
        reasons.append("budget_fault_or_access_stop")
    if faults:
        reasons.append("unresolved_source_faults")
    if any(missing.values()):
        reasons.append("required_source_family_stratum_coverage_missing")
    if streak < p["consecutive_low_yield_rounds"]:
        reasons.append("insufficient_independent_successful_low_yield_rounds")
    if high or reported_backlog:
        reasons.append("high_priority_backlog_pending")
    if ownerless:
        reasons.append("ownerless_high_priority_backlog")
    if pending_audit:
        reasons.append("exclusion_audit_pending")
    if f["pending_relevant_ids"]:
        reasons.append("new_relevant_evidence_not_yet_observed_in_round")
    return {"status": "PARTIAL" if reasons else "SATURATED", "reason": reasons[0] if reasons else "bounded_scope_low_marginal_yield",
            "reasons": reasons, "consecutive_independent_low_yield_rounds": streak,
            "required_rounds": p["consecutive_low_yield_rounds"], "missing_coverage": missing,
            "high_priority_backlog": len(high), "ownerless_high_priority_backlog": len(ownerless),
            "pending_exclusion_audit_ids": pending_audit, "unresolved_source_faults": faults,
            "round_ids": [r["round_id"] for r in recent], "market_census": False,
            "independence_basis": "disjoint successful task IDs and distinct source/family/query acquisition paths; not semantic reviewer independence"}


def observe_round(f, document):
    """Append a measured round with aliases used by the schema-5 coordinator.

    Missing successful task IDs/query origins are recorded as incomplete
    independence evidence, not silently counted as independent success.
    Counts of new relevant candidates are derived from retained screenings as
    well as supplied IDs, so reporting zero cannot erase newly relevant work.
    """
    _basic(f)
    _require(isinstance(document, dict), "round object required")
    d = deepcopy(document)
    round_id = d.get("round_id")
    _require(isinstance(round_id, str) and round_id, "round_id required")
    digest = fingerprint(d)
    old = next((r for r in f["rounds"] if r["round_id"] == round_id), None)
    if old:
        _require(old["document_sha256"] == digest, "round ID reused with different evidence")
        return saturation(f)
    count = d.get("request_count", d.get("requests", 0))
    seconds = d.get("seconds", 0)
    _require(type(count) is int and count >= 0 and _number(seconds), "round measured requests/time required")
    source = d.get("source") or d.get("provider") or "unknown"
    family = d.get("family") or d.get("query_family") or "unknown"
    strata = _strings(d.get("strata", d.get("stratum", [])))
    task_ids = _strings(d.get("successful_task_ids", d.get("task_ids", [])))
    query_values = _strings(d.get("query_ids", d.get("queries", d.get("query", []))))
    origin = fingerprint({"source": source, "family": family,
                          "queries": sorted(competitors.normalize(q) for q in query_values)}) if query_values else None
    success = d.get("status") in {"ok", "success", "successful"} and count > 0 and seconds > 0
    if "successful_request_count" in d:
        success = success and d["successful_request_count"] == count
    if d.get("errors") or d.get("access_blocked"):
        success = False
    prior_tasks = {task for r in f["rounds"] for task in r["successful_task_ids"]}
    prior_origins = {r["origin_sha256"] for r in f["rounds"] if r["successful"]}
    coverage_qualified = bool(success and task_ids and len(task_ids) == count and origin)
    independent = bool(coverage_qualified and
                       not set(task_ids) & prior_tasks and origin not in prior_origins)
    ids = {}
    for key, aliases in (("new_ids", ("new_ids", "new_candidate_ids")),
                         ("relevant_ids", ("relevant_ids", "new_relevant_ids")),
                         ("unrelated_ids", ("unrelated_ids",)), ("uncertain_ids", ("uncertain_ids",))):
        value = next((d[a] for a in aliases if a in d), [])
        ids[key] = _strings(value)
        _require(set(ids[key]) <= set(f["nodes"]), "round references undiscovered listing")
    _require(all(f["current"][lid]["assessment"]["classification"] in RELEVANT for lid in ids["relevant_ids"]), "round relevant IDs lack relevance evidence")
    ids["relevant_ids"] = list(dict.fromkeys(ids["relevant_ids"] + [lid for lid in f["pending_relevant_ids"]
                            if f["current"][lid]["assessment"]["classification"] in RELEVANT]))
    previous_relevant = {lid for r in f["rounds"] for lid in r["relevant_ids"]}
    marginal = [lid for lid in ids["relevant_ids"] if lid not in previous_relevant]
    per_request = len(marginal) / count if count else None
    per_second = len(marginal) / seconds if seconds else None
    low = bool(per_request is not None and per_second is not None and
               per_request <= f["policy"]["max_relevant_per_request"] and per_second <= f["policy"]["max_relevant_per_second"])
    stop_reason = d.get("stop_reason")
    partial_stop = bool(stop_reason in _STOP_PARTIAL or any(word in str(stop_reason or "").lower()
                        for word in ("budget", "exhausted", "blocked", "unavailable", "error", "cancel")))
    backlog = d.get("high_priority_backlog", 0)
    _require(type(backlog) is int and backlog >= 0, "invalid high priority backlog")
    row = {"round_id": round_id, "source": source, "family": family, "strata": strata,
           "queries": query_values, "successful_task_ids": task_ids if success else [],
           "origin_sha256": origin, "request_count": count, "seconds": seconds,
           "status": d.get("status"), "successful": success, "coverage_qualified": coverage_qualified,
           "independent": independent,
           "low_yield": low, "relevant_per_request": per_request, "relevant_per_second": per_second,
           "marginal_relevant_ids": marginal, "new_relevant_count": len(marginal), **ids,
           "remaining_frontier": sum(c["eligible_now"] and not c["profiled"] for c in f["current"].values()),
           "reported_high_priority_backlog": backlog, "stop_reason": stop_reason,
           "partial_stop": partial_stop, "observed_at": d.get("observed_at"),
           "started_at": d.get("started_at"), "finished_at": d.get("finished_at"),
           "document_sha256": digest, "event_sequence": len(f["events"]) + 1}
    f["rounds"].append(row)
    f["pending_relevant_ids"] = []
    f["round_source_status"][source] = "successful" if success else d.get("status") or "unknown"
    _event(f, "round_observed", row, d.get("observed_at"))
    f["saturation"] = saturation(f)
    return deepcopy(f["saturation"])


def coverage(f):
    """Return immutable-initial and cumulative-current listing coverage together."""
    _basic(f)
    cohort = f["initial_cohort"] or {"listing_ids": [], "eligible_ids": [], "sha256": None}
    initial_ids, initial_eligible = set(cohort["listing_ids"]), set(cohort["eligible_ids"])
    rows = []
    for lid, node in f["nodes"].items():
        c = f["current"][lid]
        rows.append({"listing_id": lid, "provider": node["provider"], "package": node["package"],
                     "market": node["market"], "platform": node["platform"], "origin": node["origin"],
                     "parent_id": node["parent_id"], "family": node["family"], "stratum": node["stratum"],
                     "initial_cohort": lid in initial_ids, "initial_eligible": lid in initial_eligible,
                     "classification": c["assessment"]["classification"], "disposition": c["disposition"],
                     "reason": c["reason"], "eligible_now": c["eligible_now"], "ever_eligible": c["ever_eligible"],
                     "profiled": c["profiled"], "owner": c["owner"], "cost": deepcopy(c["cost"]),
                     "evidence_ids": list(c["evidence_ids"]), "assessment_sha256": fingerprint(c["assessment"]),
                     "audit_status": c["audit_status"], "expansion_allowed": allow_expansion(f, lid)})
    current = [r for r in rows if r["eligible_now"]]
    first_usable = sum(f["current"][lid]["profiled"] for lid in initial_eligible)
    current_usable = sum(r["profiled"] for r in current)
    high, ownerless = _backlog(f)
    stats = defaultdict(lambda: {"rounds": 0, "requests": 0, "seconds": 0.0, "new_listings": 0,
                                "new_relevant": 0, "unrelated": 0, "uncertain": 0, "successful_rounds": 0})
    for r in f["rounds"]:
        for stratum in r["strata"] or ["unknown"]:
            group = stats[(r["source"], r["family"], stratum)]
            group["rounds"] += 1
            group["requests"] += r["request_count"]
            group["seconds"] += r["seconds"]
            group["new_listings"] += len(r["new_ids"])
            group["new_relevant"] += r["new_relevant_count"]
            group["unrelated"] += len(r["unrelated_ids"])
            group["uncertain"] += len(r["uncertain_ids"])
            group["successful_rounds"] += int(r["successful"])
    by_stratum = [{"source": k[0], "family": k[1], "stratum": k[2], **v,
                   "relevant_per_request": v["new_relevant"] / v["requests"] if v["requests"] else None,
                   "relevant_per_second": v["new_relevant"] / v["seconds"] if v["seconds"] else None}
                  for k, v in sorted(stats.items())]
    return {"schema_version": SCHEMA, "initial_cohort_sha256": cohort["sha256"],
            "initial_listing_count": len(initial_ids), "initial_eligible_count": len(initial_eligible),
            "initial_usable_count": first_usable,
            "initial_coverage_ratio": first_usable / len(initial_eligible) if initial_eligible else None,
            "current_listing_count": len(rows), "current_eligible_count": len(current),
            "current_usable_count": current_usable,
            "current_coverage_ratio": current_usable / len(current) if current else None,
            "total_usable_count": sum(r["profiled"] for r in rows),
            "newly_discovered_count": len(set(f["nodes"]) - initial_ids) if f["initial_cohort"] else 0,
            "package_identifier_groups": len({(n["market"], n["platform"], n["package"]) for n in f["nodes"].values()}),
            "canonical_attestations": len({x["canonical_id"] for x in f["canonical_bindings"]}),
            "independently_verified_products": 0, "raw_observation_count": sum(c["observations"] for c in f["current"].values()),
            "dispositions": dict(Counter(r["disposition"] for r in rows)),
            "pending_count": sum(r["eligible_now"] and not r["profiled"] for r in rows),
            "blocked_count": sum(r["disposition"] == "access_blocked" for r in rows),
            "excluded_count": sum(r["classification"] == "unrelated_evidenced" for r in rows),
            "user_excluded_count": sum(r["disposition"] == "user_excluded" for r in rows),
            "deferred_count": sum(r["disposition"].startswith("deferred_related_") for r in rows),
            "allocated_count": sum(bool(r["owner"]) for r in rows),
            "scope_uncertain_count": sum(r["profiled"] and r["classification"] == "uncertain" for r in rows),
            "high_priority_backlog": len(high), "ownerless_high_priority_backlog": len(ownerless),
            "high_priority_ids": high, "exclusion_audit": audit_sample(f),
            "cost": {key: sum(r["cost"][key] for r in rows) for key in ("requests", "seconds", "records")},
            "per_source_family_stratum": by_stratum,
            "saturation": saturation(f), "rows": rows, "every_listing_accounted": len(rows) == len(f["nodes"]),
            "denominator_note": "initial eligible IDs are immutable; current eligibility changes only with explicit evidence or user disposition; listing counts are not canonical products"}


def verify(f):
    """Verify append-only history anchors and the materialized projection offline."""
    _basic(f)
    previous = None
    node_hashes, edge_hashes, heads, evidence_hashes, validation_hashes = {}, {}, {}, defaultdict(list), defaultdict(list)
    sources, queries, round_rows, audits, identities, dispatches = {}, {}, [], [], [], []
    rejected, pending_relevant, epoch = [], [], 0
    initial_hash = None
    scope_hash, policy_hash = None, None
    dispatch_count = rare_dispatch = 0
    for sequence, event in enumerate(f["events"], 1):
        core = {k: v for k, v in event.items() if k != "sha256"}
        _require(event.get("sequence") == sequence and event.get("previous_sha256") == previous and
                 fingerprint(core) == event.get("sha256"), "frontier event chain mismatch")
        previous = event["sha256"]
        d, kind = event["data"], event["kind"]
        if kind == "configured":
            scope_hash, policy_hash = d["scope_sha256"], d["policy_sha256"]
        elif kind == "scope_revised":
            _require(d["previous_scope_sha256"] == scope_hash, "scope history mismatch")
            scope_hash = d["scope_sha256"]
        elif kind == "listing_registered":
            _require(d["listing_id"] not in node_hashes, "duplicate immutable node")
            node_hashes[d["listing_id"]] = d["node_sha256"]
        elif kind == "edge_registered":
            _require(d["edge_id"] not in edge_hashes, "duplicate immutable edge")
            edge_hashes[d["edge_id"]] = d["edge_sha256"]
        elif kind == "source_registered":
            sources[d["node_id"]] = d
        elif kind == "query_registered":
            queries[d["node_id"]] = d
        elif kind == "evidence_retained":
            evidence_hashes[d["listing_id"]].append(d["record_sha256"])
        elif kind == "pdp_validation_retained":
            validation_hashes[d["listing_id"]].append((d["validation_sha256"], d["profile_sha256"]))
        elif kind == "initial_cohort_frozen":
            _require(initial_hash is None, "initial cohort frozen twice")
            initial_hash = d["sha256"]
        elif kind == "round_observed":
            round_rows.append(d)
        elif kind == "audit_result_recorded":
            audits.append(d)
        elif kind == "identity_attested":
            identities.append(d)
        elif kind == "listing_rejected":
            rejected.append(d)
        elif kind in {"profile_invalidated", "listing_reinstated"}:
            pending_relevant = [lid for lid in pending_relevant if lid != d["listing_id"]]
        elif kind == "frontier_reopened":
            epoch = sequence
            if d["reason"] == "new_relevant_evidence" and d["listing_id"] not in pending_relevant:
                pending_relevant.append(d["listing_id"])
        if kind == "round_observed":
            pending_relevant = []
        if "projection_sha256" in d:
            heads[d["listing_id"]] = d["projection_sha256"]
        if kind == "disposition_recorded":
            dispatch_count, rare_dispatch = d["dispatch_count"], d["rare_dispatch_count"]
            if d.get("dispatch_record"):
                dispatches.append(d["dispatch_record"])
    _require(scope_hash == f["scope_sha256"] == fingerprint(f["scope"]) and
             policy_hash == f["policy_sha256"] == fingerprint(f["policy"]), "frontier scope/policy drift")
    _require(set(f["nodes"]) == set(node_hashes) == set(f["current"]) == set(f["evidence"]) == set(f["profile_validations"]), "frontier lost listing")
    for lid, node in f["nodes"].items():
        _require(node_hashes[lid] == fingerprint(node), "immutable discovery node changed")
        _require(heads[lid] == fingerprint(f["current"][lid]), "frontier projection drift")
        records = f["evidence"][lid]
        _require([x["sha256"] for x in records] == evidence_hashes[lid] and all(x["sha256"] == fingerprint(x["record"]) for x in records), "retained evidence drift")
        validations = f["profile_validations"][lid]
        _require([(x["sha256"], x["profile_sha256"]) for x in validations] == validation_hashes[lid] and
                 all(x["sha256"] == fingerprint(x["record"]) and x["profile_sha256"] == fingerprint(x["record"]["profile"])
                     and x["profile_sha256"] in evidence_hashes[lid] for x in validations), "PDP validation evidence drift")
    _require(len(f["edges"]) == len(edge_hashes) and all(edge_hashes.get(e["edge_id"]) == fingerprint(e) for e in f["edges"]), "immutable edge changed")
    _require(f["edge_index"] == {e["edge_id"]: i for i, e in enumerate(f["edges"])}, "edge index drift")
    _require(f["sources"] == sources and f["queries"] == queries, "source/query node drift")
    _require(f["rounds"] == round_rows and f["audit_results"] == audits and f["canonical_bindings"] == identities, "round/audit/identity history drift")
    _require(f["dispatch_count"] == dispatch_count and f["rare_dispatch_count"] == rare_dispatch and
             f["dispatches"] == dispatches, "dispatch quota ledger drift")
    _require(f["rejected_observations"] == rejected and f["pending_relevant_ids"] == pending_relevant and
             f["epoch_start_sequence"] == epoch, "frontier progress history drift")
    adjacency, per_parent, per_root = {}, {}, {}
    for edge in f["edges"]:
        if edge["origin"] == "related" and edge["parent_id"] and not edge["cycle"]:
            adjacency.setdefault(edge["parent_id"], [])
            if edge["target_id"] not in adjacency[edge["parent_id"]]:
                adjacency[edge["parent_id"]].append(edge["target_id"])
        if edge["origin"] == "related" and edge["expansion_active"]:
            parent = edge["parent_id"]
            root = f["nodes"][edge["target_id"]]["root_id"]
            per_parent[parent] = per_parent.get(parent, 0) + 1
            per_root[root] = per_root.get(root, 0) + 1
    _require(f["adjacency"] == adjacency and f["related_by_parent"] == per_parent and
             f["related_by_root"] == per_root, "graph bound index drift")
    source_status = {r["source"]: "successful" if r["successful"] else r["status"] or "unknown" for r in f["rounds"]}
    _require(f["round_source_status"] == source_status, "source round status drift")
    if initial_hash:
        c = f["initial_cohort"]
        _require(c is not None and initial_hash == c.get("sha256") == fingerprint({k: v for k, v in c.items() if k != "sha256"}) and
                 set(c["eligible_ids"]) <= set(c["listing_ids"]) <= set(f["nodes"]), "immutable initial cohort changed")
    else:
        _require(f["initial_cohort"] is None, "unlogged initial cohort")
    return f
