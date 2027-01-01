"""Installed CLI and both public HTML routes. No external traffic or real records."""
import json
import os
from pathlib import Path
import ssl
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from ideayab_engine import (competitors, portable, transport, public_page, browser_setup,
                            review_campaign, review_transit, readiness, research110)
from ideayab_engine.models import fingerprint

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/'skill'/'ideayab'
STORES = ('bazaar','myket')


def synthetic():
    return json.loads((SKILL/'examples/config.json').read_text(encoding='utf-8'))


def html(store, label, url, *,control=True):
    desc = ('Shop inventory ledger for a shopkeeper to manage inventory and calculate stock levels.'
            ' Shops can reconcile the warehouse and export counts. ' + label + ' offers stock count and barcode scanning.')
    obj = {'@type':'SoftwareApplication','name':label,'url':url,'description':desc,
           'applicationCategory':'BusinessApplication','softwareVersion':'1.4',
           'aggregateRating':{'ratingValue':4.2,'reviewCount':9}}
    head = '<script type="application/ld+json">'+json.dumps(obj)+'</script><main><h1>'+label+'</h1>'
    rows = ''
    for star in range(1,6):
        text = f'{label} experience {star}. The shopkeeper needs to compare inventory counts offline.'
        if store=='bazaar':
            rows+=('<article class="page-module__test__review"><div class="page-module__test__reviewMetadata">'
                   f'<span class="rhyme-star-rating" role="img" aria-label="{star} of 5"></span></div><p>{text}</p></article>')
        else:
            rows+=('<div class="comment-box"><div class="avatar-wrapper"><span class="rating-stars">'+
                   '★'*star+'</span></div><p>'+text+'</p></div>')
    if store=='bazaar':
        more='<button type="button">همه نظرها</button>' if control else ''
        return (head+'<section class="page-module__test__descriptionCard"><div id="app-description">'+desc+
                '</div></section><section id="reviews" aria-labelledby="app-reviews-heading">'
                '<h2 id="app-reviews-heading">نظرات و امتیازها</h2><div class="page-module__test__reviewList">'+
                rows+'</div>'+more+'</section></main>')
    return (head+'<div class="description-wrapper">'+desc+'</div><div class="user-review-wrapper">'
            '<div class="rating-title">نظرات و امتیازها <span>۹ نظر</span></div><div class="comment-wrapper">'+
            rows+'</div></div></main>')


def fixtures(config, blocked=None):
    data = {}
    for store in STORES:
        q = competitors.search_url(store,config['intake']['idea'])
        pkg='org.example.stock.'+store
        label='Ledger '+store.capitalize()
        link=competitors.app_url(store,pkg)
        card=(f'<a class="rhyme-app-item__details" href="/app/{pkg}"><img alt="{label}"/><span>{label}</span></a>'
              if store=='bazaar' else f'<a class="app-detail-link" href="/app/{pkg}" title="{label}"><p>{label}</p></a>')
        data[q]=dict(body=card) if blocked!=store else dict(status='blocked',http_status=429,reason='access_or_rate_limit')
        data[link]=dict(body=html(store,label,link))
    return dict(schema_version=1,dataset='synthetic',responses=data)


