"""Schema-4 workload planning and disposition accounting (1.9).

All forecasts are read-only. A forecast is NOT a grant of resources. The caller
must seal each approval against the current checkpoint and exact work plan.
Legacy checkpoints are accepted for offline estimates only.
"""
from collections import Counter, defaultdict, deque
from copy import deepcopy
from enum import Enum
import math
from typing import TypedDict
from .models import fingerprint
from . import research_policy as rp

SCHEMA = 'market-research-1.9-v1'
VERSION = 'workload-1.9-v1'
SAFETY = {'requests':2400,'seconds':14400,'records':20000}
MODELS = ('adaptive','locked_benchmark')
LOCKED = {'requests':150,'seconds':900,'records':600}

class Disposition(str, Enum):
    RELEVANT = 'profiled_relevant'
    ADJACENT = 'profiled_adjacent'
    SUBSTITUTE = 'profiled_substitute'
    SCREENED = 'screened_irrelevant_with_reason'
    MERGED = 'merged_with_evidence'
    PENDING = 'pending_profile'
    UNAVAILABLE = 'source_unavailable'
    BLOCKED = 'access_blocked'
    EXCLUDED = 'user_excluded'
    RETRY = 'retry_pending'
    UNKNOWN = 'unknown_due_to_incomplete_evidence'

class WorkUnit(TypedDict):
    id: str
    provider: str
    stage: str
    endpoint: str
    kind: str
    condition: str
    listing_id: str | None
    estimated_records: int


def active(s):
    return s.get('schema_version') == SCHEMA and 'research19' in s


def initial_policy(cfg, plan):
    mode=cfg.get('budget_mode','adaptive')
    if mode not in MODELS:
        raise ValueError('budget_mode must be adaptive or locked_benchmark')
    if mode=='locked_benchmark' and {k:plan['budget'][k] for k in LOCKED}!=LOCKED:
        raise ValueError('locked benchmark requires exact 150/900/600 initial envelope')
    return {'version':VERSION,'mode':mode,'coverage_target':'all_eligible_listings' if plan['scope']['depth']!='quick' else 'explicit_quick_sample',
            'batch_safety':dict(SAFETY),'requires_exact_initial_approval':True,
            'latency_prior_seconds':{'native':[2.0,5.0,15.0],'host':[3.0,8.0,25.0]},
            'local_processing_prior_seconds':{'listing':[.001,.004,.02],'record':[.001,.004,.02],'cell':[.0005,.002,.01]},
            'semantic_model_time_seconds':None,'pricing':None,'time_policy':'serial reads + spacing; host/model/user wall time not enforceable; no market census'}


def initial_envelope(plan, retry_reserve=0):
    """A discovery-first batch proposed from the declared jobs/queries/floors.

    This is a starting proposal, not a globally fixed research ceiling. After
    discovery the actual backlog is estimated; continuation requires consent.
    """
    from .market_research import STAGES, STORES
    q=Counter(x['stage'] for x in plan['queries']); f=plan['coverage_floor']; native=plan['native']
    d=dict.fromkeys(STAGES,0)
    if native:
        d.update(discovery=q['discovery']*(1+plan['pages_per_query']),
                 critical=q['critical']*2,counter=q['counter']*2,identity=q['identity']*2,
                 profile=max(f['direct_products'],f['review_products'])*2,
                 exploration=max(f['families'],len(f['required_strata'])),
                 review=f['review_products']*(1+plan['review_pages']))
    d.update(host_discovery=q['discovery'],host_profile=f['direct_products'],host_critical=q['critical'],
             host_counter=q['counter'],host_identity=q['identity'],host_review=q['discovery'] if not native or plan['scope']['platform']=='mixed' else 0)
    # Refresh remains the old comparison workflow, not a new monitor run.
    if plan['scope']['mode']=='refresh':d=dict.fromkeys(STAGES,0)
    room=SAFETY['requests']-retry_reserve; cap=dict.fromkeys(STAGES,0)
    # Initial phased allocation, even with a very large query plan.
    while room>0 and any(cap[k]<v for k,v in d.items()):
        for k in STAGES:
            if room and cap[k]<d[k]:cap[k]+=1;room-=1
    total=max(1,sum(cap.values())+retry_reserve)
    native_n=sum(cap[k] for k in STAGES if not k.startswith('host_'))
    host_n=sum(cap[k] for k in STAGES if k.startswith('host_'))
    return {'requests':total,'seconds':min(SAFETY['seconds'],max(30,math.ceil(native_n*17+host_n*25+retry_reserve*50))),
            'records':min(SAFETY['records'],max(1,native_n+host_n+cap['review']*plan['records_per_product'])),
            # caps per provider are maxima; global cap still binds sum of calls
            'per_provider':{**dict.fromkeys(STORES,min(total,native_n+retry_reserve)),'host':min(total,host_n)},'stages':cap}


def initial(policy):
    return {'policy':deepcopy(policy),'universe':{},'approved_initial':None,'batches':[],
            'workload_revisions':[],'locked_snapshot':None,'extensions':{},'plan_mode':policy['mode']}


def eligible_from_assessment(a):
    return a['pool']!='excluded'


def safe_rank(entry, rank):
    """An explicit negative and positive clue is ambiguous, not a cheap rejection.

    Name-only hits never become an exclusion without a recorded conflict.
    Existing lexical classification is a lead, not semantic evidence.
    """
    if rank['pool']=='excluded':
        positive=bool(rank.get('domain_matches') or rank.get('job_matches'))
        supported=bool(rank.get('exclusion_matches') or rank.get('reason')=='kind_conflict' and rank.get('kind'))
        if positive or not supported:
            return {**rank,'pool':'exploration','role':'uncertain','reason':'conflicting_or_insufficient_exclusion_signal'}
    return rank


