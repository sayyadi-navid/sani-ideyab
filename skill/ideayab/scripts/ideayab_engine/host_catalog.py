"""Typed host catalog and source adapters. Host observations are attestations."""
from .review_contract import loads as strict_json
from copy import deepcopy
from urllib.parse import urlsplit
import re,json
from .models import fingerprint
from .execution import require
from .credibility import public_url
from . import competitors, discovery_frontier as df
from .claims import as_time

def configure(cfg,p):
    src=cfg.get('host_source')
    if p['native']:
        require(src is None,'host source cannot replace a direct store')
        return
    require(isinstance(src,dict),'host-only route needs an explicit approved host_source')
    platform=p['scope']['platform']
    market=p['scope']['market']
    if src.get('adapter')=='appstore':
        require(set(src)=={'adapter','limit'} and type(src['limit']) is int and 1<=src['limit']<=20
                and platform=='ios' and market!='IR' and re.fullmatch('[A-Z]{2}',market or ''),
                'appstore requires an exact iOS storefront and a bounded limit')
        p['host_source']={**src,'origin':'https://apps.apple.com','store':'apple.'+market.lower(),'country':market.lower()}
    else:
        require(set(src)=={'adapter','origin'} and src['adapter']=='host' and public_url(src['origin']),
                'explicit public catalog origin required')
        domain=urlsplit(src['origin']).hostname
        require(src['origin']=='https://'+domain and
                re.fullmatch(r'(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}',domain)
                and not any(domain==x or domain.endswith('.'+x) for x in
                            ('cafebazaar.ir','myket.ir','localhost','local','internal','apps.apple.com','itunes.apple.com')),
                'unapproved host catalog')
        p['host_source']={**src,'store':'catalog.'+domain}

def locator(store,pkg):
    if not isinstance(store,str) or not competitors.PACKAGE.fullmatch(pkg or ''):return None
    if store.startswith('catalog.'):
        return 'https://'+store[8:]+'/app/'+pkg
    if re.fullmatch(r'apple\.[a-z]{2}',store) and re.fullmatch(r'ios\.id[1-9][0-9]{0,19}',pkg):
        return 'https://apps.apple.com/'+store[6:]+'/app/'+pkg[4:]

def exact(store,pkg,url):
    return bool(public_url(url) and locator(store,pkg)==url)

def register(s,t,cards,observed,rec):
    src=s['plan']['host_source']
    store=src['store'];scope=s['plan']['scope']
    require(isinstance(cards,list) and len(cards)<=t['limit'],'catalog cardinality')
    seen=set()
    for i,card in enumerate(cards):
        require(isinstance(card,dict) and set(card)=={'url','name','package'} and
                type(card['name']) is str and 0<len(card['name'].strip())<=240 and exact(store,card['package'],card['url'])
                and card['package'] not in seen,'invalid or duplicate listing locator')
        pkg=card['package'];seen.add(pkg);lid=store+':'+pkg
        e=s['registry'].setdefault(lid,dict(listing_id=lid,provider=store,package=pkg,url=card['url'],
               platform=scope['platform'],market=scope['market'],observations=[],profile=None,pdp_validation=None))
        e['observations'].append(dict(task_id=t['id'],query=t.get('query'),family=t['family'],parent=None,
                                     rank=i+1,observed_at=observed,card=deepcopy(card)))
    summary=df.register(s['research110']['frontier'],store,cards,t,observed_at=observed)
    rec.update(returned_cards=len(cards),new_listing_ids=summary['new_ids'],new_listings=len(summary['new_ids']),
               cards_sha256=fingerprint(cards))

def apple(s,t,result,observed,rec):
    if result.status!='ok':return
    doc=strict_json(result.body)
    items=doc['results']
    require(type(items) is list and len(items)<=t['limit'] and doc.get('resultCount')==len(items),'catalog size mismatch')
    cards=[]
    for item in items:
        require(isinstance(item,dict) and type(item.get('trackId')) is int and item['trackId']>0,'invalid app identity')
        pkg='ios.id'+str(item['trackId']);link=item['trackViewUrl']
        url=locator(t['store'],pkg)
        require(public_url(link) and urlsplit(link).hostname=='apps.apple.com'
                and re.fullmatch('/'+t['country']+'/app/(?:[^/]+/)?id'+str(item['trackId']),urlsplit(link).path),
                'wrong storefront or app identity')
        cards.append(dict(package=pkg,url=url,name=item['trackName']))
    register(s,t,cards,observed,rec)


def _structural(profile):
    desc=competitors.normalize(profile['description'])
    name=competitors.normalize(profile['name'])
    return (len(name)>=2 and name not in {'unknown','untitled','null','test','بدون نام'}
            and len(desc)>=24 and desc!=name and len(set(desc.split()))>=5
            and not re.search(r'\b(lorem ipsum|placeholder|page not found|coming soon|under construction|empty shell|template only|صفحه یافت نشد|به زودی|در حال ساخت)\b',desc))

