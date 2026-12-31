"""Evidence-bound judgments by a host. No lexical membership rule or feature gate."""
from collections import defaultdict,Counter
from .models import fingerprint
from .adaptive import require

DIMENSIONS=('audience','situation','outcome','substitution')
LEVELS={'audience':{'same','overlap','other','unknown'},
        'situation':{'same','overlap','other','unknown'},
        'outcome':{'core','partial','component','other','unknown'},
        'substitution':{'viable','partial','complement','other','unknown'}}
def span(s,q):
    i,j=q['start'],q['end']
    require(type(i)==type(j)==int and 0<=i<j<=len(s) and s[i:j]==q['quote']
            and bool(q['quote'].strip()),'invalid source span')
    return i,j

def relation(dim):
    a,s,o,r=(dim[k] for k in DIMENSIONS)
    if 'conflict' in (a,s,o,r):return 'uncertain'
    if o=='other' and r=='other':return 'unrelated_evidenced'
    if o=='component' and r=='complement':return 'adjacent'
    if a in ('same','overlap') and s in ('same','overlap'):
        if o=='core' and r=='viable':return 'direct'
        if o in ('core','partial') and r=='partial':return 'substitute'
    if o in ('core','partial','component'):return 'related_use_unverified'
    return 'uncertain'

def resolve(text,judgment):
    """Only a denial of the same proposition for the same actor can oppose it."""
    quotes=judgment['quotes']
    require(quotes and judgment['reason'].strip(),'missing grounds')
    for q in quotes:span(text,q)
    claims=judgment['judgments']
    require(all(c['aspect'] in DIMENSIONS and c['value'] in LEVELS[c['aspect']]
        and c['actor'] in ('target','other') and c['polarity'] in ('assert','deny')
        and c['refs'] and all(type(i)==int and 0<=i<len(quotes) for i in c['refs'])
        for c in claims),'invalid competitive judgment')
    out={}
    for k in DIMENSIONS:
        rows=[r for r in claims if r['aspect']==k and r['actor']=='target']
        yes={r['value'] for r in rows if r['polarity']=='assert'}
        no={r['value'] for r in rows if r['polarity']=='deny'}
        out[k]='conflict' if len(yes)>1 or yes&no else next(iter(yes),'unknown')
    require({r['aspect'] for r in claims if r['actor']=='target'}==set(DIMENSIONS),
            'missing dimension: explicitly code unknown')
    return dict(dimensions=out,role=relation(out),basis='host_inference',semantic_verified=False)

def analyze(pages,index,model,scope):
    contract=model['contract']
    require(contract['scope_sha256']==fingerprint(scope) and
            all(contract[k].strip() for k in DIMENSIONS),'contract drift')
    axes=model['axes']
    require(axes and all(k and '#' not in k and v.strip() for k,v in axes.items()),'missing feature vocabulary')
    require(set(pages)==set(model['pages']),'all valid listings must be judged')
    by_lid=defaultdict(list)
    for eid,r in index.items():by_lid[r['listing_id']].append(eid)
    groups=defaultdict(list)
    stats=defaultdict(Counter)
    unique=defaultdict(set)
    cells=[]
    copies=defaultdict(set)
    for p in pages.values():
        copies[' '.join(p['profile']['description'].casefold().split())].add(p['package'])
    reviewed={}
    for lid,p in pages.items():
        row=model['pages'][lid]
        s=p['profile']['description']
        require(row['locator']==[lid,p['receipt_sha256'],fingerprint(s),p['profile'].get('version'),p['url']]
                and row['locator'][2]==p['description_sha256'],'page binding drift')
        j=resolve(s,row)
        shared=len(copies[' '.join(s.casefold().split())])>1 or p.get('application_reason')=='shared_copy_not_independent'
        if shared:
            j.update(proposed_role=j['role'],role='uncertain',hold='shared_copy_not_independent')
        why=('شرح میان چند بسته مشترک است و داوری مستقل نیاز به شاهد دیگر دارد. '+row['reason']) if shared else row['reason']
        reviewed[lid]=dict(p,shared_copy=shared,raw_application=p['application'],raw_reason=p['application_reason'],
            raw_use_spans=p.get('use_spans',[]),application=j['role'],application_reason=why,
            use_spans=row['quotes'],decision=j,judgments=row['judgments'],mixed=row['mixed'],
            review_ids=by_lid[lid],semantic_verified=False,direct_claim_permitted=False)
        groups[p['package']].append(lid)
        require(row['axes_sha256']==fingerprint(axes) and row['scan'] in ('complete','partial','not_coded'),
                'changed codebook or scan state')
        evidence=defaultdict(list)
        for q in row['claims']:
            span(s,q)
            require(q['axis'] in axes and q['polarity'] in ('assert','deny','candidate')
                    and q['actor'] in ('product','other','uncertain') and row['scan']!='not_coded',
                    'invalid product annotation')
            evidence[q['axis']].append(q)
        for axis in axes:
            hits=evidence[axis]
            signs={q['polarity'] for q in hits if q['actor']=='product'}-{'candidate'}
            status=('conflict' if len(signs)>1 else 'publisher_claim' if 'assert' in signs else
                'publisher_denial' if signs else 'needs_review' if hits else
                'unknown' if row['scan']=='complete' else 'not_coded')
            if shared and hits:status='needs_review'
            key=lid+'#'+axis
            cells.append(dict(id=key,listing_id=lid,axis=axis,status=status,spans=hits,
                    quote=' | '.join(x['quote'] for x in hits) or None,
                    start=hits[0]['start'] if len(hits)==1 else None,end=hits[0]['end'] if len(hits)==1 else None,
                    version=p['profile'].get('version'),url=p['url'],description_sha256=p['description_sha256'],
                    receipt_sha256=p['receipt_sha256'],verified=False))
            for group in ('all',j['role']):
                stats[group,axis][status]+=1
                if status=='publisher_claim':unique[group,axis].add(p['package'])
        reviewed[lid].update(scan=row['scan'],claim_count=sum(bool(v) for v in evidence.values()))
    cards=[]
    by={c['listing_id']+'#'+c['axis']:c['status'] for c in cells}
    for pkg,lids in groups.items():
        roles=sorted({reviewed[l]['application'] for l in lids})
        dif=[axis for axis in axes if len({by[l+'#'+axis] for l in lids})>1]
        conflicts=[a for a in axes if {'publisher_claim','publisher_denial'}<=
                  {by[l+'#'+a] for l in lids}]
        cards.append(dict(package=pkg,listings=lids,name=pages[lids[0]]['profile']['name'],
            roles=roles,role_conflict=len(roles)>1,different_axes=dif,opposite_claims=conflicts,
            reviews=[k for l in lids for k in by_lid[l]]))
    totals=[dict(group=g,axis=a,label=axes[a],counts=dict(c),claims=c['publisher_claim'],
                 total=sum(c.values()),packages=len(unique[g,a])) for (g,a),c in stats.items()]
    return reviewed,dict(axes=axes,cells=cells,aggregates=totals,cards=cards,packages=len(cards),
        listings=len(reviewed),direct_packages=sum('direct' in c['roles'] for c in cards),
        contract=contract,semantic_verified=False,method=model['method'])