def remember(s, entries):
    """Append-only universe. Eligibility can grow; it never silently shrinks."""
    if not active(s):return
    ledger=s['research19']['universe']
    for e in entries:
        lid=e['listing_id'];a=e['assessment'];eligible=eligible_from_assessment(a)
        first=ledger.get(lid)
        if first is None:
            ledger[lid]={'listing_id':lid,'provider':e['provider'],'package':e['package'],'first_observation_sha256':fingerprint(e['observations'][0]),
                         'first_eligible':eligible,'ever_eligible':eligible,'initial_assessment':deepcopy(a),'first_observed_at':e['observations'][0].get('observed_at')}
        elif eligible and not first['ever_eligible']:
            first['ever_eligible']=True
            first['eligibility_revision']={'reason':'new plausible evidence','observation_sha256':fingerprint(e['observations'][-1]),'assessment':deepcopy(a)}


def lane_index(s):
    lanes={}
    for r in s['receipts']:
        t=r['task']
        if t['stage'] in ('profile','exploration') and t.get('package'):
            lanes.setdefault(t['provider']+':'+t['package'],t['stage'])
    if rp.active(s):
        for lid,x in rp.selected_profiles(s).items():lanes.setdefault(lid,x['lane'])
    return lanes


def lane_for(s,e,lanes=None):
    lanes=lane_index(s) if lanes is None else lanes
    return lanes.get(e['listing_id'],'profile' if e['assessment']['pool']=='direct_candidate' else 'exploration')


def dispositions(s, entries):
    from .market_research import _active, _task
    old=not active(s); u={} if old else s['research19']['universe']; out=[]
    receipts=defaultdict(list)
    for r in s['receipts']:
        t=r['task']
        if t['stage'] in ('profile','exploration') and t.get('package'):receipts[t['provider']+':'+t['package']].append(r)
    blocked=set(s['blocked_providers']);unavailable=set(s['unavailable_providers']); routes=s.get('research18',{}).get('routes',{})
    states=s.get('research18',{}).get('tasks',{}); selected=rp.selected_profiles(s) if rp.active(s) else {};lanes=lane_index(s)
    for e in entries:
        lid=e['listing_id'];a=e['assessment'];prof=bool(e.get('profile'));p=e['provider'];eligible=a['pool']!='excluded';ever=u.get(lid,{}).get('ever_eligible',eligible)
        rs=receipts[lid]; lane=lane_for(s,e,lanes); t=_task(lane,p,package=e['package']);ts=states.get(t['id'],{})
        if not _active(s,e):st=Disposition.EXCLUDED;why='explicit_user_scope_selection'
        elif prof:
            st={'direct_candidate':Disposition.RELEVANT,'adjacent_candidate':Disposition.ADJACENT,'substitute_candidate':Disposition.SUBSTITUTE,'unrelated_candidate':Disposition.SCREENED}.get(a['role'],Disposition.UNKNOWN)
            why='profiled_'+a['reason']
        elif not eligible:
            st=Disposition.SCREENED;why=a['reason']
        elif p in blocked or routes.get(p+':pdp',{}).get('state')=='access_restricted':st=Disposition.BLOCKED;why='access_restricted_no_bypass'
        elif ts.get('state')=='cooldown':st=Disposition.RETRY;why='bounded_retry_pending'
        elif p in unavailable or routes.get(p+':pdp',{}).get('state') in ('exhausted','permanent_unavailable') or ts.get('state') in ('exhausted','permanent_unavailable'):
            st=Disposition.UNAVAILABLE;why='route_or_task_unavailable'
        elif rs and ts.get('state')!='cooldown':st=Disposition.UNKNOWN;why='attempted_without_usable_profile'
        else:st=Disposition.PENDING;why='awaiting_authorized_profile_slot'
        out.append({'listing_id':lid,'package':e['package'],'provider':p,'market':e.get('market'),'platform':e.get('platform'),'url':e['url'],
                    'disposition':st.value,'reason':why,'eligible_now':eligible,'ever_eligible':ever,'profiled':prof,'in_scope':_active(s,e),'selected':lid in selected,
                    'role':a['role'],'assessment':deepcopy(a),'independently_verified':False,'observation_count':len(e['observations']),
                    'support_sha256':fingerprint(e['profile'] if prof else e['observations']),
                    'attempt_ids':[r.get('attempt_id',r['task']['id']) for r in rs]})
    if len({x['listing_id'] for x in out})!=len(s['registry']) or len(out)!=len(s['registry']):raise ValueError('listing accounting drift')
    if not old and not set(u)<=set(s['registry']):raise ValueError('candidate universe lost listing')
    return out


