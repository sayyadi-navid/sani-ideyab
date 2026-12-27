"""Deterministic annotation QA, evidence-backed scores, and evaluation.
LLM annotations are external derived judgments, never raw evidence.
"""
from collections import Counter
from evidence import key
import math
LABELS = {'pain', 'delight', 'feature_request', 'workaround', 'pricing', 'support', 'trust', 'performance', 'usability', 'purchase_intent', 'churn', 'integration', 'quality', 'other', 'fulfillment', 'preexisting_problem', 'missing_feature', 'fit', 'value_perception'}
FACETS={'product','delivery','packaging','seller_service','purchase_process','existing_need','other'}
SENTIMENTS = {'positive', 'negative', 'neutral', 'mixed', 'unknown'}
WEIGHTS = {'demand': 20, 'pain': 15, 'payments': 25, 'gap': 15, 'distribution': 15, 'feasibility': 10}
DECISIONS = {'pass', 'fail', 'unknown'}
GATES = {'legal_access', 'reachable_buyer', 'credible_gap', 'paid_validation', 'unit_economics'}

def unique_rows(rows):
    seen = {}
    for r in rows:
        seen.setdefault(key(r), r)
    return list(seen.values())

def annotation_map(rows, annotations):
    ids = {r['evidence_id'] for r in rows}
    if len(ids) != len(rows):
        raise ValueError('evidence ID collision')
    found = {}
    for a in annotations:
        if not isinstance(a, dict):
            raise ValueError('annotation must be object')
        i = a.get('evidence_id')
        if i not in ids or i in found:
            raise ValueError('unknown or duplicate evidence_id')
        labels = a.get('labels')
        if not isinstance(labels, list) or not labels or any((not isinstance(x, str) or x not in LABELS for x in labels)) or (len(set(labels)) != len(labels)):
            raise ValueError('invalid labels')
        if a.get('sentiment') not in SENTIMENTS:
            raise ValueError('invalid sentiment')
        if not isinstance(a.get('rationale'), str) or not a['rationale'].strip():
            raise ValueError('rationale required')
        if "facets" in a:
            facets=a["facets"]
            if not isinstance(facets,list) or not facets:raise ValueError("invalid facets")
            targets=set()
            for f in facets:
                if not isinstance(f,dict) or f.get("target") not in FACETS or f["target"] in targets or f.get("polarity") not in SENTIMENTS or not isinstance(f.get("rationale"),str) or not f["rationale"].strip():
                    raise ValueError("invalid or duplicate facet")
                targets.add(f["target"])
        found[i] = a
    return found

def summarize(rows, annotations):
    rows = unique_rows(rows)
    mapped = annotation_map(rows, annotations)
    groups = {}
    for r in rows:
        k = (r['market'], r['dataset'], r['source'], r['kind'], str(r.get('stars') or 'unknown'))
        g = groups.setdefault(k, {'available': 0, 'annotated': 0, 'labels': Counter(), 'sentiment': Counter()})
        g['available'] += 1
        if r['evidence_id'] in mapped:
            a = mapped[r['evidence_id']]
            g['annotated'] += 1
            g['labels'].update(a['labels'])
            g['sentiment'][a['sentiment']] += 1
    return {'available': len(rows), 'annotated': len(mapped), 'groups': [dict(market=k[0], dataset=k[1], source=k[2], kind=k[3], stars=k[4], **g) for k, g in sorted(groups.items())], 'note': 'Label frequency denominators are annotated records in each group, not market prevalence. Multiple labels can overlap.'}

def evaluate(rows, gold, predicted):
    rows = unique_rows(rows)
    g = annotation_map(rows, gold)
    p = annotation_map(rows, predicted)
    if not g:
        raise ValueError('nonempty reference annotations required')
    labels = {x: {'tp': 0, 'fp': 0, 'fn': 0} for x in sorted(LABELS)}
    matched = 0
    sentiment_correct = 0
    exact = 0
    for i, truth in g.items():
        guess = p.get(i)
        tl = set(truth['labels'])
        gl = set(guess['labels']) if guess else set()
        if guess:
            matched += 1
            sentiment_correct += truth['sentiment'] == guess['sentiment']
            exact += tl == gl
        for x in tl & gl:
            labels[x]['tp'] += 1
        for x in gl - tl:
            labels[x]['fp'] += 1
        for x in tl - gl:
            labels[x]['fn'] += 1

    def metrics(v):
        tp, fp, fn = (v['tp'], v['fp'], v['fn'])
        return {**v, 'precision': tp / (tp + fp) if tp + fp else None, 'recall': tp / (tp + fn) if tp + fn else None, 'f1': 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}
    totals = {k: sum((v[k] for v in labels.values())) for k in ('tp', 'fp', 'fn')}
    return {'reference_count': len(g), 'predicted_count': matched, 'coverage': matched / len(g), 'abstained': len(g) - matched, 'sentiment_accuracy_all_reference': sentiment_correct / len(g), 'exact_label_match_all_reference': exact / len(g), 'micro': metrics(totals), 'per_label': {k: metrics(v) for k, v in labels.items()}, 'note': 'Reference labels require independent human review for a genuine accuracy claim. Synthetic fixtures test mechanics only.'}