def _identity(profile, task, source_receipt):
    return dict(fields={k:profile[k] for k in ('name','package','url','version','observed_at')},
        task_id=task['id'],source_receipt_sha256=fingerprint(source_receipt),listing_id=task['listing_id'],
        description_sha256=fingerprint(competitors.normalize(profile['description'])),
        structural=bool(_structural(profile)),product_independence=None)

def _distinct(group):
    # Names and source receipts are independent gates. A different path alone
    # does not rehabilitate a templated or empty response.
    return (len(group)>1 and all(g and g['structural'] for g in group)
            and all(len({g[k] for g in group})==len(group) for k in ('listing_id','task_id','source_receipt_sha256'))
            and len({competitors.normalize(g['fields']['name']) for g in group})==len(group)
            and len({g['fields']['url'] for g in group})==len(group))

def audit_profiles(entries,receipts):
    """Reconstruct independently bound host metadata; never count repeated copy."""
    latest={};groups={}
    for r in receipts:
        t=r['task']
        if t['stage']!='host_profile' or r['status']!='ok':continue
        p=r['host_payload']['profile']
        from .listing_admission import bind_profile
        require(set(p)=={'url','name','package','version','description','observed_at'},'invalid stored profile shape')
        bind_profile(t['store'],t['package'],t['target_url'],t['listing_id'],p)
        require(p['package']==t['package'] and p['url']==t['target_url'] and
                exact(t['store'],p['package'],p['url']) and p['version'].strip().lower() not in ('','none','unknown','n/a','null')
                and as_time(r['started_at'])<=as_time(p['observed_at'])<=as_time(r['finished_at']),
                'profile source binding drift')
        latest[t['listing_id']]=(_identity(p,t,r['source_receipt']),p)
    for meta,p in latest.values():groups.setdefault(meta['description_sha256'],[]).append(meta)
    catalog={e['listing_id']:e for e in entries}
    for lid,(meta,p) in latest.items():
        e=catalog[lid];group=groups[meta['description_sha256']]
        require(e.get('catalog_identity')==meta and e['profile_receipt_id']==meta['task_id']
                and e['url']==p['url'] and e['package']==p['package'],'catalog identity drift')
        if e.get('profile'):
            if len(group)>1 or e.get('identity_only'):
                require(_distinct(group) and e.get('identity_only') is True and e['profile']==meta['fields']
                        and not e['assessment']['usable_evidence'] and e['assessment']['classification']=='uncertain',
                        'shared description cannot attest relevance')
            else:require(e['profile']==p and meta['structural'],'profile content drift')
    for e in entries:
        if e.get('identity_only') or e.get('catalog_identity'):
            require(e['listing_id'] in latest,'orphan identity')

def bound_observation(rec,row,entry):
    """Independent public observations need a retained, granted source payload.
    Never fill a missing product, profile or job from a search reservation.
    """
    from evidence import normalize_ingest_date
    t=rec['task']
    raw=rec.get('host_payload') or {}
    allowed={'task_id','checkpoint_sha256','permit_sha256','status','source_receipt','tool_calls',
             'seconds','model_seconds','rows'}
    if not (set(raw)<=allowed and raw.get('status')=='ok' and raw.get('tool_calls')==1
            and fingerprint(raw)==rec.get('response_sha256') and raw.get('task_id')==t['id']
            and raw.get('permit_sha256')==fingerprint(rec['execution_permit'])
            and raw.get('source_receipt')==rec.get('source_receipt') and rec.get('source_receipt')
            and raw.get('checkpoint_sha256')==rec.get('host_checkpoint')):
        return False
    exact={'scope':entry['package'],'target_listing_id':entry['listing_id'],'store':entry['provider'],
           'target_job_id':t['target_job_id'],'target_job_sha256':t['target_job_sha256'],
           'purpose':t['purpose'],'version':entry['profile']['version']}
    allowed_row=set(exact)|{'schema_version','evidence_id','source','source_id','url','observed_at',
                            'published_at','market','kind','dataset','representation','stars','text'}
    hits=[x for x in raw.get('rows',[]) if set(x)<=allowed_row and
          all(x.get(k)==v for k,v in exact.items()) and row in (x,normalize_ingest_date(x))]
    return len(hits)==1


