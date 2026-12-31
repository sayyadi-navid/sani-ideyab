"""Additive 1.6.1 stabilization contracts. No semantic authority is inferred.

These checks supplement, rather than replace, the fixed 1.5 rubric and 1.6 DAG.
"""
from .review_contract import loads as strict_json
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
from pathlib import Path
import json
from .models import fingerprint
from .report_quality import report_hash, _at_pointer, review_report
from .analysis import unique_rows
from .adaptive import require, string

PHASES=('prototype','pilot_mvp','beta','later','non_goal')


def inspect_matrix(matrix, queue, action, previous=None, direct_receipt=None, adaptive=None):
    jobs={j['id']:j for j in matrix['jobs']};cs={c['id']:c for c in matrix['competitors']}
    relevant=[c for c in matrix['cells'] if cs[c['competitor_id']]['role']!='unrelated']
    critical=[c for c in relevant if jobs[c['job_id']].get('decision_critical',True)]
    gaps=[]
    for c in critical:
        # Advertised evidence does not resolve behavior or exact capability overlap.
        if c['status']!='observed_tested' or not c.get('semantic_verified'):
            j=jobs[c['job_id']];g={'competitor_id':c['competitor_id'],'job_id':c['job_id'],'status':c['status'],
                'why_impact':j.get('decision_impact') or 'Exact overlap affects differentiation and validation.',
                'next':j.get('queries') or [],'requires':'exact job observation and independent semantic review'}
            gaps.append(g)
    omitted=[]
    if previous:
        old=previous['sections']['competition']['job_matrix']; current={c['id'] for c in matrix['competitors']}
        old_canonical={c.get('canonical_id') for c in matrix['competitors'] if c.get('canonical_id')}
        for c in old['competitors']:
            if c['id'] not in current and (not c.get('canonical_id') or c['canonical_id'] not in old_canonical):
                omitted.append({'id':c['id'],'name':c['name'],'role':c['role'],'status':'unresolved_carry_forward','prior_evidence_ids':c['evidence_ids']})
                action(queue,'prior_candidate_omitted','/competition/competitors/'+c['id'],'repairable','Research',detail='Reconcile prior candidate; no silent removal or asserted relevance.')
    # Candidate IDs are not product identities.
    matrix['coverage_161']={'candidate_count':len(cs),'verified_product_count':matrix['verified_product_count'],'relevant_cell_count':len(relevant),
        'advertised_count':sum(c['status']=='advertised' for c in relevant),'tested_count':sum(c['status']=='observed_tested' for c in relevant),
        'critical_denominator':len(critical),'critical_unresolved_count':len(gaps),'critical_gaps':gaps,'carry_forward_unresolved':omitted,
        'semantic_independence':'not_authenticated','absence_established':False}

    # Exact job and counter/identity work are separately tracked. General search
    # and a name-only match cannot satisfy these targets. Store/host attempts
    # never establish semantic overlap or absence on their own.
    critical_jobs=[];direct=(direct_receipt or {}).get('critical_research') or {}
    for jid in sorted({g['job_id'] for g in gaps}):
        j=jobs[jid];attempts=[]
        planned=next((x for x in direct.get('jobs',[]) if x.get('id')==jid),None)
        if planned and (planned['job'],planned['capability'])==(j['job'],j['capability']):
            for a in direct.get('actual_receipts',[]):
                if a.get('target_job_id')==jid:attempts.append({**a,'execution':'direct_adapter_attempt'})
        if adaptive:
            targets={x['id']:x for x in adaptive['config']['targets']}
            t=targets.get(jid)
            # Only a target explicitly linked to the same job/capability counts.
            if t and t.get('job')==j['job'] and t.get('capability')==j['capability']:
                for round_ in adaptive['rounds']:
                    planned_jobs={q['id']:q for q in round_['planned_jobs'] if q['target_id']==jid}
                    for a in round_['actual']:
                        q=planned_jobs.get(a['query_id'])
                        if q and q.get('purpose') in ('job','capability','counter','identity','alternative'):
                            attempts.append({'purpose':q['purpose'],'query_id':a['query_id'],'provider':q['source'],'status':a['status'],'requests':a['requests'],'round_plan_sha256':round_['plan_sha256'],'execution':round_['execution_kind']})
        counts=Counter(a['purpose'] for a in attempts if a.get('status') in ('ok','success','empty'))
        missing=[kind for kind,needed in [('capability',not (counts['capability'] or counts['job'])),('counter',not counts['counter']),('identity',not counts['identity'])] if needed]
        critical_jobs.append({'job_id':jid,'job':j['job'],'capability':j['capability'],
            'queries':j.get('queries',[]),'counter_queries':j.get('counter_queries',[]),'identity_queries':j.get('identity_queries',[]),
            'actual_attempts':attempts,'missing_search_purposes':missing,'status':'PARTIAL','absence_established':False,
            'unresolved_cells':[g['competitor_id'] for g in gaps if g['job_id']==jid],
            'next':'Use separate bounded critical job plan and authorized publisher/alternative/counter search; adjudicate identity and exact workflow before asserting differentiation.'})
        if missing:action(queue,'critical_job_research_pending','/competition/jobs/'+jid,'repairable','Research',detail='Missing exact job search receipts: '+', '.join(missing))
    matrix['critical_research_162']={'jobs':critical_jobs,'general_queries_count_as_critical':False,'status':'PARTIAL' if critical_jobs else 'not_applicable','semantic_status':'unverified'}


