"""One content tree for the portable HTML and optional offline PDF."""
from collections import Counter
from pathlib import Path
import base64
from html import escape
from .adaptive import require
from .product import COMPETITION_WEIGHTS

ORDER=('direct','substitute','adjacent','unrelated_evidenced','related_use_unverified','uncertain')
ROLE=('مستقیم','جایگزین','مجاور','نامرتبط','کاربرد تأییدنشده','نامطمئن')
SOURCE={'bazaar':'بازار','myket':'مایکت'}
LABELS=dict(rival_depth='عمق رقبا',switching_cost='هزینهٔ جابه‌جایی',price_pressure='فشار قیمت',
            feature_saturation='اشباع قابلیت',acquisition_difficulty='دشواری جذب',trust_compliance='اعتماد و انطباق')
DIGITS=str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹')
def fa(x):
    if x is None:return 'نامعلوم'
    return (format(x,',') if type(x) is int else str(x)).translate(DIGITS).replace(',','٬')
def ratio(a,b):
    return fa(f'{100*a/b:.1f}'.replace('.','٫'))+'٪' if b else 'نامعلوم'
def groups(rows,n):
    for j in range(0,len(rows),n):
        yield rows[j:j+n]
def key(x):
    return fa(x.replace('F','ق').replace('V','آ').replace('U','م').replace('N','د').replace('T','ت'))
def keys(a):
    return '، '.join(map(key,a)) or 'آغاز'
