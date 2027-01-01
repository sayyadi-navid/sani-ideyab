"""Public, already received native PDP fields. No transport or implied authority.

Parse only the focal description and bounded, typed review containers. A card,
recommendation, hidden reply or a summary is never a review. JSON-LD is resolved
with the exact script and subject already admitted by listing_admission.
"""
from html.parser import HTMLParser
import re
from . import listing_admission as la
from .models import fingerprint

POLICY = 'native-pdp-text/1'
PURPOSE = 'public_review_text'
VOID = set('area base br col embed hr img input link meta param source track wbr'.split())
BREAK = set('br p h1 h2 h3 h4 li ul ol div'.split())
EXPAND={'نمایش بیشتر','ادامه نظر','متن کامل','بیشتر','Show more','Read more'}
NEXT={'همه نظرها','نظرهای بیشتر','نمایش نظرات بیشتر','نظرات بیشتر','همه نظرات','صفحه بعد','صفحه بعدی','Load more reviews','Next reviews'}
# Exact terminal copy seen on the disabled, review-level Bazaar button.
# A disabled loading button or missing button is never sufficient.
BAZAAR_FINISHED='همهٔ نظرها نمایش داده شد'


def terminal_control(store, controls):
    if store!='bazaar' or len(controls)!=1:return False
    c=controls[0]
    return (c.get('index') is None and c.get('button') is True and c.get('disabled') is True
            and not c.get('href') and c.get('label')==BAZAAR_FINISHED)


END={'پایان نظرات','پایان نظرها','همه نظرها نمایش داده شد','No more reviews','End of reviews'}
MONTHS = 'فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند'.split()
PROMOTION = re.compile(r'(?:^|\s)(?:تبلیغ(?:ات)?|رپورتاژ|کد\s*(?:معرف|دعوت)|لینک\s*دعوت|sponsored|advertisement|referral\s*code)\s*[:：]|(?:https?://|www\.|t\.me/|@\w{3,})', re.I)


def clean(s):
    return re.sub(r'\s+', ' ', s.translate(dict.fromkeys(map(ord, '\u200f\u200e\ufeff')))).strip()


def date_input(raw):
    value = clean(raw or '')
    m = re.fullmatch(r'(\d{1,2}) (\S+) (\d{4})', value)
    if m and m[2] in MONTHS:
        return f'{int(m[3]):04d}/{MONTHS.index(m[2])+1:02d}/{int(m[1]):02d}'
    return value or None


def module(attrs, name):
    return any(re.fullmatch(r'page-module__[\w-]+__'+name, c) for c in attrs.get('class','').split())


def locator_ok(store, pkg, value):
    target = la.locator(store, value, base=True)
    return target['valid_pdp_url'] and target['package'] == pkg


def conflict(a, store, pkg):
    if any(k in a for k in ('data-review-for','data-for-package','data-advertiser','data-promotion','data-product-id','data-app-id','data-subject','data-other-package')):
        return True
    if 'hidden' in a or a.get('aria-hidden') == 'true' or re.search(r'display\s*:\s*none', a.get('style','')):
        return True
    for key, v in a.items():
        k = key.removeprefix('data-').replace('-','').replace('_','').lower()
        if k in ('package','packagename','packageid','applicationid','appidentifier') and v != pkg:
            return True
        if k in ('store','provider','source') and v != store:
            return True
        if k in ('url','appurl','itemid','canonicalurl','targeturl','listingurl') and not locator_ok(store,pkg,v):
            return True
        if k in ('listing','listingid') and v != store+':'+pkg:
            return True
        if k in ('ad','sponsored','advertisement','reply','promoted','itemreviewed'):
            return True
    return bool(re.search(r'(?:^|[\s_-])(?:ad|promo|sponsored|reply|advertisement|recommendations?|related|sponsor)(?:$|[\s_-])',a.get('class',''),re.I))