def stabilize_features(features, spec, report, queue, action):
    """Phase proposals do not alter legacy effective phase or implementation authority."""
    ext={f['id']:f for f in spec.get('features',[])};items=features['items'];by={f['id']:f for f in items}
    for f in items:
        p=ext.get(f['id'],{}); path='/features/'+f['id']; proposed=p.get('proposed_phase',f['phase'])
        require(proposed in PHASES,'invalid proposed phase')
        require((proposed=='non_goal')==(f['phase']=='non_goal'),'proposed non-goal mismatch')
        f['proposed_phase']=proposed; f['effective_phase']=f['phase'];f['phase_basis']=p.get('phase_basis')
        if proposed!=f['phase'] and not string(f['phase_basis']):action(queue,'proposed_phase_basis_missing',path,'repairable','Product')
        if f['phase']=='non_goal':continue
        # P0 requires a reason tied to an actual gate rather than popularity alone.
        if f['priority']=='P0' and (not string(p.get('critical_gate')) or not string(p.get('priority_tradeoff'))):
            action(queue,'p0_gate_and_tradeoff_missing',path,'repairable','Product')
        f['critical_gate']=p.get('critical_gate');f['priority_tradeoff']=p.get('priority_tradeoff')
        for a in f['acceptance']:
            m=a.get('measurement');legacy=next((x for x in (report.get('quality_plan') or {}).get('measurements',[]) if x['target']=='feature_acceptance' and x['target_id']==f['id'] and x['index']==f['acceptance'].index(a)),None)
            if m and legacy:
                keys=('method','expected','kind','measure','unit','threshold','operator','population','sample_size')
                # Legacy numeric measurements omit kind; observable must match exact definition.
                lm={**legacy,'kind':legacy.get('kind','numeric')}
                cm={**m,'kind':m.get('kind','numeric')}
                if any(k in lm and k in cm and lm[k]!=cm[k] for k in keys):raise ValueError('typed acceptance diverges from authoritative quality plan')
                a['measurement']=lm;a['measurement_binding']='shared_quality_plan'
            elif m:
                action(queue,'typed_acceptance_not_in_shared_plan',path+'/acceptance/'+a['id'],'repairable','QA',detail='Add exact observable/numeric measurement to quality_plan and recompile legacy receipt; do not delete warning.')
                a['measurement_binding']='extension_only_pending_shared_plan'
            else:a['measurement_binding']='unknown'
    for f in items:
        for dep in f['dependencies']:
            require(PHASES.index(by[dep]['proposed_phase'])<=PHASES.index(f['proposed_phase']),'proposed phase dependency conflict')
    p0=[f for f in items if f['priority']=='P0' and f['phase']!='non_goal'];points={'small':1,'medium':2,'large':3}
    pilot=[f for f in items if f['proposed_phase']=='pilot_mvp'];known=sum(points.get(f['effort'],0) for f in pilot);unk=sum(f['effort']=='unknown' for f in pilot)
    if p0 and (features['capacity_points'] is None or any(f['effort']=='unknown' for f in p0)):
        action(queue,'p0_capacity_pending','/features','unknown','Product/Engineering',detail='Resolve relative capacity and P0 trade-offs before committing scope; no arbitrary count threshold.')
    if features['capacity_points'] is not None and known>features['capacity_points']:
        action(queue,'proposed_pilot_capacity_exceeded','/features','repairable','Product/Engineering')
    from .competitors import normalize
    tradeoffs=Counter(normalize(f['priority_tradeoff']) for f in items if string(f.get('priority_tradeoff')))
    repeated=[]
    for f in items:
        text=f.get('priority_tradeoff')
        if string(text) and tradeoffs[normalize(text)]>1:
            repeated.append(f['id'])
            if f['priority']=='P0':action(queue,'p0_tradeoff_repeated','/features/'+f['id'],'repairable','Product',detail='Explain the specific user job, severe risk or dependency gate for this feature and what is deferred; shared prose is not a capacity decision.')
    features['tradeoff_review_162']={'repeated_feature_ids':repeated,'denominator':len(items),'p0_repeated_count':sum(f['priority']=='P0' and f['id'] in repeated for f in items),'effort_not_inferred':True}
    features['planning_161']={'proposed_phases':dict(Counter(f['proposed_phase'] for f in items)),'effective_phases':dict(Counter(f['effective_phase'] for f in items)),
        'p0_count':len(p0),'p0_denominator':len([f for f in items if f['phase']!='non_goal']),'proposed_pilot_known_points':known,'proposed_pilot_unknown_effort':unk,'capacity_status':'pending' if unk or features['capacity_points'] is None else 'assumption_only','implementation_authorized':False}
    design=spec.get('design',{});require(isinstance(design,dict),'design must be object')
    active={f['id'] for f in items if f['phase']!='non_goal'};collections={};types=('screens','flows','adrs','tests');design_ids=set()
    for kind in types:
        entries=design.get(kind,[]);require(isinstance(entries,list),'invalid design collection');mp={}
        for entry in entries:
            require(isinstance(entry,dict) and string(entry.get('id')) and entry['id'] not in design_ids,'duplicate/invalid design id');design_ids.add(entry['id'])
            refs=entry.get('feature_ids');require(isinstance(refs,list) and refs and len(set(refs))==len(refs) and set(refs)<=active,'design feature references invalid')
            require(string(entry.get('actor')) and string(entry.get('job')) and string(entry.get('description')),'design actor/job/description required')
            for fid in refs:
                f=by[fid];require(entry['actor']==f.get('actor') and entry['job']==f.get('job'),'design actor/job mismatch')
            if len(refs)>1:require(string(entry.get('reuse_rationale')),'shared design requires reuse rationale')
            if kind=='screens':require(isinstance(entry.get('states'),dict) and all(string(entry['states'].get(k)) for k in ('empty','loading','error','offline','accessibility')),'screen states incomplete')
            if kind=='adrs':require(string(entry.get('alternative')) and string(entry.get('tradeoff')),'ADR needs alternative and tradeoff')
            if kind=='tests':
                ids=entry.get('acceptance_ids',[]); valid={a['id'] for fid in refs for a in by[fid]['acceptance']}
                require(isinstance(ids,list) and ids and set(ids)<=valid and string(entry.get('method')),'test acceptance mismatch')
                require(all(any(x.startswith(fid+':') for x in ids) for fid in refs),'test missing referenced feature acceptance')
            mp[entry['id']]=deepcopy(entry)
        collections[kind]=mp
    for fl in collections['flows'].values():
        ids=fl.get('screen_ids',[]);require(isinstance(ids,list) and ids and all(x in collections['screens'] for x in ids),'flow screen reference missing')
        for fid in fl['feature_ids']:
            require(any(fid in collections['screens'][sid]['feature_ids'] for sid in ids),'flow screen unrelated to feature')
    for f in items:
        if f['id'] not in active:continue
        trace={k:[id_ for id_,x in mp.items() if f['id'] in x['feature_ids']] for k,mp in collections.items()}
        f['detailed_trace']=trace
        if not all(trace.values()):action(queue,'detailed_design_trace_missing','/features/'+f['id'],'repairable','Product/UX/QA')
        if not all(f['trace'].get(k) for k in ('validation','milestones')):action(queue,'delivery_trace_missing','/features/'+f['id'],'repairable','QA')
    features['design']={k:list(v.values()) for k,v in collections.items()}
    features['planning_161']['detailed_trace_complete']=sum(1 for f in items if f['id'] in active and all(f.get('detailed_trace',{}).get(k) for k in types) and f['trace'].get('validation') and f['trace'].get('milestones'))
    features['planning_161']['detailed_trace_denominator']=len(active)
    features['planning_161']['semantic_specificity']='host_review_required_even_when_structurally_linked'




