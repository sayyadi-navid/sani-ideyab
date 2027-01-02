"""One scoped decision for a run. Reuse the ordinary evidence and dispatch ledgers."""
from copy import deepcopy
from datetime import timedelta
import secrets
from . import __version__, BUILD, delivery_report as reports, secure_io as io
from . import review_campaign as rc, staged_budget as sb, research110 as engine
from .execution import require
from .models import fingerprint as fp
from . import review_route as routes
from . import shared_budget as pool

VERSION = 'sani-delivery/2'
COMMANDS = ('sani-plan','sani-run','sani-deliver')
FIELDS = ('requests','seconds','wall_seconds','records','bytes')


def commands(sub):
    for name in COMMANDS:
        p = sub.add_parser(name,help={'sani-plan':'Prepare one bounded study and test PDF readiness',
            'sani-run':'Use the approved study and deliver the current report',
            'sani-deliver':'Offline report from the current verified checkpoint'}[name])
        p.add_argument('--workspace',required=True)
        p.add_argument('--font-regular')
        p.add_argument('--font-bold')
        if name != 'sani-deliver':
            p.add_argument('config')
        if name=='sani-plan':
            p.add_argument('--study-scope',choices=('auto','market','targeted','diagnostic','refresh'),default='auto')
            p.add_argument('--output',required=True,help='New prepared config outside the workspace')
            p.add_argument('--shared-budget',action='store_true',help='Pool actions between approved stores and open stages before approval')
            p.add_argument('--store-limits',help='JSON file with hard bazaar and myket action ceilings in shared mode')
            p.add_argument('--reference',action='append',default=[],metavar='STORE:PACKAGE',help='Named independent public PDP, separate from search')
            p.add_argument('--expected-clicks',type=int,default=3,help='Forecast only, never a depth cutoff')
            p.add_argument('--review-depth',type=int,help='Model public Bazaar continuations per product for the initial approval, not an item cutoff')
            p.add_argument('--resume-from',help='Verified prior market-report.json for a new, charged exact-prefix check')
            p.add_argument('--expect-prior',help='Trusted prior receipt digest (never a grant)')
            p.add_argument('--review-budget',help='Optional named-store public campaign limits')
            p.add_argument('--review-route',choices=('auto','local','handoff','system','system-ui','system-list','system-reviews','verified'),default='auto')
            p.add_argument('--review-browser',help='Trusted installed browser path or auto for a bound local route')
            p.add_argument('--review-host',help='Approved non-secret host identifier for evidence handoff')
            p.add_argument('--review-exclude',action='append',default=[],metavar='STORE:PACKAGE',
                           help='Exclude review actions and, for multi-family market studies, the listing itself (repeatable)')
            p.add_argument('--review-slots',type=int,default=2,help='Concurrent retained tabs; actions always serial')
            p.add_argument('--valid-for',type=int,default=86400,help='Seconds from preview to final permitted dispatch')
        elif name=='sani-run':
            p.add_argument('--approve-plan',required=True)
            p.add_argument('--public-access-confirmed',action='store_true',required=True)
            p.add_argument('--fixtures')
            p.add_argument('--review-model')
            p.add_argument('--expect-model')
            p.add_argument('--approve-control-renewal',help='New exact amendment digest for a completed local preflight failure')
            p.add_argument('--store',choices=('bazaar','myket'))
            p.add_argument('--browser',default='auto')
            action=p.add_mutually_exclusive_group()
            action.add_argument('--settle-pool',action='store_true',help='Use residual action and page authority after a resolved queue. Closes the review phase.')
            action.add_argument('--review-preview',action='store_true',help='Read the eligible queue without contacting a source')
            action.add_argument('--start-handoff',action='store_true',help='Reserve the single TLS check for the approved host')
            action.add_argument('--host-capabilities',help='Current official browser capabilities bound to this queue')
            action.add_argument('--host-proof',help='Capability and measured control from the prepared managed host')
        else:
            p.add_argument('--edition',choices=('decision','archive'),default='decision',
                           help='Concise decision book or private full evidence edition')
            output = p.add_mutually_exclusive_group()
            output.add_argument('--plan',help='Completed editorial plan for this exact receipt')
            output.add_argument('--analysis',help='Complete host interpretation and linked decisions')
            p.add_argument('--expect-receipt',required=True)


