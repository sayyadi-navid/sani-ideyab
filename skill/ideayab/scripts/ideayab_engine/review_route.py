"""One parent grant, mutually exclusive transports and a bounded TLS check.

For local Bazaar, require an attested HTTPS document inside the charged open.
An offline probe never proves connectivity. Explicit managed checks stay separate.
"""
from datetime import timedelta
import json
import re
import secrets
import time

from . import handoff, review_campaign as rc, review_transit as transit
from . import secure_io as io
from .execution import require
from .models import fingerprint as fp, canonical_json

VERSION = 'review-route/2'
CONTROL = dict(url=handoff.URL, method='GET', requests=1, seconds=15,
               wall_seconds=30, bytes=262144, redirects=0, retries=0)
PROTOCOLS = ('TLS 1.2', 'TLS 1.3')
IDENTITY = re.compile(r'[a-zA-Z0-9._-]{1,80}')


def policy(mode, host, slots, exclude=(), binding=None, *, prior_ui=None):
    require(type(exclude) in (tuple,list) and len(exclude)<=5000
            and all(isinstance(v,str) and len(v)<=300 and
                    re.fullmatch(r'(bazaar|myket):[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',v)
                    for v in exclude) and len(exclude)==len(set(exclude)),
            'use one store:package exclusion per quarantined product')
    require(mode in ('auto', 'local', 'handoff','system','system-ui','system-list','system-reviews','verified') and type(slots) is int and 1 <= slots <= 16,
            'invalid browser policy')
    require((host is None or isinstance(host, str) and IDENTITY.fullmatch(host))
            and (mode != 'handoff' or host) and (mode != 'local' or host is None),
            'provide a trusted host identity for handoff')
    extras={}
    if mode in ('system','system-ui','system-list','system-reviews','verified'):
        from .system_browser import WIRE,VERSION as TRANSPORT
        require(host is None and isinstance(binding,str) and re.fullmatch('[0-9a-f]{64}',binding),
                'verified local renderer required')
        extras=dict(browser_sha256=binding)
        if mode in ('system','system-ui','system-list','system-reviews'):
            extras.update(transport=TRANSPORT,wire_limits=dict(WIRE))
            if mode=='system-ui':
                from .system_browser import PUBLIC_UI
                extras['public_ui']=PUBLIC_UI
            if mode=='system-list':
                from .system_browser import PUBLIC_LIST
                extras['public_ui']=PUBLIC_LIST
            if mode=='system-reviews':
                from .review_envelope import RENDER, CURRENT, disclosure
                from copy import deepcopy
                ui=RENDER if prior_ui==RENDER else CURRENT
                extras.update(public_ui=ui, public_metadata=deepcopy(disclosure(ui)))
    else:
        require(binding is None,'unapproved binding')
    return dict(**extras,schema=VERSION, mode=mode, host=host, slots=slots, control=dict(CONTROL), exclude=sorted(exclude),
                independent_check='one_distinct_bazaar_open', retry=False,
                bazaar_transport=('charged_origin' if not host and not extras else 'separate_control'),
                store_scope='current_reviewed_queue', cross_route_after_dispatch=False)


def origin(route,store):
    return bool(store=='bazaar' and route and route.get('bazaar_transport')=='charged_origin'
                and not route.get('host') and route['mode'] in ('auto','local'))


def available(spec, store, route=None):
    if origin(route,store):
        require(spec['requests']>=2,'reserve one open and a continuation')
        return dict(spec)
    # Never increase an operator-specified cap to pay for a diagnostic.
    left = {k: v - CONTROL.get(k, 0) for k, v in spec.items()}
    require(left['requests'] >= (2 if store == 'bazaar' else 1)
            and left['seconds'] >= 1 and left['wall_seconds'] >= left['seconds']
            and left['bytes'] > 0, 'allow a TLS check and usable review capacity')
    return left


