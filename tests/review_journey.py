"""Offline integration. Synthetic store, actual browser + journal + delivery CLI.
Requires the offline browser and report extras, like the two original suites.
"""
import os
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import delivery as flow_test
from routes import html
from observed_list import Wire, Response, PKG, URL, STATIC, DEPLOY, LIST, encode, data
from ideayab_engine import (review_route,review_queue,review_supervisor as sup,
    delivery as flow, research110 as engine,system_browser as sb, public_page)
read=flow_test.read


def synthetic_list():
    # Fictitious rows and inert metadata, never a copied response.
    rows=[dict(id=i,user='Synthetic',comment='Synthetic feedback '+str(i),likes=0,total=0,
             rate=i%5+1,versionCode=1,date='',likedByMe=0,accountID='ignored',
             badgeIconURL='',avatarURL='',userRepliesCount=0,userRepliesAvatarUrls=[],
             fromDeveloper=False,reviewAuditState=0,isEdited=False) for i in range(10)]
    return dict(properties=dict(statusCode=200,errorMessage=''),
            singleReply=dict(reviewReply=dict(reviews=rows,nextPageCursor='unused',
                sortByOptions=[dict(title='Synthetic order',type=1)])))


class Boundaries(unittest.TestCase):
    def test_preactivation_noise_cannot_authorize_or_poison_a_click(self):
        from types import SimpleNamespace
        from observed_list import request, ORIGIN
        from unittest.mock import Mock
        import time
        tab=SimpleNamespace(url=URL,main_frame=object())
        sent=False
        w=sb.VerifiedWindow(tab,URL,'more',30000,time.monotonic()+6,lambda:sent,sb.identity())
        w.public_ui=sb.CURRENT
        w.dispatched=lambda:sent
        wire=Wire()
        w.connection=wire.connection
        for method,kind in (('GET','image'),('GET','script'),('POST','fetch')):
            req=request(tab)
            req.method=method
            req.resource_type=kind
            if method=='GET':req.url=ORIGIN+'/static/early.js'
            route=Mock(request=req)
            w.handle(route)
            route.abort.assert_called_once()
            route.fulfill.assert_not_called()
        self.assertEqual((w.count,w.error,w.filtered,len(wire.calls)),(0,None,3,0))
        self.assertEqual(w.skipped,{'before_dispatch_image':1,'before_dispatch_script':1,'before_dispatch_other':1})
        sent=True
        r=Mock(request=request(tab))
        w.handle(r)
        r.fulfill.assert_called_once()
        self.assertEqual([c[0] for c in wire.calls],['OPTIONS','POST'])
        self.assertTrue(w.list_read['accepted'])
        self.assertIsNone(w.error)
        w.seal()

    def test_dispatched_error_remains_closed_and_no_repeat(self):
        import time
        from types import SimpleNamespace
        from observed_list import request
        from unittest.mock import Mock
        tab=SimpleNamespace(url=URL,main_frame=object())
        for expired in (True,False):
            w=sb.VerifiedWindow(tab,URL,'more',30000,time.monotonic()+6,lambda:not expired,sb.identity())
            w.dispatched=lambda:True
            w.public_ui=sb.CURRENT
            w.connection=Mock(side_effect=TimeoutError())
            for _ in range(2):
                r=Mock(request=request(tab))
                w.handle(r)
                r.abort.assert_called_once()
            self.assertEqual(w.connection.call_count,int(not expired))
            self.assertFalse(w.list_read['post_sent'])
            self.assertTrue(w.error)
            w.seal()

    def test_isolate_shape_and_ignore_publisher_replies(self):
        from ideayab_engine.review_candidates import project
        doc=synthetic_list()
        reply=doc['singleReply']['reviewReply']
        reply['reviews'][3]['fromDeveloper']=True
        got=project(encode(doc), PKG,10)
        self.assertEqual(len(got['rows']),9)
        self.assertFalse(any(s in str(got) for s in ['ignored','unused','feedback 3','Synthetic order']))
        self.assertEqual(set(r['stars'] for r in got['rows']),set(range(1,6)))
        self.assertIsNone(project(encode(doc),PKG,9))
        for k,v in [('nextPageCursor',[]),('sortByOptions',[dict(title='wrong',type=1,reviews=[])]),
                    ('reviews',[None]*10),('otherApps',[])]:
            initial=reply.get(k)
            reply[k]=v
            self.assertIsNone(project(encode(doc),PKG,10))
            if initial is None:del reply[k]
            else:reply[k]=initial
        doc['properties']['statusCode']=403
        self.assertIsNone(project(encode(doc),PKG,10))

    def test_rebuilt_static_headers_only_on_exact_verified_deployment(self):
        from types import SimpleNamespace
        from observed_list import request,ORIGIN
        from ideayab_engine import review_assets,review_render
        tab=SimpleNamespace(url=URL,main_frame=object())
        req=request(tab); req.method='GET'; req.resource_type='script'
        req.url=ORIGIN+STATIC+'chunk.js?dpl='+DEPLOY
        req.headers['Cookie']='do-not-send'
        tab._sani_stamp=(URL,review_assets.signature(urlsplit(req.url),'script'))
        test=lambda:review_render.static_request(req,tab,URL,'more',True,anonymous_rebuild=True)
        self.assertFalse(review_render.static_request(req,tab,URL,'more',True))
        self.assertTrue(test())
        for key in ('Authorization','X-API-Key','proxy-authorization'):
            req.headers[key]='never-forward'
            self.assertFalse(test())
            del req.headers[key]
        for bad in (req.url.replace(DEPLOY,'changed'),req.url+'&token=private',ORIGIN+'/file.js',
                    req.url.replace(ORIGIN,'https://example.org')):
            req.url=bad
            self.assertFalse(test())

    def test_replacement_announcement_does_not_rebind_identity(self):
        from ideayab_engine import pdp_validity as pv
        profile=dict(name='حساب من',package=PKG,description='این نرم افزار جایگزین این برنامه خواهد شد. محصول جدید را بگیرید. لینک در بازار: https://cafebazaar.ir/app/org.example.replacement')
        obs=dict(page_title='حساب من در فروشگاه',page_urls=[dict(source=s,package=PKG,valid_pdp_url=True)
                for s in ('link:canonical','meta:og:url')],payload_identities=[dict(kind='locator',valid_pdp_url=True,related=False,package=PKG)])
        self.assertTrue(pv._successor_notice(profile,obs))
        self.assertFalse(pv._successor_notice(profile,dict(obs,page_urls=obs['page_urls'][:1])))
        self.assertFalse(pv._successor_notice(profile,dict(obs,payload_identities=[])))
        self.assertFalse(pv._successor_notice(profile,dict(obs,page_title='Other')))
        for v in ('نخواهد شد','نیست','ذکر نشده'):
            self.assertFalse(pv._successor_notice(dict(profile,description=profile['description'].replace('خواهد شد',v)), obs))
        text=profile['description']
        for v in (text[text.index('http'):],text+' https://cafebazaar.ir/app/other.app',text+'?token=untrusted'):
            self.assertFalse(pv._successor_notice(dict(profile,description=v),obs))
        self.assertIn('description_identity_conflict',pv._content_reasons(
            dict(profile,description=text+' شناسه بسته: com.example.different'),successor=True))


