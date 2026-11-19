import unittest
from unittest.mock import AsyncMock, MagicMock
from scripts.merchant_page import route_failed
from backend.app.browser_policy import PORTALS

class MerchantPageTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_error_inside_sankuai_frame(self):
        frame=MagicMock(url='https://s3plus.vip.sankuai.com/seller/home')
        frame.evaluate=AsyncMock(return_value='MERCHANT_ROUTE_NOT_FOUND')
        self.assertTrue(await route_failed(MagicMock(frames=[frame])))
        self.assertEqual(PORTALS['meituan'],'https://shangoue.meituan.com/')

    async def test_only_exact_hosts_checked_and_no_raw_error_returned(self):
        for url in ('https://s3plus.vip.sankuai.com.evil.test/', 'http://s3plus.vip.sankuai.com/'):
            frame=MagicMock(url=url);frame.evaluate=AsyncMock(return_value='MERCHANT_ROUTE_NOT_FOUND')
            self.assertFalse(await route_failed(MagicMock(frames=[frame])))
            frame.evaluate.assert_not_called()
        frame=MagicMock(url='https://shangoue.meituan.com/')
        frame.evaluate=AsyncMock(return_value=None)
        self.assertFalse(await route_failed(MagicMock(frames=[frame])))
