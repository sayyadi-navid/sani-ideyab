"""Visible-store continuation. A UI action cannot dispatch through HTTP.
The stable cursor is a chain of rendered window digests, never a guessed URL.
Only a permitted host observing the actual public button may provide a snapshot.
"""
from collections import Counter
from datetime import datetime
from hashlib import sha256
from math import ceil
from .models import fingerprint as fp
from . import public_page as page, staged_budget as sb
from .execution import require
from . import review_snapshot as snapshots

ELIGIBLE={'direct','substitute','adjacent','related_use_unverified'}
POLICY='public-visible-control/1'


def window(rec, scope, dom=None, found=None, application=None):
    """Minimal replayable state. Digest of ordered, subject-bound row content."""
    from .page_analysis import _captured_use as use
    t=rec['task']
    dom=dom or page.Sections(t['provider'],t['package'],rec['pdp_capture'])
    profile=rec['pdp_validation']['parsed_profile']
    desc=dom.description()
    require(desc and desc==profile['description'],'full description not established')
    if application is None: application=use(profile,scope)['application']
    if found is None:found=list(page.occurrences(rec,dom))
    nav=dom.navigation()
    return make_window(profile,desc,application,found,nav)


def make_window(profile,desc,application,found,nav,*,mutable=False):
    ordered=[fp([v.get('text'),v.get('source_id'),v.get('stars'),v.get('version'),v.get('truncated',False)]) if v else None for _,v in found]
    count=nav['declared']
    declared=profile.get('review_count')
    if count is None and type(declared) is int and declared>=0:count=declared
    if not mutable and type(declared) is int and count!=declared:
        nav.update(state='conflicting_review_counts',control=None)
        count=None
    if not mutable and count is not None and count<len(found):
        nav.update(state='conflicting_review_counts',control=None)
    return dict(schema=POLICY,application=application,eligible=application in ELIGIBLE,
                description_sha256=fp(desc),rating_count=profile.get('rating_count'),
                displayed=count,count=len(found),cursor=fp(ordered),atoms=ordered,
                control=nav['control'],state=nav['state'],offset=0,window=1,
                last_added=len(found),pages=1)


def attach(rec,plan):
    try:
        rec['public_window']=window(rec,plan['frontier_scope'])
    except (ValueError,TypeError,KeyError,RecursionError,AssertionError,IndexError):
        rec['public_window_gap']='unsupported_review_container'


def empty_origin(w,store):
    """Empty is a count. Require a positive, product-scoped route to the list."""
    c=w.get('control') or {}
    return (store=='bazaar' and w.get('state')=='more' and w.get('count')==0
            and w.get('atoms')==[] and
            (w.get('schema')==POLICY and w.get('cursor')==fp([]) or
             w.get('schema')==snapshots.VERSION and
             w.get('reconciliation',{}).get('occurrences')==[] and
             w.get('reconciliation',{}).get('snapshot_sha256')==w.get('dom_sha256') and w.get('dom_sha256'))
            and c.get('label') in page.NEXT
            and c.get('button') is True and c.get('disabled') is False and c.get('index') is None
            and not c.get('href'))


