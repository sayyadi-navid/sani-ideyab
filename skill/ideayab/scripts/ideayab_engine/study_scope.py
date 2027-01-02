"""Describe the actual sampling frame before consent and after collection."""
from collections import Counter
from .execution import require
from .staged_budget import MAXIMUM

NAMES={'market':'پژوهش چندمسیرهٔ بازار','targeted':'بررسی فهرست مشخص',
       'diagnostic':'آزمون فنی','refresh':'به‌روزرسانی نمونهٔ پیشین','limited':'بررسی اکتشافی محدود'}


def describe(p, requested='auto'):
    b=p['budget']
    qs=[q for q in p['queries'] if q['stage']=='discovery']
    families=Counter(q['family'] for q in qs)
    n=len(qs)
    width={'bazaar':n,'myket':n*p['pages_per_query']}
    if p.get('public_technical_target') or requested=='diagnostic':
        kind='diagnostic'
    elif p.get('public_profile_targets'):
        kind='targeted'
    elif p.get('refresh'):
        kind='refresh'
    elif (p.get('native') and len(families)>=2 and n>=2 and b['stages']['discovery']>=2*n
          and b['stages']['profile']>=2 and min(b['per_provider'][s] for s in width)>n):
        kind='market'
    else:
        kind='limited'
    require(requested in ('auto',kind),
        'study scope mismatch: market requires multiple search families and discovery + profile capacity in both stores')
    return dict(kind=kind,queries=n,families=dict(families),search_windows=width,
                fixed_pages=len(p.get('public_profile_targets',[])),representative_sample=False,
                profile_capacity=b['stages']['profile'],related_capacity=b['stages']['exploration'])


def proposal(p):
    """Offer one pass per search window and room for independent products.
    This is a forecast only. A supplied budget always replaces the proposal.
    """
    n=sum(q['stage']=='discovery' for q in p['queries'])
    search=n*(1+p['pages_per_query'])
    per_store=max(2*n,p['coverage_floor']['direct_products']+p['coverage_floor']['review_products'])
    related=(per_store+4)//5
    profiles=2*(per_store+related)
    count=search+profiles
    require(count and count<=min(MAXIMUM['requests'],MAXIMUM['seconds']//10),
            'large plan: provide an explicit bounded budget or narrow the search')
    return dict(requests=count,seconds=count*10,wall_seconds=count*20,
                records=min(MAXIMUM['records'],max(40,p['records_per_product'])*profiles),
                stages=dict(discovery=search,profile=2*per_store,exploration=2*related),
                per_provider=dict(bazaar=n+profiles//2,myket=n*p['pages_per_query']+profiles//2))


def portfolio(entries, ready, weights):
    """Prefer new packages and under-represented query families in relevance bands.
    Keep all other store pages in the frontier. Rank is never a competitive role.
    """
    def families(row):
        return {x['family'] for x in row['observations'] if x.get('family') and not x.get('parent')}
    seen={x['package'] for x in entries if x.get('profile')}
    served=Counter((x['provider'],k) for x in entries if x.get('profile') for k in families(x))
    for row in ready:
        k=row['listing_id']
        old=weights[k]
        spread=min((served[row['provider'],f] for f in families(row)),default=len(entries))
        weights[k]=(int(row['package'] not in seen),int(old[0]>0),int(old[1]>0),
                    -(spread//3),*old)


def quarantined(plan):
    """Preserve old review-only exclusions for limited and legacy plans."""
    return (set(plan.get('delivery',{}).get('routes',{}).get('exclude',()))
            if plan.get('study_frame',{}).get('kind')=='market' else set())

