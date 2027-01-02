"""Cross-platform installed entry points. All observations and choices are synthetic."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import timedelta

import pymupdf
from routes import fixtures, synthetic, SKILL
from ideayab_engine import delivery as flow, research110 as engine, review_campaign as rc
from ideayab_engine import review_queue as rq, review_runtime as rt
from ideayab_engine.models import fingerprint


def read(path):
    return json.loads(path.read_bytes())


def proposal(folder):
    result = read(folder/'analysis-input.json')
    ledger = read(folder/'ledger.json')
    m=result['interpretation']
    m['contract'].update(outcome='count stock',situation='at a stocktake',substitution='stock ledger')
    m.update(method='Synthetic stock count',axes={'count':'شمارش'},classes={'need':'نیاز'},
             vocabulary={'offline':'شمارش آفلاین'})
    for page in ledger['listings']:
        lid=page['listing_id']
        if lid not in m['pages']:
            assert not page.get('profile')
            continue
        text=page['profile']['description']
        row=m['pages'][lid]
        quote=dict(start=0,end=len(text),quote=text)
        row.update(quotes=[quote],mixed=False,reason='Stock count for shopkeepers',
                   scan='complete',claims=[dict(quote,actor='product',polarity='assert',axis='count')],
                   axes_sha256=fingerprint(m['axes']))
        for q,value in zip(row['judgments'],('same','same','core','viable')):
            q.update(value=value,refs=[0])
    for entry in ledger['selected']:
        eid=entry['evidence_id']
        text=entry['text']
        m['reviews'][eid].update(context='target',context_reason='shopkeeper',primary='need',
            reason='offline comparison',signals=['!offline'],context_span=dict(start=0,end=len(text),quote=text))
    result.update(summary='نمونهٔ آزمایشی برای شمارش کالا',distinction='مقایسهٔ آفلاین',
        risk='امکان ثبت دوباره',economy='تمایل به پرداخت مشخص نیست.',unresolved='ارزیابی دقت در انبار',
        decisions=[dict(id='F1',priority='P0',need='مقایسهٔ موجودی بدون اتصال',
        feature='شمارش محلی',screen='انبار',flow='ثبت و بازخوانی',acceptance='برابری تعداد پس از بازگشایی',
        risk='مقدار کهنه',experiment='قطع و وصل در نمونهٔ آزمایشی',support=list(m['reviews']),
        counter=[],counter_gap='نمونهٔ مخالف کافی نیست.')])
    return result


def study_case(folder):
    """Illustrative product brief with actual dissent in the synthetic capture."""
    a=proposal(folder)
    m=a['interpretation']
    m.update(method='دو صفحه را با معیار شمارش و تطبیق موجودی در فروشگاه مقایسه کردیم.')
    m['contract'].update(situation='هنگام انبارگردانی فروشگاه',outcome='تشخیص اختلاف موجودی',
                         substitution='دفتر ثبت موجودی')
    for page in m['pages'].values():
        page.update(reason='ناشر شمارش و تطبیق موجودی را برای فروشنده معرفی کرده است.')
    d=a['decisions'][0]
    for k,row in m['reviews'].items():
        row.update(context_reason='فروشنده هنگام تطبیق موجودی',reason='مقایسه در زمان قطع اتصال')
        if 'prefer paper' in row['context_span']['quote']:
            row.update(signals=['-offline'],reason='ترجیح دفتر کاغذی به‌دلیل احتمال ثبت دوباره')
            d['support'].remove(k)
            d['counter']=[k]
    d.pop('counter_gap')
    a.update(summary='پیش از ساخت سامانهٔ انبار، ثبت محلی شمارش را در کنار دفتر کاغذی بیازماییم. معیار نخست، حفظ تعداد درست پس از قطع ارتباط است.',
        distinction='در روش پیشنهادی، فروشنده اختلاف را پیش از ترک قفسه می‌بیند و می‌تواند منشأ آن را بررسی کند.',
        risk='دو بار ثبت یک شمارش ممکن است به سفارش اشتباه کالا بینجامد.',
        economy='خریدار احتمالی مدیر فروشگاه است. باید سنجید صرفه‌جویی در زمان بازشماری، هزینهٔ آموزش و پشتیبانی را جبران می‌کند یا خیر.',
        unresolved='همهٔ درخواست‌های مشخص این نمونه به یک تصمیم وصل شده‌اند. دربارهٔ کار هم‌زمان چند فروشنده شاهد کافی نداریم.')
    a['editorial']=dict(question='آیا می‌توان هنگام قطعی به شمارش انبار اعتماد کرد؟',
        rationale='فروشنده به مقایسهٔ شمارش‌ها نیاز دارد. اگر برنامه پس از اتصال دوباره عدد را تغییر دهد، دفتر برای او قابل‌اعتمادتر است.',
        stop='با مشاهدهٔ حتی یک ثبت تکراری، آزمون میدانی را متوقف کنیم.',alternative='ثبت روی کاغذ و تطبیق دستی در پایان شیفت.',
        sequence='ابتدا صحت بازخوانی را بررسی کنیم. سپس زمان یافتن اختلاف را بسنجیم.',
        next_test='دو قفسهٔ هم‌اندازه را به دو روش بشماریم و ترتیب استفاده از روش‌ها را جابه‌جا کنیم.',
        price_test='پس از آزمون، پیشنهاد پایلوت پولی را با قیمت اعلام‌شده به مدیر ارائه کنیم و پذیرش واقعی آن را ثبت کنیم.',
        market_reading='هر دو ناشر شمارش را معرفی کرده‌اند. از شرح آن‌ها نمی‌توان رفتار برنامه را پس از قطع ارتباط تعیین کرد.',
        evidence_limit='این داده‌ها برای آزمون گزارش ساخته شده‌اند و تقاضای بازار را نشان نمی‌دهند.',
        alternatives_test='تعداد اقلام، زمان شروع و اختلاف تعمدی در هر دو روش یکسان باشد.',
        out_of_scope='همگام‌سازی چنددستگاهی و اتصال به سامانهٔ سفارش در نمونهٔ اول جایی ندارند.')
    d.update(feature='ثبت یک‌بارهٔ شمارش',need='فروشنده باید در نبود شبکه، اختلاف شمارش با موجودی ثبت‌شده را تشخیص دهد.',
        screen='برگهٔ شمارش قفسه',flow='انتخاب کالا، ورود تعداد، مشاهدهٔ اختلاف و تأیید ثبت.',
        acceptance='پس از بازگشایی برگه، آخرین تعداد تأییدشده باید بدون افزایش یا کاهش نمایش داده شود.',
        risk='بسته شدن برنامه بین ذخیره و نمایش نتیجه ممکن است کاربر را به ثبت دوباره وادارد.',
        experiment='زمان یافتن اختلاف را با دفتر کاغذی مقایسه کنیم. شرط اولیه، درستی تعداد در هر دو روش است.',
        rationale='پیش از سنجش سرعت، باید معلوم شود که بازگشایی برگه عدد را تغییر نمی‌دهد.',
        counter_effect='ثبت خودکار را به کاربر تحمیل نکنیم. پیش از تأیید، اختلاف و زمان آخرین ثبت را نشان دهیم.',
        scenario='فروشنده ده قلم در دفتر دارد. دو قلم تحویل شده و هشت قلم در قفسه باقی مانده است.',
        stop='در صورت اختلاف با شمارش مرجع، مسیر ذخیره را بازبینی کنیم.',
        calculation=dict(unit='قلم',initial=10,steps=[dict(label='تحویل کالا',delta=-2)],expected=8))
    tech=dict(approach='هر ثبت در یک تراکنش محلی با شناسهٔ یکتا ذخیره شود.',
              alternative='هر بار کل برگه در یک فایل تازه نوشته شود.',
              tradeoff='تراکنش محلی، کنترل هم‌زمانی و بازیابی را ساده‌تر می‌کند ولی برای تغییر ساختار داده به مهاجرت نیاز دارد.',
              interface='فرمان ثبت، شناسهٔ برگه، شناسهٔ کالا، تعداد و کلید درخواست را می‌گیرد. خروجی رسید ثبت یا خطای اعتبارسنجی است.',
              integrity='برای هر کلید درخواست فقط یک نتیجه معتبر است. استفاده از همان کلید با تعداد دیگر باید رد شود.',
              failure='اگر برنامه پیش از نمایش رسید بسته شد، ابتدا نتیجهٔ همان کلید را بازیابی کند.',
              verification='برنامه را پیش و پس از ثبت ببندیم و تعداد سطرها و موجودی نهایی را با مرجع مقایسه کنیم.',
              constraint='دوام تراکنش باید روی دستگاه هدف و در شرایط کمبود فضای ذخیره‌سازی سنجیده شود.')
    spec=dict(actor='فروشنده',trigger='آغاز شمارش یک قفسه',rule='عدد صفر مجاز است و خانهٔ خالی به معنای صفر نیست.',
              empty='تا ورود تعداد، ثبت غیرفعال بماند.',error='در صورت کمبود فضا، پیام ذخیره‌نشدن نمایش داده شود.',
              recovery='پس از آزاد شدن فضا، کاربر بتواند همان ثبت را بررسی و تکمیل کند.',
              accessibility='اختلاف با متن و عدد خوانا اعلام شود و فقط با رنگ مشخص نشود.',
              measure='زمان میانهٔ یافتن اختلاف از شروع شمارش',population='فروشندگانی که اکنون از دفتر استفاده می‌کنند',
              threshold='زمان میانه کمتر از روش کاغذی باشد و خطای شمارش افزایش نیابد.',
              owner='مسئول محصول با همراهی مهندس داده',release_gate='عبور از آزمون قطع ارتباط پیش از ورود به پایلوت.',
              decision_class='safety',depends_on=[],topics=['offline'],axes=['count'],stage='prototype',technical=tech,
              cases=[dict(kind='success',given='هشت قلم در قفسه است.',when='فروشنده عدد هشت را ثبت می‌کند.',then='برگه پس از بازگشایی هشت قلم نشان می‌دهد.'),
                     dict(kind='failure',given='رسید هنوز نمایش داده نشده است.',when='درخواست ثبت دوباره به برنامه می‌رسد.',then='فقط یک ثبت برای همان درخواست وجود دارد.'),
                     dict(kind='boundary',given='قفسه خالی است.',when='فروشنده صفر را وارد می‌کند.',then='صفر با وضعیت شمارش‌شده ثبت می‌شود.')])
    a['study']=dict(schema='product-study/1',specs={'F1':spec},
        brief=dict(objective='تشخیص اختلاف پیش از ترک قفسه.',consequence='سفارش اضافی یا کسری موجودی.',
                   go='پس از اثبات درستی شمارش، مقایسهٔ زمان را آغاز کنیم.',owner='مسئول محصول',horizon='پس از نخستین آزمون قطع ارتباط'),
        system=dict(boundary='رابط شمارش و دفتر محلی روی یک دستگاه اجرا می‌شوند. سرویس مرکزی خارج از نمونه است.',
                    data_model='هر برگه چند ردیف کالا دارد. هر ردیف با شناسهٔ کالا، تعداد، زمان و نسخهٔ ثبت نگهداری می‌شود.',
                    security='با تغییر حساب، دسترسی حساب قبلی به برگه مسدود شود.',privacy='نام فروشنده برای این آزمون لازم نیست. دادهٔ آزمایش پس از تطبیق حذف شود.',
                    operations='تعداد ثبت‌های ناموفق بدون ثبت متن برگه پایش شود. بازیابی از آخرین تراکنش کامل انجام گیرد.',
                    external='آزمون به فضای محلی پایدار و امکان قطع فرایند نیاز دارد.',cost_driver='هزینهٔ اصلی، آزمون بازیابی روی دستگاه‌های متفاوت است.',
                    unknowns='محدودهٔ دستگاه‌ها و اندازهٔ واقعی انبار هنوز روشن نیست.',verify='اندازهٔ متداول برگه را پیش از آزمون بار از فروشنده بپرسیم.'),
        quality=[dict(attribute='دوام ثبت',scope='بستن برنامه در مرز ذخیره‌سازی',target='صفر ثبت تکراری و صفر رسید بدون داده.',
                      method='پس از هر توقف، رسیدها را با ردیف‌های ذخیره‌شده تطبیق دهیم.',failure='پایلوت متوقف و آخرین وضعیت سالم بازیابی شود.',decisions=['F1'])])
    return a


class TrancheOutcome(unittest.TestCase):
    def test_report_requires_a_distinct_proven_end_per_browser_product(self):
        from ideayab_engine.decision_book import verified_list_ends
        row = dict(listing_id='bazaar:test.one', end=True, state='explicit_end',
                   last_outcome='ok', unresolved_chain=False)
        route = dict(depth={'listings':[row, dict(row, listing_id='bazaar:test.two')]},
                     profiles=2, explicit_ends=2, route='observed')
        self.assertEqual(verified_list_ends({'bazaar':route}),2)
        self.assertEqual(verified_list_ends({}),0)
        for change in (dict(end=False),dict(state='more'),dict(unresolved_chain=True),
                       dict(last_outcome='error'),dict(listing_id=row['listing_id'])):
            bad=deepcopy(route)
            bad['depth']['listings'][1].update(change)
            self.assertEqual(verified_list_ends({'bazaar':bad}),0)
        for change in (dict(route='restricted'),dict(profiles=3),dict(excluded=['test.three']),
                       dict(unresolved=1),dict(failed=1),dict(explicit_ends=1)):
            self.assertEqual(verified_list_ends({'bazaar':dict(route,**change)}),0)


class ReportFontSharing(unittest.TestCase):
    """Long books must keep distinct character maps without all-pairs stream comparison."""
    def boxes(self):
        from ideayab_engine import report_pages as pages
        regular,bold=pages.assets(None,None,None)[:2]
        arc=pymupdf.Archive()
        arc.add((regular,'normal.ttf'))
        arc.add((bold,'bold.ttf'))
        css=('@font-face{font-family:sani;src:url(normal.ttf)}'
             '@font-face{font-family:sani;src:url(bold.ttf);font-weight:bold}'
             'body{font-family:sani}')
        doc=pymupdf.open()
        for n in range(4):
            p=doc.new_page()
            for j in range(6):
                y=15+80*j
                p.insert_htmlbox((12,y,520,y+74),
                    f'<div dir="rtl">هزینهٔ دیروز {n} <b>مانده ۱۲۳۴۵</b> / {j}</div>',
                    css=css,archive=arc)
        doc[0].insert_link(dict(kind=pymupdf.LINK_GOTO,page=3,to=pymupdf.Point(0,40),
                                **{'from':pymupdf.Rect(12,550,160,580)}))
        return doc

    def test_same_text_raster_fonts_and_destination_after_compaction(self):
        from ideayab_engine.report_pages import _share_embedded_fonts
        def capture(doc):
            return [(p.get_text(),hashlib.sha256(p.get_pixmap().samples).digest()) for p in doc]
        with self.boxes() as d:
            expected=capture(d)
            self.assertGreater(_share_embedded_fonts(d),0)
            self.assertEqual(_share_embedded_fonts(d),0)
            data=d.tobytes(garbage=2,deflate=True)
        with pymupdf.open(stream=data,filetype='pdf') as d:
            self.assertEqual(capture(d),expected)
            self.assertEqual(d[0].get_links()[0]['page'],3)
            ids={x[0] for p in d for x in p.get_fonts() if 'Vazirmatn' in x[3]}
            self.assertEqual(len(ids),2)

    def test_distinct_unicode_map_is_never_folded(self):
        from ideayab_engine.report_pages import _share_embedded_fonts
        with self.boxes() as d:
            fid=next(f[0] for f in d[1].get_fonts() if f[3]=='Vazirmatn Regular')
            x=int(d.xref_get_key(fid,'ToUnicode')[1].split()[0])
            d.update_stream(x,d.xref_stream(x)+b'\n% distinct generated mapping\n')
            _share_embedded_fonts(d)
            with pymupdf.open(stream=d.tobytes(garbage=2),filetype='pdf') as saved:
                ids={f[0] for p in saved for f in p.get_fonts() if f[3]=='Vazirmatn Regular'}
                self.assertEqual(len(ids),2)


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.home=self.base/'پرونده ۱'
        self.src=self.save('input',synthetic())
        self.plan=self.base/'prepared.json'
        self.fake=self.save('fake',fixtures(synthetic()))
        self.env=os.environ.copy()
        for k in ('PYTHONPATH','IDEAYAB_TRUST_DIR'):
            self.env.pop(k,None)
        self.env.update(IDEAYAB_OUTPUT_ROOT=str(self.base),PYTHONIOENCODING='utf-8')
        self.skill=False

    def save(self,name,content):
        p=self.base/(name+'.json')
        p.write_text(json.dumps(content),encoding='utf-8')
        return p

    def cli(self,*args,ok=True):
        entry=[sys.executable,'-I','-B',SKILL/'sani.py'] if self.skill else ['ideayab']
        result=subprocess.run([*entry,*args],cwd=self.base,env=self.env,timeout=120,capture_output=True)
        self.assertEqual(result.returncode,0 if ok else 2,(args[0],result.stderr[-420:]))
        return json.loads(result.stdout or result.stderr)

    def start(self,*flags):
        p=self.cli('sani-plan',self.src,'--workspace',self.home,'--output',self.plan,*flags)
        self.assertEqual(p['network_calls'],0)
        self.assertFalse(p['grants_authority'])
        self.pin=p['approval_sha256']
        return p

    def run_study(self,pin=None,ok=True):
        return self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',pin or self.pin,
                      '--public-access-confirmed','--fixtures',self.fake,ok=ok)

    def test_multi_family_and_fixed_scope_are_not_interchangeable(self):
        from ideayab_engine import study_scope as scope
        config=synthetic()
        del config['budget']
        p=engine.plan(config)
        config['budget']=scope.proposal(p)
        projected=engine.plan(config)
        market=scope.describe(projected,'market')
        self.assertEqual(market['kind'],'market')
        self.assertGreaterEqual(len(market['families']),2)
        with self.assertRaises(ValueError):scope.describe(projected,'targeted')
        with self.assertRaises(ValueError):scope.describe(engine.plan(synthetic()),'market')
        config['study_frame']=dict(market,profile_capacity=1)
        with self.assertRaises(ValueError):engine.plan(config)
        self.src=self.save('wide',{k:v for k,v in config.items() if k not in ('study_frame','budget')})
        broad=self.start('--study-scope','market','--review-exclude','bazaar:org.example.stock.bazaar')
        self.assertEqual(broad['study_frame'],market)
        self.assertEqual(scope.quarantined(broad['plan']),{'bazaar:org.example.stock.bazaar'})
        self.assertFalse(broad['grants_authority'])

    def test_uneven_reviews_and_cross_store_conflicts(self):
        from ideayab_engine.study_evidence import synthesis,select_quotes,quotation
        pages={'bazaar:a':dict(package='a',application='direct'),
               'myket:a':dict(package='a',application='direct'),
               'myket:b':dict(package='b',application='substitute')}
        cells=[dict(listing_id=k,axis='export',status=x) for k,x in zip(pages,('publisher_claim','publisher_denial','unknown'))]
        ids=list(pages)
        texts={str(n):dict(package=ids[i][-1],listing_id=ids[i],cohort='target' if n<211 else 'unspecified',
                    requests=['save'],signals=['!save','-save']) for n,i in enumerate([0]*208+[1]*2+[2]*3)}
        d=dict(id='F1',support=['0','210'],counter=['209'])
        result=synthesis(pages,texts,dict(cells=cells),[d])
        t,=result['topics']
        self.assertEqual((t['n'],t['packages'],t['outside']),(211,2,1))
        self.assertEqual(len(result['unmapped']),208)
        self.assertEqual(result['features'][0]['counts'],{'conflict':1,'unknown':1})
        raw={k:dict(text='unstable') for k in texts}
        self.assertEqual([x[0] for x in select_quotes(d,texts,raw,set())],['support','counter'])
        self.assertRaises(ValueError,list,select_quotes(dict(d,illustrate={'support':'209'}),texts,raw,set()))
        self.assertIsNone(quotation('do not publish @test',None))
        self.assertIsNone(quotation('a '*200,None))
        self.assertEqual(quotation('a '*200+'some words',dict(quote='some words')),'…some words…')

    def test_new_package_and_undercovered_family_priority(self):
        from ideayab_engine.study_scope import portfolio
        def row(pkg,family,complete=False):
            return dict(listing_id='bazaar:'+pkg,package=pkg,provider='bazaar',
                        observations=[dict(family=family)],profile={'read':True} if complete else None)
        done=[row(str(j),'idea',True) for j in range(6)]
        pending=[row('0','idea'),row('a','idea'),row('b','job')]
        w={r['listing_id']:(1,1,1) for r in pending}
        portfolio(done+pending,pending,w)
        self.assertGreater(w['bazaar:b'],w['bazaar:a'])
        self.assertGreater(w['bazaar:a'],w['bazaar:0'])

    def test_exact_products_from_installed_skill(self):
        self.skill=True
        c=synthetic()
        c['budget']={'requests':1,'seconds':30,'wall_seconds':80,'records':100,
                     'stages':{'profile':1},'per_provider':{'bazaar':1},
                     'resources':{'cards':100,'receive_bytes':2000000,'retain_bytes':2000000}}
        product={'store':'bazaar','package':'org.example.stock.bazaar',
                 'url':'https://cafebazaar.ir/app/org.example.stock.bazaar'}
        c['public_profile_targets']=[product]
        self.src=self.save('restricted',c)
        prepared=self.start()
        self.assertEqual(prepared['plan']['queries'],[])
        self.assertEqual(prepared['plan']['public_profile_targets'],[product])
        result=self.run_study()
        state=read(self.home/'market-state.json')
        self.assertEqual(len(state['receipts']),1)
        self.assertEqual(set(state['registry']),{'bazaar:'+product['package']})
        self.assertEqual(state['receipts'][0]['task']['stage'],'profile')
        self.assertEqual(state['receipts'][0]['status'],'ok')
        from ideayab_engine.execution import target_matches
        t=state['receipts'][0]['task']
        for change in (dict(package='wrong.pkg'),dict(provider='myket'),dict(stage='discovery'),dict(follow_up=True)):
            self.assertFalse(target_matches(state['plan'],dict(t,**change)))
        for change in ([],[product,product],[dict(product,url=product['url']+'?x=1')]):
            with self.assertRaises(ValueError):
                engine.plan(dict(c,public_profile_targets=change))

    def verify(self,receipt):
        p=Path(receipt['pdf'])
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),receipt['pdf_sha256'])
        html=Path(receipt['html']).read_text(encoding='utf-8')
        self.assertIn('data:font/ttf;base64,',html)
        self.assertIn('<img class="pet"',html)
        self.assertIn('dir="rtl"',html)
        with pymupdf.open(p) as doc:
            self.assertTrue(len(doc)>=4)
            self.assertEqual(len(doc),receipt['inspected']['pages'])
            self.assertIn('پرونده',doc.metadata['title'])
            self.assertTrue(doc[0].get_image_info())
            self.assertTrue(any('Vazirmatn' in f for f in receipt['inspected']['fonts']))
            for page in doc:
                self.assertTrue(page.get_text().strip())
                self.assertTrue(page.get_pixmap(matrix=pymupdf.Matrix(.4,.4)).samples)
            self.assertTrue(any(ord(c) in range(1536,1792) for c in doc[0].get_text()))

    def journey(self):
        self.assertEqual(self.cli('sani-workflow',SKILL/'examples/evaluate.json')['questions'],[])
        self.start()
        report=self.run_study()
        self.assertEqual((report['used_requests'],report['additional_owner_choices']),(4,0))
        self.assertNotEqual(report['presentation']['state'],'decision')
        self.verify(report)
        r=self.home/'market-report.json'
        data=read(r)
        self.assertNotIn('نیازمند تأیید مرحله',data['wizard_text'])
        self.assertEqual(len(data['coverage']['rows']),10)
        before=r.read_bytes()
        self.assertEqual(self.run_study()['pdf_sha256'],report['pdf_sha256'])
        analysis=proposal(Path(report['report_dir']))
        invoke=['sani-deliver','--workspace',self.home,'--expect-receipt',report['receipt_sha256']]
        final=self.cli(*invoke,'--analysis',self.save('analysis',analysis))
        self.verify(final)
        self.assertEqual(final['delivery'],'advisory_only')
        self.assertGreater(final['inspected']['pages'],report['inspected']['pages'])
        model=read(Path(final['report_dir'])/'planning-review.json')
        self.assertEqual(model['model_sha256'],final['model_sha256'])
        self.assertEqual(len(model['sections']['evidence']['experience']),10)
        self.assertEqual(model['sections']['features']['items'][0]['priority'],'P0')
        self.assertFalse(model['implementation_authorized'])
        del analysis['interpretation']['reviews'][next(iter(analysis['interpretation']['reviews']))]
        self.cli(*invoke,'--analysis',self.save('broken',analysis),ok=False)
        self.assertEqual(before,r.read_bytes())
        print('DELIVERY', 'skill' if self.skill else 'cli', 'approvals=1 extra=0 entries=4 rows=10',
              'pages=',final['inspected']['pages'],'network=fixture-only',flush=True)

    def test_installed_cli_approval_to_final_report(self):
        self.journey()

    def test_standalone_skill_approval_to_final_report(self):
        self.skill=True
        self.journey()

    def test_refuse_tamper_and_retarget_before_first_dispatch(self):
        self.start()
        self.run_study('0'*64,ok=False)
        original=self.home
        self.home=self.base/'other'
        self.run_study(ok=False)
        self.home=original
        config=read(self.plan)
        config['budget']['requests']+=1
        self.plan=self.save('tampered',config)
        self.run_study(ok=False)
        self.assertFalse((original/'market-report.json').exists())
        self.assertFalse((self.base/'other'/'market-report.json').exists())

    def test_delivery_on_restriction_and_tamper_rejection(self):
        self.start()
        self.fake=self.save('throttled',fixtures(synthetic(),blocked='bazaar'))
        x=self.run_study()
        self.verify(x)
        receipt=read(self.home/'market-report.json')
        self.assertIn('bazaar',receipt['blocked_providers'])
        self.assertEqual(receipt['provider_attempts']['bazaar'],1)
        self.assertEqual(x['presentation']['state'],'blocked')
        p=Path(x['pdf'])
        p.write_bytes(b'changed test artifact')
        self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',x['receipt_sha256'],ok=False)
        self.assertEqual(p.read_bytes(),b'changed test artifact')

    def test_installed_route_preview_and_conditional_grants(self):
        from ideayab_engine import handoff, review_route as route,review_transit
        from ideayab_engine.models import fingerprint as fp
        spec=dict(requests=6,seconds=300,records=300,bytes=6000000,wall_seconds=500)
        caps=self.save('budgets',{'bazaar':spec,'myket':spec})
        x=self.start('--review-budget',caps,'--review-host','test-host','--review-slots','2')
        self.assertEqual(x['maximum']['requests'],16)
        self.assertEqual(x['review_estimate']['bazaar']['available_after_probe']['requests'],5)
        out=self.run_study()
        self.verify(out)
        self.assertIn('پوشش نظرها',Path(out['html']).read_text(encoding='utf-8'))
        values=proposal(Path(out['report_dir']))
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('study',values))
        path=Path(final['report_dir'])/'planning-review.json'
        model=read(path)
        common=['sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
                '--public-access-confirmed','--review-model',path,'--expect-model',model['model_sha256']]
        for skill in (False,True):
            self.skill=skill
            a=self.cli(*common,'--store','bazaar','--review-preview')
            b=self.cli(*common,'--store','myket','--review-preview')
            self.assertEqual(a['costs']['minimum_store_actions'],2)
            self.assertEqual(a['network_calls']+b['network_calls'],0)
            self.assertEqual(b['review_status'],'no_eligible_control')
            self.assertFalse(b['terminal'])
        self.cli(*common,'--store','bazaar','--start-handoff',ok=False)
        receipt=read(self.home/'market-report.json')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=rq.inventory(state,receipt,model,model['model_sha256'])
        q=queue['queue_sha256']
        ids=a['targets']
        now=rc.utc()
        ticket=dict(schema=route.VERSION,parent=self.pin,queue=q,store='bazaar',provider='local',
                    host=None,scope=ids,nonce='0'*32,issued=now.isoformat(),
                    deadline=(now+timedelta(seconds=30)).isoformat(),control=route.CONTROL)
        measure=dict(status='PASS',reason='verified_https_document',protocol='TLS 1.3',http=200,
                     response_bytes=1234,store_health='UNKNOWN',replay=False,requests=1,elapsed_ms=1,store_requests=0)
        proof=dict(ticket=ticket,measurement=measure,host_sha256=fp({}),checked=now.isoformat(),probe_sha256='1'*64)
        probe=dict(adapter=rt.HOST,slots=1,queue_sha256=q,retained={},checked_at=now.isoformat(),probe_sha256='1'*64)
        choice=flow.derive(state,queue,'bazaar',probe,self.pin,proof=proof)
        copy=deepcopy(state)
        flow.activate(copy,choice,self.pin)
        self.assertEqual(copy['budget']['requests'],9)
        self.assertEqual(review_transit.gate(copy['research110']['batches'][-1])['first'],ids[0])
        tampered=deepcopy(choice)
        tampered['route_proof']['measurement']['status']='HOLD'
        self.assertRaises(ValueError,flow.activate,deepcopy(state),tampered,self.pin)
        ticket=route.issue(self.home,state['plan'],q,'bazaar',ids,'handoff')
        host=dict(schema=handoff.VERSION,queue=q,host='test-host',checked=rc.utc().isoformat(),
                  signals=dict.fromkeys(handoff.SIGNALS,'SUPPORTED'),sessions={ids[0]:'tab-a'},proof='a'*64)
        host['proof']=fp([fp(ticket),host['host'],host['checked'],host['sessions'],host['signals'],measure])
        packet=dict(ticket_sha256=fp(ticket),capability=host,measurement=measure)
        proof,host=route.handoff_proof(self.home,state['plan'],q,'bazaar',ids,packet)
        self.assertRaises((ValueError,FileExistsError),route.issue,self.home,state['plan'],q,'bazaar',ids,'local')
        managed=flow.derive(state,queue,'bazaar',None,self.pin,proof=proof,managed=host)
        copy=deepcopy(state)
        flow.activate(copy,managed,self.pin)
        self.assertEqual(handoff.policy(copy['research110']['batches'][-1]),host)
        self.assertEqual(copy['choices'],[])
        self.assertRaises(ValueError,flow.activate,copy,managed,self.pin)
        self.assertEqual(read(self.home/'market-report.json'),receipt)

        # Exercise the installed handoff, including the two durable dispatch fences.
        # Nothing in this test contacts a source or grants a live permission.
        self.synthetic_chain(managed)

    def synthetic_chain(self, managed):
        import time
        from ideayab_engine import handoff, review_route
        cfg=read(self.plan)
        clock=engine.FixtureClock()
        session=engine.run(cfg,self.home,confirmed=True,approved_plan=self.pin,
                           user_choice=managed,fixture=True,clock=clock,sleep=clock.sleep,
                           transport=engine.FixtureTransport(self.fake,clock))
        self.assertEqual(session['status'],'host_required')
        data=read(self.fake)['responses']
        for index,op in enumerate(('open','more')):
            self.skill=bool(index)
            state=engine.operator_state(self.home)
            expected=state.pop('state_sha256')
            t=next(t for t in engine.pending(state) if engine.host_action(t) and engine._can(state,t))
            action=['market-host-next',self.plan,'--workspace',self.home,'--public-access-confirmed',
                    '--expect-state',expected,'--expect-action',t['id'],
                    '--campaign-sha256',managed['plan_sha256']]
            permit=self.cli(*action)
            self.assertTrue(permit['reservation_only'])
            c=permit['command']
            self.assertEqual((c['session'],c['action']),('tab-a',op))
            self.assertEqual(c['budget']['retry'],0)
            if index:
                self.assertTrue(c['previous'])
                self.assertEqual(c['control']['label'],'همه نظرها')
            pre=dict(witness=handoff.witness(c),ready=True,single_use=True,restricted=False,
                     at=rc.utc().isoformat())
            bad=deepcopy(pre)
            bad['witness']['session']='tab-b'
            self.cli('market-handoff-claim','--workspace',self.home,'--preflight',self.save('wrong',bad),ok=False)
            grant=self.cli('market-handoff-claim','--workspace',self.home,'--preflight',self.save('right',pre))
            spend=['market-handoff-spend','--workspace',self.home,'--grant',self.save('grant',grant)]
            fence=self.cli(*spend)
            with self.assertRaises((ValueError,FileExistsError)):
                handoff.spend(self.home,grant)
            dispatch=rc.utc()
            dom=data[c['url']]['body']
            if index:
                row=dom[dom.index('<article'):dom.index('</article>')+10]
                fresh=row.replace('experience 1.', 'experience 6. Newly observed synthetic text.')
                self.assertNotEqual(row,fresh)
                marker='</div><button type="button">همه نظرها</button>'
                self.assertIn(marker,dom)
                dom=dom.replace(marker,fresh+'</div><button disabled type="button">همهٔ نظرها نمایش داده شد</button>')
            start=rc.utc()
            time.sleep(.005)
            end=rc.utc()
            stamp=dispatch.isoformat()
            at=end.isoformat()
            x=dict(witness=handoff.witness(c),dispatch=stamp,status='ok',
                   reads=[dict(at=tm.isoformat(),digest=fingerprint(dom)) for tm in (start,end)])
            marks=dict(started_at=c['started'],host_ready_at=c['started'],deadline=c['deadline'])
            timing=rc.timeline(marks,stamp,at)
            snap=dict(task_id=c['task'],checkpoint_sha256=c['checkpoint'],permit_sha256=c['permit'],
                      status='ok',tool_calls=1,seconds=sum(timing.values()),model_seconds=0,
                      source_receipt=hashlib.sha256(dom.encode()).hexdigest(),captured_at=at,
                      public=True,synthetic=True,session=c['session'],observed_url=c['url'],
                      action=op,dom=dom,prior_cursor=t['prior_cursor'],control=c['control'],document_status=200,
                      action_timing=dict(timing,dispatch_at=stamp,host_ready_at=c['started']))
            meter=dict(fence=fence['fence'],requests=1,wire_bytes=len(dom.encode()),
                       elapsed_ms=max(1,round((end-dispatch).total_seconds()*1000)),adapter='test-host',enforced=True)
            body=dict(handoff=x,snapshot=snap,meter=meter,slot=grant['slot'])
            bad=deepcopy(body)
            bad['handoff']['reads'][0]['digest']='0'*64
            with self.assertRaises(ValueError):
                engine.host_step(cfg,self.home,confirmed=True,response=bad)
            engine.host_step(cfg,self.home,confirmed=True,response=body)
            duplicate=self.cli('market-host-commit',self.plan,self.save('same',body),'--workspace',self.home,
                               '--public-access-confirmed')
            self.assertTrue(duplicate['idempotent'])
            after=engine.operator_state(self.home)
            self.assertEqual(len(after['receipts']),5+index)
            last=after['receipts'][-1]
            self.assertEqual(last['status'],'ok')
            self.assertEqual(last['public_window']['state'],'explicit_end' if index else 'more')
            self.assertEqual(last['public_window']['count'],5+index)
        report=read(self.home/'market-report.json')
        result=review_route.report_status(self.home,report)['bazaar']
        self.assertEqual((result['successful_continuations'],result['explicit_ends']),(1,1))
        self.assertFalse(result['complete_claim'])
        self.assertEqual((result['tls'],result['control_reserved'],result['control_requests']),('pass',1,1))
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',report['receipt_sha256'])
        self.verify(final)
        self.assertEqual((final['used_requests'],final['control_slots_reserved'],final['charged_actions']),(6,1,7))
        ledger=read(Path(final['report_dir'])/'ledger.json')
        self.assertEqual(sum('Newly observed synthetic text' in x['text'] for x in ledger['selected']),1)

    def test_exact_exclusion_prevents_even_the_first_interactive_action(self):
        spec=dict(requests=6,seconds=300,records=300,bytes=6000000,wall_seconds=500)
        flag='bazaar:org.example.stock.bazaar'
        x=self.start('--review-budget',self.save('budgets',{'bazaar':spec}),'--review-exclude',flag)
        self.assertEqual(x['routes']['exclude'],[flag])
        out=self.run_study()
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('judgment',proposal(Path(out['report_dir']))))
        path=Path(final['report_dir'])/'planning-review.json'
        preview=self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
                       '--public-access-confirmed','--review-model',path,'--expect-model',read(path)['model_sha256'],
                       '--store','bazaar','--review-preview')
        self.assertEqual((len(preview['excluded']),preview['targets'],preview['network_calls']),(1,[],0))
        self.assertFalse(preview['terminal'])
        cfg=read(self.plan)
        cfg['delivery']['routes']['exclude']=[]
        self.plan=self.save('tampered',cfg)
        self.run_study(ok=False)

    def test_single_store_bounded_derivation_no_forged_user_choice(self):
        reserve=dict(requests=4,seconds=200,records=200,bytes=4000000,wall_seconds=500)
        spec=self.save('caps',{'bazaar':reserve})
        self.assertEqual(self.start('--review-budget',spec)['maximum']['requests'],8)
        out=self.run_study()
        packet=proposal(Path(out['report_dir']))
        proof=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('judgment',packet))
        model=read(Path(proof['report_dir'])/'planning-review.json')
        receipt=read(self.home/'market-report.json')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=rq.inventory(state,receipt,model,model['model_sha256'])
        probe=dict(adapter=rt.HOST,slots=1,queue_sha256=queue['queue_sha256'],retained={},
                   checked_at=rc.utc().isoformat(),probe_sha256='1'*64)
        choice=flow.derive(state,queue,'bazaar',probe,self.pin)
        self.assertNotIn('user_confirmed',choice)
        bad=deepcopy(choice)
        bad['plan']['delta']['requests']+=1
        with self.assertRaises(ValueError):
            flow.activate(deepcopy(state),bad,self.pin)
        expired=rc.utc()+timedelta(days=10)
        with patch.object(rc,'utc',return_value=expired),self.assertRaises(ValueError):
            flow.activate(deepcopy(state),choice,self.pin)
        with self.assertRaises((ValueError,KeyError)):
            flow.derive(state,queue,'myket',probe,self.pin)
        clock=engine.FixtureClock()
        session=engine.run(read(self.plan),self.home,confirmed=True,approved_plan=self.pin,
                           user_choice=choice,fixture=True,clock=clock,sleep=clock.sleep,
                           transport=engine.FixtureTransport(self.fake,clock))
        self.assertEqual(session['status'],'host_required')
        self.assertFalse(session['choices'])
        events=[e for e in session['events'] if e.get('event')=='within_delivery_authority']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['parent_sha256'],self.pin)
        self.assertEqual(events[0]['plan_sha256'],choice['plan_sha256'])
        self.assertEqual(session['used_requests'],4)
        audited=engine.verify(read(self.home/'market-state.json'))
        self.assertEqual(len(audited['research110']['batches']),2)
        flow.activate(state,choice,self.pin)
        self.assertEqual(len(state['choices']),0)
        self.assertEqual(state['budget']['requests'],8)
        self.assertEqual(len(state['research110']['batches']),2)
        with self.assertRaises(ValueError):
            flow.check_child(state['plan'],state['research110']['batches'],choice)



    def test_page_signals_are_local_observations_and_missing_is_unknown(self):
        from ideayab_engine.study_sources import _Signals, derive
        dom=('<main><div class="app__titleGroup"><div class="app__author">'
             '<a href="/developer/example">ناشر نمونه</a></div>'
             '<div class="app__tags">پرداخت درون‌برنامه‌ای</div></div>'
             '<dl class="app__stat"><dt>حجم</dt><dd>۱۲ مگابایت</dd></dl>'
             '<div class="app__gallery"><img src="never-loaded.png"></div></main>')
        seen=_Signals('bazaar').extract(dom)
        self.assertEqual((seen['size'],seen['publisher'],seen['gallery_elements']),
                         ('۱۲ مگابایت','ناشر نمونه',1))
        self.assertIn('iap',seen)
        self.assertNotIn('iap',_Signals('bazaar').extract('<main><p>پرداخت درون‌برنامه‌ای</p></main>'))
        myket=_Signals('myket').extract('<main><div class="tbl-app-detail">'
            '<div>سازنده <span>ناشر الف</span></div><div>تعداد نظرات <span>۱۰</span></div></div>'
            '<footer>سازنده ناشر ب</footer></main>')
        self.assertEqual(myket['display_count'],'۱۰')
        self.assertEqual(myket['publisher'],'ناشر الف')
        self.assertNotIn('iap',myket)
        entry=dict(task=dict(id='p',stage='profile',listing_id='a',provider='bazaar',package='test.pkg'),
                   pdp_capture=dom,pdp_validation=dict(usable=True),pdp_observed_url='https://example.org')
        p=dict(application='direct',store='bazaar',package='test.pkg',url=entry['pdp_observed_url'],
               receipt_sha256=fingerprint(entry))
        query=dict(task=dict(id='q',stage='discovery',provider='bazaar',query='شمارش',page=1),
                   attempt_id='q',status='ok',returned_cards=2,new_listings=1)
        case=dict(native_page_analysis=dict(worklist=dict(rows=[])),receipts=[query,entry],
                  registry=[dict(listing_id='a',observations=[dict(task_id='q')]*2)])
        data=derive(case,{'a':p})
        self.assertEqual(data['searches'][0]['competitive'],1)
        self.assertEqual(data['observations']['a']['publisher'],'ناشر نمونه')
        entry['pdp_capture']+=' '
        self.assertFalse(derive(case,{'a':p})['observations'])

    def test_product_graph_rejects_drift_and_requires_observable_cases(self):
        from ideayab_engine import product_study as study
        packet=study.blank()
        for keys in ('brief','system'):
            for k in packet[keys]:packet[keys][k]='فرض قابل آزمون '+k
        shape=study.example_shape()
        s=shape['spec']
        s.update({k:'نمونهٔ '+k for k in study.SPEC})
        s.update(topics=['count'],stage='prototype',decision_class='value',
                 technical={k:'روش '+k for k in study.TECH})
        for case in s['cases']:case.update(given='انبار',when=case['kind'],then='مشاهدهٔ نتیجه')
        packet['specs']={'C1':s}
        packet['quality']=[dict(attribute='سلامت',scope='شمارش',target='صفر اختلاف',
                                method='تطبیق دفتر',failure='توقف',decisions=['C1'])]
        rows=[dict(id='C1',priority='P1',support=['a'])]
        args=(rows,dict(a=dict(signals=['!count'])),dict(axes={}))
        self.assertEqual(study.validate(packet,*args)['order'],['C1'])
        for patch in (dict(topics=['wrong']),dict(decision_class='safety'),dict(depends_on=['C1']),
                      dict(cases=s['cases'][:-1]),dict(error=''),dict(axes=['other']),dict(ai_option={'hypothesis':'ایده'})):
            with self.subTest(patch=patch):
                self.assertRaises(ValueError,study.validate,dict(packet,specs={'C1':dict(s,**patch)}),*args)

    def test_real_template_requires_authored_decision_context_without_io(self):
        from ideayab_engine import delivery_analysis as analysis
        from ideayab_engine import decision_book as book
        self.start()
        self.run_study()
        receipt=read(self.home/'market-report.json')
        # Only the template contract is inspected. Never change the case or submit a request.
        receipt['scope']['dataset']='real'
        with patch.object(analysis.product,'bind',return_value={}), \
             patch.object(analysis.product,'reference_index',return_value=({},{})):
            template=analysis.template(receipt)
            self.assertTrue({'question','rationale','stop','price_test','out_of_scope'}<=set(template['editorial']))
            template.update(summary='s',distinction='d',risk='r',economy='e',unresolved='u')
            template.pop('editorial')
            self.assertRaisesRegex(ValueError,'editorial',analysis.build,receipt,template)
        self.assertIsNone(book.source_link(dict(store='bazaar',package='org.example.synthetic',
            url='https://invalid.example/app/org.example.synthetic')))
        self.assertEqual(book.source_link(dict(store='myket',package='org.example.synthetic',
            url='https://myket.ir/app/org.example.synthetic')),'https://myket.ir/app/org.example.synthetic')

    def test_first_open_is_charged_and_needs_its_own_proof(self):
        from ideayab_engine import review_route as route,review_transit as transit
        from types import SimpleNamespace
        spec=dict(requests=2,seconds=120,records=300,bytes=6000000,wall_seconds=240)
        prepared=self.start('--review-budget',self.save('reserve',{'bazaar':spec}))
        self.assertEqual(prepared['review_estimate']['bazaar']['diagnostic_actions'],0)
        self.assertEqual(prepared['review_estimate']['bazaar']['possible_fresh_pairs'],1)
        self.assertEqual(prepared['maximum']['requests'],6)
        out=self.run_study()
        proposal_file=self.save('research',proposal(Path(out['report_dir'])))
        result=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                        '--analysis',proposal_file)
        path=Path(result['report_dir'])/'planning-review.json'
        model=read(path)
        preview=self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
                '--public-access-confirmed','--review-model',path,'--expect-model',model['model_sha256'],
                '--store','bazaar','--review-preview')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=rq.inventory(state,read(self.home/'market-report.json'),model,model['model_sha256'])
        q=queue['queue_sha256']
        ids=preview['targets']
        self.assertTrue(ids)
        probe=dict(adapter=rt.HOST,slots=1,queue_sha256=q,retained={},
                   checked_at=rc.utc().isoformat(),probe_sha256='1'*64)
        host=SimpleNamespace(browser=None,identity=None)
        with patch.object(transit,'host_info',return_value={'offline_fixture':True}), \
                patch.object(route,'tls_check',side_effect=AssertionError('unapproved network')):
            binding=route.local_proof(host,self.home,state['plan'],q,'bazaar',ids,probe)
        self.assertEqual(binding['measurement'],dict(status='PENDING',requests=0,store_health='UNKNOWN'))
        self.assertFalse(list(self.home.glob('tls-*.json')))
        grant=flow.derive(state,queue,'bazaar',probe,self.pin,proof=binding)
        for k,v in [('queue','a'*64),('store','myket'),('parent','b'*64),('scope',[])]:
            bad=deepcopy(grant)
            bad['route_proof'][k]=v
            self.assertRaises(ValueError,flow.activate,deepcopy(state),bad,self.pin)
        flow.activate(state,grant,self.pin)
        self.assertEqual(state['budget']['requests'],6)
        gate=transit.gate(state['research110']['batches'][-1])
        self.assertTrue(gate['require_origin_tls'])
        self.assertIsNone(gate['fallback'])
        self.assertEqual(gate['health'],'unverified')
        self.assertRaises(ValueError,flow.activate,state,grant,self.pin)
        self.assertRaises(ValueError,route.issue,self.home,state['plan'],q,'bazaar',ids,'local')

    def test_detailed_plan_audience_and_evidence_polarity(self):
        from ideayab_engine.evidence_plan import compile_topics
        plan=dict(interpretation=dict(method='تطبیق',vocabulary={'count':'ثبت'},
                  routes=dict(count=dict(action='design',reason='قابلیت پیشنهادی'))),
                  families=[dict(id='N',codes=['count'],axes=['stock'],meaning='تطبیق موجودی',
                            limit='فرضیه',**{'for':['!'],'against':['-']})],
                  features=[dict(id='D',topics=['N'],decision_class='value')])
        review=dict(code='A',signals=['!count'],requests=['count'],package='example.one',role='direct',
                    cohort='target',listing_id='one',context_reason='فروشنده')
        sample={'x':review,'y':dict(review,cohort='unspecified',code='B'),
                'z':dict(review,signals=['-count'],requests=[],code='C')}
        pages=dict(axes={'stock':'انبار'},cells=[])
        index={k:dict(text=k) for k in sample}
        topics,paths=compile_topics(plan,deepcopy(sample),index,pages)
        self.assertEqual((topics[0]['support'],topics[0]['counter'],topics[0]['unspecified']),(['x'],['z'],1))
        self.assertEqual(plan['features'][0]['priority'],'P1')
        self.assertEqual(next(x for x in paths if x['code']=='B')['features'],[])
        sample['x']['cohort']='unspecified'
        self.assertRaises(ValueError,compile_topics,plan,sample,index,pages)

    def test_one_edition_four_chapters_both_entry_points(self):
        from ideayab_engine.product_study import CHAPTERS
        data=fixtures(synthetic())
        for response in data['responses'].values():
            response['body']=response['body'].replace(
                'Ledger Myket experience 5. The shopkeeper needs to compare inventory counts offline.',
                'As a shopkeeper I prefer paper because my offline count was saved twice.')
        self.fake=self.save('dissent',data)
        self.start()
        draft=self.run_study()
        a=study_case(Path(draft['report_dir']))
        common=['sani-deliver','--workspace',self.home,'--expect-receipt',draft['receipt_sha256'],'--analysis']
        primary=self.cli(*common,self.save('decision',a))
        self.verify(primary)
        reading=read(Path(primary['decision_index']))
        self.assertEqual(reading['edition'],'decision')
        self.assertEqual(len(reading['chapters']),4)
        self.assertEqual(reading['inspection']['displayed'],2)
        self.assertEqual(len(reading['evidence']),10)
        self.assertEqual(reading['analysis']['decisions']['F1']['support']['n'],9)
        self.assertEqual(reading['analysis']['decisions']['F1']['counter']['n'],1)
        self.assertLessEqual(reading['page_count'],22)
        with pymupdf.open(primary['pdf']) as short:
            self.assertEqual(len(short),reading['page_count'])
            self.assertIn('prefer paper',' '.join(' '.join(x.get_text().split()) for x in short))
            self.assertTrue(all(x.get_image_info() for x in short))
        self.assertIn('prefer paper',Path(primary['html']).read_text(encoding='utf-8'))
        export=os.environ.get('SANI_TEST_HTML')
        if export:
            for field in ('html','pdf'):
                Path(export).with_name('concise.'+field).write_bytes(Path(primary[field]).read_bytes())
        self.skill=True
        again=self.cli(*common,self.save('same',a))
        self.assertEqual(again['pdf_sha256'],primary['pdf_sha256'])
        self.skill=False
        common[1:1]=['--edition','archive']
        out=self.cli(*common,self.save('product',a))
        self.assertNotEqual(primary['report_dir'],out['report_dir'])
        self.assertEqual(reading['model'],out['model_sha256'])
        self.assertEqual(reading['totals'],read(Path(out['decision_index']))['totals'])
        self.assertLess(reading['page_count'],out['inspected']['pages'])
        print('DECISION READING',reading['page_count'],reading['inspection'],flush=True)
        self.verify(out)
        book=read(Path(out['decision_index']))
        self.assertEqual([c['title'] for c in book['chapters']],list(CHAPTERS))
        self.assertEqual(len(book['sources']['searches']),2)
        item,=book['decisions']
        self.assertEqual((len(item['support']),len(item['counter'])),(9,1))
        self.assertEqual(len(item['trace']['cases']),3)
        html=Path(out['html']).read_text(encoding='utf-8')
        with pymupdf.open(out['pdf']) as doc:
            toc=[(title,p) for level,title,p in doc.get_toc() if level==1]
            self.assertEqual(toc[:4],[(v['title'],v['page']) for v in book['chapters']])
            self.assertEqual(book['page_count'],len(doc))
            visible=[' '.join(p.get_text().split()) for p in doc]
            # MuPDF extracts the ezafe as U+06C0 and the shaping joiner as a space.
            def searchable(s):
                return ' '.join(s.replace('ۀ','هٔ').replace('\u200c',' ').split())
            combined=searchable(' '.join(visible))
            for title in CHAPTERS:
                self.assertIn(title,html)
                self.assertIn(searchable(title),combined)
            for s in ('ثبت یک‌بارهٔ شمارش','نگهداری می‌شود','معیار پذیرش مهندسی','آزمون فنی',
                      'مسیر اصلی','حالت مرزی','دوام ثبت','صفر ثبت تکراری','پیش از ترک قفسه','هزینهٔ آموزش'):
                self.assertIn(s,html)
                self.assertIn(searchable(s),combined)
            def links(page):
                return {v['page']+1 for v in doc[page-1].get_links() if v['kind']==pymupdf.LINK_GOTO}
            def destination(key):return book['pages'][key]
            begin=destination(item['anchor'])
            end=destination(item['technical'])
            linked=set().union(*(links(i) for i in range(begin,end)))
            self.assertIn(end,linked)
            self.assertIn(begin,links(end))
            for eid in item['support']+item['counter']:
                ev=book['evidence'][eid]
                page=destination(ev['anchor'])
                self.assertIn(page,linked)
                self.assertIn(ev['code'],visible[page-1])
                self.assertIn('href="#'+ev['anchor']+'"',html)
            self.assertIn('prefer paper',combined)
            self.assertEqual({v['uri'] for p in doc for v in p.get_links() if v['kind']==pymupdf.LINK_URI},
                             {r['url'] for r in read(Path(out['report_dir'])/'ledger.json')['listings']})
            # CI proof includes only this in-memory synthetic example. No private input.
            for i,page in enumerate(doc):
                self.assertTrue(page.get_image_info())
                for x,y,x2,y2,*_ in page.get_text('blocks'):
                    self.assertTrue(-1<=x<x2<=page.rect.width+1 and -1<=y<y2<=page.rect.height+1)
                self.assertTrue(visible[i].strip())
                if os.environ.get('GITHUB_ACTIONS')=='true':
                    print('SYNTHETIC PAGE',i+1,visible[i],flush=True)
            print('TEXT SHA256',hashlib.sha256(combined.encode()).hexdigest())
            print('PRODUCT STUDY',len(doc),'pages',book['chapters'],'9 support, 1 dissent, 3 acceptance checks')
        self.detailed_projection(a,out)
        self.skill=True
        updated=deepcopy(a)
        updated['decisions'][0]['feature']='ثبت قابل بازیابی شمارش'
        fresh=self.cli(*common,self.save('revision',updated))
        revision=read(Path(fresh['decision_index']))
        self.assertNotEqual(book['model'],revision['model'])
        self.assertNotEqual(book['dependencies']['prd'],revision['dependencies']['prd'])
        self.assertNotEqual(book['decisions'][0]['trace']['binding'],revision['decisions'][0]['trace']['binding'])
        self.assertNotIn('ثبت یک‌بارهٔ شمارش',Path(fresh['html']).read_text(encoding='utf-8'))
        self.assertTrue(Path(out['pdf']).is_file())
        export=os.environ.get('SANI_TEST_HTML')
        if export:
            Path(export).with_name('study.html').write_bytes(Path(out['html']).read_bytes())
            Path(export).with_name('study.pdf').write_bytes(Path(out['pdf']).read_bytes())

    def detailed_projection(self,a,out):
        # Exercise the detailed-plan projection after authoring. This is a synthetic
        # graph test, not a replacement for the CLI's feasibility admission gate.
        from ideayab_engine import study_plan,decision_book,report_pages
        folder=Path(out['report_dir'])
        model=read(folder/'planning-review.json')
        receipt=read(self.home/'market-report.json')
        d,=a['decisions']
        spec=a['study']['specs']['F1']
        nodes=model['sections']
        nodes['evidence']['experience']={k:{'interpretation':r} for k,r in nodes['evidence']['experience'].items()}
        nodes['research']['topics']=[dict(id='t',limit=d['counter_effect'],axes=['count'],codes=['offline'])]
        nodes['engineering']=dict(security='امنیت',privacy='رضایت',testing='تطبیق',operations='بازیابی',
                   architecture=[dict(feature_ids=['F1'],decision='تراکنش',alternative='فایل',tradeoff='هزینهٔ مهاجرت')])
        nodes['features']=dict(non_goals=['چند دستگاه'],items=[dict(id='F1',topics=['t'],acceptance=spec['cases'],
            evidence_ids=d['support'],counter_evidence_ids=d['counter'],name=d['feature'],screen=d['screen'],
            problem=d['need'],priority=d['priority'],rationale=d['rationale'],phase='validate',dependencies=[],
            proposal=spec['rule'],owner=spec['owner'])])
        nodes['ux']=[dict(feature_ids=['F1'],actor=spec['actor'],trigger=spec['trigger'],steps=['انتخاب','تأیید'],
            accessibility=spec['accessibility'],states=dict(empty=spec['empty'],error=spec['error'],offline='بدون شبکه',
            loading='در انتظار',success='ثبت شد'))]
        nodes['acceptance']=dict(timelines=[],validation=[dict(id='V1',feature_ids=['F1'],owner=spec['owner'],
            hypothesis='شمارش',method=spec['measure'],success=spec['threshold'],stop=d['stop'])])
        nodes['roadmap']=[dict(name='نمونه',owner=spec['owner'],feature_ids=['F1'],exit_gate=spec['release_gate'])]
        nodes['review']['quality']=['نیاز به آزمون']
        nodes['opportunity']=dict(brief=dict.fromkeys(('objective','doubt','mvp','baseline','hypothesis','title',
             'decision','pivot','pressure','summary','edge','question'),'شمارش کالا'),ideas=[],
             positioning=dict.fromkeys(('action','market','sizing','alternatives'),'نیازمند سنجش'))
        nodes['economics']=dict(commercial=dict(offer='ارزیابی',caveat='فرض',channel='فروشگاه'),
                                 scenarios=dict(reason='داده کافی نیست',scenarios=[]))
        projected=study_plan.project(receipt,a,model)
        files=report_pages.assets(None,None,None)
        book,index,_=decision_book.compile_book(receipt,projected,read(folder/'ledger.json'),files)
        self.assertEqual(len(index['chapters']),4)
        self.assertEqual(len(index['decisions'][0]['trace']['cases']),3)
        for n,page in enumerate(book,1):
            self.assertLessEqual(sum(h+10 for _,h,_ in page['blocks']),561)
            for kind,_,args in page['blocks']:
                if kind=='story' and args[4]:
                    self.assertEqual(index['pages'][args[4]],n)
        html=report_pages.html(book,files)
        for case in spec['cases']:self.assertIn(case['then'],html)
        self.assertRaises(ValueError,study_plan.project,receipt,dict(a,summary='تغییر'),model)

    def test_detailed_editorial_book_and_complete_graph(self):
        self.start()
        draft=self.run_study()
        a=proposal(Path(draft['report_dir']))
        a['editorial']=dict(question='اختلاف موجودی را چطور پیدا کنیم؟',
            rationale='مقایسهٔ موجودی هنگام شمارش به دسترسی محلی نیاز دارد.',
            stop='اگر خطا بیشتر شد طرح را کنار بگذاریم.',alternative='دفتر کاغذی',
            sequence='ابتدا درستی جمع و بعد زمان انجام کار را بسنجیم.',
            next_test='دو قفسه را با نمونه و با دفتر بشماریم و خطا را مقایسه کنیم.',
            price_test='درخواست خرید آزمایشی را ثبت کنیم.')
        d=a['decisions'][0]
        d.update(rationale='کمک به ثبت شمارش در انبار',stop='هر خطای جمع مانع ادامه است.',
                 scenario='از ده قلم دو قلم خارج می‌شود و هشت قلم می‌ماند.',
                 acceptance='هنگام قطع ارتباط شمارش باید حفظ شود. '*9+'پایان معیار پذیرش')
        d['counter']=[d['support'].pop()]
        d.pop('counter_gap')
        d['counter_effect']='شرایط شمارش ممکن است متفاوت باشد.'
        d['calculation']=dict(unit='قلم',initial=10,steps=[dict(label='خروج از انبار',delta=-2)],expected=8)
        a['decisions'].append(dict(d,id='F2',feature='بررسی اختلاف',priority='P1',
            support=d['support'][:2],counter=[],counter_gap='نمونهٔ مقایسه‌ای در دست نیست.'))
        common=['sani-deliver','--workspace',self.home,'--expect-receipt',draft['receipt_sha256'],'--analysis']
        for wrong in ('calculation','editorial','evidence'):
            bad=deepcopy(a)
            if wrong=='calculation':bad['decisions'][0]['calculation']['expected']=10
            if wrong=='editorial':bad['editorial']['next_test']=' '
            if wrong=='evidence':bad['decisions'][0]['support']=['nonexistent']
            self.cli(*common,self.save('bad-'+wrong,bad),ok=False)
        out=self.cli(*common,self.save('complete',a))
        self.verify(out)
        book=read(Path(out['decision_index']))
        self.assertEqual(book['editorial'],'detailed')
        self.assertEqual(len(book['products']),2)
        self.assertEqual(len(book['decisions']),2)
        self.assertEqual(book['totals']['target'],10)
        self.assertEqual(book['totals']['selected'],10)
        self.assertEqual(len(book['evidence']),10)
        self.assertEqual(len(book['pages']),16)
        self.assertEqual(set(book['pages']),{'pdp1','pdp2','d1','d2','tech1','tech2'}|
                         {'r'+str(n) for n in range(1,11)})
        html=Path(out['html']).read_text(encoding='utf-8')
        brief=Path(out['brief']).read_text(encoding='utf-8')
        for needle in (a['editorial']['question'],a['summary'],'مقایسهٔ موجودی'):
            self.assertIn(needle,brief)
        with pymupdf.open(out['pdf']) as doc:
            self.assertEqual(len(doc),book['page_count'])
            pages=[p.get_text() for p in doc]
            content=' '.join(' '.join(pages).split())
            self.assertIn(a['editorial']['question'],pages[0])
            self.assertIn('آزمون بعدی',pages[0])
            self.assertIn('پایان معیار پذیرش',content)
            self.assertNotIn('awaiting_user',content)
            self.assertNotIn('approved_tranche_finished',content)
            self.assertFalse(any('\u0400'<=x<='\u04ff' for x in content))
            links=[z for p in doc for z in p.get_links()]
            self.assertEqual(sum(z['kind']==pymupdf.LINK_URI for z in links),12)
            self.assertTrue(all(0<=z['page']<len(doc) for z in links if z['kind']==pymupdf.LINK_GOTO))
            self.assertTrue(all(p.get_image_info() for p in doc))
            self.assertGreaterEqual(len({p.get_images()[0][0] for p in doc}),3)
            for pg in doc:
                for x,y,x2,y2,*_ in pg.get_text('blocks'):
                    self.assertTrue(-1<=x<x2<=pg.rect.width+1 and -1<=y<y2<=pg.rect.height+1)
            for node in book['evidence'].values():
                self.assertIn('id="'+node['anchor']+'"',html)
                self.assertIn('href="#'+node['anchor']+'"',html)
                self.assertIn(node['code'],pages[book['pages'][node['anchor']]-1])
            for record in read(Path(out['report_dir'])/'ledger.json')['selected']:
                self.assertIn(record['text'],html)
            self.assertIn('خلأ شواهد مخالف',html)
            self.assertIn('شاهد مخالف',html)
            print('BOOK pages=',len(doc),'links=',len(links),'reviews=',len(book['evidence']),
                  'anchors=',len(book['pages']),'searchable Persian, illustrated, RTL',flush=True)
        export=os.environ.get('SANI_TEST_HTML')
        if export:
            with Path(export).open('xb') as stream:stream.write(Path(out['html']).read_bytes())


if __name__=='__main__':
    unittest.main(verbosity=2)
