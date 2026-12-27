"""Typed observation authority for staged research. A checksum is not identity proof.

Only a recorded, exact reservation may bind an observation to a listing. A host
identity search is context, never capability evidence. Non-targeted discovery
is retained as a lead. Independent identity/semantic verification is not inferred.
"""
from collections import defaultdict
from dataclasses import dataclass, asdict
from copy import deepcopy
from .models import fingerprint
from .credibility import public_url, date_ok, exact_listing

VERSION = 'evidence-authority-1.11-operator1'
NATIVE = {'profile':'listing_description','exploration':'listing_description','review':'review'}
HOST = {'host_profile':'listing_description','host_review':'review','host_identity':'identity','host_critical':'capability','host_counter':'counter'}


def require(ok, message):
    if not ok: raise ValueError('evidence authority: '+message)


@dataclass(frozen=True)
class Authority:
    schema_version: str
    evidence_id: str
    raw_sha256: str
    record_sha256: str
    task_id: str
    attempt_id: str
    approval_sha256: str
    market: str
    platform: str | None
    provider: str | None
    listing_id: str | None
    package: str | None
    canonical_product_id: str | None
    target_job_id: str | None
    target_job_sha256: str | None
    purpose: str
    observed_at: str
    version: str | None
    listing_version: str | None
    kind: str
    representation: str | None
    url: str
    provenance_status: str
    identity_status: str
    reason: str | None


def bind(row, receipt, entries, scope, normalized=None, *, plan=None):
    """Bind to coordinator-owned task, not a caller-supplied target on a row."""
    t=receipt['task']; stage=t['stage']; lid=t.get('listing_id'); e=entries.get(lid) or {}; p=e.get('profile') or {}
    purpose=(HOST if t['provider']=='host' else NATIVE).get(stage,'discovery_lead')
    provider=e.get('provider'); pkg=t.get('package'); market=scope.get('market'); platform=e.get('platform')
    n=normalized if normalized is not None else row
    reason=None
    from .native_identity import bound_review
    if not lid or not e or not p or not ((e.get('pdp_validation') or {}).get('usable') or bound_review(e,t)): reason='no_usable_exact_target'
    elif e.get('identity_only') and (purpose!='review' or (stage!='host_review' and not bound_review(e,t))): reason='shared_description_not_a_witness'
    elif (e.get('listing_id')!=lid or e.get('package')!=pkg or e.get('market')!=market or row.get('market')!=market or row.get('scope')!=pkg or row.get('dataset')!=scope.get('dataset') or platform is None): reason='target_market_package_platform_mismatch'
    elif not public_url(row.get('url')) or not date_ok(row.get('observed_at')): reason='observation_locator_or_time_invalid'
    elif not public_url(e.get('url')) or not exact_listing(provider,pkg,e['url']): reason='target_listing_locator_invalid'
    elif row.get('target_listing_id') not in (None,lid) or row.get('target_job_id') not in (None,t.get('target_job_id')) or row.get('platform') not in (None,platform) or row.get('package') not in (None,pkg): reason='declared_target_mismatch'
    elif purpose in ('capability','counter','identity') and (t.get('purpose') != {'capability':'critical','counter':'counter','identity':'identity'}[purpose] or not t.get('target_job_id')): reason='target_job_or_purpose_missing'
    elif purpose=='identity' and t['target_job_id']!='publisher-identity': reason='identity_job_mismatch'
    elif stage in ('host_profile','host_review') and (t.get('store')!=provider or row.get('source')!=provider or t.get('target_url')!=e['url'] or row.get('url')!=e['url'] or row.get('version')!=p.get('version')): reason='host_catalog_target_mismatch'
    elif purpose=='listing_description' and (row.get('kind')!='feature' or
            row.get('text')!=p.get('description') or row.get('source')!=provider or
            row.get('url')!=e.get('url') or row.get('observed_at')!=p.get('observed_at')):
        reason='profile_claim_capture_mismatch'
    elif purpose=='discovery_lead': reason='discovery_is_not_listing_capability'
    elif t['provider']!='host' and (provider!=t['provider'] or row.get('source') not in (provider,provider+'-reviews')): reason='native_provider_mismatch'
    elif purpose in ('capability','counter','identity') and (not t.get('target_job_sha256') or t.get('target_profile_version')!=p.get('version')): reason='reserved_job_or_profile_version_mismatch'
    elif purpose in ('listing_description','capability','counter') and row.get('version')!=p.get('version'): reason='version_mismatch'
    elif row.get('representation')=='indexed_snippet': reason='indexed_snippet_lead_only'
    elif receipt.get('status')!='ok': reason='unsuccessful_or_unknown_receipt'
    from .claims import conflict
    reason = reason or conflict(row,t,e,scope,receipt.get('finished_at'))
    if purpose in ('review','capability','counter'):
        from .scope_relevance import attribution_risk
        target=next((j for j in (plan or {}).get('critical_jobs',())
                     if j['id']==t.get('target_job_id') and fingerprint(j)==t.get('target_job_sha256')),None)
        if purpose=='capability' and not target:
            reason=reason or 'missing_exact_operator_job'
        frontier=(plan or {}).get('frontier_scope') or scope
        reason = reason or attribution_risk(row['text'],frontier,purpose,
                                           job=target['job'] if target else None)
    if purpose in ('identity','capability','counter'):
        from .host_catalog import bound_observation
        if not bound_observation(receipt,row,e):
            reason = reason or 'unbound_external_observation'
    a=Authority(VERSION,row['evidence_id'],fingerprint(row),fingerprint(n),t['id'],receipt.get('attempt_id'),
        (receipt.get('budget_authority') or {}).get('approval_sha256'),market,platform,provider,lid,pkg,None,t.get('target_job_id'),t.get('target_job_sha256'),purpose,
        row['observed_at'],row.get('version'),p.get('version'),row['kind'],row.get('representation'),row['url'],
        'quarantined' if reason else 'exact_target_attested','unverified',reason)
    return asdict(a)


