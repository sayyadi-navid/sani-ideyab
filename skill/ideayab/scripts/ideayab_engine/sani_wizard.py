"""Read-only, receipt-aware Sani cards and accessible text. No host UI override."""
from base64 import b64encode
from .presence import POSE, verified, signal, present
from html import escape
import json
from .models import fingerprint

LABEL={'welcome':('خوش آمدید','Welcome'),'idle':('آماده','Ready'),'research':('پژوهش','Research'),'thinking':('برآورد و تحلیل','Planning and analysis'),'waiting':('انتظار برای تصمیم','Waiting for decision'),'evidence':('شاهد تازه قابل‌ردگیری','New traceable evidence'),'complete':('اتمام تأییدشده','Verified completion'),'decision':('نیاز به تصمیم شما','Your decision is needed'),'blocked':('پوشش ناقص یا محدودیت دسترسی','Incomplete coverage or access limit')}



STAGE_FA={'discovery':'کشف','profile':'بررسی صفحه','exploration':'بررسی نامطمئن','review':'نظرات','critical':'کارهای بحرانی','counter':'ضدشاهد','identity':'هویت','host_discovery':'کشف میزبان','host_profile':'صفحه میزبان','host_review':'نظر میزبان','host_critical':'کار بحرانی میزبان','host_counter':'ضدشاهد میزبان','host_identity':'هویت میزبان'}
PROVIDER_FA={'bazaar':'بازار','myket':'مایکت','host':'میزبان'}
STATUS_FA={'awaiting_user':'در انتظار تصمیم شما','draft_paused':'پیش‌نویس محفوظ','narrowed_paused':'دامنه محدود شد','host_required':'در انتظار اجرای مجاز میزبان','stopped':'متوقف','running':'در جریان','complete':'تکمیل ثبت‌شده'}
REASON_FA={'budget_exhausted':'اتمام ظرفیت تخصیص‌یافته','record_budget_exhausted':'سقف رکورد','source_unavailable':'منبع پاسخ قابل استفاده نداد','access_restricted':'محدودیت دسترسی','source_partial_route_exhausted':'اتمام مسیرهای قابل استفاده','user_declined_more_research':'انتخاب پیش‌نویس','user_narrowed_scope':'انتخاب دامنه کوچک‌تر','authorized_host_handoff_pending':'کار میزبان در بودجه قبلی باقی مانده','cancelled':'لغو','public_access_not_confirmed':'مجوز دسترسی دریافت نشده','interrupted_unknown':'تلاش ناتمام؛ نیاز به بررسی'}
GAP_FA={'eligible_listing_disposition_gap':'صفحه محصولات واجد بررسی','host_publisher_identity':'احراز ناشر','host_semantic_relevance':'داوری ارتباط','host_counterevidence':'ضدشاهد مستقل','host_ios':'پوشش iOS','critical_job_plan':'برنامه کارهای بحرانی','profile_sample_coverage':'پوشش نمونه منجمد','initial_plan_infeasible':'کف اولیه غیرقابل تحقق','review_product_scopes':'تنوع محصول دارای نظر','direct_candidate_product_scopes':'تنوع نامزد مستقیم','normalized_dates':'تاریخ معتبر','query_families':'خانواده‌های جست‌وجو','direct_reviews_bazaar':'نظر مستقیم بازار','direct_reviews_myket':'نظر مستقیم مایکت','narrowed_scope_requires_reassessment':'بازارزیابی دامنه محدود'}

def _gap_fa(code):
    if code.startswith('critical_job_adjudication:'):return 'داوری کار بحرانی '+code.split(':',1)[1]
    if code.startswith('star_'):return 'نظر '+code.split('_',1)[1]+' ستاره'
    if code.startswith('stratum_'):return 'تنوع طبقه '+code.split('_',1)[1]
    return GAP_FA.get(code,code)

