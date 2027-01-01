"""Budget what the UI actually transfers. A forecast never authorizes access."""
from collections import Counter
from math import ceil
from .models import fingerprint as fp
from .execution import require
from .public_page import clean

ACTIVE = ('more','expand')


def quantile(xs, fallback):
    return sorted(xs)[ceil(.9*len(xs))-1] if xs else fallback


def samples(history,store):
    from .review_campaign import instant
    steps=[r for r in history if r['task']['provider']==store
           and r['task'].get('page_action') in ('open',*ACTIVE)]
    good=[r for r in steps if r['status']=='ok' and not r.get('public_overflow')]
    increments=[]
    elapsed=[]
    for before,after in zip(steps,steps[1:]):
        if (before['status']==after['status']=='ok' and before.get('budget_authority',{}).get('batch_index')==after.get('budget_authority',{}).get('batch_index')
                and before.get('finished_at') and after.get('finished_at')):
            n=(instant(after['finished_at'])-instant(before['finished_at'])).total_seconds()
            if n>0:elapsed.append(n)
    for r in good:
        a=(r.get('public_window') or {}).get('reconciliation',{})
        if r['task']['page_action']=='more' and 'previous_count' in a:
            n=a['observed']-a['previous_count']
            if n>0:increments.append(n)
    rates={}
    for op in ('open','more','expand'):
        rows=[r for r in good if r['task']['page_action']==op]
        def cost(k):
            return quantile([r.get('resource_offered',{}).get(k,0) for r in rows],None)
        rates[op]=dict(samples=len(rows),
            seconds=ceil(quantile([r['seconds'] for r in rows],28 if op=='open' else 18))+2,
            receive_bytes=cost('receive_bytes'),retain_bytes=cost('retain_bytes'))
    return dict(operations=rates,step_p90=quantile(increments,None),
                wall_p90=ceil(quantile(elapsed,0)) or None)


def scenarios(cap,store,count,offsets=(),history=(),*,already_open=False):
    """Price cumulative snapshots; row volume can grow quadratically with depth."""
    data=samples(history,store)
    step=data['step_p90'] or 10
    initial=sum(max(1,x) for x in offsets) if offsets else 3*count
    rates=data['operations']
    cases=[]
    for depth in ((1,3,10,25) if store=='bazaar' else (0,)):
        opens=0 if already_open else count
        clicks=count*depth
        req=opens+clicks
        records=initial*(int(not already_open)+depth)+count*step*depth*(depth+1)//2
        engine=opens*rates['open']['seconds']+clicks*rates['more']['seconds']
        wall=max(engine,req*(data['wall_p90'] or 0))
        want=dict(requests=req,seconds=engine,wall_seconds=wall,records=records)
        if (opens==0 or rates['open']['receive_bytes']) and (not clicks or rates['more']['receive_bytes']):
            want['bytes']=max(sum(n*(rates[k][field] or 0) for n,k in [(opens,'open'),(clicks,'more')])
                              for field in ('receive_bytes','retain_bytes'))
        cases.append(dict(continuations_per_product=depth,estimated=want,
             exceeds=[k for k,v in want.items() if k in cap and cap[k]<v]))
    return dict(scenarios=cases,sample=data,initial_rows=initial,
        assumed_step=None if data['step_p90'] else step,depth_known=False,end_guaranteed=False,
        grants_authority=False,unpriced=['browser startup','final rendering','variable text size','unknown tail'])


def subject(rec):
    p=rec['pdp_validation']['parsed_profile']
    return fp([p['store'],p['package'],p['version'],p['name'],rec['pdp_observed_url'],
               rec['public_window']['description_sha256']])


def marker(rec):
    """Compare UI observations, never sessions or transport cursors across runs."""
    f=(rec.get('page_payload') or {}).get('frame')
    require(f and rec['status']=='ok' and rec['page_payload']['synthetic'] is False,'unverified anchor')
    w=rec['public_window']
    return fp([rec['task']['page_action'],f['header'][2:7],f['items'],w['state'],w.get('control')])