def layout(d):
    s=d['sections']
    research=s['research']
    stat=research['stats']
    cov=stat['coverage']
    pages=s['evidence']['pages']
    experience=s['evidence']['experience']
    claims=s['competition']['publisher']
    cards=claims['cards']
    integrated='reach' in s['competition']
    b=s['opportunity']['brief']
    pos=s['opportunity']['positioning']
    comp=s['competition']
    selected=stat['selected']
    direct=stat['by_role']['direct']
    reviews=stat['reviews']
    features=s['features']['items']
    full=stat['full']
    names={lid:c['name'] for c in cards for lid in c['listings']}
    def name(lid):
        return names.get(lid,pages[lid]['profile']['name'].replace('\u200f','').split('،')[0].split('|')[0].split(' - ')[0].strip())
    def store(lid):
        return SOURCE.get(pages[lid]['store'],pages[lid]['store'])
    def ref(e):
        return experience[e]['code']
    def refs(es):
        return '، '.join(ref(e) for e in es)
    book=[]
    def page(part,title,subtitle):
        book.append(dict(part=part,title=title,sub=subtitle,blocks=[]))
    def add(kind,height,*args):
        book[-1]['blocks'].append((kind,height,args))
    def box(title,body,height=91,style='plain'):
        add('box',height,title,body,style)
    def note(body,height=70):
        add('note',height,body)
    def table(head,rows,weights,h=39,size=9.6,center=()):
        require(len(weights)==len(head) and all(len(r)==len(head)for r in rows),'table shape')
        add('table',28+sum(h if isinstance(h,list) else [h]*len(rows)),head,rows,weights,h,size,list(center))
    def metrics(*items):
        add('metrics',74,items)
    page('تصمیم و چشم‌انداز',b['title'],b['idea'])
    label={'VALIDATE':'اعتبارسنجی محدود','HOLD':'تعلیق تصمیم','PIVOT':'تغییر تمرکز'}[b['recommendation']]
    add('decision',101,'توصیهٔ سانی برای این مرحله، '+label,b['summary'],b['recommendation'])
    metrics((claims.get('direct_packages',claims['packages']),'نامزد مستقیم یکتا'),(cov['read'],'شرح معتبر محصول'),(full['n'],'متن کامل نظر'))
    add('pair',101,('فرصت تمایز',b['edge']),('ابهام تعیین‌کننده',b['doubt']))
    add('heading',22,'شدت رقابت و شانس موفقیت')
    add('text',68,'شدت رقابت در دامنهٔ فعلی نامعلوم است. '+b['pressure'])
    note('شرط تغییر تصمیم ‌·‌ '+b['question'],73)

    page('تعریف محصول',b['job'],'صورت مسئله و چشم‌انداز پیشنهادی برای گفت‌وگو با تیم محصول')
    box('ایدهٔ ثبت‌شده',s['scope']['idea'],87,'teal')
    box('چشم‌انداز',b['vision'],79)
    add('pair',125,('مخاطب و فرض شروع',s['scope']['audience']+'. '+b['persona']),('روش فعلی برای مقایسه',b['baseline']))
    box('فرضیهٔ ردشدنی',b['hypothesis'],90)
    box('هدف رفتاری',b['objective'],88,'warm')
    note(b['decision'],78)

    queries=stat['queries']
    records={}
    for q in queries:
        k=q['query']
        dest=records.setdefault(k,{'bazaar':[],'myket':[]})
        dest[q['source']].append(q)
    def added(q):
        if not q:return 'اجرا نشد'
        if any(v['status']!='ok' or v['added'] is None for v in q):return 'ناقص'
        return fa(sum(v['added'] for v in q))
    for chunk in groups(list(records.items()),12):
        page('روش و دامنه','چه چیزی را جست‌وجو کردیم؟',
             'عبارت‌ها از رسید اجرای واقعی خوانده شده‌اند. ستون‌های فروشگاه تعداد فهرست تازه در همان ترتیب جست‌وجو را نشان می‌دهند.')
        body=[[k,added(v['bazaar']),added(v['myket'])] for k,v in chunk]
        table(['متن ثبت‌شده','بازار','مایکت'],body,[71,14,15],[54 if len(x[0])>75 else 26 for x in body],9.3,(1,2))
        metrics((len(queries),'جست‌وجوی انجام‌شده'),(sum(x['count'] or 0 for x in queries),'کارت ثبت‌شده'),(cov['initial'],'فهرست اولیه'))
        box('محدودیت جست‌وجو',('فقط صفحهٔ اول هر عبارت بررسی شده است. ' if all(x['page']==0 for x in queries) else 'شمارهٔ صفحه در پیوست آمده است. ')+
            'ترتیب جست‌وجو در تعداد موارد تازه اثر می‌گذارد. کلید هر فهرست، فروشگاه و شناسهٔ بسته است. شناسایی یک عنوان به معنای خواندن صفحهٔ آن نیست.',85)

    page('بازار و دامنه','از کشف یک نام تا شناخت کاربرد',('ایران ‌·‌ اندروید. ' if (s['scope']['market'],s['scope']['platform'])==('IR','android') else str(s['scope']['market'])+' ‌·‌ '+str(s['scope']['platform'])+' ‌·‌ ')+'نقش هر فهرست بر پایهٔ شرح کامل محصول تعیین شده است. این طبقه‌بندی کارکرد واقعی را تأیید نمی‌کند.')
    metrics((ratio(cov['initial_read'],cov['initial']),'پوشش اولیه'),(ratio(cov['read'],cov['active']),'پوشش صف فعال'),(cov['outstanding'],'فاقد شرح معتبر'))
    roles=stat['listing_roles']
    role_reason=['همپوشانی کار اصلی با ایده','حل تمام یا بخشی از نیاز به روشی دیگر','نیاز نزدیک یا نقش متفاوت','رد با شاهد روشن از شرح','نشانهٔ دامنه بدون احراز کاربری','ابهام نقش، مخاطب یا تعارض متن']
    table(['نقش','فهرست','متن منتخب','تفسیر'],[[ROLE[i],fa(roles.get(k,0)),fa(stat['by_role'][k]['n']),role_reason[i]]for i,k in enumerate(ORDER)],[23,13,15,49],26,9.3,(1,2))
    box('اندازه و وضعیت بازار',pos['market']+' '+pos['sizing'],116)
    recent=[]
    for lid in ([] if integrated else comp['novelty']):
        v=pages[lid]['profile']
        recent.append(name(lid)+'، '+store(lid)+'، '+fa((v.get('published_at') or 'نامعلوم')[:10])+'، برچسب دانلود '+str(v.get('download_label') or 'نامعلوم'))
    if integrated:recent.append(fa(len(comp['novelty']))+' درج حداکثر ۹۰ روزه از '+fa(sum(m['age_days'] is not None for m in comp['reach']['listings'].values()))+' تاریخ معتبر صفحه تا زمان مشاهده')
    box('نشانهٔ عرضهٔ تازه', (' • '.join(recent)+'. ' if recent else '')+pos['entrant'],109,'teal')
    add('text',65,'فهرست فعال با '+fa(cov['additional_discoveries'])+' کشف افزوده به '+fa(cov['active'])+' فهرست رسیده است. '+fa(cov['read'])+' شرح از '+fa(stat['stages'].get('profile',0))+' تلاش پذیرفته شد. مخرج اولیه و فعال با هم عوض نمی‌شوند.')

    if integrated:
        from .integrated_pages import insights
        insights(s,page,add,box,note,table,metrics,name,store)
    else:
        for j,chunk in enumerate(groups(cards,5)):
            page('رقبای مستقیم','چرا کاربر ممکن است برنامه‌اش را نگه دارد؟' if j==0 else 'کدام تفاوت ارزش امتحان کردن دارد؟',
                 'هر ردیف یک شناسهٔ بسته است. نسخه و انتساب هر فروشگاه جدا می‌ماند. ستون آخر شامل محدودیت تجربه و پرسش پیشنهادی تیم است.')
            body=[]
            for card in chunk:
                loc=' • '.join(store(l)+' '+fa(pages[l]['profile'].get('version')) for l in card['listings'])
                body.append([card['name']+'\n'+loc,card['advantage'],card['test']+(' '+refs(card['reviews']) if card['reviews'] else '')])
            table(['نام و نسخهٔ صفحه','وعده و قوت احتمالی','تردید و آزمون بعدی'],body,[21,36,43],79,9.5)
            box('برداشت محصول',pos['action'] if j==0 else pos['failure'],86,'teal')
            add('text',57,'شناسه‌های «ش» به متن منتخب در پیوست همین گزارش اشاره دارند. سکوت یک صفحه یا رضایت کلی، اثبات وجود یا نبود قابلیت نیست.')

        # The publisher grid is not a mutation of the official job/feature matrix.
        axes=claims['axes']
        by_cell={(c['listing_id'],c['axis']):c for c in claims['cells']}
        lids=[lid for c in cards for lid in c['listings']]
        for part in groups(axes,5):
            for batch in groups(lids,14):
                page('جدول اول ‌ / ‌ قابلیت‌های رقبا','کدام وعده‌ها مشترک‌اند؟',
                     'هر «بله» یک قطعهٔ معین در شرح همان نسخه دارد. علامت «؟» نشان می‌دهد شاهد کافی در این کدگذاری نداریم. عملکرد هیچ برنامه‌ای از روی تبلیغ تأیید نمی‌شود.')
                tags=['محور '+fa(axes.index(a)+1) for a in part]
                body=[[name(l)+' · '+store(l)]+['بله' if by_cell[l,a]['quote'] else '؟' for a in part]for l in batch]
                table(['فهرست']+tags,body,[28]+[72/len(part)]*len(part),23,9.0,range(1,len(part)+1))
                known=claims['positive']
                add('text',52,'در کل جدول، '+fa(known)+' خانه با شاهد ناشر و '+fa(claims['unknown'])+' خانهٔ نامعلوم داریم. متن دقیق، نسخه، بازه و رسید هر خانه در فایل مقایسه آمده است.')
                rows=[[fa(i+1)+' · '+a['axis'],fa(a['claims'])+' از '+fa(len(lids)),fa(a['packages'])+' از '+fa(len(cards))]for i,a in enumerate(claims['aggregates']) if a['axis'] in part]
                table(['تعریف محور','فهرست دارای ادعا','بستهٔ دارای ادعا'],rows,[53,24,23],24,9.1,(1,2))

        page('تمایز و جایگزین‌ها','چه چیزی هنوز جای اثبات دارد؟',pos['takeaway'])
        body=[]
        for x in comp['notes']:
            l=x['listing_id']
            body.append([name(l)+'\n'+store(l),'«'+x['quote']+'»',x['reading']])
        table(['صفحه','نقل از شرح ناشر','پرسش مقایسه‌ای'],body,[21,40,39],57,9.35)
        box('راه‌حل‌های جایگزین و مجاور',pos['alternatives'],78)
        box('شرط ورود',pos['failure'],80,'teal')
        add('text',65,'استقلال شرکت‌ها معلوم نیست. یک بسته در دو فروشگاه برای محاسبهٔ تنوع یک بار شمرده می‌شود. شاهد هر صفحه فقط به همان فهرست تعلق دارد.')

        page('کیفیت تجربه','این نظرها حرف چه کسانی را بازتاب می‌دهند؟',
             'متن‌ها به فهرست و فروشگاه قابل انتساب‌اند. استقلال نویسنده، نسخهٔ زمان استفاده و رفع شدن مشکل را از آن‌ها نتیجه نمی‌گیریم.')
        metrics((full['n'],'متن کامل'),(full['distinct'],'رشتهٔ متفاوت'),(selected['n'],'متن منتخب'))
        body=[]
        for k,l in zip(ORDER,ROLE):
            item=stat['by_role'][k]
            body.append([l,fa(stat['full_by_role'][k]['n']),fa(item['n'])]+[fa(item['stars'].get(str(i),0))for i in range(1,6)])
        body.append(['جمع',fa(full['n']),fa(selected['n'])]+[fa(selected['stars'].get(str(i),0))for i in range(1,6)])
        table(['کاربرد','کامل','منتخب','۱','۲','۳','۴','۵'],body,[26,12,12,10,10,10,10,10],25,9.1,range(1,8))
        main=stat['largest_package']
        if main:
            pk,cnt=main[0]
            lead=next(c['name']for c in cards if c['package']==pk)
            box('اگر بستهٔ غالب را کنار بگذاریم',fa(cnt)+' متن از '+fa(direct['n'])+' متن مربوط به رقبای مستقیم به «'+lead+'» تعلق دارد. بدون پرمتن‌ترین فهرست '+fa(direct['n']-stat['largest_listing'][0][1])+' متن و بدون همهٔ فهرست‌های این بسته '+fa(direct['n']-cnt)+' متن می‌ماند. یک تجربهٔ پرتکرار در یک برنامه لزوماً اولویت بازار نیست.',88,'warm')
        box('مرز تفسیر',fa(selected['dated'])+' متن منتخب تاریخ قابل استفاده دارد. قدیمی یا بی‌تاریخ بودن مانع بررسی نبوده است. از '+fa(reviews['eligible'])+' مورد واجد پیگیری، برای '+fa(reviews['confirmed_end'])+' مورد پایان و برای '+fa(reviews['complete_visible'])+' مورد تکمیل مشاهده ثبت شده است. '+s['review']['quality'][1],111)
        add('text',51,'ستاره‌ها برای متن‌های منتخب‌اند. واحد شمارش متن است. صفر در یک رده یعنی نمونه‌ای در آن رده نداریم.')
        topics=research['topics']
        req=[t for t in topics if t['type']=='request']
        mixed=[t for t in topics if t['type']!='request']
        for batch in groups(req,8):
            page('جدول دوم ‌ / ‌ خواسته‌های کاربران','کاربر دقیقاً چه می‌خواهد؟',
                 'فراوانی به شمار شواهدی محدود است که تحلیلگر صریحاً به همان نیاز وصل کرده است. گزیده‌ها عین عبارت کاربرند و غلط‌های نوشتاری آن‌ها حفظ شده است.')
            body=[]
            for t in batch:
                e=experience[t['example']]
                body.append([key(t['id'])+' · '+t['label'],'«'+t['excerpt']+'»',
                             fa(t['count'])+' متن\n'+fa(t['packages'])+' بسته',
                             name(e['listing_id'])+'، '+fa(e['stars'])+' ستاره\n'+refs(t['support'])])
            table(['نیاز','بخشی از یک متن','تعداد','نمونه و شواهد'],body,[24,38,13,25],50,9.15,(2,))
            box('چطور بخوانیم؟','متن‌ها از میان '+fa(selected['n'])+' ردیف منتخب، هدفمند خوانده شده‌اند. کل شواهد ارجاع‌شده در گزارش '+fa(len(experience))+' متن متمایز است. هر متن در هر موضوع یک بار شمرده می‌شود و ممکن است در موضوع دیگری هم شاهد باشد. تعداد کاربران مستقل و فراوانی جمعیتی نامعلوم است.',97,'teal')
            add('text',44,'یک خواستهٔ تاریخی حتی وقتی نسخه معلوم نیست، دلیل پرسیدن سؤال است. نبود امروزِ قابلیت را ثابت نمی‌کند.')
        for batch in groups(req,8):
            page('از خواسته تا نیاز','کدام مشکل را در نمونه پیگیری کنیم؟',
                 'هر ردیف یک تفسیر است. ستون «باقی» تعداد متن‌های همان موضوع پس از حذف بستهٔ غالب آن موضوع را نشان می‌دهد. این آزمون به سوگیری نمونه حساس است.')
            table(['نیاز','رفتار و نتیجهٔ مورد انتظار','حد استناد و تردید','باقی'],[
                [key(t['id']),t['meaning'],t['limit']+(' '+refs(t['counter']) if t['counter'] else ''),fa(t['outside_top_package'])]
                for t in batch],[9,40,42,9],53,9.1,(0,3))
            note(b['priority'],83)
        for batch in groups(mixed,3):
            page('قوت و ضدشاهد','کجا تجربه‌ها با هم اختلاف دارند؟',
                 'روایت‌های زیر برداشت از متن‌های انتخابی است. برای سنجش رضایت یا مقایسهٔ عددی دو فروشگاه، نمونهٔ متوازن و هم‌زمان لازم است.')
            for t in batch:
                loc=experience[t['example']]
                codes=refs(t['support'])+' در برابر '+(refs(t['counter'])or 'ضدشاهد نامعلوم')
                box(t['label']+' ‌·‌ '+name(loc['listing_id'])+' ‌·‌ '+codes,t['meaning']+' '+t['limit'],116,'teal' if t is batch[0] else 'plain')
            box('اثر شواهد تازه بر اولویت',pos['new'],88,'warm')
            add('text',72,'وقتی متن‌های یک محصول در جهات مختلف‌اند، تاریخ، نسخه، راه‌حل موقت و زمینهٔ استفاده باید جدا بررسی شوند. امتیاز بالا می‌تواند همراه درخواست یا انتقاد باشد.')

    page('فشار رقابتی','ورود به این بازار چقدر دشوار است؟',
         'شدت رقابت نامعلوم است. ادعای مشترک در معرفی محصول نشانهٔ تراکم عرضه است. جذب مشتری و ماندگاری از آن قابل محاسبه نیست.')
    pressure=comp['pressure']
    table(['عامل','وزن','مبنای بازماندن'],[[LABELS[k],fa(w)+'٪',pressure['criteria'][k]['rationale']]
                      for k,w in pressure['weights'].items()],[28,12,60],38,9.6,(1,))
    box('روش امتیازدهی','هر محور از صفر برای مانع ناچیز تا ده برای مانع جدی، با مقایسه و منبع مستقل نمره می‌گیرد. وزن ضربدر نمره تقسیم بر ده به امتیاز اضافه می‌شود. برای مجهول، بازهٔ کامل آن وزن را باز می‌گذاریم. پوشش وزنی فعلی '+fa(pressure['coverage_weight_percent'])+'٪ است.',105)
    box('تصمیم با اطلاعات موجود','بدون شواهد کافی در عمق رقبا، اشباع و جذب، عنوان آسان، متوسط یا سخت نمی‌دهیم. بازهٔ ممکن صفر تا صد هیچ طبقه‌ای را پشتیبانی نمی‌کند. دشواری ورود و احتمال موفقیت دو پرسش جدا هستند.',88,'warm')
    note(pos['action'],71)

    for chunk in groups(s['opportunity']['ideas'],4):
        page('جدول سوم ‌ / ‌ پیشنهادهای هوش مصنوعی','کدام ایده را جداگانه بیازماییم؟',
             'همهٔ ردیف‌ها پیشنهاد تحلیلی‌اند. هیچ ردیف به‌عنوان گفتهٔ ناشر، درخواست کاربر یا قابلیت اجراشده شمرده نمی‌شود.')
        table(['ایده و پیوند','منطق طراحی','ریسک','چطور رد شود؟'],
              [[x['name']+'\n'+key(x['feature'])+(' · '+keys(x['topics']) if integrated else ''),x['logic'],x['risk'],x['test']]for x in chunk],[22,30,19,29],85,9.4)
        box('راه ساده‌تر را هم بسنجیم',b['alternative_ai'],89,'teal')
        box('شرط توقف',b['ai_stop'],87)
        add('text',52,'پیشنهاد مستقل از شاهد معتبر جدا می‌ماند. انتخاب میان گزینه‌ها به نتیجهٔ آزمون و هزینهٔ قابل قبول وابسته است.')

    for chunk in groups(features,6):
        page('برنامهٔ محصول ‌ / ‌ اولویت‌ها','کمینهٔ محصول قابل آزمون',b['value'])
        table(['قابلیت','ترتیب','پیش‌نیاز','چرا در این نوبت؟','نیاز'],[
            [key(v['id'])+' · '+v['name'],fa(v['priority'][1:]),keys(v['dependencies']),v['rationale'],keys(v['topics'])]
            for v in chunk],[22,9,13,35,21],46,9.2,(1,2))
        box('مرز نمونه و عرضهٔ احتمالی',b['mvp'],97,'teal')
        box('بیرون از این مرحله',' • '.join(s['features']['non_goals']),86)
        add('text',65,'صفر یعنی پیش‌نیاز ایمنی، یک یعنی آزمون ارزش اصلی و دو یعنی گزینهٔ بعدی. مرحلهٔ فعلی اعتبارسنجی است. ظرفیت، هزینهٔ ساخت و زمان عرضه تعهد نشده‌اند.')
    for chunk in groups(features,3):
        page('نیازمندی‌های محصول ‌ / ‌ داستان‌ها','رفتار قابل قبول پیش از تحویل' if chunk[0]==features[0] else 'از فرضیه تا شرط رد',
             'شناسهٔ قابلیت، صفحه، مالک و معیار پذیرش به هم متصل‌اند. این شروط مشخصات پیشنهادی‌اند و نتیجهٔ اجرای آزمون محصول نیستند.')
        for v in chunk:
            require(len(v['acceptance'])==1,'select a single release criterion per proposed experiment')
            ac=v['acceptance'][0]
            box(key(v['id'])+' ‌·‌ '+v['name']+' ‌ | ‌ صفحهٔ '+v['screen']+' ‌ | ‌ '+v['owner'],
                v['proposal']+'\n'+ 'شرط آزمون ‌·‌ '+ac['given']+'. '+ac['when']+'.\n'+
                'قبولی ‌·‌ '+ac['then']+'\n'+(('پشتیبان طراحی '+fa(len(v['evidence_ids']))+' ‌·‌ ملاحظهٔ مخالف '+fa(len(v['counter_evidence_ids']))+' ‌·‌ درخواست با قرینهٔ هدف '+fa(len(v['target_asks']))) if integrated else
                   ('شاهد الهام ‌·‌ '+refs(v['evidence_ids'])+(' ‌ | ‌ تردید ‌·‌ '+refs(v['counter_evidence_ids']) if v['counter_evidence_ids'] else ' ‌ | ‌ ضدشاهد مستقیمی ثبت نشده است.'))),163,'teal' if v is chunk[0]else 'plain')
        if len(chunk)<3:
            box('اگر این قابلیت جواب نداد',b['pivot'],105,'warm')
        add('text',48,'برآورده‌نشدن شرط قبولی، مانع عبور همان قابلیت است. تغییر تعریف نیاز باید تصمیم و آزمون‌های وابسته را هم باز کند.')

    flow=s['ux']
    page('تجربهٔ کاربر','از اولین ثبت تا برگشت از تصمیم','شماره‌ها راهنمای صفحه‌اند. مسیر اصلی و خطاها باید در همان نمونه و با کنترل کاربر قابل پیمایش باشند.')
    for u in flow:
        box(key(u['id'])+' ‌·‌ '+u['actor']+' ‌ | ‌ '+u['trigger'],' ← '.join(u['steps'])+'\n'+u['accessibility'],91)
    table(['وضعیت']+[key(u['id']) for u in flow],[[caption]+[u['states'][state] for u in flow]
          for state,caption in [('empty','خالی'),('loading','انتظار'),('error','خطا'),('offline','آفلاین'),('success','موفق')]],
          [16]+[84/len(flow)]*len(flow),34,9.1)
    add('text',63,b['flow_note'])

    for chunk in groups(s['acceptance']['timelines'],2):
        page('مثال عددی ‌ / ‌ دادهٔ کاملاً فرضی',b['case_title'],b['case_intro'])
        for x in chunk:
            paths=[x['original'],x['alternative']]
            days=sorted({e['day']for path in paths for e in path['trace']})
            def walk(path):
                bal=x['opening']
                for day in days:
                    bal+=sum(e['delta'] for e in path['trace'] if e['day']==day)
                    yield fa(bal) if bal>=0 else '('+fa(abs(bal))+')'
            add('heading',23,x['label'])
            rows=[]
            for path in paths:
                e=next(v for v in path['trace'] if v['id']==x['move_event'])
                gap=path['first_shortfall']
                rows.append([e['id']+' در روز '+fa(e['day'])]+list(walk(path))+['روز '+fa(gap['day']) if gap else 'ندارد'])
            table(['عامل متغیر']+['روز '+fa(n)for n in days]+['کسری'],rows,[26]+[58/len(days)]*len(days)+[16],34,9.6,range(1,len(days)+2))
        box('تفسیر',b['case_reading'],93,'teal')
        note(b['case_limit'],81)
    eco=s['economics']
    if integrated and not eco['scenarios']['scenarios']:
        page('اقتصاد محصول','چه داده‌ای برای برآورد کم داریم؟','قیمت و اندازهٔ بازار از نصب یا اظهار نظر محاسبه نمی‌شوند.')
        box('محدودیت',eco['scenarios']['reason'],110,'warm')
        box('فرض پیشنهادی',eco['commercial']['offer'],114)
        box('کانال آزمون',eco['commercial']['channel'],111)
        note(eco['commercial']['caveat'],85)
    for part in groups(eco['scenarios']['scenarios'],4):
        page('اقتصاد محصول','از چه کسی، برای چه ارزشی؟','هزینه و ریزش را تغییر می‌دهیم تا حداقل مشتری لازم را محاسبه کنیم. داده‌ای برای پیش‌بینی فروش نداریم.')
        add('pair',115,('فرض پرداخت',eco['commercial']['offer']),('خریدار و کانال',eco['commercial']['channel']))
        add('heading',23,'سربه‌سر ماهانه در یک گروه با اندازهٔ ثابت')
        table(['سناریو','متغیر','ریزش','حاشیه','قبل از جذب','با جایگزینی'],
              [[p['name'],fa(p['variable_per_paid']),ratio(p['churn_bps'],10000),
                fa(p['unit_contribution_before_cac']),fa(p['static_break_even_paid_before_cac']),
                fa(p['replacement_break_even'])]for p in part],[17,16,13,16,18,20],34,9.5,(1,2,3,4,5))
        a=part[0]
        add('text',85,'مبالغ به تومان و دو ستون آخر تعداد پرداخت‌کنندگان لازم‌اند. قیمت ماهانه '+fa(a['price'])+'، کارمزد '+ratio(a['payment_fee_bps'],10000)+'، هزینهٔ ثابت '+fa(a['fixed_monthly'])+' و جذب هر مشترک '+fa(a['cac_per_new'])+' فرض شده است.')
        box('چرا سربه‌سر تغییر می‌کند؟','حاشیهٔ واحد از کسر کارمزد و هزینهٔ متغیر از قیمت حاصل می‌شود. برای حفظ اندازهٔ گروه، نرخ ریزش ضربدر هزینهٔ جذب را هم کم می‌کنیم. هزینهٔ ثابت بر حاشیهٔ مثبت تقسیم و رو به بالا گرد می‌شود. اگر حاشیه مثبت نباشد، سربه‌سر ناممکن است.',104,'teal')
        add('text',66,eco['commercial']['caveat'])
    eng=s['engineering']
    page('ریسک و امکان‌سنجی','کجا باید جلوی خطا را بگیریم؟','انتخاب‌های فنی زیر برای نمونه پیشنهاد می‌شوند. احراز امنیت، سیاست پلتفرم و مجوز داده پیش از پایلوت لازم است.')
    table(['پیوند','تصمیم پیشنهادی','گزینهٔ دیگر','هزینه یا پیامد'],
          [[keys(row['feature_ids']),row['decision'],row['alternative'],row['tradeoff']]for row in eng['architecture']],
          [16,28,22,34],70,9.4)
    for i,t in [('security','امنیت'),('privacy','حریم خصوصی'),('testing','کنترل کیفیت'),('operations','بازیابی')]:
        box(t,eng[i],68,'teal' if i=='privacy' else 'plain')
    page('نقشهٔ راه','تصمیم بعدی با کدام شاهد عوض می‌شود؟','این توالی از آزمون مسئله به عرضهٔ مشروط می‌رسد. هیچ اقدام یا زمان‌بندی به‌طور خودکار مجاز نشده است.')
    for step in s['roadmap']:
        box(step['name']+' ‌ | ‌ '+step['owner'],step['exit_gate']+'\n'+keys(step['feature_ids'])+' ‌ | ‌ آزمون‌ها ‌ '+keys(step['validation_ids']),93)
    box('ادامه یا تغییر تمرکز',b['pivot'],92,'warm')
    box('تعهد به ساخت',b['build'],84)
    add('text',56,'برنامهٔ زمانی پس از مشخص‌شدن ظرفیت فنی، رضایت کاربران و هزینهٔ آزمون تعیین می‌شود.')
    page('اعتبارسنجی ‌ / ‌ پیشنهاد اجرا','چه نتیجه‌ای برای ادامه کافی است؟','آستانه‌ها پیش از اجرا به تأیید مالک نیاز دارند. شمارهای پیشنهادی برای یادگیری اولیه‌اند و برآورد آماری جامعه نیستند.')
    table(['آزمون و مسئول','روش','شرط موفقیت','توقف یا تغییر'],[
        [key(v['id'])+' · '+v['owner']+'\n'+keys(v['feature_ids']),v['method'],v['success'],v['stop']]
        for v in s['acceptance']['validation']],[17,34,22,27],83,9.25)
    box('نتیجهٔ پیشنهادی ‌·‌ '+label,b['decision'],85,'teal')
    note(b['question'],71)
    for chunk in groups([] if integrated else list(experience),17):
        page('پیوست خصوصی ‌ / ‌ شواهد تجربه','راهنمای بازخوانی نظرها',
             'کد شاهد در متن و خروجی منبع یکی است. ستون آخر دوازده نویسهٔ انتهایی شناسهٔ شاهد است. زمان خام و نسخهٔ تجربه ممکن است نامعلوم باشند.')
        table(['کد','محصول','فروشگاه','ستاره','تاریخ منبع','ردیف شاهد'],
              [[ref(eid),name(e['listing_id']),store(e['listing_id']),fa(e.get('stars')),fa(e['source_date_raw'] or 'نامعلوم'),eid[-12:]]
               for eid in chunk for e in [experience[eid]]],[9,21,12,11,23,24],25,8.9,(0,2,3,4,5))
        box('راه پیگیری','متن کامل ردیف‌های ارجاع‌شده، نشانی، تاریخ برداشت، شناسهٔ تلاش و هش رسید در جدول خصوصی منابع است. شناسهٔ داخلی نشانهٔ هویت نویسنده نیست. اعداد ستاره و تاریخ بر اساس منبع‌اند.',81)
    page('پیوست خصوصی ‌ / ‌ ممیزی','مبنای سند و مرز اختیار',
         'این گزارش بازخوانی تحلیلی یک نقطهٔ ثابت است. هیچ درخواست تازه‌ای ارسال نشده و هیچ انتخابی از سوی کاربر در پرونده ثبت نشده است.')
    metrics((stat['attempts'],'رسید پیشین'),(cov['outstanding'],'فاقد شرح معتبر'),(comp['official']['cell_denominator'],'خانهٔ رسمی تصمیم'))
    table(['مرحله','تعداد','مرز تفسیر'],[
        ['کشف',fa(stat['stages'].get('discovery',0)),fa(stat['active_packages'])+' شناسهٔ بسته در صف فعال، با تفکیک فروشگاه'],
        ['صفحه',fa(stat['stages'].get('profile',0)),fa(cov['read'])+' شرح معتبر و '+fa(cov['gaps'].get('queued',0))+' مورد در صف'],
        ['نظر',fa(stat['stages'].get('review',0)),fa(full['source'].get('bazaar',0))+' متن از بازار و '+fa(full['source'].get('myket',0))+' متن از مایکت'],
        ['تحلیل',fa(selected['n']),fa(selected['listings'])+' فهرست و '+fa(selected['packages'])+' شناسهٔ بسته. استقلال مالک نامعلوم است.']
        ],[21,13,66],35,9.6,(1,))
    box('وضعیت و حدود گزارش',' '.join(s['review']['quality']),108,'warm')
    box('ارجاع نسخهٔ ثابت','رسید ‌ و مدل به هم متصل‌اند. وضعیت پوشش ‌ '+research['gate']+' است.\nشناسه‌های کامل رسید و مدل را در فهرست هش کنار سند تطبیق دهید.',84)
    add('text',63,'این پرونده خصوصی است. برای اشتراک نیاز به بازبینی مجزا دارد. نتیجهٔ رسمی بازار، تأیید حقوقی، داوری انسانی و مجوز ساخت از این سند حاصل نمی‌شود.')
    for p in book[1:]:
        blocks=p['blocks']
        room=557-7*(len(blocks)-1)
        fixed=sum(h for kind,h,_ in blocks if kind in ('metrics','heading','table'))
        loose=sum(h for _,h,_ in blocks)-fixed
        factor=min(1,(room-fixed)/max(1,loose))
        require(factor>=.8, 'report page requires editing')
        p['blocks']=[(kind,h if kind in ('metrics','heading','table') else int(h*factor),a)
                     for kind,h,a in blocks]
    if integrated:book[0]['annex']=True
    return book