def attach(receipt, raw_items, entries, scope, *, plan=None):
    from evidence import normalize_ingest_date
    receipt['evidence_bindings']=[bind(x['row'],receipt,entries,scope,normalize_ingest_date(x['row']),plan=plan) for x in raw_items]


def require_bound_inputs(rows, receipt=None):
    """Old offline tools may still inspect manual, non-store research.
    A caller must not launder catalog records through a dossier or scorecard.
    """
    from urllib.parse import urlsplit
    def staged(r):
        host = (urlsplit(str(r.get("url", ""))).hostname or "").lower().rstrip(".")
        return (r.get("route_receipt_key") or r.get("representation") in
                ("raw_public_excerpt","publisher_declaration") or
                str(r.get("source",r.get("store",""))).lower().startswith(("bazaar","myket","catalog.","apple.")) or
                any(host == s or host.endswith("."+s) for s in ("cafebazaar.ir","myket.ir","apps.apple.com")))
    if receipt is not None:
        from .market_research import admission
        scope=receipt["scope"]
        admission(receipt,rows,scope["market"],scope["dataset"],scope["mode"])
    else:
        require(not any(staged(x) for x in rows), "staged observations require original typed market receipt")


def compile_ledger(rows, entries, receipts, scope, *, receipt=None):
    """Public projection is possible only for the sealed active cohort."""
    require(receipt and receipts==receipt.get("receipts") and scope==receipt.get("scope"),
            "original receipt, source records and scope required")
    active=[e for e in receipt["registry"] if not receipt.get("selection")
            or e["package"] in receipt["selection"]["packages"]]
    require(active==entries, "cohort drift")
    return validate_receipt(receipt,rows)["evidence_authority"]


