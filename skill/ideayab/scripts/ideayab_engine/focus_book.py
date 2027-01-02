"""One four-chapter reading edition. Full evidence stays in the sealed bundle."""
from collections import Counter
from . import study_pages as views
from .decision_book import (source_link, ROLES, BAND, COHORT, ORDER, CHAPTERS,
                            PHASE, fa, SOURCE, joined, bound, words)
from .execution import require
from .models import fingerprint
from .study_scope import NAMES, describe
from .study_evidence import synthesis, examples, select_quotes, quotation, audit


def sentence(*parts):
    return ' '.join(x for x in parts if x)


def coverage(b,r,ledger,index,pages,texts,m):
    src=index['sources']
    plan=r['approved_plan']
    frame=plan.get('study_frame') or describe(plan)
    index['study_frame']=frame
    status=src['statuses']
    records=ledger['listings']
    q=src['searches']
    totals=index['totals']
    scope=r['scope']
    b.section('پژوهش',NAMES[frame['kind']],'دامنهٔ مشاهده و اعتبار نتیجه','research')
    views.mark(b,2)
    b.card('موقعیت مخاطب',sentence(m['contract']['situation'],m['contract']['outcome']),'teal')
    b.metrics([(len({e['package'] for e in records}),'شناسهٔ برنامه'),(len(records),'مدخل فروشگاهی'),(len(pages),'صفحه با شرح معتبر')])
    if frame['kind']=='market':
        line=f'از {fa(frame["queries"])} عبارت در {fa(len(frame["families"]))} گروه، {fa(len({z["text"] for z in q if z["status"]=="ok"}))} عبارت دست‌کم یک پاسخ موفق داشت.'
    elif frame['kind']=='targeted':
        line=f'فهرست از پیش تعیین شده شامل {fa(frame["fixed_pages"])} صفحه بود. جست‌وجوی بازار در این طرح انجام نشد.'
    elif frame['kind']=='diagnostic':
        line='هدف این اجرا، آزمون مسیر دریافت بوده است. این نمونه برای تصمیم دربارهٔ بازار مناسب نیست.'
    else:
        line=f'{fa(len(q))} صفحهٔ جست‌وجو در این نوبت بررسی شد.'
    b.card('روش انتخاب',sentence(line,m['method']))
    for store,label in SOURCE.items():
        ids={e['listing_id'] for e in records if e['provider']==store}
        searches=[x for x in q if x['source']==store]
        if not ids and not searches:continue
        ok=[x for x in searches if x['status']=='ok']
        msg=f'{fa(len(ids & pages.keys()))} شرح معتبر از {fa(len(ids))} مدخل.'
        if ok:
            leader=max(ok,key=lambda z:z['new'] or 0)
            msg+=f' {fa(len(ok))} صفحهٔ جست‌وجوی موفق از {fa(len(searches))} تلاش.'
            if leader['new']:
                msg+=f' بیشترین مدخل تازه در یک صفحه، {fa(leader["new"])} مورد برای «{leader["text"]}» بود.'
            msg+=f' {fa(sum(z["new"]==0 for z in ok))} صفحه نتیجهٔ تازه نداشت.'
        issues=[v for v in r.get('shared_budget',{}).get('http_issues',[]) if v['source']==store]
        faults=Counter(v['code'] for v in issues if v['endpoint']==store+':search')
        if faults:
            msg+=' پاسخ ناموفق جست‌وجو، '+joined(f'کد {fa(k)} در {fa(n)} تلاش' for k,n in sorted(faults.items()))+'.'
        b.card(label,msg)
    note=joined(views.GAPS.get(k,'وضعیت دیگر')+' '+fa(n) for k,n in sorted(status.items()))
    if totals['maximum']:note+=f'. هزینهٔ ثبت‌شده، {fa(totals["charged"])} اقدام از سقف {fa(totals["maximum"])} اقدام.'
    flow=r.get('shared_budget')
    if flow:
        index['allocation']=flow
        refs=plan['delivery']['pool']['targets']
        if refs:
            note+=f' {fa(len(refs))} نشانی از پیش مشخص بود. اشتراک با جست‌وجو فقط یک بار شمرده شد.'
        if flow['pending_pages']:
            note+=f' {fa(flow["pending_pages"])} صفحه در صف بررسی باقی ماند.'
    b.card('سرنوشت مدخل‌ها',note)
    b.section('اعتبار شواهد','از کدام نظرها می‌توان نتیجه گرفت؟',
              'واحد شمارش، متن نظر است. یک نفر ممکن است بیش از یک بار نظر نوشته باشد.','think')
    selected=ledger['selected']
    contexts=Counter(t['cohort'] for t in texts.values())
    b.metrics([(len(ledger['full']),'متن کامل'),(len(selected),'متن منتخب'),(contexts['target'],'با زمینهٔ هدف')])
    for store,label in SOURCE.items():
        full=sum(x['listing_id'].startswith(store+':') for x in ledger['full'])
        ids=[t for t in texts.values() if t['listing_id'].startswith(store+':')]
        diag=ledger['review_routes'].get(store)
        public=[x for x in ledger['public_surfaces'].values() if x['store']==store]
        if not any((full,ids,diag,public)):continue
        n=sum(t['cohort']=='target' for t in ids)
        line=f'{fa(full)} متن کامل، {fa(len(ids))} متن منتخب و {fa(n)} متن با زمینهٔ هدف.'
        if diag:
            actual=sum(z['attempts']>0 for z in diag['depth']['listings'])
            line+=f' برای {fa(actual)} محصول اقدام تعاملی ثبت شد. {fa(diag["successful_continuations"])} ادامهٔ موفق و {fa(diag["explicit_ends"])} پایان مستند داشتیم.'
            if diag['failed'] or diag['unresolved']:line+=' زنجیرهٔ ناقص در شمار پایان‌ها نیامده است.'
        elif public:
            hints=sum(bool(x['buttons'] or x['links']) for x in public)
            line+=f' در وب، برای {fa(hints)} صفحه از {fa(len(public))} صفحه کنترل ادامه شناسایی شد. متن‌های نمایان، پایان فهرست را اثبات نمی‌کنند.'
        else:line+=' ادامهٔ فهرست در این منبع تأیید نشده است.'
        b.card(label,line)
    rest=', '.join(COHORT[k]+' '+fa(n) for k,n in sorted(contexts.items()) if k!='target')
    b.card('مبنای تحلیل نیاز',('خارج از شمار نیازهای هدف، '+rest.replace(', ','، ')+'. ' if rest else '')+
           'متن‌های فاقد نسخه یا تاریخ برای شناخت تجربه مفیدند. از آن‌ها دربارهٔ نسخهٔ فعلی نتیجه نمی‌گیریم.')
    stars=Counter(x.get('stars') for x in selected)
    if selected:b.card('توزیع امتیاز در متن‌های منتخب',joined(f'{fa(j)} ستاره، {fa(stars[j])} متن' for j in range(1,6))+
        f'. بدون امتیاز مشخص، {fa(len(selected)-sum(stars[j] for j in range(1,6)))} متن.')
    target=index['analysis']['target']
    if target['n']:
        b.card('حساسیت به پرنظرترین برنامه',f'متن‌های هدف از {fa(target["packages"])} برنامه آمدند. اگر پرنظرترین برنامه را کنار بگذاریم، {fa(target["outside"])} متن از {fa(target["n"])} متن باقی می‌ماند.','warm')


