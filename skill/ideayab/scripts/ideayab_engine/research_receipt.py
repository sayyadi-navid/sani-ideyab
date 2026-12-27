"""1.10.1 read-only research projection and time-accounting contract.

The original sealed receipt/state is never rewritten by projection. Legacy
elapsed counters remain dispatch charges (compatibility), not measured time.
Only positive observations support lower bounds; unknown is not zero duration.
"""
from copy import deepcopy
from collections import Counter
import math
from .models import fingerprint

PROJECTION = 'research-projection-1.10.1-v1'
TIME = 'research-time-1.10.1-v1'


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _sum_observed(rows, field):
    return sum(r[field] for r in rows if r.get('status') != 'interrupted_unknown' and numeric(r.get(field)))


def observe_state(s):
    """Return an independent observation ledger; migrate older state conservatively.

    A legacy interrupted charge is not a measurement. Known completed durations
    only provide a lower bound; gaps in historic accounting stay unknown.
    """
    if 'time_observation' in s:
        return deepcopy(s['time_observation'])
    rows=s.get('receipts', [])
    interrupted=any(r.get('status')=='interrupted_unknown' for r in rows)
    engine=_sum_observed(rows,'seconds') if interrupted else s.get('elapsed_seconds')
    model=_sum_observed(rows,'model_seconds') if interrupted else s.get('model_seconds')
    wall=(engine+model if numeric(engine) and numeric(model) else None) if interrupted else s.get('wall_seconds')
    return {'schema_version':TIME,'engine_lower_bound':engine,'wall_lower_bound':wall,
            'model_lower_bound':model,'historic_unknown':interrupted or not all(numeric(x) for x in (engine,wall,model)),
            'basis':'confirmed_legacy_attempt_durations_only' if interrupted else 'recorded_legacy_counters'}


def ensure_observed(s):
    if 'time_observation' not in s:s['time_observation']=observe_state(s)
    return s['time_observation']


def charge_snapshot(s):
    return {'engine_seconds':s.get('elapsed_seconds'),'active_wall_seconds':s.get('wall_seconds'),
            'model_seconds':s.get('model_seconds')}


def add_observed(s, prior, engine, wall, model=0):
    o=ensure_observed(s)
    for field,delta in (('engine_lower_bound',engine),('wall_lower_bound',wall),('model_lower_bound',model)):
        # None means no trustworthy historical lower bound; a new measured
        # duration itself is still a valid lower bound, not an exact total.
        o[field]=(prior[field] if numeric(prior.get(field)) else 0)+delta
    o['basis']='durable_observation_ledger'


def mark_unknown(s):
    ensure_observed(s)['historic_unknown']=True


def time_accounting(s):
    from .staged_budget import remaining
    o=observe_state(s); rows=s.get('receipts',[]); outstanding=s.get('inflight')
    unknown=sum(r.get('status')=='interrupted_unknown' for r in rows)+int(bool(outstanding))
    incomplete=bool(unknown or o.get('historic_unknown'))
    ce=s.get('elapsed_seconds'); cw=s.get('wall_seconds'); cm=s.get('model_seconds')
    rem=remaining(s)
    def delta(c,v):return max(0,c-v) if numeric(c) and numeric(v) else None
    return {'schema_version':TIME,
            # Compatibility aliases in this *presentation* object are observed,
            # never the conservative scheduler counters.
            'engine_seconds':o['engine_lower_bound'],'active_wall_seconds':o['wall_lower_bound'],
            'host_model_seconds_attested':o['model_lower_bound'],
            'observed_engine_seconds_lower_bound':o['engine_lower_bound'],
            'observed_active_wall_seconds_lower_bound':o['wall_lower_bound'],
            'observed_host_model_seconds_lower_bound':o['model_lower_bound'],
            'exact_engine_seconds':None, 'engine_interval_basis':'dispatch window only, process duration unknown',
            'exact_active_wall_seconds':None,
            'exact_host_model_seconds':None if incomplete else o['model_lower_bound'],
            'confirmed_attempt_duration_seconds':_sum_observed(rows,'seconds'),
            'unknown_duration_attempts':unknown,'duration_completeness':'lower_bound_only' if incomplete else 'dispatch_window_observed',
            'observation_basis':o['basis'], 'charged_engine_seconds':ce,'charged_active_wall_seconds':cw,'charged_model_seconds':cm,
            'protective_engine_seconds_above_lower_bound':delta(ce,o['engine_lower_bound']),
            'protective_wall_seconds_above_lower_bound':delta(cw,o['wall_lower_bound']),
            'active_reservation':deepcopy(outstanding.get('timing_reservation')) if outstanding else None,
            'budget_remaining_engine_seconds':rem['seconds'],'budget_remaining_wall_seconds':rem['wall_seconds'],
            'budget_remaining_model_seconds':rem['model_seconds'],
            'inactive_user_wait_seconds':None,'strict_wallclock_enforced':False,
            'no_new_call_after_observed_cap':True,
            'legacy_elapsed_seconds_meaning':'charged_engine_seconds_not_observed_duration'}


