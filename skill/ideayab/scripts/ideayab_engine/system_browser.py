"""Public UI, rendered in an isolated browser with the host's verified HTTPS stack.

Selected and pinned before authorization. No proxy server, new trust anchor,
remote debugging, alternate source, retry, page command or guessed review API.
The renderer is offline. Its only I/O is a small, allowlisted set of actual
browser-initiated public reads in the scope of one active turn.
"""
import hashlib
import json
import http.client
import os
import re
import ssl
import time
import zlib
from urllib.parse import urlsplit

from .execution import require
from . import review_envelope as envelope
from .models import fingerprint as fp
from . import research_policy as policy

VERSION = 'system-https/1'
WIRE = {'open': 64, 'more': 4, 'expand': 4, 'check': 1}
ORIGIN = 'cafebazaar.ir'
# No URI templates here. Browser supplies the exact read after a visible action.
PUBLIC = (ORIGIN, 'api.cafebazaar.ir')
TLS = {'TLSv1.2': 'TLS 1.2', 'TLSv1.3': 'TLS 1.3'}


def verified():
    require(not os.environ.get('SSLKEYLOGFILE'), 'TLS key logging not supported')
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
            and context.minimum_version >= ssl.TLSVersion.TLSv1_2, 'secure host TLS required')
    return context


def network():
    from .review_supervisor import browser_route, route_pin
    mode, options = browser_route(os.environ)
    proxy = options.get('proxy', {}).get('server')
    require(not proxy or urlsplit(proxy).scheme == 'http', 'unsupported host tunnel')
    # Never silently ignore an OS configuration when the explicit host binding is absent.
    from urllib.request import getproxies
    actual = getproxies()
    require((proxy or not (actual.get('https') or actual.get('all'))) and
            not os.environ.get('SSLKEYLOGFILE'), 'unsupported network policy')
    return proxy, mode, route_pin(os.environ, mode, options)


def identity():
    proxy, mode, pin = network()
    context = verified()
    roots = sorted(hashlib.sha256(v).hexdigest() for v in context.get_ca_certs(binary_form=True))
    require(roots, 'host trust unavailable')
    return dict(transport=VERSION, policy=mode, route=pin, trust=fp(roots),
                ssl=ssl.OPENSSL_VERSION.split()[1], tunnel=bool(proxy))


def recommend():
    """A pre-plan recommendation, never a runtime fallback or connectivity proof."""
    if not os.environ.get('SSL_CERT_FILE'):
        return 'verified'
    try:
        identity()
    except (ValueError, OSError, TypeError):
        return 'verified'
    return 'system-reviews'


def binding(browser, mode):
    from .review_transit import host_info
    if mode in ('system','system-ui','system-list','system-reviews'):
        browser.browser._sani_verified = identity()
    return fp(host_info(browser.browser, browser.identity))


def public_resource(req, tab, url, op):
    """Only public UI transport. Disallow external navigation, write operations and credentials."""
    raw = req.url
    if (req.method != 'GET' or req.redirected_from is not None or req.frame != tab.main_frame
            or not raw.isascii() or len(raw) > 4096 or re.search(r'[\x00-\x20\x7f\\#]', raw)):
        return False
    p = urlsplit(raw)
    if p.scheme != 'https' or not p.path.startswith('/') or p.path.startswith('//'):
        return False
    if req.is_navigation_request():
        return (op in ('check','open') and raw==url and req.resource_type=='document'
                and (op=='check' or p.netloc==ORIGIN and p.path.startswith('/app/') and not p.query))
    if op=='check' or p.netloc not in PUBLIC:
        return False
    if req.resource_type in ('script','stylesheet'):
        return op=='open' and p.netloc==ORIGIN and p.path.endswith(('.css','.js','.mjs'))
    return (op in ('more','expand') and req.resource_type in ('xhr','fetch')
            and not re.search(r'(?:login|logout|token|account|oauth|payment|purchase|install|download|sign.in|auth/)',
                              p.path, re.I))


