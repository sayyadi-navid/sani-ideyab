"""Bounded public HTTP error diagnostics. Never retain error content or header values."""
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException


def delay(value):
    if value is None:
        return None
    if isinstance(value, str) and len(value)<=64:
        if re.fullmatch(r'[0-9]{1,9}',value.strip()):
            return str(int(value))
        try:
            stamp=parsedate_to_datetime(value)
            if stamp.tzinfo:
                return str(max(0,int((stamp-datetime.now(timezone.utc)).total_seconds())+1))
        except (ValueError,TypeError,OverflowError):
            pass
    return 'unparsed'


def diagnose(exc, cap, started, timeout):
    """Classify a bounded prefix. A present intermediary is not proof of origin."""
    h=exc.headers or {}
    mime=h.get('Content-Type','').partition(';')[0].strip().lower()
    kind={'text/html':'html','text/plain':'text','application/json':'json',
          'application/problem+json':'json'}.get(mime,'other' if mime else 'unknown')
    waited=max(0,time.monotonic()-started)
    size=max(0,min(cap,4096))
    result=dict(schema='public-error/1',kind=kind,http_status=exc.code,
                hint='unread',via_present=bool(h.get('Via')),
                cache_marker=any(k in h for k in ('Age','X-Cache','CF-Cache-Status')),
                request_marker=any(k in h for k in ('X-Request-Id','CF-Ray','X-Amzn-Trace-Id')),
                challenge_marker=h.get('cf-mitigated','').lower()=='challenge',
                sampled_bytes=0,limit=size,headers_ms=round(waited*1000),origin='unknown')
    if result['challenge_marker']:
        result['hint']='challenge'
        return result
    if not size or waited>=timeout or exc.code not in (500,502,503,504):
        return result
    # One read only, within the caller's existing reservation and socket timeout.
    try:
        stream=exc.fp
        if not hasattr(stream,'read1'):
            return result
        data=stream.read1(size)
        result['sampled_bytes']=len(data)
        if not data:
            result['hint']='empty_read'
        elif h.get('Content-Encoding','identity').lower() not in ('identity',''):
            result['hint']='encoded'
        else:
            text=data.decode('utf-8','replace').casefold()
            result['hint']='unclassified'
            markers=[
                ('challenge', ('captcha','verify you are human','checking your browser',
                               'challenge-platform','access denied','دسترسی غیرمجاز','تأیید کنید که انسان')),
                ('rate_limit', ('too many requests','rate limit exceeded','تعداد درخواست‌های شما')),
                ('upstream', ('upstream connect error','no healthy upstream','upstream timed out')),
                ('maintenance', ('maintenance','temporarily unavailable','در حال به‌روزرسانی','در حال بروزرسانی'))]
            for label,tokens in markers:
                if any(m in text for m in tokens):
                    result['hint']=label
                    break
    except (OSError,ValueError,HTTPException,EOFError):
        result['hint']='sample_failed'
        result['sampled_bytes']=size  # conservative debit for an uncertain partial read
    return result

