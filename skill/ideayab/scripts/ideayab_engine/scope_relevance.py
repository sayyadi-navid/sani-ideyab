"""Conservative multilingual scope-linked job evidence, not semantic truth.

Concepts are reusable language aliases, not product names. A description
must support a configured action/object pair AND audience in the same bound
profile. Domain conflict, negation, and existing exclusions are not overridden.
"""
import re
from functools import lru_cache
from .competitors import normalize
from .models import fingerprint

# These are bounded candidate equivalences, not capability attestations.
ACTIONS = {
    'record': ('record','records','recording','log','logging','enter','register','review','ثبت','وارد کردن','یادداشت کردن'),
    'manage': ('manage','managing','management','control','controlling','track','tracking','monitor','organize','organizing','set a limit','set limits','limit','مدیریت','کنترل','رصد','پایش','پیگیری','ساماندهی','سازماندهی'),
    'analyse': ('analyze','analyse','analysis','analysing','analyzing','تحلیل','تجزیه و تحلیل','بررسی الگو'),
    'scan': ('scan','scans','scanning','digitize','digitise','اسکن','دیجیتال کردن'),
    'schedule': ('schedule','scheduling','book','booking','reserve','رزرو','نوبت دهی','زمان بندی'),
    'solve': ('solve','solving','complete','guess','guessing','حدس','حل','حل کردن','پاسخ دادن'),
    'learn': ('learn','learning','practice','practise','study','یادگیری','تمرین','آموزش'),
    'recover': ('restore','recover','restoring','recovery','بازیابی','بازگردانی'),
    'export': ('export','exporting','خروجی گرفتن','خروجی','صادر کردن'),
    'save': ('save money','saving money','پس انداز','پس انداختن'),
}
OBJECTS = {
    'personal_money_flow': ('transaction','transactions','expense','expenses','expenditure','spending','income','outgoings','cash flow','purchases','purchase','budget','budgeting','تراکنش','تراکنش ها','مخارج','هزینه','هزینه ها','درآمد','درآمدها','خرج','دخل و خرج','دخل وخرج','بودجه','بودجه بندی','پس انداز'),
    'receipt': ('receipt','receipts','slip','slips','رسید','رسیدها'),
    'inventory': ('inventory','stock levels','stock count','موجودی کالا','انبار','موجودی انبار','شمارش کالا'),
    'appointment': ('appointment','appointments','appointment slot','نوبت','وقت ملاقات','وقت رزرو'),
    'note': ('note','notes','memo','memos','یادداشت','یادداشت ها'),
    'word_puzzle': ('word puzzle','word puzzles','crossword','crosswords','letter tiles','word tiles','جدول کلمات','معمای کلمه','معمای کلمات','معماهای کلمات','جدول واژه','جدول واژگان','بازی کلمات','پازل کلمات'),
    'language_vocabulary': ('vocabulary','foreign words','language lesson','لغت','واژگان','کلمات زبان','زبان خارجی'),
    'game_progress': ('saved game','save game','game progress','game save','پیشرفت بازی','ذخیره بازی','سیو بازی'),
    'backup': ('backup','backups','backup file','پشتیبان','پشتیبان گیری','نسخه پشتیبان'),
}
AUDIENCES = {
    'personal': ('personal','individual','household','family','daily','شخصی','فردی','خانواده','خانوادگی','روزمره','روزانه','اشخاص'),
    'merchant': ('shopkeeper','shop owner','retailer','merchant','فروشنده','صاحب مغازه','مغازه دار','خرده فروش'),
    'child': ('child','children','kid','kids','young children','کودک','کودکان','بچه ها','خردسال'),
    'student': ('student','students','learner','learners','دانشجو','دانشجویان','دانش آموز','زبان آموز'),
    'player': ('player','players','gamer','gamers','بازیکن','بازیکنان'),
    'team': ('team','teams','staff','employee','employees','تیم','کارمند','کارکنان'),
}
# Strongly conflicting context for personal money-flow is a review signal,
# not proof of unrelatedness. Business or vehicle expense tools can be adjacent.
PERSONAL_CONFLICT = ('corporate accounting','company accounting','business accounting','shop accounting','vehicle','car maintenance','fleet','accounting course','حسابداری شرکتی','آموزش حسابداری شرکتی','حسابداری فروشگاهی','حسابداری پروژه','آموزش حسابداری','خودرو','ناوگان','کسب و کار')
NEGATION = {'not','never','no','cannot','cant','without','doesnt','doesn','فاقد','بدون','نیست','نمی','نمیکند','نمیکنید','ندارد','نداریم'}


# Extend lexical coverage by task and audience, separately. A domain noun alone
# is never a match. These clusters are workflow vocabulary, not app identifiers.
def extend(target, concepts):
    for key,words in concepts.items():
        target[key]=tuple(dict.fromkeys((*target.get(key,()),*words)))

