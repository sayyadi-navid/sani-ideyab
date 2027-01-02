"""An opt-in single action envelope. Planning weights never mint additional grants."""
from collections import Counter
from copy import deepcopy
from . import competitors, staged_budget as sb
from .execution import require

VERSION='market-pool/1'
STORES=('bazaar','myket')
PAGES=('profile','exploration')


def policy(p):
    return p.get('delivery',{}).get('pool')


def proposal(p, reviews, caps, seeds, excluded, depth):
    base=p['budget']
    require(p.get('study_frame',{}).get('kind')=='market' and p['native']
            and not p.get('refresh') and p['budget_mode']=='adaptive'
            and not base['retry_reserve'] and not base['per_provider']['host']
            and not any(v for k,v in base['stages'].items() if k not in (*PAGES,'discovery'))
            and set(reviews)<=set(STORES),'pool requires native market search, no retries')
    n=base['requests']+sum(x['requests'] for x in reviews.values())
    require(n<=sb.MAXIMUM['requests'] and type(depth) is int and 1<=depth<=n,'pool size or assumed depth')
    if caps is None:caps=dict.fromkeys(STORES,n)
    require(type(caps) is dict and set(caps)==set(STORES)
            and all(type(v) is int and 0<v<=n for v in caps.values()) and sum(caps.values())>=n,
            'invalid store ceilings')
    require(type(seeds) is list and len(seeds)==len(set(seeds)) and len(seeds)<=base['stages']['profile'],
            'duplicate or oversized reference inventory')
    targets=[]
    for lid in seeds:
        store,sep,pkg=lid.partition(':')
        require(store in STORES and sep and competitors.PACKAGE.fullmatch(pkg)
                and lid not in excluded,'invalid or quarantined reference')
        url=competitors.app_url(store,pkg)
        require(competitors.package_from_link(store,url)==pkg,'invalid reference URL')
        targets.append(dict(store=store,package=pkg,url=url))
    for k in STORES:
        count=sum(t['store']==k for t in targets)
        require(caps[k]>=count+1,'store cannot accommodate declared references')
    return dict(schema=VERSION,requests=n,store_caps=caps,targets=targets,depth=depth,
                planned=deepcopy(base),review_targets={k:v['requests'] for k,v in reviews.items()},
                review_ceiling={k:min(n,caps[k]) for k in reviews},
                final_pages='one sweep from verified model after queue closure, no new searches',
                transfer='unused discovery, product and conditional review actions within named stores',
                controls='charge once per approved review route',retry=False,
                resource_fences='time, bytes and records remain bounded in each lane')


def envelope(base, reviews, pool):
    from .delivery import total
    result=total(base,reviews)
    if pool:
        result['per_provider']=dict(pool['store_caps'],host=0)
    return result


def bind(p,d):
    pool=d['pool']
    require(pool==proposal(p,d['reviews'],pool['store_caps'],
            [t['store']+':'+t['package'] for t in pool['targets']],d['routes']['exclude'],pool['depth']),
            'shared budget drift')
    # One physical counter limits the intersecting alternate ceilings.
    b=p['budget']
    n=pool['requests']
    b.update(requests=n,per_provider=dict(pool['store_caps'],host=0))
    for lane in PAGES:
        if b['stages'][lane]:
            b['stages'][lane]=n
    sb.validate_budget(b,shared=True)


def slots(p,rows,store,batches):
    """Price a child at its immutable receipt boundary, including the control."""
    d=p['delivery']
    spec=dict(d['reviews'][store])
    pool=policy(p)
    if pool:
        by=Counter(r['task']['provider'] for r in rows)
        left=pool['requests']-len(rows)-sum(debits(p,batches).values())
        finished={b['approval']['plan']['selection']['providers'][0] for b in batches[1:]}
        for other,value in pool['review_targets'].items():
            if other!=store and other not in finished:
                left-=min(value,max(0,pool['store_caps'][other]-by[other]))
        spec['requests']=max(0,min(left,pool['review_ceiling'][store],pool['store_caps'][store]-by[store]))
    return spec


def control_count(parent,store):
    from .review_route import origin
    return int(not origin(parent['delivery']['routes'],store))


