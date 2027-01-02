"""Cross-platform regression for action sharing. All pages and responses are synthetic."""
from copy import deepcopy
from io import BytesIO
from email.message import Message
from urllib.error import HTTPError
from unittest.mock import patch
from collections import Counter
import json
from pathlib import Path
import unittest
import delivery
from routes import synthetic,html
from ideayab_engine import (competitors as cards,shared_budget as pool, research110 as engine,
    delivery as flow, execution, transport, research_policy as rp, staged_budget as sb)
from ideayab_engine.models import fingerprint


class Pool(unittest.TestCase):
    setUp=delivery.Delivery.setUp
    save=delivery.Delivery.save
    cli=delivery.Delivery.cli
    start=delivery.Delivery.start
    run_study=delivery.Delivery.run_study

    def prepare(self, *, shared=True, restricted=503, reference=False, cap=None, supply=18, hold=4, extra=()):
        cfg=synthetic()
        cfg['query_plan'].pop('synonyms')
        cfg['budget']=dict(requests=8,seconds=300,wall_seconds=600,records=300,
                           stages=dict(discovery=4,profile=3,exploration=1),
                           per_provider=dict(bazaar=4,myket=4))
        plan=engine.plan(cfg)
        data={}
        for q in plan['queries']:
            if q['stage']!='discovery':continue
            for store in ('myket','bazaar'):
                href=cards.search_url(store,q['query'])
                if store=='bazaar' and restricted:
                    data[href]=dict(status='blocked' if restricted==429 else 'unavailable',
                        http_status=restricted,reason='http_error' if restricted==503 else 'access_or_rate_limit')
                    continue
                anchors=[]
                for i in range(supply):
                    pkg='org.example.stock.'+store+str(i)
                    label=f'Shop inventory ledger {store} {i}'
                    css='rhyme-app-item__details' if store=='bazaar' else 'app-detail-link'
                    anchors.append(f'<a class="{css}" title="{label}" href="/app/{pkg}"><img alt="{label}"/><p>{label}</p></a>')
                    link=cards.app_url(store,pkg)
                    data[link]=dict(body=html(store,label,link))
                data[href]=dict(body=''.join(anchors))
        flags=['--study-scope','market']
        if shared:flags+=['--shared-budget']
        if reference:
            pkg='org.example.reference'
            link=cards.app_url('bazaar',pkg)
            data[link]=dict(body=html('bazaar','reference ledger',link))
            flags+=['--reference','bazaar:'+pkg]
        if hold:
            flags+=['--review-budget',self.save('reserve',dict(bazaar=dict(
                        requests=hold,seconds=300,records=200,bytes=4000000,wall_seconds=500)))]
        if cap:flags+=['--store-limits',self.save('cap',cap)]
        self.src=self.save('input',cfg)
        self.fake=self.save('fake',dict(schema_version=1,dataset='synthetic',responses=data))
        return self.start(*flags,*extra)

    def report(self):
        out=self.run_study()
        r=delivery.read(self.home/'market-report.json')
        self.assertEqual(out['receipt_sha256'],r['receipt_sha256'])
        engine.verify(delivery.read(self.home/'market-state.json'))
        self.assertEqual(len(r['receipts']),len({x['task']['id'] for x in r['receipts']}))
        self.assertTrue(all(x['attempt_number']==1 for x in r['receipts']))
        return r

    def test_pool_moves_both_unused_allocations(self):
        plan=self.prepare()
        self.assertEqual(plan['maximum']['requests'],12)
        r=self.report()
        self.assertEqual(r['used_requests'],12)
        self.assertEqual(r['stage_attempts'],dict(discovery=4,profile=8))
        self.assertEqual(r['shared_budget']['eligible_pages'],0)
        self.assertGreater(r['shared_budget']['pending_pages'],0)
        self.assertEqual(r['shared_budget']['remaining'],0)
        self.assertEqual(r['shared_budget']['above_initial_store_target']['myket'],6)
        self.assertEqual(self.report()['receipt_sha256'],r['receipt_sha256'])

    def test_named_pdp_when_search_fails(self):
        self.skill=True
        self.prepare(reference=True)
        r=self.report()
        self.assertEqual(r['receipts'][4]['task']['package'],'org.example.reference')
        self.assertEqual(r['shared_budget']['forecast']['held_for_reviews']['bazaar'],4)
        self.assertEqual(r['used_requests'],8)

    def test_restriction_stops_that_source(self):
        self.prepare(restricted=429,reference=True)
        r=self.report()
        self.assertEqual(r['provider_attempts']['bazaar'],1)
        self.assertIn('bazaar',r['blocked_providers'])
        self.assertEqual(r['used_requests'],12)

    def model(self,focus):
        out=self.run_study()
        packet=delivery.proposal(Path(out['report_dir']))
        if not focus:
            for lid,row in packet['interpretation']['pages'].items():
                if lid.startswith('bazaar:'):
                    for item,key in zip(row['judgments'],('overlap','overlap','component','complement')):
                        item['value']=key
                    row['reason']='Synthetic component of the job'
            selected=delivery.read(Path(out['report_dir'])/'ledger.json')['selected']
            packet['decisions'][0]['support']=[x['evidence_id'] for x in selected if x['listing_id'].startswith('myket:')]
        doc=self.cli('sani-deliver','--workspace',self.home,'--expect-receipt',out['receipt_sha256'],
                     '--analysis',self.save('judgment',packet))
        path=Path(doc['report_dir'])/'planning-review.json'
        return path,delivery.read(path)

    def test_release_after_verified_empty_queue(self):
        self.prepare(reference=True)
        path,model=self.model(False)
        flags=['sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
              '--public-access-confirmed','--fixtures',self.fake,'--settle-pool',
              '--review-model',path,'--expect-model',model['model_sha256']]
        self.cli(*(flags[:-1]+['a'*64]),ok=False)
        r=self.cli(*flags)
        self.assertEqual(r['used_requests'],12)
        self.assertEqual(r['shared_budget']['remaining'],0)
        self.cli(*flags,ok=False)
        state=engine.verify(delivery.read(self.home/'market-state.json'))
        self.assertEqual(len(state['receipts']),12)
        self.assertEqual(len(state['research110']['batches']),2)
        self.assertEqual(len({r['task']['id'] for r in state['receipts']}),12)

    def test_review_grant_shares_parent_meter(self):
        self.prepare(reference=True,hold=6)
        path,model=self.model(True)
        self.cli('sani-run',self.plan,'--workspace',self.home,'--approve-plan',self.pin,
              '--public-access-confirmed','--fixtures',self.fake,'--settle-pool',
              '--review-model',path,'--expect-model',model['model_sha256'],ok=False)
        state=engine.verify(delivery.read(self.home/'market-state.json'))
        rec=delivery.read(self.home/'market-report.json')
        queue=delivery.rq.inventory(state,rec,model,model['model_sha256'])
        probe=dict(adapter=delivery.rt.HOST,slots=1,queue_sha256=queue['queue_sha256'],retained={},
                   checked_at=delivery.rc.utc().isoformat(),probe_sha256='1'*64)
        choice=flow.derive(state,queue,'bazaar',probe,self.pin)
        self.assertEqual(choice['delta']['requests'],4)
        clock=engine.FixtureClock()
        report=engine.run(delivery.read(self.plan),self.home,confirmed=True,approved_plan=self.pin,
                           user_choice=choice,fixture=True,clock=clock,sleep=clock.sleep,
                           transport=engine.FixtureTransport(self.fake,clock))
        self.assertEqual(report['status'],'host_required')
        self.assertEqual(report['budget']['requests'],14)
        self.assertEqual(report['shared_budget']['remaining'],4)
        self.assertEqual(len(report['choices']),0)
        engine.verify(delivery.read(self.home/'market-state.json'))

    def test_caps_and_fixed_contract(self):
        self.prepare(cap={'myket':5,'bazaar':12})
        self.assertEqual(self.report()['provider_attempts']['myket'],5)

    def test_no_transfer_without_opt_in(self):
        self.prepare(shared=False)
        r=self.report()
        self.assertEqual(r['used_requests'],6)
        self.assertNotIn('shared_budget',r)

    def test_tamper_cannot_gain_capacity(self):
        self.prepare()
        cfg=delivery.read(self.plan)
        cfg['delivery']['pool']['requests']+=1
        self.plan=self.save('bad',cfg)
        self.run_study(ok=False)
        self.assertFalse((self.home/'market-report.json').exists())

    def test_duplicate_reference_and_quarantine(self):
        for flag in ('--reference','--review-exclude'):
            self.start=lambda *flags:self.cli('sani-plan',self.src,'--workspace',self.home,
                                             '--output',self.plan,*flags,ok=False)
            result=self.prepare(reference=True,extra=[flag,'bazaar:org.example.reference'])
            self.assertEqual(result['outcome'],'rejected')
            self.assertFalse(self.plan.exists())


