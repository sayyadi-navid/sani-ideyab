"""Manual, due, independently authorized cohort refresh. No scheduler or prior job resume."""
from copy import deepcopy
from pathlib import Path
from datetime import datetime,timezone
from .execution import require,VERSION
from .models import fingerprint
from .intake import intake
from .claims import as_time
from . import staged_budget as sb

def derive(cfg):
    from .research110 import verify,registry,_active
    from .durable_checkpoint import DurableCheckpointStore
    route=intake(cfg['intake']);a=route['answers'];spec=cfg.get('refresh')
    require(route['status']=='ready' and isinstance(spec,dict) and
            set(spec)=={'workspace','checkpoint_sha256','due_at'} and
            set(cfg)=={'schema_version','intake','refresh','budget'},'verified prior and explicit budget required')
    home=Path(spec['workspace'])
    require(home.is_absolute() and home.resolve()==home and (home/'checkpoints/current.json').is_file()
            and not (home/'market.lock').exists(),'missing, busy or ambiguous prior')
    store=DurableCheckpointStore(home/'checkpoints')
    raw=store.load()
    require(raw['state_sha256']==spec['checkpoint_sha256'],'stale refresh checkpoint')
    prior=verify(raw)
    require(prior['status'] in ('draft_paused','narrowed_paused','awaiting_user') and prior['receipts']
            and not prior.get('inflight') and not prior['blocked_providers'] and not prior['unavailable_providers']
            and not any(x['status']=='interrupted_unknown' for x in prior['receipts'])
            and prior['plan']['execution_contract']['version']==VERSION,
            'prior is incomplete, stopped, restricted or archived')
    require(as_time(prior['updated_at'])<=as_time(spec['due_at'])<=datetime.now(timezone.utc),'refresh not due')
    require(a['reference']==prior['research_id'] and a.get('run_id') and a['run_id']!=a['reference'],
            'explicit new run and exact prior ID required')
    p=deepcopy(prior['plan']);p.pop('approval_sha256')
    p['budget_mode']='adaptive'
    scope=p['scope']
    require(set(cfg['intake'])<={'schema_version','mode','reference','run_id','dataset','refresh_target','market','platform','kind','audience','depth'}
            and cfg['intake'].get('dataset')==scope['dataset']
            and all(a[k]==scope[k] for k in ('market','kind','platform','audience','depth') if k in a),
            'refresh scope drift')
    items=[]
    for e in registry(prior):
        if not _active(prior,e):continue
        profile=e.get('profile') or {}
        items.append(dict(listing_id=e['listing_id'],store=e['provider'],package=e['package'],url=e['url'],
            previous_version=profile.get('version'),previous_profile_sha256=fingerprint(profile) if profile else None,
            previous_count=profile.get('review_count')))
    require(items,'no prior cohort')
    p.update(route=route,refresh=dict(prior_id=a['reference'],prior_checkpoint=raw['state_sha256'],
             prior_receipts=fingerprint(prior['receipts']),due_at=spec['due_at'],target=a['refresh_target'],cohort=items))
    p['scope']['mode']='refresh';p['frontier_scope']['mode']='refresh'
    if 'mode' in p['query_spec']:p['query_spec']['mode']='refresh'
    b=sb.validate_budget(cfg['budget'])
    require(b['stages']['profile' if p['native'] else 'host_profile']>0 and
            b['stages']['discovery']==b['stages']['host_discovery']==0,'refresh only the approved cohort')
    return p

def seed(s):
    from . import discovery_frontier as df
    from .research110 import _task,_freeze
    p=s['plan']
    for item in p['refresh']['cohort']:
        lid=item['listing_id'];store=item['store']
        t=_task('prior_cohort',store,family='prior_cohort',query=p['scope']['idea'],prior=p['refresh']['prior_checkpoint'])
        card={k:item[k] for k in ('package','url')}
        s['registry'][lid]=dict(listing_id=lid,provider=store,**card,market=p['scope']['market'],
            platform='android' if p['native'] else p['scope']['platform'],observations=[dict(task_id=t['id'],
            family=t['family'],query=t['query'],parent=None,rank=1,observed_at=s['created_at'],card=card)],
            profile=None,pdp_validation=None)
        df.register(s['research110']['frontier'],store,[card],t,observed_at=s['created_at'])
    _freeze(s)

def compare(s):
    rows=[]
    for item in s['plan']['refresh']['cohort']:
        e=s['registry'][item['listing_id']];profile=e.get('profile') or {}
        prev=item['previous_count'];now=profile.get('review_count')
        rows.append(dict(listing_id=e['listing_id'],before=item['previous_version'],after=profile.get('version'),
            status='observed' if profile else 'unknown',
            review_count_delta=now-prev if type(now) is int and type(prev) is int else None))
    return dict(prior_checkpoint=s['plan']['refresh']['prior_checkpoint'],cohort_size=len(rows),rows=rows,
                scheduler_authorized=False,independent_identity=False)

