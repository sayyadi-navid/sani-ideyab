"""PDP-level competition by use. Never a feature, user count or actor attestation."""
import re
from functools import lru_cache
from .competitors import normalize
from .scope_relevance import ACTIONS, OBJECTS, AUDIENCES, HOSTILE, concept_ids

VERSION='application-workflow/1'
FLOW=r'(?:هزینه|مخارج|خرج|دخل|درآمد|تراکنش|مصارف|بودجه|واریز|برداشت)(?:ها|ی|م|ت|تان|ات|مان|هایت|های)?'
ACTION=r'(?:ثبت|درج|پیگیری|مدیریت|کنترل|ردیابی|دسته بندی|تفکیک|وارد کردن)'
INSIGHT=r'(?:تحلیل|گزارش(?: گیری)?|نمودار|پیش بینی|بررسی|ارزیابی|دسته بندی)'
def near(x,y,n=6):
    return rf'\b(?:{x})\b(?: \w+){{0,{n}}} (?:{y})\b'
def pair(x,y,n=6):
    return re.compile(near(x,y,n)+'|'+near(y,x,n))

OPERATE=pair(ACTION,FLOW)
ANALYSE=pair(INSIGHT,FLOW)
PLAN=re.compile(r'\b(?:بودجه بندی|برنامه ریزی مالی|پیش بینی(?: وضعیت)? مالی)\b')
PERSON=re.compile(r'\b(?:مالی|حسابداری|بودجه|امور مالی|پول|حساب ها|دارایی ها|خرج ها|هزینه ها) (?:شخصی|فردی|خانواده|خانوادگی|من|خودم|خودت|خودتان|خود|تو|ات|تان|هایت)\b|\b(?:پولت|پولتان|دخل و خرجت|مالیت|مالی شخصی|هزینه هایت|مخارجت|هزینه های خودت|هزینه های خود|خرج هایت|ثروت خالصت)\b')
ADVISER=pair(r'دستیار|مشاور|مشاوره|مدیر مالی|راهنمایی|همراه',r'هوشمند|هوش مصنوعی',4)
ASSISTED=pair(r'هوش مصنوعی|هوشمند|پیشنهاد\w*',r'تحلیل|دسته بندی|توصیه|پاسخ|راهنمایی|تصمیم گیری|گفت وگو|مشاوره',5)
ADVICE=pair(r'پیشنهاد\w*|راهنمایی|مشاوره|مشاور|پاسخ|گفت وگو',r'مالی|اقتصادی|پول|بودجه|پس انداز|دارایی|خرج|هزینه|سرمایه',7)
ACTOR=re.compile(r'\b(?:حسابدار(?:ان)?|مدیر مالی|صندوقدار|حقوق و دستمزد|کارفرما|مشتریان فروشگاه|مدیر فروش|اپراتور|فروشنده|پذیرنده|فروشگاه دار|صاحب مغازه|رقیب|برنامه دیگر|سایر برنامه ها|حسابدار شما|برنامه رقیب|تنها برای مشاهده|دسترسی خواندن|فقط خواندنی|فقط مشاهده|فقط می تواند ببیند)\b')
CONTEXT=re.compile(r'\b(?:آموزش\w*|یادگیری|دوره آموزشی|مقاله\w*|اخبار|معرفی بهترین|نسخه بعد|در آینده|به زودی|خواه\w* شد|در دست توسعه|فرض کن|تصور کن|کلمات کلیدی|کلیدواژه\w*)\b')
PROHIBITED=re.compile(r'\b(?:نمی\w*|ندار\w*|نیست\w*|نخواهد|نشد\w*|غیرممکن|ممنوع|ناتوان|عدم|فاقد|بدون|هرگز|نه|حذف شد\w*|پشتیبانی نکرد\w*)\b')
VERTICAL=re.compile(r'\b(?:خودرو\w*|ماشین|بنزین|سوخت|فروشگاه|مغازه|شرکت|رستوران|انبار|پروژه|سفر|موتور سیکلت|ناوگان|کسب و کار|تجاری)\b')
CATALOG=re.compile(r'^(?:نسخه [0-9]|دانلود (?:برنامه|اپلیکیشن)|آخرین به روزرسانی این برنامه|این برنامه با حجم|نصب برنامه|کلمات کلیدی)')
SPLIT=re.compile(r'[^.!?؟؛;\n]+')
# A negative sentence is a counter only for the proposition it denies.
# Clauses describing a missing prerequisite are not denials of an operation.
CONDITION=re.compile(r'\b(?:بدون نیاز|نیازی به|با تایید|بدون تایید|بدون اجازه|مشروط به|فقط در صورت|به شرط|صرفا در صورت|بدون رضایت)\b')
DENIAL=re.compile(r'\b(?:نیست|نیستند|عدم|ندار\w*|نشد\w*|ممنوع|غیرممکن|فاقد|حذف شد\w*|هرگز|نه|نخواه\w*|نمی (?:توان\w*|کند|کن\w*|شو\w*|ده\w*|گیرد|پذیرد|آورد)|نمیشو\w*|نمیکن\w*|نمیتوان\w*)\b')
UNSUPPORTED=re.compile(r'\b(?:بدون|فاقد) (?:(?:امکان|قابلیت|پشتیبانی از|ابزار) )?(?:ثبت|درج|تحلیل|مدیریت|کنترل|گزارش|بودجه بندی|دستیار|مشاور|دسته بندی|پیشنهاد|هوش مصنوعی)\b')
def polarity(s):
    if ACTOR.search(s) or CONTEXT.search(s) or re.search(r'\bفقط .{1,60} نیست\w*\b',s):
        return 'unproven'
    if re.search(r'\bفقط .{1,66} نمی (?:کنی|کنید|شه|شود)\b',s):return 'unproven'
    if UNSUPPORTED.search(s):return 'negative'
    if not PROHIBITED.search(s):
        return 'narrow_context' if VERTICAL.search(s) else 'positive'
    if CONDITION.search(s):return 'unproven'
    contrast=re.search(r'\bنه (.*)$',s)
    if contrast and not re.search(FLOW+'|'+ACTION+'|مالی|تحلیل|مشاور|دستیار|شخصی',contrast[1]):
        return 'unproven'
    # Count existential / operational denials, abstain on the negation of
    # difficulty, need, or other predicates which cannot establish a conflict.
    if re.search(r'\b(?:سخت|پیچیده|دشوار|لازم|ضروری|مشکل|نیاز|نگران|نیازی)\b.{0,30}\bنیست\w*\b',s):
        return 'unproven'
    if DENIAL.search(s):return 'negative'
    return 'unproven'

