"""One non-network projection of paid PDP receipts, for both live output and read-only migration."""
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import math
import re
from . import public_page as page, evidence_authority as ea, listing_admission as la, staged_budget as sb
from .models import fingerprint as digest
from .discovery_frontier import classify
from .competitors import normalize
from .review_quality import audit_reviews

PRIOR = ('coverage','competition_landscape','decision_matrix','research_audit','record_budget_accounting',
         'resource_accounting','evidence_disposition','review_dispositions','review_recovery','wizard_text','receipt_sha256')
KEY = 'native_page_analysis'


def require(ok, reason):
    if not ok: raise ValueError('public PDP: '+reason)


def policy(plan):
    return plan.get('page_contract')==page.POLICY


def rank(entry,scope):
    """Only order. No application decision, refusal or dedup by title."""
    obs=entry.get('observations',[])
    hints={normalize(p) for k in ('specific_terms','jobs','audience_terms','category_terms')
           for p in scope.get(k,[]) if isinstance(p,str) and len(normalize(p))>=3}
    tokens=set(w for p in hints for w in p.split() if len(w)>=3)
    phrases=set()
    words=set()
    queries=set()
    for x in obs:
        card=x['card']
        text=' '+normalize(' '.join(str(card.get(k) or '') for k in ('title','snippet','category_hint')))+' '
        phrases.update(h for h in hints if ' '+h+' ' in text)
        words.update(tokens.intersection(text.split()))
        if x.get('query') and not x.get('parent'):queries.add(x['query'])
    primary={normalize(p) for key in ('jobs','specific_terms','category_terms') for p in scope.get(key,[]) if isinstance(p,str)}
    matching=sum(set(h.split())<=words for h in primary if len(h.split())>1)
    return (len(phrases & primary)+matching,len(words),len(queries),int(any(not x.get('parent') for x in obs)),
            -min((x.get('rank',0) for x in obs),default=0))


def seconds(lat,provider):
    # Observed P90 plus pacing, with time for minimum timeout at final reservation.
    return 2+min(15,max(3,lat[provider]['high']))


def agenda(frontier,entries,plan,blocked,selection):
    """One scheduler for live work, wizard previews and immutable archive previews."""
    from .discovery_frontier import schedule
    selected=set((selection or {}).get('packages',()))
    from .study_scope import quarantined
    blocked_ids=quarantined(plan)
    ready=[e for e in entries if not e.get('profile') and e['listing_id'] not in blocked_ids
           and (not selected or e['package'] in selected)]
    weights={e['listing_id']:rank(e,plan['frontier_scope']) for e in ready}
    if plan.get('study_frame',{}).get('kind')=='market':
        from .study_scope import portfolio
        portfolio(entries, ready, weights)
    primary={e['listing_id'] for e in ready if any(not o.get('parent') for o in e['observations'])}
    work=schedule(frontier,len(ready),eligible_ids=list(weights),blocked_sources=blocked,
                  priorities=weights,primary_ids=primary,all_pages=True)
    return [dict(t,stage='profile' if t['initial_cohort'] or t['listing_id'] in primary else 'exploration')
            for t in work]


