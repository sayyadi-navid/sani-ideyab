"""Bounded direct-store orchestration for the 1.6.1 skill.

One invocation executes search, detail and reviews, or produces a reasoned handoff.
No scheduler, no inferred publisher identity, no automatic market conclusion.
Transport injection is for tests; CLI uses only the authorized existing transport.
"""
from . import secure_io as sio
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time
from . import adapters, competitors
from .intake import intake
from .models import Job, fingerprint
from .transport import request_once, Result
from .workflow import emit
from evidence import normalize_review_date, normalize_ingest_date

SCHEMA = 'comprehensive-1.6.1-v1'
STORES = ('bazaar', 'myket')
DEFAULTS = {'requests': 40, 'per_provider': 20, 'seconds': 600,
            'products_per_provider': 3, 'reviews': 200, 'bazaar_pages': 2}



def product_groups(listings):
    """Group only package-bound Android listings; not a publisher attestation."""
    groups = {}
    for l in listings:
        package = l.get('package')
        store = l.get('store')
        if store not in STORES or not isinstance(package, str) or not competitors.PACKAGE.fullmatch(package):
            continue
        if competitors.package_from_link(store, l.get('url', '')) != package:
            continue
        key = f'IR:android:{package}'
        g = groups.setdefault(key, {'product_key':key, 'package':package, 'market':'IR', 'platform':'android',
                                   'listings':[], 'identity_status':'unverified', 'publisher_independence':None})
        entry = {'store':store, 'url':l['url'], 'name':l.get('name'), 'publisher_domain':l.get('publisher_domain')}
        if entry not in g['listings']:
            g['listings'].append(entry)
    # Similar names are candidates for human review, never merged by name.
    aliases = []
    keys = list(groups)
    for i, k in enumerate(keys):
        names = {competitors.normalize(l['name']) for l in groups[k]['listings'] if l.get('name')}
        for other in keys[i+1:]:
            n2 = {competitors.normalize(l['name']) for l in groups[other]['listings'] if l.get('name')}
            if names & n2:
                aliases.append({'keys':[k,other], 'reason':'same normalized name; package differs', 'status':'unverified'})
    return {'groups':list(groups.values()), 'possible_aliases':aliases, 'verified_independent_products':0}


def disposition(rows):
    seen_ids, seen_text = set(), set()
    entries=[]; usable=[]; stars=Counter(); sources=Counter()
    for r in rows:
        # Exact text comparison only within same market/product; never assert independent humans.
        key=(r['market'],r['source'],r['scope'],r.get('source_id') or r['evidence_id'])
        text_key=(r['market'],r['scope'],r['kind'],r['text'].strip())
        status='duplicate_id' if key in seen_ids else 'duplicate_text' if text_key in seen_text else 'retained'
        entries.append({'evidence_id':r['evidence_id'],'record_sha256':fingerprint(r),'disposition':status})
        seen_ids.add(key);seen_text.add(text_key)
        if status=='retained':
            usable.append(r)
            if r['kind']=='review':
                stars[str(r.get('stars') or 'unknown')]+=1;sources[r['source']]+=1
    return {'raw_count':len(rows),'retained_count':len(usable),'record_dispositions':entries,'distinct_review_text_count':len({r['text'].strip() for r in rows if r['kind']=='review'}),
            'review_stars':dict(stars),'review_sources':dict(sources),'independent_authors':None,'rows':usable}



def _terms(spec, *keys):
    values=[]
    for k in keys:
        v=spec.get(k,[])
        if isinstance(v,str):v=[v]
        if not isinstance(v,list) or any(not isinstance(x,str) or not x.strip() or len(x)>200 for x in v):
            raise ValueError('scope terms must be bounded nonempty strings: '+k)
        values.extend(competitors.normalize(x) for x in v)
    return list(dict.fromkeys(x for x in values if x))


