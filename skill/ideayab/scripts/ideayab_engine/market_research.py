"""Versioned bounded market research. Native read-only adapters; explicit host handoff.

No LLM or market census is implied by lexical routing. All network work is
checkpointed before dispatch; incomplete coverage can never authorize BUILD.
"""
from . import secure_io as sio
from collections import Counter, defaultdict
from functools import lru_cache
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from evidence import normalize_ingest_date, validate, key as evidence_key
from . import adapters, competitors, comprehensive, research_policy as rp, workload as wl
from .intake import intake
from .models import Job, fingerprint
from .transport import request_once, Result
from .workflow import emit, atomic_text

SCHEMA = 'market-research-1.7-v1'
SCHEMA18 = 'market-research-1.8-v1'
SCHEMA19 = wl.SCHEMA

def _schema(s):return s['schema_version']
STORES = ('bazaar', 'myket')
DIRECT_STAGES = ('discovery', 'profile', 'exploration', 'review', 'critical', 'counter', 'identity')
HOST_STAGES = ('host_discovery','host_profile','host_review','host_critical','host_counter','host_identity')
STAGES = DIRECT_STAGES + HOST_STAGES
PROVIDERS = STORES + ('host',)
# Safety ceilings are not coverage targets or promises. All budgets are additive.
MAX_REQUESTS, MAX_SECONDS, MAX_RECORDS = 2400, 14400, 20000
STAGE_NAMES = {'discovery':'کشف','profile':'صفحه محصول','exploration':'اکتشاف','review':'نظرات',
               'critical':'کار تصمیم‌ساز','counter':'ضدشاهد','identity':'هویت'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def bounded(n, high, low=0):
    return type(n) is int and low <= n <= high


def _seal(s):
    return {**s, 'state_sha256': fingerprint(s)}


def verify(s):
    if s.get('schema_version') == 'market-research-1.10-v1':
        from .research110 import verify as verify110
        return verify110(s)
    require(isinstance(s, dict) and s.get('schema_version') in (SCHEMA,SCHEMA18,SCHEMA19) and
            s.get('state_sha256') == fingerprint({k:v for k,v in s.items() if k != 'state_sha256'}),
            'market checkpoint/receipt binding mismatch')
    return deepcopy({k:v for k,v in s.items() if k != 'state_sha256'})


def _budget(b):
    require(isinstance(b,dict) and set(b)=={'requests','seconds','records','per_provider','stages'},'complete market budget required')
    require(bounded(b['requests'],MAX_REQUESTS,1) and bounded(b['seconds'],MAX_SECONDS,1) and
            bounded(b['records'],MAX_RECORDS,1),'budget exceeds safety ceiling')
    b=deepcopy(b)
    require(isinstance(b['per_provider'],dict) and set(STORES)<=set(b['per_provider'])<=set(PROVIDERS) and
            all(bounded(x,MAX_REQUESTS) for x in b['per_provider'].values()),'per-provider caps required')
    b['per_provider'].setdefault('host',0)
    require(isinstance(b['stages'],dict) and set(DIRECT_STAGES)<=set(b['stages'])<=set(STAGES) and
            all(bounded(x,MAX_REQUESTS) for x in b['stages'].values()),'separate stage caps required')
    for k in HOST_STAGES:b['stages'].setdefault(k,0)
    require(sum(b['stages'].values())<=b['requests'],'sum of stage caps must fit total requests')
    return deepcopy(b)


def default_budget(depth):
    n={'quick':1,'comprehensive':3,'specialist':6}[depth]
    stages=dict(zip(STAGES,[8*n,8*n,2*n,12*n,4*n,2*n,2*n,2*n,2*n,2*n,2*n,2*n,2*n]))
    total=sum(stages.values())
    return {'requests':total,'seconds':min(3600,300*n),'records':200*n,
            'per_provider':{**dict.fromkeys(STORES,(sum(stages[k] for k in DIRECT_STAGES)+1)//2),'host':sum(stages[k] for k in HOST_STAGES)},'stages':stages}


def plan(cfg):
    if isinstance(cfg, dict) and cfg.get('schema_version') == 5:
        from .research110 import plan as plan110
        return plan110(cfg)
    require(isinstance(cfg,dict) and cfg.get('schema_version') in (2,3,4),'market config schema_version=2, 3 or 4 required')
    require(isinstance(cfg.get('intake'),dict),'intake required')
    answers=intake({**cfg['intake'],'use_defaults':cfg['intake'].get('use_defaults',True)})
    a=answers['answers']; depth=a.get('depth') or 'comprehensive'
    b=_budget(cfg.get('budget',default_budget(depth)))
    spec=deepcopy(cfg.get('query_plan',{})); require(isinstance(spec,dict),'query plan required')
    idea=spec.get('idea') or (a.get('idea') or a.get('scope') or '')[:180]
    spec['idea']=idea
    native=answers['status']=='ready' and a.get('mode') in ('feasibility','discovery') and a.get('market')=='IR' and a.get('platform') in ('android','mixed')
    # Explicit scope and per-family query sequences. No invented synonyms.
    tasks=[]; seen=set()
    families=(('category','category_terms'),('synonym','synonyms'),('english','english_queries'),
              ('job','jobs'),('audience','audience_queries'),('feature','feature_queries'),
              ('adjacent','adjacent'),('substitute','alternative_queries'),('new','new_product_queries'),('spelling','spelling_queries'))
    groups={'idea':[idea]} if idea else {}
    for family,k in families:
        v=spec.get(k,[]);require(isinstance(v,list) and len(v)<=100,'bounded query family required')
        if v: groups[family]=v
    maxq=max((len(v) for v in groups.values()),default=0)
    for i in range(maxq):
        for f,terms in groups.items():
            if i>=len(terms):continue
            q=terms[i];require(isinstance(q,str) and 0<len(q.strip())<=200,'invalid query')
            sig=competitors.normalize(q);require(bool(sig),'empty normalized query')
            if sig in seen:continue
            seen.add(sig);tasks.append({'query':q.strip(),'family':f,'stage':'discovery','target_job_id':None})
    critical=comprehensive._critical_tasks(cfg)
    for t in critical:
        stage={'capability':'critical','counter':'counter','identity':'identity'}[t['purpose']]
        tasks.append({**t,'stage':stage})
    # Explicit local coverage targets chosen by host for this scope. Default
    # provisional targets scale with declared scope width, never a global market claim.
    floors=cfg.get('coverage_floor')
    if floors is None:
        width=max(1,len(spec.get('jobs',[])))
        floors={'families':min(4,max(2,len(groups))), 'direct_products':max(2,min(12,width*2)),
                'review_products':max(2,min(8,width)), 'stars':[1,2,3,4,5],
                'profile_ratio':0.6,'normalized_date_ratio':0.5,'required_strata':['exploratory'],
                'basis':'provisional scope-width heuristic; host should set a justified scope-specific floor'}
    require(isinstance(floors,dict) and set(floors)=={'families','direct_products','review_products','stars','profile_ratio','normalized_date_ratio','required_strata','basis'},'complete coverage floor required')
    require(all(bounded(floors[k],MAX_REQUESTS,1) for k in ('families','direct_products','review_products')),'invalid coverage floor counts')
    require(all(type(floors[k]) in (float,int) and 0<=floors[k]<=1 for k in ('profile_ratio','normalized_date_ratio')),'invalid coverage ratio')
    require(isinstance(floors['stars'],list) and len(set(floors['stars']))==len(floors['stars']) and all(bounded(x,5,1) for x in floors['stars']),'invalid star strata')
    require(isinstance(floors['required_strata'],list) and set(floors['required_strata'])<= {'exploratory','adjacent','substitute','recent','established','niche'},'invalid product strata')
    require(isinstance(floors['basis'],str) and bool(floors['basis'].strip()),'coverage floor rationale required')
    page_limit=cfg.get('pages_per_query',2); review_pages=cfg.get('review_pages',3); per_product=cfg.get('records_per_product',40)
    require(bounded(page_limit,4,1) and bounded(review_pages,5,1) and bounded(per_product,100,1),'invalid page or record limit')
    # Required job/query coverage stays pending if host cannot supply scope terms.
    p={'schema_version':SCHEMA19 if cfg['schema_version']==4 else SCHEMA18 if cfg['schema_version']==3 else SCHEMA,'route':answers,'scope':{'idea':idea,'audience':a.get('audience'),'market':a.get('market'),
            'kind':a.get('kind'),'platform':a.get('platform'),'mode':a.get('mode'),'depth':depth,'dataset':a.get('dataset','real'),
            'objective':a.get('objective'),'exclusions':a.get('exclusions',[]),'jobs':spec.get('jobs',[]),
            'languages':cfg.get('languages',['fa','en']),'buyer':cfg.get('buyer'),'freshness':cfg.get('freshness')},
            'query_spec':spec,'queries':tasks,'critical_jobs':deepcopy(cfg.get('critical_jobs',[])), 'native':native,
            'budget':b,'coverage_floor':deepcopy(floors),'pages_per_query':page_limit,'review_pages':review_pages,
            'records_per_product':per_product,'host_required':['publisher_identity','semantic_relevance','counterevidence']+(['ios'] if a.get('platform')=='mixed' else []),
            'safety':'one logical HTTP attempt per task; direct route disables redirects; no automatic retry; socket timeout not a hard wall clock' }
    if cfg['schema_version']==4:
        # Fresh flow uses scope-derived initial envelope unless an explicit
        # envelope is provided. Locked benchmarking requires exact caps.
        if 'budget' not in cfg:
            reserve=cfg.get('research_policy',{}).get('retry_reserve',min(100,max(1,(len(tasks)*2+floors['direct_products']*2+floors['review_products'])//10)) if native else 0)
            require(bounded(reserve,100),'invalid retry reserve')
            p['budget']=_budget(wl.initial_envelope(p,reserve))
            policy_cfg={**cfg,'research_policy':{**cfg.get('research_policy',{}),'retry_reserve':reserve}}
        else:policy_cfg=cfg
        p['workload_policy']=wl.initial_policy(cfg,p)
    if cfg['schema_version'] in (3,4):
        p['policy']=rp.configure(policy_cfg if cfg['schema_version']==4 else cfg,p);p['safety']='bounded retry, circuit and consent; no redirects; dynamic socket timeout, not a hard wall clock'
    if cfg['schema_version']==4:p['approval_sha256']=fingerprint(p)
    return p


def _task(stage,provider,**kwargs):
    core={'stage':stage,'provider':provider,**kwargs}
    return {**core,'id':fingerprint(core)[:32]}


def start(cfg):
    if cfg.get('schema_version') == 5:
        from .research110 import start as start110
        return start110(cfg)
    p=plan(cfg)
    rid=p['route']['answers'].get('run_id') or 'market-'+fingerprint(p)[:16]
    state={'schema_version':p['schema_version'],'research_id':rid,'config_sha256':fingerprint(cfg),'plan':p,
            'budget':deepcopy(p['budget']),'receipts':[],'registry':{},'raw_rows':[],'choices':[],
            'elapsed_seconds':0.0,'blocked_providers':[],'unavailable_providers':[], 'inflight':None,
            'status':'running','stop_reason':None,'selection':None,'events':[],'review_exhausted':[],
            'query_exhausted':[], 'host_observations':[], 'created_at':competitors.now()}
    if p['schema_version'] in (SCHEMA18,SCHEMA19):state['research18']=rp.initial(p['policy'])
    if p['schema_version']==SCHEMA19:state['research19']=wl.initial(p['workload_policy'])
    return state


def _active(s, entry):
    return s['selection'] is None or entry['package'] in s['selection']['packages']


@lru_cache(maxsize=8192)
def _cached_relevance(card_json, spec_json, kind, is_profile):
    card=json.loads(card_json);spec=json.loads(spec_json)
    return comprehensive.relevance({} if is_profile else card,spec,kind,listing=card if is_profile else None)


def _rank(entry, spec, kind, use_cache=False):
    spec_json=json.dumps(spec,ensure_ascii=False,sort_keys=True) if use_cache else None
    if entry.get('profile'):
        r=_cached_relevance(json.dumps(entry['profile'],ensure_ascii=False,sort_keys=True),spec_json,kind,True) if use_cache else comprehensive.relevance({},spec,kind,listing=entry['profile'])
    else:
        if use_cache:
            # Repeated query hits keep their provenance but need not be reclassified.
            unique=dict.fromkeys(json.dumps(o['card'],ensure_ascii=False,sort_keys=True) for o in entry['observations'])
            rs=[_cached_relevance(card,spec_json,kind,False) for card in unique]
        else:rs=[comprehensive.relevance(o['card'],spec,kind) for o in entry['observations']]
        r=max(rs,key=lambda x:(x['pool']=='direct_candidate',x['score'],x['pool']=='alternative'))
        if all(x['pool']=='excluded' for x in rs):r=rs[0]
    pool=r['pool']
    role={'direct_candidate':'direct_candidate','alternative':'substitute_candidate' if r['reason']=='explicit_substitute_signal' else 'adjacent_candidate','exploration':'uncertain','excluded':'unrelated_candidate'}[pool]
    return {**r,'role':role,'identity_status':'unverified','semantic_status':'unverified'}


def _registry(s):
    if s.get('schema_version') == 'market-research-1.10-v1':
        from .research110 import registry
        return registry(s)
    spec=s['plan']['query_spec']; kind=s['plan']['scope']['kind']; out=[]
    for e in s['registry'].values():
        r=_rank(e,spec,kind,rp.active(s))
        if wl.active(s):r=wl.safe_rank(e,r)
        out.append({**e,'assessment':r})
    return sorted(out,key=lambda e:(-e['assessment']['score'],e['provider'],e['package']))


def _normalize_rows(s):
    """Non-destructive raw/derived separation. Dedup before bounded sampling.
    Select round-robin across product scopes and available rating strata.
    Different product scopes are not independently verified people/products.
    """
    raw=s['raw_rows']; entries=[]; valid_rows=[]; ids=set(); text_scopes=set()
    listings={(x['provider'],x['package']):x for x in _registry(s)}
    stats=defaultdict(Counter); text_products=defaultdict(set); source_order={}
    for i,item in enumerate(raw):
        r=item['row']; n=normalize_ingest_date(r); provider=r.get('source'); scope=r.get('scope'); kind=r.get('kind')
        st=stats[(provider,scope)];st['raw']+=1
        listing=listings.get((provider,scope)); text=competitors.normalize(str(r.get('text','')))
        textkey=(r.get('market'),r.get('dataset'),scope,kind,text)
        eid=(r.get('market'),r.get('dataset'),r.get('evidence_id'))
        status='eligible'
        if validate(n) or n['market']!=s['plan']['scope']['market'] or n['dataset']!=s['plan']['scope']['dataset']:status='invalid_or_cross_market'
        elif s['selection'] and scope not in s['selection']['packages']:status='out_of_narrowed_scope'
        elif listing and listing['assessment']['pool']=='excluded':status='scope_conflict'
        elif rp.active(s) and kind=='review' and listing and (not listing.get('profile') or listing['assessment']['pool']!='direct_candidate'):status='scope_not_direct_profiled'
        elif eid in ids or evidence_key(n) in ids:status='duplicate_id'
        elif textkey in text_scopes:status='duplicate_text_same_product'
        elif kind=='review' and not text:status='empty_text'
        if status=='eligible':
            ids.add(eid);ids.add(evidence_key(n));text_scopes.add(textkey);valid_rows.append((i,n,text))
            if kind=='review':text_products[text].add(scope)
        entries.append({'raw_sha256':item['row_sha256'],'receipt_id':item['receipt_id'],'evidence_id':r.get('evidence_id'),'status':status,'derived_sha256':None})
        source_order[i]=(provider,scope)
    # Per-product strata across all store listings; retain source and original order in export.
    # No claim of representative random sampling. Prefer unrepresented rating/source strata.
    buckets=defaultdict(lambda:defaultdict(list)); selected=set(); review_limit=s['budget']['records']; per_product=s['plan']['records_per_product']
    # 1.8 applies the cap to the entire retained ledger, including declarations and host leads.
    # Raw observations remain immutable even when a single returned page spills the cap.
    nonreview_limit=s['budget']['records'] if rp.active(s) else len(valid_rows)
    for i,r,text in valid_rows:
        if r['kind']!='review':
            if len(selected)<nonreview_limit:selected.add(i)
        else:buckets[r['scope']][(str(r.get('stars') or 'unknown'),r['source'])].append(i)
    if rp.active(s):review_limit=max(0,review_limit-len(selected))
    order=list(buckets); counts=Counter(); stars=Counter(); total=0
    while total<review_limit:
        moved=False
        for pkg in order:
            if total>=review_limit:break
            if counts[pkg]>=per_product:continue
            available=[k for k,indices in buckets[pkg].items() if indices]
            if not available:continue
            k=min(available,key=lambda x:(stars[x[0]],len(buckets[pkg][x]),x)); i=buckets[pkg][k].pop(0)
            selected.add(i);counts[pkg]+=1;stars[k[0]]+=1;total+=1;moved=True
        if not moved:break
    keep=[];global_text=set()
    for i,r,text in valid_rows:
        e=entries[i]
        if i in selected:
            e['status']='retained';e['derived_sha256']=fingerprint(r);keep.append(r)
            if r['kind']=='review':
                global_text.add(text)
                if len(text_products[text])>1:e['possible_cross_product_repost']=True
        else:e['status']='product_sample_cap' if counts[r['scope']]>=per_product else 'record_budget'
    for i,e in enumerate(entries):stats[source_order[i]][e['status']]+=1
    return keep,{'raw_count':len(raw),'retained_count':len(keep),'dispositions':entries,
                 'distinct_review_texts':len(global_text),'independent_authors':None,
                 'possible_cross_product_reposts':sum(len(p)>1 for p in text_products.values()),
                 'sampling_method':'round-robin product scopes then available rating/source strata; not population sampling',
                 'per_scope':[{'provider':k[0],'scope':k[1],**dict(v)} for k,v in sorted(stats.items(),key=lambda x:str(x[0]))]}


def _stage_used(s,stage):return sum(r['task']['stage']==stage for r in s['receipts'])
def _provider_used(s,p):return sum(r['task']['provider']==p for r in s['receipts'])
def _used(s):return rp.completed(s)


def _query_tasks(s):
    # Breadth: all first pages across providers/families before more pages.
    p=s['plan']; done=_used(s); result=[]
    if s['selection'] is not None:return [] # narrowing uses selected existing candidates only
    for page in range(p['pages_per_query']):
        for q in p['queries']:
            for store in STORES:
                if page and (store=='bazaar' or q['stage']!='discovery'):continue
                if page and not any(r['task'].get('query')==q['query'] and r['task']['provider']==store and r['task'].get('page')==page-1 and r.get('new_listings',0)>0 for r in s['receipts']):continue
                t=_task(q['stage'],store,query=q['query'],family=q['family'],target_job_id=q.get('target_job_id'),page=page)
                if t['id'] not in done:result.append(t)
    return result


def _profile_tasks(s, entries):
    done=_used(s);out=[]
    if wl.active(s):
        if s['research18']['sample'] is None:return []
        sample=rp.selected_profiles(s); used_lanes={(r['task']['provider'],r['task'].get('package')):r['task']['stage'] for r in s['receipts'] if r['task']['stage'] in ('profile','exploration')}
        for lane in ('profile','exploration'):
            queues={p:[] for p in STORES}
            for e in entries:
                if not _active(s,e) or e.get('profile') or e['assessment']['pool']=='excluded':continue
                chosen=sample.get(e['listing_id'],{}).get('lane') or used_lanes.get((e['provider'],e['package'])) or ('profile' if e['assessment']['pool']=='direct_candidate' else 'exploration')
                if chosen==lane:queues[e['provider']].append(e)
            for q in queues.values():
                q.sort(key=lambda e:(e['listing_id'] not in sample,-e['assessment']['score'],len(e['observations']) if lane=='exploration' else 0,e['listing_id']))
            for i in range(max(map(len,queues.values()),default=0)):
                for p in STORES:
                    if i<len(queues[p]):
                        t=_task(lane,p,package=queues[p][i]['package'])
                        if t['id'] not in done:out.append(t)
        return out
    # Direct PDP + separate unknown/alternative exploration. Profile all within budget,
    # not a fixed number of products. Unknown brands can be verified by PDP.
    for stage,pools in [('profile',{'direct_candidate'}),('exploration',{'exploration','alternative'})]:
        if rp.active(s) and s['research18']['sample'] is None:continue
        queues={p:[e for e in entries if e['provider']==p and _active(s,e) and not e.get('profile') and e['assessment']['pool'] in pools] for p in STORES}
        if rp.active(s):
            sample=rp.selected_profiles(s)
            # Frozen lane remains even if later search yields changed lexical ranking.
            queues={p:[e for e in entries if e['provider']==p and _active(s,e) and not e.get('profile') and sample.get(e['listing_id'],{}).get('lane')==stage] for p in STORES}
        if stage=='exploration':
            for q in queues.values():q.sort(key=lambda e:(e['assessment']['pool']!='exploration',len(e['observations']),-e['assessment']['score'],e['package']))
        for i in range(max(map(len,queues.values()),default=0)):
            for p in STORES:
                if i>=len(queues[p]):continue
                t=_task(stage,p,package=queues[p][i]['package'])
                if t['id'] not in done:out.append(t)
    return out


def _review_tasks(s, entries):
    done=_used(s);out=[]
    # Review pages round-robin across product scopes and stores, one scope can
    # never exhaust the record allowance for a whole cohort.
    counts=Counter(x['row']['scope'] for x in s['raw_rows'] if x['row']['kind']=='review')
    # Raw page can contain more than retained cap; no further pages once cap reached.
    grouped={p:[e for e in entries if e['provider']==p and _active(s,e) and e.get('profile') and e['assessment']['pool']=='direct_candidate'] for p in STORES}
    for page in range(1,s['plan']['review_pages']+1):
        for i in range(max(map(len,grouped.values()),default=0)):
            for p in STORES:
                if i>=len(grouped[p]) or (p=='myket' and page>1):continue
                pkg=grouped[p][i]['package']
                if page>1 and counts[pkg]>=s['plan']['records_per_product']:continue
                t=_task('review',p,package=pkg,page=page)
                if t['id'] in done:continue
                if page>1 and not any(r['task']['stage']=='review' and r['task'].get('package')==pkg and r['task']['provider']==p and r['task'].get('page')==page-1 and r.get('received_records',0)>0 and r.get('new_review_texts',0)>0 for r in s['receipts']):continue
                out.append(t)
    return out


def coverage(s):
    if s.get('schema_version') == 'market-research-1.10-v1':
        from .research110 import coverage as coverage110
        return coverage110(s)
    entries=_registry(s); retained, disp=_normalize_rows(s); active=[e for e in entries if _active(s,e)]
    direct=[e for e in active if e.get('profile') and e['assessment']['pool']=='direct_candidate']; packages={e['package'] for e in direct}
    reviews=[r for r in retained if r['kind']=='review']; reviewed={r['scope'] for r in reviews if r['scope'] in packages and r['source'] in STORES}
    stars=Counter(str(r.get('stars') or 'unknown') for r in reviews); providers=Counter(r['source'] for r in reviews)
    families={r['task']['family'] for r in s['receipts'] if r['task']['stage']=='discovery' and r['status']=='ok' and r.get('returned_cards',0)>0}
    possible=[e for e in active if e['assessment']['pool']!='excluded']; profiled=sum(bool(e.get('profile')) for e in possible)
    ratios=profiled/len(possible) if possible else 0
    dated=sum(bool(r.get('published_at')) for r in reviews); date_ratio=dated/len(reviews) if reviews else 0
    strata=Counter()
    for e in active:
        if not e.get('profile'):continue
        if e.get('profile_lane')=='exploration':strata['exploratory']+=1
        if e['assessment']['role']=='substitute_candidate':strata['substitute']+=1
        if e['assessment']['role']=='adjacent_candidate':strata['adjacent']+=1
        l=e['profile'];count=l.get('rating_count')
        if count is not None:
            # Raw public signals only, not market power. Within sample ranks below.
            same=[x['profile'].get('rating_count') for x in active if x['provider']==e['provider'] and x.get('profile') and x['profile'].get('rating_count') is not None]
            if len(same)>=3 and count==min(same):strata['niche']+=1
            if len(same)>=3 and count==max(same):strata['established']+=1
        try:
            observed=datetime.fromisoformat(l['observed_at'].replace('Z','+00:00')).date();updated=datetime.fromisoformat((l.get('updated_at') or '').replace('Z','+00:00')).date()
            if 0<=(observed-updated).days<=90:strata['recent']+=1
        except (ValueError,TypeError,AttributeError):pass
    f=s['plan']['coverage_floor']; gaps=[]
    def gap(code,actual,target):gaps.append({'code':code,'actual':actual,'target':target})
    if len(families)<f['families']:gap('query_families',len(families),f['families'])
    if len(packages)<f['direct_products']:gap('direct_candidate_product_scopes',len(packages),f['direct_products'])
    if len(reviewed)<f['review_products']:gap('review_product_scopes',len(reviewed),f['review_products'])
    sample_metrics=None
    if rp.active(s):
        sample_metrics=rp.sample_coverage(s,entries,active)
        if not sample_metrics['initial_plan_feasible']:gap('initial_plan_infeasible',sample_metrics['infeasible_reasons'],'revise scope or approve phase')
        if not sample_metrics['sample_frozen'] or sample_metrics['selected_ratio']<f['profile_ratio']:gap('profile_sample_coverage',sample_metrics['selected_ratio'],f['profile_ratio'])
        # A narrow or failed discovery cannot silently pass a tiny sample.
        if sample_metrics['selected_denominator']<f['direct_products']:gap('selected_sample_below_product_floor',sample_metrics['selected_denominator'],f['direct_products'])
    elif ratios<f['profile_ratio']:gap('profile_coverage',ratios,f['profile_ratio'])
    if date_ratio<f['normalized_date_ratio']:gap('normalized_dates',date_ratio,f['normalized_date_ratio'])
    for star in f['stars']:
        if not stars[str(star)]:gap('star_'+str(star),0,1)
    for v in f['required_strata']:
        if not strata[v]:gap('stratum_'+v,0,1)
    for p in STORES:
        if s['plan']['native'] and not providers[p]:gap('direct_reviews_'+p,0,1)
    for j in s['plan']['critical_jobs']:
        for stage in ('critical','counter','identity'):
            if not any(r['task']['stage']==stage and r['task'].get('target_job_id')==j['id'] and r['status']=='ok' for r in s['receipts']):gap(stage+'_search:'+j['id'],0,1)
        # Search hits never resolve a semantic cell.
        gap('critical_job_adjudication:'+j['id'],0,1)
    if not s['plan']['critical_jobs']:gap('critical_job_plan',0,1)
    structural_gaps=[deepcopy(g) for g in gaps if not g['code'].startswith('critical_job_adjudication:')]
    for reason in s['plan']['host_required']:gap('host_'+reason,0,1)
    if s['selection']:gap('narrowed_scope_requires_reassessment',0,1)
    # Semantic admission intentionally never inferred from lexical routing or counts.
    profiles=[e['profile'] for e in active if e.get('profile')]
    result={'schema_version':_schema(s),'gate_status':'PARTIAL' if retained else 'BLOCKED','sample_floor_status':'PASS' if not structural_gaps else 'PARTIAL',
            'floor':f,'gaps':gaps,'structural_gaps':structural_gaps,'families_observed':sorted(families),
            'raw_candidate_observations':sum(len(e['observations']) for e in active),'unique_listings':len(active),
            'unique_package_candidates':len({e['package'] for e in active}),'profiled_listings':len(profiles),
            'eligible_profiles':len(possible),'profile_ratio':ratios,'direct_candidate_products':len(packages),
            'review_product_scopes':len(reviewed),'review_rows':len(reviews),'review_stars':dict(stars),'review_providers':dict(providers),
            'normalized_dates':dated,'date_denominator':len(reviews),'versions_known':sum(bool(r.get('version')) for r in reviews),
            'strata':dict(strata),'identity':comprehensive.product_groups(profiles),'candidate_roles':dict(Counter(e['assessment']['role'] for e in active)),
            'raw_and_retained':disp,'evidence_sha256':fingerprint(retained),'analysis_admission':'draft_only',
            'market_representative':False,'implementation_authorized':False,'rows':retained}
    if rp.active(s):result['sample_plan']=sample_metrics
    if wl.active(s):
        rows=wl.dispositions(s,entries); metrics=wl.disposition_metrics(s,rows)
        result['listing_dispositions']=metrics
        if s['research19']['policy']['coverage_target']=='all_eligible_listings' and metrics['actionable_or_blocked_uninspected_in_scope']:
            extra={'code':'eligible_listing_disposition_gap','actual':metrics['actionable_or_blocked_uninspected_in_scope'],'target':0,'reason':'pending/unavailable listings are not profiled; do not shrink denominator'}
            result['gaps'].append(extra);result['structural_gaps'].append(deepcopy(extra))
        result['full_coverage_floor_status']='PASS' if metrics['all_eligible_profiled_or_validly_screened'] else 'PARTIAL'
    return result


def _can(s,t,elapsed):
    b=s['budget'];p=t['provider']
    if not rp.route_eligible(s,t,elapsed):return False
    if rp.active(s) and len(s['raw_rows'])>=b['records']:return False
    if t['stage']=='review' and sum(x['row'].get('kind')=='review' for x in s['raw_rows'])>=b['records']:return False
    reserve=0
    if t['stage'] in ('discovery','critical','counter','identity'):
        # Leave actual provider slots for a first PDP and review where affordable.
        reserve=min(2,max(0,b['per_provider'][p]//3))
        reserve=max(0,reserve-sum(r['task']['provider']==p and r['task']['stage'] in ('profile','exploration','review') for r in s['receipts']))
    return _provider_used(s,p)<b['per_provider'][p]-reserve and p not in s['blocked_providers'] and p not in s['unavailable_providers'] and len(s['receipts'])<b['requests'] and _provider_used(s,p)<b['per_provider'][p] and _stage_used(s,t['stage'])<b['stages'][t['stage']] and elapsed+((s['research18']['policy']['min_timeout']+(2 if s['receipts'] and p in STORES else 0)) if rp.active(s) else (17 if s['receipts'] and p in STORES else 15))<=b['seconds']


def _host_tasks(s):
    p=s['plan'];scope=p['scope']
    if scope['mode']=='refresh' or scope['market'] in (None,'both') or s['selection'] is not None:return []
    tasks=[];done=_used(s)
    for q in p['queries']:
        stage={'discovery':'host_discovery','critical':'host_critical','counter':'host_counter','identity':'host_identity'}[q['stage']]
        text=q['query'];purpose=q.get('purpose') or 'discovery'
        tasks.append(_task(stage,'host',query=text,family=q['family'],target_job_id=q.get('target_job_id'),purpose=purpose,market=scope['market']))
    targeted=[]
    for e in _registry(s):
        if not _active(s,e) or not e.get('profile') or e['assessment']['pool'] not in ('direct_candidate','alternative'):continue
        title=e['profile'].get('name') or e['package']
        tasks.append(_task('host_profile','host',query=title+' '+e['package']+' official publisher',family='publisher',package=e['package'],market=scope['market']))
        if rp.active(s):
            for job in sorted(p['critical_jobs'],key=lambda j:(-j.get('priority',3),j['id'])):
                for stage,key,purpose in [('host_critical','queries','capability'),('host_counter','counter_queries','counter'),('host_identity','identity_queries','identity')]:
                    if job.get(key):
                        targeted.append(_task(stage,'host',query=(title+' '+e['package']+' '+job[key][0])[:500],family='decision_critical_profile',target_job_id=job['id'],purpose=purpose,package=e['package'],listing_id=e['listing_id'],market=scope['market']))
    if rp.active(s):
        # Prioritize exact known product/job/capability searches. Unknown job
        # evidence stays pending when this finite queue cannot fit the cap.
        tasks=targeted+tasks
    # Non-native markets require host review searches, not Iran store substitution.
    if not p['native'] or scope['platform']=='mixed':
        for q in p['queries']:
            if q['stage']=='discovery':tasks.append(_task('host_review','host',query=q['query']+' user reviews '+('iOS' if scope['platform']=='mixed' else str(scope['platform'])),family=q['family'],market=scope['market']))
    return [t for t in tasks if t['id'] not in done and (wl.active(s) or s['budget']['stages'][t['stage']]>0 or s['budget']['per_provider']['host']>0)]


def _pending(s):
    if s.get('schema_version') == 'market-research-1.10-v1':
        from .research110 import pending
        return pending(s)
    e=_registry(s)
    # Interleave search provider families; reserve stage-specific totals. Review
    # follows breadth/profile before spending further review pages.
    tasks=(_query_tasks(s)+_profile_tasks(s,e)+_review_tasks(s,e) if s['plan']['native'] else [])+_host_tasks(s)
    if rp.active(s):tasks=list({t['id']:t for t in tasks+rp.pending_retry(s)}.values())
    # Every stage gets balanced provider dispatch even when queues are recomputed.
    order={'discovery':0,'critical':1,'counter':2,'identity':3,'profile':4,'exploration':5,'review':6,**{k:7+i for i,k in enumerate(HOST_STAGES)}}
    used=Counter((r['task']['stage'],r['task']['provider']) for r in s['receipts'])
    if rp.active(s):
        order.update({'host_critical':7,'host_counter':8,'host_identity':9,'host_profile':10,'host_discovery':11,'host_review':12})
    if wl.active(s) and s['research18']['sample'] is not None:
        # Fair first-review vs pending PDP. A review page never substitutes for
        # discovery/PDP. Subsequent pages wait until each stage gets its turn.
        completed_profiles=Counter(r['task']['provider'] for r in s['receipts'] if r['task']['stage'] in ('profile','exploration') and r['status']=='ok')
        def rank(t):
            st=t['stage'];pr=t['provider'];base=order[st]
            if st=='review' and t.get('page')==1 and used['review',pr]<max(1,completed_profiles[pr]//2):base=3.5
            if st=='exploration' and used['exploration',pr]<max(1,used['profile',pr]//3):base=3.75
            return base,t.get('page',0),used[st,pr]
        return sorted(tasks,key=rank)
    return sorted(tasks,key=lambda t:(order[t['stage']],t.get('page',0),used[t['stage'],t['provider']]))


def _stop(s,c,pending,elapsed):
    if rp.active(s) and s['research18']['cancelled']:return 'cancelled'
    if rp.active(s) and len(s['raw_rows'])>=s['budget']['records']:return 'record_budget_exhausted'
    if any(t['provider']=='host' and _can(s,t,elapsed) for t in pending):return 'authorized_host_handoff_pending'
    if rp.active(s):
        # A transient outage is not a global budget failure. Distinguish an
        # exhausted route from an actionable task that cannot fit the envelope.
        states=s['research18']['tasks'].values();routes=s['research18']['routes']
        actual_ok=any(r['status']=='ok' for r in s['receipts'] if r['task']['provider'] in STORES)
        legal_native=[t for t in pending if t['provider'] in STORES and t['provider'] not in s['blocked_providers'] and routes.get(rp.endpoint(t),{}).get('state') not in ('exhausted','access_restricted','permanent_unavailable') and rp.task_state(s,t).get('state') not in ('exhausted','permanent_unavailable','access_restricted')]
        if s['plan']['native'] and not actual_ok and any(v.get('last_failure_class')=='transient' for v in states) and not legal_native:return 'source_unavailable'
        if legal_native and not any(_can(s,t,elapsed) for t in legal_native):return 'budget_exhausted'
        if any(v.get('state')=='exhausted' for v in routes.values()) and not legal_native:return 'source_partial_route_exhausted'
    if s['blocked_providers'] and all(p in s['blocked_providers'] or p in s['unavailable_providers'] for p in STORES):return 'access_restricted' if not s['unavailable_providers'] else 'source_access_or_transport_limited'
    if all(p in s['unavailable_providers'] for p in STORES):return 'source_unavailable'
    if len(s['receipts'])>=s['budget']['requests'] or elapsed+(s['research18']['policy']['min_timeout'] if rp.active(s) else 15)>s['budget']['seconds']:return 'budget_exhausted'
    available=[t for t in pending if t['provider'] not in s['blocked_providers']+s['unavailable_providers']]
    if available and not any(_can(s,t,elapsed) for t in available):return 'budget_exhausted'
    # Saturation cannot be declared on empty/failed transport, or a missing floor.
    if not c['structural_gaps'] and not pending and (not rp.active(s) or not any(r.get('failure_class') for r in s['receipts'])):
        rounds=[r for r in s['receipts'] if r['task']['stage']=='discovery' and r['status']=='ok']
        if len(rounds)>=4 and all(r.get('new_listings',0)==0 for r in rounds[-4:]):return 'bounded_low_yield_sample_floor_met'
    if s['blocked_providers']:return 'provider_access_restricted'
    if s['unavailable_providers']:return 'source_unavailable'
    return 'query_or_adapter_frontier_exhausted'


def _offer(s,c):
    """A choice binds the exact sealed paused state. No network side effects."""
    if wl.active(s):
        entries=_registry(s);forecast=wl.estimate(s,entries,_pending(s));p=wl.proposal(s,forecast)
        if s['status']=='host_required':p['enabled']=False;p['reason']='complete current authorized host work first'
        p.update(choice='continue',label='ادامه با بودجه برآوردشده',target_gaps=[g['code'] for g in c['gaps']],expected_effect='only approved work; conditional follow-up after PDP; no guaranteed coverage or evidence')
        opts=[p,{'choice':'narrow','label':'محدودکردن دامنه','enabled':len({e['package'] for e in entries if _active(s,e)})>1,'selection_required':'explicit proper subset + label + reason; no network','current_scope':{'listings':c['unique_listings'],'candidate_products':c['unique_package_candidates'],'review_products':c['review_product_scopes']},'candidate_packages':[{'package':e['package'],'provider':e['provider'],'role':e['assessment']['role']} for e in entries if _active(s,e)],'expected_effect':'original universe and denominator preserved; subset separate'}, {'choice':'draft','label':'پیش‌نویس مشروط','enabled':True,'gaps':c['gaps'],'resume_later':True}]
        return {'schema_version':SCHEMA19,'checkpoint_sha256':fingerprint(s),'stop_reason':s['stop_reason'],'options':opts,'resource_plan_sha256':forecast['plan_sha256'],'instruction':'Show all three options; no extra call without explicit approval.'}
    b=s['budget']; left=max(0,MAX_REQUESTS-b['requests']); extra=min(left,max(4,min(40,b['requests']//2)))
    delta={'requests':extra,'seconds':min(MAX_SECONDS-b['seconds'],extra*20),
           'records':min(MAX_RECORDS-b['records'],extra*10), 'per_provider':{p:min(MAX_REQUESTS-b['per_provider'][p],(extra+1)//2) for p in PROVIDERS},
           'stages':{k:0 for k in STAGES}}
    # Prioritize actually queued tasks with unmet stage cap. No automatic extra requests.
    pending=[t for t in _pending(s) if t['provider'] not in s['blocked_providers']+s['unavailable_providers']]
    if rp.active(s):
        prospective={}
        for e,lane in rp.supplemental_candidates(s,_registry(s)):
            if not _active(s,e):continue
            t=_task(lane,e['provider'],package=e['package']);prospective[t['id']]={'listing_id':e['listing_id'],'lane':lane,'assessment_at_selection':deepcopy(e['assessment']),'reason':'explicitly offered additional profile coverage'};pending.append(t)
        pending=list({t['id']:t for t in pending if s['research18']['routes'].get(rp.endpoint(t),{}).get('state') not in ('exhausted','access_restricted','permanent_unavailable')}.values())
        if s['research18']['cancelled']:pending=[]
    by=Counter(t['stage'] for t in pending)
    order=sorted(STAGES,key=lambda x:(-_stage_used(s,x)+b['stages'][x],-by[x],x))
    if rp.active(s):
        priority=['critical','counter','identity','host_critical','host_counter','host_identity','review','profile','exploration','host_profile','host_review','discovery','host_discovery']
        order=sorted(STAGES,key=lambda x:(priority.index(x),-_stage_used(s,x)+b['stages'][x],-by[x]))
    rem=extra
    for k in order:
        if by[k] and rem:
            n=min(rem,by[k],MAX_REQUESTS-b['stages'][k]);delta['stages'][k]=n;rem-=n
    if rp.active(s):
        # Allocate each proposed attempt to exactly one stage and one provider.
        # Never sell an increase to a blocked/exhausted route or inflate an
        # envelope with unassigned phantom calls. Recompute on the same state.
        d_stages=dict.fromkeys(STAGES,0);d_providers=dict.fromkeys(PROVIDERS,0)
        allocated=[]
        for t in sorted(pending,key=lambda t:(order.index(t['stage']),t.get('page',0),t['provider'])):
            if len(allocated)>=extra:break
            st=t['stage'];pr=t['provider']
            if b['stages'][st]+d_stages[st]>=MAX_REQUESTS or b['per_provider'][pr]+d_providers[pr]>=MAX_REQUESTS:continue
            d_stages[st]+=1;d_providers[pr]+=1;allocated.append(t['id'])
        extra=len(allocated);delta={'requests':extra,'seconds':min(MAX_SECONDS-b['seconds'],extra*40),'records':min(MAX_RECORDS-b['records'],extra*10),'per_provider':d_providers,'stages':d_stages}
    # Unallocated extra requests remain unused, not silently moved to search.
    # No new task can be authorized if frontier empty or safety limit reached.
    options=[{'choice':'continue','label':'ادامه با بودجه اضافه مشخص','enabled':bool(extra and delta['seconds']>0 and pending and sum(delta['stages'].values())>0 and s['status']!='host_required'),
              'delta':delta,'target_gaps':[g['code'] for g in c['gaps']],'expected_effect':'new pending tasks only; blocked providers remain blocked; no guaranteed new evidence'},
             {'choice':'narrow','label':'محدودکردن دامنه','enabled':len({e['package'] for e in s['registry'].values() if _active(s,e)})>1,
              'selection_required':'explicit subset of existing package candidates + label + reason; no network; original evidence preserved',
              'current_scope':{'listings':c['unique_listings'],'candidate_products':c['unique_package_candidates'],'review_products':c['review_product_scopes']},
              'candidate_packages':[{'package':x['package'],'provider':x['provider'],'role':x['assessment']['role'],'retained_reviews':sum(r['kind']=='review' and r['scope']==x['package'] and r['source']==x['provider'] for r in c['rows'])} for x in _registry(s) if _active(s,x)],
              'expected_effect':'coverage recalculated only for selected packages; previous broader scope not accepted'},
             {'choice':'draft','label':'تحویل پیش‌نویس مشروط','enabled':True,'gaps':c['gaps'],'resume_later':True}]
    if rp.active(s):options[0]['supplemental_profiles']=[prospective[t] for t in allocated if t in prospective]
    return {'schema_version':_schema(s),'checkpoint_sha256':fingerprint(s),'stop_reason':s['stop_reason'],'options':options,
            'instruction':'Present these choices now; do not choose continue on behalf of user.'}


def choose(s, decision):
    """Explicit, exactly bound user decision; budget enlargement never implicit."""
    require(s['status'] in ('awaiting_user','draft_paused','narrowed_paused','host_required','stopped'), 'checkpoint not awaiting user')
    c=coverage(s); offer=_offer(s,c)
    require(isinstance(decision,dict) and decision.get('checkpoint_sha256')==offer['checkpoint_sha256'] and decision.get('user_confirmed') is True,'fresh explicit user choice required')
    name=decision.get('choice');opt=next((o for o in offer['options'] if o['choice']==name),None)
    require(opt and opt['enabled'],'choice unavailable')
    if name=='continue' and wl.active(s):
        wl.apply_choice(s,decision,opt)
    elif name=='continue':
        require(decision.get('delta')==opt['delta'],'approved budget delta must match displayed offer')
        b=deepcopy(s['budget']);d=opt['delta']
        for k in ('requests','seconds','records'):b[k]+=d[k]
        for k in ('stages','per_provider'):
            for j in b[k]:b[k][j]+=d[k][j]
        s['budget']=_budget(b);s['status']='running';s['stop_reason']=None
        if rp.active(s) and opt.get('supplemental_profiles'):
            extension={'selected':{e['listing_id']:{k:v for k,v in e.items() if k!='listing_id'} for e in opt['supplemental_profiles']},'approval_checkpoint_sha256':decision['checkpoint_sha256'],'approved_delta':deepcopy(d),'observed_at':competitors.now()}
            extension['extension_sha256']=fingerprint(extension);s['research18']['sample_extensions'].append(extension)
    elif name=='narrow':
        packages=decision.get('packages');label=decision.get('label');reason=decision.get('reason')
        available={e['package'] for e in s['registry'].values() if _active(s,e)}
        require(isinstance(packages,list) and packages and all(isinstance(x,str) for x in packages) and set(packages)<available and len(set(packages))==len(packages),'explicit proper subset required')
        require(isinstance(label,str) and label.strip() and isinstance(reason,str) and reason.strip(),'narrowing label and reason required')
        s['selection']={'packages':packages,'label':label,'reason':reason,'prior_coverage':{k:c[k] for k in ('unique_listings','unique_package_candidates','review_product_scopes','review_rows')}}
        s['status']='narrowed_paused';s['stop_reason']='user_narrowed_scope'
        after=coverage(s);s['selection']['impact']={k:after[k] for k in ('unique_listings','unique_package_candidates','review_product_scopes','review_rows')}
    else:s['status']='draft_paused';s['stop_reason']='user_declined_more_research'
    s['choices'].append({'choice':name,'checkpoint_sha256':decision['checkpoint_sha256'],'decision':deepcopy(decision),'observed_at':competitors.now()})
    return s


def _add_raw(s,row,task_id):
    s['raw_rows'].append({'row':deepcopy(row),'row_sha256':fingerprint(row),'receipt_id':task_id})


def _register(s,provider,cards,t,observed):
    n=0;touched=set()
    for rank,card in enumerate(cards,1):
        pkg=card.get('package','')
        if not competitors.PACKAGE.fullmatch(pkg) or competitors.package_from_link(provider,card.get('url',''))!=pkg:continue
        lid=provider+':'+pkg
        if lid not in s['registry']:
            s['registry'][lid]={'listing_id':lid,'provider':provider,'package':pkg,'url':card['url'],'market':'IR','platform':'android','observations':[],'profile':None};n+=1
        e=s['registry'][lid];touched.add(lid)
        e['observations'].append({'task_id':t['id'],'query':t.get('query'),'family':t.get('family'),'page':t.get('page'),'target_job_id':t.get('target_job_id'), 'rank':rank,'observed_at':observed,'card':card})
    if wl.active(s):
        entries=[]
        for lid in touched:
            e=s['registry'][lid];a=wl.safe_rank(e,_rank(e,s['plan']['query_spec'],s['plan']['scope']['kind'],True));entries.append({**e,'assessment':a})
        wl.remember(s,entries)
    return n


def _native_transport(url,ctype,**kw):
    return request_once(url,ctype,allow_canonical_redirect=False,**kw)


def run(cfg,workspace,*,confirmed=False,user_choice=None,transport=None,sleep=time.sleep,clock=time.monotonic,cancel_check=lambda:False,approved_plan=None):
    """Bounded synchronous execution. Resume requires same config and explicit choice
    after a paused budget. Checkpoint before every request; interrupted attempts
    never repeat automatically. No network with synthetic config on native path.
    """
    if cfg.get('schema_version') == 5:
        from .research110 import run as run110
        return run110(cfg,workspace,confirmed=confirmed,user_choice=user_choice,transport=transport,sleep=sleep,clock=clock,cancel_check=cancel_check,approved_plan=approved_plan)
    raise ValueError("historical research is archive-only; use schema 5 for typed replay")


def host_step(cfg,workspace,*,response=None,confirmed=False,source_log=None,campaign_sha256=None,expected_action=None):
    """Reserve exactly one host tool-call or ingest its actual receipt. This
    does not invoke the host tool itself. Reservation counts even if interrupted.
    No further call may be reserved until it is closed. Host metadata is attested,
    not a proof of actual independent execution or identity.
    """
    if cfg.get('schema_version') == 5:
        from .research110 import host_step as host110
        return host110(cfg,workspace,response=response,confirmed=confirmed,source_log=source_log,campaign_sha256=campaign_sha256,expected_action=expected_action)
    raise ValueError('legacy host work is archive-only; use schema 5 for typed replay')


def admission(receipt,rows,market,dataset,mode):
    """Validate exact handoff to the existing canonical decision model."""
    require(receipt.get('schema_version')=='market-research-1.10-v1','historical receipt is archive-only; typed admission required')
    require(receipt.get('schema_version') in (SCHEMA,SCHEMA18,SCHEMA19,'market-research-1.10-v1') and receipt.get('receipt_sha256')==fingerprint({k:v for k,v in receipt.items() if k!='receipt_sha256'}),'research receipt drift')
    scope=receipt['scope'];require(scope['market']==market and scope['dataset']==dataset and scope['mode']==mode,'research scope drift')
    source=receipt['coverage']['rows'];require(receipt['coverage']['evidence_sha256']==fingerprint(source),'research evidence digest drift')
    idx={r['evidence_id']:r for r in rows};require(len(idx)==len(rows)==len(source) and all(r['evidence_id'] in idx and fingerprint(idx[r['evidence_id']])==fingerprint(r) for r in source),'research evidence missing, added or changed')
    require(receipt['implementation_authorized'] is False and receipt['scheduler_authorized'] is False,'invalid research authority')
    require([r['evidence_id'] for r in rows]==[r['evidence_id'] for r in source], 'noncanonical evidence order; use receipt order')
    from .retry_authority import legacy_receipt_overrun
    require(not legacy_receipt_overrun(receipt),'legacy receipt stage authority violated; archive-only, never accept as a locked result')
    from .research_receipt import project
    if receipt.get('schema_version')=='market-research-1.10-v1':
        from .evidence_authority import validate_receipt
        validate_receipt(receipt,source)
    projection=project(receipt)
    return {'research_projection':projection,'receipt_sha256':receipt['receipt_sha256'],'checkpoint_sha256':receipt['checkpoint_sha256'],
            'gate_status':receipt['coverage']['gate_status'],'analysis_admission':{'awaiting_user':'awaiting_user_choice','host_required':'pending_host_work','running':'not_started'}.get(receipt['status'],'draft_only'),'gaps':receipt['coverage']['gaps'],
            'stop_reason':receipt['stop_reason'],'scope':scope,'used_requests':receipt['used_requests'],'evidence_sha256':receipt['coverage']['evidence_sha256'],
            **({'workload_plan_sha256':receipt['workload_plan']['plan_sha256'],'listing_dispositions':receipt['workload_plan']['disposition_metrics'],'remaining_work':receipt['workload_plan']['remaining_requests'],'budget_accounting':receipt['budget_accounting']} if receipt['schema_version']==SCHEMA19 else {})}


def analyze(receipt, rows, proposed):
    """Admit evidence before qualitative clustering. Host must provide judgments.
    We count distinct product scopes and retain counterexamples, never turn a
    single product or unauthenticated identity into independent demand proof.
    """
    scope=receipt['scope'];gate=admission(receipt,rows,scope['market'],scope['dataset'],scope['mode'])
    require(gate['analysis_admission']=='draft_only','research not released to analysis; user choice or host work pending')
    require(proposed.get('schema_version')==1 and proposed.get('research_receipt_sha256')==receipt['receipt_sha256'],'analysis receipt binding mismatch')
    require(proposed.get('evidence_sha256')==receipt['coverage']['evidence_sha256'],'analysis evidence binding mismatch')
    rows=receipt['coverage']['rows']
    from .claims import topic_sources
    topics=proposed.get('topics');require(isinstance(topics,list),'host topics list required')
    idx={r['evidence_id']:r for r in rows};out=[];seen=set()
    from .credibility import identity_audit
    ids=identity_audit(rows,proposed.get('identity_registry'))['records']
    for t in topics:
        require(isinstance(t,dict) and isinstance(t.get('id'),str) and t['id'] not in seen,'unique topic id required');seen.add(t['id'])
        require(t.get('type') in ('pain','strength','feature_request','mixed','hypothesis','engineering_requirement'),'invalid topic type')
        require(all(isinstance(t.get(k),str) and t[k].strip() for k in ('summary','job','rationale')),'topic job, summary and rationale required')
        support=t.get('evidence_ids',[]);counter=t.get('counter_evidence_ids',[])
        require(isinstance(support,list) and isinstance(counter,list) and len(set(support))==len(support) and len(set(counter))==len(counter) and not set(support)&set(counter) and all(x in idx for x in support+counter),'topic evidence refs invalid')
        proposal=t['type'] in ('hypothesis','engineering_requirement')
        require(proposal or bool(support),'market finding requires evidence')
        require(not proposal or isinstance(t.get('falsification'),str) and t['falsification'].strip(),'proposal requires validation/falsification')
        products={ids[e]['canonical_id'] for e in support if ids[e]['eligible'] and ids[e]['canonical_id']}
        scopes={idx[e]['scope'] for e in support}
        allowed={'id','summary','rationale','type','job','evidence_ids','counter_evidence_ids','falsification'}
        require(set(t)<=allowed,'derived labels may not be supplied by the host')
        links=topic_sources(receipt,t,idx)
        conflict_ids=[r['id'] for r in links if r['role_check']=='direction_conflict']
        unknown_ids=[r['id'] for r in links if r['role_check']=='unresolved']
        from .semantics import cues
        summary_direction=cues(t['summary'])
        summary_conflict=t['type'] in ('strength','pain') and summary_direction in ('strength','pain') and t['type']!=summary_direction
        out.append({**t,'evidence_ids':support,'counter_evidence_ids':counter,'source_links':links,'support_rows':len(support),'counter_rows':len(counter),'product_scopes':len(scopes),'review_attested_products':len(products),
                    'support_stars':dict(Counter(str(idx[e].get('stars') or 'unknown') for e in support)),
                    'effective_status':'proposal_only' if proposal else 'review_required' if not any(x.get('purpose')=='public_review_text' for x in links) and len(products)>=2 and counter and not conflict_ids and not summary_conflict and not unknown_ids else 'hypothesis',
                    'semantic_verified':False,'population_prevalence':None,
                    'evidence_hashes':{e:fingerprint(idx[e]) for e in support+counter},
                    'direction_conflicts':conflict_ids,'direction_unknown':unknown_ids,
                    'summary_conflict':summary_conflict,
                    'direction_status':'disputed' if conflict_ids or summary_conflict else 'unresolved' if unknown_ids or not links else 'consistent_cues_only',
                    'counter_status':'linked_for_review' if counter else 'not_established'})
    from .semantics import overview
    result={'schema_version':receipt['schema_version'],'research_receipt_sha256':receipt['receipt_sha256'],'evidence_sha256':fingerprint(rows),
            'review_balance':overview(receipt,rows),
            'status':'draft_only','proposal':deepcopy(proposed),'topics':out,'semantic_acceptance':'BLOCKED_NO_INDEPENDENT_REVIEW',
            'implementation_authorized':False,'market_representative':False,'limitations':['Host supplied topic text is not raw evidence. No prevalence, sales, growth, absence or BUILD inference.']}
    return {**result,'analysis_sha256':fingerprint(result)}


def preview_narrow(state, packages):
    if state.get('schema_version') == 'market-research-1.10-v1':
        from .research110 import preview_narrow as preview110, verify as verify110
        return preview110(verify110(state), packages)
    """Offline impact preview before asking for an explicit choice."""
    s=verify(state);before=coverage(s);offer=_offer(s,before)
    chosen={'choice':'narrow','checkpoint_sha256':offer['checkpoint_sha256'],'user_confirmed':True,'packages':packages,'label':'preview only','reason':'offline comparison; not saved'}
    choose(s,chosen);after=coverage(s)
    return {'status':'preview_not_authorized','checkpoint_sha256':state['state_sha256'],'packages':packages,'before':{k:before[k] for k in ('unique_listings','unique_package_candidates','review_product_scopes','review_rows')},'after':{k:after[k] for k in ('unique_listings','unique_package_candidates','review_product_scopes','review_rows')},'remaining_gaps':after['gaps'],'network_calls':0,'scope_change_committed':False}
