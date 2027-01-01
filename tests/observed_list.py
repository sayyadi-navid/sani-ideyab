"""Fictitious stock counter, no network. Include a real offline Chromium in browser_offline."""
from http.client import HTTPMessage
import json
from copy import deepcopy
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from ideayab_engine import system_browser as sb,review_envelope as env,review_route,public_page
from ideayab_engine.models import fingerprint as fp

PKG='org.example.stock.bazaar'
URL='https://cafebazaar.ir/app/'+PKG
ORIGIN='https://cafebazaar.ir'
LIST='https://api.cafebazaar.ir/reviews/list'  # isolated mock, never contacted
META={'clientVersion':'web','language':1,'clientId':'synthetic-browser','deviceId':'synthetic-device'}


def data(**fields):
    return {'properties':dict(META),'singleRequest':{'reviewRequest':dict({'packageName':PKG,'end':10},**fields)}}


def encode(o):
    return json.dumps(o,separators=(',',':')).encode()


def request(tab):
    return SimpleNamespace(url=LIST, method='POST', frame=tab.main_frame, resource_type='fetch',
        post_data_buffer=encode(data()),redirected_from=None,is_navigation_request=lambda:False,
        headers={'content-type':'application/json','user-agent':'fixture','origin':ORIGIN})


class Response:
    def __init__(self,content,body,code=200,cors=True):
        self.status=code
        self.headers=HTTPMessage()
        self.headers['Content-Type']=content
        if cors:
            self.headers['Access-Control-Allow-Origin']=ORIGIN
            self.headers['Access-Control-Allow-Methods']='GET, POST'
            self.headers['Access-Control-Allow-Headers']='Content-Type'
        self.content=body
        self.length=len(body)
    def getheaders(self):
        return self.headers.items()
    def getheader(self,k,default=None):
        return self.headers.get(k,default)
    def isclosed(self):
        return self.length==0
    def read1(self,n):
        b,self.content=self.content[:n],self.content[n:]
        self.length-=len(b)
        return b


class Wire:
    """In-memory socket replacement. No DNS or TLS connection."""
    def __init__(self,html='',js='',allow=True,status=204):
        self.calls=[]
        self.html,self.js,self.allow,self.status=html,js,allow,status
        self.sock=SimpleNamespace(settimeout=lambda v:None,version=lambda:'TLSv1.3',
                         getpeercert=lambda binary_form=False:b'synthetic' if binary_form else {'issuer':[]},
                         fileno=lambda:-1)
    def connection(self,host):
        self.sock.server_hostname=host
        return self
    def request(self,method,path,body,headers):
        self.calls.append((method,path,body,headers))
    def getresponse(self):
        method,path,*_=self.calls[-1]
        if method=='OPTIONS':
            return Response('text/plain',b'',self.status,self.allow)
        if method=='POST':
            return Response('application/json',b'{"text":"New synthetic text after click"}')
        if path=='/app/'+PKG:
            return Response('text/html; charset=utf-8',self.html.encode())
        if path.startswith('/static/') and path.endswith('.js'):
            return Response('text/javascript',b'export function text(row){return row.text}')
        if path=='/fixture.js':
            return Response('text/javascript; charset=utf-8',self.js.encode())
        raise AssertionError('Unexpected synthetic read')


