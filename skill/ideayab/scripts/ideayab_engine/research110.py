"""Schema-5 staged research coordinator.

Legacy schemas are unchanged. This route composes validated PDPs, an auditable
frontier and durable transactions. It is not a market census or an autonomous
semantic evaluator. Native transport still requires explicit exact approval.
"""
from .review_contract import loads as strict_json
from . import secure_io as sio, resource_meter as meter, verified_head as vh
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import time

from evidence import normalize_ingest_date, validate as validate_row
from . import adapters, competitors, research_policy as rp, staged_budget as sb
from .models import Job, fingerprint
from . import shared_budget as pool
from .transport import Result
from .workflow import atomic_text, emit
from . import research_receipt as rr
from . import review_campaign as campaign, review_runtime as runtime
from . import retry_authority as ra
from . import evidence_authority as ea, execution, host_catalog, refresh, follow_up, native_identity, review_admission

SCHEMA = 'market-research-1.10-v1'


def now():
    return datetime.now(timezone.utc).isoformat()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def seal(s):
    core = {k: v for k, v in s.items() if k != 'state_sha256'}
    return {**core, 'state_sha256': fingerprint(core)}


def verify(s):
    require(isinstance(s, dict) and s.get('schema_version') == SCHEMA and
            s.get('state_sha256') == sb.state_hash(s), 'schema-5 checkpoint drift')
    from .page_analysis import policy
    require(not s['plan']['native'] or (policy(s['plan']) and s['plan'].get('public_controls')), 'prior native checkpoints cannot execute. Use market-page-analysis with an approved report')
    result = deepcopy({k: v for k, v in s.items() if k != 'state_sha256'})
    from .discovery_frontier import verify as verify_frontier
    verify_frontier(result['research110']['frontier'])
    from .review_snapshot import deferrals
    deferrals(result)
    _authority(result)
    from .listing_admission import audit_catalog
    audit_catalog(registry(result),result['receipts'],result['plan'])
    if result['plan'].get('public_controls'):
        from .public_walk import window
        for rec in result['receipts']:
            if rec['task']['stage'] in ('profile','exploration') and rec.get('public_window') and rec['status']=='ok':
                require(window(rec,result['plan']['frontier_scope'])==rec['public_window'],'review window origin drift')
    review_admission.audit(result['receipts'],result['plan']['scope'],visible_scope=result['plan'].get('frontier_scope'))
    return result


def plan(cfg):
    from .market_research import plan as legacy_plan
    require(isinstance(cfg, dict) and cfg.get('schema_version') == 5, 'schema_version=5 required')
    # Reuse mature intake/coverage/query validation; its sampling policy is not
    # the new initial cohort denominator and does not authorize anything.
    legacy = {**cfg, 'schema_version': 2}
    legacy.pop('delivery', None)
    legacy.pop('budget', None)
    legacy.pop('public_technical_target', None)
    legacy.pop('public_profile_targets',None)
    require(isinstance(cfg.get('intake'),dict),'intake object required')
    if cfg.get('intake',{}).get('mode')=='refresh':
        p=refresh.derive(cfg)
    else:
        require('refresh' not in cfg,'refresh requires matching mode')
        p = legacy_plan(legacy)
        host_catalog.configure(cfg,p)
    p['schema_version'] = SCHEMA
    p['budget_mode'] = cfg.get('budget_mode', 'adaptive')
    p['budget'] = sb.initial_budget(p, cfg)
    if 'public_profile_targets' in cfg:
        targets=cfg['public_profile_targets']
        limit=p['budget']
        require('public_technical_target' not in cfg and 'refresh' not in cfg
            and p['native'] and p['scope']['mode']=='feasibility'
            and type(targets) is list and targets
            and len(targets)==limit['requests']==limit['stages']['profile']
            and not limit['retry_reserve'] and p['budget_mode']=='adaptive',
            'exact public profile inventory required without discovery or retry')
        counts={'bazaar':0,'myket':0}
        seen=set()
        for row in targets:
            require(type(row) is dict and set(row)=={'store','package','url'},'public profile keys')
            store,pkg=row['store'],row['package']
            require(store in counts and type(pkg) is str and competitors.PACKAGE.fullmatch(pkg)
                    and row['url']==competitors.app_url(store,pkg)
                    and competitors.package_from_link(store,row['url'])==pkg
                    and (store,pkg) not in seen,'invalid public profile target')
            counts[store]+=1
            seen.add((store,pkg))
        require(all(n==limit['per_provider'].get(k,0) for k,n in counts.items()),'target quota mismatch')
        p['public_profile_targets']=deepcopy(targets)
        p['queries']=[]
    if 'public_technical_target' in cfg:
        subject=cfg['public_technical_target']
        require(isinstance(subject,dict) and set(subject)=={'store','package','url'},
                'one exact public technical target required')
        store,pkg=subject['store'],subject['package']
        require(p['native'] and p['scope']['dataset']=='real' and p['scope']['mode']=='feasibility'
                and store in ('bazaar','myket') and isinstance(pkg,str) and competitors.PACKAGE.fullmatch(pkg)
                and subject['url']==competitors.app_url(store,pkg)
                and competitors.package_from_link(store,subject['url'])==pkg
                and p['budget']['requests']==p['budget']['stages']['profile']==p['budget']['per_provider'][store]==1
                and not p['budget']['retry_reserve'], 'one public PDP only, no discovery or retry')
        p['public_technical_target']=deepcopy(subject)
        p['queries']=[]
    if not p['native']:
        stages=p['budget']['stages']
        require(all(k.startswith('host_') or k=='analysis' or not v for k,v in stages.items())
                and p['budget']['per_provider']['host']==p['budget']['requests']
                and stages['host_profile' if p.get('refresh') else 'host_discovery']>0,
                'host source needs a realizable host budget')
    if p['budget']['stages'].get('analysis'):
        require(p['budget']['model_seconds'] > 0 and p['budget']['wall_seconds'] >= p['budget']['seconds'] + p['budget']['model_seconds'], 'analysis tranche requires explicit model and wall allowance')
    if 'refresh' not in p and any((cfg.get('scope_definition') or {}).get(k) or p['query_spec'].get(k) for k in ('substitute_terms','adjacent_terms')):
        p['scope']['alternative_projection']='profile-context-v1'
    if 'refresh' not in p:p['frontier_scope'] = {**p['query_spec'], **p['scope'], **deepcopy(cfg.get('scope_definition', {}))}
    p['execution_contract'] = execution.validate_route(p, cfg)
    from .discovery_frontier import initial
    # Validate scope and policy before any state is written or request made.
    frontier = initial(p['frontier_scope'], cfg.get('frontier_policy'))
    p['frontier_policy'] = deepcopy(frontier.get('policy', cfg.get('frontier_policy') or {}))
    policy_cfg = {**cfg, 'research_policy': {**cfg.get('research_policy', {}),
                  'retry_reserve': p['budget']['retry_reserve'], 'redistribute': False}}
    p['policy'] = rp.configure(policy_cfg, p)
    p['policy']['sample_design']['basis'] = 'Legacy diagnostic only; immutable full initial cohort is in research110.frontier'
    p['phases'] = [{'id': key, 'status': 'proposed_not_authorized', 'stages': list(value)} for key, value in sb.GROUPS.items()]
    p['safety'] = 'Exact tranche caps, durable reservation before dispatch, no redirects or access bypass; socket deadline best effort, not a hard wall-clock guarantee'
    p['public_release_status'] = 'private_preview_pending_independent_acceptance'
    p['retry_authority_version'] = ra.VERSION
    p['evidence_authority_version'] = ea.VERSION
    p['review_policy'] = dict(non_synthetic_native='not_applicable',schema=review_admission.SCHEMA, profiles=list(review_admission.contract.ENABLED), parser_limits=review_admission.contract.LIMITS.copy(), target='first_approved_job_or_general', follow_up='approved_domain', semantic_verified=False)
    if p['native']:
        from .public_page import POLICY
        p['page_contract']=POLICY
        p['review_policy'].update(non_synthetic_native='verified_public_pdp_text', dedicated_endpoint='unavailable',
                                  next_page='visible_exact_button_host_step_under_separate_review_grant',
                                  purpose='needs_and_experience_only',target='general',
                                  follow_up='same_verified_page',metadata_optional=True)
        p['review_pages']=0
        p['coverage_strategy']='Every discovered store/package including late and deferred edges. Rank affects order only.'
        p['public_controls']='explicit separately approved, one visible store action per durable host receipt'
        p['edge_limits']='diagnostic only for observed keys; stage/provider/target ceilings remain binding'
        p['retrieval_cost']='One PDP includes embedded reviews. Separate review endpoint has no authority.'
        require(not p['budget']['stages'].get('review'), 'native review-only requests unavailable; fund profile or exploration with local record slots')
    if p.get('public_technical_target'):
        p['coverage_strategy']='Single technical subject. No discovery, related-product expansion or market inference.'
    if p.get('public_profile_targets'):
        p['coverage_strategy']='Explicit public profile cohort. No discovery or expansion. Reviews require a valid page, an evidence-backed competitive role and a separate reserve.'
    if 'study_frame' in cfg:
        from .study_scope import describe
        frame=cfg['study_frame']
        require(type(frame) is dict and frame==describe(p,frame.get('kind')),'invalid sampling frame')
        p['study_frame']=deepcopy(frame)
    if 'delivery' in cfg:
        from .delivery import contract
        p['delivery'] = contract(cfg, p)
    p['approval_sha256'] = fingerprint(p)
    return p


def start(cfg):
    from .discovery_frontier import initial
    p = plan(cfg); at = now()
    s = {'schema_version': SCHEMA, 'research_id': p['route']['answers'].get('run_id') or 'market-'+fingerprint(p)[:16],
            'config_sha256': fingerprint(cfg), 'plan': p, 'budget': deepcopy(p['budget']),
            'registry': {}, 'receipts': [], 'raw_rows': [], 'choices': [], 'events': [],
            'blocked_providers': [], 'unavailable_providers': [], 'inflight': None,
            'elapsed_seconds': 0.0, 'wall_seconds': 0.0, 'model_seconds': 0.0,
            'time_observation': {'schema_version': rr.TIME, 'engine_lower_bound': 0.0, 'wall_lower_bound': 0.0, 'model_lower_bound': 0.0, 'historic_unknown': False, 'basis': 'durable_observation_ledger'},
            'host_observations': [], 'selection': None, 'status': 'running', 'stop_reason': 'not_authorized',
            'created_at': at, 'updated_at': at, 'research18': rp.initial(p['policy']),
            'research110': {'version': SCHEMA, 'frontier': initial(p['frontier_scope'], p['frontier_policy']),
                'initial_approval': None, 'batches': [], 'initial_cohort_frozen': False,
                'forecast_history': [], 'execution_kind': None, 'first_locked_snapshot': None}}
    if p.get('refresh'):refresh.seed(s)
    for row in (pool.policy(p) or {}).get('targets',()):
        _register(s,row['store'],[dict(package=row['package'],url=row['url'])],
                  _task('public_target',row['store'],family='declared_public_url',
                        package=row['package'],origin='explicit'),at)
    if p.get('public_profile_targets'):
        for row in p['public_profile_targets']:
            _register(s,row['store'],[dict(package=row['package'],url=row['url'])],
                      _task('public_target',row['store'],family='declared_public_url',
                            package=row['package'],origin='explicit'),at)
        require(len(s['registry'])==len(p['public_profile_targets']),'incomplete public cohort')
        _freeze(s)
        s['research110']['cohort_freeze_reason']='explicit public profiles only'
    subject=p.get('public_technical_target')
    if subject:
        store=subject['store']
        _register(s,store,[dict(package=subject['package'],url=subject['url'])],
                  _task('public_target',store,family='declared_public_url',origin='explicit'),at)
        _freeze(s)
        s['research110']['cohort_freeze_reason']='single declared technical target, no discovery' 
    return s


def _authority(s):
    a = s['research110']; p = s['plan']
    require(p.get('retry_authority_version') == ra.VERSION, 'legacy checkpoint is archive-only; use market-audit-authority, never resume')
    require(p.get('approval_sha256') == fingerprint({k: v for k, v in p.items() if k != 'approval_sha256'}), 'initial plan drift')
    approved = a['initial_approval']
    if not approved:
        require(not a['batches'] and not s['receipts'] and not s.get('inflight'), 'work without initial approval')
        return
    require(approved['approval_sha256'] == p['approval_sha256'] and approved['explicit'] is True, 'invalid initial consent')
    totals = {'requests': 0, 'seconds': 0, 'records': 0, 'wall_seconds': 0, 'model_seconds': 0, 'retry_reserve': 0,
              'stages': dict.fromkeys(sb.STAGES, 0), 'per_provider': dict.fromkeys(sb.PROVIDERS, 0), 'resources':dict.fromkeys(meter.MAX,0)}
    for i, batch in enumerate(a['batches']):
        b = sb.validate_budget(batch['limits'], shared=bool((i==0 or pool.closed(batch)) and pool.policy(p)))
        authorization = batch['approval']
        require(batch['index'] == i and isinstance(authorization, dict), 'batch sequence drift')
        if pool.closed(batch):
            require(i==len(a['batches'])-1 and i>0,'balance must close the study')
            pool.final_check(p,a['batches'][:i],s['receipts'][:batch['start_receipt']],batch)
        elif 'parent_sha256' in authorization:
            from .delivery import check_child
            check_child(p, a['batches'][:i], authorization,s['receipts'][:batch['start_receipt']])
        else:
            require(authorization.get('user_confirmed') is True, 'missing explicit batch authority')
        if i == 0:
            require(b == p['budget'] and authorization.get('plan_sha256') == p['approval_sha256'], 'initial batch inflation')
        else:
            proposed = authorization.get('plan', {})
            if campaign.config(batch):
                scope=proposed['public_review_scope']
                require(authorization['plan_sha256']==proposed['plan_sha256'] and
                        scope['campaign']==campaign.config(batch) and not b['retry_reserve'] and
                        authorization['choice']=='continue','campaign authorization drift')
            require(proposed.get('plan_sha256') == fingerprint({k: v for k, v in proposed.items() if k != 'plan_sha256'}) and
                    proposed.get('delta') == authorization.get('delta') == b and
                    proposed.get('checkpoint_sha256') == authorization.get('checkpoint_sha256'), 'batch delta/plan authority drift')
        if authorization.get('plan',{}).get('follow_up') or i:
            stop = a['batches'][i+1]['start_receipt'] if i+1<len(a['batches']) else len(s['receipts'])
            follow_up.verify_batch(s,batch,stop)
            if (runtime.policy(batch) or {}).get('transit'):
                from .review_transit import audit
                audit(s,batch,stop)
        # Retry credits remain separate and exact-attempt bound.
        for k in ('requests', 'seconds', 'records', 'wall_seconds', 'model_seconds', 'retry_reserve'):
            totals[k] += b[k]
        for k in ('stages', 'per_provider','resources'):
            for name in totals[k]: totals[k][name] += b[k][name]
    pool.reconcile(s,totals)
    require(totals == s['budget'], 'unapproved aggregate budget mutation')
    ra.validate(s)