def relevance(card, spec, expected, *, listing=None):
    """Lexical routing only, not semantic review or product identity proof.

    Category, domain, exact jobs and audience conflicts take precedence over
    recurrence. Never infer absence from no matching terms. A brand can be
    eligible from PDP description even when its title has no domain words.
    """
    obj=listing or card
    title=competitors.normalize(obj.get('name') or obj.get('title') or '')
    desc=competitors.normalize(obj.get('description') or obj.get('snippet') or '')
    category=obj.get('category') or obj.get('category_hint') or ''
    if not isinstance(category,str):category=''
    text=' '.join([title,desc,competitors.normalize(category)])
    # Prefer explicit domain and job anchors. Do not use repeated result hits
    # as a positive semantic signal. Query variants themselves are not evidence.
    domain=_terms(spec,'specific_terms','relevance_terms','category_terms','synonyms','idea')
    jobs=_terms(spec,'jobs','feature_queries')
    audience=_terms(spec,'audience_terms','audience_queries')
    alternatives=_terms(spec,'alternative_queries','substitute_terms')
    adjacent=_terms(spec,'adjacent')
    excludes=_terms(spec,'exclusion_terms')
    category_excludes=_terms(spec,'category_exclusions')
    audience_excludes=_terms(spec,'audience_exclusions')
    def matches(ts):return competitors.matched_phrases(ts,text,flexible=True)
    d,j,a,alt,adj,x,ax=map(matches,(domain,jobs,audience,alternatives,adjacent,excludes,audience_excludes))
    x+=competitors.matched_phrases(category_excludes,competitors.normalize(category),flexible=True)
    explicit_substitute=matches(_terms(spec,'substitute_terms'))
    kind=competitors.category_kind(category)
    if expected not in (None,'both') and kind and kind!=expected:
        pool='excluded';reason='kind_conflict'
    elif x or (ax and not a):
        pool='excluded';reason='domain_or_audience_conflict'
    elif ax:
        pool='exploration';reason='audience_conflict_needs_review'
    elif explicit_substitute:
        pool='alternative';reason='explicit_substitute_signal'
    elif (d or j) and (not spec.get('audience_terms') or a):
        pool='direct_candidate';reason='domain_or_job_match'
    elif (d or j) and spec.get('audience_terms'):
        pool='exploration';reason='audience_not_established'
    elif alt or adj:
        pool='alternative';reason='substitute_or_adjacent_match'
    else:
        pool='exploration';reason='no_specific_match_not_proof_of_irrelevance'
    return {'pool':pool,'reason':reason,'domain_matches':d,'job_matches':j,'audience_matches':a,
            'alternative_matches':alt+adj,'exclusion_matches':x+ax,'kind':kind,'score':4*len(j)+3*len(d)+len(a),
            'semantic_status':'unverified','basis':'package_bound_pdp' if listing else 'search_card'}


def select_candidates(hits, spec, expected, limit):
    """Separate exploratory/alternative detail pool from direct quota.

    Reserve at most one exploratory detail slot per provider, only within the
    existing product cap. Ties are deterministic; recurrence is a tie-breaker.
    """
    observations={}
    for h in hits:
        for c in h['cards']:
            if not competitors.PACKAGE.fullmatch(c.get('package','')):continue
            observations.setdefault(c['package'],[]).append((h,c))
    ranked=[]
    for pkg,obs in observations.items():
        rs=[relevance(c,spec,expected) for _,c in obs]
        # Any explicit conflict is a conservative exclusion at card level.
        best=next((x for x in rs if x['pool']=='excluded'),None) or max(rs,key=lambda x:(x['pool']=='direct_candidate',x['score'],x['pool']=='alternative'))
        ranked.append({'package':pkg,'query_count':len({competitors.normalize(h['query']) for h,_ in obs}),
                       'critical_query_count':len({h.get('target_job_id') for h,_ in obs if h.get('target_job_id')}),**best})
    ranked.sort(key=lambda x:(-x['score'],-x['critical_query_count'],-x['query_count'],x['package']))
    direct=[x for x in ranked if x['pool']=='direct_candidate']
    explore=[x for x in ranked if x['pool']=='exploration']
    alternate=[x for x in ranked if x['pool']=='alternative']
    # An unknown brand deserves one PDP probe, but cannot displace all known
    # direct candidates. Prefer an exact-job hit in the exploration lane.
    explore.sort(key=lambda x:(-x['critical_query_count'], -x['score'],x['query_count'],x['package']))
    # Separate detail-only quotas. Never reserve all slots away from an
    # available direct candidate. An exploratory brand can pass PDP and join
    # the direct review lane; alternatives remain separately accounted.
    allowance=max(0,limit-(1 if direct else 0))
    side=(explore[:1]+alternate[:1])[:allowance]
    chosen=direct[:limit-len(side)]+side
    return ranked,chosen


