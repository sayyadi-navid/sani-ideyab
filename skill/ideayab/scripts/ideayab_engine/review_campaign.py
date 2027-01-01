"""A review campaign is one sealed batch. Planning and inspection are offline.

No scheduler, timer, tab handle or snapshot is authority to contact a store.
Only the one-writer journal may issue a single, bounded, one-use permit.
"""
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from math import ceil
from .execution import require
from .models import fingerprint
from . import staged_budget as sb

VERSION = 'review-campaign/1'
ACTIONS = ('open', 'more', 'expand')


def utc():
    return datetime.now(timezone.utc)


def instant(value):
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None, 'UTC offset required')
    return t.astimezone(timezone.utc)


def config(batch):
    return batch['approval'].get('plan', {}).get('selection', {}).get('review_campaign')


def defaults(provider):
    return dict(policy=VERSION, listings='all_eligible', session_limit=1,
                actions=list(ACTIONS) if provider == 'bazaar' else ['open'],
                expires_at=(utc() + timedelta(hours=24)).isoformat(),
                elapsed_seconds=3600)


def interleave(tasks, roles):
    """Preserve stable package order, mixing substitutes with direct products."""
    groups = defaultdict(deque)
    for t in tasks:
        groups[t['page_action'] == 'open', roles[t['listing_id']]['role']].append(t)
    out = []
    for new in (False, True):
        pair = [groups[new, role] for role in ('direct', 'substitute')]
        while any(pair):
            for group in pair:
                if group:
                    out.append(group.popleft())
    return out


def scope(sel, tasks):
    c = sel['review_campaign']
    require(sel.get('review_set') and isinstance(c, dict) and
            set(c)-{'runtime','handoff'} == {'policy','listings','actions','session_limit','elapsed_seconds','expires_at'}
            and c['policy'] == VERSION and len(sel.get('providers', [])) == 1,
            'campaign requires one reviewed store and exact policy')
    provider = sel['providers'][0]
    require(type(c['elapsed_seconds']) is int and 1 <= c['elapsed_seconds'] <= 86400 and
            type(c['session_limit']) is int and 1 <= c['session_limit'] <= len(tasks),
            'invalid real deadline or session capacity')
    instant(c['expires_at'])
    allowed = c['actions']
    require((provider == 'bazaar' and allowed in (list(ACTIONS), ['more','expand']))
            or (provider == 'myket' and allowed == ['open']), 'unsupported public actions')
    available = {t['listing_id']: t for t in tasks if t['page_action'] in allowed}
    ids = c['listings']
    if ids == 'all_eligible':
        ids = list(available)
    require(isinstance(ids, list) and ids and all(isinstance(x,str) for x in ids)
            and len(set(ids)) == len(ids) and set(ids) <= available.keys(),
            'unknown, deferred, duplicate or inactive target')
    result=[available[k] for k in ids]
    if 'handoff' in c:
        from .handoff import validate
        validate(sel,result)
    if 'runtime' in c:
        from . import review_runtime
        review_runtime.validate(c,result,provider)
        require(c['runtime']['host']['queue_sha256']==sel['queue_sha256'],'probe for different queue')
    if 'runtime' in c:require(c['session_limit']<=len(ids),'more slots than scoped products')
    return result


def stats(receipts, provider):
    """Never infer pagination cost from opens or count failures as successful samples."""
    out = {}
    for op, prior in zip(ACTIONS, (20, 30, 20)):
        rows = [r for r in receipts if r['task'].get('page_action') == op
                and r['task']['provider'] == provider]
        ok = [r for r in rows if r['status']=='ok' and not r.get('public_overflow')]
        samples = sorted(r['seconds'] for r in ok)
        def p90(values):
            return sorted(values)[ceil(.9*len(values))-1] if values else None
        out[op] = dict(n=len(ok), failures=dict(Counter(r['status'] for r in rows if r['status']!='ok')),
            overflow=sum(bool(r.get('public_overflow')) for r in rows),
            seconds=max(5,ceil(p90(samples))+2) if samples else prior,
            basis='successful_p90_plus_2s' if samples else 'unmeasured_prior',
            frame_rows_p90=p90([r.get('public_slots',0) for r in ok]),
            bytes_p90=p90([r.get('resource_offered',{}).get('receive_bytes',0) for r in ok]),
            added=sum(r.get('public_window',{}).get('last_added',0) for r in ok))
    return out


def forecast(receipts, tasks, store):
    from .public_walk import forecast as estimate
    rates = stats(receipts, store)
    counts = Counter()
    for t in tasks:
        op = t['page_action']
        counts[op] += 1
        if op == 'open' and store == 'bazaar':
            counts['expand' if (t.get('visible_control') or {}).get('index') is not None else 'more'] += 1
        elif op == 'more':
            counts['more'] += max(0,estimate(t)['actions']-1)
    return dict(rates=rates, estimated_actions=dict(counts),
                estimated_active_action_seconds=sum(rates[k]['seconds']*v for k,v in counts.items()),
                additional_pages=None, end_guaranteed=False,
                excludes='startup, handoff outside reservation, host stalls, projection and unknown depth')


