"""Private, read-only product planning from an existing pinned digest.

This is an editorial review of a fixed native receipt. It is never a canonical
market verdict. No grant, journal write, change of status or network request.
"""
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
import secrets
import time

from . import claims, decision, dossier, economics, product, report_quality
from . import secure_io as sio
from .models import fingerprint
from .market_research import admission
from .adaptive import require

VERSION = 'planning-review/1'
ROLES = ('direct', 'substitute', 'adjacent', 'unrelated_evidenced',
         'related_use_unverified', 'uncertain')
FIELDS = ('listing_id','receipt_sha256','description_sha256')
EXPERIENCE = 'public_review_text'


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2).encode()+b'\n'


def reference_index(receipt, rows):
    """Only admitted page descriptions and selected full text are admissible inputs."""
    native = receipt['native_page_analysis']
    queue = native['worklist']
    reg = {v['listing_id']:v for v in receipt['registry']}
    observed = native['complete_observations']
    raw = {v['evidence_id']:v for v in observed}
    require(len(raw)==len(observed), 'duplicate observation identity')
    pages = {}
    uses=native.get('use_comparison')
    if uses is None:
        uses=[{k:x[k] for k in ('listing_id','receipt_sha256','description_sha256',
              'application','application_reason','use_spans','operator_status','direct_claim_permitted','semantic_verified') if k in x}
              for x in queue['rows'] if x['status']=='page_read']
    for use in uses:
        lid = use['listing_id']
        row = reg[lid]
        profile = row['profile']
        require(lid not in pages and use['application'] in ROLES and
                use['description_sha256']==fingerprint(profile['description']),
                'profile or description drift')
        pages[lid] = dict(use, package=row['package'], store=row['provider'],
                          profile=profile, url=row['url'])
    require(len(pages)==queue['coverage']['read'], 'incomplete profile denominator')
    index = {}
    authority = receipt['competition_landscape']['evidence_authority']['accepted']
    for r in rows:
        eid = r['evidence_id']
        lid = r['listing_id']
        require(eid not in index and eid in raw and lid in pages and
                pages[lid]['application']!='unrelated_evidenced' and
                r['representation']==EXPERIENCE and r['kind']=='review' and
                authority[eid]['purpose']==EXPERIENCE and authority[eid]['listing_id']==lid and
                all(raw[eid].get(k)==r.get(k) for k in
                    ('listing_id','attempt_id','receipt_sha256','text','source','url','stars')),
                'unbound experience')
        index[eid] = r
    return pages, index


def projection(receipt, pages, index):
    nat = receipt['native_page_analysis']
    work = nat['worklist']
    original = nat['complete_observations']
    reviews = list(index.values())
    queries = []
    for r in receipt['receipts']:
        t = r['task']
        if t['stage']=='discovery':
            queries.append(dict(source=t['provider'],query=t['query'],page=t['page'],
                                status=r['status'], attempt=r['attempt_id'],
                                count=r.get('returned_cards'),added=r.get('new_listings')))
    def group(items):
        return dict(n=len(items),distinct=len({r['text'] for r in items}),
                    listings=len({r['listing_id'] for r in items}),
                    packages=len({r['scope'] for r in items}),
                    stars=dict(Counter(str(r.get('stars') or 'unknown') for r in items)),
                    source=dict(Counter(r['source'] for r in items)),
                    dated=sum(bool(r.get('published_at')) for r in items),
                    known_version=sum(bool(r.get('version')) for r in items))
    def split(items):
        return {role:group([x for x in items if pages[x['listing_id']]['application']==role])
                for role in ROLES}
    direct = [x for x in reviews if pages[x['listing_id']]['application']=='direct']
    by_listing = Counter(x['listing_id'] for x in direct)
    by_package = Counter(x['scope'] for x in direct)
    return dict(coverage=work['coverage'], totals=nat['counts'],
                sources=dict(Counter(p['store'] for p in pages.values())),
                listing_roles=dict(Counter(p['application'] for p in pages.values())),
                reviews={k:v for k,v in work['reviews'].items() if isinstance(v,(int,str,bool))},
                stages=receipt['stage_attempts'],attempts=len(receipt['receipts']),
                queries=queries,full=group(original),selected=group(reviews),
                by_role=split(reviews),full_by_role=split(original),
                largest_listing=by_listing.most_common(1),largest_package=by_package.most_common(1),
                direct_listing_counts=dict(by_listing),direct_package_counts=dict(by_package),
                active_packages=len({v['package'] for v in work['rows']}))