def disposition_metrics(s,rows):
    from .market_research import STORES
    count=Counter(x['disposition'] for x in rows)
    scoped=[x for x in rows if x['in_scope']];eligible=[x for x in rows if x['ever_eligible']];target=[x for x in eligible if x['in_scope']];current=[x for x in scoped if x['eligible_now']]
    unresolved=[x for x in target if not x['profiled'] and x['disposition']!=Disposition.SCREENED.value]
    by_store={}
    for p in STORES:
        ps=[x for x in rows if x['provider']==p];es=[x for x in ps if x['ever_eligible']];by_store[p]={'listings':len(ps),'eligible':len(es),'profiled_eligible':sum(x['profiled'] for x in es),'remaining':sum(x['provider']==p for x in unresolved),'dispositions':dict(Counter(x['disposition'] for x in ps))}
    excluded=[x for x in rows if x['disposition']==Disposition.SCREENED.value]
    # Reproducible sample for an independent reviewer. Not proof of correctness.
    sample=sorted(excluded,key=lambda x:fingerprint({'seed':'exclusion-audit-v1','id':x['listing_id']}))[:min(20,len(excluded))]
    return {'universe_count':len(rows),'universe_sha256':fingerprint(sorted(x['listing_id'] for x in rows)),
            'initial_or_ever_eligible':len(eligible),'active_ever_eligible':len(target),'profiled_ever_eligible':sum(x['profiled'] for x in eligible),
            'uninspected_ever_eligible':sum(not x['profiled'] for x in eligible),'ever_eligible_profile_ratio':sum(x['profiled'] for x in eligible)/len(eligible) if eligible else 0,
            'current_eligible_in_scope':len(current),'current_profiled_in_scope':sum(x['profiled'] for x in current),'current_profile_ratio':sum(x['profiled'] for x in current)/len(current) if current else 0,
            'actionable_or_blocked_uninspected_in_scope':len(unresolved),'unresolved_by_reason':dict(Counter(x['disposition'] for x in unresolved)),
            'unresolved_listing_ids':[x['listing_id'] for x in unresolved], 'all_dispositions':dict(count),'by_provider':by_store,
            'all_eligible_profiled_or_validly_screened':not unresolved and bool(target),'scope_excluded_by_user':sum(not x['in_scope'] for x in rows),'unique_package_groups':len({(x['market'],x['platform'],x['package']) for x in rows}),'raw_observations':sum(x['observation_count'] for x in rows),
            'exclusion_audit':{'status':'pending_independent_review','population':len(excluded),'sample':[{'listing_id':x['listing_id'],'reason':x['reason'],'support_sha256':x['support_sha256']} for x in sample], 'borderline_sample':[{'listing_id':x['listing_id'],'reason':x['reason'],'support_sha256':x['support_sha256']} for x in sorted((r for r in rows if r['role']=='uncertain'),key=lambda r:fingerprint({'seed':'borderline-v1','id':r['listing_id']}))[:20]]},
            'market_representative':False,'verified_independent_products':0,'denominator_note':'ever eligible preserved; current comparable subset separate; no silent deletion; blocked and unavailable not profiled'}


def _legal(s,t):
    if s.get('inflight') and s['inflight']['task']['id']==t['id']:return False
    p=t['provider'];rs=s.get('research18',{}).get('routes',{}).get(rp.endpoint(t),{});ts=rp.task_state(s,t) if rp.active(s) else {}
    return p not in s['blocked_providers']+s['unavailable_providers'] and rs.get('state') not in ('exhausted','access_restricted','permanent_unavailable') and ts.get('state') not in ('exhausted','access_restricted','permanent_unavailable','cancelled','healthy')


def _unit(t, kind='ready', condition='logical task pending', records=0, lid=None):
    return {'id':t['id'],'provider':t['provider'],'stage':t['stage'],'endpoint':rp.endpoint(t) if t['provider']!='host' else 'host:'+t['stage'],
            'kind':kind,'condition':condition,'listing_id':lid or (t['provider']+':'+t['package'] if t.get('package') and t['provider']!='host' else t.get('listing_id')),'estimated_records':records}


def work_units(s,entries,rows,pending):
    """Known requests + explicitly conditional future requests; never fetch here.

    One PDP/listing, no assumed batch API. Reviews and verification dependent on
    future PDP relevance are estimates, not already queued physical requests.
    """
    from .market_research import _task, _used
    done=_used(s);out={};by_lid={e['listing_id']:e for e in entries};pdps={};lanes=lane_index(s)
    for t in pending:
        if not _legal(s,t):continue
        if t['stage'] in ('profile','exploration'):
            lid=t['provider']+':'+t['package'];pdps[lid]=t
        out[t['id']]=_unit(t,records=s['plan']['records_per_product'] if t['stage']=='review' else 1 if t['stage'] in ('profile','exploration') or t['provider']=='host' else 0)
    # Historical schema-3 sample omitted these from its executable frontier.
    for x in rows:
        if x['disposition'] not in (Disposition.PENDING.value,Disposition.RETRY.value) or not x['in_scope']:continue
        e=by_lid[x['listing_id']];t=pdps.get(e['listing_id']) or _task(lane_for(s,e,lanes),e['provider'],package=e['package'])
        if t['id'] in done and rp.task_state(s,t).get('state')!='cooldown':continue
        if _legal(s,t):
            pdps[e['listing_id']]=t;out[t['id']]=_unit(t,records=1)
    # A pending PDP is necessary, but its follow-up depends on actual scope.
    # Do not duplicate current review pages or exact host job tasks.
    job_specs=s['plan']['critical_jobs']; scope=s['plan']['scope'];planned_groups=set()
    for lid,t in pdps.items():
        e=by_lid[lid];p=t['provider'];pkg=e['package']
        role=e['assessment']['role']
        if role not in ('direct_candidate','uncertain','adjacent_candidate','substitute_candidate'):continue
        if role in ('direct_candidate','uncertain'):
            for page in range(1,(s['plan']['review_pages'] if p=='bazaar' else 1)+1):
                rt=_task('review',p,package=pkg,page=page)
                if rt['id'] not in done and _legal(s,rt):out.setdefault(rt['id'],_unit(rt,'conditional' if page==1 else 'high_only','PDP confirms direct relevance; later pages only with marginal yield',s['plan']['records_per_product'],lid))
        if 'host' not in s['blocked_providers']+s['unavailable_providers'] and scope['mode']!='refresh':
            # Host names/URLs unknown before profile. Conditional units are not dispatchable task IDs.
            group=(e['market'],e['platform'],pkg); duplicate_group=group in planned_groups;planned_groups.add(group)
            for st,jobid in [('host_profile',None)]+[(st,j['id']) for j in job_specs for st,key in [('host_critical','queries'),('host_counter','counter_queries'),('host_identity','identity_queries')] if j.get(key)]:
                token=fingerprint({'future_profile':lid,'stage':st,'job':jobid})[:32]
                out.setdefault(token,{'id':token,'provider':'host','stage':st,'endpoint':'host:'+st,'kind':'high_only' if duplicate_group else 'conditional','condition':'PDP relevant; exact official source/job search still needed; base plans shared package lookup, high preserves separate storefront verification','listing_id':lid,'estimated_records':1})
    # Review pagination after first successful page is only a high estimate.
    return list(out.values())


