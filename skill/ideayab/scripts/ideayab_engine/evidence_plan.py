"""One dependency graph for review signals, publisher states and editorial decisions."""
from collections import Counter,defaultdict
from .models import fingerprint
from .adaptive import require

def review_digest(plan):
    return fingerprint({k:v for k,v in plan.items() if k!='reviewed_sha256'})

def compile_topics(plan,coded,index,cmp):
    model=plan['interpretation']
    vocab=model['vocabulary']
    require(isinstance(model.get('method'),str) and model['method'].strip(),'missing authoring method')
    rules=model['routes']
    require(set(rules)==set(vocab) and all(r['reason'].strip() and r['action'] in
         ('design','guardrail','defer','out_of_scope','research') for r in rules.values()),
         'every topic needs a reasoned route')
    groups={t['id']:t for t in plan['families']}
    require(len(groups)==len(plan['families']) and groups,'duplicate decision family')
    bucket=defaultdict(list)
    for k,t in groups.items():
        require(t['codes'] and set(t['codes'])<=set(vocab) and t['axes'] and
                set(t['axes'])<=set(cmp['axes']) and t['meaning'].strip() and t['limit'].strip()
                and set(t['for'])<=set('!+-~?') and set(t['against'])<=set('!+-~?')
                and not set(t['for'])&set(t['against']),'invalid family mapping')
        for code in t['codes']:bucket[code].append(k)
    for code,r in rules.items():
        require(bool(bucket[code])==(r['action'] in ('design','guardrail')),'route and decision disagree')
    overrides={}
    for row in model.get('overrides',[]):
        e,s,g=row['evidence_id'],row['signal'],row['family']
        require(e in coded and s in coded[e]['signals'] and g in bucket[s[1:]] and
                row['reason'].strip() and row['side'] in ('support','counter','context') and
                (e,s,g) not in overrides,'unsupported signal override')
        overrides[e,s,g]=row
    paths=[]
    refs={k:defaultdict(set) for k in groups}
    for eid,x in coded.items():
        x.update(families=[],request_families=[],baseline_request=False,actions=[])
        for sig in x['signals']:
            sign,code=sig[0],sig[1:]
            route=rules[code]
            scope=x['cohort']
            eligible=scope=='target'
            linked=bucket.get(code,[])
            if sign=='!' and code in x['requests']:
                x['request_families']+=linked
                x['baseline_request'] |= any(groups[k].get('reference') is True for k in linked)
            for k in linked or [None]:
                t=groups.get(k)
                side=('support' if t and sign in t['for'] else 'counter' if t and sign in t['against']
                      else 'context')
                override=overrides.get((eid,sig,k))
                if override:side=override['side']
                if not eligible:side='excluded_context'
                if k:
                    x['families'].append(k)
                    refs[k][side].add(eid)
                    if sign=='!' and code in x['requests']:
                        if eligible:refs[k]['asks'].add(eid)
                        refs[k]['ask_'+scope].add(eid)
                action=route['action'] if eligible else 'context_only'
                x['actions'].append(action)
                paths.append(dict(evidence_id=eid,code=x['code'],listing_id=x['listing_id'],role=x['role'],
                    topic=code,label=vocab[code],signal=sign,cohort=scope,family=k,side=side,action=action,
                    specific_request=sign=='!' and code in x['requests'],reason=(override or route)['reason'],context_reason=x['context_reason']))
        for field in ('families','request_families','actions'):x[field]=sorted(set(x[field]))
    by_axis=defaultdict(list)
    for c in cmp['cells']:
        by_axis[c['axis']].append(c)
    topics=[]
    for k,t in groups.items():
        sets=refs[k]
        eligible=sets['support']|sets['counter']
        require(sets['support'],'a decision needs target support: defer other contexts')
        support=sorted(sets['support'])
        counter=sorted(sets['counter'])
        leading=sets['support'] or sets['counter']
        lead=min(leading,key=lambda i:(i not in sets['ask_target'],i not in sets['asks'],coded[i]['code']))
        counts=Counter(coded[i]['package'] for i in eligible)
        cells=[c for a in t['axes'] for c in by_axis[a]]
        pub=[c['id'] for c in cells if c['status'] in ('publisher_claim','publisher_denial','conflict')]
        topics.append(dict(t,id=k,type='request' if sets['asks'] else 'mixed',support=support,counter=counter,
                 both=sorted(sets['support']&sets['counter']),example=lead,excerpt=index[lead]['text'],
                 count=len(eligible),packages=len(counts),listings=len({coded[i]['listing_id'] for i in eligible}),
                 outside_top_package=len(eligible)-max(counts.values()),independent_people=None,current_state=None,
                 prevalence=None,roles=dict(sorted(Counter(coded[i]['role'] for i in sets['asks']).items())),
                 asks=len(sets['asks']),target=len(sets['ask_target']),unspecified=len(sets['ask_unspecified']),
                 excluded=len(sets['ask_other']|sets['ask_peripheral']),
                 evidence={a:sorted(b) for a,b in sets.items()},publisher_cell_ids=pub,
                 publisher_states=dict(Counter(c['status'] for c in cells)),
                 trace_sha256=fingerprint([t,[(i,coded[i]) for i in sorted(set().union(*sets.values()))],
                                           [(x['id'],x['status'],x['description_sha256']) for x in cells]])))
    lookup={t['id']:t for t in topics}
    feature_map=defaultdict(list)
    for f in plan['features']:
        require(f['topics'] and set(f['topics'])<=set(groups),'missing feature source')
        for k in f['topics']:feature_map[k].append(f['id'])
        f['evidence_ids']=sorted({e for k in f['topics'] for e in lookup[k]['support']})
        from .product_study import CLASSES
        f['priority']=CLASSES[f['decision_class']]
    require(set(groups)==set(feature_map),'unresolved design family')
    for t in topics:t['features']=feature_map[t['id']]
    for path in paths:
        path['features']=feature_map.get(path['family'],[]) if path['side'] in ('support','counter') else []
    return topics,paths