def registry(s):
    from .discovery_frontier import classify
    out = []
    for entry in s['registry'].values():
        e = deepcopy(entry)
        card = e.get('profile') or (e['observations'][-1]['card'] if e['observations'] else {})
        projected = s['research110']['frontier'].get('current', {}).get(e['listing_id'])
        e['assessment'] = deepcopy(projected['assessment']) if projected else classify(s['plan']['frontier_scope'], card,
                                  evidence=e['profile'] if e.get('profile') else None)
        if projected and not projected['profiled'] and e.get('profile') and not (e.get('identity_only') and (e.get('native_identity') or projected['reason']=='duplicate_content_requires_independent_review')):
            # Retain the old payload in immutable checkpoints/registry history,
            # but a reopened assessment cannot supply active profile evidence.
            e['superseded_profile_sha256'] = fingerprint(e['profile'])
            e['profile_inactive_reason'] = projected['reason']
            e['profile'] = None
        e['assessment'].setdefault('identity_status', 'unverified')
        e['assessment'].setdefault('semantic_status', 'heuristic_not_independently_reviewed')
        out.append(e)
    return sorted(out, key=lambda e: e['listing_id'])


def _active(s, e):
    return not s['selection'] or e['package'] in s['selection']['packages']


def _task(stage, provider, **fields):
    value = {'stage': stage, 'provider': provider, **fields}
    return {**value, 'id': fingerprint(value)[:32]}


def host_action(t):
    return bool(t.get('page_action')) or t['provider']=='host' and t.get('adapter')!='appstore'


def pending(s):
    context = follow_up.current(s)
    if context and not s['plan'].get('public_technical_target'):
        return follow_up.pending(s,context)
    from .discovery_frontier import schedule
    p = s['plan']; done = rp.completed(s); result = []
    if not s['selection'] and not p.get('refresh'):
        for page in range(p['pages_per_query']):
            for q in p['queries']:
                if q['stage'] != 'discovery': continue
                for provider in sb.PROVIDERS[:2] if p['native'] else ('host',):
                    if page and provider != 'myket': continue
                    if page and not any(r['task'].get('query') == q['query'] and r['task']['provider'] == provider and
                        r['task'].get('page') == page-1 and r.get('new_listings', 0) > 0 for r in s['receipts']): continue
                    t = _task('discovery' if provider != 'host' else 'host_discovery', provider,
                              query=q['query'], family=q['family'], page=page, target_job_id=None,
                              **({**p['host_source'],'limit':p['host_source'].get('limit',100)} if provider=='host' else {}))
                    if t['id'] not in done: result.append(t)
    entries = registry(s)
    by_id = {e['listing_id']: e for e in entries}
    scope_revisions = {event['data']['listing_id']: event['sha256']
                       for event in s['research110']['frontier']['events']
                       if event['kind'] == 'listing_reinstated'}
    if s['research110']['initial_cohort_frozen']:
        if p.get('page_contract'):
            from .page_analysis import agenda
            work=agenda(s['research110']['frontier'],entries,p,s['blocked_providers']+s['unavailable_providers'],s['selection'])
        else:
            work=schedule(s['research110']['frontier'],max(1,len(entries)),blocked_sources=s['blocked_providers'])
        for item in work:
            e = by_id.get(item['listing_id'])
            if not e or not _active(s, e) or e.get('profile') or (not p.get('page_contract') and e['assessment']['pool']=='excluded'): continue
            stage = item['stage'] if p.get('page_contract') else ('profile' if item.get('initial_cohort') else 'exploration')
            revision = {'scope_revision': scope_revisions[e['listing_id']]} if e['listing_id'] in scope_revisions else {}
            if p.get('public_technical_target'):revision['inspect_public_surface']=True
            t = _task(stage, e['provider'], package=e['package'], listing_id=e['listing_id'], **revision)
            if not p['native']:
                t=_task('host_profile','host',store=e['provider'],package=e['package'],listing_id=e['listing_id'],
                        target_url=e['url'],target_profile_version=(s['registry'][e['listing_id']].get('profile') or {}).get('version'),purpose='profile',**revision)
            if t['id'] not in done: result.append(t)
        if p.get('public_controls'):
            from .public_walk import scheduled
            result.extend(scheduled(s))
    if p.get('public_technical_target') or p.get('public_profile_targets'):
        return [t for t in result if execution.target_matches(p,t)]
    from .listing_admission import direct as has_operator
    direct = [e for e in entries if _active(s, e) and e.get('profile') and
              e['assessment']['pool']=='direct_candidate' and has_operator(e['assessment'])]
    # A targeted review has its own id and approval, but still consumes
    # this exact listing/version/page. A future generic tranche must not
    # silently fetch the same page, even if the first outcome is unknown.
    targeted_pages = {(t['listing_id'], t['target_profile_version'], t['page'])
                      for rec in s['receipts'] for t in [rec['task']]
                      if t.get('follow_up') and t['stage'] in follow_up.REVIEW}
    # First page for each provider/product before subsequent review pages.
    for page in range(1, p['review_pages'] + 1):
        reviewable=direct+[e for e in entries if _active(s,e) and e.get('identity_only') and e.get('profile') and (not p['native'] or e.get('native_identity'))]
        for e in reviewable:
            if (e['listing_id'],e['profile'].get('version'),page) in targeted_pages:
                continue
            if e['pdp_validation'].get('review_count_state') == 'explicit_zero_reviews': continue
            if e['provider'] == 'myket' and page > 1: continue
            if not review_admission.known(e['profile'].get('version')):
                continue
            origin=next(r for r in s['receipts'] if r['task']['id']==e['profile_receipt_id']
                        and r['status'] in ('ok','uncertain_payload'))
            job=next(iter(p['critical_jobs']),None)
            target=dict(package=e['package'],listing_id=e['listing_id'],page=page,
                        target_url=e['url'],target_profile_version=e['profile']['version'],purpose='review',
                        target_job_id=job['id'] if job else None,target_job_sha256=fingerprint(job) if job else None,
                        profile_task=origin['task']['id'],profile_attempt=origin['attempt_id'],
                        profile_receipt_sha256=fingerprint(origin))
            if e.get('native_identity'):
                target['native_identity_sha256']=fingerprint(e['native_identity'])
            t=(_task('review',e['provider'],**target) if p['native'] else
               _task('host_review','host',store=e['provider'],**target))
            if t['id'] in done: continue
            if page > 1 and not any(r['task']['stage'] in ('review','host_review') and r['task'].get('package') == e['package'] and
                r['task'].get('store',r['task']['provider']) == e['provider'] and r['task'].get('page') == page-1 and r.get('new_review_texts', 0) > 0 for r in s['receipts']): continue
            result.append(t)
    # Downstream work is materialized only for actual usable relevant profiles.
    # It remains unapproved until independently selected in an exact tranche.
    for e in direct:
        for kind in ('identity', 'critical', 'counter'):
            for original, query in execution.families(p, kind):
                job = {'id':'publisher-identity','name':'publisher identity'} if kind=='identity' else original
                t = _task('host_'+kind, 'host', package=e['package'], listing_id=e['listing_id'],
                          target_job_id=job['id'], target_job_sha256=fingerprint(job), target_profile_version=e['profile'].get('version'), purpose=kind, query=query, query_job_id=original['id'], query_job_sha256=fingerprint(original))
                if t['id'] not in done: result.append(t)
    if direct and any(r['row']['kind']=='review' for r in s['raw_rows']):
        admitted,_=normalize(s)
        if any(row['kind']=='review' for row in admitted):
            t = _task('analysis', 'host', purpose='conditional_draft_analysis', evidence_sha256=fingerprint(admitted))
            if t['id'] not in done: result.append(t)
    for t in rp.pending_retry(s):
        if t.get('follow_up'):
            continue
        if t['id'] not in {x['id'] for x in result}: result.append(t)
    return result


def _can(s, t, *, delay=0):
    if not s['research110']['batches'] or s.get('inflight'): return False
    if 'delivery' in s['plan']:
        from .delivery import window_open
        if not window_open(s,delay):return False
    rem = sb.remaining(s); batch = s['research110']['batches'][-1]
    if campaign.config(batch) and not campaign.ready(s,t,rem,now()):
        return False
    if t.get('page_action'):
        from .public_walk import allowed
        if not allowed(batch,t):return False
    paid=(batch.get('approval') or {}).get('plan',{}).get('pdp_scope')
    if paid and paid.get('retry_only') and t['id'] not in paid['retry_only']:return False
    if t.get('requires_explicit_target') and not paid:return False
    if paid and t['stage'] in ('profile','exploration') and t['listing_id'] not in paid['tranche_targets']:
        return False
    return (rem['requests'] > 0 and meter.ready(rem,t) and ra.eligible(s, t, s['elapsed_seconds'] + delay)
            and rem['per_provider'][t['provider']] > 0
            and rem['seconds'] >= s['research18']['policy']['min_timeout'] + delay
            and rem['wall_seconds'] >= s['research18']['policy']['min_timeout'] + delay and rem['records'] > 0
            and (t['stage'] != 'analysis' or rem['model_seconds'] > 0)
            and t['provider'] not in s['blocked_providers'] + s['unavailable_providers']
            and rp.route_eligible(s, t, s['elapsed_seconds'])
            and pool.ready(s,t,rem))


def _freeze(s):
    if s['research110']['initial_cohort_frozen']: return
    from .discovery_frontier import freeze_initial
    freeze_initial(s['research110']['frontier'])
    s['research110']['initial_cohort_frozen'] = True
    s['research110']['cohort_freeze_reason'] = 'end_of_first_authorized_discovery_tranche; not complete_market'


def _register(s, provider, cards, t, observed):
    from .discovery_frontier import register
    accepted = []
    for rank, card in enumerate(cards, 1):
        pkg = card.get('package', '')
        if s['plan'].get('refresh'):continue
        if not competitors.PACKAGE.fullmatch(pkg) or competitors.package_from_link(provider, card.get('url', '')) != pkg: continue
        lid = provider + ':' + pkg
        e = s['registry'].setdefault(lid, {'listing_id': lid, 'provider': provider, 'package': pkg,
            'url': card['url'], 'market': s['plan']['scope']['market'], 'platform': 'android',
            'observations': [], 'profile': None, 'pdp_validation': None})
        e['observations'].append({'task_id': t['id'], 'family': t.get('family'), 'query': t.get('query'),
                                 'parent': t.get('listing_id'), 'rank': rank, 'observed_at': observed, 'card': deepcopy(card)})
        accepted.append(card)
    return register(s['research110']['frontier'], provider, accepted, t, observed_at=observed)


def _raw(s, row, task_id):
    s['raw_rows'].append({'row': deepcopy(row), 'row_sha256': fingerprint(row), 'receipt_id': task_id})


