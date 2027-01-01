"""Execution boundary. Only a typed, approved, durable reservation may dispatch."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from .models import fingerprint

VERSION = 'execution-1.11-v2'
_current = ContextVar('ideayab_reserved_request', default=None)

def require(ok, why):
    if not ok:
        raise ValueError(why)

def validate_route(plan, config):
    route = plan['route']
    answers = route['answers']
    require(route['status'] == 'ready', 'needs_input: complete the intake before planning')
    require(answers['mode'] in ('discovery', 'feasibility','refresh'),
            'refresh needs a verified prior workspace, due plan and matching receipt')
    require(plan['native'] or plan.get('host_source'), 'host source required')
    if answers['mode']=='discovery':
        require(len(route['routes'])==1 and route['routes'][0]['action']=='open-init',
                'needs_input: supply scope-specific area definitions')
    scope = plan['scope']
    idea = scope['idea'] if answers['mode']=='refresh' else answers['idea'] if answers['mode']=='feasibility' else answers['scope']
    require(idea == scope.get('idea') == plan['query_spec'].get('idea'),
            'query idea conflicts with approved intake')
    for key in ('market','mode','kind','platform','dataset','audience'):
        require(key not in plan['query_spec'] or plan['query_spec'][key]==scope[key],
                'query plan scope drift: '+key)
    base = {**plan['query_spec'], **scope}
    extra = config.get('scope_definition', {})
    require(isinstance(extra, dict) and all(k not in base or base[k] == v for k,v in extra.items()),
            'scope_definition conflicts with approved intake or query families')
    require(scope['dataset'] in ('synthetic','real'), 'invalid execution dataset')
    return {'version': VERSION, 'scope_id': fingerprint([scope,plan['frontier_scope']]),
            'route_id': fingerprint(route), 'mode':scope['mode'],
            'run_key': fingerprint(config), 'source':'schema5', 'host_only':not plan['native']}

def families(plan, purpose):
    stage = {'identity':'identity','critical':'critical','counter':'counter'}[purpose]
    jobs = {j['id']:j for j in plan['critical_jobs']}
    for q in plan['queries']:
        if q['stage'] == stage:
            yield jobs[q['target_job_id']],q['query']

@dataclass(frozen=True)
class Permit:
    version: str
    run_id: str
    scope_id: str
    route_id: str
    mode: str
    provider: str
    stage: str
    listing_id: str | None
    job: str | None
    purpose: str
    query: str | None
    attempt_id: str
    approval: str
    batch: str
    task_digest: str
    quota_digest: str
    endpoint_digest: str

def verify_page_target(batch,task):
    if task.get('page_action'):
        from .public_walk import allowed
        require(task['stage']=='review' and allowed(batch,task),'unapproved visible review target')
    elif (batch['approval'].get('plan') or {}).get('public_review_scope'):
        raise ValueError('visible action grant cannot authorize this task')
    stage=(batch['approval'].get('plan') or {}).get('pdp_scope')
    if stage and stage.get('retry_only'):
        require(task['id'] in stage['retry_only'],'outside approved retry set')
    if task.get('requires_explicit_target'):
        require(stage,'deferred expansion requires exact subsequent authorization')
    if stage and task['stage'] in ('profile','exploration'):
        require(task['listing_id'] in stage['tranche_targets'],'out of approved page set')


def target_matches(plan,t):
    if plan.get('public_profile_targets'):
        return not t.get('follow_up') and any(
            t.get('provider')==d['store'] and t.get('package')==d['package']
            and t.get('listing_id')==d['store']+':'+d['package']
            and ((t.get('stage')=='profile' and not t.get('page_action')) or
                 (t.get('stage')=='review' and t.get('page_action') in ('open','more','expand')
                  and t.get('target_url')==d['url']))
            for d in plan['public_profile_targets'])
    d=plan.get('public_technical_target')
    if not d:return True
    return (t['provider']==d['store'] and t.get('package')==d['package']
            and t.get('listing_id')==d['store']+':'+d['package'] and not t.get('follow_up')
            and ((t['stage']=='profile' and t.get('inspect_public_surface') is True)
                 or (t['stage']=='review' and t.get('page_action') in ('open','expand','more')
                     and t.get('target_url')==d['url'])))


def permit(s,rec):
    p=s['plan']
    ctx=p['execution_contract']
    t=rec['task']
    require(target_matches(p,t),'outside authorized public technical target')
    grant=rec['budget_authority']
    batch=s['research110']['batches'][-1]
    require(ctx['version']==VERSION and ctx['run_key']==s['config_sha256']
            and ctx['scope_id']==fingerprint([p['scope'],p['frontier_scope']])
            and ctx['route_id']==fingerprint(p['route']) and (p['native'] or p.get('host_source'))
            and p['route']['status']=='ready' and ctx['mode']==p['scope']['mode']
            and ctx['mode'] in ('discovery','feasibility','refresh'), 'execution context drift')
    require(s['research110']['initial_approval']['approval_sha256']==p['approval_sha256']
            and grant['batch_sha256']==batch['batch_sha256'] and grant.get('approval_sha256')
            and grant['attempt_id']==rec['attempt_id'] and grant['task_sha256']==fingerprint(t)
            and t['id']==fingerprint({k:v for k,v in t.items() if k!='id'})[:32]
            and grant['stage']==t['stage'] and grant['provider']==t['provider'],
            'reservation grant drift')
    verify_page_target(batch,t)
    if batch['approval'].get('plan',{}).get('follow_up') or t.get('follow_up'):
        from . import follow_up
        context=follow_up.current(s)
        require(context and context['active_sha256']==fingerprint(s['selection']) and
                follow_up.pending(s,context,grant)==[t], 'outside exact follow-up order')
    if t.get('listing_id'):
        e=s['registry'][t['listing_id']]
        require(e['package']==t['package'] and (not s['selection'] or e['package'] in s['selection']['packages']),
                'inactive reservation')
        if t['stage'] in ('host_profile','host_review'):
            require(t['provider']=='host' and t['target_url']==e['url'] and t['store']==e['provider']==p['host_source']['store'] and
                    t['target_profile_version']==(e['profile'] or {}).get('version'),'host catalog target drift')
        elif t['provider']=='host':
            require(t['stage']=='host_'+t['purpose'] and t['target_profile_version']==e['profile'].get('version'),'target purpose/version drift')
            require(any(q==t['query'] and j['id']==t['query_job_id'] and fingerprint(j)==t['query_job_sha256'] and
                        (t['purpose']=='identity' or (j['id']==t['target_job_id'] and fingerprint(j)==t['target_job_sha256']))
                        for j,q in families(p,t['purpose'])), 'host query outside approved family')
        else:
            require(e['provider']==t['provider'],'provider drift')
            if t.get('page_action'):
                from .public_walk import scheduled
                require(p.get('public_controls') and t in scheduled(s) and rec['execution_kind']=='host_reserved',
                        'stale public action')
            if t.get('native_identity_sha256') or (e.get('identity_only') and t['stage']=='review'):
                from .native_identity import bound_review
                require(bound_review(e,t) and any(fingerprint(a)==t['profile_receipt_sha256']
                        for a in s['receipts'] if a['task']['id']==t['profile_task'])
                        and any(j['id']==t['target_job_id'] and fingerprint(j)==t['target_job_sha256']
                                for j in p['critical_jobs']),'native identity or review job drift')
            if t.get('follow_up') and t['stage']=='review':
                require(e['url']==t['target_url'] and e['profile']['version']==t['target_profile_version'],
                        'native review target changed')
    elif t['stage'] in ('discovery','host_discovery'):
        require(t['provider']!='host' or t['store']==p['host_source']['store'], 'host source drift')
        require(any(q['query']==t['query'] and q['family']==t['family'] and q['stage']=='discovery'
                    for q in p['queries']), 'unapproved discovery')
    else:
        require(t['stage']=='analysis' and t['provider']=='host' and rec['max_model_seconds']>0,
                'invalid analysis reservation')
    return project_permit(s['research_id'],ctx,rec,batch)

def project_permit(run_id,ctx,rec,batch):
    t=rec['task']
    grant=rec['budget_authority']
    return Permit(VERSION,run_id,ctx['scope_id'],ctx['route_id'],ctx['mode'],
                  t['provider'],t['stage'],t.get('listing_id'),t.get('target_job_id'),
                  t.get('purpose',t['stage']),t.get('query'),rec['attempt_id'],
                  grant['approval_sha256'],grant['batch_sha256'],fingerprint(t),
                  fingerprint([batch['limits'],rec['timing_reservation']]),fingerprint(rec.get('url')))

def audit_record(s):
    from copy import deepcopy
    return {'schema':VERSION, 'attempts_sha256':fingerprint(s['receipts']),
            'authority':{k:deepcopy(s['research110'][k]) for k in ('initial_approval','batches')},
            'tasks':{key:{k:deepcopy(v.get(k)) for k in ('task','attempts','state')}
                     for key,v in s['research18']['tasks'].items()},
            'retry_reserve_remaining':s['research18']['retry_reserve_remaining'],
            'wall_seconds':s['wall_seconds'], 'model_seconds':s['model_seconds']}

def audit_receipt(report):
    # Reuse the reservation ledger for every task, including failed, empty and discovery attempts.
    from . import staged_budget, retry_authority, research110
    audit=report.get('execution_audit')
    rows=report['receipts']
    require(isinstance(audit,dict) and audit.get('schema')==VERSION and isinstance(rows,list)
            and audit.get('attempts_sha256')==fingerprint(rows), 'ordered attempt history missing or altered')
    plan=report['approved_plan']
    raw=report['record_budget_accounting']['raw_received']
    require(type(raw) is int and 0<=raw<=2**53 and raw==report['evidence_disposition']['raw'], 'raw observation denominator drift')
    # Ledger validation uses only the raw row count, never accepts raw data as evidence.
    state={'plan':plan,'research_id':report['research_id'],'receipts':rows,'inflight':None,
           'research110':audit['authority'],'research18':{'tasks':audit['tasks'],'policy':plan['policy'],
                'retry_reserve_remaining':audit['retry_reserve_remaining']},
           'budget':report['budget'],'events':report['events'],'raw_rows':range(raw),
           'wall_seconds':audit['wall_seconds'],'model_seconds':audit['model_seconds'],
           'elapsed_seconds':report['elapsed_seconds']}
    research110._authority(state)
    from . import resource_meter
    require(report['resource_accounting']==resource_meter.statement(audit['authority']['batches'],rows,len(report['coverage']['rows'])),
            'resource accounting drift')
    counts=staged_budget.counts(state)
    require(counts==report['budget_accounting'] and counts['requests']==report['used_requests']
            and counts['stages']==report['stage_attempts'] and counts['per_provider']==report['provider_attempts']
            and retry_authority.ledger(state)==report['retry_authority'], 'unreconciled attempts or quota ledger')
    batches=audit['authority']['batches']
    # A delegated tranche has a verifiable parent and its own journal event.
    # It must never be represented as another human choice.
    explicit=[]
    delegated=[]
    for batch in batches[1:]:
        approval=batch['approval']
        if 'parent_sha256' not in approval:
            explicit.append(approval)
        else:
            delegated.append(dict(event='within_delivery_authority',parent_sha256=approval['parent_sha256'],
                        queue_sha256=approval['plan']['selection']['queue_sha256'],
                        plan_sha256=approval['plan_sha256']))
    require(delegated==[e for e in report['events'] if e.get('event')=='within_delivery_authority'],
            'missing or conflicting delegated authority')
    require(explicit==[c for c in report['choices'] if c.get('choice')=='continue'],
            'missing or conflicting continuation')
    for rec in rows:
        grant=rec['budget_authority']
        batch=batches[grant['batch_index']]
        verify_page_target(batch,rec['task'])
        expected=project_permit(state['research_id'],plan['execution_contract'],rec,batch)
        task=rec['task'];stage=task['stage']
        require(target_matches(plan,task),'unexpected public technical target')
        if task['provider']!='host' or task.get('adapter')=='appstore':
            require(address(state['research_id'],task)[0]==rec['url'],'request address drift')
        if stage in ('discovery','host_discovery'):
            require(not plan.get('refresh') and any(q['stage']=='discovery' and q['query']==task['query']
                    and q['family']==task['family'] for q in plan['queries']), 'discovery outside approved scope')
        if stage in ('host_discovery','host_profile','host_review'):
            from .host_catalog import exact
            src=plan['host_source']
            require(task['provider']=='host' and task['store']==src['store'],'host source drift')
            if stage=='host_discovery':
                require(all(task.get(k)==v for k,v in src.items()) and task['limit']==src.get('limit',100),'host adapter drift')
            else:
                require(exact(src['store'],task['package'],task['target_url']) and
                        task['listing_id']==src['store']+':'+task['package'],'invalid catalog locator')
            if rec.get('host_digest_only'):
                require(rec['status']!='ok' and not rec.get('evidence_bindings') and not rec.get('host_payload'),
                        'rejected host response cannot bind evidence')
            elif rec['execution_kind']=='host_attested':
                payload=rec.get('host_payload')
                require(isinstance(payload,dict) and fingerprint(payload)==rec['response_sha256']
                        and payload['task_id']==task['id'] and (payload['status']==rec['status'] or (stage=='host_review' and payload['status']=='ok' and rec['status']=='parser_or_schema_mismatch' and rec['review_admission']['disposition'] in ('unknown','quarantined')))
                        and payload['tool_calls']==rec['tool_calls_reported']
                        and payload.get('source_receipt')==rec.get('source_receipt')
                        and (rec['status']!='ok' or payload['permit_sha256']==fingerprint(asdict(expected))),
                        'host response/permit drift')
                if rec['status']=='ok' and stage=='host_review':
                    from .review_admission import audit as audit_reviews
                    # The envelope is captured before projection. Bind the
                    # complete projected rows only after typed re-admission.
                    require(payload['checkpoint_sha256']==rec.get('host_checkpoint') and
                            rec.get('source_log',{}).get('attempt')==rec['attempt_id'] and
                            rec['source_log'].get('source_receipt')==rec['source_receipt'],
                            'review receipt input drift')
                    audit_reviews(rows,plan['scope'])
                if rec['status']=='ok' and stage=='host_profile':
                    require(rec['pdp_validation']['provenance']['selected_fragment_sha256']==fingerprint(payload['profile']),
                            'profile fragment drift')
        if plan.get('refresh') and task.get('listing_id'):
            require(any(item['listing_id']==task['listing_id'] for item in plan['refresh']['cohort']),
                    'refresh escaped approved cohort')
        require(rec.get('execution_permit')==asdict(expected),'attempt permit inconsistent with reserved task')
    return True

def bind(s,rec):
    rec['execution_permit']=asdict(permit(s,rec))
    if rec['task']['stage'] in ('review','host_review') and not rec['task'].get('page_action'):
        from .review_admission import reserve
        reserve(s,rec)

@dataclass(frozen=True)
class SyntheticReplay:
    """Explicit offline dependency. Callers are trusted code, never deserialize callbacks."""
    fixture: object

    def __call__(self,*args,**kwargs):
        return self.fixture(*args,**kwargs)

class MemoryOpener:
    """Only byte sequences and HTTP statuses. Never delegate to a live opener."""
    def __init__(self, responses):
        self.calls=[]
        self._responses=[]
        for status,mime,body,location in responses:
            require(type(status) is int and type(mime) is str and type(body) is bytes and
                    (location is None or type(location) is str),'invalid replay response')
            self._responses.append((status,mime,body,location))

    def open(self,req,timeout):
        from urllib.error import HTTPError
        from email.message import Message
        from io import BytesIO
        require(self._responses,'replay is exhausted')
        self.calls.append(req)
        status,mime,body,location=self._responses.pop(0)
        headers=Message()
        headers['Content-Type']=mime
        if location:headers['Location']=location
        if status!=200:raise HTTPError(req.full_url,status,'synthetic replay',headers,None)
        res=BytesIO(body);res.headers=headers;res.status=status
        return res

def replay(fixture):
    return SyntheticReplay(fixture)

def require_replay(fixture):
    if type(fixture) is not SyntheticReplay:
        archive_only()

def address(run_id,t):
    from . import competitors,adapters
    from .models import Job
    provider=t['provider']
    if t.get('adapter')=='appstore':
        from .discovery import ENDPOINTS
        from urllib.parse import urlencode
        params={'term':t['query'],'country':t['country'],'entity':'software','limit':t['limit']}
        return ENDPOINTS['appstore']+'?'+urlencode(params),'json',None
    require(provider in ('bazaar','myket'),'no native adapter')
    if t['stage']=='discovery':
        return competitors.search_url(provider,t['query'],t['page']),'html',None
    if t['stage'] in ('profile','exploration'):
        return competitors.app_url(provider,t['package']),'html',None
    if t.get('page_action'):
        require(t['target_url']==competitors.app_url(provider,t['package']),'public locator changed')
        return t['target_url'],'visible-browser-action',None
    require(t['stage']=='review','no native stage')
    job=Job('review','bazaar-reviews' if provider=='bazaar' else 'myket',t['package'],1)
    url,ctype=adapters.address(job,t['page'])
    return url,ctype,adapters.bazaar_payload(job,t['page'],fingerprint(run_id)[:24])

@dataclass
class _Dispatch:
    permit: Permit
    digest: str
    timeout: float
    kind: str
    spent: bool=False
    body_limit: int=8000000

@contextmanager
def dispatch(s, rec, checkpoint, url, content, payload, *, store):
    from .durable_checkpoint import DurableCheckpointStore
    require(type(store) is DurableCheckpointStore and s['inflight'] is rec and checkpoint
            and rec['url']==url and (url,content,payload)==address(s['research_id'],rec['task']),
            'unbound dispatch')
    require(getattr(store,'_dispatch_ticket',None)==(id(rec),checkpoint['chain_sha256']),
            'only the just-reserved attempt can enter transport')
    store._dispatch_ticket=None
    if rec['task']['provider'] in ('bazaar','myket'):
        from .page_analysis import policy
        require(policy(s['plan']) and rec['task']['stage'] in ('discovery','profile','exploration'),
                'native reviews require the verified product page')
    typed=permit(s,rec)
    require(rec['execution_permit']==asdict(typed),'unbound permit')
    head=store._fast_head()
    saved=head['state']
    prior=saved['inflight']
    require(head['receipt']==checkpoint and prior and prior['execution_permit']==asdict(typed)
            and all(prior[k]==v for k,v in rec.items() if k!='timeout_seconds')
            and 0<rec['timeout_seconds']<=prior['timeout_seconds']<=15
            and saved['research110']['execution_kind']==rec['execution_kind']==s['research110']['execution_kind']
            and prior['task']==rec['task'] and saved['plan']['approval_sha256']==s['plan']['approval_sha256'],
            'dispatch requires current durable reservation')
    if rec['execution_kind']=='native_http':
        from .verified_head import durable_reservation
        require(s['plan']['scope']['dataset']=='real' and durable_reservation(store,saved,checkpoint),
                'no synthetic or inconsistent native reservation')
    if 'delivery' in s['plan']:
        from .delivery import window_open
        require(window_open(s),'expired delivery cannot dispatch')
    active=_Dispatch(typed,fingerprint([url,content,payload]),rec['timeout_seconds'],rec['execution_kind'])
    from .resource_meter import ceiling
    active.body_limit=ceiling(rec)
    token=_current.set(active)
    try:
        yield
    finally:
        active.spent=True
        _current.reset(token)

def consume(url,content,payload,timeout=None):
    active=_current.get()
    require(type(active) is _Dispatch and not active.spent and active.kind=='native_http'
            and active.digest==fingerprint([url,content,payload])
            and (timeout is None or type(timeout) in (int,float) and 0<timeout<=active.timeout),
            'archive-only adapter: missing approved one-use schema-5 reservation')
    active.spent=True
    return active.timeout if timeout is None else timeout

def archive_only():
    raise ValueError('legacy archive-only: fresh dispatch requires schema 5 and exact approval')

def read_limit(default):
    active=_current.get()
    return min(active.body_limit,default) if active else default
