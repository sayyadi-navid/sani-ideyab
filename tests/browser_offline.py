"""Real installed Chromium, synthetic DOM only. No external URL or store access."""
import os
import shutil
from ideayab_engine import secure_io, public_page
from pathlib import Path
from system_browser_offline import BoundHTTP, rendered_flow
from observed_list import Envelope,in_browser
from review_format import InspectOnly
from tempfile import TemporaryDirectory
from datetime import timedelta
import json
import time
import unittest
from ideayab_engine import review_supervisor as sup, review_campaign as rc,review_runtime as rt,public_frame as frame
from ideayab_engine.models import fingerprint as fp

class Local(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        paths = [os.getenv('SANI_TEST_BROWSER'), shutil.which('google-chrome'), shutil.which('chromium')]
        for base in ('ProgramFiles', 'ProgramFiles(x86)'):
            if os.environ.get(base):
                paths.append(Path(os.environ[base])/'Google/Chrome/Application/chrome.exe')
        browser = next((Path(p).resolve() for p in paths if p and Path(p).is_file()), None)
        if browser is None:
            raise RuntimeError("Set SANI_TEST_BROWSER to an installed Chrome or Chromium executable")
        cls.run_browser = sup.local_browser(browser)
        cls.host=cls.run_browser.__enter__()
        print('Offline engine browser',cls.host.browser.version,flush=True)
    @classmethod
    def tearDownClass(cls):
        cls.run_browser.__exit__(None,None,None)
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.w=Path(self.tmp.name)
        (self.w/'checkpoints').mkdir()
        self.x=self.host
        self.x.restricted=None
        self.t=dict(provider='bazaar',target_url='about:blank',page_action='more',id='2'*32,
            session='offline-sid',offset=1,listing_id='bazaar:com.synthetic.notes',
            target_profile_version='1.4',prior_cursor='1'*64,profile_attempt='d'*64,
            visible_control=dict(label='همه نظرها',index=None,button=True,href=None,disabled=False))
        c=self.x.browser.new_context(offline=True,service_workers='block',accept_downloads=False)
        c.route('**/*',lambda r:r.abort())
        tab=c.new_page();self.tab=tab
        self.x.tabs[self.t['session']]=(c,tab,self.t['listing_id'])
        self.addCleanup(self.x.retire,self.t['session'])
        tab.set_content("""<main><h1>Notes</h1><div>نسخه 1.4</div><section id="reviews" aria-labelledby="app-reviews-heading">
            <h2 id="app-reviews-heading">نظرات و امتیازها</h2><div class="page-module__q__reviewList">
            <article class="page-module__q__review"><p>Visible note.</p></article></div>
            <button type="button">همه نظرها</button></section><h2>Related</h2></main>""")
        self.bind(tab)

    def bind(self, tab):
        v=self.x.read(tab,self.t)
        if self.t['page_action']=='expand':
            self.t['prior_item_sha256']=frame.digest(v[5][0])
        prev=[tab.url,self.t['session'],*v[:5],len(v[5]),frame.digest(v[5]),v[6],v[7],rc.utc().isoformat(),'b'*64]
        f=dict(header=prev,sha256=frame.digest(prev),items=v[5],schema=frame.SCHEMA)
        self.prev=dict(public_window=dict(cursor=self.t['prior_cursor']),page_payload=dict(frame=f))
        self.t.update(prior_sha256=fp(self.prev),prior_frame_sha256=f['sha256'])
        self.code='window.count=0;document.querySelector("button").onclick=function(){window.count++;'
        self.gate()
    def gate(self):
        n=rc.utc();pid='a'*64
        g=dict(task=self.t,campaign=dict(plan_sha256=pid,started_at=n.isoformat(),host_ready_at=n.isoformat(),
                   deadline=(n+timedelta(seconds=4)).isoformat()),checkpoint_sha256=fp('test-only'),
              permit_sha256=fp(self.t),max_seconds=4,max_wall_seconds=4,max_tool_calls=1,max_response_bytes=500000,
              latest_checkpoint={'chain_sha256':'c'*64,'state_sha256':'f'*64,'generation':1})
        secure_io.write(self.w/'checkpoints/current.json',json.dumps(dict(g['latest_checkpoint'],pointer_sha256=fp(g['latest_checkpoint']))),rotate=True)
        secure_io.write(self.w/'market-progress.json',json.dumps(dict(reservation_open=True,checkpoint_sha256=g['checkpoint_sha256'])),rotate=True)
        h=rt.Turn(self.t,pid,n.isoformat(),.01,'b'*64);h.issue(g,self.w)
        self.g,self.h=g,h
    def event(self,action):
        self.tab.evaluate('()=>{'+self.code+action+';};}')
        return self.x.observe(self.h,self.g,self.prev,self.t['session'])

    def test_versioned_chunk_unavailable_under_prior_grant(self):
        in_browser(self,lazy=True,profile='previous')

    def test_versioned_chunk_under_new_grant_in_one_tab(self):
        in_browser(self,lazy=True,profile='current')

    def test_approved_response_quarantined_when_display_fails(self):
        in_browser(self,profile='error')

    def test_same_origin_chunk_after_real_control(self):
        in_browser(self,lazy=True)

    def test_observed_contract(self):
        in_browser(self)

    def test_verified_click_only_page_read(self):
        rendered_flow(self,ui=True)

    def test_verified_renderer(self):
        rendered_flow(self)

    def test_myket_visible_only(self):
        from routes import html
        markup=html('myket','Ledger','https://myket.ir/app/org.example.stock')
        self.tab.set_content(markup.replace('</h1>','</h1><p>نسخه ۱.۴</p>').replace('</main>','<h2>پیشنهادها</h2></main>'))
        task=dict(self.t,provider='myket',page_action='open',listing_id='myket:org.example.stock')
        observed=self.x.read(self.tab,task)
        self.assertEqual(observed,self.x.read(self.tab,task))
        self.assertEqual([x[1] for x in observed[5]],[1,2,3,4,5])
        self.assertTrue(all(x[0] and not x[5] for x in observed[5]))
        self.assertEqual(observed[4],[])
        self.assertRaises(Exception,self.x.read,self.tab,self.t)
        self.tab.locator('.comment-wrapper').first.evaluate('el=>el.setAttribute("aria-busy","true")')
        self.assertRaises(Exception,self.x.read,self.tab,task)

    def test_bundled_modules_use_single_spend_and_two_equal_observations(self):
        """Real browser, offline document and simulated host transport. No SDK or live claims."""
        from routes import SKILL
        from ideayab_engine import handoff
        url='https://sani-fixture.invalid/app/org.example.stock'
        markup=self.tab.content()
        # A page route supplies a secure JS context for Web Crypto while the
        # browser context remains offline. All other origins are already blocked.
        self.tab.route(url,lambda r:r.fulfill(status=200,content_type='text/html; charset=utf-8',body=markup))
        self.tab.goto(url,timeout=4000)
        self.t['target_url']=url
        self.bind(self.tab)
        prev=self.prev['page_payload']['frame']
        n=rc.utc()
        c=dict(schema=handoff.VERSION,session=self.t['session'],host='offline-simulator',
               proof='a'*64,probe='b'*64,permit='c'*64,attempt='unique-attempt',source='bazaar',
               url=url,previous=prev['sha256'],version='1.4',role='direct',action='more',
               control=self.t['visible_control'],started=n.isoformat(),deadline=(n+timedelta(seconds=30)).isoformat(),
               budget=dict(calls=1,retry=0,wire_requests=1,records=20,seconds=25,wall_seconds=30,bytes=200000))
        c=handoff.bind(c)
        files=[(SKILL/'references'/f).read_text(encoding='utf-8') for f in
               ['visible-dom.mjs','host-handoff.mjs','bounded-port.mjs']]
        result=self.tab.evaluate("""async ([files,c,last])=>{
            const moduleURL=s=>URL.createObjectURL(new Blob([s],{type:'text/javascript'}))
            const reader=moduleURL(files[0])
            const source=moduleURL(files[1].replace('./visible-dom.mjs',reader))
            const binder=moduleURL(files[2])
            const {preflight,transfer}=await import(source)
            const {bindPort}=await import(binder)
            let spends=0,clicks=0
            const tab={id:c.session,url:async()=>location.href,playwright:{
                async evaluate(fn,store){await new Promise(r=>setTimeout(r,7));return fn(store)}
            }}
            const b=document.querySelector('button')
            b.onclick=()=>{
                clicks++
                b.previousElementSibling.insertAdjacentHTML('beforeend','<article class="page-module__q__review"><p>Fresh note.</p></article>')
                b.innerText='همهٔ نظرها نمایش داده شد'; b.disabled=true
            }
            const port=bindPort({async spend(g){
                spends++;return {command:g.single_action.command_sha256,fence:'f'.repeat(64),spent_at:new Date().toISOString()}
            }},{async inspect(id){
                return {proof:c.proof,host:c.host,session:id,probe:c.probe,hardDeadline:true,
                    hardBytes:true,hardRequests:true,stopped:false,tlsVerified:true}
            },async dispatchAndSeal(page,a,cap,fence){
                if(a.kind!=='more'||a.label!==b.innerText||a.tab!==page.id)throw Error('wrong control')
                b.click()
                return {enforced:true,adapter:'offline-simulator',requests:1,elapsed_ms:1,wire_bytes:1024,fence}
            }},c.proof)
            const before=await preflight(tab,c,last,port)
            const grant={single_action:c,slot:'e'.repeat(64),claimed:before.at}
            const body=await transfer(tab,grant,last,port)
            let rejected=false
            try{await transfer(tab,grant,last,port)}catch{rejected=true}
            for(const id of [reader,source,binder])URL.revokeObjectURL(id)
            return {spends,clicks,rejected,body}
        }""",[files,c,dict(observation=[prev['header'],prev['sha256']])])
        self.assertEqual((result['spends'],result['clicks'],result['rejected']),(1,1,True))
        body=result['body']
        snap=body['snapshot']
        header,checksum=snap['observation']
        self.assertEqual(checksum,frame.digest(header))
        self.assertEqual(header[8],frame.digest(snap['snapshot']))
        self.assertEqual(snap['snapshot'][-1][0],'Fresh note.')
        self.assertEqual(header[6][0][1],public_page.BAZAAR_FINISHED)
        self.assertTrue(header[6][0][-1])
        self.assertEqual(handoff.pair(c,body['handoff'],rc.utc().isoformat()),frame.digest(header[:11]))

    def test_isolated_chromium_control_supports_dispatch_guard_without_network(self):
        from ideayab_engine import review_route
        issued,rejected=[],[]
        ctx=self.x.browser.new_context(offline=True,java_script_enabled=False,
                                       service_workers='block',accept_downloads=False)
        try:
            tab=ctx.new_page()
            gate=review_route.one_document(ctx,tab,time.monotonic()+10,issued,rejected)
            self.assertTrue(gate)
            self.assertEqual((issued,rejected),([],[]))
            self.assertEqual(tab.url,'about:blank')
            from playwright.sync_api import Error as BrowserError
            # Offline context plus a reserved invalid hostname. No external traffic.
            with self.assertRaises(BrowserError):
                tab.goto('https://fixture.invalid/forbidden',timeout=2000)
            self.assertEqual((issued,rejected),([],[True]))
        finally:
            ctx.close()

    def test_summary_disclosure_does_not_change_review_rows(self):
        from routes import html
        markup=html('myket','Ledger','https://myket.ir/app/org.example.stock')
        summary=('<div class="review-summary-wrapper"><button onclick="this.textContent=\'کمتر\'">'
                 'بیشتر</button></div>')
        self.tab.set_content(markup.replace('<div class="comment-wrapper">',summary+'<div class="comment-wrapper">')
            .replace('</h1>','</h1><p>نسخه ۱.۴</p>').replace('</main>','<h2>پیشنهادها</h2></main>'))
        task=dict(self.t,provider='myket',page_action='open',listing_id='myket:org.example.stock')
        before=self.x.read(self.tab,task)
        self.tab.locator('.review-summary-wrapper button').click(timeout=1500)
        self.assertEqual(self.tab.locator('.review-summary-wrapper button').inner_text(),'کمتر')
        self.assertEqual(self.x.read(self.tab,task),before)
        self.assertEqual(before[4],[])
        self.assertEqual(len(before[5]),5)
        self.tab.locator('.comment-box').evaluate_all('xs=>xs.slice(3).forEach(n=>n.remove())')
        three=self.x.read(self.tab,task)
        self.assertEqual(three[5],before[5][:3])
        self.tab.locator('.review-summary-wrapper button').click(timeout=1500)
        self.assertEqual(self.x.read(self.tab,task),three)
        self.assertFalse(three[4])

    def test_offline_capability_probe(self):
        from ideayab_engine import readiness
        readiness._click_test(self.host)

    def test_screen_error_preserved(self):
        x=self.event("""this.innerText='تلاش دوباره';this.insertAdjacentHTML('beforebegin','<div role="alert">دریافت نظرها با مشکل مواجه شد.</div>')""")
        self.assertEqual(x['status'],'unavailable')
        self.assertEqual(x['ui_evidence']['count'],1)
        self.assertEqual(x['ui_evidence']['window_sha256'],self.prev['page_payload']['frame']['header'][8])
        self.assertEqual(self.tab.evaluate('window.count'),1)

    def test_changed_rows_before_send(self):
        self.tab.locator('article p').evaluate('e=>e.innerText="different"')
        self.assertIsNone(self.event(''))
        self.assertEqual(self.h.stop,'control_changed')
        self.assertIsNone(self.h.sent)

    def test_button_before_send(self):
        self.tab.locator('button').evaluate('e=>e.innerText="تلاش دوباره"')
        self.assertIsNone(self.event(''))
        self.assertIsNone(self.h.sent)

    def test_foreign_tab(self):
        self.assertFalse(self.x.bound(self.t,'wrong',self.x.read(self.tab,self.t),self.prev))

    def test_challenge(self):
        self.tab.locator('main').evaluate("e=>e.insertAdjacentHTML('beforeend','<div>Verify you are human</div>')")
        x=self.event('')
        self.assertEqual((x['status'],x['tool_calls']),('blocked',0))
        self.assertEqual(self.tab.evaluate('window.count'),0)

    def test_expired(self):
        self.h.limit=time.monotonic()-1
        self.assertIsNone(self.event(''))
        self.assertEqual(self.h.stop,'expired_before_dispatch')
        self.assertEqual(self.tab.evaluate('window.count'),0)

    def test_origin_bound_receipt_and_declared_stop(self):
        from types import SimpleNamespace
        from ideayab_engine import review_transit as tr
        url='https://fixture.invalid/app/org.example.notes'
        request=SimpleNamespace(url=url,method='GET',frame=self.tab.main_frame,
            redirected_from=None,is_navigation_request=lambda:True)
        doc=SimpleNamespace(url=url,status=200,request=request,from_service_worker=False,
                            security_details=lambda:dict(protocol='TLS 1.3'))
        view=SimpleNamespace(url=url,main_frame=request.frame)
        attest=self.x.attest(doc,view,url)
        m=dict(document=dict(attest,status=200,request_ms=1,response_ms=2),events=dict(request=1,response=1),
               host={},policy=tr.POLICY,incomplete=False,restricted_status=None,window_ms=3)
        row=dict(task=dict(provider='bazaar',target_url=url,listing_id='test',page_action='open'),
                 status='ok',attempt_id='fixture-1',runtime=dict(dispatch_at='now',transport=m),
                 public_window={'state':'more','control':{'label':'controlled'}})
        gate=dict(first='test',fallback=None,prior_unknown=None,host_sha256=fp({}),provider='bazaar',require_origin_tls=True)
        def state(**changes):
            return next(tr.transitions(gate,[dict(row,**changes)]))
        self.assertEqual(state()['verified_by'],'fixture-1')
        for k in attest:
            before=m['document'].pop(k)
            self.assertTrue(state()['halted'])
            m['document'][k]=before
        for k,value in [('from_service_worker',True),('status',403),('url',url+'/other'),
                        ('security_details',lambda:{}),('security_details',lambda:dict(protocol='TLS 1.0'))]:
            bad=SimpleNamespace(**dict(vars(doc),**{k:value}))
            self.assertRaises(ValueError,self.x.attest,bad,view,url)
        request.redirected_from=object()
        self.assertRaises(ValueError,self.x.attest,doc,view,url)
        self.assertEqual(state(status='interrupted_unknown',observed_error='ERR_CERT_INVALID')['reason'],'route_tls_failed')
        self.assertTrue(state(status='interrupted_unknown')['halted'])
        self.assertTrue(state(status='blocked')['halted'])

    def test_single_document_fence_on_offline_chrome(self):
        ctx=self.x.browser.new_context(offline=True,service_workers='block')
        self.addCleanup(ctx.close)
        tab=ctx.new_page()
        url='https://fixture.invalid/app/org.example.synthetic'
        calls=[]
        def supply(r):
            calls.append(r.request.url)
            r.fulfill(status=200,content_type='text/html',body='<main>fixture</main><iframe src="https://example.invalid/embed"></iframe>')
        ctx.route('**/*',supply)
        responses=[]
        ctx.on('response',lambda r:responses.append(r.url))
        guard=self.x.fence(ctx,tab,url)
        self.assertIsNotNone(guard)
        self.assertEqual(tab.goto(url,timeout=4500).status,200)
        self.assertEqual(tab.locator('main').inner_text(),'fixture')
        self.assertIsNone(self.x.restricted)
        self.assertEqual(calls,[url])
        with self.assertRaises(Exception):tab.goto(url+'/different',timeout=4500)
        self.assertEqual(self.x.restricted,'unapproved_navigation')
        # Chromium may retain the previous DOM or show its own error page.
        # Verify the actual invariant at the boundary rather than that UI choice.
        self.assertEqual(responses,[url])
        self.assertEqual(calls.count(url),1)

    def test_error_phrase_in_review_preserves_text_and_pagination(self):
        note='هنگام انبارگردانی خطا در دریافت کالا دیدم.'
        self.tab.locator('article p').evaluate('(p,v)=>p.textContent=v',note)
        self.bind(self.tab)
        x=self.event("""this.previousElementSibling.insertAdjacentHTML('beforeend',
          '<article class="page-module__q__review"><p>خطا در دریافت گزارش ثبت شده بود.</p></article>');
          this.innerText='نظرهای بیشتر'""")
        self.assertEqual(x['status'],'ok')
        self.assertEqual(len(x['frame']['items']),2)
        self.assertEqual(x['frame']['items'][0][0],note)
        self.assertEqual(self.tab.evaluate('window.count'),1)

    def test_review_quoting_error_cannot_hide_a_real_alert(self):
        self.tab.locator('article p').evaluate('p=>p.textContent="در ابزار خطا در دریافت داشتم"')
        self.bind(self.tab)
        x=self.event("""this.insertAdjacentHTML('beforebegin','<div role="alert">خطا در دریافت</div>')""")
        self.assertEqual(x['status'],'unavailable')
        self.assertEqual(x['ui_evidence']['count'],1)
        self.assertEqual(x['ui_evidence']['error'],'خطا در دریافت')
        self.assertEqual(self.tab.evaluate('window.count'),1)

    def test_unattributed_problem_outside_a_quote_still_rejects(self):
        from playwright.sync_api import Error
        self.tab.locator('article p').evaluate('p=>p.textContent="خطا در دریافت"')
        self.tab.evaluate("""()=>document.body.insertAdjacentHTML('beforeend',
            '<div>خطا در دریافت</div>')""")
        with self.assertRaisesRegex(Error,'unattributed error'):
            self.x.read(self.tab,self.t)

    def test_misplaced_alert_is_not_a_quotation(self):
        from playwright.sync_api import Error
        self.tab.locator('article p').evaluate("""p=>{p.textContent='خطا در دریافت';p.setAttribute('role','alert')}""")
        with self.assertRaisesRegex(Error,'unattributed error'):
            self.x.read(self.tab,self.t)

    def test_product_version_excludes_adjacent_badge_and_ignores_review_links(self):
        self.tab.locator('main > div').first.evaluate("""group=>{
            group.className='generic__tags'
            group.innerHTML='<a href="#app-changelog">نسخه ۱.۴</a><span>پرداخت درون‌برنامه‌ای</span>'
        }""")
        self.tab.locator('main').evaluate("""main=>main.insertAdjacentHTML('beforeend',
            '<aside><a href="#app-changelog">نسخه ۹.۸</a></aside>')""")
        self.assertEqual(self.x.read(self.tab,self.t)[1],'نسخه ۱.۴')

    def test_duplicate_or_hidden_version_tag_fails_closed(self):
        from playwright.sync_api import Error
        for tag in ('<a hidden href="#app-changelog">نسخه ۱.۴</a>',
                    '<a href="#app-changelog">نسخه ۱.۴</a><a href="#app-changelog">نسخه ۲.۵</a>'):
            self.tab.locator('main > div').first.evaluate(
                "(g,s)=>{g.className='generic__tags';g.innerHTML=s}",tag)
            with self.assertRaisesRegex(Error,'ambiguous version'):
                self.x.read(self.tab,self.t)

    def test_localized_error_does_not_repeat_click(self):
        x=self.event("""this.innerText='تلاش دوباره';this.insertAdjacentHTML('beforebegin','<div role="alert">خطا در دریافت دیدگاه‌ها</div>')""")
        self.assertEqual(x['status'],'unavailable')
        self.assertIn('خطا در دریافت',x['ui_evidence']['error'])
        self.assertEqual(self.tab.evaluate('window.count'),1)

    def test_persian_stars_in_the_same_tab(self):
        self.tab.locator('article').evaluate("""a=>a.insertAdjacentHTML('afterbegin',
        '<div class="page-module__q__reviewMetadata"><i role="img" aria-label="۴ از ۵ ستاره"></i></div>')""")
        self.assertEqual(self.x.read(self.tab,self.t)[5][0][1],4)

    def test_two_consecutive_pages_one_tab_no_reclick(self):
        op="""window.sequence=(window.sequence||0)+1;
          this.previousElementSibling.insertAdjacentHTML('beforeend',
            '<article class="page-module__q__review"><p>Added note '+window.sequence+'.</p></article>');"""
        x=self.event(op+"this.innerText='نظرهای بیشتر'")
        self.assertEqual(x['status'],'ok')
        self.assertEqual(len(x['frame']['items']),2)
        first=x['frame']
        self.prev=dict(public_window=dict(cursor=fp(first)),page_payload=dict(frame=first))
        self.t.update(id='3'*32,offset=2,prior_sha256=fp(self.prev),prior_cursor=fp(first),
                      prior_frame_sha256=first['sha256'])
        self.t['visible_control']['label']='نظرهای بیشتر'
        self.gate()
        y=self.event(op+"""this.innerText='همهٔ نظرها نمایش داده شد';this.disabled=true;
                     this.setAttribute('aria-label',this.innerText)""")
        self.assertEqual(y['status'],'ok')
        self.assertEqual(y['frame']['items'][:2],first['items'])
        self.assertEqual(len(y['frame']['items']),3)
        self.assertEqual(y['frame']['header'][1],first['header'][1])
        self.assertEqual(y['frame']['header'][6][0][1],public_page.BAZAAR_FINISHED)
        self.assertRaises(ValueError,self.h.invoke,self.g,lambda:None)
        self.assertEqual(self.tab.evaluate('window.sequence'),2)

    def test_post_timeout(self):
        self.h.limit=time.monotonic()+1.2
        x=self.event('')
        self.assertEqual(x['status'],'interrupted_unknown')
        self.assertEqual(self.tab.evaluate('window.count'),1)

    def test_header_and_button_after_more(self):
        x=self.event("""this.previousElementSibling.insertAdjacentHTML('beforeend','<article class="page-module__q__review"><p>Second complete note.</p></article>')
              this.innerText='همهٔ نظرها نمایش داده شد';this.disabled=true;this.setAttribute('aria-label',this.innerText)""")
        self.assertEqual(x['status'],'ok')
        self.assertEqual(len(x['frame']['items']),2)
        self.assertEqual(x['frame']['items'][1][0],'Second complete note.')
        self.assertEqual(self.tab.evaluate('window.count'),1)
        self.assertRaises(ValueError,self.h.invoke,self.g,lambda:1)
        tag,label,aria,index,disabled=x['frame']['header'][6][0]
        self.assertEqual((tag,label,aria,index,disabled),('BUTTON',public_page.BAZAAR_FINISHED,
                         public_page.BAZAAR_FINISHED,None,True))
        self.assertTrue(public_page.terminal_control('bazaar',[dict(button=True,label=label,
                        index=index,disabled=disabled)]))


    def test_expand_keeps_identity(self):
        self.tab.evaluate("""() => {
            const b = document.querySelector("button");
            b.innerText="متن کامل";
            document.querySelector("article").appendChild(b);
            document.querySelector("article p").dataset.truncated="true";
        }""")
        self.t['page_action']='expand'
        self.t['visible_control'].update(label='متن کامل',index=0)
        self.bind(self.tab)
        x=self.event("""const p=this.previousElementSibling;p.innerText='Visible note. Full sentence.';
                     delete p.dataset.truncated;this.remove()""")
        self.assertEqual(x['status'],'ok')
        self.assertEqual(len(x['frame']['items']),1)
        self.assertEqual(x['frame']['items'][0],['Visible note. Full sentence.',None,None,None,None,False])
        self.assertEqual(x['frame']['header'][6],[])
        self.assertFalse(public_page.terminal_control('bazaar',[]))
        self.assertEqual(self.tab.evaluate('window.count'),1)


    def test_two_isolated_tabs(self):
        a=self.x.probe(2,'c'*64)
        self.assertEqual(a['probe_sha256'],self.x.probe(2,'c'*64)['probe_sha256'])
        self.assertEqual(self.tab.title(),'')

    def test_chat_motion_and_reduced_preference(self):
        import base64
        from ideayab_engine import sani_wizard as wizard
        from ideayab_engine.presence import verified
        page = self.tab
        page.set_viewport_size(dict(width=360,height=780))
        page.emulate_media(reduced_motion='no-preference')
        def frames(selector, expected):
            target = page.locator(selector)
            target.wait_for(state='visible')
            target.evaluate('e=>e.decode()')
            self.assertTrue(target.evaluate('(e,p)=>e.currentSrc.startsWith(p)', 'data:image/'+expected+';'))
            box = target.bounding_box()
            self.assertTrue(box and box['width'] > 64 and box['height'] > 64)
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            sample=lambda:page.screenshot(clip=box,animations='allow')
            first=sample()
            for _ in range(3):
                page.wait_for_timeout(108)
                if first!=sample():
                    return True
            return False
        # A synthetic message surface. Only the image pixels can change in this clip.
        data=base64.b64encode(verified('wave','gif')[1]).decode('ascii')
        page.set_content(f'<article dir="rtl"><img alt="سلام سانی" src="data:image/gif;base64,{data}"><p>ایده را بررسی کنیم</p></article>')
        self.assertTrue(frames('article img','gif'))
        page.set_content(wizard.render(wizard.snapshot(state='thinking')))
        self.assertTrue(frames('img.sani','webp'))
        page.emulate_media(reduced_motion='reduce')
        # The browser may still be replacing the animated source when decode starts.
        page.wait_for_function("""() => {
            const im=document.querySelector('img.sani')
            return im.complete && im.naturalWidth>0 && im.currentSrc.startsWith('data:image/png;')
        }""",timeout=4000)
        page.locator('img.sani').evaluate('e=>e.decode()')
        self.assertFalse(frames('img.sani','png'))
        self.assertFalse(page.evaluate('performance.getEntriesByType("resource").some(r=>/^https?:/.test(r.name))'))

    def test_gallery_controls_and_accessibility(self):
        from ideayab_engine.sani_gallery import gallery
        page=self.tab
        page.emulate_media(reduced_motion='no-preference')
        page.set_content(gallery('en'))
        buttons=page.get_by_role('button')
        self.assertEqual(buttons.count(),8)
        for i in range(8):
            b=buttons.nth(i)
            b.click()
            active=page.locator('#show img')
            active.evaluate('e=>e.decode()')
            self.assertEqual(active.evaluate('e=>e.naturalWidth'),240)
            self.assertEqual(b.get_attribute('aria-pressed'),'true')
            self.assertIn(page.locator('#show b').inner_text(), b.inner_text())
            self.assertEqual(page.locator('[aria-pressed="true"]').count(),1)
        # Each local document opens in its own global scope.
        page=page.context.new_page()
        page.emulate_media(reduced_motion='reduce')
        page.set_viewport_size(dict(width=320,height=700))
        page.set_content(gallery())
        page.get_by_role('button').nth(3).press('Enter')
        active=page.locator('#show img')
        active.evaluate('e=>e.decode()')
        self.assertTrue(active.evaluate('e=>e.currentSrc.startsWith("data:image/png;")'))
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.assertEqual(page.locator('#show b').inner_text(),'پژوهش')

if __name__=='__main__':unittest.main(verbosity=2)
