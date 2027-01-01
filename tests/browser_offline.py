"""Real installed Chromium, synthetic DOM only. No external URL or store access."""
import os
import shutil
from ideayab_engine import secure_io, public_page
from pathlib import Path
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
