"""Decision-first host authoring on the same receipt, evidence and decision graph."""
from collections import Counter
from . import competition_model as cm, decision, reach, product_report as product
from .execution import require
from .models import fingerprint as fp
from .report_pages import fa

from . import product_study as study

VERSION='delivery-analysis/3'


def template(receipt):
    pages, index=product.reference_index(receipt,receipt['coverage']['rows'])
    editorial=dict.fromkeys(('question','rationale','alternative','next_test','sequence','price_test',
                              'stop','market_reading','evidence_limit','alternatives_test','out_of_scope'))
    return dict(schema_version=VERSION,binding=product.bind(receipt),
        study_shape=study.example_shape(),
        **({'editorial':editorial,'study':study.blank()} if receipt['scope']['dataset']=='real' else {}),
        interpretation=cm.skeleton(receipt['scope'],pages,index), summary=None,
        distinction=None, economy=None, risk=None, decisions=[], unresolved=None)


def build(receipt,proposal):
    """The host supplies semantic readings. No host-supplied metrics or inferred approvals."""
    require(proposal['schema_version']==VERSION and proposal['binding']==product.bind(receipt),
            'analysis belongs to another receipt')
    def string(value,limit=320):
        require(isinstance(value,str) and 0<len(value.strip())<=limit,'missing or oversized reading')
        return value.strip()
    for name in ('summary','distinction','economy','risk','unresolved'):
        string(proposal[name],2600)
    editorial=proposal.get('editorial')
    if receipt['scope']['dataset']=='real':
        require(type(editorial) is dict,'complete the editorial fields in analysis-input.json')
    if editorial is not None:
        require(type(editorial) is dict,'invalid editorial section')
        string(editorial['question'],72)
        for field in ('alternative','sequence','price_test'):
            string(editorial[field],1600)
        for name in ('rationale','next_test','stop'):
            string(editorial[name],235)
        string(proposal['summary'],250)
        for optional in ('out_of_scope','market_reading','evidence_limit','alternatives_test'):
            if receipt['scope']['dataset']=='real' or optional in editorial:
                string(editorial[optional],1600)
    pp,index=product.reference_index(receipt,receipt['coverage']['rows'])
    m=proposal['interpretation']
    string(m['method'])
    pages,comparison,texts=cm.interpret(pp,index,m,receipt['scope'])
    require(all(len(t['code'])<=10 for t in texts.values()),'use short stable display identifiers')
    rows=proposal['decisions']
    require(type(rows) is list,'expected an explicit list of proposed decisions')
    seen=set()
    for item in rows:
        ident=string(item['id'],20)
        require(ident not in seen and item['priority'] in ('P0','P1','P2'),'invalid decision identifier or priority')
        seen.add(ident)
        for k in ('need','feature','screen','flow','acceptance','experiment','risk'):
            string(item[k],1800)
        if editorial is not None:
            for k in ('scenario','stop','rationale'):
                string(item[k],1800)
            if item['counter']:
                string(item['counter_effect'],1200)
        if 'calculation' in item:
            calc=item['calculation']
            def amount(x):
                require(type(x) is int and abs(x)<=10**15,'use integer quantities in one declared unit')
                return x
            require(type(calc) is dict and set(calc)=={'unit','initial','steps','expected'}
                    and type(calc['steps']) is list and 1<=len(calc['steps'])<=50,
                    'missing reference example steps')
            string(calc['unit'],32)
            total=amount(calc['initial'])
            for step in calc['steps']:
                string(step['label'],160)
                total+=amount(step['delta'])
            require(total==amount(calc['expected']),'example result does not reconcile')
        support,counter=item['support'],item['counter']
        require(all(type(v) is list and len(set(v))==len(v) and set(v)<=texts.keys()
                    for v in (support,counter)) and support and not set(support)&set(counter),
                'duplicate, unlinked or missing support')
        require(all(texts[k]['cohort']=='target' for k in support),'support must be in target context')
        if not counter:
            string(item['counter_gap'],1100)
    packet=proposal.get('study')
    if receipt['scope']['dataset']=='real' or packet is not None:
        require(editorial is not None,'study requires an authored brief')
        packet=study.validate(packet,rows,texts,comparison)
    specs=(packet or {}).get('specs',{})
    trace={r['id']:study.trace(r,texts,specs.get(r['id'],{}),comparison) for r in rows}
    link=lambda key:{z['id']:z[key] for z in rows}
    from .study_sources import derive
    research=derive(receipt,pages)
    sections=dict(scope=receipt['scope'],evidence=dict(pages=pages,experience=texts,
            accepted_sha256=receipt['coverage']['evidence_sha256'],source_sha256=fp(proposal)),
        research=dict(sources=research,method=m['method'],contexts=dict(Counter(x['cohort'] for x in texts.values()))),
        competition=dict(publisher=comparison,reach=reach.measure(pages)),
        opportunity=dict(summary=proposal['summary'],distinction=proposal['distinction'],
                         brief=(packet or {}).get('brief'),editorial=editorial),
        features=dict(items=rows,basis='host_hypotheses'),ux=dict(screens=link('screen'),flows=link('flow')),
        engineering=dict(risks=link('risk'),study=packet,trace=trace),economics=dict(assumption=proposal['economy']),
        acceptance=dict(criteria=link('acceptance'),experiments=link('experiment')),
        roadmap=dict(proposed=link('priority'),sequence=(packet or {}).get('order')),review=dict(mode='all_listings_contextual',
            human_semantic_acceptance=None,risk=proposal['risk'],unresolved=proposal['unresolved']),
        prd=dict(reviewed_sha256=fp(proposal),implementation_authorized=False,committed_mvp=[]),
        rendered=dict(template='sani-persian/2',edition='sani-book/3',editorial=editorial,visibility='private'))
    model=dict(schema_version=VERSION,proposal=proposal,proposal_sha256=fp(proposal),
        outcome='advisory_only',sections=sections,bindings=decision.section_hashes(sections),
        input_binding=product.bind(receipt),implementation_authorized=False,
        external_calls_authorized=False,scheduler_authorized=False,public_release_authorized=False)
    return dict(model,model_sha256=fp(model))


def bound(v):
    if not v:return 'نامعلوم'
    a,b=v
    def display(n):
        return fa(round(n,1)) if n is not None else '؟'
    if a==b:return display(a)
    if a is None:return 'نامعلوم'
    return ('حداقل '+display(a)) if b is None else display(a)+' تا '+display(b)
