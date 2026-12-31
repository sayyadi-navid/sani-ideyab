"""Read-only triage plus explicit synthetic, non-dispatching clause review.

Labels, historic outcomes and future responses are not selection inputs. A queue
permit has no transport endpoint. It cannot authorize market claims or BUILD.
"""
from copy import deepcopy
from dataclasses import asdict
from .models import fingerprint as digest
from .execution import Permit, require, VERSION
from .credibility import exact_listing
from .discovery_frontier import classify
from .durable_checkpoint import DurableCheckpointStore

KIND='synthetic-relevance-replay-1'
COST={'requests':1,'seconds':1,'records':1}


def _signals(assessment):
    ext=assessment.get('scope_concept_evidence') or {}
    spans=[s for t in ext.get('traces',[]) for s in t.get('spans',[])]
    conflict=ext.get('conflict') or assessment.get('negated_matches') or assessment.get('exclusion_matches')
    return dict(operation=any(s['predicate'] and s['target'] for s in spans),
                role=any(s['actor'] for s in spans),target=any(s['target'] for s in spans),
                conflict=bool(conflict),cooccurs=any(s['polarity']=='positive' for s in spans))


def rank(items):
    """Round robin on groups; prioritize distinct useful sources within groups.

    Units are one new observation. Higher expected yield is a heuristic based on
    evidence completeness, never a probability or a positive classification.
    """
    from collections import defaultdict,deque
    buckets=defaultdict(list)
    for x in items:
        clues=_signals(x['assessment'])
        quality=(4*clues['cooccurs']+2*clues['operation']+2*clues['role']+clues['target']
                 -8*clues['conflict']-2*bool(x.get('prior_empty')))
        item=dict(listing_id=x['listing_id'],domain=x['domain'],provider=x['provider'],
                  score=quality,signals=clues,assessment_sha256=digest(x['assessment']))
        buckets[item['domain'],item['provider']].append(item)
    by_domain=defaultdict(list)
    for (domain,source),vals in buckets.items():
        by_domain[domain].append(deque(sorted(vals,key=lambda v:(-v['score'],v['listing_id']))))
    # Use a heap for source and domain coverage rather than rescanning
    # the registry after every selected item.
    from heapq import heappush,heappop
    domains=[]
    for domain,sources in by_domain.items():
        h=[]
        for src in sources:heappush(h,(0,-src[0]['score'],src[0]['provider'],src))
        heappush(domains,(False,0,h[0][1],domain,h))
    while domains:
        _,count,_,domain,h=heappop(domains)
        used,_,provider,src=heappop(h)
        yield src.popleft()
        if src:heappush(h,(used+1,-src[0]['score'],provider,src))
        # Give each eligible domain a turn. Subsequently defer zero-yield
        # leads and structural conflicts while actionable leads remain.
        if h:heappush(domains,(h[0][1]>=0,count+1,h[0][1],domain,h))


def preview(entries,scope,blocked):
    candidates=[e for e in entries if e['assessment']['classification']=='uncertain']
    items=[dict(e,domain=scope.get('idea') or scope['kind']) for e in candidates
           if e.get('profile') and e['provider'] not in blocked and not e.get('identity_only')]
    return dict(unresolved=len(candidates),eligible_for_profile_review=len(items),
                ordered=list(rank(items)),authorization=False,independent_review=None,
                reason='preview_only_use_scope_audit_and_approved_tranche_for_fresh_evidence')


def plan(cases,budget,*,order='priority'):
    """Input must be an isolated synthetic copy. No network or model adapter."""
    require(order in ('priority','fifo') and set(budget)==set(COST) and
            all(type(n) is int and n>=0 for n in budget.values()),'invalid queue budget')
    known=set();items=[]
    for c in cases:
        require(set(c)=={'listing_id','provider','package','url','version','domain','scope',
                          'text','dataset','prior_receipt'} and c['dataset']=='synthetic'
                and c['listing_id'] not in known and c['listing_id']==c['provider']+':'+c['package']
                and exact_listing(c['provider'],c['package'],c['url']) and c['scope']['jobs']
                and c['scope']['audience_terms'] and c['version'].strip().lower() not in ('','unknown','null','n/a','none')
                and c['prior_receipt'] and type(c['text']) is str and 0<len(c['text'])<=8000,'invalid replay case')
        known.add(c['listing_id'])
        a=classify(c['scope'],c,evidence=c)
        items.append(dict(c,assessment=a))
    ranked=list(rank(items))
    if order=='fifo':
        idx={x['listing_id']:i for i,x in enumerate(cases)}
        ranked.sort(key=lambda x:idx[x['listing_id']])
    spec=dict(schema=KIND,dataset='synthetic',cohort=digest(cases),order=order,
              budget=deepcopy(budget),schedule=ranked[:min(budget.values())],unit=COST.copy(),
              total=len(cases),network_permitted=False)
    return dict(spec,approval_sha256=digest(spec))


