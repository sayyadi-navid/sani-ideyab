"""Versioned report QA, independent of opportunity/business scoring.

Deterministic probes and host review *targets*, not automatic entailment. The
receipt is bound to the full report (excluding itself) and input records.
Missing information creates a review action; known contradictions block.
"""
from collections import Counter
import math
import re
import unicodedata
from .models import fingerprint

VERSION = 1
RUBRIC = 'report-quality-1.5-v1'
SECTIONS = ('claims', 'evidence', 'coverage', 'competition', 'problem_audience',
            'innovation', 'features', 'ux', 'engineering', 'economics',
            'execution', 'consistency', 'profile')
# Explicit report roots; receipt/legacy copies are never review targets.
DOSSIER_ROOTS = {
    'decision_brief': 'problem_audience', 'research_context': 'competition',
    'features': 'features', 'ux_flows': 'ux', 'engineering': 'engineering',
    'business_assumptions': 'economics', 'commercial_plan': 'economics',
    'risks': 'engineering', 'validation_plan': 'execution',
    'delivery_plan': 'execution', 'competitive_actions': 'competition',
    'innovation_portfolio': 'innovation', 'profile_details': 'profile',
    'gate': 'consistency', 'quality_plan': 'execution', 'limitations': 'coverage',
    'source_registry': 'evidence', 'coverage': 'coverage',
}
ROOTS = {
    'dossier': DOSSIER_ROOTS,
    'feasibility': {'brief': 'problem_audience', 'results': 'claims', 'evidence_audit': 'coverage',
                    'claim_targets': 'claims', 'limitations': 'coverage',
                    'decision_proposed': 'consistency'},
    'open': {'scope': 'problem_audience', 'clusters': 'problem_audience',
             'opportunities': 'competition', 'claim_targets': 'claims',
             'area_audit': 'coverage', 'coverage': 'coverage', 'limitations': 'coverage'},
    'refresh': {'trends': 'competition', 'counter_comparisons': 'competition',
                'display_label_comparisons': 'competition', 'note': 'coverage',
                'decision': 'consistency'},
}
OWNERS = dict(zip(SECTIONS, ('Reviewer', 'Research', 'Research', 'Product',
    'Product', 'Product', 'Product/QA', 'UX', 'Engineering/Security',
    'Business', 'QA', 'QA', 'Domain specialist')))


def normalized(value):
    # Ignore presentation punctuation, not operators or numeric sign/decimal.
    text=unicodedata.normalize('NFKC', str(value)).casefold()
    text=text.replace('≥','>=').replace('≤','<=').replace('−','-')
    text=re.sub(r'(?<=\d)\.(?=\d)', 'DECIMAL_POINT', text)
    text=re.sub(r'(?<!\w)-(?=\d)', 'MINUS_SIGN', text)
    text=text.replace('!=','≠')
    return ''.join(c for c in text if c.isalnum() or c in '<>=+%±/×÷≠')


def report_hash(report):
    return fingerprint({k: v for k, v in report.items() if k != 'report_quality'})


def representation(rows):
    counts = Counter(r.get('representation') or 'unspecified' for r in rows)
    return {'record_count': len(rows), 'representations': dict(sorted(counts.items())),
            'raw_replay': bool(rows) and all(r.get('representation') == 'raw_public_excerpt'
                    and r.get('dataset') == 'real' for r in rows),
            'note': 'Raw representation is supplied metadata, not authenticated retrieval. '
                    'Paraphrase, fixture and unspecified text cannot establish a literal quotation.'}


def _mode(report):
    if 'features' in report and 'gate' in report: return 'dossier'
    if 'brief' in report: return 'feasibility'
    if 'opportunities' in report: return 'open'
    if 'trends' in report or 'counter_comparisons' in report: return 'refresh'
    raise ValueError('unrecognized report shape')


def _pointer(part):
    return str(part).replace('~', '~0').replace('/', '~1')


def _refs(doc, key='evidence_ids'):
    v = doc.get(key, []) if isinstance(doc, dict) else []
    return {i for i in v if isinstance(i, str)} if isinstance(v, list) else set()


def _feature_refs(items):
    return set().union(*(_refs(i, 'feature_ids') for i in items))


