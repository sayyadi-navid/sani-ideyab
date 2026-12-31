"""1.10.1 decision-only view of a full, sealed research landscape.

Preserve listing-level uncertainty, prior matrix and raw receipt. A useful
profile is not proof of relevance or independent canonical identity.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from .models import fingerprint
from .discovery_frontier import classify
from . import competitors

SCHEMA='decision-scope-1.10.1-v1'


def assess(entry, scope, frontier_scope=None, schema5=False):
    old=entry.get('assessment') or {}; profile=entry.get('profile')
    if not profile:
        return 'pending',None,'no_active_usable_profile',None
    if schema5 and entry.get('identity_only'):
        return 'uncertain',None,'shared_description_not_a_witness',None
    if schema5 and old.get('reason')=='conflicting_or_negated_scope_evidence':
        return 'uncertain',None,'conflicting_or_negated_scope_evidence',None
    if schema5 and not (entry.get('pdp_validation') or {}).get('usable'):
        return 'uncertain',None,'usable_profile_not_established',None
    card={'package':entry.get('package'),'url':entry.get('url'),'title':profile.get('name')}
    scope=deepcopy(frontier_scope or scope)
    # Historical schemas may have only a retained lexical assessment and
    # profile, not the original frontier definition. Recorded match terms
    # are leads; re-check them against retained non-title text. No fabricated
    # scope or independent identity from historical metadata.
    if not schema5:
        for key,fields in {'jobs':('job_matches',),'audience_terms':('audience_matches',),
                           'specific_terms':('domain_matches',),'substitute_terms':('alternative_matches',),
                           'exclusion_terms':('exclusion_matches',)}.items():
            values=scope.get(key,[])
            values=[values] if isinstance(values,str) else list(values or [])
            # Historic alternative matches may denote adjacent OR substitute;
            # retain their recorded kind rather than silently upgrading either.
            if key=='substitute_terms' and old.get('role')!='substitute_candidate':continue
            for field in fields:values.extend(old.get(field) or [])
            scope[key]=list(dict.fromkeys(values))
        if old.get('role')=='adjacent_candidate':scope['adjacent']=list(old.get('alternative_matches') or [])
    a=classify(scope,card,evidence=profile)
    label=a['classification']
    if label=='unrelated_evidenced':return 'excluded_evidenced',None,a['reason'],a
    if not a.get('usable_evidence'):return 'uncertain',None,'useful_relevance_evidence_missing',a
    from .listing_admission import direct
    if label=='direct' and direct(a):
        return 'decision_candidate','direct',a['reason'],a
    if label in ('adjacent','substitute') and a.get('alternative_matches') and (a.get('job_matches') or a.get('audience_matches')):
        return 'decision_candidate',label,a['reason'],a
    return 'uncertain',None,'exact_job_audience_or_alternative_relation_unresolved',a


def split(receipt, landscape=None):
    from .evidence_authority import validate_receipt, require
    base=validate_receipt(receipt,receipt['coverage']['rows'])
    require(landscape is None or landscape==base,'custom landscape needs validated adjudication')
    return _split(receipt,base)


def _split(receipt, landscape=None):
    """Input must have passed receipt validation at admission (or local report).

    No network and no changes to receipt, frontier, or original coverage.
    Preserve full legacy matrix for inspection, derive decision matrix only.
    """
    m=landscape if landscape is not None else receipt['competition_landscape']
    registry=receipt.get('registry'); entries=registry if isinstance(registry,list) else []
    schema5=receipt.get('schema_version')=='market-research-1.10-v1'
    frontier=receipt.get('frontier') or {}; fs=frontier.get('scope'); cur=frontier.get('current') or {}
    scope=receipt.get('scope') or {}; selection=receipt.get('selection')
    unknown_tasks={(r.get('task',{}).get('provider'),r.get('task',{}).get('package')) for r in receipt.get('receipts',[]) if r.get('status')=='interrupted_unknown' and r.get('task',{}).get('stage') in ('profile','exploration')}
    blocked=set(receipt.get('blocked_providers') or []); unavailable=set(receipt.get('unavailable_providers') or [])
    if m.get('evidence_authority') is not None:
        from .evidence_authority import validate_landscape
        validate_landscape(m,receipt['coverage']['rows'])
    groups=m.get('competitors',[]); by_listing={l['listing_id']:g for g in groups for l in g.get('listings',[])}
    coverage=receipt.get('coverage') or {}; retained_by_id={r['evidence_id']:r for r in coverage.get('rows',[])}; retained_ids=set(retained_by_id)
    scope_key=fingerprint([scope,fs])
    by_observation={(b['listing_id'],b['task_id']):b for b in (m.get('evidence_authority') or {}).get('accepted',{}).values()
                    if b['purpose']=='listing_description'}
    listings=[]; group_decisions=defaultdict(list)
    for e in entries:
        lid=e['listing_id']; group=by_listing.get(lid); prof=e.get('profile'); old=e.get('assessment') or {}
        state=cur.get(lid,{})
        disposition,role,reason,a=assess(e,scope,fs,schema5)
        if disposition=='pending':
            if e.get('provider') in blocked:reason='source_access_restricted'
            elif (e.get('provider'),e.get('package')) in unknown_tasks:reason='interrupted_unknown_not_replayed'
            elif e.get('provider') in unavailable:reason='source_unavailable'
            elif state.get('disposition')=='screened_irrelevant_with_reason':
                # A frontier label without a current usable profile is not a fresh semantic adjudication.
                reason='previous_screening_preserved_requires_scope_review'
        if selection and e['package'] not in selection.get('packages',[]):disposition,role,reason='user_excluded',None,'outside_user_selected_scope'
        # Alternatives can inform the comparison but never become a
        # target-market witness. Keep the exact profile receipt as context.
        context_receipt=None
        if schema5 and scope.get('alternative_projection')=='profile-context-v1' and group and disposition=='decision_candidate' and role in ('substitute','adjacent') and prof:
            matching=[rec for rec in receipt['receipts'] if rec['task']['id']==e.get('profile_receipt_id')
                      and rec['task'].get('listing_id')==lid and rec['status']=='ok'
                      and (rec.get('pdp_validation') or {}).get('profile')==prof and
                      (rec.get('pdp_validation') or {}).get('usable') and prof.get('url')==e.get('url')]
            if len(matching)==1:context_receipt=fingerprint(matching[0])
        if disposition=='decision_candidate' and not context_receipt and (not group or not set(group.get('evidence_ids',[])) & retained_ids):
            disposition,role,reason='uncertain',None,'profile_has_no_retained_evidence_binding'
        # Exact description fragment must be present in the retained row for
        # this listing, not a generic group-level evidence match.
        concept_links=[]
        if a and a.get('scope_concept_evidence',{}).get('traces'):
            bound=by_observation.get((lid,e.get('profile_receipt_id')))
            if schema5 and bound:
                retained=retained_by_id.get(bound['evidence_id']) or {}
                if (retained.get('scope')==e['package'] and retained.get('url')==e.get('url')
                        and retained.get('version') and retained['version']==prof.get('version')
                        and fingerprint(retained)==bound['record_sha256']):
                    for trace in a['scope_concept_evidence']['traces']:
                        if trace['profile_sha256']!=fingerprint(prof) or trace['content_sha256']!=fingerprint(retained['text']):continue
                        for assertion in trace['spans']:
                            lo,hi=assertion['clause']
                            witness=dict(**assertion,fragment=retained['text'][lo:hi],listing_id=lid,
                                version=retained['version'],source=retained['source'],observed_at=retained['observed_at'],
                                purpose=bound['purpose'],scope_sha256=scope_key,job_sha256=fingerprint(assertion['job']),
                                evidence_id=bound['evidence_id'],evidence_sha256=bound['record_sha256'],
                                attempt_id=bound['attempt_id'],receipt_sha256=bound['receipt_sha256'],
                                semantic_status='publisher_text_machine_inference',independent_verification=None)
                            # Preserve both public component views. A common ID
                            # prevents the two spans from becoming two witnesses.
                            aid=fingerprint(witness)
                            kinds=('job','audience') if assertion['polarity']=='positive' else (assertion['polarity'],)
                            for kind in kinds:
                                concept_links.append({**witness,'kind':kind,'assertion_id':aid})
            if schema5 and role=='direct' and not any(t['polarity']=='positive' for t in concept_links):
                disposition,role,reason='uncertain',None,'concept_fragments_not_bound_to_exact_retained_listing'
        # If an original landscape grouped listings with conflicting relevance,
        # keep the conflict in the queue until identity/relevance is resolved.
        if group and group.get('relevance_status')=='cross_listing_role_conflict' and disposition=='decision_candidate':
            disposition,role,reason='uncertain',None,'cross_listing_role_conflict'
        obs=e.get('observations') or []
        item={'listing_id':lid,'package':e['package'],'provider':e.get('provider'),'market':e.get('market'),'platform':e.get('platform'),'url':e.get('url'),
              'group_id':group['id'] if group else None,'canonical_id':group.get('canonical_id') if group else None,
              'identity_status':group.get('identity_status','unverified') if group else 'unverified',
              'profile_name':prof.get('name') if prof else None,'profile_sha256':fingerprint(prof) if prof else None,
              'profile_receipt_id':e.get('profile_receipt_id'),'pdp_status':(e.get('pdp_validation') or {}).get('status') or ('unverified_legacy_raw_missing' if prof and not schema5 else None),
              'source_status':'access_restricted' if e.get('provider') in blocked else 'unavailable' if e.get('provider') in unavailable else 'not_marked_blocked_or_unavailable',
              'disposition':state.get('disposition') or (e.get('disposition') or {}).get('status') if isinstance(e.get('disposition'),dict) else state.get('disposition') or e.get('disposition'),
              'frontier_reason':state.get('reason'),'prior_assessment':deepcopy(old),
              **({'context_receipt_sha256':context_receipt} if context_receipt else {}),'decision_disposition':disposition,'decision_role':role,'decision_reason':reason,'relevance_assessment':a,
              'relevance_independently_verified':False,'scope_concept_links':concept_links,'scope_evidence_ids':deepcopy(group.get('evidence_ids',[])) if group else [],
              'provenance':{'observation_count':len(obs),'observations_sha256':fingerprint(obs),
                            'task_ids':list(dict.fromkeys(o.get('task_id') for o in obs if o.get('task_id'))),
                            'listing_record_sha256':fingerprint(e)},
              'next':'audit/reinstate or seek scoped job/audience evidence under explicit approval' if disposition!='decision_candidate' else 'verify identity and exact job cells; no absence claim'}
        listings.append(item)
        if group:group_decisions[group['id']].append(item)
    included=[]; excluded_groups=[]; uncertain_groups=[]
    for g in groups:
        evaluations=group_decisions.get(g['id'],[])
        roles={x['decision_role'] for x in evaluations if x['decision_disposition']=='decision_candidate'}
        if evaluations and len(roles)==1 and all(x['decision_disposition']=='decision_candidate' for x in evaluations):
            included.append({**deepcopy(g),'role':next(iter(roles)), 'relevance_status':'evidence_screened_not_independent',
                             'decision_listing_ids':[x['listing_id'] for x in evaluations]})
        elif evaluations and all(x['decision_disposition'] in ('excluded_evidenced','user_excluded') for x in evaluations):
            excluded_groups.append({'id':g['id'],'reasons':sorted({x['decision_reason'] for x in evaluations})})
        else:
            uncertain_groups.append({'id':g['id'],'reasons':sorted({x['decision_reason'] for x in evaluations}) or ['registry_or_relevance_not_available']})
    ids={x['id'] for x in included}; cells=[deepcopy(c) for c in m['cells'] if c['competitor_id'] in ids]
    counts=dict(Counter(c['status'] for c in cells)); bound=sum(bool(c.get('evidence_ids')) and c.get('status') not in ('unknown','not_found') for c in cells)
    # A bound host assertion is not independently adjudicated truth.
    result={'schema_version':SCHEMA,'source_landscape_sha256':m['landscape_sha256'],'evidence_sha256':m['evidence_sha256'],
            'scope':deepcopy(scope),'jobs':deepcopy(m['jobs']),'competitors':included,'cells':cells,
            'cell_denominator':len(cells),'unknown_count':counts.get('unknown',0),'unknown_rate':counts.get('unknown',0)/len(cells) if cells else None,
            'status_counts':counts,'evidence_bound_cell_count':bound,
            'independently_semantically_verified_cell_count':sum(c.get('semantic_verified') is True for c in cells),
            'verified_products':len({g['canonical_id'] for g in included if g.get('canonical_id')}),
            'identity_candidate_group_count':len(included),'identity_independence':None,
            'verified_product_ratio':len({g['canonical_id'] for g in included if g.get('canonical_id')})/len(included) if included else None,
            'excluded_groups':excluded_groups,'uncertain_groups':uncertain_groups,
            'prior_full_matrix_denominator':m['cell_denominator'],'prior_full_matrix_status_counts':deepcopy(m['status_counts']),
            'quality_improvement_established':False,'absence_established':False,'implementation_authorized':False}
    result['decision_matrix_sha256']=fingerprint(result)
    audit={'schema_version':SCHEMA,'registry_present':isinstance(registry,list),'registry_sha256':fingerprint(registry) if isinstance(registry,list) else None,
           'source_landscape_sha256':m['landscape_sha256'],'listing_count':len(listings) if isinstance(registry,list) else None,
           'listings':listings,'disposition_counts':dict(Counter(x['decision_disposition'] for x in listings)),
           'review_queue':[{'listing_id':x['listing_id'],'package':x['package'],'group_id':x['group_id'],'reason':x['decision_reason'],'next':x['next']}
                           for x in listings if x['decision_disposition'] in ('uncertain','pending')],
           'excluded_groups':excluded_groups,'uncertain_groups':uncertain_groups,
           'dual_coverage':deepcopy(coverage.get('dual_coverage')),
           'legacy_coverage':{k:coverage.get(k) for k in ('eligible_profiles','profiled_listings','profile_ratio')},
           'no_registry_rows_dropped':isinstance(registry,list) and len(listings)==len(registry),'implementation_authorized':False}
    if m.get('evidence_authority') is not None:
        audit['evidence_authority_quarantine']=deepcopy(m['evidence_authority']['quarantine'])
    audit['audit_sha256']=fingerprint(audit)
    return result,audit


def specification(matrix):
    # A row must still have ledger refs for the legacy Canonical validator.
    cs=[{k:c[k] for k in ('id','name','role','evidence_ids')} for c in matrix['competitors']]
    return {'jobs':deepcopy(matrix['jobs']),'competitors':cs,'cells':deepcopy(matrix['cells'])}
