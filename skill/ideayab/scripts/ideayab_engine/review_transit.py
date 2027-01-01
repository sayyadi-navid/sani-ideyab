"""One finite, owner-pinned route check using an ordinary charged public open.
No health rights originate from a browser capability test. No request is issued here.
"""
import os
import re
import time
import sys
from importlib.metadata import version
from .models import fingerprint as fp
from .execution import require

POLICY='review-transit/1'
ERRORS=('ERR_EMPTY_RESPONSE','ERR_CONNECTION_CLOSED','ERR_CONNECTION_RESET',
        'ERR_CONNECTION_REFUSED','ERR_NAME_NOT_RESOLVED','ERR_TIMED_OUT',
        'ERR_PROXY_CONNECTION_FAILED','ERR_TUNNEL_CONNECTION_FAILED','ERR_ABORTED',
        'ERR_CERT_AUTHORITY_INVALID','ERR_CERT_COMMON_NAME_INVALID','ERR_CERT_DATE_INVALID',
        'ERR_CERT_REVOKED','ERR_CERT_INVALID','ERR_SSL_PROTOCOL_ERROR',
        'ERR_NETWORK_CHANGED','ERR_INTERNET_DISCONNECTED','host_read_failed','unapproved_navigation')


def browser_error(exc):
    # Allowlisted browser signals only. The diagnostic never grants a retry.
    match = re.search(r'\bnet::(ERR_[A-Z_]+)\b',str(exc))
    if match and match[1] in ERRORS:
        return match[1]
    if str(exc).strip() in ERRORS:
        return str(exc).strip()
    return 'timeout' if 'timeout' in type(exc).__name__.lower() else 'unclassified'


def host_info(browser, identity):
    def numeric(s):
        return s if re.fullmatch(r'[0-9.]{1,40}',s) else 'unknown'
    host=getattr(browser,'_sani_verified',None)
    extra={'system_https':host} if isinstance(host,dict) else {}
    return dict(**extra,binary_sha256=identity, chromium=numeric(browser.version),
        playwright=numeric(version('playwright')), platform=sys.platform,
        proxy_env_present=any(os.environ.get(k) for k in
            ('HTTPS_PROXY','https_proxy','HTTP_PROXY','http_proxy','ALL_PROXY','all_proxy')),
        proxy_use='unknown', proxy_policy=getattr(browser,'_sani_policy','unattested'),
        mode='headless_fresh_context')


class Trace:
    """Bounded, positive allowlist. No headers, message, URL, payload or local address."""
    def __init__(self, host, tab, url):
        self.tab=tab
        self.url=url
        self.start=time.monotonic()
        self.main=None
        self.doc={}
        self.total=dict(request=0,response=0,requestfailed=0)
        self.host=host
        self.block=None
        self.partial=False

    def event(self,kind,obj):
        try:
            self.total[kind]+=1
            req=obj.request if kind=='response' else obj
            if kind=='response':
                from .research_policy import ACCESS_HTTP
                if obj.status in ACCESS_HTTP:self.block=obj.status
            if kind=='request' and req.is_navigation_request() and req.frame==self.tab.main_frame and req.url==self.url:
                if self.main is not None:self.partial=True
                self.main=req
            if req is not self.main:return
            self.doc[kind+'_ms']=int((time.monotonic()-self.start)*1000)
            if kind=='response':self.doc['status']=obj.status
            if kind=='requestfailed':
                self.doc['failure']=next((k for k in ERRORS if req.failure in (k,'net::'+k)),'other')
        except Exception:
            self.partial=True

    def finish(self):
        return dict(policy=POLICY,host=self.host,events=self.total,document=self.doc,
            restricted_status=self.block,incomplete=self.partial,
            window_ms=int((time.monotonic()-self.start)*1000),server_receipt_proven=False)


