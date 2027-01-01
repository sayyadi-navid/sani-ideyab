"""Receipt-bound delivery. No inference of consent from optional analysis."""
import hashlib
import json
import secrets
from collections import Counter
from pathlib import Path

from . import product_report as product, report_pages as pages, secure_io as io
from .execution import require
from .models import fingerprint

FORMAT = 'sani-persian/1'
PDF = 'Discovery-PRD.fa.pdf'
HTML = 'Discovery-PRD.fa.html'


def file_id(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def verify_pdf(data, count):
    import pymupdf
    with pymupdf.open(stream=data, filetype='pdf') as doc:
        require(len(doc) == count and doc[0].get_image_info() and
                doc.metadata['title'] == 'سانی | پروندهٔ تصمیم محصول' and
                all(p.get_text().strip() for p in doc), 'report integrity failed')
        used = {e[0] for p in doc for e in p.get_fonts()}
        fonts = {doc.extract_font(x)[0] for x in used if doc.extract_font(x)[-1]}
        require(fonts, 'no embedded font')
        return dict(pages=len(doc), fonts=sorted(fonts),
                    illustrated_pages=sum(bool(p.get_image_info()) for p in doc))


def preflight(args):
    files = pages.assets(args.font_regular, args.font_bold, None)
    demo = [dict(part='آمادگی', title='سند فارسی سانی', sub='کنترل محلی',
                 blocks=[('note', 79, ('آزمون نمایش متن فارسی و اعداد ۱۲۳',))])]
    try:
        check = verify_pdf(pages.print_document(demo, files), 1)
    except RuntimeError as err:
        if str(err)=='optional PDF requires PyMuPDF':
            raise ValueError(str(err)) from None
        raise
    return dict(template=FORMAT, assets_sha256=[file_id(f)['sha256'] for f in files],
                style='private' if args.font_regular else 'Vazirmatn', fonts=check['fonts'])


def brief(value, limit=70):
    text = ' '.join(str(value or 'نامشخص').split())
    return text if len(text) <= limit else text[:limit-1] + '…'


def draft(receipt,model=None,diagnostics=None):
    """Factual fallback. Never synthesize attributed conclusions from a sample."""
    fa = pages.fa
    roles = dict(zip(pages.ORDER,pages.ROLE))
    source = {'bazaar':'بازار','myket':'مایکت'}
    scope = receipt['scope']
    cov = receipt['coverage']
    nat = receipt.get('native_page_analysis') or {}
    work = nat.get('worklist', {})
    entries = receipt['registry']
    listings = {x['listing_id']: x for x in entries}
    rows = work.get('rows', [])
    good = [x for x in rows if x['status'] == 'page_read']
    if model:
        assessed=model['sections']['evidence']['pages']
        good=[dict(x,application=assessed[x['listing_id']]['application']) for x in good]
    selected = [x for x in cov['rows'] if x.get('representation') == product.EXPERIENCE]
    reviews = nat.get('complete_observations', [])
    gates = cov.get('gate_status')
    budget = receipt['budget']
    book = []
    def new(part, title, sub):
        book.append(dict(part=part, title=title, sub=sub, blocks=[]))
    def add(kind, h, *v):
        book[-1]['blocks'].append((kind,h,v))
    def table(headers, data, widths, height=44):
        add('table',28+len(data)*height,headers,data,widths,height,9.3,[])
    def note(s):
        add('note',76,s)
    def box(title, body):
        add('box',94,title,body,'plain')
    synthetic = scope['dataset']=='synthetic'
    new('تصمیم و چشم‌انداز', 'گزارش پژوهش سانی' if not synthetic else 'گزارش آزمایشی سانی',
        ('دادهٔ ساختگی  ·  ' if synthetic else '')+brief(scope.get('idea') or scope.get('domain'),95))
    add('decision',101,'وضعیت شواهد در پایان این بخش',
        'این خروجی بر اساس رسید ثبت‌شده است. پیش از تصمیم دربارهٔ ساخت، کاربرد محصول، نیاز مخاطب و شاهد مخالف باید بررسی شوند.',
        'SYNTHETIC' if synthetic else 'REVIEW')
    add('metrics',74,((len(entries),'مدخل فروشگاهی'),(len(good),'شرح معتبر'),(len(selected),'متن منتخب')))
    add('pair',101,('مخاطب',brief(scope.get('audience'),80)),
        ('کار بررسی‌شده',brief('، '.join(scope.get('jobs') or []) or scope.get('idea'),80)))
    add('heading',22,'مبنای خواندن گزارش')
    add('text',68,'از '+fa(len(entries))+' مدخل، '+fa(len(good))+' صفحه با شرح معتبر ثبت شد. تعداد متن‌های کامل پیش از انتخاب '+fa(len(reviews))+' است. تعداد نظرها نشان‌دهندهٔ تعداد کاربران مستقل یا اندازهٔ بازار نیست.')
    note('این سند وضعیت ثبت‌شده را نشان می‌دهد. دادهٔ ناکافی را دلیل نبود نیاز تلقی نکنید. ادامهٔ دریافت، شرط تحویل این سند نیست.')
    new('دامنه و هزینه','پوشش هر منبع','مدخل فروشگاه، بسته، مشاهده و متن منتخب واحدهای جداگانه‌اند.')
    data = []
    for key in sorted(set(source).union(x['provider'] for x in entries)):
        count = lambda seq: sum(z.get('store',z.get('provider',z.get('source')))==key for z in seq)
        data.append([source.get(key,key),fa(count(entries)),fa(count(good)),fa(count(reviews)),fa(count(selected))])
    table(['منبع','مدخل','شرح معتبر','متن کامل','منتخب'],data,[24,15,20,20,21])
    reserved=sum(r['control_reserved'] for r in (diagnostics or {}).values())
    box('مصرف ثبت‌شدهٔ فروشگاه',fa(receipt['used_requests'])+' اقدام از '+fa(budget['requests'])+' اقدام فعال‌شده و '+fa(round(receipt['elapsed_seconds'],1))+' ثانیه از '+fa(budget['seconds'])+' ثانیهٔ موتور. زمان انتظار کاربر و تولید سند در این عدد نیست.')
    box('وضعیت پرونده', 'وضعیت ثبت‌شده و دلیل توقف در رسید زیر آمده است. نبود کنترل ادامه به‌تنهایی شاهد انتهای نظرها نیست.')
    table(['Status','Stop reason','Gate'],[[receipt['status'],str(receipt['stop_reason'] or '-'),str(gates)]],[27,55,18],48)
    note('پوشش نامشخص باید در تصمیم نهایی باقی بماند. دفتر همراه سند شامل فهرست کامل شناسه‌ها و وضعیت‌های ثبت‌شده است.')
    if diagnostics:
        labels={'restricted':'محدودیت منبع','unresolved':'نتیجهٔ نامعلوم','observed':'مشاهده ثبت شد',
                'probe_hold':'توقف مسیر','no_verified_next':'ادامه پیدا نشد','pending':'در انتظار'}
        new('پوشش نظرها','مسیر تعاملی هر فروشگاه','کنترل اتصال، دریافت صفحه و پایان فهرست جداگانه بررسی می‌شوند.')
        table(['منبع','وضعیت','صفحه','اقدام','ادامهٔ موفق','پایان'],
              [[source[k],labels[v['route']],fa(v['profiles']),fa(v['requests']),
                fa(v['successful_continuations']),fa(v['explicit_ends'])] for k,v in sorted(diagnostics.items())],
              [16,26,13,13,18,14])
        for k,v in sorted(diagnostics.items()):
            tls={'not_run':'اجرا نشد','pass':'موفق','hold':'ناموفق','unresolved':'نتیجه نامعلوم',
                 'unverified':'تأیید نشد'}.get(v['tls'],'خطای گواهی' if 'CERT' in v['tls'] else 'خطای اتصال')
            box(source[k]+'، کنترل اتصال '+tls,
                fa(v['no_control'])+' صفحه بدون کنترل ادامه و '+fa(v['missing'])+
                ' صفحه بدون بخش نظر ثبت شد. تعداد اقدام با نتیجهٔ نامعلوم '+fa(v['unresolved'])+
                ' و تعداد محصول کنارگذاشته‌شده از تعامل طبق طرح '+fa(len(v['excluded']))+' است.')
        note('در بودجهٔ اولیه '+fa(reserved)+' جایگاه کنترل اتصال جدا از اقدام‌های فروشگاهی مصرف یا رزرو شده است. هر پایان فقط به همان محصول مربوط است. نبود دکمه شاهد پایان نیست.')
    new('رقابت','نقش‌های پیشنهادی برای بررسی','غربال بر اساس شرح منتشرشده است. تأیید قابلیت نیازمند آزمون مستقل است.')
    counts = Counter(x['application'] for x in good)
    table(['نقش اولیه','صفحه','بازار','مایکت'],
          [[roles[k],fa(counts[k])]+[fa(sum(x['store']==src and x['application']==k for x in good)) for src in source]
           for k in product.ROLES],[43,19,19,19],38)
    box('شکاف در بررسی صفحه‌ها',fa(len(entries)-len(good))+' مدخل بدون شرح پذیرفته‌شده باقی مانده است. این تعداد شامل پاسخ‌های مردود هم می‌شود. در نتیجه از شمار مدخل‌ها نمی‌توان تعداد رقبا را نتیجه گرفت.')
    note('هم‌پوشانی مسئله، مخاطب و امکان جایگزینی را از تعداد نصب و شباهت امکانات جدا بررسی کنید. ادعای ناشر به‌تنهایی تجربهٔ کاربر را اثبات نمی‌کند.')
    if good:
        new('شرح محصول','نمایی از صفحه‌های پذیرفته‌شده','تا هشت نمونه به ترتیب دفتر برای کنترل منبع آمده است. تمام صفحه‌ها در پیوست قابل ردیابی‌اند.')
        data = []
        for x in good[:8]:
            item = listings[x['listing_id']]
            data.append([brief(item['profile'].get('name') or item['package'],28),source.get(x['store'],x['store']),
                         roles[x['application']],fa(x.get('full_texts'))])
        table(['عنوان','فروشگاه','نقش اولیه','متن کامل'],data,[39,17,28,16],48)
        note('نقش‌ها در سطح صفحهٔ هر فروشگاه ثبت شده‌اند. نام مشابه یا نام بستهٔ مشترک مجوز حذف تفاوت شرح‌ها نیست.')
    if selected:
        new('تجربهٔ کاربر','شواهد ثبت‌شده','نمونهٔ کوتاه از ابتدای فهرست منتخب برای ردیابی است. متن کامل در پیوست خصوصی حفظ شده است.')
        examples = []
        for x in selected[:5]:
            examples.append([source.get(x['source'],x['source']),fa(x.get('stars')),brief(x.get('text'),93)])
        table(['منبع','ستاره','بخشی از متن کاربر'],examples,[16,12,72],74)
        note('نمونه‌ها مبنای تخمین فراوانی نیاز نیستند. نسخه یا تاریخ نامعلوم را به نسخهٔ فعلی برنامه نسبت ندهید.')
    if model:
        from .delivery_analysis import append
        append(model,new,box,note,table)
    new('تحویل و بازبینی','برای تصمیم چه چیزی باقی مانده است؟',
        'فرضیه‌ها، مخاطبان و شرایط آزمون را با شواهد مبنا بسنجید.' if model else
        'این خروجی خلاصهٔ قابل‌ممیزی است. تحلیل محصول پس از اتصال داوری محتوایی به همین رسید تکمیل می‌شود.')
    box('شواهد موردنیاز','برای '+brief(scope.get('audience'),38)+' تجربهٔ موفق و ناموفق را با اصل نظر بسنجید. ادعای ناشر را به‌عنوان نظر کاربر حساب نکنید.')
    box('مسئلهٔ قابل آزمون','برای «'+brief((scope.get('jobs') or [scope.get('idea')])[0],43)+'» روش فعلی مخاطب را مشاهده کنید. با ثبت زمان و خطا، اثر تغییر را بسنجید.')
    box('شرط تصمیم','اگر شواهد مخالف نتیجه را تغییر می‌دهد، اولویت و معیار پذیرش را دوباره بررسی کنید. هیچ قابلیت یا تصمیم قطعی از جمع تعداد نظرها نتیجه نشده است.')
    table(['Receipt SHA-256'],[[receipt['receipt_sha256']]],[100],43)
    note('شناسهٔ رسید به همهٔ جدول‌ها و متن‌های همین نوبت متصل است. این سند هیچ مجوز اجرا، ساخت محصول، انتشار یا دسترسی تازه‌ای ایجاد نمی‌کند.')
    ledger = dict(review_routes=diagnostics or {},listings=entries, worklist=rows, full=reviews, selected=selected,
                  evidence_sha256=cov['evidence_sha256'], coverage=work.get('coverage'),
                  status=receipt['status'], stop_reason=receipt.get('stop_reason'))
    return book,ledger

def deliver(root, args, load, expected=None):
    """Use only the current authenticated projection. Never retry collection."""
    from .research110 import workspace_lock
    from .durable_checkpoint import DurableCheckpointStore
    with workspace_lock(root):
        store = DurableCheckpointStore(root/'checkpoints')
        bundle = store.verify_artifacts(require_current=True)
        data = store.artifact_bytes(bundle,'market-report.json')
        from .review_contract import loads
        receipt = loads(data.decode('utf-8'))
        digest = receipt['receipt_sha256']
        require(digest == fingerprint({k:v for k,v in receipt.items() if k!='receipt_sha256'})
                and (expected is None or expected == digest), 'receipt changed before delivery')
        require(receipt['status'] != 'running', 'unfinished checkpoint; reconcile before delivery')
        style = preflight(args)
        contract = receipt.get('delivery_policy')
        if contract:
            require(style == contract['report'], 'restore the approved font pair to deliver')
        editorial = load(args.plan) if getattr(args,'plan',None) else None
        if editorial is not None:
            require(editorial['binding']==product.bind(receipt), 'editorial plan belongs to another receipt')
        analysis = load(args.analysis) if getattr(args,'analysis',None) else None
        model = None
        from . import delivery_analysis as da
        if analysis is not None:
            model = da.build(receipt,analysis)
        from .review_route import report_status
        diagnostics=report_status(root,receipt)
        control_slots=sum(v['control_reserved'] for v in diagnostics.values())
        key = fingerprint([digest,style,editorial,analysis,diagnostics])
        dest = root/('report-'+key[:20])
        if not dest.exists():
            if editorial is not None:
                from types import SimpleNamespace
                opts = SimpleNamespace(output_dir=dest,receipt='receipt',expect_receipt=digest,
                        intake=None,prepare=False,plan='plan',pdf=True,mascot=None,
                        font_regular=args.font_regular,font_bold=args.font_bold)
                product.run(opts,lambda k: {'receipt':receipt,'plan':editorial}[k])
            else:
                book, ledger = draft(receipt,model,diagnostics)
                assets = pages.assets(args.font_regular,args.font_bold,None)
                require([file_id(f)['sha256'] for f in assets] == style['assets_sha256'], 'style changed')
                content = {PDF:pages.print_document(book,assets),
                           HTML:pages.html(book,assets).encode(),
                           'ledger.json':product.encoded(ledger)}
                if 'native_page_analysis' in receipt:
                    content['analysis-input.json']=product.encoded(da.template(receipt))
                if model:
                    content['planning-review.json']=product.encoded(model)
                check = verify_pdf(content[PDF],len(book))
                manifest = dict(binding=product.bind(receipt),schema_version=FORMAT,
                         outcome='advisory_only' if model else 'evidence_draft',
                         model_sha256=model['model_sha256'] if model else None, implementation_authorized=False,
                         style=style, inspection=check, files={k:file_id(v) for k,v in content.items()})
                stage = root/('.delivery-'+secrets.token_hex(12))
                io.mkdir(stage,exclusive=True)
                try:
                    for name, value in content.items():
                        io.publish(stage/name,value)
                    io.publish(stage/'manifest.json',product.encoded(manifest))
                    io.move_bundle(stage,dest)
                except BaseException:
                    if stage.exists():
                        io.discard(stage)
                    raise
        manifest = loads(io.read_bytes(dest/'manifest.json').decode('utf-8'))
        require(manifest['binding']==product.bind(receipt) and PDF in manifest['files']
                and HTML in manifest['files'], 'wrong report')
        for k,ident in manifest['files'].items():
            require(Path(k).name==k and file_id(io.read_bytes(dest/k))==ident,'report altered')
        pdf_bytes = io.read_bytes(dest/PDF)
        import pymupdf
        with pymupdf.open(stream=pdf_bytes,filetype='pdf') as doc:
            count = len(doc)
        result = verify_pdf(pdf_bytes,count)
        require(set(style['fonts'])<=set(result['fonts']), 'embedded font drift')
        return dict(delivery=manifest['outcome'],report_dir=str(dest),pdf=str(dest/PDF),
            html=str(dest/HTML),pdf_sha256=manifest['files'][PDF]['sha256'],
            inspected=result,receipt_sha256=digest,stage=receipt['status'],
            stop_reason=receipt.get('stop_reason'),used_requests=receipt['used_requests'],
            review_routes=diagnostics,control_slots_reserved=control_slots,
            charged_actions=receipt['used_requests']+control_slots,
            coverage_gate=receipt['coverage']['gate_status'],reviewed=editorial is not None or model is not None,
            model_sha256=manifest.get('model_sha256'),
            further_collection_authorized_by_report=False)