def critical_gap_plan(decision, rows, budget, job_ids, platform='unspecified'):
    """Produce an executable, bounded host-web handoff using existing adaptive state.

    The plan is keyed to exact unresolved job/capability and sealed canonical
    evidence. No competitor names are seeded, no HTTP action or approval implied.
    Missing query families get explicit conceptual queries, not fabricated facts.
    """
    from .decision import SCHEMA, section_hashes
    from . import adaptive
    from .competitors import normalize
    require(decision.get('schema_version')==SCHEMA and decision.get('receipt_sha256')==fingerprint({k:v for k,v in decision.items() if k!='receipt_sha256'}) and decision['bindings']==section_hashes(decision['sections']),'invalid canonical receipt')
    rows=unique_rows(rows);s=decision['sections'];require(s['evidence']['sha256']==fingerprint(rows),'critical plan evidence binding mismatch')
    matrix=s['competition']['job_matrix'];jobs={j['id']:j for j in matrix['jobs']}
    gaps=matrix['coverage_161']['critical_gaps'];pending={g['job_id'] for g in gaps}
    require(isinstance(job_ids,list) and job_ids and len(set(job_ids))==len(job_ids) and set(job_ids)<=pending,'choose explicit unresolved critical job IDs')
    require(isinstance(budget,dict),'explicit adaptive budget required')
    targets=[];queries=[];seen=set();initial_links={};roles={};by_comp={c['id']:c for c in matrix['competitors']}
    for jid in job_ids:
        j=jobs[jid];priority=j.get('priority',5)
        require(type(priority) is int and 1<=priority<=5,'critical job priority 1..5')
        targets.append({'id':jid,'job':j['job'],'capability':j['capability'],'decision_section':'competition','gap_reason':j.get('decision_impact') or 'Unresolved exact capability overlap; no absence or differentiation inferred','priority':priority,'min_products':1,'kinds':['feature'],'required_purposes':['capability','counter','identity']})
        fa=any('\u0600'<=c<='\u06ff' for c in j['job']+' '+j['capability']);lang='fa' if fa else 'en'
        exact=(j['job']+' '+j['capability'])[:180]
        families=[('capability',j.get('queries') or [exact]),('counter',j.get('counter_queries') or [exact+(' محدودیت تجربه کاربر' if fa else ' limitations user experience')]),('identity',j.get('identity_queries') or [exact+(' سایت رسمی ناشر' if fa else ' official publisher')])]
        for _,terms in families:
            require(isinstance(terms,list) and terms and all(string(q) and len(q)<=240 for q in terms),'invalid bounded critical query terms')
        families=[(purpose,list(terms)) for purpose,terms in families]
        # Preserve exact capability text even if a provided general job query is weak.
        if all(normalize(j['capability']) not in normalize(q) for q in families[0][1]):families[0][1].insert(0,j['capability'])
        for offset in range(3):
            for purpose,terms in families:
                if offset>=len(terms):continue
                q=terms[offset];sig=normalize(q)
                if sig in seen:continue
                seen.add(sig);queries.append({'id':'critical-'+str(len(queries)+1).zfill(4),'target_id':jid,'source':'web','query':q,'purpose':purpose,'language':lang})
        linked=[]
        for c in matrix['cells']:
            if c['job_id']!=jid or by_comp[c['competitor_id']]['role']=='unrelated':continue
            role=by_comp[c['competitor_id']]['role'];refs=c.get('evidence_ids',[])+c.get('counter_evidence_ids',[])
            linked.extend(refs)
            for e in refs:roles[e]=role if roles.get(e,role)==role else 'unknown'
        initial_links[jid]=sorted(set(linked))
    scope=s['scope'];cfg={'schema_version':1,'mode':{'open':'discovery','feasibility':'feasibility'}.get(scope['mode'],'refresh'),'market':scope['market'],'dataset':scope['dataset'],'audience':scope.get('audience') or 'unknown','objective':'Resolve specific decision-critical competitor capability gaps','platform':platform,'budget':deepcopy(budget),'round_requests':min(6,budget.get('requests',0)), 'targets':targets,'queries':queries,'initial_links':initial_links,'initial_roles':roles,'critical_plan_binding':{'decision_sha256':decision['receipt_sha256'],'jobs':job_ids,'matrix_sha256':fingerprint(matrix),'separate_from_general_search':True}}
    state=adaptive.start(cfg,rows)
    blocked=((s['research'].get('direct_route_receipt') or {}).get('critical_research') or {}).get('blocked_providers',[])
    if blocked:
        state['blocked_sources']=sorted(set(state['blocked_sources'])|set(blocked));state['plan']=adaptive.next_plan(state);state=adaptive.seal(state)
    return state