def decision_text(report, locale='fa'):
    p=report.get('workload_plan',{});m=p.get('disposition_metrics',{});a=p.get('actual',{});b=report.get('budget',{});w=report.get('wizard',{});opts={x['choice']:x for x in w.get('options',[])};o=opts.get('continue',{});d=o.get('delta',{});narrow=opts.get('narrow',{}).get('enabled',False);g=report.get('coverage',{}).get('gaps',[]);gaps='، '.join(str(x['code']) for x in g[:15]);pending=m.get('actionable_or_blocked_uninspected_in_scope',0);pdp=p.get('pdp_remaining_lower_bound',0)
    alloc='، '.join(f'{k}: {v}' for k,v in d.get('stages',{}).items() if v) or ('ندارد' if locale=='fa' else 'none');providers='، '.join(f'{k}: {v}' for k,v in d.get('per_provider',{}).items() if v) or ('ندارد' if locale=='fa' else 'none')
    ranges=p.get('remaining_engine_seconds',{});requests=p.get('remaining_requests',{})
    if locale=='en':
        return (f'Sani | Snapshot: {report["status"]}; stop: {report.get("stop_reason")}. '
                f'Budget entries {report["used_requests"]}/{b.get("requests")}; engine {report["elapsed_seconds"]:.1f}s. '
                f'{m.get("profiled_ever_eligible",0)}/{m.get("initial_or_ever_eligible",0)} eligible listings profiled, {pending} unresolved. Lower bound {pdp} eligible PDP calls. '
                f'Estimated remaining requests {requests}, serial engine seconds {ranges}; full wall/model time unknown. Gaps: {gaps}.\n'
                +'1. '+(f'Continue with explicit approval: +{d.get("requests",0)} entries, +{d.get("seconds",0)} engine seconds, +{d.get("records",0)} records; stages {alloc}; providers {providers}; expected PDP upper bound {o.get("expected_pdp_upper_bound",0)}. Conditional work, no guaranteed result.' if o.get('enabled') else 'Continue unavailable: '+str(o.get('reason','no authorized route'))) +'\n'
                +'2. '+('Narrow to a named subset; preview offline before approval.' if narrow else 'No smaller existing subset is available; a separate plan is required.')+'\n3. Save provisional draft with gaps; no extra network; resume later. No request without explicit consent. No access bypass.')
    alloc='، '.join(f'{STAGE_FA.get(k,k)}: {v}' for k,v in d.get('stages',{}).items() if v) or 'ندارد';providers='، '.join(f'{PROVIDER_FA.get(k,k)}: {v}' for k,v in d.get('per_provider',{}).items() if v) or 'ندارد'
    gaps='، '.join(_gap_fa(str(x['code'])) for x in g[:15])
    if len(g)>15:gaps+=f' و {len(g)-15} شکاف دیگر (در رسید)'
    return (f'وضعیت: {STATUS_FA.get(report["status"],report["status"])}؛ علت: {REASON_FA.get(report.get("stop_reason"),report.get("stop_reason"))} (تصویر لحظه‌ای، نه پیشرفت زنده).\n'
            f'مصرف {report["used_requests"]}/{b.get("requests")} مدخل بودجه؛ زمان موتور {report["elapsed_seconds"]:.1f}/{b.get("seconds")} ثانیه. '
            f'{m.get("profiled_ever_eligible",0)} از {m.get("initial_or_ever_eligible",0)} Listing واجد بررسی دارای PDP؛ {pending} مورد حل‌نشده در دامنه، حداقل {pdp} تماس PDP مجاز باقی‌مانده. '
            f'برآورد درخواست باقی‌مانده (کم/پایه/زیاد): {requests.get("low",0)}/{requests.get("base",0)}/{requests.get("high",0)}؛ '
            f'زمان سری موتور (ثانیه): {ranges.get("low",0):.0f}/{ranges.get("base",0):.0f}/{ranges.get("high",0):.0f}. زمان کامل میزبان/داوری/کاربر نامعلوم است. شکاف‌ها: {gaps or "داوری مستقل"}.\n'
            '۱. '+(f'ادامه با تأیید صریح: {d.get("requests",0)} مدخل، {d.get("seconds",0)} ثانیه موتور و {d.get("records",0)} رکورد اضافه؛ مراحل: {alloc}؛ منابع: {providers}. '
                    f'حداکثر {o.get("expected_pdp_upper_bound",0)} PDP در برنامه این بخش؛ عملیات وابسته مشروط و نتیجه تضمین نیست.' if o.get('enabled') else 'ادامه فعلاً ممکن نیست: نبود کار مجاز یا محدودیت دسترسی/ظرفیت. افزایش بودجه مجوز دورزدن نیست.')+'\n'
            '۲. '+('محدودکردن به زیرمجموعه مشخص؛ ابتدا پیش‌نمایش آفلاین و اثر بر مخرج، سپس تأیید. دامنه اصلی محفوظ است.' if narrow else 'زیرمجموعه کوچک‌تر موجود نیست؛ دامنه تازه نیازمند برنامه جداست.')+'\n'
            '۳. تحویل پیش‌نویس مشروط با همین شواهد و شکاف‌ها؛ بدون درخواست اضافه، ادامه بعداً ممکن است.\n'+
            ('فقط کار میزبان از قبل مجاز، در همان سقف قابل انجام است؛ هیچ بودجه اضافه بدون تأیید شما. ' if report['status']=='host_required' else 'تا تصمیم صریح شما هیچ تماس جدیدی انجام نمی‌شود. ')+'پوشش نمونه معادل مشاهده کل بازار یا مجوز ساخت نیست.')


