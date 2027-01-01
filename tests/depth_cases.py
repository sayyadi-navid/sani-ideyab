"""Offline tests for budget, restart, UI identity and evidence boundaries."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from ideayab_engine import review_depth as d, review_text as text, public_page, review_envelope
from ideayab_engine.models import fingerprint as fp


class Depth(unittest.TestCase):
    def setUp(self):
        self.product=dict(store='bazaar',package='com.synthetic.notes',url='https://cafebazaar.ir/app/com.synthetic.notes')
        self.lid='bazaar:com.synthetic.notes'
        self.root=dict(task=dict(provider='bazaar',listing_id=self.lid,stage='profile'),status='ok',
            attempt_id='a',pdp_validation=dict(usable=True,parsed_profile=dict(self.product,version='1',name='Notes')),
            pdp_observed_url=self.product['url'],public_window=dict(count=0,state='more',description_sha256='z'))
        self.session='demo'
        self.rows=[self.root]
        self.append('open','more',0)
        self.append('more','more',2)

    def append(self,op,state,n):
        self.rows.append(dict(task=dict(listing_id=self.lid,stage='review',provider='bazaar',page_action=op,
                profile_attempt='a',prior_sha256=fp(self.rows[-1]),target_url=self.product['url']),
            status='ok',page_payload=dict(session=self.session,synthetic=False,frame=dict(header=[self.product["url"],self.session,"Notes","نسخه 1","نظرات و امتیازها","",[]],
                items=[[str(i),1,None,None,None,False] for i in range(n)])),
            public_window=dict(count=n,last_added=n-self.rows[-1]['public_window']['count'],state=state)))

    def resume(self):
        prior=dict(scope={'dataset':'real'},status='awaiting_user',stop_reason='host_tranche_finished',receipts=self.rows)
        prior['receipt_sha256']=fp(prior)
        return d.anchors(prior,prior['receipt_sha256'],[self.product])

    def test_new_session_charges_prefix_exactly_once(self):
        anchor=self.resume()
        self.session='other'
        for r in self.rows[1:]:r['page_payload']['session']=self.session
        self.append('more','explicit_end',4)
        report=d.summarize(self.rows,'bazaar',anchor)
        row=report['listings'][0]
        self.assertEqual((row['new_in_run'],row['beyond_anchor'],row['alignment'],row['end']),(4,2,'aligned',True))
        self.assertFalse(report['grants_authority'])

    def test_reordered_previous_frame_stops(self):
        a=self.resume()
        self.rows[-1]['page_payload']['frame']['items'].reverse()
        state=dict(plan={'delivery':{'resume':a}},receipts=self.rows)
        self.assertFalse(d.may_continue(state,self.root))
        self.assertEqual(d.summarize(self.rows,'bazaar',a)['listings'][0]['alignment'],'list_changed')

    def test_version_and_control_drift(self):
        a=self.resume()
        unit=a['targets'][self.lid]
        self.assertEqual(d.alignment(unit,self.root,self.rows[1:2]),'checking')
        self.rows[-1]['public_window']['control']='different'
        self.assertEqual(d.alignment(unit,self.root,self.rows[1:]),'list_changed')
        self.root['pdp_validation']['parsed_profile']['version']='2'
        self.assertEqual(d.alignment(unit,self.root,[]),'profile_changed')

    def test_unknown_blocked_or_gapped_is_not_replayable(self):
        for status in ['blocked','interrupted_unknown','unavailable']:
            self.rows[-1]['status']=status
            with self.assertRaises(ValueError):self.resume()
        self.rows[-1]['status']='ok'
        self.rows[-1]['public_window']['continuity_gap']=True
        with self.assertRaises(ValueError):self.resume()

    def test_no_cross_store_or_free_rebuild(self):
        item=dict(routes={'mode':'system-reviews'},resume=self.resume(),reviews={'bazaar':{'requests':3}})
        with self.assertRaises(ValueError):d.check_resume(item,[self.product])
        item['reviews']['bazaar']['requests']=4
        d.check_resume(item,[self.product])
        with self.assertRaises(ValueError):d.check_resume(item,[dict(self.product,store='myket')])

    def test_snapshot_cost_grows_faster_than_actions(self):
        a=d.scenarios({'records':35},'bazaar',1,[3])
        b,c=a['scenarios'][:2]
        self.assertEqual((b['estimated']['records'],c['estimated']['records']),(16,72))
        self.assertIn('records',c['exceeds'])
        self.assertFalse(a['end_guaranteed'] or a['grants_authority'])

    def test_bound_large_scenario_and_no_zero(self):
        a=d.propose(300,300)
        self.assertIn('records',a['capped'])
        self.assertEqual(a['reserve']['records'],20000)
        self.assertLessEqual(a['reserve']['bytes'],512000000)
        with self.assertRaises(ValueError):d.propose(1,0)
        self.assertEqual(d.propose(2,4)['reserve']['requests'],11)

    def test_missing_control_does_not_close(self):
        self.rows[-1]['public_window']['state']='no_public_next_observed'
        self.assertEqual(d.summarize(self.rows,'bazaar')['ends'],0)
        self.rows[-1]['public_window'].update(state='explicit_end',continuity_gap=True)
        self.assertEqual(d.summarize(self.rows,'bazaar')['ends'],0)

    def test_myket_untrusted_summary_and_unfollowed_link(self):
        m=dict(self.root,task=dict(stage='profile',provider='myket',listing_id='myket:com.synthetic.notes',package='com.synthetic.notes'))
        m['pdp_capture']='<main><div class="user-review-wrapper"><div class="review-summary-wrapper"><button>نظرهای بیشتر</button></div><a href="/public">نمایش نظرات بیشتر</a></div></main>'
        r=next(iter(d.surfaces(dict(receipts=[m])).values()))
        self.assertEqual((r['buttons'],r['links'],r['automatic_navigation']),(0,1,False))

    def test_no_button_no_end(self):
        state=public_page.navigation('myket',[],[],7)
        self.assertEqual(state['state'],'no_public_next_observed')

    def test_clipped_or_ambiguous_never_certified(self):
        phrases=[['Synthetic…',4,None,None,None,False]]
        win=SimpleNamespace(punctuation={fp(['Synthetic…',4])},render=dict(delivered=True,collection_items=1),
            list_read={'accepted':True},block=None,error=None,public_ui=review_envelope.CURRENT)
        t=dict(provider='bazaar',page_action='more',offset=0,prior_sha256='a')
        def check(rows,cont=()):
            win.render.pop('verbatim',None)
            text.attest(win,t,dict(permit_sha256='b'),rows,cont,[])
            return win.render.get('verbatim')
        self.assertTrue(check(phrases))
        self.assertFalse(check([phrases[0][:-1]+[True]]))
        self.assertFalse(check(phrases,[['BUTTON','بیشتر',None,0,False]]))
        self.assertFalse(check(phrases*2))
        self.assertFalse(check([['Synthetic…',2,None,None,None,False]]))
        self.assertFalse(check([['different…',4,None,None,None,False]]))

    def test_permit_or_frame_substitution_refused(self):
        rows=[['Synthetic…',4,None,None,None,False]]
        packet=dict(indices=[0],binding=text.signature(rows,[0],'permit','a'))
        m=dict(delivered=True,payload='collection',collection_items=1,verbatim=packet)
        rec=dict(status='ok',task=dict(provider='bazaar',page_action='more',prior_sha256='a'),
            page_payload=dict(frame=dict(items=rows),permit_sha256='other'),
            runtime={'transport':{'system_https':dict(public_ui=review_envelope.CURRENT,render=m,list_read={'accepted':True})}})
        with self.assertRaises(ValueError):text.confirm(rec,{},[])
        rec['page_payload']['permit_sha256']='permit'
        rows[0][0]='changed…'
        with self.assertRaises(ValueError):text.confirm(rec,{},[])

if __name__=='__main__':unittest.main(verbosity=2)