def backlog_projection(features):
    """Authoritative feature export for comparing an external intended backlog.

    Acceptance includes the full definition, not merely an ID or count. Trace
    includes legacy and detailed associations; proposed vs effective stays distinct.
    """
    rows=[]
    for f in features['items']:
        rows.append({'id':f['id'],'name':f['name'],'proposed_phase':f['proposed_phase'],
                     'effective_phase':f['effective_phase'],'dependencies':deepcopy(f['dependencies']),
                     'acceptance':deepcopy(f['acceptance']),'trace':deepcopy(f['trace']),
                     'detailed_trace':deepcopy(f.get('detailed_trace',{}))})
    return {'schema_version':1,'feature_count':len(rows),'features':rows}


def verify_backlog(features, manifest):
    require(isinstance(manifest,dict) and manifest.get('schema_version')==1,'backlog schema 1 required')
    items=manifest.get('features');count=manifest.get('feature_count')
    require(type(count) is int and count>=0 and isinstance(items,list) and len(items)==count,'backlog count does not match its declared features')
    expected=backlog_projection(features)
    require(count==expected['feature_count'],f'backlog/canonical count mismatch: declared {count}, canonical {expected["feature_count"]}')
    def index(rows):
        ids={}
        for row in rows:
            require(isinstance(row,dict) and string(row.get('id')) and row['id'] not in ids,'backlog duplicate/invalid ID')
            ids[row['id']]=row
        return ids
    actual=index(items);canonical=index(expected['features'])
    require(set(actual)==set(canonical),'backlog/canonical ID mismatch')
    for fid,f in canonical.items():
        for k,v in f.items():
            require(k in actual[fid] and actual[fid][k]==v,'backlog/canonical '+k+' mismatch: '+fid)
    return {'status':'matched_draft','feature_count':count,'backlog_sha256':fingerprint(manifest),
            'canonical_feature_projection_sha256':fingerprint(expected),'final_ready':False,'implementation_authorized':False}