def snapshot(report=None, *, state=None, locale='fa', mode='auto', previous=None):
    if locale not in ('fa','en'):raise ValueError('unsupported locale')
    ix=int(locale=='en');progress={};binding=None
    if report is not None:
        if report.get('receipt_sha256')!=fingerprint({k:v for k,v in report.items() if k!='receipt_sha256'}):raise ValueError('research receipt drift')
        binding=report['receipt_sha256'];c=report['coverage'];status=report['status'];p=report.get('workload_plan',{});m=p.get('disposition_metrics',{});b=report['budget']
        actual=signal(report)
        if actual=='research' and state=='thinking':
            actual='thinking'
        if actual=='research' and state=='evidence' and c.get('gate_status')=='PASS' and c.get('rows'):
            actual='evidence'
        progress={'listings':c.get('unique_listings',0),'packages':c.get('unique_package_candidates',0),'profiled':c.get('profiled_listings',0),'reviews':c.get('review_rows',0),'requests':report['used_requests'],'request_cap':b['requests'],'seconds':round(report['elapsed_seconds'],1),'seconds_cap':b['seconds'],'uninspected_eligible':m.get('uninspected_ever_eligible',max(0,c.get('eligible_profiles',0)-c.get('profiled_listings',0)))}
        if report.get('schema_version')=='market-research-1.10-v1':
            from .research110 import decision_text as staged_decision_text
            if 'native_page_analysis' in report:
                work=report['native_page_analysis']['worklist']
                progress['pdp_queue']=work['by_status']
                progress['coverage']=work.get('coverage')
                progress['visible_reviews']=work.get('reviews')
                progress['review_texts']=report['native_page_analysis']['counts']['retained']
            text=staged_decision_text(report,locale)
            from .research_receipt import project, presentation_fields
            projection=project(report)
            timing=projection['time_accounting']
            progress['seconds']=timing.get('observed_engine_seconds_lower_bound')
            progress['charged_engine_seconds']=timing.get('charged_engine_seconds')
            progress['unknown_duration_attempts']=timing.get('unknown_duration_attempts')
            # Same authoritative fields as PRD; explicit unknowns. Keep text fallback.
            def display(v):return ('نامعلوم' if locale=='fa' else 'unknown') if v is None else json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else str(v)
            text += '\n' + '\n'.join(f'{k}: {display(v)}' for k,v in presentation_fields(projection))
            dual=c['dual_coverage']
            progress.update({'initial_usable':dual['initial_usable_count'],'initial_eligible':dual['initial_eligible_count'],
                'current_usable':dual['current_usable_count'],'current_eligible':dual['current_eligible_count'],
                'canonical_verified':c['canonical_verified_products'],'raw_rows':c['raw_and_retained']['raw_count'],
                'meaningful_unique':c['raw_and_retained']['review_quality']['meaningful_unique_count']})
        elif report.get('wizard') and 'workload_plan' in report:text=decision_text(report,locale)
        elif report.get('wizard_text') and locale=='fa':text=report['wizard_text']
        else:text=('وضعیت ثبت‌شده پژوهش: ' if ix==0 else 'Recorded research status: ')+status
        if report.get('schema_version')!='market-research-1.10-v1':
            from .research_receipt import project, presentation_fields
            projection=project(report); timing=projection['time_accounting']
            progress['seconds']=None
            progress['legacy_reported_elapsed_seconds']=timing.get('legacy_reported_elapsed_seconds')
            # Preserve the historical text and mark its time values as historic
            # counters; never present a legacy budget ceiling as a measurement.
            notice=('زمان‌های متن تاریخی زیر صرفاً شمارنده‌های گزارش قدیمی‌اند؛ زمان مشاهده‌شده و شارژ حفاظتی تفکیک نشده و نامعلوم است.' if ix==0 else 'Historical text below preserves legacy counters; observed and protective times were not distinguished and remain unknown.')
            def display_legacy(v):return ('نامعلوم' if ix==0 else 'unknown') if v is None else json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else str(v)
            text=notice+'\n'+text+'\n'+'\n'.join(f'{k}: {display_legacy(v)}' for k,v in presentation_fields(projection))
    else:
        actual=state or 'welcome'
        if actual not in POSE:raise ValueError('unknown wizard state')
        if actual in ('complete','evidence'):actual='idle' # no proof without receipt
        text=('به سانی ایده‌یاب خوش آمدید. مسیر را انتخاب کنید: ۱. بررسی ایده؛ ۲. کشف آزاد؛ ۳. به‌روزرسانی. تا مجوز صریح، پژوهشی آغاز نشده است.' if ix==0 else 'Welcome to Sani IdeYab. Choose: 1. Feasibility; 2. Discovery; 3. Refresh. No research has started without approval.') if actual=='welcome' else LABEL[actual][ix]+('؛ هنوز رسید پیشرفت نداریم.' if ix==0 else '; no progress receipt yet.')
    ui=present(actual,locale,mode=mode,previous=previous)
    return {'schema_version':1,'presentation':ui,'locale':locale,'dir':'rtl' if ix==0 else 'ltr','state':actual,'pose':POSE[actual],'title':(('پیش‌نویس محفوظ','Draft saved')[ix] if report and report.get('status')=='draft_paused' else LABEL[actual][ix]),
            'text':text,'progress':progress,'research_receipt_sha256':binding,'static_only':ui.get('preferred','png')=='png','reduced_motion':mode!='auto','network_calls':0,'rendered_in_host':False}


