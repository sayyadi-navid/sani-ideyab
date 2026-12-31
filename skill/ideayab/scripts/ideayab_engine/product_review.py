"""Private companion to an immutable product export. No authority or automatic sign-off."""
import csv
import io
import json
import hashlib
from collections import Counter, defaultdict
from .secure_io import checked
from .execution import require
from .models import fingerprint as fp


def table(root, name, manifest):
    data=checked(root/(name+'.csv')).read_bytes()
    require(hashlib.sha256(data).hexdigest()==manifest['files'][name+'.csv']['sha256'],'changed product table')
    return list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline='')))


def index(rows,key):
    d={r[key]:r for r in rows}
    require(len(d)==len(rows) and '' not in d,'duplicate or missing id')
    return d


def sample(rows,fields,key,n):
    groups=defaultdict(list)
    for r in sorted(rows,key=lambda x:fp(x[key])):
        groups[tuple(r[k] for k in fields)].append(r[key])
    return [g[i] for i in range(n) for g in groups.values() if i<len(g)][:n]


def bounds(rows):
    ranges=[json.loads(x['range']) for x in rows if x['range'] and x['range']!='null']
    def quantile(v,q):
        if not v:return None
        if None in v:return None
        s=sorted(v)
        a,b=divmod((len(s)-1)*q,4)
        return (s[a]*(4-b)+s[min(a+1,len(s)-1)]*b)/4
    return [[quantile(list(col),q) for col in zip(*ranges)] for q in range(5)]


def signature(t,reviews,cells):
    return fp([t,[(i,fp(reviews[i])) for k in ('target_asks','unspecified_asks','support','counter')
                  for i in json.loads(t[k])],[(i,fp(cells[i])) for i in json.loads(t['publisher_cells'])]])


