"""Host-independent public capabilities, one-shot ports and receipt projection.
Only the resident supervisor injects a port. No dynamic import from input or DOM.
"""
from importlib.util import find_spec
from typing import Protocol
from urllib.parse import urlsplit
import time
from .models import fingerprint as fp, canonical_json
from .execution import require

VERSION='sani-host/1'
YES,NO,UNKNOWN='SUPPORTED','UNAVAILABLE','UNKNOWN'
OPS=('probe','open','observe','click','expand','resume','close')
NEEDED=('isolated','session','continuity','guard','deadline','receipt','tls')
MODES=('managed','playwright','http','text','handoff')

def inventory(browser=None):
    """Local facts only. Documentation, a value in a file or an import cannot prove TLS."""
    from . import secure_io
    usable=False
    if browser:
        from .readiness import locate
        usable=locate(browser)[1] is not None
    try:
        pw=find_spec('playwright') is not None
    except (ValueError, ImportError, OSError):
        pw=False
    routes={
      'http':dict(implementation=YES,operations=['discovery','profile','exploration'],tls=UNKNOWN),
      'handoff':dict(implementation=YES,host=UNKNOWN,operations=['open','more','expand'],tls=UNKNOWN),
      'managed':dict(implementation=UNKNOWN,operations=list(OPS),tls=UNKNOWN),
      'playwright':dict(implementation=NO if not pw or browser and not usable else YES if usable else UNKNOWN,
                        operations=list(OPS),tls=UNKNOWN,module=pw,executable_supplied=bool(browser)),
      'text':dict(implementation=YES,operations=['preview','offline_analysis'])}
    return dict(schema=VERSION,routes=routes,storage=secure_io.inventory(),network_calls=0,grants_authority=False,
                automatic_fallback=False,selected='text',reason='explicit host binding and exact plan required')

def readiness(kind,stage,signals):
    require(kind in MODES and stage in ('discovery','profile','exploration','review','preview'),'unknown route')
    keys=NEEDED if stage=='review' else ('guard','deadline','receipt','tls')
    require(type(signals) is dict and all(v in (YES,NO,UNKNOWN) for v in signals.values()),'invalid signal')
    if kind=='handoff' and stage=='review':
        from .handoff import SIGNALS
        values=[signals.get(k,UNKNOWN) for k in SIGNALS]
        return NO if NO in values else UNKNOWN if UNKNOWN in values else YES
    if stage=='preview':return YES if kind=='text' else NO
    if (kind in ('managed','playwright') if stage=='review' else kind=='http'):
        values=[signals.get(k,UNKNOWN) for k in keys]
        return NO if NO in values else UNKNOWN if UNKNOWN in values else YES
    return NO

class SessionPort(Protocol):
    """Trusted synchronous host interface. No token or selector is read from page text."""
    def probe(self,slots,queue):...
    def resume(self,task):...
    def observe(self,session,task):...
    def open(self,session,command,timeout_ms):...
    def click(self,session,command,timeout_ms):...
    def expand(self,session,command,timeout_ms):...
    def close(self,session):...

class PublicHTTP:
    """Inside execution.dispatch only. No review APIs, URL input, redirects or session crossover."""
    def open(self,record,url,content,payload):
        from . import execution,transport
        t=record['task']
        require(record['execution_kind']=='native_http' and not t.get('page_action')
                and t['stage'] in ('discovery','profile','exploration')
                and t['provider'] in ('bazaar','myket') and content=='html' and payload is None
                and execution.address(record['execution_permit']['run_id'],t)==(url,content,payload)
                and urlsplit(url).hostname=={'bazaar':'cafebazaar.ir','myket':'myket.ir'}[t['provider']],
                'outside approved public HTTP operation')
        result=transport.request_once(url,content,timeout=record['timeout_seconds'],allow_canonical_redirect=False)
        return result

def quarantine(result):
    from .transport import Result
    if result.http_status is None and result.reason in ('transport_error','transport_timeout'):
        return Result('unavailable',reason='unknown_send_quarantined',retryable=False,
                      transport_signal=getattr(result,'transport_signal',None))
    return result

def command(turn,g,sid):
    """Narrow control plane. The port never receives research text or authority to select a URL."""
    t=g['task']; action=t['page_action']
    require(action in ('open','more','expand') and g['max_tool_calls']==1 and
            turn.issued==fp(g) and turn.digest==g['campaign']['plan_sha256'] and
            not turn.closed and not turn.sent and not turn.late() and sid and
            ((action=='open' and not t.get('session')) or
             (action!='open' and t['session']==sid and t['prior_frame_sha256'])),
            'stale or foreign session')
    require('permit' in g or (t.get('target_url')=='about:blank' and 'schema_version' not in g),
            'typed authority required')
    if 'permit' in g:
        p=g['permit']
        require(fp(p)==g['permit_sha256'] and p['task_digest']==fp(t) and p['provider']==t['provider']
                and p['listing_id']==t['listing_id'] and p['stage']=='review','invalid dispatch binding')
    c=dict(schema=VERSION,action=action,source=t['provider'],subject=t['listing_id'],
           version=t.get('target_profile_version'),session=sid,url=t['target_url'],
           previous=t.get('prior_frame_sha256'),prior_receipt=t.get('prior_sha256'),
           control=None if action=='open' else t['visible_control'].copy(),probe=turn.probe,
           checkpoint=g['checkpoint_sha256'],plan=turn.digest,permit=g['permit_sha256'],
           task=t['id'],attempt=g.get('permit',{}).get('attempt_id'),
           grant_digest=turn.issued,deadline=g['campaign']['deadline'],
           budget={k:g[k] for k in ('max_tool_calls','max_seconds','max_wall_seconds',
                 'max_model_seconds','max_records','max_response_bytes','resource_limits') if k in g})
    return dict(c,command_sha256=fp(c))