def _compile_ledger(rows, entries, receipts, scope, *, plan):
    """Re-derive usable targets from durable receipt bindings and current cohort.
    No guessing from package, title, or old host observation metadata. Preserve
    filtered/duplicate observations as audit entries, but never as cell evidence.
    """
    from . import review_admission
    from .listing_admission import direct
    review_admission.audit(receipts,scope,visible_scope=plan.get('frontier_scope'))
    by_id=defaultdict(list); audit=[]; idx={r['evidence_id']:r for r in rows}; require(len(idx)==len(rows),'duplicate retained IDs')
    em={e['listing_id']:e for e in entries}; attempts=set()
    for rec in receipts:
        aid=rec.get('attempt_id'); bindings=rec.get('evidence_bindings',[])
        require(isinstance(bindings,list),'invalid receipt bindings')
        if bindings:
            require(aid and aid not in attempts,'duplicate or absent attempt')
            attempts.add(aid)
        for b in bindings:
            require(isinstance(b,dict) and b.get('schema_version')==VERSION,'invalid typed binding')
            task=rec.get('task') or {}; grant=rec.get('budget_authority') or {}
            require(grant.get('task_id')==task.get('id') and grant.get('task_sha256')==fingerprint(task) and grant.get('attempt_id')==aid and grant.get('stage')==task.get('stage') and grant.get('provider')==task.get('provider') and grant.get('attempt_number')==rec.get('attempt_number') and bool(grant.get('approval_sha256')),'attempt authority mismatch')
            require(b.get('task_id')==task.get('id') and b.get('attempt_id')==aid and b.get('approval_sha256')==(rec.get('budget_authority') or {}).get('approval_sha256'),'receipt/approval mismatch')
            require(task.get('id')==fingerprint({k:v for k,v in task.items() if k!='id'})[:32],'task digest drift')
            require(b.get('listing_id')==task.get('listing_id') and b.get('package')==task.get('package') and b.get('target_job_id')==task.get('target_job_id') and b.get('target_job_sha256')==task.get('target_job_sha256'),'target drift')
            require(b.get('purpose')==(HOST if task.get('provider')=='host' else NATIVE).get(task.get('stage'),'discovery_lead'),'purpose drift')
            require(b.get('canonical_product_id') is None and b.get('identity_status')=='unverified','unsupported identity authority')
            eid=b.get('evidence_id'); row=idx.get(eid); entry=em.get(b.get('listing_id')); q=deepcopy(b); reason=b.get('reason')
            if b.get('provenance_status')!='exact_target_attested':reason=reason or 'unattested_observation'
            if not row: reason=reason or 'not_retained'
            elif b.get('record_sha256')!=fingerprint(row): reason='retained_record_digest_mismatch'
            elif any(b.get(k)!=row.get(k) for k in ('market','observed_at','version','kind','representation','url')): reason='record_metadata_drift'
            elif not entry or not entry.get('profile') or not ((entry.get('pdp_validation') or {}).get('usable') or entry.get('native_identity')): reason='inactive_or_missing_target'
            elif (entry.get('provider'),entry.get('platform'),entry.get('package'),entry.get('market'),row.get('scope')) != (b.get('provider'),b.get('platform'),b.get('package'),scope.get('market'),b.get('package')): reason='listing_scope_drift'
            elif not entry.get('identity_only') and not direct(entry.get('assessment') or {}):reason='unproven_actor_job_or_availability'
            elif b['purpose']=='listing_description' and entry.get('profile_receipt_id')!=task['id']:reason='superseded_profile'
            elif entry['profile'].get('version')!=b.get('listing_version'): reason='target_version_changed'
            elif rec.get('status')!='ok': reason='unsuccessful_or_unknown_receipt'
            elif b['purpose'] in ('capability','counter','identity') and (task.get('target_profile_version')!=entry['profile'].get('version') or not b.get('target_job_sha256')): reason='reserved_job_or_profile_version_mismatch'
            elif b.get('market')!=scope.get('market') or row.get('dataset')!=scope.get('dataset'): reason='scope_or_dataset_mismatch'
            elif b['purpose'] in ('listing_description','capability','counter') and row.get('version')!=entry['profile'].get('version'): reason='version_mismatch'
            if row and not reason:
                derived=bind(row,rec,em,scope,row,plan=plan)
                if derived['reason']:
                    reason=derived['reason']
                elif any(derived[k]!=b.get(k) for k in derived if k!='raw_sha256'):
                    reason='binding_reconstruction_failed'
            q.update(provenance_status='quarantined' if reason else 'exact_target_attested',reason=reason,receipt_sha256=fingerprint(rec))
            if row and not reason and b['purpose']=='listing_description':
                from .scope_relevance import operation_proof
                # Reconstruct the operative clause from the retained observation.
                # A classifier label, card match or job ID alone has no authority.
                proof,_=operation_proof(row['text'],plan['frontier_scope'])
                q['supported_jobs']=sorted({w['job'] for w in proof} & set(entry['assessment']['job_matches']))
                q['operator_proof']=proof
                if not q['supported_jobs']:
                    q.update(provenance_status='quarantined',reason='unproven_current_operation')
            audit.append(q); by_id[eid].append(q)
    accepted={}; quarantine=[]
    for eid,row in idx.items():
        candidates=by_id.get(eid,[])
        if len(candidates)==1 and candidates[0]['provenance_status']=='exact_target_attested':accepted[eid]=candidates[0]
        else: quarantine.append({'evidence_id':eid,'reason':'duplicate_or_conflicting_authorities' if len(candidates)>1 else candidates[0]['reason'] if candidates else 'missing_typed_receipt_binding'})
    for b in audit:
        if b['evidence_id'] not in idx and b.get('reason') and b['reason']!='not_retained':
            quarantine.append({'evidence_id':b['evidence_id'],'reason':b['reason']})
    result={'schema_version':VERSION,'evidence_sha256':fingerprint(rows),'accepted':accepted,'audit':audit,'quarantine':quarantine,'identity_independence':None,'semantic_verified':False}
    return {**result,'authority_sha256':fingerprint(result)}