def delivery_binding(features, spec, report):
    stage=spec.get('delivery_stage',report.get('delivery_stage','legacy'))
    require(stage in ('legacy','initial','deep','prd'),'invalid delivery stage')
    manifest=spec.get('delivery_backlog')
    if stage in ('deep','prd') or manifest is not None:
        require(manifest is not None,'deep/PRD delivery requires declared backlog; compile matching canonical or keep draft')
        return {**verify_backlog(features,manifest),'stage':stage}
    return {'status':'unbound_legacy_draft','stage':stage,'feature_count':len(features['items']),
            'final_ready':False,'implementation_authorized':False,'reason':'No declared external backlog; do not represent this as complete deep delivery.'}

def lifecycle(previous, current, spec):
    """Closure ledger external to the DAG to avoid circular receipt hashes.

    Receipts are attestations bound to exact content AND dependency hashes;
    they never authenticate reviewer independence. Pending survives a recompile.
    """
    from .decision import GRAPH,section_hashes
    binding=current['bindings']; supplied=spec.get('section_reviews',[]);require(isinstance(supplied,list),'invalid section reviews');receipts={}
    for r in supplied:
        k=r.get('section');require(k in GRAPH and k not in receipts,'invalid/duplicate section review')
        require(r.get('binding_sha256')==binding[k]['sha256'],'section review input drift')
        require(all(string(r.get(x)) for x in ('owner','reason','decision_impact')),'section review requires owner, reason, impact')
        require(r.get('outcome') in ('verified_unchanged','recomputed','unresolved'),'invalid section review outcome')
        require(isinstance(r.get('evidence_ids'),list) and set(r['evidence_ids'])<={x['id'] for x in current['sections']['evidence']['rows']},'section review evidence unknown')
        if r['outcome']!='unresolved':require(r['evidence_ids'] or string(r.get('unknown_basis')),'closure needs evidence or reasoned unknown basis')
        receipts[k]={**deepcopy(r),'independence':'not_authenticated'}
    old_states=(previous or {}).get('stabilization',{}).get('section_lifecycle',{})
    out={}
    for k in GRAPH:
        old=(previous or {}).get('bindings',{}).get(k);changed=bool(old and old['sha256']!=binding[k]['sha256']);was_pending=old_states.get(k,{}).get('status') in ('stale','unresolved','review_required')
        status='fresh' if k in ('scope','evidence') else 'review_required'
        if changed:status='recomputed' if k in ('scope','evidence') else 'stale'
        elif was_pending:status=old_states[k]['status']
        if not changed and k not in receipts and old_states.get(k,{}).get('review') and old_states[k].get('binding_sha256')==binding[k]['sha256']:
            receipts[k]=old_states[k]['review'];status=old_states[k]['status']
        if k in receipts:
            r=receipts[k];outcome=r['outcome']
            if outcome=='verified_unchanged':require(old is not None,'unchanged receipt requires previous section')
            if old and outcome=='verified_unchanged':require(old['content_sha256']==binding[k]['content_sha256'],'unchanged receipt contradicts content')
            if old and outcome=='recomputed':require(old['content_sha256']!=binding[k]['content_sha256'],'recomputed receipt requires changed content')
            status=outcome
        out[k]={'status':status,'binding_sha256':binding[k]['sha256'],'review':receipts.get(k),'changed_from_previous':changed}
    pending=[k for k,v in out.items() if v['status'] in ('stale','unresolved','review_required')]
    # Existing unreviewed semantic target set remains a blocking condition for final release.
    return {'schema_version':1,'section_lifecycle':out,'pending_sections':pending,'final_ready':False,
            'release_gate':'draft_only','reason':'unresolved or independently unverified semantic review; no automatic authority',
            'semantic_independence':'not_authenticated','implementation_authorized':False}