def landscape(b,proposal,comp,index,pages,texts,intent):
    pub=comp['publisher']
    cards=pub['cards']
    stats=comp['reach']
    direct={c['package'] for c in cards if 'direct' in c['roles']}
    subs={c['package'] for c in cards if 'substitute' in c['roles']}
    b.section('رقابت','کاربر چه انتخاب‌هایی دارد؟','نقش هر محصول را بر اساس مخاطب، موقعیت، نتیجه و امکان جایگزینی می‌سنجیم.','research')
    roles=Counter(x['application'] for x in pages.values())
    for k in ORDER:index['roles'][k]=dict(pages=roles[k],packages=sum(k in c['roles'] for c in cards))
    b.metrics([(len(cards),'برنامهٔ متمایز'),(len(direct),'مستقیم'),(len(subs),'جایگزین')])
    note=joined(ROLES[k]+' '+fa(roles[k]) for k in ORDER if roles[k])
    if direct & subs:note+=f'. {fa(len(direct&subs))} بسته در هر دو نقش مستقیم و جایگزین دیده شد.'
    b.card('نقش صفحه‌ها',note)
    b.card('الگوی عرضه',intent.get('market_reading'))
    b.card('فرضیهٔ تمایز',proposal['distinction'],'teal')

    b.card('مرز اطمینان',intent.get('evidence_limit'),'warm')
    listed=list(examples(texts,pages,pub['cells'],5))
    if listed:
        if len(listed)>2:b.section('جایگاه رقبا','کدام محصولات برای مقایسه مفیدند؟','نمونه‌ها با تنوع نقش، فروشگاه و قابلیت انتخاب شده‌اند. نام هر محصول به صفحهٔ عمومی آن پیوند دارد.','research')
        for i,(lid,axes) in enumerate(listed,1):
            p=pages[lid]
            rank=stats['listings'][lid]
            tag='pdp'+str(i)
            index['products'][lid]['anchor']=tag
            name=words(p['profile']['name'])
            label=name+'  •  '+SOURCE[p['store']]+'، '+ROLES[p['application']]
            title=joined(pub['axes'][k] for k in axes[:4]) if axes else 'نیازمند بررسی قابلیت‌ها'
            line='در معرفی ناشر، '+title+'. ' if axes else ''
            line+=p['application_reason']+' اندازهٔ نسبی در این نمونه، '+BAND[rank['strength']]+'.'
            b.card(label,line,'',tag,source_link(p))
    b.section('مقایسهٔ محصول','ناشران چه قابلیت‌هایی را معرفی کرده‌اند؟','هر بسته در سبد رقابت یک بار شمرده می‌شود. عملکرد واقعی هر قابلیت به آزمون محصول نیاز دارد.','think')
    matrix=index['analysis']['features']
    if matrix:
        rows=[]
        for a in matrix:
            c=Counter(a['counts'])
            rows.append([pub['axes'][a['axis']],fa(c['claim']),fa(c['denied']),fa(c['unknown']),fa(c['pending']+c['conflict'])])
        shown=rows if len(rows)<=6 else rows[:3]+rows[-3:]
        b.table(['قابلیت','معرفی','نفی','نامعلوم','نیازمند بررسی'],shown,[36,14,12,16,22])
        b.card('روش خواندن جدول',f'از {fa(len(rows))} محور در {fa(matrix[0]["total"])} برنامه، {fa(len(shown))} محور را به ترتیب فراوانی معرفی نشان داده‌ایم.'+
               (' دو سر طیف برای مقایسه انتخاب شده‌اند.' if len(rows)>6 else '')+
               ' سکوت ناشر به معنی نبود قابلیت نیست. تناقض میان دو فروشگاه به بررسی نیاز دارد.')
    else:b.card('دامنهٔ مقایسه','صفحهٔ رقابتی کافی برای جمع‌بندی ویژگی‌ها وجود ندارد.')
    b.card('آزمون مزیت',intent.get('alternatives_test'),'teal')
    if len(matrix)>2:b.section('اندازهٔ نسبی','در هر فروشگاه چه مقیاسی دیده می‌شود؟','نصب بازار و دانلود مایکت واحدهای متفاوتی دارند. مقایسه فقط درون هر فروشگاه انجام می‌شود.','research')
    groups={'all':'همهٔ صفحه‌ها','competition':'سبد رقابت'}
    for x in stats['statistics']:
        if x['group'] not in groups or not x['total']:continue
        same=not any(p['store']==x['store'] and p['application'] not in ('direct','substitute') for p in pages.values())
        if same and x['group']=='competition':continue
        msg=f'{fa(x["n"])} از {fa(x["total"])} صفحه، با {fa(x["censored"])} مقدار بازه‌ای.'
        if x['n']:
            msg+=' '+'، '.join(k+' '+bound(v) for k,v in zip(('کمینه','چارک اول','میانه','چارک سوم','بیشینه'),x['five']))+'.'
        b.card(('نصب بازار' if x['store']=='bazaar' else 'دانلود مایکت')+'  •  '+
               ('کل نمونه و سبد رقابت' if same else groups[x['group']]),msg)
    scored=[t for t in stats['listings'].values() if t['weight_sensitive'] is not None]
    sensitive=sum(t['weight_sensitive'] for t in scored)
    if not scored:
        b.card('اندازهٔ نامعین','برای گروه‌بندی قدرت نسبی، به دادهٔ قابل مقایسه و حداقل هشت محصول هم‌رده در یک فروشگاه نیاز داریم.')
        return
    b.card('تفسیر اندازه',f'در {fa(len(scored))} صفحهٔ قابل مقایسه، به اندازهٔ نمایش‌داده‌شده ۷۰ درصد و به تعداد امتیازها ۳۰ درصد وزن دادیم. تغییر وزن اول به ۶۰ یا ۸۰ درصد، گروه {fa(sensitive)} صفحه را تغییر داد. از این مقیاس نمی‌توان سهم بازار یا رشد را استنباط کرد.')


