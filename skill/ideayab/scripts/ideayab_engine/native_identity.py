"""Review-only authority from independently observed store page fields.

Preserve the original parser disposition. Duplicate copy is never set usable.
A matching source page can authorize its own reviews and nothing else.
"""
from collections import defaultdict
from copy import deepcopy
import json
from . import competitors, pdp_validity as pv
from .execution import require
from .host_catalog import _structural
from .models import fingerprint as digest

DUP='cross_package_duplicate_description'
KEYS=('name','package','url','version','observed_at','store','market','rating','review_count','rating_count')


def _candidate(entry,rec):
    v=rec.get('pdp_validation') or {}
    p=v.get('parsed_profile') or {}
    prov=v.get('provenance') or {}
    task=rec['task']
    if not p or not _structural(p) or rec['status'] not in ('ok','uncertain_payload') or v.get('http_status')!=200 or prov.get('transport_status')!='ok':
        return None
    if not (v.get('usable') or (v.get('previous_disposition')=='usable_matching_profile'
            and set(v['reasons'])=={'matching_identity_and_useful_product_description',DUP})):
        return None
    version=p.get('version')
    page_text=prov.get('description_basis')=='public_pdp_dom'
    if ((not page_text and (not isinstance(version,str) or version.strip().lower() in ('','none','unknown','n/a','null')))
        or p.get('review_count') is None or p['review_count']<=0
        or not p.get('rating') or not 1<=p['rating']<=5 or v.get('warnings')):
        return None
    pkg=entry['package'];store=entry['provider'];url=entry['url']
    if not (task['stage'] in ('profile','exploration') and store in ('myket','bazaar')
            and task['provider']==p['store']==store and task['listing_id']==entry['listing_id']==store+':'+pkg
            and task['package']==p['package']==pkg and p['market']==entry['market']
            and prov['response_sha256']==rec['body_sha256'] and prov['selected_fragment_sha256']
            and p['url']==prov['source_url']==rec['url']==url==competitors.app_url(store,pkg)
            and p['observed_at']==rec['finished_at'] and prov['app_nodes']==1
            and any(a.get('package')==pkg and a.get('valid_pdp_url') and a.get('trusted_origin') and not a.get('related')
                    for a in v['observed_identity']['payload_identities'])
            and any(competitors.normalize(obs['card'].get('title',''))==competitors.normalize(p['name'])
                    and obs['card']['url']==url for obs in entry['observations'])):
        return None
    return dict(fields={k:p[k] for k in KEYS},task_id=task['id'],attempt_id=rec['attempt_id'],
                source_sha256=prov['response_sha256'],fragment_sha256=prov['selected_fragment_sha256'],
                copy_sha256=prov['description_sha256'],product_independence=None,authority='review_only')


def _eligible(entries,records):
    identities={}
    distinct={}
    for e in entries:
        rec=records.get(e.get('profile_receipt_id'))
        m=_candidate(e,rec) if rec else None
        if m is None:
            return {}
        f=m['fields'];pkg=f['package']
        # Same package across stores is still two listings. Diversity must
        # come from different packages, not two responses for the same app.
        key=(competitors.normalize(f['name']),f['version'],f['rating'],f['review_count'])
        distinct.setdefault(pkg,[]).append(key)
        identities[e['listing_id']]=m
    if len(distinct)<2 or len({v['source_sha256'] for v in identities.values()})!=len(entries):
        return {}
    names={};metadata={}
    for pkg,items in distinct.items():
        for name,*values in items:
            if names.setdefault(name,pkg)!=pkg or metadata.setdefault(tuple(values),pkg)!=pkg:
                return {}
    return identities


def reconcile(s, rec):
    own=rec['pdp_validation']
    if DUP not in own['reasons']:
        return
    sig=own['provenance']['description_sha256']
    group=[e for e in s['registry'].values()
           if ((e.get('pdp_validation') or {}).get('provenance') or {}).get('description_sha256')==sig]
    records={r['task']['id']:r for r in s['receipts']}
    records[rec['task']['id']]=rec
    permitted=_eligible(group,records)
    for e in group:
        meta=permitted.get(e['listing_id'])
        if meta:
            e.update(native_identity=meta,identity_only=True,profile=deepcopy(meta['fields']))
        elif e.get('native_identity'):
            e.pop('native_identity')
            e.pop('identity_only',None)
            e['profile']=None


def audit(entries, receipts, jobs):
    records={r['task']['id']:r for r in receipts}
    groups=defaultdict(list)
    for e in entries:
        if e.get('catalog_identity'):
            raise ValueError('host identity on a native route')
        sig=((e.get('pdp_validation') or {}).get('provenance') or {}).get('description_sha256')
        if sig:groups[sig].append(e)
        require(bool(e.get('identity_only'))==bool(e.get('native_identity')), 'unbound native review identity')
    for sig,group in groups.items():
        if not any(e.get('native_identity') for e in group):continue
        valid=_eligible(group,records)
        for e in group:
            m=valid.get(e['listing_id'])
            v=e['pdp_validation']
            require(m and m['copy_sha256']==sig and m==e.get('native_identity') and
                    e['profile']==m['fields'] and not v['usable'] and DUP in v['reasons']
                    and v['parsed_profile']==records[m['task_id']]['pdp_validation']['parsed_profile']
                    and e['assessment']['pool']!='direct_candidate','native shared identity drift')
    for rec in receipts:
        t=rec['task']
        if t.get('native_identity_sha256'):
            origin=records[t['profile_task']]
            require(t['stage']=='review' and t['profile_receipt_sha256']==digest(origin)
                    and origin['task']['listing_id']==t['listing_id'] and origin['status'] in ('ok','uncertain_payload')
                    and origin['pdp_validation']['parsed_profile']['version']==t['target_profile_version']
                    and any(j['id']==t['target_job_id'] and digest(j)==t['target_job_sha256'] for j in jobs),
                    'native review lineage drift')
        if t['stage']=='review' and (t.get('native_identity_sha256') or t.get('follow_up')) and rec['status']=='ok':
            require(rec['review_anchor']==anchor(t,rec['body_sha256']), 'missing review source anchor')


def bound_review(e,t):
    return (e.get('identity_only') and t['stage']=='review' and e.get('native_identity')
            and t.get('native_identity_sha256')==digest(e['native_identity'])
            and t.get('profile_task')==e['profile_receipt_id']
            and t.get('target_url')==e['url'] and t.get('target_profile_version')==e['profile']['version'])


def anchor(t,response):
    return dict(listing_id=t['listing_id'],package=t['package'],store=t['provider'],
                profile_receipt_sha256=t['profile_receipt_sha256'],version=t['target_profile_version'],
                target=t['target_url'],response_sha256=response,reviewer_version=None)