def schedule_snapshot(report, details):
    plan=report['approved_plan']
    blocked=set(report['blocked_providers']+report['unavailable_providers'])
    entries=report['registry']
    current=report['frontier']['current']
    attempted={a['task']['listing_id']:a for a in report['receipts']
               if a['task']['stage'] in ('profile','exploration')}
    scheduled=agenda(report['frontier'],entries,plan,blocked,report.get('selection'))
    order={t['listing_id']:i for i,t in enumerate(scheduled)}
    tasks={t['listing_id']:t for t in report['pending_tasks'] if t['stage'] in ('profile','exploration')}
    pending=set(tasks)
    retries={k for k in pending if k in attempted and attempted[k].get('retry_decision')=='scheduled'}
    ids=set((report.get('selection') or {}).get('packages',[]))
    first=set((report['frontier'].get('initial_cohort') or {}).get('listing_ids',()))
    lines=[]
    from .study_scope import quarantined
    blocked_ids=quarantined(plan)
    for e in entries:
        lid=e['listing_id']
        c=current[lid]
        rec=attempted.get(lid)
        note=details.get(lid,{})
        stage='profile' if lid in first or any(not o.get('parent') for o in e['observations']) else 'exploration'
        if lid in blocked_ids:status='outside_selection'
        elif ids and e['package'] not in ids or c['disposition']=='user_excluded':status='outside_selection'
        elif note.get('description_complete') and note.get('application_reason')!='shared_copy_not_independent':status='page_read'
        elif rec and (rec['status'] in ('blocked','access_blocked') or rec.get('http_status')==429):status='restricted'
        elif rec:status='retry_pending' if lid in retries else 'unresolved_attempt'
        elif e['provider'] in blocked:status='restricted'
        elif lid in order:status='queued'
        else:status='not_dispatchable'
        lines.append(dict(listing_id=lid,store=e['provider'],package=e['package'],url=e['url'],stage=stage,status=status,initial=lid in first,
                    previous_disposition=c['disposition'],attempt=rec and rec['attempt_id'],
                    outcome=rec and rec['status'],reason='quarantine' if lid in blocked_ids else rec and rec.get('reason') or c['reason'],
                    duplicate_sightings=max(0,len(e['observations'])-1),
                    priority=list(rank(e,plan['frontier_scope'])),**note))
    lat=sb.latency(report)
    queue=sorted((x for x in lines if x['status'] in ('queued','retry_pending')),
                 key=lambda x:(x['status']!='retry_pending',order.get(x['listing_id'],len(order)),x['listing_id']))
    # Keep the frozen discovery denominator visible even when lower priority
    # tasks are added later. This forecast is distinct from execution rights.
    original=sorted((x for x in lines if x['stage']=='profile'),
        key=lambda a:tuple(-s for s in a['priority'])+(a['listing_id'],))
    for i,x in enumerate(original):x['discovery_card_priority']=i+1
    stages=[]
    for i,x in enumerate(queue):
        x['priority_ordinal']=i+1
        secs=seconds(lat,x['store'])
        if not stages or stages[-1]['seconds']+secs>sb.MAXIMUM['seconds'] or stages[-1]['requests']>=sb.MAXIMUM['requests'] or (stages[-1]['requests']+1)*(1+plan['records_per_product'])>sb.MAXIMUM['records']:
            stages.append(dict(lane='pdp',targets=[],retry_slots=0,requests=0,seconds=0,records=0,by_source=Counter(),by_stage=Counter(),first=i+1))
        group=stages[-1]
        group['by_source'][x['store']]+=1
        group['by_stage'][x['stage']]+=1
        group['targets'].append({k:x[k] for k in ('priority_ordinal','listing_id','store','package','url','stage','status')})
        group['retry_slots']+=int(x['status']=='retry_pending')
        group['requests']+=1
        group['seconds']+=secs
        group['records']+=1+plan['records_per_product']
    for g in stages:
        g['seconds']=max(15,math.ceil(g['seconds']))
        g['targets_sha256']=digest(g['targets'])
    active=[x for x in lines if x['status']!='outside_selection']
    gaps=Counter(x['status'] for x in active if x['status']!='page_read')
    review=review_totals(active,report)
    coverage=dict(initial=len(first),initial_read=sum(x['initial'] and x['status']=='page_read' for x in lines),
                  active=len(active),read=len(active)-sum(gaps.values()),outstanding=sum(gaps.values()),
                  ready=len(queue),gaps=dict(gaps),additional_discoveries=len(lines)-len(first),
                  fixed_queue_complete=bool(active) and not gaps,comprehensive=False)

    for g in stages:
        # These public actions are conditional. Actual retry credit still
        # requires exact authority and a recorded transient failure.
        g['potential_retry_count']=min(100,g['requests']-g['retry_slots'])
        g['retry_seconds_upper_estimate']=g['potential_retry_count']*17
        g['additional_visible_review_cost']=None
    return dict(listing_count=len(lines),repeated_sightings=sum(x['duplicate_sightings'] for x in lines),
                by_status=dict(Counter(x['status'] for x in lines)),rows=lines,coverage=coverage,reviews=review,
                priority_only=True,remaining_pdp=len(queue),proposed_tranches=stages,
                time_basis='measured source P90 + pacing, bounds 3..15 s, excludes local work and retries',
                source_observations=lat,unused=report['unused_capacity'],network_authorized=False,
                requires_new_plan_for_legacy=not policy(plan))


def _captured_use(profile,scope):
    """Screen product use separately from the operator of a specific feature.

    Repeated explicit descriptions of a scoped use case justify prioritizing
    feedback. They cannot validate a user role or authorize a feature claim.
    """
    a=classify(scope,dict(title=profile['name'],package=profile['package'],url=profile['url']),profile)
    label=a['classification']
    verdict=label if label!='direct' or la.direct(a) else 'uncertain'
    why=a['reason']
    spans=[]
    if verdict in ('adjacent','uncertain') and not a['exclusion_matches']:
        # Cohort/use matching on positive statements, never on a name or search card.
        from .scope_relevance import ACTIONS, OBJECTS, concept_ids
        audience={normalize(t) for t in scope.get('audience_terms',[]) if len(t)>2}
        specific={normalize(t) for t in scope.get('specific_terms',[]) if len(normalize(t).split())>1}
        jobs=[(concept_ids(t,ACTIONS),concept_ids(t,OBJECTS)) for t in scope['jobs']]
        for m in re.finditer(r'[^.!?؟؛;\n]+',profile['description']):
            line=normalize(m[0])
            if len(line)>400 or re.search(r'\b(?:نه|فقط|نیست\w*|بدون|ندار\w*|نمی\w*|نخواه\w*|به زودی|آموزش|not|no|never|only|read only|coming soon|training)\b',line):continue
            text=' '+line+' '
            if any(' '+t+' ' in text for t in audience) and any(' '+p+' ' in text for p in specific):
                spans.append(dict(kind='use_context',span=list(m.span())))
            ac=concept_ids(line,ACTIONS)
            ob=concept_ids(line,OBJECTS)
            if any(x.intersection(ac) and y.intersection(ob) for x,y in jobs):
                spans.append(dict(kind='operation_mention',span=list(m.span())))
        if len({x['kind'] for x in spans})==2:
            why='scoped_use_and_operation_mentions_actor_unconfirmed'
            verdict='related_use_unverified'
    return dict(application=verdict,application_reason=why,operator_status=a['classification'],
                direct_claim_permitted=False,use_spans=spans,semantic_verified=False)


