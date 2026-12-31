"""Versioned decision dossier, immutable input/section bindings and safe renderers.
Semantic judgments remain host attestations; never grant implementation authority.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from html import escape
import csv
import io
import json
import math
from .models import fingerprint
from .analysis import unique_rows
from .credibility import identity_audit, public_url
from .report_quality import report_hash, review_report
from .adaptive import require, string, integer, verify as verify_state

SCHEMA = 'decision-dossier-1.6-v1'
PHASES = ('prototype','pilot_mvp','beta','later','non_goal')
PHASE_MAP = {'validate':'prototype','mvp':'pilot_mvp','later':'later','exclude':'non_goal'}
CELL_STATES = {'advertised','user_reported','observed_tested','counterevidence','not_found','unknown'}
# Explicit dependencies; topological order. Source nodes must not depend on descendants.
GRAPH = {
    'scope': (), 'evidence': (), 'research': ('scope','evidence'),
    'competition': ('research','evidence'), 'opportunity': ('research','competition','evidence'),
    'features': ('opportunity','competition','evidence'), 'ux': ('features',),
    'engineering': ('features','ux'), 'economics': ('opportunity','features','engineering'),
    'acceptance': ('features','ux','engineering','economics'),
    'roadmap': ('features','acceptance','engineering','economics'),
    'review': ('research','competition','opportunity','features','ux','engineering','economics','acceptance','roadmap'),
    'prd': ('scope','research','competition','opportunity','features','ux','engineering','economics','acceptance','roadmap','review'),
    'rendered': ('prd',),
}


def _text_or_unknown(value):
    return value if string(value) else None


def _ids(values, valid, label):
    require(isinstance(values,list) and all(string(x) and x in valid for x in values) and len(set(values))==len(values), f'invalid {label} references')
    return values


def _actions(queue, code, path, severity='repairable', owner='Product/QA', evidence_ids=(), detail=None):
    queue.append({'id': fingerprint([code,path])[:20], 'code':code,'path':path,'severity':severity,'owner':owner,
                  'evidence_ids':list(evidence_ids),'deadline':None,'budget':'within next explicitly authorized review round',
                  'detail':detail or code,'status':'pending'})


def competition_matrix(rows, identities, spec, queue, market):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(rows)
    require(not any(c.get('evidence_ids') or c.get('counter_evidence_ids') or
                    c.get('status') not in ('unknown','not_found') for c in spec.get('cells',[])),
            'attributed cells require decision.build and a typed receipt')
    return _competition_matrix(rows,identities,spec,queue,market)


def feature_plan(report,spec,index,queue):
    from .evidence_authority import require_bound_inputs
    require_bound_inputs(index.values())
    return _feature_plan(report,spec,index,queue)


def _competition_matrix(rows, identities, spec, queue, market, *, contexts=None):
    """Record-level matrix, candidate role explicit, no absence or uniqueness inference."""
    index={r['evidence_id']:r for r in rows}; idmap=identities['records'];
    targets=spec.get('jobs',[]); competitors=spec.get('competitors',[]); cells=spec.get('cells',[])
    require(all(isinstance(x,list) for x in (targets,competitors,cells)), 'invalid job matrix collections')
    js={}; cs={}; seen=set(); matrix=[]
    for j in targets:
        require(string(j.get('id')) and j['id'] not in js and string(j.get('job')) and string(j.get('capability')), 'invalid job target')
        js[j['id']]=deepcopy(j)
        if not j.get('queries') or not all(string(q) for q in j.get('queries',[])):
            _actions(queue,'job_level_queries_missing',f'/competition/jobs/{j["id"]}',owner='Research')
    for c in competitors:
        cid=c.get('id');require(string(cid) and cid not in cs and string(c.get('name')) and c.get('role') in ('direct','adjacent','substitute','unrelated','unknown'),'invalid competitor')
        refs=_ids(c.get('evidence_ids',[]),index,'competitor')
        context=(contexts or {}).get(cid)
        require(refs or (context and c['role'] in ('adjacent','substitute')),'competitor needs observation')
        if not refs:
            require(all(x.get('status')=='unknown' for x in cells if x.get('competitor_id')==cid),
                    'context has no capability authority')
            c=dict(c,profile_context_sha256=context,context_only=True)
        canon={idmap[e]['canonical_id'] for e in refs if idmap[e]['eligible'] and idmap[e]['canonical_id']}
        canonical=next(iter(canon)) if len(canon)==1 and all(idmap[e]['canonical_id'] in canon and idmap[e]['eligible'] for e in refs) else None
        if c.get('canonical_id') not in (None,canonical):raise ValueError('competitor canonical identity mismatch')
        cs[cid]={**c,'canonical_id':canonical,'identity_status':'review_attested' if canonical else 'unknown',
                 'sources':[{'evidence_id':e,'url':index[e]['url'],'source':index[e]['source'],'scope':index[e]['scope'],
                             'version':index[e].get('version'),'observed_at':index[e]['observed_at']} for e in refs]}
    for c in cells:
        cid,jid=c.get('competitor_id'),c.get('job_id'); require(cid in cs and jid in js and (cid,jid) not in seen,'invalid/duplicate job cell')
        seen.add((cid,jid));require(c.get('status') in CELL_STATES,'invalid cell status (absence not supported)')
        refs=_ids(c.get('evidence_ids',[]),index,'cell');counter=_ids(c.get('counter_evidence_ids',[]),index,'cell counter')
        require(not set(refs)&set(counter),'overlapping support/counter')
        require(set(refs+counter)<=set(cs[cid]['evidence_ids']),'cell evidence not bound to competitor')
        require(all(index[e]['market']==market for e in refs+counter),'cell market mismatch')
        status=c['status']; path=f'/competition/cells/{cid}/{jid}'
        if status in ('advertised','user_reported','observed_tested','counterevidence'):require(refs,'observed cell requires evidence')
        if status=='advertised':require(all(index[e]['kind']=='feature' for e in refs),'advertised needs feature declaration')
        if status=='user_reported':require(all(index[e]['kind']=='review' for e in refs),'user_reported needs review evidence')
        if status=='observed_tested':require(all(index[e].get('verification')=='direct_test' and idmap[e]['eligible'] for e in refs),'tested requires qualified direct test')
        if status=='not_found':require(string(c.get('search_scope')),'not_found needs bounded search scope')
        if status in ('not_found','unknown'):_actions(queue,'absence_not_established',path,'unknown','Research',refs+counter)
        if not string(c.get('adjudication')):_actions(queue,'semantic_cell_review_missing',path,'unknown','Reviewer',refs+counter)
        # Any reported negative or overlap is bounded to this exact job, not market uniqueness.
        matrix.append({**c,'evidence_ids':refs,'counter_evidence_ids':counter,'canonical_id':cs[cid]['canonical_id'],'market':market,'independent_verified':bool(cs[cid]['canonical_id']),
                       'absence_established':False,'semantic_verified':False,'effective_confidence':'unknown','comparison_scope':js[jid]['job'],
                       'observations':[{'evidence_id':e,'url':index[e]['url'],'observed_at':index[e]['observed_at'],'version':index[e].get('version'),'record_sha256':fingerprint(index[e])} for e in refs+counter]})
    for cid in cs:
        if cs[cid]['role']=='unrelated':continue
        for jid in js:
            if (cid,jid) not in seen:
                matrix.append({'competitor_id':cid,'job_id':jid,'status':'unknown','canonical_id':cs[cid]['canonical_id'],'market':market,'evidence_ids':[],'counter_evidence_ids':[], 'absence_established':False,'semantic_verified':False,'effective_confidence':'unknown'})
                _actions(queue,'matrix_cell_missing',f'/competition/cells/{cid}/{jid}','unknown','Research')
    overlaps={j:[c['competitor_id'] for c in matrix if c['job_id']==j and c['status'] in ('advertised','observed_tested') and cs[c['competitor_id']]['role']!='unrelated'] for j in js}
    return {'jobs':list(js.values()),'competitors':list(cs.values()),'cells':matrix,'overlap_candidates':overlaps,
            'verified_product_count':len({c['canonical_id'] for c in cs.values() if c['canonical_id'] and c['role']!='unrelated'}),
            'listing_or_candidate_count':len(cs),'uniqueness_established':False,'confidence':'review_required'}


def _feature_plan(report, spec, index, queue):
    overrides=spec.get('features',[]); require(isinstance(overrides,list),'features must be list')
    fm={f['id']:f for f in report['features']}; ext={}
    for f in overrides:
        require(f.get('id') in fm and f['id'] not in ext,'invalid/duplicate feature extension'); ext[f['id']]=f
    result=[]; ux=report['ux_flows']; eng=report['engineering']['architecture']; vals=report['validation_plan']; ms=report['delivery_plan']
    measurements=(report.get('quality_plan') or {}).get('measurements',[])
    for f in report['features']:
        fid=f['id']; p=ext.get(fid,{}); path=f'/features/{fid}'; phase=p.get('phase',PHASE_MAP[f['phase']]); require(phase in PHASES,'invalid phase')
        # Extensions may refine later -> beta, never promote a credibility-demoted feature.
        require(phase==PHASE_MAP[f['phase']] or f['phase']=='later' and phase=='beta','phase contradicts gated feature')
        classification=p.get('classification') or ('exclude' if phase=='non_goal' else 'experiment' if f['basis']=='hypothesis' else 'table_stakes' if f['intent']=='table_stakes' else 'unknown')
        require(classification in ('table_stakes','differentiator','experiment','exclude','unknown'),'invalid feature classification')
        require((phase=='non_goal')==(classification=='exclude'),'excluded feature classification mismatch')
        if f['basis']=='hypothesis' and phase!='non_goal':require(classification=='experiment','hypothesis cannot be asserted differentiator')
        counters=_ids(p.get('counter_evidence_ids',[]),index,'feature counter')
        require(not set(counters)&set(f['evidence_ids']),'feature support/counter overlap')
        trace={ 'ux':[x['id'] for x in ux if fid in x['feature_ids']], 'engineering':[x['id'] for x in eng if fid in x['feature_ids']],
                'validation':[x['id'] for x in vals if fid in x['feature_ids']], 'milestones':[x['id'] for x in ms if fid in x['feature_ids']]}
        actor=p.get('actor');job=p.get('job'); value=p.get('value_impact');risk=p.get('risk');priority=p.get('priority','unknown')
        require(priority in ('P0','P1','P2','P3','unknown'),'invalid priority')
        effort=p.get('effort',f['effort']);require(effort in ('small','medium','large','unknown'),'invalid effort')
        if effort!='unknown' and not string(p.get('effort_basis')):
            # Existing qualitative effort is preserved as reported, not calibrated to a team.
            _actions(queue,'effort_basis_unknown',path,'unknown','Engineering')
        deps=p.get('dependencies',f['dependencies']);_ids(deps,fm,'dependency')
        acceptance=[]; criteria=p.get('acceptance',[]);require(isinstance(criteria,list),'invalid acceptance extensions')
        ca={}
        for a in criteria:
            i=a.get('index');require(integer(i,0,len(f['acceptance'])-1) and i not in ca,'invalid acceptance index')
            require(a.get('kind') in ('observable','numeric') and string(a.get('method')) and string(a.get('expected')),'invalid typed acceptance')
            if a['kind']=='numeric':
                require(string(a.get('measure')) and string(a.get('unit')) and a.get('operator') in ('eq','gte','lte','gt','lt') and type(a.get('threshold')) in (int,float) and math.isfinite(a['threshold']) and integer(a.get('sample_size'),1),'invalid numeric acceptance')
                typed=next((m for m in measurements if m.get('target')=='feature_acceptance' and m.get('target_id')==fid and m.get('index')==i),None)
                if typed:require(all(a.get(k)==typed.get(k) for k in ('measure','unit','operator','threshold','sample_size')),'typed acceptance contradicts prior')
            ca[i]=a
        for i,a in enumerate(f['acceptance']):
            typed=ca.get(i) or next((m for m in measurements if m.get('target')=='feature_acceptance' and m.get('target_id')==fid and m.get('index')==i),None)
            acceptance.append({'id':f'{fid}:A{i+1}',**a,'measurement':typed,'semantic_binding':'review_required'})
            if not typed and phase!='non_goal':_actions(queue,'acceptance_measurement_missing',f'{path}/acceptance/{i}','repairable','QA',f['evidence_ids'])
        if phase!='non_goal':
            for k,v in [('actor',actor),('job',job),('value_impact',value),('risk',risk),('priority_rationale',p.get('priority_rationale')),('failure_states',p.get('failure_states')),('dependency_basis',p.get('dependency_basis'))]:
                if not v or v=='unknown':_actions(queue,k+'_unknown',path,'unknown','Product/Engineering',f['evidence_ids'])
            for k,v in trace.items():
                if not v:_actions(queue,'missing_'+k+'_trace',path,'repairable','Product/QA')
            if priority=='unknown':_actions(queue,'priority_unknown',path,'unknown','Product')
            if effort=='unknown':_actions(queue,'effort_unknown',path,'unknown','Engineering')
        result.append({**deepcopy(f),'reported_phase':f.get('reported_phase',f['phase']),'phase':phase,'classification':classification,
            'actor':actor,'job':job,'value_impact':value,'risk':risk,'priority':priority,'priority_rationale':p.get('priority_rationale'),
            'reported_effort':effort,'effort':effort if string(p.get('effort_basis')) else 'unknown','effort_basis':p.get('effort_basis'),
            'dependencies':deps,'dependency_basis':p.get('dependency_basis'),'failure_states':p.get('failure_states'), 'counter_evidence_ids':counters,
            'origin':{'basis':f['basis'],'reported_basis':f.get('reported_basis',f['basis']),'hypothesis':f['basis']=='hypothesis','inspiration':f.get('inspiration')},
            'acceptance':acceptance,'trace':trace})
    nodes={f['id']:f for f in result};done=set();visiting=set();order=[];depth={}
    def visit(fid):
        require(fid not in visiting,'feature dependency cycle')
        if fid in done:return
        visiting.add(fid); f=nodes[fid]
        for dep in f['dependencies']:
            require(PHASES.index(nodes[dep]['phase'])<=PHASES.index(f['phase']) and (nodes[dep]['phase']!='non_goal' or f['phase']=='non_goal'),'later/excluded dependency')
            visit(dep)
        depth[fid]=1+max((depth[d] for d in f['dependencies']),default=0)
        visiting.remove(fid);done.add(fid);order.append(fid)
    for fid in nodes:visit(fid)
    for f in result:
        if f['phase']!='non_goal' and not f['classification'] in ('table_stakes','experiment','differentiator'):_actions(queue,'feature_classification_unknown','/features/'+f['id'],'unknown','Product')
    capacity=spec.get('capacity_points'); require(capacity is None or integer(capacity,1),'invalid capacity')
    pilot=[f for f in result if f['phase']=='pilot_mvp']; p0=[f for f in pilot if f['priority']=='P0']
    points={'small':1,'medium':2,'large':3};cost=sum(points.get(f['effort'],0) for f in pilot);unknown=sum(f['effort']=='unknown' for f in pilot)
    if pilot and (capacity is None or unknown):_actions(queue,'pilot_capacity_unknown','/features','unknown','Product/Engineering')
    if capacity is not None and cost>capacity:_actions(queue,'pilot_capacity_exceeded','/features','repairable','Product/Engineering',detail='Defer lower-priority features or obtain authorized capacity; do not silently expand MVP.')
    if p0 and (unknown or capacity is None):_actions(queue,'p0_tradeoff_unresolved','/features','unknown','Product')
    return {'items':result,'phases':dict(Counter(f['phase'] for f in result)), 'topological_order':order,
            'dependency_depth':depth,'duration_critical_path':None,'capacity_points':capacity,'known_pilot_effort_points':cost,
            'unknown_pilot_effort_count':unknown,'pilot_p0_count':len(p0),'capacity_basis':'relative points only, not dates or person-days'}


def timeline_fixture(doc):
    """Check a document's hypothetical event-order arithmetic, not a financial product engine.
    Input is synthetic, immutable; only designated event timing may change.
    """
    require(doc.get('basis')=='synthetic' and string(doc.get('id')) and string(doc.get('feature_id')) and string(doc.get('acceptance_id')), 'scenario must be linked synthetic fixture')
    require(type(doc.get('opening')) is int and string(doc.get('unit')),'invalid fixture opening/unit')
    events=doc.get('events',[]);require(isinstance(events,list) and bool(events),'fixture events required')
    ids=set();order=set()
    for e in events:
        require(string(e.get('id')) and e['id'] not in ids and integer(e.get('day'),1,10000) and integer(e.get('order'),0,1000) and type(e.get('delta')) is int,'invalid event')
        require((e['day'],e['order']) not in order,'ambiguous event order');ids.add(e['id']);order.add((e['day'],e['order']))
    move=doc.get('move_event');require(move in ids,'unknown changed event'); require(integer(doc.get('new_day'),1,10000) and integer(doc.get('new_order'),0,1000),'invalid moved event')
    def compute(seq):
        require(len({(e['day'],e['order']) for e in seq})==len(seq),'ambiguous event order')
        balance=doc['opening'];first=None;trace=[]
        for e in sorted(seq,key=lambda e:(e['day'],e['order'])):
            balance+=e['delta'];trace.append({**e,'balance':balance})
            if first is None and balance<0:first={'day':e['day'],'event_id':e['id'],'amount':-balance}
        return {'ending_balance':balance,'first_shortfall':first,'trace':trace}
    original_hash=fingerprint(events); moved=deepcopy(events)
    for e in moved:
        if e['id']==move:e['day']=doc['new_day'];e['order']=doc['new_order']
    before=compute(events);after=compute(moved);expect=doc.get('expected',{})
    require(all(expect.get(k)=={x:v[x] for x in ('ending_balance','first_shortfall')} for k,v in [('original',before),('alternative',after)]),'fixture expected result contradicts arithmetic')
    require(fingerprint(events)==original_hash,'fixture mutated')
    return {**deepcopy(doc),'original':before,'alternative':after,'input_events_sha256':original_hash,'ledger_mutated':False,'status':'arithmetic_checked_not_product_test'}


def section_hashes(nodes):
    out={}
    for node,deps in GRAPH.items():
        content_sha=fingerprint(nodes[node]); inputs={d:out[d]['sha256'] for d in deps}
        out[node]={'content_sha256':content_sha,'dependencies':inputs,'sha256':fingerprint([content_sha,inputs])}
    return out


def freshness(previous,current):
    """Compare dependency-bound nodes; unchanged text with changed upstream is stale."""
    require(previous.get('schema_version')==SCHEMA and current.get('schema_version')==SCHEMA,'decision schema mismatch')
    for d in (previous,current):
        require(d.get('receipt_sha256')==fingerprint({k:v for k,v in d.items() if k!='receipt_sha256'}),'decision receipt mismatch')
        require(d.get('bindings')==section_hashes(d['sections']),'decision node binding mismatch')
    changed=[]
    for k in GRAPH:
        old=previous['bindings'][k];new=current['bindings'][k]
        if old['sha256']!=new['sha256']:
            changed.append({'section':k,'status':'stale','content_changed':old['content_sha256']!=new['content_sha256'],
                            'changed_dependencies':[d for d in GRAPH[k] if old['dependencies'][d]!=new['dependencies'][d]],'action':'recompute_or_review_exact_inputs'})
    return {'status':'review_required' if changed else 'unchanged','stale_sections':changed,'previous_receipt':previous['receipt_sha256'],'current_receipt':current['receipt_sha256']}


def build(report, rows, spec=None, adaptive=None, previous=None):
    """Compile a companion canonical model; legacy dossier retained verbatim for rollback."""
    spec=deepcopy(spec or {'schema_version':1});require(spec.get('schema_version')==1,'decision extension schema 1 required')
    require(report.get('report_quality',{}).get('report_sha256')==report_hash(report),'report quality receipt stale or missing')
    rows=unique_rows(rows);index={r['evidence_id']:r for r in rows};require(len(index)==len(rows),'duplicate evidence IDs')
    require(report.get('input_fingerprints',{}).get('evidence')==fingerprint(rows),'dossier evidence binding mismatch')
    require(all(r['market']==report['market'] and r['dataset']==report['dataset'] for r in rows),'market mismatch')
    private_inputs=deepcopy(dict(report=report,rows=rows,spec=spec,adaptive=adaptive,previous=previous))
    require('market_analysis' not in spec or 'market_receipt' in spec,'analysis requires original receipt')
    queue=[]
    binding={'report_sha256':report_hash(report),'evidence_sha256':fingerprint(rows),'adaptive_state_sha256':adaptive.get('state_sha256') if adaptive else None}
    if 'input_binding' in spec:require(spec['input_binding']==binding,'decision plan input binding mismatch')
    else:_actions(queue,'decision_plan_binding_missing','/prd','unknown','Product/QA')
    identity=report['credibility']['identity'];require(set(identity['records'])==set(index),'identity binding mismatch')
    require(all(identity['records'][e]['record_sha256']==fingerprint(r) for e,r in index.items()),'identity record drift')
    if adaptive is not None:
        verify_state(adaptive);require(fingerprint(unique_rows(adaptive['rows']))==fingerprint(rows),'adaptive evidence drift')
        require(adaptive['config']['market']==report['market'] and adaptive['config']['dataset']==report['dataset'],'adaptive market mismatch')
        require(adaptive['config']['mode']=={'open':'discovery','feasibility':'feasibility'}.get(report['gate']['mode']),'adaptive mode mismatch')
        audience=report['research_context'].get('audience') or (report['research_context'].get('opportunity') or {}).get('audience')
        require(not audience or audience==adaptive['config']['audience'],'adaptive audience mismatch')
        require(adaptive['plan']['status']=='stopped','adaptive research not finished')
        for g in adaptive['plan']['coverage']['gaps']:
            if g['missing']:_actions(queue,'research_gap','/research/'+g['target_id'],'unknown','Research',detail=', '.join(g['missing']))
    elif 'market_receipt' not in spec and 'comprehensive_receipt' not in spec:_actions(queue,'adaptive_receipt_missing','/research','unknown','Research')
    direct_receipt=None
    if 'comprehensive_receipt' in spec:
        from .comprehensive import SCHEMA as ROUTE_SCHEMA
        route=spec['comprehensive_receipt']
        require(route.get('schema_version')==ROUTE_SCHEMA and route.get('receipt_sha256')==fingerprint({k:v for k,v in route.items() if k!='receipt_sha256'}),'direct route receipt mismatch')
        answers=route['plan']['route']['answers']
        require(answers.get('market')==report['market'] and answers.get('mode')=={'open':'discovery','feasibility':'feasibility'}.get(report['gate']['mode']),'direct route scope mismatch')
        direct_rows=route['coverage']['rows'];require(route['evidence_sha256']==fingerprint(direct_rows),'direct route evidence digest mismatch')
        require(all(r['evidence_id'] in index and fingerprint(index[r['evidence_id']])==fingerprint(r) for r in direct_rows),'direct route evidence not retained unchanged in dossier')
        require(route.get('implementation_authorized') is False and route.get('scheduler_authorized') is False,'direct route authority mismatch')
        direct_receipt={k:route[k] for k in ('receipt_sha256','status','execution_kind','actual_attempts','remaining_gaps','stop_reason','evidence_sha256')}
        if 'critical_research' in route:
            direct_receipt['critical_research']={**deepcopy(route['critical_research']),'jobs':deepcopy(route['plan'].get('critical_jobs',[])),'blocked_providers':deepcopy(route.get('blocked_providers',[]))}
        for gap in route['remaining_gaps']:_actions(queue,'direct_research_gap','/research/direct/'+gap,'unknown','Research',detail=gap)
    elif report['market']=='IR' and 'market_receipt' not in spec:
        _actions(queue,'direct_route_receipt_missing','/research/direct','unknown','Research',detail='For comprehensive IR Android/mixed scope use the direct route or record a real access/tool limitation; legacy dossiers remain drafts.')
    market_admission=None
    if 'market_receipt' in spec:
        from .market_research import admission
        market_admission=admission(spec['market_receipt'],rows,report['market'],report['dataset'],{'open':'discovery','feasibility':'feasibility'}.get(report['gate']['mode']))
        if spec['market_receipt'].get('schema_version') in ('market-research-1.8-v1','market-research-1.9-v1','market-research-1.10-v1'):market_admission['policy_version']='1.10' if spec['market_receipt'].get('schema_version')=='market-research-1.10-v1' else '1.9' if spec['market_receipt'].get('schema_version')=='market-research-1.9-v1' else '1.8'
        expected_audience=market_admission['scope'].get('audience');report_audience=report['research_context'].get('audience') or (report['research_context'].get('opportunity') or {}).get('audience')
        require(not expected_audience or expected_audience==report_audience,'market audience binding mismatch')
        if spec['market_receipt'].get('schema_version')=='market-research-1.10-v1':
            from .claims import validate_report
            validate_report(report, market_admission['scope'], index)
        require(market_admission['analysis_admission']=='draft_only','research not released to analysis; user choice or host work pending')
        if 'market_analysis' in spec:
            analysis=spec['market_analysis'];require(analysis.get('analysis_sha256')==fingerprint({k:v for k,v in analysis.items() if k!='analysis_sha256'}) and analysis.get('research_receipt_sha256')==market_admission['receipt_sha256'] and analysis.get('evidence_sha256')==spec['market_receipt']['coverage']['evidence_sha256'] and analysis.get('implementation_authorized') is False,'market analysis binding mismatch')
            from .claims import validate_analysis
            validate_analysis(spec['market_receipt'],rows,analysis)
            market_admission['topic_analysis']=deepcopy(analysis)
        else:_actions(queue,'market_topic_analysis_missing','/research/market/topics','unknown','Research',detail='Host topic audit missing; do not present as final market finding.')
        for g in market_admission['gaps']:_actions(queue,'market_coverage_gap','/research/market/'+g['code'],'unknown','Research',detail=str(g))
        if market_admission['gate_status']!='PASS':_actions(queue,'market_draft_only','/gate','repairable','Research',detail='Coverage/semantic admission incomplete; conditional draft only.')
    matrix_spec=spec.get('competition',{})
    market_landscape=None
    scoped_matrix=None; full_audit=None
    if market_admission and spec['market_receipt'].get('schema_version') in ('market-research-1.8-v1','market-research-1.9-v1','market-research-1.10-v1'):
        from .research_intelligence import canonical_projection
        from .decision_scope import _split as split, specification
        raw_receipt=spec['market_receipt']
        raw_matrix=raw_receipt['competition_landscape']
        if raw_receipt.get('schema_version')=='market-research-1.10-v1':
            from .evidence_authority import validate_receipt
            raw_matrix=validate_receipt(raw_receipt,raw_receipt['coverage']['rows'])
        _,market_landscape=canonical_projection(raw_matrix,raw_receipt['coverage']['rows'],spec.get('market_adjudications'),receipt=raw_receipt)
        scoped_matrix,full_audit=split(raw_receipt,market_landscape)
        matrix_spec=specification(scoped_matrix)
        for cid in market_landscape['unbound_candidate_ids']:_actions(queue,'profile_without_retained_evidence','/competition/'+cid,'repairable','Research')
        if full_audit['review_queue'] or full_audit['uncertain_groups']:
            _actions(queue,'market_relevance_queue_pending','/competition/research_audit','unknown','Research',detail='Uncertain or pending listings remain in audit; not counted as decision competitors. Reconcile under explicit approval.')
    contexts={x['group_id']:x['context_receipt_sha256'] for x in (full_audit or {}).get('listings',[])
              if x.get('context_receipt_sha256') and x.get('decision_disposition')=='decision_candidate'}
    competition=_competition_matrix(rows,identity,matrix_spec,queue,report['market'],contexts=contexts)
    if not market_admission or spec['market_receipt'].get('schema_version')!='market-research-1.10-v1':
        require(not any(c.get('status') not in ('unknown','not_found') or c.get('evidence_ids') or c.get('counter_evidence_ids') for c in matrix_spec.get('cells',[])), 'attributed cells require current typed market receipt')
        require(not spec.get('market_adjudications'),'adjudication requires typed market receipt')
        from .evidence_authority import require_bound_inputs
        require_bound_inputs(rows)
    if market_landscape is not None:competition['research_landscape']=market_landscape
    if not competition['jobs']:_actions(queue,'job_matrix_missing','/competition','repairable','Research/Product')
    if adaptive:
        represented={e for c in competition['competitors'] for e in c['evidence_ids']}
        omitted=[e for e,role in adaptive['roles'].items() if role in ('direct','adjacent','substitute') and e in index and index[e]['kind']=='feature' and e not in represented]
        if omitted:_actions(queue,'candidate_not_in_matrix','/competition','repairable','Research',omitted)
    from . import stabilization as st
    st.inspect_matrix(competition,queue,_actions,previous,direct_receipt,adaptive)
    features=_feature_plan(report,spec,index,queue)
    st.stabilize_features(features,spec,report,queue,_actions)
    features_by_id={f['id']:f for f in features['items']}
    scenarios=[]; fixture_ids=set();feature_extensions={f['id']:f for f in spec.get('features',[])}
    for sc in spec.get('scenario_fixtures',[]):
        fid=sc.get('feature_id');require(fid in features_by_id,'scenario feature missing')
        require(sc.get('acceptance_id') in {a['id'] for a in features_by_id[fid]['acceptance']},'scenario acceptance missing')
        require(sc.get('id') not in fixture_ids,'duplicate scenario fixture ID');fixture_ids.add(sc.get('id'))
        contract=feature_extensions.get(fid,{}).get('scenario_contract')
        require(isinstance(contract,dict) and contract.get('variable_event_id')==sc.get('move_event') and set(contract.get('fixed_event_ids',[]))=={e['id'] for e in sc['events'] if e['id']!=sc['move_event']},'scenario changes wrong event or fixed events unspecified')
        require(contract.get('acceptance_id')==sc.get('acceptance_id'),'scenario acceptance binding mismatch')
        result=timeline_fixture(sc);scenarios.append(result)
        for a in features_by_id[fid]['acceptance']:
            if a['id']==sc['acceptance_id']:a.setdefault('scenario_ids',[]).append(sc['id'])
    delivery=st.delivery_binding(features,spec,report)
    for a in report['report_quality'].get('actions',[]):
        path=a.get('path') or '/';code=a.get('code') or 'legacy_quality_review'
        _actions(queue,code,path,'blocking' if a.get('severity') in ('hard_fail','blocking') else 'repairable',a.get('owner') or 'Reviewer',detail=str(a.get('action') or a.get('message') or code))
    # Consume an actual v1.5 review document when supplied; never trust a self-declared summary receipt.
    semantic_receipt=None
    if 'legacy_review' in spec:
        semantic_receipt=review_report(report,rows,spec['legacy_review'])
        for atom in semantic_receipt['claims']:
            if atom['effective_status']=='blocked':_actions(queue,'semantic_contradiction',atom['path'],'blocking','Reviewer',atom['evidence_ids']+atom['counter_evidence_ids'])
    # Prioritize exact targets from v1.5; a queue does not imply actual review.
    target_rows=report['report_quality'].get('review_targets',[])
    def risk(t):
        path=t.get('path',''); return 0 if any(x in path for x in ('gate','price','econom','assumption','competitive','acceptance','validation','architecture')) else 1
    covered={a['path'] for a in semantic_receipt['claims']} if semantic_receipt else set()
    ordered=sorted((t for t in target_rows if t['path'] not in covered),key=lambda t:(risk(t),t.get('path','')))
    review_budget=spec.get('review_budget',20);require(integer(review_budget,1,1000),'invalid review budget')
    if report['gate']['status']=='blocked' or report['report_quality']['status']=='blocked':_actions(queue,'prior_gate_blocked','/gate','blocking','QA')
    scope={'title':report['title'],'market':report['market'],'dataset':report['dataset'],'profile':report['profile'],'mode':report['gate']['mode'],
           'audience':report['research_context'].get('audience') or (report['research_context'].get('opportunity') or {}).get('audience'),
           'objective':report['research_context'].get('objective'),'adaptive_scope':adaptive['config'] if adaptive else None}
    evidence={'rows':[{'id':e,'url':r['url'],'scope':r['scope'],'source':r['source'],'observed_at':r['observed_at'],'version':r.get('version'),'representation':r.get('representation','unspecified'),'sha256':fingerprint(r),'identity_status':identity['records'][e]['identity_status']} for e,r in index.items()],
              'sha256':fingerprint(rows),'verified_products':identity['verified_product_count']}
    nodes={'scope':scope,'evidence':evidence,'research':{'context':report['research_context'],'adaptive_receipt':adaptive['state_sha256'] if adaptive else None,
            'coverage':adaptive['plan']['coverage'] if adaptive else None,'stop_reason':adaptive['plan']['reason'] if adaptive else None,'direct_route_receipt':direct_receipt},
           'competition':{'job_matrix':competition,'legacy_actions':report['competitive_actions'],'legacy_action_status':'proposal_only_independent_review_required'},'opportunity':{'decision':report['decision_brief'],'innovation':report['innovation_portfolio'],'gate':report['gate']},
           'features':features,'ux':report['ux_flows'],'engineering':{'architecture':report['engineering'],'risks':report['risks'],'profile':report['profile_details']},
           'economics':{'assumptions':report['business_assumptions'],'commercial':report['commercial_plan'],'scenarios':report['research_context'].get('business_scenarios'),'document_fixtures':scenarios},
           'acceptance':{'validation':report['validation_plan'],'quality_plan':report.get('quality_plan'),'fixture_refs':[{'id':s['id'],'feature_id':s['feature_id'],'acceptance_id':s['acceptance_id'],'fixture_sha256':fingerprint(s),'variable_event_id':s['move_event'],'expected':s['expected'],'ledger_mutated':False} for s in scenarios]},
           'roadmap':report['delivery_plan'],'review':{'actions':list({a['id']:a for a in queue}.values()),'targets_total':len(target_rows),'covered_targets_host_attested':len(covered),'next_targets':ordered[:review_budget],
            'review_budget':review_budget,'semantic_status':'BLOCKED_NO_INDEPENDENT_REVIEW','independence':'not_authenticated','legacy_review_receipt':semantic_receipt,'review_receipt_sha256':fingerprint(semantic_receipt) if semantic_receipt else None},
           'prd':{'locale':spec.get('locale','fa'),'input_binding':binding,'generator':'canonical-1.6-v1','source':'same section model','delivery_binding':delivery,'legacy_report_sha256':report_hash(report)},
           'rendered':{'formats':['md','html','csv','json'],'generator':'canonical-1.6-v1'}}
    if market_admission is not None:
        nodes['research']['market_admission']=market_admission
        nodes['research']['stop_reason']=market_admission['research_projection']['stop_reason']
        nodes['research']['receipt_presence']={'market':'validated','legacy_adaptive':'provided_separately' if adaptive else 'not_applicable_to_market_route'}
    elif direct_receipt is not None:
        nodes['research']['stop_reason']=direct_receipt['stop_reason']
        nodes['research']['receipt_presence']={'comprehensive':'validated','legacy_adaptive':'provided_separately' if adaptive else 'not_applicable_to_direct_route'}
    if full_audit is not None:
        nodes['competition']['research_audit']=full_audit
        nodes['competition']['decision_scope']=scoped_matrix
    require(nodes['prd']['locale'] in ('fa','en'),'locale must be fa or en')
    receipt={'schema_version':SCHEMA,'status':'blocked' if any(a['severity']=='blocking' for a in queue) else 'review_required',
             'implementation_authorized':False,'decision_proposed':report['gate']['decision_proposed'], 'sections':nodes,'bindings':section_hashes(nodes),
             'legacy_quality_sha256':fingerprint(report['report_quality']),'limitations':['No semantic or market acceptance is implied. Host attestations are not independent proof.','Legacy omissions remain pending rather than filled with fabricated values.']}
    if previous:
        # Compare with current sealed input; no prior prose is carried over as fresh.
        sealed={**receipt,'receipt_sha256':fingerprint(receipt)};diff=freshness(previous,sealed)
        receipt['invalidation']=diff
        if diff['stale_sections']:
            for item in diff['stale_sections']:_actions(nodes['review']['actions'],'stale_section','/'+item['section'],'repairable','Section owner')
            receipt['bindings']=section_hashes(nodes)
    receipt['stabilization']=st.lifecycle(previous,receipt,spec)
    receipt['private_inputs']=private_inputs
    return {**receipt,'receipt_sha256':fingerprint(receipt)}


def repair_decision(previous,current,attempt,max_attempts=3):
    """Bounded, stateless review handoff; host performs repair and recompiles.
    No same-hash repair loop. Always preserves blocked status.
    """
    require(integer(attempt,1,20) and integer(max_attempts,1,20),'invalid review budget')
    diff=freshness(previous,current)
    actions=current['sections']['review']['actions'];blocked=sum(a['severity']=='blocking' for a in actions)
    unchanged=not diff['stale_sections']
    reason='budget_exhausted' if attempt>=max_attempts else 'no_progress' if unchanged else 'semantic_review_pending' if not actions else 'repair_required'
    return {'status':'blocked' if blocked or current['status']=='blocked' else 'review_required','stop':reason in ('budget_exhausted','no_progress','semantic_review_pending'),
            'reason':reason,'attempt':attempt,'max_attempts':max_attempts,'remaining_actions':len(actions),'invalidation':diff,'pending_sections':current.get('stabilization',{}).get('pending_sections',[]),'steps':[{'section':k,'action':'recompute or review exact content and dependency binding','binding_sha256':current['bindings'][k]['sha256']} for k in current.get('stabilization',{}).get('pending_sections',[])],'final_ready':False,'implementation_authorized':False}


def _labels(locale):
    return dict(zip(('scope','evidence','research','competition','opportunity','features','ux','engineering','economics','acceptance','roadmap','review'),
                    ('دامنه و مخاطب','شواهد و منابع','پژوهش و پوشش','رقابت در سطح کار و قابلیت','تصمیم و فرصت','نقشه قابلیت‌ها و موارد نساختنی','تجربه کاربری و وضعیت‌ها','معماری، امنیت و ریسک','اقتصاد و سناریوهای فرضی','معیار پذیرش و اعتبارسنجی','نقشه تحویل','بازبینی و محدودیت‌ها') if locale=='fa' else
                    ('Scope and audience','Evidence and sources','Research and coverage','Job-level competition','Decision and opportunity','Features and non-goals','UX and states','Engineering and risks','Economics and hypotheses','Acceptance and validation','Delivery roadmap','Review and limitations')))


def presentation_blocks(d):
    """One structured presentation model for Markdown and HTML; never a separate PRD."""
    s=d['sections'];fa=s['prd']['locale']=='fa'; blocks=[]
    def tr(a,b):return a if fa else b
    def title(a,b):blocks.append(('heading',tr(a,b)))
    def para(*text):blocks.append(('paragraph',' | '.join(str(t) for t in text)))
    def val(x):
        if x is None:return tr('نامعلوم','unknown')
        if isinstance(x,(list,tuple)):return '؛ '.join(val(i) for i in x) or '—'
        if isinstance(x,dict):return '؛ '.join(str(k)+': '+val(v) for k,v in x.items()) or '—'
        return str(x)
    def table(headers,rows):blocks.append(('table',[val(x) for x in headers],[[val(x) for x in row] for row in rows]))
    scope=s['scope'];opp=s['opportunity'];brief=opp['decision'];research=s['research'];ctx=research['context'];features=s['features'];matrix=s['competition']['job_matrix'];ec=s['economics']
    title('خلاصه مدیریتی و حدود تصمیم','Executive decision and scope')
    para(brief['summary']);para(brief['why']);para(tr('تصمیم پژوهشی؛ مجوز ساخت نیست','Research decision; no implementation authority'),d['status'],d['decision_proposed'])
    table([tr('دامنه','Scope'),tr('مقدار','Value')],[(tr('ایده','Idea'),scope['title']),(tr('مخاطب فرضی','Audience hypothesis'),scope['audience']),(tr('بازار / نوع','Market / profile'),scope['market']+' / '+scope['profile']),(tr('هدف','Objective'),scope['objective']),(tr('شواهد','Evidence'),brief['evidence_ids']),(tr('شواهد مخالف','Counter evidence'),brief['counter_evidence_ids']),(tr('خارج دامنه','Non-goals'),brief['non_goals']),(tr('مجهولات','Unknowns'),brief['unknowns'])])
    title('پژوهش، پوشش و مسئله','Research coverage and problem')
    para(tr('تعداد نمونه به معنی تقاضا، فروش یا سهم بازار نیست.','Sample counts do not prove demand, sales or market share.'),tr('علت توقف','Stop reason'),val(research['stop_reason']))
    table([tr('منبع','Source'),tr('نوع','Kind'),tr('رکورد','Records')],[(g['source'],g['kind'],g['n']) for g in ctx['coverage']['groups']])
    if research.get('direct_route_receipt'):
        dr=research['direct_route_receipt'];para(tr('رسید مسیر مستقیم (پوشش ناقص مجاز)','Direct route receipt (partial coverage allowed)'),dr['receipt_sha256'],dr['stop_reason'],val(dr['actual_attempts']),val(dr['remaining_gaps']))
    if research.get('market_admission'):
        ma=research['market_admission'];para(tr('گیت پژوهش '+({'1.10':'۱٫۱۰','1.9':'۱٫۹','1.8':'۱٫۸'}.get(ma.get('policy_version'),'۱٫۷'))+'؛ پیش‌نویس مشروط','Research '+ma.get('policy_version','1.7')+' gate; conditional draft'),ma['gate_status'],ma['stop_reason'],ma['used_requests']);table([tr('شکاف','Gap'),tr('مشاهده','Actual'),tr('کف','Target')],[(g['code'],g['actual'],g['target']) for g in ma['gaps']])
        if ma.get('research_projection'):
            from .research_receipt import presentation_fields, verify_projection
            p=verify_projection(ma['research_projection'])
            title('رسید واحد پژوهش و حسابداری زمان','Unified research receipt and time accounting')
            para(tr('حد پایین مشاهده‌شده با شارژ حفاظتی یکی نیست. مدت نامعلوم صفر نیست.','Observed lower bound is not protective budget charge. Unknown duration is not zero.'))
            table([tr('فیلد رسید','Receipt field'),tr('مقدار','Value')],presentation_fields(p))
            para(tr('شمار پوشش و دلایل/تاریخچه','Coverage counts and reason trail'),val(p.get('coverage_counts')),val(p.get('source_status')),val(p.get('event_trail')),val(p.get('choices')))
        if ma.get('topic_analysis'):table([tr('موضوع','Topic'),tr('وضعیت','Status'),tr('شاهد / مخالف','Support / counter')],[(x['summary'],x['effective_status'],val(x['evidence_ids'])+' / '+val(x['counter_evidence_ids'])) for x in ma['topic_analysis']['topics']])
        if ma.get('topic_analysis'):
            para(tr('برچسب موضوع و جهت هر نقل‌قول به بازبینی انسانی نیاز دارد. متن تکراری و نبود شاهد، فراوانی بازار یا نبود قابلیت را اثبات نمی‌کنند.','Topic and polarity require independent review. Missing evidence cannot establish absence or prevalence.'))
            balance=ma['topic_analysis']['review_balance']
            para(tr('نظر خام، متن منتخب، اختلاف هویت و تعارض امتیاز','Raw reviews, selected texts, identity and rating conflicts'),
                 val([balance[k] for k in ('raw','selected','identity_conflicts','rating_conflicts')]))
            para(tr('تعداد کاربران مستقل نامعلوم است. جهت متن با قواعد زبانی بررسی می‌شود.','Independent user count unknown. Language cues require review.'))
            table([tr('امتیاز','Rating'),tr('تعداد متن','Texts'),tr('نشانه‌های متن','Text cues'),tr('شناسه‌ها','IDs')],
                  [(str(k),str(v['count']),val(v['text_cues']),val(v['evidence_ids'])) for k,v in balance['stars'].items()])
            for topic in ma['topic_analysis']['topics']:
                para(val(topic['summary']),tr('وضعیت جهت و شناسه‌های متعارض','Direction and disputed sources'),
                     val(topic['direction_status']),val(topic['direction_conflicts']))
                table([tr('شناسه','ID'),tr('نقش پیشنهادی','Proposed role'),tr('جهت و تعارض','Direction and conflict'),tr('نوع','Kind'),tr('ستاره','Stars'),tr('گزیدهٔ خصوصی','Private excerpt'),tr('منبع','Source')],
                      [(r['id'],r['role'],val([r['text_direction'],r['role_check'],r['star_text_tension']]),r['class'],val(r['stars']),r['excerpt'],r['url']) for r in topic['source_links']])
    if ctx.get('opportunity'):para(val(ctx['opportunity']))
    if research.get('coverage'):table([tr('کار','Job'),tr('رکورد / محصول احرازشده','Records / verified products'),tr('شکاف','Gap')],[(g['target_id'],str(g['linked_records'])+' / '+str(g['verified_products']),g['missing']) for g in research['coverage']['gaps']])
    title('رقبا، قابلیت‌های پایه و تمایز','Competition, baseline and differentiation')
    para(tr('اعلام ناشر آزمون عملکرد نیست؛ not_found نبود قابلیت را ثابت نمی‌کند.','Advertised is not tested; not_found does not establish absence.'))
    table([tr('رقیب','Competitor'),tr('نقش','Role'),tr('هویت','Identity'),tr('شواهد','Evidence')],[(c['name'],c['role'],c['identity_status'],c['evidence_ids']) for c in matrix['competitors']])
    table([tr('کار / قابلیت','Job / capability'),tr('کوئری','Queries')],[(j['id']+' — '+j['job']+' / '+j['capability'],j.get('queries')) for j in matrix['jobs']])
    if matrix.get('coverage_161'):
        mc=matrix['coverage_161'];para(tr('پوشش سلول‌های تصمیم‌ساز','Decision-critical cell coverage'),str(mc['critical_unresolved_count'])+' / '+str(mc['critical_denominator'])+' unresolved',tr('محصول احرازشده','Verified products'),mc['verified_product_count']);table([tr('رقیب','Competitor'),tr('کار','Job'),tr('وضعیت','Status'),tr('اثر و اقدام','Impact and next')],[(g['competitor_id'],g['job_id'],g['status'],val(g['why_impact'])+' / '+val(g['next'])) for g in mc['critical_gaps']]);para(val(mc['carry_forward_unresolved']))
    experience=(matrix.get('research_landscape') or {}).get('review_experience_matrix')
    if experience:
        para(tr('مشاهده‌های متن نظر در صفحهٔ محصول','Public review text on product pages'))
        para(tr('این متن‌ها سرنخ نیاز و تجربه‌اند. تعداد کاربران مستقل، وضعیت نسخهٔ جاری، رفع مشکل و روند نامعلوم است.',
                'These observations inform need hypotheses. Independent users, current behavior, resolution and trends remain unknown.'))
        table([tr('صفحه','Listing'),tr('ستاره و تعداد متن','Stars and text count'),tr('منشأ','Evidence')],
              [(x['listing_id'],str(x['ratings']),', '.join(x['evidence_ids'])) for x in experience])
    if s['competition'].get('research_audit'):
        audit=s['competition']['research_audit']; dm=s['competition']['decision_scope']
        para(tr('ماتریس تصمیم مستقل از دفتر تمام نامزدهاست. کاهش مخرج نشانه بهبود کیفیت نیست.','Decision matrix is separate from full candidate audit. A smaller denominator is not a quality improvement.'),
             tr('مخرج قبلی / فعلی','Prior full / decision denominator'),str(dm['prior_full_matrix_denominator'])+' / '+str(dm['cell_denominator']),
             tr('سلول دارای شاهد متصل (تأیید معنایی نیست)','Evidence-bound cells (not semantic verification)'),dm['evidence_bound_cell_count'],tr('نامعلوم','Unknown'),dm['unknown_count'])
        para(tr('حسابرسی همه Listingها','Full listing audit'),audit['listing_count'],val(audit['disposition_counts']),tr('هش حسابرسی','Audit SHA'),audit['audit_sha256'])
        title('ضمیمه صف بررسی نامزدهای نامطمئن و کنارگذاشته‌شده','Appendix: unresolved and excluded candidate review queue')
        table(['Listing ID',tr('وضعیت','Disposition'),tr('علت / اقدام','Reason / next action')],[(x['listing_id'],x['decision_disposition'],x['decision_reason']+' / '+x['next']) for x in audit['listings'] if x['decision_disposition']!='decision_candidate'])
        title('ماتریس شواهد تصمیم‌ساز','Decision evidence matrix')
    names={c['id']:c['name'] for c in matrix['competitors']}
    table([tr('رقیب','Competitor'),tr('کار','Job'),tr('وضعیت','Status'),tr('شاهد / مخالف','Support / counter'),tr('داوری','Review')],[(names[c['competitor_id']],c['job_id'],c['status'],val(c['evidence_ids'])+' / '+val(c['counter_evidence_ids']),c.get('adjudication')) for c in matrix['cells']])
    para(tr('اقدام‌های پیشنهادی نویسنده نیازمند راستی‌آزمایی‌اند. از آن‌ها در محاسبهٔ قابلیت یا هویت استفاده نشده است.','Author proposals require verification and contribute no capability or identity counts.'))
    table([tr('رقیب / نوع','Competitor / kind'),tr('مشاهده','Observation'),tr('اقدام و آزمون','Action and review'),tr('ارجاع','References')],[(x['competitor']+' / '+x['kind'],x['observation'],x['action']+'؛ '+x['verification_needed'],x['evidence_ids']) for x in s['competition']['legacy_actions']])
    title('نقشه قابلیت‌ها و مراحل','Feature plan and phases')
    if s['prd'].get('delivery_binding'):para(tr('وضعیت تطبیق فهرست','Backlog binding'),val(s['prd']['delivery_binding']))
    para(tr('Prototype اعتبارسنجی، pilot MVP، beta، later و non-goal مستقل هستند؛ ظرفیت و هزینه مجهول را قطعی نکنید.','Prototype, pilot MVP, beta, later and non-goal are separate; do not infer capacity or cost.'))
    table(['ID',tr('قابلیت','Feature'),tr('مرحله / نوع','Phase / classification'),tr('اولویت / اندازه','Priority / effort'),tr('وابستگی','Dependencies'),tr('شواهد','Evidence')],[(f['id'],f['name'],f['phase']+' / '+f['classification'],f['priority']+' / '+f['effort'],f['dependencies'],f['evidence_ids']) for f in features['items']])
    for f in features['items']:
        para(f['id']+' — '+f['name'],val(f['actor']),val(f['job']),f['basis'])
        table([tr('موضوع','Field'),tr('توضیح','Detail')],[(tr('مسئله','Problem'),f['problem']),(tr('پیشنهاد','Proposal'),f['proposal']),(tr('ارزش فرضی','Hypothesized value'),f['value_impact']),(tr('دلیل و ریسک','Rationale and risk'),val(f['rationale'])+' / '+val(f['risk'])),(tr('اولویت و تلاش','Priority and effort'),val(f['priority_rationale'])+' / '+val(f['effort_basis'])),(tr('حالت شکست','Failure states'),f['failure_states']),(tr('وابستگی','Dependency basis'),f['dependency_basis']),(tr('منشأ و ضدشاهد','Origin and counter'),val(f['origin'])+' / '+val(f['counter_evidence_ids'])),(tr('ردگیری','Trace'),f['trace'])])
        table([tr('آزمون','Acceptance'), 'Given','When','Then',tr('سنجه / fixture','Measurement / fixture')],[(a['id'],a['given'],a['when'],a['then'],val(a.get('measurement'))+' / '+val(a.get('scenario_ids'))) for a in f['acceptance']])
    para(tr('ترتیب وابستگی','Dependency order'),val(features['topological_order']),tr('ظرفیت پایلوت','Pilot capacity'),val(features['capacity_points']),tr('تلاش نامعلوم','Unknown effort'),features['unknown_pilot_effort_count'])
    if 'planning_161' in features:
        title('مرحله پیشنهادی و گیت مؤثر','Proposed phase and effective gate')
        table(['ID',tr('مرحله پیشنهادی','Proposed phase'),tr('مرحله مؤثر','Effective phase'),tr('دلیل','Basis'),tr('موازنه اولویت','Priority trade-off')],[(f['id'],f['proposed_phase'],f['effective_phase'],f.get('phase_basis'),f.get('priority_tradeoff')) for f in features['items']])
        para(val(features['planning_161']))
        title('مدل مشترک صفحات، مسیرها و آزمون‌ها','Canonical screens, flows, ADRs and tests')
        for kind, entries in features['design'].items():
            para(kind)
            table(['ID',tr('قابلیت‌ها','Features'),tr('مخاطب و کار','Actor and job'),tr('تعریف','Definition')],[(e['id'],e['feature_ids'],e['actor']+' / '+e['job'],e) for e in entries])
        table(['ID',tr('ردگیری تفصیلی','Detailed trace')],[(f['id'],f.get('detailed_trace')) for f in features['items']])
    title('پیشنهادهای خلاقانه و فرضیه‌های آزمون','Innovation and test hypotheses')
    para(val(opp['innovation']['note']));table(['ID',tr('الهام','Inspiration'),tr('مرحله','Phase'),tr('آزمون','Validation')],[(h['id'],h['inspiration'],h['phase'],h['validation_ids']) for h in opp['innovation']['ai_analyst_hypotheses']])
    title('تجربه کاربری و حالت‌ها','UX and states')
    for x in s['ux']:
        para(x['id'],x['actor'],x['trigger'],val(x['feature_ids']));table([tr('جریان','Flow'),tr('وضعیت','State')],[(str(i+1),v) for i,v in enumerate(x['steps'])]+list(x['states'].items())+[(tr('دسترس‌پذیری','Accessibility'),x['accessibility'])])
    title('معماری، امنیت، ریسک و کنترل‌های تخصصی','Architecture, security, risks and domain controls')
    eng=s['engineering']['architecture'];table(['ID',tr('تصمیم','Decision'),tr('جایگزین','Alternative'),tr('موازنه','Trade-off'),tr('قابلیت‌ها','Features')],[(x['id'],x['decision'],x['alternative'],x['tradeoff'],x['feature_ids']) for x in eng['architecture']]);table([tr('کنترل','Control'),tr('طرح','Proposal')],[(k,eng[k]) for k in ('security','privacy','testing','operations')]+list(s['engineering']['profile'].items()))
    table(['ID',tr('ریسک','Risk'),tr('اثر / احتمال','Impact / likelihood'),tr('کنترل','Mitigation'),tr('مالک / آزمون','Owner / validation')],[(x['id'],x['description'],x['impact']+' / '+x['likelihood'],x['mitigation'],x['owner']+' / '+val(x['validation_ids'])) for x in s['engineering']['risks']])
    title('اقتصاد، مفروضات و سناریوهای تصمیم','Economics, assumptions and scenarios')
    table([tr('فرض','Assumption'),tr('وضعیت','Status'),tr('مقدار / واحد','Value / unit'),tr('دلیل','Rationale')],[(x['name'],x['status'],val(x['value'])+' / '+val(x['unit']),x['rationale']) for x in ec['assumptions']]);table([tr('موضوع','Field'),tr('فرضیه','Hypothesis')],list(ec['commercial'].items()));para(tr('سناریوهای کسب‌وکار فرضی','Hypothetical business scenarios'),val(ec['scenarios']))
    for f in ec['document_fixtures']:
        para(f['id'],tr('fixture مصنوعی؛ آزمون نرم‌افزار مالی نیست','Synthetic document fixture; not a financial product test'),f['feature_id'],f['acceptance_id'],tr('فقط رخداد متغیر','Only moved event'),f['move_event'],tr('واحد','Unit'),f['unit'])
        table([tr('مسیر','Case'),tr('مانده نهایی','Ending balance'),tr('اولین کسری','First shortfall')],[(tr('اصلی','Original'),f['original']['ending_balance'],f['original']['first_shortfall']),(tr('جایگزین','Alternative'),f['alternative']['ending_balance'],f['alternative']['first_shortfall'])]);table([tr('مسیر','Case'),tr('روز / ترتیب','Day / order'),tr('رخداد','Event'),tr('تغییر / مانده','Delta / balance')],[(case,str(e['day'])+' / '+str(e['order']),e['id'],str(e['delta'])+' / '+str(e['balance'])) for case in ('original','alternative') for e in f[case]['trace']]);para('ledger_mutated: false',f['input_events_sha256'])
    title('اعتبارسنجی و نقشه تحویل','Validation and roadmap')
    table(['ID',tr('فرضیه / روش','Hypothesis / method'),tr('موفقیت','Success'),tr('توقف','Stop'),tr('قابلیت / مالک','Features / owner')],[(v['id'],v['hypothesis']+'؛ '+v['method'],v['success'],v['stop'],val(v['feature_ids'])+' / '+v['owner']) for v in s['acceptance']['validation']]);table(['ID',tr('مرحله','Milestone'),tr('قابلیت‌ها','Features'),tr('گیت و آزمون','Gate and tests'),tr('وابستگی','Dependency')],[(m['id'],m['name']+' / '+m['phase'],m['feature_ids'],m['exit_gate']+' / '+val(m['validation_ids']),m['depends_on']) for m in s['roadmap']]);para(tr('پیوند fixture پذیرش','Acceptance fixture links'),val(s['acceptance']['fixture_refs']))
    title('منابع و منشأ شواهد','Sources and provenance')
    table(['ID',tr('نشانی / دامنه','URL / scope'),tr('زمان / نسخه','Time / version'),tr('نوع بازنمایی / هویت','Representation / identity')],[(r['id'],r['url']+' / '+r['scope'],r['observed_at']+' / '+val(r['version']),r['representation']+' / '+r['identity_status']) for r in s['evidence']['rows']]);para('evidence SHA-256: '+s['evidence']['sha256'])
    title('گیت کیفیت، بازبینی و محدودیت‌ها','Quality gate, review and limitations')
    para(s['review']['semantic_status'],str(s['review']['covered_targets_host_attested'])+' / '+str(s['review']['targets_total']));table([tr('شدت','Severity'),tr('مسیر','Path'),tr('مالک','Owner'),tr('اقدام','Action')],[(a['severity'],a['path'],a['owner'],a['detail']) for a in s['review']['actions']]);para(val(d['limitations']))
    if d.get('stabilization'):
        title('تازگی، چرخه اصلاح و گیت انتشار سند','Freshness, closure and delivery gate')
        para(d['stabilization']['release_gate'],d['stabilization']['reason'])
        table([tr('بخش','Section'),tr('وضعیت','Status'),tr('هش وابستگی','Binding SHA')],[(k,v['status'],v['binding_sha256']) for k,v in d['stabilization']['section_lifecycle'].items()])
    return blocks


def render_markdown(d):
    from .dossier import _md
    fa=d['sections']['prd']['locale']=='fa';lines=['# پرونده تصمیم و PRD' if fa else '# Decision dossier and PRD','',f"**{d['status']} / {d['decision_proposed']} — implementation_authorized: false**",'',f"Receipt: `{d['receipt_sha256']}`",'']
    for kind,*args in presentation_blocks(d):
        if kind=='heading':lines.extend(['## '+args[0],''])
        elif kind=='paragraph':lines.extend([_md(args[0]),''])
        else:
            headers,rows=args;lines.append('| '+' | '.join(_md(x) for x in headers)+' |');lines.append('| '+' | '.join('---' for _ in headers)+' |')
            lines.extend('| '+' | '.join(_md(x) for x in row)+' |' for row in rows);lines.append('')
    return '\n'.join(lines)+'\n'


def render_html(d):
    locale=d['sections']['prd']['locale'];direction='rtl' if locale=='fa' else 'ltr';title='پرونده تصمیم و PRD' if locale=='fa' else 'Decision dossier and PRD';body=[]
    for kind,*args in presentation_blocks(d):
        if kind=='heading':body.append('<h2>'+escape(args[0])+'</h2>')
        elif kind=='paragraph':body.append('<p dir="auto">'+escape(args[0])+'</p>')
        else:
            headers,rows=args;body.append('<div class="table"><table><thead><tr>'+''.join('<th>'+escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td dir="auto">'+escape(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>')
    return ('<!doctype html><html lang="'+locale+'" dir="'+direction+'"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            '<title>'+title+'</title><style>body{font:15px/1.8 system-ui,sans-serif;color:#162b2b;max-width:1120px;margin:auto;padding:32px;background:#fff}header{border-bottom:3px solid #176b64;padding-bottom:14px}h2{margin-top:36px;font-size:1.35rem;color:#176b64;border-bottom:1px solid #d9e4e2;padding-bottom:8px}.table{overflow-x:auto;margin:14px 0 22px}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{padding:9px 10px;border:1px solid #d9e4e2;text-align:start;vertical-align:top;overflow-wrap:anywhere}th{background:#eaf3f2;font-weight:700}tbody tr:nth-child(even){background:#f7faf9}code{direction:ltr;unicode-bidi:isolate;overflow-wrap:anywhere}@media print{body{padding:0;font-size:10pt}h2{break-after:avoid-page}tr{break-inside:avoid-page}thead{display:table-header-group}.table{overflow:visible}}</style></head><body><header><h1>'+title+'</h1><p>'+escape(d['status']+' / '+d['decision_proposed'])+' — implementation_authorized: false</p><code>'+d['receipt_sha256']+'</code></header>'+''.join(body)+'</body></html>')


def render_csv(d):
    out=io.StringIO(newline=''); cols=['id','name','phase','classification','priority','effort','dependencies','evidence_ids','counter_evidence_ids','ux','engineering','validation','milestones','acceptance_ids','proposed_phase','effective_phase','screens','flows','adrs','tests']
    w=csv.DictWriter(out,fieldnames=cols);w.writeheader()
    def cell(v):
        if isinstance(v,list):v='; '.join(v)
        # neutralize spreadsheet formulas including whitespace prefix.
        return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v
    for f in d['sections']['features']['items']:
        row={**f,**f['trace'],**f.get('detailed_trace',{}),'acceptance_ids':[a['id'] for a in f['acceptance']]};w.writerow({k:cell(row.get(k)) for k in cols})
    return out.getvalue()