def limits(store, spec):
    require(store in ('bazaar','myket') and type(spec) is dict and set(spec)==set(FIELDS)
            and all(type(v) is int and v>0 for v in spec.values()), 'invalid review reserve')
    n=spec['requests']
    require(n >= (2 if store=='bazaar' else 1),'allow continuation after opening')
    return sb.validate_budget(dict(requests=n, seconds=spec['seconds'],
        wall_seconds=spec['wall_seconds'], records=spec['records'],
        stages={'review':n}, per_provider={store:n},
        resources={'cards':0,'receive_bytes':spec['bytes'],'retain_bytes':spec['bytes']}))


def total(b, reviews):
    budgets=[b]+[limits(k,v) for k,v in reviews.items()]
    result={k:sum(z[k] for z in budgets) for k in FIELDS[:-1]}
    result['resources']={k:sum(z['resources'][k] for z in budgets) for k in b['resources']}
    result['per_provider']={k:sum(z['per_provider'][k] for z in budgets) for k in b['per_provider']}
    return result


def contract(cfg, p):
    d=cfg['delivery']
    require(p['native'] and p.get('page_contract') and 'public_technical_target' not in p
            and not p['budget']['retry_reserve'] and p['budget_mode']=='adaptive',
            'requires native public research, adaptive budgeting and no retries')
    require(type(d) is dict and set(d)-{'resume','pool'}=={'version','build','config_sha256','case','nonce','issued_at',
            'expires_at','reviews','report','eligibility','maximum','routes'} and
            d['version']==VERSION and d['build']==[__version__,BUILD] and
            d['config_sha256']==fp({k:v for k,v in cfg.items() if k!='delivery'})
            and d['eligibility']=='verified_direct_or_substitute_in_same_case'
            and type(d['reviews']) is dict and len(d['nonce'])==32
            and 0 < (rc.instant(d['expires_at'])-rc.instant(d['issued_at'])).total_seconds() <= 604800,
            'invalid delivery scope')
    require(all(p['budget']['per_provider'].get(k,0) for k in d['reviews'])
            and d['maximum']==pool.envelope(p['budget'],d['reviews'],d.get('pool')), 'budget or store drift')
    if 'pool' in d:
        pool.bind(p,d)
    r=d['routes']
    require(r==routes.policy(r['mode'],r['host'],r['slots'],r['exclude'],r.get('browser_sha256'),
                              prior_ui=r.get('public_ui')), 'route policy drift')
    if p.get('public_profile_targets'):
        require(not any(x['store']+':'+x['package'] in r['exclude'] for x in p['public_profile_targets']),
                'explicit cohort contains excluded product')
    if r['mode'] in ('system','system-ui','system-list','system-reviews'):
        require(set(d['reviews'])=={'bazaar'},'system browser covers only public Bazaar review UI')
    if 'resume' in d:
        from .review_depth import check_resume
        check_resume(d,p.get('public_profile_targets') or [])
    for store,spec in d['reviews'].items():
        limits(store,routes.available(spec,store,r))
    return deepcopy(d)


def check_workspace(plan,root):
    require(plan['delivery']['case']==fp(str(root)), 'delivery targets a different workspace')


def window_open(state,delay=0):
    d=state['plan'].get('delivery')
    if not d:
        return True
    now=rc.utc()
    return rc.instant(d['issued_at'])<=now and now+timedelta(seconds=delay)<rc.instant(d['expires_at'])