def use(profile,scope):
    # A sealed source receipt keeps its capture-time classification. Recompute
    # only the application projection, never the feature or operator ledger.
    from .application_role import qualify
    return qualify(scope,profile['description'],_captured_use(profile,scope))


def observe(record,store,pkg,scope,*,current=True,legacy=False):
    raw=record['pdp_capture']
    dom=page.Sections(store,pkg,raw)
    full=dom.description()
    parsed=record['pdp_validation']['parsed_profile']
    note=dict(description_complete=bool(full),description_sha256=digest(full) if full else None,
              description_path=('main/section.descriptionCard/#app-description' if store=='bazaar'
                                else 'main/.description-wrapper excluding title, changes and FAQ') if full else None,
              description_length=len(full or ''),receipt_sha256=digest(record),
              pagination='further_reviews_not_verified',current_version_or_resolution=None,
              more_pages_fetched=0,review_population_coverage=None,
              body_sha256=(record.get('wire') or {}).get('sha256') or record['body_sha256'],
              application='uncertain',application_reason='no_complete_product_description')
    if full:
        note['description_body_sha256']=sha256(full.encode()).hexdigest()
    if full and record['pdp_validation'].get('usable'):
        origin=_captured_use({**parsed,'description':full},scope)
        if legacy:
            from .legacy_capture import qualify
        else:
            from .application_role import qualify
        note.update(qualify(scope,full,origin) if current else origin)
    found=list(page.occurrences(record,dom))
    from .public_walk import window
    if full and record['pdp_validation'].get('usable'):
        if 'public_window' in record:
            w=window(record,scope,dom,found,origin['application'])
            require(w==record['public_window'],'public window origin drift')
        else:
            # The sealed historical profile may still contain the old snippet.
            view=dict(record,pdp_validation=dict(record['pdp_validation'],parsed_profile=dict(parsed,description=full)))
            w=window(view,scope,dom,found,note['application'])
        note['window']=w
    return note,found


def candidate(obs,path,rec,note,scope):
    task=rec['task']
    if not obs or not isinstance(obs['text'],str) or not obs['text'].strip():
        return None,'missing_or_ambiguous_review_structure_or_subject'
    text=obs['text']
    if obs.get('truncated') or not obs.get('verified_punctuation') and re.search(r'(?:…|\.{3,}|نمایش بیشتر|ادامه نظر|read more|show more)\s*$',page.clean(text),re.I):
        return None,'excerpt_or_expand_required'
    if page.PROMOTION.search(page.clean(text)):return None,'promotional_or_external_content'
    if len(text)>30000:return None,'review_length_limit'
    rawdate=obs['date'] if isinstance(obs['date'],str) else None
    version=obs.get('version')
    if type(version) not in (str,int) or not str(version).strip():version=None
    ref=[task['listing_id'],rec['attempt_id'],note['body_sha256'],path]
    return dict(schema_version=1,evidence_id=task['provider']+':page-review:'+digest(ref)[:32],
                source=task['provider'],source_id=obs.get('source_id') or None,url=rec['pdp_observed_url'],
                scope=task['package'],market=scope['market'],dataset=scope['dataset'],kind='review',text=text,
                stars=obs['stars'],version=str(version) if version is not None else None,
                listing_version=rec['pdp_validation']['parsed_profile'].get('version'),
                observed_at=rec['finished_at'],published_at=None,published_at_raw=page.date_input(rawdate),
                source_date_raw=rawdate,representation=page.PURPOSE,structural_path=path,
                author_reference=obs.get('author_path'),visible_path=obs.get('visible_path'),
                rating_conflict=obs.get('rating_conflict',False),
                wire_sha256=note['body_sha256'],receipt_sha256=note['receipt_sha256'],attempt_id=rec['attempt_id'],
                text_sha256=sha256(text.encode()).hexdigest(),
                listing_id=task['listing_id'],current_version_verified=False,independent_author=None,
                resolution=None,trend=None),None