def frontier(s, tasks, batch):
    """Return only dispatchable turns. Keep at most K admitted session identities.

    A fresh open buys the next continuation, then least recently served wins.
    Inherited live tabs are admitted in order before any new browser is opened.
    """
    from .public_walk import allowed
    c = config(batch)
    order = [x['listing_id'] for x in batch['approval']['plan']['public_review_scope']['targets']]
    # Reject an unaffordable window locally before filling slots. A larger
    # snapshot must not suppress a smaller, independently permitted target.
    hold=s.get('inflight')
    # During permit binding and commit, check the same pre-reservation state.
    # Counting the open hold twice would invalidate the last authorized turn.
    rem=hold['timing_reservation']['remaining_at_reservation'] if hold else sb.remaining(s)
    stamp=hold['started_at'] if hold else utc().isoformat()
    rates=stats(s['receipts'],batch['approval']['plan']['selection']['providers'][0])
    pending = {t['listing_id']:t for t in tasks
               if allowed(batch,t) and ready(s,t,rem,stamp,rates=rates)}
    served = {}
    latest = None
    for i,r in enumerate(s['receipts'][batch['start_receipt']:]):
        latest = r['task']
        served[latest['listing_id']] = i
    if c.get('runtime'):
        from .review_runtime import released
        for lid in released(s):pending.pop(lid,None)
    from .review_transit import filter_tasks
    checked=filter_tasks(s,batch,pending)
    if checked is not None:return checked
    active = [k for k in order if k in pending and pending[k]['page_action']!='open']
    seated = [k for k in active if k in served]
    require(len(seated)<=c['session_limit'], 'live window count exceeded')
    seats = c['session_limit']-len(seated)
    inherited = [k for k in active if k not in served][:seats]
    seats -= len(inherited)
    ranked = sorted(seated, key=served.get)
    if latest and latest['page_action']=='open' and latest['listing_id'] in ranked:
        k=latest['listing_id']
        ranked.remove(k)
        return [pending[k]] + [pending[j] for j in inherited+ranked]
    # Once a slot is free, do not let short-lived newcomers starve a long chain.
    waiting = [k for k in order if k in pending and pending[k]['page_action']=='open']
    entrants = inherited or (waiting[:1] if seats else [])
    if entrants and ranked and served[ranked[0]] < max(served.values()):
        entrants.insert(0,ranked.pop(0))
    return [pending[j] for j in entrants+ranked]


def deadline(batch):
    c = config(batch)
    start = instant(batch['started_at'])
    end=min(instant(c['expires_at']),start+timedelta(seconds=c['elapsed_seconds']))
    if c.get('handoff'):
        end=min(end,start+timedelta(seconds=batch['limits']['wall_seconds']))
    # A continuous supervisor counts activation, handoff and idle time too.
    if c.get('runtime'):
        end=min(end,start+timedelta(seconds=batch['limits']['wall_seconds']))
        end-=timedelta(seconds=c['runtime']['projection_seconds'])
    return end


def seconds_left(batch, stamp):
    now = instant(stamp)
    require(now >= instant(batch['started_at']), 'clock moved backwards')
    return max(0,(deadline(batch)-now).total_seconds())


def allocate(batch, remaining, stamp):
    from .review_limits import allocate as reserve, limits
    caps = limits(batch)
    if config(batch):
        real = seconds_left(batch,stamp)
        require(real > 0,'campaign expired')
        caps = dict(caps, seconds=min(real,caps['seconds']), wall_seconds=min(real,caps['wall_seconds']))
    return reserve(caps,remaining)