def _quantile(values,q):
    if not values:return None
    v=sorted(values); return v[min(len(v)-1,max(0,math.ceil(q*len(v))-1))]


def latency(s):
    samples=defaultdict(list)
    for r in s['receipts']:
        n=r.get('seconds');t=r['task'];host=t['provider']=='host'
        if isinstance(n,(int,float)) and math.isfinite(n) and n>=0 and (not host or r.get('tool_calls_reported',0)>0):
            endpoint='host:'+t['stage'] if host else rp.endpoint(t); samples[endpoint].append(float(n))
    return samples


def estimate(s, entries, pending):
    rows=dispositions(s,entries);metrics=disposition_metrics(s,rows);units=work_units(s,entries,rows,pending);samples=latency(s)
    modes=s.get('research19',{});policy=modes.get('policy',{});priors=policy.get('latency_prior_seconds',{'native':[2,5,15],'host':[3,8,25]})
    stage={};routes={};bounds={'low':0.0,'base':0.0,'high':0.0};counts=Counter();records=Counter();by_provider=Counter()
    retry_sample=sum(r.get('attempt_number',1)>1 for r in s['receipts'] if r['task']['provider']!='host');native_attempts=sum(r['task']['provider']!='host' for r in s['receipts']); retry_ratio=retry_sample/max(1,native_attempts-retry_sample)
    for u in units:
        p=u['provider'];st=u['stage'];ep=u['endpoint'];kind=u['kind'];q=samples.get(ep,[]);prior=priors['host' if p=='host' else 'native'];spacing=0 if p=='host' else 2
        if q:
            low=_quantile(q,.25);base=_quantile(q,.5);high=max(_quantile(q,.9),base)
            # An injected fake clock may legitimately report zero; host zero or
            # very short attested duration is weak calibration, not free reads.
            if len(q)<3 or (p=='host' and base<.5):high=max(high,prior[2]);base=max(prior[1],base);low=min(low,base)
        else:low,base,high=prior
        r=routes.setdefault(ep,{'samples':len(q),'low':low,'base':base,'high':high,'basis':'measured receipt duration' if q else 'explicit planning prior','spacing_seconds':spacing})
        v=stage.setdefault(st,{'remaining_requests':dict.fromkeys(bounds,0),'remaining_engine_seconds':dict.fromkeys(bounds,0.0),'estimated_records':dict.fromkeys(bounds,0),'provider_base_requests':{},'ready_requests':0,'conditional_requests':0})
        v['ready_requests']+=kind=='ready';v['conditional_requests']+=kind!='ready'
        for k,t in zip(bounds,(low,base,high)):
            included=kind=='ready' or (kind=='conditional' and k!='low') or k=='high'
            if not included:continue
            v['remaining_requests'][k]+=1;v['remaining_engine_seconds'][k]+=t+spacing;v['estimated_records'][k]+=u['estimated_records'];counts[k]+=1;bounds[k]+=t+spacing;records[k]+=u['estimated_records']
            if k=='base':v['provider_base_requests'][p]=v['provider_base_requests'].get(p,0)+1;by_provider[p]+=1
    native_base=sum(u['provider']!='host' and u['kind']!='high_only' for u in units)
    native_high=sum(u['provider']!='host' for u in units)
    retries={'low':0,'base':math.ceil(native_base*min(.5,max(.05,retry_ratio))), 'high':math.ceil(native_high*min(1,max(.15,retry_ratio*2)))}
    # Existing scheduled retries are already in ready queue. Additional reserve is conditional.
    for k in bounds:
        counts[k]+=retries[k];bounds[k]+=retries[k]*(0 if k=='low' else 7 if k=='base' else 17)
    pending_waits=[max(0,t.get('eligible_at',0)-s['elapsed_seconds']) for t in s.get('research18',{}).get('tasks',{}).values() if t.get('state')=='cooldown']
    # Serial tasks can occupy cooldown; add max uncovered wait as high scenario only.
    bounds['high']+=max(pending_waits,default=0)+ (30 if retries['high'] else 0)
    used=Counter(r['task']['stage'] for r in s['receipts']);native_seconds=sum(r.get('seconds') or 0 for r in s['receipts'] if r['task']['provider']!='host');host_seconds=sum(r.get('seconds') or 0 for r in s['receipts'] if r['task']['provider']=='host');wait_seconds=sum(x.get('actual_seconds',0) for x in s.get('research18',{}).get('waits',[]))
    for st in set(s['budget']['stages'])|set(used):
        v=stage.setdefault(st,{'remaining_requests':dict.fromkeys(bounds,0),'remaining_engine_seconds':dict.fromkeys(bounds,0.0),'estimated_records':dict.fromkeys(bounds,0),'provider_base_requests':{},'ready_requests':0,'conditional_requests':0})
        v.update(actual_requests=used[st],actual_contact_seconds=round(sum(r.get('seconds') or 0 for r in s['receipts'] if r['task']['stage']==st),3),approved_stage_cap=s['budget']['stages'].get(st,0))
    for v in stage.values():v['remaining_engine_seconds']={k:round(n,3) for k,n in v['remaining_engine_seconds'].items()}
    raw=len(s['raw_rows']);cells=len({(e['market'],e['platform'],e['package']) for e in entries if e['assessment']['pool']!='excluded'})*len(s['plan']['critical_jobs']);proc={};pp=policy.get('local_processing_prior_seconds',{'listing':[.001,.004,.02],'record':[.001,.004,.02],'cell':[.0005,.002,.01]})
    for i,k in enumerate(bounds):proc[k]=round(len(rows)*pp['listing'][i]+(raw+records[k])*pp['record'][i]+cells*pp['cell'][i],3)
    budget_entries=len(s['receipts'])+int(s.get('inflight') is not None)
    remaining={k:max(0,s['budget'][k]-v) for k,v in [('requests',budget_entries),('seconds',s['elapsed_seconds']),('records',raw)]}
    pdp=[u for u in units if u['stage'] in ('profile','exploration') and u['kind']=='ready'];pdp_ids={u['listing_id'] for u in pdp}
    nblocked=sum(x['ever_eligible'] and x['in_scope'] and not x['profiled'] and x['listing_id'] not in pdp_ids and x['disposition']!=Disposition.SCREENED.value for x in rows)
    result={'schema_version':VERSION,'mode':modes.get('plan_mode','legacy_read_only_estimate'),'checkpoint_payload_sha256':fingerprint(s),'registry_sha256':fingerprint(s['registry']),
            'disposition_metrics':metrics,'pdp_remaining_lower_bound':len(pdp_ids),'unresolved_without_current_read_route':nblocked,
            'work_units':units,'work_units_sha256':fingerprint(units),'per_stage':stage,'latency_routes':routes,'base_requests_by_provider':dict(by_provider),
            'retry_reserve_estimate':retries,'remaining_requests':dict(counts),'total_requests':{k:budget_entries+counts[k] for k in bounds},
            'remaining_engine_seconds':{k:round(bounds[k],3) for k in bounds},'total_engine_seconds':{k:round(s['elapsed_seconds']+bounds[k],3) for k in bounds},
            'estimated_local_processing_seconds':proc,'host_model_seconds':None,'semantic_annotation_time_seconds':None,'wall_time_full_chain_seconds':None,
            'remaining_record_volume_estimate':dict(records),'cost_money':None,'actual':{'budget_entries':budget_entries,'committed_entries':len(s['receipts']),'physical_native_calls':sum(r.get('execution_kind')=='native_http' and r.get('status')!='interrupted_unknown' for r in s['receipts']),
                        'fixture_transport_calls':sum(r.get('execution_kind')=='injected_transport' and r.get('status')!='interrupted_unknown' for r in s['receipts']),'unknown_inflight_or_interrupted':sum(r.get('status')=='interrupted_unknown' for r in s['receipts'])+int(s.get('inflight') is not None),
                        'host_actual_calls_attested':sum(r.get('tool_calls_reported',0) for r in s['receipts']),'host_closed_zero_call':sum(r['task']['provider']=='host' and r.get('tool_calls_reported',0)==0 for r in s['receipts']),
                        'host_reserved_pending':int(bool(s.get('inflight') and s['inflight'].get('execution_kind')=='host_reserved')),'retry_attempts':retry_sample,'status_counts':dict(Counter(r['status'] for r in s['receipts'])),'engine_seconds':s['elapsed_seconds'],'native_contact_seconds':round(native_seconds,3),'host_attested_seconds':round(host_seconds,3),'explicit_wait_seconds':round(wait_seconds,3),'other_elapsed_seconds':round(max(0,s['elapsed_seconds']-native_seconds-host_seconds-wait_seconds),3),'raw_rows':raw},
            'approved_envelope':deepcopy(s['budget']),'remaining_envelope':remaining,'coverage_target':policy.get('coverage_target','legacy replay full plausible cohort estimate'),
            'feasible_inside_current_envelope':counts['base']<=remaining['requests'] and bounds['base']<=remaining['seconds'] and records['base']<=remaining['records'] and nblocked==0 and all(used[st]+v['remaining_requests']['base']<=s['budget']['stages'].get(st,0) for st,v in stage.items()) and all(by_provider[p]+sum(r['task']['provider']==p for r in s['receipts'])<=s['budget']['per_provider'].get(p,0) for p in by_provider),
            'estimated_batches_by_operational_safety':max(math.ceil(counts['base']/SAFETY['requests']),math.ceil(bounds['base']/SAFETY['seconds']),math.ceil(records['base']/SAFETY['records'])) if counts['base'] else 0,
            'estimation_basis':['one physical PDP per listing; no batching assumed','low=known tasks; base includes first dependent reviews and scoped official/job searches; high adds potential pagination','potential relevance and review availability are unverified; not an expected market count','serial route-specific duration and spacing; no overlap double count; conditional wait/retry estimate','raw intake cap is conservative; retained records separately capped by legacy ledger','local processing is a disclosed planning prior; independent model/reviewer time and total wall-clock unknown','forecast cannot authorize requests; blocked/unavailable not cured by budget']}
    # Ensure keys exist even when the frontier is empty.
    for k in bounds:
        result['remaining_requests'].setdefault(k,0);result['remaining_record_volume_estimate'].setdefault(k,0)
    return {**result,'plan_sha256':fingerprint(result)}


