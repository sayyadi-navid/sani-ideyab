"""Project a validated detailed plan into the same four reading views.

Use the verified plan graph and keep the original audit exports. Never invent
a missing threshold, architecture decision, error scenario or approval.
"""
from .execution import require
from .models import fingerprint
from .product_study import trace
from .study_sources import derive


def project(receipt,plan,model):
    require(model['proposal_sha256']==fingerprint(plan),'authoring packet drift')
    nodes=model['sections']
    pp=nodes['evidence']['pages']
    exp={k:x['interpretation'] for k,x in nodes['evidence']['experience'].items()}
    market=nodes['competition']['publisher']
    op=nodes['opportunity']
    brief=op['brief']
    pos=op['positioning']
    eco=nodes['economics']['commercial']
    eng=nodes['engineering']
    checks=nodes['acceptance']['validation']
    families={t['id']:t for t in nodes['research']['topics']}
    def texts(values):
        return '  •  '.join(dict.fromkeys(v for v in values if v))
    def linked(rows,key):
        return [x for x in rows if key in x['feature_ids']]
    def read(rows,k):
        return texts(r[k] for r in rows)
    rows=[]
    specs={}
    traces={}
    quality=[]
    for check in checks:
        quality.append(dict(attribute=check['id']+'  •  '+check['owner'],scope=check['hypothesis'],
                            method=check['method'],target=check['success'],failure=check['stop'],
                            decisions=check['feature_ids']))
    for feature in nodes['features']['items']:
        fid=feature['id']
        topics=[families[k] for k in feature['topics']]
        flows=linked(nodes['ux'],fid)
        tests=linked(checks,fid)
        arch=linked(eng['architecture'],fid)
        gates=linked(nodes['roadmap'],fid)
        cases=[dict(c,kind='check') for c in feature['acceptance']]
        states=[f['states'] for f in flows]
        limits=read(topics,'limit')
        support=feature['evidence_ids']
        require(support and all(exp[k]['cohort']=='target' for k in support),'unsupported decision')
        row=dict(id=fid,feature=feature['name'],screen=feature['screen'],need=feature['problem'],
                 priority=feature['priority'],rationale=feature['rationale'],support=support,
                 counter=feature['counter_evidence_ids'],counter_gap=limits,counter_effect=limits,
                 acceptance=read(states,'success'),flow=texts(' ← '.join(f['steps']) for f in flows),
                 risk=read(states,'error'),experiment=read(tests,'method'),stop=read(tests,'stop'))
        rows.append(row)
        specs[fid]=dict(stage='prototype' if feature['phase']=='validate' else 'later',
                        depends_on=feature['dependencies'],topics=sorted({k for t in topics for k in t['codes']}),
                        axes=sorted({k for t in topics for k in t['axes']}),actor=read(flows,'actor'),
                        trigger=read(flows,'trigger'),rule=feature['proposal'],empty=read(states,'empty'),
                        error=read(states,'error'),recovery=read(states,'offline'),loading=read(states,'loading'),
                        accessibility=read(flows,'accessibility'),owner=feature['owner'],cases=cases,
                        measure=read(tests,'method'),population=read(tests,'hypothesis'),
                        threshold=read(tests,'success'),release_gate=read(gates,'exit_gate'),
                        technical=dict(approach=read(arch,'decision'),alternative=read(arch,'alternative'),
                                       tradeoff=read(arch,'tradeoff'),failure=eng['operations'],
                                       verification=eng['testing']))
        traces[fid]=trace(row,exp,specs[fid],market)
    overview=dict(objective=brief['objective'],consequence=brief['doubt'],go=read(checks,'success'))
    system=dict(boundary=brief['mvp'],security=eng['security'],privacy=eng['privacy'],
                operations=eng['operations'],verify=eng['testing'],unknowns=texts(nodes['review']['quality']))
    study=dict(specs=specs,quality=quality,system=system,brief=overview,validation_only=True)
    editorial=dict(alternative=brief['baseline'],rationale=brief['hypothesis'],question=brief['title'],
                   next_test=brief['decision'],stop=brief['pivot'],price_test=eco['channel'],
                   sequence=texts(x['name']+'، '+x['owner']+'، '+x['exit_gate'] for x in nodes['roadmap']),
                   out_of_scope=texts(nodes['features']['non_goals']),alternatives_test=pos['action'],
                   market_reading=texts([pos['market'],pos['sizing'],pos['alternatives'],brief['pressure']]),
                   evidence_limit=texts(nodes['review']['quality']))
    proposal=dict(summary=brief['summary'],distinction=brief['edge'],risk=brief['doubt'],
                  economy=texts([eco['offer'],eco['caveat'],nodes['economics']['scenarios'].get('reason')]),
                  unresolved=brief['question'],decisions=rows,interpretation=plan['interpretation'],editorial=editorial)
    projected=dict(nodes,evidence=dict(nodes['evidence'],experience=exp),
                   research=dict(nodes['research'],sources=derive(receipt,pp)),
                   engineering=dict(eng,study=study,trace=traces))
    return dict(model,sections=projected,proposal=proposal)


def supplements(b,nodes,ids):
    from .report_pages import fa
    for idea in nodes['opportunity']['ideas']:
        b.card('پیشنهاد تحلیلی  •  '+idea['name'],idea['logic'])
        b.card('ریسک و روش رد فرضیه',idea['risk']+'  •  '+idea['test'],'warm')
        b.refs('نیازمندی',[(ids[idea['feature']],idea['feature'])])
    for example in nodes['acceptance']['timelines']:
        b.card('مثال فرضی  •  '+example['label'],'مقدار آغازین '+fa(example['opening']))
        for label,k in [('وضعیت اولیه','original'),('گزینهٔ جایگزین','alternative')]:
            path=example[k]
            details='، '.join('روز '+fa(x['day'])+'، تغییر '+fa(x['delta']) for x in path['trace'])
            gap=path['first_shortfall']
            b.card(label,details+'  •  '+('نخستین کسری در روز '+fa(gap['day']) if gap else 'در این بازه کسری رخ نداد.'))
    for row in nodes['economics']['scenarios']['scenarios']:
        b.card('سناریوی فرضی  •  '+row['name'],
               'قیمت ماهانه '+fa(row['price'])+' تومان، هزینهٔ متغیر '+fa(row['variable_per_paid'])+
               ' تومان، ریزش '+fa(row['churn_bps']/100)+' درصد و حاشیهٔ واحد پیش از جذب '+
               fa(row['unit_contribution_before_cac'])+' تومان. شمار پرداخت‌کننده برای سربه‌سر با جایگزینی، '+
               (fa(row['replacement_break_even']) if row['replacement_break_even'] is not None else 'با این حاشیه ممکن نیست')+'.')
