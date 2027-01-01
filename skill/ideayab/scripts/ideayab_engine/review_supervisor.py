"""An optional, resident, serial visible-browser host. Importing this module is offline.

The only interfaces used are the injected browser's native public page and the
existing single-writer ledger. No remote debug port, arbitrary page scripts,
URL input, account, cookie store, or alternate fetch path is accepted.
"""
import hashlib
import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from . import portable
from . import review_runtime as rt, review_campaign as rc, public_frame as frame
from . import research110 as eng, staged_budget as sb, secure_io
from .execution import require
from .models import fingerprint as fp

BLOCK = re.compile(r'captcha|verify you are human|too many requests|access denied|تعداد درخواست.{0,24}زیاد|من ربات نیستم',re.I)
READER = r'''market=>{
    const bz=market==='bazaar', main=document.querySelector('main')
    const sel=bz?'section#reviews[aria-labelledby="app-reviews-heading"]':'.user-review-wrapper'
    if(!main||!['myket','bazaar'].includes(market)||document.querySelectorAll('main').length!==1||
       main.querySelectorAll(sel).length!==1||main.querySelectorAll('h1').length!==1||
       /captcha|verify you are human|too many requests|access denied|من ربات نیستم/i.test(document.body.innerText))throw Error('stop: invalid or restricted page')
    const g=main.querySelector(sel)
    const reviewObject=e=>bz||!e.closest('.review-summary-wrapper')
    const arts=Array.from(g.querySelectorAll(bz?'article':'.comment-wrapper>.comment-box')).filter(reviewObject)
    const visible=x=>!!(x.clientHeight&&x.clientWidth)
    const rows=arts.map(a=>{
      const p=a.querySelector(':scope>p')
      if(!p||!visible(p)||a.querySelectorAll(':scope>p').length!==1||
         bz&&(!a.className.endsWith('__review')||!a.parentElement.className.endsWith('__reviewList'))||
         a.closest('aside,footer,template,nav,[hidden],[aria-hidden=true]')||
         a.querySelector('iframe,script,aside,a,p button,p summary')||
         a.querySelector('[data-package],[data-app-id],[data-product],[data-advertiser],[data-promotion],[data-review-for],[data-store]')||
         p.innerText.trim()!==p.textContent.trim())throw Error('unattested article')
      for(let n=a;n&&n!==main;n=n.parentElement){
        if(n.getAttribute('aria-busy')==='true'||n.matches('[data-package],[data-review-for],[data-promotion],[data-advertiser],[data-app-id],[data-product],[data-store]'))throw Error('unresolved article ancestry')
      }
      const m=a.querySelector(':scope>div[class$="__reviewMetadata"]')
      const rating=m?.querySelector('[role="img"],.rhyme-star-rating[aria-label]')?.getAttribute('aria-label')?.trim()
        .replace(/[۰-۹]/g,c=>'۰۱۲۳۴۵۶۷۸۹'.indexOf(c))
      const star=bz?Number(rating?.match(/(?:^|\s)([1-5])\s+(?:of|از)\s+5(?:\s+ستاره)?$/)?.[1]):
                    a.querySelector('.rating-stars')?.innerText.match(/★/g)?.length
      const date=bz?m?.querySelector(':scope>span:not(.rhyme-star-rating):not([role="img"])')?.innerText:a.querySelector('.date')?.innerText
      const clipped=p.scrollHeight>p.clientHeight+1||p.scrollWidth>p.clientWidth+1||p.getAttribute('data-truncated')==='true'||
                    /(?:^|\s)(?:excerpt|truncated|preview|short-text)(?:\s|$)/.test(p.className)
      return [p.innerText.trim(),star||null,date||null,a.getAttribute('data-app-version'),a.getAttribute('data-review-id'),clipped]
    })
    // Review prose can quote the service. Attribute each matching phrase
    // after validating the rows. No page is rewritten and all source-level
    // restriction checks stay in effect, including the independent guard.
    const errors=x=>(x.innerText.match(/خطا در دریافت/g)||[]).length
    const total=errors(document.body)
    if(total){
      let explained=0
      for(const a of arts){
        const p=a.querySelector(':scope>p')
        if(!p.childElementCount && !p.closest('[role="alert"],[role="status"],[aria-live],[role="button"],button'))
          explained+=errors(p)
      }
      for(const a of g.querySelectorAll('[role="alert"]')){
        if(!visible(a)||a.closest('article,.comment-box')||a.querySelector('[role="alert"],article,.comment-box'))continue
        explained+=errors(a)
      }
      if(explained!==total)throw Error('unattributed error')
    }
    const buttons=Array.from(g.querySelectorAll('button,a,[role="button"],summary,input')).filter(reviewObject).filter(visible).map(b=>{
      const owner=b.closest('article,.comment-box')
      if(owner&&arts.indexOf(owner)<0)throw Error('other context')
      return [b.tagName,b.innerText.trim(),b.getAttribute('aria-label'),owner?arts.indexOf(owner):null,
        !!(b.disabled||b.getAttribute('aria-disabled')==='true'||b.getAttribute('aria-busy')==='true')]
    })
    const headings=Array.from(main.querySelectorAll('h1,h2,h3,h4,[role="heading"]'))
    const idx=headings.findIndex(h=>h.closest('#reviews'))
    const after=bz?(idx>=0?headings[idx+1]?.innerText:null):g.nextElementSibling?.innerText.split('\n')[0]
    const title=main.querySelector('h1')
    // Prefer the version linked to this product heading. Presentation may
    // place price badges on that same line or in a separate flex box.
    const tags=bz?title.parentElement.querySelectorAll(':scope > [class$="__tags"] > a[href="#app-changelog"]'):[]
    if(tags.length>1 || tags.length && (
         !tags[0].getClientRects().length || tags[0].closest('[hidden],[aria-hidden=true],article,aside')
         || tags[0].innerText.trim()!==tags[0].textContent.trim()
         || !tags[0].innerText.trim().startsWith('نسخه ')))throw Error('ambiguous version')
    const version=tags.length?tags[0].innerText.trim():main.innerText.match(bz?/نسخه[^\n]+/:/نسخه [۰-۹.]+/)?.[0]
    return [title.innerText,version,
      g.querySelector(bz?'#app-reviews-heading':'.rating-title').innerText.trim(),after,buttons,rows,
      g.querySelectorAll('[aria-busy="true"],[role="alert"],progress').length,
      Array.from(g.querySelectorAll('[role="status"]')).filter(reviewObject).map(s=>s.innerText)]
  }'''
