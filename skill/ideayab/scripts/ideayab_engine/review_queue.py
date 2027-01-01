"""A sealed, offline bridge from the product judgment to a fresh review tranche.

The report is never a grant. Roles are re-derived from source spans on the same
store listing. Historical capture decisions and preview receipts are immutable.
"""
from collections import Counter, defaultdict
from datetime import datetime
import re
from .models import fingerprint as fp
from .execution import require
from . import competition_model as cm, staged_budget as sb

POLICY = 'evidence-bound-visible'
FOCUS = ('direct', 'substitute')


def _hex(x):
    return isinstance(x, str) and re.fullmatch('[0-9a-f]{64}', x) is not None


def _pages(s):
    return {lid:e for lid,e in s['registry'].items()
            if e.get('profile') and not e.get('identity_only') and
            (not s.get('selection') or e['package'] in s['selection']['packages'])}


def _origins(s):
    return {r['task']['listing_id']:r for r in s['receipts']
            if r['task']['stage'] in ('profile','exploration') and r.get('public_window')}


def _shared(entries):
    by_text = defaultdict(set)
    for e in entries.values():
        by_text[' '.join(e['profile']['description'].casefold().split())].add(e['package'])
    return by_text


def _evaluate(entry, row, shared):
    text = entry['profile']['description']
    quotes = [dict(start=i,end=j,quote=text[i:j]) for i,j in row['spans']]
    claims = [dict(aspect=d,value=v,actor=a,polarity=p,refs=refs)
              for d,v,a,p,refs in row['claims']]
    decision = cm.resolve(text,dict(quotes=quotes,judgments=claims,reason=row['reason']))
    if len(shared[' '.join(text.casefold().split())])>1 or row['copy_hold']:
        return 'uncertain'
    return decision['role']


def validate(s, source):
    """Called again by stage verification and by choose, before a new batch."""
    require(s['plan'].get('native') and s['plan'].get('public_controls')
            and not s['plan'].get('public_technical_target') and not s['inflight']
            and s['status'] in ('awaiting_user','draft_paused','narrowed_paused'),
            'requires a paused native case, no outstanding action')
    require(source['policy']==POLICY and source['binding']['checkpoint_sha256']==sb.state_hash(s)
            and source['binding']['scope_sha256']==fp(s['plan']['scope'])
            and all(_hex(source[k]) for k in ('model_sha256','reviewed_sha256'))
            and _hex(source['binding']['receipt_sha256'])
            and _hex(source['binding']['evidence_sha256']), 'stale role source')
    entries = _pages(s)
    require(entries and set(entries)==set(source['pages']), 'missing, added or inactive listing')
    roots = _origins(s)
    shared = _shared(entries)
    for lid,row in source['pages'].items():
        e = entries[lid]
        root = roots.get(lid)
        p = e['profile']
        require(row['locator']==[lid,e['provider'],e['package'],e['url'],p.get('version'),
                                 fp(p['description']),e['profile_receipt_id']]
                and (not root or root['task']['id']==e['profile_receipt_id'])
                and type(row['copy_hold']) is bool
                and _evaluate(e,row,shared)==row['role'], 'review listing/role drift')
    return fp(source)


def ticket(source,lid):
    return fp([POLICY,source['model_sha256'],source['binding'],lid,source['pages'][lid]])


def current(s):
    batches=s['research110']['batches']
    if not batches:return None
    plan=batches[-1]['approval'].get('plan') or {}
    return plan.get('selection',{}).get('review_set')


def unresolved(s):
    """Latest public action requiring a fresh route check, per origin.

    Only a later successful public observation on a different, permitted
    subject can restore this route. Blocking is independent and always wins.
    """
    waiting={}
    for r in s['receipts']:
        t=r['task']
        if not t.get('page_action'):continue
        if r['status']=='interrupted_unknown':
            waiting[t['provider']]=r
        elif r['status']=='ok' and (not r.get('route_gate') or (
                r['route_gate']['verified_by'] and not r['route_gate']['halted'])):
            pending=waiting.get(t['provider'])
            if (pending and t.get('listing_id') and pending['task'].get('listing_id')
                    and pending['task']['listing_id']!=t['listing_id']):
                waiting.pop(t['provider'],None)
    return waiting