def validate_ledger(ledger, rows):
    require(isinstance(ledger,dict) and ledger.get('schema_version')==VERSION and ledger.get('authority_sha256')==fingerprint({k:v for k,v in ledger.items() if k!='authority_sha256'}),'ledger seal mismatch')
    require(ledger['evidence_sha256']==fingerprint(rows),'ledger evidence drift')
    idx={r['evidence_id']:r for r in rows}; require(len(idx)==len(rows),'duplicate retained IDs')
    for eid,b in ledger['accepted'].items():
        require(eid in idx and b['evidence_id']==eid and b['provenance_status']=='exact_target_attested' and b['record_sha256']==fingerprint(idx[eid]),'accepted authority drift')
    return ledger['accepted']


def group_refs(ledger, group):
    lids={x['listing_id'] for x in group['listings']}; refs=[]; context=[]
    for eid,b in ledger['accepted'].items():
        if b['listing_id'] in lids and b['market']==group['market'] and b['platform']==group['platform'] and b['package']==group['package']:
            if b['purpose']=='identity':context.append(eid)
            elif b['purpose'] in ('listing_description','review','capability','counter'):refs.append(eid)
    return refs,context


def validate_cell(ledger, group, cell):
    """Native listing evidence may receive an explicit cell-specific semantic
    attestation; targeted host evidence cannot be retargeted by that attestation.
    Identity never authorizes capability. No implicit transfer, including same package.
    """
    lids={x['listing_id'] for x in group['listings']}
    for field in ('evidence_ids','counter_evidence_ids'):
        for eid in cell.get(field,[]):
            b=ledger['accepted'].get(eid); require(b is not None,'cell references quarantined evidence')
            require(b['listing_id'] in lids and b['market']==group['market'] and b['platform']==group['platform'] and b['package']==group['package'],'cell listing/market/platform mismatch')
            require(b['purpose'] in ('listing_description','review','capability','counter'),'identity/discovery cannot authorize capability')
            require(b['target_job_id'] in (None,cell['job_id']) and (b['target_job_id'] is not None or b['purpose'] in ('listing_description','review')),'cell job mismatch')
            if b['purpose']=='review': require(b['target_job_id'] is not None, 'general review requires separate adjudication')
            if b.get('target_job_sha256') is not None: require(cell.get('job_sha256')==b['target_job_sha256'],'cell job definition mismatch')
            if b['purpose']=='counter': require(field=='counter_evidence_ids' or cell.get('status')=='counterevidence','counter search cannot authorize positive capability')
            if b['purpose']=='capability': require(field=='evidence_ids' and cell.get('status')!='counterevidence','capability search cannot silently change purpose')


def validate_landscape(matrix, rows):
    ledger=matrix.get('evidence_authority'); require(ledger is not None,'typed landscape required')
    validate_ledger(ledger,rows)
    groups={x['id']:x for x in matrix['competitors']}
    for g in groups.values():
        refs,ctx=group_refs(ledger,g)
        require(set(g['evidence_ids'])==set(refs) and set(g.get('identity_evidence_ids',[]))==set(ctx),'landscape attribution mismatch')
    for c in matrix['cells']:
        require(c['competitor_id'] in groups,'unknown competitor')
        validate_cell(ledger,groups[c['competitor_id']],c)
    return matrix


def validate_receipt(receipt, rows):
    from . import page_analysis as pages
    if pages.KEY in receipt:
        return pages.verify(receipt,rows)
    p=receipt.get('approved_plan') or {}
    require(not (p.get('native') and (pages.policy(p) or receipt.get('execution_kind')=='native_http')),
            'native PDP receipt requires complete text projection; migrate retained pages with market-page-analysis')
    return _validate_origin(receipt,rows)