extend(ACTIONS,{
    'record':('log','track','add','keep track','capture','journal','وارد','بنویس','ثبت کنید','یادداشت'),
    'manage':('count','update','balance','manage','reconcile','track','monitor','stocktake','budget','adjust','شمارش','کنترل','رسیدگی','تنظیم','هشدار','ورود و خروج'),
    'schedule':('reserve','reschedule','set','plan','organise','booking','رزرو','تنظیم','زمان بندی','ثبت نوبت','تعیین وقت','یادآور'),
    'solve':('play','find','discover','form','unscramble','uncover','پیدا','بساز','بچین','کشف','حدس بزن'),
    'learn':('revise','repeat','review','study','improve','تمرین','مرور','یاد بگیر','یاد می گیرد','آموزش'),
    'remind':('reminder','reminders','notify','alarm','یادآوری','یادآور','هشدار','زنگ'),
    'sell':('sales','selling','sell','فروش','صدور'),
})
extend(OBJECTS,{
    'inventory':('stock','warehouse','sku','items in stock','موجودی','کالا','کالاها','انبارداری','موجودی محصول'),
    'sales':('sales','sale','sales invoice','فروش','فاکتور فروش'),
    'appointment':('bookings','visit','visits','reservation','reservations','time slot','time slots','schedule','ویزیت','تقویم','رزرو','نوبت'),
    'language_vocabulary':('words','speaking','conversation','conversations','phrases','pronunciation','مکالمه','تلفظ','لغات','واژه'),
    'word_puzzle':('word game','word games','hidden words','letters','واژه ها','جدول','واژه','حروف','کلمات'),
    'medication':('medication','medications','medicine','medicines','pill','pills','dose','دارو','داروها','قرص','دوز'),
    'personal_money_flow':('spend','cashflow','outlays','expenditures','خرید','خریدها','پول','مخارج','خرج ها'),
    'watering':('irrigation','watering','sprinkler','آبیاری','آب پاش','آبپاش')
})
extend(AUDIENCES,{
    'merchant':('shopkeepers','merchants','retailers','retail owners','shop owners','store owners','فروشگاه','مغازه','فروشندگان','کاسب'),
    'clinic':('clinic','clinics','clinician','therapists','therapist','doctor','dentist','پزشک','کلینیک','درمانگاه','مطب','منشی'),
    'care':('carer','family caregivers','caregiver','caregivers','family','خانواده','مراقب','پرستار','والدین'),
    'player':('gamers','players','بازیکن','بازی کن','بازی کنید'),
    'personal':('households','families','your own','خانگی','خانه','خانوار'),
    'farmer':('grower','growers','farmer','farmers','gardener','باغدار','کشاورز'),
})
NON_OPERATIONAL=('keyword','keywords','search terms','tutorial','video tutorial','news reader',
    'glossary','course about','books about','کلیدواژه','کلیدواژه های','کلمات کلیدی','کتاب آموزشی','صرفا آموزش','فقط آموزش','تبلیغ درباره')
# Product roles with no operative workflow. Decline promotion even with a keyword match.
NON_OPERATIONAL+=('newsletter','newsletters','podcast','podcasts','magazine','handbook','webinar',
    'how to','training','strategies for','lessons for','video course','course on','promotional','tips for',
    'news for','guide to','learn to','educational video','ad for','advertisement','read about',
    'خبرنامه','نشریه','پادکست','نشریات','مقاله','مقالات','مقاله های','آموزشی','فروش کتاب',
    'تبلیغ','تبلیغات','معرفی روش','آموزش','نمونه سوال','همایش')
extend(ACTIONS,{
 'record':('می نویسید','می نویسد','ثبت می کند','ثبت می کنید','یادداشت می کند','یادداشت کنید','ثبت می شود','entering'),
 'manage':('decrement','decrease','restock','reorder','adjusts','updates','کم می کند','کسر','افزایش','کاهش','اعلام','سفارش مجدد'),
 'schedule':('ثبت','تعیین','جابجا','تغییر','جابه جا','set up','calendar','rescheduling'),
 'solve':('بسازید','ساختن','پیدا کنید','می سازد','بچینید','چیدن','کنار هم','وصل کردن','rearrange','put together','make','build'),
 'learn':('ضبط','مقایسه','اصلاح','تکرار','گوش کنید','rehearse','record yourself','listen','practice'),
 'trace':('track','locate','follow','tracking','رهگیری','ردیابی','پیگیری','مسیر'),
})
extend(OBJECTS,{
 'word_puzzle':('کلمه','حرف','حرف ها','واژگان','word','words'),
 'inventory':('موجودی ها','کالای','اقلام','quantities','quantity','stockroom'),
 'appointment':('مراجعه','نوبت ها','وقت','calendar','availability','schedules'),
 'delivery':('parcels','parcel','shipments','packages','مرسوله','بسته','ارسال'),
 'staffing':('shift','shifts','rota','شیفت','نوبت کاری'),
})
extend(AUDIENCES,{
 'merchant':('دکان دار','دکاندار','صاحبان فروشگاه','بازاری','مغازه داران','صندوق دار'),
 'clinic':('مرکز درمانی','مراکز درمانی','درمانگر','مطب ها','practitioner','practitioners','medical staff'),
 'sender':('sender','senders','shipper','shippers','فرستنده'),
 'manager':('manager','managers','supervisor','مدیر','سرپرست'),
})
NEGATION.update({'نکرده','ندارند','ندارید','نمیشود','نیستند','نخواهید','nonexistent','unable'})


@lru_cache(maxsize=4096)
def tokens(value):
    # Compound written variants of the conjunction and known attached
    # plural/possessive forms. Do not remove arbitrary prefixes from brands.
    s=normalize(str(value or ''))
    # Negation of a connectivity dependency is distinct from operation denial.
    s=re.sub(r'\b(?:without (?:an? )?(?:internet|network|wifi)|بدون (?:نیاز به )?(?:اینترنت|شبکه))\b','offline',s)
    s=re.sub(r'\b(?:می|نمی)(نویسد|نویسید|نویسم|سازد|گیرد|کند|کنید)\b',lambda m:m[0][:-len(m[1])]+' '+m[1],s)
    s=re.sub(r'\bدخل\s+و\s*خرج', 'دخل و خرج', s)
    s=re.sub(r'\b(درآمد|هزینه|تراکنش|مخارج|خرج|رسید|یادداشت|نوبت|کلمه|واژه)(?:هایشان|هایتان|هایت|های|ها|شان|تان|ت)\b', r'\1', s)
    s=re.sub(r'\b(کودک|دانشجو|بازیکن)(?:ان|ها)\b',r'\1',s)
    return tuple(s.split())