def _ingest(s, t, result, rec, observed, url):
    from . import pdp_validity as pv, discovery_frontier as df
    provider = t['provider']; stage = t['stage']; raw = result.body or ''
    if not meter.receive(rec,raw,getattr(result,'received_bytes',None)):
        return
    if result.status=='ok' and rec['execution_kind']=='native_http' and provider in ('myket','bazaar'):
        from .transport import verify_response
        rec['wire']=dict(sha256=result.wire_sha256,size=result.received_bytes,utf8_bom=result.utf8_bom)
        verify_response(rec,raw)
    observed_url=getattr(result,'observed_url',None)
    if result.status=='ok' and stage in ('discovery','host_discovery') and observed_url!=url:
        raise ValueError('unverified discovery endpoint')
    if result.status=='ok' and stage in ('profile','exploration','discovery'):
        doc=competitors.AppCards(provider)
        doc.feed(raw)
        if not meter.fit(rec,'cards',len(doc.cards)):
            return
        if stage!='discovery' and not meter.capacity(rec,1):
            return
    if t.get('adapter')=='appstore':
        if result.status=='ok' and not meter.fit(rec,'cards',len(strict_json(raw)['results'])):
            return
        return host_catalog.apple(s,t,result,observed,rec)
    if stage in ('profile', 'exploration'):
        entry = s['registry'][provider + ':' + t['package']]
        # The reservation has already charged the entire received body.
        # Never reconstitute missing source bytes from the registered target.
        if result.status == 'ok':
            rec['pdp_capture'] = raw
            rec['pdp_observed_url'] = observed_url
        v = pv.validate(provider, t['package'], raw, expected_url=url,
              observed_url=observed_url,
              http_status=result.http_status, observed_at=observed,
              complete_page=True,
              prior_profiles=[e['pdp_validation'] for e in s['registry'].values() if e.get('pdp_validation')],
              transport_status=result.status, transport_reason=result.reason,
              url_observation_method=rec['execution_kind']+('_response_url' if observed_url else '_missing_response_url'))
        if v['usable']:
            from .listing_admission import bind_profile
            bind_profile(provider,t['package'],entry['url'],t['listing_id'],v['profile'])
        entry['pdp_validation'] = v; rec['pdp_validation'] = deepcopy(v)
        entry['profile'] = v['profile'] if v['usable'] else None
        entry['profile_receipt_id'] = t['id']; entry['profile_lane'] = stage
        reconciled_results = pv.reconcile([e['pdp_validation'] for e in s['registry'].values() if e.get('pdp_validation')])
        reconciled_by_id = {x['listing_id']: x for x in reconciled_results}
        v = reconciled_by_id.get(entry['listing_id'], v)
        entry['pdp_validation'] = v; rec['pdp_validation'] = deepcopy(v)
        for lid in v.get('conflicting_listing_ids', []):
            previous = s['registry'].get(lid)
            if previous and previous.get('pdp_validation'):
                previous['profile'] = None
                previous['pdp_validation'] = reconciled_by_id.get(lid, previous['pdp_validation'])
                s['events'].append({'event': 'pdp_validity_revoked', 'listing_id': lid,
                    'trigger_task_id': t['id'], 'replacement_validation_sha256': fingerprint(previous['pdp_validation'])})
                df.invalidate_profile(s['research110']['frontier'], lid, 'duplicate_content_requires_independent_review',
                                      provenance={'task_id': t['id'], 'response_sha256': rec['body_sha256']})
        if v['usable']:
            if t.get('follow_up'):
                df.reinstate(s['research110']['frontier'],entry['listing_id'],
                             'approved follow-up profile',reviewer='bounded automatic rescreen')
            profile = entry['profile']; assessment = df.screen(s['research110']['frontier'], entry['listing_id'], profile, pdp_validation=v)
            disposition = 'screened_unrelated_with_evidence' if assessment['classification'] == 'unrelated_evidenced' else 'usable_matching_profile'
            df.disposition(s['research110']['frontier'], entry['listing_id'], disposition, 'usable_matching_profile',
                           cost={'requests': 1, 'seconds': rec['seconds']})
            from .listing_admission import direct
            if s['plan'].get('public_controls'):
                from .public_walk import attach
                attach(rec,s['plan'])
            if profile.get('description') and direct(assessment):
                _raw(s, {'schema_version': 1, 'evidence_id': provider+':listing:'+t['package']+(':'+t['id'] if t.get('scope_revision') else ''),
                         'source': provider, 'source_id': 'listing:'+t['package'], 'url': profile['url'],
                         'observed_at': observed, 'published_at': None, 'market': s['plan']['scope']['market'],
                         'kind': 'feature', 'text': profile['description'], 'scope': t['package'],
                         'dataset': s['plan']['scope']['dataset'], 'stars': None, 'version': profile.get('version'),
                         'representation': 'publisher_declaration'}, t['id'])
            elif profile.get('description'):
                rec['claim_disposition'] = 'withheld_unproven_actor_job_or_availability'
            # Always retain observed cards. Expansion scheduling is bounded by
            # frontier policy; a related card does not itself become relevant.
            cards = competitors.parse_cards(provider, raw, limit=len(doc.cards))
            if s['plan'].get('public_technical_target') or s['plan'].get('public_profile_targets'):
                rec['out_of_scope_related_cards']=len(cards)
                cards=[]
            summary = _register(s, provider, cards, {**t, 'family': 'related', 'parent': entry['listing_id']}, observed)
            rec['related_new_listings'] = len(summary.get('new_ids', []))
        else:
            rec['status'] = v['status']; rec['reason'] = ';'.join(v['reasons'])
            disposition = 'access_blocked' if v['status'] == 'access_blocked' else 'unknown_due_to_incomplete_evidence'
            if v['status'] == 'access_blocked':
                if provider not in s['blocked_providers']: s['blocked_providers'].append(provider)
                rp.task_state(s, t)['state'] = 'access_restricted'
                s['research18']['routes'][rp.endpoint(t)]['state'] = 'access_restricted'
                rec.update(failure_class='access_restricted', retry_decision='forbidden')
            df.disposition(s['research110']['frontier'], entry['listing_id'], disposition, rec['reason'],
                           cost={'requests': 1, 'seconds': rec['seconds']}, owner='pdp_validation_review')
        if native_identity.DUP in v['reasons']:
            native_identity.reconcile(s,rec)
        origin = entry['observations'][0] if entry['observations'] else {}
        label = assessment['classification'] if v['usable'] else 'uncertain'
        node = s['research110']['frontier']['nodes'].get(entry['listing_id'], {})
        df.observe_round(s['research110']['frontier'], {
            'round_id': rec['attempt_id'], 'source': provider, 'family': origin.get('family') or 'related',
            'stratum': node.get('stratum') or 'exploratory', 'query': origin.get('query') or None,
            'task_ids': [t['id']], 'request_count': 1, 'seconds': rec['seconds'],
            'new_ids': summary.get('new_ids', []) if v['usable'] else [],
            'relevant_ids': [entry['listing_id']] if label in ('direct', 'adjacent', 'substitute') else [],
            'unrelated_ids': [entry['listing_id']] if label == 'unrelated_evidenced' else [],
            'uncertain_ids': [entry['listing_id']] if label == 'uncertain' else [],
            'status': 'successful' if v['usable'] else 'unavailable',
            'stop_reason': None if v['usable'] else 'source_error', 'observed_at': observed})
        return
    if result.status != 'ok':
        if 'query' in t:
            df.observe_round(s['research110']['frontier'], {'round_id': rec['attempt_id'], 'source': provider,
                'family': t.get('family', 'unknown'), 'stratum': t.get('family', 'unknown'),
                'query': t.get('query'), 'task_ids': [t['id']], 'request_count': 1, 'seconds': rec['seconds'],
                'new_ids': [], 'relevant_ids': [], 'unrelated_ids': [], 'uncertain_ids': [],
                'status': 'unavailable', 'stop_reason': 'access_blocked' if rec.get('failure_class') == 'access_restricted' else 'source_error',
                'observed_at': observed})
        return
    if 'query' in t:
        cards = competitors.parse_cards(provider, raw, limit=len(doc.cards))
        summary = _register(s, provider, cards, t, observed)
        rec['returned_cards'] = len(cards); rec['new_listing_ids'] = summary.get('new_ids', [])
        rec['new_listings'] = len(rec['new_listing_ids'])
        if not cards: rec['status'] = 'empty_or_unparsed'; rec['reason'] = 'no_cards_is_not_market_absence'
        df.observe_round(s['research110']['frontier'], {'round_id': rec['attempt_id'], 'source': provider,
            'family': t.get('family', 'unknown'), 'stratum': t.get('family', 'unknown'),
            'query': t.get('query'), 'task_ids': [t['id']], 'request_count': 1, 'seconds': rec['seconds'],
            'new_ids': rec['new_listing_ids'], 'relevant_ids': [], 'unrelated_ids': [],
            'uncertain_ids': rec['new_listing_ids'], 'status': 'successful' if cards else 'unknown',
            'stop_reason': None, 'observed_at': observed})
    elif stage == 'review':
        rows=review_admission.admit(s,rec,raw,observed_url)
        if rec['status']!='ok':
            return
        room=sb.remaining(s)['records']
        if len(rows)>room:
            rec['withheld_page']=dict(count=len(rows),reason='indivisible_page_exceeds_approved_records',
                sha256=fingerprint(rows))
            rec['status']='record_ceiling'
            rec['review_admission']['disposition']='withheld'
            rec['reason']='page_not_admitted_request_stays_charged'
            return
        seen = {competitors.normalize(x['row']['text']) for x in s['raw_rows'] if x['row']['kind'] == 'review' and x['row']['scope'] == t['package']}
        rec['received_records'] = len(rows)
        rec['new_review_texts'] = len({competitors.normalize(x['text']) for x in rows} - seen)
        for row in rows:
            _raw(s, row, t['id'])


def normalize(s):
    from .review_quality import audit_reviews
    from .listing_admission import audit_catalog, direct
    valid = []; review_inputs = []; rejected = []; entries = {(e['provider'], e['package']): e for e in registry(s)}
    seen = set()
    bindings = {}
    by_listing={e['listing_id']:e for e in entries.values()}
    audit_catalog(list(entries.values()),s['receipts'],s['plan'])
    for receipt in s['receipts']:
        for b in receipt.get('evidence_bindings',[]):
            bindings.setdefault(b['evidence_id'], []).append(b)
    for item in s['raw_rows']:
        row = normalize_ingest_date(item['row']); e = entries.get((row.get('source'), row.get('scope')))
        matches=bindings.get(row.get('evidence_id'),[])
        b=matches[0] if matches else {}
        target=by_listing.get(b.get('listing_id'))
        reason = None
        if item['row_sha256'] != fingerprint(item['row']): reason='raw_hash_mismatch'
        elif not matches or len({(v['raw_sha256'],v['task_id'],v['attempt_id']) for v in matches})!=1:
            reason='missing_or_ambiguous_authority'
            # Identity conflicts still reach review QA. They cannot pass ledger admission.
            if (row.get('kind')=='review' and len(matches)>1 and target and _active(s,target)
                    and all(v['listing_id']==target['listing_id'] and not v.get('reason') for v in matches)
                    and any(v['raw_sha256']==item['row_sha256'] for v in matches)):
                review_inputs.append(item)
        elif b.get('reason') or b.get('record_sha256')!=fingerprint(row): reason=b.get('reason') or 'record_digest_mismatch'
        elif not target or not _active(s,target): reason='inactive_listing'
        elif validate_row(row) or row.get('market') != s['plan']['scope']['market'] or row.get('dataset') != s['plan']['scope']['dataset']: reason = 'invalid_or_outside_cohort'
        elif e and (not e.get('profile') or not (e.get('pdp_validation', {}).get('usable') or e.get('native_identity'))): reason = 'pdp_not_usable'
        elif e and not _active(s, e): reason = 'user_narrowed_scope'
        elif b.get('purpose')=='listing_description' and b['task_id']!=target.get('profile_receipt_id'): reason='superseded_profile'
        elif e and e.get('identity_only') and b.get('purpose')!='review': reason='shared_description_not_a_witness'
        elif target and not target.get('identity_only') and not direct(target['assessment']): reason='unproven_actor_job_or_availability'
        elif e and e['assessment']['pool'] == 'excluded': reason = 'scope_conflict'
        elif row['kind'] == 'review' and e and e['assessment']['pool'] != 'direct_candidate' and not e.get('identity_only'): reason = 'not_direct_profiled'
        elif row['kind'] != 'review' and row['evidence_id'] in seen: reason = 'duplicate_id'
        if reason:
            rejected.append({'evidence_id': row.get('evidence_id'), 'reason': reason, 'raw_sha256': item['row_sha256']})
        else:
            seen.add(row['evidence_id']); valid.append(row)
            if row['kind'] == 'review': review_inputs.append(item)
    features = [r for r in valid if r['kind'] != 'review'][:s['budget']['records']]
    qa = audit_reviews(review_inputs, max_records=max(0, s['budget']['records']-len(features)),
                       per_product_cap=s['plan']['records_per_product'], as_of=s['updated_at'])
    # Conflicts denied before normalization remain visible to QA by receipt.
    # Never append them to row counts or pass them to the sampling algorithm.
    held = [dict(receipt_id=event['task']['id'], attempt=event['attempt_id'], pointer=issue['path'])
            for event in s['receipts']
            for issue in event.get('review_admission', {}).get('issues', ())
            if issue.get('reason') == 'REVISION_CONFLICT']
    if held:
        qa['held_conflicts'] = held
        qa['identity_conflicts'] += len(held)
    rows = features + qa['selected_rows']
    authority=ea._compile_ledger(rows,[e for e in entries.values() if _active(s,e)],s['receipts'],s['plan']['scope'],plan=s['plan'])
    rows=[r for r in rows if r['evidence_id'] in authority['accepted']]
    rejected_ids={r['evidence_id'] for r in rejected}
    rejected.extend(q for q in authority['quarantine'] if q['evidence_id'] not in rejected_ids)
    return rows, {'raw_count': len(s['raw_rows']), 'retained_count': len(rows),
                  'nonreview_retained': len(features), 'rejected_before_review_qa': rejected,
                  'review_quality': qa, 'independent_authors': None}


def coverage(s):
    from .discovery_frontier import coverage as frontier_coverage
    from .comprehensive import product_groups
    entries = registry(s); rows, qa = normalize(s)
    active = [e for e in entries if _active(s, e)]; profiles = [e for e in active if e.get('profile') and not e.get('identity_only')]
    direct = [e for e in profiles if e['assessment']['pool'] == 'direct_candidate']
    reviews = [r for r in rows if r['kind'] == 'review']; stars = Counter(str(r.get('stars') or 'unknown') for r in reviews)
    dual = frontier_coverage(s['research110']['frontier']); floor = s['plan']['coverage_floor']; gaps = []
    def gap(code, actual, target): gaps.append({'code': code, 'actual': actual, 'target': target})
    if not s['research110']['initial_cohort_frozen']: gap('initial_cohort_not_frozen', 0, 1)
    if dual['initial_coverage_ratio'] is None or dual['initial_coverage_ratio'] < floor['profile_ratio']: gap('initial_usable_pdp_coverage', dual['initial_coverage_ratio'], floor['profile_ratio'])
    if dual['current_coverage_ratio'] is None or dual['current_coverage_ratio'] < floor['profile_ratio']: gap('current_usable_pdp_coverage', dual['current_coverage_ratio'], floor['profile_ratio'])
    if dual['pending_count']: gap('unresolved_eligible_listings', dual['pending_count'], 0)
    families = {r['task'].get('family') for r in s['receipts'] if r['task']['stage'] in ('discovery','host_discovery') and r.get('returned_cards', 0)}
    if len(families) < floor['families']: gap('query_families', len(families), floor['families'])
    packages = {e['package'] for e in direct}; review_packages = {r['scope'] for r in reviews}
    if len(packages) < floor['direct_products']: gap('direct_candidate_product_scopes', len(packages), floor['direct_products'])
    if len(review_packages) < floor['review_products']: gap('review_product_scopes', len(review_packages), floor['review_products'])
    for star in floor['stars']:
        if not stars[str(star)]: gap('star_'+str(star), 0, 1)
    dated = qa['review_quality'].get('normalized_date_count', 0)
    if not reviews or dated/len(reviews) < floor['normalized_date_ratio']: gap('normalized_dates', dated/len(reviews) if reviews else 0, floor['normalized_date_ratio'])
    if s['plan']['native']:
        for provider in sb.PROVIDERS[:2]:
            if not any(r['source'] == provider for r in reviews): gap('direct_reviews_'+provider, 0, 1)
    # Semantic review and matrix completeness remain required, irrespective of
    # a numerical PDP floor. A successful parser cannot grant BUILD.
    strata=Counter()
    for e in profiles:
        node=s['research110']['frontier']['nodes'].get(e['listing_id'],{})
        labels={node.get('stratum','unknown'),e['assessment'].get('classification','unknown')}
        strata.update(labels)
    for stratum in sorted(set(floor['required_strata'])):
        if not strata[stratum]: gap('required_stratum_'+stratum,0,1)
    structural = deepcopy(gaps)
    for reason in s['plan']['host_required']: gap('host_'+reason, 0, 1)
    gap('independent_semantic_review', 0, 1)
    for job in s['plan']['critical_jobs']: gap('critical_job_adjudication:'+job['id'], 0, 1)
    if not s['plan']['critical_jobs']: gap('critical_job_plan', 0, 1)
    return {'schema_version': SCHEMA, 'gate_status': 'PARTIAL' if rows else 'BLOCKED',
        'sample_floor_status': 'PASS' if not structural else 'PARTIAL', 'full_coverage_floor_status': 'PASS' if dual['current_eligible_count'] and not dual['pending_count'] and not dual['blocked_count'] else 'PARTIAL',
        'gaps': gaps, 'structural_gaps': structural, 'profile_strata':dict(strata), 'strata_denominator':len(profiles), 'floor': floor, 'dual_coverage': dual,
        'unique_listings': len(entries), 'unique_package_candidates': len({e['package'] for e in entries}),
        'pdp_attempted_listings': sum(bool(e.get('pdp_validation')) for e in entries),
        'profile_marked_listings': len(profiles), 'individually_bound_review_only':sum(bool(e.get('identity_only') and e.get('profile')) for e in active),
        'profiled_listings': len(profiles), 'usable_profile_count': len(profiles),
        'eligible_profiles': dual['current_eligible_count'], 'profile_ratio': dual['current_coverage_ratio'],
        'direct_candidate_products': len(packages), 'canonical_verified_products': 0,
        'review_product_scopes': len(review_packages), 'review_rows': len(reviews),
        'review_stars': dict(stars), 'review_providers': dict(Counter(r['source'] for r in reviews)),
        'normalized_dates': dated, 'date_denominator': len(reviews), 'raw_and_retained': qa,
        'identity': product_groups([e['profile'] for e in profiles]), 'rows': rows,
        'evidence_sha256': fingerprint(rows), 'analysis_admission': 'draft_only',
        'market_representative': False, 'implementation_authorized': False,
        'canonical_identity_note': 'Package equality is a candidate group, not proof of cross-store product identity'}