def binding(row,rec,scope):
    t=rec['task']
    b=ea.Authority(ea.VERSION,row['evidence_id'],digest(row['text']),digest(row),t['id'],rec['attempt_id'],
                   rec['budget_authority']['approval_sha256'],scope['market'],scope['platform'],row['source'],
                   t['listing_id'],row['scope'],None,None,None,page.PURPOSE,row['observed_at'],row['version'],
                   row['listing_version'],'review',row['representation'],row['url'],'exact_target_attested',
                   'listing_only',None)
    return dict(asdict(b),receipt_sha256=row['receipt_sha256'],wire_sha256=row.get('wire_sha256'),
                dom_sha256=row.get('dom_sha256'),profile_receipt_sha256=row.get('profile_receipt_sha256'),
                structural_path=row['structural_path'],purpose_limit='needs_and_experience_only')


def review_totals(active,report):
    from .public_walk import duration,forecast
    inspected=[x for x in active if 'review_coverage' in x]
    eligible=[x for x in inspected if x['review_scope']=='eligible']
    tasks=[t for t in report['pending_tasks'] if t.get('page_action')]
    actions=sum(forecast(t)['actions'] for t in tasks)
    estimates={k:duration(report['receipts'],k) for k in {x['store'] for x in active}}
    costs=sum(forecast(t)['actions']*estimates[t['provider']]['seconds'] for t in tasks)
    hints=[x for x in eligible if x.get('next_visible_control') and not x.get('pagination_failure')]
    return dict(visible_control_hints=len(hints),reviewed_pdp=len(inspected),eligible=len(eligible),confirmed_end=sum(x['end_documented'] for x in eligible),
                complete_visible=sum(x['review_coverage']=='END_OBSERVED' for x in eligible),
                observed=sum(x['structural_rows'] for x in inspected),full=sum(x['full_texts'] for x in inspected),
                held=sum(x['held'] for x in inspected),duplicates_within_listing=sum(x['duplicate_occurrences'] for x in inspected),
                pages_seen=sum(x['pages_seen'] for x in inspected),continuation_candidates=len(tasks),
                additional_actions_estimate=actions if tasks else None,seconds_estimate=costs if tasks else None,
                timing=estimates,available_controls=dict(Counter(x['next_status'] for x in inspected)),
                charges=Counter(a['task']['page_action'] for a in report['receipts'] if a['task'].get('page_action')),
                missing_pages=None,total_texts_unknown=True,independent_users=None,market_coverage='PARTIAL')


