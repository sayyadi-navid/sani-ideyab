"""Typed, value-free explanations for a page's public review controls.

Diagnostics can describe a read but can never grant it. Unknown names, values,
credentials and network locations are deliberately absent from the trace.
"""
import json
import re


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("ambiguous")
    return dict(pairs)


# This vocabulary is only for reporting the shape of an anonymous public
# list call. It is never consulted by the request authorizer.
_LABELS = frozenset("""
    app apps application package pkg name id code slug index page offset number
    count rows skip take limit size start from to end first last more next
    review reviews comment comments list info data request meta metadata sort
    order by type kind category rating ratings star stars version platform os
    client web source locale lang language country region time date device
    config properties property params param options option cursor pagination
    filter filters query format payload content args context value status
    state direction mode per is has visible public current header body keys
    key store product bazaar webview inline initial loaded exclude excluded
    text include included search string max min result results selected
    display screen bucket referrer ref identifier response cache fields
    field description items item top total latest descending ascending
    continuation token access auth session user anonymous after before start
    end normal android unit offset batch with only no all full global detail
    details single flag client commentlist ordered target enabled default
    additional lastid info creation update show expand expanded asset
    """.split())


def _label(k):
    if not re.fullmatch('[a-zA-Z_]{1,42}', k):
        return '?'
    # Never echo arbitrary strings. Permit a short chain of known schema words.
    word=k.lower().replace('_','')
    if not word:
        return '?'
    ends={0}
    for _ in range(4):
        ends={i+j for i in ends for j in range(1,min(len(word)-i,16)+1)
              if word[i:i+j] in _LABELS}
        if len(word) in ends:
            return word
        if not ends:
            break
    return '?'


def describe(raw, package):
    """Bounded metadata only. No body, free text, arbitrary key or URL."""
    if not raw or len(raw)>4096:
        return ['size']
    try:
        obj=json.loads(raw.decode('utf8'), object_pairs_hook=_unique)
    except (ValueError,RecursionError):
        return ['ambiguous_or_invalid']
    budget=72

    def view(v,depth):
        nonlocal budget
        if depth>6 or budget<=0:
            return 'cut'
        budget-=1
        if type(v) is dict:
            return ['object',[[ _label(k),view(x,depth+1)] for k,x in list(v.items())[:20] if budget>0]]
        if type(v) is list:
            return ['array',[view(i,depth+1) for i in v[:8] if budget>0]]
        if v==package:
            return 'exact_product'
        if v is None:
            return 'null'
        if isinstance(v,bool):
            return 'boolean'
        if type(v) is int:
            return 'zero' if v==0 else 'page_integer' if 0<v<=100 else 'integer'
        if isinstance(v,str):
            if not v:
                return 'empty'
            if v in ('fa','fa-IR','fa-ir','web','recent','all','default','newest','popular','desc','asc'):
                return 'list_enum'
            if re.fullmatch('[0-9]{1,9}',v):
                return 'digits'
            if re.fullmatch('[A-Z_]{1,36}',v):
                return 'constant'
            return 'string'
        return 'other'

    return view(obj,0)