def ready(s, t, rem, stamp, *, rates=None):
    batch=s['research110']['batches'][-1]
    c=config(batch)
    if not c:
        return True
    if t.get('renewal',{}).get('kind')=='ui_recovery':
        other=next((r for r in reversed(s['receipts']) if r['task'].get('page_action') and
                    r['status']=='ok' and not r.get('public_overflow') and
                    r['task']['provider']==t['provider'] and r['task']['listing_id']!=t['listing_id']),None)
        if not other or not 0<=(instant(stamp)-instant(other['finished_at'])).total_seconds()<=300:
            return False
    if not t.get('page_action') or t['page_action'] not in c['actions']:
        return False
    # Reserve room for at least one continuation before opening another PDP.
    follow=t['page_action']=='open' and t['provider']=='bazaar'
    units=1+int(follow)
    minimum=s['research18']['policy']['min_timeout']
    if min(rem['requests'],rem['stages']['review'],rem['per_provider'][t['provider']])<units:
        return False
    if min(rem['seconds'],rem['wall_seconds'],seconds_left(batch,stamp)) < minimum*units:
        return False
    caps=batch['approval']['plan']['public_review_scope']['action_limits']
    rows=max(1,t['offset'])
    res=rem['resources']
    if rows>caps['records'] or min(rem['records'],res['raw_rows'],res['active'],res['quarantine'])<units*rows:
        return False
    if min(res['receive_bytes'],res['retain_bytes']) < units:
        return False
    if c.get('runtime'):
        host=c['runtime']['handoff_seconds']
        if seconds_left(batch,stamp)<units*(minimum+host):return False
    if follow:
        rates=rates or stats(s['receipts'],t['provider'])
        next_op='expand' if (t.get('visible_control') or {}).get('index') is not None else 'more'
        estimate=sum(min(caps['seconds'],rates[op]['seconds']) for op in ('open',next_op))
        estimated_bytes=sum(min(caps['bytes'],rates[op]['bytes_p90'] or 1)
                            for op in ('open',next_op))
        if estimated_bytes>min(res['receive_bytes'],res['retain_bytes']):
            return False
        if c.get('runtime') and seconds_left(batch,stamp)<estimate+2*c['runtime']['handoff_seconds']:
            return False
        if min(rem['seconds'],rem['wall_seconds'],seconds_left(batch,stamp)) < estimate:
            return False
    return True


def handoff(s, reservation):
    batch=s['research110']['batches'][-1]
    if not config(batch):
        return {}
    t=reservation['task']
    end=min(deadline(batch),instant(reservation['started_at'])+
            timedelta(seconds=min(reservation['max_seconds'],reservation['max_wall_seconds'])))
    from .review_runtime import previous_ok
    previous=previous_ok(s['receipts'],t)
    require(fingerprint(previous)==t['prior_sha256'],'stale page anchor')
    frame=previous.get('page_payload',{}).get('frame')
    return {'campaign':dict(plan_sha256=batch['approval']['plan_sha256'],
        started_at=reservation['started_at'],deadline=end.isoformat(),
        valid_until=deadline(batch).isoformat(),host_ready_at=utc().isoformat(),
        previous_observation=[frame['header'],frame['sha256']] if frame else None,
        previous_dom_sha256=previous.get('public_window',{}).get('dom_sha256'))}


def timeline(cover, dispatch, captured):
    marks=[instant(x) for x in (cover['started_at'],cover['host_ready_at'],dispatch,captured)]
    require(marks==sorted(marks) and marks[-1]<=instant(cover['deadline']),
            'out of order or expired browser timing')
    return dict(zip(('prepare','wait','browser_to_frame'),
                    [(b-a).total_seconds() for a,b in zip(marks,marks[1:])]))


def check_response(batch,reservation,response):
    if not config(batch):
        return
    require(response.get('permit_sha256')==fingerprint(reservation['execution_permit']),
            'campaign outcome requires the reserved permit')
    if response['status']!='ok':
        return
    require('captured_at' in response,'capture time required')
    require(response.get('action') in config(batch)['actions'],'unapproved operation')
    timing=response.get('action_timing')
    require(isinstance(timing,dict) and
            {'host_ready_at','dispatch_at'} <= timing.keys(), 'campaign timing required')
    start=instant(reservation['started_at'])
    end=min(deadline(batch),start+timedelta(seconds=reservation['max_seconds']))
    parts=timeline(dict(started_at=reservation['started_at'],host_ready_at=timing['host_ready_at'],
                        deadline=end.isoformat()),timing['dispatch_at'],response['captured_at'])
    require(timing==dict(parts,host_ready_at=timing['host_ready_at'],dispatch_at=timing['dispatch_at'])
            and abs(sum(parts.values())-response['seconds'])<1e-5,
            'timing not bound to observation')