def build(path,pin):
    root=checked(path)
    raw=checked(root/'manifest.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==pin,'manifest mismatch')
    manifest=json.loads(raw)
    def rows(name):return table(root,name,manifest)
    listings=index(rows('listings'),'listing_id')
    profiles=index(rows('profiles'),'listing_id')
    reviews=index(rows('reviews'),'evidence_id')
    full=index(rows('observations'),'evidence_id')
    sources=index(rows('sources'),'evidence_id')
    require(all(r['reason'] and r['status'] for r in listings.values()) and
            {k for k,v in listings.items() if v['status']=='page_read'}==profiles.keys() and
            {k for k,v in full.items() if v['status']=='retained'}==reviews.keys()==sources.keys() and
            all(r['listing_id'] in profiles for r in full.values()) and
            all(v['text']==full[k]['text']==sources[k]['text'] and v['listing_id']==full[k]['listing_id']
                and sources[k]['receipt_sha256']==full[k]['receipt_sha256'] for k,v in reviews.items()),
            'coverage or attribution mismatch')
    features=index(rows('features'),'id')
    families=index(rows('families'),'id')
    comparison=rows('comparison')
    cells={x['listing_id']+'#'+x['axis']:x for x in comparison}
    require(len(cells)==len(comparison)==len(profiles)*len({x['axis'] for x in comparison})
            and all(x['listing_id'] in profiles for x in comparison),'incomplete cells')
    pending=[k for k,r in cells.items() if r['status']=='needs_review']
    traces={}
    for t in rows('traces'):
        k=t['kind']+'#'+t['id']
        require(k not in traces and set(json.loads(t['feature_ids']))<=features.keys()
                and set(json.loads(t['families']))<=families.keys(),'orphan decision')
        for col,context in [('target_asks','target'),('unspecified_asks','unspecified')]:
            require(all(reviews[i]['cohort']==context and json.loads(reviews[i]['requests'])
                        for i in json.loads(t[col])),'wrong demand cohort')
        traces[k]=dict(binding=signature(t,reviews,cells),digest=t['digest'],status='review_required',
                       priority=[features[i]['priority'] for i in json.loads(t['feature_ids'])])
    # Compare decisions against an intentionally stricter, target-only
    # reading. Never mutate the planning model, infer priorities or sign it.
    for t in rows('traces'):
        k=t['kind']+'#'+t['id']
        a=traces[k]
        def cohort(allowed):
            sets={field:sorted(i for i in set(json.loads(t[field])) if reviews[i]['cohort'] in allowed)
                    for field in ('support','counter')}
            demand=set(json.loads(t['target_asks']))|set(json.loads(t['unspecified_asks']))
            sets['requests']=sorted(i for i in demand if reviews[i]['cohort'] in allowed)
            return dict(counts={k:len(v) for k,v in sets.items()},binding=fp([a['binding'],sets]))
        baseline=cohort({'target','unspecified'})
        strict=cohort({'target'})
        a['comparison']=dict(with_unspecified=baseline,target_only=strict,
            impact='reopen' if strict!=baseline else 'same_inputs',
            priority_review='P0' in a['priority'],automatic_reprioritization=False)
    for section in ['actions','journeys','validation','milestones','hypotheses']:
        for x in rows(section):
            require(traces[x['trace_id']]['digest']==x['trace_sha256'],'trace mismatch')
    requests={}
    for i,v in reviews.items():
        if not json.loads(v['requests']):continue
        context=v['cohort']
        eligible=context in ('target','unspecified')
        reason=('outside_context' if not eligible else 'linked' if json.loads(v['request_families'])
                else 'investigate_unmapped' if context=='target' else 'defer_until_context_known')
        requests[i]=dict(cohort=context,reason=reason,features=[])
    sensitivity={}
    for x in rows('actions'):
        fid=x['id']
        target=set(json.loads(x['target_asks']))
        unclear=set(json.loads(x['unspecified_asks']))
        for i in target|unclear:requests[i]['features'].append(fid)
        excluded=[i for i,z in requests.items() if z['reason']=='outside_context'
                  and set(json.loads(x['topics'])) & set(json.loads(reviews[i]['request_families']))]
        sensitivity[fid]=dict(priority=features[fid]['priority'],target_only=len(target),
            unspecified=len(unclear),outside_context_same_family=len(excluded),
            linked=len(target|unclear),target_counter=sum(reviews[i]['cohort']=='target'
                for i in set(json.loads(x['counter_evidence_ids']))),
            reason='no_target_demand' if not target else 'requires_human_impact_review',
            decision='hypothesis',revision=fp([x,traces[x['trace_id']]['binding']]))
    require(all(bool(z['features'])==(z['reason']=='linked') for z in requests.values()),'demand mapping mismatch')
    strength=rows('strength')
    require(index(strength,'listing_id').keys()==profiles.keys(),'missing strength')
    qs=rows('quartiles')
    for q in qs:
        g=q['group']
        subset=[x for x in strength if x['store']==q['store'] and x['unit']==q['unit'] and
                (g=='all' or g==x['role'] or (g=='competition' and x['role'] in ('direct','substitute')))]
        require(len(subset)==int(q['total']) and bounds(subset)==
                [json.loads(q[k]) for k in ('min','Q1','median','Q3','max')],'quartile mismatch')
    sensitive=[x['listing_id'] for x in strength if x['weight_sensitive']=='True']
    return dict(schema='private-review/1',authority=False,manifest=pin,binding=manifest['binding'],
        counts=dict(listings=len(listings),profiles=len(profiles),full=len(full),selected=len(reviews),
            dispositions=Counter(x['status'] for x in full.values()),roles=Counter(x['role'] for x in profiles.values()),
            demand=Counter(z['reason'] for z in requests.values()),quartiles=len(qs),cells=len(cells)),
        blind_pages=sample(profiles.values(),['store','role'],'listing_id',30),
        blind_texts=sample(reviews.values(),['source','stars','cohort'],'evidence_id',60),
        pending_cells=pending,features=sensitivity,requests=requests,decisions=traces,
        weight_sensitive=sensitive,review_status='unsigned',reuse_after_manifest_change=False)