def asset(pose):
    return verified(pose, 'png')


def render(view, *, mascot=True):
    """Honor explicit preferences and the OS setting. Never load a remote resource."""
    ix=int(view['locale']=='en')
    ui=view.get('presentation',{})
    loaded=asset(view['pose']) if mascot and ui.get('kind')!='text' else None
    picture=''
    if loaded:
        v,data=loaded
        alt=escape(v['alt_en' if ix else 'alt_fa'],quote=True)
        picture=f'<img class="sani" src="data:image/png;base64,{b64encode(data).decode("ascii")}" alt="{alt}" width="164" height="164">'
        if not view.get('reduced_motion',True):
            source=''
            for kind in ('webp','gif'):
                animation=verified(view['pose'],kind)
                if animation:
                    src=b64encode(animation[1]).decode('ascii')
                    source=f'<source type="image/{kind}" media="(prefers-reduced-motion: no-preference)" srcset="data:image/{kind};base64,{src}">'
                    break
            picture=f'<picture>{source}{picture}</picture>'
    names={'listings':('Listing','Listings'),'packages':('شناسه بسته','Package IDs'),'profiled':('صفحه محصول','Profiles'),'reviews':('نظر نگه‌داشته','Retained reviews'),'requests':('مصرف بودجه','Budget entries'),'request_cap':('سقف درخواست','Request cap'),'seconds':('ثانیه موتور','Engine seconds'),'seconds_cap':('سقف زمان','Time cap'),'uninspected_eligible':('واجد بررسی بدون PDP','Eligible without PDP')}
    names.update({'initial_usable':('PDP معتبر گروه اولیه','Initial usable PDPs'),'initial_eligible':('مخرج ثابت اولیه','Fixed initial denominator'),
        'current_usable':('PDP معتبر واجد فعلی','Current usable PDPs'),'current_eligible':('مخرج واجد فعلی','Current eligible denominator'),
        'canonical_verified':('محصول با هویت مستقل','Verified canonical products'),'raw_rows':('رکورد خام','Raw observations'),
        'meaningful_unique':('متن معنادار یکتا','Meaningful unique texts'), 'seconds':('حد پایین ثانیه مشاهده‌شده','Observed engine lower bound'), 'charged_engine_seconds':('ثانیه شارژ بودجه','Charged engine seconds'), 'unknown_duration_attempts':('مدت نامعلوم','Unknown-duration attempts'), 'legacy_reported_elapsed_seconds':('شمارنده تاریخی زمان','Legacy reported time counter')})
    cards=''.join(f'<div class="metric"><span>{escape(names.get(k,(k,k))[ix])}</span><strong>{escape(str(v))}</strong></div>' for k,v in view['progress'].items())
    lang=escape(view['locale']);direction=escape(view['dir']);title=escape(view['title']);body=''.join('<div class="choice-line">'+escape(line)+'</div>' if line.startswith(('۱.','۲.','۳.','1.','2.','3.')) else '<p>'+escape(line)+'</p>' for line in view['text'].splitlines() if line.strip());stamp=escape(view.get('research_receipt_sha256') or ('بدون رسید پژوهش' if ix==0 else 'No research receipt'))
    fallback='' if picture else ('<p class="small">' + ('نمایش متنی؛ تصویر غیرفعال یا در دسترس نیست.' if ix==0 else 'Text view; mascot disabled or unavailable.')+'</p>')
    return f'''<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>Sani | IdeYab — {title}</title><style>
:root{{color-scheme:light;--navy:#0F172A;--teal:#5EEAD4;--cream:#FFF2D8;--honey:#DE9D4F}}*{{box-sizing:border-box}}body{{margin:0;background:#f6faf9;color:var(--navy);font-family:Tahoma,Arial,sans-serif;font-size:16px;line-height:1.85}}main{{max-width:820px;margin:0 auto;padding:clamp(12px,4vw,36px)}}.brand{{font-weight:700;letter-spacing:.03em;border-bottom:3px solid var(--teal);padding-bottom:10px}}header{{display:flex;align-items:center;gap:18px;margin:22px 0;padding:16px;background:linear-gradient(125deg,#d9f6ec,#fff6e2);border-radius:24px}}.sani{{display:block;max-width:100%;width:164px;height:auto;aspect-ratio:1;border-radius:18px;object-fit:contain}}header>div{{min-width:0;overflow-wrap:anywhere}}.metric{{min-width:0;overflow-wrap:anywhere}}h1{{font-size:26px;line-height:1.5;margin:4px 0}}.small{{font-size:13px;color:#475569}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(122px,1fr));gap:10px}}.metric{{padding:10px;background:white;border:1px solid #cbd5e1;border-radius:10px;display:flex;flex-direction:column}}.metric span{{font-size:13px;color:#475569}}.metric strong{{font-size:20px;font-variant-numeric:tabular-nums}}.choices{{margin-top:18px;border-inline-start:4px solid #0f766e;background:white;border-radius:8px;padding:16px;overflow-wrap:anywhere}}.choices p{{margin:0 0 10px}}.choice-line{{border:1px solid #cbd5e1;background:#f8fafc;border-radius:10px;margin:10px 0;padding:12px;font-size:15px}}footer{{font-size:12px;color:#475569;overflow-wrap:anywhere;margin-top:18px}}@media(max-width:430px){{main{{padding:12px}}header{{gap:10px}}.sani{{max-width:90px}}h1{{font-size:20px}}}}@media(prefers-reduced-motion:reduce){{*{{animation:none!important;transition:none!important}}}}
</style></head><body><main><div class="brand" dir="ltr">SANI | IDEYAB</div><header>{picture}<div><div class="small">{'همراه پژوهش شما' if ix==0 else 'Your research companion'}</div><h1>{title}</h1>{fallback}</div></header><section class="grid" aria-label="{'شاخص‌های ثبت‌شده' if ix==0 else 'Recorded metrics'}">{cards}</section><section class="choices" aria-label="{'گزینه‌ها و محدودیت‌ها' if ix==0 else 'Choices and limitations'}">{body}</section><footer>{stamp}</footer></main></body></html>'''