def dependencies(nodes,plan):
    """The section DAG seals transitive dependencies. Per-output references retain polarity."""
    ts={v['id']:v for v in nodes['research']['topics']}
    features=nodes['features']['items']
    index={f['id']:f for f in features}
    edges=[]
    for f,raw in zip(features,plan['features']):
        topics=[ts[k] for k in f['topics']]
        f.update(decision_class=raw['decision_class'],design_status='review_required',
                 target_asks=sorted({e for t in topics for e in t['evidence']['ask_target']}),
                 unspecified_asks=sorted({e for t in topics for e in t['evidence']['ask_unspecified']}),
                 counter_evidence_ids=sorted({e for t in topics for e in t['counter']}),
                 publisher_cell_ids=sorted({v for t in topics for v in t['publisher_cell_ids']}))
        require(f['evidence_ids'] or f['counter_evidence_ids'],'unbound feature')
        f['decision_sha256']=fingerprint([plan['binding'],f,[t['trace_sha256'] for t in topics]])
    def link(kind,item,key,ids):
        require(ids and set(ids)<=set(index),'unbound decision')
        basis=[index[k] for k in ids]
        union=lambda field:sorted({v for f in basis for v in f[field]})
        rec=dict(id=key,kind=kind,feature_ids=ids,families=union('topics'),
                 support=union('evidence_ids'),counter=union('counter_evidence_ids'),
                 publisher_cells=union('publisher_cell_ids'),target_asks=union('target_asks'),
                 unspecified_asks=union('unspecified_asks'),status='review_required',
                 digest=fingerprint([plan['binding'],item,[f['decision_sha256'] for f in basis]]))
        if kind=='ai':
            selected=item['topics']
            require(selected and set(selected)<=set(rec['families']),'unbound AI reasoning')
            chosen=[ts[k] for k in selected]
            rec.update(families=selected,support=sorted({v for t in chosen for v in t['support']}),
                counter=sorted({v for t in chosen for v in t['counter']}),
                publisher_cells=sorted({v for t in chosen for v in t['publisher_cell_ids']}),
                target_asks=sorted({v for t in chosen for v in t['evidence']['ask_target']}),
                unspecified_asks=sorted({v for t in chosen for v in t['evidence']['ask_unspecified']}))
        edges.append(rec)
        item['trace_id']=kind+'#'+key
        item['trace_sha256']=rec['digest']
    for f in features:
        fid=f['id']
        for j,t in enumerate(f['acceptance'],1):link('acceptance',t,fid+':A'+str(j),[fid])
        link('priority_screen',f,fid,[fid])
    for i,a in enumerate(nodes['opportunity']['ideas'],1):link('ai',a,str(i),[a['feature']])
    for label,items in [('ux',nodes['ux']),('architecture',nodes['engineering']['architecture']),
                        ('validation',nodes['acceptance']['validation']),('roadmap',nodes['roadmap'])]:
        for x in items:link(label,x,x['id'],x['feature_ids'])
    for i,x in enumerate(nodes['acceptance']['timelines']):link('simulation',x,str(i),[x['feature_id']])
    link('hypothetical_economics',nodes['economics'],'assumptions',list(index))
    nodes['prd'].update(traces=edges,reviewed_sha256=plan['reviewed_sha256'],
                        evidence_change='reopen_all_dependent_decisions',
                        human_approval=None,all_features=[f['id'] for f in features])
    return edges

def audit(receipt,index,pages):
    native=receipt['native_page_analysis']
    work=native['worklist']
    queue=[]
    for row in work['rows']:
        lid=row['listing_id']
        p=pages.get(lid)
        queue.append(dict(listing_id=lid,package=row['package'],store=row['store'],status=row['status'],
                         reason=p['application_reason'] if p else row.get('reason') or row['status'],
                         role=p['application'] if p else None,version=p['profile'].get('version') if p else None,
                         raw_role=p['raw_application'] if p else None,
                         review_coverage=row.get('review_coverage'),page_count=row.get('pages_seen'),
                         full=row.get('full_texts'),held=row.get('held'),selected=len(p['review_ids']) if p else None,
                         review_end=row.get('end_documented'),url=row['url']))
    require(len({r['listing_id'] for r in queue})==len(queue) and
            {r['listing_id'] for r in queue if r['status']=='page_read'}==set(pages),'queue coverage drift')
    disp={r['evidence_id']:r for r in native['observation_audit']['dispositions']}
    raw=[]
    for x in native['complete_observations']:
        eid=x['evidence_id']
        dx=disp.get(eid,{})
        raw.append(dict(evidence_id=eid,listing_id=x['listing_id'],text=x['text'],
            status=dx.get('status','not_admitted_at_capture'),duplicate_of=dx.get('duplicate_of'),
            receipt_sha256=x['receipt_sha256'],raw_sha256=x['text_sha256']))
    require({r['evidence_id'] for r in raw if r['status']=='retained'}==set(index),'experience denominator drift')
    return dict(listings=queue,observations=raw,issues=native['issues'])