def _proof(s, model, receipt, pin):
    from .product_report import bind, reference_index, admission
    from .report_quality import report_hash
    from .decision import section_hashes
    from .product_report import VERSION
    from . import delivery_analysis as da
    if model['schema_version']==da.VERSION:
        require(receipt.get('delivery_policy') and model==da.build(receipt,model['proposal']),
                'delivery model drift')
    require(model['schema_version'] in (VERSION,da.VERSION) and model['outcome']=='advisory_only'
            and model['external_calls_authorized'] is False and model['scheduler_authorized'] is False
            and model['bindings']==section_hashes(model['sections'])
            and model['sections']['review']['mode']=='all_listings_contextual'
            and model['sections']['evidence']['accepted_sha256']==receipt['coverage']['evidence_sha256']
            and model['sections']['evidence']['source_sha256']==model['proposal_sha256'],
            'only a bound advisory planning model can propose roles')
    require(_hex(pin) and pin==model['model_sha256']==report_hash(
            {k:v for k,v in model.items() if k!='model_sha256'})
            and model['input_binding']==bind(receipt)
            and receipt['checkpoint_sha256']==sb.state_hash(s)
            and receipt['receipts']==s['receipts']
            and receipt['receipt_sha256']==fp({k:v for k,v in receipt.items() if k!='receipt_sha256'}),
            'unbound model or receipt')
    scope=receipt['scope']
    rows=receipt['coverage']['rows']
    admission(receipt,rows,scope['market'],scope['dataset'],scope['mode'])
    pp,index=reference_index(receipt,rows)
    doc=model['sections']
    reviewed=doc['evidence']['pages']
    require(doc['scope']==scope and set(reviewed)==set(pp)==set(_pages(s))
            and set(doc['evidence']['experience'])==set(index), 'incomplete model')
    source=dict(policy=POLICY,binding=bind(receipt),model_sha256=pin,
                reviewed_sha256=doc['prd']['reviewed_sha256'],pages={})
    for lid,entry in _pages(s).items():
        page,raw=reviewed[lid],pp[lid]
        require(all(page[k]==raw[k] for k in ('listing_id','package','store','url','profile',
                    'receipt_sha256','description_sha256')), 'model profile drift')
        for span in page['use_spans']:cm.span(raw['profile']['description'],span)
        source['pages'][lid]=dict(
            locator=[lid,raw['store'],raw['package'],raw['url'],raw['profile'].get('version'),
                     raw['description_sha256'],entry['profile_receipt_id']],
            role=page['application'],reason=page['application_reason'],
            copy_hold=raw.get('application_reason')=='shared_copy_not_independent',
            spans=[[x['start'],x['end']] for x in page['use_spans']],
            claims=[[x[k] for k in ('aspect','value','actor','polarity','refs')] for x in page['judgments']])
    validate(s,source)
    return source


