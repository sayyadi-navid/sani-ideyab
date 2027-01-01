"""Persian sections over one proposal. Never infer technical facts from a listing."""
from collections import Counter

from .report_pages import fa, SOURCE
from .product_study import CHAPTERS, PRIORITIES


def mark(book,n):
    book.current['chapter']=CHAPTERS[n-1]
    book.current['part']='بخش '+fa(n)+'  •  '+CHAPTERS[n-1]


def executive(b,proposal,study,items,decisions):
    brief=study.get('brief',{})
    b.section('راهنمای تصمیم','مسئله، ارزش پیشنهادی و شرط ادامه',
              'برای بررسی هر تصمیم، از پیوند آن به نیازمندی و از آنجا به اصل شواهد بروید.','think')
    b.card('نتیجه‌ای که باید برای مخاطب تغییر کند',brief.get('objective') or proposal['distinction'],'teal')
    b.card('روش فعلی',proposal.get('editorial',{}).get('alternative'))
    b.card('پیامد تصمیم اشتباه',brief.get('consequence') or proposal['risk'],'warm')
    b.card('شرط پیشنهادی برای ادامه',brief.get('go') or proposal['unresolved'])
    if brief.get('owner'):b.card('مسئول پیشنهادی و زمان بازنگری',brief['owner']+'  •  '+brief['horizon'])
    if not items:
        b.card('تصمیم باز','برای تعریف قابلیت متکی به تجربهٔ مخاطب هدف، شاهد کافی ثبت نشده است. '+proposal['unresolved'])
    for row in items:
        d=row['id']
        b.card(d+'  •  '+PRIORITIES[row['priority']],row['feature'])
        b.refs('بررسی نیاز',[(decisions[d],d)])


GAPS=dict(page_read='شرح معتبر',queued='در صف بررسی',outside_selection='بیرون از انتخاب',
          restricted='محدودیت دسترسی',retry_pending='در انتظار بررسی مجدد',
          unresolved_attempt='نتیجهٔ نامشخص',not_dispatchable='فاقد شرایط دریافت')


def discovery(b,data,selected,full):
    b.section('منشأ شواهد','کدام جست‌وجوها به شواهد تازه رسیدند؟',
              'هر مدخل ترکیب شناسهٔ برنامه و فروشگاه است. یک برنامه می‌تواند در چند جست‌وجو ظاهر شود.','research')
    b.card('وضعیت مدخل‌ها','، '.join(GAPS.get(k,'وضعیت دیگر')+' '+fa(n) for k,n in sorted(data['statuses'].items()))
           or 'هنوز مدخلی برای بررسی نداریم.','teal')
    b.card('روش خواندن نتایج','«تازه» یعنی مدخلی که برای نخستین بار به فهرست افزوده شد. '
           'هم‌پوشانی، تعداد مدخل‌های مشترک با جست‌وجوهای قبلی همان فروشگاه است. '
           'بازده کم یک صفحه برای نتیجه‌گیری دربارهٔ اشباع بازار کافی نیست.')
    for q in data['searches']:
        def count(key):
            return fa(q[key]) if type(q.get(key)) is int else 'نامعلوم'
        msg=('کارت بازگشتی '+count('returned')+'، مدخل تازه '+count('new')+'، مدخل متمایز '+count('distinct')+
             '، هم‌پوشانی '+count('overlap')+'، شرح معتبر '+count('verified')+'، مستقیم یا جایگزین '+count('competitive')+'.')
        if q['status']!='ok':msg+=' دریافت موفق این صفحه احراز نشد.'
        b.card(SOURCE.get(q['source'],'فروشگاه')+'  •  '+str(q['text'])+'  •  صفحهٔ '+
               (fa(q['page']+1) if type(q['page']) is int else 'نامعلوم'),msg)
    for store,n in data['related'].items():
        b.card(SOURCE.get(store,'فروشگاه')+'  •  برنامه‌های مرتبط',fa(n)+' مدخل تازه از پیوندهای مرتبط به فهرست اضافه شد.')
    b.section('کیفیت نمونه','نظرهای قابل استناد چه ویژگی‌هایی دارند؟',
              'توزیع ستاره‌ها فقط به همین متن‌ها مربوط است. امتیازهای بدون متن در این توزیع وارد نمی‌شوند.','think')
    groups=[('متن کامل',full),('متن منتخب',list(selected.values()))]
    if len(full)==len(selected) and full and {r.get('evidence_id') for r in full}==selected.keys():
        groups=[('متن‌های کامل و منتخب',full)]
    for group,rows in groups:
        if not rows:
            b.card(group,'متنی برای محاسبهٔ توزیع ستاره‌ها در دست نیست.')
            continue
        stars=Counter(str(v.get('stars')) for v in rows)
        parts=[fa(k)+' ستاره، '+fa(stars[str(k)])+' متن' for k in range(1,6)]
        other=len(rows)-sum(stars[str(k)] for k in range(1,6))
        if other:parts.append('امتیاز نامعلوم، '+fa(other)+' متن')
        distinct=len({v['text'] for v in rows})
        b.card(f'{group}  •  {fa(len(rows))} مورد','  |  '.join(parts))
        dated=sum(bool(r.get('published_at')) for r in rows)
        versions=sum(bool(r.get('version')) for r in rows)
        meta=[f'{fa(distinct)} متن متمایز ثبت شد.',
              f'تاریخ {fa(dated)} متن قابل پردازش است.' if dated else 'تاریخ قابل پردازش در دست نیست.',
              f'نسخهٔ برنامه برای {fa(versions)} متن مشخص است.' if versions else 'نسخهٔ مورد استفادهٔ نویسندگان مشخص نیست.']
        if versions<len(rows):meta.append('تجربهٔ بدون نسخه را به وضعیت فعلی برنامه نسبت نمی‌دهیم.')
        b.card('یکتایی، زمان و نسخه',' '.join(meta))
    observed=list(data['observations'].values())
    iap=sum(bool(x.get('iap')) for x in observed)
    signal=(f'در {fa(iap)} صفحه از {fa(len(observed))} صفحهٔ قابل بررسی، برچسب پرداخت درون‌برنامه‌ای دیده شد.'
            if iap else 'در این نمونه برچسب پرداخت درون‌برنامه‌ای احراز نشد. شیوهٔ درآمدزایی همچنان نامعلوم است.')
    b.card('نشانه‌های تجاری',signal+' قیمت دریافت برنامه، هزینهٔ استفاده و درآمد ناشر سه شاخص متفاوت‌اند.','warm')