def gather(parent,extra=0):
    from .application_role import VERSION
    from .public_walk import ELIGIBLE
    from .legacy_capture import VERSION as LEGACY
    legacy=parent.get('application_policy')==LEGACY
    current=legacy or parent.get('application_policy')==VERSION
    require(current or 'application_policy' not in parent,'unknown application policy')
    entries={e['listing_id']:e for e in parent['registry'] if not parent['selection'] or e['package'] in parent['selection']['packages']}
    details={}
    rows=[]
    records={}
    issues=[]
    # Use only unused local record slots from the originating batch. No new
    # transport, refund, changed reservation, or transfer between tranches.
    rooms={}
    for b in parent['execution_audit']['authority']['batches']:
        rooms[b['index']]=b['limits']['resources'].copy()
    from .public_walk import admissible
    for rec in parent['receipts']:
        room=rooms[rec['budget_authority']['batch_index']]
        used=rec.get('resource_used',{})
        if rec.get('status')=='interrupted_unknown' and 'visible_limit' in rec['timing_reservation']:
            used=rec['timing_reservation']['visible_limit']['resources']
        for k in room:
            room[k]=max(0,room[k]-used.get(k,0))
    roots={}
    chains={}
    snapshots={}
    from .review_snapshot import deferrals,advance
    stops=deferrals(parent)
    heads={}
    index={}
    for rec in parent['receipts']:
        t=rec['task']
        lid=t.get('listing_id')
        e=entries.get(lid)
        if not e or not e.get('profile'):continue
        attempt=rec['attempt_id']
        follow=bool(t.get('page_action'))
        if follow:
            if t['profile_attempt'] not in roots:continue
            root=roots[t['profile_attempt']]
            prev=heads[lid]
            require(t['prior_sha256']==digest(prev),'foreign previous window')
            note=details[lid]
            if rec['status']!='ok':
                note['pagination_failure']=dict(status=rec['status'],reason=rec.get('reason'),attempt_id=attempt)
                issues.append(dict(listing_id=lid,attempt_id=attempt,reason=rec.get('reason') or rec['status']))
                continue
            previous=snapshots.get(t['profile_attempt'])
            w,found=admissible(root,prev,rec,parent['approved_plan']['frontier_scope'],
                               history=chains[lid],_index=previous)
            chains[lid].append(rec)
            require(w==rec['public_window'],'public action receipt drift')
            snapshots[t['profile_attempt']]=advance(root,rec,previous or advance(root,root,None))
            heads[lid]=rec
            if w.get('branch'):note.setdefault('session_branches',[]).append(w['branch'])
            if t.get('renewal',{}).get('kind')=='ui_recovery' and 'pagination_failure' in note:
                note.setdefault('resolved_ui_errors',[]).append(note.pop('pagination_failure'))
            note['window']=w
            receipt_note=dict(note,body_sha256=w['dom_sha256'],receipt_sha256=digest(rec))
            view=dict(rec,pdp_validation=root['pdp_validation'],pdp_observed_url=rec['page_payload']['observed_url'])
        else:
            if t['stage'] not in ('profile','exploration') or 'pdp_capture' not in rec:continue
            if e.get('profile_receipt_id')!=t['id']:continue
            if rec['status']!='ok' and not (e.get('identity_only') and e.get('native_identity')):continue
            if rec['execution_kind']=='native_http':
                require(parent['scope']['dataset']=='real' and (rec.get('wire') or {}).get('sha256'),'wire receipt missing')
            else:
                require(parent['scope']['dataset']=='synthetic','synthetic only outside approved wire')
            require(e['provider']==t['provider'] and e['package']==t['package'],'page authority drift')
            try:
                note,found=observe(rec,t['provider'],t['package'],parent['approved_plan']['frontier_scope'],current=current,legacy=legacy)
            except (ValueError,AssertionError,RecursionError,la.Unresolved):
                if rec.get('public_window'):raise
                issues.append(dict(listing_id=lid,attempt_id=attempt,reason='unsupported_page_structure'))
                continue
            if e.get('identity_only'):
                note.update(application='uncertain',application_reason='shared_copy_not_independent',use_spans=[])
            details[lid]=note
            roots[attempt]=heads[lid]=rec
            chains[lid]=[rec]
            view=rec
            receipt_note=note
            w=note.get('window',{})
            note.update(timeline=[],full_texts=0,held=0,unexpanded=0,duplicate_occurrences=0)
            index[lid]=set()
        if rec.get('public_overflow'):
            note['retained_unprocessed']=note.get('retained_unprocessed',0)+rec['public_overflow']
        reconcile=w.get('reconciliation')
        if reconcile:
            note['current_visible']=reconcile['observed']
            if w.get('displayed') is not None and w['displayed']<w['count']:note['count_conflict']=True
            note['continuity_gap']=w['continuity_gap']
            note['unexpanded']=sum(x['kind']=='excerpt' for x in reconcile['occurrences'])
            note['structural_rows']=note['full_texts']+reconcile['added']+reconcile['held']
        else:note['structural_rows']=w.get('count',len(found))
        note['review_state']='observed' if note['structural_rows'] else 'no_structural_reviews_observed'
        note['timeline'].append(dict(attempt_id=attempt,receipt_sha256=digest(rec),operator=t.get('page_action','PDP'),
                         source_digest=receipt_note['body_sha256'],offset=w.get('offset',0),visible=note['structural_rows'],
                         cursor=w.get('cursor'),next=w.get('control'),newly_examined=len(found),state=w.get('state')))
        if reconcile:
            note['timeline'][-1].update(visible=w['count'],reconciliation={k:v for k,v in reconcile.items() if k!='occurrences'})
        room=rooms[rec['budget_authority']['batch_index']]
        for i,(path,obs) in enumerate(found):
            issue=dict(listing_id=lid,attempt_id=rec['attempt_id'],path=path)
            available=room
            if i>=rec.get('public_slots',len(found)) or min(room['raw_rows'],room['active'],room['quarantine'])<=0:
                if not extra:
                    issues.append(dict(issue,reason='local_record_limit_raw_page_preserved'))
                    continue
                extra-=1
                note['retained_unprocessed']=max(0,note.get('retained_unprocessed',0)-1)
                available={'raw_rows':1,'active':1,'quarantine':1}
            available['raw_rows']-=1
            if reconcile:
                decision=reconcile['occurrences'][i]['decision']
                if decision in ('overlap','same_text'):
                    note['snapshot_repeats']=1+note.get('snapshot_repeats',0)
                    continue
                if decision=='conflict':
                    issues.append(dict(issue,reason='conflicting_text_for_review_id'))
                    available['quarantine']-=1
                    continue
            row,error=candidate(obs,path,view,receipt_note,parent['scope'])
            if error:
                if error=='excerpt_or_expand_required' and not reconcile:note['unexpanded']+=1
                issues.append(dict(issue,reason=error))
                available['quarantine']-=1
                continue
            row.update(application_screen=note['application'],use_only='general_experience_not_capability')
            if follow:
                row.update(dom_sha256=row.pop('wire_sha256'),wire_sha256=None,profile_receipt_sha256=digest(root),
                           snapshot_at=rec['page_payload']['captured_at'],capture_method=('host_attested_visible_projection' if 'frame' in rec['page_payload'] else 'host_attested_rendered_dom'),
                           window=t['window'],page=w['pages'],prior_receipt_sha256=t['prior_sha256'])
                if reconcile:
                    row.update(observed_at=rec['page_payload']['captured_at'],snapshot_index=i,
                               occurrence_sha256=reconcile['occurrences'][i]['atom'],snapshot_policy=reconcile['schema'])
                elif t['page_action']=='expand':note['unexpanded']=max(0,note['unexpanded']-1)
            note['full_texts']+=1
            text_id=digest(page.clean(row['text']))
            if text_id in index[lid]:note['duplicate_occurrences']+=1
            index[lid].add(text_id)
            available['active']-=1
            records[row['evidence_id']]=rec
            rows.append(row)
    batches=parent['execution_audit']['authority']['batches']
    evidence=((batches[-1]['approval'].get('plan') or {}).get('selection') or {}).get('review_set') if batches else None
    for lid,n in details.items():
        w=n.pop('window',{})
        stop=stops.get(chains[lid][0]['attempt_id'])
        if stop:
            n['pagination_failure']=dict(status='target_deferred',reason=stop['reason'],task_id=stop['task_id'])
            w={**w,'control':None}
        seen=n['structural_rows']
        failed=n.get('pagination_failure')
        state=failed['status'] if failed else w.get('state','not_verified')
        n['held']=max(0,seen-n['full_texts'])
        gap=None if w.get('displayed') is None else max(0,w['displayed']-n.get('current_visible',seen))
        eligible=bool((n['application'] in ELIGIBLE if current else w.get('eligible'))
                      and w and n['application_reason']!='shared_copy_not_independent')
        if evidence:
            from .review_queue import FOCUS
            judgment=evidence['pages'].get(lid)
            n['initial_review_scope']='eligible' if eligible else 'screening_only'
            n['review_role']=judgment['role'] if judgment else None
            n['review_model_sha256']=evidence['model_sha256']
            eligible=bool(judgment and judgment['role'] in FOCUS)
        end=state=='explicit_end' and len(n['timeline'])>1 and n['timeline'][-1]['operator'] in ('more','expand') and any(step['operator']=='more' for step in n['timeline'])
        complete=(end and gap in (None,0) and not n['held'] and not n['unexpanded']
                  and not n.get('continuity_gap') and not n.get('count_conflict') and not n.get('retained_unprocessed')
                  and not n.get('pagination_failure'))
        n.update(pagination=state,displayed_reviews=w.get('displayed'),rating_count=w.get('rating_count'),
                 review_scope='eligible' if eligible else 'screening_only',pages_seen=0 if state in ('section_missing','not_verified') and not seen else w.get('pages',1),
                 more_pages_fetched=max(0,w.get('pages',1)-1),remaining_pages=0 if complete else None,
                 remaining_text_gap=gap,unique_full_texts=len(index[lid]),next_visible_control=w.get('control'),
                 end_documented=end,review_population_coverage=None,
                 review_coverage='END_OBSERVED' if complete else 'PARTIAL',
                 next_status='stopped' if failed else 'record_ceiling_raw_retained' if n.get('retained_unprocessed') else
                     'not_in_scope_or_uncertain' if not eligible else
                     'complete_visible_sequence' if complete else 'requires_public_browser_and_approval' if w.get('control') else state)
    notes=schedule_snapshot(parent,details)
    return rows,records,issues,notes