# A distinct consent policy. It never upgrades an already authorized GET route.
PUBLIC_UI='public-review-click/1'
PUBLIC_LIST='public-review-list/2'
OBSERVE='public-review-observe/1'
ENVELOPE=envelope.POLICY
RENDER=envelope.RENDER
CURRENT=envelope.CURRENT
RENDERERS=(RENDER,CURRENT)
TYPED=(ENVELOPE,*RENDERERS)
CLICK_POLICIES=(PUBLIC_UI,PUBLIC_LIST,OBSERVE,*TYPED)


def cors_read(headers,preflight,anonymous=False):
    if headers.get('access-control-allow-origin') not in ('https://'+ORIGIN,'*'):
        return False
    def grants(k,v):
        values=[x.strip().lower() for x in headers.get(k,'').split(',')]
        return v in values or (anonymous and '*' in values)
    return not preflight or (grants('access-control-allow-methods','post') and
                             grants('access-control-allow-headers','content-type'))


def public_list_path(path):
    # Test the visible page's own request. Never construct paths from these tokens.
    return bool(re.fullmatch(r'/(?:api/|rest-v[0-9]+/|v[0-9]+/|apps?/|process/){0,4}'
                    r'(?:get[-_]?)?(?:app[-_]?)?(?:reviews?|comments?)(?:[-_/]?list)?(?:request)?/?',path,re.I))



def _read_arguments(raw,package):
    """Accept a bounded, anonymous, page-generated pagination envelope only."""
    def unique(pairs):
        require(len(dict(pairs))==len(pairs),'ambiguous arguments')
        return dict(pairs)
    if not raw or len(raw)>4096:
        return False
    try:
        obj=json.loads(raw.decode('utf-8'),object_pairs_hook=unique)
    except (UnicodeError,ValueError,RecursionError):
        return False
    matched=False
    marker=False
    allowed={'package','packagename','packageid','app','appid','slug','page','pagesize','limit',
             'count','offset','order','sort','sortby','orderby','rating','stars','star','version',
             'locale','language','skip','take','start','index','pageindex','pagenumber','perpage',
             'filter','filters','params','pagination','cursor','reviews','comments','reviewlist',
             'review','request','appreviews','size','isfirstpage','lastindex','lastid','platform'}
    def valid(v,depth):
        nonlocal matched,marker
        if depth>5:return False
        if type(v) is dict:
            return len(v)<=20 and all(k.lower().replace('_','') in allowed and valid(x,depth+1) for k,x in v.items())
        if type(v) is list:
            return len(v)<=16 and all(valid(x,depth+1) for x in v)
        if v==package:
            matched=True
            return True
        if type(v) is int and 0<=v<=10**9:
            marker=True
            return True
        if v is None or type(v) is bool:return True
        if isinstance(v,str) and re.fullmatch('[0-9]{1,9}',v):
            marker=True
            return True
        return isinstance(v,str) and v.lower() in ('','fa','fa-ir','default','recent','new',
                'newest','popular','top','all','rating','relevant','desc','asc','web','$undefined')
    return isinstance(obj,(dict,list)) and valid(obj,0) and matched and marker


