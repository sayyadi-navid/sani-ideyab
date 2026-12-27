"""Deterministic, raw-preserving review QA and bounded stratified selection.

This module makes no network/model calls and does not infer a review's author,
commercial authenticity, semantic truth or independent product identity. Text
equality identifies shared text only. Length/repetition checks are structural;
irrelevance requires a supplied, reasoned assessment. Positive and counter text
are both eligible. Missing ratings, dates and sources remain visibly unknown.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime
import re
import unicodedata

from evidence import key as evidence_key, normalize_ingest_date, validate
from .models import fingerprint


VERSION = "review-quality-1.10-v1"
_TRANSLATION = str.maketrans("كي۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "کی01234567890123456789")
_WORDS = re.compile(r"[^\W_]+", re.UNICODE)


def _normalized_text(value):
    value = unicodedata.normalize("NFKC", value).translate(_TRANSLATION).replace("\u200c", " ")
    return " ".join(_WORDS.findall(value.casefold()))


def _day(value):
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _int_option(value, name, *, minimum=0, allow_none=True):
    if value is None and allow_none:
        return
    if type(value) is not int or value < minimum:
        raise ValueError(name + ": bounded nonnegative integer required")


def _freshness(published, reference, recent_days):
    day = _day(published)
    if day is None or reference is None:
        return "unknown"
    elapsed = (reference - day).days
    if elapsed < 0:
        return "future"
    if elapsed <= recent_days:
        return "recent"
    return "established" if elapsed <= 365 else "historical"


def _distribution(candidates):
    result = {key: Counter() for key in ("source", "product", "rating", "freshness")}
    for candidate in candidates:
        row = candidate["row"]
        result["source"][row["source"]] += 1
        result["product"][row["scope"]] += 1
        result["rating"][candidate["rating"]] += 1
        result["freshness"][candidate["freshness"]] += 1
    return {key: dict(sorted(values.items())) for key, values in result.items()}


def _assessments(relevance):
    if relevance is None:
        return {}
    if not isinstance(relevance, dict):
        raise ValueError("relevance must be an evidence-ID assessment mapping")
    result = {}
    for evidence_id, assessment in relevance.items():
        if not isinstance(evidence_id, str) or not evidence_id or not isinstance(assessment, dict):
            raise ValueError("relevance requires evidence IDs and assessment objects")
        if assessment.get("status") not in ("relevant", "irrelevant", "unknown"):
            raise ValueError("invalid relevance status")
        if assessment["status"] != "unknown" and (not isinstance(assessment.get("reason"), str) or not assessment["reason"].strip()):
            raise ValueError("relevance determination requires an explicit reason")
        result[evidence_id] = deepcopy(assessment)
    return result


def audit_reviews(rows, *, max_records=None, per_product_cap=None, as_of=None,
                  min_chars=12, min_tokens=3, relevance=None, recent_days=90,
                  required_sources=(), required_ratings=(1, 2, 3, 4, 5), public_text=False):
    """Return selected rows and a sealed audit without mutating raw observations.

    ``rows`` may contain bare evidence-v1 records or wrappers with ``row``,
    ``row_sha256`` and ``receipt_id``. A wrapper hash mismatch is never admitted.
    Input dates are normalized only in a derived copy using the existing ingest
    normalizer; all raw IDs, URLs, dates and receipt bindings remain in the audit.

    Meaningful means passing the declared length/repetition screen and not being
    explicitly labelled irrelevant. It is not semantic adjudication. Relevance
    decisions must be supplied as ``{evidence_id: {status, reason, ...}}``.
    Without decisions the semantic gate remains ``review_required``.

    Selection uses one normalized text per market/dataset, round-robin fairness
    by declared product scope then rating/source/freshness strata. Product scope
    is a sampling key, not verified canonical identity. All star values, including
    unknown, remain eligible. The method is deterministic, not random population
    sampling, and never claims unique people from shared or different text.
    """
    if not isinstance(rows, list):
        raise ValueError("rows must be a list")
    _int_option(max_records, "max_records")
    _int_option(per_product_cap, "per_product_cap")
    _int_option(min_chars, "min_chars", minimum=1, allow_none=False)
    _int_option(min_tokens, "min_tokens", minimum=1, allow_none=False)
    _int_option(recent_days, "recent_days", minimum=1, allow_none=False)
    if recent_days > 365:
        raise ValueError("recent_days must not exceed the established one-year bucket")
    if (not isinstance(required_sources, (list, tuple)) or
            any(not isinstance(s, str) or not s for s in required_sources)):
        raise ValueError("required_sources must be source names")
    if (not isinstance(required_ratings, (list, tuple)) or
            any(type(n) is not int or not 1 <= n <= 5 for n in required_ratings)):
        raise ValueError("required_ratings must contain integers 1..5")
    assessments = _assessments(relevance)
    # This binding deliberately includes wrapper receipt/hash fields and order.
    raw_binding = fingerprint(rows)
    raw_records = [item.get("row") if isinstance(item, dict) and "row" in item else item for item in rows]
    if as_of is not None:
        reference = _day(as_of)
        if reference is None:
            raise ValueError("as_of must be an explicit ISO date or timestamp")
        as_of_basis = "explicit_reference"
    else:
        dates = [_day(r.get("observed_at")) for r in raw_records if isinstance(r, dict)]
        dates = [d for d in dates if d is not None]
        reference = max(dates) if dates else None
        as_of_basis = "maximum_observed_date" if reference is not None else "unknown"

    dispositions, valid = [], []
    raw_reviews = 0
    actor_keys = set()
    for index, (item, original) in enumerate(zip(rows, raw_records)):
        wrapper = item if isinstance(item, dict) and "row" in item else {}
        row = original if isinstance(original, dict) else {}
        raw_sha = fingerprint(original)
        disposition = {"raw_index": index, "evidence_id": row.get("evidence_id"),
                       "raw_sha256": raw_sha, "supplied_raw_sha256": wrapper.get("row_sha256"),
                       "receipt_id": wrapper.get("receipt_id"), "source": row.get("source"),
                       "source_id": row.get("source_id"), "scope": row.get("scope"),
                       "url": row.get("url"), "observed_at": row.get("observed_at"),
                       "published_at_raw": row.get("published_at_raw", row.get("published_at")),
                       "raw_published_at": row.get("published_at"), "published_at": None,
                       "status": "eligible", "derived_sha256": None,
                       "semantic_relevance": "unknown", "text_quality": "not_assessed"}
        dispositions.append(disposition)
        if row.get("kind") == "review":
            raw_reviews += 1
        if wrapper.get("row_sha256") is not None and wrapper["row_sha256"] != raw_sha:
            disposition["status"] = "raw_hash_mismatch"
            continue
        normalized = normalize_ingest_date(deepcopy(original))
        errors = validate(normalized)
        if errors:
            disposition.update(status="invalid_schema", errors=errors)
            continue
        if row["kind"] != "review":
            disposition["status"] = "not_review"
            continue
        text = _normalized_text(normalized["text"])
        tokens = [word for word in text.split() if any(ch.isalpha() for ch in word)]
        letters = sum(ch.isalnum() for ch in text)
        quality = "structurally_meaningful"
        if not tokens:
            quality = "empty_text"
        elif letters < min_chars or len(tokens) < min_tokens:
            quality = "short_text"
        elif not public_text and len(set(tokens)) < 2:
            quality = "low_information_text"
        assessment = assessments.get(normalized["evidence_id"], {"status": "unknown"})
        disposition.update(published_at=normalized.get("published_at"),
                           date_metadata=deepcopy(normalized.get("date_metadata")),
                           normalized_text_sha256=fingerprint(text), text_quality=quality,
                           semantic_relevance=assessment["status"], relevance_assessment=deepcopy(assessment))
        if assessment["status"] == "irrelevant":
            disposition["status"] = "irrelevant"
        elif quality != "structurally_meaningful":
            disposition["status"] = quality
        rating = str(normalized.get("stars")) if normalized.get("stars") is not None else "unknown"
        freshness = _freshness(normalized.get("published_at"), reference, recent_days)
        candidate = {"index": index, "row": normalized, "text": text,
                     "text_key": (normalized["market"], normalized["dataset"], text),
                     "product_key": (normalized["market"], normalized["dataset"], normalized["scope"]),
                     "rating": rating, "freshness": freshness,
                     "order": fingerprint([normalized.get(k) for k in ("market","dataset","source","scope","source_id","text","stars","published_at")]+[normalized.get("source_id") or normalized.get("evidence_id")]), "assessment": assessment}
        if public_text:
            disposition.update(version=row.get('version'),path=row['structural_path'],wire_sha256=row['wire_sha256'],
                               receipt_sha256=row['receipt_sha256'],source_date_raw=row.get('source_date_raw'))
            candidate["order"] = (not bool(row.get("source_id")),not bool(row.get("version")),
                                  not bool(row.get("published_at")),fingerprint([row["scope"],row["source"],
                                  row["text"],row.get("stars"),row["structural_path"]]))
        valid.append(candidate)
        disposition["sampling_strata"] = {"source": normalized["source"], "product": normalized["scope"],
                                          "rating": rating, "freshness": freshness}
        if normalized.get("actor_key"):
            actor_keys.add((normalized["market"], normalized["dataset"], normalized["source"], normalized["actor_key"]))

    # Union stable record identities and evidence-ID bindings before text sampling.
    # A changed text/rating/date for one identity is a visible review conflict.
    parents = list(range(len(valid)))

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parents[rb] = ra

    ids, stable_ids = {}, {}
    for i, candidate in enumerate(valid):
        row = candidate["row"]
        eid = (row["market"], row["dataset"], row["evidence_id"])
        key = eid if public_text and not row.get("source_id") else evidence_key(row)
        for value, mapping in ((eid, ids), (key, stable_ids)):
            if value in mapping:
                union(i, mapping[value])
            else:
                mapping[value] = i
    identity_groups = defaultdict(list)
    for i, candidate in enumerate(valid):
        identity_groups[find(i)].append(candidate)
    identity_conflicts = 0
    duplicate_ids = 0
    for group in identity_groups.values():
        signatures = {fingerprint({"source": c["row"]["source"], "scope": c["row"]["scope"],
                                   "source_id": c["row"].get("source_id"), "text": c["text"],
                                   "stars": c["row"].get("stars"), "date": c["row"].get("published_at")})
                      for c in group}
        if len(signatures) > 1:
            identity_conflicts += 1
            for candidate in group:
                dispositions[candidate["index"]]["status"] = "identity_conflict"
            continue
        ordered = sorted(group, key=lambda c: (dispositions[c["index"]]["status"] != "eligible", c["order"], c["index"]))
        for candidate in ordered[1:]:
            dispositions[candidate["index"]].update(status="duplicate_id",
                                                     duplicate_of=ordered[0]["row"]["evidence_id"])
            duplicate_ids += 1

    eligible = [c for c in valid if dispositions[c["index"]]["status"] == "eligible"]
    text_groups = defaultdict(list)
    for candidate in eligible:
        text_groups[candidate["text_key"]].append(candidate)
    for group in text_groups.values():
        group.sort(key=lambda c: (c["order"], c["index"]))

    # Small stratum queues avoid repeatedly scanning all raw observations. The
    # next head in a queue is stable even if the input arrives in another order.
    buckets = defaultdict(list)
    for candidate in sorted(eligible, key=lambda c: (c["order"], c["index"])):
        key = (candidate["product_key"], candidate["row"]["source"], candidate["rating"], candidate["freshness"])
        buckets[key].append(candidate)
    offsets = Counter()
    products, ratings, sources, freshness_counts = Counter(), Counter(), Counter(), Counter()
    selected, selected_texts = [], set()
    limit = len(text_groups) if max_records is None else min(max_records, len(text_groups))
    while len(selected) < limit:
        best, best_score = None, None
        for key, bucket in buckets.items():
            product, source, rating, fresh = key
            if per_product_cap is not None and products[product] >= per_product_cap:
                continue
            at = offsets[key]
            while at < len(bucket) and bucket[at]["text_key"] in selected_texts:
                at += 1
            offsets[key] = at
            if at == len(bucket):
                continue
            candidate = bucket[at]
            score = (products[product], ratings[rating], sources[source], freshness_counts[fresh], candidate["order"])
            if best_score is None or score < best_score:
                best, best_score = candidate, score
        if best is None:
            break
        selected.append(best)
        selected_texts.add(best["text_key"])
        products[best["product_key"]] += 1
        ratings[best["rating"]] += 1
        sources[best["row"]["source"]] += 1
        freshness_counts[best["freshness"]] += 1

    representatives = {c["text_key"]: c for c in selected}
    groups_output = []
    cross_posts = 0
    duplicates_text = 0
    for key, group in sorted(text_groups.items()):
        representative = representatives.get(key, group[0])
        chosen = key in representatives
        source_scopes = sorted({(c["row"]["source"], c["row"]["scope"]) for c in group})
        possible_cross_post = len(source_scopes) > 1
        cross_posts += int(possible_cross_post)
        for candidate in group:
            disposition = dispositions[candidate["index"]]
            if candidate is representative:
                if chosen:
                    disposition.update(status="retained", derived_sha256=fingerprint(candidate["row"]))
                elif per_product_cap is not None and products[candidate["product_key"]] >= per_product_cap:
                    disposition["status"] = "product_sample_cap"
                else:
                    disposition["status"] = "record_budget"
            else:
                same_scope = (candidate["row"]["source"], candidate["row"]["scope"]) == (representative["row"]["source"], representative["row"]["scope"])
                disposition.update(status="duplicate_text_same_scope" if same_scope else "possible_cross_post",
                                   duplicate_of=representative["row"]["evidence_id"])
                duplicates_text += 1
            if possible_cross_post:
                disposition["possible_cross_post"] = True
        groups_output.append({"market": key[0], "dataset": key[1], "text_sha256": fingerprint(key[2]),
                              "evidence_ids": sorted({c["row"]["evidence_id"] for c in group}),
                              "raw_indices": sorted(c["index"] for c in group),
                              "source_scopes": [{"source": source, "scope": scope} for source, scope in source_scopes],
                              "possible_cross_post": possible_cross_post,
                              "rating_distribution": dict(Counter(c["rating"] for c in group)),
                              "rating_conflict": len({c["rating"] for c in group})>1,
                              "selected_evidence_id": representative["row"]["evidence_id"] if chosen else None,
                              "author_identity": "unknown"})

    statuses = Counter(d["status"] for d in dispositions)
    selected_rows = [deepcopy(c["row"]) for c in selected]
    selected_distribution = _distribution(selected)
    available_distribution = _distribution([group[0] for group in text_groups.values()])
    available_observations = _distribution(eligible)
    relevant_unique = sum(any(c["assessment"]["status"] == "relevant" for c in group) for group in text_groups.values())
    dated = sum(c["freshness"] not in ("unknown", "future") for c in selected)
    meaningful = len(text_groups)
    result = {"schema_version": 1, "rule_version": VERSION, "raw_rows_sha256": raw_binding,
              "raw_count": len(rows), "raw_review_count": raw_reviews,
              "valid_review_observations": len(valid), "identity_conflicts": identity_conflicts,
              "duplicate_id_count": duplicate_ids, "duplicate_text_count": duplicates_text,
              "unique_normalized_texts": len({c["text_key"] for c in valid if c["text"]}),
              "meaningful_unique_count": meaningful, "meaningful_unique_texts": meaningful,
              "meaningful_relevant_unique_texts": relevant_unique,
              "retained_count": len(selected), "selected_unique_texts": len(selected),
              "selected_rows": selected_rows, "dispositions": dispositions, "text_groups": groups_output,
              "possible_cross_post_groups": cross_posts, "independent_authors": None,
              "documented_actor_keys": len(actor_keys),
              "short_count": statuses["short_text"], "irrelevant_count": statuses["irrelevant"],
              "disposition_counts": dict(sorted(statuses.items())),
              "selected_distribution": selected_distribution, "available_distribution": available_distribution,
              "available_observation_distribution": available_observations,
              "as_of": reference.isoformat() if reference else None, "as_of_basis": as_of_basis,
              "normalized_date_count": dated, "normalized_date_denominator": len(selected),
              "normalized_date_ratio": dated / len(selected) if selected else None,
              "missing_rating_strata": sorted(set(required_ratings) - {int(s) for s in selected_distribution["rating"] if s != "unknown"}),
              "missing_sources": sorted(set(required_sources) - set(selected_distribution["source"])),
              "semantic_relevance_status": "review_required",
              "population_representative": False,
              "sampling": {"method": "deterministic product-scope then rating/source/freshness fairness",
                           "max_records": max_records, "per_product_cap": per_product_cap,
                           "min_chars": min_chars, "min_tokens": min_tokens, "recent_days": recent_days,
                           "product_identity_basis": "declared scope, not independently verified canonical product",
                           "cross_post_rule": "one normalized text per market/dataset; shared text does not imply shared author"},
              "limitations": ["Meaningful is a structural text screen, not semantic adjudication.",
                              "Possible cross-posts are shared normalized text, not proof of copied authorship.",
                              "Dates without explicit evidence remain unknown; future dates are not treated as fresh.",
                              "Balanced selection is a disclosed sample, not population prevalence or proof of coverage.",
                              "Missing sources and rating strata are evidence gaps, not zero population reviews.",
                              "Independent semantic review and market gates remain required."]}
    result["audit_sha256"] = fingerprint(result)
    return result