def estimate(spec, store, tasks=None, history=(), profiles=None, route=None):
    cap = available(spec, store, route)
    actual = tasks is not None
    n = len(tasks) if actual else profiles
    units = 2 if store == 'bazaar' else 1
    minimum = sum(1 + int(t['page_action']=='open' and store=='bazaar') for t in tasks) if actual else n * units
    forecast = rc.forecast(history, tasks, store) if actual else None
    from .review_depth import scenarios
    ranges=scenarios(cap,store,n,[t.get('offset',0) for t in (tasks or [])],history)
    return dict(basis='eligible_queue' if actual else 'if_every_candidate_needs_a_fresh_tab',
                candidates=n, minimum_store_actions=minimum, diagnostic_actions=int(bool(n) and not origin(route,store)),
                tls_check='charged_origin' if origin(route,store) else 'separate_control',
                available_after_probe=cap, shortfall=max(0, minimum-cap['requests']),
                whole_first_pass_fits_count=minimum<=cap['requests'],
                possible_fresh_pairs=cap['requests']//units, depth='unknown',
                end_guaranteed=False, cost_by_operation=forecast, depth_scenarios=ranges, automatic_increase=False)


def excluded(s, queue, store):
    blocked=set(s['plan']['delivery']['routes']['exclude'])
    return [r['listing_id'] for r in queue['rows'] if r['store']==store and
            store+':'+r['package'] in blocked]


def tasks_for(s, queue, store):
    from .public_walk import scheduled
    # Match the order of the verified proposal, including direct/substitute rotation.
    ready = {r['listing_id'] for r in queue['rows']
             if r['store']==store and r['status']=='awaiting_approval'}
    ready.difference_update(excluded(s, queue, store))
    return [t for t in scheduled(s, queue['source']) if t['provider']==store
            and t['listing_id'] in ready and t['page_action']=='open' and not t.get('session')]


def permitted(s, store):
    """Only independent, explicitly budgeted stores can advance after a closed incident."""
    from .research_policy import source_wait
    if source_wait(s,store,s.get('elapsed_seconds',0)):return False
    ok = {'approved_tranche_finished','host_tranche_finished'}
    if s['stop_reason'] not in ok:
        if s['stop_reason'] not in {'interrupted_unknown','source_access_restricted',
                'route_unknown_limit','route_unverified','route_tls_failed',
                'independent_check_unavailable','route_transport_failed'}:
            return False
        if not s['receipts'] or not s['receipts'][-1]['task'].get('page_action'):
            return False
        if s['receipts'][-1]['task']['provider']==store:
            return False
    return (s['status']=='awaiting_user' and not s['inflight'] and not s['selection']
            and store not in s['blocked_providers']+s['unavailable_providers']
            and not any(r['status']=='interrupted_unknown' and
                        (r['task']['provider']==store or not r['task'].get('page_action'))
                        for r in s['receipts'])
            and not any(store in b['approval']['plan']['selection']['providers']
                        for b in s['research110']['batches'][1:]))


def select(route, managed=False):
    if managed:
        require(route['mode'] in ('auto','handoff') and route['host'], 'unapproved handoff host')
        return 'handoff'
    require(route['mode']!='handoff','managed host proof required')
    return 'local'


def _paths(root, parent, store):
    key = fp([VERSION, parent, store])
    return tuple(root/('tls-'+key+'-'+s+'.json') for s in ('reserved','receipt'))


RENEWAL = 'sealed-control-amendment/1'


def amendment_paths(root,parent,store):
    return _paths(root,fp([RENEWAL,parent]),store)


