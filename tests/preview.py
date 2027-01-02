"""Additional synthetic preview checks. Run tests/smoke.py separately for legacy intake."""
import unittest
from depth_cases import Depth
from pathlib import Path
from smoke import cli
from ideayab_engine import portable, handoff

EXAMPLES = Path(__file__).resolve().parents[1]/'skill'/'ideayab'/'examples'


class Preview(unittest.TestCase):
    def test_installed(self):
        self.assertEqual(cli('--build-info'), {'product': '1.11.12', 'build': '12FOCUS'})

    def test_evaluate(self):
        preview = cli('sani-workflow', str(EXAMPLES/'evaluate.json'))
        self.assertEqual(preview['mode'], 'evaluate')
        self.assertFalse(preview['questions'] or preview['grants_authority'] or preview['network_calls'])

    def test_discover(self):
        preview = cli('sani-workflow', str(EXAMPLES/'discover.json'))
        self.assertEqual(preview['mode'], 'discover')
        self.assertEqual(preview['missing'], [])
        self.assertEqual(preview['status'], 'ready_for_preview')

    def test_text(self):
        for locale, direction in [('fa','rtl'),('en','ltr')]:
            result = cli('sani-wizard','--state','welcome','--locale',locale,'--text-only')
            self.assertEqual(result['dir'], direction)
            self.assertFalse(result['network_calls'])

    def test_no_dispatch(self):
        info = cli('host-capabilities')
        self.assertEqual(info['selected'], 'text')
        self.assertFalse(info['grants_authority'] or info['network_calls'] or info['automatic_fallback'])

    def test_incomplete_capabilities(self):
        for missing in handoff.SIGNALS:
            signals = {key:portable.YES for key in handoff.SIGNALS if key != missing}
            self.assertEqual(portable.readiness('handoff','review',signals),portable.UNKNOWN)

    def test_plan(self):
        view = cli('market-plan',str(EXAMPLES/'config.json'))
        self.assertEqual(view['route']['execution'], 'not_started')
        self.assertEqual(view['budget']['requests'], 4)
        self.assertEqual(len(view['approval_sha256']), 64)

    def test_changed_tab_and_late_observation(self):
        c = dict(session='fixture',url='https://example.org/',command_sha256='a'*64,host='fixture',
                 previous='b'*64,control='fictitious',version='fixture',role='test',started=1,deadline=8)
        x = dict(status='ok',witness=handoff.witness(c),dispatch=2,
                 reads=[dict(at=t,digest='c'*64) for t in (3,4)])
        self.assertEqual(handoff.pair(c,x,5), 'c'*64)
        self.assertRaises(ValueError,handoff.pair,c,x,9)
        x['witness']['session']='changed'
        self.assertRaises(ValueError,handoff.pair,c,x,5)


if __name__ == '__main__':
    unittest.main(verbosity=2)