def next_task(root,last,scope=None,*,archived=False,review_ticket=None,renewal=None):
    from .research110 import _task
    first=root['task']
    w=last.get('public_window')
    inspect=last is root and first.get('inspect_public_surface') and w and w['state']=='no_public_next_observed'
    if last['status']!='ok' or not w or not (w['control'] or inspect):
        return None
    if not w['count'] and not empty_origin(w,first['provider']):return None
    binding={}
    eligible=w['eligible']
    if review_ticket is not None:
        # Only structural replay here. The authenticated batch verifies listing,
        # profile, model, choice, previous cursor, exact task and route permit.
        require(isinstance(review_ticket,str) and len(review_ticket)==64,'invalid review binding')
        binding['review_ticket']=review_ticket
        eligible=True
    elif scope is not None:
        if archived:
            from .legacy_capture import qualify, VERSION
        else:
            from .application_role import qualify, VERSION
        profile=root['pdp_validation']['parsed_profile']
        projection=qualify(scope,profile['description'],{'application':w['application']})
        eligible=projection['application'] in ELIGIBLE
        if eligible and not w['eligible']:
            binding['application_proof']=fp([VERSION,scope,w['description_sha256'],projection])
    if not eligible:return None
    if w.get('reconciliation'):
        payload=last['page_payload']
        binding['visible_contract']=snapshots.VERSION
        if 'frame' in payload:
            binding['prior_frame_sha256']=payload['frame']['sha256']
        if w['state']=='expand':
            i=w['control']['index']
            binding['subject_atom']=w['atoms'][i]
            if 'frame' in payload:
                from .public_frame import digest
                binding['prior_item_sha256']=digest(payload['frame']['items'][i])
    rebuild=False
    if renewal:
        require(review_ticket and last is not root and set(renewal)=={'kind','proof'} and
                renewal['kind'] in ('rebuild','ui_recovery') and len(renewal['proof'])==64,
                'invalid restart binding')
        binding['renewal']=renewal
        rebuild=renewal['kind']=='rebuild'
    return _task('review',first['provider'],purpose=page.PURPOSE,listing_id=first['listing_id'],**binding,
            package=first['package'],profile_task=first['id'],profile_attempt=root['attempt_id'],
            profile_receipt_sha256=fp(root),target_url=root['pdp_observed_url'],
            target_profile_version=root['pdp_validation']['parsed_profile'].get('version'),
            page_action='open' if last is root or rebuild else w['state'],page=w['pages']+int(not rebuild and last is not root and w['state']=='more'),
            visible_control=w['control'],description_sha256=w['description_sha256'],prior_sha256=fp(last),prior_cursor=w['cursor'],
            session=None if rebuild else (last.get('page_payload') or {}).get('session'),offset=w['count'],
            window=w['window']+1,displayed=w['displayed'],observed_increment=w['last_added'])


def scheduled(s,review_set=None,*,legacy=False,rules=None):
    from . import review_campaign as campaign
    runtime=review_set is None
    from . import review_queue as rq
    if review_set is None:
        review_set=rq.current(s)
        if s['research110']['batches'] and s['status'] in ('running','host_required'):
            rules=campaign.config(s['research110']['batches'][-1])
    recovery=(rules or {}).get('runtime')
    unknown={r['task'].get('listing_id') for r in s['receipts']
             if r['task'].get('page_action') and r['status']=='interrupted_unknown'}
    roots={}; latest={}; stops=snapshots.deferrals(s)
    for rec in s['receipts']:
        t=rec['task']
        if t['stage'] in ('profile','exploration') and rec.get('public_window'):
            roots[t['listing_id']]=rec
        if t.get('page_action'):latest[t['profile_attempt']]=rec
    result=[]
    for lid,root in roots.items():
        if lid in unknown:continue
        last=latest.get(root['attempt_id'],root)
        if last.get('public_overflow') and 'visible_limit' in last.get('timing_reservation',{}):continue
        e=s['registry'].get(lid)
        if (not e or not e.get('profile') or e.get('identity_only') or e['profile_receipt_id']!=root['task']['id']
            or s.get('selection') and e['package'] not in s['selection']['packages']
            or e['provider'] in s['blocked_providers']+s['unavailable_providers']):continue
        if s['plan'].get('delivery',{}).get('resume'):
            from .review_depth import may_continue
            if not may_continue(s,root):continue
        proof=None
        if review_set:
            row=review_set['pages'].get(lid)
            if not row or row['role'] not in rq.FOCUS or row['locator'][-1]!=root['task']['id']:continue
            proof=rq.ticket(review_set,lid)
        stop=stops.get(root['attempt_id'])
        if stop or last['status']!='ok':
            from .review_runtime import recover_task
            task=recover_task(s,root,last,stop,recovery,proof) if proof else None
        else:
            task=next_task(root,last,s['plan']['frontier_scope'],review_ticket=proof)
        if task:result.append(task)
    # Breadth before depth. Once a page is spent, another untouched listing
    # outranks the active tab. Each tab is still strictly listing-bound.
    if review_set:
        ordered=sorted(result,key=lambda t:(t['window'],review_set['pages'][t['listing_id']]['role']!='direct',
                                            t['package'],t['provider']))
        if legacy:
            return ordered
        if runtime and s['research110']['batches']:
            batch=s['research110']['batches'][-1]
            if campaign.config(batch) and s['status'] in ('running','host_required'):
                return campaign.frontier(s,ordered,batch)
            if not campaign.config(batch):
                return ordered
        return campaign.interleave(ordered,review_set['pages'])
    return sorted(result,key=lambda t:(not bool(t.get('session')),t['window'],t['listing_id']))