class Sections(HTMLParser):
    """Bounded stack, no evaluation, no traversal into unrelated carousels."""
    def __init__(self, store, package, raw):
        super().__init__()
        self.store, self.pkg = store, package
        self.stack, self.reviews, self.descriptions = [], [], []
        self.mains = self.groups = self.headings = self.nodes = 0
        self.controls=[]
        self.totals=[]
        self.end=[]
        self.feed(raw)
        self.close()

    def handle_starttag(self, tag, pairs):
        self.nodes += 1
        if self.nodes > 100000 or len(self.stack) > 128:
            raise ValueError('structural_limit')
        parent = self.stack[-1] if self.stack else {}
        a = {k:v or '' for k,v in pairs}
        classes = a.get('class','').split()
        st, pkg = self.store, self.pkg
        bad = (parent.get('bad') or tag in ('aside','template','noscript','nav','footer','iframe')
               or len(a) != len(pairs) or conflict(a,st,pkg))
        if tag == 'main':
            self.mains += 1
        n = dict(parent, tag=tag, bad=bad, main=tag=='main' or parent.get('main'), slot=None)
        # A summary can contain the same words as a user review, a pager or
        # an end marker. Exclude its entire subtree from the evidence scope.
        if st=='myket' and 'review-summary-wrapper' in classes:
            n['inert']=True
            n.pop('capture',None)
        if tag in BREAK and parent.get('capture') is not None:
            parent['capture'].append('\n')
        if tag in VOID:
            return
        if parent.get('group') and not n.get('inert') and not bad and tag in ('button','a'):
            slot=parent.get('review')
            n['control']=dict(label=a.get('aria-label',''),href=a.get('href'),
                button=tag=='button',index=len(self.reviews)-1 if slot is not None else None,
                disabled='disabled' in a or a.get('aria-disabled')=='true' or a.get('aria-busy')=='true',text=[])
            n['busy_button']=a.get('aria-busy')=='true'
            n['control_root']=True
        else:
            n.pop('control_root',None)
        if tag in ('script','style','svg','button','summary','details'):
            n.pop('capture',None)
            n['inert'] = True
        if n['main'] and not n.get('inert'):
            if st == 'bazaar':
                if tag=='section' and module(a,'descriptionCard'):
                    n['descriptive'] = True
                desc = tag=='div' and a.get('id')=='app-description' and parent.get('descriptive')
                group = tag=='section' and a.get('id')=='reviews' and a.get('aria-labelledby')=='app-reviews-heading'
                series = tag=='div' and module(a,'reviewList') and a.get('aria-busy','false')=='false'
                article = tag=='article' and module(a,'review')
                meta = tag=='div' and module(a,'reviewMetadata')
            else:
                desc = tag=='div' and 'description-wrapper' in classes
                group = tag=='div' and 'user-review-wrapper' in classes
                series = tag=='div' and 'comment-wrapper' in classes
                article = tag=='div' and 'comment-box' in classes
                meta = tag=='div' and 'avatar-wrapper' in classes
            if desc and not bad:
                n['description'] = n['capture'] = []
                n['slot'] = 'description'
            if parent.get('description') is not None and st=='myket':
                if 'whats-new' in classes or 'faq-question' in classes or (parent.get('slot')=='description' and tag=='strong' and 'font-size' in a.get('style','')):
                    parent['description'].append('\0')
                if tag=='h1':
                    n.pop('capture',None)
            if group:
                self.groups += 1
                n['group'] = True
            if n.get('group') and not bad and 'review' not in n:
                if 'rating-title' in classes and st=='myket':
                    n['rating_title']=True
                if tag=='span' and parent.get('rating_title') and not classes:
                    n['capture']=[]
                    n['slot']='count'
                if tag in ('p','span','div') and a.get('role')=='status':
                    n['capture']=[]
                    n['slot']='end'
            if n.get('group') and a.get('id')=='app-reviews-heading' and not bad:
                self.headings += 1
            if series and n.get('group'):
                n['slot'] = 'series'
            if article and parent.get('slot')=='series':
                if len(self.reviews)>=20000:
                    raise ValueError('review_block_limit')
                n['slot'] = 'article'
                n['review'] = dict(body=[],date=[],ratings=[],invalid=bool(bad),closed=False,
                                   source_id=a.get('data-review-id'), version=a.get('data-app-version'),
                                   author_path=None)
                self.reviews.append(n['review'])
            r = n.get('review')
            if r is not None:
                if tag=='p' and parent.get('slot')=='article':
                    n['capture'] = []
                    r['body'].append(n['capture'])
                    if {'excerpt','truncated','preview','short-text'}.intersection(classes) or a.get('data-truncated')=='true':
                        r['truncated']=True
                    if bad: r['invalid']=True
                elif meta and parent.get('slot')=='article':
                    n['slot']='metadata'
                    n['meta']=True
                elif tag=='header' and parent.get('slot')=='article' and module(a,'reviewAuthor'):
                    r['author_path']='header.reviewAuthor'
                elif n.get('meta') and not bad:
                    if 'rhyme-star-rating' in classes:
                        m=re.search(r'(?:^|\s)([1-5۱-۵])\s+(?:of|از)\s+[5۵](?:\s+ستاره)?\s*$',a.get('aria-label',''))
                        if m:r['ratings'].append(int(m[1]))
                    elif 'rating-stars' in classes:
                        n['slot']='stars'
                        n['capture']=[]
                    elif tag=='span' and (('date' in classes and st=='myket') or (parent.get('slot')=='metadata' and st=='bazaar')):
                        n['capture']=[]
                        r['date'].append(n['capture'])
                if tag in ('script','style','iframe','aside') or conflict({k:v for k,v in a.items() if k.startswith('data-')},st,pkg):
                    r['invalid']=True
                if parent.get('capture') is not None and (bad or tag not in ('span','b','strong','i','em','u','small')):
                    r['invalid']=True
        self.stack.append(n)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i]['tag']!=tag: continue
            n=self.stack[i]
            del self.stack[i:]
            slot=n['slot']
            if n.get('control_root'):
                c=n['control']
                text=clean(''.join(c.pop('text')))
                label=clean(c['label']) or text
                if label==BAZAAR_FINISHED and (text!=label or n.get('busy_button')):
                    label=''
                if label and (not text or label==text):
                    c.update(label=label)
                    self.controls.append(c)
                    if c['index'] is not None and label in EXPAND:
                        self.reviews[c['index']]['truncated']=True
            if slot=='count':
                match=re.fullmatch(r'([\d٬,]+)\s*نظر(?:ات)?',clean(''.join(n['capture'])))
                if match and len(match[1])<17:
                    v=re.sub('[٬,]','',match[1])
                    if v.isdecimal():self.totals.append(int(v))
            if slot=='end':
                self.end.append(clean(''.join(n['capture'])))
            if slot=='description':
                self.descriptions.append(''.join(n['description']).split('\0')[0])
            elif slot=='article':
                n['review']['closed']=True
            elif slot=='stars':
                glyphs=''.join(n['capture'])
                if '★' in glyphs:n['review']['ratings'].append(glyphs.count('★'))
            if tag in BREAK and self.stack and 'capture' in self.stack[-1]:
                self.stack[-1]['capture'].append('\n')
            return

    def handle_data(self, data):
        if self.stack and self.stack[-1].get('control') and self.stack[-1]['tag'] not in ('style','script','svg','path'):
            self.stack[-1]['control']['text'].append(data)
        if self.stack and 'capture' in self.stack[-1] and not self.stack[-1].get('bad'):
            self.stack[-1]['capture'].append(data)

    def navigation(self):
        """Visible, enabled scoped controls only. Never generate API addresses."""
        if self.groups!=1 or self.mains!=1 or self.store=='bazaar' and self.headings!=1:
            return dict(state='section_missing',control=None,declared=None)
        n=self.totals[0] if self.totals and len(set(self.totals))==1 else None
        return navigation(self.store,self.controls,self.end,n)

    def description(self):
        if self.mains!=1 or len(self.descriptions)!=1:return None
        value='\n'.join(filter(None,(clean(x) for x in self.descriptions[0].splitlines())))
        if value.endswith(('…','...')) or not 20<=len(value)<=100000:return None
        return value

    def visible(self):
        if self.mains!=1 or self.groups!=1 or (self.store=='bazaar' and self.headings!=1):
            return
        for i,r in enumerate(self.reviews):
            path=('main/section#reviews/.reviewList/article.review' if self.store=='bazaar'
                  else 'main/.user-review-wrapper/.comment-wrapper/.comment-box')+f'[{i}]/p'
            if r['invalid'] or not r['closed'] or len(r['body'])!=1:
                yield path,None
                continue
            text=''.join(r['body'][0]).strip()
            date=''.join(r['date'][0]).strip() if len(r['date'])==1 else None
            stars=r['ratings'][0] if len(r['ratings'])==1 and r['ratings'][0] in range(1,6) else None
            yield path,dict(text=text,date=date,stars=stars,source_id=r['source_id'],truncated=r.get('truncated',False),
                            version=r['version'],author_path=r['author_path'])


