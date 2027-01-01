"""Short-form host authoring on the same receipt, evidence and decision graph."""
from collections import Counter
from . import competition_model as cm, decision, reach, product_report as product
from .execution import require
from .models import fingerprint as fp
from .report_pages import fa, ROLE, SOURCE, groups, ORDER

VERSION='delivery-analysis/1'


def template(receipt):
    pages, index=product.reference_index(receipt,receipt['coverage']['rows'])
    return dict(schema_version=VERSION,binding=product.bind(receipt),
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
        string(proposal[name],180)
    pp,index=product.reference_index(receipt,receipt['coverage']['rows'])
    m=proposal['interpretation']
    string(m['method'])
    pages,comparison,texts=cm.interpret(pp,index,m,receipt['scope'])
    rows=proposal['decisions']
    require(type(rows) is list,'expected an explicit list of proposed decisions')
    seen=set()
    for item in rows:
        ident=string(item['id'],20)
        require(ident not in seen and item['priority'] in ('P0','P1','P2'),'invalid decision identifier or priority')
        seen.add(ident)
        for k in ('need','feature','screen','flow','acceptance','experiment','risk'):
            string(item[k],115)
        support,counter=item['support'],item['counter']
        require(all(type(v) is list and len(set(v))==len(v) and set(v)<=texts.keys()
                    for v in (support,counter)) and support and not set(support)&set(counter),
                'duplicate, unlinked or missing support')
        require(all(texts[k]['cohort']=='target' for k in support),'support must be in target context')
        if not counter:
            string(item['counter_gap'],110)
    link=lambda key:{z['id']:z[key] for z in rows}
    sections=dict(scope=receipt['scope'],evidence=dict(pages=pages,experience=texts,
            accepted_sha256=receipt['coverage']['evidence_sha256'],source_sha256=fp(proposal)),
        research=dict(method=m['method'],contexts=dict(Counter(x['cohort'] for x in texts.values()))),
        competition=dict(publisher=comparison,reach=reach.measure(pages)),
        opportunity=dict(summary=proposal['summary'],distinction=proposal['distinction']),
        features=dict(items=rows,basis='host_hypotheses'),ux=dict(screens=link('screen'),flows=link('flow')),
        engineering=dict(risks=link('risk')),economics=dict(assumption=proposal['economy']),
        acceptance=dict(criteria=link('acceptance'),experiments=link('experiment')),
        roadmap=dict(proposed=link('priority')),review=dict(mode='all_listings_contextual',
            human_semantic_acceptance=None,risk=proposal['risk'],unresolved=proposal['unresolved']),
        prd=dict(reviewed_sha256=fp(proposal),implementation_authorized=False,committed_mvp=[]),
        rendered=dict(template='sani-persian/1',visibility='private'))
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


def append(model, new, box, note, table):
    s=model['sections']
    review=s['review']
    o=s['opportunity']
    texts=s['evidence']['experience']
    new('تحلیل میزبان','پیشنهاد محصول و فرض اقتصادی','ارزیابی تحلیلی بر اساس دادهٔ این نوبت است. قابلیت‌های منتسب به ناشر مستقلاً آزمایش نشده‌اند.')
    box('جمع‌بندی',o['summary'])
    box('تمایز پیشنهادی',o['distinction'])
    box('فرض اقتصادی',s['economics']['assumption'])
    box('ریسک',review['risk'])
    note('شواهد محدود به همین رسید است. فرض اقتصادی و پیشنهاد محصول نیازمند اعتبارسنجی مستقل‌اند.')
    scale=s['competition']['reach']
    stats=[r for r in scale['statistics'] if r['group'] in ('all','competition')]
    for batch in groups(stats,4):
        new('اندازه و رقابت','چارک‌های هر فروشگاه','بازار بر حسب برچسب نصب و مایکت بر حسب دانلود. مقادیر بازه‌ای با حدود نمایش‌داده‌شده محاسبه شده‌اند.')
        data=[[SOURCE.get(r['store'],r['store'])+' · '+('همه' if r['group']=='all' else 'رقبا'),
               fa(r['n'])+' / '+fa(r['total']),*[bound(x) for x in r['five']]] for r in batch]
        table(['منبع','معتبر / کل','کمینه','چارک اول','میانه','چارک سوم','بیشینه'],data,[17,13,14,14,14,14,14],71)
        box('مبنای مقایسه','هر ردیف بر پایهٔ صفحه‌های همان فروشگاه است. سبد رقابت فقط مستقیم و جایگزین را شامل می‌شود. در دفتر همراه، قدرت نسبی و حساسیت آن مستقل از نقش رقابتی ثبت شده است.')
        note('تعداد نصب و دانلود را جمع نکنید. تازگی به‌تنهایی شاهد رشد نیست.')
    stats=[x for x in s['competition']['publisher']['aggregates'] if x['group']=='all']
    for batch in groups(stats,8):
        new('ویژگی‌های محصول','مقایسهٔ شرح ناشران','اعداد مربوط به ادعای ناشر در صفحه‌های معتبرند. ادعای مخالف یا متن نامشخص تأیید عملکرد نیست.')
        data=[[str(x['label'])[:38],fa(x['total']),fa(x['claims']),fa(x['packages']),
               fa(sum(x['counts'].get(k,0) for k in ('not_coded','unknown','needs_review','conflict')))]
              for x in batch]
        table(['محور','صفحه','ادعا','بستهٔ مدعی','مبهم یا مجهول'],data,[36,14,14,17,19],48)
        note('برای کنترل هر خانه، عبارت، منبع، نسخه و شواهد مخالف را در مدل همراه گزارش ببینید.')
    for d in s['features']['items']:
        def refs(key):
            return '، '.join(texts[k]['code'] for k in d[key][:8]) + (' و دیگر موارد در دفتر' if len(d[key])>8 else '')
        new('پیشنهاد محصول و معیار پذیرش',d['id']+' · '+d['priority'],d['need'])
        box('فرضیهٔ قابلیت',d['feature'])
        box('صفحه و مسیر',d['screen']+' · '+d['flow'])
        box('معیار پذیرش و آزمایش',d['acceptance']+' · '+d['experiment'])
        box('شاهد و ضدشاهد','موافق '+refs('support')+'\nمخالف '+(refs('counter') or d['counter_gap']))
        note('ریسک این فرضیه · '+d['risk'])
    new('مرز تصمیم','موارد باز و ارزیابی بعدی','هر تغییر شاهد، داوری متصل به رسید قبلی را از اعتبار می‌اندازد.')
    box('نیاز به بررسی',review['unresolved'])
    contexts=s['research']['contexts']
    table(['متن هدف','زمینهٔ نامعلوم','مخاطب دیگر','حاشیه‌ای'],
          [[fa(contexts.get(k,0)) for k in ('target','unspecified','other','peripheral')]],[25]*4,48)
    box('وضعیت اولویت‌ها',fa(len(s['features']['items']))+' فرضیه با شناسهٔ شاهد ثبت شد. پیشنهادها و اولویت‌ها به معنی مجوز ساخت یا اثبات تقاضای کل بازار نیستند.')
    note('برای آزمون بعدی، شاهد موافق و مخالف هر فرضیه را به‌صورت مستقل بررسی کنید.')
