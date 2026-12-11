"""Collect from the supplied bound page, never from global cookie files."""
import asyncio
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit, parse_qs

from backend.app.collection import TRAFFIC_KEYS, valid_number, validate_snapshot
from backend.app.domain import DomainError
from scripts.merchant_page import route_failed
from scripts.promotion_route import promo_page, open_promo

TRAFFIC_URL = "https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC"
API_PATHS = {
    "funnel": "/bizdataAnalysis/flowAnalysisV2/funnelChart",
    "today": "/ad/v3/statistics/shangou_onestop/today/info",
    "plans": "/ad/v4/plan/shangou_onestop/r/list",
    "orient": "/bff/ad/poi/v2/shangou_onestop/orient/query",
}
API_HOSTS = {"shangoue.meituan.com", "waimaie.meituan.com", "waimaieapp.meituan.com"}
STORE_KEYS = {"poiId", "wmPoiId", "poi_id", "wm_poi_id"}


class CollectionError(Exception):
    pass


def response_part(url):
    parsed=urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in API_HOSTS:
        return None
    return next((name for name,path in API_PATHS.items() if parsed.path.rstrip('/').endswith(path)),None)


def assert_response_store(url, post_data, body, expected):
    """Require explicit current-store evidence, never infer identity from names."""
    values=[]
    def collect(mapping):
        if isinstance(mapping,dict):
            for key in STORE_KEYS & set(mapping):
                value=mapping[key]
                values.extend(value if isinstance(value,list) else [value])
    collect(parse_qs(urlsplit(url).query,keep_blank_values=True))
    if post_data:
        try:
            payload=json.loads(post_data)
        except (ValueError,TypeError):
            payload=parse_qs(post_data,keep_blank_values=True)
        collect(payload)
    collect(body)
    if isinstance(body,dict):
        collect(body.get("data"))
    if not values:
        raise CollectionError("RESPONSE_IDENTITY_MISSING")
    if not expected or any(isinstance(value,bool) or str(value)!=expected for value in values):
        raise CollectionError("STORE_MISMATCH")


def parse_part(part, body):
    if not isinstance(body,dict) or body.get("code",0) not in (0,"0",200,"200"):
        raise CollectionError("MERCHANT_RESPONSE_INVALID")
    data=body.get("data")
    result={}
    if part=="funnel":
        if not isinstance(data,list):
            raise CollectionError("MERCHANT_RESPONSE_INVALID")
        totals=[g for g in data if isinstance(g,dict) and g.get("groupId")=="total"]
        if len(totals)!=1:
            raise CollectionError("MERCHANT_RESPONSE_INVALID")
        for indicator in totals[0].get("indicators",[]):
            key=indicator.get("index")
            if key in TRAFFIC_KEYS:
                result[key]=indicator.get("value")
    elif not isinstance(data,dict):
        raise CollectionError("MERCHANT_RESPONSE_INVALID")
    elif part=="today":
        result={key:data.get(source) for key,source in {"ad_cost":"cost","ad_show":"showCount","ad_click":"clickCount","ad_click_rate":"clickRate"}.items()}
    elif part=="plans":
        plans=data.get("planAndUnitList")
        common=data.get("commonInfo")
        if not isinstance(plans,list) or not isinstance(common,dict):
            raise CollectionError("MERCHANT_RESPONSE_INVALID")
        if plans and plans[0].get("bidInfos"):
            bid=plans[0]["bidInfos"][0].get("bid")
            if valid_number(bid): result["ad_bid"]=round(bid/100,2)
        low,high,extra=(common.get(k) for k in ("minBid","maxBid","productOrientMaxBid"))
        if all(valid_number(v) for v in (low,high,extra)):
            result["ad_final_bid_range"]=f"{round(low/100,2)}-{round((high+extra)/100,2)}"
    elif part=="orient":
        orientations=data.get("orient")
        if not isinstance(orientations,list): raise CollectionError("MERCHANT_RESPONSE_INVALID")
        product,other=0,0
        for entry in orientations:
            prices=[item.get("price",0) for item in entry.get("data",[])]
            if not all(valid_number(price) for price in prices): raise CollectionError("MERCHANT_RESPONSE_INVALID")
            maximum=max(prices,default=0)
            if entry.get("orientName") in {"customProducts","seasonalGoods"}: product=max(product,maximum)
            if entry.get("orientName") in {"highConsumeLevel","orderBusyTime","keyword","category","consumeLevel","search"}: other+=maximum
        result.update(ad_orient_product=round(product/100,2),ad_orient_other=round(other/100,2))
    return result