def prepare(args,root,load):
    path=io.checked(args.output)
    require(not path.exists() and not path.is_relative_to(root) and
            not (root/'checkpoints').exists() and not (root/'market-state.json').exists(),
            'use a fresh prepared file outside a new case')
    cfg=load(args.config)
    require('delivery' not in cfg and 1<=args.valid_for<=604800,'use original config and valid lifetime')
    io.require_ready(root)
    style=reports.preflight(args)
    proposed='budget' not in cfg
    preview=engine.plan(cfg)
    # Reserve discovery and PDP up front. Never inflate user-specified stage limits.
    if 'budget' not in cfg:
        n=preview['budget']['requests']
        count=2*n
        cfg['budget']=dict(requests=count,seconds=count*8,wall_seconds=count*16,
            records=min(20000,count*max(40,preview['records_per_product'])),
            stages={'discovery':n,'profile':n},
            per_provider={'bazaar':n,'myket':n})
        if preview['native'] and not preview.get('refresh') and getattr(args,'study_scope','auto')=='market':
            from .study_scope import proposal
            cfg['budget']=proposal(preview)
        preview=engine.plan(cfg)
    from .study_scope import describe
    frame=describe(preview,getattr(args,'study_scope','auto'))
    cfg['study_frame']=frame
    preview=engine.plan(cfg)
    from . import review_depth as depth
    scenario=getattr(args,'review_depth',None)
    source=getattr(args,'resume_from',None)
    digest=getattr(args,'expect_prior',None)
    prior=None
    if source is not None or digest is not None:
        require(source and digest and cfg['intake']['dataset']=='real','new study needs a prior source and digest')
        prior=depth.anchors(load(source),digest,preview.get('public_profile_targets') or [])
    reserve=load(args.review_budget) if args.review_budget else {}
    advisory={}
    if scenario is not None:
        require(not args.review_budget,'use an explicit envelope or a depth scenario, never both')
        n=min(preview['budget']['per_provider'].get('bazaar',0),preview['budget']['stages'].get('profile',0))
        if preview.get('public_profile_targets'):
            n=min(n,sum(t['store']=='bazaar' for t in preview['public_profile_targets']))
        advisory=depth.propose(n,scenario,prior=prior)
        reserve={'bazaar':advisory['reserve']}
    require(type(reserve) is dict,'review budget must map stores to limits')
    at=rc.utc()
    mode=args.review_route
    pin=None
    if reserve and not args.review_host and mode=='auto' and (args.review_browser or cfg['intake']['dataset']=='real'):
        from .system_browser import recommend
        mode=recommend() if set(reserve)=={'bazaar'} else 'verified'
    if mode in ('system','system-ui','system-list','system-reviews','verified'):
        from . import system_browser, review_supervisor
        require(reserve and not args.review_host,'explicit local route only')
        with review_supervisor.local_browser(args.review_browser or 'auto') as host:
            pin=system_browser.binding(host,mode)
            host.probe(args.review_slots,'0'*64)
    routing=routes.policy(mode,args.review_host,args.review_slots,args.review_exclude,pin)
    cfg['delivery']=dict(routes=routing,version=VERSION,build=[__version__,BUILD],case=fp(str(root)),
        config_sha256=fp(cfg),nonce=secrets.token_hex(16),issued_at=at.isoformat(),
        expires_at=(at+timedelta(seconds=args.valid_for)).isoformat(),
        reviews=reserve,report=style, eligibility='verified_direct_or_substitute_in_same_case',
        maximum=total(preview['budget'],reserve))
    shared=getattr(args,'shared_budget',False) or (
        proposed and getattr(args,'study_scope','auto')=='market')
    require(shared or not (getattr(args,'reference',None) or getattr(args,'store_limits',None)),
            'declare a shared study for store caps or reference URLs')
    if shared:
        cap=load(args.store_limits) if args.store_limits else None
        opts=pool.proposal(preview,reserve,cap,args.reference,routing['exclude'],args.expected_clicks)
        cfg['delivery'].update(pool=opts,maximum=pool.envelope(preview['budget'],reserve,opts))
    if prior:
        cfg['delivery']['resume']=prior
    plan=engine.plan(cfg)
    io.publish(path,reports.product.encoded(cfg))
    return dict(study_frame=frame,review_sizing=advisory,prepared=str(path),plan=plan,approval_sha256=plan['approval_sha256'],
                maximum=plan['delivery']['maximum'],network_calls=0,grants_authority=False,
                allocation=plan['delivery'].get('pool'),
                routes=routing,review_estimate={k:routes.estimate(v,k,route=routing,profiles=min(
                    max(0,preview['budget']['per_provider'][k]-frame['search_windows'][k]),
                    preview['budget']['stages']['profile']))
                    for k,v in reserve.items()})


