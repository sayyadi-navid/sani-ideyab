"""Optional synchronous visible-browser adapter for a trusted, clean host.

No browser is installed, launched or attached by importing this module.
Caller supplies a dedicated Playwright-compatible browser. Only the browser's
rendered public product page is used. No cookie import or endpoint discovery.
A session must stay alive across approval boundaries. A lost tab is never rebuilt
by silently replaying earlier clicks. Only the native host-step ledger can issue
or commit a reservation.
"""
from datetime import datetime, timezone
from time import monotonic
from pathlib import Path
import re
from uuid import uuid4
from . import research110 as engine, public_page, public_walk, staged_budget as sb
from .models import fingerprint
from .execution import require
from .durable_checkpoint import DurableCheckpointStore

class VisibleSession:
    def __init__(self,browser):
        self.browser=browser
        self.tabs={}
        self.__ticket=None

    def close(self):
        for ctx,_,_,_ in self.tabs.values():ctx.close()
        self.tabs.clear()

    def drain(self,cfg,workspace,*,confirmed,approval):
        """Consume only this exact approved tranche. No new grants, endpoint or automatic replay."""
        require(confirmed is True and cfg['intake']['dataset']=='real','explicit public access required for a real browser')
        result=None
        while True:
            s=engine.verify(DurableCheckpointStore(Path(workspace)/'checkpoints').load())
            require(s['plan']==engine.plan(cfg) and s['research110']['execution_kind']=='native_http'
                    and not s.get('inflight'),'current native workspace without open reservations required')
            if s['status']!='host_required':return result
            grant=s['research110']['batches'][-1]['approval']
            require(grant.get('plan',{}).get('public_review_scope') and grant['plan_sha256']==approval,
                    'a fresh exact visible-review approval is required')
            task=next((t for t in engine.pending(s) if engine.host_action(t) and engine._can(s,t)),None)
            require(task and task.get('page_action'),'visible action not authorized')
            if task.get('session'):
                if task['session'] not in self.tabs or self.tabs[task['session']][1].is_closed():
                    raise ValueError('session missing here; use original tab or explicitly market-defer-visible on confirmed loss')
            grant=engine.host_step(cfg,workspace,confirmed=True,expected_action=(sb.state_hash(s),task['id']))
            self.__ticket=(id(grant),fingerprint(grant))
            response=self._observe(grant)
            result=engine.host_step(cfg,workspace,response=response,confirmed=True)
            if result['receipts'][-1]['status'] not in ('ok','unavailable','uncertain_payload'):return result

    def _observe(self,grant):
        ticket,self.__ticket=self.__ticket,None
        require(ticket is not None and ticket==(id(grant),fingerprint(grant)),'missing fresh visible reservation')
        from .competitors import app_url
        t=grant['task']; url=t['target_url']; start=monotonic()
        require(t.get('page_action') in ('open','expand','more') and t['stage']=='review'
                and t['provider'] in ('bazaar','myket') and url==app_url(t['provider'],t['package'])
                and grant['max_tool_calls']==1,'unsupported visible target')
        sid=t['session'] or uuid4().hex
        limit=min(grant['max_seconds'],grant['max_wall_seconds'])
        base=dict(task_id=t['id'],checkpoint_sha256=grant['checkpoint_sha256'],
                  permit_sha256=grant['permit_sha256'],tool_calls=1,model_seconds=0)
        def finish(status,**fields):
            elapsed=monotonic()-start
            if elapsed>=limit or status=='interrupted_unknown':
                return dict(base,status='interrupted_unknown',seconds=0)
            return dict(base,status=status,seconds=elapsed,**fields)
        def timeout():
            value=int(1000*(limit-(monotonic()-start)-.2))
            if value<=0:raise TimeoutError
            return min(value,15000)
        selector=('main section#reviews[aria-labelledby="app-reviews-heading"]' if t['provider']=='bazaar'
                  else 'main .user-review-wrapper')
        try:
            if t['page_action']=='open':
                ctx=self.browser.new_context(accept_downloads=False,service_workers='block')
                tab=ctx.new_page()
                block=[]
                def allow(route):
                    req=route.request
                    if req.is_navigation_request() and (req.url!=url or req.redirected_from is not None):
                        block.append('navigation')
                        route.abort()
                    else:route.continue_()
                ctx.route('**/*',allow)
                tab.on('response',lambda response: block.append('restricted') if response.status in (401,403,429) else None)
                response=tab.goto(url,wait_until='load',timeout=timeout())
                if block:return finish('blocked')
                if not response or response.status!=200:return finish('unavailable')
                self.tabs[sid]=(ctx,tab,response.status,block)
            ctx,tab,doc_status,block=self.tabs[sid]
            def safe():
                if block or tab.url!=url:return False
                body=tab.locator('body').inner_text(timeout=timeout())
                return not re.search(r'captcha|verify you are human|too many requests|access denied|تعداد درخواست.{0,24}زیاد|من ربات نیستم',body,re.I)
            if not safe():return finish('blocked')
            group=tab.locator(selector)
            if group.count()!=1 or not group.is_visible():return finish('unavailable')
            if t['page_action']!='open':
                c=t['visible_control']; i=c['index']
                area=group
                if i is not None:
                    area=group.locator('article' if t['provider']=='bazaar' else '.comment-box').nth(i)
                target=area.get_by_role('button',name=c['label'],exact=True)
                before=tab.content()
                if len(before.encode())>8000000:return finish('unavailable')
                parser=public_page.Sections(t['provider'],t['package'],before)
                if (parser.navigation()['control']!=c or target.count()!=1 or not target.is_visible()
                    or not target.is_enabled() or not safe()):return finish('blocked' if block else 'unavailable')
                # Re-bind the current DOM, not just the URL, before a click.
                if not action_bound(t,before,doc_status):return finish('unavailable')
                snapshot=group.inner_text(timeout=timeout())
                target.click(timeout=timeout())
                # Wait for new rows, a fully expanded body, or an explicit end.
                # A transient busy state alone is never a new review window.
                tab.wait_for_function("""([selector, count, prior, expanded, end])=>{
                    const g=document.querySelector(selector)
                    if (!g || g.querySelector('[aria-busy="true"]')) return false
                    return g.innerText !== prior ||
                      !!g.querySelector('[role="status"]')?.innerText?.trim() ||
                      Array.from(g.querySelectorAll('button[aria-disabled="true"],button[disabled]'))
                        .some(b=>b.innerText.trim()===end && !b.closest('article'))
                }""",arg=[selector,t['offset'],snapshot,i is not None,public_page.BAZAAR_FINISHED],timeout=timeout())
            if not safe():return finish('blocked')
            dom=tab.content()
            if len(dom.encode())>grant['max_response_bytes']:return finish('unavailable')
            stamp=datetime.now(timezone.utc).isoformat()
            return finish('ok',source_receipt=fingerprint([sid,grant['permit_sha256'],stamp,dom]),
                session=sid,observed_url=tab.url,dom=dom,document_status=doc_status,
                action=t['page_action'],control=None if t['page_action']=='open' else t['visible_control'],
                prior_cursor=t['prior_cursor'],synthetic=False,public=True,captured_at=stamp)
        except Exception:
            return finish('blocked' if locals().get('block') else 'interrupted_unknown')


def action_bound(t,raw,status):
    from .pdp_validity import validate
    p=validate(t['provider'],t['package'],raw,expected_url=t['target_url'],observed_url=t['target_url'],
        http_status=status,observed_at=datetime.now(timezone.utc).isoformat(),complete_page=True,
        transport_status='ok',url_observation_method='public_host_rendered_dom')
    if not p['usable'] or p['parsed_profile'].get('version')!=t['target_profile_version']:return None
    dom=public_page.Sections(t['provider'],t['package'],raw)
    if dom.description()!=p['parsed_profile'].get('description'):return False
    found=list(public_page.occurrences(dict(pdp_validation=p,task=t,pdp_capture=raw),dom))
    w=public_walk.make_window(p['parsed_profile'],dom.description(),'cursor_only',found,dom.navigation(),mutable=True)
    if w['description_sha256']!=t['description_sha256']:return None
    if w['control']!=t['visible_control'] or t.get('prior_frame_sha256'):return False
    if t['page_action']=='more':return True
    i=t['visible_control']['index']
    return (type(i) is int and 0<=i<len(w['atoms']) and w['atoms'][i] is not None
            and (w['atoms'][i]==t['subject_atom'] if t.get('subject_atom') else w['cursor']==t['prior_cursor']))