class Memory(Wire):
    def __init__(self,failed,deployed=False):
        origin=html('bazaar','Ledger Bazaar',URL).replace('</h1>','</h1><div>نسخه 1.4</div>')
        origin=origin.replace('</main>',f'<h2>Next</h2></main><script src="{STATIC}initial.js?dpl={DEPLOY}"></script>')
        self.reply=encode(dict(reviews=[dict(comment='Synthetic feedback '+str(i),rate=i%5+1,
                                    user='not-for-the-report') for i in range(10)]))
        script="""
        let i=0
        document.querySelector('button').onclick=async function(){
          let p=OBJECT
          if(i){p.singleRequest.reviewRequest.start=10;p.singleRequest.reviewRequest.end=20}
          const response=await fetch(ENDPOINT,{method:'POST',headers:{'Content-Type':'application/json'},
                                     credentials:'omit',body:JSON.stringify(p)})
          let rows=await response.json()
          if(ALERT){
             this.textContent='تلاش دوباره'
             this.insertAdjacentHTML('afterend','<div role="alert">دریافت نظرها با مشکل مواجه شد.</div>')
             return
          }
          if(!i++){
             const renderer=await import(CHUNK)
             this.textContent='نظرهای بیشتر'
             renderer.append(rows.reviews)
          }else{
             this.disabled=true
             this.textContent=ENDTEXT
          }
          this.setAttribute('aria-label',this.textContent)
        }""".replace('OBJECT',encode(data()).decode()).replace('ENDPOINT',repr(LIST)).replace(
            'ALERT',str(failed).lower()).replace('ENDTEXT',repr(public_page.BAZAAR_FINISHED)).replace(
            'CHUNK',repr(STATIC+'view.js?dpl='+DEPLOY))
        self.end_reply=encode(dict(reviews=[]))
        if deployed:
            final=synthetic_list()
            final['singleReply']['reviewReply'].update(reviews=[],nextPageCursor='')
            self.end_reply=encode(final)
            document=synthetic_list()
            if not failed:
                document['singleReply']['reviewReply']['reviews'][0]['comment']+='…'
            self.reply=encode(document)
            script=("document.cookie='temporary=synthetic; Path=/; Secure';"+script).replace(
                'await response.json()', '(await response.json()).singleReply.reviewReply').replace(
                'const renderer=await import(', "await import("+repr(STATIC+'helper.js?dpl='+DEPLOY)+"); const renderer=await import(")
        super().__init__(origin,script)
        self.failed=failed

    def getresponse(self):
        method,path,*_=self.calls[-1]
        if path==urlsplit(review_route.CONTROL['url']).path:
            return Response('text/html',b'<title>Accordion Example</title>')
        if path.startswith(STATIC+'initial.'):return Response('text/javascript',self.js.encode())
        if path.startswith(STATIC+'helper.'):
            return Response('text/javascript',b'export const enabled=true')
        if path.startswith(STATIC+'view.'):
            return Response('text/javascript',b"""export function append(rows){
               const old=document.querySelector('article')
               for(let row of rows){
                 const next=old.cloneNode(true)
                 next.querySelector('p').textContent=row.comment
                 next.querySelector('[role=img]').setAttribute('aria-label',row.rate+' of 5')
                 old.parentElement.append(next)
               }
            }""")
        if method=='POST':
            return Response('application/json',self.reply if sum(c[0]=='POST' for c in self.calls)==1
                            else self.end_reply)
        return super().getresponse()


