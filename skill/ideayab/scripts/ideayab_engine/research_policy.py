"""Schema-3 research policies: bounded attempts and frozen sampling.

This module is deterministic and independent of transport. It never authenticates
an identity, infers absence, or grants additional requests. Engine seconds are
monotonic elapsed time within runs, plus attested host durations.
"""
from collections import Counter, defaultdict, deque
from copy import deepcopy
import math
from .models import fingerprint
from . import competitors

VERSION = 'research-policy-1.8-v1'
TRANSIENT_HTTP = {408, 425, 500, 502, 503, 504}
ACCESS_HTTP = {401, 403, 429, 490}


def configure(cfg, plan):
    opts = cfg.get('research_policy', {})
    if not isinstance(opts, dict) or set(opts)-{'retry_delay','retry_jitter','circuit_threshold','retry_reserve','redistribute','min_timeout'}:
        raise ValueError('invalid research policy keys')
    v = {'retry_delay':30, 'retry_jitter':0, 'circuit_threshold':3,
         'retry_reserve':0, 'redistribute':True, 'min_timeout':1, **opts}
    for k,lo,hi in [('retry_delay',30,120),('retry_jitter',0,5),('circuit_threshold',2,8),('retry_reserve',0,100),('min_timeout',1,15)]:
        if type(v[k]) is not int or not lo<=v[k]<=hi:raise ValueError('invalid policy: '+k)
    if type(v['redistribute']) is not bool:raise ValueError('invalid redistribution policy')
    b=plan['budget']; f=plan['coverage_floor']; slots=b['stages']['profile']+b['stages']['exploration']
    if v['retry_reserve']>b['requests']-sum(b['stages'].values()):raise ValueError('retry reserve must fit unallocated budget')
    # Plan is frozen before search. A target is a desired number of selected
    # listing profiles, not an arbitrary ceiling on market discovery. Missing
    # or failed selections remain in the denominator after it is frozen.
    reasons=[]
    if slots < f['direct_products']:reasons.append('profile slots below direct product floor')
    if b['stages']['review']<f['review_products']:reasons.append('review slots below review product floor')
    if plan['native'] and any(b['per_provider'][p]<3 for p in ('bazaar','myket')):reasons.append('provider caps below search/PDP/review path')
    if f['families']>len({q['family'] for q in plan['queries'] if q['stage']=='discovery'}):reasons.append('planned query families below floor')
    if plan['native'] and slots and b['seconds']<slots:reasons.append('engine time below even minimum per-profile envelope')
    return {'version':VERSION, **v,'sample_design':{'planned_profile_slots':slots,'planned_direct_slots':b['stages']['profile'],
        'planned_exploratory_slots':b['stages']['exploration'],'preflight_feasible':not reasons,'infeasible_reasons':reasons,
        'floor_sha256':fingerprint(f),'basis':'profile allocations under initial budget; freeze selected listing IDs after search, keep unselected and exclusions; no census claim',
        'selection_strategy':'source-balanced role lanes; query family and job diversity; distinct package preference; rare high-signal uncertain candidates reserved'},
        'time_scope':'engine monotonic within runs plus host-attested duration; inactive user/model time outside envelope; socket deadline is best effort'}


def initial(policy):
    return {'policy':deepcopy(policy),'tasks':{},'routes':{},'retry_reserve_remaining':policy['retry_reserve'],
            'transfers':[],'sample':None,'sample_extensions':[],'waits':[],'cancelled':False}


def active(s):return 'research18' in s


def endpoint(task):
    group=('search' if 'query' in task else 'pdp' if task['stage'] in ('profile','exploration','host_profile') else 'review')
    return task['provider']+':'+group


def task_state(s,t):return s['research18']['tasks'].get(t['id'],{})


def pending_retry(s):
    if not active(s):return []
    return [v['task'] for v in s['research18']['tasks'].values() if v['state']=='cooldown']


def completed(s):
    return {r['task']['id'] for r in s['receipts'] if not active(s) or task_state(s,r['task']).get('state')!='cooldown'}


def source_wait(s,provider,elapsed):
    until=s.get('research18',{}).get('source_not_before',{}).get(provider,0)
    return until is None or elapsed+1e-9<until


def route_eligible(s,t,elapsed):
    if not active(s):return True
    state=task_state(s,t); route=s['research18']['routes'].get(endpoint(t),{})
    if source_wait(s,t['provider'],elapsed):return False
    if s['research18']['cancelled'] or state.get('state') in ('healthy','exhausted','permanent_unavailable','access_restricted','cancelled'):return False
    if state.get('state')=='cooldown' and elapsed+1e-9<state['eligible_at']:return False
    if route.get('state') in ('exhausted','access_restricted','permanent_unavailable'):return False
    return not (route.get('state')=='cooldown' and elapsed+1e-9<route['eligible_at'])


