"""Budget for a single visible operation, separate from tranche authority."""
from math import ceil
from .execution import require
from . import resource_meter as meter


def policy(s, targets, prices, sel, delta):
    # A bounded first estimate, recalibrated from public observations at each choice.
    requests=delta['requests']
    prior=max(int(v['seconds']) for v in prices.values())
    initial=max(t['offset'] for t in targets)
    sample=[r.get('resource_offered',{}).get('receive_bytes',0) for r in s['receipts']
            if r['task'].get('page_action') and r['task']['provider'] in prices and r['status']=='ok']
    n=s['plan']['records_per_product']
    floor=s['research18']['policy']['min_timeout']
    seconds=max(ceil(floor),min(120,prior*3))
    defaults=dict(seconds=seconds,wall_seconds=seconds,records=min(20000,max(n,2*initial,ceil(delta['records']/requests))),
                  bytes=min(8000000,max(1000000,2*max(sample,default=0),
                                       ceil(delta['resources']['receive_bytes']/requests))))
    if (s['plan'].get('delivery') or {}).get('routes',{}).get('mode')=='system-reviews':
        # Keep the old ceiling for older receipts. Explicitly bounded under one new grant.
        from . import BUILD, __version__
        if s['plan']['delivery'].get('build')==[__version__,BUILD]:
            from math import isqrt
            defaults['records']=min(delta['records'],max(defaults['records'],initial+isqrt(20*delta['records'])+10))
    explicit=sel.get('action_limits',{})
    require(isinstance(explicit,dict) and set(explicit)<=set(defaults),'unknown visible action limit')
    caps={**defaults,**explicit}
    require(all(type(x) is int and x>0 for x in caps.values())
            and floor<=caps['seconds']<=caps['wall_seconds'] and caps['bytes']<=8000000
            and caps['records']<=20000,'invalid per-action guardrail')
    return caps


def allocate(caps, rem):
    """Existing authority is an absolute ceiling in every dimension."""
    res=rem['resources']
    seconds=min(rem['seconds'],caps['seconds'],rem['wall_seconds'])
    wall=min(rem['wall_seconds'],caps['wall_seconds'])
    n=min(rem['records'],caps['records'],res['raw_rows'],res['active'],res['quarantine'])
    b=min(caps['bytes'],res['receive_bytes'],res['retain_bytes'])
    require(min(seconds,wall,n,b)>0,'empty public action budget')
    return dict(seconds=seconds,wall_seconds=wall,records=n,
                resources=dict(receive_bytes=b,retain_bytes=b,raw_rows=n,active=n,quarantine=n,cards=0))


def limits(batch):
    return ((batch['approval'].get('plan') or {}).get('public_review_scope') or {}).get('action_limits')


def check_entry(row,batch):
    cap=limits(batch)
    t=row['task']
    timing=row['timing_reservation']
    if not cap:
        require('visible_limit' not in timing and 'review_ticket' not in t,'unapproved action budget')
        return
    from .review_runtime import check_receipt
    check_receipt(row,batch)
    from .handoff import check_record
    check_record(row,batch)
    from .public_walk import allowed
    require(t.get('page_action') and allowed(batch,t),'outside reviewed action set')
    from . import review_campaign as campaign
    bound=campaign.allocate(batch,timing['remaining_at_reservation'],row['started_at'])
    if campaign.config(batch) and row.get('status')=='ok':
        campaign.check_response(batch,row,row['page_payload'])
    require(timing.get('visible_limit')==bound and row['max_seconds']==bound['seconds']
            and row['max_wall_seconds']==bound['wall_seconds'] and row['max_records']==bound['records']
            and row['max_model_seconds']==0,'action reservation drift')
    if row.get('status')=='interrupted_unknown':
        require(row.get('charged_seconds')==bound['seconds'] and row.get('seconds') is None
                and row.get('uncertainty_charged_at_reserved_max') is True,
                'unknown attempt charge drift')
    elif 'status' in row:
        require(0<=row['seconds']<=bound['seconds'] and not row['model_seconds'],
                'action exceeds reservation')