def verify_decision_directory(directory):
    from .decision import section_hashes,render_markdown,render_html,render_csv,SCHEMA
    p=Path(directory); manifest=strict_json((p/'manifest.json').read_text(encoding='utf-8')); d=strict_json((p/'decision.json').read_text(encoding='utf-8'))
    require(d.get('schema_version')==SCHEMA and d.get('receipt_sha256')==fingerprint({k:v for k,v in d.items() if k!='receipt_sha256'}),'decision root receipt mismatch')
    require(d['bindings']==section_hashes(d['sections']),'decision dependency mismatch')
    require(d.get('implementation_authorized') is False and d.get('stabilization',{}).get('final_ready',False) is False,'unauthorized final state')
    from .claims import replay
    replay(d)
    names={'decision.json','PRD.md','PRD.html','features.csv'};require(set(manifest['files'])==names and manifest['receipt_sha256']==d['receipt_sha256'],'manifest mismatch')
    for n,h in manifest['files'].items():require(hashlib.sha256((p/n).read_bytes()).hexdigest()==h,'render checksum mismatch: '+n)
    for n,txt in [('PRD.md',render_markdown(d)),('PRD.html',render_html(d)),('features.csv',render_csv(d))]:
        require((p/n).read_bytes()==txt.encode('utf-8'),'render content diverges from canonical: '+n)
    return {'status':'verified_render_integrity','claim_contract':'reconstructed','semantic_review':'unverified','receipt_sha256':d['receipt_sha256'],'files_verified':4,'final_ready':False,'implementation_authorized':False}