def offer(s):
    entries = registry(s); tasks = pending(s); proposed = None; error = None
    try: proposed = sb.proposal(s, entries, tasks)
    except ValueError as exc: error = str(exc)
    active={e['package'] for e in entries if _active(s,e)}
    queue = follow_up.preview(s,entries) if s['research110']['initial_approval'] else {}
    ready = queue.get('eligible_for_profile_review',0)
    locked=bool(s.get('inflight')) or s.get('status') in ('stopped','running','host_required')
    if locked:
        proposed=None
        error='resolve_pending_or_stopped_state'
    draft_reason='draft_already_saved' if s.get('status')=='draft_paused' else 'resolve_pending_or_stopped_state' if locked else None
    narrow_reason='at_least_two_active_packages_required' if len(active)<2 else 'resolve_pending_or_stopped_state' if locked else None
    return {'schema_version': SCHEMA, 'checkpoint_sha256': sb.state_hash(s),
        'options': [{'choice': 'continue', 'enabled': proposed is not None, 'reason': error,
                     'stage_plan': proposed, 'delta': proposed['delta'] if proposed else None,
                     'custom_stage_selection_available': not locked and (bool(ready) or any(t['provider'] not in s['blocked_providers']+s['unavailable_providers'] for t in tasks)),
                     'follow_up_available': 0 if locked else ready,
                     'follow_up_unresolved': queue.get('unresolved',0)},
                    {'choice': 'narrow', 'enabled': not narrow_reason,'reason':narrow_reason},
                    {'choice': 'draft', 'enabled': not draft_reason,'reason':draft_reason}],
        'instruction': 'Use market-stage-plan for exact stages/providers/ceilings; verify and approve checkpoint/plan/delta. No network in preview, narrow or draft.'}


def choose(s, decision):
    require(isinstance(decision, dict) and decision.get('user_confirmed') is True and
            decision.get('checkpoint_sha256') == sb.state_hash(s), 'fresh exact explicit user choice required')
    require(not s.get('inflight'), 'outstanding reservation must be reconciled before changing authority')
    name = decision.get('choice')
    option=next((v for v in offer(s)['options'] if v['choice']==name),None)
    reviewed=(decision.get('plan') or {}).get('selection',{}).get('review_set')
    require(option and (option['enabled'] or name=='continue' and (option.get('custom_stage_selection_available') or reviewed)), 'disabled action: '+str((option or {}).get('reason')))
    if name == 'continue':
        proposed = decision.get('plan')
        sb.verify_proposal(s, registry(s), pending(s), proposed)
        require(decision.get('plan_sha256') == proposed['plan_sha256'] and decision.get('delta') == proposed['delta'], 'exact plan/hash/delta approval required')
        if s['plan']['budget_mode'] == 'locked_benchmark' and s['research110']['first_locked_snapshot'] is None:
            s['research110']['first_locked_snapshot'] = {'checkpoint_sha256': decision['checkpoint_sha256'],
                  'receipts_sha256': fingerprint(s['receipts']), 'budget': deepcopy(s['budget'])}
        sb.add_batch(s, proposed['delta'], decision)
        s['status'] = 'running'; s['stop_reason'] = None
    elif name == 'draft':
        s['status'] = 'draft_paused'; s['stop_reason'] = 'user_declined_more_research'
    elif name == 'narrow':
        packages = decision.get('packages'); available = {e['package'] for e in registry(s) if _active(s, e)}
        require(isinstance(packages, list) and packages and len(packages) == len(set(packages)) and set(packages) < available,
                'proper existing package subset required')
        require(isinstance(decision.get('reason'), str) and decision['reason'].strip() and isinstance(decision.get('label'), str) and decision['label'].strip(), 'narrowing label and reason required')
        s['selection'] = {'packages': packages, 'reason': decision['reason'], 'label': decision['label'],
                           'original_cohort_preserved': True}
        s['status'] = 'narrowed_paused'; s['stop_reason'] = 'user_narrowed_scope'
    else: raise ValueError('unknown choice')
    s['choices'].append(deepcopy(decision)); s['events'].append({'event':'user_choice_committed','choice':name,'choice_sha256':fingerprint(decision),'stop_reason':s['stop_reason'],'status':s['status']}); _authority(s)


def preview_narrow(s, packages):
    require(isinstance(packages, list) and packages, 'named package subset required')
    entries = registry(s); available = {e['package'] for e in entries if _active(s,e)}
    require(next(o['enabled'] for o in offer(s)['options'] if o['choice']=='narrow'),'narrowing unavailable')
    require(len(packages)==len(set(packages)) and set(packages) < available, 'unknown package or invalid proper subset')
    cohort = coverage(s)['dual_coverage']
    return {'checkpoint_sha256': sb.state_hash(s), 'original_initial_denominator': cohort['initial_eligible_count'],
        'original_current_denominator': cohort['current_eligible_count'], 'selected_package_count': len(set(packages)),
        'selected_listings': sum(e['package'] in packages for e in entries),
        'selected_usable': sum(e['package'] in packages and bool(e.get('profile')) for e in entries),
        'excluded_package_count': len(available-set(packages)), 'network_calls': 0, 'state_changed': False,
        'effect': 'Original cohort and gap remain visible; only active listings contribute to the decision. This is not completion.'}


@contextmanager
def workspace_lock(root):
    lock = root / 'market.lock'
    try: sio.mkdir(lock,exclusive=True)
    except FileExistsError: raise ValueError('workspace locked; use explicit market-recover after verifying the previous process stopped')
    record = json.dumps(dict(pid=os.getpid(),host=socket.gethostname(),created_at=now(),
                             token=os.urandom(16).hex())).encode()
    try:
        sio.publish(lock/'owner.json', record)
        yield
    finally:
        sio.remove(lock/'owner.json',missing=True,expected=record)
        sio.remove(lock,folder=True)


def operator_state(workspace):
    """Read the sealed head for an existing host grant. Never grants access."""
    from .durable_checkpoint import DurableCheckpointStore
    root = sio.checked(workspace)
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        state = vh.open_state(store)
        return dict(state,state_sha256=store._cache['report']['state']['state_sha256'])


def progress(s, checkpoint, inner):
    """Bounded progress only. No evidence rows, PRD, approval or synthesized totals."""
    last = s.get('inflight') or (s['receipts'][-1] if s['receipts'] else {})
    w = last.get('public_window') or {}
    task = last.get('task',{})
    profiles = {r['task'].get('listing_id') for r in s['receipts']
                if r['task']['stage'] in ('profile','exploration','host_profile')}
    attempted = len(set(s['registry']).intersection(profiles))
    return dict(schema_version='market-progress/1',research_id=s['research_id'],
                latest_checkpoint=checkpoint,checkpoint_sha256=inner,
                status=s['status'],stop_reason=s['stop_reason'],output_current=False,
                report_current=False,analysis_authorized=False,automatic_replay_allowed=False,
                reservation_open=bool(s.get('inflight')),used_requests=len(s['receipts'])+int(bool(s.get('inflight'))),
                committed_receipts=len(s['receipts']),resource_balance=sb.remaining(s),
                blocked_providers=s['blocked_providers'],unavailable_providers=s['unavailable_providers'],
                task_id=task.get('id'),listing=task.get('listing_id'),last_status=last.get('status'),
                listing_count=len(s['registry']),window={k:w.get(k) for k in
                   ('state','count','pages','last_added','continuity_gap','displayed')},
                unattempted_listings=len(s['registry'])-attempted,
                charged_public_slots=last.get('public_slots'),reason=last.get('reason'))


def materialize(workspace, expected):
    """Offline, explicit, checkpoint-pinned report. Never settle an open attempt."""
    from .durable_checkpoint import DurableCheckpointStore
    root = sio.checked(workspace)
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        s = vh.open_state(store)
        current = store._cache['report']['receipt']
        require(current['chain_sha256']==expected and not s.get('inflight'),
                'expected a closed exact generation')
        result = report(s,root,store=store,checkpoint=current)
        emit(root/'market-state.json',seal(s))
        return dict(schema_version='market-materialization/1',latest_checkpoint=current,
                    status=s['status'],receipt_sha256=result['receipt_sha256'],
                    checkpoint_sha256=result['checkpoint_sha256'],report_current=True,
                    automatic_replay_allowed=False,used_requests=result['used_requests'])


def _mark_progress(root, state, receipt):
    info = progress(state,receipt,state['state_sha256'])
    # Named mirrors are replaceable views. The exact historic state lives in
    # the journal and prior artifacts stay in their immutable bundles.
    stale = dict(schema_version='market-projection-pending/1',report_current=False,
                 generation=receipt['generation'],chain_sha256=receipt['chain_sha256'])
    emit(root/'market-state.json',stale)
    emit(root/'market-report.json',stale)
    # Reject stale analysis by name even in line-oriented consumers. The
    # historical files are retained in their immutable, bound bundles.
    for name in ('pdp-queue.json','public-reviews.jsonl','market-evidence.jsonl'):
        if (root/name).exists():
            atomic_text(root/name,json.dumps(stale)+'\n')
    emit(root/'market-progress.json',info)
    return info


def _save(store, root, s, reason):
    storage_start=time.monotonic()
    s['updated_at'] = now(); _authority(s)
    checkpoint = seal(s)
    receipt = store.commit(checkpoint, reason)
    # The mirror is a user projection only. A crash always loads the durable head.
    if reason in ('host_reserved','host_committed','visible_reservation_released'):
        store.progress = _mark_progress(root,checkpoint,receipt)
    elif reason in ('start_or_resume','tranche_boundary','scope_audit_committed','visible_target_deferred'):
        emit(root/'market-state.json', checkpoint)
    store.storage_seconds=getattr(store,'storage_seconds',0.0)+max(0,time.monotonic()-storage_start)
    return receipt


def scope_audit(workspace, response=None):
    """Offline stratified audit preview or exact evidence-bound attestation.

Reinstatement only restores a queue. It grants no calls or extra resources,
does not attest reviewer independence, and pauses for a fresh stage decision.
"""
    from .durable_checkpoint import DurableCheckpointStore
    from .discovery_frontier import audit_sample, audit
    root = Path(workspace)
    require(root.is_dir() and not root.is_symlink(), 'existing research workspace required')
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        s = verify(store.load())
        if response is None:
            return {'schema_version': SCHEMA, 'checkpoint_sha256': sb.state_hash(s),
                    'audit_sample': audit_sample(s['research110']['frontier']),
                    'follow_up': follow_up.preview(s,registry(s)),
                    'network_calls': 0, 'state_changed': False,
                    'reviewer_independence': 'not_verified'}
        require(isinstance(response, dict) and set(response) == {'checkpoint_sha256', 'reviews'},
                'exact checkpoint and reviews required; no budget fields permitted')
        require(response['checkpoint_sha256'] == sb.state_hash(s), 'stale audit checkpoint')
        require(not s.get('inflight'), 'reconcile outstanding reservation before scope audit')
        reviews = response['reviews']
        require(isinstance(reviews, list) and 0 < len(reviews) <= 1000, 'nonempty bounded audit reviews required')
        seen = set()
        for review in reviews:
            required = {'listing_id', 'result', 'reason', 'reviewer', 'assessment_sha256'}
            require(isinstance(review, dict) and set(review) == required, 'exact audit review fields required')
            lid = review['listing_id']
            require(lid not in seen and lid in s['research110']['frontier']['current'], 'unknown or duplicate audit listing')
            require(isinstance(review['reviewer'], str) and review['reviewer'].strip(), 'reviewer attribution required')
            require(review['assessment_sha256'] == fingerprint(s['research110']['frontier']['current'][lid]['assessment']), 'stale audit assessment')
            audit(s['research110']['frontier'], lid, review['result'], review['reason'],
                  reviewer=review['reviewer'], assessment_sha256=review['assessment_sha256'])
            seen.add(lid)
        s['events'].append({'event': 'scope_audit_committed', 'response_sha256': fingerprint(response),
                            'listing_ids': sorted(seen), 'network_calls': 0, 'independently_verified': False})
        s['status'] = 'awaiting_user'; s['stop_reason'] = 'scope_audit_requires_fresh_stage_choice'
        checkpoint = _save(store, root, s, 'scope_audit_committed')
        return report(s, root, store=store, checkpoint=checkpoint)


