"""Lossless decision index and bounded presentation of a completed study.

Measures are calculated before excerpts. No install or rating weighting of demand.
"""
from collections import Counter, defaultdict
import re
from .execution import require
from .models import fingerprint

RELEVANT={'direct','substitute'}


def spread(ids,texts):
    counts=Counter(texts[k]['package'] for k in ids)
    outside=len(ids)-max(counts.values(),default=0)
    return dict(n=len(ids),packages=len(counts),outside=outside,
                by_store=dict(Counter(texts[k]['listing_id'].split(':')[0] for k in ids)),
                largest=max(counts.values(),default=0))


def synthesis(pages,texts,comparison,items):
    """Count a review at most once per topic. Retain every polarity and context."""
    targets={k for k,t in texts.items() if t['cohort']=='target'}
    asks={k for k in targets if texts[k]['requests']}
    signals=defaultdict(lambda:defaultdict(set))
    for k,t in texts.items():
        for z in t['signals']:
            signals[z[1:]][z[0]].add(k)
    topics=[]
    for topic,polarities in signals.items():
        all_ids=set.union(*polarities.values())
        ids=targets & all_ids
        split={z:sorted(group & targets) for z,group in polarities.items()}
        topics.append(dict(topic=topic,signals=split,ids=sorted(ids),**spread(ids,texts),
                           context=dict(Counter(texts[k]['cohort'] for k in all_ids))))
    topics.sort(key=lambda t:(-t['packages'],-t['outside'],-t['n'],t['topic']))
    pool={p['package'] for p in pages.values() if p['application'] in RELEVANT}
    features=defaultdict(lambda:defaultdict(set))
    for c in comparison['cells']:
        row=pages[c['listing_id']]
        if row['application'] in RELEVANT:
            features[c['axis']][row['package']].add(c['status'])
    matrix=[]
    for axis,rows in features.items():
        require(set(rows)==pool,'unaccounted competitive product')
        status=Counter()
        for flags in rows.values():
            if 'conflict' in flags or {'publisher_claim','publisher_denial'}<=flags:key='conflict'
            elif 'publisher_claim' in flags:key='claim'
            elif 'publisher_denial' in flags:key='denied'
            elif flags=={'unknown'}:key='unknown'
            else:key='pending'
            status[key]+=1
        matrix.append(dict(axis=axis,total=len(rows),counts=dict(status)))
    matrix.sort(key=lambda x:(-x['counts'].get('claim',0),x['axis']))
    linked={k for d in items for k in d['support']+d['counter']}
    return dict(target=spread(targets,texts),requests=sorted(asks),unmapped=sorted(asks-linked),
        topics=topics,features=matrix,competition=len(pool),
        decisions={d['id']:{v:spread(d[v],texts) for v in ('support','counter')} for d in items})


def examples(rows,pages,signals,limit):
    """Greedy coverage of unseen roles, stores and evidenced functions."""
    seen=set()
    used=set()
    cells=defaultdict(set)
    for c in signals:
        if c['status']=='publisher_claim':
            cells[c['listing_id']].add(c['axis'])
    candidates={k for k,p in pages.items() if p['application'] in RELEVANT}
    while candidates and len(used)<limit:
        def score(k):
            p=pages[k]
            return (p['application'] not in seen,p['store'] not in seen,
                    len(cells[k]-seen),len({x for x in p['review_ids'] if rows[x]['cohort']=='target'}),
                    len(cells[k]),k)
        k=max(candidates,key=score)
        p=pages[k]
        seen.update((p['application'],p['store']))
        seen.update(cells[k])
        used.add(p['package'])
        yield k,sorted(cells[k])
        candidates={lid for lid in candidates if pages[lid]['package'] not in used}


def select_quotes(d,texts,raw,used):
    """One support and one challenge or independent corroboration, never top-N."""
    chosen=[]
    preference=d.get('illustrate',{})
    require(isinstance(preference,dict) and set(preference)<={'support','counter'},'invalid illustration')
    for lane in preference:
        require(preference[lane] in d[lane],'illustration outside decision evidence')
    for lane in ('support','counter' if d['counter'] else 'support'):
        candidates=set(d[lane])-set(chosen)
        if not candidates:continue
        def weight(k):
            t=texts[k]
            return (k==preference.get(lane),t['cohort']=='target',
                    all(t['package']!=texts[c]['package'] for c in chosen),k not in used,
                    any(s[0] in '-!' for s in t['signals']),min(110,len(raw[k]['text'])),k)
        winner=max(candidates,key=weight)
        if chosen and lane=='support' and texts[winner]['package']==texts[chosen[0]]['package']:continue
        used.add(winner)
        chosen.append(winner)
        yield lane,winner


def quotation(text,span,limit=174):
    """Quote contiguous words, never synthesize a quote or leak contact details."""
    if re.search(r'(?:[\d][\s.\-]*){9,}|@|https?://|www\.',text,re.I):
        return None
    if len(text)<=limit:return text
    if span and span['quote'] in text and len(span['quote'])<=limit:
        return '…'+span['quote']+'…'
    # Avoid silently chopping off a negation at a character boundary.
    return None


def audit(index,pages,texts,rows):
    require(set(index['evidence'])==set(texts) and set(index['products'])==set(pages),
            'index lost evidence')
    require(all(index['evidence'][k]['text_sha256']==fingerprint(rows[k]['text']) for k in texts),
            'index text drift')
    require(all(set(d['support']+d['counter'])<=set(texts) for d in index['decisions']),
            'orphaned decision')
    require(all(not e['anchor'] or e['anchor'] in index['pages'] for e in index['evidence'].values()),
            'dangling excerpt')
    return dict(pages=index['page_count'],reviews=len(texts),profiles=len(pages),
                displayed=sum(bool(t['anchor']) for t in index['evidence'].values()),
                long_edition=index['page_count']>30, human_signoff=None)

