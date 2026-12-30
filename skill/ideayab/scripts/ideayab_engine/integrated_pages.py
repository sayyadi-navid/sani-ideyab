"""Evidence pages composed before rendering. Selection is for display only."""
from collections import Counter,defaultdict
from html import escape
from .report_pages import fa,ratio,key,keys,ORDER,ROLE,SOURCE
from .adaptive import require

ROLE_FA=dict(zip(ORDER,ROLE))
POWER={'strong':'قوی','medium':'متوسط','small':'کوچک','indeterminate':'نامعین'}
STATE={'publisher_claim':'عبارت منطبق','publisher_denial':'نفی صریح','needs_review':'نیاز به بررسی',
       'conflict':'تعارض','unknown':'نامعلوم','not_coded':'کدگذاری نشده'}
COHORT={'target':'قرینهٔ هدف','unspecified':'زمینه نامعلوم','other':'کار دیگر','peripheral':'بیرون سبد'}
def bounds(x):
    if not x:return 'نامعلوم'
    def f(v):
        return fa(int(v)) if type(v)==float and v.is_integer() else fa(v)
    a,b=x
    if a is None:return 'نامعلوم'
    if b is None:return f(a)+' به بالا'
    return f(a) if a==b else f(a)+' تا '+f(b)

def insights(s,page,add,box,note,table,metrics,name,store):
    research=s['research']
    stat=research['stats']
    ev=s['evidence']
    pages=ev['pages']
    lens=s['competition']['focus']
    comp=s['competition']['publisher']
    contract=comp['contract']
    cards=comp['cards']
    scale=s['competition']['reach']
    listings=scale['listings']
    ledger=ev['experience']
    lookup={x['code']:x for x in ledger.values()}
    rev=[e['interpretation'] for e in ledger.values()]
    asks=[x for x in rev if x['requests']]
    direct={k for k,p in pages.items() if p['application']=='direct'}
    competing={k for k,x in listings.items() if x['peer']=='competition'}
    bucket=[listings[k] for k in competing]
    basket={v['package'] for v in bucket}
    conflicts=[x for x in cards if x['role_conflict']]
    n=len(rev)
    full=stat['full']['n']
    primary=Counter(r['primary'] for r in rev)
    def display(lid):
        import re
        full=pages[lid]['profile']['name'].replace('\u200f','')
        root=re.split(r'[|،(–—]| - ',full)[0].strip()
        return root if len(root)<=24 else root[:23].rsplit(' ',1)[0]+'…' 
    def counts(rows,k='cohort'):
        return Counter(x[k] for x in rows)
    def summary(rows):
        return ' ‌·‌ '.join(t+' '+fa(counts(rows)[k]) for k,t in COHORT.items())
    page('رقابت ‌ / ‌ معیار','چه چیزی انتخاب کاربر را عوض می‌کند؟','رابطه بر پایهٔ کار قابل جایگزینی است. اندازهٔ عرضه و شباهت قابلیت‌ها جداگانه سنجیده می‌شوند.')
    metrics((len(pages),'شرح بررسی‌شده'),(len(cards),'شناسهٔ بسته'),(comp['direct_packages'],'بستهٔ مستقیم پیشنهادی'))
    table(['بُعد','تعریف پرونده'],[[t,contract[k]]for t,k in zip(('مخاطب','موقعیت','نتیجه','جانشینی'),('audience','situation','outcome','substitution'))],[20,80],52,9.5)
    box('مخرج رقابت','در '+fa(len(direct))+' صفحه امکان جانشینی کار اصلی پیشنهاد شده است. با افزودن جایگزین‌های جزئی، سبد به '+fa(len(competing))+' صفحه و '+fa(len(basket))+' بسته می‌رسد. داشتن ویژگی ویژه شرط عضویت نیست.',94,'teal')
    note('قرینهٔ منفی فقط به همان گزاره و همان عامل برمی‌گردد. تعارض حل‌نشده به بررسی می‌رود. صحت کارکرد در این مطالعه آزموده نشده است.',86)
    page('رقابت ‌ / ‌ مصداق','یک شناسه و دو شرح با نقش متفاوت','نمونه‌های زیر برای بازبینی تصمیم‌اند. علت، نقل و شناسهٔ تمام صفحات در نمای بازشوندهٔ سند و دفتر صفحات موجود است.')
    focus=lens.get('listings',list(pages))[:9]
    table(['محصول','منبع','نقش','چرا؟'],[[display(l),store(l),ROLE_FA[pages[l]['application']],pages[l]['application_reason']]for l in focus],
          [19,11,17,53],43,8.85,(1,2))
    box('مرز ادغام',fa(len(conflicts))+' بسته اختلاف نقش دارند. بستهٔ مشترک یک بار در شمار شناسه‌ها می‌آید. ادعا، نسخه، شمارش و متن به همان صفحه می‌مانند. '+next(iter(lens.get('cases',[])),''),109,'teal')
    page('مقیاس مشاهده‌شده ‌ / ‌ چارک‌ها','نصب و دانلود در دو جامعهٔ جدا','مبنای هر ردیف، یک فروشگاه و یک نوع نمایش است. جدول کامل به تفکیک نقش و پوشش در پروندهٔ چارک‌ها آمده است.')
    rows=[]
    for x in scale['statistics']:
        if x['group'] not in ('all','competition','direct'):continue
        group={'all':'کل','competition':'سبد','direct':'مستقیم'}[x['group']]
        rows.append([SOURCE.get(x['store'],x['store'])+' • '+group,fa(x['n'])+' از '+fa(x['total']),*[bounds(v) for v in x['five']]])
    table(['نمونه','معتبر','کمینه','چارک اول','میانه','چارک سوم','بیشینه'],rows,[21,13,12,14,12,14,14],34,8.9,(1,2,3,4,5,6))
    box('روش محاسبه','پس از مرتب‌سازی، جایگاه از صفر برابر نسبت چارک ضرب‌در یک کمتر از حجم نمونه است. میان دو نقطه درون‌یابی خطی می‌کنیم. این محاسبه جداگانه روی کران‌های پایین و بالا اجرا می‌شود.',100)
    box('چرا بازه می‌بینیم؟','کمتر از صد، صفر تا ۹۹ است. مقدار غایب از محاسبه خارج می‌شود. مقدار کوتاه‌شده روی مقیاس نمایش می‌ماند و دقت گرد کردن منبع معلوم نیست. بازهٔ رتبه، تساوی‌ها را هم حفظ می‌کند.',100,'teal')
    note('بازار از برچسب نصب و مایکت از دانلود استفاده کرده است. فعال بودن نصب، کاربر یکتا، فروش و رشد از این برچسب‌ها به دست نمی‌آید.',78)
    page('مقیاس مشاهده‌شده ‌ / ‌ قدرت','قدرت نسبی چقدر به وزن‌ها حساس است؟','مقایسه درون فروشگاه، دسته و گروه مشابه انجام می‌شود. مجاورها جامعهٔ جدا دارند. برای کمتر از هشت صفحه از اعلام طبقه خودداری می‌کنیم.')
    power=counts(bucket,'strength')
    poor=sum('reason' in x for x in bucket)
    metrics((power['strong'],'قوی در سبد'),(power['medium'],'متوسط در سبد'),(power['small'],'کوچک در سبد'))
    body=[]
    for l in focus:
        x=listings[l]
        rank=x['ranks'].get('competition',x['ranks'].get('all'))
        shown=bounds([rank['first'],rank['last']])+' از '+fa(rank['n']) if rank else 'نامعلوم'
        body.append([display(l),store(l),x['label'] or 'نامعلوم',shown,POWER[x['strength']] if x['peer'] else 'بیرون سبد'])
    table(['محصول','منبع','برچسب','رتبه از پایین','قدرت'],body,[27,13,19,23,18],24,9,(1,2,3,4))
    box('شاخص پیشنهادی','۷۰٪ صدک مقیاس و ۳۰٪ صدک تعداد امتیازها. کران پایین دست‌کم ۷۵ یعنی قوی، کران بالا حداکثر ۲۵ یعنی کوچک و کاملاً میان این دو یعنی متوسط. '+fa(power['indeterminate']-poor)+' نامعین و '+fa(poor)+' دارای هم‌گروه اندک‌اند.',103)
    add('text',86,'با تغییر سهم مقیاس به ۶۰ یا ۸۰ درصد، طبقهٔ '+fa(sum(bool(x.get('weight_sensitive')) for x in bucket))+' صفحه از '+fa(len(bucket))+' عضو سبد تغییر می‌کند. رتبه در سبد همان منبع است و برای بیرون سبد از کل منبع می‌آید. رشد بدون تاریخچه نامعلوم است.')
    baseline=research.get('baseline') or {}
    prior=set(baseline.get('previous_listings',[]))
    total=Counter(c['status']for c in comp['cells'])
    page('قابلیت ‌ / ‌ مخرج','از شرح ناشر تا خانهٔ مقایسه','پوشش مرور ماشینی از صحت معنایی جداست. ناشر دربارهٔ محصول خود حرف می‌زند. برای اثبات قابلیت باید آن را در همان نسخه سنجید.')
    metrics((len(comp['axes']),'محور بررسی'),(len(comp['cells']),'خانهٔ صفحه و محور'),(len(pages),'صفحه در جدول'))
    table(['وضعیت','خانه','قاعده'],[[STATE[k],fa(total[k]),v]for k,v in zip(STATE,[
          'گزارهٔ ناشر یا تطبیق پیشنهادی همان بند. نیازمند تأیید معناست.',
          'نفی همان عمل توسط همان عامل، با نقل دقیق',
          'تطبیق ضعیف، شرط یا نفی با مرجع نامعلوم',
          'ادعا و نفی در یک صفحه','مرور انجام شده و گزارهٔ کافی در دست نیست.',
          'بررسی این محور کامل نشده است.'])],[23,13,64],33,9.35,(1,))
    box('فاصله با کدگذاری قبلی','از '+fa(len(direct))+' صفحهٔ مستقیم پیشنهادی، پیش‌تر '+fa(len(direct&prior))+' صفحه در '+fa(len(baseline.get('previous_axes',[])))+' محور کد داشتند. '+fa(len(direct-prior))+' صفحهٔ دیگر قبلاً کدگذاری نشده بودند. اسکن تازه به معنی بازخوانی انسانی یا اثبات نبود قابلیت نیست.',106,'warm')
    note('در پروندهٔ گزاره‌ها، روش استخراج، شروع و پایان عبارت در متن اصلی، نسخه و شناسهٔ صفحه برای بازبینی ثبت شده است.',79)
    page('قابلیت ‌ / ‌ اشتراک و تفاوت','کدام وعده‌ها در شرح‌ها تکرار شده‌اند؟','نمونه‌ای از محورهای مقایسه با مخرج صفحه. شاخص هر خانه، صفحهٔ دارای دست‌کم یک گزارهٔ منطبق است. تفاوت پوشش شرح با تمایز محصول یکی نیست.')
    ag={(a['group'],a['axis']):a for a in comp['aggregates']}
    axes=lens.get('highlights',list(comp['axes']))[:10]
    def totalrow(g,a):
        m=ag.get((g,a))
        return fa(m['claims'])+' از '+fa(m['total']) if m else '—'
    table(['محور','کل','مستقیم','جایگزین','مجاور'],[[comp['axes'][k]]+[totalrow(g,k)for g in ('all','direct','substitute','adjacent')] for k in axes],
          [36,17,17,15,15],29,9.25,(1,2,3,4))
    box('فرض تمایز برای آزمون',s['opportunity']['positioning']['takeaway'],96,'teal')
    box('تفاوت شرح‌ها',fa(sum(bool(c['different_axes'])for c in cards))+' بسته در دو منبع وضعیت متفاوتِ حداقل یک محور دارند. اختلاف یک ادعا با مجهولِ منبع دیگر، نفی آن ادعا محسوب نمی‌شود. هر دو سابقه در جدول هویت حفظ شده‌اند.',99)
    page('متن کاربر ‌ / ‌ دامنه','از نمایش تا شاهد قابل انتساب','متن‌ها از همان برداشت قبلی‌اند. تعداد نویسندگان مستقل، نسخهٔ تجربه و تعداد کل نظرهای قابل دریافت قطعی نیست.')
    au=ev['audit']
    disposition=counts(au['observations'],'status')
    metrics((stat['reviews']['observed'],'ردیف ساختاری'),(full,'متن کامل'),(n,'متن منتخب'))
    table(['مرحله','شمار','تفسیر'],[
        ['نگه‌داشته‌شده برای بررسی',fa(stat['reviews']['held']),'متن کاملِ قابل انتساب برای شمارش فراهم نیست.'],
        ['تکرار در همان دامنه',fa(disposition['duplicate_text_same_scope']),'شناسه در دفتر خام باقی مانده است.'],
        ['انتشار مشابه',fa(disposition['possible_cross_post']),'متن یکسان دوباره به‌عنوان تقاضا شمرده نمی‌شود.'],
        ['صفحه با متن',fa(stat['selected']['listings']),'از '+fa(len(pages))+' صفحهٔ معتبر با یا بدون نظر'],
        ['بسته با متن',fa(stat['selected']['packages']),'از '+fa(len(cards))+' شناسهٔ دارای شرح معتبر'],
        ['پایان نمای قابل مشاهده',fa(stat['reviews']['complete_visible']),'فقط در حد مسیر ثبت‌شده در همان زمان']
    ],[31,13,56],37,9.4,(1,))
    top=counts(rev,'package').most_common(1)
    box('تمرکز نمونه',(fa(top[0][1])+' متن از یک بسته می‌آید. ' if top else '')+'هر متن در هر موضوع یک بار شمرده می‌شود. برچسب‌های متعدد یک متن را به چند نفر تبدیل نمی‌کنند. جدول کامل نظرها زمینه، کد و متن اصلی را کنار هم دارد.',105,'teal')
    note('تفاوت عدد اعلام‌شدهٔ فروشگاه با تعداد متن مشاهده‌شده معادل نظر قابل دریافت نیست. دربارهٔ ادامهٔ صفحه حکم کامل بودن نمی‌دهیم.',79)

    for sign,title,caption in [('+','کاربران چه سودی گزارش کرده‌اند؟','فایده یا تجربهٔ مثبت'),('-','کجا اصطکاک دیده می‌شود؟','مشکل یا نقد')]:
        page('متن کاربر ‌ / ‌ '+caption,title,'هر ردیف یک مضمون است و ستون‌ها متن‌های یکتا در همان مضمون را می‌شمارند. برچسب مثبت و نقد می‌توانند هم‌زمان در یک متن باشند.')
        thematic=defaultdict(list)
        for r in rev:
            for sig in r['signals']:
                if sig.startswith(sign):thematic[sig[1:]].append(r)
        ranked=sorted(thematic.items(),key=lambda x:(-len(x[1]),x[0]))
        table(['مضمون','کل','هدف','نامشخص','سایر','شاهد'],[[research['vocabulary'][k],fa(len(rr)),fa(counts(rr)['target']),fa(counts(rr)['unspecified']),
          fa(counts(rr)['peripheral']+counts(rr)['other']),min(x['code']for x in rr)]for k,rr in ranked[:9]],
          [41,10,11,14,11,13],33,9.25,(1,2,3,4,5))
        box('پوشش این نما','برای خوانایی، نه مضمون پربسامد از '+fa(len(ranked))+' مضمون دارای این علامت نمایش داده شده است. شمارش تمام مضمون‌ها و نشانی تک‌تک متن‌ها در جداول خصوصی است. ارزیابی کلی به قابلیت مشخص نسبت داده نمی‌شود.',103,'teal')
        box('دامنهٔ تفسیر','هدف به قرینهٔ متن برای کاربرد مدنظر نیاز دارد. نامشخص یعنی صفحه در سبد است و سناریوی فرد احراز نشده است. سایر، کار متفاوت یا بیرون سبد را در بر می‌گیرد. نقد کاربر به‌تنهایی نقص نسخهٔ امروز را ثابت نمی‌کند.',98)
    base=[r for r in asks if r['baseline_request']]
    extra=[r for r in asks if not r['baseline_request']]
    page('درخواست ‌ / ‌ مخرج','از درخواست مشخص تا نیاز مخاطب','درخواست مشخص شامل تغییر، رفع مشکل یا رفتار دلخواه است. عبارت مبهم و صرفِ بیان ناراحتی در شمار درخواست وارد نمی‌شود.')
    metrics((len(asks),'متن درخواست مشخص'),(counts(asks,'role')['direct'],'روی صفحات مستقیم'),(counts(asks)['target'],'دارای قرینهٔ هدف در سبد'))
    table(['خانوادهٔ مبنا','کل','هدف','نامشخص','سایر','پیوند'],[
        [key(t['id'])+' · '+t['label'],fa(t['asks']),fa(t['target']),fa(t['unspecified']),fa(t['excluded']),keys(t['features'])]
         for t in research['topics'] if t.get('reference')][:10],[38,10,10,14,10,18],29,9.1,(1,2,3,4,5))
    box('همپوشانی موضوع‌ها',fa(len(base))+' متن دست‌کم یک درخواست در خانواده‌های مبنا دارند. جمع ستون‌ها شمار موضوع است. '+fa(len(extra))+' متن باقی‌مانده به‌صورت جدا تعیین تکلیف شده‌اند. '+summary(asks),99,'teal')
    note('تمام اعداد از بازطبقه‌بندی همان متن‌ها هستند. قرینهٔ هدف را تحلیلگر پیشنهاد داده و هویت یا نسبت واقعی تقاضا در بازار تأیید نشده است.',78)
    page('درخواست ‌ / ‌ بیرون خانواده‌های مبنا','برای درخواست‌های دیگر چه تصمیمی گرفتیم؟','جدول هر متن را یک‌بار، بر حسب زمینه و وجود پیوند پیشنهادی در سطح درخواست می‌شمارد. تصمیم‌های هم‌زمان هر مضمون در دفتر مسیرها آمده است.')
    def linked(x):
        return bool(x['request_families']) and x['cohort'] in ('target','unspecified')
    table(['زمینه','متن','پیوند طراحی','سایر','نحوهٔ استفاده'],[
        [v,fa(len(rr)),fa(sum(map(linked,rr))),fa(sum(not linked(r) for r in rr)),w]
        for (k,v),w in zip(COHORT.items(),['بررسی سناریوی اصلی','الهام، بدون تعمیم به هدف','خارج از نیاز هدف','زمینهٔ مقایسه'])
        for rr in [[x for x in extra if x['cohort']==k]]],[25,11,17,10,37],38,9.4,(1,2,3))
    metrics((len(extra),'متن خارج از مبنا'),(sum(map(linked,extra)),'پیوند برای طراحی'),(sum(x['cohort'] in ('other','peripheral')for x in extra),'صرفاً زمینه'))
    tags=Counter(k for x in extra for k in x['requests'])
    box('مضمون‌های پرتکرار این گروه',' • '.join(research['vocabulary'][k]+' '+fa(v)for k,v in tags.most_common(6)),96)
    box('چطور بازبینی کنیم؟','در دفتر جداگانهٔ این گروه، کد را به جدول سیگنال‌ها ببرید. برای هر برچسب، دلیل بررسی، تعویق یا خروج از دامنه مشخص است. متن فاقد پیوند طراحی به نشانهٔ نبودِ نیاز تبدیل نمی‌شود.',95,'teal')
    note('پرسش محصول این است که کدام کار برای اولین آزمون ضروری است. فراوانی به‌تنهایی اولویت ساخت تعیین نمی‌کند.',74)
    sample=lens.get('reviews',sorted(lookup)[:6])
    for j,h in enumerate(('درخواست چه می‌گوید و چه نمی‌گوید؟','کدام شاهد تصمیم را محدود می‌کند؟')):
        page('متن کاربر ‌ / ‌ نمونهٔ قابل پیگیری',h,'گفتهٔ کاربر با املای اصلی نقل شده است. توضیح جداگانه برداشت تحلیلی است. همهٔ متن‌ها با کد، شناسه و نشانی در دفتر خصوصی قابل بازخوانی‌اند.')
        for code in sample[3*j:3*j+3]:
            e=lookup[code]
            r=e['interpretation']
            title=code+' · '+display(e['listing_id'])+' · '+COHORT[r['cohort']]
            text=e['text'] if len(e['text'])<=340 else 'متن اصلی طولانی است و با همین کد در دفتر کامل درج شده است.'
            box(title,text,139)
        note((lens.get('cases',[])+['تجربهٔ کاربر به‌تنهایی کارکرد محصول یا قصد خرید را اثبات نمی‌کند.']*3)[j+1],93)
    page('طراحی ‌ / ‌ زنجیرهٔ تصمیم','هر پیشنهاد با چه شواهدی باز می‌شود؟','کد نیاز به متن، گزارهٔ ناشر و تصمیم طراحی متصل است. شاهد الهام و ملاحظهٔ مخالف، تضمین اثر و برآورد تقاضا نیستند.')
    table(['قابلیت','متن الهام','ملاحظه','درخواست هدف','نامشخص','صفحه'],[
       [key(f['id'])+' ‌·‌ '+f['name'],fa(len(f['evidence_ids'])),fa(len(f['counter_evidence_ids'])),
        fa(len(f['target_asks'])),fa(len(f['unspecified_asks'])),f['screen']]for f in s['features']['items'][:8]],[28,15,13,17,14,13],31,9.2,(1,2,3,4,5))
    box('چرا ستون‌ها جمع نمی‌شوند؟','یک متن می‌تواند در موضوعی الهام و در موضوع دیگر ملاحظهٔ مخالف باشد. ملاحظه شامل تجربهٔ متفاوت یا نقد راه‌حل است و همیشه رد مستقیم فرضیه نیست. کدهای نیاز و جزئیات در جداول خانواده و مسیر ثبت شده‌اند.',105)
    box('از استنباط تا آزمون','هر پیشنهاد، صفحه، مسیر، تصمیم معماری، معیار پذیرش، آزمون و گام نقشهٔ راه شناسهٔ پیگیری دارد. با تغییر ورودی، پیوندهای قبلی کهنه می‌شوند. مالک باید تصمیم وابسته را دوباره بررسی کند.',100,'teal')
    note('برچسب اولویت انتخاب طراحی است. آزمون‌ها در این سند پیشنهادند. شاهد ناشر، مشاهدهٔ تجربه و فرض قیمت سه نوع دادهٔ متفاوت‌اند.',84)