class Envelope(unittest.TestCase):
    def setUp(self):
        self.tab=SimpleNamespace(url=URL,main_frame=object())
        self.v=sb.VerifiedWindow(self.tab,URL,'more',30000,time.monotonic()+5,lambda: True,sb.identity())
        self.v.public_ui=sb.ENVELOPE
        self.wire=Wire()
        self.v.connection=self.wire.connection
        self.req=request(self.tab)
        self.r=Mock(request=self.req)
        self.addCleanup(self.v.seal)

    def test_previous_denial_and_distinct_authority(self):
        f=lambda mode:sb.public_click(self.req,self.tab,URL,'more',mode)
        self.assertEqual(f(sb.PUBLIC_UI),'origin')
        self.assertEqual(f(sb.PUBLIC_LIST),'unsupported_fields')
        self.assertIsNone(f(sb.ENVELOPE))
        self.assertEqual(f(sb.OBSERVE),'inspect_only')
        old=review_route.policy('system-list',None,1,binding='0'*64)
        new=review_route.policy('system-reviews',None,1,binding='0'*64)
        self.assertNotEqual(fp(old),fp(new))
        self.assertNotIn('public_metadata',old)
        self.assertIn('deviceId',new['public_metadata']['metadata'])
        self.assertFalse(new['public_metadata']['identifiers_logged'])
        self.assertFalse(new['retry'])

    def test_product_cursor_and_only_one_read(self):
        self.assertIsNone(env.explain(encode(data()),PKG))
        self.assertIsNone(env.explain(encode(data(start=10,end=20)),PKG))
        for args in ({'start':True},{'start':-1},{'end':0},{'end':101},{'end':None},{'start':10},
                     {'packageName':PKG+'.fake'},{'package_name':PKG},{'end':1.2},{'start':{}},
                     {'write':False},{'score':5},{'rating':0},{'submit':1},{'userId':None}):
            self.assertIsNotNone(env.explain(encode(data(**args)),PKG),str(args))
        self.assertIsNotNone(env.explain(encode(data()).replace(b'"end":10',b'"end":4,"end":10'),PKG))
        for section,key in (('properties','cookie'),('properties','token'),('singleRequest','install'),
                            ('singleRequest','addReview'),('singleRequest','postComment')):
            x=data();x[section][key]='private'
            self.assertIsNotNone(env.explain(encode(x),PKG))
        for k,v in [('language',True),('clientVersion','other'),('clientId','Bearer secret'),
                    ('deviceId','https://untrusted.example'),('deviceId',{'a':'1'}),('deviceId','x'*2048)]:
            x=data();x['properties'][k]=v
            self.assertIsNotNone(env.explain(encode(x),PKG))

    def test_reject_unrelated_request_and_forbidden_origin_without_socket(self):
        for update in ({'url':LIST+'?invite=2'},{'url':LIST+'/delete'},{'url':LIST.replace('.ir/','.ir.other/')},
                       {'frame':object()},{'redirected_from':True},{'resource_type':'document'},
                       {'post_data_buffer':encode(data(packageName='org.other.app'))},
                       {'headers':dict(self.req.headers,authorization='fixture')},
                       {'headers':dict(self.req.headers,cookie='fixture')},
                       {'headers':dict(self.req.headers,origin='https://untrusted.example')}):
            req=request(self.tab)
            vars(req).update(update)
            call=Mock(request=req)
            self.v.handle(call)
            call.abort.assert_called_once()
        self.assertEqual(self.wire.calls,[])

    def test_preflight_then_exact_payload_and_no_repeat(self):
        self.v.handle(self.r)
        self.v.handle(self.r)
        self.assertEqual([a[0] for a in self.wire.calls],['OPTIONS','POST'])
        self.assertIsNone(self.wire.calls[0][2])
        self.assertEqual(self.wire.calls[1][2],self.req.post_data_buffer)
        rec=self.v.seal()
        self.assertEqual((rec['calls'],rec['click_reads']),(2,1))
        self.assertEqual(rec['skipped'],{'post_duplicate':1})
        self.assertTrue(env.valid_receipt(rec,'more','ok'))
        for x in ('synthetic-device','synthetic-browser',PKG,LIST):
            self.assertNotIn(x,str(rec))
        self.r.fulfill.assert_called_once()

    def test_missing_cors_or_rate_limit_stops(self):
        self.wire.allow=False
        self.v.handle(self.r)
        self.assertEqual(self.v.error,'cors_not_permitted')
        self.assertEqual([a[0] for a in self.wire.calls],['OPTIONS'])
        self.assertFalse(self.v.seal()['list_read']['post_sent'])

    def test_block_cannot_be_retried(self):
        self.wire.status=429
        self.v.handle(self.r)
        self.v.handle(self.r)
        self.assertEqual(self.v.block,429)
        self.assertEqual([a[0] for a in self.wire.calls],['OPTIONS'])

    def test_time_and_capacity(self):
        self.v.count=3
        self.v.handle(self.r)
        self.assertFalse(self.wire.calls)
        self.assertLessEqual(self.v.count,4)
        self.assertFalse(self.v.seal()['list_read']['post_sent'])

    def test_bad_commit_prevented(self):
        self.v.handle(self.r)
        good=self.v.seal()
        for k,v in (('options_sent',False),('allowed',False),('post_status',403),
                    ('accepted',False),('post_sent',False),('extra','no')):
            rec=deepcopy(good);rec['list_read'][k]=v
            self.assertFalse(env.valid_receipt(rec,'more','ok'))
        self.assertFalse(env.valid_receipt(good,'open','ok'))
        self.assertFalse(env.valid_receipt(good,'expand','ok'))

    def test_offline_inspection_cannot_authorize_read(self):
        self.v.public_ui=sb.OBSERVE
        self.v.handle(self.r)
        result=self.v.seal()
        self.assertFalse(self.wire.calls)
        self.assertEqual(result['inspection']['gate'],'unsupported_fields')
        self.assertEqual(result['inspection']['origin'],'store_list')
        self.assertIn('exact_product',str(result['inspection']))
        self.assertNotIn('synthetic-browser',str(result))


    def test_bounded_reply_classification(self):
        from ideayab_engine.review_render import classify
        for doc,status in (({'singleReply':{'reviewReply':{'reviews':[{'text':'secret'}]}}},'collection'),
                           ({'reviews':[]},'empty'),({'error':{'code':429}},'restriction'),
                           ({'packageName':'not.this.app'},'foreign'),({'error':'invalid request'},'error'),
                           ({'title':'secret'},'other')):
            info=classify(encode(doc),PKG)
            self.assertEqual(info['payload'],status)
            self.assertNotIn('secret',str(info))
        self.assertEqual(classify(b'{"a":1,"a":2}',PKG)['payload'],'invalid')

    def test_cannot_approve_other_origins_or_dynamic_calls_as_assets(self):
        from ideayab_engine.review_render import static_request
        self.v.public_ui=sb.RENDER
        q=self.req
        q.resource_type='script'
        q.method='GET'
        for suffix in ('/data?x.js','/../static/a.js','/script.php','/a.js?token=x','/download'):
            q.url=ORIGIN+suffix
            self.assertFalse(static_request(q,self.tab,URL,'more'))
        q.url='https://other.invalid/static/a.js'
        self.assertFalse(static_request(q,self.tab,URL,'more'))
        q.url=ORIGIN+'/static/a.js'
        self.assertTrue(static_request(q,self.tab,URL,'more'))
        self.assertFalse(static_request(q,self.tab,URL,'expand'))
        q.headers['authorization']='synthetic'
        self.assertFalse(static_request(q,self.tab,URL,'more'))

    def test_script_order_never_steals_a_list_slot(self):
        self.v.public_ui=sb.RENDER
        for i in range(3):
            a=request(self.tab)
            a.resource_type='script'
            a.url=ORIGIN+'/static/'+str(i)+'.js'
            a.method='GET'
            self.v.handle(Mock(request=a))
        self.v.handle(self.r)
        v=self.v.seal()
        self.assertEqual([c[0] for c in self.wire.calls],['GET','GET','OPTIONS','POST'])
        self.assertEqual(v['render']['static_received'],2)
        self.assertTrue(v['render']['delivered'])
        self.assertTrue(env.valid_receipt(v,'more','ok'))
        v['render']['delivered']=False
        self.assertFalse(env.valid_receipt(v,'more','ok'))

    def test_dynamic_files_are_bound_to_confirmed_document_and_release(self):
        from ideayab_engine import review_render,review_assets
        link=STATIC+'part.js?dpl='+DEPLOY
        header='<script src="'+link+'"></script>'
        tag=review_assets.stamp(header.encode())
        self.assertTrue(tag)
        self.tab._sani_stamp=(URL,tag)
        req=request(self.tab)
        req.method='GET'
        req.resource_type='script'
        req.url=ORIGIN+link
        allowed=lambda:review_render.static_request(req,self.tab,URL,'more',True)
        self.assertTrue(allowed())
        self.assertFalse(review_render.static_request(req,self.tab,URL,'more',False))
        req.url=ORIGIN+link.replace('part','app/%5Bid%5D/part')
        self.assertTrue(allowed())
        for path in (link.replace('part','app/%5Bid%2Ffoo%5D/part'),
                     link.replace('part','app/%5B..%5D/part'),
                     link.replace('part','app/%255Bid%255D/part'),
                     link+'&redirect=bad',link.replace(DEPLOY,'anotherbuild'),link.replace('part','../part'),
                    link+'#other',link+'?dpl=bogus',link.replace('chunks','api'),link.replace('part.js','part.py')):
            req.url=ORIGIN+path
            self.assertFalse(allowed())
        req.url=ORIGIN+link
        self.tab._sani_stamp=(URL+'2',tag)
        self.assertFalse(allowed())
        self.assertIsNone(review_assets.stamp((header+header.replace(DEPLOY,'anotherbuild')).encode()))

    def test_redacted_script_failure_and_observation_codes(self):
        self.v.public_ui=sb.CURRENT
        q=request(self.tab)
        q.method='GET'
        q.resource_type='script'
        for link in (ORIGIN+STATIC+'test.js?dpl='+DEPLOY,
                     ORIGIN+'/main.js?secret=private-example','https://cdn.example.invalid/other.js'):
            q.url=link
            self.v.handle(Mock(request=q))
        v=self.v.seal()
        self.assertEqual(v['skipped'],dict(script_deployment=1,script_query=1,script_external=1))
        self.assertNotIn('private-example',str(v))
        self.assertFalse(self.wire.calls)
        self.assertTrue(env.valid_receipt(v,'more','unavailable'))
        for key in ('phase','reader_status'):
            self.assertFalse(env.valid_receipt(dict(v,**{key:'arbitrary'}),'more','unavailable'))

    def test_no_unconfirmed_candidates_from_ambiguous_collections(self):
        from ideayab_engine import review_candidates as rc
        row={'comment':'typed','rate':3}
        for v in (dict(related={'reviews':[row]}),dict(reviews=[dict(row,rate=True)]),
                  dict(reviews=[dict(row,comment='clipped…')]),dict(reviews=[dict(row,rate=6)]),
                  dict(reviews=[dict(row,text='else')]),dict(reviews=[row],packageName='other'),
                  dict(reviews=[row],other=[row]),dict(reviews=[row],error='reject'),
                  dict(items=[row]),dict(reviews=[dict(row,truncated=True)])):
            self.assertIsNone(rc.project(encode(v),PKG,1))
        self.assertIsNone(rc.project(encode(dict(reviews=[row])),PKG,2))
        good=rc.project(encode(dict(reviews=[row,row])),PKG,2)
        self.assertEqual(len(good['rows']),1)
        self.assertEqual(good['items'],2)

    def test_old_authority_does_not_gain_script_reads(self):
        self.req.url=ORIGIN+'/static/a.js'
        self.req.method='GET'
        self.req.resource_type='script'
        self.v.handle(self.r)
        self.assertEqual(len(self.wire.calls),0)