def public_click(req,tab,url,op,mode=PUBLIC_UI):
    """Never derive, store or probe an endpoint. Reject mutations and unknown payloads."""
    if op not in ('more','expand') or req.method!='POST':
        return 'method'
    if (req.frame!=tab.main_frame or req.is_navigation_request() or req.redirected_from is not None
            or req.resource_type not in ('fetch','xhr') or tab.url!=url):
        return 'context'
    target=urlsplit(url)
    p=urlsplit(req.url)
    if (target.scheme!='https' or target.netloc!=ORIGIN or p.scheme!='https'
            or p.fragment or not req.url.isascii() or len(req.url)>4096
            or re.search(r'[\x00-\x20\x7f\\#]',req.url)
            or not re.fullmatch(r'/app/[A-Za-z0-9_.]+',target.path)):
        return 'invalid_address'
    if mode==OBSERVE:
        return 'inspect_only'
    if mode in TYPED:
        if op!='more' or p.netloc!=PUBLIC[1] or p.query or not public_list_path(p.path):
            return 'list_route'
        h=req.headers
        if h.get('origin')!='https://'+ORIGIN or 'next-action' in h:
            return 'source'
        if any(k.lower() in ('authorization','cookie','x-api-key','x-csrf-token','proxy-authorization') for k in h):
            return 'credentials'
        if not re.fullmatch(r'(?:application/json|text/plain)(?:;\s*charset=utf-8)?',
                            h.get('content-type',''), re.I):
            return 'content_type'
        return envelope.explain(req.post_data_buffer,target.path.rsplit('/',1)[-1])
    if p.netloc!=ORIGIN and (mode!=PUBLIC_LIST or p.netloc not in PUBLIC):
        return 'origin' if mode==PUBLIC_UI else 'unlisted_host'
    if p.query:
        fields=p.query.split('&')
        if (mode!=PUBLIC_LIST or len(fields)>6 or
                len({x.split('=')[0] for x in fields})!=len(fields) or not all(
                re.fullmatch(r'(?:page|size|limit|offset|count|pageSize|start)=[0-9]{1,6}',x)
                for x in fields)):
            return 'query'
    if p.netloc!=ORIGIN and not public_list_path(p.path):
        return 'unrecognized_listing'
    h=req.headers
    if p.netloc!=ORIGIN and (h.get('origin')!='https://'+ORIGIN or 'next-action' in h):
        return 'source'
    if (h.get('origin','https://'+ORIGIN)!='https://'+ORIGIN
            or any(k in h for k in ('authorization','cookie','x-api-key','x-csrf-token'))
            or h.get('content-type','').split(';')[0].lower() not in ('application/json','text/plain')):
        return 'header'
    # A server component action on the same public product document, or an
    # unambiguously named same-origin public listing. Never relay uploads,
    # account state, forms, analytics or arbitrary RPCs.
    if 'next-action' in h:
        if req.url!=url or 'text/x-component' not in h.get('accept','') or not re.fullmatch(
                '[a-fA-F0-9]{32,64}',h['next-action']):
            return 'action'
    elif mode==PUBLIC_LIST:
        if not public_list_path(p.path):
            return 'unknown_read'
    elif not re.fullmatch(r'/(?:api/)?(?:v[0-9]+/)?(?:apps?/)?(?:get[-_]?)?(?:reviews?|comments?)(?:[-_/]?list)?/?',p.path,re.I):
        return 'unknown_read'
    if mode==PUBLIC_LIST and req.post_data_buffer and len(req.post_data_buffer)<=4096:
        raw=req.post_data_buffer
        if re.search(rb'"(?:rating|stars?|score|vote|submit|delete|write)"\s*:',raw,re.I):
            return 'ambiguous_intent'
    if not _read_arguments(req.post_data_buffer,target.path.rsplit('/',1)[-1]):
        raw=req.post_data_buffer or b''
        if mode==PUBLIC_LIST:
            if len(raw)>4096:return 'payload_size'
            if not raw.startswith((b'[',b'{')):return 'encoding'
            if target.path.rsplit('/',1)[-1].encode() not in raw:return 'package_unbound'
            return 'unsupported_fields'
        return 'arguments'
    return None