def anchors(prior,digest,profiles):
    """Strict new-study scope. An interrupted run cannot be replayed."""
    require(digest and prior['receipt_sha256']==digest==fp({k:v for k,v in prior.items() if k!='receipt_sha256'})
            and prior['scope']['dataset']=='real' and prior['status']=='awaiting_user'
            and prior.get('stop_reason')=='host_tranche_finished' and not prior.get('blocked_providers')
            and not prior.get('unavailable_providers') and not prior.get('inflight')
            and all(r['status'] not in ('interrupted_unknown','blocked') for r in prior['receipts']),
            'use an intact, settled, unrestricted previous report')
    result={}
    for profile in profiles:
        lid='bazaar:'+profile['package']
        require(profile['store']=='bazaar' and lid not in result,'one explicit product per anchor')
        rows=[r for r in prior['receipts'] if r['task'].get('listing_id')==lid]
        require(len(rows)>1 and rows[0]['task']['stage']=='profile'
                and profile['url']==rows[0]['pdp_observed_url']
                and rows[0]['pdp_validation']['usable'] and rows[-1]['public_window']['state'] in ACTIVE
                and all(r['status']=='ok' and not r.get('public_overflow') and
                        not r.get('public_window',{}).get('continuity_gap') for r in rows),
                'no continuous unfinished list to realign')
        chain=[]
        for a,b in zip(rows,rows[1:]):
            require(b['task']['prior_sha256']==fp(a) and b['task']['profile_attempt']==rows[0]['attempt_id']
                    and b['task']['page_action']==('open' if a is rows[0] else a['public_window']['state'])
                    and b['task']['provider']=='bazaar' and b['task']['target_url']==profile['url']
                    and (a is rows[0] or b['page_payload']['session']==a['page_payload']['session']),
                    'broken previous action chain')
            chain.append(marker(b))
        result[lid]=dict(profile=subject(rows[0]),chain=chain,count=rows[-1]['public_window']['count'])
    require(result,'provide explicit targets for a newly charged restart')
    return dict(receipt=digest,targets=result,policy='verified-prefix/1')


def alignment(anchor,root,steps):
    if not anchor:return 'new'
    if anchor['profile']!=subject(root):return 'profile_changed'
    for r,stamp in zip(steps,anchor['chain']):
        if r['status']!='ok' or r.get('public_overflow') or not r.get('page_payload',{}).get('frame'):
            return 'anchor_unavailable'
        if r['public_window'].get('continuity_gap') or stamp!=marker(r):return 'list_changed'
    return 'aligned' if len(steps)>=len(anchor['chain']) else 'checking'


def may_continue(s,root):
    prior=s['plan'].get('delivery',{}).get('resume')
    if not prior:return True
    lid=root['task']['listing_id']
    target=prior['targets'].get(lid)
    return bool(target and alignment(target,root,[r for r in s['receipts']
        if r['task'].get('listing_id')==lid and r['task'].get('page_action')]) in ('aligned','checking'))


def check_resume(policy,profiles):
    import re
    def sha(s):return type(s) is str and re.fullmatch('[0-9a-f]{64}',s)
    item=policy['resume']
    ids={'bazaar:'+p['package'] for p in profiles if p['store']=='bazaar'}
    require(policy['routes']['mode']=='system-reviews' and ids and len(ids)==len(profiles)
            and set(item)=={'receipt','targets','policy'} and item['policy']=='verified-prefix/1'
            and sha(item['receipt']) and set(item['targets'])==ids,'invalid restart scope')
    for row in item['targets'].values():
        require(set(row)=={'count','profile','chain'} and type(row['count']) is int
                and 0<=row['count']<=20000 and sha(row['profile']) and type(row['chain']) is list
                and row['chain'] and all(sha(x) for x in row['chain']),'invalid anchor chain')
    require(policy['reviews']['bazaar']['requests']>=1+sum(1+len(t['chain']) for t in item['targets'].values()),
            'allow the control, the witnessed prefix and at least one further action per product')

def summarize(history,store,previous=None):
    """Source-specific view of verified receipts. Page end and text gaps differ."""
    roots={}
    by={}
    for rec in history:
        t=rec['task']
        if t.get('provider')!=store:continue
        lid=t.get('listing_id')
        if t.get('stage') in ('profile','exploration') and rec.get('public_window'):
            roots[lid]=rec
        if t.get('page_action'):by.setdefault(lid,[]).append(rec)
    audit=[]
    for lid,root in roots.items():
        steps=by.get(lid,[])
        current=next((r for r in reversed(steps) if r.get('public_window') and r['status']=='ok'),root)
        w=current['public_window']
        flags=Counter()
        risk=any(r['status']!='ok' or r.get('public_overflow') or
                 (r.get('public_window') or {}).get('continuity_gap') for r in steps)
        anchor=(previous or {}).get('targets',{}).get(lid)
        status=alignment(anchor,root,steps)
        if status not in ('new','aligned'):risk=True
        frame=(current.get('page_payload') or {}).get('frame',{})
        controls={c[3] for c in frame.get('header',[None]*6+[[]])[6] if c[3] is not None}
        for i,item in enumerate(w.get('reconciliation',{}).get('occurrences',[])):
            if item.get('verbatim'):flags['paired']+=1
            if item['kind']=='excerpt':
                if i in controls:flags['expandable']+=1
                elif frame and frame['items'][i][-1]:flags['clipped']+=1
                else:flags['ambiguous']+=1
            if item.get('decision')=='conflict' or item['kind']=='invalid':
                flags['unusable']+=1
        end=bool(not risk and w['state']=='explicit_end' and steps and current is steps[-1]
                 and current['task']['page_action'] in ACTIVE
                 and any(r['task']['page_action']=='more' for r in steps))
        new=sum((r.get('public_window') or {}).get('last_added',0) for r in steps
                if r['status']=='ok' and not r.get('public_overflow'))
        newer=None
        if status=='aligned':
            newer=sum(r['public_window']['last_added'] for r in steps[len(anchor['chain']):]
                      if r.get('public_window') and r['status']=='ok' and not r.get('public_overflow'))
        audit.append(dict(listing_id=lid,state=w['state'],visible=w.get('count'),attempts=len(steps),
            last_outcome=(steps or [root])[-1]['status'],end=end,unresolved_chain=bool(risk),
            classification=dict(flags),new_in_run=new,alignment=status,beyond_anchor=newer,
            next_action=(w['state'] if w['state'] in ACTIVE and not risk else None),
            prior_required_steps=len(anchor['chain']) if anchor else 0))
    totals=Counter()
    for item in audit:totals.update(item['classification'])
    return dict(schema='review-depth/1',listings=audit,reasons=dict(totals),
                unresolved=sum(bool(i['unresolved_chain']) for i in audit),
                ends=sum(int(i['end']) for i in audit),grants_authority=False)


