"""Admission for private canonical documents. Never infer consent or human review from a hash."""
from datetime import datetime,timezone,timedelta
from copy import deepcopy
from .models import fingerprint

def require(ok, message):
    if not ok:
        raise ValueError('claim contract: '+message)

def as_time(value):
    v=datetime.fromisoformat(value.replace('Z','+00:00'))
    if v.tzinfo is None:
        raise ValueError('timezone required')
    return v.astimezone(timezone.utc)

def conflict(row, t, entry, scope, finished):
    try:
        observed=as_time(row['observed_at'])
        end=as_time(finished)
        # Historical fixture dates may precede ingest. No forward observations.
        if observed>end or end>datetime.now(timezone.utc)+timedelta(seconds=10):
            return 'future_observation'
        if end-observed>timedelta(days=1095 if scope['dataset']=='synthetic' else 180):
            return 'historical_context_only'
    except (AttributeError,KeyError,ValueError,TypeError,OverflowError):
        return 'unverifiable_observation_time'
    permitted={'listing_id':t.get('listing_id'),'provider':entry.get('provider'),
               'target_provider':entry.get('provider'),'store':entry.get('provider'),
               'target_package':t.get('package'),'target_job_sha256':t.get('target_job_sha256'),
               'job_id':t.get('target_job_id'),'purpose':t.get('purpose'),
               'target_profile_version':(entry.get('profile') or {}).get('version'),
               'task_id':t.get('id'),'route_receipt_key':t.get('id')}
    if any(k in row and row[k]!=v for k,v in permitted.items()):
        return 'contradictory_provenance_fields'
    if row.get('published_at'):
        try:
            if datetime.fromisoformat(row['published_at'].replace('Z','+00:00')).date()>observed.date():
                return 'future_publication'
        except (ValueError,TypeError,AttributeError):
            # Unparseable original publication metadata is handled by review QA.
            pass
    if t['provider']=='host' and row.get('representation')=='derived_summary':
        return 'derived_context_only'
    if t['stage'] in ('host_critical','host_counter','profile','exploration','host_profile','host_review'):
        version=(entry.get('profile') or {}).get('version')
        if not isinstance(version,str) or version.strip().casefold() in ('','unknown','n/a','none','null'):
            return 'version_unknown'
    if t['provider']=='host' and t['stage']!='host_identity' and row['kind']!=('review' if t['stage']=='host_review' else 'feature'):
        return 'wrong_evidence_kind'
    return None

def topic_sources(receipt,topic,idx):
    if receipt['schema_version']!='market-research-1.10-v1':
        raise ValueError('historical topics are archive only')
    ledger=receipt['competition_landscape']['evidence_authority']['accepted']
    jobs={j['id']:j for j in receipt['critical_jobs']}
    job=jobs.get(topic['job'])
    links=[]
    for name,role in (('evidence_ids','support'),('counter_evidence_ids','counter')):
        for eid in topic.get(name,[]):
            b=ledger.get(eid)
            if b and b['purpose']=='public_review_text':
                require(topic['job']=='general' and topic['type'] in ('pain','strength','feature_request','mixed','hypothesis'),
                        'public page text supports general experience only')
                job={'id':'general','purpose':'needs_and_experience'}
            require(job is not None and b is not None and b['purpose']!='identity','unregistered job or non-admitted witness')
            if b['purpose'] in ('listing_description','capability'):
                from .scope_relevance import publisher_witness
                require(publisher_witness(receipt,b,idx[eid],job),
                        'publisher operation does not establish this operator and job')
            if b['purpose']=='review':
                require(b['target_job_id']==job['id'] and b['target_job_sha256']==fingerprint(job),'wrong scoped review job')
            if b['purpose'] in ('counter','capability'):
                require(b['target_job_id']==job['id'] and b['target_job_sha256']==fingerprint(job),'wrong job')
                require((role=='counter')==(b['purpose']=='counter'),'counter/support drift')
            row=idx[eid]
            from .semantics import assess
            links.append({**assess(row,topic,role),'id':eid,'role':role,'listing':b['listing_id'],'source':row['source'],
                          'url':row['url'],'observed_at':row['observed_at'],'stars':row.get('stars'),
                          'class':'user_observation' if row['kind']=='review' else 'publisher_declaration',
                          'semantic_status':'requires_review','excerpt':row['text'][:220],
                          'purpose':b['purpose'],'version':b['version'],'attempt_id':b['attempt_id'],
                          **({'listing_version':b['listing_version']} if b['purpose'] in ('review','public_review_text') else {}),
                          **({'structural_path':b['structural_path'],'wire_sha256':b['wire_sha256'],
                              'resolution':None,'trend':None,'independent_author':None} if b['purpose']=='public_review_text' else {}),
                          'receipt_sha256':b['receipt_sha256'],'job_sha256':fingerprint(job),
                          'scope_sha256':fingerprint(receipt['scope']),
                          'record_sha256':fingerprint(row)})
    return links

def validate_report(report,scope,index):
    if scope['mode'] in ('feasibility','refresh'):
        require(report.get('title')==scope.get('idea') and bool(scope.get('idea')), 'dossier and research idea differ')
    require(scope['kind'] in ('mixed','both','unspecified',None) or scope['kind']==report.get('profile'), 'product kind drift')
    from .public_page import PURPOSE
    def based_on_text(obj):
        return any(index.get(k,{}).get('representation')==PURPOSE for k in obj.get('evidence_ids',[]))
    for f in report.get('features',[]):
        if based_on_text(f):
            require(f['basis']=='hypothesis' and f['phase']!='mvp','text alone does not validate a feature')
    for action in report.get('competitive_actions',[]):
        if based_on_text(action):
            require(action['confidence']=='unknown','public text does not establish current competitor behavior')
    def references(node):
        if isinstance(node,dict):
            for name,child in node.items():
                if name in ('evidence_ids','counter_evidence_ids'):
                    require(isinstance(child,list) and all(i in index for i in child), 'unknown product claim witness')
                elif name=='evidence_id':
                    require(child in index, 'unknown product witness')
                else:
                    references(child)
        elif isinstance(node,list):
            for child in node:
                references(child)
    for name in ('decision_brief','competitive_actions','features','innovation_portfolio','risks'):
        references(report.get(name))

def validate_analysis(receipt,rows,analysis):
    from .market_research import analyze
    require(isinstance(analysis.get('proposal'),dict),'original proposal missing')
    expected=analyze(receipt,rows,analysis['proposal'])
    require(analysis==expected,'topic or evidence projection drift')

def replay(decision):
    from .decision import build
    bundle=decision.get('private_inputs')
    require(isinstance(bundle,dict) and set(bundle)=={'report','rows','spec','adaptive','previous'},
            'original records required for claim verification')
    require(build(**deepcopy(bundle))==decision,'non-reproducible market, claim or decision model')