def allocation(s,rem=None):
    """Re-estimate demand after every observation, without reading any network data."""
    p=s['plan']
    pool=policy(p)
    rem=rem if rem is not None else sb.remaining(s)
    receipts=s['receipts']
    d=p['delivery']
    used=Counter(r['task']['provider'] for r in receipts)
    candidates=Counter()
    paused=set(s['blocked_providers']+s['unavailable_providers'])
    for row in receipts:
        t=row['task']
        if t['stage'] not in PAGES or row['status']!='ok':continue
        w=row.get('public_window') or {}
        k=t['provider']
        if (k not in d['reviews'] or k in paused or not w.get('control') or
            w.get('state') not in ('more','expand') or
            t['listing_id'] in d['routes']['exclude'] or
            not (s['registry'].get(t['listing_id'],{}).get('pdp_validation') or {}).get('usable')):
            continue
        candidates[k]+=1
    hold={}
    for k,spec in d['reviews'].items():
        probe=control_count(p,k)
        cost=1+(pool['depth'] if k=='bazaar' else 0)
        n=candidates[k]
        amount=min(spec['requests'],pool['store_caps'][k]-used[k],probe+n*cost)
        hold[k]=amount if n and amount>=probe+(2 if k=='bazaar' else 1) else 0
    return dict(held_for_reviews=hold,candidate_controls=dict(candidates),
                http_left=max(0,rem['requests']-sum(hold.values())),
                source_left={k:max(0,rem['per_provider'][k]-hold.get(k,0)) for k in STORES})


def ready(s,t,rem):
    if not policy(s['plan']) or len(s['research110']['batches'])!=1:return True
    stats=allocation(s,rem)
    return stats['http_left']>0 and stats['source_left'].get(t['provider'],0)>0


def order(s,tasks):
    """Route diversity first. Interleave related results in proportion to targets."""
    p=s['plan']
    pool=policy(p)
    if not pool:return tasks
    batches=s['research110']['batches']
    if len(batches)!=1 and not closed(batches[-1]):return tasks
    rows=s['receipts']
    pages=[r for r in rows if r['task']['stage'] in PAGES]
    served=Counter(r['task']['provider'] for r in pages)
    lanes=Counter(r['task']['stage'] for r in pages)
    stores=pool['planned']['per_provider']
    target=pool['planned']['stages']
    # Reward yield per unit of observed service time, with a prior for cold starts.
    costs=Counter()
    yield_count=Counter()
    for r in pages:
        k=r['task']['provider']
        costs[k]+=max(0,r.get('seconds') or 0)+2
        w=r.get('public_window') or {}
        if r['status']=='ok':
            yield_count[k]+=1+int(bool(w.get('control')))+min(1,(w.get('count') or 0)/5)
    score={}
    for k in STORES:
        value=(yield_count[k]+3)/(costs[k]+12)
        score[k]=(served[k]+1)/(stores[k]*max(.5,min(2,value*4)))
    witnesses={t['store']+':'+t['package']:i for i,t in enumerate(pool['targets'])}
    def rank(t):
        k=t['provider']
        lane=t['stage']
        if lane not in PAGES:return (0,) if lane=='discovery' else (3,)
        if t['listing_id'] in witnesses:return (1,witnesses[t['listing_id']])
        return (2,(lanes[lane]+1)/max(1,target[lane]),score[k])
    return sorted(tasks,key=rank)