async def collect(page, dataset, expected_id, verify_identity, timeout=60, *, use_binding=False):
    if dataset not in {"traffic","promo"}: raise CollectionError("CAPABILITY_UNAVAILABLE")
    if await route_failed(page): raise CollectionError("MERCHANT_ROUTE_NOT_FOUND")
    if await verify_identity(page)!=expected_id: raise CollectionError("STORE_MISMATCH")
    original_promo=page.url if promo_page(page.url) else None
    wanted={"funnel"} if dataset=="traffic" else {"today","plans","orient"}
    parts,metrics={},{}
    done=asyncio.Event()
    errors=[]
    pending=set()
    accepting=False
    async def read(response):
        part=response_part(response.url)
        if part not in wanted or part in parts: return
        try:
            # Reject events originating from other tabs or workers.
            if response.request.frame.page != page: return
            if response.status!=200: raise CollectionError("MERCHANT_HTTP_ERROR")
            body=await response.json()
            if not use_binding:
                assert_response_store(response.url,response.request.post_data,body,expected_id)
            parsed=parse_part(part,body)
            metrics.update(parsed)
            parts[part]=True
            if wanted<=set(parts): done.set()
        except CollectionError as exc:
            errors.append(str(exc));done.set()
        except Exception:
            errors.append("MERCHANT_RESPONSE_INVALID");done.set()
    def on_response(response):
        if not accepting:return
        if response_part(response.url) not in wanted: return
        task=asyncio.create_task(read(response));pending.add(task);task.add_done_callback(pending.discard)
    page.on("response",on_response)
    try:
        if dataset=="traffic":
            await page.goto(TRAFFIC_URL,wait_until="domcontentloaded",timeout=30000)
        else:
            await open_promo(page,verify_identity,expected_id,CollectionError,refresh=False)
        if await verify_identity(page)!=expected_id: raise CollectionError('STORE_MISMATCH')
        accepting=True
        await page.reload(wait_until='domcontentloaded',timeout=30000)
        until=asyncio.get_running_loop().time()+timeout
        while not done.is_set() and asyncio.get_running_loop().time()<until:
            if await route_failed(page): raise CollectionError("MERCHANT_ROUTE_NOT_FOUND")
            try:
                await asyncio.wait_for(done.wait(),timeout=min(.25,max(0,until-asyncio.get_running_loop().time())))
            except asyncio.TimeoutError:
                pass
    finally:
        page.remove_listener("response",on_response)
        outstanding=list(pending)
        for task in outstanding: task.cancel()
        if outstanding: await asyncio.gather(*outstanding,return_exceptions=True)
    if errors: raise CollectionError(errors[0])
    if await route_failed(page): raise CollectionError("MERCHANT_ROUTE_NOT_FOUND")
    if ("funnel" if dataset=="traffic" else "today") not in parts: raise CollectionError("COLLECTION_TIMEOUT")
    # Return to the authoritative current-store view after collecting.
    from backend.app.browser_policy import PORTALS
    if dataset=='traffic':
        await page.goto(original_promo or PORTALS['meituan'],wait_until='domcontentloaded',timeout=30000)
    if await route_failed(page): raise CollectionError("MERCHANT_ROUTE_NOT_FOUND")
    if await verify_identity(page)!=expected_id: raise CollectionError("STORE_MISMATCH")
    if dataset=="promo" and valid_number(metrics.get("ad_cost")) and valid_number(metrics.get("ad_click")) and metrics["ad_click"]>0:
        metrics["ad_cost_per_click"]=round(metrics["ad_cost"]/metrics["ad_click"],2)
    snapshot={"dataset":dataset,"observed_store_id":expected_id,"collected_at":datetime.now(timezone.utc).isoformat(),
              "metrics":metrics,"parts":sorted(parts)}
    try: validate_snapshot(snapshot,dataset,expected_id)
    except DomainError: raise CollectionError("MERCHANT_RESPONSE_INVALID") from None
    return snapshot