def begin_attempt(s,t,elapsed):
    a=s['research18']; prev=task_state(s,t); num=prev.get('attempts',0)+1
    route=a['routes'].setdefault(endpoint(t),{'state':'healthy','consecutive_failures':0,'probes':0})
    if route['state']=='cooldown':route['state']='half_open';route['probes']+=1
    a['tasks'][t['id']]={'task':deepcopy(t),'attempts':num,'state':'transient_degraded' if num>1 else 'healthy','last_attempt_started':elapsed}
    return {'attempt_id':fingerprint({'research_id':s['research_id'],'task':t['id'],'attempt':num}), 'attempt_number':num,
            'endpoint':endpoint(t),'route_state_at_dispatch':route['state'],'elapsed_at_dispatch':elapsed}


def classify(s,t,result,rec,elapsed):
    """Record terminal or retryable task outcome; no network side effects."""
    a=s['research18'];state=a['tasks'][t['id']];route=a['routes'][endpoint(t)]
    pol=a['policy']; status=result.status; reason=result.reason or ''; code=result.http_status
    rec.update({'retry_decision':'not_needed','backoff_seconds':0,'failure_class':None,'retry_after':result.retry_after})
    if status=='blocked' or code in ACCESS_HTTP or reason in ('access_challenge','access_redirect','auth_wall','permission_denied','bot_block'):
        state['state']='access_restricted';route['state']='access_restricted';rec['failure_class']='access_restricted';rec['retry_decision']='forbidden'
    elif status=='ok':
        state['state']='healthy';route.update(state='healthy',consecutive_failures=0)
    elif code==404 or status=='invalid':
        state['state']='permanent_unavailable';rec['failure_class']='resource_invalid';rec['retry_decision']='resource_only_no_retry'
    elif reason=='transport_error' or result.retryable or code in TRANSIENT_HTTP or (isinstance(code,int) and 500<=code<=599):
        rec['failure_class']='transient';route['consecutive_failures']+=1
        wait=pol['retry_delay']+int(fingerprint(t['id'])[:4],16)%(pol['retry_jitter']+1)
        allow=True
        if result.retry_after is not None:
            try:wait=max(wait,int(result.retry_after));allow=wait<=300
            except (ValueError,TypeError):allow=False
        if result.retry_after is not None and t['provider'] in ('myket','bazaar'):
            a.setdefault('source_not_before',{})[t['provider']]=elapsed+wait if allow else None
        if route['state']=='half_open':
            route['state']='exhausted';allow=False;rec['retry_decision']='half_open_failed'
        elif route['consecutive_failures']>=pol['circuit_threshold']:
            if route['probes']>=1:route['state']='exhausted';allow=False;rec['retry_decision']='circuit_exhausted'
            else:route.update(state='cooldown',eligible_at=elapsed+wait)
        else:route['state']='transient_degraded'
        if allow and state['attempts']<2 and elapsed+wait+pol['min_timeout']<=s['budget']['seconds']:
            state.update(state='cooldown',eligible_at=elapsed+wait);rec.update(retry_decision='scheduled',backoff_seconds=wait)
        else:
            state['state']='exhausted'
            if rec['retry_decision']=='not_needed':rec['retry_decision']='attempt_or_deadline_limit'
    else:
        state['state']='permanent_unavailable';rec['failure_class']='resource_or_parser_unavailable';rec['retry_decision']='nontransient_no_retry'
    state['last_failure_class']=rec['failure_class'];rec['task_state']=state['state'];rec['route_state']=route['state']


def abandon_inflight(s,t):
    if active(s) and t['id'] in s['research18']['tasks']:
        s['research18']['tasks'][t['id']]['state']='exhausted'
        s['research18']['tasks'][t['id']]['last_failure_class']='interrupted_unknown'


def retry_allocate(s,t):
    """Use explicitly reserved, already authorized requests, not new money."""
    a=s['research18']; b=s['budget']; used=sum(r['task']['stage']==t['stage'] for r in s['receipts'])
    if task_state(s,t).get('state')!='cooldown' or used<b['stages'][t['stage']] or not a['retry_reserve_remaining']:return False
    before=deepcopy(b['stages']);b['stages'][t['stage']]+=1;a['retry_reserve_remaining']-=1
    a['transfers'].append({'from':'reserved_retry','to':t['stage'],'quantity':1,'reason':'scheduled transient retry','task_id':t['id'],'before':before,'after':deepcopy(b['stages']),'expected_gain':'recover one failed read; no guarantee'})
    return True