def _validate_origin(receipt, rows):
    """Sealed raw research -> typed ledger -> matrix, before Canonical admission.
    Legacy schema-5 receipts stay readable, but no host attribution without a
    typed binding. Rebuild a safe derived landscape rather than editing history.
    """
    from .research_intelligence import _project_landscape as landscape
    require(receipt.get('schema_version')=='market-research-1.10-v1' and
            receipt.get('receipt_sha256')==fingerprint({k:v for k,v in receipt.items() if k!='receipt_sha256'}),
            'receipt seal mismatch')
    require(rows==receipt.get('coverage',{}).get('rows') and
            fingerprint(rows)==receipt['coverage']['evidence_sha256'],'unbound evidence')
    selection=receipt.get('selection')
    active=[e for e in receipt.get('registry',[]) if not selection or e['package'] in selection['packages']]
    from .execution import audit_receipt
    try:
        audit_receipt(receipt)
        from .listing_admission import audit_catalog
        audit_catalog(receipt['registry'],receipt['receipts'],receipt['approved_plan'])
    except (KeyError,IndexError,TypeError,AttributeError,OverflowError) as exc:
        raise ValueError('invalid execution audit structure') from exc
    ledger=_compile_ledger(rows,active,receipt.get('receipts',[]),receipt['scope'],plan=receipt['approved_plan'])
    m=receipt['competition_landscape']; actual=m.get('evidence_authority')
    require(receipt.get('evidence_authority_version')==VERSION, 'legacy evidence is read-only; no new attributions')
    require(actual==ledger,'receipt/authority ledger mismatch')
    from .execution import VERSION as execution_version
    plan=receipt.get('approved_plan') or {}
    ctx=plan.get('execution_contract') or {}
    require(ctx.get('version')==execution_version and plan.get('approval_sha256')==fingerprint({k:v for k,v in plan.items() if k!='approval_sha256'}),'invalid original plan')
    require(plan['critical_jobs']==receipt['critical_jobs'] and plan['scope']==receipt['scope'],'receipt scope or job drift')
    require(ctx['scope_id']==fingerprint([plan['scope'],plan['frontier_scope']]),'approved scope drift')
    from collections import Counter
    verified_reviews=[r for r in rows if r['kind']=='review']
    coverage=receipt['coverage']
    require(coverage['review_product_scopes']==len({r['scope'] for r in verified_reviews})
            and coverage['review_rows']==len(verified_reviews)
            and coverage['review_stars']==dict(Counter(str(r.get('stars') or 'unknown') for r in verified_reviews))
            and coverage['review_providers']==dict(Counter(r['source'] for r in verified_reviews))
            and coverage['gate_status']==('PARTIAL' if rows else 'BLOCKED'),'coverage reconstruction mismatch')
    require(set(ledger['accepted'])=={r['evidence_id'] for r in rows},'quarantine in active evidence')
    selected=receipt.get('selection')
    if selected:
        require(any(d.get('choice')=='narrow' and d.get('packages')==selected['packages'] and d.get('user_confirmed') is True for d in receipt.get('choices',[])), 'unapproved cohort')
    retry=receipt.get('retry_authority') or {}; batches={x['batch_index']:x for x in retry.get('batches',[])}
    require(retry.get('ledger_sha256')==fingerprint({k:v for k,v in retry.items() if k!='ledger_sha256'}),'dispatch ledger drift')
    for rec in receipt.get('receipts',[]):
        permit=rec.get('execution_permit') or {}
        rtask=rec['task']
        require(permit.get('version')==execution_version and permit.get('run_id')==receipt['research_id']
                and permit.get('scope_id')==ctx['scope_id'] and permit.get('route_id')==ctx['route_id']
                and permit.get('mode')==ctx['mode'] and permit.get('approval')==rec['budget_authority']['approval_sha256']
                and permit.get('task_digest')==fingerprint(rtask)
                and permit.get('attempt_id')==rec.get('attempt_id'),'execution permit drift')
        if rtask.get('query_job_id'):
            from .execution import families
            require(any(j['id']==rtask['query_job_id'] and fingerprint(j)==rtask['query_job_sha256'] and q==rtask['query']
                    for j,q in families(plan,rtask['purpose'])),'unapproved query family')
        grant=rec['budget_authority']; batch=batches.get(grant.get('batch_index')) or {}
        require(batch.get('batch_sha256')==grant.get('batch_sha256') and batch.get('approval_sha256')==grant.get('approval_sha256'),'dispatch tranche mismatch')
    validate_landscape(m,rows)
    require(isinstance(receipt.get('critical_jobs'),list),'missing bound job definitions')
    selection=receipt.get('selection'); active=[e for e in receipt['registry'] if not selection or e['package'] in selection['packages']]
    expected=landscape(active,rows,receipt['critical_jobs'],receipt['scope'],strict_listing_identity=True,authority=ledger)
    require(m==expected,'derived landscape drift')
    from .decision_scope import _split as split
    from .discovery_frontier import _scope
    require(receipt.get('frontier',{}).get('scope')==_scope(plan['frontier_scope']),'semantic scope drift')
    decision,audit=split(receipt)
    require(decision==receipt['decision_matrix'] and audit==receipt['research_audit'],'derived relevance or span drift')
    return m


