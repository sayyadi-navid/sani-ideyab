"""Observe public list delivery independently of visible, attributable evidence.

No response bytes, text, client IDs, script paths, headers or exception details
are included in this diagnostic. Only the regular two-sample DOM reader can
commit a review or attest an end.
"""
import json
import re
from urllib.parse import urlsplit
from .review_shape import _unique

PAYLOADS = ('none','invalid','restriction','foreign','error','empty','collection','other')
EVENTS = ('none','asset','network','parse','origin','other')


def initial():
    return dict(static_attempted=0, static_received=0, delivered=False, payload='none',
                collection_items=0, browser_event='none', message_type='none')


PHASES=('transport','awaiting_section','observing','busy','unchanged_with_alert','verified_frame')
READER_CODES=(None,'read','ambiguous_version','invalid_article','invalid_structure','unattributed_ui_error','browser_observation_failed')


def asset_reason(req, tab, url, op, limit):
    """Redacted cause only; never log an asset path, host or query string."""
    if limit:return 'limit'
    if op!='more':return 'action'
    if req.frame!=tab.main_frame or tab.url!=url:return 'context'
    if req.redirected_from is not None or req.method!='GET':return 'method'
    p=urlsplit(req.url)
    if p.scheme!='https' or p.netloc!='cafebazaar.ir':return 'external'
    if p.query:
        from .review_assets import signature
        k=signature(p,req.resource_type)
        if not k:return 'query'
        if getattr(tab,'_sani_stamp',None)!=(url,k):return 'deployment'
    if any(k.lower() in ('authorization','cookie','proxy-authorization','x-api-key') for k in req.headers):
        return 'credentials'
    return 'other'


def static_request(req, tab, url, op, deployed=False, *, anonymous_rebuild=False):
    """Reserve two reads for the preflight and list regardless of request order."""
    if (op!='more' or req.method!='GET' or tab.url!=url or req.frame!=tab.main_frame
            or req.is_navigation_request() or req.redirected_from is not None
            or req.resource_type not in ('script','stylesheet')):
        return False
    if not req.url.isascii() or len(req.url)>2048 or re.search(r'[\x00-\x20\x7f\\#]',req.url):
        return False
    p=urlsplit(req.url)
    if p.scheme!='https' or p.netloc!='cafebazaar.ir':
        return False
    names={k.lower() for k in req.headers}
    if names & {'authorization','x-api-key','proxy-authorization'}:
        return False
    # JS in an isolated page can set a local cookie. Never forward it. Only
    # the verified host's header-rebuilding GET for a deployment pinned in
    # this very document is eligible. All ambient/native paths stay closed.
    if 'cookie' in names and not (anonymous_rebuild and deployed and p.query):
        return False
    if p.query:
        from .review_assets import signature
        key=signature(p,req.resource_type)
        return bool(deployed and key and getattr(tab,'_sani_stamp',None)==(url,key))
    if (not re.fullmatch(r'/[A-Za-z0-9._/@~-]+',p.path)
            or any(x in ('','.','..') for x in p.path.split('/')[1:])):
        return False
    return p.path.endswith(('.js','.mjs') if req.resource_type=='script' else '.css')


def valid_static_response(resource, mime, body):
    return bool(body and (resource=='stylesheet' and mime=='text/css'
        or resource=='script' and mime in ('application/javascript','text/javascript',
            'application/x-javascript','application/ecmascript','text/ecmascript')))


def classify(body, package):
    """Structural diagnostics only, without guessing response paths or counting evidence."""
    def result(payload, n=0):
        return dict(payload=payload, collection_items=n)
    if not body or len(body)>8_000_000:
        return result('invalid')
    try:
        document=json.loads(body.decode('utf8'),object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return result('invalid')
    if type(document) not in (list,dict):
        return result('invalid')
    largest=None
    error=False
    stack=[document]
    steps=0
    while stack:
        obj=stack.pop()
        steps+=1
        if steps>512:
            return result('invalid')
        if type(obj) is list:
            # We never interpret individual rows here. They are untrusted prose.
            if obj is document:
                largest=len(obj)
            continue
        if type(obj) is not dict:
            continue
        for k,v in obj.items():
            key=k.lower().replace('_','')
            if key in ('packagename','package') and isinstance(v,str) and v!=package:
                return result('foreign')
            if key in ('captcha','challenge','ratelimitexceeded','accessdenied','requireslogin') and v:
                return result('restriction')
            if key in ('error','errorcode','exception','errorresponse','errorreply','errors') and v:
                error=True
            if key in ('status','statuscode','errorcode','code','error','reason','errormessage'):
                if str(v).strip().lower() in ('401','403','407','429','451','forbidden','access_denied',
                                              'rate_limited','too many requests','captcha','unauthorized'):
                    return result('restriction')
            if type(v) is list and key in ('review','reviews','comments','reviewlist','items','commentlist'):
                largest=max(largest or 0,len(v))
            if type(v) is dict:
                if len(stack)>512:
                    return result('invalid')
                stack.append(v)
    if error:
        return result('error')
    if largest is None:
        return result('other')
    return result('collection' if largest else 'empty',largest)


def browser_event(render, value):
    """Map Playwright errors to a small vocabulary without recording the message."""
    if render['browser_event']!='none':
        return
    msg=str(value)[:256].lower()
    for label,words in (
        ('asset',('chunkload','loading chunk','dynamically imported','module script','loading css')),
        ('origin',('cors policy','access-control-','cross-origin','content security policy')),
        ('parse',('json','unexpected token','syntaxerror')),
        ('network',('failed to fetch','networkerror','internet_disconnected','network error'))):
        if any(k in msg for k in words):
            render['browser_event']=label
            return
    render['browser_event']='other'


def valid(v, action, status):
    from .review_envelope import CURRENT
    if v.get('public_ui')==CURRENT and (v.get('phase') not in PHASES
            or 'reader_status' not in v or v['reader_status'] not in READER_CODES):
        return False
    m=v.get('render')
    from .review_text import validate_packet
    if (not isinstance(m,dict) or set(m)-{'verbatim'}!=set(initial()) or
            not validate_packet(m) or ('verbatim' in m and (action!='more' or v.get('public_ui')!=CURRENT or status!='ok')) or
            m['browser_event'] not in EVENTS or m['payload'] not in PAYLOADS or
            m['message_type'] not in ('none','page_error','console') or
            type(m['delivered']) is not bool or type(m['collection_items']) is not int or
            m['collection_items']<0 or (m['collection_items']>0)!=(m['payload']=='collection') or
            any(type(m[k]) is not int for k in ('static_received','static_attempted')) or
            not 0<=m['static_received']<=m['static_attempted']<=2 or
            action!='more' and m['static_attempted']):
        return False
    a=v['list_read']
    if (m['delivered'] and not a['accepted'] or
        a['accepted'] and m['payload'] in ('none','invalid','foreign','restriction') or
        m['payload']!='none' and not a['post_sent']):
        return False
    if status=='ok':
        if action=='more' and v['calls']!=m['static_attempted']+2*int(m['delivered']):
            return False
        if m['delivered']!=a['accepted'] or m['static_received']!=m['static_attempted']:
            return False
        if m['payload'] in ('invalid','foreign','restriction','error'):
            return False
    return True