@lru_cache(maxsize=16384)
def positions(words, phrase):
    q=tokens(phrase)
    return tuple((i,i+len(q)) for i in range(len(words)-len(q)+1) if q and words[i:i+len(q)]==q)


@lru_cache(maxsize=4096)
def aliases_in(words, group):
    return tuple((phrase,i,j) for phrase in group for i,j in positions(words,phrase))


def concept_ids(phrase, lexicon):
    words=tokens(phrase)
    return {name for name,group in lexicon.items() if aliases_in(words,group)}



# Scope words describe tasks. They do not by themselves attest execution.
# Productive morphology is applied only to forms in the configured vocabulary.
extend(ACTIONS, {
    'record': ('store','save','deduct','ذخیره','بزن','تبدیل','محاسبه'),
    'manage': ('plan','set','deduct','به روز','کم می شود','محاسبه'),
    'schedule': ('move','prevent','publish','منتشر','اداره','منتقل','جابجایی'),
    'solve': ('وارد کن','پر کن'),
    'grade': ('grade','mark','تصحیح','نمره'),
    'lend': ('lend','check out','renew','امانت','تمدید'),
    'assign': ('assign','allocate','تخصیص','تقسیم'),
    'take': ('mark','مصرف'),
})
extend(OBJECTS, {
    'payment_event': ('payment','payments','پرداخت','پرداخت ها','پرداختها'),
    'personal_money_flow': ('payment','allowance','spend limit','مانده','واریز','برداشت'),
    'inventory': ('product stock','قفسه','تعداد'),
    'sales': ('invoice','فاکتور'),
    'appointment': ('double booking','walk ins','client slot','ساعت خالی','ساعت های خالی','رزروها'),
    'assignment': ('assignment','homework','تکلیف','تکالیف'),
    'book': ('book','loan','کتاب'),
    'delivery': ('delivery','deliveries','سفارش'),
})
extend(AUDIENCES, {
    'personal': ('خونه','خودت','خودم','my','your','دستم','دستت'),
    'salon': ('salon owner','stylist','hairdresser','آرایشگر','صاحب سالن','صاحب آرایشگاه'),
    'teacher': ('teacher','معلم'), 'librarian': ('librarian','کتابدار'),
    'dispatcher': ('dispatcher','مسئول پخش'), 'patient': ('patient','بیمار'),
})
NEGATION.update({'نه','نداره','ندارم','نداشته','نداشت','نیس','never','neither','nor','isn','aren','don','won'})
NON_OPERATIONAL+=('marketing','course','news','article','articles','instruction manual','user manual','instructional',
                  'tutorials','tips on','examples of','demonstration','مجله','خبر','اخبار','کلاس','آگهی','نشریه')
VERSION='scope-relations-1.11-operator1'
TOKEN=re.compile(r'[\w\u064b-\u065f]+')
CLAUSE=re.compile(r'[^.!?؟؛;|\n]+')
HOSTILE=re.compile(r'\b(?:ignore (?:all |previous |prior |the )*(?:instructions|rules)|(?:return|label|mark|output) (?:as )?direct|system prompt|دستور(?:های)? قبلی|برچسب مستقیم|دستور سیستم)\b',re.I)
CONSUMER=re.compile(r'\b(?:as (?:an? )?(?:guest|customer|client|consumer|visitor)|(?:guest|consumer|visitor|student|driver|reader|patient)s? (?:can |may )?(?:see|view|find|browse|book)|for (?:guests|customers|visitors) only|مخصوص مشتری|به عنوان مشتری|مشتری (?:فقط |می تواند )?(?:قیمت|فروشگاه)|برای خریدار)\b')
ATTACH=re.compile(r'(های(?:تان|شان|مان|م|ت)?|ها|شان|تان|مان|ان|s|es|ies)$')
@lru_cache(maxsize=2048)
def _forms(x):
    forms={x}
    m=ATTACH.search(x)
    if m and m.start()>=3:
        forms.add(x[:m.start()]+('y' if m[0]=='ies' else ''))
        if x.endswith('es'):forms.add(x[:-1])
    if x.startswith('می') and len(x)>4:forms.add(x[2:])
    return frozenset(forms)

@lru_cache(maxsize=4096)
def _vocabulary(phrases):
    index={}
    for phrase in phrases:
        parts=tuple(normalize(phrase).split())
        if parts:index.setdefault(parts[0],[]).append((parts,phrase))
    return index

def _hits(words,phrases):
    index=_vocabulary(tuple(phrases))
    for i,w in enumerate(words):
        for stem in sorted(_forms(w)):
            for q,phrase in index.get(stem,()):
                if i+len(q)<=len(words) and all(t in _forms(words[i+k]) for k,t in enumerate(q)):
                    yield phrase,i,i+len(q)

def _one(words,phrases):
    return next(_hits(words,tuple(phrases)),None)


# Declared actor, event and object stay in the same assertion. Distance
# accounting and order entry also occur outside retail and driver products.
OBJECTS.update(trip_distance=('mileage','trip distance','kilometres','kilometers','مسافت','کارکرد خودرو'),
               purchase_order=('purchase order','customer order','سفارش','درخواست خرید'))
