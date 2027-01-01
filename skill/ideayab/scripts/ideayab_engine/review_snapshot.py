"""Per-PDP snapshot reconciliation. Never derive product identity from similar text.

The immutable host receipt owns the ordered raw occurrence list. This projection
contains only scoped fingerprints, ordinal links and dispositions. An id is
opaque and scoped to one listing and original profile. It is never an author.
"""
from collections import defaultdict, deque
import re
from .models import fingerprint as fp
from . import public_page as page
from .execution import require

VERSION='visible-snapshot/2'
CLIP=re.compile(r'(?:…|\.{3,}|نمایش بیشتر|ادامه نظر|read more|show more)\s*$',re.I)

def _item(entry, binding):
    if not entry or not isinstance(entry.get('text'),str) or not page.clean(entry['text']):
        return {'kind':'invalid','key':None,'text':None,'id':None,'atom':None}
    text=page.clean(entry['text'])
    meta=[entry.get(k) for k in ('stars','date','version')]
    rid=entry.get('source_id')
    rid=rid if isinstance(rid,str) and rid.strip() else None
    kind=('excerpt' if entry.get('truncated') or (CLIP.search(text) and not entry.get('verified_punctuation')) else
          'invalid' if len(text)>30000 or page.PROMOTION.search(text) else 'full')
    atom=fp([binding,text,meta,rid,kind])
    stable=fp([binding,'review_id',rid]) if rid else None
    return dict(kind=kind,key=stable or atom,id=stable,atom=atom,text=fp([binding,text]))

def _scope(root):
    t=root['task']
    return [t['provider'],t['listing_id'],t['package'],root['attempt_id']]

def _read(root,rec):
    t=root['task']
    if rec is not root and 'frame' in rec['page_payload']:
        return [(None,dict(text=x[0],stars=x[1],date=x[2],version=x[3],source_id=x[4],truncated=x[5]))
                for x in rec['page_payload']['frame']['items']]
    raw=root['pdp_capture'] if rec is root else rec['page_payload']['dom']
    dom=page.Sections(t['provider'],t['package'],raw)
    return list(page.occurrences(dict(root,pdp_capture=raw),dom))

def advance(root, rec, prior):
    """Fold exactly one receipt, preserving first occurrence and latest order.

    The view holds references, never a second source of review text. A complete
    audit builds this same view from the original immutable frames.
    """
    require(rec['status']=='ok' and ((rec is root and prior is None) or
            (prior and prior['subject']==_scope(root) and rec['task']['profile_attempt']==root['attempt_id']
             and rec['task']['prior_sha256']==prior['last'])), 'snapshot history gap')
    prior = prior or {}
    seen=dict(prior.get('seen',{})); ids=dict(prior.get('ids',{})); keys=dict(prior.get('keys',{}))
    controls=set(prior.get('controls',())); clips=set(prior.get('clips',()))
    window=rec['public_window']
    trace=window.get('reconciliation')
    items=trace['occurrences'] if trace else [_item(v,_scope(root)) for _,v in _read(root,rec)]
    for i,a in enumerate(items):
        if a['kind']=='excerpt':clips.add(a['key'])
        if a['kind']!='full' or a.get('decision') in ('conflict','hold'):continue
        ref=[rec['attempt_id'],i]
        if a['id']:ids.setdefault(a['id'],[a['text'],ref])
        seen.setdefault(a['text'],ref)
        keys.setdefault(a['key'],ref)
    controls.add(fp(window.get('control')))
    return dict(subject=_scope(root),last=fp(rec),items=items,seen=seen,ids=ids,keys=keys,
                controls=sorted(controls),clips=sorted(clips))


def _previous(root,prev,history,index=None):
    if index is None:
        for rec in history:
            if rec is not root and (not rec['task'].get('page_action') or
                    rec['task'].get('profile_attempt')!=root['attempt_id']):continue
            if rec['status']!='ok':continue
            index=advance(root,rec,index)
            if rec is prev:break
    require(index and index['subject']==_scope(root) and index['last']==fp(prev),'wrong preceding snapshot')
    return (index['items'],dict(index['seen']),dict(index['ids']),dict(index['keys']),
            set(index['controls']),set(index['clips']))


def _expansion(root,prev,t,found):
    i=t['visible_control']['index']
    before=_read(root,prev)
    require(type(i) is int and 0<=i<len(before) and before[i][1], 'missing expansion subject')
    item=before[i][1]
    stub=page.clean(item['text']).rstrip('… .')
    require(stub,'empty excerpt cannot identify a review')
    candidates=[]
    for j,(_,v) in enumerate(found):
        if not v or not isinstance(v.get('text'),str):continue
        if item.get('source_id') and item['source_id']!=v.get('source_id'):continue
        if any(item.get(k)!=v.get(k) for k in ('stars','date','version') if item.get(k) is not None and v.get(k) is not None):continue
        if page.clean(v['text']).startswith(stub):candidates.append(j)
    # Ambiguous completions cannot resolve an excerpt by guessing a position.
    require(len(candidates)==1,'ambiguous or foreign expansion')
    return i,candidates[0]