def compare_pages(pages, plan):
    """Separate analyst-coded publisher statements from verified matrix cells."""
    direct = {k for k,v in pages.items() if v['application']=='direct'}
    axes = dossier._texts(plan['axes'], 'comparison axes', 1, 12)
    require(len(set(axes))==len(axes), 'duplicate comparison axis')
    counts = Counter()
    packages = defaultdict(set)
    cells = {}
    for c in plan['cells']:
        lid, axis = c['listing_id'],c['axis']
        require(lid in direct and axis in axes and (lid,axis) not in cells,
                'out of scope or duplicate publisher code')
        page = pages[lid]
        require(all(page[k]==c[k] for k in FIELDS) and c['version']==page['profile'].get('version')
                and c['url']==page['url'], 'publisher locator drift')
        start, end, quote = c['start'],c['end'],c['quote']
        text = page['profile']['description']
        if quote is None:
            require(start is None and end is None, 'invalid unknown')
        else:
            require(type(start) is int and type(end) is int and 0<=start<end<=len(text)
                    and text[start:end]==quote and bool(quote.strip()), 'invalid exact span')
            counts[axis]+=1
            packages[axis].add(page['package'])
        cells[lid,axis] = dict({k:c[k] for k in (*FIELDS,'axis','start','end','quote','version','url')},
                               status='publisher_claim' if quote else 'unknown',verified=False)
    require(len(cells)==len(direct)*len(axes), 'incomplete comparison')
    seen=set()
    cards=[]
    for card in plan['rivals']:
        refs = dossier._ids(card['listings'],'comparison pages',direct,1)
        require(not seen.intersection(refs) and len({pages[l]['package'] for l in refs})==1,
                'cross-package comparison')
        seen.update(refs)
        cards.append(dict(dossier._required_fields(card,('name','advantage','test'),'rival'),
                          listings=refs, package=pages[refs[0]]['package'],
                          reviews=dossier._ids(card['reviews'],'card experience')))
    require(seen==direct and len({c['package'] for c in cards})==len(cards),
            'direct listing coverage mismatch')
    return dict(axes=axes, cells=list(cells.values()), cards=cards,
                aggregates=[dict(axis=a,claims=counts[a],unknown=len(direct)-counts[a],
                                 packages=len(packages[a])) for a in axes],
                packages=len(cards), listings=len(direct),positive=sum(counts.values()),
                unknown=len(cells)-sum(counts.values()))


def review_topics(plan, index, pages):
    """Count only explicit citations. No word-hit substitutions or author counts."""
    topics, used, ids = [],set(),set()
    for item in dossier._list(plan['topics'],'topics',1):
        key = dossier._item_id(item['id'],'topic',ids)
        support=dossier._ids(item['support'],key,index.keys(),1)
        counter=dossier._ids(item['counter'],key,index.keys())
        require(not set(support).intersection(counter),'overlapping topic sources')
        require(item['type'] in ('request','strength','pain','mixed'),'invalid topic type')
        lead=item['example']
        require(lead in support and item['excerpt'].strip() and
                item['excerpt'] in index[lead]['text'], 'unbound review excerpt')
        used.update(support+counter)
        lids=[index[x]['listing_id'] for x in support]
        counts=Counter(pages[x]['package'] for x in lids)
        roles=Counter(pages[x]['application'] for x in lids)
        topics.append(dict(dossier._required_fields(item,('label','meaning','limit'),'topic'),
                           id=key, type=item['type'],support=support,counter=counter,
                           example=lead,excerpt=item['excerpt'],count=len(support),
                           packages=len(counts),listings=len(set(lids)),roles=dict(roles),
                           outside_top_package=len(lids)-max(counts.values()),
                           independent_people=None,independent_products=None,
                           current_state=None,prevalence=None,job='general'))
    require(len({index[eid]['text'] for eid in used})==len(used),'avoid repeated text in coding')
    require(any(x['type']=='request' for x in topics),'no reviewed requests')
    return topics,used