def assets(regular,bold,mascot):
    require(bool(regular)==bool(bold),'provide both private weights or neither')
    def read(path, prefix, size):
        f=Path(path)
        require(not f.is_symlink() and f.is_file() and f.stat().st_size<=size,'invalid private asset')
        value=f.read_bytes()
        require(value.startswith(prefix),'asset type mismatch')
        return value
    if not regular:
        fonts=Path(__file__).parent/'fonts'
        regular,bold=fonts/'Vazirmatn-Regular.ttf',fonts/'Vazirmatn-Bold.ttf'
    ttf=(b'\x00\x01\x00\x00', b'OTTO')
    return (read(regular,ttf,5000000) if regular else None,
            read(bold,ttf,5000000) if bold else None,
            read(mascot or Path(__file__).parent/'sani_assets'/'mascot.png',b'\x89PNG\r\n\x1a\n',5000000))

def illustration(pg,files):
    # Pose is chosen by the renderer, never by evidence or by a file name from the host.
    pose=pg.get('pose')
    if pose not in ('aha','research','think','concern','wave','rest'):
        return files[2]
    return (Path(__file__).parent/'sani_assets'/(pose+'.png')).read_bytes()


def html(book,files):
    def encode(data):
        return base64.b64encode(data).decode('ascii')
    css=''.join('@font-face{font-family:Sani;src:url(data:font/ttf;base64,'+encode(x)+');font-weight:'+w+'}' for x,w in zip(files[:2],('400','700')) if x)
    css+="""
*{box-sizing:border-box}body{margin:0;background:#edf3f1;color:#173342;font:10pt/1.78 Sani,Tahoma,Arial,sans-serif}
section{position:relative;max-width:595.28pt;min-height:841.89pt;margin:14pt auto;background:#fbfcfb;padding:0 43pt 82pt;border-top:7pt solid #0c7d76}
header,footer{display:flex;justify-content:space-between;align-items:center;height:58pt;border-bottom:1px solid #d6e3df;font-size:8.35pt;color:#586e79;position:relative}
header strong{font:700 10.5pt Arial,sans-serif;color:#173342}header strong:before{content:' ';display:inline-block;background:#0c7d76;width:10pt;height:10pt;margin-right:7pt;vertical-align:middle}
header:before,footer:before{content:'';position:absolute;top:3pt;right:8pt;width:154pt;height:43pt;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='24' height='28'%3E%3Cpath stroke='%23dbece9' stroke-width='.6' fill='none' d='M6 0h12l6 7-6 7H6L0 7zM0 7l-6 7 6 7h12l6-7M12 21l6 7H6l6-7M24 7l6 7-6 7h-12'/%3E%3C/svg%3E");opacity:.7}
header span,footer span{z-index:1}footer{border-top:1px solid #d6e3df;border-bottom:none;position:absolute;bottom:3pt;left:43pt;right:43pt;align-items:flex-start;padding-top:10pt}
footer:before{left:2pt;right:auto}footer b{position:absolute;right:47%;text-align:center;width:6%;color:#0c7d76}
.eyebrow{color:#0c746e;font-size:8.7pt;font-weight:bold;margin-top:19pt}h1,h2,h3,h4,p{margin:0}
h1,h2{font-size:19pt;line-height:1.6;margin:6pt 0 8pt}h1{font-size:21pt}h3{font-size:13pt}h4{font-size:11.1pt;color:#08756d;margin-bottom:6pt}.sub{color:#536b75;font-size:10pt;min-height:36pt}
.blocks{display:flex;flex-direction:column;gap:12pt;margin-top:14pt}.front .blocks{margin-top:17pt;gap:18pt}
.block{min-height:var(--h)}.box,.decision,.note,.text,.pair>div,.metrics>div{border:.75pt solid #d7e6e1;background:white;border-radius:8pt;padding:10pt 14pt;overflow-wrap:anywhere}
.teal,.note,.decision{background:#eaf5f1}.warm{background:#fdf5e9}.text{background:#f5f7f5;padding:9pt 14pt}.decision{border-left:4pt solid #0c7d76}.decision p{margin-top:10pt}
.pill{float:left;font:700 8.2pt Arial,sans-serif;background:#f3e8d7;padding:5pt 16pt;color:#a75c13;border-radius:2pt}
.metrics,.pair{display:grid;gap:13pt;grid-template-columns:repeat(3,1fr)}.pair{grid-template-columns:1fr 1fr}
.metrics>div{text-align:center;padding:7pt 4pt;font-size:9pt;color:#536b75;display:flex;flex-direction:column;align-items:center;justify-content:center}
.metrics b{font-size:16.5pt;color:#173342}.metrics span{border-bottom:.85pt solid #0c7d76;padding:0 0 3pt;width:76%}
.note{display:flex;justify-content:space-between;align-items:center;gap:12pt}.note h4{font-size:9.7pt;margin-bottom:3pt}.pet{flex:0 0 57pt;height:57pt;background:center/contain no-repeat}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;table-layout:fixed;font-size:var(--size);line-height:1.7}th,td{border:1px solid #dbe6e2;padding:4.4pt 6pt;text-align:right;overflow-wrap:anywhere}
tr{background:white}th{background:#dfeeea;color:#10635e}td:first-child{font-weight:700}tbody tr:nth-child(even){background:#f4f8f7}.num{text-align:center}td.num{font-variant-numeric:tabular-nums}
@media screen and (max-width:680px){body{font-size:15px}section{margin:0 0 15px;padding:0 16px 72px;min-height:0}header,footer{font-size:11px}header strong{font-size:12px}footer{left:16px;right:16px;height:54px}h1,h2{font-size:22px}.sub,.eyebrow{font-size:14px}.pair{grid-template-columns:1fr}.metrics{gap:4px}.metrics>div{padding:7px 2px;font-size:11.5px}.metrics b{font-size:18px}.box,.note,.text,.pair>div,.decision{padding:13px}.pet{flex-basis:53px;height:58px}.block{min-height:0}table{min-width:590px;font-size:13px}.scroll{padding-bottom:5px}.pill{padding:6px;margin-right:6px}.note h4{font-size:14px}}
nav{max-width:595.28pt;margin:8pt auto;padding:6pt 12pt}summary{cursor:pointer;color:#0c675e;font-weight:bold}nav a{display:block;padding:6px 8px;color:#173342}nav a:hover,nav a:focus-visible{background:white}@page{size:A4;margin:0}@media print{nav{display:none}body{background:white}section{margin:0;box-shadow:none;break-after:page}section:last-child{break-after:auto}*{print-color-adjust:exact}.scroll{overflow:visible}.blocks{gap:8pt}.note{padding-block:4pt}.front .blocks{gap:16pt}tr,.box,.note{break-inside:avoid}}
"""
    css+='nav.annex{background:white;overflow-wrap:anywhere;padding:18pt}nav.annex details{padding:5pt;margin:5pt 0;border-top:1px solid #d6e3df}nav.annex p{margin:5pt 0}nav.annex summary{font-weight:bold}@media print{.annex{display:none}}'
    css+='.pet{object-fit:contain;print-color-adjust:exact}'
    css+="""
.flow .blocks{gap:10pt;margin-top:10pt}
.flow .pet{float:left;width:74pt;height:74pt;margin:12pt 0 2pt 9pt}
.flow .story{border:.7pt solid #dae8e4;padding:8pt 14pt;border-radius:6pt;background:white;
font-size:10.5pt;line-height:1.64;overflow-wrap:anywhere;break-inside:avoid}
.flow .story.teal{background:#eaf5f1}.flow .story.warm{background:#fcf4e9}
.flow .story h4{font-size:11pt;margin:0 0 3pt}.flow .story.warm h4{color:#835320}
.flow .blocks{clear:both}.flow .sub{max-width:82%}
.flow a{color:#09635f;text-underline-offset:3px}
.links{display:flex;gap:6pt;align-items:center;flex-wrap:wrap;font-size:9pt;color:#526b74}
.links a{padding:4pt 9pt;background:#e4f2ef;border-radius:5pt;font-weight:700}
.flow :target{outline:2px solid #d79940}
@media screen and (max-width:680px){.flow .story,.flow .story h4,.flow .links{font-size:15px}
.flow .pet{width:62px;height:62px}.flow .sub{max-width:none}.flow .links a{padding:9px}}
@media print{.flow .blocks{gap:6pt}.flow .block{min-height:0}.flow .pet{height:60pt;width:60pt}}
"""
    def e(s):
        return escape(str(s)).replace('\n','<br>')
    def cell(t,x):
        return '<h4>'+e(t)+'</h4><p>'+e(x)+'</p>'
    parts=['<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; font-src data:"><title>سانی | پروندهٔ تصمیم محصول</title><style>'+css+'</style><body>']
    jumps=[f'<a href="#p{i}">{e(pg["chapter"])}</a>' for i,pg in enumerate(book,1) if pg.get('chapter')]
    if jumps:
        parts.append('<nav aria-label="بخش‌های گزارش" class="chapters">'+''.join(jumps)+'</nav>')
    parts.append('<nav aria-label="فهرست"><details><summary>فهرست پرونده</summary>' +
                 ''.join(f'<a href="#p{i}">{fa(i)} ‌·‌ {e(x["title"])}</a>' for i,x in enumerate(book,1))+
                 ('<a href="#evidence">دفتر کامل صفحه‌ها و نظرها</a>' if any(p.get('annex') for p in book) else '')+'</details></nav>')
    def out(txt):
        parts.append(txt)
    for i,pg in enumerate(book,1):
        num=fa(f'{i:02d}')
        tag='h1' if i==1 else 'h2'
        out('<section id="p'+str(i)+'" class="'+('flow' if pg.get('flow') else 'front' if i==1 else 'sheet')+'"><header><span>پروندهٔ تصمیم محصول • خصوصی</span><strong dir="ltr">SANI / IDEYAB</strong></header>')
        if pg.get('flow'):
            out('<img class="pet" alt="سانی" src="data:image/png;base64,'+encode(illustration(pg,files))+'">')
        out('<div class="eyebrow">'+num+' / '+e(pg['part'])+'</div><'+tag+'>'+e(pg['title'])+'</'+tag+'><p class="sub">'+e(pg['sub'])+'</p><div class="blocks">')
        for kind,h,a in pg['blocks']:
            cl=kind+(' '+a[2] if kind in ('story','box') else '')
            dest=(' id="'+e(a[4])+'"') if kind=='story' and a[4] else ''
            out(f'<div class="block {cl}"{dest} style="--h:{h}pt">')
            if kind=='story':
                label=e(a[0])
                if a[5]:
                    label='<a rel="noreferrer" href="'+e(a[5])+'">'+label+' ↗</a>'
                out('<h4>'+label+'</h4><p>'+e(a[1])+'</p>')
            if kind=='links':
                out('<span>'+e(a[0])+'</span>')
                for key,label in a[1]:
                    out('<a href="#'+e(key)+'"><bdi>'+e(label)+'</bdi></a>')
            if kind=='text':out('<p>'+e(a[0])+'</p>')
            if kind=='box':out(cell(a[0],a[1]))
            if kind=='heading':out('<h3>'+e(a[0])+'</h3>')
            if kind=='decision':out('<span class="pill" dir="ltr">'+e(a[2])+'</span><h3>'+e(a[0])+'</h3><p>'+e(a[1])+'</p>')
            if kind=='pair':
                for t,x in a:out('<div>'+cell(t,x)+'</div>')
            if kind=='metrics':
                for v,k in a[0]:out('<div><b>'+e(fa(v))+'</b><span>'+e(k)+'</span></div>')
            if kind=='note':out('<div>'+cell('یادداشت سانی',a[0])+'</div><img class="pet" alt="سانی" src="data:image/png;base64,'+encode(files[2])+'">')
            if kind=='table':
                heads,rows,weights,heights,sz,cn=a
                out(f'<div class="scroll"><table style="--size:{sz}pt"><colgroup>'+''.join(f'<col style="width:{100*w/sum(weights)}%">' for w in weights)+'</colgroup><thead>')
                for j,row in enumerate([heads]+rows):
                    tag2='td' if j else 'th'
                    out('<tr>')
                    for c,v in enumerate(row):
                        out('<'+tag2+(' class="num"' if c in cn else '')+'>'+('<bdi dir="ltr" style="font-family:monospace">'+e(v)+'</bdi>' if str(v).isascii() else e(v))+'</'+tag2+'>')
                    out('</tr>')
                    if not j:out('</thead><tbody>')
                out('</tbody></table></div>')
            out('</div>')
        out('</div><footer><span>سانی | پروندهٔ تصمیم محصول</span><b>'+num+'</b><span>پیش‌نویس خصوصی</span></footer></section>')
    out('</body></html>')
    return ''.join(parts)


