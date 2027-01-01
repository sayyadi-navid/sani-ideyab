"""Corroborate punctuation, never append text taken from a response.

An ellipsis is ambiguous even on an unclipped paragraph. The installed reader
may attest only exact, unique text + star matches from this click's typed list
and a twice-observed, unabridged DOM. No author, session or response is copied.
"""
from collections import Counter
import re
from .execution import require
from .models import fingerprint as fp
from .public_page import clean, PROMOTION

DOTS = re.compile(r'(?:…|\.{3,})$')


def matches(raw, count):
    from .review_candidates import _public_reply
    from .review_shape import _unique
    import json
    if not raw or not 1 <= count <= 100:
        return set()
    try:
        body = json.loads(raw.decode('utf8'), object_pairs_hook=_unique)
        rows = _public_reply(body, count) if type(body) is dict else None
    except (ValueError, RecursionError, TypeError):
        return set()
    pairs = Counter()
    for r in rows or []:
        text, stars = r.get('comment'), r.get('rate')
        if type(text) is str and type(stars) is int and 1 <= stars <= 5:
            text = clean(text)
            if (0 < len(text) <= 4000 and text.rstrip('… .') and DOTS.search(text)
                    and not PROMOTION.search(text) and not re.search(r'\S+@\S+|\d{9,}',text)):
                pairs[fp([text,stars])] += 1
    return {p for p,n in pairs.items() if n==1}


def signature(rows, indices, permit, previous):
    return fp(['visible-verbatim/1',permit,previous,[[i,rows[i]] for i in indices]])


def attest(window, task, grant, rows, controls, old_rows):
    from .review_envelope import CURRENT
    known = getattr(window,'punctuation',None)
    if not (known and window.public_ui==CURRENT and window.render['delivered']
            and window.list_read['accepted'] and not window.block and not window.error
            and task.get('page_action')=='more' and task['provider']=='bazaar'):
        return
    # Every new row must have a unique visible counterpart. Never certify
    # clipped layout, an unexpanded button or an earlier item with identical prose.
    used={c[3] for c in controls if c[3] is not None}
    pairs=[fp([clean(row[0]),row[1]]) for row in rows]
    counts=Counter(pairs)
    prior=task['offset']
    indices=[i for i,key in enumerate(pairs) if key in known and counts[key]==1
             and not rows[i][-1] and i not in used and i>=prior]
    if not indices or rows[:prior]!=old_rows or len(rows)-prior!=window.render['collection_items']:
        return
    packet={'indices':indices,'binding':signature(rows,indices,grant['permit_sha256'],task['prior_sha256'])}
    window.render['verbatim']=packet


def validate_packet(m):
    p=m.get('verbatim')
    if 'verbatim' not in m:
        return True
    if type(p) is not dict or set(p)!={'indices','binding'}:
        return False
    a=p['indices']
    return (m.get('delivered') is True and m.get('payload')=='collection'
            and type(a) is list and type(m.get('collection_items')) is int
            and 0<len(a)<=min(100,m['collection_items'])
            and all(type(i) is int and 0<=i<20000 for i in a) and sorted(set(a))==a
            and type(p['binding']) is str and bool(re.fullmatch('[0-9a-f]{64}',p['binding'])))


def confirm(rec, prev, found):
    """Bind a proof to the committed permit and preserve it only on identical rows."""
    from .review_envelope import CURRENT
    frame=(rec.get('page_payload') or {}).get('frame')
    t=rec['task']
    if not frame or t['provider']!='bazaar' or t['page_action']=='open':
        return
    x=(rec.get('runtime') or {}).get('transport',{}).get('system_https',{})
    m=x.get('render') or {}
    rows=frame['items']
    old=(prev.get('page_payload') or {}).get('frame',{}).get('items',[])
    if x.get('public_ui')!=CURRENT:
        return
    fresh=set()
    if 'verbatim' in m:
        p=m['verbatim']
        require(validate_packet(m) and rec['status']=='ok' and t['page_action']=='more'
                and x.get('list_read',{}).get('accepted') is True
                and len(rows)==len(old)+m['collection_items'] and rows[:len(old)]==old
                and all(len(old)<=i<len(rows) for i in p['indices'])
                and p['binding']==signature(rows,p['indices'],rec['page_payload']['permit_sha256'],
                                            t['prior_sha256']), 'unbound punctuation witness')
        fresh=set(p['indices'])
    prior=(prev.get('public_window') or {}).get('reconciliation',{}).get('occurrences',[])
    for i,(_,obs) in enumerate(found):
        if not obs or obs.get('truncated') or not DOTS.search(clean(obs['text'])):
            continue
        if i in fresh or (i<len(old) and i<len(prior) and old[i]==rows[i]
                          and prior[i].get('verbatim') is True):
            obs['verified_punctuation']=True
