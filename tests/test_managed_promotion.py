import unittest
from unittest.mock import AsyncMock,MagicMock
from urllib.parse import quote
from scripts.promotion_route import promo_page,promo_shell,open_promo
from scripts.merchant_collection import CollectionError,collect
import test_collection

INNER='https://waimaieapp.meituan.com/ad/v1/rpc?&device_uuid=!test&region_id=1&bsid=current-session&appType=3&acctType=200&poiCount=1&brandId=test#/subapp/isomor_sg_onestop/pages/onestop/index'
SHELL='https://shangoue.meituan.com/#'+INNER

class PromotionRouteTests(unittest.TestCase):
    def test_current_nested_route_accepts_live_parameters_and_rejects_untrusted_routes(self):
        for url in (INNER,SHELL,'https://shangoue.meituan.com/#'+quote(INNER,safe='')):self.assertTrue(promo_page(url))
        for url in (INNER.replace('waimaieapp.meituan.com','waimaieapp.meituan.com.evil.test'),SHELL.replace('/#','/other#'),INNER.replace('https:','http:'),INNER.replace('/ad/v1/rpc','/other'),INNER.replace('https://','https://user:secret@'),INNER.replace('meituan.com/','meituan.com:444/')):self.assertFalse(promo_page(url))
        self.assertEqual(promo_shell(INNER,'https://shangoue.meituan.com/'),SHELL)
        self.assertIsNone(promo_shell(INNER,'https://evil.test/'))

class ManagedPromotionTests(unittest.IsolatedAsyncioTestCase):
    async def test_already_open_promotion_refreshes_and_collects_original_fields(self):
        page,_=test_collection.CollectionBrowserTests().page(dataset='promo');page.url=SHELL;page.frames=[]
        page.reload=AsyncMock(side_effect=page.get_by_text.return_value.click.side_effect)
        page.get_by_text.reset_mock()
        result=await collect(page,'promo','store-a',AsyncMock(return_value='store-a'),timeout=.01)
        self.assertEqual(result['metrics']['ad_cost'],10);self.assertEqual(result['metrics']['ad_cost_per_click'],5)
        self.assertEqual(result['parts'],['today']);page.reload.assert_awaited_once();page.goto.assert_not_called();page.get_by_text.assert_not_called()
        self.assertNotIn('current-session',str(result))

    async def test_traffic_collection_returns_to_original_promotion_page(self):
        page,_=test_collection.CollectionBrowserTests().page();page.url=SHELL;page.frames=[]
        result=await collect(page,'traffic','store-a',AsyncMock(return_value='store-a'),timeout=.01)
        self.assertEqual(result['metrics']['poi_view_uv'],100)
        self.assertEqual(page.goto.call_args.args[0],SHELL)

    async def test_visible_live_links_preferred_and_ambiguity_rejected(self):
        page=MagicMock(url='https://shangoue.meituan.com/');frame=MagicMock(url=page.url)
        page.frames=[frame];frame.evaluate=AsyncMock(return_value=[INNER,SHELL]);page.goto=AsyncMock()
        await open_promo(page,AsyncMock(return_value='store-a'),'store-a',CollectionError)
        self.assertEqual(page.goto.call_args.args[0],SHELL);page.get_by_text.assert_not_called()
        frame.evaluate.return_value=[INNER,INNER.replace('current-session','other-session')]
        with self.assertRaisesRegex(CollectionError,'PROMO_ENTRY_AMBIGUOUS'):await open_promo(page,AsyncMock(return_value='store-a'),'store-a',CollectionError)