class VerifiedWindow:
    """No socket before the engine's atomic dispatch. Never forward a cookie or a write."""
    def __init__(self, tab, url, op, cap, deadline, active, pin):
        self.tab, self.url, self.op = tab, url, op
        self.deadline, self.active, self.cap = deadline, active, cap
        self.count = self.size = self.filtered = 0
        self.skipped = {}
        from .review_render import initial
        self.render = initial()
        self.candidates = None
        self.phase = 'transport'
        self.last_observation = None
        self.inspection = None
        self.list_read = dict(options_sent=False, options_status=None, allowed=False,
                              post_sent=False, post_status=None, accepted=False)
        self._checked_request = None
        self.public_ui = None
        self.click_reads = 0
        self.outer_failure = None
        # A tab can finish unrelated work during verification of its anchor.
        # Bind this separately from expiry, source stops and transport failures.
        self.dispatched = None
        self.main, self.error, self.block = None, None, None
        self.http_failure=None
        self.closed = False
        self.seen = set()
        self._conn = None
        self._site = None
        self.pin = pin
        self.proxy, _, _ = network()
        self.tls = verified()
        require(self.pin==identity() and self.pin['trust']==fp(sorted(hashlib.sha256(v).hexdigest()
                    for v in self.tls.get_ca_certs(binary_form=True))), 'changed TLS environment')

    def remaining(self):
        left = self.deadline - time.monotonic()
        require(self.active() and left > 0 and not self.closed and not self.error and not self.block,
                'inactive browser grant')
        return left

    def seal(self):
        self.closed = True
        if self._conn:
            self._conn.close()
        extra=dict(public_ui=self.public_ui,click_reads=self.click_reads) if self.public_ui else {}
        if self.public_ui in RENDERERS:
            extra['render']=dict(self.render)
        if self.public_ui==CURRENT:
            extra.update(phase=self.phase,reader_status=self.last_observation)
        if self.public_ui in TYPED:
            extra['list_read']=dict(self.list_read)
        if self.inspection is not None:
            extra['inspection']=self.inspection
        if getattr(self,'http_failure',None):
            extra['http_failure']=self.http_failure
        return dict(**extra,version=VERSION, calls=self.count, body_bytes=self.size,
                    filtered=self.filtered, skipped=self.skipped, error=self.error, denied=self.block,
                    tls_verify_code=self.outer_failure,
                    maximum=WIRE[self.op], document=self.main)

    def connection(self, host):
        due = self.remaining()
        if self._conn and (host != self._site or not self._conn.sock):
            self._conn.close()
            self._conn = None
        if not self._conn:
            target = urlsplit(self.proxy) if self.proxy else None
            conn = http.client.HTTPSConnection(target.hostname if target else host,
                        (target.port or 80) if target else 443, context=self.tls, timeout=due)
            if target:
                conn.set_tunnel(host, 443)
            self._conn, self._site = conn, host
            conn.connect()
        return self._conn

    def read(self, req, preflight=False):
        require(self.public_ui!=OBSERVE or self.op=='open' and req.method=='GET',
                'observation cannot transmit a click')
        p = urlsplit(req.url)
        exact=self.public_ui in TYPED and req.method=='POST'
        if exact:
            require(self.click_reads==1 and not self.list_read['post_sent']
                    and public_click(req,self.tab,self.url,self.op,self.public_ui) is None
                    and ((preflight and not self.list_read['options_sent']) or
                         (not preflight and self.list_read['allowed'] and self._checked_request is req)),
                    'unapproved preflight or different browser request')
        if self.public_ui in RENDERERS and self.op!='open' and not exact:
            from .review_render import static_request
            require(static_request(req,self.tab,self.url,self.op,self.public_ui==CURRENT,anonymous_rebuild=True) and self.render['static_attempted']<2,
                    'unapproved resource')
            self.render['static_attempted']+=1
        conn = self.connection(p.hostname)
        sock = conn.sock
        protocol = TLS.get(sock.version())
        cert = sock.getpeercert()
        require(protocol and cert and sock.server_hostname==p.hostname, 'unverified TLS')
        peer=hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()
        headers = {'Accept-Encoding':'gzip' if self.op!='check' else 'identity','Accept':req.headers.get('accept','*/*'),
                   'User-Agent':req.headers['user-agent']}
        if req.headers.get('origin')=='https://'+ORIGIN:
            headers['Origin']='https://'+ORIGIN
        if self.public_ui==CURRENT and self.op!='open' and not exact:
            # Use a fresh anonymous transport, not the browser's header set.
            # Never send ambient Origin, cookies, referrer or a caller's Accept.
            headers={'Accept-Encoding':'gzip', 'Accept':'*/*', 'User-Agent':req.headers['user-agent']}
        sock.settimeout(self.remaining())
        payload=None
        if req.method=='POST':
            require(self.public_ui in CLICK_POLICIES and self.click_reads==1
                    and public_click(req,self.tab,self.url,self.op,self.public_ui) is None,'unbound public read')
            payload=req.post_data_buffer
            headers['Content-Type']=req.headers['content-type']
            headers['Origin']='https://'+ORIGIN
            if 'next-action' in req.headers:
                headers['Next-Action']=req.headers['next-action']
        else:
            require(req.method=='GET','unexpected method')
        cross=req.method=='POST' and p.netloc!=ORIGIN
        if preflight:
            require(cross and self.public_ui in (PUBLIC_LIST,*TYPED),'invalid preflight')
            headers={'Origin':'https://'+ORIGIN, 'Access-Control-Request-Method':'POST',
                     'Access-Control-Request-Headers':'content-type','User-Agent':headers['User-Agent']}
            payload=None
        self.remaining()
        if exact:
            self.list_read['options_sent' if preflight else 'post_sent']=True
        require(not {h.lower() for h in headers} & {'cookie','authorization','proxy-authorization','x-api-key'},
                'credentials cannot be forwarded')
        conn.request('OPTIONS' if preflight else req.method,
                     p.path+('?' + p.query if p.query else ''),body=payload,headers=headers)
        sock.settimeout(self.remaining())
        response = conn.getresponse()
        status = response.status
        if status in (500,502,503,504):
            # Record the observed hop, never the request, reply or browser identifiers.
            from .http_diagnostics import delay
            self.http_failure=dict(status=status,step=('control' if self.op=='check' else
                 'preflight' if preflight else 'review_list' if exact else
                 'document' if req.url==self.url else 'resource'),
                 retry_after=delay(response.getheader('Retry-After')),origin='unknown')
        if exact:
            self.list_read['options_status' if preflight else 'post_status']=status
        if status in policy.ACCESS_HTTP or status in (407,451):
            self.block = status
            raise ValueError('restricted')
        if exact and status in (401,403,405,407,429,451):
            self.block=status
            raise ValueError('access restricted')
        require(200<=status<300 and not response.getheader('Location')
                and not response.getheader('Content-Disposition'), 'unexpected public response')
        remaining = self.cap-self.size
        require(response.length is None or 0<=response.length<=remaining, 'response size')
        # Cap raw headers separately via http.client. Never log them. Only document
        # bodies count towards the approved body budget, just as for discovery.
        coding=response.getheader('Content-Encoding','identity').lower()
        require(coding in ('identity','gzip'), 'unexpected response coding')
        body = bytearray()
        while not response.isclosed():
            require(self.size < self.cap, 'body cap reached')
            if sock.fileno()>=0:
                sock.settimeout(self.remaining())
            chunk = response.read1(min(65536,self.cap-self.size))
            if not chunk:
                break
            self.size += len(chunk)
            body.extend(chunk)
        require(not response.length and response.isclosed(), 'incomplete response')
        require(len(response.headers.get_all('Content-Security-Policy',[]))<=1, 'ambiguous CSP')
        self.remaining()
        if coding=='gzip':
            decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
            body=decoder.decompress(body,8_000_001)
            require(len(body)<=8_000_000 and decoder.eof and not decoder.unused_data,
                    'unverified compressed body')
        if req.resource_type=='document':
            require(status==200 and response.headers.get_content_type()=='text/html','unexpected document')
            if self.public_ui==CURRENT and self.op=='open':
                from .review_assets import stamp
                self.tab._sani_stamp=(self.url,stamp(body))
            self.main = dict(protocol=protocol, origin_sha256=fp(self.url),
                 issuer_sha256=fp(cert.get('issuer')), peer_sha256=peer,
                 expires=cert.get('notAfter'), document_sha256=hashlib.sha256(body).hexdigest())
        # Preserve web security headers. Do not forward credentials, cookies or redirects.
        safe={k.lower():v for k,v in response.getheaders() if k.lower() in
              ('content-type','x-content-type-options','content-security-policy',
               'referrer-policy','cross-origin-resource-policy','cross-origin-opener-policy',
               'cross-origin-embedder-policy','permissions-policy','access-control-allow-origin',
               'access-control-allow-credentials','access-control-expose-headers','x-frame-options')}
        if cross:
            allow={k.lower():v for k,v in response.getheaders() if k.lower().startswith('access-control-')}
            if (len(response.headers.get_all('Access-Control-Allow-Origin',[]))!=1
                    or not cors_read(allow,preflight,anonymous=exact)
                    or preflight and body and not (exact and bytes(body).strip() in (b'',b'OK'))
                    or exact and preflight and any(len(response.headers.get_all(k,[]))!=1 for k in
                            ('Access-Control-Allow-Methods','Access-Control-Allow-Headers'))):
                self.error='cors_not_permitted'
                raise ValueError('public permission missing')
        if exact and preflight:
            self._checked_request=req
            self.list_read['allowed']=True
        elif exact:
            require(response.headers.get_content_type() in ('application/json','text/plain')
                    and bytes(body).lstrip().startswith((b'{',b'[')), 'not a public data response')
            if self.public_ui in RENDERERS:
                from .review_render import classify
                result=classify(body,self.url.rsplit('/',1)[-1])
                self.render.update(result)
                if result['payload']=='restriction':
                    self.block='restricted_response'
                    raise ValueError('restricted public result')
                require(result['payload'] not in ('invalid','foreign'), 'unverified list response')
                if self.public_ui==CURRENT and result['payload']=='collection':
                    from .review_candidates import project
                    from .review_text import matches
                    self.punctuation=matches(body,result['collection_items'])
                    self.candidates=project(body,self.url.rsplit('/',1)[-1],result['collection_items'])
            self.list_read['accepted']=True
        elif self.public_ui in RENDERERS and self.op!='open' and not preflight:
            from .review_render import valid_static_response
            require(valid_static_response(req.resource_type,response.headers.get_content_type(),body),
                    'unexpected asset response')
            self.render['static_received']+=1
        return status,safe,bytes(body)

    def handle(self, route):
        req=route.request
        # The control is rechecked before invoke() commits the dispatch stamp.
        # Nothing observed here can be sent or charged to the future action.
        # In particular an old image cannot set self.error on the next click.
        if self.dispatched is not None and not self.dispatched():
            kind=req.resource_type if req.resource_type in ('image','script','font','stylesheet') else 'other'
            key='before_dispatch_'+kind
            self.skipped[key]=self.skipped.get(key,0)+1
            self.filtered+=1
            return route.abort()
        try:
            self.remaining()
            if self.public_ui==OBSERVE and self.op!='open':
                # This separate action has no transport. Ask the visible page
                # for its read shape without transmitting anything at all.
                code='offline_click'
                if req.method=='POST' and self.inspection is None:
                    denied=public_click(req,self.tab,self.url,self.op,PUBLIC_LIST)
                    code='observe_'+(denied or 'recognized')
                    item={'gate':denied or 'recognized'}
                    if denied in ('unsupported_fields','ambiguous_intent',None):
                        from .review_shape import describe
                        item['shape']=describe(req.post_data_buffer,self.url.rsplit('/',1)[-1])
                        item['origin']='product' if urlsplit(req.url).netloc==ORIGIN else 'store_list'
                    self.inspection=item
                self.filtered+=1
                self.skipped[code]=self.skipped.get(code,0)+1
                return route.abort()
            if req.method=='POST' and self.public_ui in CLICK_POLICIES and self.op in ('more','expand'):
                denied=public_click(req,self.tab,self.url,self.op,self.public_ui)
                if denied or self.click_reads:
                    key='post_'+(denied or 'duplicate')
                    if self.public_ui in TYPED and denied in ('review_keys','metadata_keys','range','client_version',
                            'client_metadata','language','envelope','operation') and self.inspection is None:
                        from .review_shape import describe
                        self.inspection=dict(gate=denied,shape=describe(
                            req.post_data_buffer,self.url.rsplit('/',1)[-1]))
                    self.filtered+=1
                    self.skipped[key]=self.skipped.get(key,0)+1
                    return route.abort()
            elif self.public_ui in RENDERERS and self.op!='open' and not req.is_navigation_request():
                from .review_render import static_request
                if self.render['static_attempted']>=2 or not static_request(req,self.tab,self.url,self.op,self.public_ui==CURRENT,anonymous_rebuild=True):
                    key='other'
                    if req.resource_type in ('script','stylesheet','image','xhr','fetch','font'):
                        key=req.resource_type
                    if self.public_ui==CURRENT and key in ('script','stylesheet'):
                        from .review_render import asset_reason
                        key+='_'+asset_reason(req,self.tab,self.url,self.op,self.render['static_attempted']>=2)
                    self.filtered+=1
                    self.skipped[key]=self.skipped.get(key,0)+1
                    return route.abort()
            elif (self.public_ui==ENVELOPE and self.op!='open' and not req.is_navigation_request()
                  or not public_resource(req,self.tab,self.url,self.op)):
                # An embedded frame is never loaded or used as evidence. Only an
                # attempted top-level navigation, popup, redirect or ambiguous
                # main-frame request invalidates the approved document itself.
                if req.is_navigation_request():
                    frame=req.frame
                    if (frame != self.tab.main_frame and frame.page == self.tab
                            and frame.parent_frame is not None):
                        self.filtered+=1
                        self.skipped['subframe']=self.skipped.get('subframe',0)+1
                        return route.abort()
                    self.error='unapproved_navigation'
                self.filtered+=1
                code=('method' if req.method!='GET' else req.resource_type
                      if req.resource_type in ('image','font','media','script','stylesheet','fetch','xhr') else 'other')
                self.skipped[code]=self.skipped.get(code,0)+1
                return route.abort()
            require(self.count<WIRE[self.op] and self.size<self.cap,'resource budget')
            if req.url in self.seen:
                self.filtered+=1
                return route.abort()
            self.seen.add(req.url)
            self.count+=1
            if req.method=='POST':
                self.click_reads+=1
                if urlsplit(req.url).netloc!=ORIGIN:
                    # A separate, charged preflight to exactly the requested resource.
                    require(self.count<WIRE[self.op] and self.size<self.cap,'no preflight budget')
                    self.read(req,preflight=True)
                    self.remaining()
                    require(self.size<self.cap,'response cap exhausted')
                    self.count+=1
            status,headers,data=self.read(req)
            self.remaining()
            result=route.fulfill(status=status,headers=headers,body=data)
            if self.public_ui in RENDERERS and req.method=='POST':
                self.render['delivered']=True
            return result
        except Exception as exc:
            if not self.block and not self.error:
                if isinstance(exc,ssl.SSLCertVerificationError):
                    self.outer_failure=getattr(exc,'verify_code',None)
                self.error = ('ERR_CERT_COMMON_NAME_INVALID' if self.outer_failure in (62,64) else
                              'ERR_CERT_DATE_INVALID' if self.outer_failure in (9,10) else
                              'ERR_CERT_AUTHORITY_INVALID' if isinstance(exc,ssl.SSLCertVerificationError)
                              else 'ERR_SSL_PROTOCOL_ERROR' if isinstance(exc,ssl.SSLError)
                              else 'timeout' if isinstance(exc,TimeoutError)
                              else 'host_read_failed')
            try: route.abort()
            except Exception: pass