def amendment(parent, queue, store, ids, previous):
    """A separately approved non-store check, paid for from the same reserve.
    Only a completed, verified response with a local navigation guard failure
    is eligible. Never replay an unknown send, blocked response or store call.
    """
    from .system_browser import summary_valid
    d=parent['delivery']
    route=d['routes']
    t=previous['ticket']
    m=previous['measurement']
    wire=m['system_https']
    doc=wire['document']
    at=rc.instant(t['issued'])
    end=rc.instant(t['deadline'])
    require(route['mode'] in ('system','system-ui','system-list','system-reviews') and store=='bazaar' and ids
            and 'amendment' not in t and t['schema']==VERSION
            and t['control']==CONTROL and t['provider']=='local' and t['host'] is None
            and t['parent']==parent['approval_sha256'] and t['queue']==queue
            and t['store']==store and t['scope']==ids and previous['host_sha256']==route['browser_sha256']
            and rc.instant(d['issued_at'])<=at<=rc.instant(previous['checked'])<end<rc.instant(d['expires_at'])
            and end-at==timedelta(seconds=CONTROL['wall_seconds'])
            and m['status']=='HOLD' and m['reason']==wire['error']=='unapproved_navigation'
            and m['store_health']=='UNKNOWN' and m['store_requests']==0 and m['replay'] is False
            and m['requests']==1 and 0<=m['elapsed_ms']<=CONTROL['seconds']*1000
            and summary_valid(wire,'check') and wire['calls']==1
            and wire['denied'] is None and wire['tls_verify_code'] is None
            and 0<wire['body_bytes']<=CONTROL['bytes'] and m['response_bytes']==wire['body_bytes']
            and doc and doc['origin_sha256']==fp(CONTROL['url']) and doc['protocol'] in PROTOCOLS
            and re.fullmatch('[a-f0-9]{64}',doc['document_sha256']),
            'no eligible completed local control')
    left=available(d['reviews'][store],store,route)
    return dict(schema=RENEWAL, parent=t['parent'], previous_sha256=fp(previous),
                scope=ids,queue=queue,store=store,expires_at=d['expires_at'],
                host_sha256=route['browser_sha256'],control=CONTROL,wire_limits=route['wire_limits'],
                remaining=available(left,store,route),automatic_retry=False)


def amendment_for(root,parent,queue,store,ids):
    a,b=_paths(root,parent['approval_sha256'],store)
    prior=json.loads(io.read_bytes(b,65536))
    require(json.loads(io.read_bytes(a,65536))==prior['ticket']
            and not any(p.exists() for p in amendment_paths(root,parent['approval_sha256'],store)),
            'absent or exhausted control amendment')
    plan=amendment(parent,queue,store,ids,prior)
    return dict(plan=plan,approval_sha256=fp(plan),previous=prior)


def verify_amendment(proof,parent,queue,store,ids):
    obj=proof.get('ticket',{}).get('amendment') if proof else None
    if obj is None:
        return None
    plan=amendment(parent,queue,store,ids,obj['previous'])
    require(obj['approval_sha256']==fp(plan) and obj['plan']==plan and
            rc.instant(obj['previous']['checked'])<=rc.instant(proof['ticket']['issued']),
            'control amendment drift')
    return plan['remaining']


def issue(root, parent, queue, store, ids, kind, renewal=None):
    d = parent['delivery']
    route = d['routes']
    select(route, kind=='handoff')
    start = rc.utc()
    deadline = start+timedelta(seconds=CONTROL['wall_seconds'])
    require(not origin(route,store) and store in d['reviews'] and ids and rc.instant(d['issued_at'])<=start
            and deadline < rc.instant(d['expires_at']), 'no time for secure preflight')
    ticket = dict(schema=VERSION, parent=parent['approval_sha256'], queue=queue, store=store,
                  provider=kind, host=route['host'] if kind=='handoff' else None,
                  scope=ids, nonce=secrets.token_hex(16), issued=start.isoformat(),
                  deadline=deadline.isoformat(), control=CONTROL)
    if renewal is not None:
        obj=amendment_for(root,parent,queue,store,ids)
        require(kind=='local' and renewal==obj['approval_sha256'],'explicit new control authorization required')
        ticket['amendment']=obj
        path,_=amendment_paths(root,ticket['parent'],store)
    else:
        path,_=_paths(root,ticket['parent'],store)
    # Exclusive durable creation precedes any I/O. A lost result cannot be reissued.
    require(not path.exists(),'route control already reserved; use the existing receipt or pause')
    io.publish(path, canonical_json(ticket).encode())
    return ticket


