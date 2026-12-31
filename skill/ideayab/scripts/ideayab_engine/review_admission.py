"""One pre-normalization review boundary. A grant says where we may look.
Only an observed object can establish what came back. Private receipt data is
replayed locally to check lineage, never dispatched or trusted as a new grant.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
from copy import deepcopy
import json
from .models import fingerprint as fp
from .execution import require

STAGES = ('review', 'host_review')
SCHEMA = 'review-admission/2'


class Abstain(ValueError):
    pass


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'duplicate response key')
    return obj


def known(version):
    return isinstance(version, str) and version.strip().casefold() not in ('', 'null', 'unknown', 'none', 'n/a')


@dataclass(frozen=True)
class Target:
    listing: str
    package: str
    store: str
    url: str
    version: str
    origin: str
    task: str
    attempt: str
    job: str | None
    job_hash: str | None
    page: int
    permit: str
    purpose: str = 'review'

    @classmethod
    def from_receipt(cls, rec, profile):
        t = rec['task']
        p = profile['task']
        v = profile['pdp_validation']
        meta = v.get('parsed_profile') or v.get('profile')
        store = t.get('store', t['provider'])
        permission = rec['execution_permit']
        require(t['stage'] in STAGES and t['purpose'] == 'review' and
                t['listing_id'] == p['listing_id'] == store + ':' + t['package'] and
                p['package'] == t['package'] and p.get('store', p['provider']) == store and
                p['stage'] in ('profile', 'exploration', 'host_profile') and
                t.get('profile_attempt') == profile['attempt_id'] and
                t['profile_receipt_sha256'] == fp(profile) and
                profile['status'] in ('ok', 'uncertain_payload') and
                (v['usable'] or t.get('native_identity_sha256')) and
                meta['url'] == t['target_url'] and meta['package'] == t['package'] and
                meta['version'] == t['target_profile_version'] and
                permission['task_digest'] == fp(t) and permission['attempt_id'] == rec['attempt_id']
                and permission['listing_id'] == t['listing_id'] and permission['job'] == t.get('target_job_id')
                and permission['purpose'] == 'review', 'review reservation drift')
        from .listing_admission import replay_profile, bind_profile
        observed = (profile['host_payload']['profile'] if p['stage']=='host_profile'
                    else replay_profile(profile)['profile'])
        bind_profile(store,t['package'],t['target_url'],t['listing_id'],observed)
        require(meta==observed,'review origin differs from observed product')
        if not known(meta['version']):
            raise Abstain('unknown listing version')
        return cls(t['listing_id'], t['package'], store, t['target_url'], meta['version'],
                   fp(profile), t['id'], rec['attempt_id'], t.get('target_job_id'),
                   t.get('target_job_sha256'), t['page'], fp(permission))


def reserve(s, rec):
    t = rec['task']
    e = s['registry'][t['listing_id']]
    profile = next((r for r in s['receipts'] if r['attempt_id'] == t.get('profile_attempt')), None)
    require(profile and e.get('profile_receipt_id') == profile['task']['id']
            and e.get('profile') and e['profile']['version'] == t['target_profile_version']
            and e['url'] == t['target_url'] and e['provider'] == t.get('store',t['provider'])
            and known(t['target_profile_version']) and (t.get('target_job_id') is None
            and not s['plan']['critical_jobs'] or any(j['id'] == t.get('target_job_id')
            and fp(j) == t.get('target_job_sha256') for j in s['plan']['critical_jobs'])),
            'review lacks current profile or authorized job')
    if e.get('native_identity'):
        from .native_identity import bound_review
        require(bound_review(e,t), 'review-only identity drift')
    return Target.from_receipt(rec, profile)


from . import review_contract as contract
from .review_ledger import reconcile


def preflight(rec,target,scope,source):
    host=rec['task']['stage']=='host_review'
    if not host and scope.get('dataset') != 'synthetic':
        # Even a JSON body *shaped* like a fixture is not a source attestation.
        raise contract.Problem('unknown',[dict(reason='UNATTESTED',path='/')])
    kind=contract.page_kind(target.store,source)
    if host:
        source_bytes=contract.pack(source)
        # The frozen recorder, separate from the returned task/envelope, is
        # the sole source of the observed locator and attestation window.
        log=rec.get('source_log')
        if log and log.get('attempt')!=rec['attempt_id']:
            raise contract.Problem('quarantined',[dict(reason='PROOF_DRIFT',path='/attempt')])
        observed=contract.attest(log,source.get('rows'),target.url)
        capture=contract.Capture(source_bytes,observed['observed_locator'],observed['recorded_at'],
                                  observed['source_receipt'],target.origin)
    else:
        require(rec['http_status']==200 and sha256(source.encode()).hexdigest()==rec['body_sha256'],
                'unbound native capture')
        capture=contract.Capture(source.encode(),rec['observed_endpoint'],rec['finished_at'],
                                 rec['attempt_id'],target.origin)
    b=contract.fact_index(kind,target,rec,scope,rec.get('host_checkpoint'))
    validator=contract.Preflight(b,capture)
    try:
        observations=validator.run()
    except contract.Problem as problem:
        # Ineligible Myket rows still consume a raw/held reservation.
        problem.offer_count=validator.offer_count
        raise
    if kind.startswith('MK-'):
        from . import pdp_validity
        v=pdp_validity.validate('myket',target.package,source,expected_url=target.url,
              observed_url=rec['observed_endpoint'],http_status=200,
              observed_at=rec['finished_at'],transport_status='ok')
        require(v['usable'] and v['provenance']['app_nodes']==1 and rec['url']==target.url
                and v['profile']['name']==rec['review_profile_name'], 'invalid Myket review profile')
    return observations,validator


def normalize(observation,task):
    from evidence import normalize_ingest_date
    from collect import normalize_date
    a=observation
    row=dict(schema_version=1,evidence_id='review:'+a.unit(),source=a.store,scope=a.package,
             version=a.version,source_id=a.source_id,url=a.url,text=a.text.strip(),
             observed_at=a.observed,published_at=normalize_date(a.date) if a.date else None,
             published_at_raw=a.date,market='IR' if a.store in ('bazaar','myket') else
             task['market'],kind='review',representation='raw_public_excerpt',
             dataset='synthetic',stars=a.stars,route_receipt_key=task['task_id'])
    return normalize_ingest_date(row)


def evaluate(rec,target,scope,source,prior=(),checked=None):
    obs,check=checked or preflight(rec,target,scope,source)
    occurrences,new=reconcile(obs,target.attempt,prior,row_hashes=check.row_hashes)
    rows=[normalize(a,check.exp) for a in new]
    disposition=('deduplicated' if occurrences and all(o['effect']=='duplicate' for o in occurrences)
                 else 'accepted')
    capture=check.cap.signature()
    return rows,dict(schema=SCHEMA,profile=check.profile,target=asdict(target),capture=capture,
             observation_sha256=fp([asdict(o) for o in obs]),constraints_sha256=fp(check.paths),
             occurrences=occurrences,occurrences_sha256=fp(occurrences),count=len(obs),
             normalized_sha256=fp(rows),raw_rows_sha256=fp([fp(x) for x in rows]),role='general_observation',collection_job=target.job,
             semantic_link='requires_job_adjudication' if target.job else 'unassigned',
             semantic_verified=False,disposition=disposition)


def admit(s,rec,source,endpoint=None):
    from . import resource_meter as meter
    native=rec['task']['stage']=='review'
    try:
        target=reserve(s,rec)
        if native:
            rec.update(observed_endpoint=endpoint,review_profile_name=s['registry'][target.listing]['profile']['name'])
            if target.store=='bazaar':
                raw=contract.loads(source)['singleReply']['reviewReply']['reviews']
                if not meter.capacity(rec,len(raw)):
                    return []
        checked=preflight(rec,target,s['plan']['scope'],source)
        if native and target.store!='bazaar' and not meter.capacity(rec,len(checked[0])):
            return []
        rows,proof=evaluate(rec,target,s['plan']['scope'],source,s['receipts'],checked)
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,RecursionError,IndexError) as exc:
        count=getattr(exc,'offer_count',None)
        if native and count is not None and 'raw_rows' not in rec.get('resource_offered',{}):
            if not meter.fit(rec,'raw_rows',count):
                return []
        if rec.get('resource_offered',{}).get('raw_rows',1)<=meter.reservation(rec)['quarantine']:
            rec['rejected_source']=source
        disposition=getattr(exc,'disposition','unknown' if isinstance(exc,Abstain) else 'quarantined')
        issues=getattr(exc,'issues',[dict(reason='INVALID_RESPONSE',path='/')])
        rec.update(status='parser_or_schema_mismatch',reason=disposition+': '+issues[0]['reason'],
            review_admission=dict(schema=SCHEMA,disposition=disposition,normalized_sha256=None,
                                  issues=issues,capture=getattr(exc,'capture',None)))
        return []
    rec['review_admission']=proof
    if native:
        from .native_identity import anchor
        rec['review_source']=source
        rec['review_anchor']=anchor(rec['task'],rec['body_sha256'])
    return rows


def _audit_visible(r,history,scope,index=None):
    t=r['task']
    from .public_walk import admissible
    require(t['stage']=='review' and t['provider'] in ('bazaar','myket') and
            not r.get('evidence_bindings') and not r.get('review_source'),'mixed page authority')
    if r['status']=='ok':
        root=history[t['profile_attempt']]
        prior=next((x for x in reversed(history.values()) if x['status']=='ok' and x['task'].get('listing_id')==t['listing_id']
              and (x is root or x['task'].get('profile_attempt')==t['profile_attempt'])),None)
        require(prior and root['status']=='ok' and root['task']['stage'] in ('profile','exploration') and
                admissible(root,prior,r,scope,history=history.values(),_index=index)[0]==r.get('public_window'),'visible cursor drift')
    else:
        require(not r.get('public_window'),'rejected visible page cannot advance')
    if r.get('public_window',{}).get('reconciliation'):
        require(r['received_records']==r['public_window']['count']
                and r.get('public_slots',0)<=r['received_records'],'visible raw slot drift')


def audit(receipts, scope, *, visible_scope=None):
    """Reconstruct committed bindings from the independently stored input and earlier PDP."""
    from .review_snapshot import advance
    history={}; indexes={}
    for r in receipts:
        t=r['task']
        if t.get('page_action'):
            key=t['profile_attempt']
            index=indexes.get(key)
            _audit_visible(r,history,visible_scope or scope,index)
            if r['status']=='ok':
                root=history[key]
                indexes[key]=advance(root,r,index or advance(root,root,None))
        elif t['stage'] in STAGES:
            bindings=r.get('evidence_bindings',[])
            if t['stage']=='review':
                from .transport import verify_response
                key='review_source' if r['status']=='ok' else 'rejected_source'
                if key in r:
                    verify_response(r,r[key])
            if r['status']!='ok':
                require(not bindings,'withdrawn page cannot attest observations')
            else:
                require(isinstance(r.get('review_admission'),dict) and r['review_admission'].get('schema')==SCHEMA,
                        'legacy approval is archive-only')
                profile=history[t['profile_attempt']]
                target=Target.from_receipt(r,profile)
                if t['stage']=='review':
                    source=r['review_source']
                    from .native_identity import anchor
                    v=profile['pdp_validation']
                    require(r['review_profile_name']==(v.get('parsed_profile') or v['profile'])['name']
                            and sha256(source.encode()).hexdigest()==r['body_sha256'] and
                            r['review_anchor']==anchor(t,r['body_sha256']), 'native observation drift')
                else:
                    require(isinstance(r.get('host_capture'),str) and r.get('source_log') and
                            r.get('host_checkpoint'),'missing independent host capture')
                    source=contract.loads(r['host_capture'])
                    require(source==r['host_payload'],'host capture drift')
                    require(fp(source)==r['response_sha256'], 'host observation drift')
                rows,proof=evaluate(r,target,scope,source,history.values())
                require(proof==r['review_admission'] and [fp(x) for x in rows]==[x['raw_sha256'] for x in bindings],
                        'typed admission replay mismatch')
        history[r['attempt_id']]=r
