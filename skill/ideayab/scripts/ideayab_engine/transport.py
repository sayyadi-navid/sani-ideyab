"""Bounded public read transport. No login, identity rotation or cross-site redirects.

Digikala uses an anonymous product visit and ordinary web headers documented by
Mano (public method, independently implemented). A single canonical same-origin
redirect with unchanged query is permitted; access challenges are never followed.
"""
from dataclasses import dataclass, replace
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import re
import socket
from http.client import HTTPException
import time
from urllib.request import build_opener, HTTPRedirectHandler, HTTPCookieProcessor, Request
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit

ALLOWED_HOSTS = {
    "cafebazaar.ir", "api.cafebazaar.ir", "myket.ir", "basalam.com", "www.karlancer.com",
    "ponisha.ir", "www.khanoumi.com", "api.digikala.com", "www.digikala.com",
}
BLOCKED = {401, 403, 407, 429, 451, 490}
TRANSIENT = {408, 425, 500, 502, 503, 504}
REDIRECTS = {301, 302, 307, 308}
MAX_BYTES = 8_000_000
DK_PATH = re.compile(r"/v1/(?:rate-review/products/([1-9][0-9]*)|product/([1-9][0-9]*)/questions)/?\Z")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

@dataclass(frozen=True)
class Result:
    status: str
    body: str | None = None
    http_status: int | None = None
    retryable: bool = False
    reason: str | None = None
    retry_after: str | None = None
    received_bytes: int | None = None
    observed_url: str | None = None
    wire_sha256: str | None = None
    utf8_bom: bool | None = None
    transport_signal: str | None = None
    http_diagnostic: dict | None = None


def signal(exc):
    """Fixed diagnostic codes only. No exception strings, host settings or URLs."""
    import ssl
    import http.client
    cause = exc.reason if isinstance(exc, URLError) else exc
    for cls, code in ((ssl.SSLCertVerificationError,'tls_verification'),(ssl.SSLError,'tls'),
                      (socket.gaierror,'name_resolution'),(TimeoutError,'timeout'),
                      (http.client.RemoteDisconnected,'empty_response'),(ConnectionResetError,'connection_reset'),
                      (ConnectionRefusedError,'connection_refused'),(http.client.IncompleteRead,'incomplete_read')):
        if isinstance(cause,cls):
            return code
    return 'transport_unknown'



def verify_response(record, text):
    """Check the original response, including an optional leading UTF-8 BOM.

    This is integrity, not authority to attach a review. Only the HTTP reader
    supplies the wire observation. Offline strings do not acquire this label.
    """
    if record.get("execution_kind")!="native_http" or record["task"]["provider"] not in ("myket","bazaar"):
        if "wire" in record:
            raise ValueError("unexpected HTTP observation")
        return
    wire=record.get("wire")
    if not isinstance(text,str) or not isinstance(wire,dict) or type(wire.get("utf8_bom")) is not bool:
        raise ValueError("missing original response digest")
    decoded=text.encode("utf-8")
    raw=(b"\xef\xbb\xbf" if wire["utf8_bom"] else b"")+decoded
    if (wire.get("size")!=len(raw) or record["resource_used"].get("receive_bytes")!=len(raw)
            or record["resource_used"].get("retain_bytes")!=len(decoded)
            or wire.get("sha256")!=sha256(raw).hexdigest()
            or record.get("body_sha256")!=sha256(decoded).hexdigest()):
        raise ValueError("response bytes changed")


def approved(url: str) -> bool:
    try:
        u = urlsplit(url)
        return bool(u.scheme == "https" and u.hostname in ALLOWED_HOSTS and
                    not u.username and not u.password and u.port in (None, 443))
    except ValueError:
        return False

def canonical_target(url: str, loc: str) -> str | None:
    """Only exact same-origin target or a trailing-slash canonical variant."""
    if not loc:
        return None
    try:
        target = urljoin(url, loc)
        a, b = urlsplit(url), urlsplit(target)
        if (approved(target) and a.scheme == b.scheme and a.netloc == b.netloc and
                a.path.rstrip("/") == b.path.rstrip("/") and a.query == b.query and not b.fragment):
            return target
    except ValueError:
        return None
    return None