def project(base,approval,local=None):
    from .research_intelligence import _project_landscape
    from .decision_scope import _split
    require(KEY not in base and base['approved_plan']['native'] and approval and approval==base['receipt_sha256'],
            'original native receipt and exact authorization required')
    parent=base['coverage']
    old=ea._validate_origin(base,parent['rows'])
    plan=base['approved_plan']
    migrated=not policy(plan)
    if migrated:
        require(not any(rec['task']['provider']=='host' for rec in base['receipts']), 'mixed historic input is read-only')
        require(base['execution_kind']=='native_http' and base['scope']['dataset']=='real'
                and not any(r['task']['stage'] in ('review','host_review') for r in base['receipts'])
                and base['status'] in ('draft_paused','completed','partial','awaiting_user'),
                'only retained, completed PDP responses may be read locally')
    extra=0
    if local is not None:
        before=project(base,approval)
        extra=local['records']
        require(local==local_grant(before,extra),'local row authority drift')
    new,records,issues,queue=gather(base,extra)
    oldrows=parent['rows']
    # A legacy card/short description can never become a fresh product claim.
    retained=[] if migrated else oldrows
    room=max(0,base['budget']['records']+extra-len(retained))
    # Keep all text occurrences in the private collection. Explicitly
    # unrelated applications never contribute to topics or decision claims.
    relevant=[x for x in new if x['application_screen']!='unrelated_evidenced']
    qa=audit_reviews(relevant,max_records=room,per_product_cap=None,
                     min_chars=1,min_tokens=1,public_text=True)
    selected=qa['selected_rows']
    rows=retained+selected
    groups=defaultdict(list)
    from .semantics import cues
    for row in selected:
        groups[cues(row['text'])].append(row['evidence_id'])
    ledger=deepcopy(old['evidence_authority'])
    if migrated:
        ledger['quarantine'].extend(dict(evidence_id=eid,reason='historical_short_description_archive_only')
                                    for eid in ledger['accepted'])
        ledger['accepted']={}
    for row in selected:
        eid=row['evidence_id']
        require(eid not in ledger['accepted'],'collision with existing observation')
        b=binding(row,records[eid],base['scope'])
        ledger['accepted'][eid]=b
        ledger['audit'].append(b)
    ledger['evidence_sha256']=digest(rows)
    ledger['authority_sha256']=digest({k:v for k,v in ledger.items() if k!='authority_sha256'})
    r=dict(base)
    history={k:base[k] for k in PRIOR}
    r.pop('receipt_sha256')
    r[KEY]=dict(contract=page.POLICY,parent_sha256=approval,prior=history,
                network_calls=0,no_research_resume=True,legacy_read_only=migrated,
                worklist=queue,issues=issues,observation_audit=qa,complete_observations=new,
                experience_cues=dict(groups),human_reviewed=False,additional_public_pages=queue['reviews'],
                counts=dict(structural_rows=sum(x.get('structural_rows',0) for x in queue['rows']),
                            candidates=len(new),retained=len(selected),independent_authors=None,
                            duplicate_texts=qa['duplicate_text_count'],issues=len(issues),
                            applications=dict(Counter(x['application'] for x in queue['rows'] if 'application' in x))))
    if base.get('application_policy'):
        # Separate listing-level comparison from adjudicated features.
        r[KEY]['use_comparison']=[{k:x[k] for k in ('listing_id','receipt_sha256','description_sha256',
             'application','application_reason','use_spans','operator_status','direct_claim_permitted','semantic_verified') if k in x}
             for x in queue['rows'] if x.get('status')=='page_read']
    reviews=[x for x in rows if x['kind']=='review']
    stars=Counter(str(x.get('stars') or 'unknown') for x in reviews)
    sources=Counter(x['source'] for x in reviews)
    products=len({x['scope'] for x in reviews})
    dated=sum(bool(x.get('published_at') and x['published_at'][:10]<=x['observed_at'][:10]) for x in reviews)
    c=deepcopy(parent)
    r['coverage']=c
    c.update(rows=rows,evidence_sha256=digest(rows),gate_status='PARTIAL' if rows else 'BLOCKED',
             review_rows=len(reviews),review_product_scopes=products,review_stars=dict(stars),review_providers=dict(sources),
             normalized_dates=dated,date_denominator=len(reviews))
    values={'review_product_scopes':products,'normalized_dates':dated/max(1,len(reviews)),
            **{'star_'+s:n for s,n in stars.items()}}
    if migrated:
        values['direct_candidate_product_scopes']=0
        c['direct_candidate_products']=0
    for key in ('gaps','structural_gaps'):
        c[key]=[dict(g,actual=values.get(g['code'],g['actual'])) for g in c[key]
                if g['code'] not in values or values[g['code']]<g['target']]
        if migrated:c[key].append(dict(code='legacy_full_scope_not_researched',actual=0,target=1))
    c['sample_floor_status']='PARTIAL' if c['structural_gaps'] else 'PASS'
    meta=c['raw_and_retained']
    consumed=len(new)+sum(x['reason']!='local_record_limit_raw_page_preserved' for x in issues if 'path' in x)
    raw=parent['raw_and_retained']['raw_count']+consumed
    meta.update(raw_count=raw,retained_count=len(rows),nonreview_retained=len(rows)-len(reviews))
    if not any(x['kind']=='review' for x in retained):meta['review_quality']=qa
    r['record_budget_accounting']=dict(base['record_budget_accounting'],raw_received=raw,retained=len(rows),
                                       local_pdp_text_rows=consumed)
    r['resource_accounting']=dict(base['resource_accounting'],active_now=len(rows),
                                    local_projection=dict(raw=consumed,active=len(selected),transport_attempts=0))
    if local is not None:
        r[KEY]['local_record_grant']=local
        r['resource_accounting']['local_projection'].update(extra_row_slots=extra,grant_sha256=digest(local))
    r['evidence_disposition']=dict(base['evidence_disposition'],raw=raw,active=len(rows),
                                   empty_reason=None if rows else 'no_admissible_observation')
    r['review_dispositions']=dict(base['review_dispositions'],public_page_observations=len(selected),
                                   public_page_issues=len(issues))
    r['review_recovery']='Review text on the verified page only. No inferred identity, version, resolution or trend.'
    if migrated:
        # No restoration of a paused run, stage credits or a card-based decision.
        r[KEY]['prior_wizard']=base.get('wizard')
        r['wizard']={'options':[],'instruction':'Read-only offline projection. No continuation.'}
    active=[e for e in r['registry'] if not r['selection'] or e['package'] in r['selection']['packages']]
    r['competition_landscape']=_project_landscape(active,rows,r['critical_jobs'],r['scope'],
                                                   strict_listing_identity=True,authority=ledger)
    r['decision_matrix'],r['research_audit']=_split(r)
    from .research110 import decision_text
    # The archived wording was part of the signed projection. Preserve it only for verification.
    r['wizard_text']=decision_text(r,archival='wizard_revision' not in r)
    r['receipt_sha256']=digest(r)
    return r