def review_context(row,role):
    """A listing role alone can never upgrade a review to target demand."""
    if row['context']=='other':return 'other'
    if role not in ('direct','substitute'):return 'peripheral'
    if row['context']=='target':return 'target'
    return 'unspecified'

def code_reviews(index,pages,model):
    data=model['reviews']
    require(set(model.get('nonspecific',[]))<=set(model['vocabulary']),'invalid nonspecific topics')
    require(set(data)==set(index),'incomplete review denominator')
    coded={}
    for eid,r in index.items():
        x=data[eid]
        lid=r['listing_id']
        require(x['locator']==[lid,r['receipt_sha256'],fingerprint(r['text'])]
             and x['context'] in ('target','other','unspecified') and x['reason'].strip()
             and x['primary'] in model['classes'] and x['signals']
             and len(set(x['signals']))==len(x['signals']) and all(v[0] in '!+-~?=' and
             v[1:] in model['vocabulary'] for v in x['signals']),'unbound review annotation')
        require(x['context_reason'].strip() and x['code'].strip(),'unexplained context')
        if x['context']!='unspecified':
            span(r['text'],x['context_span'])
        asks=[v[1:] for v in x['signals'] if v[0]=='!' and v[1:] not in model['nonspecific']]
        role=pages[lid]['application']
        coded[eid]=dict(x,requests=asks,role=role,listing_id=lid,package=pages[lid]['package'],
                        cohort=review_context(x,role),human_verified=False)
    require(len({v['code'] for v in coded.values()})==len(coded),'duplicate text code')
    return coded

def interpret(pages,index,model,scope):
    judged,comparison=analyze(pages,index,model,scope)
    reviews=code_reviews(index,judged,model)
    for lid,p in judged.items():
        ids=p['review_ids']
        p['experience_by_sign']={sign:[k for k in ids if any(s.startswith(sign) for s in reviews[k]['signals'])]
                                 for sign in '+-!?~='}
    return judged,comparison,reviews


def skeleton(scope,pages,index):
    # Deliberately incomplete. No inferred decision, qualification or consent.
    return dict(contract=dict(scope_sha256=fingerprint(scope),audience=scope.get('audience'),
            situation=None,outcome=None,substitution=None),vocabulary={},classes={},axes={},routes={},
            nonspecific=[],overrides=[],method=None,
            pages={k:dict(locator=[k,p['receipt_sha256'],p['description_sha256'],p['profile'].get('version'),p['url']],
                      quotes=[],reason=None,mixed=None,axes_sha256=None,claims=[],scan='not_coded',
                      judgments=[dict(aspect=a,value='unknown',actor='target',polarity='assert',refs=[]) for a in DIMENSIONS])
                   for k,p in pages.items()},
            reviews={k:dict(code='R'+str(i),primary=None,reason=None,context='unspecified',context_span=None,
                     context_reason=None,signals=[],locator=[r['listing_id'],r['receipt_sha256'],fingerprint(r['text'])])
                     for i,(k,r) in enumerate(index.items(),1)})