def navigation(store,controls,signals,n):
    valid=[c for c in controls if c['label'] in (NEXT if c['index'] is None else EXPAND)]
    expand=[c for c in valid if c['index'] is not None]
    advance=[c for c in valid if c['index'] is None]
    choice=(expand or advance or [None])[0]
    if choice and (choice['disabled'] or choice.get('href') or not choice['button']
                   or sum(x['index']==choice['index'] for x in valid)!=1):
        return dict(state='disabled_or_unsupported_control',control=None,declared=n)
    if choice:
        return dict(state='expand' if expand else 'more',control=choice,declared=n)
    explicit=not controls and any(x in END for x in signals) or terminal_control(store,controls)
    return dict(state='explicit_end' if explicit else 'no_public_next_observed',control=None,declared=n)


def description(raw,store,pkg):
    try:
        return Sections(store,pkg,raw).description()
    except (ValueError, AssertionError, RecursionError):
        return None


def focal(record):
    from .pdp_validity import _Page as Document
    doc=Document()
    doc.feed(record['pdp_capture'])
    prov=record['pdp_validation']['provenance']
    for i,(attrs,script) in enumerate(doc.scripts):
        ptr=f'script[{i}]'
        if not prov['selected_path'].startswith(ptr+'$'):continue
        for item,path,parents in la.subjects(la.decode(script,ptr),ptr+'$'):
            if path==prov['selected_path'] and la.agreement(record['task']['provider'],record['task']['package'],
                    la.atoms(record['task']['provider'],item,path,parents))=='bound':
                return item,path
    raise ValueError('unbound_focal_review_source')


