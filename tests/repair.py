"""Installed, offline, synthetic release acceptance."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ideayab_engine import handoff, review_queue, product_review


class Repair(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.data=Path(__file__).resolve().parents[1]/'skill'/'ideayab'/'examples'

    def call(self,*args,ok=True):
        p=subprocess.run([sys.executable,'-m','ideayab_engine',*args],cwd=self.root,
                         env=dict(os.environ,IDEAYAB_OUTPUT_ROOT=str(self.root)),
                         capture_output=True,timeout=25)
        self.assertNotIn(b'Traceback',p.stderr)
        self.assertEqual(p.returncode,0 if ok else 2,p.stderr)
        return json.loads((p.stdout if ok else p.stderr) or b'{}')

    def put(self,x):
        p=self.root/'fixture.json'
        p.write_text(json.dumps(x))
        return p

    def test_partial(self):
        self.assertEqual(self.call('intake',self.put({'schema_version':1}))['status'],'needs_input')
        self.assertEqual(self.call('sani-workflow',self.put({'idea':'x','domain':'y'}))['missing'],['mode'])
        self.assertEqual(self.call('sani-workflow',self.put({'idea':'x'}))['missing'],['audience','market','platform'])

    def test_complete(self):
        self.assertEqual(self.call('intake',self.data/'intake.json')['status'],'ready')
        for mode in ('evaluate','discover'):
            self.assertEqual(self.call('sani-workflow',self.data/(mode+'.json'))['questions'],[])
        self.assertEqual(self.call('market-plan',self.data/'config.json')['route']['execution'],'not_started')

    def test_invalid(self):
        for cmd in ['market-plan','sani-workflow','intake']:
            for x in [[],{'mode':False},{'idea':{},'schema_version':1}]:
                self.assertFalse(self.call(cmd,self.put(x),ok=False)['output_current'])

    def test_no_overwrite(self):
        p=self.root/'route'
        args=['intake',self.data/'intake.json','--output']
        self.call(*args,p)
        saved=p.read_bytes()
        self.assertEqual(json.loads(saved)['status'],'ready')
        if os.name == 'posix':
            self.assertEqual(p.stat().st_mode & 0o077,0)
        else:
            from ideayab_engine import secure_io
            self.assertEqual(secure_io.read_bytes(p),saved)
        self.call(*args,p,ok=False)
        q=self.root/'link'
        if os.name == 'nt':
            os.link(p,q)
        else:
            q.symlink_to(p)
        self.call(*args,q,ok=False)
        self.call(*args,self.root/'..'/'outside',ok=False)
        self.assertEqual(saved,p.read_bytes())

    def test_unknown_needs_different_subject(self):
        def row(i,s):return dict(task=dict(listing_id=i,page_action='open',provider='demo'),status=s)
        r=[row('a','interrupted_unknown'),row('a','ok')]
        self.assertIn('demo',review_queue.unresolved(dict(receipts=r)))
        self.assertFalse(review_queue.unresolved(dict(receipts=r+[row('b','ok')])))

    def test_new_witness_reopens_decision(self):
        trace=dict(support='["a"]',counter='["b"]',target_asks='[]',unspecified_asks='[]',publisher_cells='["p"]')
        a=dict(a='before',b='counter')
        def digest(v,c):return product_review.signature(trace,v,dict(p=c))
        h=digest(a,1)
        self.assertNotEqual(h,digest(dict(a,b='revised'),1))
        self.assertNotEqual(h,digest(a,2))
        self.assertRaises(KeyError,digest,{},1)

    def test_diagnostic_fence(self):
        case=self.root/'demo'
        x=dict(session='fixture',url=handoff.URL,prior=[True,False,False])
        handoff.diagnostic(case,'issue',x)
        self.assertRaises(ValueError,handoff.diagnostic,case,'take',dict(x,session='foreign'))
        handoff.diagnostic(case,'take',x)
        self.assertRaises(FileExistsError,handoff.diagnostic,case,'take',x)
        self.assertEqual(handoff.diagnostic(case,'commit',{})['status'],'quarantined')
        self.assertRaises(ValueError,handoff.diagnostic,case,'take',x)


if __name__=='__main__':
    unittest.main(verbosity=2)