def findings(b,index,m,intent,proposal,texts,src):
    s=index['analysis']
    b.section('صدای کاربر','کدام مسئله در چند برنامه تکرار شده است؟',
              'ترتیب بر اساس تنوع برنامه و سپس تعداد متن پس از حذف پرنظرترین برنامه است.','think')
    observed=[t for t in s['topics'] if t['n']]
    salient=[t for t in observed if any(t['signals'].get(k) for k in ('-','!','+','?'))]
    rows=[]
    for t in salient[:6]:
        z=t['signals']
        rows.append([m['vocabulary'][t['topic']],fa(t['packages']),fa(t['n']),fa(len(z.get('-',[]))),
                     fa(len(z.get('!',[]))),fa(t['outside'])])
    if rows:
        b.table(['موضوع','برنامه','متن','مشکل','درخواست','باقی‌مانده'],rows,[32,13,11,12,16,16])
        b.card('خواندن جدول',f'از {fa(len(observed))} موضوع در گروه هدف، {fa(len(rows))} مورد با نشانهٔ روشن انتخاب شد. هر متن برای هر موضوع یک بار شمرده می‌شود. ستون آخر حساسیت به حذف پرنظرترین برنامهٔ همان موضوع را نشان می‌دهد.')
    else:b.card('کمبود شاهد','هنوز شاهد روشن از مسئله یا درخواست مخاطب هدف ثبت نشده است.')
    b.card('درخواست‌های باز',f'از {fa(len(s["requests"]))} متن حاوی درخواست مشخص، {fa(len(s["unmapped"]))} متن به هیچ پیشنهاد فعلی پیوند ندارد. این موارد برای بازبینی در دفتر شواهد مانده‌اند.')
    b.section('ارزش محصول','چه چیزی ارزش آزمودن دارد؟','تفسیر تجربهٔ کاربران و فرضیهٔ اقتصادی را با اندازه‌گیری رفتار واقعی بیازمایید.','aha')
    strengths=[t for t in salient if t['signals'].get('+')]
    if strengths:
        b.card('آنچه کاربران از آن رضایت داشتند',joined(m['vocabulary'][t['topic']]+' در '+fa(len(t['signals']['+']))+' متن' for t in strengths[:4]))
    b.card('پیامد برای طراحی',intent.get('implication') or proposal['risk'],'teal')
    obs=src['observations']
    if obs:
        b.card('نشانهٔ تجاری در صفحهٔ محصول',f'در {fa(sum(bool(x.get("iap")) for x in obs.values()))} صفحه از {fa(len(obs))} صفحه، برچسب پرداخت درون‌برنامه‌ای دیده شد. این مشاهده درآمد ناشر را نشان نمی‌دهد.')
    b.card('فرض درآمد و هزینه',proposal['economy'])
    b.card('آزمون تمایل به پرداخت',intent.get('price_test'))
    b.card('پرسش باز',proposal['unresolved'],'warm')


