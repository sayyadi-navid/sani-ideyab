"""Build a complete profiled-candidate matrix. No semantic inference from names.

Host adjudications are exact evidence-bound attestations, not independent truth.
A declared capability, a review report, and a qualified test remain distinct.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from .models import fingerprint
from .credibility import identity_audit
from . import evidence_authority as ea

SCHEMA='research-intelligence-1.8-v1'
ROLES={'direct_candidate':'direct','adjacent_candidate':'adjacent','substitute_candidate':'substitute','uncertain':'unknown'}


def req(ok, message):
    if not ok:raise ValueError(message)


def landscape(entries, rows, jobs, scope, host_observations=(), strict_listing_identity=False, authority=None, *, receipt=None):
    """External callers must provide the original sealed research receipt."""
    req(receipt and receipt.get('scope')==scope and receipt.get('critical_jobs')==jobs,
        'typed scope, jobs and original receipt required for landscape')
    active=[e for e in receipt['registry'] if not receipt.get('selection') or e['package'] in receipt['selection']['packages']]
    req(entries==active, 'unverified registry projection')
    return ea.validate_receipt(receipt,rows)


def _project_landscape(entries, rows, jobs, scope, host_observations=(), *, strict_listing_identity, authority):
    req(strict_listing_identity and authority is not None,'typed listing authority required')
    jobs=deepcopy(jobs); by_scope=defaultdict(list)
    for r in rows:by_scope[r['scope']].append(r)
    groups={}; unbound=[]
    for e in entries:
        if not e.get('profile') or e['assessment']['role'] not in ROLES:continue
        # An unbound or unresolved profile is an audit lead, never a competitor.
        if not (scope.get('alternative_projection')=='profile-context-v1' and e['assessment']['role'] in ('substitute_candidate','adjacent_candidate') and (e.get('pdp_validation') or {}).get('usable') and e.get('profile_receipt_id') and not e.get('identity_only')) and not any(b['listing_id']==e['listing_id'] and b['purpose']!='public_review_text' for b in authority['accepted'].values()):
            continue
        key=(e['market'],e['platform'],e['package'],e['listing_id']) if strict_listing_identity else (e['market'],e['platform'],e['package']);profile=e['profile'];role=ROLES[e['assessment']['role']]
        cid='candidate-'+fingerprint(key)[:20]
        g=groups.setdefault(key,{'id':cid,'package':e['package'],'market':e['market'],'platform':e['platform'],'name':profile.get('name') or e['package'],
             'role':role,'identity_status':'unverified','canonical_id':None,'listings':[],'evidence_ids':[],'relevance_status':'lexical_only','role_candidates':[]})
        g['role_candidates'].append(role)
        g['listings'].append({'listing_id':e['listing_id'],'provider':e['provider'],'url':e['url'],'observed_at':profile['observed_at'],'version':profile.get('version'),
                              'publisher_domain':profile.get('publisher_domain'),'rating_count':profile.get('rating_count'),'install_label':profile.get('install_label'),
                              'download_label':profile.get('download_label'),'declared_price':profile.get('price'),'currency':profile.get('currency'),
                              'updated_at':profile.get('updated_at'),'profile_receipt_id':e.get('profile_receipt_id'),'relevance_rationale':e['assessment']['reason']})
        for r in by_scope[e['package']]:
            if r['market']==e['market'] and r['source']==e['provider'] and r['evidence_id'] not in g['evidence_ids']:g['evidence_ids'].append(r['evidence_id'])
    for g in groups.values():
        if authority is not None:
            g['evidence_ids'],g['identity_evidence_ids']=ea.group_refs(authority,g)
        # Untyped historical host observations are leads only.
        if len(set(g['role_candidates']))>1:g['role']='unknown';g['relevance_status']='cross_listing_role_conflict'
        if not g['evidence_ids']:unbound.append(g['id'])
    candidates=list(groups.values()); cells=[{'competitor_id':g['id'],'job_id':j['id'],'status':'unknown','evidence_ids':[],'counter_evidence_ids':[],
        'semantic_verified':False,'absence_established':False,'requires':'exact job evidence and independent adjudication'} for g in candidates for j in jobs]
    result={'schema_version':SCHEMA,'scope':deepcopy(scope),'jobs':jobs,'competitors':candidates,'cells':cells,
            'profiled_candidate_count':len(candidates),'unbound_candidate_ids':unbound,'verified_products':0,'identity_independence':None,
            'cell_denominator':len(cells),'status_counts':{'unknown':len(cells)},'critical_unresolved':len(cells),
            'evidence_sha256':fingerprint(rows),'semantic_acceptance':'BLOCKED','absence_established':False,'implementation_authorized':False}
    if authority is not None:
        observations={}
        for row in rows:
            b=authority['accepted'].get(row['evidence_id'],{})
            if b.get('purpose')=='public_review_text':
                g=observations.setdefault(b['listing_id'],dict(listing_id=b['listing_id'],evidence_ids=[],
                    ratings={},meaning='experience_only',independent_users=None,trend=None,resolution=None,current_capability=None))
                g['evidence_ids'].append(row['evidence_id'])
                rating=str(row.get('stars') or 'unknown')
                g['ratings'][rating]=g['ratings'].get(rating,0)+1
        if observations:result['review_experience_matrix']=list(observations.values())
        result['evidence_authority']=deepcopy(authority)
        ea.validate_landscape(result,rows)
    if strict_listing_identity:
        result['identity_grouping_policy']='independent_listing_candidates_until_explicit_cross_store_identity_evidence'
    return {**result,'landscape_sha256':fingerprint(result)}


def adjudicate(base, rows, document, *, receipt=None):
    """Import host-authored cell judgments with exact fragment and hash bindings.
    No automatic assertion of truth. `tested` requires qualified direct-test record
    and credential/identity gate; explicit absence is not supported here.
    """
    req(receipt and ea.validate_receipt(receipt,rows)==base,'original typed market receipt required')
    req(base.get('schema_version')==SCHEMA and base.get('landscape_sha256')==fingerprint({k:v for k,v in base.items() if k!='landscape_sha256'}),'landscape binding mismatch')
    req(base.get('evidence_sha256')==fingerprint(rows),'matrix evidence drift')
    req(isinstance(document,dict) and document.get('schema_version')==1 and document.get('landscape_sha256')==base['landscape_sha256'] and document.get('evidence_sha256')==base['evidence_sha256'],'matrix adjudication binding mismatch')
    if base.get('legacy_authority_status'): raise ValueError('historical landscape is archive-only; no new capability adjudication')
    if base.get('evidence_authority') is not None:ea.validate_landscape(base,rows)
    idx={r['evidence_id']:r for r in rows}; req(len(idx)==len(rows),'duplicate evidence IDs')
    ids=identity_audit(rows,document.get('identity_registry'))['records']; cs={x['id']:x for x in base['competitors']};js={j['id']:j for j in base['jobs']}
    cells={(c['competitor_id'],c['job_id']):deepcopy(c) for c in base['cells']};seen=set()
    proposed=document.get('cells',[]);req(isinstance(proposed,list),'cells list required')
    for c in proposed:
        req(isinstance(c,dict) and set(c)<=set(('competitor_id','job_id','job_sha256','status','adjudication','evidence_ids','counter_evidence_ids','bindings','search_scope')),'unexpected cell assertion field')
        key=(c.get('competitor_id'),c.get('job_id'));req(key in cells and key not in seen,'unknown/duplicate cell');seen.add(key)
        status=c.get('status');req(status in ('advertised','user_reported','observed_tested','counterevidence','unknown','not_found'),'unsupported status; absence not established')
        req(isinstance(c.get('adjudication'),str) and c['adjudication'].strip(),'exact job adjudication required')
        req(c.get('job_sha256')==fingerprint(js[key[1]]),'job binding mismatch')
        refs=c.get('evidence_ids',[]); counter=c.get('counter_evidence_ids',[]); bindings=c.get('bindings',{})
        req(isinstance(refs,list) and isinstance(counter,list) and len(set(refs))==len(refs) and len(set(counter))==len(counter) and not set(refs)&set(counter),'invalid support/counter')
        req(set(refs+counter)<=set(cs[key[0]]['evidence_ids']) and set(bindings)==set(refs+counter),'cell evidence outside candidate or missing binding')
        for e in refs+counter:
            r=idx[e];b=bindings[e];fragment=b.get('fragment');req(b.get('record_sha256')==fingerprint(r) and isinstance(fragment,str) and fragment.strip() and fragment in r['text'],'fabricated fragment or evidence drift')
            req(b.get('url')==r['url'] and b.get('observed_at')==r['observed_at'] and b.get('version')==r.get('version'),'observation binding mismatch')
        from .scope_relevance import publisher_witness
        for eid in refs+counter:
            b=base['evidence_authority']['accepted'][eid]
            if b['purpose'] in ('listing_description','capability'):
                req(publisher_witness(receipt,b,idx[eid],js[key[1]],bindings[eid]['fragment']),
                    'publisher fragment does not establish this operator and job')
        if base.get('evidence_authority') is not None:ea.validate_cell(base['evidence_authority'],cs[key[0]],c)
        req(status in ('unknown','not_found') or bool(refs),'positive or counter assertion requires evidence')
        if status=='advertised':req(all(idx[e]['kind']=='feature' and idx[e].get('representation')=='publisher_declaration' for e in refs),'publisher declaration required; snippet/review not a capability test')
        if status=='user_reported':req(all(idx[e]['kind']=='review' for e in refs),'review evidence required')
        if status=='observed_tested':req(all(idx[e].get('verification')=='direct_test' and ids[e]['eligible'] for e in refs),'qualified test and identity evidence required')
        if status=='not_found':req(isinstance(c.get('search_scope'),str) and c['search_scope'].strip(),'bounded search scope required')
        cells[key]={**c,'semantic_verified':False,'absence_established':False,'review_status':'host_attested_not_independent'}
    result={k:deepcopy(v) for k,v in base.items() if k!='landscape_sha256'};result['cells']=list(cells.values());result['status_counts']=dict(Counter(c['status'] for c in cells.values()))
    for g in result['competitors']:
        refs=g['evidence_ids'];canon={ids[e]['canonical_id'] for e in refs if ids[e]['eligible'] and ids[e]['canonical_id']}
        if refs and len(canon)==1 and all(ids[e]['eligible'] and ids[e]['canonical_id'] in canon for e in refs):
            g['identity_status']='review_attested';g['canonical_id']=next(iter(canon))
        elif len(canon)>1:g['identity_status']='ambiguous'
    result['verified_products']=len({g['canonical_id'] for g in result['competitors'] if g['canonical_id']});result['identity_independence']=None
    if document.get('cross_listing_relations'):
        result['cross_listing_corroborations']=ea.corroborate(base,rows,document,ids)
    result['source_landscape_sha256']=base['landscape_sha256'];result['critical_unresolved']=len(cells);result['adjudication_sha256']=fingerprint(document)
    return {**result,'landscape_sha256':fingerprint(result)}


def canonical_projection(base, rows, proposed=None, *, receipt=None):
    """No host can hand-pick away a profiled candidate. Canonical model inherits
    entire matrix. Rows without retained evidence remain explicit unresolved gaps.
    """
    req(receipt and ea.validate_receipt(receipt,rows)==base,'original typed market receipt required')
    req(base.get('schema_version')==SCHEMA and base.get('landscape_sha256')==fingerprint({k:v for k,v in base.items() if k!='landscape_sha256'}),'landscape binding mismatch')
    req(base.get('evidence_sha256')==fingerprint(rows),'matrix evidence drift')
    if base.get('evidence_authority') is not None:ea.validate_landscape(base,rows)
    m=adjudicate(base,rows,proposed,receipt=receipt) if proposed is not None else base
    # Candidate facts must remain within the ledger; no identity fabricated.
    cs=[{k:c[k] for k in ('id','name','role','evidence_ids')} for c in m['competitors'] if c['evidence_ids']]
    ids={c['id'] for c in cs};cells=[deepcopy(c) for c in m['cells'] if c['competitor_id'] in ids]
    return {'jobs':deepcopy(m['jobs']),'competitors':cs,'cells':cells},m