def run(cfg, workspace, *, confirmed=False, approved_plan=None, user_choice=None,
        transport=None, sleep=time.sleep, clock=time.monotonic, cancel_check=lambda: False,
        fault_hook=None, fixture=False):
    from .durable_checkpoint import DurableCheckpointStore
    from .market_research import _native_transport
    root = sio.checked(workspace); sio.mkdir(root)
    require(not root.is_symlink() and not (root/'market-state.json').is_symlink(), 'unsafe workspace')
    require(type(confirmed) is bool and type(fixture) is bool,'explicit execution flags required')
    entered=clock(); process_start=time.process_time(); wall_start=time.monotonic()
    native = transport is None; transport = transport or _native_transport
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        existing=any((root/x).exists() for x in ('market-state.json','checkpoints/current.json','checkpoints/first.json')) or (store.generations_path.exists() and bool(store._names()))
        s = vh.open_state(store) if existing else start(cfg)
        require(s['config_sha256'] == fingerprint(cfg), 'configuration drift; use exact stage choice or new workspace')
        require(s['plan'].get('evidence_authority_version') == ea.VERSION, 'prior execution contract is archive-only; start a fresh separately approved plan')
        if confirmed:
            require(s['plan']==plan(cfg),'current approval contract required')
            if 'delivery' in s['plan']:
                from .delivery import check_workspace
                check_workspace(s['plan'],root)
        if confirmed and approved_plan is not None:
            require(approved_plan == s['plan']['approval_sha256'], 'explicit exact initial plan approval required')
        if existing and not s.get('inflight') and user_choice is None and (s['status']!='running' or not confirmed):
            checkpoint=store._cache['report']['receipt']
            if confirmed:
                # A convenience file is a replaceable projection, never a recovery anchor.
                mirror=root/'market-state.json'
                try:
                    matches=strict_json(sio.read_bytes(mirror).decode('utf-8'))==seal(s)
                except (ValueError,FileNotFoundError,UnicodeError):
                    matches=False
                if not matches:
                    emit(mirror,seal(s))
            # Validate the artifact if it exists. Re-project a missing preview in memory only.
            if store.artifact_current_path.exists():
                bundle=store.verify_artifacts(require_current=False)
                if bundle['current_state_matches']:
                    result=strict_json(store.artifact_bytes(bundle,'market-report.json').decode('utf-8'))
                    require(result['checkpoint_sha256']==sb.state_hash(s) and result.get('receipt_sha256')==fingerprint({k:v for k,v in result.items() if k!='receipt_sha256'}), 'stale preview')
                    ea.validate_receipt(result,result['coverage']['rows'])
                    return result
            return report(s,checkpoint=checkpoint)
        if existing and confirmed and s.get('status')=='running' and s['research110']['initial_approval'] and not s.get('inflight') and user_choice is None:
            require(approved_plan==s['plan']['approval_sha256'], 'explicit matching approval required to resume a running tranche')
        if confirmed and not s['research110']['initial_approval']:
            require(approved_plan == s['plan']['approval_sha256'], 'explicit exact initial plan approval required')
            sio.require_ready(root)
            s['research110']['initial_approval'] = {'explicit': True, 'approval_sha256': approved_plan}
            sb.add_batch(s, s['plan']['budget'], {'user_confirmed': True, 'plan_sha256': approved_plan})
            s['stop_reason'] = None
        if user_choice is not None:
            require(s['research110']['initial_approval'] is not None, 'no initial consent')
            require(confirmed or user_choice.get('choice') in ('draft', 'narrow'), 'public access confirmation required')
            if type(user_choice) is pool.FinalPages:
                pool.activate(s,user_choice)
                _authority(s)
            elif 'parent_sha256' in user_choice:
                from .delivery import activate, DerivedCampaign
                require(type(user_choice) is DerivedCampaign,'use the verified campaign builder')
                activate(s, dict(user_choice), approved_plan)
            else:
                choose(s, user_choice)
        rr.ensure_observed(s)
        if s['inflight']:
            if s['inflight'].get('execution_kind') == 'host_reserved':
                raise ValueError('host reservation outstanding; commit actual receipt or explicit interrupted_unknown, never replay')
            rec = s['inflight']; rp.abandon_inflight(s, rec['task'])
            observed_before = rr.observe_state(s); charge_before = rr.charge_snapshot(s)
            rr.mark_unknown(s)
            s['inflight'] = None; s['status'] = 'awaiting_user'; s['stop_reason'] = 'interrupted_unknown'
            b = s['research110']['batches'][-1]
            s['elapsed_seconds'] = max(s['elapsed_seconds'], b['start_seconds'] + b['limits']['seconds'])
            s['wall_seconds'] = max(s['wall_seconds'], b['start_wall_seconds'] + b['limits']['wall_seconds'])
            accounting = {'observed_before_recovery': observed_before, 'charged_before': charge_before,
                          'charged_after': rr.charge_snapshot(s), 'attempt_duration_seconds': None,
                          'duration_status': 'unknown', 'dispatch_confirmed': None}
            ra.finish(s, rec)
            s['receipts'].append({**rec, 'status': 'interrupted_unknown', 'reason': 'outcome_unknown_not_replayed',
                                  'finished_at': None, 'timing_outcome': accounting})
            s['events'].append({'event': 'unknown_timing_charged_at_tranche_ceiling', 'task_id': rec['task']['id'],
                                'measured': False, 'reason': 'process_interrupted_no_automatic_replay', 'timing_outcome': accounting})
        if confirmed and native and s['plan']['scope']['dataset'] == 'synthetic' and (s['plan']['native'] or s['plan']['host_source']['adapter']!='host' and not s['plan'].get('refresh')):
            raise ValueError('synthetic research requires offline fixtures; no native contacts')
        if fixture: require(s['plan']['scope']['dataset'] == 'synthetic', 'fixtures cannot masquerade as real research')
        previous_kind = s['research110']['execution_kind']
        kind = 'offline_fixture' if fixture else 'native_http' if native else 'injected_transport'
        if confirmed:
            require(previous_kind in (None, kind), 'execution kind cannot change on resume')
            s['research110']['execution_kind'] = kind
        checkpoint = _save(store, root, s, 'start_or_resume')
        if fault_hook: fault_hook('start_committed', s)
        begin = entered; previous = s['elapsed_seconds']; prior_wall = s['wall_seconds']; prior_observed = rr.observe_state(s)
        def update_time():
            duration = max(0, clock()-begin)
            s['elapsed_seconds'] = previous + duration; s['wall_seconds'] = prior_wall + duration
            rr.add_observed(s, prior_observed, duration, duration)
        if s['status'] == 'running' and confirmed:
            while True:
                update_time()
                if cancel_check(): s['status'] = 'stopped'; s['stop_reason'] = 'cancelled'; break
                tasks = pending(s)
                # The initial cohort freezes when this authorized discovery
                # tranche is exhausted, even if wider query families remain.
                if not s['research110']['initial_cohort_frozen'] and not any(t['stage'] in ('discovery', 'host_discovery') and _can(s, t, delay=2 if s['receipts'] else 0) for t in tasks):
                    _freeze(s); checkpoint = _save(store, root, s, 'initial_cohort_frozen'); tasks = pending(s)
                # Retry authority never increases first-attempt stage capacity.
                native_tasks = pool.order(s,[t for t in tasks if not host_action(t)])
                if pool.policy(s['plan']) and pool.closed(s['research110']['batches'][-1]):
                    native_tasks=[t for t in native_tasks if t['stage'] in pool.PAGES]
                if pool.policy(s['plan']) and len(s['research110']['batches'])==1:
                    capacity=pool.allocation(s)
                    if not capacity['http_left']:break
                    native_tasks=[t for t in native_tasks if capacity['source_left'].get(t['provider'])]
                native_tasks.sort(key=lambda t: 0 if rp.task_state(s, t).get('state') == 'cooldown' else 1)
                selected = next((t for t in native_tasks if _can(s, t, delay=2 if s['receipts'] else 0)), None)
                if selected is None:
                    waits = []
                    for t in native_tasks:
                        ts = rp.task_state(s, t); route = s['research18']['routes'].get(rp.endpoint(t), {})
                        when = max(ts.get('eligible_at', 0), route.get('eligible_at', 0))
                        rem = sb.remaining(s)
                        paid=s['research110']['batches'][-1].get('approval',{}).get('plan',{}).get('pdp_scope',{})
                        if paid.get('retry_only') and t['id'] not in paid['retry_only']:continue
                        if paid.get('tranche_targets') and t.get('listing_id') not in paid['tranche_targets']:continue
                        if ts.get('state') == 'cooldown' and ra.eligible(s, t, s['elapsed_seconds'], ignore_cooldown=True) and route.get('state') not in ('exhausted', 'access_restricted', 'permanent_unavailable') and rem['records'] > 0 and 0 < when-s['elapsed_seconds'] and when-s['elapsed_seconds']+3 <= min(rem['seconds'], rem['wall_seconds']) and rem['requests'] and rem['per_provider'][t['provider']] and t['provider'] not in s['blocked_providers']:
                            waits.append(when-s['elapsed_seconds'])
                    if waits:
                        before = clock(); sleep(min(waits)); update_time()
                        s['research18']['waits'].append({'requested_seconds': min(waits), 'actual_seconds': clock()-before, 'reason': 'bounded_retry_cooldown'})
                        checkpoint = _save(store, root, s, 'retry_wait')
                        if clock() > before: continue
                    break
                t = selected; provider = t['provider']; payload = None
                if s['receipts']: sleep(2); update_time()
                if not _can(s, t): break
                url,ctype,payload=execution.address(s['research_id'],t)
                previous_task_state = deepcopy(s['research18']['tasks'].get(t['id']))
                previous_route_state = deepcopy(s['research18']['routes'].get(rp.endpoint(t)))
                _authority(s)
                authority = ra.reserve(s, t)
                rec = {'task': t, 'budget_authority': authority, 'url': url, 'started_at': now(), 'execution_kind': kind,
                       **rp.begin_attempt(s, t, s['elapsed_seconds']),
                       'timeout_seconds': min(15, sb.remaining(s)['seconds'], sb.remaining(s)['wall_seconds']),
                       'timing_reservation': {'observed_before': rr.observe_state(s), 'charged_before': rr.charge_snapshot(s),
                                              'remaining_at_reservation': sb.remaining(s)}}
                execution.bind(s,rec)
                s['inflight'] = rec
                checkpoint = _save(store, root, s, 'native_reserved')
                store._dispatch_ticket=(id(rec),checkpoint['chain_sha256'])
                if fault_hook:
                    try:
                        fault_hook('native_reserved', s)
                    except BaseException:
                        # A controlled interruption can publish a truthful mirror.
                        # Hard process death is handled solely by the journal.
                        emit(root/'market-state.json', store.load())
                        raise
                # Fsync/render preparation consumes real time. Recheck after
                # durable reservation, immediately before physical dispatch.
                update_time(); after_reserve = sb.remaining(s)
                from .delivery import window_open
                if cancel_check() or not window_open(s) or after_reserve['records'] <= 0 or min(after_reserve['seconds'], after_reserve['wall_seconds']) < s['research18']['policy']['min_timeout'] or provider in s['blocked_providers'] + s['unavailable_providers']:
                    ra.finish(s, rec, returned=True)
                    s['inflight'] = None
                    if previous_task_state is None: s['research18']['tasks'].pop(t['id'], None)
                    else: s['research18']['tasks'][t['id']] = previous_task_state
                    if previous_route_state is None: s['research18']['routes'].pop(rp.endpoint(t), None)
                    else: s['research18']['routes'][rp.endpoint(t)] = previous_route_state
                    s['events'].append({'event': 'known_not_dispatched_reservation_released', 'task_id': t['id'],
                                        'reason': 'deadline_or_cancel_after_durable_reservation', 'charged_requests': 0, 'attempt_id': rec['attempt_id'], 'retry_slot_id': authority.get('slot_id')})
                    s['status'] = 'awaiting_user'; s['stop_reason'] = 'deadline_before_dispatch'
                    checkpoint = _save(store, root, s, 'known_not_dispatched')
                    break
                _authority(s)
                rec['timeout_seconds'] = min(15, after_reserve['seconds'], after_reserve['wall_seconds'])
                if 'delivery' in s['plan']:
                    deadline=campaign.instant(s['plan']['delivery']['expires_at'])
                    rec['timeout_seconds']=min(rec['timeout_seconds'],(deadline-campaign.utc()).total_seconds())
                at = clock()
                try:
                    with execution.dispatch(s,rec,checkpoint,url,ctype,payload,store=store):
                        if native and t.get('adapter')=='appstore':
                            from .discovery import request_public_json
                            r=request_public_json(url)
                        elif native and t['provider'] in ('bazaar','myket'):
                            from .portable import PublicHTTP
                            r=PublicHTTP().open(rec,url,ctype,payload)
                        else:r = transport(url, ctype, **({'payload': payload} if payload else {}), timeout=rec['timeout_seconds'])
                except (OSError, TimeoutError) as exc:
                    from .transport import signal
                    r = Result('unavailable', retryable=True, reason='transport_error',transport_signal=signal(exc))
                if native and t['provider'] in ('bazaar','myket'):
                    from .portable import quarantine
                    r=quarantine(r)
                    if r.reason=='unknown_send_quarantined':
                        rec['transport_signal']=r.transport_signal or 'transport_unknown'
                        s['status']='awaiting_user';s['stop_reason']=r.reason
                update_time(); observed = now()
                rec.update(status=r.status, http_status=r.http_status, reason=r.reason,
                           seconds=max(0, clock()-at), finished_at=observed,
                           body_sha256=hashlib.sha256((r.body or '').encode('utf-8')).hexdigest())
                rec['timing_outcome'] = {'attempt_duration_seconds': rec['seconds'], 'duration_status': 'observed',
                                         'dispatch_confirmed': True, 'observed_at_commit': rr.observe_state(s),
                                         'charged_at_commit': rr.charge_snapshot(s)}
                if getattr(r,'http_diagnostic',None):
                    rec['http_diagnostic']=r.http_diagnostic
                    rec['error_body_retained']=False
                rp.classify(s, t, r, rec, s['elapsed_seconds'])
                if rec['failure_class'] == 'access_restricted' and provider not in s['blocked_providers']:
                    s['blocked_providers'].append(provider)
                raw_start = len(s['raw_rows'])
                try: _ingest(s, t, r, rec, observed, url)
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, IndexError) as exc:
                    rec['status'] = 'parser_or_schema_mismatch'; rec['reason'] = type(exc).__name__ + ': invalid source payload'
                    if t['stage'] in ('profile', 'exploration'):
                        from .discovery_frontier import invalidate_profile
                        entry = s['registry'][provider+':'+t['package']]
                        entry['profile'] = None
                        if entry.get('pdp_validation'):
                            entry['pdp_validation'].update(usable=False, profile=None, status='uncertain_payload', disposition='uncertain_payload')
                            entry['pdp_validation']['reasons'].append('coordinator_ingest_failed_closed')
                        invalidate_profile(s['research110']['frontier'], entry['listing_id'], 'coordinator_ingest_failed_closed',
                                           provenance={'task_id':t['id'],'error_type':type(exc).__name__})
                meter.finish(rec,len(s['raw_rows'])-raw_start)
                ea.attach(rec, s['raw_rows'][raw_start:], s['registry'], s['plan']['scope'],plan=s['plan'])
                if pool.policy(s['plan']) and rec.get('retry_decision')=='scheduled':
                    rp.task_state(s,t)['state']='exhausted'
                    rec.update(task_state='exhausted',retry_decision='no_retry_authority')
                if rec.get('retry_decision') == 'scheduled' and rp.task_state(s,t).get('state') == 'cooldown':
                    rec['retry_eligible_at'] = rp.task_state(s,t)['eligible_at']
                ra.finish(s, rec)
                s['receipts'].append(rec); s['inflight'] = None
                checkpoint = _save(store, root, s, 'review_committed' if t['stage'] == 'review' else 'native_committed')
                if fault_hook: fault_hook('review_committed' if t['stage'] == 'review' else 'native_committed', s)
                if s['stop_reason']=='unknown_send_quarantined':
                    break
            update_time(); tasks = pending(s)
            if s['status'] == 'running':
                s['status'] = 'host_required' if any(host_action(t) and _can(s,t) for t in tasks) else 'awaiting_user'
                s['stop_reason'] = 'authorized_host_handoff_pending' if s['status'] == 'host_required' else 'approved_tranche_finished'
        elif s['status'] == 'running': s['stop_reason'] = 'public_access_not_confirmed'
        if confirmed and not s['research110']['initial_cohort_frozen']:
            if not any(t['stage'] in ('discovery', 'host_discovery') and _can(s, t) for t in pending(s)): _freeze(s)
        if confirmed:
            f = sb.estimate(s, registry(s), pending(s))
            s['research110']['forecast_history'].append({'reason': 'tranche_or_pause_boundary', 'observed_at': now(),
                'requests_used': len(s['receipts']), 'remaining_requests': f['remaining_requests'],
                'remaining_engine_seconds': f['remaining_engine_seconds'], 'latency': f['latency']})
        if fault_hook: fault_hook('before_report', s)
        if confirmed and (not user_choice or s['status'] in ('awaiting_user','host_required')):
            update_time()
        checkpoint = _save(store, root, s, 'tranche_boundary')
        if s['status']=='host_required' and (runtime.policy(s['research110']['batches'][-1]) or {}).get('transit'):
            return _mark_progress(root,seal(s),checkpoint)
        render_start=time.monotonic()
        result=report(s, root, store=store, checkpoint=checkpoint)
        elapsed=max(0,time.monotonic()-wall_start)
        emit(root/'process-timing.json',{'checkpoint_sha256':result['checkpoint_sha256'],
             'wall_to_artifact_seconds':elapsed,'process_cpu_seconds':max(0,time.process_time()-process_start),
             'storage_seconds_including_fsync':getattr(store,'storage_seconds',0),
             'report_generation_and_publication_seconds':max(0,time.monotonic()-render_start),
             'injected_clock_elapsed':max(0,clock()-entered) if clock is not time.monotonic else None,
             'engine_active_seconds':result['time_accounting']['engine_seconds'],
             'model_seconds':result['time_accounting'].get('exact_host_model_seconds'),
             'external_user_wait_seconds':None,'complete_process_lifetime_seconds':None,
             'basis':'local intervals to published artifacts, includes checkpoint overhead, excludes process startup and timing file'})
        return result