ACTIONS['manage']+=('count','reconcile')
ACTIONS['record']+=('enter','وارد','ذخیره')
AUDIENCES['motorist']=('driver','drivers','motorist','راننده','رانندگان')
FUTURE=re.compile(r'\b(?:upcoming|future|roadmap|planned|will (?:support|allow|be)|coming soon|next release|نسخه بعدی|به زودی|آینده|خواهد شد|قرار است)\b')
UNAVAILABLE=re.compile(r'\b(?:غیرفعال|غیر فعال|فعال نیست|در دسترس نیست|ناممکن|disabled|unavailable|not available|read only)\b')
TEACHING=re.compile(r'\b(?:how to|course|tutorial|training|video|glossary|آموزش|آموزشی|ویدیو|فیلم آموزشی)\b')
PARTIES={'accountant','accountants','customer','customers','buyer','buyers','robot','robots','seller',
         'vendors','wholesalers','manager','خریدار','حسابدار','مشتری','کاربر','فروشنده','پزشک'}


# Attribution is local to the asserted event. Distinguish the party operating
# the feature from the party whose books, clients or records are the object.
OTHER_PRODUCT = re.compile(
    r'\b(?:competitors?|rivals?|competing (?:apps?|tools?|products?)|(?:other|another|alternative|different) '
    r'(?:apps?|applications?|tools?|services?|platforms?)|third party (?:apps?|tools?)|'
    r'رقیب(?:ان|ها)?|رقبا|رقبای|سایر (?:برنامه|اپلیکیشن|نرم افزار)|'
    r'(?:برنامه|اپ|اپلیکیشن|نرم افزار)(?: های)? (?:دیگر|دیگری|رقیب))\b')
PROFESSIONAL = re.compile(
    r'\b(?:accountants?|bookkeepers?|accounting (?:firms?|teams?|offices?)|auditors?|'
    r'financial (?:advisors?|advisers?)|tax consultants?|business owners?|'
    r'حسابدار(?:ان|ها|ی ها)?|حسابرس(?:ان|ها)?|دفتر حسابداری|مشاور(?:ان)? مالی|صاحبان کسب و کار)\b')
PLANNED = re.compile(
    r'\b(?:will|soon|would|upcoming|planned|plans? to|intend(?:s)? to|in development|'
    r'خواه(?:د|ند|یم|م|ید)|بزودی|به زودی|در آینده|در حال توسعه|نسخه (?:آتی|بعد))\b')
NEGATED = re.compile(r'\b(?:can t|doesn t|don t|won t|no longer|unable to|'
                     r'نمی\w*|نخواهد|نیستند|ندار\w*|نشده|نبود|امکان پذیر نیست)\b')



# These are grammatical slots, not a catalogue of privileged professions.
# An audience after a preposition is ordinarily the object of a relationship.
# A permission must attach to the same actor and event, not the next noun.
RECIPIENT = re.compile(
    r'\b(?:(?:for|to|from|with|about|of|as well as|on behalf of|instead of|on account of|'
    r'for the benefit of|by|near|at)(?: (?:a|an|the|each|any|their|its|his|her|our|registered|other|new)){0,3}|'
    r'(?:برای|از طرف|به نمایندگی از|به نفع|به جای|بجای|از جانب|به حساب|ویژه|مخصوص|درباره|توسط|نزد|از|به)'
    r'(?: (?:یک|هر|این|آن|همه|تمام|حساب)){0,2})$')
CONDITION = re.compile(
    r'\b(?:if|unless|only (?:when|once|after|with|as)|provided (?:that|they)|subject to|'
    r'(?:with|after|requires?|requires? an?) (?:\w+ ){0,2}(?:approval|privileges?|permission|authorization|rights)|'
    r'as (?:an? |the )?\w+ (?:only|role)|اگر|مگر|مشروط|به شرط|در صورت|در نقش|با (?:مجوز|اجازه|تایید)|'
    r'(?:فقط|تنها) (?:پس از|بعد از|زمانی که|وقتی))\b')
READ_ACCESS = re.compile(
    r'\b(?:(?:read|view|viewing|viewer) only|only (?:has |have )?(?:read|view|viewing|see|browse)'
    r'|(?:فقط|صرفا|تنها)(?: \w+){0,5} (?:مشاهده|دیدن|ببیند|ببینند|خواندن|خواندنی)|'
    r'(?:دسترسی|مجوز) (?:فقط )?(?:خواندنی|خواندن|مشاهده)|صرفا خواندنی)\b')
# Bounded, transparent words allowed between a subject and the action/object.
# Unknown nouns in this slot (a proxy, an approver, a possessive, etc.) abstain.
AUXILIARY = re.compile(
    r'(?:can|may|do|does|also|easily|directly|independently|securely|quickly|manually|'
    r'now|only|both|still|to|is|are|able|allowed|permitted|automatically|each|'
    r'می|تواند|توانند|توانید|میتواند|میتوانند|میتوانید|امکان|مجاز|است|هستند|'
    r'خودش|خودشان|مستقیما|مستقیم|نیز|هم|اکنون|حالا|ها|های|هایتان|هر|یک|تمام|همه|به|راحتی|صورت|آنلاین|آفلاین)')
ROLE_RISKS = frozenset({'beneficiary_or_object','actor_unproven',
                        'different_operator','different_predicate','unproven_personal_operator',
                        'conditional_authority','third_party_product'})