def check_child(parent, prior, choice, rows=()):
    """Revalidate the derived grant on commit and every subsequent journal audit."""
    policy=parent['delivery']
    grant=choice['plan']
    sel=grant['selection']
    store,=sel['providers']
    spec=pool.slots(parent,rows,store,prior)
    c=sel['review_campaign']
    runtime=c.get('runtime')
    require(prior and choice.get('user_confirmed') is None and choice['choice']=='continue'
            and choice['parent_sha256']==parent['approval_sha256']==prior[0]['approval']['plan_sha256']
            and not any(store in b['approval']['plan']['selection']['providers'] for b in prior[1:])
            and all('parent_sha256' in b['approval'] for b in prior[1:]),
            'review reserve already consumed or outside parent')
    allotment=(spec if parent['scope']['dataset']=='synthetic' and not choice.get('route_proof')
               else routes.available(spec,store,policy['routes']))
    revised=routes.verify_amendment(choice.get('route_proof'),parent,sel['queue_sha256'],store,
            [t['listing_id'] for t in grant['public_review_scope']['targets']])
    if revised is not None:
        require(not pool.policy(parent),'no extra control in pool')
        allotment=revised
    require(sel['stages']==['reviews'] and sel['review_set'] and sel['queue_sha256']
            and not set(sel)&{'route_health','action_limits'}
            and grant['delta']==limits(store,allotment)
            and c['actions']==(list(rc.ACTIONS) if store=='bazaar' else ['open'])
            and rc.instant(c['expires_at'])<=rc.instant(policy['expires_at'])
            and c['elapsed_seconds']==grant['delta']['wall_seconds']
            and 1<=c['session_limit']<=policy['routes']['slots']
            and bool(runtime)!=bool(c.get('handoff')),
            'derived review authority outside approved policy')
    targets=grant['public_review_scope']['targets']
    ids=[x['listing_id'] for x in targets]
    proof=choice.get('route_proof')
    denied=set(policy['routes']['exclude'])
    require(all(store+':'+sel['review_set']['pages'][lid]['locator'][2] not in denied
                for lid in ids),'previously quarantined target')
    if runtime:
        require(policy['routes']['mode']!='handoff','handoff required')
        h=runtime['host']
        require(c['listings']==(ids if denied or policy['routes'].get('public_ui') else 'all_eligible') and c['expires_at']==policy['expires_at']
                and not runtime['rebuild'] and not runtime['ui_recovery'] and not runtime['replan_expired']
                and h['queue_sha256']==sel['queue_sha256'] and h['slots']==c['session_limit']
                and not h['retained'] and runtime['projection_seconds']==1 and runtime['handoff_seconds']==0,
                'unexpected local route options')
        if proof:
            require(h['probe_sha256']==proof['probe_sha256'],'local browser changed')
            require(runtime.get('transit')==_transit(store,ids,proof,policy['routes']),'changed route check')
        else:
            require('transit' not in runtime,'missing route proof')
    else:
        h=c['handoff']
        require(proof and h['host']==policy['routes']['host'] and fp(h)==proof['host_sha256']
                and c['listings']==ids and c['session_limit']==len(ids)
                and h['queue']==sel['queue_sha256'] and set(h['sessions'])==set(ids),
                'unapproved host or session scope')
    if proof:
        routes.validate_proof(proof,parent,sel['queue_sha256'],store,ids,'local' if runtime else 'handoff')
    else:
        require(parent['scope']['dataset']=='synthetic','live TLS proof required')
    require(targets and all(x['provider']==store and
            sel['review_set']['pages'][x['listing_id']]['role'] in ('direct','substitute')
            for x in targets),'ineligible review cohort')