def redistribute(s,tasks):
    """Transfer only unused search allocation after all planned search tasks finish.
    Never take future review, identity or counter allocations for more discovery.
    Does not enlarge the frozen sample denominator or per-provider/total caps.
    """
    if not active(s) or not s['research18']['policy']['redistribute']:return False
    b=s['budget'];a=s['research18']; used=Counter(r['task']['stage'] for r in s['receipts']); provider=Counter(r['task']['provider'] for r in s['receipts'])
    if len(s['receipts'])>=b['requests']:return False
    legal=[t for t in tasks if t['provider'] not in s['blocked_providers']+s['unavailable_providers'] and a['routes'].get(endpoint(t),{}).get('state') not in ('exhausted','access_restricted','permanent_unavailable') and provider[t['provider']]<b['per_provider'][t['provider']]]
    if any(t['stage']=='discovery' for t in legal):return False
    if b['stages']['discovery']<=used['discovery']:return False
    for stage in ('review','critical','counter','identity','host_critical','host_counter','host_identity'):
        if used[stage]>=b['stages'][stage] and any(t['stage']==stage for t in legal):
            before=deepcopy(b['stages']);b['stages']['discovery']-=1;b['stages'][stage]+=1
            a['transfers'].append({'from':'discovery','to':stage,'quantity':1,'reason':'planned discovery frontier exhausted; address remaining evidence/decision gap','before':before,'after':deepcopy(b['stages']),'expected_gain':'one additional relevant read under original envelope'})
            return True
    return False


def freeze_sample(s,entries):
    """Freeze exact listing denominator once; no post-failure sample shrinkage.
    Use family/job diversity and unique package preference; preserve all raw entries.
    """
    a=s['research18']; design=a['policy']['sample_design']; selected={}; seen_packages=set(); family_counts=Counter(); job_counts=Counter()
    pools={'profile':{'direct_candidate'},'exploration':{'exploration','alternative'}}
    for lane,pool in pools.items():
        quota=design['planned_direct_slots' if lane=='profile' else 'planned_exploratory_slots']
        candidates=[e for e in entries if e['assessment']['pool'] in pool]
        # Exploration: allocate to ambiguous candidates with real job-family
        # retrieval signals, then low recurrence and provider diversity. Search
        # query itself is a lead, not evidence of relevance.
        providers=Counter(); role_counts=Counter()
        for _ in range(min(quota,len(candidates))):
            def score(e):
                fams={o.get('family') for o in e['observations'] if o.get('family')}
                jobs={o.get('target_job_id') for o in e['observations'] if o.get('target_job_id')}
                decisive=len(jobs)+int(bool(fams&{'job','feature','new','synonym','english'}))
                spec=s['plan']['query_spec']; anchors=set(competitors.normalize(' '.join(spec.get('specific_terms',[])+spec.get('jobs',[])+spec.get('synonyms',[]))).split())
                title=set(competitors.normalize(' '.join(str(o['card'].get('title','')) for o in e['observations'][:5])).split())
                partial=len(anchors & title)
                return (providers[e['provider']],role_counts[e['assessment']['role']] if lane=='exploration' else 0,e['package'] in seen_packages,
                        -sum(1 for j in jobs if not job_counts[j]),-sum(1 for f in fams if not family_counts[f]),
                        -(decisive+partial if lane=='exploration' else e['assessment']['score']),
                        len(e['observations']) if lane=='exploration' else -decisive,e['listing_id'])
            e=min(candidates,key=score);candidates.remove(e);providers[e['provider']]+=1;role_counts[e['assessment']['role']]+=1;seen_packages.add(e['package'])
            for o in e['observations']:
                if o.get('family'):family_counts[o['family']]+=1
                if o.get('target_job_id'):job_counts[o['target_job_id']]+=1
            selected[e['listing_id']]={'lane':lane,'reason':'precommitted source/family/job diversity and package preference','assessment_at_selection':deepcopy(e['assessment'])}
    sample={'selected':selected,'eligible_at_freeze':sum(e['assessment']['pool']!='excluded' for e in entries),
            'registry_size_at_freeze':len(entries),'registry_sha256_at_freeze':fingerprint(entries),'floor_sha256':design['floor_sha256'],
            'planned_slots':design['planned_profile_slots'],'selection_count':len(selected),'reason':'freeze before first PDP; unresolved and failed selections remain in denominator'}
    sample['sample_sha256']=fingerprint(sample);a['sample']=sample
    return sample


def selected_profiles(s):
    a=s['research18']; selected=deepcopy((a['sample'] or {}).get('selected',{}))
    for extension in a['sample_extensions']:
        selected.update(extension['selected'])
    return selected