def validate(rule,tasks,provider):
    check=rule['transit']
    from .system_browser import CLICK_POLICIES
    require(type(check) is dict and ('public_ui' not in check or
            check['public_ui'] in CLICK_POLICIES and check.get('require_origin_tls') is True)
            and set(check)-{'require_origin_tls','public_ui'}=={'policy','first','fallback','host_sha256'}
            and ('require_origin_tls' not in check or
                 (check['require_origin_tls'] is True and check['fallback'] is None))
            and check['policy']==POLICY and provider=='bazaar'
            and not rule['ui_recovery'] and not rule['replan_expired']
            and not rule['host']['retained'] and not rule['rebuild']
            and isinstance(check['host_sha256'],str) and re.fullmatch('[a-f0-9]{64}',check['host_sha256']),
            'requires a pinned clean serial host with replay disabled')
    ids=[check['first']]
    if check['fallback'] is not None:ids.append(check['fallback'])
    require(len(set(ids))==len(ids) and tasks[0]['listing_id']==ids[0]
            and set(ids)<={t['listing_id'] for t in tasks if t['page_action']=='open'
                          and not t['session'] and not t.get('renewal')},
            'independent check must be a distinct authorized new open')


def contract(s,provider,rule,waiting,cohort_ids=None):
    check=rule['transit']
    ids={check['first'],check['fallback']}-{None}
    if check.get('public_ui'):
        route=s['plan'].get('delivery',{}).get('routes',{})
        denied=set(route.get('exclude',[]))
        attempted={r['task']['listing_id'] for r in s['receipts'] if r['task'].get('page_action')}
        require(route.get('mode') in ('system-ui','system','system-list','system-reviews') and check['host_sha256']==route['browser_sha256']
            and not waiting.get(provider) and not any(x['status']=='interrupted_unknown' for x in s['receipts']
                if x['task']['provider']==provider) and not any(x.get('route_gate',{}).get('halted') for x in s['receipts']
                if x['task']['provider']==provider),'unverified or unresolved route')
        cohort=cohort_ids
        require(type(cohort) is list and not (set(cohort)&(denied|attempted)),
                'public UI requires a fresh exact cohort')
    prior=waiting.get(provider)
    require(provider not in s['blocked_providers']+s['unavailable_providers']
            and not any(r['task'].get('page_action') and r['task']['listing_id'] in ids for r in s['receipts']),
            'previously attempted or restricted probe')
    if prior:
        # Once the independent check has failed it may not be chained to
        # an unbounded succession of further diagnostic openings.
        seen=False
        for row in s['receipts']:
            if row['attempt_id']==prior['attempt_id']:seen=True
            if seen and row['task'].get('provider')==provider:
                require(not row.get('route_gate',{}).get('halted'),'route already halted')
        require(not check['fallback'] and prior['task']['listing_id'] not in ids
                and not prior.get('route_gate',{}).get('halted'),
                'route stopped or no remaining diagnostic allowance')
    from .review_envelope import disclosure
    from copy import deepcopy
    public=disclosure(check.get('public_ui'))
    metadata={'public_metadata':deepcopy(public)} if public else {}
    return dict(**check,**metadata,prior_unknown=prior and prior['attempt_id'],provider=provider,
                health='unverified',mode='charged_first_open',max_unknown=2)


def gate(batch):
    return (batch['approval'].get('plan') or {}).get('public_review_scope',{}).get('route_gate')


def audit(s,b,stop):
    check=gate(b)
    if not check:return
    start=b['start_receipt']
    scope=b['approval']['plan']['public_review_scope']
    require(fp(check)==scope['route_check_sha256'] and check['policy']==POLICY,
            'changed route policy')
    rows=s['receipts']
    prior=None
    history=transitions(check,rows[start:stop])
    for r in rows[start:stop]:
        require(not prior or not prior['halted'],'activity after route stop')
        prior=next(history)
        require(prior==r.get('route_gate') and prior['reason']!='route_scope_mismatch',
                'unverified route transition')
    if b is s['research110']['batches'][-1] and s.get('inflight'):
        pending=(prior or state(s,b))
        task=s['inflight']['task']
        require(not pending['halted'] and (not pending['pending'] or
            (task['listing_id']==pending['pending'] and task['page_action']=='open')),
            'unauthorized diagnostic reservation')