def appendix(s):
    def e(v):return escape(str(v))
    ev=s['evidence'];pages=ev['pages'];reviews=ev['experience']
    comp=s['competition'];pub=comp['publisher']
    groups=defaultdict(list)
    for c in pub['cells']:groups[c['listing_id']].append(c)
    parts=['<nav id="evidence" class="annex"><h2>دفتر کامل صفحه‌ها و نظرها</h2><p>هر ردیف را باز کنید تا گفتهٔ ناشر، موقعیت نسبی، وضعیت محورهای مقایسه و متن کامل کاربر را جدا ببینید.</p>']
    for lid,p in pages.items():
        m=comp['reach']['listings'][lid]
        head=p['profile']['name']+' · '+SOURCE.get(p['store'],p['store'])+' · '+ROLE_FA[p['application']]+' · '+fa(len(p['review_ids']))+' متن'
        parts.append('<details><summary>'+e(head)+'</summary><bdi dir="ltr">'+e(lid)+'</bdi><p>'+e(p['application_reason'])+'</p>')
        parts.append('<p>برچسب منبع ‌·‌ '+e(m['label'] or 'نامعلوم')+' ‌ ·‌ قدرت ‌·‌ '+e(POWER[m['strength']] if m['peer'] else 'خارج از گروه')+'</p>')
        for g,rank in m['ranks'].items():
            group={'all':'کل','competition':'سبد'}.get(g,ROLE_FA.get(g,g))
            parts.append('<p>'+e(group)+' · رتبهٔ '+e(bounds([rank['first'],rank['last']]))+' از '+e(fa(rank['n']))+' · ربع '+e(bounds(rank['quarter']))+'</p>')
        parts.append('<details><summary>اصل شرح محصول</summary><p style="white-space:pre-wrap">'+e(p['profile']['description'])+'</p></details>')
        for c in groups[lid]:
            parts.append('<details><summary>'+e(pub['axes'][c['axis']])+' · '+e(STATE[c['status']])+'</summary>')
            for q in c['spans']:parts.append('<p>'+e(q['quote'])+'</p>')
            parts.append('</details>')
        parts.append('<p>نماهای تجربه · '+e('، '.join(t+' '+fa(len(p['experience_by_sign'][k]))for k,t in [('+','مثبت'),('-','نقد'),('!','درخواست یا انتظار')]))+'</p>')
        for eid in p['review_ids']:
            r=reviews[eid];x=r['interpretation']
            parts.append('<p><b>'+e(x['code'])+' ‌·‌ '+e(COHORT[x['cohort']])+'</b> ‌ '+e(r['text'])+'</p><p>'+e(x['reason'])+'</p>')
        parts.append('</details>')
    parts.append('<h2>ردیابی نیاز، تصمیم و آزمون</h2>')
    for t in s['research']['topics']:
        parts.append('<details><summary>'+e(key(t['id'])+' · '+t['label']+' ← '+keys(t['features']))+'</summary><p>'+e(t['meaning'])+'</p><p>'+e(t['limit'])+'</p>')
        for field,title in [('support','شاهد الهام'),('counter','ملاحظهٔ مخالف'),('excluded_context','بیرون از دامنهٔ طراحی')]:
            parts.append('<p>'+title+' · '+e('، '.join(sorted(reviews[k]['code']for k in t['evidence'].get(field,[]))) or 'ثبت نشده')+'</p>')
        parts.append('</details>')
    for t in s['prd']['traces']:
        parts.append('<details><summary>'+e(t['kind']+' · '+t['id']+' ← '+keys(t['feature_ids']))+'</summary>')
        parts.append('<p>نیازها · '+e(keys(t['families']))+'</p><p>بازبینی لازم است</p></details>')
    return ''.join(parts)+'</nav>'

