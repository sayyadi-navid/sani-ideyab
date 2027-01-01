"""The four views share IDs, provenance, order and a single decision graph.

Pure projection. No acquisition, synthetic defaults, execution rights or inferred
market facts. The author supplies hypotheses, the engine binds and counts.
"""
from collections import Counter
import re

from .execution import require
from .models import fingerprint

SCHEMA = 'product-study/1'
CHAPTERS = ('خلاصهٔ مدیریتی', 'کشف محصول و تحلیل بازار',
            'سند نیازمندی‌های محصول', 'امکان‌سنجی فنی و مهندسی')
PRIORITIES = dict(P0='پیش‌نیاز ایمنی و صحت', P1='آزمون ارزش اصلی', P2='گزینهٔ توسعه')
CLASSES = dict(safety='P0', value='P1', option='P2')
BRIEF = ('objective','consequence','go','owner','horizon')
SYSTEM = ('boundary','data_model','security','privacy','operations','external',
          'cost_driver','unknowns','verify')
SPEC = ('actor','trigger','rule','empty','error','recovery','accessibility',
        'measure','population','threshold','owner','release_gate')
TECH = ('approach','alternative','tradeoff','interface','integrity','failure',
        'verification','constraint')
KINDS = ('success','failure','boundary')


def blank():
    return dict(schema=SCHEMA,brief=dict.fromkeys(BRIEF),system=dict.fromkeys(SYSTEM),
                quality=[],specs={})


def example_shape():
    # This schema hint belongs to the authoring packet, never to a rendered decision.
    return dict(spec=dict(dict.fromkeys(SPEC),decision_class=None,depends_on=[],topics=[],
                axes=[],stage=None,technical=dict.fromkeys(TECH),
                cases=[dict(kind=k,given=None,when=None,then=None) for k in KINDS]),
                ai_option=dict(hypothesis=None,baseline=None,risk=None,comparison=None,stop=None),
                quality=dict(attribute=None,scope=None,target=None,method=None,
                             failure=None,decisions=[]))


def _words(obj,fields):
    require(type(obj) is dict,'expected a group of authored fields')
    for k in fields:
        v=obj.get(k)
        require(isinstance(v,str) and 0<len(v.strip())<=1600 and
                v.strip().casefold() not in ('todo','tbd','...','…','-','n/a','نامعلوم','نامشخص'),
                'explain or state a gap and a verification method: '+k)


def _links(ids,domain):
    require(type(ids) is list and all(type(i) is str for i in ids) and
            len(ids)==len(set(ids)) and set(ids)<=set(domain),'duplicate or unknown design link')


def validate(packet,rows,texts,comparison):
    require(type(packet) is dict and packet.get('schema')==SCHEMA and
            set(packet)==set(blank()),'complete the shared product study')
    _words(packet['brief'],BRIEF)
    _words(packet['system'],SYSTEM)
    specs=packet['specs']
    ids={x['id'] for x in rows}
    require(type(specs) is dict and set(specs)==ids,'one requirement per decision')
    require(type(packet['quality']) is list and (packet['quality'] or not rows),
            'missing quality checks')
    covered=set()
    for n in packet['quality']:
        _words(n,('attribute','scope','target','method','failure'))
        _links(n['decisions'],ids)
        require(n['decisions'],'quality targets must name decisions')
        covered.update(n['decisions'])
    require(covered==ids,'missing engineering verification')
    ordered=[]
    for row in rows:
        ident=row['id']
        require(re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,9}',ident),'short, stable decision ID required')
        s=specs[ident]
        _words(s,SPEC)
        _words(s['technical'],TECH)
        if 'ai_option' in s:
            option=s['ai_option']
            _words(option,('hypothesis','baseline','risk','comparison','stop'))
            require(option['hypothesis'].strip()!=option['baseline'].strip(),'a non-AI comparison is required')
        require(s['technical']['approach'].strip()!=s['technical']['alternative'].strip(),
                'compare distinct implementation options')
        require(CLASSES.get(s['decision_class'])==row['priority'] and
                s['stage'] in ('prototype','later'),'priority or validation horizon drift')
        _links(s['depends_on'],ids)
        _links(s['axes'],comparison['axes'])
        _links(s['topics'],{z[1:] for e in row['support'] for z in texts[e]['signals']})
        require(s['topics'] and all(any(z[1:] in s['topics'] for z in texts[k]['signals'])
                                   for k in row['support']),'support does not address this topic')
        require(s['stage']=='later' or all(specs[k]['stage']=='prototype' for k in s['depends_on']),
                'prototype depends on deferred work')
        cases=s['cases']
        require(type(cases) is list and {x['kind'] for x in cases}==set(KINDS),
                'cover normal, boundary and failure paths')
        for x in cases:_words(x,('given','when','then'))
        require(len({tuple(x[k].strip() for k in ('given','when','then')) for x in cases})==len(cases),
                'duplicate acceptance scenarios')
    # Keep validation order independent of priority and of JSON dictionary order.
    while len(ordered)<len(ids):
        ready=[r['id'] for r in rows if r['id'] not in ordered and
               set(specs[r['id']]['depends_on'])<=set(ordered)]
        require(ready,'cyclic decision dependencies')
        ordered.extend(ready)
    return dict(packet,order=ordered)


def trace(row,texts,spec,comparison):
    evidence=row['support']
    apps=Counter(texts[k]['package'] for k in evidence)
    sources=Counter(texts[k]['listing_id'] for k in evidence)
    cells=[x for x in comparison['cells'] if x['axis'] in spec.get('axes',())]
    return dict(id=row['id'],priority=row['priority'],stage=spec.get('stage'),
                support=evidence,counter=row['counter'],packages=len(apps),listings=len(sources),
                outside_largest=len(evidence)-max(apps.values(),default=0),
                publisher_cells=[x['id'] for x in cells],
                cases=[row['id']+'-A'+str(i+1) for i,_ in enumerate(spec.get('cases',()))],
                binding=fingerprint([row,spec,[(k,texts[k]) for k in evidence+row['counter']],cells]))