def record_revision(s, forecast, reason):
    if not active(s):return
    hist=s['research19']['workload_revisions']; small={k:deepcopy(forecast[k]) for k in ('plan_sha256','registry_sha256','pdp_remaining_lower_bound','remaining_requests','total_engine_seconds','remaining_engine_seconds','per_stage','actual','estimated_batches_by_operational_safety','remaining_record_volume_estimate','feasible_inside_current_envelope')}
    if hist and hist[-1]['plan_sha256']==small['plan_sha256']:return
    revision={'sequence':len(hist)+1,'reason':reason,'previous_revision_sha256':hist[-1]['revision_sha256'] if hist else None,**small}
    revision['revision_sha256']=fingerprint(revision);hist.append(revision)


def proposal(s, forecast):
    """Allocate an exact, bounded next batch across actual and conditional gaps.

    Only a *proposal*. Conditional allocations may go unused if PDP disproves
    relevance. Retain approved leftovers and do not enlarge a provider secretly.
    """
    from .market_research import STAGES, PROVIDERS
    b=s['budget'];rem=forecast['remaining_envelope'];units=forecast['work_units'];st=dict.fromkeys(STAGES,0);pv=dict.fromkeys(PROVIDERS,0)
    empty={'requests':0,'seconds':0,'records':0,'stages':st,'per_provider':pv}
    if s.get('inflight') or s.get('research18',{}).get('cancelled') or not units:return {'enabled':False,'delta':empty,'batch_tasks':[],'reason':'close outstanding reservation/attempt first' if s.get('inflight') else 'no allowed pending work; access restrictions or exhausted task frontier','resource_plan_sha256':forecast['plan_sha256']}
    # Each batch carries only the unspent approved capacity + explicit delta.
    max_calls=max(0,SAFETY['requests']-rem['requests']);max_time=max(0,SAFETY['seconds']-math.ceil(rem['seconds']));max_records=max(0,SAFETY['records']-rem['records'])
    available_time=rem['seconds']+max_time;available_records=rem['records']+max_records
    used_s=Counter(r['task']['stage'] for r in s['receipts']);used_p=Counter(r['task']['provider'] for r in s['receipts'])
    old_s={k:max(0,b['stages'][k]-used_s[k]) for k in STAGES};old_p={k:max(0,b['per_provider'][k]-used_p[k]) for k in PROVIDERS}
    groups=defaultdict(deque)
    for u in units:
        if u['kind']=='high_only':continue
        groups[(u['stage'],u['provider'])].append(u)
    # Balance by stage and provider. Profiles first in each cycle; preserve
    # identity/counter/review and host slots even if they depend on future PDP.
    priority=['profile','exploration','review','host_critical','host_identity','host_counter','critical','identity','counter','host_profile','host_review','discovery','host_discovery']
    keys=sorted(groups,key=lambda x:(priority.index(x[0]),x[1]));weights={'profile':4,'exploration':4,'review':2};selected=[];cost=0.0;record_cost=0;st_used=Counter();p_used=Counter();native_n=0
    while keys and len(selected)<rem['requests']+max_calls:
        next_keys=[]
        for k in keys:
            q=groups[k]
            for _ in range(weights.get(k[0],1)):
                if not q:break
                u=q[0];ep=u['endpoint'];lat=forecast['latency_routes'][ep];price=max(1.0,lat['base']+lat['spacing_seconds']);rr=u['estimated_records']
                if len(selected)>=rem['requests']+max_calls or cost+price>available_time or record_cost+rr>available_records:break
                q.popleft();selected.append(u);cost+=price;record_cost+=rr;st_used[u['stage']]+=1;p_used[u['provider']]+=1;native_n+=u['provider']!='host'
            if q and len(selected)<rem['requests']+max_calls and cost+max(1.0,forecast['latency_routes'][q[0]['endpoint']]['base']+forecast['latency_routes'][q[0]['endpoint']]['spacing_seconds'])<=available_time and record_cost+q[0]['estimated_records']<=available_records:next_keys.append(k)
        if not next_keys:break
        keys=next_keys
    # Additional stage slots cannot exceed additional global capacity. Existing
    # stage allocations are not silently reassigned here. Include only enough
    # extra total entries to accommodate added stage caps and retry reserve.
    for k in STAGES:st[k]=max(0,st_used[k]-old_s[k])
    for k in PROVIDERS:pv[k]=max(0,p_used[k]-old_p[k])
    # Sum(stage cap) can include unused old slots. Those remain authorized but
    # count toward allocation. Shrink proposed batch if needed, never increase
    # beyond batch safety. Time/records can be increased separately.
    free_unallocated=max(0,b['requests']-sum(b['stages'].values())-s.get('research18',{}).get('retry_reserve_remaining',0))
    needed=max(0,len(selected)-rem['requests'],sum(st.values())-free_unallocated)
    while needed>max_calls and selected:
        u=selected.pop();st_used[u['stage']]-=1;p_used[u['provider']]-=1;price=max(1.0,forecast['latency_routes'][u['endpoint']]['base']+forecast['latency_routes'][u['endpoint']]['spacing_seconds']);cost-=price;record_cost-=u['estimated_records'];native_n-=u['provider']!='host'
        st={k:max(0,st_used[k]-old_s[k]) for k in STAGES};pv={k:max(0,p_used[k]-old_p[k]) for k in PROVIDERS};needed=max(0,len(selected)-rem['requests'],sum(st.values())-free_unallocated)
    retry=min(max(0,max_calls-needed),math.ceil(native_n*.05));needed+=retry
    seconds=min(max_time,max(0,math.ceil(cost+retry*37-rem['seconds'])))
    records=min(max_records,max(0,record_cost-rem['records']))
    delta={'requests':needed,'seconds':seconds,'records':records,'stages':st,'per_provider':pv}
    # An extra provider allocation may be needed even with existing global cap.
    from .market_research import _pending,_can
    existing_can=any(_can(s,t,s['elapsed_seconds']) for t in _pending(s))
    enabled=bool(selected and (existing_can or any(delta[k] for k in ('requests','seconds','records')) or any(st.values()) or any(pv.values())))
    return {'enabled':enabled,'delta':delta,'retry_reserve_delta':retry,'batch_tasks':[u['id'] for u in selected],
            'batch_stage_counts':dict(st_used),'batch_provider_counts':dict(p_used),'expected_pdp_upper_bound':sum(u['stage'] in ('profile','exploration') for u in selected),'conditional_count':sum(u['kind']!='ready' for u in selected),
            'remaining_work_after_batch_lower_bound':max(0,forecast['remaining_requests']['low']-sum(u['kind']=='ready' for u in selected)),
            'resource_plan_sha256':forecast['plan_sha256'],'reason':'balanced proposed batch; conditional work may not execute; additional batch consent required' if enabled else 'current budget or safety leaves no useful additional allocation; inspect pending work/access'}