def campaign_preview(view, plan):
    """Render the verified, post-adjudication basket separately from the raw screen."""
    from collections import Counter
    from .models import fingerprint
    from .execution import require
    x=plan['public_review_scope']
    c=x['campaign']
    host=c['runtime']
    sel=plan['selection']
    pages=sel['review_set']['pages']
    provider,=sel['providers']
    ids=[t['listing_id'] for t in x['targets']]
    require(x['basket_sha256']==fingerprint(x['targets']) and len(ids)==len(set(ids))
            and all(pages[k]['role'] in ('direct','substitute') and pages[k]['locator'][1]==provider
                    for k in ids),'different reviewed basket')
    roles=Counter(pages[k]['role'] for k in ids)
    whole=Counter(p['role'] for p in pages.values() if p['locator'][1]==provider)
    cost=x['adaptive_forecast'];delta=plan['delta'];cap=x['action_limits']
    summary=dict(store=provider,reviewed_pages=sum(whole.values()),store_roles=dict(whole),
            basket_roles=dict(roles),candidate_count=x['store_eligible'],authorized_count=len(ids),
            basket_sha256=x['basket_sha256'],sessions=c['session_limit'],
            rebuild=host['rebuild'],estimated_total_seconds=cost['estimated_total_seconds'],
            live_health='not_established_by_local_probe',additional_depth=None)
    view['review_preview']=summary
    if view['locale']=='fa':
        lines=[
            f"پیش‌نمایش طرح نظرها در {provider} بر پایهٔ داوری میزبان",
            f"از {sum(whole.values())} شرح معتبر فروشگاه، {whole['direct']} مستقیم و {whole['substitute']} جایگزین هستند.",
            f"در این طرح از {x['store_eligible']} گزینه، فقط {len(ids)} شناسه شامل {roles['direct']} مستقیم و {roles['substitute']} جایگزین مجاز می‌شوند.",
            f"سقف طرح {delta['requests']} اقدام پیاپی، {delta['seconds']} ثانیه موتور، {delta['wall_seconds']} ثانیه فعال، {c['elapsed_seconds']} ثانیه سپری‌شده و {delta['records']} ردیف است.",
            f"حد هر اقدام {cap['seconds']} ثانیه، {cap['records']} ردیف و {cap['bytes']} بایت است. برآورد آغازین با ذخیرهٔ گزارش {cost['estimated_total_seconds']} ثانیه است.",
            f"ظرفیت محلی {c['session_limit']} نشست است. بازسازی صریح برای {len(host['rebuild'])} شناسه پیش‌بینی شده است.",
            "سلامت زندهٔ منبع از آزمون محلی نتیجه نمی‌شود. عمق باقی‌مانده و پایان نامعلوم است. نتیجهٔ مجهول بازپخش نمی‌شود.",
            "بدون تأیید همین هش تماس انجام نمی‌شود. شناسه‌ها، مهلت و سقف‌های دقیق در ادامه آمده‌اند."]
        if provider=='myket':lines.append("نبود کنترل عمومی مایکت به معنی پایان نظرها نیست.")
    else:
        lines=[
            f"Reviewed public campaign for {provider}",
            f"Store profiles {sum(whole.values())}, direct {whole['direct']}, substitute {whole['substitute']}.",
            f"Authorized basket if approved {len(ids)} of {x['store_eligible']} candidates, direct {roles['direct']}, substitute {roles['substitute']}.",
            f"Up to {delta['requests']} serial turns, {delta['seconds']} engine seconds, {delta['wall_seconds']} active seconds, {c['elapsed_seconds']} elapsed seconds, {delta['records']} rows.",
            f"Each turn allows {cap['seconds']} seconds, {cap['records']} rows and {cap['bytes']} bytes. Starting estimate including report allowance {cost['estimated_total_seconds']} seconds.",
            f"Local capacity {c['session_limit']} sessions, explicit rebuild cohort {len(host['rebuild'])}.",
            "Depth and completion are unknown. An offline probe does not establish store health. Unknown sends never replay.",
            "Only this digest can be approved. Review the exact identifiers, limits and expiry below."]
        if provider=='myket':lines.append("A missing public Myket control does not establish an end.")
    view['text']='\n'.join(lines)
    if x.get('route_gate'):
        g=x['route_gate']
        summary['route_gate']=g
        if g.get('public_metadata'):
            lines.append('پس از کلیک روی ادامه، صفحهٔ بازار با اجازهٔ مبدأ یک درخواست خواندن می‌فرستد. شناسه‌های clientId و deviceId مرورگر خالی همراه نام بسته و بازه به api.cafebazaar.ir می‌روند و در پرونده ذخیره نمی‌شوند.' if view['locale']=='fa' else
                         'Each visible list click may use one preflight and one public read at api.cafebazaar.ir. The blank web context supplies clientId and deviceId with the product and range. These values are never logged.')
        if g.get('public_ui')=='public-review-render/2':
            lines.append('در خطای نمایش، متن عمومی معتبرِ پاسخ جدا از تحلیل و بدون شناسهٔ نویسنده نگهداری می‌شود.' if view['locale']=='fa' else
                         'After a display error, bounded public text is kept apart from analysis without author identifiers.')
        if g.get('public_ui') in ('public-review-render/1','public-review-render/2'):
            lines.append('تا دو فایل جاوااسکریپت یا شیوه‌نامه از خود بازار در سقف چهار خواندن هر کلیک.' if view['locale']=='fa' else
                         'Up to two same-store scripts or stylesheets within four reads per click.')
        if g.get('public_ui')=='public-review-observe/1':
            lines.append('کلیک تشخیصی فقط ساختار را بررسی می‌کند و هیچ داده‌ای نمی‌فرستد.' if view['locale']=='fa' else
                         'An inspection click records structure only and transmits nothing.')
        lines.append(('کنترل مسیر با یک بازکردن از همین بودجه، ادامه فقط پس از تأیید صفحه و پاسخ. هدف نخست ' if view['locale']=='fa'
                     else 'One charged check. Continue only after validated document and response. First target ')+g['first'])
        if g['fallback']:
            lines.append(('فقط پس از یک نتیجه مجهول، بررسی مستقل مجاز روی ' if view['locale']=='fa'
                         else 'After a single unknown only, separate check on ')+g['fallback'])
        view['text']='\n'.join(lines)
    view['title']=lines[0]
    return summary