@lru_cache(maxsize=32)
def _applies(kind,audience,jobs):
    roles=concept_ids(audience,AUDIENCES)
    return (kind=='utility' and 'personal' in roles and
            any('personal_money_flow' in concept_ids(job,OBJECTS) and
                concept_ids(job,ACTIONS).intersection(('manage','record')) for job in jobs)
            and any(re.search('هوشمند|هوش مصنوعی',normalize(j)) for j in jobs))

def applies(scope):
    return _applies(scope.get('kind'),scope.get('audience',''),tuple(scope.get('jobs',())))

def qualify(scope,description,prior):
    """Each positive is anchored to a clause in the unaltered full description.
    No card, query echo, package id or review text participates. Missing links abstain.
    """
    if not applies(scope):return prior
    norm=normalize(description)
    if HOSTILE.search(norm):
        return {**prior,'application':'uncertain','application_reason':'untrusted_instructions_in_description','use_spans':[]}
    if any(normalize(x) in norm for x in scope.get('exclusion_terms',()) if normalize(x)):
        return prior
    role,reason,trace=_roles(description)
    if not role:return prior
    return {**prior,'application':role,'application_reason':reason,
            'use_spans':[dict(kind=k,span=[i,j],polarity=p) for k,i,j,p in trace],
            'direct_claim_permitted':False,'semantic_verified':False}

@lru_cache(maxsize=128)
def _roles(description):
    pos={};neg={};blocked={};vertical={}; trace=[]
    for m in SPLIT.finditer(description):
        s=normalize(m[0])
        if not s or CATALOG.match(s) or 'در مایکت در دسترس است' in s or len(s)>480:continue
        kinds=[]
        if OPERATE.search(s):kinds.append('money_workflow')
        if ANALYSE.search(s) or PLAN.search(s):kinds.append('insight')
        if PERSON.search(s):kinds.append('personal_context')
        if ADVISER.search(s):kinds.append('intelligent_assistant')
        if ASSISTED.search(s) or ADVICE.search(s):kinds.append('decision_support')
        if not kinds:continue
        pol=polarity(s)
        dest={'positive':pos,'unproven':blocked,'negative':neg,'narrow_context':vertical}[pol]
        for kind in kinds:
            if kind not in dest:
                dest[kind]=m.span()
                trace.append((kind,*m.span(),pol))
    spans=tuple(trace)
    if 'money_workflow' not in pos:
        if 'money_workflow' in neg or 'money_workflow' in blocked:
            return 'uncertain','no_affirmed_consumer_workflow',spans
        if 'money_workflow' in vertical:return 'adjacent','specialized_expense_context',spans
        return None,None,()
    if 'money_workflow' in neg or 'personal_context' not in pos or 'personal_context' in neg:
        if 'money_workflow' in neg:return 'uncertain','conflicting_money_workflow',spans
        return None,None,()
    if ('decision_support' in pos and 'intelligent_assistant' in pos
            and not {'intelligent_assistant','decision_support','insight'}.intersection(neg)
            and len(set(pos.values()))>1):
        return 'direct','personal_money_workflow_with_intelligent_support',spans
    if 'insight' in pos and 'insight' not in neg:
        return 'substitute','personal_money_workflow_with_analysis',spans
    return 'adjacent','personal_money_workflow_only',spans

