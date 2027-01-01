"""Derived, read-only research measures from admitted captures. No fetching."""
from collections import Counter, defaultdict
from html.parser import HTMLParser
import re

from .models import fingerprint
from .execution import require


class _Signals(HTMLParser):
    """Scan labelled regions of one validated PDP, never search the whole page for words."""
    def __init__(self,store):
        super().__init__()
        self.store=store
        self.stack=[]
        self.values=defaultdict(set)
        self.pictures=0

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        classes=set((attrs.get('class') or '').split())
        suffix={x.split('__')[-1] for x in classes}
        parent=self.stack[-1][1] if self.stack else set()
        scope=parent|classes|suffix|{tag}
        if tag in ('script','style','footer','template','noscript','nav','aside') or 'hidden' in attrs or attrs.get('aria-hidden')=='true':
            scope.add('_excluded')
        if tag=='img' and '_excluded' not in scope and 'main' in scope and (
                ('gallery' if self.store=='bazaar' else 'gallery-wrapper') in scope):
            self.pictures+=1
        if tag in ('img','br','input','source','hr','link','meta','area','col','embed','param','track','wbr','base'):
            return
        self.stack.append((tag,scope,attrs,[]))

    def handle_data(self,data):
        if self.stack and '_excluded' not in self.stack[-1][1]:
            self.stack[-1][3].append(data)

    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:break
        else:return
        _,scope,attrs,bits=self.stack[i]
        del self.stack[i:]
        if '_excluded' in scope:return
        value=' '.join(' '.join(bits).split())
        if self.stack and value and len(value)<=800:self.stack[-1][3].append(value)
        if 'main' not in scope or not value:return
        def add(k,v):
            if 0<len(v)<=155:self.values[k].add(v)
        if self.store=='bazaar':
            if tag=='a' and {'titleGroup','author'}<=scope and '/developer/' in (attrs.get('href') or ''):
                add('publisher',value)
            if {'titleGroup','tags'}<=scope and re.search(r'پرداخت درون[‌ ]برنامه[‌ ]ای',value):
                add('iap','پرداخت درون‌برنامه‌ای')
            if 'changelogCard' in scope:add('changes','بخش تغییرات')
            if tag=='dl' and 'stat' in scope and value.startswith('حجم '):
                add('size',value[4:].strip(' :'))
        elif self.store=='myket' and 'tbl-app-detail' in scope and tag in ('tr','li','div'):
            for label,key in [('حجم','size'),('سازنده','publisher'),('تعداد نظرات','display_count')]:
                if value.startswith(label+' ') or value.startswith(label+':'):
                    v=value[len(label):].strip(' :')
                    if not any(t in v for t in ('تعداد نظرات','حجم','سازنده','نسخه','به‌روزرسانی')):
                        add(key,v)

    def extract(self,raw):
        self.feed(raw)
        self.close()
        return dict({k:next(iter(vals)) for k,vals in self.values.items() if len(vals)==1},
                    ambiguous=sorted(k for k,v in self.values.items() if len(v)>1),
                    gallery_elements=self.pictures or None)


def derive(receipt,pages):
    sources={}
    queries=[]
    status=Counter(x['status'] for x in receipt['native_page_analysis']['worklist']['rows'])
    origins=defaultdict(set)
    for entry in receipt['registry']:
        for observation in entry.get('observations',()):
            origins[observation['task_id']].add(entry['listing_id'])
    seen=defaultdict(set)
    related=Counter()
    for r in receipt['receipts']:
        t=r['task']
        store=t['provider']
        if t['stage']=='discovery':
            ids=origins[t['id']]
            queries.append(dict(source=store,text=t['query'],page=t['page'],attempt=r['attempt_id'],
                    status=r['status'],returned=r.get('returned_cards'),new=r.get('new_listings'),
                    distinct=len(ids),overlap=len(ids&seen[store]),verified=len(ids&pages.keys()),
                    competitive=sum(pages[lid]['application'] in ('direct','substitute')
                                    for lid in ids&pages.keys())))
            seen[store].update(ids)
        if type(r.get('related_new_listings')) is int:related[store]+=r['related_new_listings']
        if t['stage'] not in ('profile','exploration') or 'pdp_capture' not in r:continue
        lid=t.get('listing_id')
        p=pages.get(lid)
        if not p or p.get('receipt_sha256')!=fingerprint(r):continue
        require(store==p['store'] and t['package']==p['package'] and
                (r.get('pdp_validation') or {}).get('usable'),'wrong page identity')
        raw=r['pdp_capture']
        if not isinstance(raw,str) or r.get('pdp_observed_url')!=p['url']:continue
        scan=_Signals(store)
        try:
            data=scan.extract(raw)
        except (ValueError,AssertionError,RecursionError):
            data=dict(unreadable=True)
        sources[lid]=dict(data,receipt=p['receipt_sha256'],capture=fingerprint(raw))
    return dict(searches=queries,statuses=dict(status),related=dict(related),observations=sources)