def summary(r,locale="fa",*,archival=False):
    a=r[KEY]
    work=a['worklist']
    n=a['counts']
    role=n['applications']
    note=''
    if r.get('application_policy'):
        note=(f"By primary use, {role.get('direct',0)} direct and {role.get('substitute',0)} substitutes. Features unconfirmed. "
              if locale=='en' else f"از نظر کاربرد، {role.get('direct',0)} رقیب مستقیم و {role.get('substitute',0)} جایگزین. تأیید قابلیت جداگانه است. ")
    if locale=='en':
        return note+(f"Public review texts retained {n['retained']}/{n['structural_rows']}. Unique authors unknown. "
                f"Unique listings {work['listing_count']}, full descriptions {work['by_status'].get('page_read',0)}, "
                f"remaining PDP requests {work['remaining_pdp']}. Visible review pages {work['reviews']['pages_seen']}, public coverage partial. "
                f"Estimated source time {sum(z['seconds'] for z in work['proposed_tranches'])} seconds. "
                "No extra work is needed to deliver this snapshot.\n")
    return ('\n'+note+f"متن نظر روی صفحه {n['retained']} از {n['structural_rows']}، شمار نویسندگان مستقل نامعلوم. "
            f"شناسه یکتا {work['listing_count']}، صفحه با شرح کامل {work['by_status'].get('page_read',0)}، "
            + (f"در صف {work['remaining_pdp']}، نیازمند تأیید مرحله. " if archival else
               f"صفحهٔ باقی‌مانده در صف {work['remaining_pdp']}. برای تحویل گزارش دریافت تازه لازم نیست. ") +
            f"برآورد زمان منبع {sum(z['seconds'] for z in work['proposed_tranches'])} ثانیه. تعداد صفحه‌های حاوی بخش بررسی نظرها {work['reviews']['pages_seen']}، متن کامل {work['reviews']['full']}، پوشش عمومی ناقص.\n")