def _handoff(spec,case,i):
    task=dict(stage='clause_review',purpose='scoped_relevance_only',mode='synthetic_replay',
              listing_id=case['listing_id'],url=case['url'],provider=case['provider'],
              version=case['version'],scope_sha256=digest(case['scope']),
              jobs_sha256=digest(case['scope']['jobs']),prior_receipt=case['prior_receipt'],
              prior_text_sha256=digest(case['text']),cost=COST.copy(),ordinal=i)
    approval=spec['approval_sha256']
    permit=Permit(VERSION,digest([approval,spec['cohort']]),task['scope_sha256'],digest(KIND),
                  task['mode'],case['provider'],task['stage'],task['listing_id'],task['jobs_sha256'],
                  task['purpose'],None,digest([approval,i]),approval,digest(spec['schedule']),
                  digest(task),digest([spec['budget'],i,COST]),digest(['no_dispatch',case['url']]))
    return dict(task=task,permit=asdict(permit),permit_sha256=digest(asdict(permit)),max_tool_calls=0)


def _admit(case,reservation,reply,signals):
    task=reservation['task']
    require(set(reply)=={'permit_sha256','task','text','clause','verdict','source_receipt','reviewer','cost'}
            and reply['permit_sha256']==reservation['permit_sha256'] and digest(reply['task'])==digest(task)
            and digest(reply['cost'])==digest(COST) and reply['verdict'] in ('supported','counter','unknown')
            and all(type(reply[k]) is str and 0<len(reply[k].strip())<=240 for k in ('source_receipt','reviewer'))
            and reply['source_receipt']!=case['prior_receipt'],'unbound review or cost')
    text=reply['text'];indices=reply['clause']
    require(type(text) is str and 0<len(text)<=8000 and type(indices) is list and len(indices)==2
            and all(type(v) is int for v in indices) and 0<=indices[0]<indices[1]<=len(text),
            'invalid evidence bounds')
    a=classify(case['scope'],case,evidence=dict(case,text=text))
    ext=a.get('scope_concept_evidence') or {}
    spans=[s for t in ext.get('traces',[]) for s in t.get('spans',[]) if s['clause']==indices]
    if not spans and reply['verdict']=='unknown' and indices==[0,len(text)]:
        spans=[dict(clause=indices,polarity='unknown',reason='no_operative_clause')]
    require(spans and reply['verdict'] in ('unknown',{'positive':'supported','negative':'counter'}.get(spans[0]['polarity'])),
            'review must reference a witnessed clause with matching polarity')
    from .competitors import normalize
    novel=normalize(case['text'])!=normalize(text)
    direct=bool(novel and not signals['conflict'] and a['classification']=='direct'
                and reply['verdict']=='supported' and spans[0]['polarity']=='positive')
    return dict(status='direct_candidate' if direct else 'unresolved',machine=a['classification'],
                reviewed=reply['verdict'],clause=spans[0],novel=novel,prior_conflict=signals['conflict'],
                hypothesis_only=True,semantic_verified=False,independent_author=None,
                listing_id=case['listing_id'],response=deepcopy(reply),receipt_sha256=digest([reservation,reply]))


class Replay:
    """CAS on exact durable generations. Reservations stay charged after death."""
    def __init__(self,directory,cases,proposal,*,confirmed=False,approval=None):
        require(confirmed is True and approval==proposal['approval_sha256'] and
                digest(proposal)==digest(plan(cases,proposal['budget'],order=proposal['order'])),
                'explicit exact queue approval required')
        self.store=DurableCheckpointStore(directory)
        self.spec=deepcopy(proposal)
        self.cases={x['listing_id']:deepcopy(x) for x in cases}
        self.seal=digest([self.spec,self.cases])

    def _state(self):
        require(digest([self.spec,self.cases])==self.seal,'replay plan drift')
        if not self.store.generations_path.exists():
            return dict(schema=KIND,approval=self.spec['approval_sha256'],receipts=[],reserved=None)
        state=self.store.load()
        require(state['schema']==KIND and state['approval']==self.spec['approval_sha256'],'stale queue')
        return state

    def _next(self,state):
        i=len(state['receipts'])
        require(i<len(self.spec['schedule']),'queue budget exhausted')
        pick=self.spec['schedule'][i]
        case=self.cases[pick['listing_id']]
        return case,pick,_handoff(self.spec,case,i)

    def reserve(self):
        state=self._state()
        require(not state['reserved'],'outstanding reservation remains charged')
        _,_,n=self._next(state)
        state['reserved']=n
        self.store.commit(state,'clause_reserved',expected_generation=2*len(state['receipts']))
        return n

    def commit(self,reply):
        state=self._state()
        case,pick,n=self._next(state)
        require(n==state['reserved'],'no matching reservation')
        result=_admit(case,n,reply,pick['signals'])
        require(not any(x['response']['source_receipt']==reply['source_receipt'] for x in state['receipts']),
                'replayed source receipt')
        state.update(reserved=None,receipts=state['receipts']+[result])
        self.store.commit(state,'clause_committed',expected_generation=2*len(state['receipts'])-1)
        return result

    def status(self):
        s=self._state();done=s['receipts']
        for i,r in enumerate(done):
            pick=self.spec['schedule'][i]
            case=self.cases[pick['listing_id']]
            require(r==_admit(case,_handoff(self.spec,case,i),r['response'],pick['signals']),'replay result drift')
        count=len(done)+int(bool(s['reserved']))
        return dict(receipts=done,charged={k:v*count for k,v in COST.items()},
                    unresolved=self.spec['total']-sum(r['status']=='direct_candidate' for r in done),
                    pending_outcome='unknown' if s['reserved'] else None,comprehensive=False,
                    external_calls=0,authorizes_market_evidence=False)