def reassess(cfg,workspace,state_sha256):
    """Reproject verified, paused receipts without acquiring any dispatch rights."""
    from .durable_checkpoint import DurableCheckpointStore
    from .application_role import VERSION, applies
    root=sio.checked(workspace)
    with workspace_lock(root):
        store=DurableCheckpointStore(root/'checkpoints')
        s=verify(store.load())
        require(state_sha256==sb.state_hash(s) and s['config_sha256']==fingerprint(cfg)
                and s['plan']==plan(cfg) and s['status']=='awaiting_user' and not s.get('inflight')
                and s['plan'].get('page_contract') and applies(s['plan']['frontier_scope']),
                'exact paused native checkpoint, configuration and applicable workflow required')
        bundle=store.verify_artifacts(require_current=True)
        prior=strict_json(store.artifact_bytes(bundle,'market-report.json').decode('utf-8'))
        require(prior['checkpoint_sha256']==state_sha256 and prior['receipts']==s['receipts']
                and prior['receipt_sha256']==fingerprint({k:v for k,v in prior.items() if k!='receipt_sha256'}),
                'prior projection does not match state')
        ea.validate_receipt(prior,prior['coverage']['rows'])
        if prior.get('application_policy')==VERSION:return prior
        return report(s,root,store=store,checkpoint=store._cache['report']['receipt'])


def report(s, root=None, *, store=None, checkpoint=None):
    from .research_intelligence import _project_landscape as landscape
    c = coverage(s); entries = registry(s); tasks = pending(s); forecast = sb.estimate(s, entries, tasks)
    c['analysis_admission'] = {'awaiting_user': 'awaiting_user_choice', 'host_required': 'pending_host_work', 'running': 'not_started'}.get(s['status'], 'draft_only')
    result = {'schema_version': SCHEMA, 'research_id': s['research_id'], 'scope': s['plan']['scope'],
        'status': s['status'], 'stop_reason': s['stop_reason'], 'checkpoint_sha256': sb.state_hash(s),
        'execution_kind': s['research110']['execution_kind'] or 'not_executed', 'budget': s['budget'],
        'used_requests': len(s['receipts']) + int(bool(s['inflight'])), 'elapsed_seconds': s['elapsed_seconds'],
        'stage_attempts': dict(Counter(r['task']['stage'] for r in s['receipts'])),
        'provider_attempts': dict(Counter(r['task']['provider'] for r in s['receipts'])),
        'receipts': deepcopy(s['receipts']), 'registry': entries, 'coverage': c, 'choices': deepcopy(s['choices']),
        'selection': s['selection'], 'pending_tasks': tasks, 'blocked_providers': s['blocked_providers'],
        'unavailable_providers': s['unavailable_providers'], 'host_observations': s['host_observations'],
        'host_handoff': {'status': 'required_not_independently_verified', 'sources': s['plan']['host_required']},
        'staged_forecast': forecast, 'budget_accounting': sb.counts(s), 'retry_authority': ra.ledger(s), 'unused_capacity': sb.unused(s, tasks),
        'forecast_history': deepcopy(s['research110']['forecast_history']),
        'frontier': deepcopy(s['research110']['frontier']), 'latest_checkpoint': checkpoint,
        'time_accounting': rr.time_accounting(s), 'events': deepcopy(s['events']),
        'active_batch': ({k: deepcopy(s['research110']['batches'][-1][k]) for k in ('index','limits','started_at','batch_sha256')} if s['research110']['batches'] else None),
        'record_budget_accounting': {'raw_received': len(s['raw_rows']), 'retained': len(c['rows']), 'cap': s['budget']['records'],
            'raw_indivisible_page_spill': max(0, len(s['raw_rows'])-s['budget']['records'])},
        'implementation_authorized': False, 'scheduler_authorized': False, 'public_release_authorized': False}
    if pool.policy(s['plan']):
        result['shared_budget']=pool.summary(s,entries,tasks)
        result['unused_capacity']['automatically_transferred']=any(result['shared_budget']['above_initial_store_target'].values())
    if s['plan'].get('refresh'):result['monitor_comparison']=refresh.compare(s)
    validation_reasons=Counter(reason for e in entries for reason in (e.get('pdp_validation') or {}).get('reasons',[]))
    result['review_dispositions']=dict(Counter((r.get('review_admission') or {}).get('disposition',r['status'])
            for r in s['receipts'] if r['task']['stage'] in review_admission.STAGES))
    result['review_recovery']='A missing identity remains unknown. A separately authorized host source requires an independent listing and fresh plan. No source substitution.'
    result['evidence_disposition']={'raw':len(s['raw_rows']), 'active':len(c['rows']),
        'removed':dict(Counter(i['reason'] for i in c['raw_and_retained']['rejected_before_review_qa'])),
        'duplicate_description_listings':validation_reasons['cross_package_duplicate_description'],
        'empty_reason':None if c['rows'] else 'all_profile_claims_retracted_duplicate_descriptions' if s['raw_rows'] and validation_reasons['cross_package_duplicate_description'] and not c['usable_profile_count'] else 'no_admissible_observation',
        'raw_audit_preserved':True,'absence_established':False}
    result['resource_accounting']=meter.statement(s['research110']['batches'],s['receipts'],len(c['rows']))
    result['evidence_authority_version'] = ea.VERSION
    result['critical_jobs'] = deepcopy(s['plan']['critical_jobs'])
    result['approved_plan'] = deepcopy(s['plan'])
    result['execution_audit'] = execution.audit_record(s)
    authority = ea._compile_ledger(c['rows'], [e for e in entries if _active(s,e)], s['receipts'], s['plan']['scope'],plan=s['plan'])
    result['competition_landscape'] = landscape([e for e in entries if _active(s, e)], c['rows'], s['plan']['critical_jobs'], s['plan']['scope'], host_observations=s['host_observations'], strict_listing_identity=True, authority=authority)
    from .decision_scope import _split as split
    result['decision_matrix'], result['research_audit'] = split(result)
    result['wizard_revision'] = 2
    if 'delivery' in s['plan']:
        result['delivery_policy'] = s['plan']['delivery']
    if s['status'] != 'running': result['wizard'] = offer(s)
    result['wizard_text'] = decision_text(result)
    if s['plan'].get('page_contract'):
        from .application_role import VERSION, applies
        if applies(s['plan']['frontier_scope']):result['application_policy']=VERSION
    result['receipt_sha256'] = fingerprint(result)
    if s['plan'].get('page_contract'):
        from .page_analysis import project
        result=project(result,result['receipt_sha256'])
        c=result['coverage']
    if root is not None:
        root = Path(root)
        artifacts = {'market-report.json': json.dumps(result, ensure_ascii=False, indent=2)+'\n',
                     'market-evidence.jsonl': ''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in c['rows'])}
        if 'native_page_analysis' in result:
            artifacts['public-reviews.jsonl']=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in result['native_page_analysis']['complete_observations'])
            artifacts['pdp-queue.json']=json.dumps(result['native_page_analysis']['worklist'],ensure_ascii=False,indent=2)+'\n'
        if store: store.commit_artifacts(artifacts, reason='research_report', expected_state_sha256=fingerprint(seal(s)))
        for name, value in artifacts.items(): atomic_text(root/name, value)
        if store and checkpoint:
            info=progress(s,checkpoint,result['checkpoint_sha256'])
            emit(root/'market-progress.json',dict(info,output_current=True,report_current=True,
                                                 receipt_sha256=result['receipt_sha256']))
    return result


def decision_text(r, locale='fa', *, archival=False):
    c = r['coverage']; d = c['dual_coverage']; f = r['staged_forecast']; rem = r['unused_capacity']['remaining']; estimate = f['remaining_engine_seconds']
    timing = rr.project_time(r); observed = timing.get('observed_engine_seconds_lower_bound'); charged = timing.get('charged_engine_seconds'); reason = r.get('stop_reason')
    initial_pct = 'unknown' if d['initial_coverage_ratio'] is None else f'{100*d["initial_coverage_ratio"]:.1f}%'
    current_pct = 'unknown' if d['current_coverage_ratio'] is None else f'{100*d["current_coverage_ratio"]:.1f}%'
    options={v['choice']:v for v in (r.get('wizard') or {}).get('options',[])}
    def action(code,label):
        item=options.get(code,{})
        if item.get('enabled'): return label
        why=item.get('reason') or 'no_authorized_decision'
        if code=='continue' and item.get('custom_stage_selection_available'):
            return ('Review custom stage limits' if locale=='en' else 'بررسی سقف مرحلهٔ سفارشی')+' ('+str(why)+')'
        return ('Unavailable' if locale=='en' else 'غیرفعال')+' ('+str(why)+')'
    disposition=r.get('evidence_disposition') or {}
    ready=options.get('continue',{}).get('follow_up_available',0)
    why_empty=(('Review uncertain listings ('+str(ready)+') with market-stage-plan --follow-up priority. A fresh profile and conditional first review each cost one request. Confirm the exact plan in sani-wizard. ' if locale=='en' else
                'پیگیری '+str(ready)+' مورد نامطمئن با market-stage-plan --follow-up priority. هر پروفایل و هر صفحه نظر یک درخواست جدا دارد. طرح دقیق را در سانی بررسی و تأیید کنید. ') if ready else '')
    if 'native_page_analysis' in r:
        from .page_analysis import summary
        why_empty=summary(r,locale,archival=archival)
        if ready:
            why_empty+=('One recheck includes the reviews embedded on the verified page. ' if locale=='en'
                        else 'هر بازبینی شامل متن نظرات همان صفحه است. ')
    if disposition.get('empty_reason')=='all_profile_claims_retracted_duplicate_descriptions':
        why_empty+=('All active evidence was withheld because descriptions repeated across packages. Raw observations remain in the private audit. ' if locale=='en' else 'توضیح تکراری میان بسته‌های متفاوت باعث کنار گذاشتن شواهد شد. مشاهدات خام در بایگانی خصوصی محفوظ است. ')
    if not archival and ('delivery_policy' in r or r['status'] in ('draft_paused','host_required','stopped')):
        if r['status']=='host_required':
            label=('Host step within existing authority' if locale=='en' else 'نوبت اجرای مجاز میزبان است. این پیام درخواست بودجه نیست.')
        elif r['status']=='stopped':
            label=('Stopped. Preserve the receipt.' if locale=='en' else 'اجرا متوقف است. رسید و علت توقف را حفظ کن.')
        else:
            label=('Use the current evidence for delivery.' if locale=='en' else 'گزارش را با شواهد موجود تحویل بده. برای تحویل تأیید تازه نگیر.')
        return why_empty+label+' '+str(reason)
    if locale == 'en':
        return (why_empty+f'Sani | {r["status"]}. Stop reason: {reason}. {c["unique_listings"]} store listings, {c["unique_package_candidates"]} package IDs, '
                f'{c["canonical_verified_products"]} independently verified canonical products. Usable PDPs: {c["usable_profile_count"]}.\n'
                f'Fixed initial cohort: {d["initial_usable_count"]}/{d["initial_eligible_count"]} ({initial_pct}). '
                f'Current eligible: {d["current_usable_count"]}/{d["current_eligible_count"]} ({current_pct}). New listings: {d["newly_discovered_count"]}.\n'
                f'Raw observations {c["raw_and_retained"]["raw_count"]}; retained {c["raw_and_retained"]["retained_count"]}; review rows {c["review_rows"]}. '
                f'Budget {r["used_requests"]}/{r["budget"]["requests"]}; remaining tranche {rem["requests"]} entries, {rem["seconds"]:.1f} engine seconds.\n'
                f'Observed engine lower bound: {observed if observed is not None else "unknown"}s; charged engine: {charged if charged is not None else "unknown"}s; unknown durations: {timing.get("unknown_duration_attempts")}.\n'
                f'Conditional remaining serial engine estimate low/base/high: {estimate["low"]}/{estimate["base"]}/{estimate["high"]}s. Full wall/model/user wait unknown.\n'
                f'1. {action("continue","Continue: select exact stages/providers/request/time/record limits with market-stage-plan, verify and approve its checkpoint/hash/delta.")}\n'
                f'2. {action("narrow","Narrow: preview a named subset offline; original denominator remains visible.")}\n'
                f'3. {action("draft","Save a provisional draft with gaps; no extra contacts.")}\n'
                f'Checkpoint: {r["checkpoint_sha256"]}. Pending/blocked: {d["pending_count"]}/{d["blocked_count"]}. No market-completion or BUILD approval.')
    return (why_empty+f'سانی | وضعیت ثبت‌شده: {r["status"]}؛ علت توقف: {reason}؛ نمای ثابت آفلاین.\n'
        f'{c["unique_listings"]} صفحهٔ فهرست فروشگاه (Listing)، {c["unique_package_candidates"]} شناسهٔ بسته، '
        f'{c["canonical_verified_products"]} محصول با هویت مستقل تأییدشده؛ PDP معتبر: {c["usable_profile_count"]}.\n'
        f'گروه واجد اولیه با مخرج ثابت: {d["initial_usable_count"]} از {d["initial_eligible_count"]} ({initial_pct}). '
        f'واجد فعلی: {d["current_usable_count"]} از {d["current_eligible_count"]} ({current_pct})؛ موارد تازه: {d["newly_discovered_count"]}.\n'
        f'مشاهدات خام: {c["raw_and_retained"]["raw_count"]}؛ رکورد نگه‌داشته: {c["raw_and_retained"]["retained_count"]}؛ نظر نگه‌داشته: {c["review_rows"]}. '
        f'مصرف {r["used_requests"]}/{r["budget"]["requests"]} مدخل؛ مانده همین مرحله {rem["requests"]} مدخل و {rem["seconds"]:.1f} ثانیه موتور.\n'
        f'حد پایین زمان مشاهده‌شده موتور: {observed if observed is not None else "نامعلوم"} ثانیه؛ زمان شارژ حفاظتی/مصرف بودجه: {charged if charged is not None else "نامعلوم"} ثانیه؛ مدت نامعلوم: {timing.get("unknown_duration_attempts")}.\n'
        f'برآورد مشروط زمان سری موتور کم/پایه/زیاد: {estimate["low"]}/{estimate["base"]}/{estimate["high"]} ثانیه؛ زمان کل میزبان، مدل و انتظار کاربر معلوم نیست.\n'
        f'۱. {action("continue","ادامه: مرحله، منبع و سقف دقیق درخواست/زمان/رکورد را با market-stage-plan انتخاب کنید؛ پس از verify، همان checkpoint/hash/delta را صریحاً تأیید کنید.")}\n'
        f'۲. {action("narrow","محدودسازی: پیش‌نمایش آفلاین زیرمجموعهٔ نام‌دار؛ مخرج اصلی و شکاف آن محفوظ است.")}\n'
        f'۳. {action("draft","ذخیرهٔ پیش‌نویس مشروط با شکاف‌ها؛ بدون تماس اضافه.")}\n'
        f'آخرین checkpoint: {r["checkpoint_sha256"]}. در انتظار/مسدود: {d["pending_count"]}/{d["blocked_count"]}. تکمیل کل بازار و مجوز ساخت تأیید نشده است.')