class Routes(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name).resolve()
        self.case=self.folder/'گزارش'
        self.env=os.environ.copy()
        for key in ('IDEAYAB_TRUST_DIR','PYTHONPATH'):
            self.env.pop(key,None)
        self.env.update(IDEAYAB_OUTPUT_ROOT=str(self.folder),PYTHONIOENCODING='utf-8')
        self.config=synthetic()
        self.file=self.save('config.json',self.config)

    def save(self,name,doc):
        f=self.folder/name
        f.write_text(json.dumps(doc),encoding='utf-8')
        return f

    def cli(self,*args,rc=0,standalone=False):
        entry=['-I','-S','-B',SKILL/'sani.py'] if standalone else ['-B','-m','ideayab_engine']
        result=subprocess.run([sys.executable,*entry,*args],cwd=self.folder,env=self.env,
                              capture_output=True,timeout=90)
        self.assertEqual(result.returncode,rc, (result.stderr+result.stdout)[:380])
        return json.loads(result.stdout or result.stderr) if result.stdout or result.stderr else None

    def simulate(self,blocked=None,wrong=False):
        f=self.save('map.json',fixtures(self.config,blocked))
        plan=self.cli('market-plan',self.file,'--workspace',self.case)
        return self.cli('market-research',self.file,'--fixtures',f,'--workspace',self.case,
                        '--public-access-confirmed','--approve-plan',
                        'a'*64 if wrong else plan['approval_sha256'],rc=2,standalone=True)

    def test_driver_absence_does_not_stop_both_routes(self):
        doctor=self.cli('sani-doctor','--workspace',self.case,standalone=True)
        self.assertEqual(doctor['interactive']['driver'],'no_site')
        self.assertFalse(doctor['grants_authority'])
        self.assertEqual(doctor['stores']['myket']['discovery'],'PLAN_READY')
        self.assertEqual(doctor['stores']['bazaar']['http_health'],'UNKNOWN')
        report=self.simulate()
        self.assertEqual(report['stage_attempts'],dict(discovery=2,profile=2))
        info=report['public_coverage']
        self.assertEqual(info['acquisition'],'offline_fixture')
        self.assertEqual(info['retained_texts'],10)
        for key in STORES:
            x=info['stores'][key]
            self.assertEqual((x['pages'],x['full_texts'],x['verified_ends']),({'page_read':1},5,0))
        self.assertEqual(info['stores']['bazaar']['controls'],1)
        self.assertEqual(info['stores']['myket']['controls'],0)
        raw=(self.case/'public-reviews.jsonl').read_text(encoding='utf-8').splitlines()
        for store in STORES:
            rows=[r for r in map(json.loads,raw) if r['source']==store]
            self.assertEqual(sorted(r['stars'] for r in rows),[1,2,3,4,5])
            self.assertTrue(all(not r['version'] and not r['published_at'] for r in rows))

    def test_partial_inventory_is_repeatable_and_read_only(self):
        self.simulate()
        anchor=(self.case/'checkpoints/current.json').read_bytes()
        first=self.cli('market-coverage','--workspace',self.case)
        self.assertEqual(len(first['listings']),2)
        self.assertNotEqual(first['presentation']['pose'],'celebrate')
        self.assertFalse(first['presentation']['grants_authority'])
        self.assertEqual(first['inventory_sha256'],fingerprint(first['listings']))
        self.assertFalse(first['complete_market'] or first['dispatch_authorized'] or first['replay_allowed'])
        out=self.folder/'پیگیری.json'
        self.cli('market-coverage','--workspace',self.case,'--output',out,rc=0)
        self.assertEqual(first,json.loads(out.read_bytes()))
        self.assertEqual(anchor,(self.case/'checkpoints/current.json').read_bytes())
        self.cli('market-coverage','--workspace',self.case,'--output',out,rc=2)
        self.cli('market-coverage','--workspace',self.case,'--output',self.case/'notes.json',rc=2)
        self.assertFalse((self.case/'notes.json').exists())

    def test_wrong_approval_rejected_before_collection(self):
        fail=self.simulate(wrong=True)
        self.assertEqual(fail['reason'],'explicit exact initial plan approval required')
        self.assertFalse((self.case/'market-report.json').exists())

    def test_each_store_stops_on_restriction(self):
        for store in STORES:
            self.case=self.folder/store
            r=self.simulate(blocked=store)
            self.assertIn(store,r['blocked_providers'])
            self.assertEqual(r['public_coverage']['stores'][store]['attempts'],1)

    def test_absent_browser_blocks_only_interaction(self):
        x=self.cli('sani-doctor','--workspace',self.case,'--browser',self.folder/'missing',
                   '--probe-browser',rc=2)
        self.assertFalse(x['interactive']['executable_found'])
        self.assertEqual(x['http_plan'],'PLAN_READY')
        self.assertFalse(x['automatic_fallback'] or x['grants_authority'])
        self.assertEqual(x['store_requests'],0)

    def test_setup_preview_refuses_existing_target_and_short_flags(self):
        target=self.folder/'driver'
        self.assertEqual(self.cli('sani-browser-setup','--runtime',target)['status'],'PREVIEW')
        self.cli('sani-browser-setup','--runtime',target,'--inst',rc=2)
        self.assertFalse(target.exists())
        target.mkdir()
        with patch.object(browser_setup,'_run') as call:
            self.assertEqual(browser_setup.prepare(target,True)['reason'],'destination')
            self.assertFalse(call.called)

    def test_driver_status_does_not_grant_health(self):
        with patch.object(readiness,'driver',return_value=('driver_missing',None)):
            result=readiness.inspect(self.case)
        self.assertEqual(result['interactive']['reason'],'driver_missing')
        for s in result['stores'].values():
            self.assertEqual((s['http_health'],s['browser_health']),('UNKNOWN','UNKNOWN'))

    def test_no_hidden_or_invented_end(self):
        for key in STORES:
            nav=public_page.navigation(key,[],[],None)
            self.assertEqual(nav['state'],'no_public_next_observed')
            self.assertFalse(public_page.terminal_control(key,[]))
        self.assertFalse(public_page.terminal_control('myket',[
            dict(label=public_page.BAZAAR_FINISHED,button=True,disabled=True,index=None)]))

    def test_each_native_route_rejects_foreign_subject_or_click(self):
        for source in STORES:
            for stage in ('profile','discovery','exploration'):
                rec=dict(task=dict(stage=stage,provider=source,page_action='more'),execution_kind='native_http')
                with self.assertRaises(ValueError):
                    portable.PublicHTTP().open(rec,'https://example.invalid','html',None)
        self.assertRaises(ValueError,competitors.search_url,'bazaar','test',1)
        self.assertIn('page=1',competitors.search_url('myket','test',1))

    def test_unknown_signals_have_no_retry_or_private_detail(self):
        for cause,code in [(socket.gaierror(),'name_resolution'),(ssl.SSLCertVerificationError(),'tls_verification'),
                           (TimeoutError(),'timeout'),(ConnectionResetError(),'connection_reset')]:
            self.assertEqual(transport.signal(URLError(cause)),code)
            r=portable.quarantine(transport.Result('unavailable',reason='transport_error',
                                                   retryable=True,transport_signal=code))
            self.assertEqual(r.reason,'unknown_send_quarantined')
            self.assertFalse(r.retryable)
            self.assertEqual(r.transport_signal,code)
        self.assertEqual(transport.signal(URLError('untrusted')),'transport_unknown')
        self.assertEqual(review_transit.browser_error(ConnectionError('net::ERR_CONNECTION_RESET (private)')),
                         'ERR_CONNECTION_RESET')
        self.assertEqual(review_transit.browser_error(Exception('PRIVATE')),'unclassified')

    def test_native_interrupted_stops_before_second_send(self):
        # Enter the native branch with a synthetic case, intercept at the
        # transport boundary, never send a request. Not a source observation.
        cfg=synthetic()
        cfg['intake']['dataset']='real'
        opts=dict(confirmed=True,approved_plan=research110.plan(cfg)['approval_sha256'])
        with patch('urllib.request.OpenerDirector.open',side_effect=URLError(ConnectionResetError())) as call:
            first=research110.run(cfg,self.case,**opts)
            self.assertEqual(call.call_count,1)
            self.assertEqual(first['stop_reason'],'unknown_send_quarantined')
            self.assertEqual(len(first['receipts']),1)
            self.assertEqual(first['receipts'][0]['transport_signal'],'connection_reset')
            second=research110.run(cfg,self.case,**opts)
            self.assertEqual(second['receipts'], first['receipts'])
            self.assertEqual(call.call_count,1)
        item=self.cli('market-coverage','--workspace',self.case)
        self.assertEqual(sum(s['attempts_without_confirmed_response'] for s in item['stores'].values()),1)
        self.assertFalse(item['dispatch_authorized'])

    def test_myket_cannot_inherit_bazaar_actions(self):
        lid='myket:org.example.stock'
        scope=dict(review_set=True,providers=['myket'],review_campaign=dict(
            policy=review_campaign.VERSION,actions=['open'],listings=[lid],elapsed_seconds=60,
            session_limit=1,expires_at='2035-01-01T10:00:00+00:00'))
        tasks=[dict(listing_id=lid,page_action='open')]
        self.assertEqual(review_campaign.scope(scope,tasks),tasks)
        for action in ('more','expand'):
            scope['review_campaign']['actions']=['open',action]
            self.assertRaisesRegex(ValueError,'unsupported public actions',review_campaign.scope,scope,tasks)

    def test_isolated_browser_input_does_not_change_output_boundary(self):
        binary=Path(sys.executable).resolve()
        with patch.dict(os.environ,IDEAYAB_OUTPUT_ROOT=str(self.folder)):
            self.assertEqual(readiness.locate(binary)[1],binary)
            self.assertTrue(portable.inventory(binary)['routes']['playwright']['executable_supplied'])
            self.assertIsNone(readiness.locate('relative/unknown.exe')[1])
            with self.assertRaises(ValueError):
                readiness.secure_io.checked(binary)