def one_document(ctx, page, until, issued, rejected):
    """Gate every Chromium request, including redirects, before transmission.

    A Playwright route alone can miss the second leg of a redirect. The
    isolated diagnostic has no script, service worker, popup or proxy fallback.
    No headers, query strings or page data are persisted.
    """
    gate=ctx.new_cdp_session(page)
    frame=gate.send('Page.getFrameTree')['frameTree']['frame']['id']

    def paused(event):
        req=event['request']
        key={'requestId':event['requestId']}
        navigation=event.get('resourceType')=='Document'
        if (navigation and not issued and not rejected and not event.get('redirectedRequestId')
                and event.get('frameId')==frame and req.get('method')=='GET'
                and req.get('url')==CONTROL['url'] and time.monotonic()<until):
            issued.append(True)
            gate.send('Fetch.continueRequest',key)
        else:
            if navigation and (event.get('frameId') in (None,frame) or event.get('redirectedRequestId')):
                rejected.append(True)
            gate.send('Fetch.failRequest',dict(key,errorReason='BlockedByClient'))

    gate.on('Fetch.requestPaused',paused)
    gate.send('Fetch.enable',{'patterns':[{'urlPattern':'*','requestStage':'Request'}]})
    return gate


def tls_check(host, timeout=15):
    """One document in this browser, no other requests, redirects, JS or downloads."""
    if getattr(host.browser,'_sani_verified',None) and isinstance(host.browser._sani_verified,dict):
        from .system_browser import control
        return control(host,min(timeout,CONTROL['seconds']))
    before = time.monotonic()
    ctx = None
    issued = []
    rejected = []
    result = dict(status='HOLD', reason='browser_unavailable', protocol=None,
                  http=None, response_bytes=None, store_health='UNKNOWN', replay=False)
    try:
        ctx = host.browser.new_context(service_workers='block', accept_downloads=False,
                                       java_script_enabled=False)
        page = ctx.new_page()

        one_document(ctx,page,before+timeout,issued,rejected)
        left = int(1000*(timeout-(time.monotonic()-before)))
        require(0 < left <= 1000*CONTROL['seconds'],'TLS budget expired')
        doc = page.goto(CONTROL['url'], wait_until='domcontentloaded', timeout=left)
        result['http'] = doc.status if doc else None
        if not doc or doc.status!=200 or doc.url!=CONTROL['url'] or page.url!=doc.url or rejected:
            result['reason']='restricted' if doc and doc.status in (401,403,429) else 'unexpected_document'
        else:
            proto=(doc.security_details() or {}).get('protocol')
            size=doc.request.sizes()['responseBodySize']
            result['response_bytes']=size
            if (len(issued)==1 and not rejected and proto in PROTOCOLS and 0<size<=CONTROL['bytes']
                    and 'Accordion Example' in page.title() and len(ctx.pages)==1):
                result.update(status='PASS',reason='verified_https_document',protocol=proto)
            else:
                result['reason']='unverified_https_document'
    except Exception as exc:
        result.update(status='HOLD',reason='unexpected_document' if rejected else transit.browser_error(exc))
    finally:
        if ctx is not None:
            try:
                ctx.close()
            except Exception:
                result.update(status='HOLD',reason='context_close_failed')
    elapsed = time.monotonic()-before
    if rejected:
        result.update(status='HOLD',reason='unexpected_document')
    if elapsed > timeout:
        result.update(status='HOLD',reason='timeout')
    return dict(result,requests=len(issued),elapsed_ms=round(elapsed*1000),store_requests=0)


def finish(root, ticket, measurement, identity, probe_sha256=None):
    paths=amendment_paths if 'amendment' in ticket else _paths
    path,dest=paths(root,ticket['parent'],ticket['store'])
    require(json.loads(io.read_bytes(path,65536))==ticket,'invalid route reservation')
    now = rc.utc()
    if not rc.instant(ticket['issued'])<=now<rc.instant(ticket['deadline']):
        measurement=dict(measurement,status='HOLD',reason='expired_control')
    v = dict(ticket=ticket, measurement=measurement, host_sha256=identity, checked=now.isoformat(),
             probe_sha256=probe_sha256)
    io.publish(dest,canonical_json(v).encode())
    return v