def _share_embedded_fonts(doc):
    """Reuse exact Type0 font graphs in our own HTML box forms only.

    Each box imports its own resource dictionary. Comparing all document
    streams to all others is prohibitive on long evidence appendices.
    A matching name, encoding or font file alone is insufficient: widths,
    glyph maps, descriptors and every linked stream must also agree.
    """
    import hashlib
    import re
    refs = re.compile(r'(?<![\w./])([1-9][0-9]*) 0 R\b')
    signatures = {}
    canonical = {}
    def signature(xref, depth=0):
        if depth > 6:
            raise ValueError('unexpected font graph')
        if xref in signatures:
            return signatures[xref]
        body = doc.xref_object(xref, compressed=True)
        links = []
        def child(match):
            links.append(signature(int(match[1]), depth+1))
            return '\x00'
        body = refs.sub(child, body)
        # Never rewrite a PDF stream or text. Only compare generated objects.
        blob = doc.xref_stream_raw(xref) if doc.xref_is_stream(xref) else None
        key = (body, tuple(links), None if blob is None else hashlib.sha256(blob).digest())
        signatures[xref] = key
        return key
    changed = 0
    for page in doc:
        for fid, ext, kind, name, alias, encoding, form in page.get_fonts(full=True):
            if not form or kind != 'Type0' or not re.fullmatch(r'F[0-9]+',alias):
                continue
            rtype, val = doc.xref_get_key(form, 'Resources')
            if rtype != 'xref':
                continue
            resource = int(val.split()[0])
            path = 'Font/'+alias
            if (doc.xref_get_key(resource,'Font')[0] != 'dict' or
                    doc.xref_get_key(resource,path) != ('xref',str(fid)+' 0 R')):
                continue
            try:
                key = signature(fid)
            except ValueError:
                continue
            prior = canonical.setdefault(key,fid)
            if prior != fid:
                doc.xref_set_key(resource,path,str(prior)+' 0 R')
                changed += 1
    return changed