def authorize_initial(s, approval):
    if not active(s):return
    a=s['research19'];p=s['plan']; expected=p['approval_sha256']
    if a['approved_initial'] is not None:
        if approval is not None and approval!=expected:raise ValueError('initial plan binding mismatch')
        return
    if approval!=expected:raise ValueError('exact initial plan approval required; run market-plan and obtain explicit consent')
    a['approved_initial']={'approval_sha256':expected,'budget':deepcopy(s['budget']),'mode':a['plan_mode']}
    a['batches'].append({'batch':1,'approved_envelope':deepcopy(s['budget']),'approved_plan_sha256':expected,'start_requests':len(s['receipts']),'start_engine_seconds':s['elapsed_seconds'],'start_raw_records':len(s['raw_rows']),'transfer_start':len(s['research18']['transfers'])})


def apply_choice(s,decision,opt):
    a=s['research19'];d=opt['delta'];b=deepcopy(s['budget']);
    if decision.get('resource_plan_sha256')!=opt.get('resource_plan_sha256') or decision.get('delta')!=d:raise ValueError('exact workload-plan and delta approval required')
    if a['plan_mode']=='locked_benchmark' and a['locked_snapshot'] is None and any(d[k] for k in ('requests','seconds','records')):
        a['locked_snapshot']={'checkpoint_sha256':decision['checkpoint_sha256'],'budget':deepcopy(b),'used_requests':len(s['receipts']),'engine_seconds':s['elapsed_seconds'],'raw_rows':len(s['raw_rows']),'registry_sha256':fingerprint(s['registry'])}
        a['plan_mode']='adaptive_extension_after_locked'
    for k in ('requests','seconds','records'):b[k]+=d[k]
    for k in ('stages','per_provider'):
        for j in b[k]:b[k][j]+=d[k][j]
    used={'requests':len(s['receipts']),'seconds':s['elapsed_seconds'],'records':len(s['raw_rows'])}
    if any(b[k]-used[k]>SAFETY[k] for k in SAFETY) or sum(b['stages'].values())>b['requests'] or any(v>b['requests'] for v in b['per_provider'].values()):raise ValueError('batch safety or approved allocation invalid')
    s['budget']=b;s['status']='running';s['stop_reason']=None
    s['research18']['retry_reserve_remaining']+=opt.get('retry_reserve_delta',0)
    a['batches'].append({'batch':len(a['batches'])+1,'approved_plan_sha256':opt['resource_plan_sha256'],'approval_checkpoint_sha256':decision['checkpoint_sha256'],'approved_delta':deepcopy(d),'approved_envelope':deepcopy(b),'start_requests':used['requests'],'start_engine_seconds':used['seconds'],'start_raw_records':used['records'],'transfer_start':len(s['research18']['transfers'])})