def targets(report, mode):
    """Capture actual leaf text/numbers, not falsely claim automatic atomization.

    JSON pointer hashes bind the reviewer to an exact output value. Inherited
    references are hints, not necessarily support for each leaf assertion.
    """
    found = []
    skip = {'credibility', 'input_fingerprints', 'identity', 'report_quality',
            'id', 'evidence_ids', 'counter_evidence_ids', 'feature_ids',
            'validation_ids', 'assumption_ids', 'dependencies', 'depends_on',
            'review_receipt', 'evidence_links', 'target_sha256'}
    def walk(value, path, section, support, counter):
        if isinstance(value, dict):
            support = support | _refs(value)
            counter = counter | _refs(value, 'counter_evidence_ids')
            for k, v in sorted(value.items()):
                if k not in skip and not k.startswith('reported_'):
                    child_section=section
                    if path=='/results':
                        child_section={'annotations.json':'evidence','opportunity.json':'consistency','competitor-matrix.json':'competition','competition.json':'competition','product-blueprint.json':'features','business-scenarios.json':'economics','quality.json':'claims'}.get(k,section)
                    if path=='/research_context':
                        child_section={'coverage':'coverage','audience':'problem_audience','objective':'problem_audience','opportunity':'problem_audience','business_scenarios':'economics'}.get(k,section)
                    walk(v, path + '/' + _pointer(k), child_section, support, counter)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, path + '/' + str(i), section, support, counter)
        elif value is not None and isinstance(value, (str, int, float, bool)):
            found.append({'path': path, 'section': section, 'target_sha256': fingerprint(value),
                          'support_hints': sorted(support), 'counter_hints': sorted(counter),
                          'status': 'needs_classification_and_entailment_review'})
    for root, section in ROOTS[mode].items():
        if root in report:
            walk(report[root], '/' + root, section, set(), set())
    return found


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _threshold_interval(op, value):
    if op == 'gte': return (value, math.inf, True, False)
    if op == 'gt': return (value, math.inf, False, False)
    if op == 'lte': return (-math.inf, value, False, True)
    if op == 'lt': return (-math.inf, value, False, False)
    if op == 'eq': return (value, value, True, True)
    raise ValueError('invalid measurement operator')


def _overlap(a, b):
    left, right = max(a[0], b[0]), min(a[1], b[1])
    if left < right: return True
    if left > right: return False
    return all((left != x[0] or x[2]) and (left != x[1] or x[3]) for x in (a, b))