def verify(r,rows):
    a=r[KEY]
    require(type(a)==dict and type(a.get('prior'))==dict and set(a['prior'])==set(PRIOR),'invalid parent projection')
    base={k:v for k,v in r.items() if k!=KEY}
    base.update(a['prior'])
    if 'prior_wizard' in a:base['wizard']=a['prior_wizard']
    expected=project(base,a['parent_sha256'],a.get('local_record_grant'))
    require(rows==expected['coverage']['rows'] and digest(expected)==digest(r),'page projection or origin drift')
    return expected['competition_landscape']


def local_grant(r,n):
    require(KEY in r and not r[KEY].get('local_record_grant'),'use the original sealed page projection')
    backlog=[x for x in r[KEY]['issues'] if x['reason']=='local_record_limit_raw_page_preserved']
    require(type(n) is int and 0<n<=min(20000,len(backlog)),'choose only actual held records, maximum 20000')
    return dict(receipt_sha256=r['receipt_sha256'],records=n,ordered_paths_sha256=digest(backlog[:n]),
                network_calls=0,authority='local_held_rows_only',request_credits=0)


def export(parent,approval,path,*,recover_records=None):
    from pathlib import Path
    import json,uuid
    from . import secure_io as io
    if recover_records is None:
        r=project(parent,approval)
    else:
        require(KEY in parent and parent['receipt_sha256']==approval,'explicit sealed projection digest required')
        verify(parent,parent['coverage']['rows'])
        a=parent[KEY]
        base={k:v for k,v in parent.items() if k!=KEY}
        base.update(a['prior'])
        if 'prior_wizard' in a:base['wizard']=a['prior_wizard']
        r=project(base,a['parent_sha256'],local_grant(parent,recover_records))
    dst=Path(path)
    root=dst.with_name('.page-'+uuid.uuid4().hex)
    io.mkdir(root,exclusive=True)
    try:
        for name,data in (('market-report',r),('pdp-queue',r[KEY]['worklist'])):
            io.write(root/(name+'.json'),json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        io.write(root/'public-reviews.jsonl',''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in r[KEY]['complete_observations']))
        io.write(root/'market-evidence.jsonl',''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in r['coverage']['rows']))
        io.move_bundle(root,dst)
    except Exception:
        io.discard(root)
        raise
    return dict(receipt_sha256=r['receipt_sha256'],parent=approval,network_calls=0,**r[KEY]['counts'])