def supplemental_candidates(s,entries):
    # Prospective choices only. No new PDP is permitted until an exact user
    # delta and checkpoint are approved. The original cohort stays immutable.
    if not s['research18']['sample']:return []
    selected=selected_profiles(s);providers=Counter(e['provider'] for e in entries if e['listing_id'] in selected);seen_packages={e['package'] for e in entries if e['listing_id'] in selected}
    candidates=[e for e in entries if e['listing_id'] not in selected and not e.get('profile') and e['assessment']['pool']!='excluded' and e['provider'] not in s['blocked_providers']+s['unavailable_providers']]
    out=[]
    for e in sorted(candidates,key=lambda x:(providers[x['provider']],x['package'] in seen_packages,x['assessment']['pool']!='direct_candidate',-x['assessment']['score'],len(x['observations']),x['listing_id'])):
        out.append((e,'profile' if e['assessment']['pool']=='direct_candidate' else 'exploration'))
    return out


def sample_coverage(s,entries,active_entries):
    a=s['research18']; design=a['policy']['sample_design']; sample=a['sample']; f=s['plan']['coverage_floor']
    plausible=[e for e in active_entries if e['assessment']['pool']!='excluded']; count=sum(bool(e.get('profile')) for e in plausible)
    ids=set(selected_profiles(s)); active_ids={e['listing_id'] for e in active_entries}
    # Narrowing is separately authorized. Original selection remains immutable.
    scoped=ids&active_ids; numerator=sum(bool(e.get('profile')) for e in active_entries if e['listing_id'] in scoped)
    den=len(scoped); ratio=numerator/den if den else 0
    return {'all_plausible_profiled':count,'all_plausible_denominator':len(plausible),'all_plausible_ratio':count/len(plausible) if plausible else 0,
            'selected_profiled':numerator,'selected_denominator':den,'selected_ratio':ratio,'sample_frozen':bool(sample),'sample_sha256':sample.get('sample_sha256') if sample else None,
            'planned_slots':design['planned_profile_slots'],'supplemental_slots':sum(len(x['selected']) for x in a['sample_extensions']),'original_sample_denominator':sample['selection_count'] if sample else 0,'sample_extension_hashes':[x['extension_sha256'] for x in a['sample_extensions']],'initial_plan_feasible':design['preflight_feasible'],'infeasible_reasons':design['infeasible_reasons'],
            'floor_ratio':f['profile_ratio'],'selected_required_profiles':math.ceil(den*f['profile_ratio']),
            'unselected_plausible':sum(e['listing_id'] not in ids for e in plausible),'unselected_reason':'not selected within profile budget, or discovered after cohort freeze; not evidence of absence',
            'independent_verified_products':0,'independent_authors':None}


def render_wizard(offer,coverage,status,used,budget):
    """Real user-facing plain Persian text; host must relay it verbatim or translate faithfully."""
    options=offer['options']; delta=options[0]['delta'];gaps='، '.join(str(g['code']) for g in coverage['gaps'][:12]) or 'داوری مستقل'
    enabled=options[0]['enabled']; narrow=options[1]['enabled']
    alloc='، '.join(f'{k}: {v}' for k,v in delta['stages'].items() if v) or 'ندارد'
    prov='، '.join(f'{k}: {v}' for k,v in delta['per_provider'].items() if v) or 'ندارد'
    return (f'وضعیت پژوهش: {status}؛ علت توقف: {offer["stop_reason"]}. '
            f'مصرف {used}/{budget["requests"]} درخواست. شکاف‌ها: {gaps}.\n'
            f'۱. '+(f'ادامه با {delta["requests"]} درخواست، {delta["seconds"]} ثانیه موتور، {delta["records"]} رکورد اضافه؛ مراحل: {alloc}؛ منابع: {prov}. فقط صف اجرا نشده و منابع مجاز، نتیجه تضمین نیست.' if enabled else 'ادامه با بودجه بیشتر فعلاً در دسترس نیست؛ محدودیت منبع یا نبود کار مجاز با افزایش بودجه رفع نمی‌شود.')+'\n'
            f'۲. '+('محدودکردن دامنه: زیرمجموعه بسته‌های شناسایی‌شده را مشخص کنید؛ ابتدا پیش‌نمایش بدون شبکه و اثر بر پوشش، سپس تأیید.' if narrow else 'محدودکردن به زیرمجموعه موجود فعلاً ممکن نیست؛ دامنه جدید به برنامه جداگانه نیاز دارد.')+'\n'
            '۳. تحویل پیش‌نویس مشروط با همین شواهد و شکاف‌ها؛ بدون درخواست اضافه و با امکان ادامه بعدی.\n'
            'تا انتخاب صریح شما هیچ درخواست تازه‌ای انجام نمی‌شود. افزایش بودجه مجوز عبور از محدودیت دسترسی نیست.')