def validate_proof(proof, parent, queue, store, ids, kind, fresh=False):
    d=parent['delivery']
    if origin(d['routes'],store):
        when=rc.instant(proof['checked'])
        bind=dict(schema=VERSION,kind='charged_origin',parent=parent['approval_sha256'],
                  queue=queue,store=store,scope=ids,host_sha256=proof['host_sha256'],
                  probe_sha256=proof['probe_sha256'],checked=proof['checked'],
                  measurement=dict(status='PENDING',requests=0,store_health='UNKNOWN'))
        require(kind=='local' and ids and proof==bind and store in d['reviews']
                and all(re.fullmatch('[0-9a-f]{64}',bind[k]) for k in ('host_sha256','probe_sha256'))
                and rc.instant(d['issued_at'])<=when<rc.instant(d['expires_at']),
                'wrong origin precondition')
        if fresh:
            require(0<=(rc.utc()-when).total_seconds()<=120,'expired offline browser check')
        return
    verify_amendment(proof,parent,queue,store,ids)
    t=proof['ticket']
    m=proof['measurement']
    route=d['routes']
    select(route,kind=='handoff')
    if route.get('browser_sha256'):
        require(kind=='local' and proof['host_sha256']==route['browser_sha256'],'changed renderer')
    if route['mode'] in ('system','system-ui','system-list','system-reviews'):
        from .system_browser import check_proof
        check_proof(m,CONTROL)
    else:
        require('system_https' not in m,'unapproved transport')
    start=rc.instant(t['issued'])
    expiry=rc.instant(t['deadline'])
    when=rc.instant(proof['checked'])
    require(t['schema']==VERSION and t['parent']==parent['approval_sha256']
            and t['queue']==queue and t['provider']==kind and t['store']==store
            and t['control']==CONTROL and t['scope']==ids and re.fullmatch(r'[0-9a-f]{32}',t['nonce'])
            and t['host']==(route['host'] if kind=='handoff' else None)
            and rc.instant(d['issued_at'])<=start<=when<expiry<rc.instant(d['expires_at'])
            and expiry-start==timedelta(seconds=CONTROL['wall_seconds'])
            and re.fullmatch('[0-9a-f]{64}',proof['host_sha256'])
            and m['status']=='PASS' and m['reason']=='verified_https_document'
            and type(m['http']) is int and m['http']==200 and m['protocol'] in PROTOCOLS
            and type(m['requests']) is int and type(m['store_requests']) is int
            and m['requests']==1 and m['store_requests']==0
            and type(m['elapsed_ms']) is int and 0<=m['elapsed_ms']<=CONTROL['seconds']*1000
            and type(m['response_bytes']) is int and 0<m['response_bytes']<=CONTROL['bytes']
            and m['store_health']=='UNKNOWN' and m['replay'] is False,
            'unverified browser route')
    if fresh:
        require(0 <= (rc.utc()-when).total_seconds() <= 120,'expired route health')


def local_proof(host, root, parent, queue, store, ids, probe, renewal=None):
    info=transit.host_info(host.browser,host.identity)
    if origin(parent['delivery']['routes'],store):
        # This is only a binding. Dispatch and the one-use reservation belong to
        # the ledger, the TLS result to the actual response in that same tab.
        require(not any(p.exists() for p in _paths(root,parent['approval_sha256'],store)),
                'existing control cannot be substituted')
        return dict(schema=VERSION,kind='charged_origin',parent=parent['approval_sha256'],
                    queue=queue,store=store,scope=ids,host_sha256=fp(info),
                    probe_sha256=probe['probe_sha256'],checked=rc.utc().isoformat(),
                    measurement=dict(status='PENDING',requests=0,store_health='UNKNOWN'))
    pin=parent['delivery']['routes'].get('browser_sha256')
    require(not pin or fp(info)==pin,'browser or network binding changed')
    t=issue(root,parent,queue,store,ids,'local',renewal)
    return finish(root,t,tls_check(host),fp(info),probe['probe_sha256'])


def handoff_proof(root, parent, queue, store, ids, report):
    path,_=_paths(root,parent['approval_sha256'],store)
    t=json.loads(io.read_bytes(path,65536))
    h=report['capability']
    m=report['measurement']
    require(t['provider']=='handoff' and t['queue']==queue and t['scope']==ids
            and report['ticket_sha256']==fp(t) and t['host']==h['host']
            and set(h)=={'schema','host','queue','signals','sessions','checked','proof'}
            and h['queue']==queue and set(h['sessions'])==set(ids)
            and h['proof']==fp([fp(t),h['host'],h['checked'],h['sessions'],h['signals'],m])
            and rc.instant(t['issued'])<=rc.instant(h['checked'])<=rc.utc()
            and set(m)=={'status','reason','protocol','http','response_bytes','store_health',
                         'replay','requests','elapsed_ms','store_requests'}
            and m['reason']=='verified_https_document','unverified managed host observation')
    proof=finish(root,t,m,fp(h))
    validate_proof(proof,parent,queue,store,ids,'handoff',fresh=True)
    return proof,h