def progress(s):
    """Private offline summary. Never returns a permit or claims a completed corpus."""
    from . import public_walk, review_snapshot
    from .research110 import _can
    from .review_queue import FOCUS
    b=s['research110']['batches'][-1]
    c=config(b)
    require(c,'no review campaign in this batch')
    p=b['approval']['plan']
    source=p['selection']['review_set']
    pending=public_walk.scheduled(s,source,rules=c)
    listed={v['listing_id'] for v in p['public_review_scope']['targets']}
    queue=[t for t in pending if t['listing_id'] in listed]
    active=frontier(s,queue,b) if s['status']=='host_required' and not s.get('inflight') else []
    nxt=next((t for t in active if _can(s,t)),None)
    seen={}; totals=Counter(); timing=Counter()
    for r in s['receipts']:
        t=r['task']
        if not t.get('page_action'):
            continue
        seen[t['listing_id']]=r
        if r['budget_authority']['batch_index']!=b['index']:
            continue
        totals[t['page_action']]+=1
        if r['status']=='ok':
            w=r.get('public_window',{})
            totals['new_full']+=w.get('last_added',0)
            totals['overlap']+=w.get('reconciliation',{}).get('overlap',0)
        for k,v in r.get('page_payload',{}).get('action_timing',{}).items():
            if k in ('prepare','wait','browser_to_frame'):
                timing[k]+=v
    stops={e['listing_id']:e['reason'] for e in review_snapshot.deferrals(s).values()}
    actions={t['listing_id']:t['page_action'] for t in pending}
    rows={}
    for lid,entry in s['registry'].items():
        role=source['pages'].get(lid,{}).get('role')
        r=seen.get(lid,{})
        if not role: reason='no_active_reviewed_profile'
        elif role not in FOCUS: reason='outside_competition'
        elif r.get('status')=='interrupted_unknown': reason='unknown_no_replay'
        elif lid in stops: reason=stops[lid]
        elif entry['provider'] in s['blocked_providers']: reason='source_restricted'
        elif r.get('public_overflow'): reason='record_ceiling'
        elif r and r['status']!='ok': reason=r['status']
        elif lid in actions: reason='pending' if lid in listed else 'outside_authority'
        else:
            reason=r.get('public_window',{}).get('state','see_bound_inventory')
        rows[lid]=dict(role=role,within_scope=lid in listed,status=reason,
                       next_action=actions.get(lid),last_attempt=r.get('attempt_id'))
    open_res=s.get('inflight')
    if open_res:
        rows[open_res['task']['listing_id']]['status']='reconcile_outstanding_no_replay'
    observed=utc().isoformat()
    stamp=observed if s['status'] in ('host_required','running') else s['updated_at']
    rem=sb.remaining(s)
    # The existing count meter already includes an outstanding reservation.
    from copy import deepcopy
    after=deepcopy(rem)
    if open_res:
        hold=open_res['timing_reservation']['visible_limit']
        for key in ('seconds','wall_seconds','records'):
            after[key]=max(0,rem[key]-hold[key])
        for key,value in hold['resources'].items():
            after['resources'][key]=max(0,rem['resources'][key]-value)
    from .review_depth import guide
    cost=forecast(s['receipts'],queue,p['selection']['providers'][0])
    cost['capacity']=guide(after,queue,s['receipts'],p['selection']['providers'][0])
    extra={}
    if c.get('runtime'):
        from . import review_runtime as rr
        if queue:cost=rr.forecast(cost,s['receipts'],queue,c['runtime'])
        extra=dict(unknown_depth=True,supervision_required=True,host=c['runtime']['host']['adapter'],
                   projection_allowance=c['runtime']['projection_seconds'],active_clock='continuous_including_wait',
                   elapsed_deadline=min(instant(c['expires_at']),instant(b['started_at'])+timedelta(seconds=c['elapsed_seconds'])).isoformat(),
                   queue_sha256=p['selection']['queue_sha256'],basket_sha256=p['public_review_scope']['basket_sha256'],
                   releases=[e for e in s['events'] if e['event']==rr.RELEASE and e['batch']==b['batch_sha256']],
                   public_limit='No validated public pagination' if p['selection']['providers']==['myket'] else None)
        if c['runtime'].get('transit'):
            from .review_transit import state
            extra['route_gate']=state(s,b)
        denied=rr.released(s)
        for k,v in rows.items():
            r=seen.get(k,{})
            v.update(session_status=('inspect_exact_tab' if actions.get(k) in ('more','expand') else
                        'explicit_rebuild' if k in stops and k in c['runtime']['rebuild'] else 'not_retained'),
                outcome=r.get('runtime',{}).get('outcome'),continuity_gap=r.get('public_window',{}).get('continuity_gap'))
            if k in denied:v['status']='deferred_before_dispatch'
            elif k in listed and k in actions:v['status']='pending'
    return dict(**extra,policy=VERSION,checkpoint_sha256=sb.state_hash(s),status=s['status'],
        reason=s.get('stop_reason'),plan_sha256=p['plan_sha256'],measured_at=observed,through=stamp,
        started_at=b['started_at'],expires_at=deadline(b).isoformat(),
        elapsed_seconds=(instant(stamp)-instant(b['started_at'])).total_seconds(),
        remaining_elapsed_seconds=seconds_left(b,stamp),limits=b['limits'],
        remaining_before_open_commit=rem,remaining_after_reservation=after,
        outstanding=open_res and open_res['timing_reservation']['visible_limit'],
        measured_success_seconds=dict(timing),totals=dict(totals),
        candidates=len(queue),inventory=rows,inventory_count=len(rows),
        next_turn=nxt and {k:nxt[k] for k in ('id','listing_id','page_action','session','prior_cursor')},
        forecast=cost,
        final_coverage_requires_projection=True,grants_authority=False,network_calls=0)

