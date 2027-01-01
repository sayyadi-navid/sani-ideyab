"""Public UI, rendered in an isolated browser with the host's verified HTTPS stack.

Selected and pinned before authorization. No proxy server, new trust anchor,
remote debugging, alternate source, retry, page command or guessed review API.
The renderer is offline. Its only I/O is a small, allowlisted set of actual
browser-initiated public reads in the scope of one active turn.
"""
import hashlib
import http.client
import os
import re
import ssl
import time
import zlib
from urllib.parse import urlsplit

from .execution import require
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
    return 'system'


def binding(browser, mode):
    from .review_transit import host_info
    if mode == 'system':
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


class VerifiedWindow:
    """No socket before the engine's atomic dispatch. Never forward a cookie or a write."""
    def __init__(self, tab, url, op, cap, deadline, active, pin):
        self.tab, self.url, self.op = tab, url, op
        self.deadline, self.active, self.cap = deadline, active, cap
        self.count = self.size = self.filtered = 0
        self.skipped = {}
        self.outer_failure = None
        self.main, self.error, self.block = None, None, None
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
        return dict(version=VERSION, calls=self.count, body_bytes=self.size,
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

    def read(self, req):
        p = urlsplit(req.url)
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
        sock.settimeout(self.remaining())
        conn.request('GET',p.path+('?' + p.query if p.query else ''),headers=headers)
        sock.settimeout(self.remaining())
        response = conn.getresponse()
        status = response.status
        if status in policy.ACCESS_HTTP or status in (407,451):
            self.block = status
            raise ValueError('restricted')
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
            self.main = dict(protocol=protocol, origin_sha256=fp(self.url),
                 issuer_sha256=fp(cert.get('issuer')), peer_sha256=peer,
                 expires=cert.get('notAfter'), document_sha256=hashlib.sha256(body).hexdigest())
        # Preserve web security headers. Do not forward credentials, cookies or redirects.
        safe={k.lower():v for k,v in response.getheaders() if k.lower() in
              ('content-type','x-content-type-options','content-security-policy',
               'referrer-policy','cross-origin-resource-policy','cross-origin-opener-policy',
               'cross-origin-embedder-policy','permissions-policy','access-control-allow-origin',
               'access-control-allow-credentials','access-control-expose-headers','x-frame-options')}
        return status,safe,bytes(body)

    def handle(self, route):
        req=route.request
        try:
            self.remaining()
            if not public_resource(req,self.tab,self.url,self.op):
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
            status,headers,data=self.read(req)
            self.remaining()
            return route.fulfill(status=status,headers=headers,body=data)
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


def check_receipt(row, transport):
    v=transport.get('system_https')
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
