"""No source contact. Exercise a browser request at the boundary after a visible click."""
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from ideayab_engine import system_browser as sb, review_shape


class InspectOnly(unittest.TestCase):
    def test_click_cannot_transmit_even_when_compatible(self):
        url='https://cafebazaar.ir/app/org.example.synthetic'
        tab=SimpleNamespace(main_frame=object(),url=url)
        body=b'{"packageName":"org.example.synthetic","offset":0}'
        req=SimpleNamespace(frame=tab.main_frame,method='POST',resource_type='fetch',
              is_navigation_request=lambda:False,redirected_from=None,post_data_buffer=body,
              url='https://api.cafebazaar.ir/reviews/list',headers={'content-type':'application/json',
              'origin':'https://cafebazaar.ir','user-agent':'fixture'})
        self.assertIsNone(sb.public_click(req,tab,url,'more',sb.PUBLIC_LIST))
        v=sb.VerifiedWindow(tab,url,'more',200,time.monotonic()+10,lambda:True,sb.identity())
        v.public_ui=sb.OBSERVE
        with patch.object(v,'connection',side_effect=AssertionError) as net:
            for method in ('POST','GET','OPTIONS','POST'):
                req.method=method
                r=Mock(request=req)
                v.handle(r)
                r.abort.assert_called_once()
                r.fulfill.assert_not_called()
            self.assertRaises(ValueError,v.read,req)
            net.assert_not_called()
        receipt=v.seal()
        self.assertEqual((receipt['calls'],receipt['body_bytes'],receipt['click_reads']),(0,0,0))
        self.assertEqual(receipt['inspection']['gate'],'recognized')
        self.assertNotIn('org.example.synthetic',str(receipt))
        self.assertIn('exact_product',str(receipt))

    def test_untrusted_names_and_values_are_redacted(self):
        item={'packageName':'org.example.app','offset':12,'untrusted-secret':'not-to-be-saved',
              'clientId':'alpha-598','filters':[{'secretABC':'first raw private text'}]}
        trace=str(review_shape.describe(json.dumps(item).encode(),'org.example.app'))
        self.assertIn('page_integer',trace)
        for text in ('org.example.app','untrusted-secret','not-to-be-saved','alpha-598','secretABC','first raw private text'):
            self.assertNotIn(text,trace)

    def test_invalid_or_oversize_is_never_reflected(self):
        for b in (b'{"a":1,"a":2}', b'bad',b'['*4097,b'\xff',b'[]'*3000):
            self.assertIn(review_shape.describe(b,'a')[0],('size','ambiguous_or_invalid'))

if __name__=='__main__':
    unittest.main()