def project_time(receipt):
    t=receipt.get('time_accounting')
    if isinstance(t,dict) and t.get('schema_version')==TIME:return deepcopy(t)
    # Legacy receipt remains exact bytes. Do not infer active wall or exact
    # observed time from a cap or missing fields. Preserve historic counters.
    return {'schema_version':TIME,'legacy_reported_time':deepcopy(t),
            'legacy_reported_elapsed_seconds':receipt.get('elapsed_seconds'),
            'observed_engine_seconds_lower_bound':None,'observed_active_wall_seconds_lower_bound':None,
            'observed_host_model_seconds_lower_bound':None,'exact_engine_seconds':None,
            'exact_active_wall_seconds':None,'exact_host_model_seconds':None,
            'charged_engine_seconds':None,'charged_active_wall_seconds':None,'charged_model_seconds':None,
            'confirmed_attempt_duration_seconds':None,'unknown_duration_attempts':None,
            'budget_remaining_engine_seconds':None,'budget_remaining_wall_seconds':None,
            'duration_completeness':'legacy_not_distinguished','observation_basis':'legacy_receipt_preserved_without_inference'}


def stop_kind(reason,status):
    if reason=='user_declined_more_research':return 'user_draft'
    if reason=='user_narrowed_scope':return 'user_narrowed'
    if reason in ('interrupted_unknown','outcome_unknown_not_replayed'):return 'interruption_unknown'
    if reason in ('access_restricted','access_blocked','source_access_restricted'):return 'access_restricted'
    if reason in ('source_unavailable','source_partial_route_exhausted'):return 'source_unavailable'
    if reason in ('budget_exhausted','record_budget_exhausted','approved_tranche_finished','host_tranche_finished','deadline_before_dispatch','time_budget','time_exhausted'):return 'budget_or_tranche_boundary'
    if reason in ('cancelled',):return 'cancelled'
    if status=='awaiting_user':return 'awaiting_user_choice'
    if status=='host_required':return 'pending_host_work'
    if status=='running':return 'running_or_unapproved'
    return 'unknown' if reason is None else 'recorded_other'


def project(receipt):
    """Project only fields actually present; callers verify the original seal.

    New reports call this while rendering before their own digest is attached.
    Admission attaches the digest from the fully sealed receipt. No self-hash.
    """
    c=receipt.get('coverage',{}); rows=receipt.get('receipts'); counts=receipt.get('budget_accounting')
    status=receipt.get('status'); reason=receipt.get('stop_reason')
    sources={}
    blocked=receipt.get('blocked_providers'); unavailable=receipt.get('unavailable_providers')
    names=set(blocked or [])|set(unavailable or [])|set(receipt.get('provider_attempts') or {})
    if isinstance(rows,list):names.update(r.get('task',{}).get('provider') for r in rows if r.get('task',{}).get('provider'))
    for name in sorted(names):
        rs=[r for r in (rows or []) if r.get('task',{}).get('provider')==name]
        sources[name]={'status':'access_restricted' if name in (blocked or []) else 'unavailable' if name in (unavailable or []) else 'not_marked_blocked_or_unavailable',
                       'status_counts':dict(Counter(r.get('status') for r in rs)) if isinstance(rows,list) else None,
                       'unknown_outcomes':sum(r.get('status')=='interrupted_unknown' for r in rs) if isinstance(rows,list) else None}
    active_batch=receipt.get('active_batch')
    p={'schema_version':PROJECTION,'receipt_present':True,'receipt_schema_version':receipt.get('schema_version'),
       'receipt_sha256':receipt.get('receipt_sha256'),'checkpoint_sha256':receipt.get('checkpoint_sha256'),
       'evidence_sha256':c.get('evidence_sha256'),'research_id':receipt.get('research_id'),
       'status':status,'stop_reason':reason,'stop_category':stop_kind(reason,status),'stop_factors':{'access_restricted_sources':deepcopy(blocked),'unavailable_sources':deepcopy(unavailable),'awaiting_user':status=='awaiting_user','interrupted_unknown':reason=='interrupted_unknown' or any(r.get('status')=='interrupted_unknown' for r in (rows or []))},'phase':deepcopy(active_batch),
       'mode':receipt.get('scope',{}).get('mode'),'scope':deepcopy(receipt.get('scope')),
       'selection':deepcopy(receipt.get('selection')),'choices':deepcopy(receipt.get('choices')),
       'event_trail':deepcopy(receipt.get('events')),'source_status':sources,
       'source_blocked':deepcopy(blocked),'source_unavailable':deepcopy(unavailable),
       'gate_status':c.get('gate_status'),'analysis_admission':c.get('analysis_admission'),
       'dual_coverage':deepcopy(c.get('dual_coverage')),
       'legacy_coverage':{k:deepcopy(c.get(k)) for k in ('eligible_profiles','profiled_listings','profile_ratio','sample_plan','listing_dispositions','full_coverage_floor_status')},
       'coverage_counts':{k:deepcopy(c.get(k)) for k in ('unique_listings','unique_package_candidates','usable_profile_count','profiled_listings','review_rows','review_product_scopes','canonical_verified_products')},
       'coverage_gaps':deepcopy(c.get('gaps')),'budget':deepcopy(receipt.get('budget')),'used_requests':receipt.get('used_requests'),
       'budget_accounting':deepcopy(counts),'remaining_capacity':deepcopy(receipt.get('unused_capacity')),
       'time_accounting':project_time(receipt),'record_budget_accounting':deepcopy(receipt.get('record_budget_accounting')),
       'implementation_authorized':False}
    if 'retry_authority' in receipt:
        p['retry_authority']=deepcopy(receipt['retry_authority'])
    return {**p,'projection_sha256':fingerprint(p)}