def in_browser(test,lazy=False,profile=None):
    """Two real, consecutive button clicks against a synthetic cross-origin service."""
    from routes import html
    b=test.x.browser
    old=getattr(b,'_sani_verified',None)
    b._sani_verified=sb.identity()
    test.addCleanup(setattr,b,'_sani_verified',old)
    initial=html('bazaar','Ledger',URL).replace('</h1>','</h1><div>نسخه 1.4</div>')
    initial=initial.replace('</main>','<h2>Next</h2></main><script src="/fixture.js"></script>')
    script="""
    let i=0
    document.querySelector('button').onclick=async function(){
       let p=DATA
       const request=p.singleRequest.reviewRequest
       if(i){request.start=10;request.end=20}
       let r=await fetch(LISTURL,{method:'POST',headers:{'Content-Type':'application/json'},
                         credentials:'omit',body:JSON.stringify(p)})
       let s=await r.json()
       if(i++===0){
          const a=document.querySelector('article').cloneNode(true)
          a.querySelector('p').textContent=s.text
          document.querySelector('article').parentElement.append(a)
          this.textContent='نظرهای بیشتر'
       }else{
          this.disabled=true
          this.textContent=ENDLABEL
       }
       this.setAttribute('aria-label',this.textContent)
    }""".replace('LISTURL',json.dumps(LIST)).replace('DATA',encode(data()).decode()).replace(
        'ENDLABEL',json.dumps(public_page.BAZAAR_FINISHED))
    if lazy:
        script=script.replace('let s=await r.json()',"""let s=await r.json()
        let chunk=await import('/static/review-'+i+'.js')
        s.text=chunk.text(s)""")
    policy=sb.RENDER if lazy else sb.ENVELOPE
    if profile:
        policy=sb.RENDER if profile=='previous' else sb.CURRENT
        initial=initial.replace('/fixture.js',STATIC+'initial.js?dpl='+DEPLOY)
        if lazy:
            script=script.replace("'/static/review-'+i+'.js'",repr(STATIC+"review-")+"+i+"+repr(".js?dpl="+DEPLOY))
        script=script.replace('let chunk=await import','let chunk; try {chunk=await import').replace(
                's.text=chunk.text(s)',""" }catch(e){
             this.textContent='تلاش دوباره'
             this.insertAdjacentHTML('afterend','<div role="alert">دریافت نظرها با مشکل مواجه شد.</div>');return
           }
           s.text=chunk.text(s)""")
        if profile=='error':
            script=script.replace('if(i++===0){',"""
             this.textContent='تلاش دوباره'
             this.insertAdjacentHTML('afterend','<div role="alert">دریافت نظرها با مشکل مواجه شد.</div>');return
           if(i++===0){""")
        test.t.update(package=PKG,listing_id='bazaar:'+PKG)
    net=DeployedWire(initial,script) if profile else Wire(initial,script)
    with patch.object(sb.VerifiedWindow,'connection',side_effect=net.connection),\
         patch.object(test.x,'require_origin_tls',True,create=True),\
         patch.object(test.x,'public_ui',policy,create=True):
        test.t.update(target_url=URL,session=None,page_action='open',prior_frame_sha256=None)
        sid=test.x.create(test.t)
        test.addCleanup(test.x.retire,sid)
        for i in range(3):
            test.gate()
            p=dict(task_digest=fp(test.t),provider='bazaar',listing_id=test.t['listing_id'],stage='review')
            test.g.update(permit=p,permit_sha256=fp(p))
            test.g.update(max_records=10,resource_limits=dict(raw_rows=10,quarantine=10))
            test.h.issued=fp(test.g)
            test.h.key=fp(p)
            result=test.x.observe(test.h,test.g,test.prev,sid)
            if profile in ('previous','error') and i:
                v=test.h.transport['system_https']
                test.assertTrue(v['list_read']['accepted'])
                test.assertEqual(result['status'],'unavailable')
                test.assertEqual(result['ui_evidence']['count'],5)
                test.assertNotIn('frame',result)
                if profile=='previous':
                    test.assertEqual(v['skipped']['script'],1)
                    test.assertNotIn('review_response',result['ui_evidence'])
                    print('Versioned module control: POST 200, blocked local chunk, alert, 5 unchanged')
                else:
                    verify_observation(test,v,result)
                return
            test.assertTrue(result and result['status']=='ok',(result and result['status'],test.h.transport))
            f=result['frame'];v=test.h.transport['system_https']
            test.assertTrue(env.valid_receipt(v,test.t['page_action'],'ok'))
            test.assertEqual(len(f['items']),5+int(i>0))
            test.assertEqual([a[1] for a in f['items'][:5]],[1,2,3,4,5])
            if i:
                test.assertEqual(f['items'][-1][0],'New synthetic text after click')
                test.assertEqual(v['calls'],3 if lazy else 2)
                if lazy:
                    test.assertEqual(v['render']['static_received'],1)
                    test.assertTrue(v['render']['delivered'])
                test.assertTrue(v['list_read']['accepted'])
            if i==2:
                test.assertEqual(f['header'][6][0][1:], [public_page.BAZAAR_FINISHED,public_page.BAZAAR_FINISHED,None,True])
                break
            test.prev['page_payload']['frame']=f
            control=f['header'][6][0]
            test.t.update(page_action='more',session=sid,offset=len(f['items']),prior_sha256=fp(test.prev),
                          visible_control=dict(label=control[1],index=None,button=True,href=None,disabled=False),
                          prior_frame_sha256=f['sha256'])
        test.assertEqual([a[0] for a in net.calls],['GET','GET']+(['OPTIONS','POST','GET'] if lazy else ['OPTIONS','POST'])*2)
        test.assertEqual(net.calls[-2 if lazy else -1][2],encode(data(start=10,end=20)))
        test.assertEqual(test.x.tabs[sid][1].url,URL)
        print('Offline Chromium: same product, 5 to 6 rows, 1 new, explicit end, 2 preflights, 2 list reads',flush=True)