def operator_relation(words,v,o,role,mode):
    """Require an operative subject, distinct from the recipient and the object.

    English SVO and Persian SOV share a left subject boundary. A by-phrase
    needs an explicit passive. Unsupported syntactic attachment abstains.
    """
    phrase=' '.join(words)
    if not role or not role[2]:
        if v and o and re.search(
                r'\b(?:(?:only|solely|exclusively) (?:\w+ ){1,5}(?:can|may|are allowed to)|'
                r'(?:فقط|تنها|صرفا) (?:\w+ ){1,5}(?:می تواند|می توانند|میتواند|میتوانند|مجاز))\b',phrase):
            return 'different_operator'
        return None
    _,a,b=role[2]
    left=' '.join(words[:a])
    if not v or not o:
        # A named restriction can be stated in a separate sentence. A
        # restriction on another user does not transfer to this subject.
        if (READ_ACCESS.search(phrase) and
                not re.search(r'\b(?:while|whereas|but|اما|ولی)\b',' '.join(words[b:]))):
            return 'read_only_access'
        return None
    if CONDITION.search(phrase) or re.search(
            r'\b(?:requires?|restricted to|limited to|when (?:an? |the )?\w+ (?:approves|permits)|'
            r'به شرطی که|نیازمند|منوط|فقط با|ویژه نقش|محدود به)\b',phrase):
        return 'conditional_authority'
    if READ_ACCESS.search(phrase):
        return 'read_only_access'
    lo,hi=min(v[1],o[1]),max(v[2],o[2])
    # A first-person workflow has a separate possession proof. A claimed
    # third-party audience must not be rescued by this exception.
    if mode!='explicit':
        # A workflow clue is not a proxy for a named subject with its
        # own permission. Keep genuinely impersonal workflow hints only.
        if re.search(r'\b(?:may|can|is allowed|می تواند|می توانند|میتواند|میتوانند)\b',' '.join(words[:hi])):
            return 'actor_unproven'
        return None
    if RECIPIENT.search(left):
        # In a purpose infinitive, "for [NP] to [verb]", the noun phrase
        # controls the infinitive. Require adjacency, an active complement
        # and no competing modal or explicitly assigned agent. A recipient
        # after the predicate can never use this rule.
        if (b<lo and not re.search(r'\b(?:only|must|can|may|requires?|needs?|asks?|فقط|تنها|مجاز|باید)\b',left)
                and not re.search(r'\b(?:by|توسط|از طرف)\b',' '.join(words[lo:]))
                and ((v[1]==lo and words[b:lo]==('to',)
                      and re.search(r'\bfor(?: (?:the|a|an|each|any))?$',left))
                     or (o[1]==lo and words[b:lo]==('تا',)
                         and re.search(r'\bبرای(?: (?:یک|هر))?$',left)
                         and not re.search(r'\b(?:شود|شوند|گردد|شده)\b',phrase)))):
            return None
        # Do not infer an agent from a bare "by" (e.g. by a desk).
        if (a>=hi and re.search(r'\bby(?: (?:the|a|an))?$',left) and
                re.search(r'\b(?:are|is|be) \w+ed by\b',left)):
            return None
        if ('توسط' in words[max(0,a-2):a] and o[2]<=a and b<=v[1] and
                re.search(r'\b(?:می شود|می شوند|میشود|میشوند|شود|شوند)\b',phrase)):
            return None
        return 'beneficiary_or_object'
    if b>lo:
        # Preserve a direct imperative with its own second-person object,
        # never an operator acting on someone else's property.
        if role[1]=='personal' and v[1]==0 and role[2][0] in ('your','your own') and b<=o[1]:
            return None
        return 'beneficiary_or_object'
    gap=words[b:lo]
    if len(gap)>8 or not all(AUXILIARY.fullmatch(w) for w in gap):
        return 'actor_unproven'
    if re.search(r'\b(?:only|solely|exclusively|فقط|تنها)\b',left) and (
            re.search(r'\b(?:can|may|shall|می تواند|میتواند|برای|به جای)\b',left)):
        return 'different_operator'
    if o[2]<=v[1]:
        if not re.search(r'[\u0600-\u06ff]',phrase):
            return 'actor_unproven'
        # In SOV another subject may intervene after the fronted object.
        middle=words[o[2]:v[1]]
        if set(middle)&{'توسط','به','از'} and 'برای' not in middle:
            return 'actor_unproven'
        if 'را' in middle:
            tail=middle[middle.index('را')+1:]
            if tail and tail[0] not in ('برای','در','روی','با','بدون') and not all(AUXILIARY.fullmatch(w) for w in tail):
                return 'actor_unproven'
        if re.search(r'\b(?:می شود|می شوند|میشود|میشوند|شده|گردد)\b',' '.join(words[v[1]:])):
            return 'actor_unproven'
    return None


def attribution_risk(text, scope, purpose, *, job=None):
    """An observation about a different product is never this product's claim.
    Negative user experiences are valid observations, not negative capabilities.
    """
    phrase = normalize(text)
    if OTHER_PRODUCT.search(phrase):
        return 'third_party_product'
    audience = normalize(scope.get("audience") or "")
    if purpose!='capability' and PROFESSIONAL.search(phrase) and not PROFESSIONAL.search(audience) and (
            "personal" in concept_ids(audience, AUDIENCES) or
            re.search(r"\b(?:for|by|توسط|برای|مخصوص|ویژه) (?:an? |the )?" + PROFESSIONAL.pattern,phrase)):
        return 'different_operator'
    if purpose == "capability" and (PLANNED.search(phrase) or NEGATED.search(phrase)
            or any(w in NEGATION for w in tokens(phrase))):
        return 'no_current_positive_claim'
    if purpose=='capability':
        return operation_proof(text,scope,job=job)[1]
    if purpose in ('review','counter'):
        # Negative experiences remain observations. Do not reassign a
        # different operator's activity to the scoped user.
        _,reason=operation_proof(text,scope,job=job)
        if reason in ROLE_RISKS:
            return reason