def reconcile(root,prev,rec,w,found,stamp,history,*,_index=None):
    t=rec['task'];prior=prev['public_window'];op=t['page_action']
    require(w['state']!='section_missing' and op in ('open','more','expand'),'invalid visible section')
    if op=='open':
        branch=t.get('renewal',{}).get('kind')=='rebuild'
        require(root is prev or branch and rec['page_payload']['session']!=prev['page_payload']['session'],
                'unexpected opener or recycled identity')
        if not prior['count']:
            from .public_walk import empty_origin
            require(empty_origin(prior,t['provider']) and t['visible_control']==prior['control'] and
                    (bool(found) or (empty_origin(w,t['provider']) and w['control']==prior['control'])),
                    'no bound empty start')
    else:
        require(prev is not root and prior.get('control') and prior['control']==t['visible_control']
                and op==prior['state'] and t['session']==prev['page_payload']['session'],
                'wrong visible action or session')
    old,seen,ids,keys,controls,clips=_previous(root,prev,history,_index)
    items=[_item(v,_scope(root)) for _,v in found]
    require(len(items)==w['count'] and len(items)<=20000,'invalid snapshot size')
    # Match a multiset, not a position. Matching and eligibility are separate.
    positions=defaultdict(deque);seen_ids=defaultdict(set)
    for i,a in enumerate(old):
        if a['key']:positions[a['key']].append(i)
    for a in items:
        if a['id'] and a['kind']=='full':seen_ids[a['id']].add(a['text'])
    for item,(_,value) in zip(items,found):
        if value and value.get('verified_punctuation') and item['kind']=='full':
            item['verbatim']=True
    expanded=_expansion(root,prev,t,found) if op=='expand' else None
    overlap=novel=blocked=moved=0
    for j,a in enumerate(items):
        pair=positions.get(a['key'])
        i=pair.popleft() if pair else None
        if expanded and expanded[1]==j and i is None:
            i=expanded[0]
            q=positions.get(old[i]['key'])
            if q and i in q:q.remove(i)
        if i is not None:overlap+=1;moved+=int(i!=j)
        ref=[rec['attempt_id'],j]
        a.update(index=j,previous_index=i)
        if a['kind']!='full':
            a['decision']='hold';blocked+=1
            continue
        sid=a['id']
        if sid and (len(seen_ids[sid])>1 or sid in ids and ids[sid][0]!=a['text']):
            a['decision']='conflict';blocked+=1
            if sid in ids:a['prior_occurrence']=ids[sid][1]
            continue
        match=keys.get(a['key']) or seen.get(a['text'])
        if match:
            a.update(decision='overlap' if a['key'] in keys else 'same_text',prior_occurrence=match)
        else:
            a['decision']='add';novel+=1
        keys.setdefault(a['key'],ref)
        seen.setdefault(a['text'],ref)
        if sid:ids.setdefault(sid,(a['text'],ref))
    departed=sorted(i for q in positions.values() for i in q)
    if expanded and expanded[0] in departed:departed.remove(expanded[0])
    gap=bool(prior.get('continuity_gap') or (op!='open' and departed))
    if op=='open' and branch:
        def exact(r):
            x=r['page_payload']
            return x['frame']['header'][8] if 'frame' in x else fp(_read(root,r))
        before,after=exact(prev),fp(found) if 'dom' in rec['page_payload'] else exact(rec)
        match=before==after and w['control']==prior['control'] and prior['state']==w['state']
        gap=gap or not match
        w['branch']=dict(parent_sha256=fp(prev),previous_session=prev['page_payload']['session'],
                         prior_rows_sha256=before,rows_sha256=after,anchor_matches=match,
                         renewal=t['renewal'],coverage_gap=gap)
        if not match:w.update(state='rebuild_anchor_changed',control=None)
    # A fresh view can differ completely from the older PDP. Loss during
    # pagination stays a coverage gap. A counter alone is never an end.
    if op=='expand':
        i,j=expanded
        if items[j]['kind']!='full' or items[j]['decision']=='conflict':
            w.update(state='repeat_or_stalled',control=None)
    elif op=='more' and w['state']!='explicit_end':
        progress=novel or any(a['kind']=='excerpt' and a['key'] not in clips for a in items)
        changed_control=w.get('control') and fp(w['control']) not in controls
        if not progress and not changed_control:w.update(state='repeat_or_stalled',control=None)
    # Once admitted, keep the slot and receipt even if its text disappears.
    w.update(schema=VERSION,window=t['window'],offset=len(old),pages=prior['pages']+int(op=='more' and novel>0),
             last_added=novel,dom_sha256=stamp,continuity_gap=gap,
             cursor=fp([_scope(root),stamp,[a['atom']for a in items]]),
             reconciliation=dict(schema=VERSION,prior_cursor=prior['cursor'],snapshot_sha256=stamp,
                previous_count=len(old),observed=len(items),overlap=overlap,moved=moved,
                disappeared_indices=departed,added=novel,held=blocked,occurrences=items,
                count_changed=w['displayed']!=prior['displayed'],expanded=list(expanded) if expanded else None))
    return w,found

DEFER_EVENT='visible_target_deferred'
STOP_REASONS=('tab_lost','control_changed','target_unavailable')

def deferrals(state):
    # Deferral closes only a listing's active, unreserved continuation.
    # It cannot create a request or rebind a tab.
    stops={}
    if not any(e.get('event')==DEFER_EVENT for e in state.get('events',())):return stops
    receipts={fp(r):r for r in state['receipts'] if r['task'].get('page_action')}
    used=set()
    for e in state.get('events',()):
        if e.get('event')!=DEFER_EVENT:continue
        last=receipts.get(e['prior_sha256'])
        require(last and last['status']=='ok' and e['listing_id']==last['task']['listing_id']
                and last['task']['profile_attempt']==e['profile_attempt']
                and e['session']==last['page_payload']['session'] and e['calls']==0
                and e['reason'] in STOP_REASONS and e['prior_sha256'] not in used,
                'invalid target deferral')
        used.add(e['prior_sha256'])
        successor=next((r for r in receipts.values() if r['task'].get('prior_sha256')==e['prior_sha256']
                        and r['task'].get('renewal')==dict(kind='rebuild',proof=fp(e))),None)
        if not successor:stops[e['profile_attempt']]=e
    return stops
