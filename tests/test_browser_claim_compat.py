import unittest
from unittest.mock import Mock, patch
from scripts.chrome_worker import Client, BrowserError

class ClaimCompatibilityTests(unittest.TestCase):
    def test_new_service_receives_products_capability(self):
        client=Client('http://127.0.0.1:8000','secret')
        client.post=Mock(return_value={'id':'command'})
        self.assertEqual(client.claim('host'),{'id':'command'})
        self.assertTrue(client.post.call_args.args[1]['supports_products'])
        self.assertEqual(client.post.call_count,1)

    def test_old_service_422_falls_back_once_and_retains_identity_checks(self):
        client=Client('http://127.0.0.1:8000','secret')
        payloads=[]
        def post(path,data):
            payloads.append(dict(data))
            if 'supports_products' in data: raise BrowserError('WORKBENCH_HTTP_422')
            return {'id':'login'}
        client.post=Mock(side_effect=post)
        with patch('builtins.print') as output:
            self.assertEqual(client.claim('host'),{'id':'login'})
            self.assertEqual(client.claim('host'),{'id':'login'})
        self.assertEqual(len(payloads),3)
        self.assertTrue(payloads[0]['supports_products'])
        for p in payloads[1:]:
            self.assertNotIn('supports_products',p)
            self.assertTrue(p['supports_existing_chrome'])
            self.assertTrue(p['supports_desktop_chrome'])
            self.assertTrue(p['supports_page_header_identity'])
        output.assert_called_once()

    def test_no_retry_of_ambiguous_claim_or_bad_credentials(self):
        for error in (TimeoutError(),BrowserError('WORKBENCH_HTTP_500'),BrowserError('WORKBENCH_HTTP_401')):
            client=Client('http://127.0.0.1:8000','secret')
            client.post=Mock(side_effect=error)
            with self.assertRaises(type(error)):client.claim('host')
            self.assertEqual(client.post.call_count,1)

    def test_unrelated_422_is_not_hidden_in_an_endless_retry_loop(self):
        client=Client('http://127.0.0.1:8000','secret')
        client.post=Mock(side_effect=BrowserError('WORKBENCH_HTTP_422'))
        with self.assertRaisesRegex(BrowserError,'422'):client.claim('host')
        self.assertEqual(client.post.call_count,2)