def json_review(x,store,pkg,app,path):
    # A nested subject must prove its own identity. An unqualified Review
    # inherits only its immediate, already resolved SoftwareApplication.
    if not isinstance(x,dict) or x.get('@type')!='Review':
        return None
    allowed={'@type','author','reviewRating','reviewBody','datePublished','itemReviewed','softwareVersion',
             'reviewId','identifier','name','inLanguage','dateModified','appVersion'}
    if set(x)-allowed:return None
    if 'reviewId' in x and 'identifier' in x and str(x['reviewId'])!=str(x['identifier']):return None
    if 'itemReviewed' in x:
        obj=x['itemReviewed']
        if isinstance(obj,str):
            if not locator_ok(store,pkg,obj):return None
        elif isinstance(obj,dict):
            if set(obj)-({'@type','name','softwareVersion'} | set(la.SLOTS)):return None
            if '@type' in obj and not la.type_names(obj,path)<=la.APP_TYPES:return None
            if 'name' in obj and obj['name']!=app.get('name'):return None
            if la.agreement(store,pkg,la.atoms(store,obj,path))!='bound':return None
        else:return None
    author=x.get('author') or {}
    if isinstance(author,str):author={'name':author}
    if not isinstance(author,dict) or author.get('@type','Person')!='Person':return None
    rating=x.get('reviewRating') or {}
    if not isinstance(rating,dict) or set(rating)-{'@type','ratingValue','bestRating','worstRating'}:return None
    star=rating.get('ratingValue')
    if str(rating.get('bestRating',5))!='5' or str(rating.get('worstRating',1))!='1':star=None
    source_id=x.get('reviewId',x.get('identifier'))
    if source_id is not None and type(source_id) not in (str,int):return None
    return dict(text=x.get('reviewBody'),stars=int(star) if str(star) in ('1','2','3','4','5') else None,
                date=x.get('datePublished'),version=x.get('softwareVersion',x.get('appVersion')),
                source_id=str(source_id) if source_id is not None else None,
                author_path=path+'.author.name' if author.get('name') else None)


def occurrences(record, dom):
    store,pkg=dom.store,dom.pkg
    visible=list(dom.visible())
    if store=='bazaar':
        yield from visible
        return
    app,path=focal(record)
    if 'review' not in app:
        yield from visible
        return
    items=app['review']
    if type(items) is dict:items=[items]
    if type(items) is not list or len(items)>20000:raise ValueError('unknown_review_container')
    by_text={}
    for ptr,obs in visible:
        if obs:by_text.setdefault(clean(obs['text']),[]).append((ptr,obs))
    for i,x in enumerate(items):
        ptr=path+f'.review[{i}]'
        try:
            obs=json_review(x,store,pkg,app,ptr)
        except (la.Unresolved,ValueError,TypeError):
            obs=None
        if obs and isinstance(obs['text'],str):
            match=by_text.get(clean(obs['text']),[])
            if len(match)==1:
                source,meta=match[0]
                if meta['stars'] and obs['stars'] and meta['stars']!=obs['stars']:
                    obs['stars']=None
                    obs['rating_conflict']=True
                elif not obs['stars']:obs['stars']=meta['stars']
                if not obs['date']:obs['date']=meta['date']
                obs['visible_path']=source
                obs['truncated']=bool(meta.get('truncated'))
        yield ptr+'.reviewBody',obs
    # Only admit extra visible rows when the existing JSON-LD list is an
    # exact prefix. A rejected nested subject must never re-enter via DOM.
    if len(visible)>len(items) and all(type(x) is dict and type(x.get('reviewBody')) is str
            and m and clean(x['reviewBody'])==clean(m['text']) for x,(_,m) in zip(items,visible)):
        yield from visible[len(items):]