def activate(s,choice,approval):
    store,=choice['plan']['selection']['providers']
    require(routes.permitted(s,store) and window_open(s) and choice['parent_sha256']==approval,
            'no automatic continuation from an unresolved or stopped case')
    grant=choice['plan']
    check_child(s['plan'],s['research110']['batches'],choice,s['receipts'])
    if choice.get('route_proof'):
        kind='handoff' if 'handoff' in grant['selection']['review_campaign'] else 'local'
        targets=grant['public_review_scope']['targets']
        routes.validate_proof(choice['route_proof'],s['plan'],grant['selection']['queue_sha256'],
                              store,[x['listing_id'] for x in targets],kind,fresh=True)
    sb.verify_proposal(s,engine.registry(s),engine.pending(s),grant)
    require(choice['plan_sha256']==grant['plan_sha256'] and
            choice['checkpoint_sha256']==grant['checkpoint_sha256'] and
            choice['delta']==grant['delta'],'derived choice drift')
    sb.add_batch(s,grant['delta'],choice)
    s['status']='running'
    s['stop_reason']=None
    s['events'].append(dict(event='within_delivery_authority',parent_sha256=approval,
            queue_sha256=grant['selection']['queue_sha256'],plan_sha256=grant['plan_sha256']))
    engine._authority(s)


class DerivedCampaign(dict):
    """An internal derivation. Untrusted CLI choice files are plain dicts."""


def _transit(store,ids,proof,route):
    if store!='bazaar':
        return None
    from .review_transit import POLICY
    if proof.get('kind')=='charged_origin' or proof.get('measurement',{}).get('system_https'):
        return dict(policy=POLICY,first=ids[0],fallback=None,host_sha256=proof['host_sha256'],
                    require_origin_tls=True,**({'public_ui':route['public_ui']} if 'public_ui' in route else {}))
    return dict(policy=POLICY,first=ids[0],fallback=ids[1] if len(ids)>1 else None,
                host_sha256=proof['host_sha256'])


def derive(state,queue,store,probe,approval,*,proof=None,managed=None):
    from . import review_queue,review_runtime
    parent=state['plan']['delivery']
    spec=pool.slots(state['plan'],state['receipts'],store,state['research110']['batches'])
    if proof or state['plan']['scope']['dataset']!='synthetic':
        spec=routes.available(spec,store,parent['routes'])
    ids=[t['listing_id'] for t in routes.tasks_for(state,queue,store)]
    require(ids,'no verified and available targets')
    revised=routes.verify_amendment(proof,state['plan'],queue['queue_sha256'],store,ids)
    if revised is not None:
        spec=revised
    rule=rc.defaults(store)
    rule.update(expires_at=parent['expires_at'],elapsed_seconds=spec['wall_seconds'])
    if managed:
        ids=ids[:parent['routes']['slots']]
        expires=min(rc.instant(parent['expires_at']),rc.instant(managed['checked'])+timedelta(hours=1))
        rule.update(expires_at=expires.isoformat(),handoff=managed,session_limit=len(ids),listings=ids)
    else:
        rt=dict(policy=review_runtime.VERSION,host=probe,rebuild=[],ui_recovery=False,
                replan_expired=False,projection_seconds=1,handoff_seconds=0)
        if proof and store=='bazaar':
            rt['transit']=_transit(store,ids,proof,parent['routes'])
        if parent['routes']['exclude'] or parent['routes'].get('public_ui'):
            rule['listings']=ids
        rule.update(runtime=rt,session_limit=probe['slots'])
    cap=limits(store,spec)
    selection=dict(review_queue.select(queue,queue['queue_sha256']),review_campaign=rule,
        stages=['reviews'],providers=[store],requests=cap['requests'],seconds=cap['seconds'],
        records=cap['records'],wall_seconds=cap['wall_seconds'],resources=cap['resources'])
    grant=sb.proposal(state,engine.registry(state),engine.pending(state),selection)
    return DerivedCampaign(parent_sha256=approval,choice='continue',plan=grant,route_proof=proof,
                           **{k:grant[k] for k in ('checkpoint_sha256','plan_sha256','delta')})