def recover(workspace, *, release_stale_lock=False, repair_pointer=False):
    from .durable_checkpoint import DurableCheckpointStore
    root = sio.checked(workspace); lock = root/'market.lock'
    if lock.exists():
        require(release_stale_lock, 'workspace lock requires explicit stale-lock recovery')
        raw = sio.read_bytes(lock/'owner.json', 16384)
        owner = strict_json(raw.decode('utf-8'))
        require(owner.get('host') == socket.gethostname(), 'lock owner liveness unknown on this host')
        require(sio.process_exited(owner['pid']), 'owner process still exists; do not unlock an active research run')
        sio.remove(lock/'owner.json',expected=raw); sio.remove(lock,folder=True)
    store = DurableCheckpointStore(root/'checkpoints')
    store_lock = store.inspect_lock()
    if store_lock:
        require(release_stale_lock, 'durable store lock requires explicit stale-lock recovery')
        store.break_stale_lock(expected_token=store_lock['token'], reason='explicit market-recover after verified owner exit')
    result = store.recover(repair_current=False)
    if result.get('state'):
        verify(result['state'])
        if repair_pointer:
            result = store.recover(repair_current=True)
            verify(result['state'])
            emit(root/'market-state.json', result['state'])
    return result


def close_campaign(workspace,digest,checkpoint,*,automatic=False):
    # No refund and no new authority. Also the escape hatch on elapsed expiry.
    from .durable_checkpoint import DurableCheckpointStore
    root=sio.checked(workspace)
    with workspace_lock(root):
        store=DurableCheckpointStore(root/'checkpoints')
        state=vh.open_state(store)
        b=state['research110']['batches'][-1]
        require(campaign.config(b) and b['approval']['plan_sha256']==digest and
                state['status']=='host_required' and not state.get('inflight') and
                sb.state_hash(state)==checkpoint,'idle active campaign and exact checkpoint required')
        state['status']='awaiting_user'
        if automatic:
            require(not any(host_action(t) and _can(state,t) for t in pending(state)), 'action remains affordable')
        state['stop_reason']='elapsed_deadline' if campaign.seconds_left(b,now())<=0 else (
            'no_affordable_authorized_turn' if automatic else 'owner_stopped')
        state['events'].append(dict(event='campaign_closed',plan_sha256=digest,at=now(),calls=0))
        head=_save(store,root,state,'campaign_closed')
        emit(root/'market-state.json',seal(state))
        result=report(state,root,store=store,checkpoint=head)
        return dict(status=state['status'],reason=state['stop_reason'],network_calls=0,
                    receipt_sha256=result['receipt_sha256'],checkpoint_sha256=result['checkpoint_sha256'])


def defer_visible(cfg, workspace, checkpoint_sha256, listing_id, reason):
    result = defer_visible_group(cfg, workspace, checkpoint_sha256,
                                 [dict(listing_id=listing_id, reason=reason)])
    return dict(result, deferred=listing_id, reason=reason)


def defer_visible_group(cfg, workspace, checkpoint_sha256, entries):
    """Verify the ordered, eligible prefix on a private state before a single write."""
    from .durable_checkpoint import DurableCheckpointStore
    from .review_snapshot import STOP_REASONS, DEFER_EVENT
    root = sio.checked(workspace)
    require(isinstance(entries, list) and entries and all(
        type(r) is dict and set(r)=={'listing_id','reason'} and type(r['listing_id']) is str
        and r['reason'] in STOP_REASONS for r in entries) and
        len(set(r['listing_id'] for r in entries))==len(entries), 'invalid deferrals')
    with workspace_lock(root):
        store=DurableCheckpointStore(root/'checkpoints')
        s=vh.open_state(store)
        require(s['config_sha256']==fingerprint(cfg) and s['plan']==plan(cfg)
                and s['status']=='host_required' and not s.get('inflight')
                and sb.state_hash(s)==checkpoint_sha256,'exact unreserved active checkpoint required')
        def first():
            return next((x for x in pending(s) if host_action(x) and _can(s,x)),None)
        t=first()
        for row in entries:
            require(t and t.get('page_action') in ('more','expand') and t.get('session')
                    and t['listing_id']==row['listing_id'], 'only the next active tab can be deferred')
            s['events'].append(dict(event=DEFER_EVENT, **row, task_id=t['id'],
                session=t['session'],profile_attempt=t['profile_attempt'],prior_sha256=t['prior_sha256'],
                from_checkpoint=checkpoint_sha256,calls=0))
            t=first()
        s['status']='host_required' if t else 'awaiting_user'
        s['stop_reason']='authorized_host_handoff_pending' if t else 'host_tranche_finished'
        checkpoint=_save(store,root,s,DEFER_EVENT)
        result=report(s,root,store=store,checkpoint=checkpoint)
        return dict(status=result['status'],deferred=entries,
                    checkpoint_sha256=result['checkpoint_sha256'],network_calls=0,
                    next_task=t,receipt_sha256=result['receipt_sha256'])


def release_unsent(cfg,workspace,turn,reason):
    """Only the original, unspent in-process capability can establish zero sends."""
    from .durable_checkpoint import DurableCheckpointStore
    require(type(turn) is runtime.Turn and reason in runtime.BEFORE and not turn.sent and
            turn.issued and not turn.closed, 'no proof of non-dispatch')
    root=sio.checked(workspace)
    with workspace_lock(root):
        store=DurableCheckpointStore(root/'checkpoints')
        s=vh.open_state(store)
        r=s.get('inflight')
        b=s['research110']['batches'][-1]
        require(runtime.policy(b) and r and r['task']==turn.task and s['config_sha256']==fingerprint(cfg)
                and turn.key==fingerprint(r['execution_permit']) and turn.digest==b['approval']['plan_sha256']
                and not turn.sent and not turn.closed and (reason!='expired_before_dispatch' or turn.late()),
                'lost, sent or mismatched reservation')
        turn.closed=True
        elapsed=max(0,(campaign.utc()-campaign.instant(r['started_at'])).total_seconds())
        charged=min(elapsed,r['max_seconds'],r['max_wall_seconds'])
        event=dict(event=runtime.RELEASE,reason=reason,task_id=r['task']['id'],
             listing_id=r['task']['listing_id'],session=r['task'].get('session'),
             permit=turn.key,attempt_id=r['attempt_id'],batch=b['batch_sha256'],
             observed_seconds=elapsed,charged_seconds=charged,charged_requests=0,
             prepared_at=turn.prepared,preparation_seconds=turn.prep_seconds,started_at=r['started_at'],
             closed_at=now(),capacity_returned=r['timing_reservation']['visible_limit'],
             dispatch_confirmed=False)
        event['capacity_returned']=dict(event['capacity_returned'],
             seconds=r['max_seconds']-charged,wall_seconds=r['max_wall_seconds']-charged)
        require(r['attempt_number']==1 and s['research18']['tasks'][r['task']['id']]['attempts']==1,
                'cannot return a repeated task')
        rr.add_observed(s,rr.observe_state(s),charged,charged,0)
        s['elapsed_seconds']+=charged
        s['wall_seconds']+=charged
        ra.finish(s,r,returned=True)
        s['research18']['tasks'].pop(r['task']['id'])
        s['events'].append(event)
        s['inflight']=None
        more=any(host_action(t) and _can(s,t) for t in pending(s))
        s['status']='host_required' if more else 'awaiting_user'
        s['stop_reason']='authorized_host_handoff_pending' if more else reason
        checkpoint=_save(store,root,s,'visible_reservation_released')
        if not more and not runtime.policy(b).get('transit'):
            emit(root/'market-state.json',seal(s))
            report(s,root,store=store,checkpoint=checkpoint)
        return dict(event,status=s['status'],checkpoint_sha256=sb.state_hash(s),network_calls=0)