DEPLOY='123abcd45678-54321'
STATIC='/assets/1.2.3/'+DEPLOY+'/_next/static/chunks/'

class DeployedWire(Wire):
    def getresponse(self):
        method,path,*_=self.calls[-1]
        if method=='POST':
            rows=[dict(comment='Evidence '+str(i),rate=(i%5)+1,user='anon',avatarURL='irrelevant') for i in range(10)]
            return Response('application/json',encode({'text':'New synthetic text after click','reviews':rows}))
        if path.startswith(STATIC+'initial.'):
            return Response('text/javascript',self.js.encode())
        if path.startswith(STATIC+'review-'):
            return Response('text/javascript',b'export function text(row){return row.text}')
        return super().getresponse()


def verify_observation(test,v,result):
    from ideayab_engine import review_candidates as rc
    ui=result['ui_evidence']
    test.assertEqual(len(ui['review_response']['rows']),10)
    test.assertNotIn('anon',str(ui))
    test.assertNotIn('irrelevant',str(ui))
    test.assertFalse(any(x in str(ui) for x in ('clientId','deviceId')))
    test.assertEqual(v['render']['phase'] if 'phase' in v['render'] else v['phase'],'unchanged_with_alert')
    row=dict(task=deepcopy(test.t),status='unavailable',response_slots=10,
        runtime=dict(ui=ui,permit=test.g['permit_sha256'],outcome='ui_error',transport=test.h.transport),
        max_records=10, resource_used=dict(raw_rows=10,quarantine=10,active=0,retain_bytes=len(encode(result))))
    rc.validate(row)
    expected=rc.pending_rows([row])
    test.assertEqual({x['stars'] for x in expected},{1,2,3,4,5})
    test.assertTrue(all(not x['eligible_for_analysis'] and not x['terminal'] for x in expected))
    before=dict(task=test.t,page_payload=dict(frame=dict(items=[['Evidence 0',1]])))
    test.assertEqual(len(rc.pending_rows([before,row,row])),9)
    for path in ('identity','slot','binding','permit','grant','digest'):
        wrong=deepcopy(row)
        if path=='identity':wrong['task']['package']='foreign.pkg'
        if path=='slot':wrong['resource_used']['quarantine']=9
        if path=='binding':rc.packet(wrong)['rows'][0]['text']='new'
        if path=='permit':wrong['runtime']['permit']='0'*64
        if path=='grant':wrong['runtime']['transport']['system_https']['public_ui']=sb.RENDER
        if path=='digest':rc.packet(wrong)['body_sha256']='0'*64
        test.assertRaises(ValueError,rc.validate,wrong)
    print('Interface failure: 10 bounded response candidates, 0 admitted, 0 terminal, 6 mutations rejected')