def _critical_tasks(config):
    jobs=config.get('critical_jobs',[])
    if not isinstance(jobs,list) or len(jobs)>10:raise ValueError('critical_jobs must be a bounded list')
    tasks=[];seen_ids=set();seen_queries=set()
    for j in jobs:
        if not isinstance(j,dict) or any(not isinstance(j.get(k),str) or not j[k].strip() or len(j[k])>200 for k in ('id','job','capability')) or j['id'] in seen_ids:
            raise ValueError('critical job needs unique id, exact job and capability')
        priority=j.get('priority',3)
        if type(priority) is not int or not 1<=priority<=5:raise ValueError('critical job priority 1..5')
        seen_ids.add(j['id'])
        for key,purpose in [('queries','capability'),('counter_queries','counter'),('identity_queries','identity')]:
            vals=j.get(key,[])
            if not isinstance(vals,list) or len(vals)>6 or any(not isinstance(q,str) or not q.strip() or len(q)>200 for q in vals):raise ValueError('invalid critical job query family')
            for q in vals:
                sig=competitors.normalize(q)
                if not sig:raise ValueError('empty normalized query')
                if sig in seen_queries:raise ValueError('duplicate critical query; bind all job links in host review instead')
                seen_queries.add(sig);tasks.append({'query':q.strip(),'family':'decision_critical','purpose':purpose,'target_job_id':j['id'],'job':j['job'],'capability':j['capability'],'priority':priority})
        if not j.get('queries'):raise ValueError('critical job requires an exact capability query')
    # Round-robin across jobs and query purposes, then additional queries.
    groups={}
    for t in tasks:groups.setdefault((t['target_job_id'],t['purpose']),[]).append(t)
    order={'capability':0,'counter':1,'identity':2}
    keys=sorted(groups,key=lambda k:(-groups[k][0]['priority'],k[0],order[k[1]]))
    return [groups[k][i] for i in range(max((len(v) for v in groups.values()),default=0)) for k in keys if i<len(groups[k])]

def _plan(config):
    if config.get('schema_version') != 1 or not isinstance(config.get('intake'),dict):
        raise ValueError('comprehensive schema_version=1 and intake required')
    request=deepcopy(config['intake']); request.setdefault('use_defaults',True)
    routed=intake(request); a=routed['answers']; b={**DEFAULTS,**config.get('budget',{})}
    if set(b)!=set(DEFAULTS) or any(type(v) is not int or v<1 for v in b.values()):
        raise ValueError('positive integer known budget fields required')
    if b['requests']>100 or b['per_provider']>50 or b['seconds']>3600 or b['products_per_provider']>10 or b['reviews']>1000 or b['bazaar_pages']>5:
        raise ValueError('budget exceeds safety ceiling')
    direct=(routed['status']=='ready' and a.get('market')=='IR' and a.get('kind') in ('utility','game','both') and a.get('platform') in ('android','mixed') and a.get('mode') in ('feasibility','discovery'))
    query_spec=config.get('query_plan') or {}
    if direct:
        if not isinstance(query_spec,dict) or not isinstance(query_spec.get('idea'),str):
            # The host supplies independent job/synonym terms; do not fabricate 20 variants.
            idea=(a.get('idea') or a.get('scope'))[:180]
            query_spec={'idea':idea}
        qs=competitors.queries_for(query_spec,20)
    else:qs=[]
    critical=_critical_tasks(config)
    if critical and direct:
        query_spec={**query_spec,'feature_queries':list(dict.fromkeys(_terms(query_spec,'feature_queries')+[competitors.normalize(j['capability']) for j in config['critical_jobs']]))}
    # Four slots per provider (two detail/review, two extra reserve where affordable).
    provider_cap=min(b['per_provider'],b['requests']//2)
    reserve=min(b['products_per_provider']*(1+b['bazaar_pages']), max(2,provider_cap//3))
    search_cap=max(0,min(provider_cap-reserve,(b['requests']-2*reserve)//2,len(qs)+len(critical))) if direct else 0
    # Independently account critical search within the same ceiling; reserve for reviews unchanged.
    requested=config.get('critical_requests_per_provider',(max(1,search_cap//2) if search_cap else 0))
    if type(requested) is not int or requested<0 or requested>20:raise ValueError('invalid critical request cap')
    critical_cap=min(search_cap,requested,len(critical))
    ct=critical[:critical_cap]; used_queries={competitors.normalize(q['query']) for q in ct}
    general=[q for q in qs if competitors.normalize(q['query']) not in used_queries][:search_cap-critical_cap]
    tasks=ct+general
    return {'schema_version':SCHEMA,'route':routed,'direct_required':direct,'budget':b,'query_spec':query_spec,
            'queries':tasks,'query_count_available':len(qs), 'critical_jobs':config.get('critical_jobs',[]),'critical_tasks':critical,'critical_search_cap_per_provider':critical_cap,'general_search_cap_per_provider':search_cap-critical_cap,'candidate_detail_pool_caps':{'exploration':1,'alternative':1,'minimum_direct_if_available':1},'review_detail_reserve_per_provider':reserve,'effective_provider_cap':provider_cap,
            'minimum_direct_reviews_per_provider':1,'official_verification':'host_read_only_required',
            'source_classes':{'bazaar':'direct_store','myket':'direct_store','publisher_web':'host_official'},
            'limits_note':'requests count logical adapter attempts (transport can canonical-redirect once); elapsed is measured, socket timeout is not a hard wall-clock deadline; minimum is a routing fixture floor, not representative market coverage; one Android listing is not one independent author'}


def run(config, workspace, *, confirmed=False, transport=request_once, sleep=time.sleep, clock=time.monotonic):
    """Legacy runner cannot replay cached, unbound marketplace records."""
    from .execution import archive_only
    archive_only()