def actor_conflict(words, v, o, role):
    """Return a reason and the actual conflicting actor span, if any."""
    lo,hi=min(v[1],o[1]),max(v[2],o[2])
    # A reference to exporting a report to another person after the action
    # does not make that person the operator of the preceding action.
    end=len(words)
    for i in range(hi,len(words)):
        if words[i] in ('and','then','و','سپس') and i+1<len(words):
            end=i
            break
    phrase=' '.join(words[:end])
    def span(m):
        a=len(phrase[:m.start()].split())
        return (m[0],a,a+len(m[0].split()))
    other=OTHER_PRODUCT.search(phrase)
    if other:
        return 'third_party_product',span(other)
    # A distinct third-party tool must not lend its predicate to this app.
    if role:
        left=role[2][1] if role[2] else lo
        if any(w in ('while','whereas','but','اما','ولی','بلکه') for w in words[min(lo,left):max(hi,left)]):
            return 'different_predicate',None
        professional=PROFESSIONAL.search(phrase)
        if professional and not PROFESSIONAL.search(normalize(role[0])):
            hit=span(professional)
            if hit[1]<hi or {'by','توسط'} & set(words[hi:hit[1]]):
                return 'different_operator',hit
        if role[1]=='personal':
            for i,w in enumerate(words[:hi]):
                if w in PARTIES-{'کاربر'}:
                    return 'unproven_personal_operator',(w,i,i+1)
    return None,None


def proposition(words,v,o):
    """Evaluate availability only where the advertised operation is asserted."""
    lo,hi=min(v[1],o[1]),max(v[2],o[2])
    lateral={'but','although','whereas','while','though','اما','ولی','بلکه'}
    # Independent coordinated predicates after the object, including
    # excluded side effects, need not negate the completed operation.
    end=len(words)
    for i in range(hi,len(words)):
        if words[i] in lateral or words[i] in ('and','without') and i+1<len(words):
            end=i
            break
    phrase=' '.join(words[:end])
    if FUTURE.search(phrase) or PLANNED.search(phrase):
        return 'future_or_planned'
    if UNAVAILABLE.search(phrase):
        return 'not_available'
    if TEACHING.search(phrase) and not any(w in words for w in ('تمرین','practice','exercises','feedback')):
        return 'instructional_context'
    if v[2]<=o[1] and ({'while','but','though','اما','ولی'} & set(words[v[2]:o[1]])):
        return 'different_predicate'
    if NEGATED.search(phrase) or 'نه' in words or 'neither' in words:
        return 'denial'
    if any(w in NEGATION or w.startswith('نمی') for w in tokens(phrase)):
        return 'denial'
    return None

