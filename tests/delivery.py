"""Cross-platform installed entry points. All observations and choices are synthetic."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import timedelta

import pymupdf
from routes import fixtures, synthetic, SKILL
from ideayab_engine import delivery as flow, research110 as engine, review_campaign as rc
from ideayab_engine import review_queue as rq, review_runtime as rt
from ideayab_engine.models import fingerprint


def read(path):
    return json.loads(path.read_bytes())


def proposal(folder):
    result = read(folder/'analysis-input.json')
    ledger = read(folder/'ledger.json')
    m=result['interpretation']
    m['contract'].update(outcome='count stock',situation='at a stocktake',substitution='stock ledger')
    m.update(method='Synthetic stock count',axes={'count':'شمارش'},classes={'need':'نیاز'},
             vocabulary={'offline':'شمارش آفلاین'})
    for page in ledger['listings']:
        lid=page['listing_id']
        text=page['profile']['description']
        row=m['pages'][lid]
        quote=dict(start=0,end=len(text),quote=text)
        row.update(quotes=[quote],mixed=False,reason='Stock count for shopkeepers',
                   scan='complete',claims=[dict(quote,actor='product',polarity='assert',axis='count')],
                   axes_sha256=fingerprint(m['axes']))
        for q,value in zip(row['judgments'],('same','same','core','viable')):
            q.update(value=value,refs=[0])
    for entry in ledger['selected']:
        eid=entry['evidence_id']
        text=entry['text']
        m['reviews'][eid].update(context='target',context_reason='shopkeeper',primary='need',
            reason='offline comparison',signals=['!offline'],context_span=dict(start=0,end=len(text),quote=text))
    result.update(summary='نمونهٔ آزمایشی برای شمارش کالا',distinction='مقایسهٔ آفلاین',
        risk='امکان ثبت دوباره',economy='تمایل به پرداخت مشخص نیست.',unresolved='ارزیابی دقت در انبار',
        decisions=[dict(id='F1',priority='P0',need='مقایسهٔ موجودی بدون اتصال',
        feature='شمارش محلی',screen='انبار',flow='ثبت و بازخوانی',acceptance='برابری تعداد پس از بازگشایی',
        risk='مقدار کهنه',experiment='قطع و وصل در نمونهٔ آزمایشی',support=list(m['reviews']),
        counter=[],counter_gap='نمونهٔ مخالف کافی نیست.')])
    return result


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.home=self.base/'پرونده ۱'
        self.src=self.save('input',synthetic())
        self.plan=self.base/'prepared.json'
        self.fake=self.save('fake',fixtures(synthetic()))
        self.env=os.environ.copy()
        for k in ('PYTHONPATH','IDEAYAB_TRUST_DIR'):
            self.env.pop(k,None)
        self.env.update(IDEAYAB_OUTPUT_ROOT=str(self.base),PYTHONIOENCODING='utf-8')
        self.skill=False

    def save(self,name,content):
        p=self.base/(name+'.json')
        p.write_text(json.dumps(content),encoding='utf-8')
        return p

    def cli(self,*args,ok=True):
        entry=[sys.executable,'-I','-B',SKILL/'sani.py'] if self.skill else ['ideayab']
        result=subprocess.run([*entry,*args],cwd=self.base,env=self.env,timeout=120,capture_output=True)
        self.assertEqual(result.returncode,0 if ok else 2,(args[0],result.stderr[-420:]))
        return json.loads(result.stdout or result.stderr)

    def start(self,*flags):
        p=self.cli('sani-plan',self.src,'--workspace',self.home,'--output',self.plan,*flags)
        self.assertEqual(p['network_calls'],0)
        self.assertFalse(p['grants_authority'])
        self.pin=p['approval_sha256']
        return p

    def run_study(self,pin=None,ok=True):
        return self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',pin or self.pin,
                      '--public-access-confirmed','--fixtures',self.fake,ok=ok)

    def verify(self,receipt):
        p=Path(receipt['pdf'])
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),receipt['pdf_sha256'])
        html=Path(receipt['html']).read_text(encoding='utf-8')
        self.assertIn('data:font/ttf;base64,',html)
        self.assertIn('<img class="pet"',html)
        self.assertIn('dir="rtl"',html)
        with pymupdf.open(p) as doc:
            self.assertTrue(len(doc)>=4)
            self.assertEqual(len(doc),receipt['inspected']['pages'])
            self.assertIn('پرونده',doc.metadata['title'])
            self.assertTrue(doc[0].get_image_info())
            self.assertTrue(any('Vazirmatn' in f for f in receipt['inspected']['fonts']))
            for page in doc:
                self.assertTrue(page.get_text().strip())
                self.assertTrue(page.get_pixmap(matrix=pymupdf.Matrix(.4,.4)).samples)
            self.assertTrue(any(ord(c) in range(1536,1792) for c in doc[0].get_text()))

    def journey(self):
        self.assertEqual(self.cli('sani-workflow',SKILL/'examples/evaluate.json')['questions'],[])
        self.start()
        report=self.run_study()
        self.assertEqual((report['used_requests'],report['additional_owner_choices']),(4,0))
        self.assertNotEqual(report['presentation']['state'],'decision')
        self.verify(report)
        r=self.home/'market-report.json'
        data=read(r)
        self.assertNotIn('نیازمند تأیید مرحله',data['wizard_text'])
        self.assertEqual(len(data['coverage']['rows']),10)
        before=r.read_bytes()
        self.assertEqual(self.run_study()['pdf_sha256'],report['pdf_sha256'])
        analysis=proposal(Path(report['report_dir']))
        invoke=['sani-deliver','--workspace',self.home,'--expect-receipt',report['receipt_sha256']]
        final=self.cli(*invoke,'--analysis',self.save('analysis',analysis))
        self.verify(final)
        self.assertEqual(final['delivery'],'advisory_only')
        self.assertGreater(final['inspected']['pages'],report['inspected']['pages'])
        model=read(Path(final['report_dir'])/'planning-review.json')
        self.assertEqual(model['model_sha256'],final['model_sha256'])
        self.assertEqual(len(model['sections']['evidence']['experience']),10)
        self.assertEqual(model['sections']['features']['items'][0]['priority'],'P0')
        self.assertFalse(model['implementation_authorized'])
        del analysis['interpretation']['reviews'][next(iter(analysis['interpretation']['reviews']))]
        self.cli(*invoke,'--analysis',self.save('broken',analysis),ok=False)
        self.assertEqual(before,r.read_bytes())
        print('DELIVERY', 'skill' if self.skill else 'cli', 'approvals=1 extra=0 entries=4 rows=10',
              'pages=',final['inspected']['pages'],'network=fixture-only',flush=True)

    def test_installed_cli_approval_to_final_report(self):
        self.journey()

    def test_standalone_skill_approval_to_final_report(self):
        self.skill=True
        self.journey()

    def test_refuse_tamper_and_retarget_before_first_dispatch(self):
        self.start()
        self.run_study('0'*64,ok=False)
        original=self.home
        self.home=self.base/'other'
        self.run_study(ok=False)
        self.home=original
        config=read(self.plan)
        config['budget']['requests']+=1
        self.plan=self.save('tampered',config)
        self.run_study(ok=False)
        self.assertFalse((original/'market-report.json').exists())
        self.assertFalse((self.base/'other'/'market-report.json').exists())

    def test_delivery_on_restriction_and_tamper_rejection(self):
        self.start()
        self.fake=self.save('throttled',fixtures(synthetic(),blocked='bazaar'))
        x=self.run_study()
        self.verify(x)
        receipt=read(self.home/'market-report.json')
        self.assertIn('bazaar',receipt['blocked_providers'])
        self.assertEqual(receipt['provider_attempts']['bazaar'],1)
        self.assertEqual(x['presentation']['state'],'blocked')
        p=Path(x['pdf'])
        p.write_bytes(b'changed test artifact')
        self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',x['receipt_sha256'],ok=False)
        self.assertEqual(p.read_bytes(),b'changed test artifact')

    def test_installed_route_preview_and_conditional_grants(self):
        from ideayab_engine import handoff, review_route as route,review_transit
        from ideayab_engine.models import fingerprint as fp
        spec=dict(requests=6,seconds=300,records=300,bytes=6000000,wall_seconds=500)
        caps=self.save('budgets',{'bazaar':spec,'myket':spec})
        x=self.start('--review-budget',caps,'--review-host','test-host','--review-slots','2')
        self.assertEqual(x['maximum']['requests'],16)
        self.assertEqual(x['review_estimate']['bazaar']['available_after_probe']['requests'],5)
        out=self.run_study()
        self.verify(out)
        self.assertIn('پوشش نظرها',Path(out['html']).read_text(encoding='utf-8'))
        values=proposal(Path(out['report_dir']))
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('study',values))
        path=Path(final['report_dir'])/'planning-review.json'
        model=read(path)
        common=['sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
                '--public-access-confirmed','--review-model',path,'--expect-model',model['model_sha256']]
        for skill in (False,True):
            self.skill=skill
            a=self.cli(*common,'--store','bazaar','--review-preview')
            b=self.cli(*common,'--store','myket','--review-preview')
            self.assertEqual(a['costs']['minimum_store_actions'],2)
            self.assertEqual(a['network_calls']+b['network_calls'],0)
            self.assertEqual(b['review_status'],'no_eligible_control')
            self.assertFalse(b['terminal'])
        self.cli(*common,'--store','bazaar','--start-handoff',ok=False)
        receipt=read(self.home/'market-report.json')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=rq.inventory(state,receipt,model,model['model_sha256'])
        q=queue['queue_sha256']
        ids=a['targets']
        now=rc.utc()
        ticket=dict(schema=route.VERSION,parent=self.pin,queue=q,store='bazaar',provider='local',
                    host=None,scope=ids,nonce='0'*32,issued=now.isoformat(),
                    deadline=(now+timedelta(seconds=30)).isoformat(),control=route.CONTROL)
        measure=dict(status='PASS',reason='verified_https_document',protocol='TLS 1.3',http=200,
                     response_bytes=1234,store_health='UNKNOWN',replay=False,requests=1,elapsed_ms=1,store_requests=0)
        proof=dict(ticket=ticket,measurement=measure,host_sha256=fp({}),checked=now.isoformat(),probe_sha256='1'*64)
        probe=dict(adapter=rt.HOST,slots=1,queue_sha256=q,retained={},checked_at=now.isoformat(),probe_sha256='1'*64)
        choice=flow.derive(state,queue,'bazaar',probe,self.pin,proof=proof)
        copy=deepcopy(state)
        flow.activate(copy,choice,self.pin)
        self.assertEqual(copy['budget']['requests'],9)
        self.assertEqual(review_transit.gate(copy['research110']['batches'][-1])['first'],ids[0])
        tampered=deepcopy(choice)
        tampered['route_proof']['measurement']['status']='HOLD'
        self.assertRaises(ValueError,flow.activate,deepcopy(state),tampered,self.pin)
        ticket=route.issue(self.home,state['plan'],q,'bazaar',ids,'handoff')
        host=dict(schema=handoff.VERSION,queue=q,host='test-host',checked=rc.utc().isoformat(),
                  signals=dict.fromkeys(handoff.SIGNALS,'SUPPORTED'),sessions={ids[0]:'tab-a'},proof='a'*64)
        host['proof']=fp([fp(ticket),host['host'],host['checked'],host['sessions'],host['signals'],measure])
        packet=dict(ticket_sha256=fp(ticket),capability=host,measurement=measure)
        proof,host=route.handoff_proof(self.home,state['plan'],q,'bazaar',ids,packet)
        self.assertRaises((ValueError,FileExistsError),route.issue,self.home,state['plan'],q,'bazaar',ids,'local')
        managed=flow.derive(state,queue,'bazaar',None,self.pin,proof=proof,managed=host)
        copy=deepcopy(state)
        flow.activate(copy,managed,self.pin)
        self.assertEqual(handoff.policy(copy['research110']['batches'][-1]),host)
        self.assertEqual(copy['choices'],[])
        self.assertRaises(ValueError,flow.activate,copy,managed,self.pin)
        self.assertEqual(read(self.home/'market-report.json'),receipt)

        # Exercise the installed handoff, including the two durable dispatch fences.
        # Nothing in this test contacts a source or grants a live permission.
        self.synthetic_chain(managed)

    def synthetic_chain(self, managed):
        import time
        from ideayab_engine import handoff, review_route
        cfg=read(self.plan)
        clock=engine.FixtureClock()
        session=engine.run(cfg,self.home,confirmed=True,approved_plan=self.pin,
                           user_choice=managed,fixture=True,clock=clock,sleep=clock.sleep,
                           transport=engine.FixtureTransport(self.fake,clock))
        self.assertEqual(session['status'],'host_required')
        data=read(self.fake)['responses']
        for index,op in enumerate(('open','more')):
            self.skill=bool(index)
            state=engine.operator_state(self.home)
            expected=state.pop('state_sha256')
            t=next(t for t in engine.pending(state) if engine.host_action(t) and engine._can(state,t))
            action=['market-host-next',self.plan,'--workspace',self.home,'--public-access-confirmed',
                    '--expect-state',expected,'--expect-action',t['id'],
                    '--campaign-sha256',managed['plan_sha256']]
            permit=self.cli(*action)
            self.assertTrue(permit['reservation_only'])
            c=permit['command']
            self.assertEqual((c['session'],c['action']),('tab-a',op))
            self.assertEqual(c['budget']['retry'],0)
            if index:
                self.assertTrue(c['previous'])
                self.assertEqual(c['control']['label'],'همه نظرها')
            pre=dict(witness=handoff.witness(c),ready=True,single_use=True,restricted=False,
                     at=rc.utc().isoformat())
            bad=deepcopy(pre)
            bad['witness']['session']='tab-b'
            self.cli('market-handoff-claim','--workspace',self.home,'--preflight',self.save('wrong',bad),ok=False)
            grant=self.cli('market-handoff-claim','--workspace',self.home,'--preflight',self.save('right',pre))
            spend=['market-handoff-spend','--workspace',self.home,'--grant',self.save('grant',grant)]
            fence=self.cli(*spend)
            with self.assertRaises((ValueError,FileExistsError)):
                handoff.spend(self.home,grant)
            dispatch=rc.utc()
            dom=data[c['url']]['body']
            if index:
                row=dom[dom.index('<article'):dom.index('</article>')+10]
                fresh=row.replace('experience 1.', 'experience 6. Newly observed synthetic text.')
                self.assertNotEqual(row,fresh)
                marker='</div><button type="button">همه نظرها</button>'
                self.assertIn(marker,dom)
                dom=dom.replace(marker,fresh+'</div><button disabled type="button">همهٔ نظرها نمایش داده شد</button>')
            start=rc.utc()
            time.sleep(.005)
            end=rc.utc()
            stamp=dispatch.isoformat()
            at=end.isoformat()
            x=dict(witness=handoff.witness(c),dispatch=stamp,status='ok',
                   reads=[dict(at=tm.isoformat(),digest=fingerprint(dom)) for tm in (start,end)])
            marks=dict(started_at=c['started'],host_ready_at=c['started'],deadline=c['deadline'])
            timing=rc.timeline(marks,stamp,at)
            snap=dict(task_id=c['task'],checkpoint_sha256=c['checkpoint'],permit_sha256=c['permit'],
                      status='ok',tool_calls=1,seconds=sum(timing.values()),model_seconds=0,
                      source_receipt=hashlib.sha256(dom.encode()).hexdigest(),captured_at=at,
                      public=True,synthetic=True,session=c['session'],observed_url=c['url'],
                      action=op,dom=dom,prior_cursor=t['prior_cursor'],control=c['control'],document_status=200,
                      action_timing=dict(timing,dispatch_at=stamp,host_ready_at=c['started']))
            meter=dict(fence=fence['fence'],requests=1,wire_bytes=len(dom.encode()),
                       elapsed_ms=max(1,round((end-dispatch).total_seconds()*1000)),adapter='test-host',enforced=True)
            body=dict(handoff=x,snapshot=snap,meter=meter,slot=grant['slot'])
            bad=deepcopy(body)
            bad['handoff']['reads'][0]['digest']='0'*64
            with self.assertRaises(ValueError):
                engine.host_step(cfg,self.home,confirmed=True,response=bad)
            engine.host_step(cfg,self.home,confirmed=True,response=body)
            duplicate=self.cli('market-host-commit',self.plan,self.save('same',body),'--workspace',self.home,
                               '--public-access-confirmed')
            self.assertTrue(duplicate['idempotent'])
            after=engine.operator_state(self.home)
            self.assertEqual(len(after['receipts']),5+index)
            last=after['receipts'][-1]
            self.assertEqual(last['status'],'ok')
            self.assertEqual(last['public_window']['state'],'explicit_end' if index else 'more')
            self.assertEqual(last['public_window']['count'],5+index)
        report=read(self.home/'market-report.json')
        result=review_route.report_status(self.home,report)['bazaar']
        self.assertEqual((result['successful_continuations'],result['explicit_ends']),(1,1))
        self.assertFalse(result['complete_claim'])
        self.assertEqual((result['tls'],result['control_reserved'],result['control_requests']),('pass',1,1))
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',report['receipt_sha256'])
        self.verify(final)
        self.assertEqual((final['used_requests'],final['control_slots_reserved'],final['charged_actions']),(6,1,7))
        ledger=read(Path(final['report_dir'])/'ledger.json')
        self.assertEqual(sum('Newly observed synthetic text' in x['text'] for x in ledger['selected']),1)

    def test_exact_exclusion_prevents_even_the_first_interactive_action(self):
        spec=dict(requests=6,seconds=300,records=300,bytes=6000000,wall_seconds=500)
        flag='bazaar:org.example.stock.bazaar'
        x=self.start('--review-budget',self.save('budgets',{'bazaar':spec}),'--review-exclude',flag)
        self.assertEqual(x['routes']['exclude'],[flag])
        out=self.run_study()
        final=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('judgment',proposal(Path(out['report_dir']))))
        path=Path(final['report_dir'])/'planning-review.json'
        preview=self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
                       '--public-access-confirmed','--review-model',path,'--expect-model',read(path)['model_sha256'],
                       '--store','bazaar','--review-preview')
        self.assertEqual((len(preview['excluded']),preview['targets'],preview['network_calls']),(1,[],0))
        self.assertFalse(preview['terminal'])
        cfg=read(self.plan)
        cfg['delivery']['routes']['exclude']=[]
        self.plan=self.save('tampered',cfg)
        self.run_study(ok=False)

    def test_single_store_bounded_derivation_no_forged_user_choice(self):
        reserve=dict(requests=4,seconds=200,records=200,bytes=4000000,wall_seconds=500)
        spec=self.save('caps',{'bazaar':reserve})
        self.assertEqual(self.start('--review-budget',spec)['maximum']['requests'],8)
        out=self.run_study()
        packet=proposal(Path(out['report_dir']))
        proof=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                       '--analysis',self.save('judgment',packet))
        model=read(Path(proof['report_dir'])/'planning-review.json')
        receipt=read(self.home/'market-report.json')
        state=engine.verify(read(self.home/'market-state.json'))
        queue=rq.inventory(state,receipt,model,model['model_sha256'])
        probe=dict(adapter=rt.HOST,slots=1,queue_sha256=queue['queue_sha256'],retained={},
                   checked_at=rc.utc().isoformat(),probe_sha256='1'*64)
        choice=flow.derive(state,queue,'bazaar',probe,self.pin)
        self.assertNotIn('user_confirmed',choice)
        bad=deepcopy(choice)
        bad['plan']['delta']['requests']+=1
        with self.assertRaises(ValueError):
            flow.activate(deepcopy(state),bad,self.pin)
        expired=rc.utc()+timedelta(days=10)
        with patch.object(rc,'utc',return_value=expired),self.assertRaises(ValueError):
            flow.activate(deepcopy(state),choice,self.pin)
        with self.assertRaises((ValueError,KeyError)):
            flow.derive(state,queue,'myket',probe,self.pin)
        clock=engine.FixtureClock()
        session=engine.run(read(self.plan),self.home,confirmed=True,approved_plan=self.pin,
                           user_choice=choice,fixture=True,clock=clock,sleep=clock.sleep,
                           transport=engine.FixtureTransport(self.fake,clock))
        self.assertEqual(session['status'],'host_required')
        self.assertFalse(session['choices'])
        events=[e for e in session['events'] if e.get('event')=='within_delivery_authority']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['parent_sha256'],self.pin)
        self.assertEqual(events[0]['plan_sha256'],choice['plan_sha256'])
        self.assertEqual(session['used_requests'],4)
        audited=engine.verify(read(self.home/'market-state.json'))
        self.assertEqual(len(audited['research110']['batches']),2)
        flow.activate(state,choice,self.pin)
        self.assertEqual(len(state['choices']),0)
        self.assertEqual(state['budget']['requests'],8)
        self.assertEqual(len(state['research110']['batches']),2)
        with self.assertRaises(ValueError):
            flow.check_child(state['plan'],state['research110']['batches'],choice)


if __name__=='__main__':
    unittest.main(verbosity=2)
