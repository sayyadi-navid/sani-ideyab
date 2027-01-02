"""Decision-first Persian edition. No network, trading of authority or inferred demand."""
from collections import Counter, defaultdict
from functools import lru_cache
from html import escape
from math import ceil
import re

from .execution import require
from .report_pages import fa, ORDER, ROLE, SOURCE
from .delivery_analysis import bound
from .models import fingerprint

from . import study_pages as views
from .product_study import CHAPTERS, PRIORITIES
VERSION = 'sani-book/3'
ROLES = dict(zip(ORDER, ROLE))
COHORT = dict(target='مخاطب هدف', unspecified='زمینهٔ نامشخص', other='مخاطب دیگر', peripheral='محصول خارج از سبد رقابت')
SIGN = {'+':'نقطهٔ قوت', '-':'مشکل', '!':'درخواست', '?':'پرسش', '~':'اشاره', '=':'توصیف'}
BAND = dict(strong='قوی', medium='متوسط', small='کوچک', indeterminate='نامعین')
CELL = dict(publisher_claim='معرفی ناشر', publisher_denial='نفی صریح ناشر', conflict='تناقض',
            unknown='نامعلوم', not_coded='بررسی‌نشده', needs_review='نیازمند بررسی')
NAMES = {'bazaar':'cafebazaar.ir','myket':'myket.ir'}
PHASE = PRIORITIES


def source_link(row):
    package = row['package']
    if row['store'] not in NAMES or not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',package):
        return None
    path='https://'+NAMES[row['store']]+'/app/'+package
    return path if row['url']==path else None


def joined(values):
    return '، '.join(values) or 'هیچ موردی ثبت نشد'


def words(s):
    # Never interpret author or marketplace data as control markup.
    return ' '.join(str(s or '').split())


