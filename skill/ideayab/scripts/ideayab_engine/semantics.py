"""Conservative text cues. Only evidence can supply text. No automated truth or prevalence."""
from collections import Counter
import re
from .competitors import normalize

# Longest negated constructions are removed before shorter lexical cues.
RELIEF=(r'\b(?:never|rarely|no longer|does not|doesn t|no) (?:failures?|errors?|problems?|fails?|crashes?|miss(?:es)?|lose[sd]?|freeze[sd]?|stop[sp]?)\b',
        r'(?:بدون مشکل|بدون خطا|قطع نشده|خراب نمی شود|از دست نمی دهم|دیگر خراب نمی شود|دیگه قطع نمی شه)')
PAIN=(r'\b(?:cannot|can t|could not|does not|did not|didn t|doesn t|won t|unable to|never|no longer) (?:works?|saves?|work|open|ring|save|start|load|sync|export|send|scan)\b',
      r'\b(?:fails?|failed|failure|missing|missed|broken|lost|loses|crash(?:ed|es)?|freezes?|discards?|unreliable|slow|error|unusable)\b',
      r'(?:کار نمی کنه|بالا نمیاد|کار نمی کرد|پخش نشد|کار نمی کند|کار نکرد|باز نمی شود|از دست داد|اجرا نشد|خراب|پاک شد|گیر کرد|قطع شد|خطا|مشکل|کند است)')
POSITIVE=(r'\b(?:works?|working|accurate|reliable|reliably|helpful|easy|excellent|quick|fast|perfectly|smooth|love|successfully)\b',
          r'(?:عالی|دقیق است|کار می کند|راضی هستم|مفید|سریع|درست اجرا)')
REQUEST=(r'\b(?:please add|would like|wish|could you|we need|should support|feature request)\b',
         r'(?:کاش|لطفا اضافه|امکانش هست|اضافه کنید|نیاز داریم)')

def cues(text):
    phrase=normalize(text)
    signs=set()
    for label,rules in (('strength',RELIEF),('pain',PAIN),('strength',POSITIVE),('feature_request',REQUEST)):
        for pattern in rules:
            phrase,n=re.subn(pattern,' ',phrase)
            if n: signs.add(label)
    return next(iter(signs)) if len(signs)==1 else ('mixed' if signs else 'unknown')

def assess(row,topic,role):
    direction=cues(row['text']) if row['kind']=='review' else 'publisher_only'
    expected=topic['type']
    if role=='counter':
        expected={'pain':'strength','strength':'pain'}.get(expected)
    outcome='unresolved'
    if expected in ('pain','strength','feature_request') and direction in ('strength','pain','feature_request'):
        outcome='consistent_cue' if expected==direction else 'direction_conflict'
    rating=row.get('stars')
    return dict(text_direction=direction,role_check=outcome,
                star_text_tension=bool(rating and ((rating>=4 and direction=='pain') or (rating<=2 and direction=='strength'))))

def overview(receipt,rows):
    qa=receipt['coverage']['raw_and_retained']['review_quality']
    reviews=[r for r in rows if r['kind']=='review']
    by_star={}
    for star in ('1','2','3','4','5','unknown'):
        sample=[r for r in reviews if str(r.get('stars') or 'unknown')==star]
        by_star[star]=dict(count=len(sample),text_cues=dict(Counter(cues(r['text']) for r in sample)),
                           evidence_ids=[r['evidence_id'] for r in sample])
    return dict(stars=by_star,selected=len(reviews),raw=qa['raw_count'],identity_conflicts=qa['identity_conflicts'],
                rating_conflicts=sum(bool(g.get('rating_conflict')) for g in qa['text_groups']),
                independent_users=None,population_prevalence=None,semantic_verified=False)

