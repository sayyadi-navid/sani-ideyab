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