def make_proposal(plan, receipt, pages, index, topics):
    unified='interpretation' in plan
    # The generic dossier limits author-supplied ID arrays. These IDs are computed
    # from the complete admitted index, never sampled or supplied as free text.
    spec=dict(plan,features=[dict(v,evidence_ids=[]) for v in plan['features']]) if unified else plan
    features, ids=dossier._check_features(spec, set(index))
    by_id={x['id']:x for x in topics}
    links={}
    for f, raw in zip(features,plan['features']):
        require(f['basis']=='hypothesis' and f['phase'] in ('validate','later'),
                'planning cannot authorize delivery')
        ts=dossier._ids(raw['topics'],'topic link',by_id.keys(),1)
        if unified:f['evidence_ids']=raw['evidence_ids']
        require(set(f['evidence_ids'])=={e for t in ts for e in by_id[t]['support']},
                'feature reference drift')
        require(raw['priority'] in ('P0','P1','P2'), 'priority')
        f.update(priority=raw['priority'],topics=ts,screen=dossier._text(raw['screen'],'screen'),
                 counter_evidence_ids=sorted({e for t in ts for e in by_id[t]['counter']}-
                                             set(f['evidence_ids'])))
        links[f['id']]=f['phase']
    flows=dossier._check_flows(plan,ids)
    eng=dossier._check_engineering(plan,ids)
    validations, vids=dossier._check_validation(plan,ids,set())
    roadmap=dossier._check_delivery_plan(plan,ids,vids,links)
    for block in [flows,eng['architecture'],validations,roadmap]:
        require(ids=={fid for t in block for fid in t['feature_ids']},'incomplete feature links')
    profile=receipt['scope']['kind']
    report=dict(title=receipt['scope']['idea'],features=features,profile=profile,
                validation_plan=validations)
    claims.validate_report(report,receipt['scope'],index)
    measures=[dict(kind='observable',target='feature_acceptance',target_id=f['id'],
                   index=i,method=t['when'],population=t['given'],expected=t['then'])
              for f in features for i,t in enumerate(f['acceptance'])]
    for v in validations:
        for key in ('success','stop'):
            measures.append(dict(kind='observable',target='validation_'+key,target_id=v['id'],
                          method=v['method'],population=v['hypothesis'],expected=v[key]))
    quality=report_quality.validate_plan(dict(schema_version=1,measurements=measures),report)
    require(not quality['overlapping_validation_ids'],'success and stop overlap')
    fixtures=[]
    for f in plan.get('fixtures',[]):
        require(f['feature_id'] in ids and f['acceptance_id']==f['feature_id']+':A1',
                'unbound timeline')
        fixtures.append(decision.timeline_fixture(f))
    suggestions=[]
    for h in plan['ai']:
        require(h['feature'] in ids,'unlinked AI experiment')
        suggestions.append(dict(dossier._required_fields(h,('name','logic','risk','test','feature'),'idea'),
                                basis='hypothesis',observed=False))
        if unified:suggestions[-1]['topics']=dossier._ids(h['topics'],'AI topics',by_id.keys(),1)
    require((suggestions or unified) and roadmap, 'incomplete planning packet')
    return features,flows,eng,validations,roadmap,quality,fixtures,suggestions