def searchable(data,files,pdf):
    """Give Vazirmatn's contextual glyphs their logical Persian Unicode values.

    Restrict glyph indices to the two distributed font digests. The mapping only
    changes PDF text extraction. Custom licensed fonts keep their own maps.
    """
    import hashlib
    from unicodedata import normalize
    pinned={'f635fdbea28f265de395ba83b4b1570dcf2f58d13c65469e61903b1c2d2ae723',
            'b69fd4c680b8f3f225feabcc655a2c585d97627b8f5f5c0f9985e894069f3a56'}
    if not all(f and hashlib.sha256(f).hexdigest() in pinned for f in files[:2]):
        return data
    # Stylistic alternates without a scalar cmap entry, from the OFL fonts'
    # uniXXXX glyph names. The bold and regular faces share this order.
    other={'پ':(0x423,0x424,0x425,0x426,0x428,0x429,0x42a,0x42b),
           'ے':(0x452,), 'ۓ':(0x455,),
           'ی':(0x46b,0x46c,0x46d,0x46e,0x470,0x471,0x472,0x473),
           'ب':(0x499,0x49a,0x49c,0x49d),'ت':(0x4a3,0x4a5),'ث':(0x4a9,0x4ab),
           'م':(0x4f3,0x4f5),'ه':(0x4fe,),'ي':(0x506,0x507,0x508,0x509,0x50b,0x50c,0x50d,0x50e)}
    with pdf.open(stream=data,filetype='pdf') as doc:
        seen=set()
        for pg in doc:
            for fid,_,_,name,*_ in pg.get_fonts():
                if fid in seen or name not in ('Vazirmatn Regular','Vazirmatn Bold'):continue
                seen.add(fid)
                f=pdf.Font(fontbuffer=files[int(name.endswith('Bold'))])
                glyphs={f.has_glyph(cp):normalize('NFKC',chr(cp))
                        if 0xfb50<=cp<=0xfdff or 0xfe70<=cp<=0xfefc else chr(cp)
                        for cp in f.valid_codepoints()}
                glyphs.update((i,ch) for ch,ids in other.items() for i in ids)
                pairs=[f"<{i:04X}><{s.encode('utf-16-be').hex()}>" for i,s in sorted(glyphs.items()) if i]
                groups=[pairs[j:j+80] for j in range(0,len(pairs),80)]
                body='\n'.join(f'{len(g)} beginbfchar\n'+'\n'.join(g)+'\nendbfchar' for g in groups)
                kind,value=doc.xref_get_key(fid,'ToUnicode')
                require(kind=='xref','missing PDF character map')
                key=int(value.split()[0])
                raw=doc.xref_stream(key)
                require(b'endcodespacerange' in raw and b'endcmap' in raw,'invalid PDF character map')
                doc.update_stream(key,raw.split(b'endcodespacerange')[0]+b'endcodespacerange\n'+
                                  body.encode('ascii')+b'\nendcmap'+raw.split(b'endcmap')[-1])
        return doc.tobytes(garbage=2,deflate=True)