def corroborate(base, rows, document, identity_records):
    """Explicit, versioned inter-listing relation, with separate authority for
    BOTH capability observations. A publisher relationship is never a substitute
    for evidence at the destination. References are context, not extra support.
    Identity review is attested by the existing credibility contract, not human
    verification. No group merge and no capability copying.
    """
    links=document.get('cross_listing_relations',[])
    require(isinstance(links,list),'cross-listing relations must be a list')
    if not links:return []
    ledger=base.get('evidence_authority');require(ledger is not None,'typed authority required for cross-listing relation')
    accepted=validate_ledger(ledger,rows);jobs={j['id']:j for j in base['jobs']};idx={r['evidence_id']:r for r in rows}
    out=[];seen=set()
    for link in links:
        keys=('source_listing_id','target_listing_id','source_identity_id','target_identity_id','source_capability_id','target_capability_id','job_id','job_sha256','version','rationale')
        require(isinstance(link,dict) and set(link)==set(keys) and all(isinstance(link[k],str) and link[k].strip() for k in keys),'incomplete cross-listing relation')
        a,b=link['source_listing_id'],link['target_listing_id'];job=jobs.get(link['job_id'])
        require(a!=b and job and fingerprint(job)==link['job_sha256'],'distinct listings and exact job required')
        relation=(a,b,link['job_id'],link['version']);require(relation not in seen,'duplicate cross-listing relation');seen.add(relation)
        verified=[];supports=[];identity_docs=[]
        for prefix,lid in (('source',a),('target',b)):
            eid=link[prefix+'_identity_id'];capid=link[prefix+'_capability_id'];i=identity_records.get(eid) or {};ib=accepted.get(eid) or {};cb=accepted.get(capid) or {}
            require(i.get('eligible') is True and i.get('canonical_id') and ib.get('purpose')=='listing_description' and ib.get('listing_id')==lid,'exact listing identity not established')
            require(i.get('record_sha256')==ib.get('record_sha256') and i.get('platform')==ib.get('platform') and i.get('market')==ib.get('market') and i.get('package')==ib.get('package') and i.get('url')==ib.get('url'),'identity target mismatch')
            proof=(i.get('review_receipt') or {}).get('authority_evidence_id');pb=accepted.get(proof) or {};pr=idx.get(proof) or {}
            require(pb.get('purpose')=='identity' and pb.get('listing_id')==lid and pr.get('verification')=='identity_document','official identity document lacks exact authority')
            require(cb.get('purpose')=='capability' and cb.get('listing_id')==lid and cb.get('target_job_id')==link['job_id'] and cb.get('target_job_sha256')==link['job_sha256'] and cb.get('version')==link['version'] and cb.get('listing_version')==link['version'],'separate exact capability observation required')
            require((cb.get('market'),cb.get('platform'),cb.get('package'))==(ib.get('market'),ib.get('platform'),ib.get('package')),'cross-listing scope drift')
            verified.append(i);supports.append(cb);identity_docs.append(pb)
        require(verified[0]['canonical_id']==verified[1]['canonical_id'] and verified[0]['market']==verified[1]['market'] and verified[0]['platform']==verified[1]['platform'],'official product relation not established')
        value={**link,'canonical_product_id':verified[0]['canonical_id'],'authority_sha256':ledger['authority_sha256'],'capability_receipt_sha256s':[x['receipt_sha256'] for x in supports], 'identity_receipt_sha256s':[x['receipt_sha256'] for x in identity_docs], 'status':'explicit_review_attested_corroboration_only','semantic_verified':False,'counts_as_additional_support':False}
        out.append({**value,'relation_sha256':fingerprint(value)})
    return out
