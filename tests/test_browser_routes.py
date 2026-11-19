import json
import tempfile
import unittest
from pathlib import Path
from scripts.browser_routes import promotion_route,valid_promotion_route
from scripts.existing_chrome import ExistingChromeError

ROUTE='https://waimaieapp.meituan.com/ad/v1/rpc?bsid=test-only#/subapp/isomor_sg_onestop/pages/onestop/index'

class BrowserRouteTests(unittest.TestCase):
    def test_only_the_known_promotion_route_is_accepted(self):
        for value in (ROUTE,'https://shangoue.meituan.com/#'+ROUTE):
            self.assertTrue(valid_promotion_route(value))
        for value in (None,[],ROUTE.replace('https:','http:'),ROUTE.replace('waimaieapp.meituan.com','evil.test'),
                      ROUTE.replace('/ad/v1/rpc','/write'),ROUTE.replace('https://','https://user:password@'),
                      ROUTE.replace('meituan.com','meituan.com:444'),'https://evil.test/#'+ROUTE):
            self.assertFalse(valid_promotion_route(value))

    def test_store_and_profile_overrides_and_private_default(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'routes.json'
            self.assertIsNone(promotion_route({},path))
            defaults=ROUTE.replace('test-only','default')
            profile=ROUTE.replace('test-only','profile')
            path.write_text(json.dumps({'default':{'promotion_url':defaults},'stores':{'store':{'promotion_url':ROUTE}},
                                        'profiles':{'Profile 2':{'promotion_url':profile}}}))
            self.assertEqual(promotion_route({'external_store_id':'store','source_directory':'Profile 2'},path),ROUTE)
            self.assertEqual(promotion_route({'external_store_id':'other','source_directory':'Profile 2'},path),profile)
            self.assertIsNone(promotion_route({'source_directory':'Profile 1'},path))

    def test_channel_route_does_not_leak_to_new_store_even_on_the_same_profile(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'routes.json'
            path.write_text(json.dumps({'channels':{'workspace:pet-store':{'promotion_url':ROUTE}}}))
            self.assertEqual(promotion_route({'workspace_id':'workspace','channel_store_id':'pet-store','source_directory':'Profile 2'},path),ROUTE)
            for command in ({'workspace_id':'workspace','channel_store_id':'convenience-store','source_directory':'Profile 3'},
                            {'workspace_id':'workspace','channel_store_id':'convenience-store','source_directory':'Profile 2'},
                            {'workspace_id':'other','channel_store_id':'pet-store','source_directory':'Profile 2'}):
                self.assertIsNone(promotion_route(command,path))

    def test_neutral_default_is_shareable_but_brand_session_and_device_defaults_are_not(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'routes.json'
            neutral=ROUTE.replace('bsid=test-only','appType=3&acctType=200')
            path.write_text(json.dumps({'default':{'promotion_url':neutral}}))
            self.assertEqual(promotion_route({},path),neutral)
            for parameter in ('brandId=123','poiId=123','device_uuid=123','bsid=private'):
                path.write_text(json.dumps({'default':{'promotion_url':neutral.replace('appType=3',parameter)}}))
                self.assertIsNone(promotion_route({},path))

    def test_bad_configuration_error_never_contains_route_or_credentials(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'routes.json'
            for data in ('invalid secret',json.dumps({'default':{'promotion_url':ROUTE.replace('meituan.com','evil.test')}}),'[]'):
                path.write_text(data)
                with self.assertRaises(ExistingChromeError) as caught:promotion_route({},path)
                self.assertEqual(str(caught.exception),'PROMO_ROUTE_INVALID')

if __name__=='__main__':unittest.main()