BAZAAR = 'main section#reviews[aria-labelledby="app-reviews-heading"]'
MYKET = 'main .user-review-wrapper'


def browser_route(env):
    """Only host configuration. Never use a plan, URL, input document or page as proxy authority."""
    import ipaddress
    from urllib.parse import urlsplit
    error='Unsupported or ambiguous host proxy policy. Stop and use text preview.'
    def setting(name):
        values={env[key] for key in (name,name.upper()) if key in env}
        require(len(values)<=1,error)
        return next(iter(values),None)
    https=setting('https_proxy')
    http=setting('http_proxy')
    catchall=setting('all_proxy')
    exceptions=setting('no_proxy')
    if all(x is None for x in (https,http,catchall)):
        return 'host_default',{}
    # A global Playwright proxy must not silently replace a different HTTP policy.
    require(http is None or http==https,error)
    value=https if https is not None else catchall
    require(bool(value) and value.isascii() and not re.search(r'[\s\x00-\x1f\x7f@?#%\\]',value),error)
    try:
        parsed=urlsplit(value)
        host=parsed.hostname
        port=parsed.port
    except ValueError:
        raise ValueError(error) from None
    require(parsed.scheme in ('http','https') and bool(host) and parsed.path in ('','/')
            and not parsed.netloc.endswith(':') and port!=0,error)
    if ':' in host:
        try:host='['+str(ipaddress.IPv6Address(host))+']'
        except ValueError:raise ValueError(error) from None
    else:
        require(len(host)<=253 and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',x)
                for x in host.split('.')),error)
    server=parsed.scheme+'://'+host+(':'+str(port) if port else '')
    require(value.rstrip('/').lower()==server and not value.endswith('//'),error)
    proxy={'server':server}
    if exceptions:
        # Forward only the exact host-supplied local exclusions. No wildcard or public exception.
        terms=[]
        for item in exceptions.split(','):
            item=item.strip()
            if item.lower()!='localhost':
                try:net=ipaddress.ip_network(item.strip('[]'))
                except ValueError:raise ValueError(error) from None
                require(net.is_private and not net.is_multicast and not net.is_unspecified
                        and item in (str(net),str(net.network_address),'['+str(net.network_address)+']'),error)
            terms.append(item)
        proxy['bypass']=','.join(terms)
    return ('https_env' if https is not None else 'all_env_http'),{'proxy':proxy}