def healthy(row,check):
    m=row.get('runtime',{})
    v=m.get('transport') or {}
    d=v.get('document',{})
    w=row.get('public_window') or {}
    return bool(row['status']=='ok' and row['task']['page_action']=='open' and m.get('dispatch_at')
        and not row.get('public_overflow') and not w.get('continuity_gap')
        and w.get('state') in ('more','expand','explicit_end')
        and (w['state']=='explicit_end' or w.get('control'))
        and v.get('policy')==POLICY and fp(v.get('host'))==check['host_sha256']
        and not v['incomplete'] and not v['restricted_status'] and d.get('status')==200
        and (not check.get('require_origin_tls') or (d.get('protocol') in ('TLS 1.2','TLS 1.3')
             and d.get('origin_sha256')==fp(row['task']['target_url'])))
        and 'failure' not in d and 0<=d.get('request_ms',-1)<=d.get('response_ms',-1)<=v['window_ms']
        and v['events']['request'] and v['events']['response'])


def state(s,b):
    check=gate(b)
    if not check:return None
    for result in transitions(check,s['receipts'][b['start_receipt']:]):pass
    return result


def transitions(check,rows):
    pending=check['first']
    cause=check['prior_unknown']
    unknown=int(bool(cause))
    verified=None
    fallback=check['fallback']
    reason=None
    def summary():
        return dict(pending=None if reason else pending,verified_by=verified,cause=cause,unknown=unknown,
                    halted=bool(reason),reason=reason,source='restricted' if reason=='source_access_restricted'
                    else 'observed_for_target_only' if verified else 'unknown')
    if not rows:yield summary()
    for r in rows:
        t=r['task']
        if t.get('listing_id')==fallback:fallback=None
        if reason or t['provider']!=check['provider'] or (pending and (
                t['listing_id']!=pending or t.get('page_action')!='open')):
            reason='route_scope_mismatch'
        elif r['status']=='blocked':
            reason='source_access_restricted'
        elif (check.get('public_metadata') and r['status']=='unavailable'
              and any(k.startswith('post_') for k in
                      (((r.get('runtime') or {}).get('transport') or {}).get('system_https') or {}).get('skipped',{}))):
            reason='store_list_contract_changed'
        elif r['status']=='interrupted_unknown':
            unknown+=1
            cause=r['attempt_id']
            verified=None
            failure=(r.get('observed_error') or ((r.get('runtime',{}).get('transport')
                     or {}).get('document',{}).get('failure')))
            if failure and failure.startswith(('ERR_CERT_','ERR_SSL_')):
                reason='route_tls_failed'
            elif failure in ('ERR_PROXY_CONNECTION_FAILED','ERR_TUNNEL_CONNECTION_FAILED',
                             'ERR_INTERNET_DISCONNECTED','ERR_NAME_NOT_RESOLVED'):
                reason='route_transport_failed'
            elif unknown>=2 or not fallback or not r.get('runtime',{}).get('dispatch_at'):
                reason='route_unknown_limit' if unknown>=2 else 'route_unverified'
            else:pending,fallback=fallback,None
        elif (check.get('require_origin_tls') and r['status']=='ok' and t['page_action']=='open'
              and not healthy(r,check)):
            reason='route_unverified'
        elif pending:
            if not healthy(r,check):reason='route_unverified'
            else:
                verified=r['attempt_id']
                pending=None
        yield summary()


def filter_tasks(s,b,pending):
    v=state(s,b)
    if not v:return None
    if v['halted']:return []
    if v['pending']:
        t=pending.get(v['pending'])
        return [t] if t and not t['session'] and t['page_action']=='open' else []
    return None