class Integrated(unittest.TestCase):
    setUp=flow_test.Delivery.setUp
    save=flow_test.Delivery.save
    start=flow_test.Delivery.start
    cli=flow_test.Delivery.cli

    def test_after_two_clicks_through_delivery_and_reopen(self):
        self.run_case(False)

    def test_delivery_does_not_mix_an_unrendered_response(self):
        self.run_case(True)

    def test_two_lazy_modules_in_anonymous_context_then_end(self):
        self.run_case(False,True)

    def test_typed_list_with_alert_never_enters_analysis(self):
        self.run_case(True,True)

    def test_pooled_http_outage_to_independent_reference_to_end(self):
        self.run_case(False,True,True)

    def run_case(self,failed,deployed=False,pooled=False):
        self.skill=True
        from ideayab_engine.readiness import locate
        exe=str(locate(os.environ.get('SANI_TEST_BROWSER') or 'auto')[1])
        self.assertTrue(Path(exe).is_file())
        limit=dict(bazaar=dict(requests=4,seconds=210,records=120,bytes=24262144,wall_seconds=600))
        # Simulate the production wire inside an ephemeral directory, without
        # changing admission rules. Offline_fixture receipts cannot seed a
        # public DOM frame. All socket attempts are errors, including DNS.
        cfg=read(self.src)
        cfg['intake']['dataset']='real'
        cfg['records_per_product']=100
        flags=[]
        if pooled:
            cfg['query_plan'].pop('synonyms')
            cfg['budget'].update(requests=6,stages={'discovery':4,'profile':2},
                                 per_provider={'bazaar':3,'myket':3})
            flags=['--shared-budget','--study-scope','market','--reference','bazaar:'+PKG]
        self.src=self.save('synthetic-wire',cfg)
        bodies=read(self.fake)['responses']
        for item in bodies.values():
            item['body']=item['body'].replace(
                'Ledger Myket experience 5. The shopkeeper needs to compare inventory counts offline.',
                'As a shopkeeper I prefer paper because my offline count was saved twice.')
        if pooled:
            from ideayab_engine import competitors
            for source in ('bazaar','myket'):
                bodies[competitors.search_url(source,'manage inventory')]=dict(body='<html></html>')
        def respond(req,timeout):
            self.assertGreater(timeout,0)
            self.assertEqual(req.get_method(),'GET')
            url=req.full_url
            if pooled and url.startswith('https://cafebazaar.ir/s?'):
                from urllib.error import HTTPError
                self.assertIn('Sani/',req.get_header('User-agent'))
                bodies.pop(url)
                raise HTTPError(url,503,'simulated',{'Content-Type':'text/html'},
                                BytesIO(b'maintenance, never-save-me'))
            res=BytesIO(bodies.pop(url)['body'].encode())
            res.status=200
            res.geturl=lambda:url
            res.headers={'Content-Type':'text/html; charset=utf-8'}
            return res
        for guard in (patch('socket.create_connection',side_effect=AssertionError('offline test')),
                      patch('socket.getaddrinfo',side_effect=AssertionError('offline test')),
                      patch('urllib.request.OpenerDirector.open',side_effect=respond)):
            guard.start()
            self.addCleanup(guard.stop)
        self.start(*flags,'--review-budget',self.save('reserve',limit),'--review-route','system-reviews',
                   '--review-browser',exe,'--review-slots','1')
        cfg=read(self.plan)
        with patch.dict(os.environ,{'IDEAYAB_OUTPUT_ROOT':str(self.base)}):
            state=engine.run(cfg,self.home,confirmed=True,approved_plan=self.pin,sleep=lambda t: None)
        self.assertFalse(bodies)
        draft=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',state['receipt_sha256'])
        initial=read(Path(draft['report_dir'])/'ledger.json')
        authored=flow_test.study_case(Path(draft['report_dir']))
        reviewed=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',draft['receipt_sha256'],
                          '--analysis',self.save('interpretation',authored))
        model=read(Path(reviewed['report_dir'])/'planning-review.json')
        receipt=read(self.home/'market-report.json')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=review_queue.inventory(state,receipt,model,model['model_sha256'])
        ids=[t['listing_id'] for t in review_route.tasks_for(state,queue,'bazaar')]
        self.assertEqual(ids,['bazaar:'+PKG])
        network=Memory(failed,deployed)
        check=sup.Supervisor.check
        noise=[]
        def check_anchor(manager,tab,task,session,prior):
            # Enqueue a real late image while validating a retained tab. The
            # offline context and in-memory wire cannot make network calls.
            if deployed and task['page_action']=='more' and tab in manager.windows:
                win=manager.windows[tab]
                self.assertFalse(win.dispatched())
                tab.evaluate("""async () => {await new Promise(done=>{
                   let pic=new Image(); pic.onload=pic.onerror=done;
                   pic.src='/late-placeholder.svg';})}""")
                self.assertEqual(win.skipped.get('before_dispatch_image'),1)
                self.assertEqual((win.count,win.error),(0,None))
                noise.append(1)
            return check(manager,tab,task,session,prior)
        with patch.object(sup.Supervisor,'check',check_anchor),patch.dict(os.environ,{'IDEAYAB_OUTPUT_ROOT':str(self.base)}),\
             patch.object(sb.VerifiedWindow,'connection',side_effect=network.connection),\
             sup.local_browser(exe) as host:
            self.assertEqual(sb.binding(host,'system-reviews'),state['plan']['delivery']['routes']['browser_sha256'])
            q=queue['queue_sha256']
            probe=host.probe(1,q)
            proof=review_route.local_proof(host,self.home,state['plan'],q,'bazaar',ids,probe)
            self.assertEqual(proof['measurement']['status'],'PASS',proof['measurement'])
            choice=flow.derive(state,queue,'bazaar',probe,self.pin,proof=proof)
            status=engine.run(cfg,self.home,confirmed=True,approved_plan=self.pin,user_choice=choice)
            self.assertEqual(status['status'],'host_required')
            end=host.drain(cfg,self.home,approval=choice['plan_sha256'],confirmed=True)
            self.assertEqual([a['status'] for a in end['turns']],
                             ['ok','unavailable'] if failed else ['ok','ok','ok'],end['turns'][-1])
            engine.materialize(self.home,end['materialize_at'])
            head=engine.operator_state(self.home)
            self.assertFalse(head['inflight'])
            if deployed:
                self.assertEqual(len(noise),1 if failed else 2)
                for _,_,_,h in network.calls:
                    self.assertFalse({k.lower() for k in h} & {'cookie','authorization','proxy-authorization','x-api-key'})
                    self.assertNotIn('temporary=',str(h))
                if not failed:
                    wire=head['receipts'][-2]['runtime']['transport']['system_https']
                    self.assertEqual(wire['calls'],4)
                    self.assertEqual(wire['render']['static_received'],2)
            self.assertEqual(head['receipts'][:len(receipt['receipts'])],receipt['receipts'])
            self.assertEqual(sum(q[0]=='POST' for q in network.calls),1 if failed else 2)
            self.assertEqual(sum(q[0]=='OPTIONS' for q in network.calls),1 if failed else 2)
        after=read(self.home/'market-report.json')
        if pooled:
            bill=after['shared_budget']
            self.assertEqual((bill['charged'],bill['maximum'],bill['remaining']),(10,10,0))
            self.assertEqual(bill['controls'],{'bazaar':1})
            self.assertEqual([x['observation']['hint'] for x in bill['http_issues']],['maintenance']*2)
            self.assertNotIn('never-save-me',str(after))
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',after['receipt_sha256'])
        second=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',after['receipt_sha256'])
        self.assertEqual(final['pdf_sha256'],second['pdf_sha256'])
        authored=flow_test.study_case(Path(final['report_dir']))
        report=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',after['receipt_sha256'],
                        '--analysis',self.save('current',authored))
        flow_test.Delivery.verify(self,report)
        book=read(Path(report['decision_index']))
        self.assertEqual(len(book['chapters']),4)
        self.assertEqual(len(book['decisions'][0]['support']),9 if failed else 19)
        self.assertEqual(len(book['decisions'][0]['counter']),1)
        ledger=read(Path(final['report_dir'])/'ledger.json')
        stat=ledger['review_routes']['bazaar']
        self.assertEqual(stat['explicit_ends'],0 if failed else 1)
        if deployed and not failed:
            self.assertEqual(stat['depth']['reasons']['paired'],1)
            self.assertTrue(any(row['text']=='Synthetic feedback 0…' for row in ledger['full']))
        self.assertEqual(stat['list_posts'],1 if failed else 2)
        self.assertEqual(stat['list_ui_errors'],int(failed))
        self.assertEqual(stat['response_candidates'],10 if failed else 0)
        self.assertEqual(len(ledger['selected'])-len(initial['selected']),0 if failed else 10)
        if failed:
            self.assertEqual(len(ledger['unconfirmed_response_texts']),10)
            self.assertEqual(head['receipts'][-1]['resource_used']['quarantine'],10)
            self.assertNotIn('not-for-the-report',str(head))
        print('synthetic: isolated CLI, control, observation, commit, restart, PDF replay',
              'failure' if failed else 'success',stat['successful_continuations'],stat['new_texts'],flush=True)

if __name__=='__main__':unittest.main(verbosity=2)
