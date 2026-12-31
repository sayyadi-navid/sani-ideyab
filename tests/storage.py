"""Cross-platform acceptance through the installed engine. Synthetic fixtures only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ideayab_engine import secure_io as io, research110 as research, execution
from ideayab_engine.durable_checkpoint import (DurableCheckpointStore as Store,
    DurableLockError, CheckpointCorruption, RecoveryRequired)
from ideayab_engine.windows_paths import local_path

EXAMPLES = Path(__file__).resolve().parents[1] / 'skill' / 'ideayab' / 'examples'
CFG = EXAMPLES / 'config.json'


def fixtures(config, *, metadata_only=False):
    """Only public URL identities are derived. All payloads are fictional and local."""
    data = {}
    s = research.start(config)
    for t in research.pending(s):
        if t['stage'] != 'discovery':
            continue
        service = t['provider']
        name = 'Inventory stock count for shopkeeper'
        package = 'com.synthetic.stock' + service
        link = '/app/' + package
        card = (f'<a class="rhyme-app-item__details" href="{link}"><img alt="{name}"/><span>{name}</span></a>'
                if service == 'bazaar' else f'<a class="app-detail-link" href="{link}" title="{name}"><p>{name}</p></a>')
        data[execution.address(s['research_id'], t)[0]] = {'body': card}
        from ideayab_engine import competitors
        url = competitors.app_url(service, package)
        profile = {'@type': 'SoftwareApplication', 'name': name, 'url': url,
                   'description': 'A shopkeeper can manage inventory offline, count stock levels for each warehouse and export a complete list of shelf quantities for weekly audits.',
                   'applicationCategory': 'BusinessApplication', 'softwareVersion': '1.0',
                   'aggregateRating': {'ratingValue': 3, 'reviewCount': 5},
                   'review': [{'reviewBody': f'At {service} I used the stock count filter on shelf {i} and need a printable report of missing products.',
                               'reviewRating': {'ratingValue': i}} for i in range(1,6)]}
        if metadata_only:
            data[url] = {'body': '<script type="application/ld+json">'+json.dumps(profile)+'</script>'}
            continue
        description = (profile['description'] if service == 'bazaar' else
                       'A shopkeeper can manage inventory offline. Record a stock count by aisle, '
                       'compare opening and closing quantities and print a daily replenishment list.')
        profile['description'] = description
        for item in profile['review']:
            item['@type'] = 'Review'
        if service == 'bazaar':
            articles = ''.join(
                '<article class="page-module__x__review"><div class="page-module__x__reviewMetadata">'
                f'<span class="rhyme-star-rating" aria-label="{i} of 5"></span></div>'
                f'<p>{item["reviewBody"]}</p></article>'
                for i,item in enumerate(profile['review'],1))
            content = (f'<section class="page-module__x__descriptionCard"><div id="app-description">{description}</div></section>'
                       '<section id="reviews" aria-labelledby="app-reviews-heading">'
                       '<h2 id="app-reviews-heading">نظرات و امتیازها</h2>'
                       f'<div class="page-module__x__reviewList">{articles}</div>'
                       '<button>همه نظرها</button></section>')
        else:
            articles = ''.join(f'<div class="comment-box"><p>{x["reviewBody"]}</p></div>'
                               for x in profile['review'])
            content = (f'<div class="description-wrapper">{description}</div>'
                       '<div class="user-review-wrapper"><div class="rating-title"><span>5 نظر</span></div>'
                       f'<div class="comment-wrapper">{articles}</div></div>')
        data[url] = dict(body='<script type="application/ld+json">'+json.dumps(profile)+'</script>'
                         +f'<main><h1>{name}</h1>{content}</main>')
    return {'schema_version': 1, 'dataset': 'synthetic', 'responses': data}


class Native(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / 'سانی native'
        self.trust = self.root / 'trust'
        env = patch.dict(os.environ, IDEAYAB_OUTPUT_ROOT=str(self.root), IDEAYAB_TRUST_DIR=str(self.trust))
        env.start()
        self.addCleanup(env.stop)
        io.mkdir(self.trust, exclusive=True)
        self.assertTrue(io.private_dir(self.trust))

    def invoke(self, *args, codes=(0,)):
        p = subprocess.run([sys.executable, '-m', 'ideayab_engine', *args], cwd=self.root,
                           capture_output=True, timeout=100)
        self.assertIn(p.returncode, codes, (p.stderr[-450:],p.stdout[-280:]))
        self.assertNotIn(b'Traceback', p.stderr)
        return json.loads(p.stdout or p.stderr or b'{}')

    def test_persian_console_file_and_html(self):
        # PowerShell can emit a UTF-8 BOM. Compare structured output, not glyphs.
        cfg = self.root/'ورودی فارسی.json'
        data = dict(mode='evaluate',idea='برنامه شمارش موجودی',audience='فروشنده',market='IR',platform='android')
        io.publish(cfg,json.dumps(data,ensure_ascii=False).encode('utf-8-sig'))
        with patch.dict(os.environ,PYTHONIOENCODING='cp1252'):
            result = self.invoke('sani-workflow',cfg)
            self.assertEqual(result['provided'],data)
            self.assertFalse(result['grants_authority'])
            page = self.root/'پیش نمایش.html'
            view = self.invoke('sani-wizard','--state','welcome','--locale','fa','--output',page)
            self.assertEqual(view['path'],str(page))
            self.assertEqual(view['network_calls'],0)
            html = io.read_bytes(page)
            self.assertIn('rtl',html.decode('utf-8'))
            self.invoke('sani-wizard','--state','welcome','--locale','en','--output',page,codes=(2,))
            self.assertEqual(io.read_bytes(page),html)

    def test_preflight(self):
        r = self.invoke('host-capabilities','--workspace',self.work)
        self.assertEqual('SUPPORTED', r['storage']['workspace'])
        self.assertFalse(r['grants_authority'] or r['network_calls'] or list(self.work.iterdir()))
        self.assertEqual(r['storage']['backend'], 'windows-ntfs' if os.name == 'nt' else 'posix-dirfd')
        out = self.invoke('host-capabilities','--workspace',self.root.parent/'outside',codes=(2,))
        self.assertEqual(out['storage']['workspace'],'UNAVAILABLE')

    def test_preflight_fails_before_consent(self):
        target = self.root/'estimate.json'
        rejected = self.invoke('market-plan',CFG,'--workspace',self.root.parent/'outside',
                               '--output',target,codes=(2,))
        self.assertIn('storage_unavailable',rejected['reason'])
        self.assertFalse(target.exists())
        with patch.dict(os.environ,IDEAYAB_TRUST_DIR=str(self.work/'inside')):
            response = self.invoke('host-capabilities','--workspace',self.work,codes=(2,))
            self.assertEqual('UNAVAILABLE',response['storage']['workspace'])
            self.assertFalse(list(self.work.iterdir()))
        self.assertEqual(self.invoke('market-plan',CFG,'--workspace',self.work),
                         self.invoke('market-plan',CFG))
        self.assertFalse(list(self.work.iterdir()))

    def test_paths(self):
        for path in ('../escape', 'C:relative', r'\\host\share', r'\\?\C:\case', r'\rooted',
                     'x:stream','NUL.md','aux','COM1.py','file.','folder /foo','x|z','f\n'):
            with self.subTest(path=path):
                self.assertRaises(ValueError,local_path,path)
        self.assertEqual(local_path('C:/safe/سلام').name,'سلام')
        self.assertRaises(ValueError,io.checked,self.root/'..'/'outside')

    def test_os_supplied_temp_and_space(self):
        # Do not resolve the OS spelling before passing it to the application.
        with tempfile.TemporaryDirectory() as raw, patch.dict(os.environ,clear=False):
            os.environ['IDEAYAB_OUTPUT_ROOT'] = raw
            here = Path(raw)/'Long folder name with spaces ~ test'
            io.mkdir(here)
            canonical = io.checked(here)
            self.assertTrue(canonical.samefile(here))
            dest = canonical/'sample'
            io.write(dest,'سلام')
            self.assertEqual(io.read_bytes(here/'sample').decode(),'سلام')
            self.assertRaises(ValueError,io.checked,self.root/'wrong')
            if os.name == 'nt':
                print('OS supplied short directory expanded:', str(here).casefold()!=str(canonical).casefold())
                from ideayab_engine.windows_io import _dos_leaf, _short_path
                short = canonical.parent/_dos_leaf(_short_path,canonical)
                self.assertEqual(io.checked(short),canonical)
                self.assertEqual(io.read_bytes(short/'sample'),io.read_bytes(dest))
                file = canonical/'private long file name.json'
                io.write(file,'original')
                alias = canonical/_dos_leaf(_short_path,file)
                if alias != file:  # short name creation is a volume policy
                    self.assertRaises((OSError,ValueError),io.write,alias,'unsafe',rotate=True)
                    self.assertEqual(io.read_bytes(file),b'original')

    def test_links(self):
        io.mkdir(self.work)
        link = self.root/'link'
        if os.name == 'nt':
            subprocess.run(['cmd','/d','/c','mklink','/J',str(link),str(self.work)],
                           check=True,capture_output=True)
        else:
            link.symlink_to(self.work, target_is_directory=True)
        self.assertRaises((ValueError,OSError),io.write,link/'bad','no')
        self.assertFalse((self.work/'bad').exists())
        io.write(self.work/'first','original')
        os.link(self.work/'first', self.work/'second')
        self.assertRaises((ValueError,OSError),io.write,self.work/'first','bad',rotate=True)
        self.assertRaises((ValueError,OSError),io.read_bytes,self.work/'second')
        self.assertEqual((self.work/'first').read_bytes(),b'original')

    def test_atomic_rotation(self):
        p = self.root/'وضعیت.json'
        io.write(p,'before')
        def fault():
            raise InterruptedError()
        self.assertRaises(InterruptedError,io.publish,p,b'after',rotate=True,before=fault)
        self.assertEqual(io.read_bytes(p),b'before')
        self.assertFalse(list(self.root.glob('.pending-*')))
        self.assertRaises(FileExistsError,io.write,p,'new')
        io.write(p,'new',rotate=True)
        self.assertEqual(io.read_bytes(p),b'new')
        self.assertRaises(ValueError,io.remove,p,expected=b'wrong')
        self.assertEqual(io.read_bytes(p),b'new')

    def test_locks(self):
        a,b = Store(self.work),Store(self.work)
        with a.lock():
            self.assertRaises(DurableLockError,b.commit,{'i':0},'busy')
            self.assertFalse(io.process_exited(os.getpid()))
            self.assertRaises(DurableLockError,b.break_stale_lock,expected_token=a._lock_token,reason='test')
        self.assertRaises(ValueError,io.process_exited,-1)

    def test_concurrent_publication(self):
        # Independent interpreters must never truncate or overwrite another winner.
        target = self.work/'unique'
        io.mkdir(self.work)
        code = """import sys
