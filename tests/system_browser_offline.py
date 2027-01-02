"""Offline only. Chromium renders synthetic UI; no store request, account or real certificate."""
import hashlib
import os
import ssl
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

from ideayab_engine import system_browser as sb, review_route as rr
from ideayab_engine.models import fingerprint as fp


class BoundHTTP(unittest.TestCase):
    def setUp(self):
        self.tab=SimpleNamespace(main_frame=object())
        self.url='https://cafebazaar.ir/app/org.example.synthetic'
        self.req=SimpleNamespace(method='GET',frame=self.tab.main_frame,resource_type='document',
            url=self.url,redirected_from=None,is_navigation_request=lambda: True,
            headers={'user-agent':'test'})
        self.v=sb.VerifiedWindow(self.tab,self.url,'open',100,time.monotonic()+20,lambda:True,sb.identity())
        self.r=Mock(request=self.req)
        self.addCleanup(self.v.seal)

    def test_url_and_role(self):
        self.assertTrue(sb.public_resource(self.req,self.tab,self.url,'open'))
        for url in (self.url+'2','https://cafebazaar.ir.example.org/app/org.example.synthetic',
                    'http://cafebazaar.ir/app/org.example.synthetic','https://user@cafebazaar.ir/app/x'):
            self.req.url=url
            self.assertFalse(sb.public_resource(self.req,self.tab,self.url,'open'))
        self.req.url=self.url
        self.req.method='POST'
        self.assertFalse(sb.public_resource(self.req,self.tab,self.url,'open'))
        self.req.method='GET'
        self.req.redirected_from='untrusted'
        self.assertFalse(sb.public_resource(self.req,self.tab,self.url,'open'))

    def test_host_changed_and_limits(self):
        self.assertRaises(ValueError,sb.VerifiedWindow,self.tab,self.url,'open',9,time.monotonic()+1,lambda:True,{})
        self.assertRaises(ValueError,rr.policy,'system','remote',1,[],fp(0))
        self.assertRaises(ValueError,rr.policy,'system',None,1)
        policy=rr.policy('system',None,1,[],fp(0))
        self.assertEqual(rr.choose(policy,{},'q',1),'local')
        self.assertFalse(rr.origin(policy,'bazaar'))
        self.assertFalse(policy['cross_route_after_dispatch'])
        self.assertEqual(policy['wire_limits']['check'],1)
        self.assertFalse(policy['retry'])

    def test_changed_top_level_navigation_is_fatal(self):
        self.req.url+='?different'
        with patch.object(self.v,'read',side_effect=AssertionError) as send:
            self.v.handle(self.r)
            send.assert_not_called()
        self.assertEqual(self.v.error,'unapproved_navigation')
        self.r.abort.assert_called_once()

    def test_one_explicit_control_amendment(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from datetime import timedelta
        from copy import deepcopy
        from ideayab_engine import review_campaign as rc
        now=rc.utc()
        sig='a'*64
        cfg=dict(approval_sha256='0'*64,delivery=dict(issued_at=(now-timedelta(minutes=1)).isoformat(),
            expires_at=(now+timedelta(minutes=30)).isoformat(),
            reviews={'bazaar':dict(requests=7,records=1200,seconds=360,wall_seconds=720,bytes=9_000_000)},
            routes=rr.policy('system',None,1,binding=sig)))
        q='1'*64
        ids=['bazaar:org.example.app']
        with TemporaryDirectory() as d:
            root=Path(d)
            make=lambda k:rr.issue(root,cfg,q,'bazaar',ids,'local',k)
            first=make(None)
            doc=dict(protocol='TLS 1.3',origin_sha256=fp(rr.CONTROL['url']),document_sha256='4'*64)
            wire=dict(version=sb.VERSION,calls=1,maximum=1,body_bytes=32,error='unapproved_navigation',
                      denied=None,tls_verify_code=None,document=doc)
            obs=dict(system_https=wire,requests=1,elapsed_ms=500,store_requests=0,replay=False,
                     response_bytes=32,status='HOLD',reason='unapproved_navigation',store_health='UNKNOWN')
            prev=rr.finish(root,first,obs,sig,'3'*64)
            offer=rr.amendment_for(root,cfg,q,'bazaar',ids)
            self.assertEqual(offer['plan']['remaining']['requests'],5)
            self.assertEqual(offer['plan']['remaining']['bytes'],9_000_000-2*262144)
            for bad in ({'reason':'unknown'}, {'store_requests':1}, {'status':'PASS'},
                        {'system_https':dict(wire,denied=429)}, {'system_https':dict(wire,document=None)}):
                changed=dict(prev,measurement=dict(obs,**bad))
                self.assertRaises(ValueError,rr.amendment,cfg,q,'bazaar',ids,changed)
            self.assertRaises(ValueError,rr.amendment_for,root,cfg,q,'bazaar',['bazaar:org.example.other'])
            self.assertRaises(ValueError,make,None)
            self.assertRaises(ValueError,make,'f'*64)
            second=make(offer['approval_sha256'])
            self.assertRaises(ValueError,make,offer['approval_sha256'])
            valid=dict(obs,system_https=dict(wire,error=None),reason='verified_https_document',
                       status='PASS',http=200,protocol=doc['protocol'])
            done=rr.finish(root,second,valid,sig,'4'*64)
            rr.validate_proof(done,cfg,q,'bazaar',ids,'local',fresh=True)
            forged=deepcopy(done)
            forged['ticket']['amendment']['plan']['remaining']['requests']+=1
            self.assertRaises(ValueError,rr.validate_proof,forged,cfg,q,'bazaar',ids,'local')
            self.assertRaises(ValueError,rr.validate_proof,done,cfg,'4'*64,'bazaar',ids,'local')
            self.assertRaises(ValueError,make,offer['approval_sha256'])
            rec=dict(delivery_policy=cfg['delivery'],receipts=[dict(status='ok',
                     task=dict(provider='bazaar',stage='profile'),budget_authority=cfg)])
            state=rr.report_status(root,rec)['bazaar']
            self.assertEqual((state['tls'],state['control_reserved'],state['control_requests']),('pass',2,2))

    def test_cert_failure_is_not_a_new_grant(self):
        with patch.object(self.v,'read',side_effect=ssl.SSLCertVerificationError('certificate details redacted')) as f:
            self.v.handle(self.r)
            self.v.handle(self.r)
            self.assertEqual(f.call_count,1)
        x=self.v.seal()
        self.assertEqual(x['error'],'ERR_CERT_AUTHORITY_INVALID')
        self.assertNotIn('certificate details',str(x))
        self.assertFalse(self.r.fulfill.called)

    def test_failed_or_expired_end_no_io(self):
        for active,left in ((False,20),(True,-1)):
            with patch.object(self.v,'read',side_effect=AssertionError) as f:
                self.v.active=lambda:active
                self.v.deadline=time.monotonic()+left
                self.v.handle(self.r)
                self.assertEqual(f.call_count,0)

    def test_http_failure_preserves_status_without_request_data(self):
        conn=Mock()
        conn.sock.server_hostname='cafebazaar.ir'
        conn.sock.version.return_value='TLSv1.3'
        conn.sock.getpeercert.return_value=b'unit-test'
        conn.getresponse.return_value.status=503
        conn.getresponse.return_value.getheader.return_value='30'
        with patch.object(self.v,'connection',return_value=conn):
            self.v.handle(self.r)
            self.v.handle(self.r)
        self.assertEqual(conn.request.call_count,1)
        self.assertEqual(self.v.seal()['http_failure'],
                         dict(status=503,step='document',origin='unknown',retry_after='30'))
        self.assertFalse(self.r.fulfill.called)

    def test_restriction_and_ceiling(self):
        conn=Mock()
        conn.sock.server_hostname='cafebazaar.ir'
        conn.sock.version.return_value='TLSv1.3'
        conn.sock.getpeercert.return_value=b'unit-test'
        conn.getresponse.return_value.status=429
        with patch.object(self.v,'connection',return_value=conn):
            self.v.handle(self.r)
            self.v.handle(self.r)
            self.assertEqual(conn.request.call_count,1)
            self.assertEqual(self.v.block,429)
        self.assertFalse(self.r.fulfill.called)
        self.assertFalse(sb.summary_valid(dict(version=sb.VERSION,calls=5,body_bytes=1,maximum=4),'more'))


    def test_anonymous_public_click_is_separately_bound(self):
        self.tab.url=self.url
        self.req.method='POST'
        self.req.resource_type='fetch'
        self.req.is_navigation_request=lambda:False
        self.req.headers.update({'content-type':'text/plain;charset=UTF-8',
            'next-action':'a'*40,'accept':'text/x-component'})
        self.req.post_data_buffer=b'["org.example.synthetic",2]'
        self.assertFalse(sb.public_resource(self.req,self.tab,self.url,'more'))
        self.assertIsNone(sb.public_click(self.req,self.tab,self.url,'more'))
        self.assertIsNotNone(sb.public_click(self.req,self.tab,self.url,'open'))
        with patch.object(self.v,'read',return_value=(200,{},b'ok')) as send:
            self.v.op='more'
            self.v.handle(self.r)
            send.assert_not_called()
            self.v.public_ui=sb.PUBLIC_UI
            self.v.handle(self.r)
            self.v.handle(self.r)
            send.assert_called_once()
        self.assertEqual(self.v.skipped['post_duplicate'],1)
        for x in (b'["another.package",2]',b'["org.example.synthetic","delete",2]',
                  b'{"package":"org.example.synthetic","rating":1,"write":true}',b'"oops"',b'{}'):
            self.req.post_data_buffer=x
            self.assertEqual(sb.public_click(self.req,self.tab,self.url,'more'),'arguments')
        self.req.post_data_buffer=b'["org.example.synthetic",2]'
        self.req.headers['authorization']='fixture'
        self.assertEqual(sb.public_click(self.req,self.tab,self.url,'more'),'header')
        self.req.url='https://example.invalid/reviews'
        self.assertEqual(sb.public_click(self.req,self.tab,self.url,'more'),'origin')

    def test_public_list_requires_explicit_origin_and_preflight(self):
        self.tab.url=self.url
        self.req.method='POST'
        self.req.url='https://api.cafebazaar.ir/reviews/list'
        self.req.resource_type='fetch'
        self.req.is_navigation_request=lambda:False
        self.req.headers.update({'content-type':'application/json','origin':'https://cafebazaar.ir'})
        self.req.post_data_buffer=b'{"package":"org.example.synthetic","page":1}'
        click=lambda:sb.public_click(self.req,self.tab,self.url,'more',sb.PUBLIC_LIST)
        self.assertEqual(sb.public_click(self.req,self.tab,self.url,'more'),'origin')
        self.assertIsNone(click())
        old=self.req.url
        for bad in (old+'?token=secret',old.replace('.ir/','.ir.invalid/'),old+'/publish',old+'/delete'):
            self.req.url=bad
            self.assertIsNotNone(click())
        self.req.url=old
        for bad in (b'{"package":"org.example.synthetic","rating":5}',b'{"package":"org.example.synthetic","write":2}'):
            self.req.post_data_buffer=bad
            self.assertIsNotNone(click())
        self.req.post_data_buffer=b'{"package":"org.example.synthetic","page":1}'
        self.v.op='more';self.v.public_ui=sb.PUBLIC_LIST
        with patch.object(self.v,'read',side_effect=[(204,{},b''),(200,{},b'[]')]) as send:
            self.v.handle(self.r)
            self.assertEqual(send.call_count,2)
            self.assertTrue(send.call_args_list[0].kwargs.get('preflight'))
            self.assertEqual(self.v.count,2)
        permissions={'access-control-allow-origin':'https://cafebazaar.ir',
                     'access-control-allow-methods':'POST, GET','access-control-allow-headers':'Content-Type'}
        self.assertTrue(sb.cors_read(permissions,True))
        for x in permissions:
            self.assertFalse(sb.cors_read({**permissions,x:'no'},True))

    def test_preflight_denied_never_sends_body(self):
        self.tab.url=self.url
        self.req.method='POST'
        self.req.url='https://api.cafebazaar.ir/comments/list'
        self.req.resource_type='fetch'
        self.req.is_navigation_request=lambda:False
        self.req.headers.update({'content-type':'application/json','origin':'https://cafebazaar.ir'})
        self.req.post_data_buffer=b'{"package":"org.example.synthetic","page":2}'
        self.v.op='more';self.v.public_ui=sb.PUBLIC_LIST
        conn=Mock()
        conn.sock.server_hostname='api.cafebazaar.ir'
        conn.sock.version.return_value='TLSv1.3'
        conn.sock.getpeercert.return_value=b'test'
        conn.getresponse.return_value.status=403
        with patch.object(self.v,'connection',return_value=conn):
            self.v.handle(self.r)
            conn.request.assert_called_once()
            self.assertEqual(conn.request.call_args.args[0],'OPTIONS')
            self.assertIsNone(conn.request.call_args.kwargs['body'])
            self.assertEqual(self.v.block,403)
            self.assertEqual(self.v.count,1)

    def test_response_size_fence(self):
        conn=Mock()
        conn.sock.server_hostname='cafebazaar.ir'
        conn.sock.version.return_value='TLSv1.3'
        conn.sock.getpeercert.return_value=b'unit-test'
        res=conn.getresponse.return_value
        res.getheader.return_value=None
        res.status=200
        res.length=101
        with patch.object(self.v,'connection',return_value=conn):
            self.v.handle(self.r)
        self.assertEqual(res.read1.call_count,0)
        self.assertEqual(self.v.error,'host_read_failed')

    def test_immutable_document(self):
        d=Mock(url=self.url,status=200,from_service_worker=False,request=self.req)
        d.body.return_value=b'not the original document'
        self.tab.url=self.url
        self.v.main={'protocol':'TLS 1.3','document_sha256':hashlib.sha256(b'original').hexdigest()}
        self.v.count=1
        self.assertRaises(ValueError,sb.attest,d,self.tab,self.v)

    def test_status_replay_scope(self):
        v=dict(version=sb.VERSION,calls=1,maximum=1,body_bytes=32,error=None,denied=None,
               document={'protocol':'TLS 1.3','origin_sha256':fp(rr.CONTROL['url'])})
        m=dict(system_https=v,response_bytes=32,protocol='TLS 1.3')
        sb.check_proof(m,rr.CONTROL)
        for change in ({'calls':2},{'denied':403},{'body_bytes':31},{'error':'timeout'}):
            self.assertRaises(ValueError,sb.check_proof,dict(m,system_https=dict(v,**change)),rr.CONTROL)


def rendered_flow(test,ui=False):
    from routes import html
    from ideayab_engine import review_supervisor as sup, public_page
    b=test.x.browser
    pin=sb.identity()
    old=getattr(b,'_sani_verified',None)
    b._sani_verified=pin
    test.addCleanup(setattr,b,'_sani_verified',old)
    url='https://cafebazaar.ir/app/org.example.stock.bazaar'
    report=[]
    initial=html('bazaar','Ledger',url).replace('</h1>','</h1><div>نسخه 1.4</div>')
    js="""document.querySelector('button').onclick=async function(){
        const s=await (await fetch('/synthetic-text')).text()
        const a=document.querySelector('article').cloneNode(true)
        a.querySelector('p').textContent=s
        document.querySelector('article').parentElement.append(a)
        this.disabled=true;this.textContent=this.ariaLabel='""" + public_page.BAZAAR_FINISHED + """'
        this.setAttribute('aria-label',this.textContent)
    }"""
    if ui:
        js=js.replace("fetch('/synthetic-text')", "fetch('/reviews',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({package:'org.example.stock.bazaar',page:2})})")
        context=patch.object(test.x,'public_ui',sb.PUBLIC_UI,create=True)
        context.start()
        test.addCleanup(context.stop)
    initial=initial.replace('</main>','<h2>Next</h2></main><script src="/fixture.js"></script>')
    def fake(v,req):
        report.append((v.op,req.resource_type))
        body,content={
          rr.CONTROL['url']:('<title>Accordion Example</title><iframe src="https://example.invalid/child"></iframe>','text/html'),
          url:(initial,'text/html'),
          'https://cafebazaar.ir/fixture.js':(js,'text/javascript'),
          ('https://cafebazaar.ir/reviews' if ui else 'https://cafebazaar.ir/synthetic-text'):('One new synthetic observation','text/plain')}[req.url]
        raw=body.encode()
        v.size+=len(raw)
        if req.resource_type=='document':
            v.main=dict(protocol='TLS 1.3',origin_sha256=fp(req.url),
                        document_sha256=hashlib.sha256(raw).hexdigest())
        return 200,{'content-type':content+'; charset=utf-8'},raw

    # An intercepted test double, explicitly isolated from the network and any real case.
    with patch.object(sb.VerifiedWindow,'read',fake),patch.object(sb.VerifiedWindow,'connection',
                side_effect=AssertionError('network disabled')) as forbidden:
        result=rr.tls_check(test.x)
        test.assertEqual(result['status'],'PASS',result)
        sb.check_proof(result,rr.CONTROL)
        test.assertEqual(result['system_https']['skipped'].get('subframe'),1)
        test.t.update(target_url=url,session=None,page_action='open',prior_frame_sha256=None)
        sid=test.x.create(test.t)
        test.addCleanup(test.x.retire,sid)
        with patch.object(test.x,'require_origin_tls',True,create=True):
            def run():
                test.gate()
                p=dict(task_digest=fp(test.t),provider='bazaar',listing_id=test.t['listing_id'],stage='review')
                test.g.update(permit=p,permit_sha256=fp(p))
                test.h.issued=fp(test.g)
                test.h.key=fp(p)
                result=test.x.observe(test.h,test.g,test.prev,sid)
                test.assertTrue(result and result['status']=='ok',(result and result['status'],report,test.h.transport))
                test.assertFalse(test.x.windows)
                test.assertEqual(test.h.transport['system_https']['calls'],2 if test.t['page_action']=='open' else 1)
                if ui:
                    test.assertEqual(test.h.transport['system_https']['click_reads'],int(test.t['page_action']=='more'))
                return result['frame']
            first=run()
            test.assertEqual(len(first['items']),5)
            test.prev['page_payload']['frame']=first
            test.t.update(page_action='more',session=sid,offset=5,prior_sha256=fp(test.prev),
                          prior_frame_sha256=first['sha256'])
            next_window=run()
            test.assertEqual(len(next_window['items']),6)
            test.assertEqual(next_window['items'][-1][0],'One new synthetic observation')
            test.assertEqual(next_window['header'][6], [['BUTTON',public_page.BAZAAR_FINISHED,
                             public_page.BAZAAR_FINISHED,None,True]])
            test.assertEqual(report,[('check','document'),('open','document'),('open','script'),('more','fetch')])
            test.assertEqual(forbidden.call_count,0)
