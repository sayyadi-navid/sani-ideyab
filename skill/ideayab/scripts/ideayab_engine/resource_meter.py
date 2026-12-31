"""Tranche-local ingestion reservations. No transfer from a previous batch.
Bytes refer to source payload, not JSON projections, replicated logs or RSS.
Counts of unsolicited offered items are distinct from accepted expenditure.
"""
from collections import Counter
from .execution import require
from .models import canonical_json

MAX={'cards':200000,'raw_rows':20000,'active':20000,'quarantine':20000,
     'receive_bytes':512000000,'retain_bytes':512000000}
DISCOVERY=('discovery','host_discovery')
PROFILES=('profile','exploration','host_profile')


def limits(b):
    n=b['records']
    size=min(MAX['receive_bytes'],8000000*b['requests'])
    spec={'cards':min(MAX['cards'],10000*b['requests']), 'raw_rows':n, 'active':n,
          'quarantine':n, 'receive_bytes':size,'retain_bytes':size}
    config=b.get('resources',{})
    require(isinstance(config,dict) and set(config)<=set(MAX),'invalid resource dimensions')
    spec.update(config)
    require(all(type(v) is int and 0<=v<=MAX[k] for k,v in spec.items())
            and spec['active']<=n and spec['raw_rows']<=n, 'resource limit invalid')
    return spec


def remaining(s):
    batch=s['research110']['batches'][-1]
    left=batch['limits']['resources'].copy()
    for r in s['receipts'][batch['start_receipt']:]:
        if r.get('status')=='interrupted_unknown' and 'visible_limit' in r.get('timing_reservation',{}):
            for dim,count in reservation(r).items():left[dim]=max(0,left[dim]-count)
            continue
        if (r.get('status')=='interrupted_unknown' or
                r.get('resource_stop') and 'visible_limit' not in r['timing_reservation']):
            return dict.fromkeys(MAX,0)
        for dim in ('active','raw_rows','quarantine'):
            left[dim]=max(0,left[dim]-r.get('public_slots',0))
        for k,v in r.get('resource_used',{}).items():
            left[k]=max(0,left[k]-v)
    return left


def ready(rem,t):
    x=rem['resources']
    return min(x['receive_bytes'],x['retain_bytes'])>0 and (
        x['cards']>0 if t['stage'] in DISCOVERY else
        min(x['raw_rows'],x['active'],x['quarantine'] if t.get('page_action') else x['active'])>0 or t['stage']=='analysis')


def reservation(rec):
    timing=rec['timing_reservation']
    return timing.get('visible_limit',timing['remaining_at_reservation'])['resources']


def ceiling(rec):
    left=reservation(rec)
    return min(8000000,left['receive_bytes'],left['retain_bytes'])


def receive(rec,body,wire=None):
    size=len((body if isinstance(body,str) else canonical_json(body)).encode('utf-8'))
    amount=wire if type(wire) is int and wire>=0 else size
    rec['resource_offered']=dict(receive_bytes=amount,retain_bytes=size)
    rec['resource_used']=dict(receive_bytes=min(ceiling(rec),amount))
    if max(amount,size)>ceiling(rec):
        kind='retain_bytes' if reservation(rec)['retain_bytes']<min(reservation(rec)['receive_bytes'],8000000) else 'receive_bytes'
        stop(rec,kind)
        return False
    if rec.get('reason')=='size_limit':
        return stop(rec,'receive_bytes')
    rec['resource_used']['retain_bytes']=size
    return True


def stop(rec,which):
    if rec.get('status') in ('blocked','interrupted_unknown'):
        rec['withheld_page']=dict(reason=which)
        return False
    rec.update(status='record_ceiling',reason='withheld_'+which+'_request_charged',
               withheld_page=dict(count=rec['resource_offered'].get(which),reason=which))
    return False


def fit(rec,kind,n):
    left=reservation(rec)[kind]
    rec['resource_offered'][kind]=n
    rec['resource_used'][kind]=min(n,left)
    return n<=left or stop(rec,kind)


