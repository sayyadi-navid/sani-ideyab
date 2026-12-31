"""Comparable source-local display measures. No pooling across units or publishers."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from math import inf
import re
from .adaptive import require

UNITS={'bazaar':('install_label','install_display'),'myket':('download_label','download_display')}
BASKET={'direct','substitute'}

def interval(label):
    if not isinstance(label,str): return None
    s=label.strip().translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫','01234567890123456789.'))
    s=re.sub(r'(?<=\d)[,٬](?=\d{3}(?:\D|$))','',s)
    m=re.fullmatch(r'(?:(کمتر از|<|بیش از|>)\s*)?(\d+(?:\.\d+)?)\s*(هزار|میلیون|[kKmM])?\s*(\+)?',s)
    if not m or (m[1] and m[4]):return None
    x=Decimal(m[2])*(1000 if m[3] in ('هزار','k','K') else 1000000 if m[3] else 1)
    if x!=int(x):return None
    v=int(x)
    if m[1] in ('کمتر از','<'):return [0,v-1] if v else None
    if m[1] or m[4]:return [v+int(bool(m[1])),None]
    return [v,v]

def quantiles(intervals):
    def type7(a,k):
        i,r=divmod((len(a)-1)*k,4)
        if a[i]==inf or (r and a[i+1]==inf):return None
        if not r:return a[i]
        return (a[i]*(4-r)+a[i+1]*r)/4
    if not intervals:return [None]*5
    lo,hi=columns(intervals)
    return [[type7(lo,k),type7(hi,k)] for k in range(5)]

def columns(xs):
    return sorted(x[0] for x in xs),sorted(inf if x[1] is None else x[1] for x in xs)

def percentile(x,cols):
    if x is None:return [0,100]
    a,b=x[0],inf if x[1] is None else x[1]
    lower,upper=cols
    def pct(v,values,self_r):
        less=bisect_left(values,v)
        equal=bisect_right(values,v)-less
        return 100*(less+.5*equal-self_r+.5)/len(values)
    return [pct(a,upper,.5 if a==b else 0),pct(b,lower,.5 if a==b else 1)]

def band(a,b):
    return 'strong' if a>=75 else 'small' if b<=25 else 'medium' if a>25 and b<75 else 'indeterminate'

def timestamp(v):
    try:
        t=datetime.fromisoformat(v.replace('Z','+00:00'))
        return t if t.tzinfo else None
    except (AttributeError,TypeError,ValueError):return None

def change(now,previous):
    if not previous or any(now.get(k)!=previous.get(k) for k in ('store','listing_id','unit','package')):return None
    a,b=timestamp(previous.get('observed')),timestamp(now.get('observed'))
    x,y=previous.get('range'),now.get('range')
    if not a or not b or a>=b or not x or not y:return None
    if x[1] is not None and y[0]>x[1]:return 'display_increase'
    if y[1] is not None and x[0]>y[1]:return 'display_decrease'
    return 'unresolved'

def measure(pages,prior=None):
    measures={}
    groups=defaultdict(list)
    for lid,p in pages.items():
        src=p['store']
        field,unit=UNITS.get(src,(None,None))
        pr=p['profile']
        raw=pr.get(field)
        x=interval(raw)
        count=pr.get('rating_count')
        if type(count)!=int or count<0:count=None
        pub,obs=timestamp(pr.get('published_at')),timestamp(pr.get('observed_at'))
        age=(obs-pub).days if obs and pub and obs>=pub else None
        role=p['application']
        m=measures[lid]=dict(category=pr.get("category"),store=src,listing_id=lid,package=p['package'],unit=unit,label=raw,
            range=x,rating_count=count,role=role,observed=pr.get('observed_at'),published=pr.get('published_at'),
            age_days=age,new_listing=age<=90 if age is not None else None,ranks={},
            growth=None,strength='indeterminate',peer=None,weight_sensitive=None)
        m['growth']=change(m,(prior or {}).get(lid))
        for name in ['all',role]+(['competition'] if role in BASKET else []):
            groups[src,unit,name].append(m)
    stats=[]
    for (store,unit,group),ms in sorted(groups.items()):
        valid=[m for m in ms if m['range'] is not None]
        n=len(valid)
        xs=[m['range'] for m in valid]
        stats.append(dict(store=store,unit=unit,group=group,total=len(ms),n=n,missing=len(ms)-n,
            censored=sum(a!=b for a,b in xs),points=n-sum(a!=b for a,b in xs),
            ratings_known=sum(m['rating_count'] is not None for m in ms),
            five=quantiles(xs),method='type7_display_bounds'))
        low,high=columns(xs)
        for m in valid:
            a,b=m['range']
            i=bisect_left(high,a)+1
            j=bisect_right(low,inf if b is None else b)
            m['ranks'][group]=dict(first=i,last=j,n=n,quarter=[1+4*(v-1)//n for v in (i,j)])
        if group not in ('competition','adjacent'):continue
        categories=defaultdict(list)
        for m in ms:categories[m['category']].append(m)
        for category,ms in categories.items():
            # Missing peers can occupy any position. Missing focal reach abstains.
            rcols=columns([m['range'] or [0,None] for m in ms])
            ccols=columns([[m['rating_count']]*2 if m['rating_count'] is not None else [0,None] for m in ms])
            for m in ms:
                m.update(peer=group,peer_n=len(ms))
                if not category or len(ms)<8 or not m['range']:
                    m['reason']='insufficient_comparable_data'
                    continue
                r=percentile(m['range'],rcols)
                c=percentile([m['rating_count']]*2 if m['rating_count'] is not None else None,ccols)
                scores={}
                for w in (60,70,80):
                    bounds=[(w*i+(100-w)*j)/100 for i,j in zip(r,c)]
                    scores[str(w)]=dict(interval=[round(i,5) for i in bounds],band=band(*bounds))
                m.update(strength=scores['70']['band'],reach_percentile=r,volume_percentile=c,
                         sensitivity=scores,weight_sensitive=len({v['band'] for v in scores.values()})>1)
    return dict(statistics=stats,listings=measures,interpretation='display_only_no_market_inference')