def review(args,root,cfg,load):
    """Select one approved adapter before dispatch. No automatic route change."""
    from . import review_queue,review_supervisor
    require(not args.fixtures and args.store and args.expect_model and args.review_model
            and (cfg['intake']['dataset']=='real' or args.review_preview),
            'requires real bound model and named store')
    state=engine.operator_state(root)
    state.pop('state_sha256',None)
    store=args.store
    parent=state['plan']
    policy=parent['delivery']
    require(parent==engine.plan(cfg) and window_open(state) and store in policy['reviews']
            and routes.permitted(state,store),'blocked or consumed reserve')
    queue=review_queue.inventory(state,load(root/'market-report.json'),
                                 load(args.review_model),args.expect_model)
    tasks=routes.tasks_for(state,queue,store)
    ids=[t['listing_id'] for t in tasks]
    q=queue['queue_sha256']
    routing=policy['routes']
    funded=pool.slots(parent,state['receipts'],store,state['research110']['batches'])
    minimum=pool.control_count(parent,store)+(2 if store=='bazaar' else 1)
    if ids and funded['requests']<minimum:
        return dict(store=store,targets=ids,queue_sha256=q,network_calls=0,terminal=False,
                    remaining=funded['requests'],review_status='insufficient_shared_capacity')
    meta=dict(store=store,queue_sha256=q,targets=ids,counts=queue['counts'][store],
              excluded=routes.excluded(state,queue,store),
              funded=funded,costs=routes.estimate(funded if ids else policy['reviews'][store],store,tasks,state['receipts'],route=routing),
              owner_choices=0,approval_sha256=args.approve_plan,automatic_replay=False)
    renewal=getattr(args,'approve_control_renewal',None)
    if renewal is not None:
        require(not pool.policy(parent),'no control replay in shared scope')
        require(ids and routing['mode'] in ('system','system-ui','system-list','system-reviews') and not args.review_preview and not args.start_handoff
                and not args.host_proof and not args.host_capabilities and
                routes.amendment_for(root,parent,q,store,ids)['approval_sha256']==renewal,
                'explicit control amendment approval required')
    if args.review_preview and ids and not pool.policy(parent) and routing['mode'] in ('system','system-ui','system-list','system-reviews') and routes._paths(root,args.approve_plan,store)[0].exists():
        meta['control_spent']=True
        try:
            amendment=routes.amendment_for(root,parent,q,store,ids)
        except (ValueError,KeyError,TypeError,OSError):
            meta['amendment_available']=False
        else:
            meta.update(amendment_available=True,amendment=amendment['plan'],
                        amendment_sha256=amendment['approval_sha256'])
            adjusted=routes.available(policy['reviews'][store],store,routing)
            meta['costs']=routes.estimate(adjusted,store,tasks,state['receipts'],route=routing)
    if args.review_preview or not ids:
        return dict(meta,review_status='preview' if ids else 'no_eligible_control',
                    network_calls=0,grants_authority=False,terminal=False)
    slots=min(len(ids),routing['slots'])
    if routing.get('browser_sha256'):
        require(not args.start_handoff and not args.host_proof and not args.host_capabilities,'sealed local route')
    if args.start_handoff or args.host_proof:
        kind=routes.select(routing,True)
    else:
        signals=load(args.host_capabilities) if args.host_capabilities else {}
        kind=routes.choose(routing,signals,q,slots)
    if kind=='hold':
        return dict(meta,review_status='route_hold',reason='managed_capability_unavailable',
                    network_calls=0,market_dispatch=False)
    if kind=='handoff':
        meta.update(selected=ids[:slots],pending_capacity=ids[slots:])
        if not args.host_proof:
            ticket=routes.issue(root,parent,q,store,ids[:slots],kind)
            return dict(meta,review_status='tls_reserved',ticket=ticket,ticket_sha256=fp(ticket),
                        market_dispatch=False)
        proof,h=routes.handoff_proof(root,parent,q,store,ids[:slots],load(args.host_proof))
        choice=derive(state,queue,store,None,args.approve_plan,proof=proof,managed=h)
        current=engine.run(cfg,root,confirmed=True,approved_plan=args.approve_plan,user_choice=choice)
        return dict(meta,review_status=current['status'],checkpoint_sha256=current['checkpoint_sha256'],
                    campaign_sha256=choice['plan_sha256'],adapter='handoff',
                    next_command='market-review-progress',market_dispatch=False)
    with review_supervisor.local_browser(args.browser) as host:
        if routing.get('browser_sha256'):
            from .system_browser import binding
            require(binding(host,routing['mode'])==routing['browser_sha256'],'browser or host trust changed')
        probe=host.probe(slots,q)
        proof=routes.local_proof(host,root,parent,q,store,ids,probe,renewal)
        if not routes.origin(routing,store) and proof['measurement']['status']!='PASS':
            return dict(meta,review_status='route_hold',market_dispatch=False,
                        tls=proof['measurement'],terminal=False,latest_report_unchanged=True)
        choice=derive(state,queue,store,probe,args.approve_plan,proof=proof)
        current=engine.run(cfg,root,confirmed=True,approved_plan=args.approve_plan,user_choice=choice)
        if current['status']=='host_required':
            end=host.drain(cfg,root,approval=choice['plan_sha256'],confirmed=True)
            if end.get('materialize_at'):
                engine.materialize(root,end['materialize_at'])
            if end.get('status')=='paused':
                return dict(meta,review_status='paused',pause=end,automatic_retry=False)
    return engine.run(cfg,root)


