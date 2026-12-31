"""Synthetic message, card and media contracts on the installed distribution."""
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import json
import os
import subprocess
import sys
import tempfile
import unittest

from ideayab_engine import presence as ui, sani_wizard as wizard

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/'skill'/'ideayab'


class Presentation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def cli(self, *args, skill=False, fails=False):
        entry = [sys.executable,'-I','-S','-B',SKILL/'sani.py'] if skill else ['ideayab']
        p = subprocess.run([*entry, *args], cwd=self.root, capture_output=True, timeout=60,
                           env=dict(os.environ,IDEAYAB_OUTPUT_ROOT=str(self.root)))
        self.assertEqual(p.returncode, 2 if fails else 0, (p.stderr+p.stdout)[:200])
        if not fails:
            return json.loads(p.stdout)

    def test_artwork_and_timing(self):
        self.assertEqual(len(set(ui.POSE.values())), 8)
        for pose in set(ui.POSE.values()):
            with self.subTest(pose=pose):
                for fmt in ('gif','webp'):
                    item,data=ui.verified(pose,fmt)
                    self.assertGreater(item['frames'], 6)
                    self.assertLessEqual(item['plays']*item['ms'], 5000)
                    self.assertEqual(data, (SKILL/'scripts/ideayab_engine/sani_assets'/item['file']).read_bytes())
                    if fmt=='gif':
                        self.assertTrue(data.startswith(b'GIF89a'))
                        self.assertEqual(data.count(b'\x21\xf9\x04'),item['frames'])
                    else:
                        self.assertEqual(data[8:12],b'WEBP')
                        self.assertEqual(data.count(b'ANMF'),item['frames'])
                        self.assertIn(b'ANIM',data)
                        self.assertIn(b'ALPH',data)
                self.assertIsNotNone(ui.verified(pose,'png'))

    def test_standalone_and_installed_media_match(self):
        for fmt in ('gif','webp','png'):
            for standalone in (False,True):
                p=self.root/f'سلام سانی {int(standalone)}.{fmt}'
                out=self.cli('sani-wizard','--chat-media',p,skill=standalone)
                self.assertEqual(out['pose'],'wave')
                self.assertFalse(out['rendered_in_host'] or out['network_calls'])
                self.assertEqual(out['sha256'],sha256(p.read_bytes()).hexdigest())
                self.assertIn('%20',out['local_markdown'])
                self.assertTrue(out['local_markdown'].startswith('!['))
                self.assertEqual(p.read_bytes(),ui.verified('wave',fmt)[1])

    def test_intake_chat_and_plugin(self):
        for name,state in [('evaluate','thinking'),('discover','thinking')]:
            out=self.cli('sani-workflow',SKILL/'examples'/(name+'.json'))
            self.assertEqual(out['presentation']['state'],state)
            self.assertFalse(out['grants_authority'] or out['network_calls'])
        blank=self.root/'empty.json'
        blank.write_text('{}')
        out=self.cli('sani-workflow',blank,skill=True)
        self.assertEqual(out['presentation']['pose'],'wave')
        for pose in ('wave','think'):
            item=ROOT/'plugin/skills/sani/assets'/(pose+'.gif')
            self.assertEqual(item.read_bytes(),ui.verified(pose,'gif')[1])

    def test_static_and_text(self):
        info=self.cli('sani-wizard','--reduced-motion')
        self.assertEqual(info['presentation']['preferred'],'png')
        html=wizard.render(info)
        self.assertNotIn('<source',html)
        self.assertIn('image/png',html)
        for option in ('--no-mascot','--text-only'):
            text=self.cli('sani-wizard',option,'--locale','en')
            self.assertTrue(text['text'])
            self.assertEqual(text['presentation']['alternatives'],[])
            self.assertNotIn('data:image/',wizard.render(text))
        name=self.root/'forbidden.gif'
        quiet=self.cli('sani-wizard','--reduced-motion','--chat-media',name)
        self.assertEqual(quiet['status'],'no_export')
        self.assertFalse(name.exists())

    def test_dedup_without_persistent_state(self):
        p=self.root/'skip.webp'
        same=self.cli('sani-wizard','--previous-state','decision','--state','blocked','--chat-media',p)
        self.assertEqual(same['status'],'no_export')
        self.assertFalse(p.exists())
        self.assertEqual(same['state'],'blocked')
        self.assertIn('text',same)
        self.assertEqual(self.cli('sani-wizard','--state','thinking','--previous-state','welcome',
                                  '--chat-media',p)['status'],'media_created')

    def test_export_is_exclusive_and_separate(self):
        dest=self.root/'exists.gif'
        dest.write_bytes(b'prior')
        self.cli('sani-wizard','--chat-media',dest,fails=True)
        self.assertEqual(dest.read_bytes(),b'prior')
        for opts in (['--choice-output','out'],['--output','card.html'],['--gallery'],
                     ['--confirm-plan','a'*64],['--stage-plan','study.json'],['--text-only']):
            self.cli('sani-wizard','--chat-media','new.gif',*opts,fails=True)
        for invalid in ('note.md','payload.py','../outside.gif'):
            self.cli('sani-wizard','--chat-media',invalid,fails=True)
        self.assertEqual(list(self.root.iterdir()),[dest])

    def test_corruption_and_closed_names(self):
        self.assertIsNone(ui.verified('../wave','png'))
        self.assertIsNone(ui.verified('wave','svg'))
        with patch.object(ui,'MOTION','0'*64):
            self.assertEqual(ui.present('welcome')['preferred'],'png')
            self.assertNotIn('<source',wizard.render(wizard.snapshot()))
        with patch.object(ui,'STATIC','0'*64):
            self.assertEqual(ui.present('welcome')['kind'],'text')
            self.assertNotIn('data:image/',wizard.render(wizard.snapshot()))

    def test_gate_priority(self):
        for request in ('complete','evidence'):
            self.assertEqual(wizard.snapshot(state=request)['state'],'idle')
        eligible=dict(status='completed',implementation_authorized=False,
                      coverage=dict(gate_status='PASS',rows=[{}],gaps=[]))
        self.assertEqual(ui.signal(eligible),'complete')
        for status in ('stopped','awaiting_user','draft_paused','partial','narrowed_paused','host_required','running','other'):
            self.assertNotEqual(ui.signal(dict(eligible,status=status)),'complete')
        for reason in ('interrupted_unknown','unknown_send_quarantined'):
            self.assertEqual(ui.signal(dict(eligible,stop_reason=reason)),'blocked')
        for patch_ in (dict(gaps=None),dict(gaps=['pending']),dict(rows=[]),dict(gate_status='PARTIAL'),
                       dict(gate_status='BLOCKED'),dict(structural_gaps=['unanswered'])):
            self.assertEqual(ui.signal(dict(eligible,coverage={**eligible['coverage'],**patch_})),'blocked')
        self.assertEqual(ui.signal(dict(eligible,blocked_providers=['store'])),'blocked')
        self.assertNotEqual(ui.signal(dict(eligible,implementation_authorized=True)),'complete')

    def test_card_is_local_and_escaped(self):
        view=wizard.snapshot(state='thinking')
        view['text']='<script>neverRun()</script>'
        html=wizard.render(view)
        self.assertIn('&lt;script&gt;',html)
        self.assertNotIn('<script',html)
        self.assertIn('prefers-reduced-motion: no-preference',html)
        self.assertIn("default-src 'none'",html)
        self.assertIn('data:image/webp',html)
        self.assertIn('data:image/png',html)

    def test_gallery_independent(self):
        path=self.root/'gallery.html'
        out=self.cli('sani-wizard','--gallery','--output',path,skill=True)
        self.assertFalse(out['rendered_in_host'] or out['grants_authority'] or out['network_calls'])
        data=path.read_text(encoding='utf-8')
        self.assertEqual(data.count('<template>'),8)
        self.assertIn("script-src 'sha256-",data)
        self.cli('sani-wizard','--gallery','--output','bad.html','--receipt','research.json',fails=True)
        self.assertFalse((self.root/'bad.html').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