def capacity(rec,n):
    if not fit(rec,'raw_rows',n):
        return False
    return n<=reservation(rec)['active'] or stop(rec,'active')


def finish(rec,rows):
    met=rec.setdefault('resource_used',{})
    met['active']=rows   # slots spent, never returned by narrowing/dedupe
    require(rows<=reservation(rec)['active'], 'active observation ceiling')
    if rec['status']!='ok' and rec.get('resource_offered'):
        count=rec['resource_offered'].get('raw_rows',0)
        met['quarantine']=min(count,reservation(rec)['quarantine'])
        if count>met['quarantine']:
            rec['quarantine_overflow_digest_only']=True
            rec.pop('pdp_capture',None)
            rec.pop('review_source',None)
            rec.pop('rejected_source',None)
    if rec.get('public_window') and rec['status']=='ok':
        # Keep room for every raw text, conservatively reserving both possible
        # outcomes. A later result must never evict an earlier observation.
        wanted=rec['received_records'] if rec['task'].get('page_action') else rec['public_window']['count']
        cap=rec['timing_reservation']['remaining_at_reservation']['records']-rows
        for dim in ('active','raw_rows','quarantine'):
            cap=min(cap,reservation(rec)[dim]-met.get(dim,0))
        rec['public_slots']=max(0,min(wanted,cap))
        if rec['public_slots']<wanted:
            rec.update(resource_stop=True,public_overflow=wanted-rec['public_slots'])
    if rec['status']=='record_ceiling':
        rec['resource_stop']=True
    if rec.get('rejected_source') and not met.get('quarantine'):
        rec.pop('rejected_source')


def statement(batches,receipts,active):
    totals=Counter()
    offered=Counter()
    routes={}
    for index,batch in enumerate(batches):
        end=batches[index+1]['start_receipt'] if index+1<len(batches) else len(receipts)
        left=batch['limits']['resources'].copy()
        for rec in receipts[batch['start_receipt']:end]:
            require(left==rec['timing_reservation']['remaining_at_reservation']['resources'],'resource reservation drift')
            if 'visible_limit' in rec['timing_reservation']:
                from .review_limits import check_entry
                check_entry(rec,batch)
            t=rec['task']
            route=routes.setdefault(t['provider']+'/'+t['stage'],Counter())
            route.update(requests=1,retries=int(rec['attempt_number']>1))
            used=rec.get('resource_used',{})
            if rec['status']=='interrupted_unknown':
                used=reservation(rec).copy()
            else:
                require(used.get('active')==len(rec.get('evidence_bindings',[])),
                        'observation slot drift')
            for k,v in used.items():
                require(k in left and type(v) is int and 0<=v<=min(left[k],reservation(rec)[k]), 'resource overrun')
                left[k]-=v
            if rec.get('public_slots') is not None:
                w=rec['public_window']
                n=rec['received_records'] if t.get('page_action') else w['count']
                cap=rec['timing_reservation']['remaining_at_reservation']['records']-used.get('active',0)
                reserved=max(0,min(n,cap,*(reservation(rec)[d]-used.get(d,0) for d in ('active','raw_rows','quarantine'))))
                require(rec['public_slots']==reserved and n-reserved==rec.get('public_overflow',0),'public row reservation drift')
                for dim in ('active','raw_rows','quarantine'):left[dim]-=reserved
                totals['public_slots']+=reserved
                route['public_slots']+=reserved
            totals.update(used)
            route.update(used)
            offered.update(rec.get('resource_offered',{}))
    extra={}
    if any('visible_limit' in r.get('timing_reservation',{}) for r in receipts):
        extra['unknown_by_action']=[dict(attempt_id=r['attempt_id'],charged=reservation(r),
            basis='action' if 'visible_limit' in r['timing_reservation'] else 'legacy_remainder')
            for r in receipts if r['status']=='interrupted_unknown']
    return dict(schema='meter/1',**extra,offered=dict(offered),charged=dict(totals),by_route=routes,
                active_now=active,unknown_reserves_remainder=not bool(extra),
                byte_unit='source body or canonical host attestation, excludes local projections and journal',
                inactive_wait_seconds=None,grants_authority=False)