def validate_plan(plan, report):
    """Optional host-authored measurable targets; absence is not a failure.

    A structured measure is not a test result. Cross-check typed success/stop
    only on the same measurement population and unit, never guess from prose.
    """
    if not isinstance(plan, dict) or type(plan.get('schema_version')) is not int or plan['schema_version'] != 1:
        raise ValueError('quality_plan schema_version=1 required')
    metrics = plan.get('measurements', [])
    if not isinstance(metrics, list) or len(metrics) > 500: raise ValueError('invalid measurements')
    features = {f['id']: f for f in report['features']}
    validations = {v['id']: v for v in report['validation_plan']}
    seen, grouped, out = set(), {}, []
    for m in metrics:
        if not isinstance(m, dict): raise ValueError('measurement object required')
        typ, id_, index = m.get('target'), m.get('target_id'), m.get('index', 0)
        if type(index) is not int or index < 0 or not isinstance(id_, str): raise ValueError('measurement target invalid')
        key = (typ, id_, index)
        if key in seen: raise ValueError('duplicate measurement target')
        seen.add(key)
        if typ == 'feature_acceptance':
            if id_ not in features or index >= len(features[id_]['acceptance']): raise ValueError('unknown acceptance target')
        elif typ in {'validation_success', 'validation_stop'}:
            if id_ not in validations or index != 0: raise ValueError('unknown validation target')
        else: raise ValueError('unknown measurement target type')
        # 1.6.1: observable outcomes use an explicit expected result, method and
        # population. They are proposals, not tests already performed.
        if m.get('kind') == 'observable':
            if any(not isinstance(m.get(k),str) or not m[k].strip() for k in ('method','population','expected')):
                raise ValueError('observable measurement requires method, population and expected result')
            if any(k in m for k in ('threshold','operator','unit','measure','sample_size')):
                raise ValueError('observable measurement must not include numeric threshold fields')
            if typ.startswith('validation_'):
                group=(id_,m['population'],m['method'],'observable')
                grouped.setdefault(group,{})[typ]=normalized(m['expected'])
            out.append({k:m[k] for k in ('target','target_id','kind','method','population','expected')}|{'index':index})
            continue
        if m.get('kind','numeric')!='numeric':raise ValueError('invalid measurement kind')
        for field in ('measure', 'unit', 'method', 'population'):
            if not isinstance(m.get(field), str) or not m[field].strip(): raise ValueError('measurement '+field+' required')
        if not _finite(m.get('threshold')): raise ValueError('finite threshold required')
        if type(m.get('sample_size')) is not int or m['sample_size'] <= 0: raise ValueError('positive sample denominator required')
        interval = _threshold_interval(m.get('operator'), m['threshold'])
        if typ.startswith('validation_'):
            group = (id_, m['measure'], m['unit'], m['population'], m['method'], m['sample_size'])
            grouped.setdefault(group, {})[typ] = interval
        out.append({k: m[k] for k in ('target','target_id','measure','unit','method','population','threshold','operator','sample_size')} | {'index': index})
    overlaps = [k[0] for k, g in grouped.items() if len(g)==2 and (g['validation_success']==g['validation_stop'] if k[-1]=='observable' else _overlap(g['validation_success'],g['validation_stop']))]
    result={'schema_version': 1, 'measurements': out, 'overlapping_validation_ids': sorted(set(overlaps)),
            'status': 'proposed_measurements_not_results'}
    # Host proposals must keep hypotheses and observed facts separate. No
    # persona or controls are generated from an empty or weak sample.
    if 'persona' in plan:
        persona=plan['persona']
        if not isinstance(persona,dict) or persona.get('basis')!='hypothesis': raise ValueError('persona must be a hypothesis pending semantic review')
        fields=('audience','job','context','alternative')
        if any(not isinstance(persona.get(k),str) or not persona[k].strip() for k in fields): raise ValueError('persona fields required')
        refs=persona.get('validation_ids',[])
        if not isinstance(refs,list) or not refs or not set(refs)<=validations.keys(): raise ValueError('persona requires linked validation')
        result['persona']={k:persona[k] for k in fields}|{'basis':'hypothesis','validation_ids':refs}
    if 'domain_controls' in plan:
        controls=plan['domain_controls']
        allowed={'core_loop','progression','retention','economy_fairness','accessibility','entitlement_recovery'} if report['profile']=='game' else {'workflow','data_recovery','offline','access','privacy','accessibility'}
        if not isinstance(controls,dict) or set(controls)-allowed: raise ValueError('domain controls incompatible with profile')
        for key,control in controls.items():
            if not isinstance(control,dict) or not isinstance(control.get('proposal'),str) or not control['proposal'].strip(): raise ValueError('domain control proposal required')
            ids=control.get('validation_ids',[])
            if not isinstance(ids,list) or not ids or not set(ids)<=validations.keys(): raise ValueError('domain control requires validation link')
        result['domain_controls']={k:{'proposal':v['proposal'],'validation_ids':v['validation_ids']} for k,v in controls.items()}
    if 'economic_scenarios' in plan:
        from .economics import scenario_model
        scenario=plan['economic_scenarios']
        if not isinstance(scenario,dict) or scenario.get('basis')!='hypothesis': raise ValueError('economic scenarios must be explicitly hypothetical')
        if len(scenario.get('scenarios',[]))<3: raise ValueError('three hypothetical scenarios required')
        result['economic_scenarios']=scenario_model(scenario)
    return result


