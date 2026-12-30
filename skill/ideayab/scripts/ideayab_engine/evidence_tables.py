"""Private reproducible denominators and decision paths. JSON remains canonical."""
import json
from itertools import groupby
from .product_report import sheet

def export(d):
    out={}
    s=d['sections']
    ev=s['evidence']
    cmp=s['competition']['publisher']
    reach=s['competition']['reach']
    research=s['research']
    pages=ev['pages']
    ledger=ev['experience']
    def value(x):
        if isinstance(x,(dict,list,tuple)):
            return json.dumps(x,ensure_ascii=False,separators=(',',':'))
        return x
    def add(name,rows,columns=None):
        rows=list(rows)
        cols=columns or list(dict.fromkeys(k for x in rows for k in x))
        out[name+'.csv']=sheet(cols,([value(x.get(k)) for k in cols] for x in rows))
    for k,v in ev['audit'].items():add(k,v)
    add('profiles',(dict(listing_id=lid,store=p['store'],package=p['package'],name=p['profile']['name'],
        role=p['application'],why=p['application_reason'],dimensions=p['decision']['dimensions'],
        mixed=p['mixed'],quotes=p['use_spans'],original_role=p['raw_application'],original_reason=p['raw_reason'],
        scan=p['scan'],selected=len(p['review_ids']),reviews=p['review_ids'],sentiment=p['experience_by_sign'],
        source_url=p['url'],version=p['profile']['version'],receipt=p['receipt_sha256'],description_sha256=p['description_sha256'],
        original=p['profile']['description'])for lid,p in pages.items()))
    add('identities',cmp['cards'])
    add('quartiles',({**{k:v for k,v in x.items() if k!='five'},
            **dict(zip(('min','Q1','median','Q3','max'),x['five']))}for x in reach['statistics']))
    add('strength',({**m,'name':pages[lid]['profile']['name']}for lid,m in reach['listings'].items()))
    add('claims',({**c,'label':cmp['axes'][c['axis']],'role':pages[c['listing_id']]['application']}
                for c in cmp['cells']))
    add('spans',(dict(cell_id=c['id'],listing_id=c['listing_id'],**q)for c in cmp['cells'] for q in c['spans']))
    add('coverage',cmp['aggregates'])
    add('inventory',(dict(listing_id=lid,scan=page['scan'],**{c['axis']:c['status'] for c in mapped}) for lid,mapped in
        groupby(cmp['cells'],key=lambda x:x['listing_id']) for page in [pages[lid]]))
    add('signals',research['signals'])
    add('routes',(dict(topic_id=k,**v) for k,v in research['routes'].items()))
    add('families',research['topics'])
    add('traces',s['prd']['traces'])
    add('actions',s['features']['items'])
    add('hypotheses',s['opportunity']['ideas'])
    add('journeys',s['ux'])
    add('validation',s['acceptance']['validation'])
    add('milestones',s['roadmap'])
    rows=[dict(evidence_id=k,**x['interpretation'],source=x['source'],stars=x['stars'],
           text=x['text'],url=x['url']) for k,x in ledger.items()]
    rows.sort(key=lambda r:r['code'])
    add('reviews',rows)
    add('outside-reference',(r for r in rows if r['requests'] and not r['baseline_request']))
    add('opportunities',(dict(group=g,code=k,topic=t,**{s:len({r['evidence_id'] for r in rows
           if (g=='all' or r['cohort']==g) and s+k in r['signals'] and (s!='!' or k in r['requests'])})
           for s in '!+-?~='})for k,t in research['vocabulary'].items()
           for g in ('all','target','unspecified','other','peripheral')))
    return out