def _get(url, content, opener, headers=None, permit_redirect=True, payload=None, timeout=15) -> Result:
    if not approved(url):
        return Result("invalid", reason="unapproved_url")
    # Concrete HTTP openers must spend the caller's one-use grant. This also
    # protects direct calls to the helper and any attempted second redirect.
    from .execution import consume,MemoryOpener
    if type(opener) is not MemoryOpener:
        consume(url,content,payload,timeout)
        permit_redirect=False
    headers = {"Accept":"application/json" if content == "json" else "text/html", **(headers or {})}
    public_store = content == 'html' and urlsplit(url).hostname in ('cafebazaar.ir','myket.ir')
    if public_store:
        from . import __version__
        headers.setdefault('User-Agent', 'Sani/'+__version__+' (+https://github.com/sayyadi-navid/sani-ideyab)')
        headers.setdefault('Accept-Language','fa-IR,fa;q=0.9,en;q=0.6')
    started=time.monotonic()
    try:
        data = json.dumps(payload).encode('utf-8') if payload is not None else None
        req=Request(url,headers=headers,data=data)
        with (MemoryOpener.open(opener,req,timeout) if type(opener) is MemoryOpener else opener.open(req,timeout=timeout)) as rsp:
            status = rsp.status
            ct = rsp.headers.get("Content-Type","").lower()
            valid = "json" in ct if content == "json" else "html" in ct
            if not valid:
                return Result("unavailable", http_status=status, reason="unexpected_content_type")
            from .execution import read_limit
            cap=read_limit(MAX_BYTES)
            raw=rsp.read(cap)
            if len(raw)>=cap:
                return Result("unavailable", http_status=status, reason="size_limit", received_bytes=len(raw))
            wire_sha256=sha256(raw).hexdigest()
            utf8_bom=raw.startswith(b"\xef\xbb\xbf")
            try:
                body = raw.decode("utf-8-sig")
            except UnicodeError:
                return Result("unavailable", http_status=status, reason="encoding", received_bytes=len(raw))
            if content == "html" and any(marker in body.lower() for marker in ("verify you are human", "access denied", "captcha challenge")):
                return Result("blocked", http_status=status, reason="access_challenge", received_bytes=len(raw))
            return Result("ok", body=body, http_status=status,received_bytes=len(raw),
                          wire_sha256=wire_sha256, utf8_bom=utf8_bom,
                          observed_url=rsp.geturl() if callable(getattr(rsp,"geturl",None)) else None)
    except HTTPError as exc:
        after = exc.headers.get("Retry-After") if exc.headers else None
        if public_store:
            from .http_diagnostics import delay,diagnose
            from .execution import read_limit
            after=delay(after)
            if exc.code in BLOCKED or 500<=exc.code<=599:
                try:
                    detail=diagnose(exc,read_limit(MAX_BYTES),started,timeout)
                finally:
                    exc.close()
                restricted=exc.code in BLOCKED or detail['hint'] in ('challenge','rate_limit')
                reason=('access_challenge' if detail['hint']=='challenge' else
                        'access_or_rate_limit' if restricted else 'http_error')
                return Result('blocked' if restricted else 'unavailable',http_status=exc.code,
                              retryable=not restricted and exc.code in TRANSIENT,
                              reason=reason,retry_after=after,received_bytes=detail['sampled_bytes'],
                              http_diagnostic=detail)
        if exc.code in BLOCKED:
            return Result("blocked", http_status=exc.code, reason="access_or_rate_limit", retry_after=after)
        if exc.code in REDIRECTS:
            loc = exc.headers.get("Location","") if exc.headers else ""
            target = canonical_target(url,loc)
            if target and permit_redirect:
                response = _get(target, content, opener, headers, permit_redirect=False, timeout=timeout)
                if response.status == "ok":
                    return replace(response, reason="canonical_redirect_ok")
                return response
            try:
                path = urlsplit(loc).path.lower() if loc else ""
            except ValueError:
                path = ""
            if any(x in path for x in ("captcha","challenge","login","verify")):
                return Result("blocked", http_status=exc.code, reason="access_redirect")
            return Result("unavailable", http_status=exc.code, reason="unapproved_redirect")
        return Result("unavailable", http_status=exc.code, retryable=exc.code in TRANSIENT,
                      reason="http_error", retry_after=after)
    except (TimeoutError, socket.timeout, URLError, OSError, HTTPException) as exc:
        return Result("unavailable", retryable=True, reason="transport_error", transport_signal=signal(exc))