def dispatch(port,turn,g,sid,timeout):
    c=command(turn,g,sid)
    operation={'open':port.open,'more':port.click,'expand':port.expand}[c['action']]
    def once():
        ms=timeout()
        require(ms>0 and not turn.late(),'expired at browser boundary')
        return operation(sid,c,ms)
    return turn.invoke(g,once)

def lookup(state,attempt):
    """Deterministic by attempt on a verified durable state. Never dispatch or mutate."""
    import re
    require(isinstance(attempt,str) and re.fullmatch('[0-9a-f]{64}',attempt),'bad attempt id')
    matches=[r for r in state['receipts'] if r['attempt_id']==attempt]
    pending=state.get('inflight')
    if not matches:
        require(pending and pending['attempt_id']==attempt,'unknown attempt')
        return dict(status='PENDING',attempt=attempt,grants_authority=False,replay=False)
    require(len(matches)==1,'duplicate receipt')
    row,=matches;t=row['task'];permit=row['execution_permit'];m=row.get('runtime') or {}
    require(permit['attempt_id']==attempt and permit['task_digest']==fp(t)
            and permit['provider']==t['provider'] and permit['stage']==t['stage']
            and row['budget_authority']['attempt_id']==attempt,'receipt binding mismatch')
    frame=((row.get('page_payload') or {}).get('frame') or {})
    doc=dict(schema=VERSION,attempt=attempt,source=t['provider'],listing=t.get('listing_id'),
          action=t.get('page_action',t['stage']),task=t['id'],version=t.get('target_profile_version'),
          plan=permit['approval'],batch=permit['batch'],route=permit['route_id'],
          kind=row['execution_kind'],probe=m.get('probe'),permit=fp(permit),quota=permit['quota_digest'],
          before=t.get('prior_frame_sha256'),prior_receipt=t.get('prior_sha256'),
          after=frame.get('sha256') or row.get('body_sha256'),
          session_digest=fp((row.get('page_payload') or {}).get('session') or t.get('session')) if t.get('page_action') else None,
          result=row.get('status'),reason=row.get('reason'),received=row.get('received_records'),
          resources=row.get('resource_used'),started=row.get('started_at'),dispatch=m.get('dispatch_at'),
          seconds=row.get('seconds'),charged_seconds=row.get('charged_seconds'),
          finished=row.get('finished_at'),receipt_sha256=fp(row),replay=False,grants_authority=False)
    if row.get('handoff'):
        doc['host_evidence']=row['handoff']['proof']
    return dict(doc,projection_sha256=fp(doc))

class LocalPort:
    """A local resident tab under the existing supervisor. Calls are dispatched by Turn."""
    def __init__(self,owner):self.owner=owner
    def probe(self,slots,queue):
        from .review_supervisor import capability
        return capability(self.owner.browser,self.owner.identity,slots,queue)
    def resume(self,t):
        sid=t['session']
        require(sid in self.owner.tabs and self.owner.tabs[sid][2]==t['listing_id'],'missing exact session')
        return sid
    def observe(self,sid,t):
        return self.owner.read(self.owner.tabs[sid][1],t)
    def open(self,sid,c,timeout_ms):
        tab=self.owner.tabs[sid][1]
        require(not self.owner.restricted and tab.url=='about:blank','not an empty context')
        return tab.goto(c['url'],wait_until='domcontentloaded',timeout=timeout_ms)
    def _press(self,sid,c,timeout_ms):
        from .review_supervisor import Restriction
        if self.owner.restricted:raise Restriction()
        require(self.owner.tabs[sid][1].url==c['url'],'subject changed')
        target=self.target
        self.target=None
        require(target is not None,'missing control')
        return target.click(timeout=timeout_ms)
    def click(self,sid,c,timeout_ms):
        require(c['control']['index'] is None,'wrong action')
        return self._press(sid,c,timeout_ms)
    def expand(self,sid,c,timeout_ms):
        require(type(c['control']['index']) is int and c['control']['index']>=0,'missing expansion index')
        return self._press(sid,c,timeout_ms)
    def close(self,sid):
        if sid in self.owner.tabs:self.owner.tabs.pop(sid)[0].close()
