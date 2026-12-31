"""Bounded follow-up on the existing schema-5 coordinator and attempt ledger.

There is no independent execution or persistence mechanism here. A proposal
fixes the exact sequence of listing identities. A review is conditional on
the new page and cannot inherit a different listing's slot.
"""
from collections import Counter
from copy import deepcopy
from math import ceil

from . import staged_budget as sb
from .models import fingerprint as digest
from .relevance_queue import rank
from .execution import require

RULE = 'scoped-profile-and-first-review-v1'
PROFILE = ('profile', 'host_profile')
REVIEW = ('review', 'host_review')


def current(s):
    batches = s['research110']['batches']
    if not batches or s['status'] not in ('running', 'host_required'):
        return None
    return batches[-1]['approval'].get('plan', {}).get('follow_up')


def _known(value):
    return isinstance(value, str) and value.strip().lower() not in ('', 'unknown', 'null', 'none', 'n/a')


def _inventory(s, entries):
    selected = s['selection']
    unavailable = set(s['blocked_providers'] + s['unavailable_providers'])
    prior = {r['task']['id']: (i,r) for i,r in enumerate(s['receipts'])}
    unknown = {r['task'].get('listing_id') for r in s['receipts'] if r['status']=='interrupted_unknown'}
    jobs = s['plan']['critical_jobs']
    candidates = {}
    gaps = Counter()
    for e in entries:
        if selected and e['package'] not in selected['packages']:
            continue
        lid = e['listing_id']
        if e['assessment']['classification'] != 'uncertain':
            continue
        provider = e['provider'] if s['plan']['native'] else 'host'
        p = e.get('profile') or {}
        i,rec = prior.get(e.get('profile_receipt_id'), (-1,None))
        if lid in unknown or provider in unavailable or e['provider'] in unavailable:
            gaps['blocked_or_unknown_outcome'] += 1
        elif not jobs:
            gaps['requires_scoped_job'] += 1
        elif not p or not _known(p.get('version')) or e.get('identity_only'):
            gaps['needs_verified_profile'] += 1
        elif (not rec or rec['status'] != 'ok' or rec['task']['listing_id'] != lid
              or not rec.get('pdp_validation',{}).get('usable')
              or rec['pdp_validation']['profile'] != p or p['url'] != e['url']):
            gaps['missing_current_profile_receipt'] += 1
        else:
            matches = e['assessment'].get('job_matches',[])
            job = next((j for j in jobs if j['job'] in matches), jobs[0])
            candidates[lid] = dict(listing_id=lid, provider=e['provider'], domain=job['id'],
                assessment=e['assessment'], prior_empty=bool(rec['task'].get('follow_up')),
                source=provider, package=e['package'], url=e['url'], prior_version=p['version'],
                prior_index=i, prior_receipt_sha256=digest(rec), job_sha256=digest(job))
    return candidates, gaps


def preview(s, entries, policy='priority'):
    require(policy in ('priority','fifo'), 'invalid follow-up order')
    require(policy!='fifo' or s['plan']['scope']['dataset']=='synthetic', 'FIFO is an offline control only')
    eligible, gaps = _inventory(s,entries)
    ranked = list(rank(eligible.values()))
    if s['plan'].get('page_contract') and policy=='priority':
        from .page_analysis import use
        fitted={e['listing_id'] for e in entries if e['listing_id'] in eligible and e.get('profile')
                and use(e['profile'],s['plan']['frontier_scope'])['application']=='related_use_unverified'}
        ranked.sort(key=lambda x:x['listing_id'] not in fitted)
    if policy == 'fifo':
        ranked.sort(key=lambda x: eligible[x['listing_id']]['prior_index'])
    order = []
    for x in ranked:
        e = eligible[x['listing_id']]
        order.append(dict(x, **{k:e[k] for k in ('source','package','url','prior_version','prior_index',
                                                 'prior_receipt_sha256','job_sha256')}))
    return dict(order=policy, ordered=order, unresolved=len(order)+sum(gaps.values()),
                ineligible=dict(gaps), eligible_for_profile_review=len(order), independent_review=None,
                authorization=False, reason='new_exact_tranche_required')