def execute(args,load):
    root=io.checked(args.workspace)
    if args.cmd=='sani-plan':
        return prepare(args,root,load)
    if args.cmd=='sani-deliver':
        return reports.deliver(root,args,load,args.expect_receipt)
    cfg=load(args.config)
    parent=engine.plan(cfg)
    check_workspace(parent,root)
    require(args.approve_plan==parent['approval_sha256'] and args.public_access_confirmed
            and window_open({'plan':parent}), 'require unexpired exact delivery approval')
    require(reports.preflight(args)==parent['delivery']['report'],'report style changed')
    if getattr(args,'approve_control_renewal',None) is not None:
        require(args.store and args.review_model and args.expect_model,'amendment applies only to a reviewed queue')
    if getattr(args,'settle_pool',False):
        require(pool.policy(parent) and args.review_model and args.expect_model and
                not any((args.store,args.host_proof,args.host_capabilities,args.approve_control_renewal)),
                'settlement needs the latest model in a shared plan')
        s=engine.operator_state(root)
        s.pop('state_sha256',None)
        require(s['plan']==parent,'settlement scope mismatch')
        choice=pool.settle(s,root,load(root/'market-report.json'),load(args.review_model),args.expect_model)
        if choice is None:
            return dict(review_status='no_remaining_page_capacity',network_calls=0,terminal=False)
        kwargs={}
        if args.fixtures:
            require(cfg['intake']['dataset']=='synthetic','fixtures require synthetic data')
            clock=engine.FixtureClock()
            kwargs=dict(clock=clock,sleep=clock.sleep,fixture=True,
                        transport=engine.FixtureTransport(args.fixtures,clock))
        else:
            require(cfg['intake']['dataset']=='real','synthetic run needs fixtures')
        result=engine.run(cfg,root,confirmed=True,approved_plan=args.approve_plan,user_choice=choice,**kwargs)
    elif (args.review_model or args.expect_model or args.store or args.start_handoff
            or args.host_proof or args.host_capabilities or args.review_preview):
        result=review(args,root,cfg,load)
        if 'review_status' in result:
            return result
    else:
        kwargs={}
        if args.fixtures:
            require(cfg['intake']['dataset']=='synthetic','fixtures require synthetic data')
            clock=engine.FixtureClock()
            kwargs=dict(clock=clock,sleep=clock.sleep,fixture=True,
                        transport=engine.FixtureTransport(args.fixtures,clock))
        else:
            require(cfg['intake']['dataset']=='real','synthetic run needs fixtures')
        result=engine.run(cfg,root,confirmed=True,approved_plan=args.approve_plan,**kwargs)
    require(result.get('receipt_sha256'),'no final snapshot; reconcile outstanding action')
    output=reports.deliver(root,args,load,result['receipt_sha256'])
    output.update(approval_sha256=args.approve_plan,maximum=parent['delivery']['maximum'],
                  review_reserve=list(parent['delivery']['reviews']),
                  noninteractive=True, additional_owner_choices=len(result['choices']))
    from .presence import signal,present
    if 'shared_budget' in result:output['shared_budget']=result['shared_budget']
    output['presentation']=present(signal(result))
    return output