def print_document(book,files):
    """Vector page layout with local HarfBuzz shaping. No URLs or browser session."""
    try:
        import pymupdf as pdf
    except ImportError as exc:
        raise RuntimeError('optional PDF requires PyMuPDF') from exc
    paper='#fbfcfb'
    ink='#17323f'
    gray='#66797e'
    green='#0c7d76'
    tint='#eaf5f1'
    line='#d7e6e1'
    amber='#ad762e'
    def rgb(x):
        return tuple(int(x[i:i+2],16)/255 for i in (1,3,5)) if x else None
    font=pdf.Archive()
    custom=bool(files[0])
    if custom:
        font.add((files[0],'normal.ttf'))
        font.add((files[1],'bold.ttf'))
    css=("@font-face{font-family:sani;src:url(normal.ttf)}"
         "@font-face{font-family:sani;src:url(bold.ttf);font-weight:bold}" if custom else '')
    css+='*{margin:0;padding:0}body{font-family:'+('sani' if custom else 'sans-serif')+'}'
    doc=pdf.open()
    doc.set_metadata(dict(title='سانی | پروندهٔ تصمیم محصول',author='Sani | IdeYab'))
    image_id=0
    portraits={}
    anchors={}
    links=[]
    def rect(x,y,w,h,fill,border=None,r=0):
        pg.draw_rect((x,y,x+w,y+h),color=rgb(border),fill=rgb(fill),width=.65,
                     radius=min(.48,r/min(w,h)) if r else None)
    def rule(x,y,w,color=line):
        pg.draw_line((x,y),(x+w,y),color=rgb(color),width=.65)
    def text(x,y,w,h,t,size=10.0,bold=False,color=ink,align='right',ltr=False,lh=1.64):
        val=escape(str(t)).replace('\n','<br/>')
        # MuPDF's CSS resolver treats left/right as start/end inside an RTL box.
        if not ltr and align!='center':
            align='left' if align=='right' else 'right'
        sty=f'font-size:{size}pt;color:{color};text-align:{align};line-height:{lh};'
        if bold:sty+='font-weight:bold;'
        lang='ltr' if ltr else 'rtl'
        if ltr:
            sty+='font-family:sans-serif;'
        space,scale=pg.insert_htmlbox((x,y,x+w,y+h),f'<div dir="{lang}" style="{sty}">{val}</div>',
                css=css,archive=font,scale_low=.78)
        if space<0 or (size>=9.0 and size*scale<7.55):
            raise ValueError(f'report block needs shorter text at page {i}, y={int(y)}')
    def honey(x,y,n):
        shape=pg.new_shape()
        for row in range(4):
            for col in range(n):
                px=x+10.4*col+(row%2)*5.2
                py=y+9*row
                shape.draw_polyline([(px,py-6),(px+5.2,py-3),(px+5.2,py+3),
                                     (px,py+6),(px-5.2,py+3),(px-5.2,py-3),(px,py-6)])
        shape.finish(color=rgb('#dceee9'),width=.31)
        shape.commit()
    for i,p in enumerate(book,1):
        pg=doc.new_page(width=595.28,height=841.89)
        rect(0,0,595.28,841.89,paper);rect(0,0,595.28,7,green)
        honey(388,18,15);honey(49,777,17)
        rect(43,33,10,10,green,None,1)
        text(61,26,170,23,'SANI / IDEYAB',10.5,True,ink,'left',True)
        text(268,28,283,20,'پروندهٔ تصمیم محصول • خصوصی',8.3,False,gray)
        rule(43,65,509);rule(43,765,509)
        num=fa(f'{i:02d}')
        text(43,774,508,20,'سانی | پروندهٔ تصمیم محصول',8.1,False,gray)
        text(43,774,508,20,'پیش‌نویس خصوصی',8.1,False,gray,'left')
        text(265,774,65,20,num,9.1,True,green,'center')
        flow=p.get('flow')
        if flow:
            pose=p['pose']
            reuse=portraits.get(pose,0)
            portraits[pose]=pg.insert_image((42,81,132,171),xref=reuse,
                                            stream=None if reuse else illustration(p,files))
        xx,ww=(140,411) if flow else (43,508)
        text(xx,86,ww,20,num+' / '+p['part'],8.4,True,green)
        text(xx,109,ww,39,p['title'],14 if flow and len(p['title'])>39 else 19 if flow else 21 if i==1 else 18.5,True,lh=1.32 if flow else 1.64)
        text(xx,151 if i==1 else 147,ww,41,p['sub'],10.3 if i==1 else 10,False,gray)
        blocks=p['blocks']
        y=192
        gap=max(7,min(23,(553-sum(q[1]for q in blocks))/max(1,len(blocks)-1)))
        cover=(205,326,421,545,581,668)
        for ix,(k,h,a) in enumerate(blocks):
            if flow:gap=10
            elif i==1:y=cover[ix]
            require(y+h<=754,'too many blocks on a printed page '+str(i))
            if k=='story':
                label,body,tone,top,key,url=a
                if key:anchors[key]=(i-1,y)
                rect(43,y,509,h,{'warm':'#fcf4e9','teal':tint}.get(tone,'#ffffff'),line,7)
                text(58,y+8,478,top,label,11,True,green if tone!='warm' else '#8a5118')
                text(58,y+top+10,478,h-top-16,body,10.5)
                if url:
                    links.append((i-1,(55,y+4,539,y+top+8),None,url))
                    rule(450,y+top+5,84,green)
            elif k=='links':
                text(420,y+6,130,24,a[0],9.8,True,gray)
                for j,(dest,label) in enumerate(a[1]):
                    left=355-62*j
                    rect(left,y+2,58,28,tint,line,6)
                    text(left+1,y+6,56,21,label,9.5,True,green,'center',label.isascii())
                    links.append((i-1,(left,y+2,left+58,y+30),dest,None))
            elif k=='decision':
                rect(43,y,509,h,tint,line,8);rect(43,y,4,h,green)
                rect(59,y+13,76,20,'#f3e8d7',None,2)
                text(60,y+14,74,18,a[2],8.2,True,amber,'center',True)
                text(141,y+11,396,27,a[0],13,True)
                text(58,y+47,478,h-53,a[1],10.1)
            elif k=='metrics':
                for j,(value,label) in enumerate(a[0]):
                    x=391-j*174
                    rect(x,y,161,h,'#ffffff',line,6)
                    text(x+6,y+11,149,31,fa(value),16.5,True,ink,'center')
                    text(x+3,y+46,155,17,label,8.8,False,gray,'center')
                    rule(x+28,y+63,105,green)
            elif k=='pair':
                for j,(label,body) in enumerate(a):
                    x=304-j*261
                    rect(x,y,248,h,'#ffffff',line,9)
                    text(x+12,y+12,222,23,label,11.2,True,green)
                    text(x+12,y+40,222,h-46,body,9.7)
            elif k=='heading':
                text(44,y,506,h,a[0],12.9,True)
            elif k=='text':
                rect(43,y,509,h,'#f5f7f5',line,5)
                text(57,y+8,480,h-13,a[0],9.95)
            elif k=='box':
                rect(43,y,509,h,{'warm':'#fcf4e9','teal':tint}.get(a[2],'#ffffff'),line,7)
                text(57,y+7,480,23,a[0],10.95,True,green if a[2]!='warm' else '#8a5118')
                text(57,y+32,480,h-37,a[1],10)
            elif k=='note':
                rect(43,y,509,h,tint,line,6)
                img=min(h-12,57)
                image_id=pg.insert_image((60,y+7,60+img,y+7+img),xref=image_id,stream=files[2] if not image_id else None)
                text(125,y+7,411,21,'یادداشت سانی',9.5,True,green)
                text(125,y+30,411,h-35,a[0],9.6)
            elif k=='table':
                head,rows,weights,heights,size,center=a
                yy=y
                for rowno,row in enumerate([head]+rows):
                    rh=28 if rowno==0 else heights[rowno-1] if isinstance(heights,list) else heights
                    rect(43,yy,509,rh,'#dfefeb' if not rowno else '#ffffff' if rowno%2 else '#f3f8f6',line)
                    xx=552
                    for slot,(col,weight) in enumerate(zip(row,weights)):
                        width=weight*509/sum(weights)
                        xx-=width
                        if slot:pg.draw_line((xx+width,yy),(xx+width,yy+rh),color=rgb(line),width=.5)
                        sz=min(9.4,size) if rowno==0 else size
                        top=5 if rowno==0 else max(3,min(10,(rh-16)/2))
                        txt=str(col)
                        latin=all(ord(z)<128 for z in txt)
                        text(xx+5.25,yy+top,width-10.5,rh-top-2.5,txt,
                             sz,not rowno or slot==0,ink if rowno else '#0c675e',
                             'center' if slot in center else 'right',latin,1.53)
                    yy+=rh
            y+=h+gap
    for page_id,area,dest,url in links:
        if url:
            target=dict(kind=pdf.LINK_URI,uri=url)
        else:
            number,top=anchors[dest]
            target=dict(kind=pdf.LINK_GOTO,page=number,to=pdf.Point(0,top-12))
        doc[page_id].insert_link(dict(target,**{'from':pdf.Rect(area)}))
    toc=[]
    depth=1
    for n,pg in enumerate(book,1):
        if pg.get('chapter'):
            toc.append([1,pg['chapter'],n])
            depth=2
        if pg['part'].startswith('پیوست') and depth==2:depth=1
        toc.append([depth,pg['title'],n])
    doc.set_toc(toc)
    _share_embedded_fonts(doc)
    data=doc.tobytes(garbage=2,deflate=True)
    doc.close()
    return searchable(data,files,pdf)