def host_step(cfg, workspace, *, response=None, confirmed=False, fault_hook=None, source_log=None, expected_action=None, campaign_sha256=None, _turn=None):
    """Reserve one externally executed host action, or commit its attested receipt.

    This function never calls a host search/model. Unknown reservations must be
    explicitly closed, remain charged, and cannot become new credits.
    """
    from .durable_checkpoint import DurableCheckpointStore
    from .credibility import public_url, date_ok
    from urllib.parse import urlsplit
    require(confirmed is True, 'public access confirmation required for host work')
    root = Path(workspace)
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints'); s = vh.open_state(store)
        require(s['config_sha256'] == fingerprint(cfg), 'configuration drift')
        require(s['plan'].get('evidence_authority_version') == ea.VERSION, 'prior execution contract is archive-only')
        if response is None:
            require(s['plan']==plan(cfg),'changed authority or stale refresh prior')
            require(s['status'] == 'host_required' and not s['inflight'], 'no authorized host handoff at this checkpoint')
            t = next((t for t in pending(s) if host_action(t) and _can(s,t)),None)
            require(t is not None, 'selected host budget exhausted or no verified cohort')
            batch=s['research110']['batches'][-1]
            from . import handoff
            if handoff.policy(batch):
                handoff.ready(s,batch,t,expected_action)
            if campaign.config(batch):
                require(campaign_sha256==batch['approval']['plan_sha256'], 'exact active campaign hash required')
            if runtime.policy(batch):
                require(type(_turn) is runtime.Turn and _turn.task==t and _turn.digest==campaign_sha256 and
                        _turn.issued is None and not _turn.closed and expected_action and
                        _turn.probe==runtime.policy(batch)['host']['probe_sha256'],
                        'continuous supervisor and ready session required')
            if expected_action is not None:
                require(expected_action==(sb.state_hash(s),t['id']) and t.get('page_action'),'browser handoff changed')
            rem = sb.remaining(s)
            volume=rem['resources']
            max_rows=min(20000 if t.get('page_action') else 100,rem['records'],volume['cards'] if t['stage']=='host_discovery' else min(volume['raw_rows'],volume['active']))
            rr.ensure_observed(s)
            _authority(s)
            authority = ra.reserve(s, t)
            s['inflight'] = {'task': t, 'budget_authority': authority, 'execution_kind': 'host_reserved', 'started_at': now(),
                'max_seconds': rem['seconds'], 'max_model_seconds': rem['model_seconds'],
                'max_wall_seconds': rem['wall_seconds'],
                'max_records': max_rows, **rp.begin_attempt(s, t, s['elapsed_seconds']),
                'timing_reservation': {'observed_before': rr.observe_state(s), 'charged_before': rr.charge_snapshot(s), 'remaining_at_reservation': deepcopy(rem)}}
            if t.get('page_action'):
                from . import review_limits as limits
                caps=limits.limits(s['research110']['batches'][-1])
                require(caps,'visible action needs a new bounded tranche')
                require(campaign.ready(s,t,rem,s['inflight']['started_at']), 'insufficient real time or capacity')
                bound=campaign.allocate(batch,rem,s['inflight']['started_at'])
                s['inflight']['timing_reservation']['visible_limit']=bound
                s['inflight'].update(url=t['target_url'],max_seconds=bound['seconds'],
                    max_wall_seconds=bound['wall_seconds'],max_records=bound['records'],max_model_seconds=0)
                max_rows=bound['records']
            if runtime.policy(batch):
                s['inflight']['timing_reservation']['ready_head']=expected_action[0]
            execution.bind(s, s['inflight'])
            checkpoint = _save(store, root, s, 'host_reserved')
            if fault_hook: fault_hook('host_reserved', s)
            grant={'schema_version': SCHEMA, 'checkpoint_sha256': sb.state_hash(s), 'task': t,
                'permit':deepcopy(s['inflight']['execution_permit']),
                'permit_sha256':fingerprint(s['inflight']['execution_permit']),
                'max_tool_calls': 0 if t['stage'] == 'analysis' else 1,
                'max_seconds': s['inflight']['max_seconds'], 'max_model_seconds': s['inflight']['max_model_seconds'],
                'max_wall_seconds': s['inflight']['max_wall_seconds'],
                'max_records': max_rows, 'max_response_bytes':meter.ceiling(s['inflight']), 'resource_limits': meter.reservation(s['inflight']), 'blocked_origins': s['blocked_providers'],
                'latest_checkpoint': checkpoint,
                **campaign.handoff(s,s['inflight']),
                'rule': ('One visible public operation only. Same URL, product, tab and prior cursor. Stop at any restriction. No private endpoint, login, redirection, guessed path or retry.'
                         if t.get('page_action') else 'One exact authorized action only. No direct-store proxy, login, bypass or extra contact. Attested execution is not independent proof.')}
            if runtime.policy(batch):
                _turn.issue(grant,root)
            if handoff.policy(batch):
                cmd=handoff.command(s)
                require(campaign.utc()<campaign.instant(cmd['deadline']),'HOLD expired before handoff')
                return dict(reservation_only=True,command=cmd)
            return grant
        from . import handoff
        attestation=None
        batch=s['research110']['batches'][-1]
        if handoff.policy(batch):
            if response.get('handoff'):
                for row in reversed(s['receipts']):
                    if (row.get('handoff') or {}).get('proof')==fingerprint(response):
                        from .portable import lookup
                        return dict(idempotent=True,receipt=lookup(s,row['attempt_id']))
            require(s['inflight'],'no reservation')
            response,attestation=handoff.admit(s,response,root)
        reservation = s['inflight']
        require(reservation and reservation.get('execution_kind') == 'host_reserved', 'no host reservation')
        require(reservation.get('execution_permit') == execution.asdict(execution.permit(s, reservation)), 'stale host reservation')
        t = reservation['task']
        require(response.get('task_id') == t['id'] and response.get('checkpoint_sha256') == sb.state_hash(s), 'host receipt checkpoint/task mismatch')
        status = response.get('status')
        require(status in ('ok', 'empty', 'blocked', 'unavailable', 'interrupted_unknown'), 'invalid host outcome')
        restricted=t.get('page_action') and (response.get('http_status') in rp.ACCESS_HTTP or
            response.get('document_status') in rp.ACCESS_HTTP or response.get('access_restricted') is True)
        if restricted:status='blocked'
        batch=s['research110']['batches'][-1]
        managed=runtime.policy(batch)
        if managed:
            require(status in ('interrupted_unknown','blocked') or type(_turn) is runtime.Turn and
                    _turn.sent and _turn.key==fingerprint(reservation['execution_permit']) and
                    _turn.digest==batch['approval']['plan_sha256'],'runner lost: reconcile as unknown only')
        campaign.check_response(batch,reservation,dict(response,status=status))
        if campaign.config(batch) and status=='ok':
            require(campaign.instant(response['captured_at'])<=campaign.utc(),'future capture')
        calls = response.get('tool_calls'); duration = response.get('seconds'); model_time = response.get('model_seconds', 0)
        require(type(calls) is int and 0 <= calls <= (0 if t['stage'] == 'analysis' else 1), 'host calls exceed reservation')
        require(status != 'ok' or t['stage'] == 'analysis' or calls == 1, 'successful search requires actual tool-call receipt')
        for value, cap in ((duration, reservation['max_seconds']), (model_time, reservation['max_model_seconds'])):
            require(type(value) in (int, float) and 0 <= value <= cap, 'host duration exceeds exact reservation; reconcile an overrun explicitly')
        require(duration + model_time <= reservation['max_wall_seconds'], 'host duration/model sum exceeds active wall reservation')
        rows = deepcopy(response.get('rows', []))
        require(isinstance(rows, list) and len(rows) <= reservation['max_records'] and (status == 'ok' or not rows), 'invalid host rows')
        require(status != 'ok' or isinstance(response.get('source_receipt'), str) and response['source_receipt'].strip(), 'actual host source/model receipt required')
        probe={**reservation,'status':status}
        wire=((getattr(_turn,'transport',None) or {}).get('system_https') or {}).get('body_bytes')
        room=meter.receive(probe,response,wire)
        if attestation:
            weight=max(len(handoff.canonical_json(response).encode()),len(handoff.canonical_json(dict(handoff=attestation['evidence'],snapshot=response,slot=attestation['claim']['slot'])).encode()))
            weight=max(weight,attestation.get('meter',{}).get('wire_bytes',0))
            kept=len(handoff.canonical_json([response,attestation]).encode())
            require(max(weight,kept)<=meter.ceiling(probe),'HOLD: envelope accounting ceiling')
            for k in ('resource_used','resource_offered'):
                probe[k].update(receive_bytes=weight,retain_bytes=kept)
        if status=='ok' and room:
            room=(meter.fit(probe,'cards',len(response.get('cards',[]))) if t['stage']=='host_discovery'
                  else meter.capacity(probe,1 if t['stage']=='host_profile' else len(rows)))
        if not room:
            rows=[]
        if status=='ok' and t['stage']!='analysis':
            require(response.get('permit_sha256')==fingerprint(reservation['execution_permit']), 'stale host permit')
            require(not any(r.get('source_receipt')==response['source_receipt'] for r in s['receipts']),
                    'reused source receipt')
        if t.get('page_action'):
            require(not rows and not source_log and model_time==0,'visible store accepts a DOM receipt only')
        is_review = t['stage']=='host_review' and status=='ok' and room
        if is_review:
            probe.update(finished_at=now(),host_checkpoint=sb.state_hash(s),source_log=deepcopy(source_log))
            rows=review_admission.admit(s,probe,response)
        for row in rows:
            require(not validate_row(row) and row['market'] == s['plan']['scope']['market'] and row['dataset'] == s['plan']['scope']['dataset'] and public_url(row['url']) and date_ok(row['observed_at']), 'invalid host evidence')
            host = urlsplit(row['url']).hostname or ''
            require(not any(host == d or host.endswith('.'+d) for d in ('cafebazaar.ir', 'myket.ir')) and row['source'] not in ('bazaar', 'myket', 'bazaar-reviews'), 'host may not substitute a direct-store route')
            require(row.get('representation') in ('publisher_declaration', 'derived_summary', 'indexed_snippet', 'raw_public_excerpt'), 'host evidence representation required')
            require(row['kind'] != 'review' or row['representation'] != 'indexed_snippet', 'indexed snippets are not reviews')
            require(t['stage'] != 'analysis', 'analysis output is a proposal, never a new raw evidence row')
        record = {**reservation, 'status': status, 'execution_kind': 'host_attested',
                  'tool_calls_reported': calls, 'seconds': duration, 'model_seconds': model_time,
                  'received_records': len(rows), 'finished_at': now(), 'source_receipt': response.get('source_receipt'),
                  'response_sha256': fingerprint(response)}
        if attestation:
            record['handoff']=attestation
        record.update(resource_used=probe['resource_used'],resource_offered=probe['resource_offered'])
        if managed:
            if _turn is not None:
                require(response.get('ui_evidence')==_turn.evidence,'failure evidence lost')
                record['runtime']=_turn.outcome(record)
            else:
                record['runtime']=dict(outcome='source_restricted' if status=='blocked' else 'interrupted_unknown',
                    dispatch_at=None,plan=batch['approval']['plan_sha256'],permit=fingerprint(reservation['execution_permit']),
                    probe=None,preparation_seconds=None,before_settle_seconds=None,ui=None)
        if status=='interrupted_unknown' and t.get('page_action'):
            observed=response.get('observed_error')
            record['reason']='outcome_unknown_not_replayed'
            from .review_transit import ERRORS
            record['observed_error']=observed if observed in (*ERRORS,'timeout') else 'unclassified'
        if status=='blocked' and t.get('page_action'):
            record['reason']='access_restricted'
            if restricted:
                record['reported_http_status']=response.get('http_status',response.get('document_status'))
        if not room and status not in ('interrupted_unknown','blocked'):
            record.update(status=probe['status'],reason=probe['reason'],withheld_page=probe['withheld_page'])
        if is_review:
            record.update(review_admission=probe['review_admission'],status=probe['status'],
                          finished_at=probe['finished_at'],host_checkpoint=probe['host_checkpoint'],
                          source_log=probe['source_log'])
            if record['status']=='ok':
                record['host_capture']=review_admission.contract.pack(response).decode()
            elif 'rejected_source' in probe:
                record['rejected_source']=probe['rejected_source']
            if probe.get('reason'):
                record['reason']=probe['reason']
        if t.get('page_action'):
            from .public_walk import ingest
            if room:ingest(s,record,response,sb.state_hash(s),_index=vh.cursor(store,t))
        elif room:
            host_catalog.accept(s,t,response,record,rows)
        if t['stage'] in ('host_identity','host_critical','host_counter') and room and status=='ok':
            record.update(host_payload=deepcopy(response),host_checkpoint=sb.state_hash(s))
        if t['stage'] in ('host_discovery','host_profile','host_review'):
            require(all(not validate_row(row) for row in rows),'invalid derived host payload')
            if room and record['status']=='ok':
                record['host_payload']=deepcopy(response)
            else:
                record['host_digest_only']=True
        raw_start = len(s['raw_rows'])
        for row in rows:
            _raw(s, row, t['id']); s['host_observations'].append({'task_id': t['id'], 'evidence_id': row['evidence_id'],
                'sha256': fingerprint(row), 'url': row['url'], 'target_job_id': t.get('target_job_id'),
                'target_package': t.get('package'), 'target_listing_id': t.get('listing_id')})
        from .review_candidates import packet
        extra=packet(record)
        if extra:
            require(room and record['status']=='unavailable' and not rows and
                    t.get('page_action')=='more' and meter.fit(record,'raw_rows',extra['items']),
                    'response evidence exceeds grant')
            record['response_slots']=extra['items']
        meter.finish(record,len(rows))
        ea.attach(record, s['raw_rows'][raw_start:], s['registry'], s['plan']['scope'],plan=s['plan'])
        prior_observed = rr.observe_state(s); charge_before = rr.charge_snapshot(s)
        rr.ensure_observed(s)
        if status == 'interrupted_unknown':
            # Claimed elapsed duration of an interrupted attempt is not a confirmed outcome.
            record['reported_interrupted_seconds'] = duration
            record['reported_interrupted_model_seconds'] = model_time
            duration = min(reservation['max_seconds'], reservation['max_wall_seconds'])
            model_time = min(reservation['max_model_seconds'], max(0, reservation['max_wall_seconds']-duration))
            record.update(seconds=None, model_seconds=None, uncertainty_charged_at_reserved_max=True,
                          charged_seconds=duration, charged_model_seconds=model_time)
            rr.mark_unknown(s); rp.abandon_inflight(s,t)
        else:
            rr.add_observed(s,prior_observed,duration,duration+model_time,model_time)
        from .review_queue import failure_context
        failure_context(record)
        ra.finish(s, record)
        s['receipts'].append(record); s['inflight'] = None
        s['elapsed_seconds'] += duration; s['wall_seconds'] += duration + model_time; s['model_seconds'] += model_time
        record['timing_outcome'] = {'attempt_duration_seconds': None if status=='interrupted_unknown' else duration,
            'duration_status': 'unknown' if status=='interrupted_unknown' else 'host_attested',
            'dispatch_confirmed': None if status=='interrupted_unknown' else bool(calls),
            'observed_at_commit': rr.observe_state(s),'charged_before':charge_before,'charged_after':rr.charge_snapshot(s)}
        if t['stage']=='host_discovery' and not s['research110']['initial_cohort_frozen'] and not any(
                q['stage']=='host_discovery' and _can(s,q) for q in pending(s)):
            _freeze(s)
        if status=='unavailable' and t.get('page_action'):
            record['reason']=record.get('runtime',{}).get('outcome','target_unavailable_no_replay')
        elif status in ('blocked', 'unavailable'):
            target = s['blocked_providers'] if status == 'blocked' else s['unavailable_providers']
            origin=t['provider'] if t.get('page_action') else 'host'
            if origin not in target: target.append(origin)
        route=None
        if managed and managed.get('transit'):
            from .review_transit import state as route_state
            route=route_state(s,batch)
            record['route_gate']=route
        if status=='blocked' and t.get('page_action'):
            s['status']='awaiting_user'; s['stop_reason']='source_access_restricted'
        elif status=='interrupted_unknown':
            s['status']='awaiting_user'; s['stop_reason']='interrupted_unknown'
            s['events'].append({'event':'host_interruption_charged','task_id':t['id'],'timing_outcome':deepcopy(record['timing_outcome'])})
            if route:
                s['stop_reason']=route['reason'] or 'independent_check_unavailable'
                if route['pending'] and any(host_action(x) and _can(s,x) for x in pending(dict(s,status='host_required'))):
                    s['status']='host_required'
                    s['stop_reason']='only_approved_route_check_pending'
                    record['review_outcome']['stage']='independent_check_only'
        elif route and route['halted']:
            s['status']='awaiting_user';s['stop_reason']=route['reason']
        else:
            s['status'] = 'host_required' if any(host_action(t) and _can(s,t) for t in pending(s)) else 'awaiting_user'
            s['stop_reason'] = 'authorized_host_handoff_pending' if s['status'] == 'host_required' else 'host_tranche_finished'
        checkpoint = _save(store, root, s, 'host_committed')
        if fault_hook: fault_hook('host_committed', s)
        if route:
            return dict(store.progress,route_gate=route,attempt_id=record['attempt_id'],
                        transport=record['runtime'].get('transport'))
        if s['status']=='host_required':
            return store.progress
        emit(root/'market-state.json',seal(s))
        return report(s, root, store=store, checkpoint=checkpoint)


class FixtureClock:
    """Explicit simulated engine clock. Never represented as measured live time."""
    def __init__(self): self.value = 0.0
    def __call__(self): return self.value
    def sleep(self, seconds): self.value += max(0, seconds)


class FixtureTransport:
    """Exact local URL response map; missing fixture is a hard offline failure."""
    def __init__(self, path, clock):
        self.path = Path(path).resolve(); self.clock = clock; self.calls = []
        self.document = strict_json(self.path.read_text(encoding='utf-8-sig'))
        require(self.document.get('schema_version') == 1 and self.document.get('dataset') == 'synthetic', 'synthetic fixture schema required')
        require(isinstance(self.document.get('responses'), dict), 'fixture response map required')
        self.attempts = Counter()

    def __call__(self, url, ctype, **kwargs):
        from types import SimpleNamespace
        spec = self.document['responses'].get(url)
        require(spec is not None, 'unregistered fixture URL; network fallback forbidden: ' + url)
        index = self.attempts[url]; self.attempts[url] += 1
        if isinstance(spec, list):
            require(index < len(spec), 'fixture attempts exhausted')
            spec = spec[index]
        body = spec.get('body')
        if 'body_file' in spec:
            file = (self.path.parent/spec['body_file']).resolve()
            require(file.is_relative_to(self.path.parent), 'fixture path escapes fixture directory')
            body = file.read_text(encoding='utf-8')
        seconds = spec.get('seconds', 1)
        require(type(seconds) in (int, float) and seconds >= 0, 'invalid simulated latency')
        timeout=kwargs.get('timeout',15)
        if seconds>timeout:
            self.clock.sleep(timeout)
            self.calls.append({'url':url,'content_type':ctype,'seconds':timeout})
            return Result('unavailable',reason='transport_timeout')
        self.clock.sleep(seconds); self.calls.append({'url': url, 'content_type': ctype, 'seconds': seconds})
        return SimpleNamespace(status=spec.get('status', 'ok'), body=body,
            http_status=spec.get('http_status', 200), retryable=spec.get('retryable', False),
            reason=spec.get('reason'), retry_after=spec.get('retry_after'), observed_url=spec.get('observed_url', url))