def profile(b,p,s,reach):
    pr=p['profile']
    fields=[('ناشر',pr.get('publisher_name') or s.get('publisher')),('دسته',pr.get('category')),
            ('امتیاز',pr.get('rating')),('تعداد امتیازها',pr.get('rating_count')),
            ('حجم',s.get('size')),('انتشار',pr.get('published_at')),('آخرین تغییر',pr.get('updated_at'))]
    bits=[k+' '+(fa(v) if type(v) in (float,int) else str(v)) for k,v in fields if v is not None and v!='']
    if s.get('iap'):bits.append('دارای برچسب پرداخت درون‌برنامه‌ای')
    if s.get('changes'):bits.append('بخش تغییرات در صفحه دیده شد')
    if s.get('display_count'):bits.append('عدد کنار «تعداد نظرات» '+s['display_count']+'، مستقل از تعداد متن‌های خوانده‌شده')
    if s.get('gallery_elements'):bits.append('تصویر در گالری ثبت شده است. محتوای تصویر ارزیابی نشده است.')
    if s.get('publisher') and pr.get('publisher_name') and s['publisher']!=pr['publisher_name']:
        bits.append('نام متفاوت در صفحه، '+s['publisher'])
    if bits:b.card('مشخصات درج‌شده در فروشگاه','  •  '.join(bits))
    places=[]
    for g,label in [('all','کل فروشگاه در نمونه'),('competition','سبد رقابت')]:
        r=reach.get('ranks',{}).get(g)
        if r:
            lo,hi=r['quarter']
            places.append(label+'، رتبهٔ '+fa(r['first'])+(' تا '+fa(r['last']) if r['first']!=r['last'] else '')+
                          ' از '+fa(r['n'])+'، چارک '+fa(lo)+(' تا '+fa(hi) if lo!=hi else ''))
    if places:b.card('جایگاه از کم به زیاد','  •  '.join(places))


def requirement(b,spec,ids,trace,m,axes):
    if not spec:return
    step='نمونهٔ پیشنهادی' if spec['stage']=='prototype' else 'پس از اعتبارسنجی'
    b.card(step+'  •  مسئول پیشنهادی',spec['owner'])
    b.refs('وابستگی',[(ids[k],k) for k in spec['depends_on']])
    if trace:
        b.card('استقلال شواهد',f'شواهد پشتیبان از {fa(trace["listings"])} صفحه و {fa(trace["packages"])} برنامه آمده‌اند. '
               f'با کنار گذاشتن پرنظرترین برنامهٔ این تصمیم، {fa(trace["outside_largest"])} متن پشتیبان باقی می‌ماند.')
    if spec['topics']:b.card('نشانه‌های متن کاربر','، '.join(m['vocabulary'][t] for t in spec['topics']))
    if spec['axes']:b.card('محورهای مقایسه با عرضهٔ موجود','، '.join(axes[a] for a in spec['axes']))
    b.card('کاربر و نقطهٔ شروع',spec['actor']+'  •  '+spec['trigger'])
    for k,label in [('rule','قاعدهٔ محصول'),('empty','در نبود داده'),('error','هنگام خطا'),
                    ('recovery','بازگشت به کار'),('accessibility','دسترس‌پذیری')]:
        b.card(label,spec[k])
    if spec.get('loading'):b.card('در انتظار پاسخ',spec['loading'])
    kinds=dict(success='مسیر اصلی',failure='خطا',boundary='حالت مرزی',check='رفتار مورد انتظار')
    for i,c in enumerate(spec['cases'],1):
        b.card(kinds[c['kind']]+'  •  معیار '+fa(i),
               'پیش‌شرط  •  '+c['given']+'  |  اقدام  •  '+c['when']+'  |  انتظار  •  '+c['then'],'teal')
    if spec.get('ai_option'):
        option=spec['ai_option']
        b.card('فرضیهٔ استفاده از هوش مصنوعی',option['hypothesis'])
        b.card('راه ساده‌تر برای مقایسه',option['baseline'])
        b.card('خطر و روش سنجش',option['risk']+'  •  '+option['comparison'])
        b.card('شرط کنار گذاشتن این گزینه',option['stop'],'warm')
    b.card('جامعه و شاخص آزمون',spec['population']+'  •  '+spec['measure'])
    b.card('آستانهٔ پیشنهادی',spec['threshold'])
    b.card('شرط عبور از این مرحله',spec['release_gate'],'warm')