def route_pin(env,mode,options):
    """Pin exact endpoints except for the paired host-managed loopback listeners."""
    import ipaddress
    from urllib.parse import urlsplit
    binding=options
    if mode=='https_env':
        primary=urlsplit(options['proxy']['server'])
        try:
            other=urlsplit(env.get('all_proxy',env.get('ALL_PROXY','')))
            if (ipaddress.ip_address(primary.hostname).is_loopback and
                    env.get('http_proxy',env.get('HTTP_PROXY'))==options['proxy']['server']
                    and primary.scheme=='http' and primary.port and primary.port>1024
                    and other.scheme=='socks5h' and other.hostname==primary.hostname
                    and other.port and other.port>1024 and other.port!=primary.port
                    and not (other.username or other.password or other.path or other.query or other.fragment)):
                binding=['paired-local-http-socks5h',primary.hostname,options['proxy'].get('bypass')]
        except (ValueError,TypeError):
            pass
    return fp(['host-proxy/1',mode,binding])


@contextmanager
def local_browser(executable):
    """Only an installed local browser. Never retry via another route."""
    import os
    try:
        from playwright.sync_api import sync_playwright
    except (ImportError, OSError):
        raise ValueError('playwright unavailable: run sani-doctor') from None
    from .readiness import locate
    _,actual=locate(executable)
    require(actual is not None,'browser unavailable')
    mode,options=browser_route(os.environ)
    require(not os.environ.get('DEBUG') and not os.environ.get('PWDEBUG'),
            'browser debug logging must be disabled')
    with sync_playwright() as pw:
        try:
            b=pw.chromium.launch(executable_path=str(actual),headless=True,**options,
                args=['--disable-background-networking','--disable-sync','--disable-component-update','--disable-gpu'])
        except Exception:
            raise ValueError('browser launch unavailable for this host policy') from None
        try:
            b._sani_policy=mode
            b._sani_route_pin=route_pin(os.environ,mode,options)
            yield Supervisor(b,hashlib.sha256(actual.read_bytes()).hexdigest())
        finally:
            b.close()


def capability(browser,identity,slots,queue):
    """An offline, local ability check. It cannot attest store or network health."""
    require(type(slots) is int and slots>=1,'positive session count required')
    owned=[]
    try:
        for i in range(slots):
            ctx=browser.new_context(offline=True,service_workers='block',accept_downloads=False)
            owned.append(ctx)
            tab=ctx.new_page()
            tab.set_content('<title>retention-'+str(i)+'</title>')
        for i,ctx in enumerate(owned):
            tab,=ctx.pages
            require(tab.url=='about:blank' and not tab.is_closed() and tab.title()=='retention-'+str(i),
                    'local tab was replaced')
        binding=[rt.HOST,identity,browser.version,slots,queue,READER]
        if hasattr(browser,'_sani_route_pin'):
            binding.append(browser._sani_route_pin)
        value=fp(binding)
        return dict(adapter=rt.HOST,slots=slots,probe_sha256=value,checked_at=rc.utc().isoformat(),
                    retained={},queue_sha256=queue)
    finally:
        for ctx in owned:ctx.close()


class Restriction(Exception):
    pass