def select_extension(s,t,e):
    if not active(s) or t['stage'] not in ('profile','exploration'):return
    lid=e['listing_id'];a=s['research19']
    if lid in rp.selected_profiles(s):return
    info={'lane':t['stage'],'reason':'within approved envelope; appended before physical PDP, never changes initial selection','assessment_at_selection':deepcopy(e['assessment'])}
    extension={'selected':{lid:info},'approved_batch':len(a['batches']),'task_id':t['id']}
    extension['extension_sha256']=fingerprint(extension);s['research18']['sample_extensions'].append(extension);a['extensions'][lid]=extension['extension_sha256']


def redistribute(s,tasks,elapsed):
    """Consume only already-authorized slack; transfer from completed search
    stages if no legal task remains. Preserve review/identity/host reserves.
    """
    from .market_research import STORES
    b=s['budget'];a=s['research18'];used=Counter(r['task']['stage'] for r in s['receipts']);providers=Counter(r['task']['provider'] for r in s['receipts'])
    if len(s['receipts'])>=b['requests'] or len(s['raw_rows'])>=b['records'] or elapsed+3>b['seconds']:return False
    legal=[t for t in tasks if _legal(s,t) and providers[t['provider']]<b['per_provider'][t['provider']]]
    eligible=[t for t in legal if t['provider'] in STORES and rp.route_eligible(s,t,elapsed) and used[t['stage']]>=b['stages'][t['stage']]]
    if not eligible:return False
    target=eligible[0];to=target['stage'];free=b['requests']-sum(b['stages'].values())-a['retry_reserve_remaining'];donor=None
    if free>0:donor='unallocated_approved'
    else:
        for src in ('discovery','critical','counter','identity'):
            if src!=to and b['stages'][src]>used[src] and not any(t['stage']==src for t in legal):donor=src;break
    if donor is None:return False
    before=deepcopy(b['stages'])
    if donor!='unallocated_approved':b['stages'][donor]-=1
    b['stages'][to]+=1
    a['transfers'].append({'from':donor,'to':to,'quantity':1,'reason':'legal pending work; approved slack or exhausted discovery/critical stage; protected review and host reserves','task_id':target['id'],'before':before,'after':deepcopy(b['stages']),'expected_gain':'one eligible pending read, not guaranteed evidence'})
    return True