def requirements(b,index,items,study,intent,pages,texts,raw,ids,technical,trace):
    b.section('برنامهٔ ساخت','کوچک‌ترین نمونه برای آزمون فرضیه چیست؟',
              'اولویت‌ها پیشنهاد محصول‌اند. ترتیب آزمون به وابستگی‌های فنی نیز بستگی دارد.','aha')
    views.mark(b,3)
    b.card('ترتیب پیشنهادی',intent['sequence'],'teal')
    for pr,label in PHASE.items():
        group=[d for d in items if d['priority']==pr]
        if group:b.card(pr+'  •  '+label,joined(d['id']+'، '+d['feature'] for d in group))
    b.card('خارج از دامنهٔ نمونه',intent.get('out_of_scope'))
    if not items:b.card('تصمیم باز','تا مشاهدهٔ نشانه‌های مشخص از مخاطب هدف، تعریف قابلیت متکی به نیاز او به تعویق می‌افتد.')
    b.refs('نیازمندی‌ها',[(ids[i],i) for i in study['order']])
    printed=set()
    for d in items:
        i=d['id']
        spec=study['specs'][i]
        tier='نمونهٔ پیشنهادی' if spec['stage']=='prototype' else 'پس از اعتبارسنجی'
        b.section(i+'  •  '+d['priority'],d['feature'] if len(d['feature'])<=49 else 'نیازمندی محصول',
                  tier+'  •  '+PHASE[d['priority']],'think')
        counts=index['analysis']['decisions'][i]['support']
        b.card('نیاز و موقعیت',sentence(d['need'],d['rationale']),'teal',ids[i])
        b.card('پشتوانهٔ تصمیم',f'{fa(counts["n"])} متن از {fa(counts["packages"])} برنامه. با حذف پرنظرترین برنامه، {fa(counts["outside"])} متن می‌ماند.'+
               (' تعمیم این نشانه به برنامه‌های دیگر نیاز به شاهد مستقل دارد.' if not counts['outside'] else ''))
        pairs=[]
        for lane,k in select_quotes(d,texts,raw,printed):
            ev=index['evidence'][k]
            if ev['anchor']:
                pairs.append((ev['anchor'],ev['code']))
                continue
            t=texts[k]
            page=pages[t['listing_id']]
            q=quotation(raw[k]['text'],t['context_span'])
            tag='r'+str(len(printed))
            ev.update(anchor=tag,verbatim=bool(q))
            title=('شاهد مخالف' if lane=='counter' else 'شاهد نیاز')+'  •  '+ev['code']+'، '+page['profile']['name']+'، '+SOURCE[page['store']]
            b.card(title,'«'+q+'»' if q else 'برداشت تحلیلی از متن، '+t['reason'],
                   'warm' if lane=='counter' else '',tag,source_link(page))
        if pairs:b.refs('شواهد مشترک',pairs)
        if d['counter']:
            b.card('اثر '+fa(len(d['counter']))+' شاهد مخالف',d['counter_effect'],'warm')
        else:b.card('مرز استدلال',d['counter_gap'],'warm')
        b.card('صفحه و مسیر',sentence(d['screen']+' •',d['flow'],spec['rule']))
        b.refs('طرح فنی',[(technical[i],i)])
        if spec['depends_on']:b.refs('پیش‌نیاز',[(ids[k],k) for k in spec['depends_on']])
        b.section(i+'  •  پذیرش','چطور صحت و ارزش را جداگانه بسنجیم؟',d['feature'] if len(d['feature'])<=68 else tier,'research')
        b.card('شرط پذیرش',sentence(d['acceptance'],d['scenario']),'teal')
        b.refs('بازخوانی شواهد',[(index['evidence'][k]['anchor'],texts[k]['code']) for k in d['support']+d['counter']
                if index['evidence'][k]['anchor']][:3])
        b.card('حالت خالی و خطا',sentence(spec['empty'],spec['error'],spec['recovery'],spec['accessibility']))
        calc=d.get('calculation')
        if calc:
            values=[fa(calc['initial'])+' '+calc['unit']]
            for z in calc['steps']:values.append(z['label']+' '+fa(z['delta']))
            b.card('مثال محاسبه با اعداد فرضی','، '.join(values)+'. نتیجهٔ مورد انتظار، '+fa(calc['expected'])+' '+calc['unit']+'.')
        labels={'success':'مسیر عادی','failure':'خرابی','boundary':'حالت مرزی'}
        for ex in spec['cases']:
            b.card(labels[ex['kind']],sentence(ex['given'],ex['when'],ex['then']))
        b.card('آزمون ارزش و شرط توقف',sentence(d['experiment'],spec['population'],spec['measure'],spec['threshold'],d['stop']),'warm')
        b.card('مسئول و شرط عبور',spec['owner']+'  •  '+spec['release_gate'])
        index['decisions'].append(dict(anchor=ids[i],technical=technical[i],trace=trace[i],
            **{k:d[k] for k in ('id','priority','feature','support','counter')}))