def choose(route, capabilities, queue, slots):
    """Select before reserving, from explicit, current, local host signals only."""
    from . import portable
    if route['mode'] in ('local','verified','system','system-ui','system-list','system-reviews'):
        return 'local'
    if capabilities and route['host']:
        now=rc.utc()
        if (capabilities.get('host')==route['host'] and capabilities.get('queue')==queue
            and set(capabilities.get('signals',{}))==set(handoff.SIGNALS)
            and all(v==portable.YES for v in capabilities['signals'].values())
            and type(capabilities.get('slots')) is int and capabilities['slots']>=slots
            and 0 <= (now-rc.instant(capabilities['checked'])).total_seconds() <= 120
            and portable.readiness('handoff','review',capabilities.get('signals',{}))==portable.YES):
            return 'handoff'
    return 'local' if route['mode']=='auto' else 'hold'


def report_status(root, receipt):
    """Non-authoritative projection. Include spent but unresolved diagnostic slots."""
    stores=(receipt.get('delivery_policy') or {}).get('reviews',{})
    history=receipt['receipts']
    if not stores or not history:
        return {}
    parent=history[0].get('budget_authority',{}).get('approval_sha256')
    if not parent:
        return {}
    out={}
    for store in stores:
        a,b=_paths(root,parent,store)
        extra,successor=amendment_paths(root,parent,store)
        spent=int(a.exists())+int(extra.exists())
        original=None
        if extra.exists():
            try:
                original=json.loads(io.read_bytes(b,65536))
            except (OSError,ValueError):
                original=None
            a,b=extra,successor
        probe='not_run'
        measured=None
        timed=None
        if a.exists():
            probe='unresolved'
            if b.exists():
                try:
                    record=json.loads(io.read_bytes(b,65536))
                    if extra.exists():
                        require(original and record['ticket']['amendment']['previous']==original,
                                'changed control lineage')
                    if record['ticket']==json.loads(io.read_bytes(a,65536)):
                        x=record['measurement']
                        if (type(x.get('requests')) is int and x['requests'] in (0,1)
                                and x.get('store_requests')==0):
                            measured=x['requests']+(original['measurement']['requests'] if original else 0)
                        if type(x.get('elapsed_ms')) is int and x['elapsed_ms']>=0:
                            timed=x['elapsed_ms']+(original['measurement']['elapsed_ms'] if original else 0)
                        if x['reason']=='verified_https_document' and x['status']=='PASS':
                            t=record['ticket']
                            validate_proof(record,dict(delivery=receipt['delivery_policy'],approval_sha256=parent),
                                           t['queue'],store,t['scope'],t['provider'])
                            probe='pass'
                        elif x['reason'] in transit.ERRORS:
                            probe=x['reason']
                        else:
                            probe='hold'
                except (KeyError,ValueError,TypeError):
                    probe='unverified'
        rows=[r for r in history if r['task']['provider']==store]
        roots=[r for r in rows if r['task']['stage']=='profile' and r.get('public_window')]
        from .system_browser import OBSERVE, TYPED
        def transfer(r):
            return (((r.get('runtime') or {}).get('transport') or {}).get('system_https') or {})
        actions=[r for r in rows if r['task'].get('page_action')]
        steps=[r for r in actions if transfer(r).get('public_ui')!=OBSERVE]
        unknown=sum(r['status']=='interrupted_unknown' for r in steps)
        excluded=set((receipt['delivery_policy'].get('routes') or {}).get('exclude',[]))
        held=[r['task']['listing_id'] for r in roots if store+':'+r['task']['package'] in excluded]
        ended={r['task']['listing_id'] for r in steps if r['status']=='ok'
               and (r.get('public_window') or {}).get('state')=='explicit_end'
               and not r['public_window'].get('continuity_gap') and not r.get('public_overflow')
               and r['task']['page_action'] in ('more','expand')}
        restricted=store in receipt.get('blocked_providers',[])
        first_error=next((r.get('observed_error') or
            ((r.get('runtime') or {}).get('transport') or {}).get('document',{}).get('failure')
            for r in steps if r['status']!='ok'),None)
        origin_check=origin(receipt['delivery_policy'].get('routes'),store)
        if origin_check and steps:
            first=((steps[0].get('runtime') or {}).get('transport') or {}).get('document',{})
            probe=('pass' if first.get('protocol') in PROTOCOLS and first.get('status')==200 else
                   first_error if first_error in transit.ERRORS else 'unverified')
        status=('restricted' if restricted else 'unresolved' if unknown else
                'observed' if any(r['status']=='ok' for r in steps) else
                'probe_hold' if probe not in ('not_run','pass') else
                'no_verified_next' if not any(r['public_window'].get('control') for r in roots) else 'pending')
        windows=[((r.get('runtime') or {}).get('transport') or {}).get('system_https') or {}
                 for r in steps if r['task']['page_action'] in ('more','expand') and r['status']!='ok']
        filtered=sum(1 for win in windows if win.get('calls')==0 and
                     any(k=='method' or k.startswith('post_') for k in win.get('skipped',{})))
        out[store]=dict(tls=probe,route=status,filtered_before_send=filtered,
            path='charged_origin' if origin_check else 'separate_control',
            error=first_error if first_error in transit.ERRORS else None,
            failed=sum(r['status']!='ok' for r in steps),
            opens=sum(r['task']['page_action']=='open' for r in steps),
            expands=sum(r['task']['page_action']=='expand' and r['status']=='ok' for r in steps),requests=len(steps),unresolved=unknown,
            control_reserved=spent,control_requests=measured,control_elapsed_ms=timed,
            successful_continuations=sum(r['task']['page_action']=='more' and r['status']=='ok' for r in steps),
            explicit_ends=len(ended),profiles=len(roots),excluded=held,
            missing=sum(r['public_window']['state']=='section_missing' for r in roots),
            no_control=sum(r['public_window']['state']=='no_public_next_observed' for r in roots),
            mode=(receipt['delivery_policy'].get('routes') or {}).get('mode'),
            new_texts=sum((r.get('public_window') or {}).get('last_added',0) for r in steps
                          if r['status']=='ok' and not r.get('public_overflow')),
            attempted_continuations=sum(r['task']['page_action']=='more' and bool(r.get('tool_calls_reported')) for r in steps),
            network_reads=sum((((r.get('runtime') or {}).get('transport') or {}).get('system_https') or {}).get('calls',0)
                              for r in steps) if receipt['delivery_policy'].get('routes',{}).get('mode') in ('system','system-ui','system-list','system-reviews') else None,
            complete_claim=False)
        from .review_depth import summarize
        detail=summarize(rows,store,receipt['delivery_policy'].get('resume'))
        out[store].update(depth=detail,explicit_ends=detail['ends'])
        traffic=[transfer(r) for r in actions if r['task']['page_action'] in ('more','expand')]
        reads=[w['list_read'] for w in traffic if w.get('public_ui') in TYPED and w.get('list_read')]
        measured=sum(w.get('public_ui')==OBSERVE for w in traffic)
        if reads or measured:
            from .review_candidates import pending_rows
            out[store].update(response_candidates=len(pending_rows(steps)),
                returned_items=sum(w.get('render',{}).get('collection_items',0) for w in traffic),
                diagnostic_clicks=measured,
                diagnostic_actions=len(actions)-len(steps),
                diagnostic_wire_reads=sum(transfer(r).get('calls',0) for r in actions
                                          if transfer(r).get('public_ui')==OBSERVE),
                delivered_lists=sum(int(w.get('render',{}).get('delivered',False)) for w in traffic),
                list_ui_errors=sum((r.get('runtime') or {}).get('outcome')=='ui_error'
                    and transfer(r).get('list_read',{}).get('accepted',False) for r in steps),
                list_preflights=sum(int(w['options_sent']) for w in reads),
                list_posts=sum(int(w['post_sent']) for w in reads),
                list_responses=sum(int(w['accepted']) for w in reads))
    return out