class Errors(unittest.TestCase):
    def fetch(self,body,wait=None,status=503):
        msg=Message()
        msg['Content-Type']='text/html'
        msg['Set-Cookie']='never-save-me'
        msg['Via']='never-save-me'
        if wait:msg['Retry-After']=wait
        url=cards.search_url('bazaar','offline')
        stream=BytesIO(body)
        with patch.object(execution.MemoryOpener,'open',side_effect=HTTPError(url,status,'fixture',msg,stream)) as op:
            result=transport._get(url,'html',execution.MemoryOpener([]))
            self.assertEqual(op.call_count,1)
            self.assertTrue(stream.closed)
            self.assertNotIn('never-save-me',str(result))
            return result

    def test_distinct_http_failures(self):
        for text,kind in [(b'','empty_read'),(b'maintenance','maintenance'),(b'no healthy upstream','upstream'),
                          (b'captcha challenge','challenge'),(b'too many requests','rate_limit'),(b'other','unclassified')]:
            r=self.fetch(text)
            self.assertEqual(r.http_diagnostic['hint'],kind)
            self.assertEqual(r.status=='blocked',kind in ('challenge','rate_limit'))
            self.assertIsNone(r.body)
        self.assertEqual(self.fetch(b'a'*9000).received_bytes,4096)
        self.assertEqual(self.fetch(b'x',status=429).status,'blocked')

    def test_pause_follows_source(self):
        r=self.fetch(b'maintenance','65')
        a=engine.start(synthetic())
        t=engine.pending(a)[0]
        rp.begin_attempt(a,t,0)
        rp.classify(a,t,r,{},0)
        self.assertTrue(rp.source_wait(a,t['provider'],64))
        self.assertFalse(rp.source_wait(a,t['provider'],65))
        self.assertEqual(self.fetch(b'x','never-save-me').retry_after,'unparsed')
        self.assertFalse(rp.source_wait(a,'other',5))


if __name__=='__main__':
    unittest.main()

