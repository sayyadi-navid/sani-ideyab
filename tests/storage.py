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


def fixtures(config):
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
        data[url] = {'body': '<script type="application/ld+json">'+json.dumps(profile)+'</script>'}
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

    def test_preflight(self):
        r = self.invoke('host-capabilities','--workspace',self.work)
        self.assertEqual('SUPPORTED', r['storage']['workspace'])
        self.assertFalse(r['grants_authority'] or r['network_calls'] or list(self.work.iterdir()))
        self.assertEqual(r['storage']['backend'], 'windows-ntfs' if os.name == 'nt' else 'posix-dirfd')
        out = self.invoke('host-capabilities','--workspace',self.root.parent/'outside',codes=(2,))
        self.assertEqual(out['storage']['workspace'],'UNAVAILABLE')

    def test_paths(self):
        for path in ('../escape', 'C:relative', r'\\host\share', r'\\?\C:\case', r'\rooted',
                     'x:stream','NUL.md','aux','COM1.py','file.','folder /foo','x|z','f\n'):
            with self.subTest(path=path):
                self.assertRaises(ValueError,local_path,path)
        self.assertEqual(local_path('C:/safe/سلام').name,'سلام')
        self.assertRaises(ValueError,io.checked,self.root/'..'/'outside')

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
        store = Store(self.work/'checkpoints')
        self.assertTrue(store.verify_artifacts()['current_state_matches'])
        self.assertEqual(store.load()['receipts'],state['receipts'])
        tip = io.read_bytes(store.current_path)
        self.invoke(*args,plan['approval_sha256'],codes=(0,2))
        self.assertEqual(io.read_bytes(store.current_path),tip)
        self.assertEqual(len(store.load()['receipts']),4)


if __name__ == '__main__':
    unittest.main(verbosity=2)