def attach(ctx, tab, windows):
    """No default network continuation. Requests outside an action never dispatch."""
    def handle(route):
        active=windows.get(tab)
        if active is None or active.closed:
            return route.abort()
        return active.handle(route)
    ctx.route('**/*',handle)


def control(host,timeout):
    """Only the authorized W3C document in the selected renderer, with no active script."""
    from .review_route import CONTROL
    begin=time.monotonic()
    ctx=host.browser.new_context(offline=True, service_workers='block',
                                 accept_downloads=False, java_script_enabled=False)
    v=None
    result=dict(status='HOLD',reason='unverified_document',protocol=None,http=None,
                response_bytes=None,store_health='UNKNOWN',replay=False,store_requests=0)
    try:
        page=ctx.new_page()
        v=VerifiedWindow(page,CONTROL['url'],'check',CONTROL['bytes'],begin+timeout,
                         lambda:True,host.browser._sani_verified)
        attach(ctx,page,{page:v})
        d=page.goto(CONTROL['url'],wait_until='domcontentloaded',timeout=int(1000*v.remaining()))
        if d:
            attest(d,page,v)
        require(d and d.url==page.url==CONTROL['url'] and d.status==200 and v.main
                and v.count==1 and not v.error and not v.block and 0<v.size<=CONTROL['bytes']
                and 'Accordion Example' in page.title() and len(ctx.pages)==1,'control failed')
        result.update(status='PASS',reason='verified_https_document',http=200,protocol=v.main['protocol'])
    except Exception:
        if v and v.block:result.update(reason='restricted',http=v.block)
        elif v and v.error:result.update(reason=v.error)
    finally:
        if v:
            result.update(system_https=v.seal(),response_bytes=v.size)
            if v.error or v.block:
                result.update(status='HOLD',reason='restricted' if v.block else v.error)
        ctx.close()
    elapsed=time.monotonic()-begin
    if elapsed>timeout:result.update(status='HOLD',reason='timeout')
    return dict(result,elapsed_ms=round(elapsed*1000),requests=v.count if v else 0)


