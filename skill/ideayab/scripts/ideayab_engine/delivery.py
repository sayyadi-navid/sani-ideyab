"""One scoped decision for a run. Reuse the ordinary evidence and dispatch ledgers."""
from copy import deepcopy
from datetime import timedelta
import secrets
from . import __version__, BUILD, delivery_report as reports, secure_io as io
from . import review_campaign as rc, staged_budget as sb, research110 as engine
from .execution import require
from .models import fingerprint as fp

VERSION = 'sani-delivery/1'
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
            p.add_argument('--output',required=True,help='New prepared config outside the workspace')
            p.add_argument('--review-budget',help='Optional named-store public campaign limits')
            p.add_argument('--valid-for',type=int,default=86400,help='Seconds from preview to final permitted dispatch')
        elif name=='sani-run':
            p.add_argument('--approve-plan',required=True)
            p.add_argument('--public-access-confirmed',action='store_true',required=True)
            p.add_argument('--fixtures')
            p.add_argument('--review-model')
            p.add_argument('--expect-model')
            p.add_argument('--store',choices=('bazaar','myket'))
            p.add_argument('--browser',default='auto')
        else:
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
    require(type(d) is dict and set(d)=={'version','build','config_sha256','case','nonce','issued_at',
            'expires_at','reviews','report','eligibility','maximum'} and
            d['version']==VERSION and d['build']==[__version__,BUILD] and
            d['config_sha256']==fp({k:v for k,v in cfg.items() if k!='delivery'})
            and d['eligibility']=='verified_direct_or_substitute_in_same_case'
            and type(d['reviews']) is dict and len(d['nonce'])==32
            and 0 < (rc.instant(d['expires_at'])-rc.instant(d['issued_at'])).total_seconds() <= 604800,
            'invalid delivery scope')
    require(all(p['budget']['per_provider'].get(k,0) for k in d['reviews'])
            and d['maximum']==total(p['budget'],d['reviews']), 'budget or store drift')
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
    preview=engine.plan(cfg)
    # Reserve discovery and PDP up front. Never inflate user-specified stage limits.
    if 'budget' not in cfg:
        n=preview['budget']['requests']
        count=2*n
        cfg['budget']=dict(requests=count,seconds=count*8,wall_seconds=count*16,
            records=min(20000,count*max(40,preview['records_per_product'])),
            stages={'discovery':n,'profile':n},
            per_provider={'bazaar':n,'myket':n})
        preview=engine.plan(cfg)
    reserve=load(args.review_budget) if args.review_budget else {}
    require(type(reserve) is dict,'review budget must map stores to limits')
    at=rc.utc()
    cfg['delivery']=dict(version=VERSION,build=[__version__,BUILD],case=fp(str(root)),
        config_sha256=fp(cfg),nonce=secrets.token_hex(16),issued_at=at.isoformat(),
        expires_at=(at+timedelta(seconds=args.valid_for)).isoformat(),
        reviews=reserve,report=style, eligibility='verified_direct_or_substitute_in_same_case',
        maximum=total(preview['budget'],reserve))
    plan=engine.plan(cfg)
    io.publish(path,reports.product.encoded(cfg))
    return dict(prepared=str(path),plan=plan,approval_sha256=plan['approval_sha256'],
                maximum=plan['delivery']['maximum'],network_calls=0,grants_authority=False)


def check_child(parent, prior, choice):
    """Revalidate the derived grant on commit and every subsequent journal audit."""
    policy=parent['delivery']
    grant=choice['plan']
    sel=grant['selection']
    store,=sel['providers']
    spec=policy['reviews'][store]
    c=sel['review_campaign']
    runtime=c['runtime']
    require(prior and choice.get('user_confirmed') is None and choice['choice']=='continue'
            and choice['parent_sha256']==parent['approval_sha256']==prior[0]['approval']['plan_sha256']
            and not any(store in b['approval']['plan']['selection']['providers'] for b in prior[1:])
            and all('parent_sha256' in b['approval'] for b in prior[1:]),
            'review reserve already consumed or outside parent')
    require(sel['stages']==['reviews'] and sel['review_set'] and sel['queue_sha256']
            and not set(sel)&{'route_health','action_limits'}
            and grant['delta']==limits(store,spec) and c['listings']=='all_eligible'
            and c['actions']==(list(rc.ACTIONS) if store=='bazaar' else ['open'])
            and c['expires_at']==policy['expires_at'] and c['elapsed_seconds']==spec['wall_seconds']
            and c['session_limit']==1 and not c.get('handoff') and not runtime.get('transit')
            and not runtime['rebuild'] and not runtime['ui_recovery'] and not runtime['replan_expired']
            and runtime['host']['queue_sha256']==sel['queue_sha256']
            and runtime['host']['slots']==1 and not runtime['host']['retained'],
            'derived review authority outside approved policy')
    targets=grant['public_review_scope']['targets']
    require(targets and all(x['provider']==store and
            sel['review_set']['pages'][x['listing_id']]['role'] in ('direct','substitute')
            for x in targets),'ineligible review cohort')