def proposal(s, entries, sel):
    require(set(sel) <= {'follow_up','requests','seconds','records','wall_seconds','retry_reserve','model_seconds','resources'},
            'follow-up targets and allocation are derived from this checkpoint')
    require(s['status'] in ('awaiting_user','narrowed_paused','draft_paused') and not s.get('inflight')
            and s['research110']['initial_approval'], 'not at an approved paused checkpoint')
    queue = preview(s,entries,sel['follow_up'])
    require(queue['ordered'], 'no eligible uncertain profile')
    legs=1 if s['plan'].get('page_contract') else 2
    n = sel.get('requests', min(sb.MAXIMUM['requests'], legs*len(queue['ordered'])))
    retry = sel.get('retry_reserve',0)
    require(type(n) is int and type(retry) is int and 0 <= retry < n <= sb.MAXIMUM['requests'],
            'invalid follow-up limits')
    native = s['plan']['native']
    require(not retry or native, 'host results are explicit, automatic retry is unavailable')
    first = n-retry
    require(first <= legs*len(queue['ordered']), 'budget exceeds eligible profile and review pairs')
    targets = [dict(t,ordinal=i,conditional_review=(legs==2 and 2*i+1<first))
               for i,t in enumerate(queue['ordered'][:ceil(first/legs)])]
    providers = Counter()
    cost = 0
    lat = sb.latency(s)
    for t in targets:
        count = 1+int(t['conditional_review'])
        providers[t['source']] += count
        cost += count*(lat[t['source']]['high']+(2 if native else 0))
    # A retry credit is confined to the first selected provider. No implicit transfer.
    if retry:
        providers[targets[0]['source']] += retry
        cost += retry*(15+2)
    minimum = s['research18']['policy']['min_timeout']
    seconds = sel.get('seconds', min(sb.MAXIMUM['seconds'],max(ceil(minimum),n*3,ceil(cost))))
    stages = {PROFILE[int(not native)]:len(targets), REVIEW[int(not native)]:first-len(targets)}
    require(type(seconds) is int and seconds >= minimum and sel.get('model_seconds',0)==0,
            'invalid follow-up timing or model grant')
    delta = sb.validate_budget(dict(requests=n,seconds=seconds,wall_seconds=sel.get('wall_seconds',seconds),
        model_seconds=0,records=sel.get('records',min(sb.MAXIMUM['records'],len(targets)*(1+s['plan']['records_per_product']) if legs==1 else len(targets)+20*(first//2))),
        resources=sel.get("resources",{}),retry_reserve=retry,per_provider=dict(providers),stages=stages))
    context = dict(rule=RULE, research_id=s['research_id'], scope_id=s['plan']['execution_contract']['scope_id'],
                   active_sha256=digest(s['selection']), initial_plan=s['plan']['approval_sha256'],
                   prior_attempts_sha256=digest(s['receipts']), queue_sha256=digest(queue), targets=targets,
                   retry_provider=targets[0]['source'] if retry else None,
                   version_rule='verified returned page, review version optional' if legs==1 else 'prior version for lookup, review only exact newly observed version and receipt',
                   unused='conditional credits expire without reassignment')
    obj = dict(schema_version=sb.VERSION, kind='exact_stage_tranche', checkpoint_sha256=sb.state_hash(s),
               selection=deepcopy(sel), delta=delta, follow_up=context, eligible_task_count=len(queue['ordered']),
               task_set_sha256=digest(context), forecast_sha256=digest([lat,context,delta]),
               expected_kpi=dict(usable_pdp_guaranteed=False, review_upper_bound=(len(targets)*s['plan']['records_per_product'] if legs==1 else first//2),
                   pending_before=queue['unresolved'], selected_profiles=len(targets)),
               active_time=dict(observed_source_latency=lat, estimated_serial_seconds=ceil(cost),
                                previous_charged_seconds=s['elapsed_seconds'],total_engine_cap=s['elapsed_seconds']+seconds,
                                total_active_wall_cap=s['wall_seconds']+delta['wall_seconds'], external_wait=None),
               network_calls=0,requires_explicit_approval=True)
    return dict(obj,plan_sha256=digest(obj))


def task_for(context, target, profile=None):
    from .research110 import _task
    host = target['source']=='host'
    review = profile is not None
    params = dict(listing_id=target['listing_id'], package=target['package'], store=target['provider'],
                  target_url=target['url'], target_job_id=target['domain'], target_job_sha256=target['job_sha256'],
                  purpose='review' if review else 'profile', follow_up=digest(context),
                  queue_ordinal=target['ordinal'], scope_revision=target['prior_receipt_sha256'],
                  target_profile_version=target['prior_version'])
    if review:
        params.update(page=1, target_profile_version=profile['pdp_validation']['profile']['version'],
                      profile_attempt=profile['attempt_id'],profile_receipt_sha256=digest(profile),profile_task=profile['task']['id'])
    return _task((REVIEW if review else PROFILE)[int(host)],target['source'],**params)


def _reviewable(s, t, rec):
    from .listing_admission import direct
    e = s['registry'][t['listing_id']]
    p = e.get('profile') or {}
    frontier = s['research110']['frontier']['current'][t['listing_id']]
    return (rec['status']=='ok' and (rec.get('pdp_validation') or {}).get('usable')
        and p==rec['pdp_validation']['profile'] and _known(p.get('version'))
        and e.get('profile_receipt_id')==rec['task']['id'] and not e.get('identity_only')
        and frontier['profiled'] and frontier['assessment']['pool']=='direct_candidate'
        and direct(frontier['assessment'])
        and e['pdp_validation'].get('review_count_state')!='explicit_zero_reviews')


def pending(s, context, reservation=None):
    """At most one next target, including its exact retry if still permitted."""
    b=s['research110']['batches'][-1]
    rows=s['receipts'][b['start_receipt']:]
    by_slot={}
    for rec in rows:
        t=rec['task']
        by_slot[t['queue_ordinal'],t['stage'] in REVIEW]=rec
    for target in context['targets']:
        if target['source'] in s['blocked_providers']+s['unavailable_providers']:
            continue
        i=target['ordinal']
        profile=by_slot.get((i,False))
        if not profile:
            return [task_for(context,target)]
        last=by_slot.get((i,True)) or profile
        if last['status']=='interrupted_unknown':
            return []
        # reserve() consumes the credit before the final permit check.
        # Only the exact durable reservation can witness it at that point.
        reserved = (reservation is not None and reservation.get('kind')=='retry_reserve'
                    and reservation['previous_attempt_id']==last['attempt_id']
                    and reservation['previous_receipt_sha256']==digest(last)
                    and dict(reservation,status='reserved') in b['retry_slots'])
        if (last.get('retry_decision')=='scheduled' and (b['retry_remaining'] or reserved) and
            context['retry_provider']==target['source'] and last['attempt_number']==1):
            return [last['task']]
        if (not by_slot.get((i,True)) and target['conditional_review'] and _reviewable(s,target,profile)):
            return [task_for(context,target,profile)]
    return []


def verify_batch(s,b,stop):
    proposal=b['approval'].get('plan',{})
    context=proposal.get('follow_up')
    attempts=s['receipts'][b['start_receipt']:stop]
    if s.get('inflight') and b is s['research110']['batches'][-1]:
        attempts=attempts+[s['inflight']]
    if not context:
        require(not any(r['task'].get('follow_up') for r in attempts), 'unapproved queued work')
        return
    p=s['plan']
    prior=s['receipts'][:b['start_receipt']]
    require(context['rule']==RULE and context['scope_id']==p['execution_contract']['scope_id']
            and context['research_id']==s['research_id'] and context['initial_plan']==p['approval_sha256']
            and context['prior_attempts_sha256']==digest(prior)
            and proposal['task_set_sha256']==digest(context)
            and b['approval']['plan_sha256']==proposal['plan_sha256'], 'stale queue binding')
    profiles={}
    jobs={j['id']:digest(j) for j in p['critical_jobs']}
    order=-1
    for r in attempts:
        t=r['task'];i=t.get('queue_ordinal')
        require(type(i) is int and 0<=i<len(context['targets']),'unapproved follow-up slot')
        target=context['targets'][i]; ref=prior[target['prior_index']]
        previous=ref['pdp_validation']['profile']
        require(target['ordinal']==i and jobs[target['domain']]==target['job_sha256']
                and digest(ref)==target['prior_receipt_sha256'] and ref['task']['listing_id']==target['listing_id']
                and previous['version']==target['prior_version'] and previous['url']==target['url']
                and target['provider']+':'+target['package']==target['listing_id'],'queue target drift')
        rev=t['stage'] in REVIEW
        k=2*i+int(rev)
        require(k>=order and (r['attempt_number']==1 or target['source']==context['retry_provider']),
                'follow-up order or retry provider drift')
        order=k
        if rev:
            require(target['conditional_review'] and i in profiles and profiles[i]['status']=='ok'
                    and profiles[i]['pdp_validation']['usable'], 'review has no successful profile')
        else:
            profiles[i]=r
        require(t==task_for(context,target,profiles[i] if rev else None),'follow-up target drift')