def reviewer_packet(report, rows, *, seed='stabilization-v1', limit=30):
    """Private, reproducible target packet; version label omitted, not guaranteed blind."""
    require(type(limit) is int and 1<=limit<=1000 and string(seed),'invalid review sample')
    rows=unique_rows(rows); idx={r['evidence_id']:r for r in rows}; q=report['report_quality'];require(q['report_sha256']==report_hash(report) and q['evidence_sha256']==fingerprint(rows),'review inputs drift')
    ts=q['review_targets'];groups=defaultdict(list)
    for t in ts:
        critical=any(x in t['path'] for x in ('/gate','price','econom','assumption','competitive','acceptance','validation','architecture'))
        stars={idx[e].get('stars') for e in t.get('support_hints',[]) if e in idx};stratum='mixed' if stars and (1 in stars or 2 in stars) and (4 in stars or 5 in stars) else 'negative' if stars & {1,2} else 'positive' if stars & {4,5} else 'neutral_or_unknown'
        groups[(0 if critical else 1,t['section'],stratum)].append(t)
    for v in groups.values():v.sort(key=lambda t:fingerprint([seed,t['path'],t['target_sha256']]))
    selected=[]
    for rank in (0,1):
        keys=sorted(k for k in groups if k[0]==rank)
        while keys and len(selected)<limit:
            for k in keys:
                if groups[k] and len(selected)<limit:selected.append(groups[k].pop(0))
            keys=[k for k in keys if groups[k]]
    refs={e for t in selected for e in t.get('support_hints',[])+t.get('counter_hints',[]) if e in idx}
    doc={'schema_version':1,'selection_policy':'risk_then_section_star_strata_v1','seed':seed,'limit':limit,'report_sha256':q['report_sha256'],'evidence_sha256':q['evidence_sha256'],
        'target_denominator':len(ts),'selected_count':len(selected),'targets':[{'path':t['path'],'section':t['section'],'target_sha256':t['target_sha256'],'fragment':_at_pointer(report,t['path']),'support_hints':t['support_hints'],'counter_hints':t['counter_hints']} for t in selected],
        'evidence_metadata':[{'evidence_id':e,'record_sha256':fingerprint(idx[e]),'url':idx[e]['url'],'market':idx[e]['market'],'observed_at':idx[e]['observed_at'],'version':idx[e].get('version'),'representation':idx[e].get('representation'),'kind':idx[e]['kind']} for e in sorted(refs)],
        'privacy':'private authorized reviewer only; source texts remain in separate ledger; no model/version label supplied','independence':'not_authenticated'}
    return {**doc,'packet_sha256':fingerprint(doc)}


def import_review(report,rows,packet,review):
    require(packet==reviewer_packet(report,rows,seed=packet['seed'],limit=packet['limit']),'review packet drift')
    require(review.get('packet_sha256')==packet['packet_sha256'],'review packet binding mismatch')
    require(all(x['path'] in {t['path'] for t in packet['targets']} for x in review.get('claims',[])),'claim outside preregistered packet')
    result=review_report(report,rows,review)
    return {**result,'packet_sha256':packet['packet_sha256'],'selected_count':packet['selected_count'],'independence':'not_authenticated','human_gold':False}