def audit_report(report, rows=None, mode=None):
    if not isinstance(report,dict): raise ValueError('report must be object')
    rows = rows or []
    mode = mode or _mode(report)
    if rows:
        from evidence import audit
        from .analysis import unique_rows
        if audit(rows)['rejected']: raise ValueError('invalid evidence records')
        rows=unique_rows(rows)
        scope=report.get('brief',report.get('scope',report))
        if any(r['market']!=scope.get('market') or (scope.get('dataset') is not None and r['dataset']!=scope['dataset']) for r in rows): raise ValueError('report evidence cohort mismatch')
        expected=report.get('input_fingerprints',{}).get('evidence') or report.get('quality_evidence_sha256')
        if expected and expected!=fingerprint(rows): raise ValueError('report evidence fingerprint mismatch')
    if mode not in ROOTS or _mode(report) != mode: raise ValueError('report mode mismatch')
    checks, issues = [], []
    def probe(section, code, ok, path, action, *, hard=False, applicable=True):
        status = ('not_applicable' if not applicable else 'pass' if ok else 'hard_fail' if hard else 'review_required')
        checks.append({'section': section, 'code': code, 'status': status, 'path': path})
        if status in {'hard_fail','review_required'}:
            issues.append({'section': section, 'code': code, 'severity': 'block' if hard else 'review',
                           'path': path, 'owner': OWNERS[section], 'action': action})
    p = probe
    idx = {r['evidence_id']: r for r in rows}
    actual_targets = targets(report, mode)
    if rows:
        missing = sorted({i for t in actual_targets for i in t['support_hints']+t['counter_hints'] if i not in idx})
        p('claims','reference_ids_resolve',not missing,'/','Repair unknown references; do not fabricate or silently drop.',hard=True)
    else:
        p('claims','reference_records_supplied',False,'/','Provide exact evidence rows to audit references.')
    rep = representation(rows)
    p('evidence','raw_or_derived_declared',bool(rows) and 'unspecified' not in rep['representations'],'/','Record representation for each observation; do not infer raw text.')
    p('coverage','sampling_limit_present',bool(report.get('limitations') or report.get('note')),'/limitations','Specify actual sampling limits.')
    p('claims','semantic_review_required',False,'/','Classify and review exact target values and atomic claims against supporting and opposing evidence.')
    if mode == 'dossier':
        fs = report['features']; active = {f['id'] for f in fs if f['phase']!='exclude'}
        vs = report['validation_plan']; ms = report['delivery_plan']; vm = {v['id']: _refs(v,'feature_ids') for v in vs}
        d = report['decision_brief']; ctx = report['research_context']; eng = report['engineering']
        p('evidence','counter_evidence',bool(d['counter_evidence_ids']),'/decision_brief','Collect opposing evidence or document search and absence.')
        identity = report.get('credibility',{}).get('identity',{})
        p('evidence','independent_products',identity.get('verified_product_count',0)>=2,'/credibility','Verify distinct product identity and provenance; do not count listings as products.')
        stars = {r.get('stars') for r in rows if r.get('kind')=='review'}
        p('coverage','star_strata_complete',{1,2,3,4,5}<=stars,'/research_context/coverage','Sample available missing rating groups or report why unavailable.')
        polarities={r.get('sentiment') for r in rows if r.get('kind')=='review'}
        p('coverage','positive_negative_review_sample',{'positive','negative'}<=polarities,'/research_context/coverage','Sample both polarities; labels are reported, not human-verified.')
        ca = report['competitive_actions']
        p('competition','positive_negative_actions',{'strength','weakness'}<={a['kind'] for a in ca},'/competitive_actions','Translate both strengths and weaknesses to actions.')
        for key in ('competitor_matrix','market_growth','market_share'):
            p('competition',key,bool(ctx.get(key)),'/research_context/'+key,'Obtain verified measurements or keep unknown with validation task.')
        p('competition','dated_price',any(a['status']=='observed' and a.get('metric')=='listed_price' for a in report['business_assumptions']),'/business_assumptions','Verify dated price and unit; do not infer purchases.')
        p('problem_audience','audience_preserved',bool(ctx.get('audience') or (ctx.get('opportunity') or {}).get('audience')),'/research_context','Preserve brief audience as hypothesis, validate persona/JTBD.')
        p('problem_audience','persona_plan',bool(report.get('quality_plan',{}).get('persona')),'/research_context','Host review: specify a persona hypothesis, problem severity, alternatives and linked validation; do not invent demographic facts.')
        p('innovation','hypotheses_linked',all(f['phase']=='exclude' or f['id'] in _feature_refs(vs) for f in fs if f['basis']=='hypothesis'),'/innovation_portfolio','Link each active hypothesis to an experiment.')
        for i,f in enumerate(fs):
            path=f'/features/{i}'
            p('consistency','hypothesis_not_committed',f['basis']!='hypothesis' or f['phase']!='mvp',path,'Validate before MVP commitment.',hard=True)
            p('features','acceptance_present',bool(f.get('acceptance')),path+'/acceptance','Write observable Given/When/Then tests.')
        p('features','baseline_and_exclusion',any(f['basis']=='requirement' and f['phase']!='exclude' for f in fs) and any(f['phase']=='exclude' for f in fs),'/features','Separate baseline, differentiation and explicit exclusions.')
        p('ux','feature_mapping',active<=_feature_refs(report['ux_flows']),'/ux_flows','Map each active feature to a user flow and recovery states.')
        p('engineering','feature_mapping',active<=_feature_refs(eng['architecture']),'/engineering/architecture','Map active feature to technical decisions and alternatives.')
        for i,a in enumerate(eng['architecture']):
            p('engineering','distinct_alternative',normalized(a['decision'])!=normalized(a['alternative']),f'/engineering/architecture/{i}','Provide distinct viable alternatives.',hard=True)
        p('engineering','cost_and_risk',bool(report['risks'] and report['commercial_plan'].get('cost_drivers')), '/engineering','Identify cost drivers and risk owners; estimate only with inputs.')
        economic=ctx.get('business_scenarios') or report.get('quality_plan',{}).get('economic_scenarios')
        p('economics','scenario_inputs',bool(economic and len(economic.get('scenarios',[]))>=3),'/research_context/business_scenarios','Supply currency, three scenarios and assumptions or keep the forecast unavailable.')
        p('economics','unknown_no_numbers',all(a['value'] is None and a['unit'] is None for a in report['business_assumptions'] if a['status']=='unknown'),'/business_assumptions','Remove unsupported numeric claims.',hard=True)
        p('execution','active_feature_validation',active<=_feature_refs(vs),'/validation_plan','Assign experiment to every active feature.')
        for i,v in enumerate(vs):
            p('execution','distinct_success_stop',normalized(v['success'])!=normalized(v['stop']),f'/validation_plan/{i}','Define disjoint observable success and stop conditions.',hard=True)
        p('execution','delivery_plan_present',bool(ms),'/delivery_plan','Add milestone ownership, dependency and exit tests.')
        for i,m in enumerate(ms):
            covered = set().union(*(vm.get(id_,set()) for id_ in m['validation_ids']))
            p('execution','milestone_test_coverage',_refs(m,'feature_ids')<=covered,f'/delivery_plan/{i}','Link milestone to tests covering its own features.',hard=True)
        plan = report.get('quality_plan',{})
        measured = {(m['target_id'],m['target'],m['index']) for m in plan.get('measurements',[])}
        for i,f in enumerate(fs):
            if f['phase']=='exclude': continue
            for j,_ in enumerate(f['acceptance']):
                p('features','typed_acceptance_measure',(f['id'],'feature_acceptance',j) in measured,f'/features/{i}/acceptance/{j}','Specify measurable or independently observable outcome, test population and method; prose requires review.')
        for i,v in enumerate(vs):
            p('execution','typed_success_stop',all((v['id'],t,0) in measured for t in ('validation_success','validation_stop')),f'/validation_plan/{i}','Provide typed thresholds or independently reviewed observable pass/stop criteria.')
        for id_ in plan.get('overlapping_validation_ids',[]):
            p('execution','overlapping_typed_thresholds',False,'/quality_plan','Disjoint thresholds required for '+id_,hard=True)
        p('consistency','no_build_authorization',report['gate'].get('implementation_authorized') is False,'/gate','Report quality is not build authorization.',hard=True)
        required={'core_loop','progression','retention','economy_fairness','accessibility','entitlement_recovery'} if report['profile']=='game' else {'workflow','data_recovery','offline','access','privacy','accessibility'}
        for key in sorted(required):
            p('profile','domain_control_'+key,key in plan.get('domain_controls',{}),'/quality_plan/domain_controls','Specify '+key+' test and review with domain specialist; plan is not result.')
        p('execution','risk_validation',all(r.get('validation_ids') for r in report['risks']),'/risks','Link risk mitigation to a validation step.')
        p('consistency','excluded_features_not_executed',(_feature_refs(vs)|_feature_refs(ms))<=active,'/delivery_plan','Excluded features cannot be executed or committed.',hard=True)
    elif mode == 'feasibility':
        res=report['results']; b=report['brief']
        p('problem_audience','brief_audience',bool(b.get('audience')),'/brief/audience','Supply audience and validation objective.')
        for section,key in [('competition','competitor-matrix.json'),('features','product-blueprint.json'),('economics','business-scenarios.json'),('claims','quality.json')]:
            p(section,'stage_document_present',key in res,'/results/'+_pointer(key),'Supply and review '+key,applicable=key!='business-scenarios.json' or b.get('business_plan',True))
        p('consistency','no_build_authorization',report.get('decision_proposed')!='BUILD_CANDIDATE' and report.get('credibility',{}).get('implementation_authorized') is False,'/decision_proposed','Keep decision subject to independent review.',hard=True)
    elif mode == 'open':
        p('problem_audience','clusters',bool(report.get('clusters')),'/clusters','Identify problem clusters and alternatives.')
        for i,o in enumerate(report.get('opportunities',[])):
            p('execution','falsifier',bool(o.get('falsifier')),f'/opportunities/{i}','Provide falsifiable next experiment.')
            p('consistency','no_build_authorization',o.get('decision')!='BUILD_CANDIDATE',f'/opportunities/{i}','Keep research provisional.',hard=True)
    else:
        p('competition','comparable_listing_counters',bool(report.get('trends') or report.get('counter_comparisons')),'/','Obtain comparable listing snapshots; missing is unknown.')
        p('consistency','no_verified_growth_inference',not report.get('emerging_candidates') and report.get('verified_product_growth_count',0)==0,'/','Do not infer product growth without canonical identity evidence.',hard=True)
    sections={}
    for s in SECTIONS:
        c=[x for x in checks if x['section']==s and x['status']!='not_applicable']; failed=sum(x['status']=='hard_fail' for x in c)
        sections[s]={'passed':sum(x['status']=='pass' for x in c),'denominator':len(c),'hard_fail':failed,
            'status':'blocked' if failed else 'review_required' if c else 'deferred_or_not_applicable',
            'semantic_status':'not_independently_adjudicated'}
    blocked=any(i['severity']=='block' for i in issues)
    return {'schema_version':VERSION,'rubric_id':RUBRIC,'mode':mode,'report_sha256':report_hash(report),
        'evidence_sha256':fingerprint(rows) if rows else None,'representation':rep,
        'status':'blocked' if blocked else 'review_required','sections':sections,'checks':checks,
        'actions':issues,'review_targets':actual_targets,'target_count':len(actual_targets),
        'semantic_precision':None,'semantic_recall':None,'semantic_quality_score':None,
        'business_score':None,'limitations':['Structural passes and review targets are not claim truth or human accuracy.',
            'Stage-deferred sections are not counted as completed; independent semantic review remains required.']}