def attest(doc, tab, window):
    """A fulfilled renderer response has no native peer. Bind it to the exact host-verified bytes."""
    require(window.main and not window.error and not window.block and window.count>0
            and doc.status==200 and doc.url==tab.url==window.url and doc.request.url==doc.url
            and doc.request.frame==tab.main_frame and doc.request.is_navigation_request()
            and not doc.from_service_worker and doc.request.method=='GET'
            and doc.request.redirected_from is None
            and hashlib.sha256(doc.body()).hexdigest()==window.main['document_sha256'],
            'unbound document transfer')
    return dict(protocol=window.main['protocol'],origin_sha256=fp(window.url),
                document_sha256=window.main['document_sha256'],verified_by=VERSION)


def summary_valid(v, op):
    return (type(v) is dict and v.get('version')==VERSION
            and type(v.get('calls')) is int and 0<=v['calls']<=v.get('maximum',0)==WIRE[op]
            and type(v.get('body_bytes')) is int and v['body_bytes']>=0)


def check_proof(m, control):
    v=m.get('system_https')
    require(summary_valid(v,'check') and v['calls']==1 and not v['error'] and not v['denied']
            and v['body_bytes']==m['response_bytes'] and v['document']['protocol']==m['protocol']
            and v['document']['origin_sha256']==fp(control['url']), 'invalid verified control')