class Supervisor:
    """No awaiting a model turn between grant, send and settlement."""
    def __init__(self,browser,identity):
        self.port=portable.LocalPort(self)
        self.browser=browser
        self.identity=identity
        self.tabs={}
        self.windows={}
        self.restricted=None

    def retained_probe(self,slots,queue,inspection):
        # Only a resident integration can attest an exact retained frame.
        h=self.probe(slots,queue)
        for t,prev in inspection:
            sid=t['session']
            require(sid in self.tabs and self.tabs[sid][2]==t['listing_id'],'unknown tab')
            self.check(self.tabs[sid][1],t,sid,prev)
            h['retained'][t['listing_id']]=rt.anchor(t)
        return h

    def probe(self,slots,queue):
        return self.port.probe(slots,queue)

    def retire(self,sid):
        if sid in self.tabs:self.windows.pop(self.tabs[sid][1],None)
        self.port.close(sid)

    def fence(self,ctx,tab,url):
        # Playwright routing alone may skip the second leg of redirects.
        # Only fence navigations, leaving normal subresources to the browser.
        gate=ctx.new_cdp_session(tab)
        frame_id=gate.send('Page.getFrameTree')['frameTree']['frame']['id']
        used=False
        def on_document(event):
            nonlocal used
            req=event['request']
            k={'requestId':event['requestId']}
            if (not used and not self.restricted and not event.get('redirectedRequestId')
                    and event.get('frameId')==frame_id and req.get('method')=='GET'
                    and req.get('url')==url):
                used=True
                gate.send('Fetch.continueRequest',k)
            else:
                if event.get('frameId') in (None,frame_id) or event.get('redirectedRequestId'):
                    self.restricted='unapproved_navigation'
                gate.send('Fetch.failRequest',dict(k,errorReason='BlockedByClient'))
        gate.on('Fetch.requestPaused',on_document)
        gate.send('Fetch.enable',{'patterns':[{'urlPattern':'*','resourceType':'Document',
                                               'requestStage':'Request'}]})
        return gate

    @staticmethod
    def attest(doc,tab,url):
        from .review_route import PROTOCOLS
        require(url.startswith('https://') and doc.status==200 and doc.url==tab.url==url
                and doc.request.url==url and doc.request.frame==tab.main_frame
                and doc.request.redirected_from is None and doc.request.method=='GET'
                and doc.request.is_navigation_request() and not doc.from_service_worker,
                'unverified main document')
        protocol=(doc.security_details() or {}).get('protocol')
        require(protocol in PROTOCOLS,'unverified origin TLS')
        return dict(protocol=protocol,origin_sha256=fp(url))

    def create(self,t):
        sid=uuid4().hex
        mediated=isinstance(getattr(self.browser,'_sani_verified',None),dict)
        ctx=self.browser.new_context(service_workers='block',accept_downloads=False,offline=mediated)
        try:
            tab=ctx.new_page()
            if mediated:
                from .system_browser import attach
                attach(ctx,tab,self.windows)
                from .system_browser import RENDERERS
                if getattr(self,'public_ui',None) in RENDERERS:
                    from .review_render import browser_event
                    def event(source, text):
                        live=self.windows.get(tab)
                        if live and live.op=='more' and not live.closed:
                            browser_event(live.render,text)
                            live.render['message_type']=source
                    tab.on('pageerror',lambda err:event('page_error',err))
                    tab.on('console',lambda msg:event('console',msg.text) if msg.type=='error' and
                           any(w in msg.text.lower() for w in ('chunkload','loading chunk','dynamically imported',
                              'module script','json','unexpected token','syntaxerror','cors policy',
                              'content security policy','cross-origin','failed to fetch','networkerror')) else None)
                self.tabs[sid]=ctx,tab,t['listing_id']
                return sid
            if getattr(self,'require_origin_tls',False):
                self.fence(ctx,tab,t['target_url'])
            def route(r):
                req=r.request
                if (req.is_navigation_request() and req.frame!=tab.main_frame
                        and req.frame.page==tab and req.frame.parent_frame is not None):
                    return r.abort()
                if req.is_navigation_request() and (req.url!=t['target_url'] or
                        req.redirected_from is not None or req.frame!=tab.main_frame):
                    self.restricted='unapproved_navigation'
                    return r.abort()
                if self.restricted:return r.abort()
                return r.continue_()
            def seen(response):
                if response.status in eng.rp.ACCESS_HTTP:
                    self.restricted=response.status
            ctx.route('**/*',route)
            ctx.on('response',seen)
            self.tabs[sid]=ctx,tab,t['listing_id']
            return sid
        except BaseException:
            ctx.close()
            raise

    def prepare(self,t):
        sid=t['session']
        if not sid:
            require(t['page_action']=='open','missing retained identity')
            return self.create(t)
        return self.port.resume(t)

    def guard(self,tab,url):
        if self.restricted:raise Restriction()
        require(tab.url==url,'changed URL')
        if BLOCK.search(tab.locator('body').inner_text(timeout=2000)):
            self.restricted='challenge'
            raise Restriction()

    def read(self,tab,t):
        self.guard(tab,t['target_url'])
        v=tab.evaluate(READER,t['provider'])
        self.guard(tab,t['target_url'])
        return v

    @staticmethod
    def bound(t,sid,v,previous):
        h=previous['page_payload']['frame']['header']
        c=t['visible_control']
        controls=[x for x in v[4] if x[3]==c['index']]
        return (h[0]==t['target_url'] and h[1]==sid==t['session'] and
                previous['page_payload']['frame']['sha256']==t['prior_frame_sha256']==frame.digest(h)
                and h[2:5]==v[:3] and h[6]==v[4] and h[7]==len(v[5])==t['offset']
                and h[8]==frame.digest(v[5]) and not v[6] and len(controls)==1
                and controls[0][0]=='BUTTON' and controls[0][1]==c['label']
                and controls[0][2] in (None,c['label']) and controls[0][4] is False
                and (c['index'] is None or frame.digest(v[5][c['index']])==t['prior_item_sha256']))

    def check(self,tab,t,sid,prev):
        if self.restricted:raise Restriction()
        if t['page_action']=='open':
            require(tab.url=='about:blank' and not tab.is_closed(),'expected a fresh tab')
            return None
        before=self.read(tab,t)
        require(self.bound(t,sid,before,prev),'anchor or control changed')
        area=tab.locator(BAZAAR if t['provider']=='bazaar' else MYKET)
        c=t['visible_control']
        if c['index'] is not None:
            area=area.locator('article' if t['provider']=='bazaar' else '.comment-box').nth(c['index'])
        target=area.get_by_role('button',name=c['label'],exact=True)
        require(target.count()==1 and target.is_visible() and target.is_enabled(),'changed button')
        return target

    def observe(self,turn,g,prev,sid):
        from .review_transit import Trace,host_info
        ctx,tab,_=self.tabs[sid]
        trace=Trace(host_info(self.browser,self.identity),tab,g['task']['target_url'])
        hooks={}
        try:
            for name in trace.total:
                def listener(obj,event=name):
                    if turn.sent:trace.event(event,obj)
                hooks[name]=listener
                ctx.on(name,listener)
            pin=getattr(self.browser,'_sani_verified',None)
            if isinstance(pin,dict):
                from .system_browser import VerifiedWindow
                try:
                    self.windows[tab]=VerifiedWindow(tab,g['task']['target_url'],g['task']['page_action'],
                        g['max_response_bytes'],turn.limit,lambda: bool(turn.sent) and not self.restricted
                        and not turn.closed and not turn.late(),pin)
                    self.windows[tab].dispatched=lambda: bool(turn.sent)
                    self.windows[tab].public_ui=getattr(self,'public_ui',None)
                except (OSError,ValueError):
                    turn.stop='local_prepare_error'
                    self.restricted='transport_changed'
                    return None
            return self._observe(turn,g,prev,sid,trace)
        finally:
            turn.transport=trace.finish()
            window=self.windows.pop(tab,None)
            if window is not None:
                turn.transport['system_https']=window.seal()
            for name,listener in hooks.items():ctx.remove_listener(name,listener)

    def _observe(self,turn,g,prev,sid,trace):
        """A single public observation. Never click an error banner or retry button."""
        t=g['task']
        _,tab,lid=self.tabs[sid]
        base=dict(task_id=t['id'],checkpoint_sha256=g['checkpoint_sha256'],
                  permit_sha256=g['permit_sha256'],model_seconds=0)
        cap=min(g['max_seconds'],g['max_wall_seconds'])
        def timeout():
            ms=int(1000*min((turn.until-rc.utc()).total_seconds(),turn.limit-time.monotonic()))-150
            if ms<=0:raise TimeoutError
            return ms if tab in self.windows else min(ms,25000)
        def failed(status,**fields):
            elapsed=max(0,(rc.utc()-rc.instant(g['campaign']['started_at'])).total_seconds())
            return dict(base,status=status,tool_calls=int(bool(turn.sent)),seconds=min(cap,elapsed),**fields)
        try:
            require(lid==t['listing_id'] and not tab.is_closed(),'session unavailable')
            target=self.check(tab,t,sid,prev)
            self.port.target=target
            doc=portable.dispatch(self.port,turn,g,sid,timeout)
            window=self.windows.get(tab)
            if window and window.block:self.restricted=window.block
            if self.restricted:raise Restriction()
            if window:require(not window.error,'unavailable host transport')
            if target is None:
                if not doc:raise TimeoutError
                if doc.status!=200:
                    if doc.status in eng.rp.ACCESS_HTTP:raise Restriction()
                    return failed('unavailable',document_status=doc.status)
                if getattr(self,'require_origin_tls',False):
                    if window:
                        from .system_browser import attest
                        trace.doc.update(attest(doc,tab,window))
                    else:
                        trace.doc.update(self.attest(doc,tab,t['target_url']))
                    require(trace.main is doc.request and not trace.partial and not self.restricted,
                            'unverified response provenance')
            if window:
                window.phase='awaiting_section'
            before=prev.get('page_payload',{}).get('frame',{}).get('header')
            group=tab.locator(BAZAAR if t['provider']=='bazaar' else MYKET)
            candidate=None
            while True:
                timeout()
                if window:
                    if window.block:
                        self.restricted=window.block
                        raise Restriction()
                    require(not window.error,'host read incomplete')
                self.guard(tab,t['target_url'])
                if group.count()==1 and group.is_visible():
                    busy=group.locator('[aria-busy="true"],progress').count()
                    alert=group.locator('[role="alert"]:visible')
                    if window:
                        window.phase='busy' if busy else 'observing'
                    if not busy:
                        try:v=self.port.observe(sid,t)
                        except Restriction:raise
                        except Exception as exc:
                            if window:
                                window.last_observation=('unattributed_ui_error' if 'unattributed error' in str(exc)
                                    else 'ambiguous_version' if 'ambiguous version' in str(exc)
                                    else 'invalid_article' if 'unattested article' in str(exc)
                                    else 'invalid_structure' if isinstance(exc,ValueError)
                                    else 'browser_observation_failed')
                            candidate=None
                            tab.wait_for_timeout(min(250,timeout()))
                            continue
                        if window:
                            window.last_observation='read'
                        rows=v[5]
                        digest=frame.digest(rows)
                        changed=(target is None or before[8]!=digest or before[6]!=v[4] or before[10]!=v[7])
                        msg=alert.first.inner_text(timeout=timeout()).strip() if alert.count()==1 else ''
                        key=fp([v,msg])
                        if candidate==key and msg and before and target and v[:3]==before[2:5] and before[8]==digest:
                            if self.restricted or BLOCK.search(msg):raise Restriction()
                            evidence=dict(error=msg[:500],window_sha256=digest,anchor=rt.anchor(t),
                                          parent=t['prior_frame_sha256'],controls=v[4],count=len(rows),
                                          observed_at=rc.utc().isoformat(),observation_sha256=key)
                            if len(json.dumps(evidence).encode())+1000>g['max_response_bytes']:
                                return failed('unavailable')
                            if window:
                                window.phase='unchanged_with_alert'
                                from .review_candidates import attach
                                attach(window,evidence,t,g)
                            turn.evidence=evidence
                            return failed('unavailable',ui_evidence=evidence)
                        if candidate==key and changed and not v[6] and not msg:
                            if window:window.phase='verified_frame'
                            break
                        candidate=key
                    else:
                        candidate=None
                else:candidate=None
                tab.wait_for_timeout(min(300,timeout()))
            if window and window.block:self.restricted=window.block
            if self.restricted:raise Restriction()
            require(not window or (not window.error and window.render['payload']!='error'),
                    'incomplete host transport')
            require(not turn.late() and tab.url==t['target_url'],'late or redirected')
            if window and t['page_action']=='more':
                from .review_text import attest as text_witness
                text_witness(window,t,g,rows,v[4],prev['page_payload']['frame']['items'])
            h=[t['target_url'],sid,*v[:5],len(rows),digest,v[6],v[7],rc.utc().isoformat(),g['permit_sha256']]
            observation=dict(observation=[h,frame.digest(h)],snapshot=rows,dispatch_at=turn.sent)
            return frame.response(g,observation,prev,g['campaign']['started_at'])
        except Exception as exc:
            window=self.windows.get(tab)
            if window and window.block:self.restricted=window.block
            if self.restricted or isinstance(exc,Restriction):
                return failed('blocked',access_restricted=True,
                              http_status=self.restricted if type(self.restricted) is int else None)
            if not turn.sent:
                turn.stop='expired_before_dispatch' if turn.late() else (
                    'control_changed' if isinstance(exc,ValueError) else 'local_prepare_error')
                return None
            from .review_transit import browser_error
            code=(window and window.error) or browser_error(exc)
            return failed('interrupted_unknown',observed_error=code)

    def _defer_closed(self,cfg,workspace,s,t):
        from .review_snapshot import DEFER_EVENT
        head=sb.state_hash(s)
        entries=[];ids=[]
        # Dry prefix on the already-loaded private projection. The ledger
        # replays the entire prefix against the exact head under its lock.
        while t and t['session'] in self.tabs:
            _,tab,lid=self.tabs[t['session']]
            if lid!=t['listing_id'] or not tab.is_closed():break
            row=dict(reason='tab_lost',listing_id=lid)
            ids.append(t['session']);entries.append(row)
            s['events'].append(dict(event=DEFER_EVENT,**row,task_id=t['id'],
                session=t['session'],profile_attempt=t['profile_attempt'],prior_sha256=t['prior_sha256'],
                from_checkpoint=head,calls=0))
            t=next((x for x in eng.pending(s) if eng.host_action(x) and eng._can(s,x)),None)
        eng.defer_visible_group(cfg,workspace,head,entries)
        for sid in ids:self.retire(sid)

    def drain(self,cfg,workspace,*,approval,confirmed,trace=None):
        require(confirmed is True and cfg['intake']['dataset']=='real','explicit real public access required')
        return self._loop(cfg,workspace,approval,trace)

    def _loop(self,cfg,workspace,approval,trace):
        start=time.monotonic()
        rows=[]
        probe=None
        while True:
            begun=time.monotonic()
            stamp=rc.utc().isoformat()
            s=eng.operator_state(workspace)
            b=s['research110']['batches'][-1]
            rule=rt.policy(b)
            require(rule and b['approval']['plan_sha256']==approval and not s.get('inflight')
                    and s['plan']==eng.plan(cfg),'wrong head or unresolved reservation')
            if s['status']!='host_required':
                return dict(status=s['status'],reason=s['stop_reason'],turns=rows,
                    plan_sha256=approval,all_in_seconds=time.monotonic()-start,
                    checkpoint_sha256=sb.state_hash(s),depth='unknown',automatic_replay=False)
            if not probe:
                routing=s['plan'].get('delivery',{}).get('routes',{})
                if routing.get('browser_sha256'):
                    from .system_browser import binding
                    require(binding(self,routing['mode'])==routing['browser_sha256'],'changed browser at dispatch')
                self.public_ui=(rule.get('transit') or {}).get('public_ui')
                if self.public_ui:
                    require(routing.get('mode') in ('system-ui','system','system-list','system-reviews') and routing.get('browser_sha256')
                            and isinstance(getattr(self.browser,'_sani_verified',None),dict),
                            'no verified UI binding')
                self.require_origin_tls=bool((rule.get('transit') or {}).get('require_origin_tls'))
                if rule.get('transit'):
                    require(isinstance(self.port,portable.LocalPort),'conditional transit requires native transfer telemetry')
                    from .review_transit import host_info
                    require(fp(host_info(self.browser,self.identity))==rule['transit']['host_sha256'],
                            'runtime host differs from plan')
                h=rule['host']
                probe=self.probe(h['slots'],h['queue_sha256'])
                require(probe['probe_sha256']==h['probe_sha256'],'browser capability changed')
            t=next((t for t in eng.pending(s) if eng.host_action(t) and eng._can(s,t)),None)
            if not t:
                eng.close_campaign(workspace,approval,sb.state_hash(s),automatic=True)
                continue
            if not t['session'] and len(self.tabs)>=rc.config(b)['session_limit']:
                return dict(status='paused',reason='retained_capacity',turns=rows)
            if t['session'] and t['session'] not in self.tabs:
                return dict(status='paused',reason='session_not_visible_on_this_host',
                            listing_id=t['listing_id'],turns=rows,automatic_replay=False)
            prev=rt.previous_ok(s['receipts'],t)
            sid=self.prepare(t)
            tab=self.tabs[sid][1]
            if tab.is_closed():
                require(t['session'],'new tab was not retained')
                self._defer_closed(cfg,workspace,s,t)
                continue
            # Inspect before reservation. Recheck at send to catch intervening changes.
            try:
                self.check(tab,t,sid,prev)
            except Restriction:
                self.restricted=self.restricted or 'challenge'
            except Exception:
                if t['session']:
                    eng.defer_visible(cfg,workspace,sb.state_hash(s),t['listing_id'],'control_changed')
                    self.retire(sid)
                    continue
                self.retire(sid)
                raise
            turn=rt.Turn(t,approval,stamp,time.monotonic()-begun,probe['probe_sha256'])
            g=eng.host_step(cfg,workspace,confirmed=True,expected_action=(sb.state_hash(s),t['id']),
                            campaign_sha256=approval,_turn=turn)
            response=self.observe(turn,g,prev,sid)
            captured=time.monotonic()
            if response is None:
                result=eng.release_unsent(cfg,workspace,turn,turn.stop)
                status=turn.stop
            else:
                result=eng.host_step(cfg,workspace,response=response,confirmed=True,_turn=turn)
                status=(result['last_status'] if 'last_status' in result else result['receipts'][-1]['status'])
            end=time.monotonic()
            entry=dict(listing=t['listing_id'],action=t['page_action'],status=status,
                prior=t['prior_sha256'],permit=g['permit_sha256'],checkpoint=result['checkpoint_sha256'],
                dispatch_at=turn.sent,prepared_at=stamp,preparation_seconds=turn.prep_seconds,
                settlement_projection_seconds=end-captured,all_in_seconds=end-begun,
                charged_ceiling=g['max_seconds'],ui_error=bool(turn.evidence))
            if rule.get('transit'):
                entry.update(transport=turn.transport,route_gate=result.get('route_gate'),
                             settlement_seconds=end-captured,projection_seconds=0,window=result.get('window'),
                             remaining=result.get('resource_balance'),
                             attempt_id=result.get('attempt_id'),report_current=False,
                             latest_checkpoint=result.get('latest_checkpoint'))
            rows.append(entry)
            if trace:trace(entry)
            view=result.get('window') if 'last_status' in result else (
                result.get('receipts',[{}])[-1].get('public_window') or {})
            keep=(status=='ok' and view.get('state') in ('more','expand') or
                  status=='expired_before_dispatch' and t['session'] or
                  turn.evidence and rule['ui_recovery'] and not t.get('renewal'))
            if status=='expired_before_dispatch' and t['session']:
                keep=t['listing_id'] not in rt.released(eng.operator_state(workspace))
            if not keep:self.retire(sid)
            if status=='blocked' or (status=='interrupted_unknown' and not rule.get('transit')):
                self.restricted=self.restricted or status
            if rule.get('transit') and result['status']!='host_required':
                return dict(status=result['status'],reason=result.get('stop_reason',result.get('reason')),
                    turns=rows,plan_sha256=approval,all_in_seconds=time.monotonic()-start,
                    checkpoint_sha256=result['checkpoint_sha256'],report_current=False,
                    materialize_at=(result.get('latest_checkpoint') or {}).get('chain_sha256'),
                    depth='unknown',automatic_replay=False)