def accept(s,t,response,rec,rows):
    stage=t['stage'];cards=response.get('cards',[]);profile=response.get('profile')
    require(not cards or stage=='host_discovery','cards outside discovery')
    require(profile is None or stage=='host_profile','profile outside reservation')
    if rec['status']!='ok':
        require(not cards and profile is None,'data on unsuccessful attempt')
        return
    if stage not in ('host_discovery','host_profile','host_review'):return
    require(response.get('permit_sha256')==fingerprint(rec['execution_permit']),'missing or stale exact host permit')
    if stage in ('host_discovery','host_profile'):
        field='cards' if stage=='host_discovery' else 'profile'
        require(set(response)<={'task_id','permit_sha256','checkpoint_sha256','status','tool_calls',
                'source_receipt','seconds','model_seconds',field},'unsupported catalog envelope')
    if stage=='host_discovery':
        require(not rows and isinstance(cards,list) and len(cards)<=rec['max_records'],'discovery accepts scoped listing cards only')
        register(s,t,cards,rec['finished_at'],rec)
        return
    lid=t['listing_id'];e=s['registry'][lid];store=e['provider'];pkg=e['package']
    require(exact(store,pkg,e['url']) and e['url']==t['target_url'] and e['platform']==s['plan']['scope']['platform'],
            'listing binding changed')
    if stage=='host_review':
        require(rows,'empty review must use status=empty')
        require(e['profile'] and e['pdp_validation']['usable'],'verified profile required')
        require(all(row['kind']=='review' and row['representation']=='raw_public_excerpt'
                    and row.get('version')==e['profile']['version'] and row['source']==store
                    and row['url']==e['url'] and row['scope']==pkg and type(row.get('stars')) is int
                    and 1<=row['stars']<=5 for row in rows),'wrong typed host review')
        rec['new_review_texts']=len({competitors.normalize(row['text']) for row in rows})
        return
    require(not rows and isinstance(profile,dict) and set(profile)=={'url','name','package','version','description','observed_at'}
            and profile['package']==pkg and profile['url']==e['url']
            and all(type(x) is str and 0<len(x.strip())<=8000 for x in profile.values())
            and len(profile['description'].split())>=6 and profile['version'].lower() not in ('unknown','none','null','n/a')
            and as_time(rec['started_at'])<=as_time(profile['observed_at'])<=as_time(rec['finished_at']),
            'invalid profile, version, description or observation time')
    from .listing_admission import bind_profile
    bind_profile(store, pkg, e['url'], lid, profile)
    p=deepcopy(profile)
    sig=fingerprint(competitors.normalize(p['description']))
    v=dict(schema_version='pdp-validation-1.10-v1',listing_id=lid,store=store,package=pkg,
           usable=True,profile=p,disposition='usable_matching_profile',status='ok',reasons=[],
           expected_identity=dict(package=pkg,valid_pdp_url=True),description_sha256=sig,
           provenance=dict(response_sha256=rec['response_sha256'],selected_fragment_sha256=fingerprint(p),
                           expected_url=e['url'],observed_at=p['observed_at'],basis='host_attested'))
    e.update(profile=p,pdp_validation=v,profile_receipt_id=t['id'],profile_lane=stage)
    e.update(catalog_identity=_identity(p,t,rec['source_receipt']),identity_only=False)
    same=[x for x in s['registry'].values() if (x['pdp_validation'] or {}).get('description_sha256')==sig]
    f=s['research110']['frontier']
    if len(same)>1 or not e['catalog_identity']['structural']:
        eligible=_distinct([x.get('catalog_identity') for x in same])
        for x in same:
            x['identity_only']=eligible
            x['profile']=deepcopy(x['catalog_identity']['fields']) if eligible else None
            status='identity_only' if eligible else 'uncertain_payload'
            x['pdp_validation'].update(usable=eligible,profile=x['profile'],description_usable=False,status=status,
                    disposition=status,reasons=['cross_package_duplicate_description' if len(same)>1 else 'unusable_shell'])
            df.invalidate_profile(f,x['listing_id'],'duplicate_content_requires_independent_review',
                    provenance={'task_id':t['id'],'response_sha256':rec['response_sha256']})
        rec['pdp_validation']=deepcopy(v)
        return
    if t.get('follow_up'):
        df.reinstate(f,lid,'approved follow-up profile',reviewer='bounded automatic rescreen')
    assessment=df.screen(f,lid,p,pdp_validation=v)
    df.disposition(f,lid,'usable_matching_profile','usable_matching_profile',cost={'requests':1,'seconds':rec['seconds']})
    rec['pdp_validation']=deepcopy(v)
    from .listing_admission import direct
    if not direct(assessment):
        rec['claim_disposition']='withheld_unproven_actor_job_or_availability'
        rec['received_records']=0
        return
    rows.append(dict(schema_version=1,evidence_id=store+':listing:'+pkg+(':'+t['id'] if t.get('scope_revision') else ''),source=store,
              source_id='listing:'+pkg,scope=pkg,url=p['url'],observed_at=p['observed_at'],published_at=None,
              market=e['market'],dataset=s['plan']['scope']['dataset'],kind='feature',stars=None,
              text=p['description'],version=p['version'],representation='publisher_declaration'))
    rec['received_records']=len(rows)