def activate(s,choice,approval):
    require(s['status']=='awaiting_user' and not s['inflight'] and not s['selection']
            and s['stop_reason'] in ('approved_tranche_finished','host_tranche_finished')
            and window_open(s) and choice['parent_sha256']==approval
            and not s['blocked_providers'] and not s['unavailable_providers']
            and not any(r['status']=='interrupted_unknown' for r in s['receipts']),
            'no automatic continuation from an unresolved or stopped case')
    grant=choice['plan']
    check_child(s['plan'],s['research110']['batches'],choice)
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


def derive(state,queue,store,probe,approval):
    from . import review_queue,review_runtime
    spec=state['plan']['delivery']['reviews'][store]
    rule=rc.defaults(store)
    rule.update(expires_at=state['plan']['delivery']['expires_at'],elapsed_seconds=spec['wall_seconds'],
        runtime=dict(policy=review_runtime.VERSION,host=probe,rebuild=[],ui_recovery=False,
                     replan_expired=False,projection_seconds=1,handoff_seconds=0))
    cap=limits(store,spec)
    selection=dict(review_queue.select(queue,queue['queue_sha256']),review_campaign=rule,
        stages=['reviews'],providers=[store],requests=cap['requests'],seconds=cap['seconds'],
        records=cap['records'],wall_seconds=cap['wall_seconds'],resources=cap['resources'])
    grant=sb.proposal(state,engine.registry(state),engine.pending(state),selection)
    return DerivedCampaign(parent_sha256=approval,choice='continue',plan=grant,
                           **{k:grant[k] for k in ('checkpoint_sha256','plan_sha256','delta')})


def review(args,root,cfg,load):
    """The host judges meaning. Recompute its inventory, never accept a grant from page text."""
    from . import review_queue,review_runtime,review_supervisor
    require(not args.fixtures and cfg['intake']['dataset']=='real' and args.store
            and args.expect_model and args.review_model,'requires real bound model and named store')
    state=engine.operator_state(root)
    state.pop('state_sha256',None)
    require(state['plan']==engine.plan(cfg) and state['status']=='awaiting_user'
            and window_open(state) and not state['inflight'],'stale or pending workspace')
    require(args.store in cfg['delivery']['reviews'],'store outside delivery plan')
    require(state['stop_reason'] in ('approved_tranche_finished','host_tranche_finished')
            and not state['blocked_providers'] and not state['unavailable_providers']
            and not any(r['status']=='interrupted_unknown' for r in state['receipts'])
            and not any(args.store in b['approval']['plan']['selection']['providers']
                        for b in state['research110']['batches'][1:]), 'blocked or consumed reserve')
    queue=review_queue.inventory(state,load(root/'market-report.json'),
                                 load(args.review_model),args.expect_model)
    require(any(x['store']==args.store and x['status']=='awaiting_approval' for x in queue['rows']),
            'no verified and available targets')
    with review_supervisor.local_browser(args.browser) as host:
        probe=host.probe(1,queue['queue_sha256'])
        choice=derive(state,queue,args.store,probe,args.approve_plan)
        grant=choice['plan']
        current=engine.run(cfg,root,confirmed=True,approved_plan=args.approve_plan,user_choice=choice)
        if current['status']=='host_required':
            host.drain(cfg,root,approval=grant['plan_sha256'],confirmed=True)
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
    if args.review_model or args.expect_model or args.store:
        result=review(args,root,cfg,load)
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
    output['presentation']=present(signal(result))
    return output