def feasibility(b,study,items,ids,tech):
    b.section('مهندسی','چه چیزی باید از نظر فنی اثبات شود؟',
              'طرح اولیه بر اساس نیازمندی‌هاست. انتخاب نهایی به آزمون نمونه و هزینهٔ اجرا وابسته است.','think')
    views.mark(b,4)
    s=study['system']
    b.card('مرز سامانه',s['boundary'],'teal')
    b.card('داده و چرخهٔ عمر آن',s['data_model'])
    b.card('امنیت و حریم خصوصی',sentence(s['security'],s['privacy']))
    b.card('یکپارچه‌سازی و بهره‌برداری',sentence(s['external'],s['operations']))
    b.card('عامل هزینه و مجهولات',sentence(s['cost_driver'],s['unknowns'],s['verify']),'warm')
    for d in items:
        i=d['id']
        spec=study['specs'][i]
        x=spec['technical']
        b.section(i+'  •  طراحی',d['feature'] if len(d['feature'])<=49 else 'ارزیابی راه‌حل فنی',
                  'پیشنهاد طراحی و گزینهٔ جایگزین','research')
        b.card('گزینهٔ پیشنهادی',x['approach'],'teal',tech[i])
        b.card('گزینهٔ دیگر و هزینهٔ انتخاب',sentence(x['alternative'],x['tradeoff']))
        b.card('قرارداد ورودی و خروجی',x['interface'])
        b.card('صحت و بازیابی',sentence(x['integrity'],x['failure']))
        b.card('وابستگی و آزمون فنی',sentence(x['constraint'],x['verification']))
        ai=spec.get('ai_option')
        if ai:
            b.card('جایگاه هوش مصنوعی',sentence(ai['hypothesis'],ai['baseline'],ai['risk'],ai['comparison'],ai['stop']),'warm')
        b.refs('نیازمندی',[(ids[i],i)])
    if study['quality']:
        if len(study['quality'])>1:b.section('تصمیم مهندسی','چه زمانی نمونه آمادهٔ ارزیابی است؟',
                  'حد پذیرش پیشنهادی و اقدام لازم در صورت شکست آزمون','concern')
        for q in study['quality']:
            b.card(q['attribute']+'  •  '+joined(q['decisions']),sentence(q['scope'],q['method'],q['target'],q['failure']))