def engineering(b,study,items,ids,anchors):
    b.section('مهندسی','برای آزمون ایده چه باید بسازیم؟',
              'راه‌حل‌ها و آستانه‌های این بخش پیشنهاد مهندسی‌اند. نتیجهٔ پیاده‌سازی و اندازه‌گیری باید جداگانه ثبت شود.','think')
    mark(b,4)
    system=study.get('system',{})
    if system and 'data_model' not in system:
        b.card('پرسش باز مهندسی','این طرح، ساختار و چرخهٔ عمر داده را مشخص نمی‌کند. برای هر ورودی، منبع، مجوز نگهداری و رفتار هنگام شکست را پیش از برآورد تعیین کنید.','warm')
    if not system:
        b.card('فاصله تا تصمیم فنی','گزینه‌های معماری و قیود محیط اجرا در این پرونده تعیین نشده‌اند. پیش از برآورد، مسیر اصلی و ریسک خطا را با یک نمونهٔ کوچک بسنجید.','warm')
    for key,label in [('boundary','مرز سامانه و اجزای اصلی'),('data_model','داده‌ها، روابط و چرخهٔ عمر'),
                      ('external','وابستگی‌های بیرونی و قیود پلتفرم'),('security','تهدید و کنترل امنیتی'),
                      ('privacy','حداقل داده، رضایت و حذف'),('operations','پایش و بازیابی'),
                      ('cost_driver','عامل اصلی هزینه'),('unknowns','ابهام مؤثر بر برآورد'),('verify','روش رفع ابهام')]:
        b.card(label,system.get(key))
    for row in items:
        ident=row['id']
        tech=study.get('specs',{}).get(ident,{}).get('technical',{})
        b.section('طراحی فنی  •  '+ident,'گزینه‌های اجرا و هزینهٔ انتخاب',
                  'برای بازخوانی علت انتخاب و معیار پذیرش، به نیازمندی متناظر برگردید.','research')
        b.card(ident+'  •  '+PRIORITIES[row['priority']],row['feature'],'teal',anchors[ident])
        b.refs('نیازمندی',[(ids[ident],ident)])
        for k,label in [('approach','راه‌حل پیشنهادی'),('alternative','راه دیگر'),('tradeoff','دلیل انتخاب و هزینهٔ آن'),
                        ('interface','قرارداد ورودی، خروجی و خطا'),('integrity','قاعدهٔ یکپارچگی داده'),
                        ('failure','خرابی و بازیابی'),('constraint','وابستگی تعیین‌کننده'),('verification','آزمون فنی')]:
            b.card(label,tech.get(k))
        if tech and 'interface' not in tech:
            b.card('پیش از پیاده‌سازی','قرارداد ورودی و خروجی و قاعدهٔ سازگاری داده هنوز تعیین نشده‌اند. خطاهای این مسیر را در نمونه‌ای جداگانه بررسی کنید.','warm')
        if not tech:b.card('ریسک نیازمند بررسی',row['risk'],'warm')
    if study.get('quality'):
        b.section('اعتبارسنجی راه‌حل' if study.get('validation_only') else 'معیارهای غیرعملکردی','چطور کیفیت راه‌حل را بسنجیم؟',
                  'برای هر معیار، شرایط آزمون و پیامد عبور نکردن از آستانه مشخص شده است.','concern')
        for check in study['quality']:
            b.card(check['attribute'],check['scope']+'  •  '+check['method'])
            b.card('هدف پیشنهادی',check['target'],'teal')
            b.card('در صورت شکست',check['failure'],'warm')
            b.refs('دامنهٔ آزمون',[(ids[k],k) for k in check['decisions']])