def verify_projection(p):
    if p.get('schema_version')!=PROJECTION or p.get('projection_sha256')!=fingerprint({k:v for k,v in p.items() if k!='projection_sha256'}):
        raise ValueError('research projection digest drift')
    return p


def presentation_fields(p):
    """Same explicit fields rendered by PRD and wizard; no implied zeros."""
    t=p['time_accounting']; c=p.get('dual_coverage') or {}; counts=p.get('budget_accounting') or {}
    return [('receipt_schema',p.get('receipt_schema_version')),('receipt_sha256',p.get('receipt_sha256')),('status',p.get('status')),
            ('stop_reason',p.get('stop_reason')),('stop_category',p.get('stop_category')),('mode',p.get('mode')),
            ('phase',p.get('phase')),('scope',p.get('scope')),('source_status',p.get('source_status')),
            ('initial_usable_count',c.get('initial_usable_count')),('initial_eligible_count',c.get('initial_eligible_count')),
            ('current_usable_count',c.get('current_usable_count')),('current_eligible_count',c.get('current_eligible_count')),
            ('pending_count',c.get('pending_count')),('blocked_count',c.get('blocked_count')),
            ('completed_outcomes',counts.get('completed_outcomes')),('unknown_outcomes',counts.get('unknown_outcomes')),
            ('charged_entries',counts.get('charged_entries')),('observed_engine_seconds_lower_bound',t.get('observed_engine_seconds_lower_bound')),
            ('observed_active_wall_seconds_lower_bound',t.get('observed_active_wall_seconds_lower_bound')),
            ('exact_engine_seconds',t.get('exact_engine_seconds')),('charged_engine_seconds',t.get('charged_engine_seconds')),
            ('charged_active_wall_seconds',t.get('charged_active_wall_seconds')),('unknown_duration_attempts',t.get('unknown_duration_attempts')),
            ('budget_remaining_engine_seconds',t.get('budget_remaining_engine_seconds')),('budget_remaining_wall_seconds',t.get('budget_remaining_wall_seconds')),
            ('exact_active_wall_seconds',t.get('exact_active_wall_seconds')),('confirmed_attempt_duration_seconds',t.get('confirmed_attempt_duration_seconds')),
            ('observed_host_model_seconds_lower_bound',t.get('observed_host_model_seconds_lower_bound')),('charged_model_seconds',t.get('charged_model_seconds')),
            ('legacy_reported_elapsed_seconds',t.get('legacy_reported_elapsed_seconds')),('duration_completeness',t.get('duration_completeness')),
            ('stop_factors',p.get('stop_factors')),('coverage_counts',p.get('coverage_counts')),('legacy_coverage',p.get('legacy_coverage')),
            ('gate_status',p.get('gate_status')),('analysis_admission',p.get('analysis_admission')),('event_trail',p.get('event_trail')),
            ('checkpoint_sha256',p.get('checkpoint_sha256')),('projection_sha256',p.get('projection_sha256'))]