def freeze_sample(s, entries):
    """Select initial authorized slots in stable balanced queues, not a ceiling.

    New candidates append to the universe; extensions retain initial digest.
    Use family/job/provider lanes and rare ambiguous leads without recurrence bias.
    """
    a=s['research18'];design=a['policy']['sample_design'];selected={};seen=set()
    pools={'profile':{'direct_candidate'},'exploration':{'exploration','alternative'}}
    for lane,pool in pools.items():
        quota=design['planned_direct_slots' if lane=='profile' else 'planned_exploratory_slots'];groups=defaultdict(deque)
        for e in entries:
            if e['assessment']['pool'] not in pool:continue
            fams=sorted({o.get('family') or 'unknown' for o in e['observations']});jobs={o.get('target_job_id') for o in e['observations'] if o.get('target_job_id')}
            score=(e['package'] in seen,-len(jobs),-e['assessment']['score'],len(e['observations']) if lane=='exploration' else 0,e['listing_id'])
            # Stable provider/family/role strata; ambiguity remains provisional.
            group=(e['provider'],e['assessment']['role'],fams[0] if fams else 'unknown')
            groups[group].append((score,e))
        for group,q in groups.items():groups[group]=deque(e for _,e in sorted(q,key=lambda x:x[0]))
        keys=sorted(groups);provider_counts=Counter();role_counts=Counter();n=0
        while keys and n<quota:
            group=min(keys,key=lambda k:(provider_counts[k[0]],role_counts[k[1]],k));e=groups[group].popleft();n+=1;seen.add(e['package']);provider_counts[e['provider']]+=1;role_counts[e['assessment']['role']]+=1
            selected[e['listing_id']]={'lane':lane,'reason':'initial immutable source/job/family/role sample; full universe remains queued','assessment_at_selection':deepcopy(e['assessment'])}
            if not groups[group]:keys.remove(group)
    sample={'selected':selected,'eligible_at_freeze':sum(e['assessment']['pool']!='excluded' for e in entries),'registry_size_at_freeze':len(entries),'registry_sha256_at_freeze':fingerprint(entries),'floor_sha256':design['floor_sha256'],'planned_slots':design['planned_profile_slots'],'selection_count':len(selected),'reason':'initial authorized sample before PDP; all eligible remain in frontier'}
    sample['sample_sha256']=fingerprint(sample);a['sample']=sample;return sample


def validate_authority(s):
    """Detect budget drift across approvals and stage-only transfers.

    Hashes ensure reproducibility, not identity of the person confirming. No
    network is authorized if approvals/receipts or allocation do not reconcile.
    """
    if not active(s):return
    a=s['research19'];batch=a['batches'];approval=a['approved_initial']
    if not approval:
        if s['receipts'] or s.get('inflight'):raise ValueError('unapproved research has receipts')
        return
    if not batch or approval['approval_sha256']!=s['plan']['approval_sha256'] or approval['budget']!=s['plan']['budget']:raise ValueError('invalid initial approval')
    last=batch[-1];expected=deepcopy(last['approved_envelope']);stages=expected['stages']
    for transfer in s['research18']['transfers'][last.get('transfer_start',0):]:
        if transfer.get('before')!=stages:raise ValueError('stage transfer chain drift')
        stages=deepcopy(transfer['after'])
    expected['stages']=stages
    if expected!=s['budget']:raise ValueError('approved resource envelope drift')
    b=s['budget'];used=Counter(r['task']['stage'] for r in s['receipts']);providers=Counter(r['task']['provider'] for r in s['receipts'])
    if len(s['receipts'])>b['requests'] or any(n>b['stages'][k] for k,n in used.items()) or any(n>b['per_provider'][k] for k,n in providers.items()) or sum(b['stages'].values())>b['requests']:raise ValueError('resource usage or stage allocation exceeds approved envelope')