def agreement(rows, reviewer_a, reviewer_b):
    """Symmetric agreement; neither reviewer is a source of ground truth."""
    rows=unique_rows(rows)
    a=annotation_map(rows,reviewer_a)
    b=annotation_map(rows,reviewer_b)
    common=sorted(set(a)&set(b))
    if not common:raise ValueError("no paired annotations")
    n=len(common)
    same_sentiment=sum(a[i]["sentiment"]==b[i]["sentiment"] for i in common)
    c_a=Counter(a[i]["sentiment"] for i in common); c_b=Counter(b[i]["sentiment"] for i in common)
    observed=same_sentiment/n
    expected=sum(c_a[x]*c_b[x] for x in SENTIMENTS)/(n*n)
    exact=0; shared=0; a_only=0; b_only=0; jaccard=0.0; disagreements=[]
    for i in common:
        la=set(a[i]["labels"]);lb=set(b[i]["labels"])
        exact+=la==lb;shared+=len(la&lb);a_only+=len(la-lb);b_only+=len(lb-la)
        jaccard+=len(la&lb)/len(la|lb)
        if la!=lb or a[i]["sentiment"]!=b[i]["sentiment"]:
            disagreements.append({"evidence_id":i,"sentiment_a":a[i]["sentiment"],"sentiment_b":b[i]["sentiment"],"labels_only_a":sorted(la-lb),"labels_only_b":sorted(lb-la)})
    return {"available":len(rows),"reviewer_a_count":len(a),"reviewer_b_count":len(b),"paired_count":n,
            "sentiment_agreement":observed,"cohen_kappa":(observed-expected)/(1-expected) if expected!=1 else None,
            "exact_label_agreement":exact/n,"mean_jaccard":jaccard/n,"symmetric_micro_f1":2*shared/(2*shared+a_only+b_only),
            "disagreements":disagreements,"note":"Independent LLM agreement only. Not accuracy, market representativeness, or human gold validation."}

def scorecard(rows, proposal, *, apply_credibility=True):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows)
    """No speculative ranking if required criteria unknown; not a profit forecast."""
    rows = unique_rows(rows)
    ids = {r['evidence_id'] for r in rows}
    cohorts = {(r['market'], r['dataset']) for r in rows}
    if len(cohorts) > 1:
        raise ValueError('score one market and data cohort at a time')
    if len(ids) != len(rows):
        raise ValueError('evidence ID collision')
    if not isinstance(proposal.get('idea'), str) or not proposal['idea'].strip():
        raise ValueError('idea required')
    criteria = proposal.get('criteria', {})
    gates = proposal.get('gates', {})
    if set(criteria) - set(WEIGHTS) or set(gates) - GATES:
        raise ValueError('unknown criteria or gate')

    def refs(x):
        ref = x.get('evidence_ids', [])
        if not isinstance(ref, list) or any((not isinstance(i, str) or i not in ids for i in ref)):
            raise ValueError('unverified evidence reference')
        return ref
    low = 0.0
    coverage = 0
    detail = {}
    for name, w in WEIGHTS.items():
        c = criteria.get(name, {})
        value = c.get('score')
        if value is None:
            detail[name] = {'score': None, 'weight': w, 'evidence_ids': refs(c)}
            continue
        if type(value) not in (int, float) or not 0 <= value <= 10 or not math.isfinite(value):
            raise ValueError('score 0..10')
        if not refs(c) or not isinstance(c.get('rationale'), str) or (not c['rationale'].strip()):
            raise ValueError('known score requires evidence and rationale')
        low += value * w / 100
        coverage += w
        detail[name] = {**c, 'weight': w}
    gate_status = {}
    for name in sorted(GATES):
        g = gates.get(name, {})
        status = g.get('status', 'unknown')
        if status not in DECISIONS:
            raise ValueError('invalid gate status')
        if status != 'unknown' and (not refs(g) or not g.get('rationale')):
            raise ValueError('known gate requires evidence and rationale')
        if name == 'paid_validation' and status == 'pass':
            proofs = {r['evidence_id'] for r in rows if r['dataset'] == 'real' and r['kind'] == 'purchase' and ((r.get('payment_level') or 0) >= 4)}
            if not proofs.intersection(refs(g)):
                status = 'unknown'
        gate_status[name] = {'status': status, 'evidence_ids': refs(g), 'rationale': g.get('rationale')}
    verdict = 'VALIDATE'
    if gate_status['legal_access']['status'] == 'fail' or gate_status['reachable_buyer']['status'] == 'fail':
        verdict = 'SKIP'
    elif any((g['status'] == 'fail' for g in gate_status.values())):
        verdict = 'PIVOT'
    elif coverage == 100 and low >= 7 and all((g['status'] == 'pass' for g in gate_status.values())) and cohorts and (next(iter(cohorts))[1] == 'real'):
        verdict = 'BUILD_CANDIDATE'
    result = {'idea': proposal['idea'], 'score': round(low, 3) if coverage == 100 else None, 'score_range': [round(low, 3), round(low + (100 - coverage) / 10, 3)], 'coverage_percent': coverage, 'criteria': detail, 'gates': gate_status, 'verdict': verdict, 'note': 'Scores reflect documented judgments, not verified market size or promised profit. BUILD_CANDIDATE still requires user decision.'}

    if apply_credibility and cohorts and next(iter(cohorts))[1] == 'real':
        from .credibility import identity_audit, claim_audit, qualify_scores
        identity = identity_audit(rows, proposal.get('identity_registry'))
        ledger = claim_audit(rows, proposal['credibility_claims'], identity) if 'credibility_claims' in proposal else None
        return qualify_scores(result, identity, ledger)
    result['credibility_status'] = 'synthetic_fixture_only' if cohorts and next(iter(cohorts))[1] == 'synthetic' else 'reported_unverified'
    return result