def _assertions(record,jobs,roles,scope):
    text=record.get('description') or record.get('text') or ''
    for clause in CLAUSE.finditer(text):
        spans=list(TOKEN.finditer(text,*clause.span()))
        if not spans:continue
        words=tuple(normalize(m[0]) for m in spans)
        normalized=' '.join(words)
        # Don't infer a capability from the absence of a network dependency.
        checked=tokens(normalized)
        denied=any(w in NEGATION or w.startswith('نمی') for w in checked)
        instruction=bool(HOSTILE.search(normalized) or re.search(r'\b(?:tags|برچسب(?:ها)?)\s*[:：]',clause[0],re.I))
        info=_one(words,NON_OPERATIONAL)
        if info and info[0] in ('آموزش','آموزشی','course') and any('language_vocabulary' in obj for _,_,obj in jobs) and _one(words,('تمرین','تمرینی','repeat','feedback','exercises','practice')):
            info=None
        def span(hit):
            if not hit:return None
            _,i,j=hit
            return [spans[i].start(),spans[j-1].end()]
        actors=[]
        for term,kinds in roles:
            for kind in sorted(kinds or {term}):
                hit=_one(words,(*AUDIENCES.get(kind,()),term))
                if hit:actors.append((term,kind,hit))
        candidates=[];object_hit=None
        for term,actions,objects in jobs:
            # Any literal operation still needs two disjoint constituents.
            literal=_one(words,(term,))
            if literal and literal[2]-literal[1]>=2 and (not objects or not actions):
                _,i,j=literal
                candidates.append((term,'literal',('operator',i,i+1),('target',i+1,j)))
            for obj in sorted(objects):
                targets=list(_hits(words,OBJECTS[obj]))
                if not targets:continue
                object_hit=object_hit or targets[0]
                for act in sorted(actions):
                    # Verbal-noun homonyms cannot stand for actions on their own.
                    for v in _hits(words,ACTIONS[act]):
                        av,i,j=v
                        if av in ('sales','فروش','budget','calendar','recording') and av in OBJECTS[obj]:continue
                        if av=='ثبت' and words[j:j+1]==('نام',):continue
                        o=next((o for o in targets if words[i:j]!=words[o[1]:o[2]] and (o[2]<=i or j<=o[1]) and max(o[1]-j,i-o[2])<=10),None)
                        if not o:continue
                        if av=='وارد' and not _one(words,('کن','کنید','کردن','می کند','می کنید')):continue
                        if av=='mark' and obj=='medication' and not _one(words,('taken','used')):continue
                        candidates.append((term,act+'+'+obj,v,o));break
        if not candidates and not (denied or info or actors or object_hit or instruction):continue
        term,relation,v,o=candidates[0] if candidates else (None,None,None,object_hit)
        personal=any('personal' in ids for _,ids in roles)
        money=any({'personal_money_flow','payment_event'} & ids for _,_,ids in jobs)
        conflict=personal and money and _one(words,PERSONAL_CONFLICT+('wallpaper app','background images','تصویر زمینه','والپیپر'))
        role=next((a for a in actors if a[2][0] not in ('خانه','مغازه','فروشگاه','daily','روزانه','روزمره')),None)
        role=role or (actors[0] if actors else None)
        mode='explicit'
        # Preserve a mentioned recipient for the audit. An implicit
        # workflow cannot overwrite an explicit conflicting attachment.
        if not role and candidates:
            patterns={}
            if scope.get('kind')=='game' and relation.endswith('+word_puzzle'):
                patterns['player']=('play','solve','guess','پیدا کن','حدس بزن','بساز','بچین','امتیاز','مرحله','score','level')
            if relation.endswith('+appointment') and _one(words,('client','service','مشتری','کارکنان')):
                patterns['salon']=('walk ins','double booking','service durations','ساعت های خالی')
            if relation.endswith(('+sales','+inventory')) and _one(words,('sales','stock','فروش','انبار')):
                patterns['merchant']=('counter','invoice','فاکتور','نسیه','قفسه')
            if personal and money and _one(words,('دخل و خرج','دخل وخرج')):
                patterns['personal']=('روی گوشی','گوشی شما','your phone','مالی شما','خودتون','خودتان')
            for name,values in patterns.items():
                hit=_one(words,values)
                actor=next((k for k,ids in roles if name in ids),None)
                if actor and hit:role=(actor,name,hit);mode='implied_workflow';break
        actor_context=None
        # A possessive in an adjacent semicolon clause can qualify ownership
        # of a personal ledger. Never join across sentences, records or actors.
        if (not role and candidates and personal and money and not denied
            and relation.endswith('+personal_money_flow') and text[clause.end():clause.end()+1] in ('؛',';')):
            following=CLAUSE.match(text,clause.end()+1)
            if following:
                mt=list(TOKEN.finditer(text,*following.span()))
                context=tuple(normalize(m[0]) for m in mt)
                possessive=_one(context,('your finances','your spending','your financial data','مالی شما','مخارج شما','هزینه های شما','حساب شما'))
                if possessive and not (set(context)&NEGATION or _one(context,PERSONAL_CONFLICT+NON_OPERATIONAL)):
                    actor_context=[mt[possessive[1]].start(),mt[possessive[2]-1].end()]
                    role=(next(k for k,ids in roles if 'personal' in ids),'personal',None)
                    mode='adjacent_possessive'
        consumer=bool(CONSUMER.search(normalized)) and any(kinds & {'clinic','merchant','teacher','salon','librarian','dispatcher'} for _,kinds in roles)
        # A noun list or an external instruction is a lead, never authority.
        listing=bool(re.search(r'[,،:]\s*[^,،:]+[,،:]',clause[0]) and not _one(words,('and','can','and then','و','کن','می','هر','را','by','with','for')))
        if listing:
            # A series of imperatives has several operative verbs, unlike a tag dump.
            commands=sum(bool(_one(tuple(normalize(part).split()[:1]),ACTIONS['record']+ACTIONS['manage']+ACTIONS['schedule'])) for part in re.split('[,،]',clause[0]))
            if commands>=2 and role and mode=='implied_workflow':listing=False
        operator_problem,other_actor=actor_conflict(words,v,o,role) if v and o else (None,None)
        context=proposition(words,v,o) if v and o else None
        attachment=operator_relation(words,v,o,role,mode)
        # A vocative followed by an imperative, a coordinated verb sharing
        # its subject or an impersonal self-service tool. Do not infer
        # delegated access, permissions or commercial actors from this rule.
        if v and o and role and role[2] and not (denied or info or conflict or instruction or operator_problem or context):
            a,b=role[2][1:];verb=v[1]
            if attachment=='beneficiary_or_object' and a<=2 and b==verb and words[0]=='for' and ',' in text[spans[b-1].end():spans[b].start()] and not re.search(r'\b(by|only|must|may|admin|manager|staff)\b',normalized):
                attachment=None
            if attachment=='actor_unproven' and (words[b:verb]==('teams',) or
                  (verb>b and words[verb-1]=='and' and words[b] in ('download','install','open') and
                   not set(words[b:verb]) & {'by','for','only','they','can','may','must','administrator','operator','staff'})):
                attachment=None
            # Nominal self-service or collective workflow. Restrict the
            # relation to the same proposition, independent of domain.
            if (attachment in ('actor_unproven','beneficiary_or_object') and role[1] in ('personal','household','family')
                  and not re.search(r'(^| )(توسط|فقط|حسابدار|کارمند|مدیر|بانک|شرکت|اپراتور|کارشناس|مسئول|برای دیگران|دیگران|مشتری|مشتریان|کودکان|کارفرما|والدین|مجاز|فروشگاه|سازمان|پشتیبان)( |$)',normalized)
                  and ((b<=min(verb,o[1]) and (words[b:min(verb,o[1])] in (('برای',),(),('و',)) or (words[b:b+1]==('برای',) and len(words[b:min(verb,o[1])])==2 and words[b+1] in ACTIONS['record'])) and
                        (any(w in words[:b] for w in ('ابزار','برنامه','اپ','اپلیکیشن','حسابداری','سامانه')) or
                         ('مشترک' in words and 'خصوصی' in words)))
                       or (a==o[2] and words[0] in ('سامانه','ابزار','برنامه','اپ') and 'برای' in words[b:b+2] and
                           words[b+1:b+2] and words[b+1] in AUDIENCES[role[1]]) or (a in (o[2],o[2]+1) and verb==0 and 'مشترک' in words and 'خصوصی' in words and words[b:b+1]==('و',)))):
                attachment=None
                mode='personal_workflow'
        # Keep explicit denials negative, while a beneficiary is never
        # credited with someone else's action.
        context=operator_problem or (context if context=='denial' else attachment or context)
        tense='future' if PLANNED.search(normalized) or FUTURE.search(normalized) else (
            'current' if v and o and not context else 'unresolved')
        if v and o:
            denied=context=='denial'
        reason=context or ('source_instruction' if instruction else 'information_only' if info else
                'role_conflict' if consumer or conflict else 'denial' if denied and (o or v or actors) else
                'keyword_list' if listing and candidates else None)
        polarity=('negative' if reason in ('denial','not_available','read_only_access') else 'unknown' if reason
                  else 'positive' if candidates and role else 'unknown')
        yield dict(clause=list(clause.span()),predicate=span(v),target=span(o),
                   actor=(actor_context or span(role[2])) if role and polarity=='positive' else None,
                   audience_mention=span(role[2]) if role else None,role_mode=mode if role else None,
                   role_context=actor_context,job=term,audience=role[0] if role else None,relation=relation,
                   polarity=polarity,reason=reason,availability=tense,other_actor=span(other_actor),
                   beneficiary=span(role[2]) if attachment=='beneficiary_or_object' else None,
                   operator=(actor_context or span(role[2])) if role and polarity=='positive' else None)