def guide(remaining,queue,history,store):
    """Recompute the next affordable range; do not extend authority."""
    caps=dict(requests=remaining['requests'],seconds=remaining['seconds'],
              wall_seconds=remaining['wall_seconds'],records=remaining['records'],
              bytes=min(remaining['resources']['receive_bytes'],remaining['resources']['retain_bytes']))
    opened=[t['offset'] for t in queue if t['page_action'] in ACTIVE]
    waiting=[t['offset'] for t in queue if t['page_action']=='open']
    return dict(remaining=caps,active=scenarios(caps,store,len(opened),opened,history,already_open=True),
                waiting=scenarios(caps,store,len(waiting),waiting,history),
                shared_ceiling=True,grants_authority=False)

def propose(n, depth, *, prior=None):
    """Size an owner-visible envelope for N candidates without buying access."""
    from .staged_budget import MAXIMUM
    from .resource_meter import MAX
    require(type(depth) is int and 1<=depth<=MAXIMUM['requests'] and n>0,
            'positive depth scenario and at least one Bazaar product required')
    recovered=list((prior or {}).get('targets',{}).values())
    actions=sum(len(t['chain']) for t in recovered) if recovered else n
    start=sum(t['count'] for t in recovered) if recovered else 3*n
    prefix=sum(len(t['chain'])*max(t['count'],1) for t in recovered) if recovered else start
    clicks=n*depth
    frames=prefix+depth*start+10*n*(depth*(depth+1)//2)
    desired=dict(requests=1+actions+clicks,seconds=15+actions*30+clicks*20,
                 wall_seconds=30+actions*60+clicks*40,records=max(100*n,ceil(1.25*frames)),
                 bytes=262144+n*8000000+max(500000*clicks,1000*frames))
    ceilings=dict(MAXIMUM,bytes=MAX['receive_bytes'])
    reserve={k:min(v,ceilings[k]) for k,v in desired.items()}
    return dict(reserve=reserve,uncapped=desired,capped=[k for k in reserve if reserve[k]!=desired[k]],
                open_or_realign=actions,candidates=n,scenario_clicks=depth,modeled_step=10,
                includes_probe=True,grants_authority=False,guaranteed_end=False)


def surfaces(receipt):
    """Inventory only visible, first-party control categories. Never resolve links."""
    from .public_page import Sections, NEXT, EXPAND
    out={}
    for r in receipt.get('receipts',[]):
        t=r['task']
        if t['stage'] not in ('profile','exploration') or t['provider'] not in ('myket','bazaar'):
            continue
        lid=t['listing_id']
        win=r.get('public_window') or {}
        audit=dict(store=t['provider'],state=win.get('state','unverified'),
                   rows=win.get('count'),buttons=0,links=0,disabled=0,expand=0,
                   unsupported=0,automatic_navigation=False)
        if win and r.get('pdp_capture') and r['status']=='ok':
            page=Sections(t['provider'],t['package'],r['pdp_capture'])
            for c in page.controls:
                if c['index'] is not None:
                    if c['label'] in EXPAND:audit['expand']+=1
                    continue
                if c['label'] in NEXT:
                    field='disabled' if c['disabled'] else 'links' if c.get('href') else 'buttons' if c['button'] else 'unsupported'
                    audit[field]+=1
                elif any(x in c['label'] for x in ('نظر','دیدگاه','review','بعدی','بیشتر')):
                    audit['unsupported']+=1
        out[lid]=audit
    return out
