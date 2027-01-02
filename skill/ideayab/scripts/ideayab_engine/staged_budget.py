"""Evidence-sized forecasts and exact per-tranche resource authority (1.10).

Pure offline functions: a proposed plan never grants permission. Estimates are
separate from limits, and conditional downstream work is never pre-purchased.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import math
import statistics

from .models import fingerprint
from . import resource_meter as meter

VERSION = 'staged-budget-1.10-v1'
PROVIDERS = ('bazaar', 'myket', 'host')
STAGES = ('discovery', 'profile', 'exploration', 'review', 'critical', 'counter',
          'identity', 'host_discovery', 'host_profile', 'host_review',
          'host_critical', 'host_counter', 'host_identity', 'analysis')
GROUPS = {'discovery': ('discovery', 'host_discovery'),
          'pdp': ('profile', 'exploration', 'host_profile'),
          'reviews': ('review', 'host_review'),
          'matrix': ('critical', 'counter', 'identity', 'host_critical',
                     'host_counter', 'host_identity'), 'analysis': ('analysis',)}
MAXIMUM = {'requests': 2400, 'seconds': 14400, 'records': 20000,
           'wall_seconds': 86400, 'model_seconds': 14400}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def state_hash(state):
    return fingerprint({k: v for k, v in state.items() if k != 'state_sha256'})


def counts(state, start=0, inflight=True):
    rows = list(state['receipts'][start:])
    if inflight and state.get('inflight'):
        rows.append(state['inflight'])
    completed=[r for r in state['receipts'][start:] if r.get('status')!='interrupted_unknown']
    return {'requests': len(rows), 'charged_entries':len(rows), 'completed_outcomes':len(completed),
            'stages': dict(Counter(r['task']['stage'] for r in rows)),
            'first_attempts_by_stage': dict(Counter(r['task']['stage'] for r in rows if r.get('attempt_number', 1)==1)),
            'retry_attempts_by_stage': dict(Counter(r['task']['stage'] for r in rows if r.get('attempt_number', 1)>1)),
            'per_provider': dict(Counter(r['task']['provider'] for r in rows)),
            'physical_native_attempts': sum(r.get('execution_kind') == 'native_http' for r in completed),
            'fixture_attempts': sum(r.get('execution_kind') == 'offline_fixture' for r in completed),
            'host_budget_entries': sum(r['task']['provider'] == 'host' for r in rows),
            'host_tool_calls_attested': sum(r.get('tool_calls_reported', 0) for r in completed),
            'unknown_outcomes': sum(r.get('status') == 'interrupted_unknown' for r in rows),
            'inflight_reservations': int(bool(state.get('inflight')) and inflight),
            'retry_attempts': sum(r.get('attempt_number', 1) > 1 for r in rows)}


def validate_budget(budget, *, shared=False):
    require(isinstance(budget, dict), 'budget object required')
    required = {'requests', 'seconds', 'records', 'stages', 'per_provider'}
    require(required <= budget.keys() <= required | {'wall_seconds', 'model_seconds', 'retry_reserve', 'resources'},
            'unknown or missing budget keys')
    b = deepcopy(budget)
    for k in ('requests', 'seconds', 'records'):
        require(type(b[k]) is int and 1 <= b[k] <= MAXIMUM[k], 'invalid batch ' + k)
    b.setdefault('wall_seconds', min(MAXIMUM['wall_seconds'], max(b['seconds'], b['seconds'] * 2)))
    b.setdefault('model_seconds', 0)
    b.setdefault('retry_reserve', 0)
    for k in ('wall_seconds', 'model_seconds'):
        require(type(b[k]) is int and 0 <= b[k] <= MAXIMUM[k], 'invalid ' + k)
    require(b['wall_seconds'] >= b['seconds'], 'wall ceiling must cover engine allowance')
    require(type(b['retry_reserve']) is int and 0 <= b['retry_reserve'] <= min(100, b['requests']), 'invalid retry reserve')
    require(isinstance(b['stages'], dict) and set(b['stages']) <= set(STAGES), 'unknown stage')
    require(isinstance(b['per_provider'], dict) and set(b['per_provider']) <= set(PROVIDERS), 'unknown provider')
    b['stages'] = {k: b['stages'].get(k, 0) for k in STAGES}
    b['per_provider'] = {k: b['per_provider'].get(k, 0) for k in PROVIDERS}
    require(all(type(n) is int and 0 <= n <= b['requests'] for n in list(b['stages'].values()) + list(b['per_provider'].values())), 'invalid allocation')
    if shared:
        require(not b['retry_reserve'] and not b['per_provider']['host'] and
                all(not v or k in ('discovery','profile','exploration') for k,v in b['stages'].items()),
                'only native first attempts may share a pool')
    require(shared or sum(b['stages'].values()) + b['retry_reserve'] <= b['requests'], 'stage allocations exceed batch requests')
    require(shared or sum(b['per_provider'].values()) <= b['requests'], 'provider allocations exceed batch requests')
    require(sum(b['stages'].values()) > 0 and sum(b['per_provider'].values()) > 0, 'empty batch; use draft instead')
    b['resources']=meter.limits(b)
    return b


def initial_budget(plan, cfg):
    mode = cfg.get('budget_mode', 'adaptive')
    require(mode in ('adaptive', 'locked_benchmark'), 'invalid budget mode')
    if 'budget' in cfg:
        b = validate_budget(cfg['budget'])
    elif mode == 'locked_benchmark':
        b = validate_budget({'requests': 150, 'seconds': 900, 'records': 600,
             'stages': {'discovery': 40, 'profile': 90, 'exploration': 15, 'review': 0},
             'per_provider': {'bazaar': 75, 'myket': 75}, 'retry_reserve': 5})
    else:
        # A first tranche buys bounded discovery only. It scales with explicit
        # scope/query families. PDP/review/matrix are still pending phases.
        n = max(2, min(64, sum(q['stage'] == 'discovery' for q in plan['queries']) * 2))
        provider = {'bazaar': (n + 1) // 2, 'myket': n // 2} if plan['native'] else {'host': n}
        stage = 'discovery' if plan['native'] else 'host_discovery'
        b = validate_budget({'requests': n, 'seconds': max(30, n * (8 if plan['native'] else 90)),
             'records': max(100, min(20000, n * 40)), 'stages': {stage: n}, 'per_provider': provider})
    if mode == 'locked_benchmark':
        require(tuple(b[k] for k in ('requests', 'seconds', 'records')) == (150, 900, 600),
                'locked benchmark requires exactly 150/900/600')
    return b


def latency(state):
    result = {}
    for provider in PROVIDERS:
        samples = [r['seconds'] for r in state['receipts'] if r['task']['provider'] == provider
                   and type(r.get('seconds')) in (int, float) and r['seconds'] >= 0
                   and r.get('status') not in ('interrupted_unknown',)]
        samples.sort()
        if samples:
            low = samples[max(0, math.floor((len(samples)-1) * .1))]
            base = statistics.median(samples)
            high = samples[math.ceil((len(samples)-1) * .9)]
            # Actual observed low/base/high are reported, even a zero fixture
            # latency; no false wall-clock prediction follows from a zero.
            result[provider] = {'low': low, 'base': base, 'high': max(high, base),
                'n': len(samples), 'basis': 'observed_attempt_durations', 'uncertainty': 'small_sample' if len(samples) < 20 else 'empirical_not_guaranteed'}
        else:
            low, base, high = (10, 60, 180) if provider == 'host' else (1, 5, 15)
            result[provider] = {'low': low, 'base': base, 'high': high, 'n': 0,
                'basis': 'declared_planning_prior_not_observation', 'uncertainty': 'unknown'}
    return result


def estimate(state, entries, pending):
    from .research_receipt import time_accounting
    lat = latency(state)
    active=[e for e in entries if not state.get('selection') or e['package'] in state['selection']['packages']]
    eligible = [e for e in active if e['assessment']['pool'] != 'excluded']
    usable = [e for e in eligible if e.get('profile') and e.get('pdp_validation', {}).get('usable')]
    direct = [e for e in usable if e['assessment']['pool'] == 'direct_candidate']
    pending_profiles = [e for e in eligible if not e.get('profile')]
    attempted = [e for e in active if e.get('pdp_validation')]
    rate = len(direct) / len(attempted) if attempted else .2
    stages = {}
    by_stage = defaultdict(list)
    for task in pending:
        by_stage[task['stage']].append(task)
    n_jobs = len(state['plan']['critical_jobs'])
    # These are conditional possibilities, never authorized reservations.
    eventual = {'low': 0, 'base': math.ceil(len(pending_profiles) * rate),
                'high': len(pending_profiles)}
    for name in STAGES:
        ts = by_stage[name]
        conditional = {'low': 0, 'base': 0, 'high': 0}
        if name == ('review' if state['plan']['native'] else 'host_review'):
            conditional = {k: n * min(2, state['plan']['review_pages']) for k, n in eventual.items()}
        elif name in ('host_critical', 'host_counter'):
            conditional = {k: n * n_jobs for k, n in eventual.items()}
        elif name == 'host_identity':
            conditional = dict(eventual)
        elif name == 'analysis' and not direct:
            conditional = {'low': 0, 'base': int(bool(eventual['base'])), 'high': int(bool(eventual['high']))}
        request = {k: len(ts) + conditional[k] for k in ('low', 'base', 'high')}
        engine = {k: round(sum(lat[t['provider']][k] + (2 if t['provider'] != 'host' else 0) for t in ts)
                          + conditional[k] * (lat['host'][k] if name.startswith('host_') or name == 'analysis' else max(lat[p][k] + 2 for p in PROVIDERS[:2])), 3) for k in request}
        stages[name] = {'queued_tasks': len(ts), 'conditional_tasks': conditional,
            'remaining_requests': request, 'engine_seconds': engine,
            'condition': 'Only after a usable job/audience-relevant profile; actual jobs and tranche repricing required' if any(conditional.values()) else 'Concrete deduplicated pending tasks',
            'per_provider_ready': dict(Counter(t['provider'] for t in ts))}
    total = {k: sum(x['remaining_requests'][k] for x in stages.values()) for k in ('low', 'base', 'high')}
    duration = {k: round(sum(x['engine_seconds'][k] for x in stages.values()), 3) for k in total}
    f = {'schema_version': VERSION, 'checkpoint_sha256': state_hash(state),
         'stages': stages, 'pdp_remaining_lower_bound': len(pending_profiles),
         'verified_relevant_listings': len(direct), 'usable_listings': len(usable),
         'conditional_acceptance_prior': {'value': rate, 'basis': 'observed_valid_relevant_per_attempted_listing_including_exclusions' if attempted else 'initial_planning_prior', 'n': len(attempted)},
         'pdp_queued_tasks': sum(t['stage'] in ('profile','exploration','host_profile') for t in pending),
         'pdp_lower_bound_assumption': 'Unresolved eligible count assuming lawful access and eventual review; not all are currently dispatchable and not a promised usable yield',
         'remaining_requests': total, 'remaining_engine_seconds': duration,
         'latency': lat, 'actual': counts(state), 'forecast_only': True,
         'time_accounting': time_accounting(state),
         'host_model_overhead_seconds': {'low': 0, 'base': 90 * int(bool(direct)), 'high': 300 * int(bool(direct)), 'basis': 'unmeasured conditional planning prior'},
         'wall_time': {'active_serial_estimate': duration, 'user_wait_seconds': None,
                       'model_time_measured': False, 'guaranteed_deadline': False},
         'unapproved_downstream_stages': list(GROUPS), 'network_calls': 0,
         'safety_batches_at_base': max(math.ceil(total['base']/MAXIMUM['requests']),
             math.ceil(duration['base']/MAXIMUM['seconds']),math.ceil(len(pending_profiles)/MAXIMUM['records'])),
         'batch_estimate_limits': {'assumptions':'lower bound from requests, serial engine time and one PDP record per candidate',
            'source_payload_bytes':None,'review_yield':None,'authority':False},
         'fixed_registry':len(entries),'active_registry':sum(not state.get('selection') or e['package'] in state['selection']['packages'] for e in entries),
         'assumptions': ['serial requests; no hidden parallelism', 'cache/deduped tasks are not repurchased',
                         'source restrictions persist across approvals', 'conditional forecast does not reserve host capacity']}
    if state['plan'].get('public_controls'):
        from .public_walk import duration as ui_latency,forecast as ui_forecast
        windows=[t for t in pending if t.get('page_action')]
        f['public_controls']=dict(known_next_actions=len(windows),
            repriced_actions=sum(ui_forecast(t)['actions'] for t in windows),
            repriced_seconds=sum(ui_forecast(t)['actions']*ui_latency(state['receipts'],t['provider'])['seconds'] for t in windows),
            total_until_terminal=None,inactive_user_wait=None,assigned_to_current_budget=False)
    return {**f, 'plan_sha256': fingerprint(f)}


def _allocate(n, weights):
    """Deterministic proportional integer split, preserving exact total."""
    keys = [k for k, v in weights.items() if v > 0]
    require(keys or n == 0, 'no permitted work in requested allocation')
    if not n:
        return {k: 0 for k in weights}
    total = sum(weights[k] for k in keys)
    out = {k: int(n * weights.get(k, 0) // total) for k in weights}
    rest = n - sum(out.values())
    ranked = sorted(keys, key=lambda k: (-(n*weights[k]/total-out[k]), str(k)))
    for k in ranked[:rest]:
        out[k] += 1
    return out


def proposal(state, entries, pending, selection=None):
    sel = deepcopy(selection or {})
    if isinstance(sel,dict) and set(sel)&{'review_set','queue_sha256','inventory_sha256','action_limits','route_health','review_campaign'}:
        from . import review_queue as rq,public_walk as walk
        require(set(sel)<={'review_set','queue_sha256','inventory_sha256','action_limits','route_health','review_campaign','stages','providers',
                           'requests','seconds','records','resources','wall_seconds'}
                and sel.get('stages')==['reviews'],'review authority requires a separate reviews tranche')
        if 'review_set' in sel:
            require(rq._hex(sel.get('queue_sha256')),'pin the inventory')
            require(rq._hex(sel['inventory_sha256']) and
                    fingerprint([rq.validate(state,sel['review_set']),sel['inventory_sha256']])==sel['queue_sha256'],
                    'different role inventory')
        else:
            require('queue_sha256' not in sel and state['plan'].get('public_technical_target'),
                    'review evidence required')
        providers=sel.get('providers',list(PROVIDERS[:2]))
        require(isinstance(providers,list) and providers and len(set(providers))==len(providers)
                and set(providers)<=set(PROVIDERS[:2]),'invalid review providers')
        require(not state.get('inflight') and state['status'] not in ('stopped','host_required','running'),
                'paused case required')
        candidates=[t for t in walk.scheduled(state,sel.get('review_set'),legacy='review_campaign' not in sel,rules=sel.get('review_campaign')) if t['provider'] in providers
                    and (not state['plan'].get('public_technical_target') or t in pending)]
        require(candidates,'no permitted visible tasks for this store and scope')
        return walk.proposal(state,candidates,sel)
    if isinstance(sel,dict) and 'follow_up' in sel:
        from .follow_up import proposal as follow_up_proposal
        return follow_up_proposal(state,entries,sel)
    require(isinstance(sel, dict) and set(sel) <= {'stages', 'providers', 'requests', 'seconds', 'records',
            'wall_seconds', 'model_seconds', 'retry_reserve', 'resources', 'allocation'}, 'invalid stage selection')
    default=['pdp'] if any(t['stage'] in GROUPS['pdp'] for t in pending) else ['reviews', 'matrix']
    if state['plan'].get('public_controls') and default!=['pdp']:
        if any(t.get('page_action') for t in pending):default=['reviews']
        elif any(t['stage']=='discovery' for t in pending):default=['discovery']
    stages=sel.get('stages',default)
    require(isinstance(stages, list) and stages and all(x in set(STAGES) | set(GROUPS) for x in stages), 'unknown stage selection')
    chosen = set()
    for name in stages:
        chosen.update(GROUPS.get(name, (name,)))
    providers = sel.get('providers', list(PROVIDERS))
    require(isinstance(providers, list) and providers and len(set(providers)) == len(providers) and set(providers) <= set(PROVIDERS), 'invalid selected providers')
    require(not state.get('inflight') and state['status'] not in ('stopped','host_required'), 'settle paused or pending work first')
    candidates = [t for t in pending if t['stage'] in chosen and t['provider'] in providers
                  and t['provider'] not in state['blocked_providers'] + state['unavailable_providers']]
    require(candidates, 'no permitted ready tasks in selected stages; downstream may still be conditional')
    page_work=bool(state['plan'].get('page_contract') and all(t['stage'] in ('profile','exploration') for t in candidates))
    if any(t.get('page_action') for t in candidates):
        from .public_walk import proposal as public_proposal
        return public_proposal(state,candidates,sel)
    if page_work:
        from .research_policy import task_state
        retry_tasks=[t for t in candidates if task_state(state,t).get('state')=='cooldown']
        if retry_tasks and not sel.get('allocation') and not sel.get('retry_reserve'):
            # Retain the mandatory stage guard in the legacy quota model.
            # Only the listed exact second attempts may spend retry slots.
            from .page_analysis import seconds as visit
            cap=sel.get('requests',MAXIMUM['requests'])
            ready=[];guards={}
            for t in retry_tasks[:100]:
                proposed={**guards,t['stage']:1}
                if len(ready)+1+len(proposed)>cap:break
                ready.append(t)
                guards=proposed
            require(ready,'resume needs room for a retry and its non-spendable stage guard')
            n=len(ready);lat=latency(state)
            wait=max(0,max(task_state(state,t).get('eligible_at',0)-state['elapsed_seconds'] for t in ready))
            sec=sel.get('seconds',max(15,math.ceil(wait+sum(visit(lat,t['provider']) for t in ready))))
            delta=validate_budget(dict(requests=n+len(guards),stages=guards,retry_reserve=n,
                seconds=sec,wall_seconds=sel.get('wall_seconds',sec*2),records=sel.get('records',min(MAXIMUM['records'],max(100,n*(1+state['plan']['records_per_product'])))),
                resources=sel.get('resources',{}),per_provider=dict(Counter(t['provider'] for t in ready))))
            obj=dict(schema_version=VERSION,kind='exact_stage_tranche',selection=sel,checkpoint_sha256=state_hash(state),
                     eligible_task_count=len(candidates),tasks_preview=ready[:30],task_set_sha256=fingerprint(candidates),
                     delta=delta,pdp_scope=dict(tranche_targets=[t['listing_id'] for t in ready],retry_only=[t['id'] for t in ready],
                         maximum_dispatches=n,non_spendable_stage_guards=len(guards),no_implied_approval=True),
                     expected_kpi=dict(pdp_attempt_upper_bound=n,usable_pdp_guaranteed=False),requires_explicit_approval=True,network_calls=0)
            return dict(obj,plan_sha256=fingerprint(obj))
    count=len(candidates)
    unit=1
    if page_work:
        from .page_analysis import seconds as visit
        unit=1+state['plan']['records_per_product']
        rate=latency(state)
        predicted=0
        count=0
        for t in candidates:
            predicted+=visit(rate,t['provider'])
            if predicted>MAXIMUM['seconds'] or (count+1)*unit>MAXIMUM['records']:break
            count+=1
    desired = sel.get('requests', min(MAXIMUM['requests'], count))
    require(type(desired) is int and 1 <= desired <= MAXIMUM['requests'], 'invalid selected request ceiling')
    retry = sel.get('retry_reserve', 0)
    require(type(retry) is int and 0 <= retry <= min(100, desired - 1), 'invalid retry reservation')
    lat = latency(state)
    seconds = sel.get('seconds', min(MAXIMUM['seconds'], max(15, math.ceil(sum(lat[t['provider']]['base'] + (2 if t['provider'] != 'host' else 0) for t in candidates[:desired])))))
    if page_work and 'seconds' not in sel:
        seconds=min(MAXIMUM['seconds'],max(15,math.ceil(sum(visit(lat,t['provider']) for t in candidates[:desired])+17*retry)))
    allocation = sel.get('allocation')
    if allocation is not None:
        require(isinstance(allocation, dict) and set(allocation) == {'stages', 'per_provider'}, 'exact stage/provider allocation required')
        require(set(allocation['stages']) <= chosen and set(allocation['per_provider']) <= set(providers), 'allocation outside chosen stages/providers')
        stage_alloc, provider_alloc = allocation['stages'], allocation['per_provider']
    else:
        if page_work and desired-retry<=len(candidates):
            candidates_for_limits=candidates[:desired-retry]
        else:
            candidates_for_limits=candidates
        stage_alloc = _allocate(desired-retry, Counter(t['stage'] for t in candidates_for_limits))
        provider_alloc = _allocate(desired, Counter(t['provider'] for t in candidates_for_limits))
    model = sel.get('model_seconds', min(900, 60*stage_alloc.get('analysis',0)))
    if stage_alloc.get('analysis'):
        require(type(model) is int and model > 0, 'analysis requires explicit positive model allowance')
    wall = sel.get('wall_seconds', min(MAXIMUM['wall_seconds'], seconds*2 + model))
    require(wall >= seconds + model and seconds >= state['research18']['policy']['min_timeout'], 'infeasible engine/model/wall allocation')
    delta = validate_budget({'requests': desired, 'seconds': seconds,
        'records': sel.get('records', min(MAXIMUM['records'], max(100, desired * (20 if 'review' in chosen else unit)))),
        'wall_seconds': wall, 'model_seconds': model, 'retry_reserve': retry,
        'stages': stage_alloc, 'per_provider': provider_alloc,'resources':sel.get('resources',{})})
    obj = {'schema_version': VERSION, 'kind': 'exact_stage_tranche',
        'checkpoint_sha256': state_hash(state), 'selection': sel, 'delta': delta,
        'eligible_task_count': len(candidates), 'task_set_sha256': fingerprint(candidates),
        'tasks_preview': candidates[:30], 'forecast_sha256': estimate(state, entries, pending)['plan_sha256'],
        'expected_kpi': {'pdp_attempt_upper_bound': min(sum(delta['stages'][k] for k in ('profile', 'exploration')), sum(t['stage'] in ('profile', 'exploration') for t in candidates)),
                         'usable_pdp_guaranteed': False, 'target': 'reduce immutable initial eligible gap before side branches'},
        'unused_capacity_rule': 'unused batch credits expire at the tranche boundary; a later exact plan must authorize any new work',
        'requires_explicit_approval': True, 'network_calls': 0}
    if page_work:
        # Price the exact prefix the stage/provider counters can actually serve.
        left=Counter(delta['stages']);source=Counter(delta['per_provider'])
        selected=[]
        # A cooldown is an exact second attempt, never a base visit.
        slots=retry
        for t in candidates:
            if task_state(state,t).get('state')!='cooldown':continue
            stage=t['stage'];store=t['provider']
            if slots and left[stage]>0 and source[store]>0:
                selected.append(t['listing_id'])
                slots-=1;source[store]-=1
        for t in candidates:
            if task_state(state,t).get('state')=='cooldown':continue
            stage=t['stage'];store=t['provider']
            if left[stage]>0 and source[store]>0:
                selected.append(t['listing_id'])
                left[stage]-=1;source[store]-=1
        require(selected,'no authorized PDP target fits these counters')
        obj['expected_kpi']['pdp_attempt_upper_bound']=len(selected)
        obj['pdp_scope']=dict(eligible_now=len(candidates),tranche_targets=selected,
                no_implied_approval=True,review_source='same_public_page',record_slots_per_page=unit,
                pending_after_if_all_succeed=len(candidates)-len(selected))
    return {**obj, 'plan_sha256': fingerprint(obj)}


def verify_proposal(state, entries, pending, proposed):
    require(isinstance(proposed, dict) and proposed.get('kind') == 'exact_stage_tranche', 'stage plan required')
    expected = proposal(state, entries, pending, proposed.get('selection'))
    require(proposed == expected, 'stale or tampered stage plan/checkpoint/delta')
    return {'status': 'verified', 'plan_sha256': proposed['plan_sha256'],
            'checkpoint_sha256': state_hash(state), 'network_calls': 0}


def add_batch(state, delta, approval):
    from . import shared_budget as pool
    first=not state['research110']['batches']
    delta = validate_budget(delta,shared=bool(pool.policy(state['plan']) and (first or pool.closed(dict(approval=approval)))))
    batch = {'index': len(state['research110']['batches']), 'limits': deepcopy(delta),
             'approval': deepcopy(approval), 'start_receipt': len(state['receipts']),
             'start_seconds': state['elapsed_seconds'], 'start_records': len(state['raw_rows']),
             'start_wall_seconds': state.get('wall_seconds', 0),
             'start_model_seconds': state.get('model_seconds', 0), 'retry_remaining': delta['retry_reserve'],
             'started_at': state['updated_at'], 'transfers': [],
             'retry_authority_version': 'retry-authority-1.10.2-v1', 'retry_slots': []}
    from . import review_campaign as campaign
    if campaign.config(batch):
        batch['started_at']=campaign.utc().isoformat()
        if state['plan']['scope']['dataset']=='real':
            from .review_runtime import policy
            from .handoff import policy as handoff
            host=handoff(batch)
            if host:
                from .delivery import check_child
                check_child(state['plan'],state['research110']['batches'],approval,state['receipts'])
                require(approval.get('route_proof') and campaign.instant(host['checked'])<=campaign.utc(),
                        'host evidence required before real dispatch')
            else:
                require(policy(batch) and campaign.instant(policy(batch)['host']['checked_at'])<=campaign.utc(),
                        'a new real campaign requires an offline host probe and a continuous runner')
        require(campaign.seconds_left(batch,batch['started_at'])>=state['research18']['policy']['min_timeout'],
                'campaign expired or too short to activate')
    batch['batch_sha256'] = fingerprint(batch)
    state['research110']['batches'].append(batch)
    if len(state['research110']['batches']) == 1:
        state['budget'] = deepcopy(delta)
    else:
        for key in ('requests', 'seconds', 'records', 'wall_seconds', 'model_seconds', 'retry_reserve'):
            state['budget'][key] += delta[key]
        for key in ('stages', 'per_provider','resources'):
            for name in state['budget'][key]:
                state['budget'][key][name] += delta[key][name]
    pool.reconcile(state,state['budget'])
    state['research18']['retry_reserve_remaining'] = delta['retry_reserve']


def remaining(state):
    batches = state['research110']['batches']
    if not batches:
        return {'requests': 0, 'seconds': 0, 'records': 0, 'wall_seconds': 0, 'model_seconds': 0,
                'stages': dict.fromkeys(STAGES, 0), 'per_provider': dict.fromkeys(PROVIDERS, 0)}
    b = batches[-1]; used = counts(state, b['start_receipt']); limits = b['limits']
    out = {'requests': max(0, limits['requests'] - used['requests'])}
    for key in ('stages', 'per_provider'):
        counter = used['first_attempts_by_stage'] if key == 'stages' else used[key]
        out[key] = {n: max(0, cap-counter.get(n, 0)) for n, cap in limits[key].items()}
    for key, current, start in [('seconds', state['elapsed_seconds'], b['start_seconds']),
                               ('records', len(state['raw_rows']), b['start_records']),
                               ('wall_seconds', state.get('wall_seconds', 0), b['start_wall_seconds']),
                               ('model_seconds', state.get('model_seconds', 0), b['start_model_seconds'])]:
        out[key] = max(0, limits[key] - (current - start))
    out['records']=max(0,out['records']-sum(r.get('public_slots',0)+r.get('response_slots',0)
                                       for r in state['receipts'][b['start_receipt']:]))
    quarantine=sum(r['timing_reservation']['visible_limit']['records']
                   for r in state['receipts'][b['start_receipt']:] if r['status']=='interrupted_unknown'
                   and 'visible_limit' in r.get('timing_reservation',{}))
    out['records']=max(0,out['records']-quarantine)
    out['resources']=meter.remaining(state)
    return out


def unused(state, pending):
    rem = remaining(state)
    reasons = []
    if rem['requests']:
        if not pending: reasons.append('no_known_pending_tasks_not_proof_of_market_completion')
        if not rem['seconds']: reasons.append('engine_time_exhausted')
        if state.get('stop_reason')=='interrupted_unknown' and rem['seconds']:
            reasons.append('paused_unknown_requires_fresh_route_check_and_approval')
        if not rem['wall_seconds']: reasons.append('active_wall_time_exhausted')
        if not rem['records']: reasons.append('record_limit_or_indivisible_page_spill')
        if state['blocked_providers']: reasons.append('source_access_restricted')
        if any(rem['stages'].get(t['stage'], 0) == 0 for t in pending): reasons.append('pending_stage_not_authorized_in_this_tranche')
        if any(rem['per_provider'].get(t['provider'], 0) == 0 for t in pending): reasons.append('pending_provider_not_authorized_in_this_tranche')
        if not reasons: reasons.append('source_cooldown_or_minimum_dispatch_time_or_user_pause')
    return {'remaining': rem, 'reasons': reasons, 'automatically_transferred': False}
