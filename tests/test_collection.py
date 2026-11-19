import asyncio
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend.app.collection import validate_snapshot, validate_identity_evidence, identity_diagnostic
from backend.app.domain import DomainError
from backend.app.collection_export import workbook_rows
from scripts.merchant_collection import collect, parse_part, response_part, assert_response_store, CollectionError


def snapshot(dataset="traffic", **updates):
    value={"dataset":dataset,"observed_store_id":"store-a","collected_at":datetime.now(timezone.utc).isoformat(),
           "metrics":{"poi_view_uv":100,"poi_enter_uv":20,"poi_ord_uv":3} if dataset=="traffic" else {"ad_cost":12,"ad_show":100,"ad_click":6},
           "parts":["funnel"] if dataset=="traffic" else ["today"]}
    return dict(value,**updates)


def identity_evidence(store='store-a', parts=None, **updates):
    return dict({'method':'page_header','observed_store_id':store,
                 'observed_at':datetime.now(timezone.utc).isoformat(),'parts':['funnel'] if parts is None else parts},**updates)


class CollectionValidationTests(unittest.TestCase):
    def test_identity_diagnostics_allow_only_bounded_id_evidence(self):
        value={'expected_store_id':'mt179070g','part':'funnel','candidates':[
            {'source':'query','field':'poiId','value':'12345'}]}
        self.assertEqual(identity_diagnostic(value,'mt179070g'),value)
        self.assertIsNone(identity_diagnostic(value,'another-store'))
        for update in ({'url':'https://private'}, {'expected_store_id':'<script>'}, {'part':'private'},
                       {'part':{}}, {'part':[]},
                       {'candidates':[value['candidates'][0]]*17},
                       {'candidates':[{'source':[],'field':'poiId','value':'12345'}]},
                       {'candidates':[{'source':'query','field':{},'value':'12345'}]},
                       {'candidates':[{'source':'headers','field':'poiId','value':'12345'}]},
                       {'candidates':[{'source':'query','field':'cookie','value':'secret'}]},
                       {'candidates':[{'source':'query','field':'poiId','value':12345}]},
                       {'candidates':[dict(value['candidates'][0],raw='private')]}):
            with self.subTest(update=update):
                self.assertIsNone(identity_diagnostic(dict(value,**update)))

    def test_identity_evidence_rejects_cached_dom_wrong_store_or_missing_response_parts(self):
        self.assertEqual(validate_identity_evidence(identity_evidence(), 'store-a', 'traffic')['method'], 'page_header')
        for changes in ({'method':'dom_selection'}, {'method':'data_response'}, {'observed_store_id':'store-b'}, {'parts':[]},
                        {'parts':['plans']}, {'parts':['funnel','funnel']}, {'parts':['funnel','secret']},
                        {'observed_at':(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()},
                        {'observed_at':'2026-01-01'}, {'cookies':'private'}):
            with self.subTest(changes=changes), self.assertRaises(DomainError):
                validate_identity_evidence(identity_evidence(**changes), 'store-a', 'traffic')
        with self.assertRaises(DomainError):
            validate_identity_evidence(identity_evidence(parts=['today']), 'store-a', 'traffic')

    def test_header_verification_needs_no_business_response_but_collection_does(self):
        evidence=identity_evidence('mt179070g',parts=[])
        self.assertEqual(validate_identity_evidence(evidence,'mt179070g'),evidence)
        with self.assertRaises(DomainError):
            validate_identity_evidence(evidence,'mt179070g','traffic')
        with self.assertRaises(DomainError):
            validate_identity_evidence(identity_evidence('mt179070g'),'mt179070g')

    def test_header_diagnostic_does_not_accept_internal_api_fields(self):
        value={'expected_store_id':'mt179070g','part':'header','candidates':[
            {'source':'page_header','field':'store_id','value':'mt-other'}]}
        self.assertEqual(identity_diagnostic(value,'mt179070g'),value)
        for field,invalid in [('source','query'),('field','poiId'),('value',{'private':'secret'})]:
            bad=dict(value,candidates=[dict(value['candidates'][0],**{field:invalid})])
            self.assertIsNone(identity_diagnostic(bad))

    def test_zeros_are_valid_and_partial_promo_is_labelled(self):
        self.assertEqual(validate_snapshot(snapshot(),"traffic","store-a")["quality"],"complete")
        self.assertEqual(validate_snapshot(snapshot("promo"),"promo","store-a")["quality"],"partial")
        validate_snapshot(snapshot(metrics={"poi_view_uv":0,"poi_enter_uv":0,"poi_ord_uv":0}),"traffic","store-a")

    def test_cross_store_untrusted_fields_and_invalid_metrics_are_rejected(self):
        for update in ({"observed_store_id":"store-b"},{"dataset":"promo"},{"cookies":"secret"},
                       {"parts":[]},{"parts":["funnel","other"]}, {"collected_at":"2026-01-01"},
                       {"collected_at":(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()}):
            with self.subTest(update=update),self.assertRaises(DomainError):
                validate_snapshot(snapshot(**update),"traffic","store-a")
        for bad in (True,float('nan'),float('inf'),-1,"=COMMAND()",None):
            with self.subTest(bad=bad),self.assertRaises(DomainError):
                validate_snapshot(snapshot(metrics={"poi_view_uv":bad,"poi_enter_uv":20,"poi_ord_uv":3}),"traffic","store-a")

    def test_workbook_slots_use_store_timezone_and_never_invent_deltas(self):
        records=[{"snapshot":snapshot(collected_at=at)} for at in
                 ("2026-11-13T15:35:00+00:00","2026-11-13T15:50:00+00:00","2026-11-13T16:05:00+00:00")]
        output=list(workbook_rows(records,"Asia/Shanghai"))
        self.assertEqual(len(output),2)
        self.assertEqual(output[0][1]["ts"],"2026-11-13 23:30")
        self.assertEqual(output[1][1]["ts"],"2026-11-14 00:00")
        self.assertIsNone(output[1][1]["delta_poi_view_uv"])
        self.assertIsNone(output[1][1]["prev_ts"])

    def test_endpoint_matching_rejects_lookalike_hosts_and_paths(self):
        suffix="/bizdataAnalysis/flowAnalysisV2/funnelChart"
        self.assertEqual(response_part("https://shangoue.meituan.com"+suffix),"funnel")
        for prefix in ("https://shangoue.meituan.com.evil.test","http://shangoue.meituan.com"):
            self.assertIsNone(response_part(prefix+suffix))
        self.assertIsNone(response_part("https://shangoue.meituan.com/other?next="+suffix))

    def test_response_identity_requires_unambiguous_expected_store(self):
        assert_response_store("https://shangoue.meituan.com/data?wmPoiId=store-a",None,{},"store-a")
        assert_response_store("https://shangoue.meituan.com/data",'{"poiId":"store-a"}',{},"store-a")
        for query,body in (("",{}),("?poiId=store-b",{}),("?poiId=store-a&poiId=store-b",{}),("?poiId=store-a",{"data":{"poiId":"store-b"}})):
            with self.assertRaises(CollectionError): assert_response_store("https://shangoue.meituan.com/data"+query,None,body,"store-a")

    def test_parsers_preserve_units_without_fixed_merchant_identifiers(self):
        traffic={"data":[{"groupId":"total","indicators":[{"index":"poi_view_uv","value":10},{"index":"secret","value":"hidden"}]}]}
        self.assertEqual(parse_part("funnel",traffic),{"poi_view_uv":10})
        plans={"data":{"planAndUnitList":[{"bidInfos":[{"bid":123}]}],"commonInfo":{"minBid":100,"maxBid":200,"productOrientMaxBid":50}}}
        self.assertEqual(parse_part("plans",plans),{"ad_bid":1.23,"ad_final_bid_range":"1.0-2.5"})
        orient={"data":{"orient":[{"orientName":"customProducts","data":[{"price":50}]},{"orientName":"seasonalGoods","data":[{"price":70}]},
                                    {"orientName":"keyword","data":[{"price":10},{"price":30}]},{"orientName":"orderBusyTime","data":[{"price":20}]}]}}
        self.assertEqual(parse_part("orient",orient),{"ad_orient_product":0.7,"ad_orient_other":0.5})
        with self.assertRaises(CollectionError): parse_part("today",{"code":401,"data":{}})


class CollectionBrowserTests(unittest.IsolatedAsyncioTestCase):
    def page(self, dataset="traffic", store="store-a", extra=None):
        page=MagicMock()
        listeners={}
        page.on.side_effect=lambda event,callback:listeners.update({event:callback})
        page.remove_listener.side_effect=lambda event,callback:listeners.pop(event,None)
        body={"data":[{"groupId":"total","indicators":[{"index":k,"value":v} for k,v in snapshot()["metrics"].items()]}]}
        url="https://shangoue.meituan.com/bizdataAnalysis/flowAnalysisV2/funnelChart?poiId="+store
        if dataset=="promo":
            url="https://waimaieapp.meituan.com/ad/v3/statistics/shangou_onestop/today/info?poiId="+store
            body={"data":{"cost":10,"showCount":20,"clickCount":2,"clickRate":10}}
        response=MagicMock(url=url,status=200)
        response.request.frame.page=page
        response.request.post_data=None
        response.json=AsyncMock(return_value=body)
        async def emit(*args,**kwargs):
            if "response" in listeners:
                listeners["response"](response)
                if extra: listeners["response"](extra)
            await asyncio.sleep(0)
        page.goto=AsyncMock(side_effect=emit if dataset=="traffic" else None)
        page.reload=AsyncMock(side_effect=emit)
        entry=MagicMock()
        entry.count=AsyncMock(return_value=1);entry.is_visible=AsyncMock(return_value=True);entry.click=AsyncMock(side_effect=emit)
        page.get_by_text.return_value=entry
        return page,response

    async def test_bound_page_collection_checks_before_and_after(self):
        page,_=self.page()
        verify=AsyncMock(return_value="store-a")
        result=await collect(page,"traffic","store-a",verify,timeout=.1)
        self.assertEqual(result["metrics"]["poi_view_uv"],100)
        self.assertEqual(verify.await_count,3)
        page.reload.assert_awaited_once()
        self.assertEqual(page.goto.call_args.args[0],"https://shangoue.meituan.com/")
        page.remove_listener.assert_called_once()

    async def test_route_error_after_navigation_stops_without_snapshot(self):
        page,_=self.page()
        with patch('scripts.merchant_collection.route_failed',AsyncMock(side_effect=[False,True])):
            with self.assertRaisesRegex(CollectionError,'MERCHANT_ROUTE_NOT_FOUND'):
                await collect(page,'traffic','store-a',AsyncMock(return_value='store-a'),timeout=.01)
        page.remove_listener.assert_called_once()
        self.assertEqual(page.goto.await_count,1)

    async def test_wrong_initial_identity_never_navigates(self):
        page,_=self.page()
        with self.assertRaisesRegex(CollectionError,"STORE_MISMATCH"):
            await collect(page,"traffic","store-a",AsyncMock(return_value="store-b"),timeout=.01)
        page.goto.assert_not_called()

    async def test_wrong_response_or_final_identity_discards_result(self):
        for wrong_response in (True,False):
            page,_=self.page(store="store-b" if wrong_response else "store-a")
            with self.assertRaisesRegex(CollectionError,"STORE_MISMATCH"):
                await collect(page,"traffic","store-a",AsyncMock(side_effect=["store-a","store-b"]),timeout=.01)

    async def test_other_tabs_and_missing_response_do_not_produce_snapshots(self):
        page,response=self.page()
        response.request.frame.page=MagicMock()
        with self.assertRaisesRegex(CollectionError,"COLLECTION_TIMEOUT"):
            await collect(page,"traffic","store-a",AsyncMock(return_value="store-a"),timeout=.01)

    async def test_promo_enters_current_menu_and_returns_partial_today(self):
        page,_=self.page(dataset="promo")
        result=await collect(page,"promo","store-a",AsyncMock(return_value="store-a"),timeout=.01)
        self.assertEqual(result["parts"],["today"])
        self.assertEqual(result["metrics"]["ad_cost_per_click"],5)
        page.get_by_text.assert_called_once_with("一站式推广",exact=True)
        self.assertEqual(page.goto.await_count,0) # keep the live promotion page; no fixed bsid URL

    async def test_promo_missing_menu_fails_and_removes_listener(self):
        page,_=self.page(dataset="promo")
        page.get_by_text.return_value.count.return_value=0
        with self.assertRaisesRegex(CollectionError,"PROMO_ENTRY_UNAVAILABLE"):
            await collect(page,"promo","store-a",AsyncMock(return_value="store-a"),timeout=.01)
        page.remove_listener.assert_called_once()

    async def test_cancel_cleans_event_listener(self):
        page,_=self.page()
        page.goto=AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await collect(page,"traffic","store-a",AsyncMock(return_value="store-a"),timeout=.01)
        page.remove_listener.assert_called_once()


if __name__=="__main__": unittest.main()