def attach(report, rows=None, mode=None):
    receipt=audit_report(report,rows,mode)
    if receipt['status']=='blocked':
        mode=receipt['mode']
        if mode=='dossier':
            report['gate']['status']='blocked'; report['gate']['implementation_authorized']=False
        elif mode=='feasibility': report['status']='blocked'; report['quality_status']='blocked'
        elif mode=='open': report['quality_status']='blocked'
        # Re-bind after mutation. Refresh is informational only, no scheduler effect.
        receipt=audit_report(report,rows,mode)
    report['report_quality']=receipt
    return report


def _at_pointer(document, path):
    value=document
    for part in path.split('/')[1:]:
        key=part.replace('~1','/').replace('~0','~')
        value=value[int(key)] if isinstance(value,list) else value[key]
    return value


def review_report(report, rows, review):
    """Validate host-submitted atomic review, never claim verified reviewer independence.

    Every classified claim binds an output leaf and exact referenced records.
    Receipt includes no quote text or source excerpts. Uncovered targets stay open.
    """
    from .analysis import unique_rows
    receipt=audit_report(report,rows)
    rows=unique_rows(rows)
    if not isinstance(review,dict) or type(review.get('schema_version')) is not int or review['schema_version']!=1:
        raise ValueError('review schema_version=1 required')
    if review.get('report_sha256')!=receipt['report_sha256'] or review.get('evidence_sha256')!=receipt['evidence_sha256']:
        raise ValueError('review input fingerprint mismatch')
    for k in ('reviewer','method','role','model_version'):
        if not isinstance(review.get(k),str) or not review[k].strip(): raise ValueError(k+' required')
    atoms=review.get('claims')
    if not isinstance(atoms,list) or len(atoms)>10000: raise ValueError('bounded atomic claims required')
    tm={t['path']:t for t in receipt['review_targets']}; idx={r['evidence_id']:r for r in rows}
    seen=set(); covered=set(); results=[]
    for a in atoms:
        if not isinstance(a,dict): raise ValueError('claim object required')
        id_,path=a.get('id'),a.get('path'); t=tm.get(path)
        if not isinstance(id_,str) or not id_ or id_ in seen or not t or a.get('target_sha256')!=t['target_sha256']: raise ValueError('duplicate or unbound claim target')
        seen.add(id_)
        leaf=_at_pointer(report,path); fragment=a.get('target_fragment')
        if isinstance(leaf,str):
            if not isinstance(fragment,str) or not fragment.strip() or fragment not in leaf: raise ValueError('claim fragment must occur in exact target')
        elif type(fragment)!=type(leaf) or fragment!=leaf: raise ValueError('claim value must equal exact target')
        if any(not isinstance(a.get(k),str) or not a[k].strip() for k in ('statement','rationale')): raise ValueError('claim statement and rationale required')
        kind=a.get('kind'); verdict=a.get('verdict')
        if kind not in {'factual','quotation','hypothesis','design','unknown','nonclaim'} or verdict not in {'supported','contradicted','insufficient','proposal_only','not_applicable'}: raise ValueError('invalid claim classification')
        for key in ('evidence_ids','counter_evidence_ids'):
            ids=a.get(key,[])
            if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids): raise ValueError('invalid claim reference list')
        refs=_refs(a); counter=_refs(a,'counter_evidence_ids'); hashes=a.get('record_sha256',{})
        if refs&counter or (refs|counter)-idx.keys() or hashes!={i:fingerprint(idx[i]) for i in refs|counter}: raise ValueError('unknown, overlapping or stale claim evidence')
        if not isinstance(a.get('counter_search'),str) or not a['counter_search'].strip(): raise ValueError('counter search rationale required')
        flags=[]
        if verdict=='supported' and kind in {'factual','quotation'} and not refs: flags.append('unsupported_factual_claim')
        if verdict=='supported' and kind in {'hypothesis','design','unknown','nonclaim'}: flags.append('misclassified_proposal_as_fact')
        if kind=='quotation':
            quote=a.get('quote_text')
            if not isinstance(quote,str) or not quote.strip(): raise ValueError('quote_text required for exact quotation')
            if not isinstance(fragment,str) or quote not in fragment: raise ValueError('quotation must occur in reported target fragment')
            raw=[idx[i] for i in refs if idx[i].get('representation')=='raw_public_excerpt' or idx[i].get('dataset')=='synthetic']
            if not raw: flags.append('literal_quote_unverifiable_from_derived_data')
            elif not any(quote in r.get('text','') for r in raw): flags.append('quotation_not_in_referenced_record')
        if verdict=='contradicted': flags.append('reviewer_reported_contradiction')
        if verdict=='supported' and any(idx[i].get('dataset')=='synthetic' for i in refs): flags.append('synthetic_support_not_market_proof')
        identity=report.get('credibility',{}).get('identity',{}).get('records',{})
        if verdict=='supported' and any(idx[i].get('dataset')=='real' and not identity.get(i,{}).get('eligible') for i in refs): flags.append('identity_or_provenance_not_qualified')
        if verdict=='supported' and kind in {'factual','quotation'} and not refs<=set(t['support_hints']): flags.append('support_not_linked_at_target')
        hard=bool(set(flags)&{'unsupported_factual_claim','misclassified_proposal_as_fact','quotation_not_in_referenced_record','reviewer_reported_contradiction'})
        effective='blocked' if hard else 'review_required' if flags or verdict=='insufficient' else 'host_attested_not_independently_verified'
        results.append({'id':id_,'path':path,'kind':kind,'reported_verdict':verdict,'effective_status':effective,'flags':flags,
            'claim_sha256':fingerprint(a),'target_fragment_sha256':fingerprint(fragment),'evidence_ids':sorted(refs),'counter_evidence_ids':sorted(counter)})
        covered.add(path)
    section_review={s:{'classified_targets':sum(t['section']==s and t['path'] in covered for t in tm.values()),'target_count':sum(t['section']==s for t in tm.values()),'semantic_precision':None,'semantic_recall':None} for s in SECTIONS}
    return {'schema_version':VERSION,'rubric_id':RUBRIC,'report_sha256':receipt['report_sha256'],'evidence_sha256':receipt['evidence_sha256'],
        'reviewer':review['reviewer'],'role':review['role'],'method':review['method'],'model_version':review['model_version'],
        'status':'blocked' if receipt['status']=='blocked' or any(x['effective_status']=='blocked' for x in results) else 'review_required',
        'covered_target_count':len(covered),'target_count':len(tm),'uncovered_paths':sorted(tm.keys()-covered),
        'claims':results,'sections':section_review,'counts':dict(Counter(x['effective_status'] for x in results)),
        'semantic_precision':None,'semantic_recall':None,'independence':'not_authenticated','human_gold':False,'implementation_authorized':False}