def check_receipt(row, transport, ui=None):
    v=transport.get('system_https')
    if ui in TYPED:
        require(v is not None and envelope.valid_receipt(v,row['task']['page_action'],row['status']),
                'invalid public list transfer')
    if ui==OBSERVE and row['task']['page_action']!='open':
        require(v and v['calls']==v['body_bytes']==v['click_reads']==0,
                'unexpected diagnostic transfer')
    if ui is not None:
        require(ui in CLICK_POLICIES and 'system_https' in transport['host'] and v and v.get('public_ui')==ui
                and type(v.get('click_reads')) is int and 0<=v['click_reads']<=min(1,v['calls'])
                and (not v['click_reads'] or row['task']['page_action'] in ('more','expand')),
                'unmatched public click policy')
    else:
        require(not v or 'public_ui' not in v and 'click_reads' not in v,'unapproved public click')
    if 'system_https' not in transport['host']:
        require(v is None,'unapproved host transport')
        return
    t=row['task']
    require(summary_valid(v,t['page_action'])
            and row['resource_used']['receive_bytes']==v['body_bytes'], 'unmetered browser receipt')
    if row['status']=='ok':
        require(not v['error'] and not v['denied'],'failed host observation')
        if t['page_action']=='open':
            d=transport['document']
            require(v['calls']>0 and v['document'] and d.get('verified_by')==VERSION
                    and d.get('origin_sha256')==fp(t['target_url'])==v['document']['origin_sha256']
                    and d['protocol']==v['document']['protocol'] in TLS.values()
                    and d['document_sha256']==v['document']['document_sha256'],
                    'unverified network identity')