def duration(receipts,store):
    samples=sorted(r['seconds'] for r in receipts if r['task']['provider']==store
                   and r['task'].get('page_action') and type(r.get('seconds')) in (int,float))
    return dict(seconds=min(120,max(5,ceil(samples[ceil(.9*len(samples))-1])+2)) if samples else 20,
                basis='observed_action_p90_plus_margin' if samples else 'unmeasured_host_planning_prior',n=len(samples))


def forecast(t):
    if not t['visible_control']:
        return dict(actions=1,remaining_text_gap=t['displayed']-t['offset'] if t['displayed'] is not None else None,
                    rows_per_observed_load=None,total_pages=None,known_end=False)
    more=t['visible_control']['index'] is None
    left=t['displayed']-t['offset'] if t['displayed'] is not None else None
    step=t['observed_increment'] if t['window']>3 and t['observed_increment'] else None
    # Unknown upper bounds remain null. An initial visit is distinct from a click.
    est=max(1,ceil(left/step)) if more and step and left is not None else 1
    return dict(actions=est+int(t['page_action']=='open'),remaining_text_gap=left,
                rows_per_observed_load=step,total_pages=None,known_end=False)


def proposal(s,candidates,sel):
    require(all(t.get('page_action') for t in candidates) and not any(sel.get(k) for k in ('allocation','model_seconds','retry_reserve')),
            'public review action needs a separate tranche, no retries or model work')
    from . import review_queue as rq, review_limits
    evidence=sel.get('review_set')
    require(evidence or s['plan'].get('public_technical_target') or s['plan']['scope']['dataset']=='synthetic',
            'prepare and pin a fresh market-review-queue before public review')
    from . import review_campaign as campaign
    mode = 'review_campaign' in sel
    if s['plan']['scope']['dataset']=='real' and evidence:
        c=sel.get('review_campaign',{})
        approved=(s['plan'].get('delivery') or {}).get('routes',{})
        host=c.get('handoff') or {}
        require(mode and (c.get('runtime') or (host and approved.get('host')
                and approved.get('mode') in ('auto','handoff') and approved['host']==host.get('host'))),
                'new real reviews require a verified runner or an explicitly scoped host')
    eligible_count=len(candidates)
    if mode:
        candidates=campaign.scope(sel,candidates)
    estimates=[forecast(t) for t in candidates]
    n=sel.get('requests',min(sb.MAXIMUM['requests'],sum(x['actions'] for x in estimates)))
    require(type(n) is int and 1<=n<=sb.MAXIMUM['requests'],'invalid visible action ceiling')
    targets=candidates if mode else candidates[:n]
    source=Counter(t['provider'] for t in targets)
    if mode:
        source=Counter({sel['providers'][0]:n})
    elif n>len(targets):
        extra=sb._allocate(n-len(targets),Counter(t['provider'] for t in targets))
        source.update(extra)
    rates={k:duration(s['receipts'],k) for k in source}
    amount=sum(rates[k]['seconds']*v for k,v in source.items())
    if mode:
        costs=campaign.forecast(s['receipts'],targets,sel['providers'][0])
        amount=ceil(1.2*(45+costs['estimated_active_action_seconds']))
        if sel['review_campaign'].get('runtime'):
            from .review_runtime import forecast as revised
            costs=revised(costs,s['receipts'],targets,sel['review_campaign']['runtime'])
            require(sel['review_campaign']['runtime']['projection_seconds']<
                    min(sel.get('wall_seconds',amount*2),sel['review_campaign']['elapsed_seconds']),
                    'no active time after report allowance')
        require(n>=2 or any(t['page_action']!='open' or t['provider']=='myket' for t in targets),
                'allow at least one continuation after opening')
    seconds=sel.get('seconds',min(sb.MAXIMUM['seconds'],max(15,amount)))
    records=sel.get('records',min(sb.MAXIMUM['records'],max(100,n*max(20,s['plan']['records_per_product']))))
    delta=sb.validate_budget(dict(requests=n,seconds=seconds,wall_seconds=sel.get('wall_seconds',seconds*2),
        stages={'review':n},per_provider=dict(source),records=records,resources=sel.get('resources',{})))
    require(seconds>=s['research18']['policy']['min_timeout'],'insufficient wall/engine time')
    health=rq.route_context(s,rates,sel)
    caps=review_limits.policy(s,targets,rates,sel,delta)
    if mode and n>1:
        # A single interruption cannot reserve the whole parent in any dimension.
        res=delta['resources']
        caps=dict(caps,seconds=min(caps['seconds'],delta['seconds']//2),
                  wall_seconds=min(caps['wall_seconds'],delta['wall_seconds']//2),
                  records=min(caps['records'],min(delta['records'],res['raw_rows'],res['active'],res['quarantine'])//2),
                  bytes=min(caps['bytes'],res['receive_bytes']//2,res['retain_bytes']//2))
        require(min(caps.values())>0 and caps['seconds']>=s['research18']['policy']['min_timeout'],
                'insufficient capacity for independent actions')
    require(min(delta['resources'][k] for k in ('receive_bytes','retain_bytes','active','raw_rows','quarantine'))>0,
            'visible resources exhausted')
    rule=dict(policy=POLICY,targets=[dict(listing_id=t['listing_id'],profile_receipt_sha256=t['profile_receipt_sha256'],
              first_task=t['id'],first_window=t['window'],url=t['target_url'],provider=t['provider']) for t in targets],
              approval='one public open or verified visible action per reservation, same subject and session only',
              unit='logical visible browser action; HTTP subresources not separately measured',retries=0,
              pricing=rates,forecast=estimates[:len(targets)],eligible=len(candidates),unknown_upper_bound=True)
    rule.update(action_limits=caps,route_check_sha256=fp(health),route_check_basis='host_attestation_only',
                model_sha256=evidence['model_sha256'] if evidence else None,
                queue_sha256=sel.get('queue_sha256'),breadth_first=bool(evidence))
    if mode:
        rule.update(campaign=sel['review_campaign'],breadth_first=False,store_eligible=eligible_count,
                    authorized_target_count=len(targets),
                    scheduling='open_then_continue_round_robin',adaptive_forecast=costs,
                    approval='one exact store and cohort, serial verified actions only, no replay or transfer')
    if mode and sel['review_campaign'].get('runtime'):
        rule.update(basket_sha256=fp(rule['targets']),depth='unknown',
                    approval='supervised single-store turns, explicit renewals only, no unknown replay')
    if mode and sel['review_campaign'].get('runtime',{}).get('transit'):
        rule.update(route_gate=health,route_check_basis='conditional_charged_open',
                    scheduling='check_then_continue_round_robin')
    out=dict(schema_version=sb.VERSION,kind='exact_stage_tranche',selection=sel,delta=delta,
             checkpoint_sha256=sb.state_hash(s),public_review_scope=rule,
             tasks_preview=targets[:30],task_set_sha256=fp(candidates),eligible_task_count=len(candidates),
             expected_kpi=dict(pdp_attempt_upper_bound=0,usable_pdp_guaranteed=False),
             requires_explicit_approval=True,network_calls=0)
    return dict(out,plan_sha256=fp(out))


def allowed(batch,t):
    rule=(batch['approval'].get('plan') or {}).get('public_review_scope') or {}
    if 'campaign' in rule and (t.get('page_action') not in rule['campaign']['actions']
        or rule['campaign']!=batch['approval']['plan']['selection']['review_campaign']):
        return False
    if t.get('renewal'):
        from .review_runtime import policy
        opts=policy(batch)
        kind=t['renewal']['kind']
        if not opts or not ((kind=='rebuild' and t['listing_id'] in opts['rebuild']) or
                            (kind=='ui_recovery' and opts['ui_recovery'])):return False
    source=((batch['approval'].get('plan') or {}).get('selection') or {}).get('review_set')
    if source:
        from .review_queue import ticket,FOCUS
        lid=t['listing_id']
        if lid not in source['pages'] or source['pages'][lid]['role'] not in FOCUS or (
            t.get('review_ticket')!=ticket(source,lid) or source['pages'][lid]['locator'][-1]!=t.get('profile_task')):
            return False
    elif 'review_ticket' in t:return False
    return rule.get('policy')==POLICY and any(
        x['listing_id']==t['listing_id'] and x['profile_receipt_sha256']==t['profile_receipt_sha256']
        and x['url']==t['target_url'] and x['provider']==t['provider'] and
        (t['window']>x['first_window'] or t['window']==x['first_window'] and
         (t['id']==x['first_task'] or bool(t.get('renewal'))))
        for x in rule['targets'])


def admissible(root,prev,rec,scope,*,history=None,_index=None):
    """Replay exact visible action. Return normalized state and the new rows only."""
    from .pdp_validity import validate
    t=rec['task']
    require(t==next_task(root,prev,scope if 'application_proof' in t else None,archived=True,review_ticket=t.get('review_ticket'),renewal=t.get('renewal')),'invalid previous cursor or reused action')
    x=rec['page_payload']
    fresh=rec.get('snapshot_policy')==snapshots.VERSION
    require(fresh or ('snapshot_policy' not in rec and rec.get('public_window',{}).get('schema')==POLICY
            and not prev['public_window'].get('reconciliation')), 'unsupported snapshot version')
    if fresh:require(history is not None,'snapshot history required')
    require(set(x)<={'task_id','checkpoint_sha256','permit_sha256','status','tool_calls','seconds','model_seconds',
                   'source_receipt','captured_at','public','session','observed_url','action','dom','frame','prior_cursor',
                   'control','synthetic','document_status','action_timing'} and
            (('frame' in x and 'dom' not in x and x['document_status'] is None) or
             ('dom' in x and 'frame' not in x and x['document_status']==200)) and x['public'] is True and x['synthetic'] is (scope['dataset']=='synthetic')
            and x['status']=='ok' and x['tool_calls']==1 and x['seconds']==rec['seconds'] and not x.get('model_seconds',0)
            and rec['execution_kind']=='host_attested' and fp(x)==rec['response_sha256']
            and x['permit_sha256']==fp(rec['execution_permit']) and x['task_id']==t['id']
            and x['source_receipt']==rec['source_receipt'] and x['checkpoint_sha256']==rec['host_checkpoint']
            and x['prior_cursor']==t['prior_cursor'] and x['action']==t['page_action'] and x['observed_url']==t['target_url']
            and x['control']==(None if t['page_action']=='open' else t['visible_control'])
            and isinstance(x['session'],str) and 0<len(x['session'])<=128 and (not t['session'] or x['session']==t['session']),
            'visible source, checkpoint or session mismatch')
    capture=datetime.fromisoformat(x['captured_at'])
    require(datetime.fromisoformat(rec['started_at'])<=capture<=datetime.fromisoformat(rec['finished_at']),
            'capture outside reservation')
    if 'frame' in x:
        from .public_frame import read
        found,nav=read(root,prev,rec)
        if fresh:
            from .review_text import confirm
            confirm(rec,prev,found)
        profile=root['pdp_validation']['parsed_profile']
        w=make_window(profile,profile['description'],root['public_window']['application'],found,nav,mutable=fresh)
        if fresh:
            return snapshots.reconcile(root,prev,rec,w,found,x['source_receipt'],history,_index=_index)
        return _replay_v1(root,prev,rec,w,found,x['source_receipt'])
    require('frame' not in prev.get('page_payload',{}),'interleaved public representations')
    dom=x['dom']
    require(isinstance(dom,str) and len(dom.encode())<=8000000,'bad rendered page')
    result=validate(t['provider'],t['package'],dom,expected_url=t['target_url'],observed_url=x['observed_url'],
                    http_status=x['document_status'],observed_at=x['captured_at'],complete_page=True,transport_status='ok',
                    transport_reason=None,url_observation_method='public_host_rendered_dom')
    require(result['usable'],'unbound rendered product')
    p=result['parsed_profile']; initial=root['pdp_validation']['parsed_profile']
    require(all(p.get(k)==initial.get(k) for k in ('store','package','version','name','description')),
            'PDP changed during visible pagination')
    view=dict(rec,pdp_capture=dom,pdp_validation=result,pdp_observed_url=x['observed_url'])
    parsed=page.Sections(t['provider'],t['package'],dom)
    found=list(page.occurrences(view,parsed))
    if fresh:
        require(parsed.description()==p['description'],'incomplete visible description')
        w=make_window(p,p['description'],root['public_window']['application'],found,parsed.navigation(),mutable=True)
    else:w=window(view,scope,parsed,found,root['public_window']['application'])
    require(parsed.groups==1,'ambiguous group')
    stamp=sha256(dom.encode()).hexdigest()
    if fresh:
        if not x['synthetic']:
            require(x['source_receipt']==fp([x['session'],x['permit_sha256'],x['captured_at'],dom]),
                    'rendered DOM not bound to host action')
        return snapshots.reconcile(root,prev,rec,w,found,stamp,history,_index=_index)
    return _replay_v1(root,prev,rec,w,found,stamp)


def _replay_v1(root,prev,rec,w,found,stamp):
    # Only for the independently sealed historic receipts. Never an ingestion fallback.
    require('public_window' in rec and 'snapshot_policy' not in rec,'recorded v1 only')
    t=rec['task']
    prior=prev['public_window']
    old=prior['atoms']; new=w['atoms']
    require(w['state']!='section_missing' and prior['displayed']==w['displayed'],
            'review group or counter drift')
    w.update(window=t['window'],offset=len(old),pages=prior['pages'],last_added=prior['last_added'],
             dom_sha256=stamp)
    if t['page_action']=='open':
        if not old:
            require(prev is root and empty_origin(prior,t['provider']) and t['visible_control']==prior['control']
                    and w['state'] not in ('conflicting_review_counts','disabled_or_unsupported_control'),
                    'unbound empty start')
            if new:
                require(all(new) and len(found)==len(new),'ambiguous first visible window')
                # A hydrated group can render initial rows during the authorized open.
                # Charge each row once. The open itself never proves an end.
                w.update(last_added=len(new))
                return w,found
            require(empty_origin(w,t['provider']) and w['control']==prior['control'],'lost public list control')
            return w,[]
        require(old==new and w['control']==prior['control'],'changed public window')
        return w,[]
    if t['page_action']=='expand':
        i=t['visible_control']['index']
        require(i<len(old) and len(new)==len(old) and old[:i]+old[i+1:]==new[:i]+new[i+1:],
                'expansion modified another row')
        if 'frame' in prev['page_payload']:
            text,star,_,version,rid,_=prev['page_payload']['frame']['items'][i]
            a=dict(text=text,stars=star,version=version,source_id=rid)
            b=found[i][1]
        else:
            before=page.Sections(t['provider'],t['package'],prev['page_payload']['dom'])
            after=page.Sections(t['provider'],t['package'],rec['page_payload']['dom'])
            a=list(before.visible())[i][1]; b=list(after.visible())[i][1]
        require(a and b and found[i][1] and b['text']==found[i][1]['text'] and
                page.clean(b['text']).startswith(page.clean(a['text']).rstrip('… .')) and
                all(a.get(k)==b.get(k) for k in ('source_id','stars','version')), 'not the same visible review')
        if a['text']==b['text'] or b.get('truncated'):
            w.update(state='repeat_or_stalled',control=None)
            return w,[]
        w['offset']=i
        return w,[found[i]]
    require(new[:len(old)]==old,'noncumulative or contradictory review cursor')
    tail=new[len(old):]
    if not tail and not old:
        require(empty_origin(prior,t['provider']) and t['page_action']=='more','no scoped empty list action')
        # An explicit terminal signal after the real list action can confirm
        # an empty public sequence. A missing button or unchanged page cannot.
        if w['state']!='explicit_end' or w['displayed'] not in (0,None):
            w.update(state='repeat_or_stalled',control=None)
        return w,[]
    w.update(pages=prior['pages']+int(bool(tail)),last_added=len(tail))
    if not (set(tail)-set(old)-{None}):
        w.update(state='repeat_or_stalled',control=None)
    return w,found[len(old):]


def ingest(s,record,response,checkpoint,*,_index=None):
    """Do not admit raw host rows, opinions, forged cursors or foreign pages."""
    if record['status']!='ok':return
    record.update(page_payload=response,host_checkpoint=checkpoint,snapshot_policy=snapshots.VERSION)
    t=record['task']
    try:
        root=next(r for r in s['receipts'] if r['attempt_id']==t['profile_attempt'])
        prev=next(r for r in reversed(s['receipts']) if r['task'].get('listing_id')==t['listing_id'] and fp(r)==t['prior_sha256'])
        w,found=admissible(root,prev,record,s['plan']['frontier_scope'],history=s['receipts'],_index=_index)
        record['public_window']=w
        record['received_records']=len(found)
    except (ValueError,TypeError,KeyError,AssertionError,RecursionError,IndexError,StopIteration):
        record.update(status='uncertain_payload',reason='public_subject_structure_or_cursor_mismatch')
        record.pop('public_window',None)