def inventory(s, receipt, model, pin):
    from .public_walk import scheduled
    source=_proof(s,model,receipt,pin)
    roots=_origins(s)
    current_tasks=scheduled(s,source)
    ready={v['listing_id']:v for v in current_tasks}
    old={t['listing_id'] for b in s['research110']['batches']
         for t in (b['approval'].get('plan') or {}).get('public_review_scope',{}).get('targets',[])}
    notes={x['listing_id']:x for x in receipt['native_page_analysis']['worklist']['rows']}
    previous=defaultdict(list)
    for r in s['receipts']:
        if r['task'].get('page_action'):previous[r['task']['listing_id']].append(r)
    waiting=unresolved(s)
    from .review_snapshot import deferrals
    deferred={v['listing_id']:v['reason'] for v in deferrals(s).values()}
    results=[]
    for lid,row in sorted(source['pages'].items()):
        e=s['registry'][lid]
        n=notes[lid]
        root=roots.get(lid)
        last=previous[lid][-1] if previous[lid] else None
        window=((last or root or {}).get('public_window') or {})
        store=e['provider']
        reason=n.get('pagination') or window.get('state','unverified')
        if row['role'] not in FOCUS:reason='outside_competition'
        elif store in s['blocked_providers']+s['unavailable_providers']:reason='source_stopped'
        elif any(r['status']=='interrupted_unknown' for r in previous[lid]):reason='unknown_no_replay'
        elif lid in deferred:reason=deferred[lid]
        elif last and last['status']!='ok':reason='target_'+last.get('runtime',{}).get('outcome',last['status'])
        elif last and last.get('public_overflow'):reason='record_ceiling_raw_retained'
        elif n.get('review_coverage')=='END_OBSERVED':reason='documented_end'
        elif lid in ready:reason='route_check_required' if store in waiting else 'awaiting_approval'
        elif reason=='explicit_end':reason='end_not_established'
        elif window.get('control'):reason=n.get('next_status') if n.get('next_status')=='stopped' else 'control_unverified'
        results.append(dict(listing_id=lid,store=store,package=e['package'],role=row['role'],
            role_reason=row['reason'],prior_target=lid in old,screen=n['application'],
            profile_receipt_sha256=n['receipt_sha256'],full_texts=n.get('full_texts'),
            held=n.get('held'),unexpanded=n.get('unexpanded'),control=window.get('control'),
            window=window.get('state'),status=reason,action=ready.get(lid,{}).get('page_action'),
            attempts=len(previous[lid]),last_attempt=last and last['attempt_id'],
            coverage=n['review_coverage']))
    # Keep the discovery denominator even when a profile could not be validated.
    active=set(source['pages'])
    excluded={lid:('outside_selected_packages' if s.get('selection') and
                   e['package'] not in s['selection']['packages'] else
                   'identity_only' if e.get('identity_only') else 'without_verified_profile')
              for lid,e in s['registry'].items() if lid not in active}
    result=dict(policy=POLICY,source=source,rows=results,
        registry_count=len(s['registry']),unreviewed_ids=excluded,
        counts={k:dict(Counter(x['status'] for x in results if x['store']==k)) for k in ('bazaar','myket')},
        pending_route_checks={k:dict(attempt_id=r['attempt_id'],listing_id=r['task']['listing_id'],
            finished_at=r['finished_at'])for k,r in waiting.items()},
        candidates=len(current_tasks),order=[t['listing_id'] for t in current_tasks],
        grants_authority=False,network_calls=0)
    return dict(result,queue_sha256=fp([fp(source),_inventory_hash(result)]))


def _inventory_hash(queue):
    return fp({k:v for k,v in queue.items() if k not in ('queue_sha256','source')})


def select(queue,pin):
    require(_hex(pin) and pin==queue['queue_sha256']==fp([fp(queue['source']),_inventory_hash(queue)])
            and queue['grants_authority'] is False,'stale or changed queue')
    return {'review_set':queue['source'],'queue_sha256':pin,'inventory_sha256':_inventory_hash(queue)}


def route_context(s,providers,sel):
    waiting={k:r for k,r in unresolved(s).items() if k in providers}
    runtime=sel.get('review_campaign',{}).get('runtime',{})
    if runtime.get('transit'):
        from .review_transit import contract
        require('route_health' not in sel and len(providers)==1,'cannot mix proof and conditional access')
        return contract(s,next(iter(providers)),runtime,waiting,sel['review_campaign'].get('listings'))
    health=sel.get('route_health',{})
    require(isinstance(health,dict) and set(health)==set(waiting),
            'independent route health attestation required after unknown outcome')
    for key,r in waiting.items():
        a=health[key]
        require(a['checkpoint_sha256']==sb.state_hash(s) and a['attempt_id']==r['attempt_id']
                and a['provider']==key and a['access_restricted'] is False and a['ready'] is True
                and a['operator'].strip() and a['evidence'].strip() and fp(a['evidence'])==a['evidence_sha256']
                and datetime.fromisoformat(r['finished_at'])<datetime.fromisoformat(a['checked_at'])<=datetime.now().astimezone(),
                'route proof must address this interruption')
    return health


def failure_context(record):
    t=record['task']
    if not t.get('page_action'):return
    status=record['status']
    if status in ('interrupted_unknown','blocked','unavailable','uncertain_payload','record_ceiling') or record.get('public_overflow'):
        record['review_outcome']=dict(listing_id=t['listing_id'],provider=t['provider'],
            target='quarantined' if status=='interrupted_unknown' else 'stopped',
            route={'interrupted_unknown':'health_unverified','blocked':'restricted'}.get(status,'no_source_claim'),
            stage='awaiting_new_authority' if status in ('interrupted_unknown','blocked') else 'other_permitted_targets_only',
            replay=False)
        if record.get('runtime'):
            record['review_outcome'].update(outcome=record['runtime']['outcome'],
                explicit_ui_error=bool(record['runtime']['ui']))