class RouteHealth(unittest.TestCase):
    """No sockets, no live approvals, no secrets. Exercise the installed engine."""
    def setUp(self):
        from ideayab_engine import review_route as route,review_campaign as rc
        self.route=route
        self.now=rc.utc()
        self.plan=dict(approval_sha256='e'*64,delivery=dict(
            routes=route.policy('auto','native',2),reviews={'bazaar':{}},
            issued_at=(self.now-__import__('datetime').timedelta(seconds=30)).isoformat(),
            expires_at=(self.now+__import__('datetime').timedelta(hours=1)).isoformat()))
        self.spec=dict(requests=17,seconds=700,wall_seconds=900,records=1800,bytes=8000000)

    def test_explicit_control_is_inside_cap(self):
        r=self.route.estimate(self.spec,'bazaar',profiles=8)
        self.assertEqual(r['minimum_store_actions'],16)
        self.assertEqual(r['shortfall'],0)
        self.assertEqual(r['available_after_probe']['requests'],16)
        self.assertFalse(r['end_guaranteed'])
        small=self.route.estimate(dict(self.spec,requests=14),'bazaar',profiles=8)
        self.assertEqual(small['shortfall'],3)
        self.assertRaises(ValueError,self.route.available,dict(self.spec,requests=2),'bazaar')

    def test_reestimate_actual_queue(self):
        r=self.route.estimate(self.spec,'bazaar',[dict(page_action='open',visible_control=None),
               dict(page_action='open',visible_control={'index':1})])
        self.assertEqual(r['minimum_store_actions'],4)
        self.assertEqual(r['cost_by_operation']['estimated_actions'],{'open':2,'expand':1,'more':1})

    def test_transport_choice_is_pre_dispatch_and_host_bound(self):
        from ideayab_engine.handoff import SIGNALS
        route=self.plan['delivery']['routes']
        caps=dict(host='native',slots=2,queue='q',checked=self.now.isoformat(),
                  signals=dict.fromkeys(SIGNALS,'SUPPORTED'))
        self.assertEqual(self.route.choose(route,caps,'q',2),'handoff')
        self.assertEqual(self.route.choose(route,caps,'other',2),'local')
        self.assertEqual(self.route.choose(route,dict(caps,slots=1),'q',2),'local')
        caps['signals']['tls']='UNKNOWN'
        self.assertEqual(self.route.choose(dict(route,mode='handoff'),caps,'q',2),'hold')
        self.assertRaises(ValueError,self.route.select,dict(route,mode='local'),True)
        self.assertRaises(ValueError,self.route.policy,'auto','https://invalid.example/',2)

    def test_control_slot_and_rejection_are_durable(self):
        import tempfile
        from pathlib import Path
        route=self.route
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch.dict('os.environ',{'IDEAYAB_OUTPUT_ROOT':str(root)}):
                ticket=route.issue(root,self.plan,'a'*64,'bazaar',['first'],'local')
                result=route.finish(root,ticket,dict(status='HOLD',reason='timeout'),'0'*64)
                self.assertRaises((ValueError,FileExistsError),route.issue,root,self.plan,'b'*64,'bazaar',['second'],'local')
                self.assertRaises((ValueError,FileExistsError),route.finish,root,ticket,{},'0'*64)
                self.assertRaises(ValueError,route.validate_proof,result,self.plan,'a'*64,'bazaar',['first'],'local')

    def test_bounded_tls_document_requires_a_verified_origin_status_and_size(self):
        from unittest.mock import MagicMock
        route=self.route
        for code,redirect,size,protocol,expected in (
                (200,False,1200,'TLS 1.3','PASS'), (429,False,1200,'TLS 1.3','HOLD'),
                (200,True,1200,'TLS 1.3','HOLD'), (200,False,262145,'TLS 1.2','HOLD'),
                (200,False,1024,'TLS 1.0','HOLD')):
            with self.subTest(code=code,redirect=redirect,size=size,protocol=protocol):
                host=MagicMock()
                ctx=host.browser.new_context.return_value
                tab=ctx.new_page.return_value
                ctx.pages=[tab]
                gate=ctx.new_cdp_session.return_value
                gate.send.return_value={'frameTree':{'frame':{'id':'main'}}}
                req=dict(frameId='main',requestId='ONE',resourceType='Document',
                         request=dict(url=route.CONTROL['url'],method='GET'))
                tab.title.return_value='Accordion Example'
                doc=MagicMock(status=code)
                doc.security_details.return_value=dict(protocol=protocol)
                doc.request.sizes.return_value=dict(responseBodySize=size)
                doc.url=tab.url=route.CONTROL['url']
                def goto(url,**opts):
                    self.assertEqual(url,route.CONTROL['url'])
                    self.assertLessEqual(opts['timeout'],15000)
                    pause=gate.on.call_args.args[1]
                    pause(req)
                    pause(dict(req,requestId='IMG',resourceType='Image'))
                    if redirect:
                        pause(dict(req,requestId='TWO',redirectedRequestId='ONE'))
                    return doc
                tab.goto.side_effect=goto
                check=route.tls_check(host)
                self.assertEqual(check['status'],expected)
                self.assertEqual(check['requests'],1)
                self.assertEqual(check['store_health'],'UNKNOWN')
                self.assertEqual(check['store_requests'],0)
                sent=[c.args[1]['requestId'] for c in gate.send.call_args_list if c.args[0]=='Fetch.continueRequest']
                denied=[c.args[1]['requestId'] for c in gate.send.call_args_list if c.args[0]=='Fetch.failRequest']
                self.assertEqual(sent,['ONE'])
                self.assertEqual(denied,['IMG','TWO'] if redirect else ['IMG'])
                ctx.close.assert_called_once()

    def test_failed_control_cannot_authorize_store(self):
        from unittest.mock import MagicMock
        host=MagicMock()
        page=host.browser.new_context.return_value.new_page.return_value
        page.goto.side_effect=RuntimeError('net::ERR_CERT_AUTHORITY_INVALID [sensitive]')
        result=self.route.tls_check(host)
        self.assertEqual(result['status'],'HOLD')
        self.assertEqual(result['reason'],'ERR_CERT_AUTHORITY_INVALID')
        self.assertNotIn('sensitive',str(result))
        self.assertEqual(result['store_requests'],0)
        self.assertFalse(host.browser.new_context.call_args.kwargs.get('ignore_https_errors',False))
        page.goto.assert_called_once()

    def test_unknown_stops_same_target_and_defers_everything_except_one_other_open(self):
        from ideayab_engine.review_transit import transitions, POLICY
        from ideayab_engine.models import fingerprint
        check=dict(provider='bazaar',prior_unknown=None,first='a',fallback='b',host_sha256=fingerprint({}))
        error=dict(status='interrupted_unknown',attempt_id='e',task=dict(provider='bazaar',listing_id='a',page_action='open'),
                   runtime=dict(dispatch_at='time'),observed_error='ERR_EMPTY_RESPONSE')
        b=dict(error,task=dict(error['task'],listing_id='b'),attempt_id='other')
        self.assertEqual(list(transitions(check,[error]))[-1]['pending'],'b')
        self.assertEqual(list(transitions(check,[error,error]))[-1]['reason'],'route_scope_mismatch')
        self.assertEqual(list(transitions(check,[error,b]))[-1]['reason'],'route_unknown_limit')
        accepted=dict(b,status='ok',public_window={'state':'more','control':{'label':'x'}},
          runtime=dict(dispatch_at='time',transport=dict(policy=POLICY,host={},incomplete=False,restricted_status=None,
              document=dict(status=200,request_ms=1,response_ms=10),window_ms=12,events=dict(request=1,response=1))))
        verified=list(transitions(check,[error,accepted]))[-1]
        self.assertEqual(verified['verified_by'],'other')
        self.assertIsNone(verified['pending'])
        self.assertTrue(list(transitions(check,[dict(error,status='blocked')]))[-1]['halted'])
        self.assertEqual(list(transitions(check,[dict(error,observed_error='ERR_CERT_AUTHORITY_INVALID')]))[-1]['reason'],
                         'route_tls_failed')

    def test_restriction_is_not_cross_store_permission(self):
        s=dict(status='awaiting_user',selection=None,inflight=None,blocked_providers=['bazaar'],
               unavailable_providers=[],stop_reason='source_access_restricted',
               receipts=[dict(status='blocked',task=dict(provider='bazaar',page_action='open'))],
               research110=dict(batches=[{}]))
        self.assertFalse(self.route.permitted(s,'bazaar'))
        self.assertTrue(self.route.permitted(s,'myket'))
        s['inflight']={'pending':True}
        self.assertFalse(self.route.permitted(s,'myket'))

    def test_managed_reader_is_exactly_the_bundled_chromium_reader(self):
        from ideayab_engine.review_supervisor import READER
        module=(SKILL/'references'/'visible-dom.mjs').read_text(encoding='utf-8')
        self.assertIn('tab.playwright.evaluate('+READER+',store)',module)
        self.assertEqual(module.count('export async function readVisible('),1)

    def test_summary_is_neither_a_rating_nor_a_pager_nor_a_terminal(self):
        from ideayab_engine import public_page
        original=html('myket','Ledger','https://myket.ir/app/org.example.stock')
        summary=('<div class="review-summary-wrapper"><button>همه نظرات</button>'
                 '<span role="status">همهٔ نظرها نمایش داده شد</span><span class="expand-btn">بیشتر</span></div>')
        extra=original.replace('<div class="comment-wrapper">',summary+'<div class="comment-wrapper">')
        parse=lambda body:public_page.Sections('myket','org.example.stock',body)
        self.assertEqual(list(parse(original).visible()),list(parse(extra).visible()))
        self.assertEqual(parse(extra).navigation()['state'],'no_public_next_observed')
        self.assertEqual(parse(extra).controls,[])


if __name__=='__main__':
    unittest.main(verbosity=2)