class Book:
    """Measure with the same embedded fonts as the final PDF. Preserve every passage."""
    def __init__(self,files):
        import pymupdf as pdf
        self.pages=[]
        self.anchors={}
        self.targets=set()
        archive=pdf.Archive()
        for data,name in zip(files,('normal.ttf','bold.ttf')):
            archive.add((data,name))
        css=('@font-face{font-family:sani;src:url(normal.ttf)}'
             '@font-face{font-family:sani;src:url(bold.ttf);font-weight:bold}'
             '*{margin:0;padding:0}body{margin:0;padding:0;font-family:sani}')
        @lru_cache(1024)
        def height(s,width,size,bold=False):
            if not s:return 0
            style=f'font-size:{size}pt;line-height:1.64;'+('font-weight:bold;' if bold else '')
            doc=pdf.Story(f'<div dir="rtl" style="{style}">{escape(s)}</div>',user_css=css,archive=archive)
            more,rect=doc.place((0,0,width-2,3000))
            return 3000 if more else ceil(rect[3])+5
        self.height=height

    def section(self,part,title,sub,pose='think'):
        self.current=dict(part=part,title=title,sub=sub,pose=pose,flow=True,blocks=[])
        self.pages.append(self.current)
        self.used=0

    def put(self,k,h,args,key=None):
        if self.used+h>551:
            p=self.current
            self.section(p['part']+' · ادامه' if ' · ادامه' not in p['part'] else p['part'],
                         p['title'],p['sub'],p['pose'])
        if key:
            require(key not in self.anchors,'duplicate book anchor')
            self.anchors[key]=len(self.pages)
        self.current['blocks'].append((k,h,args))
        self.used+=h+10

    def card(self,title,body,tone='',key=None,url=None):
        title,body=words(title),words(body)
        if not body:return
        # Break pathological unspaced runs for layout, never trim evidence to a preview.
        def wrap(s):
            return re.sub(r'\S{38,}',lambda m:'​'.join(m[0][j:j+36] for j in range(0,len(m[0]),36)),s)
        if len(title)>85 or self.height(title,478,11,True)>47:
            body=title+' • '+body
            title='شرح و شواهد'
        title=wrap(title)
        while body:
            chunk=body[:900]
            top=self.height(title,478,11,True)
            while True:
                h=top+self.height(wrap(chunk),478,10.5)+22
                if h<=355:break
                chunk=chunk[:len(chunk)*2//3]
                require(chunk,'unable to measure report paragraph')
            if len(chunk)<len(body):
                end=max(chunk.rfind(z) for z in ('؛','؟','.', '،'))
                if end<len(chunk)*.65:end=chunk.rfind(' ')
                if end>=len(chunk)*.5:chunk=chunk[:end+1]
            shown=wrap(chunk.strip())
            h=top+self.height(shown,478,10.5)+22
            self.put('story',h,(title,shown,tone,top,key,url),key)
            key=None
            url=None
            body=body[len(chunk):].lstrip()
            title='ادامهٔ متن'

    def refs(self,label,pairs):
        for j in range(0,len(pairs),6):
            items=pairs[j:j+6]
            self.targets.update(a for a,_ in items)
            self.put('links',35,(label,items))

    def metrics(self,items):
        self.put('metrics',77,(items,))

    def table(self,head,rows,widths):
        for start in range(0,len(rows),6):
            subset=rows[start:start+6]
            self.put('table',28+len(subset)*54,(head,subset,widths,54,9.0,range(len(head))))

    def finish(self):
        # Balance short continuations without changing the order, page count
        # or chapter starts. Keep a following reference strip with its card.
        def height(blocks):
            return sum(x[1]+10 for x in blocks)
        for i in range(len(self.pages)-1,0,-1):
            page=self.pages[i]
            if ' · ادامه' not in page['part'] or page.get('chapter'):continue
            prior=self.pages[i-1]['blocks']
            current=page['blocks']
            if height(current)>225 or i==1:continue
            for j in range(len(prior)-1,0,-1):
                if prior[j][0]!='story':continue
                left=height(prior[:j])
                right=height(prior[j:])+height(current)
                if right>561 or left<right-75:break
                current[:0]=prior[j:]
                del prior[j:]
                if right>=230:break
        moved={a[4]:n for n,p in enumerate(self.pages,1) for k,h,a in p['blocks'] if k=='story' and a[4]}
        require(moved.keys()==self.anchors.keys(),'lost destination during pagination')
        self.anchors=moved
        require(self.targets<=self.anchors.keys() and all(x['blocks'] for x in self.pages),
                'report has an orphaned reference or an empty page')
        return self.pages


def verified_list_ends(routes):
    """Report a complete browser tranche only with a continuous end per profile."""
    if not routes:
        return 0
    seen = set()
    for store, route in routes.items():
        listings = route.get('depth', {}).get('listings', [])
        if (not listings or route.get('route') != 'observed' or
                any(route.get(k) for k in ('failed', 'unresolved', 'excluded', 'error', 'missing')) or
                len(listings) != route.get('profiles') or len(listings) != route.get('explicit_ends')):
            return 0
        for item in listings:
            lid = item.get('listing_id', '')
            if (not lid.startswith(store + ':') or lid in seen or not item.get('end') or
                    item.get('state') != 'explicit_end' or item.get('last_outcome') != 'ok' or
                    item.get('unresolved_chain') is not False):
                return 0
            seen.add(lid)
    return len(seen)


def route_text(v):
    n=(v or {}).get('requests',0)
    if not v:
        return 'وضعیت ادامه در این پرونده ثبت نشده است. از این داده نمی‌توان پایان فهرست را نتیجه گرفت.'
    cause=v.get('error') or v.get('tls')
    if v['route']=='restricted':
        reason='دسترسی محدود شد و دریافت متوقف ماند.'
    elif cause in ('ERR_CERT_AUTHORITY_INVALID','ERR_CERT_COMMON_NAME_INVALID','ERR_CERT_DATE_INVALID',
                   'ERR_CERT_REVOKED','ERR_CERT_INVALID','ERR_SSL_PROTOCOL_ERROR'):
        reason='اتصال امن تأیید نشد. پیش از هر اقدام تازه، اعتبار گواهی و مسیر مرورگر را بررسی کنید.'
    elif isinstance(cause,str) and cause.startswith('ERR_'):
        reason='مرورگر پاسخی قابل استفاده دریافت نکرد. علت شبکه‌ای از این نشانه به‌تنهایی معلوم نیست.'
    elif v.get('unresolved'):
        reason='نتیجهٔ ارسال مشخص نیست. این اقدام دوباره فرستاده نمی‌شود.'
    elif v['route']=='probe_hold':
        reason='سلامت اتصال در مرحلهٔ کنترل تأیید نشد. این وضعیت به‌تنهایی نشانهٔ منع دسترسی فروشگاه نیست.'
    elif not n:
        reason='هیچ اقدام تعاملی ثبت نشد.'
    else:
        reason=(f'از {fa(n)} اقدام تعاملی، {fa(v["failed"])} اقدام به نتیجهٔ موفق نرسید.'
                if v.get('failed') else f'{fa(n)} اقدام تعاملی بدون خطای ثبت‌شده انجام شد.')
    if n and 'attempted_continuations' in v:
        reason+=f' از {fa(v["opens"])} اقدام برای باز کردن صفحه و {fa(v["attempted_continuations"])} تلاش برای ادامه، {fa(v["new_texts"])} متن کامل تازه ثبت شد.'
    depth=v.get('depth',{})
    flags=depth.get('reasons',{})
    if flags.get('paired'):
        reason+=f' در {fa(flags["paired"])} ردیف، متن پایان‌یافته با سه‌نقطه در صفحه و پاسخ عمومی یکسان بود.'
    held=sum(flags.get(k,0) for k in ('clipped','ambiguous','expandable'))
    if held:
        reason+=f' برای {fa(held)} ردیف، کامل بودن متن احراز نشد. این موارد در شمار متن‌های کامل وارد نشدند.'
    for branch in depth.get('listings',()):
        if branch.get('alignment')=='aligned':
            reason+=f' پس از تطبیق فهرست پیشین، {fa(branch["beyond_anchor"])} متن تازه فراتر از نقطهٔ قبلی ثبت شد.'
        elif branch.get('alignment') not in (None,'new'):
            reason+=' پیوستگی با نشست قبلی تأیید نشد. شمار این نوبت مستقل است.'
    if v.get('filtered_before_send'):
        reason+=f' در {fa(v["filtered_before_send"])} تلاش، روش درخواست با مجوز خواندن سازگار نبود و در همان میزبان متوقف شد. در این موارد پاسخی از فروشگاه برای ادامهٔ فهرست دریافت نشد.'
    if v.get('list_preflights'):
        reason+=f' مرورگر برای فهرست نظرها {fa(v["list_posts"])} درخواست ارسال کرد و {fa(v["list_responses"])} پاسخ قابل خواندن دریافت شد.'
        if v.get('list_ui_errors'):
            reason+=f' با وجود دریافت پاسخ، صفحه در {fa(v["list_ui_errors"])} مورد خطا نشان داد.'
        if v.get('response_candidates'):
            reason+=f' {fa(v["response_candidates"])} متن در پاسخ عمومی دیده شد که نمایش آن‌ها تأیید نشد. این متن‌ها جدا نگهداری شده‌اند و در تحلیل نیازها سهمی ندارند.'
    if v.get('no_control') or v.get('missing'):
        reason+=f' در {fa(v["no_control"])} صفحه دکمهٔ ادامه دیده نشد و در {fa(v["missing"])} صفحه بخش نظرها پیدا نشد.'
    return (reason+f' ادامهٔ موفق {fa(v["successful_continuations"])}، باز کردن متن بلند {fa(v.get("expands",0))}، '
            f'پایان مستند {fa(v["explicit_ends"])} محصول. نبود دکمه به‌تنهایی پایان فهرست را ثابت نمی‌کند.')


def compile_book(receipt,model,ledger,files,*,edition='archive'):
    from .product_report import EXPERIENCE
    b=Book(files)
    scope=receipt['scope']
    records=ledger['listings']
    selected={r['evidence_id']:r for r in ledger['selected']}
    require(len(selected)==len(ledger['selected']) and all(r['representation']==EXPERIENCE for r in selected.values()),
            'inconsistent review ledger')
    diag=ledger['review_routes']
    full=ledger['full']
    rows=ledger['worklist']
    valid={x['listing_id'] for x in rows if x['status']=='page_read'}
    sections=model['sections'] if model else {}
    proposal=model['proposal'] if model else {}
    intent=proposal.get('editorial') or {}
    evidence=sections.get('evidence',{})
    pages=evidence.get('pages',{})
    texts=evidence.get('experience',{})
    if model:
        require(set(texts)==set(selected) and set(pages)==valid,'report evidence set mismatch')
    competition=sections.get('competition',{})
    pub=competition.get('publisher',{})
    stats=competition.get('reach',{})
    m=proposal.get('interpretation',{})
    items=sorted(proposal.get('decisions',[]),key=lambda d:d['priority'])
    counts=Counter(v['cohort'] for v in texts.values())
    ends=sum(v['explicit_ends'] for v in diag.values())
    used=receipt['used_requests']
    reserved=sum(x['control_reserved'] for x in diag.values())
    ceiling=(receipt.get('delivery_policy') or {}).get('maximum',{}).get('requests')
    initial=ceiling
    extensions=[x['delta']['requests'] for x in receipt.get('choices',[])
                if x.get('choice')=='continue' and x.get('user_confirmed') is True and 'parent_sha256' not in x]
    if initial is not None:
        ceiling=initial+sum(extensions)
    first=items[0] if items else {}
    metrics=[(fa(len(valid))+' از '+fa(len(records)),'صفحه با شرح معتبر'),
             ((fa(counts['target'])+' از '+fa(len(selected))) if model else fa(len(selected)),
              'نظر با زمینهٔ هدف' if model else 'نظر منتخب'), (ends,'پایان مستند نظرها')]
    summary=proposal.get('summary') or 'با داده‌های فعلی هنوز پیشنهادی برای ساخت ثبت نشده است.'
    title=intent.get('question') or ('کدام مسئله ارزش آزمودن دارد؟' if model else 'چه شواهدی برای ارزیابی داریم؟')
    subtitle=('نمونهٔ ساختگی  •  ' if scope['dataset']=='synthetic' else '')+('پیشنهاد برای تصمیم محصول' if model else 'گزارش گردآوری، پیش از تفسیر شواهد')
    b.section('جمع‌بندی',title,subtitle,'aha' if model else 'research')
    if model:views.mark(b,1)
    b.card('پیشنهاد تصمیم' if model else 'وضعیت تحلیل',summary,'teal')
    b.metrics(metrics)
    if model:
        b.card('دلیل انتخاب',intent.get('rationale') or proposal['distinction'])
        b.card('چه چیزی می‌تواند تصمیم را عوض کند؟',intent.get('stop') or proposal['risk'],'warm')
        b.card('آزمون بعدی',intent.get('next_test') or first.get('experiment') or proposal['unresolved'])
    else:
        b.card('موضوع بررسی',scope['idea'])
        b.card('گام بعدی','شرح برنامه‌ها را با نیاز مخاطب بسنجید. سپس متن هر نظر و زمینهٔ آن را بررسی کنید تا بتوان پیشنهادهای محصول را به شواهد پیوند داد.')
    index=dict(schema=VERSION,receipt=receipt['receipt_sha256'],model=model and model['model_sha256'],
               totals=dict(listings=len(records),pages=len(valid),full=len(full),selected=len(selected),
                           target=counts['target'] if model else None,explicit_ends=ends,
                           store_actions=used,control_reserved=reserved,charged=used+reserved,maximum=ceiling),
               decisions=[],evidence={},products={},roles={},routes=diag)
    def name(lid):
        return pages[lid]['profile']['name']
    decisions={d['id']:'d'+str(n) for n,d in enumerate(items,1)}
    study=(sections.get('engineering',{}).get('study') or {})
    traces=sections.get('engineering',{}).get('trace',{})
    engineering={k:'tech'+str(n) for n,k in enumerate(decisions,1)}
    codes={k:'r'+str(n) for n,k in enumerate(texts,1)}
    def refs(label,keys):
        b.refs(label,[(codes[k],texts[k]['code']) for k in keys])
    def fmt(n):
        return fa(n)+' صفحه'
    brief=[title,summary,*(fa(n)+' '+label for n,label in metrics)]
    if model:
        brief.extend([intent.get('rationale') or proposal['distinction'],
                      intent.get('next_test') or first.get('experiment') or proposal['unresolved'],
                      intent.get('stop') or proposal['risk']])
        if edition=='decision':
            from .focus_book import compile_focus
            return compile_focus(b,receipt,model,ledger,index,brief,items,decisions,engineering)
        views.executive(b,proposal,study,items,decisions)
    b.section('روش و پوشش','چه مقدار از برنامهٔ پژوهش اجرا شد؟',
              'بودجهٔ کل و سهمی که در هر مرحله فعال شده، جداگانه گزارش می‌شوند.','research')
    if model:views.mark(b,2)
    scope_line=f'{fa(used)} اقدام فروشگاهی از {fa(receipt["budget"]["requests"])} اقدام فعال‌شده انجام شد. '
    scope_line+=f'زمان ثبت‌شدهٔ موتور {fa(round(receipt["elapsed_seconds"],1))} ثانیه از {fa(receipt["budget"]["seconds"])} ثانیه است.'
    if initial is not None and extensions:
        scope_line+=f' سقف طرح نخست {fa(initial)} اقدام بود. مجوزهای جداگانه در مجموع {fa(sum(extensions))} اقدام دیگر را پوشش دادند. سهم مصرف‌نشده به مرحلهٔ بعد منتقل نمی‌شود.'
    if ceiling is not None and reserved:
        scope_line+=f' با {fa(reserved)} جایگاه رزروشدهٔ کنترل مستقل، {fa(used+reserved)} از {fa(ceiling)} اقدام به حساب طرح منظور شد.'
    elif ceiling is not None and ceiling!=receipt['budget']['requests']:
        scope_line+=' سقف کل طرح '+fa(ceiling)+' اقدام است.'
    b.card('مصرف بودجه',scope_line,'teal')
    reason=dict(approved_tranche_finished='سهم مرحلهٔ مصوب به پایان رسید.',
                host_tranche_finished='اجرای مرحلهٔ مرورگر متوقف شد.',
                source_access_restricted='فروشگاه دسترسی را محدود کرد.',
                interrupted_unknown='نتیجهٔ یک اقدام نامعلوم ماند. ارسال مجدد مجاز نیست.',
                route_tls_failed='مرورگر اتصال امن را تأیید نکرد.',
                route_unverified='سلامت مسیر از شواهد موجود احراز نشد.',
                route_transport_failed='اتصال مرورگر به مقصد برقرار نشد.',
                route_unknown_limit='نتیجهٔ اقدام قطعی نیست. مسیر متوقف است.').get(receipt.get('stop_reason'),
                'این گزارش وضعیت آخرین مرحلهٔ ثبت‌شده را نشان می‌دهد.')
    completed = verified_list_ends(diag) if receipt.get('stop_reason') == 'host_tranche_finished' else 0
    if completed:
        reason = (f'در هر یک از {fa(completed)} فهرست بررسی‌شده با مرورگر، پایان فهرست عمومی بدون شکاف ثبت شد. '
                  'این نتیجه فقط به همان صفحه‌ها و زمان مشاهده مربوط است.')
    b.card('نتیجهٔ مرحلهٔ مرورگر' if completed else 'دلیل توقف مرحله',reason+' سهم استفاده‌نشده را نمی‌توان خودکار به مرحله یا فروشگاه دیگری منتقل کرد.')
    gap=len(records)-len(valid)
    b.card('پوشش صفحه‌های محصول',(
        f'برای {fa(len(valid))} مدخل از {fa(len(records))} مدخل فروشگاهی شرح معتبر داریم. '
        f'دربارهٔ تناسب {fa(gap)} مدخل دیگر نمی‌توان داوری کرد.' if gap else
        f'برای هر {fa(len(records))} مدخل شناسایی‌شده شرح معتبر در دست است.' if records else
        'در این مرحله هیچ مدخل فروشگاهی ثبت نشد. این نتیجه برای رد وجود رقبا کافی نیست.'))
    b.card('از مشاهده تا تحلیل',f'{fa(len(full))} متن کامل ثبت شد و {fa(len(selected))} متن به تحلیل راه یافت. '
           'یکسان بودن متن، تکرار ثبت و اختلاف زمینه را باید در دفتر شواهد بررسی کرد. تعداد متن با تعداد کاربران برابر نیست.')
    brief.append(scope_line)
    b.section('پوشش نظرها','کدام نظرها در دسترس بودند؟',
              'کامل بودن متن نظر با رسیدن به انتهای فهرست نظرها تفاوت دارد.','concern')
    for store,label in SOURCE.items():
        ids={r['listing_id'] for r in records if r['provider']==store}
        if not ids and store not in diag:continue
        num=sum(x['listing_id'] in ids for x in full)
        take=sum(x['listing_id'] in ids for x in selected.values())
        b.card(label+'  |  صفحه‌ها و متن‌ها',
               f'{fa(len(ids))} مدخل، {fa(len(ids & valid))} صفحه با شرح معتبر، {fa(num)} متن کامل و {fa(take)} متن منتخب.')
        msg=route_text(diag.get(store))
        if store not in diag:
            windows=[r['public_window'] for r in receipt['receipts'] if
                     r['task']['provider']==store and r['task']['stage']=='profile' and r.get('public_window')]
            missing=sum(w['state']=='section_missing' for w in windows)
            no_next=sum(w['state']=='no_public_next_observed' for w in windows)
            if windows and missing+no_next==len(windows):
                msg=(f'در {fa(missing)} صفحه بخش نظر پیدا نشد و در {fa(no_next)} صفحه کنترل عمومی برای ادامه دیده نشد. '
                     'این مشاهده به همان صفحه‌ها محدود است و پایان فهرست را اثبات نمی‌کند.')
        if store=='myket':
            public=[v for v in ledger.get('public_surfaces',{}).values() if v['store']==store]
            hints=sum(bool(x['buttons'] or x['links']) for x in public)
            unclear=sum(bool(x['disabled'] or x['unsupported']) for x in public)
            if public:
                msg+=f' در وب مایکت برای {fa(hints)} صفحه دکمه یا پیوند قابل تشخیص و برای {fa(unclear)} صفحه کنترل غیرفعال یا نامشخص دیدیم. این بررسی دربارهٔ نسخهٔ موبایل نتیجه‌ای نمی‌دهد.'
        b.card(label+'  |  ادامهٔ نظرها',msg,'teal')
        brief.append(label+'  •  '+msg)
    if len(b.current['blocks'])==0:b.card('پوشش نامعلوم','در این نوبت صفحهٔ قابل بررسی ثبت نشده است.')
    if model:
        views.discovery(b,sections['research']['sources'],selected,full)
    b.section('دامنهٔ مطالعه','مخاطب در چه موقعیتی انتخاب می‌کند؟',
              'هر برنامه می‌تواند در دو فروشگاه شرح و نقش متفاوتی داشته باشد.','think')
    b.card('ایده',scope['idea'] or scope.get('objective') or 'کشف فرصت محصول')
    b.card('مخاطب',scope['audience'])
    b.card('کاری که مخاطب می‌خواهد انجام دهد',joined(scope.get('jobs') or []))
    if model:
        contract=m['contract']
        b.card('موقعیت و نتیجهٔ مورد انتظار',words(contract['situation'])+' • '+words(contract['outcome']))
        b.card('راه‌حل فعلی یا جایگزین',intent.get('alternative') or contract['substitution'])
        b.card('مبنای مقایسه',m['method'])
        b.section('رقابت','چند برنامه برای همین نیاز رقابت می‌کنند؟',
                  'هر شناسهٔ بسته در شمار برنامه‌های متمایز فقط یک بار به حساب می‌آید.','research')
        cards=pub['cards']
        cross=sum(c['role_conflict'] for c in cards)
        direct={c['package'] for c in cards if 'direct' in c['roles']}
        subs={c['package'] for c in cards if 'substitute' in c['roles']}
        b.metrics([(len(cards),'برنامهٔ متمایز'),(len(direct),'رقیب مستقیم'),(len(subs),'جایگزین')])
        roles=Counter(p['application'] for p in pages.values())
        role_rows=[]
        for k in ORDER:
            pkgs=sum(k in r['roles'] for r in cards)
            index['roles'][k]=dict(pages=roles[k],packages=pkgs)
            if roles[k]:role_rows.append([ROLES[k],fa(roles[k]),fa(pkgs)])
        if role_rows:b.table(['نقش در انتخاب کاربر','صفحه','برنامهٔ متمایز'],role_rows,[48,24,28])
        overlap=[]
        if cross:overlap.append(f'نقش {fa(cross)} برنامه میان فروشگاه‌ها متفاوت است.')
        if direct & subs:overlap.append(f'{fa(len(direct & subs))} برنامه در هر دو گروه مستقیم و جایگزین دیده می‌شود.')
        outside=len(cards)-len(direct | subs)
        if outside:overlap.append(f'{fa(outside)} برنامه خارج از این دو گروه است.')
        if overlap:b.card('هم‌پوشانی نقش‌ها',' '.join(overlap))
        b.card('دامنهٔ نتیجه',(f'برای {fa(gap)} مدخل، شرح معتبر در دست نیست. ' if gap else '')+
               'ترکیب رقبا در این نمونه را نمی‌توان به کل بازار تعمیم داد.','warm')
        b.card('مقایسه با روش فعلی',intent.get('market_reading'))
        b.card('فرضیهٔ تمایز',proposal['distinction'],'teal')
        no_scale=[]
        for store,label in SOURCE.items():
            stat=[x for x in stats['statistics'] if x['store']==store]
            if not stat:continue
            if not any(x['n'] for x in stat):
                no_scale.append(label)
                continue
            unit='نصب نمایش‌داده‌شده' if store=='bazaar' else 'دانلود نمایش‌داده‌شده'
            b.section('اندازهٔ نسبی',label+'  |  '+unit,'مقایسه فقط میان صفحه‌های همین فروشگاه و با واحد یکسان انجام شده است.','think')
            for x in stat:
                group={'all':'همهٔ صفحه‌ها','competition':'مستقیم و جایگزین',**ROLES}[x['group']]
                msg=f'{fa(x["n"])} از {fa(x["total"])} صفحه، شامل {fa(x["censored"])} مقدار بازه‌ای.'
                if x['n']:
                    msg+=' '+'، '.join(k+' '+bound(v) for k,v in zip(
                         ('کمینه','چارک اول','میانه','چارک سوم','بیشینه'),x['five']))+'.'
                else:msg+=' دادهٔ قابل مقایسه در دست نیست.'
                b.card(group,msg)
            b.card('روش محاسبه','چارک‌ها با درون‌یابی خطی روی کران‌های نمایش‌داده‌شده به دست می‌آیند. '
                   'برای سنجش قدرت نسبی، وزن دامنهٔ دسترسی ۷۰ درصد و تعداد امتیازها ۳۰ درصد است. '
                   'اگر بازه از مرز گروه‌ها بگذرد، نتیجه نامعین می‌ماند. تعداد نصب شاهد تناسب با نیاز یا رشد نیست.','teal')
        if no_scale:
            b.card('اندازهٔ رقبا','برای محاسبهٔ چارک‌ها در '+' و '.join(no_scale)+' دادهٔ قابل مقایسه در دست نیست.')
        groups=defaultdict(list)
        for a in pub['aggregates']:
            require(sum(a['counts'].values())==a['total'] and set(a['counts'])<=CELL.keys(),
                    'unreconciled feature counts')
            groups[a['group']].append(a)
        if groups:
            b.section('مقایسهٔ قابلیت‌ها','ناشران چه امکاناتی را معرفی کرده‌اند؟',
                      'ادعای ناشر دربارهٔ عملکرد برنامه به آزمون مستقل نیاز دارد.','research')
        for group,data in groups.items():
            segment='همهٔ صفحه‌ها' if group=='all' else ROLES[group]
            for a in data:
                c=a['counts']
                msg=joined(f'{CELL[k]} در {fa(c[k])} صفحه' for k in CELL if c.get(k))
                b.card(segment+'  |  '+a['label']+'  •  '+fmt(a['total']),msg+f'. تعداد برنامه‌های متمایز با ادعای مثبت {fa(a["packages"])} است.')
        b.section('صدای کاربر','کاربران از چه تجربه‌ای حرف می‌زنند؟',
                  'واحد شمارش متن منتخب است. هویت و تعداد نویسندگان مستقل احراز نشده است.','think')
        b.card('زمینهٔ استفاده',joined(f'{label} {fa(counts[k])} متن' for k,label in COHORT.items())+
               '. فقط نظرهای دارای زمینهٔ هدف مبنای شمارش نیازهای این گروه‌اند.')
        themes=defaultdict(list)
        by_decision=defaultdict(list)
        for d in items:
            for typ in ('support','counter'):
                for k in d[typ]:
                    by_decision[k].append((decisions[d['id']],d['id']))
        b.card('دامنهٔ استنتاج',intent.get('evidence_limit'))
        for k,t in texts.items():
            if t['cohort']=='target':
                for signal in t['signals']:
                    themes[signal].append(k)
        for sign,label in SIGN.items():
            ts=[(tag[1:],ids) for tag,ids in themes.items() if tag.startswith(sign)]
            if not ts:continue
            for topic,ids in sorted(ts,key=lambda z:-len(z[1])):
                n=len({texts[k]['package'] for k in ids})
                tag='درخواست کلی' if sign=='!' and topic in m['nonspecific'] else label
                largest=max(Counter(texts[k]['package'] for k in ids).values())
                b.card(tag+'  |  '+m['vocabulary'][topic],
                       f'{fa(len(ids))} از {fa(counts["target"])} متن مخاطب هدف در {fa(n)} برنامه. '
                       f'با کنار گذاشتن پرنظرترین برنامه در این موضوع، {fa(len(ids)-largest)} متن باقی می‌ماند.')
                refs('مشاهدهٔ متن',ids)
        support={k for d in items for k in d['support']}
        counters={k for d in items for k in d['counter']}
        asks={k for k,x in texts.items() if x['cohort']=='target' and x['requests']}
        pending=asks-support-counters
        if pending:
            b.card('کدام درخواست‌ها هنوز به تصمیم نرسیده‌اند؟',
                   f'از {fa(len(asks))} متن با درخواست مشخص در گروه هدف، {fa(len(pending))} متن به پیشنهادها وصل نشده است. '
                   +proposal['unresolved'],'warm')
            refs('بدون تصمیم',[k for k in texts if k in pending])
        b.section('طراحی محصول','چه چیزی را ابتدا بسنجیم؟',
                  'اولویت‌ها پیشنهاد تیم محصول‌اند. ارجاع به یک مشکل، تأیید راه‌حل پیشنهادی نیست.','aha')
        views.mark(b,3)
        b.card('برنامهٔ اعتبارسنجی',intent.get('sequence') or proposal['distinction'],'teal')
        b.card('خارج از دامنهٔ نمونهٔ اول',intent.get('out_of_scope'))
        b.card('مقایسه با راه‌حل جایگزین',intent.get('alternatives_test'))
        if items:
            evidence_scope=f'{fa(len(items))} پیشنهاد بر پایهٔ {fa(len(support))} متن متمایز از مخاطبان هدف بررسی شد.'
            if counters:evidence_scope+=f' {fa(len(counters))} متن نیز حاوی شاهد مخالف بود.'
            b.card('دامنهٔ شواهد',evidence_scope)
        if len(study.get('order',[]))>1:
            b.card('ترتیب بررسی وابستگی‌ها',' ← '.join(study['order'])+'  •  تقدم فنی با اولویت محصول فرق دارد.')
        for d in items:
            b.card(PHASE[d['priority']]+'  •  '+d['priority'],d['feature'])
            b.refs('مشخصات',[(decisions[d['id']],d['id'])])
        if not items:
            b.card('پیش از پیشنهاد ساخت',proposal['unresolved'])
        for d in items:
            ident=d['id']
            key=decisions[ident]
            label=d['feature'] if len(d['feature'])<=34 else 'نیاز کاربر و راه‌حل پیشنهادی'
            b.section('مشخصات محصول  •  '+d['priority'],label,PHASE[d['priority']]+'  •  پیشنهاد برای آزمون','aha')
            b.card('مسئلهٔ کاربر',d['need'],'teal',key)
            if label!=d['feature']:b.card('قابلیت پیشنهادی',d['feature'])
            b.card('چرا این راه‌حل؟',d.get('rationale'))
            b.card('صفحه و مسیر کاربر',d['screen']+'  •  '+d['flow'])
            refs('شواهد نیاز',d['support'])
            if d['counter']:
                refs('شاهد مخالف',d['counter'])
                b.card('اثر شاهد مخالف',d.get('counter_effect'),'warm')
            else:
                b.card('خلأ شواهد مخالف',d['counter_gap'],'warm')
            if d.get('scenario'):
                b.card('مثال فرضی برای آزمون',d['scenario'])
            if 'calculation' in d:
                calc=d['calculation']
                running=calc['initial']
                parts=['آغاز با '+fa(running)+' '+calc['unit']]
                for step in calc['steps']:
                    running+=step['delta']
                    parts.append(step['label']+'، تغییر '+fa(step['delta'])+'، حاصل '+fa(running))
                b.card('محاسبهٔ مرجع با دادهٔ فرضی','  •  '.join(parts)+'. نتیجهٔ مورد انتظار '+fa(running)+' '+calc['unit']+'.')
            b.card('معیار پذیرش مهندسی',d['acceptance'])
            spec=study.get('specs',{}).get(ident)
            views.requirement(b,spec,decisions,traces.get(ident),m,pub['axes'])
            b.refs('طرح فنی',[(engineering[ident],ident)])
            b.card('حالت مرزی و پیامد خطا',d['risk'])
            b.card('آزمون ارزش برای کاربر',d['experiment'],'teal')
            if d.get('stop'):b.card('شرط توقف یا بازطراحی',d['stop'],'warm')
            index['decisions'].append(dict(anchor=key,technical=engineering[ident],trace=traces.get(ident),**{k:d[k] for k in ('id','priority','feature','support','counter')}))
            brief.append(d['priority']+'  •  '+d['feature']+'  •  '+joined(texts[k]['code'] for k in d['support']))
        views.engineering(b,study,items,decisions,engineering)
        b.section('اقتصاد و ریسک','پیش از سرمایه‌گذاری چه باید بدانیم؟',
                  'فرض‌های مالی و روش آزمون، پیشنهاد تحلیلی هستند. نظرهای فروشگاه جایگزین رفتار پرداخت نیستند.','concern')
        b.card('فرض درآمد و هزینه',proposal['economy'])
        if 'scenarios' in sections['economics']:
            from .study_plan import supplements
            supplements(b,sections,decisions)
        b.card('آزمون تمایل به پرداخت',intent.get('price_test'))
        b.card('بزرگ‌ترین ریسک',proposal['risk'],'warm')
        b.card('پرسش‌های باز',proposal['unresolved'])
        b.card('تصمیم پس از آزمون',intent.get('stop') or 'تا زمانی که مزیت راه‌حل در مقایسه با روش فعلی روشن نشده است، پیشنهادها در حد فرضیه باقی می‌مانند.')
    if model:
        by_lid=defaultdict(list)
        for cell in pub['cells']:by_lid[cell['listing_id']].append(cell)
        by_role={k:i for i,k in enumerate(ORDER)}
        for n,(lid,p) in enumerate(sorted(pages.items(),key=lambda x:(by_role[x[1]['application']],x[1]['package'],x[0])),1):
            if n==1:
                b.section('پیوست مقایسه','پروندهٔ همهٔ صفحه‌های بررسی‌شده',
                          'برای باز کردن صفحهٔ عمومی از پیوند روی نام برنامه استفاده کنید.','research')
            key='pdp'+str(n)
            index['products'][lid]=key
            reach=stats['listings'][lid]
            label=ROLES[p['application']]+'  •  '+SOURCE[p['store']]
            info=words(p['application_reason'])+'  •  '+label+'  •  '+p['package']
            info+='  •  نسخهٔ '+str(p['profile'].get('version') or 'نامعلوم')
            if p['profile'].get('price') is not None and p['profile'].get('currency'):
                info+='  •  قیمت درج‌شده '+fa(p['profile']['price'])+' '+str(p['profile']['currency'])
            b.card(name(lid),info,'teal',key,source_link(p))
            views.profile(b,p,sections['research']['sources']['observations'].get(lid,{}),reach)
            quotes=list(dict.fromkeys(x['quote'] for x in p['use_spans']))
            for x in quotes:b.card('از شرح ناشر','«'+x+'»')
            for status,caption in CELL.items():
                labels=[pub['axes'][c['axis']] for c in by_lid[lid] if c['status']==status]
                if labels:b.card(caption,joined(labels),'warm' if status in ('conflict','publisher_denial') else '')
            strength='قدرت نسبی '+BAND[reach['strength']]
            if reach['weight_sensitive']:strength+='، حساس به تغییر وزن‌ها'
            if reach['new_listing'] is True:strength+='، تازه‌وارد بر اساس تاریخ انتشار'
            b.card('اندازه و تجربهٔ ثبت‌شده',str(reach['label'] or 'اندازه نامعلوم')+'  •  '+strength+
                   '  •  '+fa(len(p['review_ids']))+' متن منتخب')
            refs('نظرها',p['review_ids'])
        if texts:
            b.section('پیوست تجربهٔ کاربران','متن کامل نظرهای منتخب و منشأ آن‌ها',
                      'برای هر نظر، زمینهٔ آن و ارتباطش با تصمیم محصول جداگانه مشخص شده است.','think')
        for k,t in texts.items():
            r=selected[k]
            lid=t['listing_id']
            require(lid==r['listing_id'] and t['locator'][2]==fingerprint(r['text']),'review attribution drift')
            index['evidence'][k]=dict(code=t['code'],anchor=codes[k],listing=lid,context=t['cohort'],
                                      text_sha256=fingerprint(r['text']))
            meta=t['code']+'  •  '+name(lid)+'  •  '+SOURCE[r['source']]+'  •  '+fa(r.get('stars'))+' ستاره'
            b.card(meta,'«'+r['text']+'»','teal',codes[k],source_link(pages[lid]))
            date=r.get('published_at_raw') or r.get('published_at') or 'نامعلوم'
            version=r.get('version') or 'نامعلوم'
            b.card(COHORT[t['cohort']]+'  •  تاریخ '+str(date)+'  •  نسخه '+str(version),
                   joined(SIGN[v[0]]+' '+m['vocabulary'][v[1:]] for v in t['signals'])+
                   '  •  '+t['context_reason']+'  •  '+t['reason'])
            b.refs('پیوندها',[(index['products'][lid],'محصول')]+by_decision[k])
    book=b.finish()
    index['chapters']=[dict(title=pg['chapter'],page=n) for n,pg in enumerate(book,1) if pg.get('chapter')]
    if model:
        require([c['title'] for c in index['chapters']]==list(CHAPTERS),'incomplete four-part edition')
        index['sources']=sections['research']['sources']
        index['dependencies']=model['bindings']
    index['pages']=b.anchors
    index['editorial']='detailed' if intent and items and all(x.get('scenario') for x in items) else 'basic' if model else 'pending'
    index['page_count']=len(book)
    return book,index,'\n\n'.join(brief)+'\n'