def compile_focus(b,receipt,model,ledger,index,brief,items,ids,tech):
    sections=model['sections']
    study=sections['engineering']['study']
    p=model['proposal']
    intent=p['editorial']
    texts=sections['evidence']['experience']
    pages=sections['evidence']['pages']
    competition=sections['competition']
    sources=sections['research']['sources']
    raw={x['evidence_id']:x for x in ledger['selected']}
    index.update(edition='decision',sources=sources,dependencies=model['bindings'],editorial='detailed',
                 analysis=synthesis(pages,texts,competition['publisher'],items),ledger_sha256=fingerprint(ledger))
    for k,t in texts.items():
        require(t['listing_id']==raw[k]['listing_id'],'wrong review identity')
        index['evidence'][k]=dict(code=t['code'],anchor=None,listing=t['listing_id'],context=t['cohort'],
                                  text_sha256=t['locator'][2])
    for k,page in pages.items():
        index['products'][k]=dict(anchor=None,description_sha256=page['description_sha256'],
                                   role=page['application'],receipt_sha256=page['receipt_sha256'])
    x=study['brief']
    b.section('تصمیم محصول','پیش از ساخت چه تصمیمی باید بگیریم؟','پیشنهاد برای گفت‌وگوی محصول، طراحی و مهندسی','think')
    b.card('هدف و روش فعلی',sentence(x['objective'],intent.get('alternative')),'teal')
    b.card('هزینهٔ تصمیم اشتباه',x['consequence'])
    b.card('شرط ادامه',x['go'])
    b.card('مسئول و زمان بازبینی',x['owner']+'  •  '+x['horizon'])
    b.card('مهم‌ترین ریسک',p['risk'],'warm')
    b.refs('بررسی پیشنهادها',[(ids[k],k) for k in study['order']])
    coverage(b,receipt,ledger,index,pages,texts,p['interpretation'])
    landscape(b,p,competition,index,pages,texts,intent)
    findings(b,index,p['interpretation'],intent,p,texts,sources)
    requirements(b,index,items,study,intent,pages,texts,raw,ids,tech,sections['engineering']['trace'])
    feasibility(b,study,items,ids,tech)
    # Preserve complete paragraphs and rebalance short continuation pages.
    book=b.finish()
    index.update(pages=b.anchors,page_count=len(book),
                 chapters=[dict(title=pg['chapter'],page=n) for n,pg in enumerate(book,1) if pg.get('chapter')])
    require([x['title'] for x in index['chapters']]==list(CHAPTERS),'missing chapter')
    index['inspection']=audit(index,pages,texts,raw)
    return book,index,'\n\n'.join(brief)+'\n'