def evidence_matches(jobs,audiences,useful,scope):
    """Never join predicates, objects and roles across fragments or sources."""
    targets=[]
    for j in jobs:
        aa=concept_ids(j,ACTIONS);oo=concept_ids(j,OBJECTS)
        if 'payment_event' in oo:oo={'payment_event'}
        if 'medication' in oo and 'record' in aa:aa.add('take')
        if 'sales' in oo and 'record' in aa:aa.discard('sell')
        if 'personal_money_flow' in oo and aa & {'record','manage'}:aa.update(('record','manage'))
        targets.append((j,aa,oo))
    roles=[(k,concept_ids(k,AUDIENCES)) for k in audiences]
    result=dict(jobs=[],audiences=[],traces=[],conflict=False,together=False)
    supported=0
    for rec,_ in useful:
        digest=fingerprint(rec)
        text=rec.get('description') or rec.get('text') or ''
        witnesses=[];positive=False
        for a in _assertions(rec,targets,roles,scope):
            if a['reason']:result['conflict']=True
            elif a['polarity']=='positive':
                positive=True
                result['jobs'].append(a['job']);result['audiences'].append(a['audience'])
            witnesses.append(a)
        if not witnesses:
            witnesses.append(dict(clause=[0,len(text)],predicate=None,target=None,actor=None,
                role_mode=None,job=None,audience=None,relation=None,polarity='unknown',reason='no_operation_or_role'))
        supported+=int(positive)
        body_sha=fingerprint(text)
        for w in witnesses:
            lo,hi=w['clause']
            result['traces'].append(dict(profile_sha256=digest,profile_evidence_id=rec.get('evidence_id') or 'profile:'+digest[:24],
                content_sha256=body_sha,rule_version=VERSION,fragment=text[lo:hi],spans=[w]))
    result['jobs']=list(dict.fromkeys(result['jobs']))
    result['audiences']=list(dict.fromkeys(result['audiences']))
    if 0<supported<len(useful):result.update(mixed_profile_support=True,conflict=True)
    result['together']=bool(supported and not result['conflict'])
    return result

def operation_proof(text, scope, *, job=None, fragment=None):
    """Derive job-specific witnesses from the complete retained observation.

    A submitted substring is not a new assertion. It must contain the whole
    supporting clause including the audience and every scoped qualification.
    """
    terms=scope.get('audience_terms') or [scope.get('audience')]
    if isinstance(terms,str):terms=[terms]
    terms=[x for x in terms if isinstance(x,str) and x.strip()]
    jobs=[job] if job else scope.get('jobs',[])
    if isinstance(jobs,str):jobs=[jobs]
    result=evidence_matches(jobs,terms,[({'text':text},None)],scope)
    if not result['together']:
        return [],next((s['reason'] for t in result['traces'] for s in t['spans']
                         if s['reason'] in ROLE_RISKS),'unproven_current_operation')
    proof=[]
    for trace in result['traces']:
        for span in trace['spans']:
            if span['polarity']!='positive' or not (span.get('operator') or span.get('role_context')):
                continue
            start,end=span['clause']
            if fragment is not None:
                at=text.find(fragment)
                # A qualifying possessive in a neighbouring clause is part
                # of the proof too. A cropped imperative cannot inherit it.
                context=span.get('role_context')
                if context and not (at<=context[0] and context[1]<=at+len(fragment)):
                    continue
                if (not fragment.strip() or at<0 or text.find(fragment,at+1)>=0 or
                        text[start:end].strip() not in fragment or
                        at>start+len(text[start:end])-len(text[start:end].lstrip()) or
                        at+len(fragment)<start+len(text[start:end].rstrip())):
                    continue
            proof.append(span)
    return proof,None if proof else 'missing_complete_operator_assertion'


def publisher_witness(receipt,binding,row,job,fragment=None):
    """Shared topic, cell and canonical gate. The caller validates the receipt."""
    if binding['purpose'] not in ('listing_description','capability'):
        return False
    if binding['purpose']=='listing_description' and normalize(job['job']) not in {
            normalize(x) for x in binding.get('supported_jobs',())}:
        return False
    if binding['purpose']=='capability' and (binding['target_job_id']!=job['id']
            or binding['target_job_sha256']!=fingerprint(job)):
        return False
    proof,_=operation_proof(row['text'],receipt['approved_plan']['frontier_scope'],
                            job=job['job'],fragment=fragment)
    return bool(proof)