from ideayab_engine import secure_io as io
sys.stdin.read(1)
try:
    io.write(sys.argv[1], sys.argv[2] * 65536)
except FileExistsError:
    sys.exit(3)
"""
        workers = [subprocess.Popen([sys.executable,'-c',code,target,str(i)],
                                     cwd=self.root,stdin=subprocess.PIPE) for i in range(4)]
        for w in workers:
            w.stdin.write(b'x')
            w.stdin.close()
        codes = [w.wait(timeout=30) for w in workers]
        self.assertEqual(sorted(codes), [0,3,3,3])
        self.assertEqual(io.read_bytes(target), str(codes.index(0)).encode()*65536)
        self.assertEqual(list(self.work.iterdir()),[target])

    def test_hard_exit(self):
        # Real process death, durable owner, no stale-lock deletion by age alone.
        code = ('import os,sys; from ideayab_engine.durable_checkpoint import DurableCheckpointStore; '
                'guard=DurableCheckpointStore(sys.argv[1]).lock(); guard.__enter__(); os._exit(47)')
        r = subprocess.run([sys.executable,'-c',code,self.work],cwd=self.root,timeout=30)
        self.assertEqual(r.returncode,47)
        store = Store(self.work)
        owner = store.inspect_lock()
        self.assertRaises(DurableLockError,store.break_stale_lock,expected_token='bad',reason='test')
        record = store.break_stale_lock(expected_token=owner['token'],reason='offline child exit')
        self.assertFalse(record['automatic_replay_allowed'])
        self.assertIsNone(store.inspect_lock())

    def test_workspace_recovery_through_cli(self):
        args = ('market-research',CFG,'--workspace',self.work)
        self.invoke(*args,codes=(2,))
        current = self.work/'checkpoints/current.json'
        tip = io.read_bytes(current)
        recover = ('market-recover','--workspace',self.work)
        with research.workspace_lock(self.work):
            self.invoke(*recover,'--release-stale-lock',codes=(2,))
            self.assertTrue((self.work/'market.lock/owner.json').exists())
        code = ('import os,sys,pathlib; from ideayab_engine.research110 import workspace_lock; '
                'guard=workspace_lock(pathlib.Path(sys.argv[1])); guard.__enter__(); os._exit(47)')
        r = subprocess.run([sys.executable,'-c',code,self.work],cwd=self.root,timeout=30)
        self.assertEqual(r.returncode,47)
        self.invoke(*recover,codes=(2,))
        audit = self.invoke(*recover,'--release-stale-lock')
        self.assertEqual(audit['state']['receipts'],[])
        self.assertFalse((self.work/'market.lock').exists())
        self.assertEqual(io.read_bytes(current),tip)
        self.assertEqual(self.invoke(*args,codes=(2,))['used_requests'],0)

    def test_crash_recovery(self):
        store = Store(self.work/'checkpoints')
        store.commit({'revision':1},'first')
        def fault(event,info):
            if event == 'before_current_replace':
                raise InterruptedError()
        store.fault_hook = fault
        self.assertRaises(InterruptedError,store.commit,{'revision':2,'inflight':{'task':{'id':'synthetic'}}},'next')
        resumed = Store(self.work/'checkpoints')
        self.assertRaises(RecoveryRequired,resumed.load)
        state = resumed.recover(repair_current=True)
        self.assertEqual(state['state']['revision'],2)
        self.assertFalse(state['safe_to_resume'])
        self.assertFalse(state['outstanding_work'][0]['automatic_replay_allowed'])
        io.write(resumed.generation_path(2),'{}',rotate=True)
        self.assertRaises(CheckpointCorruption,Store(self.work/'checkpoints').recover,repair_current=True)

    def test_console_file_and_reopen(self):
        plan = self.invoke('market-plan',CFG)
        self.invoke('market-plan',CFG,'--output',self.root/'plan.json')
        self.assertEqual(json.loads(io.read_bytes(self.root/'plan.json')),plan)
        args = ('market-research',CFG,'--workspace',self.work)
        for i in range(2):
            r = self.invoke(*args,codes=(2,))
            self.assertEqual(r['reason'],'public_access_not_confirmed')
            self.assertEqual(r['used_requests'],0)
            tip = io.read_bytes(self.work/'checkpoints/current.json')
            if i:
                self.assertEqual(tip,first)
            first = tip
        self.assertFalse((self.work/'market.lock').exists())

    def test_metadata_is_not_a_complete_profile(self):
        fixture = self.root/'metadata.json'
        io.write(fixture,json.dumps(fixtures(json.loads(CFG.read_bytes()),metadata_only=True)))
        plan = self.invoke('market-plan',CFG,'--workspace',self.work)
        self.invoke('market-research',CFG,'--workspace',self.work,'--fixtures',fixture,
                    '--public-access-confirmed','--approve-plan',plan['approval_sha256'],codes=(0,2))
        recs = Store(self.work/'checkpoints').load()['receipts']
        pages = [r for r in recs if r['task']['stage']=='profile']
        self.assertEqual(len(pages),2)
        for r in pages:
            self.assertEqual(r['execution_kind'],'offline_fixture')
            self.assertEqual(r['status'],'uncertain_payload')
            self.assertIn('unusable_description_type_or_markup',r['pdp_validation']['reasons'])
            self.assertFalse(r['pdp_validation']['usable'])
        self.assertFalse(io.read_bytes(self.work/'public-reviews.jsonl').strip())

    def test_installed_synthetic_research(self):
        cfg = json.loads(CFG.read_bytes())
        self.assertEqual(cfg['intake']['dataset'],'synthetic')
        responses = self.root/'synthetic.json'
        io.write(responses,json.dumps(fixtures(cfg)))
        args = ('market-research',CFG,'--workspace',self.work,'--fixtures',responses,
                '--public-access-confirmed','--approve-plan')
        self.invoke(*args,'0'*64,codes=(2,))
        self.assertFalse((self.work/'market-state.json').exists())
        plan = self.invoke('market-plan',CFG)
        r = self.invoke(*args,plan['approval_sha256'],codes=(0,2))
        self.assertEqual(r.get('used_requests'),4,r.get('reason'))
        state = json.loads(io.read_bytes(self.work/'market-state.json'))
        self.assertEqual(len(state['receipts']),4)
        self.assertTrue(all(x['execution_kind']=='offline_fixture' for x in state['receipts']))
        self.assertEqual(len(state['registry']),2)
        self.assertEqual([x['status'] for x in state['receipts']],['ok']*4)
        pages = {r['task']['provider']:r for r in state['receipts'] if r['task']['stage']=='profile'}
        self.assertEqual(set(pages),{'bazaar','myket'})
        for provider,expected in [('bazaar','more'),('myket','no_public_next_observed')]:
            page = pages[provider]
            self.assertTrue(page['pdp_validation']['usable'])
            self.assertEqual(page['public_window']['count'],5)
            self.assertEqual(page['public_window']['state'],expected)
            self.assertEqual(page['public_window']['application'],'direct')
        public = io.read_bytes(self.work/'public-reviews.jsonl')
        rows = [json.loads(line) for line in public.splitlines()]
        self.assertEqual(len(rows),10)
        self.assertEqual(len({r['evidence_id'] for r in rows}),10)
        self.assertEqual(len({r['text'] for r in rows}),10)
        for provider in pages:
            texts = [r for r in rows if r['source']==provider]
            self.assertEqual(sorted(r['stars'] for r in texts),[1,2,3,4,5])
            self.assertTrue(all(r['dataset']=='synthetic' and r['version'] is None
                                and r['published_at'] is None for r in texts))
        store = Store(self.work/'checkpoints')
        self.assertTrue(store.verify_artifacts()['current_state_matches'])
        self.assertEqual(store.load()['receipts'],state['receipts'])
        tip = io.read_bytes(store.current_path)
        self.invoke(*args,plan['approval_sha256'],codes=(0,2))
        self.assertEqual(io.read_bytes(store.current_path),tip)
        self.assertEqual(len(store.load()['receipts']),4)
        head = json.loads(tip)['chain_sha256']
        index = ('market-index','--workspace',self.work,'--expect-chain')
        self.invoke(*index,'0'*64,codes=(2,))
        self.assertFalse(list(self.trust.iterdir()))
        self.assertTrue(self.invoke(*index,head,'--dry-run')['dry_run'])
        self.assertFalse(list(self.trust.iterdir()))
        enrolled = self.invoke(*index,head)
        self.assertEqual(enrolled['head']['chain_sha256'],head)
        self.assertFalse(enrolled['automatic_replay_allowed'])
        self.assertEqual(len(list(self.trust.iterdir())),1)
        render = ('market-materialize','--workspace',self.work,'--expect-chain')
        self.invoke(*render,'0'*64,codes=(2,))
        report = self.invoke(*render,head)
        self.assertTrue(report['report_current'])
        self.assertEqual(report['used_requests'],4)
        self.assertEqual(report['latest_checkpoint']['chain_sha256'],head)
        self.assertEqual(io.read_bytes(store.current_path),tip)
        self.assertEqual(json.loads(io.read_bytes(self.work/'market-state.json'))['receipts'],state['receipts'])
        self.assertEqual(io.read_bytes(self.work/'public-reviews.jsonl'),public)
        published = json.loads(io.read_bytes(self.work/'market-report.json'))
        self.assertEqual(published['receipt_sha256'],report['receipt_sha256'])
        self.assertEqual(published['latest_checkpoint']['chain_sha256'],head)
        self.assertTrue(Store(store.path).verify_artifacts()['current_state_matches'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
