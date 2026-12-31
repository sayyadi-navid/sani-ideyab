"""Host-backed bounded research rounds. No implicit network, credentials or scheduler.
Receipts describe host observations; they do not authenticate sources or reviewers.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit
from .models import fingerprint
from .analysis import unique_rows
from .credibility import identity_audit, public_url
from evidence import audit, key, normalize_ingest_date

LIMITS = {'requests': 1000, 'seconds': 7200, 'products': 500, 'reviews': 10000, 'rounds': 20}
BLOCKED = {'401', '403', '429', 'captcha', 'access_denied'}
STATUS = BLOCKED | {'success', 'empty', 'unavailable', 'transient', 'unsupported'}
ROLES = {'direct', 'adjacent', 'substitute', 'unrelated', 'unknown'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def string(value):
    return isinstance(value, str) and bool(value.strip())


def integer(value, low=0, high=10**9):
    return type(value) is int and low <= value <= high


def timestamp(value):
    require(string(value), 'timestamp required')
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('invalid timestamp') from exc
    require(d.tzinfo is not None, 'timezone required')
    return d


def seal(doc):
    return {**doc, 'state_sha256': fingerprint({k: v for k, v in doc.items() if k != 'state_sha256'})}


def verify(state):
    require(state.get('schema_version') == 1 and state.get('state_sha256') == seal(state)['state_sha256'], 'state digest mismatch')


def validate_config(cfg):
    require(cfg.get('schema_version') == 1, 'adaptive schema 1 required')
    require(cfg.get('mode') in ('feasibility', 'discovery', 'refresh'), 'invalid mode')
    for f in ('market', 'audience', 'objective', 'platform'):
        require(string(cfg.get(f)), f'missing {f}')
    require(cfg.get('dataset') in ('real', 'synthetic'), 'invalid dataset')
    b = cfg.get('budget', {})
    require(set(b) == set(LIMITS) and all(integer(b[k], 1, LIMITS[k]) for k in b), 'invalid budget')
    require(integer(cfg.get('round_requests', 8), 1, b['requests']), 'invalid round_requests')
    require(integer(cfg.get('saturation_rounds', 2), 1, 5), 'invalid saturation')
    targets = cfg.get('targets', [])
    require(isinstance(targets, list) and 0 < len(targets) <= 100, 'targets required')
    ids = set()
    for target in targets:
        require(isinstance(target, dict) and string(target.get('id')) and target['id'] not in ids, 'invalid target ID')
        ids.add(target['id'])
        require(all(string(target.get(f)) for f in ('job', 'decision_section', 'gap_reason')), 'target needs job/section/reason')
        require(integer(target.get('priority'), 1, 5), 'target priority 1..5')
        require(integer(target.get('min_products', 2), 1, 50), 'invalid product threshold')
        require(isinstance(target.get('required_purposes',[]),list) and set(target.get('required_purposes',[]))<={'capability','job','counter','identity','alternative'}, 'invalid required query purposes')
        require(isinstance(target.get('kinds'), list) and bool(target['kinds']) and set(target['kinds']) <= {'feature','review','job','price','purchase','question'}, 'invalid target kinds')
    queries = cfg.get('queries', [])
    require(isinstance(queries, list) and 0 < len(queries) <= 1000, 'query bank required')
    qids, signatures = set(), set()
    for q in queries:
        require(all(string(q.get(f)) for f in ('id','target_id','source','query','purpose','language')), 'invalid query')
        sig = (q['source'].casefold(), ' '.join(q['query'].split()).casefold())
        require(q['id'] not in qids and sig not in signatures and q['target_id'] in ids, 'duplicate query or unknown target')
        require(q['purpose'] in ('job','capability','counter','reviews','price','growth','identity','alternative','product'), 'invalid query purpose')
        qids.add(q['id']); signatures.add(sig)
    return deepcopy(cfg)


def validate_rows(rows, cfg):
    a = audit(rows)
    require(not a['rejected'], 'invalid evidence')
    require(all((r['market'],r['dataset']) == (cfg['market'],cfg['dataset']) for r in rows), 'market/dataset mismatch')
    return a


def coverage(state):
    rows = unique_rows(state['rows'])
    idx = {r['evidence_id']: r for r in rows}
    identity = identity_audit(rows, state.get('identity_registry'), duplicate_audit=audit(state['rows']))
    roles = state['roles']; links = state['links']
    gaps = []
    for t in state['config']['targets']:
        linked = [idx[e] for e in links.get(t['id'], []) if e in idx and roles.get(e, 'unknown') != 'unrelated']
        eligible = {identity['records'][r['evidence_id']]['canonical_id'] for r in linked
                    if identity['records'][r['evidence_id']]['eligible'] and roles.get(r['evidence_id']) in ('direct','adjacent','substitute')}
        eligible.discard(None)
        by_role = {role: {identity['records'][r['evidence_id']]['canonical_id'] for r in linked
                         if identity['records'][r['evidence_id']]['eligible'] and roles.get(r['evidence_id']) == role}
                   for role in ('direct','adjacent','substitute')}
        for values in by_role.values(): values.discard(None)
        kinds = sorted({r['kind'] for r in linked})
        stars = Counter(str(r.get('stars') or 'unknown') for r in linked if r['kind']=='review')
        sentiments = Counter(r.get('sentiment') or 'unknown' for r in linked if r['kind']=='review')
        missing = []
        if len(by_role['direct']) < t.get('min_products',2): missing.append('independent_product_identity')
        if set(t['kinds']) - set(kinds): missing.append('evidence_kind')
        if 'review' in t['kinds']:
            if not {'1','2','3','4','5'} <= set(stars): missing.append('star_coverage')
            if not (sentiments['negative'] or sentiments['mixed']): missing.append('counter_evidence')
            if not (sentiments['positive'] or sentiments['mixed']): missing.append('positive_evidence')
        if any(r.get('published_at') is None or r.get('version') is None for r in linked): missing.append('date_or_version_unknown')
        if not linked: missing.append('no_linked_records')
        purposes={q['purpose'] for round_ in state['rounds'] for q in round_['planned_jobs'] if q['target_id']==t['id'] and any(a['query_id']==q['id'] and a['status'] in ('success','empty') for a in round_['actual'])}
        if not purposes & {'job','capability','alternative'}: missing.append('job_level_search')
        for purpose in t.get('required_purposes',[]):
            if purpose not in purposes:missing.append('required_query_purpose:'+purpose)
        # A retrieval link is not semantic entailment. A host review remains required.
        gaps.append({'target_id':t['id'],'section':t['decision_section'],'reason':t['gap_reason'],'priority':t['priority'],
            'linked_records':len(linked),'verified_products':len(eligible),'verified_by_role':{role:len(ids) for role,ids in by_role.items()},'kinds':kinds,'stars':dict(stars),'sentiment':dict(sentiments),
            'missing':missing,'semantic_status':'review_required','audience':state['config']['audience']})
    return {'unique_records':len(rows),'sources':dict(Counter(r['source'] for r in rows)), 'listing_scopes':len({(r['source'],r['scope']) for r in rows if r['kind'] in ('feature','review','question')}),
            'verified_products':identity['verified_product_count'],'roles':dict(Counter(roles.values())), 'gaps':gaps,
            'actor_independence':'unknown','published_dates_known':sum(r.get('published_at') is not None for r in rows),
            'versions_known':sum(r.get('version') is not None for r in rows)}


def next_plan(state):
    cfg=state['config']; remaining={k:cfg['budget'][k]-state['used'][k] for k in LIMITS}
    cov=coverage(state); gaps={g['target_id']:g for g in cov['gaps']}; reason=None
    if any(v<=0 for v in remaining.values()): reason='budget_exhausted'
    elif state['no_gain_rounds']>=cfg.get('saturation_rounds',2): reason='saturation_no_new_unique_evidence'
    elif not any(g['missing'] for g in cov['gaps']): reason='coverage_target_met_semantic_review_required'
    completed={x['query_id'] for r in state['rounds'] for x in r['actual'] if x['status']!='transient'}
    transient={x['query_id']:x for r in state['rounds'] for x in r['actual'] if x['status']=='transient'}
    attempts=Counter(x['query_id'] for r in state['rounds'] for x in r['actual'])
    eligible=[]
    for q in cfg['queries']:
        if q['id'] in completed or q['source'].casefold() in {x.casefold() for x in state['blocked_sources']} or attempts[q['id']]>=2 or not gaps[q['target_id']]['missing']: continue
        eligible.append(q)
    eligible.sort(key=lambda q:(-gaps[q['target_id']]['priority'], attempts[q['id']], 0 if q['purpose'] in ('identity','counter','job','capability','alternative') else 1, q['id']))
    if not eligible and not reason: reason='no_eligible_queries_or_access_limited'
    if reason:
        return {'status':'stopped','reason':reason,'coverage':cov,'remaining':remaining,'jobs':[]}
    n=min(remaining['requests'],cfg.get('round_requests',8),len(eligible))
    jobs=[]
    for q in eligible[:n]:
        job={**q,'max_requests':1,'attempt':attempts[q['id']]+1}
        if q['id'] in transient: job['retry_after']=transient[q['id']]['finished_at'];job['minimum_retry_seconds']=30
        jobs.append(job)
    p={'status':'awaiting_host','round':len(state['rounds'])+1,'coverage':cov,'remaining':remaining,'jobs':jobs,
       'note':'Host must execute only authorized read-only requests. Stop a blocked source immediately. Report actual request and time costs; no hidden fetches.'}
    return {**p,'plan_sha256':fingerprint(p)}


def start(cfg, rows=()):
    cfg=validate_config(cfg); rows=list(rows);validate_rows(rows,cfg)
    s={'schema_version':1,'config':cfg,'rows':rows,'links':{},'roles':{},'identity_registry':None,'rounds':[], 'blocked_sources':[],
       'used':{k:0 for k in LIMITS},'no_gain_rounds':0}
    ids={r['evidence_id'] for r in unique_rows(rows)}
    for t, refs in cfg.get('initial_links',{}).items():
        require(t in {x['id'] for x in cfg['targets']} and isinstance(refs,list) and set(refs)<=ids,'invalid initial links')
        s['links'][t]=sorted(set(refs))
    for eid, role in cfg.get('initial_roles',{}).items():
        require(eid in ids and role in ROLES,'invalid initial role'); s['roles'][eid]=role
    s['identity_registry']=cfg.get('identity_registry')
    s['used']['products']=len({(r['source'],r['scope']) for r in rows if r['kind'] in ('feature','review','question')})
    s['used']['reviews']=sum(r['kind']=='review' for r in unique_rows(rows))
    require(all(s['used'][k]<=cfg['budget'][k] for k in LIMITS),'initial corpus exceeds budget')
    s['plan']=next_plan(s)
    return seal(s)


def advance(state, response):
    verify(state);s=deepcopy(state);cfg=s['config'];p=s['plan']
    require(p['status']=='awaiting_host' and response.get('schema_version')==1 and response.get('plan_sha256')==p['plan_sha256'], 'stale or closed round')
    execution_kind=response.get('execution_kind','host_attested');require(execution_kind in ('host_attested','frozen_replay','synthetic_fixture'),'invalid execution kind')
    actual=response.get('actual');date_changes=[];require(isinstance(actual,list) and bool(actual),'round actual required')
    planned={q['id']:q for q in p['jobs']}; seen=set(); new=[]; links={}; roles={}; blocked=set(s['blocked_sources']); seconds=0; requests=0
    for a in actual:
        qid=a.get('query_id');require(qid in planned and qid not in seen,'unplanned/duplicate query');seen.add(qid);q=planned[qid]
        require(q['source'].casefold() not in {x.casefold() for x in blocked},'attempt after access block')
        status=a.get('status');require(status in STATUS and integer(a.get('requests'),0,1),'invalid result status or cost')
        require(a['requests']==1 or status=='unsupported','zero request must be unsupported')
        require(string(a.get('reason')),'reason required')
        began=timestamp(a.get('started_at'));end=timestamp(a.get('finished_at'));duration=(end-began).total_seconds()
        require(integer(a.get('seconds')) and 0<=duration<=a['seconds'],'invalid elapsed time')
        if q.get('retry_after'):require((began-timestamp(q['retry_after'])).total_seconds()>=30,'retry too early')
        seconds+=a['seconds'];requests+=a['requests']
        rows=a.get('records',[]);require(isinstance(rows,list),'records must be list')
        require(status=='success' or not rows,'failed source cannot report observations')
        if status=='success':require(a['requests']==1,'successful source needs request')
        if status in BLOCKED:blocked.add(q['source'])
        validate_rows(rows,cfg)
        for r in rows:
            require(r['source']==q['source'] or q['source']=='web','record source mismatch')
            require(r['source'].casefold() not in {x.casefold() for x in blocked},'record from blocked source; no alternate route')
            # A host web label must not disguise a previously blocked store.
            host=(urlsplit(r['url']).hostname or '').lower()
            for store,domain in (('bazaar','cafebazaar.ir'),('myket','myket.ir')):
                if host==domain or host.endswith('.'+domain):
                    require(not any(x.casefold()==store or x.casefold().startswith(store+'-') for x in blocked),'record URL from blocked store; no alternate route')
            require(public_url(r['url']) or cfg['dataset']=='synthetic','unsafe record URL')
            role=r.get('discovery_role','unknown');require(role in ROLES,'invalid discovery role')
            normalized=normalize_ingest_date(r)
            if normalized!=r:date_changes.append({'evidence_id':r['evidence_id'],'raw_record_sha256':fingerprint(r),'normalized_record_sha256':fingerprint(normalized),'date_metadata':normalized.get('date_metadata')})
            new.append(normalized);links.setdefault(q['target_id'],[]).append(r['evidence_id']);roles[r['evidence_id']]=role
    # Explicitly unexecuted jobs can be retried in the next round; never infer they ran.
    all_rows=s['rows']+new;validate_rows(all_rows,cfg)
    # Conflicting IDs are not silently overwritten; keep old/new observations in separate external ledger.
    old_by_id={r['evidence_id']:r for r in s['rows']}
    for r in new:
        require(r['evidence_id'] not in old_by_id or fingerprint(old_by_id[r['evidence_id']])==fingerprint(r),'record drift; use new observation ID')
        old_by_id[r['evidence_id']]=r
    old_keys={key(r) for r in unique_rows(s['rows'])};normalized=unique_rows(all_rows)
    delta=len({key(r) for r in normalized}-old_keys)
    # Preserve duplicate observations in ledger; remap linked weak-duplicate IDs to kept IDs.
    kept={key(r):r['evidence_id'] for r in normalized};remap={r['evidence_id']:kept[key(r)] for r in all_rows}
    for t,ids in links.items():s['links'][t]=sorted(set(s['links'].get(t,[]))|{remap[e] for e in ids})
    for e,role in roles.items():
        k=remap[e];old=s['roles'].get(k,role);s['roles'][k]=role if old==role else 'unknown'
    s['rows']=all_rows;s['blocked_sources']=sorted(blocked)
    if 'identity_registry' in response:s['identity_registry']=response['identity_registry']
    s['used']['requests']+=requests;s['used']['seconds']+=seconds;s['used']['rounds']+=1
    s['used']['products']=len({(r['source'],r['scope']) for r in all_rows if r['kind'] in ('feature','review','question')})
    s['used']['reviews']=sum(r['kind']=='review' for r in normalized)
    require(all(s['used'][k]<=cfg['budget'][k] for k in LIMITS),'round exceeds budget; preserve response separately')
    prior_links=sum(len(v) for v in state['links'].values())
    new_links=sum(len(v) for v in s['links'].values())-prior_links
    s['no_gain_rounds']=s['no_gain_rounds']+1 if delta==0 and new_links==0 else 0
    s['rounds'].append({'plan_sha256':p['plan_sha256'],'execution_kind':execution_kind,'planned_jobs':p['jobs'],'actual':actual,'not_executed':sorted(set(planned)-seen),
                        'new_unique_evidence':delta,'new_target_links':new_links,'response_sha256':fingerprint(response),**({'date_normalization':date_changes,'date_binding_note':'Rebind affected identity/claim receipts to normalized record hashes.'} if date_changes else {})})
    s['plan']=next_plan(s)
    s['rounds'][-1]['remaining_gaps']=s['plan']['coverage']['gaps']
    return seal(s)