def summary(s,entries,tasks):
    from . import research110 as engine
    p=s['plan']
    pool=policy(p)
    rem=sb.remaining(s)
    rows=s['receipts']
    planned=pool['planned']
    used=Counter(r['task']['provider'] for r in rows)
    by_stage=Counter(r['task']['stage'] for r in rows)
    controls=debits(p,s['research110']['batches'])
    permit=Counter()
    unresolved=Counter()
    for t in tasks:
        if t['stage'] in PAGES or t['stage']=='discovery':
            unresolved[t['stage']]+=1
            if (s['status'] in ('running','awaiting_user') and
                s['stop_reason'] not in ('unknown_send_quarantined','interrupted_unknown')
                and engine._can(s,t)):
                permit[t['stage']]+=1
    eligible=sum(permit[k] for k in PAGES)
    cost=sb.latency(s)
    left=pool['requests']-len(rows)-sum(controls.values())
    route={k:r['state'] for k,r in s['research18']['routes'].items()}
    stats=allocation(s,rem) if len(s['research110']['batches'])==1 else {}
    additional={k:max(0,used[k]-planned['per_provider'][k]-
                sum(r['task']['provider']==k and r['task']['stage']=='review' for r in rows)) for k in STORES}
    # Affordability is an estimate on top of dispatch eligibility, never a new right.
    feasible=Counter()
    for t in tasks:
        if t['stage'] in PAGES and permit[t['stage']] and engine._can(s,t):
            feasible[t['provider']]+=1
    seconds=min(rem['seconds'],rem['wall_seconds'])
    max_actions=min(left,stats.get('http_left',rem['requests']))
    affordable=0
    for k in sorted(feasible,key=lambda x:cost[x]['high']):
        per_action=2+min(15,max(3,cost[k]['high']))
        take=min(feasible[k],stats.get('source_left',rem['per_provider'])[k],
                 int(seconds//per_action),max_actions-affordable)
        affordable+=take
        seconds=max(0,seconds-take*per_action)
    return dict(schema=VERSION,maximum=pool['requests'],charged=len(rows)+sum(controls.values()),
                remaining=left,controls=dict(controls),by_store=dict(used),by_stage=dict(by_stage),
                store_caps=pool['store_caps'],above_initial_store_target=additional,
                estimated_pages_inside_time_and_actions=affordable,
                queued=dict(unresolved),eligible_now=dict(permit),eligible_pages=eligible,
                distinct_packages=len({e['package'] for e in entries}),route_health=route,
                pending_pages=sum(unresolved[k] for k in PAGES),
                service_seconds=cost,forecast=stats,
                http_issues=[dict(attempt=i+1,source=r['task']['provider'],endpoint=r['endpoint'],
                   code=r.get('http_status'),observation=r.get('http_diagnostic',{}))
                   for i,r in enumerate(rows) if r.get('http_diagnostic')],
                scope_complete=False)


def debits(parent,batches):
    c=Counter()
    for b in batches[1:]:
        a=b['approval']
        if a.get('route_proof'):
            store,=a['plan']['selection']['providers']
            c[store]+=control_count(parent,store)+int(bool(a['route_proof'].get('ticket',{}).get('amendment')))
    return c


def reconcile(s,totals):
    """Check all tranches, including any interrupted dispatch. No implicit extra authority."""
    p=s['plan']
    pool=policy(p)
    if not pool:return
    rows=s['receipts']+([s['inflight']] if s.get('inflight') else [])
    controls=debits(p,s['research110']['batches'])
    spent=Counter(r['task']['provider'] for r in rows)+controls
    require(all(b['approval'].get('parent_sha256')==p['approval_sha256']
                for b in s['research110']['batches'][1:]),'separate new authority requires a fresh pooled plan')
    require(sum(spent.values())<=pool['requests'] and all(spent[k]<=pool['store_caps'].get(k,0) for k in spent),
            'pool or source exhausted')
    batches=s['research110']['batches']
    if batches and closed(batches[-1]):
        # A carry-forward is a subset of the initial budget, never additive.
        grant=batches[-1]['limits']
        for k in ('seconds','wall_seconds','records'):
            totals[k]-=grant[k]
        for k in ('stages','resources'):
            for key,v in grant[k].items():totals[k][key]-=v
    totals['requests']=pool['requests']
    totals['per_provider']=dict(pool['store_caps'],host=0)



def closed(batch):
    return batch['approval'].get('plan',{}).get('kind')=='final-pages/1'


def final_cap(p,batches,rows,boundary):
    """Return only unused acquisition resources and unspent actions, once.

    The first HTTP lane is closed before any review campaign. The final lane may
    not borrow browser bytes/seconds/rows, replay failed IDs or buy new searches.
    """
    import math
    from . import resource_meter
    pool=policy(p)
    require(pool and batches and not any(closed(b) for b in batches)
            and all(b['approval'].get('parent_sha256') for b in batches[1:]),
            'outside shared scope or settled')
    controls=debits(p,batches)
    usage=Counter(r['task']['provider'] for r in rows)+controls
    require(all(r['status']!='interrupted_unknown' and r.get('reason')!='unknown_send_quarantined'
                and not r.get('resource_stop') for r in rows),'incident requires a new plan')
    n=pool['requests']-sum(usage.values())
    if not n:return None
    caps={k:min(n,pool['store_caps'][k]-usage[k]) for k in STORES}
    start=batches[1] if len(batches)>1 else boundary
    first=rows[:start['start_receipt']]
    http=p['budget']
    res=resource_meter.remaining(dict(research110=dict(batches=batches[:1]),receipts=first))
    records=http['records']-start['start_records']-sum(
        r.get('public_slots',0)+r.get('response_slots',0) for r in first)
    elapsed=math.ceil(start['start_seconds'])
    wall=math.ceil(start['start_wall_seconds'])
    seconds=min(http['seconds']-elapsed,http['wall_seconds']-wall)
    if min(seconds,records,res['raw_rows'],res['active'],res['receive_bytes'],res['retain_bytes'],max(caps.values()))<=0:
        return None
    res['cards']=min(res['cards'],http['resources']['cards'])
    for k in ('raw_rows','quarantine','active'):res[k]=min(res[k],records)
    return sb.validate_budget(dict(requests=n,records=records,seconds=seconds,wall_seconds=http['wall_seconds']-wall,
            stages={k:n for k in PAGES if http['stages'][k]},per_provider=caps,resources=res),shared=True)


def final_check(p,batches,rows,b):
    from .models import fingerprint
    a=b['approval']
    g=a['plan']
    scope=g['selection']
    require(a['parent_sha256']==p['approval_sha256'] and g['prefix']==fingerprint(
            [r['attempt_id'] for r in rows]) and scope['providers']==list(STORES)
            and scope['stages']==['pdp'] and a['choice']=='continue'
            and b['limits']==final_cap(p,batches,rows,b) and not a.get('route_proof')
            and not g.get('public_review_scope') and not scope.get('review_campaign'),
            'invalid final page authority')


class FinalPages(dict):
    """Only constructed in-process from an authenticated model. Never loaded as a choice."""


def settle(s,root,receipt,model,pin):
    from . import review_queue,review_route,delivery, research110
    from .models import fingerprint
    p=s['plan']
    batches=s['research110']['batches']
    require(policy(p) and s['status']=='awaiting_user' and not s['inflight']
            and not s['selection'] and not s['blocked_providers'] and delivery.window_open(s)
            and s['stop_reason'] in ('approved_tranche_finished','host_tranche_finished')
            and not review_queue.unresolved(s),'unsettled incident or out of scope')
    queue=review_queue.inventory(s,receipt,model,pin)
    for k in p['delivery']['reviews']:
        spent=[b for b in batches[1:] if k in b['approval']['plan']['selection']['providers']]
        if not spent:
            require(not review_route.tasks_for(s,queue,k)
                    and not any(path.exists() for path in review_route._paths(root,p['approval_sha256'],k)),
                    'pending review or outstanding control')
        else:
            actions=[r for r in s['receipts'] if r['task']['provider']==k and r['task'].get('page_action')]
            require(actions and all(r['status']=='ok' for r in actions),'review incident')
            require(not any(t.get('page_action') and t['provider']==k for t in research110.pending(s)),
                    'unresolved public continuation')
    boundary=dict(start_receipt=len(s['receipts']), start_seconds=s['elapsed_seconds'],
                  start_wall_seconds=s['wall_seconds'], start_records=len(s['raw_rows']))
    delta=final_cap(p,batches,s['receipts'],boundary)
    if not delta or not any(t['stage'] in PAGES and delta['per_provider'][t['provider']]
                            for t in research110.pending(s)):return None
    g=dict(kind='final-pages/1',delta=delta,checkpoint_sha256=sb.state_hash(s),
           prefix=fingerprint([r['attempt_id'] for r in s['receipts']]),
           selection=dict(providers=list(STORES),stages=['pdp'],queue_sha256=queue['queue_sha256']))
    g['plan_sha256']=fingerprint(g)
    return FinalPages(parent_sha256=p['approval_sha256'],plan=g,choice='continue',
                      **{k:g[k] for k in ('plan_sha256','checkpoint_sha256','delta')})


def activate(s,a):
    from . import delivery
    require(a['checkpoint_sha256']==sb.state_hash(s) and delivery.window_open(s),'stale balance')
    sb.add_batch(s,a['delta'],dict(a))
    s['status']='running'
    s['stop_reason']=None
    s['events'].append(dict(event='within_delivery_authority',parent_sha256=a['parent_sha256'],
              queue_sha256=a['plan']['selection']['queue_sha256'],plan_sha256=a['plan_sha256']))