def _build(receipt, plan, gate, previous=None):
    """Assemble a conservative companion to the original 14-node decision graph."""
    require(gate['receipt_sha256']==receipt['receipt_sha256'] and
            gate['checkpoint_sha256']==receipt['checkpoint_sha256'] and
            plan['binding']==bind(receipt), 'stale receipt')
    pages,index=reference_index(receipt,receipt['coverage']['rows'])
    plan_sha=fingerprint(plan)
    unified='interpretation' in plan
    if unified:
        from copy import deepcopy
        from . import evidence_plan as ep, reach, competition_model as cm
        require(plan.get('reviewed_sha256')==ep.review_digest(plan),'evidence or design changed: review required')
        plan=deepcopy(plan)
        interpret=plan['interpretation']
        pages,comparison,coded=cm.interpret(pages,index,interpret,receipt['scope'])
        require(plan.get('history_binding')==(previous or {}).get('binding'),'historical evidence drift')
        scale=reach.measure(pages,(previous or {}).get('listings'))
        scale['history_binding']=plan.get('history_binding')
        topics,paths=ep.compile_topics(plan,coded,index,comparison)
        used=set(index)
        plan['novelty']=[lid for lid,x in scale['listings'].items() if x['new_listing']]
        plan['notes']=[]
    else:
        comparison=compare_pages(pages,plan)
        require(all(k in pages for k in plan['novelty']), 'unbound novelty example')
        topics,used=review_topics(plan,index,pages)
    stats=projection(receipt,pages,index)
    for card in comparison['cards']:
        for eid in card['reviews']:
            require(index[eid]['listing_id'] in card['listings'],'cross-listing review')
            used.add(eid)
    features,flows,eng,checks,roadmap,quality,fixtures,ideas=make_proposal(
        plan,receipt,pages,index,topics)
    labels={k:dict(score=None,rationale=dossier._text(plan['barriers'][k],k))
            for k in product.COMPETITION_WEIGHTS}
    pressure=product.competition_score(dict(schema_version=1,criteria=labels))
    # Hypothetical prices only. Never use installs or review counts as customers.
    costs=plan['economics']
    if unified and costs.get('basis')=='unknown':
        model=dict(basis='unknown',reason=dossier._text(costs['reason'],'economic uncertainty'),scenarios=[])
    else:
        require(costs.get('basis')=='hypothesis' and len(costs['scenarios'])>=3,
                'need three labelled assumptions')
        require(costs['currency']=='TOMAN' and
                all(len({x[k] for x in costs['scenarios']})==1 for k in
                    ('price','payment_fee_bps','cac_per_new','fixed_monthly')),
                'use one stated price, currency and acquisition base')
        model=economics.scenario_model(costs)
        for row in model['scenarios']:
            margin=row['unit_contribution_before_cac']*10000-row['churn_bps']*row['cac_per_new']
            row['replacement_break_even']=(row['fixed_monthly']*10000+margin-1)//margin if margin>0 else None
    editorial=plan['brief']
    require(editorial['recommendation'] in ('VALIDATE','HOLD','PIVOT'),'no build authority')
    notes=[]
    for a in plan['notes']:
        require(a['listing_id'] in pages,'unknown page')
        pg=pages[a['listing_id']]
        body=pg['profile']['description']
        start,end=a['span']
        require(all(a[k]==pg[k] for k in FIELDS) and a['version']==pg['profile'].get('version')
                and type(start) is int and type(end) is int and 0<=start<end<=len(body)
                and body[start:end]==a['quote'] and a['quote'].strip(),'unbound page note')
        notes.append(dict(listing_id=a['listing_id'],quote=a['quote'],span=a['span'],
                          reading=dossier._text(a['reading'],'reading'),kind='analyst_reading'))
    links=sorted(used)
    require(len({index[k]['text']for k in links})==len(links),'same quote repeated')
    require(len({k[-12:] for k in links})==len(links),'ambiguous short evidence key')
    ledger={eid:{k:index[eid].get(k) for k in (
        'evidence_id','listing_id','url','attempt_id','receipt_sha256','text','text_sha256',
        'source','stars','source_date_raw','published_at','observed_at','structural_path','version',
        'listing_version','representation','application_screen')} |
        {'code':'ش'+f'{i:02d}'.translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹'))}
        for i,eid in enumerate(links,1)}
    nodes=dict(scope=receipt['scope'],
        evidence=dict(pages=pages,experience=ledger,accepted_sha256=receipt['coverage']['evidence_sha256'],
                      representation=report_quality.representation(list(index.values())),
                      coded_texts=len(used),independent_authors=None),
        research=dict(stats=stats,topics=topics,analysis_admission=gate['analysis_admission'],
                      status=receipt['status'],reason=receipt['stop_reason'],gate=gate['gate_status']),
        competition=dict(publisher=comparison,notes=notes,pressure=pressure,
                         official=receipt['decision_matrix'],novelty=plan['novelty']),
        opportunity=dict(brief=editorial,ideas=ideas,positioning=plan['positioning']),
        features=dict(items=features,non_goals=plan['non_goals']),
        ux=flows,engineering=eng,economics=dict(scenarios=model,commercial=plan['commercial']),
        acceptance=dict(validation=checks,plans=quality,timelines=fixtures),
        roadmap=roadmap,
        review=dict(human_semantic_acceptance=None,market_size=None,independent_research=False,
                    quality=plan['limitations'],market_approval=False),
        prd=dict(stage='prototype_review',committed_mvp=[],implementation_authorized=False,
                 principle='hypothesis_only',version=VERSION),
        rendered=dict(locale='fa',visibility='private'))
    if unified:
        for eid,x in ledger.items():x.update(code=coded[eid]['code'],interpretation=coded[eid])
        nodes['evidence'].update(audit=ep.audit(receipt,index,pages),source_sha256=plan_sha)
        nodes['competition']['reach']=scale
        focus=interpret.get('focus',{})
        require(set(focus.get('highlights',[]))<=set(comparison['axes']) and set(focus.get('listings',[]))<=set(pages) and
                set(focus.get('reviews',[]))<={r['code'] for r in coded.values()},
                'unbound editorial examples')
        nodes['competition']['focus']=focus
        nodes['research'].update(signals=paths,vocabulary=interpret['vocabulary'],classes=interpret['classes'],
                                 routes=interpret['routes'],baseline=interpret.get('baseline'))
        nodes['review']['mode']='all_listings_contextual'
        ep.dependencies(nodes,plan)
    packet=dict(schema_version=VERSION,sections=nodes,bindings=decision.section_hashes(nodes),
                input_binding=plan['binding'],proposal_sha256=plan_sha,
                outcome='advisory_only',official_gate_changed=False,
                implementation_authorized=False,external_calls_authorized=False,
                public_release_authorized=False,scheduler_authorized=False)
    return dict(packet,model_sha256=report_quality.report_hash(packet))


def sheet(names, records):
    stream=io.StringIO(newline='')
    out=csv.writer(stream)
    out.writerow(names)
    for line in records:
        def val(x):
            s=' | '.join(map(str,x)) if isinstance(x,list) else '' if x is None else str(x)
            return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s
        out.writerow([val(x) for x in line])
    return stream.getvalue().encode('utf-8-sig')


def tables(d):
    s=d['sections']
    items=s['features']['items']
    def refs(values, fid):
        return [x['id'] for x in values if fid in x['feature_ids']]
    result={}
    experiences=s['evidence']['experience']
    result['features.csv']=sheet(
        'id name priority phase owner basis dependencies topics evidence counter screen flows decisions validations roadmap acceptance'.split(),
        [(v['id'],v['name'],v['priority'],v['phase'],v['owner'],v['basis'],v['dependencies'],
          v['topics'],v['evidence_ids'],v['counter_evidence_ids'],v['screen'],
          *[refs(x,v['id']) for x in (s['ux'],s['engineering']['architecture'],
                                    s['acceptance']['validation'],s['roadmap'])],
          [a['then'] for a in v['acceptance']]) for v in items])
    # These are navigational links, not evidence of feature availability.
    def crosswalk():
        by_listing=defaultdict(list)
        for k,e in experiences.items():by_listing[e['listing_id']].append(k)
        for c in s['competition']['publisher']['cells']:
            listing=c['listing_id']
            evidence=by_listing[listing]
            yield dict(c, experience_same_page_only=evidence,official_verified=None)
    for name,columns,records in [
        ('comparison','listing_id axis status quote start end version url description_sha256 receipt_sha256 verified experience_same_page_only official_verified',
         crosswalk()),
        ('needs','id type label excerpt example count listings packages outside_top_package support counter meaning limit independent_people current_state prevalence',
         s['research']['topics']),
        ('ai-ideas','name feature logic risk test basis observed',s['opportunity']['ideas']),
        ('sources','code evidence_id listing_id source source_date_raw stars version listing_version observed_at url receipt_sha256 attempt_id text_sha256 text',
         s['evidence']['experience'].values())]:
        result[name+'.csv']=sheet(columns.split(),([r[k] for k in columns.split()] for r in records))
    return result


def bind(receipt):
    return dict(receipt_sha256=receipt['receipt_sha256'],checkpoint_sha256=receipt['checkpoint_sha256'],
                scope_sha256=fingerprint(receipt['scope']),
                evidence_sha256=receipt['coverage']['evidence_sha256'])


def run(args, load):
    from .report_pages import assets, layout, html, print_document
    t=time.perf_counter()
    cpu=time.process_time()
    dst=sio.checked(args.output_dir)
    require(not dst.exists(),'choose a new private directory')
    r=load(args.receipt)
    require(r['receipt_sha256']==args.expect_receipt and
            'native_page_analysis' in r and r['scope']['mode']=='feasibility' and
            r['status'] in ('draft_paused','awaiting_user','completed','partial','stopped','narrowed_paused'),
            'requires a fixed native feasibility receipt')
    binding=bind(r)
    require(bool(getattr(args,'history_receipt',None))==bool(getattr(args,'expect_history',None)) and
            not (args.prepare and getattr(args,'history_receipt',None)),'history needs exact plan and pinned receipt pair')
    plan=load(args.plan) if args.plan else None
    if plan is not None:
        require(('interpretation' in plan)!=getattr(args,'legacy_planning',False),
                'requires integrated host interpretation or explicit historical replay')
        require(plan['schema_version']==VERSION and plan['binding']==binding,
                'stale planning proposal')
    scope=r['scope']
    rows=r['coverage']['rows']
    if args.intake:
        cfg=load(args.intake)['intake']
        require(all(scope[k]==cfg[k] for k in ('idea','audience','market','kind','mode','dataset','platform')),
                'intake drift')
    before=time.perf_counter()
    gate=admission(r,rows,scope['market'],scope['dataset'],scope['mode'])
    admitted=time.perf_counter()
    admitted_cpu=time.process_time()-cpu
    if args.prepare:
        pages,index=reference_index(r,rows)
        payload={'authoring-input.json':encoded(dict(schema_version=VERSION,
            binding=binding,scope=scope,stats=projection(r,pages,index),pages=pages,
            selected=index,worklist=r['native_page_analysis']['worklist']['rows'],
            capture_only=True,usage='private authoring only',implementation_authorized=False))}
        from .competition_model import skeleton
        payload['interpretation-template.json']=encoded(skeleton(scope,pages,index))
        outcome='inputs_only'
        model_hash=None
    else:
        require(plan is not None,'missing proposal')
        previous=None
        if getattr(args,'history_receipt',None):
            from . import reach
            past=load(args.history_receipt)
            require('interpretation' in plan and bind(past)==plan['history_binding'] and
                    past['scope']==scope and past['receipt_sha256']!=binding['receipt_sha256']
                    and past['receipt_sha256']==args.expect_history,'invalid history')
            pastrows=past['coverage']['rows']
            admission(past,pastrows,scope['market'],scope['dataset'],scope['mode'])
            previous=dict(binding=bind(past),listings=reach.measure(reference_index(past,pastrows)[0])['listings'])
        d=_build(r,plan,gate,previous)
        files=assets(args.font_regular,args.font_bold,args.mascot)
        if 'interpretation' in plan:
            from .study_plan import project
            from .delivery_report import evidence_ledger
            from .decision_book import compile_book
            ledger=evidence_ledger(r,getattr(args,'diagnostics',None))
            reading=project(r,plan,d)
            book,book_index,brief=compile_book(r,reading,ledger,files)
        else:
            book=layout(d)
        rendered=html(book,files)
        summary=d['sections']['opportunity']['brief']
        message='\n\n'.join((summary['title'],summary['idea'],summary['summary'],
                              summary['edge'],summary['doubt'],summary['pressure'],
                              summary['question'],summary['decision'],
                              'این پیشنهاد خصوصی است و مجوز ساخت یا ادامهٔ پژوهش نیست.'))+'\n'
        payload=dict(tables(d),**{'planning-review.json':encoded(d),
                                 'executive.fa.txt':message.encode(),
                                 'Discovery-PRD.fa.html':rendered.encode()})
        if 'interpretation' in plan:
            from .evidence_tables import export
            payload.update(export(d))
            payload.update({'decision-index.json':encoded(book_index),'ledger.json':encoded(ledger),
                            'brief.fa.txt':brief.encode('utf-8'),'executive.fa.txt':brief.encode('utf-8')})
        model_hash=d['model_sha256']
        outcome=d['outcome']
    compiled=time.perf_counter()
    if args.pdf:
        require(not args.prepare,'prepare has no report')
        payload['Discovery-PRD.fa.pdf']=print_document(book,files)
    printed=time.perf_counter()
    stage=dst.parent/('.phase-'+secrets.token_hex(12))
    sio.mkdir(stage,exclusive=True)
    try:
        manifest=dict(schema_version=VERSION,binding=binding,model_sha256=model_hash,
                      admission_sha256=fingerprint(gate),
                      outcome=outcome,official_status=r['status'],gate=gate['gate_status'],
                      authority=gate['analysis_admission'],implementation_authorized=False,
                      files={k:dict(bytes=len(v),sha256=hashlib.sha256(v).hexdigest())
                             for k,v in payload.items()})
        for name, data in payload.items():
            sio.publish(stage/name,data)
        sio.publish(stage/'manifest.json',encoded(manifest))
        sio.move_bundle(stage,dst)
    except BaseException:
        if stage.exists():
            sio.discard(stage)
        raise
    return dict(manifest,seconds=dict(read=before-t,admit=admitted-before,
                input_cpu=admitted_cpu,cpu=time.process_time()-cpu,compile_html=compiled-admitted,pdf=printed-compiled,total=time.perf_counter()-t))