def request_once(url: str, content: str, opener=None, *, payload=None, allow_canonical_redirect=True, timeout=15) -> Result:
    if not approved(url):
        return Result("invalid", reason="unapproved_url")
    if type(timeout) not in (int,float) or not 0 < timeout <= 15:
        return Result("invalid",reason="invalid_timeout")
    u = urlsplit(url)
    if u.hostname == "api.cafebazaar.ir":
        # Explicitly allow only the public, read-only ReviewRequest operation.
        try:
            if u.path != "/rest-v1/process/ReviewRequest" or u.query or not isinstance(payload,dict) or set(payload)!={"properties","singleRequest"}:
                raise ValueError
            props=payload["properties"]; q=payload["singleRequest"]["reviewRequest"]
            if set(props)!={"clientVersion","language","clientID","deviceID"} or props["clientVersion"]!="web" or props["language"]!=2 or props["clientID"]!=props["deviceID"] or not re.fullmatch(r"[a-f0-9]{32}",props["clientID"]):
                raise ValueError
            if set(payload["singleRequest"])!={"reviewRequest"} or set(q)!={"packageName","start","end"} or not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+",q["packageName"]):
                raise ValueError
            if type(q["start"]) is not int or type(q["end"]) is not int or not 0<=q["start"]<100 or q["start"]%20 or q["end"]!=q["start"]+20:
                raise ValueError
        except (ValueError,TypeError,KeyError):
            return Result("invalid",reason="unapproved_bazaar_request")
        headers={"Content-Type":"application/json","Origin":"https://cafebazaar.ir","Referer":"https://cafebazaar.ir/app/"+q["packageName"]}
        return _get(url,"json",opener or build_opener(NoRedirect()),headers,permit_redirect=False,payload=payload,timeout=timeout)
    if payload is not None:
        return Result("invalid",reason="post_not_allowed")
    if u.hostname == "api.digikala.com":
        match = DK_PATH.fullmatch(u.path)
        if not match:
            return Result("invalid", reason="unapproved_digikala_route")
        pid = match.group(1) or match.group(2)
        source = f"https://www.digikala.com/product/dkp-{pid}/"
        # Temporary cookies from only this public anonymous visit; no persisted or account cookies.
        opener = opener or build_opener(HTTPCookieProcessor(CookieJar()), NoRedirect())
        public = _get(source, "html", opener, timeout=timeout)
        if public.status != "ok":
            return replace(public, reason=f"public_product_{public.reason or public.status}")
        headers = {"x-web-client":"desktop","x-web-client-id":"web",
                   "Origin":"https://www.digikala.com","Referer":source}
        result = _get(url, content, opener, headers, timeout=timeout)
        if result.status == "ok":
            return replace(result, reason="anonymous_product_context" +
                           ("_canonical_redirect" if result.reason=="canonical_redirect_ok" else ""))
        return result
    return _get(url, content, opener or build_opener(NoRedirect()), permit_redirect=allow_canonical_redirect, timeout=timeout)

def fetch_with_retry(url, content, *, delay=30, max_attempts=2, transport=request_once,
                     sleep=time.sleep, on_attempt=lambda result:None):
    """Retry transient faults only. Honor Retry-After; stop on dates or long waits."""
    from .execution import require_replay
    require_replay(transport)
    for attempt in range(1, max_attempts+1):
        result = transport(url, content)
        on_attempt(result)
        if result.status == "ok" or not result.retryable or attempt>=max_attempts:
            return result
        wait = delay
        if result.retry_after is not None:
            try: wait = max(wait,int(result.retry_after))
            except ValueError: return result
            if wait>300: return result
        sleep(wait)
    raise RuntimeError("unreachable")
